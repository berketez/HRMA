"""CAD v2 tek katı kurucu — ``build_solids(plan) -> {name: Shape}``.

ÖH V308 CAD-CV2 (19 Kas 2026). Tasarım: ``docs/tasarim/cad-v2/B1_tasarim.md``
§2.4 (geometri türleri) ve §3.8 (ortak katı kurucu); kart B3 CV-2.
Kanıt: ``docs/scofield/raw/OH/V308/cad-cv2/`` (RAPOR, kabul bantları, çift
koşu, ters mutasyon).

NEDEN VAR
---------
CAD v2'de katıyı YALNIZ bu modül kurar. Plan (``motor_assembly.build_plan``,
şema ``hrma.cad_assembly.v2``) her parçanın adını, rolünü ve OCC'siz
geometrisini yayımlar; burası o veriyi katıya çevirir ve kendi ölçüsünü
türetmez (B1 §2.1 kuralı: "hiçbir okuyucu kendi ölçüsünü türetemez").
STEP / STL / GLB yazıcıları aynı ``Compound``'u yazar (B1 §3.8). Eski
üretici (``step_export.generate_step_assembly``) CV-8'e kadar yerinde kalır;
iki yolun eşitliği çift koşuyla sınanır (kanıt dizini).

SÖZLEŞME
--------
* Plan dışından sayı girmez. Delik fazı ve eğimi planın ``phase_deg`` /
  ``incline_deg`` alanlarındandır; plan faz yazmadıysa dışa aktarım
  çerçevesinin YAZILI yön kuralı (``HOLE_ANGLE_RULE``) geçerlidir.
* Hacim: plan hacmi ``exact`` ise katı onunla ≤ 1e-9 eşittir;
  ``section_polygon`` ise (eğri kenar) plan sayısı kaba hata kapısıdır ve
  kütle / BOM için hacim ``solid_volume_mm3``ten okunur (CV-2 KARAR 1 (a)).
* Fail-closed: bilinmeyen tür, henüz kurulmayan tür, bozuk geometri, yinelenen
  ya da biçimsiz parça adı, eksenden taşan eğri, plan hacmiyle uyuşmayan katı
  ADLI ret (``CadSolidsError`` ve alt sınıfı ``KindNotImplementedError``).
  Sessizce boş katı ya da atlanan parça YOK: çıktı düğüm adları ve sayısı
  plandaki çizilen parçalarla birebir denetlenir (``_dugum_bekcisi``).
* İstemci metni etikete ham girmez: düğüm adı plan ``name``
  (``PART_NAME_PATTERN``), kök adı yalnız süzgeçten geçen motor adı + motor
  tipi + plan imzasıdır (B1 §2.9).
* OCC / build123d MODÜL DÜZEYİNDE İTHAL EDİLMEZ (H3-B14 bellek kuralı): bu
  modülü ithal etmek OCC yığınını yüklemez; katı kuran fonksiyonlar kendi
  içinde ithal eder.
"""

import math
import re
import threading

from hrma.export.motor_assembly import (PROFILE_AXES, ROLE_COLORS, SCHEMA_ID,
                                        part_volume_mm3, validate_geometry,
                                        volume_basis)

# ---------------------------------------------------------------------------
# Sabitler (tek yer; kaynakları yanlarında)
# ---------------------------------------------------------------------------
#: Parça adı biçimi (B1 §2.3: ``^[a-z0-9_]{1,64}$``; GLB düğüm adı, STEP
#: ``PRODUCT`` adı ve sahne ``userData.part`` bununla bit-aynı).
PART_NAME_PATTERN = re.compile(r'^[a-z0-9_]{1,64}$')
#: Kök adına girebilecek motor adı (B1 §2.9 süzgeci). Uymazsa ad yerine
#: ``MOTOR_LABEL_FALLBACK`` yazılır; istemci metni etikete ham girmez.
MOTOR_LABEL_PATTERN = re.compile(r'^[A-Za-z0-9 _.-]{1,64}$')
#: Süzgeçten geçmeyen ya da yayımlanmayan motor adının yerine (B1 §2.9:
#: "yoksa ``HRMA_motor`` olur").
MOTOR_LABEL_FALLBACK = 'motor'
#: Kök düğüm adı (kart CV-2 kalem 2): ``HRMA_<motor>_<tip> [plan <imza>]``.
ROOT_NAME_FORMAT = 'HRMA_{motor}_{motor_type} [plan {signature}]'
#: Plan imzası biçimi (``motor_assembly.SIGNATURE_HEX_LENGTH`` = 16 hex).
PLAN_SIGNATURE_PATTERN = re.compile(r'^[0-9a-f]{16}$')

#: ``revolve`` katısının OCC hacmi ile planın analitik hacmi
#: (``motor_assembly.part_volume_mm3``: Pappus − eksenel delikler) arasındaki
#: en büyük bağıl fark (B1 §2.3 ``volume_mm3``: "build_solids OCC hacmiyle
#: eşitliği sınar"; bant kanıt dizinindeki ``kabul_bantlari.md`` B1).
#: Aşılırsa katı planın tarif ettiği şekil değildir (ör. delik plakadan
#: taşıyor) ve ADLI ret döner.
VOLUME_SELF_CHECK_REL_TOL = 1e-9

#: Eğri kenarlı parçada (``volume_basis = section_polygon``) OCC hacmi ile
#: plan çokgeni arasındaki en büyük bağıl fark. EŞİTLİK ölçütü değildir:
#: çokgen eğriyi kirişlerle okur (ölçülen en büyük fark 1,2e-4, sıvı lüle,
#: ``cad-cv2/cift_kosu.json``); kapı yalnız "bu katı planın tarif ettiği
#: şekil değil" hatasını yakalar (``cad-dalga2/kabul_olcutleri.md`` 1.3).
CURVE_VOLUME_GROSS_REL_TOL = 1e-3
#: Uyarlamalı Gauss–Kronrod hacim integralinin hata hedefi
#: (``BRepGProp::VolumePropertiesGK``). Varsayılan okuma B-spline dönel
#: yüzeyde hacmi yanlış verir (B1 D-T5-2; konik lülede +%2,31, astar zarfında
#: -%1,85 ölçüldü); eski uyarlamalı okuma da KESİLMİŞ dönel yüzde tutarsızdır
#: (bir kanalın hacmi 3131 / 2980 mm³ okundu, gerçek 3556 mm³).
ADAPTIVE_VOLUME_EPS = 1e-9
#: Kaba hata kapısının hacim integrali: kapı 1e-3'tür, integralin hatası bu
#: hedefte 3e-6'nın altında (ölçüldü); kesin okuma kanallı astarda 1,6 s
#: ekliyordu.
GROSS_CHECK_VOLUME_EPS = 1e-5

#: Boolean takımının serbest uçlardan taşma payı [mm]: çakışık yüzle
#: boolean yapılmasın diye. Hiçbir ölçüye girmez.
TOOL_OVERSHOOT_MM = 1.0

#: Delik açısı kuralı (planda açı alanı yokken): ``a_i = 2πi/n`` +Y'den +Z'ye,
#: ``(y, z) = (R cos a, R sin a)``. Dışa aktarım çerçevesinin bugünkü tek
#: kuralıdır (``cad_visualization.injector_plate_hole_layout``; STEP ve STL
#: aynı açılarla deler). Sayı taşımaz; yalnız yön sözleşmesi.
HOLE_ANGLE_RULE = ('a_i = 2*pi*i/n from +Y towards +Z, (y, z) = '
                   '(R cos a, R sin a) (export frame; '
                   'cad_visualization.injector_plate_hole_layout)')

#: STEP şemaları: kullanıcıya görünen ad -> OCC ``write.step.schema`` değeri.
STEP_SCHEMAS = {'AP214': 'AP214IS', 'AP242': 'AP242DIS'}
#: Varsayılan STEP şeması (kart CV-2 kalem 3; ölçüm kararı RAPOR'da).
STEP_SCHEMA_DEFAULT = 'AP214'
#: ``write.step.schema`` OCC'de süreç geneli bir ayardır; yazım boyunca
#: kilitli tutulur ve önceki değere geri döndürülür.
_STEP_SCHEMA_LOCK = threading.Lock()

#: Henüz kurulmayan geometri türleri -> türü kuracak kart (B3; B1 §2.4).
#: Bu türleri taşıyan plan ADLI ``KindNotImplementedError`` alır.
PENDING_KINDS = {
    # Plaka orifisleri ``revolve.holes`` ile delinir (faz + eğim); ayrı
    # ``hole_set`` parçalar arası deliktir (flanş cıvata daireleri).
    'hole_set': 'CV-3',
    'torus_ring': 'CV-F78',
    'groove': 'CV-6',
    'standard_part': 'CV-6 / CV-3',
    'weld_bead': 'CV-F78 / CV-5',
}
#: Her türe ek görünüş işlemleri (B1 §2.4 ``features[]``, §3.7): CV-6.
FEATURES_CARD = 'CV-6'


class CadSolidsError(ValueError):
    """Plan katıya çevrilemedi — adlı ret.

    ``code`` makine kodu, ``part`` ilgili parça adı (yoksa None). İleti
    plandaki istemci metnini yansıtmaz (parça adı ``PART_NAME_PATTERN``
    süzgecinden geçtikten sonra yazılır).
    """

    def __init__(self, code, message, part=None):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.part = part


class KindNotImplementedError(CadSolidsError, NotImplementedError):
    """Plan, kurucusu henüz yazılmamış bir geometri türü taşıyor."""


# ---------------------------------------------------------------------------
# Küçük yardımcılar (OCC'siz)
# ---------------------------------------------------------------------------
def _ad(part):
    """Parça adı; biçim dışıysa adlı ret (ad iletiye ham yazılmaz)."""
    ad = part.get('name') if isinstance(part, dict) else None
    if not isinstance(ad, str) or not PART_NAME_PATTERN.match(ad):
        raise CadSolidsError(
            'part_name_invalid',
            'a plan part name must match ^[a-z0-9_]{1,64}$ (B1 2.3); the '
            'part is not built under another name')
    return ad


def _hex_rgb(hex_renk):
    """``#rrggbb`` -> (r, g, b) 0..1; biçim dışıysa None."""
    if not isinstance(hex_renk, str) or not re.fullmatch(
            r'#[0-9a-fA-F]{6}', hex_renk):
        return None
    return tuple(int(hex_renk[i:i + 2], 16) / 255.0 for i in (1, 3, 5))


def _rol_rengi(part, ad):
    """Rol rengi ``ROLE_COLORS``ten (tek tanım); planın ``color`` alanı varsa
    onunla AYNI olmalı (iki renk kaynağı çelişirse ret)."""
    rol = part.get('role')
    if rol not in ROLE_COLORS:
        raise CadSolidsError('part_role_unknown',
                             f'part {ad!r} has a role that is not in '
                             'ROLE_COLORS', part=ad)
    renk = ROLE_COLORS[rol]
    if 'color' in part and part['color'] != renk:
        raise CadSolidsError('part_color_mismatch',
                             f'part {ad!r} carries a colour that is not the '
                             'ROLE_COLORS entry of its role', part=ad)
    return _hex_rgb(renk)


def assembly_root_name(plan):
    """Kök düğüm adı ``HRMA_<motor>_<tip> [plan <imza>]`` (B1 §2.9 süzgeci)."""
    from hrma.constants import MOTOR_TYPES
    tip = plan.get('motor_type')
    if tip not in MOTOR_TYPES:
        raise CadSolidsError('plan_motor_type_unknown',
                             f'plan motor_type must be one of '
                             f'{list(MOTOR_TYPES)}')
    imza = plan.get('plan_signature')
    if not isinstance(imza, str) or not PLAN_SIGNATURE_PATTERN.match(imza):
        raise CadSolidsError('plan_signature_invalid',
                             'plan_signature must be 16 lowercase hex digits')
    ad = (plan.get('inputs') or {}).get('motor_name') if isinstance(
        plan.get('inputs'), dict) else None
    if not (isinstance(ad, str) and MOTOR_LABEL_PATTERN.match(ad)):
        ad = MOTOR_LABEL_FALLBACK
    return ROOT_NAME_FORMAT.format(motor=ad, motor_type=tip, signature=imza)


# ---------------------------------------------------------------------------
# Tür kurucuları (OCC fonksiyon içinde)
# ---------------------------------------------------------------------------
def _tek_kati(sekil, ad):
    """Şeklin TEK geçerli katısı; değilse adlı ret."""
    katilar = sekil.solids()
    if len(katilar) != 1:
        raise CadSolidsError('part_not_single_solid',
                             f'part {ad!r} produced {len(katilar)} solids '
                             'instead of one', part=ad)
    kati = katilar[0]
    if not kati.is_valid:
        raise CadSolidsError('part_solid_invalid',
                             f'part {ad!r} is not a valid solid', part=ad)
    return kati


def _geometri(part, ad):
    geo = part.get('geometry')
    sorun = validate_geometry(geo)
    if sorun:
        raise CadSolidsError('part_geometry_invalid',
                             f'part {ad!r}: ' + '; '.join(sorun[:3]),
                             part=ad)
    if geo.get('features'):
        raise KindNotImplementedError(
            'geometry_features_not_implemented',
            f'part {ad!r} carries features[] (chamfer/fillet); the builder '
            f'for them comes with card {FEATURES_CARD}', part=ad)
    return geo


def solid_volume_mm3(kati, eps=ADAPTIVE_VOLUME_EPS):
    """Katının hacmi [mm³], uyarlamalı Gauss–Kronrod integraliyle (BOM ve
    kütle bunu okur)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumePropertiesGK_s(kati.wrapped, g, eps, True)
    return g.Mass()


def _hacim_denetimi(part, ad, kati):
    """Kurulan katı planın tarif ettiği şekil mi (``volume_basis``)?"""
    plan_v = part_volume_mm3(part)
    if volume_basis(part['geometry']) == 'exact':
        v, tol = kati.volume, VOLUME_SELF_CHECK_REL_TOL
    else:
        v, tol = (solid_volume_mm3(kati, GROSS_CHECK_VOLUME_EPS),
                  CURVE_VOLUME_GROSS_REL_TOL)
    if not (plan_v > 0.0 and abs(v - plan_v) <= tol * plan_v):
        raise CadSolidsError(
            'part_volume_mismatch',
            f'part {ad!r}: the built solid is {v:.6f} mm3 but the plan '
            f'profile describes {plan_v:.6f} mm3 (relative tolerance '
            f'{tol:g}); the solid is not the planned shape', part=ad)
    return kati


def _sayi(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def _delikler(geo, kutu, ad):
    """``revolve.holes`` -> delik silindirleri (tek boolean için).

    ``ring_r_mm`` kamara tarafındaki yüzde (x en büyük) ölçülür.
    ``incline_deg`` > 0 ise eksen arka yüze doğru dışa açılır."""
    from build123d import Plane, Solid
    from hrma.export.cad_visualization import MESH_MAX_INJECTOR_ORIFICES
    delikler = geo.get('holes') or []
    toplam = 0
    araclar = []
    x0, x1 = kutu
    kalinlik = x1 - x0
    for h in delikler:
        h = h if isinstance(h, dict) else {}
        n, dc, R = h.get('n'), h.get('d_mm'), h.get('ring_r_mm')
        faz, egim = h.get('phase_deg', 0.0), h.get('incline_deg', 0.0)
        if not (isinstance(n, int) and not isinstance(n, bool) and n >= 1
                and all(_sayi(v) for v in (dc, R, faz, egim))
                and dc > 0.0 and R >= 0.0 and abs(egim) < 90.0):
            raise CadSolidsError('part_holes_invalid',
                                 f'part {ad!r}: a hole circuit needs integer '
                                 'n >= 1, finite d_mm > 0, ring_r_mm >= 0, '
                                 'phase_deg and |incline_deg| < 90',
                                 part=ad)
        toplam += n
        if toplam > MESH_MAX_INJECTOR_ORIFICES:
            # Eski üreticiyle AYNI tavan ve ilke: daha az delikle delinmez.
            raise CadSolidsError(
                'injector_orifices_exceed_cad_limit',
                f'part {ad!r}: more than MESH_MAX_INJECTOR_ORIFICES = '
                f'{MESH_MAX_INJECTOR_ORIFICES} holes; the part is not drawn '
                'rather than drilled with fewer holes than planned', part=ad)
        c, sn = math.cos(math.radians(egim)), math.sin(math.radians(egim))
        # Eğik silindirin ağzı da yüzü tam geçsin: pay + (d/2)·tan|θ|.
        pay = TOOL_OVERSHOOT_MM + 0.5 * dc * abs(sn) / c
        boy = (kalinlik + 2.0 * pay) / c
        for i in range(n):
            a = math.radians(faz) + 2.0 * math.pi * i / n
            r = R - pay * sn / c
            araclar.append(Solid.make_cylinder(
                dc / 2.0, boy,
                Plane(origin=(x1 + pay, r * math.cos(a), r * math.sin(a)),
                      z_dir=(-c, sn * math.cos(a), sn * math.sin(a)))))
    return araclar


def _build_revolve(part):
    """``revolve``: kapalı çokgen ``profile_rz_mm`` [x, r] X ekseni etrafında
    360°; ``holes`` varsa iki yüz arası delinir (tek boolean)."""
    from build123d import Axis, Face, Wire, revolve
    ad = _ad(part)
    geo = _geometri(part, ad)
    nok = [(float(x), float(r), 0.0) for x, r in geo['profile_rz_mm']]
    tel = Wire.make_polygon(nok, close=True)
    sekil = revolve(Face(tel), axis=Axis.X)
    xs = [p[0] for p in nok]
    araclar = _delikler(geo, (min(xs), max(xs)), ad)
    if araclar:
        sekil = sekil.cut(*araclar)
    return _hacim_denetimi(part, ad, _tek_kati(sekil, ad))


def _bspline_kenari(seg, ad):
    """``bspline_interp``: noktalardan geçen TEK B-spline (OCC
    ``GeomAPI_Interpolate``, nokta birleştirme toleransı lüle kontur
    kapısının ``CONTOUR_POINT_MERGE_MM``i). İsteğe bağlı ``start_tangent`` /
    ``end_tangent`` [dx, dr]: o uçta teğet yönü (konik lülenin G1 kuyruğu)."""
    from build123d import Edge
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TColgp import TColgp_Array1OfVec, TColgp_HArray1OfPnt
    from OCP.TColStd import TColStd_HArray1OfBoolean
    from hrma.engines.nozzle_design import CONTOUR_POINT_MERGE_MM
    nok = [(float(x), float(r)) for x, r in seg['points']]
    # Teğetin biçimi plan şemasında denetlendi (``validate_geometry``).
    teget = {uc: tuple(map(float, seg[uc])) for uc in
             ('start_tangent', 'end_tangent') if uc in seg}
    dizi = TColgp_HArray1OfPnt(1, len(nok))
    for i, (x, r) in enumerate(nok):
        dizi.SetValue(i + 1, gp_Pnt(x, r, 0.0))
    try:
        kurucu = GeomAPI_Interpolate(dizi, False, CONTOUR_POINT_MERGE_MM)
        if teget:
            vek = TColgp_Array1OfVec(1, len(nok))
            bayrak = TColStd_HArray1OfBoolean(1, len(nok))
            for i in range(len(nok)):
                v = None
                if i == 0:
                    v = teget.get('start_tangent')
                elif i == len(nok) - 1:
                    v = teget.get('end_tangent')
                bayrak.SetValue(i + 1, v is not None)
                vek.SetValue(i + 1, gp_Vec(v[0], v[1], 0.0) if v is not None
                             else gp_Vec(0.0, 0.0, 0.0))
            kurucu.Load(vek, bayrak, True)
        kurucu.Perform()
        tamam = kurucu.IsDone()
    except Exception:  # OCC Standard_ConstructionError (çakışık nokta)
        tamam = False
    if not tamam:
        raise CadSolidsError('curve_interpolation_failed',
                             f'part {ad!r}: the B-spline through the segment '
                             'points could not be interpolated', part=ad)
    return Edge(BRepBuilderAPI_MakeEdge(kurucu.Curve()).Edge())


#: Eğri kenarının eksen denetimi için örnek sayısı (kenar başına).
CURVE_AXIS_CHECK_SAMPLES = 64


def _kenar(seg, ad):
    """Plan kenarı (``line`` / ``arc`` 3 nokta / ``bspline_interp``) -> OCC
    kenarı. Eğri eksenin altına (r < 0) inerse dönel katı kendini keser:
    adlı ret."""
    from build123d import Edge
    from hrma.engines.nozzle_design import CONTOUR_POINT_MERGE_MM
    p = [(float(x), float(r), 0.0) for x, r in seg['points']]
    if seg['type'] == 'line':
        if len(p) != 2:
            raise CadSolidsError('curve_segment_invalid',
                                 f'part {ad!r}: a line segment needs '
                                 'exactly 2 points', part=ad)
        kenar = Edge.make_line(p[0], p[1])
    elif seg['type'] == 'arc':
        kenar = Edge.make_three_point_arc(p[0], p[1], p[2])
    else:
        kenar = _bspline_kenari(seg, ad)
    for k in range(CURVE_AXIS_CHECK_SAMPLES + 1):
        # Eksene DEĞEN kenar (r = 0, ör. kapak ekseni) geçerlidir; yuvarlama
        # payı lüle kontur kapısının birleştirme toleransı.
        if kenar.position_at(k / CURVE_AXIS_CHECK_SAMPLES).Y < \
                -CONTOUR_POINT_MERGE_MM:
            raise CadSolidsError('curve_crosses_axis',
                                 f'part {ad!r}: a profile edge goes below '
                                 'the revolution axis (r < 0)', part=ad)
    return kenar


def _donel_zarf(geo, ad):
    """``segments`` -> kapalı [x, r] profil -> X ekseni etrafında 360°."""
    from build123d import Axis, Face, Wire, revolve
    teller = Wire.combine([_kenar(seg, ad) for seg in geo['segments']])
    if len(teller) != 1 or not teller[0].is_closed:
        raise CadSolidsError('curve_profile_not_closed',
                             f'part {ad!r}: the profile edges do not form '
                             'one closed wire', part=ad)
    return _tek_kati(revolve(Face(teller[0]), axis=Axis.X), ad)


def _build_revolve_curve(part):
    """``revolve_curve``: kenar zincirinden dönel katı."""
    ad = _ad(part)
    return _hacim_denetimi(part, ad, _donel_zarf(_geometri(part, ad), ad))


def _build_channel_array(part):
    """``channel_array`` (CV-5): astar zarfı eksi N özdeş frezeli kanal."""
    from hrma.export.cad_jacket import build_channel_array
    from hrma.export.cad_visualization import MESH_MAX_INJECTOR_ORIFICES
    ad = _ad(part)
    geo = _geometri(part, ad)
    if geo['channels']['count'] > MESH_MAX_INJECTOR_ORIFICES:
        raise CadSolidsError(
            'channels_exceed_cad_limit',
            f'part {ad!r}: more channels than the CAD limit '
            f'{MESH_MAX_INJECTOR_ORIFICES}; the part is not drawn with fewer '
            'channels than planned', part=ad)
    sekil = build_channel_array(geo, lambda seg: _kenar(seg, ad))
    return _hacim_denetimi(part, ad, _tek_kati(sekil, ad))


def _build_extrude_section(part):
    """``extrude_section`` (CV-11): dolu silindir eksi port ilkelleri.

    İlkeller (daire / çokgen) üst üste binebilir; birleşimlerini tek boolean
    kurar. Portun tane ucuna açılan yüzünde takım taşırılır, içerideki
    (finocyl kanatçık başlangıcı) yüzde taşırılmaz."""
    from build123d import Face, Plane, Solid, Vector, Wire, extrude
    ad = _ad(part)
    geo = _geometri(part, ad)
    if any(q['type'] in ('path', 'helix_tube')
           for p in geo['ports'] for q in p['primitives']):
        from hrma.export.cad_hybrid_ports import build_grain_solid
        return build_grain_solid(part)
    x0, x1 = float(geo['x0_mm']), float(geo['x1_mm'])
    eksen = (1.0, 0.0, 0.0)
    govde = Solid.make_cylinder(float(geo['outer_radius_mm']), x1 - x0,
                                Plane(origin=(x0, 0.0, 0.0), z_dir=eksen))
    takimlar = []
    for port in geo['ports']:
        a, b = float(port['x0_mm']), float(port['x1_mm'])
        a -= TOOL_OVERSHOOT_MM if a == x0 else 0.0
        b += TOOL_OVERSHOOT_MM if b == x1 else 0.0
        for q in port['primitives']:
            if q['type'] == 'circle':
                y, z = q['center_mm']
                takimlar.append(Solid.make_cylinder(
                    float(q['r_mm']), b - a,
                    Plane(origin=(a, float(y), float(z)), z_dir=eksen)))
            else:
                yuz = Face(Wire.make_polygon(
                    [(a, float(y), float(z)) for y, z in q['points_mm']],
                    close=True))
                takimlar.append(extrude(yuz, amount=b - a,
                                        dir=Vector(*eksen)))
    return _hacim_denetimi(part, ad, _tek_kati(govde.cut(*takimlar), ad))


def _bekleyen(tur):
    def _kurucu(part):
        ad = _ad(part)
        raise KindNotImplementedError(
            'geometry_kind_not_implemented',
            f'part {ad!r}: geometry kind {tur!r} has no solid builder yet '
            f'(card {PENDING_KINDS[tur]}); it is not replaced by an empty or '
            'approximate solid', part=ad)
    _kurucu.__name__ = f'_build_{tur}_pending'
    return _kurucu


#: Geometri türü -> kurucu (B1 §2.4). Plan şemasının bugün yayımladığı
#: türler (``motor_assembly.GEOMETRY_KINDS``) kurulur; ötekiler kendi kartlarında
#: (``PENDING_KINDS``) gelene kadar adlı ``KindNotImplementedError`` verir.
#: v3.3 turbo/besleme türlerinin kancası da burasıdır (B1 §3.8).
KIND_BUILDERS = {
    'revolve': _build_revolve,
    'revolve_curve': _build_revolve_curve,
    'channel_array': _build_channel_array,
    'extrude_section': _build_extrude_section,
}
KIND_BUILDERS.update({tur: _bekleyen(tur) for tur in PENDING_KINDS})


# ---------------------------------------------------------------------------
# Plan -> katılar
# ---------------------------------------------------------------------------
def _plan_parcalari(plan):
    if not isinstance(plan, dict) or plan.get('schema') != SCHEMA_ID:
        raise CadSolidsError('plan_schema_invalid',
                             f'the plan must be a {SCHEMA_ID} object')
    if plan.get('status') != 'ok':
        raise CadSolidsError(
            'plan_not_drawable',
            'the plan status is not ok (not anchored); no solid is built on '
            'a plan that draws no parts')
    parcalar = plan.get('parts')
    if not isinstance(parcalar, list) or not parcalar:
        raise CadSolidsError('plan_parts_missing',
                             'the plan has no drawn parts')
    if list(PROFILE_AXES) != ['x', 'r']:  # şema sözleşmesi (B1 §2.4)
        raise CadSolidsError('plan_axes_changed',
                             'profile axes are not [x, r]')
    adlar = []
    for p in parcalar:
        if not isinstance(p, dict) or p.get('drawn') is not True:
            raise CadSolidsError('plan_part_not_drawn',
                                 'every plan part must be a drawn part '
                                 '(drawn = true)')
        ad = _ad(p)
        if ad in adlar:
            raise CadSolidsError('part_name_duplicate',
                                 f'part name {ad!r} appears twice; one node '
                                 'name per part', part=ad)
        adlar.append(ad)
    return parcalar


def _dugum_bekcisi(parcalar, katilar):
    """Çıktı düğümleri = plandaki çizilen parçalar (ad, sıra ve sayı).

    Kart CV-2 kalem 7: düğüm adı ≠ plan adı → ret; parça sayısı ≠ çizilen
    sayı → ret. Yeni bir tür kurucusu birden çok katı döndürür, bir parçayı
    atlar ya da adı değiştirirse dışa aktarım sessizce eksik çıkmaz."""
    plan_adlari = [p['name'] for p in parcalar]
    kati_sayisi = sum(len(k.solids()) for k in katilar.values())
    if len(katilar) != len(plan_adlari) or kati_sayisi != len(plan_adlari):
        raise CadSolidsError(
            'part_count_mismatch',
            f'{kati_sayisi} solids in {len(katilar)} nodes were built for '
            f'{len(plan_adlari)} drawn plan parts')
    if list(katilar) != plan_adlari:
        raise CadSolidsError('part_name_mismatch',
                             'the built node names are not the plan part '
                             'names in plan order')
    for ad, kati in katilar.items():
        if kati.label != ad:
            raise CadSolidsError('part_name_mismatch',
                                 f'node {ad!r} carries another label',
                                 part=ad)


def build_solids(plan):
    """Plan -> ``{name: Solid}`` (plan sırasıyla; adlar plan ``name``).

    Her katının ``label``'ı plan adı, ``color``'ı rolünün ``ROLE_COLORS``
    rengidir (XCAF ile STEP'e yazılır). Bilinmeyen ya da henüz kurulmayan
    tür, bozuk geometri ve plan hacmiyle uyuşmayan katı adlı rettir
    (``CadSolidsError`` / ``KindNotImplementedError``).
    """
    parcalar = _plan_parcalari(plan)
    katilar = {}
    for p in parcalar:
        ad = p['name']
        geo = p.get('geometry')
        tur = geo.get('kind') if isinstance(geo, dict) else None
        kurucu = KIND_BUILDERS.get(tur) if isinstance(tur, str) else None
        if kurucu is None:
            raise CadSolidsError('geometry_kind_unknown',
                                 f'part {ad!r}: geometry kind is not one of '
                                 f'{sorted(KIND_BUILDERS)}', part=ad)
        try:
            kati = kurucu(p)
        except CadSolidsError:
            raise
        except Exception as exc:  # OCC kuruluş hatası: ham hata değil adlı ret
            raise CadSolidsError(
                'part_build_failed',
                f'part {ad!r}: the {tur} solid could not be built '
                f'({type(exc).__name__})', part=ad) from None
        if kati is None:
            raise CadSolidsError('part_not_built',
                                 f'part {ad!r}: the {tur} builder returned '
                                 'no solid', part=ad)
        from build123d import Color
        kati.label = ad
        kati.color = Color(*_rol_rengi(p, ad))
        katilar[ad] = kati
    _dugum_bekcisi(parcalar, katilar)
    return katilar


def build_compound(plan, solids=None):
    """Tek ``Compound``: çocuklar plan sırasıyla katılar, kök adı
    ``assembly_root_name(plan)``. ``solids`` verilmezse ``build_solids``."""
    from build123d import Compound
    katilar = build_solids(plan) if solids is None else solids
    _dugum_bekcisi(_plan_parcalari(plan), katilar)
    return Compound(children=list(katilar.values()),
                    label=assembly_root_name(plan))


#: STEP başlığındaki üretici sistem adı (sabit; istemci metni girmez).
STEP_ORIGINATING_SYSTEM = 'HRMA cad_solids (build123d / OCCT)'


def _xde_belgesi(compound):
    """XCAF belgesi: düğüm adı (``TDataStd_Name``) + genel renk katmanı.

    build123d 0.11.1'in ``_create_xde``'si kullanılır (paket sürümü
    ``packaging/requirements_bundle.txt``te sabit). build123d'nin kendi
    ``export_step``'i KULLANILMAZ: aktarımdan ÖNCE başlığı
    ``APIHeaderSection_MakeHeader(0)`` ile yeniden kurduğu için şema satırı
    her zaman AP214'e döner (ölçüldü, kanıt dizini ``ap242_olcum.json``).
    """
    try:
        from build123d.exporters3d import _create_xde
    except ImportError:
        raise CadSolidsError(
            'step_writer_unavailable',
            'build123d does not provide the XCAF document builder this STEP '
            'writer needs (build123d 0.11.1 pinned in the bundle)') from None
    from build123d import Unit
    return _create_xde(compound, Unit.MM, auto_naming=True)


def write_step(compound, path, schema=STEP_SCHEMA_DEFAULT, document=None):
    """``Compound``'u STEP olarak ATOMİK yazar (XCAF: ad + renk katmanı).

    ``schema``: ``STEP_SCHEMAS`` anahtarı (``AP214`` | ``AP242``). OCC'nin
    ``write.step.*`` ayarları süreç geneli durumdur; yazım boyunca kilitli
    tutulur ve önceki değerlerine döndürülür. Başlık adı kök düğüm adıdır
    (``assembly_root_name``). ``document``: XCAF belgesini kuran işlev;
    montajda ``shared_solids.assembly_document`` (tekrar eden parça tek
    ürün), verilmezse ``_xde_belgesi``.
    """
    if schema not in STEP_SCHEMAS:
        raise CadSolidsError('step_schema_unknown',
                             f'STEP schema must be one of '
                             f'{sorted(STEP_SCHEMAS)}')
    from OCP.APIHeaderSection import APIHeaderSection_MakeHeader
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Interface import Interface_Static
    from OCP.Message import Message, Message_Gravity
    from OCP.STEPCAFControl import (STEPCAFControl_Controller,
                                    STEPCAFControl_Writer)
    from OCP.STEPControl import (STEPControl_Controller,
                                 STEPControl_StepModelType)
    from OCP.TCollection import TCollection_HAsciiString
    from OCP.XSControl import XSControl_WorkSession
    from hrma.export.export_workspace import atomic_produce

    for yazici in Message.DefaultMessenger_s().Printers():
        yazici.SetTraceLevel(Message_Gravity.Message_Fail)
    STEPControl_Controller.Init_s()
    STEPCAFControl_Controller.Init_s()
    ayarlar = (('write.step.schema', STEP_SCHEMAS[schema]),
               ('write.surfacecurve.mode', '1'),
               ('write.precision.mode', '0'))

    def _yaz(gecici):
        belge = (document or _xde_belgesi)(compound)
        yazici = STEPCAFControl_Writer(XSControl_WorkSession(), False)
        yazici.SetColorMode(True)
        yazici.SetNameMode(True)
        yazici.SetLayerMode(True)
        if not yazici.Transfer(belge, STEPControl_StepModelType
                               .STEPControl_AsIs):
            raise CadSolidsError('step_transfer_failed',
                                 'the assembly could not be transferred to '
                                 'the STEP model')
        baslik = APIHeaderSection_MakeHeader(yazici.Writer().Model())
        if baslik.IsDone():
            if compound.label:
                baslik.SetName(TCollection_HAsciiString(compound.label))
            baslik.SetOriginatingSystem(
                TCollection_HAsciiString(STEP_ORIGINATING_SYSTEM))
        if yazici.Write(gecici) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise CadSolidsError('step_write_failed',
                                 'the STEP file could not be written')

    with _STEP_SCHEMA_LOCK:
        onceki = [(ad, Interface_Static.CVal_s(ad)) for ad, _d in ayarlar]
        try:
            for ad, deger in ayarlar:
                Interface_Static.SetCVal_s(ad, deger)
            atomic_produce(path, _yaz)
        finally:
            for ad, deger in onceki:
                if deger is not None:
                    Interface_Static.SetCVal_s(ad, deger)
    return path

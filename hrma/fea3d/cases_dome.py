"""3B vaka: oksitleyici kubbesi ve giriş ağzı kesişimi (V310 PARÇA-FEA; F6b).

Soru: program kubbeyi UG-32(d) ile boyutlandırır (σ = P(D + 0,2t)/2t, deliksiz
kabuk) ve ağzı yalnız UG-37 alan defteriyle "yeterli" sayar; ağız kenarında
gerilme HESAPLAMAZ. Bu vaka motorun KENDİ STEP katılarından (kubbe L02, kubbe
flanşı L12-dome, girişler L04-ox-*) gmsh ağı kurar ve kenar gerilmesini verir.

GEOMETRİ: katılar ``assembly_solids`` ile üretilir, kaynaklar birleşik kabul
edilir (tam nüfuziyet), y = 0 ve z = 0 aynalarıyla çeyreğe kesilir (iki ağız ±y
eksenindedir). Giriş borusu kubbenin içine uzanır. CAD'de köşe yarıçapı yoktur;
``fillet_mm`` dış kaynak dibine beyanlı bir yarıçap ekler (keskin köşede kenar
gerilmesi ağla yakınsamaz). Torç borusunun deliği boş alınır (boru malzemesi başka, payı
sayılmaz: temkinli). 1 mm'lik bağlantı eteği (L13-stub) ve itki yükü yoktur.

YÜK: manifold basıncı ıslanan bütün yüzlerde; besleme hattı ucunda kapalı uç
çekmesi p·A_iç/A_metal. MESNET: kubbe flanşının oturma yüzü eksenel tutulu
(ön yüklü birleşim açılmaz), çapsal serbest.

HÜKÜM ÖLÇÜSÜ: kalınlık doğrusallaştırması (``linearize_nodal``) ağız
çevresinde ``phi`` açılarında üç yerde: kabukta dış kaynak dibi, kabukta iç
köşe, boru cidarında dış dip. Köşedeki nokta tepesi CAD'de yarıçap olmadığından
TEKİLDİR; ağla büyür ve hükme girmez.

ÇAPALAR (test): ince küre, 2:1 elipsoidal kubbe, silindir–silindir kesişimi
(WRC 113 / ORNL-Sub-2913-2 Tablo 5 fotoelastik modelleri).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from hrma.fea3d.elements_tet10 import (elasticity_matrix, shape_functions,
                                       von_mises)
from hrma.fea3d.mesh_gmsh import MM, mesh_step_solid
from hrma.fea3d.mesh_primitives import MeshPrimitiveError, Tet10Mesh
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)
from hrma.fea3d.recovery3d import nodal_patch2, recover_stresses
from hrma.fea3d.solve3d import load_vector, solve_static
from hrma.fea3d.surface import face_node_ids

__all__ = ['DomeCaseError', 'DomeCase', 'PHOTOELASTIC_INDICES',
           'WELD_TOE_RADIUS_MM', 'dome_case_from_engine',
           'junction_sections', 'weld_toe', 'toe_points',
           'linearize_nodal', 'write_dome_step', 'solid_to_step',
           'pressurised_mesh', 'solve_pressurised', 'solve_dome',
           'junction_solid', 'sphere_solid', 'ellipsoid_membrane',
           'ellipsoid_wedge',
           'thick_sphere_hoop']

#: Yayımlanmış en büyük gerilme indisleri σ_max/(P D_m/2t), silindir–silindir,
#: iç basınç, fotoelastik ölçüm: E. G. Rodabaugh, *Appropriate Nominal
#: Stresses for Use with ASME Code Pressure-Loading Stress Indices for
#: Nozzles*, ORNL/Sub/2913-2 (1976), Tablo 5 (kaynağı WRC Bülten 113, Leven
#: 1966); https://www.osti.gov/servlets/purl/7247043, 23 Ara 2026 okundu.
#: Alanlar: D/t ve d/D (kaynağın tanımıyla İÇ çaplar), s/S = (d/D)(t/t_n),
#: r1/t (iç köşe), r2/t (dış dip), ``index`` iç köşede boylamasına düzlemde
#: çevresel (yöneten) indis; anma gerilmesi P D_m/2t (D_m ortalama çap).
PHOTOELASTIC_INDICES = {
    'C-3A': {'D_t': 11.9, 'd_D': 0.20, 's_S': 1.01, 'r1_t': 0.55,
             'r2_t': 0.55, 'index': 3.0},
    'E-4': {'D_t': 12.5, 'd_D': 0.50, 's_S': 0.98, 'r1_t': 0.58,
            'r2_t': 0.46, 'index': 3.50},
}


#: Kalınlık çizgisinin kaynak dibinden uzaklığı / t: dip (hüküm) ve çeyrek et
#: (tekil uçtan uzak; ağ yakınsaması burada denetlenir).
STANDOFFS_T = (0.02, 0.25)
#: Nitelik kapısı kapanırsa denenen (boyut çarpanı, kısa kenar onarımı)
#: ikilileri, sırayla. 24 Ara 2026: Linux'ta altı çarpanın altısı da düştü
#: (gamma 0,000–0,001), macOS'ta ilki geçiyor; kusur boyutta değil kesişim
#: eğrisinin kalıntısında, bu yüzden ikinci deneme aynı boyutta onarımladır.
MESH_ATTEMPTS = ((1.0, False), (1.0, True), (0.95, True), (0.9, False),
                 (1.06, True), (0.85, False))
#: Boru ucunun kubbe içine uzatılması / kubbe eti (yalnız ağ için; beyanlı).
END_EXTENSION_T = 0.1
#: Dış kaynak dibinin kabul edilen yarıçapı [mm]. CAD'de yoktur; ölçü değil,
#: ekranda yazılan bir varsayımdır.
WELD_TOE_RADIUS_MM = 1.5
#: Boyun köşeden uzaklıkla büyümesi (yerel sıklaştırma).
REFINE_GROWTH = 0.35


class DomeCaseError(ValueError):
    """Vaka bu motordan kurulamıyor (neden metinde)."""


@dataclass(frozen=True)
class DomeCase:
    """Kubbe vakası [SI]. Bütün sayılar ``design_head`` çıktısıdır."""
    name: str
    pressure_pa: float
    radius_m: float
    skirt_m: float
    thickness_m: float
    port_circle_m: float
    port_bore_m: float
    port_od_m: float
    material: Material3D
    yield_pa: float
    allowable_pa: float
    program: dict = field(default_factory=dict)
    #: Boru cidarının ortası ((x, r) [m], x artan); boş: düz boru. Besleme
    #: borusu kubbeden uzakta daralır, delik ⟷ dış yüz ayrımı buradan.
    pipe_mid: tuple = ()


# ---------------------------------------------------------------------------
# CAD → STEP
# ---------------------------------------------------------------------------
def solid_to_step(solid, path, label):
    """Tek katıyı adıyla STEP'e yazar (mm)."""
    from build123d import export_step
    solid.label = label
    if not export_step(solid, str(path)):
        raise DomeCaseError('STEP yazılamadı')
    return str(path)


def _ceyrek(govde, kutu):
    """y ≥ 0, z ≥ 0 çeyreği."""
    from build123d import Align, Box
    k = govde & Box(*(2.0 * kutu,) * 3, align=(
        Align.CENTER, Align.MIN, Align.MIN))
    ks = k.solids()
    if len(ks) != 1:
        raise DomeCaseError(f'çeyrek {len(ks)} parçaya bölündü')
    return ks[0]


def dome_case_from_engine(results, name='dome'):
    """``/calculate_liquid`` yanıtı → (``DomeCase``, katı modeller)."""
    from hrma.analysis.part_manifold import Body, Missing, design_head
    from hrma.data.materials_db import get_material
    from hrma.export.assembly_full import (_head_takes_jacket_material,
                                           size_full_motor)
    from hrma.export.assembly_model import build_models
    try:
        # Çizilen kubbenin malzemesi ve ağzı: plan da aynı girdiyle kurar.
        h = design_head(Body(_head_takes_jacket_material(results), 'liquid'))
    except Missing as exc:
        raise DomeCaseError(f'kubbe tasarlanamadı: {exc}') from exc
    if h['port']['count'] != 2:
        raise DomeCaseError(f"{h['port']['count']} ağızlı kubbe: çeyrek "
                            'simetrisi yalnız iki ağız içindir')
    plan = size_full_motor(results, 'liquid')
    modeller = build_models(plan, drop_invalid=True)
    m = get_material(h['material_key'])
    mal = Material3D(E=float(m['elastic_modulus']), nu=float(
        m['poisson_ratio']), source=f"materials_db:{h['material_key']}")
    v = h['verdict']['load_cases']['steady']
    port = h['port']
    return DomeCase(
        name=name, pressure_pa=h['loads']['steady_Pa'],
        radius_m=h['radius_mm'] * MM, skirt_m=h['skirt_mm'] * MM,
        thickness_m=h['thickness_mm'] * MM,
        port_circle_m=port['circle_radius_mm'] * MM,
        port_bore_m=port['bore_mm'] * MM, port_od_m=port['od_mm'] * MM,
        material=mal, yield_pa=h['verdict']['yield_strength_MPa'] * 1e6,
        allowable_pa=h['allowable_Pa'],
        program={'stress_pa': v['stress_MPa'] * 1e6,
                 'yield_safety_factor': v['yield_safety_factor'],
                 'target': v['target'], 'required_mm': h['required_mm'],
                 'ug37_ledger': port['ledger'],
                 'ug37_ok': bool(port['ledger']['ok']),
                 'in_centre_zone': port['in_centre_zone']},
        pipe_mid=_boru_ortasi(modeller)), modeller


def _boru_ortasi(models):
    """L04-ox borusunun cidar ortası çizgisi, kaydın kesitinden."""
    ad = next((i for i in sorted(models) if i.startswith('L04-ox-')), None)
    if ad is None:
        return ()
    P = np.asarray(models[ad].record['geometry']['profile_rz_mm'], float) * MM
    return tuple((float(x), float(0.5 * (P[P[:, 0] == x][:, 1].min()
                                         + P[P[:, 0] == x][:, 1].max())))
                 for x in np.unique(P[:, 0]))


def _flans_halkasi(case, model):
    """Kubbe flanşı, kubbenin eti İÇİNE uzatılmış iç yüzle.

    CAD'in flanşı kubbenin dış yüzünü 25 noktalı kırıkla izler, kubbe ise
    eğridir: birleşimde mikron ölçekli mercek boşlukları kalır ve gmsh ağ
    kuramaz (PLC hatası, ölçüldü). Kaynak o arayüzü zaten doldurur; bu yüzden
    flanşın kesiti aynı dış ölçülerle, iç kenarı kubbe etinin ortasında
    kurulur. Cıvata delikleri kayıttan aynen kesilir."""
    from build123d import Axis, Face, Polyline, Pos, Rot, Cylinder, Wire, \
        Vector, revolve
    pr = np.asarray(model.record['geometry']['profile_rz_mm'], dtype=float)
    R, t = case.radius_m / MM, case.thickness_m / MM
    x_arka, r_dis = float(pr[:, 0].min()), float(pr[:, 1].max())
    r_ic = float(pr[pr[:, 0] == x_arka][:, 1].min())
    # flanş deliğinin kubbe etinin ortasına girdiği eksenel yer
    if case.skirt_m:
        raise DomeCaseError('etekli kubbe için flanş kesiti kurulmadı')
    f = np.linspace(1e-6, math.pi / 2, 2000)
    n = np.column_stack([-R * np.sin(f), R / 2 * np.cos(f)])
    n /= np.linalg.norm(n, axis=1)[:, None]
    orta = np.column_stack([-R / 2 * np.sin(f), R * np.cos(f)]) + 0.5 * t * n
    k = int(np.argmin(np.abs(orta[:, 1] - r_ic)))
    if not orta[k, 0] > x_arka:
        raise DomeCaseError('flanş kubbenin etine değmiyor')
    # tabanda daha içeri: kubbenin conta oluğu (L15-2) da dolar; oluk bu
    # vakada yoktur (beyanlı, halkanın yanında payı küçüktür)
    ara = orta[1:k:max(1, k // 6)]
    ara = ara[ara[:, 0] < -0.5 * t]
    pts = [(0.0, R + 0.2 * t), (-0.45 * t, R + 0.2 * t), *map(tuple, ara),
           (orta[k, 0], r_ic),
           (x_arka, r_ic), (x_arka, r_dis), (0.0, r_dis)]
    yuz = Face(Wire(Polyline(*[Vector(x, r, 0) for x, r in pts],
                             close=True).edges()))
    g = revolve(yuz, Axis.X, 360.0)
    for h in model.holes:
        a = math.radians(h.angle_deg)
        g -= Pos(x_arka / 2, h.ring_r * math.cos(a), h.ring_r * math.sin(
            a)) * Rot(0, 90, 0) * Cylinder(h.d / 2, 3 * abs(x_arka))
    return g.solids()[0]


def write_dome_step(case: DomeCase, models, path, fillet_mm=None):
    """Motorun katılarını birleştirip çeyreğe keser, STEP yazar.

    ``fillet_mm``: DIŞ kaynak dibinin (boru dışı ⟷ kubbe dış yüzü) yarıçapı;
    CAD'de yoktur, varsayımdır. İç köşe keskin kalır: orada boru kubbenin
    içinden yalnız ``END_EXTENSION_T``·t kadar çıkar ve ondan büyük yarıçap
    çizilemez (OCC çöküyordu: 1,5 mm yarıçap, 0,6 mm çıkıntı)."""
    from hrma.export.assembly_solids import build_part_solid
    adlar = ['L02', 'L12-dome'] + sorted(
        i for i in models if i.startswith('L04-ox-'))
    eksik = [i for i in adlar if i not in models]
    if eksik:
        raise DomeCaseError(f'katı modeli yok: {eksik}')
    govde = _flans_halkasi(case, models['L12-dome'])
    for i in adlar:
        if i == 'L12-dome':
            continue
        k = build_part_solid(models[i])
        k = k[0] if isinstance(k, (list, tuple)) else k
        govde = govde.fuse(k)
        if isinstance(govde, (list, tuple)):
            govde = govde[0]
    # Boru ucu tam kubbe yüzeyine teğet başlar: ağzın kubbe kenarına bakan
    # yanında yüksekliği sıfıra inen hilal kalır ve eleman bozulur. Uç
    # 0,1·t uzatılır (en küçük bant yüksekliği; beyanlı).
    from build123d import Cylinder, Pos, Rot
    ek = END_EXTENSION_T * case.thickness_m / MM
    x0 = max(float(np.asarray(models[i].record['geometry']['profile_rz_mm'])
                   [:, 0].max()) for i in adlar if i.startswith('L04'))
    for sg in (1.0, -1.0):
        yer = Pos(x0, sg * case.port_circle_m / MM, 0) * Rot(0, 90, 0)
        govde = govde.fuse(yer * (
            Cylinder(case.port_od_m / 2 / MM, 2 * ek)
            - Cylinder(case.port_bore_m / 2 / MM, 2 * ek)))
        if isinstance(govde, (list, tuple)):
            govde = govde[0]
    ks = govde.solids()
    if len(ks) != 1:
        raise DomeCaseError(f'kaynaklı kubbe {len(ks)} parça kaldı')
    q = _ceyrek(ks[0], 400.0)
    if fillet_mm:
        # Birleştirmenin bellekteki kenarları parça parçadır; STEP'ten geri
        # okunan katıda kesişme eğrisi tek kenardır ve yuvarlatma tutar.
        from build123d import import_step
        solid_to_step(q, path, 'DOME')
        q = _dis_dip_yuvarla(case, import_step(str(path)).solids()[0],
                             float(fillet_mm))
    return solid_to_step(q, path, 'DOME')


def _dis_dip_yuvarla(case, q, yaricap):
    """Boru dış yüzü ile kubbenin DIŞ yüzünün kesişme eğrisini yuvarlar."""
    R, y0 = case.port_od_m / 2 / MM, case.port_circle_m / MM

    def dis_yuzde(p):
        x = float(_dis_yuz_x(case, math.hypot(p.Y, p.Z) * MM)[0]) / MM
        return abs(math.hypot(p.Y - y0, p.Z) - R) < 1e-2 and \
            abs(p.X - x) < 0.02 * case.thickness_m / MM
    dis = [e for e in q.edges() if all(
        dis_yuzde(e @ v) for v in (0.0, 0.3, 0.7, 1.0))]
    if not dis:
        raise DomeCaseError('dış kaynak dibi eğrisi bulunamadı')
    ks = q.fillet(yaricap, dis).solids()
    if len(ks) != 1 or not ks[0].is_valid:
        raise DomeCaseError('kaynak dibi yuvarlatılamadı')
    return ks[0]


def _dis_yuz_x(case, rr):
    """Kubbe dış yüzünün yarıçapı ``rr`` olan yerinde x ve dx/dr [m]."""
    R, b0, t = case.radius_m, case.radius_m / 2, case.thickness_m
    o = np.linspace(1e-6, math.pi / 2, 4001)
    n = np.column_stack([-R * np.sin(o), b0 * np.cos(o)])
    n /= np.linalg.norm(n, axis=1)[:, None]
    x = -case.skirt_m - b0 * np.sin(o) + t * n[:, 0]
    r = R * np.cos(o) + t * n[:, 1]
    x_, r_ = x[::-1], r[::-1]
    egim = np.gradient(x_, r_)
    return np.interp(rr, r_, x_), np.interp(rr, r_, egim)


def weld_toe(case: DomeCase, phi_deg, fillet_m):
    """Dış köşeden yayın değme noktalarına uzaklık [m]: (port ekseninden dışa
    doğru kubbe üstünde, port ekseni boyunca boru üstünde).

    Boru ile kubbe dış yüzü arasındaki açı β ise değme ``r / tan(β/2)``
    ötededir (iki doğruya teğet yay); β port eksenini içeren düzlemde."""
    a = math.radians(phi_deg)
    ro = case.port_od_m / 2
    y, z = case.port_circle_m + ro * math.cos(a), ro * math.sin(a)
    rr = math.hypot(y, z)
    _, egim = _dis_yuz_x(case, rr)
    # port ekseninden dışa doğru gidince kubbe yarıçapının değişimi
    m = float(egim) * (y * math.cos(a) + z * math.sin(a)) / rr
    beta = math.pi / 2 + math.atan(m)       # boru −x yönünde uzanır
    boy = fillet_m / math.tan(beta / 2)
    return boy * math.cos(math.atan(m)), boy


def toe_points(case: DomeCase, fillet_m=0.0, count=181):
    """Dış kaynak dibinin ve iç köşenin noktaları (yerel sıklaştırma için)."""
    P = []
    for f in np.linspace(0.0, 180.0, count):
        a = math.radians(f)
        ro = case.port_od_m / 2
        for ek in (0.0, weld_toe(case, f, fillet_m)[0] if fillet_m else 0.0):
            y = case.port_circle_m + (ro + ek) * math.cos(a)
            z = (ro + ek) * math.sin(a)
            P.append((float(_dis_yuz_x(case, math.hypot(y, z))[0]), y, z))
    return np.asarray(P)


# ---------------------------------------------------------------------------
# Çapa katıları (mm)
# ---------------------------------------------------------------------------
def sphere_solid(r_i, r_o):
    """Küre kabuğunun sekizde biri."""
    from build123d import Align, Box, Sphere
    k = (Sphere(r_o) - Sphere(r_i)) & Box(*(3 * r_o,) * 3, align=(
        Align.MIN,) * 3)
    return k.solids()[0]


def ellipsoid_membrane(a, t, p, r):
    """2:1 elipsoidal kubbede zar gerilmeleri (σ_φ, σ_θ), iç yüz elipsi a,
    a/2. Dönel kabuk dengesi (Timoshenko & Woinowsky-Krieger, *Theory of
    Plates and Shells*, böl. 14): σ_φ = p R2/2t, σ_φ/R1 + σ_θ/R2 = p/t.
    Eğrilikler orta yüzeyde, basınç İÇ yüzde alınır (küredeki
    p r_i²/(r_o² − r_i²) ile aynı denge)."""
    b = a / 2.0
    co = r / a
    k = math.hypot(a * math.sqrt(1 - co**2), b * co)
    I1, I2 = k**3 / (a * b), a * k / b                # iç yüz eğrilikleri
    R1, R2 = I1 + t / 2, I2 + t / 2
    sf = p * I2**2 / (2 * t * R2)
    return sf, R2 * (p / t * (I1 / R1) * (I2 / R2) - sf / R1)


def ellipsoid_wedge(a, t, h, r_bore, beta_deg=4.0):
    """İnce 2:1 kubbenin açısal dilimi (kesit üçgenleri + süpürme). gmsh yolu
    tepe kutbunda takıldığından çapa bu ağla koşar; kutupta ``r_bore``
    yarıçaplı küçük bir delik kalır (okuma yeri ondan uzaktadır)."""
    from hrma.fea3d.cases_channel_wall import Seg, extrude, planar_mesh
    b = a / 2.0
    f = np.linspace(0.0, math.acos(r_bore / a), int(1.3 * a / h) + 2)
    ic = np.column_stack([-b * np.sin(f), a * np.cos(f)])
    n = np.column_stack([-a * np.sin(f), b * np.cos(f)])
    dis = ic + t * n / np.linalg.norm(n, axis=1)[:, None]
    P = [tuple(q) for q in ic] + [tuple(q) for q in dis[::-1]]
    m = len(f)
    et = ['WET'] * (m - 1) + ['BORE'] + ['OUT'] * (m - 1) + ['BASE']
    pm = planar_mesh([[Seg(P[i], P[(i + 1) % len(P)], et[i])
                       for i in range(len(P))]],
                     lambda x: np.full(x.shape[0], float(h)))
    be = math.radians(beta_deg)
    return extrude(pm, np.linspace(0, be, 2), transform=lambda X: np.
                   column_stack([X[:, 0], X[:, 1] * np.cos(X[:, 2]),
                                 X[:, 1] * np.sin(X[:, 2])])), be


def junction_solid(D_m, t, d_m, t_n, r1, r2, L_run, L_br):
    """Silindir–silindir kesişimi (ana eksen x, dal ekseni y), çeyrek:
    x ≥ 0, z ≥ 0; alt yarı dahil. ``r1`` iç köşe, ``r2`` dış dip yarıçapı."""
    from build123d import Align, Box, Cylinder, Rot
    Ro, Ri = (D_m + t) / 2, (D_m - t) / 2
    ro, ri = (d_m + t_n) / 2, (d_m - t_n) / 2
    yat = Rot(0, 90, 0)
    dik = Rot(-90, 0, 0)
    alt = (Align.CENTER, Align.CENTER, Align.MIN)
    dis = yat * Cylinder(Ro, 2 * L_run) + dik * Cylinder(
        ro, Ro + L_br, align=alt)
    if r2:
        ken = [e for e in dis.edges() if _kesisim(e, Ro, ro)]
        dis = dis.fillet(r2, ken)
    ic = yat * Cylinder(Ri, 2 * L_run) + dik * Cylinder(
        ri, Ro + L_br, align=alt)
    if r1:
        ken = [e for e in ic.edges() if _kesisim(e, Ri, ri)]
        ic = ic.fillet(r1, ken)
    k = (dis - ic) & Box(3 * L_run, 6 * (Ro + L_br), 6 * Ro, align=(
        Align.MIN, Align.CENTER, Align.MIN))
    ks = k.solids()
    if len(ks) != 1:
        raise DomeCaseError(f'kesişim katısı {len(ks)} parça')
    return ks[0]


def _kesisim(e, R, r):
    """Kenar iki silindirin (yarıçap R ekseni x, r ekseni y) kesişimi mi?"""
    pp = [e @ q for q in (0.05, 0.35, 0.65, 0.95)]
    return all(abs(math.hypot(p.Y, p.Z) - R) < 1e-3 * R and abs(math.hypot(
        p.X, p.Z) - r) < 1e-3 * R and p.Y > 0 for p in pp)


def thick_sphere_hoop(p, r_i, r_o, r):
    """Kalın küre (Lamé) çevresel gerilmesi: p r_i³ (2r³ + r_o³) /
    (2 r³ (r_o³ − r_i³)) (Timoshenko & Goodier §142; küresel kap)."""
    return p * r_i**3 * (2 * r**3 + r_o**3) / (2 * r**3
                                               * (r_o**3 - r_i**3))


# ---------------------------------------------------------------------------
# Ağ ve çözüm
# ---------------------------------------------------------------------------
def pressurised_mesh(path, part, *, wet, planes, h_max_m, n_through,
                     h_min_m=None, max_nodes=200_000, ends=None,
                     refine=None):
    """STEP → tet10 ağ + ``WET`` yüz grubu + düzlem düğüm grupları.

    ``wet(X)``: yüz üçgeni ağırlık merkezlerinden (k, 3) → bool; bir CAD
    yüzü ya bütünüyle ıslaktır ya kuru (karışıksa hata). ``planes``:
    {ad: (eksen, değer)}; ``ends``: {ad: (eksen, değer)} yüz grupları."""
    # gmsh'in nitelik kapısı bazı boyutlarda tek elemanla kapanıyor (kesişim
    # köşesi). Kapı gevşetilmez: boyut birkaç yüzde oynatılıp yeniden kurulur,
    # hangi çarpanla geçtiği ``info['size_factor']``e yazılır.
    from hrma.fea3d.mesh_gmsh import MeshQualityError
    son = None
    for c, onar in MESH_ATTEMPTS:
        try:
            me = mesh_step_solid(
                path, part, h_max_m=c * h_max_m, n_through=n_through,
                h_min_m=None if h_min_m is None else c * h_min_m,
                max_nodes=max_nodes, heal=onar,
                refine=None if refine is None else (
                    refine[0], c * refine[1], refine[2]))
            me.info['size_factor'] = c
            break
        except MeshQualityError as exc:
            son = exc
    else:
        raise son
    gr = dict(me.groups)
    islak = []
    X = me.nodes
    olcek = float(np.linalg.norm(np.ptp(X, axis=0)))
    duz = {ad: [] for ad in {**planes, **(ends or {})}}
    for ad, g in me.groups.items():
        if not ad.startswith('S_'):
            continue
        dn = face_node_ids(me.elems, g[1])
        C = X[dn[:, :3]].mean(axis=1)
        for dad, (eks, deg) in {**planes, **(ends or {})}.items():
            if np.all(np.abs(X[dn][:, :, eks] - deg) < 1e-7 * olcek):
                duz[dad].append(g[1])
                break
        else:
            w = np.asarray(wet(C))
            if 0.02 < w.mean() < 0.98:
                raise DomeCaseError(f'{ad}: yüzün %{100 * w.mean():.0f}\'i '
                                    'ıslak — sınıflandırılamadı')
            if w.mean() > 0.5:
                islak.append(g[1])
    if not islak:
        raise DomeCaseError('ıslanan yüz bulunamadı')
    gr['WET'] = ('face', np.concatenate(islak))
    for ad, l in duz.items():
        if not l:
            raise DomeCaseError(f'{ad}: düzlemde CAD yüzü yok')
        f = np.concatenate(l)
        gr[ad] = ('face', f)
        gr['N_' + ad] = ('node', np.unique(face_node_ids(me.elems, f)))
    gr['N_WET'] = ('node', np.unique(face_node_ids(me.elems, gr['WET'][1])))
    return Tet10Mesh(X, me.elems, gr, me.generator, me.params, me.info)


def _yuz_alani(mesh, ad):
    from hrma.fea3d.surface import face_triangles
    T = mesh.nodes[face_triangles(mesh.elems, mesh.groups[ad][1])]
    T = T.reshape(-1, 3, 3)
    return float(0.5 * np.linalg.norm(np.cross(
        T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1).sum())


def solve_pressurised(mesh, material, pressure, bcs, tractions=(),
                      max_dof=None, method='auto'):
    """Basınçlı parça. ``bcs``: ((ad, düğüm grubu, eksenler), …);
    ``tractions``: ((yüz grubu, dışa çekme [Pa]), …)."""
    gr = {k: (g if isinstance(g, Group) else Group(g[0], g[1]))
          for k, g in mesh.groups.items() if not k.startswith(('S_', 'N_S_'))}
    yuk = [PressureLoad('p', 'WET', pressure)] + [
        PressureLoad(f't_{ad}', ad, -s) for ad, s in tractions]
    m = Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10',
        groups=gr, materials={'part': material}, sections={'ALL': 'part'},
        steps=(Step('load', 'static', tuple(y.name for y in yuk),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=mesh.generator, mesh_params=mesh.params,
        bcs=tuple(DisplacementBC(a, g, d) for a, g, d in bcs),
        loads=tuple(yuk))
    r = solve_static(m, method=method, max_dof=max_dof)
    f = recover_stresses(
        m.nodes, m.elements, r.displacement, elasticity_matrix(
            material.E, material.nu)[None], np.zeros(m.n_elems, dtype=int),
        method='average')
    F = load_vector(m, m.steps[0]).reshape(-1, 3)
    olc = float(np.abs(F).sum())
    denge = float(np.linalg.norm(F.sum(axis=0) + r.reaction.sum(axis=0))
                  / olc)
    return m, r, f, {'n_dof': m.n_dof, 'method': r.info['method'],
                     'residual_rel': r.info['residual_rel'],
                     'equilibrium_rel_error': denge,
                     'displacement_max_m': float(np.max(np.linalg.norm(
                         r.displacement, axis=1))),
                     **{k: mesh.info[k] for k in (
                         'volume_deviation', 'min_gamma',
                         'min_scaled_jacobian', 'through_fraction_ge_n',
                         'size_factor')}}


def linearize_nodal(model, nodal, P0, P1, segments=12, gauss=3):
    """Düğüm ortalamalı alandan kalınlık doğrusallaştırması (von Mises zar,
    zar + eğilme; ``linearize_scl`` ile aynı tanım: eğilme yalnız çizgiye dik
    üç bileşende).

    ``linearize_scl`` eleman içi HAM gerilmeyi okur; keskin kaynak dibinde
    (tekil uç) eğilme payı ağdan ağa %7 oynuyordu (ölçüldü), düğüm alanıyla
    %2. Zar payı ikisinde aynıdır. Ağ dışındaki nokta → ``None``."""
    from hrma.fea3d.verdict3d import _bul
    d = P1 - P0
    n = d / np.linalg.norm(d)
    y = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    a = np.cross(n, y)
    a /= np.linalg.norm(a)
    Q = np.stack([n, a, np.cross(n, a)])
    gx, gw = np.polynomial.legendre.leggauss(gauss)
    s = np.linspace(0, 1, segments + 1)
    M, B = np.zeros((3, 3)), np.zeros((3, 3))
    for u, v in zip(s[:-1], s[1:]):
        for x_, w_ in zip(gx, gw):
            x, w = 0.5 * (u + v) + 0.5 * (v - u) * x_, 0.5 * (v - u) * w_
            bul = _bul(model, P0 + x * d)
            if not bul:
                return None
            q = np.mean([shape_functions(xi)[0][0] @ nodal[
                model.elements[e]] for e, xi in bul], axis=0)
            T = Q @ np.array([[q[0], q[3], q[4]], [q[3], q[1], q[5]],
                              [q[4], q[5], q[2]]]) @ Q.T
            M += w * T
            B += 3 * w * (1 - 2 * x) * T
    B[0] = B[:, 0] = 0.0

    def vm(T):
        return float(von_mises(np.array([T[0, 0], T[1, 1], T[2, 2], T[0, 1],
                                         T[0, 2], T[1, 2]])))
    return vm(M), max(vm(M + B), vm(M - B))


def junction_sections(case: DomeCase, mesh, nodal, phis, fillet_m=0.0):
    """Ağız çevresinde kalınlık çizgileri: kabuk dış dip, kabuk iç köşe, boru
    cidarı; her biri köşeden ``STANDOFFS_T``·t uzakta (ilki dipte).
    ``fillet_m`` > 0: dış dip, yayın kubbeye değdiği yerdir (``weld_toe``)."""
    from types import SimpleNamespace
    m = SimpleNamespace(nodes=mesh.nodes, elements=mesh.elems)
    R, b0, sk, t = (case.radius_m, case.radius_m / 2, case.skirt_m,
                    case.thickness_m)
    y0, rb, ro = case.port_circle_m, case.port_bore_m / 2, case.port_od_m / 2
    tn = ro - rb

    def dis_nokta(o):
        """İç elipsin o parametresindeki noktası ve dış normali."""
        n = np.array([-R * math.sin(o), b0 * math.cos(o)])
        return np.array([-sk - b0 * math.sin(o), R * math.cos(o)]), \
            n / np.linalg.norm(n)

    def dis_yuz(rr):
        """Dış yüzün yarıçapı rr olan yerinin parametresi."""
        lo, hi = 1e-6, math.pi / 2
        for _ in range(60):
            o = 0.5 * (lo + hi)
            p, n = dis_nokta(o)
            lo, hi = (o, hi) if p[1] + t * n[1] > rr else (lo, o)
        return 0.5 * (lo + hi)
    out = []
    for fi in phis:
        a = math.radians(fi)
        dip, boru = weld_toe(case, fi, fillet_m) if fillet_m else (0.0,
                                                                  0.0)
        for e in STANDOFFS_T:
            for yer in ('shell_outer_toe', 'shell_inner_corner',
                        'nozzle_wall'):
                ro_ = ro + (0.0 if yer == 'nozzle_wall' else e * t + (
                    dip if yer == 'shell_outer_toe' else 0.0))
                y = y0 + ro_ * math.cos(a)
                z = max(ro_ * math.sin(a), 1e-6 * R)
                rr = math.hypot(y, z)
                yo = np.array([y, z]) / rr
                o = math.acos(min(rr / R, 1.0)) \
                    if yer == 'shell_inner_corner' else dis_yuz(rr)
                p, n = dis_nokta(o)
                q = p + t * n
                if yer == 'nozzle_wall':
                    P0, P1 = (np.array([
                        q[0] - e * tn - boru, y0 + v * math.cos(a), max(
                            v * math.sin(a), 1e-6 * R)]) for v in (rb, ro))
                else:
                    P0 = np.array([p[0], *(p[1] * yo)])
                    P1 = np.array([q[0], *(q[1] * yo)])
                sat = {'phi_deg': fi, 'where': yer, 'standoff_t': e,
                       'start_m': P0.tolist(), 'end_m': P1.tolist()}
                d = P1 - P0
                s = linearize_nodal(m, nodal, P0 + 2e-3 * d, P1 - 2e-3 * d)
                if s is None:
                    sat['skipped'] = 'line leaves the solid'
                else:
                    sat['membrane_vm_pa'], sat['mb_vm_pa'] = s
                out.append(sat)
    return out


def solve_dome(case: DomeCase, step_path, *, h_max_m, n_through,
               h_min_m=None, phis=(0, 30, 60, 90, 120, 150, 180),
               max_dof=None, max_nodes=200_000, fillet_mm=None,
               h_toe_m=None):
    """Kubbeyi çöz; ``summary``: kenar SCL'leri ve programla kıyas.

    ``fillet_mm``: STEP'in dış kaynak dibi yarıçapı (``write_dome_step`` ile
    aynı); ``h_toe_m``: dipteki eleman boyu."""
    kose = (fillet_mm or 0.0) * MM
    R, b0, sk = case.radius_m, case.radius_m / 2, case.skirt_m
    y0, rb = case.port_circle_m, case.port_bore_m / 2
    pay = 2e-3 * R

    def wet(C):
        x, y, z = C.T
        r = np.hypot(y, z)
        kub = (r <= R + pay) & (x <= pay) & (
            np.where(x >= -sk, 0.0, (x + sk) / (b0 + pay))**2
            + (r / (R + pay))**2 <= 1.0)
        orta = np.interp(x, *np.transpose(case.pipe_mid)) \
            if case.pipe_mid else rb + pay
        return kub | ((np.hypot(y - y0, z) <= orta) & (x <= pay))
    from hrma.fea3d.mesh_gmsh import step_solids
    X0 = step_solids(step_path)[0]['bbox_m'][0]
    me = pressurised_mesh(
        step_path, 'DOME', wet=wet, planes={'SYM_Y': (1, 0.0), 'SYM_Z': (
            2, 0.0)}, ends={'SEAT': (0, 0.0), 'LINE': (0, X0)},
        h_max_m=h_max_m, h_min_m=h_min_m, n_through=n_through,
        max_nodes=max_nodes, refine=None if h_toe_m is None else (
            toe_points(case, kose), h_toe_m, REFINE_GROWTH))
    # besleme hattı ucu: kapalı uç çekmesi p·A_iç/A_metal (yarım ağız)
    Am = _yuz_alani(me, 'LINE')
    dn = me.nodes[me.groups['N_LINE'][1]]
    r_uc = float(np.min(np.hypot(dn[:, 1] - y0, dn[:, 2])))
    cek = case.pressure_pa * 0.5 * math.pi * r_uc**2 / Am
    m, r, f, bil = solve_pressurised(
        me, case.material, case.pressure_pa,
        (('seat', 'N_SEAT', (0,)), ('sy', 'N_SYM_Y', (1,)),
         ('sz', 'N_SYM_Z', (2,))), (('LINE', cek),), max_dof=max_dof)
    satir = junction_sections(case, me, f.nodal, phis, kose)
    gec = [q for q in satir if 'mb_vm_pa' in q]
    if not gec:
        raise DomeCaseError('hiçbir kalınlık çizgisi okunamadı')
    zar = max(gec, key=lambda q: q['membrane_vm_pa'])
    zeg = max((q for q in gec if q['standoff_t'] == STANDOFFS_T[0]),
              key=lambda q: q['mb_vm_pa'])
    zey = max((q for q in gec if q['standoff_t'] == STANDOFFS_T[1]),
              key=lambda q: q['mb_vm_pa'])
    vm = von_mises(f.nodal)
    i = int(np.argmax(vm))
    P = case.program['stress_pa']
    bil.update({
        'scl': satir, 'membrane_max': zar, 'mb_max': zeg,
        'mb_quarter_t_max': zey,
        'program_stress_pa': P,
        'membrane_vs_program_pct': 100 * (zar['membrane_vm_pa'] / P - 1),
        'mb_vs_program_pct': 100 * (zeg['mb_vm_pa'] / P - 1),
        'mb_quarter_vs_program_pct': 100 * (zey['mb_vm_pa'] / P - 1),
        'yield_sf_membrane': case.yield_pa / zar['membrane_vm_pa'],
        'yield_sf_mb': case.yield_pa / zeg['mb_vm_pa'],
        'peak_vm_pa': float(vm[i]), 'peak_xyz_m': me.nodes[i].tolist(),
        'peak_note': 'sharp corner: singular, grows with mesh, not a '
                     'verdict', 'line_end_traction_pa': cek,
        'fillet_mm': fillet_mm})
    return {'summary': bil, 'mesh': me, 'model': m, 'result': r, 'field': f,
            'von_mises': vm}


def peak_principal(model, field_, nodes_ids):
    """Verilen düğümlerde en büyük asal gerilme (iki halkalı yama)."""
    s, _ = nodal_patch2(model.nodes, model.elements, field_.gauss,
                        field_.gauss_xyz, field_.nodal, only=nodes_ids)
    s = s[nodes_ids]
    T = np.empty((len(s), 3, 3))
    for k, (i, j) in enumerate(((0, 0), (1, 1), (2, 2), (0, 1), (0, 2),
                                (1, 2))):
        T[:, i, j] = T[:, j, i] = s[:, k]
    w = np.linalg.eigvalsh(T)[:, -1]
    k = int(np.argmax(w))
    return float(w[k]), model.nodes[nodes_ids[k]]


__all__ += ['peak_principal', 'MeshPrimitiveError']


#: Parça adları (kullanıcı metni).
PART_NAMES = {
    'dome': ('Oksitleyici kubbesi, giriş ağzı kenarı',
             'Oxidizer dome, inlet port edge'),
    'plate': ('Enjektör plakası (30 mm, kademeli)',
              'Injector plate (30 mm, stepped)'),
    'gimbal_lug': ('Gimbal dış kulağı', 'Gimbal outer lug')}


def verdict_row(part, program_pa, fea_pa, yield_pa, target_sf) -> dict:
    """Parça FEA'sının tek satırlık hükmü (TR/EN birlikte).

    ``difference_pct`` = 100·(σ_3B/σ_program − 1); pozitif → program gerilmeyi
    düşük gösteriyor. ``safe_side`` yalnız GERİLME karşılaştırmasıdır;
    ``meets_target`` 3B gerilmenin akmaya göre hedef emniyeti tutup
    tutmadığıdır. İkisi ayrı söylenir (düşük göstermek tehlike demek değil)."""
    if part not in PART_NAMES:
        raise DomeCaseError(f'bilinmeyen parça {part!r}')
    v = [float(x) for x in (program_pa, fea_pa, yield_pa, target_sf)]
    if not all(math.isfinite(x) and x > 0 for x in v):
        raise DomeCaseError('gerilme, akma ve hedef pozitif sonlu olmalı')
    prog, fea, sy, hedef = v
    fark, sf = 100.0 * (fea / prog - 1.0), sy / fea
    guvenli, tutar = fark <= 0.0, sf >= hedef
    tr, en = PART_NAMES[part]
    return {
        'part': part, 'program_mpa': prog / 1e6, 'fea_mpa': fea / 1e6,
        'difference_pct': fark, 'yield_safety_factor': sf,
        'target_safety_factor': hedef, 'safe_side': guvenli,
        'meets_target': tutar,
        'text': {
            'tr': (f'{tr}: 3B hesap {fea / 1e6:.0f} MPa, program '
                   f'{prog / 1e6:.0f} MPa ({fark:+.0f} %). Program '
                   f'{"güvenli tarafta" if guvenli else "gerilmeyi düşük gösteriyor"}'
                   f'; 3B gerilmeyle akma emniyeti {sf:.2f}, hedef '
                   f'{hedef:.2f} {"tutuyor" if tutar else "TUTMUYOR"}.'),
            'en': (f'{en}: 3D analysis {fea / 1e6:.0f} MPa, program '
                   f'{prog / 1e6:.0f} MPa ({fark:+.0f} %). The program is '
                   f'{"on the safe side" if guvenli else "showing too low a stress"}'
                   f'; yield safety factor with the 3D stress {sf:.2f}, '
                   f'target {hedef:.2f} {"met" if tutar else "NOT met"}.')}}


__all__ += ['PART_NAMES', 'verdict_row']

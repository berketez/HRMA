"""STEP (AP214) ve STL: parametrik CAD planının gerçek katılarından.

``build_export_bundle`` motor sonucundan planı (``motor_assembly.build_plan``)
ve OCC katılarını kurar; ``generate_step_assembly`` bunları bileşen dosyaları
(chamber, nozzle, fuel_grain, injector ve planın öteki parçaları) ile tek
montaj dosyasına yazar, ``export_bundle_stl`` AYNI katıları üçgenler. Birleşik
STL OCC birleşimidir; birleşim tutmazsa dosya yazılmaz, neden rapora girer.

Kanallı sıvı motorda astar ve ceket nozul çıkışına dek tek parçadır; ayrı
``nozzle`` dosyası olmaz.

build123d yoksa RuntimeError yükselir (uç 501 verir). Eksen +X, x = 0 enjektör
yüzü (:data:`STEP_AXIS_NOTE`).
"""

class StepExportDataError(ValueError):
    """STEP üretilemez: girdi/analiz EKSİK (sunucu arızası DEĞİL).

    ÖH D18 / P16B4-02 (Fable-D16 ŞART: "export-step'in 500'ü adlı 422'ye
    dönsün"). ÖLÇÜLDÜ (taban 9071a64, ``once.json`` A bölümü): sağlıklı
    bir gövdede bile ``/api/export-step`` HTTP **500** + "chamber wall
    thickness is not available from the structural analysis ... refusing to
    emit a manufacturing STEP with an assumed wall" veriyordu. Metin
    DOĞRUYDU — reddin kendisi fail-closed ve yerinde — ama taşıyıcı
    yanlıştı: 5xx "sunucu arızası" demektir, izleme katmanları bunu nöbetçi
    çağırır ve istemci düzeltilebilir bir eksik gönderdiğini anlamaz.
    Kardeş uçlar (``-stl``, ``-dxf``, ``-cad``) aynı girdi sınıfına adlı
    422 veriyor.

    ``ValueError`` alt sınıfıdır: bu modülü ``except ValueError`` ile saran
    mevcut çağıranlar ve bekçiler AYNEN çalışmaya devam eder.

    ÖH D30 / OH-D29-09 (S1-05 kalan yarısı) — RET ARTIK ALANI ADIYLA VERİR.
    ÖLÇÜLDÜ (taban ``ab7cf68b``, ``once_taban.json`` K1): ihracat ailesinin
    32 ret hücresinin 22'sinde ``invalid_fields`` yoktu; ``/api/export-step``
    ise makine-okur HİÇBİR alan adı vermiyordu. Ölçümün EYLEME DÖNÜŞTÜRME
    turu (reddin ADLANDIRDIĞI yolları doldurup yeniden gönder): ``-stl`` tek
    adımda 200'e çıkıyordu, ``-step`` sıfır yol adlandırdığı için 422'de
    KİLİTLİ kalıyordu — istemci düzeltilebilir bir eksik gönderdiğini
    okuyabiliyor ama NEYİ göndereceğini okuyamıyordu. Ret metni doğruydu;
    eksik olan, metnin yanında duran makine-okur alan künyesiydi.

    ``invalid_fields`` aile sözleşmesinin kendisidir (``field`` + ``reason``,
    gerektiğinde ``accepted_paths``); yollar ``motor_data``ya GÖRELİDİR,
    çünkü kardeş ``/api/export-stl``in ``missing_fields`` listesi de öyledir.
    """

    def __init__(self, message, invalid_fields=()):
        super().__init__(message)
        #: Aile sözleşmesi: ``[{'field': <motor_data'ya göreli yol>,
        #: 'reason': <kod>, ...}]``. ZORUNLU DEĞİLDİR — tek argümanla çağıran
        #: mevcut kod aynen çalışır ve boş liste alır.
        self.invalid_fields = [dict(k) for k in (invalid_fields or ())]


import functools
import importlib
import os
import tempfile
import threading

import numpy as np

from hrma.constants import MOTOR_TYPES
from hrma.engines.nozzle_design import (
    CONTOUR_ENVELOPE_TOLERANCE_MM, CONTOUR_POINT_MERGE_MM, NOZZLE_CONTOUR_FIELD,
    NozzleContourError, nozzle_contour_gate, sample_nozzle_inner_contour)
from hrma.export.export_workspace import (
    atomic_produce, new_workspace, purge_stale_workspaces)
from hrma.utils.input_guard import (
    finite_number, first_finite_positive, safe_name)

#: build123d ve onun OCC bağlamasından (OCP) bu modülün kullandığı adlar.
#: 3.1.0 (T9): İLK KATI KURULURKEN yüklenir, modül ithal edilirken değil.
#: ÖLÇÜLDÜ (24 Ara 2026, sunucunun ilk ``/calculate`` isteği, yük 45): 90 s'nin
#: 38,7 s'si bu ithaldi ve katı çizilmiyordu; montaj planı buradan yalnız
#: ``INJECTOR_RING_RADIUS_FRACTIONS`` sabitini okuyordu.
_OCC_NAMES = {
    'build123d': (
        'BuildPart', 'BuildSketch', 'BuildLine', 'Plane', 'Polyline', 'Line',
        'make_face', 'revolve', 'Axis', 'Cylinder', 'Pos', 'Compound',
        'export_step', 'Mode', 'Locations', 'Edge', 'Wire', 'Face', 'Align'),
    # Pürüzsüz lüle konturu (ÖH V3 CAD · §28-41): build123d kuruluysa OCP de
    # vardır.
    'OCP.BRepBuilderAPI': ('BRepBuilderAPI_MakeEdge',),
    'OCP.GC': ('GC_MakeSegment',),
    'OCP.GeomAPI': ('GeomAPI_Interpolate',),
    'OCP.GeomConvert': ('GeomConvert_CompCurveToBSplineCurve',),
    'OCP.TColgp': ('TColgp_Array1OfVec', 'TColgp_HArray1OfPnt'),
    'OCP.TColStd': ('TColStd_HArray1OfBoolean',),
    'OCP.gp': ('gp_Pnt', 'gp_Vec'),
}
_OCC_LOCK = threading.RLock()


def _load_occ():
    """OCC adlarını bir kez yükler; ``BUILD123D_AVAILABLE``ı yazar ve döner."""
    g = globals()
    if 'BUILD123D_AVAILABLE' in g:
        return g['BUILD123D_AVAILABLE']
    with _OCC_LOCK:
        if 'BUILD123D_AVAILABLE' not in g:
            try:
                g.update({name: getattr(importlib.import_module(module), name)
                          for module, names in _OCC_NAMES.items()
                          for name in names})
                g['BUILD123D_AVAILABLE'] = True
            except Exception:  # ImportError ve OCC yükleme hataları
                g['BUILD123D_AVAILABLE'] = False
        return g['BUILD123D_AVAILABLE']


def __getattr__(name):
    """``BUILD123D_AVAILABLE`` ve OCC adları dışarıdan sorulunca yüklenir."""
    if name == 'BUILD123D_AVAILABLE':
        return _load_occ()
    if any(name in names for names in _OCC_NAMES.values()) and _load_occ():
        return globals()[name]
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def _with_occ(function):
    """OCC adlarını kullanan yardımcı: gövdesinden önce adları yükler."""
    @functools.wraps(function)
    def wrapped(*args, **kwargs):
        _load_occ()
        return function(*args, **kwargs)
    return wrapped


# ÖH D32 / OH-D31-16: enjektör plakasının ÜRETEÇ YEDEĞİ KALDIRILDI.
# Eski kural (0,9 x ön kapak, 6-24 mm kelepçesi) hiçbir çözücüden gelmiyordu
# ve kardeş üretici ``cad_visualization`` ÖH D15 / P9B1-13'te aynı ikameyi
# zaten reddetmişti (ölçüm: mesh/gerçek plaka oranı 10,0x). Kalınlık artık
# TEK çözümleyiciden (``_injector_plate_design``) gelir; çözülemiyorsa plaka
# çizilmez. Sabitleri geri koymak, iki üreticiyi yeniden ayrıştırır.
#
# ÖH V3 CAD A1 · H8: ``INJECTOR_PLATE_AXIAL_OFFSET_MM = 4,0`` ("montaj
# boşluğu", çözücüden gelmeyen üreteç sabiti) KALDIRILDI. Plakanın eksenel
# yeri artık STL ile tek kuraldır:
# ``cad_visualization.injector_plate_axial_span_mm``.
#: Delik yarıçapının alt kelepçesi [mm]. Değer v2.6.26'dan beri yerinde;
#: ÖH Z5S'te yalnız ADLANDIRILDI ve ısırdığında BEYAN edilir hâle geldi —
#: eskiden çözücünün verdiği çap sessizce büyütülüyordu.
INJECTOR_MIN_HOLE_RADIUS_MM = 0.25

# ---------------------------------------------------------------------------
# Enjektör devrelerinin yerleşimi (ÖH Z5S / defter P9B2-01, KRİTİK)
# ---------------------------------------------------------------------------
#: Devrelerin KANONİK sırası. Sıra keyfi değil: tek devre yayımlayan motorda
#: (hibrit) o devre OKSİTLEYİCİdir — ``hybrid_rocket_engine`` özet bloğu
#: ``injector_design.number_of_orifices`` alanını doğrudan
#: ``injector_design_detail.ox_circuit['n_orifices']`` alanından kopyalar.
INJECTOR_CIRCUIT_ORDER = ('oxidizer', 'fuel')
#: Devre halkalarının plaka yarıçapına oranı. HİÇBİR çözücü orifis
#: YERLEŞİMİNİ modellemez (devre modeli sayı/çap/ΔP verir, radyal konum
#: vermez); bu yüzden değerler ASSUMED'dır ve parça adında beyan edilir.
#: Sayılar UYDURULMADI: deponun kendi enjektör yüz çizimi
#: (``drawing_generator._injector_face_png``) orifisleri zaten 0,7·R ve
#: 0,38·R halkalarına dağıtıyor — iki çıktı aynı yerleşimi anlatsın diye
#: aynı kesirler kullanılır. İlk devre 0,7·R'de kalır; böylece tek devreli
#: motorların katısı ÖNCEKİYLE BİT-AYNI çıkar.
INJECTOR_RING_RADIUS_FRACTIONS = (0.7, 0.38)

# ---------------------------------------------------------------------------
# Grain'in eksenel yerleşimi (ÖH Z5S / defter P9B2-22)
# ---------------------------------------------------------------------------
# ÖH V3 CAD A2 · H7: iki sabitin TEK tanım noktası artık
# ``cad_visualization``dır (STEP, STL ve DXF aynı
# ``grain_axial_layout_mm``i okur). Burada aynı adlarla yeniden ihraç
# edilir; değerleri değişmedi (0,35 ve 4,0 mm).
from hrma.export.cad_visualization import (  # noqa: E402,F401
    GRAIN_AXIAL_MIN_SLACK_MM, GRAIN_AXIAL_POSITION_FRACTION)
#: ÖH D15 (defter P9B2-12) — SESSİZ KIRPMA KALDIRILDI.
#:
#: Eskiden grain boyu ``min(L_g, 0.92 * L)`` ile kırpılıyordu. 0,92 fiziksel
#: bir sınır değil, bir üreteç yerleşim tercihiydi ve kırpma HİÇBİR çıktıda
#: beyan edilmiyordu. Ölçüldü (31 Ağustos 2026, ``motor_solid`` fikstürü +
#: ``grain_length_mm = 900``, kamara 400 mm): STEP ``fuel_grain`` 368,000 mm
#: çiziyor, aynı girdiden üretilen DXF ``grain 900.0 mm`` yazıyor —
#: **2,446 kat** fark, iki imalat dosyası aynı motoru anlatmıyor.
#:
#: 0,92 kuralının SAĞLIKLI vakayı da ısırdığı ölçüldü: P09 hibrit fikstürü
#: grain 3387,38 mm / kamara 3509,40 mm = kamaranın **%96,5**'i (hibritte
#: normaldir; kalanı ön/arka yanma odasıdır) ve STEP onu sessizce 3228,65
#: mm'ye kırpıyordu (-%4,7). Yeni kural FİZİKSELDİR: grain kamarasına
#: SIĞMALIDIR. Sığıyorsa çözücünün boyu AYNEN çizilir (DXF ile birebir);
#: sığmıyorsa katı üretilmez (aşağıdaki ValueError) ve rota katmanı aynı
#: girdiyi 422 ``grain_longer_than_chamber`` ile reddeder.

# ---------------------------------------------------------------------------
# Lüle et kalınlığı (ÖH Z5S / defter P9B2-29)
# ---------------------------------------------------------------------------
# Lüle eti, çözücü yayımlamadığında bir üreteç kuralıdır (adlı, beyanlı).
# ÖH V3 CAD A1: kuralın üç sayısının TEK tanım noktası artık
# ``cad_visualization``dır (STEP, STL, kütle, DXF notu ve imalat emniyet
# kapısı aynı ``_nozzle_wall_design``i okur). Burada yalnız aynı adlarla
# yeniden ihraç edilir; ``cad_visualization`` bu modülü İTHAL ETMEZ, çünkü
# bu modül build123d/OCC yığınını yükler (H3-B14: +433 MB) ve imalat kapısının
# reddettiği istek o yığını yüklememelidir.
from hrma.export.cad_visualization import (  # noqa: E402,F401
    NOZZLE_WALL_MIN_MM, NOZZLE_WALL_THROAT_FALLBACK_M,
    NOZZLE_WALL_THROAT_FRACTION)

# ---------------------------------------------------------------------------
# Eksen sözleşmesi (ÖH Z5S / defter P9B2-28)
# ---------------------------------------------------------------------------
#: Bu modülün ürettiği KATILAR motor eksenini +X kabul eder
#: (``_revolve_profile`` profili ``Axis.X`` etrafında döndürür ve x = 0
#: enjektör yüzüdür). Aynı CAD paketindeki STL dosyaları da ARTIK bu
#: sözleşmeye çevrilerek yazılır (ÖH D26 / P15B4-01); sözleşme montaj
#: parçasının adında (CAD ağacında görünür), paket README'sinde ve CAD
#: sözlüğünde taşınır.
#
# ÖH D26 / defter P15B4-01 — BEYAN ÇÖZÜM DEĞİLDİ. Bu metin eskiden ayrışmayı
# ANLATIYORDU ("the STL meshes ... are built about +Z, so rotate them 90 deg
# about Y"), yani kullanıcıya iki dosyayı elle çakıştırmasını söylüyordu.
# Ayrışmanın kendisi ölçülüp kapatıldı (``cad_visualization.export_stl_files``
# dosyaya yazdığı kopyayı pakete çevirir); sözleşme artık TEK yerde,
# ``motor_geometry.EXPORT_AXIS_NOTE``ta yazılıdır ve buradan yalnız okunur.
from hrma.export.motor_geometry import EXPORT_AXIS_NOTE as STEP_AXIS_NOTE


def _num(v, fb):
    """Sonlu sayı ya da ``fb`` yedeği — kural merkezden (OH-D27-11)."""
    return finite_number(v, fb)


def _require():
    if not _load_occ():
        raise RuntimeError(
            "build123d kurulu değil — STEP üretimi yapılamıyor. "
            "Kurulum: pip install build123d 'numpy<2'")


@_with_occ
def _revolve_profile(points_rz):
    """(z, r) kapalı profilini X ekseni etrafında revolve eder (katı döner).

    build123d: profil XY düzleminde (x=z ekseni, y=r) çizilir, X ekseni
    etrafında 360° döndürülür.
    """
    pts = [(float(z), float(r)) for z, r in points_rz]
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    with BuildPart() as part:
        with BuildSketch(Plane.XY) as sk:
            with BuildLine():
                Polyline(*pts)
            make_face()
        revolve(axis=Axis.X)
    return part.part


# ---------------------------------------------------------------------------
# Pürüzsüz lüle yüzeyi (ÖH V3 CAD · karar §28-41, 14 Eki 2026)
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (12 Eki, sıvı örnek): lüle konturu ``Polyline`` ile revolve
# edildiği için STEP'te 130 ayrı CONICAL_SURFACE vardı, B-spline 0 — CAD'de
# ve render'da "çizgi çizgi" basamaklı yüzey. Şimdi AYNI kontur noktalarından
# TEK B-spline eğri geçirilir (interpolasyon: eğri her noktadan TAM geçer;
# noktalar ve dolayısıyla yayımlanan ölçüler — boğaz, çıkış, boy, et —
# DEĞİŞMEZ) ve o eğri revolve edilir: lülenin iç ve dış yüzü STEP'te birer
# düzgün dönel yüzeydir.
#: Lüle türü adı: ``sample_nozzle_inner_contour``un konik dalı ıraksak
#: kısmı TEK doğru parçası olarak verir (yaydan sonra yalnız çıkış noktası).
#: O parça gerçekten bir konidir; interpolasyona sokulursa uzun tek aralık
#: eğriyi salındırır (ölçüldü: sıvı örneğin konik ikizinde eğri eksen
#: boyunca geri dönüyor). Bu yüzden konikte kuyruk DOĞRU kalır, eğriye aynı
#: yönde (G1) eklenir ve sonuç yine TEK B-spline'dır.
NOZZLE_TYPE_CONE = 'conical'
#: ``CONTOUR_POINT_MERGE_MM`` ve ``CONTOUR_ENVELOPE_TOLERANCE_MM`` (çakışık
#: nokta birleştirme ve yarıçap zarfı payı) imalat kontur kapısıyla birlikte
#: ``nozzle_design``a taşındı (14 Eki, CADP D-T5-5: DXF/PDF/STL aynı kapıdan
#: geçer); burada yeniden YAZILMAZ, oradan ithal edilir.
#: Eğrinin denetim örneklemesi: kontur noktası başına ara nokta sayısı.
#: Eksen boyunca geri dönen ya da ekseni kesen (salınan) eğri imalat
#: çıktısına GİRMEZ.
CONTOUR_CHECK_SAMPLES_PER_POINT = 8


def _contour_refusal(reason, message):
    return StepExportDataError(
        message + '; refusing to emit a manufacturing STEP.',
        invalid_fields=[{'field': NOZZLE_CONTOUR_FIELD, 'reason': reason}])


@_with_occ
def _occ_bspline_trace(pts, straight_tail):
    """Kontur noktalarından TEK B-spline eğri (XY düzlemi: x = z, y = r).

    ``nozzle_contour_gate``in ``curve_builder``ı: döner ``(eğri, zs, rs)``
    — eğri ve denetim örnekleri. ``straight_tail``: son aralık doğru
    parçasıdır (konik ıraksak). Eğri sondan bir önceki noktaya kadar
    interpolasyonla kurulur, o noktadaki teğeti kuyruk doğrusunun yönüne
    bağlanır (G1) ve doğru aynı B-spline'a eklenir. Eğri her kontur
    noktasından geçer.
    """
    govde = pts[:-1] if straight_tail else pts
    dizi = TColgp_HArray1OfPnt(1, len(govde))
    for i, (z, r) in enumerate(govde):
        dizi.SetValue(i + 1, gp_Pnt(z, r, 0.0))
    kurucu = GeomAPI_Interpolate(dizi, False, CONTOUR_POINT_MERGE_MM)
    if straight_tail:
        (z1, r1), (z2, r2) = pts[-2], pts[-1]
        tegetler = TColgp_Array1OfVec(1, len(govde))
        bayrak = TColStd_HArray1OfBoolean(1, len(govde))
        for i in range(len(govde)):
            son = i == len(govde) - 1
            bayrak.SetValue(i + 1, son)
            tegetler.SetValue(i + 1, gp_Vec(z2 - z1, r2 - r1, 0.0)
                              if son else gp_Vec(0.0, 0.0, 0.0))
        kurucu.Load(tegetler, bayrak, True)
    kurucu.Perform()
    if not kurucu.IsDone():
        raise NozzleContourError(
            'contour_interpolation_failed',
            'the nozzle contour could not be interpolated by a B-spline')
    egri = kurucu.Curve()
    if straight_tail:
        birlestir = GeomConvert_CompCurveToBSplineCurve(egri)
        kuyruk = GC_MakeSegment(gp_Pnt(z1, r1, 0.0),
                                gp_Pnt(z2, r2, 0.0)).Value()
        if not birlestir.Add(kuyruk, CONTOUR_POINT_MERGE_MM):
            raise NozzleContourError(
                'contour_interpolation_failed',
                'the cone segment of the nozzle contour could not be joined '
                'to the interpolated curve')
        egri = birlestir.BSplineCurve()
    u0, u1 = egri.FirstParameter(), egri.LastParameter()
    n = max(2, CONTOUR_CHECK_SAMPLES_PER_POINT * len(pts))
    ornek = [egri.Value(u0 + (u1 - u0) * k / (n - 1)) for k in range(n)]
    return (egri, np.array([p.X() for p in ornek]),
            np.array([p.Y() for p in ornek]))


@_with_occ
def _contour_bspline_edge(points_zr, straight_tail,
                          throat_radius_curvature_mm=None,
                          unreadable_angle_fields=None):
    """Kontur noktalarından TEK B-spline kenar — imalat kontur kapısından.

    Denetimin kendisi ``nozzle_design.nozzle_contour_gate``tedir (TEK işlev;
    DXF, çizim PDF'i ve STL de aynı kapıdan geçer). Burada yalnız eğri
    kuruluşu (``_occ_bspline_trace``) verilir ve kapının adlı reddi aile
    sözleşmesine (``StepExportDataError``) taşınır: eksen boyunca geri
    dönen ya da ekseni kesen (salınan) eğri, noktaların yarıçap zarfını
    taşan eğri ve pozitif olmayan boğaz yayı sessiz bozuk yüzey yerine ret.
    """
    try:
        _pts, egri = nozzle_contour_gate(
            points_zr, straight_tail=straight_tail,
            curve_builder=lambda pts: _occ_bspline_trace(pts, straight_tail),
            throat_radius_curvature_mm=throat_radius_curvature_mm,
            unreadable_angle_fields=unreadable_angle_fields)
    except NozzleContourError as e:
        raise _contour_refusal(e.reason, e.message) from None
    return Edge(BRepBuilderAPI_MakeEdge(egri).Edge())


@_with_occ
def _revolve_smooth_nozzle(inner_zr, outer_zr, straight_tail,
                           throat_radius_curvature_mm=None,
                           unreadable_angle_fields=None):
    """Lüle katısı: iç kontur (B-spline) + dış kontur (B-spline, aynı
    kuruluş) + iki uç halka düzlemi; X ekseni etrafında revolve
    (``_revolve_profile`` ile aynı eksen ve aynı profil tanımı).

    V301 bilinen C1: iki kontur da ``cad_visualization.nozzle_wall_profile``
    sözlüğünden gelir (STL ve kütle dökümüyle TEK kaynak); dış kontur iç
    konturun AYNI istasyonlarda r + et kaydırılmışıdır. Kiriş boyu
    parametrelemesi kaydırmada değişmediği için dış eğri iç eğrinin tam
    kaydırılmışıdır: her eksenel istasyonda et sabittir. İstasyon sayısı ya
    da eksenel konumlar uyuşmuyorsa profil kapatılmaz (adlı ret).

    ``throat_radius_curvature_mm``: konturu çizen boğaz yayı (örnekleyici
    ``meta``sı); imalat kontur kapısı onu da denetler (DXF/PDF/STL ile aynı).
    ``unreadable_angle_fields``: örnekleyici ``meta``sının yayımlanmış ama
    sonlu olmayan açı yolları (CADI D-T6-4; DXF/PDF/STL ile aynı kapı).
    """
    if (len(outer_zr) != len(inner_zr)
            or any(zi != zo for (zi, _ri), (zo, _ro)
                   in zip(inner_zr, outer_zr))):
        raise _contour_refusal(
            'contour_profile_not_closed',
            'the outer nozzle contour is not the inner contour offset at the '
            'same axial stations')
    ic = _contour_bspline_edge(
        inner_zr, straight_tail,
        throat_radius_curvature_mm=throat_radius_curvature_mm,
        unreadable_angle_fields=unreadable_angle_fields)
    dis = _contour_bspline_edge(outer_zr, straight_tail)
    (za, ra), (zb, rb) = inner_zr[0], inner_zr[-1]
    (_za, ra_dis), (_zb, rb_dis) = outer_zr[0], outer_zr[-1]
    giris = Edge.make_line((float(za), float(ra_dis), 0.0),
                           (float(za), float(ra), 0.0))
    cikis = Edge.make_line((float(zb), float(rb), 0.0),
                           (float(zb), float(rb_dis), 0.0))
    tel = Wire.combine([giris, ic, cikis, dis])
    if len(tel) != 1 or not tel[0].is_closed:
        raise _contour_refusal(
            'contour_profile_not_closed',
            'the smooth nozzle profile does not close')
    return revolve(Face(tel[0]), axis=Axis.X)


@_with_occ
def _export_step_atomic(shape, path):
    """STEP dosyasını ATOMİK yazar (yarım dosya okunamasın — D1)."""
    return atomic_produce(path, lambda tmp: export_step(shape, tmp))


# ---------------------------------------------------------------------------
# BATES segment planı (ÖH D35 · OH-ON-04)
# ---------------------------------------------------------------------------
# ÖH V3 CAD A2 · H7 — TAŞINDI: planın tamamı (``_grain_segment_plan``,
# ``_grain_segment_plan_derived``, ``grain_stack_plan``,
# ``_grain_gap_reading`` ve sabitleri) artık ``cad_visualization``da TEK
# yerde yaşar. Gerekçe ölçüldü: DXF çizimi segmentleri STEP ile aynı
# plandan çizmek zorunda (7 Eki CAD kontrolü H7: STEP 3 segment, STL ve
# DXF tek parça) ve bu modülü ithal etmek build123d/OCC yığınını yükler
# (H3-B14: +433 MB). Adlar burada aynen yeniden ihraç edilir (bekçiler ve
# çağıranlar ``step_export._grain_segment_plan``i okumaya devam eder).
from hrma.export.cad_visualization import (  # noqa: E402,F401
    GRAIN_GAP_ABSENT, GRAIN_GAP_SOURCE_TEXT,
    GRAIN_SEGMENT_LENGTH_TOLERANCE_MM, _grain_gap_reading,
    _grain_segment_plan, _grain_segment_plan_derived, grain_stack_plan)

# ---------------------------------------------------------------------------
# Enjektör delik planı — İKİ DEVRE (ÖH Z5S / defter P9B2-01, KRİTİK)
# ---------------------------------------------------------------------------

#: Devre başına, çözücünün delik SAYISINI yayımladığı alanlar (öncelik sırası).
#: ``number_of_elements`` en sonda: sıvı motor bir "eleman"ı devre başına BİR
#: delik olarak boyutlandırır (``liquid_rocket_engine``:
#: ``ox_orifice_count = fuel_orifice_count = n_elements``), yani devrenin kendi
#: sayısı yoksa eleman sayısı o devrenin delik sayısıdır.
_CIRCUIT_COUNT_FIELDS = {
    'oxidizer': (('injector_design_detail.ox_circuit', 'n_orifices'),
                 ('top', 'ox_orifice_count'),
                 ('injector', 'ox_orifice_count'),
                 ('injector', 'number_of_elements')),
    'fuel': (('injector_design_detail.fuel_circuit', 'n_orifices'),
             ('top', 'fuel_orifice_count'),
             ('injector', 'fuel_orifice_count'),
             ('injector', 'number_of_elements')),
}
#: Devre başına orifis ÇAPI alanları [mm].
_CIRCUIT_DIAMETER_FIELDS = {
    'oxidizer': (('injector_design_detail.ox_circuit', 'orifice_d_mm'),
                 ('top', 'ox_orifice_diameter'),
                 ('injector', 'oxidizer_orifice_diameter_mm'),
                 ('injector', 'ox_orifice_diameter_mm')),
    'fuel': (('injector_design_detail.fuel_circuit', 'orifice_d_mm'),
             ('top', 'fuel_orifice_diameter'),
             ('injector', 'fuel_orifice_diameter_mm')),
}
#: Devre adı TAŞIMAYAN (eski/uyarlanmış) şema. ``motor_geometry``nin sıvı
#: uyarlayıcısı ve hibrit özet bloğu bu adları kullanır.
_UNNAMED_COUNT_FIELDS = ('number_of_orifices', 'n_holes')
_UNNAMED_DIAMETER_FIELDS = ('orifice_diameter_mm', 'hole_diameter')


def _pick(md, inj, detail, specs, inj_key='injector_design'):
    """Alan listesindeki İLK sonlu-pozitif değeri (değer, alan_adı) döndürür.

    ``inj_key``: ``inj`` bloğunun gövdedeki GERÇEK adı. Künye eskiden her
    durumda ``injector_design.`` yazıyordu; panel (``injector_results``)
    kazandığında imalat çıktısı sayının geldiği bloğun adını YANLIŞ
    söylüyordu (ÖH D33-2 / OH-D32-04 — künye yalnız gerçeği söyler).
    """
    from hrma.export.motor_geometry import _first_positive

    for where, key in specs:
        if where == 'top':
            block, prefix = md, ''
        elif where == 'injector':
            block, prefix = inj, f'{inj_key}.'
        else:
            sub = where.split('.')[-1]
            block = detail.get(sub) if isinstance(detail, dict) else None
            prefix = f'injector_design_detail.{sub}.'
        if not isinstance(block, dict):
            continue
        value = _first_positive(block.get(key))
        if value is not None:
            return value, prefix + key
    return None, None


def resolve_injector_plan(motor_results, motor_type='hybrid'):
    """Enjektör plakasının delik planını ÇÖZÜCÜDEN çözer — HER DEVRE İÇİN.

    ÖH Z5S / defter P9B2-01 (KRİTİK). Ölçüldü (27 Ağustos 2026, 10 kN sıvı
    motor, Pc = 100 bar, MR = 2,5): çözücü ``number_of_elements = 5``,
    ``fuel_orifice_diameter_mm = 2,3073`` **ve**
    ``oxidizer_orifice_diameter_mm = 2,4994`` yayımlarken bu modülün kapısı
    yalnız ``number_of_orifices | n_holes | number_of_elements`` +
    ``orifice_diameter_mm | hole_diameter | fuel_orifice_diameter_mm``
    zincirini okuyordu. Sonuç: plakaya 5 YAKIT deliği deliniyor, OKSİTLEYİCİ
    devresi %0 iniyordu — üretilen enjektör hiç püskürtemez.

    Yeni sözleşme (paket notundaki iki seçenekten İKİSİ birden):

    * çözücü bir devreyi yayımlıyorsa o devre GERÇEKTEN delinir;
    * yayımlamıyorsa devre parça adında BEYAN edilir ("NOT drilled ...") —
      mevcut ``ASSUMED ring radius`` kalıbının eşleniği. Sayı uydurulmaz.

    Döner::

        {'claimed': bool,          # sonuçta bir enjektör iddiası var mı
         'circuits': [{'name', 'n', 'd_mm', 'count_field', 'diameter_field'}],
         'missing': [str],         # çizilmeyen devrelerin beyan metinleri
         'not_analyzed': bool}     # motor planı REDDETTİ mi

    ``claimed`` False ise çağıran parçayı hiç çizmez (grain ilkesi H4-1'in
    eşleniği); ``claimed`` True ama ``circuits`` boşsa çağıran REDDEDER.
    """
    md = motor_results if isinstance(motor_results, dict) else {}
    inj, _key, circuits, missing = resolve_injector_circuits(
        md, motor_type=motor_type)
    if inj is None:
        return {'claimed': False, 'circuits': [], 'missing': [],
                'not_analyzed': False}
    return {
        'claimed': True,
        'circuits': circuits,
        'missing': missing,
        'not_analyzed': str(inj.get('status') or '').lower() == 'not_analyzed',
    }


#: Enjektör iddiasını taşıyabilen blokların ÖNCELİK SIRASI. TEK KAYNAK:
#: STEP üreticisi (``resolve_injector_plan``) ve STL/çizim üreticisi
#: (``cad_visualization._injector_spec``) bu demeti okur, kendi sırasını
#: yazmaz.
#:
#: ÖH D33-2 / defter OH-D32-04. ÖLÇÜLDÜ (taban ``5e0714c1``,
#: ``docs/scofield/raw/OH/D33-2/ihracat-cad/a1/once.json`` bölüm A4): aynı
#: sıvı gövdeye enjektör paneli sonucu eklendiğinde STL/çizim katmanı paneli
#: BİRİNCİL sayıp **125 delik x Ø0,957 mm** yazarken bu modül
#: ``injector_design``i birincil sayıp **12 delik** (6 ox Ø2,4920 + 6 yakıt
#: Ø2,3217) deliyordu — aynı ZIP'te iki farklı makine.
#:
#: Sıra, deponun ZATEN YAZILI doktrinidir (v2.6.26 K2 notu: *"Panel,
#: enjektörün BİRİNCİL çözücüsüdür"*; bekçileri
#: ``test_cad_geometry_consistency_v2626.py::
#: TestInjectorSingleSourceReachesTheSolid::test_drawing_uses_the_panel_result``
#: ve ``test_export_real_data.py::TestInjectorSingleSource::
#: test_injector_panel_result_wins``). Bu modül paneli yalnız "mevcut
#: paketler bit-aynı kalsın" diye SONA koymuştu (D24 / P15B4-04 notu); o
#: geçici tercih artık iki üreticinin ayrışma kaynağıydı ve kaldırıldı.
INJECTOR_BLOCK_ORDER = ('injector_results', 'injector_design', 'injector')


def injector_declared_count(md, inj, detail, sadece_blok=False,
                            inj_key='injector_design'):
    """Çözücünün YAYIMLADIĞI delik sayısı — çap çözülemese bile.

    ``injector_circuits_from_block`` bir devreyi ancak SAYI ve ÇAP birlikte
    çözülürse döndürür (delik uydurmamak için). Ama teknik çizimin
    ``orifice_count`` alanı bir İDDİADIR, delme emri değil: çözücü sayıyı
    yayımlamışsa çizim onu yazar, plaka yine delinmez.

    ÖH D33-2 / OH-D32-04 — bekçisi ``tests/test_d19_ihracat_a1.py::
    TestP9B123EnjektorKirpmasiBildiriliyor`` (çapı METRE olarak, tanınmayan
    ``orifice_diameter`` adıyla yayımlayan gövde: sayı 125, çap çözülemiyor).
    Alan adları burada da ŞEMADAN gelir, ikinci kez yazılmaz.
    """
    def _kapsam(specs):
        return ([sp for sp in specs if sp[0] == 'injector']
                if sadece_blok else specs)

    toplam = 0
    for name in INJECTOR_CIRCUIT_ORDER:
        n, _f = _pick(md, inj, detail, _kapsam(_CIRCUIT_COUNT_FIELDS[name]),
                      inj_key=inj_key)
        if n is not None:
            toplam += int(round(n))
    if toplam:
        return toplam
    n, _f = _pick(md, inj, detail,
                  _kapsam([('injector', k) for k in _UNNAMED_COUNT_FIELDS]),
                  inj_key=inj_key)
    return int(round(n)) if n is not None else None


def resolve_injector_circuits(md, motor_type='hybrid'):
    """Kazanan enjektör bloğunu ve devre planını çözer.

    Döner ``(block, block_key, circuits, missing)``; hiçbir blok yoksa
    ``(None, None, [], [])``.

    Seçim kuralı: **devre planı YAYIMLAYAN ilk blok kazanır.** Yalnız
    "sözlük mü" diye bakmak yetmez — ölçüldü (ÖH D33-2, ``once.json`` A2):
    sıvı koşumunda panel yalnız ``plate_structural`` taşıyorken bile blok
    olarak seçiliyor, delik planı ise ``injector_design``de duruyordu;
    sonuç STL'de **0 delik**, STEP'te **12 delik**ti. Boş bir blok sırayı
    KİLİTLEMEZ.

    KAYNAK KARIŞTIRMA YASAĞI (v2.6.26 K2): kazanan blok PANEL ise devreler
    yalnız panelin kendi alanlarından okunur. ``injector_design_detail``
    motorun devre modeline aittir; panel adı altında oradan sayı almak, K2
    denetiminin yasakladığı melez spesifikasyonun ta kendisidir.
    """
    md = md if isinstance(md, dict) else {}
    detail = md.get('injector_design_detail')
    if not isinstance(detail, dict):
        detail = {}
    ilk_blok = ilk_key = None
    for key in INJECTOR_BLOCK_ORDER:
        block = md.get(key)
        if not isinstance(block, dict):
            continue
        if ilk_blok is None:
            ilk_blok, ilk_key = block, key
        circuits, missing = injector_circuits_from_block(
            md, block, detail, motor_type=motor_type,
            sadece_blok=(key == 'injector_results'), inj_key=key)
        if circuits:
            return block, key, circuits, missing
    if ilk_blok is None:
        return None, None, [], []
    # Hiçbir blok devre yayımlamadı: kaynak ADI ilk bloktur, devre YOKTUR.
    circuits, missing = injector_circuits_from_block(
        md, ilk_blok, detail, motor_type=motor_type,
        sadece_blok=(ilk_key == 'injector_results'), inj_key=ilk_key)
    return ilk_blok, ilk_key, circuits, missing


def injector_circuits_from_block(md, inj, detail, motor_type='hybrid',
                                 sadece_blok=False,
                                 inj_key='injector_design'):
    """Verilen enjektör bloğundan devre planını çözer. Döner ``(circuits,
    missing)``.

    ``resolve_injector_plan``ın çekirdeği; ALAN ŞEMALARI burada TEK KEZ
    okunur. ``cad_visualization`` da bu fonksiyonu çağırır, böylece STL/çizim
    ile STEP aynı alan adlarını arar (ÖH D33-2 / OH-D32-04).

    ``sadece_blok``: True ise YALNIZ ``inj`` bloğunun kendi alanları okunur
    (üst seviye ve ``injector_design_detail`` kapsam dışı) — panel gibi
    kendi kendine yeten bir çözücü sonucu kazandığında K2'nin melez
    spesifikasyon yasağı böyle uygulanır.
    """
    def _kapsam(specs):
        return ([sp for sp in specs if sp[0] == 'injector']
                if sadece_blok else specs)

    circuits, missing = [], []
    for name in INJECTOR_CIRCUIT_ORDER:
        n, n_field = _pick(md, inj, detail,
                           _kapsam(_CIRCUIT_COUNT_FIELDS[name]),
                           inj_key=inj_key)
        d, d_field = _pick(md, inj, detail,
                           _kapsam(_CIRCUIT_DIAMETER_FIELDS[name]),
                           inj_key=inj_key)
        # Devre ancak İKİ ölçüsü de çözüldüyse delinir: sayı bilinip çap
        # bilinmiyorsa (ya da tersi) delik uydurmak gerekirdi.
        if n is not None and d is not None:
            circuits.append({'name': name, 'n': int(round(n)), 'd_mm': float(d),
                             'count_field': n_field, 'diameter_field': d_field})
        elif name == 'fuel' and motor_type == 'hybrid':
            missing.append(
                'fuel circuit NOT drilled: a hybrid motor burns a solid grain, '
                'it has no fuel injector circuit')
        else:
            missing.append(
                f'{name} circuit NOT drilled: this analysis result does not '
                f'publish its orifice count and diameter (looked for '
                + ', '.join(f'{w.split(".")[-1] if w != "top" else "result"}.{k}'
                            for w, k in _CIRCUIT_COUNT_FIELDS[name])
                + ' / '
                + ', '.join(f'{w.split(".")[-1] if w != "top" else "result"}.{k}'
                            for w, k in _CIRCUIT_DIAMETER_FIELDS[name])
                + ')')

    if not circuits:
        # Devre adı taşımayan (eski/uyarlanmış) şema: motor_geometry'nin sıvı
        # uyarlayıcısı ve hibrit özet bloğu delik planını adsız yayımlar.
        n, n_field = _pick(md, inj, detail,
                           [('injector', k) for k in _UNNAMED_COUNT_FIELDS],
                           inj_key=inj_key)
        d, d_field = _pick(md, inj, detail,
                           [('injector', k) for k in _UNNAMED_DIAMETER_FIELDS],
                           inj_key=inj_key)
        if n is not None and d is not None:
            if motor_type == 'hybrid':
                # Hibritte adsız çift OKSİTLEYİCİ devresidir: motorun özet
                # bloğu bu alanları ox_circuit'ten kopyalar (kaynak:
                # hybrid_rocket_engine, injector_design bloğu).
                circuits = [{'name': 'oxidizer', 'n': int(round(n)),
                             'd_mm': float(d), 'count_field': n_field,
                             'diameter_field': d_field}]
                missing = ['fuel circuit NOT drilled: a hybrid motor burns a '
                           'solid grain, it has no fuel injector circuit']
            else:
                # Hangi itici maddeyi beslediğini SÖYLEMEYEN tek devre.
                # Tahmin edilmez — payload ne diyorsa o yazılır.
                circuits = [{'name': 'unidentified', 'n': int(round(n)),
                             'd_mm': float(d), 'count_field': n_field,
                             'diameter_field': d_field}]
                missing = ['the payload publishes ONE orifice circuit and does '
                           'not say which propellant it feeds; any second '
                           'circuit is NOT drilled in this plate']

    return circuits, missing


#: ÖH V3 CAD · CADP D-T5-2 (14 Eki) — LÜLE HACMİ OKUMA NOTU (EN + TR).
#: ÖLÇÜLDÜ (pürüzsüz yüzey turu, ``kanit/t5/hacim_kahin.json``): FreeCAD
#: ``Shape.Volume`` ve build123d ``.volume`` (OCC varsayılan hassasiyeti)
#: dönel B-spline lüle yüzeyinde %0,04-1,48 yanılıyor (katı örnek lülede
#: +%1,48); OCC uyarlamalı integrali bağımsız kesik koni kâhinine 4e-6
#: içinde uyuyor. Sapma okuyucudadır, geometride değil; imalatçı kütleyi
#: varsayılan okumayla doğrularsa yanlış sonuca varır. HRMA'nın beyan ettiği
#: lüle kütlesinin kaynağı ``cad_visualization`` ``mass_breakdown``
#: ``nozzle_mass_basis`` (aynı kontur, et ve malzeme; kesik koni halka
#: hacmi x yoğunluk). Lüle ya da montaj STEP'i pakette varsa README'ye girer.
#:
#: V301 bilinen C1 (22 Eki 2026) — NOT BAYATTI, YENİDEN ÖLÇÜLDÜ
#: (``docs/scofield/raw/OH/V301/bilinen/cad/once_c1.json``): port kulvarının
#: küçük kamarasıyla örnek hibrit lülede varsayılan okuma +%2,50 (analitik
#: kâhine göre), katıda +%1,48, sıvıda +%0,23; uyarlamalı integral üçünde de
#: 1,4e-4 içinde. Eski metin "%0,04-1,48" diyordu. Bu sapma, CHANGELOG'daki
#: "aynı paketin STEP ve STL lülesi %3,06 farklı" bulgusunun da kaynağıydı
#: (STL'in kendi açığı 32 kesitli çokgenin -%0,64'ü). Tavan sayısı aşağıdaki
#: sabittedir; bekçi örnek lülelerde ölçüp sabitle karşılaştırır.
#:
#: V3.0.6 (9 Kas, V306/ONARIM-ALTYAPI kalem 7) — KATI SAYISI BAYATTI,
#: YENİDEN ÖLÇÜLDÜ: d993542f9 (V306/KATI-KALAN S1, tek nozul konturu —
#: yakınsak giriş kasa iç çapında) katı örnek lülenin konturunu değiştirdi;
#: aynı okuyucuyla varsayılan okuma +%1,48 → +%2,311 (rc.1 CI ve yerel aynı;
#: KATI-KALAN öncesi motor dosyasıyla +%1,48 içinde kalıyor, ölçüldü). Not
#: kullanıcıya sapmayı EKSİK söylüyordu; sabit +%2,31. Hibrit ve sıvı
#: değişmedi.
STEP_NOZZLE_DEFAULT_VOLUME_ERROR_EXAMPLES_PCT = {
    'hybrid': 2.50, 'solid': 2.31, 'liquid': 0.23}
STEP_NOZZLE_VOLUME_NOTE = (
    'Nozzle volume/mass in CAD tools: the nozzle walls in these STEP files '
    'are smooth B-spline surfaces of revolution. The default volume of '
    'FreeCAD (Shape.Volume) and of other OpenCASCADE-based tools was '
    'measured to be too high on such surfaces (example nozzles: hybrid '
    '+{hybrid:.2f} %, solid +{solid:.2f} %, liquid +{liquid:.2f} %; other '
    'contours may differ); read the nozzle volume or mass with a '
    'high-precision (adaptive) volume integration. The nozzle mass HRMA '
    'declares (mass_breakdown.nozzle_mass) is not read from this file: it '
    'is integrated over the same contour points, wall and material '
    '(frustum-annulus volume x density).'.format(
        **STEP_NOZZLE_DEFAULT_VOLUME_ERROR_EXAMPLES_PCT),
    'CAD aracında lüle hacmi/kütlesi: bu STEP dosyalarındaki lüle cidarları '
    'pürüzsüz dönel B-spline yüzeylerdir. FreeCAD (Shape.Volume) ve öteki '
    'OpenCASCADE tabanlı araçların varsayılan hacmi bu yüzeylerde fazla '
    'çıkıyor (ölçüldü, örnek lüleler: hibrit +%{hybrid}, katı +%{solid}, '
    'sıvı +%{liquid}; başka konturlarda farklı olabilir); lüle hacmini '
    'ya da kütlesini yüksek hassasiyetli (uyarlamalı) hacim integraliyle '
    'okuyun. HRMA\'nın beyan ettiği lüle kütlesi '
    '(mass_breakdown.nozzle_mass) bu dosyadan okunmaz: aynı kontur '
    'noktaları, cidar ve malzeme üzerinden integre edilir (kesik koni halka '
    'hacmi x yoğunluk).'.format(**{
        k: f'{v:.2f}'.replace('.', ',')
        for k, v in STEP_NOZZLE_DEFAULT_VOLUME_ERROR_EXAMPLES_PCT.items()}),
)

#: Notun girdiği parça anahtarları (``step_package_readme`` etiket tablosu):
#: lüle ve onu içeren montaj.
STEP_NOZZLE_VOLUME_NOTE_PARTS = frozenset({'nozzle', 'assembly'})


def step_package_readme(paths, axis_note=STEP_AXIS_NOTE):
    """STEP paketinin parça listesi — ARŞİVDEKİ dosyalardan okunur.

    ÖH Z5S / defter P9B2-20. Ölçüldü: paketin README'si her koşuda dört
    parçayı da sayıyordu ("chamber, nozzle (true contour), fuel grain,
    injector plate (drilled orifices) + assembly") — katı motor paketinde
    enjektör plakası, sıvı motor paketinde yakıt grain'i YOKKEN bile. Parça
    listesi artık iddia değil ÖLÇÜM: yalnız gerçekten üretilmiş dosyalar
    sayılır (aynı fail-closed ilke: dosya yoksa parça yazılmaz).

    ``paths`` üretilen STEP yollarıdır (``generate_step_assembly``ın döndürdüğü
    sözlüğün değerleri). Dönen metin birim satırı İÇERMEZ — birim iddiası
    dosya başlığından okunur ve o iş çağıranın (``app._step_readme_text``)
    kendi ölçümüdür; bu üreteç yalnız parça listesini ve eksen sözleşmesini
    üretir.
    """
    labels = (
        ('chamber', 'chamber (wall + closure head)'),
        ('nozzle', 'nozzle (true inner contour)'),
        ('fuel_grain', 'fuel grain'),
        ('injector', 'injector plate (drilled orifices)'),
        ('assembly', 'assembly'),
    )
    adlar = [os.path.basename(str(p)) for p in paths or ()]
    kok = os.path.commonprefix(adlar) if len(adlar) > 1 else ''
    bilinen = {f'{key}.step' for key, _t in labels}
    extra = [(a[len(kok):-len('.step')],
              a[len(kok):-len('.step')].replace('_', ' '))
             for a in adlar if a.endswith('.step')
             and kok.endswith('_') and a[len(kok):] not in bilinen]
    present = []
    present_keys = set()
    for path in paths or ():
        try:
            base = os.path.basename(str(path))
        except Exception:
            continue
        if not os.path.exists(str(path)):
            continue
        for key, text in labels:
            if base.endswith(f'_{key}.step') and text not in present:
                present.append(text)
                present_keys.add(key)
        # Planın öteki parçaları (astar, yalıtım …) kendi adıyla sayılır.
        for key, text in extra:
            if base.endswith(f'_{key}.step') and text not in present:
                present.append(text)
    lines = ['HRMA STEP export (AP214)',
             'Solver-generated parametric solids.']
    if present:
        lines.append('Parts in this archive: ' + ', '.join(present) + '.')
    else:
        lines.append('Parts in this archive: none could be listed - no '
                     'generated STEP file was found at the paths handed to '
                     'this README producer.')
    # Yalnız ilk harf büyütülür: ``capitalize()`` metnin geri kalanını
    # küçültüp "+X" -> "+x", "STL" -> "stl" yapıyordu (eksen adı okunmaz hâle
    # gelir; ölçüldü).
    lines.append(axis_note[:1].upper() + axis_note[1:].rstrip('.') + '.')
    # CADP D-T5-2: lüle (ya da onu içeren montaj) dosyası varsa hacim notu.
    if present_keys & STEP_NOZZLE_VOLUME_NOTE_PARTS:
        lines.extend(STEP_NOZZLE_VOLUME_NOTE)
    return '\n'.join(lines) + '\n'


#: ÖH D25 / defter P15B4-04 — ``generate_step_assembly``ın tanıdığı motor
#: tipleri. TEK KAYNAK: uçlar bu demeti okur, kendi listelerini yazmaz.
#:
#: ÖH D25 fix-23 — DEMET BURADA YENİDEN YAZILMAZ. Bu satır
#: ``('hybrid', 'solid', 'liquid')`` literalini İKİNCİ KEZ yazıyordu ve
#: ``tests/test_sabit_tek_kaynak.py::test_motor_types_tek_tanim_noktasi``
#: bunu ikiz tanım olarak yakaladı: üçlünün adlandırılmış tanımı yalnız
#: ``hrma/constants.py``de olabilir (sıra da semantiktir — kayıt gezme
#: sırası ve hata metinleri oradan gelir). Ad KORUNUYOR (uçlar ve bekçiler
#: ``STEP_MOTOR_TYPES``i ithal ediyor), değer tek kaynaktan geliyor; ikisinin
#: ayrışması artık yapısal olarak imkânsız.
STEP_MOTOR_TYPES = MOTOR_TYPES


def normalise_step_motor_type(value):
    """İstekten gelen motor tipini çözer. Döner: ``(tip|None, hata|None)``.

    ÖH D25 (defter P15B4-04). ÖLÇÜLDÜ (taban ``cdf2106``, ``once.json``
    bölüm MA): AYNI katı motor gövdesi (enjektör paneli taşıyan
    ``/calculate_solid`` sonucu) iki uçtan ZIT paket alıyordu —
    ``/export_solid_motor_cad`` uca gömülü ``motor_type='solid'`` ile **4
    STEP** dosyası üretirken, ``/api/export-complete-zip`` tipi HİÇ
    söyleyemediği için bu fonksiyonun ``motor_type='hybrid'`` VARSAYILANINA
    düşüyor, katı motorda enjektör plakası çizmeye kalkıyor ve orifis planı
    çözülemediği için TÜM montajı reddediyordu (**0 STEP**, MANIFEST
    ``[FAILED] STEP solids``). Aynı sunucu, aynı gövde, zıt hüküm.

    Varsayılan sessiz bir tahmindi: gövdede motor tipi işareti YOK (ölçüldü:
    ``motor_type / engine_type / analysis_type / motor_class`` dördü de
    ``None``). Tahmin edilemeyen bir girdi UYDURULMAZ; uç artık isteğin
    kendisinden okur. Tanınmayan bir değer sessizce 'hybrid'e düşmez, ADIYLA
    reddedilir.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if not isinstance(value, str):
        return None, (f'motor_type must be one of {list(STEP_MOTOR_TYPES)}; '
                      f'received {type(value).__name__}')
    v = value.strip().lower()
    if v in STEP_MOTOR_TYPES:
        return v, None
    return None, (f'motor_type {value!r} is not a motor type this exporter '
                  f'can build: expected one of {list(STEP_MOTOR_TYPES)}. The '
                  'part set (grain / injector plate) depends on it, so no '
                  'substitute type is assumed.')


def generate_step_assembly(motor_results, out_dir=None, motor_type='hybrid'):
    """Motor bileşenlerini STEP olarak üretir; dosya yolu SÖZLÜĞÜ döner.

    motor_type: 'hybrid' (grain+enjektör), 'solid' (grain var, enjektör yok),
    'liquid' (enjektör var, grain yok).

    SÖZLEŞME (D1, v2.6.26): ``out_dir`` verilmezse her çağrı KENDİ benzersiz
    geçici dizinini alır (``mkdtemp``). Eski davranış saniye çözünürlüklü bir
    zaman damgasıydı ve ``exist_ok=True`` ile aynı saniyedeki iki istek aynı
    dizine yazıyordu. Dönen sözlüğün değerleri MUTLAK yollardır; çağıran
    dosyaları okuduktan sonra dizini silmelidir
    (``export_workspace.cleanup_workspace``).

    A8 (fail-closed): kamara/kasa cidar kalınlığı yapısal analizden
    okunamazsa ``ValueError`` yükseltilir. Eskiden ``0.045·D_ch`` yedeğine
    düşülüyordu; ölçüldü (Ø100 mm katı motor): analiz 2.40 mm, STEP 4.50 mm —
    imalata analizde hiç doğrulanmamış bir cidar gidiyordu.

    ÖH Z2 (defter P15B4-10 + P9B2-07, 27 Ağustos 2026): cidar bu kapıdan
    geçerken ÖN KAPAK sabitti — üç motor tipinde de 8,0000 mm, oysa aynı
    koşunun yapısal analizi (hibrit) kapağı 1,9948 mm hesaplıyordu (4,01x).
    Kapak da artık tek çözümleyiciden gelir ve kaynağı (analiz mi, üreteç
    varsayımı mı) parça adına yazılır. Ayrıca cidarın DOĞRULANMA durumu
    (``_chamber_wall_design``) parça adında taşınır: eskiden okunuyor ama
    hiçbir yere yazılmıyordu.

    v2.6.27 (dürüstlük kapısı, enjektör): sonuç bir enjektör bloğu taşıyor
    ama orifis sayısı/çapı çözülemiyorsa ``ValueError`` yükseltilir (eski
    davranış: 12 × Ø1,5 mm uydurma plaka — ham sıvı sonucunda motorun
    hesapladığı ``number_of_elements`` bile okunmuyordu). Sonuç enjektörden
    hiç söz etmiyorsa parça grain ilkesindeki gibi (H4-1) çizilmez. Orifis
    halka yarıçapı hiçbir çözücüde modellenmediği için desen verisi yoksa
    katı, parça adına gömülü açık ``ASSUMED`` beyanıyla çizilir (bkz.
    gövdedeki kapı notu).

    Faz 5B / H4-1 ve H4-2 (ölçüldü, HEAD 9d3728e):

    * Birim: girdi KOŞULSUZ metre kabul ediliyordu. ``/calculate_solid``
      yanıtı doğrudan verilince STEP montaj zarfı 174 992 × 98 156 mm
      çıkıyordu (gerçek 782.68 × 98.16 mm). Artık birim
      ``motor_geometry.normalise_export_geometry`` ile açıkça çözülür.
    * Grain: ``motor_type`` varsayılanı 'hybrid' olduğu ve rota katmanı bu
      argümanı hiç geçmediği için SIVI motorda da ``fuel_grain.step``
      üretiliyordu (ölçüldü: 85.22 mm boyunda, Ø30 mm portlu uydurma bir
      blok). Grain artık yalnız sonuçta gerçekten varsa üretilir.
    """
    _require()
    from hrma.export.motor_geometry import (
        _first_positive, normalise_export_geometry, resolve_grain_m)

    # ÖH V3 CAD A1: yerleşim çözücüsü (STL/DXF ile tek kaynak); grain
    # bloğu kamara katısından ÖNCE doğrulandığı için burada ithal edilir.
    from hrma.export.cad_visualization import (
        GrainLayoutError, grain_axial_layout_mm, grain_gate_message,
        grain_radial_clearance_note, grain_section_note,
        grain_section_refusals)

    md, _report = normalise_export_geometry(motor_results)
    grain_geo, _grain_reason = resolve_grain_m(md)
    # Grain iki koşulun İKİSİNİ birden ister: motor tipi grain taşıyor olmalı
    # VE çözümde gerçek grain geometrisi bulunmalı. Yedek ölçü YOK.
    has_grain = motor_type in ('hybrid', 'solid') and grain_geo is not None
    has_injector = motor_type in ('hybrid', 'liquid')
    if has_grain:
        # ÖH V3 CAD A2 · H1 — TANE KESİTİ KAPISI (karar §28-21 (c)). Bu
        # üreteç yalnız TEK DAİRESEL portu çizebilir; yıldız/finocyl/çok
        # portlu tane eskiden SESSİZCE BATES borusu olarak iniyordu (ölçüldü:
        # yıldız itici kütlesi iddia 1,951 kg, çizilen 2,407 kg, +%23,3).
        # Uç kapısı (app.py) aynı hükmü 422 + i18n ile verir; bu, uçtan
        # geçmeyen doğrudan çağrılar için ikinci kapıdır. Katı üretiminden
        # ÖNCE koşar: çalışma dizinine yarım dosya yazılmaz.
        _kesit_reddi = grain_section_refusals(motor_results)
        if _kesit_reddi:
            raise StepExportDataError(
                grain_gate_message(_kesit_reddi, 'Manufacturing STEP'),
                invalid_fields=[
                    {'field': (r.get('grain_type_field')
                               or r.get('port_count_field')),
                     'reason': r['reason'],
                     'grain_type': r.get('grain_type'),
                     'port_count': r.get('port_count')}
                    for r in _kesit_reddi])

    # Ad dosya yoluna giriyor: mutlak yol / '..' geçmesin (K-1).
    name = safe_name(md.get('motor_name'))
    if out_dir is None:
        # Çökme sonrası kalanları topla (D10), sonra kendi dizinini aç.
        purge_stale_workspaces()
        out_dir = new_workspace('hrma_step_')
    else:
        os.makedirs(out_dir, exist_ok=True)
    out_dir = os.path.abspath(out_dir)

    # ---- boyutlar (mm) — girdi yukarıda METRE'ye indirgendi ----
    L_m = md.get('chamber_length')
    D_m = md.get('chamber_diameter')
    if not (isinstance(L_m, (int, float)) and np.isfinite(L_m) and L_m > 0
            and isinstance(D_m, (int, float)) and np.isfinite(D_m) and D_m > 0):
        raise StepExportDataError(
            'chamber_length / chamber_diameter could not be resolved from the '
            'analysis result (checked motor_geometry, the declared '
            'length_units and the top-level fields); refusing to emit a '
            'manufacturing STEP built from generator defaults.',
            invalid_fields=[
                {'field': f, 'reason': 'unresolved',
                 'accepted_paths': [f, f'motor_geometry.{f}']}
                for f in ('chamber_length', 'chamber_diameter')])
    L = float(L_m) * 1000.0
    D_ch = float(D_m) * 1000.0
    rc = D_ch / 2
    if has_grain:
        # ÖH D15 / defter P9B2-12: SESSİZ KIRPMA KALDIRILDI. Zarfı aşan grain
        # artık kırpılmaz; imalat katısı üretilmez ve gerekçesi adıyla verilir.
        # (Rota katmanı aynı kuralı 422 ile uygular; bu, uçtan geçmeyen
        # doğrudan çağrılar için ikinci kapıdır.)
        L_g = grain_geo['length'] * 1000.0
        # ÖH D35 · OH-ON-04: sığma, TANENİN BOYU değil YIĞININ boyu ile
        # sınanır — çok segmentli BATES'te aralar da yer kaplar. Boşluk
        # yayımlanmadığında yığın boyu tane boyuna eşittir (bitişik yerleşim),
        # yani kapı bugünküyle BİT-AYNI davranır.
        # ÖH V3 CAD A1 · H3: plan STL ile TEK fonksiyondan
        # (``grain_stack_plan``): açık plan yoksa yayımlanan segment SAYISI
        # tane boyunu eşit böler (hibrit çözücü sayıyı yayımlar, boyu değil).
        _yigin = grain_stack_plan(md, L_g)
        grain_plan = _yigin['plan']
        # Sığma kapısı ÖNCE koşar: "kasaya hiç giriyor mu" sorusu segment
        # bölümünden daha kaba ve daha temeldir. Ölçü, yayımlanan tane boyu
        # ile yığın boyunun BÜYÜĞÜDÜR — yani kapı eskisinden gevşek olamaz.
        L_stack = _yigin['stack_mm']
        if max(L_g, L_stack) > L:
            raise StepExportDataError(
                f'the solved grain is {max(L_g, L_stack):.2f} mm long but its '
                f'chamber is only {L:.2f} mm, so the grain does not fit '
                'inside the case; '
                'refusing to emit a manufacturing STEP whose grain is '
                'silently shortened to fit. Earlier releases clamped it here '
                'without saying so while the DXF of the same request drew the '
                'full solved length - the two files described the same motor '
                f'{L_g / L:.2f}x apart.',
                invalid_fields=[{
                    'field': 'chamber_length',
                    'reason': 'shorter_than_solved_grain',
                    'submitted_mm': round(L, 4),
                    'solved_grain_length_mm': round(L_g, 4),
                    'solved_grain_stack_mm': round(L_stack, 4)}])
        if grain_plan is not None and not grain_plan.get('derived'):
            # İki sayı da aynı çözücüden gelir (``L_grain`` ve ``L_grain/n``);
            # uyuşmuyorlarsa yanıtta İKİ AYRI tane boyu var demektir ve
            # hangisinin imalata gideceği KAZANILMAMIŞTIR.
            _toplam_seg = grain_plan['n'] * grain_plan['segment_mm']
            if abs(_toplam_seg - L_g) > GRAIN_SEGMENT_LENGTH_TOLERANCE_MM:
                raise StepExportDataError(
                    f'the analysis publishes {grain_plan["n"]} grain segments '
                    f'of {grain_plan["segment_mm"]:.4g} mm '
                    f'({_toplam_seg:.4g} mm of propellant) but the same '
                    f'response reports a grain length of {L_g:.4g} mm; the '
                    'two disagree, so it is not established which length goes '
                    'to manufacturing. Refusing to emit a STEP built on a '
                    'guess.',
                    invalid_fields=[{
                        'field': 'grain_design.segment_length_mm',
                        'reason': 'inconsistent_with_grain_length_mm',
                        'number_of_segments': grain_plan['n'],
                        'segment_length_mm': round(grain_plan['segment_mm'], 4),
                        'segments_total_mm': round(_toplam_seg, 4),
                        'grain_length_mm': round(L_g, 4)}])
        # ÖH V3 CAD A1 · H3 — tanenin yeri, çözücü yayımlıyorsa ONDAN
        # (``solver_grain_front_mm``; STL ve DXF aynı fonksiyonu okur).
        # Katı üretimine BAŞLAMADAN doğrulanır: yayımlanan düzen sığmıyor ya
        # da kapanmıyorsa çalışma dizinine yarım dosya yazılmaz. HAM girdi
        # okunur: normalize kopya ön/arka oda alanlarını çevirmez.
        # ÖH V3 CAD A2 · H7 — çözücü konum yayımlamıyorsa (katı) üreteç
        # kuralı da ARTIK aynı fonksiyondan (``grain_axial_layout_mm``):
        # STL ve DXF eskiden kendi kopya kurallarıyla 1,4 mm farklı yere ve
        # segmentsiz çiziyordu.
        try:
            grain_layout = grain_axial_layout_mm(motor_results, L, L_stack)
        except GrainLayoutError as _hata:
            raise StepExportDataError(
                str(_hata), invalid_fields=_hata.invalid_fields) from _hata
        r_p0 = grain_geo['port_initial'] * 1000.0 / 2
    # Cidar TEK çözümleyiciden gelir (üç motor tipinin üç ayrı anahtar şeması
    # orada tanınır): chamber_analysis / case_analysis / chamber_structure.
    from hrma.export.cad_visualization import (
        _MONTAJ_GIRISIM_TOLERANS_MM,
        _chamber_wall_design, _front_cap_design, _grain_outer_radius_m,
        PintleCADError, _injector_plate_design, _wall_sf_basis_text,
        InjectorPlateLayoutError, injector_plate_axial_span_mm,
        injector_plate_hole_layout, nozzle_wall_profile,
        two_layer_wall_cad_geometry,
        pintle_assembly_refusal, pintle_cad_geometry, pintle_type_claimed)
    wall_design = _chamber_wall_design(md)
    wall_m = wall_design['thickness_m']
    if wall_m is None:
        # ÖH D30 / OH-D29-09: kabul edilen yolların listesi ELLE
        # YAZILMAZ — cidarı çözen tablonun (``CHAMBER_WALL_SCHEMAS``)
        # kendisinden türetilir, yoksa tabloya eklenecek dördüncü bir şema
        # ret metninde görünmez ve künye sessizce bayatlardı (TEK KAYNAK).
        from hrma.export.cad_visualization import CHAMBER_WALL_SCHEMAS
        _kabul = [f'structural_analysis.{blok}.{anahtar}'
                  for blok, kullanilan, onerilen, _yetkili in
                  CHAMBER_WALL_SCHEMAS
                  for anahtar in (kullanilan, onerilen)]
        raise StepExportDataError(
            'chamber wall thickness is not available from the structural '
            'analysis (looked for chamber_analysis / case_analysis / '
            'chamber_structure); refusing to emit a manufacturing STEP with '
            'an assumed wall. Run the structural analysis first. The exact '
            'paths this export reads are listed in invalid_fields'
            '[0].accepted_paths.',
            invalid_fields=[{
                'field': _kabul[0],
                'reason': 'not_supplied',
                'accepted_paths': _kabul}])
    wall = wall_m * 1000.0
    # Grain DIŞ yarıçapı: ÇÖZÜCÜNÜN kendi çapından, mesh'le AYNI çözümleyici
    # üzerinden (TEK KAYNAK: cad_visualization._grain_outer_radius_m).
    #
    # ÖH D15 / defter P9B2-03. Eski kural ``r_go = rc - liner`` idi ve
    # ``liner = min(max(0,02.D_ch; 1,5); 5,0)`` hiçbir çözücüden gelmeyen bir
    # üreteç sabitiydi. Ölçüldü (31 Ağustos 2026, ``motor_solid`` fikstürü):
    # çözücü ``grain_design.outer_diameter_mm = 100,000`` derken üretilen
    # ``fuel_grain.step`` sınır kutusu Ø**96,000** mm — itici hacmi -%8,6,
    # web -%5,7 ve HİÇBİR çıktı bu "liner"ı beyan etmiyordu. Aynı koşunun
    # STL'i (P9B1-04 onarımından sonra) çözücünün Ø100'ünü çiziyordu: tek
    # pakette iki farklı grain. Çap artık çözücüden gelir; çözücü çapı
    # yayımlamıyorsa grain UYDURULMAZ, çizilmez ve gerekçesi adlandırılır.
    grain_r_outer_m, grain_r_outer_src = _grain_outer_radius_m(md)
    grain_not_drawn_reason = None
    if has_grain and grain_r_outer_m is None:
        has_grain = False
        grain_not_drawn_reason = (
            'fuel grain NOT modelled: ' + grain_r_outer_src
            + '; the outer diameter is NOT derived from a generator liner '
              'rule, because that silently shrank the propellant')
    # Ön kapak: cidarla AYNI ilke (P15B4-10, ÖH D21 / P9B1-17).
    #
    # D15/Z2'de kalınlık tek çözümleyiciye toplanmış ama analiz YOKKEN üreteç
    # kuralı (1,6 x cidar, taban 8 mm) çalışmaya devam ediyordu; künye
    # "ASSUMED" diyordu, imalata giden sayı yine uydurma idi. ÖLÇÜLDÜ
    # (35aa279, once.json bölüm F): aynı gövdede cidar ``None`` dönüp bu
    # üretici REDDEDERKEN kapak 8,00 mm üretiliyordu — tek dosyada iki zıt
    # hüküm. Kapak da basınç sınırının parçasıdır (gerilmesi Roark Tbl. 11.2
    # ile structural_analysis._analyze_end_caps'te hesaplanır), dolayısıyla
    # doğru davranış cidarınkiyle aynıdır: analiz yoksa sayı uydurulmaz.
    # Bunun kapısı ``_front_cap_design(require_analysis=True)`` olarak
    # yazıldı — ama aşağıdaki gerekçeyle BU ÇAĞRIYA henüz bağlanmadı.
    #
    # ÖH D21 KAPANIŞ NOTU — KAPI BU DALGADA BAĞLANMADI. ``require_analysis=True``
    # denendi ve ÖLÇÜLDÜ: katı ve sıvı motorların yapısal analizi kapak
    # kalınlığı HİÇ yayımlamadığı için (``case_analysis`` + ``grain_structural``
    # + ``assembly_integrity`` var, ``end_cap_analysis`` yok;
    # ``assembly_integrity.closure_joint.status == 'not_sized'``) imalat STEP'i
    # o iki motor tipinde tamamen kayboluyordu — dört dosyada 27 bekçi
    # kırmızıya döndü (test_faz5_cizim_birim, test_d15_ihracat_a2,
    # test_z5guard_urun_tur, test_z5guard_kunye_tutar). Kalemin GERÇEK kapanışı
    # kapağın yapısal analizde BOYUTLANDIRILMASIDIR (girdileri hazır:
    # ``chamber_pressure``, ``case_analysis.yield_strength_mpa``,
    # ``design_safety_factor``, ``case_material``; formül
    # ``structural_analysis._analyze_end_caps``, Roark Tbl. 11.2) ve orası
    # yapisal-sistem / kati / sivi sahasıdır. Kapı mekanizması
    # ``_front_cap_design(require_analysis=...)`` olarak HAZIR duruyor ve
    # bekçisi tests/test_d21_ihracat_a1.py'de; kapak analizi o kulvarlarda
    # üretilir üretilmez burada tek satırla açılır.
    cap_design = _front_cap_design(md, wall_mm=wall, bore_radius_mm=rc)
    cap = cap_design['thickness_mm']
    if cap is None:
        raise StepExportDataError(
            'closure head thickness could not be resolved; refusing to emit '
            'a manufacturing STEP with an undeclared head. Reason: '
            + str(cap_design.get('source') or 'not available'),
            invalid_fields=[{
                'field': 'structural_analysis.end_cap_analysis'
                         '.flat_head_thickness',
                'reason': 'not_supplied',
                'accepted_paths': [
                    'structural_analysis.end_cap_analysis'
                    '.flat_head_thickness',
                    'structural_analysis.end_cap_analysis'
                    '.head_thickness_used_mm'],
                'resolver_source': str(cap_design.get('source')
                                       or 'not available')}])

    # ---- Enjektör girdileri: katı üretimine BAŞLAMADAN doğrula ----
    # v2.6.27 dürüstlük kapısı: "12 delik × Ø1,5 mm" uydurma varsayılanları
    # KALDIRILDI. Ölçüldü (denetçi, 2026-08-04): enjektör verisi hiç olmayan
    # bir sonuçla bile buradan 12 delikli bir "imalat" plakası çıkıyordu;
    # ham sıvı sonucunda ise motorun GERÇEKTEN hesapladığı plan
    # (``number_of_elements`` / ``fuel_orifice_diameter_mm``) okunmayıp
    # yerine yine 12 × Ø1,5 mm uyduruluyordu. Yeni sözleşme iki hâli ayırır:
    #
    # * Sonuç bir enjektör bloğu TAŞIYOR ama plan çözülemiyor (boş blok ya da
    #   motorun ``status: not_analyzed`` beyanı) -> REDDET (A8 ilkesi).
    #   Motorun kendi sözleşmesi (hybrid_rocket_engine, v2.6.26) delik planı
    #   üretilemediğinde uydurma yedek üretmez — imalat çıktısı, motorun
    #   reddettiği planı uyduramaz.
    # * Sonuç enjektörden HİÇ söz etmiyor (ör. katı motor sonucu varsayılan
    #   'hybrid' rotasından geçti) -> parça uydurulMAZ ve çizilMEZ — grain
    #   ilkesinin (H4-1: "yalnız sonuçta gerçekten varsa üretilir") eşleniği.
    #
    # Doğrulama katı üretiminden ÖNCE yapılır ki ret hâlinde çalışma dizinine
    # yarım dosya yazılmasın.
    #
    # ÖH Z5S / defter P9B2-01 (KRİTİK): plan artık HER DEVRE için ayrı
    # çözülür. Eski kapı TEK bir (sayı, çap) çifti okuyordu ve sıvı motorda o
    # çift YAKIT devresiydi — oksitleyici plakaya %0 iniyordu.
    if has_injector:
        inj = md.get('injector_design')
        if not isinstance(inj, dict):
            inj = md.get('injector')
        if not isinstance(inj, dict):
            # ÖH D24 / P15B4-04 — ``resolve_injector_plan`` ile AYNI kaynak
            # zinciri (panel yedeği). Eskiden burası panelde kalan sonucu
            # göremediği için ``inj`` None kalıyor, aşağıdaki
            # ``inj.get('orifice_ring_radius_mm')`` ham
            # ``'NoneType' object has no attribute 'get'`` ile düşüyordu —
            # kullanıcı STEP'in NEDEN üretilmediğini okuyamıyordu.
            inj = md.get('injector_results')
        if not isinstance(inj, dict):
            inj = {}
        plan = resolve_injector_plan(md, motor_type=motor_type)
        if not plan['claimed']:
            has_injector = False  # sonuçta enjektör iddiası yok — çizilmez
    # ÖH D32 / OH-D31-16 — PLAKA KALINLIĞI KAPISI: KARDEŞ ÜRETİCİYLE AYNI
    # ÇÖZÜMLEYİCİ.
    #
    # ÖLÇÜLDÜ (taban dd1dcddc, ``once_oh_d31_16.json``): ham
    # ``/calculate_liquid`` sonucu iki katı üreticisine verildiğinde
    #     STL  -> chamber, nozzle                      (2 parça)
    #     STEP -> chamber, injector, nozzle            (3 parça)
    # iniyordu; ``/api/export-complete-zip`` ikisini karşılaştırıp paketi
    # **HTTP 422** ile reddediyordu (``only_in_step = ['injector']``). Yani
    # sıvı motorun komple tasarım paketi ÜRÜNDE HİÇ ÜRETİLEMİYORDU. Kapı
    # doğru davranıyordu; ayrışan üreticilerdi.
    #
    # Kök: ÖH D15 / defter P9B1-13 doktrini YARIM uygulanmış. Orada ölçülen
    # kusur şuydu — aynı koşuda enjektör plakası DÖRT ayrı sayıydı ve
    # üreticiler kamaranın ÖN KAPAK kalınlığını plaka yerine koyuyordu
    # (mesh/gerçek oranı 10,0x). ``cad_visualization`` o dalgada
    # ``_injector_plate_design``e bağlandı: plaka kalınlığı yayımlanmamışsa
    # plaka ÇİZİLMEZ, TARTILMAZ, ihraç edilmez. Bu modül ise bağlanmadı ve
    # ``t_inj = cap_design['flat_mm']`` ile TAM O YASAK İKAMEYİ sürdürdü
    # ("kamara kapağının kalınlığı ... enjektör plakası yerine geçemez"),
    # kapak da yoksa saf bir üreteç sabitine düşüyordu.
    #
    # İki bekçi aynı dosyada, AYNI fikstürde çelişiyordu:
    #   tests/test_export_generators.py::TestSTLQuality
    #       ::test_injector_orifices_actually_drilled  -> STL'de plaka YOK
    #   tests/test_export_generators.py::TestSTEP
    #       ::test_step_assembly_roundtrip             -> STEP'te plaka VAR
    #
    # Doktrin 1: beyan çözüm değildir — parça adına "ASSUMED plate thickness"
    # yazmak uydurma kalınlığı meşrulaştırmaz. Doktrin 4: kalınlık İKİ yerde
    # ayrı kuralla türetilmez. Kalınlık artık TEK çözümleyiciden gelir;
    # çözülemiyorsa parça çizilmez ve gerekçesi montaj adında yayımlanır
    # (çizilmeyen grain'in kanalıyla aynı).
    #
    # SIRA ÖNEMLİ: bu kapı, ORİFİS REDDİNDEN SONRA koşar. "Enjektör iddia
    # ediliyor ama delikleri çözülemiyor" hâli bir REDDİR (aşağıdaki
    # ``StepExportDataError``) ve plaka kalınlığının yokluğu onu YUTAMAZ;
    # yoksa boş/``not_analyzed`` enjektör bloğu sessizce parçasız bir pakete
    # dönüşürdü.
    plate_design = _injector_plate_design(md)
    injector_not_drawn_reason = None
    # V301 bilinen C2 — PINTLE: delik planı değil KANONİK geometri çizilir.
    # Devrenin ``number_of_orifices`` planı pintle'da akış alanı EŞDEĞERİDİR
    # (çözücünün beyanı: "The pintle is NOT drilled this way"); onun yokluğu
    # pintle'ı reddettirmez, pintle geometrisinin yokluğu reddettirir.
    pintle_geo = None
    pintle_secili = has_injector and pintle_type_claimed(md)
    if has_injector:
        if not plan['circuits'] and not pintle_secili:
            raise StepExportDataError(
                'injector orifice count / diameter could not be resolved '
                'from the analysis result (looked for injector_design / '
                'injector: number_of_orifices | n_holes | number_of_elements '
                'and orifice_diameter_mm | hole_diameter | '
                'fuel_orifice_diameter_mm, plus the per-circuit fields '
                'injector_design_detail.ox_circuit / .fuel_circuit; the '
                'injector circuit model may have reported '
                'status=not_analyzed; refusing to emit a manufacturing STEP '
                'built from generator defaults. The exact paths this export '
                'reads are listed in invalid_fields[0].accepted_paths.',
                invalid_fields=[{
                    'field': 'injector_design.number_of_orifices',
                    'reason': 'unresolved',
                    'accepted_paths': [
                        'injector_design.number_of_orifices',
                        'injector_design.n_holes',
                        'injector_design.number_of_elements',
                        'injector_design.orifice_diameter_mm',
                        'injector_design.hole_diameter',
                        'injector_design.fuel_orifice_diameter_mm',
                        'injector_design_detail.ox_circuit',
                        'injector_design_detail.fuel_circuit'],
                    'circuit_model_note': plan.get('note')}])
        # Orifisler çözüldü; sıra PLAKANIN KENDİSİNDE (yukarıdaki nota bak).
        # Kalınlık çözülemiyorsa parça çizilmez: delinecek yüzeyin kalınlığı
        # bilinmeden delik derinliği de imal edilemez.
        if pintle_secili:
            # Katı üretimine BAŞLAMADAN: kanonik geometri yoksa, okunamıyorsa
            # ya da çizilemiyorsa ADLI ret (düz plakaya sessiz dönüş YOK).
            # Plaka kalınlığı yayımlanmamışsa (pintle çözümleri yayımlamaz)
            # yüz plakası çizilmez, direk ve uç delikleri çizilir (künyeli).
            try:
                pintle_geo = pintle_cad_geometry(md)
            except PintleCADError as _hata:
                raise StepExportDataError(
                    str(_hata) + '; refusing to emit a manufacturing STEP.',
                    invalid_fields=_hata.invalid_fields) from None
            if pintle_geo['not_drawn_reason']:
                has_injector = False
                injector_not_drawn_reason = pintle_geo['not_drawn_reason']
                pintle_geo = None
        elif plate_design['thickness_m'] is None:
            has_injector = False
            injector_not_drawn_reason = plate_design['source']
    if has_injector and pintle_geo is None:
        # Halka yarıçapı: hiçbir çözücü orifis YERLEŞİMİNİ modellemez (devre
        # modeli sayı/çap/ΔP verir, radyal konum vermez). Delik sayısı/çapının
        # aksine bu "çözülemedi" değil "modellenmiyor" hâlidir; her enjektör
        # STEP'ini reddetmek imalat çıktısını tümden öldürürdü. Depodaki
        # yerleşik kalıp (safety_analysis 'ASSUMED L/D', water_hammer
        # 'ASSUMED material') izlenir: değer gerçek desen verisinden
        # gelmiyorsa katı ANCAK açık 'ASSUMED' beyanıyla çizilir ve beyan
        # STEP dosyasının içinde, parça adında taşınır (CAD ağacında görünür).
        # İLK devre eski yerinde (0,7·R) kalır: tek devre yayımlayan motorun
        # katısı böylece onarım öncesiyle BİT-AYNI çıkar.
        # V301 CAD-2 kalem 5: halka, açı, delinen çap ve plaka yarıçapı STL
        # ile TEK çözümleyiciden (``injector_plate_hole_layout``). Eski kod
        # halkayı ``frac * rc`` ile, plakayı ``rc - 0,5`` (beyansız) ile
        # kuruyordu; STL plaka yarıçapını ``_injector_plate_design``den
        # alıyordu (ölçüm: docs/scofield/raw/OH/V301/bilinen/cad2).
        plate_r_mm = (plate_design['radius_m'] * 1000.0
                      if plate_design['radius_m'] else None)
        try:
            yerlesim = injector_plate_hole_layout(md, plan['circuits'],
                                                  plate_r_mm)
        except InjectorPlateLayoutError as _hata:
            raise StepExportDataError(
                str(_hata) + '; refusing to emit a manufacturing STEP.',
                invalid_fields=[{'field': 'injector_design.number_of_orifices',
                                 'reason': str(_hata).split(':', 1)[0]}]
            ) from None
        for circuit, yer in zip(plan['circuits'], yerlesim):
            circuit['ring_r_mm'] = yer['ring_r_mm']
            circuit['ring_assumed'] = yer['ring_assumed']
            circuit['ring_fraction'] = yer['ring_fraction']
            circuit['layout'] = yer

    # ---- Kontur ve katman kapıları: katı kurulmadan ÖNCE ----
    # İki katmanlı rejeneratif cidarın katman kaydı eksik ya da tutarsızsa
    # tek gövdeye sessiz dönüş yok.
    try:
        iki_katman = two_layer_wall_cad_geometry(md)
    except ValueError as _hata:
        raise StepExportDataError(
            str(_hata) + '; refusing to emit a manufacturing STEP.',
            invalid_fields=[{'field': 'structural_analysis.chamber_structure'
                                      '.wall_layers',
                             'reason': str(_hata).split(':', 1)[0]}]) from None
    if (iki_katman is not None
            and abs(iki_katman['stack_mm'] - wall) > 1e-9 * max(1.0, wall)):
        raise StepExportDataError(
            'two_layer_wall_stack_not_drawn_wall: the two-layer stack '
            f"{iki_katman['stack_mm']:.4f} mm is not the drawn chamber "
            f'wall {wall:.4f} mm; refusing to emit a manufacturing STEP.',
            invalid_fields=[{
                'field': 'structural_analysis.chamber_structure'
                         '.wall_stack_thickness_mm',
                'reason': 'two_layer_wall_stack_not_drawn_wall'}])
    # Lüle: çözücü kontur boyunu yayımlamıyorsa ve pürüzsüz eğri kapıdan
    # geçmiyorsa dosya yazılmaz (planın kontur kuralı aynı örnekleyicidir;
    # B-spline denetimi yalnız buradadır).
    noz_profile = nozzle_wall_profile(md, unit='mm',
                                      require_solved_length=True)
    meta = noz_profile['meta']
    noz_wall = noz_profile['wall_design']
    _contour_bspline_edge(
        [(L + z, r) for z, r in noz_profile['inner']],
        meta['noz_type'] == NOZZLE_TYPE_CONE,
        throat_radius_curvature_mm=meta['throat_radius_curvature_mm'],
        unreadable_angle_fields=meta['unreadable_angle_fields'])
    if has_grain:
        r_go = grain_r_outer_m * 1000.0
        if r_go > rc:
            raise StepExportDataError(
                f'the solved grain outer diameter is {2 * r_go:.2f} mm but '
                f'the chamber bore is only {2 * rc:.2f} mm, so the grain '
                'cannot be loaded into its own case; refusing to emit a '
                'manufacturing STEP for a grain that does not fit '
                f'(source: {grain_r_outer_src}).',
                invalid_fields=[{
                    'field': 'chamber_diameter',
                    'reason': 'smaller_than_solved_grain_outer_diameter',
                    'submitted_bore_mm': round(2 * rc, 4),
                    'solved_grain_outer_diameter_mm': round(2 * r_go, 4),
                    'grain_outer_diameter_source': str(grain_r_outer_src)}])
    zg0 = grain_layout['front_mm'] if has_grain else None
    if has_injector:
        if pintle_geo is not None:
            _red = pintle_assembly_refusal(pintle_geo, L, zg0,
                                           r_p0 if has_grain else None)
            if _red is not None:
                raise StepExportDataError(
                    str(_red) + '; refusing to emit a manufacturing STEP.',
                    invalid_fields=_red.invalid_fields)
            inj_t, inj_x0, inj_x1 = (pintle_geo['plate_t'], pintle_geo['x0'],
                                     pintle_geo['x_face'])
        else:
            inj_t = plate_design['thickness_m'] * 1000.0
            inj_x0, inj_x1, inj_yerlesim = injector_plate_axial_span_mm(inj_t)
        if inj_t is not None and inj_x1 > L:
            raise StepExportDataError(
                f'the injector plate resolved to {inj_t:.2f} mm but the '
                f'chamber is only {L:.2f} mm long, so the plate would not '
                'fit inside it; refusing to emit a manufacturing STEP with a '
                'plate that pierces the chamber.',
                invalid_fields=[{
                    'field': 'chamber_length',
                    'reason': 'shorter_than_injector_plate',
                    'submitted_mm': round(L, 4),
                    'plate_thickness_mm': round(inj_t, 4),
                    'plate_seat_x_mm': inj_x0}])
        # Taneyle girişim: STL üreticisinin kapısıyla AYNI hüküm. İç içe
        # geçmiş iki parça imal edilemez, beyanla da yayımlanmaz.
        if has_grain and inj_x1 - zg0 > _MONTAJ_GIRISIM_TOLERANS_MM:
            raise StepExportDataError(
                f'the injector plate ends at x = {inj_x1:.2f} mm but the '
                f'fuel grain starts at x = {zg0:.2f} mm, so the two solids '
                f'overlap by {inj_x1 - zg0:.2f} mm; no assembly is exported '
                'with interpenetrating parts.',
                invalid_fields=[{
                    'field': 'injector_results.plate_structural'
                             '.plate_thickness_mm',
                    'reason': 'injector_plate_intersects_fuel_grain',
                    'plate_end_mm': round(inj_x1, 4),
                    'grain_front_mm': round(zg0, 4)}])

    # ---- Katılar: CAD planı v2 (CV-8) ----
    from hrma.export.cad_solids import write_step
    paket = build_export_bundle(motor_results, motor_type)
    bilesen = paket.components
    cizilen = {p['id']: p for p in paket.plan['parts']}
    eksik = {n['id']: n for n in paket.plan['not_modelled']}

    # ---- Künyeler: beyan parça ADINDA taşınır ----
    # Dosyayı açan imalatçı kaynağı ve varsayımı CAD ağacında görür.
    chamber_notes = [f'wall {wall:.2f} mm - '
                     + drawn_wall_source(wall_design, paket.plan)]
    if iki_katman is not None:
        chamber_notes.append(
            f"liner {iki_katman['liner_mm']:.2f} mm + channel layer "
            f"{iki_katman['channel_mm']:.2f} mm "
            f"({iki_katman['liner']['material']}), closeout "
            f"{iki_katman['closeout_mm']:.2f} mm "
            f"({iki_katman['closeout']['material']})")
    if wall_design['recommended_mm'] is not None:
        chamber_notes.append(
            f"structural sizing recommends {wall_design['recommended_mm']:.2f} mm")
    # Cidarın DOĞRULANMA durumu (P9B2-07). ``safety_factor_is_measured``
    # ``None`` ise analiz SF yayımlamıyor demektir; sayı uydurulmaz.
    _sf = wall_design['safety_factor']
    _measured = wall_design['safety_factor_is_measured']
    _sf_dayanak = (wall_design['safety_factor_basis']
                   or _wall_sf_basis_text(wall_design))
    if _measured is not None and _sf is not None:
        chamber_notes.append(
            f'safety factor at this wall = {_sf:.4f}'
            + ('' if _sf >= 1.0 else ' - BELOW 1.0, THE WALL FAILS')
            + ('' if _measured else ' - NOT A VERIFICATION, basis: '
               + _sf_dayanak))
    else:
        chamber_notes.append(
            'safety factor at this wall NOT PUBLISHED by this analysis; '
            'basis: ' + _sf_dayanak)
    kapak = next((i for i in FORWARD_CLOSURE_IDS if i in cizilen), None)
    chamber_notes.append(
        f"closure head {cap:.2f} mm - {cap_design['source']}" if kapak else
        'closure head NOT drawn - ' + next(
            (eksik[i]['reason'] for i in FORWARD_CLOSURE_IDS if i in eksik),
            'not in the part plan'))
    if noz_wall.get('two_layer') is not None:
        noz_notes = [f"wall {noz_profile['wall']:.2f} mm - "
                     f"{noz_wall['source']}", noz_wall['two_layer']['notes'][0]]
    elif noz_wall['published']:
        noz_notes = [f"wall {noz_profile['wall']:.2f} mm - "
                     f"{noz_wall['source']}"]
    else:
        noz_notes = [
            f"wall {noz_profile['wall']:.2f} mm - ASSUMED generator rule "
            f'max({NOZZLE_WALL_MIN_MM:.2f} mm, '
            f'{NOZZLE_WALL_THROAT_FRACTION:g} x throat diameter); NOT from a '
            'structural or thermal analysis of the nozzle']
        if not noz_wall['throat_resolved']:
            noz_notes.append(
                'throat diameter could not be resolved from this result, so '
                'the generator fallback '
                f'{NOZZLE_WALL_THROAT_FALLBACK_M * 1000:.2f} mm was used in '
                'that rule')
    etiket = {'chamber': 'chamber (' + '; '.join(
        chamber_notes + ([] if 'nozzle' in bilesen else [
            'the liner and the jacket run in one piece to the nozzle exit, '
            'so there is no separate nozzle file'])) + ')',
        'nozzle': 'nozzle (' + '; '.join(noz_notes) + ')'}
    if 'fuel_grain' in bilesen:
        etiket['fuel_grain'] = _grain_label(
            grain_plan, L_g, r_go, grain_r_outer_src,
            grain_layout['note'] + '; '
            + grain_radial_clearance_note(motor_results, rc, r_go) + '; '
            + grain_section_note(motor_results)) if has_grain else 'fuel_grain'
    if pintle_geo is not None and has_injector:
        # Pintle direği plan türlerinde yok: plaka ile birlikte kanonik
        # pintle geometrisinden kurulur (STL aynı katıyı okur).
        parcalar = [f"pintle post (d{pintle_geo['d_post']:.3f} mm, tip at "
                    f"x = {pintle_geo['x_tip']:.3f} mm)"]
        if pintle_geo['plate_t'] is not None:
            parcalar.insert(0, 'pintle faceplate (annulus bore '
                            f"d{pintle_geo['bore']:.3f} mm)")
        etiket['injector'] = 'injector (pintle; ' + '; '.join(
            parcalar + list(pintle_geo['notes'])) + ')'
    elif 'injector' in bilesen and has_injector:
        etiket['injector'] = _injector_label(
            plan, inj_t, plate_design['source'], inj_yerlesim,
            paket.plan, cizilen)

    # ---- Montaj künyesi: eksen, ÇİZİLMEYEN parçalar, boy uzlaştırması ----
    asm_notes = [f"plan {paket.signature}", STEP_AXIS_NOTE]
    from hrma.export.assembly_solids import assembly_chambers
    if assembly_chambers(md) > 1:
        asm_notes.append(f'1 of {assembly_chambers(md)} identical chambers is '
                         'drawn')
    if grain_not_drawn_reason:
        asm_notes.append(grain_not_drawn_reason)
    if injector_not_drawn_reason or (has_injector
                                     and 'injector' not in bilesen):
        asm_notes.append('injector plate NOT modelled: ' + (
            injector_not_drawn_reason or next(
                (eksik[i]['reason'] for i in INJECTOR_PLATE_IDS
                 if i in eksik), 'not in the part plan')))
    kanal_notu = None if paket.channels_cut else _cooling_channel_note(md)
    if kanal_notu:
        asm_notes.append(kanal_notu)
    asm_notes.extend(paket.notes)

    files = StepPackage()
    files.bundle = paket
    solids = []
    for key, katilar in bilesen.items():
        # Tek katılı bileşen de Compound'dur: künye üst düğümde, plan adı
        # yaprakta durur (yaprak adı = plan adı, bütün çıktılarda aynı).
        solids.append(Compound(children=[k for _ad, k in katilar],
                               label=etiket.get(key, key)))
        files[key] = os.path.join(out_dir, f'{name}_{key}.step')
        write_step(solids[-1], files[key])
    asm_notes.append(_assembly_length_note(
        md, assembly_solids=solids,
        cap=(_drawn_closure_length_mm(cizilen[kapak], cap)
             if kapak else 0.0),
        convergent_mm=(meta or {}).get('z_throat')))
    files['assembly'] = os.path.join(out_dir, f'{name}_assembly.step')
    write_step(Compound(children=solids, label='HRMA_motor_assembly ('
                        + '; '.join(asm_notes) + ')'), files['assembly'])
    return files


# ---------------------------------------------------------------------------
# CV-8 — plan katıları: STEP, STL, çizim ve parça listesinin ortak girdisi
# ---------------------------------------------------------------------------
FORWARD_CLOSURE_IDS = ('S02', 'H02', 'L16')
INJECTOR_PLATE_IDS = ('H03', 'L01')
#: Plan parça kimliği -> dosya bileşeni. Dosya adları (``chamber``,
#: ``nozzle``, ``fuel_grain``, ``injector``) kullanıcının ve tüketicilerin
#: bildiği adlardır; içindeki katılar plan adını taşır. Listede olmayan parça
#: kendi plan adıyla ayrı dosya olur.
COMPONENT_OF_PART = {
    'S01': 'chamber', 'H01': 'chamber', 'L05': 'chamber', 'L07': 'chamber',
    **{i: 'chamber' for i in FORWARD_CLOSURE_IDS},
    'S09': 'nozzle', 'H10': 'nozzle', 'L10': 'nozzle',
    'S05': 'fuel_grain', 'H07': 'fuel_grain',
    **{i: 'injector' for i in INJECTOR_PLATE_IDS},
}
#: Dosyaların pakette yazılma sırası; ötekiler bunların ardından.
COMPONENT_ORDER = ('chamber', 'nozzle', 'fuel_grain', 'injector')
#: Kamara cidarının okunduğu yapısal blok -> motor tipi
#: (``cad_visualization.CHAMBER_WALL_SCHEMAS`` adları).
_MOTOR_TYPE_OF_SCHEMA = {'case_analysis': 'solid',
                         'chamber_structure': 'liquid',
                         'chamber_analysis': 'hybrid'}


class StepPackage(dict):
    """``generate_step_assembly``ın döndürdüğü ``{bileşen: yol}`` sözlüğü.

    ``bundle``: dosyaların kurulduğu ``ExportBundle`` (parça listesi, README
    ve imza oradan okunur)."""
    bundle = None


class ExportBundle:
    """Aynı plandan kurulan katılar ve onları paylaşan bütün çıktılar.

    ``plan``: CAD planı v2; ``solids``: ``{plan adı: katı}``;
    ``components``: ``{bileşen: [(plan adı, katı), ...]}``; ``notes``:
    ayrıntı düzeyi düşürüldüyse nedeni."""

    def __init__(self, plan, solids, components, notes, extra_parts=()):
        self.plan = plan
        self.solids = solids
        self.components = components
        self.notes = list(notes)
        #: Planda olmayan ama çizilen parça kayıtları (pintle direği).
        self.extra_parts = list(extra_parts)
        self._fused = {}
        self._volumes = None

    @property
    def signature(self):
        return self.plan['plan_signature']

    @property
    def motor_type(self):
        return self.plan['motor_type']

    @property
    def parts(self):
        """Çizilen bütün parça kayıtları (plan sırası + ek parçalar)."""
        return list(self.plan['parts']) + self.extra_parts

    @property
    def volumes(self):
        """``{plan adı: hacim [mm3]}``, uyarlamalı integralle; bir kez."""
        if self._volumes is None:
            from hrma.export.cad_solids import solid_volume_mm3
            self._volumes = {ad: solid_volume_mm3(k)
                             for ad, k in self.solids.items()}
        return self._volumes

    @property
    def channels_cut(self):
        return any(p['geometry']['kind'] == 'channel_array'
                   for p in self.plan['parts'])

    def fused(self, component=None):
        """Bileşenin (``None``: bütün motorun) OCC birleşimi."""
        if component not in self._fused:
            adlar = [ad for k, v in self.components.items()
                     if component in (None, k) for ad, _k in v]
            self._fused[component] = fuse_plan_parts(self, adlar)
        return self._fused[component]


def drawn_wall_source(wall_design, plan):
    """Cidar künyesi, çizilenle uyumlu.

    ``_chamber_wall_design`` iki katmanlı cidarda "kanallar kesilmedi" notunu
    ekler; plan kanalları kesiyorsa o cümlenin yerini gerçek durum alır."""
    from hrma.export.cad_visualization import TWO_LAYER_DRAWING_NOTE_EN
    kaynak = str(wall_design['source'])
    astar = next((p for p in plan['parts']
                  if p['geometry']['kind'] == 'channel_array'), None)
    bas = TWO_LAYER_DRAWING_NOTE_EN.split('{', 1)[0]
    if astar is None or bas not in kaynak:
        return kaynak
    k = astar['geometry']['channels']
    return (kaynak[:kaynak.index(bas)].rstrip('; ')
            + f"; channelled liner and jacket drawn as two solids, "
              f"{k['count']} channels of {k['width_mm']:.2f} x "
              f"{k['depth_mm']:.2f} mm cut")


def plan_motor_type(md, motor_type=None):
    """Planın motor tipi: istekten, istek söylemiyorsa yayımlanan yapısal
    bloktan. ``'hybrid'`` üretecin varsayılanıdır (çağıran tipi söylememiş
    olabilir); yapısal blok başka bir motoru gösteriyorsa blok geçerlidir."""
    from hrma.export.cad_visualization import _chamber_wall_design
    tip, _hata = normalise_step_motor_type(motor_type)
    if tip in (None, 'hybrid'):
        sema = _chamber_wall_design(md)['schema']
        return _MOTOR_TYPE_OF_SCHEMA.get(sema) or tip or 'hybrid'
    return tip


def _plan_input(motor_results, motor_type):
    """Planın girdisi: ``(gövde, motor tipi, metreye indirgenmiş gövde)``."""
    from hrma.export.cad_visualization import _injector_plate_design
    from hrma.export.motor_geometry import normalise_export_geometry
    md, _rapor = normalise_export_geometry(motor_results)
    tip = plan_motor_type(md, motor_type)
    girdi = dict(motor_results)
    # Plan plaka kalınlığını yalnız ``injector_design``dan okur; enjektör
    # paneli de yayımlayabilir. Tek çözümleyicinin sayısı plana verilir.
    plaka = _injector_plate_design(md)
    blok = girdi.get('injector_design')
    if (tip != 'solid' and plaka['thickness_m'] is not None
            and 'injector_results' in plaka['source']
            and not (isinstance(blok, dict)
                     and finite_number(blok.get('plate_thickness_mm')))):
        girdi['injector_design'] = dict(
            blok if isinstance(blok, dict) else {},
            plate_thickness_mm=plaka['thickness_m'] * 1000.0,
            plate_thickness_basis=plaka['source'])
    return girdi, tip, md


#: Planın denenen ayrıntı düzeyleri: kanallı astar ve gerçek orifis deseni;
#: bu motorda kurulamıyorsa zarf (nedeni ``notes``ta adıyla).
PLAN_DETAIL_ORDER = ('full', 'envelope')


def build_export_plan(motor_results, motor_type=None, consume=None):
    """Dışa aktarılan bütün dosyaların CAD planı: ``(plan, notlar)``.

    ``consume(plan)`` verilirse (katı kurucu) aynı düzeyde o da koşar ve
    başarısızsa bir alt düzeye inilir; döner ``(plan, notlar, sonuç)``."""
    from hrma.export.cad_solids import CadSolidsError
    from hrma.export.motor_assembly import (
        AssemblyPlanError, PlanInvariantError, build_plan)
    girdi, tip, _md = _plan_input(motor_results, motor_type)
    notlar, son_hata = [], None
    for ayrinti in PLAN_DETAIL_ORDER:
        try:
            plan = build_plan(girdi, tip, detail=ayrinti)
            if plan['status'] != 'ok':
                raise StepExportDataError(
                    'the CAD plan could not be anchored: chamber length, '
                    'bore and wall must all be published; refusing to draw '
                    'or build parts on a guessed frame.',
                    invalid_fields=plan.get('invalid_fields') or ())
            if consume is None:
                return plan, notlar
            return plan, notlar, consume(plan)
        except (AssemblyPlanError, CadSolidsError,
                PlanInvariantError) as hata:
            son_hata = hata
            notlar.append(f'the {ayrinti} detail level could not be built: '
                          f'{hata}')
    raise StepExportDataError(
        f'the CAD plan could not be turned into parts: {son_hata}; '
        'refusing to emit a manufacturing file.',
        invalid_fields=[{'field': 'motor_data', 'reason': getattr(
            son_hata, 'code', 'plan_not_buildable')}]) from son_hata


def build_export_bundle(motor_results, motor_type=None):
    """Motor sonucundan plan + katılar (``ExportBundle``)."""
    _require()
    from hrma.export.cad_solids import build_solids
    from hrma.export.cad_visualization import (
        pintle_cad_geometry, pintle_type_claimed)
    _girdi, tip, md = _plan_input(motor_results, motor_type)
    plan, notlar, katilar = build_export_plan(motor_results, motor_type,
                                              consume=build_solids)
    gruplar = {}
    for p in plan['parts']:
        anahtar = COMPONENT_OF_PART.get(p['id'].split('-')[0], p['name'])
        gruplar.setdefault(anahtar, []).append((p['name'],
                                                katilar[p['name']]))
    ek = []
    if tip != 'solid' and pintle_type_claimed(md):
        geo = pintle_cad_geometry(md)
        if not geo['not_drawn_reason']:
            _plaka, direk = _pintle_injector_solids(geo)
            direk = _single_valid_solid(direk, geo)
            direk.label = 'pintle_post'
            gruplar.setdefault('injector', []).append(('pintle_post', direk))
            katilar['pintle_post'] = direk
            ek.append(_pintle_post_record(geo, direk, plan))
    sirali = {k: gruplar[k] for k in COMPONENT_ORDER if k in gruplar}
    sirali.update((k, v) for k, v in gruplar.items() if k not in sirali)
    return ExportBundle(plan, katilar, sirali, notlar, ek)


def _single_valid_solid(sekil, geo):
    katilar = sekil.solids()
    if len(katilar) != 1 or not katilar[0].is_valid:
        raise StepExportDataError(
            'the pintle injector solid is not valid after drilling; '
            'refusing to emit a manufacturing STEP.',
            invalid_fields=[{'field': geo['source_path'],
                             'reason': 'pintle_injector_not_a_valid_solid'}])
    return katilar[0]


def _pintle_post_record(geo, kati, plan):
    """Pintle direğinin parça kaydı (plan parça biçimi, yalnız liste için)."""
    from hrma.export.cad_solids import solid_volume_mm3
    kunye = {'kind': 'solver', 'field': geo['source_path']}
    plaka = next((p for p in plan['parts']
                  if p['id'] in INJECTOR_PLATE_IDS), None)
    return {'id': 'pintle_post', 'name': 'pintle_post',
            'group': '20_injector', 'role': 'injector', 'class': 'structural',
            'material': (plaka or {}).get('material'),
            'geometry': {'kind': 'pintle_post'},
            'volume_mm3': solid_volume_mm3(kati),
            'dims': {'post_diameter_mm': {'value': geo['d_post'],
                                          'source': kunye},
                     'tip_position_mm': {'value': geo['x_tip'],
                                         'source': kunye}},
            'bbox_mm': {'x_mm': [geo['x0'], geo['x_tip']],
                        'r_mm': [0.0, geo['d_post'] / 2.0]},
            'declared': list(geo['notes'])}


def _grain_label(grain_plan, boy, r_dis, r_kaynak, yerlesim):
    """Tane künyesi: segment sayısı ve boyu nereden geldi."""
    dis = f'outer diameter {2 * r_dis:.2f} mm from {r_kaynak}; {yerlesim})'
    if grain_plan is not None and grain_plan['n'] > 1:
        n, seg = grain_plan['n'], grain_plan['segment_mm']
        tur = ('grain segments' if grain_plan.get('derived')
               else 'BATES segments')
        return (f'fuel_grain ({n} separate {tur} of {seg:.2f} mm, '
                + (f"inter-segment gap {grain_plan['gap_mm']:.2f} mm, "
                   if grain_plan['gap_published'] else '')
                + f"stack length {grain_plan['stack_mm']:.2f} mm, "
                f"{2 * n} end faces; source: {grain_plan['source']}; " + dis)
    neden = (grain_plan['source'] if grain_plan is not None else
             'the analysis does not publish grain_design.number_of_segments '
             '/ segment_length_mm, so the number of grain segments is NOT '
             'established and the grain is modelled as a single piece')
    return f'fuel_grain (single piece, 2 end faces; {neden}; ' + dis


def _injector_label(desen, kalinlik, kaynak, yerlesim, plan, cizilen):
    """Plaka künyesi: çizilen her delik halkası ve kaynağı; çizilmeyen
    devreler de adıyla (P9B2-01)."""
    plaka = next(cizilen[i] for i in INJECTOR_PLATE_IDS if i in cizilen)
    notlar = []
    for h in plaka['geometry'].get('holes') or ():
        k = h.get('ring_source') or {}
        halka = f"orifice ring radius {h['ring_r_mm']:.2f} mm"
        if k.get('kind') == 'assumed':
            halka = ('orifice ring radius ASSUMED '
                     f"{k.get('rule_value', 0):g}*R_plate "
                     f"({h['ring_r_mm']:.2f} mm), not from pattern analysis")
        elif k.get('field'):
            halka += f" from {k['field']}"
        notlar.append(
            f"{h['circuit']} circuit: {h['n']} x d{h['d_mm']:.2f} mm "
            f"[{h.get('count_field')}, {h.get('diameter_field')}] - {halka}")
    notlar.extend(desen['missing'])
    notlar.append(f'plate {kalinlik:.2f} mm - {kaynak}')
    notlar.append(yerlesim)
    return 'injector (' + '; '.join(notlar) + ')'


@_with_occ
def _boolean(govde, takimlar, birlesim):
    """OCC birleşimi (ya da farkı), iş parçacığı havuzu kapalı."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.TopTools import TopTools_ListOfShape
    a, b = TopTools_ListOfShape(), TopTools_ListOfShape()
    a.Append(govde.wrapped)
    for t in takimlar:
        b.Append(t.wrapped)
    islem = BRepAlgoAPI_Fuse() if birlesim else BRepAlgoAPI_Cut()
    islem.SetArguments(a)
    islem.SetTools(b)
    islem.SetRunParallel(False)
    islem.Build()
    if not islem.IsDone():
        raise ValueError('the OCC boolean did not finish')
    return Compound(islem.Shape())


#: Birleşim hacmi ile parça hacimlerinin toplamı arasındaki en büyük bağıl
#: fark: temas eden parçalarda ortak hacim sıfırdır (B1 §3.6).
FUSE_VOLUME_REL_TOL = 1e-6


def fuse_plan_parts(bundle, names):
    """Adı verilen parçaların OCC birleşimi; hacmi toplamla denetlenir.

    Kanallı astarı ceketle doğrudan birleştirmek 42-47 kanalda 24-30 s
    sürüyor (ölçüldü). Bunun yerine astarın ZARFI birleştirilir ve her kanal,
    birleşimin içinde kapalı bir boşluk olarak iç kabukla eklenir. Kanal bir
    dış yüze açılıyorsa (uçta kapak yok) boşluk boolean ile kesilir.
    """
    from hrma.export.cad_solids import (
        ADAPTIVE_VOLUME_EPS, _donel_zarf, solid_volume_mm3)
    kayit = {p['name']: p for p in bundle.plan['parts']}
    parcalar, bosluklar, V_bosluk = [], [], 0.0
    for ad in names:
        geo = (kayit.get(ad) or {}).get('geometry') or {}
        if geo.get('kind') == 'channel_array' and len(names) > 1:
            zarf = _donel_zarf(geo, ad)
            parcalar.append(zarf)
            yeni = _channel_voids(geo, zarf, ad)
            V_bosluk += len(yeni) * solid_volume_mm3(yeni[0],
                                                     ADAPTIVE_VOLUME_EPS)
            bosluklar.extend(yeni)
        else:
            parcalar.append(bundle.solids[ad])
    govde = (parcalar[0] if len(parcalar) == 1
             else _boolean(parcalar[0], parcalar[1:], True))
    hacim = sum(solid_volume_mm3(k, ADAPTIVE_VOLUME_EPS)
                for k in govde.solids()) - V_bosluk
    beklenen = sum(bundle.volumes[ad] for ad in names)
    if abs(hacim - beklenen) > FUSE_VOLUME_REL_TOL * beklenen:
        raise ValueError(
            f'the union is {hacim:.4f} mm3 but its parts add up to '
            f'{beklenen:.4f} mm3')
    return _with_cavities(govde, bosluklar) if bosluklar else govde


@_with_occ
def _with_cavities(govde, bosluklar):
    """Birleşik gövdeye desenli kanal boşluklarını açar (hepsi eş).

    İçeride kapalı kalan boşluk iç kabuk olur. Bir ucu gövdenin düz alın
    yüzünde biten boşlukta o alın yüzüne N delik açılır ve yüzler dikilir;
    OCC'nin genel boolean'ı aynı işi 42 kanalda 66 s'de yapıyor (ölçüldü).
    """
    from build123d import Solid
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid,
        BRepBuilderAPI_Sewing)
    from OCP.ShapeFix import ShapeFix_Face
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopoDS import TopoDS
    birlestir = ShapeUpgrade_UnifySameDomain(govde.wrapped, True, True, False)
    birlestir.Build()
    katilar = Compound(birlestir.Shape()).solids()
    if len(katilar) != 1:
        raise ValueError(f'the union has {len(katilar)} bodies; the coolant '
                         'channels cannot be placed in it')
    dis = list(katilar[0].faces())
    alinlar = {}
    for b in bosluklar:
        for y in b.faces():
            i = _touching_end_face(y, dis)
            if i is not None:
                alinlar.setdefault(i, []).append(y)
    if not alinlar:
        kurucu = BRepBuilderAPI_MakeSolid(katilar[0].shells()[0].wrapped)
        for b in bosluklar:
            kurucu.Add(TopoDS.Shell_s(b.shells()[0].wrapped.Reversed()))
        return Compound(children=[Solid(kurucu.Solid())])
    dik = BRepBuilderAPI_Sewing(SEW_TOLERANCE_MM)
    for i, y in enumerate(dis):
        if i not in alinlar:
            dik.Add(y.wrapped)
            continue
        delikli = BRepBuilderAPI_MakeFace(y.wrapped)
        for acik in alinlar[i]:
            delikli.Add(TopoDS.Wire_s(acik.outer_wire().wrapped.Reversed()))
        onar = ShapeFix_Face(delikli.Face())
        onar.FixOrientation()
        dik.Add(onar.Face())
    acik_yuzler = [y for v in alinlar.values() for y in v]
    for b in bosluklar:
        for y in b.faces():
            if not any(y.wrapped.IsSame(q.wrapped) for q in acik_yuzler):
                dik.Add(y.wrapped)
    dik.Perform()
    kabuklar = Compound(dik.SewedShape()).shells()
    if dik.NbFreeEdges() or dik.NbMultipleEdges() or len(kabuklar) != 1:
        raise ValueError('the channel openings could not be closed into one '
                         'shell')
    kati = Solid(BRepBuilderAPI_MakeSolid(kabuklar[0].wrapped).Solid())
    if kati.volume < 0.0:
        kati.wrapped.Reverse()
    return Compound(children=[kati])


#: Yüzlerin dikilme toleransı [mm] (``cad_jacket.SEW_TOLERANCE_MM`` ile aynı
#: büyüklük; ölçüye girmez).
SEW_TOLERANCE_MM = 1e-6


def _touching_end_face(yuz, dis):
    """Boşluğun düz uç yüzü gövdenin hangi alın yüzünde? (sıra ya da None)"""
    k = yuz.bounding_box()
    if k.size.X > SEW_TOLERANCE_MM:
        return None
    r = float(np.hypot(*(yuz.center().Y, yuz.center().Z)))
    for i, d in enumerate(dis):
        q = d.bounding_box()
        if (q.size.X > SEW_TOLERANCE_MM
                or abs(q.min.X - k.min.X) > SEW_TOLERANCE_MM):
            continue
        ic = min((e.radius for w in d.inner_wires() for e in w.edges()),
                 default=0.0)
        if ic < r < q.size.Y / 2.0:
            return i
    return None


@_with_occ
def _channel_voids(geo, zarf, ad):
    """Kanal boşlukları (N katı): düz tabanlı yarık ∩ astar zarfı."""
    from hrma.export.cad_solids import TOOL_OVERSHOOT_MM, _kenar
    from build123d import extrude
    kanal = geo['channels']
    taban = [_kenar(s, ad) for s in kanal['floor_segments']]
    p0 = kanal['floor_segments'][0]['points'][0]
    p1 = kanal['floor_segments'][-1]['points'][-1]
    ust = max(r for _x, r in geo['profile_rz_mm']) + TOOL_OVERSHOOT_MM
    yuz = Face(Wire.combine(taban + [
        Edge.make_line((p1[0], p1[1], 0.0), (p1[0], ust, 0.0)),
        Edge.make_line((p1[0], ust, 0.0), (p0[0], ust, 0.0)),
        Edge.make_line((p0[0], ust, 0.0), (p0[0], p0[1], 0.0))])[0])
    yarik = extrude(yuz, amount=float(kanal['width_mm']) / 2.0, both=True)
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopTools import TopTools_ListOfShape
    a, b = TopTools_ListOfShape(), TopTools_ListOfShape()
    a.Append(yarik.wrapped)
    b.Append(zarf.wrapped)
    ortak = BRepAlgoAPI_Common()
    ortak.SetArguments(a)
    ortak.SetTools(b)
    ortak.SetRunParallel(False)
    ortak.Build()
    bosluk = Compound(ortak.Shape())
    n = int(kanal['count'])
    bosluk = bosluk.solids()[0]
    return [bosluk.rotate(Axis.X, float(kanal['phase_deg']) + 360.0 * i / n)
            for i in range(n)]


#: STL üçgenleme: en büyük kiriş sapması [mm] ve komşu kirişler arası açı
#: [rad]. İç noktalar da aynı açıyla bölünür; OCC'nin varsayılanı iç açıyı
#: iki katına çıkarır ve ince cidarda hacmi %0,7 kaydırıyordu (ölçüldü).
STL_CHORD_TOLERANCE_MM = 0.05
STL_ANGLE_RAD = 0.06
#: Bir yüzün eksen çevresinde tam tur döndüğü, kutusunun iki yanal boyunun
#: eşitliğinden okunur (dilim yüzünde boylar farklıdır).
STL_FULL_TURN_RATIO = 0.99
#: STL hacmi ⟷ katı hacmi bağıl bandı; aşan dosya yazılmaz.
STL_VOLUME_REL_TOL = 1e-3


def shape_mesh(shape):
    """OCC katısının üçgen ağı (mm, +X ekseni) — ``trimesh.Trimesh``.

    Komşu yüzler ortak kenarın aynı noktalarını kullanır; köşeler
    birleştirilince kapalı katı kapalı ağ verir."""
    import trimesh
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.IMeshTools import IMeshTools_Parameters
    from OCP.StlAPI import StlAPI_Writer

    def _ayar(ince):
        a = IMeshTools_Parameters()
        a.Deflection = a.DeflectionInterior = STL_CHORD_TOLERANCE_MM
        a.Angle = STL_ANGLE_RAD
        if ince:
            a.AngleInterior = STL_ANGLE_RAD
        a.InParallel = a.Relative = False
        return a
    BRepTools.Clean_s(shape.wrapped)
    # Önce tam dönel yüzler (hacmi bunlar belirler), sonra kalanı: OCC yeterli
    # bulduğu üçgenlemeyi yeniden kurmaz, ortak kenar noktaları aynı kalır.
    # Dar yüzleri de ince bölmek 42 kanallı astarı 0,2 milyondan 1 milyon
    # üçgene çıkarıyordu, hacme katkısı olmadan (ölçüldü).
    for yuz in shape.faces():
        kutu = yuz.bounding_box()
        if (min(kutu.size.Y, kutu.size.Z) > STL_FULL_TURN_RATIO
                * max(kutu.size.Y, kutu.size.Z)
                and kutu.size.X > STL_CHORD_TOLERANCE_MM):
            BRepMesh_IncrementalMesh(yuz.wrapped, _ayar(True))
    BRepMesh_IncrementalMesh(shape.wrapped, _ayar(False))
    # Üçgenler OCC'nin kendi yazıcısından okunur (yüz yüz Python döngüsü
    # yarım milyon üçgende 10 s sürüyordu).
    with tempfile.TemporaryDirectory(prefix='hrma_stl_') as gecici:
        yol = os.path.join(gecici, 'ham.stl')
        yazici = StlAPI_Writer()
        yazici.ASCIIMode = False
        if not yazici.Write(shape.wrapped, yol):
            raise ValueError('a face of the solid could not be triangulated')
        ham = np.fromfile(yol, dtype=STL_RECORD, offset=84)
    mesh = trimesh.Trimesh(ham['v'].reshape(-1, 3).astype(float),
                           np.arange(3 * len(ham)).reshape(-1, 3),
                           process=False)
    mesh.merge_vertices()
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()
    return mesh


#: İkili STL üçgen kaydı: normal, üç köşe, öznitelik (50 bayt).
STL_RECORD = np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])


def write_stl(mesh, path, header):
    """İkili STL (mm). 80 baytlık başlık plan imzasını taşır; STL biçiminin
    birim alanı yoktur, birim başlık metnindedir."""
    if header.lower().startswith('solid'):
        raise ValueError("a binary STL header must not start with 'solid'")
    kayit = np.zeros(len(mesh.faces), dtype=STL_RECORD)
    kayit['n'] = mesh.face_normals
    kayit['v'] = mesh.triangles
    ham = (header.encode('ascii', 'replace')[:80].ljust(80, b' ')
           + np.uint32(len(kayit)).tobytes() + kayit.tobytes())

    def _yaz(gecici):
        with open(gecici, 'wb') as f:
            f.write(ham)
    return atomic_produce(path, _yaz)


def _outer_bodies(mesh):
    """Ağdaki gövde sayısı; içteki kapalı boşluklar (eksi hacim) sayılmaz."""
    if mesh.body_count == 1:
        return 1
    return sum(1 for c in mesh.split(only_watertight=False) if c.volume > 0.0)


def export_bundle_stl(bundle, out_dir):
    """Bileşen STL'leri + OCC birleşiminden kapalı ``motor_assembly.stl``.

    Döner ``(yollar, rapor)``. ``rapor``: dosya adı -> ``{'watertight',
    'bodies', 'volume_mm3', 'solid_volume_mm3'}``; yazılamayan dosya
    ``{'not_written': neden}``. Kapalı olmayan ya da hacmi katıdan sapan ağ
    YAZILMAZ: birleşik dosya düşerse parça dosyaları kalır.
    """
    hacim = bundle.volumes
    yollar, rapor = [], {}
    isler = [('motor_assembly', None, [ad for v in bundle.components.values()
                                       for ad, _k in v])]
    isler += [(k, k, [ad for ad, _k in v])
              for k, v in bundle.components.items()]
    aglar = {}          # aynı parça kümesi iki kez üçgenlenmez
    for dosya, bilesen, adlar in isler:
        beklenen = sum(hacim[ad] for ad in adlar)
        kume = frozenset(adlar)
        try:
            if kume not in aglar:
                aglar[kume] = shape_mesh(bundle.fused(bilesen))
            mesh = aglar[kume]
            sapma = abs(float(mesh.volume) - beklenen) / beklenen
            if not (mesh.is_watertight and mesh.is_volume):
                raise ValueError('the triangulated union is not a closed '
                                 'surface')
            govde = _outer_bodies(mesh)
            kati_n = len(bundle.fused(bilesen).solids())
            if bilesen is None and govde != kati_n:
                # Birbirine değen parçaların yan yana konmuş ağı "birleşik
                # gövde" değildir. Aralıklı parça (kovana değmeyen yakıt
                # dilimi) OCC birleşiminde de ayrı katıdır ve geçer.
                raise ValueError(f'the mesh has {govde} bodies, the united '
                                 f'solid has {kati_n}')
            if sapma > STL_VOLUME_REL_TOL:
                raise ValueError(
                    f'the mesh volume differs from the solid by {sapma:.2e}')
        except Exception as hata:  # noqa: BLE001 — neden README'ye gider
            rapor[dosya] = {'not_written': str(hata)
                            or type(hata).__name__}
            continue
        yol = os.path.join(out_dir, f'{dosya}.stl')
        write_stl(mesh, yol, f'HRMA {dosya} [plan {bundle.signature}] unit mm '
                             'axis +X')
        yollar.append(yol)
        rapor[dosya] = {'watertight': True, 'bodies': govde,
                        'faces': int(len(mesh.faces)),
                        'volume_mm3': float(mesh.volume),
                        'solid_volume_mm3': beklenen}
    if not any('watertight' in r for r in rapor.values()):
        raise RuntimeError('no STL file could be written: ' + '; '.join(
            f"{k}: {r['not_written']}" for k, r in rapor.items()))
    return yollar, rapor


@_with_occ
def _pintle_injector_solids(geo):
    """V301 bilinen C2 — pintle enjektörün katıları ``(plaka|None, direk)``.

    Geometri ``cad_visualization.pintle_cad_geometry``den (STL ile TEK
    kaynak; aynı sayılar, aynı yerleşim). Plaka: kapak iç yüzüne oturan
    disk, ortasında anülüs deliği (Ø D_p + 2t, gerçek boolean). Direk:
    Ø D_p silindir, kökü kapak iç yüzünde, ucu ``x_tip``te; uç delikleri
    yüzeyden ``hole_depth`` derinliğe RADYAL gerçek deliklerdir ve TEK
    boolean'la açılır (kesiciler direk yüzeyini bir delik çapı aşar: yalnız
    kesme payı, çizilen geometriye girmez).
    """
    x0, x1 = geo['x0'], geo['x_face']
    plaka = None
    if geo['plate_t'] is not None:
        t = x1 - x0
        with BuildPart() as plaka_bp:
            with Locations((x0 + t / 2, 0, 0)):
                Cylinder(radius=geo['plate_r'], height=t,
                         rotation=(0, 90, 0))
                Cylinder(radius=geo['bore'] / 2, height=t + 2,
                         rotation=(0, 90, 0), mode=Mode.SUBTRACT)
        plaka = plaka_bp.part
    boy = geo['x_tip'] - x0
    with BuildPart() as direk_bp:
        with Locations((x0 + boy / 2, 0, 0)):
            Cylinder(radius=geo['d_post'] / 2, height=boy,
                     rotation=(0, 90, 0))
    direk = direk_bp.part
    if geo['n_holes']:
        r_dip = geo['d_post'] / 2 - geo['hole_depth']
        h = geo['hole_depth'] + geo['d_hole']
        kesiciler = []
        for i in range(geo['n_holes']):
            a = 2 * np.pi * i / geo['n_holes']
            yon = (0.0, float(np.cos(a)), float(np.sin(a)))
            duzlem = Plane(origin=(geo['x_holes'], r_dip * yon[1],
                                   r_dip * yon[2]), z_dir=yon)
            kesiciler.append(duzlem * Cylinder(
                radius=geo['d_hole'] / 2, height=h,
                align=(Align.CENTER, Align.CENTER, Align.MIN)))
        direk = direk.cut(*kesiciler)
    return plaka, direk


def _cooling_channel_note(md):
    """Kanal beyanı: ``cooling_channels: NOT_MODELLED (n=N, w=…, h=…)``.

    ÖH A2 sivi-sogutma · F-18a. Okunan alanlar çözücünün soğutma bloğudur
    (``cooling_system.cooling_channels / channel_width_mm /
    channel_height_mm``); kanal sayısı yayımlanmamışsa (ya da 0 ise: ceket
    yok) beyan ÜRETİLMEZ — olmayan kanal için beyan da uydurma olurdu.
    Genişlik/derinlik yayımlanmamışsa o parça ``?`` değil ADIYLA
    'not published' yazılır.
    """
    cs = md.get('cooling_system') if isinstance(md, dict) else None
    if not isinstance(cs, dict):
        return None
    n = _first_positive_local(cs.get('cooling_channels'))
    if n is None:
        return None

    def _mm(alan):
        v = _first_positive_local(cs.get(alan))
        return (f'{v:.2f} mm' if v is not None
                else f'not published ({alan})')

    return (f'cooling_channels: NOT_MODELLED (n={int(round(n))}, '
            f'w={_mm("channel_width_mm")}, h={_mm("channel_height_mm")}) - '
            'the regenerative channels are analysis only; the chamber solid '
            'in this STEP is a plain wall without slots')


#: ÖH V3 CAD A2 · U4 — montaj boyu uzlaştırmasının okuduğu YAYIMLANMIŞ boy
#: alanları (``design_summary.key_dimensions``), öncelik sırasıyla. ÖLÇÜLDÜ
#: (7 Eki CAD kontrolü U4): eski kontrol yalnız ``overall_length_mm`` /
#: ``total_length_mm`` arıyordu; hibrit çözücü ``total_motor_length_*``
#: yayımladığı için kontrol hibritte HİÇ koşmuyordu ve künye "this run
#: publishes no ... overall_length_mm to reconcile it against" diyordu —
#: yayımlanan bir alan için yanlış cümle. Alanların hepsi çözücülerin kendi
#: beyanına göre ÖN KAPAĞI SAYMAZ (sıvı ``overall_length_basis``, hibrit
#: ``total_motor_length_basis``, katı ``total_length_mm`` = kasa boyu + lüle);
#: imalat STEP'i kapağı x < 0'da çizer.
ASSEMBLY_LENGTH_FIELDS = (
    'overall_length_mm',                       # sıvı
    'total_motor_length_chamber_nozzle_mm',    # hibrit (açık ad)
    'total_motor_length_mm',                   # hibrit (eski ad, aynı sayı)
    'total_length_mm',                         # katı
)
#: Analizin KENDİ kapağıyla yayımladığı boy alanları (yalnız bilgi satırı).
ASSEMBLY_LENGTH_WITH_CLOSURE_FIELDS = (
    'overall_length_with_closure_mm',          # sıvı
    'total_motor_length_with_caps_mm',         # hibrit
)
#: Uzlaştırma toleransı: |açıklanamayan fark| ≤ max(mutlak, bağıl x boy).
#: 7 Eki CAD kontrolünün ÖNCEDEN yazılmış uzunluk toleransıyla AYNI
#: (``06_iddia_karsilastir.py``: max(0,5 mm; %0,5)); aşılırsa künye
#: "LENGTH MISMATCH" uyarısını basar.
ASSEMBLY_LENGTH_TOLERANCE_ABS_MM = 0.5
ASSEMBLY_LENGTH_TOLERANCE_REL = 0.005


def _drawn_closure_length_mm(record, flat_mm):
    """Çizilen ön kapağın motora kattığı boy [mm] (x < 0).

    Düz kapakta eti kadardır; bombeli kapakta (karar K5) kubbenin derinliği
    ile etin toplamıdır (plan kaydının ölçüleri). Yalnız et sayılınca katı
    paketi "iki farklı motor" diye yanlış uyarı basıyordu.
    """
    from hrma.export.solid_closure import is_dished
    if not is_dished(record):
        return flat_mm
    d = record['dims']
    return float(d['head_depth_mm']['value']) + float(
        d['thickness_mm']['value'])


@_with_occ
def _assembly_length_note(md, assembly_solids, cap, convergent_mm=None):
    """Montajın ÖLÇÜLEN boyu ile yayımlanan boyu uzlaştıran künye.

    ÖH D15 (defter P9B2-24 / -04). Ölçüldü (31 Ağustos 2026, P09 fikstürleri):

    ========  =======================  ====================  ========
    motor     yayımlanan (arayüz)      indirilen STEP montaj  fark
    ========  =======================  ====================  ========
    sıvı      578,846 mm               **613,492 mm**        +34,646
    katı      552,935 mm               **561,855 mm**         +8,920
    ========  =======================  ====================  ========

    Kullanıcı roket gövdesini yayımlanan boya göre boyutlandırıp daha uzun bir
    katı indiriyordu ve iki sayı hiçbir yerde uzlaştırılmıyordu. Uzlaştırma
    montaj parçasının ADINDA (CAD ağacında görünür) taşınır.

    ÖH V3 CAD A2 · U4 — kontrol artık DOĞRU alanları okur
    (``ASSEMBLY_LENGTH_FIELDS``) ve farkı ÖLÇÜLEN parçalarla AÇIKLAR: önce
    çizilen kapak (yayımlanan boyların hiçbiri onu saymaz); kalan fark
    çizilen yakınsak koniye eşitse (eski P09 sözleşmesi) o da adlandırılır.
    Açıklanamayan fark toleransı aşarsa künye ``LENGTH MISMATCH`` uyarısını
    basar (fail-closed: uzlaşmamış iki sayı uzlaşmış gibi sunulmaz). Hiçbir
    alan yayımlanmamışsa uzlaştırma YAPILMADIĞI söylenir.
    """
    try:
        bb = Compound(children=list(assembly_solids)).bounding_box()
        measured = float(bb.max.X - bb.min.X)
    except Exception:
        return ('overall length of this assembly could not be measured from '
                'the solids')
    note = f'as-built overall length {measured:.2f} mm (measured on the solids'
    if cap is not None:
        note += f', includes the {cap:.2f} mm closure head at x < 0'
    note += ')'
    kd = ((md.get('design_summary') or {}).get('key_dimensions') or {})
    published = None
    for key in ASSEMBLY_LENGTH_FIELDS:
        value = _first_positive_local(kd.get(key))
        if value is not None:
            published, published_key = value, key
            break
    if published is None:
        return note + ('; LENGTH NOT RECONCILED: this export body carries no '
                       'published overall length (design_summary.'
                       'key_dimensions.' + ' / '.join(ASSEMBLY_LENGTH_FIELDS)
                       + '), so the as-built length is not checked against '
                       'the analysis')
    delta = measured - published
    note += (f'; the analysis publishes {published_key} = {published:.2f} mm, '
             f'a difference of {delta:+.2f} mm ({delta / published * 100:+.2f}'
             ' %)')
    tol = max(ASSEMBLY_LENGTH_TOLERANCE_ABS_MM,
              ASSEMBLY_LENGTH_TOLERANCE_REL * published)
    cap_mm = float(cap) if cap else 0.0
    conv = (float(convergent_mm) if convergent_mm is not None
            and _first_positive_local(convergent_mm) is not None else None)
    parts = []
    if cap_mm:
        parts.append(f'closure head {cap_mm:.2f} mm')
    residual = delta - cap_mm
    if abs(residual) > tol and conv is not None and abs(residual - conv) <= tol:
        parts.append(f'convergent cone {conv:.2f} mm')
        residual -= conv
    if parts:
        note += ('. The published length does not include: '
                 + ', '.join(parts))
    if abs(residual) <= tol:
        note += (f'; reconciled, unexplained remainder {residual:+.2f} mm '
                 f'(tolerance {tol:.2f} mm = max('
                 f'{ASSEMBLY_LENGTH_TOLERANCE_ABS_MM:g} mm, '
                 f'{ASSEMBLY_LENGTH_TOLERANCE_REL * 100:g} %))')
    else:
        note += (f'; ** LENGTH MISMATCH: {residual:+.2f} mm of the difference '
                 'is NOT explained by the drawn closure head or convergent '
                 f'cone (tolerance {tol:.2f} mm); the exported assembly and '
                 'the published length describe different motors - check '
                 'before sizing the airframe **')
    for key in ASSEMBLY_LENGTH_WITH_CLOSURE_FIELDS:
        value = _first_positive_local(kd.get(key))
        if value is None:
            continue
        own = _first_positive_local(kd.get('forward_closure_length_mm'))
        note += (f'. The analysis also publishes {key} = {value:.2f} mm'
                 + (f' with its own forward closure of {own:.2f} mm '
                    '(forward_closure_length_mm)' if own is not None else '')
                 + f'; the as-built assembly differs from it by '
                 f'{measured - value:+.2f} mm')
        if own is not None and cap_mm and abs(own - cap_mm) > tol:
            note += (f' because the drawn flat closure head is {cap_mm:.2f} mm '
                     f'and the analysis closure is {own:.2f} mm (see the '
                     'chamber part name)')
        break
    return note


def _first_positive_local(value):
    """Tek değerli sonlu-pozitif kapısı.

    ``motor_geometry._first_positive`` ile AYNI kararı verir, çünkü ikisi de
    aynı merkezî kapıyı çağırır (``input_guard.first_finite_positive``,
    ÖH D28 / OH-D27-11); eskiden bağ komşu modüle zincirlenerek kuruluyordu.
    """
    return first_finite_positive(value)


# Tank STEP zarfı: bu sınırların dışındaki ölçü bir birim hatasının işaretidir,
# geçerli bir tasarım değil. Sessizce devam etmek yerine hata verilir.
_TANK_MIN_MM, _TANK_MAX_MM = 10.0, 10_000.0
#: 2:1 elipsoidal başlığın dış yüzü (iç elipsin paralel eğrisi) kapalı
#: biçimli bir konik değildir: bu kadar parçada eğri üstündeki noktalardan
#: B-spline geçirilir. ÖLÇÜLDÜ: kabuk hacmi Steiner kapalı biçimiyle ≤ 1e-6.
TANK_HEAD_SPLINE_SAMPLES = 48


def generate_tank_step(tank_data, out_dir=None):
    """Sıvı motor tankları için gerçek STEP (kabuk + başlık + eksen ağızları).

    3.1.0 A1 (CV-9): tank kartı başlık tipini yazıyorsa (``head_type``,
    ``head_thickness_mm``) çizilen başlık boyutlandırmanın başlığıdır: iç
    yüz tam elips yayı (ya da daire), dış yüz onun paralel eğrisi. ``ports``
    verilirse eksendeki ağızlar delinir ve boruları ayrı katı olarak yazılır.
    Başlık tipi yoksa kart 3.0.7 kartıdır (düz uçlu silindir, aşağıdaki not).

    ÖH V3 CAD A2 · H4: başlıklar eskiden yarıküreydi; artık boyutlandırma
    modelinin düz uçlu silindiri çizilir (bkz. gövdedeki not).

    BİRİM SÖZLEŞMESİ: ``diameter`` ve ``length`` **milimetre** cinsindendir —
    modülün geri kalanı ve üretilen AP214 dosyası da mm kullanır.

    v2.6.2 düzeltmesi (1000× birim hatası):
    Bu fonksiyon girdiyi METRE varsayıp 1000 ile çarpıyordu. Fakat çağıran
    adaptör (``cad_export.generate_tank_cad``) sıvı motorun ürettiği
    ``dimensions.diameter`` değerini geçiriyor ve o değer ZATEN mm.
    Sonuç: 300 mm'lik bir tank 300.000 mm = **300 metre** olarak kuruluyordu.
    Hata yalnız varsayılan yolda görünmüyordu, çünkü varsayılan 0.3 metre
    cinsindendi ve ×1000 ile doğru 300 mm'yi veriyordu — yani veri geldiğinde
    bozuluyor, gelmediğinde doğru çalışıyordu.

    Daha kötüsü: OpenCascade 300 metrelik silindir + küre birleşimini kuramayıp
    SESSİZCE boş bir katı döndürüyordu. İstisna fırlamadığı için
    ``cad_export`` içindeki "STEP_NOT_AVAILABLE" emniyet yolu hiç tetiklenmiyor,
    kullanıcı geçerli görünen ama içi tamamen boş bir STEP dosyası indiriyordu.
    Bu yüzden aşağıda hem zarf denetimi hem de üretilen katının boş olmadığı
    kontrolü var.
    """
    _require()

    # D1: saniye çözünürlüklü zaman damgası yerine istek başına benzersiz dizin.
    if out_dir is None:
        purge_stale_workspaces()
        out_dir = new_workspace('hrma_tank_step_')
    else:
        os.makedirs(out_dir, exist_ok=True)
    out_dir = os.path.abspath(out_dir)

    files = {}
    for key in ('fuel_tank', 'oxidizer_tank'):
        td = (tank_data or {}).get(key) or {}
        # Girdi ZATEN mm — burada ölçek dönüşümü YOK (bkz. docstring).
        # v2.6.27 dürüstlük kapısı: 300 / 800 mm uydurma varsayılanları
        # KALDIRILDI. Ölçüldü (denetçi, 2026-08-04): ``generate_tank_step({})``
        # hiç veri olmadan iki eksiksiz "imalat" tankı üretiyordu — Ø300 mm,
        # 800 mm gövde, tamamı üreteç varsayımı. Kamara kolundaki ilke burada
        # da geçerlidir: ölçü çözülemiyorsa STEP ÜRETİLMEZ.
        D = _num(td.get('diameter'), None)
        Lc = _num(td.get('length'), None)
        if D is None or Lc is None or D <= 0.0 or Lc <= 0.0:
            raise StepExportDataError(
                f'{key}.diameter / {key}.length could not be resolved from '
                'the tank analysis result; refusing to emit a manufacturing '
                'STEP built from generator defaults. Run the tank sizing '
                'analysis first.',
                invalid_fields=[{'field': f'{key}.{alan}',
                                 'reason': 'unresolved'}
                                for alan in ('diameter', 'length')])
        for label, val in (('diameter', D), ('length', Lc)):
            if not (_TANK_MIN_MM <= val <= _TANK_MAX_MM):
                raise StepExportDataError(
                    f'{key}.{label} = {val:g} mm is outside the physical '
                    f'envelope [{_TANK_MIN_MM:g}, {_TANK_MAX_MM:g}] mm. '
                    'This usually means the value was supplied in metres '
                    'instead of millimetres.',
                    invalid_fields=[{
                        'field': f'{key}.{label}', 'reason': 'out_of_range',
                        'submitted_mm': val,
                        'accepted_range_mm': [_TANK_MIN_MM, _TANK_MAX_MM]}])
        # ---- Cidar: OYULUR, çünkü tank bir KABUKTUR ----
        # ÖH D15 / defter P9B2-15. Kusur: ``wall_thickness`` geometriye HİÇ
        # girmiyordu; üretilen katı içi DOLU bir alüminyum kütüktü. Ölçüldü
        # (31 Ağustos 2026, 10 kN RP1/LOX oksitleyici tankı, Ø743,7556 mm,
        # gövde 1859,3891 mm, Al 2024-T3 @ 2780 kg/m3):
        #   çizilen katı hacmi 1 023 252 929 mm3 -> **2844,64 kg**
        #   aynı pakette yayımlanan tank kütlesi   ->   **47,62 kg**  (59,7x)
        # Üstelik paketin kendi ``*_geometry.json``ı oymayı AÇIKÇA tarif
        # ediyordu (``step3_boolean_cut: "Hollow tank shell"``): paket, kendi
        # STEP'inin yapmadığı işi talimat olarak veriyordu.
        t = _num(td.get('wall_thickness'), None)
        if t is None or t <= 0.0:
            raise StepExportDataError(
                f'{key}.wall_thickness could not be resolved from the tank '
                'analysis result; refusing to emit a manufacturing STEP as a '
                'SOLID BILLET. A tank is a shell: without a wall thickness '
                'the exported solid would weigh about 60x the published tank '
                'mass. Run the tank sizing analysis first.',
                invalid_fields=[{'field': f'{key}.wall_thickness',
                                 'reason': 'unresolved'}])
        r = D / 2
        if t >= r:
            raise StepExportDataError(
                f'{key}.wall_thickness = {t:g} mm is not smaller than the '
                f'tank radius {r:g} mm, so the shell has no bore; refusing '
                'to emit a manufacturing STEP for a tank that cannot hold '
                'propellant.',
                invalid_fields=[{
                    'field': f'{key}.wall_thickness',
                    'reason': 'not_smaller_than_tank_radius',
                    'submitted_mm': t, 'tank_radius_mm': r}])
        # ÖH V3 CAD A2 · H4 (karar §28-21 (b)) — BOYUTLANDIRMANIN MODELİ.
        # ÖLÇÜLDÜ (7 Eki CAD kontrolü): bu katı silindire iki TAM küre
        # ekliyordu (yarıküre başlık) ve iç hacmi iddianın 1,225x / 1,231x'i
        # idi; boyutlandırma ise tankı DÜZ UÇLU silindir sayar
        # (``dimensions.volume = π·D²·L/4``, basınçlı kap analizi
        # ``inner_diameter_mm = D``). Geometri artık tek kaynaktan
        # (``cad_visualization.tank_shell_geometry_mm``; STL aynı profili
        # döndürür): boşluk Ø D x L, cidar t DIŞARI eklenir (gövde + iki düz
        # kapak). Yayımlanan hacim verilmişse boşluk onunla sınanır
        # (fail-closed). Yarıküre başlık bu kulvarın işi DEĞİLDİR.
        from hrma.export.cad_visualization import tank_shell_geometry_mm
        try:
            geo = tank_shell_geometry_mm(
                key, D, Lc, t, volume_l=td.get('volume'),
                analysed_head_type=td.get('analysed_head_type'),
                head_type=td.get('head_type'),
                head_thickness_mm=td.get('head_thickness_mm'),
                profile_rz_mm=td.get('profile_rz_mm'),
                overall_length_mm=td.get('overall_length_mm'))
        except ValueError as hata:
            alan = ('head_thickness_mm' if 'head_thickness_mm' in str(hata)
                    else 'overall_length_mm' if 'overall_length_mm'
                    in str(hata) else 'volume')
            raise StepExportDataError(
                str(hata), invalid_fields=[{
                    'field': f'{key}.{alan}',
                    'reason': ('cavity_does_not_match_published_volume'
                               if alan == 'volume'
                               else 'does_not_match_drawn_tank'),
                    'submitted': td.get(alan)}]) from hata

        def _donel(kenarlar):
            return revolve(Face(Wire(kenarlar)), axis=Axis.X)

        def _bas_yayi(m, t_dis, x_teget, yon):
            """Teğet çizgisinden kutba başlık kenarı. ``t_dis`` = 0: tam
            elips/daire yayı; > 0: onun paralel eğrisi (daire ya da eğri
            üstündeki noktalardan, uç teğetleri tam B-spline)."""
            R, h = m.radius_m, m.head_depth_m
            if t_dis == 0.0 or h == R:
                a, b = h + t_dis, R + t_dis
                if a == b:
                    return Edge.make_circle(
                        b, plane=Plane((x_teget, 0, 0), x_dir=(0, 1, 0),
                                       z_dir=(0, 0, -yon)),
                        start_angle=0.0, end_angle=90.0)
                # Çeyrek elips = ikinci derece RASYONEL Bezier (tam; ağırlık
                # cos 45°). ÖLÇÜLDÜ (23 Ara): ELLIPSE eğrisinden döndürülen
                # yüzey STEP'ten geri okununca alanı 0 oluyor ve katının
                # hacmi 14,5 katına çıkıyordu; aynı eğri Bezier yazılınca
                # geri okunan hacim kapalı biçimle aynı.
                return Edge.make_bezier(
                    (x_teget, b), (x_teget + yon * a, b),
                    (x_teget + yon * a, 0.0),
                    weights=[1.0, 2.0 ** -0.5, 1.0])
            n = TANK_HEAD_SPLINE_SAMPLES
            p = m._bas(n, t_dis)
            # Parametre f (0…π/2) ve uç türevleri tam: d/df[P(f)] f = 0'da
            # (h + t·R/h, 0), f = π/2'de (0, −(R + t·h/R)).
            return Edge.make_spline(
                [(x_teget + yon * d_, r_) for r_, d_ in p],
                tangents=[(yon * (h + t_dis * R / h), 0),
                          (0, -(R + t_dis * h / R))],
                parameters=[0.5 * np.pi * i / n for i in range(n + 1)],
                scale=False)

        def _dis_kenarlar(m, L_ic):
            """Dış zarfın üst kutuptan alt kutba kenarları (x = 0 üst iç
            kutup); gövde ve başlık eti farklıysa teğet çizgisinde basamak."""
            h, R = m.head_depth_m, m.radius_m
            on, arka = h, L_ic - h
            rb, rg = R + m.head_m, R + m.wall_m
            ks = [_bas_yayi(m, m.head_m, on, -1.0)]
            if rb != rg:
                ks.append(Edge.make_line((on, rb), (on, rg)))
            ks.append(Edge.make_line((on, rg), (arka, rg)))
            if rb != rg:
                ks.append(Edge.make_line((arka, rg), (arka, rb)))
            return ks + [_bas_yayi(m, m.head_m, arka, 1.0)]

        m = geo.get('meridian')
        dolu = None
        if m is not None and m.head_type in ('ellipsoidal_2_1',
                                             'hemispherical'):
            L_ic, h, tb = geo['inner_length_mm'], m.head_depth_m, m.head_m
            # Tek kapalı yarı kesit: boole işlemi yok (teğet yüzeylerde
            # kırılgan), kabuk doğrudan döndürülür.
            part = _donel(
                _dis_kenarlar(m, L_ic)
                + [Edge.make_line((L_ic + tb, 0.0), (L_ic, 0.0)),
                   _bas_yayi(m, 0.0, L_ic - h, 1.0),
                   Edge.make_line((L_ic - h, m.radius_m), (h, m.radius_m)),
                   _bas_yayi(m, 0.0, h, -1.0),
                   Edge.make_line((0.0, 0.0), (-tb, 0.0))])
            if any(isinstance(p, dict) and p.get('drawn') is True
                   for p in (td.get('ports') or [])):
                dolu = _donel(_dis_kenarlar(m, L_ic)
                              + [Edge.make_line((L_ic + tb, 0.0),
                                                (-tb, 0.0))])
        else:
            part = _revolve_profile(geo['profile_xr'])
        # Çizilen katı ⟷ kütle kartının kapalı biçim hacmi (kart CV-9 kalem
        # 3: ≤ %0,1). Tutmuyorsa dosya yazılmaz.
        beklenen = geo.get('shell_volume_mm3')
        if beklenen and not abs(part.volume - beklenen) <= 1e-3 * beklenen:
            raise StepExportDataError(
                f'{key}: the drawn shell holds {part.volume:.1f} mm3 of metal '
                f'but the tank mass model expects {beklenen:.1f} mm3; no '
                'manufacturing file is written',
                invalid_fields=[{'field': f'{key}.wall_thickness',
                                 'reason': 'solid_does_not_match_mass_model'}])
        # Cidarın ve başlık beyanının nereden geldiği CAD ağacında görünür
        # (kamara kolundaki ``chamber (wall ... - ...)`` deseninin eşleniği).
        # ÖH V31 CV-0: çizilen düz kapağın imalat kapısındaki SF'si ve
        # hükmü etikete eklenir (``cad_visualization.tank_head_declaration``;
        # cümle yalnız sayılardan ve sabit kodlardan kurulur).
        from hrma.export.cad_visualization import tank_head_declaration
        etiket = (f"{geo['label']} "
                  f"[{tank_head_declaration(td.get('head_assessment'))}]")
        # Eksendeki ağızlar: çap ve boy motorun borulama modelinden
        # (``tank_mass_properties.tank_ports``); kütleleri orada sayılıdır.
        borular = []
        for p in (td.get('ports') or []):
            if not (isinstance(p, dict) and p.get('drawn') is True
                    and dolu is not None):
                continue
            di, w, boy = (_num(p.get(a), None) for a in (
                'inner_diameter_mm', 'wall_mm', 'length_mm'))
            if None in (di, w, boy) or min(di, w, boy) <= 0.0 or (
                    di / 2 + w >= m.radius_m / 2):
                raise StepExportDataError(
                    f'{key}.ports: a drawn port needs finite positive '
                    'diameter, wall and length, and an outer diameter below '
                    'half the tank diameter',
                    invalid_fields=[{'field': f'{key}.ports',
                                     'reason': 'invalid_port'}])
            ust = p.get('end') == 'top'
            kutup = -m.head_m if ust else geo['inner_length_mm'] + m.head_m
            ic_uc = kutup + (1.0 if ust else -1.0) * (m.head_m
                                                      + m.head_depth_m / 2)
            dis_uc = kutup - (1.0 if ust else -1.0) * boy
            x_a, x_b = sorted((ic_uc, dis_uc))

            def _silindir(r_):
                return _revolve_profile([(x_a, 0.0), (x_a, r_), (x_b, r_),
                                         (x_b, 0.0)])
            delik = _silindir(di / 2)
            boru = _silindir(di / 2 + w) - delik - dolu
            part = part - delik
            boru.label = (f"{'inlet' if p.get('name') == 'inlet' else 'outlet'}"
                          f' port stub, bore {di:.2f} mm, wall {w:.2f} mm, '
                          f'length {boy:.2f} mm from the head pole (engine '
                          'feed-line sizing; stub mass is part of the tank '
                          'internals)')
            borular.append(boru)
        part.label = etiket
        if borular:
            part = Compound(label=key, children=[part] + borular)
        files[key] = os.path.join(out_dir, f'{key}.step')
        _export_step_atomic(part, files[key])
    return files

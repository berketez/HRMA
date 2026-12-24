"""Rejeneratif soğutmalı sıvı motorun astar + kanal + ceket geometrisi (CV-5).

CAD dalga 2 (22 Ara 2026). Tasarım: ``docs/tasarim/cad-v2/B1_tasarim.md``
§3.4; kart B3 CV-5. Kanıt: ``docs/scofield/raw/OH/V308/cad-dalga2/``.

NE YAPAR
--------
Plan tarafı (OCC'siz saf veri): çözücünün yayımladığı iki katmanlı cidardan
``L05`` kanallı astarın, ``L07`` ceketin ve ``L06`` kanal bölgesinin
profillerini kurar. Katı tarafı (``build_channel_array``): kaburga diliminde
TEK boolean, sonra N katlı dikiş.

KURALLAR (değişmez)
-------------------
* Sayı uydurulmaz. Astar, kanal ve dış kabuk eti
  ``cad_visualization.two_layer_wall_cad_geometry``den (STEP / STL / kütle
  dökümüyle TEK okuma yolu), kanal sayısı / genişliği / kaburgası çözücünün
  ``cooling_system.channel_count_fit`` bloğundan okunur; sığma yeniden
  hesaplanmaz. Ölçülerin kaynağı: NASA SP-8087 (1972) s. 26 ve s. 58 (kanallı
  astar + dıştan kapatma; çözücünün künyesi, burada yeniden doğrulanmadı).
* Kalınlıklar gaz konturuna NORMAL yönde ölçülür. Radyal ofset 42°'lik
  yakınsakta normal kalınlığı cos 42° = 0,74 katına düşürürdü.
* Kanal sabit genişlikli frezeli oluktur: yan duvarlar meridyen düzlemine
  paralel iki düzlem, taban kanal orta düzleminde gaz yüzünden tam sıcak
  cidar kadar uzaktadır (B1 §3.4).
* Ceket eti yayımlanmadıysa ceket ÇİZİLMEZ; plan nedenini alan adıyla yazar.
* Kanalın eksenel başlangıç/bitiş konumu yayımlanmıyor; yalnız toplam boy
  (``cooled_channel_length``) var. Boy kamara + lüle eksenel boyuna eşitse
  tek yerleşim mümkündür (enjektör yüzünden lüle çıkışına); eşit değilse
  konum tahmin edilmez, kanal çizilmez.

OCC / build123d ve scipy modül düzeyinde İTHAL EDİLMEZ.
"""

import math

#: Gaz konturuna göre istasyonlardaki ofset denetiminde kabul edilen en küçük
#: ``1 - d/R`` (d: ofset, R: yerel eğrilik yarıçapı, ofset tarafında). Sıfır
#: ya da negatif değer ofset eğrisinin kendini kestiği anlamına gelir; eşik
#: bir ölçü değil, geometrik geçerlilik koşuludur.
OFFSET_REGULARITY_MIN = 0.0
#: Ofset eğrisinin istasyon sıklığı: gaz konturunun ardışık iki istasyonu
#: arasına yazılan ofset noktası sayısı + 1. Kübik interpolasyonun hatası
#: h⁴ ile iner; 1'de katman kalınlıkları 3 µm'ye kadar saptı (ölçüldü,
#: ``cad-dalga2/olcum_kanal.json`` ilk koşu), 2'de kabul bandı ± 1 µm tutar.
OFFSET_REFINEMENT = 2
#: Yayımlanan soğutulan boy ile kamara + lüle eksenel boyu arasındaki en
#: büyük bağıl fark: aynı iki sayının kayan nokta toplamı (tolerans, ölçü
#: değil).
COOLED_LENGTH_MATCH_REL_TOL = 1e-9
#: Kesici takımın serbest uçlardan taşma payı [mm]: boolean'ın çakışık
#: yüzle çalışmaması için. Parçanın hiçbir ölçüsüne girmez.
CUTTER_OVERSHOOT_MM = 1.0
#: Kanal hacim integralinin çokgen aralığı başına Gauss–Legendre nokta sayısı.
CHANNEL_VOLUME_GAUSS_POINTS = 6

#: Kanalların açısal yerleşimi: ilk kanalın orta düzlemi +Y'dedir. Çözücü
#: açı yayımlamaz; ölçü değil, yön sözleşmesi (``cad_solids
#: .HOLE_ANGLE_RULE`` ile aynı).
CHANNEL_PHASE_DEG = 0.0

CHANNEL_FIT_FIELD = 'cooling_system.channel_count_fit'
COOLED_LENGTH_FIELD = 'cooling_system.cooled_channel_length'
CHANNEL_HEIGHT_FIELD = 'cooling_system.channel_height_mm'
CHAMBER_STRUCTURE = 'structural_analysis.chamber_structure'


class RegenGeometryError(ValueError):
    """Kanallı astar kurulamıyor — adlı neden.

    ``reason_code`` plan sözlüğündendir (``motor_assembly.REASON_CODES``),
    ``fields`` yanıtta aranan alanlardır.
    """

    def __init__(self, reason_code, message, fields=()):
        super().__init__(message)
        self.reason_code = reason_code
        self.fields = tuple(fields)


# ---------------------------------------------------------------------------
# Okuma
# ---------------------------------------------------------------------------
def _yol(d, yol):
    for parca in yol.split('.'):
        if not isinstance(d, dict) or parca not in d:
            return None
        d = d[parca]
    return d


def _alan(md, yol):
    """``(tam_yol, değer)``: kök, sonra ``motor_geometry``."""
    for kok in ('', 'motor_geometry'):
        dugum = md if not kok else md.get(kok)
        if isinstance(dugum, dict):
            v = _yol(dugum, yol)
            if v is not None:
                return (f'{kok}.{yol}' if kok else yol), v
    return None, None


def _pozitif(v):
    from hrma.utils.input_guard import finite_positive
    return finite_positive(v)


def read_regen_wall(md):
    """Yayımlanan rejeneratif cidar ve kanal ölçüleri [mm].

    Döner sözlük: ``hot_wall``, ``channel_depth``, ``channel_width``,
    ``land``, ``count``, ``closeout`` (yayımlanmadıysa ``None``) — her biri
    ``(değer, alan)`` — ve ``closeout_missing`` (aranan alanlar),
    ``liner_material`` / ``closeout_material``. Kanal için gereken bir alan
    eksikse ya da çözücü sığmıyor diyorsa ``RegenGeometryError``.
    """
    from hrma.export.cad_visualization import two_layer_wall_cad_geometry
    fit_yol, fit = _alan(md, CHANNEL_FIT_FIELD)
    if not isinstance(fit, dict):
        raise RegenGeometryError(
            'field_missing', 'the solver channel fit is not in this body',
            [CHANNEL_FIT_FIELD])
    if fit.get('status') != 'fits':
        raise RegenGeometryError(
            'fit_failed' if fit.get('status') == 'does_not_fit'
            else 'calc_status_not_sized',
            f'the solver channel fit status is {fit.get("status")!r}; '
            'channels are drawn only when the solver says they fit',
            [f'{CHANNEL_FIT_FIELD}.status'])
    okunan = {}
    eksik = []
    for ad, alan in (('count', 'n_used'), ('channel_width',
                                           'channel_width_mm'),
                     ('land', 'land_width_mm'),
                     ('hot_wall', 'hot_wall_thickness_mm')):
        v = _pozitif(fit.get(alan))
        if v is None:
            eksik.append(f'{CHANNEL_FIT_FIELD}.{alan}')
        okunan[ad] = (v, f'{fit_yol}.{alan}')
    h_yol, h_ham = _alan(md, CHANNEL_HEIGHT_FIELD)
    h = _pozitif(h_ham)
    if h is None:
        eksik.append(CHANNEL_HEIGHT_FIELD)
    okunan['channel_depth'] = (h, h_yol)
    if eksik:
        raise RegenGeometryError(
            'field_missing' if all(_alan(md, a)[1] is None for a in eksik)
            else 'field_not_positive',
            'the channel geometry is not fully published: '
            + ', '.join(eksik), eksik)
    n = okunan['count'][0]
    if n != int(n):
        raise RegenGeometryError('field_not_positive',
                                 'the channel count is not a whole number',
                                 [f'{CHANNEL_FIT_FIELD}.n_used'])
    okunan['count'] = (int(n), okunan['count'][1])
    # Delik tavanıyla AYNI HRMA koruması: istemci gövdesindeki sınırsız bir
    # sayı dikişi sınırsız işe sokmasın.
    from hrma.export.cad_visualization import MESH_MAX_INJECTOR_ORIFICES
    if n > MESH_MAX_INJECTOR_ORIFICES:
        raise RegenGeometryError(
            'fit_failed', 'the channel count is above the CAD limit '
            f'MESH_MAX_INJECTOR_ORIFICES = {MESH_MAX_INJECTOR_ORIFICES}',
            [f'{CHANNEL_FIT_FIELD}.n_used'])

    # Katmanlar: STEP / STL / kütle ile TEK okuma yolu.
    govde = md if isinstance(md.get('structural_analysis'), dict) else (
        md.get('motor_geometry') or {})
    kapanis_alani = f'{CHAMBER_STRUCTURE}.wall_layers[closeout].thickness_mm'
    try:
        katman = two_layer_wall_cad_geometry(govde)
        neden = None
    except ValueError as exc:
        katman, neden = None, str(exc)
    if katman is None:
        okunan['closeout'] = None
        okunan['closeout_missing'] = [kapanis_alani]
        okunan['closeout_reason'] = neden or (
            'the chamber wall of this body is not a two-layer regenerative '
            'wall (chamber_structure.wall_model)')
        okunan['liner_material'] = okunan['closeout_material'] = None
        return okunan
    for ad, a, b in (('hot wall', katman['liner_mm'], okunan['hot_wall'][0]),
                     ('channel depth', katman['channel_mm'], h),
                     ('channel width', katman['channel_w_mm'],
                      okunan['channel_width'][0])):
        if a is not None and abs(a - b) > 1e-9 * max(1.0, abs(b)):
            raise RegenGeometryError(
                'gate_refused',
                f'the {ad} is published twice with different values '
                f'({CHAMBER_STRUCTURE} and cooling_system); which one is '
                'manufactured is not established',
                [CHAMBER_STRUCTURE, CHANNEL_FIT_FIELD])
    okunan['closeout'] = (float(katman['closeout_mm']), kapanis_alani)
    if katman['closeout_tapers']:
        # SAYI/K13: kabuk yerel yarıçapla iner; ölçü haznedeki et, profil
        # her istasyonda ``two_layer_closeout_mm`` ile kurulur.
        okunan['closeout'] = (float(katman['closeout_mm']),
                              f'{CHAMBER_STRUCTURE}.wall_layers[closeout]'
                              '.chamber_thickness_mm')
        okunan['closeout_law'] = katman
    okunan['closeout_missing'] = []
    okunan['liner_material'] = katman['liner']['material_key']
    okunan['closeout_material'] = katman['closeout']['material_key']
    okunan['stack'] = (float(katman['stack_mm']),
                       f'{CHAMBER_STRUCTURE}.wall_stack_thickness_mm')
    return okunan


# ---------------------------------------------------------------------------
# Normal ofset (saf veri)
# ---------------------------------------------------------------------------
def _gaz_egrisi(istasyonlar):
    """Lüle istasyonlarından geçen, kiriş boyu parametreli kübik eğri.

    Başlangıç teğeti eksene paraleldir: kontur kamara silindirine teğet
    bağlanır (örnekleyicinin ilk aralıkları eğimi sıfıra indiriyor)."""
    import numpy as np
    from scipy.interpolate import CubicSpline
    p = np.asarray(istasyonlar, dtype=float)
    adim = np.hypot(*np.diff(p, axis=0).T)
    if len(p) < 4 or not np.all(adim > 0.0):
        raise RegenGeometryError(
            'gate_refused', 'the nozzle contour stations are degenerate')
    s = np.concatenate([[0.0], np.cumsum(adim)])
    # Çıkış ucu: son dört noktanın kübik Lagrange türevi (OCC
    # ``GeomAPI_Interpolate`` serbest uç kuralıyla aynı).
    k = np.polyfit(s[-4:] - s[-1], p[-4:], 3)
    return s, CubicSpline(s, p, bc_type=((1, np.array([1.0, 0.0])),
                                         (1, k[2])))


def _sik_parametre(s):
    import numpy as np
    m = OFFSET_REFINEMENT
    return np.interp(np.arange(m * (len(s) - 1) + 1) / m,
                     np.arange(len(s)), s)


def refined_gas_stations(istasyonlar):
    """Gaz konturu, ofset eğrileriyle AYNI sıklıkta. Çözücünün her istasyonu
    aynen durur; aralarına aynı kübik eğrinin noktaları girer."""
    s, egri = _gaz_egrisi(istasyonlar)
    q = [[float(x), float(r)] for x, r in egri(_sik_parametre(s))]
    for i, p in enumerate(istasyonlar):
        q[i * OFFSET_REFINEMENT] = [float(p[0]), float(p[1])]
    return q


def normal_offset_stations(istasyonlar, ofset_mm):
    """Lüle istasyonlarının dışa doğru NORMAL ofseti [mm].

    İlk nokta kamara silindirinin ofsetidir; son nokta ofset eğrisinin
    çıkış düzlemine (x = son istasyon) teğet doğrultusunda uzatılmasıdır.
    Eğrilik yarıçapından büyük ofset ya da eksen boyunca geri dönen sonuç
    adlı rettir. ``ofset_mm`` sayı ya da gaz yarıçapının işlevidir (kabuk
    yerel yarıçapla inerken): her noktada kendi değeri kullanılır.
    """
    import numpy as np
    s, egri = _gaz_egrisi(istasyonlar)
    s = _sik_parametre(s)
    p, t, ivme = egri(s), egri(s, 1), egri(s, 2)
    kural = ofset_mm if callable(ofset_mm) else None
    if kural is not None:
        ofset_mm = np.array([kural(float(r)) for r in p[:, 1]])
    hiz = np.hypot(t[:, 0], t[:, 1])
    t = t / hiz[:, None]
    n = np.column_stack([-t[:, 1], t[:, 0]])
    # Ofset tarafındaki işaretli eğrilik (+: merkez dışarıda, ofset daralır).
    kappa = (t[:, 0] * ivme[:, 1] - t[:, 1] * ivme[:, 0]) / hiz ** 2
    if np.min(1.0 - ofset_mm * kappa) <= OFFSET_REGULARITY_MIN:
        raise RegenGeometryError(
            'fit_failed',
            f'a {np.max(ofset_mm):.4g} mm wall offset is larger than the '
            'smallest '
            'contour radius of curvature on the coolant side; the offset '
            'surface would fold')
    q = p + (ofset_mm if kural is None else ofset_mm[:, None]) * n
    if np.min(t[:, 0]) <= 0.0 or np.min(np.diff(q[:, 0])) <= 0.0:
        raise RegenGeometryError(
            'fit_failed', 'the offset wall contour runs backwards along the '
            'axis')
    liste = [[float(x), float(r)] for x, r in q]
    x_son = float(p[-1, 0])
    if x_son - liste[-1][0] > 0.0:
        egim = t[-1, 1] / t[-1, 0]
        liste.append([x_son, liste[-1][1]
                      + float(egim) * (x_son - liste[-1][0])])
    liste[0] = [float(istasyonlar[0][0]),
                float(istasyonlar[0][1]) + float(
                    ofset_mm if kural is None
                    else kural(float(istasyonlar[0][1])))]
    return liste


# ---------------------------------------------------------------------------
# Profiller
# ---------------------------------------------------------------------------
#: Lüle eğrisinin kamara silindirine teğet başladığı yön [dx, dr].
_EKSENEL = [1.0, 0.0]


def _kontur_parcalari(x_bas, noktalar):
    """Silindir doğrusu + lüle B-spline'ı (artan x)."""
    return [{'type': 'line', 'points': [[x_bas, noktalar[0][1]],
                                        list(noktalar[0])]},
            {'type': 'bspline_interp', 'points': [list(p) for p in noktalar],
             'start_tangent': list(_EKSENEL)}]


def _ters(parcalar):
    """Parça zincirini ters yönde yazar (teğetler de ters)."""
    out = []
    for s in reversed(parcalar):
        y = {'type': s['type'], 'points': [list(p) for p in
                                           reversed(s['points'])]}
        if 'start_tangent' in s:
            y['end_tangent'] = [-v for v in s['start_tangent']]
        if 'end_tangent' in s:
            y['start_tangent'] = [-v for v in s['end_tangent']]
        out.append(y)
    return out


def _kabuk(ic, dis):
    """İç ve dış kontur zincirinden kapalı profil (iki uç düzlem doğrusu)."""
    ters = _ters(dis)
    son, ilk = ic[-1]['points'][-1], ic[0]['points'][0]
    return (ic + [{'type': 'line', 'points': [list(son),
                                              list(ters[0]['points'][0])]}]
            + ters + [{'type': 'line',
                       'points': [list(ters[-1]['points'][-1]),
                                  list(ilk)]}])


def regen_wall_profiles(kamara_boyu, lule_istasyonlari, olculer):
    """Astar zarfı, kanal tabanı ve ceket profilleri [mm].

    ``lule_istasyonlari``: gaz konturu ``[[x, r], ...]``, ilk nokta kamara
    çıkışı. Döner ``{'liner', 'floor', 'jacket' | None, 'x_end'}``;
    ``liner`` / ``jacket`` ``revolve_curve`` kenar zinciri, ``floor`` kanal
    tabanı zinciri (artan x).
    """
    gaz = [[float(x), float(r)] for x, r in lule_istasyonlari]
    t_h = olculer['hot_wall'][0]
    h = olculer['channel_depth'][0]
    if abs(gaz[0][0] - kamara_boyu) > 1e-9 * max(1.0, kamara_boyu):
        raise RegenGeometryError(
            'gate_refused', 'the nozzle contour does not start at the '
            'chamber aft face')
    # Çizilen boğazda kanallar kaburgasıyla sığıyor mu? Ölçüt çözücünün tek
    # tanımıdır; yayımlanan ``status`` başka bir boğaza ait olabilir.
    from hrma.analysis.regen_cooling import channel_fit_limit
    sinir = channel_fit_limit(min(r for _x, r in gaz) / 1000.0, t_h / 1000.0,
                              olculer['channel_width'][0] / 1000.0,
                              olculer['land'][0] / 1000.0)
    if olculer['count'][0] > sinir['n_max']:
        raise RegenGeometryError(
            'fit_failed', f'{olculer["count"][0]} channels do not fit the '
            f'drawn throat (at most {sinir["n_max"]} with the published '
            'channel and land width)', [f'{CHANNEL_FIT_FIELD}.n_used'])
    x0 = 0.0
    taban = normal_offset_stations(gaz, t_h)
    kaburga = normal_offset_stations(gaz, t_h + h)
    ic = _kontur_parcalari(x0, refined_gas_stations(gaz))
    dis = _kontur_parcalari(x0, kaburga)
    sonuc = {'liner': _kabuk(ic, dis),
             'floor': _kontur_parcalari(x0, taban),
             'jacket': None, 'x_end': gaz[-1][0], 'x_start': x0,
             'curves': {'gas': ic, 'land': dis}}
    if olculer.get('closeout') is not None:
        yasa = olculer.get('closeout_law')
        if yasa is None:
            ofset = t_h + h + olculer['closeout'][0]
        else:
            from hrma.export.cad_visualization import two_layer_closeout_mm

            def ofset(r_gaz_mm):
                return t_h + h + two_layer_closeout_mm(yasa, r_gaz_mm)
        kabuk = normal_offset_stations(gaz, ofset)
        sonuc['jacket'] = _kabuk(_kontur_parcalari(x0, kaburga),
                                 _kontur_parcalari(x0, kabuk))
        sonuc['curves']['jacket'] = _kontur_parcalari(x0, kabuk)
    return sonuc


def cooled_extent(md, kamara_boyu, x_cikis):
    """Kanalın eksenel aralığı ``(x0, x1, alan)`` ya da adlı ret."""
    yol, ham = _alan(md, COOLED_LENGTH_FIELD)
    boy = _pozitif(ham)
    if boy is None:
        raise RegenGeometryError(
            'field_missing' if ham is None else 'field_not_positive',
            f'{COOLED_LENGTH_FIELD} is not published, so the cooled extent '
            'is not known', [COOLED_LENGTH_FIELD])
    if abs(boy - x_cikis) > COOLED_LENGTH_MATCH_REL_TOL * x_cikis:
        raise RegenGeometryError(
            'fit_failed',
            f'the published cooled length {boy:.6g} mm is not the chamber + '
            f'nozzle axial length {x_cikis:.6g} mm, and no start / end '
            'position is published; the channel ends are not guessed',
            [COOLED_LENGTH_FIELD])
    return 0.0, float(x_cikis), yol


# ---------------------------------------------------------------------------
# Hacim (saf veri)
# ---------------------------------------------------------------------------
def _dogrusal(noktalar):
    import numpy as np
    p = np.asarray(noktalar, dtype=float)
    return lambda x: np.interp(x, p[:, 0], p[:, 1])


def _zincir_noktalari(parcalar):
    out = []
    for s in parcalar:
        for q in s['points']:
            if not out or out[-1] != list(q):
                out.append(list(q))
    return out


def channel_volume_mm3(kanal, dis_noktalar):
    """Bir kanalın astardan çıkardığı hacim [mm³].

    Taban düzdür (orta düzlemdeki yarıçap ``r_f(x)``), tavan astarın dönel
    dış yüzüdür (``r_o(x)``). Kesit alanı kapalı biçimdedir::

        A(x) = ∫_{-w/2}^{w/2} sqrt(r_o² − y²) dy − w·r_f
             = (w/2)·sqrt(r_o² − w²/4) + r_o²·asin(w/(2 r_o)) − w·r_f

    x boyunca Gauss–Legendre; iki profil de istasyonlar arasında doğrusal
    okunur (``volume_basis = section_polygon``).
    """
    import numpy as np
    w = float(kanal['width_mm'])
    taban = _zincir_noktalari(kanal['floor_segments'])
    r_f, r_o = _dogrusal(taban), _dogrusal(dis_noktalar)
    x0, x1 = float(kanal['x_start_mm']), float(kanal['x_end_mm'])
    dugum = sorted({x0, x1} | {p[0] for p in taban if x0 < p[0] < x1}
                   | {p[0] for p in dis_noktalar if x0 < p[0] < x1})
    g, a = np.polynomial.legendre.leggauss(CHANNEL_VOLUME_GAUSS_POINTS)
    toplam = 0.0
    for a0, a1 in zip(dugum, dugum[1:]):
        x = 0.5 * (a1 - a0) * g + 0.5 * (a1 + a0)
        ro = r_o(x)
        alan = (0.5 * w * np.sqrt(ro ** 2 - 0.25 * w * w)
                + ro ** 2 * np.arcsin(0.5 * w / ro) - w * r_f(x))
        toplam += 0.5 * (a1 - a0) * float(np.dot(a, alan))
    return toplam


def _tork_hacmi_mm3(noktalar, x0, x1):
    """``r(x)`` çoklu doğrusunun ``[x0, x1]`` aralığındaki dönel hacmi
    [mm³] (kesik koniler; doğrusal parçada TAM)."""
    import numpy as np
    r = _dogrusal(noktalar)
    x = np.array(sorted({x0, x1} | {p[0] for p in noktalar
                                    if x0 < p[0] < x1}))
    q = r(x)
    return float(math.pi / 3.0 * np.sum(np.diff(x) * (
        q[:-1] ** 2 + q[:-1] * q[1:] + q[1:] ** 2)))


def regen_wall_mass_kg(md, kamara_boyu_mm, gaz_istasyonlari):
    """Çizilen kanallı astar (L05) ve ceketin (L07) kütlesi, hazne ve nozul
    ayrı [kg]: ``{'chamber', 'nozzle', 'liner', 'closeout'}``.

    Hacim, tam montajın çizdiği dik ofset eğrilerinden gelir
    (``regen_wall_profiles``): motorun yayımladığı kütle ile CAD katıları
    aynı kesittir (SAYI/K13). ``gaz_istasyonlari``: nozulun gaz yüzü,
    ``[[x, r], ...]`` mm; ilk nokta hazne arka yüzüdür. Kanallar
    çizilemiyorsa ``RegenGeometryError`` (CAD de çizmez).
    """
    from hrma.data.materials_db import get_material
    olcu = read_regen_wall(md)
    if olcu.get('closeout') is None:
        raise RegenGeometryError('field_missing', str(
            olcu.get('closeout_reason')), olcu['closeout_missing'])
    L = float(kamara_boyu_mm)
    x0, x1, _alan_adi = cooled_extent(md, L, gaz_istasyonlari[-1][0])
    profil = regen_wall_profiles(L, gaz_istasyonlari, olcu)
    e = {ad: _zincir_noktalari(z) for ad, z in profil['curves'].items()}
    rho_l = float(get_material(str(olcu['liner_material']))['density'])
    rho_c = float(get_material(str(olcu['closeout_material']))['density'])
    kanal = {'width_mm': olcu['channel_width'][0],
             'floor_segments': profil['floor']}
    m = {'chamber': 0.0, 'nozzle': 0.0, 'liner': 0.0, 'closeout': 0.0}
    for ad, a, b in (('chamber', x0, L), ('nozzle', L, x1)):
        v_l = _tork_hacmi_mm3(e['land'], a, b) - _tork_hacmi_mm3(
            e['gas'], a, b) - olcu['count'][0] * channel_volume_mm3(
                dict(kanal, x_start_mm=a, x_end_mm=b), e['land'])
        v_c = (_tork_hacmi_mm3(e['jacket'], a, b)
               - _tork_hacmi_mm3(e['land'], a, b))
        m_l, m_c = v_l * 1e-9 * rho_l, v_c * 1e-9 * rho_c
        m[ad] = m_l + m_c
        m['liner'] += m_l
        m['closeout'] += m_c
    return m


# ---------------------------------------------------------------------------
# Katı (OCC fonksiyon içinde)
# ---------------------------------------------------------------------------
#: Dikişte komşu yüz kenarlarının eşleşme toleransı [mm]. Yüzler aynı
#: kenardan döndürülerek üretilir; gerçek aralık boolean'ın kendi yaklaşım
#: hatasıdır (OCC ``Precision::Confusion`` = 1e-7 mertebesi).
SEW_TOLERANCE_MM = 1e-6


def _dik(yuzler):
    """Yüzleri dikip ``(kabuk, serbest kenar, çoklu kenar)`` döndürür."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopoDS import TopoDS
    dikis = BRepBuilderAPI_Sewing(SEW_TOLERANCE_MM)
    for y in yuzler:
        dikis.Add(y)
    dikis.Perform()
    kabuk = dikis.SewedShape()
    if kabuk is None or kabuk.IsNull() or \
            kabuk.ShapeType() != TopAbs_ShapeEnum.TopAbs_SHELL:
        raise ValueError('the channelled liner faces do not sew into one '
                         'shell')
    return (TopoDS.Shell_s(kabuk), dikis.NbFreeEdges(),
            dikis.NbMultipleEdges())


def _yerlesim(aci_derece=0.0, oteleme=(0.0, 0.0, 0.0)):
    """Öteleme, sonra X ekseni etrafında dönme (OCC yerleşimi)."""
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location
    don, kay = gp_Trsf(), gp_Trsf()
    don.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)),
                    math.radians(aci_derece))
    kay.SetTranslation(gp_Vec(*oteleme))
    return TopLoc_Location(don.Multiplied(kay))


def _yuzleri(sekil):
    """OCC şeklinin yüzleri (liste)."""
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    out = []
    g = TopExp_Explorer(sekil, TopAbs_ShapeEnum.TopAbs_FACE)
    while g.More():
        out.append(g.Current())
        g.Next()
    return out


def _birlestir(sekil):
    """Aynı düzlem / silindir üstündeki komşu yüz ve kenarları birleştirir."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    u = ShapeUpgrade_UnifySameDomain(sekil, True, True, False)
    u.Build()
    return u.Shape()


def _uc_dugum_acisi(kabuk, x, r):
    """Uç düzlemindeki gaz çemberinin ilk düğümünün açısı [derece]."""
    from build123d import Compound
    for v in Compound(kabuk).vertices():
        if abs(v.X - x) < SEW_TOLERANCE_MM and \
                abs(math.hypot(v.Y, v.Z) - r) < SEW_TOLERANCE_MM:
            return math.degrees(math.atan2(v.Z, v.Y))
    raise ValueError('the liner end face has no gas-side vertex')


def _kaburga_dilimi(geo, taban, kenar_kur):
    """İki yanı kanal orta düzlemi olan kaburga dilimi (tek boolean)."""
    from build123d import Axis, Edge, Face, Vector, Wire, extrude, revolve
    kanal, zincir = geo['channels'], geo['segments']
    faz, dilim = float(kanal['phase_deg']), 360.0 / int(kanal['count'])
    w, pay = float(kanal['width_mm']), CUTTER_OVERSHOOT_MM
    bas = kanal['floor_segments'][0]['points'][0]
    son = kanal['floor_segments'][-1]['points'][-1]
    onceki = kanal['floor_segments'][-1]['points'][-2]
    egim = (son[1] - onceki[1]) / (son[0] - onceki[0])
    tavan = max(r for _x, r in geo['profile_rz_mm']) + pay
    # Kesici: meridyen düzleminde (taban eğrisi – dış) bölge, ±w/2 çekilir.
    # Astarın ucuna varmadan biten kanal KAPALIDIR: o uçta takım taşmaz.
    xs = [x for x, _r in geo['profile_rz_mm']]
    pay0 = pay if bas[0] <= min(xs) + SEW_TOLERANCE_MM else 0.0
    pay1 = pay if son[0] >= max(xs) - SEW_TOLERANCE_MM else 0.0
    p0 = (bas[0] - pay0, bas[1], 0.0)
    p1 = (son[0] + pay1, son[1] + egim * pay1, 0.0)
    kesit = Wire.combine(
        ([Edge.make_line(p0, (bas[0], bas[1], 0.0))] if pay0 else []) + taban
        + ([Edge.make_line((son[0], son[1], 0.0), p1)] if pay1 else [])
        + [Edge.make_line(p1, (p1[0], tavan, 0.0)),
           Edge.make_line((p1[0], tavan, 0.0), (p0[0], tavan, 0.0)),
           Edge.make_line((p0[0], tavan, 0.0), p0)])
    zarf = Wire.combine([kenar_kur(s) for s in zincir])
    if any(len(t) != 1 or not t[0].is_closed for t in (kesit, zarf)):
        raise ValueError('the channel or liner profile is not one closed '
                         'wire')
    kesici = extrude(Face(kesit[0]), amount=w / 2.0, dir=Vector(0, 0, 1),
                     both=True)
    parca = revolve(Face(zarf[0]).rotate(Axis.X, faz), axis=Axis.X,
                    revolution_arc=dilim)
    return parca.cut(kesici.rotate(Axis.X, faz),
                     kesici.rotate(Axis.X, faz + dilim))


def _dilim_yuzleri(geo, parca):
    """Dilimin KALAN yüzleri: uç düzlemleri, oluk yan duvarları, kaburga
    tepesi. Dilim kesiti, yarım tabanlar ve gaz yüzü atılır."""
    import numpy as np
    from build123d import GeomType, Vector
    kanal = geo['channels']
    w, t_h = float(kanal['width_mm']), float(kanal['hot_wall_mm'])
    faz = float(kanal['phase_deg'])
    dilim = 360.0 / int(kanal['count'])
    gaz = np.array([p for s in geo['segments'][:len(kanal['floor_segments'])]
                    for p in s['points']])
    yanal = [Vector(0.0, -math.sin(a), math.cos(a)) for a in
             (math.radians(faz), math.radians(faz + dilim))]
    kalan = []
    for y in parca.faces():
        if y.geom_type == GeomType.EXTRUSION:
            continue                                       # yarım taban
        if y.geom_type == GeomType.PLANE:
            normal, c = y.normal_at(), y.center()
            uc = abs(normal.X) > 1.0 - 1e-9
            # Yan duvar kanal orta düzleminden w/2 uzaktadır; dilim kesiti
            # orta düzlemin üstünde, düz taban ona dik.
            duvar = any(abs(normal.dot(d)) > 1.0 - 1e-9
                        and abs(c.dot(d)) > 0.25 * w for d in yanal)
            if uc or duvar:
                kalan.append(y.wrapped)
            continue
        u = y.position_at(0.5, 0.5)
        r_gaz = float(np.interp(u.X, gaz[:, 0], gaz[:, 1]))
        if math.hypot(u.Y, u.Z) > r_gaz + 0.5 * t_h:
            kalan.append(y.wrapped)                        # kaburga tepesi
    return kalan


def build_channel_array(geo, kenar_kur):
    """Kanallı astarın katısı (build123d ``Solid``).

    ``geo``: ``channel_array`` plan kaydı. ``kenar_kur(parça)`` plan kenarını
    OCC kenarına çevirir (``cad_solids._kenar``: tek eğri kuralı).

    N kanalı zarftan tek boolean ile çıkarmak bu eğrilerle kanal başına
    ~0,3 s sürüyor (47 kanal 16 s, yüklü makinede ölçüldü). Desen N katlı
    dönel simetrik olduğu için boolean BİR kaburga diliminde yapılır, dilimin
    yüzleri N kez döndürülüp dikilir. Gaz yüzü ve kanal tabanı dilimden değil
    doğrudan kendi kenarlarından kurulur; ikisi de bölünmemiş yüz kalır.
    Oluğun yan duvarları düzlem olduğundan süpürme gerekmez (B1 §3.4).
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.BRepLib import BRepLib
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Vec
    from build123d import Solid
    kanal = geo['channels']
    w, n = float(kanal['width_mm']), int(kanal['count'])
    faz = float(kanal['phase_deg'])
    taban = [kenar_kur(s) for s in kanal['floor_segments']]
    birim = _dilim_yuzleri(geo, _kaburga_dilimi(geo, taban, kenar_kur))
    # Kanal tabanı: bütün genişlikte tek yüz (orta düzlemi faz açısında).
    for e in taban:
        birim.append(BRepPrimAPI_MakePrism(
            e.wrapped.Moved(_yerlesim(oteleme=(0.0, 0.0, -w / 2.0))),
            gp_Vec(0.0, 0.0, w)).Shape().Moved(_yerlesim(faz)))
    kabuk, _s, _c = _dik([y.Moved(_yerlesim(360.0 * i / n))
                          for i in range(n) for y in birim])
    kabuk = _birlestir(kabuk)
    # Gaz yüzü: uç çemberinin düğüm açısından başlayan tam dönel yüzler.
    ic = geo['segments'][:len(taban)]
    aci = _uc_dugum_acisi(kabuk, *map(float, ic[0]['points'][0]))
    eksen = gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0))
    gaz = [BRepPrimAPI_MakeRevol(kenar_kur(s).wrapped.Moved(_yerlesim(aci)),
                                 eksen).Shape() for s in ic]
    kabuk, serbest, coklu = _dik(
        [y for sekil in [kabuk] + gaz for y in _yuzleri(sekil)])
    if serbest or coklu:
        raise ValueError(f'the channelled liner shell is not closed '
                         f'({serbest} free, {coklu} multiple edges)')
    kati = BRepBuilderAPI_MakeSolid(kabuk).Solid()
    BRepLib.OrientClosedSolid_s(kati)
    return Solid(kati)

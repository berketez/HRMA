"""Enjektör yüz plakası (L01, H03): gerçek delik deseniyle kalınlık.

V308 / PARÇA-KAFA (22 Ara 2026). Tasarım: B1 §3.1. Kanıt:
``docs/scofield/raw/OH/V308/parca-kafa/``.

Bugünkü hesaptan farkı
----------------------
``injector_plate_structural`` bağ verimini eşdeğer kare adımdan alıyor
(``p = sqrt(A/n)``): plaka üstüne eşit dağılmış, eksenel delik kabulü. Gerçek
desende eşleşen çiftler yan yanadır, delikler eğiktir ve arkada havşa vardır; en
küçük bağ çok daha küçüktür. Burada desen kurulur, delik eksenleri plaka
içinde izlenir ve ``(p - d)/p``nin EN KÜÇÜĞÜ kullanılır (ASME I PG-52 biçimi).

* **Eğilme:** düzgün yüklü dairesel plaka. Kenar iki motorda da basit mesnet
  (Roark 11.2/10a); bkz. ``EDGE_CONDITION``. Formül
  kopyalanmaz, ``injector_plate_structural`` eşdeğer yükle
  (``q k / (0,75 eta)``) çağrılır.
  Eksende ağız varsa (torç borusu, pintle) ``k`` serbest iç kenarlı halka plaka
  denkleminden gelir (``annular_plate_coefficient``).
* **Yük durumları** (3.0.7'nin iki durumu + koç): çalışma ``dP_inj`` sıcak
  yüzde; çalıştırma/kapatma ``P_m`` boş kamaraya karşı soğukta; hidrolik koç akmaya.
* **Orifis boyu** en az 4 d (SP-8089 s. 85); plaka daha kalınsa arkadan havşa.
* **Sıvıda geometrik taban:** orifis + iki itici arası ana metal (2,54 mm, iki
  kez) + yakıt besleme deliği plakanın içine sığar.
* **Hibritte ateşleyici plakanın ortasındadır** (bağlama kararı, 22 Ara 2026):
  tapanın dişi (``part_igniter.design_pyrotechnic``) orta delik olur, orifisler
  tapanın başının dışında başlar. Delik basıncı tapa taşır ve plakaya delik
  kenarından verir (``annular_plate_coefficient(plug=True)``).

Desen önceliği: ``context``teki plakanın ``geometry.holes`` kayıtları (çizimi
yapan kartın deseni) varsa ONUN verimi hesaplanır; yoksa buradaki yerleşim.
Yanıttaki plaka bu modülün hesabıysa (``published_here``) desen de yine
buradan kurulur: çizilen plaka yayımlanan plakadır.

Yayım: motorlar ``published_plate`` bloğunu yanıta koyar; alan adları eski
``injector_plate_structural`` raporuyla aynıdır.
"""

import math

from hrma.analysis.part_manifold import (
    INTERPROPELLANT_METAL_MM, LOAD_CITES, ROOM_TEMPERATURE_K,
    START_RAM_MIN_YIELD_SF, Body, Missing, PartSet,
    circuit, head_material, manifold_loads, per_body, run_part,
    safety_target, standard_series, strength)

__all__ = ['size_parts', 'design_plate', 'element_layout',
           'pattern_efficiency', 'annular_plate_coefficient',
           'published_plate', 'plate_volume_mm3', 'chamber_volume_effect']

#: Orifis boyu / çapı alt sınırı (SP-8089 s. 85; devre çözücüsünün varsayılanı
#: ``DEFAULT_ORIFICE_L_OVER_D`` ile aynı sayı, testte eşitliği sınanır).
ORIFICE_MIN_L_OVER_D = 4.0
#: Havşa çapı / orifis çapı (yerleşim kuralı; kaybı denetlenir).
COUNTERBORE_RATIO = 1.5
#: Denenecek en büyük halka sayısı ve halka fazı çevrimleri (arama sınırı).
MAX_RINGS = 12
PHASE_CYCLES = (1, 2, 3, 4)
#: Yerleşim aramasının delik tavanı (süre sınırı; büyük motor örneği 2 x 1 400
#: orifis: SP-125 s. 130, A-1). Çizim tavanı AYRIDIR
#: (``cad_visualization.MESH_MAX_INJECTOR_ORIFICES``) ve denetimde yazılır.
LAYOUT_MAX_ORIFICES = 4096
#: Galerili desenin bağ verimi / galerisiz en iyi yerleşiminki, alt sınır
#: (yerleşim kuralı; dayanım ayrıca kendi verimiyle hesaplanır).
GALLERY_MIN_EFFICIENCY_SHARE = 0.75
#: Delik ekseni boyunca bağ denetimi düzlemleri.
DEPTH_SAMPLES = 9
#: ``injector_plate_structural`` gereken kalınlığı mikrometreye yuvarlar;
#: yarım basamak geri eklenir ki SF hedefin altına düşmesin.
PLATE_ROUNDING_MM = 0.0005
#: Marş durumunda kamara tarafı basıncı [bar]: uzay boşluğu (3.0.7'nin
#: ``INJECTOR_PLATE_AMBIENT_MIN_BAR`` değeri; birleştirmede oradan okunur).
AMBIENT_MIN_BAR = 0.0

DRILLED_TYPES = ('impinging_doublet', 'impinging_triplet', 'like_impinging',
                 'showerhead')
ASSUMED_RULES = {
    'INJECTOR_ELEMENT_LAYOUT_RULE': {
        'class': 'layout',
        'constant': ('hrma.analysis.part_injector_plate.MAX_RINGS',
                     'hrma.analysis.part_injector_plate.PHASE_CYCLES'),
        'text': ('assumed: injector elements on concentric rings of equal '
                 'face area; ring count and phases maximise the smallest '
                 'ligament efficiency found through the plate; fuel orifice '
                 'on the outer side'),
        'parts': ('L01', 'H03'), 'replaced_by': None},
    'ORIFICE_COUNTERBORE_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_injector_plate.COUNTERBORE_RATIO',
        'text': ('assumed: orifices longer than 4 d are counterbored from '
                 'the back at 1.5 d; the plate check uses the counterbore '
                 'diameter'),
        'parts': ('L01', 'H03'), 'replaced_by': None}}
HOT_FACE_FIELDS = ('cooling_system.wall_temperature_hot',
                   'structural_analysis.design_parameters'
                   '.wall_temperature_K')
TYPE_FIELDS = ('injection_system.injector_design_detail.injector_type',
               'injector_design_detail.injector_type')
PATTERN_FIELDS = ('injection_system.injector_design_detail.pattern'
                  '.impingement', 'injector_design_detail.pattern'
                  '.impingement')


# ---------------------------------------------------------------------------
# Plaka katsayısı
# ---------------------------------------------------------------------------
#: Plaka kenarının tutuluşu (motor türü -> hesap). Sıvıda plaka kubbeye tek
#: yüzünden köşe kaynağıyla bağlıdır (``part_plate_joint``): dikiş kesme
#: kuvvetini taşır, kenar momentini (``q a²/8``) taşımaz; ankastre sayılmaz.
#: Hibritte plaka boru ağzındaki yuvada kubbe flanşıyla sıkılır; dar yuvanın
#: kenar momentini taşıdığı gösterilmedi, o da ankastre sayılmaz (25 Ara 2026:
#: örnek hibritte vana koçu emniyeti ankastre kabulüyle 1,67, dönebilen kenarla
#: 0,64 çıkıyordu).
EDGE_CONDITION = {'liquid': 'simply_supported',
                  'hybrid': 'simply_supported'}
EDGE_TEXT = {
    ('liquid', 'simply_supported'): (
        'simply supported circular plate (the edge weld to the dome carries '
        'shear, not the edge moment)'),
    ('hybrid', 'simply_supported'): (
        'simply supported circular plate (the rim sits in a seat at the case '
        'end under the dome flange; the seat is not counted as carrying the '
        'edge moment)')}
EDGE_TEXT.update({(m, 'clamped'): (
    'clamped circular plate (assumed: the rim is seated in the case end and '
    'held by the dome flange)') for m in ('liquid', 'hybrid')})
EDGE_CITATION = {
    'simply_supported': {
        'text': 'circular plate under uniform pressure with an edge free to '
                'rotate (Roark Table 11.2 case 10a, 3 (3 + nu)/8 q a^2/t^2 '
                'without an opening); a central opening is solved with the '
                'axisymmetric plate equation, free inner edge',
        'citation': 'Roark Table 11.2 case 10a '
                    '(part_injector_plate.annular_plate_coefficient)',
        'page': None, 'confidence': 'derived'}}


def annular_plate_profile(beta, nu, samples=400, plug=False,
                          edge='clamped'):
    """Delikli dairesel plakada yüzey eğilmesi: ``[(r/a, k(r))]``;
    ``sigma(r) = k(r) q a² / t²`` (radyal ve teğetsel bileşenin büyüğü).

    ``D (1/r (r phi)')' = q (r² - b²)/(2 r)`` denkleminin kapalı çözümü;
    ``M_r(b) = 0`` ve dış kenarda ``phi(a) = 0`` (``clamped``, Roark 10b) ya da
    ``M_r(a) = 0`` (``simply_supported``, Roark 10a).

    ``plug=True``: delik basınçlı bir tapayla kapalıdır (hibrit ateşleyici).
    Tapanın yükü ``q pi b²`` plakaya delik kenarından girer, yani ``r``
    yarıçapındaki kesme dolu plakanınkidir: sağ taraf ``q r/2`` olur. Tapanın
    delik kenarını tutması sayılmaz (``M_r(b) = 0``, temkinli).
    """
    if edge not in ('clamped', 'simply_supported'):
        raise ValueError(f'unknown plate edge {edge!r}')
    ankastre = edge == 'clamped'
    u = 1.0 - nu
    if beta <= 0.0:                         # dolu plaka
        dis = 1.0 + nu if ankastre else 3.0 + nu
        return [(x, 6.0 / 16.0 * max(abs(dis - (3.0 + nu) * x * x),
                                     abs(dis - (1.0 + 3.0 * nu) * x * x)))
                for x in (i / samples for i in range(samples + 1))]
    B2, lb = beta ** 2, math.log(beta)
    acik = 0.0 if plug else B2              # yük taşımayan açık alan payı

    def g(r):
        lr = math.log(r)
        return (r ** 4 / 16.0 - acik / 2.0 * (r * r / 2.0 * lr - r * r / 4.0),
                r ** 3 / 4.0 - acik / 2.0 * r * lr)
    # g_tam = g + C1 r²/2 + C2; g' = g' + C1 r; phi = g_tam / r.
    ga, ga1 = g(1.0)
    gb = beta ** 4 / 16.0 - acik / 2.0 * (B2 / 2.0 * lb - B2 / 4.0)
    gb1 = beta ** 3 / 4.0 - acik / 2.0 * beta * lb
    # M_r(b) = g'/b - (1 - nu) g/b² = 0; dışta g(1) = 0 ya da M_r(1) = 0.
    a11, a12, s1 = (0.5, 1.0, -ga) if ankastre else (
        1.0 - u / 2.0, -u, u * ga - ga1)
    a21 = 1.0 - u / 2.0
    a22 = -u / B2
    s2 = -(gb1 / beta - u * gb / B2)
    det = a11 * a22 - a12 * a21
    C1 = (s1 * a22 - a12 * s2) / det
    C2 = (a11 * s2 - a21 * s1) / det
    out = []
    for i in range(samples + 1):
        r = beta + (1.0 - beta) * i / samples
        gr, g1 = g(r)
        G, G1 = gr + C1 * r * r / 2.0 + C2, g1 + C1 * r
        out.append((r, 6.0 * max(abs(G1 / r - u * G / r ** 2),
                                 abs(nu * G1 / r + u * G / r ** 2))))
    return out


def annular_plate_coefficient(beta, nu, samples=400, plug=False,
                              edge='clamped'):
    """``k``: ``sigma_max = k q a² / t²`` (``annular_plate_profile``in en
    büyüğü). ``beta = b/a = 0`` -> 0,75 (Roark 10b) ya da ``3 (3 + nu)/8``
    (10a); ``beta -> 0+`` -> ortadaki değerin iki katı (küçük delikte
    eğilmenin iki katı)."""
    if beta <= 0.0 and edge == 'clamped':
        return 0.75
    return max(k for _r, k in annular_plate_profile(beta, nu, samples, plug,
                                                    edge))


def hole_belt(rings, bore_axial_mm, thickness_mm):
    """Orifis deliklerinin durduğu kuşak ``(r_iç, r_dış)`` [mm]: her halka,
    havşa yarıçapı ve komşu deliğe yarım adım payıyla; eğik delik plakanın iki
    ucunda da okunur. Bu kuşağın dışında plaka dolu metaldir."""
    uc = []
    for h in rings:
        eg = math.tan(math.radians(h.get('incline_deg') or 0.0))
        boy = thickness_mm if bore_axial_mm is None else bore_axial_mm
        for z in (0.0, boy):
            r = h['ring_r_mm'] + z * eg
            pay = COUNTERBORE_RATIO * h['d_mm'] / 2.0 + math.pi * r / h['n']
            uc += [r - pay, r + pay]
    return max(0.0, min(uc)), max(uc)


def free_edge_factor(beta, nu, eta, belt, radius_mm, samples=400,
                     plug=False):
    """``K``: ``sigma = K q a² / t²``, kenarı dönebilen plaka; ``(K, r)``.

    Bağ verimi yalnız delik kuşağında bölünür: merkez ağzının kenarındaki
    tepe gerilme (iki kat) dolu metaldedir, orada orifis yoktur."""
    en = (0.0, 0.0)
    for x, k in annular_plate_profile(beta, nu, samples, plug,
                                      'simply_supported'):
        r = x * radius_mm
        if belt and belt[0] <= r <= belt[1]:
            k = k / eta
        en = max(en, (k, r))
    return en


# ---------------------------------------------------------------------------
# Desen
# ---------------------------------------------------------------------------
def _members(body, tip, ox, fuel):
    """Bir elemanın orifisleri: ``[(devre, radyal kaçıklık, eğim, d)]`` ve
    halka devreleri. Döner ``(halka kurucu, aralık, jet boyu)``."""
    e, yol = body.block(*PATTERN_FIELDS)
    poz = body.ma._pozitif
    d_o = ox['d_orifice_mm']
    d_f = fuel['d_orifice_mm'] if fuel else None
    from hrma.engines.injector_design import ELEMENT_SPACING_D
    if tip == 'showerhead':
        aralik = ELEMENT_SPACING_D * max(d_o, d_f or 0.0)
        tek = [[('oxidizer', 0.0, 0.0, d_o)]]
        if fuel:
            tek.append([('fuel', 0.0, 0.0, d_f)])
        return tek, aralik
    if e is None:
        raise Missing('the impingement geometry is not published',
                      [f'{PATTERN_FIELDS[0]}.{a}' for a in (
                          'half_angle_deg', 'free_jet_length_mm',
                          'element_spacing_mm')])
    v = {a: poz(e.get(a)) for a in ('half_angle_deg', 'free_jet_length_mm',
                                    'element_spacing_mm')}
    if any(x is None for x in v.values()) or v['half_angle_deg'] >= 80.0:
        raise Missing('the impingement geometry is not usable',
                      [f'{yol}.{a}' for a in v], code='field_not_positive')
    th = v['half_angle_deg']
    s = v['free_jet_length_mm'] * math.sin(math.radians(th))
    if tip == 'impinging_doublet' and fuel:
        m = [[('oxidizer', -s, -th, d_o), ('fuel', s, th, d_f)]]
    elif tip == 'impinging_triplet' and fuel:
        m = [[('oxidizer', -s, -th, d_o), ('fuel', 0.0, 0.0, d_f),
              ('oxidizer', s, th, d_o)]]
    elif tip == 'like_impinging':
        m = [[('oxidizer', -s, -th, d_o), ('oxidizer', s, th, d_o)]]
        if fuel:
            m.append([('fuel', -s, -th, d_f), ('fuel', s, th, d_f)])
    else:
        raise Missing(f'{tip} needs two propellant circuits',
                      ['injector_design_detail.fuel_circuit'])
    return m, v['element_spacing_mm']


def _counts(tip, ox, fuel):
    """Eleman türü başına eleman sayısı (devre çözücüsünün tanımı)."""
    n_o = int(ox['n_orifices'])
    n_f = int(fuel['n_orifices']) if fuel else 0
    if tip == 'impinging_doublet':
        return [min(n_o, n_f)]
    if tip == 'impinging_triplet':
        return [max(1, min(n_o // 2, n_f))]
    if tip == 'like_impinging':
        return [max(1, n_o // 2)] + ([max(1, n_f // 2)] if fuel else [])
    return [n_o] + ([n_f] if fuel else [])


def _split(n, w):
    """``n`` elemanı ağırlıklara göre böler (toplam korunur, en az 1)."""
    if n < len(w):
        return None
    top = sum(w)
    ham = [n * x / top for x in w]
    c = [max(1, int(x)) for x in ham]
    while sum(c) > n:
        c[max(range(len(c)), key=lambda i: c[i] - ham[i])] -= 1
    sira = sorted(range(len(w)), key=lambda i: c[i] - ham[i])
    for i in range(n - sum(c)):
        c[sira[i % len(sira)]] += 1
    return c


def pattern_efficiency(rings, bore_axial_mm, counterbore=COUNTERBORE_RATIO,
                       through_mm=None):
    """Desenin en küçük bağ verimi ``min (1 - (d_i + d_j)/(2 p_ij))``.

    ``rings``: ``{'n','d_mm','ring_r_mm','phase_deg','incline_deg'}``. Delikler
    sıcak yüzden (derinlik 0) içeri izlenir; ``bore_axial``da havşa çapı
    başlar. ``through_mm`` verilirse (çizilen, havşasız desen) delik bütün et
    boyunca aynı çap ve eğimdedir. Döner ``(verim, derinlik)``.
    """
    import numpy as np
    from scipy.spatial import cKDTree
    son = bore_axial_mm if through_mm is None else through_mm
    en = (1.0, 0.0)
    for k in range(DEPTH_SAMPLES):
        z = son * k / (DEPTH_SAMPLES - 1)
        buyuk = counterbore if through_mm is None and \
            k == DEPTH_SAMPLES - 1 else 1.0
        kume = {}
        for h in rings:
            a = math.radians(h.get('phase_deg') or 0.0) \
                + 2.0 * math.pi * np.arange(h['n']) / h['n']
            r = h['ring_r_mm'] + z * math.tan(math.radians(
                h.get('incline_deg') or 0.0))
            kume.setdefault(h['d_mm'] * buyuk, []).append(
                np.column_stack((r * np.cos(a), r * np.sin(a))))
        agac = [(d, cKDTree(np.vstack(p))) for d, p in kume.items()]
        for i, (da, ta) in enumerate(agac):
            for j in range(i, len(agac)):
                db, tb = agac[j]
                if i == j:
                    if ta.n < 2:
                        continue
                    p = float(ta.query(ta.data, k=2)[0][:, 1].min())
                else:
                    p = float(tb.query(ta.data, k=1)[0].min())
                v = 1.0 - (da + db) / (2.0 * p) if p > 0.0 else -math.inf
                if v < en[0]:
                    en = (v, z)
    return en


def element_layout(members, counts, spacing, radius, r_inner, bore_mm=None):
    """Elemanları halkalara dağıtır; en büyük bağ verimli deseni seçer.

    Halka yarıçapları eşit alanlıdır: ``r_k² = r_i² + (k - 1/2)/K
    (R_a² - r_i²)``. En dış orifis ile cidar arası en az bir eleman aralığı
    (B1 §3.1). İki eleman türü varsa halkalar dönüşümlüdür. ``bore_mm``:
    orifis boyu girdiyse (devrenin Cd'si onunla çözüldü) o; yoksa 4 d. Döner
    ``None``
    ya da ``{'rings','efficiency','depth_mm','ring_count','active_radius'}``.
    """
    d_max = max(m[3] for t in members for m in t)
    boy = {d: bore_mm or ORIFICE_MIN_L_OVER_D * d
           for t in members for *_x, d in t}
    egim = max(abs(m[2]) for t in members for m in t)
    eksenel = max(boy.values()) * math.cos(math.radians(egim))
    dis = max(m[1] + m[3] / 2.0 for t in members for m in t)
    ic = max(-(m[1] - eksenel * math.tan(math.radians(abs(min(m[2], 0.0)))))
             for t in members for m in t) + COUNTERBORE_RATIO * d_max / 2.0
    sinir = radius - spacing - dis
    en = None
    for K in range(len(members), MAX_RINGS + 1):
        def yaricaplar(Ra, K=K):
            return [math.sqrt(r_inner ** 2 + (k + 0.5) / K * (
                Ra ** 2 - r_inner ** 2)) for k in range(K)]
        if sinir <= 0.0:
            return None
        # En büyük R_a: son halka sınırı aşmasın (kapalı biçim).
        w = (K - 0.5) / K
        Ra2 = (sinir ** 2 - (1.0 - w) * r_inner ** 2) / w
        if Ra2 <= r_inner ** 2:
            continue
        Ra = min(radius, math.sqrt(Ra2))
        rk = yaricaplar(Ra)
        if rk[0] - ic < r_inner:
            continue
        halka = []
        for j in range(len(members)):
            kendi = [k for k in range(K) if k % len(members) == j]
            c = _split(counts[j], [1.0 if len(members) == 1 else rk[k]
                                   for k in kendi])
            if c is None:
                halka = None
                break
            halka += [(k, j, n) for k, n in zip(kendi, c)]
        if halka is None:
            continue
        for m in PHASE_CYCLES[:max(1, K)]:
            r = []
            for k, j, n in sorted(halka):
                faz = 360.0 / n * (k % m) / m
                for ad, kac, eg, d in members[j]:
                    r.append({'circuit': ad, 'n': n, 'd_mm': d,
                              'ring_r_mm': rk[k] + kac, 'phase_deg': faz,
                              'incline_deg': eg})
            v, z = pattern_efficiency(r, eksenel)
            if en is None or v > en['efficiency'] * (1 + 1e-12):
                en = {'rings': r, 'efficiency': v, 'depth_mm': z,
                      'ring_count': K, 'active_radius_mm': Ra,
                      'bore_axial_mm': eksenel, 'bore_length_mm': boy}
    return en


def context_pattern(body, pid):
    """Bağlamdaki plakanın delik kayıtları (çizim kartının deseni)."""
    h = ((body.context.get(pid) or {}).get('geometry') or {}).get('holes')
    if not isinstance(h, list) or not h:
        return None
    out = []
    for k in h:
        n, d, r = (body.ma._pozitif(k.get(a)) if isinstance(k, dict) else None
                   for a in ('n', 'd_mm', 'ring_r_mm'))
        if None in (n, d, r) or n != int(n):
            return None
        if k.get('circuit') == 'bore':
            continue            # galeri geçidi orifis değildir
        out.append({'circuit': k.get('circuit'), 'n': int(n), 'd_mm': d,
                    'ring_r_mm': r,
                    'phase_deg': body.ma._sonlu(k.get('phase_deg')) or 0.0,
                    'incline_deg': body.ma._sonlu(k.get('incline_deg'))
                    or 0.0})
    return out


# ---------------------------------------------------------------------------
# Plaka
# ---------------------------------------------------------------------------
def _opening(body):
    """Eksendeki ağız çapı [mm] ve neden (sıvıda torç borusu)."""
    from hrma.analysis.part_igniter import torch_port
    if body.motor_type != 'liquid':
        return 0.0, None
    try:
        return torch_port(body)['outer_diameter_mm'], 'igniter tube'
    except Missing:
        return 0.0, None


def _oversize_basket_od_mm(body):
    """Vidalı tapa tablosuna (M64) sığmayan sepetin dış çapı [mm].

    Boyut kuralı ``part_igniter.design_pyrotechnic``inkidir; o işlev tabloyu
    aşınca çapı döndürmeden reddeder."""
    from hrma.analysis import part_igniter as pg
    from hrma.analysis.part_manifold import standard_thickness_mm
    V = pg.charge(body)['volume_mm3'] / pg.CHARGE_PACKING_FRACTION
    d_i = (4.0 * V / (math.pi * pg.BASKET_LENGTH_RATIO)) ** (1.0 / 3.0)
    S = pg._hot_steel()[0] / safety_target(body)[0]
    p = pg.BASKET_PRESSURE_PA
    t = max(p * d_i / 2.0 / (S * pg.basket_ligament_efficiency() - p),
            d_i / 2.0 * math.sqrt(0.75 * p / S))
    return d_i + 2.0 * standard_thickness_mm(t, floor=False)[0]


def igniter_hole(body, t_mm):
    """Hibrit ateşleyicinin plakadaki deliği (``part_igniter`` hesabı).

    Tapa plakaya vidalanır (H15). Sepet en büyük dişe (M64) sığmıyorsa delik
    sepetin geçtiği çaptır ve cıvatalı ateşleyici flanşı gerekir. Döner
    ``{'diameter_mm', 'keep_out_mm', 'mount', 'design'}``; ``keep_out_mm``
    orifislerin dışında kalacağı çaptır (tapanın başı)."""
    from hrma.analysis import part_igniter as pg
    n, _y = body.num('port_count')
    port, _k = body.length_mm('port_diameter_initial')
    # Çok portlu tanede eksende port yoktur: sepet tanenin önünde biter.
    port = port / 2.0 if port is not None and (n is None or n == 1) else 0.0
    on, _k = body.length_mm('pre_chamber_length')
    tane = body.context.get('H07')
    if tane is not None:
        port = tane['bbox_mm']['r_mm'][0] if tane['geometry'].get('kind') \
            == 'revolve' else 0.0
        on = tane['bbox_mm']['x_mm'][0]
    try:
        k = pg.design_pyrotechnic(body, t_mm, pg._wall_yield(body))
        if on is not None and k['basket_od_mm'] / 2.0 >= port and \
                t_mm + k['basket_length_mm'] + k['basket_wall_mm'] > on:
            bos = on - t_mm - 2.0 * k['basket_wall_mm']
            if bos <= 0.0:
                raise Missing(
                    f'a {t_mm:.4g} mm plate leaves no room for the igniter '
                    f'basket in the {on:.4g} mm pre-combustion chamber',
                    ['pre_chamber_length'], code='fit_failed')
            k = pg.design_pyrotechnic(body, t_mm, pg._wall_yield(body), bos)
    except Missing as e:
        if e.code != 'input_required':
            raise
        d = math.ceil(2.0 * _oversize_basket_od_mm(body)) / 2.0
        return {'diameter_mm': d, 'mount': 'bolted_flange', 'design': None,
                'keep_out_mm': pg.HEAD_DIAMETER_RATIO * d,
                'reason': e.reason}
    return {'diameter_mm': k['thread_mm'], 'mount': 'threaded_plug',
            'keep_out_mm': k['head_diameter_mm'], 'design': k,
            'reason': None}


def _pintle_bore(body):
    from hrma.export.cad_visualization import (PintleCADError,
                                               pintle_cad_geometry)
    from hrma.export.motor_geometry import normalise_export_geometry
    try:
        g = pintle_cad_geometry(normalise_export_geometry(body.md)[0])
    except (PintleCADError, ValueError, KeyError, TypeError) as e:
        raise Missing(f'pintle geometry refused: {type(e).__name__}',
                      ['injector_design_detail.pintle_geometry'],
                      code='gate_refused')
    if g is None:
        raise Missing('the pintle geometry is not published',
                      ['injector_design_detail.pintle_geometry'])
    return float(g['bore'])


def _required_mm(q_pa, radius_mm, k, eta, sy, sf):
    """Tek formül: ``injector_plate_structural``, eşdeğer yükle."""
    from hrma.engines.injector_design import injector_plate_structural
    r = injector_plate_structural(
        q_pa / 1e5 * k / (0.75 * eta), 2.0 * radius_mm / 1e3,
        {'yield_strength': sy, 'name': 'plate'}, required_sf=sf)
    if r.get('status') != 'sized':
        raise Missing(f"plate sizing refused: {r.get('reason')}",
                      ['chamber_pressure'], code='gate_refused')
    return r['required_thickness_mm'] + PLATE_ROUNDING_MM


@per_body
def design_plate(body):
    """Plaka: desen, bağ verimi, yük durumları, kalınlık."""
    from hrma.engines.injector_design import INJECTOR_PLATE_MIN_LIGAMENT
    pid = 'H03' if body.motor_type == 'hybrid' else 'L01'
    D, Dk = body.length_mm('chamber_diameter')
    if D is None:
        raise Missing('chamber bore could not be resolved',
                      ['chamber_diameter'])
    R = D / 2.0
    ox = circuit(body, 'ox')
    fuel = circuit(body, 'fuel') if body.motor_type == 'liquid' else None
    tip, _y = body.text(*TYPE_FIELDS)
    if tip is None:
        raise Missing('the injector element type is not published',
                      TYPE_FIELDS)
    anahtar, kayit, malz = head_material(body)
    sf, sfy = safety_target(body)
    nu = kayit['poisson_ratio']
    d_ag, ag_neden = _opening(body)
    desen, kaynak = None, 'layout rule'
    galeri_eksik = None
    # Yayımlanan plaka bu modülün hesabıysa desen planın deseni değildir.
    verilen = None if published_here(body) else context_pattern(body, pid)
    # Hibritte ateşleyici tapası eksendedir; pintle ekseni kendisi doldurur.
    tapali = body.motor_type == 'hybrid' and tip != 'pintle'
    if tip == 'pintle':
        d_ag, ag_neden = _pintle_bore(body), 'pintle annulus bore'
        if d_ag >= D:
            raise Missing('the pintle bore does not fit the plate',
                          ['injector_design_detail.pintle_geometry'],
                          code='fit_failed')
        eta_sabit = 1.0
    elif tip not in DRILLED_TYPES:
        raise Missing(f'{tip} elements penetrate the face with a body whose '
                      'outer diameter is not published, so no ligament can '
                      'be formed', ['injector_element_outer_diameter_mm'],
                      code='input_required')
    else:
        eksik = [f'{c["path"]}.{a}' for c in (ox, fuel) if c for a, k in (
            ('orifice_d_mm', 'd_orifice_mm'), ('n_orifices', 'n_orifices'))
            if c[k] is None]
        if eksik:
            raise Missing('the orifice plan is not published', eksik)
        n_top = sum(int(c['n_orifices']) for c in (ox, fuel) if c)
        if n_top > LAYOUT_MAX_ORIFICES:
            raise Missing(f'more than {LAYOUT_MAX_ORIFICES} orifices: above '
                          'the limit of the layout search',
                          ['injection_system.number_of_elements'],
                          code='gate_refused')
        eta_sabit = None
        if verilen:
            desen, kaynak = {'rings': verilen}, 'context'
        elif tapali:
            uye, aralik = _members(body, tip, ox, fuel)   # desen: tapa_kur
        else:
            uye, aralik = _members(body, tip, ox, fuel)
            r_i = d_ag / 2.0 + INTERPROPELLANT_METAL_MM if d_ag else 0.0
            if fuel:
                try:
                    desen = _gallery_pattern(body, uye, _counts(
                        tip, ox, fuel), aralik, R, r_i, fuel, kayit, sf)
                    kaynak = 'fuel gallery layout rule'
                except Missing as e:
                    galeri_eksik = e
            if desen is None:
                desen = element_layout(uye, _counts(tip, ox, fuel), aralik,
                                       R, r_i)
            if desen is None:
                raise Missing('the elements do not fit the injector face',
                              ['injection_system.number_of_elements',
                               'chamber_diameter'], code='fit_failed')
            eta_sabit = desen['efficiency']
    T_h, _y = body.num(*HOT_FACE_FIELDS)
    T_h = max(T_h or ROOM_TEMPERATURE_K, ROOM_TEMPERATURE_K)
    man = [manifold_loads(body, 'ox')] + (
        [manifold_loads(body, 'fuel')] if fuel else [])
    dp = max(c['dp_bar'] for c in (ox, fuel) if c) * 1e5
    p_m = max(m['steady_Pa'] for m in man) - AMBIENT_MIN_BAR * 1e5
    sy_h, _s = strength(kayit, T_h)
    sy_c, su_c = strength(kayit, ROOM_TEMPERATURE_K)
    durum = {'operating': (dp, sy_h, sf, T_h),
             'start_shutdown': (p_m, sy_c, sf, ROOM_TEMPERATURE_K)}
    if man[0]['ram_Pa']:
        durum['start_ram'] = (man[0]['ram_Pa'], sy_c, START_RAM_MIN_YIELD_SF,
                              ROOM_TEMPERATURE_K)
    kenar = EDGE_CONDITION[body.motor_type]
    k = annular_plate_coefficient(d_ag / D, nu, edge=kenar)
    tepe_r = None
    delik = None
    yerlesim = {}
    # Hibritte istekle gelen orifis boyu: devre L/D'yi ve Cd'yi onunla çözdü.
    orifis_boyu = None
    if tapali:
        ld, _y = body.num(f"{ox['path']}.l_over_d")
        orifis_boyu = None if ld is None else ld * ox['d_orifice_mm']

    def tapa_kur(t):
        """Hibrit: ``t`` kalınlığında ateşleyici deliği, onun dışındaki
        desen ve katsayı. Delik çapı ancak sepet boyu sınırlıysa ``t``ye
        bağlıdır; aynı delikte desen bir kez kurulur."""
        h = igniter_hole(body, t)
        a = (h['diameter_mm'], h['keep_out_mm'])
        if a[1] >= D:
            raise Missing(
                f"the {a[0]:.4g} mm igniter hole does not fit the "
                f'{D:.4g} mm plate', ['chamber_diameter'], code='fit_failed')
        if a not in yerlesim:
            y = desen
            if not verilen:
                y = element_layout(uye, _counts(tip, ox, None), aralik, R,
                                   a[1] / 2.0, orifis_boyu)
                if y is None:
                    raise Missing(
                        'the elements do not fit between the igniter head '
                        f'({a[1]:.4g} mm) and the chamber wall',
                        ['injection_system.number_of_elements',
                         'chamber_diameter'], code='fit_failed')
            yerlesim[a] = (y, None if verilen else y['efficiency'],
                           annular_plate_coefficient(
                               a[0] / D, nu, plug=True, edge=kenar))
        return (h,) + yerlesim[a]

    def denetle(t):
        """``t`` kalınlığında verim ve yük durumları."""
        nonlocal desen, eta_sabit, k, delik, tepe_r
        if tapali:
            delik, desen, eta_sabit, k = tapa_kur(t)
        if eta_sabit is not None:
            eta, z = eta_sabit, (desen or {}).get('depth_mm')
        else:
            eta, z = pattern_efficiency(desen['rings'], None, through_mm=t)
        if eta <= INJECTOR_PLATE_MIN_LIGAMENT:
            return eta, z, None
        if kenar == 'simply_supported':
            # Etkin katsayı K x verim: ``sigma = k q a²/(verim t²)`` biçimi
            # (çizim, FEA ve rapor bunu okur) korunur.
            K, tepe_r = free_edge_factor(
                (delik['diameter_mm'] if tapali else d_ag) / D, nu, eta,
                hole_belt(desen['rings'], desen.get('bore_axial_mm'), t)
                if desen else None, R, plug=tapali)
            k = K * eta
        return eta, z, {ad: dict(
            load_bar=q / 1e5, yield_strength_MPa=s / 1e6, target=h,
            temperature_K=T, required_mm=_required_mm(q, R, k, eta, s, h))
            for ad, (q, s, h, T) in durum.items()}
    kul, kul_y = body.num('injector_design.plate_thickness_mm')
    kod, _y = body.text('injector_design.plate_thickness_source')
    kullanici = kul is not None and body.ma._kullanici_mi(kod)
    d_b = _feed_passage(body)
    taban = 0.0
    if tapali and not kullanici and not verilen:
        # Plaka kendi orifisinden ince olamaz.
        egim = max(abs(m[2]) for q in uye for m in q)
        taban = (orifis_boyu or ORIFICE_MIN_L_OVER_D * ox['d_orifice_mm']) \
            * math.cos(math.radians(egim))
    # Galeri katmanı (kanallar, geçitler, kapatma halkaları) eğilme etine
    # sayılmaz: gereken plaka eti onun ALTINDAKİ dolu bölümdür.
    galeri = desen if desen and 'grooves' in desen else None
    katman = galeri['layer_mm'] if galeri else 0.0
    if galeri:
        taban = desen['bore_axial_mm'] + katman + INTERPROPELLANT_METAL_MM
    elif fuel and desen and 'bore_axial_mm' in desen and d_b:
        taban = desen['bore_axial_mm'] + d_b + 2.0 * INTERPROPELLANT_METAL_MM
    if fuel and desen:                          # film soğutma halkası (Y3)
        from hrma.analysis.part_injector_film import add_film_ring
        eta_sabit, taban = add_film_ring(
            body, desen, R, eta_sabit, taban, fuel, durum,
            kul if kullanici else None)
    secim = None
    if kullanici:
        secim = (kul,) + denetle(kul)
    else:
        for t in standard_series(max(taban, 1e-6)):
            eta, z, y = denetle(t)
            if y is not None and all(
                    v['required_mm'] + katman <= t * (1 + 1e-12)
                    for v in y.values()):
                secim = (t, eta, z, y)
                break
            if t > D:
                break
    if secim is None or secim[3] is None:
        eta = secim[1] if secim else denetle(D)[0]
        raise Missing(
            f'the orifice pattern leaves a ligament efficiency of {eta:.3g}, '
            f'below the {INJECTOR_PLATE_MIN_LIGAMENT:g} the plate model '
            'accepts, or no plate up to one bore thick carries the load',
            ['injection_system.number_of_elements', 'injector_material'],
            code='fit_failed')
    t, eta, z, y = secim
    if delik is not None:
        d_ag, ag_neden = delik['diameter_mm'], (
            'igniter plug' if delik['mount'] == 'threaded_plug'
            else 'igniter basket (bolted igniter flange)')
    for v in y.values():
        v['safety_factor'] = v['target'] * (
            max(t - katman, 0.0) / v['required_mm']) ** 2
        v['ok'] = v['safety_factor'] >= v['target'] * (1 - 1e-9)
    if fuel:
        from hrma.analysis.part_injector_film import lower_to_groove_section
        lower_to_groove_section(y, desen, t - katman)
    yon = min(y, key=lambda a: y[a]['safety_factor'] / y[a]['target'])
    n = sum(h['n'] for h in desen['rings']) if desen else 0
    kare = (1.0 - max(h['d_mm'] for h in desen['rings'])
            / math.sqrt(math.pi * R ** 2 / n)) if n else None
    havsa = desen is not None and 'bore_length_mm' in desen and \
        t > desen['bore_axial_mm'] * (1 + 1e-9)
    return {'pid': pid, 'bore_mm': D, 'bore_key': Dk, 'thickness_mm': t,
            'user': kullanici, 'user_field': kul_y, 'cases': y,
            'governing': yon, 'edge': kenar,
        'edge_text': EDGE_TEXT[body.motor_type, kenar], 'peak_radius_mm': tepe_r,
            'efficiency': eta, 'efficiency_depth_mm': z,
            'square_pitch_efficiency': kare, 'coefficient': k,
            'opening_mm': d_ag, 'opening_reason': ag_neden, 'layout': desen,
            'igniter_hole': delik,
            'pattern_source': kaynak, 'counterbored': havsa,
            'geometry_floor_mm': taban, 'layer_mm': katman,
            'gallery': galeri, 'gallery_missing': galeri_eksik,
            'cold_yield_Pa': sy_c, 'gallery_load_Pa': p_m,
            'material_key': anahtar,
            'material': malz, 'record': kayit, 'sf_target': sf,
            'sf_field': sfy, 'element_type': tip, 'circuits': (ox, fuel),
            'ok': all(v['ok'] for v in y.values())}


def _gallery_pattern(body, uye, sayilar, aralik, R, r_i, fuel, kayit, sf):
    """Yakıt galerili desen (``part_injector_gallery``). Sığmazsa
    ``Missing``."""
    from hrma.analysis.part_injector_film import outer_ring_limit
    from hrma.analysis.part_injector_gallery import design_gallery
    from hrma.analysis.part_manifold import (CHANNEL_WINDOW_LENGTH_RATIO,
                                             is_regenerative)
    if len(uye) != 1:
        raise Missing('the fuel gallery layout is written for elements that '
                      'carry both propellants; this pattern has separate '
                      'rings per propellant', ['injector_type'],
                      code='calc_not_available')
    boy = {d: ORIFICE_MIN_L_OVER_D * d for *_x, d in uye[0]}
    egim = max(abs(m[2]) for m in uye[0])
    z = max(boy.values()) * math.cos(math.radians(egim))
    dis = max(m[1] + m[3] / 2.0 for m in uye[0])
    if is_regenerative(body):
        h_k, _y = body.num('cooling_system.channel_height_mm')
        pencere = CHANNEL_WINDOW_LENGTH_RATIO * (h_k or 0.0)
    else:
        pencere = _feed_passage(body) or 0.0
    serbest = element_layout(uye, sayilar, aralik, R, r_i)
    taban = 0.0 if serbest is None else GALLERY_MIN_EFFICIENCY_SHARE \
        * serbest['efficiency']
    y = design_gallery(
        body, uye[0], sayilar[0], R - aralik - dis, R, r_i, z,
        COUNTERBORE_RATIO, fuel, pencere,
        manifold_loads(body, 'fuel')['steady_Pa'],
        strength(kayit, ROOM_TEMPERATURE_K)[0] / sf, taban,
        outer_ring_limit(body, uye[0], R))
    eta, derin = pattern_efficiency(y['rings'], z)
    # Galeri uğruna eleman yığılmaz: desen, galerisiz en iyi yerleşimin bağ
    # veriminden belirgin zayıfsa galeri bu yüze sığmıyor demektir.
    if serbest is not None and eta < taban:
        raise Missing(
            f'the only element rings that leave room for the galleries have a '
            f'ligament efficiency of {eta:.3g} against '
            f"{serbest['efficiency']:.3g} without galleries (at least "
            f'{GALLERY_MIN_EFFICIENCY_SHARE:g} of it is required)',
            ['injection_system.number_of_elements', 'chamber_diameter'],
            code='fit_failed')
    return dict(y, efficiency=eta, depth_mm=derin, bore_length_mm=boy,
                active_radius_mm=y['centres'][-1])


def _feed_passage(body):
    """Plakaya giren yakıt besleme deliği çapı [mm] (yoksa ``None``)."""
    if body.motor_type != 'liquid':
        return None
    from hrma.analysis.part_manifold import design_fuel_ring
    try:
        return design_fuel_ring(body)['feed']['diameter_mm']
    except Missing:
        return None


def counterbore_loss_fraction():
    """Havşa kaybı / orifis hız yükü: keskin giriş 0,5 x (d/D)^4."""
    return 0.5 / COUNTERBORE_RATIO ** 4


def plate_part(ps, pid):
    k = design_plate(ps.b)
    t, R, r_i = k['thickness_mm'], k['bore_mm'] / 2.0, k['opening_mm'] / 2.0
    y = k['cases'][k['governing']]
    if k['user']:
        et = ps.field(t, k['user_field'], kind='user',
                      basis=f"entered plate thickness; the calculation needs "
                            f"{y['required_mm']:.4g} mm")
    else:
        et = ps.calc(
            t, 'design_plate', 'roark_plate',
            f"{k['governing']} case governs: {y['load_bar']:.4g} bar needs "
            f"{y['required_mm']:.4g} mm at ligament efficiency "
            f"{k['efficiency']:.4g}"
            + (f" below the {k['layer_mm']:.4g} mm fuel gallery layer, which "
               'carries no bending' if k['layer_mm'] else '')
            + '; next standard plate',
            {'required_mm': {a: v['required_mm']
                             for a, v in k['cases'].items()},
             'ligament_efficiency': k['efficiency'],
             'plate_coefficient': k['coefficient'],
             'geometry_floor_mm': k['geometry_floor_mm'],
             'gallery_layer_mm': k['layer_mm']})
        if k['edge'] in EDGE_CITATION:      # künye tablosu ankastreninkidir
            c = EDGE_CITATION[k['edge']]
            et['source'].update(
                kunye_id=ps._cite('roark_plate_simply_supported', c),
                basis=et['source']['basis'].split(' [')[0]
                + f" [{c['citation']}]")
            ps._used.pop('roark_plate', None)
    dims = {'thickness_mm': et,
            'outer_diameter_mm': ps.field(
                k['bore_mm'], k['bore_key']['field'],
                raw=k['bore_key']['raw'], unit=k['bore_key']['unit'])}
    if k['opening_mm']:
        hib = k['igniter_hole'] is not None
        dims['centre_opening_mm'] = ps.calc(
            k['opening_mm'], 'igniter_hole' if hib else 'design_plate',
            'sp8051_adapter' if hib else 'sp125_asi',
            f"central opening for the {k['opening_reason']}"
            + ('; the plug carries the pressure on the hole and hands it to '
               'the plate at the hole edge' if hib else ''))
    delik, oz = None, None
    if k['layout']:
        kural, tablo, islev = (
            'INJECTOR_ELEMENT_LAYOUT_RULE', ASSUMED_RULES,
            'hrma.analysis.part_injector_plate.element_layout')
        if k['gallery']:
            from hrma.analysis import part_injector_gallery as pg
            kural, tablo, islev = (
                'FUEL_GALLERY_LAYOUT_RULE', pg.ASSUMED_RULES,
                'hrma.analysis.part_injector_gallery.gallery_layout')
        kid = f'rule:{kural}'
        ps._cite(kid, {'text': tablo[kural]['text'], 'citation': islev,
                       'page': None, 'confidence': 'declared_rule'})
        delik = [dict(h, ring_source={
            'kind': 'assumed', 'rule': kural,
            'kunye_id': kid}) for h in k['layout']['rings']]
        if k['gallery']:
            # Orifis iki yüz arasıdır; galeri kanalı onu kısaltmaz (boy
            # kesitten değil kayıttan okunur).
            delik = [dict(h, x_mm=t, depth=t, direction='-x') for h in delik]
            delik += [dict(h, ring_source={
                'kind': 'assumed', 'rule': kural, 'kunye_id': kid})
                for h in pg.passage_holes(k['gallery'], t)]
        if k['counterbored']:
            oz = [{'op': 'counterbore', 'appearance': False,
                   'd_ratio': COUNTERBORE_RATIO, 'from': 'back_face',
                   'depth_mm': t - k['layout']['bore_axial_mm']}]
            if pid == 'L01':
                # Arka yüz oksitleyici kubbesidir: yakıt orifisi oraya
                # açılmaz, iticiler arası metal (SP-8089 s. 98) kalır.
                oz[0]['blind_start_mm'] = {'fuel': (
                    k['layer_mm'] or INTERPROPELLANT_METAL_MM)}
            dims['counterbore_depth_mm'] = ps.rule(
                t - k['layout']['bore_axial_mm'], 'ORIFICE_COUNTERBORE_RULE',
                ASSUMED_RULES)
            dims['orifice_length_mm'] = ps.calc(
                max(k['layout']['bore_length_mm'].values()), 'element_layout',
                'sp8089_ld', 'longest orifice bore, 4 diameters')
    prof = [(0.0, r_i), (t, r_i), (t, R), (0.0, R)]
    et_yuz = [('MATING_H15',) if pid == 'H03' and k['opening_mm'] and
              k['element_type'] != 'pintle' else (), ('HOT_GAS', 'INNER_PRESSURE'),
              (f"MATING_{'H01' if pid == 'H03' else 'L05'}",),
              ('INNER_PRESSURE',)]
    if k['gallery']:
        prof, et_yuz = pg.plate_profile(t, r_i, R, k['gallery'])
        _gallery_dims(ps, dims, k)
    rec = ps.part(
        pid, prof, dims, k['material'], tags=et_yuz,
        features=oz, cites=LOAD_CITES + ('pg52', 'sp8089_seal'),
        safety={'safety_factor': y['safety_factor'],
                'target_safety_factor': y['target'],
                'governing_case': k['governing'], 'load_cases': k['cases'],
                'ok': k['ok']},
        interfaces=[{'kind': 'edge_clamp', 'with':
                     'H01' if pid == 'H03' else 'L05', 'note':
                     k['edge_text']}],
        declared=(
            'ligament efficiency is the smallest one found through the '
            'plate in the hole pattern of this record, counterbores '
            'included',
            'thermal stress in the plate is not modelled; the operating case '
            'uses the strength at the hot-wall design temperature'))
    if delik:
        rec['geometry']['holes'] = delik
    if k['gallery']:
        rec['fuel_gallery'] = {
            'x_mm': [k['gallery']['cover_mm'], k['layer_mm']],
            'grooves_r_mm': [list(q) for q in k['gallery']['grooves']]}
        pg.cover_parts(ps, k['gallery'], k['material'], k['sf_target'],
                       k['gallery_load_Pa'],
                       k['cold_yield_Pa'] / k['sf_target'])
        _gallery_checks(ps, k)
    elif k['gallery_missing'] is not None:
        # Plaka yine çizilir; galerinin neden kurulamadığı denetimdedir. Tam
        # motor montajı bunu adlı eksik parçaya çevirir (``assembly_full``).
        e = k['gallery_missing']
        ps.check(f'{pid}_fuel_gallery', None, reason_code=e.code,
                 reason=e.reason, fields=list(e.fields))
    if pid == 'L01':
        from hrma.analysis.part_injector_film import write_record
        write_record(ps, k, rec)
    _published_check(ps, pid, k)
    ps.check(f'{pid}_strength', k['ok'], governing_case=k['governing'],
             load_cases=k['cases'])
    ps.check(f'{pid}_ligament', k['ok'] or not k['user'],
             pattern_efficiency=k['efficiency'],
             depth_mm=k['efficiency_depth_mm'],
             square_pitch_efficiency=k['square_pitch_efficiency'],
             pattern_source=k['pattern_source'],
             ring_count=(k['layout'] or {}).get('ring_count'),
             basis='efficiency of the actual pattern against the equivalent '
                   'square pitch used by the current plate check')
    if delik:
        from hrma.export.cad_visualization import MESH_MAX_INJECTOR_ORIFICES
        n = sum(h['n'] for h in delik)
        ps.check(f'{pid}_orifice_count_drawable',
                 n <= MESH_MAX_INJECTOR_ORIFICES, orifices=n,
                 limit=MESH_MAX_INJECTOR_ORIFICES)
    if k['counterbored']:
        from hrma.analysis.part_manifold import UPSTREAM_LOSS_FRACTION_MAX
        ps._cite('sp8089_upstream', _cit('sp8089_upstream'))
        rec['kunye_ids'].append('sp8089_upstream')
        ps.check(f'{pid}_counterbore_loss',
                 counterbore_loss_fraction() <= UPSTREAM_LOSS_FRACTION_MAX,
                 loss_fraction=counterbore_loss_fraction(),
                 limit=UPSTREAM_LOSS_FRACTION_MAX)
    # Kriyojenik taraf ve LOX uyumu aynı malzeme denetiminden.
    from hrma.analysis.part_manifold import (CRYOGENIC_OXIDIZERS,
                                             material_checks)
    oks, _y = ps.b.text('oxidizer_type')
    material_checks(ps, pid, k['material_key'], k['record'],
                    str(oks).lower() in CRYOGENIC_OXIDIZERS, oks)
    return rec


def _gallery_dims(ps, dims, k):
    """Galeri ölçülerinin künyeli kayıtları."""
    g = k['gallery']
    ag = g['network']
    fn = 'hrma.analysis.part_injector_gallery.feed_network'
    dims['gallery_layer_mm'] = ps.calc(
        g['layer_mm'], 'hrma.analysis.part_injector_gallery.design_gallery',
        'sp8089_seal', f"{g['cover_mm']:.4g} mm closing metal + "
        f"{g['void_mm']:.4g} mm deep fuel grooves")
    for i, (p, q) in enumerate(zip(g['passages'], ag['passages']), 1):
        dims[f'gallery_passage_{i}_diameter_mm'] = ps.calc(
            p['d_mm'], fn, 'sp8089_upstream',
            f"{p['n']} radial passages, {q['velocity_m_s']:.4g} m/s, "
            f"{q['pressure_drop_Pa'] / 1e5:.3g} bar; smallest step that keeps "
            f"the element fuel flow within "
            f"{100 * ag['max_flow_deviation']:.3g} %")


def _gallery_checks(ps, k):
    from hrma.analysis import part_injector_gallery as pg
    from hrma.analysis.part_manifold import UPSTREAM_LOSS_FRACTION_MAX
    g = k['gallery']
    ag = g['network']
    ps.check('L01_gallery_distribution',
             ag['max_flow_deviation'] <= pg.FLOW_DEVIATION_MAX,
             max_flow_deviation=ag['max_flow_deviation'],
             limit=pg.FLOW_DEVIATION_MAX, rows=ag['rows'],
             passages=ag['passages'], grooves=ag['grooves'],
             viscosity_Pa_s=g['viscosity_Pa_s'],
             viscosity_field=g['viscosity_field'])
    ps.check('L01_gallery_feed_loss',
             ag['max_loss_fraction'] <= UPSTREAM_LOSS_FRACTION_MAX,
             loss_fraction=ag['max_loss_fraction'],
             limit=UPSTREAM_LOSS_FRACTION_MAX)
    ps.check('L01_interpropellant_metal',
             g['min_metal_mm'] >= INTERPROPELLANT_METAL_MM * (1 - 1e-9),
             smallest_mm=g['min_metal_mm'], limit_mm=INTERPROPELLANT_METAL_MM,
             source='NASA SP-8089 (1976) sec. 3.2.2.5, p. 98')
    ps.check('L01_element_flux_uniformity',
             g['flux_deviation'] <= pg.FLUX_DEVIATION_MAX,
             max_deviation=g['flux_deviation'], limit=pg.FLUX_DEVIATION_MAX)


def with_plan(motor_data, *, delta_p_bar=None, n_orifices=None,
              orifice_d_mm=None, l_over_d=None, safety_factor=None):
    """Hibrit yanıtın, delik planı ya da hedefi değiştirilmiş yüzeysel kopyası.

    Ekrandaki enjektör kullanıcının kendi basınç düşümüyle kurulduysa devre
    çözümünden ayrılır; denetlenen plaka ekrandakidir. Girdi değişmez."""
    md = dict(motor_data)
    det = dict(md.get('injector_design_detail') or {})
    c = dict(det.get('ox_circuit') or {})
    for ad, v in (('delta_p_bar', delta_p_bar), ('n_orifices', n_orifices),
                  ('orifice_d_mm', orifice_d_mm), ('l_over_d', l_over_d)):
        if v is not None:
            c[ad] = v
    det['ox_circuit'] = c
    md['injector_design_detail'] = det
    if delta_p_bar is not None:
        md['injector_design'] = dict(
            md.get('injector_design') or {},
            feed_pressure_bar=float(md['chamber_pressure']) + delta_p_bar)
    if safety_factor is not None:
        y = dict(md.get('structural_analysis') or {})
        y['end_cap_analysis'] = dict(y.get('end_cap_analysis') or {},
                                     design_safety_factor_target=safety_factor)
        md['structural_analysis'] = y
    return md


#: Yayımlanan kalınlığın künyesi: gerçek desenden boyutlandırıldı / kullanıcı
#: açıkça beyan etti (doğrulama kipi).
PLATE_SOURCE_SIZED = 'sized_from_hole_pattern'
PLATE_SOURCE_USER = 'user'
PLATE_CHECK_MODEL = ('Roark Table 11.2 case 10b (clamped circular plate), '
                     'actual hole pattern')
PLATE_MODELS = {
    'clamped': PLATE_CHECK_MODEL,
    'simply_supported': 'Roark Table 11.2 case 10a (simply supported '
                        'circular plate), actual hole pattern'}
#: Bu modülün yayım bloğunu taşıyan alanlar (``published_here``).
PUBLISHED_FIELDS = ('injector_design.plate_structural.hole_pattern',
                    'injector_plate_structural.hole_pattern')
#: Hesaptaki yük durumu -> yanıttaki ad (3.0.7'nin yayımladığı iki ad + koç).
LOAD_CASE_NAMES = {'operating': 'operating',
                   'start_shutdown': 'startup_shutdown',
                   'start_ram': 'start_ram'}
LOAD_CASE_TEXT = {
    'operating': 'operating: injector pressure drop dP_inj (SP-125 Eq. '
                 '4-43), strength at the hot-face design temperature',
    'start_shutdown': 'start/shutdown: manifold pressure P_c + dP_inj, '
                      'absolute (SP-125 Eq. 4-44), against an empty chamber '
                      'in vacuum; pressure surges excluded',
    'start_ram': 'start ram: 4 x the supply pressure when the valve opens '
                 'into empty passages (SP-125 Eq. 4-45, empirical); the '
                 'target here is no yielding (safety factor 1)'}
LOAD_CASES_BASIS = (
    'Two load cases (load_cases) and one start check (start_ram_case). '
    'Operating (steady main stage): the face load is the injector pressure '
    'drop, P_f = dP_inj (Huzel & Huang, NASA SP-125, Ch. IV "Structural '
    'Loads", p. 129, Eq. 4-43), with the yield strength at the hot-face '
    'design temperature. Start/shutdown, a quasi-static upper bound: the '
    'manifold is at P_m = P_c + dP_inj (Eq. 4-44, absolute) while the chamber '
    'is empty and in vacuum, cold plate. Start ram: the hydraulic ram of a '
    'valve opening into empty passages, taken as four times the supply '
    'pressure (Eq. 4-45, empirical, not a universal factor); the plate must '
    'not yield; evaluated only when a supply pressure is published. Safety '
    'factor = yield strength / bending stress; the same target applies to '
    'the first two cases with no reduction for the short transient (Huzel & '
    'Huang 1992, Ch. 2, pp. 47-48; page not verified against a local copy). '
    'The target is the user\'s or HRMA\'s choice, not a value the sources '
    'prescribe. NOT modelled: surges above the nominal manifold pressure, '
    'dynamic amplification, thermal stress, fatigue, reverse pressure '
    'difference during shutdown, and the two-phase pressure history of N2O '
    '(NASA SP-8089 sec. 2.2.1.6-7 p. 62, sec. 2.2.2 p. 63).')
PLATE_THICKNESS_BASIS = (
    'sized from the actual hole pattern of this injector: the smallest '
    'ligament found along the drilled holes (counterbores and inclination '
    'included), the opening on the axis and every load case below; the next '
    'standard plate that meets the target in all of them')
PLATE_USER_BASIS = (
    'the plate thickness was declared by the user (plate_thickness_source = '
    "'user'), so it is checked as given and not resized")


def published_here(body):
    """Yanıttaki plaka bu modülün boyutlandırması mı?"""
    return body.block(*PUBLISHED_FIELDS)[0] is not None


def _hole_volume_mm3(h, t_mm, bore_mm, layer_mm):
    """Bir orifis takımının plakadan aldığı metal [mm³].

    Eğik silindir iki paralel yüz arasında ``pi/4 d² L / cos(eğim)``. Orifis
    ``bore_mm`` boyunca kendi çapında ve eğik; arkasındaki havşa eksene
    PARALEL delinir (``assembly_model``daki gibi). Yakıt havşası galeri
    katmanında (``layer_mm``) biter."""
    c = math.cos(math.radians(h.get('incline_deg') or 0.0))
    kisa = min(bore_mm, t_mm)
    uzun = max(t_mm - kisa - (layer_mm if h['circuit'] == 'fuel' else 0.0),
               0.0)
    return h['n'] * math.pi / 4.0 * h['d_mm'] ** 2 * (
        kisa / c + COUNTERBORE_RATIO ** 2 * uzun)


def plate_volume_mm3(k):
    """Plakanın metal hacmi [mm³] (kapatma halkaları dahil).

    Tam disk − orta ağız − orifis ve havşalar − galeri kanalları − radyal
    geçitler + kaynaklı kapatma halkaları."""
    t, R = k['thickness_mm'], k['bore_mm'] / 2.0
    v = math.pi * (R ** 2 - (k['opening_mm'] / 2.0) ** 2) * t
    y = k['layout'] or {}
    boy = y.get('bore_axial_mm', t)
    for h in y.get('rings') or ():
        v -= _hole_volume_mm3(h, t, boy, k['layer_mm'])
    g = k['gallery']
    if g:
        # Kanal boşluğu ``cover_mm``..``layer_mm`` arasıdır: kapatma halkası
        # (ayrı parça L01-cover-i) kanalın ağzını doldurur, çevre kanalı
        # arka yüze hiç açılmaz.
        for a, b in g['grooves']:
            v -= math.pi * (min(b, R) ** 2 - a ** 2) * g['void_mm']
        for p, q in zip(g['passages'], g['network']['passages']):
            v -= p['n'] * math.pi / 4.0 * p['d_mm'] ** 2 * q['length_mm']
        from hrma.analysis.part_injector_film import film_volume_mm3
        v -= film_volume_mm3(k)
    return v


def chamber_volume_effect(body, k):
    """Kamara boyunun içinde duran plakanın serbest hacme ve L*'a etkisi.

    Plaka x = 0'dan sıcak yüze kadar kamara boyunu kaplar (CAD yerleşimi).
    ``L*_kayıp = V_plaka / A_boğaz``. Hibritte yayımlanan serbest hacimle,
    sıvıda yayımlanan L* ile kıyaslanır; hiçbirine geri beslenmez."""
    A_t, yol = body.length_mm('throat_diameter')
    V = math.pi * (k['bore_mm'] / 2.0) ** 2 * k['thickness_mm']
    out = {'status': 'ok', 'occupied_volume_l': V / 1e6,
           'basis': 'the plate stands inside the chamber length (x = 0 to '
                    'its hot face), so it takes t x chamber area from the '
                    'free volume; L* loss = that volume / throat area. '
                    'Diagnostic: chamber length, L*, c* efficiency and the '
                    'igniter charge are not recomputed with it'}
    if A_t is None:
        return dict(out, status='not_evaluated', l_star_loss_m=None,
                    reason='throat diameter is not published')
    A = math.pi / 4.0 * A_t ** 2
    out['l_star_loss_m'] = V / A / 1e3
    ls, ls_y = body.num('l_star_achieved', 'cooling_system.l_star',
                        'l_star')
    if ls is not None:
        out.update(l_star_published_m=ls, l_star_field=ls_y,
                   l_star_with_plate_m=ls - out['l_star_loss_m'],
                   l_star_loss_percent=100.0 * out['l_star_loss_m'] / ls)
    return out


def published_plate(motor_data, motor_type, *, context=None):
    """Motor yanıtının plaka bloğu: çizilen plakayla AYNI hesap.

    ``design_plate`` sonucunu 3.0.7'nin ``injector_plate_structural`` alan
    adlarıyla verir (arayüz, PDF, CAD ve kütle aynı adları okur). Hesap
    kurulamazsa ``status = 'not_analyzed'`` + neden + eksik alanlar; sayı
    yazılmaz. Birimler mm, bar, MPa, kg."""
    body = Body(motor_data, motor_type, context)
    model = PLATE_MODELS[EDGE_CONDITION[body.motor_type]]
    try:
        k = design_plate(body)
    except Missing as e:
        return {'status': 'not_analyzed', 'reason': e.reason,
                'reason_code': e.code, 'missing_fields': list(e.fields),
                'model': model}
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        # Sınır dışı bir girdi motorun geri kalanını düşürmez; plaka adıyla
        # boş kalır.
        return {'status': 'not_analyzed',
                'reason': 'the plate calculation refused its inputs: '
                          f'{type(e).__name__}: {e}'[:300],
                'reason_code': 'calc_refused', 'missing_fields': [],
                'model': model}
    y = k['cases'][k['governing']]
    t, katman = k['thickness_mm'], k['layer_mm']
    dolu = t - katman
    halka = (k['layout'] or {}).get('rings') or []
    ox, fuel = k['circuits']
    ad = k['record'].get('name', k['material_key'])
    durum = {}
    for a, c in k['cases'].items():
        durum[LOAD_CASE_NAMES[a]] = {
            'delta_P_bar': c['load_bar'],
            'load_definition': LOAD_CASE_TEXT[a],
            'required_thickness_mm': c['required_mm'] + katman,
            'safety_factor': c['safety_factor'],
            'bending_stress_MPa': c['yield_strength_MPa']
            / c['safety_factor'] if c['safety_factor'] > 0.0 else None,
            'yield_strength_MPa': c['yield_strength_MPa'],
            'temperature_K': c['temperature_K'],
            'target_safety_factor': c['target'],
            'meets_target': bool(c['ok'])}
    uyari = [
        f"Injector plate safety factor {c['safety_factor']:.2f} is below the "
        f"target {c['target_safety_factor']:.2f} in the "
        f"{'start/shutdown' if a == 'startup_shutdown' else a.replace('_', ' ')}"
        f" load case (face load {c['delta_P_bar']:.2f} bar): "
        f"{c['required_thickness_mm']:.2f} mm required, {t:.2f} mm given."
        for a, c in durum.items() if not c['meets_target']]
    # Yanıtın iki yarı-statik durumu ``load_cases``tedir (3.0.7 sözleşmesi);
    # ampirik koç üçüncü denetim olarak ayrı durur, hükme girer.
    koc = durum.pop('start_ram', None)
    V = plate_volume_mm3(k)
    p_m = k['gallery_load_Pa'] / 1e5
    out = {
        'status': 'analyzed', 'material': ad,
        'material_key': k['material_key'],
        'material_field': k['material'].get('field'),
        'model': model,
        'edge_condition': k['edge'],
        'edge_condition_basis': k['edge_text'],
        'peak_stress_radius_mm': k['peak_radius_mm'],
        'delta_P_bar': y['load_bar'],
        'plate_diameter_mm': k['bore_mm'],
        'yield_strength_MPa': y['yield_strength_MPa'],
        'ligament_efficiency': k['efficiency'],
        'ligament_basis': (
            'ASME PG-52 form (p - d) / p on the smallest ligament of the '
            'actual pattern, at '
            f"{k['efficiency_depth_mm'] or 0.0:.4g} mm from the hot face")
        if halka else 'solid plate around the central bore',
        'square_pitch_ligament_efficiency': k['square_pitch_efficiency'],
        'n_holes': sum(h['n'] for h in halka) or (
            1 if k['opening_mm'] else 0),
        'hole_diameter_mm': max(h['d_mm'] for h in halka)
        if halka else k['opening_mm'],
        'hole_pattern': {
            'rings': [{a: h[a] for a in ('circuit', 'n', 'd_mm', 'ring_r_mm',
                                         'phase_deg', 'incline_deg')}
                      for h in halka],
            'source': k['pattern_source'],
            'orifice_length_mm': max(k['layout']['bore_length_mm'].values())
            if halka and 'bore_length_mm' in k['layout'] else None,
            'counterbored': bool(k['counterbored']),
            'counterbore_ratio': COUNTERBORE_RATIO
            if k['counterbored'] else None},
        'centre_opening_mm': k['opening_mm'] or None,
        'centre_opening_reason': k['opening_reason'],
        'plate_coefficient': k['coefficient'],
        'fuel_gallery_layer_mm': katman or None,
        'required_safety_factor': y['target'],
        # Vana açılış koçu yönetiyorsa ölçüt motorun hedefi değil, akmamaktır.
        'required_safety_factor_source': (
            'start_ram_yield'
            if LOAD_CASE_NAMES[k['governing']] == 'start_ram'
            else 'motor_design_target'),
        'required_safety_factor_field': k['sf_field'],
        'required_thickness_mm': max(
            c['required_mm'] for c in k['cases'].values()) + katman,
        'geometry_floor_mm': k['geometry_floor_mm'] or None,
        'plate_thickness_mm': t,
        'plate_thickness_source': (PLATE_SOURCE_USER if k['user']
                                   else PLATE_SOURCE_SIZED),
        'plate_thickness_basis': (PLATE_USER_BASIS if k['user']
                                  else PLATE_THICKNESS_BASIS),
        'bending_stress_MPa': y['yield_strength_MPa'] / y['safety_factor']
        if y['safety_factor'] > 0.0 else None,
        'safety_factor': y['safety_factor'],
        'meets_target': bool(k['ok']),
        'load_cases': durum,
        'load_cases_basis': LOAD_CASES_BASIS,
        'start_ram_case': koc or {
            'status': 'not_evaluated',
            'reason': 'no supply pressure is published'},
        'governing_load_case': LOAD_CASE_NAMES[k['governing']],
        'injector_pressure_drop_bar': max(
            c['dp_bar'] for c in (ox, fuel) if c),
        'manifold_pressure_bar': p_m,
        'ambient_pressure_bar': AMBIENT_MIN_BAR,
        'plate_volume_mm3': V,
        'plate_mass_kg': V * 1e-9 * float(k['record']['density']),
        'plate_mass_basis': 'density x net plate volume (orifices, '
                            'counterbores, central opening and fuel '
                            'galleries removed; gallery covers included)',
        'chamber_volume_effect': chamber_volume_effect(body, k),
        'warnings': uyari}
    h = k['igniter_hole']
    if h is not None:
        d = h['design'] or {}
        out['igniter_hole'] = {
            'diameter_mm': h['diameter_mm'], 'mount': h['mount'],
            'keep_out_diameter_mm': h['keep_out_mm'],
            'thread': (f"M{h['diameter_mm']:g}x1.5"
                       if h['mount'] == 'threaded_plug' else None),
            'basket_outer_diameter_mm': d.get('basket_od_mm'),
            'reason': h['reason'],
            'basis': 'igniter on the injector plate axis; the plug carries '
                     'the pressure over the hole and loads the plate at the '
                     'hole edge'}
    elif body.motor_type == 'hybrid' and k['element_type'] == 'pintle':
        out['igniter_hole'] = {
            'status': 'not_evaluated', 'diameter_mm': None,
            'reason': 'the pintle occupies the plate axis; an igniter needs '
                      'an off-axis position, which has no input yet'}
    if k['edge'] == 'clamped':
        out['simply_supported_edge'] = _free_edge(k)
    if k['gallery_missing'] is not None:
        out['fuel_gallery'] = {
            'status': 'not_evaluated', 'reason': k['gallery_missing'].reason,
            'missing_fields': list(k['gallery_missing'].fields)}
    from hrma.analysis.part_injector_film import publish
    return publish(body, k, out)


def _free_edge(k):
    """Ankastre kabul edilen plakanın kenarı dönebilseydi: aynı ette emniyet
    ve gereken et. Karar değil, kabulün etkisidir."""
    y, t = k['layout'], k['thickness_mm']
    K, r = free_edge_factor(
        k['opening_mm'] / k['bore_mm'], k['record']['poisson_ratio'],
        k['efficiency'], hole_belt(y['rings'], y.get('bore_axial_mm'), t)
        if y else None, k['bore_mm'] / 2.0,
        plug=k['igniter_hole'] is not None)
    oran = K * k['efficiency'] / k['coefficient']
    emniyet = {LOAD_CASE_NAMES[a]: c['safety_factor'] / oran
               for a, c in k['cases'].items()}
    return {
        'peak_stress_radius_mm': r,
        'required_thickness_mm': k['layer_mm'] + math.sqrt(oran) * max(
            c['required_mm'] for c in k['cases'].values()),
        'safety_factors': emniyet,
        'meets_target': all(
            emniyet[LOAD_CASE_NAMES[a]] >= c['target'] * (1.0 - 1e-9)
            for a, c in k['cases'].items()),
        'basis': 'the same plate with an edge that is free to rotate (Roark '
                 'Table 11.2 case 10a): the size of the clamped-rim '
                 'assumption, not the check that sizes the plate'}


def _published_check(ps, pid, k):
    """Yayımlanan plaka eti gerçek desene yetiyor mu? (Yayımlanan hesap
    eşdeğer kare adım kullanır ve galeri katmanını bilmez.)"""
    v, yol = ps.b.num('injector_plate_structural.plate_thickness_mm',
                      'injector_plate_structural.required_thickness_mm')
    if v is None or k['user']:
        return
    gerek = max(c['required_mm'] for c in k['cases'].values()) + k['layer_mm']
    ps.check(f'{pid}_published_thickness', v >= gerek, published_mm=v,
             field=yol, required_mm=gerek, drawn_mm=k['thickness_mm'],
             reason='the published plate is sized with the equivalent square '
                    'pitch and without a fuel gallery layer; the drawn plate '
                    'carries the real pattern')


def _cit(k):
    from hrma.analysis.part_manifold import CITATIONS
    return CITATIONS[k]


def size_parts(motor_data, motor_type, context=None):
    """L01 (sıvı) ya da H03 (hibrit)."""
    ps = PartSet(Body(motor_data, motor_type, context),
                 'hrma.analysis.part_injector_plate')
    pid = {'hybrid': 'H03', 'liquid': 'L01'}.get(ps.b.motor_type)
    if pid and run_part(ps, pid, lambda: plate_part(ps, pid)) is None \
            and pid == 'L01':
        from hrma.analysis.part_injector_film import plate_not_drawn
        plate_not_drawn(ps)
    return ps.result()

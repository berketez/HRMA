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

* **Eğilme:** ankastre dairesel plaka (Roark 11.2/10b); formül kopyalanmaz,
  ``injector_plate_structural`` eşdeğer yükle (``q k / (0,75 eta)``) çağrılır.
  Eksende ağız varsa (torç borusu, pintle) ``k`` serbest iç kenarlı halka plaka
  denkleminden gelir (``annular_plate_coefficient``).
* **Yük durumları** (3.0.7'nin iki durumu + koç): çalışma ``dP_inj`` sıcak
  yüzde; marş/kesme ``P_m`` boş kamaraya karşı soğukta; hidrolik koç akmaya.
* **Orifis boyu** en az 4 d (SP-8089 s. 85); plaka daha kalınsa arkadan havşa.
* **Sıvıda geometrik taban:** orifis + iki itici arası ana metal (2,54 mm, iki
  kez) + yakıt besleme deliği plakanın içine sığar.

Desen önceliği: ``context``teki plakanın ``geometry.holes`` kayıtları (çizimi
yapan kartın deseni) varsa ONUN verimi hesaplanır; yoksa buradaki yerleşim.
"""

import math

from hrma.analysis.part_manifold import (
    INTERPROPELLANT_METAL_MM, LOAD_CITES, ROOM_TEMPERATURE_K,
    START_RAM_MIN_YIELD_SF, Body, Missing, PartSet,
    circuit, head_material, manifold_loads, per_body, run_part,
    safety_target, standard_series, strength)

__all__ = ['size_parts', 'design_plate', 'element_layout',
           'pattern_efficiency', 'annular_plate_coefficient']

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
def annular_plate_coefficient(beta, nu, samples=400):
    """``k``: ``sigma_max = k q a² / t²``; dış kenar ankastre, iç kenar serbest.

    ``D (1/r (r phi)')' = q (r² - b²)/(2 r)`` denkleminin kapalı çözümü;
    ``phi(a) = 0``, ``M_r(b) = 0``. ``beta = b/a = 0`` -> 0,75 (Roark 10b);
    ``beta -> 0+`` -> ``0,75 (1 + nu)`` (küçük delikte eğilmenin iki katı).
    """
    if beta <= 0.0:
        return 0.75
    B2, lb = beta ** 2, math.log(beta)

    def g(r):
        lr = math.log(r)
        return (r ** 4 / 16.0 - B2 / 2.0 * (r * r / 2.0 * lr - r * r / 4.0),
                r ** 3 / 4.0 - B2 / 2.0 * r * lr)
    # g_tam = g + C1 r²/2 + C2; g' = g' + C1 r.
    ga, _ga1 = g(1.0)
    gb = beta ** 4 / 16.0 - B2 / 2.0 * (B2 / 2.0 * lb - B2 / 4.0)
    gb1 = beta ** 3 / 4.0 - B2 / 2.0 * beta * lb
    # M_r(b) = g'/b - (1 - nu) g/b² = 0
    u = 1.0 - nu
    a11, a12, s1 = 0.5, 1.0, -ga
    a21 = 1.0 - u / 2.0
    a22 = -u / B2
    s2 = -(gb1 / beta - u * gb / B2)
    det = a11 * a22 - a12 * a21
    C1 = (s1 * a22 - a12 * s2) / det
    C2 = (a11 * s2 - a21 * s1) / det
    en = 0.0
    for i in range(samples + 1):
        r = beta + (1.0 - beta) * i / samples
        gr, g1 = g(r)
        G, G1 = gr + C1 * r * r / 2.0 + C2, g1 + C1 * r
        en = max(en, abs(G1 / r - u * G / r ** 2),
                 abs(nu * G1 / r + u * G / r ** 2))
    return 6.0 * en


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


def element_layout(members, counts, spacing, radius, r_inner):
    """Elemanları halkalara dağıtır; en büyük bağ verimli deseni seçer.

    Halka yarıçapları eşit alanlıdır: ``r_k² = r_i² + (k - 1/2)/K
    (R_a² - r_i²)``. En dış orifis ile cidar arası en az bir eleman aralığı
    (B1 §3.1). İki eleman türü varsa halkalar dönüşümlüdür. Döner ``None``
    ya da ``{'rings','efficiency','depth_mm','ring_count','active_radius'}``.
    """
    d_max = max(m[3] for t in members for m in t)
    boy = {d: ORIFICE_MIN_L_OVER_D * d for t in members for *_x, d in t}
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
    """Eksendeki ağız çapı [mm] ve neden (torç borusu / pintle)."""
    from hrma.analysis.part_igniter import torch_port
    if body.motor_type != 'liquid':
        return 0.0, None
    try:
        return torch_port(body)['outer_diameter_mm'], 'igniter tube'
    except Missing:
        return 0.0, None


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
    verilen = context_pattern(body, pid)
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
    k = annular_plate_coefficient(d_ag / D, nu)

    def denetle(t):
        """``t`` kalınlığında verim ve yük durumları."""
        if eta_sabit is not None:
            eta, z = eta_sabit, (desen or {}).get('depth_mm')
        else:
            eta, z = pattern_efficiency(desen['rings'], None, through_mm=t)
        if eta <= INJECTOR_PLATE_MIN_LIGAMENT:
            return eta, z, None
        return eta, z, {ad: dict(
            load_bar=q / 1e5, yield_strength_MPa=s / 1e6, target=h,
            temperature_K=T, required_mm=_required_mm(q, R, k, eta, s, h))
            for ad, (q, s, h, T) in durum.items()}
    kul, kul_y = body.num('injector_design.plate_thickness_mm')
    kod, _y = body.text('injector_design.plate_thickness_source')
    kullanici = kul is not None and body.ma._kullanici_mi(kod)
    d_b = _feed_passage(body)
    taban = 0.0
    # Galeri katmanı (kanallar, geçitler, kapatma halkaları) eğilme etine
    # sayılmaz: gereken plaka eti onun ALTINDAKİ dolu bölümdür.
    galeri = desen if desen and 'grooves' in desen else None
    katman = galeri['layer_mm'] if galeri else 0.0
    if galeri:
        taban = desen['bore_axial_mm'] + katman + INTERPROPELLANT_METAL_MM
    elif fuel and desen and 'bore_axial_mm' in desen and d_b:
        taban = desen['bore_axial_mm'] + d_b + 2.0 * INTERPROPELLANT_METAL_MM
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
    for v in y.values():
        v['safety_factor'] = v['target'] * (
            max(t - katman, 0.0) / v['required_mm']) ** 2
        v['ok'] = v['safety_factor'] >= v['target'] * (1 - 1e-9)
    yon = min(y, key=lambda a: y[a]['safety_factor'] / y[a]['target'])
    n = sum(h['n'] for h in desen['rings']) if desen else 0
    kare = (1.0 - max(h['d_mm'] for h in desen['rings'])
            / math.sqrt(math.pi * R ** 2 / n)) if n else None
    havsa = desen is not None and 'bore_length_mm' in desen and \
        t > desen['bore_axial_mm'] * (1 + 1e-9)
    return {'pid': pid, 'bore_mm': D, 'bore_key': Dk, 'thickness_mm': t,
            'user': kullanici, 'user_field': kul_y, 'cases': y,
            'governing': yon, 'efficiency': eta, 'efficiency_depth_mm': z,
            'square_pitch_efficiency': kare, 'coefficient': k,
            'opening_mm': d_ag, 'opening_reason': ag_neden, 'layout': desen,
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
    y = design_gallery(
        body, uye[0], sayilar[0], R - aralik - dis, R, r_i, z,
        COUNTERBORE_RATIO, fuel, pencere,
        manifold_loads(body, 'fuel')['steady_Pa'],
        strength(kayit, ROOM_TEMPERATURE_K)[0] / sf)
    eta, derin = pattern_efficiency(y['rings'], z)
    # Galeri uğruna eleman yığılmaz: desen, galerisiz en iyi yerleşimin bağ
    # veriminden belirgin zayıfsa galeri bu yüze sığmıyor demektir.
    serbest = element_layout(uye, sayilar, aralik, R, r_i)
    if serbest is not None and eta < GALLERY_MIN_EFFICIENCY_SHARE \
            * serbest['efficiency']:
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
    dims = {'thickness_mm': et,
            'outer_diameter_mm': ps.field(
                k['bore_mm'], k['bore_key']['field'],
                raw=k['bore_key']['raw'], unit=k['bore_key']['unit'])}
    if k['opening_mm']:
        dims['centre_opening_mm'] = ps.calc(
            k['opening_mm'], 'design_plate', 'sp125_asi',
            f"central opening for the {k['opening_reason']}")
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
                for h in pg.passage_holes(k['gallery'])]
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
    et_yuz = [(), ('HOT_GAS', 'INNER_PRESSURE'),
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
                     'H01' if pid == 'H03' else 'L05', 'note': 'the plate '
                     'model assumes a clamped rim: the joint (flange or '
                     'weld) must provide it'}],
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
    if pid:
        run_part(ps, pid, lambda: plate_part(ps, pid))
    return ps.result()

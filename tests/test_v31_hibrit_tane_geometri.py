"""V310 HİBRİT-TANE: port kesitleri (``hybrid_port_geometry``).

Ölçütler: ``docs/scofield/raw/OH/V310/hibrit-tane/kabul_olcutleri.md`` G1-G8.
Beklenen değerler burada elle türetilmiş bağımsız ifadelerdir; modülün kendi
Steiner dalı ya da kesişim çekirdeği beklenti üretmez.
"""

import math

import numpy as np
import pytest

from hrma.analysis import hybrid_port_geometry as hpg

MM = 1e-3
PI = math.pi


def ornekler():
    return {
        'tek': hpg.single_circular(40 * MM, 100 * MM),
        'halka4': hpg.circular_ring(4, 30 * MM, 30 * MM, 110 * MM),
        'merkez6': hpg.circular_ring(6, 20 * MM, 35 * MM, 110 * MM, 16 * MM),
        'vagon6m': hpg.wagon_wheel(6, 50 * MM, 12 * MM, 20 * MM, 3 * MM,
                                   120 * MM, 16 * MM),
        'vagon8': hpg.wagon_wheel(8, 50 * MM, 12 * MM, 8 * MM, 3 * MM,
                                  120 * MM),
        'yildiz6': hpg.star(6, 35 * MM, 15 * MM, 2 * MM, 100 * MM),
        'yildiz5s': hpg.star(5, 35 * MM, 15 * MM, 0.0, 100 * MM),
        'ciftd': hpg.double_d(40 * MM, 20 * MM, 3 * MM, 100 * MM),
    }


# --------------------------------------------------------------- G1 daire
def test_circle_closed_form_and_kernel():
    ps = hpg.single_circular(40 * MM, 100 * MM)
    p = ps.ports[0]
    for w in (0.0, 1 * MM, 12.5 * MM, 29.9 * MM):
        r = 20 * MM + w
        assert p.perimeter_m(w) == pytest.approx(2 * PI * r, rel=1e-12)
        assert p.area_m2(w) == pytest.approx(PI * r * r, rel=1e-12)
        assert p.hydraulic_diameter_m(w) == pytest.approx(2 * r, rel=1e-12)
        s = ps.state(w)     # genel çekirdek
        assert s.burning_perimeter_m == pytest.approx(2 * PI * r, rel=1e-9)
        assert s.void_area_m2 == pytest.approx(PI * r * r, rel=1e-9)
    assert p.web_max_m == pytest.approx(30 * MM, rel=1e-12)


def test_two_overlapping_circles_lens():
    """Birleşmiş iki daire: çevre ve alan mercek formülünden."""
    ps = hpg.circular_ring(2, 20 * MM, 15 * MM, 90 * MM)
    r, d = 17 * MM, 30 * MM            # w = 7 mm, merkezler arası 30 mm
    a = math.acos(d / (2 * r))
    s = ps.state(7 * MM)
    assert s.port_regions == 1
    assert s.burning_perimeter_m == pytest.approx(4 * r * (PI - a), rel=1e-9)
    lens = 2 * (r * r * a - 0.5 * d * math.sqrt(r * r - d * d / 4))
    assert s.void_area_m2 == pytest.approx(2 * PI * r * r - lens, rel=1e-9)


# ------------------------------------------------ G2 bağımsız analitik ifade
def vagon_dilimi(n, Ro, t, Ri, f, w):
    """Yuvarlak köşeli dilim (iç yaylı) alan ve çevresi: iki halka diliminin
    doğrudan toplamı. ``w`` ofseti: Ro+w, Ri-w, t-2w, f+w."""
    Ro, Ri, t, f = Ro + w, Ri - w, t - 2 * w, f + w
    h, H = t / 2, t / 2 + f
    g = PI / n
    # Köşe daire merkezleri: kol ekseninden H, merkezden Ro-f ve Ri+f.
    dis, ic = math.asin(H / (Ro - f)), math.asin(H / (Ri + f))
    cevre = 2 * (Ro * (g - dis) + Ri * (g - ic))
    duz = math.sqrt((Ro - f) ** 2 - H * H) - math.sqrt((Ri + f) ** 2 - H * H)
    cevre += 2 * duz
    # Köşe yayları: kol yüzünün dikine göre dönüşler.
    cevre += 2 * f * ((PI / 2 + dis) + (PI / 2 - ic))

    # Alan: kol eksenine paralel şeritlerin tersi; sayısal integral (r).
    def genislik(r):
        """r yarıçapında dilimin yarım açısı."""
        ust, alt = Ro - f, Ri + f
        # kol yüzü y = h; köşe daireleri (sqrt(R²-H²), H) merkezli, f.
        def daire_acisi(R):
            cx = math.sqrt(R * R - H * H)
            D = math.hypot(cx, H)
            c = (r * r + D * D - f * f) / (2 * r * D)
            return math.atan2(H, cx) - math.acos(max(-1.0, min(1.0, c)))
        teget_ust = math.hypot(math.sqrt(ust ** 2 - H * H), h)
        teget_alt = math.hypot(math.sqrt(alt ** 2 - H * H), h)
        if r > teget_ust:
            a = daire_acisi(ust)
        elif r < teget_alt:
            a = daire_acisi(alt)
        else:
            a = math.asin(h / r)
        return g - a
    from scipy.integrate import quad
    kirik = [math.hypot(math.sqrt(R * R - H * H), h)
             for R in (Ri + f, Ro - f)]
    alan = 0.0
    for a, b in zip([Ri] + kirik, kirik + [Ro]):
        # Uçlarda karekök tekilliği: r = a + (b-a)·sin²(u) dönüşümü.
        alan += quad(lambda u, a=a, b=b: 2 * genislik(
            a + (b - a) * math.sin(u) ** 2) * (
                a + (b - a) * math.sin(u) ** 2) * (b - a) * math.sin(2 * u),
            0, PI / 2, epsabs=1e-16, epsrel=1e-12, limit=200)[0]
    return cevre, alan


@pytest.mark.parametrize('w_mm', [0.0, 1.0, 3.0, 5.9])
def test_wagon_slice_matches_hand_formula(w_mm):
    ps = ornekler()['vagon6m']
    P, A = vagon_dilimi(6, 50 * MM, 12 * MM, 20 * MM, 3 * MM, w_mm * MM)
    p = ps.port('slice')
    assert p.perimeter_m(w_mm * MM) == pytest.approx(P, rel=1e-9)
    assert p.area_m2(w_mm * MM) == pytest.approx(A, rel=1e-9)
    s = ps.state(w_mm * MM)
    rc = (8 + w_mm) * MM
    assert s.burning_perimeter_m == pytest.approx(6 * P + 2 * PI * rc,
                                                  rel=1e-9)
    assert s.void_area_m2 == pytest.approx(6 * A + PI * rc ** 2, rel=1e-9)
    assert s.port_regions == 7


def yildiz(n, tip, rv, f, w):
    """Yıldız: vadi kırpması kapanmadan önceki kapalı ifade.

    2n eşit üçgen + 2n kenar şeridi + n uç dilimi - vadide 2n örtüşme."""
    d = f + w
    g = PI / n
    dx, dy = tip * math.cos(g) - rv, tip * math.sin(g)   # vadi ekseninde
    L = math.hypot(dx, dy)
    yarim = math.atan2(dy, dx)           # kenar ile vadi ekseni arası açı
    # Yakıt köşesi (vadi) kenarı d/tan(yarim) kadar kısaltır.
    kirp = d / math.tan(yarim)
    assert kirp < L
    uc = 2 * (PI / 2 - (yarim - g))      # uç dönüş açısı = pi - tepe açısı
    cevre = 2 * n * (L - kirp) + n * d * uc
    alan = (n * tip * rv * math.sin(g) + 2 * n * (L * d - 0.5 * d * kirp)
            + 0.5 * n * uc * d * d)
    return cevre, alan


@pytest.mark.parametrize('w_mm', [0.0, 2.0, 8.0, 14.0])
@pytest.mark.parametrize('fillet_mm', [0.0, 2.0])
def test_star_matches_hand_formula(w_mm, fillet_mm):
    from scipy.optimize import brentq
    n, Rt, Rv, f = 6, 35 * MM, 15 * MM, fillet_mm * MM
    ps = hpg.star(n, Rt, Rv, f, 100 * MM)
    tip = Rt - f

    def vadi(r):
        dx = tip * math.cos(PI / n) - r
        return r + f * math.hypot(dx, tip * math.sin(PI / n)) / (
            tip * math.sin(PI / n)) - Rv
    rv = brentq(vadi, 1e-6, Rv, xtol=1e-16) if f else Rv
    P, A = yildiz(n, tip, rv, f, w_mm * MM)
    p = ps.ports[0]
    assert p.perimeter_m(w_mm * MM) == pytest.approx(P, rel=1e-9)
    assert p.area_m2(w_mm * MM) == pytest.approx(A, rel=1e-9)
    # En dıştaki ve en içteki nokta istenen yarıçaplarda.
    r = [abs(complex(*q)) for q in p.polygons_m(0.0)[0]]
    assert max(r) == pytest.approx(Rt, rel=1e-3)
    assert min(r) == pytest.approx(Rv, rel=1e-9)


@pytest.mark.parametrize('w_mm', [0.0, 4.0, 9.9])
def test_double_d_matches_hand_formula(w_mm):
    Ro, h, f = (40 + w_mm) * MM, (10 - w_mm) * MM, (3 + w_mm) * MM
    H, R1 = h + f, Ro - f
    a = math.acos(H / R1)                # köşe merkezinin açısı
    P = 2 * R1 * math.sin(a) + 2 * Ro * a + 2 * f * (PI - a)
    # Kiriş kesimi + üç şerit: (R1 dilimi - üçgen) ⊕ f
    c = 2 * R1 * math.sin(a)
    A0 = R1 * R1 * a - 0.5 * c * H
    A = A0 + (c + 2 * R1 * a) * f + PI * f * f
    p = ornekler()['ciftd'].ports[0]
    assert p.perimeter_m(w_mm * MM) == pytest.approx(P, rel=1e-9)
    assert p.area_m2(w_mm * MM) == pytest.approx(A, rel=1e-9)


# --------------------------------------------------- G3 ikinci yol: shapely
@pytest.mark.parametrize('ad', ['vagon6m', 'yildiz6', 'ciftd', 'merkez6'])
@pytest.mark.parametrize('oran', [0.6, 1.3])
def test_shapely_offset_converges_second_order(ad, oran):
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    ps = ornekler()[ad]
    w = oran * ps.ports[0].web_max_m
    s = ps.state(w)
    hata = []
    for q in (16, 32, 64, 128):
        parca = []
        for p in ps.ports:
            for core in p.cores:
                d = p.rho + w
                if core.pieces:
                    nok = hpg._discretize(core.pieces, PI / 2 / q)
                    g = Polygon([(z.real, z.imag) for z in nok])
                else:
                    g = Point(core.vertices[0].real, core.vertices[0].imag)
                parca.append(g.buffer(d, quad_segs=q))
        disk = Point(0, 0).buffer(ps.outer_radius_m, quad_segs=2048)
        hata.append(abs(unary_union(parca).intersection(disk).area
                        / s.void_area_m2 - 1.0))
    assert hata[-1] <= 1e-4
    mertebe = [math.log2(a / b) for a, b in zip(hata, hata[1:])]
    assert all(1.8 <= m <= 2.2 for m in mertebe), (hata, mertebe)


# ---------------------------------------------------- G4 türev = çevre
@pytest.mark.parametrize('ad', sorted(ornekler()))
@pytest.mark.parametrize('oran', [0.3, 0.9, 1.15, 1.45, 1.9])
def test_area_derivative_is_perimeter(ad, oran):
    ps = ornekler()[ad]
    w, h = oran * ps.ports[0].web_max_m, 1e-7
    s = ps.state(w)
    turev = (ps.state(w + h).void_area_m2
             - ps.state(w - h).void_area_m2) / (2 * h)
    assert turev == pytest.approx(s.burning_perimeter_m, rel=1e-4,
                                  abs=1e-9)
    assert s.fuel_area_m2 + s.void_area_m2 == pytest.approx(
        PI * ps.outer_radius_m ** 2, rel=1e-12)


# ---------------------------------------------------- G5 birleşme anı
def birlesme(ps, lo, hi):
    n0 = ps.state(lo).port_regions
    for _ in range(60):
        m = 0.5 * (lo + hi)
        if ps.state(m).port_regions == n0:
            lo = m
        else:
            hi = m
    return 0.5 * (lo + hi)


@pytest.mark.parametrize('ad, beklenen_mm', [
    ('halka4', 30 * math.sin(PI / 4) - 15), ('vagon8', 6.0),
    ('ciftd', 10.0)])
def test_merge_web_is_half_the_gap(ad, beklenen_mm):
    ps = ornekler()[ad]
    w = birlesme(ps, 0.5 * beklenen_mm * MM, 1.2 * beklenen_mm * MM)
    assert w == pytest.approx(beklenen_mm * MM, rel=1e-6)
    assert ps.ports[0].web_max_m <= beklenen_mm * MM * (1 + 1e-12)


def test_wall_breakthrough_web():
    ps = ornekler()['yildiz6']
    assert ps.state(14.999 * MM).wall_perimeter_m == 0.0
    assert ps.state(15.001 * MM).wall_perimeter_m > 0.0
    assert ps.ports[0].web_max_m == pytest.approx(15 * MM, rel=1e-12)


# ---------------------------------------------------- G6 kalan yakıt
def test_residual_tangent_circles():
    """Teğet son portlar (dış cidara da teğet): kalan = πR² - nπr²."""
    n, r0, w = 5, 10 * MM, 8 * MM
    rf = r0 + w
    Rp = rf / math.sin(PI / n)
    ps = hpg.circular_ring(n, 2 * r0, Rp, 2 * (Rp + rf))
    beklenen = PI * (Rp + rf) ** 2 - n * PI * rf ** 2
    assert ps.ports[0].web_max_m == pytest.approx(w, rel=1e-9)
    assert ps.residual_area_m2() == pytest.approx(beklenen, rel=1e-9)


def test_residual_star():
    ps = ornekler()['yildiz5s']
    _P, A = yildiz(5, 35 * MM, 15 * MM, 0.0, 15 * MM)
    assert ps.residual_area_m2() == pytest.approx(
        PI * (50 * MM) ** 2 - A, rel=1e-9)


# ---------------------------------------------------- G7 Sutton örneği
def test_sutton_seven_circular_ports_sliver():
    """Sutton & Biblarz 9. baskı s. 609-610 (Şekil 16-9a): Ri = 14,32 in,
    yanma mesafesi 10,68 in, tane 150 in; kalan yakıt "about 30%"."""
    inc = 0.0254
    ps = hpg.circular_ring(6, 28.64 * inc, 50 * inc, 150 * inc, 28.64 * inc)
    assert all(p.web_max_m == pytest.approx(10.68 * inc, rel=1e-9)
               for p in ps.ports)
    assert 0.28 <= ps.sliver_fraction() <= 0.32


# ---------------------------------------------------- helisel port
def test_helical_section_area_and_surface():
    ps = hpg.helical(30 * MM, 12 * MM, 150 * MM, 100 * MM)
    p = ps.ports[0]
    k = 150 * MM / (2 * PI)
    sigma = math.sqrt(1 + (12 * MM / k) ** 2)
    for w in (0.0, 5 * MM):
        nok = np.array([complex(*q) for q in p.polygons_m(w)[0]])
        alan = 0.5 * abs(np.sum((np.conj(nok) * np.roll(nok, -1)).imag))
        # Eksene dik kesit (Weyl boru formülü) nokta sayısıyla yakınsar.
        assert alan == pytest.approx(PI * (15 * MM + w) ** 2 * sigma,
                                     rel=2e-4)
        assert p.void_area_m2(w) == pytest.approx(
            PI * (15 * MM + w) ** 2 * sigma, rel=1e-12)
        assert p.perimeter_m(w) == pytest.approx(
            2 * PI * (15 * MM + w) * sigma, rel=1e-12)
        assert p.hydraulic_diameter_m(w) == pytest.approx(
            2 * (15 * MM + w), rel=1e-12)
    h = 1e-7
    assert (p.void_area_m2(3 * MM + h) - p.void_area_m2(3 * MM - h)) / (
        2 * h) == pytest.approx(p.perimeter_m(3 * MM), rel=1e-6)


def test_helical_strand_distance():
    """Sık sarımda komşu tur uzaklığı ≈ adım·cos(yükseliş açısı)."""
    R, P = 60 * MM, 20 * MM
    p = hpg.HelicalPort('h', 2 * MM, R, P, 1)
    c = 1 / math.sqrt(1 + (P / (2 * PI * R)) ** 2)
    assert p.strand_distance_m() == pytest.approx(P * c, rel=5e-3)
    # Uzun adımda aynı kolun yaklaşması yoktur.
    assert math.isinf(hpg.HelicalPort('h', 2 * MM, 5 * MM, 200 * MM,
                                      1).strand_distance_m())
    # İki kol karşılıklı: uzaklık 2R'yi geçemez.
    d = hpg.HelicalPort('h', 2 * MM, 20 * MM, 1.0, 2).strand_distance_m()
    assert 0.99 * 40 * MM <= d <= 40 * MM


def test_helical_after_breakthrough_is_refused():
    ps = hpg.helical(30 * MM, 12 * MM, 150 * MM, 100 * MM)
    with pytest.raises(hpg.PortGeometryError) as e:
        ps.state(24 * MM)
    assert e.value.code == 'helical_merge_not_modelled'


# ---------------------------------------------------- ret ve beyan
@pytest.mark.parametrize('kur, kod', [
    (lambda: hpg.single_circular(0.0, 0.1), 'dimension_not_positive'),
    (lambda: hpg.single_circular(float('nan'), 0.1),
     'dimension_not_positive'),
    (lambda: hpg.single_circular(0.1, 0.1), 'port_outside_grain'),
    (lambda: hpg.circular_ring(4, 0.05, 0.03, 0.2), 'ports_overlap'),
    (lambda: hpg.circular_ring(2.5, 0.05, 0.03, 0.2), 'count_invalid'),
    (lambda: hpg.wagon_wheel(6, 0.02, 0.04, 0.005, 0.0, 0.1),
     'slice_vanishes'),
    (lambda: hpg.star(6, 0.03, 0.029, 0.0, 0.1), 'star_not_reentrant'),
    (lambda: hpg.helical(0.03, 0.02, 0.01, 0.2), 'ports_overlap'),
    (lambda: hpg.helical(0.03, 0.012, 0.036, 0.2), 'helix_too_tight'),
])
def test_invalid_geometry_is_named(kur, kod):
    with pytest.raises(hpg.PortGeometryError) as e:
        kur()
    assert e.value.code == kod


def test_port_refuses_web_beyond_limit():
    p = ornekler()['halka4'].ports[0]
    with pytest.raises(hpg.PortGeometryError) as e:
        p.area_m2(1.01 * p.web_max_m)
    assert e.value.code == 'web_exceeded'


def test_detached_fuel_island():
    """Merkezsiz vagonda kollar tükenince göbek dış cidardan kopar."""
    ps = ornekler()['vagon8']
    assert ps.state(5.9 * MM).detached_fuel_areas_m2 == []
    ada = ps.state(6.1 * MM).detached_fuel_areas_m2
    assert len(ada) == 1 and ada[0] > 0.0
    assert hpg.WEB_STRENGTH_STATUS == 'not_evaluated'


def test_polygons_count_and_area():
    for ps in ornekler().values():
        for p in ps.ports:
            halkalar = p.polygons_m(0.0)
            assert len(halkalar) == p.count
            for h in halkalar:
                z = np.array([complex(*q) for q in h])
                a = 0.5 * np.sum((np.conj(z) * np.roll(z, -1)).imag)
                assert a == pytest.approx(p.area_m2(0.0), rel=1e-3)


def test_array_argument_matches_scalar():
    """Yürüyüş modeli ``w`` dizisi verir (boyuna hücreler)."""
    for ps in list(ornekler().values()) + [
            hpg.helical(30 * MM, 12 * MM, 150 * MM, 100 * MM)]:
        for p in ps.ports:
            w = np.linspace(0.0, p.web_max_m, 5)
            for f in (p.perimeter_m, p.area_m2, p.hydraulic_diameter_m,
                      p.void_area_m2):
                assert np.shape(f(w)) == (5,)
                assert f(w) == pytest.approx([f(float(x)) for x in w],
                                             rel=1e-13)
            with pytest.raises(hpg.PortGeometryError):
                p.area_m2(np.array([0.0, 1.1 * p.web_max_m]))


def test_max_fuel_depth():
    """En uzak yakıt noktası: dairede cidar, 4'lü halkada merkez."""
    assert ornekler()['tek'].max_fuel_depth_m() == pytest.approx(30 * MM)
    # Çift D: cidarda, web ekseninin ucu (0, Rg) ile köşe yayı merkezi arası.
    H, R1 = 13 * MM, 37 * MM
    beklenen = math.hypot(H, 50 * MM - math.sqrt(R1 ** 2 - H ** 2)) - 3 * MM
    assert ornekler()['ciftd'].max_fuel_depth_m() == pytest.approx(
        beklenen, rel=1e-9)


def rastgele(rng):
    """Rastgele şekil isteği (boyutlar R ile ölçekli)."""
    R = 10 ** rng.uniform(-2.0, 0.5)

    def a(lo, hi):
        return float(rng.uniform(lo, hi)) * R
    tur = int(rng.integers(4))
    n = int(rng.integers(3, 13))
    orta = a(0.02, 0.4) if rng.random() < 0.6 else 0.0
    f = a(0.0, 0.06) if rng.random() < 0.6 else 0.0
    if tur == 0:
        return hpg.circular_ring, (n, a(.05, .8), a(.1, .9), 2 * R, orta)
    if tur == 1:
        return hpg.wagon_wheel, (n, a(.3, .95), a(.02, .3), a(.02, .5), f,
                                 2 * R, orta)
    if tur == 2:
        return hpg.star, (n, a(.3, .95), a(.05, .8), f, 2 * R)
    return hpg.double_d, (a(.3, .95), a(.02, .5), f, 2 * R)


def test_random_shapes_are_consistent():
    """Kurulan her şekilde iki dal aynı sonucu verir, halkalar kapanır,
    türev = çevre. Kuruluş reddi yalnız ``PortGeometryError``."""
    rng = np.random.default_rng(20261222)
    kurulan = 0
    for _ in range(400):
        kur, arg = rastgele(rng)
        try:
            ps = kur(*arg)
        except hpg.PortGeometryError:
            continue
        kurulan += 1
        R, W = ps.outer_radius_m, ps.ports[0].web_max_m
        for oran in (0.0, 0.6, 1.0, float(rng.uniform(1.0, 2.5))):
            w = oran * W
            s = ps.state(w)
            if oran < 1.0:
                assert s.void_area_m2 == pytest.approx(sum(
                    p.count * p.free_area_m2(w) for p in ps.ports), rel=1e-9)
                assert s.burning_perimeter_m == pytest.approx(sum(
                    p.count * p.free_perimeter_m(w) for p in ps.ports),
                    rel=1e-9)
            if s.burning_perimeter_m > 0.0:
                assert sum(p.green for lp in s.loops for p in lp) == \
                    pytest.approx(s.void_area_m2, abs=1e-9 * R * R)
            if s.burning_perimeter_m > 1e-2 * R and oran not in (0.0, 1.0):
                h = 1e-6 * R
                turev = (ps.state(w + h).void_area_m2
                         - ps.state(w - h).void_area_m2) / (2 * h)
                assert turev == pytest.approx(s.burning_perimeter_m,
                                              rel=2e-3), (kur, arg, oran)
    assert kurulan > 200

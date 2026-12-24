"""V308 parça FLANS: hesap yöntemleri, bağımsız ikinci yollarla.

K1 kitap örneği (NASA SP-125 örnek 9-1/9-2), K2 ASME halka formülü, K3
Timoshenko plaka tablosu, K4 UG-34 ⟷ plaka, cıvatalar ⟷ ``bolted_joint``.
"""
import math

import numpy as np
import pytest

from hrma.analysis import part_flange_joint as pf
from hrma.analysis import part_mount as pm
from hrma.analysis import part_retention as pr
from hrma.analysis.bolted_joint import analyze_bolted_joint


# ---------------------------------------------------------------------------
# K1 — NASA SP-125 örnek 9-1 ve 9-2 (inç, lb, psi; s. 362-365)
# ---------------------------------------------------------------------------
def test_sp125_sample_calculation_9_1_and_9_2():
    f = pf.hh_bolt_load(1750.0, 8.0, 8.0, 8.6, 0.3, seat_stress=0.8 * 1750.0,
                        d3=8.5, end_load=2400.0)
    # Kitabın aritmetiği yuvarlak: s. 363 141 000, s. 364 140 400 lb yazar;
    # aynı denklem elle (351 858 + 9 600 + 36 285)/2,8 = 142 051 lb.
    assert f['W_b'] == pytest.approx(142051.0, rel=1e-4)
    assert f['W_b'] == pytest.approx(140400.0, rel=0.015)
    assert f['F2'] == pytest.approx(3347.0, rel=0.005)
    assert f['F4'] == pytest.approx(336.0, rel=0.005)
    m_t = pf.hh_ring_moment(f, 8.6, 9.0, 9.62, 8.0, 0.08, 8.0, 8.5)
    assert m_t == pytest.approx(1174.0, rel=0.01)
    assert pf.hh_ring_rotation(m_t, 8.6, 29.6e6, 0.0273) == pytest.approx(
        0.0268, rel=0.01)
    assert pf.hh_ring_stress(m_t, 8.6, 8.0, 0.98 - 0.37, 0.0273) == \
        pytest.approx(121200.0, rel=0.01)
    # Denk. 9-8: P_s = 2 d + T; 26 cıvata.
    assert math.ceil(math.pi * 9.0 / (2.0 * 0.312 + 0.48)) == 26


# ---------------------------------------------------------------------------
# K2 — ASME VIII-1 Ek 2 gevşek halka (Y çarpanı)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('k', [1.1, 1.2, 1.3, 1.5])
def test_ring_stress_against_asme_loose_ring(k):
    bore, t, moment = 100.0, 15.0, 1.0e6          # mm, mm, N mm (toplam)
    outer = k * bore
    y = (0.66845 + 5.7169 * k ** 2 * math.log10(k) / (k ** 2 - 1.0)) \
        / (k - 1.0)
    asme = y * moment / (t ** 2 * bore)
    d_c = 0.5 * (bore + outer)
    inertia = 0.5 * (outer - bore) * t ** 3 / 12.0
    ring = pf.hh_ring_stress(moment / (math.pi * d_c), d_c, bore, t / 2.0,
                             inertia)
    assert ring == pytest.approx(asme, rel=0.10)


# ---------------------------------------------------------------------------
# K3 — plaka çözücüsü
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('ratio, table_k', [
    (1.25, 1.10), (1.5, 1.26), (2.0, 1.48), (3.0, 1.88), (4.0, 2.17),
    (5.0, 2.34)])
def test_annular_plate_against_closed_form_and_table(ratio, table_k):
    """Dış kenar basit mesnet, iç kenarda toplam P: sigma = k P/h^2.

    Kapalı biçim (iç kenarda M_r = 0):
    ``M_t(b) = P/(4 pi) [2 (1+nu) a^2 ln(a/b)/(a^2-b^2) + (1-nu)]``.
    Timoshenko Tablo 3 değerleri iki basamaklıdır ve kapalı biçimden %3,1'e
    kadar ayrılır (a/b = 5: 2,34 ⟷ 2,415).
    """
    a, h, load, nu = 100.0, 5.0, 1.0e4, 0.3
    b = a / ratio
    got = pr.annular_plate(a, b, a, h, nu, line_load_n=load, load_r=b)
    k = 6.0 / (4.0 * math.pi) * (
        2.0 * (1.0 + nu) * a * a * math.log(a / b) / (a * a - b * b)
        + 1.0 - nu)
    assert got['stress_max_mpa'] * h ** 2 / load == pytest.approx(
        k, rel=1e-9)
    assert k == pytest.approx(table_k, rel=0.035)
    assert got['radius_of_max_mm'] == pytest.approx(b)


@pytest.mark.parametrize('nu', [0.25, 0.3, 0.33])
def test_solid_plate_under_uniform_pressure(nu):
    a, h, p = 80.0, 6.0, 4.0
    got = pr.annular_plate(a, 0.0, a, h, nu, pressure_mpa=p, pressure_r=a)
    assert got['stress_max_mpa'] == pytest.approx(
        3.0 * (3.0 + nu) * p * a ** 2 / (8.0 * h ** 2), rel=1e-9)


def test_solid_plate_with_central_pressure_patch():
    """Yük r <= c: M_merkez = (p c^2/16)[4 - (1-nu)(c/a)^2 + 4(1+nu) ln(a/c)]
    (Timoshenko, kısmi düzgün yük)."""
    a, c, h, p, nu = 100.0, 60.0, 8.0, 5.0, 0.3
    m = p * c ** 2 / 16.0 * (4.0 - (1.0 - nu) * (c / a) ** 2
                             + 4.0 * (1.0 + nu) * math.log(a / c))
    got = pr.annular_plate(a, 0.0, a, h, nu, pressure_mpa=p, pressure_r=c)
    assert got['stress_max_mpa'] == pytest.approx(6.0 * m / h ** 2, rel=1e-9)


# ---------------------------------------------------------------------------
# K4 — cıvata momentli UG-34 ⟷ plaka
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('d, d_bc, d_o', [
    (117.5, 156.0, 192.0), (147.3, 175.0, 211.0), (60.0, 80.0, 100.0)])
def test_ug34_with_bolt_moment_against_plate(d, d_bc, d_o):
    p, s = 6.0, 80.0
    w = p * math.pi / 4.0 * d ** 2
    t = pf.ug34_thickness(d, p, s, w, 0.5 * (d_bc - d))
    plate = pr.annular_plate(d_o / 2.0, 0.0, d_bc / 2.0, t, 0.3,
                             pressure_mpa=p, pressure_r=d / 2.0)
    # UG-34 elastik plakadan %12-19 muhafazakâr (0,81-0,88); üst sınır
    # emniyet tarafıdır: kapak hiçbir zaman ince çıkmaz.
    assert 0.80 <= plate['stress_max_mpa'] / s <= 1.0
    # Moment terimi kapağı daima kalınlaştırır.
    assert t > pf.ug34_thickness(d, p, s)


# ---------------------------------------------------------------------------
# Boru-flanş geçişi: kabuk kuramının sayısal çözümü
# ---------------------------------------------------------------------------
def test_junction_bending_against_finite_differences():
    """Uçta w = 0, w' = theta olan uzun silindirin uç momenti (sonlu fark)."""
    p, r, t, e, nu = 5.0, 50.0, 3.0, 2.0e5, 0.3
    got = pf.case_wall_junction_stress(p, r - t / 2.0, t, e, nu, 300.0, 65.0,
                                       4000.0)
    theta = got['rotation_rad']
    d = e * t ** 3 / (12.0 * (1.0 - nu ** 2))
    beta = (3.0 * (1.0 - nu ** 2)) ** 0.25 / math.sqrt(r * t)
    n = 4000
    length = 10.0 / beta
    h = length / n
    # w'''' + 4 beta^4 (w - w_p) = 0; hayalet düğümle w'(0) = theta.
    w_p = -p * r ** 2 / (e * t) * (1.0 - nu / 2.0)
    a = np.zeros((5, n))
    rhs = np.full(n, 4.0 * beta ** 4 * w_p * h ** 4)
    from scipy.linalg import solve_banded
    a[2, :] = 6.0 + 4.0 * beta ** 4 * h ** 4
    a[1, 1:] = a[3, :-1] = -4.0
    a[0, 2:] = a[4, :-2] = 1.0
    # w_0 = 0 (sınır), w_-1 = w_1 - 2 h theta.
    a[2, 0] += 1.0
    rhs[0] += 2.0 * h * theta
    w = solve_banded((2, 2), a, rhs)
    m0 = d * (2.0 * w[0] - 2.0 * h * theta) / h ** 2
    assert abs(m0) * 6.0 / t ** 2 == pytest.approx(
        abs(got['rotation_mpa'] + got['restraint_mpa']), rel=0.01) or \
        abs(m0) * 6.0 / t ** 2 == pytest.approx(
            abs(got['rotation_mpa'] - got['restraint_mpa']), rel=0.01)
    # Modül iki etkiyi en kötü işaretle toplar.
    assert got['total_mpa'] == pytest.approx(
        got['membrane_mpa'] + got['rotation_mpa'] + got['restraint_mpa'])
    assert got['total_mpa'] > got['hub_mpa'] > got['membrane_mpa'] > 0.0


# ---------------------------------------------------------------------------
# Cıvatalar
# ---------------------------------------------------------------------------
def test_bolt_group_matches_bolted_joint_when_preload_is_full():
    """Pul altı ezilmesi yönetmiyorsa sonuç ``bolted_joint`` ile aynıdır."""
    load, n, grip = 60000.0, 12, 42.0
    got = pf.evaluate_bolts('M10', '8.8', n, grip, load,
                            [('steel_4130', 460.0, 0.0)], 2.0)
    ref = analyze_bolted_joint(
        pressure_bar=0.0, seal_diameter_mm=10.0, bolt_count=n, size='M10',
        grip_length_mm=grip, member_material='steel_4130',
        external_axial_load_n=load)
    assert got['preload_limited_by'] == 'proof'
    assert got['preload_n'] == pytest.approx(ref['preload']['preload_N'])
    assert got['safety_factors']['proof_at_max_preload'] == pytest.approx(
        ref['safety_factors']['proof_SF_min'])
    assert got['safety_factors']['separation_at_min_preload'] == \
        pytest.approx(ref['safety_factors']['separation_factor_n0_min'])
    assert got['tightening_torque_nm'] == pytest.approx(
        ref['torque']['recommended_torque_Nm'])
    # Kopma: 1040 değil 800 MPa (8.8) x 58,0 mm^2 x 12 / yük.
    assert got['safety_factors']['ultimate'] == pytest.approx(
        800.0 * 58.0 * 12 / load)


def test_soft_member_lowers_the_preload_not_the_check():
    soft = pf.evaluate_bolts('M10', '8.8', 12, 42.0, 60000.0,
                             [('steel_4130', 460.0, 0.0),
                              ('cucrzr', 100.0, 0.0)], 1.0)
    assert soft['preload_limited_by'] == 'washer_bearing'
    assert soft['preload_n'] < soft['preload_full_n']
    assert soft['safety_factors']['washer_bearing_yield'] == pytest.approx(
        1.0)


def test_worst_member_governs_both_ends():
    """İki farklı üye: proof düşük E'den, ayrılma yüksek E'den gelir."""
    one = [pf.evaluate_bolts('M8', '8.8', 12, 30.0, 40000.0,
                             [(k, 400.0, 0.0)], 1.0)['safety_factors']
           for k in ('steel_4130', 'aluminum_6061')]
    both = pf.evaluate_bolts('M8', '8.8', 12, 30.0, 40000.0, [
        ('steel_4130', 400.0, 0.0), ('aluminum_6061', 400.0, 0.0)],
        1.0)['safety_factors']
    for key in ('proof_at_max_preload', 'separation_at_min_preload'):
        assert both[key] == pytest.approx(min(s[key] for s in one))


def test_load_spreading_ring_hand_case():
    # M12 8.8: 84,3 x 580 = 48,9 kN; pul altı alan (20,6^2 - 13,5^2) pi/4 =
    # 190,2 mm^2. 118,7 MPa üyede gereken dış çap sqrt(4 F/(pi s) + 13,5^2)
    # = 26,57 -> halka (26,57 - 20,6)/1,6 = 3,73 -> 4,0 mm.
    assert pf.washer_bearing_area_mm2('M12') == pytest.approx(190.2, abs=0.2)
    assert pf.load_spreading_ring('M12', '8.8', 118.7, 1066.0, 36.0) == 4.0
    assert pf.load_spreading_ring('M12', '8.8', 400.0, 1066.0, 36.0) == 0.0
    # Halkanın kendisi de akıyorsa ya da sığmıyorsa çözüm değildir.
    assert pf.load_spreading_ring('M12', '8.8', 118.7, 200.0, 36.0) is None
    assert pf.load_spreading_ring('M12', '8.8', 118.7, 1066.0, 25.0) is None


# ---------------------------------------------------------------------------
# Segmanlı kapak: elle hesap (kabul_olcutleri.md)
# ---------------------------------------------------------------------------
def _basis(**kw):
    b = {'motor_type': 'solid', 'missing': [], 'p_mpa': 4.0, 'sf': 2.5,
         'case_yield': 250.0, 'head_yield': 250.0, 'poisson': 0.29,
         'r_bore': 42.5, 'r_tube': 44.5, 'wall': 2.0, 'load_wall': 2.0,
         'x_fwd': 0.0, 'x_aft': 464.0, 'head_thickness': 9.4413154538973}
    b.update(kw)
    b.setdefault('case_allowable', b['case_yield'] / b['sf'])
    b.setdefault('head_allowable', b['head_yield'] / b['sf'])
    return b


def test_retained_closure_hand_calculation():
    d = pr.design_retained_closure(_basis())
    assert d['feasible'] and d['ring']['d1'] == 88.0
    assert d['force_n'] == pytest.approx(24328.5, abs=1.0)
    sf = d['safety_factors']
    assert sf['groove_bearing'] == pytest.approx(
        82.1e3 * 250.0 / 200.0 / 24328.5, rel=1e-3)
    # Dudak 5,5 mm: tau = F/(pi 91,5 5,5) = 15,39 MPa; 144,3/15,39.
    assert d['lip_mm'] == 5.5
    assert sf['lip_shear'] == pytest.approx(144.34 / 15.388, rel=1e-3)
    # Kapak: a = 44, t >= 9,77 -> 10,0 mm.
    assert d['head_thickness_required_mm'] == pytest.approx(9.773, abs=0.005)
    assert d['head_thickness_mm'] == 10.0
    # Yuva arkası: f/t + 6 f e/t^2, t = 4,25.
    f = 24328.5 / (math.pi * (91.5 + 4.25))
    e = (91.5 - 88.0) / 4.0 + 4.25 / 2.0
    assert sf['wall_behind_groove'] == pytest.approx(
        250.0 / (f / 4.25 + 6.0 * f * e / 4.25 ** 2), rel=1e-3)
    assert min(sf.values()) >= 2.5


def test_retained_closure_limits():
    big = pr.design_retained_closure(_basis(r_bore=130.0, r_tube=133.0))
    assert not big['feasible'] and '254' in big['reason']
    tiny = pr.design_retained_closure(_basis(r_bore=5.0, r_tube=6.0))
    assert not tiny['feasible']
    hot = pr.design_retained_closure(_basis(p_mpa=40.0))
    assert not hot['feasible'] and 'safety factor' in hot['reason']
    # Yayımlanan kapak kalınlığının altına inilmez.
    thick = pr.design_retained_closure(_basis(head_thickness=25.0))
    assert thick['head_thickness_mm'] == 25.0


# ---------------------------------------------------------------------------
# Kontur ve kaynak
# ---------------------------------------------------------------------------
def test_nozzle_seat_follows_the_cone_and_clears_the_exit():
    chain = [(100.0, 50.0), (130.0, 20.0), (190.0, 36.0)]
    s = pf.nozzle_seat(chain, 100.0, 8.0)
    assert s['profile'] == [(100.0, 50.0), (108.0, 42.0)]
    # Ağırlıklı yük yarıçapı: (2/3)(50^3 - 42^3)/(50^2 - 42^2).
    assert s['load_r'] == pytest.approx(2.0 / 3.0 * (125000 - 74088)
                                        / (2500 - 1764))
    deep = pf.nozzle_seat(chain, 100.0, 20.0)
    assert deep['r_in'] == pytest.approx(36.5)     # çıkış 36 + 0,5 mm pay
    assert deep['profile'][1] == pytest.approx((113.5, 36.5))
    assert deep['profile'][-1] == pytest.approx((120.0, 36.5))


def test_welded_flange_bore_stops_at_one_wall():
    chain = [(0.0, 60.0), (10.0, 58.0), (20.0, 50.0)]
    assert pf.contour_between(chain, 0.0, 20.0, 54.0) == [
        (0.0, 60.0), (10.0, 58.0), (15.0, 54.0), (20.0, 54.0)]
    mirrored = [(-x, r) for x, r in chain]
    assert pf.contour_between(mirrored, 0.0, -20.0, 54.0) == [
        (0.0, 60.0), (-10.0, 58.0), (-15.0, 54.0), (-20.0, 54.0)]


def test_curved_neighbour_bore_clears_the_true_curve():
    """Kubbe kirişleri gerçek elipsin içinde kalır; delik onu geçmemeli."""
    n = 40
    chain = [(-30.0 * math.sin(a), 60.0 * math.cos(a)) for a in
             (0.5 * math.pi * i / n for i in range(n + 1))]
    bore = pf.contour_between(chain, 0.0, -20.0, 40.0, curved=True)
    for (xa, ra), (xb, rb) in zip(bore, bore[1:]):
        for i in range(21):
            x = xa + (xb - xa) * i / 20.0
            true = 60.0 * math.sqrt(1.0 - (x / 30.0) ** 2)
            assert ra + (rb - ra) * i / 20.0 >= true - 1e-3 or true < 40.0


def test_fillet_weld_hand_value():
    # 10 mm ayak, D = 100, 100 MPa: 7,071 x 314,16 x 0,75 x 57,735.
    assert pr.weld_capacity_n(10.0, 100.0, 100.0) == pytest.approx(
        7.0711 * 314.159 * 0.75 * 57.735, rel=1e-4)
    assert pr.fillet_leg_mm(pr.weld_capacity_n(4.0, 80.0, 90.0), 80.0,
                            90.0) == pytest.approx(4.0)


# ---------------------------------------------------------------------------
# Montaj
# ---------------------------------------------------------------------------
def test_gimbal_bearing_classes():
    # 25 kN <= 20 000 lb: 10 000 psi = 68,95 MPa; d = sqrt(F/2p).
    ring = pm.gimbal_bearing(25000.0)
    assert ring['type'] == 'ring'
    assert ring['diameter_mm'] == pytest.approx(
        math.sqrt(25000.0 / (2.0 * 68.9476)), rel=1e-4)
    assert pm.gimbal_bearing(500e3)['type'] == 'cross'
    assert pm.gimbal_bearing(2.0e6)['type'] == 'socket'


def test_mount_design_hand_check():
    d = pm.design_mount(30000.0, 8.0, 250.0, 'steel', 2.5, 20.0, True, '8.8')
    assert d['feasible']
    v = 30000.0 * math.sin(math.radians(8.0))
    n = 30000.0 * math.cos(math.radians(8.0))
    dia = math.sqrt(30000.0 / (2.0 * 68.9476))
    arm = 1.5 * dia + d['flange_thickness_mm'] + d['stub_height_mm']
    m = v * arm + 0.08 * 30000.0 * dia / 2.0
    r_o, r_i = 20.0 + d['stub_wall_mm'], 20.0
    area = math.pi * (r_o ** 2 - r_i ** 2)
    sigma = n / area + m * r_o / (math.pi / 4.0 * (r_o ** 4 - r_i ** 4))
    vm = math.sqrt(sigma ** 2 + 3.0 * (2.0 * v / area) ** 2)
    assert d['safety_factors']['stub_root'] == pytest.approx(250.0 / vm,
                                                             rel=1e-4)
    # En yüklü cıvata 4M/(nD) ve kesme sürtünmeyle taşınır.
    slip = 0.1 * d['count'] * 0.75 * d['bolts']['preload_n'] / v
    assert d['safety_factors']['faying_face_slip'] == pytest.approx(slip)
    assert min(x for x in d['safety_factors'].values()) >= 2.5

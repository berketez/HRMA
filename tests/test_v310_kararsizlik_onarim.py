"""C10: sonlu Mach'lı doğrusal Euler, damla sürüklemesi, kullanıcı cümlesi.

Beklenen değerler kapalı formdan ya da NASA SP-194 şekillerinden elle okunur;
koddan alınmaz. Tutmayan ölçütler ``xfail(strict=True)`` olarak durur
(docs/scofield/raw/OH/V310/kararsizlik-onarim/OLCUTLER.md).
"""
import math

import numpy as np
import pytest

from hrma.analysis.acoustic_modes import transverse_root
from hrma.stability import droplet_drag as dd
from hrma.stability import linear_euler as le
from hrma.stability import nozzle_admittance as na
from hrma.stability import vaporization_lag as vl
from hrma.stability.advice import stability_advice
from hrma.stability.n_tau import (ASSESS_MIXED, CombustionProfile, NTauMode,
                                  assess_high_frequency, growth_band)

G = 1.2
S = {'1T': transverse_root(1, 0), '2T': transverse_root(2, 0),
     '3T': transverse_root(3, 0), '1R': transverse_root(0, 1), '1L': 0.0,
     '1T1L': transverse_root(1, 0)}
J = {'1L': 1, '1T1L': 1}


def passive_boundary(alpha, mach, k):
    """u' = αp'/γ yalnız dönmesiz parçaya; girdap serbest geçer (L-1)."""
    return lambda s: np.array([-alpha + k * k * mach / s / s, 1.0, 0.0,
                               k * k * mach / s])


def pair(mode, mach, profile, **kw):
    k, j = S[mode], J.get(mode, 0)
    alpha = -0.6 * mach if k else 0.1 * mach
    first = NTauMode(1, 1.5, 1, G, mach, alpha, profile, axial_j=j,
                     s_transverse=k)
    full = le.LinearEulerMode(
        1, 1.5, 1, G, mach, profile, alpha=alpha, axial_j=j, s_transverse=k,
        boundary=passive_boundary(alpha, mach, k), **kw)
    return first, full


# --- L-1: küçük Mach'ta birinci mertebe çözüme iniş -------------------------
@pytest.mark.parametrize('mode', ['1L', '1T', '1T1L', '3T', '1R'])
@pytest.mark.parametrize('profile', [CombustionProfile.linear(1.0),
                                     CombustionProfile.concentrated()])
def test_l1_kucuk_mach_birinci_mertebeye_iner(mode, profile):
    fark = []
    for mach in (0.01, 0.005):
        a, b = pair(mode, mach, profile)
        tau = 1.1 * math.pi / a.omega0
        ga = a.growth(1.1, tau)['growth_rate_1_s'] / mach
        gb = b.growth(1.1, tau)['growth_rate_1_s'] / mach
        fark.append(gb - ga)
    assert abs(fark[1]) <= 0.03 * abs(ga)
    # Doğrusal yanmada fark M ile, yığılmışta M² ile azalır (ölçüt 0,35–0,65
    # diyordu; yığılmışta oran 0,25, yani yakınsama ölçütten hızlı)
    assert abs(fark[1]) <= 0.65 * abs(fark[0]) + 2e-6


# --- L-2: sabit akışta dört dalganın kapalı formu ----------------------------
def test_l2_sabit_akista_dort_dalga():
    mach, k, ell = 0.3, S['1T'], 1.3
    e = le.LinearEulerMode(
        1, ell, 1, G, mach, CombustionProfile.concentrated(), alpha=0.0,
        s_transverse=k, boundary=lambda s: np.array([0, 1.0, 0, 0]))
    s = np.array([0.05 + 1.9j])
    resp = 1.3 + 0.2j
    z = e.end_state(s, resp)[0]
    u = e.u_e
    a2 = 1.0 - 0.1 * u * u
    m = u / (1.0 + 1.1 * u * u)
    p = 1.0 / G - m * u
    rho = G * p / a2
    # x = 0⁺ durumu: V = 0, H' = 0, m₁ = m·P·p'/p̄
    h = a2 / 0.2
    vel = (m * resp / p - u * rho / p) / (rho * (1.0 + u * u / h))
    z0 = np.array([1.0 / (G * p), vel, 0.0, 0.0], dtype=complex)
    z0[2] = z0[0] - (1.0 / p + u * vel / h)
    # özvektörler: iki akustik (s + λu)² = a²(λ² − k²), entropi, girdap
    ss = s[0]
    kok = np.sqrt(ss * ss + k * k * (a2 - u * u))
    lam = [(u * ss + q * math.sqrt(a2) * kok) / (a2 - u * u)
           for q in (1, -1)] + [-ss / u, -ss / u]
    vec = []
    for q in lam[:2]:
        d = ss + q * u
        vec.append([1.0, -q * a2 / d, 0.0, -a2 / d])
    vec += [[0, 0, 1.0, 0], [0, -k * k * u / ss, 0, 1.0]]
    vec = np.array(vec, dtype=complex).T
    c = np.linalg.solve(vec, z0)
    kapali = vec @ (c * np.exp(np.array(lam) * ell))
    np.testing.assert_allclose(z, kapali, rtol=1e-7, atol=1e-9)


# --- L-3, L-6, L-7, L-8: nozul ------------------------------------------------
def test_l3_donmesiz_gecirgenlik_ayni():
    nz = na.ConvergentNozzle(2.56, 30.0, 0.6, G)
    for s in (0.0, S['1T'], S['3T']):
        w = (2.2 if s == 0 else 1.03 * s) * math.sqrt(1.1) / nz.r_entrance
        ell = le.nozzle_condition_row(nz, 1j * w, s)
        u, _, a2, _ = nz.mean_flow(nz.x_entrance)
        alpha = (-(ell[0] - ell[3] * a2 / (1j * w))
                 / (1.0 - ell[3] * u / (1j * w)) / math.sqrt(a2))
        assert abs(alpha - na.nozzle_admittance(nz, w, s)['alpha']) < 1e-6


#: Şek. 3.6.2c ve d'den okunan (X, değer); ilk satır boğaz.
FIG_A = ((0.0, -0.31), (-1.42, -0.42), (-2.73, 0.12), (-3.37, -0.07),
         (-3.87, 0.085))
FIG_B = ((0.0, -0.25), (-1.55, -0.55), (-2.72, 0.07), (-3.30, -0.20),
         (-3.85, 0.075))


def extrema(omega):
    nz = na.ConvergentNozzle(na._area_ratio(0.05, G), 30.0, 2.0, G)
    c = le.sp194_admittance_coefficients(nz, omega, 1.0)
    out = []
    for v in (c['A'].real, c['B'].imag):
        i = [k for k in range(1, len(v) - 1)
             if (v[k] - v[k - 1]) * (v[k + 1] - v[k]) < 0]
        out.append([(0.0, v[0])] + [(c['x'][k], v[k]) for k in i[:4]])
    return out


def test_l6_l7_sp194_a_ve_b_katsayilari():
    a, b = extrema(0.5 * math.sqrt(1.1))
    for hesap, kitap in ((a, FIG_A), (b, FIG_B)):
        for (x, v), (xk, vk) in zip(hesap, kitap):
            assert abs(x - xk) <= 0.15 and abs(v - vk) <= 0.04


def test_l8_omega_durma_ses_hiziyla_okunur():
    def rms(omega):
        a, b = extrema(omega)
        d = [x - xk for h, kitap in ((a, FIG_A), (b, FIG_B))
             for (x, _), (xk, _) in list(zip(h, kitap))[1:]]
        return math.sqrt(np.mean(np.square(d)))
    # Kitabın metni (s. 160) a_th der; şekiller durma ses hızını gösterir
    assert rms(0.5) / rms(0.5 * math.sqrt(1.1)) >= 2.0


# --- L-4, L-5, L-9, L-11: SP-194 kararlılık şekilleri ------------------------
def boyuna(ue):
    mach = ue / math.sqrt(1.0 - 0.1 * ue * ue)
    # kısa nozul: giriş Mach sayısı sabit, u'/u = ½[(γ−1)P̂ + σ]
    return le.LinearEulerMode(
        1, 1, 1, G, mach, CombustionProfile.concentrated(), axial_j=1,
        alpha=na.short_nozzle_admittance(G, mach),
        boundary=lambda s: np.array([-0.1 * ue, 1.0, -0.5 * ue, 0.0]))


@pytest.mark.parametrize('ue,tau', [
    (0.2, 1.03), pytest.param(0.6, 1.60, marks=pytest.mark.xfail(
        strict=True, reason='%6,4: aynı izentropik gaz varsayımı'))])
def test_l4_yigilmis_yanma_tau(ue, tau):
    low = boyuna(ue).minimum_interaction_index()
    assert abs(low['tau_s'] / tau - 1.0) <= 0.06


@pytest.mark.xfail(strict=True, reason='SP-194 Şek. 4.2.2f izentropik yanmış '
                   'gaz sayıyor (n_M = (γ+1)/4γ = 0,458); toplam entalpisi '
                   'sabit gazda n_M 0,500 ve 0,559')
@pytest.mark.parametrize('ue,n', [(0.2, 0.446), (0.6, 0.415)])
def test_l4_yigilmis_yanma_n(ue, n):
    low = boyuna(ue).minimum_interaction_index()
    assert abs(low['n_min'] / n - 1.0) <= 0.07


TASARIM = {'1T': (0.273, 0.62), '2T': (0.165, 0.62), '1R': (0.128, 0.63),
           '3T': (0.105, 0.625), '1L': (0.242, 1.52)}


@pytest.fixture(scope='module')
def tasarim():
    """SP-194 §6.3.4 örneği: 16 in çap, 10 in boy, CR 2,5, 30°."""
    r = 0.2032
    a = 1700.0 * 2.0 * math.pi * r / S['1T']
    nz = na.ConvergentNozzle(2.56, 30.0, 0.6, G)
    out = {}
    for ad in TASARIM:
        for dalga in ('coherent', 'dispersed'):
            out[ad, dalga] = le.LinearEulerMode(
                r, 0.254, a, G, nz.entrance_mach,
                CombustionProfile.linear(0.5), nozzle=nz,
                axial_j=J.get(ad, 0), s_transverse=S[ad],
                convected_waves=dalga).minimum_interaction_index()
    return out


@pytest.mark.parametrize('dalga', ['coherent', 'dispersed'])
@pytest.mark.parametrize('mode', list(TASARIM))
def test_l9_n_en_az(tasarim, mode, dalga):
    # Dünkü çözümde 1R (−%22,0) ve 3T (−%22,2) tutmuyordu
    assert abs(tasarim[mode, dalga]['n_min'] / TASARIM[mode][1] - 1) <= 0.20


@pytest.mark.parametrize('mode', [
    '1T', '2T', '1R', '1L',
    pytest.param('3T', marks=pytest.mark.xfail(
        strict=True, reason='kaynağın 3T eğrisi kendi metnindeki 3900 Hz ile '
        'çelişiyor (test_l10)'))])
def test_l9_tau_en_az(tasarim, mode):
    tau = tasarim[mode, 'coherent']['tau_s'] * 1e3
    assert abs(tau / TASARIM[mode][0] - 1.0) <= 0.15


def test_l10_kaynagin_3t_egrisi_kendiyle_celisiyor():
    """n(1 − cos ωτ) = 2n_M: eğri uçlarının verdiği frekans ⟷ kip frekansı.

    400 dpi görüntüden (sol uç, en alt, sağ uç) pikselleri; model yok.
    """
    def tau(x):
        return 0.1 * 2.0 ** ((x - 341) / 243)            # ms

    def n(y):
        return math.exp(-(y - 140) / 362)
    egri = {'1T': ((483, 138), (695, 315), (805, 207)),
            '2T': ((374, 211), (530, 306), (617, 229)),
            '1R': ((327, 254), (437, 312), (530, 235)),
            '3T': ((214, 198), (368, 311), (470, 237))}
    sapma = {}
    for ad, (sol, alt, sag) in egri.items():
        f0 = 1700.0 * S[ad] / S['1T']
        nm = n(alt[1])
        f = [math.acos(1 - 2 * nm / n(sol[1])) / (2 * math.pi * tau(sol[0])),
             0.5 / tau(alt[0]),
             (1 - math.acos(1 - 2 * nm / n(sag[1])) / (2 * math.pi))
             / tau(sag[0])]
        sapma[ad] = [1e3 * v / f0 - 1.0 for v in f]
    for k in range(3):
        oteki = max(sapma[a][k] for a in ('1T', '2T', '1R'))
        assert sapma['3T'][k] >= 1.5 * oteki


@pytest.mark.parametrize('ue,n', [
    pytest.param(0.1, 0.65, marks=pytest.mark.xfail(
        strict=True, reason='nozul biçimi kaynakta yazılı değil; standart '
        'nozulla 0,25')), (0.3, 0.57)])
def test_l11_enine_yigilmis(ue, n):
    mach = ue / math.sqrt(1.0 - 0.1 * ue * ue)
    nz = na.ConvergentNozzle(na._area_ratio(mach, G), 30.0, 2.0, G)
    low = le.LinearEulerMode(
        1, 1, 1, G, mach, CombustionProfile.concentrated(), nozzle=nz,
        s_transverse=S['1T']).minimum_interaction_index()
    assert abs(low['n_min'] / n - 1.0) <= 0.20


# --- L-12 ve sayısal kararlar -------------------------------------------------
def test_l12_ortalama_akis_korunumu():
    _, e = pair('1L', 0.4, CombustionProfile.linear(1.0))
    for u in np.linspace(0.01, e.u_e, 7):
        m, _, rho, p, a2 = e._mean(u, 0.0)
        assert abs(rho * u - m) < 1e-12
        assert abs(p + rho * u * u - 1.0 / G) < 1e-12
        assert abs(a2 / 0.2 + 0.5 * u * u - 5.0) < 1e-12
    # ω → 0, basınca duyarsız yanma: kütle akısının bozuntusu 0, momentum
    # akısınınki enjektör yüzündeki basınç (1), toplam entalpi sabit
    z = e.end_state(np.array([1e-9 + 0j]), 0.0)[0]
    u, rho_p = e.u_e, z[0] - z[2]
    _, _, rho, p, a2 = e._mean(u, 0.0)
    assert abs(rho_p * u + z[1]) < 1e-7
    assert abs(G * p * z[0] + rho * (rho_p * u * u + 2 * u * z[1])
               - 1.0) < 1e-7
    assert abs(a2 / 0.2 * (G * z[0] - rho_p) + u * z[1]) < 1e-7


def test_lee_sayisal_kararlar(monkeypatch):
    prof = CombustionProfile([0, 0.1, 0.4, 1.0], [0, 0.05, 0.8, 1.0])
    nz = na.ConvergentNozzle(2.56, 30.0, 0.6, G)

    def coz():
        e = le.LinearEulerMode(0.2032, 0.254, 1178.8, G, nz.entrance_mach,
                               prof, nozzle=nz, s_transverse=S['2T'])
        return e.growth(0.9, 1.6e-4)['growth_rate_1_s']
    kaba = coz()
    monkeypatch.setattr(le, '_PHASE_STEP', le._PHASE_STEP / 2)
    monkeypatch.setattr(le, '_COLLOCATION', le._COLLOCATION + 8)
    assert abs(coz() / kaba - 1.0) < 1e-3


def test_toplu_cozum_tek_noktayla_ayni_ve_kip_kimligi():
    _, e = pair('1T1L', 0.2, CombustionProfile.linear(1.0))
    n = [0.0, 0.8, 1.6]
    a, f, ok = e.solve(n, 1.2)
    assert ok.all() and np.all(np.diff(f) != 0.0)
    for k in range(3):
        assert a[k] == pytest.approx(
            e.growth(n[k], 1.2)['growth_rate_1_s'], abs=1e-7)
    # n = 0'da yanma tepkisi yok: büyüme yok
    assert a[0] < 0.0


def test_lee_girdi_denetimi():
    prof = CombustionProfile.linear(1.0)
    with pytest.raises(ValueError, match='exactly one'):
        le.LinearEulerMode(1, 1, 1, G, 0.2, prof, axial_j=1)
    with pytest.raises(ValueError, match='no flow'):
        le.LinearEulerMode(
            1, 1, 1, G, 0.2, CombustionProfile([0, 0.5, 1], [0, 0, 1]),
            axial_j=1, alpha=0.0, boundary=lambda s: np.array([0, 1, 0, 0]))
    with pytest.raises(ValueError, match='convected_waves'):
        le.LinearEulerMode(1, 1, 1, G, 0.2, prof, axial_j=1, alpha=0.0,
                           boundary=lambda s: np.array([0, 1, 0, 0]),
                           convected_waves='x')


# --- S: damla sürüklemesi -----------------------------------------------------
class SabitSurukleme:
    def __init__(self, loading, k):
        self.loading, self.k = loading, k

    def term(self, x, s, a, length):
        return self.loading * self.k * s / (s + self.k) * length / a


@pytest.mark.parametrize('mode', ['1T', '1L', '1T1L'])
def test_s2_surukleme_ozdegeri_pertürbasyonla_ayni(mode):
    prof = CombustionProfile.linear(1.0)
    base = pair(mode, 0.02, prof)[1]
    w = base.omega0
    drag = SabitSurukleme(0.01, 1.0 * w)
    e = pair(mode, 0.02, prof, drag=drag)[1]
    fark = (e.growth(0, 1.0)['growth_rate_1_s']
            - base.growth(0, 1.0)['growth_rate_1_s'])
    assert fark == pytest.approx(-0.5 * 0.01 * w / 2.0, rel=0.03)


def test_s1_s3_dusuk_k_ve_tepe():
    w = 2.0 * math.pi * 5000.0

    class Tek(dd.DropletDrag):
        def __init__(self, k):
            super().__init__([dd.DropletStream('a', 1.0, 5e-5, 40.0, 1000.)],
                             CombustionProfile.linear(1.0), 4.0, 8e-5, 200.)
            self.k = k

        def states(self, x):
            return [(0.2, self.k)]
    # SP-194 Denk. 4.2.2-29'un k terimi: γ·ΔG_R·ū_e = k∫ρ_L dx
    k = 1e-4 * w
    assert Tek(k).growth_1_s(5000.0) == pytest.approx(-0.5 * k * 0.2 / 4.0,
                                                      rel=1e-6)
    olcek = np.geomspace(0.1, 10.0, 801)
    s = [-Tek(q * w).growth_1_s(5000.0) for q in olcek]
    assert olcek[int(np.argmax(s))] == pytest.approx(1.0, rel=0.01)
    assert -Tek(1e6 * w).growth_1_s(5000.0) < 1e-5 * max(s)


def test_surukleme_katsayisi_sp194():
    # Denk. 2.3.3-5'in üç kolu ve Stokes sınırı k = 18μ/(ρd²)
    assert dd.drag_coefficient(40.0) == pytest.approx(27 * 40 ** -0.84)
    assert dd.drag_coefficient(1000.0) == pytest.approx(
        0.271 * 1000 ** 0.217)
    assert dd.drag_coefficient(2e4) == 2.0
    k = dd.momentum_relaxation_rate(1e-6, 2000.0, 1.0, 5e-5, 1e-6)
    assert k == pytest.approx(18 * 5e-5 / (2000.0 * 1e-12), rel=1e-6)


def test_parcacik_sonumu_ayni_turetmeden():
    f, y, d, rho, mu = 700.0, 0.2, 2.6e-6, 2300.0, 6e-5
    r = dd.suspended_particle_damping(f, y, d, rho, mu)
    k = 18 * mu / (rho * d * d)
    w = 2 * math.pi * f
    assert r['growth_1_s'] == pytest.approx(
        -0.5 * y / (1 - y) * k * w * w / (w * w + k * k), rel=1e-12)
    assert r['thermal_1_s'] is None


def test_s4_eksik_girdi_reddedilir():
    with pytest.raises(ValueError):
        dd.DropletStream('a', 0.5, 0.0, 40.0, 1000.0)
    with pytest.raises(ValueError):
        dd.DropletDrag([], CombustionProfile.linear(1.0), 4.0, 8e-5, 200.0)
    # Şekil aralığının dışında damla boyu yok
    assert dd.priem_heidmann_drop_diameter(0.0001, 'triplet') is None
    # Şek. 6.2.2d: çarpışan ikili, 0,1 in delik → ~0,009 in damla
    assert dd.priem_heidmann_drop_diameter(0.1 * 0.0254, 'impinging_doublet'
                                           ) / 0.0254 == pytest.approx(
                                               0.009, rel=0.08)


# --- Buharlaşma dağılımı -------------------------------------------------------
def test_buharlasma_egrisi_uc_nokta():
    # Şek. 9'da yazılı %50 noktası; %10 → 0,1 in; %99 → 10 in
    assert vl.vaporized_fraction(0.88) == pytest.approx(0.50, abs=0.01)
    assert vl.vaporized_fraction(0.10) == pytest.approx(0.10, abs=0.01)
    assert vl.vaporized_fraction(10.0) == pytest.approx(0.99, abs=0.003)
    assert vl.vaporized_fraction(2.6 * 0.88, 'n_heptane') == pytest.approx(
        0.50, abs=0.01)


def test_etkin_boy_basvuru_noktasi():
    # Bütün oranlar 1 iken ℓ_eff = x (ε_c = 1, T_L → 0)
    le_ = vl.effective_length_in(0.0254 * 3.0, 1.0, 300 * 6894.757293168,
                                 1e-12, 0.006 * 0.0254, 100 * 0.3048)
    assert le_ == pytest.approx(3.0, rel=1e-9)


def test_buharlasma_dagilimi_iri_damlada_uzar():
    def yari(d):
        p, son = vl.vaporization_profile(
            [dict(mass_fraction=1.0, propellant='oxygen',
                  reduced_temperature=0.6, drop_diameter_m=d,
                  injection_velocity_m_s=40.0)], 0.25, 4.0, 50e5)
        assert p.u[0] == 0.0 and p.u[-1] == 1.0
        return float(np.interp(0.5, p.u, p.x)), son
    (a, sa), (b, sb) = yari(60e-6), yari(200e-6)
    assert a < b and sa > sb


def test_dagilmis_gecikme_birim_kazanc():
    h = vl.vaporization_transfer(np.array([0.0, 2j * math.pi * 175.0]),
                                 1.7e-3)
    assert h[0] == pytest.approx(1.0, abs=1e-12)
    # Deneyle çürüyen neden: yarı ölçekte kazanç üçte birin altına iner
    assert abs(h[1]) < 0.4


# --- Oda düzeyi, kullanıcı cümlesi ---------------------------------------------
@pytest.fixture(scope='module')
def oda():
    nz = na.ConvergentNozzle(4.0, 30.0, 1.0, G)
    prof = CombustionProfile.linear(0.5)
    drag = dd.DropletDrag([dd.DropletStream('f', 1.0, 8e-5, 45.0, 900.0)],
                          prof, 3.8, 9e-5, nz.entrance_mach * 1270.0)
    cor = {'status': 'ok', 'n': 1.2, 'tau_s': 6.2e-5}
    ortak = dict(profiles=[prof], relative_spread=0.5)
    return (assess_high_frequency(0.0665, 0.266, nz, 1270.0, G, cor,
                                  theory='finite_mach', **ortak),
            assess_high_frequency(0.0665, 0.266, nz, 1270.0, G, cor,
                                  theory='finite_mach',
                                  droplet_drag=lambda p: [drag], **ortak))


def test_s5_surukleme_yalniz_sonum_ekler(oda):
    yok, var = oda
    assert yok['theory'] == 'finite_mach' and not yok['warnings']
    for a, b in zip(yok['modes'], var['modes']):
        assert a['status'] == b['status'] == 'ok'
        assert b['growth_rate_max_1_s'] < a['growth_rate_max_1_s']
        assert b['growth_rate_min_1_s'] < a['growth_rate_min_1_s']
        assert b['droplet_damping_max_1_s'] < 0.0
    assert 'droplet_drag' in yok['not_modelled']
    assert 'droplet_drag' not in var['not_modelled']


def test_bant_sonlu_mach_tek_tek_ile_ayni():
    nz = na.ConvergentNozzle(4.0, 30.0, 1.0, G)
    e = le.LinearEulerMode(0.0665, 0.266, 1270.0, G, nz.entrance_mach,
                           CombustionProfile.concentrated(), nozzle=nz,
                           s_transverse=S['1T'])
    b = growth_band(e, 1.2, 6e-5, 0.5, tau_points=3)
    tek = [e.growth(n, t)['growth_rate_1_s'] for n in (0.6, 1.2, 1.8)
           for t in (3e-5, 6e-5, 9e-5)]
    assert b['growth_rate_min_1_s'] == pytest.approx(min(tek), rel=1e-6)
    assert b['growth_rate_max_1_s'] == pytest.approx(max(tek), rel=1e-6)


def test_u1_cumle_hukum_vermez(oda):
    r = stability_advice(oda[1], 'liquid', 1270.0, 0.133)
    assert r['status'] == 'ok' and r['mode'] in {
        m['label'] for m in oda[1]['modes']}
    assert r['confidence'] in ('very_low', 'low', 'moderate')
    for metin in (r['text_tr'], r['text_en']):
        assert r['mode'] in metin and '1/s' in metin
        for yasak in ('kararlı', 'kararsız', 'stable', 'güvenli', 'safe'):
            assert yasak not in metin.lower()
    assert 'Çare' in r['text_tr'] and 'Remedy' in r['text_en']
    worst = max(oda[1]['modes'],
                key=lambda m: m['growth_rate_nominal_max_1_s'])
    assert r['mode'] == worst['label']


def test_u1_veri_yoksa_hesaplanmadi_der():
    for tip in ('solid', 'hybrid'):
        r = stability_advice(None, tip, 900.0, 0.1)
        assert r['status'] == 'not_evaluated' and r['confidence'] == 'none'
        assert r['mode'] is None and 'hesaplanmadı' in r['text_tr']
        assert 'not calculated' in ' '.join(r['text_en'].split())
    r = stability_advice({'modes': [{'label': '1T', 'status_basis': 'x'}]},
                         'liquid', 1200.0, 0.1)
    assert r['code'] == 'correlation_missing'


def test_guven_duzeyi_uc_durum():
    def tablo(lo, a, b, hi):
        return {'modes': [dict(
            label='1L', azimuthal_m=0, radial_nodes=0,
            cylinder_frequency_hz=1000.0, contour_frequency_hz=None,
            growth_rate_min_1_s=lo, growth_rate_nominal_min_1_s=a,
            growth_rate_nominal_max_1_s=b, growth_rate_max_1_s=hi,
            assessment=ASSESS_MIXED)]}
    def g(*v):
        return stability_advice(tablo(*v), 'liquid', 1200.0, 0.1)
    assert g(-900, -500, -100, -10)['confidence'] == 'moderate'
    assert g(-900, -500, -100, 50)['confidence'] == 'low'
    assert g(-900, -500, 100, 500)['confidence'] == 'very_low'
    assert g(-900, -500, -100, 50)['remedies'][0] == 'axial_combustion_spread'


def test_birinci_mertebe_surukleme_pertürbasyonla_eklenir():
    nz = na.ConvergentNozzle(4.0, 30.0, 1.0, G)
    prof = CombustionProfile.linear(1.0)
    drag = [dd.DropletDrag([dd.DropletStream('f', 1.0, d, 45.0, 900.0)],
                           prof, 3.8, 9e-5, 190.0) for d in (6e-5, 1.2e-4)]
    cor = {'status': 'ok', 'n': 1.0, 'tau_s': 9e-5}
    a, b = (assess_high_frequency(0.0665, 0.266, nz, 1270.0, G, cor,
                                  profiles=[prof], droplet_drag=d)['modes']
            for d in (None, lambda p: drag))
    for x, y in zip(a, b):
        kap = (x['axial_j'] * math.pi / 0.266) ** 2
        pay = kap / (kap + (transverse_root(
            x['azimuthal_m'], x['radial_nodes']) / 0.0665) ** 2
            if x['label'] not in ('1L', '2L', '3L') else kap)
        s = [d.growth_1_s(x['cylinder_frequency_hz'], pay, x['axial_j'])
             for d in drag]
        assert y['growth_rate_max_1_s'] == pytest.approx(
            x['growth_rate_max_1_s'] + max(s), rel=1e-9)
        assert y['growth_rate_min_1_s'] == pytest.approx(
            x['growth_rate_min_1_s'] + min(s), rel=1e-9)


def test_kisa_nozul_entropi_dahil():
    """ω → 0: giriş Mach sayısı sabit ⇒ u'/ū = ½T'/T̄ = ½[(γ−1)P̂ + σ]."""
    nz = na.ConvergentNozzle(3.0, 30.0, 1.0, G)
    ell = le.nozzle_condition_row(nz, 1e-5j, 0.0)
    u = nz.mean_flow(nz.x_entrance)[0]
    assert ell[0] == pytest.approx(-0.5 * (G - 1.0) * u, rel=2e-3)
    assert ell[2] == pytest.approx(-0.5 * u, rel=2e-3)


def test_dagilmis_dalga_yalniz_girdap_ve_entropiyi_siler():
    _, e = pair('1T', 0.35, CombustionProfile.linear(1.0))
    s, k, u = np.array([0.1 + 1.8j]), e.k, e.u_e
    a2 = 1.0 - 0.1 * u * u
    # girdap özvektörü tümüyle silinir, akustik özvektör aynen kalır
    v = np.array([[0.0, -k * k * u / s[0], 0.4, 1.0]])
    assert np.max(np.abs(e._acoustic_part(s, v))) < 1e-14
    lam = ((u * s[0] - math.sqrt(a2) * np.sqrt(
        s[0] ** 2 + k * k * (a2 - u * u))) / (a2 - u * u))
    d = s[0] + lam * u
    v = np.array([[1.0, -lam * a2 / d, 0.0, -a2 / d]])
    np.testing.assert_allclose(e._acoustic_part(s, v), v, atol=1e-12)


def test_duragan_sinirda_yayili_yanma_tepkisi():
    """ω → 0, k = 0: m₁' = ṁ'·P·p'/p̄ bağımsız integralle aynı (M = 0,4)."""
    from scipy.integrate import solve_ivp
    _, e = pair('1L', 0.4, CombustionProfile.linear(1.0))
    resp = 0.8

    def ilkel(m1, u):
        q = 1.1 * u * u
        m = u / (1 + q)
        p, a2 = 1 / G - m * u, 1 - 0.1 * u * u
        rho, h = G * p / a2, a2 / 0.2
        a = np.array([[0, rho, u], [1, 2 * m, u * u],
                      [h / p, u, -h / rho]])
        return np.linalg.solve(a, [m1, 1.0, 0.0]), p, (1 - q) / (1 + q) ** 2
    sol = solve_ivp(
        lambda u, y: [resp * ilkel(y[0], u)[2] * ilkel(y[0], u)[0][0]
                      / ilkel(y[0], u)[1]],
        (1e-6, e.u_e), [resp * G * 1e-6], rtol=1e-10, atol=1e-13)
    (dp, du, _), p, _ = ilkel(sol.y[0, -1], e.u_e)
    z = e.end_state(np.array([1e-10 + 0j]), resp)[0]
    assert z[0] == pytest.approx(dp / (G * p), rel=1e-6)
    assert z[1] == pytest.approx(du, rel=1e-6)

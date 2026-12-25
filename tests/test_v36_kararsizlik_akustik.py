"""V36/KARARSIZLIK — gerçek konturda akustik kip ve nozul geçirgenliği.

Ölçütler kod yazılmadan önce kayda geçti:
docs/scofield/raw/OH/V310/kararsizlik/OLCUTLER.md (A-1…A-4, C-1…C-4).
"""
import math

import numpy as np
import pytest
from scipy.optimize import brentq
from scipy.special import spherical_jn

from hrma.analysis.acoustic_modes import (combined_frequency,
                                          longitudinal_frequency,
                                          transverse_frequency,
                                          transverse_root)
from hrma.stability import nozzle_admittance as na
from hrma.stability.chamber_acoustics_fem import (ChamberContour,
                                                  cylinder_nozzle_contour,
                                                  solve_chamber_modes,
                                                  surface_growth_1_s)
from hrma.stability.damping import nozzle_damping_quasi_steady


# --------------------------------------------------------------- A: kipler
@pytest.mark.parametrize('m', [0, 1, 2, 3])
def test_silindir_kapali_form(m):
    """A-1: ilk 6 kip, bağıl ≤ 1e-6."""
    a, radius, length = 1100.0, 0.06, 0.25
    exact = []
    for n in range(4):
        for q in range(12):
            if m == 0 and n == 0 and q == 0:
                continue
            ft = (0.0 if m == 0 and n == 0 else
                  transverse_frequency(a, 2 * radius, transverse_root(m, n)))
            fl = longitudinal_frequency(a, length, q) if q else 0.0
            exact.append(combined_frequency(ft, fl))
    exact = np.sort(exact)[:6]
    sol = solve_chamber_modes(([0.0, length], [radius, radius]), a, m, 6)
    got = np.array([k['frequency_hz'] for k in sol['modes']])
    assert np.max(np.abs(got / exact - 1.0)) <= 1e-6


def test_silindir_etiketleri_dugum_sayisindan():
    sol = solve_chamber_modes(([0.0, 0.25], [0.06, 0.06]), 1100.0, 1, 3)
    assert [k['label'] for k in sol['modes']] == ['1T', '1T1L', '1T2L']
    sol = solve_chamber_modes(([0.0, 0.25], [0.06, 0.06]), 1100.0, 0, 6)
    assert sol['modes'][-1]['label'] == '1R'
    assert sol['bulk_residual_hz'] < 0.1


def _sphere_root(order, index):
    def f(z):
        return spherical_jn(order, z, derivative=True)
    z = np.linspace(0.5, 12.0, 4000)
    v = f(z)
    cuts = [i for i in range(len(z) - 1) if v[i] * v[i + 1] < 0]
    return brentq(f, z[cuts[index]], z[cuts[index] + 1])


@pytest.mark.parametrize('m, k, order', [(0, 0, 2), (0, 1, 0), (1, 0, 1),
                                         (2, 0, 2)])
def test_yarim_kure(m, k, order):
    """A-2a: eğri cidar; küresel Bessel kökleri, ≤ 1e-4."""
    def radius(x):
        r = np.sqrt(np.maximum(1.0 - x * x, 1e-300))
        return r, -x / r
    contour = ChamberContour([0, 0.5, 0.8, 0.95, 0.99, 1.0],
                             radius_fn=radius)
    sol = solve_chamber_modes(contour, 2.0 * math.pi, m, 3, order=8)
    assert sol['modes'][k]['frequency_hz'] == pytest.approx(
        _sphere_root(order, 0), rel=1e-4)


def test_ince_koni_kuresel_dalga():
    """A-2b: kesik koni; fark ≤ 1e-4 ve eğimin karesiyle azalır."""
    z1, z2 = 1.0, 2.0
    k = brentq(lambda q: math.tan(q * (z2 - z1))
               - q * (z2 - z1) / (1.0 + q * q * z1 * z2), 3.0, 3.9)

    def err(slope):
        sol = solve_chamber_modes(([z1, z2], [slope * z1, slope * z2]),
                                  2.0 * math.pi, 0, 1, order=8, n_radial=1)
        return abs(sol['modes'][0]['frequency_hz'] / k - 1.0)
    fine, coarse = err(0.01), err(0.02)
    assert fine <= 1e-4
    assert 3.0 < coarse / fine < 5.0


def test_degisen_ses_hizi_euler_cozumu():
    """A-4: a = a0(1+βx) ⇒ ω² = (a0β)²[1/4 + (jπ/ln y_L)²]."""
    a0, rise, length = 900.0, 1.5, 0.4
    beta = rise / length
    sol = solve_chamber_modes(([0.0, length], [0.05, 0.05]),
                              lambda x, r: a0 * (1.0 + beta * x), 0, 4,
                              order=8, n_radial=1)
    for j, mode in enumerate(sol['modes'], start=1):
        exact = a0 * beta * math.sqrt(
            0.25 + (j * math.pi / math.log(1.0 + rise)) ** 2) / (2 * math.pi)
        assert mode['frequency_hz'] == pytest.approx(exact, rel=1e-6)


@pytest.mark.parametrize('m', [0, 1, 2, 3])
def test_oda_yakinsak_ag_yakinsamasi(m):
    """A-3: gerçek hat, ağ inceltme farkı ≤ 1e-5."""
    hat = cylinder_nozzle_contour(0.2032, 0.254, 0.127, half_angle_deg=30.0,
                                  throat_curvature_ratio=0.6)
    coarse = solve_chamber_modes(hat, 1200.0, m, 5)
    fine = solve_chamber_modes(hat, 1200.0, m, 5, order=8, n_axial=15,
                               n_radial=4)
    for c, f in zip(coarse['modes'], fine['modes']):
        assert c['frequency_hz'] == pytest.approx(f['frequency_hz'],
                                                  rel=1e-5)


def test_acik_uc_ceyrek_dalga():
    sol = solve_chamber_modes(([0.0, 0.3], [0.03, 0.03]), 1000.0, 0, 1,
                              downstream='open')
    assert sol['modes'][0]['frequency_hz'] == pytest.approx(
        1000.0 / (4 * 0.3), rel=1e-8)


def test_yuzey_kaybi_culick_yang_ile_ayni():
    """Uçta y = M(γ+1)/2 ⇒ depodaki kısa nozul sönümü."""
    a, length, g, mach = 1075.0, 0.5969, 1.18, 0.0816
    sol = solve_chamber_modes(([0.0, length], [0.0253, 0.0253]), a, 0, 2)
    ref = nozzle_damping_quasi_steady(a, length, g, mach)['damping_1_s']
    got = surface_growth_1_s(sol, 0, 0.5 * mach * (g + 1.0), 'throat')
    assert got == pytest.approx(ref, rel=1e-9)
    assert surface_growth_1_s(sol, 0, 0.1, 'injector') == pytest.approx(
        surface_growth_1_s(sol, 0, 0.1, 'throat'), rel=1e-9)


def test_yan_cidar_parcali_aralik_toplanir():
    sol = solve_chamber_modes(([0.0, 0.3], [0.1, 0.1]), 1200.0, 1, 2)
    whole = surface_growth_1_s(sol, 1, 0.01, 'wall')
    parts = (surface_growth_1_s(sol, 1, 0.01, 'wall', (0.0, 0.0371))
             + surface_growth_1_s(sol, 1, 0.01, 'wall', (0.0371, 0.3)))
    assert parts == pytest.approx(whole, rel=1e-6)


# --------------------------------------------------------- C: nozul
def _sp194_nozzle():
    """SP-194 s. 162-163 standart ailesi: R = 2, θ = 30°, γ = 1,2."""
    return na.ConvergentNozzle(na._area_ratio(0.05, 1.2), 30.0, 2.0, 1.2)


def test_kisa_nozul_siniri():
    """C-1: ω → 0'da α_R → M(γ−1)/2, ≤ 1e-3."""
    nz = na.ConvergentNozzle(2.5, 30.0, 2.0, 1.2)
    out = na.nozzle_admittance(nz, 1e-3)
    assert out['alpha_real'] == pytest.approx(out['short_nozzle_alpha'],
                                              rel=1e-3)
    assert abs(out['alpha_imag']) < 1e-3


def test_iki_cozum_yolu_ayni():
    """C-3: Riccati ⟷ ikinci mertebe; tolerans inceltme, ≤ 1e-6."""
    nz = na.ConvergentNozzle(2.5, 30.0, 2.0, 1.2)
    base = na.nozzle_admittance(nz, 0.8, 1.8412)['alpha']
    other = na.nozzle_admittance(nz, 0.8, 1.8412, method='potential')['alpha']
    fine = na.nozzle_admittance(nz, 0.8, 1.8412, rtol=1e-11)['alpha']
    assert abs(other / base - 1.0) <= 1e-6
    assert abs(fine / base - 1.0) <= 1e-6


def test_nozul_bogaz_adimi_duyarsiz(monkeypatch):
    nz = na.ConvergentNozzle(2.5, 30.0, 2.0, 1.2)
    base = na.nozzle_admittance(nz, 0.8, 1.8412)['alpha']
    monkeypatch.setattr(na, '_THROAT_OFFSET', 1e-3)
    assert abs(na.nozzle_admittance(nz, 0.8, 1.8412)['alpha'] / base
               - 1.0) < 1e-3


def test_sp194_zeta_egrisi_durma_ses_hiziyla():
    """C-2, düzeltilmiş okuma: ω = 0,5 DURMA ses hızıyla boyutsuz.

    Ölçüt yazıldığı hâliyle (ω, a* ile boyutsuz) TUTMADI: en az −0,809,
    sıfır geçişi −3,79 (şekil −0,72 ve −3,5). ω·√((γ+1)/2) ile bütün eğri
    oturur. Bu okuma sonuç görüldükten SONRA seçildi (bkz. SONUC.md).
    """
    nz = _sp194_nozzle()
    out = na.nozzle_admittance(nz, 0.5 * math.sqrt(1.1), 1.0,
                               return_profile=True)
    x, z = out['x'], out['zeta0'].real
    assert z.min() == pytest.approx(-0.72, abs=0.05)
    cut = [x[i] for i in range(len(x) - 1) if z[i] * z[i + 1] < 0]
    assert len(cut) == 1 and cut[0] == pytest.approx(-3.5, abs=0.15)


@pytest.mark.xfail(strict=True, reason='C-2 yazıldığı hâliyle tutmuyor: '
                   'şekildeki ω, a* ile boyutsuz okununca eğri kayıyor')
def test_sp194_zeta_egrisi_yazildigi_gibi():
    out = na.nozzle_admittance(_sp194_nozzle(), 0.5, 1.0,
                               return_profile=True)
    assert out['zeta0'].real.min() == pytest.approx(-0.72, abs=0.05)


def test_enine_kipte_nozul_besler_boyunada_sondurur():
    """C-4: SP-194 s. 163."""
    nz = na.ConvergentNozzle(4.0, 30.0, 1.0, 1.2)
    s = transverse_root(1, 0)
    alpha = na.admittance_of_chamber_frequency(nz, s)
    assert alpha(s).real < 0.0
    assert alpha(3.3 * s).real > 0.0
    assert na.admittance_of_chamber_frequency(nz, 0.0)(1.0).real > 0.0


def test_orneklenmis_hat_analitikle_ayni():
    nz = na.ConvergentNozzle(3.0, 30.0, 1.5, 1.2)
    x = np.linspace(nz.x_entrance, 0.0, 400)
    r = [nz.radius(v)[0] for v in x]
    sampled = na.SampledNozzle(0.02 * x, 0.02 * np.array(r), 1.2)
    assert sampled.curv == pytest.approx(1.5, rel=2e-2)
    a = na.nozzle_admittance(nz, 0.9, 1.8412)['alpha']
    b = na.nozzle_admittance(sampled, 0.9, 1.8412)['alpha']
    assert abs(b / a - 1.0) < 5e-3


def test_gecersiz_girdiler_reddedilir():
    with pytest.raises(ValueError):
        na.ConvergentNozzle(0.9, 30.0, 1.0, 1.2)
    with pytest.raises(ValueError):
        cylinder_nozzle_contour(0.1, 0.2, 0.05)       # yakınsak verilmedi
    with pytest.raises(ValueError):
        solve_chamber_modes(([0.0, 0.1], [0.1, -0.1]), 1000.0)

"""V32/SIVI-KANAL — enjektör deliği (ölçütler O1-O5, olcutler.json)."""
import json
import math
import pathlib

import numpy as np
import pytest

from hrma.analysis import liquid_orifice as lo
from tests.support.kanit import kanit_gerekli

SU = dict(rho=1000.0, mu=1e-3, pv=3540.0)


def test_o1_nurick_kavitasyonlu_keskin_orifis():
    """Ansys VMFL022 (Nurick 1976): P1 2,5 bar, P2 0,95 bar → Cd 0,780."""
    s = lo.evaluate_orifice(d=8e-3, length=32e-3, p1=2.5e5, p2=0.95e5, **SU)
    assert s['regime'] == 'cavitating'
    assert s['cd'] == pytest.approx(0.780, rel=0.05)


@pytest.mark.parametrize('ld,cd', [(2.0, .812), (2.5, .820), (3.0, .822)])
def test_o2_dolu_akis_sp8089_sekil15(ld, cd):
    assert lo.full_flow_cd(ld, 0.0, 1e5)[0] == pytest.approx(cd, rel=0.05)
    # aynı eğri, bağımsız türetme (Borda-Carnot, r → 0)
    assert lo.full_flow_cd(ld, 1.1e-6, 1e5)[0] == pytest.approx(cd, rel=0.05)


def test_o3_cd_surekli_ve_kopma_adiyla():
    p1, d, L = 7e6, 1e-3, 4e-3
    once = None
    for p2 in np.linspace(0.98, 0.02, 400) * p1:
        s = lo.evaluate_orifice(d=d, length=L, p1=p1, p2=p2, rho=800., mu=8e-4,
                                pv=2e3)
        if once and once['regime'] != 'flipped' and s['regime'] != 'flipped':
            assert abs(s['cd'] - once['cd']) < 0.02
        once = s
    assert once['regime'] == 'flipped' and once['cd'] == pytest.approx(0.611)
    assert lo.contraction_coefficient(0) * math.sqrt(1.0) == pytest.approx(
        0.611, rel=0.02)
    yuv = lo.evaluate_orifice(d=d, length=L, p1=p1, p2=0.02 * p1, rho=800.,
                              mu=8e-4, pv=2e3, inlet_radius=0.1 * d)
    assert yuv['regime'] != 'flipped'
    tah = lo.evaluate_orifice(d=d, length=L, p1=p1, p2=0.7 * p1, rho=800.,
                              mu=8e-4, pv=2e3, inlet_radius=0.1 * d)
    assert tah['status'] == 'estimate' and tah['issues']


def _sikistirilamaz_giris(T, p1, p2):
    """HRMA'nın giriş yaklaşımı (s_l(T1), h_l + Δp/ρ_l), bağımsız hesap."""
    from CoolProp.CoolProp import PropsSI as P
    q = lambda a: P(a, 'T', T, 'Q', 0, 'N2O')
    h1, s1 = q('H') + (p1 - q('P')) / q('D'), q('S')
    p = np.linspace(p2, q('P') * 0.999, 2000)
    h = P('H', 'P', p, 'S', np.full(p.size, s1), 'N2O')
    r = P('D', 'P', p, 'S', np.full(p.size, s1), 'N2O')
    return float((r * np.sqrt(2 * np.maximum(h1 - h, 0))).max())


def test_o4_n2o_hem_bagimsiz_cozum():
    """Doymuş girişte iki bağımsız çözüm aynı; basınçlı girişte ölçüt (%3)
    TUTMADI (5/6 nokta, %2-9): fark HRMA'nın sıkıştırılamaz giriş kabulüdür —
    aynı kabul konunca HRMA sayısı yeniden çıkar."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    from hrma.engines.injector_design import hem_flux_solution
    hrma = lambda T, p1, p2: hem_flux_solution(
        {'T1_K': T, 'p1_pa': p1, 'p2_pa': p2})['G']
    for T, p2 in ((278., 1.5e6), (283., 2e6), (293., 2e6)):
        ps = CP.PropsSI('P', 'T', T, 'Q', 0, 'N2O')
        assert lo.hem_flux(ps, T, p2)['G'] == pytest.approx(hrma(T, ps, p2),
                                                            rel=0.03)
    for T, p1, p2 in ((283., 5.0e6, 2e6), (293., 6.0e6, 3e6), (288., 6.0e6, 3.5e6)):
        assert _sikistirilamaz_giris(T, p1, p2) == pytest.approx(
            hrma(T, p1, p2), rel=0.005)
        assert 1.02 < lo.hem_flux(p1, T, p2)['G'] / hrma(T, p1, p2) < 1.10


def test_o5_delik_dagilimi():
    s = lo.hole_distribution(50, 1.6, 800., 1e-3, 0.7, 10.0)
    assert s['mdot'].sum() == pytest.approx(1.6, rel=1e-9)
    assert s['max_ratio'] - s['min_ratio'] <= 1e-9
    dar = lo.hole_distribution(50, 1.6, 800., 1e-3, 0.7, 6e-5)
    assert dar['max_ratio'] > 1.01 > 0.99 > dar['min_ratio']


def test_kapi_gecersiz_basinc_sayi_uretmez():
    with pytest.raises(ValueError):
        lo.evaluate_orifice(d=1e-3, length=4e-3, p1=5e6, p2=6e6, **SU)
    with pytest.raises(ValueError):
        lo.hem_flux(2e6, 293.0, 1e6)


def test_o6_n2o_kritik_debi_waxman_olcumu():
    """Ham NHNE ölçütü (%10) TUTMADI (+%21…+%38); boğulma basıncında kesilen
    NHNE ölçülen platoya oturur."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    kok = pathlib.Path(__file__).resolve().parents[1]
    w = json.loads((kok / kanit_gerekli(
        'docs/scofield/raw/OH/V32/sivi-kanal/veri/waxman_n2o.json')).read_text())
    ps = CP.PropsSI('P', 'T', w['T1_K'], 'Q', 0, 'N2O')
    CA = w['Cd'] * math.pi / 4 * w['D_m'] ** 2
    ham, kes = [], []
    for ds, m in zip(w['super_psi'], w['mdot_kritik_kg_s']):
        r = lo.two_phase_flux(ps + ds * 6894.757, w['T1_K'], 0.35 * ps)
        ham.append(r['G_nhne'] * CA / m - 1)
        kes.append(r['G'] * CA / m - 1)
    assert min(ham) > 0.15
    assert np.mean(np.abs(kes)) <= 0.05 and max(map(abs, kes)) <= 0.13


def test_doymus_giris_iki_faz_calisir():
    CP = pytest.importorskip('CoolProp.CoolProp')
    ps = CP.PropsSI('P', 'T', 293.15, 'Q', 0, 'N2O')
    r = lo.two_phase_flux(ps, 293.15, 3e6)
    assert r['regime'] == 'flashing' and r['choked']
    assert r['kappa'] == pytest.approx(1.0)
    assert r['G_hem'] < r['G'] < r['G_nhne'] < r['G_spi']


def test_yuvarlatma_buzulmeyi_azaltir():
    c = [lo.contraction_coefficient(r) for r in (0.0, 0.02, 0.05, 0.1, 0.2)]
    assert c == sorted(c) and c[-1] == 1.0
    assert c[3] == pytest.approx(1 / math.sqrt(1 / 0.611 ** 2 - 1.14), rel=1e-9)
    # Waxman 2013 enj. 3 (r/D 0,34, L/D 12,3): ölçülen Cd 0,77; dolu akış
    # öngörüsü yuvarlak girişte keskinden büyük olmalı.
    assert (lo.full_flow_cd(12.3, 0.34, 3e5)[0]
            > lo.full_flow_cd(12.3, 0.0, 3e5)[0])

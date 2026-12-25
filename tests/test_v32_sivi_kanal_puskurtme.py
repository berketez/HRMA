"""V32/SIVI-KANAL — damla boyu ve buharlaşma (ölçütler S1-S6, olcutler.json)."""
import json
import math
import pathlib

import numpy as np
import pytest

from hrma.analysis import liquid_spray as ls
from tests.support.kanit import kanit_gerekli

pytest.importorskip('CoolProp')
IN = 0.0254

KOK = pathlib.Path(__file__).resolve().parents[1]


def _veri(ad):
    """Kanıt dizinindeki yayımlanmış veri (docs'suz dalda gerekçeli atlar)."""
    return json.loads((KOK / kanit_gerekli(
        f'docs/scofield/raw/OH/V32/sivi-kanal/veri/{ad}')).read_text())


def _heptan(sigma, r_in=0.003, **ek):
    return ls.vaporize(
        [dict(liquid='n-Heptane', T0=500 / 1.8, V0=1200 * IN, D_m=2 * r_in * IN,
              sigma_g=sigma, share=1.0)], p=300 * 6894.757, T_gas=5000 / 1.8,
        M_gas=22.0, gamma=1.2, U_final=9600 * IN, L=1.0, **ek)


def _boylar(s, yuzde):
    return np.array([(ls.length_at(s['x'], s['total'], y / 100) or np.nan) / IN
                     for y in yuzde])


def test_s1_d2_yasasi_durgun_doygun_damla():
    """Isınma bittikten sonra d²(t) doğrusal; eğimi 8k ln(1+B)/(ρ cp_v)."""
    s = _heptan(1.0000001, quiescent=True, rtol=1e-8)
    z, T = s['z'][2], s['T'][2]
    t = s['x'] / (1200 * IN)
    m = (z < 0.5) & (z > 0.05)
    egim = -np.polyfit(t[m], z[m] * s['group_D'][2] ** 2, 1)[0]
    lq = ls.Liquid('n-Heptane', 300 * 6894.757, 500 / 1.8, 5000 / 1.8)
    Tw = float(T[m][-1])
    rho, _, hv, _ = lq.at(Tw)
    rho0 = lq.at(500 / 1.8)[0]
    k = ls.gas_transport(0.5 * (5000 / 1.8 + Tw), 22.0, 1.2)['k']
    B = lq.cpv * (5000 / 1.8 - Tw) / hv
    # z kütleden (soğuk yoğunlukla) tanımlı: d_gerçek² = z d0² (ρ0/ρ)^(2/3)
    K = 8 * k * math.log(1 + B) / (rho * lq.cpv) * (rho / rho0) ** (2 / 3)
    assert egim == pytest.approx(K, rel=0.01)


def test_s2_islak_termometre():
    s = _heptan(1.0000001)
    assert s['T'].max() == pytest.approx(
        _veri('tn4098_heptan.json')['islak_termometre_R'] / 1.8, rel=0.03)


def test_s3_tek_boy_damla_boylari():
    """%60-%95 ölçüt içinde (+0…+19 %). %99 noktası ölçütü TUTMADI
    (+%26, sınır ±%25); gevşetilmedi, burada bekçilenir."""
    d = _veri('tn4098_heptan.json')['sigma_1.0']
    e = _boylar(_heptan(1.0000001), d['yuzde']) / np.array(d['L_in']) - 1
    assert np.max(abs(e[1:5])) <= 0.25, e
    assert 0.20 < e[5] < 0.32, e


def test_s4_dagilimli_sprey_boylari():
    d = _veri('tn4098_heptan.json')['sigma_2.3']
    e = _boylar(_heptan(2.3), d['yuzde']) / np.array(d['L_in']) - 1
    assert np.max(abs(e[1:5])) <= 0.30, e


def test_s5_yaricap_ussu():
    a, b = (_boylar(_heptan(1.0000001, r_in=r), [90])[0]
            for r in (0.0015, 0.006))
    assert math.log(b / a) / math.log(4) == pytest.approx(1.45, abs=0.25)


def test_s6_sp8089_birim_cevrimi():
    """Eş. 2/4 ABD birimleriyle elle: V 100 ft/s, d 0,04 in, balmumu."""
    mu, sg, rho = 2.69e-3 * 1.4881639436, 17e-3, 47.7 * 16.018463374
    V, d = 100 * 0.3048, 0.04 * IN
    a = ls.smd_unlike_doublet(d, d, V, V, rho, rho, mu, sg)
    assert a['D_mass_median'] * 1e6 == pytest.approx(
        2.9e4 * 100 ** -0.766 * 0.04 ** 0.293, rel=1e-9)
    b = ls.smd_like_doublet(d, V, rho, mu, sg)
    assert b['D_mass_median'] * 1e6 == pytest.approx(
        1.6e5 / 100 * 0.04 ** 0.57 * (1.44 - 0.4404), rel=1e-9)


def test_bant_kapilari_sayi_uretmez():
    ort = dict(rho=800.0, mu=1e-3, sigma=0.02)
    a = ls.smd_unlike_doublet(1e-3, 1e-3, 40, 40, 800., 1100., 1e-3, .02,
                              angle_deg=90)
    assert a['D_mass_median'] is None and a['status'] == 'out_of_range'
    assert ls.smd_like_doublet(6e-3, 40, **ort)['D_mass_median'] is None
    assert ls.smd_coaxial(2e-3, 20., 22., 1100., 20., 2e-4,
                          .013)['D_mass_median'] is None
    ara = ls.smd_showerhead(1e-3, 40., 30., 800., 3.0, 1e-3, .02)
    assert ara['D_mass_median'] is None and ara['D_unchecked'] == 1e-3
    assert ls.smd_showerhead(1e-3, 5., 4., 800., 1.0, 1e-3,
                             .02)['D_mass_median'] == pytest.approx(1.89e-3)
    with pytest.raises(ValueError, match='RP-1 vapour pressure'):
        ls.Liquid('rp1', 1.5e6, 300.0, 3300.0)


def test_s8_ingebo_olculmus_damla_boylari():
    d = _veri('ingebo_tn4222.json')
    e = []
    for _, vj, va, dj, _, d30 in d['satirlar']:
        s = ls.smd_ingebo_impinging(dj * IN, vj * .3048, (va - vj) * .3048)
        assert s['status'] == 'evaluated'
        e.append(s['D30'] * 1e6 / d30 - 1)
    assert np.mean(np.abs(e)) <= 0.10, e
    from CoolProp.CoolProp import PropsSI as P
    h = [P(a, 'T', 301., 'P', 1e5, 'n-Heptane') for a in 'DV']
    sg = P('I', 'T', 301., 'Q', 0, 'n-Heptane')
    for dj in (0.029, 0.060, 0.089):
        a = ls.smd_ingebo_impinging(dj * IN, 30.48, 30.48)['D_mass_median']
        b = ls.smd_like_doublet(dj * IN, 30.48, *h, sg, 90.0)['D_mass_median']
        assert b == pytest.approx(a, rel=0.40)
    assert ls.smd_ingebo_impinging(1e-3, 60., 60., fluid='rp1'
                                   )['D_mass_median'] is None

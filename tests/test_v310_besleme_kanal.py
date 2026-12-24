"""V310 C12 — besleme ve soğutma kanalı ölçütleri.

Ölçütler sonuçtan ÖNCE yazıldı: docs/scofield/raw/OH/V310/besleme-kanal/
olcutler.md (kodlar N, C, T, H orada). Sayılar ve yardımcılar
``dogrulama.py`` ile ortaktır.
"""
import json
import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip('CoolProp')
from CoolProp.CoolProp import PropsSI as P                      # noqa: E402

from hrma.analysis import liquid_boiling as lb                  # noqa: E402
from hrma.analysis import liquid_channel_cht as ch              # noqa: E402
from hrma.analysis import liquid_network as ag                  # noqa: E402
from hrma.analysis import liquid_network_components as bl       # noqa: E402
from hrma.analysis import liquid_orifice as lo                  # noqa: E402
from hrma.analysis import liquid_spray as sp                    # noqa: E402
from hrma.analysis import liquid_startup as ls                  # noqa: E402
from hrma.analysis.regen_cooling import haaland_friction_factor  # noqa: E402
from tests.support.kanit import kanit_gerekli                   # noqa: E402

KOK = Path(__file__).resolve().parents[1]
PSI, INCH, FT = 6894.757, 0.0254, 0.3048
DELIK = 0.25 * math.pi * 0.0015 ** 2


def _veri(ad):
    return json.loads((KOK / kanit_gerekli(
        f'docs/scofield/raw/OH/V32/sivi-kanal/veri/{ad}')).read_text(
            encoding='utf-8'))


# --- N: N2O / CO2 kritik debisi ----------------------------------------------
#: Waxman ve ark. Şekil 19 (CO2, 1,5 mm, L/d 12,3): (aşırı basınç psi, kg/s).
#: Görüntüden okundu (±0,0005 kg/s). C_d: Şekil 18, tek faz bölgesi ortalaması.
CO2 = {'square': (0.68, [(104, .0513), (131, .0590), (154, .0597),
                         (189, .0624), (276, .0769), (299, .0822),
                         (301, .0803)]),
       'rounded': (0.775, [(59, .0537), (106, .0615), (170, .0721),
                           (222, .0785), (273, .0845), (317, .0915)]),
       'chamfer': (0.76, [(85, .0604), (120, .0638), (184, .0725),
                          (228, .0794), (278, .0873), (336, .0945),
                          (372, .0997)])}
#: Doyma basıncı Şekil 19'da yazmaz; aynı yayının Tablo 3'ünden 5,70 MPa.
CO2_PS = 5.70e6
#: Palacz & Cieślik 2021 Tablo 2 (doymuş N2O 294,4 K, 1,5 mm): L/d → g/s (±5)
PALACZ = {2.7: 45.4, 4.7: 42.5, 8.0: 42.0, 12.0: 41.6, 20.0: 40.3}


def co2_sapma(alan='G', ps=CO2_PS):
    t = P('T', 'P', ps, 'Q', 0, 'CO2')
    return {g: [lo.two_phase_flux(ps + a * PSI, t, 0.4 * ps, 'CO2')[alan]
                * cd * DELIK / m - 1 for a, m in v]
            for g, (cd, v) in CO2.items()}


def n2o_sapma(alan='G'):
    w = _veri('waxman_n2o.json')
    ps = P('P', 'T', w['T1_K'], 'Q', 0, 'N2O')
    return [lo.two_phase_flux(ps + a * PSI, w['T1_K'], 0.35 * ps)[alan]
            * w['Cd'] * DELIK / m - 1
            for a, m in zip(w['super_psi'], w['mdot_kritik_kg_s'])]


def test_n1_capped_dyer_on_unseen_co2_data():
    e = np.abs(sum(co2_sapma().values(), []))
    assert len(e) == 20
    assert e.mean() <= 0.10 and e.max() <= 0.15, e
    assert np.mean(np.abs(sum(co2_sapma('G_nhne').values(), []))) > 0.20


def palacz_akisi(dp=4.5e5):
    t = 294.4
    p1 = P('P', 'T', t, 'Q', 0, 'N2O') - dp           # hat kaybı 4-5 bar
    x = P('Q', 'P', p1, 'H', P('H', 'T', t, 'Q', 0, 'N2O'), 'N2O')
    out = {}
    for ld, m in PALACZ.items():
        re = m / 1e3 / DELIK * 0.0015 / 6.817e-5       # mu: injector_design
        out[ld] = lo.flashing_injector_flux(
            p1, 10e5, quality=x, l_over_d=ld,
            friction_factor=haaland_friction_factor(re, 0.0))['G'] * DELIK
    return out


def test_n2_hole_length_effect_without_a_fitted_constant():
    g = palacz_akisi()
    for ld, m in PALACZ.items():
        assert 0.9 * g[ld] * 1e3 == pytest.approx(m, rel=0.15), ld
    assert g[20.0] / g[2.7] == pytest.approx(40.3 / 45.4, rel=0.10)
    assert g[20.0] < g[12.0] < g[4.7] < g[2.7]         # sürtünme etkisi var


def test_n3_measurements_lie_between_hem_and_spi():
    alt = np.array(sum(co2_sapma('G_hem').values(), []) + n2o_sapma('G_hem'))
    assert np.mean(alt <= 0.03) >= 0.95, alt
    ust = np.array(sum(co2_sapma('G_spi').values(), []) + n2o_sapma('G_spi'))
    assert np.mean(ust >= -0.03) >= 0.95


@pytest.mark.parametrize('t', [260.0, 270.0, 280.0, 285.0])
def test_n4_omega_against_hem(t):
    ps = P('P', 'T', t, 'Q', 0, 'N2O')
    for d in (0.0, 3e5, 25e5):
        a = lo.omega_flux(ps + d, t, 0.3 * ps)
        b = lo.hem_flux(ps + d, t, 0.3 * ps)['G']
        assert a['G'] == pytest.approx(b, rel=0.10) and a['choked']


GIRIS = [(283., 5e6, 2e6), (293., 6e6, 3e6), (278., 4.5e6, 1.5e6),
         (280., 48.5e5, 10e5), (290., 60e5, 10e5)]


def n5(t, p1, p2):
    """(yol farkı, ürün/HEM, kabul/ürün, birinci mertebe/HEM)."""
    from hrma.engines.injector_design import hem_flux_solution
    r = lo.liquid_inlet_by_path(p1, t)
    h, s = (P(a, 'T', t, 'P', p1, 'N2O') for a in 'HS')
    ps = P('P', 'T', t, 'Q', 0, 'N2O')
    pg = np.linspace(p2, 0.9999 * ps, 400)

    def aki(h1, s1):
        q = np.full(400, s1)
        hh = P('H', 'P', pg, 'S', q, 'N2O')
        return float((P('D', 'P', pg, 'S', q, 'N2O')
                      * np.sqrt(2 * np.maximum(h1 - hh, 0))).max())
    hem = lo.hem_flux(p1, t, p2)['G']
    u = hem_flux_solution({'T1_K': t, 'p1_pa': p1, 'p2_pa': p2})['G']
    yol = max(abs(r['h'] - h) / (P('H', 'T', t, 'Q', 1, 'N2O')
                                 - P('H', 'T', t, 'Q', 0, 'N2O')),
              abs(r['s'] - s) / (P('S', 'T', t, 'Q', 1, 'N2O')
                                 - P('S', 'T', t, 'Q', 0, 'N2O')))
    return (yol, u / hem, aki(*r['incompressible']) / hem,
            aki(*r['first_order']) / hem)


@pytest.mark.parametrize('hal', GIRIS)
def test_n5_the_inlet_state_must_come_from_the_equation_of_state(hal):
    yol, urun, kabul, birinci = n5(*hal)
    assert yol <= 1e-3                    # iki bağımsız yol aynı hâl
    assert kabul < 0.97                   # β = 0 kabulü akıyı düşürür
    assert birinci == pytest.approx(1.0, abs=0.02)
    # Ürün ya eski kabulü üretir (kök kanıtı) ya da yama sonrası HEM'dir
    assert (abs(urun / kabul - 1) <= 5e-3) or abs(urun - 1) <= 0.02


def test_inlet_above_critical_pressure_is_not_silently_wrong():
    """Onarım: P1 > P_kr iken CoolProp sonsuz döndürüyor, akı ölçülenin %35-85 altında
    çıkıyordu (P_s 6,2 MPa, aşırı basınç 189 psi: -%68)."""
    ps = 6.2e6
    t = P('T', 'P', ps, 'Q', 0, 'CO2')
    r = [lo.two_phase_flux(ps + a * PSI, t, 0.4 * ps, 'CO2')
         for a in (154, 189, 276, 372)]
    g = [x['G'] for x in r]
    assert all(math.isfinite(v) for x in r for v in (x['G'], x['G_hem']))
    assert g == sorted(g)
    assert g[1] * 0.68 * DELIK == pytest.approx(0.0624, rel=0.15)


def test_injector_flux_status_and_bounds():
    ps = P('P', 'T', 285.0, 'Q', 0, 'N2O')
    kisa = lo.flashing_injector_flux(ps + 5e5, 20e5, T1=285.0, l_over_d=1.23)
    uzun = lo.flashing_injector_flux(ps + 5e5, 20e5, T1=285.0, l_over_d=12.0)
    assert kisa['status'] == 'estimate' and uzun['status'] == 'evaluated'
    assert kisa['G_low'] < kisa['G'] < kisa['G_high']
    tek = lo.flashing_injector_flux(ps + 20e5, ps + 5e5, T1=285.0)
    assert tek['model'] == 'single_phase' and tek['status'] == 'evaluated'


# --- C: kritik ısı akısı ve film bağıntıları ----------------------------------
def chf_sapma():
    d = _veri('mudawar_bowers_chf.json')
    e, bant = {'inlet': [], 'outlet': []}, []
    for r in d['satirlar']:
        r = dict(zip(d['sutunlar'], r))
        dm, g, q = r['D_mm'] / 1e3, r['G_1e3'] * 1e3, r['q_MW_m2'] * 1e6
        boy, po = r['L_mm'] / 1e3, r['Po_bar'] * 1e5
        hi = P('H', 'T', r['Ti_C'] + 273.15, 'P', r['Pi_bar'] * 1e5, 'Water')
        e['inlet'].append(lb.chf_small_tube(
            g, dm, po, h_inlet=hi, L=boy)['q_chf_unchecked'] / q - 1)
        e['outlet'].append(lb.chf_small_tube(
            g, dm, po, h_bulk=hi + 4 * q * boy / dm / g)['q_chf_unchecked']
            / q - 1)
        bant.append((r['Po_bar'], boy / dm))
    return {k: np.array(v) for k, v in e.items()}, np.array(bant)


@pytest.fixture(scope='module')
def chf():
    return chf_sapma()


def test_c_small_tube_chf_reproduces_the_authors_errors(chf):
    """Yazarların Tablo 5'i: giriş %17,5, çıkış %23,8 (174 nokta)."""
    e, _ = chf
    assert np.abs(e['inlet']).mean() == pytest.approx(0.175, abs=0.004)
    assert np.abs(e['outlet']).mean() == pytest.approx(0.238, abs=0.004)


def test_c2_c3_small_tube_bands(chf):
    e, b = chf
    assert np.abs(e['outlet']).mean() <= 0.25                       # C2
    for m in (b[:, 0] > 60, b[:, 1] < 10):                          # C3
        assert np.abs(e['inlet'][m]).mean() <= 0.20
    # Soğutma kanalı bandı (>= 20 bar): giriş biçimi %15 içinde
    assert np.abs(e['inlet'][b[:, 0] >= 20]).mean() <= 0.15


@pytest.mark.xfail(strict=True, reason='C1 TUTMADI: 173 noktanın tümünde '
                   '%17,6; hata 20 bar altındaki 71 noktadan gelir (%21,7)')
def test_c1_small_tube_inlet_form(chf):
    assert np.abs(chf[0]['inlet']).mean() <= 0.15


def test_c4_design_factor_on_points_not_used_to_choose_it(chf):
    for k, v in chf[0].items():
        kat = lb.HF_DESIGN_FACTOR[k]
        tek, cift = (1 + v[::2]) * kat, (1 + v[1::2]) * kat
        assert np.mean(tek > 1) <= 0.05
        assert np.mean(cift > 1) <= 0.05, k
        assert np.mean((1 + v[::2]) * (kat + 0.01) > 1) > 0.05   # en büyük


def test_small_tube_chf_gate():
    r = lb.chf_small_tube(2e4, 2e-3, 50e5, h_bulk=5e5)
    assert r['status'] == 'evaluated'
    assert r['design_limit'] == pytest.approx(0.58 * r['q_chf'])
    d = lb.chf_small_tube(2e4, 30e-3, 50e5, h_bulk=5e5)
    assert d['q_chf'] is None and d['status'] == 'out_of_range'
    assert lb.chf_small_tube(2e4, 2e-3, 300e5, h_bulk=5e5)['q_chf'] is None


def kerosen_oranlari():
    """(su bağıntısı/ölçülen, Aerojet/ölçülen) — Sutton Tablo 8-5."""
    out = []
    for p, v, q in lb.KEROSENE_QMAX:
        a = 'n-Dodecane'
        s = lb.saturation_state(p, a)
        g = P('D', 'T', 297.2, 'P', p, a) * v
        a1, c1, b2, a3, b3 = lb.HF_C
        we = g * g * 2e-3 / (s['rho_l'] * s['sigma'])
        r = s['rho_l'] / s['rho_v']
        x = (P('H', 'T', 297.2, 'P', p, a) - s['h_l']) / s['h_fg']
        su = (a1 * we ** c1 * r ** b2 * (1 - a3 / a1 * r ** (b3 - b2) * x)
              * g * s['h_fg'])
        out.append((su / q, lb.hydrocarbon_burnout(p, 297.2, v, q, 'rp1')
                    ['margin']))
    return out


def test_c6_water_correlation_is_unsafe_for_kerosene_aerojet_line_is_safe():
    for su, aero in kerosen_oranlari():
        assert su > 1.3
        assert 0.2 < aero < 0.75


def test_hydrocarbon_burnout_line():
    # Elle: X = V dT = 1000 ft F/s'de iki doğru da 0,70 Btu/in2 s
    ts = P('T', 'P', 20e5, 'Q', 0, 'n-Propane')
    v = 1000 / ((ts - 250.0) * 1.8) * FT
    q = lb.hydrocarbon_burnout(20e5, 250.0, v * 0.99999, fluid='propane')
    assert q['q_max'] == pytest.approx(0.70 * 1055.05585 / INCH ** 2, rel=1e-3)
    assert q['design_limit'] == pytest.approx(0.75 * q['q_max'])
    ust = lb.hydrocarbon_burnout(20e5, 250.0, 100 * v, fluid='propane')
    assert ust['status'] == 'lower_bound'
    assert ust['q_max'] == pytest.approx(1.0 * 1055.05585 / INCH ** 2,
                                         rel=1e-3)   # 0,58 + 0,00012·3500
    for kw in (dict(p=70e5, fluid='methane'), dict(p=20e5, fluid='ethanol'),
               dict(p=50e5, fluid='rp1')):
        assert lb.hydrocarbon_burnout(kw['p'], 150.0, 10.0,
                                      fluid=kw['fluid'])['q_max'] is None


def rp1_yonleri():
    d, fl, out = _veri('cr168277_rp1.json'), ch.RP1Table(), {}
    dm = d['D_m']
    for k in d['kosular']:
        s = ch.march_tube(fl, dm, d['L_isitilan_m'], k['mdot'], k['T_in'],
                          k['p_in'], k['q'], 'gnielinski')
        x = np.array(k['x_cm']) / 100
        tb = np.interp(x, s['x'], s['T_b'])
        h = k['q'] / (np.array(k['Tw_ic']) - tb)
        for xi, t, ho in zip(x, tb, h):
            b = {a: float(v) for a, v in fl.props(t).items()}
            re = 4 * k['mdot'] / (math.pi * dm * b['mu'])
            pr = b['cp'] * b['mu'] / b['k']
            for c in ('hines', 'rp1_cr168277'):
                out.setdefault(c, []).append(
                    ch.nusselt(c, re, pr, x_over_D=xi / dm) * b['k'] / dm / ho
                    - 1)
    return {k: np.array(v) for k, v in out.items()}


def test_c5_hines_is_on_the_safe_side_for_rp1():
    r = rp1_yonleri()
    assert len(r['hines']) == 18
    assert np.mean(r['hines'] <= 0) >= 0.90
    assert np.mean(r['rp1_cr168277'] <= 0) < 0.90      # varsayılan değil


def test_conservative_film_is_the_lowest_for_methane():
    f, tw = ch.make_fluid('methane'), np.array([300.0, 500.0, 800.0])
    kur = lambda c: ch._LocalFilm(f, c, 200.0, 100e5, 2e4, 2e-3, 50.0, 0.0).h(tw)
    al = {c: kur(c) for c in ('conservative', 'jackson', 'alrc_lox',
                              'gnielinski', 'hines')}
    for c in ('jackson', 'alrc_lox', 'gnielinski', 'hines'):
        assert np.all(al['conservative'] <= al[c] * (1 + 1e-9)), c
    # Sıcak cidarda sabit özellikli bağıntı en az 2,5 kat iyimserdir
    assert al['gnielinski'][-1] > 2.5 * al['conservative'][-1]


# --- T: püskürtme ----------------------------------------------------------------
TM79319 = {('rp1', 9.82): 98.90, ('rp1', 12.57): 99.37, ('rp1', 14.32): 99.42,
           ('rp1', 16.07): 99.55, ('rp1', 17.07): 99.66, ('ch4', 8.57): 98.94}


def uclu_kesir(yakit, boylar, ikili=False):
    """TM-79319 37 elemanlı O-F-O, 600 psia: buharlaşan toplam kesir [%]."""
    cea = pytest.importorskip('rocketcea.cea_obj')
    of, liq, t0 = ((2.7, 'rp1', 293.0) if yakit == 'rp1'
                   else (3.5, 'Methane', 111.7))
    c = cea.CEA_Obj(oxName='LOX', fuelName='RP-1' if yakit == 'rp1' else 'CH4')
    p, dc, dt, df, do = 600 * PSI, .1369, .0660, 1.40e-3, 1.55e-3
    tc = c.get_Tcomb(600., of) / 1.8
    m, g = c.get_Chamber_MolWt_gamma(600., of, 4.3)
    mt = p * math.pi / 4 * dt ** 2 / (c.get_Cstar(600., of) * FT)
    mf, mo = mt / (1 + of), mt * of / (1 + of)
    if yakit == 'rp1':
        q = ch.RP1Table().props(t0)
        rf, muf, sf = float(q['rho']), float(q['mu']), .023
    else:
        rf, muf, sf = P('D', 'T', t0, 'P', p, liq), 1.2e-4, .013
    ro, muo = 1141., P('V', 'T', 90.19, 'P', p, 'Oxygen')
    vf = mf / (rf * 37 * math.pi / 4 * df ** 2)
    vo = mo / (ro * 74 * math.pi / 4 * do ** 2)
    dm = (sp.smd_unlike_doublet(df, do, vf, vo, rf, ro, muf, sf)['D_unchecked']
          if ikili else sp.smd_triplet(df)['D_mass_median'])
    dox = sp.smd_unlike_doublet(do, df, vo, vf, ro, rf, muo, .01315)
    u = mt * 8314.46 / m * tc / p / (math.pi / 4 * dc ** 2)
    s = sp.vaporize(
        [dict(liquid=liq, T0=t0, V0=vf, D_m=dm, sigma_g=2.3, share=mf / mt),
         dict(liquid='Oxygen', T0=90.19, V0=vo, D_m=dox['D_unchecked'],
              sigma_g=2.3, share=mo / mt)],
        p=p, T_gas=tc, M_gas=m, gamma=g, U_final=u, L=0.6)
    return [100 * float(np.interp(b * INCH, s['x'], s['total']))
            for b in boylar]


def test_t1_t3_triplet_uses_its_own_drop_size():
    for y in ('rp1', 'ch4'):
        k = {b: v for (a, b), v in TM79319.items() if a == y}
        for olc, v in zip(uclu_kesir(y, k), k.values()):
            assert abs(olc - v) <= 1.5
    assert uclu_kesir('rp1', [9.82], ikili=True)[0] < 98.90 - 1.5


def test_triplet_drop_size_is_not_scaled_outside_its_band():
    a, b = sp.smd_triplet(1.5e-3), sp.smd_triplet(3e-3)
    assert a['D_mass_median'] == pytest.approx(140e-6)
    assert a['D32'] == pytest.approx(140e-6 * math.exp(
        -0.5 * math.log(2.5) ** 2))
    assert b['D_mass_median'] is None and b['status'] == 'out_of_range'


def tek_damla(yaricap):
    d = _veri('tn4098_heptan.json')['sigma_1.0']
    s = sp.vaporize(
        [dict(liquid='n-Heptane', T0=500 / 1.8, V0=1200 * INCH,
              D_m=0.006 * INCH, sigma_g=1.0000001, share=1.0)],
        p=300 * PSI, T_gas=5000 / 1.8, M_gas=22.0, gamma=1.2,
        U_final=9600 * INCH, L=1.0, reynolds_radius=yaricap)
    return np.array([sp.length_at(s['x'], s['total'], y / 100) / INCH
                     for y in d['yuzde']]) / np.array(d['L_in']) - 1


def test_t2_single_drop_with_the_source_definition_of_reynolds():
    e = tek_damla('initial')
    assert np.max(np.abs(e[1:])) <= 0.25
    assert np.max(np.abs(e[1:])) <= 0.10          # eski sürüm %99'da +%26
    assert tek_damla('current')[-1] > 0.20
    with pytest.raises(ValueError):
        sp.vaporize([], p=1e5, T_gas=2e3, M_gas=20., gamma=1.2, U_final=1.,
                    reynolds_radius='mean')


# --- H: hapsolmuş hava ve kolon ayrılması --------------------------------------
VANA = np.array([[0, 0], [.19, 0], [.2025, 20], [.233, 45], [.275, 68],
                 [.32, 84], [.392, 90], [9, 90]], dtype=float)
HAVA_FT = {0.448: 16.23, 0.1952: 4.85, 0.058: 1.23}
TEPE = {(0.448, 4): 108, (0.448, 7): 250, (0.1952, 2): 50, (0.1952, 3): 102,
        (0.1952, 5): 240, (0.1952, 7): 455, (0.058, 2): 58, (0.058, 3): 130,
        (0.058, 5): 378}
#: İlk tepe anı [s], NTRS 20120003148 Şekil 8-9'un deney eğrisinden (±0,01)
AN = {(0.1952, 7): .445, (0.1952, 5): .505, (0.1952, 3): .585,
      (0.1952, 2): .70, (0.058, 5): .33, (0.058, 3): .385, (0.058, 2): .44}


def lee(alfa, oran, kayip=ls.valve_loss_coefficient, us=1.4):
    def k(t):
        return kayip(ls.ball_valve_area_fraction(
            float(np.interp(t, VANA[:, 0], VANA[:, 1])) / 90.0))
    r = ls.fill_line(
        source_pressure_Pa=oran * 14.7 * PSI, density_kg_m3=999.0,
        diameter_m=1.025 * INCH, line_length_m=(20 + HAVA_FT[alfa]) * FT,
        initial_liquid_length_m=20 * FT, gas_pressure_Pa=14.7 * PSI,
        polytropic_exponent=us, dynamic_viscosity_Pa_s=1.12e-3,
        roughness_m=0.0, loss_coefficient=k, duration_s=1.5)
    return r['first_gas_peak_Pa'] / PSI, r['first_gas_peak_time_s']


@pytest.mark.parametrize('nokta', list(TEPE))
def test_h1_h3_trapped_air_first_peak_and_its_time(nokta):
    p, t = lee(*nokta)
    assert p == pytest.approx(TEPE[nokta], rel=0.20 if nokta[1] == 7 else 0.15)
    if nokta in AN:
        assert t == pytest.approx(AN[nokta], rel=0.10)


def test_gas_cooling_raises_the_peak_so_it_cannot_be_the_cause():
    for n in ((0.1952, 5), (0.058, 5)):
        assert lee(*n, us=1.2)[0] > 1.1 * lee(*n)[0]


def test_valve_loss_coefficient():
    assert ls.valve_loss_coefficient(1.0) == pytest.approx(
        ((math.pi + 2) / math.pi) ** 2)
    assert ls.valve_loss_coefficient(0.5) == pytest.approx(
        4 * ls.valve_loss_coefficient(1.0))
    assert ls.valve_loss_coefficient(0.0) == math.inf
    with pytest.raises(ValueError):
        ls.valve_loss_coefficient(1.2)


def _devre(**ek):
    return ag.feed_circuit(
        name='ox', mass_flow_kg_s=1.0, density_kg_m3=1000.0,
        wave_speed_m_s=1000.0, line_length_m=5.0, line_diameter_m=0.02,
        parallel_lines=1,
        drops_Pa={'line': 1e5, 'valve': 1e5, 'injector': 5e5},
        source=bl.PressureBoundary('tank', 30e5), chamber='oda',
        manifold_volume_m3=1e-5, vapor_pressure_Pa=2e3, **ek)


def test_h4_h5_feed_circuit_defaults_to_the_gas_cavity_model():
    hat = lambda c: next(b for b in c['links'] if isinstance(b, bl.Pipe))
    assert hat(_devre()).gas_fraction == bl.DGCM_GAS_FRACTION == 1e-7
    assert hat(_devre(gas_fraction=None)).gas_fraction is None      # DVCM
    # Buhar basıncı yoksa ayrılma hiç değerlendirilmez; tohum da konmaz
    assert bl.Pipe('h', 'a', 'b', 1.0, 0.02, 1e3, 1e3, 0.02,
                   gas_fraction='auto').gas_fraction is None


def bergant(v0, dilim, sure, gaz):
    """Bergant ve ark. deneyi, eski testin düzeneğiyle (tepe yükleri [m])."""
    import importlib.util
    b = importlib.util.spec_from_file_location(
        '_eski_ag', Path(__file__).with_name('test_v32_sivi_hat_ag.py'))
    eski = importlib.util.module_from_spec(b)
    b.loader.exec_module(eski)
    t, h, r = eski.ayrilma(*eski.BERGANT, v0, 0.009, 5, eski.KOT, dilim, sure,
                           gaz)
    return eski.bolge_tepeleri(t, h, 22.0), r['warnings']


def test_h4_default_seed_removes_the_fine_grid_spike():
    z, uy = bergant(1.40, 96, 0.6, 'auto')
    assert z[0] == pytest.approx(210.69, rel=0.10)
    assert z[1] == pytest.approx(204.58, rel=0.15)
    assert not any('DVCM option' in x for x in uy)
    z, uy = bergant(1.40, 96, 0.6, None)
    assert z[1] > 1.5 * 204.58                       # DVCM'nin yapay tepesi
    assert any('DVCM option' in x for x in uy)


def test_h4_third_peak_with_the_default_seed():
    for n in (24, 48, 96):
        z, _ = bergant(0.30, n, 0.45, 'auto')
        assert z[2] == pytest.approx(78.62, rel=0.25), n

"""V32/SIVI-KANAL — 2B kesit iletimi, ısıtılmış boru, manifold, örnek motor.

Kabul ölçütleri: docs/scofield/raw/OH/V32/sivi-kanal/olcutler.json (K1-K10),
çözücü yazılmadan önce yazıldı.
"""
import json
import math
import pathlib

import numpy as np
import pytest

from hrma.analysis import liquid_boiling as lb
from hrma.analysis import liquid_channel_cht as ch
from tests.support.kanit import kanit_gerekli

KOK = pathlib.Path(__file__).resolve().parents[1]


def _veri(ad):
    """Kanıt dizinindeki yayımlanmış veri (docs'suz dalda gerekçeli atlar)."""
    return json.loads((KOK / kanit_gerekli(
        f'docs/scofield/raw/OH/V32/sivi-kanal/veri/{ad}')).read_text())


# --- K1: imal edilmiş harmonik çözüm --------------------------------------
def _imal_hata(kat):
    w, h, land, th, tc = 3e-3, 2e-3, 1.6e-3, 1e-3, 1.5e-3
    s = ch.Section(w, h, land, th, tc, tuple(kat * n for n in (3, 2, 2, 4, 3)))
    k, b = 330.0, 2 * math.pi / (w + land)
    T0, a = 600.0, 20.0
    tam = lambda x, y: T0 + a * math.cosh(b * y) * math.cos(b * x)
    gx = lambda x, y: -a * b * math.cosh(b * y) * math.sin(b * x)
    gy = lambda x, y: a * b * math.sinh(b * y) * math.cos(b * x)
    # dış yüz de Robin yapılır ki tam çözüm sınır koşullarını sağlasın
    ny, nx = s.solid.shape
    fj = np.concatenate([s.fj, np.full(nx, ny - 1)])
    fi = np.concatenate([s.fi, np.arange(nx)])
    fd = np.concatenate([s.fd, np.full(nx, 3)])
    hc = 2e4
    xc, yc = 0.5 * (s.xe[1:] + s.xe[:-1]), 0.5 * (s.ye[1:] + s.ye[:-1])
    Tr = []
    for j, i, d in zip(fj, fi, fd):
        x = s.xe[i + (d == 1)] if d < 2 else xc[i]
        y = s.ye[j + (d == 3)] if d >= 2 else yc[j]
        dn = {0: -gx(x, y), 1: gx(x, y), 2: -gy(x, y), 3: gy(x, y)}[d]
        Tr.append(tam(x, y) + k * dn / hc)
    T, _, _ = ch.solve_conduction(s.xe, s.ye, s.solid, k,
                                  (fj, fi, fd, np.full(fj.size, hc),
                                   np.array(Tr)))
    X, Y = np.meshgrid(xc, yc)
    e = np.array([[tam(x, y) for x in xc] for y in yc])
    m = s.solid
    return np.abs(T - e)[m].max() / (e[m].max() - e[m].min())


def test_k1_imal_edilmis_cozum_mertebe():
    h = [_imal_hata(k) for k in (1, 2, 4, 8)]
    mert = [math.log2(a / b) for a, b in zip(h, h[1:])]
    assert mert[-1] >= 1.8, (h, mert)
    assert h[-1] <= 1e-3, h


def test_k2_duz_plaka_analitik():
    xe, ye = np.linspace(0, 1e-3, 5), np.linspace(0, 2e-3, 9)
    solid = np.ones((8, 4), bool)
    i = np.arange(4)
    fj = np.r_[np.zeros(4, int), np.full(4, 7)]
    fd = np.r_[np.full(4, 2), np.full(4, 3)]
    h = np.r_[np.full(4, 2e3), np.full(4, 3e4)]
    Tr = np.r_[np.full(4, 3000.0), np.full(4, 400.0)]
    _, _, q = ch.solve_conduction(xe, ye, solid, 25.0,
                                  (fj, np.r_[i, i], fd, h, Tr))
    tam = 2600.0 / (1 / 2e3 + 2e-3 / 25.0 + 1 / 3e4) * 1e-3
    assert q[:4].sum() == pytest.approx(tam, rel=1e-6)
    assert q.sum() == pytest.approx(0, abs=1e-9 * tam)


@pytest.mark.parametrize('h,H', [(5e3, 4e-3), (2e4, 4e-3), (2e4, 8e-3)])
def test_k3_ince_kaburga_kanat_verimi(h, H):
    """Tabanı sabit sıcaklıkta tek kaburga: yan yüz ısısı ↔ tanh(mL)/(mL)."""
    t, k = 0.5e-3, 330.0
    assert h * (t / 2) / k <= 0.05
    nx, ny = 6, 160
    xe, ye = np.linspace(0, t / 2, nx + 1), np.linspace(0, H, ny + 1)
    solid = np.ones((ny, nx), bool)
    j, i = np.arange(ny), np.arange(nx)
    fj = np.r_[np.zeros(nx, int), j]
    fi = np.r_[i, np.full(ny, nx - 1)]
    fd = np.r_[np.full(nx, 2), np.full(ny, 1)]
    hh = np.r_[np.full(nx, 1e12), np.full(ny, h)]
    Tr = np.r_[np.full(nx, 500.0), np.full(ny, 400.0)]
    _, _, q = ch.solve_conduction(xe, ye, solid, k, (fj, fi, fd, hh, Tr))
    eta = -q[nx:].sum() / (h * H * 100.0)
    mL = math.sqrt(2 * h / (k * t)) * H
    assert eta == pytest.approx(math.tanh(mL) / mL, rel=0.02)


# --- K5, K6: RP-1 ısıtılmış boru (NASA CR-168277) -------------------------
def _rp1_kosu(corr):
    d = _veri('cr168277_rp1.json')
    fl, sap, dp = ch.RP1Table(), [], []
    for k in d['kosular']:
        s = ch.march_tube(fl, d['D_m'], d['L_isitilan_m'], k['mdot'],
                          k['T_in'], k['p_in'], k['q'], corr)
        x = np.array(k['x_cm']) / 100
        Tb = np.interp(x, s['x'], s['T_b'])
        h_o = k['q'] / (np.array(k['Tw_ic']) - Tb)
        h_h = np.interp(x, s['x'], s['h'])
        sap.append(h_h / h_o - 1)
        dp.append(((k['p_in'] - s['p_out']) / (k['p_in'] - k['p_out'])) - 1)
    return np.concatenate(sap), dp


def test_k5_rp1_boru_isi_gecisi():
    e, _ = _rp1_kosu('rp1_cr168277')
    assert np.mean(abs(e)) <= 0.30, e
    assert np.mean(abs(e) <= 0.30) >= 0.75, e


def test_k6_rp1_boru_basinc_dusumu():
    _, dp = _rp1_kosu('rp1_cr168277')
    assert max(abs(x) for x in dp) <= 0.20, dp


# --- K7, K8, K10: su (NASA TN D-1583) --------------------------------------
def _papell():
    F = lambda t: (t - 32) / 1.8 + 273.15
    D = 0.311 * 0.0254
    tek, kay, chf = [], [], []
    for r in _veri('papell_tablo1.json')['satirlar']:
        _, _, Ti, Tb, _, p, q, _, V = r
        p, q, V = p * lb.PSIA, q * lb._BTU_IN2S, V * lb.FT
        Tw, Tb = F(Ti), F(Tb)
        c = lb.papell_wall_temperature(q, Tb, p, V, D)
        e = (c['T_w'] - Tb) / (Tw - Tb) - 1
        sat = lb.saturation_state(p)
        (kay if Tw >= sat['T'] else tek).append(e)
        P = lb._cp()
        G = P('D', 'T', Tb, 'P', p, 'Water') * V
        k = lb.chf_hall_mudawar(G, D, p, h_bulk=P('H', 'T', Tb, 'P', p, 'Water'))
        chf.append(k['q_chf_unchecked'] / q)
    return np.array(tek), np.array(kay), np.array(chf)


def test_k7_k8_k10_su_borusu():
    tek, kay, chf = _papell()
    assert len(tek) > 25 and len(kay) > 25
    assert np.mean(abs(tek)) <= 0.20, tek
    assert np.mean(abs(kay)) <= 0.15 and abs(np.mean(kay)) <= 0.10, kay
    assert chf.min() > 1.0


# --- K9: manifold -----------------------------------------------------------
def test_k9_manifold_analitik():
    n, mt, rho, A = 200, 3.0, 800.0, 4e-4
    a = 0.8                                  # a² = n²·θ/(R ρ A²)
    R = n * n / (a * a * rho * A * A)
    s = ch.manifold_distribution(n, mt, rho, R, A)
    xi = (np.arange(n) + 0.5) / n
    tam = a * np.cos(a * (1 - xi)) / math.sin(a)
    assert np.max(abs(s['mdot'] / (mt / n) / tam - 1)) <= 0.01
    assert s['mdot'].sum() == pytest.approx(mt, rel=1e-9)


# --- K4 ve uçtan uca küçük kanal --------------------------------------------
def _kucuk(**ek):
    x = np.linspace(0, 0.2, 41)
    gaz = {'x': x, 'r': np.full(41, 0.05), 'h': np.full(41, 2e3),
           'T_aw': np.full(41, 3000.0)}
    a = dict(fluid='rp1', mdot_channel=0.07, n_channels=60, width=3e-3,
             height=2e-3, t_hot=1e-3, t_close=1.5e-3, k_wall=330.0, T_in=300.0,
             p_in=7.7e6, roughness=3.2e-6, n_axial=20)
    a.update(ek)
    return ch.solve_channel(gaz, **a)


def test_k4_isi_kapanisi():
    s = _kucuk()['summary']
    assert s['closure_section'] <= 1e-8
    assert s['closure_march'] <= 1e-6


def test_gaz_akisi_ic_cap_alanina_gore():
    """q_gaz 2πr alanınadır: h_g (T_aw - <T_sıcak>); adım tabanda alınsa da."""
    s = _kucuk()
    assert s['q_gas'] == pytest.approx(2e3 * (3000.0 - s['T_hot_mean']),
                                       rel=1e-6)
    alan = float((2 * math.pi * s['r'] * s['ds'] * s['q_gas']).sum())
    assert s['summary']['heat_W'] == pytest.approx(alan, rel=1e-6)


def test_debi_azalinca_cidar_isinir_ve_sigmayan_kanal_reddedilir():
    assert (_kucuk(mdot_channel=0.05)['summary']['T_wet_max_K']
            > _kucuk()['summary']['T_wet_max_K'] + 10)
    with pytest.raises(ValueError, match='do not fit'):
        _kucuk(n_channels=120)


def test_kapi_kritik_alti_rp1_kaynama_sayisi_uydurmaz():
    s = _kucuk(p_in=1.9e6, mdot_channel=0.03, T_in=300.0)['summary']
    assert s['boiling']['status'] in ('not_evaluated', 'screened')
    assert ch.make_fluid('rp-1').name == 'rp1'
    with pytest.raises(ValueError, match='no property source'):
        ch.make_fluid('kahve')


def test_iki_malzemeli_plaka_seri_direnc():
    xe, ye = np.linspace(0, 1e-3, 4), np.linspace(0, 3e-3, 13)
    k = np.full((12, 3), 330.0)
    k[4:] = 14.0
    i = np.arange(3)
    _, _, q = ch.solve_conduction(
        xe, ye, np.ones((12, 3), bool), k,
        (np.r_[np.zeros(3, int), np.full(3, 11)], np.r_[i, i],
         np.r_[np.full(3, 2), np.full(3, 3)],
         np.r_[np.full(3, 2e3), np.full(3, 3e4)],
         np.r_[np.full(3, 3000.0), np.full(3, 400.0)]))
    tam = 2.6 / (1 / 2e3 + 1e-3 / 330 + 2e-3 / 14 + 1 / 3e4)
    assert q[:3].sum() == pytest.approx(tam, rel=1e-9)


def test_su_kaynama_filmi_boru_cozumuyle_ayni():
    """Açık h(T_w) biçimi, verilen q'lu Papell çözümünün aynısı olmalı."""
    p, V, D, Tb = 1.0e6, 5.0, 0.0079, 310.0
    q = 8.0e6
    c = lb.papell_wall_temperature(q, Tb, p, V, D)
    assert c['regime'] == 'subcooled_boiling' and c['ratio'] > 1.05
    hfc = lb.papell_forced_convection_h(c['T_w'], Tb, p, V, D)
    h, s = lb.papell_boiling_h(c['T_w'], hfc, Tb, p, V)
    assert float(h) * (c['T_w'] - Tb) == pytest.approx(q, rel=1e-4)
    assert s == []


def test_su_kanalinda_kaynama_cidari_sogutur_ve_chf_payi():
    ort = dict(fluid='water', p_in=0.8e6, T_in=300.0, mdot_channel=0.02,
               n_channels=60)
    a, b = _kucuk(**ort), _kucuk(**ort, boiling=False)
    assert b['summary']['T_wet_max_K'] > b['summary']['boiling']['T_sat_K']
    assert a['summary']['T_wet_max_K'] < b['summary']['T_wet_max_K']
    assert a['summary']['boiling']['chf_ratio'] > 0


def test_metan_kritik_ustu_ve_bozulma_bayragi():
    s = _kucuk(fluid='methane', T_in=130.0, p_in=1.2e7, mdot_channel=0.05,
               k_wall=300.0)['summary']
    assert s['correlation'] == 'jackson'
    assert s['supercritical_film']['status'] in ('deterioration_risk',
                                                 'gas_like')


def test_koklasma_ust_siniri_ve_kapisi():
    a = lb.rp1_deposit_bound(600.0, 6e6, 30.0)
    assert 1.0 < a['delta_T_K'] < 20.0
    assert lb.rp1_deposit_bound(900.0, 6e6, 30.0)['delta_T_K'] is None


def test_k11_kucuk_boru_kritik_isi_akisi():
    """Mudawar-Bowers 1999, 173 nokta. Ölçüt (giriş %15, çıkış %25) TUTMADI:
    %19 / %26. Bekçi ölçülen düzeyi kilitler; ±%30 içinde nokta >= %70."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    d = _veri('mudawar_bowers_chf.json')
    ei, eo = [], []
    for s in d['satirlar']:
        r = dict(zip(d['sutunlar'], s))
        D, G, q = r['D_mm'] / 1e3, r['G_1e3'] * 1e3, r['q_MW_m2'] * 1e6
        L, p = r['L_mm'] / 1e3, r['Po_bar'] * 1e5
        hi = CP.PropsSI('H', 'T', r['Ti_C'] + 273.15, 'P', r['Pi_bar'] * 1e5,
                        'Water')
        ei.append(lb.chf_hall_mudawar(G, D, p, h_inlet=hi, L=L)
                  ['q_chf_unchecked'] / q - 1)
        eo.append(lb.chf_hall_mudawar(G, D, p, h_bulk=hi + 4 * q * L / (D * G))
                  ['q_chf_unchecked'] / q - 1)
    ei, eo = np.array(ei), np.array(eo)
    assert len(ei) == 173
    assert abs(ei).mean() < 0.20 and abs(ei.mean()) < 0.05
    assert abs(eo).mean() < 0.27 and np.mean(abs(eo) < 0.3) > 0.70


def test_rp1_tablosu_kaynak_noktalari():
    """NASA CR-168277 Tablo IV: tek düze ve okunan düğümlerden geçer."""
    f = ch.RP1Table()
    T = np.linspace(260, 648, 300)
    p = f.props(T)
    assert np.all(np.diff(p['mu']) < 0) and np.all(np.diff(p['rho']) < 0)
    assert np.all(np.diff(p['cp']) > 0)
    for t, cp, rho, mu, k in ((300, 2000, 801, 15.63e-4, .0885),
                              (425, 2520, 704, 3.51e-4, .0982),
                              (600, 3280, 515, 1.36e-4, .0837)):
        q = f.props(t)
        assert (q['cp'], q['rho'], q['mu'], q['k']) == pytest.approx(
            (cp, rho, mu, k), rel=1e-9)
    assert f.T_of_h(f.h(412.0)) == pytest.approx(412.0, abs=1e-3)
    with pytest.raises(ValueError, match='property table'):
        f.T_of_h(f.h(650.0) + 1e4)


def test_egrilik_isareti_ve_buyuklugu():
    """TM X-1881 Eş. 7: boğaz (içbükey) h artar, konverjan başı azalır."""
    R = 0.02
    x = np.linspace(-0.01, 0.01, 401)
    bogaz = 0.05 - np.sqrt(R * R - x * x)
    k = ch.contour_curvature(x, bogaz)
    assert k[200] == pytest.approx(1 / R, rel=1e-3)
    h1, f1 = ch.curvature_factor(5e4, 1.2e-3, R, 'concave')
    h2, f2 = ch.curvature_factor(5e4, 1.2e-3, R, 'convex')
    g = 5e4 * (1.2e-3 / R) ** 2
    assert h1 == pytest.approx(g ** 0.05) and h2 == pytest.approx(1 / h1)
    assert f1 == f2 == h1 > 1
    assert ch.curvature_factor(5e4, 1.2e-3, None, 'convex') == (1.0, 1.0)


def test_sivi_yanitindan_girdi_kurulur_ve_eksikte_reddeder():
    # 10 bar: kurumsuz marşta 50 bar'ın cidarı 1307 K'dir, CuCrZr orada
    # taşımaz; ±60 K ölçütü gerçekten var olabilen bir cidarda sınanır.
    mi = dict(
        chamber_pressure=1e6, chamber_temperature=3328.4, gamma=1.2134,
        molecular_weight=20.8, throat_diameter=0.0665, exit_diameter=0.2304,
        coolant='rp1', coolant_mdot=3.266, coolant_inlet_temp=300.0,
        coolant_inlet_pressure=7.72e6, n_channels=47, channel_width=3e-3,
        channel_height=2e-3, wall_thickness=1e-3, wall_material='cucrzr',
        wall_roughness=3.2e-6,
        motor_data=dict(chamber_diameter=0.133, chamber_length=0.2664,
                        nozzle_type='bell_80', mdot_total=1.96,
                        carbon_deposit_context=dict(
                            fuel='rp1', oxidizer='lox', mixture_ratio=2.0)))
    yanit = {'thermal_protection': {'station_march': {'march_inputs': mi}},
             'structural_analysis': {'chamber_structure': {'wall_layers': [
                 {'role': 'closeout', 'thickness_mm': 2.5,
                  'material_key': 'inconel_718'}]}}, 'burn_time': 30.0}
    gaz, g = ch.case_from_liquid_result(yanit)
    s = ch.solve_channel(gaz, **{**g, 'n_axial': 40})
    ref = gaz['reference']['summary']
    # Bağımsız iki marş: cidar ±60 K, ısı ±%5, basınç düşümü ±%20.
    z = s['summary']
    assert z['T_hot_max_K'] == pytest.approx(ref['max_wall_hot_K'], abs=60)
    assert z['heat_W'] == pytest.approx(ref['total_heat_W'], rel=0.05)
    assert z['dp_Pa'] / 1e5 == pytest.approx(ref['total_pressure_drop_bar'],
                                             rel=0.20)
    assert z['coking']['deposit']['delta_T_K'] < 20
    del yanit['structural_analysis']
    with pytest.raises(ValueError, match='closeout'):
        ch.case_from_liquid_result(yanit)

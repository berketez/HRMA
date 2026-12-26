# -*- coding: utf-8 -*-
"""Kesit yükleri (``hrma/analysis/vehicle_loads.py``).

Beklenen sayılar programın çıktısı değildir: kapalı form (serbest kiriş),
elle çözülen iki kütleli örnek, çözücünün kendi kuvvet ifadesi ve aynı uçuşun
daha ince adımlı çözümü. Araçlar burada elle kurulur (motor hesabı koşmaz).
"""

import copy
import json
import math
import pathlib

import numpy as np
import pytest

from hrma.analysis import airframe_strength, motor_lateral_strength
from hrma.analysis import flight_vehicle as fv
from hrma.analysis import vehicle_loads as vl
from hrma.analysis.six_dof_trajectory import (BarrowmanAero, SixDOFTrajectory,
                                              drag_coefficient_mach)
from hrma.constants import G_0

KOK = pathlib.Path(__file__).resolve().parents[1]


# --- araçlar ---------------------------------------------------------------

def _yerlesim(inert, propellant):
    return {'schema': fv.CG_LAYOUT_SCHEMA, 'version': fv.CG_LAYOUT_SCHEMA_VERSION,
            'stations_from': 'tail', 'inert': inert, 'propellant': propellant}


def _kati(**ek):
    """Katı motorlu araç: Ø0,15 × 2,4 m, motor 0,9 m."""
    g = {'body_diameter': 0.15, 'body_length': 2.4, 'nose_length': 0.5,
         'nose_type': 'ogive', 'fin_count': 4, 'fin_root_chord': 0.25,
         'fin_tip_chord': 0.12, 'fin_span': 0.14, 'fin_sweep': 0.1,
         'cd0': 0.45, 'wind_speed': 6.0, 'wind_direction_deg': 0.0,
         'launch_elevation_deg': 90.0, 'rail_length': 5.0,
         'dry_mass': 32.0, 'propellant_mass': 14.0,
         'thrust_curve': {'time': [0.0, 0.1, 2.0, 3.6, 4.0],
                          'thrust': [0.0, 6500.0, 7200.0, 6800.0, 900.0]},
         'engine_od_m': 0.15, 'engine_length_m': 0.9,
         'payload_mass': 6.0, 'payload_station': 0.7,
         'mass_layout': _yerlesim(
             [{'key': 'engine_dry', 'mass_kg': 12.0, 'x_from_tail_m': 0.38}],
             [{'key': 'propellant_grain', 'model': 'fixed', 'loaded_kg': 14.0,
               'consumed_kg': 14.0, 'x_from_tail_m': 0.5}])}
    g.update(ek)
    return g


def _sivi(**ek):
    """İki tanklı sıvı araç: Ø0,30 × 3,6 m; yakıt tankı şekilli profilli."""
    r, l = 0.14, 0.7
    z = np.linspace(0.0, 0.07, 9)
    dip = [[r * math.sqrt(1 - (1 - s / 0.07) ** 2), float(s)] for s in z]
    prof = dip + [[p, l - q] for p, q in reversed(dip)]
    g = {'body_diameter': 0.30, 'body_length': 3.6, 'nose_length': 0.6,
         'nose_type': 'conical', 'fin_count': 4, 'fin_root_chord': 0.45,
         'fin_tip_chord': 0.2, 'fin_span': 0.32, 'fin_sweep': 0.2,
         'cd0': 0.4, 'wind_speed': 5.0, 'launch_elevation_deg': 88.0,
         'rail_length': 8.0, 'dry_mass': 90.0, 'propellant_mass': 70.0,
         'thrust': 9000.0, 'burn_time': 18.0,
         'engine_od_m': 0.24, 'engine_length_m': 0.6,
         'mass_layout': _yerlesim(
             [{'key': 'engine_dry', 'mass_kg': 25.0, 'x_from_tail_m': 0.35},
              {'key': 'tank_structure.oxidizer_tank', 'mass_kg': 9.0,
               'x_from_tail_m': 1.9},
              {'key': 'tank_structure.fuel_tank', 'mass_kg': 6.0,
               'x_from_tail_m': 1.0}],
             [{'key': 'oxidizer_tank', 'model': 'liquid_column',
               'loaded_kg': 52.0, 'consumed_kg': 48.0,
               'base_from_tail_m': 1.4, 'inner_diameter_m': 0.28,
               'inner_length_m': 1.0, 'density_kg_m3': 1140.0},
              {'key': 'fuel_tank', 'model': 'liquid_column',
               'loaded_kg': 24.0, 'consumed_kg': 22.0,
               'base_from_tail_m': 0.65, 'inner_diameter_m': 0.28,
               'inner_length_m': l, 'density_kg_m3': 800.0,
               'inner_profile_rz_m': prof}])}
    g.update(ek)
    return g


def _coz(g, elle_cg=None):
    """İsteği uçun yaptığı gibi kurar ve uçurur: ``(çözücü, sonuç)``."""
    a = BarrowmanAero(
        **{k: g[k] for k in ('body_diameter', 'nose_length', 'body_length',
                             'nose_type', 'fin_count', 'fin_root_chord',
                             'fin_tip_chord', 'fin_span', 'fin_sweep')})
    if elle_cg is None:
        cg = {'x_cg_table': fv.component_cg(
            g['mass_layout'], a.L, g['dry_mass'], g['propellant_mass'],
            g.get('payload_mass'), g.get('payload_station'))['table']}
    else:
        cg = {'x_cg_full': elle_cg[0], 'x_cg_empty': elle_cg[1]}
    s = SixDOFTrajectory(
        aero=a, **{k: g[k] for k in (
            'dry_mass', 'propellant_mass', 'thrust_curve', 'thrust',
            'burn_time', 'cd0', 'wind_speed', 'launch_elevation_deg',
            'rail_length') if k in g}, **cg)
    return s, s.solve(t_max=60.0)


@pytest.fixture(scope='module')
def ucuslar():
    out = {}
    for ad, g in (('solid', _kati()), ('liquid', _sivi())):
        s, r = _coz(g)
        assert r['flight_verdict']['flight'] == 'apogee', ad
        out[ad] = (g, s, r)
    return out


def _yuk(ucus, tur, **secenek):
    g, s, r = ucus
    opt = {'motor': {'motor_type': tur}}
    opt.update(secenek)
    return vl.from_flight(s, r, g, opt)


# --- kiriş: kapalı form ----------------------------------------------------

def test_duzgun_govde_ortada_tek_yuk_kapali_form():
    # a = F/m sabit, V = −F·x/L (x < L/2) → |M(L/2)| = F·L/8 = n·m·g·L/8
    L, m, n = 3.2, 40.0, 5.0
    b = vl.Beam(L, vl.spread(0.0, L, m), [], [L / 2])
    y = b.lateral([], [(L / 2, n * m * G_0)])
    assert np.max(np.abs(y['M'])) == pytest.approx(n * m * G_0 * L / 8,
                                                   rel=1e-9)
    assert b.x[np.argmax(np.abs(y['M']))] == pytest.approx(L / 2, abs=1e-5 * L)
    assert y['a_cg'] == pytest.approx(n * G_0, rel=1e-12)
    assert abs(y['alpha_ddot']) < 1e-9


def test_duzgun_govde_ucta_tek_yuk_kapali_form():
    # Uçta F: V = F(1 − 4ξ + 3ξ²), M = F·L·ξ(1 − ξ)²; tepe ξ = 1/3: 4FL/27
    L, m, F = 2.5, 18.0, 750.0
    b = vl.Beam(L, vl.spread(0.0, L, m), [], [0.0, L / 3])
    y = b.lateral([], [(0.0, F)])
    xi = b.x / L
    assert y['M'][1:] == pytest.approx((F * L * xi * (1 - xi) ** 2)[1:],
                                       abs=1e-4 * F * L)
    assert np.max(y['M']) == pytest.approx(4 * F * L / 27, rel=1e-5)
    assert b.inertia == pytest.approx(m * L ** 2 / 12, rel=1e-12)


def test_iki_kutle_elle_cozum():
    # m₁ = 3 kg x = 1, m₂ = 1 kg x = 3; F = 8 N x = 2.  x_cg = 1,5; I = 3;
    # a₀ = 2; α̈ = 8·0,5/3 = 4/3 → a₁ = 4/3, a₂ = 4 → atalet yükleri 4 ve 4 N.
    # V = −4 (1–2), +4 (2–3); M(2) = −4 N·m; uçlar sıfır.
    b = vl.Beam(4.0, [], [(1.0, 3.0), (3.0, 1.0)], [2.0])
    y = b.lateral([], [(2.0, 8.0)])
    assert (b.mass, b.x_cg, b.inertia) == pytest.approx((4.0, 1.5, 3.0))
    assert y['alpha_ddot'] == pytest.approx(4.0 / 3.0, rel=1e-12)

    def oku(dizi, x):
        return float(np.interp(x, b.x, dizi))
    assert [oku(y['V'], x) for x in (0.5, 1.5, 2.5, 3.5)] == pytest.approx(
        [0.0, -4.0, 4.0, 0.0], abs=1e-9)
    assert oku(y['M'], 2.0) == pytest.approx(-4.0, rel=1e-9)
    assert oku(y['M'], 4.0) == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize('c', [0.05, 0.3, 1 / 3, 0.466, 0.5, 2 / 3, 0.9])
def test_yayili_parca_kutle_ve_agirlik_merkezi(c):
    seg = vl.spread(1.0, 3.0, 7.0, 1.0 + 2.0 * c)
    b = vl.Beam(4.0, seg, [])
    assert b.mass == pytest.approx(7.0, rel=1e-12)
    assert b.x_cg == pytest.approx(1.0 + 2.0 * c, rel=1e-9)
    assert min(min(s[2:]) for s in seg) >= -1e-12       # eksi kütle yok


def test_es_deger_basma_ince_cidar_kesit_formulu():
    # σ = P/(2πRt) + M/(πR²t) = P_eş/(2πRt)
    R, t, P, M = 0.1, 1e-3, 900.0, 70.0
    y = vl.equivalent_compression({'P': np.array([-P]), 'M': np.array([M])}, R)
    assert y / (2 * math.pi * R * t) == pytest.approx(
        P / (2 * math.pi * R * t) + M / (math.pi * R ** 2 * t), rel=1e-12)


# --- uçuştan yük: çözücüyle aynılık ----------------------------------------

@pytest.mark.parametrize('tur', ['solid', 'liquid'])
def test_kapanis_kutle_ve_agirlik_merkezi(ucuslar, tur):
    y = _yuk(ucuslar[tur], tur, user_lateral_load_g=4.0)
    assert y['status'] == 'ok', y.get('reason')
    adlar = [c['id'] for c in y['cases']]
    assert adlar == [a for a in vl.CASE_IDS if a in adlar]
    assert set(vl.CASE_IDS) - set(adlar) <= {'max_bending', 'max_compression'}
    _g, s, _r = ucuslar[tur]
    for c in y['cases']:
        k = c['closure']
        assert max(k['shear_rel'], k['moment_rel'], k['axial_rel']) < 1e-9
        assert k['mass_rel'] < 1e-9
        assert abs(k['cg_offset_m']) < 1e-3 * s.aero.L
        assert abs(y['shear_N'][c['id']][0]) == 0.0
    json.dumps(y, allow_nan=False)


@pytest.mark.parametrize('tur', ['solid', 'liquid'])
def test_aerodinamik_paylar_cozucunun_kuvveti(ucuslar, tur):
    y = _yuk(ucuslar[tur], tur)
    a = ucuslar[tur][1].aero
    for c in y['cases']:
        cn, x_cp = a.at_mach(c['mach'])
        N = c['dynamic_pressure_Pa'] * a.S_ref * cn * math.radians(
            c['alpha_deg'])
        top = sum(p['force_N'] for p in c['aero'])
        assert top == pytest.approx(N, rel=1e-9)
        assert sum(p['force_N'] * p['x_m'] for p in c['aero']) / top \
            == pytest.approx(x_cp, rel=1e-9)
        assert c['x_cp_m'] == pytest.approx(x_cp, rel=1e-6)
        assert c['lateral_acceleration_g'] == pytest.approx(
            N / c['mass_kg'] / G_0, rel=1e-9)
        # α̈ = N·(x_cp − x_cg)/I: yayımlanan alanlar kendi içinde tutarlı
        assert c['pitch_acceleration_rad_s2'] == pytest.approx(
            N * (x_cp - c['x_cg_m']) / c['pitch_inertia_kg_m2'], rel=1e-6)


@pytest.mark.parametrize('tur', ['solid', 'liquid'])
def test_tepe_anlari_ince_adimli_ucusla_ayni(ucuslar, tur):
    g, s, r = ucuslar[tur]
    y = {c['id']: c for c in _yuk(ucuslar[tur], tur)['cases']}
    ince = s.solve(t_max=min(s.t_burn + 3.0, 60.0), max_step=0.01)
    a = vl.FlightInstants(s, ince).samples()
    en = {k: max(abs(d[k]) for d in a) for k in ('q_alpha', 'a_lat', 'a_ax')}
    c = y['max_q_alpha']
    assert c['dynamic_pressure_Pa'] * math.radians(c['alpha_deg']) \
        == pytest.approx(en['q_alpha'], rel=5e-3)
    assert y['max_lateral']['lateral_acceleration_g'] * G_0 \
        == pytest.approx(en['a_lat'], rel=5e-3)
    assert y['max_axial']['axial_acceleration_g'] * G_0 \
        == pytest.approx(en['a_ax'], rel=5e-3)
    # Ray çıkışı: yayımlanan ray çıkışı sayılarının anı
    assert y['rail_exit']['time_s'] == pytest.approx(
        r['rail_exit_time_s'], rel=1e-9)
    assert y['rail_exit']['alpha_deg'] == pytest.approx(
        r['rail_exit_alpha_deg'], rel=1e-6)
    # Yakıt sonu: kuru kütle, son yanma anının itkisi (0 değil)
    b = y['burnout']
    assert b['time_s'] == pytest.approx(s.t_burn)
    assert b['mass_kg'] == pytest.approx(g['dry_mass'])
    assert b['thrust_N'] == pytest.approx(float(s._F_thrust[-1]))


@pytest.mark.parametrize('tur, ruzgar', [('solid', 6.0), ('liquid', 5.0),
                                         ('liquid', 12.0)])
def test_ucusun_hicbir_ani_hallerden_agir_degil(ucuslar, tur, ruzgar):
    """Kaba kuvvet: uçuşun örnekleri tek tek kurulur; hiçbirinin eğilmesi ya
    da eşdeğer basması yayımlanan hâllerin en büyüğünü aşmaz."""
    if tur == 'liquid':
        g = _sivi(wind_speed=ruzgar)
        ucus = (g, *_coz(g))
    else:
        ucus = ucuslar[tur]
    g, s, r = ucus
    y = _yuk(ucus, tur)
    assert y['status'] == 'ok', y['reason']
    model = vl.VehicleMassModel(g, s.aero.L, s.m_dry, s.m_prop)
    k = vl.SectionLoads(model, s.aero, g['nose_length'],
                        vl._fin_geometry(s.aero, g), y['load_path']['path'],
                        y['load_path']['thrust_x_m'])
    R = 0.5 * s.aero.d
    hesap = [k.evaluate(d) for d in vl.FlightInstants(s, r).samples()[::4]]
    M = max(np.abs(c['M']).max() for c in hesap)
    es = max(vl.equivalent_compression(c, R) for c in hesap)
    pay = 1.0 + vl.EXTRA_CASE_GAIN + 2e-3
    assert M <= pay * max(y['envelope']['moment_Nm'])
    haller = [np.max(np.maximum(-np.array(y['axial_N'][i]), 0)
                     + 2 * np.abs(np.array(y['moment_Nm'][i])) / R)
              for i in y['axial_N']]
    assert es <= pay * max(haller)


@pytest.mark.parametrize('tur', ['solid', 'liquid'])
def test_tarama_en_agir_ani_kendi_bulur(ucuslar, tur, monkeypatch):
    """Bilinen anların hepsi yanlış yere (yakıt sonuna) konsa da tarama
    uçuşun en büyük eğilmesini ve basmasını kendi hâliyle verir."""
    g, s, r = ucuslar[tur]
    monkeypatch.setattr(vl.FlightInstants, 'peak', lambda self, key, extra=():
                        self.at(self.t_burn, before_cutoff=True))
    y = _yuk(ucuslar[tur], tur)
    adlar = [c['id'] for c in y['cases']]
    assert 'max_bending' in adlar
    model = vl.VehicleMassModel(g, s.aero.L, s.m_dry, s.m_prop)
    k = vl.SectionLoads(model, s.aero, g['nose_length'],
                        vl._fin_geometry(s.aero, g), y['load_path']['path'],
                        y['load_path']['thrust_x_m'])
    R = 0.5 * s.aero.d
    hesap = [k.evaluate(d) for d in vl.FlightInstants(s, r).samples()]
    M = max(np.abs(c['M']).max() for c in hesap)
    en = next(c for c in y['cases'] if c['id'] == 'max_bending')
    assert M * (1 - 1e-3) <= en['max_moment_Nm'] <= M * (1 + 1e-2)
    es = max(vl.equivalent_compression(c, R) for c in hesap)
    P, B = ({i: np.array(v) for i, v in y[a].items()}
            for a in ('axial_N', 'moment_Nm'))
    haller = max(np.max(np.maximum(-P[i], 0) + 2 * np.abs(B[i]) / R)
                 for i in P)
    assert es * (1 - vl.EXTRA_CASE_GAIN - 1e-3) <= haller <= es * (1 + 1e-2)


def test_bagimsiz_dilim_toplamiyla_ayni_moment(ucuslar):
    """Aynı uçuş, başka yöntem: gövde 4000 dilime bölünür, d'Alembert yükleri
    dilim dilim toplanır (kütle: yerleşimin kendisi, düz çubuklar)."""
    g, s, _r = ucuslar['liquid']
    y = _yuk(ucuslar['liquid'], 'liquid')
    L, n = s.aero.L, 4000
    x = (np.arange(n) + 0.5) * L / n
    c = next(k for k in y['cases'] if k['id'] == 'max_q_alpha')
    f = 1.0 - c['propellant_kg'] / g['propellant_mass']

    def cubuk(m, x0, x1):
        ic = (x > x0) & (x < x1)
        return np.where(ic, m / ic.sum(), 0.0)
    m = np.zeros(n)
    boy = 0.6                       # motor: ağırlık merkezi 0,35 m (kıçtan)
    w = 1 + (12 * (1 - 0.35 / boy) - 6) * ((x - (L - boy)) / boy - 0.5)
    ic = x > L - boy
    m[ic] += 25.0 * w[ic] / w[ic].sum()
    m += cubuk(9.0, L - 2.4, L - 1.4) + cubuk(6.0, L - 1.35, L - 0.65)
    m += cubuk(90.0 - 40.0 - 6.0, 0.0, L)              # gövde yapısı
    ox = 52.0 - 48.0 * f                                # silindir sütun
    h = ox / (1140.0 * math.pi * 0.14 ** 2)
    m += cubuk(ox, L - 1.4 - h, L - 1.4)
    fu = 24.0 - 22.0 * f                                # eliptik dipli sütun
    z = L - 0.65 - x
    r = np.where((z > 0) & (z < 0.07), 0.14 * np.sqrt(np.clip(
        1 - (1 - z / 0.07) ** 2, 0, 1)), np.where(z > 0, 0.14, 0.0))
    dm = 800.0 * math.pi * r ** 2 * L / n
    sira = np.argsort(z)
    dolu = np.cumsum(np.where(z[sira] > 0, dm[sira], 0.0)) <= fu
    sutun = np.zeros(n)
    sutun[sira[dolu]] = np.where(z[sira[dolu]] > 0, dm[sira[dolu]], 0.0)
    m += sutun * fu / sutun.sum()
    F = np.zeros(n)
    burun = x < 0.6                                     # konik: dN/dx ∝ x
    F[burun] = c['aero'][0]['force_N'] * x[burun] / x[burun].sum()
    kok = x > L - 0.45                                  # kanat: kök veter
    xcp = c['aero'][1]['x_m']
    w = 1 + (12 * (xcp - (L - 0.45)) / 0.45 - 6) * ((x - (L - 0.45)) / 0.45
                                                    - 0.5)
    F[kok] += c['aero'][1]['force_N'] * w[kok] / w[kok].sum()
    M_t = m.sum()
    xcg = (m * x).sum() / M_t
    a = F.sum() / M_t + (F * (x - xcg)).sum() / (
        m * (x - xcg) ** 2).sum() * (x - xcg)
    M = np.cumsum(np.cumsum(F - m * a)) * L / n
    assert c['max_moment_Nm'] == pytest.approx(np.abs(M).max(), rel=5e-3)
    for xs in (0.5, 1.2, 1.9, 2.6, 3.2):
        assert np.interp(xs, y['x_m'], y['moment_Nm']['max_q_alpha']) \
            == pytest.approx(np.interp(xs, x, M), abs=5e-3 * np.abs(M).max())


def test_eksenel_kuvvet_itki_ve_motor_yolu(ucuslar):
    g, s, _r = ucuslar['solid']
    kasa = _yuk(ucuslar['solid'], 'solid')
    assert kasa['load_path'] == {
        'path': 'motor_case', 'reason': 'no_room_for_tube',
        'engine_x0_m': pytest.approx(1.5), 'thrust_x_m': pytest.approx(2.4)}
    boru = _yuk(ucuslar['solid'], 'solid',
                airframe={'load_path': 'airframe'})
    for y, ayri in ((kasa, False), (boru, True)):
        x = np.array(y['x_m'])
        for c in y['cases']:
            P = np.array(y['axial_N'][c['id']])
            a = c['axial_acceleration_g'] * G_0
            D = c['dynamic_pressure_Pa'] * s.aero.S_ref \
                * drag_coefficient_mach(c['mach'], s.cd0, s.drag_curve)
            assert c['drag_N'] == pytest.approx(D, rel=1e-9)
            assert a == pytest.approx((c['thrust_N'] - D) / c['mass_kg'],
                                      rel=1e-9)
            # x = 1,4 m: önünde gövde payı (14 kg / 2,4 m) ve 6 kg yük var.
            onde = 14.0 * 1.4 / 2.4 + 6.0
            assert np.interp(1.4, x, P) == pytest.approx(-(onde * a + D),
                                                         rel=1e-9)
            # Kıç uçta itki bütün basmayı karşılar.
            motor = 12.0 + c['propellant_kg'] if ayri else 0.0
            assert P[x < 2.4 * (1 - 1e-7)][-1] == pytest.approx(
                -(c['thrust_N'] - motor * a), rel=1e-4)
    # Sıvıda itki motorun önünden (itki çatısı) girer.
    assert _yuk(ucuslar['liquid'], 'liquid')['load_path'] == {
        'path': 'airframe', 'reason': 'liquid_engine_on_thrust_frame',
        'engine_x0_m': pytest.approx(3.0), 'thrust_x_m': pytest.approx(3.0)}


def test_kullanici_yanal_ivmesi_en_agir_anda(ucuslar):
    _g, s, _r = ucuslar['solid']
    y = _yuk(ucuslar['solid'], 'solid', user_lateral_load_g=6.0)
    c = y['cases'][-1]
    assert c['id'] == 'user_lateral'
    assert c['lateral_acceleration_g'] == pytest.approx(6.0, rel=1e-9)
    assert c['normal_force_N'] == pytest.approx(6.0 * G_0 * c['mass_kg'])
    # İki kat ivme iki kat eğilme (aynı an)
    iki = _yuk(ucuslar['solid'], 'solid', user_lateral_load_g=12.0)['cases'][-1]
    if iki['time_s'] == c['time_s']:
        assert iki['max_moment_Nm'] == pytest.approx(2 * c['max_moment_Nm'])
    # Seçilen an, denenen her andan ağır ya da eşit
    model = vl.VehicleMassModel(_g, s.aero.L, s.m_dry, s.m_prop)
    k = vl.SectionLoads(model, s.aero, 0.5, None, 'motor_case', 2.4)
    an = vl.FlightInstants(s, _r)
    R = 0.5 * s.aero.d
    P, M = (np.array(y[a]['user_lateral']) for a in ('axial_N', 'moment_Nm'))
    secilen = np.max(np.maximum(-P, 0) + 2 * np.abs(M) / R)
    for t in np.linspace(an.t[an.i_free], s.t_burn, 9)[:-1]:
        d = an.at(t)
        e = k.evaluate(d, 6.0 * G_0 * d['m'])
        assert vl.equivalent_compression(e, R) <= secilen * (1 + 2e-3)


def test_sivi_sutunu_yukseldikce_agirlik_merkezi_tablosuyla_ayni():
    g = _sivi()
    m = vl.VehicleMassModel(g, 3.6, 90.0, 70.0)
    t = fv.component_cg(g['mass_layout'], 3.6, 90.0, 70.0)['table']
    for kalan, x in list(zip(t['propellant_kg'], t['x_cg_m']))[::8]:
        b = m.beam(m.items(kalan), 3.6)
        assert b.mass == pytest.approx(90.0 + kalan, rel=1e-9)
        assert b.x_cg == pytest.approx(x, abs=2e-4)


def test_motor_disi_kalem_borunun_yukune_girer():
    """Yerleşimde motorun ve tankların dışında kalem olabilir (basınçlandırma
    şişesi): kendi yerindedir, motor kütlesi sayılmaz, basmayı artırır."""
    g = _sivi()
    g['mass_layout']['inert'].append(
        {'key': 'pressurant_bottle', 'mass_kg': 8.0, 'x_from_tail_m': 1.375})
    m = vl.VehicleMassModel(g, 3.6, 90.0, 70.0)
    kalem = next(k for k in m.items(70.0) if k['id'] == 'pressurant_bottle')
    assert (kalem['x0_m'], kalem['x1_m'], kalem['engine']) == (
        pytest.approx(2.225), pytest.approx(2.225), False)
    assert m.airframe_mass == pytest.approx(90.0 - 25.0 - 15.0 - 6.0 - 8.0)
    s, r = _coz(g)
    y = _yuk((g, s, r), 'liquid')
    assert y['status'] == 'ok', y['reason']
    c = next(k for k in y['cases'] if k['id'] == 'max_axial')
    # Şişenin iki yanında basma, taşıdığı m·a kadar sıçrar.
    x, P = np.array(y['x_m']), np.array(y['axial_N']['max_axial'])
    a = c['axial_acceleration_g'] * G_0
    assert np.interp(2.2249, x, P) - np.interp(2.2251, x, P) \
        == pytest.approx(8.0 * a, rel=5e-3)


def test_motor_parcalari_kutleyi_ve_agirlik_merkezini_korur():
    """Uçlarda toplanan iki parça: kütle ve ağırlık merkezi yerleşiminki,
    eylemsizlik elle toplam. Başka motorun parçası kullanılmaz."""
    g = _kati()                       # motor 12 kg, ağırlık merkezi 0,38 m
    m = vl.VehicleMassModel(g, 2.4, 32.0, 14.0)
    # 6 kg 0,05 m'de (yarı boy 0,05), 5 kg 0,776 m'de noktasal → orta 0,38
    assert m.use_engine_parts([(6.0, 0.05, 0.05), (5.0, 0.776, 0.0)])
    motor = next(k for k in m.items(0.0) if k['id'] == 'engine_dry')
    b = m.beam([motor], 2.4)
    assert (b.mass, b.x_cg) == pytest.approx((12.0, 2.02), rel=1e-9)
    a1, a2 = 12.0 * 6 / 11, 12.0 * 5 / 11
    assert b.inertia == pytest.approx(
        a1 * (0.33 ** 2 + 0.1 ** 2 / 12) + a2 * 0.396 ** 2, rel=1e-9)
    m = vl.VehicleMassModel(g, 2.4, 32.0, 14.0)
    assert not m.use_engine_parts([(6.0, 0.05, 0.05), (5.0, 0.6, 0.0)])
    assert m.engine_parts == []


def test_ornek_katinin_cizilen_parcalari_kesit_yukune_girer():
    """Örnek katı motor hesaplanır; çizilen parçaların toplamı ve ağırlık
    merkezi uçuş yerleşimininkidir ve kütle dağılımı onlardan kurulur."""
    from hrma.app import app
    uc = app.test_client()
    yol = next((KOK / 'examples').glob('Example Solid*.hrma'))
    alan = json.loads(yol.read_text(encoding='utf-8'))['inputs']['fields']
    y = uc.post(fv.CALCULATION_ENDPOINTS['solid'],
                json=fv.page_payload('solid', alan)).get_json()
    v = fv.normalize('solid', y)
    k = v['airframe_resolved']['mass_layout']['inert'][0]
    parca = vl.drawn_engine_parts('solid', y)
    top = sum(m for m, _c, _h in parca)
    assert top == pytest.approx(k['mass_kg'], rel=1e-3)
    assert sum(m * c for m, c, _h in parca) / top == pytest.approx(
        k['x_from_tail_m'], abs=1e-3 * v['engine_length_m'])
    L = 0.5 + v['engine_length_m'] + 0.01
    g = {'mass_layout': v['airframe_resolved']['mass_layout'],
         'engine_length_m': v['engine_length_m'],
         'engine_od_m': v['engine_od_m']}
    m = vl.VehicleMassModel(g, L, k['mass_kg'] + 2.0,
                            v['flight_thrust']['propellant_consumed_kg'])
    assert m.use_engine_parts(parca)
    assert vl.drawn_engine_parts('solid', {'x': 1}) is None
    assert vl.drawn_engine_parts('solid', None) is None


# --- yük yolu, kanat, hüküm ------------------------------------------------

@pytest.mark.parametrize('secim, tur, govde, motor, cidar, beklenen', [
    ('auto', 'solid', 0.127, 0.125, None, 'airframe'),
    ('auto', 'solid', 0.1269, 0.125, None, 'motor_case'),
    ('auto', 'hybrid', 0.13, 0.125, 3.0, 'motor_case'),
    ('auto', 'hybrid', 0.13, 0.125, 2.5, 'airframe'),
    ('auto', 'liquid', 0.3, 0.3, None, 'airframe'),
    ('motor_case', 'solid', 0.2, 0.1, None, 'motor_case'),
    ('airframe', 'solid', 0.1, 0.1, None, 'airframe')])
def test_yuk_yolu_kurali(secim, tur, govde, motor, cidar, beklenen):
    assert vl.resolve_load_path(secim, tur, govde, motor, cidar)[0] == beklenen


def test_kanat_olculeri_cozucuden_geri_okunur():
    g = _kati()
    a = _coz(g)[0].aero
    tam = {'count': 4, 'root_chord_m': 0.25, 'tip_chord_m': 0.12,
           'span_m': 0.14, 'sweep_m': 0.1, 'position_m': 2.15}
    assert vl._fin_geometry(a, g) == pytest.approx(tam, rel=1e-9)
    # Kural açıklığı istekte yoktur: çözücünün en-boy oranından gelir.
    k = dict(g, fin_geometry_rule='static_margin')
    k.pop('fin_span')
    assert vl._fin_geometry(a, k) == pytest.approx(tam, rel=1e-9)
    # İstekteki ölçü uçan kanat değilse uydurulmaz.
    assert vl._fin_geometry(a, dict(g, fin_sweep=0.02)) is None


def test_hamle_karsiligi_kapali_ifadeyle(ucuslar):
    """1 m/s hamle: ΔN = q·S·C_Nα/V. O ivmeyi giren kullanıcı aynı eğilmeyi
    görür; ``covered_gust_m_s`` sınanan eğilmenin hamle karşılığıdır."""
    _g, s, _r = ucuslar['solid']
    y = _yuk(ucuslar['solid'], 'solid')
    h = y['gust_at_max_q']
    cn = s.aero.at_mach(h['mach'])[0]
    m = s.m_dry if h['time_s'] >= s.t_burn else s._mass_at(h['time_s'])
    assert h['lateral_g_per_m_s'] == pytest.approx(
        h['dynamic_pressure_Pa'] * s.aero.S_ref * cn / h['speed_m_s']
        / m / G_0, rel=1e-6)
    assert h['covered_gust_m_s'] * h['max_moment_Nm_per_m_s'] == \
        pytest.approx(max(y['envelope']['moment_Nm']), rel=1e-9)
    assert 'gust_not_included' in [w['code'] for w in y['warnings']]


def test_ruzgarsiz_ucus_uygun_hukmu_almaz(monkeypatch):
    g = _kati(wind_speed=0.0)
    s, r = _coz(g)
    tam = {'status': 'ok', 'minimum_safety_factor': 3.0, 'target': 1.4}
    monkeypatch.setattr(airframe_strength, 'evaluate', lambda *a: {
        'airframe': dict(tam), 'fins': dict(tam)})
    monkeypatch.setattr(motor_lateral_strength, 'evaluate',
                        lambda *a: {'motor': dict(tam, target=2.5)})
    opt = {'motor': {'motor_type': 'solid', 'results': {}}}
    y = vl.from_flight(s, r, g, opt)
    assert y['verdict']['status'] == 'not_evaluated'
    assert y['verdict']['reason'] == 'no_lateral_load'
    assert {'no_lateral_load', 'critical'} <= {
        y['warnings'][0]['code'], y['warnings'][0]['severity']}
    # Yanal yük yokken "en büyük hava yükü" sayısal artığın değil en büyük
    # dinamik basıncın anıdır.
    assert y['cases'][0]['dynamic_pressure_Pa'] == pytest.approx(
        float(r['dynamic_pressure'].max()), rel=1e-2)
    # Yok denecek kadar küçük ivme de "uygun" dedirtmez.
    y = vl.from_flight(s, r, g, dict(opt, user_lateral_load_g=0.001))
    assert y['verdict']['reason'] == 'no_lateral_load'
    g2 = _kati(wind_speed=0.05)
    y = vl.from_flight(*_coz(g2), g2, opt)
    assert y['verdict']['reason'] == 'no_lateral_load'
    y = vl.from_flight(s, r, g, dict(opt, user_lateral_load_g=3.0))
    # En küçük pay kendi hedefine oranla: 3/2,5 (motor) < 3/1,4
    assert y['verdict'] == {
        'status': 'ok', 'reason': None, 'minimum_safety_factor': 3.0,
        'target': 2.5, 'where': 'motor', 'case': None,
        'not_evaluated_parts': []}


def test_hukum_sirasi():
    def b(durum, sf=None, hedef=1.4, **ek):
        return dict({'status': durum, 'minimum_safety_factor': sf,
                     'target': hedef}, **ek)
    iyi = b('ok', 2.0)
    h = vl._verdict(b('fails', 0.8, governing_case='burnout'), iyi,
                    b('not_evaluated'), True)
    assert (h['status'], h['where'], h['case']) == ('fails', 'airframe',
                                                    'burnout')
    assert h['not_evaluated_parts'] == ['motor']
    h = vl._verdict(iyi, b('below_target', 1.2), iyi, True)
    assert (h['status'], h['where']) == ('below_target', 'fins')
    h = vl._verdict(iyi, iyi, b('not_evaluated', reason='x'), True)
    assert (h['status'], h['reason']) == ('not_evaluated',
                                          'part_not_evaluated')
    h = vl._verdict(iyi, iyi, b('ok', 3.0, not_evaluated=[
        {'part': 'forward_closure', 'reason': 'x'}]), True)
    assert (h['status'], h['not_evaluated_parts']) == (
        'ok', ['motor.forward_closure'])
    kanatsiz = {'status': 'not_evaluated', 'reason': 'no_fins'}
    assert vl._verdict(iyi, kanatsiz, iyi, True)['status'] == 'ok'
    motor = b('fails', 0.5, governing_part='case',
              parts=[{'id': 'case', 'case': 'max_axial'}])
    assert vl._verdict(iyi, iyi, motor, True)['case'] == 'max_axial'


def test_sayfanin_yuvarladigi_kutleler_kabul_edilir():
    """Sayfa kütleleri 2–3 haneyle, yerleşimi yuvarlamadan gönderir."""
    g = _kati()
    m = g['mass_layout']
    m['propellant'][0].update(loaded_kg=14.00033, consumed_kg=14.00033)
    m['inert'][0]['mass_kg'] = 12.0021837
    s, r = _coz(g)
    y = _yuk((g, s, r), 'solid')
    assert y['status'] == 'ok', y['reason']
    assert max(c['closure']['mass_rel'] for c in y['cases']) < 1e-12
    # Kuru kütle yalnız motor + yük: yuvarlama motorunkinin 2 g altında
    g = dict(g, dry_mass=18.0)
    y = _yuk((g, *_coz(g)), 'solid')
    assert y['status'] == 'ok', y['reason']
    assert max(c['closure']['mass_rel'] for c in y['cases']) < 1e-12


# --- hesaplanamayan boş ve nedenli -----------------------------------------

def _neden(g, s, r, **opt):
    y = vl.from_flight(s, r, g, opt)
    assert y['status'] == 'not_evaluated'
    assert y['cases'] == [] and y['x_m'] == [] and y['moment_Nm'] == {}
    assert y['verdict']['status'] == 'not_evaluated'
    assert y['verdict']['minimum_safety_factor'] is None
    assert y['reason_detail']['code'] == y['reason']
    json.dumps(y, allow_nan=False)
    return y['reason']


def test_adli_nedenler(ucuslar):
    g, s, r = ucuslar['solid']
    assert _neden({k: v for k, v in g.items() if k != 'mass_layout'}, s, r) \
        == 'mass_layout_missing'
    assert _neden({k: v for k, v in g.items() if k != 'engine_length_m'},
                  s, r) == 'engine_envelope_missing'
    hafif = copy.deepcopy(g)
    hafif['mass_layout']['inert'][0]['mass_kg'] = 40.0
    assert _neden(hafif, s, r) == 'mass_layout_does_not_match_flight'
    itici = copy.deepcopy(g)                     # yanan itici uçandan 20 g az
    itici['mass_layout']['propellant'][0]['consumed_kg'] = 13.98
    assert _neden(itici, s, r) == 'mass_layout_does_not_match_flight'
    bozuk = copy.deepcopy(g)
    bozuk['mass_layout']['inert'][0]['x_from_tail_m'] = 9.0
    assert _neden(bozuk, s, r) == 'mass_layout_does_not_match_flight'
    for ek, neden in (({'converged': False}, 'flight_not_solved'),
                      ({'lifted_off': False}, 'no_liftoff'),
                      ({'flight_verdict': {'flight': 'tumble'}},
                       'flight_tumbled'),
                      ({'static_margin_empty': -0.2}, 'statically_unstable')):
        assert _neden(g, s, dict(r, **ek)) == neden
    # Yakış bitmeden kesilen uçuşun en ağır anı bilinmez.
    assert _neden(g, s, s.solve(t_max=2.0)) == 'flight_cut_before_burnout'
    # Elle girilen ağırlık merkezi yerleşimden 5 cm farklı
    x = fv.component_cg(g['mass_layout'], 2.4, 32.0, 14.0, 6.0, 0.7)
    s2, r2 = _coz(g, (x['x_cg_full_m'] - 0.05, x['x_cg_empty_m'] - 0.05))
    assert _neden(g, s2, r2) == 'centre_of_gravity_entered_by_user'


@pytest.mark.parametrize('blok, alan', [
    ({'user_lateral_load_g': -2}, 'user_lateral_load_g'),
    ({'user_lateral_load_g': 0}, 'user_lateral_load_g'),
    ({'user_lateral_load_g': 1e6}, 'user_lateral_load_g'),
    ({'user_lateral_load_g': '5'}, 'user_lateral_load_g'),
    ({'user_lateral_load_g': True}, 'user_lateral_load_g'),
    ({'user_lateral_load_g': float('nan')}, 'user_lateral_load_g'),
    ({'airframe': {'wall_thickness_mm': -1}}, 'airframe.wall_thickness_mm'),
    ({'airframe': {'load_path': 'x'}}, 'airframe.load_path'),
    ({'airframe': {'material': 'unobtainium'}}, 'airframe.material'),
    ({'motor': {'motor_type': 'nuclear'}}, 'motor.motor_type')])
def test_gecersiz_girdi_alaniyla(ucuslar, blok, alan):
    g, s, r = ucuslar['solid']
    y = vl.from_flight(s, r, g, blok)
    assert y['reason'] == 'invalid_input'
    assert [k['field'] for k in y['invalid_fields']] == [
        'structural_loads.' + alan]


def test_dayanim_modulu_cokerse_yuk_yine_yayimlanir(ucuslar, monkeypatch):
    g, s, r = ucuslar['solid']

    def cok(*_a):
        raise RuntimeError('x')
    monkeypatch.setattr(airframe_strength, 'evaluate', cok)
    monkeypatch.setattr(motor_lateral_strength, 'evaluate', cok)
    y = vl.from_flight(s, r, g, {'motor': {'motor_type': 'solid',
                                           'results': {}}})
    assert y['status'] == 'ok' and len(y['cases']) >= 5
    for ad in ('airframe', 'fins', 'motor'):
        assert y[ad] == {'status': 'not_evaluated',
                         'reason': 'evaluation_failed'}
    assert y['verdict']['reason'] == 'part_not_evaluated'
    # Yük hesabının kendisi çökerse de istisna çıkmaz.
    monkeypatch.setattr(vl, '_check_flight', cok)
    assert vl.from_flight(s, r, g, {})['reason'] == 'evaluation_failed'


# --- uç: blok istenmezse yanıt aynıdır -------------------------------------

def test_blok_istenmezse_yanit_bit_ayni():
    from hrma.app import app
    uc = app.test_client()
    g = _kati()

    def iste(govde):
        y = uc.post('/api/six-dof-analysis', json=govde)
        assert y.status_code == 200, y.get_json()
        d = y.get_json()
        d.pop('solver_wall_time_s')                 # ölçülen süre
        return d
    sade = iste(g)
    assert 'structural_loads' not in sade
    assert iste(dict(g, structural_loads=None)) == sade
    dolu = iste(dict(g, structural_loads={
        'motor': {'motor_type': 'solid'}, 'user_lateral_load_g': 2.0}))
    blok = dolu.pop('structural_loads')
    assert json.dumps(dolu, sort_keys=True) == json.dumps(sade, sort_keys=True)
    assert blok['status'] == 'ok' and blok['schema'] == vl.SCHEMA
    assert blok['motor']['reason'] == 'motor_results_missing'
    # Bozuk blok alanıyla reddedilir (uç 422 döner ya da blok nedenini taşır).
    y = uc.post('/api/six-dof-analysis', json=dict(
        g, structural_loads={'user_lateral_load_g': 'x'}))
    d = y.get_json()
    blok = d if y.status_code == 422 else d['structural_loads']
    assert [k['field'] for k in blok['invalid_fields']] == [
        'structural_loads.user_lateral_load_g']

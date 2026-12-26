# -*- coding: utf-8 -*-
"""Üst kademe ve yörüngeye giriş (``hrma/analysis/orbit_insertion.py``).

Beklenen değerler kapalı form, bağımsız yazılmış integral ya da yayımlanmış
uçuştur (Apollo 11 S-IVB, NASA SP-4029); programın bugünkü çıktısı değildir.
"""
import contextlib
import copy
import io
import json
import math
import pathlib
import time

import numpy as np
import pytest

from hrma.analysis import flight_vehicle as fv
from hrma.analysis import orbit_insertion as oi

KOK = pathlib.Path(__file__).resolve().parents[1]
MU, RE, G = 3.986004418e14, 6378137.0, 9.80665
LB, FT, NMI, LBF = 0.45359237, 0.3048, 1852.0, 4.4482216152605
UC = '/api/orbit-insertion'


# --- Yardımcılar -------------------------------------------------------------

@pytest.fixture(scope='module')
def istemci():
    with contextlib.redirect_stdout(io.StringIO()):
        from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def motorlar(istemci):
    """Örnek motorların gerçek hesap yanıtı (ilk istendiğinde hesaplanır)."""
    kasa = {}

    def al(tur):
        if tur not in kasa:
            dosya = next((KOK / 'examples').glob(f'Example {tur.capitalize()}*.hrma'))
            alan = json.loads(dosya.read_text())['inputs']['fields']
            with contextlib.redirect_stdout(io.StringIO()):
                r = istemci.post(fv.CALCULATION_ENDPOINTS[tur], json=fv.page_payload(tur, alan))
            assert r.status_code == 200
            kasa[tur] = r.get_json()
        return kasa[tur]
    return al


def istek(tur, sonuc, yuk=20.0, govde=5.0, h=150e3, v=6500.0, g=10.0, hp=200.0, ha=200.0, **ek):
    d = {'motor_type': tur, 'results': sonuc,
         'stage': {'payload_mass_kg': yuk, 'structure_mass_kg': govde},
         'start': {'altitude_m': h, 'speed_m_s': v, 'speed_frame': 'inertial',
                   'flight_path_angle_deg': g, 'latitude_deg': 0, 'azimuth_deg': 90},
         'ignition': {'mode': 'best', 'delay_s': None},
         'steering': {'mode': 'auto', 'pitch_deg': None},
         'target': {'perigee_km': hp, 'apogee_km': ha}, 'find_max_payload': False}
    for k, x in ek.items():
        blok, _, alan = k.partition('__')
        if alan:
            d[blok][alan] = x
        else:
            d[blok] = x
    return d


def gorev(F, tb, mp, kuru, yuk, h, v, g, hp, ha, tur='liquid', ign='start', delay=0.0,
          lat=0.0, az=90.0, yon='auto', aci=None):
    """Sabit itkili, sayıları elle verilen motor (hesap yanıtı gerekmeden)."""
    q = {'motor_type': tur, 'payload': yuk, 'structure': 0.0, 'altitude': h, 'speed': v,
         'frame': 'inertial', 'gamma_deg': g, 'latitude_deg': lat, 'azimuth_deg': az,
         'ignition': ign, 'delay': delay, 'steering': yon, 'pitch_deg': aci,
         'target_perigee_km': hp, 'target_apogee_km': ha, 'find_max_payload': False}
    m = {'t': np.array([0.0, tb]), 'thrust': np.array([F, F]), 'mdot': np.array([mp / tb] * 2),
         'burn_time': tb, 'dry': kuru, 'burned': mp, 'loaded': mp, 'isp': F * tb / mp / G,
         'diameter': None}
    return oi._Mission(q, m, time.monotonic() + 1e6), yuk + kuru + mp


def kutupsal(F, md, m0, T, r, vr, vt, aci):
    """Bağımsız integral: kutupsal denklemler, ``aci(t)`` yerel yataydan [rad]."""
    from scipy.integrate import solve_ivp

    def f(t, y):
        r_, _phi, u, w = y
        a = F / (m0 - md * t)
        th = aci(t)
        return [u, w / r_, w * w / r_ - MU / r_ ** 2 + a * math.sin(th),
                -u * w / r_ + a * math.cos(th)]
    y = solve_ivp(f, (0.0, T), [r, 0.0, vr, vt], method='LSODA', rtol=1e-11,
                  atol=[1e-4, 1e-12, 1e-8, 1e-8]).y[:, -1]
    return y


def enberi_enote(r, vr, vt):
    a = 1.0 / (2.0 / r - (vr * vr + vt * vt) / MU)
    e = math.sqrt(max(1.0 - (r * vt) ** 2 / (MU * a), 0.0))
    return (a * (1 - e) - RE) / 1e3, (a * (1 + e) - RE) / 1e3


# --- Kapalı form ve korunum --------------------------------------------------

def test_tsiolkovsky_kutlecekimsiz(monkeypatch):
    m, m0 = gorev(25000.0, 30.0, 300.0, 100.0, 50.0, 2e5, 1000.0, 0.0, 200, 200, yon='fixed', aci=0.0)
    beklenen = 25000.0 * 30.0 / 300.0 * math.log(450.0 / 150.0)
    assert m.burn.ideal(m0, 30.0) == pytest.approx(beklenen, rel=1e-9)
    monkeypatch.setattr(oi, 'MU_EARTH', 1e-3)
    m.setup(m0, 30.0)
    _x, _y, _u, v, _r = m.fly(m._grid, 30.0, [RE + 2e5, 0.0, 0.0, 1000.0], 0.0, 0.0)
    assert v - 1000.0 == pytest.approx(beklenen, rel=1e-9)


def test_egri_itkide_ideal_hiz(monkeypatch):
    """Kırık itki ve debi eğrisinde ∫F/m dt, ince yamuk toplamıyla aynı."""
    t = np.array([0.0, 0.4, 1.0, 2.0, 2.3, 3.0])
    f = np.array([0.0, 5000.0, 6000.0, 4000.0, 900.0, 0.0])
    b = oi._Burn(t, f, f / 2000.0)
    m0 = 12.0
    s = np.linspace(0.0, 3.0, 300001)
    fi = np.interp(s, t, f)
    c = np.r_[0.0, np.cumsum(np.diff(s) * (fi[1:] + fi[:-1]) / 2.0)] / 2000.0
    a = fi / (m0 - c)
    assert b.ideal(m0, 3.0) == pytest.approx(float(np.sum(np.diff(s) * (a[1:] + a[:-1]) / 2.0)), rel=1e-7)


def test_suzulus_enerji_ve_acisal_momentum():
    m, m0 = gorev(25000.0, 30.0, 300.0, 100.0, 50.0, 2e5, 7600.0, 5.0, 300, 300, ign='best')
    s, tmax, tepe = m.coast(m0)
    e = [oi.elements(*s(t)) for t in np.linspace(0.0, tmax, 60)]
    assert np.ptp([k['energy'] for k in e]) <= 1e-9 * abs(e[0]['energy'])
    assert np.ptp([k['h'] for k in e]) <= 1e-9 * e[0]['h']
    k = oi.elements(*s(tepe))
    assert abs(k['vr']) < 1e-4 and k['r'] == pytest.approx(k['ra'], rel=1e-9)


def test_elemanlar_vis_viva():
    k = oi.elements(RE + 200e3, 0.0, 0.0, math.sqrt(MU / (RE + 200e3)))
    assert k['e'] < 1e-12 and k['rp'] == pytest.approx(RE + 200e3)
    v = math.sqrt(2 * MU / (RE + 185e3) - 2 * MU / (2 * RE + 185e3 + 35786e3))
    k = oi.elements(RE + 185e3, 0.0, 0.0, v)
    assert k['ra'] == pytest.approx(RE + 35786e3, rel=1e-9)
    k = oi.elements(RE + 185e3, 0.0, 0.0, 1.001 * math.sqrt(2 * MU / (RE + 185e3)))
    assert not k['bound'] and math.isinf(k['ra'])


# --- Gerçek uçuş: Apollo 11, S-IVB birinci yakış ------------------------------

def _yer_yaricapi(enlem_deg):
    """WGS 84 elipsoidinin yer merkezli enlemdeki yarıçapı [m]."""
    f, s = 1 / 298.257223563, math.sin(math.radians(enlem_deg))
    e2 = f * (2 - f)
    return RE * math.sqrt((1 - e2) / (1 - e2 * (1 - s * s)))


def test_apollo_11_s4b_birinci_yakis():
    """NASA SP-4029 (Orloff, Apollo by the Numbers): S-II ayrılması 549,00 s,
    101,175 nmi, 22 699,6 ft/s, 0,611°, enlem 31,7152°, azimut 82,426°; ateşleme
    552,20 s; kesme 699,33 s, 103,202 nmi, 25 561,6 ft/s, 0,011°. Yakılan 69 225 lb,
    itki 202 603 lbf. Kütle: S-IVB 262 613 + IU 4 275 + SLA 3 951 + LM 33 278 +
    CSM 63 507 lb. Eğim 32,521°."""
    r1 = _yer_yaricapi(31.7152) + 101.175 * NMI
    r2 = _yer_yaricapi(32.4865) + 103.202 * NMI
    m0 = (262613 + 4275 + 3951 + 33278 + 63507) * LB
    F, tb, mp = 202603 * LBF, 147.13, 69225 * LB
    pay = 1.10                                   # kesmeyi çözücü bulsun diye %10 fazla yakıt
    hedef = (r2 - RE) / 1e3
    m, _ = gorev(F, tb * pay, mp * pay, 0.0, m0 - mp * pay, r1 - RE, 22699.6 * FT, 0.611,
                 hedef, hedef, delay=3.20, lat=31.7152, az=82.426)
    j, z = m.reach(m0)
    T, z = m.shortest_burn(m0, z, j)
    yakilan = float(m.burn.burned(T)) / LB
    k = oi.elements(*m.trace(m0, z, T)[1][:4, -1])
    assert yakilan == pytest.approx(69225, rel=0.01)
    assert k['speed'] == pytest.approx(25561.6 * FT, rel=0.001)
    assert abs(math.degrees(k['gamma'])) < 0.05
    assert math.degrees(m.inclination) == pytest.approx(32.521, abs=0.02)


# --- Çözücü: bağımsız integral ve en iyileme ----------------------------------

@pytest.mark.parametrize('F,tb,mp,kuru,yuk,h,v,g,hp', [
    (29000.0, 30.0, 300.0, 100.0, 40.0, 250e3, 5200.0, 1.0, 260.0),
    (99000.0, 460.0, 10500.0, 2500.0, 3000.0, 130e3, 5000.0, 6.0, 200.0)])
def test_en_kisa_yakis_bagimsiz_integralle(F, tb, mp, kuru, yuk, h, v, g, hp):
    """Sonuç kutupsal denklemlerle yinelenir; %0,5 kısa yakış hedefi tutmaz;
    dokuz düğümlü serbest açı en çok %0,1 daha az Δv ister."""
    m, m0 = gorev(F, tb, mp, kuru, yuk, h, v, g, hp, hp)
    j, z = m.reach(m0)
    T, z = m.shortest_burn(m0, z, j)
    a, b, md = math.tan(z[1]), math.tan(z[2]), mp / tb
    r0, vr0, vt0 = RE + h, v * math.sin(math.radians(g)), v * math.cos(math.radians(g))
    y = kutupsal(F, md, m0, T, r0, vr0, vt0, lambda t: math.atan(a + (b - a) * t / T))
    ep, ea = enberi_enote(y[0], y[2], y[3])
    assert ep == pytest.approx(hp, abs=0.05) and ea >= hp - 0.05
    assert m.best(m0, 0.995 * T, z, dense=True)[0] < -oi._REACH_TOL_KM

    from scipy.optimize import minimize
    K, n = 9, 60

    def uc(w):
        """RK4, kutupsal; açı K düğümde serbest."""
        dt, s = w[-1] / n, np.array([r0, vr0, vt0])

        def f(t, s):
            th = np.interp(t / w[-1], np.linspace(0, 1, K), w[:-1])
            i = F / (m0 - md * t)
            return np.array([s[1], s[2] ** 2 / s[0] - MU / s[0] ** 2 + i * math.sin(th),
                             -s[1] * s[2] / s[0] + i * math.cos(th)])
        for q in range(n):
            t = q * dt
            k1 = f(t, s); k2 = f(t + dt / 2, s + dt / 2 * k1)
            k3 = f(t + dt / 2, s + dt / 2 * k2); k4 = f(t + dt, s + dt * k3)
            s = s + dt / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        rt = RE + hp * 1e3
        return np.array([(s[0] - rt) / 1e4, s[1] / 10, (s[2] - math.sqrt(MU / rt)) / 10])
    w0 = np.r_[np.arctan(np.linspace(a, b, K)), 1.0]
    olc = np.r_[np.ones(K), T]
    o = minimize(lambda w: w[-1], w0, jac=lambda w: np.r_[np.zeros(K), 1.0], method='SLSQP',
                 constraints={'type': 'eq', 'fun': lambda w: uc(w * olc)},
                 options={'maxiter': 40, 'ftol': 1e-9})
    assert np.abs(uc(o.x * olc)).max() < 1e-4
    dv = m.burn.ideal
    assert dv(m0, T) <= 1.001 * dv(m0, o.x[-1] * T)


def test_yerel_tepeye_takilmiyor():
    """Aynı problem sık ızgara ve on iki ayrı tohumla: daha iyisi yok."""
    for ign, v, g, hp, ha in (('best', 5200.0, 12.0, 200, 200), ('start', 6900.0, 4.0, 300, 900)):
        m, m0 = gorev(9000.0, 120.0, 400.0, 60.0, 40.0, 180e3, v, g, hp, ha, ign=ign)
        j, _z = m.best(m0, 120.0, dense=True)
        cok = m._hi > m._lo
        tohum, _top, dtc, dth = m._coarse(61 if cok else 1, 37)
        assert max(m._simplex(s, dtc, dth)[0] for s in tohum[:12]) <= j + 0.02
        assert m._ok


# --- Yanıt: örnek motorlar ----------------------------------------------------

def _kapanis(y):
    d = y['delta_v']
    return d['ideal_m_s'] - sum(d[k] for k in (
        'gained_m_s', 'gravity_loss_m_s', 'steering_loss_m_s', 'drag_loss_m_s'))


def test_sivi_yorunge_ve_en_cok_yuk(motorlar):
    s = motorlar('liquid')
    y = oi.solve(istek('liquid', s, find_max_payload=True))
    json.dumps(y, allow_nan=False)
    assert y['verdict']['code'] == 'orbit' and y['verdict']['reached_target']
    assert y['orbit']['perigee_km'] >= 199.98 and y['burnout']['cutoff']
    assert abs(_kapanis(y)) < 0.01
    m, d = y['mass'], y['delta_v']
    assert m['initial_kg'] == pytest.approx(
        m['payload_kg'] + m['structure_kg'] + m['engine_dry_kg'] + m['propellant_kg'], rel=1e-8)
    assert d['available_m_s'] == pytest.approx(
        y['engine']['isp_vacuum_s'] * G * math.log(m['initial_kg'] / (
            m['initial_kg'] - m['propellant_kg'] + m['propellant_unburnt_kg'])), rel=1e-6)
    assert y['verdict']['margin']['delta_v_m_s'] == pytest.approx(
        d['available_m_s'] - d['needed_to_target_m_s'], abs=1e-3)
    # 6-DOF ile aynı itki: F_ref + p_ref·A_e
    ft = fv.motor_flight_thrust('liquid', s)
    assert y['engine']['thrust_vacuum_N'] == pytest.approx(
        ft['thrust'] + ft['thrust_reference_pressure_pa'] * ft['nozzle_exit_area_m2'], rel=1e-8)
    # genişleme oranı bilgisi (12 < 40) ve taşınan yedek yakıt söylenir
    kod = {w['code']: w['params'] for w in y['warnings']}
    assert kod['expansion_ratio_low']['typical_low'] == 40.0
    assert kod['reserve_propellant_carried']['reserve_kg'] > 0.0
    # en çok yük: o yükle hedef tutar, %0,5 fazlasıyla tutmaz
    p = y['max_payload']
    assert p['status'] == 'ok' and p['kg'] > 20.0
    assert oi.solve(istek('liquid', s, yuk=p['kg'] * 0.9999))['verdict']['reached_target']
    assert not oi.solve(istek('liquid', s, yuk=p['kg'] * 1.005))['verdict']['reached_target']
    # motor kütlesinin aralığı yüke bire bir geçer (yakış sonu kütlesi aynı)
    aralik = fv.normalize('liquid', s)['engine_dry_mass_range']
    assert p['kg_range'][0] == pytest.approx(p['kg'] - (aralik['high_kg'] - aralik['nominal_kg']), abs=1e-4)
    assert m['engine_dry_range_kg'][0] < m['engine_dry_kg'] < m['engine_dry_range_kg'][1]
    # güdüm yedeğiyle en çok yük: o yükte pay yayımlanmış yedek kadardır
    r = oi.solve(istek('liquid', s, yuk=p['kg_with_reserve']))['verdict']['margin']['delta_v_m_s']
    assert p['kg_with_reserve'] < p['kg'] and r == pytest.approx(67.0, abs=0.05)


def test_yanit_serisi_bagimsiz_integralle(motorlar):
    """Yanıttaki açı serisi kutupsal denklemlerle uçurulur: aynı yörünge."""
    y = oi.solve(istek('liquid', motorlar('liquid'), v=5000.0, hp=200.0, ha=200.0))
    s, m = y['series'], y['mass']
    i = next(k for k, p in enumerate(s['pitch_deg']) if p is not None)
    t = np.array(s['time_s'][i:]) - s['time_s'][i]
    aci = np.radians(s['pitch_deg'][i:])
    g, v = math.radians(s['flight_path_angle_deg'][i]), s['speed_inertial_m_s'][i]
    md = m['propellant_kg'] / y['engine']['burn_time_s']
    e = kutupsal(y['engine']['thrust_vacuum_N'], md, m['initial_kg'], t[-1],
                 RE + s['altitude_m'][i], v * math.sin(g), v * math.cos(g),
                 lambda x: float(np.interp(x, t, aci)))
    ep, ea = enberi_enote(e[0], e[2], e[3])
    assert ep == pytest.approx(y['orbit']['perigee_km'], abs=0.1)
    assert ea == pytest.approx(y['orbit']['apogee_km'], abs=0.1)
    n = len(s['time_s'])
    assert all(len(a) == n for a in s.values())
    assert len(y['track']['x_km']) == len(y['track']['phase']) and 'orbit' in y['track']['phase']


def test_kati_kademe(motorlar):
    s = motorlar('solid')
    y = oi.solve(istek('solid', s, yuk=1.0, govde=1.0, h=210e3, v=7560.0, g=0.0, find_max_payload=True))
    assert y['verdict']['reached_target'] and not y['burnout']['cutoff']
    assert y['burnout']['propellant_left_kg'] == pytest.approx(0.0, abs=1e-9)
    # fazla hız enöteyi yükseltir, kademe döndürülmez
    kodlar = [w['code'] for w in y['warnings']]
    assert 'solid_burns_all' in kodlar and 'apogee_above_target' in kodlar and 'fast_turn' not in kodlar
    assert y['orbit']['perigee_km'] >= 199.98 and y['verdict']['margin']['delta_v_m_s'] > 0.0
    # hedefin 100 m altından: ancak itki önce yukarı sonra aşağı dönerse tutar; bu söylenir
    d = {w['code']: w['params'] for w in oi.solve(istek(
        'solid', s, yuk=0.1, govde=0.0, h=199.9e3, v=7700.0, g=0.05, ignition__mode='start'))['warnings']}
    assert d['fast_turn']['rate_deg_s'] > d['fast_turn']['reference_deg_s'] == 1.0
    # iki vakum itkisinden küçüğü: motor sayfasının yayımladığını aşmaz
    assert y['engine']['isp_vacuum_s'] <= s['isp_vacuum'] * (1 + 1e-9)
    kod, z = y['max_payload'], oi.solve(istek('solid', s, yuk=1.0, govde=1.0, h=100e3, v=3000.0, g=20.0,
                                              find_max_payload=True))
    assert kod['status'] == 'ok'
    # küçük motor alçaktan: yörünge altı; yük taşıyamaz ve nedenini söyler
    assert z['verdict']['code'] == 'suborbital' and z['max_payload']['status'] == 'none'
    assert z['max_payload']['reason'] == 'delta_v_too_low' and z['max_payload']['kg'] is None
    # 2,3 s'lik yakış 153 km tepeden 200 km enberi veremez: hız eklense de tek yakış yetmez
    assert z['verdict']['margin'] == {'delta_v_m_s': None, 'propellant_kg': None,
                                      'reason': 'single_burn_cannot_reach_target'}
    assert z['orbit']['period_min'] is None
    assert z['suborbital']['highest_altitude_km'] > 100.0 and abs(_kapanis(z)) < 0.01


def test_hibrit_kademe():
    """Kendinden basınçlı hibritin yayımladığı alanlarla: boşalma eğrisi uçar,
    tankta kalan oksitleyici ve yanmayan yakıt sona kadar taşınır."""
    t = [0.0, 5.0, 10.0]
    s = {'motor': {
        'thrust': 3000.0, 'burn_time': 10.0, 'propellant_mass_total': 14.0,
        'fuel_mass_loaded': 3.5, 'fuel_mass': 3.0, 'expansion_ratio': 5.0,
        'design_summary': {'key_dimensions': {'dry_mass_estimate_kg': 20.0}},
        'tank_blowdown': {'status': 'modelled', 'feed_mode': 'blowdown', 'time_s': t,
                          'thrust_N': [3000.0, 2500.0, 2000.0], 'total_impulse_Ns': 25000.0,
                          'propellant_consumed_kg': 12.0},
        'thrust_curve': {'time': t, 'thrust': [3000.0, 2500.0, 2000.0], 'mass_flow': [1.4, 1.2, 1.0]},
        'altitude_performance': {'vacuum_isp': 245.0, 'nozzle_loss_model': {'exit_area_m2': 0.0035}},
        'nozzle_design': {'performance': {'ambient_pressure': 1.01325}}}}
    y = oi.solve(istek('hybrid', s, yuk=5.0, govde=5.0, h=210e3, v=7300.0, g=0.0))
    m, isp = y['mass'], (25000.0 + 101325.0 * 0.0035 * 10.0) / (12.0 * G)
    assert y['engine']['isp_vacuum_s'] == pytest.approx(isp, rel=1e-6)
    assert m['propellant_unburnt_kg'] == pytest.approx(2.5) and m['initial_kg'] == pytest.approx(44.5)
    assert y['verdict']['reached_target'] and y['burnout']['cutoff']
    assert m['final_kg'] == pytest.approx(32.5 + y['burnout']['propellant_left_kg'], rel=1e-7)
    assert [a['params']['basis'] for a in y['assumptions'] if a['code'] == 'mass_flow'] == ['engine_mass_flow_curve']


def test_vakumda_tasarlanan_sivi_motor(motorlar):
    """Yer itkisi yayımlanmayan motor: vakum itkisi aynen, çıkış alanı terimi eklenmeden."""
    s = copy.deepcopy(motorlar('liquid'))
    s['design_summary']['performance']['thrust_sl_N'] = None
    e = oi.engine_model('liquid', s)
    f = s['design_summary']['performance']['thrust_vac_N']
    assert float(e['thrust'].max()) <= f * (1 + 1e-9) and float(e['thrust'].max()) > 0.99 * f
    assert e['thrust_basis'].startswith('engine_vacuum')


def test_yonlendirme_ve_atesleme(motorlar):
    s = motorlar('liquid')
    y = {k: oi.solve(istek('liquid', s, v=6300.0, g=8.0, steering__mode=k, steering__pitch_deg=2.0))
         for k in ('auto', 'prograde', 'fixed')}
    assert y['auto']['verdict']['reached_target'] and y['prograde']['verdict']['reached_target']
    ihtiyac = {k: v['delta_v']['needed_to_target_m_s'] for k, v in y.items()}
    assert ihtiyac['auto'] <= ihtiyac['prograde'] + 0.05
    assert ihtiyac['fixed'] is None or ihtiyac['auto'] <= ihtiyac['fixed'] + 0.05
    assert abs(y['prograde']['delta_v']['steering_loss_m_s']) < 1e-6
    # sabit eylemsiz açı: yerel yatay dönerken açı, alınan yol açısı kadar büyür
    f = y['fixed']
    donus = math.degrees((f['burnout']['downrange_m'] - next(
        d for d, p in zip(f['series']['downrange_m'], f['series']['pitch_deg']) if p is not None)) / RE)
    assert f['steering']['pitch_start_deg'] == pytest.approx(2.0, abs=1e-6)
    assert f['steering']['pitch_end_deg'] - 2.0 == pytest.approx(donus, abs=1e-3)
    a = oi.solve(istek('liquid', s, v=6300.0, g=8.0, ignition__mode='apogee'))
    assert a['ignition']['flight_path_angle_deg'] == pytest.approx(0.0, abs=1e-4)
    assert ihtiyac['auto'] <= a['delta_v']['needed_to_target_m_s'] + 0.05
    assert 'fast_turn' not in [w['code'] for w in y['auto']['warnings'] + f['warnings']]


def test_dunyanin_donmesi(motorlar):
    """Ekvatorda doğuya: eylemsiz hız ω·r kadar büyür; eğim kapalı formdan."""
    s, r = motorlar('liquid'), RE + 200e3
    d = istek('liquid', s, h=200e3, v=5400.0, g=0.0, start__speed_frame='earth_relative',
              ignition__mode='start')
    y = oi.solve(d)
    assert y['series']['speed_inertial_m_s'][0] == pytest.approx(5400.0 + 7.292115e-5 * r, rel=1e-7)
    assert y['orbit']['inclination_deg'] == pytest.approx(0.0, abs=1e-6)
    d['start'].update(latitude_deg=40.0, azimuth_deg=0.0)
    y = oi.solve(d)
    dogu = 7.292115e-5 * r * math.cos(math.radians(40.0))
    assert y['series']['speed_inertial_m_s'][0] == pytest.approx(math.hypot(5400.0, dogu), rel=1e-7)
    assert y['orbit']['inclination_deg'] == pytest.approx(math.degrees(math.acos(
        math.cos(math.radians(40.0)) * dogu / math.hypot(5400.0, dogu))), rel=1e-6)


def test_yorunge_alti_dusus():
    """Havasız düşüşün süresi ve yolu, sayısal integralle aynı."""
    r, vr, vt = RE + 150e3, 900.0, 4000.0
    sure, aci = oi._fall(oi.elements(r, 0.0, vr, vt))
    y = kutupsal(0.0, 0.0, 1.0, sure, r, vr, vt, lambda t: 0.0)
    assert y[0] == pytest.approx(RE, abs=1.0) and y[1] == pytest.approx(aci, rel=1e-7)


def test_zayif_kademe_atmosfere_daldirilmaz():
    """Hedefe yetmeyen kademede arama, geç ateşleyip havada uzun uçan bir çözüm
    seçmez (eski ceza katsayısı 5 ile aynı kademe 6 150 m/s sürükleme kaybıyla
    'en iyi' sayılıyordu)."""
    m, m0 = gorev(20000.0, 240.0, 1519.3, 600.0, 60.0, 60e3, 3500.0, 30.0, 200, 200, ign='best')
    m.eng['diameter'] = 0.9
    _j, z = m.best(m0, 240.0, dense=True)
    ts, y, _aci = m.trace(m0, z, 240.0)
    assert ts[-1] == pytest.approx(240.0)
    assert float(np.hypot(y[0], y[1]).min()) - RE > 60e3 and y[7, -1] < 1.0


def test_alcak_enberi_ve_atmosfer(motorlar):
    s = motorlar('liquid')
    y = oi.solve(istek('liquid', s, h=140e3, v=6300.0, g=3.0, hp=150.0, ha=150.0))
    kod = {w['code']: w['params'] for w in y['warnings']}
    assert y['verdict']['code'] == 'orbit' and kod['perigee_short_life']['limit_km'] == 180.0
    y = oi.solve(istek('liquid', s, h=60e3, v=6300.0, g=8.0, ignition__mode='start'))
    assert y['delta_v']['drag_loss_m_s'] > 0.0 and abs(_kapanis(y)) < 0.01
    # kayıp, serinin kendi irtifa ve hızından ∫½ρv²·C_D·A/m dt ile yinelenir
    from hrma.analysis.six_dof_trajectory import _atmosphere_full
    q, d = y['series'], next(a['params'] for a in y['assumptions'] if a['code'] == 'drag')
    kay = [0.5 * _atmosphere_full(h)[0] * v * v * 2.0 * math.pi / 4 * d['diameter_m'] ** 2 / m
           for h, v, m in zip(q['altitude_m'], q['speed_inertial_m_s'], q['mass_kg'])]
    # alan, motorun ve tankların en geniş dış çapından
    ara = fv.normalize('liquid', s)
    tank = max(fv.tank_outer_diameter_m(x) for x in ara['propellant_tanks'])
    assert d['diameter_m'] == pytest.approx(max(tank, ara['engine_od_m']), rel=1e-6) and tank > ara['engine_od_m']
    t = q['time_s']
    assert y['delta_v']['drag_loss_m_s'] == pytest.approx(
        sum((b - a) * (i + j) / 2 for a, b, i, j in zip(t, t[1:], kay, kay[1:])), rel=2e-3)
    # 100 km'ye varmadan çember hızı: yörünge sayılmaz
    assert y['orbit']['perigee_km'] < 121.92 and y['verdict']['code'] == 'suborbital'


# --- Uç ve bozuk girdi --------------------------------------------------------

BOZUK = [
    ({'stage__payload_mass_kg': 0}, 'stage.payload_mass_kg'),
    ({'stage__payload_mass_kg': -5}, 'stage.payload_mass_kg'),
    ({'stage__payload_mass_kg': 'on'}, 'stage.payload_mass_kg'),
    ({'stage__payload_mass_kg': True}, 'stage.payload_mass_kg'),
    ({'stage__payload_mass_kg': 10 ** 400}, 'stage.payload_mass_kg'),
    ({'stage__structure_mass_kg': None}, 'stage.structure_mass_kg'),
    ({'stage__structure_mass_kg': float('nan')}, 'stage.structure_mass_kg'),
    ({'start__altitude_m': -100}, 'start.altitude_m'),
    ({'start__altitude_m': 20e3}, 'start.altitude_m'),
    ({'start__altitude_m': [1]}, 'start.altitude_m'),
    ({'start__speed_m_s': float('inf')}, 'start.speed_m_s'),
    ({'start__speed_m_s': 12000}, 'start.speed_m_s'),
    ({'start__speed_frame': 'moon'}, 'start.speed_frame'),
    ({'start__flight_path_angle_deg': 91}, 'start.flight_path_angle_deg'),
    ({'start__latitude_deg': -91}, 'start.latitude_deg'),
    ({'start__flight_path_angle_deg': -5, 'ignition__mode': 'apogee'}, 'ignition.mode'),
    ({'ignition__mode': 'start', 'ignition__delay_s': 5000}, 'ignition.delay_s'),
    ({'steering__mode': 'fixed'}, 'steering.pitch_deg'),
    ({'steering__mode': 'homing'}, 'steering.mode'),
    ({'target__perigee_km': 50}, 'target.perigee_km'),
    ({'target__perigee_km': 300, 'target__apogee_km': 200}, 'target.apogee_km'),
    ({'target': None}, 'target'), ({'start': 5}, 'start'), ({'stage': []}, 'stage'),
    ({'find_max_payload': 'evet'}, 'find_max_payload'), ({'motor_type': 'nuclear'}, 'motor_type'),
    ({'results': None}, 'results'), ({'results': {}}, 'results'),
    ({'results': {'burn_time': 'x', 'design_summary': 4}}, 'results')]


@pytest.mark.parametrize('ek,alan', BOZUK)
def test_bozuk_girdi_adiyla_reddedilir(motorlar, ek, alan):
    with pytest.raises(oi.OrbitInputError) as e:
        oi.solve(istek('liquid', motorlar('liquid'), **ek))
    assert alan in [f['field'] for f in e.value.fields] and e.value.message


def test_uc(istemci, motorlar):
    """Gerçek uç, ortak gövde kapısıyla: 200, bozukta 422, hiçbir durumda 500."""
    s = motorlar('liquid')
    r = istemci.post(UC, json=istek('liquid', s, find_max_payload=True))
    assert r.status_code == 200, r.get_json()
    y = r.get_json()
    assert y['schema'] == 'hrma-orbit/1' and y['max_payload']['status'] == 'ok'
    r = istemci.post(UC, json=istek('liquid', s, stage__payload_mass_kg=-1))
    assert r.status_code == 422
    b = r.get_json()
    assert b['error'] == 'invalid_input' and b['invalid_fields'][0]['field'] == 'stage.payload_mass_kg'
    for govde in (None, [], 'x', {}, {'motor_type': [1]}, {'stage': {'payload_mass_kg': {}}}):
        assert 400 <= istemci.post(UC, json=govde).status_code < 500
    r = istemci.post(UC, data='{"stage": NaN', content_type='application/json')
    assert 400 <= r.status_code < 500

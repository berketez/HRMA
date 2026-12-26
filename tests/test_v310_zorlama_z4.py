"""3.1.0 zorlama turu, uçuş (Z4): çözücüler bağımsız hesapla sınanır.

Bu dosyadaki uçuş çözücüsü (``_ucur``), atmosfer, lüle ve sürükleme eğrisi
burada yeniden yazılmıştır; beklenen sayılar ürünün işlevlerinden gelmez.
Kaynaklar: U.S. Standard Atmosphere 1976 (NASA-TM-X-74335) katmanları; Sutton
& Biblarz 9. bs. Denk. 3-25/3-26/3-30 (izentropik lüle, C_F); Summerfield
ayrılma ölçütü p_e = 0,4·p_a.
"""
import contextlib
import io
import json
import math
import pathlib

import numpy as np
import pytest

from hrma.analysis import flight_vehicle as fv
from hrma.analysis import trajectory_analysis as ta
from hrma.analysis.six_dof_trajectory import BarrowmanAero, SixDOFTrajectory

KOK = pathlib.Path(__file__).resolve().parents[1]
P0 = 101325.0


# --- bağımsız fizik --------------------------------------------------------
KAT = [(0., 288.15, -.0065), (11e3, 216.65, 0.), (20e3, 216.65, .001),
       (32e3, 228.65, .0028), (47e3, 270.65, 0.), (51e3, 270.65, -.0028),
       (71e3, 214.65, -.002)]
GMR = 9.80665 * .0289644 / 8.31432


def _katman(p, tb, lb, dh):
    return (p * math.exp(-GMR * dh / tb) if lb == 0.
            else p * (tb / (tb + lb * dh)) ** (GMR / lb))


PB = [P0]
for _i in range(6):
    PB.append(_katman(PB[-1], KAT[_i][1], KAT[_i][2],
                      KAT[_i + 1][0] - KAT[_i][0]))


def atm(h):
    """(yoğunluk, ses hızı, basınç); h geometrik [m], 84 km'ye kadar."""
    hp = max(h, 0.) * 6356766. / (6356766. + max(h, 0.))
    i = max(j for j in range(7) if KAT[j][0] <= hp)
    p = _katman(PB[i], KAT[i][1], KAT[i][2], hp - KAT[i][0])
    t = KAT[i][1] + KAT[i][2] * (hp - KAT[i][0])
    return p * .0289644 / (8.31432 * t), math.sqrt(1.4 * 8.31432 / .0289644 * t), p


def cd_plato(m, c):
    if m < .8:
        return c
    if m < 1.05:
        return c * (1. + (m - .8) / .25 * .5)
    if m < 1.2:
        return c * (1.5 - (m - 1.05) / .15 * .2)
    return c * (1.05 + .25 * math.exp(-(m - 1.2) / 2.))


# Yayımlanmış C_D(M) satırları, M = 2, 2,5 … 6. Aerobee 150A (itkili, süzülme):
# Pressly ve ark. Ek A Şek. 1'in sayısallaştırması (open-aerospace/Aerobee-150);
# Apache (süzülme, itkili): NASA GSFC X-721-66-569, Drag Case 1; V-2: Sutton
# & Biblarz 9. bs. Şekil 4-4 (M 1,9 ve 2,1 arasında 2; M 5,3'te biter).
MACH = np.arange(2., 6.01, .5)
ARACLAR = {
    'aerobee': ([.3987, .3334, .2911, .2618, .2381, .2180, .2016, .1876, .1755],
                [.4324, .3652, .3172, .2829, .2554, .2332, .2140, .1983, .1855]),
    'apache': ([.704, .643, .590, .544, .507, .479, .454, .432, .412],
               [.607, .564, .527, .496, .467, .444, .423, .402, .384])}
V2 = ([1.9, 2.1, 2.7, 2.9, 3.1, 3.3, 3.5, 3.7, 3.9, 4.1, 4.5, 4.9, 5.1, 5.3],
      [.2515, .2402, .2194, .2123, .2043, .1986, .1920, .1853, .1797, .1740,
       .1645, .1541, .1504, .1494])
_v2 = np.interp(MACH, *V2, right=np.nan)
DUSUS = np.nanmean([np.mean([np.array(s) / s[0] for s in c], axis=0)
                    for c in ARACLAR.values()] + [_v2 / _v2[0]], axis=0)


def cd_dusus(m, c):
    return cd_plato(m, c) if m <= 2. else cd_plato(2., c) * float(
        np.interp(m, MACH, DUSUS))


def _ucur(t_f, itki, m0, mk, d, cd, dt=.01, aci=90., ray=0., cdf=cd_dusus):
    """Düzlemsel nokta kütle RK4 → tepe [m], en büyük |a − g| [g0], ray çıkış
    hızı [m/s].

    ``itki(t, p)``: ortam basıncına bağlı itki. Kütle referans itkiyle
    orantılı azalır. Yanma sonunda iki yan ayrı hesaplanır.
    """
    t_f = np.asarray(t_f, float)
    f0 = np.array([itki(t, P0) for t in t_f])
    cum = np.concatenate([[0.], np.cumsum(np.diff(t_f) * (f0[1:] + f0[:-1]) / 2)])
    tb, s = t_f[-1], math.pi * d * d / 4
    u0 = np.array([math.cos(math.radians(aci)), math.sin(math.radians(aci))])

    def turev(t, y, yanik):
        v = y[2:]
        hiz = math.hypot(*v)
        rho, a, p = atm(y[1])
        m = mk if yanik else mk + (m0 - mk) * (1. - np.interp(t, t_f, cum) / cum[-1])
        rayda = ray > 0. and math.hypot(y[0], y[1]) < ray and not yanik
        yon = u0 if rayda or hiz < 1. or ray == 0. else v / hiz
        f = 0. if yanik else itki(t, p)
        duy = (f * yon - .5 * rho * hiz * s * cdf(hiz / a, cd) * v) / m
        ivme = duy + np.array([0., -9.80665 * (6371e3 / (6371e3 + max(y[1], 0.))) ** 2])
        if rayda:
            ivme = max(float(ivme @ u0), 0.) * u0
        return np.concatenate([v, ivme]), math.hypot(*duy) / 9.80665

    y, t, n, v_ray = np.zeros(4), 0., 0., None
    while y[3] >= 0. and t < 2000.:
        yanik = t >= tb - 1e-12
        h = min(dt, tb - t) if not yanik else 10 * dt
        k1, n1 = turev(t, y, yanik)
        k2, _ = turev(t + h / 2, y + h / 2 * k1, yanik)
        k3, _ = turev(t + h / 2, y + h / 2 * k2, yanik)
        k4, n4 = turev(t + h, y + h * k3, yanik)
        y = y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        t += h
        if math.hypot(y[0], y[1]) > max(ray, 1.):
            n = max(n, n1, n4)
            v_ray = v_ray or math.hypot(y[2], y[3])
    return float(y[1]), n, v_ray


def _alan_orani(g, r):
    m = math.sqrt((r ** (-(g - 1) / g) - 1) * 2 / (g - 1))
    return (1 / m) * ((2 / (g + 1)) * (1 + (g - 1) / 2 * m * m)) ** ((g + 1) / (2 * (g - 1)))


def _cm(g, r):
    return math.sqrt(2 * g * g / (g - 1) * (2 / (g + 1)) ** ((g + 1) / (g - 1))
                     * (1 - r ** ((g - 1) / g)))


def _pe_oran(g, eps):
    lo, hi = 1e-9, (2 / (g + 1)) ** (g / (g - 1)) * .999999
    for _ in range(200):
        o = math.sqrt(lo * hi)
        lo, hi = (o, hi) if _alan_orani(g, o) > eps else (lo, o)
    return o


# --- ortak ------------------------------------------------------------------
@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def _post(istemci, uc, govde):
    with contextlib.redirect_stdout(io.StringIO()):
        r = istemci.post(uc, json=govde)
    return r.status_code, r.get_json()


def _kati(istemci, **ek):
    d = dict(json.loads((KOK / 'examples' / 'Example Solid KNDX BATES 75mm.hrma')
                        .read_text(encoding='utf-8'))['inputs']['fields'],
             web_thickness='')
    d.update(ek)
    g = fv.page_payload('solid', d)
    kod, y = _post(istemci, '/calculate_solid', g)
    assert kod == 200, str(y)[:400]
    return y


@pytest.fixture(scope='module')
def ornek(istemci):
    return _kati(istemci)


@pytest.fixture(scope='module')
def ayrilan(istemci):
    """200 mm APCP, 50 bar, ε = 40: deniz seviyesinde bütün yanma ayrık."""
    return _kati(
        istemci, propellant_type='apcp', propellant_name='APCP',
        burn_rate_preset='apcp', burn_rate_a=.0022334, burn_rate_n=.35,
        density=1810, flame_temp='', molecular_weight='', gamma='',
        char_velocity='', outer_diameter=200, core_diameter=110,
        grain_length=2400, grain_count=6, chamber_pressure=50,
        safety_factor=1.5, case_material='aluminum',
        yield_strength_source='material', expansion_ratio='',
        exit_diameter='', throat_diameter='', fixed_expansion_ratio=40)


# --- K1: yerde ayrılan lüle -------------------------------------------------
def _akis(y):
    f = fv.motor_flight_thrust('solid', y)
    tc = f['thrust_curve']
    return f, tc, ta.NozzleFlowThrust(
        tc['time'], tc['thrust'], tc['nozzle_flow'],
        f['nozzle_exit_area_m2'], f['thrust_reference_pressure_pa'])


def _bagimsiz_itki(y, f):
    """Motorun yayımladığı sayılardan F(t, p): burada yazılmış lüle."""
    n = y['thermochemistry']['nozzle']
    g, an, eps = n['gamma_nozzle'], n['cf_anchor'], y['expansion_ratio']
    t = np.array(y['thrust_curve']['time'])
    pc = np.array(y['thrust_curve']['pressure']) * 1e5
    ref = np.array(y['thrust_curve']['thrust'])
    ae, r_e = f['nozzle_exit_area_m2'], _pe_oran(g, eps)

    def ayrik(q):
        r = .4 * q
        return an * _cm(g, r) + _alan_orani(g, r) * (r - q)
    carpan = np.array([a / ayrik(P0 / p) for a, p in zip(ref, pc)])
    vak = carpan * (an * _cm(g, r_e) + eps * r_e)

    def itki(tt, p):
        q = p / np.interp(tt, t, pc)
        return (np.interp(tt, t, vak) - p * ae if r_e >= .4 * q
                else np.interp(tt, t, carpan) * ayrik(q))
    return itki


def test_k1_ayrilan_lulenin_vakum_impulsu_motorun_kendi_sayisi(ayrilan):
    assert ayrilan['thrust_curve_separation']['separated_fraction'] == 1.0
    f, tc, n = _akis(ayrilan)
    motor = (ayrilan['isp_vacuum'] * 9.80665 * ayrilan['propellant_mass'])
    assert n.vacuum_impulse_ns() == pytest.approx(motor, rel=5e-3)
    # eski formül (tam A_e terimi kesilmiş lülenin itkisine) motoru %20 aşardı
    eski = np.trapezoid(tc['thrust'], tc['time']) if hasattr(np, 'trapezoid') \
        else np.trapz(tc['thrust'], tc['time'])
    eski += P0 * f['nozzle_exit_area_m2'] * tc['time'][-1]
    assert eski > 1.2 * motor


def test_k1_itki_yerde_motorun_egrisi_yukarida_bagimsiz_lule(ayrilan):
    f, tc, n = _akis(ayrilan)
    itki = _bagimsiz_itki(ayrilan, f)
    for i in range(0, len(tc['time']) - 1, 29):
        t = tc['time'][i]
        assert n(t, P0) == pytest.approx(tc['thrust'][i], rel=1e-9)
        for h in (500., 3e3, 8e3, 12e3, 30e3):
            p = atm(h)[2]
            assert n(t, p) == pytest.approx(itki(t, p), rel=2e-4), (t, h)
    # yapışma basıncının iki yanı: ayrık ⟷ tam akan lüle, sıçrama < %2
    p_y = n.pe[0] / .4
    assert n.separated(0., p_y * 1.001) and not n.separated(0., p_y * .999)
    assert n(0., p_y * .999) == pytest.approx(n(0., p_y * 1.001), rel=.02)


def test_k1_iki_cozucu_ve_bagimsiz_ucus_ayni_tepe(ayrilan):
    f, tc, _n = _akis(ayrilan)
    itki = _bagimsiz_itki(ayrilan, f)
    mk, mp, d, cd = 45., f['propellant_consumed_kg'], .25, .3
    beklenen, _g, _v = _ucur(tc['time'], itki, mk + mp, mk, d, cd)
    a = ta.TrajectoryAnalyzer()
    a.set_thrust_curve(tc)
    a.set_nozzle_exit(f['nozzle_exit_area_m2'], f['thrust_reference_pressure_pa'])
    a.set_vehicle_parameters(mk, d, cd)
    r = a.calculate_trajectory(
        {'thrust': f['thrust'], 'burn_time': f['burn_time'],
         'total_impulse': f['total_impulse_ns'], 'propellant_mass_total': mp},
        {'launch_angle': 90.})
    aero = BarrowmanAero(body_diameter=d, nose_length=.75, body_length=5.,
                         fin_count=4, fin_root_chord=.5, fin_tip_chord=.25,
                         fin_span=.4, fin_sweep=.2)
    s = SixDOFTrajectory(
        aero, mk, mp, thrust_curve=tc, cd0=cd, rail_length=.01,
        nozzle_exit_area=f['nozzle_exit_area_m2'],
        thrust_reference_pressure=f['thrust_reference_pressure_pa']).solve()
    duz = r['performance']['trajectory_metrics']['max_altitude']
    assert duz == pytest.approx(beklenen, rel=.01)
    assert s['apogee'] == pytest.approx(beklenen, rel=.01)
    # iki çözücü de söyler; kayıt aynı işlevden
    assert 'warn.trajectory.nozzle_separated_at_launch' in [
        w['code'] for w in r['warnings']]
    assert 'warn.sixdof.nozzle_separated_at_launch' in [
        w['code'] for w in s['warnings']]
    for b in (r['nozzle_separation'], s['nozzle_separation']):
        assert b['separated_at_liftoff'] is True


def test_k1_yapisma_yuksekligi_basinctan(ayrilan):
    f, tc, n = _akis(ayrilan)
    h = np.linspace(0., 20e3, 201)
    t = np.linspace(0., .9 * tc['time'][-1], 201)
    b = n.flight_block(t, [atm(x)[2] for x in h], h, tc['time'][-1])
    # p_e(t) = 0,4·p_a(h) koşulunun ilk sağlandığı örnek
    k = next(i for i in range(201)
             if np.interp(t[i], n.t, n.pe) >= .4 * atm(h[i])[2])
    assert b['attached_from_altitude_m'] == h[k]
    assert b['separated_until_burnout'] is False


def test_k1_ayrilmayan_motorun_yuku_degismez(ornek):
    tc = fv.motor_flight_thrust('solid', ornek)['thrust_curve']
    assert set(tc) == {'time', 'thrust'}
    assert tc['thrust'] == ornek['thrust_curve']['thrust']


def test_k1_uclar_ayni_egriyi_ucurur_ve_soyler(istemci, ayrilan):
    f, tc, _n = _akis(ayrilan)
    ortak = dict(thrust_curve=tc, nozzle_exit_area=f['nozzle_exit_area_m2'],
                 thrust_reference_pressure=f['thrust_reference_pressure_pa'])
    kod, d = _post(istemci, '/api/trajectory-analysis', dict(
        ortak, initial_mass=45. + f['propellant_consumed_kg'], final_mass=45.,
        drag_coefficient=.3, reference_area=math.pi / 4 * .25 ** 2,
        launch_angle=90.))
    assert kod == 200, d
    kod, s = _post(istemci, '/api/six-dof-analysis', dict(
        ortak, dry_mass=45., propellant_mass=f['propellant_consumed_kg'],
        body_diameter=.25, body_length=5., nose_length=.75, cd0=.3,
        fin_count=4, fin_root_chord=.5, fin_tip_chord=.25, fin_span=.4,
        fin_sweep=.2, launch_elevation_deg=90.))
    assert kod == 200, s
    a = d['trajectory_data']['performance']['trajectory_metrics']['max_altitude']
    assert s['summary']['apogee'] == pytest.approx(a, rel=.01)
    assert s['nozzle_separation']['separated_at_liftoff'] is True
    assert d['trajectory_data']['nozzle_separation']['separated_at_liftoff']
    # K7: Mach 2'yi geçen uçuşta iki tepe birlikte; ikincisi neredeyse sabit
    # katsayının bağımsız çözümü
    plato = _ucur(tc['time'], _bagimsiz_itki(ayrilan, f), 45. + f[
        'propellant_consumed_kg'], 45., .25, .3, cdf=cd_plato)[0]
    for blok in (s['supersonic_drag'], d['trajectory_data']['supersonic_drag']):
        assert blok['constant_cd_apogee_m'] == pytest.approx(plato, rel=.01)
        assert blok['constant_cd_apogee_m'] < .9 * a
        assert len(blok['comparisons']) == 5
    for liste in (s['summary']['warnings'], d['trajectory_data']['warnings']):
        u = [w for w in liste if w['code'].endswith('constant_cd_apogee')]
        assert u[0]['params']['apogee_km'] == pytest.approx(plato / 1e3, rel=.01)
    bozuk = dict(tc, nozzle_flow=dict(tc['nozzle_flow'], gamma=.5))
    kod, y = _post(istemci, '/api/trajectory-analysis', dict(
        ortak, thrust_curve=bozuk, initial_mass=90., final_mass=45.,
        drag_coefficient=.3, reference_area=.05))
    assert kod == 422
    assert y['invalid_fields'][0]['field'] == 'thrust_curve.nozzle_flow'


# --- K2: hüküm penceresi ray çıkışından başlar ------------------------------
def _alti(itki, tb, kuru, itici, *, d=.12, ruzgar=0., ray=1., L=4., **ek):
    aero = BarrowmanAero(body_diameter=d, nose_length=4 * d, body_length=L,
                         fin_count=4, fin_root_chord=2 * d, fin_tip_chord=d,
                         fin_span=1.6 * d, fin_sweep=d)
    return SixDOFTrajectory(aero, kuru, itici, thrust=itki, burn_time=tb,
                            cd0=.4, wind_speed=ruzgar, rail_length=ray,
                            **ek).solve()


def test_k2_kisa_yanmada_ray_cikis_acisi_hukme_girer():
    # 0,84 s yanan motor, 30 m/s yan rüzgâr, 1 m ray. Beklenen açı kapalı
    # biçimden: v = sqrt(2·(F/m − g)·L), α = atan(rüzgâr / v).
    f, m, ray, w = 75e3, 50., 1., 30.
    r = _alti(f, .84, 20., 30., ruzgar=w, ray=ray)
    v = math.sqrt(2 * (f / m - 9.80665) * ray)
    beklenen = math.degrees(math.atan2(w, v))
    assert 25. < beklenen < 35.
    assert r['rail_exit_alpha_deg'] == pytest.approx(beklenen, rel=.03)
    assert r['max_alpha_deg'] >= r['rail_exit_alpha_deg'] > 15.
    assert min(r['static_margin_full'], r['static_margin_empty']) > 1.
    assert r['stable'] is not True
    assert r['flight_verdict']['stability'] == 'alpha_above_linear_limit'
    p = r['alpha_window']
    assert p['start'] == 'rail_exit'
    assert p['min_time_s'] == r['rail_exit_time_s'] < .1


def test_k2_ruzgarsiz_ve_uzun_yanmada():
    # rüzgâr yoksa hüküm değişmez
    s = _alti(3e3, 6., 20., 10., d=.15)
    assert s['max_alpha_deg'] < .01 and s['stable'] is True
    # uzun yanmada da (saat ölçütü 1 s) ray çıkışı artık özetin içinde
    r = _alti(3e3, 6., 20., 10., d=.15, ruzgar=12.)
    assert r['rail_exit_time_s'] < 1.
    a = math.degrees(math.atan2(12., r['rail_exit_speed_m_s']))
    assert a > 15.
    assert r['max_alpha_deg'] == pytest.approx(a, rel=.05)
    assert r['stable'] is False


def test_k2_ray_yanma_icinde_asilmadiysa_pencere_yanma_sonunda():
    r = _alti(3e3, .5, 20., 1., d=.15, ruzgar=3., ray=50.)
    assert r['rail_exit_time_s'] is None
    assert r['alpha_window']['start'] == 'burnout_on_rail'
    assert r['alpha_window']['min_time_s'] == .5


# --- K12: ray boyu düzlemsel çözücüye gider ---------------------------------
def _duz(istemci, ornek, **ek):
    f = fv.motor_flight_thrust('solid', ornek)
    mk, mp = 9., f['propellant_consumed_kg']
    g = dict(thrust_curve=f['thrust_curve'], final_mass=mk,
             initial_mass=mk + mp, drag_coefficient=.5,
             reference_area=math.pi / 4 * .1 ** 2,
             nozzle_exit_area=f['nozzle_exit_area_m2'],
             thrust_reference_pressure=f['thrust_reference_pressure_pa'])
    g.update(ek)
    kod, y = _post(istemci, '/api/trajectory-analysis', g)
    return kod, y, f, mk, mp


@pytest.mark.parametrize('ray', [1., 6.])
def test_k12_egik_atista_ray_boyu_tepeyi_belirler(istemci, ornek, ray):
    kod, y, f, mk, mp = _duz(istemci, ornek, launch_angle=60.,
                             launch_rail_length=ray)
    assert kod == 200, y
    t, th = (np.array(f['thrust_curve'][k]) for k in ('time', 'thrust'))
    ae = f['nozzle_exit_area_m2']
    beklenen, _g, v_ray = _ucur(
        t, lambda tt, p: np.interp(tt, t, th) + (P0 - p) * ae,
        mk + mp, mk, .1, .5, dt=.001, aci=60., ray=ray)
    d = y['trajectory_data']
    m = d['performance']['trajectory_metrics']
    assert m['max_altitude'] == pytest.approx(beklenen, rel=5e-3)
    r = d['launch_rail']
    assert r['modelled'] is True and r['length_m'] == ray
    assert r['exit_velocity_m_s'] == pytest.approx(v_ray, rel=.01)


def test_k12_bos_ray_bugunku_davranis_ve_sifir_ray_adiyla_red(istemci, ornek):
    kod, y, *_ = _duz(istemci, ornek, launch_angle=60.)
    assert kod == 200
    d = y['trajectory_data']
    assert d['launch_rail']['modelled'] is False
    assert 'launch_rail_length was not supplied' in d['launch_rail']['basis']
    for v in (0, -2):
        kod, y, *_ = _duz(istemci, ornek, launch_rail_length=v)
        assert kod == 422
        assert y['invalid_fields'][0]['field'] == 'launch_rail_length'


# --- K6: en büyük yük çarpanı kuvvetlerden, yanma sonunun iki yanından ------
@pytest.mark.parametrize('kuru,itki,d,yan', [(12., 9e3, .2, 'itkisiz'),
                                             (20., 6e3, .1, 'itkili')])
def test_k6_en_buyuk_yuk_carpani_bagimsiz_cozucuyle_ayni(kuru, itki, d, yan):
    from hrma.ui_ucus import ucus_durumu
    tb, mp, cd = 6., 24., .4
    aero = BarrowmanAero(body_diameter=d, nose_length=.8, body_length=4.,
                         fin_count=4, fin_root_chord=.4, fin_tip_chord=.2,
                         fin_span=.35, fin_sweep=.2)
    c = SixDOFTrajectory(aero, kuru, mp, thrust=itki, burn_time=tb, cd0=cd,
                         rail_length=1.)
    r = c.solve()
    idx = np.linspace(0, len(r['time']) - 1, 50).astype(int)
    s = ucus_durumu(c, r, idx)
    _h, n, _v = _ucur([0., tb], lambda t, p: itki, kuru + mp, kuru, d, cd,
                      dt=.005, ray=1.)
    assert s['max_load_factor_g'] == pytest.approx(n, rel=.01)
    assert s['max_load_factor_time_s'] == pytest.approx(tb, abs=.05)
    # tepe hangi yandaysa o: sürükleme / kütle ⟷ (itki − sürükleme) / kütle
    k = int(np.nonzero(r['time'] == tb)[0][0])
    surukleme = r['dynamic_pressure'][k] * math.pi / 4 * d * d \
        * cd_dusus(r['mach'][k], cd) / (kuru * 9.80665)
    itkili = itki / (kuru * 9.80665) - surukleme
    assert (surukleme > itkili) == (yan == 'itkisiz')
    assert s['max_load_factor_g'] == pytest.approx(
        max(surukleme, itkili), rel=.01)


# --- K5: enine atalet bilinen kütle yerleşiminden ---------------------------
def _yerlesim(inert, itici):
    return {'schema': fv.CG_LAYOUT_SCHEMA, 'version': fv.CG_LAYOUT_SCHEMA_VERSION,
            'stations_from': 'tail', 'inert': inert, 'propellant': itici}


def _cozucu(lay, L, d, kuru, itici, **ek):
    cg = fv.component_cg(lay, L, kuru, itici, **ek)
    aero = BarrowmanAero(body_diameter=d, nose_length=.5, body_length=L,
                         fin_count=4, fin_root_chord=.3, fin_tip_chord=.15,
                         fin_span=.2, fin_sweep=.1)
    return cg, SixDOFTrajectory(aero, kuru, itici, thrust=5e3, burn_time=5.,
                                x_cg_table=cg['table'])


def test_k5_atalet_parcalarin_yeri_ve_boyundan():
    L, d = 4., .2
    lay = _yerlesim(
        [{'key': 'engine_dry', 'mass_kg': 20., 'x_from_tail_m': .6,
          'length_m': 1.2}],
        [{'key': 'propellant_grain', 'model': 'fixed', 'loaded_kg': 30.,
          'consumed_kg': 30., 'x_from_tail_m': .7, 'length_m': 1.}])
    _cg, s = _cozucu(lay, L, d, 20. + 10. + 5., 30.,
                     payload_mass_kg=5., payload_station_m=.8)
    # (kütle, kıçtan yer, boy): motor, tane, yük, gövde (tekdüze)
    for t, tane in ((0., 30.), (99., 0.)):
        p = [(20., .6, 1.2), (tane, .7, 1.), (5., L - .8, 0.), (10., L / 2, L)]
        m = sum(q[0] for q in p)
        x = sum(q[0] * q[1] for q in p) / m
        beklenen = (sum(q[0] * ((q[1] - x) ** 2 + q[2] ** 2 / 12) for q in p)
                    + m * 3 * (d / 2) ** 2 / 12)
        assert s._inertia(s._mass_at(t), s._cg_at(t))[1] == pytest.approx(
            beklenen, rel=1e-9)
    # bütün kütleyi gövdeye yayan çubuk dolu araçta bundan çok büyüktü
    m, x = 65., s._cg_at(0.)
    cubuk = m * (3 * (d / 2) ** 2 + L * L) / 12 + m * (x - L / 2) ** 2
    assert cubuk > 1.25 * s._inertia(m, x)[1]


def test_k5_sivi_sutunu_ve_tekduze_cubuk_kapali_bicim():
    L, d, h = 3., .3, 1.1
    m = 1000. * math.pi / 4 * .28 ** 2 * h
    lay = _yerlesim([], [{'key': 'fuel_tank', 'model': 'liquid_column',
                          'loaded_kg': m, 'consumed_kg': m,
                          'base_from_tail_m': .5, 'inner_diameter_m': .28,
                          'inner_length_m': 1.5, 'density_kg_m3': 1000.}])
    _cg, s = _cozucu(lay, L, d, 12., m)
    x = (12. * L / 2 + m * (.5 + h / 2)) / (12. + m)
    beklenen = (12. * ((L / 2 - x) ** 2 + L * L / 12)
                + m * ((.5 + h / 2 - x) ** 2 + h * h / 12)
                + (12. + m) * 3 * (d / 2) ** 2 / 12)
    assert s._inertia(s._mass_at(0.), s._cg_at(0.))[1] == pytest.approx(
        beklenen, rel=5e-3)
    # itici bitince yalnız gövde kalır: tekdüze çubuk, mL²/12
    assert s._inertia(12., s._cg_at(99.))[1] == pytest.approx(
        12. * (L * L + 3 * (d / 2) ** 2) / 12, rel=1e-9)


def test_k5_motorun_yerlesimi_boy_tasir_eski_yerlesim_cubukta_kalir(ornek):
    v = fv.normalize('solid', ornek, assembly=True)
    lay = v['airframe_resolved']['mass_layout']
    assert lay['inert'][0]['length_m'] == v['engine_length_m']
    assert lay['propellant'][0]['length_m'] == pytest.approx(
        ornek['grain_length'] / 1e3)
    P = v['flight_thrust']['propellant_consumed_kg']
    kuru = v['engine_inert_mass'] + 5.
    _cg, s = _cozucu(lay, 1.8, .125, kuru, P)
    assert s._atalet_tablo is not None
    eski = json.loads(json.dumps(lay))
    for k in eski['inert'] + eski['propellant']:
        k.pop('length_m')
    cg, s = _cozucu(eski, 1.8, .125, kuru, P)
    assert 'inertia_kg_m2' not in cg['table'] and s._atalet_tablo is None
    m, x = kuru + P, s._cg_at(0.)
    assert s._inertia(m, x)[1] == pytest.approx(
        m * (3 * .0625 ** 2 + 1.8 ** 2) / 12 + m * (x - .9) ** 2)


# --- K7: Mach 2'yi geçen uçuş sürükleme eğrisini söyler ---------------------
@pytest.mark.parametrize('itki,gecer', [(9e3, True), (1.2e3, False)])
def test_k7_mach2_ustu_iki_cozucude_adiyla_yazar(itki, gecer):
    kuru, mp, tb, d = 15., 15., 5., .12
    s = _alti(itki, tb, kuru, mp, d=d)
    a = ta.TrajectoryAnalyzer()
    a.set_vehicle_parameters(kuru, d, .4)
    r = a.calculate_trajectory(
        {'thrust': itki, 'burn_time': tb, 'total_impulse': itki * tb,
         'propellant_mass_total': mp}, {'launch_angle': 90.})
    assert (s['max_mach'] > 2.) is gecer
    for y, on in ((s, 'warn.sixdof.drag_'), (r, 'warn.trajectory.drag_')):
        assert ('supersonic_drag' in y) is gecer
        if gecer:
            b = y['supersonic_drag']
            assert b['max_mach'] == pytest.approx(s['max_mach'], rel=.02)
            assert b['from_mach'] == 2. and b['curve'] == 'published_decay'
            assert any(w['code'].startswith(on) for w in y['warnings'])


def test_k7_plato_istenirse_dusuk_kestirdigi_yazar():
    s = _alti(9e3, 5., 15., 15., d=.12, drag_curve='plateau')
    assert 'underestimates' in s['supersonic_drag']['basis']
    assert 'warn.sixdof.drag_plateau_above_mach2' in [
        w['code'] for w in s['warnings']]


# --- vakum itki eğrisi (yörünge hesabının girdisi) --------------------------
def test_vakum_itki_egrisi_motorun_vakum_impulsunu_verir(ornek, ayrilan):
    for y, pay in ((ornek, .015), (ayrilan, .005)):
        f = fv.motor_flight_thrust('solid', y)
        v = f['vacuum_thrust_curve']
        assert v['time'] == f['thrust_curve']['time']
        impuls = float(np.sum(np.diff(v['time']) * (
            np.array(v['thrust'][1:]) + np.array(v['thrust'][:-1])) / 2))
        assert impuls == pytest.approx(
            y['isp_vacuum'] * 9.80665 * y['propellant_mass'], rel=pay)
    # yerde yapışık motorda F_ref + p_ref·A_e
    f = fv.motor_flight_thrust('solid', ornek)
    assert f['vacuum_thrust_curve']['thrust'][5] == pytest.approx(
        f['thrust_curve']['thrust'][5] + P0 * f['nozzle_exit_area_m2'],
        rel=1e-12)


def test_k7_cizelge_yayimlanmis_satirlarin_ortalamasi():
    from hrma.analysis import six_dof_trajectory as sdt
    assert [m for m, _ in sdt.CD_SUPERSONIC_DECAY] == list(MACH)
    assert [f for _, f in sdt.CD_SUPERSONIC_DECAY] == pytest.approx(
        list(DUSUS), abs=1.5e-3)
    m5 = [s[6] / s[0] for c in ARACLAR.values() for s in c]
    yayilim = max(abs(q / DUSUS[6] - 1.) for q in m5)
    assert sdt.CD_DECAY_SPREAD == pytest.approx(yayilim, abs=.01)


def test_k7_iki_cozucu_varsayilanda_ayni_egriyle_ucar():
    a = ta.TrajectoryAnalyzer()
    a.set_vehicle_parameters(10., .1, .4)
    from hrma.analysis import six_dof_trajectory as sdt
    for m in (.5, 1.1, 2., 3.25, 5., 8.):
        beklenen = cd_dusus(m, .4)
        assert a._drag_coefficient_mach(m) == pytest.approx(beklenen, rel=2e-3)
        assert sdt.drag_coefficient_mach(m, .4) == pytest.approx(
            beklenen, rel=2e-3)


def _suzul(h, v, aci, m, cdf, dt=.1):
    """Sönmeden tepeye süzülüş (RK4, yuvarlak Dünya) → (tepe, yatay yol) [m]."""
    cd0, s = .704 / cd_plato(2., 1.), math.pi / 4 * (6.5 * .0254) ** 2
    y = np.array([0., h, v * math.cos(math.radians(aci)),
                  v * math.sin(math.radians(aci))])

    def f(y):
        hiz, r = math.hypot(y[2], y[3]), 6371e3 + y[1]
        if y[1] > 84e3:                 # çizelgenin üstü: hava yok
            k = 0.
        else:
            rho, a, _p = atm(y[1])
            k = -.5 * rho * hiz * s * cdf(hiz / a, cd0) / m
        return np.array([y[2], y[3], k * y[2], k * y[3] - 9.80665
                         * (6371e3 / r) ** 2 + y[2] ** 2 / r])
    while y[3] > 0.:
        k1 = f(y)
        k2 = f(y + dt / 2 * k1)
        k3 = f(y + dt / 2 * k2)
        y = y + dt / 6 * (k1 + 2 * k2 + 2 * k3 + f(y + dt * k3))
    return y[1], y[0]


def test_k7_kiyaslar_yayimlanmis_tepelerden_yeniden_hesapla():
    """Yanıttaki beş kıyas elle yazılmış sayı değil: NASA GSFC X-721-66-569
    (Drag Case 1, ikinci kademe sönmesi → tepe) ve X-721-66-85 (14.28 GT,
    radar). Uçuşun yol açısı yayımlanmamış; ölçülen menzilden çözülür."""
    from hrma.analysis.six_dof_trajectory import DRAG_CURVE_COMPARISONS as K
    ft, lb = .3048, .45359237
    el = [(67251, 6469, 73.85, 60, 653217), (66160, 6052, 73.80, 80, 578160),
          (68920, 6484, 82.00, 60, 696416), (67786, 6063, 81.97, 80, 615746)]
    for (h, v, aci, yuk, tepe), k in zip(el, K):
        assert k['kind'] == 'published_calculation'
        assert k['published_apogee_m'] == pytest.approx(tepe * ft, abs=1.)
        for cdf, ad in ((cd_dusus, 'apogee_error_percent'),
                        (cd_plato, 'constant_cd_error_percent')):
            z, _x = _suzul(h * ft, v * ft, aci, (58.75 + yuk) * lb, cdf)
            assert 100 * (z / (tepe * ft) - 1) == pytest.approx(
                k[ad][0], abs=.25)
    k = K[4]
    assert k['kind'] == 'measured_flight'
    assert k['published_apogee_m'] == pytest.approx(473835 * ft, abs=1.)
    for cdf, ad in ((cd_dusus, 'apogee_error_percent'),
                    (cd_plato, 'constant_cd_error_percent')):
        hata = []
        for kutle in (126.75, 154.):
            lo, hi = 60., 80.
            for _ in range(11):
                aci = (lo + hi) / 2
                z, x = _suzul(62027 * ft, 5891 * ft, aci, kutle * lb, cdf, .4)
                lo, hi = (aci, hi) if x > (371061 - 20600) * ft else (lo, aci)
            hata.append(100 * (z / (473835 * ft) - 1))
        assert hata == pytest.approx(k[ad], abs=.4)

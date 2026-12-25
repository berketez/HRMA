"""6-DOF uçuş yükseklikteki bir sahadan başlar; düzlemsel uçuş çözücünün
sınıf varsayılanı olan aracı (50 kg, Ø0,15 m) hiçbir uçtan uçurmaz (3.1.0, T9).

Beklenti bağımsızdır: hava ISO 2533 / ICAO standart atmosferinin troposfer
bağıntısından burada hesaplanır, tepe kapalı formdan (v²/2g) gelir.
"""
import math

import pytest

from hrma.analysis.six_dof_trajectory import (BarrowmanAero, SixDOFTrajectory,
                                              _atmosphere)

UC = '/api/six-dof-analysis'
ARAC = {'body_diameter': 0.15, 'body_length': 2.4, 'nose_length': 0.4,
        'nose_type': 'ogive', 'fin_count': 4, 'fin_root_chord': 0.2,
        'fin_tip_chord': 0.1, 'fin_span': 0.12, 'fin_sweep': 0.08,
        'dry_mass': 18.0, 'propellant_mass': 6.0, 'thrust': 2500.0,
        'burn_time': 4.0, 'cd0': 0.45, 'rail_length': 5.0}


def isa_yogunluk(h):
    """ISA troposferi: T = 288,15 − 0,0065 h, p = p0 (T/T0)^(g0/(R L))."""
    T0, p0, L, R, g0 = 288.15, 101325.0, 0.0065, 287.05287, 9.80665
    # jeopotansiyel yükseklik (ISO 2533: r = 6 356 766 m)
    H = 6356766.0 * h / (6356766.0 + h)
    T = T0 - L * H
    return p0 * (T / T0) ** (g0 / (R * L)) / (R * T)


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def deniz(istemci):
    return istemci.post(UC, json=ARAC).get_json()


@pytest.fixture(scope='module')
def yayla(istemci):
    return istemci.post(UC, json=dict(ARAC, launch_altitude=1500)).get_json()


def test_zero_altitude_is_bit_identical_to_the_missing_field(istemci, deniz):
    sifir = istemci.post(UC, json=dict(ARAC, launch_altitude=0)).get_json()
    assert sifir['summary'] == deniz['summary']
    assert sifir['series'] == deniz['series']


def test_air_starts_at_the_site(yayla):
    s = yayla['series']
    i = next(j for j, v in enumerate(s['speed']) if v > 20.0)
    h = 1500.0 + s['altitude'][i]
    rho = 2.0 * s['dynamic_pressure_pa'][i] / s['speed'][i] ** 2
    assert _atmosphere(1500.0)[0] == pytest.approx(isa_yogunluk(1500.0),
                                                   rel=2e-3)
    assert rho == pytest.approx(isa_yogunluk(h), rel=2e-3)


def test_apogee_is_published_from_ground_and_from_sea(deniz, yayla):
    for y, h0 in ((deniz, 0.0), (yayla, 1500.0)):
        o = y['summary']
        assert o['launch_site_elevation_m'] == h0
        assert o['apogee_msl_m'] - o['apogee'] == pytest.approx(h0, abs=1e-6)
        assert o['apogee_datum'] == y['series']['altitude_datum'] \
            == 'above_launch_site'
    # ince havada aynı araç yerden daha yükseğe çıkar
    assert yayla['summary']['apogee'] > deniz['summary']['apogee']


@pytest.mark.parametrize('h0', [0.0, 1500.0, 5000.0])
def test_drag_free_climb_matches_the_closed_form(h0):
    """Sürüklemesiz dik atış: tepe = yanma sonu yüksekliği + v²/(2g)."""
    aero = BarrowmanAero(body_diameter=0.15, nose_length=0.4, body_length=2.4,
                         nose_type='ogive', fin_count=0, fin_root_chord=0.0,
                         fin_tip_chord=0.0, fin_span=0.0, fin_sweep=0.0)
    r = SixDOFTrajectory(aero, dry_mass=18.0, propellant_mass=0.5,
                         thrust=2500.0, burn_time=1.0, cd0=0.0,
                         launch_elevation_deg=90.0, coriolis=False,
                         launch_altitude=h0).solve(t_max=60.0)
    i = min(range(len(r['time'])), key=lambda j: abs(r['time'][j] - 1.2))
    v, h = r['speed'][i], r['altitude'][i]
    g = 9.80665 * (6371000.0 / (6371000.0 + h0 + h)) ** 2
    # kanatsız gövdede kararlılık hükmü tepeyi yayımlatmaz: seri okunur
    assert max(r['altitude']) == pytest.approx(h + v * v / (2 * g), rel=5e-3)


@pytest.fixture
def nobetci(monkeypatch):
    """Çözücünün sınıf varsayılanları (50 kg, Ø0,15 m) NaN'a çevrilir: uçuş
    onları okursa sonuç sonlu kalamaz ya da çözücü adıyla reddeder."""
    from hrma.analysis import trajectory_analysis as ta
    asil, kurulan = ta.TrajectoryAnalyzer.__init__, []

    def kur(self, *a, **k):
        asil(self, *a, **k)
        assert (self.vehicle_mass_dry, self.vehicle_diameter) == (50, 0.15)
        self.vehicle_mass_dry = self.vehicle_diameter = math.nan
        kurulan.append(self)
    monkeypatch.setattr(ta.TrajectoryAnalyzer, '__init__', kur)
    return kurulan


def test_planar_endpoint_never_flies_the_class_vehicle(istemci, nobetci):
    y = istemci.post('/api/trajectory-analysis', json={
        'initial_mass': 24.0, 'final_mass': 18.0, 'thrust': 2500.0,
        'burn_time': 4.0, 'drag_coefficient': 0.45,
        'reference_area': math.pi / 4 * 0.15 ** 2, 'launch_angle': 88.0,
        'wind_speed': 0.0}).get_json()
    assert nobetci and y['status'] == 'success', y
    assert all(a.vehicle_mass_dry == 18.0 for a in nobetci)
    assert math.isfinite(y['trajectory_data']['performance']
                         ['trajectory_metrics']['max_altitude'])


def test_calculate_never_flies_the_class_vehicle(istemci, nobetci):
    """Aracı tarif edilmeyen hibrit motor: uçan kütle ve çap motorunkidir."""
    y = istemci.post('/calculate', json={
        'fuel_type': 'htpb', 'oxidizer_type': 'n2o', 'thrust': 1000,
        'burn_time': 5, 'chamber_pressure': 20, 'of_ratio': 6,
        'include_plots': False, 'calculate_trajectory': True}).get_json()
    assert nobetci
    ucan = [a for a in nobetci if math.isfinite(a.vehicle_mass_dry)]
    if y['trajectory'].get('error'):
        assert not ucan           # uçmadıysa sayı da yayımlanmadı
    else:
        assert ucan and all(math.isfinite(a.vehicle_diameter) for a in ucan)


def test_design_mission_never_flies_the_class_vehicle(nobetci):
    from hrma.design_space.requirements import Mission, fly
    g = Mission(payload_kg=2.0, apogee_m=3000.0, airframe_dry_mass_kg=3.0,
                body_diameter_m=0.15, drag_coefficient=0.45,
                launch_elevation_deg=88.0, launch_altitude_m=0.0,
                rail_length_m=5.0, min_liftoff_thrust_to_weight=5.0,
                max_liftoff_thrust_to_weight=12.0)
    r = fly(g, {'thrust_n': 2500.0, 'burn_time_s': 4.0,
                'total_impulse_ns': 10000.0, 'propellant_burned_kg': 5.0,
                'dead_mass_kg': 8.0, 'diameter_m': 0.12})
    assert [a.vehicle_mass_dry for a in nobetci] == [13.0]
    assert r['status'] == 'ok' and math.isfinite(r['apogee_m'])

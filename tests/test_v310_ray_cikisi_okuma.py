"""Ray çıkışı okuması rüzgârdan bağımsız olarak ray ucunda yapılır (v3.1.0).

Rüzgâr 0 iken 6-DOF çözücüsü raydan çıkarken en uzun adımıyla (0,1 s)
ilerliyordu ve "ray çıkış hızı" rayı aşan ilk örnekten okunuyordu: 5 m'lik
ray için 6,99 m'deki hız yayımlanıyordu (25 kN'luk sıvı araçta 21,7 m/s;
el hesabı 18,3 m/s). Yörünge doğruydu, yalnız okuma yanlıştı.
"""
import contextlib
import io
import math

import numpy as np
import pytest

from hrma.analysis import six_dof_trajectory as sdt

#: Sabit itkili üç araç: ray ucuna yavaş, orta ve hızlı varanlar.
GOVDE = dict(nose_length=0.5, nose_type='ogive', fin_count=4, cd0=0.45,
             wind_direction_deg=0, launch_elevation_deg=90,
             launch_azimuth_deg=0, rail_length=5)
AGIR = dict(GOVDE, body_diameter=0.48, body_length=3.0, dry_mass=279.7,
            propellant_mass=300.19, thrust=25000, burn_time=30)
HAFIF = dict(GOVDE, body_diameter=0.091, body_length=1.06, dry_mass=3.42,
             propellant_mass=2.407, thrust=1298.5, burn_time=2.28)
ARACLAR = {'agir': AGIR, 'hafif': HAFIF}


@pytest.fixture(scope='module')
def client():
    from hrma.app import app
    app.config['TESTING'] = True
    return app.test_client()


def _ozet(client, arac, **ek):
    with contextlib.redirect_stdout(io.StringIO()):
        r = client.post('/api/six-dof-analysis', json=dict(arac, **ek))
    assert r.status_code == 200
    return r.get_json()['summary']


def _el_hesabi(arac):
    """Sabit itki; ray boyunca yakıt kaybı işin yarısında alınır, sürükleme
    ihmal: v = √(2·a·L), a = F/m − g."""
    L, mdot = arac['rail_length'], arac['propellant_mass'] / arac['burn_time']
    m = arac['dry_mass'] + arac['propellant_mass']
    t = 0.0
    for _ in range(20):
        a = arac['thrust'] / (m - mdot * t / 2) - 9.80665
        t = math.sqrt(2 * L / a)
    return math.sqrt(2 * a * L), t


@pytest.mark.parametrize('ad', sorted(ARACLAR))
@pytest.mark.parametrize('ruzgar', [0, 0.5, 2, 5])
def test_ray_cikis_hizi_her_ruzgarda_el_hesabina_uyar(client, ad, ruzgar):
    s = _ozet(client, ARACLAR[ad], wind_speed=ruzgar)
    v_el, t_el = _el_hesabi(ARACLAR[ad])
    assert s['rail_exit_speed_m_s'] == pytest.approx(v_el, rel=0.02)
    assert s['rail_exit_time_s'] == pytest.approx(t_el, rel=0.02)
    # okuma ray ucundadır: dik rayda irtifa = ray boyu
    assert s['rail_exit_altitude_m'] == pytest.approx(5.0, rel=0.006)


def test_ruzgar_ray_cikis_hizini_degistirmez(client):
    """Rayda yalnız eksen boyu kuvvet iş görür; 0 ve 5 m/s rüzgârda çıkış
    hızı aynıdır (sürükleme farkı binde birin altında). Hücum açısı ise
    bağıl rüzgârın açısıdır: atan(w/v)."""
    durgun = _ozet(client, AGIR, wind_speed=0)
    ruzgarli = _ozet(client, AGIR, wind_speed=5)
    assert durgun['rail_exit_speed_m_s'] == pytest.approx(
        ruzgarli['rail_exit_speed_m_s'], rel=0.01)
    assert durgun['rail_exit_alpha_deg'] == pytest.approx(0.0, abs=1e-6)
    hafif_ruzgar = _ozet(client, AGIR, wind_speed=0.5)
    assert hafif_ruzgar['rail_exit_alpha_deg'] == pytest.approx(
        math.degrees(math.atan2(0.5, hafif_ruzgar['rail_exit_speed_m_s'])),
        abs=0.05)


def test_egik_rayda_da_okuma_ray_ucunda(client):
    s = _ozet(client, AGIR, wind_speed=0, launch_elevation_deg=80)
    assert s['rail_exit_altitude_m'] == pytest.approx(
        5.0 * math.sin(math.radians(80)), rel=0.006)


def _dizi(adim, ivme=33.3, n=12):
    t = np.arange(n) * adim
    sifir = np.zeros(n)
    r = np.array([sifir, sifir, 0.5 * ivme * t ** 2])
    v = np.array([sifir, sifir, ivme * t])
    # gövde ekseni düşey: x_b → U
    q = np.tile(np.array([[math.sqrt(.5)], [0.0], [-math.sqrt(.5)], [0.0]]),
                (1, n))
    return t, r, v, q


def test_sabit_ivmede_ara_deger_tam():
    """Kapalı biçim: s = a·t²/2 → v(L) = √(2aL), t(L) = √(2L/a)."""
    t, r, v, q = _dizi(0.1)
    o = sdt.rail_exit_state(t, r, v, r[2], q, np.zeros(3), np.zeros(t.size),
                            5.0, 10.0)
    assert o['speed_m_s'] == pytest.approx(math.sqrt(2 * 33.3 * 5), rel=1e-12)
    assert o['time_s'] == pytest.approx(math.sqrt(2 * 5 / 33.3), rel=1e-12)
    assert o['altitude_m'] == pytest.approx(5.0, rel=1e-12)
    # yan rüzgâr: açı ray doğrultusundaki hızla ölçülür
    w = np.array([3.0, 0.0, 0.0])
    o = sdt.rail_exit_state(t, r, v, r[2], q, w, np.zeros(t.size), 5.0, 10.0)
    assert o['alpha_deg'] == pytest.approx(
        math.degrees(math.atan2(3.0, math.sqrt(2 * 33.3 * 5))), rel=1e-9)


def test_ornek_ray_ucundaysa_ornegin_kendisi_okunur():
    """Payın içindeki örnek bit-aynı okunur; ray aşılmadıysa okuma yok."""
    t, r, v, q = _dizi(0.1)
    L = float(r[2][6]) / (1 + 0.5 * sdt.RAIL_EXIT_SAMPLE_TOL)
    alfa = np.arange(t.size) * 1.0
    o = sdt.rail_exit_state(t, r, v, r[2], q, np.zeros(3), alfa, L, 10.0)
    assert o == {'time_s': float(t[6]), 'speed_m_s': float(v[2][6]),
                 'altitude_m': float(r[2][6]), 'alpha_deg': 6.0}
    assert sdt.rail_exit_state(t, r, v, r[2], q, np.zeros(3), alfa,
                               500.0, 10.0) is None

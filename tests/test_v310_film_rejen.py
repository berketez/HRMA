"""v3.1.0 A33: rejeneratif + film, düzeltilmiş adyabatik cidar sıcaklığı.

Kaynak: NASA SP-125 (Huzel & Huang, 1967) Eş. 4-34, s. 116-117. Ölçütler:
docs/scofield/raw/OH/V310/dump-sogutma/OLCUT.md.
"""
import copy

import numpy as np
import pytest

from hrma.analysis import regen_cooling as rc

GIRDI = dict(
    chamber_pressure=50e5, chamber_temperature=3400.0, gamma=1.17,
    molecular_weight=22.0, throat_diameter=0.055, expansion_ratio=8.0,
    n_channels=40, channel_width=3e-3, channel_height=2e-3,
    wall_thickness=1e-3, wall_material='cucrzr')
SOGUTUCU = {
    'rp1': dict(coolant='rp1', coolant_mdot=3.2, coolant_inlet_temp=300.0,
                coolant_inlet_pressure=80e5),
    'hydrogen': dict(coolant='hydrogen', coolant_mdot=1.0,
                     coolant_inlet_temp=40.0, coolant_inlet_pressure=90e5)}
AKISKAN = {'rp1': 'rp1', 'hydrogen': 'ParaHydrogen'}


def _coz(sogutucu, film=None, **ek):
    md = {'chamber_diameter': 0.11, 'chamber_length': 0.12,
          'mdot_total': 10.0}
    if film:
        md['film_coolant'] = dict(
            mdot_kg_s=film, efficiency=0.5, pressure_pa=50e5,
            inlet_temperature_k=SOGUTUCU[sogutucu]['coolant_inlet_temp'],
            fluid=AKISKAN[sogutucu])
        md['film_coolant'].update(ek)
    return rc.RegenCooling(motor_data=md, **GIRDI,
                           **SOGUTUCU[sogutucu]).solve()


def test_sp125_ornek_4_5_duzeltilmis_taw_yolundan():
    """1900 °R, düz levha gibi tek h_g ve sabit c_p ile marşın kendi yolu."""
    kasa = rc.RegenCooling(**GIRDI, **SOGUTUCU['rp1'])
    # Kitabın sayıları (Btu, lb, in, °R) tutarlı birim kümesi olarak girer.
    kasa._film_tablosu = ((np.array([1.0, 9000.0]),
                           3.6 * np.array([1.0, 9000.0])), 'c_pvc = 3.6')
    x = np.linspace(0.0, 1.0, 21)
    r = np.full(21, 1.0 / (2.0 * np.pi))            # toplam alan 1 in2
    s = kasa._film_corrected_taw(
        dict(mdot_kg_s=0.001392, efficiency=0.5, inlet_temperature_k=50.0),
        np.full(21, 5240.0), np.full(21, 0.0011), x, r)
    assert s['outlet_K'][-1] == pytest.approx(1900.0, rel=0.01)
    # İstasyon değeri kendi hücresinin ortalamasıdır: giriş ile çıkış arası.
    assert 50.0 < s['taw_K'][0] < s['outlet_K'][0]
    assert s['outlet_K'][-2] < s['taw_K'][-1] < s['outlet_K'][-1]


@pytest.mark.parametrize('sogutucu', ['rp1', 'hydrogen'])
def test_film_arttikca_cidar_duser_ve_sinirlar(sogutucu):
    filmsiz = _coz(sogutucu)
    assert 'film' not in filmsiz
    onceki = filmsiz['summary']['max_wall_hot_K']
    for debi in (0.05, 0.2, 0.5):
        m = _coz(sogutucu, debi)
        assert m['summary']['max_wall_hot_K'] < onceki
        onceki = m['summary']['max_wall_hot_K']
        film = np.array(m['film']['film_temperature_K'])
        taban = np.array(m['film']['recovery_temperature_no_film_K'])
        assert np.all(film <= taban + 1e-9)
        assert np.all(film >= SOGUTUCU[sogutucu]['coolant_inlet_temp'] - 1e-6)
        assert np.all(np.diff(film[:m['throat_index']]) > 0.0)
        # Yayımlanan sürücü sıcaklık düzeltilmiş değerdir (soğutucu tabanlı).
        assert np.allclose(m['T_recovery_K'],
                           np.maximum(film, m['T_coolant_K']))
        assert np.all(np.array(m['q_MW_m2']) >= -1e-12)


def test_film_sifira_giderken_filmsiz_marsa_iner():
    a = _coz('rp1')
    b = _coz('rp1', 1e-9)
    assert b['summary']['max_wall_hot_K'] == pytest.approx(
        a['summary']['max_wall_hot_K'], rel=1e-6)
    assert b['summary']['total_heat_W'] == pytest.approx(
        a['summary']['total_heat_W'], rel=1e-6)


def test_soguk_film_sogutucuya_enerji_kapanir():
    from CoolProp.CoolProp import PropsSI
    m = _coz('hydrogen', 0.2)
    s = m['summary']
    artis = (PropsSI('Hmass', 'T', s['coolant_exit_temp_K'], 'P',
                     s['coolant_exit_pressure_bar'] * 1e5, 'ParaHydrogen')
             - PropsSI('Hmass', 'T', 40.0, 'P', 90e5, 'ParaHydrogen'))
    assert artis * 1.0 == pytest.approx(s['total_heat_W'], rel=1e-9)
    assert m['film']['march_passes'] < rc.REGEN_FILM_MARCH_MAX_PASSES


def test_verim_bandi_yonu():
    tepe = [_coz('hydrogen', 0.2, efficiency=v)['summary']['max_wall_hot_K']
            for v in (0.25, 0.5, 0.7)]
    assert tepe[0] > tepe[1] > tepe[2]


def test_govdesiz_marsta_film_govdede_isinir():
    a = _coz('rp1', 0.2)
    b = _coz('rp1', 0.2, upstream_area_m2=0.05)
    assert b['film']['film_temperature_K'][0] > a['film'][
        'film_temperature_K'][0]
    assert b['summary']['max_wall_hot_K'] > a['summary']['max_wall_hot_K']


def test_filmsiz_marsta_ortak_islev_motorunkiyle_ayni():
    from hrma.engines import liquid_rocket_engine as lre
    assert lre.solve_film_wall_march is rc.solve_film_wall_march


def test_girdi_sozlugu_degismez():
    md = {'film_coolant': dict(mdot_kg_s=0.2, efficiency=0.5,
                               pressure_pa=50e5, inlet_temperature_k=300.0,
                               fluid='rp1')}
    kopya = copy.deepcopy(md)
    rc.RegenCooling(motor_data=md, **GIRDI, **SOGUTUCU['rp1']).solve()
    assert md == kopya


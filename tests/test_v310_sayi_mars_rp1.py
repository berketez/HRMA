"""V310 / SAYI-MARŞ 1 — RP-1 soğutma marşı çizilen nozulun üstünde koşar.

3.0.7'ye kadar marş nozul tipini üst düzey ``nozzle_type``te alıyor, kontur
örnekleyicisi yalnız ``nozzle_angles`` içinde arıyordu: sessiz bir 15 derecelik
koni (örnekte 307,6 mm; çizilen 244,7 mm). Beklenen sayılar bağımsız marştan
(``tests/support/bagimsiz_mars.py``), ürünün eski çıktısından değil.
"""

import numpy as np
import pytest

from hrma.app import app
from tests.support.bagimsiz_mars import can, mars, urun
from tests.test_v310_sayi_sivi_k7 import ORNEK


def _yanit(**ek):
    r = app.test_client().post('/calculate_liquid', json=dict(ORNEK, **ek))
    assert r.status_code == 200
    return r.get_json()


def _girdi(d):
    return d['thermal_protection']['station_march']['march_inputs']


@pytest.fixture(scope='module')
def ornek():
    return _yanit()


def test_mars_yayimlanan_konturun_ustunde(ornek):
    u, _ = urun(_girdi(ornek))
    p = np.array(ornek['nozzle_contour']['points']) * 1e3
    x, r = np.array(u['x_mm']), np.array(u['r_mm'])
    assert u['x_exit_mm'] == pytest.approx(p[-1, 0], rel=1e-9)
    ic = x >= 0.0
    assert r[ic] == pytest.approx(np.interp(x[ic], p[:, 0], p[:, 1]),
                                  rel=1e-9)

    def alan(z, y):
        return np.pi * np.sum((y[1:] + y[:-1])
                              * np.hypot(np.diff(z), np.diff(y)))
    assert alan(x[ic], r[ic]) == pytest.approx(alan(p[:, 0], p[:, 1]),
                                               rel=1e-3)


@pytest.mark.parametrize('ek', [
    {}, {'nozzle_type': 'bell_60'}, {'nozzle_type': 'conical'},
    {'thrust': 20000, 'mixture_ratio': 2.2}, {'chamber_pressure': 100}])
def test_bagimsiz_marsla_ayni(ek):
    d = _yanit(**ek)
    mi = _girdi(d)
    u, sayi = urun(mi)
    b = mars(mi, np.array(u['x_mm']) / 1e3, ek.get('nozzle_type', 'bell_80'))
    for ad, deger in sayi.items():
        if deger is not None:
            assert deger == pytest.approx(b[ad], rel=1e-3), ad


def test_ornek_sayilari():
    """Karar 1 (23 Ara 2026): bağımsız marşın sayıları, ±%0,1.

    Sayılar 47 kanallı, 3 x 2 mm'lik kanalındır. 4c9f12313'ten beri boş
    bırakılan kanalı HRMA cidar sınırına göre seçer; hız hedefi girilince
    aramaz. Aranan kanalın sayıları ``test_bagimsiz_marsla_ayni``da canlı
    kıyaslanır.

    f74339a08 (T19): marş kütle akısını motorun yayımladığı c* ile kurar
    (CEA 1792,1 m/s x 0,97 yanma verimi = 1738,3). Bağımsız marş aynı c* ile
    yeniden koşuldu: 607,81 → 609,19 K, 712,04 → 716,04 kW.

    3.1.0 (Z1, 26 Ara 2026): kurum direnci kalktı. Bağımsız marş dirençsiz
    yeniden koşuldu: 1324,79 K, 2093,80 kW, 575,14 K, 5,679 bar.
    """
    ornek = _yanit(coolant_velocity_target=40)
    mi = _girdi(ornek)
    assert (mi['channel_width'], mi['channel_height']) == pytest.approx(
        (3e-3, 2e-3), rel=1e-9)
    assert mi['motor_data']['c_star'] == pytest.approx(1792.1 * .97, rel=1e-4)
    sm = ornek['thermal_protection']['station_march']
    assert sm['peak_wall_temperature_K'] == pytest.approx(1324.79, rel=1e-3)
    assert sm['coolant_exit_temperature_K'] == pytest.approx(575.14, rel=1e-3)
    assert sm['coolant_pressure_drop_bar'] == pytest.approx(5.679, rel=1e-3)
    _, sayi = urun(_girdi(ornek))
    assert sayi['heat_kW'] == pytest.approx(2093.80, rel=1e-3)


def test_yirmi_kat_sik_agla_fark_yuzde_birin_altinda(ornek):
    mi = _girdi(ornek)
    _, sayi = urun(mi)
    md = mi['motor_data']
    z, _, zt = can(md['chamber_diameter'] / 2, mi['throat_diameter'] / 2,
                   mi['exit_diameter'] / 2, 'bell_80')
    x = np.unique(np.concatenate([
        np.linspace(-md['chamber_length'], 0, 160), np.linspace(0, zt, 240),
        np.linspace(zt, z[-1], 400)]))
    b = mars(mi, x, 'bell_80')
    for ad in ('heat_kW', 'hot_wall_K', 'coolant_exit_K', 'dp_bar'):
        assert sayi[ad] == pytest.approx(b[ad], rel=1e-2), ad


def test_guverte_ayni_marsi_kurar(ornek):
    mi = _girdi(ornek)
    r = app.test_client().post('/api/regen-cooling', json={
        'chamber_pressure': mi['chamber_pressure'] * 1e-5,
        'chamber_temperature': mi['chamber_temperature'],
        'throat_diameter': mi['throat_diameter'], 'coolant': 'rp1',
        'exit_diameter': mi['exit_diameter'],
        'wall_material': mi['wall_material'],
        'n_channels': mi['n_channels'], 'engine_march': mi})
    g = r.get_json()
    assert r.status_code == 200, g
    assert g['engine_march_comparison']['status'] == 'same_inputs'
    _, sayi = urun(mi)
    assert g['cooling']['summary']['total_heat_W'] / 1e3 == sayi['heat_kW']


def test_nozul_tipi_verilmeyen_cagri_konide_kalir():
    """Motorsuz API çağrısının sayısı değişmez; künyesi konik der."""
    from hrma.analysis.regen_cooling import RegenCooling
    ortak = dict(chamber_pressure=5e6, chamber_temperature=3300.0,
                 throat_diameter=0.06, expansion_ratio=8.0, coolant='rp1',
                 coolant_mdot=3.0, coolant_inlet_pressure=8e6, n_channels=60)
    bos = RegenCooling(**ortak).solve()
    koni = RegenCooling(motor_data={'nozzle_type': 'conical'}, **ortak).solve()
    can80 = RegenCooling(motor_data={'nozzle_type': 'bell_80'},
                         **ortak).solve()
    assert bos['nozzle_type'] == koni['nozzle_type'] == 'conical'
    assert bos['x_mm'] == pytest.approx(koni['x_mm'], rel=1e-12)
    assert can80['x_exit_mm'] < bos['x_exit_mm']
    assert 'bell_80' in can80['model_note']

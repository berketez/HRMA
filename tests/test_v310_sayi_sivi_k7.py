"""V310 / SAYI-SIVI K7 — toplu ısı zincirinin yüzeyi çizilen kontur.

3.0.7'ye kadar toplu ısı tümlevi nozulu iki düz koni sayıyordu; aynı yanıtın
çizimi, CAD'i ve kütlesi kosinüs geçişli yakınsak + boğaz yayı + çandır.
Karar K7 (22 Ara 2026) 687 → 756 kW diyordu; 756 sayısı ÇİZİLEN çanda değil
istasyon marşının 15 derecelik konisinde hesaplanmış çıktı. Çizilen konturda
doğru değer 688,8 kW'tır (kanıt: docs/scofield/raw/OH/V310/sayi-sivi/).

Bağımsız hesap (``_bagimsiz``) motorun döngüsünü çağırmaz: yayımlanan kontur
noktaları, kendi izentropik kök çözümü ve ince (4000 dilim) tümleme.
"""

import math

import numpy as np
import pytest
from scipy.optimize import brentq

from hrma.app import app

#: Paketteki sıvı örneğin girdileri (LOX/RP-1, 25 kN, 50 bar).
ORNEK = dict(
    motor_name='K7', fuel_type='rp1', oxidizer_type='lox', mixture_ratio=2,
    combustion_efficiency=97, engine_cycle='gas_generator', thrust=25000,
    chamber_pressure=50, feed_pressure=75, turbopump_efficiency=75,
    generator_gas_temp=900, turbine_inlet_pressure=150,
    turbine_expansion_ratio=4, injector_type='unlike_impinging',
    injector_elements=100, injector_pressure_drop=20,
    characteristic_length=1.2, contraction_ratio=4, chamber_wall_thickness=1,
    chamber_material='cucrzr', cooling_type='regenerative',
    nozzle_expansion_ratio=12, nozzle_type='bell_80', max_wall_temp=800,
    max_burn_duration=30, safety_factor=2.5)


def _yanit(**ek):
    r = app.test_client().post('/calculate_liquid', json=dict(ORNEK, **ek))
    assert r.status_code == 200
    return r.get_json()


@pytest.fixture(scope='module')
def can():
    return _yanit()


@pytest.fixture(scope='module')
def koni():
    return _yanit(nozzle_type='conical')


def _mach(eps, g, sesustu):
    if eps <= 1.0 + 1e-12:
        return 1.0
    f = (lambda m: (1.0 / m) * ((2.0 / (g + 1.0)) * (1.0 + (g - 1.0) / 2.0
                                                     * m * m))
         ** ((g + 1.0) / (2.0 * (g - 1.0))) - eps)
    return brentq(f, 1.0, 60.0) if sesustu else brentq(f, 1e-6, 1.0)


#: 3.1.0 (Z1): yayımlanan yük istasyon marşınındır; tasarım cidarındaki toplu
#: Bartz integrali ``*_bulk_estimate`` adıyla durur ve burada o sınanır. İki yan
#: aynı bölünmeyle kıyaslanır (kısım başına 20 dilim): kurumsuz akı boğazda daha
#: sivridir, 320 dilime göre 20 dilimin kendi kesme hatası %0,24'tür.
def _bagimsiz(d, dilim=20):
    """(nozul yükü kW, alan m²) — yayımlanan kontur üstünde."""
    cs = d['cooling_system']
    p = np.array(d['nozzle_contour']['points'])
    z_t = cs['convergent_length'] / 1e3
    z_e = float(p[-1, 0])
    g, t_c = d['gamma'], d['chamber_temperature']
    t_w, h_t = cs['wall_temperature_hot'], cs['bartz_coefficient']
    r_t = d['nozzle_angles']['throat_diameter_mm'] / 2e3
    prandtl = d['thermal_protection']['station_march']['march_inputs'][
        'motor_data']['prandtl']
    q = alan = 0.0
    for a, b, ust in ((0.0, z_t, False), (z_t, z_e, True)):
        kenar = np.linspace(a, b, dilim + 1)
        for z0, z1 in zip(kenar[:-1], kenar[1:]):
            r_o = 0.5 * sum(np.interp((z0, z1), p[:, 0], p[:, 1]))
            eps = max((r_o / r_t) ** 2, 1.0)
            t = t_c / (1.0 + (g - 1.0) / 2.0 * _mach(eps, g, ust) ** 2)
            t_aw = t + prandtl ** (1.0 / 3.0) * (t_c - t)
            z = np.linspace(z0, z1, 200)
            r = np.interp(z, p[:, 0], p[:, 1])
            da = float(np.sum(math.pi * (r[1:] + r[:-1])
                              * np.hypot(np.diff(z), np.diff(r))))
            q += h_t * eps ** -0.9 * (t_aw - t_w) * da
            alan += da
    return q / 1e3, alan


def test_toplam_yuk_cizilen_konturun_bagimsiz_tumlevi(can):
    cs = can['cooling_system']
    q, alan = _bagimsiz(can)
    assert cs['total_heat_load_bulk_estimate'] == pytest.approx(
        q + cs['chamber_heat_load_bulk_estimate'], rel=1e-3)
    assert cs['nozzle_heat_load_bulk_estimate'] == pytest.approx(q, rel=1e-3)
    assert cs['nozzle_surface_area'] == pytest.approx(alan, rel=1e-3)


def test_istasyonlar_yayimlanan_konturda(can):
    cs = can['cooling_system']
    p = np.array(can['nozzle_contour']['points'])
    r_t = can['nozzle_angles']['throat_diameter_mm'] / 2e3
    l_k, l_g = cs['convergent_length'] / 1e3, cs['divergent_length'] / 1e3
    st = [s for s in cs['nozzle_station_profile'] if s['in_heat_integral']]
    assert len(st) == 40
    for s in st:
        yarim = 0.5 / 20
        f = s['x_fraction_of_section']
        b0, boy = ((0.0, l_k) if s['section'] == 'convergent' else (l_k, l_g))
        r = 0.5 * sum(np.interp(b0 + boy * (f + i), p[:, 0], p[:, 1])
                      for i in (-yarim, yarim))
        assert s['area_ratio'] == pytest.approx(
            max((r / r_t) ** 2, 1.0), rel=1e-6)


def test_can_duz_koni_degil(can):
    """Alan düz iki koninin alanından belirgin büyük (eski model kırmızı)."""
    cs = can['cooling_system']
    r_c, r_t = cs['chamber_diameter'] / 2e3, can['nozzle_angles'][
        'throat_diameter_mm'] / 2e3
    r_e = can['nozzle_angles']['exit_diameter_mm'] / 2e3
    l_k, l_g = cs['convergent_length'] / 1e3, cs['divergent_length'] / 1e3
    duz = math.pi * ((r_c + r_t) * math.hypot(l_k, r_c - r_t)
                     + (r_t + r_e) * math.hypot(l_g, r_e - r_t))
    assert cs['nozzle_surface_area'] > 1.05 * duz
    assert 'DRAWN inner contour' in cs['nozzle_surface_area_basis']


def test_konik_nozulda_da_cizilen_kontur(koni):
    cs = koni['cooling_system']
    q, alan = _bagimsiz(koni)
    assert koni['nozzle_angles']['nozzle_type'] == 'conical'
    assert cs['nozzle_heat_load_bulk_estimate'] == pytest.approx(q, rel=1e-3)
    assert cs['nozzle_surface_area'] == pytest.approx(alan, rel=1e-3)

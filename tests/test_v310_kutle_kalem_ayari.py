"""SAYI/H1 (karar B28-3) — motor toplamı: kalemler × tek ayar, sıçramasız.

Katsayı, geçiş ve sınav burada kayıttaki motorlardan yeniden kurulur (ızgara
araması); ürünün uyum işlevleri çağrılmaz, yalnız sonucu kıyaslanır.
"""
import math

import numpy as np
import pytest

from hrma.analysis import engine_mass_model as emm
from tests.test_v310_kanal_cidar import ORNEK, _yanit

#: Girdiler yayımlanan motorun kaydıdır (engine_mass_records.json, HM-7).
HM7 = dict(fuel_type='lh2', oxidizer_type='lox', engine_cycle='gas_generator',
           mixture_ratio=5.1, chamber_pressure=36.2, nozzle_expansion_ratio=45,
           design_ambient_mode='vacuum', injector_type='coaxial',
           chamber_wall_thickness=1, combustion_efficiency=97)


def _satirlar():
    return emm.load_records()['calibration']['rows']


def _kalem(r):
    c = emm.component_estimate(
        oxidizer_pump_w=r['oxidizer_pump_w'], fuel_pump_w=r['fuel_pump_w'],
        fuel_type=r['fuel'], mass_flow_kg_s=r['mass_flow_kg_s'],
        thrust_vacuum_n=r['thrust_vacuum_n'])
    return r['drawn_thrust_chamber_kg'] + sum(
        c[k]['mass_kg'] for k in ('turbopump', 'feed_hardware', 'gimbal'))


def _w(F, a, b):
    s = min(max(math.log(F / a) / math.log(b / a), 0.0), 1.0)
    return 3 * s ** 2 - 2 * s ** 3


def _lnc(R, a, b):
    """Σ|e + w·g| en küçük; düz tabanda ortası (ağırlıklı ortanca)."""
    e = np.array([math.log(_kalem(r) / r['dry_mass_kg']) for r in R])
    w = np.array([_w(r['thrust_vacuum_n'], a, b) for r in R])
    g = np.linspace(-0.8, 0.6, 140001)
    f = np.abs(e[None, :] + g[:, None] * w[None, :]).sum(axis=1)
    en = g[f <= f.min() + 1e-9]
    return 0.5 * (en[0] + en[-1])


@pytest.fixture(scope='module')
def sinav():
    R = _satirlar()
    F = sorted(r['thrust_vacuum_n'] for r in R)
    a, b = F[0], F[1]
    hata = {}
    for r in R:
        g = _lnc([q for q in R if q['family'] != r['family']], a, b)
        hata[r['engine']] = _kalem(r) * math.exp(
            g * _w(r['thrust_vacuum_n'], a, b)) / r['dry_mass_kg'] - 1.0
    return a, b, _lnc(R, a, b), hata


def test_katsayi_ve_sinav_elle(sinav):
    a, b, g, hata = sinav
    f, loo = emm.item_factor_fit(), emm.leave_one_family_out_items()
    assert (f['blend_from_n'], f['blend_to_n']) == (a, b)
    assert f['factor'] == pytest.approx(math.exp(g), rel=1e-4)
    for r in loo['rows']:
        assert r['error'] == pytest.approx(hata[r['engine']], abs=2e-4)
    ortanca = float(np.median([abs(e) for e in hata.values()]))
    assert loo['median_abs_error'] == pytest.approx(ortanca, abs=2e-4)
    assert len(hata) == 14 and ortanca <= 0.158    # önceki bağıntı: %15,8


def test_toplam_hicbir_itkide_sicramaz(sinav):
    a, b, _g, _h = sinav
    F = np.geomspace(0.5 * a, 2.0 * b, 4000)
    m = np.array([emm.calibrated_total(181.0, f)['dry_mass_kg'] for f in F])
    assert np.max(np.abs(np.diff(m)) / m[:-1]) < 1e-3
    assert m[0] == pytest.approx(181.0)
    assert m[-1] == pytest.approx(181.0 * emm.item_factor_fit()['factor'])


def test_enjektor_plakasi_buyuk_motorda_eklenmez():
    F = 1.0e6
    assert emm.calibrated_total(500.0, F, 40.0)['dry_mass_kg'] == \
        emm.calibrated_total(500.0, F)['dry_mass_kg']
    assert emm.calibrated_total(50.0, 2.0e4, 4.0)['dry_mass_kg'] == 54.0


def test_motorda_sinirin_iki_yani():
    """62,7 kN'ın hemen altı ve üstü: iki biçim ≤ %5 farkla."""
    y = {f: _yanit(thrust=f, **HM7)['component_sizing']['engine_total']
         for f in (62600.0, 63500.0)}
    m = [k['mass_kg'] for k in y.values()]
    assert [k['method'] for k in y.values()] == ['sum_of_items',
                                                'published_engines']
    assert m[1] / m[0] == pytest.approx(1.0, abs=0.05)
    assert 100.0 < m[1] < 233.0        # yayımlanan 155 kg, +/- %50


def test_buyuk_motorda_toplam_kalem_carpi_ayar():
    y = _yanit(thrust=1.0e6, chamber_pressure=60)
    cs = y['component_sizing']
    t, i = cs['engine_total'], cs['engine_total']['items_kg']
    elle = sum(i[k] for k in ('combustion_chamber', 'nozzle_assembly',
                              'turbopump_assembly', 'feed_system',
                              'gimbal_assembly'))
    assert t['method'] == 'published_engines'
    assert t['mass_kg'] == pytest.approx(
        elle * emm.item_factor_fit()['factor'], rel=1e-9)
    assert t['mass_kg'] == cs['component_masses']['total_dry_mass']
    assert t['relation_check']['status'] == 'ok'
    assert ORNEK['thrust'] == 25000

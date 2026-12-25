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


def _yayin(F):
    """HM-7'nin yayımlanan girdileri (engine_mass_records.json), itkisi F."""
    from hrma.app import app
    r = app.test_client().post('/calculate_liquid', json=dict(
        fuel_type='lh2', oxidizer_type='lox', engine_cycle='gas_generator',
        mixture_ratio=5.1, chamber_pressure=36.2, nozzle_expansion_ratio=45,
        design_ambient_mode='vacuum', thrust=F))
    assert r.status_code == 200
    return r.get_json()['component_sizing']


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
    return min(max(math.log(F / a) / math.log(b / a), 0.0), 1.0)


def _gecis(R):
    """Geçişin uçları elle: S5.92 ile en küçük kalibrasyon motoru arasında
    ln(toplam/yayımlanan) ln F'de doğrusal; alt uç onun sıfırı (np.interp)."""
    k = emm.load_records()['small_engine_check']
    r = min(R, key=lambda q: q['thrust_vacuum_n'])
    e = [math.log((k['measured']['items_kg'] + k['measured']['head_end_kg'])
                  / k['dry_mass_kg']),
         math.log((_kalem(r) + r['head_end_kg']) / r['dry_mass_kg'])]
    assert e[0] < 0.0 < e[1]        # küçükte hafif, 62,7 kN'da ağır
    x = [math.log(k['thrust_vacuum_n']), math.log(r['thrust_vacuum_n'])]
    return math.exp(float(np.interp(0.0, e, x))), r['thrust_vacuum_n']


def _lnc(R):
    """Σ|e + g| en küçük; düz tabanda ortası (w = 1: hepsi tam ayarda)."""
    e = np.array([math.log(_kalem(r) / r['dry_mass_kg']) for r in R])
    g = np.linspace(-0.8, 0.6, 140001)
    f = np.abs(e[None, :] + g[:, None]).sum(axis=1)
    en = g[f <= f.min() + 1e-9]
    return 0.5 * (en[0] + en[-1])


@pytest.fixture(scope='module')
def sinav():
    R = _satirlar()
    a, b = _gecis(R)
    assert all(_w(r['thrust_vacuum_n'], a, b) == 1.0 for r in R)
    hata = {}
    for r in R:
        g = _lnc([q for q in R if q['family'] != r['family']])
        hata[r['engine']] = _kalem(r) * math.exp(g) / r['dry_mass_kg'] - 1.0
    return a, b, _lnc(R), hata


def test_katsayi_ve_sinav_elle(sinav):
    a, b, g, hata = sinav
    f, loo = emm.item_factor_fit(), emm.leave_one_family_out_items()
    assert (f['blend_from_n'], f['blend_to_n']) == pytest.approx((a, b))
    assert f['factor'] == pytest.approx(math.exp(g), rel=1e-4)
    for r in loo['rows']:
        assert r['error'] == pytest.approx(hata[r['engine']], abs=2e-4)
    ortanca = float(np.median([abs(e) for e in hata.values()]))
    assert loo['median_abs_error'] == pytest.approx(ortanca, abs=2e-4)
    assert len(hata) == 14 and ortanca <= 0.147    # Y7 ölçütü (önce: %14,7)
    assert abs(hata['HM-7']) <= 0.20


def test_toplam_hicbir_itkide_sicramaz(sinav):
    a, b, _g, _h = sinav
    F = np.geomspace(0.5 * a, 2.0 * b, 4000)
    m = np.array([emm.calibrated_total(181.0, f)['dry_mass_kg'] for f in F])
    assert np.max(np.abs(np.diff(m)) / m[:-1]) < 1e-3
    assert m[0] == pytest.approx(181.0)
    assert m[-1] == pytest.approx(181.0 * emm.item_factor_fit()['factor'])


def test_bas_taraf_buyuk_motorda_eklenmez():
    F = 1.0e6
    assert emm.calibrated_total(500.0, F, 40.0)['dry_mass_kg'] == \
        emm.calibrated_total(500.0, F)['dry_mass_kg']
    assert emm.calibrated_total(50.0, 2.0e4, 4.0)['dry_mass_kg'] == 54.0


def test_motorda_sinirin_iki_yani():
    """Geçişin iki ucunun hemen altı ve üstü: iki biçim ≤ %5 farkla."""
    f = emm.item_factor_fit()
    for uc in (f['blend_from_n'], f['blend_to_n']):
        y = [_yayin(F)['engine_total'] for F in (0.995 * uc, 1.005 * uc)]
        assert y[1]['mass_kg'] / y[0]['mass_kg'] == pytest.approx(1.0, abs=0.05)
        assert y[1]['method'] == 'published_engines'
        assert (y[0]['method'] == 'sum_of_items') is (uc == f['blend_from_n'])
    assert 124.0 < y[1]['mass_kg'] < 186.0       # yayımlanan 155 kg, +/- %20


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

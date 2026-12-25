"""Y7 — baş taraf motor kütlesinde: geçiş bandı, çift sayım, alt sınır.

Beklentiler kayıttan ve yanıtın kalemlerinden elle kurulur; ürünün toplam
işlevi yalnız karşılaştırılır. HM-7'nin girdileri yayımlanan değerlerdir.
"""
import contextlib
import io
import json
import math
from pathlib import Path

import numpy as np
import pytest

from hrma.analysis import engine_mass_model as emm

HM7 = dict(fuel_type='lh2', oxidizer_type='lox', mixture_ratio=5.1, engine_cycle='gas_generator', chamber_pressure=36.2,
           nozzle_expansion_ratio=45, design_ambient_mode='vacuum')
RP1 = dict(fuel_type='rp1', oxidizer_type='lox', mixture_ratio=2.3, engine_cycle='gas_generator', chamber_pressure=70,
           nozzle_expansion_ratio=40, design_ambient_mode='vacuum')
BES = ('combustion_chamber', 'nozzle_assembly', 'turbopump_assembly', 'feed_system', 'gimbal_assembly')


def hesap(govde, **ek):
    from hrma.app import app
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=dict(govde, **ek), headers={'X-Requested-With': 'test'})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()['component_sizing']


@pytest.fixture(scope='module')
def bant():
    """Geçişin altında, içinde ve üstünde aynı motor."""
    return {F: hesap(HM7, thrust=F) for F in (30000.0, 45000.0, 64000.0)}


def _agirlik(F):
    """w elle: iki yayımlanmış motorda ln(toplam/yayımlanan), ln F'de doğrusal; sıfırı alt uç."""
    d = emm.load_records()
    k = d['small_engine_check']
    r = min(d['calibration']['rows'], key=lambda q: q['thrust_vacuum_n'])
    c = emm.component_estimate(oxidizer_pump_w=r['oxidizer_pump_w'], fuel_pump_w=r['fuel_pump_w'], fuel_type=r['fuel'],
                               mass_flow_kg_s=r['mass_flow_kg_s'], thrust_vacuum_n=r['thrust_vacuum_n'])
    top = r['drawn_thrust_chamber_kg'] + r['head_end_kg'] + sum(c[a]['mass_kg'] for a in ('turbopump', 'feed_hardware', 'gimbal'))
    e1 = math.log((k['measured']['items_kg'] + k['measured']['head_end_kg']) / k['dry_mass_kg'])
    e2 = math.log(top / r['dry_mass_kg'])
    assert e1 < 0.0 < e2
    x1, x2 = math.log(k['thrust_vacuum_n']), math.log(r['thrust_vacuum_n'])
    x0 = x1 - e1 * (x2 - x1) / (e2 - e1)
    return min(max((math.log(F) - x0) / (x2 - x0), 0.0), 1.0)


def test_gecisteki_toplam_elle(bant):
    """M = c^w·Σkalem + (1 − w)·baş taraf; c bütün motorların ortancası (w = 1)."""
    R = emm.load_records()['calibration']['rows']
    c = math.exp(-float(np.median([math.log(emm._row_items_kg(r) / r['dry_mass_kg']) for r in R])))
    for F, cs in bant.items():
        t, w = cs['engine_total'], _agirlik(F)
        k = t['items_kg']
        bas = (k.get('injector_assembly') or 0.0) + (k.get('head_end_assembly') or 0.0)
        elle = c ** w * sum(k[a] for a in BES) + (1.0 - w) * bas
        assert t['mass_kg'] == pytest.approx(elle, rel=1e-6) == cs['component_masses']['total_dry_mass'], F
        assert (bas > 0.0) is (w < 1.0)
        if 0.0 < w < 1.0:
            assert cs['head_end_drawn']['share_in_total'] == pytest.approx(1.0 - w, rel=1e-6)
            m = cs['component_masses']
            assert m['chamber_and_hardware'] == pytest.approx(elle - k['turbopump_assembly'], rel=1e-6)
            assert m['injector_assembly'] is None and m['head_end_assembly'] is None      # payı toplamın içinde
    assert [_agirlik(F) for F in bant][::2] == [0.0, 1.0] and 0.3 < _agirlik(45000.0) < 0.7


def test_itki_artinca_motor_hafiflemez(bant):
    m = [cs['engine_total']['mass_kg'] for cs in bant.values()]
    assert m[0] < m[1] < m[2]
    # Model tek başına: kalemler F^0,8, baş taraf kalemlerin %27'si (S5.92 %22, HM-7 %20 ölçüldü).
    F = np.geomspace(1.5e4, 2.5e5, 6000)
    y = np.array([emm.calibrated_total(50.0 * (f / 2e4) ** 0.8, f, 13.5 * (f / 2e4) ** 0.8)['dry_mass_kg'] for f in F])
    adim = np.diff(y) / y[:-1]
    assert adim.min() > 0.0 and adim.max() < 1e-3


def test_tam_ayarda_bas_taraf_iki_kez_sayilmaz():
    ust = emm.item_factor_fit()['blend_to_n']
    assert ust == min(r['thrust_vacuum_n'] for r in emm.load_records()['calibration']['rows'])
    for F in (ust, 2e5, 1e6):
        assert emm.calibrated_total(500.0, F, 200.0) == emm.calibrated_total(500.0, F)
    assert emm.calibrated_total(50.0, 2e4, 10.0)['dry_mass_kg'] == 60.0


def test_montaj_kurulamazsa_toplam_alt_sinirdir(bant, monkeypatch):
    """Baş taraf 0 kg diye girmez: toplam kalemlerde kalır ve neden yazılır."""
    from hrma.export import assembly_full

    def kur(*_a, **_k):
        raise ValueError('deneme: montaj yok')
    monkeypatch.setattr(assembly_full, 'size_full_motor', kur)
    cs = hesap(HM7, thrust=30000.0)
    k = cs['engine_total']['items_kg']
    assert cs['engine_total']['mass_kg'] == pytest.approx(sum(k[a] for a in BES), rel=1e-9)
    assert cs['engine_total']['mass_kg'] < bant[30000.0]['engine_total']['mass_kg']
    assert cs['dry_mass_lower_bound']['parts'] == ['head_end']
    assert 'deneme: montaj yok' in cs['dry_mass_lower_bound']['reason']
    assert cs['head_end_drawn']['in_total_dry_mass'] is False
    # Montaj kurulan motorda neden bu değildir (hidrojende ~22 kN üstünde plaka
    # içi yakıt galerisi çizilemez; o da adıyla yazılır).
    assert 'deneme' not in json.dumps(bant[30000.0]['dry_mass_lower_bound'])


def test_cizilemeyen_kubbe_adiyla_soylenir():
    """15 kN'da kubbe boyutlandırılamıyor: çizilen parçalar sayılır, toplam yine alt sınırdır."""
    cs = hesap(RP1, thrust=15000.0)
    h = cs['head_end_drawn']
    assert h['in_total_dry_mass'] is True and h['mass_kg'] > 0.0
    assert 'L02' in {q['id'] for q in h['missing']} and all(q['reason'] for q in h['missing'])
    assert cs['dry_mass_lower_bound']['parts'] == ['head_end_part']
    assert 'L02' in cs['dry_mass_lower_bound']['reason']


@pytest.mark.parametrize('ek,oda', [
    (dict(engine_cycle='pressure_fed', chamber_pressure=15, feed_pressure=36), 1), (dict(chamber_count=2), 2)],
    ids=['basincli', 'iki_odali'])
def test_ayarsiz_motorda_bas_taraf_tam_kalem(ek, oda):
    cs = hesap(RP1, thrust=50000.0 * oda / 2, **ek)
    m, h = cs['component_masses'], cs['head_end_drawn']
    assert m['total_dry_mass'] == pytest.approx(sum(v for a, v in m.items() if a != 'total_dry_mass' and v), rel=1e-9)
    assert h['share_in_total'] == 1.0
    assert h['mass_kg'] == pytest.approx(oda * sum(p['mass_kg'] for p in h['parts']), rel=1e-9)
    assert (m['injector_assembly'] or 0.0) + m['head_end_assembly'] == pytest.approx(h['mass_kg'], rel=1e-9)


def test_tasarim_aramasi_plakayi_iki_kez_saymaz():
    """Çizilen aday: plaka motorun kaleminde; motorun kütlesi açılan motorunkiyle aynı."""
    from hrma.design_space.candidates import metrics_of, run_engine
    kok = Path(__file__).resolve().parents[1]
    istek = json.loads((kok / 'hrma/olcum/govdeler.json').read_text('utf-8'))['liquid']      # örnek sıvı, 25 kN
    with contextlib.redirect_stdout(io.StringIO()):
        r = run_engine('liquid', istek, advice=False, drawn=True)
        m, _v = metrics_of('liquid', r)
    k = {q['key']: q['mass_kg'] for q in m['mass_items']}
    cm = r['component_sizing']['component_masses']
    assert cm['injector_assembly'] > 0.0 and cm['head_end_assembly'] > 0.0
    assert 'injector_plate' not in k
    assert k['engine_dry'] == pytest.approx(cm['total_dry_mass'], rel=1e-9)

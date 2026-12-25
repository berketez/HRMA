"""SAYI/H1 (karar G2-2) — ceketten geçen yakıt, ön yanıcının kolu ayrıldıktan sonrakidir.

Oksijence zengin ön yanıcı yakıtını pompa çıkışından alır; o yakıt ceketten
geçmez. Çevrim şemasının ceket kenarı ile soğutma hesabının debisi aynı olmalı.
"""
import pytest

from hrma.analysis.cycle_graph import build_cycle_graph
from tests.test_v310_kanal_cidar import _yanit

KADEMELI = dict(engine_cycle='staged_combustion', thrust=300000,
                chamber_pressure=130, nozzle_expansion_ratio=20,
                injector_type='coaxial', mixture_ratio=2.3,
                chamber_wall_thickness=1.0)


def _ceket_kenari(d):
    k = [e for e in build_cycle_graph(d)['edges']
         if e['to'] == 'regen_jacket' and e['phase'] == 'liquid']
    assert len(k) == 1
    return k[0]['quantities']['mass_flow']['value']


@pytest.mark.parametrize('tip', ['ox_rich', 'fuel_rich'])
def test_ceket_debisi_semadakiyle_ayni(tip):
    d = _yanit(preburner_type=tip, **KADEMELI)
    m = d['cooling_system']['coolant_flow_rate']
    assert m == pytest.approx(_ceket_kenari(d), rel=1e-6)
    if tip == 'ox_rich':
        on = d['detailed_feed_system']['engine_cycle_solution']['preburners']
        kol = sum(p['mdot_fuel_kg_s'] for p in on)
        assert kol > 0.0
        assert m + kol == pytest.approx(d['fuel_flow'], rel=1e-6)
        assert 'upstream of the jacket' in d['cooling_system'][
            'coolant_flow_rate_basis']
    else:
        assert m == pytest.approx(d['fuel_flow'], rel=1e-6)

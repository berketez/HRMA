"""ÖH V308 PARÇA-MONTAJ — ürünün gerçek planı uçtan uca (üç motor tipi).

Gövdeler FORM yolundan (``test_cad_plan_v2`` deseni). Beklenti çözücünün
yayımladığı itici kütlesi ve planın kendi etiketleridir; montaj modülünün
çıktısı beklenti olarak yazılmaz. ``docs/`` kanıtını OKUMAZ.
"""

import pytest

from hrma.export import assembly_model as am


@pytest.fixture(scope='module')
def yanitlar():
    from tests.test_cad_plan_v2 import _Yanitlar
    return _Yanitlar()


def _plan(yanitlar, tip):
    from tests.test_cad_plan_v2 import _plan as plan
    return plan(yanitlar, tip)


def _etiket_ciftleri(plan):
    return {frozenset((p['id'], e[len('MATING_'):])) for p in plan['parts']
            for e in p['face_tags'] if e.startswith('MATING_')}


@pytest.mark.parametrize('tip', ['solid', 'hybrid', 'liquid'])
def test_gercek_plan_montaji(yanitlar, tip):
    plan = _plan(yanitlar, tip)
    y = yanitlar[tip]
    sonuc = y['motor'] if tip == 'hybrid' else y
    a = am.build_assembly(plan, motor_data=sonuc)
    m = a['mates']
    # Her MATING etiketi bir eşleşmedir; eşleşme sayısı etiket çiftidir.
    assert {frozenset((x['a'], x['b'])) for x in m['mates']} == \
        _etiket_ciftleri(plan)
    assert m['tag_issues'] == []
    assert all(x['in_contact'] for x in m['mates'])
    assert a['interference']['ok']
    s = a['sequence']
    assert s['ok']
    assert sorted(h['part'] for d in s['steps'] for h in d['moves']) == \
        sorted(p['id'] for p in plan['parts'])
    b = a['bom']
    assert b['solid_count'] == len(plan['parts'])
    assert [e['id'] for e in b['missing']] == \
        [n['id'] for n in plan['not_modelled']]
    assert all(e['reason_code'] for e in b['missing'])


@pytest.mark.parametrize('tip, alan, parca', [
    ('solid', 'propellant_mass', 'S05'),
    ('hybrid', 'fuel_mass_loaded', 'H07')])
def test_itici_kutlesi_cozucuyle_ayni(yanitlar, tip, alan, parca):
    y = yanitlar[tip]
    sonuc = y['motor'] if tip == 'hybrid' else y
    k = am.build_assembly(_plan(yanitlar, tip), motor_data=sonuc)['mass']
    cad = sum(v['mass_kg'] for p, v in k['parts'].items()
              if p.split('-')[0] == parca)
    assert cad == pytest.approx(sonuc[alan], rel=1e-6)
    assert k['loaded']['mass_kg'] - k['empty']['mass_kg'] == \
        pytest.approx(sonuc[alan], rel=1e-6)

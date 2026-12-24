# tests/chemistry/test_mechanism_files.py — mekanizma JSON'u ve okuyucu (derleme istemez).
"""Kaynak ve lisans alanları, dağıtım dosyasıyla sayı eşitliği, bozuk dosya reddi."""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

from hrma.chemistry import (MechanismFileError, available_mechanisms, load_mechanism,
                            native_mechanism)

EXPECTED = {'cea_chon_nasa9': (36, 0), 'ch4o2_gri30': (36, 219), 'h2o2_gri30': (10, 29),
            'n2o_c2h4_gri30': (53, 325), 'n2o_c4h6_cr201543': (20, 77), 'rp1_wang2001': (10, 14),
            'ch4o2_skeletal17': (17, 68), 'n2o_c2h4_skeletal21': (21, 56)}


def test_available_mechanisms_and_sizes():
    assert available_mechanisms() == sorted(EXPECTED)
    for name, size in EXPECTED.items():
        d = load_mechanism(name)
        assert (len(d['species']), len(d['reactions'])) == size
        assert d['license'].strip() and d['description'].strip()


def test_every_row_has_a_source_and_reactions_balance():
    for name in available_mechanisms():
        d = load_mechanism(name)
        comp = {s['name']: s['composition'] for s in d['species']}
        for r in d['reactions']:
            assert r['source'] in d['sources'] and r['source_id']
            for e in (x['symbol'] for x in d['elements']):
                left = sum(n * comp[s].get(e, 0) for s, n in r['reactants'].items())
                right = sum(n * comp[s].get(e, 0) for s, n in r['products'].items())
                assert left == pytest.approx(right, abs=1e-12), r['equation']


def test_gri_numbers_equal_distribution_file():
    """JSON ⟷ Cantera'nın okuduğu gri30_highT.yaml (üreteçten bağımsız ayrıştırıcı)."""
    ct = pytest.importorskip('cantera')
    gas = ct.Solution('gri30_highT.yaml')
    d = load_mechanism('n2o_c2h4_gri30')
    assert len(d['reactions']) == gas.n_reactions
    for r, q in zip(d['reactions'], gas.reactions()):
        # Cantera 'H + 2 O2 <=> HO2 + O2' gibi satırda ortak O2'yi üçüncü cisim sayıp ayırır.
        collider = q.third_body.name if q.reaction_type.startswith('three-body') else None
        extra = {} if collider in (None, 'M') else {collider: 1.0}
        for ours, theirs in ((r['reactants'], q.reactants), (r['products'], q.products)):
            full = dict(theirs)
            for s, v in extra.items():
                full[s] = full.get(s, 0.0) + v
            assert ours == full, r['equation']
        assert r['reversible'] == q.reversible
        rate = q.rate
        n = sum(r['reactants'].values()) + (r['type'] == 'three_body')
        high = rate.high_rate if r['type'] == 'falloff' else rate
        assert high.pre_exponential_factor == pytest.approx(r['rate']['A'] * 1e-3 ** (n - 1), rel=1e-12)
        assert high.temperature_exponent == r['rate']['b']
        assert high.activation_energy == pytest.approx(r['rate']['Ea'] * 4184.0, rel=1e-12)
        if r['type'] == 'falloff':
            assert rate.low_rate.pre_exponential_factor == pytest.approx(
                r['low']['A'] * 1e-3 ** n, rel=1e-12)
            assert rate.low_rate.activation_energy == pytest.approx(r['low']['Ea'] * 4184.0, rel=1e-12)
            assert list(rate.falloff_coeffs) == pytest.approx(r.get('troe', []), rel=1e-15)
        if r['type'] != 'elementary':
            assert dict(q.third_body.efficiencies) == pytest.approx(r.get('efficiencies', {}))


def test_skeletal_mechanisms_are_exact_subsets():
    """Hız sabiti ve ısıl veri değiştirilmedi: her satır tam mekanizmadakinin aynısı."""
    for name, full in (('ch4o2_skeletal17', 'ch4o2_gri30'), ('n2o_c2h4_skeletal21', 'n2o_c2h4_gri30')):
        small, big = load_mechanism(name), load_mechanism(full)
        species = {s['name']: s for s in big['species']}
        assert all(species[s['name']] == s for s in small['species'])
        keep = {s['name'] for s in small['species']}
        rows = {r['source_id']: r for r in big['reactions']}
        for r in small['reactions']:
            q = dict(rows[r['source_id']])
            if 'efficiencies' in q:
                q['efficiencies'] = {s: v for s, v in q['efficiencies'].items() if s in keep}
            assert r == q
        assert small['reference_pressure_Pa'] == big['reference_pressure_Pa']


def test_wang_c12h24_transcription_is_consistent():
    """Tablo 2 elle aktarıldı: 1000 K'de iki kol birleşmeli, 298 K'de ΔHf = −92,2 kcal/mol
    (Tablo 1) çıkmalı; tek basamak hatası bunları bozar."""
    s = next(x for x in load_mechanism('rp1_wang2001')['species'] if x['name'] == 'C12H24')
    lo, hi = s['thermo']['coefficients']

    def props(a, T):
        cp = sum(a[i] * T**i for i in range(5))
        h = sum(a[i] * T**(i + 1) / (i + 1) for i in range(5)) + a[5]
        import math
        return cp, h, a[0] * math.log(T) + sum(a[i] * T**i / i for i in range(1, 5)) + a[6]
    for x, y in zip(props(lo, 1000.0), props(hi, 1000.0)):
        assert x == pytest.approx(y, rel=2e-3)
    assert props(lo, 298.15)[1] * 1.98720425864 / 1e3 == pytest.approx(-92.2, abs=0.1)


@pytest.mark.parametrize('edit', [
    lambda d: d.update(format='x'), lambda d: d.pop('license'),
    lambda d: d['reactions'][0].update(source='yok'), lambda d: d['species'][0]['thermo'].pop('source'),
    lambda d: d['units'].update(activation='kJ/mol'), lambda d: d['reactions'][0]['products'].update(XX=1),
    lambda d: d['species'][0]['thermo']['coefficients'][0].pop(), lambda d: d['reactions'][0].update(yeni=1),
    lambda d: d['species'].append(d['species'][0]),
    lambda d: d['species'][0]['thermo'].update(extended_lower_K=900.0),
])
def test_broken_file_is_rejected(edit):
    d = copy.deepcopy(load_mechanism('h2o2_gri30'))
    edit(d)
    with pytest.raises(MechanismFileError):
        native_mechanism(d)


def test_missing_and_malformed_file(tmp_path):
    with pytest.raises(MechanismFileError):
        load_mechanism('yok_boyle_bir_mekanizma')
    p = pathlib.Path(tmp_path) / 'bozuk.json'
    p.write_text(json.dumps({'format': 'hrma-kimya-1'})[:-3], encoding='utf-8')
    with pytest.raises(MechanismFileError):
        load_mechanism(p)


def test_package_does_not_import_cantera_or_rocketcea():
    root = pathlib.Path(__file__).resolve().parents[2] / 'hrma' / 'chemistry'
    for f in root.glob('*.py'):
        text = f.read_text(encoding='utf-8')
        assert 'import cantera' not in text and 'import rocketcea' not in text

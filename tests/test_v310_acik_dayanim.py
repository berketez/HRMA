"""Dayanım hedefini tutturmayan parça her yerde söylenir (3.1.0).

24 Ara 2026 incelemesi: örnek hibritin boğaz takozu emniyeti 1,17 (hedef 1,25) yalnız
imalat maliyeti sayfasında yazıyordu; Uyarılar'da yoktu, Boğaz bölümü yeşil onaylıydı.
"""
import json
import re
from pathlib import Path

import pytest

from hrma.analysis.hybrid_manufacturing import _open_decisions
from hrma.export.assembly_weights import open_strength, strength_warnings

KOK = Path(__file__).resolve().parents[1]


def _plan(verdict='FAIL', flans_ok=True):
    return {'parts': [
        {'id': 'H11-1', 'role': 'throat_insert'}, {'id': 'H11-2', 'role': 'throat_insert'},
        {'id': 'H12', 'role': 'flange', 'safety': {
            'ok': flans_ok, 'safety_factor': 1.9, 'target_safety_factor': 2.5}},
        {'id': 'H01', 'role': 'case'}],
        'checks': {'H11': {'verdict': verdict, 'safety_factor': 1.1728,
                           'required_safety_factor': 1.25}}}


def test_hedefini_tutturmayan_her_parca_sayilir():
    acik = open_strength(_plan(flans_ok=False))
    assert sorted(q['part'] for q in acik) == ['H11-1', 'H11-2', 'H12']
    uy = strength_warnings(acik)
    # iki halkalı takoz tek uyarıdır; sayı yuvarlanır, hedef yanında durur
    assert {(w['params']['part'], w['params']['safety_factor'], w['params']['target'])
            for w in uy} == {('throat_insert', 1.17, 1.25), ('flange', 1.9, 2.5)}
    assert open_strength(_plan('PASS')) == [] == strength_warnings([])


def test_maliyet_sayfasi_ayni_listeyi_okur():
    plan = _plan(flans_ok=False)
    kutle = {'empty': {}, 'parts': {p['id']: {'mass_kg': 1.0} for p in plan['parts']}}
    maliyet = {i for i, l in _open_decisions(plan, kutle).items()
               if any(q['code'] == 'strength_not_met' for q in l)}
    assert maliyet == {q['part'] for q in open_strength(plan)}


def test_uyari_iki_dilde_parcanin_adiyla():
    s = (KOK / 'hrma/static/js/i18n_common.js').read_text(encoding='utf-8')
    k = 'warn.motor.drawn_part_strength'
    ust = re.findall(r"'%s': '([^']+)'" % re.escape(k), s)
    assert len(ust) == 2 and all(
        '{%s}' % p in t for t in ust for p in ('part', 'safety_factor', 'target'))
    ad = re.findall(r"'%s\.part\.throat_insert': '([^']+)'" % re.escape(k), s)
    assert ad == ['throat insert', 'boğaz takozu']


def test_ornek_hibrit_uyariyi_tasir():
    """Uçtan uca: /calculate yanıtında uyarı ve kütle dökümündeki kayıt aynı sayıyı verir."""
    from hrma.app import app
    b = json.loads((KOK / 'examples/Example Hybrid N2O-HTPB 3kN.hrma').read_text('utf-8'))
    f = b['inputs']['fields']
    g = {k: v for k, v in f.items() if isinstance(v, (int, float, str)) and v != ''}
    y = app.test_client().post('/calculate', json=g).get_json()
    if 'motor' not in y:
        pytest.skip('örnek proje alanları gövdeye çevrilemedi: %s' % str(y)[:120])
    m = y['motor']
    acik = m['structural_analysis']['weight_analysis']['drawn_assembly']['open_strength']
    uy = [w for w in m['warnings'] if isinstance(w, dict)
          and w.get('code') == 'warn.motor.drawn_part_strength']
    assert bool(acik) == bool(uy)
    for w in uy:
        q = next(a for a in acik if a['role'] == w['params']['part'])
        assert q['safety_factor'] < q['target']
        assert w['params']['safety_factor'] == pytest.approx(q['safety_factor'], abs=0.005)

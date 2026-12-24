"""B29 adım 2: bombeli kapak imalat asgarisinde, cıvata girilince düz kapak,
kavşak gerilmesi ikincil sınırla. Ölçütler: OLCUT.md K1–K3."""
import json
import math
import os

import pytest

from hrma.analysis import closure_junction as cj

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P, D, SY, SU, NU = 4.0, 85.0, 250.0, 400.0, 0.29   # örnek katı (karbon çeliği)


@pytest.fixture(scope='module')
def yanit():
    from hrma.app import app
    with open(os.path.join(KOK, 'hrma', 'olcum', 'govdeler.json'),
              encoding='utf-8') as f:
        govde = json.load(f)['solid']
    c = app.test_client()

    def al(**ek):
        r = c.post('/calculate_solid', json=dict(govde, **ek))
        assert r.status_code == 200, r.get_json()
        return r.get_json()
    return {'oneri': al(), 'civata': al(closure_bolt_count=16),
            'az': al(closure_bolt_count=4), 'istek': al(
                closure_bolt_count=16, closure_type='dished')}


def kapak(y):
    return y['structural_analysis']['end_cap_analysis']


def test_k1_imalat_asgarisi(yanit):
    e = kapak(yanit['oneri'])
    assert e['closure_type'] == 'dished'
    assert e['closure_thickness_mm'] == 2.0
    assert e['closure_required_thickness_mm'] == pytest.approx(
        P * D / (2 * 100.0 - 0.2 * P), rel=1e-3)            # UG-32(d) elle
    assert e['closure_thickness_governed_by'] == 'manufacturing_minimum'
    # Emniyet çizilen ettendir: σ = P(D/t + 0,2)/2.
    s = P * (D / 2.0 + 0.2) / 2
    assert e['head_stress'] == pytest.approx(s, rel=1e-3)
    assert e['head_safety_factor'] == pytest.approx(SY / s, rel=1e-3)
    assert '1.71 mm' in e['closure_basis'] and '2 mm' in e['closure_basis']


def test_k2_civata_sayisi_duz_kapak(yanit):
    e = kapak(yanit['civata'])
    assert (e['closure_type'], e['closure_type_source']) == (
        'flat', 'bolt_count_given')
    # Çizilen kapak cıvata momentiyle kalınlaşır (UG-34, elle ≤ adım 0,5 mm).
    assert e['closure_thickness_governed_by'] == 'bolt_moment'
    assert e['closure_thickness_mm'] > e['closure_required_thickness_mm']
    assert e['closure_bolts'].startswith('16 x M8')
    assert e['closure_joint_ok'] is True
    assert e['head_safety_factor'] >= 2.5
    d = yanit['civata']['design_summary']['masses']['inert_breakdown']
    assert e['closure_mass_kg'] == pytest.approx(d['closure_kg'], rel=1e-9)
    # Yetmeyen cıvata söylenir.
    assert kapak(yanit['az'])['closure_joint_ok'] is False
    # Kullanıcı bombeliyi açıkça isterse istek geçer.
    assert kapak(yanit['istek'])['closure_type'] == 'dished'


@pytest.mark.parametrize('ad', ['oneri', 'civata', 'az'])
def test_k2_montaj_cakismasiz(yanit, ad):
    from hrma.export.assembly_full import build_full_assembly
    plan, m = build_full_assembly(yanit[ad], 'solid')
    assert m['ok'] is True and m['feature_issues'] == []
    k = next(p for p in plan['parts'] if p['id'] == 'S02')
    assert k['dims']['thickness_mm']['value'] == pytest.approx(
        kapak(yanit[ad])['closure_thickness_mm'], rel=1e-9)
    if ad != 'oneri':
        assert {'S14-fwd', 'S14-fwd-nuts', 'S01-fwd', 'S13-1'} <= {
            p['id'] for p in plan['parts']}


def test_k3_kavsak_kapali_form():
    """Eşit kalınlık, ince kabuk: Q₀ = p/(2β) çözümünün elle değerleri."""
    p, a, t, nu = 1.0, 5000.0, 5.0, 0.3
    g = cj.head_junction_stress(p, a, t, t, nu)
    R = a + t / 2
    beta = (3 * (1 - nu ** 2)) ** 0.25 / math.sqrt(R * t)
    # Kesme p/(2β): kasada en büyük moment e^{-π/4} sin(π/4) Q₀/β.
    M = math.exp(-math.pi / 4) * math.sin(math.pi / 4) * p / (2 * beta ** 2)
    assert g['bending_mpa'] == pytest.approx(6 * M / t ** 2, rel=0.35)
    # Yarım küre (a/b = 1): kesme dörtte bir (Timoshenko p/8β).
    k = cj.head_junction_stress(p, a, t, t, nu, axis_ratio=1.0)
    pr = p * a / t
    assert k['surface_mpa'] / pr < 1.10 < g['surface_mpa'] / pr


@pytest.mark.parametrize('t,fe', [(1.7068, 139.458), (2.0, 124.874)])
def test_k3_sonlu_elemandan_buyuk_en_cok_yuzde_10(t, fe):
    """CalculiX CAX8 (ürünün FEA'sı değil): sapma güvenli yanda, ≤ %10."""
    g = cj.head_junction_stress(P, D / 2, t, 2.0, NU)['surface_mpa']
    assert 1.0 <= g / fe <= 1.10


def test_k3_sinir_ikincil(yanit):
    j = kapak(yanit['oneri'])['closure_junction']
    s = min(SU / 3.0, SY / 1.5)
    assert j['allowable_s_mpa'] == pytest.approx(s, rel=0.05)
    assert j['secondary_limit_mpa'] == pytest.approx(3 * j['allowable_s_mpa'])
    assert j['local_membrane_limit_mpa'] == pytest.approx(
        1.5 * j['allowable_s_mpa'])
    assert j['ok'] is True and 'secondary' in j['stress_class']
    # Aşırı ince birleşim sınırı aşar ve bunu söyler.
    assert cj.junction_verdict(20.0, 42.5, 2.0, 2.0, NU, SY, SU)['ok'] is False
    assert 'closure_junction' not in kapak(yanit['civata'])

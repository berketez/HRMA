"""V310 / A8 — astar çevrim ömrü hükmü (``hrma.analysis.liner_life``)."""

import copy
import json
import math
import os

import pytest

from hrma.analysis import liner_life as L

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_kayitlar_kaynakli_ve_gecerli():
    d = L.load_records()
    for k, a in d['alloys'].items():
        assert len(a['fatigue_rows']) >= 4, k
        for r in a['fatigue_rows']:
            assert d['sources'][r['source']]['id']
        for v in a['plastic'].values():
            assert v['source']
        assert a['fatigue_status'] in ('direct', 'analog_only')
    assert d['alloys']['cucrzr']['fatigue_status'] == 'analog_only'
    assert 'KAYNAK DOĞRULANMADI' in d['sources']['HANDBOOK-CU']['id']


def test_yorulma_uydurmasi_bagimsiz_ozet_tabloyla_uyusur():
    """CR-121259 özet tablosu (ayrı rapor): OFHC tavlı %1,39 → 300 çevrim;
    Cr-Cu %1,64 → 300 ve %0,93 → 3000 (538 C). Satırlar CR-134908'den."""
    a = L.load_records()['alloys']
    f = L.fatigue_fit(a['ofhc']['fatigue_rows'])
    assert abs(L.life_cycles(f, 0.0139) / 300 - 1) < 0.10
    cr = [r for r in a['cucrzr']['fatigue_rows']
          if r['specimen'].startswith('R-4')]
    g = L.fatigue_fit(cr)
    assert abs(L.life_cycles(g, 0.0164) / 300 - 1) < 0.15
    assert abs(L.life_cycles(g, 0.0093) / 3000 - 1) < 0.20


def test_sacilim_tabani_ve_bant_yonu():
    f = L.fatigue_fit(L.load_records()['alloys']['ofhc']['fatigue_rows'])
    assert f['sigma_ln_tests'] < L.SIGMA_LN_MIN == f['sigma_ln']
    assert L.life_cycles(f, 0.01, -2) < L.life_cycles(f, 0.01) \
        < L.life_cycles(f, 0.01, 2)
    assert L.life_cycles(f, 0.02) < L.life_cycles(f, 0.01)


def test_az_deneyle_uydurma_reddedilir():
    with pytest.raises(L.LinerLifeError):
        L.fatigue_fit(L.load_records()['alloys']['ofhc']['fatigue_rows'][:3])


def test_gecerleme_payi_temkinli():
    """Kendi ateşleme deneyi olmayan alaşım en kötü oranı alır; hesap
    temkinli çıktı diye alt uç YÜKSELTİLMEZ."""
    o, c, n = (L.validation_factors(k) for k in ('ofhc', 'cucrzr',
                                                 'narloy_z'))
    assert o['low'] == 1.0 and o['raw']['low'] > 1.0
    assert not c['own_tests'] and n['own_tests']
    kuvvetli = [v['low'] for k, v in L.load_records()['validation'][
        'factors'].items() if k not in ('ofhc', 'worst_strengthened')]
    assert c['low'] == min(kuvvetli) <= n['low']


def test_gecerleme_carpanlari_satirlardan_cikar():
    """``factors`` elle yazılmaz: kayıttaki satırlardan yeniden kurulur."""
    v = L.load_records()['validation']
    for ad in ('ofhc', 'narloy_z', 'amzirc_half_hard'):
        r = [x for x in v['rows'] if x['alloy'] == ad]
        lo = min(min(x['measured']) / x['life_at_max_strain'] for x in r)
        hi = max(max(x['measured']) / x['life_at_min_strain'] for x in r)
        assert abs(v['factors'][ad]['low'] / lo - 1) < 0.01
        assert abs(v['factors'][ad]['high'] / hi - 1) < 0.01


def test_kaydi_olmayan_alasimda_omur_yayimlanmaz():
    r = {'structural_analysis': {'chamber_structure': {'wall_layers': [
        {'role': 'liner', 'material_key': 'beryllium_copper_c17200',
         'material': 'Beryllium copper C17200 (aged, AT)', 'verdict': 'pass',
         'safety_factor': 5.0},
        {'role': 'closeout', 'material_key': 'inconel_718',
         'verdict': 'pass'}]}}, 'thermal_protection': {
             'station_march': {}}}
    r['thermal_protection']['station_march'] = {'march_inputs': {}}
    o = L.assess(r)
    assert o['status'] == 'not_evaluated'
    assert o['cycle_life']['cycles_low'] is None
    assert o['cycle_life']['verdict'] == 'not_evaluated'
    assert o['pressure_strength']['verdict'] == 'pass'
    assert 'required_document' in o


def test_sogutmasiz_motorda_hukum_yok():
    for r in ({}, {'structural_analysis': {}}, {'structural_analysis': {
            'chamber_structure': {'wall_layers': []}}}):
        o = L.assess(r)
        assert o['status'] == 'not_evaluated'
        assert o['cycle_life']['cycles_high'] is None


def test_istasyon_marsi_yoksa_neden_adiyla():
    r = {'structural_analysis': {'chamber_structure': {'wall_layers': [
        {'role': 'liner', 'material_key': 'cucrzr', 'verdict': 'pass'},
        {'role': 'closeout', 'material_key': 'inconel_718'}]}}}
    o = L.assess(r)
    assert o['status'] == 'not_evaluated' and 'station march' in o['basis']
    assert o['pressure_strength']['verdict'] == 'pass'


def test_kapali_form_dengesi_ve_sinirlari():
    """Isısız hâlde çevresel denge tam: t·σ_l + t_c·σ_k = C_M·(p_g r_g + p_c h)
    (kabuk payı aynı uzamadan); ısıl fark sıfırsa PQ → P."""
    from hrma.fea3d.cases_channel_wall import ChannelWallCase
    from hrma.fea3d.model import Material3D
    m = Material3D(E=120e9, nu=0.33, alpha=17e-6, conductivity=320.0,
                   source='deneme')
    c = ChannelWallCase('x', 0.05, 1e-3, 2e-3, 2e-3, 3e-3, 60, 2e-4, 5e6,
                        8e6, m, m, 293.15, 2e3, 3400.0, 2e4, 293.15)
    p = L.closed_form_stress(c, 293.15, 293.15, thermal=False)
    q = L.closed_form_stress(c, 293.15, 293.15, thermal=True)
    assert abs(q['equivalent_pa'] / p['equivalent_pa'] - 1) < 1e-9
    # Aynı malzeme → iki halka aynı gerilme: σ = C_M·N/(t + t_c)
    bek = L.CLOSED_FORM_C_M * (5e6 * 0.05 + 8e6 * 2e-3) / 3e-3
    assert abs(p['membrane_hoop_pa'] / bek - 1) < 1e-9
    # Net eksenel KUVVET 0; astardaki küçük eksenel gerilme, çevresel
    # gerilmesi olmayan kaburganın Poisson farkını dengeler.
    assert abs(p['membrane_axial_pa']) < 0.10 * bek
    s = L.closed_form_stress(c, 650.0, 630.0)
    # Genleşme farkı çevresel basınç çekmesini tersine çevirir.
    assert s['membrane_hoop_pa'] < 0 < p['membrane_hoop_pa']
    assert s['equivalent_pa'] > 1.2 * p['equivalent_pa']
    assert s['membrane_axial_pa'] < 0                    # sıcak astar basıda


#: Paketteki sıvı örnek ve uzay denemesi motoru. Yanıt her koşuda üretilir:
#: 3.0.7 yanıt kaydı marşın eski konisini taşıyordu (SAYI/B27).
MOTOR = {'liquid': {}, 'uzay_sivi': dict(thrust=20000, mixture_ratio=2.2,
                                         max_burn_duration=48)}


def _yanit(ad):
    from hrma.app import app
    from tests.test_v310_sayi_sivi_k7 import ORNEK
    r = app.test_client().post('/calculate_liquid',
                               json=dict(ORNEK, **MOTOR[ad]))
    assert r.status_code == 200
    return r.get_json()


@pytest.mark.parametrize('ad', ['uzay_sivi', 'liquid'])
def test_ornek_motorda_iki_satirlik_hukum(ad):
    d = _yanit(ad)
    onceki = copy.deepcopy(d)
    o = L.assess(d)
    assert d == onceki                                   # yanıt değişmez
    assert o['status'] == 'ok'
    assert o['pressure_strength']['verdict'] == 'pass'
    c = o['cycle_life']
    assert c['verdict'] == 'reported'                    # "uygun" yazılmaz
    assert 10 < c['cycles_low'] < c['cycles_high']
    assert c['cycles_high'] / c['cycles_low'] > 5        # tek sayı değil bant
    assert 0.3 < c['strain_range_pct_high'] < 1.0
    assert c['fatigue_status'] == 'analog_only'
    assert {x['name'] for x in o['assumptions']} >= {'ramp_s',
                                                     'corner_radius_m'}
    json.dumps(o)                                        # JSON'a yazılır
    k = {w['code'] for w in o['warnings']}
    assert 'warn.liquid.liner_yields_every_firing' in k


def test_istenen_cevrimle_hukum():
    d = _yanit('uzay_sivi')
    o = {n: L.assess(d, required_cycles=n, ramp_s=0.05)['cycle_life'][
        'verdict'] for n in (1, 10**6)}
    assert o == {1: 'pass', 10**6: 'fail'}

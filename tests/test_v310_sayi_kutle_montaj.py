"""B29 adım 1b: motorun kuru kütlesi = çizilen bütün parçalar (hibrit, katı).

Ölçütler: ``docs/scofield/raw/OH/V310/sayi-kutle-hk/OLCUT.md`` M1–M7.
"""
import copy
import math

import pytest

from hrma.data.materials_db import get_material
from hrma.export import assembly_full as af
from hrma.export import assembly_mass as ma
from hrma.export import assembly_model as am
from hrma.export import assembly_weights as aw


def _iste(uc, tip, **ek):
    from hrma.app import app
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import HEADERS, load_example_doc
    y = form_yuku(tip, load_example_doc(tip)['inputs']['fields'])
    y.update(ek)
    r = app.test_client().post(uc, json=y, headers=HEADERS)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@pytest.fixture(scope='module')
def yanit():
    return {'hybrid': _iste('/calculate', 'hybrid'),
            'solid': _iste('/calculate_solid', 'solid')}


@pytest.fixture(scope='module')
def montaj(yanit):
    """Yanıttan yeniden kurulan tam CAD montajı (kütle hesabından bağımsız
    çağrı: ``build_full_assembly``)."""
    out = {}
    for tip, y in yanit.items():
        g, inj = (y['motor'], y.get('injector')) if tip == 'hybrid' \
            else (y, None)
        plan, m = af.build_full_assembly(g, tip, injector=inj)
        out[tip] = (plan, m)
    return out


def hesap(tip, y):
    """(motorun kuru kütlesi, tank kabuğu, kalemler, parçalar)."""
    if tip == 'hybrid':
        w = y['motor']['structural_analysis']['weight_analysis']
        return (w['total_weight'] - w['oxidizer_tank_weight'],
                w['oxidizer_tank_weight'], w,
                w['drawn_assembly']['parts'])
    m = y['design_summary']['masses']
    return m['dry_mass_kg'], 0.0, m['inert_breakdown'], \
        m['inert_breakdown']['parts']


@pytest.mark.parametrize('tip', ['hybrid', 'solid'])
def test_hesap_cad_montaji_ayni(yanit, montaj, tip):
    """M1: toplam ve her parça ≤ %0,5 (ölçülen: 1e-12)."""
    kuru, _tank, _k, parca = hesap(tip, yanit[tip])
    plan, m = montaj[tip]
    assert m['ok'] is True
    assert kuru == pytest.approx(m['mass']['empty']['mass_kg'], rel=5e-3)
    cad = {k: v['mass_kg'] for k, v in m['mass']['parts'].items()}
    siniflar = {p['id']: p['class'] for p in plan['parts']}
    benim = {p['id']: p['mass_kg'] for p in parca}
    beklenen = {k for k, v in cad.items()
                if v is not None and siniflar[k] != 'propellant'}
    assert set(benim) == beklenen and len(benim) >= 16
    for k, v in benim.items():
        assert v == pytest.approx(cad[k], rel=5e-3), k
    # Birleşimin her parçası gerçekten içeride: hibritte flanş, cıvata,
    # somun, pul; katıda (3.1.0 G4) uç halkası ve segman.
    on = 'H' if tip == 'hybrid' else 'S'
    ad = {p['name'] for p in parca if p['item'] == 'joints'}
    assert ({'aft_closure_bolts', 'aft_closure_nuts', 'aft_closure_washers',
             'case_aft_flange', 'case_aft_flange_weld'} if tip == 'hybrid'
            else {'aft_retaining_ring', 'case_aft_end_ring',
                  'case_aft_end_ring_weld'}) <= ad
    assert any(p['id'] in (on + '12', on + '03') and p['item'] == 'joints'
               for p in parca)


def test_elle_kati():
    """M2: kasa borusu, flanş halkası, cıvata, somun, pul; elle ≤ %0,1
    (cıvatalı arka birleşim seçilince; segmanlısı test_v310_segman_arka'da).

    Örnek katı: boru Ø85/89 x 464 mm; flanş Ø161 x 22,5 mm; 24 x M8 x 55.
    """
    _k, _t, _kalem, parca = hesap('solid', _iste(
        '/calculate_solid', 'solid', aft_closure_joint='bolted'))
    kg = {p['id']: p['mass_kg'] for p in parca}
    rho = float(get_material('steel')['density']) * 1e-9
    boru = math.pi / 4 * (89.0 ** 2 - 85.0 ** 2) * 464.0 * rho
    flans = math.pi / 4 * (161.0 ** 2 - 89.0 ** 2 - 24 * 9.0 ** 2) * 22.5 * rho
    c = math.sqrt(3) / 2
    civata = 24 * (math.pi / 4 * 64 * 55 + c * 13 ** 2 * 5.3) * rho
    somun = 24 * (c * 13 ** 2 - math.pi / 4 * 64) * 6.8 * rho
    pul = 48 * math.pi / 4 * (16 ** 2 - 8.4 ** 2) * 1.6 * rho
    for ad, elle in (('S01', boru), ('S01-aft', flans), ('S14', civata),
                     ('S14-nuts', somun), ('S14-washers', pul)):
        assert kg[ad] == pytest.approx(elle, rel=1e-3), ad


def test_paylar_kalkti(yanit):
    """M3: kapak %30 ve ateşleyici %5 payı yayımlanan kütlede yok."""
    d = yanit['solid']['design_summary']['masses']['inert_breakdown']
    assert d['source'] == 'drawn_assembly'
    assert d['igniter_misc_kg'] == pytest.approx(next(
        p['mass_kg'] for p in d['parts'] if p['id'] == 'S12'))
    assert abs(d['igniter_misc_kg'] / (d['case_kg'] + d['closure_kg'])
               - 0.05) > 0.01
    assert d['total_kg'] == pytest.approx(sum(
        d[k] for k in ('case_kg', 'closure_kg', 'joint_kg', 'nozzle_kg',
                       'insulation_kg', 'liner_kg', 'igniter_misc_kg')))
    assert d['total_kg'] == pytest.approx(
        sum(p['mass_kg'] for p in d['parts']))
    # Segmanlı birleşimde tek conta nozul gövdesinin yüzündedir.
    assert {n['id'] for n in d['not_weighed']} == {'S13-3'}


def test_montaj_kurulamazsa_kestirim_adiyla(monkeypatch):
    """M3: montaj yoksa sayı eski kestirimdir ve nedeni yazar."""
    def patla(*a, **k):
        raise ValueError('test: no assembly')
    monkeypatch.setattr(af, 'size_full_motor', patla)
    y = _iste('/calculate_solid', 'solid')
    d = y['design_summary']['masses']['inert_breakdown']
    assert d['source'] == 'estimate' and 'no assembly' in d['source_reason']
    assert d['joint_kg'] is None and d['basis'].startswith('ESTIMATE')
    m = aw.drawn_motor_mass(y, 'solid')
    assert m['status'] == 'not_evaluated' and 'dry_mass_kg' not in m


@pytest.mark.parametrize('tip', ['hybrid', 'solid'])
def test_okuyanlar_ayni_kutle(yanit, tip):
    """M4: uçuş aracı, .eng, CAD özeti ve maliyet aynı kütleyi okur."""
    from hrma.analysis.flight_vehicle import normalize
    from hrma.export.openrocket_integration import OpenRocketExporter
    y = yanit[tip]
    kuru, tank, kalem, parca = hesap(tip, y)
    v = normalize(tip, y)
    assert v['engine_inert_mass'] == pytest.approx(kuru + tank, rel=1e-9)
    if tip == 'hybrid':
        m = y['motor']
        eng, kaynak = OpenRocketExporter.resolve_inert_mass(m)
        assert kaynak == 'structural'
        assert eng == pytest.approx(kuru + tank, rel=1e-9)
        k = y['cad_design']['performance_summary']['mass_breakdown']
        assert k['total_dry_mass'] == pytest.approx(kuru, rel=1e-9)
        assert k['nozzle_mass'] == pytest.approx(kalem['nozzle_weight'])
        assert m['nozzle_geometry']['estimated_mass'] == pytest.approx(
            kalem['nozzle_weight'])
        kd = m['design_summary']['key_dimensions']
        assert kd['total_mass_kg'] == pytest.approx(
            kuru + tank + m['propellant_mass_loaded_kg'], rel=1e-9)
        assert OpenRocketExporter.dry_mass_reconciliation(
            dict(m, cad_design=y['cad_design'])) is None
    else:
        ds = y['design_summary']['masses']
        assert y['cad_design']['motor_assembly']['dry_mass_kg'] == \
            ds['dry_mass_kg']
        assert ds['total_mass_kg'] == pytest.approx(
            ds['dry_mass_kg'] + ds['propellant_mass_kg'])
        assert y['advanced_performance']['mass_utilization'][
            'propellant_mass_fraction'] == pytest.approx(ds['mass_fraction'])
        # Maliyet: çelik parçalar (cıvata %15 "hardware" kaleminde) +
        # nozul ekleri; hiçbir çelik parça iki kez fiyatlanmaz.
        mal = y['cost_analysis']['material_costs_usd']
        celik = sum(p['mass_kg'] for p in parca if p['material'] == 'steel'
                    and not p['id'].startswith(('S14', 'S04')))
        assert mal['case_mass_kg'] == pytest.approx(celik, abs=1e-4)


def test_tasarim_uzayi_ayni_kutle(yanit):
    """M4: aday, uca giden motorla aynı kuru kütleyi tartar."""
    from hrma.design_space import candidates as CD
    from hrma.engines import hybrid_rocket_engine as h
    m = copy.deepcopy(yanit['hybrid']['motor'])
    son, _v = CD.metrics_of('hybrid', m)
    assert son['dry_mass_kg'] == pytest.approx(
        m['structural_analysis']['weight_analysis']['total_weight'], rel=1e-9)
    # Uçsuz koşu (adayın gördüğü gövde): plaka ve montaj eklenmemiş.
    w = m['structural_analysis']['weight_analysis']
    for ad in ('drawn_assembly', 'mass_source', 'injector_weight',
               'joint_weight', 'insulation_weight', 'igniter_weight',
               'other_weight'):
        w.pop(ad, None)
    kestirim = 12.0
    w['total_weight'] = kestirim + w['oxidizer_tank_weight']
    m['design_summary']['key_dimensions']['dry_mass_estimate_kg'] = \
        w['total_weight']
    aday, _v = CD.metrics_of('hybrid', m)
    assert {'injector_plate', 'drawn_motor_parts'} <= {
        k['key'] for k in aday['mass_items']}
    assert aday['dry_mass_kg'] == pytest.approx(son['dry_mass_kg'], rel=1e-9)
    assert h.apply_drawn_assembly_mass(m) is True


def test_kullanicinin_araci_cift_saymaz():
    """M5: kullanıcı kuru kütleyi verdiyse uçan kütle odur; motorunki
    üstüne eklenmez."""
    y = _iste('/calculate', 'hybrid', vehicle_mass_dry=80.0)
    t = y['trajectory']['vehicle_parameters'] \
        if 'vehicle_parameters' in y.get('trajectory', {}) else None
    from hrma.app import _resolve_vehicle_spec
    s = _resolve_vehicle_spec({'vehicle_mass_dry': 80.0}, y['motor'])
    assert s['dry_mass'] == 80.0
    if t is not None and t.get('mass_dry') is not None:
        # 80 kg + yanmadan kalan itici (tane şeridi, tanktaki artık).
        m = y['motor']
        kalan = m['propellant_mass_loaded_kg'] \
            - m['propellant_mass_consumed_kg']
        assert t['mass_dry'] == pytest.approx(80.0 + kalan, rel=1e-6)
    bos = _resolve_vehicle_spec({}, y['motor'])
    assert bos['dry_mass'] == pytest.approx(
        y['motor']['structural_analysis']['weight_analysis']['total_weight'])


def test_itki_kutleden_bagimsiz(yanit):
    """M6: kütle kalemi değişince itki, impuls, Isp değişmez (3.0.7 özetiyle
    karşılaştırma: örnek projenin saklı sonucu)."""
    from tests.test_example_projects import load_example_doc
    for tip, y in yanit.items():
        r = load_example_doc(tip)['results_summary']
        imp = y['total_impulse'] if tip == 'solid' else \
            y['motor']['total_impulse']
        assert imp == pytest.approx(r['total_impulse_Ns'], rel=2e-2)


def test_grup_kalibi_butun_parcalari_kapsar(montaj):
    for tip, (plan, _m) in montaj.items():
        for p in plan['parts']:
            if p['class'] != 'propellant' and p['class'] != 'seal':
                assert aw.part_group(p['id'], tip) != 'other', p['id']


def test_monte_carlo_ornegi_montaj_kurmaz():
    """M7: yalnız itki/Isp okunan örnekte montaj koşmaz."""
    from hrma.engines.solid_rocket_engine import SolidRocketEngine as E
    e = E.__new__(E)
    e._skip_diagnostic_models = True
    assert e._apply_drawn_assembly_mass({}, {}) is None
    assert not hasattr(e, '_drawn_assembly')
    assert ma and am

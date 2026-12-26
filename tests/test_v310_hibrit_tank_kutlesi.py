# -*- coding: utf-8 -*-
"""Hibritte oksitleyici tankının kabuğu motorun ve uçuşun kütlesindedir (3.1.0).

3.0.x'te tank boyutlandırılıp tartılıyor, ama kütlesi hiçbir toplama
girmiyordu. Bekçinin sorusu tek: aynı kabuk motorun kuru kütlesinde, kalkış
kütlesinde, yörüngede ve araç kaleminde BİR kez mi sayılıyor? Kabuk kütlesi
burada üründen bağımsız hesaplanır (öteleme eğrisinin dönel hacmi).
"""
import copy
import math

import pytest

from hrma.analysis import flight_vehicle as fv

pytestmark = pytest.mark.filterwarnings('ignore')

BASE = dict(motor_name='T', fuel_type='htpb', oxidizer_type='n2o',
            thrust=1000, burn_time=10, chamber_pressure=20, of_ratio=6,
            include_plots=False)
AL2024_DENSITY = 2780.0


@pytest.fixture(scope='module')
def client():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def n2o(client):
    r = client.post('/calculate', json=BASE)
    assert r.status_code == 200
    return r.get_json()


@pytest.fixture(scope='module')
def lox(client):
    r = client.post('/calculate', json=dict(BASE, oxidizer_type='lox',
                                            of_ratio=2.3))
    assert r.status_code == 200
    return r.get_json()


def _kd(y):
    return y['motor']['design_summary']['key_dimensions']


def _shell_kg(dim, n=4000):
    """Gövde halkası + iki başlığın ötelenmiş meridyeninin dönel hacmi."""
    R, h = dim['diameter'] / 2e3, dim['head_depth_mm'] / 1e3
    L = dim['cylinder_length_mm'] / 1e3
    t, tb = dim['wall_thickness'] / 1e3, dim['head_thickness_mm'] / 1e3

    def revolved(offset):
        v, a = 0.0, None
        for i in range(n + 1):
            f = 0.5 * math.pi * i / n
            c, s = math.cos(f), math.sin(f)
            m = math.hypot(h * c, R * s)
            b = (R * c + offset * h * c / m, h * s + offset * R * s / m)
            if a:
                v += math.pi / 3 * (a[0] ** 2 + a[0] * b[0] + b[0] ** 2) * (
                    b[1] - a[1])
            a = b
        return v
    return AL2024_DENSITY * (math.pi * t * (2 * R + t) * L
                             + 2 * (revolved(tb) - revolved(0.0)))


def test_shell_mass_matches_an_independent_volume(n2o):
    tank = n2o['motor']['oxidizer_tank_pressure_vessel']
    assert _kd(n2o)['oxidizer_tank_shell_mass_kg'] == tank['shell_mass_kg']
    assert tank['shell_mass_kg'] == pytest.approx(
        _shell_kg(tank['dimensions']), rel=1e-3)


def _motor_parts_kg(w):
    """3.1.0 (B29): tank dışındaki kalemler; çizilen bütün parçalar."""
    return sum(w.get(k) or 0.0 for k in (
        'chamber_weight', 'nozzle_weight', 'end_caps_weight',
        'injector_weight', 'joint_weight', 'insulation_weight',
        'igniter_weight', 'other_weight'))


def test_one_tank_in_every_mass(n2o):
    """Kuru, kalkış, yörünge ve araç kalemi aynı tankı bir kez sayar."""
    m, kd = n2o['motor'], _kd(n2o)
    w = m['structural_analysis']['weight_analysis']
    tank = _shell_kg(m['oxidizer_tank_pressure_vessel']['dimensions'])
    parts = _motor_parts_kg(w)
    assert w['joint_weight'] > 0.0
    assert kd['dry_mass_estimate_kg'] == pytest.approx(parts + tank, rel=1e-4)
    assert w['total_weight'] == pytest.approx(kd['dry_mass_estimate_kg'],
                                              rel=1e-12)
    assert sum(w['weight_breakdown'].values()) == pytest.approx(100.0)
    assert w['weight_breakdown']['oxidizer_tank_percent'] == pytest.approx(
        100.0 * tank / w['total_weight'], rel=1e-3)
    loaded = parts + tank + m['oxidizer_mass'] + m['fuel_mass_loaded']
    assert kd['total_mass_kg'] == pytest.approx(loaded, rel=1e-4)
    vp = n2o['trajectory']['vehicle_parameters']
    assert vp['mass_loaded'] == pytest.approx(kd['total_mass_kg'], rel=1e-12)
    a = fv.normalize('hybrid', copy.deepcopy(n2o))
    items = {k['key']: k['mass_kg'] for k in a['engine_inert_mass_items']}
    assert items == {'engine_dry_estimate': pytest.approx(parts, rel=1e-9),
                     'tank_structure': pytest.approx(tank, rel=1e-3)}
    assert sum(items.values()) == pytest.approx(a['engine_inert_mass'],
                                                rel=1e-12)
    assert a['engine_inert_mass'] + a['propellant_mass'] == pytest.approx(
        kd['total_mass_kg'], rel=1e-12)


def test_tank_mass_sits_at_the_tank_not_at_the_engine(n2o):
    a = fv.normalize('hybrid', copy.deepcopy(n2o))
    layout, reason = fv.mass_layout('hybrid', n2o, a)
    assert reason is None
    inert = {k['key']: k for k in layout['inert']}
    tank = inert['tank_structure.oxidizer_tank']
    assert tank['mass_kg'] == pytest.approx(
        _kd(n2o)['oxidizer_tank_shell_mass_kg'], rel=1e-12)
    assert (tank['x_from_tail_m'] > a['engine_length_m']
            > inert['engine_dry_estimate']['x_from_tail_m'])


def test_unsized_tank_adds_no_mass_and_is_named(lox):
    """Basınç kaynağı verilmemiş LOX: tank boyutlanmıyor, sayı uydurulmuyor."""
    kd = _kd(lox)
    w = lox['motor']['structural_analysis']['weight_analysis']
    assert kd['oxidizer_tank_shell_mass_kg'] is None
    assert 'NOT part of the dry mass' in kd['oxidizer_tank_shell_mass_basis']
    assert 'oxidizer_tank_weight' not in w
    assert kd['dry_mass_estimate_kg'] == pytest.approx(
        _motor_parts_kg(w), rel=1e-12)
    a = fv.normalize('hybrid', copy.deepcopy(lox))
    assert [k['key'] for k in a['engine_inert_mass_items']] == [
        'engine_dry_estimate']
    assert 'NOT included' in a['engine_inert_mass_note']


def test_notes_name_the_tank_in_both_languages(n2o, lox):
    """Künyeler Türkçede de tam çevrilir (yarım İngilizce kalmaz)."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    if shutil.which('node') is None:
        pytest.skip('node yok')
    js = Path(__file__).resolve().parents[1] / 'hrma' / 'static' / 'js'
    texts = []
    for y in (n2o, lox):
        kd = _kd(y)
        texts += [kd['oxidizer_tank_shell_mass_basis'], kd['dry_mass_basis'],
                  fv.normalize('hybrid', copy.deepcopy(y))[
                      'engine_inert_mass_note'],
                  y['motor']['not_modelled']['oxidizer_tank_structural_mass']]
    assert all('oxidizer tank' in t for t in texts)
    code = """
      const store = {hrma_lang: 'tr'};
      global.window = global; global.localStorage = {getItem: k => store[k],
        setItem() {}}; global.navigator = {language: 'tr'};
      global.document = {documentElement: {setAttribute() {}},
        addEventListener() {}, querySelectorAll: () => [], readyState: 'loading',
        getElementById: () => null};
      global.addEventListener = () => {}; global.CustomEvent = function () {};
      global.dispatchEvent = () => {};
      for (const f of %s) { require(f); }
      window.I18N.setLang && window.I18N.setLang('tr');
      console.log(JSON.stringify(%s.map(t => window.I18N.serverText(t))));
    """ % (json.dumps([str(js / f) for f in (
        'i18n.js', 'i18n_common.js', 'i18n_charts.js')]), json.dumps(texts))
    # betik stdin'den: argv Linux'ta 128 KB ile sınırlı (node_cagri_sozlesmesi)
    p = subprocess.run(['node', '-'], input=code, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == 0, p.stderr[-800:]
    for en, tr in zip(texts, json.loads(p.stdout.strip().splitlines()[-1])):
        assert 'ksitleyici tank' in tr, en
        for word in (' the ', ' is ', ' are ', ' dry mass'):
            assert word not in tr, (word, tr)

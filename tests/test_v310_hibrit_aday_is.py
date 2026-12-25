"""V310 T4: gerçek tasarım uzayı işinden çıkan hibrit aday ile ``/calculate``
aynı motoru verir (H8'in M1'i; o turda iş uçtan uca koşulmamıştı).

İş ``/api/tasarim-uzayi`` ucundan başlar, aday forma ``/motor`` ucuyla döner,
form gövdesi ``/calculate``a gider. Hedef gereksinimden gelir (2,5).
"""
import time

import pytest

from hrma import api_tasarim as API
from hrma.app import app
from hrma.design_space import candidates as CD

UC = '/api/tasarim-uzayi'
GEREK = {'ambient_pressure_bar': 1.01325, 'safety_factor': 2.5,
         'thrust_n': 1000.0, 'burn_time_s': 5.0, 'motor_classes': ['hybrid'],
         'propellants': ['n2o/htpb']}


def test_job_candidate_weighs_the_same_in_calculate():
    API._entries.clear()
    c = app.test_client()
    y = c.post(UC, json={'requirement': GEREK, 'seed': 5})
    assert y.status_code == 202, y.get_json()
    kimlik, son = y.get_json()['job_id'], time.monotonic() + 1500
    while True:
        s = c.get(f'{UC}/{kimlik}').get_json()
        if s['state'] != 'running':
            break
        assert time.monotonic() < son, s['progress']
        time.sleep(1.0)
    assert s['state'] == 'done', s['message']
    adaylar = s['result']['feasible']
    assert adaylar, 'uygun aday çıkmadı: test bir şey ölçmüyor'
    aday = adaylar[0]
    j = c.post(f'{UC}/{kimlik}/motor', json={'candidate_id': aday['id']})
    assert j.status_code == 200, j.get_json()
    g = {k: v for k, v in j.get_json()['fields'].items() if v != ''}
    g['atmospheric_pressure'] = g.pop('single_pressure')
    r = c.post('/calculate', json=dict(g, include_plots=False))
    assert r.status_code == 200, r.get_json()
    m = r.get_json()['motor']
    ca = m['structural_analysis']['chamber_analysis']
    assert ca['design_safety_factor_target'] == 2.5
    assert m['design_safety_factor_source'] == 'user_supplied'
    olcu, _ = CD.metrics_of('hybrid', m)
    for k in ('dry_mass_kg', 'length_m', 'outer_diameter_m', 'isp_s',
              'total_impulse_ns'):
        assert olcu[k] == pytest.approx(aday['metrics'][k], rel=1e-6), k

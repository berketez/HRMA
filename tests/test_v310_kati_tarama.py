"""Parametrik tarama (A31): katı, sıvı, hibrit; ölçütler
``docs/scofield/raw/OH/V310/kati-tarama/OLCUT.md``.

Bit-aynılık sınaması noktayı kendisiyle karşılaştırmaz: ``request_changes``
taban gövdeye burada uygulanır, hesap ucu AYRI bir istemciyle yeniden çağrılır
ve çıktı alan alan okunur.
"""

import json
import math
import os
import time

import pytest

from hrma.analysis import parametric_solid as sweep
from hrma.app import app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: Çıktı -> hesap ucu yanıtındaki yol. Tabloyu üründen OKUMAZ: üründe yol
#: yanlış yazılırsa bu sınama onunla birlikte yanılmasın.
SOLID_PATHS = {
    'average_thrust_n': 'average_thrust', 'peak_thrust_n': 'max_thrust',
    'total_impulse_ns': 'total_impulse', 'isp_s': 'specific_impulse',
    'peak_pressure_bar':
        'safety_analysis.pressure_safety.max_operating_pressure_bar',
    'burn_time_s': 'burn_time', 'kn_initial': 'grain_design.Kn_initial',
    'case_safety_factor':
        'structural_analysis.case_analysis.safety_factor',
    'throat_heat_flux_w_m2':
        'heat_transfer_analysis.gas_side_analysis.throat_heat_flux',
    'loaded_mass_kg': 'design_summary.masses.total_mass_kg',
    'throat_diameter_mm': 'throat_diameter',
    'expansion_ratio': 'expansion_ratio',
    'impulse_class': 'openrocket.motor_summary.motor_class',
}
LIQUID_PATHS = {
    'thrust_n': 'thrust', 'isp_s': 'isp_design_ambient',
    'isp_vacuum_s': 'isp_vacuum', 'total_mass_flow_kg_s': 'total_mass_flow',
    'throat_diameter_mm': 'throat_diameter_mm',
    'engine_mass_kg': 'engine_mass_estimate',
}
SOLID_AXES = {
    'grain_length': [300.0, 360.0, 420.0],
    'core_diameter': [24.0, 32.0, 44.0],
    'outer_diameter': [68.0, 75.0, 82.0],
    'grain_count': [2, 3, 5],
    'throat_diameter': [17.0, 19.0, 21.0],
    'expansion_ratio': [5.0, 6.5, 9.0],
    'initial_temp': [273.0, 298.0, 308.0],
    'propellant_type': ['kndx', 'knsb', 'apcp_nonaluminized'],
    'case_thickness': [1.8, 2.0, 3.0],
    'chamber_pressure': [30.0, 40.0, 47.0],
}


def dig(node, path):
    for key in path.split('.'):
        node = node[key]
    return node


def example(name):
    with open(os.path.join(ROOT, 'examples', name), encoding='utf-8') as f:
        fields = json.load(f)['inputs']['fields']
    skip = ('traj_', 'sd_', 'fea_', 'grainfea_')
    return {k: v for k, v in fields.items()
            if v != '' and not k.startswith(skip)}


@pytest.fixture(scope='module')
def solid_base():
    body = example('Example Solid KNDX BATES 75mm.hrma')
    body.pop('test_altitude')
    return body


@pytest.fixture(scope='module')
def liquid_base():
    return example('Example Liquid LOX-RP1 25kN.hrma')


def run(base, axes, motor_type='solid', **extra):
    return sweep.run_sweep(sweep.parse_request(dict(
        {'motor_type': motor_type, 'request': base, 'axes': axes}, **extra)))


def direct(endpoint, base, changes):
    body = {k: v for k, v in base.items()
            if not (k in changes and changes[k] is None)}
    body.update({k: v for k, v in changes.items() if v is not None})
    return app.test_client().post(endpoint, json=body)


def compare(result, base, endpoint, paths, skip=(), unsafe_too=False):
    """``unsafe_too``: çizilmeyen ama hesabı geçerli nokta da kıyaslanır."""
    checked = 0
    for point in result['points']:
        assert point['drawable'] or (unsafe_too and point['outputs']), \
            point['reasons']
        answer = direct(endpoint, base, point['request_changes'])
        assert answer.status_code == 200
        body = answer.get_json()
        assert body['identity']['result_id'] == point['result_id']
        for name, path in paths.items():
            if name in skip:
                continue
            assert point['outputs'][name] == dig(body, path), name
            checked += 1
    return checked


# --- T1, T3: her nokta gerçek motor -----------------------------------------
@pytest.mark.parametrize('field', sorted(SOLID_AXES))
def test_solid_point_is_the_real_motor(solid_base, field):
    result = run(solid_base, [{'field': field, 'values': SOLID_AXES[field]}],
                 hold=(None if field == 'initial_temp' else 'design_pressure'))
    # Genişleme oranında itki kullanıcının ortamındadır (ayrı sınama).
    skip = ('average_thrust_n', 'peak_thrust_n', 'total_impulse_ns', 'isp_s',
            'impulse_class') if field == 'expansion_ratio' else ()
    assert compare(result, solid_base, '/calculate_solid', SOLID_PATHS,
                   skip) == 3 * (len(SOLID_PATHS) - len(skip))
    if field == 'throat_diameter':
        for p in result['points']:
            assert abs(p['outputs']['throat_diameter_mm']
                       - p['values'][field]) <= 1e-6
    if field == 'expansion_ratio':
        for p in result['points']:
            assert abs(p['outputs']['expansion_ratio']
                       - p['values'][field]) <= 1e-6


def test_expansion_sweep_reads_thrust_at_the_users_ambient(solid_base):
    """Deniz seviyesinde: motorun kendi yayımladığı deniz seviyesi sayıları."""
    result = run(solid_base, [{'field': 'expansion_ratio',
                               'values': [5.0, 9.0]}])
    assert result['ambient_pressure_bar'] == 1.01325
    for p in result['points']:
        assert 'atm_pressure' in p['request_changes']
        body = direct('/calculate_solid', solid_base,
                      p['request_changes']).get_json()
        assert p['outputs']['isp_s'] == pytest.approx(
            body['isp_sea_level'], rel=1e-12)
        assert p['outputs']['total_impulse_ns'] == pytest.approx(
            body['design_ambient']['total_impulse_sea_level_ns'], rel=1e-12)
    # Tam genişleme (ε = 6,888) iki uçtan da iyidir.
    assert result['base']['outputs']['isp_s'] > max(
        p['outputs']['isp_s'] for p in result['points'])


def test_kn_range_and_throat_flux_come_from_the_published_curve(solid_base):
    result = run(solid_base, [{'field': 'grain_length',
                               'values': [320.0, 360.0]}])
    for p in result['points']:
        body = direct('/calculate_solid', solid_base,
                      p['request_changes']).get_json()
        area = body['throat_sizing']['throat_area_effective_m2']
        burn = body['thrust_curve']['burn_area']
        out = p['outputs']
        assert out['kn_max'] == max(burn) / area
        assert out['kn_min'] == min(burn) / area
        assert out['kn_min'] <= out['kn_initial'] <= out['kn_max']
        # m_dot / A_t = Pc / c*: iki ayrı yol (Sutton & Biblarz eş. 3-32).
        assert out['throat_mass_flux_kg_m2_s'] == pytest.approx(
            out['peak_pressure_bar'] * 1e5 / body['c_star'], rel=2e-3)


# --- T8: donanım sabit, tane sıcaklığı ----------------------------------------
def test_hot_grain_raises_pressure_as_the_closed_form(solid_base):
    base = dict(solid_base, propellant_type='apcp_nonaluminized')
    for name in sweep.PROPELLANT_BOUND_FIELDS:
        base.pop(name, None)
    result = run(base, [{'field': 'initial_temp', 'values': [273.0, 313.0]}])
    assert result['hold'] == 'hardware'
    cold, hot = (p['outputs'] for p in result['points'])
    body = direct('/calculate_solid', base, {}).get_json()
    sigma = dig(body, 'environmental_analysis.temperature_effects.sigma_p_per_k')
    n = body['burn_rate_inputs']['burn_rate_n_used']
    closed = math.exp(sigma * 40.0 / (1.0 - n))
    assert hot['peak_pressure_bar'] / cold['peak_pressure_bar'] \
        == pytest.approx(closed, rel=0.03)
    for out in (cold, hot):
        assert out['throat_diameter_mm'] == pytest.approx(
            result['base']['outputs']['throat_diameter_mm'], abs=1e-6)
        assert out['case_thickness_mm'] == result['base']['outputs'][
            'case_thickness_mm']


def test_redesign_hold_keeps_the_pressure(solid_base):
    result = run(solid_base, [{'field': 'initial_temp',
                               'values': [273.0, 308.0]}],
                 hold='design_pressure')
    a, b = (p['outputs'] for p in result['points'])
    assert a['peak_pressure_bar'] == pytest.approx(b['peak_pressure_bar'],
                                                   rel=1e-3)
    assert a['throat_diameter_mm'] < b['throat_diameter_mm']


# --- T5, T9: çizilmeyen nokta ---------------------------------------------------
def test_thin_case_is_listed_not_drawn(solid_base):
    values = [1.0 + 0.1 * i for i in range(21)]
    result = run(solid_base, [{'field': 'case_thickness', 'values': values}])
    limit = result['limits']['min_safety_factor']
    assert limit == solid_base['safety_factor'] == 2.5
    for p in result['points']:
        factor = p['outputs']['case_safety_factor']
        assert p['drawable'] == (factor >= limit * (1 - 1e-9))
        assert p['drawable'] == (p['state'] == 'ok')
        if not p['drawable']:
            assert p['state'] == 'unsafe'
            assert 'sweep.safety_factor_below_limit' in [
                r['code'] for r in p['reasons']]
    # Geçiş ⟷ kapalı form t = P·r·SF/σ_y (Barlow), P 40 bar, r 42,5 mm.
    pairs = [(p['values']['case_thickness'],
              p['outputs']['case_safety_factor']) for p in result['points']]
    (t0, s0), (t1, s1) = next(
        (a, b) for a, b in zip(pairs, pairs[1:])
        if a[1] < limit * (1 - 1e-9) <= b[1])
    crossing = t0 + (limit - s0) / (s1 - s0) * (t1 - t0)
    assert crossing == pytest.approx(4.0 * 42.5 * 2.5 / 250.0, rel=0.01)
    # SF = 1'in altında programın kendi imalat kapısı da konuşur.
    thin = run(solid_base, [{'field': 'case_thickness',
                             'values': [0.5, 0.6]}])
    assert all('sweep.safety_gate' in [r['code'] for r in p['reasons']]
               for p in thin['points'])


def test_refused_point_has_no_numbers(solid_base):
    result = run(solid_base, [{'field': 'core_diameter',
                               'values': [32.0, 80.0]}])
    good, bad = result['points']
    assert good['drawable'] and not bad['drawable']
    assert bad['state'] == 'rejected' and bad['outputs'] is None
    assert 'does not fit' in bad['reasons'][0]['fallback']


def test_unconverged_point_has_no_numbers(solid_base, monkeypatch):
    """Çözücü yakınsamadığını yanıtta söyler; hükmü ``result_validity`` verir."""
    original = sweep._Endpoint.solve
    calls = []

    def unconverged(self, body):
        code, answer = original(self, body)
        calls.append(code)
        if len(calls) == 3:
            answer['solver_diagnostics']['convergence_achieved'] = False
        return code, answer
    monkeypatch.setattr(sweep._Endpoint, 'solve', unconverged)
    result = run(solid_base, [{'field': 'grain_length',
                               'values': [340.0, 360.0]}])
    good, bad = result['points']
    assert good['drawable']
    assert bad['state'] == 'not_converged' and bad['outputs'] is None
    assert bad['reasons'][0]['code'] == 'sweep.not_converged'


def test_user_pressure_limit(solid_base):
    result = run(solid_base, [{'field': 'chamber_pressure',
                               'values': [30.0, 45.0]}],
                 limits={'max_pressure_bar': 42.0})
    assert [p['drawable'] for p in result['points']] == [True, False]
    assert result['points'][1]['reasons'][0]['code'] \
        == 'sweep.pressure_above_limit'


def test_throat_inside_a_burn_law_jump(solid_base):
    """KNDX yasası 25,7 barda sıçrar; o aralıktaki boğaz tasarlanamaz."""
    result = run(solid_base, [{'field': 'throat_diameter',
                               'values': [19.75, 60.0]}])
    gap, far = result['points']
    assert gap['reasons'][0]['code'] == 'sweep.throat_in_burn_law_gap'
    assert gap['reasons'][0]['params']['boundary_bar'] == pytest.approx(25.7)
    assert far['reasons'][0]['code'] == 'sweep.throat_not_reachable'
    assert gap['outputs'] is None and far['outputs'] is None


def test_segments_need_a_bates_grain(solid_base):
    base = dict(solid_base, grain_type='slotted')
    base.pop('grain_count')
    result = run(base, [{'field': 'grain_count', 'values': [1, 2]}])
    assert {p['reasons'][0]['code'] for p in result['points']} \
        == {'sweep.segments_not_applicable'}


def test_ignored_input_is_not_drawn(solid_base, monkeypatch):
    """Çözücü istenen değeri kullanmadıysa nokta o eksende gösterilmez."""
    original = sweep._Endpoint.solve

    def ignoring(self, body):
        return original(self, dict(body, grain_length=360))
    monkeypatch.setattr(sweep._Endpoint, 'solve', ignoring)
    result = run(solid_base, [{'field': 'grain_length',
                               'values': [340.0, 360.0]}])
    assert [p['drawable'] for p in result['points']] == [False, True]
    assert result['points'][0]['reasons'][0]['code'] \
        == 'sweep.input_not_applied'


# --- iki eksen ------------------------------------------------------------------
def test_two_axes(solid_base):
    result = run(solid_base, [
        {'field': 'core_diameter', 'values': [28.0, 32.0]},
        {'field': 'grain_length', 'start': 300, 'end': 420, 'steps': 3}])
    assert [p['index'] for p in result['points']] == [
        [0, 0], [0, 1], [0, 2], [1, 0], [1, 1], [1, 2]]
    assert compare(result, solid_base, '/calculate_solid', SOLID_PATHS) \
        == 6 * len(SOLID_PATHS)


# --- T11, T12: sıvı ve hibrit ----------------------------------------------------
@pytest.mark.parametrize('field,values', [
    ('thrust', [15000.0, 25000.0, 40000.0]),
    ('chamber_pressure', [50.0, 60.0, 70.0]),
    ('mixture_ratio', [1.9, 2.0, 2.4]),
    ('nozzle_expansion_ratio', [8.0, 10.0, 12.0]),
])
def test_liquid_point_is_the_real_motor(liquid_base, field, values):
    result = run(liquid_base, [{'field': field, 'values': values}], 'liquid')
    assert result['hold'] is None
    # Örnek motor kurum dökülmesi sınırının hemen altında (O/F 2,0 geçer, 2,05
    # geçmez): nokta çizilmese de sayısı motorun sayısı olmalıdır.
    assert compare(result, liquid_base, '/calculate_liquid', LIQUID_PATHS,
                   unsafe_too=True) == 3 * len(LIQUID_PATHS)


def test_liquid_separated_nozzle_is_listed(liquid_base):
    result = run(liquid_base, [{'field': 'nozzle_expansion_ratio',
                                'values': [12.0, 16.0]}], 'liquid')
    bad = result['points'][1]
    assert not bad['drawable'] and bad['outputs'] is None
    assert bad['reasons'][0]['params']['reason'] \
        == 'fixed_nozzle_separated_at_design_ambient'


def test_liquid_melting_warning_is_listed(liquid_base):
    """Kurum tabakası dökülürse cidar erir: programın kendi kritik uyarısı.

    3.1.0 (karar B28-2): kanalı HRMA seçince dökülme erimenin altında
    tutulur, aynı O/F artık çizilir. Uyarı, kanalı kullanıcının verdiği
    motorda sınanır (3 mm, 40 m/s; HRMA ona dokunmaz)."""
    from hrma.data.materials_db import get_material
    # 24 Ara 2026: marş motorun kendi c*'ıyla koşuyor (T19), dökülen cidar
    # O/F 2,0'da 1351 K ile erimenin (1349 K) hemen üstüne çıktı; alt nokta 1,9.
    axis = [{'field': 'mixture_ratio', 'values': [1.9, 2.4]}]
    base = dict(liquid_base, cooling_channel_width=3,
                coolant_velocity_target=40)
    good, bad = run(base, axis, 'liquid')['points']
    assert good['drawable'] and not bad['drawable']
    assert bad['state'] == 'unsafe' and bad['outputs']['isp_s'] > 0
    row = next(r for r in bad['reasons']
               if r['code'] == 'warn.liquid.deposit_spall_above_melting')
    # Hüküm sayılardan: dökülen cidar malzemenin erime noktasının üstünde.
    melting = float(get_material(base['chamber_material'])['melting_point'])
    assert float(row['params']['melting_K']) == pytest.approx(melting, abs=1)
    assert float(row['params']['spall_K']) > melting
    # Aynı O/F, kanal HRMA'nın: uyarı yok, nokta çizilir.
    assert all(p['drawable'] for p in run(liquid_base, axis,
                                          'liquid')['points'])


@pytest.mark.parametrize('where', [
    ('warnings',), ('input_warnings',), ('motor', 'warnings')])
def test_critical_warning_of_any_motor_is_not_drawn(where):
    """Katı, sıvı ve hibrit kritik uyarıyı üç ayrı listede yayımlıyor."""
    row = {'code': 'warn.liquid.example', 'severity': 'critical',
           'params': {'x': 1}, 'fallback': 'text'}
    answer = {}
    node = answer
    for key in where[:-1]:
        node = node.setdefault(key, {})
    node[where[-1]] = [dict(row, severity='warning'), row]
    motor_type = {'warnings': 'solid', 'input_warnings': 'liquid',
                  'motor': 'hybrid'}[where[0]]
    codes = [r['code'] for r in sweep._safety_reasons(
        motor_type, answer, {}, {})]
    assert codes.count('warn.liquid.example') == 1


def test_hybrid_point_is_the_real_motor():
    base = {'motor_type': 'hybrid', 'thrust': 3000, 'burn_time': 10,
            'of_ratio': 6, 'chamber_pressure': 30, 'fuel_type': 'htpb',
            'oxidizer_type': 'n2o'}
    result = run(base, [{'field': 'expansion_ratio', 'values': [4.0, 6.0]}],
                 'hybrid')
    assert compare(result, base, '/calculate', {
        'isp_s': 'motor.isp', 'thrust_n': 'motor.thrust',
        'total_impulse_ns': 'motor.total_impulse',
        'expansion_ratio': 'motor.expansion_ratio'}) == 8


# --- istek kapıları ---------------------------------------------------------------
@pytest.mark.parametrize('change,code', [
    ({'motor_type': 'ramjet'}, 'invalid_motor_type'),
    ({'request': {}}, 'invalid_base_request'),
    ({'axes': []}, 'invalid_sweep_axes'),
    ({'axes': [{'field': 'density', 'values': [1, 2]}]},
     'unknown_sweep_variable'),
    ({'axes': [{'field': 'grain_length'}]}, 'sweep_interval_not_supplied'),
    ({'axes': [{'field': 'grain_length', 'start': 1, 'end': float('nan'),
                'steps': 3}]}, 'sweep_interval_not_supplied'),
    ({'axes': [{'field': 'grain_length', 'start': 5, 'end': 5,
                'steps': 3}]}, 'degenerate_sweep_interval'),
    ({'axes': [{'field': 'grain_length', 'start': 1, 'end': 2,
                'steps': 500}]}, 'invalid_sweep_steps'),
    ({'axes': [{'field': 'grain_count', 'values': [1, 2.5]}]},
     'invalid_sweep_values'),
    ({'axes': [{'field': 'grain_length', 'start': 1, 'end': 2, 'steps': 50},
               {'field': 'core_diameter', 'start': 1, 'end': 2,
                'steps': 50}]}, 'too_many_sweep_points'),
    ({'axes': [{'field': 'throat_diameter', 'values': [18, 19]},
               {'field': 'chamber_pressure', 'values': [30, 40]}]},
     'conflicting_sweep_axes'),
    ({'hold': 'free'}, 'invalid_hold'),
    ({'limits': {'max_pressure_bar': -1}}, 'invalid_limits'),
])
def test_bad_request_starts_no_job(change, code):
    body = dict({'motor_type': 'solid', 'request': {'grain_length': 360},
                 'axes': [{'field': 'grain_length', 'values': [300, 400]}]},
                **change)
    answer = app.test_client().post(
        '/api/parametric-sweeps', data=json.dumps(body),
        content_type='application/json')
    assert answer.status_code == 422
    assert answer.get_json()['error'] == code


def test_capabilities_read_the_programs_own_bands():
    body = app.test_client().get(
        '/api/parametric-sweeps/capabilities').get_json()
    from hrma.data.propellants_db import PROPELLANTS
    from hrma.validation.motor_validation import FORM_LIMITS
    table = {v['field']: v for v in body['motors']['solid']['variables']}
    assert table['chamber_pressure']['accepted_range'] == list(
        FORM_LIMITS['solid']['chamber_pressure'][:2])
    assert table['propellant_type']['choices'] == list(PROPELLANTS)
    assert table['throat_diameter']['solved_with'] == 'chamber_pressure'
    assert {'grain_length', 'core_diameter', 'outer_diameter', 'grain_count',
            'throat_diameter', 'expansion_ratio', 'initial_temp',
            'propellant_type', 'case_thickness'} <= set(table)


# --- T2, T6, T7: iş süreci ----------------------------------------------------------
def start(client, base, steps, **extra):
    answer = client.post('/api/parametric-sweeps', json=dict({
        'motor_type': 'solid', 'request': base,
        'axes': [{'field': 'throat_diameter', 'start': 17, 'end': 21,
                  'steps': steps}]}, **extra))
    assert answer.status_code == 202, answer.get_json()
    return answer.get_json()


def wait(client, job, until=lambda s: False, limit_s=150):
    seen, deadline = [], time.monotonic() + limit_s
    while time.monotonic() < deadline:
        status = client.get(job['poll_url']).get_json()
        seen.append(status)
        if status['state'] != 'running' or until(status):
            return seen
        time.sleep(0.05)
    raise AssertionError('iş bitmedi: %r' % seen[-1])


def test_job_counts_points_and_repeats_itself(solid_base):
    client = app.test_client()
    motor = direct('/calculate_solid', solid_base, {}).get_json()
    bodies = []
    for _ in range(2):
        job = start(client, solid_base, 9, source_identity=motor['identity'])
        seen = wait(client, job)
        assert seen[-1]['state'] == 'done', seen[-1]
        counts = [s['progress']['done'] for s in seen
                  if s['progress'] and s['progress']['stage'] == 'points']
        assert counts == sorted(counts) and counts[-1] == 9
        assert seen[-1]['progress']['total'] == 9
        bodies.append(client.get(job['result_url']).get_data())
    assert bodies[0] == bodies[1]
    result = json.loads(bodies[0])
    assert result['base_matches_source'] is True
    assert len(result['points']) == 9
    # İş süreci ile bu süreç aynı sayıları verir.
    here = run(solid_base, [{'field': 'throat_diameter', 'start': 17,
                             'end': 21, 'steps': 9}])
    assert [p['outputs'] for p in result['points']] \
        == [p['outputs'] for p in here['points']]


def test_cancel_kills_the_process(solid_base):
    from hrma.utils.job_process import group_pids
    client = app.test_client()
    job = start(client, solid_base, 101)
    wait(client, job, until=lambda s: s['progress']
         and s['progress']['stage'] == 'points' and s['progress']['done'] >= 2)
    from hrma import api_tarama
    pid = api_tarama._jobs[job['job_id']].process.pid
    began = time.monotonic()
    assert client.post(job['cancel_url'], json={}).get_json()[
        'cancel_requested'] is True
    assert wait(client, job)[-1]['state'] == 'cancelled'
    assert time.monotonic() - began <= 5.0
    assert not group_pids(pid)
    assert client.get(job['result_url']).status_code == 409

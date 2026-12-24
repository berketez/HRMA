# -*- coding: utf-8 -*-
"""Oda içi akış işleri (Flask Blueprint): enjektör yüzünden boğaza.

Uçlar:
  GET  /api/chamber-flow-jobs/capabilities  → çekirdek var mı, düzeyler, sınırlar
  POST /api/chamber-flow-jobs               → 202 {job_id, poll_url, …}
  GET  /api/chamber-flow-jobs/<id>          → durum, Newton adımı, kalıntı
  POST /api/chamber-flow-jobs/<id>/cancel   → süreç öldürülür
  GET  /api/chamber-flow-jobs/<id>/result   → sonuç gövdesi

Hesap ``hrma.cfd.chamber_post.solve_chamber``dadır ve ayrı süreçte koşar
(``job_process``). Buradaki kod sayı üretmez: modülün özetini aynen taşır,
alanları ``FIELD_DIGITS`` anlamlı basamağa yuvarlar.

Sayaç Newton'un kendi adımıdır; kaç adım süreceği bilinmediği için toplam,
kesir ve kalan süre yayımlanmaz.

YAKINSAMAYAN KOŞU sonuç taşımaz: ``summary``, ``mixing_cases`` ve ``stations``
boştur, alan yalnız ``converged: false`` damgasıyla gider.

DUVAR ISISI YAYIMLANMAZ: TUM deneyinde tutmadı (``VALIDATION``).
"""

import math
import secrets
import threading
import time

from flask import Blueprint, jsonify, request

from hrma.mesh import stale_gate
from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_oda = Blueprint('api_oda', __name__)

PREFIX = '/api/chamber-flow-jobs'
SCHEMA = 'hrma-chamber-flow/1'
#: Newton'un süre bütçesi [s]. Ölçülen (M4 Max, 2 iş parçacığı, yüklü makine;
#: docs/scofield/raw/OH/V310/bagla-oda/ag_duyarliligi.txt): kaba 16–25 s, orta
#: 31–62 s, ince 78–175 s. Sınır yavaş makine payıyla konmuştur; çözücü daha önce
#: kendi durur.
TIME_BUDGET_S = {'coarse': 600.0, 'medium': 1500.0, 'fine': 3000.0}
#: Süreç sınırı = bütçe + açılış, CEA tablosu, karışım çözümleri ve yazma payı.
OVERHEAD_S = 300.0
#: Bellek sınırı [bayt]; ölçülen tepe kaba 360 MB, orta 475 MB, ince 694 MB
#: (docs/scofield/raw/OH/V310/bagla-oda/uc_olcumu.txt).
MEMORY_LIMIT_BYTES = {'coarse': 2 * 1024 ** 3, 'medium': 3 * 1024 ** 3,
                      'fine': 4 * 1024 ** 3}
TIME_POINTS = ('start', 'end')
#: Türbülanslı Schmidt sayısının kabul edilen aralığı (HRMA sınırı).
SCHMIDT_RANGE = (0.3, 1.5)
JOB_THREADS = 2
#: Aynı anda tek koşu: iki iş parçacığını doldurur.
MAX_RUNNING = 1
MAX_FINISHED = 4
#: Bu süre durumu sorulmayan iş sahipsizdir; yeni iş istenince durdurulur
#: (gizli sekmenin zamanlayıcısı dakikada bire iner, bkz. ``api_gerilme``).
ABANDONED_S = 90.0
#: Alanların anlamlı basamağı: bağıl fark en çok 5e-6.
FIELD_DIGITS = 6

#: TUM tek elemanlı GCH4/GOX odası (20 bar), ürünün kullandığı ısı bölgesi kipi.
#: Kayıt: data/cfd_referans/chamber/{hukum,tum_kaba_sc0.7}.json; ölçülen basınç
#: data/cfd_reaktif/deney/tum_tek_eleman.json, son sensör. Sayılar kayda testle bağlıdır.
VALIDATION = {
    'case': 'tum_single_element', 'grid': [90, 38],
    'schmidt_turbulent': 0.7,
    'pressure_profile_error': 0.02792080145019371,
    'pressure_profile_limit': 0.03,
    'end_pressure_bar': 19.029745672308938,
    'end_pressure_measured_bar': 18.237,
    #: aynı deney, yanma karışmayla sınırlı kipte (üründe sunulmuyor)
    'end_pressure_mixing_limited_bar': 14.706504756886636,
    'wall_heat_ratio': 4.865245187765755,
    'wall_heat_published': False,
    'pressure_level_published': 'indicative_only'}


class RequestRefused(ValueError):
    """İstek koşulmadı. ``code`` makine okur; metin iki dildedir."""

    def __init__(self, code, text_tr, text_en, field=None):
        super().__init__(text_en)
        self.code, self.field = code, field
        self.text_tr, self.text_en = text_tr, text_en


# ---------------------------------------------------------------------------
# Girdi kapısı (süreç açmadan)
# ---------------------------------------------------------------------------
def parse_options(body):
    """``level``, ``time_point``, ``schmidt``; hatalı değer adıyla döner."""
    level = body.get('level', 'coarse')
    if level not in TIME_BUDGET_S:
        names = ', '.join(TIME_BUDGET_S)
        raise RequestRefused('bad_level', f'ağ düzeyi şunlardan biri olmalı: {names}',
                             f'level must be one of: {names}', 'level')
    point = body.get('time_point') or 'start'
    if point not in TIME_POINTS:
        raise RequestRefused('bad_time', "an 'start' ya da 'end' olmalı",
                             "time_point must be 'start' or 'end'", 'time_point')
    schmidt = body.get('schmidt')
    if schmidt is None:
        from hrma.cfd.chamber_core import SCHMIDT_TURBULENT
        schmidt = SCHMIDT_TURBULENT
    low, high = SCHMIDT_RANGE
    if (isinstance(schmidt, bool) or not isinstance(schmidt, (int, float))
            or not low <= schmidt <= high):
        raise RequestRefused(
            'bad_schmidt', f'türbülanslı Schmidt sayısı {low} ile {high} arasında olmalı',
            f'the turbulent Schmidt number must be between {low} and {high}', 'schmidt')
    return {'level': level, 'time_point': point, 'schmidt': float(schmidt)}


def check_motor(response, time_point='start'):
    """Motor türü; ağ, halka ve gaz kurulamıyorsa modülün kendi adlı hatası."""
    from hrma.cfd import chamber_core, chamber_grid
    from hrma.cfd.chamber_post import motor_of
    motor, kind = motor_of(response)
    chamber_core.ChamberGas.from_motor(motor, kind)
    if kind == 'liquid':
        chamber_grid.liquid_geometry(motor)
        chamber_grid.liquid_bands(motor)
    else:
        chamber_grid.hybrid_geometry(motor, float(time_point == 'end'))
        chamber_grid.hybrid_bands(motor)
    return kind


# ---------------------------------------------------------------------------
# İş sürecinin içi
# ---------------------------------------------------------------------------
def _clean(value):
    """numpy → liste; NaN ve sonsuz → ``None``. Sayı yuvarlanmaz."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if hasattr(value, 'tolist'):
        value = value.tolist()
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _field(array):
    if array is None:
        return None
    return [[float(f'{v:.{FIELD_DIGITS}g}') if math.isfinite(v) else None
             for v in row] for row in array.tolist()]


def _stream_share(fields):
    """Eksenden hücre merkezine kadar akan debinin toplama oranı (akım işlevi)."""
    import numpy as np
    r = fields['r_nodes_m']
    ring = np.pi * (r[:, 1:] ** 2 - r[:, :-1] ** 2)
    flow = (fields['density_kg_m3'] * fields['velocity_z_m_s']
            * 0.5 * (ring[1:] + ring[:-1]))
    outer = np.cumsum(flow, axis=1)
    return (outer - 0.5 * flow) / outer[:, -1:]


def _criteria(convergence):
    """Yakınsama ölçütleri: ölçülen değer ve çözücünün kendi sınırı."""
    from hrma.cfd import chamber_core, mixture_fraction
    mixture = convergence.get('mixture') or {}
    rows = (('residual', convergence.get('residual'), chamber_core.RESIDUAL_TOL),
            ('mass_balance', convergence.get('mass_balance'),
             chamber_core.BALANCE_TOL),
            ('mixture_change', mixture.get('change'), mixture_fraction.Z_TOL),
            ('mixture_balance', mixture.get('balance'),
             mixture_fraction.Z_BALANCE))
    return [{'id': name, 'value': value, 'limit': limit,
             'met': isinstance(value, (int, float)) and abs(value) <= limit}
            for name, value, limit in rows]


def package(block, options, time_budget_s):
    """``solve_chamber`` bloğu → JSON gövdesi. Yakınsamadıysa sonuç alanları boş."""
    ok = block['status'] == 'ok'
    fields = block.get('fields')
    out = {k: _clean(block.get(k)) for k in (
        'status', 'basis', 'source', 'warnings', 'not_modelled', 'notes',
        'rings', 'geometry', 'equilibrium_table')}
    convergence = {k: _clean(v) for k, v in block['convergence'].items()
                   if k != 'log'}
    log = block['convergence'].get('log') or []
    if log and 'iterations' not in convergence:      # Newton adımı kabul edilmedi
        convergence.update(iterations=log[-1].get('step'),
                           residual=_clean(log[-1].get('residual')))
    convergence['criteria'] = _criteria(convergence)
    convergence['time_budget_s'] = time_budget_s
    convergence['stopped_by_time'] = bool(
        not ok and (convergence.get('flow_seconds') or 0.0) > time_budget_s)
    out.update(
        schema=SCHEMA, motor_type=(block.get('notes') or {}).get('motor_type'),
        inputs=options, validation=VALIDATION, convergence=convergence,
        summary=_clean(block['summary']) if ok else None,
        mixing_cases=_clean(block.get('mixing_cases')) if ok else None,
        stations=_clean(block.get('stations')) if ok else None,
        summary_status='ok' if ok else 'not_converged', field=None)
    if fields is not None:
        speed = (fields['velocity_z_m_s'] ** 2
                 + fields['velocity_r_m_s'] ** 2) ** 0.5
        out['field'] = {
            'converged': ok, 'digits': FIELD_DIGITS,
            'z_nodes_m': _field(fields['z_nodes_m'][:, :1].T)[0],
            'r_nodes_m': _field(fields['r_nodes_m']),
            'velocity_m_s': _field(speed),
            'stream_share': _field(_stream_share(fields)),
            **{k: _field(fields[k]) for k in (
                'velocity_z_m_s', 'temperature_flow_k', 'temperature_eq_k',
                'mixture_fraction', 'of_ratio')}}
    return out


def run_job(response, options, source_identity=None, progress=None):
    """İŞ SÜRECİNDE: koşu, gövde, kimlik."""
    from hrma import cfd_native
    from hrma.cfd.chamber_post import ChamberInputError, solve_chamber
    from hrma.utils import result_identity
    budget = TIME_BUDGET_S[options['level']]
    if progress is not None:
        progress('prepare')
    try:
        block = solve_chamber(
            response, options['level'], seconds=budget,
            time_point=options['time_point'], schmidt=options['schmidt'],
            threads=JOB_THREADS, progress=progress)
    except ChamberInputError as exc:
        return {'http_status': 422, 'result': _refusal_body(exc)}
    except cfd_native.NotAvailable as exc:
        return {'http_status': 501, 'result': {
            'status': 'error', 'error': 'native_core_missing',
            'message': str(exc)}}
    result = package(block, options, budget)
    result['source_identity'] = source_identity
    result_identity.attach_identity(
        result, 'chamber_flow', dict(options),
        **({'parent': source_identity} if source_identity else {}))
    return {'http_status': 200, 'result': result}


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, options, process, source):
        self.id = secrets.token_hex(12)
        self.options, self.process, self.source_identity = options, process, source
        self.created = self.seen = time.monotonic()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING


_jobs = {}
_jobs_lock = threading.Lock()


def _start(response, options, source):
    """Yeni iş; yer yoksa ``None``."""
    level = options['level']
    with _jobs_lock:
        for job in _jobs.values():
            if (not job.finished()
                    and time.monotonic() - job.seen > ABANDONED_S):
                job.process.cancel()
                job.process.wait(5.0)
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for old in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[old.id]
        if sum(1 for j in _jobs.values() if not j.finished()) >= MAX_RUNNING:
            return None
        process = ProcessJob(
            'hrma.api_oda:run_job',
            {'response': response, 'options': options,
             'source_identity': source},
            timeout_s=TIME_BUDGET_S[level] + OVERHEAD_S, threads=JOB_THREADS,
            memory_limit_bytes=MEMORY_LIMIT_BYTES[level])
        job = _Job(options, process, source)
        _jobs[job.id] = job
    return job


def _find(job_id):
    with _jobs_lock:
        return _jobs.get(job_id)


def _error(code, message, http, **more):
    return jsonify(dict({'status': 'error', 'error': code,
                         'message': message}, **more)), http


def _refusal_body(exc):
    return {'status': 'error', 'error': exc.code,
            'field': getattr(exc, 'field', None), 'message': exc.text_en,
            'reasons': {'tr': exc.text_tr, 'en': exc.text_en}}


def _unknown():
    return _error('unknown_chamber_job',
                  'Unknown or expired chamber flow job id.', 404)


def _status(job):
    report = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'state': report['state'],
            'elapsed_s': report['elapsed_s'],
            'time_limit_s': report['timeout_s'],
            'memory_limit_bytes': report['memory_limit_bytes'],
            'peak_memory_bytes': report['peak_memory_bytes'],
            'progress': report['progress'], 'message': report['message'],
            'options': job.options, 'source_identity': job.source_identity}


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_oda.route(PREFIX + '/capabilities', methods=['GET'])
def capabilities():
    """Çekirdek var mı, düzeyler, sınırlar. Çekirdek burada YÜKLENMEZ."""
    import importlib.util
    from hrma import cfd_native
    name, source = cfd_native.CORES['cfd']
    present = importlib.util.find_spec(name) is not None or any(
        (cfd_native._ROOT / source / 'build' / cfd_native._yapi() / 'site')
        .glob(name + '.*'))
    return jsonify({
        'status': 'success', 'available': present,
        'code': None if present else 'native_core_missing',
        'motor_types': ['liquid', 'hybrid'], 'max_running': MAX_RUNNING,
        'time_points': list(TIME_POINTS), 'schmidt_range': list(SCHMIDT_RANGE),
        'validation': VALIDATION,
        'levels': {k: {'time_budget_s': v, 'time_limit_s': v + OVERHEAD_S,
                       'memory_limit_bytes': MEMORY_LIMIT_BYTES[k]}
                   for k, v in TIME_BUDGET_S.items()}})


@api_oda.route(PREFIX, methods=['POST'])
def start_job():
    """Gövde: ``{'results': <motor yanıtı>, 'level', 'time_point', 'schmidt'}``."""
    from hrma import cfd_native
    from hrma.cfd.chamber_grid import ChamberInputError
    from hrma.utils import result_identity
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error('invalid_request_body', 'A JSON object is required.', 400)
    results = body.get('results')
    if not isinstance(results, dict) or not results:
        return _error('results_required', 'The motor result is required.', 400,
                      field='results')
    try:
        options = parse_options(body)
    except RequestRefused as exc:
        return jsonify(_refusal_body(exc)), 400
    problems = stale_gate.check_motor(results)
    if problems:
        answer, http = stale_gate.refusal(problems)
        return jsonify(answer), http
    try:
        kind = check_motor(results, options['time_point'])
    except ChamberInputError as exc:
        return jsonify(_refusal_body(exc)), 422
    if kind == 'liquid':
        options['time_point'] = None           # sıvıda an seçimi yok
    if not cfd_native.available('cfd'):
        return _error('native_core_missing', cfd_native.reason('cfd'), 501)
    try:
        job = _start(results, options, result_identity.identity_of(results))
    except (JobProcessError, OSError) as exc:
        return _error('chamber_job_not_started', str(exc), 500)
    if job is None:
        return _error('chamber_jobs_busy', 'A chamber flow run is already in '
                      'progress. Stop it or wait for it.', 503,
                      max_running=MAX_RUNNING)
    url = f'{PREFIX}/{job.id}'
    return jsonify({'status': 'queued', 'job_id': job.id, 'poll_url': url,
                    'cancel_url': url + '/cancel', 'result_url': url + '/result',
                    'time_limit_s': job.process.timeout_s}), 202


@api_oda.route(PREFIX + '/<job_id>', methods=['GET'])
def job_status(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    job.seen = time.monotonic()
    return jsonify(_status(job))


@api_oda.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel_job(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    requested = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(requested)))


@api_oda.route(PREFIX + '/<job_id>/result', methods=['GET'])
def job_result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    if not job.finished():
        return jsonify(dict(_status(job), status='error',
                            error='chamber_job_running')), 409
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        return _error('chamber_job_' + exc.code, str(exc),
                      409 if exc.code == job_process.STATE_CANCELLED else 500,
                      state=exc.code)
    return jsonify(answer['result']), answer['http_status']

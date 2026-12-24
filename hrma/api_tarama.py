"""Parametrik tarama uçları: katı, sıvı ve hibrit motor (Flask Blueprint).

Uçlar:
  GET  /api/parametric-sweeps/capabilities  → değişkenler, çıktılar, sınırlar
  POST /api/parametric-sweeps               → 202 {job_id, poll_url, …}
  GET  /api/parametric-sweeps/<id>          → durum, gerçek sayaç, geçen süre
  POST /api/parametric-sweeps/<id>/cancel   → süreç öldürülür
  GET  /api/parametric-sweeps/<id>/result   → sonuç gövdesi

İş biçimi ``/api/analysis-jobs`` (``hrma/api_akis.py``) ile aynıdır: ekrandaki
iş okuyucusu ikisini de okur. Hesap ``hrma/analysis/parametric_solid.py``dedir
ve ayrı süreçte koşar (``hrma.utils.job_process``). Sayaç BİTEN nokta
sayısıdır; süreden kestirim yapılmaz.

Eşzamanlı iş, iş parçacığı ve süre sınırları ``api_akis``tan okunur (tek
kaynak). En büyük tarama 441 noktadır.
"""

import secrets
import threading
import time

from flask import Blueprint, jsonify, request

from hrma.analysis import parametric_solid
from hrma.api_akis import (JOB_THREADS, MAX_FINISHED, MAX_RUNNING,
                           TIME_LIMIT_S)
from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_tarama = Blueprint('api_tarama', __name__)

PREFIX = '/api/parametric-sweeps'

_jobs = {}
_lock = threading.Lock()


class _Job:
    def __init__(self, process, motor_type, source_identity):
        self.id = secrets.token_hex(12)
        self.process = process
        self.motor_type = motor_type
        self.source_identity = source_identity
        self.created = time.monotonic()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING


def _prune():
    done = sorted((j for j in _jobs.values() if j.finished()),
                  key=lambda j: j.created)
    for job in done[:max(0, len(done) - MAX_FINISHED)]:
        del _jobs[job.id]


def _find(job_id):
    with _lock:
        return _jobs.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_analysis_job',
                    'message': 'Unknown or expired analysis job id.',
                    'job_id': str(job_id)[:64]}), 404


def _status(job):
    report = job.process.report()
    return {
        'status': 'success', 'job_id': job.id, 'kind': 'parametric_sweep',
        'motor_type': job.motor_type, 'state': report['state'],
        'elapsed_s': report['elapsed_s'],
        'time_limit_s': report['timeout_s'], 'progress': report['progress'],
        'peak_memory_bytes': report['peak_memory_bytes'],
        'message': report['message'],
        'source_identity': job.source_identity,
    }


@api_tarama.route(PREFIX + '/capabilities', methods=['GET'])
def capabilities():
    return jsonify({
        'status': 'success', 'schema': parametric_solid.SWEEP_SCHEMA,
        'motors': parametric_solid.describe(),
        'holds': list(parametric_solid.HOLDS),
        'max_points_per_axis': parametric_solid.MAX_POINTS_PER_AXIS,
        'max_points_total': parametric_solid.MAX_POINTS_TOTAL,
        'max_running': MAX_RUNNING, 'time_limit_s': TIME_LIMIT_S})


@api_tarama.route(PREFIX, methods=['POST'])
def start_sweep():
    """Gövde: ``{motor_type, request, axes, hold?, limits?, source_identity?}``.

    ``request`` motorun kendi hesap gövdesidir. ``axes``: bir ya da iki
    ``{field, start, end, steps}`` (ya da ``{field, values}``). İstek bozuksa
    iş açılmadan 422 döner.
    """
    body = request.get_json(silent=True)
    try:
        definition = parametric_solid.parse_request(body)
    except parametric_solid.SweepRequestError as exc:
        return jsonify(exc.body()), 422
    source = None
    if body.get('source_identity') is not None:
        from hrma.utils import result_identity
        source = result_identity.identity_of(body['source_identity'])
        if source is None:
            return jsonify({
                'status': 'error', 'error': 'invalid_source_identity',
                'field': 'source_identity',
                'message': ('The motor identity block is incomplete or was '
                            'altered; recalculate the motor.')}), 400
    with _lock:
        _prune()
        running = sum(1 for j in _jobs.values() if not j.finished())
        if running >= MAX_RUNNING:
            return jsonify({
                'status': 'error', 'error': 'analysis_jobs_busy',
                'running': running, 'max_running': MAX_RUNNING,
                'message': (f'{running} sweeps are already running (limit '
                            f'{MAX_RUNNING}). Stop one or wait for it.')}), 503
        try:
            process = ProcessJob(
                'hrma.analysis.parametric_solid:run_job',
                {'body': {k: body.get(k) for k in (
                    'motor_type', 'request', 'axes', 'hold', 'limits')},
                 'source_identity': source},
                timeout_s=TIME_LIMIT_S, threads=JOB_THREADS)
        except JobProcessError as exc:
            return jsonify({'status': 'error', 'error': exc.code,
                            'message': str(exc)}), 500
        job = _Job(process, definition['motor_type'], source)
        _jobs[job.id] = job
    url = f'{PREFIX}/{job.id}'
    return jsonify({
        'status': 'queued', 'job_id': job.id, 'kind': 'parametric_sweep',
        'poll_url': url, 'cancel_url': url + '/cancel',
        'result_url': url + '/result', 'field_url': None,
        'time_limit_s': TIME_LIMIT_S}), 202


@api_tarama.route(PREFIX + '/<job_id>', methods=['GET'])
def sweep_status(job_id):
    job = _find(job_id)
    return _unknown(job_id) if job is None else jsonify(_status(job))


@api_tarama.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel_sweep(job_id):
    """Süreci öldürür; durum ``cancelled`` olunca süreç yoktur."""
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    requested = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(requested)))


@api_tarama.route(PREFIX + '/<job_id>/result', methods=['GET'])
def sweep_result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    if not job.finished():
        return jsonify(dict(_status(job), status='error',
                            error='analysis_job_running')), 409
    try:
        return jsonify(job.process.result())
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': 'analysis_job_' + exc.code,
                        'state': exc.code, 'message': str(exc)}), (
                            409 if exc.code == job_process.STATE_CANCELLED
                            else 500)

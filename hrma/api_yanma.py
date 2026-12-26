# -*- coding: utf-8 -*-
"""Yanmalı akış işleri (Flask Blueprint): hibrit port ve TUM tek elemanı.

Uçlar:
  GET  /api/combustion-jobs/capabilities    → çekirdek var mı, vakalar, düzeyler
  POST /api/combustion-jobs                 → 202 {job_id, poll_url, …}
  GET  /api/combustion-jobs/<id>            → durum, adım, kalıntı, kapanışlar
  POST /api/combustion-jobs/<id>/cancel     → süreç öldürülür
  GET  /api/combustion-jobs/<id>/field      → alan (koşarken ARA alan)
  GET  /api/combustion-jobs/<id>/result     → sonuç gövdesi
  GET  /api/combustion-jobs/samples/<vaka>  → kayıtlı örnek (motorun değil)

Hesap ``hrma.cfd_native.reactive``te, ayrı süreçte (``job_process``). Koşu
dakikalar sürer; sayaç çözücünün kendi adımıdır, toplam bilinmediği için kesir
ve kalan süre yayımlanmaz.

ARA ALAN. İş süreci her dilimde alanı tek dosyaya atomik yazar; koşan işte
``/field`` onu ``converged: false, final: false`` damgasıyla döndürür.

GERİLEME HIZI yayımlanmaz (karar 22 Ara 2026 21:55).
"""

import json
import os
import secrets
import shutil
import tempfile
import threading
import time

from flask import Blueprint, Response, jsonify, request

from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_yanma = Blueprint('api_yanma', __name__)

PREFIX = '/api/combustion-jobs'
#: Süreç süre sınırı [s]: ince düzeyin bütçesi (7200 s) + açılış ve yazma payı.
TIME_LIMIT_S = 7800.0
#: Aynı anda tek yanma koşusu: iki iş parçacığını dakikalarca doldurur.
MAX_RUNNING = 1
MAX_FINISHED = 4


# ---------------------------------------------------------------------------
# İş sürecinin içi
# ---------------------------------------------------------------------------
def run_job(request_body, field_path, source_identity=None, progress=None):
    """İŞ SÜRECİNDE: koşu + kimlik."""
    from hrma.cfd_native import reactive
    from hrma.utils import result_identity
    if progress is not None:
        progress('load')
    result = reactive.run(request_body, field_path=field_path,
                          progress=progress)
    if result['status'] == 'rejected':
        code = result['refused']['code']
        return {'http_status': 501 if code.startswith('native_core') else 422,
                'result': result}
    result['source_identity'] = source_identity
    result_identity.attach_identity(
        result, 'combustion_cfd', dict(request_body),
        **({'parent': source_identity} if source_identity else {}))
    return {'http_status': 200, 'result': result}


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, case, process, folder, source_identity):
        self.id = secrets.token_hex(12)
        self.case, self.process, self.folder = case, process, folder
        self.source_identity = source_identity
        self.created = time.monotonic()
        self._field = None
        self._lock = threading.Lock()

    @property
    def field_path(self):
        return os.path.join(self.folder, 'field.json')

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING

    def field(self):
        """Koşarken son ara alan; bitince son alan (iş dizini silinir)."""
        with self._lock:
            if self._field is not None:
                return self._field
            done = self.finished()
            try:
                with open(self.field_path, 'rb') as handle:
                    data = handle.read()
            except OSError:
                data = None
            if done:
                self._field = data or b''
                shutil.rmtree(self.folder, ignore_errors=True)
            return data

    def drop(self):
        self.process.cancel()
        shutil.rmtree(self.folder, ignore_errors=True)


_jobs = {}
_jobs_lock = threading.Lock()


class _Busy(RuntimeError):
    pass


def _start(body, source_identity):
    with _jobs_lock:
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for old in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[old.id]
            old.drop()
        running = sum(1 for j in _jobs.values() if not j.finished())
        if running >= MAX_RUNNING:
            raise _Busy(running)
        folder = tempfile.mkdtemp(prefix='hrma-yanma-')
        try:
            process = ProcessJob(
                'hrma.api_yanma:run_job',
                {'request_body': body,
                 'field_path': os.path.join(folder, 'field.json'),
                 'source_identity': source_identity},
                timeout_s=TIME_LIMIT_S, threads=2)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        job = _Job(body.get('case'), process, folder, source_identity)
        _jobs[job.id] = job
    return job


def _find(job_id):
    with _jobs_lock:
        return _jobs.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_combustion_job',
                    'message': 'Unknown or expired combustion job id.',
                    'job_id': str(job_id)[:64]}), 404


def _status(job):
    report = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'case': job.case,
            'state': report['state'], 'elapsed_s': report['elapsed_s'],
            'time_limit_s': report['timeout_s'],
            'progress': report['progress'], 'message': report['message'],
            'source_identity': job.source_identity}


# ---------------------------------------------------------------------------
# Kayıtlı örnek
# ---------------------------------------------------------------------------
#: Kayıt dosyası ve özeti; yerleri ``reactive.record_path``.
SAMPLES = {
    'hybrid_port': ('port_36x44_sa_alan.npz', 'port_36x44_sa.json'),
    'reference_element': ('tum_72x48_sa_alan.npz', None),
}


def load_sample(case):
    """Kayıtlı koşu → ekranın okuduğu alan ve özet. Yoksa ``None``.

    Hiçbir sayı yeniden hesaplanmaz: alanlar kayıttan, kapanışlar kaydın kendi
    özetinden okunur. Yanıt ``sample: true`` taşır; motorun sonucu değildir.
    """
    import numpy as np
    from hrma.chemistry import load_mechanism
    from hrma.cfd_native import reactive as rx
    name, summary_name = SAMPLES[case]
    path = rx.record_path(name)
    if path is None:
        return None
    with np.load(path) as saved:
        data = {k: np.array(saved[k]) for k in ('Z', 'R', 'T', 'Y', 'adim')}
    mechanism = (rx.PORT_MECHANISM if case == 'hybrid_port'
                 else rx.ELEMENT_MECHANISM)
    doc = load_mechanism(mechanism)
    names = [s['name'] for s in doc['species']]
    weight = {e['symbol']: float(e['weight']) for e in doc['elements']}
    mass = {s['name']: sum(n * weight[e] for e, n in s['composition'].items())
            for s in doc['species']}
    carbon = np.array([s['composition'].get('C', 0) * weight['C']
                       / mass[s['name']] for s in doc['species']])
    port = case == 'hybrid_port'
    fuel, oxidizer = ('C2H4', 'N2O') if port else ('CH4', 'O2')
    mix = data['Y'] @ carbon / carbon[names.index(fuel)]
    z_st = 1.0 / (1.0 + (6.0 if port else 2.0) * mass[oxidizer] / mass[fuel])
    wall = data['R'][:, -1]
    verdict = rx.validation(case)
    if port:
        info = rx._json(rx.record_path(summary_name) or '') or {}
        closure = {'mass': info.get('kutle_dengesi'),
                   'element': info.get('karbon_dengesi')}
        inputs = {'chamber_pressure_pa': info.get('P0_Pa'),
                  'oxidizer_flux_kg_m2_s': info.get('G_ox'),
                  'port_diameter_m': float(2 * wall[0]),
                  'grain_length_m': float(data['Z'][-1, 0]),
                  'fuel': 'htpb', 'oxidizer': 'n2o'}
    else:
        record = rx._json(rx._DATA / 'sonuc' / rx.VALIDATION_RECORD) or {}
        run_ = (record.get('kosular') or {}).get('orta') or {}
        closure = {'mass': run_.get('S1'), 'element': run_.get('S2')}
        inputs = {'chamber_pressure_pa': 20.0e5}
    known = all(isinstance(v, (int, float)) for v in closure.values())
    converged = known and all(abs(closure[k]) <= rx.LIMITS[k] for k in closure)
    Y = data['Y']

    def pick(name_):
        return Y[..., names.index(name_)]
    field = {
        'schema': rx.FIELD_SCHEMA, 'case': case, 'converged': bool(converged),
        'final': True, 'step': int(data['adim']), 'sample': True,
        'frame': {'axis': '+z along the flow', 'origin': (
            'port inlet' if port else 'injector face'), 'length_unit': 'm'},
        'z_nodes_m': rx._rounded(data['Z'][:, 0], 9),
        'wall_radius_nodes_m': rx._rounded(wall, 9),
        'eta_nodes': rx._rounded(data['R'][0] / wall[0], 9),
        'temperature_k': rx._rounded(data['T'], 1),
        'fuel': rx._rounded(pick(fuel), 6),
        'oxidizer': rx._rounded(pick(oxidizer), 6),
        'products': rx._rounded(pick('H2O') + pick('CO2'), 6),
        'mixture_fraction': rx._rounded(mix, 6),
        'stoichiometric_mixture_fraction': z_st,
        'species': {'fuel': fuel, 'oxidizer': oxidizer,
                    'products': ['H2O', 'CO2']}}
    return {
        'schema': rx.SCHEMA, 'sample': True, 'case': case,
        'status': 'converged' if converged else 'not_converged',
        'maturity': rx.maturity(case, converged), 'inputs': inputs,
        'grid': {'axial': len(data['T']), 'radial': len(data['T'][0]),
                 'cells': int(data['T'].size)},
        'steps': int(data['adim']),
        'closure': {k: {'value': v, 'limit': rx.LIMITS[k],
                        'met': isinstance(v, (int, float))
                        and abs(v) <= rx.LIMITS[k]}
                    for k, v in closure.items()},
        'peak_k': float(data['T'].max()), 'mechanism': {
            'name': mechanism, 'species_count': len(names),
            'reaction_count': len(doc['reactions'])},
        'validation': verdict, 'record': path.name, 'field': field}


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_yanma.route(PREFIX + '/capabilities', methods=['GET'])
def capabilities():
    """Çekirdek var mı, düzeyler, örnekler. Çekirdek burada YÜKLENMEZ."""
    import importlib.util
    from hrma import cfd_native
    from hrma.cfd_native import reactive as rx
    name, source = cfd_native.CORES['cfd']
    present = importlib.util.find_spec(name) is not None or any(
        (cfd_native._ROOT / source / 'build' / cfd_native._yapi() / 'site')
        .glob(name + '.*'))
    return jsonify({
        'status': 'success', 'available': present,
        'code': None if present else 'native_core_missing',
        'max_running': MAX_RUNNING, 'time_limit_s': TIME_LIMIT_S,
        'fuels': sorted(rx.PORT_FUELS), 'oxidizers': list(rx.PORT_OXIDIZERS),
        'cases': {c: {'levels': {k: {'axial': v[0], 'radial': v[1],
                                     'time_budget_s': rx.TIME_BUDGET_S[c][k]}
                                 for k, v in rx.LEVELS[c].items()},
                      'sample': rx.record_path(SAMPLES[c][0]) is not None,
                      'validation': rx.validation(c)} for c in rx.CASES}})


@api_yanma.route(PREFIX, methods=['POST'])
def start_job():
    """Gövde: ``{'request': {'case', 'level', …}, 'source_identity'}``."""
    from hrma.cfd_native import reactive
    body = request.get_json(silent=True)
    inner = body.get('request') if isinstance(body, dict) else None
    try:
        reactive.parse(inner)            # hatalı girdi süreç açmadan döner
    except reactive.RunRefused as exc:
        bad = exc.code in ('invalid_input', 'missing_input')
        return jsonify({'status': 'error', 'error': exc.code,
                        'field': exc.field, 'message': str(exc)}), (
                            400 if bad else 422)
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
    try:
        job = _start(inner, source)
    except _Busy:
        return jsonify({
            'status': 'error', 'error': 'combustion_jobs_busy',
            'max_running': MAX_RUNNING,
            'message': ('A combustion run is already in progress. Stop it or '
                        'wait for it.')}), 503
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': exc.code,
                        'message': str(exc)}), 500
    url = f'{PREFIX}/{job.id}'
    return jsonify({'status': 'queued', 'job_id': job.id, 'case': job.case,
                    'poll_url': url, 'cancel_url': url + '/cancel',
                    'result_url': url + '/result', 'field_url': url + '/field',
                    'time_limit_s': TIME_LIMIT_S}), 202


@api_yanma.route(PREFIX + '/<job_id>', methods=['GET'])
def job_status(job_id):
    job = _find(job_id)
    return _unknown(job_id) if job is None else jsonify(_status(job))


@api_yanma.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel_job(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    requested = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(requested)))


@api_yanma.route(PREFIX + '/<job_id>/field', methods=['GET'])
def job_field(job_id):
    """Son alan. Damgası gövdededir: ``converged`` ve ``final``."""
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    data = job.field()
    if not data:
        return jsonify({'status': 'error', 'error': 'field_not_available',
                        'message': 'This run has not written a field yet.'}), 404
    return Response(data, mimetype='application/json',
                    headers={'Cache-Control': 'no-store'})


@api_yanma.route(PREFIX + '/<job_id>/result', methods=['GET'])
def job_result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    if not job.finished():
        return jsonify(dict(_status(job), status='error',
                            error='combustion_job_running')), 409
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': 'combustion_job_' + exc.code,
                        'state': exc.code, 'message': str(exc)}), (
                            409 if exc.code == job_process.STATE_CANCELLED
                            else 500)
    job.field()
    return jsonify(answer['result']), answer['http_status']


@api_yanma.route(PREFIX + '/samples/<case>', methods=['GET'])
def sample(case):
    """Kayıtlı örnek koşu. ``sample: true``; motorun sonucu DEĞİLDİR."""
    if case not in SAMPLES:
        return jsonify({'status': 'error', 'error': 'unknown_sample',
                        'message': f'No sample case {case!r:.60}.'}), 404
    document = load_sample(case)
    if document is None:
        return jsonify({'status': 'error', 'error': 'sample_not_installed',
                        'message': ('The saved example run is not in this copy '
                                    'of HRMA.')}), 404
    return Response(json.dumps(document, allow_nan=False),
                    mimetype='application/json')

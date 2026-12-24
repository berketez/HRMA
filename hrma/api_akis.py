"""Uzun akış ve gerilme hesaplarının iş uçları (karar K16; Flask Blueprint).

Uçlar:
  GET  /api/analysis-jobs/capabilities  → düzeyler, yerel çekirdek var mı
  POST /api/analysis-jobs               → 202 {job_id, poll_url, …}
  GET  /api/analysis-jobs/<id>          → durum, gerçek sayaç, geçen süre
  POST /api/analysis-jobs/<id>/cancel   → süreç öldürülür
  GET  /api/analysis-jobs/<id>/result   → sonuç gövdesi
  GET  /api/analysis-jobs/<id>/field    → 3B düğüm alanı (ham float32)

NEDEN. ``/api/cfd/nozzle``, ``/api/fea/structural``, ``/api/fea/thermal``
isteği hesap bitene kadar bekletiyordu; tarayıcıda "Durdur" sunucudaki çözümü
durdurmuyordu. Burada her iş ayrı süreçte koşar (``hrma.utils.job_process``).

ESKİ UÇLAR DEĞİŞMEZ. İş süreci eski ucun KENDİSİNİ çağırır ve yanıt gövdesini
bayt bayt saklar; ``/result`` aynı gövdeyi aynı HTTP koduyla döndürür.

SAYAÇ. Çözücüler ilerleme yayımlamıyor ve dosyalarına dokunulmuyor. İş süreci
çözücünün her yinelemede çağırdığı işlevi sarar ve sayacı çözücünün kendi yerel
değişkenlerinden OKUR (``_Counter``); hesaba değer yazmaz. Toplamı bilinmeyen
işte kesir yoktur, süreden kestirim yapılmaz.
"""

import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time

from flask import Blueprint, Response, jsonify, request

from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_akis = Blueprint('api_akis', __name__)

PREFIX = '/api/analysis-jobs'

#: İş türü → eski uç. Gövde o ucun gövdesidir; burada alan tanımlanmaz.
LEGACY = {
    'cfd': '/api/cfd/nozzle',
    'fea_structural': '/api/fea/structural',
    'fea_thermal': '/api/fea/thermal',
}
FLOW3D = 'flow3d'
#: Nozul cidar ısı akısı (``hrma.cfd.wall_heat``); hükmü ``wall_heat_gate`` verir.
WALL_HEAT = 'wall_heat'
KINDS = (*LEGACY, FLOW3D, WALL_HEAT)

#: Süre sınırı [s]. En uzun ölçülen eski iş 1364 s (``app.
#: CFD_VISCOUS_WORST_CASE_S``, standard + SA); sınır onun üstündedir.
TIME_LIMIT_S = 3600.0
#: Aynı anda koşan iş sayısı. Bir iş bir ya da iki çekirdeği doldurur;
#: kullanıcının makinesi kilitlenmesin diye ikiyle sınırlı.
MAX_RUNNING = 2
#: Bellekte tutulan bitmiş iş sayısı (en eskisi düşer).
MAX_FINISHED = 6
#: Bir işin BLAS/OpenMP iş parçacığı.
JOB_THREADS = 2
#: İlerleme satırları arası en kısa süre [s].
PROGRESS_INTERVAL_S = 0.2


# ---------------------------------------------------------------------------
# İş sürecinin içi
# ---------------------------------------------------------------------------
class _Counter:
    """Çözücü döngüsünün sayacını okur, ``progress``e seyrek yazar.

    Sarılan işlevler çağıranın çerçevesindeki yerel değişkenleri yalnız OKUR.
    ``finish`` son sayacı yazar: ekrandaki son sayı yanıttakiyle aynı olsun.
    """

    def __init__(self, progress):
        self._progress = progress
        self._last = 0.0
        self._history = None
        self._target = None
        self._done = 0
        self._run = 0
        self._solves = 0
        self._march = 0
        self._step = None

    def _due(self):
        now = time.monotonic()
        if now - self._last < PROGRESS_INTERVAL_S:
            return False
        self._last = now
        return True

    # -- CFD: her yinelemede bir kez ``steady._section_averages`` ----------
    def _cfd_line(self):
        self._progress('solve2d', self._done, None, {
            'run': self._run, 'target': self._target,
            'residual': (float(self._history[-1]) if self._history
                         else None)})

    def cfd(self, module):
        original = module._section_averages

        def counted(*args, **kwargs):
            local = sys._getframe(1).f_locals
            history = local.get('res_hist')
            if isinstance(history, list):
                if history is not self._history:
                    self._history = history          # yeni koşu (y⁺ döngüsü)
                    self._run += 1
                    self._target = local.get('tol_res')
                # Bütçe dolunca geçmişe bir ölçüm daha eklenir: sayaç
                # geçmişin boyu değil, çözücünün kendi 'it' değişkenidir.
                self._done = int(local['it'])
                if self._due():
                    self._cfd_line()
            return original(*args, **kwargs)
        module._section_averages = counted

    # -- yapısal FEA: çözülen her denklem takımı ---------------------------
    def structural(self, module):
        original = module.spsolve

        def counted(matrix, rhs, *args, **kwargs):
            self._progress('solve_mesh', self._solves + 1, None,
                           {'unknowns': int(matrix.shape[0])})
            self._solves += 1
            return original(matrix, rhs, *args, **kwargs)
        module.spsolve = counted

    # -- ısıl FEA: zaman adımı (toplamı bilinir) ---------------------------
    def _thermal_line(self):
        self._progress('time_step', *self._step, {'march': self._march})

    def thermal(self, module):
        original, counter = module.splu, self

        class Counted:
            def __init__(self, factor):
                self._factor = factor

            def solve(self, *args, **kwargs):
                local = sys._getframe(1).f_locals
                step, total = local.get('n'), local.get('S')
                if isinstance(step, int) and isinstance(total, int):
                    counter._step = (step + 1, total)
                    if counter._due():
                        counter._thermal_line()
                return self._factor.solve(*args, **kwargs)

            def __getattr__(self, name):
                return getattr(self._factor, name)

        def factored(*args, **kwargs):
            return Counted(original(*args, **kwargs))
        module.splu = factored

        march = module.solve_transient

        def marched(*args, **kwargs):
            counter._march += 1
            return march(*args, **kwargs)
        module.solve_transient = marched

    def finish(self):
        if self._history is not None:
            self._cfd_line()
        if self._step is not None:
            self._thermal_line()


def _install(kind, counter):
    if kind == 'cfd':
        from hrma.cfd import steady
        counter.cfd(steady)
    elif kind == 'fea_structural':
        from hrma.fea import structural_axisym
        counter.structural(structural_axisym)
    elif kind == 'fea_thermal':
        from hrma.fea import thermal_axisym
        counter.thermal(thermal_axisym)


def call_endpoint(kind, body_text, progress=None):
    """İŞ SÜRECİNDE: eski ucu çağırır, yanıtını olduğu gibi döndürür."""
    if progress is not None:
        progress('load')
    from hrma.app import app
    counter = None
    if progress is not None:
        counter = _Counter(progress)
        _install(kind, counter)
        progress('prepare')
    answer = app.test_client().post(LEGACY[kind], data=body_text.encode('utf-8'),
                                    content_type='application/json')
    if counter is not None:
        counter.finish()
    return {'http_status': answer.status_code,
            'mimetype': answer.mimetype,
            'body': answer.get_data(as_text=True)}


def run_flow3d(request_body, field_path, source_identity=None, progress=None):
    """İŞ SÜRECİNDE: 3B nozul akışı ya da (``case: 'ports'``) hibrit portların
    içi + kimlik."""
    from hrma.cfd3d import ports3d, run3d
    from hrma.utils import result_identity
    if progress is not None:
        progress('load')
    case = request_body.get('case', 'nozzle')
    solver = {'nozzle': run3d, 'ports': ports3d}.get(case) \
        if isinstance(case, str) else None
    if solver is None:
        result = {'schema': run3d.SCHEMA, 'status': 'rejected', 'refused': {
            'code': 'invalid_input', 'field': 'case',
            'message': "'case' must be one of ['nozzle', 'ports']."}}
    else:
        result = solver.run(request_body, field_path=field_path,
                            progress=progress)
    if result.get('status') == 'rejected':
        code = result['refused']['code']
        return {'http_status': 501 if code.startswith('native_core') else 422,
                'result': result}
    result['source_identity'] = source_identity
    result['frame'] = {'axis': '+x toward nozzle exit',
                       'origin': ('grain aft face' if case == 'ports' else
                                  'nozzle contour inlet'),
                       'length_unit': 'm'}
    result_identity.attach_identity(
        result, 'cfd3d', {k: v for k, v in request_body.items()},
        **({'parent': source_identity} if source_identity else {}))
    return {'http_status': 200, 'result': result}


def run_wall_heat(request_body, source_identity=None, progress=None):
    """İŞ SÜRECİNDE: nozul cidar ısı akısı (üç ağ + hüküm) + kimlik."""
    from hrma.cfd import wall_heat
    from hrma.utils import result_identity
    if progress is not None:
        progress('load')
    result = wall_heat.run(request_body, progress=progress)
    if result['status'] == 'rejected':
        code = result['refused']['code']
        return {'http_status': 501 if code.startswith('native_core') else 422,
                'result': result}
    result['source_identity'] = source_identity
    result_identity.attach_identity(
        result, 'wall_heat', {k: v for k, v in request_body.items()},
        **({'parent': source_identity} if source_identity else {}))
    return {'http_status': 200, 'result': result}


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, kind, process, folder, source_identity):
        self.id = secrets.token_hex(12)
        self.kind = kind
        self.process = process
        self.folder = folder
        self.source_identity = source_identity
        self.created = time.monotonic()
        self._field = None
        self._collected = False
        self._lock = threading.Lock()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING

    def field(self):
        """Biten işin alanı belleğe alınır, iş dizini silinir."""
        with self._lock:
            if not self._collected and self.finished():
                self._collected = True
                if self.folder:
                    try:
                        with open(os.path.join(self.folder, 'field.bin'),
                                  'rb') as handle:
                            self._field = handle.read()
                    except OSError:
                        self._field = None
                    shutil.rmtree(self.folder, ignore_errors=True)
            return self._field

    def drop(self):
        self.process.cancel()
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)


_jobs = {}
_jobs_lock = threading.Lock()


class _Busy(RuntimeError):
    pass


def _prune():
    done = sorted((j for j in _jobs.values() if j.finished()),
                  key=lambda j: j.created)
    for job in done[:max(0, len(done) - MAX_FINISHED)]:
        del _jobs[job.id]
        job.drop()


def _start(kind, body, source_identity):
    folder = None
    with _jobs_lock:
        _prune()
        running = sum(1 for j in _jobs.values() if not j.finished())
        if running >= MAX_RUNNING:
            raise _Busy(running)
        if kind == FLOW3D:
            folder = tempfile.mkdtemp(prefix='hrma-akis-')
            target = 'hrma.api_akis:run_flow3d'
            arguments = {'request_body': body,
                         'field_path': os.path.join(folder, 'field.bin'),
                         'source_identity': source_identity}
        elif kind == WALL_HEAT:
            target = 'hrma.api_akis:run_wall_heat'
            arguments = {'request_body': body,
                         'source_identity': source_identity}
        else:
            target = 'hrma.api_akis:call_endpoint'
            arguments = {'kind': kind, 'body_text': body}
        try:
            process = ProcessJob(target, arguments, timeout_s=TIME_LIMIT_S,
                                 threads=JOB_THREADS)
        except BaseException:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
            raise
        job = _Job(kind, process, folder, source_identity)
        _jobs[job.id] = job
    return job


def _find(job_id):
    with _jobs_lock:
        return _jobs.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_analysis_job',
                    'message': 'Unknown or expired analysis job id.',
                    'job_id': str(job_id)[:64]}), 404


def _status(job):
    report = job.process.report()
    return {
        'status': 'success', 'job_id': job.id, 'kind': job.kind,
        'state': report['state'], 'elapsed_s': report['elapsed_s'],
        'time_limit_s': report['timeout_s'],
        'progress': report['progress'],
        'peak_memory_bytes': report['peak_memory_bytes'],
        'message': report['message'],
        'source_identity': job.source_identity,
    }


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_akis.route(PREFIX + '/capabilities', methods=['GET'])
def capabilities():
    """Yerel çekirdek kullanılabilir mi (kapının hükmü) ve 3B düzeyleri."""
    from hrma import cfd_native
    from hrma.cfd3d import run3d
    present = cfd_native.available('cfd')
    return jsonify({
        'status': 'success', 'kinds': list(KINDS),
        'max_running': MAX_RUNNING, 'time_limit_s': TIME_LIMIT_S,
        'flow3d': {
            'available': present,
            'code': None if present else 'native_core_missing',
            'levels': {k: {'n_core': v} for k, v in run3d.LEVELS.items()},
            'domains': list(run3d.DOMAINS), 'models': list(run3d.MODELS),
            'cases': ['nozzle', 'ports'],
        }})


@api_akis.route(PREFIX, methods=['POST'])
def start_job():
    """Gövde: ``{'kind', 'request': {…}, 'source_identity': {…} | null}``.

    ``request`` eski ucun gövdesidir (``flow3d``de CFD gövdesi + ``level``,
    ``domain``, ``model``). ``source_identity`` motor yanıtının ``identity``
    bloğudur; sonuç hangi motora ait olduğunu bununla söyler.
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        body = {}
    kind = body.get('kind')
    if kind not in KINDS:
        return jsonify({'status': 'error', 'error': 'invalid_analysis_kind',
                        'field': 'kind',
                        'message': f"'kind' must be one of {list(KINDS)}."}), 400
    inner = body.get('request')
    if not isinstance(inner, dict):
        return jsonify({'status': 'error', 'error': 'invalid_analysis_request',
                        'field': 'request',
                        'message': "'request' must be an object."}), 400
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
        job = _start(kind, inner if kind in (FLOW3D, WALL_HEAT)
                     else json.dumps(inner, ensure_ascii=False), source)
    except _Busy as exc:
        return jsonify({
            'status': 'error', 'error': 'analysis_jobs_busy',
            'running': exc.args[0], 'max_running': MAX_RUNNING,
            'message': (f'{exc.args[0]} analyses are already running (limit '
                        f'{MAX_RUNNING}). Stop one or wait for it.')}), 503
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': exc.code,
                        'message': str(exc)}), 500
    url = f'{PREFIX}/{job.id}'
    return jsonify({
        'status': 'queued', 'job_id': job.id, 'kind': kind, 'poll_url': url,
        'cancel_url': url + '/cancel', 'result_url': url + '/result',
        'field_url': url + '/field' if kind == FLOW3D else None,
        'time_limit_s': TIME_LIMIT_S}), 202


@api_akis.route(PREFIX + '/<job_id>', methods=['GET'])
def job_status(job_id):
    job = _find(job_id)
    return _unknown(job_id) if job is None else jsonify(_status(job))


@api_akis.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel_job(job_id):
    """Süreci öldürür. Dönüş beklemez; durum ``cancelled`` olunca süreç yoktur."""
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    requested = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(requested)))


@api_akis.route(PREFIX + '/<job_id>/result', methods=['GET'])
def job_result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    if not job.finished():
        return jsonify(dict(_status(job), status='error',
                            error='analysis_job_running')), 409
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': 'analysis_job_' + exc.code,
                        'state': exc.code, 'message': str(exc)}), (
                            409 if exc.code == job_process.STATE_CANCELLED
                            else 500)
    if job.kind in (FLOW3D, WALL_HEAT):
        job.field()
        return jsonify(answer['result']), answer['http_status']
    return Response(answer['body'], status=answer['http_status'],
                    mimetype=answer['mimetype'])


@api_akis.route(PREFIX + '/<job_id>/field', methods=['GET'])
def job_field(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    data = job.field() if job.kind == FLOW3D else None
    if data is None:
        return jsonify({'status': 'error', 'error': 'field_not_published',
                        'message': ('This job published no field: it is still '
                                    'running, did not converge or did not pass '
                                    'the 2D check.')}), 404
    return Response(data, mimetype='application/octet-stream',
                    headers={'Cache-Control': 'no-store'})

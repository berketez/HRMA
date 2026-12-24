# -*- coding: utf-8 -*-
"""Analiz programlarına aktarım uçları (Flask Blueprint). Önek ``/api/cae-transfer``.

Uçlar:
  POST /api/cae-transfer/options       → bu motorda hangi model yazılabilir, neden
  POST /api/cae-transfer               → 202 {job_id, …}; koşmamış 3B iş 422
  GET  /api/cae-transfer/<id>          → durum, gerçek adım sayacı
  POST /api/cae-transfer/<id>/cancel   → süreç öldürülür
  GET  /api/cae-transfer/<id>/result   → paketin içerik listesi (ya da adlı ret)
  GET  /api/cae-transfer/<id>/file     → paket (zip)

MODELLER. ``wall_structural`` ve ``wall_thermal``: 2B eksenel simetrik cidar;
istek gelince ürünün KENDİ uçları (``/api/fea/structural``,
``/api/analysis/wall-profile``, ``/api/fea/thermal``) ekranın gönderdiği gövdeyle
koşar, yanıt pakete çevrilir. ``solid:<parça>``: BİTMİŞ ve kayıtlı bir 3B
gerilme sonucu (``hrma/api_gerilme.py``); koşmamış işten paket çıkmaz
(``stress_not_run``), başka motorun sonucu 409 ile reddedilir.

Dosyaları ``hrma/export/transfer`` yazar. ANSYS ve Nastran dosyaları bu
programlarda denenmemiştir; etiketi yanıtta, OKU_BENI'de ve manifesttedir.
"""
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import datetime

from flask import Blueprint, Response, jsonify, request

from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_aktarim = Blueprint('api_aktarim', __name__)

PREFIX = '/api/cae-transfer'
WALL_MODELS = ('wall_structural', 'wall_thermal')
#: Biçimler: uzantı, hedef program, bu depoda gerçekten okutuldu mu.
FORMATS = (
    {'id': 'abaqus', 'extension': '.inp', 'tested_with': 'CalculiX 2.23'},
    {'id': 'ansys', 'extension': '.cdb', 'tested_with': None},
    {'id': 'nastran', 'extension': '.bdf', 'tested_with': None},
    {'id': 'vtu', 'extension': '.vtu', 'tested_with': 'VTK 9.5'})
UNITS = ('m', 'mm')
#: Süre sınırı [s]: en uzun yol kubbe ağı + iki 2B FEA; ölçülen toplam bunun
#: altındadır (docs/scofield/raw/OH/V310/bagla-aktarim/olcum.json).
TIME_LIMIT_S = 900.0
MEMORY_LIMIT_BYTES = 4 * 1024 ** 3
MAX_RUNNING = 1
MAX_FINISHED = 3
#: Durumu bu süre sorulmayan iş sahipsizdir (sayfası kapanmış).
ABANDONED_S = 90.0
JOB_THREADS = 2
#: Dış yüzü adyabatik sayan 2B ısıl çözücü soğutmalı cidarı temsil etmez; ekranın
#: ısıl kartı da aynı kuralla kapalıdır (static/ui/js/analiz/isil.js PASIF).
_PASSIVE_COOLING = re.compile(
    r'(natural|none|uncooled|radiation|radiative|ablative|heat_sink)\Z', re.I)
_SAVED_ID = re.compile(r'[0-9a-f]{24}\Z')


class TransferRefused(Exception):
    """İstek paketlenemiyor (kod, alan, HTTP)."""

    def __init__(self, code, field=None, http=422, message='', **params):
        super().__init__(message or code)
        self.code, self.field, self.http, self.params = code, field, http, params


# ---------------------------------------------------------------------------
# Hangi model var
# ---------------------------------------------------------------------------
def _saved_results(source):
    """``{parça: [{id, level, inputs, saved_at, verdict}]}``, yeniden eskiye."""
    from hrma import api_gerilme as ag
    with ag._jobs_lock:
        finished = [j for j in ag._jobs.values() if j.finished()]
    for job in finished:            # sayfası kapanmış işin sonucu da yazılır
        job.collect()
    out, folder = {}, ag.saved_dir()
    for entry in os.listdir(folder):
        if not entry.endswith('.zip'):
            continue
        try:
            with zipfile.ZipFile(os.path.join(folder, entry)) as z:
                note = json.loads(z.read('manifest.json'))
            if note['source_result_id'] == source['result_id']:
                out.setdefault(note['part'], []).append(dict(
                    {k: note[k] for k in ('level', 'inputs', 'saved_at', 'verdict')},
                    id=entry[:-4]))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            continue                # bozuk dosya 3B gerilme kartında bildirilir
    for rows in out.values():
        rows.sort(key=lambda r: -r['saved_at'])
    return out


def model_options(results, motor_type, source):
    """Yazılabilen modeller; kapalı olanın nedeni koduyla."""
    from hrma import api_gerilme as ag
    from hrma.export.transfer.solid_model import SOLID_PARTS
    motor, _ = ag._engine(results, motor_type)
    cooling = motor.get('cooling_type') if motor_type == 'liquid' else None
    cooled = bool(cooling) and not _PASSIVE_COOLING.match(str(cooling))
    # Soğutmalı astarlı cidar iki katmanlı çözülür; o model desteye yazılmaz
    # (``sources.structural_model`` two_layer_not_supported): yalnız ağ iner.
    layered = ag._wall_layer(motor, 'liner') is not None
    rows = [{'id': 'wall_structural', 'available': True, 'code': None,
             'note': 'mesh_only' if layered else None},
            {'id': 'wall_thermal', 'available': not cooled,
             'code': 'cooled_wall' if cooled else None}]
    parts = ag.part_options(results, motor_type)
    saved = {} if source is None else _saved_results(source)
    for part in SOLID_PARTS:
        found = saved.get(part, [])
        code = None if found else 'stress_not_run' if parts[part]['available'] \
            else 'part_not_in_motor'
        rows.append({'id': 'solid:' + part, 'available': bool(found), 'code': code,
                     'part_code': parts[part]['code'], 'saved': found})
    return rows


def _request_motor():
    from hrma.constants import MOTOR_TYPE_SET
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise TransferRefused('invalid_request_body', http=400)
    motor_type, results = body.get('motor_type'), body.get('results')
    if motor_type not in MOTOR_TYPE_SET:
        raise TransferRefused('invalid_motor_type', 'motor_type')
    if not isinstance(results, dict) or not results:
        raise TransferRefused('results_required', 'results')
    return body, motor_type, results


def _choice(body, name, allowed):
    """Boş olmayan, tekrarsız ve tanınan seçim listesi."""
    given = body.get(name)
    if not isinstance(given, list) or not given:
        raise TransferRefused('selection_required', name)
    unknown = [v for v in given if not isinstance(v, str) or v not in allowed]
    if unknown:
        raise TransferRefused('invalid_selection', name, value=str(unknown[0])[:64])
    return list(dict.fromkeys(given))


def _wall_requests(body, models):
    """2B uçların gövdeleri: ekranın kurucularından gelir, burada yazılmaz."""
    given = body.get('wall_requests')
    given = given if isinstance(given, dict) else {}
    need = ['structural'] if 'wall_structural' in models else []
    need += ['wall_profile', 'thermal'] if 'wall_thermal' in models else []
    for key in need:
        if not isinstance(given.get(key), dict):
            raise TransferRefused('wall_request_required', f'wall_requests.{key}')
    return {k: given[k] for k in need}


def _saved_for(models, chosen, options, source):
    """Seçilen 3B parçaların kayıtlı sonuçları, bu motora ait mi denetlenmiş."""
    from hrma import api_gerilme as ag
    from hrma.mesh import stale_gate
    chosen, out = chosen if isinstance(chosen, dict) else {}, {}
    by_id = {row['id']: row for row in options}
    for model in models:
        if not model.startswith('solid:'):
            continue
        part, row = model.split(':', 1)[1], by_id[model]
        name = chosen.get(part) or (row['saved'][0]['id'] if row['saved'] else None)
        if name is None:
            raise TransferRefused(row['code'], model, part=part)
        try:
            found = ag.load_result(name) if isinstance(name, str) \
                and _SAVED_ID.match(name) else None
        except ag.SavedResultBroken as exc:
            raise TransferRefused('stress_result_broken', model, part=part,
                                  message=str(exc)) from exc
        if found is None or found['result'].get('part') != part:
            raise TransferRefused('stress_not_run', model, part=part)
        problems = stale_gate.check_result(found['result'], {'identity': source})
        if problems:
            raise TransferRefused('stress_of_another_motor', model, 409, part=part,
                                  message=problems[0]['message'])
        out[part] = name
    return out


# ---------------------------------------------------------------------------
# İş sürecinin içi
# ---------------------------------------------------------------------------
def _call(client, url, body):
    """Ürün ucu → yanıt; ret adıyla ``TransferInputError``dır."""
    from hrma.export.transfer.model import TransferInputError
    answer = client.post(url, json=body)
    data = answer.get_json(silent=True)
    if answer.status_code != 200 or not isinstance(data, dict):
        data = data if isinstance(data, dict) else {}
        reason = data.get('detail') or data.get('message') or data.get('error')
        raise TransferInputError('analysis_refused', url, str(
            reason or f'HTTP {answer.status_code}')[:600])
    return data


def _chamber_length(motor):
    """Kamara ya da kasa boyu [m]: ``motor_geometry.chamber_length`` (üç motorda
    da metre; sıvının üst düzeydeki aynı adlı alanı milimetredir)."""
    value = (motor.get('motor_geometry') or {}).get('chamber_length')
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None


def plan(models):
    """Adım listesi: koşudan önce bellidir, sayaç gerçekten biten adımdır."""
    steps = []
    if 'wall_structural' in models:
        steps.append('wall_structural')
    if 'wall_thermal' in models:
        steps += ['wall_profile', 'wall_thermal']
    steps += [m for m in models if m.startswith('solid:')]
    return steps + ['write']


def run_export(input_path, out_dir, progress=None):
    """İŞ SÜRECİNDE: analiz yanıtları + kayıtlı 3B modeller → ``package.zip``."""
    from hrma import api_gerilme as ag
    from hrma.export.transfer import solid_model
    from hrma.export.transfer.model import TransferInputError
    from hrma.export.transfer.package import PackageRequest, build_package
    with open(input_path, encoding='utf-8') as handle:
        body = json.load(handle)
    steps, done = plan(body['models']), 0

    def start(stage):
        if progress is not None:
            progress(stage, done, len(steps))
    motor, _ = ag._engine(body['results'], body['motor_type'])
    answers, solids, rejected, client = {}, [], [], None
    for stage in steps[:-1]:
        start(stage)
        try:
            if stage.startswith('solid:'):
                part = stage.split(':', 1)[1]
                found = ag.load_result(body['saved'][part], with_field=True)
                if found is None:
                    raise TransferInputError('stress_result_broken', stage,
                                             'the saved result was deleted')
                solids.append(solid_model.rebuild(
                    body['results'], body['motor_type'], found['result'],
                    found['field'], out_dir))
            else:
                if client is None:
                    from hrma.app import app
                    client = app.test_client()
                if stage == 'wall_structural':
                    answers[stage] = _call(client, '/api/fea/structural',
                                           body['wall_requests']['structural'])
                elif stage == 'wall_profile':
                    answers[stage] = _call(client, '/api/analysis/wall-profile',
                                           body['wall_requests']['wall_profile'])
                elif 'wall_profile' in answers:
                    answers[stage] = _call(client, '/api/fea/thermal', dict(
                        body['wall_requests']['thermal'],
                        axial_profile=answers['wall_profile'].get('wall_profile')))
        except (TransferInputError, ag.SavedResultBroken) as exc:
            if not isinstance(exc, TransferInputError):
                exc = TransferInputError('stress_result_broken', stage, str(exc))
            item = {'wall_structural': 'structural', 'wall_profile': 'gas_side',
                    'wall_thermal': 'thermal'}.get(stage, stage.replace(':', '_'))
            rejected.append((item, exc))
        done += 1
    start('write')
    wanted = tuple(name for name, model in (('structural', 'wall_structural'),
                                            ('thermal', 'wall_thermal'))
                   if model in answers)
    try:
        package = build_package(PackageRequest(
            motor_type=body['motor_type'], motor_name=body['motor_name'],
            generated_at=body['generated_at'],
            structural=answers.get('wall_structural'),
            thermal=answers.get('wall_thermal'),
            wall_profile=answers.get('wall_profile'),
            chamber_length_m=_chamber_length(motor), solids=solids,
            formats=tuple(body['formats']), unit=body['unit'], wanted=wanted,
            rejected=rejected))
    except TransferInputError as exc:
        from hrma.export.transfer.texts import rejection
        return {'http_status': 422, 'result': {
            'status': 'error', 'error': exc.code, 'field': exc.item,
            'reason': rejection(exc), 'detail': exc.reason, 'message': str(exc)}}
    path = os.path.join(out_dir, 'package.zip')
    with open(path + '.part', 'wb') as handle:
        handle.write(package.zip_bytes)
    os.replace(path + '.part', path)
    return {'http_status': 200, 'result': summary(package, body)}


def summary(package, body):
    """Ekranın okuduğu özet; sayılar manifestin dosyadan saydıklarıdır."""
    from hrma.export.transfer.texts import ROLES
    m = package.manifest
    return {
        'status': 'ok', 'filename': package.filename,
        'bytes': len(package.zip_bytes), 'n_files': len(package.files),
        'models': body['models'], 'formats': body['formats'],
        'unit_system': m['units']['analysis'],
        'manifest_schema': m['schema'],
        'zip_sha256': _sha256(package.zip_bytes),
        'files': [{'path': r['path'], 'role': r['role'], 'content': ROLES[r['role']],
                   'format': r['format'], 'bytes': r['bytes'], 'sha256': r['sha256'],
                   'units': r['units'], 'counts': r.get('counts'),
                   'status': r['status'], 'note': r.get('experimental_reason')
                   or r.get('verified'), 'mesh_signature': r.get('mesh_signature')}
                  for r in m['files']],
        'not_published': m['not_published'],
        'source_identity': body['source_identity']}


def _sha256(data):
    from hrma.export.transfer.manifest import sha256
    return sha256(data)


# ---------------------------------------------------------------------------
# İş kaydı
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, process, folder):
        self.id = secrets.token_hex(12)
        self.process, self.folder = process, folder
        self.created = self.seen = time.monotonic()
        self._file, self._collected = None, False
        self._lock = threading.Lock()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING

    def file(self):
        """Biten işin paketi belleğe alınır, geçici dizin silinir."""
        with self._lock:
            if not self._collected and self.finished():
                self._collected = True
                try:
                    with open(os.path.join(self.folder, 'package.zip'), 'rb') as h:
                        self._file = h.read()
                except OSError:
                    self._file = None
                shutil.rmtree(self.folder, ignore_errors=True)
            return self._file

    def drop(self):
        self.process.cancel()
        shutil.rmtree(self.folder, ignore_errors=True)


_jobs = {}
_jobs_lock = threading.Lock()


def _error(code, message, http, **more):
    return jsonify(dict({'status': 'error', 'error': code, 'message': message},
                        **more)), http


def _refused(exc):
    return _error(exc.code, f'{exc.code}: {exc.field or str(exc)}', exc.http,
                  field=exc.field, params=exc.params)


def _find(job_id):
    with _jobs_lock:
        return _jobs.get(job_id)


def _unknown():
    return _error('unknown_transfer_job', 'Unknown or expired job id.', 404)


def _status(job):
    r = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'state': r['state'],
            'elapsed_s': r['elapsed_s'], 'time_limit_s': r['timeout_s'],
            'progress': r['progress'], 'message': r['message'],
            'peak_memory_bytes': r['peak_memory_bytes']}


def _launch(payload):
    """Süreç başlatır; yer yoksa ``None``."""
    with _jobs_lock:
        for job in _jobs.values():
            if not job.finished() and time.monotonic() - job.seen > ABANDONED_S:
                job.process.cancel()
                job.process.wait(5.0)
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for job in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[job.id]
            job.drop()
        if sum(1 for j in _jobs.values() if not j.finished()) >= MAX_RUNNING:
            return None
        folder = tempfile.mkdtemp(prefix='hrma-aktarim-')
        try:
            path = os.path.join(folder, 'input.json')
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump(payload, handle)
            process = ProcessJob(
                'hrma.api_aktarim:run_export',
                {'input_path': path, 'out_dir': folder}, timeout_s=TIME_LIMIT_S,
                threads=JOB_THREADS, memory_limit_bytes=MEMORY_LIMIT_BYTES)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        job = _Job(process, folder)
        _jobs[job.id] = job
        return job


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_aktarim.route(PREFIX + '/options', methods=['POST'])
def options():
    """Gövde: ``{'motor_type', 'results'}`` (motor yanıtının kendisi)."""
    from hrma.mesh import stale_gate
    from hrma.utils import result_identity
    try:
        _, motor_type, results = _request_motor()
    except TransferRefused as exc:
        return _refused(exc)
    return jsonify({
        'status': 'success', 'motor_type': motor_type,
        'stale': stale_gate.check_motor(results, motor_type),
        'models': model_options(results, motor_type,
                                result_identity.identity_of(results)),
        'formats': list(FORMATS), 'units': list(UNITS)})


@api_aktarim.route(PREFIX, methods=['POST'])
def start():
    """Gövde: ``motor_type``, ``results``, ``models``, ``formats``, ``unit``,
    ``motor_name``; 2B cidar için ``wall_requests``, belirli bir 3B kaydı için
    ``saved`` ({parça: kayıt no}; verilmezse en yenisi)."""
    from hrma.mesh import stale_gate
    from hrma.utils import result_identity
    try:
        body, motor_type, results = _request_motor()
        problems = stale_gate.check_motor(results, motor_type)
        if problems:
            answer, http = stale_gate.refusal(problems)
            return jsonify(answer), http
        source = result_identity.identity_of(results)
        rows = model_options(results, motor_type, source)
        models = _choice(body, 'models', {r['id'] for r in rows})
        formats = _choice(body, 'formats', {f['id'] for f in FORMATS})
        unit = body.get('unit', 'm')
        if unit not in UNITS:
            raise TransferRefused('invalid_selection', 'unit', value=str(unit)[:64])
        for row in rows:
            if row['id'] in models and not row['available'] \
                    and not row['id'].startswith('solid:'):
                raise TransferRefused(row['code'], row['id'])
        saved = _saved_for(models, body.get('saved'), rows, source)
        wall = _wall_requests(body, models)
    except TransferRefused as exc:
        return _refused(exc)
    name = body.get('motor_name')
    payload = {
        'motor_type': motor_type, 'results': results, 'models': models,
        'formats': formats, 'unit': unit, 'saved': saved, 'wall_requests': wall,
        'motor_name': name if isinstance(name, str) else '',
        'generated_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'source_identity': source}
    try:
        job = _launch(payload)
    except (JobProcessError, OSError) as exc:
        return _error('transfer_job_not_started', str(exc), 500)
    if job is None:
        return _error('transfer_jobs_busy', 'Another package is being written: wait '
                      'for it or stop it.', 503, max_running=MAX_RUNNING)
    url = f'{PREFIX}/{job.id}'
    return jsonify({
        'status': 'queued', 'job_id': job.id, 'poll_url': url,
        'cancel_url': url + '/cancel', 'result_url': url + '/result',
        'file_url': url + '/file', 'steps': plan(models),
        'time_limit_s': TIME_LIMIT_S}), 202


@api_aktarim.route(PREFIX + '/<job_id>', methods=['GET'])
def status(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    job.seen = time.monotonic()
    return jsonify(_status(job))


@api_aktarim.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel(job_id):
    """Süreci öldürür; durum ``cancelled`` olunca süreç kalmamıştır."""
    job = _find(job_id)
    if job is None:
        return _unknown()
    asked = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(asked)))


@api_aktarim.route(PREFIX + '/<job_id>/result', methods=['GET'])
def result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    if not job.finished():
        return _error('transfer_job_running', 'The job is still running.', 409)
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        stopped = exc.code == job_process.STATE_CANCELLED
        return _error('transfer_job_' + exc.code, str(exc), 409 if stopped else 500,
                      state=exc.code)
    return jsonify(answer['result']), answer['http_status']


@api_aktarim.route(PREFIX + '/<job_id>/file', methods=['GET'])
def package_file(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown()
    data = job.file()
    if data is None:
        return _error('no_package', 'This job wrote no package.', 404)
    return Response(data, mimetype='application/zip', headers={
        'Cache-Control': 'no-store',
        'Content-Disposition': 'attachment; filename="{}"'.format(
            job.process.result()['result']['filename'])})

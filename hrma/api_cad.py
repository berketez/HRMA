"""Tam motor montajı: ayrı süreçte STEP üretimi (başlat, durum, iptal, indir).

CAD geçişi (CV-8, 23 Ara 2026). ``/api/export-step`` planın parçalarını tek
süreçte, saniyeler içinde verir. Tam montaj (cıvatalar, contalar, kubbe,
manifoldlar, ateşleyici) 70-100 katıdır ve bütün çiftlerinin çakışması OCC
ile ölçülür; bir dakika sürebilir. O iş burada ``hrma.utils.job_process`` ile
kendi sürecinde koşar: iptal süreci gerçekten öldürür.

    POST /api/cad/assembly                 -> 202 {job_id}
    GET  /api/cad/assembly/<id>            -> durum + gerçek ilerleme
    POST /api/cad/assembly/<id>/cancel     -> iptal (gövde: ``{}``)
    GET  /api/cad/assembly/<id>/download   -> ZIP (STEP, parça listesi, README)

İstek gövdesi: ``motor_data`` (çözücü yanıtının kendisi; hibritte ``motor``
bloğu), ``motor_type``, ``injector`` (hibrit paneli), ``mount`` (araca
bağlantı girdileri), ``project_name`` (dosya adlarının başı).

İLERLEME: sayaç gerçekten biten iş kalemlerinin sayısıdır (kurulan parça +
ölçülen çift). Parça sayısı bilinmeden önce ve STEP yazılırken sayaç yoktur,
kesir ``null`` kalır; süreden kestirim yapılmaz.
"""

import json
import os
import shutil
import threading
import time
import uuid

from flask import Blueprint, jsonify, request, send_file

cad_api = Blueprint('cad_api', __name__)

#: Süre sınırı [s]: yüklü makinede ölçülen en uzun montaj 231 s
#: (TAM_MOTOR_2 raporu); sınır onun yaklaşık dört katıdır.
ASSEMBLY_TIMEOUT_S = 900.0
#: Çocuk sürecin bellek sınırı [bayt].
ASSEMBLY_MEMORY_LIMIT_BYTES = 6 * 1024 ** 3
#: Biten işler bu kadar saklanır; eskisi dosyalarıyla silinir.
FINISHED_JOBS_KEPT = 4

ASSEMBLY_STEP_NAME = 'full_motor_assembly.step'

#: Aşama kodu -> (TR, EN) kullanıcı metni.
STAGE_TEXT = {
    'sizing': ('Parçalar boyutlandırılıyor', 'Sizing the parts'),
    'solids': ('Parça katıları kuruluyor', 'Building the part solids'),
    'interference': ('Parçaların çakışması ölçülüyor',
                     'Measuring part interference'),
    'step': ('STEP dosyası yazılıyor ve geri okunuyor',
             'Writing the STEP file and reading it back'),
    'package': ('Paket hazırlanıyor', 'Preparing the package'),
}

#: Bitiş durumu -> (TR, EN).
STATE_TEXT = {
    'running': ('Montaj hazırlanıyor.', 'The assembly is being built.'),
    'done': ('Montaj hazır.', 'The assembly is ready.'),
    'cancelled': ('İş durduruldu.', 'The job was cancelled.'),
    'timed_out': ('Montaj süre sınırını aştı ve durduruldu.',
                  'The assembly passed its time limit and was stopped.'),
    'memory_limit_exceeded': (
        'Montaj bellek sınırını aştı ve durduruldu.',
        'The assembly passed its memory limit and was stopped.'),
    'crashed': ('Montaj süreci beklenmedik biçimde kapandı.',
                'The assembly process ended unexpectedly.'),
    'error': ('Montaj kurulamadı.', 'The assembly could not be built.'),
    'interference': (
        'Parçalar birbirinin içine giriyor; dosya verilmiyor.',
        'Parts interfere with each other; no file is released.'),
}

_kilit = threading.Lock()
_isler = {}


class _AssemblyJob:
    def __init__(self, job, folder, name, motor_type):
        self.job = job
        self.folder = folder
        self.name = name
        self.motor_type = motor_type
        self.started = time.time()


# ---------------------------------------------------------------------------
# Çocuk süreç
# ---------------------------------------------------------------------------
def run_full_assembly(input_path, out_dir, progress=None):
    """Montajı kurar; dosyaları ``out_dir``e yazar, özetini döndürür.

    ``build_full_assembly`` ilerleme geri çağrısı almaz. Bu işlev yalnız kendi
    sürecinde koştuğu için parça kurucusu ve çift ölçümü burada sayaçla
    sarılır; hesapları değişmez."""
    from hrma.export import assembly_interference, assembly_solids
    from hrma.export.assembly_full import build_full_assembly
    from hrma.export.bom_export import assembly_bom_files
    with open(input_path, encoding='utf-8') as f:
        girdi = json.load(f)
    sayac = {'done': 0, 'total': None}
    bildir = progress or (lambda *a, **k: None)

    parcalari_kur = assembly_solids.build_part_solids
    katiyi_kur = assembly_solids.build_part_solid
    cifti_olc = assembly_interference._occ_pair
    montaj_yaz = assembly_solids.write_assembly_step

    def _parcalar(models):
        n = len(models)
        sayac['total'] = n + n * (n - 1) // 2
        bildir('solids', 0, sayac['total'])
        return parcalari_kur(models)

    def _kati(m):
        k = katiyi_kur(m)
        sayac['done'] += 1
        bildir('solids', sayac['done'], sayac['total'], detail=m.name)
        return k

    def _cift(a, b, solids, tol):
        sonuc = cifti_olc(a, b, solids, tol)
        sayac['done'] += 1
        bildir('interference', sayac['done'], sayac['total'],
               detail=f'{a.name} / {b.name}')
        return sonuc

    def _yaz(*a, **k):
        bildir('step')
        return montaj_yaz(*a, **k)

    bildir('sizing')
    assembly_solids.build_part_solids = _parcalar
    assembly_solids.build_part_solid = _kati
    assembly_interference._occ_pair = _cift
    assembly_solids.write_assembly_step = _yaz
    try:
        plan, montaj = build_full_assembly(
            girdi['motor_data'], girdi['motor_type'],
            injector=girdi.get('injector'), mount=girdi.get('mount'),
            use_occ=True,
            step_path=os.path.join(out_dir, ASSEMBLY_STEP_NAME))
    finally:
        assembly_solids.build_part_solids = parcalari_kur
        assembly_solids.build_part_solid = katiyi_kur
        assembly_interference._occ_pair = cifti_olc
        assembly_solids.write_assembly_step = montaj_yaz
    bildir('package')
    ozet = _summary(plan, montaj)
    for ad, metin in assembly_bom_files(montaj, ozet).items():
        with open(os.path.join(out_dir, ad), 'w', encoding='utf-8') as f:
            f.write(metin)
    return ozet


def _summary(plan, montaj):
    """Durum yanıtına ve README'ye giren özet (JSON)."""
    kutle = montaj['mass']
    sorunlar = []
    if montaj['interference']['interferences']:
        sorunlar.append('interference')
    if montaj['interference']['not_evaluated']:
        sorunlar.append('interference_not_evaluated')
    if montaj['feature_issues']:
        sorunlar.append('feature_not_applied')
    if montaj['rejected_parts']:
        sorunlar.append('part_rejected')
    if not montaj['sequence']['ok']:
        sorunlar.append('assembly_order_not_found')
    if not montaj['hole_alignment']['ok']:
        sorunlar.append('holes_not_aligned')
    if not montaj['axial_hold']['ok']:
        sorunlar.append('part_not_held_axially')
    if plan.get('conflicts'):
        sorunlar.append('two_designs_for_one_part')
    return {
        'motor_type': montaj['motor_type'],
        'geometry_signature': montaj['geometry_signature'],
        'records': len(plan['parts']),
        'solids': montaj['bom']['solid_count'],
        'interferences': montaj['interference']['interferences'],
        'problems': sorunlar, 'ok': montaj['ok'],
        'empty_mass_kg': (kutle['empty'] or {}).get('mass_kg'),
        'mass_complete': kutle['complete'],
        'not_drawn': [{'id': n['id'], 'name': n.get('name'),
                       'reason_code': n.get('reason_code'),
                       'reason': n.get('reason')}
                      for n in montaj['bom']['missing']
                      if n.get('reason_code') not in (
                          'not_applicable', 'superseded')],
        'step': {k: montaj['step'][k] for k in (
            'solids_written', 'solids_read', 'names_ok', 'ok', 'bytes',
            'schema')}}


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
def _refusal(body):
    """``/api/export-step`` ile aynı kapılar; ``(yanıt, 422)`` ya da ``None``.

    Tane kesiti kapısı yoktur: tam montaj yıldız, finocyl ve çok portlu
    taneyi gerçek kesitiyle kurar."""
    from hrma import app as uygulama
    md = body.get('motor_data')
    if not isinstance(md, dict) or not md:
        return jsonify({
            'status': 'error', 'error': 'missing_export_geometry',
            'message': 'motor_data must be the solver result object.',
            'invalid_fields': [{'field': 'motor_data',
                                'reason': 'not_supplied'}]}), 422
    urun = 'Full motor assembly (STEP)'
    for kapi in (
            lambda: uygulama._reject_unexportable_geometry(md),
            lambda: uygulama._reject_unresolved_export_units(md),
            lambda: uygulama._reject_invalid_result(md, 'step', urun),
            lambda: uygulama._reject_manufacturing_safety(md, urun),
            lambda: uygulama._reject_nozzle_contour(md, urun)):
        ret = kapi()
        if ret is not None:
            return ret
    return None


def _state_payload(kayit):
    """İşin durumu: makine kodu, TR/EN cümle, gerçek ilerleme."""
    is_ = kayit.job
    durum = is_.state
    ozet = is_.result() if durum == 'done' else None
    kod = durum
    if ozet and ozet['interferences']:
        kod = 'interference'
    tr, en = STATE_TEXT.get(kod, STATE_TEXT['error'])
    son = is_.progress()
    asama = STAGE_TEXT.get((son or {}).get('stage'))
    rapor = is_.report()
    return {
        'state': kod, 'message': {'tr': tr, 'en': en},
        'downloadable': durum == 'done' and kod == 'done',
        'elapsed_s': rapor['elapsed_s'],
        'peak_memory_bytes': rapor['peak_memory_bytes'],
        'progress': None if son is None else {
            'stage': son['stage'],
            'stage_text': {'tr': asama[0], 'en': asama[1]} if asama else None,
            'done': son.get('done'), 'total': son.get('total'),
            'fraction': son['fraction'], 'detail': son.get('detail')},
        'summary': ozet,
        # Ham hata cümlesi (EN) yalnız başarısız işte; ekrandaki cümle
        # ``message``dır.
        'reason': rapor['message'] if durum not in (
            'running', 'done') else None,
    }


def _find(job_id):
    with _kilit:
        kayit = _isler.get(job_id)
    if kayit is None:
        return None, (jsonify({
            'status': 'error', 'error': 'assembly_job_not_found',
            'message': 'This assembly job does not exist or was removed.'}),
            404)
    return kayit, None


def _drop_old_jobs():
    """Biten işlerin en yenileri kalır, eskileri dosyalarıyla silinir.
    Kilit altında çağrılır."""
    biten = sorted((k for k, v in _isler.items()
                    if v.job.state != 'running'),
                   key=lambda k: _isler[k].started, reverse=True)
    for k in biten[FINISHED_JOBS_KEPT - 1:]:
        shutil.rmtree(_isler.pop(k).folder, ignore_errors=True)


@cad_api.route('/api/cad/assembly', methods=['POST'])
def start_assembly():
    """Tam motor montajını başlatır. Aynı anda tek montaj koşar."""
    from hrma.export.export_workspace import new_workspace
    from hrma.export.step_export import normalise_step_motor_type
    from hrma.utils.input_guard import safe_name
    from hrma.utils.job_process import JobProcessError, ProcessJob
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({'status': 'error', 'error': 'invalid_request_body',
                        'message': 'The request body must be a JSON '
                                   'object.'}), 400
    tip, hata = normalise_step_motor_type(body.get('motor_type'))
    if hata or tip is None:
        return jsonify({
            'status': 'error', 'error': 'invalid_motor_type',
            'message': hata or 'motor_type is required: solid, hybrid or '
                               'liquid.',
            'invalid_fields': [{'field': 'motor_type',
                                'reason': 'unrecognised' if hata
                                else 'not_supplied'}]}), 422
    for alan in ('injector', 'mount'):
        if body.get(alan) is not None and not isinstance(body[alan], dict):
            return jsonify({
                'status': 'error', 'error': 'invalid_export_inputs',
                'message': f'{alan} must be an object.',
                'invalid_fields': [{'field': alan,
                                    'reason': 'not_an_object'}]}), 422
    ret = _refusal(body)
    if ret is not None:
        return ret
    md = body['motor_data']
    ad = next((safe_name(a) for a in (body.get('project_name'),
                                      md.get('motor_name'))
               if isinstance(a, str) and a.strip()), safe_name(None))
    with _kilit:
        kosan = next((k for k, v in _isler.items()
                      if v.job.state == 'running'), None)
        if kosan is not None:
            return jsonify({
                'status': 'error', 'error': 'assembly_job_running',
                'message': 'Another assembly is being built; wait for it or '
                           'cancel it first.',
                'job_id': kosan}), 409
        _drop_old_jobs()
        klasor = new_workspace('hrma_assembly_')
        yol = os.path.join(klasor, 'girdi.json')
        with open(yol, 'w', encoding='utf-8') as f:
            json.dump({'motor_data': md, 'motor_type': tip,
                       'injector': body.get('injector'),
                       'mount': body.get('mount')}, f)
        try:
            is_ = ProcessJob(
                'hrma.api_cad:run_full_assembly',
                {'input_path': yol, 'out_dir': klasor},
                timeout_s=ASSEMBLY_TIMEOUT_S,
                memory_limit_bytes=ASSEMBLY_MEMORY_LIMIT_BYTES, threads=1)
        except (JobProcessError, OSError) as exc:
            shutil.rmtree(klasor, ignore_errors=True)
            return jsonify({'status': 'error',
                            'error': 'assembly_job_not_started',
                            'message': str(exc)}), 503
        kimlik = uuid.uuid4().hex
        _isler[kimlik] = _AssemblyJob(is_, klasor, ad, tip)
    return jsonify({'status': 'accepted', 'job_id': kimlik,
                    **_state_payload(_isler[kimlik])}), 202


@cad_api.route('/api/cad/assembly/<job_id>', methods=['GET'])
def assembly_status(job_id):
    kayit, ret = _find(job_id)
    return ret or jsonify({'status': 'success', 'job_id': job_id,
                           **_state_payload(kayit)})


@cad_api.route('/api/cad/assembly/<job_id>/cancel', methods=['POST'])
def cancel_assembly(job_id):
    """Süreci öldürür; grup temizlenene dek (en çok birkaç saniye) bekler."""
    kayit, ret = _find(job_id)
    if ret:
        return ret
    if kayit.job.cancel():
        kayit.job.wait(timeout=10.0)
    return jsonify({'status': 'success', 'job_id': job_id,
                    **_state_payload(kayit)})


@cad_api.route('/api/cad/assembly/<job_id>/download', methods=['GET'])
def download_assembly(job_id):
    """STEP + parça listesi + README; adlar proje adıyla başlar."""
    kayit, ret = _find(job_id)
    if ret:
        return ret
    durum = _state_payload(kayit)
    if not durum['downloadable']:
        return jsonify({'status': 'error', 'error': 'assembly_not_available',
                        'message': durum['message']['en'],
                        'job_id': job_id, 'state': durum['state']}), 409
    from hrma.app import _zip_files
    ad = kayit.name
    dosyalar = {}
    for dosya in sorted(os.listdir(kayit.folder)):
        if dosya == 'girdi.json' or dosya == 'README.txt':
            continue
        dosyalar[f'{ad}_{dosya}'] = os.path.join(kayit.folder, dosya)
    with open(os.path.join(kayit.folder, 'README.txt'),
              encoding='utf-8') as f:
        metin = f.read()
    return send_file(_zip_files(dosyalar, readme_text=metin),
                     as_attachment=True, mimetype='application/zip',
                     download_name=f'{ad}_full_motor_assembly.zip')

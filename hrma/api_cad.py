"""Tam motor montajı: ayrı süreçte STEP ve ekran modeli (GLB) üretimi.

CAD geçişi (CV-8, 23 Ara 2026). ``/api/export-step`` planın parçalarını tek
süreçte, saniyeler içinde verir. Tam montaj (cıvatalar, contalar, kubbe,
manifoldlar, ateşleyici) 70-100 katıdır ve bütün çiftlerinin çakışması OCC
ile ölçülür; bir dakika sürebilir. O iş burada ``hrma.utils.job_process`` ile
kendi sürecinde koşar: iptal süreci gerçekten öldürür.

    POST /api/cad/assembly                 -> 202 {job_id}
    GET  /api/cad/assembly/<id>            -> durum + gerçek ilerleme
    POST /api/cad/assembly/<id>/cancel     -> iptal (gövde: ``{}``)
    GET  /api/cad/assembly/<id>/download   -> ZIP (STEP, parça listesi, README)
    GET  /api/cad/assembly/<id>/model.glb  -> ekrandaki model (aynı katılar)
    GET  /api/cad/assembly/<id>/scene      -> parça, adım ve bağlantı kaydı

İstek gövdesi: ``motor_data`` (çözücü yanıtının kendisi; hibritte ``motor``
bloğu), ``motor_type``, ``injector`` (hibrit paneli), ``mount`` (araca
bağlantı ve hat girdileri: ``assembly_full.MOUNT_FIELDS`` ve
``assembly_feed.FEED_INPUTS``), ``extra_groups`` (varsayılan ``true``),
``project_name`` (dosya adlarının başı), ``reuse``.

EKRAN MODELİ (CV-7). GLB, STEP'e yazılacak katıların kendisinden üretilir ve
çakışma ölçümünden ÖNCE hazırdır (durumda ``scene.ready``): kullanıcı motoru
beklerken görür. ``reuse: true`` ile gelen istek, aynı girdinin koşan ya da
bitmiş işini döndürür (``reused``); hesap yinelenmez. Başka bir motorun işi
koşuyorsa ``{status: busy, job_id}`` döner. Ekran bu yolu kullanır.

EK GRUPLAR (B16). Besleme hatları, gimbal ve turbopompa (``assembly_feed``)
aynı işe girer; ``extra_groups: false`` onları kapatır. Girdileri ``mount``
içindedir. Turbopompa katıları dakikalar sürdüğü için ekran modeli AŞAMALI
gelir: ``scene.stage`` 1 motorun kendisi, 2 hatlar ve gimbal eklenmiş, 3
turbopompalar eklenmiş hâlidir (``scene.stages``: bu işte beklenen son
aşama). Her aşamanın GLB'si ve kaydı kendi imzasını taşır; ``?stage=n`` o
aşamayı, parametresiz istek en yenisini verir.

İMALAT REDDİ. İmalat emniyetinden kalan motorun ekran modeli yine kurulur
ve gösterilir; STEP yazılmaz ve indirme 422 ile reddedilir. Ret gövdesi
durum yanıtında ``manufacturing_refusal`` alanındadır.

İLERLEME: sayaç gerçekten biten iş kalemlerinin sayısıdır (kurulan parça +
ölçülen çift). Parça sayısı bilinmeden önce ve STEP yazılırken sayaç yoktur,
kesir ``null`` kalır; süreden kestirim yapılmaz.
"""

import hashlib
import json
import os
import shutil
import threading
import time
import uuid

from flask import Blueprint, jsonify, request, send_file

cad_api = Blueprint('cad_api', __name__)

#: Süre sınırı [s]: turbopompalı sıvı motor yüklü makinede 546 s sürdü
#: (``docs/scofield/raw/OH/V310/cad-besleme-bagla/olcum/tam_liquid.log``);
#: sınır bunun yaklaşık altı buçuk katıdır.
ASSEMBLY_TIMEOUT_S = 3600.0
#: Çocuk sürecin bellek sınırı [bayt].
ASSEMBLY_MEMORY_LIMIT_BYTES = 6 * 1024 ** 3
#: Biten işler bu kadar saklanır; eskisi dosyalarıyla silinir.
FINISHED_JOBS_KEPT = 4

ASSEMBLY_STEP_NAME = 'full_motor_assembly.step'
#: Ekran modeli ve kaydı; indirilen pakete girmez. Kayıt SON yazılır: varsa
#: ikisi de tamdır.
SCENE_GLB_NAME = 'engine_model.glb'
SCENE_JSON_NAME = 'engine_scene.json'
_INTERNAL_FILES = ('girdi.json', 'README.txt')
#: Ekran modelinin aşamaları (yukarıdaki belge).
SCENE_STAGE_ENGINE, SCENE_STAGE_FEED, SCENE_STAGE_PUMPS = 1, 2, 3
#: Ek aşama başına üçgen bütçesi (hatlar ve gimbal; turbopompalar). Motorun
#: kendi bütçesi ``glb_export.TRIANGLE_BUDGET``tir.
EXTRA_STAGE_TRIANGLES = 700_000


def scene_file(name, stage):
    """Aşamanın dosya adı; ilk aşama bugünkü adıyla kalır."""
    if stage == SCENE_STAGE_ENGINE:
        return name
    kok, uz = os.path.splitext(name)
    return f'{kok}_{stage}{uz}'


def _is_scene_file(name):
    return name.startswith(tuple(os.path.splitext(n)[0] for n in (
        SCENE_GLB_NAME, SCENE_JSON_NAME)))


#: Aşama kodu -> (TR, EN) kullanıcı metni.
STAGE_TEXT = {
    'sizing': ('Parçalar boyutlandırılıyor', 'Sizing the parts'),
    'solids': ('Parça katıları kuruluyor', 'Building the part solids'),
    'scene': ('Ekran modeli hazırlanıyor', 'Preparing the on-screen model'),
    'extra_solids': ('Besleme, gimbal ve turbopompa katıları kuruluyor',
                     'Building the feed, gimbal and turbopump solids'),
    'extra_interference': (
        'Besleme, gimbal ve turbopompa çakışması ölçülüyor',
        'Measuring feed, gimbal and turbopump interference'),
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
    def __init__(self, job, folder, name, motor_type, key=None,
                 refusal=None):
        self.job = job
        self.key = key
        #: İmalat emniyeti ret gövdesi (JSON); STEP bu işte yazılmaz.
        self.refusal = refusal
        self._scene = None
        self.folder = folder
        self.name = name
        self.motor_type = motor_type
        self.started = time.time()

    def scene(self):
        """En yeni ekran modelinin künyesi; hiçbiri hazır değilse ``None``."""
        son = (self._scene or {}).get('stage', 0)
        for asama in range(SCENE_STAGE_PUMPS, son, -1):
            yol = os.path.join(self.folder,
                               scene_file(SCENE_JSON_NAME, asama))
            if not os.path.exists(yol):
                continue
            with open(yol, encoding='utf-8') as f:
                k = json.load(f)
            self._scene = {
                'plan_signature': k['plan_signature'],
                'geometry_signature': k['geometry_signature'],
                'solids': k['solid_count'], 'glb': k['glb'],
                'stage': asama, 'stages': k['stages']}
            break
        return self._scene


# ---------------------------------------------------------------------------
# Çocuk süreç
# ---------------------------------------------------------------------------
def run_full_assembly(input_path, out_dir, progress=None):
    """Montajı kurar; dosyaları ``out_dir``e yazar, özetini döndürür.

    ``build_full_assembly`` ilerleme geri çağrısı almaz. Bu işlev yalnız kendi
    sürecinde koştuğu için parça kurucusu ve çift ölçümü burada sayaçla
    sarılır; hesapları değişmez."""
    with open(input_path, encoding='utf-8') as f:
        girdi = json.load(f)
    from hrma.export import cad_workers
    with cad_workers.session(_pool_workers(girdi['motor_type'])):
        return _run_full_assembly(girdi, out_dir, progress)


def _run_full_assembly(girdi, out_dir, progress):
    from hrma.export import (assembly_feed, assembly_full,
                             assembly_interference, assembly_mass,
                             assembly_mates, assembly_sequence,
                             assembly_solids, motor_assembly)
    from hrma.export.assembly_full import build_full_assembly
    from hrma.export.bom_export import assembly_bom_files
    sayac = {'done': 0, 'total': None}
    bildir = progress or (lambda *a, **k: None)

    parcalari_kur = assembly_solids.build_part_solids
    katiyi_kur = assembly_solids.build_part_solid
    cifti_olc = assembly_interference._occ_pair
    montaj_yaz = assembly_solids.write_assembly_step
    ek_kur = assembly_feed.build_extra_solids
    ek_olc = assembly_feed.extra_interference
    ek_bitir = assembly_feed.finish_extra_interference
    havuzda_olc = assembly_interference.measure_in_pool
    ekle = assembly_feed.attach_to_plan
    boyutla = assembly_full.size_full_motor
    egrile = assembly_full.draw_true_curves
    ek_istek = girdi.get('extra_groups', True) is not False
    kayit = {'stages': 1}

    def _boyutla(*a, **k):
        kayit['plan'] = boyutla(*a, **k)
        return kayit['plan']

    def _egrile(plan):
        kayit['plan'] = egrile(plan)
        return kayit['plan']

    def _ekle(plan, ek):
        """Ek grupların kaydı çıktı: son aşama artık bilinir."""
        kayit['plan'] = ekle(plan, ek)
        kayit['ek'] = ek
        if ek['parts']:
            kayit['stages'] = SCENE_STAGE_PUMPS if ek['pumps'] \
                else SCENE_STAGE_FEED
        return kayit['plan']

    # Eşleşme, sıra ve kütle ekran kaydı için bir kez hesaplanır; montaj aynı
    # sonucu alır.
    tekler = {(assembly_mates, 'find_mates'): None,
              (assembly_sequence, 'plan_sequence'): None,
              (assembly_mass, 'mass_properties'): None}

    def _bir_kez(asil):
        bellek = {}

        def sar(models, *a, **k):
            if id(models) not in bellek:
                bellek[id(models)] = asil(models, *a, **k)
            return bellek[id(models)]
        return sar

    def _parcalar(models):
        n = len(models)
        sayac['total'] = n + n * (n - 1) // 2
        bildir('solids', 0, sayac['total'])
        katilar = parcalari_kur(models)
        bildir('scene', sayac['done'], sayac['total'])
        kayit['models'], kayit['solids'] = models, katilar
        _sahne(SCENE_STAGE_ENGINE)
        return katilar

    def _sahne(asama, ek_katilar=None):
        kayit['scene_signature'], kayit['mesh'] = _write_scene(
            kayit['plan'], kayit['models'], kayit['solids'], girdi, out_dir,
            stage=asama, stages=kayit['stages'], extra=kayit.get('ek'),
            extra_solids=ek_katilar, base=kayit.get('mesh'))

    def _ek_parcalar(ek, *a, **k):
        """Ek katılar aşama aşama; her aşamada ekran modeli yenilenir."""
        # Ek parçası olmayan motorda sayaç yoktur (kesir de yazılmaz).
        n = {'done': 0, 'total': len(ek['parts']) or None}

        def biten(ad):
            n['done'] += 1
            bildir('extra_solids', n['done'], n['total'], detail=ad)
        bildir('extra_solids', 0, n['total'])
        out = ek_kur(ek, progress=biten, stages=('feed',))
        if out:
            _sahne(SCENE_STAGE_FEED, out)
        if ek['pumps']:
            out.update(ek_kur(ek, progress=biten, stages=('pumps',)))
            _sahne(SCENE_STAGE_PUMPS, out)
        return out

    def _ek_sayaci():
        n = {'done': 0}

        def biten(*_c):
            n['done'] += 1
            bildir('extra_interference', n['done'], None)
        bildir('extra_interference')
        return biten

    def _ek_cakisma(*a, **k):
        return ek_olc(*a, progress=_ek_sayaci())

    def _ek_topla(bitir, *a, **k):
        return ek_bitir(bitir, progress=_ek_sayaci())

    def _havuzda(*a, **k):
        """Yan süreçlerde ölçülen çiftler de toplanırken sayılır."""
        olcum = havuzda_olc(*a, **k)
        if olcum is None:
            return None

        def say(a, b):
            sonuc = olcum(a, b)
            sayac['done'] += 1
            bildir('interference', sayac['done'], sayac['total'],
                   detail=f'{a.name} / {b.name}')
            return sonuc
        return say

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
    plan_kur = motor_assembly.build_plan
    motor_assembly.build_plan = _memo_plan(plan_kur)
    for (modul, ad) in tekler:
        tekler[modul, ad] = getattr(modul, ad)
        setattr(modul, ad, _bir_kez(tekler[modul, ad]))
    assembly_full.size_full_motor = _boyutla
    assembly_full.draw_true_curves = _egrile
    assembly_feed.attach_to_plan = _ekle
    assembly_feed.build_extra_solids = _ek_parcalar
    assembly_feed.extra_interference = _ek_cakisma
    assembly_feed.finish_extra_interference = _ek_topla
    assembly_interference.measure_in_pool = _havuzda
    assembly_solids.build_part_solids = _parcalar
    assembly_solids.build_part_solid = _kati
    assembly_interference._occ_pair = _cift
    assembly_solids.write_assembly_step = _yaz
    try:
        plan, montaj = build_full_assembly(
            girdi['motor_data'], girdi['motor_type'],
            injector=girdi.get('injector'), mount=girdi.get('mount'),
            use_occ=True, extra_groups=ek_istek,
            step_path=os.path.join(out_dir, ASSEMBLY_STEP_NAME)
            if girdi.get('write_step', True) else None)
    finally:
        motor_assembly.build_plan = plan_kur
        assembly_feed.attach_to_plan = ekle
        assembly_feed.build_extra_solids = ek_kur
        assembly_feed.extra_interference = ek_olc
        assembly_feed.finish_extra_interference = ek_bitir
        assembly_interference.measure_in_pool = havuzda_olc
        assembly_solids.build_part_solids = parcalari_kur
        assembly_solids.build_part_solid = katiyi_kur
        assembly_interference._occ_pair = cifti_olc
        assembly_solids.write_assembly_step = montaj_yaz
        assembly_full.size_full_motor = boyutla
        assembly_full.draw_true_curves = egrile
        for (modul, ad), asil in tekler.items():
            setattr(modul, ad, asil)
    if kayit['scene_signature'] != montaj['geometry_signature']:
        # Ekran modeli başka motorun olamaz: iş hata ile biter.
        raise RuntimeError('the on-screen model and the STEP assembly carry '
                           'different geometry signatures')
    bildir('package')
    ozet = _summary(plan, montaj)
    odalar = assembly_solids.assembly_chambers(girdi['motor_data'])
    if odalar > 1:
        ozet['chambers'] = {'count': odalar, 'drawn': 1}
    if 'step' not in montaj:        # imalat reddi: yalnız ekran modeli
        return ozet
    for ad, metin in assembly_bom_files(montaj, ozet).items():
        if ad == 'README.txt':
            metin += _extra_readme(montaj) + _thrust_frame_readme(
                ozet['thrust_frame_on_flange']) + _chamber_readme(odalar)
        elif ad == 'parts_list.json' and odalar > 1 \
                and 'extra' not in montaj['mass']:
            metin = json.dumps(dict(json.loads(metin), chambers={
                'count': odalar, 'drawn': 1}), ensure_ascii=False, indent=1,
                allow_nan=False)
        elif ad == 'parts_list.json' and 'extra' in montaj['mass']:
            liste = json.loads(metin)
            liste['mass']['extra'] = montaj['mass']['extra']
            liste['order_not_defined'] = _order_not_defined(montaj)
            liste['thrust_frame_on_flange'] = ozet['thrust_frame_on_flange']
            if odalar > 1:
                liste['chambers'] = {'count': odalar, 'drawn': 1}
            metin = json.dumps(liste, ensure_ascii=False, indent=1,
                               allow_nan=False)
        with open(os.path.join(out_dir, ad), 'w', encoding='utf-8') as f:
            f.write(metin)
    return ozet


def _memo_plan(kur):
    """``build_plan``: aynı motorun planını parça modülleri ve ekran kaydı
    bir montajda yirmiden çok kez ister. Girdi aynıysa ilk sonucun kopyası
    döner; yalnız montajın çocuk sürecinde."""
    import pickle
    bellek = {}

    def build_plan(*a, **k):
        anahtar = pickle.dumps((a, sorted(k.items())))
        if anahtar not in bellek:
            bellek[anahtar] = pickle.dumps(kur(*a, **k))
        return pickle.loads(bellek[anahtar])
    return build_plan


def _write_scene(plan, models, solids, request_body, out_dir,
                 stage=SCENE_STAGE_ENGINE, stages=1, extra=None,
                 extra_solids=None, base=None):
    """Ekran modeli + kaydı; döner ``(geometri imzası, ağ)``.

    İmza son aşamada STEP'in kök adındakiyle aynıdır. ``extra_solids``: bu
    aşamaya kadar kurulan ek katılar; ``base``: önceki aşamanın ağı."""
    from hrma.export import (assembly_bom, assembly_feed,
                             assembly_interference, assembly_mass,
                             assembly_mates, assembly_sequence)
    from hrma.export.assembly_solids import assembly_chambers
    from hrma.export.assembly_model import (contact_tolerance_mm,
                                            part_records)
    from hrma.export.export_workspace import atomic_write
    from hrma.export.glb_export import (TRIANGLE_BUDGET, scene_record,
                                        tessellate_assembly, write_glb)
    from hrma.export.motor_assembly import build_plan, geometry_signature
    tip, md = request_body['motor_type'], request_body['motor_data']
    atilan = {a['id'] for a in models.rejected}
    kayitlar = [p for p in part_records(plan) if p['id'] not in atilan]
    # Sayfanın planı ve 3B ağın künyesi bu imzayı taşır.
    plan_imza = build_plan(md, tip, injector=request_body.get('injector'))[
        'plan_signature']
    es = assembly_mates.find_mates(models)
    sira = assembly_sequence.plan_sequence(models, es['mates'])
    kutle = assembly_mass.mass_properties(models, tip, md)
    liste = assembly_bom.bill_of_materials(
        models, kutle, not_modelled=plan.get('not_modelled'))
    contalar = {m.id: assembly_interference.seal_squeeze(
        m, models, contact_tolerance_mm())
        for m in models.values() if m.is_seal}
    hizalar = assembly_mates.hole_alignment(models)
    if extra_solids:
        g = assembly_feed.extend_records(extra, extra_solids, models, solids,
                                         es, sira, kutle, liste)
        models, solids, es, sira, kutle, liste = (g[k] for k in (
            'models', 'solids', 'mates', 'sequence', 'mass', 'bom'))
        kayitlar = kayitlar + [p for p in extra['parts']
                               if p['id'] in extra_solids]
    imza = geometry_signature(kayitlar)
    butce = TRIANGLE_BUDGET if base is None else EXTRA_STAGE_TRIANGLES
    aglar, rapor = tessellate_assembly(models, solids, budget=butce,
                                       base=base)
    ozet = write_glb(models, aglar, rapor, os.path.join(
        out_dir, scene_file(SCENE_GLB_NAME, stage)), tip, imza, plan_imza,
        chambers=assembly_chambers(md))
    kayit = scene_record(models, sira, es, kutle, liste, contalar, hizalar,
                         tip, imza, plan_imza)
    # Çok odalı motorda ekran "N odadan biri" yazar.
    kayit.update(glb=ozet, stage=stage, stages=stages,
                 chambers={'count': assembly_chambers(md), 'drawn': 1})
    if stage < stages:
        # Sonraki aşamada gelecek parçalar "çizilmedi" değildir; adlarıyla.
        var = {p['id'] for p in kayitlar}
        kayit['pending_groups'] = sorted({
            p['group'] for p in extra['parts'] if p['id'] not in var}) \
            if extra else []
    atomic_write(os.path.join(out_dir, scene_file(SCENE_JSON_NAME, stage)),
                 json.dumps(kayit, ensure_ascii=False,
                            allow_nan=False).encode('utf-8'))
    return imza, (aglar, rapor)


def _order_not_defined(montaj):
    """Takma sırası kayıtsız parçalar: yeri bağlı olmayanlar ve bütün olarak
    takılan turbopompaların kendi parçaları."""
    s = montaj['sequence']
    return list(s.get('not_sequenced') or ()) + [
        {'part': i, 'name': ad, 'group': u['group'], 'code': u['code'],
         'reason_key': u['reason_key'], 'reason': u['reason']}
        for u in s.get('units_without_order') or ()
        for i, ad in zip(u['parts'], u['names'])]


def _extra_readme(montaj):
    """README'nin ek grup bölümü (TR, EN); ek grup yoksa boş."""
    ek = montaj['mass'].get('extra')
    if not ek:
        return ''
    n = len(_order_not_defined(montaj))
    kg = f"{ek['mass_kg']:.5g} kg"
    return '\n'.join([
        '', '-' * 60, '', 'BESLEME, GİMBAL VE TURBOPOMPA',
        f'Ek grupların kütlesi: {kg}. Yukarıdaki boş kütleye GİRMEZ.',
        *(['Malzemesinin yoğunluğu bilinmeyen parçalar bu toplamda yoktur: '
           + ', '.join(e['part'] for e in ek['missing_inputs'])]
          if ek['missing_inputs'] else []),
        f'Takma sırası tanımlı olmayan parça: {n}. Adları parts_list.json '
        'dosyasının order_not_defined alanındadır.' if n else '',
        '', 'FEED SYSTEM, GIMBAL AND TURBOPUMPS',
        f'Mass of the extra groups: {kg}. It is NOT in the empty mass above.',
        *(['Parts without a known material density are not in this total: '
           + ', '.join(e['part'] for e in ek['missing_inputs'])]
          if ek['missing_inputs'] else []),
        f'Parts whose build order is not defined: {n}. Their names are in '
        'the order_not_defined field of parts_list.json.' if n else '', ''])


def _thrust_frame_readme(c):
    """README'nin itki çerçevesi bölümü (TR, EN); denetim yoksa boş."""
    if not c or c.get('moment_n_m') is None:
        return ''
    from hrma.analysis.thrust_frame_flange import CRITERION_TEXT
    tr, en = CRITERION_TEXT[c['governing']]
    sayi = (f"{c['moment_n_m']:.4g} N·m",
            f"{c['governing_sf']:.3g}", f"{c['governing_required']:.3g}")
    return '\n'.join([
        '', '-' * 60, '', 'KUBBE FLANŞI VE İTKİ ÇERÇEVESİ',
        f'Gimbalin ek yerine getirdiği moment {sayi[0]}. En düşük emniyet '
        f'{sayi[1]} (gereken {sayi[2]}): {tr}.'
        + ('' if c['ok'] else ' BİRLEŞİM BU YÜKÜ TAŞIMIYOR.'),
        '', 'DOME FLANGE AND THRUST FRAME',
        f'The gimbal brings a moment of {sayi[0]} to the joint. Lowest '
        f'safety factor {sayi[1]} (required {sayi[2]}): {en}.'
        + ('' if c['ok'] else ' THE JOINT DOES NOT CARRY THIS LOAD.'), ''])


def _chamber_readme(n):
    """README'nin çok odalı motor notu (TR, EN); tek odada boş."""
    if n <= 1:
        return ''
    return '\n'.join([
        '', '-' * 60, '', 'ÇOK ODALI MOTOR',
        f'Motorun {n} özdeş odası var; bu dosyalar birini taşır. Parça '
        'adetleri ve kütleler de bir oda içindir. Odaların birbirine göre '
        'yeri ve ortak hatları hesaplanmaz, çizilmez.',
        '', 'MULTI-CHAMBER ENGINE',
        f'The engine has {n} identical chambers; these files carry one of '
        'them. Part quantities and masses are for one chamber too. The '
        'positions of the chambers relative to each other and their shared '
        'lines are not calculated or drawn.', ''])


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
    cerceve = (plan.get('checks') or {}).get('thrust_frame_on_flange')
    if cerceve and cerceve['ok'] is not True:
        sorunlar.append('thrust_frame_load_on_flange')
    return {
        'motor_type': montaj['motor_type'],
        'geometry_signature': montaj['geometry_signature'],
        'records': len(plan['parts']) + sum(
            len(g['parts']) for g in plan.get('extra_groups') or ()),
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
        'extra_groups': None if 'extra' not in kutle else {
            'mass_kg': kutle['extra']['mass_kg'],
            'groups_kg': kutle['extra']['groups_kg'],
            'missing_density': [e['part'] for e in
                                kutle['extra']['missing_inputs']],
            'order_not_defined': [q['part'] for q in
                                  _order_not_defined(montaj)],
            'pairs_checked': montaj['interference']['extra'][
                'pairs_checked']},
        'thrust_frame_on_flange': cerceve,
        'step': None if 'step' not in montaj else {
            k: montaj['step'][k] for k in (
                'solids_written', 'solids_read', 'names_ok', 'ok', 'bytes',
                'schema')}}


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
def _pool_workers(motor_type):
    """Montajın yan süreç sayısı. Kanallı cidarı ve turbopompası olan tek
    motor sıvıdır; ötekilerde süreç açmak kazandığından çok bekletir."""
    from hrma.export.cad_workers import worker_count
    return worker_count() if motor_type == 'liquid' else 0


def _memory_limit(motor_type):
    """İşin bellek sınırı bütün süreç grubunadır: yan süreçlerin payı
    eklenir, yoksa sağlam bir montaj sınırda durdurulurdu."""
    from hrma.export.cad_workers import WORKER_MEMORY_BYTES
    return ASSEMBLY_MEMORY_LIMIT_BYTES \
        + _pool_workers(motor_type) * WORKER_MEMORY_BYTES


def _refusal(body):
    """``/api/export-step`` ile aynı kapılar.

    Döner ``(ret, imalat)``: ``ret`` işi hiç başlatmayan ``(yanıt, 422)`` ya
    da ``None``; ``imalat`` imalat emniyeti ret gövdesi (JSON) ya da
    ``None``: o motorun yalnız ekran modeli kurulur (karar A4-2).

    Tane kesiti kapısı yoktur: tam montaj yıldız, finocyl ve çok portlu
    taneyi gerçek kesitiyle kurar."""
    from hrma import app as uygulama
    md = body.get('motor_data')
    if not isinstance(md, dict) or not md:
        return (jsonify({
            'status': 'error', 'error': 'missing_export_geometry',
            'message': 'motor_data must be the solver result object.',
            'invalid_fields': [{'field': 'motor_data',
                                'reason': 'not_supplied'}]}), 422), None
    urun = 'Full motor assembly (STEP)'
    for kapi in (
            lambda: uygulama._reject_unexportable_geometry(md),
            lambda: uygulama._reject_unresolved_export_units(md),
            lambda: uygulama._reject_invalid_result(md, 'step', urun),
            lambda: uygulama._reject_nozzle_contour(md, urun)):
        ret = kapi()
        if ret is not None:
            return ret, None
    imalat = uygulama._reject_manufacturing_safety(md, urun)
    return None, None if imalat is None else imalat[0].get_json()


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
    sahne = kayit.scene()
    return {
        'state': kod, 'message': {'tr': tr, 'en': en},
        'downloadable': durum == 'done' and kod == 'done'
        and kayit.refusal is None,
        # İmalat dosyası verilmeyen motor: ekran modeli gelir, STEP gelmez.
        'manufacturing_refusal': kayit.refusal,
        'elapsed_s': rapor['elapsed_s'],
        'peak_memory_bytes': rapor['peak_memory_bytes'],
        'progress': None if son is None else {
            'stage': son['stage'],
            'stage_text': {'tr': asama[0], 'en': asama[1]} if asama else None,
            'done': son.get('done'), 'total': son.get('total'),
            'fraction': son['fraction'], 'detail': son.get('detail')},
        'scene': dict({'ready': sahne is not None}, **(sahne or {})),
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


def _request_key(motor_data, motor_type, injector, mount, extra=True):
    """Aynı motorun isteği: gövdenin kanonik özeti (proje adı girmez)."""
    metin = json.dumps([motor_type, motor_data, injector, mount, extra],
                       sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(metin.encode('utf-8')).hexdigest()


def _reusable(key):
    """Aynı girdinin koşan ya da başarıyla biten işi; kilit altında."""
    for k, v in _isler.items():
        if v.key == key and v.job.state in ('running', 'done'):
            return k, v
    return None


@cad_api.route('/api/cad/assembly', methods=['POST'])
def start_assembly():
    """Tam motor montajını başlatır. Aynı anda tek montaj koşar."""
    from hrma.constants import MOTOR_TYPES
    from hrma.export.export_workspace import new_workspace
    from hrma.utils.input_guard import safe_name
    from hrma.utils.job_process import JobProcessError, ProcessJob
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({'status': 'error', 'error': 'invalid_request_body',
                        'message': 'The request body must be a JSON '
                                   'object.'}), 400
    # Tür burada, CAD çekirdeği yüklenmeden denetlenir: ``step_export``un
    # denetleyicisini içe aktarmak build123d'yi sunucu sürecine yükler ve ilk
    # istek (hatalı istek de) 4-6 s beklerdi. Katılar zaten ayrı süreçte.
    ham = body.get('motor_type')
    tip = ham.strip().lower() if isinstance(ham, str) else ham
    hata = None
    if tip in (None, ''):
        tip = None
    elif not isinstance(tip, str) or tip not in MOTOR_TYPES:
        hata = (f'motor_type {str(ham)[:40]!r} is not a motor type: expected '
                f'one of {list(MOTOR_TYPES)}.')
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
    # Sayı kapısı turbopompa ucununkiyle aynı (hrma/api_turbopompa.py): 0 g
    # yük katsayısı kelepçe emniyetinde sıfıra bölüyor, montaj işi adsız
    # düşüyordu; eksi ofset ve ivme çözücüde ValueError veriyordu.
    for alan, sifir in (('line_load_factor_g', False),
                        ('slew_acceleration_deg_s2', False),
                        ('thrust_offset_mm', True)):
        v = (body.get('mount') or {}).get(alan)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or \
                not abs(v) < 1e6 or v < 0 or (v == 0 and not sifir):
            return jsonify({
                'status': 'error', 'error': 'invalid_export_inputs',
                'message': f'mount.{alan} must be a '
                           + ('non-negative' if sifir else 'positive')
                           + ' number.',
                'invalid_fields': [{'field': f'mount.{alan}',
                                    'reason': 'out_of_range'}]}), 422
    if body.get('extra_groups') not in (None, True, False):
        return jsonify({
            'status': 'error', 'error': 'invalid_export_inputs',
            'message': 'extra_groups must be true or false.',
            'invalid_fields': [{'field': 'extra_groups',
                                'reason': 'not_a_boolean'}]}), 422
    ret, imalat = _refusal(body)
    if ret is not None:
        return ret
    md = body['motor_data']
    ek = body.get('extra_groups') is not False
    anahtar = _request_key(md, tip, body.get('injector'), body.get('mount'),
                           ek)
    ad = next((safe_name(a) for a in (body.get('project_name'),
                                      md.get('motor_name'))
               if isinstance(a, str) and a.strip()), safe_name(None))
    with _kilit:
        eski = _reusable(anahtar) if body.get('reuse') is True else None
        if eski is not None:
            eski[1].started = time.time()       # son kullanılan saklanır
            return jsonify({'status': 'accepted', 'job_id': eski[0],
                            'reused': True, **_state_payload(eski[1])}), 200
        kosan = next((k for k, v in _isler.items()
                      if v.job.state == 'running'), None)
        if kosan is not None and body.get('reuse') is True:
            # Ekran sırasını bekler: bu bir hata değil, durumdur.
            return jsonify({'status': 'busy', 'job_id': kosan}), 200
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
                       'mount': body.get('mount'), 'extra_groups': ek,
                       'write_step': imalat is None}, f)
        try:
            is_ = ProcessJob(
                'hrma.api_cad:run_full_assembly',
                {'input_path': yol, 'out_dir': klasor},
                timeout_s=ASSEMBLY_TIMEOUT_S,
                memory_limit_bytes=_memory_limit(tip), threads=1)
        except (JobProcessError, OSError) as exc:
            shutil.rmtree(klasor, ignore_errors=True)
            return jsonify({'status': 'error',
                            'error': 'assembly_job_not_started',
                            'message': str(exc)}), 503
        kimlik = uuid.uuid4().hex
        _isler[kimlik] = _AssemblyJob(is_, klasor, ad, tip, anahtar,
                                      imalat)
    return jsonify({'status': 'accepted', 'job_id': kimlik, 'reused': False,
                    **_state_payload(_isler[kimlik])}), 202


@cad_api.route('/api/cad/assembly/<job_id>', methods=['GET'])
def assembly_status(job_id):
    kayit, ret = _find(job_id)
    return ret or jsonify({'status': 'success', 'job_id': job_id,
                           **_state_payload(kayit)})


def _scene_file(job_id, name, mimetype):
    """Ekran modelinin dosyası; imzalar başlıkta. ``?stage=n``: o aşama."""
    kayit, ret = _find(job_id)
    if ret:
        return ret
    sahne = kayit.scene()
    if sahne is None:
        durum = _state_payload(kayit)
        return jsonify({'status': 'error', 'error': 'scene_not_ready',
                        'message': durum['message']['en'],
                        'job_id': job_id, 'state': durum['state']}), 409
    asama = sahne['stage']
    istenen = request.args.get('stage')
    if istenen is not None:
        if not istenen.isdigit() or not 1 <= int(istenen) <= asama:
            return jsonify({
                'status': 'error', 'error': 'scene_stage_not_ready',
                'message': f'The on-screen model has stages 1 to {asama}.',
                'job_id': job_id, 'stage': asama}), 409
        asama = int(istenen)
    y = send_file(os.path.join(kayit.folder, scene_file(name, asama)),
                  mimetype=mimetype, conditional=False)
    y.headers['X-HRMA-Plan-Signature'] = sahne['plan_signature']
    if asama == sahne['stage']:
        y.headers['X-HRMA-Geometry-Signature'] = sahne['geometry_signature']
    y.headers['X-HRMA-Scene-Stage'] = str(asama)
    y.headers['Cache-Control'] = 'no-store'
    return y


@cad_api.route('/api/cad/assembly/<job_id>/model.glb', methods=['GET'])
def assembly_model(job_id):
    """STEP'e yazılan katıların GLB'si."""
    return _scene_file(job_id, SCENE_GLB_NAME, 'model/gltf-binary')


@cad_api.route('/api/cad/assembly/<job_id>/scene', methods=['GET'])
def assembly_scene(job_id):
    """Parça, takma adımı, eşleşme ve kütle kaydı."""
    return _scene_file(job_id, SCENE_JSON_NAME, 'application/json')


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
    if kayit.refusal is not None:       # STEP gibi: aynı gövde, aynı kod
        return jsonify(kayit.refusal), 422
    durum = _state_payload(kayit)
    if not durum['downloadable']:
        return jsonify({'status': 'error', 'error': 'assembly_not_available',
                        'message': durum['message']['en'],
                        'job_id': job_id, 'state': durum['state']}), 409
    from hrma.app import _zip_files
    ad = kayit.name
    dosyalar = {}
    for dosya in sorted(os.listdir(kayit.folder)):
        if dosya in _INTERNAL_FILES or _is_scene_file(dosya):
            continue
        dosyalar[f'{ad}_{dosya}'] = os.path.join(kayit.folder, dosya)
    with open(os.path.join(kayit.folder, 'README.txt'),
              encoding='utf-8') as f:
        metin = f.read()
    return send_file(_zip_files(dosyalar, readme_text=metin),
                     as_attachment=True, mimetype='application/zip',
                     download_name=f'{ad}_full_motor_assembly.zip')

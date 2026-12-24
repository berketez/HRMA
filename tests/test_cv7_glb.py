"""CV-7: ekrandaki model (GLB) = indirilen STEP.

Aynı katılar bir kez kurulur; STEP yaprakları, GLB düğümleri, hacimler,
imzalar ve sahne kaydı birbirine karşı sınanır. Okuyucu (``glb.js``) aynı
dosyayı Node'da açar ve kesit alanını OCC'nin kesitiyle kıyaslar.
"""
import json
import math
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

pytest.importorskip('build123d')
np = pytest.importorskip('numpy')

from tests.test_v310_api_cad import _izle, client  # noqa: E402,F401

KOK = Path(__file__).resolve().parents[1]
JS = KOK / 'hrma/static/ui/js'
KESIT_D_MM = 0.002          # montaj.js: simetri düzleminden 2 µm kayma


@pytest.fixture(scope='module')
def kati(client):  # noqa: F811
    """Örnek katı, arka kapağı cıvatalı: varsayılan segmanda motorda cıvata
    kalmaz, bu dosya cıvataların yerleşimini ve dişini de sınar."""
    from tests.test_example_projects import (ENDPOINTS, HEADERS,
                                             calculate_payload,
                                             load_example_doc)
    r = client.post(ENDPOINTS['solid'], headers=HEADERS, json=dict(
        calculate_payload('solid',
                          load_example_doc('solid')['inputs']['fields']),
        aft_closure_joint='bolted'))
    assert r.status_code == 200
    return dict(r.get_json(), motor_name='CV7')


@pytest.fixture(scope='module')
def montaj(kati, tmp_path_factory):  # noqa: F811
    """Katı örneğin katıları, GLB'si, STEP'i ve sahne kaydı (iş kodunun
    kendisi, bu süreçte)."""
    from hrma import api_cad
    from hrma.export import assembly_solids
    d = tmp_path_factory.mktemp('cv7')
    (d / 'girdi.json').write_text(json.dumps({
        'motor_data': kati, 'motor_type': 'solid', 'injector': None,
        'mount': None}))
    tut = {}
    asil = assembly_solids.build_part_solids

    def sar(models):
        tut['models'], tut['solids'] = models, asil(models)
        return tut['solids']
    assembly_solids.build_part_solids = sar
    sira = []
    try:
        ozet = api_cad.run_full_assembly(
            str(d / 'girdi.json'), str(d),
            lambda s, *a, **k: sira.append(s))
    finally:
        assembly_solids.build_part_solids = asil
    from hrma.export.glb_export import read_glb
    belge, dugum = read_glb(d / api_cad.SCENE_GLB_NAME)
    return {'dizin': d, 'ozet': ozet, 'asamalar': sira, 'belge': belge,
            'dugum': dugum, **tut,
            'sahne': json.loads((d / api_cad.SCENE_JSON_NAME).read_text())}


def test_dugum_adlari_step_yapraklaridir(montaj):
    from hrma.api_cad import ASSEMBLY_STEP_NAME
    from hrma.export.assembly_solids import read_step_leaves
    step = read_step_leaves(montaj['dizin'] / ASSEMBLY_STEP_NAME)
    assert sorted(s['name'] for s in step) == \
        sorted(d['name'] for d in montaj['dugum'])
    # Kök adı da aynı: imza dosyanın içinde okunur.
    b = montaj['belge']
    kok = b['nodes'][b['scenes'][0]['nodes'][0]]
    assert {s['path'][0] for s in step} == {kok['name']}
    assert kok['scale'] == [0.001] * 3


def test_imza_step_glb_ve_plan_ayni(montaj, kati, client):  # noqa: F811
    ek = montaj['belge']['asset']['extras']
    assert ek['geometry_signature'] == montaj['ozet']['geometry_signature']
    assert ek['geometry_signature'] == montaj['sahne']['geometry_signature']
    plan = client.post('/api/ui/cad-plan', json={
        'motor_type': 'solid', 'results': kati}).get_json()
    assert ek['plan_signature'] == plan['plan_signature'] == \
        montaj['sahne']['plan_signature']


def test_3b_agin_kunyesi_ayni_plan_imzasini_tasir(montaj, kati):
    from hrma.fea3d.model import ModelMeta
    from hrma.export.motor_assembly import build_plan
    meta = ModelMeta(build_plan(kati, 'solid')['plan_signature'], None, None)
    assert meta.plan_signature == \
        montaj['belge']['asset']['extras']['plan_signature']


def test_hacim_kapalilik_ve_ucgen_butcesi(montaj):
    from hrma.export.glb_export import (TRIANGLE_BUDGET, mesh_volume_mm3,
                                        open_edge_count)
    m = montaj['sahne']
    birim = {p['id']: p['volume_mm3'] / p['count'] for p in m['parts']}
    top = gercek = ucgen = 0.0
    for d in montaj['dugum']:
        V = mesh_volume_mm3(d['P'], d['T'])
        assert abs(V / birim[d['part_id']] - 1.0) <= 0.01, d['name']
        assert open_edge_count(d['P'], d['T']) == 0, d['name']
        top += V
        gercek += birim[d['part_id']]
        ucgen += len(d['T'])
    assert abs(top / gercek - 1.0) <= 0.003
    assert 0 < ucgen <= TRIANGLE_BUDGET
    assert ucgen == montaj['belge']['asset']['extras']['mesh']['triangles']


def test_normaller_yuzeyin_normali(montaj):
    for d in montaj['dugum']:
        boy = np.linalg.norm(d['N'], axis=1)
        assert np.abs(boy - 1.0).max() <= 1e-3, d['name']
    # Gövde borusunun dış silindirinde normal tam radyaldir (faset yok).
    b = next(d for d in montaj['dugum'] if d['name'] == 'case_tube')
    r = np.hypot(b['P'][:, 1], b['P'][:, 2])
    dis = (r > r.max() - 1e-3) & (np.abs(b['N'][:, 0]) < 0.5)
    assert dis.sum() > 50
    cos = (b['N'][dis, 1] * b['P'][dis, 1]
           + b['N'][dis, 2] * b['P'][dis, 2]) / r[dis]
    assert math.degrees(math.acos(min(1.0, float(cos.min())))) <= 1.0


def test_ozgun_katiya_ag_yapismaz(montaj):
    """Üçgenleme kopyada: ağ yapışan katıda OCC kutusu değişebilir."""
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    for f in montaj['solids']['S09'][0].faces():
        assert BRep_Tool.Triangulation_s(f.wrapped, TopLoc_Location()) is None


def test_ekran_modeli_cakisma_olcumunden_once(montaj):
    a = montaj['asamalar']
    assert a.index('solids') < a.index('scene') < a.index('interference')


def test_sahne_kaydi_montajin_alanlari(montaj):
    from hrma.export.assembly_mass import mass_properties
    from hrma.export.assembly_mates import find_mates
    from hrma.export.assembly_sequence import plan_sequence
    M, s = montaj['models'], montaj['sahne']
    kutle = mass_properties(M, 'solid', json.loads(
        (montaj['dizin'] / 'girdi.json').read_text())['motor_data'])
    for p in s['parts']:
        k = kutle['parts'][p['id']]
        assert p['mass_kg'] == k['mass_kg'], p['id']
        assert p['volume_mm3'] == k['volume_mm3'], p['id']
    sira = plan_sequence(M, find_mates(M)['mates'])
    assert s['sequence'] == json.loads(json.dumps(sira))
    # Beklenen katı sayısı birleşim hesabından: cıvata başına bir cıvata, bir
    # somun, iki pul; öteki kayıtlar tek katıdır.
    from hrma.export.assembly_full import size_full_motor
    girdi = json.loads((montaj['dizin'] / 'girdi.json').read_text())
    birlesim = size_full_motor(girdi['motor_data'], 'solid')['checks'][
        'joints']
    civata = sum(int(b['designation'].split(' x ')[0])
                 for b in birlesim.values() if b.get('designation'))
    tekli = sum(not m.instances for m in M.values())
    assert civata > 0
    assert s['solid_count'] == len(montaj['dugum']) == tekli + 4 * civata
    # Son adımdan sonra her yerleşim kendi yerinde: bütün hareketler 0'a iner.
    son = {}
    for a in s['sequence']['steps']:
        for h in a['moves']:
            for i in h['instances'] or [0]:
                son[h['part'], i] = h['to_mm']
    assert max(abs(v) for o in son.values() for v in o) <= 1e-6
    assert {k[0] for k in son} == {p['id'] for p in s['parts']}


def test_civata_disi_standart_tablodan(montaj):
    from hrma.data.fastener_tables import THREAD_PITCH_MM
    c = [p for p in montaj['sahne']['parts'] if p['family'] == 'hex_bolt']
    assert c
    for p in c:
        d = p['thread']['nominal_diameter_mm']
        assert p['thread']['pitch_mm'] == THREAD_PITCH_MM[f'M{d:g}']
        assert f'M{d:g}' in p['designation']


# ---------------------------------------------------------------------------
# Uçlar ve önbellek
# ---------------------------------------------------------------------------
def test_ayni_girdi_yeniden_hesaplanmaz(client, kati):  # noqa: F811
    from tests.test_example_projects import HEADERS
    import time
    # İşaret alanı gövdenin özetini değiştirir: aynı motoru daha önce kuran bir
    # test (CI'da tek süreç) bu isteği hazır bulmasın.
    g = {'motor_data': dict(kati, sinama_isareti='ayni_girdi'),
         'motor_type': 'solid', 'reuse': True}
    r = client.post('/api/cad/assembly', headers=HEADERS, json=g)
    assert r.status_code == 202 and r.get_json()['reused'] is False
    k = r.get_json()['job_id']
    # Koşarken gelen aynı istek 409 değil, aynı işe katılır.
    r2 = client.post('/api/cad/assembly', headers=HEADERS, json=g)
    assert (r2.status_code, r2.get_json()['job_id']) == (200, k)
    son = _izle(client, k)[-1]
    assert son['state'] == 'done' and son['scene']['ready']
    t = time.perf_counter()
    r3 = client.post('/api/cad/assembly', headers=HEADERS, json=g)
    glb = client.get(f"/api/cad/assembly/{r3.get_json()['job_id']}/model.glb")
    assert time.perf_counter() - t < 1.0
    assert r3.get_json()['reused'] is True and glb.status_code == 200
    assert glb.mimetype == 'model/gltf-binary'
    assert glb.headers['X-HRMA-Geometry-Signature'] == \
        son['summary']['geometry_signature']
    assert struct.unpack_from('<4sII', glb.data) == (b'glTF', 2, len(glb.data))
    # Girdi değişirse iş de değişir: anahtar gövdenin özetidir.
    from hrma.api_cad import _request_key
    a = _request_key(kati, 'solid', None, None)
    assert a != _request_key(dict(kati, chamber_pressure=1.0), 'solid',
                             None, None)
    # Ekranın isteği başka motorun işini görünce hata değil sıra bilgisi alır.
    r4 = client.post('/api/cad/assembly', headers=HEADERS, json=dict(
        g, motor_data=dict(kati, motor_name='BASKA')))
    assert r4.status_code == 202
    r5 = client.post('/api/cad/assembly', headers=HEADERS, json=g | {
        'motor_data': dict(kati, motor_name='UCUNCU')})
    assert (r5.status_code, r5.get_json()) == (200, {
        'status': 'busy', 'job_id': r4.get_json()['job_id']})
    client.post(f"/api/cad/assembly/{r4.get_json()['job_id']}/cancel",
                headers=HEADERS, json={})
    # Paketin içinde ekran dosyaları yoktur (STEP + liste + README).
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(client.get(
        f'/api/cad/assembly/{k}/download').data))
    assert not [n for n in z.namelist() if 'engine_' in n]


def test_hazir_olmayan_model_409(client, monkeypatch):  # noqa: F811
    from hrma import api_cad

    class Sahte:
        state = 'running'

        def progress(self):
            return None

        def report(self):
            return {'elapsed_s': 0.0, 'peak_memory_bytes': None,
                    'message': None}
    monkeypatch.setitem(api_cad._isler, 'y', api_cad._AssemblyJob(
        Sahte(), '/yok', 'a', 'solid'))
    r = client.get('/api/cad/assembly/y/model.glb')
    assert (r.status_code, r.get_json()['error']) == (409, 'scene_not_ready')
    assert client.get('/api/cad/assembly/y').get_json()['scene'] == {
        'ready': False}


# ---------------------------------------------------------------------------
# Tarayıcı okuyucusu (Node)
# ---------------------------------------------------------------------------
NODE_BETIGI = """
import { createRequire } from 'module'; import fs from 'fs';
const [,, okuyucu, uc, dosya, d] = process.argv;
const req = createRequire(import.meta.url); globalThis.window = { THREE: req(uc) };
const G = await import(okuyucu); const b = fs.readFileSync(dosya);
const tampon = b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); let g;
try { g = G.glbOku(tampon); } catch (e) { console.log(JSON.stringify({ kod: e.kod, neden: e.message })); process.exit(0); }
const o = { kok: g.kok, plan: g.ek.plan_signature, ad: g.yaprak.map(q => q.ad), alan: {}, acik: 0 };
for (const q of g.yaprak) { const h = G.halkalar(q.ag, +d - q.ote[2]); o.acik += h.acik; const c = G.cokgenler(h), pos = [], idx = []; G.kapakYaz(c, pos, idx); let t = 0; for (let i = 0; i < idx.length; i += 3) { const [a, b2, e] = [0, 1, 2].map(k => idx[i + k] * 3); t += Math.abs((pos[b2] - pos[a]) * (pos[e + 1] - pos[a + 1]) - (pos[e] - pos[a]) * (pos[b2 + 1] - pos[a + 1])) / 2; } o.alan[q.ad] = [G.cokgenAlani(c), t]; }
console.log(JSON.stringify(o));
"""


def _node(tmp_path, dosya, d=KESIT_D_MM):
    node = shutil.which('node')
    if not node:
        pytest.skip('node yok')
    shutil.copy(JS / 'glb.js', tmp_path / 'glb.mjs')
    (tmp_path / 'kos.mjs').write_text(NODE_BETIGI)
    shutil.copy(KOK / 'hrma/static/vendor/three-0.128.0.min.js',
                tmp_path / 'three.cjs')
    r = subprocess.run([node, 'kos.mjs', './glb.mjs', './three.cjs',
                        str(dosya), str(d)], cwd=tmp_path,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


def _occ_kesit(kati, d):
    from build123d import Face, Plane
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    p = Plane(origin=(0, 0, d), z_dir=(0, 0, 1))
    yuz = p * Face.make_rect(6000, 6000)
    g = GProp_GProps()
    # Uyarlamalı toplama şart: sabit noktalı yol uzun eğri kenarlı yüzde
    # (sıvının kanallı astarı) alanı %3 fazla verir.
    BRepGProp.SurfaceProperties_s(
        BRepAlgoAPI_Common(yuz.wrapped, kati.wrapped).Shape(), g, 1e-5)
    return g.Mass()


def test_kesit_yuzu_occ_kesitiyle_ayni(montaj, tmp_path):
    from hrma.api_cad import SCENE_GLB_NAME
    from hrma.export.assembly_solids import node_names
    o = _node(tmp_path, montaj['dizin'] / SCENE_GLB_NAME)
    assert sorted(o['ad']) == sorted(d['name'] for d in montaj['dugum'])
    assert o['acik'] == 0           # bütün halkalar kapanır
    n = 0
    for m in montaj['models'].values():
        for ad, k in zip(node_names(m), montaj['solids'][m.id]):
            A = _occ_kesit(k, KESIT_D_MM)
            cokgen, ucgen = o['alan'][ad]
            if A < 1.0:
                assert cokgen < 1.5, ad
                continue
            n += 1
            assert abs(cokgen / A - 1.0) <= 0.015, (ad, cokgen, A)
            assert abs(ucgen / A - 1.0) <= 0.015, (ad, ucgen, A)
    assert n >= 20


@pytest.mark.parametrize('boz, kod', [
    (lambda b: b[:-4], 'unsupported_glb'),
    (lambda b: b.replace(b'hrma.engine_glb/1', b'hrma.engine_glb/9'),
     'unsupported_glb'),
    (lambda b: b.replace(b'"scale":[0.001,0.001,0.001]',
                         b'"scale":[1.000,1.000,1.000]'), 'unsupported_glb'),
])
def test_taninmayan_glb_adiyla_reddedilir(montaj, tmp_path, boz, kod):
    from hrma.api_cad import SCENE_GLB_NAME
    ham = (montaj['dizin'] / SCENE_GLB_NAME).read_bytes()
    yeni = boz(ham)
    assert yeni != ham
    (tmp_path / 'bozuk.glb').write_bytes(yeni)
    assert _node(tmp_path, tmp_path / 'bozuk.glb')['kod'] == kod

"""CAD geçişi (kart CV-8): dışa aktarılan her dosya aynı plan katılarından.

Ölçütler: ``docs/scofield/raw/OH/V310/cad-gecis/OLCUTLER.md`` (koddan önce
yazıldı). Girdiler örnek projelerin gerçek hesaplarıdır.
"""
import copy
import csv
import io
import json
import os
import re
import zipfile

import pytest

from tests.test_example_projects import (
    ENDPOINTS, HEADERS, calculate_payload, load_example_doc)

pytest.importorskip('build123d')
trimesh = pytest.importorskip('trimesh')
ezdxf = pytest.importorskip('ezdxf')

from hrma.constants import MOTOR_TYPES

TIPLER = MOTOR_TYPES


@pytest.fixture(scope='module')
def client(tmp_path_factory):
    os.environ.setdefault('HRMA_PROJECTS_DIR',
                          str(tmp_path_factory.mktemp('projeler')))
    os.environ.setdefault('BROWSER', 'echo')
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def govdeler(client):
    out = {}
    for tip in TIPLER:
        r = client.post(ENDPOINTS[tip], headers=HEADERS, json=calculate_payload(
            tip, load_example_doc(tip)['inputs']['fields']))
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        y = r.get_json()
        md = dict(y['motor'], injector=y.get('injector')) \
            if tip == 'hybrid' else dict(y)
        md['motor_name'] = f'CV8_{tip}'
        out[tip] = md
    return out


@pytest.fixture(scope='module')
def paketler(govdeler, tmp_path_factory):
    from hrma.export.step_export import (
        export_bundle_stl, generate_step_assembly)
    out = {}
    for tip, md in govdeler.items():
        d = str(tmp_path_factory.mktemp(tip))
        step = generate_step_assembly(md, d, motor_type=tip)
        yollar, rapor = export_bundle_stl(step.bundle, d)
        out[tip] = {'md': md, 'step': step, 'bundle': step.bundle,
                    'stl': {os.path.splitext(os.path.basename(y))[0]: y
                            for y in yollar}, 'rapor': rapor}
    return out


# -- STEP <-> plan <-> STL ---------------------------------------------------
@pytest.mark.parametrize('tip', TIPLER)
def test_step_katilari_planin_parcalari(paketler, tip):
    from hrma.export.assembly_solids import _adaptive_volume, read_step_leaves
    p = paketler[tip]
    okunan = {o['name']: _adaptive_volume(o['shape'])
              for o in read_step_leaves(p['step']['assembly'])}
    plan = {q['name']: q for q in p['bundle'].plan['parts']}
    assert sorted(okunan) == sorted(plan)
    for ad, v in okunan.items():
        assert v == pytest.approx(p['bundle'].volumes[ad], rel=1e-6), ad
        if plan[ad]['volume_basis'] == 'exact':
            assert v == pytest.approx(plan[ad]['volume_mm3'], rel=1e-9), ad


@pytest.mark.parametrize('tip', TIPLER)
def test_stl_kapali_ve_hacmi_katinin(paketler, tip):
    p = paketler[tip]
    assert set(p['stl']) == set(p['bundle'].components) | {'motor_assembly'}
    for ad, yol in p['stl'].items():
        m = trimesh.load(yol)
        assert m.is_watertight and m.is_volume, ad
        assert m.volume == pytest.approx(
            p['rapor'][ad]['solid_volume_mm3'], rel=1e-3), ad
    assert trimesh.load(p['stl']['motor_assembly']).body_count == 1


@pytest.mark.parametrize('tip', TIPLER)
def test_plan_imzasi_butun_dosyalarda(paketler, tip, tmp_path):
    from hrma.export.bom_export import parts_list
    from hrma.export.drawing_generator import generate_drawing_pdf, generate_dxf
    pypdf = pytest.importorskip('pypdf')
    p = paketler[tip]
    imza = p['bundle'].signature
    step = ''.join(open(p['step']['assembly'], errors='ignore').read()
                   .split('\n'))
    assert f'plan {imza}' in step
    for yol in p['stl'].values():
        assert imza in open(yol, 'rb').read(80).decode('ascii')
    dxf = ezdxf.readfile(generate_dxf(p['md'], str(tmp_path / 'a.dxf')))
    assert imza in dxf.header['$PROJECTNAME']
    pdf = pypdf.PdfReader(generate_drawing_pdf(p['md'],
                                               str(tmp_path / 'a.pdf')))
    assert all(imza in s.extract_text() for s in pdf.pages)
    assert parts_list(p['bundle'], p['md'])['plan_signature'] == imza


def test_yan_yana_konan_aglar_kapali_govde_sayilmaz(paketler, tmp_path,
                                                    monkeypatch):
    """Ters bozma: OCC birleşimi yerine ağları eklemek (eski yol) dosya
    yazdırmaz; neden rapordadır."""
    from hrma.export import step_export as se
    b = paketler['hybrid']['bundle']
    asil = se.shape_mesh

    class _Yan:
        def __init__(self, katilar):
            self.katilar = katilar
    monkeypatch.setattr(
        b, '_fused', {None: _Yan([k for v in b.components.values()
                                  for _a, k in v]),
                      **{k: b.fused(k) for k in b.components}})
    monkeypatch.setattr(se, 'shape_mesh', lambda s: trimesh.util.concatenate(
        [asil(k) for k in s.katilar]) if isinstance(s, _Yan) else asil(s))
    yollar, rapor = se.export_bundle_stl(b, str(tmp_path))
    assert 'not_written' in rapor['motor_assembly']
    assert not os.path.exists(tmp_path / 'motor_assembly.stl')
    assert len(yollar) == len(b.components)


def test_kanal_bosluklari_birlesimde_durur(paketler):
    """Sıvı: birleşik gövdede kanallar dolmaz (hacim toplamla aynı)."""
    p = paketler['liquid']
    assert p['bundle'].channels_cut
    m = trimesh.load(p['stl']['motor_assembly'])
    dolu = next(q for q in p['bundle'].plan['parts'] if q['geometry'][
        'kind'] == 'channel_array')['geometry']['channels']
    assert dolu['count'] > 1
    assert m.volume == pytest.approx(sum(p['bundle'].volumes.values()),
                                     rel=1e-3)


# -- parça listesi ve README -------------------------------------------------
@pytest.mark.parametrize('tip', TIPLER)
def test_parca_listesi_kutlesi_ve_kaynaklari(paketler, tip):
    from hrma.export.bom_export import (
        SOURCE_TAGS, parts_list, parts_list_csv, parts_list_json)
    p = paketler[tip]
    liste = parts_list(p['bundle'], p['md'])
    bilinen = [s for s in liste['rows'] if s['mass_kg'] is not None]
    assert liste['mass_of_known_parts_kg'] == pytest.approx(sum(
        p['bundle'].volumes[s['name']] * 1e-9 * s['density_kg_m3']
        for s in bilinen), rel=1e-9)
    for s in liste['rows']:
        assert (s['mass_kg'] is None) == bool(s['mass_reason'])
        assert s['dimensions'] and all(
            o['tag'] in SOURCE_TAGS.values() for o in s['dimensions'])
    assert (liste['total_mass_kg'] is None) == (len(bilinen)
                                                < len(liste['rows']))
    satir = list(csv.reader(io.StringIO(parts_list_csv(liste))))
    assert [r[1] for r in satir[1:1 + len(liste['rows'])]] == \
        [s['name'] for s in liste['rows']]
    assert json.loads(parts_list_json(liste)) == json.loads(
        json.dumps(liste))


def test_csv_formul_enjeksiyonuna_kapali(paketler):
    from hrma.export.bom_export import parts_list, parts_list_csv
    liste = copy.deepcopy(parts_list(paketler['solid']['bundle'],
                                     paketler['solid']['md']))
    liste['rows'][0]['material'] = '=HYPERLINK("x")'
    satir = list(csv.reader(io.StringIO(parts_list_csv(liste))))[1]
    assert not any(h[:1] in '=+-@' for h in satir if h)


def test_readme_iki_dilde_ve_eksikler_nedeniyle(paketler):
    from hrma.export.bom_export import is_gap, package_readme, parts_list
    p = paketler['liquid']
    liste = parts_list(p['bundle'], p['md'])
    metin = package_readme(liste, stl_report={
        'motor_assembly': {'not_written': 'sinama'}}, unverified=['x_part'])
    tr, en = metin.split('-' * 60)
    assert 'ÇİZİLMEYEN PARÇALAR' in tr and 'PARTS NOT DRAWN' in en
    assert 'YAZILMADI: sinama' in tr and 'NOT WRITTEN: sinama' in en
    for yari in (tr, en):
        assert 'x_part' in yari and liste['plan_signature'] in yari
        for n in liste['not_modelled']:
            assert (f"  {n['id']} {n['name']}: " in yari) == is_gap(n)


def test_sigmayan_enjektor_plakasi_adiyla_soylenir(govdeler):
    """Sıvı plakası düz delik olarak sığmıyorsa pakette yoktur; README bunu
    iki dilde söyler (sessiz eksik yok). Sığıyorsa panel kalınlığıyla
    çizilir."""
    from hrma.export.bom_export import package_readme, plan_parts_list
    from hrma.export.step_export import build_export_plan
    md = dict(govdeler['liquid'], injector_results={'plate_structural': {
        'status': 'analyzed', 'plate_thickness_mm': 6.0,
        'material': 'stainless_steel_316'}})
    plan, _n = build_export_plan(md, 'liquid')
    plaka = next((p for p in plan['parts'] if p['id'] == 'L01'), None)
    if plaka is not None:
        x = plaka['bbox_mm']['x_mm']
        assert x[1] - x[0] == pytest.approx(6.0)
        return
    metin = package_readme(plan_parts_list(plan, md))
    tr, en = metin.split('-' * 60)
    assert 'tam motor montajında çizilir' in tr
    assert 'full motor assembly' in en


# -- çizim -------------------------------------------------------------------
@pytest.mark.parametrize('tip', TIPLER)
def test_cizim_yazilari_carpismaz_ve_olculer_planin(paketler, tip, tmp_path):
    from hrma.export import drawing_generator as dg
    md = paketler[tip]['md']
    yapraklar, plan, _md, _d = dg.drawing_sheets(md)
    for i, y in enumerate(yapraklar, 1):
        dg._title_block(y, 'AD', i, len(yapraklar), '2026-12-23', plan)
        assert y.overlaps() == [], y.title
    adlar = {y.title[1] for y in yapraklar}
    assert 'FULL SECTION' in adlar and 'DETAIL A: NOZZLE' in adlar
    if any(p['role'] == 'injector_plate' for p in plan['parts']):
        assert 'DETAIL B: INJECTOR FACE' in adlar
    if any(p['geometry']['kind'] == 'channel_array' for p in plan['parts']):
        assert 'DETAIL: COOLANT CHANNELS' in adlar
    doc = ezdxf.readfile(dg.generate_dxf(md, str(tmp_path / 'b.dxf')))
    olcu = [(e.get_measurement(), e) for e in
            doc.modelspace().query('DIMENSION')]
    L = max(p['bbox_mm']['x_mm'][1] for p in plan['parts']) - min(
        p['bbox_mm']['x_mm'][0] for p in plan['parts'])
    De = next(p['dims']['exit_diameter_mm']['value'] for p in plan['parts']
              if 'exit_diameter_mm' in p['dims'])
    for deger in (L, De):
        assert min(abs(o - deger) for o, _e in olcu) <= 1e-6
    for deger, e in olcu:
        # Yazılan sayı = ölçülen mm (eski dosyada 100 kat büyüktü), yanında
        # kaynak kısaltması.
        yazi = ' '.join(x.dxf.text if x.dxftype() == 'TEXT' else x.text
                        for x in doc.blocks.get(e.dxf.geometry)
                        if x.dxftype() in ('TEXT', 'MTEXT'))
        assert re.search(r'\[[HKSYT]\]', yazi), yazi
        sayi = float(re.search(r'(\d+(?:\.\d+)?) \[', yazi).group(1))
        assert sayi == pytest.approx(deger, abs=0.005001), yazi


@pytest.mark.parametrize('tip', TIPLER)
def test_koordinat_tablosu_gaz_yuzunden(paketler, tip):
    """Tablodaki her istasyon çözücünün gaz konturunun üstündedir (ceketin ya
    da kanal tabanının noktası karışmaz)."""
    import numpy as np
    from hrma.export import drawing_generator as dg
    from hrma.export.cad_visualization import nozzle_wall_profile
    from hrma.export.motor_geometry import normalise_export_geometry
    md, _r = normalise_export_geometry(paketler[tip]['md'])
    L = md['chamber_length'] * 1000.0
    ic = nozzle_wall_profile(md, unit='mm')['inner']
    luleli = next(p for p in paketler[tip]['bundle'].plan['parts']
                  if 'throat_diameter_mm' in p['dims'])
    nok = dg._gas_face_points(luleli, L)
    assert len(nok) >= dg.CONTOUR_TABLE_STATIONS
    # Çizilen yüz 67 noktadan geçen kübik eğridir; noktalar arasında düz çizgi
    # onu en çok kiriş yüksekliği kadar (sıvıda 0,03 mm) ıskalar. Bu yüzden
    # kıyas da eğriyle yapılır.
    from scipy.interpolate import CubicSpline
    egri = CubicSpline([q[0] for q in ic], [q[1] for q in ic])
    for x, r in nok.items():
        assert r == pytest.approx(float(egri(x - L)), abs=5e-3)


def test_cizim_grafik_motoruna_bagli_degil(paketler, monkeypatch, tmp_path):
    """Kaleido dursa da teknik resim çıkar (eskiden bütün oturum boyunca
    çıkmıyordu)."""
    from hrma.export import chart_render, drawing_generator as dg
    monkeypatch.setattr(chart_render, 'figure_png', lambda *a, **k: None)
    yol = dg.generate_drawing_pdf(paketler['solid']['md'],
                                  str(tmp_path / 'c.pdf'))
    assert open(yol, 'rb').read(4) == b'%PDF'


# -- kapılar -----------------------------------------------------------------
UCLAR = {
    '/api/export-step': 'motor_data', '/api/export-stl': 'motor_data',
    '/api/export-stl-zip': 'motor_data', '/api/export-dxf': 'motor_data',
    '/api/export-drawings-pdf': 'motor_data', '/api/export-cad': 'motor_data',
    '/export_solid_motor_cad': 'results', '/api/cad/assembly': 'motor_data'}


@pytest.mark.parametrize('durum', ('not_converged', 'rejected'))
@pytest.mark.parametrize('uc', sorted(UCLAR))
def test_gecersiz_motordan_dosya_cikmaz(client, govdeler, uc, durum):
    md = dict(govdeler['solid'], validity={
        'schema': 'hrma-validity/1', 'status': durum, 'basis': 'sinama',
        'kind': 'motor', 'recorded': True})
    # /api/export-stl eksik üst düzey alanları önce sorar.
    g = md.get('motor_geometry') or {}
    for k in ('chamber_length', 'port_diameter', 'grain_length'):
        md.setdefault(k, g.get(k))
    r = client.post(uc, headers=HEADERS, json={
        UCLAR[uc]: md, 'motor_type': 'solid'})
    assert r.status_code == 422, r.get_data(as_text=True)[:300]
    if uc != '/api/export-stl':     # bu uç eksik ölçüyü daha önce söyler
        assert r.get_json()['validity']['status'] == durum


@pytest.mark.parametrize('yol, parca, tip', (
    # Karar K5: kapı çizilen kapağın (örnek katıda bombeli) emniyetini okur.
    ('structural_analysis.end_cap_analysis.head_safety_factor_by_type.dished',
     'forward_closure', 'solid'),
    ('structural_analysis.case_analysis.safety_factor', 'chamber', 'solid'),
    ('structural_analysis.nozzle_analysis.safety_factor', 'nozzle',
     'hybrid')))
def test_imalat_kapisi_her_basinc_parcasini_okur(client, govdeler, yol, parca,
                                                 tip):
    from hrma.export.cad_visualization import manufacturing_safety_refusals
    md = copy.deepcopy(govdeler[tip])
    assert manufacturing_safety_refusals(md) == []
    d = md
    *ust, son = yol.split('.')
    for k in ust:
        d = d[k]
    d[son] = 0.01
    assert parca in {r['part'] for r in manufacturing_safety_refusals(md)}
    r = client.post('/api/export-step', headers=HEADERS, json={
        'motor_data': md, 'motor_type': tip})
    assert r.status_code == 422
    assert r.get_json()['status'] == 'manufacturing_safety_gate_closed'


def test_imalat_kapisi_enjektor_plakasini_okur(govdeler):
    from hrma.export.cad_visualization import manufacturing_safety_refusals
    md = copy.deepcopy(govdeler['hybrid'])
    md['injector_results'] = {'plate_structural': {
        'status': 'analyzed', 'plate_thickness_mm': 3.0,
        'safety_factor': 0.17}}
    ret = [r for r in manufacturing_safety_refusals(md)
           if r['part'] == 'injector_plate']
    assert [r['reason'] for r in ret] == ['sf_below_one']


def test_emniyeti_yayimlanmayan_basinc_parcasi_adiyla(paketler):
    from hrma.export.cad_visualization import pressure_parts_without_sf
    p = paketler['solid']
    eksik = pressure_parts_without_sf(p['bundle'].plan, p['md'])
    assert eksik == ['nozzle_housing']
    plan = copy.deepcopy(p['bundle'].plan)
    plan['parts'].append(dict(plan['parts'][0], id='S99', name='yeni_parca'))
    assert 'yeni_parca' in pressure_parts_without_sf(plan, p['md'])


# -- uçlar -------------------------------------------------------------------
@pytest.mark.parametrize('uc, alan', (
    ('/api/export-step', 'motor_data'), ('/api/export-stl-zip', 'motor_data'),
    ('/export_solid_motor_cad', 'results')))
def test_dosya_adlari_proje_adiyla_baslar(client, govdeler, uc, alan):
    r = client.post(uc, headers=HEADERS, json={
        alan: dict(govdeler['solid'], motor_type='solid'),
        'motor_type': 'solid', 'project_name': 'Deneme Projesi 7'})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    assert 'filename=Deneme_Projesi_7_' in r.headers['Content-Disposition']
    adlar = zipfile.ZipFile(io.BytesIO(r.data)).namelist()
    for ad in adlar:
        assert ad == 'README.txt' or os.path.basename(ad).startswith(
            'Deneme_Projesi_7_'), ad
    assert any(a.endswith('_parts_list.csv') for a in adlar)
    assert any(a.endswith('_parts_list.json') for a in adlar)


def test_iki_uc_ayni_motoru_ayni_parcalarla_verir(client, govdeler):
    def imza(uc, alan):
        r = client.post(uc, headers=HEADERS, json={
            alan: govdeler['solid'], 'motor_type': 'solid'})
        z = zipfile.ZipFile(io.BytesIO(r.data))
        ad = next(a for a in z.namelist() if a.endswith('_parts_list.json'))
        return json.loads(z.read(ad))['plan_signature']
    assert imza('/api/export-step', 'motor_data') == \
        imza('/export_solid_motor_cad', 'results')

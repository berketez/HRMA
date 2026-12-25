"""Analiz programlarına aktarım uçları (kulvar B26, ``/api/cae-transfer``).

Ölçütler: docs/scofield/raw/OH/V310/bagla-aktarim/OLCUT.md (U1–U11). Motorlar
ve 3B gerilmeler gerçek uçlardan gelir. ``.inp`` CalculiX ile GERÇEKTEN çözülür
ve biten işin kayıtlı alanıyla kıyaslanır; ``.cdb`` ve ``.bdf`` bağımsız
okuyucularla (ansys-mapdl-reader, pyNastran) geri okunur. Yazıcının kendi geri
okuması burada kanıt sayılmaz.
"""
import csv
import hashlib
import io
import json
import os
import re
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

from hrma import api_aktarim as aa
from hrma import api_gerilme as ag
from hrma.app import app
from hrma.fea3d import binaries
from hrma.fea3d.elements_tet10 import von_mises
from tests.bagimlilik_kapisi import kurulu_mu

KOK = Path(__file__).resolve().parents[1]
UC = {'solid': '/calculate_solid', 'liquid': '/calculate_liquid',
      'hybrid': '/calculate'}
KULAK = {'gimbal_angle_deg': 6, 'lug_material': 'inconel_718',
         'safety_target': 2.5}
GIRDI = {'gimbal': KULAK, 'channel': {'corner_radius_mm': 0.25, 'life': 'no',
                                      'station': 'throat'}}
HEPSI = [f['id'] for f in aa.FORMATS]
#: (motor, parça): her parça türünden en az bir gerçek iş.
VAKALAR = [('hybrid', 'gimbal'), ('liquid', 'channel'), ('liquid', 'plate'),
           ('solid', 'flange'),
           pytest.param('liquid', 'dome', marks=pytest.mark.skipif(
               not (kurulu_mu('build123d') and kurulu_mu('gmsh')),
               reason='build123d ya da gmsh yok'))]
ccxli = pytest.mark.skipif(
    binaries.probe_ccx(binaries.CCX_DEV_PATH)['status'] != 'available',
    reason='CalculiX (ccx 2.23) bu makinede yok')
SINIR = 1e-3                                    # U3, U4


@pytest.fixture(scope='module')
def istemci(tmp_path_factory):
    eski = os.environ.get('HRMA_PROJECTS_DIR')
    os.environ['HRMA_PROJECTS_DIR'] = str(tmp_path_factory.mktemp('proje'))
    yield app.test_client()
    os.environ.pop('HRMA_PROJECTS_DIR')
    if eski is not None:
        os.environ['HRMA_PROJECTS_DIR'] = eski


@pytest.fixture(scope='module')
def motor(istemci):
    bellek = {}

    def al(tur):
        if tur not in bellek:
            y = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text())
            y = dict(y.get('payload', y))
            if tur == 'solid':
                # 3.1.0 (fdde6a5bc): katıda arka birleşim artık segmanlı da
                # olabilir ve örnekte o seçilir; flanş sınamaları cıvatalı
                # motorla yapılır (segmanlısı ayrı test).
                y['aft_closure_joint'] = 'bolted'
            c = istemci.post(UC[tur], json=y)
            assert c.status_code == 200, c.get_data(as_text=True)[:400]
            bellek[tur] = c.get_json()
        return bellek[tur]
    return al


def bekle(istemci, a, sure=600):
    son, satir = time.monotonic() + sure, []
    while time.monotonic() < son:
        d = istemci.get(a['poll_url']).get_json()
        if d['progress'] and d['progress'] not in satir:
            satir.append(d['progress'])
        if d['state'] != 'running':
            return d, satir
        time.sleep(0.1)
    raise AssertionError(f'iş {sure} s içinde bitmedi: {d}')


@pytest.fixture(scope='module')
def stres(istemci, motor):
    """(tür, parça) → kayıt no; 3B gerilme gerçek iş ucundan bir kez koşar."""
    bellek = {}

    def al(tur, parca):
        if (tur, parca) not in bellek:
            c = istemci.post(ag.PREFIX, json={
                'part': parca, 'level': 'coarse', 'motor_type': tur,
                'results': motor(tur), 'inputs': GIRDI.get(parca, {})})
            assert c.status_code == 202, c.get_data(as_text=True)[:600]
            a = c.get_json()
            assert bekle(istemci, a)[0]['state'] == 'done'
            y = istemci.get(a['result_url']).get_json()
            assert y['status'] == 'ok' and y['saved_id'], y
            bellek[tur, parca] = y['saved_id']
        return bellek[tur, parca]
    return al


def govde(motor, tur, modeller, bicimler=None, **ek):
    m = motor(tur)
    ic = m.get('motor') or m
    return dict({'motor_type': tur, 'results': m, 'models': modeller,
                 'formats': bicimler or HEPSI, 'unit': 'm',
                 'motor_name': f'Örnek {tur}',
                 'wall_requests': {'structural': {'motor_results': ic}}}, **ek)


@pytest.fixture(scope='module')
def paket(istemci, motor, stres):
    """(tür, model, birim) → (özet, {yol: bayt}, ilerleme)."""
    bellek = {}

    def al(tur, model, birim='m'):
        if (tur, model, birim) not in bellek:
            if model.startswith('solid:'):
                stres(tur, model[6:])
            c = istemci.post(aa.PREFIX, json=govde(motor, tur, [model], unit=birim))
            assert c.status_code == 202, c.get_data(as_text=True)[:600]
            a = c.get_json()
            d, satir = bekle(istemci, a)
            assert d['state'] == 'done', d
            r = istemci.get(a['result_url'])
            assert r.status_code == 200, r.get_data(as_text=True)[:600]
            f = istemci.get(a['file_url'])
            y = r.get_json()
            assert f.status_code == 200 and len(f.data) == y['bytes']
            assert hashlib.sha256(f.data).hexdigest() == y['zip_sha256']
            with zipfile.ZipFile(io.BytesIO(f.data)) as z:
                icerik = {n: z.read(n) for n in z.namelist()}
            bellek[tur, model, birim] = (y, icerik, (a, satir))
        return bellek[tur, model, birim]
    return al


def bul(icerik, son):
    return next(v for k, v in icerik.items() if k.endswith(son))


def kayitli(ad):
    """Biten işin kayıtlı alanı: ağ [m], yer değiştirme [m] ve ham yanıt."""
    k = ag.load_result(ad, with_field=True)
    dizi = {}
    for a in k['result']['field']['arrays']:
        dizi[a['name']] = np.frombuffer(
            k['field'], '<' + a['dtype'], a['count'] * a['width'],
            a['offset']).reshape(a['count'], a['width'])
    return k['result'], dizi


OLCUM = {}


def olc(ad, **deger):
    """``HRMA_OLCUM`` verilirse ölçülen sayılar o dosyaya yazılır (kanıt)."""
    OLCUM[ad] = deger
    if os.environ.get('HRMA_OLCUM'):
        Path(os.environ['HRMA_OLCUM']).write_text(
            json.dumps(OLCUM, ensure_ascii=False, indent=1) + '\n', 'utf-8')


def coz(metin, dizin, n_dugum, n_eleman, zaman=None):
    """ccx koşusu → (U, integrasyon noktası gerilmesi), dosyanın biriminde."""
    from hrma.fea3d.ccx_run import read_dat, run_ccx
    (dizin / 'deste.inp').write_bytes(metin)
    b = run_ccx(str(dizin), 'deste')
    return read_dat(b['dat'], n_dugum, n_eleman, time=zaman)


# --- seçenekler ve ret (U1, U2) ------------------------------------------------

def sozluk():
    return (KOK / 'hrma/static/ui/i18n/i18n_ui_aktarim.js').read_text('utf-8')


def test_secenekler_uc_motorda_kodlu(istemci, motor):
    m = sozluk()
    for tur in UC:
        y = istemci.post(aa.PREFIX + '/options', json={
            'motor_type': tur, 'results': motor(tur)}).get_json()
        assert y['stale'] == [] and len(y['models']) == 7
        for r in y['models']:
            assert r['available'] == (r['code'] is None)
            assert m.count(f"'ui.ak.cae.m.{r['id']}':") == 2
            if r['code']:
                assert m.count(f"'ui.ak.cae.k.{r['code']}':") == 2, r
    sivi = {r['id']: r['code'] for r in y['models']} if tur == 'liquid' else {
        r['id']: r['code'] for r in istemci.post(aa.PREFIX + '/options', json={
            'motor_type': 'liquid', 'results': motor('liquid')}).get_json()['models']}
    assert sivi['wall_thermal'] == 'cooled_wall'
    o = {t: istemci.post(aa.PREFIX + '/options', json={
        'motor_type': t, 'results': motor(t)}).get_json()['models'][0] for t in UC}
    assert {t: r['note'] for t, r in o.items()} == {
        'solid': None, 'hybrid': None, 'liquid': 'mesh_only'}
    kati = {r['id']: r for r in istemci.post(aa.PREFIX + '/options', json={
        'motor_type': 'solid', 'results': motor('solid')}).get_json()['models']}
    assert kati['solid:channel']['code'] == 'part_not_in_motor'


def test_kubbe_yolu_kitapliklar_kuruluyken_acik():
    """Atlama kapısının öbür yarısı: kütüphaneler varsa kubbe vakası da açıktır."""
    if kurulu_mu('build123d') and kurulu_mu('gmsh'):
        assert ag._no_cad_mesh() is None and ag._has_dome_case()


def test_kosmamis_3b_isten_paket_cikmaz(istemci, motor):
    """U2: ret adlıdır, iş açılmaz, dosya yoktur."""
    once = set(aa._jobs)
    c = istemci.post(aa.PREFIX, json=govde(motor, 'hybrid', ['solid:flange']))
    y = c.get_json()
    assert c.status_code == 422 and y['error'] == 'stress_not_run', y
    assert y['params'] == {'part': 'flange'} and set(aa._jobs) == once
    # uydurma kayıt numarası da koşmuş iş sayılmaz
    c = istemci.post(aa.PREFIX, json=govde(
        motor, 'hybrid', ['solid:flange'], saved={'flange': 'a' * 24}))
    assert c.status_code == 422 and c.get_json()['error'] == 'stress_not_run'


def test_segmanli_katida_flans_adiyla_reddedilir(istemci):
    """Cıvatalı flanşı olmayan motorda flanş gerilmesi sayı vermez; aktarım
    da koşmamış işten paket çıkarmaz."""
    y = json.loads((KOK / 'tests/ui/veri/govde_solid.json').read_text())
    c = istemci.post(UC['solid'], json=y.get('payload', y))
    m = c.get_json()
    assert m['structural_analysis']['aft_closure_joint']['type'] == \
        'retaining_ring'
    c = istemci.post(ag.PREFIX, json={
        'part': 'flange', 'level': 'coarse', 'motor_type': 'solid',
        'results': m, 'inputs': {}})
    if c.status_code == 202:
        a = c.get_json()
        assert bekle(istemci, a)[0]['state'] == 'done'
        r = istemci.get(a['result_url']).get_json()
        assert r['status'] == 'not_evaluated' and r['saved_id'] is None
        kod = r['refused']['code']
    else:
        kod = c.get_json()['error']
    # Neden motorun kendi kaydından: arka kapağı segman tutuyor. H6'dan önce
    # genel 'no_bolted_flange' geliyordu; kullanıcı ne yapacağını göremiyordu.
    assert kod == 'retaining_ring_joint'
    sozluk = (KOK / 'hrma/static/ui/i18n/i18n_ui_gerilme.js').read_text(
        encoding='utf-8')
    assert sozluk.count('"ui.az.g3.kapali.%s"' % kod) == 2      # EN ve TR
    c = istemci.post(aa.PREFIX, json={
        'motor_type': 'solid', 'results': m, 'models': ['solid:flange'],
        'formats': HEPSI, 'unit': 'm', 'motor_name': 'Örnek solid'})
    assert c.status_code == 422, c.get_json()
    assert c.get_json()['error'] in ('stress_not_run', 'part_not_in_motor')


def test_baska_motorun_sonucu_409(istemci, motor, stres):
    ad = stres('hybrid', 'gimbal')
    c = istemci.post(aa.PREFIX, json=govde(
        motor, 'solid', ['solid:gimbal'], saved={'gimbal': ad}))
    assert c.status_code == 409
    assert c.get_json()['error'] == 'stress_of_another_motor'


@pytest.mark.parametrize('degisen, kod, alan', [
    ({'models': []}, 'selection_required', 'models'),
    ({'formats': []}, 'selection_required', 'formats'),
    ({'formats': ['ansys', 'comsol']}, 'invalid_selection', 'formats'),
    ({'models': ['../../etc/passwd']}, 'invalid_selection', 'models'),
    ({'unit': 'inch'}, 'invalid_selection', 'unit'),
    ({'wall_requests': None}, 'wall_request_required', 'wall_requests.structural')])
def test_gecersiz_istek_adiyla_reddedilir(istemci, motor, degisen, kod, alan):
    c = istemci.post(aa.PREFIX, json=dict(
        govde(motor, 'solid', ['wall_structural']), **degisen))
    y = c.get_json()
    assert (c.status_code, y['error'], y['field']) == (422, kod, alan)


def test_bayat_motor_409(istemci, motor):
    eski = json.loads(json.dumps(motor('solid')))
    for k in (eski, eski.get('motor_geometry') or {}):
        k.pop('identity', None)
    c = istemci.post(aa.PREFIX, json=dict(govde(
        motor, 'solid', ['wall_structural']), results=eski))
    assert c.status_code == 409 and c.get_json()['error'] == 'stale_result'


# --- 3B parçalar (U3, U4, U6, U8) ----------------------------------------------

def hal(y):
    return '_pressure_thermal' if 'solid:channel' in y['models'] else ''


@ccxli
@pytest.mark.parametrize('tur, parca', VAKALAR)
def test_3b_deste_calculix_ile_hrma_sonucunu_verir(tmp_path, paket, stres, tur,
                                                   parca):
    """U3, U4: aynı ağda yer değiştirme ve tepe von Mises ≤ %0,1."""
    from hrma.fea3d.elements_tet10 import elasticity_matrix
    from hrma.fea3d.recovery3d import gauss_stresses
    y, icerik, _ = paket(tur, f'solid:{parca}')
    r, alan = kayitli(stres(tur, parca))
    metin = bul(icerik, f'{parca}{hal(y)}.inp')
    n, e = len(alan['nodes']), len(alan['elements'])
    temas = parca == 'flange'
    U, S = coz(metin, tmp_path, n + temas, e, 2.0 if temas else None)
    H = alan['vector:displacement'].astype(float) * 1e-3
    fark = float(np.abs(U[:n] - H).max() / np.abs(H).max())
    olc(f'3b_{tur}_{parca}', dugum=n, eleman=e, yer_degistirme_farki=fark,
        en_buyuk_yer_degistirme_mm=float(np.abs(H).max() * 1e3),
        ccx_tepe_von_mises_mpa=float(von_mises(S).max() / 1e6))
    assert fark <= SINIR
    # HRMA'nın aynı yer değiştirmeden okuduğu integrasyon noktası gerilmesi.
    # Kanalda ısıl gerinim çıkarılmaz: eş yönlü olduğu için von Mises'i değiştirmez.
    kart = [tuple(map(float, k.split(b','))) for k in re.findall(
        rb'\*ELASTIC\n([^\n]+)\n', metin)]
    govde_no = alan['body'].ravel().astype(int)
    assert len(kart) == len(r['field']['bodies']) == govde_no.max() + 1
    sg, _ = gauss_stresses(
        alan['nodes'].astype(float) * 1e-3, alan['elements'].astype(int), H,
        np.stack([elasticity_matrix(E, nu) for E, nu in kart]), govde_no)
    tepe = von_mises(np.asarray(sg)).max()
    olc(f'3b_{tur}_{parca}_gerilme', hrma_tepe_mpa=float(tepe / 1e6),
        fark=float(von_mises(S).max() / tepe - 1))
    assert von_mises(S).max() == pytest.approx(tepe, rel=SINIR)


@pytest.mark.parametrize('tur, parca', VAKALAR)
def test_3b_paketteki_sayilar_kayitli_alanla_ayni(paket, stres, tur, parca):
    """U8, E2: ağ, sonuç tablosu ve özet sayıları biten işin alanıdır."""
    y, icerik, _ = paket(tur, f'solid:{parca}')
    r, alan = kayitli(stres(tur, parca))
    n, e = len(alan['nodes']), len(alan['elements'])
    for f in y['files']:
        if f['counts'] and 'nodes' in f['counts']:
            assert (f['counts']['nodes'], f['counts']['elements']) == (n, e), f
    tablo = list(csv.DictReader(io.StringIO(
        bul(icerik, f'solid_{parca}_nodal.csv').decode())))
    assert len(tablo) == n
    u = np.array([[float(s[k]) for k in ('ux_mm', 'uy_mm', 'uz_mm')] for s in tablo])
    assert np.array_equal(u.astype('<f4'), alan['vector:displacement'])
    for s in r['field']['scalars']:
        kol = {'stress': 'von_mises_MPa', 'temperature': 'temperature_K',
               'stress_thermal': 'von_mises_pressure_thermal_MPa',
               'stress_pressure': 'von_mises_pressure_MPa'}[s['id']]
        v = np.array([float(q[kol]) for q in tablo], '<f4')
        assert np.array_equal(v, alan['scalar:' + s['id']].ravel())


@pytest.mark.parametrize('tur, parca', VAKALAR[:3])
def test_3b_vtu_iki_okuyucuyla_bit_ayni(tmp_path, paket, stres, tur, parca):
    """Sonuç dosyası VTK ve meshio'da kayıtlı alanla aynıdır; elemanlar düzdür."""
    meshio, pv = pytest.importorskip('meshio'), pytest.importorskip('pyvista')
    _, icerik, _ = paket(tur, f'solid:{parca}')
    r, alan = kayitli(stres(tur, parca))
    yol = _yaz(tmp_path / 'a.vtu', bul(icerik, f'solid_{parca}_result.vtu'))
    m, p = meshio.read(yol), pv.read(yol)
    assert m.cells[0].type == 'tetra10' and p.n_cells == len(alan['elements'])
    for v in (m.point_data['displacement_mm'],
              np.asarray(p.point_data['displacement_mm'])):
        assert np.array_equal(v.astype('<f4'), alan['vector:displacement'])
    tepe = r['field']['scalars'][0]
    ad = [k for k in p.point_data if k.startswith('von_mises')][0]
    v = np.asarray(p.point_data[ad])
    assert v[tepe['peak']['node']] == pytest.approx(tepe['peak']['value'], rel=1e-6)
    assert p.compute_cell_sizes()['Volume'].min() > 0
    # orta düğümler kenarların ortasındadır (sıra yanlışsa kenar uzunluğu tutmaz)
    X, c = np.asarray(p.points), m.cells[0].data[0]
    for k, (a, b) in enumerate(((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)), 4):
        orta = (X[c[a]] + X[c[b]]) / 2
        assert np.linalg.norm(X[c[k]] - orta) < 0.2 * np.linalg.norm(X[c[a]] - X[c[b]])


def _yuzler_mapdl(metin):
    return [(int(q[1]), int(q[2]), float(q[5])) for q in (
        s.split(',') for s in metin.decode().splitlines() if s.startswith('SFE,'))]


#: SOLID187 yüz düğümleri (ANSYS Element Reference, "Pressures": face 1 J-I-K,
#: 2 I-J-L, 3 J-K-L, 4 K-I-L).
MAPDL_YUZ = {1: (1, 0, 2), 2: (0, 1, 3), 3: (1, 2, 3), 4: (2, 0, 3)}


def _bileske(X, E, yuzler):
    """Köşe üçgeni üstünden Σ p·A, gövdeye doğru (yazıcıdan bağımsız kurulum)."""
    t = np.zeros(3)
    for e, dugum, p in yuzler:
        a, b, c = X[list(dugum)]
        n = np.cross(b - a, c - a) / 2
        t += p * n * np.sign(n @ (X[E[e]].mean(axis=0) - a))
    return t


@pytest.mark.parametrize('tur, parca', VAKALAR)
def test_3b_cdb_ve_bdf_bagimsiz_okuyucularla(tmp_path, paket, stres, tur, parca):
    """U6: iki dış okuyucu aynı ağı, malzemeyi ve yük bileşkesini görür."""
    mapdl = pytest.importorskip('ansys.mapdl.reader')
    pytest.importorskip('pyNastran')
    from pyNastran.bdf.bdf import BDF
    y, icerik, _ = paket(tur, f'solid:{parca}')
    _, alan = kayitli(stres(tur, parca))
    X = alan['nodes'].astype(float) * 1e-3
    vtk = alan['elements'].astype(int)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]
    ad = f'{parca}{hal(y)}'
    (tmp_path / 'm.cdb').write_bytes(bul(icerik, ad + '.cdb'))
    a = mapdl.Archive(str(tmp_path / 'm.cdb'))
    olcek = np.abs(X).max()
    assert np.abs(a.nodes - X).max() <= 1e-7 * olcek     # alan float32'dir
    el = np.asarray(a.elem)
    assert np.array_equal(el[:, 10:20] - 1 if el.shape[1] == 20 else np.stack(
        [np.asarray(q)[-10:] for q in a.elem]) - 1, vtk)
    assert {int(t) for t in np.asarray(a.ekey)[:, 1]} == {187}
    b = BDF(debug=None)
    b.read_bdf(str(_yaz(tmp_path / 'm.bdf', bul(icerik, ad + '.bdf'))), xref=True)
    assert len(b.nodes) == len(X) and len(b.elements) == len(vtk)
    N = np.array([b.nodes[i + 1].xyz for i in range(len(X))])
    assert np.abs(N - a.nodes).max() <= 1e-9 * olcek
    assert np.array_equal(np.array([b.elements[i + 1].node_ids
                                    for i in range(len(vtk))]) - 1, vtk)
    assert all(b.elements[i + 1].Volume() > 0 for i in range(0, len(vtk), 7))
    c = _yuzler_mapdl(bul(icerik, ad + '.cdb'))
    if parca == 'flange':                       # yalnız ağ ve malzeme, adıyla
        assert not c and not b.loads and not b.spcs and not b.mpcs
        assert any(q['code'] == 'solid_contact' for q in y['not_published'])
        return
    F = _bileske(a.nodes, vtk, [(e - 1, vtk[e - 1][list(MAPDL_YUZ[f])], p)
                                for e, f, p in c])
    G = _bileske(N, vtk, [(q.eids[0] - 1, [n - 1 for n in b.elements[
        q.eids[0]].node_ids[:4] if n != q.g34], q.pressures[0])
        for k in b.loads.values() for q in k if q.type == 'PLOAD4'])
    assert np.linalg.norm(F) > 0 and np.linalg.norm(F - G) <= 1e-6 * np.linalg.norm(F)
    # çözülen .inp'in yükü (ccx yüzleri) ile de aynı
    satir, kart = [], ''
    for q in bul(icerik, ad + '.inp').decode().splitlines():
        kart = q if q.startswith('*') else kart
        if kart == '*DLOAD' and not q.startswith('*'):
            satir.append(q.split(','))
    ccx = {1: (0, 1, 2), 2: (0, 3, 1), 3: (1, 3, 2), 4: (2, 3, 0)}
    H = _bileske(a.nodes, vtk, [(int(s[0]) - 1, vtk[int(s[0]) - 1][list(
        ccx[int(s[1].strip()[1])])], float(s[2])) for s in satir])
    assert len(satir) == len(c) and np.linalg.norm(F - H) <= 1e-6 * np.linalg.norm(F)


@pytest.mark.parametrize('tur, parca', [('hybrid', 'gimbal'), ('liquid', 'channel')])
def test_malzeme_uc_bicimde_ayni(paket, tur, parca):
    """E ve ν üç destede ve malzeme tablosunda aynı kayıttır."""
    y, icerik, _ = paket(tur, f'solid:{parca}')
    ad = f'{parca}{hal(y)}'
    inp = sorted(tuple(map(float, q.split(b','))) for q in re.findall(
        rb'\*ELASTIC\n([^\n]+)\n', bul(icerik, ad + '.inp')))
    cdb = bul(icerik, ad + '.cdb')
    e = [float(v) for v in re.findall(rb'MPDATA,R5.0, 1,EX  ,[^,]+, 1, ([^,]+),', cdb)]
    nu = [float(v) for v in re.findall(rb'MPDATA,R5.0, 1,PRXY,[^,]+, 1, ([^,]+),', cdb)]
    assert sorted(zip(e, nu)) == inp
    tablo = list(csv.DictReader(io.StringIO(bul(icerik, 'materials.csv').decode())))
    k = {(q['material_key'], q['hrma_field']): float(q['value']) for q in tablo
         if not q['temperature_K']}
    assert sorted((k[m, 'elastic_modulus'], k[m, 'poisson_ratio']) for m in {
        q['material_key'] for q in tablo}) == inp
    # sıcaklığa bağlı veri: akma koruma eğrisi her malzeme için pakettedir
    assert len([n for n in icerik if n.endswith('_yield_derating.csv')]) == len(inp)


def _yaz(yol, bayt):
    yol.write_bytes(bayt)
    return yol


@ccxli
@pytest.mark.parametrize('tur, parca', [('hybrid', 'gimbal'), ('liquid', 'channel')])
def test_milimetre_destesi_ayni_cozumu_verir(tmp_path, paket, stres, tur, parca):
    """U7: mm, N, MPa takımı; çevrilen çözüm m, N, Pa destesininkidir."""
    y, metre, _ = paket(tur, f'solid:{parca}')
    z, mili, _ = paket(tur, f'solid:{parca}', 'mm')
    assert z['unit_system']['length'] == 'mm' and z['unit_system']['mass'] == 't'
    _, alan = kayitli(stres(tur, parca))
    n, e = len(alan['nodes']), len(alan['elements'])
    (tmp_path / 'a').mkdir(), (tmp_path / 'b').mkdir()
    ad = f'{parca}{hal(y)}.inp'
    U, S = coz(bul(metre, ad), tmp_path / 'a', n, e)
    V, W = coz(bul(mili, ad), tmp_path / 'b', n, e)
    olc(f'mm_{tur}_{parca}', yer_degistirme=float(
        np.abs(V / 1e3 - U).max() / np.abs(U).max()), gerilme=float(
            np.abs(W * 1e6 - S).max() / np.abs(S).max()))
    assert np.abs(V / 1e3 - U).max() <= 1e-5 * np.abs(U).max()
    assert np.abs(W * 1e6 - S).max() <= 1e-5 * np.abs(S).max()
    # çelik ailesi: t/mm3 takımında yoğunluk 1e-9 mertebesidir
    yog = [float(v) for v in re.findall(rb'\*DENSITY\n([^\n]+)', bul(mili, ad))]
    assert yog and all(1e-9 < v < 2e-8 for v in yog)


# --- 2B cidar (U5) ----------------------------------------------------------------

@ccxli
@pytest.mark.parametrize('tur, sinir', [('hybrid', 1e-3), ('solid', 1.5e-3)])
def test_2b_cidar_calculix(tmp_path, istemci, motor, paket, tur, sinir):
    """U5: uçtan inen 2B deste; tepe von Mises ⟷ yapısal ucun yanıtı.

    Katının sınırı ``test_v35_aktarim_ccx.py`` K8'dekiyle aynıdır (kökü ccx'in
    eksenel simetrik elemanı kamaya açması; orada kanıtlıdır)."""
    from tests.test_v35_aktarim_ccx import kos
    from tests.test_v35_aktarim_ccx import von_mises as vm2
    y, icerik, _ = paket(tur, 'wall_structural')
    ic = motor(tur).get('motor') or motor(tur)
    fea = istemci.post('/api/fea/structural', json={
        'motor_results': ic}).get_json()['fea']
    _, S, _, _ = kos(bul(icerik, 'structural.inp').decode(), tmp_path)
    olc(f'2b_{tur}', ccx_tepe_mpa=float(vm2(S).max() / 1e6), fark=float(
        vm2(S).max() / fea['scalars']['von_mises_gauss_max_pa'] - 1))
    assert vm2(S).max() == pytest.approx(
        fea['scalars']['von_mises_gauss_max_pa'], rel=sinir)
    f = next(q for q in y['files'] if q['path'].endswith('structural.inp'))
    assert f['counts']['nodes'] == len(fea['mesh']['nodes'])
    assert f['counts']['elements'] == fea['mesh']['n_elems']


def test_turkce_motor_adi_dosya_adinda_okunur(paket):
    y, _, _ = paket('hybrid', 'solid:gimbal')
    assert y['filename'].startswith('Ornek_hybrid_HRMA_engineering_package_')


def test_iki_katmanli_sivi_cidari_adiyla_yalniz_ag(paket):
    y, icerik, _ = paket('liquid', 'wall_structural')
    n = {q['code']: q['reason'] for q in y['not_published']}
    assert 'two_layer' in n['structural_deck']['en'] or 'two-layer' in n[
        'structural_deck']['en']
    assert 'Mesh only' in bul(icerik, 'structural.inp').decode()


@ccxli
def test_2b_isil_ekranin_govdesiyle(tmp_path, istemci, motor):
    """Hibrit ısıl model CalculiX'te: tepe sıcaklık ≤ 3 K (V35 K10 sınırı).

    3.1.0 FEA uçları İngilizce beyan verir; okuyucu eski Türkçe beyanı arayınca
    ısıl deste sessizce "yazılamadı" satırına düşüyordu (23 Ara 2026)."""
    from tests.test_thermal_fea_panel import profil_govdesi
    from tests.test_v35_aktarim_ccx import kos
    ic = motor('hybrid')['motor']
    p, t = profil_govdesi(ic), {'motor_results': ic, 'ambient_temperature_K': 293.15}
    c = istemci.post(aa.PREFIX, json=govde(
        motor, 'hybrid', ['wall_thermal'], unit='mm',
        wall_requests={'wall_profile': p, 'thermal': t}))
    assert c.status_code == 202, c.get_data(as_text=True)[:400]
    a = c.get_json()
    assert a['steps'] == ['wall_profile', 'wall_thermal', 'write']
    d, _ = bekle(istemci, a)
    y = istemci.get(a['result_url']).get_json()
    assert d['state'] == 'done' and y['status'] == 'ok', y
    eksik = {q['code'] for q in y['not_published']}
    assert not {'gas_side', 'thermal', 'thermal_mesh', 'thermal_deck',
                'structural'} & eksik, eksik
    with zipfile.ZipFile(io.BytesIO(istemci.get(a['file_url']).data)) as z:
        metin = next(z.read(n) for n in z.namelist() if n.endswith('thermal.inp'))
    w = istemci.post('/api/analysis/wall-profile', json=p).get_json()['wall_profile']
    fea = istemci.post('/api/fea/thermal', json=dict(
        t, axial_profile=w)).get_json()['fea']
    _, _, T, _ = kos(metin.decode(), tmp_path)
    assert len(T) == fea['mesh']['n_nodes']
    olc('2b_isil_hybrid_mm', ccx_tepe_K=max(T.values()),
        hrma_tepe_K=fea['scalars']['peak_wall_T_K'])
    assert max(T.values()) == pytest.approx(fea['scalars']['peak_wall_T_K'], abs=3.0)


# --- imza, etiket, iş (U8–U10) ---------------------------------------------------

@pytest.mark.parametrize('tur, model', [('hybrid', 'solid:gimbal'),
                                        ('solid', 'wall_structural'),
                                        ('solid', 'solid:flange')])
def test_imza_listesi_ve_denenmedi_etiketi(paket, tur, model):
    y, icerik, (a, satir) = paket(tur, model)
    liste = dict(reversed(s.split('  ')) for s in icerik[
        'SHA256SUMS.txt'].decode().splitlines())
    assert set(icerik) - set(liste) == {'SHA256SUMS.txt', 'manifest.json'}
    assert all(hashlib.sha256(icerik[k]).hexdigest() == v for k, v in liste.items())
    sema = pytest.importorskip('jsonschema').Draft202012Validator(
        json.loads(icerik['manifest.schema.json']))
    assert not list(sema.iter_errors(json.loads(icerik['manifest.json'])))
    tr, en = icerik['OKU_BENI.md'].decode(), icerik['README.md'].decode()
    for f in y['files']:
        assert f['path'] in tr and f['path'] in en
        if f['path'].endswith(('.cdb', '.bdf')):
            assert f['status'] == 'experimental'
            assert 'denenmedi' in f['note']['tr'] and 'not tested' in f['note']['en']
    assert 'İçe aktarma denenmedi' in tr and 'Import not tested' in en
    # sayaç biten adımdır, geri gitmez ve toplamı baştan bellidir
    n = [q['done'] for q in satir if q.get('total')]
    assert n == sorted(n) and {q['total'] for q in satir if q.get('total')} == {
        len(a['steps'])}


def test_ag_tutmazsa_paket_cikmaz(istemci, motor, stres, monkeypatch, tmp_path):
    """U8: kayıtlı alanın tek düğümü oynarsa adlı ret; dosya yazılmaz."""
    from hrma.export.transfer import solid_model
    from hrma.export.transfer.model import TransferInputError
    k = ag.load_result(stres('hybrid', 'gimbal'), with_field=True)
    bozuk = bytearray(k['field'])
    dizi = np.frombuffer(bozuk, '<f4', 3)
    dizi[0] = np.nextafter(dizi[0], np.float32(9e9))
    with pytest.raises(TransferInputError, match='mesh_not_reproduced'):
        solid_model.rebuild(motor('hybrid'), 'hybrid', k['result'], bytes(bozuk),
                            str(tmp_path))


def test_iptal_iki_saniyede_ve_surec_kalmaz(istemci, motor):
    """U9: süren iş ≤ 2 s içinde durur, paketi yoktur."""
    c = istemci.post(aa.PREFIX, json=govde(motor, 'solid', ['wall_structural']))
    a = c.get_json()
    is_ = aa._find(a['job_id'])
    while not istemci.get(a['poll_url']).get_json()['progress']:
        time.sleep(0.05)
    t0 = time.monotonic()
    istemci.post(a['cancel_url'], json={})
    while istemci.get(a['poll_url']).get_json()['state'] == 'running':
        time.sleep(0.02)
    gecen = time.monotonic() - t0
    olc('iptal', saniye=gecen)
    assert gecen <= 2.0
    assert istemci.get(a['poll_url']).get_json()['state'] == 'cancelled'
    assert istemci.get(a['file_url']).status_code == 404
    assert istemci.get(a['result_url']).status_code == 409
    assert not os.path.isdir(is_.folder)

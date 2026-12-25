"""H7 CAD kalanı: tekrar eden parça tek geometri + yerleşim (STEP, GLB,
süreçler arası taşıma), oluk dibi yuvarlatması, cıvatanın kendi somunu,
elemeli taramanın tam taramayla aynılığı.

Ölçütler: ``docs/scofield/raw/OH/V310/bit-cad/OLCUTLER.md``. Beklentiler elle
ya da kapalı formdan; ürünün çıktısı kilitlenmez."""
import math

import numpy as np
import pytest

from hrma.export import assembly_mates as mates
from hrma.export import assembly_model as am
from tests.test_v308_parca_montaj_analitik import flansli, halka, kayit


@pytest.fixture(scope='module')
def b3d():
    return pytest.importorskip('build123d')


def _don(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1.0, 0, 0], [0, c, -s], [0, s, c]])


# ---------------------------------------------------------------------------
# STEP
# ---------------------------------------------------------------------------
@pytest.fixture(scope='module')
def step(b3d, tmp_path_factory):
    """Beş yerleşimli vida + tek gövde; yerleşimler döndürülmüş ve kaymış."""
    from hrma.export import cad_solids as cs
    from hrma.export import shared_solids as ss
    vida = b3d.Solid.make_cone(3.0, 2.0, 10.0)      # simetrisiz: yön belli
    govde = b3d.Solid.make_box(5, 6, 7)
    yer = [(_don(0.7 * i), np.array([20.0 * i, 1.0, 2.0])) for i in range(5)]
    ks = [ss.placed(vida, R, t) for R, t in yer]
    for i, k in enumerate(ks):
        k.label, k.color = f'cover_screws_{i + 1:02d}', b3d.Color(1, 0, 0)
    govde.label, govde.color = 'body', b3d.Color(0, 0.5, 0.25)
    kok = b3d.Compound(label='root', children=[
        b3d.Compound(label='90_fasteners', children=ks),
        b3d.Compound(label='10_case', children=[govde])])
    yol = tmp_path_factory.mktemp('step') / 'a.step'
    cs.write_step(kok, str(yol), schema='AP242',
                  document=ss.assembly_document)
    return yol, yer


def test_step_tekrar_eden_parca_tek_urun(step):
    metin = step[0].read_text(encoding='latin-1')
    urun = [q.split("'")[1] for q in metin.split('\n') if '= PRODUCT(' in q]
    # Kök + 2 grup + vida + gövde.
    assert sorted(urun) == ['10_case', '90_fasteners', 'body',
                            'cover_screws', 'root']
    assert metin.count('MANIFOLD_SOLID_BREP(') == 2


def test_step_geri_okumada_ad_yer_ve_hacim(step):
    from hrma.export.assembly_solids import read_step_leaves
    oku = {o['name']: o for o in read_step_leaves(step[0])}
    assert set(oku) == {'body'} | {f'cover_screws_{i:02d}'
                                   for i in range(1, 6)}
    # Kesik koni: V = πh(R² + Rr + r²)/3, merkez h(R² + 2Rr + 3r²)/4(...).
    top = 9.0 + 6.0 + 4.0
    V, z = math.pi * 10.0 * top / 3.0, 10.0 * (9.0 + 12.0 + 12.0) / (4 * top)
    for i, (R, t) in enumerate(step[1]):
        o = oku[f'cover_screws_{i + 1:02d}']
        assert o['path'] == ['root', '90_fasteners']
        assert o['color'] == '#ff0000' and o['product'] == 'cover_screws'
        assert o['volume_mm3'] == pytest.approx(V, rel=1e-9)
        assert np.allclose(o['center_mm'], R @ [0, 0, z] + t, atol=1e-9)


def test_eski_yazici_dosyasi_ayni_adlarla_okunur(b3d, tmp_path):
    """build123d belgesiyle yazılan dosyada yaprak adı değişmez."""
    from hrma.export import cad_solids as cs
    from hrma.export.assembly_solids import read_step_leaves
    a, b = b3d.Solid.make_box(1, 2, 3), b3d.Solid.make_box(3, 3, 3)
    a.label, b.label = 'plate', 'block'
    yol = tmp_path / 'b.step'
    cs.write_step(b3d.Compound(label='r', children=[a, b]), str(yol))
    assert sorted(o['name'] for o in read_step_leaves(yol)) == [
        'block', 'plate']


# ---------------------------------------------------------------------------
# GLB
# ---------------------------------------------------------------------------
class _Ek:
    """``assembly_feed.ExtraPart``in ağ kurucusunun okuduğu yüzü."""
    instances, placed, family, folded = (), None, None, False
    cls, mesh_r = 'fastener', 5.0

    def __init__(self, pid, key='k'):
        self.id = self.name = pid
        self.mesh_key = key


def test_ag_tekrar_eden_parcada_bir_kez_kurulur(b3d, monkeypatch):
    from hrma.export import glb_export as glb
    from hrma.export import shared_solids as ss
    vida = b3d.Solid.make_cone(3.0, 2.0, 10.0)
    yer = {'a': [(_don(0.0), np.array([0.0, 40.0 * i, 0.0]))
                 for i in range(4)],
           'b': [(_don(0.0), np.array([90.0, 40.0 * i, 0.0]))
                 for i in range(4)] + [(_don(1.0), np.array([90.0, 0, 50.0]))]}
    katilar = {k: [ss.placed(vida, R, t) for R, t in v]
               for k, v in yer.items()}
    sayac = []
    asil = glb.tessellate_solid

    def say(*a):
        sayac.append(a[1:])
        return asil(*a)
    monkeypatch.setattr(glb, 'tessellate_solid', say)
    aglar, rapor = glb.tessellate_assembly({k: _Ek(k) for k in yer}, katilar)
    assert len(sayac) == len(set(sayac))      # hassasiyet başına bir kez
    # Aynı dönme iki parçada da aynı dizidir (GLB'de tek tampon).
    assert aglar['a'][0][0] is aglar['b'][0][0]
    assert [len(q[4]) for q in aglar['b']] == [4, 1]
    # Her yerleşim yerinde: köşelerin koni üstündeki uzaklığı.
    for ad, liste in aglar.items():
        for P, _N, _T, _E, yerler in liste:
            for i, ote in yerler:
                R, t = yer[ad][i]
                q = (P + np.array(ote) - t) @ R         # yerel eksenlere
                r = np.hypot(q[:, 0], q[:, 1])
                assert np.all(q[:, 2] >= -1e-9) and np.all(q[:, 2]
                                                           <= 10 + 1e-9)
                assert np.max(r - (3.0 - q[:, 2] / 10.0)) < 1e-9
    assert rapor['triangles'] == sum(
        len(q[2]) * len(q[4]) for v in aglar.values() for q in v)


@pytest.mark.parametrize('sinir', [4, 3, 2, 1, 0])
def test_ag_kademesi_sigan_en_incesidir(b3d, sinir):
    """Ara kademeleri atlayan seçim, hepsini deneyen seçimle aynı."""
    from hrma.export import glb_export as glb
    from hrma.export import shared_solids as ss
    k = b3d.Solid.make_sphere(8.0, angle1=-90)
    katilar = {'a': [ss.moved(k, 30.0 * i, 0, 0) for i in range(3)]}
    m = {'a': _Ek('a')}
    sayi = []
    for kademe in range(len(glb.MESH_LEVELS)):
        aci, sapma = glb._tolerances(m['a'], kademe)
        sayi.append(3 * len(glb.tessellate_solid(k, aci, sapma)[2]))
    assert sayi == sorted(sayi, reverse=True)
    budget = sayi[sinir]        # bütçe tam o kademeye yeter
    beklenen = next(i for i, n in enumerate(sayi) if n <= budget)
    r = glb.tessellate_assembly(m, katilar, budget)[1]
    assert (r['level'], r['triangles']) == (beklenen, sayi[beklenen])


# ---------------------------------------------------------------------------
# Oluk dibi yuvarlatması
# ---------------------------------------------------------------------------
def test_yuvarlatma_hacmi_sayisal_integralle():
    from hrma.export.assembly_solids import rounded_corner_volume_mm3
    R, r0 = 0.4, 30.0
    # Köşe (0, r0); malzeme +r tarafına ve +x tarafına kapanır.
    x = (np.arange(200000) + 0.5) * R / 200000
    ust = R - np.sqrt(R * R - (x - R) ** 2)         # köşeden yayın yüksekliği
    V = np.sum(math.pi * ((r0 + ust) ** 2 - r0 ** 2)) * R / 200000
    assert rounded_corner_volume_mm3([((0.0, r0), (1.0, 1.0), R)]) == \
        pytest.approx(V, rel=1e-6)
    V = np.sum(math.pi * (r0 ** 2 - (r0 - ust) ** 2)) * R / 200000
    assert rounded_corner_volume_mm3([((0.0, r0), (1.0, -1.0), R)]) == \
        pytest.approx(V, rel=1e-6)


@pytest.mark.parametrize('yuz', ['ileri', 'geri', 'radyal'])
def test_oluk_dibi_yuvarlak_cizilir(b3d, yuz):
    """20 mm'lik halkada 2 × 3 mm oluk: katının hacmi keskin oluklu halkanın
    kapalı form hacmi + iki köşenin artığı; dipte iki torus yüzü."""
    from hrma.export.assembly_solids import (build_part_solid,
                                             rounded_corner_volume_mm3)
    x0, x1, r0, r1 = {'ileri': (0.0, 2.0, 60.0, 63.0),
                      'geri': (18.0, 20.0, 60.0, 63.0),
                      'radyal': (8.0, 11.0, 50.0, 52.0)}[yuz]
    oluk = {'op': 'groove', 'type': 'radial' if yuz == 'radyal' else 'face',
            'parent': 'F', 'profile_rz_mm': [[x0, r0], [x1, r0], [x1, r1],
                                             [x0, r1]]}
    halkasi = kayit('F', 'flange', halka(0, 20, 50, 90))
    conta = kayit('C', 'seal', halka(x0 + 0.5, x1 - 0.5, r0 + 0.5, r1 - 0.5),
                  sinif='seal', cuts=[dict(oluk, corner_radius_mm=0.4)])
    m = am.build_models([halkasi, conta])['F']
    assert len(m.rounded) == 2
    k, = build_part_solid(m)
    keskin = math.pi * 20.0 * (90.0 ** 2 - 50.0 ** 2) \
        - math.pi * (x1 - x0) * (r1 ** 2 - r0 ** 2)
    artik = rounded_corner_volume_mm3(m.rounded)
    assert artik > 0.0
    assert k.volume - keskin == pytest.approx(artik, rel=1e-6)
    tor = [f for f in k.faces() if f.geom_type == b3d.GeomType.TORUS]
    assert len(tor) == 2


# ---------------------------------------------------------------------------
# Cıvatanın kendi somunu
# ---------------------------------------------------------------------------
def _iki_birlesim(on_boy=40.0):
    """Aynı delik çemberinde iki flanş birleşimi, 300 mm arayla (kayıtlar
    ``x`` boyunca ötelenir, kimlik ve ad sonuna ``B`` gelir)."""
    adlar = {p['id'] for p in flansli()}

    def tasi(o, x, ek):
        if isinstance(o, dict):
            y = {k: tasi(v, x, ek) for k, v in o.items()}
            if ek and 'x_mm' in y and isinstance(y['x_mm'], (int, float)):
                y['x_mm'] += x
            return y
        if isinstance(o, list):
            return [tasi(v, x, ek) for v in o]
        if ek and isinstance(o, str) and (
                o in adlar or o.replace('MATING_', '') in adlar):
            return o + ek
        return o
    out = flansli(civata_ek={'boy': on_boy})
    for p in flansli():
        q = tasi(p, 300.0, 'B')
        q['name'] += '_aft'
        g = q['geometry']
        if g.get('profile_rz_mm'):
            g['profile_rz_mm'] = [[a + 300.0, r]
                                  for a, r in g['profile_rz_mm']]
        out.append(q)
    return out


def test_es_delik_cemberinde_civata_kendi_somunuyla_eslenir():
    m = am.build_models(_iki_birlesim())
    h = mates.hole_alignment(m)['threads']
    assert len(h) == 2 and all(t['status'] == 'ok' for t in h), h
    assert all(t['fastener'].endswith('B') == t['nut'].endswith('B')
               for t in h)
    # Aynı birleşim: iki sıkma boyu eşit (elle 30,2 mm).
    assert [t['grip_length_mm'] for t in h] == pytest.approx([30.2, 30.2])


def test_kisa_civata_yine_yakalanir():
    m = am.build_models(_iki_birlesim(on_boy=36.0))
    h = {t['fastener']: t for t in mates.hole_alignment(m)['threads']}
    kotu = [t for t in h.values() if t['status'] == 'bolt_too_short']
    assert len(kotu) == 1 and not kotu[0]['fastener'].endswith('B')
    assert kotu[0]['protrusion_mm'] == pytest.approx(-1.0)


# ---------------------------------------------------------------------------
# Elemeli tarama = tam tarama
# ---------------------------------------------------------------------------
def test_kenar_etiketi_elemesi_tam_taramayla_ayni():
    from hrma.export.motor_assembly import _kenar_ortusur
    tol = am.contact_tolerance_mm()
    x = np.linspace(0.0, 80.0, 240)
    ust = [(float(a), 40.0 + 6.0 * math.sin(a / 13.0)) for a in x]
    nok = ust + [(80.0, 30.0), (0.0, 30.0)]
    eski = [am.Edge(p, q, (f'E{i % 7}',) if i % 3 else ())
            for i, (p, q) in enumerate(zip(nok, nok[1:] + nok[:1]))]
    from shapely.geometry import Polygon, box
    kesit = Polygon(nok).difference(box(20.0, 33.0, 26.0, 60.0))
    yeni = am._retag(kesit, eski)
    for k in yeni:
        tam = next((e.tags for e in eski if e.tags and _kenar_ortusur(
            e.p, e.q, k.p, k.q, tol)), ())
        assert k.tags == tam
    assert any(k.tags for k in yeni) and any(not k.tags for k in yeni)


def test_yuz_elemesi_tam_taramayla_ayni():
    rng = np.random.default_rng(7)
    yuz = []
    for _ in range(300):
        a = rng.choice([0.0, math.pi / 2, math.pi, -math.pi / 2, 0.3, 0.3
                        + math.pi])
        u = (math.cos(a), math.sin(a))
        yuz.append(((round(rng.uniform(0, 5), 1), round(rng.uniform(0, 5), 1)),
                    u, (u[1], -u[0]), float(rng.uniform(0.5, 4)), ()))
    tol, bulunan = 0.001, 0
    for pay in (tol, math.inf):
        aday = mates._facing_candidates(yuz, pay)
        for x in yuz:
            tam = [i for i, y in enumerate(yuz)
                   if (k := mates._facing(x, y)) is not None
                   and abs(k[0]) <= pay]
            assert set(tam) <= set(aday(x).tolist())
            bulunan += len(tam)
    assert bulunan > 100


# ---------------------------------------------------------------------------
# Hat ve gimbal cıvatalarında pah
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('d, af, k, L', [(5.0, 8.0, 3.5, 35.0),
                                         (8.0, 13.0, 5.3, 30.0)])
def test_hat_civatasi_pahli(b3d, d, af, k, L):
    """Hacim = altıgen baş + silindir − iki pah (kapalı form); uçtaki daire
    diş dibi çapındadır: d − 1,22687·P."""
    from hrma.export import bolt_chamfers as bc
    from hrma.export.cad_feed_system import bolt_dimensions, build_part
    ops = [{'op': 'add', 'shape': 'hex', 'from': -1.0 - k, 'to': -1.0,
            'across_flats': af},
           {'op': 'add', 'shape': 'cylinder', 'axis': 's',
            'p0': [-1.0, 0, 0], 'r': d / 2.0, 'length': L}]
    rec = {'id': 'B', 'geometry': {'kind': 'placed_csg', 'ops': ops,
           'frames': [{'origin_mm': [0, 0, 0], 's_dir': [0, 1.0, 0],
                       'q_dir': [1.0, 0, 0]}] * 2}}
    cache = {}
    a, b = build_part(rec, cache)
    assert len(cache) == 1 and a.wrapped.IsPartner(b.wrapped)
    anma = math.sqrt(3.0) / 2.0 * af ** 2 * k + math.pi / 4.0 * d * d * L
    alinan = bc.removed_volume_mm3(bolt_dimensions(ops))
    assert alinan > 0.0
    assert a.volume == pytest.approx(anma - alinan, rel=1e-6)
    P = {5.0: 0.8, 8.0: 1.25}[d]
    uc = max(a.faces(), key=lambda f: f.center().Y)
    assert uc.area == pytest.approx(
        math.pi / 4.0 * (d - 1.22687 * P) ** 2, rel=1e-6)


def test_somun_ve_pul_civata_sayilmaz():
    from hrma.export.cad_feed_system import bolt_dimensions
    assert bolt_dimensions([
        {'op': 'add', 'shape': 'hex', 'from': 0, 'to': 4, 'across_flats': 8},
        {'op': 'cut', 'shape': 'cylinder', 'axis': 's', 'p0': [-1, 0, 0],
         'r': 2.5, 'length': 6}]) is None


# ---------------------------------------------------------------------------
# Yay ve eğri: iki parçanın ortak yüzü
# ---------------------------------------------------------------------------
def test_kismen_ortak_egri_iki_parcada_ayni_kenar():
    """Dış yüz 30 noktalı; tutucu onun 12 noktasını paylaşır ve bir kirişin
    ortasında biter. Ortak bölüm iki kayıtta aynı noktalı tek eğridir,
    sonraki kiriş ikisinde de doğrudur."""
    from hrma.export import true_curves as tc
    t = np.linspace(0.15, 1.35, 30)
    dis = [[60.0 * math.sin(a), 90.0 * math.cos(a) + 5.0 * a] for a in t]
    ort = [0.4 * p + 0.6 * q for p, q in zip(dis[12], dis[11])]
    govde = kayit('G', 'body', {
        'kind': 'revolve', 'profile_axes': ['x', 'r'],
        'profile_rz_mm': dis + [[dis[-1][0], 10.0], [dis[0][0], 10.0]]})
    tutucu = kayit('T', 'retainer', {
        'kind': 'revolve', 'profile_axes': ['x', 'r'],
        'profile_rz_mm': dis[:12] + [ort, [ort[0], 130.0],
                                     [dis[0][0], 130.0]]})
    for p in (govde, tutucu):
        p['volume_mm3'] = 0.0
    g, u = tc.with_true_curves({'parts': [govde, tutucu]})['parts']

    def egriler(p):
        return [[tuple(np.round(q, 9)) for q in s['points']]
                for s in p['geometry']['segments']
                if s['type'] == 'bspline_interp']
    eg, eu = egriler(g), egriler(u)
    assert len(eu) == 1 and len(eg) == 2
    assert eu[0] in eg or eu[0][::-1] in eg
    # Ortak bölümden sonraki kiriş gövdede doğru kenar olarak durur.
    son = [[tuple(np.round(q, 9)) for q in s['points']]
           for s in g['geometry']['segments'] if s['type'] == 'line']
    a, b = (tuple(np.round(q, 9)) for q in (dis[11], dis[12]))
    assert [a, b] in son or [b, a] in son
    # Parçaların kendisi doğrusal kesit olarak kalmaz (çokgen şerit 0).
    assert sum(s['type'] == 'line' for s in u['geometry']['segments']) == 4


def test_cok_odali_motorun_adi_kac_odadan_biri_oldugunu_soyler():
    from hrma.api_cad import _chamber_readme
    from hrma.export.assembly_solids import (assembly_chambers,
                                             assembly_root_name)
    assert assembly_chambers({'chamber_count': 4}) == 4
    assert assembly_chambers({}) == assembly_chambers(None) == 1
    assert assembly_root_name('liquid', 'ab12', 4) == \
        'HRMA_liquid_assembly_1_of_4_chambers_ab12'
    assert assembly_root_name('solid', 'ab12') == 'HRMA_solid_assembly_ab12'
    m = _chamber_readme(4)
    assert '4 özdeş odası' in m and '4 identical chambers' in m
    assert _chamber_readme(1) == ''


def test_cok_odali_motorda_bir_odanin_girdisi():
    """Oda payı elle: itki ve debi 1/N; iki kolun çapı aynı hızda. Oda
    kapsamlı alanlar ve asıl yanıt değişmez."""
    from hrma.export.assembly_full import one_chamber_view
    y = {'chamber_count': 4, 'thrust': 100000.0, 'total_mass_flow': 40.0,
         'throat_diameter': 0.0665,
         'multi_chamber': {'engine_scope_fields': ['thrust',
                                                   'total_mass_flow']},
         'feed_system': {'pressure_drops': {
             'oxidizer_line': {'line_diameter_mm': 75.0,
                               'n_parallel_lines': 1}}}}
    b = one_chamber_view(y, 4)
    assert (b['thrust'], b['total_mass_flow']) == (25000.0, 10.0)
    assert b['throat_diameter'] == 0.0665
    hat = b['feed_system']['pressure_drops']['oxidizer_line']
    # 4 odanın ikişer kolunun toplam kesiti ana hattınkine eşit: hız aynı.
    assert hat['n_parallel_lines'] == 2
    assert 8 * hat['line_diameter_mm'] ** 2 == pytest.approx(75.0 ** 2)
    assert y['thrust'] == 100000.0
    assert one_chamber_view(y, 1) is y

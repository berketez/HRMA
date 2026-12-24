"""CAD dalga 2 · CV-5 — kanallı astar ve ceket çözücünün cidarıdır.

Kabul ölçütleri: ``docs/scofield/raw/OH/V308/cad-dalga2/kabul_olcutleri.md``
§3. Beklenen sayılar ``cooling_system.channel_count_fit`` ve
``chamber_structure.wall_layers`` alanlarındandır; katı ölçümleri OCC
geometrisinden okunur. Bu dosya docs/ kanıtını OKUMAZ.
"""

import copy
import json
import math

import pytest

from hrma.export import cad_jacket as cj
from hrma.export import cad_solids as cs
from hrma.export.motor_assembly import AssemblyPlanError, build_plan

#: Katman kalınlığı bandı (kabul ölçütleri 3.1, 3.4): ± 1 µm.
KALINLIK_BANT_MM = 1e-3


@pytest.fixture
def occ():
    pytest.importorskip('build123d')


@pytest.fixture(scope='module')
def yanit():
    from tests.test_cad_plan_v2 import _Yanitlar
    return _Yanitlar()['liquid']


@pytest.fixture(scope='module')
def plan(yanit):
    return build_plan(copy.deepcopy(yanit), 'liquid', detail='full')


@pytest.fixture(scope='module')
def katilar(plan):
    pytest.importorskip('build123d')
    ist = [p for p in plan['parts'] if p['id'] in ('L05', 'L07')]
    return {p['id']: cs.KIND_BUILDERS[p['geometry']['kind']](p)
            for p in ist}


def _p(plan, pid):
    return next(p for p in plan['parts'] if p['id'] == pid)


def _katman(yanit, rol):
    return next(k for k in yanit['structural_analysis']['chamber_structure']
                ['wall_layers'] if k['role'] == rol)


def test_olculer_yayimlanan_alanlar(yanit, plan):
    fit = yanit['cooling_system']['channel_count_fit']
    c = _p(plan, 'L05')['geometry']['channels']
    assert c['count'] == fit['n_used']
    assert c['width_mm'] == fit['channel_width_mm']
    assert c['hot_wall_mm'] == fit['hot_wall_thickness_mm']
    assert c['depth_mm'] == yanit['cooling_system']['channel_height_mm']
    ceket = _p(plan, 'L07')['dims']['wall_thickness_mm']
    assert ceket['value'] == _katman(yanit, 'closeout')['thickness_mm']
    assert ceket['source']['kind'] == 'solver'
    assert _p(plan, 'L05')['material']['key'] == \
        _katman(yanit, 'liner')['material_key']
    assert _p(plan, 'L07')['material']['key'] == \
        _katman(yanit, 'closeout')['material_key']


def test_plan_katalogu_ve_denetimler(plan):
    assert plan['detail_level'] == 'full'
    assert plan['checks']['channel_fit']['channels_drawn'] is True
    assert plan['checks']['channel_fit']['ok'] is True
    assert plan['checks']['contacts_ok'] is True
    assert plan['checks']['interference_pairs'] == []
    lule = next(n for n in plan['not_modelled'] if n['id'] == 'L10')
    assert lule['reason_code'] == 'superseded'
    assert lule['superseded_by'] == ['L05', 'L07']
    assert [b['id'] for b in plan['regions']] == ['L06']
    # Soğutucu yüzü iki parçada da etiketli; gaz yüzü yalnız astarda.
    assert 'COOLANT' in _p(plan, 'L05')['face_tags']
    assert 'COOLANT' in _p(plan, 'L07')['face_tags']
    assert 'HOT_GAS' in _p(plan, 'L05')['face_tags']
    assert 'HOT_GAS' not in _p(plan, 'L07')['face_tags']


def test_astar_yuzleri_ve_kanal_sayisi(katilar, plan):
    """Her kanal 2 taban + 2 duvar, her kaburga 2 tepe yüzü; gaz yüzü ve uç
    düzlemleri bölünmemiş: 6N + 4."""
    a = katilar['L05']
    n = _p(plan, 'L05')['geometry']['channels']['count']
    assert a.is_valid and len(a.solids()) == 1
    assert len(a.faces()) == 6 * n + 4
    assert katilar['L07'].is_valid and len(katilar['L07'].solids()) == 1


def _tabanlar(astar):
    from build123d import GeomType, Vector
    out = []
    for f in astar.faces():
        if f.geom_type == GeomType.EXTRUSION:
            out.append(f)
        elif f.geom_type == GeomType.PLANE:
            n, c = f.normal_at(), f.center()
            r = Vector(0.0, c.Y, c.Z)
            if abs(n.X) < 0.5 and abs(n.dot(r.normalized())) > 0.9:
                out.append(f)
    return out


def test_sicak_cidar_ve_derinlik_normal_yonde(katilar, plan, yanit):
    """Kanal tabanının orta çizgisi gaz yüzünden sıcak cidar, ceketten kanal
    derinliği kadar uzaktadır (yakınsakta da: ölçü normal yöndedir)."""
    from build123d import GeomType, Vertex
    astar, ceket = katilar['L05'], katilar['L07']
    fit = yanit['cooling_system']['channel_count_fit']
    t_h, h = (fit['hot_wall_thickness_mm'],
              yanit['cooling_system']['channel_height_mm'])
    # Gaz yüzü: silindir ve dönel yüzlerin en büyük ikisi (bölünmemiş).
    donel = [f for f in astar.faces() if f.geom_type in (
        GeomType.CYLINDER, GeomType.REVOLUTION)]
    gaz = sorted(donel, key=lambda f: -f.area)[:2]
    taban = _tabanlar(astar)
    assert len(taban) == 2 * fit['n_used']
    x_son = max(v.X for v in astar.vertices())
    olculen = 0
    egri = next(f for f in taban if f.geom_type == GeomType.EXTRUSION)
    for i in range(1, 40):
        for uv in ((i / 40, 0.5), (0.5, i / 40)):
            q = egri.position_at(*uv)
            a = math.atan2(q.Z, q.Y) * fit['n_used'] / (2 * math.pi)
            if abs(a - round(a)) > 1e-6 or q.X > x_son - 1.0:
                continue
            v = Vertex(q.X, q.Y, q.Z)
            assert min(v.distance_to(g) for g in gaz) == pytest.approx(
                t_h, abs=KALINLIK_BANT_MM)
            assert min(v.distance_to(g) for g in ceket.faces()) == \
                pytest.approx(h, abs=KALINLIK_BANT_MM)
            olculen += 1
    assert olculen >= 30


def test_ceket_dis_yaricapi_yigin(katilar, yanit):
    from build123d import GeomType
    sil = [f.radius for f in katilar['L07'].faces()
           if f.geom_type == GeomType.CYLINDER]
    yigin = yanit['structural_analysis']['chamber_structure'][
        'wall_stack_thickness_mm']
    assert max(sil) == pytest.approx(
        yanit['chamber_diameter_mm'] / 2.0 + yigin, abs=1e-9)


def test_hacim_dengesi(katilar, plan):
    """İkinci yol: astar + N kanal + ceket = üç eğrisi aynı kontur olan dolu
    cidar (plan çokgenleri, kaba hata kapısının içinde)."""
    from hrma.export import motor_assembly as ma
    a, j = _p(plan, 'L05'), _p(plan, 'L07')
    c = a['geometry']['channels']
    kanal = cj.channel_volume_mm3(c, ma._dis_kontur(a['geometry']))
    dolu = ma.profile_volume_mm3(a['geometry']['profile_rz_mm'])
    v = cs.solid_volume_mm3(katilar['L05'])
    assert v + c['count'] * kanal == pytest.approx(
        dolu, rel=cs.CURVE_VOLUME_GROSS_REL_TOL)
    assert v == pytest.approx(a['volume_mm3'],
                              rel=cs.CURVE_VOLUME_GROSS_REL_TOL)
    assert cs.solid_volume_mm3(katilar['L07']) == pytest.approx(
        j['volume_mm3'], rel=cs.CURVE_VOLUME_GROSS_REL_TOL)


def _boz(yanit, fn):
    z = copy.deepcopy(yanit)
    fn(z)
    try:
        fn(z['motor_geometry'])
    except KeyError:
        pass                    # ihraç gövdesi bu alanı taşımıyor
    return build_plan(z, 'liquid', detail='full')


def _neden(plan, pid):
    return next(n for n in plan['not_modelled'] if n['id'] == pid)


def _sigmayan_sayi_yaz(fit):
    """Kanalların toplam genişliği boğaz çevresini aşan en küçük sayı.

    N·w > çevre ise kaburgaya yer kalmaz: sayı motorun kanalından bağımsız,
    çevre ve genişlikten elle. (Eski sabit 48, örnek motor 61 kanala
    geçince sığan bir sayı oldu.) ``n_max`` da ona yükseltilir ki kapıyı
    yayımlanan sınır değil çizilen boğaz kapatsın.
    """
    n = int(fit['reference_circumference_mm'] / fit['channel_width_mm']) + 1
    assert n * fit['channel_width_mm'] > fit['reference_circumference_mm']
    assert n > fit['n_used']
    fit.update(n_used=n, n_max=n + 5)


def test_ceket_eti_yayimlanmazsa_ceket_cizilmez(yanit):
    def boz(g):
        for k in g['structural_analysis']['chamber_structure']['wall_layers']:
            if k['role'] == 'closeout':
                k['thickness_mm'] = None
    p = _boz(yanit, boz)
    cizilen = {q['id'] for q in p['parts']}
    assert 'L07' not in cizilen
    n = _neden(p, 'L07')
    assert n['kind'] == 'new_calc_required'
    assert 'closeout' in n['reason']


@pytest.mark.parametrize('boz, kod', [
    (lambda g: g['cooling_system']['channel_count_fit'].update(
        status='does_not_fit'), 'fit_failed'),
    (lambda g: g['cooling_system']['channel_count_fit'].update(
        channel_width_mm=None), 'field_missing'),
    (lambda g: g['cooling_system']['channel_count_fit'].update(
        channel_width_mm=0.0), 'field_not_positive'),
    (lambda g: g['cooling_system'].update(cooled_channel_length=300.0),
     'fit_failed'),
    (lambda g: g['cooling_system'].pop('cooled_channel_length'),
     'field_missing'),
    (lambda g: g['cooling_system']['channel_count_fit'].update(
        hot_wall_thickness_mm=1.2), 'gate_refused'),
    # Yayımlanan "fits" hükmüne rağmen çizilen boğaza sığmayan sayı.
    (lambda g: _sigmayan_sayi_yaz(g['cooling_system']['channel_count_fit']),
     'fit_failed'),
    (lambda g: g['cooling_system']['channel_count_fit'].update(
        n_used=10 ** 6, n_max=10 ** 6), 'fit_failed'),
])
def test_kanal_cizilemezse_zarf_kalir_neden_yazilir(yanit, boz, kod):
    p = _boz(yanit, boz)
    assert _neden(p, 'L06')['reason_code'] == kod
    kinds = {q['id']: q['geometry']['kind'] for q in p['parts']}
    assert kinds['L05'] == 'revolve' and kinds['L10'] == 'revolve_curve'


def test_kanal_tavani_katida_da(plan):
    p = copy.deepcopy(_p(plan, 'L05'))
    p['geometry']['channels']['count'] = 10 ** 6
    with pytest.raises(cs.CadSolidsError) as e:
        cs.KIND_BUILDERS['channel_array'](p)
    assert e.value.code == 'channels_exceed_cad_limit'


def test_varsayilan_duzey_zarf(yanit):
    p = build_plan(copy.deepcopy(yanit), 'liquid')
    assert p['detail_level'] == 'envelope'
    assert not [q for q in p['parts']
                if q['geometry']['kind'] == 'channel_array']
    with pytest.raises(AssemblyPlanError):
        build_plan({}, 'liquid', detail='ultra')


def test_ofset_kendini_kesemez():
    """Eğrilik yarıçapından büyük ofset adlı ret (yüzey katlanırdı)."""
    r = 5.0
    ist = [[x, 20.0 - math.sqrt(r * r - (x - r) ** 2)]
           for x in (r + r * math.sin(math.radians(a))
                     for a in range(0, 61, 5))]
    assert cj.normal_offset_stations(ist, 2.0)
    with pytest.raises(cj.RegenGeometryError) as e:
        cj.normal_offset_stations(ist, 6.0)
    assert e.value.reason_code == 'fit_failed'
    assert 'curvature' in str(e.value)


def test_plan_belirlenimci(yanit, plan):
    q = build_plan(copy.deepcopy(yanit), 'liquid', detail='full')
    assert q['plan_signature'] == plan['plan_signature']
    json.dumps(q, allow_nan=False)

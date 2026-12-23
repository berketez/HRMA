"""CAD dalga 2 · CV-4 — enjektör delik deseni çözücünün elemanlarıdır.

Kabul ölçütleri: ``docs/scofield/raw/OH/V308/cad-dalga2/kabul_olcutleri.md``
§4. Jet ekseni denetimi OCC katısının silindir yüzlerinden yapılır (plan
alanları geri okunmaz). Bu dosya docs/ kanıtını OKUMAZ.
"""

import copy
import math

import pytest

from hrma.export import cad_injector_head as ch
from hrma.export.motor_assembly import build_plan


@pytest.fixture
def occ():
    pytest.importorskip('build123d')


@pytest.fixture(scope='module')
def yanit():
    """Sıvı örnek + seçilmiş enjektör malzemesi (plaka boyutlanır)."""
    from hrma.app import app
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import HEADERS, load_example_doc
    y = form_yuku('liquid', load_example_doc('liquid')['inputs']['fields'])
    y['injector_material'] = 'ss_304'
    r = app.test_client().post('/calculate_liquid', json=y, headers=HEADERS)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()


@pytest.fixture(scope='module')
def plan(yanit):
    return build_plan(copy.deepcopy(yanit), 'liquid', detail='full')


def _p(plan, pid):
    return next(p for p in plan['parts'] if p['id'] == pid)


@pytest.fixture(scope='module')
def plaka(yanit):
    """Tek desen: ``part_injector_plate`` (kısa orifis + arkadan havşa)."""
    return ch.face_plate(copy.deepcopy(yanit))


def test_plaka_kalinligi_ve_sayilar_yayimlanan(yanit, plaka):
    """3.0.7'den beri yayımlanan plaka STANDART basamaktır (20 mm; gereken
    17,924 mm değil): eski beklenti gereken eti plaka sanıyordu. Delik sayısı
    ve çapı çözücünündür; çizilen et yayımlanandan ince olamaz ve yayımlanan
    et gerçek desene yetmiyorsa denetim bunu söyler."""
    y = yanit['injector_plate_structural']
    yayin = plaka['published']
    assert yayin['t'] == y['plate_thickness_mm'] >= y[
        'required_thickness_mm']
    assert yayin['field'] == 'injector_plate_structural.plate_thickness_mm'
    p = plaka['part']
    t = p['dims']['thickness_mm']['value']
    d = plaka['checks']['L01_published_thickness']
    assert d['published_mm'] == yayin['t'] and d['drawn_mm'] == t
    assert d['ok'] is (yayin['t'] >= d['required_mm'])
    assert t >= d['required_mm']
    det = yanit['injection_system']['injector_design_detail']
    for devre, blok in (('oxidizer', 'ox_circuit'), ('fuel',
                                                     'fuel_circuit')):
        h = [q for q in p['geometry']['holes'] if q['circuit'] == devre]
        assert sum(q['n'] for q in h) == det[blok]['n_orifices']
        assert {q['d_mm'] for q in h} == {det[blok]['orifice_d_mm']}


def test_jetler_serbest_jet_boyunda_kesisir(occ, yanit, plaka):
    """OCC katısının silindir yüzlerinden: orifisler yarım açıda, havşalar
    eksene paralel; her elemanın iki jeti serbest jet boyunda buluşur. (Eski
    kırmızının nedeni: düz delikli desen kalın plakaya sığmıyor, plan eski iki
    halkalı EKSENEL deliklere düşüyordu.)"""
    import numpy as np
    from build123d import GeomType
    from hrma.export.assembly_model import build_models
    from hrma.export.assembly_solids import build_part_solid
    p = plaka['part']
    k = build_part_solid(build_models([p])['L01'])[0]
    assert k.is_valid
    x1 = p['bbox_mm']['x_mm'][1]
    d = yanit['injection_system']['injector_design_detail']
    im = d['pattern']['impingement']
    cap = {True: d['ox_circuit']['orifice_d_mm'],
           False: d['fuel_circuit']['orifice_d_mm']}
    jet, havsa = {True: [], False: []}, 0
    for f in k.faces():
        if f.geom_type != GeomType.CYLINDER or f.radius > 5.0:
            continue
        a = f.axis_of_rotation
        u = np.array([a.direction.X, a.direction.Y, a.direction.Z])
        u = u if u[0] > 0 else -u
        q = np.array([a.position.X, a.position.Y, a.position.Z])
        tur = next((o for o, c in cap.items()
                    if abs(2 * f.radius - c) < 1e-9), None)
        if tur is None:     # havşa; galeri geçidi radyal, orta delik eksende
            havsa += abs(u[0] - 1.0) < 1e-12 and math.hypot(*q[1:]) > 1e-9
            continue
        assert math.degrees(math.acos(u[0])) == pytest.approx(
            im['half_angle_deg'], abs=1e-9)
        jet[tur].append(q + u * ((x1 - q[0]) / u[0]
                                 + im['free_jet_length_mm']))
    ox, fu = np.array(jet[True]), np.array(jet[False])
    assert len(ox) == len(fu) == d['pattern']['n_elements']
    assert havsa == 2 * d['pattern']['n_elements']
    uzak = np.linalg.norm(ox[:, None] - fu[None], axis=2)
    assert uzak.min(axis=1).max() <= 1e-9     # her elemanda uçlar aynı nokta
    np.fill_diagonal(uzak2 := np.linalg.norm(ox[:, None] - ox[None], axis=2),
                     np.inf)
    assert uzak2.min() >= im['element_spacing_mm']


def test_bag_denetimi_gercek_deseni_yazar(plaka):
    """Bağ verimi, kayıttaki deliklerin bütün çiftlerinden (kaba kuvvet)
    yeniden bulunur; yayımlanan hesabın eşdeğer kare adımından küçüktür ve
    denetim ikisini de yazar (gizlenmez)."""
    b = plaka['checks']['L01_ligament']
    p = plaka['part']
    t = p['dims']['thickness_mm']['value']
    boy = t - p['dims']['counterbore_depth_mm']['value']
    en = 1.0
    for z, c in ((0.0, 1.0), (boy, 1.5)):
        N = [((h['ring_r_mm'] + z * math.tan(math.radians(
            h['incline_deg']))), math.radians(h['phase_deg'])
            + 2 * math.pi * i / h['n'], h['d_mm'] * c)
            for h in p['geometry']['holes'] if h['circuit'] != 'bore'
            for i in range(h['n'])]
        for i, (r, a, e) in enumerate(N):
            for s, q, f in N[:i]:
                u = math.sqrt(r * r + s * s - 2 * r * s * math.cos(a - q))
                en = min(en, 1.0 - (e + f) / (2.0 * u))
    assert b['pattern_efficiency'] == pytest.approx(en, rel=1e-9)
    assert b['pattern_efficiency'] < b['square_pitch_efficiency']
    assert plaka['checks']['L01_strength']['ok'] is True


def test_kalinlik_yayimlanmazsa_plaka_yok(yanit):
    z = copy.deepcopy(yanit)
    z['injector_plate_structural'] = {'status': 'not_requested',
                                      'reason': 'x'}
    p = build_plan(z, 'liquid', detail='full')
    n = next(q for q in p['not_modelled'] if q['id'] == 'L01')
    assert n['kind'] == 'new_calc_required'
    assert 'not_requested' in n['reason']
    assert n['orifice_plan_available']
    # Eti yayımlanmayan dom ve halka da çizilmez.
    assert {'L02', 'L03'} <= {q['id'] for q in p['not_modelled']}


def _devre(n, d=1.0):
    return [{'name': a, 'n': n, 'd_mm': d, 'count_field': 'a',
             'diameter_field': 'b'} for a in ('oxidizer', 'fuel')]


def _eleman(n, bosluk=4.0, jet=8.0):
    return {'pattern': 'unlike_doublet', 'n': n, 'half_angle': 30.0,
            'free_jet': jet, 'spacing': bosluk, 'path': ''}


def test_en_kucuk_bag_kapali_bicim():
    """Paralel iki sıra: bağ = kiriş − d. Kesişen eğik iki delik: negatif."""
    h = {'circuit': 'ox', 'n': 6, 'd_mm': 1.0, 'ring_r_mm': 10.0,
         'phase_deg': 0.0, 'incline_deg': 0.0}
    bag, adim = ch.smallest_ligament([h], 5.0)
    assert adim == pytest.approx(2 * 10.0 * math.sin(math.pi / 6))
    assert bag == pytest.approx(adim - 1.0)
    a = dict(h, n=1, ring_r_mm=10.0, incline_deg=30.0)
    b = dict(h, n=1, ring_r_mm=12.0, incline_deg=-30.0)
    assert ch.smallest_ligament([a, b], 5.0)[0] == pytest.approx(-1.0)
    assert ch.smallest_ligament([a], 5.0)[0] == math.inf


@pytest.mark.parametrize('n', [1, 2, 7, 13, 36, 60])
def test_yerlesim_sigan_her_sayida_gecerli(n):
    R, t = 70.0, 6.0
    y = ch.element_layout(_eleman(n), _devre(n), R, t)
    assert sum(h['n'] for h in y['holes']) == 2 * n
    assert y['ligament_mm'] > 0.0
    assert y['wall_margin_mm'] >= 4.0 - 1e-9


@pytest.mark.parametrize('n, bosluk, jet, R, t', [
    (400, 4.0, 8.0, 30.0, 12.0),    # eleman aralığı halkaya sığmaz
    (60, 1.0, 3.0, 20.0, 12.0),     # aralık sığar, eğik delikler kesişir
])
def test_sigmayan_yerlesim_ret(n, bosluk, jet, R, t):
    with pytest.raises(ch.InjectorHeadError) as e:
        ch.element_layout(_eleman(n, bosluk, jet), _devre(n), R, t)
    assert e.value.reason_code == 'fit_failed'


@pytest.mark.parametrize('tip', ['coaxial', 'swirl', None, 'triplet'])
def test_taninmayan_eleman_desen_uydurmaz(tip):
    with pytest.raises(ch.InjectorHeadError):
        ch.read_elements({'injector_design': {'injector_type': tip}},
                         _devre(5))


def test_carpma_geometrisi_eksikse_ret():
    md = {'injection_system': {'injector_design_detail': {
        'injector_type': 'impinging_doublet',
        'pattern': {'impingement': {'half_angle_deg': 30.0,
                                    'free_jet_length_mm': None,
                                    'element_spacing_mm': 4.0}}}}}
    with pytest.raises(ch.InjectorHeadError) as e:
        ch.read_elements(md, _devre(5))
    assert e.value.reason_code == 'field_not_positive'
    assert any('free_jet_length_mm' in a for a in e.value.fields)

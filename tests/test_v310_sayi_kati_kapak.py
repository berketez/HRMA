"""Karar K5: katının tek ön kapağı — çözücü, CAD, kütle ve FEA aynı kapağı okur."""
import copy
import json
import math
import os

import pytest

from hrma.export import solid_closure as sc

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Örnek motorun (KNDX BATES 75 mm) elle hesabı; girdiler formdan:
P = 4.0             # MPa (40 bar)
D = 85.0            # mm: 75 mm tane + 2 x (2 mm astar + 3 mm yalıtım)
S = 250.0 / 2.5     # MPa: karbon çeliği akması / emniyet katsayısı
NU = 0.29
T_CIDAR = 2.0       # mm: imalat tabanı (çember 1,70 mm ister)
RHO = 7850.0        # kg/m³
T_BOMBELI = P * D / (2 * S - 0.2 * P)                     # ASME UG-32(d)
#: B29: çizilen bombeli kapak imalat asgarisinden ince değildir.
T_CIZILEN = max(T_BOMBELI, T_CIDAR)
T_DUZ = D / 2 * math.sqrt(3 * P * (3 + NU) / (8 * S))     # Roark Tablo 11.2


def govde(**ek):
    with open(os.path.join(KOK, 'hrma', 'olcum', 'govdeler.json'),
              encoding='utf-8') as f:
        return dict(json.load(f)['solid'], **ek)


@pytest.fixture(scope='module')
def yanit():
    from hrma.app import app
    c = app.test_client()

    def al(**ek):
        r = c.post('/calculate_solid', json=govde(**ek))
        assert r.status_code == 200, r.get_json()
        return r.get_json()
    return {'dished': al(), 'flat': al(closure_type='flat')}


def kapak(y):
    return y['structural_analysis']['end_cap_analysis']


def kabuk_hacmi(a, t, n=200000):
    """Bombeli kabuğun hacmi, ürün kodundan bağımsız: iç elipsten t kadar dik
    ötelenmiş yüzle iç yüz arasının dönel integrali [mm³]."""
    dis = ic = 0.0
    b = a / 2.0
    onceki = None
    for i in range(n + 1):
        f = 0.5 * math.pi * i / n
        c, s = math.cos(f), math.sin(f)
        boy = math.hypot(b * c, a * s)
        nokta = (a * c, b * s, a * c + t * b * c / boy, b * s + t * a * s / boy)
        if onceki:
            r0, z0, R0, Z0 = onceki
            r1, z1, R1, Z1 = nokta
            ic += math.pi / 3 * (z1 - z0) * (r0 * r0 + r0 * r1 + r1 * r1)
            dis += math.pi / 3 * (Z1 - Z0) * (R0 * R0 + R0 * R1 + R1 * R1)
        onceki = nokta
    return dis - ic


# --- Karar sayıları --------------------------------------------------------

def test_decision_thicknesses_by_hand(yanit):
    e = kapak(yanit['dished'])
    assert T_BOMBELI == pytest.approx(1.71, abs=0.005)
    assert T_DUZ == pytest.approx(9.44, abs=0.005)
    assert e['closure_type'] == 'dished'
    assert e['closure_type_source'] == 'solver_recommendation'
    assert e['closure_required_thickness_mm'] == pytest.approx(
        T_BOMBELI, rel=1e-3)
    assert e['closure_thickness_mm'] == T_CIZILEN == 2.0
    f = kapak(yanit['flat'])
    assert f['closure_type'] == 'flat'
    assert f['closure_type_source'] == 'user_input'
    assert f['closure_thickness_mm'] == pytest.approx(T_DUZ, rel=1e-3)


@pytest.mark.parametrize('tip', ['dished', 'flat'])
def test_mass_is_the_drawn_closure(yanit, tip):
    y = yanit[tip]
    V = (kabuk_hacmi(D / 2, T_CIZILEN) if tip == 'dished'
         else math.pi * (D / 2 + T_CIDAR) ** 2 * T_DUZ)
    kg = V * 1e-9 * RHO
    d = y['design_summary']['masses']['inert_breakdown']
    assert kapak(y)['closure_mass_kg'] == pytest.approx(kg, rel=1e-3)
    # B29: kütle dökümü montajdaki kapaktır; ateşleyici deliği düşülmüştür.
    assert 0.9 * kg < d['closure_kg'] < kg
    assert 'drawn and checked' in d['closure_basis']
    m = y['cost_analysis']['material_costs_usd']['case_mass_kg']
    assert m > d['case_kg'] + d['closure_kg']   # flanş, tutucu, nozul gövdesi
    # Kalemler adıyla toplanır: blok, uçuşun okuduğu ``drawn_dry_mass_kg``i
    # (çizilen motorun kendi toplamı) da taşır, o bir kalem değildir.
    KALEM = ('case_kg', 'closure_kg', 'joint_kg', 'nozzle_kg',
             'insulation_kg', 'liner_kg', 'igniter_misc_kg')
    assert {k for k in d if k.endswith('_kg')} == set(KALEM) | {
        'total_kg', 'drawn_dry_mass_kg'}
    top = sum(d[k] for k in KALEM)
    assert top == pytest.approx(sum(p['mass_kg'] for p in d['parts']),
                                rel=1e-12)
    assert d['drawn_dry_mass_kg'] == pytest.approx(top, rel=1e-12)
    assert d['total_kg'] == pytest.approx(top, rel=1e-12)
    assert y['design_summary']['masses']['dry_mass_kg'] == pytest.approx(
        d['total_kg'], rel=1e-12)


@pytest.mark.parametrize('tip', ['dished', 'flat'])
def test_verdict_belongs_to_the_drawn_type(yanit, tip):
    e = kapak(yanit[tip])
    t = e['closure_thickness_mm']
    ger = (P * (D / t + 0.2) / 2 if tip == 'dished'
           else 3 * P * (D / 2) ** 2 * (3 + NU) / (8 * t * t))
    assert e['head_stress'] == pytest.approx(ger, rel=1e-6)
    assert e['head_safety_factor'] == pytest.approx(250.0 / ger, rel=1e-6)
    assert e['head_safety_factor_by_type'][tip] == e['head_safety_factor']
    assert e['head_thickness_used_mm'] == t
    assert e['head_thickness_used_type'] == tip
    from hrma.export.cad_visualization import _closure_and_plate_sf
    satir = [k for k in _closure_and_plate_sf(yanit[tip])
             if k[0] == 'forward_closure']
    assert len(satir) == 1
    _p, alan, sf, cizilen, sf_et, _a = satir[0]
    assert alan.endswith('head_safety_factor_by_type.' + tip)
    assert sf == e['head_safety_factor'] and cizilen == sf_et == t


def test_other_motor_numbers_did_not_move(yanit):
    a, b = yanit['dished'], yanit['flat']
    for yol in ('specific_impulse', 'average_thrust', 'total_impulse',
                'burn_time', 'acoustic_modes', 'nozzle_contour'):
        assert a[yol] == b[yol], yol


# --- CAD, STL, tam montaj --------------------------------------------------

@pytest.mark.parametrize('tip', ['dished', 'flat'])
def test_plan_and_stl_draw_the_same_closure(yanit, tip):
    from hrma.export.cad_visualization import MotorCADDesigner
    from hrma.export.motor_assembly import build_plan
    from hrma.export.motor_geometry import normalise_export_geometry
    y = yanit[tip]
    e = kapak(y)
    p = {q['id']: q for q in build_plan(y, 'solid')['parts']}['S02']
    assert p['volume_mm3'] == pytest.approx(e['closure_volume_mm3'], rel=5e-3)
    assert p['bbox_mm']['x_mm'] == pytest.approx(
        [-e['closure_length_mm'], 0.0], abs=1e-9)
    assert p['dims']['thickness_mm']['value'] == e['closure_thickness_mm']
    assert (p['geometry']['kind'] == 'revolve_curve') is (tip == 'dished')
    md, _r = normalise_export_geometry(y)
    ag = dict(MotorCADDesigner().generate_3d_motor_assembly(md)[
        'assembly_meshes'])['Chamber']
    assert ag.is_watertight
    tup = math.pi * ((D / 2 + T_CIDAR) ** 2 - (D / 2) ** 2) * 464.0
    # Dönel ağ çokgen kesitlidir: hacim ortak çarpanla küçülür.
    n = 32
    carpan = n / (2 * math.pi) * math.sin(2 * math.pi / n)
    assert ag.volume * 1e9 == pytest.approx(
        (tup + e['closure_volume_mm3']) * carpan, rel=1e-3)
    kd = y['design_summary']['key_dimensions']
    assert kd['forward_closure_length_mm'] == pytest.approx(
        e['closure_length_mm'], rel=1e-12)
    assert kd['total_length_with_closure_mm'] == pytest.approx(
        kd['total_length_mm'] + e['closure_length_mm'], rel=1e-12)


@pytest.mark.parametrize('tip', ['dished', 'flat'])
def test_step_solid_volume_times_density(yanit, tip):
    pytest.importorskip('build123d')
    from hrma.export.assembly_mass import part_density
    from hrma.export.cad_solids import solid_volume_mm3
    from hrma.export.step_export import build_export_bundle
    y = yanit[tip]
    b = build_export_bundle(y, 'solid')
    kati = [k for ks in b.components.values() for ad, k in ks
            if 'forward_closure' in ad]
    assert len(kati) == 1 and kati[0].is_valid
    kayit = {p['id']: p for p in b.plan['parts']}['S02']
    rho, _kaynak = part_density(kayit, 'solid', y)
    kg = solid_volume_mm3(kati[0]) * 1e-9 * rho
    assert kg == pytest.approx(kapak(y)['closure_mass_kg'], rel=5e-3)
    kutu = kati[0].bounding_box()
    assert kutu.min.X == pytest.approx(-kapak(y)['closure_length_mm'],
                                       abs=1e-3)


def test_full_assembly_welds_the_dished_closure(yanit):
    pytest.importorskip('shapely')
    from hrma.export.assembly_full import build_full_assembly
    plan, montaj = build_full_assembly(yanit['dished'], 'solid')
    p = {q['id']: q for q in plan['parts']}
    assert montaj['ok'] and montaj['axial_hold']['ok']
    assert p['S02']['joint_method'] == 'butt_weld'
    assert p['S02']['dims']['thickness_mm']['value'] == kapak(
        yanit['dished'])['closure_thickness_mm']
    assert not {'S04', 'S01-fwd', 'S01-fwd-weld', 'S13-1'} & set(p)
    assert 'S04' in {n['id'] for n in plan['not_modelled']}
    kaynak = plan['checks']['forward_closure_joint']
    a, t = D / 2, T_CIZILEN
    ger = P * a * a / ((a + t) ** 2 - a * a)
    assert kaynak['weld_axial_stress_mpa'] == pytest.approx(ger, rel=1e-3)
    assert kaynak['minimum_safety_factor'] == pytest.approx(250 / ger,
                                                            rel=1e-3)
    # yalıtım kubbeyi izler, ateşleyici kutuptadır
    assert p['S08a']['bbox_mm']['x_mm'][0] == pytest.approx(-D / 4, abs=1e-6)
    assert p['S12']['bbox_mm']['x_mm'][0] < -(D / 4 + t)
    girisim = [g for g in montaj['interference'].get('pairs') or ()
               if 'S02' in (g.get('a'), g.get('b')) and not g.get('ok', True)]
    assert girisim == []


def test_full_assembly_keeps_the_ring_for_the_flat_closure(yanit):
    from hrma.export.assembly_full import build_full_assembly
    plan, montaj = build_full_assembly(yanit['flat'], 'solid')
    p = {q['id'] for q in plan['parts']}
    assert montaj['ok'] and {'S04', 'S01-fwd', 'S13-1'} <= p


# --- Uyarı, seçim, eski kayıt ----------------------------------------------

def uyarilar(y):
    return {u['code']: u for u in y.get('design_warnings') or ()}


def test_manufacturing_minimum_is_applied(yanit):
    """B29: asgarinin altı artık çizilmez; uyarı yerine kural var."""
    e, f = kapak(yanit['dished']), kapak(yanit['flat'])
    assert e['closure_thickness_governed_by'] == 'manufacturing_minimum'
    assert f['closure_thickness_governed_by'] == 'stress'
    for y in yanit.values():
        assert not [k for k in uyarilar(y) if 'closure_below' in k]
    assert 'warn.solid.closure_junction_overstressed' not in uyarilar(
        yanit['dished'])


def test_unknown_type_is_named_not_guessed():
    from hrma.app import app
    y = app.test_client().post('/calculate_solid', json=govde(
        closure_type='conical')).get_json()
    assert kapak(y)['closure_type_source'] == 'solver_recommendation'
    assert uyarilar(y)['warn.solid.closure_type_not_recognised'][
        'params'] == {'submitted': 'conical'}


def test_saved_body_without_the_choice_still_exports_flat(yanit):
    """3.0.x yanıtında seçim alanı yok: düz kapak, eski künye."""
    from hrma.export.cad_visualization import _front_cap_design
    from hrma.export.motor_assembly import build_plan
    y = copy.deepcopy(yanit['dished'])
    e = kapak(y)
    for k in [k for k in e if k.startswith('closure_')]:
        del e[k]
    c = _front_cap_design(y)
    assert c['thickness_mm'] == e['flat_head_thickness'] and 'type' not in c
    p = {q['id']: q for q in build_plan(y, 'solid')['parts']}['S02']
    assert p['geometry']['kind'] == 'revolve'
    assert any('models a FLAT head' in d for d in p['declared'])


def test_closure_that_cannot_be_sized_keeps_the_named_estimate():
    from hrma.engines.solid_rocket_engine import (
        SOLID_CASE_CLOSURE_MASS_FRACTION, SolidRocketEngine)
    m = SolidRocketEngine('bates', 'kndx', 75.0, 360.0, 32.0, 40.0,
                          overrides={'case_material': 'composite'})
    d = m._dry_mass_breakdown()
    assert d['closure_kg'] == pytest.approx(
        SOLID_CASE_CLOSURE_MASS_FRACTION * d['case_kg'], rel=1e-12)
    assert d['closure_basis'].startswith('ESTIMATE')


@pytest.mark.parametrize('kotu', [
    ('conical', 40, 42, 2), ('dished', 40, 42, 0), ('flat', 42, 40, 2),
    ('dished', float('nan'), 42, 2)])
def test_geometry_refuses_bad_input(kotu):
    with pytest.raises(ValueError):
        sc.closure_geometry(*kotu)


def test_screen_text_in_both_languages():
    with open(os.path.join(KOK, 'hrma', 'static', 'ui', 'i18n',
                           'i18n_ui_kati.js'), encoding='utf-8') as f:
        js = f.read()
    for k in ('ui.kt.a.closure_type', 'ui.kt.i.closure_type',
              'ui.kt.kapSecilen', 'ui.kt.kapInce', 'ui.kt.kapKutle',
              'ui.kt.kapGereken', 'ui.kt.kapKavsak', 'ui.kt.kapCivatali',
              'warn.solid.closure_junction_overstressed',
              'warn.solid.closure_type_not_recognised'):
        assert js.count(f"'{k}': '") == 2, k
    with open(os.path.join(KOK, 'hrma', 'static', 'ui', 'js', 'kati',
                           'form.js'), encoding='utf-8') as f:
        form = f.read()
    assert "closure_type: V('closure_type') || undefined" in form

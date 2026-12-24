"""SAYI/K13 adım 1 — rejeneratif cidarın dış kabuğu yerel yarıçapla iner.

Beklenen değerler burada elle kurulur (p, r ve taban), ürün işlevinden
alınmaz. Motor: 200 kN, 100 bar, kademeli LOX/RP-1 (kabuk tabanın üstünde).
"""
import contextlib
import copy
import io
import math

import pytest

from hrma.analysis import closeout_wall as cw

TABAN_MM = 2.0
S = dict(motor_name='E', fuel_type='rp1', oxidizer_type='lox', thrust=200000, chamber_pressure=100, mixture_ratio=2.3,
         nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60, feed_pressure=75, combustion_efficiency=97,
         contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
         engine_cycle='staged_combustion', cooling_type='regenerative', chamber_material='cucrzr')
_ONBELLEK = {}


def kos(**ek):
    k = tuple(sorted(ek.items()))
    if k not in _ONBELLEK:
        from hrma.app import app
        with contextlib.redirect_stdout(io.StringIO()):
            r = app.test_client().post('/calculate_liquid', json=dict(S, **ek), headers={'X-Requested-With': 'test'})
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        _ONBELLEK[k] = r.get_json()
    return copy.deepcopy(_ONBELLEK[k])


def kabuk(y):
    return next(k for k in y['structural_analysis']['chamber_structure']['wall_layers'] if k['role'] == 'closeout')


def cad(y):
    from hrma.export import cad_visualization as cv
    from hrma.export.motor_geometry import normalise_export_geometry
    md, _ = normalise_export_geometry(copy.deepcopy(y))
    return cv, md, cv.two_layer_wall_cad_geometry(md)


# --- kuralın kendisi -------------------------------------------------------
KAYIT = {'thickness_mm': 20.0, 'thickness_rule': 'local_radius', 'minimum_thickness_mm': 2.0, 'inner_radius_mm': 300.0}


@pytest.mark.parametrize('r,t', [(300.0, 20.0), (150.0, 10.0), (45.0, 3.0), (30.0, 2.0), (12.0, 2.0),
                                 (312.0, 16.0), (354.0, 2.0), (900.0, 2.0)])
def test_rule_by_hand(r, t):
    """İçeride orantı ve taban; ceketin ötesinde 3:1 iniş (12 mm'de 4 mm)."""
    assert cw.closeout_thickness_mm(KAYIT, r) == pytest.approx(t, rel=1e-12)


def test_user_thickness_and_old_record_stay_uniform():
    for kayit in (dict(KAYIT, thickness_rule='uniform'), {'thickness_mm': 20.0, 'inner_radius_mm': 300.0}):
        assert [cw.closeout_thickness_mm(kayit, r) for r in (12.0, 150.0, 900.0)] == [20.0] * 3


@pytest.mark.parametrize('alan', ['minimum_thickness_mm', 'inner_radius_mm'])
def test_incomplete_rule_is_refused(alan):
    with pytest.raises(ValueError, match='closeout_thickness_rule_incomplete'):
        cw.closeout_thickness_mm({k: v for k, v in KAYIT.items() if k != alan}, 100.0)


# --- motor -----------------------------------------------------------------
def test_every_section_keeps_the_safety_factor():
    """Bağlı kabuk (SAYI/H1): N = p_gaz·r_gaz + p_soğutucu·h, σ = N/t·(1 + t/2r_iç) + p·w²/2t².

    Gaz basıncı burada haznede oda basıncı, boğazdan sonra izantropik üst
    sınır olarak alınmaz: yalnız en ağır kesit (hazne) elle sınanır, öteki
    kesitlerde etin kuralı ve emniyetin haznedekinden düşük olmadığı."""
    y = kos()
    k = kabuk(y)
    cv, md, geo = cad(y)
    assert k['thickness_rule'] == 'local_radius' and k['minimum_thickness_mm'] >= TABAN_MM
    p, sy = k['coolant_pressure_bar'] / 10.0, k['yield_at_temperature_MPa']
    en_az = []
    for _z, r in cv.nozzle_wall_profile(md)['inner']:
        r_ic = r + geo['interface_mm']
        t = cv.two_layer_closeout_mm(geo, r)
        r_h = k['inner_radius_mm']
        beklenen = (k['thickness_mm'] * r_ic / r_h if r_ic <= r_h
                    else k['thickness_mm'] - (r_ic - r_h) / 3.0)
        beklenen = max(k['minimum_thickness_mm'], min(beklenen, k['thickness_mm']))
        assert t == pytest.approx(beklenen, rel=1e-9)
        # Oda basıncı her kesitte üst sınırdır (gaz genişledikçe düşer).
        if r_ic <= r_h:
            N = y['chamber_pressure'] / 10.0 * r + p * geo['channel_mm']
            en_az.append(sy / (N / t * (1 + t / (2 * r_ic)) + p * geo['channel_w_mm'] ** 2 / (2 * t * t)))
    # Haznede statik basınç oda basıncının %1-2 altındadır (akış hızlı).
    assert en_az[0] == pytest.approx(k['safety_factor'], rel=2e-2)
    assert en_az[0] <= k['safety_factor'] and min(en_az) >= 2.5


def test_published_chamber_and_throat_thickness():
    y = kos()
    k, c = kabuk(y), y['structural_analysis']['chamber_structure']
    ara = c['wall_layers'][0]['thickness_mm'] + c['channel_depth_mm']
    for ad, cap in (('chamber', y['chamber_diameter_mm']), ('throat', y['throat_diameter_mm'])):
        elle = max(k['minimum_thickness_mm'], k['thickness_mm'] * (cap / 2.0 + ara) / k['inner_radius_mm'])
        assert k[f'{ad}_thickness_mm'] == pytest.approx(elle, rel=1e-9)
    assert k['chamber_thickness_mm'] == pytest.approx(k['thickness_mm'], rel=1e-9)
    assert k['throat_thickness_mm'] < k['thickness_mm']
    assert c['wall_stack_thickness_mm'] == pytest.approx(ara + k['chamber_thickness_mm'], rel=1e-12)
    # Gerekli et aynı kesitte okunur: çizilen cidar gerekenden ince görünmez.
    assert ara + (k['chamber_thickness_mm'] * k['required_thickness_mm'] / k['thickness_mm']) == pytest.approx(c['required_wall_thickness'], rel=1e-9)
    assert c['required_wall_thickness'] <= c['wall_stack_thickness_mm'] * (1 + 1e-9)


def test_liner_check_reads_the_drawn_local_closeout(monkeypatch):
    """Astarın basınç payı (K11) boğazda çizilen kabukla hesaplanır."""
    from hrma.analysis import liner_life
    y = kos()
    k = kabuk(y)
    gorulen = []
    asil = liner_life.closed_form_stress

    def izle(c, *a, **kw):
        gorulen.append((c.radii[2] * 1e3, c.t_closeout_m * 1e3))
        return asil(c, *a, **kw)
    monkeypatch.setattr(liner_life, 'closed_form_stress', izle)
    # Kabuk seçimi (SAYI 33) ara levhaları da dener; hükmün okuduğu çağrılar
    # seçim bittikten sonrakilerdir.
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine as M
    sec = M._closeout_for_liner_target

    def secim(self, *a, **kw):
        y_ = sec(self, *a, **kw)
        gorulen.clear()
        return y_
    monkeypatch.setattr(M, '_closeout_for_liner_target', secim)
    _ONBELLEK.clear()
    kos()
    assert gorulen
    taban = k['minimum_thickness_mm']
    assert taban >= TABAN_MM
    for r_ic, t in gorulen:
        r_h = k['inner_radius_mm']
        assert t == pytest.approx(max(taban, min(k['thickness_mm'], k['thickness_mm'] * r_ic / r_h)
                                      if r_ic <= r_h else k['thickness_mm'] - (r_ic - r_h) / 3.0), rel=1e-6)


def test_user_closeout_is_drawn_everywhere_as_entered():
    y = kos(closeout_thickness=12)
    k = kabuk(y)
    assert k['thickness_rule'] == 'uniform'
    assert k['chamber_thickness_mm'] == k['throat_thickness_mm'] == k['thickness_mm'] == 12.0
    cv, md, geo = cad(y)
    p = cv.nozzle_wall_profile(md)
    assert not geo['closeout_tapers']
    assert {round(b[1] - a[1], 9) for a, b in zip(p['inner'], p['outer'])} == {round(geo['stack_mm'], 9)}


def test_old_saved_result_is_drawn_and_weighed_as_before():
    """3.1.0 öncesi yanıt yeni alanları taşımaz: tek kalınlık, halka kütlesi."""
    y = kos()
    c = y['structural_analysis']['chamber_structure']
    k = kabuk(y)
    for ad in ('thickness_rule', 'thickness_rule_basis', 'minimum_thickness_mm', 'chamber_thickness_mm',
               'throat_thickness_mm', 'chamber_required_thickness_mm', 'chamber_required_thickness_hoop_mm'):
        k.pop(ad)
    k['inner_radius_mm'] = k.pop('jacket_max_inner_radius_mm')     # eski kayıtta en büyük yarıçap
    ara = c['wall_layers'][0]['thickness_mm'] + c['channel_depth_mm']
    c['wall_stack_thickness_mm'] = ara + k['thickness_mm']
    cv, md, geo = cad(y)
    assert geo['closeout_mm'] == geo['closeout_max_mm'] == k['thickness_mm']
    p = cv.nozzle_wall_profile(md)
    assert all(b[1] - a[1] == pytest.approx(ara + k['thickness_mm'], rel=1e-12) for a, b in zip(p['inner'], p['outer']))
    r, L = md['chamber_diameter'] * 500.0, md['chamber_length'] * 1000.0
    r1, r2, r3 = r + geo['liner_mm'], r + ara, r + ara + k['thickness_mm']
    dolu = 1.0 - geo['n_channels'] * geo['channel_w_mm'] / (math.pi * (r1 + r2))
    elle = math.pi * L * 1e-9 * (geo['liner']['density'] * ((r1 ** 2 - r ** 2) + dolu * (r2 ** 2 - r1 ** 2))
                                 + geo['closeout']['density'] * (r3 ** 2 - r2 ** 2))
    assert cv.MotorCADDesigner()._estimate_component_mass('chamber', md) == pytest.approx(elle, rel=1e-9)


def test_the_shell_got_lighter_where_it_was_too_thick():
    """Önce / sonra: aynı motorun kabuğu her yerde en büyük etle ⟷ yerel etle."""
    y = kos()
    k = kabuk(y)
    m = y['component_sizing']['component_masses']
    tek = kos(closeout_thickness=round(k['thickness_mm'], 6))['component_sizing']['component_masses']
    assert m['combustion_chamber'] < 0.80 * tek['combustion_chamber']
    assert m['nozzle_assembly'] < 0.90 * tek['nozzle_assembly']

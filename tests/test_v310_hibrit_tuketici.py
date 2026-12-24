"""V310 H8: port düzeni uygulanmış hibritin tüketicileri ve yıldız port.

Ölçütler: ``docs/scofield/raw/OH/V310/bit-hibrit/OLCUT.md`` (P1–P5). Hidrolik
çapı port çapı sanan yer ya düzenin kendi büyüklüğünü okur ya da adıyla
"hesaplanmaz" der. Yıldızın alanı bağımsız yoldan (shapely tamponu) sınanır.
"""
import contextlib
import functools
import io
import json
import math
import re
import warnings
from pathlib import Path

import pytest

from hrma.analysis import hybrid_cost as hc
from hrma.analysis import hybrid_manufacturing as hm
from hrma.analysis import hybrid_port_layout as hpl
from hrma.engines.hybrid_rocket_engine import (GrainEnvelopeError,
                                               HybridRocketEngine)

ORNEK = dict(thrust=3000, burn_time=10, of_ratio=6, chamber_pressure=30,
             oxidizer_type='n2o', fuel_type='htpb', initial_gox=250,
             eta_c_star=0.89)
DUZENLER = {
    'vagon': dict(shape='wagon_wheel', count=6, center_port_ratio=1,
                  fillet_radius_mm=3, residual_web_mm=2),
    'halka': dict(shape='circular_ring', count=6, center_port_ratio=0,
                  residual_web_mm=2),
    'cift_d': dict(shape='double_d', fillet_radius_mm=3, residual_web_mm=2),
    'yildiz': dict(shape='star', points=5, valley_ratio=0.5,
                   fillet_radius_mm=3, residual_web_mm=2),
}
SOZLUK = (Path(__file__).resolve().parents[1]
          / 'hrma/static/ui/i18n/i18n_ui_hibrit.js').read_text('utf-8')


@functools.lru_cache(maxsize=None)
def kos(ad=None):
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        e = HybridRocketEngine(**ORNEK, port_layout=DUZENLER.get(ad))
        return e, e.calculate()


@functools.lru_cache(maxsize=None)
def uc(ad):
    """Formun gövdesiyle ``/calculate``in motoru (belge ve maliyet onu okur)."""
    from hrma.app import app
    q = DUZENLER[ad]
    govde = dict(thrust=3000, burn_time=10, of_ratio=6, chamber_pressure=30,
                 oxidizer_type='n2o', fuel_type='htpb', mass_flux_chamber=250,
                 include_plots=False, grain_shape=q['shape'],
                 residual_web_thickness=q['residual_web_mm'], **{
                     f: q[n] for f, n in hpl.FORM_FIELDS.items()
                     if n in q and n not in ('shape', 'residual_web_mm')})
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        r = app.test_client().post('/calculate', json=govde)
    assert r.status_code == 200, r.get_json()
    m = r.get_json()['motor']
    assert m['grain_design']['port_layout']['shape'] == q['shape']
    return m


@functools.lru_cache(maxsize=None)
def plan(ad):
    from hrma.export.assembly_full import size_full_motor
    return size_full_motor(uc(ad), 'hybrid')


# --- yıldız: bağımsız geometri ----------------------------------------------
def test_star_fuel_and_area_by_polygon_offset():
    from shapely.geometry import Point, Polygon
    e, r = kos('yildiz')
    b = r['grain_design']['port_layout']
    f = b['dimensions']['fillet_radius_mm'] * 1e-3
    assert f == pytest.approx(3e-3, rel=1e-9)
    n, rt, rv = 5, *(b['dimensions'][k] * 1e-3 for k in (
        'tip_radius_mm', 'valley_radius_mm'))
    assert rv / rt == pytest.approx(0.5, rel=1e-9)
    # Çekirdek: yuvarlatmasız yıldız; portun kendisi onun f kadar tamponu.
    parca = e.port_grain.port_set.ports[0].core.pieces
    cekirdek = Polygon([(p.p0.real, p.p0.imag) for p in parca])
    assert len(parca) == 2 * n
    boy, kasa = b['length_mm'] * 1e-3, b['outer_diameter_mm'] * 5e-4
    kesit = math.pi * kasa ** 2
    a0 = cekirdek.buffer(f, 256).area

    def kalan_kg(yanan_mm):
        """Yüzey ``yanan_mm`` gerileyince kasa dairesinde kalan yakıt."""
        port = cekirdek.buffer(f + yanan_mm * 1e-3, 256)
        return e.rho_f * boy * (kesit - port.intersection(
            Point(0, 0).buffer(kasa, 512)).area)

    assert b['flow_area_initial_m2'] == pytest.approx(a0, rel=1e-4)
    assert a0 == pytest.approx(e.mdot_ox / 250.0, rel=1e-3)
    assert r['fuel_mass_loaded'] == pytest.approx(
        e.rho_f * boy * (kesit - a0), rel=1e-3)
    # Tasarım: sabit oksitleyici debisi, istenen sürenin sonundaki yüzey.
    tasarim_mm = b['ports'][0]['web_mm']
    assert e.m_f_residual == pytest.approx(kalan_kg(tasarim_mm), rel=2e-3)
    # Yayımlanan kalan yakıt teslim eğrisinindir (yüklenen − yanan): boşalan
    # tankta sıvı biter, yüzey tasarım derinliğine varmadan yanma durur.
    teslim_mm = r['port_history']['web_mm']['star'][-1]
    assert r['tank_blowdown']['end_event'] == 'oxidizer_depleted'
    assert teslim_mm < tasarim_mm
    assert r['grain_design']['fuel_mass_residual_kg'] == pytest.approx(
        kalan_kg(teslim_mm), rel=2e-3)
    assert r['grain_design']['fuel_mass_residual_kg'] == pytest.approx(
        r['fuel_mass_loaded'] - r['fuel_mass_consumed_kg'], rel=1e-9)


@pytest.mark.parametrize('ek,kod', [
    (dict(points=2), 'port_layout_field_out_of_range'),
    (dict(points=5.5), 'port_layout_field_invalid'),
    (dict(valley_ratio=None), 'port_layout_field_missing'),
    (dict(valley_ratio=0.9), 'star_not_reentrant'),
    (dict(fillet_radius_mm=40), 'star_fillet_too_large'),
    (dict(residual_web_mm=None), 'residual_web_required'),
])
def test_star_that_cannot_be_built_is_refused_by_name(ek, kod):
    with pytest.raises(GrainEnvelopeError) as h, \
            contextlib.redirect_stdout(io.StringIO()):
        HybridRocketEngine(**ORNEK, port_layout=dict(
            DUZENLER['yildiz'], **ek)).calculate()
    assert h.value.invalid_fields[0]['reason'] == kod
    assert SOZLUK.count("'ui.h.pr.%s':" % kod) == 2     # EN ve TR


def test_star_fields_are_read_from_the_form():
    q = hpl.from_request({'grain_shape': 'star', 'grain_points': 6,
                          'grain_valley_ratio': 0.6,
                          'grain_fillet_radius_mm': 2,
                          'residual_web_thickness': 1})
    assert q.shape == 'star' and q.parameters == {
        'points': 6, 'valley_ratio': 0.6, 'fillet_radius_m': 0.002}


def test_every_refusal_of_the_layout_has_both_languages():
    """``raise PortLayoutError('kod'`` ile yükselen her adın cümlesi var."""
    kaynak = Path(hpl.__file__).read_text('utf-8')
    adlar = set(re.findall(r"PortLayoutError\(\s*'(\w+)'", kaynak))
    assert len(adlar) >= 6
    haric = {'port_layout_transient_regulated'}      # /calculate'te oluşmaz
    assert [a for a in sorted(adlar - haric)
            if SOZLUK.count("'ui.h.pr.%s':" % a) != 2] == []


# --- CAD, imalat, maliyet ----------------------------------------------------
@pytest.mark.parametrize('ad', DUZENLER)
def test_drawn_grain_and_cost_use_the_loaded_fuel(ad):
    r = uc(ad)
    p = next(q for q in plan(ad)['parts'] if q['id'] == 'H07')
    assert p['geometry']['kind'] == 'extrude_section'
    m = hc.analyze_hybrid(r, plan=plan(ad))
    yakit = next(q for q in m['cost_analysis']['parts'] if q['id'] == 'H07')
    assert yakit['mass_kg'] == pytest.approx(r['fuel_mass_loaded'], rel=1e-3)
    # Kuru kütle de aynı motorun montajındandır.
    w = r['structural_analysis']['weight_analysis']
    assert w['mass_source'] == 'drawn_assembly' and w['mass_gaps'] == []


@pytest.mark.parametrize('ad,bicimli', [('vagon', 6), ('halka', 0),
                                        ('cift_d', 2), ('yildiz', 1)])
def test_only_round_port_cores_are_priced_as_turned_bars(ad, bicimli):
    r = uc(ad)
    tk = hm.take_off(plan(ad), r)
    cek = [t for t in tk.tooling if t.name.startswith('port core')]
    red = [t for t in cek if t.reason == 'shaped_core_milling_rate_missing']
    assert len(red) == bicimli
    assert len(cek) == r['port_count']
    # Bütün çekirdeklerin kesiti portların akış alanıdır.
    alan = sum(t.volume_mm3 / t.envelope['length_mm'] for t in cek)
    assert alan * 1e-6 == pytest.approx(
        r['grain_design']['port_layout']['flow_area_initial_m2'], rel=2e-3)
    c = hc.cost_analysis(tk, r['total_impulse'])
    assert (c['development_costs_usd']['tooling'] is None) == bool(bicimli)


# --- OpenRocket --------------------------------------------------------------
@pytest.mark.parametrize('ad', DUZENLER)
def test_eng_file_carries_the_consumed_and_residual_fuel(ad):
    from hrma.export.openrocket_integration import OpenRocketExporter
    r = uc(ad)
    s = OpenRocketExporter.resolve_eng_propellant_split(r)
    b = r['tank_blowdown']
    assert s['consumed_kg'] + s['residual_kg'] == pytest.approx(
        r['propellant_mass_loaded_kg'], rel=1e-6)
    kalan_yakit = r['fuel_mass_loaded'] - b['fuel_burned_kg'] \
        if 'fuel_burned_kg' in b else r['grain_design'][
            'fuel_mass_residual_kg']
    assert s['residual_kg'] >= 0.9 * kalan_yakit


# --- belirsizlik: nominal örnek ekrandaki motor -------------------------------
@pytest.mark.parametrize('ad', ['vagon', 'yildiz'])
def test_uncertainty_nominal_is_the_same_grain(ad):
    e, r = kos(ad)
    with contextlib.redirect_stdout(io.StringIO()):
        q = HybridRocketEngine(**ORNEK, port_layout=DUZENLER[ad],
                               uq_mode=True)
        q.calculate()
    assert q.L_grain == pytest.approx(e.L_grain, rel=1e-9)
    assert q.m_f_loaded == pytest.approx(e.m_f_loaded, rel=1e-9)


def test_result_is_json_and_star_is_not_a_round_port():
    _e, r = kos('yildiz')
    g = json.loads(json.dumps(r['grain_design'], default=float))
    assert g['grain_type'] == 'port_layout' and r['port_count'] == 1
    assert g['port_layout']['shape'] == 'star'
    # Hidrolik çap, aynı alanlı dairenin çapından küçüktür.
    b = g['port_layout']
    assert b['hydraulic_diameter_initial_mm'] < 0.8e3 * math.sqrt(
        4.0 * b['flow_area_initial_m2'] / math.pi)

"""V35 TURBO-CAD: OCC katıları, STEP AP242, kütle, çakışma (build123d ister).

Bütün birimin ölçümü ``docs/.../turbo-cad/olcum_turbo_cad.py`` ile yapılır
(dakikalar sürer); burada yakıt turbopompasının SEÇİLMİŞ parçaları kurulur.
Ölçütler OLCUT.md: K2, K9, K10, K11 (parça bazında).
"""
import math

import numpy as np
import pytest

pytest.importorskip('build123d')

from hrma.analysis import blade_geometry as bg           # noqa: E402
from hrma.analysis import rotor_design as rd             # noqa: E402
from hrma.export import cad_turbopump as ct              # noqa: E402
from tests.test_v35_turbocad_kanat import (              # noqa: E402
    malzemeler, oks_pompasi, turbin, yakit_birimi)

SECILEN = ('inducer', 'spinner', 'impeller_1', 'wear_ring_1',
           'inlet_housing', 'bolts_inlet', 'volute_housing_1',
           'bearing_1_inner_race', 'bearing_1_balls', 'bearing_1_cage',
           'bearing_1_outer_race', 'nozzle_ring', 'shaft')


@pytest.fixture(scope='module')
def kurulu():
    u, p, t, r = yakit_birimi()
    u = dict(u, parts=[q for q in u['parts']
                       if q['name'][len('fuel_'):] in SECILEN])
    assert len(u['parts']) == len(SECILEN)
    return u, ct.build_unit_solids(u), p, t, r


def _k(kurulu, ad):
    u, kati = kurulu[:2]
    return kati[next(q['id'] for q in u['parts']
                     if q['name'] == 'fuel_' + ad)]


def test_k9_her_parca_tek_gecerli_kati(kurulu):
    u, kati = kurulu[:2]
    for q in u['parts']:
        k = kati[q['id']]
        beklenen = next((s['count'] for s in q['geometry']['steps']
                         if s['shape'] in ct.MULTI_SHAPES
                         and s['op'] == 'add'), 1)
        assert len(k) == beklenen, q['name']
        assert all(a.is_valid and a.volume > 0 for a in k), q['name']
        assert q['dims']
    assert max(r['fuzzy_mm'] for r in u['build_report']) <= 1e-3


def test_k2_cark_cikis_serbest_alani(kurulu):
    k = _k(kurulu, 'impeller_1')[0]
    e = kurulu[2]['impeller']['exit']
    r2 = e['diameter_m'] * 500
    dolu, xs = 0.0, []
    for f in k.faces():
        v = [math.hypot(a.Y, a.Z) for a in f.vertices()]
        if str(f.geom_type).endswith('CYLINDER') and v and \
                max(abs(a - r2) for a in v) < 1e-4:
            dolu += f.area
            b = f.bounding_box()
            xs += [b.min.X, b.max.X]
    acik = 2 * math.pi * r2 * (max(xs) - min(xs)) - dolu
    tas = (math.pi * e['diameter_m'] * e['width_m'] * e['contraction_factor']
           * 1e6)
    assert acik == pytest.approx(tas, rel=0.01)


def test_cark_dis_capi_ve_induser_capi(kurulu):
    b = _k(kurulu, 'impeller_1')[0].bounding_box()
    d2 = kurulu[2]['impeller']['exit']['diameter_m'] * 1e3
    assert b.max.Z - b.min.Z == pytest.approx(d2, rel=1e-4)
    i = _k(kurulu, 'inducer')[0]
    r = max(math.hypot(a.Y, a.Z) for a in i.vertices())
    assert 2 * r == pytest.approx(
        kurulu[2]['inducer']['inlet']['tip_diameter_m'] * 1e3, rel=1e-4)


def test_nozul_halkasindan_cikan_hacim(kurulu):
    """Kanal hacmi kanıtı: halka − katı = kanal hacmi × adet (taşmasız)."""
    k = _k(kurulu, 'nozzle_ring')[0]
    u = kurulu[0]
    q = next(p for p in u['parts'] if p['name'] == 'fuel_nozzle_ring')
    pr = np.array(q['geometry']['steps'][0]['profile'])
    V = math.pi * (pr[:, 1].max() ** 2 - pr[:, 1].min() ** 2) * (
        pr[:, 0].max() - pr[:, 0].min())
    n = bg.nozzle_passages(kurulu[3], 1, overshoot_mm=1e-6)
    kanal = sum(ct.blade_solid(b).volume for b in n['blocks']) * n['count']
    assert V - k.volume == pytest.approx(kanal, rel=2e-3)


def test_k9_step_ap242_geri_okuma(kurulu, tmp_path):
    u, kati = kurulu[:2]
    r = ct.write_unit_step(u, kati, str(tmp_path / 'tp.step'))
    assert r['ok'] and r['schema_ap242']
    assert r['solids'] == sum(len(v) for v in kati.values())
    assert r['max_volume_rel_error'] <= 1e-4


def test_k10_ortak_hacim_yok(kurulu):
    r = ct.check_interference(*kurulu[:2])
    assert r['ok'], (r['interferences'], r['swept_overlaps'])
    assert r['swept_min_clearance_mm'] > 0.0


def test_k10_carpisan_parca_yakalanir(kurulu):
    """Ters denetim: çark 1 mm öne kayınca aşınma halkasıyla/gövdeyle çakışır
    (OCC ortak hacmi bunu görmeli)."""
    from hrma.export.assembly_interference import occ_common_volume
    from hrma.export.assembly_solids import _moved_copy
    kay = _moved_copy(_k(kurulu, 'impeller_1')[0], -1.0, 0.0, 0.0)
    V, _d = occ_common_volume([kay], _k(kurulu, 'inlet_housing'), 0.0)
    assert V > 1.0


def test_k10_zarf_denetimi_carpismayi_yakalar(kurulu):
    """Süpürülen zarfla yapılan denetimin ters sınaması: gövde 1 mm geriye
    kayınca dönen çarkla (bütün açılarda) çakışma bulunur. Zarf parçayı
    kapsar: her parçada hacmi gerçek hacimden küçük olamaz."""
    from hrma.analysis.turbopump_housing import meridional_polygons
    from hrma.export.assembly_solids import _moved_copy
    u, kati = kurulu[:2]
    pid = next(q['id'] for q in u['parts']
               if q['name'] == 'fuel_inlet_housing')
    kay = dict(kati, **{pid: [_moved_copy(kati[pid][0], 1.0, 0.0, 0.0)]})
    r = ct.check_interference(u, kay, only_rotating=True)
    assert not r['ok']
    assert any({'fuel_impeller_1', 'fuel_inlet_housing'}
               == {c['a'], c['b']} for c in r['interferences'])
    pol = meridional_polygons(u)
    for q in u['parts']:
        if q['rotating']:
            z = ct.swept_envelope_solids(pol[q['id']], q['name'])
            assert sum(k.volume for k in z) >= sum(
                k.volume for k in kati[q['id']]) * (1.0 - 1e-6), q['name']


def test_kutle_ve_atalet_dolu_silindirle_uyusur(kurulu):
    """Mil: iki silindir + pah; kapalı biçimle kütle ve polar atalet."""
    u, kati = kurulu[:2]
    m = ct.mass_properties(u, kati)
    s = next(p for p in m['parts'] if p['name'] == 'fuel_shaft')
    pr = next(p for p in u['parts'] if p['name'] == 'fuel_shaft')[
        'geometry']['steps'][0]['profile']
    V = J = 0.0
    for (xa, ra), (xb, rb) in zip(pr[1:-1], pr[2:]):
        h = xb - xa
        V += math.pi * h * (ra * ra + ra * rb + rb * rb) / 3
        if abs(ra - rb) < 1e-12:
            J += math.pi / 2 * h * ra ** 4
        else:
            J += math.pi / 10 * h * (rb ** 5 - ra ** 5) / (rb - ra)
    rho = s['density_kg_m3']
    assert s['mass_kg'] == pytest.approx(V * rho * 1e-9, rel=1e-6)
    assert s['polar_inertia_kg_m2'] == pytest.approx(J * rho * 1e-15,
                                                     rel=1e-6)
    assert m['rotating']['mass_kg'] == pytest.approx(sum(
        p['mass_kg'] for p in m['parts'] if p['rotating']))


def test_k11_cark_kutlesi_rotor_design_ile(kurulu):
    u, kati, p, t, r = kurulu
    m = {q['name']: q['mass_kg'] for q in ct.mass_properties(
        u, kati)['parts']}
    beklenen = next(q['mass_kg'] for q in r['mass']['parts']
                    if q['name'] == 'impeller_1')
    assert m['fuel_impeller_1'] == pytest.approx(beklenen, rel=0.15)


def test_turbin_kanatlari_diske_kaynar():
    """Kanat kökü konisi kanat kenarına teğet kalırsa OCC birleşimi sessizce
    ayrık katı bırakıyordu: 5 kanatlı diskle bekçi."""
    u, p, t, r = yakit_birimi()
    q = next(a for a in u['parts'] if a['name'] == 'fuel_turbine_disc_1')
    b = u['surface_sets']['rotor_2']
    u['surface_sets']['rotor_2'] = dict(b, count=5)
    k = ct.build_part(q, u)
    assert len(k) == 1 and k[0].is_valid


def test_ara_kanatli_oksitleyici_carki_kurulur():
    p, m = oks_pompasi(), malzemeler()
    d = rd.shaft_diameter(power_W=52893.66, speed_rpm=14237.5,
                          yield_strength_Pa=m['shaft'][1]['yield_strength'],
                          turbine_overhung=False)
    from hrma.analysis.turbopump_housing import turbopump_unit
    u = turbopump_unit(p, unit='ox', prefix='TO', shaft={
        'bearing_bore_m': d['bearing_bore_m'],
        'pump_seat_diameter_m': d['torsion_diameter_m']}, materials=m,
        discharge_pressure_Pa=72.7e5, inlet_pressure_Pa=3.6e5, splitter=True)
    q = next(a for a in u['parts'] if a['name'] == 'ox_impeller_1')
    assert q['dims']['splitter_count'] == q['dims']['blade_count'] == 6
    k = ct.build_part(q, u)
    assert len(k) == 1 and k[0].is_valid


def test_bilinmeyen_bicim_adli_ret():
    u = yakit_birimi()[0]
    q = dict(u['parts'][0], geometry={'steps': [
        {'op': 'add', 'shape': 'yok'}]})
    with pytest.raises(ct.TurboCadError, match='shape_unknown'):
        ct.build_part(q, u)
    assert turbin()['rows']

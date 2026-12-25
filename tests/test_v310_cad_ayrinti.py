"""G5 CAD ayrıntıları: kubbe ağzı, itki çerçevesi yükü, gerçek yaylar, cıvata
pahı, kaynak kordonu, yakıt aralayıcısı, çark kökü yedekleri.

Ölçütler: ``docs/scofield/raw/OH/V310/son-cad/OLCUTLER.md``. Beklentiler
kapalı formdan ya da bağımsız sayısal integralden gelir; ürünün çıktısı
kilitlenmez. OCC isteyenler ``occ`` fikstürünü alır."""
import math

import numpy as np
import pytest

from hrma.export import assembly_details as ad
from hrma.export import assembly_full as af
from hrma.export import bolt_chamfers as bc
from hrma.export import true_curves as tc
# numpy 2'de ad değişti; tek kapı (tests/test_d26_termo_ucus_a1 bekçisi).
from hrma.utils.numeric_compat import trapezoid as _yamuk

GIRDI = {'gimbal_range': 5.0, 'gimbal_actuator_arm_mm': 255.0,
         'gimbal_material': 'inconel_718', 'thrust_offset_mm': 3.0,
         'slew_acceleration_deg_s2': 600.0,
         'actuator_supply': 'fuel_pump_discharge',
         'line_load_factor_g': 10.0}


@pytest.fixture(scope='module')
def yanitlar():
    from tests.test_cad_plan_v2 import _Yanitlar
    y = _Yanitlar()
    h = y['hybrid']
    return {'liquid': (y['liquid'], None), 'solid': (y['solid'], None),
            'hybrid': (h['motor'], h.get('injector'))}


@pytest.fixture(scope='module')
def planlar(yanitlar):
    return {t: af.size_full_motor(g, t, injector=i,
                                  mount=GIRDI if t == 'liquid' else None)
            for t, (g, i) in yanitlar.items()}


@pytest.fixture(scope='module')
def tasinan(yanitlar, planlar):
    return af.carry_thrust_frame(yanitlar['liquid'][0], planlar['liquid'],
                                 GIRDI)


@pytest.fixture(scope='module')
def occ():
    return pytest.importorskip('build123d')


def _p(plan, pid):
    return next(p for p in plan['parts'] if p['id'] == pid)


# ---------------------------------------------------------------------------
# Kubbe ağzı ve contası
# ---------------------------------------------------------------------------
def test_kubbe_contasinin_dis_dudagi_oluk_kadar(planlar):
    """Dudak ≥ oluk genişliği (SEAL_LAND_RULE), ağız yüzünden ölçülür."""
    k, c = _p(planlar['liquid'], 'L02'), _p(planlar['liquid'], 'L15-2')
    oluk = [q for q in c['cuts'] if q['type'] == 'face'][0]['profile_rz_mm']
    r0, r1 = min(q[1] for q in oluk), max(q[1] for q in oluk)
    yuz = [r for x, r in k['geometry']['profile_rz_mm'] if abs(x) < 1e-6]
    assert max(yuz) - r1 >= (r1 - r0) - 1e-9
    assert r0 - min(yuz) >= (r1 - r0) - 1e-9


def test_agiz_bilezigi_ic_yuzu_ve_kubbeyi_bozmaz(planlar):
    k = _p(planlar['liquid'], 'L02')
    segs = k['geometry']['segments']
    ic = segs[0]['points']
    R = k['dims']['inner_diameter_mm']['value'] / 2.0
    # İç yüz 2:1 elips: x = -(R/2)·sin, r = R·cos.
    for x, r in ic[:-1]:
        assert (r / R) ** 2 + (x / (R / 2.0)) ** 2 == pytest.approx(
            1.0, abs=1e-9)
    # Dış kontur kalınlaşan yerden sonra ete eşit uzaklıkta.
    t = k['dims']['thickness_mm']['value']
    x_kol = -k['dims']['rim_length_mm']['value']
    ince = np.array(ic)
    for x, r in segs[2]['points'][1:-1]:
        d = np.min(np.hypot(ince[:, 0] - x, ince[:, 1] - r))
        assert t - 1e-6 <= d <= t * 1.05, (x, r)
    assert max(q[0] for q in segs[2]['points']) < x_kol


# ---------------------------------------------------------------------------
# İtki çerçevesinin yükü
# ---------------------------------------------------------------------------
def test_itki_cercevesi_momenti_elle(tasinan):
    plan, besleme = tasinan
    c, g = plan['checks']['thrust_frame_on_flange'], besleme['gimbal']
    M = g['side_load_n'] * -g['pivot_x_mm'] / 1e3       # N·m
    assert c['moment_n_m'] == pytest.approx(M, rel=1e-12)
    G = c['seal_diameter_mm'] / 1e3
    # En büyük çizgisel yük: M/(πG²/4) = p·G/4 (basıncın çizgisel yükü).
    p = M / (math.pi * G * G / 4.0) * 4.0 / G
    assert c['equivalent_pressure_bar'] * 1e5 == pytest.approx(p, rel=1e-9)
    assert _p(plan, 'L12-dome')['load_check'] == c


def test_birlesim_cerceve_yuku_ile_yeniden_boyutlanir(yanitlar, planlar,
                                                      tasinan):
    from hrma.analysis.thrust_frame_flange import check_dome_flange
    plan, besleme = tasinan
    c = plan['checks']['thrust_frame_on_flange']
    assert c['ok'] is True
    assert all(v >= c['required'][a] * (1 - 1e-9)
               for a, v in c['safety_factors'].items())
    assert c['joint_sized_for_bar'] >= c['design_pressure_bar'] \
        + c['equivalent_pressure_bar'] - 1e-9
    # Yalnız basınçla boyutlanan birleşim aynı yükü taşımıyordu.
    once = check_dome_flange(besleme['gimbal'], planlar['liquid'])
    assert once['ok'] is False
    assert once['design_pressure_bar'] == pytest.approx(
        c['design_pressure_bar'])


def test_gimbalsiz_motorda_denetim_yok(yanitlar):
    p0 = af.size_full_motor(yanitlar['liquid'][0], 'liquid')
    plan, _b = af.carry_thrust_frame(yanitlar['liquid'][0], p0, None)
    assert plan is p0


# ---------------------------------------------------------------------------
# Gerçek yaylar
# ---------------------------------------------------------------------------
def test_oring_kesiti_gercek_yay_ve_kapali_hacim(planlar):
    for t in ('liquid', 'hybrid', 'solid'):
        for p in planlar[t]['parts']:
            if 'oring' not in p['name']:
                continue
            q = tc.curved_record(p)
            s = q['geometry']['segments']
            assert sum(a['type'] == 'arc' for a in s) == 4, p['id']
            # Kesit iki yarım daire + dikdörtgen; Pappus.
            x, r = q['bbox_mm']['x_mm'], q['bbox_mm']['r_mm']
            a, b = sorted((x[1] - x[0], r[1] - r[0]))
            alan = math.pi * a * a / 4.0 + (b - a) * a
            assert q['volume_mm3'] == pytest.approx(
                2.0 * math.pi * sum(r) / 2.0 * alan, rel=1e-6), p['id']


def test_yay_terimi_bagimsiz_integral():
    c = (3.0, 10.0, 2.0)
    uc = [(c[0] + 2 * math.cos(t), c[1] + 2 * math.sin(t))
          for t in (0.3, 0.9, 1.7)]
    t = np.linspace(0.3, 1.7, 200001)
    x, r = c[0] + 2 * np.cos(t), c[1] + 2 * np.sin(t)
    assert tc._arc_term(uc) == pytest.approx(_yamuk(r * r, x), rel=1e-9)
    assert tc._arc_term(uc[::-1]) == pytest.approx(-tc._arc_term(uc),
                                                   rel=1e-12)


def _halka(prof, pid='A'):
    return {'id': pid, 'name': pid.lower(), 'geometry': {
        'kind': 'revolve', 'profile_axes': ['x', 'r'], 'profile_rz_mm': prof,
        'edge_tags': [[] for _ in prof]}, 'volume_mm3': 1.0}


def test_ortak_egri_ancak_iki_yuzde_birlikte_cevrilir():
    """Biri eğri öteki kiriş olsaydı iki yüz birbirinin içine girerdi. Ortak
    nokta eğri sayılmayacak kadar azsa (3) ikisi de kiriş kalır; uzun ortak
    bölüm (14 nokta) iki parçada AYNI noktalardan geçen tek eğridir."""
    yay = [[10 * math.sin(a), 30 + 10 * math.cos(a)]
           for a in np.linspace(0.0, 1.2, 25)]
    ust = _halka(yay + [[yay[-1][0], 45.0], [0.0, 45.0]])
    es = _halka(yay[::-1] + [[0.0, 20.0], [yay[-1][0], 20.0]], 'B')
    yarim = _halka(yay[3:17][::-1] + [[yay[3][0], 20.0],
                                      [yay[16][0], 20.0]], 'C')
    birlikte = tc.with_true_curves({'parts': [ust, es]})['parts']
    assert [p['geometry']['kind'] for p in birlikte] == ['revolve_curve'] * 2
    az = _halka(yay[3:6][::-1] + [[yay[3][0], 20.0], [yay[5][0], 20.0]], 'C')
    ayri = tc.with_true_curves({'parts': [ust, az]})['parts']
    assert [p['geometry']['kind'] for p in ayri] == ['revolve'] * 2
    ortak = tc.with_true_curves({'parts': [ust, yarim]})['parts']
    egri = [{frozenset(tuple(np.round(q, 9)) for q in s['points'])
             for s in p['geometry']['segments'] if s['type'] in (
                 'arc', 'bspline_interp')} for p in ortak]
    # Yarım halkanın bütün eğrileri üst halkada da var; noktalar ortak yüzde.
    assert egri[1] and egri[1] <= egri[0]


def test_dogrusal_kirisler_birlesir_bicim_ayni():
    p = _halka([[0, 10], [1, 10], [2, 10], [5, 10], [5, 12], [3, 12], [0, 12]])
    q = tc.curved_record(p)
    assert q['geometry']['profile_rz_mm'] == [[0, 10], [5, 10], [5, 12],
                                              [0, 12]]
    assert q['volume_mm3'] == p['volume_mm3']


# ---------------------------------------------------------------------------
# Cıvata pahı, kordon, aralayıcı
# ---------------------------------------------------------------------------
M12 = {'d_mm': 12.0, 'length_mm': 60.0, 'head_height_mm': 7.5,
       'across_flats_mm': 18.0}


def test_pah_hacmi_bagimsiz_integralde():
    p = bc.chamfer(M12)
    prof = bc.envelope_profile(M12, p)
    a, t = M12['across_flats_mm'] / 2.0, p['top_radius_mm']
    egim = (prof[2][0] - prof[1][0]) / (prof[2][1] - prof[1][1])
    # Altıgenin altıda biri: f köşeden köşeye, r tepe dairesinden kenara.
    f = np.linspace(-math.pi / 6, math.pi / 6, 2001)
    u = np.linspace(0.0, 1.0, 2001)
    R = a / np.cos(f)
    r = t + u[:, None] * (R - t)
    ic = _yamuk((r - t) * r, u, axis=0) * (R - t)
    bas = 6.0 * egim * _yamuk(ic, f)
    s = np.linspace(0.0, p['tip_mm'], 20001)
    uc = _yamuk(math.pi * (36.0 - (6.0 - s) ** 2), s)
    assert bc.removed_volume_mm3(M12) == pytest.approx(bas + uc, rel=1e-5)
    # Diş dibi: ISO 68-1 temel profili, M12 P = 1,75 → d3 = 9,853 mm.
    assert 2 * p['root_radius_mm'] == pytest.approx(9.853, abs=5e-4)


def test_kisa_ya_da_tablosuz_civatada_pah_yok():
    assert bc.chamfer(dict(M12, length_mm=2.0)) is None
    assert bc.chamfer(dict(M12, d_mm=11.0)) is None
    assert bc.removed_volume_mm3(dict(M12, d_mm=11.0)) == 0.0


def test_kordon_bogazi_ve_yeri(planlar, tasinan):
    for plan, kid, fid in ((planlar['hybrid'], 'H04', 'H04-flange'),
                           (af.draw_true_curves(dict(tasinan[0], parts=[
                               p for p in tasinan[0]['parts']
                               if p['id'] != 'L13-stub'])), 'L02',
                            'L12-dome')):
        w, f = _p(plan, fid + '-weld'), _p(plan, fid)
        h = f['dims']['weld_leg_mm']['value']
        assert w['geometry']['throat_mm'] >= h / math.sqrt(2.0) - 1e-9
        # Köşe flanş deliğinin en dar yeri; bacak 60 dereceye açılan ağızda
        # yatıktır (Y2): boyu h, flanşın ön yüzünü geçmez.
        kose = min((tuple(q) for q in f['geometry']['profile_rz_mm']),
                   key=lambda q: (q[1], -q[0]))
        kordon = [tuple(q) for q in w['geometry']['profile_rz_mm']]
        k = min(range(len(kordon)), key=lambda i: math.dist(kordon[i], kose))
        assert math.dist(kordon[k], kose) < 1e-6
        for dal in (kordon[k::-1], kordon[k:]):
            assert sum(math.dist(p, q) for p, q in zip(dal, dal[1:])) == \
                pytest.approx(h, abs=1e-6)
        x0, x1 = w['bbox_mm']['x_mm']
        assert x1 == pytest.approx(kose[0], abs=1e-6)
        assert f['bbox_mm']['x_mm'][0] <= kordon[0][0] + 1e-9


def test_kordonun_yerinde_parca_varsa_cizilmez(planlar):
    """Sabit bağlanan motorda montaj gövdesi kordonun yerinde durabilir."""
    parca = [p for p in planlar['liquid']['parts']
             if p['id'] != 'L12-dome-weld']
    k = ad.dome_flange_weld(parca, 'L02', 'L12-dome')
    assert len(k) == 1
    (x0, x1), (r0, r1) = k[0]['bbox_mm']['x_mm'], k[0]['bbox_mm']['r_mm']
    engel = _halka([[x0, r0], [x1, r0], [x1, r1], [x0, r1]], 'L13-stub')
    assert ad.dome_flange_weld(list(parca) + [engel], 'L02',
                               'L12-dome') == []


def test_aralayici_boslugu_doldurur(planlar):
    P = planlar['solid']['parts']
    dilim = sorted((p for p in P if p['id'].startswith('S05-')),
                   key=lambda p: p['bbox_mm']['x_mm'][0])
    ara = [p for p in P if p['id'].startswith('S06-spacer')]
    assert len(ara) == len(dilim) - 1 > 0
    for a, b, s in zip(dilim, dilim[1:], ara):
        assert s['bbox_mm']['x_mm'] == [a['bbox_mm']['x_mm'][1],
                                        b['bbox_mm']['x_mm'][0]]
        assert s['bbox_mm']['r_mm'][1] == a['bbox_mm']['r_mm'][1]
        assert s['bbox_mm']['r_mm'][0] > a['bbox_mm']['r_mm'][0]


# ---------------------------------------------------------------------------
# Turbopompa çarkı: kanat kökü yedekleri
# ---------------------------------------------------------------------------
def test_kurulamayan_cark_oteki_kok_derinligiyle_denenir(monkeypatch):
    from hrma.export import cad_turbopump as ct
    gorulen = []

    def kur(rec, unit, cache=None, body=None):
        gorulen.append(rec['geometry']['steps'][0]['set'])
        if len(gorulen) < 2:
            raise ct.TurboCadError('part_not_single_solid', '20 solids')
        return ['kati']
    monkeypatch.setattr(ct, '_build_part', kur)
    rec = {'name': 'x', 'geometry': {
        'steps': [{'op': 'add', 'shape': 'surface_set', 'set': 'k'}],
        'root_alternates': [{'k': 'k_root_1'}, {'k': 'k_root_2'}]}}
    assert ct.build_part(rec, {}) == ['kati']
    assert gorulen == ['k', 'k_root_1']
    gorulen.clear()
    monkeypatch.setattr(ct, '_build_part', lambda *a, **k: (_ for _ in ())
                        .throw(ct.TurboCadError('shape_unknown', 'x')))
    with pytest.raises(ct.TurboCadError, match='shape_unknown'):
        ct.build_part(rec, {})          # biçim hatası yeniden denenmez


# ---------------------------------------------------------------------------
# OCC: iki örnek STEP ile geri okunur
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('tip', ['solid', 'hybrid'])
def test_ayrintilar_stepte_geri_okunur(occ, yanitlar, tmp_path, tip):
    from hrma.export.assembly_solids import read_step_leaves
    g, i = yanitlar[tip]
    if tip == 'solid':          # segmanlı arka birleşimde cıvata yoktur
        g = dict(g, structural_analysis=dict(
            g['structural_analysis'],
            aft_closure_joint={'requested_type': 'bolted'}))
    yol = tmp_path / 'm.step'
    plan, m = af.build_full_assembly(g, tip, injector=i, use_occ=True,
                                     step_path=str(yol))
    assert m['interference']['interferences'] == 0 and m['step']['ok']
    oku = {o['name']: o for o in read_step_leaves(yol)}
    beklenen = {'solid': ('grain_spacer_1_of_2', 'grain_spacer_2_of_2'),
                'hybrid': ('dome_flange_weld',)}[tip]
    kayit = {p['name']: p for p in plan['parts']}
    for ad_ in beklenen:
        assert oku[ad_]['volume_mm3'] == pytest.approx(
            kayit[ad_]['volume_mm3'], rel=1e-9)
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType as T
    from build123d import Solid

    def tur(sekil):
        return [BRepAdaptor_Surface(f.wrapped).GetType()
                for f in Solid(sekil).faces()]
    conta = next(o for a, o in oku.items() if a.startswith('oring'))
    # OCC aynı torusun iki 90° parçasını birleştirebilir; şerit (koni) yok.
    assert set(tur(conta['shape'])) == {T.GeomAbs_Torus, T.GeomAbs_Plane}
    assert 2 <= tur(conta['shape']).count(T.GeomAbs_Torus) <= 4
    civata = [o for a, o in oku.items() if 'bolt' in a and 'bolts' in a]
    # Uç (45°) ve baş (30°) pahı: iki koni yüzü.
    assert civata and all(tur(o['shape']).count(T.GeomAbs_Cone) == 2
                          for o in civata)

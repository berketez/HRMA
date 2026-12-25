"""ÖH V310 TAM-MOTOR-2 — üç örnek motor ve ablatif sıvı, eksiksiz montaj.

Analitik testler OCC istemez; ``occ`` işaretli olanlar build123d ister. Bu
dosya docs/ kanıtını OKUMAZ.
"""

import copy
import math

import pytest

from hrma.analysis import part_retention as pr
from hrma.constants import MOTOR_TYPES
from hrma.export import assembly_full as af
from hrma.export import assembly_mass as ma
from hrma.export import assembly_model as am

#: Çizilmeyen parçalar ve nedeni (yeni eksik ya da sessiz kapanma bozar).
EKSIK = {
    # K5: bombeli ön kapak kasaya kaynaklıdır, segman (S04) takılmaz.
    # 3.1.0 (fdde6a5bc): arka kapağı segman (S04-aft) tutar; cıvata (S14)
    # bu birleşimde yoktur (test_katida_arka_kapagi_tek_birlesim_tutar).
    'solid': {'S04': 'not_applicable', 'S14': 'not_applicable'},
    'hybrid': {},
    'liquid': {'L09': 'not_applicable', 'L10': 'superseded',
               'L12-nozzle': 'not_applicable'}}


@pytest.fixture
def occ():
    pytest.importorskip('build123d')


def _kur(govde, tip, inj=None, mount=None):
    once = copy.deepcopy(govde)
    plan, montaj = af.build_full_assembly(govde, tip, injector=inj,
                                          mount=mount)
    assert govde == once                    # girdi değişmez
    return {'govde': govde, 'plan': plan, 'montaj': montaj,
            'parca': {p['id']: p for p in plan['parts']}}


@pytest.fixture(scope='module')
def motorlar():
    from tests.test_cad_plan_v2 import _Yanitlar
    y, out = _Yanitlar(), {}
    for tip in MOTOR_TYPES:
        r = y[tip]
        g, inj = (r['motor'], r.get('injector')) if tip == 'hybrid' \
            else (r, None)
        out[tip] = _kur(g, tip, inj)
    return out


def _ablatif(**ek):
    from hrma.app import app
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import HEADERS, load_example_doc
    y = form_yuku('liquid', load_example_doc('liquid')['inputs']['fields'])
    y['cooling_type'] = 'ablative'
    y.update(ek)
    r = app.test_client().post('/calculate_liquid', json=y, headers=HEADERS)
    assert r.status_code == 200
    return _kur(r.get_json(), 'liquid')


@pytest.fixture(scope='module')
def ablatif():
    return _ablatif()


@pytest.fixture(scope='module')
def ablatif_halkali():
    """3.1.0: kabuk astarın arkasındaki sıcaklıkla boyutlanınca örnek motorun
    flanşı ayrı yük halkası istemiyor; 80 bar'da istiyor."""
    return _ablatif(chamber_pressure=80)


def _tamam(m):
    a = m['montaj']
    assert a['interference']['interferences'] == 0
    assert a['interference']['not_evaluated'] == 0
    assert a['rejected_parts'] == [] and a['feature_issues'] == []
    assert a['sequence']['ok'] and a['hole_alignment']['ok']
    assert m['plan']['conflicts'] == []
    assert a['ok']


@pytest.mark.parametrize('tip', MOTOR_TYPES)
def test_ornek_motor_eksiksiz_cakismasiz(motorlar, tip):
    _tamam(motorlar[tip])
    eksik = {n['id']: n['reason_code']
             for n in motorlar[tip]['plan']['not_modelled']}
    assert eksik == EKSIK[tip]


def test_katida_arka_kapagi_tek_birlesim_tutar(motorlar):
    """S14'ün "yok" sayılması ancak yerine segman çizildiyse doğrudur:
    segman yuvasında, tutucu halkanın arkasında ve nozul onun önündedir."""
    p = motorlar['solid']['parca']
    assert not [i for i in p if i.startswith('S14')]
    tutucu, segman, yuva = p['S03'], p['S04-aft'], p['S01-aft-groove']
    assert segman['bbox_mm']['x_mm'][0] == pytest.approx(
        tutucu['bbox_mm']['x_mm'][1], abs=1e-9)
    g = yuva['geometry']
    x0, x1 = (g['x_mm'] - g['width_mm'] / 2, g['x_mm'] + g['width_mm'] / 2)
    assert x0 - 1e-9 <= segman['bbox_mm']['x_mm'][0]
    assert segman['bbox_mm']['x_mm'][1] <= x1 + 1e-9
    # Segman yuvanın içine girer ama dibine dayanmaz.
    assert g['d_inner_mm'] / 2 < segman['bbox_mm']['r_mm'][1] \
        <= g['d_outer_mm'] / 2 + 1e-9
    neden = {n['id']: n['reason'] for n in motorlar['solid']['plan'][
        'not_modelled']}
    assert 'ring' in neden['S14'].lower(), neden['S14']


@pytest.mark.parametrize('tip', MOTOR_TYPES)
def test_her_parca_iki_yonde_tutulmus(motorlar, tip):
    """E1: bekçi. Dayanağı olmayan parça montajı ``ok`` bırakmaz."""
    h = motorlar[tip]['montaj']['axial_hold']
    assert h['unheld'] == [] and h['ok']
    assert set(h['parts']) == {
        p['id'] for p in motorlar[tip]['plan']['parts']
        if p['geometry']['kind'] not in am.FEATURE_KINDS
        or p['geometry'].get('segments')}


@pytest.mark.parametrize('tip, parca', [('solid', 'S05-1'), ('solid', 'S10c'),
                                        ('hybrid', 'H11c')])
def test_kayit_silinince_bekci_kirmizi(motorlar, tip, parca):
    """E2 (mutasyon): yapıştırma kaydı silinirse parça adıyla düşer."""
    plan = copy.deepcopy(motorlar[tip]['plan'])
    for p in plan['parts']:
        if p['id'] == parca:
            assert p.pop('retention')
    r = pr.axial_hold_report(am.build_models(plan),
                             motorlar[tip]['montaj']['mates'])
    assert not r['ok'] and parca in {q[0] for q in r['unheld']}


def test_plaka_boru_agzindaki_yuvada(motorlar):
    """H03 iki yanından tutulur; dayanak genişliği en büyük yükü taşır."""
    p = motorlar['hybrid']['parca']['H03']
    boru = motorlar['hybrid']['parca']['H01']['bbox_mm']['r_mm']
    d = motorlar['hybrid']['plan']['checks']['H03_retention']
    R = boru[0]
    assert p['bbox_mm']['r_mm'][1] == pytest.approx(R + d['rim_width_mm'])
    yuk = max(c['load_bar'] / 10 for c in motorlar['hybrid']['plan'][
        'checks']['H03_strength']['load_cases'].values()
        if c['target'] == d['target'])
    F = yuk * math.pi * R ** 2
    assert d['bearing_stress_MPa'] == pytest.approx(
        F / (2 * math.pi * R * d['rim_width_mm']), rel=1e-9)
    assert d['ok'] and d['tube_wall_left_mm'] > 0.0


def test_atesleyici_plaka_ekseninde_on_oda_degismez(motorlar):
    m = motorlar['hybrid']
    d = m['plan']['checks']['H15_placements']
    assert [d[k]['fits'] for k in ('side_normal', 'side_slanted',
                                   'slender_boss', 'plate_axis')] == [
        False, False, False, True]
    # Yandan yerleşim için gereken ön oda = bağlantı kutusu + göbek.
    kutu = m['parca']['H01-fwd']['keep_out_mm']['x_mm'][1]
    assert d['side_normal']['pre_chamber_length_needed_mm'] == \
        pytest.approx(kutu + d['side_normal']['boss_mm'])
    on = m['parca']['H09a']['bbox_mm']['x_mm']
    assert on[1] == pytest.approx(m['govde']['pre_chamber_length'] * 1e3)
    # Orifisler başın dışında; sepet port boşluğunda.
    assert d['plate_axis']['innermost_orifice_edge_mm'] > \
        d['plate_axis']['head_radius_mm']


@pytest.mark.parametrize('mount, aci', [(None, 0.0),
                                        ({'gimbal_range': 8}, 8.0)])
def test_baglanti_flansi_iki_durumda(motorlar, mount, aci):
    """G1: sabit ve gimballi; form girdisi yanıtta yoktur."""
    m = motorlar['liquid'] if mount is None else _kur(
        motorlar['liquid']['govde'], 'liquid', mount=mount)
    _tamam(m)
    d = m['plan']['checks']['mount']
    assert d['ok'] and d['gimbal_angle_deg'] == aci
    assert {'L13', 'L13-stub'} <= set(m['parca'])
    F = d['peak_thrust_n']
    assert d['lateral_n'] == pytest.approx(F * math.sin(math.radians(aci)))
    assert d['axial_n'] == pytest.approx(F * math.cos(math.radians(aci)))


def test_plakaya_pencere_kesilmez(motorlar):
    """T9'un kökü: L03 penceresi yalnız astardadır; plakada delikler
    birbirine girmez."""
    p = motorlar['liquid']['parca']
    hedef = [i for f in p['L03']['interfaces'] for i in f.get('in_parts', ())]
    assert 'L05' in hedef and 'L01' not in hedef
    m = am.build_models(motorlar['liquid']['plan'])['L01']
    assert m.channels == []
    assert 'holes_overlap' not in ma.part_moments(m)[1]


def test_kanal_ucu_eksene_dik():
    """Eğimli tabanlı kanalın ucu ``x_end`` düzlemidir: eklenen üçgen
    h·(h tan α)/2 (elle)."""
    from shapely.geometry import LineString, Polygon
    h, tan = 2.0, math.tan(math.radians(10.0))
    taban = [(0.0, 50.0), (100.0, 50.0 + 100.0 * tan)]
    tavan = LineString(taban).offset_curve(2.0 * h, join_style='mitre')
    ust = [(min(max(x, 0.0), 100.0), r) for x, r in tavan.coords]
    k = {'built_in': True, 'depth_mm': h, 'region': Polygon(
        taban + ust[::-1])}
    fark = ma.squared_channel_region(k).area - k['region'].area
    boy = 2.0 * h
    a = boy * math.cos(math.atan(tan))
    assert fark == pytest.approx(0.5 * a * boy * math.sin(math.atan(tan)),
                                 rel=1e-9)
    assert ma.squared_channel_region(dict(k, built_in=False)) is k['region']


def test_dirsek_hacmi_steinmetz():
    """Eş yarıçaplı iki dik silindirin tam kesişimi 16 a³/3 (Steinmetz)."""
    a = 2.5
    p = [{'id': 'L05', 'name': 'k', 'group': 'g', 'role': 'case',
          'class': 'pressure_boundary', 'dims': {}, 'material': None,
          'geometry': {
              'kind': 'revolve', 'profile_axes': ['x', 'r'],
              'profile_rz_mm': [[0, 50], [100, 50], [100, 90], [0, 90]],
              'holes': [
                  {'circuit': 'bore', 'n': 1, 'd_mm': 2 * a, 'x_mm': 40.0,
                   'ring_r_mm': 70.0, 'incline_deg': 90.0},
                  {'circuit': 'bore', 'n': 1, 'd_mm': 2 * a, 'x_mm': 80.0,
                   'ring_r_mm': 70.0, 'depth': 60.0, 'direction': '-x'}]}}]
    m = am.build_models(p)['L05']
    V = ma.crossed_bores(m, *m.holes)
    assert V.V == pytest.approx(16.0 * a ** 3 / 3.0, rel=1e-9)
    assert V.centroid == pytest.approx([40.0, 70.0, 0.0], abs=1e-9)
    assert 'holes_overlap' not in ma.part_moments(m)[1]


# --- Ablatif sıvı -----------------------------------------------------------
def test_yuk_halkasi_nozul_kabugu_kaynaklanmadan_gecer(ablatif_halkali):
    """Baş flanşın yük halkası tek parçadır: önünde kaynaklı flanş, arkasında
    deliğinden geniş nozul kabuğu vardır. Takılabilmesinin tek yolu kabuktan
    önce geçirilmesidir; sıra bunu söylemeli, motoru reddetmemelidir."""
    p = ablatif_halkali['parca']
    halka, kabuk = p['L15-ring-case'], p['L10']
    assert halka['bbox_mm']['r_mm'][0] < kabuk['bbox_mm']['r_mm'][1]
    sira = {h['part']: a['step'] for a in ablatif_halkali['montaj']['sequence'][
        'steps'] for h in a['moves']}
    assert sira['L15-ring-case'] < sira['L10']
    assert sira['L15-ring-case'] < sira['L15-bolts']


def test_ablatif_motor_takilir(ablatif):
    """A1: astar, kabuk ve baş flanşı; gaz konturu değişmez."""
    _tamam(ablatif)
    p, g = ablatif['parca'], ablatif['govde']
    assert {'L05', 'L10', 'L12', 'L12-dome', 'L13', 'L09-1', 'L09-2',
            'L09-3', 'L09-4'} <= set(p)
    r_t = min(q['bbox_mm']['r_mm'][0] for i, q in p.items()
              if i.startswith('L09'))
    assert r_t == pytest.approx(
        g['motor_geometry']['throat_diameter'] * 500.0, rel=1e-9)
    r_ex = min(r for x, r in p['L09-4']['geometry']['profile_rz_mm']
               if abs(x - p['L09-4']['bbox_mm']['x_mm'][1]) < 1e-6)
    assert r_ex == pytest.approx(
        g['motor_geometry']['exit_diameter'] * 500.0, rel=1e-6)
    d = ablatif['plan']['checks']['shell_design']
    assert d['ok'] and d['safety_factor'] >= d['target']
    assert d['girth_weld_safety_factor'] >= d['target']


def test_ablatif_yakit_geciti_kamaraya_acilmaz(ablatif):
    """Halkanın delikleri ön bilezikteki eksenel geçitte biter."""
    m = am.build_models(ablatif['plan'])['L05']
    cep = ablatif['parca']['L05']['aft_shell_r_mm'][0]
    halka = [h for h in m.holes if h.feature == 'L03']
    assert halka
    assert all(h.r_stop - h.d / 2.0 >= cep + 2.0 for h in halka)


# --- OCC --------------------------------------------------------------------
def test_yakit_boslugu_tek_parca_butun_orifislere_ulasir(occ, motorlar):
    """G2, OCC: plakanın boşluğu = 1 yakıt ağı + 100 ayrı oksitleyici yolu;
    yakıt ağı oksitleyici yüzüne açılmaz."""
    from build123d import GeomType
    from hrma.export import assembly_solids as s
    m = am.build_models(motorlar['liquid']['plan'])
    p = m['L01']
    x0, x1 = p.x_range
    r_i, R = p.record['bbox_mm']['r_mm']
    zarf = s._boolean(s._cylinder((x0, 0, 0), (1, 0, 0), R, x1 - x0),
                      [s._cylinder((x0 - 1, 0, 0), (1, 0, 0), r_i,
                                   x1 - x0 + 2)])
    bos = s._boolean(zarf, [k for i in m if i.startswith('L01')
                            for k in s.build_part_solid(m[i])])

    def agiz(k, x):
        return sum(f.geom_type == GeomType.PLANE
                   and abs(f.center().X - x) < 1e-6 for f in k.faces())
    parca = sorted(bos.solids(), key=lambda q: -q.volume)
    assert len(parca) == 101
    assert (agiz(parca[0], x1), agiz(parca[0], x0)) == (100, 0)
    assert {(agiz(k, x1), agiz(k, x0)) for k in parca[1:]} == {(1, 1)}


@pytest.mark.parametrize('pid', ['L01', 'L05'])
def test_kutle_hacmi_occ_ile_ayni(occ, motorlar, pid):
    """T9: kapalı biçim ⟷ uyarlamalı OCC integrali ≤ 1e-6 (eskiden L05'te
    6,3e-5, L01'de 1,9e-4; toplamda birbirini örtüyordu)."""
    from hrma.export import assembly_solids as s
    m = am.build_models(motorlar['liquid']['plan'])[pid]
    V = s._adaptive_volume(s.build_part_solid(m)[0])
    assert ma.part_moments(m)[0].V == pytest.approx(V, rel=1e-6)


def test_hizli_yol_ayni_hukum(occ, motorlar):
    """S2: n katlı üst sınır ⟷ tam boolean; ayrık kesit eleği yalnız gerçekten
    uzak çifti atar."""
    from shapely.geometry import box

    from hrma.export import assembly_interference as ai
    from hrma.export import assembly_solids as s
    m = am.build_models(motorlar['liquid']['plan'])
    K = {i: s.build_part_solid(m[i]) for i in ('L05', 'L03')}
    tol = am.contact_tolerance_mm()
    ust = s.cyclic_upper_bound(m['L05'], m['L03'], K, tol)
    tam = ai.occ_common_volume(K['L05'], K['L03'], tol)
    assert ust is not None and ust[1] <= tol and tam[1] <= tol
    assert tam[0] <= ust[0] + 1e-6

    class Kati:
        def __init__(self, b):
            self.meridian_shape = b
    a = Kati(box(0, 0, 10, 10))
    assert s.surely_separate(a, Kati(box(0, 10.1, 10, 20)))
    assert not s.surely_separate(a, Kati(box(0, 10.01, 10, 20)))
    assert not s.surely_separate(a, object())

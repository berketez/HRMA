"""ÖH V308 TAM-MOTOR — bütün parçalarıyla tam motor (analitik; OCC'siz).

Gövdeler FORM yolundan (ürünün örnek projeleri). Ölçütler:
``docs/scofield/raw/OH/V308/tam-motor/kabul_olcutleri.md`` (koddan önce).
Beklentiler ölçütten, kapalı formülden ya da çözücünün yayımladığı sayıdan
gelir; montajın kendi çıktısı beklenti olarak yazılmaz.
"""

import copy
import math

import pytest

from hrma.analysis import part_nozzle_housing as nh
from hrma.constants import MOTOR_TYPES
from hrma.export import assembly_full as af
from hrma.export import assembly_model as am

#: Çizilmeyen parçalar ve nedeni. Yeni bir eksik ya da sessizce kapanan bir
#: eksik bu tabloyu bozar.
EKSIK = {
    # Karar K5 (3.1.0): örnek katının kapağı bombelidir ve kasaya
    # kaynaklıdır; ön segman (S04) yalnız düz kapakta vardır. Arka birleşim
    # segmanlıdır (S04-aft), kapak cıvatası (S14) yoktur.
    'solid': {'S04': 'not_applicable', 'S14': 'not_applicable'},
    'hybrid': {},
    'liquid': {'L09': 'not_applicable', 'L10': 'superseded',
               'L12-nozzle': 'not_applicable'}}


@pytest.fixture(scope='module')
def motorlar():
    from tests.test_cad_plan_v2 import _Yanitlar
    y, out = _Yanitlar(), {}
    for tip in MOTOR_TYPES:
        r = y[tip]
        govde, inj = (r['motor'], r.get('injector')) if tip == 'hybrid' \
            else (r, None)
        once = copy.deepcopy(govde)
        plan = af.size_full_motor(govde, tip, injector=inj)
        assert govde == once                # girdi değişmez
        out[tip] = {'govde': govde, 'plan': plan,
                    'montaj': am.build_assembly(plan, motor_type=tip,
                                                motor_data=govde),
                    'parca': {p['id']: p for p in plan['parts']}}
    return out


@pytest.mark.parametrize('tip', MOTOR_TYPES)
def test_butun_parcalar_cakismadan_takilir(motorlar, tip):
    """T2-T8: elle değişiklik ve ``drop`` olmadan."""
    m, a = motorlar[tip]['plan'], motorlar[tip]['montaj']
    assert m['conflicts'] == []
    assert a['rejected_parts'] == [] and a['feature_issues'] == []
    assert a['interference']['interferences'] == 0
    assert a['interference']['not_evaluated'] == 0
    assert a['hole_alignment']['ok']
    assert a['sequence']['ok']
    takilan = {h['part'] for s in a['sequence']['steps'] for h in s['moves']}
    kati = {p['id'] for p in m['parts']
            if p['geometry']['kind'] not in am.FEATURE_KINDS
            or p['geometry'].get('segments')}
    assert takilan == kati
    assert a['ok']


@pytest.mark.parametrize('tip', MOTOR_TYPES)
def test_katalogdaki_her_parca_cizili_ya_da_adli_eksik(motorlar, tip):
    """T1: sessizce düşen parça yok."""
    from hrma.export.motor_assembly import PART_CATALOG
    m = motorlar[tip]['plan']
    eksik = {n['id']: n for n in m['not_modelled']}
    assert {k: n['reason_code'] for k, n in eksik.items()} == EKSIK[tip]
    assert all(n['reason'] for n in eksik.values())
    aile = {p['id'].split('-')[0] for p in m['parts']} | set(eksik) | {
        d['id'] for d in m['superseded']}
    # Bölge (yanma odası hacmi, kanal) parça değildir: kendi ebeveynindedir.
    bolge = {k[0] for k in PART_CATALOG[tip] if k[3] == 'region'}
    if tip == 'liquid':
        bolge |= {'L06', 'L17'}
    kayip = {k[0] for k in PART_CATALOG[tip]} - aile - bolge
    assert kayip == set()


def test_bas_taraf_kubbe(motorlar):
    """Tasarım kararı 1; katı: karar K5 (3.1.0), varsayılan bombeli. Düz
    kapaklı katının segmanlı montajı test_v310_sayi_kati_kapak'tadır."""
    h, s, k = (motorlar[t]['parca'] for t in ('hybrid', 'liquid', 'solid'))
    assert {'H04', 'H04-flange'} <= set(h) and 'H02' not in h
    assert {'L02', 'L12-dome', 'L12'} <= set(s) and 'L16' not in s
    assert 'S02' in k and 'S04' not in k
    assert k['S02']['joint_method'] == 'butt_weld'
    assert k['S02']['joins'] in k


def test_ceket_yerinde_kaplanir_ve_bir_kez_sayilir(motorlar):
    """Tasarım kararı 2 + T11: astar ile ceket aynı kenarı paylaşır."""
    p = motorlar['liquid']['parca']
    assert p['L07']['assembly_method'] == 'formed_in_place'
    assert p['L07']['formed_on'] == ['L05'] and 'L10' not in p
    m = am.build_models(motorlar['liquid']['plan'])
    ortak = m['L05'].section.intersection(m['L07'].section)
    hacim = 2 * math.pi * ortak.centroid.y * ortak.area if ortak.area else 0.
    assert hacim <= 1e-6
    et = p['L07']['dims']['wall_thickness_mm']['value']
    kat = motorlar['liquid']['govde']['structural_analysis'][
        'chamber_structure']['wall_layers']
    assert et == [q for q in kat if q['role'] == 'closeout'][0][
        'thickness_mm']


def test_kanal_uclari_pencerelerde_kapanir(motorlar):
    """Kanal iki pencere arasındadır; iki uçta katı halka kalır."""
    from hrma.analysis.part_manifold import INTERPROPELLANT_METAL_MM
    p = motorlar['liquid']['parca']
    k = p['L05']['geometry']['channels']
    x_son = p['L05']['bbox_mm']['x_mm'][1]
    assert k['x_start_mm'] == pytest.approx(INTERPROPELLANT_METAL_MM)
    assert 0.0 < x_son - k['x_end_mm'] < 0.1 * x_son
    pencere = [f for f in p['L08']['interfaces']
               if f['kind'] == 'channel_windows'][0]
    assert k['x_end_mm'] == pytest.approx(
        max(pencere['x_mm']) + pencere['length_mm'] / 2.0)
    ilk, son = k['floor_segments'][0], k['floor_segments'][-1]
    assert ilk['points'][0][0] == k['x_start_mm']
    assert son['points'][-1][0] == k['x_end_mm']
    # Kapalı uçta çıkarılan hacim açık kanaldakinden azdır.
    from hrma.export.motor_assembly import build_plan
    acik = next(q for q in build_plan(motorlar['liquid']['govde'], 'liquid',
                                      detail='full')['parts']
                if q['id'] == 'L05')
    assert p['L05']['volume_mm3'] > acik['volume_mm3']


def test_yakit_halkasi_flansin_arkasinda_yakit_kubbeye_acilmaz(motorlar):
    """Tasarım kararı 4: L03 kutunun dışında; yakıt orifisi kör."""
    p = motorlar['liquid']['parca']
    somun = p['L15-nuts']['bbox_mm']['x_mm']
    assert p['L03']['bbox_mm']['x_mm'][0] >= \
        p['L12']['keep_out_mm']['x_mm'][1] + somun[1] - somun[0] - 1e-6
    m = am.build_models(motorlar['liquid']['plan'])['L01']
    x0 = m.section.bounds[0]
    delik = {c: [h for h in m.holes if h.circuit == c]
             for c in ('fuel', 'oxidizer', 'counterbore')}
    assert delik['fuel'] and delik['oxidizer']
    acan = [h for h in delik['counterbore'] if h.x0 <= x0 + 1e-9]
    assert len(acan) == len(delik['oxidizer'])


@pytest.mark.parametrize('tip, govde, isil, contalar', [
    ('solid', 'S09', ('S08b', 'S10b', 'S10c'), ('S13-3',)),
    ('hybrid', 'H10', ('H09c', 'H11b', 'H11c'), ('H13-2', 'H13-3'))])
def test_lule_govdesi(motorlar, tip, govde, isil, contalar):
    """T12, T13: cep ısıl parçaları içine alır, gaz yolu değişmez, et kendi
    hedefini tutar (Lamé'nin elle yazılmış ikinci yolu)."""
    from shapely.geometry import Polygon
    p, plan = motorlar[tip]['parca'], motorlar[tip]['plan']
    g = p[govde]
    assert g['material']['key'] not in (None, 'graphite')
    kesit = Polygon(g['geometry']['profile_rz_mm'])
    for i in isil:
        q = Polygon(p[i]['geometry']['profile_rz_mm'])
        assert kesit.intersection(q).area <= 1e-6, i
        assert kesit.distance(q) <= 1e-6, i         # yüzü yüzüne
    d = plan['checks'][govde]
    r_t = g['dims']['throat_diameter_mm']['value'] / 2.0
    ek = min(q['bbox_mm']['r_mm'][0] for i, q in p.items()
             if i.split('-')[0] in ('S10', 'H11'))
    assert ek == pytest.approx(r_t, abs=1e-9)
    # İkinci yol: aynı gerilmeler en büyük cepte, burada elle.
    ri = g['dims']['largest_pocket_diameter_mm']['value'] / 2.0
    ro, P = ri + d['wall_mm'], d['design_pressure_bar'] / 10.0
    a = (ro / ri) ** 2
    s_t = P * (a + 1.0) / (a - 1.0)
    s_x = P * (1.0 - (r_t / ri) ** 2) / (a - 1.0)
    vm = math.sqrt(s_t ** 2 + s_x ** 2 + P ** 2 - s_t * s_x + s_t * P
                   + s_x * P)
    assert d['von_mises_MPa'] == pytest.approx(vm, rel=1e-9)
    assert d['yield_MPa'] / vm >= d['target']
    assert d['wall_mm'] >= d['rule_wall_mm']
    # Et her noktada en az GEREKEN kadar (normal yönde). Dış yüz çokgendir:
    # kirişin ortasında anma etinden en çok 0,02 mm eksilir (ölçüldü).
    ic = [q for i in isil for q in p[i]['geometry']['profile_rz_mm']]
    dis = nh._outer_line(g)
    from shapely.geometry import LineString, Point
    hat = LineString(dis)
    en_ince = min(hat.distance(Point(q)) for q in ic)
    assert en_ince >= d['required_wall_mm']
    assert en_ince >= d['wall_mm'] - 0.03
    for c in contalar:
        assert p[c]['cuts'][0]['parent'] in p


def test_gerekli_et_kapali_bicimle_ayni():
    """``required_wall_mm`` ⟷ eksenel yüksüz ince uç: von Mises kökü yerine
    konunca izin verilen gerilmeyi verir; sınırın üstü ``None``."""
    for P, ri, rt, S in ((7.5, 40.0, 9.0, 86.0), (0.5, 500.0, 100.0, 300.0),
                         (20.0, 5.0, 1.0, 400.0)):
        t = nh.required_wall_mm(P, ri, rt, S)
        assert nh.housing_stress(P, ri, ri + t, rt)['von_mises_MPa'] == \
            pytest.approx(S, rel=1e-9)
        assert t >= P * ri / S * 0.8
    assert nh.required_wall_mm(100.0, 10.0, 1.0, 50.0) is None


def test_cep_cizgisi_bosluktan_buyuk_yaricapla_gecer():
    """Eksenel genleşme boşluğunda cep daralmaz: parçalar önden girer."""
    assert nh.pocket_line([[(0., 30.), (10., 20.)], [(11., 25.), (20., 24.)]]
                          ) == [(0., 30.), (10., 20.), (10., 25.),
                                (11., 25.), (20., 24.)]
    assert nh.pocket_line([[(0., 30.), (10., 26.)], [(11., 25.), (20., 24.)]]
                          ) == [(0., 30.), (10., 26.), (11., 26.),
                                (11., 25.), (20., 24.)]


def test_silindire_yakin_kenar_eti_azaltmadan_duzlesir():
    """Binde birin altındaki eğim silindir olur, yarıçap büyüğe çekilir."""
    d = nh.flatten_near_cylinders([(0., 10.), (5., 10.), (10., 10.004),
                                   (20., 8.)])
    assert d == [(0., 10.004), (10., 10.004), (20., 8.)]
    egik = [(0., 10.), (10., 9.9), (20., 9.)]
    assert nh.flatten_near_cylinders(egik) == egik


def test_govde_girdisi_eksikse_adli_eksik(motorlar):
    r = nh.size_parts(motorlar['solid']['govde'], 'solid', {'parts': [
        p for i, p in motorlar['solid']['parca'].items() if i != 'S10b']})
    assert r['parts'] == []
    assert 'S10b' in r['not_modelled'][0]['reason']
    assert nh.size_parts(motorlar['liquid']['govde'], 'liquid')['parts'] == []


def test_atesleyici_yalitimdan_gecer_hibritte_plaka_ekseninde(motorlar):
    """Tasarım kararı 4: S08a'nın deliği; H15 flanşın altına sığmaz, plaka
    ekseninde çizilir."""
    m = am.build_models(motorlar['solid']['plan'])
    r = m['S12'].section.intersection(m['S08a'].section)
    assert r.area <= 1e-9
    assert m['S08a'].axis_bores
    # Uç (S12) yalıtımın eksendeki deliğini geçer: gaz tarafında biter.
    assert m['S12'].section.bounds[2] > max(q[2] for q in m['S08a'].axis_bores)
    # V310: H15 plaka ekseninde; yandan yerleşimin gereken ön oda boyu yazılı.
    h = motorlar['hybrid']
    d = h['plan']['checks']['H15_placements']
    kutu = h['parca']['H01-fwd']['keep_out_mm']['x_mm'][1]
    assert d['chosen'] == 'plate_axis'
    # Sepetin ucu plakanın gaz yüzünü geçer.
    assert d['plate_axis']['tip_x_mm'] > h['parca']['H03']['bbox_mm'][
        'x_mm'][1]
    # Yandan göbek elle: diş çapı + 2 x ağız borusu eti. Et, UG-37 alan
    # defterini tutan en ince standart levhadır (en incesi 1,0 mm). Örnekte
    # P 3,0 MPa, S 215/2,5 = 86 MPa, R 51,6, t 5,0: t_r 1,84 mm; gereken
    # 55,2 mm², 1,0 mm'lik boruyla var olan 97,2 mm². Eski 33,0 mm sabiti
    # emniyet hedefi 4 iken yazılmıştı (o hesapta boru 3,0 mm, göbek 36 mm).
    sa = h['govde']['structural_analysis']
    ca = sa['chamber_analysis']
    P = sa['design_parameters']['design_pressure'] / 10.0           # MPa
    S = ca['yield_strength_used_MPa'] / ca['design_safety_factor_target']
    R, t = ca['diameter'] / 2.0, ca['wall_thickness_used_mm']
    cap = h['parca']['H15']['dims']['thread_diameter_mm']['value']
    t_r = P * R / (S - 0.6 * P)

    def tutar(tn):
        trn = P * cap / 2.0 / (S - 0.6 * P)
        pay = max(cap / 2.0, t + tn)
        return tn >= trn and 2.0 * pay * (t - t_r) + 5.0 * (
            tn - trn) * min(t, tn) >= cap * t_r
    tn = next(q for q in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0) if tutar(q))
    assert d['side_normal']['boss_mm'] == pytest.approx(cap + 2.0 * tn)
    assert d['side_normal']['pre_chamber_length_needed_mm'] == pytest.approx(
        kutu + cap + 2.0 * tn)


@pytest.mark.parametrize('tip', MOTOR_TYPES)
def test_kutle_ve_kunye(motorlar, tip):
    """T9, T14: malzemesi olmayan yalnız contalar; ölçü künyesiz değil."""
    a, m = motorlar[tip]['montaj'], motorlar[tip]['plan']
    aile = {'solid': 'S13', 'hybrid': 'H13', 'liquid': 'L15'}[tip]
    assert all(e['part'].startswith(aile + '-')
               for e in a['mass']['missing_inputs'])
    assert a['mass']['empty']['mass_kg'] > 0.0
    for p in m['parts']:
        for ad, d in p['dims'].items():
            assert d['source'].get('kind'), (p['id'], ad)


def test_belirlenimci(motorlar):
    g = motorlar['solid']['govde']
    assert am.canonical_json(af.size_full_motor(g, 'solid')) == \
        am.canonical_json(motorlar['solid']['plan'])


def test_port_ilkelli_tane_iki_dilim_kapali_formul():
    """Planın port kaydı (CV-11): boyun yarısında ek kare port. Hacim ve
    eksenel ağırlık merkezi elle yazılan formülle aynı."""
    from hrma.export.assembly_mass import part_moments
    R, r, a, L = 50.0, 10.0, 12.0, 80.0
    daire = {'type': 'circle', 'center_mm': [0.0, 0.0], 'r_mm': r}
    kare = {'type': 'polygon', 'points_mm': [[25., -a / 2], [25. + a, -a / 2],
                                             [25. + a, a / 2], [25., a / 2]]}
    geo = {'kind': 'extrude_section', 'section_axes': ['y', 'z'],
           'x0_mm': 5.0, 'x1_mm': 5.0 + L, 'outer_radius_mm': R,
           'ports': [{'x0_mm': 5.0, 'x1_mm': 5.0 + L / 2,
                      'primitives': [daire]},
                     {'x0_mm': 5.0 + L / 2, 'x1_mm': 5.0 + L,
                      'primitives': [daire, kare]}]}
    m = am.build_models([{
        'id': 'S05', 'name': 'tane', 'group': '40_propellant',
        'role': 'propellant', 'class': 'propellant', 'geometry': geo,
        'dims': {}, 'material': {'key': 'kndx'}}])['S05']
    A1 = math.pi * (R ** 2 - r ** 2)
    A2 = A1 - a * a
    V = (A1 + A2) * L / 2
    v, notlar = part_moments(m)
    assert v.V == pytest.approx(V, rel=1e-5)
    assert v.S[0] / v.V == pytest.approx(
        5.0 + (A1 * L / 4 + A2 * 3 * L / 4) / (A1 + A2), rel=1e-6)
    assert 'curved_profile_sampled' in notlar
    assert m.section.bounds == pytest.approx((5.0, r, 5.0 + L, R), abs=1e-3)

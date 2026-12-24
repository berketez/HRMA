"""B16: tam motorda besleme hatları, gimbal ve turbopompa (ek gruplar).

Ölçütler koddan önce yazıldı: ``docs/scofield/raw/OH/V310/cad-besleme-bagla/
OLCUTLER.md``. Bu dosya ``docs/`` kanıtını OKUMAZ. ``occ`` isteyen testler
build123d ister; bütün turbopompa birimi burada kurulmaz (dakikalar sürer),
ölçümü kanıt dizinindedir.
"""
import copy
import json
import math

import numpy as np
import pytest

from hrma.analysis import part_feed_lines as pfl
from hrma.export import assembly_feed as fe
from hrma.export import assembly_full as af
from hrma.export import assembly_model as am
from hrma.export.cad_solids import PART_NAME_PATTERN
from hrma.export.motor_assembly import canonical_json, geometry_signature
from hrma.export.true_curves import MAX_TURN_DEG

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
    return {t: af.size_full_motor(g, t, injector=i)
            for t, (g, i) in yanitlar.items()}


@pytest.fixture(scope='module')
def sivi(yanitlar, planlar):
    g = yanitlar['liquid'][0]
    once, plan0 = canonical_json(planlar['liquid']), copy.deepcopy(g)
    ek = fe.size_extra_groups(planlar['liquid'], g, 'liquid', GIRDI)
    assert canonical_json(planlar['liquid']) == once and g == plan0
    ek['eslesme'] = fe.extra_mates(ek, planlar['liquid']['parts'])
    return ek


@pytest.fixture(scope='module')
def hibrit(yanitlar, planlar):
    g = yanitlar['hybrid'][0]
    ek = fe.size_extra_groups(planlar['hybrid'], g, 'hybrid')
    ek['eslesme'] = fe.extra_mates(ek, planlar['hybrid']['parts'])
    return ek


def _cad_cekirdegi_var():
    try:
        import build123d  # noqa: F401
    except ImportError:
        return False
    return True


def _p(ek, pid):
    return next(p for p in ek['parts'] if p['id'] == pid)


# --- Ö6: kapalıyken bugünkü montaj -----------------------------------------
@pytest.mark.parametrize('tip', ('liquid', 'hybrid', 'solid'))
def test_ek_gruplar_kapaliyken_montaj_motorun_kendisidir(yanitlar, planlar,
                                                         tip):
    g, inj = yanitlar[tip]
    plan, m = af.build_full_assembly(g, tip, injector=inj)
    # 3.1.0 (8e8547670, SAYI): montaj hesabın planını gerçek kenarlarla çizer;
    # hesap yolu (kütle, uçuş) çokgenle kalır. Aradaki farkın yalnız kiriş
    # oku olduğu aşağıdaki testte bağımsız ölçülür.
    beklenen = af.draw_true_curves(planlar[tip])
    assert canonical_json(plan) == canonical_json(beklenen)
    assert 'extra_groups' not in plan and 'extra' not in m['mass']
    assert m['geometry_signature'] == geometry_signature(beklenen['parts'])
    assert all(int(p['group'][:2]) < 70 for p in plan['parts'])
    assert 'not_sequenced' not in m['sequence']


def _kiris_oku_mm(prof):
    """Çokgenin eğri sayılan köşelerinde en büyük kiriş oku [mm]: komşu iki
    kiriş ``d`` dönüyorsa çemberin oku (c/2) tan(d/4) (elle geometri)."""
    p = [tuple(q) for q in prof]
    p = p[:-1] if p[0] == p[-1] else p
    en = 0.0
    for a, b, c in zip(p[-1:] + p[:-1], p, p[1:] + p[:1]):
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        d = abs(math.atan2(u[0] * v[1] - u[1] * v[0],
                           u[0] * v[0] + u[1] * v[1]))
        if math.degrees(d) <= MAX_TURN_DEG:
            en = max(en, 0.5 * max(math.hypot(*u), math.hypot(*v))
                     * math.tan(d / 4.0))
    return en


@pytest.mark.parametrize('tip', ('liquid', 'hybrid', 'solid'))
def test_cizilen_kesit_hesaptan_kiris_oku_kadar_ayrilir(planlar, tip):
    """Çizilen motor ile tartılan motor aynı parçadır: ölçü, malzeme ve yer
    değişmez; iki kesit en çok örneklemenin kiriş oku kadar ayrılır."""
    cizim = af.draw_true_curves(planlar[tip])
    a = {p['id']: p for p in planlar[tip]['parts']}
    b = {p['id']: p for p in cizim['parts']}
    # Sıvıda kubbe flanşının kordonu yalnız çizimde eklenir.
    assert set(a) <= set(b) and set(b) - set(a) <= {'L12-dome-weld'}
    egri = [i for i in a if b[i]['geometry']['kind'] == 'revolve_curve'
            and a[i]['geometry']['kind'] == 'revolve']
    assert egri
    ma, mb = am.build_models(planlar[tip]), am.build_models(cizim)
    for i in egri:
        assert {k for k in a[i] if a[i][k] != b[i].get(k)} <= {
            'geometry', 'volume_mm3', 'volume_basis', 'face_tags',
            'cuts'}, i
        # Oluğa yalnız imalat ayrıntısı (dip yarıçapı) EKLENEBİLİR; hesaptan
        # gelen ölçüsü değişmez.
        for c0, c1 in zip(a[i].get('cuts') or (), b[i].get('cuts') or ()):
            assert {k: c1.get(k) for k in c0} == c0, i
        ok = _kiris_oku_mm(a[i]['geometry']['profile_rz_mm'])
        fark = ma[i].section.hausdorff_distance(mb[i].section)
        # 1 µm: montajın kendi kesit toleransı.
        assert fark <= 1.05 * ok + 1e-3, (i, fark, ok)
        assert b[i]['volume_mm3'] == pytest.approx(a[i]['volume_mm3'],
                                                   rel=1e-2), i


# --- Ö3: kimlik, ad, malzeme, ölçü kaynağı ---------------------------------
@pytest.mark.parametrize('hangi', ('sivi', 'hibrit'))
def test_her_ek_parca_kaynakli_ve_adli(request, hangi, planlar):
    ek = request.getfixturevalue(hangi)
    motor = {p['name'] for p in planlar[ek['motor_type']]['parts']}
    assert ek['parts']
    for p in ek['parts']:
        assert int(p['group'][:2]) >= 70, p['id']
        assert PART_NAME_PATTERN.match(p['name']), p['name']
        assert p['name'] not in motor
        assert p['material'].get('key') or p['material'].get('compound')
        assert p['dims'], p['id']
        for ad, d in p['dims'].items():
            assert math.isfinite(d['value']), (p['id'], ad)
            k = d['source']
            assert k['kind'] in ('solver', 'user', 'standard', 'assumed')
            assert any(k.get(a) for a in ('field', 'function', 'rule',
                                          'table')), (p['id'], ad)
    json.dumps([p for p in ek['parts']], allow_nan=False)
    # Parça listesi satırında ve ekranda da kaynaksız ölçü kalmaz.
    for p in ek['parts']:
        r = fe.dimension_rows(p)
        assert r and all(o['source'] for o in r), (p['id'], r)


def test_gruplar_ve_gimballi_motorda_l13_yerini_cerceveye_birakir(
        sivi, planlar):
    assert [g['group'] for g in sivi['groups']] == list(fe.EXTRA_GROUPS)
    assert 'L13' in {p['id'] for p in planlar['liquid']['parts']}
    plan = fe.attach_to_plan(planlar['liquid'], sivi)
    assert 'L13' not in {p['id'] for p in plan['parts']}
    assert {'id': 'L13', 'superseded_by': ['L34-foot']} in plan['superseded']


# --- Ö8, Ö9: çizilmeyen, nedeniyle ------------------------------------------
def test_cizilmeyenlerin_kodu_parca_listesinin_kodudur(sivi, hibrit):
    """README'nin Türkçe bölümü kodu bu tablodan okur; tanınmayan kod ham
    İngilizce sözcük olarak görünürdü."""
    from hrma.export.bom_export import REASON_TEXT_TR
    for ek in (sivi, hibrit):
        assert ek['not_modelled']
        for n in ek['not_modelled']:
            assert n['reason_code'] in REASON_TEXT_TR, n
            assert n['reason'] and n['name'] and n['id']


def test_katisi_kurulamayan_pompa_duser_montaj_surer(yanitlar, planlar,
                                                     monkeypatch):
    """OCC'nin çarkı kuramadığı motorda (uzay motoru örneği, yakıt pompası)
    montaj düşmez: pompa nedeniyle eksik listesine geçer, vidası da gider."""
    from hrma.export import cad_turbopump as ctp
    g = yanitlar['liquid'][0]
    ek = fe.size_extra_groups(planlar['liquid'], g, 'liquid', GIRDI)
    plan = fe.attach_to_plan(planlar['liquid'], ek)

    def kur(unit, progress=None):
        raise ctp.TurboCadError('boolean_result_invalid', 'bozuk')
    monkeypatch.setattr(ctp, 'build_unit_solids', kur)
    if _cad_cekirdegi_var():
        assert fe.build_extra_solids(ek, stages=('pumps',)) == {}
    else:
        # CI'ın ana dilimlerinde build123d yoktur: kurucu daha başlamadan adıyla
        # durur ve HİÇBİR pompayı 'katısı kurulamadı' diye düşürmez. Düşürme
        # kuralının kendisi çekirdek istemez, aynı hatayla doğrudan sınanır.
        once = canonical_json(ek['parts'])
        with pytest.raises(ModuleNotFoundError, match='build123d'):
            fe.build_extra_solids(ek, stages=('pumps',))
        assert canonical_json(ek['parts']) == once and set(
            ek['pumps']) == {'ox', 'fuel'}
        for s in ('ox', 'fuel'):
            fe._drop_pump(ek, s, ctp.TurboCadError('boolean_result_invalid',
                                                   'bozuk'))
    kalan = {p['id'] for p in ek['parts']}
    assert not ek['pumps'] and 'L29-ox-pump-flange' in kalan
    assert not [i for i in kalan if i[:2] in ('TO', 'TF') or '-pump-' in i
                and i.startswith('L28') or i in ('L27-ox-pump',
                                                 'L27-fuel-pump')]
    assert kalan == {p['id'] for q in plan['extra_groups']
                     for p in q['parts']}
    for i in ('TO00', 'TF00'):
        n = [k for k in plan['not_modelled'] if k['id'] == i]
        assert len(n) == 1 and 'bozuk' in n[0]['reason']
        assert n[0]['reason_code'] == 'calc_status_not_sized'


def test_yerlesimi_kurulamayan_pompa_nedeniyle_eksik_kalir(yanitlar,
                                                           planlar):
    """Devri okunamayan pompa: öteki pompa da ortak dağıtıcıya kalır."""
    g = copy.deepcopy(yanitlar['liquid'][0])
    g['feed_system']['turbopump']['oxidizer_pump']['impeller_diameter'] = None
    ek = fe.size_extra_groups(planlar['liquid'], g, 'liquid', GIRDI)
    n = {k['id']: k for k in ek['not_modelled']}
    assert 'feed_system.turbopump.oxidizer_pump.impeller_diameter' in n[
        'TO00']['fields_looked_for']
    assert n['TF00']['reason_code'] == 'calc_status_not_sized'
    assert not ek['pumps']


def test_basinc_beslemelide_pompa_cizilmez(yanitlar, planlar):
    g = copy.deepcopy(yanitlar['liquid'][0])
    g['turbopump_system']['turbopumps_required'] = False
    ek = fe.size_extra_groups(planlar['liquid'], g, 'liquid', GIRDI)
    assert not ek['pumps'] and not any(
        p['geometry']['kind'] == 'turbo_csg' for p in ek['parts'])
    neden = {n['id']: n for n in ek['not_modelled']}
    for k in ('TO00', 'TF00'):
        assert neden[k]['reason_code'] == 'not_applicable'
        assert 'pressure fed' in neden[k]['reason']
    # Hatlar basınçlı beslemede de durur, dağıtıcı durmaz.
    assert any(p['id'].startswith('L20-') for p in ek['parts'])
    assert not any(p['id'].startswith('L29-') for p in ek['parts'])


def test_girdisiz_sivida_hicbir_ek_parca_uydurulmaz(yanitlar, planlar):
    ek = fe.size_extra_groups(planlar['liquid'], yanitlar['liquid'][0],
                              'liquid', None)
    assert ek['parts'] == [] and ek['supersedes'] == []
    n = {k['id']: k for k in ek['not_modelled']}
    assert 'gimbal_range' in n['L20']['fields_looked_for']
    assert 'line_load_factor_g' in n['L20']['fields_looked_for']
    assert 'gimbal_actuator_arm_mm' in n['L30']['fields_looked_for']
    assert 'line_load_factor_g' in n['TO00']['fields_looked_for']


def test_korugun_tasimadigi_acida_sinir_ve_nedeni_yazilir(yanitlar,
                                                          planlar):
    """Formun ±8°'si 129 barlık hatta körüksüzdür: hangi açıya kadar olduğu
    yazılır ve o açıda hat gerçekten kurulur, bir adım üstünde kurulmaz."""
    g = yanitlar['liquid'][0]
    ek = fe.size_extra_groups(planlar['liquid'], g, 'liquid',
                              dict(GIRDI, gimbal_range=8.0))
    assert ek['parts'] == []
    n = next(k for k in ek['not_modelled'] if k['id'] == 'L20')
    s = ek['checks']['gimbal_angle_limit']['largest_angle_deg']
    assert n['fields_looked_for'] == ['gimbal_range']
    assert f'up to {s:.1f} deg' in n['reason'] and '8 deg' in n['reason']
    durum = [[pfl.design_line(g, y, angle_deg=a)['status'] for y in (
        'ox', 'fuel')] for a in (s, s + 0.1)]
    assert durum[0] == ['computed'] * 2 and durum[1] != durum[0]


def test_kati_ve_hibritte_araca_baglanti_nedeniyle_eksik(yanitlar, planlar,
                                                         hibrit):
    ek = fe.size_extra_groups(planlar['solid'], yanitlar['solid'][0],
                              'solid')
    assert ek['parts'] == []
    for k, pid in ((ek, 'S30'), (hibrit, 'H30')):
        n = next(q for q in k['not_modelled'] if q['id'] == pid)
        assert n['reason_code'] == 'calc_not_available' and n['reason']


def test_hibrit_hatti_girisi_olmayan_motorda_cizilmez(yanitlar, planlar):
    from hrma.export.cad_feed_system import size_hybrid_line
    plan = dict(planlar['hybrid'], parts=[
        p for p in planlar['hybrid']['parts'] if p['id'] != 'H05'])
    r = size_hybrid_line(plan, yanitlar['hybrid'][0])
    assert r['parts'] == []
    assert [n['id'] for n in r['not_modelled']] == ['H20', 'H22']


# --- Hibrit hattı -----------------------------------------------------------
def test_hibrit_hatti_girisin_capinda_ve_agzinda_biter(hibrit, planlar,
                                                       yanitlar):
    h05 = next(p for p in planlar['hybrid']['parts'] if p['id'] == 'H05')
    on = min(q[0] for q in h05['geometry']['profile_rz_mm'])
    ic = min(q[1] for q in h05['geometry']['profile_rz_mm'] if q[0] == on)
    boru = [p for p in hibrit['parts'] if p['geometry']['kind']
            == 'sweep_pipe']
    uc = max(boru, key=lambda p: p['geometry']['s1_mm'])['geometry']
    son = np.array(uc['route']['segments'][-1]['end_m']) * 1e3
    assert np.allclose(son, [on, 0, 0], atol=1e-6)
    assert uc['inner_diameter_mm'] == pytest.approx(2 * ic, rel=1e-12)
    c = hibrit['checks']['oxidizer_line']
    ln = hibrit['feed']['lines']['ox']
    # Debi = yoğunluk x hız x alan; tepe basınç Joukowsky'yi içerir.
    assert ln['inputs']['density'] * c['velocity_m_s'] * math.pi / 4 * (
        ln['bore_mm'] / 1e3) ** 2 == pytest.approx(
            yanitlar['hybrid'][0]['mdot_ox'], rel=1e-9)
    assert c['design_pressure_bar'] > c['working_pressure_bar']
    assert hibrit['checks']['safety']['ok']
    assert {'H22-ox-1-body', 'H22-ox-1-ball', 'H21-ox-1-interface'} <= {
        p['id'] for p in hibrit['parts']}


# --- Ö13: pompa ⟷ hat ---------------------------------------------------------
def _birim_uc(ek, s):
    """Pompa çıkışının motor eksenlerindeki yeri (yalnız yerleşimden)."""
    d = fe.pump_discharge(ek['pumps'][s]['unit'])
    y = ek['placements'][s]
    return y['R'] @ d['point_mm'] + y['t'], y['R'] @ [0, 0, 1.0], d


def test_pompa_cikisi_flansla_cakisik_ve_eksenli(sivi):
    for s in ('ox', 'fuel'):
        P, e, d = _birim_uc(sivi, s)
        f = _p(sivi, f'L29-{s}-pump-flange')
        k = f['geometry']['frames'][0]
        assert np.linalg.norm(P - k['origin_mm']) <= 1e-6
        assert np.allclose(np.array(k['s_dir']) + e, 0.0, atol=1e-9)
        # Cıvata deliği pompanınkiyle aynı dairede ve açıda.
        delik = [o for o in f['geometry']['ops'] if o['op'] == 'cut'
                 and o['shape'] == 'cylinder']
        assert len(delik) == d['count']
        yer = {tuple(np.round(pfl.to_global(k, [0, *o['p0'][1:]]), 6) + 0.0)
               for o in delik}
        R = sivi['placements'][s]['R']
        bek = {tuple(np.round(P + d['ring_r_mm'] * (
            math.cos(a) * R[:, 0] + math.sin(a) * R[:, 1]), 6) + 0.0)
            for a in (2 * math.pi * (i + 0.5) / d['count']
                      for i in range(d['count']))}
        assert yer == bek


def test_iki_kol_tek_pompadan_kesintisiz_beslenir(sivi):
    """Pompa flanşından her hattın ara yüzüne uç uca kaynak zinciri."""
    es = {}
    for e in sivi['eslesme']:
        if e['kind'] in ('butt_weld', 'bolted_face'):
            es.setdefault(e['a'], set()).add(e['b'])
            es.setdefault(e['b'], set()).add(e['a'])
    for s in ('ox', 'fuel'):
        gor, sira = {f'L29-{s}-pump-flange'}, [f'L29-{s}-pump-flange']
        while sira:
            for b in es.get(sira.pop(), ()):
                if b not in gor and not b.startswith('T'):
                    gor.add(b)
                    sira.append(b)
        for i in (1, 2):
            assert f'L21-{s}-{i}-interface' in gor
        diger = 'fuel' if s == 'ox' else 'ox'
        assert not any(f'-{diger}-' in g for g in gor)


def test_pompa_vidasi_dislide_biter_govdeye_girmez(sivi):
    """Vida, karşı flanş + pul + pompa flanşı boyundadır: ucu flanşın arka
    yüzünden taşmaz (arkada salyangoz gövdesi 0,3 mm uzaktadır)."""
    from hrma.data import fastener_tables as ft
    for s in ('ox', 'fuel'):
        d = fe.pump_discharge(sivi['pumps'][s]['unit'])
        t = _p(sivi, f'L29-{s}-pump-flange')['dims']['thickness_mm']['value']
        b = _p(sivi, f'L28-{s}-pump-bolts')
        L = b['dims']['length_mm']['value']
        assert L in ft.BOLT_LENGTH_SERIES_MM
        assert L == pytest.approx(t + ft.PLAIN_WASHER[d['size']]['h']
                                  + d['thickness_mm'], abs=1e-9)
        govde = [q for q in sivi['pumps'][s]['unit']['parts']
                 if 'volute_housing' in q['name']][-1]
        disli = [q for q in govde['geometry']['steps'] if q['op'] == 'cut'
                 and q['shape'] == 'cylinder' and q['radius_mm']
                 == float(d['size'][1:]) / 2.0]
        assert len(disli) == d['count']
        assert _p(sivi, f'L29-{s}-pump-flange')['safety'][
            'bolt_thread_strip_SF'] >= sivi['feed']['lines'][s]['sf']


def test_t_parcasi_alan_yenilemesi_ve_eti(sivi):
    for s in ('ox', 'fuel'):
        t = _p(sivi, f'L29-{s}-tee')
        ln = sivi['feed']['lines'][s]
        T = t['dims']['wall_mm']['value']
        d = t['dims']['branch_bore_mm']['value']
        # Bağımsız yeniden hesap (B31.3 304.3.3; β = 90°, pul yok).
        th = ln['wall_mm']
        tb = fe.size_pipe_wall(
            inner_diameter_m=d / 1e3, material=ln['material'],
            design_pressure_bar=ln['wall']['design_pressure_bar'],
            temperature_K=ln['inputs']['temperature_k'])[
                'wall_thickness_selected_mm']
        d2 = max(d, 2 * T + d / 2)
        A = (2 * d2 - d) * (T - th) + 2 * 2.5 * T * (T - tb)
        assert A >= th * d * (1 - 1e-12)
        assert t['safety']['area_replacement_ratio'] == pytest.approx(
            A / (th * d), rel=1e-9)


def test_pompa_yerlesimi_dik_donme_ve_paralel_miller(sivi):
    R = {s: sivi['placements'][s]['R'] for s in ('ox', 'fuel')}
    for q in R.values():
        assert np.allclose(q @ q.T, np.eye(3), atol=1e-12)
        assert np.linalg.det(q) == pytest.approx(1.0, abs=1e-12)
    assert abs(R['ox'][:, 0] @ R['fuel'][:, 0]) == pytest.approx(
        1.0, abs=1e-12)
    kutu = {s: fe._placed_boxes(fe.unit_boxes(sivi['pumps'][s]['unit']),
                                R[s], sivi['placements'][s]['t'])
            for s in R}
    assert fe._clear(kutu['ox'], kutu['fuel'])


def test_ayiran_eksen_bilinen_kutularda():
    a = fe._box([0, 0, 0], [2, 2, 2])
    u = math.sqrt(0.5)
    don = np.array([[u, -u, 0], [u, u, 0], [0, 0, 1.0]])
    # 45° dönmüş birim küp köşesi x = c − √2/2·... : c = 1 + 1 + √2 + pay.
    for c, bek in ((2.0 + math.sqrt(2) / 2 + 0.11 - 1.0, True),
                   (2.0 + math.sqrt(2) / 2 + 0.09 - 1.0, False)):
        b = fe._box([-0.5, -0.5, 0], [0.5, 0.5, 1], don,
                    np.array([c + 1.0, 1.0, 0.5]))
        assert fe._clear([a], [b], 0.1) is bek
        assert fe._clear([b], [a], 0.1) is bek


# --- Ö10: eşleşme ve sıra -----------------------------------------------------
def test_her_civata_takimi_iki_parcayi_sikar(sivi, hibrit):
    for ek in (sivi, hibrit):
        t = fe._fastener_sets(ek, ek['eslesme'])
        assert t
        for ad, k in t.items():
            assert len(k['joins']) == 2, ad
            # Pompa çıkışında delik dişlidir: somun ve arka pul yoktur.
            assert set(k['parts']) == {'bolts', 'washers-head'} | (
                set() if ad.endswith('-pump') else {'nuts', 'washers-nut'}), ad


def test_sira_her_parcayi_bir_kez_yazar(sivi, hibrit, planlar):
    for ek in (sivi, hibrit):
        motor = planlar[ek['motor_type']]['parts']
        q = fe.extra_sequence(ek, ek['eslesme'], motor, 11)
        adim = [h['part'] for s in q['steps'] for h in s['moves']]
        acik = [n['part'] for n in q['not_sequenced']]
        assert sorted(adim + acik) == sorted(p['id'] for p in ek['parts'])
        assert [s['step'] for s in q['steps']] == list(
            range(11, 11 + len(q['steps'])))
        assert all(n['code'] == 'order_not_defined' and n['reason']
                   for n in q['not_sequenced'])
        # Hareket uydurulmaz: yol hesaplanmadı, parça yerinde belirir.
        assert all(s['appears'] and not s['path_checked'] and all(
            h['from_mm'] == h['to_mm'] for h in s['moves'])
            for s in q['steps'])
        # Cıvata, sıktığı iki parçadan sonra; conta cıvatadan önce.
        yer = {h['part']: s['step'] for s in q['steps'] for h in s['moves']}
        for t in fe._fastener_sets(ek, ek['eslesme']).values():
            b = yer.get(t['parts']['bolts']['id'])
            if b is None:
                continue
            assert all(yer.get(j, 0) < b for j in t['joins'])
            if t['seal'] and t['seal']['id'] in yer:
                assert yer[t['seal']['id']] < b


def test_pompa_butun_takilir_ic_sirasi_tanimsizdir(sivi, planlar):
    """Pompanın kendi parçaları arasında kayıt yoktur: adım bunu söyler,
    birim adlarıyla listelenir; pompa flanşının vidası pompadan sonradır."""
    q = fe.extra_sequence(sivi, sivi['eslesme'],
                          planlar['liquid']['parts'], 1)
    yer = {h['part']: s for s in q['steps'] for h in s['moves']}
    bek = {}
    for p in sivi['parts']:
        if p['geometry']['kind'] == 'turbo_csg':
            bek.setdefault(p['group'], set()).add(p['id'])
    assert {u['group']: set(u['parts']) for u in q['units_without_order']} \
        == bek
    for u in q['units_without_order']:
        a = yer[u['parts'][0]]
        assert a['order_not_defined'] and a['step'] == u['step']
        assert {h['part'] for h in a['moves']} == set(u['parts'])
        s = 'ox' if u['group'].endswith('ox') else 'fuel'
        v = yer[f'L28-{s}-pump-bolts']
        assert yer[f'L27-{s}-pump']['step'] < a['step'] < v['step']
        assert v['fastening']['count'] == 6
    assert not any(s.get('order_not_defined') for s in q['steps']
                   if s['extra_group'] not in bek)
    assert all(n['reason_key'] == 'no_mate' for n in q['not_sequenced'])


def test_eslesen_yuzler_ayni_yerde_ters_yonde(sivi):
    es = sivi['eslesme']
    assert len({e['id'] for e in es}) == len(es)
    var = {p['id'] for p in sivi['parts']}
    assert all(e['a'] in var or e['b'] in var for e in es)
    # Filtre çifti cıvatalıdır, kaynak sayılmaz.
    tur = {tuple(sorted((e['a'], e['b']))): e['kind'] for e in es}
    assert tur['L23-ox-1-housing', 'L23-ox-1-inlet'] == 'bolted_face'
    assert tur['L21-ox-1-interface', 'L29-ox-1-flange'] == 'bolted_face'


# --- OCC: dağıtıcı, hibrit hattı, STEP ve GLB ---------------------------------
@pytest.fixture(scope='module')
def occ():
    pytest.importorskip('build123d')


def _alt(ek, sec):
    """Seçilen parçalarla sınırlı ek grup (kayıtlar kopya)."""
    return dict(ek, parts=[copy.deepcopy(p) for p in ek['parts']
                           if sec(p)], pumps={}, placements={})


@pytest.fixture(scope='module')
def dagitici(occ, sivi):
    ek = _alt(sivi, lambda p: p['id'].startswith('L29-') or (
        p['id'].startswith(('L27-', 'L28-')) and '-pump' in p['id'])
        or p['id'].startswith('L28-ox-1-interface')
        or p['id'] in ('L21-ox-1-interface', 'L27-ox-1-interface'))
    return ek, fe.build_extra_solids(ek)


@pytest.fixture(scope='module')
def hibrit_kati(occ, hibrit):
    ek = _alt(hibrit, lambda p: True)
    return ek, fe.build_extra_solids(ek)


@pytest.mark.parametrize('hangi', ('dagitici', 'hibrit_kati'))
def test_katilar_gecerli_cakismasiz_ve_kutleli(request, hangi):
    ek, K = request.getfixturevalue(hangi)
    assert {p['id'] for p in ek['parts']} == set(K)
    q = fe.extra_interference(dict(ek, pump_solids={}), K, {})
    assert q['ok'] and q['pairs'] == [] and q['pairs_checked'] > 50
    m = fe.extra_mass(ek, K)
    for p in ek['parts']:
        k = m['parts'][p['id']]
        assert k['volume_mm3'] > 0.0
        assert (k['mass_kg'] is None) == (p['class'] == 'seal' and not
                                          p['material'].get('key'))
    assert m['mass_kg'] == pytest.approx(sum(
        k['mass_kg'] or 0.0 for k in m['parts'].values()), rel=1e-12)
    satir = fe.extra_bom_rows(ek, m, 7)
    assert [s['item'] for s in satir] == list(range(7, 7 + len(satir)))
    assert sum(s['quantity'] for s in satir) == sum(map(len, K.values()))
    assert all(s['dimensions'] and all(d['source'] or d['tag'] for d in
                                       s['dimensions']) for s in satir)


def test_kaydirilmis_boru_cakisma_verir(dagitici):
    """Denetimin kendisi: T, koluna doğru 0,3 mm kayınca iç içe geçer.

    T'nin kolları x'e dik düzlemdedir. Eski test T'yi x boyunca kaydırıyordu;
    örnek motorun bugünkü hattında o yön birleşme yüzüne paraleldir ve hiçbir
    parçaya girmez. Kayma artık kolun kendi doğrultusunda.
    Elle: iç içe geçen hacim, boru kesiti x kaymadır."""
    from hrma.export.cad_feed_system import _transform
    ek, K = dagitici
    tee, kol = K['L29-ox-tee'][0], K['L29-ox-arm-1'][0]
    d = _p(ek, 'L29-ox-arm-1')['geometry']
    kesit = math.pi / 4.0 * (d['outer_diameter_mm'] ** 2
                             - d['inner_diameter_mm'] ** 2)
    # Kolun yönü y-z düzleminde eğiktir: iki eksendeki hacimlerin bileşkesi.
    hacim = []
    for yon in ([0.0, -0.3, 0.0], [0.0, 0.0, 0.3]):
        boz = dict(K, **{'L29-ox-tee': [_transform(tee, np.eye(3), yon)]})
        q = fe.extra_interference(dict(ek, pump_solids={}), boz, {})
        assert not q['ok']
        hacim.append(next(c['volume_mm3'] for c in q['pairs'] if {
            c['a'], c['b']} == {'L29-ox-tee', 'L29-ox-arm-1'}))
    # %5: yüz boyunca kayan 0,3 mm'lik hilal toplamdan düşer (en çok
    # iç çap x kayma, kesitin %8'i, o da yalnız küçük bileşende).
    assert math.hypot(*hacim) == pytest.approx(kesit * 0.3, rel=0.05)
    assert tee.distance(kol) < 1e-6         # kaymadan önce yüz yüze


def test_hibritte_step_ve_glb_ayni_agaci_tasir(hibrit_kati, tmp_path):
    from hrma.export.assembly_model import ModelSet
    from hrma.export.assembly_solids import (read_step_leaves,
                                             write_assembly_step)
    from hrma.export.glb_export import (read_glb, tessellate_assembly,
                                        write_glb)
    ek, K = hibrit_kati
    m = ModelSet(fe.extra_models(ek, K))
    d = write_assembly_step(m, K, str(tmp_path / 'a.step'), 'hybrid', 'x' * 8)
    assert d['ok'] and d['solids_read'] == sum(map(len, K.values()))
    ag, r = tessellate_assembly(m, K)
    write_glb(m, ag, r, tmp_path / 'a.glb', 'hybrid', 'x' * 8, 'y' * 8)
    step = {o['name']: o['path'][-1] for o in read_step_leaves(
        str(tmp_path / 'a.step'))}
    belge, dugum = read_glb(tmp_path / 'a.glb')
    assert sorted(step) == sorted(n['name'] for n in dugum)
    assert set(step.values()) == {g['group'] for g in ek['groups']}


# --- Ö11, Ö12: iş, aşama, imalat reddi -----------------------------------------
@pytest.fixture
def istemci(tmp_path, monkeypatch, occ):
    monkeypatch.setenv('HRMA_PROJECTS_DIR', str(tmp_path / 'projeler'))
    monkeypatch.setenv('BROWSER', 'echo')
    from hrma.app import app
    return app.test_client()


class _Is:
    """Koşmuş işin yerine geçer (süreç açılmaz)."""
    state = 'done'

    def __init__(self, *a, **k):
        self.arg = (a, k)

    def result(self):
        return {'interferences': 0}

    def progress(self):
        return None

    def report(self):
        return {'elapsed_s': 1.0, 'peak_memory_bytes': None, 'message': None}


def _sahne(d, asama, imza):
    from hrma import api_cad
    (d / api_cad.scene_file(api_cad.SCENE_GLB_NAME, asama)).write_bytes(
        b'glTF' + imza.encode())
    (d / api_cad.scene_file(api_cad.SCENE_JSON_NAME, asama)).write_text(
        json.dumps({'plan_signature': 'p', 'geometry_signature': imza,
                    'solid_count': 10 * asama, 'glb': {}, 'stages': 3}))


def test_asamali_ekran_modeli(istemci, tmp_path, monkeypatch):
    from hrma import api_cad
    is_ = _Is()
    is_.state = 'running'
    monkeypatch.setitem(api_cad._isler, 'a', api_cad._AssemblyJob(
        is_, str(tmp_path), 'AD', 'liquid'))
    yol = '/api/cad/assembly/a'
    assert istemci.get(yol).get_json()['scene'] == {'ready': False}
    for n in (1, 2, 3):
        _sahne(tmp_path, n, f'imza{n}')
        s = istemci.get(yol).get_json()['scene']
        assert (s['stage'], s['stages'], s['solids'],
                s['geometry_signature']) == (n, 3, 10 * n, f'imza{n}')
        r = istemci.get(yol + '/model.glb')
        assert r.data == b'glTF' + f'imza{n}'.encode()
        assert r.headers['X-HRMA-Scene-Stage'] == str(n)
        r.close()
    r = istemci.get(yol + '/model.glb?stage=1')
    assert r.data.endswith(b'imza1')
    r.close()
    for bozuk in ('4', '0', 'x'):
        assert istemci.get(yol + f'/scene?stage={bozuk}').status_code == 409


def test_imalat_reddinde_ekran_modeli_var_step_yok(istemci, tmp_path,
                                                   monkeypatch, yanitlar):
    from hrma import api_cad, app as uygulama
    from hrma.utils import job_process
    from tests.test_example_projects import HEADERS
    g = yanitlar['solid'][0]
    with uygulama.app.app_context():
        govde = uygulama.jsonify({'status': 'manufacturing_rejected',
                                  'message': 'SF 0.83 < 1'}), 422
    monkeypatch.setattr(uygulama, '_reject_manufacturing_safety',
                        lambda md, urun: govde)
    monkeypatch.setattr(job_process, 'ProcessJob', _Is)
    monkeypatch.setattr(api_cad, '_isler', {})
    r = istemci.post('/api/cad/assembly', headers=HEADERS, json={
        'motor_data': g, 'motor_type': 'solid'})
    assert r.status_code == 202, r.get_data(as_text=True)[:300]
    d = r.get_json()
    assert d['manufacturing_refusal']['message'] == 'SF 0.83 < 1'
    assert not d['downloadable']
    k = api_cad._isler[d['job_id']]
    with open(k.folder + '/girdi.json') as f:
        assert json.load(f)['write_step'] is False
    from pathlib import Path
    _sahne(Path(k.folder), 1, 'imza')
    yol = f"/api/cad/assembly/{d['job_id']}"
    m = istemci.get(yol + '/model.glb')
    assert m.status_code == 200
    m.close()
    i = istemci.get(yol + '/download')
    assert i.status_code == 422
    assert i.get_json()['message'] == 'SF 0.83 < 1'


def test_imalat_kapisi_gecen_motorda_ret_alani_bostur(istemci, monkeypatch,
                                                      yanitlar):
    from hrma import api_cad
    from hrma.utils import job_process
    from tests.test_example_projects import HEADERS
    monkeypatch.setattr(job_process, 'ProcessJob', _Is)
    monkeypatch.setattr(api_cad, '_isler', {})
    d = istemci.post('/api/cad/assembly', headers=HEADERS, json={
        'motor_data': yanitlar['solid'][0], 'motor_type': 'solid',
        'extra_groups': False}).get_json()
    assert d['manufacturing_refusal'] is None and d['downloadable']
    with open(api_cad._isler[d['job_id']].folder + '/girdi.json') as f:
        k = json.load(f)
    assert k['write_step'] is True and k['extra_groups'] is False
    r = istemci.post('/api/cad/assembly', headers=HEADERS, json={
        'motor_data': yanitlar['solid'][0], 'motor_type': 'solid',
        'extra_groups': 'evet'})
    assert r.status_code == 422


# --- Ceket ofseti: boğazda istasyon aralığı değişince de doğru ---------------
def _bogaz_yayi(R, kaba=10.0, ince=2.0, r_t=33.0):
    """Boğaz yayı: girişte ``kaba``°, çıkışta ``ince``° adımlı istasyonlar
    (gerçek kontur da böyledir: sıvı örnekte aralık 2,2 → 0,47 mm)."""
    aci = np.radians(np.concatenate([np.arange(-40.0, 0.0, kaba),
                                     np.arange(0.0, 26.0, ince)]))
    return [(R * math.sin(a), r_t + R * (1.0 - math.cos(a))) for a in aci]


def test_ceket_ofseti_es_merkezli_yaydir_ve_yalniz_gercekte_katlanir():
    """Yarıçapı R olan yayın d dışındaki eğrisi R − d yarıçaplı aynı merkezli
    yaydır (kapalı biçim); ancak d > R olunca katlanır. 3.1.0'da sıvı örneğin
    dış kabuğu 3,2 mm olunca (a22b4fe8f) ofset 6,2 mm'de, R = 12,7 mm iken,
    'katlanıyor' diye reddediliyordu: yakıt girişi, ceket manifoldu, bütün
    besleme hatları ve turbopompa tam motordan düşüyordu."""
    from hrma.analysis import part_cooling_jacket as pc
    R, r_t = 12.7, 33.0
    for d in (3.0, 6.2, 9.0):
        yay = _bogaz_yayi(R)
        # Dönen eğri istasyonlar arası doğrudur: en kaba adımın (10°) kiriş
        # yüksekliği kadar içeride kalabilir, fazlası normalin hatasıdır.
        kiris = (R - d) * (1.0 - math.cos(math.radians(5.0)))
        for (x, r), (xk, _rk) in zip(pc.normal_offset(yay, d), yay):
            assert x == xk
            if abs(x) < 0.45 * (R - d):       # yayın kendi açıklığı içinde
                tam = r_t + R - math.sqrt((R - d) ** 2 - x * x)
                assert r == pytest.approx(tam, abs=1.01 * kiris), (
                    d, x)
    with pytest.raises(pc.Missing, match='folds onto itself'):
        pc.normal_offset(_bogaz_yayi(R), 1.1 * R)


def test_kalin_dis_kabukta_da_yakit_girisi_ve_manifold_var(planlar):
    kimlik = {p['id'] for p in planlar['liquid']['parts']}
    assert {'L08', 'L04-fuel-1'} <= kimlik
    assert not [n for n in planlar['liquid']['not_modelled']
                if n['id'] in ('L08', 'L04-fuel')]

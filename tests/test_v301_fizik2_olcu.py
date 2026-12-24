"""V301/FİZİK-2 kalem 6 (KABUL 13-14) — CAD ⟷ yanıt ⟷ uçuş aracı ölçüleri tek kaynak.

ÖLÇÜLEN KUSUR (docs/scofield/raw/OH/V301/fizik-2/k6_olcu_once.json, KABUL
K3 yardımcılarıyla STEP/STL): katı lüle arka ucu 547,646 ⟷ yayımlanan boy
547,183 mm, kapaklı boy (557,088) yayımlanmıyordu; uçuş aracı çapı lüle
çıkışının İÇ çapından ya da kasadan: katı 89 ⟷ çizilen 91, sıvı 189,555 ⟷
200,555, hibrit 93,797 ⟷ 127,91 mm. Sonra (k6_olcu_sonra.json): boylar STEP
ile aynı (CAD-2'nin tek tanımı), araç zarfı çizilen dış zarf, araç boyu
kapaklı toplam.
"""
import contextlib
import copy
import io
import math

import numpy as np
import pytest

from hrma.analysis import flight_vehicle as FV
from hrma.engines.nozzle_design import sample_nozzle_inner_contour
from hrma.export import cad_jacket as CJ
from hrma.export import cad_visualization as CV
from hrma.export.motor_geometry import normalise_export_geometry
from tests.support import kabul

H = {'Host': '127.0.0.1:8080'}
UC = {'solid': '/calculate_solid', 'liquid': '/calculate_liquid',
      'hybrid': '/calculate'}


def _sessiz(fn, *a, **k):
    t = io.StringIO()
    with contextlib.redirect_stdout(t), contextlib.redirect_stderr(t):
        return fn(*a, **k)


@pytest.fixture(scope='module')
def client():
    from hrma.app import app
    app.config['TESTING'] = True
    with app.test_client() as c:
        yield c


@pytest.fixture(scope='module')
def sonuclar(client):
    out = {}
    for mt, uc in UC.items():
        r = _sessiz(client.post, uc, json=kabul.sayfa_yuku(mt), headers=H)
        assert r.status_code == 200, (mt, r.status_code)
        out[mt] = r.get_json()
    return out


def _motor(mt, s):
    return s['motor'] if mt == 'hybrid' else s


def _lule_profili(motor):
    md, _ = normalise_export_geometry(copy.deepcopy(motor))
    return CV.nozzle_wall_profile(md, unit='mm', require_solved_length=True)


def _cizilen_lule_dis_cap_mm(motor):
    """Çizilen lülenin en büyük dış çapı.

    E8 (23 Ara), SAYI 12 (f0985d92f): kanallı ceketli motorda tam montaj
    ceketi gaz yüzüne DİK kalınlıkla çizer; çap CAD'in ceket profilinden
    (``cad_jacket.regen_wall_profiles``, STEP bu eğriyi döndürür) okunur."""
    prof = _lule_profili(motor)
    en_buyuk = max(r for _z, r in prof['outer'])
    try:
        olcu = CJ.read_regen_wall(motor)
    except CJ.RegenGeometryError:
        return 2.0 * en_buyuk                 # kanallı ceket çizilmiyor
    gaz = [[float(z), float(r)] for z, r in prof['inner']]
    ceket = CJ.regen_wall_profiles(gaz[0][0], gaz, olcu)['jacket']
    return 2.0 * max(en_buyuk, max(
        float(p[1]) for kenar in ceket for p in kenar['points']))


def _cikista_dik_ceket_capi_mm(motor):
    """Bağımsız: çıkışta cidara dik t, çıkış düzleminde t/cos θ olur.

    θ gaz konturunun çıkış eğimidir (son üç noktanın ikinci mertebe tek
    yanlı farkı); t = sıcak cidar + kanal derinliği + dış kabuk. Dış kabuk
    silindirdeki etini çıkışa taşımaz (karar K13, a7c714a34): nozul odadan
    genişken 3:1 koniklikle yayımlanan en küçük etine iner."""
    ic = _lule_profili(motor)['inner']
    kabuk = next(k for k in motor['structural_analysis']['chamber_structure'][
        'wall_layers'] if k['role'] == 'closeout')
    assert kabuk['thickness_rule'] == 'local_radius'
    en_ince = kabuk['minimum_thickness_mm']
    r_oda = ic[0][1]
    genis = [z for z, r in ic if r > r_oda]
    # Konik bölüm çıkıştan önce biter: 3 × (kalın − ince) boy yeter.
    assert genis[-1] - genis[0] > 3.0 * (kabuk['thickness_mm'] - en_ince)
    cidar = CJ.read_regen_wall(motor)
    t = cidar['hot_wall'][0] + cidar['channel_depth'][0] + en_ince
    ic = ic[-3:]
    e1 = (ic[1][1] - ic[0][1]) / (ic[1][0] - ic[0][0])
    e2 = (ic[2][1] - ic[1][1]) / (ic[2][0] - ic[1][0])
    egim = e2 + 0.5 * (e2 - e1)
    return 2.0 * (ic[2][1] + t * math.hypot(1.0, egim))


def _arac(client, mt, s):
    r = _sessiz(client.post, '/api/flight-vehicle', json={
        'motor_type': mt, 'source': 'results', 'results': s}, headers=H)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    j = r.get_json()
    return j.get('vehicle') or j


def test_kati_boy_cizilen_lule_ve_kapak(sonuclar):
    s = sonuclar['solid']
    kd = s['design_summary']['key_dimensions']
    md, _ = normalise_export_geometry(copy.deepcopy(s))
    _pts, meta = sample_nozzle_inner_contour(md)
    # Karar K5 (3.1.0): örnek katıda çizilen kapak bombelidir; motora kattığı
    # boy kalınlığı değil iç derinliği (2:1 elips, D/4) + kalınlığıdır.
    cap = CV._front_cap_design(md)
    assert cap['type'] == 'dished'
    kapak = md['chamber_diameter'] * 1000.0 / 4.0 + cap['thickness_mm']
    assert kd['nozzle_drawn_length_mm'] == pytest.approx(meta['z_exit'],
                                                         rel=1e-12)
    assert kd['total_length_mm'] == pytest.approx(
        kd['motor_length_mm'] + meta['z_exit'], rel=1e-12)
    assert kd['forward_closure_length_mm'] == pytest.approx(kapak, rel=1e-12)
    assert kd['total_length_with_closure_mm'] == pytest.approx(
        kd['total_length_mm'] + kapak, rel=1e-12)


def kasa_dis_cap_mm(mt, s):
    """Kasanın dış çapı, yanıtın kendi alanlarından."""
    if mt == 'solid':
        return s['cad_design']['case_design']['outer_diameter']
    if mt == 'hybrid':
        ca = _motor(mt, s)['structural_analysis']['chamber_analysis']
        return ca['diameter'] + 2.0 * ca['wall_thickness_used_mm']
    return 0.0                 # sıvıda ceket profili odayı da sarar


def ana_parca_capi_mm(mt, s):
    """Ana parçaların (kasa ve nozul; flanş, manifold ve cıvatasız) çapı:
    ana parça STEP'inin ve STL'in çizdiği en geniş yer."""
    return max(kasa_dis_cap_mm(mt, s),
               _cizilen_lule_dis_cap_mm(_motor(mt, s)))


@pytest.fixture(scope='module')
def tam_motor(sonuclar):
    """Çizilen tam motorun parçaları (hesap planı; OCC gerekmez)."""
    from hrma.export.assembly_full import size_full_motor
    return {mt: {p['id']: p for p in size_full_motor(
        _motor(mt, copy.deepcopy(s)), mt)['parts']}
        for mt, s in sonuclar.items()}


def _elle_en_genis_mm(mt, p):
    """En geniş parça ve çapı, onu boyutlandıran kuraldan (elle)."""
    d = {i: {k: v['value'] for k, v in q['dims'].items()}
         for i, q in p.items()}
    if mt == 'solid':
        # Uç halkası: segman yuvasının dibi (DIN 472 d2) + iki et.
        return d['S01-aft-groove']['groove_diameter_mm'] \
            + 2.0 * d['S01-aft']['wall_thickness_mm'], 'S01-aft'
    if mt == 'hybrid':
        # Flanş: cıvata dairesi + iki kenar payı (1,5 cıvata çapı). Ön ve
        # arka flanş ayrı boyutlanır; cıvatası büyük olan genişler.
        return max((d[f]['bolt_circle_diameter_mm']
                    + 2.0 * 1.5 * d[c]['nominal_diameter_mm'], f)
                   for f, c in (('H01-fwd', 'H14'), ('H01-aft', 'H14-aft')))
    # Yakıt girişinin ağzı: ekseni eğik ya da dik borunun en uzak noktası.
    g = p['L04-fuel-1']['geometry']
    yer = g['placement'][0]
    e = np.array(yer['axis'], float)
    o = np.array(yer['origin_mm'], float)
    e /= np.linalg.norm(e)
    en = 0.0
    for x, r in g['profile_rz_mm']:
        c = o + x * e
        # Çemberin eksenden en uzak noktası (y-z düzleminde): sık tarama.
        u = np.cross(e, [1.0, 0.0, 0.0])
        u /= np.linalg.norm(u)
        w = np.cross(e, u)
        t = np.linspace(0.0, 2.0 * math.pi, 7201)
        n = c[:, None] + r * (np.outer(u, np.cos(t)) + np.outer(w, np.sin(t)))
        en = max(en, float(np.hypot(n[1], n[2]).max()))
    return 2.0 * en, 'L04-fuel-1'


@pytest.mark.parametrize('mt', ['solid', 'liquid', 'hybrid'])
def test_arac_zarfi_cizilen_dis_zarf(client, sonuclar, tam_motor, mt):
    """3.1.0 (59e7fca9d, SAYI) — ÖNCÜL DEĞİŞTİ. Araç zarfı kasanın ya da
    nozulun çapıydı; flanş, uç halkası ve yakıt girişi gövdenin içine
    sığmak zorunda olduğu hâlde sayılmıyordu (örnek hibrit kasası 114, flanşı
    222 mm). İddia aynı kaldı, eksiksiz oldu: zarf, çizilen EN GENİŞ
    parçadır; o parçanın çapı onu boyutlandıran kuraldan elle bulunur."""
    s, p = sonuclar[mt], tam_motor[mt]
    v = _arac(client, mt, s)
    od = v['engine_od_m'] * 1000.0
    elle, parca = _elle_en_genis_mm(mt, p)
    assert od == pytest.approx(elle, rel=1e-6)
    ana = ana_parca_capi_mm(mt, s)
    assert od > ana
    kaynak = v['engine_od_unit_source']
    assert f'(part {parca};' in kaynak, kaynak
    # Dönel hiçbir parça zarfın dışında değildir.
    for q in p.values():
        if q['class'] != 'propellant' and q['geometry']['kind'] in (
                'revolve', 'revolve_curve'):
            assert 2.0 * q['bbox_mm']['r_mm'][1] <= od * (1.0 + 1e-9), q['id']
    if mt == 'liquid':
        # Ana parçaların en genişi soğutma ceketinin çıkışıdır. Eğim ayrık
        # kontur noktalarından çıkarılır (ölçülen fark 0,13 µm).
        assert ana == pytest.approx(_cikista_dik_ceket_capi_mm(s), abs=5e-3)
        # Yarıçap yönünde eklenen kalınlık bunun altında kalırdı (eski kural).
        assert ana > 2.0 * max(r for _z, r in _lule_profili(s)['outer'])


def test_hibrit_zarf_satiri_ucan_capla_ayni(client, sonuclar):
    """Ekrandaki "Motor Zarf Çapı" ile uçan aracın çapı tek sayıdır.

    ÖLÇÜLEN KUSUR (24 Ara): satır kasa çapını yazıyor (114 mm), dayanağı "6-DOF
    gövde denetimiyle aynı sayı" diyordu; araç 222 mm uçuyordu."""
    s = sonuclar['hybrid']
    kd = _motor('hybrid', s)['design_summary']['key_dimensions']
    assert kd['motor_envelope_diameter_mm'] == pytest.approx(
        _arac(client, 'hybrid', s)['engine_od_m'] * 1000.0, rel=1e-12)
    assert 'flanges included' in kd['motor_envelope_basis']


@pytest.mark.parametrize('mt, alan', [
    ('solid', 'total_length_with_closure_mm'),
    ('liquid', 'overall_length_with_closure_mm'),
    ('hybrid', 'total_motor_length_with_caps_mm')])
def test_arac_boyu_kapakli_toplam(client, sonuclar, mt, alan):
    s = sonuclar[mt]
    kd = _motor(mt, s)['design_summary']['key_dimensions']
    v = _arac(client, mt, s)
    assert v['engine_length_m'] == pytest.approx(kd[alan] / 1000.0,
                                                 rel=1e-12)


def test_profil_cozulemezse_eski_kural_beyanla():
    v = FV.normalize('liquid', {
        'chamber_diameter': 109.4, 'length_units': {'chamber_diameter': 'mm'},
        'design_summary': {'key_dimensions': {'nozzle_exit_mm': 189.5545}}})
    assert v['engine_od_m'] == pytest.approx(0.1895545)
    assert 'nozzle exit' in v['engine_od_unit_source']

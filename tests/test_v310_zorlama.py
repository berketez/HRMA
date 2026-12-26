"""3.1.0 zorlama sınaması (26 Ara 2026): uçta sessiz yanlış sayı kalmaz.

Beklenen sayılar bu dosyada elle ya da kapalı formla kurulur; ürünün bugünkü
çıktısı kilitlenmez. Bulgular: ~/HRMA-calisma/2026-12-25/zorlama/Z1..Z6.md.
"""
import contextlib
import io
import json
from pathlib import Path

import pytest

from hrma.analysis import flight_vehicle as fv

KOK = Path(__file__).resolve().parents[1]
ORNEK = 'Example Hybrid N2O-HTPB 3kN'


@pytest.fixture(scope='module')
def istemci():
    with contextlib.redirect_stdout(io.StringIO()):
        from hrma.app import app
    return app.test_client()


def _hibrit(istemci, **ek):
    alan = json.loads((KOK / 'examples' / (ORNEK + '.hrma')).read_text(
        encoding='utf-8'))['inputs']['fields']
    alan.update(ek)
    with contextlib.redirect_stdout(io.StringIO()):
        return istemci.post('/calculate', json=fv.page_payload('hybrid', alan))


# --- Kendinden basınçlı N₂O tankı odayı besleyemiyorsa ---------------------
# NIST doyma basıncı (N₂O): 268,15 K 27,4 bar; 273,15 K 31,3 bar; 293,15 K 50,5 bar.

@pytest.mark.parametrize('ek, p_sat', [
    ({'oxidizer_temp': 268.15}, 27.4),      # tank odanın ALTINDA
    ({'oxidizer_temp': 273.15}, 31.3),      # fark var ama %5'in altında
    ({'chamber_pressure': 49}, 50.5)])
def test_beslenemeyen_oda_adiyla_reddedilir(istemci, ek, p_sat):
    r = _hibrit(istemci, **ek)
    y = r.get_json()
    assert r.status_code == 422, y
    assert y['error'] == 'self_pressurised_tank_cannot_feed_chamber'
    k = y['invalid_fields'][0]
    assert k['saturation_pressure_bar'] == pytest.approx(p_sat, rel=.01)
    assert k['maximum_bar'] == pytest.approx(p_sat / 1.05, rel=.01)
    assert 'total_impulse' not in json.dumps(y)


def test_sinirin_hemen_altinda_bosalma_egrisi_verilir(istemci):
    """En yüksek izinli oda basıncının %1 altı çözülür ve kaynağı tanktır."""
    pc = _hibrit(istemci, chamber_pressure=49).get_json()[
        'invalid_fields'][0]['maximum_bar'] * .99
    m = _hibrit(istemci, chamber_pressure=pc).get_json()['motor']
    assert m['delivered_source'] == 'tank_blowdown'


def test_soguyan_tank_toplam_impulsu_artiramaz(istemci):
    """Soğuk tank daha az basınç verir: impuls sıcak tankınkini %3'ten çok
    aşamaz (sıvı daha yoğun, yanma biraz uzar) ve tasarım eğrisine dönmez."""
    sicak = _hibrit(istemci).get_json()['motor']
    soguk = _hibrit(istemci, oxidizer_temp=275.15).get_json()['motor']
    assert soguk['delivered_source'] == sicak['delivered_source'] == 'tank_blowdown'
    assert soguk['total_impulse'] < 1.03 * sicak['total_impulse']


def test_kullanicinin_basinclandirdigi_tank_etkilenmez(istemci):
    r = _hibrit(istemci, oxidizer_temp=268.15, tank_pressure_source='user',
                tank_pressure=50)
    assert r.status_code == 200, r.get_json()


def test_ret_cumlesi_turkceye_cevrilir(istemci):
    from tests.test_v3_kucuk import _sunucu_metni
    m = _hibrit(istemci, oxidizer_temp=268.15).get_json()['message']
    tr = _sunucu_metni([m])[0]
    assert tr.startswith('Kendinden basınçlı N2O tankı bu odayı besleyemez')
    assert '27,4 bar' in tr and '268,15 K' in tr and "%5'i" in tr


# --- Birleşim açıldıktan sonra cıvata yükü ---------------------------------
# Shigley 10. baskı 8-7: sıkışma bitince (F_i <= (1-C)P) F_b = P.

def _civata(bar):
    from hrma.analysis.bolted_joint import analyze_bolted_joint
    return analyze_bolted_joint(size='M10', property_class='8.8', bolt_count=8,
                                grip_length_mm=30, pressure_bar=bar,
                                seal_diameter_mm=160,
                                member_material='steel_4130')


def test_acilan_birlesimde_yukun_tamami_civatada():
    import math
    P = 1000e5 * math.pi / 4 * .160 ** 2 / 8            # cıvata başına dış yük
    y = _civata(1000)
    assert y['separation']['separated'] is True
    F = y['stresses']['bolt_total_load_max_preload_N'] if 'stresses' in y else \
        next(v for b in y.values() if isinstance(b, dict)
             for k, v in b.items() if k == 'bolt_total_load_max_preload_N')
    assert F == pytest.approx(P, rel=1e-9)
    assert _bul(y, 'member_clamp_load_min_preload_N') == 0   # sıkışma eksi olmaz
    assert _bul(y, 'member_clamp_load_N') == 0


# --- Katı kasada kalın cidar -----------------------------------------------
# Lamé (iç basınç, iç yüzey): sigma = P (b² + a²)/(b² - a²); beklenen sayı
# burada, HRMA işlevi çağırmadan kurulur.

def _kati(istemci, **ek):
    alan = json.loads((KOK / 'examples' / 'Example Solid KNDX BATES 75mm.hrma'
                       ).read_text(encoding='utf-8'))['inputs']['fields']
    alan.update(ek)
    with contextlib.redirect_stdout(io.StringIO()):
        return istemci.post('/calculate_solid', json=fv.page_payload('solid', alan))


def _bul(d, ad):
    if isinstance(d, dict):
        if ad in d:
            return d[ad]
        for v in d.values():
            r = _bul(v, ad)
            if r is not None:
                return r
    return None


@pytest.mark.parametrize('bar, kalin', [(40, False), (150, True), (200, True)])
def test_kasa_emniyeti_kalin_cidarda_lame(istemci, bar, kalin):
    r = _kati(istemci, chamber_pressure=bar)
    assert r.status_code == 200, r.get_json()
    y = r.get_json()
    s = _bul(y, 'structural_analysis')['case_analysis']
    t = s['wall_thickness_mm'] / 1e3
    akma = 250e6
    P = bar * 1e5
    a = _bul(y, 'case_inner_diameter_mm') / 2e3
    b = a + t
    ince, lame = P * a / t, P * (b * b + a * a) / (b * b - a * a)
    assert (t / a >= .1) is kalin
    assert s['hoop_stress_mpa'] == pytest.approx(
        (lame if kalin else ince) / 1e6, rel=1e-6)
    assert s['safety_factor'] == pytest.approx(
        akma / (lame if kalin else ince), rel=1e-6)
    if kalin:
        assert akma / lame == pytest.approx(2.5, rel=1e-6)   # hedef gerçekten tutar


def test_hicbir_cidarin_tutamayacagi_basinc_reddedilir(istemci):
    r = _kati(istemci, chamber_pressure=200, yield_strength_source='user',
              yield_strength=45)                    # izinli 18 MPa < 20 MPa
    assert r.status_code == 422, r.get_json()
    assert 'case_material_cannot_hold_pressure' in json.dumps(r.get_json())


# --- Kapak ve burkulma: uçta fiziksel olmayan sayı ve kazanılmamış onay ----

def _yapi():
    from hrma.analysis.structural_analysis import StructuralAnalyzer
    a = StructuralAnalyzer()
    return a, dict(a.materials.get('steel_4130'))


@pytest.mark.parametrize('oran', [.1, .5, .66, .7, 2, 11])
def test_bombe_kapak_kalinligi_hicbir_basincta_eksi_olmaz(oran):
    a, m = _yapi()
    S = m['yield_strength'] / 4
    k = a._analyze_end_caps(oran * S, .15, m, design_safety_factor=4)
    t = k['dished_head_thickness']
    if oran <= .665:                                   # t = P D/(2 S - 0,2 P)
        assert t == pytest.approx(1e3 * oran * .15 / (2 - .2 * oran), rel=1e-9)
    else:
        assert t is None and k['recommended_type'] == 'flat'
    assert k['head_thickness_used_mm'] > 0


def test_uzun_ince_govde_sutun_burkulmasi_kritik():
    import math
    a, m = _yapi()
    r, t, L, F = .075, .003, 15., 50e3
    b = a._check_buckling(0., r, t, L, m, axial_compression_force=F,
                          external_pressure=101325., internal_pressure_min=0.)
    euler = math.pi ** 2 * m['elastic_modulus'] * r * r / 2 / L ** 2
    assert b['column_critical_stress_MPa'] == pytest.approx(euler / 1e6, rel=1e-9)
    assert b['column_buckling_safety_factor'] == pytest.approx(
        euler / (F / (2 * math.pi * r * t)), rel=1e-9)
    assert b['column_buckling_status'] == b['buckling_status'] == 'CRITICAL'
    assert b['axial_buckling_status'] == 'SAFE'        # kabuk tek başına görmez


def test_kisa_govdede_sutun_gerilmesi_akmayi_gecmez():
    a, m = _yapi()
    b = a._check_buckling(0., .075, .003, .6, m, axial_compression_force=3e3)
    assert .95 * m['yield_strength'] < 1e6 * b['column_critical_stress_MPa'] \
        < m['yield_strength']
    assert b['column_buckling_status'] == 'SAFE'


# --- PDF'in ilk sayfası: cidarı akan motora "geçerli" denmez ----------------
# Beklenen katsayı elle: SF = akma . t / (P . r) (ince cidar).

def _ilk_sayfa(y, tur, dil):
    from hrma.export.pdf_generator import PDFReportGenerator
    from tests.test_v310_rapor_dili import _pdf_metni
    md = dict(y.get('motor') or y, motor_type=tur, motor_name='X')
    with contextlib.redirect_stdout(io.StringIO()):
        pdf = PDFReportGenerator(lang=dil).generate_motor_analysis_report(
            md, y, [], 'summary')
    return ' '.join(_pdf_metni(pdf)[0].split())


@pytest.mark.parametrize('kalinlik, damga, cumle', [
    (0.6, 'REJECTED', 'yields at its own pressure'),
    (1.2, 'OK', 'below its target'),
    ('', 'OK', None)])
def test_pdf_damgasi_kati_kasanin_katsayisini_okur(istemci, kalinlik, damga,
                                                   cumle):
    y = _kati(istemci, case_thickness=kalinlik).get_json()
    ps = y['safety_analysis']['pressure_safety']
    if kalinlik:
        r = _bul(y, 'case_inner_diameter_mm') / 2
        elle = 250 * kalinlik / (4.0 * r)          # çelik 250 MPa, 40 bar
        assert ps['safety_factor'] == pytest.approx(elle, rel=.01)
        assert (elle < 1) is (damga == 'REJECTED')
        assert elle < ps['design_safety_factor']
    m = _ilk_sayfa(y, 'solid', 'en')
    assert 'Result validity: ' + damga in m
    assert (cumle in m) if cumle else ('below its target' not in m)


def test_pdf_damgasi_hibrit_ve_turkce(istemci):
    y = _hibrit(istemci, wall_thickness=0.5).get_json()
    sf = y['motor']['structural_analysis']['chamber_analysis'][
        'hoop_safety_factor']
    assert sf < 1
    m = _ilk_sayfa(y, 'hybrid', 'tr')
    assert 'geçerlilik dışı' in m and 'kendi basıncında akar' in m
    assert 'Result validity: OK' in _ilk_sayfa(
        _hibrit(istemci).get_json(), 'hybrid', 'en')


# --- Sıvıda kararsız besleme–yanma salınımı uyarı listesinde yazar ----------

def _sivi(istemci, **ek):
    yol = next((KOK / 'examples').glob('Example Liquid*.hrma'))
    alan = json.loads(yol.read_text(encoding='utf-8'))['inputs']['fields']
    alan.update(ek)
    with contextlib.redirect_stdout(io.StringIO()):
        r = istemci.post('/calculate_liquid', json=fv.page_payload('liquid', alan))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@pytest.mark.parametrize('oran', [.12, .60])
def test_kararsiz_salinim_uyari_listesinde(istemci, oran):
    yol = next((KOK / 'examples').glob('Example Liquid*.hrma'))
    pc = json.loads(yol.read_text(encoding='utf-8'))['inputs']['fields'][
        'chamber_pressure']
    y = _sivi(istemci, injector_pressure_drop=round(oran * pc, 1))
    hukum = _bul(y, 'chug_loop')['verdict']
    kodlar = {w['code'] for w in y['input_warnings']}
    assert ('warn.liquid.chug_loop_unstable' in kodlar) is (hukum == 'unstable')
    assert hukum == ('unstable' if oran < .2 else 'stable')


# --- Girilen cıvatalar kapağı tutmuyorsa uyarı listesi ve PDF söyler --------
# Beklenti elle: ön yük 0,75 . deneme dayanımı . diş alanı (ISO 898-1), tork
# saçılımıyla dörtte üçü; ayıran kuvvet P . pi/4 . D^2.

def _elle_ayrilma(blok, deneme_mpa, dis_alani_mm2):
    onyuk = .75 * .75 * deneme_mpa * dis_alani_mm2 * blok['bolt_count']
    acan = blok['pressure_bar'] / 10 * 3.14159265 / 4 \
        * blok['seal_diameter_mm'] ** 2
    return onyuk / acan


@pytest.fixture(scope='module')
def civatali_sivi(istemci):
    return _sivi(istemci, closure_bolt_count=4, closure_bolt_size='M5',
                 closure_bolt_class='8.8')


def test_acilan_kapak_uyari_listesinde(civatali_sivi):
    y = civatali_sivi
    b = y['structural_analysis']['closure_joint']
    # M5: 14,2 mm2, 8.8 deneme dayanımı 580 MPa. (1-C) payı katsayıyı
    # yalnız büyütür; elle değer alt sınırdır.
    elle = _elle_ayrilma(b, 580.0, 14.2)
    assert elle < b['separation_factor'] < 1.0 and b['separated']
    w = [w for w in y['input_warnings']
         if w['code'] == 'warn.motor.closure_joint_separates']
    assert [x['severity'] for x in w] == ['critical']
    assert w[0]['params'] == {'count': 4, 'size': 'M5', 'grade': '8.8',
                              'factor': round(b['separation_factor'], 2)}


def test_kritik_uyarili_motorun_damgasi_gecerli_yazmaz(civatali_sivi):
    tr = _ilk_sayfa(civatali_sivi, 'liquid', 'tr')
    assert 'kritik uyarı var' in tr and 'Çözücü Uyarıları' in tr
    assert 'geçerlilik kayıtları olumlu' not in tr
    assert 'Result validity: CRITICAL WARNINGS' in _ilk_sayfa(
        civatali_sivi, 'liquid', 'en')


@pytest.mark.parametrize('blok, kod', [
    ({'separation_factor': .31, 'separated': True, 'proof_safety_factor': .33},
     'closure_joint_separates'),
    ({'separation_factor': 1.13, 'separated': False,
      'proof_safety_factor': .79}, 'closure_bolts_over_proof'),
    ({'separation_factor': 2.0, 'separated': False,
      'proof_safety_factor': 1.2}, None),
    ({'status': 'not_sized'}, None), (None, None)])
def test_kapak_birlesimi_hukmu(blok, kod):
    from hrma.analysis.bolted_joint import closure_joint_warning
    w = closure_joint_warning(blok)
    assert (w and w['code']) == (kod and 'warn.motor.' + kod)


def test_acilan_kapak_kati_ve_hibritte_de_soylenir(istemci):
    for y in (_kati(istemci, closure_bolt_count=3,
                    closure_bolt_size='M5').get_json(),
              _hibrit(istemci, closure_bolt_count=3,
                      closure_bolt_size='M5').get_json()['motor']):
        assert _bul(y, 'closure_joint')['separation_factor'] < 1
        assert 'warn.motor.closure_joint_separates' in {
            w['code'] for w in y['warnings'] if isinstance(w, dict)}


def test_sivida_hedef_altindaki_cidar_cekince_yazar():
    from hrma.export.pdf_generator import PDFReportGenerator as P
    f = P._pressure_wall_finding
    cs = {'wall_stack_safety_factor': 1.68, 'safety_factor': 2.5}
    y = {'structural_analysis': {'chamber_structure': cs}}
    assert f('liquid', (y,)) == 'below_target'
    cs['wall_stack_safety_factor'] = 2.64
    assert f('liquid', (y,)) is None


# --- Uçan aracın dönme eylemsizliği her motorda kendi parçalarından ---------
# Boyu yazılmamış TEK kalem (sıvıda basınçlandırma şişesi, 26 Ara) bütün aracı
# sessizce düzgün çubuk saydırıyordu: örnek sıvıda eylemsizlik %31 fazlaydı.

@pytest.mark.parametrize('tur', ('hybrid', 'solid', 'liquid'))
def test_eylemsizlik_parcalarin_yerinden_kurulur(istemci, tur):
    from tests.test_v310_arac_kutlesi import ORNEK as DOSYA, _altidof
    alan = json.loads((KOK / 'examples' / (DOSYA[tur] + '.hrma')).read_text(
        encoding='utf-8'))['inputs']['fields']
    with contextlib.redirect_stdout(io.StringIO()):
        r = istemci.post(fv.CALCULATION_ENDPOINTS[tur],
                         json=fv.page_payload(tur, alan))
        v = istemci.post('/api/flight-vehicle', json={
            'source': 'results', 'motor_type': tur,
            'results': r.get_json()}).get_json()['vehicle']
    g = _altidof(v, v['engine_inert_mass'] + 40.0, (10.0, 0.5))
    yer = g['mass_layout']
    assert all('length_m' in k for k in yer['inert']), yer['inert']
    c = fv.component_cg(yer, g['body_length'], g['dry_mass'],
                        g['propellant_mass'], g['payload_mass'],
                        g['payload_station'])
    dolu = c['table']['inertia_kg_m2'][-1]
    # elle: her kalem kendi yerinde (sıvı sütunu hariç bağımsız kiriş modeli)
    from hrma.analysis.vehicle_loads import VehicleMassModel
    m = VehicleMassModel(g, g['body_length'], g['dry_mass'],
                         g['propellant_mass'])
    kiris = m.beam(m.items(g['propellant_mass']), g['body_length'])
    assert kiris.x_cg == pytest.approx(c['x_cg_full_m'], abs=1e-3)
    # kiriş, uzun parçayı zarfının içinde tutar: fark parçanın kendi boyundan
    assert dolu == pytest.approx(kiris.inertia, rel=0.15)

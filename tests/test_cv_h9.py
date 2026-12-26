"""CAD-CVH9 (3.0.8, 19 Kas 2026) — enjektör plakası tek tanım (B3 CV-H9).

Kart kalemleri ve ana model kararları (RAPOR:
``docs/scofield/raw/OH/V308/cad-cvh9/RAPOR.md``):

* **H9-a (bit-nötr taşıma):** plaka bloğu (``injector_plate_structural``,
  ``InjectorPlateInputError``, ``_plate_required_sf``, ``_plate_num``,
  ``INJECTOR_PLATE_DEFAULT_SF``, ``INJECTOR_PLATE_MIN_LIGAMENT``)
  ``hrma/engines/injector_design.py``de TEK tanımlıdır; utils AYNI nesneleri
  yeniden ihraç eder.
* **K1 (ana model, 19 Kas):** ``size_injector_plate`` yardımcısı yalnız var
  olan tek tanımlı işlevlerden kurulur (boyutlandırma → bir üst standart
  levha → doğrulama SF + ikinci yük durumu tanısı) ve bu sürümde HİÇBİR
  yanıta bağlanmaz. Bağlama H1-b sonrası H9-b2 paketindedir.
"""
from __future__ import annotations

import ast
import copy
import inspect
import json
import os

import numpy as np
import pytest

from hrma.engines import injector_design as eid
from hrma.engines.liquid_rocket_engine import (
    STANDARD_WALL_THICKNESS_MM, LiquidRocketEngine)
from hrma.utils import injector_design as uid

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINES_PY = os.path.join(KOK, 'hrma', 'engines', 'injector_design.py')
UTILS_PY = os.path.join(KOK, 'hrma', 'utils', 'injector_design.py')

PLAKA_ADLARI = ('injector_plate_structural', 'InjectorPlateInputError',
                '_plate_required_sf', '_plate_num',
                'INJECTOR_PLATE_DEFAULT_SF', 'INJECTOR_PLATE_MIN_LIGAMENT')

#: Sentetik plaka (yalnız yardımcının sırasını sınamak için; ürün değeri
#: değil): Ø100 mm, 316 paslanmaz benzeri akma ve yoğunluk.
_MALZEME = {'name': 'test-316', 'yield_strength': 205e6, 'density': 8000.0}
_D_PLAKA_M = 0.10


def _ast(yol):
    with open(yol, encoding='utf-8') as f:
        return ast.parse(f.read(), filename=yol)


def _ust_duzey_tanimlar(agac):
    adlar = []
    for d in agac.body:
        if isinstance(d, (ast.FunctionDef, ast.ClassDef)):
            adlar.append(d.name)
        elif isinstance(d, ast.Assign):
            adlar += [h.id for h in d.targets if isinstance(h, ast.Name)]
    return adlar


# ===========================================================================
# H9-a — tek tanım, aynı nesne
# ===========================================================================
@pytest.mark.parametrize('ad', PLAKA_ADLARI)
def test_h9a_plaka_adi_engines_de_tanimli_utils_ayni_nesne(ad):
    assert ad in vars(eid), f'{ad} kanonik modülde yok'
    assert getattr(uid, ad) is getattr(eid, ad), (
        f'{ad}: utils ile engines AYRI nesne (ikinci tanım doğmuş)')


def test_h9a_utils_kaynaginda_plaka_tanimi_yok_engines_de_bir_kez():
    """Ters mutasyon: utils'e bir ``def injector_plate_structural`` geri
    gelirse ya da engines'te ikinci kez tanımlanırsa KIRMIZI."""
    utils_tanim = _ust_duzey_tanimlar(_ast(UTILS_PY))
    engines_tanim = _ust_duzey_tanimlar(_ast(ENGINES_PY))
    for ad in PLAKA_ADLARI:
        assert ad not in utils_tanim, f'utils {ad}ı yeniden tanımlıyor'
        assert engines_tanim.count(ad) == 1, (ad, engines_tanim.count(ad))
    assert inspect.getsourcefile(uid.injector_plate_structural) == \
        inspect.getsourcefile(eid.injector_plate_structural)
    assert os.path.abspath(inspect.getsourcefile(
        uid.injector_plate_structural)) == ENGINES_PY


def test_h9a_yeniden_ihrac_modul_sozlugunde_sinif_govdesi_cozer():
    """``InjectorDesign`` ``InjectorPlateInputError``ı küresel ad olarak
    arar; PEP 562 ``__getattr__`` bunu çözmez, ad modül sözlüğünde olmalı."""
    assert 'InjectorPlateInputError' in vars(uid)
    enj = uid.InjectorDesign(mdot_ox=1.0, chamber_pressure=20.0,
                             oxidizer_density=800.0,
                             injector_type='showerhead', oxidizer_temp=293.15)
    with pytest.raises(eid.InjectorPlateInputError) as hata:
        enj.set_showerhead_params(n_holes=-12)
    assert "'n_holes' cannot be negative" in str(hata.value)


def test_h9a_engines_utils_injector_design_ithal_etmez():
    """Döngü yok: utils → engines yönü var, ters yön (her düzeyde) yok."""
    ihlal = []
    for d in ast.walk(_ast(ENGINES_PY)):
        if isinstance(d, ast.ImportFrom) and d.module == \
                'hrma.utils.injector_design':
            ihlal.append(d.lineno)
        if isinstance(d, ast.ImportFrom) and d.module == 'hrma.utils' and any(
                a.name == 'injector_design' for a in d.names):
            ihlal.append(d.lineno)
    assert not ihlal, ihlal


def test_h9a_semantik_muafiyet_anahtarlari_canli_site():
    """INJ_SEMANTIK_DISI anahtarlarının her biri GERÇEK bir siteyi gösterir.

    ``test_enjektor_sozlesme_borclari::test_iki_dosyada_esik_DEGERI_ciplak_
    dogmadi`` xfail(strict) olduğu için bayat bir muafiyet anahtarı (ör.
    taşınmış sabitin eski dosya yolu) orada kırmızı açmaz, yalnız ihlal
    listesini uzatır. Bayatlık burada yakalanır (CAD-CVH9 H9-a ters
    mutasyonu: anahtar eski utils yoluna dönünce KIRMIZI).
    """
    from tests.test_enjektor_sozlesme_borclari import (
        INJ_SEMANTIK_DISI, _sayi_gecisleri)
    for (bagil, sahip) in INJ_SEMANTIK_DISI:
        yol = os.path.join(KOK, *bagil.split('/'))
        assert os.path.isfile(yol), f'muafiyet dosyası yok: {bagil}'
        sahipler = {s for s, *_ in _sayi_gecisleri(yol, (0.15, 0.20))}
        assert sahip in sahipler, (
            f'muafiyet bayat: {bagil} içinde {sahip} sitesi yok')


# ===========================================================================
# K1 — boyutlandırma sırası (bağlanmamış yardımcı)
# ===========================================================================
def _q_bar_icin(t_m, n=0, d_m=0.0, sf=2.0):
    """Verilen gereken kalınlığı üreten ΔP [bar] — YALNIZ girdi kurmak için.

    Ürün formülünün tersi burada test girdisi üretir; doğruluk iddiası
    ürünün kendi çıktısıyla (``required_thickness_mm``) sınanır.
    """
    a = _D_PLAKA_M / 2.0
    eta = 1.0
    if n and d_m:
        p = np.sqrt(np.pi * a * a / n)
        eta = (p - d_m) / p
    return t_m * t_m * _MALZEME['yield_strength'] * eta / (
        0.75 * a * a * sf) / 1e5


def test_k1_standart_levha_ve_o_kalinlikta_dogrulama():
    q = _q_bar_icin(2.2e-3, n=12, d_m=1.5e-3)
    r = eid.size_injector_plate(q, _D_PLAKA_M, _MALZEME, n_holes=12,
                                hole_diameter_m=1.5e-3)
    boyut = eid.injector_plate_structural(
        q, _D_PLAKA_M, _MALZEME, plate_thickness_m=None, n_holes=12,
        hole_diameter_m=1.5e-3)
    assert r['sizing'] == boyut and boyut['status'] == 'sized'
    assert r['status'] == 'analyzed'
    assert r['plate_thickness_is_standard'] is True
    assert r['plate_thickness_mm'] in STANDARD_WALL_THICKNESS_MM
    assert r['plate_thickness_mm'] == 2.5
    assert r['plate_thickness_mm'] >= boyut['required_thickness_mm']
    assert r['safety_factor'] >= r['required_safety_factor']
    assert r['warnings'] == []
    beklenen = LiquidRocketEngine._next_standard_plate_m(
        boyut['required_thickness_mm'] / 1000.0)
    assert beklenen == (r['plate_thickness_mm'] / 1000.0, True)
    assert 'plate_mass_kg' in r


def test_k1_mikron_yuvarlama_sinirinda_bir_ust_standart_levha():
    """Gereken 3,0004 mm yayımda 3,000'e yuvarlanır; 3,0 mm levhada SF hedefin
    altında kalır. Yardımcı bir üst levhaya (4,0) geçer ve bunu yazar.

    Ters mutasyon: döngü kaldırılırsa plaka 3,0 mm + hedef altı uyarı."""
    q = _q_bar_icin(3.0004e-3)
    boyut = eid.injector_plate_structural(q, _D_PLAKA_M, _MALZEME)
    assert boyut['required_thickness_mm'] == 3.0
    tek_adim = eid.injector_plate_structural(
        q, _D_PLAKA_M, _MALZEME, plate_thickness_m=3.0e-3)
    assert tek_adim['warnings'], 'girdi sınır durumunu kurmuyor'
    r = eid.size_injector_plate(q, _D_PLAKA_M, _MALZEME)
    assert r['plate_thickness_mm'] == 4.0
    assert r['warnings'] == []
    assert 'stepped 1 standard plate' in r['plate_thickness_basis']


def test_k1_tablo_ustunde_gereksinim_aynen_ve_beyanli():
    t_ust = (max(STANDARD_WALL_THICKNESS_MM) + 10.0) / 1000.0
    q = _q_bar_icin(t_ust)
    r = eid.size_injector_plate(q, _D_PLAKA_M, _MALZEME)
    assert r['plate_thickness_is_standard'] is False
    assert r['plate_thickness_mm'] == r['required_thickness_mm']
    assert 'above the standard plate table' in r['plate_thickness_source']


@pytest.mark.parametrize('girdi', [
    dict(delta_P_bar=None), dict(delta_P_bar=0.0),
    dict(plate_diameter_m=None),
    dict(material_props={'name': 'akmasiz', 'density': 1.0}),
    dict(n_holes=400, hole_diameter_m=0.009),
])
def test_k1_analiz_edilemezse_boyutlandirma_raporu_aynen_doner(girdi):
    taban = dict(delta_P_bar=20.0, plate_diameter_m=_D_PLAKA_M,
                 material_props=_MALZEME)
    taban.update(girdi)
    r = eid.size_injector_plate(**taban)
    assert r['status'] == 'not_analyzed'
    assert r == eid.injector_plate_structural(**taban)
    assert 'safety_factor' not in r and 'plate_thickness_mm' not in r


@pytest.mark.parametrize('sf', [-1, 0, True, 'x', float('inf')])
def test_k1_gecersiz_hedef_sf_adiyla_reddedilir(sf):
    with pytest.raises(eid.InjectorPlateInputError):
        eid.size_injector_plate(20.0, _D_PLAKA_M, _MALZEME, required_sf=sf)


def test_k1_ikinci_yuk_durumu_tani_hukme_ve_uyarilara_girmez():
    q = _q_bar_icin(2.2e-3)
    yalin = eid.size_injector_plate(q, _D_PLAKA_M, _MALZEME)
    assert yalin['startup_load_case']['status'] == 'not_evaluated'
    assert yalin['startup_load_case']['governs_verdict'] is False
    p_c, p_amb = 100.0, 1.01325
    r = eid.size_injector_plate(q, _D_PLAKA_M, _MALZEME,
                                manifold_pressure_bar=p_c + q,
                                ambient_pressure_bar=p_amb)
    ikinci = r.pop('startup_load_case')
    yalin.pop('startup_load_case')
    assert r == yalin, 'tanı kaydı ana hükmü/uyarıları değiştirdi'
    assert ikinci['governs_verdict'] is False
    assert ikinci['plate_thickness_mm'] == r['plate_thickness_mm']
    assert ikinci['delta_P_bar'] == round(p_c + q - p_amb, 4)
    # Aynı kalınlıkta gerilme yükle doğrusal (Roark 11.2/10b).
    oran = ikinci['bending_stress_MPa'] / r['bending_stress_MPa']
    assert oran == pytest.approx((p_c + q - p_amb) / q, rel=1e-3)
    assert ikinci['safety_factor'] < r['safety_factor']


def test_k1_yardimci_ikinci_formul_ve_kopya_sabit_tasimaz():
    """Gövde yalnız var olan tek tanımlı işlevleri çağırır; Roark katsayısı,
    karekök ya da standart levha tablosu kopyası yok."""
    fn = next(d for d in _ast(ENGINES_PY).body
              if isinstance(d, ast.FunctionDef)
              and d.name == 'size_injector_plate')
    sayilar = sorted({c.value for c in ast.walk(fn)
                      if isinstance(c, ast.Constant)
                      and isinstance(c.value, (int, float))
                      and not isinstance(c.value, bool)})
    assert set(sayilar) <= {0, 1, 1000.0}, sayilar
    cagrilar = {c.func.attr if isinstance(c.func, ast.Attribute)
                else getattr(c.func, 'id', None)
                for c in ast.walk(fn) if isinstance(c, ast.Call)}
    assert 'sqrt' not in cagrilar
    assert {'injector_plate_structural', '_next_standard_plate_m'} <= cagrilar


def test_k1_yardimci_hicbir_urun_yoluna_baglanmadi():
    """Ana model kararı K1: bu sürümde yayım bit-aynı; bağlama H9-b2'de.

    H9-b2 kartı bu bekçiyi ADIYLA çevirir (bağlandığı yer listeye girer).

    3.1.0 (1fd29f4ee, 688c6a970): tek bağlantı tasarım uzayının kütle tablosudur.
    Orada da yalnız YEDEKTİR: plakayı önce parça modülü tartar, o deseni
    kuramazsa kapalı biçim devreye girer ve nedeni kaleme yazılır. Motorun
    yanıtı (motor modülleri, app.py) yardımcıyı hâlâ çağırmaz."""
    bulunan = []
    for kok, _d, dosyalar in os.walk(os.path.join(KOK, 'hrma')):
        for ad in dosyalar:
            if not ad.endswith('.py'):
                continue
            yol = os.path.join(kok, ad)
            with open(yol, encoding='utf-8') as f:
                if 'size_injector_plate' in f.read() and yol != ENGINES_PY:
                    bulunan.append(os.path.relpath(yol, KOK))
    assert bulunan == ['hrma/design_space/mass_items.py'], bulunan
    agac = _ast(os.path.join(KOK, bulunan[0]))
    cagiran = [d.name for d in agac.body if isinstance(d, ast.FunctionDef)
               and any(isinstance(c, ast.Call) and getattr(
                   c.func, 'id', None) == 'size_injector_plate'
                   for c in ast.walk(d))]
    assert cagiran == ['liquid_injector_plate'], cagiran


def test_tasarim_uzayinda_kapali_plaka_yalniz_nedenli_yedektir(monkeypatch):
    """Parça modülü tartarsa kapalı biçim ÇAĞRILMAZ; tartamazsa çağrılır ve
    nedeni kalemin dayanağında okunur."""
    from hrma.design_space import mass_items as mi
    sayac = []
    monkeypatch.setattr(mi, 'pressurant', lambda r: ([], []))
    monkeypatch.setattr(mi, 'liquid_injector_plate', lambda r: (
        sayac.append(1) or [mi._item('injector_plate', 2.0, 'kapalı')], []))
    monkeypatch.setattr(mi, 'injector_plate', lambda s, r: (
        [mi._item('injector_plate', 1.0, 'parça')], []))
    kalem, _eksik = mi.added_items('liquid', {})
    assert [k['mass_kg'] for k in kalem] == [1.0] and not sayac
    monkeypatch.setattr(mi, 'injector_plate', lambda s, r: (
        [], [mi._miss('injector_plate', 'desen sığmadı')]))
    kalem, _eksik = mi.added_items('liquid', {})
    assert [k['mass_kg'] for k in kalem] == [2.0] and sayac == [1]
    assert 'desen sığmadı' in kalem[0]['basis']


# ---------------------------------------------------------------------------
# K1 şartı (1): boyutlandırma adımı uçtaki sıvı plaka raporuyla BİT-AYNI
# ---------------------------------------------------------------------------
@pytest.fixture(scope='module')
def sivi_plakali():
    from hrma.app import app
    from tests.support.kabul import hesap_ucu, post, sayfa_yuku
    govde = copy.deepcopy(sayfa_yuku('liquid'))
    govde['injector_material'] = 'stainless_steel'
    durum, js, _ham, _tur = post(app.test_client(), hesap_ucu('liquid'),
                                 govde)
    assert durum == 200, durum
    return govde, js


def test_k1_boyutlandirma_adimi_uc_sivi_plaka_raporuyla_bit_ayni(
        sivi_plakali):
    """Eşdeğer kare adımlı kıyas = ``size_injector_plate`` (V310'da yenilendi).

    Eski hâli uçtaki raporun TEK yük durumuyla (ΔP) boyutlandığını kilitliyordu
    ve ``status == 'sized'`` bekliyordu. 3.0.7/PLAKA-MARŞ iki yük durumu
    getirdi: rapor ``analyzed`` ve levha marş/kesme yüküyle (P_c + ΔP, vakuma
    karşı) seçiliyor. V310'da (kart CV-H9b2, B3) yayımlanan plaka gerçek
    desenden gelir; uçtaki kare adımlı sonuç ``square_pitch_check``te kıyas
    olarak durur. Kilitlenen: o kıyas, yöneten yükte ``size_injector_plate``
    ile aynı levhayı ve aynı gereksinimi verir.
    """
    from hrma.data.materials_db import get_material
    govde, y = sivi_plakali
    uc = y['injector_plate_structural']
    assert uc['status'] == 'analyzed', uc.get('reason')
    det = y['injection_system']['injector_design_detail']
    devreler = [det['ox_circuit'], det['fuel_circuit']]
    dp = max(float(c['delta_p_bar']) for c in devreler)
    n = sum(int(c['n_orifices']) for c in devreler)
    d_mm = max(float(c['orifice_d_mm']) for c in devreler)
    props = get_material(uc['material_key'])
    p_man = float(y['chamber_pressure']) + dp
    assert uc['governing_load_case'] == 'startup_shutdown'
    r = eid.size_injector_plate(
        p_man, float(y['chamber_diameter_mm']) / 1000.0, props,
        material_name=props.get('name', uc['material_key']), n_holes=n,
        hole_diameter_m=d_mm / 1000.0, required_sf=govde.get('safety_factor'))
    kare = uc['square_pitch_check']
    for ad in ('plate_thickness_mm', 'required_thickness_mm',
               'safety_factor', 'ligament_efficiency'):
        assert json.dumps(kare[ad]) == json.dumps(r[ad]), ad
    assert r['plate_thickness_mm'] in STANDARD_WALL_THICKNESS_MM
    assert r['safety_factor'] >= r['required_safety_factor']


# ===========================================================================
# B3 (V310) — sıvıda yayımlanan plaka çizilen plakadır (P5, P8)
# ===========================================================================
def test_b3_yayimlanan_et_cizilen_l01_ile_ayni(sivi_plakali):
    from hrma.analysis import part_injector_plate as pp
    from hrma.export.cad_visualization import _injector_plate_design
    _g, y = sivi_plakali
    b = y['injector_plate_structural']
    r = pp.size_parts(copy.deepcopy(y), 'liquid')
    k = next(p for p in r['parts'] if p['id'] == 'L01')
    assert k['dims']['thickness_mm']['value'] == pytest.approx(
        b['plate_thickness_mm'], abs=1e-9)
    assert b['plate_thickness_mm'] in STANDARD_WALL_THICKNESS_MM
    assert b['plate_thickness_source'] == 'next_standard_plate'
    # Galeri katmanı ve ateşleyici ağzı hesaptadır.
    assert b['fuel_gallery_layer_mm'] == pytest.approx(
        k['dims']['gallery_layer_mm']['value'])
    assert b['centre_opening_mm'] == k['dims']['centre_opening_mm']['value']
    for c in list(b['load_cases'].values()) + [b['start_ram_case']]:
        assert c['safety_factor'] >= c['target_safety_factor'] * (1 - 1e-9)
    # Kare adım gerçek desenden iyimserdir: yayımlanan et onunla kalmaz.
    q = b['square_pitch_check']
    assert q['ligament_efficiency'] > b['ligament_efficiency']
    assert q['required_thickness_mm'] < b['required_thickness_mm']
    # CAD ve motor kuru kütlesi aynı plakayı tartar.
    cad = _injector_plate_design(y)
    assert cad['thickness_m'] * 1e3 == pytest.approx(b['plate_thickness_mm'])
    assert cad['mass_kg'] == b['plate_mass_kg'] == y['component_sizing'][
        'component_masses']['injector_assembly']


def test_b3_plakanin_l_star_kaybi(sivi_plakali):
    _g, y = sivi_plakali
    b = y['injector_plate_structural']
    e = b['chamber_volume_effect']
    A = np.pi * (b['plate_diameter_mm'] / 2.0) ** 2
    A_t = np.pi / 4.0 * (y['throat_diameter_mm'] if 'throat_diameter_mm' in y
                         else y['throat_diameter'] * 1e3) ** 2
    assert e['l_star_loss_m'] == pytest.approx(
        b['plate_thickness_mm'] * A / A_t / 1e3, rel=1e-9)
    assert e['l_star_with_plate_m'] == pytest.approx(
        e['l_star_published_m'] - e['l_star_loss_m'], rel=1e-12)


def test_b3_malzeme_secilmezse_denetim_kosmaz():
    from hrma.app import app
    from tests.support.kabul import hesap_ucu, post, sayfa_yuku
    govde = copy.deepcopy(sayfa_yuku('liquid'))
    govde.pop('injector_material', None)
    durum, js, _ham, _tur = post(app.test_client(), hesap_ucu('liquid'),
                                 govde)
    assert durum == 200
    assert js['injector_plate_structural']['status'] == 'not_requested'
    # 3.1.0 (Y7): malzeme seçilmese de plaka tam montajda boyutlanır ve çizilir
    # (L01); motor kütlesi onu oradan tartar, denetimi koşulmuş gibi göstermez.
    cs = js['component_sizing']
    l01 = [p for p in cs['head_end_drawn']['parts'] if p['id'] == 'L01']
    assert len(l01) == 1 and cs['component_masses'][
        'injector_assembly'] == l01[0]['mass_kg'] > 0


def test_b3_gercek_desen_sigmazsa_plaka_yayimlanmaz(sivi_plakali):
    """Fail-closed: kare adım "yeter" dese de desen yüze sığmıyorsa et yok."""
    import types
    _g, y = sivi_plakali
    y2 = copy.deepcopy(y)
    for ad in ('ox_circuit', 'fuel_circuit'):
        y2['injection_system']['injector_design_detail'][ad][
            'n_orifices'] = 2000
    y2['injector_plate_structural'] = {
        'status': 'analyzed', 'plate_thickness_mm': 20.0,
        'injector_circuit_type': det_tipi(y), 'material_key': 'ss_316'}
    b = LiquidRocketEngine._plate_from_real_pattern(
        types.SimpleNamespace(), y2)
    assert b['status'] == 'not_analyzed' and b['reason']
    assert 'plate_thickness_mm' not in b and 'plate_mass_kg' not in b
    assert b['square_pitch_check']['plate_thickness_mm'] == 20.0


def det_tipi(y):
    return y['injection_system']['injector_design_detail']['injector_type']

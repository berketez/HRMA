"""Yeni hibrit ekranı: sayılar yanıttan; zaman sürgüsü, bölümler, ret, bayat
sonuç, proje. Hesap bir kez gerçek uçtan koşar (örnek hibrit projesi)."""
import json
import os
import pathlib
from urllib.parse import quote

import pytest

AD = 'Example Hybrid N2O-HTPB 3kN'
ADRES = '/yeni/hibrit?project=' + quote(AD)
HAZIR = "document.documentElement.dataset.hazir === '1'"
BITTI = "!document.querySelector('#hesapla').disabled"
#: Görev tanımındaki dokuz blok (bölüm kimlikleri: hibrit/bolumler.js)
ZORUNLU = ['atesleyici', 'civata', 'isil', 'tank', 'calkanti', 'of',
           'akustik', 'besleme', 'nozul']


@pytest.fixture(scope='module', autouse=True)
def plan_birimi():
    """Tabanda ``/api/ui/cad-plan`` hibritte 500 verir: CAD v2 planı ``units``
    yayımlar, ``ui_routes.py`` ``unit`` okur. Onarım ortak dosyadadır
    (kayip-hibrit/yamalar/01-cad-plan-birimi.patch); burada aynı davranış plan
    kurucusunda verilir. Kusuru ``test_ui_hibrit_kayip.py`` açıkça tutar."""
    from hrma.export import motor_assembly as ma
    asil = ma.build_plan

    def sarili(*a, **k):
        p = asil(*a, **k)
        p.setdefault('unit', (p.get('units') or {}).get('length'))
        return p
    ma.build_plan = sarili
    yield
    ma.build_plan = asil


@pytest.fixture(scope='module')
def sayfa(tarayici):
    b, taban = tarayici
    s = b.new_page(viewport={'width': 1440, 'height': 900})
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: m.type == 'error' and 'HRMA ui' in m.text
         and s.hatalar.append(m.text))
    s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s.goto(taban + ADRES)
    s.wait_for_function(HAZIR)
    s.wait_for_load_state('networkidle')
    s.click('#hesapla')
    s.wait_for_function('window.currentResults && ' + BITTI, timeout=90000)
    s.wait_for_selector('#parca button', timeout=30000)
    yield s
    s.close()


@pytest.fixture(scope='module')
def yanit(sayfa):
    return sayfa.evaluate('window.currentResults')


def _tr(v, d):
    return f'{v:.{d}f}'.replace('.', ',')


def _gor(sayfa, g):
    sayfa.click(f'.gor a[href="#{g}"]')
    sayfa.wait_for_timeout(300)


def _bol(sayfa, k):
    _gor(sayfa, 'sonuc')
    sayfa.click(f'.kenar [data-bol="{k}"]')
    sayfa.wait_for_timeout(120)
    return sayfa.inner_text('.sbol')


def test_kunye_seridi_yanittan(sayfa, yanit):
    m, k = yanit['motor'], sayfa.inner_text('#kunye')
    ca = m['structural_analysis']['chamber_analysis']
    for metin in (_tr(m['thrust'] / 1000, 2) + ' kN', _tr(m['isp'], 1) + ' s',
                  _tr(m['total_impulse'] / 1000, 1) + ' kN·s',
                  _tr(m['c_star'], 1) + ' m/s',
                  _tr(m['mdot_total'], 3) + ' kg/s',
                  'Ø' + _tr(m['throat_diameter'] * 1000, 2) + ' mm',
                  _tr(m['burn_time'], 2) + ' s',
                  _tr(m['propellant_mass_loaded_kg'], 2) + ' kg',
                  _tr(ca['hoop_safety_factor'], 2)):
        assert metin in k, metin


def test_uyarilar_eski_sayfayla_ayni_kume(sayfa, yanit, tarayici):
    b, taban = tarayici
    e = b.new_page()
    e.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    e.goto(taban + '/hybrid')
    e.wait_for_load_state('networkidle')
    eski = e.evaluate(
        "y => { displayWarnings(collectResultWarnings(y), y.validation);"
        " return [...document.querySelectorAll('#warningsList .warning-text')]"
        ".map(x => x.textContent); }", yanit)
    e.close()
    yeni = sayfa.evaluate(
        "async y => (await import('/static/ui/js/hibrit/veri.js'))"
        '.modelKur(y, {}, null).UYAR.map(u => u.m)', yanit)
    assert eski and sorted(set(eski)) == sorted(yeni)


@pytest.mark.parametrize('oran', [0, 0.37, 1])
def test_zaman_surgusu_yanitin_ornegini_okur(sayfa, yanit, oran):
    _gor(sayfa, 'calisma')
    b = yanit['motor']['tank_blowdown']
    i = round(oran * (len(b['time_s']) - 1))
    sayfa.evaluate("i => { const r = document.querySelector('#zamanS');"
                   " r.value = i; r.dispatchEvent(new Event('input')); }", i)
    # tank okuması tank çiziminin yanında, ötekiler sürgü satırında
    z = sayfa.inner_text('#zaman').replace('\n', ' ') + sayfa.evaluate(
        "document.querySelector('#s5 svg').textContent")
    assert sayfa.inner_text('#zaman output') == _tr(b['time_s'][i], 2) + ' s'
    for metin in (_tr(b['thrust_N'][i], 0) + ' N',
                  _tr(b['chamber_pressure_bar'][i], 1) + ' bar',
                  _tr(b['of_ratio'][i], 2),
                  _tr(b['port_diameter_m'][i] * 1000, 2) + ' mm',
                  _tr(b['tank_pressure_bar'][i], 1) + ' bar'):
        assert metin in z, metin
    # kesitteki port ve tanktaki sıvı aynı ânın değeri
    kesit = sayfa.evaluate("document.querySelector('#s5 svg').textContent")
    assert 'Ø' + _tr(b['port_diameter_m'][i] * 1000, 2) + ' mm' in kesit
    s = b['oxidizer_inventory']
    t, x, y = b['time_s'][i], s['liquid_mass_time_s'], s['liquid_mass_kg']
    j = max(k for k in range(len(x)) if x[k] <= t)
    kg = y[j] if j == len(x) - 1 else \
        y[j] + (y[j + 1] - y[j]) * (t - x[j]) / (x[j + 1] - x[j])
    assert _tr(kg, 2) + ' kg' in kesit


def test_kesitteki_yakit_blogu_port_buyudukce_incelir(sayfa, yanit):
    _gor(sayfa, 'calisma')
    boy = "() => { const p = document.querySelector('[data-parca=fuel_grain]')"
    boy += "; return p ? p.getBBox().height : 0; }"
    git = ("i => { const r = document.querySelector('#zamanS'); r.value = i;"
           " r.dispatchEvent(new Event('input')); }")
    n = len(yanit['motor']['tank_blowdown']['time_s'])
    olcu = []
    for i in (0, n // 2, n - 1):
        sayfa.evaluate(git, i)
        olcu.append(sayfa.evaluate(boy))
    assert olcu[0] > olcu[1] > olcu[2] >= 0
    p = yanit['motor']['tank_blowdown']['port_diameter_m']
    d = yanit['motor']['grain_design']['grain_outer_diameter_mm'] / 1000
    assert olcu[1] / olcu[0] == pytest.approx(
        (d - p[n // 2]) / (d - p[0]), rel=0.05)


@pytest.mark.parametrize('k', ZORUNLU)
def test_her_blokta_hukum_cizim_ayrinti(sayfa, yanit, k):
    metin = _bol(sayfa, k)
    assert sayfa.inner_text('.sbol h2').strip(), k
    assert sayfa.locator('.sbol .graf > svg').count() == 1, k
    assert sayfa.locator('.sbol .bdl div').count() >= 2, k
    durum = sayfa.get_attribute('.sbol .hkm', 'data-durum')
    if durum == 'yok':
        assert 'Neden' in metin and len(sayfa.inner_text('.neden p')) > 30


def test_hesaplanmayan_blok_sayi_uydurmaz(sayfa, yanit):
    for k, blok in (('civata', 'closure_joint'),
                    ('atesleyici', 'igniter_sizing'),
                    ('besleme', 'feed_water_hammer')):
        b = yanit['motor'][blok]
        _bol(sayfa, k)
        yok = b['status'] == 'NOT_MODELLED'
        assert (sayfa.get_attribute('.sbol .hkm', 'data-durum') == 'yok') is yok
        if yok:
            assert sayfa.locator('.neden li').count() == \
                len(b['required_inputs'])


def test_yeni_bloklar_yalniz_yanitta_varsa(sayfa, yanit):
    kim = "document.querySelectorAll('.kenar [data-bol]')"
    _gor(sayfa, 'sonuc')
    var_ = sayfa.evaluate(f'[...{kim}].map(b => b.dataset.bol)')
    for k, blok in (('imalat', 'manufacturing_analysis'),
                    ('maliyet', 'cost_analysis'),
                    ('taneGeo', 'grain_geometry')):
        assert (k in var_) is (blok in yanit['motor'] or blok in yanit), k
    ek = {'manufacturing_analysis': {
            'status': 'ok', 'basis': 'test', 'parts': [
                {'id': 'H01', 'name': 'case_tube', 'material': 'ss_304',
                 'mass_kg': 2.5, 'stock': '4.5 in tube',
                 'operations': ['turn', '<b>bore</b>'], 'hours': 3.5}]},
          'cost_analysis': {
            'material_costs_usd': {'total_materials': 74.9},
            'manufacturing_costs_usd': {'total_manufacturing': 147.4},
            'cost_per_flight': {'recurring_cost_usd': 222.3}},
          'grain_geometry': {'status': 'ok', 'port_perimeter_mm': 250.7}}
    sonuc = sayfa.evaluate(
        "async ([y, ek]) => { const v = await import("
        "'/static/ui/js/hibrit/veri.js'), b = await import("
        "'/static/ui/js/hibrit/bolumler.js'), q = structuredClone(y);"
        " Object.assign(q.motor, ek); return b.bolumler(v.modelKur(q, {}, null))"
        ".flatMap(a => a[1]).map(x => [x.k, x.hukum, x.tablo && x.tablo.sat,"
        " x.satir]); }", [yanit, ek])
    s = {a[0]: a for a in sonuc}
    assert '3,5' in s['imalat'][1]
    assert s['imalat'][2][0][0] == 'Gövde borusu'
    assert '<b>bore</b>' in s['imalat'][2][0][4]      # metin, işaretleme değil
    assert '222' in s['maliyet'][1]
    assert any('250,70 mm' in str(r) for r in s['taneGeo'][3])


def test_fiyati_eksik_maliyete_toplam_denmez(sayfa, yanit):
    """v31/hibrit-imalat çıktısının biçimi: toplam boş, fiyatlanan ara toplam."""
    ek = {'cost_analysis': {
        'status': 'ok', 'complete': False,
        'material_costs_usd': {'total_materials': None,
                               'priced_subtotal_usd': 1847.13},
        'manufacturing_costs_usd': {
            'total_manufacturing': None,
            'priced_subtotals_usd': {'machining': 2509.11, 'welding': 262.77}},
        'cost_per_flight': {'recurring_cost_usd': None,
                            'priced_subtotal_usd': 4690.75,
                            'band_usd': {'low': 3686.35, 'high': 7681.01}},
        'not_priced': {'parts_not_drawn': ['H15'],
                       'missing_rates': [{'rate': 'fuel_batch_h'}]},
        'parts': [{'name': 'fuel_grain', 'material': 'htpb',
                   'material_usd': 37.53, 'work_usd': {'casting': None}}]}}
    b = sayfa.evaluate(
        "async ([y, ek]) => { const v = await import("
        "'/static/ui/js/hibrit/veri.js'), b = await import("
        "'/static/ui/js/hibrit/bolumler.js'), q = structuredClone(y);"
        " Object.assign(q.motor, ek); const x = b.bolumler(v.modelKur(q, {},"
        " null)).flatMap(a => a[1]).find(x => x.k === 'maliyet');"
        " return [x.hukum, x.alt, x.tablo.sat]; }", [yanit, ek])
    assert '4691' in b[0] and 'toplam değil' in b[0]
    assert '3686' in b[1] and '7681' in b[1] and '2 kalem' in b[1]
    assert b[2] == [['Yakıt bloğu', 'HTPB', '37,53', '–']]


def test_enjektor_hukmu_tipin_kendi_olculerinden(sayfa, yanit):
    """İğneli enjektörde eşdeğer delik sayısı değil iğne ve halka yazılır."""
    tip = {'pintle': ({'pintle_diameter': 14, 'gap': 0.8,
                       'annulus_bore_diameter': 15.6}, ('14,0', '0,80')),
           'swirl': ({'n_elements': 19, 'exit_orifice_diameter': 2.44},
                     ('19', '2,44')),
           'impingement': ({'n_pairs': 6, 'hole_diameter': 1.99},
                           ('6', '1,99')),
           'coaxial': ({'inner_jet_diameter': 5.11, 'annulus_gap': 0.77},
                       ('5,11', '0,77'))}
    for ad, (olcu, beklenen) in tip.items():
        hukum = sayfa.evaluate(
            "async ([y, ad, o]) => { const v = await import("
            "'/static/ui/js/hibrit/veri.js'), b = await import("
            "'/static/ui/js/hibrit/bolumler.js'), q = structuredClone(y);"
            " q.motor.injector_design.injector_type = ad; q.injector = o;"
            " return b.bolumler(v.modelKur(q, {}, null)).flatMap(a => a[1])"
            ".find(x => x.k === 'enjektor').hukum; }", [yanit, ad, olcu])
        for b in beklenen:
            assert b in hukum, (ad, hukum)


@pytest.mark.parametrize('gorunum', ['calisma', 'cad', 'ates', 'sonuc'])
def test_gorunumde_ham_deger_ya_da_anahtar_yok(sayfa, gorunum):
    _gor(sayfa, gorunum)
    metin = [sayfa.inner_text('#ekran')]
    if gorunum == 'sonuc':
        for k in sayfa.evaluate("[...document.querySelectorAll('.kenar "
                                "[data-bol]')].map(b => b.dataset.bol)"):
            metin.append(_bol(sayfa, k))
    for m in metin:
        for ham in ('undefined', 'NaN', '[object', 'Infinity', 'ui.', 'adv.',
                    'NOT_MODELLED'):
            assert ham not in m, (gorunum, ham, m[:120])
    assert sayfa.hatalar == []


def test_dil_degisince_ekran_yenilenir_sonuc_kalir(sayfa, yanit):
    _gor(sayfa, 'calisma')
    try:
        sayfa.evaluate("I18N.setLang('en')")
        sayfa.wait_for_timeout(700)
        assert 'Fuel grain' in sayfa.inner_text('.sol')
        assert '3.00 kN' in sayfa.inner_text('#kunye')
        assert sayfa.input_value('#thrust') == '3000'
        assert sayfa.evaluate('HibritProje.alanlar().plate_thickness') == 3
    finally:
        sayfa.evaluate("I18N.setLang('tr')")
        sayfa.wait_for_timeout(700)
    assert 'Yakıt bloğu' in sayfa.inner_text('.sol')


def test_girdi_degisince_sonuc_bayat_geri_al_ile_guncel(sayfa):
    _gor(sayfa, 'calisma')
    sayfa.evaluate("document.querySelector('[data-gr=tasarim]')"
                   ".getAttribute('aria-expanded') === 'true' ||"
                   " document.querySelector('[data-gr=tasarim]').click()")
    sayfa.locator('#thrust').click()
    sayfa.keyboard.press('ControlOrMeta+a')
    sayfa.keyboard.type('3500')
    sayfa.wait_for_selector('#bayat .bayatlik')
    assert 'İtki' in sayfa.inner_text('#bayat')
    sayfa.click('#bayat button')
    sayfa.wait_for_function("!document.querySelector('#bayat .bayatlik')")
    assert sayfa.input_value('#thrust') == '3000'


def test_enjektor_tipi_degisince_geri_al_dinamik_alanlari_da_getirir(sayfa):
    _gor(sayfa, 'calisma')
    once = sayfa.evaluate('JSON.stringify(getFormData())')
    sayfa.evaluate("document.querySelector('[data-gr=enjektor]').click()")
    sayfa.select_option('#injector_type', 'pintle')
    sayfa.wait_for_selector('#bayat .bayatlik')
    sayfa.click('#bayat button')
    sayfa.wait_for_function("!document.querySelector('#bayat .bayatlik')")
    assert sayfa.evaluate('JSON.stringify(getFormData())') == once


def test_istemci_denetimi_alani_adiyla_soyler(sayfa):
    """Kapalı gruptaki sınır dışı değer de yakalanır; istek gitmez."""
    _gor(sayfa, 'calisma')
    sayfa.evaluate("document.querySelector('[data-gr=arac]')"
                   ".getAttribute('aria-expanded') === 'true' &&"
                   " document.querySelector('[data-gr=arac]').click()")
    sayfa.evaluate("document.querySelector('#launch_angle').value = '120'")
    istek = []
    sayfa.on('request', lambda r: r.url.endswith('/calculate')
             and istek.append(r))
    sayfa.click('#hesapla')
    sayfa.wait_for_selector('#ret:not([hidden])')
    assert '120' in sayfa.inner_text('#ret') and istek == []
    assert sayfa.get_attribute('#launch_angle', 'aria-invalid') == 'true'
    assert sayfa.is_visible('#launch_angle')
    sayfa.evaluate("document.querySelector('#launch_angle').value = '90'")


def test_sunucu_reddi_adiyla_gorunur_eski_sonuc_kalir(sayfa):
    """Doyma basıncının altındaki kullanıcı tank basıncı: 422, adlı alan."""
    _gor(sayfa, 'calisma')
    sayfa.evaluate("document.querySelector('[data-gr=besleme]')"
                   ".getAttribute('aria-expanded') === 'true' ||"
                   " document.querySelector('[data-gr=besleme]').click()")
    sayfa.select_option('#tank_pressure_source', 'user')
    sayfa.fill('#tank_pressure', '40')
    sayfa.click('#hesapla')
    sayfa.wait_for_selector('#ret:not([hidden])', timeout=60000)
    sayfa.wait_for_function(BITTI)
    assert sayfa.get_attribute('#tank_pressure', 'aria-invalid') == 'true'
    assert len(sayfa.inner_text('#ret p')) > 40
    assert 'bayat' in sayfa.get_attribute('#ekran', 'class')
    assert '3,00 kN' in sayfa.inner_text('#kunye')
    sayfa.click('#bayat button')


def test_proje_kaydi_bilinmeyen_alanlari_korur(sayfa):
    """Aç → kaydet: 6-DOF ve zaman çözümlü kurulum ile sekmeler dosyada kalır."""
    dizin = pathlib.Path(os.environ['HRMA_PROJECTS_DIR'])
    once = json.loads((dizin / (AD + '.hrma')).read_text(encoding='utf-8'))
    _gor(sayfa, 'calisma')
    sayfa.click('.menu summary')
    sayfa.click('[data-is=farkli]')
    sayfa.fill('#projeAdi', 'Hibrit kopya')
    sayfa.click('.pen .dug.ana')
    sayfa.wait_for_function(
        "document.querySelector('.tost') &&"
        " document.querySelector('.tost').textContent.includes('Hibrit kopya')")
    d = json.loads((dizin / 'Hibrit kopya.hrma').read_text(encoding='utf-8'))
    assert d['motor_type'] == 'hybrid' and d['name'] == 'Hibrit kopya'
    assert d['inputs']['dynamic'] == once['inputs']['dynamic']
    assert d['inputs']['ui_state'] == once['inputs']['ui_state']
    eski, yeni = once['inputs']['fields'], d['inputs']['fields']
    for k, v in eski.items():
        if k not in ('initial_mass', 'tank_pressure'):  # hesaptan sonra dolar
            assert yeni[k] == v, k
    assert 'projeAdi' not in yeni
    r = d['results_summary']
    assert r['thrust_N'] == 3000 and r['isp_basis'] == 'sea_level'


@pytest.mark.parametrize('genislik', [1440, 1280, 720])
def test_tasma_ve_kucuk_yazi_yok(sayfa, genislik):
    olc = """() => { const k = new Set(); const t = document.createTreeWalker(
      document.querySelector('#ekran'), NodeFilter.SHOW_TEXT);
      while (t.nextNode()) { const e = t.currentNode.parentElement;
        if (!t.currentNode.nodeValue.trim() || !e.getClientRects().length)
          continue; const p = parseFloat(getComputedStyle(e).fontSize);
        if (p < 12) k.add(e.className + ':' + p + ':' +
          t.currentNode.nodeValue.trim().slice(0, 30)); }
      return [document.documentElement.scrollWidth - innerWidth, [...k]]; }"""
    try:
        sayfa.set_viewport_size({'width': genislik, 'height': 900})
        for g in ('calisma', 'cad', 'ates', 'sonuc'):
            _gor(sayfa, g)
            bol = [None] if g != 'sonuc' else ['genel', 'zaman', 'urunler',
                                               'tank', 'atesleyici', 'cea']
            for k in bol:
                if k:
                    sayfa.click(f'.kenar [data-bol="{k}"]')
                    sayfa.wait_for_timeout(100)
                tasma, kucuk = sayfa.evaluate(olc)
                assert tasma <= 0, (genislik, g, k, tasma)
                assert kucuk == [], (genislik, g, k)
    finally:
        sayfa.set_viewport_size({'width': 1440, 'height': 900})


def test_lox_tanki_hesaplanmayinca_tank_cizilmez(tarayici):
    """LOX: boşalma modeli yok. Kesitte tank ve sıvı sayısı görünmez, tank
    bölümü nedenini ve istenen girdiyi söyler; zaman serisi yine yanıttan."""
    b, taban = tarayici
    s = b.new_page(viewport={'width': 1440, 'height': 900})
    hatalar = []
    s.on('pageerror', lambda e: hatalar.append(str(e)))
    s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    try:
        s.goto(taban + ADRES)
        s.wait_for_function(HAZIR)
        s.wait_for_load_state('networkidle')
        s.evaluate("document.querySelector('[data-gr=itici]').click()")
        s.select_option('#oxidizer_type', 'lox')
        s.wait_for_load_state('networkidle')
        s.fill('#oxidizer_temp', '90')
        s.keyboard.press('Tab')
        s.fill('#of_ratio', '2.3')
        s.keyboard.press('Tab')
        s.wait_for_load_state('networkidle')
        s.click('#hesapla')
        s.wait_for_function('window.currentResults && ' + BITTI, timeout=90000)
        s.wait_for_selector('#parca button', timeout=30000)
        m = s.evaluate('window.currentResults.motor')
        assert m['tank_blowdown']['status'] == 'NOT_MODELLED'
        assert s.locator('#s5 [data-tank]').count() == 0
        assert 'Tank' not in s.inner_text('#zaman')
        i = len(m['port_history']['time']) - 1
        s.evaluate("i => { const r = document.querySelector('#zamanS');"
                   " r.value = i; r.dispatchEvent(new Event('input')); }", i)
        assert _tr(m['port_history']['port_diameter'][i] * 1000, 2) + ' mm' \
            in s.inner_text('#zaman')
        s.click('.gor a[href="#sonuc"]')
        s.click('.kenar [data-bol="tank"]')
        assert s.get_attribute('.sbol .hkm', 'data-durum') == 'yok'
        assert 'çalışma basıncı bilinmiyor' in s.inner_text('.neden')
        assert hatalar == []
    finally:
        s.close()


@pytest.mark.parametrize('bolum,yama,durum,iceren', [
    # 24 Ara 2026: üç denetimden yalnız biri okunuyor, kalan motora onay veriliyordu
    ('civata', {'closure_joint': {'status': 'modelled', 'bolt_count': 8, 'bolt_size': 'M8',
                                  'separation_factor': 6.26, 'separated': False,
                                  'proof_safety_factor': 1.004, 'overload_factor': 1.08,
                                  'joint_ok': False, 'flange_joint': {
                                      'smallest_that_passes': {'designation': '8 x M22 x 120 - 8.8'}}}},
     'uyari', ('flanş birleşimi denetiminde kalıyor', 'M22')),
    ('civata', {'closure_joint': {'status': 'modelled', 'bolt_count': 8, 'bolt_size': 'M22',
                                  'separation_factor': 6.26, 'proof_safety_factor': 1.2,
                                  'overload_factor': 1.2, 'joint_ok': True}},
     'tamam', ('kapağı tutuyor',)),
    ('civata', {'closure_joint': {'status': 'modelled', 'bolt_count': 8, 'bolt_size': 'M8',
                                  'separation_factor': 6.26, 'joint_ok': None}},
     'bilgi', ('denetlenmedi',)),
    ('atesleyici', {'igniter_sizing': {'status': 'modelled', 'safe_window': {
        'verdict': 'exceeds_window', 'requested_window_s': .5, 'max_delay_s': .0061}}},
     'uyari', ('Sert başlatma riski', '500', '6,1')),
    ('atesleyici', {'igniter_sizing': {'status': 'modelled', 'safe_window': {
        'verdict': 'within_window', 'requested_window_s': .005, 'max_delay_s': .0061}}},
     'bilgi', ('Ateşleyici hesaplandı',)),
    ('besleme', {'feed_water_hammer': {'status': 'modelled', 'oxidizer_line': {
        'status': 'ok', 'verdict': 'MARGINAL', 'pressure_rise_bar': 19.2,
        'design_peak_pressure_bar': 88.9, 'pipe_mawp_bar': 71.7, 'column_separation': True}}},
     'uyari', ('88,9', '71,7', 'kopuyor')),
    ('enjektor', {'injector_design': {'status': 'not_analyzed', 'reason': 'tank below chamber',
                                      'injection_pressure_drop_bar': 6.0}},
     'yok', ('boyutlandırılamadı',)),
])
def test_onay_yalniz_butun_denetimler_gecince(sayfa, bolum, yama, durum, iceren):
    o = sayfa.evaluate(
        "async ([ek, k]) => { const y = window.currentResults, v = await import("
        "'/static/ui/js/hibrit/veri.js'), b = await import("
        "'/static/ui/js/hibrit/bolumler.js'), q = structuredClone(y);"
        " Object.assign(q.motor, ek); const x = b.bolumler(v.modelKur(q, {}, null))"
        ".flatMap(a => a[1]).find(a => a.k === k);"
        " return x && { durum: x.durum, metin: [x.hukum, x.alt, x.neden].filter(Boolean).join(' | ') }; }",
        [yama, bolum])
    assert o['durum'] == durum, o
    for m in iceren:
        assert m in o['metin'], o


@pytest.mark.parametrize('chug,dongu,durum,iceren', [
    ({'status': 'OK', 'injector_dp_ratio': .68}, {'verdict': 'stable'}, 'tamam', 'kararlı.'),
    ({'status': 'MARGINAL', 'injector_dp_ratio': .17}, {'verdict': 'stable'}, 'uyari', 'payı ince (oran 0,17'),
    ({'status': 'OK', 'injector_dp_ratio': .2}, {'verdict': None}, 'bilgi', 'değerlendirilmedi'),
    ({'status': 'OK', 'injector_dp_ratio': .3}, {'verdict': 'unstable'}, 'uyari', 'payı yetmiyor'),
])
def test_besleme_dongusu_cozulmediyse_kararli_denmez(sayfa, chug, dongu, durum, iceren):
    o = sayfa.evaluate(
        "async ([c, l]) => { const v = await import('/static/ui/js/hibrit/veri.js'), b = await import("
        "'/static/ui/js/hibrit/bolumler.js'), q = structuredClone(window.currentResults);"
        " Object.assign(q.motor.acoustic_modes.stability_report.chug, c);"
        " q.motor.combustion_stability.chug_loop = l;"
        " const x = b.bolumler(v.modelKur(q, {}, null)).flatMap(a => a[1]).find(a => a.k === 'akustik');"
        " return { durum: x.durum, alt: x.alt }; }", [chug, dongu])
    assert o['durum'] == durum and iceren in o['alt'], o

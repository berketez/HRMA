"""Yük ve gövde görünümü gerçek tarayıcıda (/yeni/ucus, "Yük ve gövde").

Uçuş ve yük hesabı gerçekten koşar; ret, sunucu hatası ve bağlantı kopması
aynı uca verilen sahte yanıtla sınanır. Ekranın yazdığı her sayı, tarayıcının
aldığı ``structural_loads`` yanıtından okunup karşılaştırılır.
"""
import json
import re

import pytest

from .test_ui_ucus_govde import ALTI, ORNEK, SABIR_S

BOLUM = '.uc-ek[data-ek=yuk]'
HAZIR = ("() => { const e = document.querySelector('.yk-huk'); return !!e && "
         "!document.querySelector('[data-yk=durdur]') && "
         "!HRMAUcus.durum().kosuyor; }")
UCTU = ("() => { const d = HRMAUcus.durum(); return !d.kosuyor && "
        "(d.U.tam || d.U.tamNeden); }")

TASMA = """() => { const o = []; document.querySelectorAll('.yk *').forEach(e => {
  if (e.closest('svg') || e.matches('option,tr,thead,tbody') ||
      getComputedStyle(e).display === 'inline') return;
  if (e.scrollWidth > e.clientWidth + 1 && e.clientWidth)
    o.push(e.tagName + '.' + e.className + ' ' + e.textContent.slice(0, 40)); });
  const T = [...document.querySelectorAll('.yk-ciz text')].map(e =>
    [e.getBoundingClientRect(), e.textContent]).filter(q => q[1]);
  const s = document.querySelector('.yk-ciz').getBoundingClientRect();
  T.forEach(([a, m], i) => { if (a.left < s.left - 1 || a.right > s.right + 1)
    o.push('dışarıda: ' + m); T.slice(i + 1).forEach(([c, n]) => {
    if (a.left < c.right - 1 && c.left < a.right - 1 && a.top < c.bottom - 2 &&
        c.top < a.bottom - 2) o.push('üst üste: ' + m + ' / ' + n); }); });
  return o; }"""


class Uc:
    """6-DOF ucu: ``structural_loads``lı istekler kaydedilir; ``yanit``
    verilmişse sunucuya gitmeden o döner, ``'kes'`` bağlantıyı düşürür."""

    def __init__(self):
        self.istek, self.yanit = [], None

    def __call__(self, rota):
        g = json.loads(rota.request.post_data)
        if 'structural_loads' not in g:
            rota.continue_()
            return
        self.istek.append(g)
        if self.yanit is None:
            rota.continue_()
        elif self.yanit == 'kes':
            rota.abort()
        elif self.yanit == 'beklet':
            self.bekleyen = rota
        else:
            rota.fulfill(status=self.yanit[0], content_type='application/json',
                         body=json.dumps(self.yanit[1]))


def _ac(b, taban, tur, w=1440, h=900, dil='tr', gorunum=True):
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(
        f"if (!localStorage.getItem('hrma_lang')) "
        f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar, s.yukler, s.uc = [], [], Uc()
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('response', lambda r: s.yukler.append(r) if r.url.endswith(ALTI)
         and '"structural_loads"' in (r.request.post_data or '') else None)
    s.route('**' + ALTI, s.uc)
    s.goto(f'{taban}/yeni/ucus?project=' + ORNEK[tur].replace(' ', '%20'))
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)
    s.wait_for_function(UCTU, timeout=SABIR_S * 1000)
    if gorunum:
        s.click('.uc-gorn button[data-k=yuk]')
        _bekle(s)
    return s


def _bekle(s):
    s.wait_for_timeout(50)
    s.wait_for_function(HAZIR, timeout=SABIR_S * 1000)


def _m(s, q):
    return re.sub(r'\s+', ' ', s.locator(q).evaluate(
        'e => e instanceof SVGElement ? e.textContent : e.innerText')).strip()


def _yanit(s):
    return s.yukler[-1].json()['structural_loads']


def _nf(v, d, dil='tr'):
    t = f'{v:.{d}f}'.replace('-', '−')
    return t.replace('.', ',') if dil == 'tr' else t


def _emn(v, dil='tr'):
    return '> 100' if v >= 100 else _nf(v, 1 if v >= 10 else 2, dil)


@pytest.fixture(scope='module')
def kati(tarayici):
    s = _ac(*tarayici, 'solid')
    yield s
    assert s.hatalar == []
    s.context.close()


@pytest.fixture(autouse=True)
def _temiz(request):
    """Ortak sayfa her sınamaya varsayılan girdiler ve gerçek uçla girer."""
    yield
    if 'kati' not in request.fixturenames:
        return
    s = request.getfixturevalue('kati')
    s.uc.yanit = None
    if s.evaluate("window.I18N.lang") != 'tr':
        s.evaluate("window.I18N.setLang('tr')")
        s.wait_for_timeout(100)
    for a in ('cidar', 'yanal', 'kalinlik', 'hedef'):
        s.fill(f'.yk-gir [data-g={a}]', '')
    s.select_option('.yk-gir [data-g=yol]', 'auto')
    for a in ('govde', 'kanat'):
        s.select_option(f'.yk-gir [data-g={a}]', 'aluminum_6061')
    if s.locator('.yk[data-bayat]').count() or not s.locator(
            '.yk-ic').is_visible():
        s.click('.yk-gir button')
        _bekle(s)


def test_acilinca_hesaplar_hukum_yanitin_sayisidir(kati):
    """Görünüm açılınca hesap kendiliğinden koşar; hüküm cümlesi, tablo ve
    eğrinin en büyük değeri yanıtın sayılarıdır."""
    y = _yanit(kati)
    v = y['verdict']
    assert y['status'] == 'ok' and v['status'] == 'ok', v
    bas = _m(kati, '.yk-huk h3')
    assert f"emniyet {_emn(v['minimum_safety_factor'])} (hedef " \
           f"{_emn(v['target'])})" in bas, bas
    assert bas.startswith('Araç dayanır')
    for p in y['motor']['parts']:
        sat = _m(kati, f".yk-tab tr[data-id={p['id']}]")
        assert _emn(p['safety_factor_combined']) in sat, sat
    f = y['fins']
    assert _emn(f['flutter_safety_factor']) in _m(
        kati, '.yk-tab tr[data-id=flutter]')
    en = max(y['envelope']['moment_Nm'])
    x = y['x_m'][y['envelope']['moment_Nm'].index(en)]
    d = 0 if en >= 100 else 1 if en >= 10 else 2 if en >= 1 else 3
    assert _m(kati, '[data-o=moment_Nm]') == \
        f'en büyük {_nf(en, d)} N·m, {_nf(x, 2)} m’de'


def test_yuk_hali_secilince_isaretli_egri_ve_kosullari(kati):
    y = _yanit(kati)
    c = next(q for q in y['cases'] if q['id'] == 'rail_exit')
    kati.click('.yk-hal button[data-k=rail_exit]')
    kos = _m(kati, '.yk-kos')
    assert kos.startswith(f"Ray çıkışı: {_nf(c['time_s'], 2)} s")
    assert f"hücum açısı {_nf(c['alpha_deg'], 1)}°" in kos
    P = y['axial_N']['rail_exit']
    j = max(range(len(P)), key=lambda i: abs(P[i]))
    assert P[j] < 0 and '−' in _m(kati, '[data-o=axial_N]')
    # imleç: üç eğri aynı istasyonu okur
    k = kati.locator('.yk-ciz').bounding_box()
    kati.mouse.move(k['x'] + k['width'] * .5, k['y'] + 60)
    oku = [_m(kati, f'[data-o={e}]') for e in ('moment_Nm', 'shear_N',
                                               'axial_N')]
    yer = {re.search(r', ([\d,]+) m’de', o).group(1) for o in oku}
    assert len(yer) == 1, oku
    kati.mouse.move(5, 5)
    kati.click('.yk-hal button[data-k=zarf]')


def test_arac_ile_egriler_ayni_x_ekseninde(kati):
    """Kuyruk ucu ile eğrinin son noktası aynı ekran sütunundadır."""
    r = kati.evaluate("""() => { const s = document.querySelector('.yk-ciz svg'),
      k = +s.dataset.kx, l = +s.dataset.l, b = q =>
        document.querySelector(q).getBBox(); const g = b('.yk-ciz [data-p=govde]'),
      e = b('.yk-ciz [data-e=moment_Nm]'); return {l, k, g: [g.x, g.x + g.width],
      e: [e.x, e.x + e.width]}; }""")
    L = _yanit(kati)['x_m'][-1]
    for a, z in (r['g'], r['e']):
        assert abs(a - r['l']) < 1.0
        assert abs(z - (r['l'] + L * r['k'])) < 1.0


def test_girdi_degisince_eski_sonuc_bayat_istek_yeni_govde(kati):
    n = len(kati.uc.istek)
    kati.fill('.yk-gir [data-g=yanal]', '3')
    kati.fill('.yk-gir [data-g=kalinlik]', '4.5')
    kati.fill('.yk-gir [data-g=hedef]', '2')
    kati.select_option('.yk-gir [data-g=kanat]', 'al_7075_t6')
    assert kati.locator('.yk[data-bayat]').count() == 1
    assert 'önceki hesabındır' in _m(kati, '.yk-ned')
    assert len(kati.uc.istek) == n          # yazarken istek gitmez
    kati.press('.yk-gir [data-g=yanal]', 'Enter')
    _bekle(kati)
    assert len(kati.uc.istek) == n + 1
    g = kati.uc.istek[-1]
    b = g['structural_loads']
    assert b['user_lateral_load_g'] == 3
    assert b['fins'] == {'material': 'al_7075_t6', 'thickness_mm': 4.5}
    assert b['airframe'] == {
        'material': 'aluminum_6061', 'wall_thickness_mm': None,
        'design_safety_factor': 2, 'load_path': 'auto'}
    assert b['motor']['motor_type'] == 'solid' and b['motor']['results']
    # gövdenin gerisi uçan isteğin kendisidir
    uc = kati.evaluate('HRMAUcus.durum().U.tamGovde')
    assert {k: v for k, v in g.items() if k != 'structural_loads'} == uc
    assert kati.locator('.yk[data-bayat]').count() == 0
    y = _yanit(kati)
    assert y['fins']['thickness_mm'] == 4.5 and y['fins']['target'] == 2
    sat = _m(kati, '.yk-tab tr[data-id=flutter]')
    assert '4,5 mm' in sat and 'sizin değeriniz' in sat
    assert kati.locator('.yk-hal button[data-k=user_lateral]').count() == 1


@pytest.mark.parametrize('kod, govde, beklenen', [
    (422, {'status': 'error', 'error': 'invalid_structural_loads',
           'message': 'The structural load request is not valid.',
           'invalid_fields': [
               {'field': 'structural_loads.fins.thickness_mm',
                'reason': 'out_of_range', 'minimum': 0.05,
                'maximum': 500.0}]},
     'Kanat kalınlığı 0,05 ile 500 mm arasında olmalı.'),
    (200, {'status': 'success', 'structural_loads': {
        'status': 'not_evaluated', 'reason': 'invalid_input',
        'invalid_fields': [
            {'field': 'structural_loads.user_lateral_load_g',
             'reason': 'out_of_range', 'minimum': 0.0, 'maximum': 50.0}]}},
     'Yanal ivme sıfırdan büyük, en çok 50 g olmalı.'),
    (500, None, 'Sunucu sonuç vermedi (HTTP 500).'),
    ('kes', None, 'Sunucuya ulaşılamadı.')])
def test_hata_iletisi_okunur(kati, kod, govde, beklenen):
    kati.uc.yanit = 'kes' if kod == 'kes' else (kod, govde)
    kati.fill('.yk-gir [data-g=kalinlik]', '900')
    kati.click('.yk-gir button')
    _bekle(kati)
    metin = _m(kati, '.yk')
    assert beklenen in metin, metin[:400]
    assert not re.search(r'structural_loads|invalid_|undefined|NaN|\[object',
                         metin)
    if govde:
        alan = 'kalinlik' if kod == 422 else 'yanal'
        assert kati.get_attribute(f'.yk-gir [data-g={alan}]',
                                  'aria-invalid') == 'true'
    # ileti ekranın dilindedir; alan düzeltilince gider
    kati.evaluate("window.I18N.setLang('en')")
    kati.wait_for_timeout(150)
    assert beklenen not in _m(kati, '.yk') and not re.search(
        'sunucu|olmalı|Sunucu', _m(kati, '.yk-huk') + _m(kati, '.yk-gir'))
    kati.evaluate("window.I18N.setLang('tr')")
    kati.wait_for_timeout(150)
    assert beklenen in _m(kati, '.yk')
    kati.fill('.yk-gir [data-g=kalinlik]', '')
    assert beklenen not in _m(kati, '.yk')


def test_hesaplanamayan_yuk_nedenini_yazar(kati):
    kati.uc.yanit = (200, {'status': 'success', 'structural_loads': {
        'status': 'not_evaluated', 'reason': 'centre_of_gravity_entered_by_user',
        'reason_detail': {'code': 'centre_of_gravity_entered_by_user',
                          'params': {'flight_x_cg_m': 0.9,
                                     'layout_x_cg_m': 0.6783}, 'text': 'x'},
        'cases': [], 'x_m': [], 'verdict': {'status': 'not_evaluated'}}})
    kati.fill('.yk-gir [data-g=yanal]', '1')
    kati.click('.yk-gir button')
    _bekle(kati)
    assert _m(kati, '.yk-huk h3') == 'Yükler hesaplanamadı'
    assert 'elle girdiniz (0,90 m)' in _m(kati, '.yk-ned')
    assert not kati.locator('.yk-ic').is_visible()


def _boru(durum, sf):
    """Yanıtın gövde borusu bloğu (biçim: airframe_strength.evaluate)."""
    return {
        'status': durum, 'reason': None, 'material': 'al_6061_t6',
        'material_key': 'aluminum_6061', 'wall_thickness_mm': 0.8,
        'wall_source': 'entered', 'minimum_safety_factor': sf, 'target': 1.4,
        'governing': 'buckling', 'governing_x_m': 0.42,
        'governing_case': 'max_q_alpha', 'tube_mass_kg': 0.9,
        'segments': [{'x0_m': 0.1, 'x1_m': 0.504}],
        'mass_check': {'entered_airframe_kg': 0.7, 'tube_kg': 0.9,
                       'fins_kg': 0.49, 'ok': False},
        'sections': [{'x0_m': 0.1, 'x1_m': 0.504, 'case': 'max_q_alpha',
                      'axial_stress_MPa': -12.34, 'bending_stress_MPa': 5.6,
                      'shear_stress_MPa': .1, 'von_mises_MPa': 17.9,
                      'yield_safety_factor': 15.4,
                      'buckling': {'safety_factor': sf}}]}


@pytest.mark.parametrize('durum, sf, ton, bas', [
    ('fails', 0.834, 'kotu', 'Araç dayanmaz: emniyet 0,83 (hedef 1,40), '
     'gövde borusunda, burundan 0,42 m’de, en büyük hava yükünde'),
    # hedefin hemen altındaki sayı hedefe yuvarlanmaz
    ('below_target', 1.3976, 'uyari', 'Hedefin altında: emniyet 1,397 '
     '(hedef 1,40), gövde borusunda, burundan 0,42 m’de, en büyük hava '
     'yükünde')])
def test_dayanmayan_govde(kati, durum, sf, ton, bas):
    y = json.loads(json.dumps(_yanit(kati)))
    assert y['status'] == 'ok'
    y['airframe'] = _boru(durum, sf)
    y['verdict'] = {'status': durum, 'reason': None, 'where': 'airframe',
                    'case': 'max_q_alpha', 'minimum_safety_factor': sf,
                    'target': 1.4, 'not_evaluated_parts': []}
    y['warnings'] = [
        {'code': 'wall_below_required', 'severity': 'critical',
         'params': {'entered_mm': 0.8, 'required_mm': 1.13}},
        *({'code': 'aero_heating_above_material_limit', 'severity': 'warning',
           'params': {'part': p, 'mach': 3.3, 'total_temperature_K': 689,
                      'limit_K': 477.0, 'material': 'Aluminum 6061-T6'}}
          for p in ('airframe', 'fins'))]
    kati.uc.yanit = (200, {'status': 'success', 'structural_loads': y})
    kati.fill('.yk-gir [data-g=cidar]', '0.8')
    kati.click('.yk-gir button')
    _bekle(kati)
    assert _m(kati, '.yk-huk h3') == bas
    assert kati.get_attribute('.yk-huk', 'data-ton') == ton
    assert 'hedef için en az 1,13 mm gerekir' in _m(kati, '.yk-ned')
    sat = _m(kati, '.yk-tab tr[data-id=airframe]')
    assert 'Alüminyum 6061-T6, 0,8 mm (sizin değeriniz)' in sat
    assert 'kabuk burkulması' in sat and '0,42 m' in sat
    assert kati.locator('.yk-tab tr[data-id=airframe] .yk-is').count() == 1
    # en zayıf yer çizimde, eğrilerin ekseninde
    assert float(kati.get_attribute('.yk-ciz [data-p=zayif]', 'data-x')) == .42
    kati.click('.yk-kes summary')
    assert '−12,3 5,6 17,9 15,4' in _m(kati, '.yk-kes tbody')
    ktl = _m(kati, '.yk-ktl')
    assert ktl == 'Gövde borusu 0,90 kg. Kanatlar 0,49 kg. Uçan gövde ' \
                  'kütlesinden (0,70 kg) ağır.'
    # yalnız parçası ayrı iki uyarı tek cümledir
    dik = _m(kati, '.yk-dik ul')
    assert dik.startswith('Gövde borusu, Kanatlar: Mach 3,30 hızda hava 689 K')
    assert dik.count('689') == 1
    assert kati.evaluate(TASMA) == []


def test_yanal_yuk_sinanmadiysa_hukum_yok(kati):
    y = json.loads(json.dumps(_yanit(kati)))
    y['verdict'].update(status='not_evaluated', reason='no_lateral_load')
    y['warnings'] = [{'code': 'no_lateral_load', 'severity': 'critical',
                      'params': {'max_lateral_g': 0.034}}]
    kati.uc.yanit = (200, {'status': 'success', 'structural_loads': y})
    kati.fill('.yk-gir [data-g=hedef]', '1.6')
    kati.click('.yk-gir button')
    _bekle(kati)
    assert _m(kati, '.yk-huk h3') == 'Hüküm yok: yanal yük sınanmadı'
    ned = _m(kati, '.yk-ned')
    assert '(en büyük yanal ivme 0,03 g)' in ned
    assert f"en düşük emniyet {_emn(y['verdict']['minimum_safety_factor'])}" \
        in ned
    assert kati.get_attribute('.yk-huk', 'data-ton') == 'uyari'


def test_durdurulan_hesap_sonradan_ekrana_dusmez(kati):
    kati.uc.yanit = 'beklet'
    onceki = _m(kati, '.yk-huk h3')
    kati.fill('.yk-gir [data-g=yanal]', '2')
    kati.click('.yk-gir button')
    kati.wait_for_selector('[data-yk=durdur]')
    assert _m(kati, '.yk-huk h3') == 'Yükler hesaplanıyor'
    kati.click('[data-yk=durdur]')
    kati.wait_for_timeout(150)
    assert _m(kati, '.yk-huk h3') == onceki
    assert kati.locator('.yk[data-bayat]').count() == 1


def test_dil_degisince_girdi_ve_sonuc_kalir(kati):
    kati.fill('.yk-gir [data-g=yanal]', '1.5')
    kati.click('.yk-gir button')
    _bekle(kati)
    n, y = len(kati.uc.istek), _yanit(kati)
    kati.evaluate("window.I18N.setLang('en')")
    kati.wait_for_timeout(300)
    assert len(kati.uc.istek) == n
    assert kati.input_value('.yk-gir [data-g=yanal]') == '1.5'
    v, bas = y['verdict'], _m(kati, '.yk-huk h3')
    assert f"{_emn(v['minimum_safety_factor'], 'en')} (target" in bas, bas
    metin = _m(kati, '.yk')
    assert not re.search('[ğşıİ]', metin), re.findall(r'\S*[ğşıİ]\S*', metin)
    assert 'ui.yuk.' not in metin


def test_ucusun_kendisi_gecersizse_hukum_yesil_degil(kati):
    """Yükler geçersiz sayılan uçuştan geliyorsa "dayanır" yeşil görünmez ve
    uçuşun hükmü cümlede yazar."""
    assert kati.get_attribute('.yk-huk', 'data-ton') == 'iyi'
    kati.evaluate("() => { const S = HRMAUcus.durum().U.tam.summary; "
                  "S.stable = false; HRMAUcus.gorunum('yuk'); }")
    try:
        assert kati.get_attribute('.yk-huk', 'data-ton') == 'uyari'
        assert _m(kati, '.yk-ned').startswith(
            'Uçuşun kendisinde sorun var: Kararsız')
    finally:
        kati.evaluate("() => { const S = HRMAUcus.durum().U.tam.summary; "
                      "S.stable = true; HRMAUcus.gorunum('yuk'); }")


def test_acik_ayrinti_girdi_yazilirken_kapanmaz(kati):
    kati.click('.yk-ay details:first-child summary')
    kati.fill('.yk-gir [data-g=yanal]', '7')
    assert kati.locator('.yk-ay details:first-child[open]').count() == 1
    kabul = _m(kati, '.yk-ay details:first-child')
    assert 'mesnetsiz bir kiriştir' in kabul


def test_soldaki_arac_degisince_once_ucur(kati):
    """Uçuş girdisi değişince yükler önceki uçuşundur: düğme Uçur olur,
    uçuş bitince yükler kendiliğinden yeniden hesaplanır."""
    n = len(kati.uc.istek)
    eski = kati.input_value('#sd_payload_m')
    kati.fill('#sd_payload_m', '3.5')
    kati.wait_for_selector('.yk[data-bayat]')
    assert 'önceki uçuşundur' in _m(kati, '.yk-ned')
    assert kati.is_disabled('.yk-gir button')
    kati.click('.yk-dg [data-is=ucur]')
    kati.wait_for_function(UCTU, timeout=SABIR_S * 1000)
    _bekle(kati)
    assert len(kati.uc.istek) == n + 1
    assert kati.uc.istek[-1]['payload_mass'] == 3.5
    assert kati.locator('.yk[data-bayat]').count() == 0
    kati.fill('#sd_payload_m', eski)
    kati.click('.uc>.sol [data-is=ucur]')
    kati.wait_for_timeout(100)
    kati.wait_for_function(UCTU, timeout=SABIR_S * 1000)
    _bekle(kati)


def test_ucus_yokken_yonlendirir(tarayici):
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.route('**' + ALTI, lambda r: r.fulfill(
        status=503, content_type='application/json',
        body='{"status":"error","error":"kesildi"}'))
    s.goto(f"{taban}/yeni/ucus?project=" + ORNEK['solid'].replace(' ', '%20'))
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)
    s.wait_for_function(UCTU, timeout=SABIR_S * 1000)
    s.click('.uc-gorn button[data-k=yuk]')
    assert _m(s, '.yk-huk h3') == 'Önce aracı uçurun'
    assert s.locator('.yk-dg [data-is=ucur]').is_visible()
    assert not s.locator('.yk-gir').is_visible()
    c.close()


def test_projeye_kaydedilir_acilinca_doner(tarayici):
    b, taban = tarayici
    s = _ac(b, taban, 'solid')
    s.fill('.yk-gir [data-g=yanal]', '4')
    s.fill('.yk-gir [data-g=kalinlik]', '3.2')
    s.select_option('.yk-gir [data-g=kanat]', 'al_2024_t3')
    s.click('.ust details.menu summary')
    s.click('.ust [data-is=kaydet]')
    s.wait_for_selector('.tost:not([hidden])')
    s.context.close()
    s = _ac(b, taban, 'solid')
    assert s.input_value('.yk-gir [data-g=yanal]') == '4'
    assert s.input_value('.yk-gir [data-g=kalinlik]') == '3.2'
    assert s.input_value('.yk-gir [data-g=kanat]') == 'al_2024_t3'
    blok = s.uc.istek[0]['structural_loads']
    assert blok['user_lateral_load_g'] == 4
    assert blok['fins'] == {'material': 'al_2024_t3', 'thickness_mm': 3.2}
    assert s.hatalar == []
    s.context.close()


def test_malzeme_listesi_sunucunun_listesidir(kati):
    from hrma.analysis.airframe_strength import available_materials
    kati.wait_for_function(
        "document.querySelectorAll('.yk-gir [data-g=govde] option').length > 1")
    for a in ('govde', 'kanat'):
        l = kati.locator(f'.yk-gir [data-g={a}] option').evaluate_all(
            'l => l.map(o => [o.value, o.textContent])')
        assert sorted(q[0] for q in l) == sorted(
            m['id'] for m in available_materials())
        assert ['aluminum_6061', 'Alüminyum 6061-T6'] in l


def test_butun_kodlarin_iki_dilde_metni_var(kati):
    """Hesap modüllerinin neden, uyarı, kabul ve sınır kodlarının hepsi
    sözlüktedir: Türkçe ekranda sunucunun İngilizce cümlesi görünmez."""
    import inspect
    from hrma.analysis import (airframe_strength as af,
                               motor_lateral_strength as ml,
                               vehicle_loads as vl)
    kaynak = inspect.getsource(af)
    ister = {f'n.{k}' for k in vl._REASONS}
    ister |= {f'm.{k}' for k in vl.NOT_MODELLED}
    ister |= {f'm.{k}' for k in (*af.NOT_MODELLED, *ml.NOT_MODELLED)}
    ister |= {f'n.{k}' for k in re.findall(r"_failed\('(\w+)'", kaynak)}
    ister |= {f'u.{k}' for k in re.findall(r"_warn\(\s*'(\w+)'", kaynak)}
    yuk = inspect.getsource(vl)
    ister |= {f'u.{k}' for k in re.findall(
        r"_msg\(\s*'(\w+)'", yuk.split('def _warnings')[1].split(
            'def _assumptions')[0])}
    ister |= {f'k.{k}' for k in re.findall(
        r"_msg\(\s*'(\w+)'", yuk.split('def _assumptions')[1].split(
            '\ndef ')[0])}
    # motorun kodları önek almaz: hangi türde olursa olsun bir metni olmalı
    motor = sorted(ml.TEXTS)
    eksik = kati.evaluate("""([l, m]) => { const w = {}; return fetch(
      '/static/ui/i18n/i18n_ui_yuk.js').then(r => r.text()).then(t => {
        new Function('window', t)(w); const d = w.__I18N_PENDING[0];
        return m.filter(k => !['n', 'u', 'm', 'k', 'no'].some(t =>
          d.tr[`ui.yuk.${t}.${k}`])).concat(l.filter(k =>
          !d.en['ui.yuk.' + k] || !d.tr['ui.yuk.' + k] || (k !== 'k.load_path' && d.en['ui.yuk.' + k] ===
            d.tr['ui.yuk.' + k]))); }); }""",
                          [sorted(ister), motor])
    assert eksik == []
    assert len(ister) + len(motor) > 90


@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w, h', [(1280, 720), (1440, 900), (1920, 1080)])
def test_tasma_ve_ust_uste_yazi_yok(kati, dil, w, h):
    kati.evaluate(f"window.I18N.setLang('{dil}')")
    kati.set_viewport_size({'width': w, 'height': h})
    kati.wait_for_timeout(250)
    try:
        for k in ('zarf', 'max_q_alpha', 'max_axial'):
            kati.click(f'.yk-hal button[data-k={k}]')
            assert kati.evaluate(TASMA) == []
        assert kati.evaluate("(e => e.scrollWidth <= e.clientWidth)"
                             f"(document.querySelector('{BOLUM}'))")
    finally:
        kati.click('.yk-hal button[data-k=zarf]')
        kati.set_viewport_size({'width': 1440, 'height': 900})

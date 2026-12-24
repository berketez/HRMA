"""Sıvı formunun ek alanları ve Sonuç ekranının astar ömrü düğmesi (3.1.0, E4).

Hepsi gerçek sunucuya karşı koşar: motor hesabı, tank dosyası okuyucusu ve
``/api/liner-life`` gerçektir; yalnız gövde yakalayan testte istek kesilir.
"""
import json
import math
import re
from pathlib import Path
from urllib.parse import quote

import pytest

ORNEK = '/yeni/sivi?project=' + quote('Example Liquid LOX-RP1 25kN')
HAZIR = "document.documentElement.dataset.hazir === '1'"
BITTI = "window.currentResults && !document.querySelector('#hesapla').disabled"
EK = ('cooling_channel_width', 'coolant_velocity_target', 'tank_geometries')


def _profil_csv(R, H, n=12):
    """Tek parça iç profil: elips başlıklar + silindir, alt kutuptan üste (m)."""
    a = R / 2
    alt = [(R * math.sin(math.pi / 2 * i / n),
            a - a * math.cos(math.pi / 2 * i / n)) for i in range(n + 1)]
    return 'r,z\n' + '\n'.join(
        f'{r:.6f},{z:.6f}' for r, z in alt + [(r, H - z)
                                               for r, z in reversed(alt)])


def _ac(tarayici, dil='tr', yol=ORNEK, hesapla=True):
    b, taban = tarayici
    s = b.new_page(viewport={'width': 1440, 'height': 900})
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s.goto(taban + yol)
    s.wait_for_function(HAZIR)
    s.wait_for_load_state('networkidle')
    if hesapla:
        _hesapla(s)
    return s


def _hesapla(s):
    s.click('#hesapla')
    s.wait_for_function(BITTI, timeout=120000)
    s.wait_for_load_state('networkidle')


def _grup(s, k):
    if s.get_attribute(f'[data-gr={k}]', 'aria-expanded') != 'true':
        s.click(f'[data-gr={k}]')


def _govde(s):
    """Hesapla'nın gönderdiği metin; hesap koşmaz (istek kesilir)."""
    yakalanan = []

    def tut(r):
        yakalanan.append(r.request.post_data)
        r.abort()
    s.route('**/calculate_liquid', tut)
    s.click('#hesapla')
    s.wait_for_function("!document.querySelector('#hesapla').disabled")
    s.unroute('**/calculate_liquid')
    assert len(yakalanan) == 1
    return yakalanan[0]


def _sayi(metin):
    return float(metin.replace('\u202f', '').replace(',', '.'))


@pytest.fixture(scope='module')
def sayfa(tarayici):
    s = _ac(tarayici)
    yield s
    s.close()


def test_bos_alan_govdeye_girmez_dolu_alan_sayi_olarak_girer(tarayici):
    s = _ac(tarayici, hesapla=False)
    _grup(s, 'sogutma')
    s.fill('#cooling_channel_width', '')        # örnek 2,0 mm taşır (3.1.0)
    bos = _govde(s)
    assert not [k for k in EK if k in json.loads(bos)]
    s.fill('#cooling_channel_width', '1.5')
    s.fill('#coolant_velocity_target', '12')
    dolu = json.loads(_govde(s))
    assert (dolu['cooling_channel_width'], dolu['coolant_velocity_target']) \
        == (1.5, 12)
    # başka soğutma tipinde alanlar görünmez ve gönderilmez
    s.select_option('#cooling_type', 'ablative')
    assert not s.is_visible('#cooling_channel_width')
    assert not [k for k in EK if k in json.loads(_govde(s))]
    s.select_option('#cooling_type', 'regenerative')
    s.fill('#cooling_channel_width', '')
    s.fill('#coolant_velocity_target', '')
    assert _govde(s) == bos
    assert s.hatalar == []
    s.close()


def test_ipucu_motorun_secimini_yanittan_soyler(tarayici):
    s = _ac(tarayici, hesapla=False)
    _grup(s, 'sogutma')
    s.fill('#cooling_channel_width', '')        # örnek 2,0 mm taşır (3.1.0)
    # hesap yokken sayı yazılmaz
    assert s.locator('small[data-secim]').count() == 0
    assert not s.get_attribute('#cooling_channel_width', 'placeholder')
    _hesapla(s)
    c = s.evaluate('window.currentResults.cooling_system')
    notlar = s.locator('[data-al=cooling_channel_width] small[data-secim]')
    w = re.search(r'[\d,]+', notlar.inner_text()).group()
    assert _sayi(w) == pytest.approx(c['channel_width_mm'])
    hiz = s.locator('[data-al=coolant_velocity_target] small[data-secim]'
                    ).inner_text()
    assert f"{c['coolant_velocity']:.1f}".replace('.', ',') + ' m/s' in hiz
    assert f"{c['channel_height_mm']:.2f}".replace('.', ',') + ' mm' in hiz
    # değeri kullanıcı verdiyse "HRMA seçer" cümlesi kalkar, yanıt değişir
    s.fill('#cooling_channel_width', '1.5')
    _hesapla(s)
    assert notlar.count() == 0
    assert s.evaluate('window.currentResults.cooling_system'
                      '.channel_width_mm') == pytest.approx(1.5)
    s.close()


def test_tank_dosyasi_motora_girer_kaydedilir_ve_geri_gelir(tarayici, tmp_path):
    s = _ac(tarayici)
    eski = s.evaluate('window.currentResults.propellant_tanks')
    dosya = tmp_path / 'tankim.csv'
    dosya.write_text(_profil_csv(.26, 1.35))
    _grup(s, 'besleme')
    s.click('.tk-d:not(#electricDrivePresetBtn)')   # birim seçilmeden dosya açılmaz
    assert s.get_attribute('[data-tank-durum]', 'data-tank-durum') == 'ret'
    s.select_option('[data-tank-birim]', 'm')
    s.set_input_files('[data-tank-dosya]', str(dosya))
    s.wait_for_selector('[data-tank-durum=tamam]')
    satir = s.inner_text('[data-tank=oksitleyici]')
    assert 'tankim.csv' in satir and 'Ø520 × 1350 mm' in satir
    g = json.loads(_govde(s))['tank_geometries']['oksitleyici']
    assert set(g) == {'profil_rz_m', 'dosya_adi', 'sha256', 'sebep'}
    _hesapla(s)
    y = s.evaluate('window.currentResults.propellant_tanks')
    assert y['oxidizer_tank']['dimensions']['head_type'] == 'profile'
    assert y['oxidizer_tank']['dimensions']['diameter'] == pytest.approx(520)
    assert y['fuel_tank'] == eski['fuel_tank']
    # kaydet → yeniden aç: tank projeyle gelir, gövde aynı kalır
    s.evaluate("() => { document.querySelector('.menu').open = true; }")
    s.click('[data-is=farkli]')
    s.fill('.pen input', 'E4 tank denemesi')
    s.click('.pen .dug.ana')
    s.wait_for_function("location.search.includes('E4%20tank')")
    t = _ac(tarayici, yol='/yeni/sivi?project=' + quote('E4 tank denemesi'),
            hesapla=False)
    _grup(t, 'besleme')
    assert 'tankim.csv' in t.inner_text('[data-tank=oksitleyici]')
    assert json.loads(_govde(t))['tank_geometries']['oksitleyici'] == g
    t.click('.tk-k')
    assert 'tank_geometries' not in json.loads(_govde(t))
    assert s.hatalar == t.hatalar == []
    s.close()
    t.close()


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_reddedilen_tank_dosyasinin_nedeni_yazar(tarayici, tmp_path, dil):
    s = _ac(tarayici, dil=dil, hesapla=False)
    dosya = tmp_path / 'bozuk.csv'
    dosya.write_text('r,z\n0,0\n0.2,0.1\n')
    _grup(s, 'besleme')
    s.select_option('[data-tank-birim]', 'mm')
    s.set_input_files('[data-tank-dosya]', str(dosya))
    s.wait_for_selector('[data-tank-durum=ret]')
    m = s.inner_text('[data-tank-durum]')
    assert {'tr': 'Profilde 2 nokta var', 'en': 'The profile has 2 points'
            }[dil] in m, m
    assert 'tank_geometries' not in json.loads(_govde(s))
    s.close()


def _yapi(s):
    s.click('.gor a[href="#sonuc"]')
    s.click('.kenar [data-bol=yapi]')
    s.wait_for_selector('[data-omur-hesapla]')


@pytest.mark.parametrize('dil', ['en', 'tr'])
def test_422_sunucunun_cumlesi_gorunur(tarayici, dil):
    s = _ac(tarayici, dil=dil)
    _yapi(s)
    s.locator('.om-v summary').click()
    s.fill('[data-om=ignition_ramp_s]', '-1')
    with s.expect_response('**/api/liner-life') as r:
        s.click('[data-omur-hesapla]')
    assert r.value.status == 422
    j = r.value.json()
    s.wait_for_selector('.om-r')
    m = s.inner_text('.om-r')
    beklenen = j['message'] if dil == 'en' else \
        'Bu girdiler pozitif sayı olmalı.'
    assert beklenen in m, m
    assert s.get_attribute('[data-om=ignition_ramp_s]', 'aria-invalid') == 'true'
    assert s.locator('[data-omur]').count() == 0
    # kanala sığmayan köşe yarıçapı: çözücünün kendi reddi
    s.fill('[data-om=ignition_ramp_s]', '')
    s.fill('[data-om=channel_corner_radius_mm]', '5')
    with s.expect_response('**/api/liner-life') as r:
        s.click('[data-omur-hesapla]')
    assert r.value.status == 422
    s.wait_for_function("document.querySelector('.om-r')")
    assert {'tr': 'Köşe yarıçapı kanala sığmıyor', 'en':
            'The corner radius does not fit'}[dil] in s.inner_text('.om-r')
    s.close()


def test_astar_omru_gercek_hesap(sayfa):
    s = sayfa
    _yapi(s)
    assert 'değerlendirilmedi' in s.inner_text('#b-yapi .pbas')
    s.fill('[data-om=required_cycles]', '1000')
    with s.expect_response('**/api/liner-life', timeout=180000) as r:
        s.click('[data-omur-hesapla]')
        # süre gerçek saatten; yüzde ve ilerleme çubuğu yok
        s.wait_for_function("/^Hesaplanıyor, [1-9]\\d* s geçti$/.test("
                            "document.querySelector('[data-omur-sure]')"
                            ".textContent)", timeout=60000)
        assert s.locator('.om progress, .om [role=progressbar]').count() == 0
        assert '%' not in s.inner_text('[data-omur-sure]')
        assert s.is_disabled('[data-omur-hesapla]')
    j = r.value.json()
    c, p = j['cycle_life'], j['pressure_strength']
    s.wait_for_selector('[data-omur]')
    m = s.inner_text('.om').replace('\u202f', ' ')
    lo, hi = (f'{v:,}'.replace(',', ' ') if v >= 10000 else str(v)
              for v in (c['cycles_low'], c['cycles_high']))
    assert f'{lo} ile {hi} ateşleme arası' in m
    assert s.get_attribute('[data-omur]', 'data-omur') == c['verdict'] \
        == 'uncertain'
    assert f"emniyet katsayısı {p['safety_factor']:.2f}".replace('.', ',') in m
    assert 'yakın bakır alaşımları' in m and c['fatigue_status'] == 'analog_only'
    assert str(j['detail']['band']['fatigue_fit']['n_tests']) in m
    for sinir in ('Sünme', 'Kurum tabakası', 'pürüzlenmesi', 'eğriliği',
                  'dayanım kaybı'):
        assert sinir in m, sinir
    assert len(j['not_modelled']) == 5
    # başlık artık "değerlendirilmedi" demez; dil değişince sonuç kaybolmaz
    assert 'değerlendirilmedi' not in s.inner_text('#b-yapi .pbas')
    s.evaluate("window.I18N.setLang('en')")
    s.click('.kenar [data-bol=yapi]')           # ekran yeni dilde baştan kurulur
    s.wait_for_selector('#b-yapi:not([hidden]) [data-omur]')
    en = s.inner_text('.om').replace('\u202f', ' ')
    assert f'Firing life: {lo} to {hi} firings' in en
    assert not re.search('[ğışİĞŞ]', en), en
    s.evaluate("window.I18N.setLang('tr')")
    assert s.hatalar == []


def test_yeni_hesapta_eski_omur_gosterilmez(sayfa):
    s = sayfa
    s.click('.gor a[href="#calisma"]')
    _grup(s, 'sogutma')
    s.fill('#cooling_channel_width', '2')
    _hesapla(s)
    _yapi(s)
    assert s.locator('[data-omur]').count() == 0
    s.click('.gor a[href="#calisma"]')
    s.select_option('#cooling_type', 'ablative')
    _hesapla(s)
    s.click('.gor a[href="#sonuc"]')
    s.click('.kenar [data-bol=yapi]')
    assert s.locator('[data-omur-hesapla]').count() == 0


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_verisi_olmayan_alasimda_omur_yazilmaz(tarayici, dil):
    """Yorulma deneyi olmayan astar: sayı yok, neden var."""
    s = _ac(tarayici, dil=dil, hesapla=False)
    _grup(s, 'oda')
    s.select_option('#chamber_material', 'inconel_718')
    _hesapla(s)
    _yapi(s)
    with s.expect_response('**/api/liner-life') as r:
        s.click('[data-omur-hesapla]')
    assert r.value.json()['cycle_life']['verdict'] == 'not_evaluated'
    s.wait_for_selector('[data-omur=not_evaluated]')
    m = s.inner_text('.om-h')
    assert {'tr': 'yorulma deneyi verisi yok', 'en': 'no fatigue test data'
            }[dil] in m, m
    assert {'tr': 'ateşleme arası', 'en': 'Firing life: '}[dil] not in m
    assert s.hatalar == []
    s.close()


def _donel_ply(R, H, n=96):
    """Aynı profilin kapalı üçgen ağı (ASCII PLY, mm, eksen z)."""
    halka = [tuple(map(float, q.split(','))) for q in
             _profil_csv(R, H).split('\n')[2:-1]]
    V = [(0, 0, 0)] + [(1e3 * r * math.cos(2 * math.pi * k / n),
                        1e3 * r * math.sin(2 * math.pi * k / n), 1e3 * z)
                       for r, z in halka for k in range(n)] + [(0, 0, 1e3 * H)]
    son, U = len(V) - 1, []
    for k in range(n):
        q = (k + 1) % n
        U += [(0, 1 + q, 1 + k), (son, son - n + k, son - n + q)]
        for i in range(len(halka) - 1):
            a, b = 1 + i * n + k, 1 + i * n + q
            U += [(a, b, b + n), (a, b + n, a + n)]
    return ('ply\nformat ascii 1.0\nelement vertex %d\nproperty float x\n'
            'property float y\nproperty float z\nelement face %d\n'
            'property list uchar int vertex_indices\nend_header\n'
            % (len(V), len(U))
            + '\n'.join('%.6f %.6f %.6f' % v for v in V) + '\n'
            + '\n'.join('3 %d %d %d' % u for u in U) + '\n')


def test_uc_boyutlu_tank_burun_yonuyle_yuklenir(tarayici, tmp_path):
    s = _ac(tarayici, hesapla=False)
    dosya = tmp_path / 'yakit.ply'
    dosya.write_text(_donel_ply(.23, 1.25))
    _grup(s, 'besleme')
    s.select_option('[data-tank-hangi]', 'yakit')
    s.select_option('[data-tank-birim]', 'mm')
    # yön verilmeden: neden adıyla söylenir, gövdeye bir şey girmez
    s.set_input_files('[data-tank-dosya]', str(dosya))
    s.wait_for_selector('[data-tank-durum=ret]')
    assert 'burun' in s.inner_text('[data-tank-durum]')
    s.fill('[data-tank-yon]', '0, 0, 1')
    s.set_input_files('[data-tank-dosya]', str(dosya))
    s.wait_for_selector('[data-tank-durum=tamam]', timeout=60000)
    assert re.search(r'Ø4(59|60) × 1250 mm', s.inner_text('[data-tank=yakit]'))
    _hesapla(s)
    d = s.evaluate('window.currentResults.propellant_tanks.fuel_tank.dimensions')
    assert d['head_type'] == 'profile'
    assert d['diameter'] == pytest.approx(460, rel=5e-3)
    assert s.hatalar == []
    s.close()


def test_astar_ekraninin_butun_anahtarlari_iki_sozlukte():
    """Panelin kısa adla (``O('x')``) çağırdığı her metin TR ve EN'de var."""
    ui = Path(__file__).resolve().parents[2] / 'hrma/static/ui'
    js = (ui / 'js/kati/astar_omru.js').read_text(encoding='utf-8')
    k = {'ui.om.' + a for a in re.findall(r"\bO\('([\w.]+)'", js)
         if not a.endswith('.')}
    k |= {'ui.om.' + a for a in re.findall(r"'((?:yok|neden)\.\w+)'", js)}
    k |= {'ui.om.g.' + a for a in re.findall(
        r"\['(\w+)', '\w*'", js[js.index('const GIRDI'):
                              js.index('const astar')])}
    k |= {'ui.om.h.' + a for a in ('pass', 'fail', 'uncertain', 'reported')}
    k |= {'ui.om.y.' + a for a in ('channel_mid', 'channel_edge', 'land',
                                   'gas_side', 'mid_wall', 'coolant_side',
                                   'rib')}
    k |= set(re.findall(r"'(ui\.om\.\w[\w.]*\w)'", js))
    assert len(k) > 40
    s = (ui / 'i18n/i18n_ui.js').read_text(encoding='utf-8')
    for dil in (s[s.index('en: {'):s.index('tr: {')], s[s.index('tr: {'):]):
        assert not [a for a in sorted(k) if "'%s':" % a not in dil]

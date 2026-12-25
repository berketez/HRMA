"""Hibrit sonuç ekranı: Port düzeni, Artık duvarın dayanımı, İmalat ve maliyet.

Beklenen sayı sabit yazılmaz: ekranda duran metin, aynı koşunun
``/api/hybrid-grain`` yanıtından üretilir. Üç motor gerçek ``/calculate``
yanıtıdır; ölçütler ``docs/scofield/raw/OH/V310/bagla-hibrit/KABUL.md``.
"""
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest

VERI = Path(__file__).parent / 'veri'
GOVDE = json.loads((VERI / 'govde_hybrid.json').read_text('utf-8'))
MOTORLAR = {
    'htpb': GOVDE,
    'parafin': dict({k: v for k, v in GOVDE.items() if k not in (
        'regression_a', 'regression_n', 'fuel_density')},
        fuel_type='paraffin', thrust=1500, burn_time=6, total_impulse=9000),
    'dort_port': dict(GOVDE, port_count=4),
}
SORGU = '?project=' + quote('Example Hybrid N2O-HTPB 3kN')
SEKILLER = ('single_circular', 'circular_ring', 'wagon_wheel', 'double_d')
TASMA = """() => { const W = document.documentElement.clientWidth, o = [];
  if (document.documentElement.scrollWidth > W) o.push('sayfa');
  const p = document.querySelector('.pano');
  if (p.scrollWidth > p.clientWidth + 1) o.push('pano');
  document.querySelectorAll('.sbol *').forEach(e => {
    const r = e.getBoundingClientRect();
    if (r.width && r.right > W + 1 && !e.closest('.tkay') && !e.closest('svg'))
      o.push(e.tagName + '.' + e.className); });
  return o; }"""


@pytest.fixture(scope='module')
def yanitlar():
    from hrma.app import app
    c, y = app.test_client(), {}
    for ad, g in MOTORLAR.items():
        r = c.post('/calculate', json=g)
        assert r.status_code == 200
        y[ad] = r.get_json()
    return y


def _sayfa(tarayici, yanit, dil='tr', w=1440):
    b, taban = tarayici
    s = b.new_page(viewport={'width': w, 'height': 900}, accept_downloads=True)
    s.hatalar, s.sonuc = [], []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: m.type == 'error' and s.hatalar.append(m.text))
    s.on('response', lambda r: r.url.endswith('/result')
         and 'hybrid-grain' in r.url and s.sonuc.append(r))
    s.add_init_script("localStorage.setItem('hrma_lang', '%s')" % dil)
    s.goto(taban + '/yeni/hibrit' + SORGU)
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    s.wait_for_load_state('networkidle')
    s.route('**/calculate', lambda r: r.fulfill(
        status=200, content_type='application/json', body=json.dumps(yanit)))
    _hesapla(s)
    return s


def _hesapla(s):
    s.evaluate("location.hash = 'calisma'")
    s.wait_for_timeout(150)
    s.click('#hesapla')
    s.wait_for_function("window.currentResults && "
                        "!document.querySelector('#hesapla').disabled",
                        timeout=90000)
    s.wait_for_timeout(300)


def _bol(s, k):
    s.evaluate("location.hash = 'sonuc'")
    s.wait_for_timeout(150)
    s.click(f'.kenar [data-bol="{k}"]')
    s.wait_for_selector('.sbol .eform', timeout=20000)


def _kos(s, bekle='.sbol .esonuc > *'):
    n = len(s.sonuc)
    s.click('.sbol .eform .dug.ana')
    for _ in range(1200):
        if len(s.sonuc) > n:
            break
        s.wait_for_timeout(100)
    s.wait_for_selector(bekle, timeout=20000)
    s.wait_for_function("document.querySelector('.sbol [data-durdur]').hidden")
    s.wait_for_timeout(200)
    return s.sonuc[-1].json()


def _tablo(s, secici):
    return s.evaluate("""k => [...document.querySelectorAll(k + ' tbody tr')]
      .map(r => [...r.children].map(c => c.textContent))""", secici)


def _tr(v, d):
    from decimal import ROUND_HALF_UP, Decimal
    q = Decimal(repr(v)).quantize(Decimal(1).scaleb(-d), ROUND_HALF_UP)
    return f'{q:.{d}f}'.replace('.', ',')


def _yakin(metin, v, d):
    """Ekrandaki sayı = yanıtın sayısı, gösterim basamağında."""
    m = re.search(r'-?\d+(?:,\d+)?', metin.replace('\u202f', ''))
    assert m, metin
    yazi = m.group(0)
    assert len(yazi.partition(',')[2]) == d, (metin, d)
    assert abs(float(yazi.replace(',', '.')) - v) <= 0.5 * 10 ** -d + 1e-9, (
        metin, v)


# ---------------------------------------------------------------------------
@pytest.mark.parametrize('ad', list(MOTORLAR))
def test_uc_bolum_yanitla_ayni_sayiyi_gosterir(tarayici, yanitlar, ad):
    s = _sayfa(tarayici, yanitlar[ad])
    # --- port düzeni
    _bol(s, 'portDuzeni')
    assert s.input_value('#ti_web') == ''        # bırakılan duvar uydurulmaz
    s.fill('#ti_web', '2')
    y = _kos(s, '#pdTablo')
    satir = {r[0]: r[1:] for r in _tablo(s, '#pdTablo')}
    boy, cap = satir['Blok boyu, mm'], satir['Dış çap, mm']
    g = yanitlar[ad]['motor']['grain_design']
    _yakin(boy[0], g['grain_length_mm'], 1)
    _yakin(cap[0], g['grain_outer_diameter_mm'], 1)
    for i, k in enumerate(SEKILLER, 1):
        b = y['layouts'][k]['grain_geometry']
        _yakin(boy[i], b['length_mm'], 1)
        _yakin(cap[i], b['outer_diameter_mm'], 1)
        _yakin(satir['Sonda kalan yakıt, kg'][i], b['fuel_mass_residual_kg'],
               2)
        _yakin(satir['Ateşlemede oksitleyici akısı, kg/m²s'][i],
               b['ports'][0]['oxidizer_flux_initial_kg_m2_s'], 0)
    o = y['motor_port']['same_model']
    duvar = satir['En düşük duvar emniyeti (1 = kırılma sınırı)']
    if o['web_safety_factor'] is None:
        assert duvar[0] == '–'
    else:
        _yakin(duvar[0], o['web_safety_factor'], 2)
        assert 'Bu motor: Portlar arasındaki' in s.inner_text('.sbol .euy')
    _yakin(duvar[3], y['layouts']['wagon_wheel']['grain_geometry'][
        'web_structural']['safety_factor'], 2)
    # kesit: çizilen port, o andaki yanan kalınlıkla büyür (gerçek seri)
    yaricap = """k => { const e = document.querySelector('[data-duzen="' + k +
      '"] [data-simdi] circle'); return +e.getAttribute('r'); }"""
    r0 = s.evaluate(yaricap, 'single_circular')
    b = y['layouts']['single_circular']
    assert r0 == pytest.approx(b['grain_geometry']['dimensions'][
        'port_diameter_mm'] / 2, abs=2e-3)
    s.evaluate("""() => { const e = document.querySelector('#pdZaman');
      e.value = 50; e.dispatchEvent(new Event('input')); }""")
    s.wait_for_timeout(100)
    orta = b['history']['web_mm']['center'][len(b['history']['time_s']) // 2]
    assert s.evaluate(yaricap, 'single_circular') == pytest.approx(
        r0 + orta, abs=3e-3)
    # --- artık duvar: aynı girdiler taşınır
    _bol(s, 'artikDuvar')
    assert s.input_value('#ti_web') == '2'
    s.fill('#ti_web', '0')
    y = _kos(s, '#adSayi')
    w, r = y['web_structural'], y['required_residual_web_mm']
    sayi = s.eval_on_selector_all('#adSayi dd:not(.alt)',
                                  'l => l.map(e => e.textContent)')
    _yakin(sayi[0], w['safety_factor'], 2)
    assert sayi[1] == (f"{_tr(r['at_high_strength'], 1)} – "
                       f"{_tr(r['at_low_strength'], 1)} mm")
    _yakin(sayi[2], w['web_thickness_mm'], 2)
    _yakin(sayi[3], w['cross_web_pressure_kpa'], 2)
    baslik = s.inner_text('.sbol .pbas')
    assert 'dayandığı gösterilemedi' in baslik
    assert 'Kırılır demek değildir' in baslik
    # --- imalat: boş satır boş, toplam yok
    _bol(s, 'imalatMaliyet')
    girdi = s.eval_on_selector_all('.sbol .eform input',
                                   'l => l.map(e => e.value)')
    assert girdi and set(girdi) == {''}
    y = _kos(s, '#imSayi')
    c = y['cost_analysis']
    sayi = s.eval_on_selector_all('#imSayi dd:not(.alt)',
                                  'l => l.map(e => e.textContent)')
    _yakin(sayi[0], c['cost_per_flight']['priced_subtotal_usd'], 0)
    _yakin(sayi[2], y['manufacturing_analysis']['totals']['stock_mass_kg'], 1)
    assert 'toplam değil' in s.inner_text('.sbol .pbas')
    assert len(_tablo(s, '#imEksik')) == len(c['not_priced']['missing_rates'])
    kalem = _tablo(s, '#imTablo')
    assert len(kalem) == len(c['parts'] + c['shop_work'] + c['tooling'])
    _yakin(kalem[0][4], c['parts'][0]['total_usd'], 2)
    assert s.hatalar == []
    s.close()


def test_kullanici_degerleriyle_toplam_yazilir(tarayici, yanitlar):
    s = _sayfa(tarayici, yanitlar['htpb'])
    _bol(s, 'imalatMaliyet')
    alan = s.eval_on_selector_all('.sbol .eform input', 'l => l.map(e => e.id)')
    for i, k in enumerate(alan):
        s.fill('#' + k, str(2 + i))
    y = _kos(s, '#imSayi')
    c = y['cost_analysis']
    assert c['complete'] and c['user_rates'] == {
        k[3:]: 2.0 + i for i, k in enumerate(alan)}
    baslik = s.inner_text('.sbol .pbas')
    assert 'toplam değil' not in baslik
    _yakin(s.inner_text('#imSayi dd'), c['cost_per_flight'][
        'recurring_cost_usd'], 0)
    # kaynaklı bir satırın yerine kendi değeri: bir sonraki hesaba girer
    s.click('#imOran summary')
    s.fill('[data-oran="lathe_usd_per_hour"]', '95')
    y2 = _kos(s, '#imSayi')['cost_analysis']
    assert y2['user_rates']['lathe_usd_per_hour'] == 95
    assert y2['cost_per_flight']['recurring_cost_usd'] > c[
        'cost_per_flight']['recurring_cost_usd']
    assert s.hatalar == []
    s.close()


def test_duvar_girilmezse_neden_ekranda(tarayici, yanitlar):
    s = _sayfa(tarayici, yanitlar['htpb'])
    _bol(s, 'portDuzeni')
    y = _kos(s, '#pdTablo')
    assert y['layouts']['wagon_wheel']['status'] == 'rejected'
    boy = {r[0]: r[1:] for r in _tablo(s, '#pdTablo')}['Blok boyu, mm']
    assert boy[2:] == ['–', '–', '–'] and boy[1] != '–'
    assert s.inner_text('.sbol .euy').count(
        'Yanma sonunda bırakılacak yakıt duvarını girin') == 3
    _bol(s, 'artikDuvar')
    s.click('.sbol .eform .dug.ana')          # zorunlu alan: istek gitmez
    assert 'Sayı girin' in s.inner_text('.sbol .edurum')
    assert s.hatalar == []
    s.close()


def test_durdur_ve_bolum_degisince_is_surer(tarayici, yanitlar):
    s = _sayfa(tarayici, yanitlar['htpb'])
    _bol(s, 'imalatMaliyet')
    s.click('.sbol .eform .dug.ana')
    s.wait_for_timeout(400)
    with s.expect_response(lambda r: r.url.endswith('/cancel')) as iptal:
        s.click('.sbol [data-durdur]')
    assert iptal.value.status == 200
    s.wait_for_function("document.querySelector('.sbol .edurum').textContent"
                        " === 'Durduruldu.'", timeout=2000)
    from hrma import api_hibrit_tane as uc
    is_ = uc._find(iptal.value.url.split('/')[-2])
    assert is_.process.wait(2.0) and is_.process.state == 'cancelled'
    # bölümden çıkıp dönünce aynı iş izlenir, ikinci iş açılmaz
    acilan = []
    s.on('request', lambda r: r.method == 'POST'
         and r.url.endswith('/hybrid-grain') and acilan.append(r.url))
    s.click('.sbol .eform .dug.ana')
    s.wait_for_timeout(300)
    s.click('.kenar [data-bol="tane"]')
    s.wait_for_timeout(300)
    s.click('.kenar [data-bol="imalatMaliyet"]')
    s.wait_for_selector('#imSayi', timeout=60000)
    assert len(acilan) == 1
    assert s.hatalar == []
    s.close()


def test_step_dosyasi_ekrandaki_bloktur(tarayici, yanitlar):
    from importlib.util import find_spec
    if find_spec('build123d') is None:
        pytest.skip('CAD çekirdeği kurulu değil')
    s = _sayfa(tarayici, yanitlar['htpb'])
    _bol(s, 'portDuzeni')
    s.fill('#ti_web', '2')
    y = _kos(s, '#pdTablo')
    s.fill('#ti_web', '9')      # sonradan değişen alan dosyaya karışmaz
    with s.expect_download(timeout=90000) as d:
        s.click('[data-step="double_d"]')
    assert d.value.suggested_filename.endswith('fuel_grain_double_d.step')
    q = s.sonuc[-1].json()
    assert q['length_mm'] == pytest.approx(
        y['layouts']['double_d']['grain_geometry']['length_mm'], rel=1e-9)
    assert Path(d.value.path()).read_bytes().startswith(b'ISO-10303-21')
    s.close()


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_tasma_ve_konsol_hatasi_yok(tarayici, yanitlar, dil):
    s = _sayfa(tarayici, yanitlar['htpb'], dil)
    for k, el in (('portDuzeni', '#pdTablo'), ('artikDuvar', '#adSayi'),
                  ('imalatMaliyet', '#imSayi')):
        _bol(s, k)
        if k == 'portDuzeni':
            s.fill('#ti_web', '2')
        _kos(s, el)
        s.evaluate("document.querySelectorAll('.sbol details')"
                   ".forEach(d => { d.open = true; })")
        for w in (390, 1280, 1920, 1440):
            s.set_viewport_size({'width': w, 'height': 900})
            s.wait_for_timeout(250)
            assert s.evaluate(TASMA) == [], (k, w)
            if k == 'portDuzeni':   # kesitler kaydırıcının üstüne binmez
                alt, ust = s.evaluate("""() => [Math.max(...[...document
                  .querySelectorAll('#pdKesit svg text')].map(e =>
                  e.getBoundingClientRect().bottom)), document.querySelector(
                  '#pdZaman').parentNode.getBoundingClientRect().top]""")
                assert alt <= ust + 1, w
        metin = s.inner_text('.sbol')
        assert 'ui.h.' not in metin and '{' not in metin and 'NaN' not in metin
        if dil == 'en':
            assert not re.search('[çğışöüÇĞİŞÖÜ]', metin), re.findall(
                r'\S*[çğışöüÇĞİŞÖÜ]\S*', metin)
    assert s.hatalar == []
    s.close()


def test_formdaki_artik_et_baslangic_degeridir(tarayici, yanitlar):
    """Kullanıcının motor formuna yazdığı sayı taşınır; varsayılan taşınmaz."""
    y = json.loads(json.dumps(yanitlar['htpb']))
    y['motor']['grain_design'].update(residual_web_source='user_input',
                                      residual_web_mm=1.5)
    s = _sayfa(tarayici, y)
    _bol(s, 'portDuzeni')
    assert s.input_value('#ti_web') == '1.5'
    s.close()

"""Ekranlar arası tutarlılığın kuralları: işlev düzeyinde, hesap koşmadan.

Ekranların sayıları ``tests/test_v310_tutarlilik.py``de gerçek hesapla
kıyaslanır; burada o ekranların dayandığı dört kural küçük yanıtlarla sınanır.
"""
import math

import pytest


@pytest.fixture(scope='module')
def sayfa(tarayici):
    b, taban = tarayici
    s = b.new_page()
    s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s.goto(taban + '/yeni/analiz')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    yield s
    s.close()


def _cagir(s, modul, ad, *arg):
    return s.evaluate(
        "async ([m, a, l]) => { const f = (await import('/static/ui/js/' + m))[a];"
        " return f(...l); }", [modul, ad, list(arg)])


def _sivi(hedef, malzeme):
    return {'cooling_system': {'wall_temperature_limit_K': hedef},
            'thermal_protection': {'station_march': {
                'material_allowable_K': malzeme}}}


@pytest.mark.parametrize('hedef,malzeme,izin', [
    (800, 773, 773), (700, 773, 700), (None, 773, 773), (800, None, 800),
    (None, None, None)])
def test_izin_verilen_cidar_iki_sinirin_kucugu(sayfa, hedef, malzeme, izin):
    r = _cagir(sayfa, 'sivi_veri.js', 'cidarSiniri', _sivi(hedef, malzeme), {})
    assert (r['hedefT'], r['malzT'], r['izinT']) == (hedef, malzeme, izin)


@pytest.mark.parametrize('o,isaret', [
    ({'sf': 2.0, 'sfHedef': 2.5}, 'uyari'),
    ({'sf': 2.9, 'sfHedef': 2.5}, 'tamam'),
    ({'sf': 2.9, 'sfHedef': 2.5, 'astarSf': 4.3, 'astarOmurYok': True}, 'bilgi'),
    ({'sf': 2.0, 'sfHedef': 2.5, 'astarSf': 4.3, 'astarOmurYok': True}, 'uyari')])
def test_iki_katmanli_cidar_onay_isareti_almaz(sayfa, o, isaret):
    """Karar K11: genleşme farkı ve çevrim ömrü hesaplanmadan "uygun" yazılmaz."""
    assert _cagir(sayfa, 'sivi_veri.js', 'sfHukmu', o)['isaret'] == isaret


def test_yanma_sonu_akisi_iki_kosul(sayfa):
    m = {'g_ox_final': 149.4, 'port_count': 1,
         'grain_design': {'grain_type': 'cylindrical_bore'}}
    z = {'bosalma': True, 'ox': [1.25, 0.9132], 'port': [79.8, 102.45]}
    sabit, tank = _cagir(sayfa, 'hibrit/veri.js', 'sonAki', m, z)
    assert sabit == 149.4
    assert tank == pytest.approx(0.9132 / (math.pi / 4 * .10245 ** 2))
    # boşalma çözümü yoksa ya da port dairesel değilse ikinci değer yazılmaz
    assert _cagir(sayfa, 'hibrit/veri.js', 'sonAki', m, None) == [149.4, None]
    m['grain_design']['grain_type'] = 'wagon_wheel'
    assert _cagir(sayfa, 'hibrit/veri.js', 'sonAki', m, z)[1] is None


def test_fea_kiyasi_ayni_cidar_ve_ayni_katman(sayfa):
    """Motorun manşeti kapağın (4,00) olabilir; kıyas aynı cidarladır (4,80)."""
    vm = {'istasyon_kiyasi': {
        'motor_min': 4.8, 'governing': ['chamber_hoop'], 'headline': 4.0,
        'headline_same': False, 'headline_stations': ['end_cap']}}
    r = _cagir(sayfa, 'analiz/yapisal.js', 'motorKiyasi', vm, {})
    assert r['v'] == 4.8 and r['manset']['v'] == 4.0
    f = {'two_layer': {'solved': True, 'governing_layer': 'liner',
                       'layers': [{'role': 'liner'}, {'role': 'closeout'}]}}
    sayfa.evaluate("window.currentResults = {structural_analysis: {"
                   "chamber_structure: {wall_layers: [{role: 'liner',"
                   "safety_factor: 4.29}, {role: 'closeout', safety_factor: 2.86}]}}}")
    r = _cagir(sayfa, 'analiz/yapisal.js', 'motorKiyasi', vm, f)
    assert r['v'] == 4.29 and r['manset']['v'] == 2.86
    sayfa.evaluate('window.currentResults = null')


def test_ortak_basamak_ve_dar_binlik_boslugu(sayfa):
    bc = lambda *a: _cagir(sayfa, 'bicim.js', 'bc', *a)      # noqa: E731
    assert bc('mm', 29.991, 'mm') == '29,99 mm'
    assert bc('debi', 1.4586, 'kg/s') == '1,459 kg/s'
    assert bc('debi', 10.0057, 'kg/s') == '10,01 kg/s'
    assert bc('kN', 3, 'kN') == '3,00 kN' and bc('kN', 25, 'kN') == '25,0 kN'
    assert bc('Ns', 26838.6, 'N·s') == '26\u202f839 N·s'
    assert bc('sf', None) is None


@pytest.mark.parametrize('yol', ['hibrit', 'kati', 'sivi'])
def test_formda_ayni_girdi_iki_kez_yok(tarayici, yol):
    """Aynı kimlik iki kez olunca üstteki kutu hesaba gider, projeye alttaki
    boş kutu yazılır: hibritte cıvata sayısı, hat cidarı, vana süresi ve
    ateşleme penceresi böyleydi (A36)."""
    b, taban = tarayici
    s = b.new_page()
    try:
        s.goto(f'{taban}/yeni/{yol}')
        s.wait_for_function("document.documentElement.dataset.hazir === '1'")
        cift = s.evaluate("""() => { const n = {};
          document.querySelectorAll('input[id],select[id],textarea[id]')
            .forEach(e => { n[e.id] = (n[e.id] || 0) + 1; });
          return Object.keys(n).filter(k => n[k] > 1); }""")
        assert cift == []
    finally:
        s.close()


def test_hibrit_donanim_girdileri_istege_ve_projeye_gider(tarayici):
    b, taban = tarayici
    alan = ['closure_bolt_count', 'feed_line_wall_thickness_mm',
            'valve_closure_time_ms', 'ignition_window_s']
    s = b.new_page()
    try:
        s.goto(f'{taban}/yeni/hibrit')
        s.wait_for_function("document.documentElement.dataset.hazir === '1'")
        govde = ("import('/static/ui/js/hibrit/form.js')"
                 '.then(F => F.govde())')
        bos = s.evaluate(govde)
        assert not [a for a in alan if bos.get(a) is not None]
        s.evaluate("""l => l.forEach(k => { const q =
          document.getElementById(k); q.value = '7';
          q.dispatchEvent(new Event('change', {bubbles: true})); })""", alan)
        dolu = s.evaluate(govde)
        proje = s.evaluate('HibritProje.alanlar()')
        assert [dolu[a] for a in alan] == [7] * 4
        assert [proje[a] for a in alan] == [7] * 4
        assert 'esaba girmiyor' not in ' '.join(
            s.inner_text(f'.al:has(#{a})') for a in alan)
    finally:
        s.close()

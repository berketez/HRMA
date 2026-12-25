"""Yeni sıvı sayfası: ekrandaki sayılar yanıtın sayılarıdır; ret ve bayat hâl."""
from urllib.parse import quote

import pytest

ORNEK = '/yeni/sivi?project=' + quote('Example Liquid LOX-RP1 25kN')
HAZIR = "document.documentElement.dataset.hazir === '1'"
BITTI = "!document.querySelector('#hesapla').disabled"


@pytest.fixture(scope='module', autouse=True)
def plan_birimi():
    """``/api/ui/cad-plan`` yaması bağlanana kadar plan birimini tamamlar."""
    from tests.ui import test_ui_kayip_kati_sivi as k
    yield from k.plan_birimi.__wrapped__()


@pytest.fixture(scope='module')
def sayfa(tarayici):
    b, taban = tarayici
    s = b.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s.goto(taban + ORNEK)
    s.wait_for_function(HAZIR)
    s.wait_for_load_state('networkidle')
    s.click('#hesapla')
    s.wait_for_function('window.currentResults && ' + BITTI, timeout=60000)
    yield s
    s.close()


def _tr(v, d):
    return f'{v:.{d}f}'.replace('.', ',')


def test_kunye_seridi_yanittan(sayfa):
    y = sayfa.evaluate('window.currentResults')
    k = sayfa.inner_text('#kunye')
    ss = y['structural_analysis']['chamber_structure']
    # iki katmanlı cidarda künye küçük katsayıyı yazar (K11; H4)
    sf = min(q['safety_factor'] for q in ss['wall_layers']
             if q.get('safety_factor'))
    for metin in (
            _tr(y['thrust'] / 1000, 1) + ' kN',
            _tr(y['isp_sea_level'], 1) + ' s', _tr(y['c_star'], 1) + ' m/s',
            _tr(y['total_mass_flow'], 2) + ' kg/s',
            'Ø' + _tr(y['throat_diameter_mm'], 2) + ' mm',
            _tr(y['thrust_to_weight'], 1), _tr(sf, 2)):
        assert metin in k, metin


def test_uyarilar_eski_sayfayla_ayni_kume(sayfa, tarayici):
    y = sayfa.evaluate('window.currentResults')
    b, taban = tarayici
    e = b.new_page()
    e.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    e.goto(taban + '/liquid')
    eski = e.evaluate('y => liquidCollectWarnings(y).map(w => w.text)', y)
    e.close()
    yeni = sayfa.evaluate(
        "async y => (await import('/static/ui/js/sivi_veri.js'))"
        '.modelKur(y, {}, null).UYAR.map(u => u.m)', y)
    assert eski and sorted(set(eski)) == sorted(yeni)


@pytest.mark.parametrize('gorunum', ['calisma', 'cad', 'ates', 'sonuc'])
def test_gorunumde_ham_deger_ya_da_anahtar_yok(sayfa, gorunum):
    sayfa.click(f'.gor a[href="#{gorunum}"]')
    sayfa.wait_for_timeout(300)
    metin = sayfa.inner_text('#ekran')
    for ham in ('undefined', 'NaN', '[object', 'Infinity', 'ui.', 'liq.'):
        assert ham not in metin, (gorunum, ham)
    assert sayfa.hatalar == []


def test_girdi_degisince_sonuc_bayat_geri_al_ile_guncel(sayfa):
    sayfa.click('.gor a[href="#calisma"]')
    sayfa.locator('#thrust').click()
    sayfa.keyboard.press('ControlOrMeta+a')
    sayfa.keyboard.type('26000')
    sayfa.wait_for_selector('#bayat .bayatlik')
    assert 'İtki' in sayfa.inner_text('#bayat')
    sayfa.click('#bayat button')
    sayfa.wait_for_function("!document.querySelector('#bayat .bayatlik')")
    assert sayfa.input_value('#thrust') == '25000'


def test_ret_alani_adiyla_soyler_ve_eski_sonuc_kalir(sayfa):
    sayfa.locator('#thrust').click()
    sayfa.keyboard.press('ControlOrMeta+a')
    sayfa.keyboard.press('Backspace')
    sayfa.click('#hesapla')
    sayfa.wait_for_selector('#ret:not([hidden])')
    assert 'İtki' in sayfa.inner_text('#ret')
    assert sayfa.get_attribute('#thrust', 'aria-invalid') == 'true'
    assert 'bayat' in sayfa.get_attribute('#ekran', 'class')
    assert '25,0 kN' in sayfa.inner_text('#kunye')

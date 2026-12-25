"""Ayarlar'da dil değişip "Önceki ekran" ile dönülünce sayfa yeni dilde (Skydive B-01).

Hata yalnız sayfa tarayıcının belleğinden (bfcache) açılınca çıkar. Playwright
belleği ``--disable-back-forward-cache`` ile kapatır; bu test bayrağı kaldırır ve
sayfanın gerçekten bellekten geldiğini ölçer, yoksa sınama bir şey kanıtlamaz.
"""
import socket
import subprocess
import time
import urllib.request

import pytest

from tests.ui.conftest import CHROME


@pytest.fixture()
def bellekli(tarayici, tmp_path):
    api = pytest.importorskip('playwright.sync_api')
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0)); kapi = s.getsockname()[1]
    q = subprocess.Popen([CHROME, '--headless=new', '--no-first-run', '--disable-3d-apis',
                          '--remote-debugging-port=%d' % kapi,
                          '--user-data-dir=%s' % (tmp_path / 'profil'), 'about:blank'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    uc = 'http://127.0.0.1:%d' % kapi
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(uc + '/json/version', timeout=1); break
            except OSError:
                time.sleep(.25)
        yield tarayici[0].browser_type.connect_over_cdp(uc).contexts[0].pages[0], tarayici[1]
    finally:
        q.kill(); q.wait()


def _dil_degistir_don(s, B, yol, ilk, son):
    s.goto(B + yol, wait_until='load')
    s.evaluate('d => localStorage.setItem("hrma_lang", d)', ilk)
    s.reload(wait_until='load'); s.wait_for_timeout(1500)
    s.evaluate("() => { window.__iz = 1; addEventListener('pageshow', e => "
               "sessionStorage.setItem('bellekten', String(e.persisted))); }")
    s.goto(B + '/yeni/ayarlar', wait_until='load')
    s.evaluate('d => window.I18N.setLang(d)', son)
    s.evaluate('() => history.back()'); s.wait_for_timeout(2500)
    assert s.evaluate("() => sessionStorage.getItem('bellekten')") == 'true', (
        'sayfa bellekten açılmadı; sınama hatayı üretemez')


def test_acilis_ekrani_yeni_dilde_doner(bellekli):
    s, B = bellekli
    _dil_degistir_don(s, B, '/', 'en', 'tr')
    assert s.evaluate('() => document.documentElement.lang') == 'tr'
    assert 'Hibrit, katı ve sıvı' in s.inner_text('.kahraman p')


def test_motor_ekrani_yeni_dilde_doner_ve_girdi_yerinde_kalir(bellekli):
    s, B = bellekli
    s.goto(B + '/yeni/sivi', wait_until='load')
    s.evaluate('() => localStorage.setItem("hrma_lang", "tr")')
    s.reload(wait_until='load'); s.wait_for_timeout(1500)
    s.fill('#thrust', '12345')
    s.evaluate("() => { window.__iz = 1; }")
    s.goto(B + '/yeni/ayarlar', wait_until='load')
    s.evaluate('() => window.I18N.setLang("en")')
    s.evaluate('() => history.back()'); s.wait_for_timeout(2500)
    assert s.evaluate('() => window.__iz') == 1, 'sayfa bellekten açılmadı'
    assert s.evaluate('() => document.documentElement.lang') == 'en'
    assert 'Workspace' in s.inner_text('.ust')
    assert s.input_value('#thrust').replace('.', '').replace(',', '') == '12345'

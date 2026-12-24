"""Panelin gerçek tarayıcı düğümleri (sahte sağlayıcılar; hesap/kota yok).

Yerel Mac Chromium'u ister: yayın kapısının ``kabul_ui`` kümesi.
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from tests.ai_bridge.conftest import BURASI
from tests.test_v301_kabul_ui import ARGS, KABUL_CHROME_YOLU

pytestmark = pytest.mark.kabul_ui


@pytest.fixture(scope='module')
def tarayici():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=KABUL_CHROME_YOLU, args=ARGS)
        yield b
        b.close()


@pytest.fixture
def sayfa(tarayici, tmp_path):
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    durum = tmp_path / 'giris'
    p = subprocess.Popen(
        [sys.executable, '-m', 'tests.ai_bridge.deneme_sahte', str(port)],
        cwd=str(BURASI.parents[1]), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=dict(os.environ, SAHTE_DURUM=str(durum), SAHTE_KAYIT=str(tmp_path / 'k'),
                 PYTHONDONTWRITEBYTECODE='1'))
    adres = f'http://127.0.0.1:{port}/'
    for _ in range(200):
        try:
            urllib.request.urlopen(adres, timeout=1).close()
            break
        except OSError:
            time.sleep(0.1)
    baglam = tarayici.new_context(viewport={'width': 900, 'height': 900})
    s = baglam.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: m.type == 'error' and s.hatalar.append(m.text))
    s.giris_yap = lambda: durum.write_text('1')
    s.adres = adres
    yield s
    baglam.close()
    p.terminate()
    p.wait(timeout=20)


def sec(sayfa, saglayici):
    sayfa.click(f'[data-provider={saglayici}]')
    sayfa.wait_for_selector('.hrma-aib-state[data-state=ready]')


def metin_bekle(sayfa, secici, metin):
    sayfa.wait_for_function('([s, m]) => document.querySelector(s).innerText.includes(m)',
                            arg=[secici, metin])


def yolla(sayfa, metin):
    sayfa.fill('.hrma-aib-composer textarea', metin)
    sayfa.keyboard.press('Enter')


@pytest.mark.parametrize('saglayici', ['codex', 'claude'])
def test_sohbet_onay_ve_arac_satiri(sayfa, saglayici):
    sayfa.giris_yap()
    sayfa.goto(sayfa.adres)
    sayfa.evaluate("I18N.setLang('tr')")
    sec(sayfa, saglayici)
    yolla(sayfa, 'kaydet')
    sayfa.wait_for_selector('.hrma-aib-ask button')
    satir = sayfa.inner_text('.hrma-aib-tool[data-tool=done]')
    assert satir == ('Hibrit motor hesaplandı: Isp (tasarım noktası) 209,7 s · '
                     'itki 3000 N · yanma süresi 10,41 s')
    assert '"Deneme" projesini kaydetmek istiyor' in sayfa.inner_text('.hrma-aib-ask')
    sayfa.click('.hrma-aib-ask .hrma-aib-primary')
    sayfa.wait_for_selector('.hrma-aib-ask[data-decision=approve]')
    metin_bekle(sayfa, '.hrma-aib-log', 'Proje kaydedildi')
    # Sayfa yenilenince sohbet sunucudan geri gelir; dil değişince çevrilir.
    sayfa.reload()
    sec(sayfa, 'claude' if saglayici == 'codex' else 'codex')
    sec(sayfa, saglayici)
    metin_bekle(sayfa, '.hrma-aib-log', 'Proje kaydedildi')
    sayfa.evaluate("I18N.setLang('en')")
    assert 'Hybrid engine calculated: Isp (design point) 209.7 s' in sayfa.inner_text('.hrma-aib-log')
    assert sayfa.hatalar == []


@pytest.mark.parametrize('saglayici', ['codex', 'claude'])
def test_saglayici_metni_html_olarak_yorumlanmaz(sayfa, saglayici):
    sayfa.giris_yap()
    sayfa.goto(sayfa.adres)
    sec(sayfa, saglayici)
    yolla(sayfa, 'bicim')
    sayfa.wait_for_selector('.hrma-aib-card')
    k = '.hrma-aib-assistant '
    assert sayfa.evaluate('window.SIZDI') is None
    assert sayfa.locator(k + 'img,' + k + 'script,' + k + 'a').count() == 0
    assert '<img src=x' in sayfa.inner_text('.hrma-aib-assistant')
    assert sayfa.locator(k + 'td').count() == 2 and sayfa.locator(k + 'li').count() == 2
    # HRMAAI yokken öneri uygulanmaz; adıyla söylenir.
    sayfa.click('.hrma-aib-card button')
    assert 'engine design page' in sayfa.inner_text('.hrma-aib-card')


def test_belirtec_domda_ve_adreste_kalmaz(sayfa):
    sayfa.giris_yap()
    istekler = []
    sayfa.on('request', lambda r: istekler.append((r.url, r.headers)))
    sayfa.goto(sayfa.adres)
    sec(sayfa, 'claude')
    belirtec = next(h['x-hrma-ai-token'] for u, h in istekler if 'x-hrma-ai-token' in h)
    assert len(belirtec) >= 43
    assert belirtec not in sayfa.evaluate('document.documentElement.outerHTML')
    assert not [u for u, _ in istekler if belirtec in u]
    depo = sayfa.evaluate(
        'JSON.stringify([{...localStorage}, {...sessionStorage}, document.cookie])')
    assert belirtec not in depo


def test_claude_giris_penceresi(sayfa):
    sayfa.goto(sayfa.adres)
    sayfa.click('[data-provider=claude]')
    sayfa.click('.hrma-aib-setup .hrma-aib-primary')
    sayfa.wait_for_selector('.hrma-aib-login summary')
    assert not sayfa.is_visible('.hrma-aib-login pre')      # kendiliğinden açılmaz
    sayfa.click('.hrma-aib-login summary')
    metin_bekle(sayfa, '.hrma-aib-login pre', 'Paste code')
    sayfa.fill('.hrma-aib-login input', 'dogru-kod')
    sayfa.wait_for_timeout(700)                             # yoklama yazılanı silmez
    assert sayfa.input_value('.hrma-aib-login input') == 'dogru-kod'
    sayfa.keyboard.press('Enter')
    sayfa.wait_for_selector('.hrma-aib-state[data-state=ready]')
    assert 'dogru-kod' not in sayfa.content()
    assert sayfa.hatalar == []


def test_durdur_ve_dar_ekran(sayfa):
    sayfa.giris_yap()
    sayfa.set_viewport_size({'width': 380, 'height': 760})
    sayfa.goto(sayfa.adres)
    sec(sayfa, 'codex')
    yolla(sayfa, 'uzun')
    sayfa.wait_for_selector('.hrma-aib-assistant')
    sayfa.click('.hrma-aib-composer .hrma-aib-row button:visible')
    sayfa.wait_for_selector('.hrma-aib-state[data-state=ready]')
    assert 'Stopped.' in sayfa.inner_text('.hrma-aib-log')
    assert sayfa.evaluate('document.documentElement.scrollWidth <= innerWidth')

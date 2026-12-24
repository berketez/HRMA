"""Kullanıcı metni sayfaya öğe olarak giremez (T16, 24 Ara 2026).

İşaret metni zararsız bir ``<b data-t16>`` etiketidir: sayfaya HTML olarak
yazılırsa öğe olur, ``textContent`` ya da kaçışla yazılırsa düz metin kalır.
İki yol sınanır: (1) başkasından gelen bir ``.hrma`` dosyası, araya girilmeden;
(2) sunucu yanıtındaki BÜTÜN serbest metinler işaretlenip ekranın bütün
bölümleri tek tek açılarak.
"""
import json
import os
import re
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest

KOK = Path(__file__).resolve().parents[2]
ISARET = '<b data-t16="1">T16</b>'
ORNEK = {'sivi': 'Example Liquid LOX-RP1 25kN',
         'hibrit': 'Example Hybrid N2O-HTPB 3kN',
         'kati': 'Example Solid KNDX BATES 75mm'}
#: Yüklü makinede tek hesap birkaç dakika sürebiliyor (test_ui_analiz_ekran).
SABIR_MS = 600000
#: Kod biçimli değerler (anahtar, durum adı) sözlük anahtarıdır; serbest metin
#: boşluk, büyük harf ya da noktalama taşır.
KOD = re.compile(r'[a-z0-9_.:/#-]+\Z')
OGELER = "() => document.querySelectorAll('[data-t16]').length"
YERI = ("() => [...document.querySelectorAll('[data-t16]')].slice(0, 5).map("
        "e => e.parentElement.outerHTML.slice(0, 160))")
BOLUMLER = '[data-bol],[data-an],[data-k],[data-gr],[data-p],[data-v]'


def _isaretle(o):
    if isinstance(o, dict):
        return {k: _isaretle(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_isaretle(v) for v in o]
    if isinstance(o, str) and o and not KOD.match(o):
        return o + ISARET
    return o


def _sayfa(b):
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.on('dialog', lambda d: d.dismiss())
    return s


def _hesapla(s, eski=False):
    s.wait_for_function('() => !!window.calculateSolid' if eski else
                        "() => document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_MS)
    s.wait_for_load_state('networkidle', timeout=SABIR_MS)
    # Düğmeye betikle basılır: yüklü makinede "hareketsiz mi" beklemesi düşüyor.
    s.evaluate('() => { calculateSolid(); }' if eski else
               "() => { document.querySelector('#hesapla').click(); }")
    s.wait_for_function('() => !!window.currentResults', timeout=SABIR_MS)
    s.wait_for_timeout(1500)


def _gelen_proje():
    """Başkasından gelmiş proje: serbest metin alanları işaretli."""
    klasor = Path(os.environ['HRMA_PROJECTS_DIR'])
    d = json.loads((KOK / 'examples' / (ORNEK['kati'] + '.hrma')).read_text())
    d['inputs']['fields']['propellant_name'] += ISARET
    d['name'], d['description'] = 'Gelen kati', 'aciklama' + ISARET
    d['app_version'] = '3.0.7' + ISARET
    (klasor / 'Gelen kati.hrma').write_text(json.dumps(d))
    return 'Gelen kati'


def _yama_var(dosya, iz):
    return iz in (KOK / dosya).read_text('utf-8')


@pytest.mark.parametrize('yol', [
    '/yeni/kati',
    pytest.param('/solid', marks=pytest.mark.skipif(
        not _yama_var('hrma/templates/solid.html', 'serbest metnidir; hücreye'),
        reason='yama 06_kati_yakit_adi_kacis bağlanmadı'))])
def test_gelen_proje_dosyasi_oge_uretemez(tarayici, yol):
    """3.0.7'de eski katı sayfası yakıt adını HTML olarak basıyordu."""
    b, taban = tarayici
    ad = _gelen_proje()
    s = _sayfa(b)
    s.goto(f'{taban}{yol}?project={quote(ad)}')
    _hesapla(s, eski=yol == '/solid')
    assert ISARET in s.evaluate('() => window.currentResults.propellant_name')
    assert s.evaluate(OGELER) == 0, s.evaluate(YERI)
    s.context.close()


@pytest.mark.parametrize('ekran', sorted(ORNEK))
def test_yanit_metinleri_hicbir_bolumde_oge_olmaz(tarayici, ekran):
    b, taban = tarayici
    s = _sayfa(b)

    def araya(rota):
        # ``route.fetch`` uzun hesapta 30 s'de düşüyor; istek doğrudan yollanır.
        q = rota.request
        with urllib.request.urlopen(urllib.request.Request(
                q.url, q.post_data.encode(),
                {'Content-Type': 'application/json'}),
                timeout=SABIR_MS / 1000) as y:
            govde = json.loads(y.read())
        rota.fulfill(status=200, content_type='application/json',
                     body=json.dumps(_isaretle(govde)))
    s.route(re.compile(r'/(calculate(_\w+)?|api/ui/[\w/-]+plan\w*)$'), araya)
    s.goto(f'{taban}/yeni/{ekran}?project={quote(ORNEK[ekran])}')
    _hesapla(s)
    gorulen, tik = set(), 0

    def bak(yer):
        assert s.evaluate(OGELER) == 0, (yer, s.evaluate(YERI))
        gorulen.update(s.evaluate(
            "() => document.body.innerText.split('\\n')"
            ".filter(x => x.includes('<b data-t16'))"))
    bak('hesap')
    for g in s.evaluate("() => [...document.querySelectorAll('.gor a')]"
                        ".map(a => a.getAttribute('href'))"):
        if not g.startswith('#'):
            continue
        s.evaluate('h => document.querySelector(`.gor a[href="${h}"]`).click()',
                   g)
        s.wait_for_timeout(400)
        bak(g)
        for i in range(s.locator(BOLUMLER).count()):
            tik += s.evaluate(
                '([q, i]) => { const e = [...document.querySelectorAll(q)][i];'
                ' if (!e || e.disabled || !e.offsetParent || e.closest("a"))'
                ' return 0; e.click(); return 1; }', [BOLUMLER, i])
            s.wait_for_timeout(30)
            bak((g, i))
    # İşaretin ekrana metin olarak gerçekten ulaştığı da görülür.
    assert tik >= 10 and len(gorulen) >= 5
    s.context.close()


def test_ucus_ekrani_ret_metnini_kacislar(tarayici):
    """Eski uçuş kurallarının kaçış işlevi yeni ekranda da tanımlı olmalı;
    yoksa ``(globalThis.escapeNoticeText || String)`` ham metni basar."""
    kod = (KOK / 'hrma/static/ui/js/ucus/kose.js').read_text('utf-8')
    if 'window.escapeNoticeText' not in kod:
        pytest.skip('yama 04_ucus_ret_metni_kacis bağlanmadı')
    b, taban = tarayici
    s = _sayfa(b)
    s.goto(f'{taban}/yeni/ucus')
    assert s.evaluate(
        "async m => { await import('/static/ui/js/ucus/kose.js');"
        ' return window.escapeNoticeText(m); }', ISARET) == (
        '&lt;b data-t16=&quot;1&quot;&gt;T16&lt;/b&gt;')
    s.context.close()

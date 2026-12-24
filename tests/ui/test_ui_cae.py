"""ANSYS, Abaqus ve Nastran aktarım penceresi (kulvar B26).

Ölçütler: docs/scofield/raw/OH/V310/bagla-aktarim/OLCUT.md (E1–E4). Pencere iki
yerden açılır: motor ekranının "Dışa aktar" menüsü ve 3B gerilme kartı. Paket
gerçek sunucudan iner; ekrandaki sayılar inen dosyanın içinden okunanlarla
karşılaştırılır. ``HRMA_KARE`` verilirse kareler o dizine yazılır.
"""
import io
import json
import os
import re
import zipfile

import pytest

from tests.ui.test_ui_aktarim import HAM, MOTOR, _ac, _sayfa, yanit  # noqa: F401
from tests.ui.test_ui_gerilme3b import KULAK, _alan, _kos
from tests.ui.test_ui_gerilme3b import _ac as _analiz

SABIR_MS = 240_000
GENISLIK = (1280, 1440, 1920, 720)
#: Pencere ekranın içinde mi, yatay kayan ya da taşan öğe var mı, 12 px altı yazı.
OLC = """() => { const d = document.querySelector('.cae'), k = d.getBoundingClientRect(), W = document.documentElement.clientWidth, H = innerHeight, l = [];
  if (k.left < 0 || k.right > W || k.top < 0 || k.bottom > H) l.push('pencere ' + [k.left, k.right, k.top, k.bottom]);
  if (d.scrollWidth > d.clientWidth + 1) l.push('yatay ' + d.scrollWidth + '>' + d.clientWidth);
  if (document.documentElement.scrollWidth > W) l.push('sayfa');
  d.querySelectorAll('*').forEach(e => { if (!e.textContent.trim() || !e.offsetParent) return; const r = e.getBoundingClientRect(), t = e.closest('.cso'); if (!t && (r.right > k.right + .5 || r.left < k.left - .5)) l.push(e.className + ' tasiyor'); if (parseFloat(getComputedStyle(e).fontSize) < 12) l.push(e.tagName + ' kucuk'); });
  return l; }"""


def _olc(s, w):
    """Pencere boyutu değişir, ARKADAKİ sayfa oturunca ölçülür.

    Ölçüldü (23 Ara 2026): çalışma alanının zaman şeridi (``button.a``,
    ``.bgz``) 720 px'e inişte 1,5 s'ye kadar 1004 px geniş kalıyor; bu pencere
    açık değilken de öyle. Sayfa 5 s içinde oturmazsa sınama yine kırmızıdır."""
    s.set_viewport_size({'width': w, 'height': 900})
    s.wait_for_function("document.documentElement.scrollWidth <= document"
                        ".documentElement.clientWidth", timeout=5_000)
    assert s.evaluate(OLC) == [], w


def _kare(s, ad):
    if os.environ.get('HRMA_KARE'):
        s.screenshot(path=os.path.join(os.environ['HRMA_KARE'], ad + '.png'))


def _dinle(s):
    s.konsol = []
    s.on('console', lambda m: s.konsol.append(m.text) if m.type == 'error' else None)
    return s


def _pencere(s):
    """Menüden açar; sunucu seçenekleri söyleyene kadar bekler."""
    _ac(s)
    s.click('[data-cae]')
    s.wait_for_selector('.cae [data-grup=birim]', timeout=SABIR_MS)


def _hazirla(s):
    with s.expect_download(timeout=SABIR_MS) as i:
        s.click('.cae .dug.ana')
    s.wait_for_selector('.cae .cso tbody tr', timeout=SABIR_MS)
    with zipfile.ZipFile(io.BytesIO(open(i.value.path(), 'rb').read())) as z:
        return i.value.suggested_filename, {n: z.read(n) for n in z.namelist()}


def _tablo_dosyayla_ayni(s, icerik):
    """E2: ekrandaki düğüm ve eleman sayısı inen manifestin saydığıdır."""
    m = json.loads(icerik['manifest.json'])
    bek = {f['path']: f['counts'] for f in m['files']
           if (f.get('counts') or {}).get('nodes')}
    satir = s.locator('.cae .cso tbody tr')
    assert satir.count() == len(bek) > 0
    for k in range(satir.count()):
        r = satir.nth(k)
        h = [re.sub(r'\D', '', q) for q in r.locator('td').all_inner_texts()[1:3]]
        c = bek[r.get_attribute('data-yol')]
        assert h == [str(c['nodes']), str(c['elements'])]
    return m


@pytest.mark.parametrize('tur', list(MOTOR))
@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_menuden_paket_iner(tarayici, yanit, tur, dil):  # noqa: F811
    s = _dinle(_sayfa(tarayici, tur, yanit(tarayici, tur), dil,
                      viewport={'width': 1440, 'height': 900}))
    _pencere(s)
    metin = s.locator('.cae').inner_text()
    assert not [h for h in HAM if h in metin], metin
    # koşmamış 3B parça seçilemez, nedeni yazar (U2, E3)
    for e in s.locator('.cae [data-id^="solid:"]').all():
        assert e.locator('input').is_disabled()
        assert len(e.locator('small').inner_text()) > 20
    # segmanlı katıda cıvatalı flanş yoktur: yalnız kapak parçası kalır
    assert s.locator('.cae [data-id^="solid:"]').count() >= (
        1 if tur == 'kati' else 2)
    assert s.locator('.cae .cyok a').get_attribute('href').endswith('#gerilme3b')
    assert ('denenmedi' if dil == 'tr' else 'Not tried in ANSYS') in metin
    for w in GENISLIK:
        _olc(s, w)
        _kare(s, f'menu_{tur}_{dil}_{w}')
    s.set_viewport_size({'width': 1440, 'height': 900})
    ad, icerik = _hazirla(s)
    m = _tablo_dosyayla_ayni(s, icerik)
    assert ad.endswith('.zip') and m['motor']['name'] in ad
    assert MOTOR[tur]['proje'].split()[1] in ad
    durum = s.locator('.cae .cdu').inner_text()
    assert ad in durum and str(len(icerik)) in durum
    for w in GENISLIK:
        _olc(s, w)
        _kare(s, f'indi_{tur}_{dil}_{w}')
    assert s.hatalar == [] and s.konsol == []
    s.close()


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_3b_gerilme_kartindan(tarayici, dil):
    """Kart: biten işin kendisi seçili gelir; mm takımı ve biçim seçimi pakettedir."""
    s = _dinle(_analiz(*tarayici, 'solid', dil=dil))
    _alan(s, part='gimbal')
    assert s.locator('.cae-kart').count() == 0           # koşmadan düğme yok
    _kos(s, **KULAK)
    s.wait_for_selector('.cae-kart .dug', timeout=20_000)
    _kare(s, f'kart_{dil}')
    s.click('.cae-kart .dug')
    s.wait_for_selector('.cae [data-grup=birim]', timeout=SABIR_MS)
    assert s.locator('.cae [data-grup=model] input:checked').evaluate_all(
        'l => l.map(e => e.value)') == ['solid:gimbal']
    s.uncheck('.cae input[value=nastran]')
    s.click('.cae [data-k=mm]')
    ad, icerik = _hazirla(s)
    m = _tablo_dosyayla_ayni(s, icerik)
    assert m['units']['analysis']['length'] == 'mm'
    assert not [n for n in icerik if n.endswith('.bdf')]
    y = s.evaluate("HRMAAnaliz.durum('gerilme3b').y.mesh")
    f = next(q for q in m['files'] if q['path'].endswith('gimbal.inp'))
    assert f['counts']['elements'] == y['n_elements']
    assert 3 * f['counts']['nodes'] == y['n_dof']
    for w in GENISLIK:
        _olc(s, w)
        _kare(s, f'kart_indi_{dil}_{w}')
    s.click('.cae .pend .dug >> nth=0')
    s.wait_for_selector('.cae', state='detached', timeout=5_000)
    assert s.hatalar == [] and s.konsol == []
    s.context.close()


def test_durdur_ve_ret_metni(tarayici, yanit):  # noqa: F811
    s = _dinle(_sayfa(tarayici, 'kati', yanit(tarayici, 'kati'),
                      viewport={'width': 1440, 'height': 900}))
    _pencere(s)
    s.click('.cae .dug.ana')
    s.wait_for_selector('.cae .pend .dug:nth-child(2):visible', timeout=30_000)
    s.wait_for_function("/\\d \\/ \\d/.test(document.querySelector('.cae .cdu')"
                        ".textContent)", timeout=30_000)
    _kare(s, 'suruyor')
    s.click('.cae .pend .dug:nth-child(2)')
    s.wait_for_function("document.querySelector('.cae .cdu').textContent"
                        ".startsWith('Durduruldu')", timeout=10_000)
    assert s.locator('.cae .cso tr').count() == 0
    # sunucunun reddi adıyla ve işaretlenmeden yazılır
    s.route('**/api/cae-transfer', lambda r: r.fulfill(
        status=422, content_type='application/json', body=json.dumps({
            'status': 'error', 'error': 'yeni_kod', 'message': '<b>x</b> y'})))
    s.click('.cae .dug.ana')
    s.wait_for_function("document.querySelector('.cae .cdu').textContent"
                        ".includes('<b>x</b> y')", timeout=10_000)
    assert s.locator('.cae .cdu b').count() == 0
    s.uncheck('.cae input[value=wall_structural]')
    assert s.locator('.cae .dug.ana').is_disabled()
    assert s.hatalar == []
    s.close()


def test_sozluk_iki_dilde_esit():
    from tests.ui.test_ui_aktarim import UI
    m = (UI / 'i18n' / 'i18n_ui_aktarim.js').read_text('utf-8')
    en, tr = (re.findall(r"'(ui\.ak\.cae\.[^']+)': '((?:[^'\\]|\\.)*)'", b)
              for b in m.split('\n        tr: {'))
    assert [k for k, _ in en] == [k for k, _ in tr] and len(en) > 60
    for (k, a), (_, b) in zip(en, tr):
        assert set(re.findall(r'\{\w+\}', a)) == set(re.findall(r'\{\w+\}', b)), k
    kullanilan = (UI / 'js' / 'aktarim' / 'cae.js').read_text('utf-8')
    for k in re.findall(r"T\(A\('([\w.]+)'\)", kullanilan):
        assert f'ui.ak.cae.{k}' in dict(en), k


@pytest.mark.parametrize('tur', ['hibrit', 'kati'])
def test_isil_model_ekranin_kendi_govdesiyle(tarayici, yanit, tur):  # noqa: F811
    """2B ısıl: gaz profili gövdesi analiz ekranının kurucusundan gelir; deste iner."""
    s = _dinle(_sayfa(tarayici, tur, yanit(tarayici, tur),
                      viewport={'width': 1440, 'height': 900}))
    istek = []
    s.on('request', lambda r: istek.append(r.post_data_json)
         if r.url.endswith('/api/cae-transfer') else None)
    _pencere(s)
    s.uncheck('.cae input[value=wall_structural]')
    s.check('.cae input[value=wall_thermal]')
    _, icerik = _hazirla(s)
    m = _tablo_dosyayla_ayni(s, icerik)
    assert [n for n in icerik if n.endswith('_thermal.inp')], m['not_published']
    assert [n for n in icerik if n.endswith('solve_thermal.mac')]
    kurucu = s.evaluate('ThermalFeaPanel._buildWallProfileBody('
                        'window.currentResults).body')
    assert istek[0]['wall_requests']['wall_profile'] == kurucu
    assert s.hatalar == [] and s.konsol == []
    s.close()

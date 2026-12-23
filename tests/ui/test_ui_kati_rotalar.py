"""Yeni katı sayfası (/yeni/kati): rota, form şemasının tek kaynağı, sözlük."""
import json
import pathlib
import re
from html.parser import HTMLParser

import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
UI = KOK / 'hrma/static/ui'
KATI = UI / 'js/kati'


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def eski(istemci):
    return istemci.get('/solid').get_data(as_text=True)


@pytest.fixture(scope='module')
def sema(eski):
    from hrma.ui_kati import kati_form_semasi
    return kati_form_semasi(eski)


def test_sayfa_acilir_ve_eski_sayfalar_durur(istemci):
    for yol in ('/yeni/kati', '/yeni', '/yeni/sivi', '/', '/hybrid', '/solid',
                '/liquid'):
        assert istemci.get(yol).status_code == 200, yol


def test_sayfanin_istedigi_dosyalar_var_ve_yerel(istemci):
    html = istemci.get('/yeni/kati').get_data(as_text=True)
    adresler = re.findall(r'(?:src|href)="([^"]+)"', html)
    assert len(adresler) > 15
    for a in adresler:
        assert a.startswith('/static/'), a
        assert istemci.get(a).status_code == 200, a
    for js in KATI.glob('*.js'):
        for a in re.findall(r"^import .* from '(\.[^']+)'",
                            js.read_text('utf-8'), re.M):
            assert (js.parent / a).resolve().is_file(), (js.name, a)


class _EskiForm(HTMLParser):
    """Eski sayfadaki denetimleri şema okuyucusundan bağımsız toplar."""

    def __init__(self):
        super().__init__()
        self.alan, self.secici, self.bitti = {}, None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get('id') == 'results':
            self.bitti = True
        if self.bitti:
            return
        if tag in ('input', 'select') and a.get('id') \
                and a.get('type') != 'file' and a['id'] != 'langSelect':
            self.alan[a['id']] = {'nitelik': a, 'secenek': []}
            self.secici = a['id'] if tag == 'select' else None
        elif tag == 'option' and self.secici:
            self.alan[self.secici]['secenek'].append(a.get('value', ''))

    def handle_endtag(self, tag):
        if tag == 'select':
            self.secici = None


def test_form_semasi_eski_sayfanin_girdileriyle_ayni(eski, sema):
    p = _EskiForm()
    p.feed(eski)
    alinan = {a['alan']: a for a in sema['alanlar']}
    assert len(alinan) == len(sema['alanlar'])
    # 3.1.0: iki isteğe bağlı lüle girdisi yalnız yeni sayfada; boş açılır
    ek = {'fixed_throat_diameter_mm', 'fixed_expansion_ratio'} - set(p.alan)
    assert set(alinan) - ek | set(sema['katalog']) == set(p.alan)
    for ad in ek:
        assert alinan[ad]['nitelik']['value'] == '', ad
    for ad, e in p.alan.items():
        y = alinan.get(ad) or sema['katalog'][ad]
        for k in ('type', 'min', 'max', 'step', 'value'):
            assert y['nitelik'].get(k) == e['nitelik'].get(k), (ad, k)
        for k in ('readonly', 'checked'):
            assert (k in y['nitelik']) == (k in e['nitelik']), (ad, k)
        assert [s['value'] for s in y.get('secenekler', [])] == e['secenek']
    for a in alinan.values():
        assert a['etiket']['metin'] and a['etiket']['anahtar'], a['alan']


def test_monte_carlo_ornek_sayisi_eski_sayfadan(eski, sema):
    m = re.search(r'<input[^>]*id="mc_n_samples"[^>]*>', eski).group(0)
    n = dict(re.findall(r'([\w-]+)="([^"]*)"', m))
    for k in ('min', 'max', 'value', 'step'):
        assert sema['monte_carlo']['nitelik'][k] == n[k]


def test_yapisi_degisen_sayfa_eksik_form_vermez(eski):
    from hrma.ui_kati import kati_form_semasi
    with pytest.raises(RuntimeError, match='malzeme'):
        kati_form_semasi(eski.replace('solidMaterialRegistry', 'baska'))
    with pytest.raises(RuntimeError):
        kati_form_semasi('<div id="results"></div>')


def test_her_alanin_ekranda_tek_yeri_var(sema):
    js = (KATI / 'form.js').read_text('utf-8')
    blok = js[js.index('export const TASLAK'):]
    blok = blok[:blok.index('];')]
    adlar = [x for g in re.findall(r"\['\w+', \[(.*?)\]\]", blok, re.S)
             for x in re.findall(r"'(\w+)'", g)]
    assert len(adlar) == len(set(adlar))
    assert set(adlar) == {a['alan'] for a in sema['alanlar']}


def _sozluk(metin, onek):
    en = metin[metin.index('en: {'):metin.index('tr: {')]
    tr = metin[metin.index('tr: {'):]
    al = lambda b: dict(re.findall(                       # noqa: E731
        r"'(" + onek + r"[^']+)': "
        r"('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")", b))
    return al(en), al(tr)


SOZLUKLER = {'i18n_ui_kati': (UI / 'i18n/i18n_ui_kati.js', r'ui\.'),
             'imalat': (KATI / 'imalat.js', r'ui\.im\.')}


@pytest.mark.parametrize('ad', list(SOZLUKLER))
def test_sozluk_iki_dilde_ayni_anahtarlar(ad):
    yol, onek = SOZLUKLER[ad]
    en, tr = _sozluk(yol.read_text('utf-8'), onek)
    assert len(en) > 80
    assert set(en) == set(tr)
    ayrac = lambda m: sorted(re.findall(r'\{\w+\}', m))   # noqa: E731
    for k in en:
        assert ayrac(en[k]) == ayrac(tr[k]), k
        assert not re.search(r'\bl[üu]le', tr[k], re.I), k


def test_kodda_gecen_anahtarlar_sozlukte():
    bilinen = set()
    for yol, onek in [*SOZLUKLER.values(),
                      (UI / 'i18n/i18n_ui.js', r'ui\.')]:
        bilinen |= set(_sozluk(yol.read_text('utf-8'), onek)[0])
    # bileşenlerin kendi getirdiği sözlükler; 'ui.ucus' uçuş kulvarınındır ve
    # yalnız I18N.has ile, varsa kullanılır
    for f in ('sivi_sozluk.js', 'kararlilik.js'):
        bilinen |= set(re.findall(r"""["'](ui\.(?:sb|kr)\.[\w.]+)["']\s*:""",
                                  (KATI / f).read_text('utf-8')))
    bilinen.add('ui.ucus')
    eski = ''.join((KOK / 'hrma/static/js' / f).read_text('utf-8') for f in (
        'i18n_pages.js', 'i18n_common.js', 'i18n_charts.js'))
    for js in KATI.glob('*.js'):
        for k in re.findall(r"'((?:ui|solid|panel)\.[\w.]+\w)'(?!: ')",
                            js.read_text('utf-8')):
            if k.endswith('_'):          # sonuna sunucu kodu eklenen önek
                assert f"'{k}" in eski, (js.name, k)
                continue
            assert k in bilinen or f"'{k}'" in eski, (js.name, k)


def test_imalat_bileseni_motor_adindan_bagimsiz():
    """Ortak bileşen: motor adı, eski katı sayfası anahtarı, form modülü yok."""
    js = (KATI / 'imalat.js').read_text('utf-8')
    kod = js[js.index('/* ---------- küçük DOM'):]
    for yasak in ('solid', 'hybrid', 'liquid', 'hibrit', 'kati_', 'ui.kt.',
                  'form.js', 'innerHTML'):
        assert yasak not in kod, yasak


def test_sablonda_sema_guvenli_gomulur(istemci, sema):
    html = istemci.get('/yeni/kati').get_data(as_text=True)
    m = re.search(r'id="formSemasi">(.*?)</script>', html, re.S)
    assert '<' not in m.group(1)
    assert json.loads(m.group(1)) == sema

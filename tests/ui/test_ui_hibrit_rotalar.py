"""Yeni hibrit ekranı (/yeni/hibrit): rota, formun ve kuralların tek kaynağı,
sözlük."""
import html as html_modulu
import json
import pathlib
import re

import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
UI = KOK / 'hrma/static/ui'
JS = sorted((UI / 'js/hibrit').glob('*.js'))
SOZLUK = UI / 'i18n/i18n_ui_hibrit.js'


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def eski(istemci):
    return istemci.get('/hybrid').get_data(as_text=True)


@pytest.fixture(scope='module')
def yeni(istemci):
    return istemci.get('/yeni/hibrit').get_data(as_text=True)


@pytest.fixture(scope='module')
def kurallar(istemci):
    return istemci.get('/yeni/hibrit/form_kurallari.js')


def test_sayfa_acilir_ve_oteki_sayfalar_durur(istemci):
    for yol in ('/yeni/hibrit', '/', '/hybrid', '/solid', '/liquid', '/yeni',
                '/yeni/sivi'):
        assert istemci.get(yol).status_code == 200, yol


def test_sayfanin_istedigi_dosyalar_var_ve_yerel(istemci, yeni):
    adresler = re.findall(r'<(?:script|link)[^>]*(?:src|href)="([^"]+)"', yeni)
    assert len(adresler) > 15
    for a in adresler:
        assert a.startswith(('/static/', '/yeni/')), a
        assert istemci.get(a).status_code == 200, a


def _alanlar(metin):
    """Öğe kimliği -> nitelikler (input, select, textarea)."""
    metin = re.sub(r'<!--.*?-->', '', metin, flags=re.S)
    o = {}
    for m in re.finditer(r'<(input|select|textarea)\b([^>]*)>', metin):
        n = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(2)))
        if n.get('id'):
            o[n['id']] = n
    return o


def test_form_eski_sayfanin_dugumleridir(eski, yeni):
    """Hesap gövdesinin okuduğu her bölüm, nitelikleriyle, aynen taşınır."""
    form = yeni[yeni.index('<section id="eskiForm"'):]
    form = form[:form.index('form_kurallari.js')]
    alinan = _alanlar(form)
    beklenen = _alanlar(eski[eski.index('<!-- Motor Info Panel -->'):
                             eski.index('id="analysis_panel"')])
    # yörünge/araç sekmesi: açılışından sonuç panelinin başına kadar
    beklenen.update(_alanlar(eski[eski.index('<div id="trajectory_tab"'):
                                  eski.index('id="resultsPanel"')]))
    assert len(beklenen) > 50
    for ad, n in beklenen.items():
        assert alinan.get(ad) == n, ad
    for ad in ('wall_thickness', 'safety_factor', 'cooling_channels',
               'pressure_drop_percent', 'n_holes_override', 'hole_pattern',
               'chamber_length_override', 'ambient_temp'):
        assert alinan.get(ad) == _alanlar(eski)[ad], ad


def test_her_alanin_ekranda_adli_yeri_var(yeni):
    """TASLAK gruplaması eksiksiz; alan iki gruba yazılmamış."""
    js = (UI / 'js/hibrit/form.js').read_text(encoding='utf-8')
    blok = js[js.index('export const TASLAK'):]
    blok = re.sub(r'\{ ad:.*?\} \}', '', blok[:blok.index('\n];')])
    adlar = [x for grup in re.findall(r"\['\w+', \[(.*?)\]\]", blok, re.S)
             for x in re.findall(r"'(\w+)'", grup)]
    assert len(adlar) == len(set(adlar))
    form = yeni[yeni.index('<section id="eskiForm"'):]
    alanlar = set(_alanlar(form[:form.index('form_kurallari.js')]))
    assert set(adlar) - {'dynamic_params'} == alanlar


def test_kurallar_eski_sayfanin_islevleridir(eski, kurallar):
    """İstek gövdesini kuran işlev kaynaktakiyle karakteri karakterine aynı."""
    metin = kurallar.get_data(as_text=True)
    assert kurallar.mimetype == 'text/javascript'
    for ad in ('getFormData', 'validateFormData', 'updateOxidizerProperties',
               'updateInjectorParams', 'applyTankPressureMode'):
        im = re.search(r'(?:async )?function %s\(' % ad, metin)
        assert im, ad
        govde = metin[im.start():im.start() + 1500]
        assert govde in eski, ad
    app_js = (KOK / 'hrma/static/js/app.js').read_text(encoding='utf-8')
    im = metin.index('function collectResultWarnings(')
    assert metin[im:im + 2000] in app_js


def test_kural_kaynagi_degisirse_sayfa_yarim_acilmaz(eski):
    from hrma.ui_hibrit import form_html, form_kurallari
    with pytest.raises(RuntimeError, match='getFormData'):
        form_kurallari(eski.replace('function getFormData()',
                                    'function getFormData2()'))
    with pytest.raises(RuntimeError, match='markup'):
        form_html(eski.replace('<div id="designConfigPanel"', '<div id="x"'))


def test_betik_tarayici_ozel_durumlari():
    """Yorum, dize, düzenli ifade ve şablon içindeki ayraçlar sayılmaz."""
    from hrma.ui_hibrit import betikten_sec
    js = '''
    // function yorum() {
    const A = /[/}]+/g, B = '}';
    function f(x) { return x.replace(/\\{(\\w)\\}/g, `a${ {k: "}"}.k }`) + A; }
    function g() { return f(1) / 2 / B; }
    function h() { return dis(1); }
    if (window.I18N) { window.I18N.onChange(g); }
    '''
    metin, disari = betikten_sec(js, ('g',))
    assert 'function g' in metin and 'function f' in metin and 'const A' in metin
    assert 'function h' not in metin and 'onChange' not in metin
    assert disari == set()
    metin, disari = betikten_sec(js, ('h',), ('onChange(g)',))
    assert 'function g' in metin and 'dis' in disari


def _sozluk():
    s = SOZLUK.read_text(encoding='utf-8')
    en, tr = s[s.index('en: {'):s.index('tr: {')], s[s.index('tr: {'):]
    al = lambda b: dict(re.findall(                          # noqa: E731
        r"^\s+'((?:[^'\\]|\\.)+)': '((?:[^'\\]|\\.)*)'", b, re.M))
    return al(en), al(tr)


def test_sozluk_iki_dilde_ayni_anahtar_ve_degiskenler():
    en, tr = _sozluk()
    assert len(en) > 400
    assert set(en) == set(tr)
    for k in en:
        assert en[k] and tr[k], k
        assert set(re.findall(r'\{\w+\}', en[k])) == \
            set(re.findall(r'\{\w+\}', tr[k])), k


def test_kodda_gecen_anahtarlar_sozlukte():
    en, _ = _sozluk()
    ortak = (UI / 'i18n/i18n_ui.js').read_text(encoding='utf-8')
    bilinen = set(en) | set(re.findall(r"'(ui\.[\w.]+)':", ortak))
    for js in JS:
        for k in re.findall(r"'(ui\.[\w.]*\w)'",
                            js.read_text(encoding='utf-8')):
            assert k in bilinen, (js.name, k)


def test_turkce_metinde_nozul_terimi():
    _, tr = _sozluk()
    assert not [k for k, v in tr.items() if re.search(r'l[üu]le', v, re.I)]


def test_yanittan_gelen_metin_kacissiz_basilmaz():
    """Bölümler sunucu metnini yalnız textContent ile yazar."""
    js = (UI / 'js/hibrit/sonuc.js').read_text(encoding='utf-8')
    blok = js[js.index('  blok(s, b) {'):js.index('  sekil(k, ad)')]
    for ifade in re.findall(r'innerHTML = `([^`]*)`', blok):
        for deger in re.findall(r'\$\{([^}]*)\}', ifade):
            assert deger.startswith(('b.durum', 'ISARET[')), deger
    assert html_modulu.escape('<') == '&lt;'


def test_kural_betigi_ayni_sayfaya_ikinci_kez_yuklenebilir(kurallar, tmp_path):
    """Analiz ekranındaki "Motoru yeniden hesapla" betiği ikinci kez yükler.

    Aynı genel kapsamda ikinci koşu ``SyntaxError: ... has already been
    declared`` VERMEMELİ. Belge olmadığı için çalışma hatası beklenir; sınanan
    yalnız bildirimdir."""
    import shutil
    import subprocess
    if not shutil.which('node'):
        pytest.skip('node yok')
    js = tmp_path / 'kurallar.js'
    js.write_text(kurallar.get_data(as_text=True), encoding='utf-8')
    r = subprocess.run(['node', '-', str(js)], input="""
const vm = require('vm'), s = require('fs').readFileSync(process.argv[2], 'utf8');
const c = vm.createContext({console}), adlar = [];
for (let i = 0; i < 2; i++) { try { vm.runInContext(s, c); adlar.push('yok'); } catch (e) { adlar.push(e.name + ': ' + e.message); } }
console.log(JSON.stringify(adlar));""", capture_output=True, text=True, timeout=60)
    adlar = json.loads(r.stdout)
    assert len(adlar) == 2 and not [a for a in adlar if a.startswith('SyntaxError')], adlar

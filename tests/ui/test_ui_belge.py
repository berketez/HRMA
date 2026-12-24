"""Belge ekranları (/yeni/formuller, /kilavuz, /surum-notlari, /ayarlar).

Ölçütler: docs/scofield/raw/OH/V310/ekran-belge/OLCUT.md. Kılavuz kaynağı
seyrek çıkarılmış ağaçta diskte yoktur; o zaman aynı dosyalar git
nesnelerinden geçici dizine açılır (atlama yok).
"""
import json
import pathlib
import re
import subprocess
from collections import Counter
from html.parser import HTMLParser

import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
UI = KOK / 'hrma/static/ui'
BELGE_JS = UI / 'js/belge'
SOZLUK = UI / 'i18n/i18n_ui_belge.js'
SAYFALAR = ('/yeni/formuller', '/yeni/kilavuz', '/yeni/surum-notlari',
            '/yeni/ayarlar')
DILLER = ('tr', 'en')
#: Kılavuzların bölüm, şekil ve tablo sayısı. İki dil aynı içeriktedir
#: (tests/test_v310_kilavuz_esitlik.py). Yama 02 bir şekil ekler: 56.
KILAVUZ_SAYI = {'tr': (31, 56, 128), 'en': (31, 56, 128)}

#: /formulas'ın bugünkü sayımı (A10 formül denetiminden sonra): bağıntı kutusu,
#: numaralı konu, değişken tablosu satırı, not kutusu. Kutuların her biri
#: ``tests/support/formul_latex.py`` kaydıyla ayrıca tek tek sınanır.
KUTU, BOLUM, HUCRE, NOT = 168, 71, 200, 24


@pytest.fixture(scope='module', autouse=True)
def kilavuz_dizini(tmp_path_factory):
    dizin = KOK / 'docs/user_guide'
    if not list(dizin.glob('*.tex')):
        kap = tmp_path_factory.mktemp('kilavuz')
        tar = subprocess.run(
            ['git', '-C', str(KOK), 'archive', 'HEAD', 'docs/user_guide'],
            capture_output=True, check=True).stdout
        subprocess.run(['tar', '-x', '-C', str(kap)], input=tar, check=True)
        dizin = kap / 'docs/user_guide'
    mp = pytest.MonkeyPatch()
    mp.setenv('HRMA_GUIDE_DIR', str(dizin))
    yield dizin
    mp.undo()


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def eski_formul(istemci):
    return istemci.get('/formulas').get_data(as_text=True)


# --------------------------------------------------------- rotalar ve kaynak

def test_sayfalar_acilir_ve_eski_sayfalar_durur(istemci):
    for yol in SAYFALAR + ('/yeni', '/yeni/sivi', '/yeni/hibrit',
                           '/yeni/kati', '/', '/formulas', '/hybrid'):
        assert istemci.get(yol).status_code == 200, yol


def test_istenen_dosyalar_var_ve_yerel(istemci):
    for yol in SAYFALAR:
        html = istemci.get(yol).get_data(as_text=True)
        adresler = re.findall(r'<(?:script|link)[^>]*(?:src|href)="([^"]+)"',
                              html)
        assert len(adresler) > 8
        for a in adresler:
            assert a.startswith('/static/'), a
            assert istemci.get(a).status_code == 200, a
    for js in BELGE_JS.glob('*.js'):
        for a in re.findall(r"from '(\.[^']+)'", js.read_text('utf-8')):
            assert (js.parent / a).resolve().is_file(), (js.name, a)


class _Govde(HTMLParser):
    """Eski sayfanın .container içeriği; ui_belge okuyucusundan bağımsız."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ac, self.derin, self.toc = False, 0, 0
        self.anahtar, self.etiket, self.metin = Counter(), Counter(), []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get('class') == 'container':
            self.ac = True
        if not self.ac:
            return
        if tag == 'div':
            self.derin += 1
            if a.get('class') == 'toc':
                self.toc = self.derin
        if self.toc and a.get('class') != 'toc-note':
            return
        self.etiket[tag] += 1
        for s in (a.get('class') or '').split():
            self.etiket['.' + s] += 1
        if 'data-model-gap' in a:
            self.etiket['model-gap'] += 1
        if a.get('data-i18n'):
            self.anahtar[a['data-i18n']] += 1

    def handle_endtag(self, tag):
        if self.ac and tag == 'div':
            if self.toc == self.derin:
                self.toc = 0
            self.derin -= 1
            self.ac = self.derin > 0

    def handle_data(self, data):
        if self.ac and not self.toc:
            self.metin.append(data)


def _tex(metin):
    return Counter(x.strip() for x in re.findall(r'\$([^$]+)\$', metin))


def _gez(d, f):
    if isinstance(d, list):
        f(d)
        for c in d[2:]:
            _gez(c, f)


def _formul_dugumleri(b):
    for d in b['baslik'] + b['dip'] + ([b['not']] if b['not'] else []):
        yield d
    for x in b['bolumler']:
        yield x['baslik']
        yield from x['giris']
        for a in x['alt']:
            yield a['baslik']
            yield from a['govde']


def test_formul_agaci_eski_sayfayla_ayni(eski_formul):
    from hrma.ui_belge import formul_belgesi
    e = _Govde()
    e.feed(re.sub(r'<!--.*?-->', '', eski_formul, flags=re.S))
    b = formul_belgesi(eski_formul)
    etiket, anahtar, tex = Counter(), Counter(), Counter()

    def al(d):
        n = d[1] or {}
        if d[0] == 'm':
            tex[d[2]] += 1
            return
        etiket[d[0]] += 1
        anahtar.update([n['data-i18n']] if n.get('data-i18n') else [])
        etiket['model-gap'] += 'data-model-gap' in n
        for s in n.get('class', '').split():
            etiket['.' + s] += 1
    for d in _formul_dugumleri(b):
        _gez(d, al)
    # metin düğümleri tek tek taranır: "$1000" para birimidir, formül değil
    beklenen = Counter()
    for t in e.metin:
        beklenen += _tex(t)
    assert tex == beklenen and sum(tex.values()) > 300
    assert anahtar == e.anahtar
    for k in ('.formula-box', '.formula-illustrative', '.info', 'table', 'tr',
              'th', 'td', 'h2', 'code', 'strong', 'model-gap'):
        assert etiket[k] == e.etiket[k], k
    assert etiket['.formula-box'] == KUTU and etiket['h2'] == 14
    assert etiket['h3'] == e.etiket['h3'] == BOLUM and etiket['model-gap'] == 5


def test_her_konunun_turu_var(eski_formul):
    from hrma.ui_belge import FORMUL_TURLERI, formul_belgesi
    b = formul_belgesi(eski_formul)
    nolar = {a['no'] for x in b['bolumler'] for a in x['alt']}
    nolar |= {x['no'] for x in b['bolumler']}
    assert set(FORMUL_TURLERI) <= nolar
    for x in b['bolumler']:
        for a in x['alt']:
            assert a['tur'] and set(a['tur']) <= {'ortak', 'hibrit', 'kati',
                                                  'sivi'}, a['no']
    ad = {x['no']: x['baslik'][2] for x in b['bolumler']}
    assert ('Solid' in ad['4'] and 'Liquid' in ad['5']
            and 'Hybrid' in ad['6'])


def test_sablona_eklenen_formul_kod_degismeden_gelir(eski_formul):
    from hrma.ui_belge import formul_belgesi
    ek = ('<div class="section" id="deneme"><h2>15. New</h2><h3>15.1 A</h3>'
          '<div class="formula-box">$x_{yeni} = 1$</div></div>'
          '<div class="footer">')
    b = formul_belgesi(eski_formul.replace('<div class="footer">', ek, 1))
    assert b['bolumler'][-1]['kimlik'] == 'deneme'
    assert ['m', None, 'x_{yeni} = 1'] in b['bolumler'][-1]['alt'][0][
        'govde'][0]


def test_formul_sayfasi_okunamazsa_bos_gosterilmez():
    from hrma.ui_belge import formul_belgesi
    with pytest.raises(RuntimeError):
        formul_belgesi('<html><body>yapı değişti</body></html>')


# ------------------------------------------------------------------- kılavuz

def _tex_kaynagi(dizin, dil):
    from hrma.ui_belge import KILAVUZ_TEX
    s = (dizin / KILAVUZ_TEX[dil]).read_text('utf-8')
    s = s[s.index('\\begin{document}'):]
    return re.sub(r'(?m)(?<!\\)%.*$', '', s)


@pytest.mark.parametrize('dil', DILLER)
def test_kilavuz_ogeleri_kaynakla_ayni(kilavuz_dizini, dil):
    from hrma.ui_belge import kilavuz_belgesi
    s, b = _tex_kaynagi(kilavuz_dizini, dil), kilavuz_belgesi(dil)
    n = Counter()
    for x in b['bolumler']:
        for d in x['govde']:
            _gez(d, lambda e: n.update([e[0]]))

    def say(oruntu):
        return len(re.findall(oruntu, s))
    nb, ns, nt = KILAVUZ_SAYI[dil]
    assert b['bilinmeyen'] == [] and b['cozulmeyen'] == []
    assert len(b['bolumler']) == say(r'\\section\{') == nb
    assert n['h3'] == sum(len(x['alt']) for x in b['bolumler']) == say(
        r'\\subsection\{')
    assert n['h4'] == say(r'\\subsubsection\*?\{')
    assert n['figure'] == say(r'\\ekran\{') == ns
    assert n['table'] == say(r'\\begin\{(?:tabular|longtable)\}') == nt
    assert n['caption'] == say(r'\\caption\{')
    assert n['li'] + n['dt'] == say(r'\\item\b')
    assert n['a'] >= say(r'\\ref\{') - 5          # 1'i kapakta


@pytest.mark.parametrize('dil', DILLER)
def test_kilavuz_sozcukleri_kaybolmaz(kilavuz_dizini, dil):
    """Kaynağın her sözcüğü (komut adı, etiket ve ölçü dışında) ekranda."""
    from hrma.ui_belge import duz_metin, kilavuz_belgesi
    s = _tex_kaynagi(kilavuz_dizini, dil).replace('\\allowbreak{}', '')
    s = re.sub(r'\\endhead.*?\\endlastfoot', '', s, flags=re.S)
    s = re.sub(r'\\begin\{(?:longtable|tabular|itemize|enumerate|description|'
               r'table)\}.*', '', s)                # sütun ve liste biçimi
    s = re.sub(r'\\ekran\{[^}]*\}', '', s)
    s = re.sub(r'\\(?:label|ref|begin|end|color|vspace\*?|addcontentsline|'
               r'shorthandoff|fontsize|href)\{[^}]*\}(?:\{\w+\})?', ' ', s)
    s = re.sub(r'\{(?:fig|tab|sec):[\w-]+\}', ' ', s)
    s = re.sub(r'\$[^$]*\$|\\\[.*?\\\]', ' ', s, flags=re.S)
    s = re.sub(r'\\[A-Za-z]+\*?', ' ', s)
    b = kilavuz_belgesi(dil)
    ekran = duz_metin(['', None] + b['kapak']) + ' '.join(
        '%s %s %s' % (x['ad'], x['kisim'], duz_metin(['', None] + x['govde']))
        for x in b['bolumler'])
    soz = re.compile(r'[^\W\d_]{3,}')
    eksik = set(soz.findall(s)) - set(soz.findall(ekran))
    # sözcüğü bölen \textsubscript gibi biçimler iki yanda ayrı bölünür
    eksik = {w for w in eksik if w not in re.sub(r'[\W\d_]', '', ekran)}
    assert eksik <= {'arabic', 'linewidth', 'cyan', 'hrmadark', 'part',
                     'toc'}, sorted(eksik)[:40]


def test_kilavuz_gorselleri_ve_dizin_gezinme(istemci, kilavuz_dizini):
    from hrma.ui_belge import kilavuz_belgesi
    for dil in DILLER:
        for g in set(kilavuz_belgesi(dil)['gorseller']):
            assert (kilavuz_dizini / g).is_file(), g
    ornek = kilavuz_belgesi('tr')['gorseller'][0]
    r = istemci.get('/yeni/kilavuz/gorsel/' + ornek)
    assert r.status_code == 200 and r.mimetype == 'image/png'
    for ad in ('HRMA-Kullanma-Kilavuzu-TR.tex', '../user_guide/' + ornek,
               '..%2F..%2FREADME.md', 'img/yok.png', '/etc/passwd'):
        assert istemci.get('/yeni/kilavuz/gorsel/' + ad,
                           follow_redirects=True).status_code == 404, ad


def test_kilavuz_kaynagi_yoksa_adiyla_soylenir(istemci, tmp_path,
                                               monkeypatch):
    monkeypatch.setenv('HRMA_GUIDE_DIR', str(tmp_path))
    r = istemci.get('/yeni/kilavuz/icerik.json?dil=tr')
    assert r.status_code == 404
    assert r.get_json()['error'] == 'guide_source_missing'
    assert 'bolumler' not in r.get_json()


def test_texe_eklenen_bolum_kod_degismeden_gelir(kilavuz_dizini, tmp_path):
    from hrma.ui_belge import _KilavuzOkuyucu
    tex = r'''\begin{document}
\section{Bir}\label{sec:a}
Yüzde 5\%, \ui{Düğme}, bkz. \ref{tab:t} ve \bilinmeyenkomut{x}.
\begin{table}[htbp]\caption{T}\label{tab:t}
\begin{tabular}{ll}\toprule A & B \\ \midrule 1 \& 2 & \multicolumn{1}{l}{3} \\
\bottomrule\end{tabular}\end{table}
\appendix \section{Ek}
\end{document}'''
    o = _KilavuzOkuyucu(tex, 'tr')
    assert [b['no'] for b in o.bolumler] == ['1', 'A']
    p, tablo = o.bolumler[0]['govde']
    assert p[2].startswith('Yüzde 5%') and ['i', None, 'Düğme'] in p
    assert ['a', {'href': '#tablo-1.1'}, '1.1'] in p
    assert tablo[-1][2][2] == ['td', None, '1 & 2']
    # tanınmayan komut düşmez: ham adı ekranda, adı bekçide
    assert o.bilinmeyen == {'bilinmeyenkomut'} and any(
        '\\bilinmeyenkomut' in x for x in p if isinstance(x, str))


def test_kilavuz_paketleme(kilavuz_dizini, tmp_path):
    """Paket betiği yalnız metni ve anılan görselleri taşır."""
    from hrma.ui_belge import KILAVUZ_TEX, kilavuz_belgesi, kilavuz_paketle
    n = kilavuz_paketle(tmp_path / 'k')
    dosya = [p for p in (tmp_path / 'k').rglob('*') if p.is_file()]
    beklenen = {g for d in DILLER for g in kilavuz_belgesi(d)['gorseller']}
    assert n == len(dosya) == len(beklenen) + 2
    for ad in KILAVUZ_TEX.values():
        assert (tmp_path / 'k' / ad).read_bytes() == (
            kilavuz_dizini / ad).read_bytes()


# -------------------------------------------------------------------- sözlük

def _sozluk():
    s = SOZLUK.read_text('utf-8')
    en, tr = s.split('        tr: {')
    oku = re.compile(r"^\s+'([\w.]+)': '((?:[^'\\]|\\.)*)',?$", re.M)
    return dict(oku.findall(en)), dict(oku.findall(tr))


def test_sozluk_iki_dilde_esit_ve_kullaniliyor():
    en, tr = _sozluk()
    assert set(en) == set(tr) and len(en) > 25
    for k in en:
        assert set(re.findall(r'\{\w+\}', en[k])) == set(
            re.findall(r'\{\w+\}', tr[k])), k
    assert not re.search('lüle', SOZLUK.read_text('utf-8'), re.I)
    kaynak = '\n'.join(p.read_text('utf-8') for p in BELGE_JS.glob('*.js'))
    kullanilan = set(re.findall(r"'(bl\.[\w.]+)'", kaynak))
    assert kullanilan == {k for k in en if k.startswith('bl.')}


def test_yanit_metni_html_sayilmaz():
    """innerHTML yalnız çerçevede, kaçışlı sözlük metniyle kullanılır."""
    for js in BELGE_JS.glob('*.js'):
        s = js.read_text('utf-8')
        assert 'insertAdjacentHTML' not in s and 'outerHTML' not in s
        for m in re.finditer(r'innerHTML\s*\+?=\s*(.*)', s):
            assert js.name in ('ortak.js', 'formuller.js'), js.name
            assert 'esc(' in m.group(1) or m.group(1).startswith(
                ('hap(', 'IK.ac', '`<a class="bgec"')), m.group(1)[:80]


# ------------------------------------------------------------------ tarayıcı

DENET = r'''() => {
  const g = innerWidth, r = {tasma: document.documentElement.scrollWidth - g, kucuk: [], ust: [], disari: [], adsiz: [], anahtar: [], ham: [], satir: 0};
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), kut = [];
  for (let n; (n = w.nextNode());) {
    const p = n.parentElement; if (!n.data.trim() || p.closest('script,style,svg,mjx-assistive-mml,option,.gizli,.tooltip-text,.bgec') || !p.offsetParent) continue;
    const c = getComputedStyle(p); if (c.visibility === 'hidden' || c.opacity === '0') continue;
    if (parseFloat(c.fontSize) < 12 && !p.closest('sub,sup')) r.kucuk.push(n.data.trim().slice(0, 40));
    if (/^(bl|ui|fx|shell|release|update|guide)\.[\w.]+$/.test(n.data.trim())) r.anahtar.push(n.data.trim());
    if (/\$[^$]+\$|\\\(|\*\*/.test(n.data) && !p.closest('.mat')) r.ham.push(n.data.trim().slice(0, 60));
    const q = document.createRange(); q.selectNodeContents(n); for (const b of q.getClientRects()) if (b.width > 1 && b.height > 1) kut.push([b, p, n.data.trim().slice(0, 30)]);
  }
  const ic = (b, p) => { for (let k = p; k && k !== document.body; k = k.parentElement) { const c = getComputedStyle(k); if (/auto|scroll|hidden/.test(c.overflowX + c.overflowY)) { const a = k.getBoundingClientRect(); if (b.bottom <= a.top + 1 || b.top >= a.bottom - 1 || b.right <= a.left + 1 || b.left >= a.right - 1) return false; } } return b.bottom > 0 && b.top < innerHeight; };
  const v = kut.filter(([b, p]) => ic(b, p));
  for (let i = 0; i < v.length; i++) for (let j = i + 1; j < v.length; j++) { const [a, pa, ta] = v[i], [b, pb, tb] = v[j]; if (pa === pb || pa.contains(pb) || pb.contains(pa)) continue; const x = Math.min(a.right, b.right) - Math.max(a.left, b.left), y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top); if (x > 2 && y > Math.min(a.height, b.height) * .35) r.ust.push([ta, tb]); }
  v.forEach(([b, p, t]) => { if (b.right > g + 1 && !p.closest('.tkap,.formula-box,.sag,.hap')) r.disari.push(t); });
  document.querySelectorAll('a,button,input,select,textarea,[role=button]').forEach(e => { if (!e.offsetParent) return; if (!(e.getAttribute('aria-label') || e.textContent.trim() || (e.labels && [...e.labels].map(l => l.textContent.trim()).join('')) || e.title || e.placeholder)) r.adsiz.push(e.outerHTML.slice(0, 90)); });
  document.querySelectorAll('.kgovde>p,.kgovde>ul>li,.kapak .bk-not p').forEach(p => { const q = document.createRange(), t2 = document.createTreeWalker(p, NodeFilter.SHOW_TEXT); let y = null, n = 0; for (let t; (t = t2.nextNode());) { if (t.parentElement.closest('.mat')) continue; for (let i = 0; i < t.length; i++) { q.setStart(t, i); q.setEnd(t, i + 1); const b = q.getBoundingClientRect(); if (!b.width) continue; if (y === null || b.top > y + 14) { r.satir = Math.max(r.satir, n); n = 0; y = b.top; } n++; } } r.satir = Math.max(r.satir, n); });
  return r;
}'''


@pytest.fixture()
def ac(tarayici):
    """``ac(yol, dil, genislik, dizgi=False, rota=...)`` -> sayfa."""
    b, kok = tarayici
    acik, hatalar = [], []

    def f(yol, dil='tr', genislik=1440, dizgi=False, rota=(), hazir=True):
        baglam = b.new_context(viewport={'width': genislik, 'height': 900})
        acik.append(baglam)
        p = baglam.new_page()
        p.on('pageerror', lambda e: hatalar.append(str(e)))
        p.add_init_script(
            "if(!localStorage.hrma_lang)localStorage.hrma_lang='%s'" % dil)
        if not dizgi:
            p.route('**/mathjax*', lambda r: r.fulfill(
                content_type='text/javascript',
                body='window.MathJax={startup:{promise:Promise.resolve()},'
                     'typesetPromise:async()=>{}};'))
        p.route('**/api/update/check', lambda r: r.fulfill(json={
            'available': False, 'current': '3.0.7', 'latest': '3.0.7',
            'source': 'api'}))
        for oruntu, g in rota:
            p.route(oruntu, g)
        p.goto(kok + yol)
        if hazir:
            p.wait_for_function("document.documentElement.dataset.hazir"
                                "==='1'", timeout=60000)
        return p
    yield f
    for baglam in acik:
        baglam.close()
    assert hatalar == []


FORMUL_OKU = r'''kok => { const k = document.querySelector(kok), s = x => x.replace(/\s+/g, ' ').trim(), dis = e => !e.closest('.toc') || e.matches('.toc-note');
  const tex = []; k.querySelectorAll('.mat').forEach(e => tex.push(e.dataset.tex)); if (!tex.length) { const w = document.createTreeWalker(k, NodeFilter.SHOW_TEXT); for (let n; (n = w.nextNode());) for (const m of n.data.matchAll(/\$([^$]+)\$/g)) tex.push(m[1].trim()); }
  const met = e => { const c = e.cloneNode(true); c.querySelectorAll('.mat').forEach(m => m.replaceWith('$' + m.dataset.tex + '$')); return s(c.textContent.replace(/\$\s*([^$]+?)\s*\$/g, '$$$1$$')); };
  return { tex: tex.sort(), hucre: [...k.querySelectorAll('.variable-table tr')].map(r => [...r.children].map(met).join(' | ')).sort(), kutu: [...k.querySelectorAll('.formula-box')].map(met).sort(), not: [...k.querySelectorAll('.info:not(.onnot)')].map(met).sort(), p: [...k.querySelectorAll('p[data-i18n],p:has(strong)')].filter(dis).map(met).sort(), h: [...k.querySelectorAll('h1,h2,h3')].filter(dis).map(met).sort(), gap: k.querySelectorAll('[data-model-gap]').length }; }'''


@pytest.mark.parametrize('dil', DILLER)
def test_formuller_eski_sayfayla_ayni_ekranda(ac, dil):
    p = ac('/formulas', dil, hazir=False)
    p.wait_for_function("document.querySelector('#langSelect')")
    eski = p.evaluate(FORMUL_OKU, '.container')
    yeni = ac('/yeni/formuller', dil).evaluate(FORMUL_OKU, '.bgovde')
    assert len(eski['kutu']) == KUTU and len(eski['hucre']) == HUCRE
    assert len(eski['not']) == NOT and len(eski['h']) == 1 + 14 + BOLUM
    if dil == 'tr':       # eski ekranda çevrilmeyen tek cümle (ilanlı borç)
        for d in (eski, yeni):
            d['p'] = [x for x in d['p'] if not x.startswith(
                ('Sections 1-13', '1-13. bölümler'))]
    for k in eski:
        assert yeni[k] == eski[k], k


def test_formuller_dizilir(ac):
    p = ac('/yeni/formuller', dizgi=True)
    s = p.evaluate("() => ({n: document.querySelectorAll('.mat').length, "
                   "d: document.querySelectorAll('.mat mjx-container > svg')"
                   ".length, h: document.querySelectorAll('[data-mml-node="
                   "merror],mjx-merror').length})")
    assert s['n'] == s['d'] > 300 and s['h'] == 0
    assert p.evaluate(DENET)['ham'] == []


def _gorunen(p):
    return p.evaluate("[...document.querySelectorAll('.fo:not([hidden])')]"
                      ".map(e=>[e.id.slice(2),e.dataset.tur])")


def _ara(p, q):
    p.fill('#bara', q)
    p.wait_for_timeout(350)


def test_formul_suzgeci_ve_arama(ac):
    p = ac('/yeni/formuller')
    hepsi = _gorunen(p)
    ortak = {n for n, t in hepsi if t == 'ortak'}
    assert len(hepsi) == BOLUM
    for tur in ('hibrit', 'kati', 'sivi'):
        p.click('.bsuz [data-k=%s]' % tur)
        g = {n for n, _ in _gorunen(p)}
        assert g == ortak | {n for n, t in hepsi if tur in t.split()}
        assert len(g) < BOLUM and 'tur=' + tur in p.url
        nav = p.eval_on_selector_all('.bliste li li a', 'l=>l.length')
        assert nav == len(g)
    p.click('.bsuz [data-k=tum]')
    _ara(p, 'yanma hizi yasasi')                      # aksansız yazım
    assert ('4.1', 'kati') in [tuple(x) for x in _gorunen(p)]
    _ara(p, 'qqzz')
    assert _gorunen(p) == [] and 'qqzz' in p.inner_text('.bbos')
    p.keyboard.press('Escape')
    p.wait_for_timeout(350)
    assert len(_gorunen(p)) == BOLUM
    p = ac('/yeni/formuller?tur=kati', 'en')
    _ara(p, 'burn rate law')
    assert ['4.1', 'kati'] in _gorunen(p)


@pytest.mark.parametrize('dil', DILLER)
def test_kilavuzun_her_bolumu_ekranda(ac, istemci, dil):
    from hrma.ui_belge import duz_metin
    b = istemci.get('/yeni/kilavuz/icerik.json?dil=' + dil).get_json()
    p = ac('/yeni/kilavuz', dil)

    def yalin(s):
        return re.sub(r'\s+', '', s)
    kapak = yalin(p.evaluate("document.querySelector('.bgovde').textContent"))
    for d in b['kapak']:
        assert yalin(duz_metin(d)).translate(
            str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')) in kapak
    n = Counter()
    for x in b['bolumler']:
        p.evaluate('k=>{location.hash=k}', x['kimlik'])
        p.wait_for_function(
            "k=>document.querySelector('.kgovde h1')?.id===k",
            arg=x['kimlik'])
        s = p.evaluate(
            "()=>{const g=document.querySelector('.kgovde').cloneNode(true);g"
            ".querySelectorAll('.mat').forEach(e=>e.replaceWith(e.dataset.tex"
            "));return {m:[...g.childNodes].filter(e=>!(e.matches&&e.matches("
            "'.bbas,.bson2'))).map(e=>e.textContent).join(''),t:g.querySelectorAll('table')"
            ".length,f:g.querySelectorAll('figure img').length}}")
        beklenen = yalin(''.join(
            ((d[1] or {}).get('no') or '' if d[0] in ('h3', 'h4') else '')
            + duz_metin(d) for d in x['govde'])).translate(
                str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789'))
        assert yalin(s['m']) == beklenen, x['no']
        n.update(tablo=s['t'], sekil=s['f'])
    assert n == {'tablo': KILAVUZ_SAYI[dil][2], 'sekil': KILAVUZ_SAYI[dil][1]}


def test_kilavuz_arama_baglanti_ve_odak(ac):
    p = ac('/yeni/kilavuz#b-4')
    _ara(p, 'bogaz erozyonu')
    assert p.locator('.bson a').count() > 2
    assert 'boğaz' in p.inner_text('.bson').lower()
    p.locator('.bson a').first.click()
    p.wait_for_timeout(300)
    k = p.evaluate("[location.hash.slice(1),document.activeElement.id]")
    assert k[0] == k[1]
    p.goto(p.url.split('#')[0] + '#tablo-9.2')        # metindeki başvuru
    p.wait_for_function("document.querySelector('#tablo-9\\\\.2')")
    p.wait_for_timeout(300)
    r = p.evaluate("()=>{const a=document.querySelector('#tablo-9\\\\.2')."
                   "getBoundingClientRect(),b=document.querySelector('.bana')"
                   ".getBoundingClientRect();return a.top-b.top}")
    assert 0 <= r < 120
    # kaynağın kalıcı etiketi de adrestir (motor ekranı buraya bağlanabilir)
    p.evaluate("location.hash='tab:hib-oda'")
    p.wait_for_timeout(300)
    im = p.evaluate("()=>{const a=document.querySelector('.bana')"
                    ".getBoundingClientRect().top;return [...document"
                    ".querySelectorAll('.tkap')].find(t=>t"
                    ".getBoundingClientRect().top>=a).textContent}")
    assert 'Oda ve cidar' in im
    # görsel büyütülür, Esc kapatır
    # tembel yüklenen görselin düğmesi, yanına gelinene dek sıfır boydadır
    p.locator('.bgor').first.evaluate('e=>e.scrollIntoView()')
    p.locator('.bgor').first.click()
    assert p.locator('dialog.bbuyuk[open] img').count() == 1
    p.keyboard.press('Escape')
    p.wait_for_selector('dialog.bbuyuk', state='detached', timeout=5000)


def test_kilavuz_metni_yoksa_pdf_onerilir(ac):
    p = ac('/yeni/kilavuz', rota=[('**/icerik.json*', lambda r: r.fulfill(
        status=404, json={'message': 'x'}))])
    s = p.inner_text('.bana')
    assert 'bu kurulumda yok' in s and p.locator('.bana .dug').count() == 1
    assert p.locator('.bliste a').count() == 0


@pytest.mark.parametrize('dil', DILLER)
def test_surum_notlarinin_tamami_ekranda(ac, dil):
    v = json.loads((KOK / 'hrma/data/changelog.json').read_text('utf-8'))[
        'versions']
    p = ac('/yeni/surum-notlari', dil)
    assert p.eval_on_selector_all(
        '.bliste>ul>li>a', 'l=>l.map(a=>a.dataset.kimlik)') == [
            x['version'] for x in v]

    def yalin(s):
        return re.sub(r'[\s*`]+', '', s)
    for x in v:
        p.evaluate('k=>{location.hash=k}', x['version'])
        p.wait_for_function(
            "k=>document.querySelector('.bliste a[aria-current]')?.dataset"
            ".kimlik.startsWith(k)", arg=x['version'])
        ekran = yalin(p.evaluate(
            "document.querySelector('.sgovde').textContent"))
        for satir in x['notes_' + dil].split('\n'):
            s = yalin(re.sub(r'^\s*(?:#+ |- )', '', satir))
            assert s in ekran, (x['version'], satir)
        assert p.evaluate("!/\\*\\*/.test(document.querySelector('.sgovde')."
                          "textContent)"), x['version']


def test_surum_notundaki_html_yorumlanmaz(ac):
    im = '<img src=x onerror="window.zarar=1">'
    zararli = '# B\n\n- %s **k** `a<b>` %s\n\n%s\n\n## %s' % (im, im, im, im)
    p = ac('/yeni/surum-notlari', rota=[('**/api/changelog', lambda r:
           r.fulfill(json={'versions': [
               {'version': '9.9.9', 'date': '2026-12-22',
                'notes_tr': zararli, 'notes_en': zararli},
               {'version': '9.9.8', 'unreleased': True, 'notes_tr': 'x',
                'notes_en': 'x'}]}))])
    assert p.locator('.sgovde img').count() == 0
    assert '<img src=x' in p.inner_text('.sgovde')
    assert p.evaluate('window.zarar') is None
    assert '9.9.8' in p.inner_text('.bliste')       # eklenen sürüm listede
    p = ac('/yeni/surum-notlari', rota=[('**/api/changelog', lambda r:
           r.fulfill(status=500, body='x'))])
    assert 'HTTP 500' in p.inner_text('.bana')


AYAR_OKU = r'''kok => { const k = typeof kok === 'string' ? document.querySelector(kok) : kok, a = [...k.querySelectorAll('[data-i18n],[data-i18n-placeholder],[data-i18n-title]')].flatMap(e => [e.dataset.i18n, e.dataset.i18nPlaceholder, e.dataset.i18nTitle]).filter(Boolean); return { anahtar: [...new Set(a)].sort(), denetim: [...k.querySelectorAll('input,textarea,select,button')].map(e => [e.tagName, e.type, /^hrma-/.test(e.id) ? e.id : '', e.dataset.i18n || ''].join(' ')).sort(), secenek: [...k.querySelectorAll('option')].map(o => o.value), bag: [...k.querySelectorAll('a')].map(x => x.href) }; }'''


def test_ayarlar_eski_pencereyle_ayni(ac):
    p = ac('/formulas', hazir=False)
    p.wait_for_function("window.hrmaShowSettings&&window.HRMAHelp")
    p.evaluate("hrmaShowSettings()")
    eski = p.evaluate(AYAR_OKU, '#hrma-settings-modal')
    y = ac('/yeni/ayarlar')
    yeni = y.evaluate(AYAR_OKU, '.agovde')
    assert set(eski['anahtar']) - set(yeni['anahtar']) == {
        'shell.close', 'shell.settings.title'}
    assert all(k.startswith('bl.ay.')
               for k in set(yeni['anahtar']) - set(eski['anahtar']))
    eski['denetim'].remove('BUTTON submit  shell.close')
    yeni['denetim'].remove('BUTTON button  ')          # "Geri al"
    assert yeni['denetim'] == eski['denetim'] and len(eski['denetim']) > 12
    assert yeni['secenek'] == eski['secenek'] == ['en', 'tr']
    assert yeni['bag'] == eski['bag']
    assert y.locator('#hrma-settings-modal').count() == 0


def test_ayar_hemen_etkili_ve_geri_alinir(ac):
    p = ac('/yeni/ayarlar', 'tr')
    al = "k=>localStorage.getItem(k)"
    geri = p.locator('.bgeri button')
    assert geri.is_disabled()
    kutu = p.locator('#ayar-kutu-autoCheck')
    kutu.click()
    p.wait_for_timeout(60)
    assert p.evaluate(al, 'hrma_update_autocheck') == 'off'
    assert 'açık → kapalı' in p.inner_text('.bgeri')
    p.fill('#hrma-bug-title', 'yarım kalan başlık')
    p.select_option('#ayar-dil-secici', 'en')
    p.wait_for_timeout(60)
    assert p.evaluate(al, 'hrma_lang') == 'en'
    assert p.inner_text('.bbas h1') == 'Settings'
    assert 'Report a bug' in p.inner_text('.bana')
    assert p.input_value('#hrma-bug-title') == 'yarım kalan başlık'
    geri.click()
    p.wait_for_timeout(60)
    assert p.evaluate(al, 'hrma_lang') == 'tr'
    assert p.inner_text('.bbas h1') == 'Ayarlar'
    p.locator('.bgeri button').click()
    p.wait_for_timeout(60)
    assert p.evaluate(al, 'hrma_update_autocheck') is None
    assert p.locator('#ayar-kutu-autoCheck').is_checked()
    assert p.locator('.bgeri button').is_disabled()
    # atlanan sürüm: sıfırla, geri al
    p.evaluate("localStorage.setItem('hrma_update_skip','3.0.9')")
    p.reload()
    p.wait_for_function("document.documentElement.dataset.hazir==='1'")
    sifirla = p.locator('[data-i18n="shell.settings.skipReset"]')
    assert '3.0.9' in p.inner_text('#ayar-updates')
    sifirla.click()
    p.wait_for_timeout(60)
    assert p.evaluate(al, 'hrma_update_skip') is None
    p.locator('.bgeri button').click()
    p.wait_for_timeout(60)
    assert p.evaluate(al, 'hrma_update_skip') == '3.0.9'
    assert '3.0.9' in p.inner_text('#ayar-updates')
    assert sifirla.is_enabled()
    # sürüm denetimi bugünkü uçtan
    p.click('[data-i18n="shell.settings.checkNow"]')
    p.wait_for_timeout(200)
    assert '3.0.7' in p.inner_text('#ayar-updates')


def test_hata_bildirimi_onizlemesi_calisir(ac):
    p = ac('/yeni/ayarlar')
    p.click('#hrma-bug-preview-btn')
    assert p.inner_text('#hrma-bug-form-status')
    p.fill('#hrma-bug-title', 'deneme')
    p.fill('#hrma-bug-what', 'oldu')
    p.click('#hrma-bug-preview-btn')
    assert 'oldu' in p.input_value('#hrma-bug-body')
    assert not p.locator('#hrma-bug-title').is_visible()
    p.click('#hrma-bug-back-btn')
    assert p.locator('#hrma-bug-title').is_visible()


@pytest.mark.parametrize('genislik', (1440, 1280, 720))
@pytest.mark.parametrize('dil', DILLER)
def test_tasma_binme_ve_kucuk_yazi_yok(ac, dil, genislik):
    for yol in ('/yeni/formuller', '/yeni/formuller#f-5.3', '/yeni/kilavuz',
                '/yeni/kilavuz#b-4', '/yeni/kilavuz#tablo-9.3',
                '/yeni/kilavuz#b-B', '/yeni/surum-notlari',
                '/yeni/surum-notlari#2.6.26', '/yeni/ayarlar',
                '/yeni/ayarlar#ayar-app'):
        p = ac(yol, dil, genislik, dizgi='formuller#' in yol or '9.3' in yol)
        r = p.evaluate(DENET)
        assert r['tasma'] <= 0, (yol, r['tasma'])
        assert r['satir'] <= 80, (yol, r['satir'])
        for k in ('kucuk', 'ust', 'disari', 'adsiz', 'anahtar', 'ham'):
            assert r[k] == [], (yol, k, r[k][:4])
        p.context.close()


def test_klavye(ac):
    p = ac('/yeni/kilavuz#b-2')
    p.keyboard.press('/')
    assert p.evaluate("document.activeElement.id") == 'bara'
    p.keyboard.press('ArrowDown')
    ilk = p.evaluate("document.activeElement.dataset.kimlik")
    p.keyboard.press('ArrowDown')
    p.keyboard.press('ArrowDown')
    ucuncu = p.evaluate("document.activeElement.dataset.kimlik")
    assert ilk == 'kapak' and ucuncu == 'b-2'
    p.keyboard.press('ArrowDown')
    p.keyboard.press('Enter')
    p.wait_for_timeout(250)
    assert p.evaluate("document.activeElement.id") == 'b-2.1'
    p.keyboard.press('End')
    # "İçeriğe geç" ilk duraktır
    p = ac('/yeni/ayarlar')
    p.keyboard.press('Tab')
    assert p.evaluate("document.activeElement.className") == 'bgec'
    p.keyboard.press('Enter')
    assert p.evaluate("document.activeElement.id") == 'icerik'


@pytest.mark.parametrize('yol', ('/yeni/formuller', '/yeni/kilavuz#b-1',
                                 '/yeni/surum-notlari'))
def test_yazdirma_bicimi(ac, yol):
    p = ac(yol)
    p.emulate_media(media='print')
    r = p.evaluate("()=>{const g=s=>[...document.querySelectorAll(s)].filter("
                   "e=>getComputedStyle(e).display!=='none').length,c=s=>"
                   "getComputedStyle(document.querySelector(s));return {yan:"
                   "g('.byan'),ust:g('#ekran>.ust'),eyl:g('.beyl'),zemin:c("
                   "'.bana').backgroundColor,yazi:c('.bgovde p').color,tas:c("
                   "'.bana').overflowY}}")
    assert r == {'yan': 0, 'ust': 0, 'eyl': 0, 'zemin': 'rgb(255, 255, 255)',
                 'yazi': 'rgb(17, 17, 17)', 'tas': 'visible'}


def test_ust_cubuk_yeni_sayfalara_gider(ac):
    beklenen = ['/yeni/formuller', '/launch-site', '/yeni/kilavuz',
                '/yeni/surum-notlari', '/yeni/ayarlar']
    for yol in SAYFALAR:
        p = ac(yol)
        assert p.eval_on_selector_all(
            '.ust .sag a', "l=>l.map(a=>a.getAttribute('href'))") == beklenen
        assert p.get_attribute('.ust .sag a[aria-current=page]',
                               'href') == yol


def test_motor_ekranina_donus(ac):
    """Belgeden motor ekranına tek düğmeyle dönülür (bölüm gezilse de)."""
    p = ac('/yeni/kilavuz')
    assert p.locator('.bdon').count() == 0              # doğrudan açıldı
    p = ac('/yeni/kati')
    p.wait_for_load_state('load')
    # gerçek tıklama: betikle gezinme geçmişe kayıt bırakmayabilir
    p.evaluate("()=>{const a=document.createElement('a');a.id='gec';a.href="
               "'/yeni/kilavuz';a.textContent='gec';a.style.cssText="
               "'position:fixed;z-index:999;left:300px;top:9px';"
               "document.body.append(a)}")
    p.click('#gec')
    p.wait_for_url('**/yeni/kilavuz')
    p.wait_for_function("document.documentElement.dataset.hazir==='1'")
    p.click('.bliste a[data-kimlik="b-2"]')
    p.wait_for_timeout(200)
    p.locator('.ust .sag a').nth(4).click()
    p.wait_for_url('**/yeni/ayarlar')
    p.wait_for_function("document.documentElement.dataset.hazir==='1'")
    assert p.inner_text('.bdon') == 'Önceki ekran'
    p.click('.bdon')
    p.wait_for_url('**/yeni/kati', timeout=15000)


@pytest.mark.parametrize('yol,kimlik', (
    ('/yeni/formuller?tur=kati', 'f-4.1'), ('/yeni/formuller', 'f-14.6'),
    ('/yeni/kilavuz', 'b-6.3'), ('/yeni/kilavuz', 'b-14.9')))
def test_derin_baglanti_dizgiden_sonra_yerinde(ac, yol, kimlik):
    """Formül dizgisi boyları değiştirir; hedef yine tepede ve işaretli."""
    p = ac(yol + '#' + kimlik, dizgi=True)
    p.wait_for_timeout(900)
    r = p.evaluate(
        "k=>{const a=document.querySelector('.bana'),t=document"
        ".getElementById(k).getBoundingClientRect().top-a"
        ".getBoundingClientRect().top;return {t,dip:a.scrollTop+a"
        ".clientHeight>=a.scrollHeight-2,im:document.querySelector("
        "'.bliste a[aria-current]').dataset.kimlik}}", kimlik)
    assert r['im'] == kimlik
    assert -2 <= r['t'] <= 30 or r['dip'], r

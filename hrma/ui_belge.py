"""Belge ekranları: formüller, kılavuz, sürüm notları, ayarlar (Flask Blueprint).

Rotalar:
  GET /yeni/formuller              -> formül başvurusu
  GET /yeni/kilavuz                -> kullanma kılavuzu
  GET /yeni/kilavuz/icerik.json    -> kılavuz metni (?dil=tr|en)
  GET /yeni/kilavuz/gorsel/<yol>   -> kılavuzun ekran görüntüsü
  GET /yeni/surum-notlari          -> sürüm notları (veri: /api/changelog)
  GET /yeni/ayarlar                -> ayarlar (denetimler: settings_panel.js)

TEK KAYNAK. Bu modül hiçbir formül, kılavuz cümlesi ya da ayar YAZMAZ:

* FORMÜLLER ``/formulas`` sayfasının ÜRETİLMİŞ HTML'inden okunur
  (``formul_belgesi``). Çeviri anahtarları (``data-i18n``) düğümlerle birlikte
  taşınır; metin yine ``i18n_formulas.js``ten gelir.
* KILAVUZ, PDF'in de derlendiği ``.tex`` kaynağından okunur
  (``kilavuz_belgesi``). Kaynak yoksa ``KilavuzYok``: ekran bunu söyler ve
  PDF'i açar, yerine metin uydurulmaz.
* SÜRÜM NOTLARI ve AYARLAR istemcide, bugünkü uçtan ve bugünkü pencereden
  kurulur (``static/ui/js/belge/``).

DÜĞÜM BİÇİMİ. İki okuyucu da HTML dizesi değil düğüm ağacı üretir:
``"metin"`` ya da ``[etiket, nitelikler | None, çocuk, çocuk, ...]``. İstemci
ağacı ``createElement`` + ``textContent`` ile kurar; metin HTML sayılmaz.
Formül düğümü ``["m", None, tex]`` (satır içi) ya da ``["M", None, tex]``.
"""

import os
import re
import shutil
import threading
from html.parser import HTMLParser
from pathlib import Path

from flask import (Blueprint, abort, current_app, jsonify, render_template,
                   request, send_file)

ui_belge = Blueprint('ui_belge', __name__)

_PAKET = Path(__file__).resolve().parent

# ------------------------------------------------------------------ formüller

#: Yalnız tek motor türünü anlatan bölüm ve alt başlıklar; öteki her başlık
#: "ortak"tır (süzgeçte her türde görünür). Bölüm 4, 5 ve 6'nın adı türün
#: kendisidir; 14.5 enjektör basınç düşümüdür, katı motorda enjektör yoktur.
FORMUL_TURLERI = {
    '4': ('kati',),
    '5': ('sivi',),
    '6': ('hibrit',),
    '14.5': ('hibrit', 'sivi'),
}

_BOS_OGELER = frozenset(('area', 'base', 'br', 'col', 'hr', 'img', 'input',
                         'link', 'meta', 'source', 'wbr'))
_TASINAN = ('id', 'class', 'href', 'colspan', 'rowspan', 'data-i18n',
            'data-i18n-html', 'data-model-gap')
_FORMUL = re.compile(
    r'\$\$(.+?)\$\$|\\\[(.+?)\\\]|\$(.+?)\$|\\\((.+?)\\\)', re.S)
_NUMARA = re.compile(r'\s*(\d+(?:\.\d+)*)\.?\s')


def _formulleri_ayir(metin):
    """Metindeki ``$..$`` parçalarını formül düğümüne çevirir."""
    cikti, son = [], 0
    for m in _FORMUL.finditer(metin):
        if m.start() > son:
            cikti.append(metin[son:m.start()])
        genis = m.group(1) or m.group(2)
        cikti.append(['M', None, genis.strip()] if genis
                     else ['m', None, (m.group(3) or m.group(4)).strip()])
        son = m.end()
    if son < len(metin):
        cikti.append(metin[son:])
    return cikti


class _GovdeOkuyucu(HTMLParser):
    """``<div class="container">`` içeriğini düğüm ağacına çevirir."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.kok = None
        self._yigin = []
        self._metin = ''

    def _metni_bosalt(self):
        if self._metin and self._yigin:
            if self._metin.strip():
                self._yigin[-1].extend(_formulleri_ayir(
                    re.sub(r'\s+', ' ', self._metin)))
            elif len(self._yigin[-1]) > 2:
                self._yigin[-1].append(' ')
        self._metin = ''

    def handle_starttag(self, tag, attrs):
        a = {k: ('' if v is None else v) for k, v in attrs}
        if self.kok is None:
            if tag == 'div' and 'container' in a.get('class', '').split():
                self.kok = [tag, None]
                self._yigin = [self.kok]
            return
        if not self._yigin:
            return
        self._metni_bosalt()
        dugum = [tag, {k: a[k] for k in _TASINAN if k in a} or None]
        self._yigin[-1].append(dugum)
        if tag not in _BOS_OGELER:
            self._yigin.append(dugum)

    def handle_data(self, data):
        if self._yigin:
            self._metin += data

    def handle_endtag(self, tag):
        if not self._yigin or tag in _BOS_OGELER:
            return
        self._metni_bosalt()
        if any(d[0] == tag for d in self._yigin):
            while self._yigin.pop()[0] != tag:
                pass


def _sinif(dugum):
    return ((dugum[1] or {}).get('class', '').split()
            if isinstance(dugum, list) else [])


_ALT_RAKAM = str.maketrans('0123456789', '₀₁₂₃₄₅₆₇₈₉')


def duz_metin(dugum):
    """Düğümün düz metni (formüller TeX, alt simge rakamları ``₂``)."""
    if isinstance(dugum, str):
        return dugum
    s = ''.join(duz_metin(c) for c in dugum[2:])
    return s.translate(_ALT_RAKAM) if dugum[0] == 'sub' else s


def _turler(no):
    """Başlık numarasının motor türleri: önce kendisi, sonra bölümü."""
    return list(FORMUL_TURLERI.get(no)
                or FORMUL_TURLERI.get(no.split('.')[0]) or ('ortak',))


def formul_belgesi(html):
    """``/formulas`` HTML'inden bölümler. Yapı okunamazsa ``RuntimeError``.

    Dönüş: ``{'baslik': [...], 'not': düğüm | None, 'bolumler': [...],
    'dip': [...]}``. Bölüm: ``kimlik`` (eski sayfanın çapası), ``no``,
    ``baslik``, ``giris`` (ilk alt başlıktan önceki düğümler), ``alt``;
    alt başlık: ``kimlik``, ``no``, ``tur``, ``baslik``, ``govde``.
    """
    o = _GovdeOkuyucu()
    o.feed(html)
    o.close()
    belge = {'baslik': [], 'not': None, 'bolumler': [], 'dip': []}
    for d in (o.kok or [None, None])[2:]:
        if isinstance(d, str):
            continue
        s = _sinif(d)
        if 'toc' in s:
            belge['not'] = next((c for c in d[2:] if 'toc-note' in _sinif(c)),
                                None)
            continue
        if 'section' not in s:
            hedef = 'dip' if belge['bolumler'] else 'baslik'
            belge[hedef].extend(c for c in d[2:] if not isinstance(c, str))
            continue
        bolum = {'kimlik': d[1]['id'], 'baslik': None, 'giris': [], 'alt': []}
        for c in d[2:]:
            if isinstance(c, str) and not c.strip():
                continue
            if c[0] == 'h2':
                bolum['baslik'] = c
                bolum['no'] = _NUMARA.match(duz_metin(c)).group(1)
            elif c[0] == 'h3':
                no = _NUMARA.match(duz_metin(c)).group(1)
                bolum['alt'].append({'kimlik': 'f-' + no, 'no': no,
                                     'tur': _turler(no), 'baslik': c,
                                     'govde': []})
            else:
                (bolum['alt'][-1]['govde'] if bolum['alt']
                 else bolum['giris']).append(c)
        if bolum['baslik'] is None:
            raise RuntimeError('formula section without a heading: %s'
                               % bolum['kimlik'])
        belge['bolumler'].append(bolum)
    if not belge['bolumler']:
        raise RuntimeError('formula page markup could not be read')
    return belge


# -------------------------------------------------------------------- kılavuz

KILAVUZ_TEX = {'tr': 'HRMA-Kullanma-Kilavuzu-TR.tex',
               'en': 'HRMA-User-Guide-EN.tex'}
_SOZ = {'tr': {'sekil': 'Şekil', 'tablo': 'Tablo'},
        'en': {'sekil': 'Figure', 'tablo': 'Table'}}


class KilavuzYok(Exception):
    """Kılavuzun metin kaynağı bu kurulumda yok (yalnız PDF var)."""


def _kilavuz_dizinleri():
    """Kaynağın aranacağı yerler: açık ayar, paketlenmiş ikiz, depo."""
    acik = os.environ.get('HRMA_GUIDE_DIR')
    if acik:
        return [Path(acik)]
    return [_PAKET / 'static' / 'docs' / 'kilavuz',
            _PAKET.parent / 'docs' / 'user_guide']


def _kilavuz_dosyasi(dil):
    for d in _kilavuz_dizinleri():
        if (d / KILAVUZ_TEX[dil]).is_file():
            return d / KILAVUZ_TEX[dil]
    raise KilavuzYok(KILAVUZ_TEX[dil])


#: Metne tek karakterle giren komutlar.
_KARAKTER = {
    'textgreater': '>', 'textless': '<', 'textasciicircum': '^',
    'textasciitilde': '~', 'textbackslash': '\\', 'ldots': '…', 'dots': '…',
    'quad': '\u2003', 'qquad': '\u2003\u2003', 'textbullet': '•',
    'S': '§', 'copyright': '©'}
#: ``\ensuremath{..}`` içindeki tek simgeler (formül dizgisi gerektirmez).
_SIMGE = {
    'cdot': '·', 'ge': '≥', 'geq': '≥', 'le': '≤', 'leq': '≤', 'pm': '±',
    'times': '×', 'circ': '°', 'rightarrow': '→', 'leftrightarrow': '↔',
    'to': '→', 'neq': '≠', 'approx': '≈', 'surd': '√', 'propto': '∝',
    'infty': '∞', 'checkmark': '✓', 'bullet': '•', 'int': '∫',
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ε',
    'varepsilon': 'ε', 'zeta': 'ζ', 'eta': 'η', 'theta': 'θ', 'kappa': 'κ',
    'lambda': 'λ', 'mu': 'μ', 'nu': 'ν', 'xi': 'ξ', 'pi': 'π', 'rho': 'ρ',
    'sigma': 'σ', 'tau': 'τ', 'phi': 'φ', 'chi': 'χ', 'psi': 'ψ',
    'omega': 'ω', 'Gamma': 'Γ', 'Delta': 'Δ', 'Sigma': 'Σ', 'Omega': 'Ω'}
_BICIM = {'textbf': 'b', 'emph': 'em', 'textit': 'em', 'texttt': 'code',
          'kod': 'code', 'ui': 'i', 'textsf': 'i', 'textsubscript': 'sub',
          'textsuperscript': 'sup'}
#: Görünüşü belirleyen, metin taşımayan komutlar -> atlanacak değişken sayısı.
_BICIMSIZ = {
    'small': 0, 'footnotesize': 0, 'normalsize': 0, 'large': 0, 'Large': 0,
    'LARGE': 0, 'Huge': 0, 'huge': 0, 'selectfont': 0, 'centering': 0,
    'raggedright': 0, 'arraybackslash': 0, 'relax': 0, 'allowbreak': 0,
    'noindent': 0, 'medskip': 0, 'smallskip': 0, 'bigskip': 0, 'newpage': 0,
    'clearpage': 0, 'tableofcontents': 0, 'listoffigures': 0,
    'listoftables': 0, 'normalfont': 0, 'color': 1, 'fontsize': 2,
    'vspace': 1, 'hspace': 1, 'shorthandoff': 1, 'addcontentsline': 3,
    'setlength': 2, 'setcounter': 2}
_KESIK = {',': '\u202f', ';': '\u2005', ':': '\u2005', '!': '', ' ': ' ',
          '/': '', '-': '\u00ad'}
_KOMUT = re.compile(r'\\([A-Za-z]+)(\*?)')
_BLOK = frozenset(
    'part section subsection subsubsection paragraph begin ekran label '
    'appendix'.split())
_SEVIYE = {'section': 0, 'subsection': 1, 'subsubsection': 2}


def _kume(s, i, ac='{', kap='}'):
    """``s[i] == ac`` iken dengeli kümenin içi ve kapanıştan sonraki konum."""
    derin, j = 0, i
    while True:
        c = s[j]
        if c == '\\':
            j += 2
            continue
        if c == ac:
            derin += 1
        elif c == kap:
            derin -= 1
            if not derin:
                return s[i + 1:j], j + 1
        j += 1


def _bosluk(s, i):
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _degiskenler(s, i, n):
    """``{..}`` biçimli ``n`` değişken ve sonraki konum."""
    v = []
    for _ in range(n):
        i = _bosluk(s, i)
        g, i = _kume(s, i)
        v.append(g)
    return v, i


def _ortam_sonu(s, i, ad):
    """``\\begin{ad}``dan sonraki konumdan eşleşen ``\\end{ad}``: (iç, son)."""
    derin = 1
    for m in re.finditer(r'\\(begin|end)\{%s\}' % re.escape(ad), s[i:]):
        derin += 1 if m.group(1) == 'begin' else -1
        if not derin:
            return s[i:i + m.start()], i + m.end()
    raise RuntimeError('unterminated environment: %s' % ad)


def _yorumsuz(s):
    """TeX yorumları (kaçışsız ``%``) satır sonuyla birlikte düşer."""
    s = re.sub(r'(?m)^[ \t]*%.*\n', '', s)
    return re.sub(r'(?<!\\)%.*\n[ \t]*', '', s)


def _ust_duzeyde_bol(s, ayirici):
    """Küme, formül ve kaçış dışındaki ``&`` ya da ``\\\\`` ile böler."""
    parca, son, i, derin = [], 0, 0, 0
    while i < len(s):
        c = s[i]
        if c == '\\':
            if ayirici == '\\\\' and s[i + 1:i + 2] == '\\' and not derin:
                parca.append(s[son:i])
                i += 2
                if s[i:i + 1] == '*':
                    i += 1
                if s[i:i + 1] == '[':
                    i = s.index(']', i) + 1
                son = i
            else:
                i += 2
            continue
        if c == '{':
            derin += 1
        elif c == '}':
            derin -= 1
        elif c == ayirici and not derin:
            parca.append(s[son:i])
            son = i + 1
        i += 1
    parca.append(s[son:])
    return parca


class _KilavuzOkuyucu:
    """Kılavuzun kullandığı LaTeX alt kümesini düğüm ağacına çevirir.

    Tanınmayan komut metinden düşmez: ham yazımıyla ekranda kalır ve
    ``bilinmeyen`` kümesine yazılır (bekçi bu kümeyi boş ister).
    """

    def __init__(self, tex, dil):
        self.soz = _SOZ[dil]
        self.bilinmeyen = set()
        self.etiketler = {}
        self.gorseller = []
        self.bolumler = []
        self.kapak = []
        self._kisim = None
        self._ek = False
        self._sayac = {'section': 0, 'subsection': 0, 'subsubsection': 0,
                       'sekil': 0, 'tablo': 0}
        self._son = None               # \label'ın bağlanacağı numaralı öğe
        govde = _yorumsuz(tex)
        govde = govde[govde.index('\\begin{document}') + 16:
                      govde.index('\\end{document}')]
        self._hedef = self.kapak
        self._hedef.extend(self._bloklar(govde))
        self._basvurulari_coz()

    # ---- satır içi

    def _metin(self, s):
        """Satır içi TeX -> çocuk listesi."""
        cikti, i, n = [], 0, len(s)

        def ekle(x):
            if isinstance(x, str) and cikti and isinstance(cikti[-1], str):
                cikti[-1] += x
            elif x != '':
                cikti.append(x)

        while i < n:
            c = s[i]
            if c == '\\':
                m = _KOMUT.match(s, i)
                if not m:
                    k = s[i + 1:i + 2]
                    i += 2
                    if k == '\\':
                        if s[i:i + 1] == '*':
                            i += 1
                        if s[i:i + 1] == '[':
                            i = s.index(']', i) + 1
                        ekle(['br', None])
                    else:
                        ekle(_KESIK.get(k, k))
                    continue
                ad, i = m.group(1), m.end()
                if ad in ('bfseries', 'itshape'):
                    i = _bosluk(s, i)
                    ekle(['b' if ad == 'bfseries' else 'em', None]
                         + self._metin(s[i:]))
                    return cikti
                if ad in _BICIMSIZ:
                    _, i = _degiskenler(s, i, _BICIMSIZ[ad])
                    i = _bosluk(s, i) if not _BICIMSIZ[ad] else i
                elif ad in _BICIM:
                    (v,), i = _degiskenler(s, i, 1)
                    kod = _BICIM[ad] == 'code'
                    ekle([_BICIM[ad], None] + (
                        self._kod(v) if kod else self._metin(v)))
                elif ad in _KARAKTER:
                    ekle(_KARAKTER[ad])
                    i = i + 2 if s.startswith('{}', i) else _bosluk(s, i) \
                        if _KARAKTER[ad].strip() == '' else i
                elif ad == 'ensuremath':
                    (v,), i = _degiskenler(s, i, 1)
                    ekle(self._simge(v))
                elif ad == 'ref':
                    (v,), i = _degiskenler(s, i, 1)
                    ekle(['a', {'ref': v}])
                elif ad == 'href':
                    (u, v), i = _degiskenler(s, i, 2)
                    ekle(['a', {'href': u}] + self._metin(v))
                elif ad == 'label':
                    (v,), i = _degiskenler(s, i, 1)
                    self._etiketle(v)
                else:
                    self.bilinmeyen.add(ad)
                    ekle('\\' + ad)
            elif c == '$':
                j = s.index('$', i + 1)
                ekle(self._simge(s[i + 1:j]))
                i = j + 1
            elif c == '{':
                g, i = _kume(s, i)
                for x in self._metin(g):
                    ekle(x)
            elif c == '~':
                ekle('\u00a0')
                i += 1
            elif s.startswith('---', i):
                ekle('—')
                i += 3
            elif s.startswith('--', i):
                ekle('–')
                i += 2
            elif s.startswith('``', i):
                ekle('“')
                i += 2
            elif s.startswith("''", i):
                ekle('”')
                i += 2
            elif c == '`':
                ekle('‘')
                i += 1
            elif c == "'":
                ekle('’')
                i += 1
            elif c.isspace():
                j = _bosluk(s, i)
                ekle(' ')
                i = j
            else:
                m = re.compile(r"[^\\${~\-`'\s]+").match(s, i)
                j = m.end() if m else i + 1
                ekle(s[i:j])
                i = j
        return cikti

    def _kod(self, s):
        """Eş aralıklı yazıda tire ve tırnak bağları kurulmaz."""
        cikti = self._metin(re.sub(r'-', '\x02', s))

        def geri(x):
            if isinstance(x, str):
                return x.replace('\x02', '-').replace('’', "'")
            return x[:2] + [geri(c) for c in x[2:]]
        return [geri(x) for x in cikti]

    @staticmethod
    def _simge(tex):
        t = tex.strip()
        if t == '-':
            return '−'
        m = re.fullmatch(r'\\([A-Za-z]+)', t)
        if m and m.group(1) in _SIMGE:
            return _SIMGE[m.group(1)]
        return ['m', None, t]

    # ---- bloklar

    def _bloklar(self, s):
        """Blok düzeyi. Bölüm başlığı gelince çıktı o bölüme yönelir."""
        ust = self._hedef
        cikti, tampon, i, n = [], [], 0, len(s)

        def bosalt():
            metin = ''.join(tampon)
            tampon.clear()
            if metin.strip():
                p = self._metin(metin.strip())
                if any(not isinstance(x, str) or x.strip() for x in p):
                    cikti.append(['p', None] + p)

        while i < n:
            c = s[i]
            if c == '\n':
                m = re.compile(r'\n[ \t]*\n\s*').match(s, i)
                if m:
                    bosalt()
                    i = m.end()
                    continue
            if c == '$':
                j = s.index('$', i + 1) + 1
                tampon.append(s[i:j])
                i = j
                continue
            if c == '{':
                g, j = _kume(s, i)
                if '\\begin{' in g or re.search(r'\n[ \t]*\n', g):
                    bosalt()
                    cikti.extend(self._bloklar(g))
                else:
                    tampon.append(s[i:j])
                i = j
                continue
            if c != '\\':
                tampon.append(c)
                i += 1
                continue
            if s.startswith('\\[', i):
                j = s.index('\\]', i)
                bosalt()
                cikti.append(['M', None, s[i + 2:j].strip()])
                i = j + 2
                continue
            m = _KOMUT.match(s, i)
            if not m:
                tampon.append(s[i:i + 2])
                i += 2
                continue
            ad, yildiz, i = m.group(1), m.group(2), m.end()
            if ad not in _BLOK:
                if ad in ('newpage', 'clearpage', 'tableofcontents',
                          'listoffigures', 'listoftables', 'medskip',
                          'shorthandoff', 'addcontentsline'):
                    bosalt()
                    _, i = _degiskenler(s, i, _BICIMSIZ[ad])
                else:
                    tampon.append(m.group(0))
                continue
            bosalt()
            if ad == 'appendix':
                self._ek = True
                self._sayac['section'] = 0
            elif ad == 'part':
                (v,), i = _degiskenler(s, i, 1)
                self._kisim = self._metin(v)
            elif ad == 'label':
                (v,), i = _degiskenler(s, i, 1)
                self._etiketle(v)
            elif ad == 'paragraph':
                (v,), i = _degiskenler(s, i, 1)
                tampon.append('\\textbf{%s} ' % v)
                i = _bosluk(s, i)
            elif ad == 'ekran':
                (g, y, e), i = _degiskenler(s, i, 3)
                cikti.append(self._sekil(g, y, e))
            elif ad in _SEVIYE:
                (v,), i = _degiskenler(s, i, 1)
                # başlıktan önceki bloklar bir önceki hedefe aittir
                self._hedef.extend(cikti)
                cikti = []
                self._baslik(ad, bool(yildiz), v)
            else:
                (ortam,), i = _degiskenler(s, i, 1)
                ic, i = _ortam_sonu(s, i, ortam)
                cikti.extend(self._ortam(ortam, ic))
        bosalt()
        if ust is not self._hedef:
            self._hedef.extend(cikti)
            return []
        return cikti

    def _baslik(self, ad, yildizli, tex):
        no = None
        if not yildizli:
            self._sayac[ad] += 1
            for alt in list(_SEVIYE)[_SEVIYE[ad] + 1:]:
                self._sayac[alt] = 0
            if ad == 'section':
                self._sayac['sekil'] = self._sayac['tablo'] = 0
            no = self._bolum_no()
            for k in list(_SEVIYE)[1:_SEVIYE[ad] + 1]:
                no += '.%d' % self._sayac[k]
        ic = self._metin(tex)
        metin = duz_metin(['', None] + ic)
        if ad == 'section':
            b = {'no': no, 'ad': metin, 'ek': self._ek,
                 'kisim': re.sub(r'\s*\u2003\s*', ': ', duz_metin(
                     ['', None] + self._kisim)) if self._kisim else None,
                 'kimlik': 'b-%s' % no, 'alt': [], 'govde': []}
            self.bolumler.append(b)
            self._hedef = b['govde']
            self._son = {'kimlik': b['kimlik'], 'no': no}
            return
        b = self.bolumler[-1]
        seviye = _SEVIYE[ad]
        kimlik = ('b-%s' % no) if no else 'b-%s-%d' % (
            b['no'], len(b['govde']))
        self._hedef.append(['h%d' % (seviye + 2), {'id': kimlik, 'no': no}]
                           + ic)
        if seviye == 1:
            b['alt'].append({'kimlik': kimlik, 'no': no, 'ad': metin})
        if no:
            self._son = {'kimlik': kimlik, 'no': no}

    def _bolum_no(self):
        s = self._sayac['section']
        return chr(64 + s) if self._ek else str(s)

    def _etiketle(self, ad, oge=None):
        oge = oge or self._son
        self.etiketler[ad] = {'bolum': len(self.bolumler) - 1,
                              'kimlik': oge['kimlik'], 'no': oge['no']}

    def _numarala(self, tur, etiket):
        self._sayac[tur] += 1
        no = '%s.%d' % (self._bolum_no(), self._sayac[tur])
        oge = {'kimlik': '%s-%s' % (tur, no), 'no': no}
        if etiket:
            self._etiketle(etiket, oge)
        return oge

    def _sekil(self, gorsel, yazi, etiket):
        oge = self._numarala('sekil', etiket)
        ic = self._metin(yazi)
        self.gorseller.append(gorsel)
        return ['figure', {'id': oge['kimlik']},
                ['img', {'gorsel': gorsel,
                         'alt': duz_metin(['', None] + ic)}],
                ['figcaption', None, ['b', None, '%s %s.' % (
                    self.soz['sekil'], oge['no'])], ' '] + ic]

    def _ortam(self, ad, ic):
        if ad in ('itemize', 'enumerate', 'description'):
            return [self._liste(ad, ic)]
        if ad in ('longtable', 'tabular'):
            return [self._tablo(ic, ad == 'longtable', None)]
        if ad == 'table':
            ic = re.sub(r'^\s*\[[^\]]*\]', '', ic)
            yazi, ic = self._tablo_yazisi(ic)
            j = ic.index('\\begin{tabular}') + 15
            govde, son = _ortam_sonu(ic, j, 'tabular')
            kalan = ic[:j - 15] + ic[son:]
            return [self._tablo(govde, False, yazi)] + self._bloklar(kalan)
        if ad in ('notkutu', 'uyarikutu'):
            return [['div', {'class': 'bk-dikkat' if ad == 'uyarikutu'
                             else 'bk-not'}] + self._bloklar(ic)]
        if ad in ('titlepage', 'center'):
            return self._bloklar(ic)
        self.bilinmeyen.add('begin{%s}' % ad)
        return self._bloklar(ic)

    def _liste(self, ad, ic):
        ic = re.sub(r'^\s*\[(?:[^\[\]]|\[[^\]]*\])*\]', '', ic)
        parca, derin, son = [], 0, None
        for m in re.finditer(r'\\(begin|end|item)\b', ic):
            if m.group(1) != 'item':
                derin += 1 if m.group(1) == 'begin' else -1
            elif not derin:
                if son is not None:
                    parca.append(ic[son:m.start()])
                son = m.end()
        parca.append(ic[son:])
        dugum = [{'itemize': 'ul', 'enumerate': 'ol'}.get(ad, 'dl'), None]
        for p in parca:
            p = p.lstrip()
            if ad == 'description':
                terim, j = _kume(p, 0, '[', ']')
                dugum.append(['dt', None] + self._metin(terim))
                p = p[j:]
            b = self._bloklar(p)
            tek = len(b) == 1 and b[0][0] == 'p'
            dugum.append(['dd' if ad == 'description' else 'li', None]
                         + (b[0][2:] if tek else b))
        return dugum

    def _tablo_yazisi(self, s):
        """``\\caption{..}\\label{..}``: ((yazı, etiket), kalan metin)."""
        m = re.search(r'\\caption\s*(?=\{)', s)
        if not m:
            return None, s
        yazi, j = _kume(s, m.end())
        etiket = None
        e = re.compile(r'\s*\\label\{([^}]*)\}').match(s, j)
        if e:
            etiket, j = e.group(1), e.end()
        kalan = s[j:]
        if s[:m.start()].strip() == '':
            kalan = re.sub(r'^\s*\\\\', '', kalan)
        return (yazi, etiket), s[:m.start()] + kalan

    def _tablo(self, s, uzun, yazi):
        """``longtable`` / ``tabular`` gövdesi -> ``table`` düğümü."""
        bicim, i = _kume(s, _bosluk(s, 0))
        s = s[i:]
        genislik = [float(x) for x in re.findall(r'p\{([\d.]+)cm\}', bicim)]
        sutun = re.sub(r'@\{.*?\}|>\{(?:[^{}]|\{[^}]*\})*\}', '', bicim)
        hiza = re.findall(r'[lcr]|p\{[^}]*\}', sutun)
        if uzun:
            yazi, s = self._tablo_yazisi(s)
            bas = None
            for sinir in ('endfirsthead', 'endhead', 'endfoot',
                          'endlastfoot'):
                p = s.split('\\' + sinir, 1)
                if len(p) == 2:
                    if sinir in ('endfirsthead', 'endhead') and bas is None:
                        bas = p[0]
                    s = p[1]
            if bas is not None:
                s = bas + '\\midrule' + s
        # ilk çizgiye kadar olan satır başlıktır (kılavuzun tek düzeni)
        s = re.sub(r'\\(?:toprule|bottomrule|hline)\b', '', s)
        s = s.replace('\\midrule', '\x01')
        bas, _, govde = s.partition('\x01')
        if not govde.strip('\x01 \n'):
            bas, govde = '', bas
        oge = self._numarala('tablo', yazi[1]) if yazi else None
        dugum = ['table', {'id': oge['kimlik']} if oge else None]
        if yazi:
            dugum.append(['caption', None, ['b', None, '%s %s.' % (
                self.soz['tablo'], oge['no'])], ' '] + self._metin(yazi[0]))
        if len(genislik) == len(hiza) and genislik:
            t = sum(genislik)
            dugum.append(['colgroup', None] + [
                ['col', {'w': round(100 * g / t, 1)}] for g in genislik])
        for etiket, parca, hucre in (('thead', bas, 'th'),
                                     ('tbody', govde.replace('\x01', ' '),
                                      'td')):
            satirlar = [self._satir(r, hiza, hucre)
                        for r in _ust_duzeyde_bol(parca, '\\\\') if r.strip()]
            if satirlar:
                dugum.append([etiket, None] + satirlar)
        return dugum

    def _satir(self, s, hiza, etiket):
        satir, konum = ['tr', None], 0
        for h in _ust_duzeyde_bol(s, '&'):
            h = h.strip()
            nitelik = {}
            m = re.match(r'\\multicolumn\s*(?=\{)', h)
            if m:
                (k, _, h), _son = _degiskenler(h, m.end(), 3)
                nitelik['colspan'] = int(k)
                if int(k) >= len(hiza) > 1:
                    satir[1] = {'class': 'gen'}
            elif konum < len(hiza) and hiza[konum] in 'cr':
                nitelik['class'] = 'h' + hiza[konum]
            konum += nitelik.get('colspan', 1)
            satir.append([etiket, nitelik or None] + self._metin(h))
        return satir

    # ---- başvurular

    def _basvurulari_coz(self):
        self.cozulmeyen = set()

        def gez(d):
            for c in d[2:]:
                if not isinstance(c, list):
                    continue
                if c[0] == 'a' and 'ref' in (c[1] or {}):
                    e = self.etiketler.get(c[1]['ref'])
                    if e is None:
                        self.cozulmeyen.add(c[1]['ref'])
                        c.append('??')
                    else:
                        c[1] = {'href': '#' + e['kimlik']}
                        c.append(e['no'])
                gez(c)
        gez(['', None] + self.kapak)
        for b in self.bolumler:
            gez(['', None] + b['govde'])


_onbellek = {}
_kilit = threading.Lock()


def kilavuz_belgesi(dil, yol=None):
    """Kılavuzun düğüm ağacı. Kaynak dosya değişince yeniden okunur."""
    yol = Path(yol) if yol else _kilavuz_dosyasi(dil)
    iz = (str(yol), yol.stat().st_mtime_ns)
    with _kilit:
        if _onbellek.get(dil, (None,))[0] != iz:
            o = _KilavuzOkuyucu(yol.read_text(encoding='utf-8'), dil)
            _onbellek[dil] = (iz, {
                'dil': dil, 'kaynak': yol.name, 'kapak': o.kapak,
                'bolumler': o.bolumler, 'gorseller': o.gorseller,
                'etiketler': {k: e['kimlik'] for k, e in o.etiketler.items()},
                'bilinmeyen': sorted(o.bilinmeyen),
                'cozulmeyen': sorted(o.cozulmeyen)})
        return _onbellek[dil][1]


def kilavuz_paketle(hedef):
    """Kılavuzun metnini ve ANILAN görsellerini ``hedef`` dizinine koyar.

    Kurulum paketleri ``docs/`` dizinini taşımaz; paket betiği bu işlevi
    çağırınca ekran, pakette de aynı kaynaktan okur. Dönüş: dosya sayısı.
    """
    hedef = Path(hedef)
    dosyalar = set()
    for dil in KILAVUZ_TEX:
        yol = _kilavuz_dosyasi(dil)
        dosyalar.add(yol)
        dosyalar.update(yol.parent / g
                        for g in kilavuz_belgesi(dil)['gorseller'])
    for d in dosyalar:
        y = hedef / d.relative_to(yol.parent)
        y.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(d, y)
    return len(dosyalar)


# -------------------------------------------------------------------- rotalar

def _sayfa(ekran, **ek):
    from hrma import __version__
    return render_template('ui/belge.html', ekran=ekran, surum=__version__,
                           **ek)


@ui_belge.route('/yeni/formuller')
def yeni_formuller():
    html = current_app.view_functions['formulas']()
    return _sayfa('formuller', belge=formul_belgesi(html))


@ui_belge.route('/yeni/kilavuz')
def yeni_kilavuz():
    return _sayfa('kilavuz')


@ui_belge.route('/yeni/surum-notlari')
def yeni_surum_notlari():
    return _sayfa('surum')


@ui_belge.route('/yeni/ayarlar')
def yeni_ayarlar():
    return _sayfa('ayarlar')


def _istenen_dil():
    return 'tr' if request.args.get('dil', '').startswith('tr') else 'en'


@ui_belge.route('/yeni/kilavuz/icerik.json')
def kilavuz_icerik():
    try:
        b = kilavuz_belgesi(_istenen_dil())
    except KilavuzYok as e:
        return jsonify({
            'status': 'not_available', 'error': 'guide_source_missing',
            'message': ('The guide text (%s) is not part of this '
                        'installation; only the PDF is.' % e)}), 404
    return jsonify({k: b[k] for k in ('dil', 'kaynak', 'kapak', 'bolumler',
                                      'etiketler')})


@ui_belge.route('/yeni/kilavuz/gorsel/<path:ad>')
def kilavuz_gorsel(ad):
    """Yalnız kılavuzun andığı görseller; ad dosya yolu olarak KULLANILMAZ,
    kaynakta geçen adlarla eşlenir (dizin gezinme olanaksız)."""
    for dil in KILAVUZ_TEX:
        try:
            if ad in kilavuz_belgesi(dil)['gorseller']:
                yol = _kilavuz_dosyasi(dil).parent / ad
                if yol.is_file():
                    return send_file(yol, max_age=3600)
        except KilavuzYok:
            continue
    abort(404)

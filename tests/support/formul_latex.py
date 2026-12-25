"""Formüller sayfasının LaTeX'ini BİRİMLİ sayıya çeviren hesaplayıcı ve kutu kaydı.

Neden: metni kilitleyen test doğruluk bekçisi değildir (karar K14; 3.0.7'de on
kutu yanlıştı ve hepsinin metni kilitliydi). Buradaki yol:

* ``sayfa_kutulari()`` sayfadaki HER ``formula-box`` öğesini (bölüm, sıra) ile verir;
* ``Kutu.deger(...)`` kutunun kendi LaTeX'ini ayrıştırıp ``Nicelik`` (sayı + SI
  boyutu) olarak hesaplar: boyut denetimi hesabın içindedir;
* ``@sinama(bolum, sira, ...)`` kutunun sınamasını ve künyesini kaydeder;
* ``bozmalar(tex)`` metnin kendiliğinden bozulmuş hâllerini üretir; sınama
  bozuk metinde kırmızı olmuyorsa kutuyu gerçekten okumuyordur.

Desteklenen yapılar: ``\\frac``, ``\\sqrt[n]``, üs, alt simge, ``\\left/\\right``,
``\\exp \\ln \\sin \\cos \\tan \\arcsin``, ``\\sum``, ``\\prod``, ``\\int``, türev kesri,
``|x|``, ``\\pm``, ``O/F``, ``\\dot \\bar \\hat \\overline``, ``\\Delta X``, ``c^*``, üç nokta.
Tanınmayan yapı hata verir, sessizce atlanmaz.
"""
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from html import unescape
from pathlib import Path

SAYFA = Path(__file__).resolve().parents[2] / 'hrma/templates/formulas.html'

# --------------------------------------------------------------------------
# Birimli sayı
# --------------------------------------------------------------------------
_TEMEL = ('kg', 'm', 's', 'K', 'mol', 'USD')
_BIRIM = {
    '1': {}, 'rad': {}, 'kg': {'kg': 1}, 'm': {'m': 1}, 's': {'s': 1}, 'K': {'K': 1},
    'mol': {'mol': 1}, 'USD': {'USD': 1}, 'Hz': {'s': -1},
    'N': {'kg': 1, 'm': 1, 's': -2}, 'Pa': {'kg': 1, 'm': -1, 's': -2},
    'J': {'kg': 1, 'm': 2, 's': -2}, 'W': {'kg': 1, 'm': 2, 's': -3},
}


class BoyutHatasi(AssertionError):
    """İki yan ya da toplananlar aynı boyutta değil."""


def boyut(birim):
    """'W/m^2/K', 'm/s*Pa^-0.35' gibi SI birimini boyut demetine çevirir."""
    top = dict.fromkeys(_TEMEL, 0.0)
    for isaret, parca in re.findall(r'([*/]?)([^*/]+)', birim.replace(' ', '')):
        ad, _, us = parca.partition('^')
        us = (float(us) if us else 1.0) * (-1.0 if isaret == '/' else 1.0)
        for t, k in _BIRIM[ad].items():
            top[t] += k * us
    return tuple(top[t] for t in _TEMEL)


_YALIN = boyut('1')


def _ayni(a, b):
    return all(abs(x - y) < 1e-9 for x, y in zip(a, b))


class Nicelik:
    """SI sayı + boyut. ``b is None`` yalnız üç noktanın (nötr sıfır) işaretidir."""
    __slots__ = ('v', 'b')

    def __init__(self, v, b=_YALIN):
        self.v, self.b = float(v), b

    def _top(self, o, s):
        if self.b is None:
            return Nicelik(s * o.v, o.b)
        if o.b is None:
            return self
        if not _ayni(self.b, o.b):
            raise BoyutHatasi(f'toplananların boyutu farklı: {self} ⟷ {o}')
        return Nicelik(self.v + s * o.v, self.b)

    def __add__(self, o):
        return self._top(o, 1.0)

    def __sub__(self, o):
        return self._top(o, -1.0)

    def __mul__(self, o):
        return Nicelik(self.v * o.v, tuple(x + y for x, y in zip(self.b, o.b)))

    def __truediv__(self, o):
        return Nicelik(self.v / o.v, tuple(x - y for x, y in zip(self.b, o.b)))

    def __pow__(self, o):
        n = o.yalin('üs')
        return Nicelik(self.v ** n, tuple(x * n for x in self.b))

    def __neg__(self):
        return Nicelik(-self.v, self.b)

    def yalin(self, yer='işlev girdisi'):
        if self.b is None or not _ayni(self.b, _YALIN):
            raise BoyutHatasi(f'{yer} boyutsuz olmalı: {self}')
        return self.v

    def __repr__(self):
        if self.b is None:
            return '…'
        return f'{self.v:.6g} [' + ' '.join(
            f'{t}^{k:g}' for t, k in zip(_TEMEL, self.b) if abs(k) > 1e-12) + ']'


def q(v, birim='1'):
    return Nicelik(v, boyut(birim))


class Dizi(list):
    """İndisli büyüklük: ``Dizi([...])[i]`` i = ilk, ilk+1, … (``ilk`` varsayılan 1)."""

    def __init__(self, degerler, ilk=1):
        super().__init__(degerler)
        self.ilk = ilk

    def al(self, i):
        k = int(round(i)) - self.ilk
        if not 0 <= k < len(self):
            raise IndexError(i)
        return self[k]


@dataclass
class Islev:
    """Bağımsız değişkene bağlı büyüklük; ``F(t)`` ya da integral içinde yalın ``F``."""
    f: object


# --------------------------------------------------------------------------
# Ayrıştırıcı
# --------------------------------------------------------------------------
_YUNAN = set('alpha beta gamma Gamma delta epsilon varepsilon eta theta kappa lambda mu nu xi pi rho '
             'sigma tau phi omega Phi Psi psi Omega chi zeta ell Theta Lambda'.split())
_ISLEV = {'exp': math.exp, 'ln': math.log, 'sin': math.sin, 'cos': math.cos, 'tan': math.tan,
          'arcsin': math.asin, 'arccos': math.acos, 'arctan': math.atan, 'tanh': math.tanh}
_VURGU = {'dot': '˙', 'bar': '¯', 'hat': '^', 'overline': '‾', 'ddot': '¨', 'tilde': '~'}


def _grup(s, i):
    """s[i] == '{' iken içerik ve kapanışın ardındaki konum."""
    assert s[i] == '{', s[i:i + 20]
    d = 0
    for k in range(i, len(s)):
        d += (s[k] == '{') - (s[k] == '}')
        if d == 0:
            return s[i + 1:k], k + 1
    raise SyntaxError('kapanmayan ayraç: ' + s)


def _temiz(ham):
    ham = re.sub(r'\\(mathrm|text|mathit|rm)\b', '', ham)
    ham = re.sub(r'\\[,;: !]|\\quad|\s|[{}]', '', ham)
    return ham.replace('\\', '')


class _Ayristirici:
    """Özyinelemeli iniş; her düğüm ``ortam -> Nicelik`` işlevidir."""

    def __init__(self, tex, ortam, pm=1.0):
        s = re.sub(r'\\left|\\right|\\big[lr]?|\\Big[lr]?', '', tex)
        s = s.replace(r'\,', ' ').replace(r'\;', ' ').replace(r'\!', '').replace(r'\ ', ' ')
        s = re.sub(r'\(O/F\)(?=_)', r'\\mathrm{OF}', s).replace('O/F', r'\mathrm{OF}')
        self.s, self.i, self.o, self.pm, self.integral = s, 0, ortam, pm, 0
        self.bagli = set()          # toplam / integral değişkenleri

    # -- düşük düzey -------------------------------------------------------
    def bos(self):
        while self.i < len(self.s) and self.s[self.i] in ' \t\n~':
            self.i += 1

    def bak(self, *ops):
        self.bos()
        for op in ops:
            if self.s.startswith(op, self.i):
                son = self.i + len(op)
                if op[0] == '\\' and op[-1].isalpha() and son < len(self.s) and self.s[son].isalpha():
                    continue
                return op
        return None

    def al(self, *ops):
        op = self.bak(*ops)
        if op:
            self.i += len(op)
        return op

    def bekle(self, op):
        if not self.al(op):
            raise SyntaxError(f'{op!r} bekleniyordu: {self.s[self.i:self.i + 40]!r}')

    def alt_ayristir(self, ham):
        p = _Ayristirici(ham, self.o, self.pm)
        p.bagli = set(self.bagli)
        d = p.toplam()
        p.bitti()
        return d

    def bitti(self):
        self.bos()
        if self.i != len(self.s):
            raise SyntaxError(f'çevrilmeyen LaTeX: {self.s[self.i:]!r} ({self.s!r})')

    # -- dilbilgisi --------------------------------------------------------
    def toplam(self):
        eksi = self.al('-', '+') == '-'
        d = self.carpim()
        if eksi:
            d = (lambda a: lambda o: -a(o))(d)
        while True:
            op = self.al('+', '-', r'\pm')
            if not op:
                return d
            isaret = {'+': 1.0, '-': -1.0, r'\pm': self.pm}[op]
            if self.al('+', '-'):                      # "+ ... +" ardından gelen
                pass
            e = self.carpim()
            d = (lambda a, b, s: lambda o: a(o)._top(b(o), s))(d, e, isaret)

    def _carpan_basi(self):
        self.bos()
        if self.i >= len(self.s):
            return False
        c = self.s[self.i]
        if self.integral and re.match(r'd(\\[a-z]+|[a-z])(?![a-zA-Z])', self.s[self.i:]):
            return False
        if c in ')]}+-=,>&' or (c == '|' and self.mutlak):
            return False
        return not self.bak(r'\pm', r'\quad', r'\qquad')

    mutlak = False

    def carpim(self):
        d = self.us()
        while True:
            op = self.al(r'\cdot', r'\times', '*', '/')
            if not op and not self._carpan_basi():
                return d
            e = self.us()
            if op == '/':
                d = (lambda a, b: lambda o: a(o) / b(o))(d, e)
            else:
                d = (lambda a, b: lambda o: a(o) * b(o))(d, e)

    def us(self):
        d = self.etken()
        while self.al('^'):
            e = self.alt_ayristir(self._ham_arg())
            d = (lambda a, b: lambda o: a(o) ** b(o))(d, e)
        return d

    def _ham_arg(self):
        self.bos()
        if self.s[self.i] == '{':
            ham, self.i = _grup(self.s, self.i)
            return ham
        m = re.compile(r'\\[A-Za-z]+|.').match(self.s, self.i)
        self.i = m.end()
        return m.group()

    def etken(self):
        self.bos()
        s, i = self.s, self.i
        if i >= len(s):
            raise SyntaxError('beklenmeyen son: ' + s)
        m = re.compile(r'\.\.\.|\\ldots|\\cdots').match(s, i)
        if m:
            self.i = m.end()
            return lambda o: Nicelik(0.0, None)
        m = re.compile(r'\d+(\.\d+)?').match(s, i)
        if m:
            self.i = m.end()
            v = float(m.group())
            return lambda o: Nicelik(v)
        if s[i] in '([':
            self.i += 1
            eski, self.mutlak = self.mutlak, False
            tut, self.integral = self.integral, 0
            d = self.toplam()
            self.mutlak, self.integral = eski, tut
            self.bekle({'(': ')', '[': ']'}[s[i]])
            return d
        if s[i] == '{':
            ham, self.i = _grup(s, i)
            return self.alt_ayristir(ham)
        if s[i] == '|':
            self.i += 1
            self.mutlak = True
            d = self.toplam()
            self.mutlak = False
            self.bekle('|')
            return (lambda a: lambda o: Nicelik(abs(a(o).v), a(o).b))(d)
        if self.al(r'\frac'):
            a, b = self._ham_arg(), self._ham_arg()
            t = self._turev(a, b)
            if t:
                return t
            a, b = self.alt_ayristir(a), self.alt_ayristir(b)
            return lambda o: a(o) / b(o)
        if self.al(r'\sqrt'):
            n = None
            if self.al('['):
                j = s.index(']', self.i)
                n = self.alt_ayristir(s[self.i:j])
                self.i = j + 1
            a = self.alt_ayristir(self._ham_arg())
            if n is None:
                return lambda o: a(o) ** Nicelik(0.5)
            return lambda o: a(o) ** (Nicelik(1.0) / n(o))
        for ad, f in _ISLEV.items():
            if self.al('\\' + ad):
                a = self.us()
                return (lambda f, a: lambda o: Nicelik(f(a(o).yalin())))(f, a)
        if self.al(r'\max'):
            self.bekle('(')
            a = self.toplam()
            self.bekle(',')
            b = self.toplam()
            self.bekle(')')
            return lambda o: max(a(o), b(o), key=lambda n: n.v)
        for ad in ('sum', 'prod'):
            if self.al('\\' + ad):
                return self._dongu(ad)
        if self.al(r'\int'):
            return self._integral()
        return self._sembol_dugumu()

    def _turev(self, pay, payda):
        m1 = re.match(r'\s*(d|\\partial)(?=[\s\\A-Za-z])\s*(.+)$', pay, re.S)
        m2 = re.match(r'\s*(d|\\partial)(?=[\s\\A-Za-z])\s*(.+)$', payda, re.S)
        if not (m1 and m2):
            return None
        try:
            x, y = ad(m1.group(2)), ad(m2.group(2))
        except SyntaxError:
            return None
        anahtar = f'd{x}/d{y}'

        def hesap(o):
            if anahtar in o:
                return o[anahtar]
            f, t = o[x], o[y]
            assert isinstance(f, Islev), f'{anahtar} için Islev gerekli'
            h = max(abs(t.v), 1.0) * 1e-4
            fark = [f.f(Nicelik(t.v + k * h, t.b)) for k in (-2, -1, 1, 2)]
            pay_ = fark[0] - fark[3] + Nicelik(8.0) * (fark[2] - fark[1])
            return pay_ / Nicelik(12 * h, t.b)
        return hesap

    def _dongu(self, tur):
        sinir = {}
        for _ in range(2):
            op = self.al('_', '^')
            if op:
                sinir[op] = self._ham_arg()
        alt = sinir.get('_', '')
        ad_, _, ilk = alt.partition('=')
        deg = ad(ad_)
        if not deg:
            raise SyntaxError('toplam indisi yazılmamış: ' + self.s)
        ilk = int(ilk) if ilk else None
        son = self.alt_ayristir(sinir['^']) if '^' in sinir else None
        self.bagli.add(deg)
        d = self.carpim() if tur == 'sum' else self.us()
        self.bagli.discard(deg)

        def hesap(o):
            o2 = dict(o)
            if son is None:
                boy = {(v.ilk, len(v)) for k, v in o.items()
                       if isinstance(v, Dizi) and k.split('_')[-1].split(',')[-1] == deg}
                assert len(boy) == 1, f'{deg} indisli diziler belirsiz: {boy}'
                a, n = boy.pop()
                b = a + n - 1
            else:
                a, b = ilk, int(round(son(o).yalin()))
            top = None
            for k in range(a, b + 1):
                o2[deg] = Nicelik(k)
                v = d(o2)
                top = v if top is None else (top + v if tur == 'sum' else top * v)
            return top
        return hesap

    def _integral(self):
        sinir = {}
        for _ in range(2):
            op = self.al('_', '^')
            if op:
                sinir[op] = self._ham_arg()
        a = self.alt_ayristir(sinir.get('_', '0'))
        b = self.alt_ayristir(sinir['^'])
        self.integral += 1
        d = self.toplam()
        self.integral -= 1
        self.bekle('d')
        deg = self._sembol()

        def hesap(o, n=400):
            ust = b(o)
            alt = a(o)
            h = (ust.v - alt.v) / n
            top, o2 = None, dict(o)
            for k in range(n + 1):
                o2[deg] = o2['#deg'] = Nicelik(alt.v + k * h, ust.b)
                w = Nicelik((1 if k in (0, n) else 4 if k % 2 else 2) * h / 3, ust.b)
                v = d(o2) * w
                top = v if top is None else top + v
            return top
        return hesap

    # -- simge -------------------------------------------------------------
    def _sembol(self):
        """Simgenin kurallı adı. Çok harfli ad yalnız ortamda varsa tek simgedir."""
        self.bos()
        s = self.s
        m = re.compile(r'\\([A-Za-z]+)').match(s, self.i)
        if m:
            k = m.group(1)
            self.i = m.end()
            if k in _VURGU:
                ham = self._ham_arg()
                taban = _VURGU[k] + (_temiz(ham) if k == 'overline' else ad(ham))
            elif k in ('mathrm', 'text'):
                taban = _temiz(self._ham_arg())
            elif k in ('Delta', 'nabla', 'partial'):
                on = {'Delta': 'Δ', 'nabla': '∇', 'partial': '∂'}[k]
                if k == 'nabla' and self.al('^2'):
                    on = '∇²'
                return on + self._sembol()
            elif k in _YUNAN:
                taban = '\\' + k
            else:
                raise SyntaxError(f'tanınmayan komut \\{k}: {s!r}')
        else:
            m = re.compile(r'[A-Za-z]+').match(s, self.i)
            if not m:
                raise SyntaxError(f'simge bekleniyordu: {s[self.i:]!r}')
            kosu = m.group()
            taban = kosu[0]
            for n in range(len(kosu), 1, -1):
                if any(re.match(re.escape(kosu[:n]) + r"(?![A-Za-z])", a) for a in self.o):
                    taban = kosu[:n]
                    break
            self.i += len(taban)
        ust = alt = ''
        while True:
            if self.s.startswith("'", self.i):
                ust += "'"
                self.i += 1
            elif re.compile(r'\^(\*|0(?![.\d])|\{\*\}|\{0\})').match(s, self.i):
                m = re.compile(r'\^(\*|0|\{\*\}|\{0\})').match(s, self.i)
                ust += m.group(1).strip('{}')
                self.i = m.end()
            elif self.s.startswith('_', self.i) and not alt:
                self.i += 1
                alt = '_' + _temiz(self._ham_arg())
            else:
                return taban + ust + alt

    def _sembol_dugumu(self):
        a = self._sembol()
        deger = self.o.get(a)
        if isinstance(deger, Islev) and self.bak('('):
            self.bekle('(')
            args = [self.toplam()]
            while self.al(','):
                args.append(self.toplam())
            self.bekle(')')
            return lambda o: o[a].f(*[x(o) for x in args])

        def hesap(o):
            if a in o:
                v = o[a]
                if isinstance(v, Islev):
                    return v.f(o['#deg'])
                if isinstance(v, Dizi):
                    return v.al(o[a.split('_')[-1].split(',')[-1]].v)
                return v
            m = re.match(r'(.*[_,])([A-Za-z])\+1$', a)       # m_{0,i+1}
            if m and isinstance(o.get(m.group(1) + m.group(2)), Dizi):
                return o[m.group(1) + m.group(2)].al(o[m.group(2)].v + 1)
            if a == r'\pi':
                return Nicelik(math.pi)
            raise KeyError(f'{a!r} için değer verilmedi ({self.s!r})')
        return hesap


def ad(tex):
    """LaTeX simgesinin kurallı adı (ortam anahtarları da bundan geçer)."""
    p = _Ayristirici.__new__(_Ayristirici)
    p.s = re.sub(r'\\,|\\;', '', tex).replace('O/F', r'\mathrm{OF}').strip()
    p.i, p.pm, p.integral, p.bagli = 0, 1.0, 0, set()
    p.o = {re.match(r'[A-Za-z]*', p.s).group(): 1} if re.match(r'[A-Za-z]{2,}', p.s) else {}
    a = p._sembol()
    if p.s[p.i:].strip():
        raise SyntaxError(f'tek simge değil: {tex!r}')
    return a


def ortam(d):
    """{LaTeX simgesi: değer} → {kurallı ad: değer}; 'dX/dY' anahtarı türevdir."""
    s = {}
    for k, v in d.items():
        m = re.match(r'd(.+)/d(.+)$', k)
        s[f'd{ad(m.group(1))}/d{ad(m.group(2))}' if m else ad(k)] = (
            v if isinstance(v, (Nicelik, Dizi, Islev)) else Nicelik(v))
    return s


def hesapla(tex, env, pm=1.0):
    """Tek bir yanı (``=`` içermeyen ifade) birimli hesaplar."""
    o = ortam(env)
    p = _Ayristirici(tex, o, pm)
    d = p.toplam()
    p.bitti()
    return d(o)


def _bol(tex, ayirac):
    """Ayraç dışında (derinlik 0) ``ayirac`` düzenli ifadesinden böler."""
    cikti, d, i, bas = [], 0, 0, 0
    while i < len(tex):
        c = tex[i]
        if c == '\\' and i + 1 < len(tex) and tex[i + 1] in '{}':
            i += 2
            continue
        d += (c in '{([') - (c in '})]')
        m = ayirac.match(tex, i) if d == 0 else None
        if m:
            cikti.append(tex[bas:i])
            i = bas = m.end()
            continue
        i += 1
    cikti.append(tex[bas:])
    return [x.strip() for x in cikti]


_ILISKI = re.compile(r'=|\\approx(?![a-z])|\\leq(?![a-z])|\\geq(?![a-z])|\\neq(?![a-z])|\\rightarrow')
_VIRGUL = re.compile(r',\s*\\q?quad(?![a-z])')


# --------------------------------------------------------------------------
# Sayfa
# --------------------------------------------------------------------------
@dataclass
class Kutu:
    bolum: str                       # 's2_6'
    sira: int                        # 1'den başlar
    ham: str                         # kutunun iç HTML'i
    satir: int = 0
    siniflar: tuple = ()
    model_notu: str = ''             # data-model-gap anahtarı

    @property
    def tex(self):
        return re.findall(r'\$(.+?)\$', unescape(self.ham), re.S)

    def denklem(self, i=0):
        """i'inci denklemin yanları: 'a = b = c' → [a, b, c]."""
        hepsi = [d for t in self.tex for d in _bol(t, _VIRGUL)]
        return _bol(hepsi[i], _ILISKI)

    def denklem_sayisi(self):
        return sum(len(_bol(t, _VIRGUL)) for t in self.tex)

    def deger(self, env, yan=-1, denklem=0, pm=1.0):
        return hesapla(self.denklem(denklem)[yan], env, pm)

    @property
    def yalin(self):
        return re.sub(r'\s+', ' ', ' ; '.join(self.tex)).strip()


def sayfa_kutulari(metin=None):
    s = SAYFA.read_text(encoding='utf-8') if metin is None else metin
    s = re.sub(r'<!--.*?-->', lambda m: re.sub(r'[^\n]', ' ', m.group()), s, flags=re.S)
    bolum, n, cikti = None, 0, []
    desen = re.compile(r'<h3\b[^>]*data-i18n="fx\.(s\d+_\d+)\.h"|<div\b[^>]*class="(formula-box[^"]*)"([^>]*)>(.*?)</div>', re.S)
    for m in desen.finditer(s):
        if m.group(1):
            bolum, n = m.group(1), 0
        else:
            n += 1
            g = re.search(r'data-model-gap="([^"]+)"', m.group(3))
            cikti.append(Kutu(bolum, n, m.group(4), s.count('\n', 0, m.start()) + 1,
                              tuple(m.group(2).split()), g.group(1) if g else ''))
    return cikti


# --------------------------------------------------------------------------
# Kayıt
# --------------------------------------------------------------------------
#: (bölüm, sıra) → Kayit. Aynı kutu iki kez kaydedilirse hata.
KAYIT = {}


@dataclass
class Kayit:
    f: object                        # sayısal: f(kutu, nokta); tanım: None
    noktalar: tuple = ()
    sinif: str = 'doğru'             # doğru | düzeltildi | farklı model | tanım
    program: str = ''                # dosya:işlev
    kaynak: str = ''
    not_: str = ''
    metin: str = ''                  # yalnız 'tanım': kilitli LaTeX
    ek: dict = field(default_factory=dict)


SINIFLAR = ('doğru', 'düzeltildi', 'yeni', 'farklı model', 'tanım')


def _ekle(bolum, sira, kayit):
    assert (bolum, sira) not in KAYIT, f'{bolum}#{sira} iki kez kaydedildi'
    assert kayit.sinif in SINIFLAR, kayit.sinif
    KAYIT[bolum, sira] = kayit


def sinama(bolum, sira, noktalar, *, sinif='doğru', program='', kaynak='', not_=''):
    """Sayısal sınamayı kaydeder. ``noktalar`` en az iki; işlev ``f(kutu, nokta)``."""
    noktalar = tuple(noktalar)
    assert len(noktalar) >= 2, f'{bolum}#{sira}: en az iki nokta'
    assert program or kaynak, f'{bolum}#{sira}: program karşılığı ya da kaynak yaz'

    def sar(f):
        _ekle(bolum, sira, Kayit(f, noktalar, sinif, program, kaynak, not_))
        return f
    return sar


def kosu(modul):
    """Bir sınama dosyasının (bölüm, sıra, nokta no) üçlüleri."""
    return [(b, i, n) for (b, i), k in sorted(KAYIT.items())
            if k.f is not None and k.f.__module__ == modul for n in range(len(k.noktalar))]


@lru_cache(maxsize=1)
def _dizin():
    return {(k.bolum, k.sira): k for k in sayfa_kutulari()}


def sina(bolum, sira, nokta):
    """Kutuyu sayfadan okur ve kayıtlı sınamayı bir noktada koşar."""
    kayit = KAYIT[bolum, sira]
    assert (bolum, sira) in _dizin(), f'sayfada {bolum}#{sira} kutusu yok'
    kayit.f(_dizin()[bolum, sira], kayit.noktalar[nokta])


def tanim(bolum, sira, metin, neden, *, kaynak='', program=''):
    """Sayısal karşılığı olmayan kutu: metni kilitli, 'doğrulandı' SAYILMAZ."""
    assert len(neden) > 15, f'{bolum}#{sira}: gerekçe yaz'
    _ekle(bolum, sira, Kayit(None, (), 'tanım', program, kaynak, neden, metin))


def yakin(a, b, rel=1e-9, abs_=0.0, ne=''):
    """Değer ve boyut birlikte kıyaslanır."""
    if not _ayni(a.b, b.b):
        raise BoyutHatasi(f'{ne} boyut: {a} ⟷ {b}')
    assert math.isclose(a.v, b.v, rel_tol=rel, abs_tol=abs_), f'{ne}: {a} ⟷ {b}'


def esit(kutu, env, beklenen, *, denklem=0, rel=1e-9, yan=None, pm=1.0, abs_=0.0):
    """Denklemin sağındaki HER yan ``beklenen``e eşit (ya da verilen ``yan``)."""
    parcalar = kutu.denklem(denklem)
    for i in (range(1, len(parcalar)) if yan is None else (yan,)):
        yakin(hesapla(parcalar[i], env, pm), beklenen, rel, abs_, f'{kutu.bolum}#{kutu.sira} "{parcalar[i]}"')


# --------------------------------------------------------------------------
# Kendiliğinden bozma
# --------------------------------------------------------------------------
def _alt_simge_maskesi(t):
    """Alt simge ve komut adı içindeki konumlar (bozulmaz: ad değişikliğidir)."""
    ort = [False] * len(t)
    for m in re.finditer(r'_', t):
        j = m.end()
        son = _grup(t, j)[1] if j < len(t) and t[j] == '{' else j + 1
        for k in range(m.start(), min(son, len(t))):
            ort[k] = True
    for m in re.finditer(r'\\[A-Za-z]+|\^(0|\{0\})(?![.\d])', t):
        for k in range(m.start(), m.end()):
            ort[k] = True
    return ort


def bozmalar(ham):
    """Kutunun bozuk hâlleri: (ad, iç HTML). Yalnız ``$…$`` içi bozulur."""
    cikti = []
    for m in re.finditer(r'\$(.+?)\$', ham, re.S):
        t, on, son = m.group(1), ham[:m.start(1)], ham[m.end(1):]
        maske = _alt_simge_maskesi(t)
        for i, c in enumerate(t):
            if maske[i]:
                continue
            if c.isdigit():
                cikti.append((f'rakam@{i}', on + t[:i] + ('8' if c == '9' else str(int(c) + 1)) + t[i + 1:] + son))
            elif c in '+-':
                cikti.append((f'işaret@{i}', on + t[:i] + ('-' if c == '+' else '+') + t[i + 1:] + son))
        for f in re.finditer(r'\\frac(?=\{)', t):
            if maske[f.start()] and t[f.start() - 1] in '_{':
                continue
            a, i = _grup(t, f.end())
            b, j = _grup(t, i)
            if not re.match(r'\s*(d|\\partial)[\s\\A-Za-z]', b):
                cikti.append((f'ters kesir@{f.start()}', on + t[:f.start()] + r'\frac{' + b + '}{' + a + '}' + t[j:] + son))
        for f in re.finditer(r'\\sqrt(?=\{)', t):
            cikti.append((f'kök yok@{f.start()}', on + t[:f.start()] + t[f.end():] + son))
        cikti.append(('iki kat', on + t.rstrip() + r' \cdot 2' + son))
    return cikti

"""Türkçe ve İngilizce kılavuz aynı içeriği taşır (V310/KILAVUZ-EN).

İki kaynak bölüm bölüm karşılaştırılır: başlık, tablo, şekil ve ayrık bağıntı
sırası; tablo satır ve sütunları; satır içi bağıntılar; sayılar ve birimleri.
Ondalık ayırıcı (TR virgül, EN nokta), binlik boşluk ve yüzde işaretinin yeri
dil kuralıdır, karşılaştırmadan önce tek yazıma çevrilir. Dilin kendisinden
gelen ayrılıklar ISTISNA'da adıyla ve gerekçesiyle durur.

Ölçütler: docs/scofield/raw/OH/V310/kilavuz-en/OLCUT.md (E3-E6).
"""
import re
from collections import Counter
from pathlib import Path

import pytest

KILAVUZ = Path(__file__).resolve().parents[1] / 'docs/user_guide'
AD = {'tr': 'HRMA-Kullanma-Kilavuzu-TR.tex', 'en': 'HRMA-User-Guide-EN.tex'}

#: (bölüm, tür, yalnız TR'de, yalnız EN'de, gerekçe)
ISTISNA = (
    ('sec:ekb', 'madde', {'item': 1}, {},
     'Gerileme hızı ve regresyon hızı Türkçede iki terim, İngilizcede bir '
     '(regression rate)'),
    ('sec:ekb', 'sayı', {'3.0 ': 1}, {},
     '3.0.6 terim değişikliği (çalkalanma, çalkantı) yalnız Türkçededir'),
    ('tab:menu', 'sütun', {}, {},
     'pencere menüsünün Türkçe karşılığı sütunu: menü zaten İngilizcedir'),
    ('sec:guverte', 'bağıntı', {r'e^{\text{üs}}': 1},
     {r'e^{\text{exponent}}': 1}, 'bağıntının içindeki sözcük'),
    ('sec:genel', 'kimlik', {'bu yazı tipiyle': 1}, {'in this typeface': 1},
     'yazı tipi örneği, kimlik değildir'),
    ('sec:kurulum', 'kimlik', {'Belgeler/HRMA/projects': 1,
                               'Belgeler/HRMA': 1},
     {'Documents/HRMA/projects': 1, 'Documents/HRMA': 1},
     'işletim sisteminin klasör adı kendi dilinde'),
)

#: Ürünün iki dildeki alan açıklaması aynı sayıyı birinde yazıyla verir.
YAZIYLA = (('ıfırdan büyük', '0'), ('Çift Eksenli', '2'), ('Tek Eksenli', '1'))

#: İki dilde aynı yazılan birimler; uzun olan önce denenir.
BIRIM = ('kg/m2s', 'kg/m3', 'kW/m2', 'MW/m2', 'm/s2', 'mm/s', 'mm2', 'cm2', 'm2',
         'g/mol', 'kg/kmol', 'kg/s', 'm/s', 'N·s', 'kN·s', 'MPa', 'kPa', 'Pa',
         'bar', 'kW', 'kHz', 'Hz', 'kN', 'MN', 'MB', 'km', 'mm', 'kg', 'USD',
         '°C', '°', '%', 'K', 'N', 's', 'm', 'g', 'L', 'W')
SAYI = re.compile(r'(?<![\w.,\\-])(\d+(?:\.\d+)?)(?![\w]*\d)')


def oku(dil):
    s = (KILAVUZ / AD[dil]).read_text(encoding='utf-8')
    s = s[s.index(r'\begin{document}'):]
    s = re.sub(r'(?m)(?<!\\)%.*$', '', s)
    return s.replace('\\allowbreak{}', '')


def bolumler(s):
    """{etiket: gövde}; ilk başlıktan öncesi 'kapak'."""
    p = re.split(r'(?m)^\\section\{', s)
    cikti = {'kapak': p[0]}
    for g in p[1:]:
        e = re.match(r'[^\n]*\\label\{([^}]*)\}', g)
        assert e, g[:80]
        cikti[e.group(1)] = '\\section{' + g
    return cikti


METIN = {d: oku(d) for d in AD}
BOLUM = {d: bolumler(METIN[d]) for d in AD}
ETIKETLER = list(BOLUM['tr'])


def yalin(s, dil):
    """Sayı yazımını tek biçime getirir: 26\\,839 -> 26839, 1,5 -> 1.5."""
    s = re.sub(r'\\(?:label|ref|begin|end)\{[^}]*\}', ' ', s)
    s = re.sub(r'\\ekran\{[^}]*\}', ' ', s)
    s = re.sub(r'p\{[^{}]*(?:cm|relax)\}|\[(?:leftmargin[^\]]*|H|htbp)\]',
               ' ', s)
    s = re.sub(r'\\(?:kod|texttt)\{(?:[^{}]|\{\})*\}', ' ', s)
    s = re.sub(r'\\textsuperscript\{(\d)\}', r'\1', s)
    s = re.sub(r'\\textsubscript\{[^}]*\}', '', s)
    s = s.replace('{,}', ',').replace('{.}', '.')
    s = re.sub(r'\b[123](?:-?[BD]\b)', '', s)           # 1B/1D, 2B/2-D, 3B/3D
    s = re.sub(r'(?<![\d,])(\d),(\d),(\d)(?![\d,])', r'\1 \2 \3', s)   # yön vektörü
    if dil == 'tr':
        for yazi, sayi in YAZIYLA:
            s = s.replace(yazi, ' %s ' % sayi)
        s = s.replace(r'\%$\pm$', r'$\pm$\%')
        s = re.sub(r'(?<=\d),(?=\d)', '.', s)
        s = re.sub(r'\\%\s*(\d+(?:\.\d+)?(?:--?\d+(?:\.\d+)?)?)', r'\1\\%', s)
    s = re.sub(r'(?<=\d)\\,(?=\d{3})', '', s)
    return s.replace('\\%', '%').replace('~', ' ').replace('\\,', ' ')


def sayilar(s, dil):
    """Sayı ve ardından gelen birim, çoklu küme."""
    s = yalin(s, dil)
    cikti = Counter()
    for m in SAYI.finditer(s):
        kalan = s[m.end():m.end() + 14].lstrip()
        kalan = re.sub(r'^(?:\\text\{|--?\d+(?:\.\d+)?\s*)', '', kalan)
        b = next((b for b in BIRIM if kalan.startswith(b)
                  and not re.match(r'\w', kalan[len(b):])), '')
        cikti['%s %s' % (m.group(1), b)] += 1
    return cikti


def yapi(s):
    """Başlık, tablo, şekil ve ayrık bağıntıların sırası, etiketiyle."""
    cikti = []
    for m in re.finditer(
            r'\\(section|subsection|subsubsection|paragraph)\*?\{'
            r'|\\begin\{(table|longtable|enumerate|itemize|description)\}'
            r'|\\ekran\{|(?<!\\)\\\[|\\label\{([^}]*)\}'
            r'|\\begin\{(notkutu|uyarikutu)\}', s):
        cikti.append(m.group(1) or m.group(2) or m.group(3) or m.group(4)
                     or ('ekran' if 'ekran' in m.group(0) else 'bağıntı'))
    # şekil etiketi makronun üçüncü bağımsız değişkenidir
    return cikti + re.findall(r'\{(fig:[\w-]+)\}', s)


def bagintilar(s, dil):
    s = re.sub(r'\\ui\{(?:[^{}]|\{[^{}]*\})*\}', '', s)
    b = re.findall(r'(?<!\\)\$([^$]+)\$', s) + re.findall(
        r'(?<!\\)\\\[(.*?)\\\]', s, re.S)
    cikti = Counter()
    for x in b:
        x = x.replace('{,}', '.').replace('{.}', '.')
        x = re.sub(r'_\{(?:vak|vac)\}', '_{v}', x)
        cikti[re.sub(r'\s+', '', x)] += 1
    return cikti


def tablolar(s):
    """{etiket: satırlar}; satır, hücre listesidir."""
    cikti = {}
    for m in re.finditer(r'\\begin\{(longtable|tabular)\}(.*?)\\end\{\1\}', s,
                         re.S):
        g = m.group(2)
        once = s[max(0, m.start() - 400):m.start()]
        e = re.findall(r'\\label\{(tab:[^}]*)\}', g) or re.findall(
            r'\\label\{(tab:[^}]*)\}', once)
        ad = e[-1] if e else 'etiketsiz-%d' % len(cikti)
        satirlar = [re.split(r'(?<!\\)&', x) for x in re.split(r'\\\\\*?', g)
                    if x.strip()]
        assert ad not in cikti, ad
        cikti[ad] = satirlar
    return cikti


def fark(a, b, bolum, tur):
    """İki çoklu kümenin farkı, bilinen dil ayrılıkları düşülerek."""
    t, e = a - b, b - a
    for x in ISTISNA:
        if x[0] == bolum and x[1] == tur:
            t, e = t - Counter(x[2]), e - Counter(x[3])
    return dict(t), dict(e)


def test_bolum_sirasi_ayni():
    assert list(BOLUM['en']) == ETIKETLER
    assert len(ETIKETLER) - 1 == METIN['tr'].count('\\section{') >= 30
    for d in AD:                                   # kısım ve ek sınırları
        assert METIN[d].count('\\part*{') == 2
        assert METIN[d].count('\\appendix') == 1


@pytest.mark.parametrize('etiket', ETIKETLER)
def test_baslik_tablo_sekil_baginti_sirasi_ayni(etiket):
    assert yapi(BOLUM['en'][etiket]) == yapi(BOLUM['tr'][etiket])


@pytest.mark.parametrize('etiket', ETIKETLER)
def test_madde_sayisi_ayni(etiket):
    n = {d: Counter(item=len(re.findall(r'\\item\b', BOLUM[d][etiket])))
         for d in AD}
    assert fark(n['tr'], n['en'], etiket, 'madde') == ({}, {})


@pytest.mark.parametrize('etiket', ETIKETLER)
def test_tablo_satir_ve_sutunlari_ayni(etiket):
    t, e = (tablolar(BOLUM[d][etiket]) for d in ('tr', 'en'))
    assert list(t) == list(e)
    for ad in t:
        a, b = ([len(x) for x in y[ad]] for y in (t, e))
        if any(x[:2] == (ad, 'sütun') for x in ISTISNA):
            a = [min(x, 3) for x in a]
        assert a == b, ad


@pytest.mark.parametrize('etiket', ETIKETLER)
def test_sayilar_ve_birimler_ayni(etiket):
    t, e = (sayilar(BOLUM[d][etiket], d) for d in ('tr', 'en'))
    assert fark(t, e, etiket, 'sayı') == ({}, {})


@pytest.mark.parametrize('etiket', ETIKETLER)
def test_her_tablo_satirinin_sayilari_ayni(etiket):
    t, e = (tablolar(BOLUM[d][etiket]) for d in ('tr', 'en'))
    kotu = []
    for ad in t:
        for i, (a, b) in enumerate(zip(t[ad], e[ad])):
            f = fark(sayilar('&'.join(a), 'tr'), sayilar('&'.join(b), 'en'),
                     '%s/%d' % (ad, i), 'satır')
            if f != ({}, {}):
                kotu.append((ad, i) + f)
    assert kotu == []


@pytest.mark.parametrize('etiket', ETIKETLER)
def test_bagintilar_ayni(etiket):
    t, e = (bagintilar(BOLUM[d][etiket], d) for d in ('tr', 'en'))
    assert fark(t, e, etiket, 'bağıntı') == ({}, {})


@pytest.mark.parametrize('etiket', ETIKETLER)
def test_kimlikler_ayni(etiket):
    """Alan kimlikleri, dosya adları ve modül adları çevrilmez."""
    n = {}
    for d in AD:
        s = re.sub(r'\\ref\{[^}]*\}', '', BOLUM[d][etiket])
        n[d] = Counter(re.sub(r'\s+', ' ', x) for x in re.findall(
            r'\\(?:kod|texttt)\{((?:[^{}]|\{\})*)\}', s))
    assert fark(n['tr'], n['en'], etiket, 'kimlik') == ({}, {})


def test_istisna_listesi_kisa_ve_gerekceli():
    assert len(ISTISNA) + len(YAZIYLA) <= 10
    assert all(len(x) == 5 and len(x[4]) > 20 for x in ISTISNA)

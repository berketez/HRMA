"""İngilizce kullanma kılavuzunun 3.1.0 metni (V310/KILAVUZ-EN).

Türkçe metinle eşitlik ``test_v310_kilavuz_esitlik.py``dedir. Burada İngilizce
metnin kendisi ekranla ve programla karşılaştırılır:

* tırnaklanan arayüz adı uygulamanın İngilizce sözlüğünde var mı,
* bağıntı sağlamaları ve örnek sayıları hesap yanıtıyla kapanıyor mu,
* girdi tabloları İngilizce formun alanları, sınırları ve adları mı,
* üslup kuralları ve görüntü planının İngilizce satırları.

Ölçütler: docs/scofield/raw/OH/V310/kilavuz-en/OLCUT.md.
"""
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

from tests import test_v310_kilavuz_tr as TR
from tests.support import kilavuz_sayilari as K
from tests.support.kanit import kanit_gerekli

KOK = Path(__file__).resolve().parents[1]
KILAVUZ = KOK / 'docs/user_guide'
METIN = (KILAVUZ / 'HRMA-User-Guide-EN.tex').read_text(encoding='utf-8')
PLAN = KILAVUZ / 'goruntu_plani.json'
YENI = TR.YENI
duz = TR.duz

# hesap yanıtları Türkçe sınamayla aynı gövdeden ve aynı bellekten gelir
hesap, degerler = TR.hesap, TR.degerler


def bolum(etiket):
    return TR.bolum(etiket, METIN)


# ---------------------------------------------------------------- belge yapısı

@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_ekran_okuyucusu_iki_dili_eksiksiz_okur(dil):
    from hrma.ui_belge import KILAVUZ_TEX, kilavuz_belgesi
    d = kilavuz_belgesi(dil, KILAVUZ / KILAVUZ_TEX[dil])
    assert d['bilinmeyen'] == [] and d['cozulmeyen'] == []
    ham = json.dumps(d, ensure_ascii=False)
    # formül düğümleri dışında ters bölülü komut ekrana çıkmaz
    ham = re.sub(r'\["[mM]", null, "(?:[^"\\]|\\.)*"\]', '', ham)
    ham = ham.replace(r'%LOCALAPPDATA%\\HRMA', '')           # Windows yolu
    if dil == 'tr':
        # Bilinen TR kusuru: seçenek listesinin üç noktası ham komut (rapor A26)
        assert ham.count(r'\\ldots') <= 1
        ham = ham.replace(r'\\ldots', '')
    assert re.findall(r'\\\\[a-zA-Z]{2,}', ham) == []
    assert not re.search(r'\{[,.]\}|~~|\$', ham)


def test_bos_yer_tutucu_yok():
    govde = re.sub(r'(?<!\\)%.*', '', METIN)
    assert re.findall(r'(?i)TODO|FIXME|XXX|to be written|placeholder text|'
                      r'coming soon|under construction|@@|lorem', govde) == []


# ---------------------------------------------------------------- üslup

YASAK = {
    'eğitim amacı': r'(?i)\beducational\b|for teaching',
    'ilke cümlesi': r'(?i)\binvent(?:s|ed|ing)?\b|made[- ]up number|fabricat',
    'pazarlama': r'(?i)high[- ]fidelity|world[- ]class|state[- ]of[- ]the[- ]art|'
                 r'cutting[- ]edge|powerful|seamless|unique|best[- ]in[- ]class|'
                 r'revolutionary|effortless|professional[- ]grade|'
                 r'\beasily\b|\bsimply\b',
    'başka yazılım önerisi': r'(?i)\b(?:SolidWorks|Fusion ?360|ANSYS|Abaqus|'
                             r'RPA|OpenMotor|BurnSim|RASAero|NX)\b',
}


def _sade(govde):
    govde = re.sub(r'\\begin\{longtable\}(?:(?!\\end\{longtable\}).)*'
                   r'Effect on the calculation.*?\\end\{longtable\}', '',
                   govde, flags=re.S)
    return re.sub(r'\\kod\{[^}]*\}|\\texttt\{(?:[^{}]|\{\})*\}|'
                  r'\\(?:ref|label)\{[^}]*\}|(?<!\\)%.*', '', govde)


@pytest.mark.parametrize('ad', sorted(YASAK))
@pytest.mark.parametrize('etiket', YENI)
def test_uslup_kurallari(etiket, ad):
    assert re.findall(YASAK[ad], _sade(bolum(etiket))) == []


@pytest.mark.parametrize('etiket', YENI)
def test_unlem_ve_soru_yok(etiket):
    govde = re.sub(r'\\ui\{(?:[^{}]|\{[^{}]*\})*\}|\$[^$]*\$|\\\[.*?\\\]', '',
                   _sade(bolum(etiket)), flags=re.S).replace('m_b = k_b', '')
    assert '!' not in govde and '?' not in govde


def test_metinde_turkce_sozcuk_kalmadi():
    govde = re.sub(r'\\ekran\{[^}]*\}|\\(?:ref|label)\{[^}]*\}|(?<!\\)%.*', '',
                   METIN[METIN.index(r'\begin{document}'):])
    soz = {w for w in re.findall(r'[^\W\d_]+', govde)
           if re.search('[çğıöşüÇĞİÖŞÜ]', w)}
    assert soz <= {'Tezgöçen', 'Türkiye', 'Türkçe', 'Schütte', 'Müller',
                   'für', 'Andøya', 'Köhler',
                   # sürüm geçmişi: Türkçe arayüzde değişen terim
                   'çalkalanma', 'çalkantı'}


# ---------------------------------------------------------------- arayüz adları

OKU = r'''
const fs = require('fs'), vm = require('vm');
const T = {};
for (const f of process.argv.slice(1)) {
  const g = { addEventListener() {}, console,
    document: { addEventListener() {}, querySelectorAll() { return []; },
                documentElement: {} },
    localStorage: { getItem() { return null; } },
    I18N: { register(d) { Object.assign(T, d.en || {}); } } };
  g.window = g.self = g.globalThis = g;
  vm.runInNewContext(fs.readFileSync(f, 'utf8'), g, { filename: f });
}
console.log(JSON.stringify(Object.values(T).filter(v => typeof v === 'string')));
'''


@pytest.fixture(scope='module')
def sozluk():
    """Yalnız İngilizce sözlük; sayfa kaynağındaki sabit İngilizce metinler ve
    masaüstü penceresinin menüsü eklenir."""
    dosyalar = [str(p) for d in ('hrma/static/ui/i18n', 'hrma/static/js')
                for p in sorted((KOK / d).glob('i18n*.js'))
                if p.name != 'i18n.js']
    r = subprocess.run(['node', '-e', OKU] + dosyalar, capture_output=True,
                       text=True, check=True)
    import html
    metinler = {' '.join(html.unescape(re.sub(r'<[^>]+>', '', v)).split())
                for v in json.loads(r.stdout)}
    kalip = [re.sub(r'\\\{\w+\\\}', '[^;]+?', re.escape(s)) for s in metinler
             if re.search(r'\{\w+\}', s)
             and len(re.sub(r'\{\w+\}|\W', '', s)) >= 4]
    return metinler, re.compile('(?:%s)$' % '|'.join(kalip))


@pytest.mark.parametrize('etiket', YENI)
def test_metindeki_arayuz_adlari_ingilizce_ekranda_var(etiket, sozluk):
    yok = sorted(a for a in TR._adlar(bolum(etiket))
                 if not TR._ekranda(a, sozluk))
    assert yok == []


def test_ekranda_olmayan_ad_yakalanir(sozluk):
    for a in ('LAUNCH DESIGNER NOW', 'Fire the motor button', 'Çalışma alanı'):
        assert not TR._ekranda(a, sozluk), a


def test_turkce_ad_ile_ingilizce_ad_ayni_ogedir(sozluk):
    """Her Türkçe ``\\ui{}`` adının sırası İngilizcede de bir addır."""
    for e in YENI:
        t, i = (len(re.findall(r'\\ui\{', TR.bolum(e, m)))
                for m in (TR.METIN, METIN))
        assert t == i, (e, t, i)


ESKI = ('LAUNCH DESIGNER', 'RECENT PROJECTS', 'PERFORMANCE SUMMARY',
        'MOTOR DESIGN', 'DESIGN REPORT', 'Export Results',
        'Calculate Motor Performance', 'EXPORT AND CAD', 'Analysis Dock',
        'ANALYSIS DOCK', 'Analysis Center', 'project bar', 'designer page',
        'home page')


@pytest.mark.parametrize('etiket', YENI)
def test_eski_ekranin_adlari_kalmadi(etiket):
    govde = bolum(etiket)
    assert [e for e in ESKI if e in govde] == []


# ---------------------------------------------------------------- görüntü planı

def _arac():
    s = importlib.util.spec_from_file_location(
        'kilavuz_goruntu', KOK / 'tools/kilavuz_goruntu.py')
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def _sekiller():
    return [y for y in re.findall(r'\\ekran\{([^}]*)\}', METIN)
            if not y.startswith('#')]


def test_her_seklin_goruntusu_ya_da_cekim_kaydi_var():
    planli = {k['dosya'] for k in _arac().plani_oku(PLAN, 'en')['goruntuler']}
    assert [y for y in _sekiller()
            if y not in planli and not (KILAVUZ / y).exists()] == []
    assert [y for y in planli if y not in _sekiller()] == []
    assert [y for y in _sekiller() if re.search(r'(?:^|[/_-])tr[-_.]', y)] == []


def test_planin_iki_dili_bire_bir(sozluk):
    t, e = (_arac().plani_oku(PLAN, d)['goruntuler'] for d in ('tr', 'en'))
    assert [k['ad'][:-3] for k in t] == [k['ad'][:-3] for k in e]
    ekran = {'sekme', 'bolum', 'metin', 'dugme', 'sec'}
    for a, b in zip(t, e):
        assert b['dosya'] == a['dosya'].replace('_tr.png', '_en.png')
        for x in ('ornek', 'genislik', 'yukseklik', 'kirp', 'surdur'):
            assert a.get(x) == b.get(x), (b['ad'], x)
        assert [list(s) for s in a['adimlar']] == [list(s) for s in b['adimlar']]
        for s, u in zip(a['adimlar'], b['adimlar']):
            ((ad, v),), ((_, w),) = s.items(), u.items()
            if ad not in ekran:
                assert v == w
            for y in (w.values() if isinstance(w, dict) else [w]):
                assert ad not in ekran or TR._ekranda(y, sozluk), y


# ---------------------------------------------------------------- örnek sayıları

@pytest.mark.parametrize('etiket', TR.ETIKETLER)
def test_ornek_sayilari_hesaptandir(etiket, degerler):
    """Türkçe metinle aynı tablo, aynı değerler; İngilizce kalıplar."""
    assert K.yanlislar(METIN, 'en', degerler, (etiket,)) == []


@pytest.mark.parametrize('etiket', sorted(K.SABIT))
def test_ornek_bolumunde_sahipsiz_sayi_yok(etiket):
    assert K.sahipsiz(METIN, 'en', etiket) == []


@pytest.mark.parametrize('eski,yeni', (
    ('Fuel grain & 6', 'Fuel grain & 7'), ('Isp 125.3', 'Isp 125.4'),
    ('Kn\nclimbs from 222', 'Kn\nclimbs from 223')))
def test_yenileme_bozulan_sayiyi_geri_verir(eski, yeni, degerler):
    assert METIN.count(eski) == 1
    bozuk = METIN.replace(eski, yeni)
    assert K.yanlislar(bozuk, 'en', degerler) != []
    assert K.yenile(bozuk, 'en', degerler)[0] == METIN


def test_bagintilar_metinde_duruyor():
    """Türkçe sınamanın sağladığı bağıntılar İngilizce metinde de yazılıdır."""
    for etiket, b in (('sec:akis', r'$A_t = \dot m\,c^*/(C_D\,P_c)$'),
                      ('sec:ekb', r'$c^* = P_c\,C_D\,A_t/\dot m$'),
                      ('sec:uyg-kati', r'P_c = K_n\,\rho_p\,r\,c^*')):
        assert b in ' '.join(bolum(etiket).split()), etiket


# ---------------------------------------------------------------- girdi tabloları

DOKUM = KOK / 'docs/scofield/raw/OH/V310/kilavuz-en/form_alanlari_en.json'


@pytest.mark.parametrize('tur,sayfa', (
    ('hib', 'hybrid'), ('kati', 'solid'), ('sivi', 'liquid')))
def test_girdi_tablolari_formun_alanlaridir(tur, sayfa):
    kaynak = TR.form_kaynagi(sayfa)
    n = 0
    for m in re.finditer(r'\\label\{tab:%s-(\w+)\}\\\\(.*?)'
                         r'\\end\{longtable\}' % tur, METIN, re.S):
        if m.group(1) in ('cikti', 'hukum', 'ortam') and tur == 'sivi' or \
                m.group(1) in ('cikti', 'hukum'):
            continue
        for k, birim, sinir in re.findall(
                r'\} & \\texttt\{((?:[^{}]|\{\})*)\} & ([^&]*) & ([^&]*) &',
                m.group(2)):
            k = duz(k)
            e = re.search(r'<(?:input|select|textarea)\b[^>]*\bid="%s"[^>]*>'
                          % re.escape(k), kaynak)
            assert e, k
            s = re.fullmatch(r'\s*([-\d.e]+) -- ([-\d.e]+)\s*', sinir)
            if s and ' min=' in e.group(0):
                # sınır, formun kendi min/max değeridir (betikle değişenler
                # dökümden gelir: test_girdi_tablolari_dokumden_uretildi)
                assert 'min="%s"' % s.group(1) in e.group(0), k
                assert 'max="%s"' % s.group(2) in e.group(0), k
            n += 1
    assert n >= 60


def test_girdi_tablolari_dokumden_uretildi():
    """Dökümdeki her alanın kimliği, tablosunda tam bir satırdır."""
    d = json.loads(kanit_gerekli(DOKUM).read_text(encoding='utf-8'))
    onek = {'hibrit': 'hib', 'kati': 'kati', 'sivi': 'sivi', 'saha': 'saha'}
    n = 0
    for tur, gruplar in d.items():
        for g in gruplar:
            m = re.search(r'\\label\{tab:%s-%s\}\\\\(.*?)\\end\{longtable\}'
                          % (onek[tur], g['kimlik']), METIN, re.S)
            assert m, (tur, g['kimlik'])
            satir = [duz(k) for k in re.findall(
                r'\} & \\texttt\{((?:[^{}]|\{\})*)\} &', m.group(1))]
            assert satir == [a['id'] for a in g['alanlar']], g['kimlik']
            sinir = [x for x in re.findall(
                r'\} & \\texttt\{(?:[^{}]|\{\})*\} & [^&]* & ([^&]*) &',
                m.group(1))]
            for a, x in zip(g['alanlar'], sinir):
                assert ('%s -- %s' % (a['min'], a['max']) == x.strip()) == \
                    bool(a['min'] and a['max']), a['id']
            n += len(satir)
    # sayı dondurulmaz: döküm formdan üretilir (form_dokumu.py) ve kendisi de
    # formla karşılaştırılır (test_dokum_formun_bugunku_alanlaridir)
    assert n == sum(len(g['alanlar']) for t in d.values() for g in t) >= 271


@pytest.mark.parametrize('tur,sayfa', (
    ('hibrit', 'hybrid'), ('kati', 'solid'), ('sivi', 'liquid'),
    ('saha', 'launch-site')))
def test_dokum_formun_bugunku_alanlaridir(tur, sayfa):
    """Forma alan eklenir ya da sınırı değişirse döküm (ve kılavuz tablosu)
    yeniden üretilmelidir: her döküm alanı sayfadadır, sayfadaki sınırı taşır."""
    kaynak = TR.form_kaynagi(sayfa)
    d = json.loads(kanit_gerekli(DOKUM).read_text(encoding='utf-8'))[tur]
    etiket = {}
    for m in re.finditer(r'<(?:input|select|textarea)\b[^>]*\bid="([^"]+)"'
                         r'[^>]*>', kaynak):
        etiket[m.group(1)] = m.group(0)
    alan = {a['id']: a for g in d for a in g['alanlar']}
    assert sorted(set(alan) - set(etiket)) == []
    for k, a in alan.items():
        for s in ('min', 'max'):
            v = re.search(r'\b%s="([^"]*)"' % s, etiket[k])
            if v and a[s] and 'datetime' not in etiket[k]:
                assert a[s] == v.group(1), (k, s)


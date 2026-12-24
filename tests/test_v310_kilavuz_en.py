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
from tests.support.kanit import kanit_gerekli

KOK = Path(__file__).resolve().parents[1]
KILAVUZ = KOK / 'docs/user_guide'
METIN = (KILAVUZ / 'HRMA-User-Guide-EN.tex').read_text(encoding='utf-8')
PLAN = KILAVUZ / 'goruntu_plani.json'
YENI = TR.YENI
duz = TR.duz

# hesap yanıtları Türkçe sınamayla aynı gövdeden ve aynı bellekten gelir
hesap, hibrit, kati, sivi = TR.hesap, TR.hibrit, TR.kati, TR.sivi


def bolum(etiket):
    return TR.bolum(etiket, METIN)


def en(v, d):
    """İngilizce sayı yazımı: ondalık nokta, beş basamaktan başlayan grup."""
    return TR.tr(v, d).replace(',', '.').replace('\\.', '\\,')


def gecer(etiket, *parcalar):
    govde = ' '.join(bolum(etiket).split())
    yok = [p for p in parcalar if ' '.join(p.split()) not in govde]
    assert yok == []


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


# ---------------------------------------------------------------- bağıntılar

def test_bagintilar_hesap_yanitiyla_kapanir(hibrit, kati, sivi):
    """Türkçe sınamanın denetlediği sağlamalar İngilizce yazımıyla."""
    g0 = TR.G0
    gecer('sec:ilk15', r'3000/(%s \times 9{.}80665) = %s$' % tuple(
        ('%.*f' % (d, v)).replace('.', '{.}') for v, d in (
            (hibrit['isp'], 1), (hibrit['mdot_total'], 3))))
    assert hibrit['mdot_total'] == pytest.approx(
        3000 / (hibrit['isp'] * g0), rel=1e-9)
    gecer('sec:uyg-hibrit', r'\frac{%s \times %s}{9{.}80665} = %s' % tuple(
        ('%.*f' % (d, v)).replace('.', '{.}') for v, d in (
            (hibrit['c_star'], 1), (hibrit['cf'], 4), (hibrit['isp'], 1))))
    gecer('sec:uyg-sivi', r'$25000/(%s \times 9{.}80665) = %s$' % (
        ('%.1f' % sivi['isp_sea_level']).replace('.', '{.}'),
        ('%.2f' % sivi['total_mass_flow']).replace('.', '{.}')))
    gecer('sec:akis', r'$A_t = \dot m\,c^*/(C_D\,P_c)$')
    gecer('sec:ekb', r'$c^* = P_c\,C_D\,A_t/\dot m$')
    e = kati['thrust_curve']
    ate = 0.98 * 3.141592653589793 / 4 * (kati['throat_diameter'] / 1e3) ** 2
    i = min(range(len(e['time'])), key=lambda k: abs(e['time'][k] - 0.8))
    kn = [a / ate for a in e['burn_area']]
    r = e['mass_flow'][i] / (1850 * e['burn_area'][i])
    gecer('sec:uyg-kati', '$K_n$ %s, $r$ %s~mm/s and $c^*$ %s~m/s give $P_c$ '
          '%s~bar' % (en(kn[i], 1), en(r * 1e3, 2), en(kati['c_star'], 1),
                      en(e['pressure'][i], 1)),
          'from %s to its peak and falls to %s' % (en(kn[0], 0),
                                                   en(kn[-1], 0)))
    c = hibrit['structural_analysis']['chamber_analysis']
    gecer('sec:uyg-hibrit', r'= %s~\text{MPa}' % (
        '%.1f' % c['hoop_stress']).replace('.', '{.}'))


# ---------------------------------------------------------------- örnek sayıları

def test_hibrit_ornegin_sayilari(hibrit):
    h, b = hibrit, hibrit['of_shift']['blowdown']
    e = h['motor_geometry']['thrust_curve']
    p = h['port_history']['port_diameter']
    c = h['structural_analysis']['chamber_analysis']
    t = h['nozzle_material_analysis']['throat_thermal']
    gecer('sec:ilk15', '\\ui{Specific impulse} %s~s' % en(h['isp'], 1),
          '\\ui{Total mass flow} %s~kg/s' % en(h['mdot_total'], 3),
          'from 3000~N to %s~N' % en(e['thrust'][-1], 0),
          '\\ui{Throat} Ø%s~mm' % en(h['throat_diameter'] * 1e3, 2))
    gecer('sec:uyg-hibrit',
          'delivered $c^*$ %s~m/s, theoretical $c^*$ %s~m/s' % (
              en(h['c_star'], 1), en(h['c_star_theoretical'], 1)),
          'thrust coefficient %s' % en(h['cf'], 3),
          '& %s / %s~mm &' % (en(h['throat_diameter'] * 1e3, 1),
                              en(h['exit_diameter'] * 1e3, 1)),
          '& %s~mm, Ø%s~mm &' % (en(h['grain_length'] * 1e3, 1),
                                 en(h['chamber_diameter'] * 1e3, 1)),
          '& %s / %s~mm &' % (en(p[0] * 1e3, 1), en(p[-1] * 1e3, 1)),
          '%s, mean %s~mm/s' % (en(h['regression_rate'] * 1e3, 2),
                                en(h['regression_rate_avg'] * 1e3, 2)),
          '%s~N·s, %s~s' % (en(h['total_impulse'], 0), en(h['burn_time'], 2)),
          'from 6.00 to %s' % en(b['of_ratio'][-1], 2),
          'from %s to %s~kg/s' % (en(b['mdot_ox_kg_s'][0], 3),
                                  en(b['mdot_ox_kg_s'][-1], 3)),
          'hoop stress %s~MPa, allowable %s~MPa, safety factor %s' % (
              en(c['hoop_stress'], 1), en(c['allowable_stress'], 1),
              en(c['earned_safety_factor'], 2)),
          '& %s~K &' % en(t['throat_wall_temperature_K'], 0),
          '%s~m achieved' % en(h['l_star_achieved'], 2))


@pytest.mark.parametrize('degisen', [k for k, in TR.LD])
def test_hibrit_blok_tablosu(hesap, degisen):
    h = hesap('/calculate', **degisen)['motor']
    b, d = h['grain_length'] * 1e3, h['chamber_diameter'] * 1e3
    m = h['design_summary']['key_dimensions']['dry_mass_estimate_kg']
    gecer('sec:uyg-hibrit', '%s & %s & %s & %s & %s &' % (
        en(b, 1), en(d, 1), en(b / d, 2), en(m, 2), en(h['isp'], 1)))


def test_hibrit_katalog_cifti():
    a, n = TR.katalog_cifti()
    m = lambda v: ('%.3f' % v).replace('.', '{.}')               # noqa: E731
    gecer('sec:uyg-hibrit', r'($a = %s\times10^{-4}$, $n = %s$)' % (
        m(a), m(n)))


def test_hibrit_sivi_besleme_suresi(hesap):
    h = hesap('/calculate')['motor']
    f = h['oxidizer_feed_phases']
    # Toplam süre, sıvı besleme ve gaz kuyruğunun toplamıdır (karar K9).
    assert h['liquid_feed_time_s'] + h['gas_tail_time_s'] == pytest.approx(
        h['burn_time'], rel=1e-9)
    gecer('sec:ilk15',
          '\\ui{Liquid feed time} %s~s' % en(h['liquid_feed_time_s'], 2),
          'total %s s' % en(h['burn_time'], 2))
    gecer('sec:uyg-hibrit',
          'is the %s~s up to' % en(h['liquid_feed_time_s'], 2),
          'remaining %s~s' % en(h['gas_tail_time_s'], 2),
          'fallen to %s~mm' % en(f['pull_through_height_m'] * 1e3, 0),
          'with %s~kg of liquid' % en(f['liquid_left_kg'], 2))


def test_hibrit_karisim_orani_yedi(hesap):
    h = hesap('/calculate', of_ratio=7)['motor']
    t = h['nozzle_material_analysis']['throat_thermal']
    gecer('sec:uyg-hibrit', '& %s~s \\\\' % en(h['isp'], 1),
          '& %s~kg/s \\\\' % en(h['mdot_total'], 3),
          '& %s / %s~m/s \\\\' % (en(h['c_star_theoretical'], 0),
                                  en(h['c_star'], 0)),
          '& %s~mm \\\\' % en(h['grain_length'] * 1e3, 1),
          '& %s~K \\\\' % en(t['throat_wall_temperature_K'], 0))


def test_kati_ornegin_sayilari(hesap, kati):
    for y in (kati, hesap('/calculate_solid', chamber_pressure=50)):
        gecer('sec:uyg-kati',
              '%s / %s~s' % (en(y['isp_sea_level'], 1), en(y['isp_vacuum'], 1)),
              '%s / %s~N' % (en(y['average_thrust'], 0),
                             en(y['max_thrust'], 0)),
              '%s~s' % en(y['burn_time'], 2),
              '%s~kg' % en(y['propellant_mass'], 2),
              '%s~N·s' % en(y['total_impulse'], 0))


def test_hibrit_enjektoru(hibrit):
    n, cap, dp, v, cd = TR.enjektor_sayilari(hibrit)
    gecer('sec:uyg-hibrit',
          'Injector & %d holes, Ø%s~mm & \\ui{Injector}. Pressure drop '
          '%s~bar, injection velocity %s~m/s, discharge coefficient %s' % (
              n, en(cap, 2), en(dp, 1), en(v, 1), en(cd, 2)),
          'follows from the pressure drop: %s~m/s' % en(v, 1))


def test_bagimti_calkanti_sarkaci(hibrit, sivi):
    ox, ya = (TR.tank_calkantisi(sivi, t)
              for t in ('oxidizer_tank', 'fuel_tank'))
    gecer('sec:guverte', 'oxidizer tank: %s~kg LOX' % en(ox[0], 3),
          '$f_1$ %s~Hz, $m_1$ %s~kg, $L_1$ %s~m; fuel tank: %s~kg RP-1, '
          '$f_1$ %s~Hz, $m_1$ %s~kg' % (
              en(ox[1], 4), en(ox[2], 3), en(ox[3], 4), en(ya[0], 3),
              en(ya[1], 4), en(ya[2], 3)))
    h = hibrit['oxidizer_tank_slosh']['slosh']
    gecer('sec:analiz', 'Hybrid %s~Hz and %s~kg. Liquid LOX tank %s~Hz and '
          '%s~kg, fuel tank %s~Hz and %s~kg' % (
              en(h['f1_hz'], 2), en(h['slosh_mass_kg'], 2), en(ox[1], 2),
              en(ox[2], 1), en(ya[1], 2), en(ya[2], 1)))


def test_sivi_ornegin_sayilari(hesap, sivi):
    y = hesap('/calculate_liquid', mixture_ratio=2.1)
    m = sivi['thermal_protection']['station_march']
    gecer('sec:uyg-sivi',
          '%s~s at sea level, %s~s in vacuum' % (
              en(sivi['isp_sea_level'], 1), en(sivi['isp_vacuum'], 1)),
          'from %s to %s~s at sea level and from %s to %s~s in vacuum' % (
              en(sivi['isp_sea_level'], 1), en(y['isp_sea_level'], 1),
              en(sivi['isp_vacuum'], 1), en(y['isp_vacuum'], 1)),
          'coolant side of the wall %s~K, hot face of the liner %s~K' % (
              en(m['peak_coolant_side_wall_temperature_K'], 1),
              en(m['peak_wall_temperature_K'], 1)),
          'hot face of the liner rises from %s to %s~K' % (
              en(m['peak_wall_temperature_K'], 0),
              en(y['thermal_protection']['station_march'][
                  'peak_wall_temperature_K'], 0)))
    ret = hesap('/calculate_liquid', nozzle_expansion_ratio=61)
    o = re.search(r'at sea level is (\d+\.\d+)', ret['message'])
    vak = hesap('/calculate_liquid', nozzle_expansion_ratio=61,
                design_ambient_mode='vacuum')
    gecer('sec:sivi', 'separate at sea level is %s' % o.group(1),
          'the engine Isp is %s~s' % en(vak['isp_vacuum'], 1))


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


"""A24 — rapor dili: işlevli desenler, sözlük, sayı biçimi, damga ve düzen.

Ölçütler: docs/scofield/raw/OH/V310/rapor-dili/OLCUTLER.md
"""
import json
import os
import re
import shutil
import subprocess

import pytest

try:                                    # 3.11+: sre_parse adı taşındı
    from re import _parser as sre_parse
except ImportError:                     # pragma: no cover
    import sre_parse

from hrma.export import rapor_sozluk as rs

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(KOK, 'hrma', 'static', 'js')

# --- D3: işlev gövdeli desenler -------------------------------------------

_SAYI_DEGERI = ('12.5', '3.25', '0.75', '7', '41.8')


def _ornekle(agac, sayac):
    """Ayrıştırılmış regex'ten eşleşen bir örnek metin (tek dal)."""
    cikti = ''
    for islem, arg in agac:
        ad = str(islem)
        if ad == 'LITERAL':
            cikti += chr(arg)
        elif ad == 'NOT_LITERAL':
            cikti += 'x' if arg != ord('x') else 'y'
        elif ad == 'ANY':
            cikti += 'q'
        elif ad == 'IN':
            cikti += _kume(arg)
        elif ad in ('MAX_REPEAT', 'MIN_REPEAT', 'POSSESSIVE_REPEAT'):
            az, cok, ic = arg
            kok = [(str(i), a) for i, a in ic]
            if len(kok) == 1 and kok[0][0] in ('ANY', 'IN', 'NOT_LITERAL') \
                    and int(cok) > 1:
                sayac[0] += 1
                deger = _SAYI_DEGERI[sayac[0] % len(_SAYI_DEGERI)]
                if kok[0][0] == 'IN' and not all(
                        re.fullmatch(_kume_deseni(kok[0][1]), c)
                        for c in deger):
                    deger = _kume(kok[0][1]) * max(1, int(az))
                cikti += deger
            else:
                cikti += _ornekle(ic, sayac) * max(int(az), 0 if
                                                   int(az) == 0 else 1)
        elif ad == 'SUBPATTERN':
            ic_metin = _ornekle(arg[-1], sayac)
            sayac.append(ic_metin)
            cikti += ic_metin
        elif ad == 'GROUPREF':
            cikti += sayac[-1]
        elif ad == 'BRANCH':
            cikti += _ornekle(arg[1][0], sayac)
    return cikti


def _kume_deseni(ogeler):
    parca = ''
    olumsuz = ''
    for islem, arg in ogeler:
        ad = str(islem)
        if ad == 'NEGATE':
            olumsuz = '^'
        elif ad == 'LITERAL':
            parca += re.escape(chr(arg))
        elif ad == 'RANGE':
            parca += re.escape(chr(arg[0])) + '-' + re.escape(chr(arg[1]))
        elif ad == 'CATEGORY':
            parca += {'CATEGORY_DIGIT': r'\d', 'CATEGORY_NOT_DIGIT': r'\D',
                      'CATEGORY_SPACE': r'\s', 'CATEGORY_NOT_SPACE': r'\S',
                      'CATEGORY_WORD': r'\w',
                      'CATEGORY_NOT_WORD': r'\W'}[str(arg)]
    return '[' + olumsuz + parca + ']'


def _kume(ogeler):
    desen = _kume_deseni(ogeler)
    for aday in '1aA q."_-,;:()/%\'':
        if re.fullmatch(desen, aday):
            return aday
    for islem, arg in ogeler:
        if str(islem) == 'LITERAL':
            return chr(arg)
    raise AssertionError(desen)


def _desen_ornekleri():
    """(tablo, sıra, işlevli mi, örnek metin) — her desen için bir metin."""
    d = rs.ekran_desenleri()
    ornek = []
    for tablo in ('MSG_PATTERNS', 'PATTERNS', 'KUYRUK_DESENLERI'):
        for n, (derli, karsilik, _g, _k) in enumerate(d[tablo]):
            metin = _ornekle(sre_parse.parse(derli.pattern, derli.flags
                                             & ~re.U), [n])
            ornek.append((tablo, n, not isinstance(karsilik, str), metin))
    return ornek


def _node_cevir(metinler):
    """Ekranın GERÇEK kodu: i18n yığını node'da, ``I18N.serverText``."""
    dosyalar = [os.path.join(JS, ad) for ad in rs.RAPOR_SOZLUK_PARCALARI
                if ad != rs.RAPOR_SOZLUK_DOSYASI]
    betik = r'''
const fs = require('fs'), vm = require('vm');
const { dosyalar, metinler } = __VERI__;
const w = { localStorage: { getItem: () => 'tr', setItem() {} },
  navigator: { language: 'tr' }, setTimeout, setInterval, clearInterval,
  location: { search: '', href: 'http://x/' }, addEventListener() {} };
w.window = w; w.self = w;
w.document = { readyState: 'loading', addEventListener() {}, documentElement:
  { lang: 'tr', setAttribute() {}, getAttribute: () => null },
  querySelectorAll: () => [], querySelector: () => null,
  getElementById: () => null, dispatchEvent() {}, createElement: () => ({}) };
vm.createContext(w);
for (const d of dosyalar) vm.runInContext(fs.readFileSync(d, 'utf8'), w);
w.I18N.lang = 'tr';
process.stdout.write(JSON.stringify(metinler.map(
  m => w.I18N.serverText(m))), () => process.exit(0));
'''
    # Betik stdin'den verilir (tests/test_node_cagri_sozlesmesi.py); veri
    # betiğin içine JSON olarak gömülür (json.dumps ASCII kaçışlıdır).
    betik = betik.replace('__VERI__', json.dumps(
        {'dosyalar': dosyalar, 'metinler': metinler}))
    r = subprocess.run(['node'], input=betik, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def _ekran_merdiveni(metin):
    """``sunucuCevir``ın Python karşılığı (rapor sözlüğüne düşmeden)."""
    metin = rs.normalize(metin)
    d = rs.ekran_desenleri()
    tam = rs.sozluk('tr').get(metin)
    if tam is not None:
        return tam
    for tablo in ('MSG_PATTERNS', 'PATTERNS'):
        c = rs._desen_uygula(metin, d[tablo], 'tr')
        if c is not None and c != metin:
            return c
    return metin


def test_atlanan_desen_yok():
    d = rs.ekran_desenleri()
    assert {k: v for k, v in d['islevli'].items() if v} == {}
    islevli = sum(not isinstance(k[1], str) for t in
                  ('MSG_PATTERNS', 'PATTERNS', 'KUYRUK_DESENLERI')
                  for k in d[t])
    assert islevli >= 60        # 3.0.7'de rapor bunların hepsini atlıyordu


@pytest.mark.skipif(shutil.which('node') is None, reason='node yok')
def test_desenler_ekranla_ayni_metni_verir():
    ornek = [o for o in _desen_ornekleri() if o[0] != 'KUYRUK_DESENLERI']
    ekran = _node_cevir([o[3] for o in ornek])
    fark = [(o[0], o[1], o[3], e, p) for o, e in zip(ornek, ekran)
            for p in [_ekran_merdiveni(o[3])]
            # Ekran iç parçayı sözlükte bulamayınca cümleyi İngilizce bırakır;
            # raporun iç çevirisi daha geniştir (sayıyı da tanır).
            if p != e and e != rs.normalize(o[3])]
    assert not fark, '%d / %d\n%s' % (len(fark), len(ornek), '\n'.join(
        '%s[%d]\n  EN %s\n  JS %s\n  PY %s' % f for f in fark[:12]))


# --- D1/D2/D4/B3: belgenin kendisi ------------------------------------------

def _pdf_metni(veri):
    import io
    from pypdf import PdfReader
    return [s.extract_text() for s in PdfReader(io.BytesIO(veri)).pages]


def _ornek_motor(status='ok'):
    md = {'motor_name': 'DENEME_1', 'motor_type': 'solid',
          'chamber_pressure': 40.0, 'thrust': 1498.25, 'burn_time': 2.28,
          'propellant_type': 'KNSB - Potassium Nitrate/Sorbitol 65/35'}
    ar = {'design_summary': {'status': 'ok', 'numerical_validity': {
        'convergence_achieved': status == 'ok'}},
          'performance': {'thrust': 1498.25, 'burn_time': 2.28,
                          'specific_impulse': 125.31,
                          'chamber_pressure': 40.0}}
    return md, ar


def _belge(dil, status='ok', grafikler=()):
    from hrma.export.pdf_generator import PDFReportGenerator
    md, ar = _ornek_motor(status)
    with rs.cevrilmeyen_kaydi() as kayit:
        veri = PDFReportGenerator(lang=dil).generate_motor_analysis_report(
            md, ar, list(grafikler), 'complete')
    return _pdf_metni(veri), kayit


def test_damga_ilk_sayfada_iki_dilde_ve_iki_durumda():
    for dil, gecerli, gecersiz in (
            ('en', 'Result validity: OK', 'Result validity: NOT CONVERGED'),
            ('tr', 'Sonucun geçerliliği: geçerli',
             'Sonucun geçerliliği: yakınsamadı')):
        assert gecerli in _belge(dil)[0][0]
        ilk = _belge(dil, 'kotu')[0][0]
        assert gecersiz in ilk and gecerli not in ilk


def test_damga_grafik_altinda():
    from hrma.export.pdf_generator import PDFReportGenerator
    grafik = json.dumps({'data': [{'type': 'bar', 'x': ['Peak', 'Average'],
                                   'y': [1.5, 1.0]}],
                         'layout': {'title': {'text': 'Thrust vs Time'}}})
    sayfalar, _ = _belge('tr', 'kotu', [grafik])
    grafikli = [s for s in sayfalar if 'Analiz Grafikleri' in s]
    assert grafikli and 'Sonucun geçerliliği: yakınsamadı' in grafikli[0]
    # Tek grafik belgesi motor sonucunu taşımıyorsa bunu söyler.
    g = PDFReportGenerator(lang='tr')
    tek = ''.join(_pdf_metni(g.generate_chart_only_report(
        g.export_plotly_chart_to_image(grafik), 'İtki', 'X')))
    duz = ' '.join(tek.split())
    assert 'Sonucun geçerliliği: değerlendirilmedi' in duz
    assert '(grafik, motor sonucu olmadan dışa aktarıldı.)' in duz
    assert 'the chart was exported' not in duz


def test_belgede_cevrilmeyen_cumle_ve_yanlis_ondalik_yok():
    sayfalar, kayit = _belge('tr')
    assert kayit == []
    metin = '\n'.join(sayfalar)
    assert '1498,2' in metin and '1498.2' not in metin
    ingilizce = '\n'.join(_belge('en')[0])
    assert '1498.2' in ingilizce
    assert not re.search('[çğışöüÇĞİŞÖÜ]', ingilizce)


def test_cevrilmeyen_cumle_kayda_girer():
    """Ters sınama: sözlükte olmayan cümle sessizce geçmez."""
    yabanci = 'This brand new solver sentence has no counterpart yet.'
    with rs.dil_baglami('tr'), rs.cevrilmeyen_kaydi() as kayit:
        assert rs.cevir(yabanci) == yabanci
        rs.cevir('Çözücü uyarısı: %s Bilinen parça.' % yabanci)
    assert len(kayit) == 2


def test_cok_cumleli_metinde_yarim_desen_uygulanmaz():
    en = ('The tie-down must react the thrust with the structural safety '
          'factor. If the motor breaks free of its restraint it becomes a '
          'projectile: burnout speed is total impulse divided by mean flight '
          'mass.')
    tr = rs.cevir(en, 'tr')
    assert tr.startswith('Bağlama düzeni') and 'mermi gibi' in tr
    assert 'propellant_type' not in rs.cevir(
        "propellant_type 'KNSB - Potassium Nitrate/Sorbitol 65/35' resolves "
        "in HRMA's central solid propellant catalog to the record 'knsb' of "
        "the 'sugar' family, which has no primary-sourced TNT equivalent in "
        "HRMA, so the explosive verdict was not evaluated. The motor_type "
        "'solid' fallback class is NOT applied: it would publish a composite "
        "propellant's numbers for this propellant. No TNT equivalent, blast "
        "distance, fragment throw range or evacuation distance is "
        "published.", 'tr')


def test_grafik_kategorileri_belge_dilinde_ve_yazilar_okunur():
    from hrma.export import pdf_generator as pg
    figur = {'data': [{'type': 'bar', 'x': ['Peak', 'Tank<br>Outlet'],
                       'y': [1, 2]}], 'layout': {'font': {'size': 11}}}
    with rs.dil_baglami('tr'):
        cev = pg.PDFReportGenerator._chart_texts_in_report_language(figur)
    assert cev['data'][0]['x'][0] in ('Tepe', 'En yüksek')
    assert cev['data'][0]['x'][1].replace('<br>', ' ') == 'Tank çıkışı'
    assert figur['data'][0]['x'][0] == 'Peak'        # girdi değişmez
    f = pg.PDFReportGenerator._apply_print_theme(pg.go.Figure(figur))
    punto = f.layout.font.size * pg.CHART_MAX_WIDTH_INCH * 72 \
        / pg.CHART_EXPORT_WIDTH_PX
    assert punto >= 5.5

"""Türkçe istekte İngilizce kalmaması: teknik çizim, Excel kitabı, ortak tablo.

Ölçütler: ``docs/scofield/raw/OH/V310/turkce-kalinti/OLCUT.md`` (sonuç
görülmeden yazıldı). Motorlar örnek projelerin gerçek hesaplarıdır.
"""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from hrma.constants import MOTOR_TYPES
from hrma.export import drawing_generator as dg
from hrma.export import rapor_sozluk as rs
from tests.test_example_projects import (
    ENDPOINTS, HEADERS, calculate_payload, load_example_doc)

KOK = Path(__file__).resolve().parents[1]
JS = KOK / 'hrma' / 'static' / 'js'
EXCEL = KOK / 'hrma' / 'static' / 'ui' / 'js' / 'aktarim' / 'excel.js'
MOTORLAR = MOTOR_TYPES
#: Türkçe metinde geçmeyen İngilizce sözcükler ("not", "at", "on" Türkçede de
#: vardır, burada yoktur).
INGILIZCE = re.compile(
    r"(?<![\w.'])(the|of|and|is|for|with|from|by|this|are|was|were|that|which"
    r"|wall|chamber|throat|exit|thickness|nozzle|injector|drawn|angle|deg"
    r"|diameter|length|pressure|safety|source|sheet|scale|date|mass|value"
    r"|parameter|published|supplied|input|channels?|jacket|section|plate"
    r"|orifices?|holes?|grain|conv|div|calculated|placement|typical|standard"
    r"|warnings?|warning|flow|thrust|burn|time|ratio|basis|property"
    r"|performance|geometry|velocity|area)(?![\w'])", re.I)


@pytest.fixture(scope='module')
def yanitlar(tmp_path_factory):
    os.environ.setdefault('HRMA_PROJECTS_DIR',
                          str(tmp_path_factory.mktemp('projeler')))
    os.environ.setdefault('BROWSER', 'echo')
    from hrma.app import app
    istemci, out = app.test_client(), {}
    for tip in MOTORLAR:
        r = istemci.post(ENDPOINTS[tip], headers=HEADERS,
                         json=calculate_payload(
                             tip, load_example_doc(tip)['inputs']['fields']))
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        out[tip] = r.get_json()
    return out


@pytest.fixture(scope='module')
def govdeler(yanitlar):
    """Çizimin gövdesi: hibritte motor kaydı, ötekilerde yanıtın kendisi."""
    return {t: dict(y['motor'], injector=y.get('injector'))
            if t == 'hybrid' else dict(y) for t, y in yanitlar.items()}


def _yapraklar(md, dil):
    with rs.dil_baglami(dil):
        y, plan, m, d = dg.drawing_sheets(md)
        y = y + dg._schedule_sheets(dg._schedule_rows(m, d, plan))
        for i, s in enumerate(y, 1):
            dg._title_block(s, 'MOTOR', i, len(y), '2026-12-23', plan)
    return y


def _yazilar(yapraklar):
    for s in yapraklar:
        for it in s.items:
            if it[0] == 'text':
                yield it[3]
            elif it[0] == 'dim':
                yield it[8]


#: Özgün adıyla yazılan yayınlar.
YAYINLAR = ('Atomization and Sprays', 'Solid Rocket Motor Igniters')


def _ayirma(metin):
    """Kod adı, alan yolu, formül ve yayın adı cümle sayılmaz."""
    for ad in YAYINLAR:
        metin = metin.replace(ad, ' ')
    return re.sub(r'\([A-Z_]{6,}\)|\w+_\w+|"[^"]*"', ' ', metin)


# -- teknik çizim ------------------------------------------------------------
@pytest.mark.parametrize('tip', MOTORLAR)
def test_turkce_cizimde_ingilizce_satir_yok(govdeler, tip):
    from hrma.export.cad_visualization import _chamber_material
    with rs.cevrilmeyen_kaydi() as kalan:
        yapraklar = _yapraklar(govdeler[tip], 'tr')
    kotu = [m for m in _yazilar(yapraklar) if INGILIZCE.search(_ayirma(m))]
    assert not kotu, kotu
    # Sözlükte karşılığı olmayan yalnız malzeme anahtarıdır ("ss_304").
    assert all(re.fullmatch(r'[a-z0-9_]+', k) for k in kalan), kalan
    assert _chamber_material(govdeler[tip])[1]


@pytest.mark.parametrize('tip', MOTORLAR)
def test_iki_dilde_ayni_olculer_ve_temiz_yerlesim(govdeler, tip):
    tr, en = (_yapraklar(govdeler[tip], d) for d in ('tr', 'en'))
    olcu = [[it[8] for s in y for it in s.items if it[0] == 'dim']
            for y in (tr, en)]
    assert olcu[1] and [m.replace(',', '.') for m in olcu[0]] == olcu[1]
    for s in tr:
        assert s.overlaps() == [], s.title


@pytest.mark.parametrize('tip', MOTORLAR)
def test_dilsiz_cagri_ingilizce_istekle_bayt_ayni(govdeler, tip, tmp_path,
                                                  monkeypatch):
    from reportlab import rl_config
    monkeypatch.setattr(rl_config, 'invariant', 1)
    cikti = {}
    for ad, ek in (('yok', {}), ('en', {'lang': 'en'}), ('tr', {'lang': 'tr'})):
        with open(dg.generate_drawing_pdf(
                govdeler[tip], str(tmp_path / f'{ad}.pdf'), **ek), 'rb') as f:
            cikti[ad] = f.read()
    assert cikti['yok'] == cikti['en'] != cikti['tr']


def test_iki_dilli_yaprak_yazilari_durur(govdeler):
    """Dilsiz çağrının yazıları bu kulvardan önceki gibi iki dildedir."""
    yazi = list(_yazilar(_yapraklar(govdeler['liquid'], 'en')))
    for m in ('Parça / Part', 'Ölçek / Scale', 'preliminary design drawing',
              'KESİT C-C: ODA / SECTION C-C: CHAMBER', 'Değer / Value',
              'genel tolerans belirtilmedi / no general tolerance given'):
        assert m in yazi


def test_desteklenmeyen_dil_adli_hata(govdeler, tmp_path):
    for uret in (dg.generate_drawing_pdf, dg.generate_dxf):
        with pytest.raises(ValueError, match='desteklenmeyen'):
            uret(govdeler['solid'], str(tmp_path / 'x'), lang='de')


def _butun_tablo_degerleri():
    """Tablo değerini kuran işlevlerin bütün kolları (motor koşmadan)."""
    from hrma.export import cad_visualization as cv
    for olcum in (True, False, None):
        for hedef in (None, 2.5):
            yield cv._wall_sf_basis_text({'safety_factor_is_measured': olcum,
                                          'safety_factor_target': hedef})
    for kaynak in ('motor_geometry', 'declared:m', 'declared:mm', 'si', 'mm',
                   'missing'):
        yield dg._unit_note({'chamber_diameter': kaynak,
                             'throat_diameter': 'declared:m'})
    yield dg._unit_note({})
    for k in (None, 'user_input', 'conical_default_30_15'):
        md = {'nozzle_angles': {'angles_source': k}}
        yield dg._nozzle_angle_source(md)
        yield 'conical; conv 30.0 deg, div n/a ' + dg._nozzle_angle_source_tag(
            md)
    for tip in ('conical', 'bell_80'):
        yield ('same as the divergence half angle - '
               + dg._nozzle_div_angle_meaning(tip))
    yield dg._nozzle_wall_note({}, {'parts': []})
    for geo in ({}, {'wall_thickness': 0.004},
                {'wall_thickness': 0.004, 'wall_safety_factor': 4.0,
                 'wall_thickness_basis': 'structural_throat_rule'}):
        for bogaz in ({}, {'throat_diameter': 0.03}):
            yield ('4.00 mm, drawn in this drawing and in the STEP and STL '
                   'files [' + cv._nozzle_wall_design(
                       {'nozzle_geometry': geo, **bogaz})['source'] + ']')
    for on in ({}, {'pre_chamber_length': 0.05},
               {'pre_chamber_length': 0.05, 'post_chamber_length': 0.05}):
        yield cv.grain_axial_layout_mm(
            {'length_units': 'm', **on}, 300.0, 200.0)['note']
    from hrma.export.motor_geometry import GRAIN_NOT_IN_RESULT
    yield GRAIN_NOT_IN_RESULT
    yield cv.NOT_AVAILABLE_SPEC
    yield dg.NOT_RESOLVED
    yield '0.80  ** BELOW 1.0 - THE DRAWN WALL FAILS **  (NOT a verification)'
    yield dg.AXIS_CONVENTION_ROW


def test_tablonun_her_degerinin_turkcesi_var():
    """Kaynak cümle değişirse karşılığı kopar ve bu test kırmızı olur."""
    kotu = []
    with rs.cevrilmeyen_kaydi() as kalan:
        for en in _butun_tablo_degerleri():
            tr = dg.schedule_value_tr(en)
            if INGILIZCE.search(_ayirma(tr)) or re.search(r'\{\w+\}', tr):
                kotu.append((en, tr))
    assert not kotu and not kalan, (kotu, kalan)


def test_tablo_sablonlarinin_parcalari_eslesir():
    yer = re.compile(r'\{\w+\}')
    for en, tr in dg.SCHEDULE_VALUE_TR:
        assert set(yer.findall(tr)) == set(yer.findall(en)), en


# -- Excel kitabı ------------------------------------------------------------
_BETIK = r'''
import fs from 'fs'; import vm from 'vm'; import { pathToFileURL } from 'url';
const V = __VERI__, g = globalThis, dil = V.dil;
const el = () => ({ dataset: {}, style: {}, classList: { add() {}, remove() {} },
  setAttribute() {}, append() {}, addEventListener() {}, querySelectorAll: () => [],
  querySelector: () => null, getAttribute: () => null });
g.window = g; g.self = g; g.localStorage = { getItem: () => dil, setItem() {} };
Object.defineProperty(g, 'navigator', { value: { language: dil }, configurable: true });
g.location = { search: '', href: 'http://x/', pathname: '/' }; g.addEventListener = () => {};
g.matchMedia = () => ({ matches: false, addEventListener() {} });
g.ResizeObserver = g.MutationObserver = class { observe() {} disconnect() {} };
g.document = { readyState: 'loading', addEventListener() {}, documentElement: el(),
  body: el(), head: el(), querySelectorAll: () => [], querySelector: () => null,
  getElementById: () => null, dispatchEvent() {}, createElement: el, cookie: '' };
for (const p of V.parcalar) vm.runInThisContext(fs.readFileSync(p, 'utf8'), { filename: p });
g.I18N.lang = dil;
const { sayfalar } = await import(pathToFileURL(V.excel));
const o = {}; for (const [tur, yol] of Object.entries(V.yanit))
  o[tur] = sayfalar(tur, JSON.parse(fs.readFileSync(yol, 'utf8')));
process.stdout.write(JSON.stringify(o), () => process.exit(0));
'''


@pytest.fixture(scope='module')
def kitaplar(yanitlar, tmp_path_factory):
    d = tmp_path_factory.mktemp('excel')
    yol = {}
    for tur, tip in zip(('hibrit', 'kati', 'sivi'), MOTORLAR):
        yol[tur] = str(d / (tur + '.json'))
        Path(yol[tur]).write_text(json.dumps(yanitlar[tip]), 'utf-8')
    out = {}
    for dil in ('en', 'tr'):
        veri = {'dil': dil, 'excel': str(EXCEL), 'yanit': yol,
                'parcalar': [str(JS / a) for a in rs.RAPOR_SOZLUK_PARCALARI
                             if a not in (rs.RAPOR_SOZLUK_DOSYASI,
                                          'i18n_launch_site.js')]}
        r = subprocess.run(['node', '--input-type=module'],
                           input=_BETIK.replace('__VERI__', json.dumps(veri)),
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-2000:]
        out[dil] = json.loads(r.stdout)
    return out


def test_turkce_kitapta_ingilizce_yok(kitaplar):
    kotu = [(tur, s['name'], h) for tur, k in kitaplar['tr'].items()
            for s in k for satir in [[s['name']], s['headers']] + s['rows']
            for h in satir if isinstance(h, str)
            and not h.startswith('Example ')            # projenin kendi adı
            and INGILIZCE.search(_ayirma(h))]
    assert not kotu, kotu


def test_iki_dilde_ayni_satirlar_ve_sayilar(kitaplar):
    def sayi(h):
        return h if not isinstance(h, str) else (
            float(h.replace(',', '.'))
            if re.fullmatch(r'-?\d+([.,]\d+)?', h) else None)
    for tur, en in kitaplar['en'].items():
        tr = kitaplar['tr'][tur]
        assert [len(s['rows']) for s in tr] == [len(s['rows']) for s in en]
        assert [s['name'] for s in tr] != [s['name'] for s in en]
        for a, b in zip(en, tr):
            assert len(a['headers']) == len(b['headers'])
            for x, y in zip(a['rows'], b['rows']):
                assert [sayi(h) for h in x] == [sayi(h) for h in y]


def test_ingilizce_kitabin_etiketleri_degismedi(kitaplar):
    """İngilizce kitap eski sayfanınkidir (bayt eşitliği: ui/aktarim)."""
    k = kitaplar['en']['hibrit']
    assert [s['name'] for s in k] == ['Performance', 'Geometry', 'Injector',
                                      'Port history']
    assert [r[0] for r in k[0]['rows']][:5] == [
        'Motor name', 'Thrust (N)', 'Burn time (s)', 'Total impulse (N.s)',
        'Isp (design point, at design-altitude ambient) (s)']
    assert k[2]['rows'][0][0] == '(source block)'
    for ad, deger in k[2]['rows'][1:]:
        assert '_' not in ad and re.fullmatch(r'[\x20-\x7e]+', ad)


# -- ortak tablo -------------------------------------------------------------
def test_ortak_tablonun_yer_tutuculari_eslesir():
    yer = re.compile(r'\{\w+\}')
    tablo = rs.sunucu_metinleri('tr')
    assert len(tablo) > 400
    for en, tr in tablo.items():
        assert set(yer.findall(tr)) == set(yer.findall(en)), en[:80]


def test_excel_adlari_belge_cumlesine_karismaz():
    """'type', 'gas' gibi tek sözcükler ters aramaya girmez."""
    en = rs.sozluk('en')
    xls = {rs.normalize(v) for k, v in en.items()
           if k.startswith(rs.EXCEL_ONEKI)}
    baska = {rs.normalize(v) for k, v in en.items()
             if not k.startswith(rs.EXCEL_ONEKI)}
    ters = rs.ters_sozluk('tr')
    assert xls - baska and not [
        m for m in (xls - baska) if m in ters
        and m not in rs.sunucu_metinleri('tr')]

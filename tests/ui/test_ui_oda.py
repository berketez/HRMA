"""Oda içi akış kartı gerçek tarayıcıda ve gerçek koşuyla.

Ölçütler: docs/scofield/raw/OH/V310/bagla-oda/KABUL.md (K4, K5, K7–K10, K12).
Sonuç, ekrandaki düğmeyle başlatılan gerçek işten gelir; yerel çekirdek ya da
RocketCEA yoksa sınama atlanır (kayıtlı ya da uydurma sonuç kullanılmaz).
"""
import copy
import json
import re
import time
from pathlib import Path

import numpy as np
import pytest

from tests.ui.test_ui_analiz_ekran import SABIR_S, YERLESIM, _hazir
from tests.ui.test_ui_yanma import motorlar                    # noqa: F401

KOK = Path(__file__).resolve().parents[2]
JS = KOK / 'hrma/static/ui/js/analiz/oda.js'
SOZLUK = KOK / 'hrma/static/ui/i18n/i18n_ui_oda.js'
UC = '/api/chamber-flow-jobs'
METIN = "document.querySelector('.pano').innerText"
DURUM = "HRMAAnaliz.durum('oda')"


def _ac(tarayici, motor, w=1440, h=900, dil='tr'):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: s.hatalar.append(m.text)
         if m.type == 'error' else None)
    s.goto(taban + '/yeni/analiz#oda')
    _hazir(s)
    s.evaluate('k => { window.__k = k; HRMAAnaliz.motorKoy(k); }', motor)
    return s


def _koy(s, y):
    s.evaluate("""y => { y.motor = window.__k; HRMAAnaliz.yanitKoy('oda', y); }""", y)
    s.wait_for_timeout(250)


@pytest.fixture(scope='module')
def sonuclar(tarayici, motorlar):                              # noqa: F811
    """{tür: (yanıt gövdesi, koşarken okunan satırlar, bitince ekran metni)}"""
    from hrma.cfd_native import available, reason
    if not available('cfd'):
        pytest.skip(f'yerel çekirdek yok: {reason("cfd")}')
    pytest.importorskip('rocketcea')
    cikti = {}
    for tur in ('liquid', 'hybrid'):
        s = _ac(tarayici, motorlar[tur])
        govde = []
        s.on('response', lambda r: govde.append(r.json())
             if r.url.endswith('/result') else None)
        s.click('[data-kos]')
        satir, son = set(), time.monotonic() + SABIR_S
        while s.evaluate(DURUM + ".hal") == 'kosuyor':
            assert time.monotonic() < son
            d = s.locator('.an-dur')
            if d.count():
                satir.add(d.inner_text())
                assert d.locator('progress').is_hidden()      # toplam bilinmez
            s.wait_for_timeout(200)
        assert s.evaluate(DURUM + ".hal") == 'tamam', s.evaluate(DURUM + ".neden")
        assert s.hatalar == []
        cikti[tur] = govde[-1], satir, s.evaluate(METIN)
        s.context.close()
    return cikti


@pytest.fixture(params=['liquid', 'hybrid'])
def sayfa(request, tarayici, motorlar, sonuclar):              # noqa: F811
    tur = request.param
    s = _ac(tarayici, motorlar[tur])
    y = copy.deepcopy(sonuclar[tur][0])
    _koy(s, y)
    yield s, y, tur
    assert s.hatalar == []
    s.context.close()


tr = lambda v, d=0: (f'{v:.{d}f}'.replace('.', ',')             # noqa: E731
                     .replace('-', '−'))
yuz = lambda v, d=1: '%' + tr(100 * v, d)                       # noqa: E731


# ------------------------------------------------------------ K6: gerçek sayaç
def test_kosarken_cozucunun_kendi_adimi_yazar(sonuclar):
    for tur, (y, satir, _) in sonuclar.items():
        n = {int(m) for m in re.findall(r'(\d+)\. çözücü adımı', ' '.join(satir))}
        assert n and max(n) <= y['convergence']['iterations'], tur
        assert '%' not in ''.join(satir), tur


# ------------------------------------------------ K4, K8: ekrandaki sayı = yanıt
def test_ekrandaki_sayilar_yanitin_aynisi(sayfa):
    s, y, tur = sayfa
    o, c = y['summary'], y['mixing_cases']
    d = [e.inner_text().replace('\n', ' ') for e in s.locator('.dortlu .dg').all()]
    assert d[0] == tr(o['face_gas_temperature_k']) + ' K'
    assert d[1] == yuz(o['recirculation_volume_share'])
    assert d[2] == tr(o['face_pressure_bar'], 1) + ' bar'
    assert d[3] == str(y['convergence']['iterations'])
    alt = s.locator('.dortlu').inner_text()
    assert tr(o['face_gas_temperature_max_k']) + ' K' in alt
    assert yuz(o['face_open_area_share'], 0) in alt
    assert tr(o['design_pressure_bar'], 1) + ' bar' in alt
    t = [[h.inner_text() for h in r.locator('td').all()]
         for r in s.locator('[data-uc] tbody tr').all()]
    uc = [c['separate']] + ([c['element']] if 'element' in c else [])
    assert t[0][1:] == [yuz(q['throat_mixing_efficiency']) for q in uc]
    assert t[2][1:] == [yuz(q['mixing_c_star_efficiency']) for q in uc]
    r = [[h.inner_text() for h in q.locator('td').all()] for q in s.locator(
        '.an-kiy:not([data-uc])').first.locator('table').first.locator(
        'tbody tr').all()]
    b = sorted(y['rings'], key=lambda q: q['r_mm'])
    ad = {'fuel': 'yakıt', 'oxidizer': 'oksitleyici'}
    assert r == [[ad[q['stream']], tr(q['r_mm'], 1), str(q['orifices']),
                  tr(q['mdot_kg_s'], 3), tr(q['v_axial_m_s'], 1)] for q in b]


def test_iki_uc_yan_yana_tek_sayi_degil(tarayici, motorlar,    # noqa: F811
                                        sonuclar):
    y, _, metin = sonuclar['liquid']
    a, b = (y['mixing_cases'][k]['throat_mixing_efficiency']
            for k in ('separate', 'element'))
    assert b - a > .3                           # iki uç gerçekten uzak
    bas = metin.split('\n')[0]
    assert yuz(a, 0) in bas and yuz(b, 0) in bas
    assert 'Çiftler kendi içinde karışmazsa' in metin
    assert 'Motorun kendi eleman verimiyle, ' + yuz(
        y['mixing_cases']['element']['element_mixing']) in metin
    s = _ac(tarayici, motorlar['liquid'])
    _koy(s, copy.deepcopy(y))
    assert s.locator('[data-an=oda] em').inner_text() == (
        f'%{100 * a:.0f}–{100 * b:.0f}')
    s.context.close()
    metin = sonuclar['hybrid'][2]
    assert 'ikinci uç yoktur' in metin
    assert 'Motor sonucunun kullandığı c* verimi' in metin
    assert yuz(motorlar['hybrid']['sonuc']['motor']['eta_c_star']) in metin


# --------------------------------------------------------- K9: ısı yok, yön var
def test_duvar_isisi_yok_basincin_yonu_var(sayfa):
    s, y, _ = sayfa
    m, v = s.evaluate(METIN), y['validation']
    assert not re.search(r'[MkK]?W/m²', m)
    assert 'Duvar ısısı' in m and tr(v['wall_heat_ratio'], 1) + ' katını' in m
    olc = v['end_pressure_measured_bar']
    assert yuz(v['end_pressure_bar'] / olc - 1) + ' yüksek çıktı' in m
    assert yuz(1 - v['end_pressure_mixing_limited_bar'] / olc) + ' düşük çıktı' in m
    k = motor = s.evaluate('window.__k.sonuc')
    motor = k.get('motor') or k
    assert tr(motor['c_star']) + ' m/s' in m       # farkın nedeni: iki c*
    assert tr(y['notes']['flow_c_star_m_s']) + ' m/s' in m
    assert s.locator('.ya-etk').inner_text() == 'Yön gösterici'


# ------------------------------------------------------- K7, K10: sonuç değilse
def test_yakinsamayan_kosu_sonuc_gibi_gosterilmez(sayfa):
    s, y, _ = sayfa
    o, c = y['summary'], y['mixing_cases']['separate']
    y.update(status='not_converged', summary=None, mixing_cases=None,
             stations=None)
    y['field']['converged'] = False
    y['convergence']['criteria'][3].update(value=4.1e-6, met=False)
    _koy(s, y)
    assert s.locator('.ya-ortu').inner_text() == (
        'Yakınsamadı: bu alan sonuç değildir')
    assert s.locator('.od-akim, .od-geri, [data-uc]').count() == 0
    assert s.locator('.dortlu .yok').count() == 3
    m = s.evaluate(METIN)
    assert 'Sınır dışında: Giren ve çıkan yakıt' in m.split('\n')[0]
    for v in (yuz(c['throat_mixing_efficiency']), tr(o['face_pressure_bar'], 1)
              + ' bar', yuz(c['mixing_c_star_efficiency'])):
        assert v not in m, v
    assert s.locator('[data-an=oda] em').inner_text() == '!'
    y['convergence']['stopped_by_time'] = True
    _koy(s, y)
    assert 'süre bütçesinde yakınsamadı' in s.evaluate(METIN)


def test_baska_motorun_sonucu_cizilmez(sayfa):
    s, y, _ = sayfa
    y['source_identity'] = dict(y['source_identity'], result_id='f' * 64)
    _koy(s, y)
    assert s.locator('.an-gov canvas').count() == 0
    assert s.locator('.an-gov table').count() == 0
    assert 'başka bir motor' in s.evaluate(METIN)


def test_kati_ve_cok_portlu_motor_nedenini_yazar(tarayici, motorlar):  # noqa: F811
    s = _ac(tarayici, motorlar['solid'])
    assert s.locator('[data-kos]').count() == 0
    assert 'Katı motorda enjektör yoktur' in s.locator('.an-neden').inner_text()
    m = copy.deepcopy(motorlar['hybrid'])
    m['sonuc']['motor']['port_count'] = 4
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', m)
    assert 'birden çok port' in s.locator('.an-neden').inner_text()
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('dil,parca', [('tr', 'Başka bir oda akışı koşusu'),
                                       ('en', 'Another chamber flow run')])
def test_ret_metni_dilde(tarayici, motorlar, dil, parca):       # noqa: F811
    s = _ac(tarayici, motorlar['liquid'], dil=dil)
    s.route('**' + UC, lambda r: r.fulfill(
        status=503, content_type='application/json',
        body='{"status":"error","error":"chamber_jobs_busy"}'))
    s.click('[data-kos]')
    s.wait_for_function(DURUM + ".hal === 'hata'", timeout=9000)
    assert parca in s.evaluate(METIN)
    s.context.close()


# ------------------------------------------------------------------ K5: durdur
def test_durdur_sureci_iki_saniyede_bitirir(tarayici, motorlar,  # noqa: F811
                                            sonuclar):
    from hrma import api_oda
    s = _ac(tarayici, motorlar['hybrid'])
    s.click('[data-kos]')
    s.wait_for_function("(document.querySelector('.an-dur') || {}).innerText"
                        "?.includes('çözücü adımı')", timeout=SABIR_S * 1000)
    is_ = max(api_oda._jobs.values(), key=lambda j: j.created)
    assert is_.process.state == 'running'
    t = time.monotonic()
    s.click('[data-dur]')
    is_.process.wait(5.0)
    assert time.monotonic() - t <= 2.0 and is_.process.state == 'cancelled'
    s.wait_for_function(DURUM + ".hal === 'bos'", timeout=9000)
    assert s.locator('.an-gov canvas').count() == 0
    assert s.hatalar == []
    s.context.close()


# ---------------------------------------------------------------- K4: çizim
def _cubuk(s):
    r = s.locator('.an-cub i').evaluate('e => e.style.background')
    l = re.findall(r'rgb\((\d+), (\d+), (\d+)\) ([\d.]+)%', r)
    return np.array(l, float)[:, 3] / 100, np.array(l, float)[:, :3]


@pytest.mark.parametrize('ad,alan', [
    ('of', 'of_ratio'), ('denge', 'temperature_eq_k'),
    ('akis', 'temperature_flow_k'), ('hiz', 'velocity_m_s')])
def test_boyanan_renk_cubukla_ve_yanitla_ayni(sayfa, ad, alan):
    s, y, _ = sayfa
    s.click(f'.an-ust [data-k={ad}]')
    s.wait_for_timeout(120)
    f = y['field']
    v = np.array([[np.nan if q is None else q for q in r] for r in f[alan]])
    durak, R = _cubuk(s)
    yazi = [e.inner_text() for e in s.locator('.an-cub .s span').all()]
    a, b = np.nanmin(v), np.nanmax(v)
    if ad == 'of':
        o = y['notes']['of_design']
        u = np.where(np.isnan(v), 1.0, v / (v + o))
        assert yazi == ['0, yakıt', tr(o, 2) + ', motor', '∞, oksitleyici']
    elif ad == 'hiz':
        u = np.sqrt(v / b)
        assert yazi == ['0', tr(b / 4), tr(b)]
    else:
        u = (v - a) / (b - a)
        assert yazi == [tr(a), tr((a + b) / 2), tr(b)]
    z, r = np.array(f['z_nodes_m']), np.array(f['r_nodes_m'])
    d = s.evaluate("""() => { const q = document.querySelector('.ya-sahne clipPath rect'),
      c = document.querySelector('.ya-sahne canvas'); return [...['x', 'y', 'width',
      'height'].map(k => +q.getAttribute(k)), c.width / c.clientWidth]; }""")
    zc, eta = .5 * (z[1:] + z[:-1]), .5 * (r[0, 1:] + r[0, :-1]) / r[0, -1]
    nokta, bek = [], []
    for i in range(2, len(zc) - 2, 4):
        for j in range(2, len(eta) - 3, 3):
            R0 = np.interp(zc[i], z, r[:, -1])
            X = d[0] + zc[i] / z[-1] * d[2]
            Y = d[1] + d[3] - eta[j] * R0 / r.max() * d[3]
            px, py = int(X * d[4]), int(Y * d[4])
            zz = ((px + .5) / d[4] - d[0]) / d[2] * z[-1]
            rr = (d[1] + d[3] - (py + .5) / d[4]) / d[3] * r.max()
            e = rr / np.interp(zz, z, r[:, -1])
            q = [np.interp(e, eta, u[k]) for k in range(len(zc))]
            w = np.interp(zz, zc, q)
            if np.isnan(w):
                continue
            nokta.append([px, py])
            bek.append([np.interp(w, durak, R[:, k]) for k in range(3)])
    p = np.array(s.evaluate("""l => { const c = document.querySelector('.ya-sahne canvas')
      .getContext('2d'); return l.map(([x, y]) => [...c.getImageData(x, y, 1, 1).data]); }""",
                            nokta), float)
    assert len(p) >= 60
    fark = np.abs(p[:, :3] - np.array(bek)).max(axis=1)
    assert np.median(fark) <= 3 and fark.max() <= 12, (ad, fark.max())


def test_halkalar_bogaz_ve_geri_akis_yerinde(sayfa):
    s, y, tur = sayfa
    assert s.locator('.od-halka').count() == len(y['rings'])
    d = s.evaluate("""() => { const q = document.querySelector('.ya-sahne clipPath rect');
      return ['x', 'y', 'width', 'height'].map(k => +q.getAttribute(k)); }""")
    R = np.array(y['field']['r_nodes_m']).max() * 1e3
    for e, q in zip(s.locator('.od-halka').all(), y['rings']):
        o = float(e.get_attribute('y')) + float(e.get_attribute('height')) / 2
        assert abs(o - (d[1] + d[3] - q['r_mm'] / R * d[3])) <= 1.0
    yol = s.locator('.od-geri')
    if tur == 'hybrid':                    # art odadaki geri dönüş bölgesi
        P = np.array(re.findall(r'[ML]([\d.]+) ([\d.]+)', yol.get_attribute('d')), float)
        z = (P[:, 0] - d[0]) / d[2] * y['field']['z_nodes_m'][-1]
        a, b = y['geometry']['zones_m']['post_chamber']
        assert ((z > a - .02) & (z < b + .05)).sum() >= 10
        assert abs(z.max() * 1e3 - y['summary']['recirculation_end_mm']) <= 15
        assert 'geri akış' in s.locator('.ya-sahne svg').text_content()


def test_imlec_yayimlanan_hucre_degerini_okur(sayfa):
    s, y, _ = sayfa
    k = s.locator('.ya-sahne').bounding_box()
    s.mouse.move(k['x'] + k['width'] * .5, k['y'] + k['height'] * .75)
    m = s.locator('.an-oku').inner_text()
    T = int(re.search(r'Akış sıcaklığı (\d+) K', m).group(1))
    v = np.array(y['field']['temperature_flow_k'])
    assert (np.abs(v - T) <= .5001).any()
    assert 'yüzden' in m and 'O/F' in m


# --------------------------------------------------------- K12: dil ve yerleşim
def test_sozluk_iki_dilde_tam_ve_anahtarlar_tanimli():
    en, tr_ = SOZLUK.read_text(encoding='utf-8').split('        tr: {')
    al = lambda t: re.findall(r'^\s+"(ui[^"]+)": "(.*)",?$', t, re.M)  # noqa: E731
    E, T = dict(al(en)), dict(al(tr_))
    assert len(al(en)) == len(E) and set(E) == set(T)
    yer = lambda m: sorted(re.findall(r'\{\w+\}', m))           # noqa: E731
    assert [k for k in E if yer(E[k]) != yer(T[k])] == []
    kod = JS.read_text(encoding='utf-8')
    tam = set(re.findall(r"'(ui\.az\.(?:od\.|oda)[\w.]*[a-zA-Z0-9])'", kod))
    assert tam and tam <= set(E), tam - set(E)
    on = set(re.findall(r"'(ui\.az\.od\.[\w.]*\.)'", kod))
    assert on and all(any(k.startswith(o) for k in E) for o in on)
    # her anahtar kullanılıyor: tam ad, önek ya da iş aşaması
    asama = {'ui.az.is.' + a for a in re.findall(
        r"tell\('(\w+)'", (KOK / 'hrma/cfd/chamber_post.py').read_text('utf-8'))}
    bos = [k for k in E if k not in tam and k not in asama
           and not any(k.startswith(o) for o in on)
           and k not in ('ui.az.oda', 'ui.az.ne.oda')]
    assert bos == []


@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w,h', [(1280, 800), (1440, 900), (1920, 1080), (520, 900)])
def test_yerlesim(tarayici, motorlar, sonuclar, dil, w, h):     # noqa: F811
    kusur = []

    def olc(s, ad):
        for q in (0, 420, 900, 99999):
            s.evaluate("y => { document.querySelector('.pano').scrollTop = y; "
                       "scrollTo(0, y); }", q)
            s.wait_for_timeout(60)
            o = s.evaluate(YERLESIM)
            if o['tasma'] > 0 or o['kucuk'] or o['ust']:
                kusur.append((ad, q, o))
        m = s.evaluate(METIN)
        if re.search(r'\bui\.[\w.]+|warn\.\w+|undefined|NaN|\{\w+\}', m):
            kusur.append((ad, 'ham anahtar', m))
    for tur in ('liquid', 'hybrid', 'solid'):
        s = _ac(tarayici, motorlar[tur], w=w, h=h, dil=dil)
        olc(s, tur + ' boş')
        if tur in sonuclar:
            _koy(s, copy.deepcopy(sonuclar[tur][0]))
            s.click('.an-ay > summary')
            s.wait_for_timeout(150)
            olc(s, tur + ' sonuç')
        if s.hatalar:
            kusur.append((tur, 'hata', s.hatalar))
        s.context.close()
    assert kusur == [], json.dumps(kusur, ensure_ascii=False)[:3000]


def test_telefon_eninde_kart_tasma_eklemez(tarayici, motorlar, sonuclar):  # noqa: F811
    """420 px'te ortak üst çubuk taşıyor (04 numaralı yama); kart ona eklemez."""
    s = _ac(tarayici, motorlar['liquid'], w=420, h=900)
    _koy(s, copy.deepcopy(sonuclar['liquid'][0]))
    tasma = 'document.documentElement.scrollWidth - innerWidth'
    oda = s.evaluate(tasma)
    s.add_style_tag(content='.e-analiz .ust{display:none}')
    assert s.evaluate(tasma) == 0, oda
    s.context.close()

"""Jet ve demet kartı gerçek tarayıcıda: tahmin, sayı, harita, taban, yerleşim.

Ölçütler: docs/scofield/raw/OH/V310/bagla-jet3b/KABUL_B20.md (J3, J13–J15).
Yerel çekirdek istemez: ağ ve ölçüler gerçek kurucuyla (``hrma/api_jet3b.py``)
yapılır, akış alanı bilinen bir sınama alanıdır (motorun sonucu DEĞİLDİR) ve
sunucu yanıtı yönlendirilir.
"""
import json
import re

import numpy as np
import pytest

from hrma import api_jet3b as aj
from hrma.cfd3d import plume3d, run3d
from tests.test_v310_api_jet3b import _alan, istek
from tests.ui.test_ui_analiz_ekran import YERLESIM, _hazir
from tests.ui.test_ui_yanma import motorlar  # noqa: F401

UC = aj.PREFIX
GOV = "document.querySelector('.an-gov').innerText"


@pytest.fixture(scope='module')
def sonuclar(motorlar, tmp_path_factory):  # noqa: F811
    """N → (yanıt gövdesi, ham alan): sıvı örneğin ağı üstünde sınama alanı."""
    m, out = motorlar['liquid']['sonuc'], {}
    for n in (1, 5):
        ek = {'n_nozzle': n, **({'spacing_over_de': 1.5} if n > 1 else {})}
        b = istek(m, 'liquid', **ek)['request']
        case = aj.read_request(b, aj.cad_exit_wall(m, 'liquid'))
        mesh = aj.build_mesh(case)
        ring = mesh['meta'].get('ring_radius_m', 0.) / case['exit_diameter_m']
        L = case['prandtl_pack_cell_over_de']

        def p(x):                       # iki kapanış: 0,55 L ve 1,35 L
            return .5 + 1.4 * sum(np.exp(-((x - k * L) / .35) ** 2)
                                  for k in (.55, 1.35)) + .3 * np.exp(-(x / .2) ** 2)
        alan = _alan(mesh, case, ring + .62, p)
        ol, kenar = aj.measure(mesh, alan, case)
        yol = tmp_path_factory.mktemp('jet') / 'f.bin'
        U = [plume3d.conserved(*q, case['gas']['gamma']) for q in alan]
        N = aj._sectors(case)
        alan_bas = run3d.write_field(yol, mesh, run3d.node_fields(
            mesh, U, case['gas'], 360. / N))
        eks = aj.axis_line(mesh, alan, case['gas']['gamma'])
        q = aj.judge([ol, ol], ol, case)
        q['lip_pressure_pa'].update(value=None, reason='not_settled',
                                    window_change_rel=.031)
        out[n] = ({
            'schema': aj.SCHEMA, 'status': 'ok', 'case': aj.case_report(case),
            'sectors': N, 'quantities': q,
            'jet_boundary_at_over_de': ol['jet_boundary_at_over_de'],
            'jet_boundary_over_de': kenar,
            'axis': {'x_over_de': eks[0].tolist(), 'mach': eks[2].tolist(),
                     'pressure_over_ambient':
                         (eks[1] / case['ambient_pressure_pa']).tolist()},
            'mass': {'exit_to_inlet_rel': 1e-6, 'to_choked_1d_rel': -.02},
            'mesh': {'cells': 1234, 'x_exit_m': mesh['meta']['x_exit_m'],
                     'ring_radius_m': mesh['meta'].get('ring_radius_m', 0.),
                     'jet_length_over_de': aj.domain(case)['jet_length'],
                     'wall_contour_m': case['contour'][::3].tolist()},
            'time': {'unit_s': 8e-5, 'settle': 39., 'window': 25.5, 'steps': 600,
                     'restarts': 2, 'window_limit': aj.SETTLED,
                     'trace': [[i, 3. + .01 * i, 9e4, .1] for i in range(1, 9)]},
            'not_modelled': ['viscosity', 'mixing', 'chemistry',
                             'condensed_phase', 'separation',
                             'air_as_second_gas'],
            'field': alan_bas, 'field_reason': None,
            'timing_s': {'total': 77.}}, yol.read_bytes(), ol)
    return out


def _ac(tarayici, motor, w=1440, h=900, dil='tr'):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: s.hatalar.append(m.text)
         if m.type == 'error' else None)
    s.giden = []
    s.goto(taban + '/yeni/analiz#jet3b')
    _hazir(s)
    return s


def _yonlendir(s, sonuc=None):
    """Sunucu yerine: tahmin, iki yoklama, sonuç ve ham alan."""
    k = {'yok': 0}

    def yanit(r):
        yol = r.request.url.split(UC)[1]
        ver = lambda g, kod=200: r.fulfill(                     # noqa: E731
            status=kod, content_type='application/json', body=json.dumps(g))
        if yol == '/estimate':
            s.giden.append(('tahmin', json.loads(r.request.post_data)))
            ver({'cells': 28656, 'memory_bytes': 2.2e8, 'seconds': 95.,
                 'case': {'lip_thickness_m': .0055}})
        elif yol == '/capabilities':
            r.continue_()
        elif r.request.method == 'POST' and not yol:
            s.giden.append(('koşu', json.loads(r.request.post_data)))
            ver({'job_id': 'q', 'poll_url': UC + '/q', 'cancel_url':
                 UC + '/q/cancel', 'result_url': UC + '/q/result',
                 'field_url': UC + '/q/field'}, 202)
        elif yol.endswith('/result'):
            ver(sonuc[0])
        elif yol.endswith('/field'):
            r.fulfill(status=200, body=sonuc[1],
                      content_type='application/octet-stream')
        elif yol.endswith('/cancel'):
            s.giden.append(('iptal', None))
            ver({})
        else:
            k['yok'] += 1
            ver({'state': 'running' if k['yok'] < 3 else 'done',
                 'progress': {'stage': 'march', 'done': 40 * k['yok'],
                              'total': 600, 'detail': {'residual': .02}}})
    s.route(f'**{UC}**', yanit)
    s.route(f'**{UC}/**', yanit)


def _kos(s, motor, sonuc, n=1):
    y = dict(sonuc[0], source_identity=motor['sonuc']['identity'])
    _yonlendir(s, (y, *sonuc[1:]))
    s.evaluate('k => { window.__k = k; HRMAAnaliz.motorKoy(k); }', motor)
    if n > 1:
        s.fill('.an-al[data-f=n_nozzle] input', str(n))
    s.click('[data-kos]')
    s.wait_for_function("['hata', 'tamam'].includes(HRMAAnaliz.durum('jet3b').hal)",
                        timeout=60000)
    s.wait_for_timeout(400)
    assert s.evaluate("HRMAAnaliz.durum('jet3b').hal") == 'tamam', s.evaluate(GOV)


def _vir(v, d):
    return f'{v:.{d}f}'.replace('.', ',')


def test_tahmin_ve_govde(tarayici, motorlar, sonuclar):  # noqa: F811
    m = motorlar['liquid']
    s = _ac(tarayici, m)
    _yonlendir(s)
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', m)
    s.wait_for_selector('.j-tahmin[data-hal=tamam]')
    t = s.inner_text('.j-tahmin').replace('\u202f', ' ').replace('\xa0', ' ')
    assert '220 MB' in t and '1,6 dk' in t and '5,50 mm' in t and 'CAD' in t
    assert not s.is_visible('.an-al[data-f=spacing]')
    s.fill('.an-al[data-f=n_nozzle] input', '4')
    assert s.is_visible('.an-al[data-f=spacing]')
    s.wait_for_function('n => window.__n !== n', arg=0)
    s.wait_for_timeout(1300)
    g = [q for a, q in s.giden if a == 'tahmin'][-1]
    assert g['request']['n_nozzle'] == 4
    assert g['request']['spacing_over_de'] == 1.5
    assert g['request']['altitude_m'] == 0
    assert 'lip_thickness_m' not in g['request']
    # gaz ve kontur motorun kendi sayılarıdır
    r = m['sonuc']
    assert g['request']['P0_Pa'] == pytest.approx(r['chamber_pressure'] * 1e5)
    assert g['request']['gamma'] == pytest.approx(r['gamma'], rel=1e-4)
    assert g['motor']['motor_type'] == 'liquid'
    assert g['source_identity'] == r['identity']
    s.select_option('.an-al[data-f=ortam] select', 'basinc')
    s.fill('.an-al[data-f=basinc] input', '0.5')
    s.wait_for_timeout(1300)
    g = [q for a, q in s.giden if a == 'tahmin'][-1]['request']
    assert g['ambient_pressure_pa'] == 5e4 and 'altitude_m' not in g
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('n', [1, 5])
def test_ekran_sayisi_yanitin_sayisidir(tarayici, motorlar, sonuclar, n):  # noqa: F811
    y, _, ol = sonuclar[n]
    s = _ac(tarayici, motorlar['liquid'])
    _kos(s, motorlar['liquid'], sonuclar[n], n)
    L, D = ol['first_cell_length_over_de'], y['case']['exit_diameter_m'] * 1e3
    h = s.inner_text('.an-huk h2')
    assert f'{_vir(L, 2)} çap ({L * D:.0f} mm)' in h and 'Yön gösterici' in h
    k = s.inner_text('.dortlu')
    assert _vir(L, 2) in k
    assert _vir(2 * ol['jet_boundary_radius_over_de'], 2) in k
    assert _vir(y['case']['prandtl_pack_cell_over_de'], 2) in k
    # oturmayan büyüklük: neden yazar, sayı yazmaz
    assert 'oturmadı' in k and _vir(ol['lip_pressure_pa'] / 1e5, 3) not in k
    t = y['case']['lip_thickness_m'] * 1e3
    assert f'{_vir(t, 2)} mm (CAD modelinden)' in s.inner_text('.an-huk p')
    s.click('.an-ay summary')
    s.wait_for_selector('.an-ay table')
    a = s.inner_text('.an-ay')
    assert 'Yan yük verilmez' in a and 'Taban basıncı sayı olarak verilmez' in a
    assert '3,1' in a                                  # dudağın pencere farkı
    assert s.hatalar == []
    s.context.close()


def test_harita_rengi_ve_imlec_alanin_degeridir(tarayici, motorlar, sonuclar):  # noqa: F811
    y, _, _ = sonuclar[1]
    s = _ac(tarayici, motorlar['liquid'])
    _kos(s, motorlar['liquid'], sonuclar[1])
    s.click('.an-ust [data-k=pressure]')
    # eksende bilinen basınç eğrisi: imleç aynı değeri okur
    de = y['case']['exit_diameter_m']
    pa = y['case']['ambient_pressure_pa'] / 1e5
    for x in (.5, 1.2, 2.6, 3.4):
        o = s.evaluate("""x => { const j = HRMAAnaliz.jet; j.imle(x, 0.002);
          return document.querySelector('.an-oku').innerText; }""", x * de)
        p = float(re.search(r'Basınç ([\d,]+)', o).group(1).replace(',', '.'))
        i = np.interp(x, y['axis']['x_over_de'], y['axis'][
            'pressure_over_ambient'])
        assert p == pytest.approx(i * pa, abs=.06), (x, o)
    # jet sınırı çizgisi yanıtın eğrisidir
    d = s.locator('[data-sinir]').first.get_attribute('d')
    Y = np.array([float(q.split()[1]) for q in re.findall(r'[ML]([-\d. ]+)', d)])
    ol = s.evaluate('() => { const D = HRMAAnaliz.jet.D; return [D.cy, D.k]; }')
    r = (ol[0] - Y) / ol[1] / de
    assert np.abs(r - .62).max() < .03
    assert s.locator('[data-hucre]').count() == 1
    assert s.hatalar == []
    s.context.close()


def test_taban_bolgesi_sayi_okumaz(tarayici, motorlar, sonuclar):  # noqa: F811
    y = sonuclar[5][0]
    s = _ac(tarayici, motorlar['liquid'])
    _kos(s, motorlar['liquid'], sonuclar[5], 5)
    de = y['case']['exit_diameter_m']
    oku = """q => { HRMAAnaliz.jet.imle(q[0], q[1]);
      return document.querySelector('.an-oku').innerText; }"""
    assert 'yalnız görüntü' in s.evaluate(oku, [-.2 * de, 0.])
    assert re.search(r'Mach', s.evaluate(oku, [1. * de, y['mesh'][
        'ring_radius_m']]))
    assert 'yalnız niteliktir' in s.inner_text('.an-not')
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_yerlesim_dort_genislik(tarayici, motorlar, sonuclar, dil):  # noqa: F811
    # dar pencere öbür kartlarla aynı: 720 px. 520 px altında ortak üst çubuk
    # hangi kart açık olursa olsun taşıyor (400 px'te ölçüldü, 23 Ara 2026).
    kusur = []
    for w in (720, 1280, 1440, 1920):
        s = _ac(tarayici, motorlar['liquid'], w=w, dil=dil)
        _kos(s, motorlar['liquid'], sonuclar[5], 5)
        s.click('.an-ay summary')
        s.wait_for_timeout(300)
        o = s.evaluate(YERLESIM)
        if o['tasma'] > 0 or o['kucuk'] or o['ust']:
            kusur.append((w, o))
        # sözlükte karşılığı olmayan anahtar ekrana çıkmaz
        assert 'ui.az' not in s.inner_text('body')
        assert s.hatalar == []
        s.context.close()
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]


def test_baska_motorun_sonucu_cizilmez(tarayici, motorlar, sonuclar):  # noqa: F811
    s = _ac(tarayici, motorlar['liquid'])
    baska = dict(motorlar['liquid'], sonuc=dict(
        motorlar['liquid']['sonuc'], identity=motorlar['hybrid']['sonuc'][
            'motor']['identity']))
    _kos(s, baska, sonuclar[1])
    s.evaluate("""k => { const y = HRMAAnaliz.durum('jet3b').y; y.motor = k;
      HRMAAnaliz.yanitKoy('jet3b', y); }""", motorlar['liquid'])
    assert s.locator('.an-sahne canvas').count() == 0
    s.context.close()

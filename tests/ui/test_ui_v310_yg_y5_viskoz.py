"""2B akış ekranının viskoz seçeneği ve 3B viskoz kart (Y5), gerçek tarayıcıda.

Akış alanı işi gerçekten koşar (~10 s). Cidar tabakası işi dakikalar sürer; iş ucu
burada taklit edilir, gönderilen gövde denetlenir. Taklit yanıtın biçimi ve
kuralları ``tests/cfd/test_v310_yg_y5_surtunme.py``dedir.
"""
import json
from urllib.parse import quote

import pytest

from hrma.cfd import wall_heat_gate as gate
from tests.ui.test_ui_analiz_ekran import ORNEK, SABIR_S, YERLESIM, _hazir

SAHTE = '/api/analysis-jobs/y5cidar'
Z = [0.01 * i for i in range(1, 12)]


def _cidar(**k):
    f = {'status': 'ok', 'reasons': [], 'force_n': 335.3, 'share_of_vacuum_thrust': 0.0114,
         'share_of_momentum_thrust': 0.0123, 'within_sutton_band': True,
         'sutton_band': [0.005, 0.02], 'wall_shear_pa': [1e3 * i for i in range(1, 12)],
         'estimate_deviation_percent': {
             a: list(v) for a, v in gate.FRICTION_ESTIMATE_DEVIATION_PERCENT.items()}}
    f.update(k)
    return {'schema': 'hrma-wall-heat/1', 'status': 'ok', 'friction': f, 'z_m': Z,
            'heat_flux_W_m2': None,
            'grids': [{'axial_cells': 428, 'radial_cells': 72, 'y_plus_wall_max': 1.58}]}


class Sunucu:
    """Yalnız ``wall_heat`` işini taklit eder; öteki istekler geçer."""

    def __init__(self):
        self.istek, self.yanit, self.hal = [], _cidar(), 'done'

    def __call__(self, rota):
        q = rota.request
        yol = '/' + q.url.split('/', 3)[3]

        def ver(govde, kod=200):
            rota.fulfill(status=kod, content_type='application/json', body=json.dumps(govde))
        if yol == '/api/analysis-jobs' and q.method == 'POST':
            g = json.loads(q.post_data)
            self.istek.append(g)
            if g['kind'] != 'wall_heat':
                rota.continue_()
                return
            ver({'status': 'queued', 'poll_url': SAHTE, 'cancel_url': SAHTE + '/cancel',
                 'result_url': SAHTE + '/result', 'field_url': None}, 202)
        elif yol == SAHTE + '/result':
            ver(self.yanit)
        elif yol == SAHTE:
            ver({'state': self.hal, 'progress': None, 'source_identity': None,
                 'message': 'kesildi'})
        else:
            rota.continue_()


@pytest.fixture(scope='module')
def ekran(tarayici):
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s, y = c.new_page(), Sunucu()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.route('**/api/analysis-jobs**', y)
    s.route('**/api/analysis-jobs/**', y)
    s.goto(f'{taban}/yeni/analiz?project={quote(ORNEK["liquid"])}#cfd')
    _hazir(s)
    yield s, y
    assert s.hatalar == []
    c.close()


def _kos(s, y, **k):
    y.istek, y.yanit = [], _cidar(**k)
    s.click('[data-kos]')
    s.wait_for_function('() => ["hata", "tamam", "bos"].includes(HRMAAnaliz.durum("cfd").hal)',
                        timeout=SABIR_S * 1000)
    assert s.evaluate('HRMAAnaliz.durum("cfd").neden || ""') == ''
    return s.locator('.an-kiy[data-viskoz]')


def test_viskoz_secenek_iki_is_gonderir_ve_kuvveti_yazar(ekran):
    s, y = ekran
    kutu = s.locator('.an-al[data-f=viscous_mode] select')
    assert kutu.locator('option').count() == 2          # yalıtılmış cidar seçeneği yok
    assert s.locator('.an-al[data-f=viscous_turbulence]').count() == 0
    kutu.select_option('isothermal')
    s.locator('.an-al[data-f=viscous_T_wall_K] input').fill('800')
    k = _kos(s, y)
    assert [g['kind'] for g in y.istek] == ['cfd', 'wall_heat']
    akis, cidar = (g['request'] for g in y.istek)
    assert 'viscous' not in akis                        # alan sürtünmesiz çözümden
    assert set(cidar) == {'P0_Pa', 'T0_K', 'gamma', 'R_J_per_kgK', 'nozzle_contour',
                          'wall_temperature_K'}
    assert cidar['wall_temperature_K'] == 800
    assert all(cidar[a] == akis[a] for a in cidar if a != 'wall_temperature_K')
    m = k.inner_text()
    assert '335 N' in m and '%1,14' in m and '428 × 72' in m and 'içinde' in m
    a, b = (f(v for q in gate.FRICTION_ESTIMATE_DEVIATION_PERCENT.values() for v in q)
            for f in (min, max))
    assert f'%{a}–{b}' in m
    assert 'sürtünmesizdir' in m                        # alanın ne olduğu söylenir
    assert k.locator('svg path').count() > 2 and 'MW/m²' not in m


@pytest.mark.parametrize('alan, metin', (
    ({'status': 'withheld', 'reasons': ['not_converged', 'grid_sequence_incomplete'],
      'force_n': None, 'wall_shear_pa': None}, 'Akış çözümü oturmadı'),
    ({'status': 'withheld', 'reasons': ['grid_dependent'], 'force_n': None,
      'wall_shear_pa': None}, 'hâlâ %5’ten fazla değişiyor')))
def test_verilmeyen_surtunme_yerine_neden(ekran, alan, metin):
    s, y = ekran
    k = _kos(s, y, **alan)
    m = k.inner_text()
    assert 'Sürtünme verilmedi' in m and metin in m
    assert ' N' not in m and k.locator('svg').count() == 0


def test_cidar_isi_bozulursa_akis_sonucu_kalir(ekran):
    s, y = ekran
    y.hal = 'failed'
    try:
        k = _kos(s, y)
    finally:
        y.hal = 'done'
    assert 'Sürtünme verilmedi' in k.inner_text()
    assert s.locator('.dortlu .dg').count() >= 4        # akış sayıları duruyor


def test_nozul_dolu_akmiyorsa_cidar_kosusu_baslamaz(ekran):
    """Ayrılan akışta dolu akışın sürtünmesi yazılmaz; dakikalar da harcanmaz."""
    s, y = ekran
    p = s.locator('.an-al[data-f=P_ambient_Pa] input')
    eski = p.input_value()
    p.fill('600000')
    try:
        k = _kos(s, y)
        assert s.evaluate('HRMAAnaliz.durum("cfd").y.cfd.separation.separated') is True
        assert [g['kind'] for g in y.istek] == ['cfd']
        assert 'dolu akmıyor' in k.inner_text() and ' N;' not in k.inner_text()
        s.evaluate('() => I18N.setLang("en")')       # neden dille birlikte değişir
        s.wait_for_timeout(300)
        assert 'does not run full' in s.locator('.an-kiy[data-viskoz]').inner_text()
    finally:
        s.evaluate('() => I18N.setLang("tr")')
        s.wait_for_timeout(300)
        s.locator('.an-al[data-f=P_ambient_Pa] input').fill(eski)


@pytest.mark.parametrize('en, boy', ((1440, 900), (720, 900)))
def test_yerlesim_iki_dilde(ekran, en, boy):
    s, y = ekran
    s.set_viewport_size({'width': en, 'height': boy})
    _kos(s, y, within_sutton_band=False)
    kusur = []
    for dil in ('tr', 'en'):
        s.evaluate('d => I18N.setLang(d)', dil)
        s.wait_for_timeout(300)
        m = s.locator('.an-kiy[data-viskoz]').inner_text()
        assert 'ui.az' not in m and '{' not in m
        assert ('dışında' if dil == 'tr' else 'outside') in m
        s.locator('.an-kiy[data-viskoz]').scroll_into_view_if_needed()
        s.wait_for_timeout(150)
        o = s.evaluate(YERLESIM)
        if o['tasma'] > 0 or o['kucuk'] or o['ust']:
            kusur.append((dil, o))
    s.evaluate('d => I18N.setLang(d)', 'tr')
    s.set_viewport_size({'width': 1440, 'height': 900})
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:2000]

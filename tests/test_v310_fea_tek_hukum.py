"""V310 / K11 — motor sayfası ile yapısal FEA paneli aynı astara tek hüküm yazar."""

import pytest

from hrma.app import app
from tests.test_v310_sayi_sivi_k7 import _yanit


def _fea(d):
    r = app.test_client().post('/api/fea/structural',
                               json={'motor_results': d})
    assert r.status_code == 200
    return r.get_json()['fea']['two_layer']


@pytest.mark.parametrize('ek,hukum', [
    # 2,5 mm: kabuğun kendi gereği; alan boşsa HRMA astarın hedefi için 3,0 mm
    # seçer (SAYI/B27) ve hüküm "uygun" olur.
    ({'closeout_thickness': 2.5}, 'below_target'),
    ({'closeout_thickness': 3.2}, 'pass')])
def test_tek_hukum_motorun_hedefi_ve_kucuk_katsayi(ek, hukum):
    d = _yanit(**ek)
    a = d['structural_analysis']['chamber_structure']['wall_layers'][0]
    t = _fea(d)
    tek, k = t['single_verdict'], t['layers'][0]
    assert tek['role'] == 'liner' and tek['target'] == a[
        'safety_factor_target'] == 2.5
    assert tek['safety_factor'] == pytest.approx(min(
        a['safety_factor'], k['primary']['safety_factor']), rel=1e-12)
    assert tek['verdict'] == a['verdict'] == hukum
    assert tek['cycle_life_verdict'] == 'not_evaluated'
    # İki model aynı cidarda %15 içinde (3.0.7: 4,29 ⟷ 2,59).
    assert k['primary']['safety_factor'] / a['safety_factor'] == \
        pytest.approx(1.12, abs=0.05)

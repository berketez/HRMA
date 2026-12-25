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
    # Astarın hedefini kabuk belirler (SAYI/B27). Kabuk astara bağlıyken (H1,
    # 24 Ara) 2,5 mm yeter; 1,5 mm yetmez (astar 1,83 ⟷ 2,5), kabuğun kendisi
    # 4,5 ile geçer: hüküm astarındır.
    ({'closeout_thickness': 1.5}, 'below_target'),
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
    # İki model aynı cidarda %10 içinde (3.0.7: 4,29 ⟷ 2,59, %66). Motor
    # astarı kanal açıklığında kiriş (NASA SP-125 4-27), FEA halka kabuk
    # sayar; oran sabit değildir (1,0–3,2 mm kabukta 1,03–1,05 ölçüldü).
    assert abs(k['primary']['safety_factor'] / a['safety_factor'] - 1.0) \
        <= 0.10

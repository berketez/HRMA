"""01_tek_enjektor_deseni.patch ile birlikte tests/ altına konur."""
import pytest

from tests.test_v310_cad_ayrinti import planlar, yanitlar  # noqa: F401


def test_plan_ve_cad_ayni_enjektor_desenini_okur(yanitlar, planlar):
    """Ana parça planı (STEP, STL, çizim) ile tam motorun plakası: delik
    sayısı, çapı ve daire yarıçapı birebir (C14)."""
    from hrma.export.motor_assembly import build_plan
    g, i = yanitlar['hybrid']
    a, b = (next(p for p in q['parts'] if p['id'] == 'H03')['geometry'][
        'holes'] for q in (build_plan(g, 'hybrid', injector=i),
                           planlar['hybrid']))
    assert [(h['n'], h['ring_r_mm']) for h in a] == \
        [(h['n'], h['ring_r_mm']) for h in b]
    assert [h['d_mm'] for h in a] == pytest.approx([h['d_mm'] for h in b],
                                                   rel=1e-12)

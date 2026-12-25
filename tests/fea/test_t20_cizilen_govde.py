"""T20 — çizilen nozul gövdesinin ağı: her basamakta kurulur, uç hükme girmez.

Yapısal kart ağı 16 eksenel elemandan başlayıp ikiye katlayarak inceltir. Bir
basamak kurulamazsa kart sonuç vermez. 11 motorluk ölçüm:
docs/scofield/raw/OH/V310/kirmizi-fea/olcum/ag_basamaklari.txt."""
import json
import pathlib

import numpy as np
import pytest

from hrma.fea import bridge
from hrma.fea import structural_axisym as SA
from hrma.fea.mesh_axisym import build_wall_mesh
from tests.fea.tek_et_araci import tek_etli_yol

KOK = pathlib.Path(__file__).resolve().parents[2]
BASAMAKLAR = (8, 16, 32, 64, 128, 256, 512, 1024, 2048)


@pytest.fixture(scope='module', params=['hybrid', 'solid'])
def motor(request):
    from hrma.app import app
    y = json.loads((KOK / f'tests/ui/veri/govde_{request.param}.json'
                    ).read_text('utf-8'))
    m = app.test_client().post(
        {'hybrid': '/calculate', 'solid': '/calculate_solid'}[request.param],
        json=y.get('payload', y)).get_json()
    return m.get('motor', m) if request.param == 'hybrid' else m


def _ag(g, na):
    return build_wall_mesh(g['contour'], bridge._cozum_eti(g), na, 4,
                           offset_mode=g['offset_mode'] or 'normal')


def _en_kucuk_alan(mesh):
    """En küçük eleman alanı [m²], düğümlerden (köşegen çapraz çarpımı)."""
    p = np.asarray(mesh.nodes)[np.asarray(mesh.elems)]
    a, b = p[:, 2] - p[:, 0], p[:, 3] - p[:, 1]
    return 0.5 * float(np.min(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]))


@pytest.mark.parametrize('yol', ['cizilen', 'yedek'])
def test_ag_her_basamakta_kurulur(motor, yol):
    if yol == 'yedek':
        with tek_etli_yol():
            g = bridge.extract_structural_inputs(motor)
        assert g['offset_mode'] in (None, 'normal')
    else:
        g = bridge.extract_structural_inputs(motor)
        assert g['offset_mode'] == 'radial'
    assert g['status'] == 'ok', g.get('reason')
    for na in BASAMAKLAR:
        m = _ag(g, na)
        assert m.n_elems == na * 4 and _en_kucuk_alan(m) > 0.0, na


def test_kisitli_uc_cizilen_govdede_hukme_girmez(motor):
    """Çıkış ucu kısıtlı koşu: o ucun düğümleri hüküm alanının dışında, hüküm
    tepesi kalan alandan; ham tepe yayımlanmaya devam eder."""
    g = bridge.extract_structural_inputs(motor)
    m = _ag(g, 128)
    s = SA.solve_pressure(m, g['material'], g['pressure_load'],
                          axial_fix='z_max')
    maske = np.asarray(s.saint_venant_maskesi)
    uc = np.asarray(m.z_max_nodes, dtype=int).ravel()
    assert uc.size == 5 and not maske[uc].any() and maske.any()
    vm = np.asarray(s.von_mises_nodal)
    assert s.max_von_mises_nodal == pytest.approx(vm.max(), rel=1e-12)
    bant = s.meta['saint_venant']['bantlar'][0]
    X = np.asarray(m.nodes)
    R = X[uc, 1].mean()
    t = np.ptp(X[uc, 1])
    assert bant['d_SV_m'] == pytest.approx(2.5 * np.sqrt(R * t), rel=1e-9)

"""V310 PARÇA-FEA — düğüme taşıma yöntemleri (ölçütler:
``docs/scofield/raw/OH/V310/parca-fea/OLCUT.md`` T3, T4)."""

import numpy as np
import pytest

from hrma.fea3d import binaries, ccx_run
from hrma.fea3d.elements_tet10 import elasticity_matrix, von_mises
from hrma.fea3d.mesh_primitives import structured_box
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)
from hrma.fea3d.recovery3d import (nodal_average, nodal_ccx, nodal_patch2,
                                   recover_stresses)
from hrma.fea3d.solve3d import solve_static
from hrma.mesh.topology import TET10_EDGES

D = elasticity_matrix(200e9, 0.3)[None]
_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)


def _kutu(n=3):
    m = structured_box(1.0, 0.8, 0.6, n, n, n)
    return m.nodes, m.elems


@pytest.mark.parametrize('yontem', ['average', 'ccx', 'patch2'])
def test_dogrusal_gerilme_tam(yontem):
    """İkinci derece yer değiştirme → doğrusal gerilme: bütün yöntemler tam."""
    X, E = _kutu()
    A = 1e-4 * np.arange(1, 28).reshape(3, 3, 3) % 7e-4
    u = np.einsum('kij,ni,nj->nk', A, X, X)
    eps = np.einsum('kij,nj->nki', A + A.transpose(0, 2, 1), X)
    e = 0.5 * (eps + eps.transpose(0, 2, 1))
    v = np.stack([e[:, 0, 0], e[:, 1, 1], e[:, 2, 2], 2 * e[:, 0, 1],
                  2 * e[:, 0, 2], 2 * e[:, 1, 2]], axis=1)
    f = recover_stresses(X, E, u, D, np.zeros(len(E), dtype=int),
                         method=yontem)
    dogru = v @ D[0].T
    assert np.max(np.abs(f.nodal - dogru)) <= 1e-8 * np.max(np.abs(dogru))
    assert f.meta['method'] == yontem


def test_patch2_ikinci_derece_gerilmeyi_kosede_de_tutar():
    """Yama fitinin kendisi: örnekler ikinci derece alandan verilirse köşe
    düğümü dâhil tam (SPR'nin sınır köşesi zayıflığının karşılığı)."""
    from hrma.fea3d.recovery3d import gauss_stresses
    X, E = _kutu()
    _, xg = gauss_stresses(X, E, np.zeros_like(X), D, np.zeros(len(E),
                                                               dtype=int))

    def g(p):
        x, y, z = np.moveaxis(p, -1, 0)
        q = 3 + x - 2 * y + x * y - 4 * z * z + 0.5 * x * x
        return np.stack([q * k for k in (1, 2, -1, 0.5, 0.1, 7)], axis=-1)
    kaba = np.zeros((len(X), 6))
    s, meta = nodal_patch2(X, E, g(xg), xg, kaba)
    kose = np.unique(E[:, :4])
    assert np.max(np.abs(s[kose] - g(X[kose]))) <= 1e-9
    assert meta['vertex_fits']['average'] == 0
    bir, m1 = nodal_patch2(X, E, g(xg), xg, kaba, only=[0, 5])
    assert m1['restricted'] and np.allclose(bir[[0, 5]], s[[0, 5]])


def test_ccx_agirliksiz_average_hacim_agirlikli():
    """Hacmi farklı iki elemanın ortak düğümünde iki yöntem ayrılır."""
    X, E = _kutu(2)
    X = X.copy()
    X[:, 0] **= 2                                    # eşit olmayan hacimler
    X[E[:, 4:]] = 0.5 * (X[E[:, [0, 1, 0, 0, 1, 2]]] + X[E[:, [1, 2, 2, 3,
                                                              3, 3]]])
    sg = np.repeat(np.arange(len(E), dtype=float)[:, None, None], 4,
                   axis=1) * np.ones((1, 1, 6))
    n = int(np.argmin(np.linalg.norm(X - [0.25, 0.4, 0.3], axis=1)))
    kom = np.nonzero((E == n).any(axis=1))[0]
    assert nodal_ccx(len(X), E, sg)[n, 0] == pytest.approx(kom.mean())
    from hrma.fea3d.elements_tet10 import element_volumes
    w = element_volumes(X[E])[kom]
    s_en = np.repeat(sg[:, :1], 10, axis=1)
    assert nodal_average(X, E, s_en)[n, 0] == pytest.approx(
        (w * kom).sum() / w.sum())
    assert len(kom) > 1 and np.ptp(w) > 0


@pytest.mark.skipif(_CCX['status'] != 'available',
                    reason=f'CalculiX 2.23 yok ({_CCX["reason"]})')
def test_T3_calculix_dugum_gerilmesi_ayni_yontemle(tmp_path):
    from hrma.fea3d.inp3d import write_inp
    b = structured_box(0.10, 0.02, 0.01, 6, 2, 1)
    X, E = b.nodes.copy(), b.elems            # eşit olmayan hacimli elemanlar
    X[:, 0] = 0.1 * (X[:, 0] / 0.1) ** 1.8
    for k, (i, j) in enumerate(TET10_EDGES):
        X[E[:, 4 + k]] = 0.5 * (X[E[:, i]] + X[E[:, j]])
    m = Model3D(
        nodes=X, elements=b.elems, element_type='tet10',
        groups={k: Group(*g) for k, g in b.groups.items()}, materials={'m': Material3D(E=200e9, nu=0.3,
                                                        source='test')},
        sections={'ALL': 'm'}, steps=(Step('s', 'static', ('p',), (
            'displacement', 'stress')),), meta=ModelMeta(None, None, None),
        inputs=ModelInputs(None), mesh_generator=b.generator,
        mesh_params=b.params, bcs=(DisplacementBC('k', 'N_X0', (0, 1, 2)),),
        loads=(PressureLoad('p', 'Z1', 1e6),))
    r = solve_static(m)
    idx = np.zeros(m.n_elems, dtype=int)
    write_inp(m, str(tmp_path), 'kiris')
    c = ccx_run.run_ccx(str(tmp_path), 'kiris')
    _, S = ccx_run.read_frd(c['frd'], m.n_nodes)
    fark = {}
    for y in ('ccx', 'average'):
        n = recover_stresses(m.nodes, m.elements, r.displacement, D, idx,
                             method=y).nodal
        fark[y] = np.max(np.abs(S - n)) / von_mises(n).max()
    assert fark['ccx'] <= 1e-3              # OLCUT T3
    assert fark['average'] > 5 * fark['ccx']

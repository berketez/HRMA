"""NAFEMS LE1 — eliptik membran, düzlem gerilme (V3; V308 FEA3D-F2A kalem 2).

Kaynak: NAFEMS, *The Standard NAFEMS Benchmarks* (TNSB Rev. 3, 1990), LE1 —
**sayfa doğrulanmadı** (birincil kaynak elde yok). Depo künyesi
``docs/tasarim/3b-yol-haritasi/kaynak/KAYNAKLAR.md`` G-15. Vaka tanımı ve
bant RAPOR §A.2'de ölçmeden ÖNCE yazıldı; sabitler oradakiyle aynıdır.

3B dilim: NAFEMS kalınlığı 0,1 m; yarım kalınlık z ∈ [0; 0,05] modellenir,
z = 0 orta düzlem simetrisi (u_z = 0), üst yüz serbest (düzlem gerilme
yaklaşımı). Yük: dış eğri kenara 10 MPa DIŞA normal çekiş (``PressureLoad``
p = −10 MPa, t = −p·n_dış). Sınır: x = 0 yüzü u_x = 0; y = 0 yüzü u_y = 0.
Ölçü: σ_yy, D = (2; 0; 0).
"""

from __future__ import annotations

import numpy as np

from hrma.fea3d.benchmarks.common import raw_peaks, solve_and_recover
from hrma.fea3d.benchmarks.nafems_mesh import (elliptic_annulus_quarter,
                                               grid_node)
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)

__all__ = ['CASE_ID', 'SOURCE', 'E', 'NU', 'THICKNESS', 'OUTWARD_TRACTION',
           'POINT_D', 'REF_SIGMA_YY_D', 'BAND_REL', 'LADDER', 'ACCEPT_LEVEL',
           'GCI_LEVELS', 'GCI_DIM', 'ACCEPT_QUANTITY', 'LADDER_2',
           'ACCEPT_LEVEL_2', 'ACCEPT_QUANTITY_2', 'GCI_LEVELS_2',
           'build_model', 'solve_level']

CASE_ID = 'NAFEMS_LE1'
SOURCE = ('NAFEMS TNSB Rev. 3 (1990) LE1 — sayfa doğrulanmadı; '
          'KAYNAKLAR.md G-15')
E = 210.0e9            # Pa
NU = 0.3
THICKNESS = 0.1        # m (NAFEMS); dilim yarım kalınlıktır
OUTWARD_TRACTION = 10.0e6   # Pa, dış kenarda dışa normal
POINT_D = (2.0, 0.0, 0.0)
REF_SIGMA_YY_D = 92.7e6
BAND_REL = 0.02
LADDER = ((8, 16, 1), (12, 24, 1), (18, 36, 1))
ACCEPT_LEVEL = (18, 36, 1)
GCI_LEVELS = LADDER
#: Düzlem gerilme: GCI düzlem içi hücre sayısıyla (N = n_s·n_φ), dim = 2.
GCI_DIM = 2
#: 1. kayıt (SPR, M3) TUTMADI: +%24,54 — kök SPR'nin tek hücreye sıkışmış
#: köşe yaması (RAPOR §A.2b). 2. kayıt ölçülmemiş M4 seviyesinde, hacim
#: ağırlıklı ORTALAMA geri kazanımla (ölçüden önce yazıldı).
ACCEPT_QUANTITY = 'sigma_yy_D_spr_Pa'
LADDER_2 = ((12, 24, 1), (18, 36, 1), (27, 54, 1))
ACCEPT_LEVEL_2 = (27, 54, 1)
ACCEPT_QUANTITY_2 = 'sigma_yy_D_avg_Pa'
GCI_LEVELS_2 = LADDER_2


def build_model(n_s, n_phi, n_z, max_nodes=None):
    m = elliptic_annulus_quarter(n_s, n_phi, n_z, 0.0, 0.5 * THICKNESS,
                                 max_nodes=max_nodes)
    groups = {k: Group(*v) for k, v in m.groups.items()}
    model = Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10', groups=groups,
        materials={'nafems': Material3D(E=E, nu=NU, source=SOURCE)},
        sections={'ALL': 'nafems'},
        bcs=(DisplacementBC('sym_y0', 'N_PLANE_Y0', (1,)),
             DisplacementBC('sym_x0', 'N_PLANE_X0', (0,)),
             DisplacementBC('mid_plane', 'N_BOTTOM', (2,))),
        loads=(PressureLoad('outer_traction', 'OUTER', -OUTWARD_TRACTION),),
        steps=(Step('static', 'static', ('outer_traction',),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(None, None, None),
        inputs=ModelInputs(design_cycles=None),
        mesh_generator=m.generator, mesh_params=m.params)
    return model, m


def solve_level(n_s, n_phi, n_z, keep=False):
    model, m = build_model(n_s, n_phi, n_z)
    r, spr, avg, sure = solve_and_recover(model, E, NU)
    gi = m.info['grid_shape']
    d = grid_node(m, 0, 0, 0)
    hat = [grid_node(m, 0, 0, k) for k in range(gi[2] + 1)]
    s_hat = np.array([spr.nodal[k, 1] for k in hat])
    out = {
        'case': CASE_ID, 'level': [n_s, n_phi, n_z],
        'n_nodes': model.n_nodes, 'n_elems': model.n_elems,
        'n_dof': model.n_dof, 'n_cells_inplane': n_s * n_phi,
        'method': r.info.get('method'),
        'residual_rel': r.info.get('residual_rel'),
        'node_D': d, 'node_D_xyz': [float(v) for v in model.nodes[d]],
        'sigma_yy_D_spr_Pa': float(spr.nodal[d, 1]),
        'sigma_yy_D_avg_Pa': float(avg.nodal[d, 1]),
        'sigma_yy_D_line_spr_Pa': [float(v) for v in s_hat],
        'D_line_max_rel_spread': float((s_hat.max() - s_hat.min())
                                       / abs(spr.nodal[d, 1])),
        'spr_meta': spr.meta,
    }
    out.update(raw_peaks(model, spr))
    out.update(sure)
    if keep:
        out['_objects'] = (model, m, r, spr, avg)
    return out

"""NAFEMS LE10 — kalın plaka, basınç (V2; V308 FEA3D-F2A kalem 1).

Kaynak: NAFEMS, *The Standard NAFEMS Benchmarks* (TNSB Rev. 3, 1990), LE10 —
**sayfa doğrulanmadı** (birincil kaynak elde yok). Depo künyesi
``docs/tasarim/3b-yol-haritasi/kaynak/KAYNAKLAR.md`` G-15. Vaka tanımı ve
bant RAPOR §A.1'de ölçmeden ÖNCE yazıldı; sabitler oradakiyle aynıdır.

Geometri: eliptik halka çeyreği (``nafems_mesh``), kalınlık 0,6 m,
z ∈ [−0,3; 0,3]. Yük: üst yüze 1 MPa (katıya doğru). Sınır: y = 0 yüzü
u_y = 0; x = 0 yüzü u_x = 0; dış eğri yüz u_x = u_y = 0; dış eğri yüzün
z = 0 çizgisi u_z = 0. Ölçü: σ_yy, D = (2; 0; 0,3).
"""

from __future__ import annotations

from hrma.fea3d.benchmarks.common import raw_peaks, solve_and_recover
from hrma.fea3d.benchmarks.nafems_mesh import (elliptic_annulus_quarter,
                                               grid_node)
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)

__all__ = ['CASE_ID', 'SOURCE', 'E', 'NU', 'THICKNESS', 'PRESSURE',
           'POINT_D', 'REF_SIGMA_YY_D', 'BAND_REL', 'LADDER', 'ACCEPT_LEVEL',
           'GCI_LEVELS', 'build_model', 'solve_level']

CASE_ID = 'NAFEMS_LE10'
SOURCE = ('NAFEMS TNSB Rev. 3 (1990) LE10 — sayfa doğrulanmadı; '
          'KAYNAKLAR.md G-15')
E = 210.0e9           # Pa
NU = 0.3
THICKNESS = 0.6       # m
PRESSURE = 1.0e6      # Pa, üst yüz, katıya doğru
POINT_D = (2.0, 0.0, 0.3)
#: Referans σ_yy(D) [Pa] — basma (RAPOR §A.1: işaret gerekçesi).
REF_SIGMA_YY_D = -5.38e6
#: Kabul: |σ_yy,SPR(D)/REF − 1| ≤ BAND_REL, ACCEPT_LEVEL ağında.
BAND_REL = 0.02
#: Orantılı merdiven [n_s, n_φ, n_z].
LADDER = ((4, 8, 4), (6, 12, 6), (9, 18, 9), (12, 24, 12))
ACCEPT_LEVEL = (12, 24, 12)
GCI_LEVELS = LADDER[1:]


def build_model(n_s, n_phi, n_z, max_nodes=None):
    m = elliptic_annulus_quarter(n_s, n_phi, n_z, -0.5 * THICKNESS,
                                 0.5 * THICKNESS, max_nodes=max_nodes)
    groups = {k: Group(*v) for k, v in m.groups.items()}
    model = Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10', groups=groups,
        materials={'nafems': Material3D(E=E, nu=NU, source=SOURCE)},
        sections={'ALL': 'nafems'},
        bcs=(DisplacementBC('sym_y0', 'N_PLANE_Y0', (1,)),
             DisplacementBC('sym_x0', 'N_PLANE_X0', (0,)),
             DisplacementBC('outer_xy', 'N_OUTER', (0, 1)),
             DisplacementBC('outer_mid_z', 'N_OUTER_MID', (2,))),
        loads=(PressureLoad('top_pressure', 'TOP', PRESSURE),),
        steps=(Step('static', 'static', ('top_pressure',),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(None, None, None),
        inputs=ModelInputs(design_cycles=None),
        mesh_generator=m.generator, mesh_params=m.params)
    return model, m


def solve_level(n_s, n_phi, n_z, keep=False):
    """Bir merdiven seviyesini çözer; ölçüm sözlüğü (``keep`` ise nesneler)."""
    model, m = build_model(n_s, n_phi, n_z)
    r, spr, avg, sure = solve_and_recover(model, E, NU)
    gi = m.info['grid_shape']
    d = grid_node(m, 0, 0, gi[2])
    out = {
        'case': CASE_ID, 'level': [n_s, n_phi, n_z],
        'n_nodes': model.n_nodes, 'n_elems': model.n_elems,
        'n_dof': model.n_dof, 'method': r.info.get('method'),
        'residual_rel': r.info.get('residual_rel'),
        'node_D': d, 'node_D_xyz': [float(v) for v in model.nodes[d]],
        'sigma_yy_D_spr_Pa': float(spr.nodal[d, 1]),
        'sigma_yy_D_avg_Pa': float(avg.nodal[d, 1]),
        'spr_meta': spr.meta,
    }
    out.update(raw_peaks(model, spr))
    out.update(sure)
    if keep:
        out['_objects'] = (model, m, r, spr, avg)
    return out

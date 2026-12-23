"""V308 FEA3D-F1C kalem 2 — genel bağ MPC (``Equation``) vakaları: TEK tanım.

Test (``test_genel_bag.py``) ve ölçüm betiği
(``docs/scofield/raw/OH/V308/fea3d-f1c/olcum/k2_genel_bag_olcum.py``)
buradan okur. Bantlar RAPOR "Bantlar — kalem 2" (commit e6c689c52, ölçmeden
ÖNCE); burada AYNEN durur, gevşetilmez.

Malzeme ve ölçüler DOĞRULAMA GİRDİSİdir (hüküm değil): çelik E = 200 GPa,
ν = 0,3 (F1b-2 ile aynı). Tam çözüm doğrusal alan olduğu için düz kenarlı
tet10 onu tam temsil eder.
"""

import numpy as np

from hrma.fea3d.constraints3d import (coupling_equation, tie_equation,
                                      tie_pairs_by_geometry)
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.mesh_primitives import structured_box
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, NodalForceLoad,
                              PressureLoad, Step)
from hrma.fea3d.recovery3d import recover_stresses

E = 200.0e9
NU = 0.30
A = 4.0e-3           # çeyrek kutu kenarı [m]
L1 = 20.0e-3         # alt kutu boyu [m]
L2 = 20.0e-3         # üst kutu boyu [m]
L_TEK = 40.0e-3      # B2 tek kutu boyu [m]
P_CEKME = -10.0e6    # [Pa]; negatif basınç = çekme (t = −p·n_dış)
F_REF = 1.0e3        # [N], B2 referans düğüm kuvveti
#: Ön kayıtlı bantlar (RAPOR, commit e6c689c52).
BANT = {'kesin': 1e-8, 'esdeger': 1e-12, 'ccx_D': 2e-6, 'ccx_G': 2e-6}


def _birlestir(parcalar):
    """Ayrı kutu ağlarını (düğüm paylaşmadan) tek düğüm/eleman dizisine
    koyar; gruplar parça önekiyle (``A_``/``B_``) taşınır."""
    X, Ee, gr = [], [], {}
    taban_d = taban_e = 0
    for onek, m in parcalar:
        X.append(m.nodes)
        Ee.append(m.elems + taban_d)
        for ad, (tur, ids) in m.groups.items():
            ids = np.asarray(ids)
            if tur == 'node':
                ids = ids + taban_d
            elif tur == 'element':
                ids = ids + taban_e
            else:
                ids = ids + np.array([taban_e, 0])
            gr[f'{onek}{ad}'] = (tur, ids)
        taban_d += m.nodes.shape[0]
        taban_e += m.elems.shape[0]
    return np.concatenate(X), np.concatenate(Ee), gr


def _model(nodes, elems, gruplar, bcs, loads, mpcs, adim_yuk, generator,
           params):
    return Model3D(
        nodes=nodes, elements=elems, element_type='tet10',
        groups={k: Group(*v) for k, v in gruplar.items()},
        materials={'celik': Material3D(E=E, nu=NU,
                                       source='F1C kalem 2 doğrulama girdisi')},
        sections={'ALL': 'celik'}, bcs=tuple(bcs), loads=tuple(loads),
        mpcs=tuple(mpcs),
        steps=(Step('statik', 'static', tuple(adim_yuk),
                    ('displacement', 'stress')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=generator, mesh_params=params)


def vaka_b1_bag():
    """İki ayrı kutu üst üste, ara yüz u_a = u_b ile bağlı; üstte çekme."""
    a = structured_box(A, A, L1, 2, 2, 4, kuhn='mirror')
    b = structured_box(A, A, L2, 2, 2, 4, origin=(0.0, 0.0, L1),
                       kuhn='mirror')
    X, Ee, gr = _birlestir((('A_', a), ('B_', b)))
    gr['ALL'] = ('element', np.arange(Ee.shape[0]))
    for ad in ('N_X0', 'N_Y0'):
        gr[ad] = ('node', np.concatenate([gr['A_' + ad][1], gr['B_' + ad][1]]))
    ciftler = tie_pairs_by_geometry(X, gr['A_N_Z1'][1], gr['B_N_Z0'][1])
    model = _model(
        X, Ee, gr,
        bcs=(DisplacementBC('x0', 'N_X0', (0,)),
             DisplacementBC('y0', 'N_Y0', (1,)),
             DisplacementBC('z0', 'A_N_Z0', (2,))),
        loads=(PressureLoad('cekme', 'B_Z1', P_CEKME),),
        mpcs=(tie_equation('bag', ciftler),), adim_yuk=('cekme',),
        generator='tests.fea3d.genel_bag_vakalari.vaka_b1_bag',
        params={'a': A, 'L1': L1, 'L2': L2, 'n': [2, 2, 4], 'kuhn': 'mirror'})
    return model, ciftler


def vaka_b2_rijit_yuz():
    """Tek kutu; üst yüz u_z'si referans düğüme bağlı, kuvvet yalnız ona."""
    m = structured_box(A, A, L_TEK, 2, 2, 8, kuhn='mirror')
    gr = dict(m.groups)
    ust = np.asarray(m.groups['N_Z1'][1])
    X = m.nodes
    # referans: üst yüzün (x, y) = (A, A) köşesi (tamsayı indeksten tek)
    ref = int(ust[np.argmax(X[ust, 0] + X[ust, 1])])
    gr['N_REF'] = ('node', np.array([ref]))
    model = _model(
        X, m.elems, gr,
        bcs=(DisplacementBC('x0', 'N_X0', (0,)),
             DisplacementBC('y0', 'N_Y0', (1,)),
             DisplacementBC('z0', 'N_Z0', (2,))),
        loads=(NodalForceLoad('F', 'N_REF', [0.0, 0.0, F_REF]),),
        mpcs=(coupling_equation('rijit_yuz', ref, ust, (2,)),),
        adim_yuk=('F',), generator=m.generator, params=m.params)
    return model, ref


def gauss(model, u):
    _, idx = model.element_materials()
    return recover_stresses(model.nodes, model.elements, u,
                            elasticity_matrix(E, NU)[None], idx,
                            method='average').gauss


def olc_b1(model, r):
    s = gauss(model, r.displacement)
    p = -P_CEKME
    diger = np.delete(s, 2, axis=2)
    ust = model.groups['B_N_Z1'].ids
    return {
        'sigma_zz_rel': float(abs(s[:, :, 2] / p - 1.0).max()),
        'diger_bilesen_rel': float(abs(diger).max() / p),
        'u_z_ust_rel': float(abs(r.displacement[ust, 2] /
                                 (p * (L1 + L2) / E) - 1.0).max()),
        'constraint_residual_max': r.info['mpc']['constraint_residual_max'],
        'n_dof': model.n_dof, 'method': r.info['method']}


def olc_b2(model, r, ref):
    s = gauss(model, r.displacement)
    sig = F_REF / (A * A)
    diger = np.delete(s, 2, axis=2)
    return {
        'sigma_zz_rel': float(abs(s[:, :, 2] / sig - 1.0).max()),
        'diger_bilesen_rel': float(abs(diger).max() / sig),
        'u_z_ref_rel': float(abs(r.displacement[ref, 2] /
                                 (F_REF * L_TEK / (E * A * A)) - 1.0)),
        'tepki_z_rel': float(abs(r.reaction[:, 2].sum() + F_REF) / F_REF),
        'n_dof': model.n_dof, 'method': r.info['method']}

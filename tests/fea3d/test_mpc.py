"""V308 FEA3D kalem 3 — MPC katmanı (``hrma.fea3d.constraints3d``).

Yöntem: master-slave eleme (beyanlı gerekçe modül notunda). Bekçiler:
* eleme birimi: zincir, sabit DOF'lu kısıt (homojen olmayan g), tutarlı
  fazlalık, çelişki, bileşen tavanı;
* ayna MPC ↔ ``DisplacementBC`` (eksen hizalı) ve EĞİK ayna MPC ↔ döndürülmüş
  ağdaki BC çözümü (çözücü hassasiyetinde);
* MPC'li rijit mod kapısı: üç ayna düzlemi altı modu kaldırır (kesin tek
  eksenli gerilme), iki ayna düzlemi bir modu serbest bırakır, çevrimsel
  kısıt eksen etrafındaki dönmeyi serbest bırakır;
* geometri kapıları (düzlem dışı düğüm, ters dönme yönü), ön yük reddi.
"""

import math

import numpy as np
import pytest

from tests.support.esikler import PLATFORM_GURULTU_TABANI_REL
import scipy.sparse as sp

from hrma.fea3d import constraints3d as c3
from hrma.fea3d import solve3d
from hrma.fea3d.constraints3d import (ConstraintRows, MPCError,
                                      cyclic_pairs_by_geometry, eliminate,
                                      rotation_matrix)
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.mesh_primitives import structured_box
from hrma.fea3d.model import (CyclicSymmetry, DisplacementBC, Group,
                              Material3D, MirrorSymmetry, Model3D,
                              ModelInputs, ModelMeta, PressureLoad,
                              Pretension, Step)
from hrma.fea3d.recovery3d import recover_stresses
from hrma.fea3d.solve3d import SolverError, solve_static
from tests.fea3d import lame_v1 as v1

E_T, NU_T, P_T = 200e9, 0.3, 1.0e6


def _satir(n, satirlar, b=None):
    s, c, v = [], [], []
    for i, terimler in enumerate(satirlar):
        for j, a in terimler:
            s.append(i)
            c.append(j)
            v.append(a)
    C = sp.coo_matrix((v, (s, c)), shape=(len(satirlar), n))
    return ConstraintRows(C, np.zeros(len(satirlar)) if b is None else b,
                          [f'r{i}' for i in range(len(satirlar))])


class TestEleme:
    def test_zincir(self):
        rows = _satir(6, [[(0, 1.0), (1, -1.0)], [(1, 1.0), (2, -1.0)]])
        T, g, bag, bilgi = eliminate(6, np.zeros(0, np.int64), np.zeros(0),
                                     rows)
        assert bilgi['n_slaves'] == 2 and T.shape == (6, 4)
        u = T @ np.arange(1.0, 5.0) + g
        assert u[0] == pytest.approx(u[1], abs=1e-15)
        assert u[1] == pytest.approx(u[2], abs=1e-15)
        assert abs(rows.C @ u).max() < 1e-14

    def test_sabit_dof_kisitta_homojen_olmayan_g(self):
        rows = _satir(4, [[(0, 1.0), (1, -1.0)]])
        T, g, bag, _ = eliminate(4, np.array([0]), np.array([1e-3]), rows)
        assert 0 not in bag and 1 not in bag
        u = T @ np.ones(T.shape[1]) + g
        # Çıplak literal çapası platform gürültü tabanında (tek kaynak:
        # tests/support/esikler.py; test_d20 TestP13B307 kuralı).
        assert u[1] == pytest.approx(1e-3, rel=PLATFORM_GURULTU_TABANI_REL)

    def test_tutarli_fazlalik_sayilir(self):
        rows = _satir(3, [[(0, 1.0), (1, -1.0)], [(0, 2.0), (1, -2.0)]])
        _, _, _, bilgi = eliminate(3, np.zeros(0, np.int64), np.zeros(0), rows)
        assert bilgi['n_slaves'] == 1 and bilgi['n_redundant_rows'] == 1

    def test_celisen_kisit_reddedilir(self):
        rows = _satir(3, [[(0, 1.0), (1, -1.0)]])
        with pytest.raises(MPCError, match='çelişen'):
            eliminate(3, np.array([0, 1]), np.array([0.0, 1e-3]), rows)

    def test_bilesen_tavani(self, monkeypatch):
        monkeypatch.setattr(c3, 'MPC_COMPONENT_MAX_DOF', 2)
        rows = _satir(4, [[(0, 1.0), (1, -1.0)], [(1, 1.0), (2, -1.0)]])
        with pytest.raises(MPCError, match='tavan'):
            eliminate(4, np.zeros(0, np.int64), np.zeros(0), rows)

    def test_dondurme_matrisi(self):
        R = rotation_matrix([0, 0, 2.0], math.pi / 6)
        assert R @ np.array([1.0, 0, 0]) == pytest.approx(
            [math.cos(math.pi / 6), math.sin(math.pi / 6), 0.0], abs=1e-15)
        assert R @ R.T == pytest.approx(np.eye(3), abs=1e-15)


def _coz_spr(model):
    r = solve_static(model)
    _, idx = model.element_materials()
    alan = recover_stresses(model.nodes, model.elements, r.displacement,
                            elasticity_matrix(v1.E, v1.NU)[None], idx,
                            method='spr')
    return r, alan


class TestAyna:
    N = (2, 6, 6)

    def test_eksen_hizali_ayna_mpc_bc_ile_ayni(self):
        bc, _ = v1.model_kur_sektor(*self.N, math.pi / 2, kip='mirror_bc')
        mpc, _ = v1.model_kur_sektor(*self.N, math.pi / 2, kip='mirror_mpc')
        r0 = solve_static(bc)
        r1 = solve_static(mpc)
        assert r1.info['mpc']['method'] == 'master_slave_elimination'
        assert r1.info['mpc']['n_slaves'] > 0
        fark = abs(r1.displacement - r0.displacement).max()
        assert fark <= 1e-11 * abs(r0.displacement).max()

    def test_egik_ayna_dondurulmus_cozumle_ayni(self):
        """θ0 = 20° döndürülmüş çeyrek, iki EĞİK ayna düzlemi (her satır iki
        DOF'a dokunur) — θ0 = 0 BC çözümünün döndürülmüşü olmalı."""
        bc, _ = v1.model_kur_sektor(*self.N, math.pi / 2, kip='mirror_bc')
        egik, _ = v1.model_kur_sektor(*self.N, math.pi / 2,
                                      theta0=math.radians(20.0),
                                      kip='mirror_mpc')
        r0 = solve_static(bc)
        r1 = solve_static(egik)
        u0 = np.stack(v1.silindirsel_yer_degistirme(bc.nodes, r0.displacement))
        u1 = np.stack(v1.silindirsel_yer_degistirme(egik.nodes,
                                                    r1.displacement))
        assert abs(u1 - u0).max() <= 1e-10 * abs(u0).max()

    def test_cg_yolu_superlu_ile_ayni(self, monkeypatch):
        mpc, _ = v1.model_kur_sektor(*self.N, math.pi / 2,
                                     theta0=math.radians(20.0),
                                     kip='mirror_mpc')
        r0 = solve_static(mpc)
        monkeypatch.setitem(solve3d.SOLVER_MAX_DOF, 'superlu', 1)
        r1 = solve_static(mpc)
        assert (r0.info['method'], r1.info['method']) == ('superlu',
                                                          'cg_jacobi')
        fark = abs(r1.displacement - r0.displacement).max()
        assert fark <= 1e-8 * abs(r0.displacement).max()
        assert r1.info['mpc']['constraint_residual_max'] <= \
            c3.MPC_RESIDUAL_TOL * abs(r1.displacement).max()

    def test_duzlem_disi_dugum_reddedilir(self):
        m = structured_box(0.1, 0.1, 0.1, 1, 1, 1)
        model = _kutu(m, mpcs=(MirrorSymmetry('a', 'N_X1', [0, 0, 0],
                                              [1, 0, 0]),),
                      bcs=(DisplacementBC('t', 'N_X0', (0, 1, 2)),))
        with pytest.raises(MPCError, match='düzleminde değil'):
            solve_static(model)


def _kutu(m, bcs=(), mpcs=(), yuk=True):
    g = {k: Group(*v) for k, v in m.groups.items()}
    return Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10', groups=g,
        materials={'c': Material3D(E=E_T, nu=NU_T, source='test')},
        sections={'ALL': 'c'}, bcs=bcs, mpcs=mpcs,
        loads=(PressureLoad('p', 'X1', P_T),) if yuk else (),
        steps=(Step('s', 'static', ('p',) if yuk else (),
                    ('displacement',)),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=m.generator, mesh_params=m.params)


def _uc_ayna(eksenler):
    adlar = {0: 'N_X0', 1: 'N_Y0', 2: 'N_Z0'}
    return tuple(MirrorSymmetry(f'ayna{e}', adlar[e], [0, 0, 0],
                                np.eye(3)[e]) for e in eksenler)


class TestRijitModKapisi:
    def test_uc_ayna_alti_modu_kaldirir_kesin_tek_eksen(self):
        """BC yok; X0/Y0/Z0 ayna düzlemleri 6 modu kaldırır. X1'de p →
        σ_xx = −p, diğerleri 0 (doğrusal alan; tet10 kesin)."""
        m = structured_box(0.1, 0.1, 0.1, 2, 2, 2)
        model = _kutu(m, mpcs=_uc_ayna((0, 1, 2)))
        r = solve_static(model)
        assert r.info['n_fixed'] == 0
        _, idx = model.element_materials()
        alan = recover_stresses(model.nodes, model.elements, r.displacement,
                                elasticity_matrix(E_T, NU_T)[None], idx,
                                method='average')
        beklenen = np.array([-P_T, 0, 0, 0, 0, 0])
        assert abs(alan.gauss - beklenen).max() <= 1e-9 * P_T
        # u_x(x) = −p x / E — kesin
        X = model.nodes
        assert r.displacement[:, 0] == pytest.approx(-P_T * X[:, 0] / E_T,
                                                     abs=1e-12 * 0.1 * P_T / E_T)

    def test_iki_ayna_bir_mod_serbest(self):
        m = structured_box(0.1, 0.1, 0.1, 1, 1, 1)
        model = _kutu(m, mpcs=_uc_ayna((0, 1)))
        with pytest.raises(SolverError, match='1 rijit cisim modu serbest'):
            solve_static(model)

    def test_cevrimsel_eksen_donmesini_birakir(self):
        model, m = v1.model_kur_sektor(1, 2, 2, math.pi / 6, kip='cyclic')
        donmesiz = Model3D(
            nodes=model.nodes, elements=model.elements, element_type='tet10',
            groups=model.groups, materials=model.materials,
            sections=model.sections, bcs=model.bcs, loads=model.loads,
            mpcs=tuple(x for x in model.mpcs if x.name != 'donme'),
            steps=model.steps, meta=model.meta, inputs=model.inputs,
            mesh_generator=model.mesh_generator, mesh_params=model.mesh_params)
        with pytest.raises(SolverError, match='1 rijit cisim modu serbest'):
            solve_static(donmesiz)
        assert solve_static(model).info['mpc']['n_slaves'] > 0


class TestGeometriVeKapsam:
    def test_ters_donme_yonu_adli(self):
        model, m = v1.model_kur_sektor(1, 2, 2, math.pi / 6, kip='cyclic')
        cyc = model.mpcs[0]
        ters = CyclicSymmetry('cevrimsel', cyc.pairs[:, ::-1], cyc.n_sectors,
                              cyc.axis_point, cyc.axis_direction)
        yeni = Model3D(
            nodes=model.nodes, elements=model.elements, element_type='tet10',
            groups=model.groups, materials=model.materials,
            sections=model.sections, bcs=model.bcs, loads=model.loads,
            mpcs=(ters,) + model.mpcs[1:], steps=model.steps, meta=model.meta,
            inputs=model.inputs, mesh_generator=model.mesh_generator,
            mesh_params=model.mesh_params)
        with pytest.raises(MPCError, match='TERS'):
            solve_static(yeni)

    def test_geometrik_eslesme_indeks_eslesmesiyle_ayni(self):
        model, m = v1.model_kur_sektor(2, 3, 2, math.pi / 4, kip='cyclic')
        a, b = m.groups['N_SYM_A'][1], m.groups['N_SYM_B'][1]
        # yapısal ağda SYM_A ve SYM_B aynı (i, k) sırasıyla numaralı
        assert np.array_equal(model.mpcs[0].pairs, np.stack([a, b], axis=1))

    def test_eslesmeyen_kume_reddedilir(self):
        _, m = v1.model_kur_sektor(2, 3, 2, math.pi / 4, kip='cyclic')
        a, b = m.groups['N_SYM_A'][1], m.groups['N_SYM_B'][1]
        with pytest.raises(MPCError):
            cyclic_pairs_by_geometry(m.nodes, a, b, 6, [0, 0, 0], [0, 0, 1])
        with pytest.raises(MPCError):
            cyclic_pairs_by_geometry(m.nodes, a, b[:-1], 8, [0, 0, 0],
                                     [0, 0, 1])

    def test_on_yuk_reddedilir(self):
        # V308 FEA3D-F1B2: ön yük artık destekli; DIŞ yüzdeki kesit (B
        # yanında eleman yok) adıyla reddedilir (eski beklenti: 'F1b-2').
        from hrma.fea3d.pretension3d import PretensionError
        m = structured_box(0.1, 0.1, 0.1, 1, 1, 1)
        model = _kutu(m, bcs=(DisplacementBC('t', 'N_X0', (0, 1, 2)),),
                      mpcs=(Pretension('on', 'X1', 'force', 1e3),))
        with pytest.raises(PretensionError, match='dış yüz'):
            solve_static(model)

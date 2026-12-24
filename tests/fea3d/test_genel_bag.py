"""V308 FEA3D-F1C kalem 2 — genel bağ MPC türü ``Equation`` (ccx ``*EQUATION``).

Vakalar ve bantlar ``genel_bag_vakalari`` (TEK tanım; bantlar RAPOR
"Bantlar — kalem 2", ölçmeden ÖNCE commit e6c689c52):
B1 iki kutu bağı, B2 rijit yüz bağı (kesin 1e-8), B3 ``plane_equation`` ⟷
``MirrorSymmetry`` (1e-12), B4 ccx ikinci yol (2e-6; ccx yoksa ATLANIR).
"""

import dataclasses
import math

import numpy as np
import pytest

from hrma.fea3d import binaries, ccx_run
from hrma.fea3d.constraints3d import (MPCError, coupling_equation,
                                      plane_equation, tie_equation,
                                      tie_pairs_by_geometry)
from hrma.fea3d.contact3d import solve_static_general
from hrma.fea3d.inp3d import render_inp, write_inp
from hrma.fea3d.mesh_primitives import structured_box
from hrma.fea3d.model import (Equation, Group, Model3DError, MirrorSymmetry,
                              Pretension)
from hrma.fea3d.solve3d import solve_static
from tests.fea3d import genel_bag_vakalari as gb
from tests.fea3d import lame_v1 as v1

_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)
ccx_gerekli = pytest.mark.skipif(
    _CCX['status'] != 'available',
    reason=f'CalculiX 2.23 bu ortamda yok ({_CCX["reason"]}); ikinci yol '
           'yalnız ccx kurulu makinede koşar')
K = gb.BANT['kesin']


class TestSozlesme:
    def test_tek_terimli_satir_reddedilir(self):
        with pytest.raises(Model3DError, match='tek terimli'):
            Equation('e', [[0]], [[0]], [[1.0]])

    def test_yinelenen_terim_reddedilir(self):
        with pytest.raises(Model3DError, match='iki kez'):
            Equation('e', [[3, 3]], [[1, 1]], [[1.0, -1.0]])

    def test_sifir_katsayili_satir_reddedilir(self):
        with pytest.raises(Model3DError, match='en az iki terim'):
            Equation('e', [[0, 1]], [[0, 0]], [[1.0, 0.0]])

    def test_dof_ve_sonluluk(self):
        with pytest.raises(Model3DError, match='dofs'):
            Equation('e', [[0, 1]], [[0, 3]], [[1.0, -1.0]])
        with pytest.raises(Model3DError, match='sonlu'):
            Equation('e', [[0, 1]], [[0, 0]], [[1.0, np.nan]])
        with pytest.raises(Model3DError, match='tamsayı'):
            Equation('e', [[0.0, 1.0]], [[0, 0]], [[1.0, -1.0]])

    def test_aralik_disi_dugum_modelde(self):
        model, _ = gb.vaka_b1_bag()
        with pytest.raises(Model3DError, match='aralık dışı'):
            dataclasses.replace(model, mpcs=(tie_equation(
                'bag', [[0, model.n_nodes]]),))

    def test_kurucular(self):
        e = tie_equation('t', [[1, 2], [3, 4]], (0, 2))
        assert e.nodes.tolist() == [[1, 2], [1, 2], [3, 4], [3, 4]]
        assert e.dofs.tolist() == [[0, 0], [2, 2], [0, 0], [2, 2]]
        assert np.array_equal(e.coefficients, np.tile([1.0, -1.0], (4, 1)))
        c = coupling_equation('c', 5, [5, 6, 7], (2,))
        assert c.nodes.tolist() == [[6, 5], [7, 5]]       # ref kendisi yok
        p = plane_equation('p', [9], [0.0, 3.0, 4.0])
        assert p.dofs.tolist() == [[1, 2]]
        assert np.allclose(p.coefficients, [[0.6, 0.8]])
        with pytest.raises(MPCError, match='tek bileşen'):
            plane_equation('p', [9], [0.0, 0.0, 1.0])

    def test_geometrik_eslesme_birebir(self):
        m = structured_box(1.0, 1.0, 1.0, 1, 1, 1)
        X = np.concatenate([m.nodes, m.nodes + [0, 0, 1e-3]])
        a = np.asarray(m.groups['N_Z1'][1])
        with pytest.raises(MPCError, match='çakışık eşi yok'):
            tie_pairs_by_geometry(X, a, a + m.nodes.shape[0])


@pytest.fixture(scope='module')
def b1():
    model, ciftler = gb.vaka_b1_bag()
    return model, ciftler, solve_static(model)


class TestAnalitikKesin:
    def test_B1_iki_kutu_bagi(self, b1):
        model, ciftler, r = b1
        o = gb.olc_b1(model, r)
        assert r.info['mpc']['sources'] == ['bag']
        assert o['sigma_zz_rel'] <= K, o
        assert o['diger_bilesen_rel'] <= K, o
        assert o['u_z_ust_rel'] <= K, o
        # bağlı çiftler aynı yer değiştirme (kalıntı kapısı)
        u = r.displacement
        assert abs(u[ciftler[:, 0]] - u[ciftler[:, 1]]).max() <= \
            1e-10 * abs(u).max()

    def test_B1_bagsiz_model_tekil(self, b1):
        """Bağ kaldırılınca üst kutu serbest: rijit mod kapısı adıyla."""
        from hrma.fea3d.solve3d import SolverError
        model, _, _ = b1
        with pytest.raises(SolverError, match='rijit'):
            solve_static(dataclasses.replace(model, mpcs=()))

    def test_B2_rijit_yuz_bagi(self):
        model, ref = gb.vaka_b2_rijit_yuz()
        r = solve_static(model)
        o = gb.olc_b2(model, r, ref)
        assert o['sigma_zz_rel'] <= K, o
        assert o['diger_bilesen_rel'] <= K, o
        assert o['u_z_ref_rel'] <= K, o
        ust = model.groups['N_Z1'].ids
        assert np.ptp(r.displacement[ust, 2]) <= 1e-12 * abs(
            r.displacement[ref, 2])

    def test_B3_plane_equation_ayna_ile_ayni(self):
        model, _ = v1.model_kur_sektor(2, 4, 4, math.pi / 2,
                                       theta0=math.radians(20.0),
                                       kip='mirror_mpc', kuhn='mirror')
        esdeger = []
        for m in model.mpcs:
            assert isinstance(m, MirrorSymmetry)
            esdeger.append(plane_equation(m.name, model.groups[
                m.node_group].ids, m.plane_normal))
        r0 = solve_static(model)
        r1 = solve_static(dataclasses.replace(model, mpcs=tuple(esdeger)))
        fark = abs(r1.displacement - r0.displacement).max()
        assert fark <= gb.BANT['esdeger'] * abs(r0.displacement).max()

    def test_genel_yol_ayni(self, b1):
        """``contact3d.solve_static_general`` aynı sonucu verir."""
        model, _, r = b1
        r2 = solve_static_general(model)
        assert abs(r2.displacement - r.displacement).max() <= \
            1e-12 * abs(r.displacement).max()


class TestKapilar:
    def test_on_yuk_kesitine_degen_bag_reddedilir(self, b1):
        model, ciftler, _ = b1
        # kesit: alt kutunun z = L1/2 düzlemindeki yüzleri (A yanı alt)
        X, E = model.nodes, model.elements
        from hrma.mesh.topology import TET_FACES
        yuz = []
        alt = model.groups['A_ALL'].ids
        for e in alt:
            for f, k in enumerate(TET_FACES):
                z = X[E[e, list(k)], 2]
                if np.allclose(z, gb.L1 / 2.0) and \
                        X[E[e, :4], 2].mean() < gb.L1 / 2.0:
                    yuz.append((e, f))
        gr = dict(model.groups)
        gr['KESIT'] = Group('face', np.array(yuz))
        kesit_dugum = np.unique(E[np.array(yuz)[:, 0]][:, :4][
            np.isclose(X[E[np.array(yuz)[:, 0]][:, :4], 2], gb.L1 / 2.0)])
        bag2 = tie_equation('kesite_bag', [[int(kesit_dugum[0]),
                                            int(ciftler[0, 0])]], (0,))
        m2 = dataclasses.replace(
            model, groups=gr,
            mpcs=model.mpcs + (bag2, Pretension('on', 'KESIT', 'force',
                                                1.0)))
        with pytest.raises(MPCError, match='ön yük kesiti'):
            solve_static_general(m2)


class TestInpVeCcx:
    def test_inp_equation_yazilir(self, b1):
        model, ciftler, _ = b1
        deck = render_inp(model)
        metin = deck.text
        assert '*EQUATION' in metin
        # ara yüzde z DOF'u hiçbir yerde sabit değil → çift başına en az
        # bir denklem (x/y'si simetri düzleminde sabit olanlar elenir)
        assert deck.info['n_equations'] >= len(ciftler)

    @ccx_gerekli
    def test_B4_ccx_ikinci_yol(self, b1, tmp_path):
        model, _, r = b1
        write_inp(model, str(tmp_path), 'B1')
        bilgi = ccx_run.run_ccx(str(tmp_path), 'B1')
        U, S = ccx_run.read_dat(bilgi['dat'], model.n_nodes, model.n_elems)
        u = r.displacement
        D = abs(U - u).max() / abs(u).max()
        sg = gb.gauss(model, u).mean(axis=1)
        G = abs(S.mean(axis=1) - sg).max() / abs(sg).max()
        assert D <= gb.BANT['ccx_D'], D
        assert G <= gb.BANT['ccx_G'], G

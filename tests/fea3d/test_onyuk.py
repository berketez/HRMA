"""V308 FEA3D-F1B2 kalem 1 + 3(a) — cıvata ön yük kesiti (``pretension3d``).

Bantlar RAPOR §3'te ölçmeden önce yazıldı (``civata_vakalari.BANT``).
Bekçiler: kuvvet / yer değiştirme kipi tek eksenli kesin çözüm (a′), eğri
ağda ön yüklü ↔ eşdeğer ön yüksüz çözüm, rijit mod kapısının kesit DOF'unu
tanıması, geometri/topoloji kapıları, kesit düğümünde belirsiz kısıt reddi.
"""

import numpy as np
import pytest

from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.model import (DisplacementBC, Group, Model3D, NodalForceLoad,
                              Pretension, Step)
from hrma.fea3d.pretension3d import PRETENSION_METHOD, PretensionError
from hrma.fea3d.recovery3d import gauss_stresses
from hrma.fea3d.solve3d import SolverError, solve_static
from tests.fea3d import civata_vakalari as cv

KESIN = cv.BANT['kesin']


def _gerilme(model, r):
    anahtar, idx = model.element_materials()
    D = np.stack([elasticity_matrix(model.materials[a].E,
                                    model.materials[a].nu) for a in anahtar])
    A = r.info.get('augmented')
    X, E, U = ((A['nodes'], A['elements'], A['displacement']) if A else
               (model.nodes, model.elements, r.displacement))
    return gauss_stresses(X, E, U, D, idx)[0].reshape(-1, 6)


def _yeniden(model, **degis):
    alan = dict(nodes=model.nodes, elements=model.elements,
                element_type='tet10', groups=dict(model.groups),
                materials=dict(model.materials),
                sections=dict(model.sections), steps=model.steps,
                meta=model.meta, inputs=model.inputs,
                mesh_generator=model.mesh_generator,
                mesh_params=model.mesh_params, bcs=model.bcs,
                loads=model.loads, mpcs=model.mpcs, gaps=model.gaps)
    alan.update(degis)
    return Model3D(**alan)


class TestTekEksenli:
    def test_kuvvet_kipi_a1_a2(self):
        m, ek = cv.vaka_a('force')
        r = solve_static(m)
        p = r.info['pretension']['onyuk']
        assert p['method'] == PRETENSION_METHOD and p['mode'] == 'force'
        sig = ek['value'] / ek['A_h']
        S = _gerilme(m, r)
        assert np.max(np.abs(S[:, 2] / sig - 1.0)) <= KESIN
        assert np.max(np.abs(S[:, [0, 1, 3, 4, 5]])) / sig <= KESIN
        assert abs(p['section_force'] / ek['value'] - 1.0) <= KESIN
        s_bek = ek['value'] * ek['L'] / (ek['E'] * ek['A_h'])
        assert abs(p['shortening'] / s_bek - 1.0) <= KESIN
        assert p['normal'] == pytest.approx([0.0, 0.0, -1.0], abs=1e-15)

    def test_yer_degistirme_kipi_a3(self):
        m, ek = cv.vaka_a('displacement')
        r = solve_static(m)
        p = r.info['pretension']['onyuk']
        assert p['mode'] == 'displacement'
        sig = ek['E'] * ek['value'] / ek['L']
        S = _gerilme(m, r)
        assert abs(p['shortening'] / ek['value'] - 1.0) <= KESIN
        assert np.max(np.abs(S[:, 2] / sig - 1.0)) <= KESIN
        assert abs(p['section_force'] / (sig * ek['A_h']) - 1.0) <= KESIN

    def test_kopyalar_bag_ile(self):
        """u_A = u_B + n·s: kopyanın teğet bileşeni asılla aynı, normal
        bileşeni s kadar farklı; teğet BC (simetri) asıldan kopyaya geçer."""
        m, ek = cv.vaka_a('force')
        r = solve_static(m)
        A = r.info['augmented']
        p = r.info['pretension']['onyuk']
        from hrma.fea3d.surface import face_node_ids
        N0 = m.n_nodes
        kopya = np.arange(N0, A['nodes'].shape[0])
        cut = np.unique(face_node_ids(m.elements, m.groups['KESIT'].ids))
        assert cut.size == kopya.size == p['n_section_nodes']
        assert np.array_equal(A['nodes'][kopya], m.nodes[cut])
        uA = A['displacement'][kopya]
        uB = A['displacement'][cut]
        n = np.array(p['normal'])
        fark = uA - uB - p['shortening'] * n
        assert np.max(np.abs(fark)) <= 1e-12 * p['shortening']

    def test_silindir_onyuklu_esdeger_onyuksuz(self):
        """Eğri ağda (yama testini tam geçmeyen) ön yüklü çözüm, kısalmanın
        uçtan verildiği eşdeğer ön yüksüz çözümle aynı gerilmeyi verir."""
        m1, ek = cv.vaka_a('displacement', geometri='silindir')
        m0, _ = cv.vaka_a('displacement', geometri='silindir', onyuk=False,
                          uc_d=cv.A_D)
        S1 = _gerilme(m1, solve_static(m1))
        S0 = _gerilme(m0, solve_static(m0))
        sig = ek['E'] * cv.A_D / ek['L']
        assert np.max(np.abs(S1 - S0)) / sig <= KESIN


class TestKapilar:
    def test_rijit_mod_kapisi_kesit_dofunu_tanir(self):
        """Kuvvet kipinde üst yarı başka yerden tutulmuyorsa (s ile birlikte
        ötelenir) kapı adıyla durdurur."""
        m, _ = cv.vaka_a('force', ust_tutulu=False)
        with pytest.raises(SolverError, match='ön yük kısalma DOF'):
            solve_static(m)

    def test_yer_degistirme_kipinde_serbest_ust_kabul(self):
        """s verilince üst yarı bağla tutulur: gerilmesiz rijit kayma."""
        m, ek = cv.vaka_a('displacement', ust_tutulu=False)
        r = solve_static(m)
        sig = ek['E'] * ek['value'] / ek['L']
        assert np.max(np.abs(_gerilme(m, r))) <= KESIN * sig
        assert abs(r.info['pretension']['onyuk']['section_force']) <= \
            KESIN * sig * ek['A_h']

    def test_kesit_kuvveti_denge_kapisi(self, monkeypatch):
        """Kuvvet kipinde T ≠ F_i ise sonuç yayımlanmaz (adlı hata)."""
        from hrma.fea3d import pretension3d as pt
        m, _ = cv.vaka_a('force')
        gercek = pt.section_forces
        monkeypatch.setattr(pt, 'section_forces',
                            lambda pm, r: gercek(pm, r) * (1.0 + 1e-3))
        with pytest.raises(PretensionError, match='denge kapısı'):
            solve_static(m)

    def test_dis_yuz_reddedilir(self):
        m, _ = cv.vaka_a('force')
        m = _yeniden(m, mpcs=(Pretension('onyuk', 'Z1', 'force', 1e3),))
        with pytest.raises(PretensionError, match='dış yüz'):
            solve_static(m)

    def test_ayirmayan_kesit_reddedilir(self):
        m, _ = cv.vaka_a('force')
        g = dict(m.groups)
        g['YARIM'] = Group('face', m.groups['KESIT'].ids[:2])
        m = _yeniden(m, groups=g,
                     mpcs=(Pretension('onyuk', 'YARIM', 'force', 1e3),))
        with pytest.raises(PretensionError, match='ikiye ayırmıyor'):
            solve_static(m)

    def test_duzlemsel_olmayan_kesit_reddedilir(self):
        m, _ = cv.vaka_a('force')
        ceyrek = cv.kesit_yuzleri(m.nodes, m.elements, cv.A_L / 4.0)
        g = dict(m.groups)
        g['IKI'] = Group('face', np.vstack([m.groups['KESIT'].ids,
                                            ceyrek]))
        m = _yeniden(m, groups=g,
                     mpcs=(Pretension('onyuk', 'IKI', 'force', 1e3),))
        with pytest.raises(PretensionError, match='düzlemde değil'):
            solve_static(m)

    def test_iki_yanli_yuz_reddedilir(self):
        m, _ = cv.vaka_a('force')
        alt = cv.kesit_yuzleri(m.nodes, m.elements, cv.A_L / 2.0, ust=False)
        g = dict(m.groups)
        g['KARMA'] = Group('face', np.vstack([m.groups['KESIT'].ids, alt]))
        m = _yeniden(m, groups=g,
                     mpcs=(Pretension('onyuk', 'KARMA', 'force', 1e3),))
        with pytest.raises(PretensionError):
            solve_static(m)

    def _kesit_dugum(self, m):
        from hrma.fea3d.surface import face_node_ids
        return np.unique(face_node_ids(m.elements, m.groups['KESIT'].ids))

    def test_kesitte_normal_yonlu_bc_reddedilir(self):
        m, _ = cv.vaka_a('force')
        g = dict(m.groups)
        g['N_KESIT'] = Group('node', self._kesit_dugum(m))
        m = _yeniden(m, groups=g, bcs=m.bcs + (
            DisplacementBC('kesit_z', 'N_KESIT', (2,)),))
        with pytest.raises(PretensionError, match='normali yönünde'):
            solve_static(m)

    def test_kesitte_dugum_kuvveti_reddedilir(self):
        m, _ = cv.vaka_a('force')
        g = dict(m.groups)
        g['N_KESIT'] = Group('node', self._kesit_dugum(m)[:1])
        m = _yeniden(m, groups=g, loads=(NodalForceLoad('f', 'N_KESIT',
                                                        [1.0, 0, 0]),),
                     steps=(Step('onyuk', 'static', ('f',), cv.OUTS),))
        with pytest.raises(PretensionError, match='düğüm kuvveti'):
            solve_static(m)

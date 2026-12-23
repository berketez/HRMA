"""V308 FEA3D-F1B2 kalem 2 + 3(b, c) — aralık teması ve cıvatalı bağlantı.

Bantlar RAPOR §3'te ölçmeden önce yazıldı (``civata_vakalari.BANT``).
Bekçiler: (b) cıvata + manşon Φ, kilit, ayrılma; (c) çubuk + durdurucu eşik
altı / eşik / üstü, ceza yolu (sızma yayımlanır, 1/k yakınsama); aktif küme
tavanı ve salınımda adlı hata (sonuç yok); kilit adımı tek çağrıyla zincir.
"""

import numpy as np
import pytest

from hrma.fea3d import contact3d
from hrma.fea3d.contact3d import (CONTACT_METHOD_EXACT,
                                  CONTACT_METHOD_PENALTY, ContactCycleError,
                                  ContactNotConvergedError, solve_steps)
from hrma.fea3d.model import GapPairs, Model3D, Step
from hrma.fea3d.pretension3d import PretensionError
from hrma.fea3d.solve3d import solve_static
from tests.fea3d import civata_vakalari as cv

KESIN = cv.BANT['kesin']


def _b(carpan):
    _, ek = cv.vaka_b()
    FA = carpan * ek['F_sep']
    m, ek = cv.vaka_b(F_A=FA)
    r1, r2 = solve_steps(m)
    return m, ek, FA, r1, r2


class TestCivataManson:
    def test_b1_onyuk_adimi(self):
        _, ek, _, r1, _ = _b(0.5)
        p = r1.info['pretension']['onyuk']
        c = r1.info['contact']['bas']
        assert c['method'] == CONTACT_METHOD_EXACT
        assert abs(p['section_force'] / ek['F_i'] - 1.0) <= KESIN
        assert abs(c['total_force'] / ek['F_i'] - 1.0) <= KESIN
        assert abs(p['shortening'] / ek['s1'] - 1.0) <= KESIN

    def test_b2_kilit_ve_phi(self):
        _, ek, FA, r1, r2 = _b(0.5)
        p1 = r1.info['pretension']['onyuk']
        p2 = r2.info['pretension']['onyuk']
        assert p2['mode'] == 'lock'
        assert p2['shortening'] == p1['shortening']
        phi_fe = (p2['section_force'] - ek['F_i']) / FA
        assert abs(phi_fe - ek['phi']) <= KESIN
        bek = cv.b_beklenen(ek, FA)
        assert abs(r2.info['contact']['bas']['total_force'] - bek['N']) <= \
            KESIN * ek['F_i']

    def test_b3_ayrilma(self):
        _, ek, FA, _, r2 = _b(1.2)
        c = r2.info['contact']['bas']
        assert not c['active'].any() and c['total_force'] == 0.0
        assert abs(r2.info['pretension']['onyuk']['section_force'] / FA
                   - 1.0) <= KESIN
        bek = cv.b_beklenen(ek, FA)
        assert np.max(np.abs(c['gap'] / bek['gap'] - 1.0)) <= KESIN

    def test_b4_esik(self):
        _, ek, FA, _, r2 = _b(1.0)
        assert abs(r2.info['contact']['bas']['total_force']) <= \
            KESIN * ek['F_i']
        assert abs(r2.info['pretension']['onyuk']['section_force'] /
                   ek['F_sep'] - 1.0) <= KESIN

    def test_kilit_tek_cagri_zinciri(self):
        """``solve_static(model, 'dis_yuk')`` kilit için önceki adımı çözer;
        ``solve_steps`` ile aynı sonuç."""
        m, _, _, _, r2 = _b(0.5)
        r = solve_static(m, 'dis_yuk')
        assert r.info['pretension']['onyuk']['shortening'] == \
            r2.info['pretension']['onyuk']['shortening']
        assert np.max(np.abs(r.displacement - r2.displacement)) == 0.0


class TestCubukDurdurucu:
    @pytest.mark.parametrize('carpan', [0.5, 1.0, 2.0])
    def test_c1_c2_c3(self, carpan):
        _, ek0 = cv.vaka_c(1.0)
        m, ek = cv.vaka_c(carpan * ek0['F_c'])
        r = solve_static(m)
        c = r.info['contact']['durdurucu']
        bek = cv.c_beklenen(ek)
        uz = r.displacement[ek['i'], 2]
        assert np.max(np.abs(uz / bek['uc'] - 1.0)) <= KESIN
        if carpan < 1.0:
            assert not c['active'].any()
        if bek['N'] > 0:
            assert abs(c['total_force'] / bek['N'] - 1.0) <= KESIN
            assert c['active'].all()
        else:
            assert abs(c['total_force']) <= KESIN * ek['F']
        R = r.reaction[m.groups['D_HEPSI'].ids, 2].sum()
        assert abs(R + c['total_force']) <= KESIN * ek['F']
        assert c['penetration'] is None
        assert np.all(c['force'] >= -r.info['contact_tol']['force_N'])

    def test_c4_ceza_yolu(self):
        _, ek0 = cv.vaka_c(1.0)
        F = 2.0 * ek0['F_c']
        N_kesin = solve_static(cv.vaka_c(F)[0]).info['contact'][
            'durdurucu']['total_force']
        d = []
        for k in (1e10, 1e11, 1e12):
            m, ek = cv.vaka_c(F, penalty=k)
            c = solve_static(m).info['contact']['durdurucu']
            assert c['method'] == CONTACT_METHOD_PENALTY
            assert c['penalty_stiffness'] == k
            uz = solve_static(m).displacement[ek['i'], 2]
            assert np.max(np.abs(uz - (ek['g0'] + c['force'] / k))) <= \
                KESIN * ek['g0']
            assert np.allclose(c['penetration'], c['force'] / k, rtol=0,
                               atol=1e-12 * ek['g0'])
            assert np.max(c['penetration']) > 0.0
            d.append(abs(c['total_force'] - N_kesin) / N_kesin)
        assert d[1] <= cv.BANT['ceza_oran'] * d[0]
        assert d[2] <= cv.BANT['ceza_oran'] * d[1]
        assert d[2] <= cv.BANT['ceza_ust']


class TestAktifKumeKapilari:
    def test_tavan_asimi_adli_hata(self, monkeypatch):
        _, ek0 = cv.vaka_c(1.0)
        m, _ = cv.vaka_c(2.0 * ek0['F_c'])
        monkeypatch.setattr(contact3d, 'CONTACT_MAX_ITER', 1)
        with pytest.raises(ContactNotConvergedError, match='yayımlanmaz'):
            solve_static(m)

    def test_salinim_adli_hata(self, monkeypatch):
        """Çarpan hep çekme gösterirse küme başlangıca döner → salınım."""
        _, ek0 = cv.vaka_c(1.0)
        m, _ = cv.vaka_c(2.0 * ek0['F_c'])

        def cekme(n, sabit, C, r, hedef, olcek):
            return np.full(len(hedef), 1.0)      # N = −μ = −1 < 0
        monkeypatch.setattr(contact3d, '_carpanlar', cekme)
        with pytest.raises(ContactCycleError, match='salınım'):
            solve_static(m)

    def test_temassiz_adim_ciftleri_yok_sayar(self):
        _, ek0 = cv.vaka_c(1.0)
        m, ek = cv.vaka_c(2.0 * ek0['F_c'])
        st = Step('yuk', 'static', ('F',), cv.OUTS, active_gaps=False)
        alan = {k: getattr(m, k) for k in (
            'nodes', 'elements', 'element_type', 'groups', 'materials',
            'sections', 'meta', 'inputs', 'mesh_generator', 'mesh_params',
            'bcs', 'loads', 'mpcs', 'gaps')}
        m2 = Model3D(steps=(st,), **alan)
        r = solve_static(m2)
        assert 'contact' not in r.info
        uz = r.displacement[ek['i'], 2]
        assert np.max(np.abs(uz / (ek['F'] / ek['k']) - 1.0)) <= KESIN

    def test_yon_normlanir_ve_kesitte_cift_reddedilir(self):
        g = GapPairs('g', [[0, 1]], (0.0, 0.0, 2.0), 0.0)
        assert np.allclose(g.direction, [[0.0, 0.0, 1.0]], rtol=0, atol=0)
        m, _ = cv.vaka_a('force')
        from hrma.fea3d.surface import face_node_ids
        cut = np.unique(face_node_ids(m.elements, m.groups['KESIT'].ids))
        alan = {k: getattr(m, k) for k in (
            'nodes', 'elements', 'element_type', 'groups', 'materials',
            'sections', 'meta', 'inputs', 'mesh_generator', 'mesh_params',
            'bcs', 'loads', 'mpcs')}
        g = GapPairs('g', [[int(cut[0]), 0]], (0, 0, 1), 1e-3)
        m2 = Model3D(gaps=(g,),
                     steps=(Step('onyuk', 'static', (), cv.OUTS,
                                 active_gaps=True),), **alan)
        with pytest.raises(PretensionError, match='aralık çifti'):
            solve_static(m2)

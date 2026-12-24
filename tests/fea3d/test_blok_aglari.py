"""V308 FEA3D-F1C kalem 3–6 — blok ağları (``hrma.fea3d.blok_aglari``).

* Ağ: uyum (her iç yüz iki tet, sınır = etiketli yüzler), pozitif hacim,
  θ = 0 orta düzlemine ayna simetri, çevrimsel dikiş eşleşmesi, bağ
  halkalarının çakışması, hücre/geometri kapıları, tavan.
* Plan: plaka plandan (hibrit H03), flanş plandan adlı ret + DEVİR,
  sıvı L01 adlı ret.
* Kalem 3 (birleşik sektör) F1–F4, kalem 4 (plaka, Roark 10b) P1–P2,
  kalem 6 V4a (sektör ⟷ tam halka). Bantlar ``blok_vakalari.BANT``
  (RAPOR, ölçmeden ÖNCE commit ed2ccebfc).
"""

import dataclasses
import math

import numpy as np
import pytest
from scipy.spatial import cKDTree

from hrma.fea3d.blok_aglari import (BlockMeshError, FlangeGeometry,
                                    PlanInputError, PlateGeometry,
                                    block_quality, flange_bolt_sector,
                                    flange_geometry_from_plan, flange_ring,
                                    flange_sector_model,
                                    injector_plate_sector,
                                    plate_geometry_from_plan)
from hrma.fea3d.constraints3d import (cyclic_pairs_by_geometry,
                                      tie_pairs_by_geometry)
from hrma.fea3d.contact3d import solve_static_general
from hrma.fea3d.mesh_primitives import MeshLimitError
from hrma.fea3d.solve3d import solve_static
from hrma.mesh.quality_metrics import signed_measure
from hrma.mesh.topology import TET_FACES
from tests.fea3d import blok_vakalari as bv
from tests.support.esikler import PLATFORM_GURULTU_TABANI_REL

#: Dondurulmuş plan sayısı için bant (platformlar arası gürültü tabanı).
PLAN_REL = PLATFORM_GURULTU_TABANI_REL

B = bv.BANT


def _yuz_anahtar(E, ef):
    k = np.array(TET_FACES)[ef[:, 1]]
    return np.sort(E[ef[:, 0][:, None], k], axis=1)


def _uyum(m):
    """Bağımsız uyum denetimi (modülün denetiminden ayrı yazıldı)."""
    E = m.elems
    ef = np.stack([np.repeat(np.arange(E.shape[0]), 4),
                   np.tile(np.arange(4), E.shape[0])], axis=1)
    _, c = np.unique(_yuz_anahtar(E, ef), axis=0, return_counts=True)
    return int(c.max()), int(np.count_nonzero(c == 1))


@pytest.fixture(scope='module')
def sektor():
    return flange_bolt_sector(bv.FLANS, **bv.AG_K3)


class TestFlansAgi:
    def test_uyumlu_pozitif(self, sektor):
        m = sektor
        assert signed_measure(m.nodes, m.elems[:, :4], 'tet4').min() > 0.0
        en_cok, sinir = _uyum(m)
        assert en_cok == 2
        etiketli = set()
        for ad, (tur, ids) in m.groups.items():
            if tur == 'face' and not ad.endswith('PT_SECTION'):
                etiketli |= {tuple(r) for r in _yuz_anahtar(m.elems, ids)}
        assert sinir == len(etiketli)

    def test_govdeler_ayri_ve_gruplar(self, sektor):
        m = sektor
        b = m.info['bodies']
        assert set(b) == {'FL1', 'FL2', 'BOLT'}
        assert sum(x['n_nodes'] for x in b.values()) == m.nodes.shape[0]
        for ad in ('FL1_N_SYM_A', 'FL2_N_SYM_B', 'FL1_N_MATE', 'FL2_N_MATE',
                   'FL1_N_NUT_SEAT', 'FL2_N_HEAD_SEAT', 'BOLT_N_HEAD_BEAR',
                   'BOLT_N_NUT_BEAR', 'BOLT_PT_SECTION', 'FL1_HOLE',
                   'FL1_N_MID'):
            assert len(m.groups[ad][1]) > 0, ad
        # orta düzlem düğümleri y = 0'da
        X = m.nodes
        assert abs(X[m.groups['FL1_N_MID'][1], 1]).max() <= 1e-15

    @pytest.mark.parametrize('govde', ('FL1', 'FL2', 'BOLT'))
    def test_orta_duzlem_ayna_simetrisi(self, sektor, govde):
        """Gövde başına (gövdeler ara yüzde çakışık düğüm taşır; eşleme
        gövde içinde yapılır)."""
        el = sektor.groups[f'{govde}_ALL'][1]
        E = sektor.elems[el]
        dug = np.unique(E)
        X = sektor.nodes[dug]
        d, j = cKDTree(X).query(X * np.array([1.0, -1.0, 1.0]))
        assert d.max() <= 1e-12
        yerel = np.searchsorted(dug, E[:, :4])
        E0 = {tuple(r) for r in np.sort(yerel, axis=1)}
        assert all(tuple(r) in E0 for r in np.sort(j[yerel], axis=1))

    def test_cevrimsel_dikis_ve_bag_halkalari(self, sektor):
        X, G = sektor.nodes, sektor.groups
        for f in ('FL1', 'FL2'):
            p = cyclic_pairs_by_geometry(X, G[f'{f}_N_SYM_A'][1],
                                         G[f'{f}_N_SYM_B'][1], 8, (0, 0, 0),
                                         (0, 0, 1))
            assert len(p) == len(G[f'{f}_N_SYM_A'][1])
        for a, b in (('BOLT_N_HEAD_BEAR', 'FL2_N_HEAD_SEAT'),
                     ('BOLT_N_NUT_BEAR', 'FL1_N_NUT_SEAT'),
                     ('FL1_N_MATE', 'FL2_N_MATE')):
            p = tie_pairs_by_geometry(X, G[a][1], G[b][1])
            assert len(p) == len(G[a][1]) == len(G[b][1])

    def test_kalite_ve_imza_plan_bagi(self, sektor):
        q1 = block_quality(sektor, plan_signature='c330af5ea20c6140')
        q2 = block_quality(sektor, plan_signature='c330af5ea20c6140')
        q3 = block_quality(sektor)
        assert q1['n_nonpositive'] == 0
        assert set(q1['metrics']) == {'skewness', 'element_quality',
                                      'orthogonal_quality'}
        assert q1['mesh_signature'] == q2['mesh_signature'] != \
            q3['mesh_signature']

    def test_uyum_denetimi_uyumsuz_bloklari_yakalar(self):
        """Ortak kenarda farklı hücre sayısı → düğümler eşleşmez → adlı
        hata (sessiz delik yok)."""
        import hrma.fea3d.blok_aglari as ba
        d = ba._dogru
        b1 = ba._Blok2B('a', 'x', d((0, 0), (1, 0)), d((0, 1), (1, 1)),
                        d((0, 0), (0, 1)), d((1, 0), (1, 1)), 2, 2,
                        {'u0': 'L', 'v0': 'L', 'v1': 'L', 'u1': None})
        b2 = ba._Blok2B('b', 'x', d((1, 0), (2, 0)), d((1, 1), (2, 1)),
                        d((1, 0), (1, 1)), d((2, 0), (2, 1)), 2, 4,
                        {'u0': None, 'v0': 'L', 'v1': 'L', 'u1': 'L'})
        with pytest.raises(BlockMeshError, match='uyumsuz'):
            ba._govde([(b1, 0, 1, 2, ('L', 'L')), (b2, 0, 1, 2, ('L', 'L'))],
                      10 ** 6)
        b2.nv = 2
        ba._govde([(b1, 0, 1, 2, ('L', 'L')), (b2, 0, 1, 2, ('L', 'L'))],
                  10 ** 6)

    def test_katlanmis_blok_adli_hata(self):
        import hrma.fea3d.blok_aglari as ba
        d = ba._dogru
        # üst kenar ters ve alt kenarın altına inmiş: eşleme kendini keser
        b = ba._Blok2B('k', 'x', d((0, 0), (1, 0)), d((0, 1), (1, -1)),
                       d((0, 0), (0, 1)), d((1, 0), (1, -1)), 2, 2,
                       {'u0': 'L', 'v0': 'L', 'v1': 'L', 'u1': 'L'})
        with pytest.raises(BlockMeshError, match='katlanmış|sıfır hacim'):
            ba._govde([(b, 0, 1, 2, ('L', 'L'))], 10 ** 6)

    def test_kapilar(self):
        with pytest.raises(BlockMeshError, match='ÇİFT'):
            flange_bolt_sector(bv.FLANS, nq=3)
        with pytest.raises(BlockMeshError, match='d < d_h < d_w'):
            dataclasses.replace(bv.FLANS, hole_diameter=7.0e-3)
        with pytest.raises(BlockMeshError, match='sektöre sığmıyor'):
            dataclasses.replace(bv.FLANS, n_bolts=60)
        with pytest.raises(MeshLimitError):
            flange_bolt_sector(bv.FLANS, max_nodes=500)
        with pytest.raises(BlockMeshError, match='FlangeGeometry'):
            flange_bolt_sector({'n_bolts': 8})


class TestPlakaAgi:
    def test_plandan_delikli_sektor(self):
        g = plate_geometry_from_plan(bv.PLAN_HIBRIT)
        assert g.radius == pytest.approx(51.61453562510951e-3, rel=PLAN_REL)
        assert g.thickness == pytest.approx(3.0e-3, rel=PLAN_REL)
        assert g.n_holes == 8
        assert g.hole_diameter == pytest.approx(2.437186246154434e-3,
                                                rel=PLAN_REL)
        assert dict(g.sources)['ring_radius'].startswith('plan:assumed')
        m = injector_plate_sector(g, plan_signature='c330af5ea20c6140')
        assert m.params['plan_signature'] == 'c330af5ea20c6140'
        assert signed_measure(m.nodes, m.elems[:, :4], 'tet4').min() > 0.0
        assert _uyum(m)[0] == 2
        # delik: 8 delikten biri sektörde, yarıçapı plandaki
        X = m.nodes[m.groups['PLATE_N_HOLE'][1]]
        r = np.hypot(X[:, 0] - g.ring_radius, X[:, 1])
        assert np.allclose(r, g.hole_diameter / 2.0, rtol=0, atol=1e-15)
        assert m.info['span_rad'] == pytest.approx(math.pi / 4)

    def test_sivi_plaka_adli_ret(self):
        with pytest.raises(PlanInputError, match='L01 is not drawn') as e:
            plate_geometry_from_plan(bv.PLAN_SIVI)
        assert e.value.handoff == 'F-CAD-9'

    def test_deliksiz_pasta_ve_kapilar(self):
        m = injector_plate_sector(bv.PLAKA, **bv.AG_PLAKA)
        assert _uyum(m)[0] == 2
        with pytest.raises(BlockMeshError, match='sığmıyor'):
            PlateGeometry(0.05, 0.003, 8, 0.01, 0.045)
        with pytest.raises(BlockMeshError, match='n_holes'):
            PlateGeometry(0.05, 0.003, 2, 0.001, 0.03)


class TestFlansPlandanAdliRet:
    def test_hibrit_eksikler_ve_bulunanlar(self):
        with pytest.raises(PlanInputError) as e:
            flange_geometry_from_plan(bv.PLAN_HIBRIT)
        h = e.value
        assert 'CV-3' in h.handoff and 'F-CAD-2' in h.handoff
        assert any('thickness' in x for x in h.missing)
        assert any('outer_radius' in x for x in h.missing)
        assert any('head_height' in x for x in h.missing)
        assert h.available['n_bolts'][0] == 8
        assert h.available['bolt_diameter'][0] == 8.0e-3
        assert h.available['hole_diameter'][0] == pytest.approx(9.0e-3,
                                                                rel=PLAN_REL)
        assert h.available['bearing_diameter'][0] == pytest.approx(
            11.6e-3, rel=PLAN_REL)
        assert h.available['bolt_circle_radius'][1].startswith('plan:assumed')

    def test_sivi_civata_plani_yok(self):
        with pytest.raises(PlanInputError) as e:
            flange_geometry_from_plan(bv.PLAN_SIVI)
        assert any('num_bolts' in x for x in e.value.missing)
        assert 'n_bolts' not in e.value.available

    def test_sema_kapisi(self):
        with pytest.raises(PlanInputError, match='şeması'):
            flange_geometry_from_plan({'schema': 'hrma.cad_assembly.v1'})


@pytest.fixture(scope='module')
def k3():
    (model, beyan), m = bv.k3_model()
    return model, beyan, solve_static_general(model)


class TestKalem3BirlesikSektor:
    def test_F1_F2_F3_denge(self, k3):
        model, _, r = k3
        o = bv.k3_olc(model, r)
        assert o['F1_T_rel'] <= B['denge'], o
        assert o['F2_N_rel'] <= B['denge'], o
        assert o['F3_Rz_rel'] <= B['denge'], o
        assert 0 < o['n_active'] <= o['n_pairs']

    def test_dikiste_aralik_cifti_tek_kopyada(self, k3):
        model, _, _ = k3
        g = model.gaps[0]
        b = set(model.groups['FL1_N_SYM_B'].ids.tolist())
        assert not (set(g.pairs[:, 0].tolist()) & b)

    def test_F4_on_yuk_yoksa_beyan(self):
        (model, beyan), _ = bv.k3_model(preload=None)
        assert not any(type(m).__name__ == 'Pretension' for m in model.mpcs)
        assert any('bolt not preloaded' in x for x in beyan)

    def test_malzeme_varsayilani_yok(self, sektor):
        with pytest.raises(BlockMeshError, match='Material3D'):
            flange_sector_model(sektor, None, bv.CELIK)


class TestKalem4Plaka:
    def test_P1_P2_roark_10b(self):
        model, _ = bv.plaka_model()
        o = bv.plaka_olc(model, solve_static(model))
        assert o['P1_w_rel_mindlin'] <= B['P1'], o
        assert o['P2_sigma_rel'] <= B['P2'], o
        assert o['n_axis_nodes'] >= 3


class TestKalem6V4:
    def test_V4a_sektor_tam_halka(self):
        s, h, _, _ = bv.v4_modeller()
        o = bv.v4_olc(s, solve_static(s), h, solve_static(h))
        assert o['node_match_max_m'] <= 1e-12 and o['elem_match_max_m'] <= \
            1e-12
        assert o['V4_u_rel'] <= B['V4_u'], o
        assert o['V4_sigma_rel'] <= B['V4_s'], o
        assert o['V4_vm_peak_rel'] <= B['V4_vm'], o

    def test_tam_halka_dikissiz(self):
        h = flange_ring(bv.FLANS, full=True, **bv.AG_V4)
        assert 'FL1_SYM_A' not in h.groups and _uyum(h)[0] == 2


class TestKalem6V4bCcx:
    """V4 sektörü ccx 2.23 ikinci yol (ccx yoksa ATLANIR; gerekçe
    ``binaries.probe_ccx`` nedeni)."""

    @staticmethod
    def _ccx():
        from hrma.fea3d import binaries, ccx_run
        return binaries.probe_ccx(ccx_run.CCX_PATH)

    def test_V4b_ccx_onceden_yazilmis_bantta(self, tmp_path):
        p = self._ccx()
        if p['status'] != 'available':
            pytest.skip(f'CalculiX 2.23 bu ortamda yok ({p["reason"]})')
        o = bv.v4_ccx(str(tmp_path))
        assert o['ccx']['n_warnings'] == 0
        assert o['kabul'] == {'D': True, 'G': True}, o

"""V308 FEA3D-F1C kalem 1 — ayna simetrik ağ ilkeli (``kuhn='mirror'``).

Hücre başına Kuhn yönelimi aynalanır (``hrma.fea3d.mesh_primitives``
modül belgesi). Kapatılan açık: F1b-1 §4 / AÇIK 2 — varsayılan ağda ayna
BC'li çeyrek ile çevrimsel sektör farkı ayrıklaştırma düzeyindeydi (u
1,2e-4), çünkü ağ θ → −θ aynasına simetrik değildi.

BANTLAR (RAPOR "Bantlar — kalem 1", ölçmeden ÖNCE commit e6c689c52):
A1 u ≤ 1e-10, Gauss σ ≤ 1e-8; A2 Lamé kabulü; A3 varsayılan ağda fark
≥ 1e-6 (bant ayırt edici); A4 varsayılan ağ bit-nötr.
"""

import math

import numpy as np
import pytest
from scipy.spatial import cKDTree

from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.mesh_primitives import (KUHN_PATTERNS, MeshPrimitiveError,
                                        structured_box,
                                        structured_cylinder_sector)
from hrma.fea3d.recovery3d import recover_stresses
from hrma.fea3d.signature3d import model_mesh_signature
from hrma.fea3d.solve3d import solve_static
from hrma.mesh.quality_metrics import signed_measure
from hrma.mesh.topology import TET_FACES
from tests.fea3d import lame_v1 as v1

N_R, N_Z = 3, 9
#: Hücre açısı 7,5° (``test_cevrimsel`` ile aynı): 30° → 4, 90° → 12 hücre
#: (ikisi de ÇİFT: sektör kopyaları parite desenini sürdürür).
HUCRE_DERECE = 7.5
#: Ön kayıtlı bantlar (RAPOR, commit e6c689c52).
BANT_U = 1e-10
BANT_SIGMA = 1e-8
AYIRT_EDICI_ALT = 1e-6


def _yuz_sayilari(elems):
    F = np.sort(np.concatenate([elems[:, list(f)] for f in TET_FACES]),
                axis=1)
    _, c = np.unique(F, axis=0, return_counts=True)
    return c


def _ayna_esi(nodes, elems, nokta, normal):
    """Ağın düzleme göre yansıması kendisi mi? (düğüm eşlemesi + eleman
    kümesi)."""
    n = np.asarray(normal, float) / np.linalg.norm(normal)
    Xr = nodes - 2.0 * np.outer((nodes - nokta) @ n, n)
    d, j = cKDTree(nodes).query(Xr)
    ayni_dugum = bool(d.max() <= 1e-12 * float(np.abs(nodes).max()))
    E0 = {tuple(r) for r in np.sort(elems[:, :4], axis=1)}
    E1 = np.sort(j[elems[:, :4]], axis=1)
    return ayni_dugum and all(tuple(r) in E0 for r in E1)


class TestIlkel:
    def test_desenler_ve_gecersiz(self):
        assert KUHN_PATTERNS == ('uniform', 'mirror')
        with pytest.raises(MeshPrimitiveError, match='kuhn'):
            structured_box(1, 1, 1, 2, 2, 2, kuhn='random')
        with pytest.raises(MeshPrimitiveError, match='kuhn'):
            structured_cylinder_sector(1, 2, 1, 2, 2, 2, kuhn='')

    def test_varsayilan_bit_notr(self):
        """A4: ``kuhn`` verilmezse bağlantı, parametreler ve imza F1a ile
        aynı; ``'kuhn'`` anahtarı yalnız aynalı ağda imzaya girer."""
        a = structured_cylinder_sector(0.05, 0.06, 0.1, 3, 4, 9,
                                       theta_span=math.pi / 6)
        b = structured_cylinder_sector(0.05, 0.06, 0.1, 3, 4, 9,
                                       theta_span=math.pi / 6,
                                       kuhn='uniform')
        c = structured_cylinder_sector(0.05, 0.06, 0.1, 3, 4, 9,
                                       theta_span=math.pi / 6, kuhn='mirror')
        assert 'kuhn' not in a.params and a.params == b.params
        assert np.array_equal(a.elems, b.elems)
        assert c.params['kuhn'] == 'mirror'
        assert np.array_equal(a.nodes, c.nodes)          # yalnız bağlantı
        assert not np.array_equal(a.elems, c.elems)

        def imza(m):
            return model_mesh_signature(m.nodes, m.elems, m.groups,
                                        generator=m.generator,
                                        params=m.params).signature
        assert imza(a) == imza(b) != imza(c)

    @pytest.mark.parametrize('n_t', (3, 4))
    def test_uyumlu_pozitif_ayna_simetrik(self, n_t):
        span = math.radians(HUCRE_DERECE * n_t)
        m = structured_cylinder_sector(0.05, 0.06, 0.1, 3, n_t, 4,
                                       theta_span=span, kuhn='mirror')
        assert signed_measure(m.nodes, m.elems[:, :4], 'tet4').min() > 0.0
        assert _yuz_sayilari(m.elems).max() == 2          # uyumlu ağ
        u = structured_cylinder_sector(0.05, 0.06, 0.1, 3, n_t, 4,
                                       theta_span=span)
        # Orta düzlem yalnız n_θ çiftken ızgara düzlemidir: aynalı ağ o
        # zaman ona göre simetrik; varsayılan ağ hiçbir zaman.
        orta = span / 2.0
        nrm = (-math.sin(orta), math.cos(orta), 0.0)
        assert _ayna_esi(m.nodes, m.elems, np.zeros(3), nrm) is (n_t % 2 == 0)
        assert _ayna_esi(u.nodes, u.elems, np.zeros(3), nrm) is False

    def test_kutu_orta_duzlemlere_ayna(self):
        """Alanı simetrik bırakan ızgara düzlemleri (çift hücreli eksende
        orta düzlem): aynalı ağ simetrik, varsayılan değil."""
        m = structured_box(4.0, 2.0, 2.0, 4, 2, 2, kuhn='mirror')
        u = structured_box(4.0, 2.0, 2.0, 4, 2, 2)
        assert _yuz_sayilari(m.elems).max() == 2
        for eksen, orta in ((0, 2.0), (1, 1.0), (2, 1.0)):
            nokta = np.zeros(3)
            nokta[eksen] = orta
            nrm = np.zeros(3)
            nrm[eksen] = 1.0
            assert _ayna_esi(m.nodes, m.elems, nokta, nrm)
        assert not _ayna_esi(u.nodes, u.elems, np.array([2.0, 0, 0]),
                             (1.0, 0.0, 0.0))


def _coz(aci_derece, kip, kuhn):
    n_t = round(aci_derece / HUCRE_DERECE)
    model, _ = v1.model_kur_sektor(N_R, n_t, N_Z, math.radians(aci_derece),
                                   kip=kip, kuhn=kuhn)
    r = solve_static(model)
    _, idx = model.element_materials()
    alan = recover_stresses(model.nodes, model.elements, r.displacement,
                            elasticity_matrix(v1.E, v1.NU)[None], idx,
                            method='spr')
    return model, r, alan


def _fark(kucuk, buyuk):
    """(u farkı, Gauss σ farkı) — küçük sektör düğüm/elemanları büyükte."""
    m_k, r_k, a_k = kucuk
    m_b, r_b, a_b = buyuk
    d, j = cKDTree(m_b.nodes).query(m_k.nodes)
    assert d.max() <= 1e-12 * v1.R_O
    du = abs(r_k.displacement - r_b.displacement[j]).max() / \
        abs(r_b.displacement).max()
    mk = m_k.nodes[m_k.elements[:, :4]].mean(axis=1)
    mb = m_b.nodes[m_b.elements[:, :4]].mean(axis=1)
    d, e = cKDTree(mb).query(mk)
    assert d.max() <= 1e-12 * v1.R_O
    # aynı ağırlık merkezli eleman aynı tet olmalı (köşe kümeleri eşit)
    kk = np.sort(m_k.elements[:, :4], axis=1)
    kb = np.sort(j[m_k.elements[:, :4]], axis=1)
    assert np.array_equal(np.sort(m_b.elements[e, :4], axis=1), kb)
    assert kk.shape == kb.shape
    ds = abs(a_k.gauss - a_b.gauss[e]).max() / abs(a_b.gauss).max()
    return float(du), float(ds)


@pytest.fixture(scope='module')
def ayna_cozumleri():
    return {'cyc30': _coz(30.0, 'cyclic', 'mirror'),
            'bc90': _coz(90.0, 'mirror_bc', 'mirror')}


class TestAynaBcCevrimsel:
    def test_A1_cozucu_hassasiyetinde(self, ayna_cozumleri):
        du, ds = _fark(ayna_cozumleri['cyc30'], ayna_cozumleri['bc90'])
        assert du <= BANT_U, du
        assert ds <= BANT_SIGMA, ds

    @pytest.mark.parametrize('ad', ('cyc30', 'bc90'))
    def test_A2_lame_kabulu(self, ayna_cozumleri, ad):
        """A2'nin TUTAN kısmı: u_r ve σ_θ (SPR). Düğüm SPR vM'si bu ağda
        %1,66 (bant %0,5) — A2 vM TUTMADI; kök RAPOR "kalem 1 sonuç":
        aynalı ağda (j çift, k tek) parite sınıfı köşe düğümlerinin SPR
        yaması; ağ 2× inceltilince %0,19 (aşağıdaki bilgi bekçisi). Bant
        GEVŞETİLMEDİ."""
        model, r, alan = ayna_cozumleri[ad]
        k = v1.kiyas(model, r, alan)
        assert k['n_nodes_compared'] > 20
        assert k['sigma_theta_max_rel_err'] <= v1.VM_TOL, k
        assert k['u_r_max_rel_err'] <= v1.UR_TOL, k

    def test_A2_spr_vm_bulgusu_ayriklastirma(self, ayna_cozumleri):
        """Bilgi bekçisi (ölçümden SONRA tanımlandı; bant değil): SPR vM
        hatası ayrıklaştırmadır — 2× inceltmede en az 4 kat düşer
        (ölçülen 8,8×) ve çözüm kendisi (u_r) kabulde."""
        model, r, alan = ayna_cozumleri['bc90']
        e1 = v1.kiyas(model, r, alan)['von_mises_max_rel_err']
        m2, _ = v1.model_kur_sektor(2 * N_R, 24, 2 * N_Z, math.pi / 2.0,
                                    kip='mirror_bc', kuhn='mirror')
        r2 = solve_static(m2)
        _, idx = m2.element_materials()
        a2 = recover_stresses(m2.nodes, m2.elements, r2.displacement,
                              elasticity_matrix(v1.E, v1.NU)[None], idx,
                              method='spr')
        e2 = v1.kiyas(m2, r2, a2)['von_mises_max_rel_err']
        assert e1 > v1.VM_TOL and e2 <= v1.VM_TOL and e1 >= 4.0 * e2, (e1, e2)

    def test_A3_varsayilan_agda_fark_ayriklastirma_duzeyinde(self):
        """Bant ayırt edicidir: aynı karşılaştırma varsayılan (tek yönlü
        Kuhn) ağda ≥ 1e-6 kalır (F1b-1 ölçümü 1,2e-4)."""
        du, _ = _fark(_coz(30.0, 'cyclic', 'uniform'),
                      _coz(90.0, 'mirror_bc', 'uniform'))
        assert du >= AYIRT_EDICI_ALT, du

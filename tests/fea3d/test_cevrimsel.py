"""V308 FEA3D kalem 4 — çevrimsel simetri: V1 Lamé silindiri sektörde.

Periyodik kısıt u(θ+α) = R(α)·u(θ) (``CyclicSymmetry``; master-slave eleme,
``hrma.fea3d.constraints3d``). Aynı hücre boyunda (Δθ = 7,5°, n_r = 3,
n_z = 9) üç sektör: 30° (n = 12), 45° (n = 8), 90° (n = 4).

KABUL
* Her sektör analitik Lamé kabulünü sağlar (iç yüzey orta bant: vM ve
  σ_θ ≤ %0,5, u_r ≤ %0,05 — ``lame_v1`` sabitleri).
* Yol 1 ↔ yol 2 (brif kalem 4): çevrimsel sektörler birbirine ÇÖZÜCÜ
  HASSASİYETİNDE eşittir (ağ hücre başına periyodik; çevrimsel ayrık
  çözüm hücre dönmesine değişmez ve tektir). Ölçülen: u 2e-13, σ 2e-11.
* Ayna sınır koşullu çeyrek (``model_kur`` ile aynı BC) de Lamé kabulünü
  sağlar; ama çevrimsel çözümle farkı AYRIKLAŞTIRMA düzeyindedir (ölçülen
  u_r 1,2e-4), çözücü hassasiyetinde DEĞİL: Kuhn bölümlü ağ θ → −θ
  aynasına simetrik değildir; çevrimsel ayrık çözümde u_θ ≈ 4e-5·u_r
  (kesin çözümde 0) kalır, ayna BC ise simetri düzlemlerinde u_θ = 0
  dayatır. Bu fark RAPOR'da ölçümüyle yazılı; burada u_θ'nun küçüklüğü
  bekçilenir.
"""

import math

import numpy as np
import pytest
from scipy.spatial import cKDTree

from hrma.fea3d import solve3d
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.recovery3d import recover_stresses
from hrma.fea3d.solve3d import solve_static
from tests.fea3d import lame_v1 as v1

N_R, N_Z = 3, 9
#: Hücre açısı 7,5°: 30° → 4, 45° → 6, 90° → 12 hücre.
HUCRE_DERECE = 7.5
SEKTORLER = (30.0, 45.0, 90.0)


def _coz(aci_derece, theta0=0.0, kip='cyclic'):
    n_t = round(aci_derece / HUCRE_DERECE)
    model, m = v1.model_kur_sektor(N_R, n_t, N_Z, math.radians(aci_derece),
                                   theta0=theta0, kip=kip)
    r = solve_static(model)
    _, idx = model.element_materials()
    alan = recover_stresses(model.nodes, model.elements, r.displacement,
                            elasticity_matrix(v1.E, v1.NU)[None], idx,
                            method='spr')
    return model, r, alan


@pytest.fixture(scope='module')
def cozumler():
    return {a: _coz(a) for a in SEKTORLER}


@pytest.fixture(scope='module')
def ayna_ceyrek():
    return _coz(90.0, kip='mirror_bc')


class TestLameKabulu:
    @pytest.mark.parametrize('aci', SEKTORLER)
    def test_cevrimsel_sektor_lame(self, cozumler, aci):
        model, r, alan = cozumler[aci]
        assert r.info['mpc']['method'] == 'master_slave_elimination'
        k = v1.kiyas(model, r, alan)
        assert k['n_nodes_compared'] > 20
        assert k['von_mises_max_rel_err'] <= v1.VM_TOL, k
        assert k['sigma_theta_max_rel_err'] <= v1.VM_TOL, k
        assert k['u_r_max_rel_err'] <= v1.UR_TOL, k

    def test_ayna_ceyrek_lame(self, ayna_ceyrek):
        model, r, alan = ayna_ceyrek
        k = v1.kiyas(model, r, alan)
        assert k['von_mises_max_rel_err'] <= v1.VM_TOL, k
        assert k['u_r_max_rel_err'] <= v1.UR_TOL, k


def _ortak(kucuk, buyuk):
    """Küçük sektörün düğümleri büyük sektörün düğümlerinin alt kümesi
    (θ0 = 0, aynı hücre) → eşleşme indeksleri."""
    d, j = cKDTree(buyuk.nodes).query(kucuk.nodes)
    assert d.max() <= 1e-12 * v1.R_O
    return j


class TestIkiYolCozucuHassasiyetinde:
    @pytest.mark.parametrize('aci', (30.0, 45.0))
    def test_sektor_ceyrek_cevrimsel_ile_ayni(self, cozumler, aci):
        m_k, r_k, a_k = cozumler[aci]
        m_b, r_b, a_b = cozumler[90.0]
        j = _ortak(m_k, m_b)
        u_olcek = abs(r_b.displacement).max()
        assert abs(r_k.displacement - r_b.displacement[j]).max() <= \
            1e-10 * u_olcek
        # Gerilme: Gauss noktası değerleri (geri kazanım yamasından bağımsız;
        # düğüm SPR'si küçük sektörün dikişinde sınır yaması, çeyrekte iç
        # yama kullanır — o fark çözüm değil, geri kazanım farkıdır).
        mk = m_k.nodes[m_k.elements[:, :4]].mean(axis=1)
        mb = m_b.nodes[m_b.elements[:, :4]].mean(axis=1)
        d, e = cKDTree(mb).query(mk)
        assert d.max() <= 1e-12 * v1.R_O
        s_olcek = abs(a_b.gauss).max()
        assert abs(a_k.gauss - a_b.gauss[e]).max() <= 1e-8 * s_olcek
        # İki modelde de sınır olan SYM_A yüzünde düğüm SPR'si de aynı.
        ia = m_k.groups['N_SYM_A'].ids
        assert abs(a_k.nodal[ia] - a_b.nodal[j[ia]]).max() <= 1e-8 * s_olcek

    def test_dondurulmus_sektor_ayni(self, cozumler):
        """θ0 = 15° başlayan 30° sektör: θ0 = 0 çözümünün döndürülmüşü."""
        m0, r0, _ = cozumler[30.0]
        m1, r1, _ = _coz(30.0, theta0=math.radians(15.0))
        u0 = np.stack(v1.silindirsel_yer_degistirme(m0.nodes, r0.displacement))
        u1 = np.stack(v1.silindirsel_yer_degistirme(m1.nodes, r1.displacement))
        assert abs(u1 - u0).max() <= 1e-10 * abs(u0).max()

    def test_cg_yolu_ayni(self, cozumler, monkeypatch):
        model, r0, _ = cozumler[30.0]
        monkeypatch.setitem(solve3d.SOLVER_MAX_DOF, 'superlu', 1)
        r1 = solve_static(model)
        assert r1.info['method'] == 'cg_jacobi'
        assert abs(r1.displacement - r0.displacement).max() <= \
            1e-8 * abs(r0.displacement).max()


class TestEksenelSimetri:
    def test_cevresel_yer_degistirme_ayriklastirma_duzeyinde(self, cozumler):
        """Kesin çözümde u_θ ≡ 0; ayrık çevrimsel çözümde Kuhn ağının
        aynasızlığından kalan u_θ ayrıklaştırma düzeyinde (ölçülen 4e-5)."""
        model, r, _ = cozumler[30.0]
        ur, ut, _ = v1.silindirsel_yer_degistirme(model.nodes, r.displacement)
        assert abs(ut).max() <= 1e-3 * abs(ur).max()

    def test_kisit_tam_saglanir(self, cozumler):
        from hrma.fea3d.constraints3d import MPC_RESIDUAL_TOL
        for aci in SEKTORLER:
            _, r, _ = cozumler[aci]
            assert r.info['mpc']['constraint_residual_max'] <= \
                MPC_RESIDUAL_TOL * abs(r.displacement).max()

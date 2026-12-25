"""V1 Lamé doğrulaması — kendi tet10 çözücümüz, kendi yapısal ağımız (F1a kalem 8).

Vaka ve kabul ``tests/fea3d/lame_v1.py``'de TEK yerde (A1 §4 ccx ölçümüyle
aynı geometri). Kabul (B2 §5.2 V1 + H2 brifi): h ≤ 3,5 mm ağda iç yüzey orta
bant düğümlerinde vM ve σ_θ en büyük bağıl hatası ≤ %0,5, u_r ≤ %0,05.

Merdiven (≥ 3 seviye): analitik hatanın tekdüze azalması, analitik hatadan
gözlenen mertebe ve ``hrma/utils/gci.py`` (Celik 2008, dim = 3) GCI sınıfı.
Bu ana test ccx'e BAĞLI DEĞİLDİR (ccx ikinci yolu F1b kartında).
"""

import math

import numpy as np
import pytest

from hrma.fea3d import solve3d
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.recovery3d import recover_stresses
from hrma.utils.gci import gci
from hrma.utils.numeric_compat import trapezoid
from tests.fea3d import lame_v1 as v1

#: Kabul ağı (h ≤ 3,5 mm, 68 145 DOF) çözüm yöntemi. ÖLÇÜLDÜ (rapor §4):
#: SuperLU'nun bütçeye sığan tavanı 26 691 DOF — bu ağ onun ÜRÜN tavanının
#: üstünde; CG + Jacobi'nin tavanı bu ağı kapsıyor. Merdiven (≤ 24 k DOF)
#: varsayılan SuperLU yoluyla koşar; iki yol aynı ağda testte karşılaştırılır.
KABUL_YONTEMI = 'cg_jacobi'
#: Testte koşan merdiven: ilk üç orantılı seviye (441 / 2 535 / 7 581 DOF —
#: varsayılan SuperLU yolunun ölçülmüş tavanı içinde, CI'da hızlı). Beş
#: seviyenin tamamı ölçüm betiğinde (rapor §8).
MERDIVEN = v1.MERDIVEN[:3]


def _coz(n, yontem):
    model, m = v1.model_kur(*n)
    r = solve3d.solve_static(model, method=yontem)
    _, idx = model.element_materials()
    alan = recover_stresses(model.nodes, model.elements, r.displacement,
                            elasticity_matrix(v1.E, v1.NU)[None], idx,
                            method='spr')
    return model, m, r, alan


class TestAnalitikCapa:
    def test_a1_sayilari(self):
        """A1 §4'ün yayımladığı Lamé sayıları (bağımsız hesap)."""
        assert v1.sigma_theta(v1.R_I) / 1e6 == pytest.approx(55.4545, abs=5e-5)
        assert v1.u_r(v1.R_I) * 1e6 == pytest.approx(14.6136, abs=5e-5)
        assert v1.sigma_r(v1.R_I) == pytest.approx(-v1.P, rel=1e-14)
        assert abs(v1.sigma_r(v1.R_O)) < 1e-6 * v1.P

    def test_boyut_ve_denge(self):
        # σ_θ ölçeği p ile doğrusal, u_r ölçeği p/E·r ile
        A, B = v1.lame_A_B()
        assert (v1.sigma_theta(v1.R_I) - v1.sigma_r(v1.R_I)) == \
            pytest.approx(2 * B / v1.R_I ** 2, rel=1e-14)
        # kalın cidar denge: ∫σ_θ dr = p·a (iç basınç kuvveti dengesi)
        r = np.linspace(v1.R_I, v1.R_O, 20001)
        integral = trapezoid(v1.sigma_theta(r), r)
        assert integral == pytest.approx(v1.P * v1.R_I, rel=1e-8)


class TestV1Kabul:
    @pytest.fixture(scope='class')
    def cozum(self):
        return _coz(v1.bolum_sayilari(v1.H_KABUL), KABUL_YONTEMI)

    def test_ag_boyu(self, cozum):
        _, m, _, _ = cozum
        assert m.info['h_cell'] <= v1.H_KABUL + 1e-12

    def test_von_mises_ve_cember(self, cozum):
        model, _, r, alan = cozum
        k = v1.kiyas(model, r, alan)
        assert k['n_nodes_compared'] > 100
        assert k['von_mises_max_rel_err'] <= v1.VM_TOL, k
        assert k['sigma_theta_max_rel_err'] <= v1.VM_TOL, k

    def test_radyal_yer_degistirme(self, cozum):
        model, _, r, alan = cozum
        k = v1.kiyas(model, r, alan)
        assert k['u_r_max_rel_err'] <= v1.UR_TOL, k

    def test_cozum_kunyesi(self, cozum):
        model, _, r, alan = cozum
        assert r.info['mesh_signature'] == model.mesh_signature_computed
        assert r.info['method'] == KABUL_YONTEMI
        assert alan.meta['method'] == 'spr'
        assert alan.meta['vertex_fits']['average'] == 0


class TestV1Merdiven:
    @pytest.fixture(scope='class')
    def merdiven(self):
        out = []
        for n in MERDIVEN:
            model, m, r, alan = _coz(n, 'superlu')
            out.append((n, model, m, v1.kiyas(model, r, alan), r))
        return out

    def test_iki_cozucu_yolu_ayni_agda_ayni(self, merdiven):
        """En ince merdiven seviyesi CG + Jacobi ile de çözülür: SuperLU ile
        yer değiştirme farkı ≤ 1e-8 bağıl (kabul ağı CG ile çözüldüğü için)."""
        h, model, _, _, r = merdiven[-1]
        r2 = solve3d.solve_static(model, method='cg_jacobi')
        olcek = np.max(np.abs(r.displacement))
        assert np.max(np.abs(r2.displacement - r.displacement)) <= 1e-8 * olcek

    def test_hata_tekduze_azalir_ve_mutlak_dogru(self, merdiven):
        """Tekdüze azalma TEK BAŞINA yetmez: ters mutasyon ölçtü — basınç
        işareti ya da INNER/OUTER etiketi ters çevrilince hata %200
        mertebesinde ama yine tekdüze azalıyordu (vM işaretten bağımsız).
        Bu yüzden en ince seviyede mutlak kabul de aranır (ölçülen: vM
        %0,21, σ_θ %0,12, u_r %0,017)."""
        for ad in ('von_mises_max_rel_err', 'sigma_theta_max_rel_err',
                   'u_r_max_rel_err'):
            e = [k[ad] for _, _, _, k, _ in merdiven]
            assert e[0] > e[1] > e[2], (ad, e)
        k = merdiven[-1][3]
        assert k['von_mises_max_rel_err'] <= v1.VM_TOL, k
        assert k['sigma_theta_max_rel_err'] <= v1.VM_TOL, k
        assert k['u_r_max_rel_err'] <= v1.UR_TOL, k

    def test_gozlenen_mertebe(self, merdiven):
        """Analitik hatadan p = ln(e_kaba/e_ince)/ln(h_kaba/h_ince).

        tet10'da gerilme kuramsal olarak O(h²); SPR süperyakınsaklık katar.
        ÖLÇÜLDÜ (rapor §8, orantılı merdiven): SPR vM 2,89 / 2,95 / 2,94,
        düğüm ortalaması 2,03. Eşik kuramsal değer 2,0 — SPR'nin bunun ALTINA
        düşmesi (ör. yama kuralı bozulursa) kırmızıdır."""
        (_, _, ma, ka, _), (_, _, mb, kb, _), (_, _, mc, kc, _) = merdiven
        p = math.log(kb['von_mises_max_rel_err'] / kc['von_mises_max_rel_err']) \
            / math.log(mb.info['h_cell'] / mc.info['h_cell'])
        assert p >= 2.0, p

    def test_gci_sinifi(self, merdiven):
        sev = merdiven[::-1]                        # ince → kaba
        g = gci([model.n_elems for _, model, _, _, _ in sev],
                [k['sigma_theta_mean_Pa'] for _, _, _, k, _ in sev], dim=3)
        assert g['status'] == 'monotonic', g
        assert g['refinement_ok'] and g['gci_valid'], g
        # Richardson dış değeri analitik σ_θ ortalamasına yakın olmalı.
        # ÖLÇÜLDÜ: bu üçlüde bağıl fark 8,4e-4 (p = 2,44, GCI_fine %0,10);
        # eşik 2e-3 — dış değer analitikten uzaklaşırsa kırmızı.
        assert abs(g['f_ext'] / v1.sigma_theta(v1.R_I) - 1.0) < 2e-3, g

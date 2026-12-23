"""V35 FEA3D-MODAL — kütle matrisi ve modal çözücü (M0–M7).

Bantlar kod yazılmadan ÖNCE ``docs/scofield/raw/OH/V35/fea3d-modal/OLCUT.md``
dosyasına yazıldı (commit c2522398d; ek kayıtlar EK 1–2). Beklentiler
analitiktir; hiçbiri kodun kendi çıktısından alınmadı.
"""

import math
from fractions import Fraction

import numpy as np
import pytest

from hrma.fea3d.benchmarks import modal_analytic as ma
from hrma.fea3d.benchmarks import modal_cases as mc
from hrma.fea3d.constraints3d import tie_equation, tie_pairs_by_geometry
from hrma.fea3d.gci3d import GCI3DError
from hrma.fea3d.mass3d import (MASS_POINTS, MASS_WEIGHTS, MassError,
                               assemble_mass, assemble_scalar_mass,
                               conical_rule, ladder_with_order,
                               mass_properties, scalar_mass_elements)
from hrma.fea3d.mesh_primitives import (Tet10Mesh, structured_box,
                                        structured_cylinder_sector)
from hrma.fea3d.modal3d import (MODAL_LIMITS, MODAL_MAX_DOF, ModalError,
                                ModalInstabilityError, PrestressState,
                                frequency_ladder, geometric_stiffness,
                                inertia_count, prestress_from_result,
                                solve_modal)
from hrma.fea3d.model import (CyclicSymmetry, DisplacementBC, GapPairs, Group,
                              MirrorSymmetry, PressureLoad, Pretension)
from hrma.fea3d.solve3d import (SolverLimitError, UnsupportedFeatureError,
                                solve_static)
from hrma.mesh.topology import TET10_EDGES


def _terimler(a):
    """tet10 şekil fonksiyonu a: {barisentrik üsler: rasyonel katsayı}."""
    if a < 4:
        e2, e1 = [0] * 4, [0] * 4
        e2[a], e1[a] = 2, 1
        return {tuple(e2): Fraction(2), tuple(e1): Fraction(-1)}
    i, j = TET10_EDGES[a - 4]
    e = [0] * 4
    e[i] = e[j] = 1
    return {tuple(e): Fraction(4)}


def _barisentrik_integral(us):
    """∫ L^us dV / V = 3!·Π us! / (Σ us + 3)!"""
    p = Fraction(6)
    for u in us:
        p *= math.factorial(u)
    return p / math.factorial(sum(us) + 3)


class TestKutle:
    def test_konik_kural_yedinci_derece_kesin(self):
        P, W = MASS_POINTS, MASS_WEIGHTS
        assert W.min() > 0 and abs(W.sum() - 1 / 6) < 1e-15
        for a in range(8):
            for b in range(8 - a):
                for c in range(8 - a - b):
                    kesin = math.factorial(a) * math.factorial(b) * \
                        math.factorial(c) / math.factorial(a + b + c + 3)
                    s = float(np.sum(W * P[:, 0] ** a * P[:, 1] ** b
                                     * P[:, 2] ** c))
                    assert s == pytest.approx(kesin, rel=1e-12)
        # sekizinci derecede kesin DEĞİL (iddia edilen derece şişirilmemiş)
        s = float(np.sum(W * P[:, 0] ** 8))
        assert abs(s / (math.factorial(8) / math.factorial(11)) - 1) > 1e-6

    def test_M0_kesin_rasyonel_matris(self):
        X = np.array([[0.1, 0.0, 0.0], [1.3, 0.2, 0.0], [0.0, 0.9, 0.1],
                      [0.2, 0.1, 1.1]])
        Xe = np.vstack([X] + [0.5 * (X[i] + X[j])[None]
                              for i, j in TET10_EDGES])[None]
        V = abs(np.linalg.det(X[1:] - X[0])) / 6
        rho = 7850.0
        m = scalar_mass_elements(Xe, np.array([rho]))[0]
        for a in range(10):
            for b in range(10):
                t = Fraction(0)
                for ua, ca in _terimler(a).items():
                    for ub, cb in _terimler(b).items():
                        t += ca * cb * _barisentrik_integral(
                            tuple(x + y for x, y in zip(ua, ub)))
                assert m[a, b] == pytest.approx(rho * V * float(t), rel=1e-13)

    def test_M0_toplam_kutle_ve_atalet(self):
        b = structured_box(1.0, 0.2, 0.3, 4, 2, 2)
        Ms = assemble_scalar_mass(b.nodes, b.elems, np.full(len(b.elems),
                                                            8000.0))
        p = mass_properties(b.nodes, Ms)
        m = 8000.0 * 0.06
        assert p['mass'] == pytest.approx(m, rel=1e-12)
        assert p['centroid'] == pytest.approx([0.5, 0.1, 0.15], abs=1e-12)
        I = m / 12 * np.diag([0.2 ** 2 + 0.3 ** 2, 1 + 0.3 ** 2, 1 + 0.2 ** 2])
        assert np.max(np.abs(p['inertia'] - I)) < 1e-12 * I.max()

    def test_egri_kenarli_silindir_kutlesi(self):
        # hacim π/4 (b² − a²) L; eğri kenarın çember yaklaşımı O(h⁴)
        h = []
        for n in (2, 4):
            c = structured_cylinder_sector(0.05, 0.10, 0.05, 1, n, 1)
            M = assemble_scalar_mass(c.nodes, c.elems, np.ones(len(c.elems)))
            h.append(M.sum() / (math.pi / 4 * 0.0075 * 0.05) - 1)
        assert abs(h[1]) < 1e-4
        assert math.log2(h[0] / h[1]) == pytest.approx(4.0, abs=0.3)

    def test_xyz_ayrisimi_ve_kapilar(self):
        b = structured_box(1, 1, 1, 1, 1, 1)
        M = assemble_mass(b.nodes, b.elems, np.ones(6)).toarray()
        assert np.allclose(M[0::3, 1::3], 0.0)
        assert np.linalg.eigvalsh(M).min() > 0.0
        for kotu in (np.zeros(6), np.full(6, np.nan), np.ones(5)):
            with pytest.raises(MassError):
                assemble_mass(b.nodes, b.elems, kotu)
        with pytest.raises(MassError):
            conical_rule(0)


class TestAnalitikKaynak:
    """Analitik modülün kendisi sınır durumlarıyla denetlenir."""

    def test_rayleigh_lamb_kirchhoff_limiti(self):
        for h in (0.03, 0.01):
            w = ma.rayleigh_lamb_antisymmetric(1.0, h, mc.E, mc.NU, mc.RHO)
            kir = h * math.sqrt(mc.E / (12 * mc.RHO * (1 - mc.NU ** 2)))
            # kesin düşük frekans düzeltmesi κ = 5/(6 − ν) (Mindlin biçimi)
            kap = 5 / (6 - mc.NU)
            duz = -(h ** 2) / 24 * (1 + 2 / (kap * (1 - mc.NU)))
            # h = 0,01'de fark 1,8e-5; tanh terimleri birbirini götürdüğünden kök
            # platforma göre 4e-7 oynar (Linux, ölçüldü): mutlak pay 6e-7.
            assert w / kir - 1 == pytest.approx(duz, rel=2e-2, abs=6e-7)

    def test_nafems_kapali_formu_mindlin_plakasidir(self):
        # EK 1: FV52 "closed form" = Mindlin, κ = π²/12 (3B kesin değil)
        D = mc.E / (12 * (1 - mc.NU ** 2))
        S = math.pi ** 2 / 12 * mc.E / (2 * (1 + mc.NU))
        A, J = mc.RHO, mc.RHO / 12
        for (m, n), ref in (((1, 1), 45.897), ((1, 2), 109.44),
                            ((2, 2), 167.89)):
            k2 = (math.pi / 10) ** 2 * (m * m + n * n)
            b = A * (S + D * k2) + J * S * k2
            c = S * k2 * (S + D * k2) - S * S * k2
            w = math.sqrt((b - math.sqrt(b * b - 4 * A * J * c)) / (2 * A * J))
            assert w / (2 * math.pi) == pytest.approx(ref, rel=1e-4)
            kesin = ma.rayleigh_lamb_antisymmetric(
                math.sqrt(k2), 1.0, mc.E, mc.NU, mc.RHO) / (2 * math.pi)
            assert 0 < kesin / ref - 1 < 6e-3

    def test_timoshenko_euler_limiti(self):
        for tur in ('cantilever', 'free'):
            for n in (1, 2):
                h = 1e-3
                f = ma.timoshenko_beam(tur, n, 1.0, h * h, h ** 4 / 12, mc.E,
                                       mc.NU, mc.RHO,
                                       ma.cowper_rectangle(mc.NU))
                eb = ma.euler_beta_l(tur, n) ** 2 * h * math.sqrt(
                    mc.E / (12 * mc.RHO)) / (2 * math.pi)
                assert f == pytest.approx(eb, rel=1e-4)
        assert ma.euler_cantilever_mass_ratio(1) == pytest.approx(0.613,
                                                                  abs=1e-3)


class TestM1PDalgasi:
    def test_kesin_cozum_mertebe_ve_etkin_kutle(self):
        ex = [ma.p_wave_column(mc.E, mc.NU, mc.RHO, 1.0, i) for i in (1, 3)]
        hata = []
        for n in ((4, 1, 1), (8, 2, 2), (16, 4, 4)):
            r = solve_modal(mc.p_wave_column_model(n), 3)
            assert r.n_rigid == 0
            hata.append(r.frequencies_hz[0] / ex[0][0] - 1)
            if n == (8, 2, 2):
                assert abs(hata[-1]) <= 1e-4
                assert abs(r.frequencies_hz[2] / ex[1][0] - 1) <= 5e-3
                assert r.effective_mass_ratio[0, 0] == pytest.approx(
                    ex[0][1], abs=1e-3)
                assert r.effective_mass_ratio[2, 0] == pytest.approx(
                    ex[1][1], abs=1e-3)
        assert 0 < hata[2] <= 1e-5
        for a, b in zip(hata[:-1], hata[1:]):
            assert 3.5 <= math.log2(a / b) <= 4.5

    def test_butun_modlarin_katilimi_ve_belirlenimcilik(self):
        # Σ Γ² = (M r)_fᵀ M_ff⁻¹ (M r)_f (tam taban özdeşliği)
        m = mc.p_wave_column_model((2, 1, 1))
        n_f = solve_modal(m, 1).info['n_free']
        r = solve_modal(m, n_f - 2)
        s = solve_modal(m, n_f - 2)
        assert np.array_equal(r.frequencies_hz, s.frequencies_hz)
        toplam = r.cumulative_ratio[-1, 0]
        rho = np.full(m.n_elems, mc.RHO)
        M = assemble_mass(m.nodes, m.elements, rho).toarray()
        rx = np.tile([1.0, 0, 0], m.n_nodes)
        from hrma.fea3d.solve3d import _kisitlar
        f = np.setdiff1d(np.arange(m.n_dof), _kisitlar(m)[0])
        g = (M @ rx)[f]
        kesin = g @ np.linalg.solve(M[np.ix_(f, f)], g) / (rx @ M @ rx)
        # son (en yüksek) mod eksik: toplam kesin değerin altında, yakın
        assert toplam <= kesin + 1e-12
        assert toplam == pytest.approx(kesin, abs=0.02)


class TestM2M3Kiris:
    L, B, H = mc.BEAM
    N = (24, 3, 3)

    def _tim(self, tur, k, eksen):
        A = self.B * self.H
        I = self.H * self.B ** 3 / 12 if eksen == 'y' else \
            self.B * self.H ** 3 / 12
        return ma.timoshenko_beam(tur, k, self.L, A, I, mc.E, mc.NU, mc.RHO,
                                  ma.cowper_rectangle(mc.NU))

    def test_ankastre(self):
        r = solve_modal(mc.beam_model(self.N), 8)
        f, p = r.frequencies_hz, r.effective_mass_ratio
        for i, k, e in ((0, 1, 'y'), (1, 1, 'z'), (2, 2, 'y'), (3, 2, 'z')):
            assert f[i] == pytest.approx(self._tim('cantilever', k, e),
                                         rel=0.01)
            yon = 1 if e == 'y' else 2
            assert p[i, yon] == pytest.approx(
                ma.euler_cantilever_mass_ratio(k), abs=0.02)
        eks = int(np.argmax(p[:, 0]))
        assert f[eks] == pytest.approx(math.sqrt(mc.E / mc.RHO) / 4, rel=0.01)
        bur = int(np.argmax(p[:, 3]))
        a, b = self.H / 2, self.B / 2
        J = a * b ** 3 * (16 / 3 - 3.36 * b / a * (1 - (b / a) ** 4 / 12))
        Ip = self.B * self.H * (self.B ** 2 + self.H ** 2) / 12
        G = mc.E / (2 * (1 + mc.NU))
        assert f[bur] == pytest.approx(
            math.sqrt(G * J / (mc.RHO * Ip)) / 4, rel=0.03)
        assert r.info['sturm']['complete'] is True

    def test_serbest_serbest_rijit_modlar(self):
        r = solve_modal(mc.beam_model(self.N, clamped=False), 4)
        assert r.n_rigid == 6
        assert np.all(r.frequencies_hz[:6] == 0.0)
        f = r.frequencies_hz[6:]
        for i, k, e in ((0, 1, 'y'), (1, 1, 'z'), (2, 2, 'y'), (3, 2, 'z')):
            assert f[i] == pytest.approx(self._tim('free', k, e), rel=0.005)
        assert r.effective_mass_ratio[:6].sum(axis=0) == pytest.approx(
            np.ones(6), abs=1e-6)
        assert np.max(r.effective_mass_ratio[6:, :3]) <= 1e-6

    def test_ince_serbest_levha_reddedilmez(self):
        # t/L = 1/500: ham rijit ω² gürültüsü esnek moda göre 3e-6'dır;
        # bağıl eşik bu doğru çözümü reddediyordu. Kirchhoff (Leissa 1973,
        # J. Sound Vib. 31; sayfa doğrulanmadı): ω a² √(ρh/D) = 13,489
        h = 0.002
        r = solve_modal(mc.box_model(structured_box(1, 1, h, 8, 8, 1), ()), 2)
        assert r.n_rigid == 6
        D = mc.E * h ** 2 / (12 * mc.RHO * (1 - mc.NU ** 2))
        assert 2 * math.pi * r.frequencies_hz[6] == pytest.approx(
            13.489 * math.sqrt(D), rel=0.05)
        assert r.info['rayleigh_rel_max'] < 1e-4
        # daha narin cisimde çift hassasiyet yetmez: sayı değil adlı ret
        with pytest.raises(ModalError):
            solve_modal(mc.box_model(structured_box(1, 1, 2e-4, 8, 8, 1),
                                     ()), 2)

    def test_sturm_sayimi_bagimsiz(self):
        # yoğun özdeğer çözümüne karşı eylemsizlik sayımı
        import scipy.linalg as sla
        from hrma.fea3d.solve3d import assemble_model
        m = mc.beam_model((4, 1, 1), clamped=False)
        K = assemble_model(m)[0]
        M = assemble_mass(m.nodes, m.elements, np.full(m.n_elems, mc.RHO))
        w = sla.eigh(K.toarray(), M.toarray(), eigvals_only=True)
        for j in (6, 9, 20, 60):
            s = 0.5 * (w[j - 1] + w[j]) if j > 6 else 0.5 * w[6]
            assert inertia_count(K, M, s) == j


class TestM4M5M6Plaka:
    def test_sert_mesnet_kesin_3b(self):
        ref = ma.hard_ss_plate_spectrum(10.0, 1.0, mc.E, mc.NU, mc.RHO)
        hata, sev = [], []
        for n in ((4, 4, 1), (8, 8, 2), (12, 12, 3)):
            m = mc.hard_ss_plate_model(n)
            r = solve_modal(m, 9)
            hata.append(r.frequencies_hz[0] / ref[0][0] - 1)
            sev.append({'n_cells': m.n_elems, 'solver_ok': True,
                        'value': float(r.frequencies_hz[0]),
                        'residual_rel': r.info['residual_rel']})
        for i in range(9):
            assert r.frequencies_hz[i] == pytest.approx(ref[i][0], rel=0.01)
        assert 0 < hata[2] <= 2e-3
        assert 3 <= math.log(hata[0] / hata[1]) / math.log(2) <= 5
        assert 3 <= math.log(hata[1] / hata[2]) / math.log(1.5) <= 5
        g = frequency_ladder(sev)
        assert g['gate_open'] and g['p_formal'] == 4.0 and g['p_min'] == 2.0
        assert abs(ref[0][0] / r.frequencies_hz[0] - 1) <= g['GCI_fine21']

    def test_fv52_ozgun_mesnet(self):
        r = solve_modal(mc.fv52_model((8, 8, 2)), 7)
        assert r.n_rigid == 3
        assert r.frequencies_hz[3:] == pytest.approx(mc.FV52_REF_HZ, rel=0.05)

    def test_fv32_konik_membran(self):
        r = solve_modal(mc.fv32_model((16, 8, 1)), 6)
        assert r.frequencies_hz == pytest.approx(mc.FV32_REF_HZ, rel=0.01)


class TestM7OnGerilme:
    @pytest.fixture(scope='class')
    def serit(self):
        m = mc.strip_model((16, 1, 2))
        r = solve_modal(m, 2)
        assert r.n_rigid == 1            # x ötelemesi serbest
        k = [mc.strip_wave_number(i) for i in (1, 2)]
        for i in (0, 1):
            assert r.frequencies_hz[1 + i] == pytest.approx(
                ma.rayleigh_lamb_antisymmetric(
                    k[i], mc.STRIP[2], mc.E, mc.NU, mc.RHO) / (2 * math.pi),
                rel=0.005)
        return m, r, k, mc.RHO * r.eigenvalues[1] / k[0] ** 2

    @staticmethod
    def _duzgun(m, s):
        a = np.zeros((m.n_elems, 4, 6))
        a[:, :, 0] = s
        return PrestressState(a, 'düzgün σ_xx')

    @pytest.mark.parametrize('oran', [0.5, -0.5])
    def test_kesin_kayma(self, serit, oran):
        m, r0, k, s1 = serit
        r = solve_modal(m, 2, prestress=self._duzgun(m, oran * s1))
        for i in (0, 1):
            kesin = oran * s1 * k[i] ** 2 / mc.RHO
            assert r.eigenvalues[1 + i] - r0.eigenvalues[1 + i] == \
                pytest.approx(kesin, rel=1e-3)

    @pytest.mark.parametrize('oran', [-1.0, -1.05, -5.0])
    def test_burkulma_ustu_adli_hata(self, serit, oran):
        m, _, _, s1 = serit
        with pytest.raises(ModalInstabilityError):
            solve_modal(m, 2, prestress=self._duzgun(m, oran * s1))

    def test_kararsiz_mod_sayisi(self, serit):
        # n. eğilme modu −σ₀ > ρω_n²/k_n²'de kararsızlaşır (Rayleigh–Lamb);
        # −5·σ₁'de n = 1 ve 2 kararsız, n = 3 kararlıdır
        m, _, _, s1 = serit
        w = [ma.rayleigh_lamb_antisymmetric(
            mc.strip_wave_number(n), mc.STRIP[2], mc.E, mc.NU, mc.RHO)
            / mc.strip_wave_number(n) for n in (1, 2, 3)]
        beklenen = sum((x / w[0]) ** 2 < 5.0 for x in w)
        assert beklenen == 2
        with pytest.raises(ModalInstabilityError, match='2 kararsız mod'):
            solve_modal(m, 2, prestress=self._duzgun(m, -5.0 * s1))

    def test_geometrik_rijitlik_ozellikleri(self, serit):
        m = serit[0]
        s = np.random.default_rng(3).normal(size=(m.n_elems, 4, 6))
        K = geometric_stiffness(m.nodes, m.elements, s)
        assert abs(K - K.T).max() < 1e-12 * abs(K).max()
        # öteleme gerilim üretmez: K_σ · sabit = 0
        assert np.max(np.abs(K @ np.tile([1.0, 2, 3], m.n_nodes))) < \
            1e-11 * abs(K).max()

    def test_statik_adimdan(self):
        # çekme frekansı artırır; büyüklük: kiriş ω² kayması ≈ N·∫w'²/∫ρAw²
        m = mc.beam_model((12, 2, 2), end_tension=200e6)
        st = solve_static(m)
        on = prestress_from_result(m, st)
        assert np.mean(on.stress_gauss[:, :, 0]) == pytest.approx(200e6,
                                                                  rel=0.02)
        f0 = solve_modal(m, 2).frequencies_hz
        r = solve_modal(m, 2, prestress=on)
        assert np.all(r.frequencies_hz > f0)
        assert 'statik' in r.info['prestress']


class TestKisitlarVeKapilar:
    def test_ayna_mpc_bc_ile_ayni(self):
        b = structured_box(1, 0.2, 0.2, 4, 1, 1)
        kok = DisplacementBC('kok', 'N_X0', (0, 1, 2))
        a = solve_modal(mc.box_model(b, (kok, DisplacementBC(
            'orta', 'N_Y0', (1,)))), 3)
        c = solve_modal(mc.box_model(b, (kok,), mpcs=(MirrorSymmetry(
            'ayna', 'N_Y0', (0, 0, 0), (0, 1, 0)),)), 3)
        assert c.frequencies_hz == pytest.approx(a.frequencies_hz, rel=1e-9)
        assert c.info['symmetry_note'] and not a.info['symmetry_note']

    @staticmethod
    def _iki_kutu(kaydir):
        """[0,½]×[0,.2]² + ``kaydir`` kadar ötelenmiş kopyası (ayrık)."""
        b = structured_box(0.5, 0.2, 0.2, 2, 1, 1)
        n, e = b.nodes.shape[0], b.elems.shape[0]
        X = np.vstack([b.nodes, b.nodes + np.asarray(kaydir)])
        E = np.vstack([b.elems, b.elems + n])
        g = {'ALL': ('element', np.arange(2 * e)),
             'A': ('node', b.groups['N_X1'][1]),
             'B': ('node', b.groups['N_X0'][1] + n),
             'KOK': ('node', b.groups['N_X0'][1])}
        return Tet10Mesh(X, E, g, b.generator, b.params, {})

    def test_bag_denklemi_tek_parca_ile_ayni(self):
        m = self._iki_kutu((0.5, 0, 0))
        cift = tie_pairs_by_geometry(m.nodes, m.groups['A'][1],
                                     m.groups['B'][1])
        kok = (DisplacementBC('kok', 'KOK', (0, 1, 2)),)
        r = solve_modal(mc.box_model(m, kok, mpcs=(
            tie_equation('bag', cift),)), 4)
        tek = structured_box(1.0, 0.2, 0.2, 4, 1, 1)
        t = solve_modal(mc.box_model(tek, (DisplacementBC(
            'kok', 'N_X0', (0, 1, 2)),)), 4)
        assert r.frequencies_hz == pytest.approx(t.frequencies_hz, rel=1e-9)
        assert r.effective_mass_ratio == pytest.approx(
            t.effective_mass_ratio, abs=1e-9)
        # bağ yokken ikinci gövde serbest: 6 rijit mod
        assert solve_modal(mc.box_model(m, kok), 1).n_rigid == 6

    def test_menteseli_mekanizma_adli_hata(self):
        # iki kutu yalnız bir KENAR çizgisini paylaşır: 6 değil 7 sıfır mod
        m = self._iki_kutu((0.5, 0.2, 0.0))
        X, E = m.nodes, m.elems.copy()
        n = X.shape[0] // 2
        for j in range(n, 2 * n):
            d = np.linalg.norm(X[:n] - X[j], axis=1)
            if d.min() < 1e-12:
                E[E == j] = int(np.argmin(d))
        kul = np.unique(E)
        yeni = -np.ones(X.shape[0], dtype=np.int64)
        yeni[kul] = np.arange(kul.size)
        ag = Tet10Mesh(X[kul], yeni[E], {'ALL': m.groups['ALL']}, m.generator,
                       m.params, {})
        with pytest.raises(ModalError, match='rijit mod uyuşmazlığı'):
            solve_modal(mc.box_model(ag, ()), 3)

    def test_yogunluk_yok(self):
        b = structured_box(1, 1, 1, 1, 1, 1)
        with pytest.raises(MassError, match='yoğunluk'):
            solve_modal(mc.box_model(b, (), rho=None), 1)

    def test_tavan_ve_olculmus_sinir(self):
        olcum = MODAL_LIMITS['measurements']
        asan = {k['n_dof'] for k in olcum if not k['within_budget']}
        assert MODAL_MAX_DOF == max(k['n_dof'] for k in olcum if k['case']
                                    == 'kup' and k['n_dof'] not in asan)
        b = structured_box(1, 1, 1, 12, 12, 12, max_nodes=40000)
        with pytest.raises(SolverLimitError, match='ağ sınırı'):
            solve_modal(mc.box_model(b, ()), 1)

    def test_cevrimsel_beyan_ister(self):
        c = structured_cylinder_sector(0.05, 0.06, 0.05, 1, 2, 1)
        from hrma.fea3d.constraints3d import cyclic_pairs_by_geometry
        p = cyclic_pairs_by_geometry(c.nodes, c.groups['N_SYM_A'][1],
                                     c.groups['N_SYM_B'][1], 4, (0, 0, 0),
                                     (0, 0, 1))
        m = mc.box_model(c, (DisplacementBC('z', 'N_Z0', (0, 1, 2)),), mpcs=(
            CyclicSymmetry('cev', p, 4, (0, 0, 0), (0, 0, 1)),))
        with pytest.raises(UnsupportedFeatureError, match='açıkça beyan'):
            solve_modal(m, 1)
        with pytest.raises(UnsupportedFeatureError):
            solve_modal(m, 1, cyclic_harmonic_index=2)
        r = solve_modal(m, 2, cyclic_harmonic_index=0)
        assert 'harmonik indeks 0' in r.info['symmetry_note'][0]

    def test_onyuk_ve_aralik_reddedilir(self):
        import dataclasses
        b = structured_box(1, 1, 1, 2, 1, 1)
        m = mc.box_model(b, ())
        g = GapPairs('ara', np.array([[0, 5]]), (1.0, 0, 0), 0.0)
        with pytest.raises(UnsupportedFeatureError, match='aralık'):
            solve_modal(dataclasses.replace(m, gaps=(g,)), 1)
        p = Pretension('civata', 'X1', 'force', 1.0)
        with pytest.raises(UnsupportedFeatureError, match='ön yük'):
            solve_modal(dataclasses.replace(m, mpcs=(p,)), 1)

    def test_on_gerilme_kapilari(self):
        m = mc.beam_model((2, 1, 1), clamped=False)
        s = PrestressState(np.zeros((m.n_elems, 4, 6)), 'sıfır')
        with pytest.raises(UnsupportedFeatureError, match='dönme'):
            solve_modal(m, 1, prestress=s)
        k = mc.beam_model((2, 1, 1), end_tension=1e6)
        with pytest.raises(ModalError, match='başka bir ağın'):
            solve_modal(k, 1, prestress=PrestressState(np.zeros((3, 4, 6)),
                                                       'x'))
        with pytest.raises(ModalError, match='imza'):
            prestress_from_result(mc.beam_model((1, 2, 1)),
                                  solve_static(k))
        with pytest.raises(ModalError, match='künye'):
            PrestressState(np.zeros((1, 4, 6)), ' ')
        with pytest.raises(ModalError):
            solve_modal(k, 1, prestress=np.zeros((k.n_elems, 4, 6)))

    @pytest.mark.parametrize('n', [0, -1, True, 2.0, 10 ** 6])
    def test_mod_sayisi_kapisi(self, n):
        with pytest.raises(ModalError):
            solve_modal(mc.beam_model((2, 1, 1)), n)


class TestGci:
    def _sev(self, v, r=1e-12):
        return [{'n_cells': n, 'value': x, 'solver_ok': True,
                 'residual_rel': r} for n, x in zip((64, 512, 4096), v)]

    def test_formel_mertebe_esigi_sikilasir(self):
        # p = 1,5: gerilme eşiği (1,0) açar, frekans eşiği (2,0) kapatır
        v = [1 + 0.1 * 2 ** (-1.5 * k) for k in range(3)]
        g = frequency_ladder(self._sev(v))
        assert g['p'] == pytest.approx(1.5, abs=1e-6)
        assert g['status3d'] == 'not_asymptotic' and not g['gate_open']
        assert ladder_with_order(self._sev(v), 2.0, 'x')['gate_open']
        assert frequency_ladder(self._sev(
            [1 + 0.1 * 2.0 ** (-4 * k) for k in range(3)]))['gate_open']

    def test_dusuk_formel_mertebe_reddedilir(self):
        with pytest.raises(GCI3DError):
            ladder_with_order(self._sev([1, 2, 3]), 1.0, 'x')


def test_basinc_olu_yuk_esdegeri():
    """M9b yardımcı vakası: ölü yük bileşkesi basınç bileşkesine eşit."""
    a = mc.beam_model((4, 2, 2), end_tension=1e6)
    b = mc.beam_model((4, 2, 2), end_tension=1e6, dead_load=True)
    ua, ub = (solve_static(x).displacement for x in (a, b))
    assert np.max(np.abs(ua - ub)) < 1e-9 * np.max(np.abs(ua))
    assert isinstance(a.loads[0], PressureLoad)
    assert isinstance(b.groups['N_YUK0'], Group)

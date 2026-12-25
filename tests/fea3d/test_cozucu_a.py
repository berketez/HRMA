"""F1a — kendi tet10 3B FEA çözücümüzün bekçileri (``hrma/fea3d``).

Kanıt paketi (rapor ``docs/scofield/raw/OH/V31/fea3d/rapor.md``):
* eleman: Kronecker / kısmi birlik, kesin integrasyon derecesi (Gauss 4 nokta
  derece 2; Dunavant 6 nokta derece 4), D matrisinin özdeğerleri (3K, 2μ),
  K_e simetri + tam 6 sıfır özdeğer (rijit cisim), Jakobiyen bekçisi;
* toplama: blok boyu değişmezliği, rijit cisim çekirdeği, basınç yükünün
  kapalı biçimleri (düz yüz p·A/3, kapalı yüzeyde net sıfır, çeyrek
  silindirde izdüşüm alanı), gövde kuvveti Σf = b·V;
* sabit gerinim YAMA TESTİ (çarpıtılmış ağ, iç düğümler serbest) — makine
  hassasiyeti;
* çözücü ikinci yolu (CG+Jacobi, GMRES+ILU) ⟷ SuperLU;
* topoloji: gmsh ve CalculiX düğüm sıraları kaynaklarından LİTERAL olarak
  burada yazılıdır (ürün tablosundan bağımsız) — 9↔10 takası bekçisi;
* model sözleşmesi ve kapıları; ikili yükleyici; yüzey.
V1 Lamé ayrı dosyadadır (``test_v1_lame.py``).
"""

import math
import subprocess
import sys

import numpy as np
import pytest

from hrma.fea3d import binaries
from hrma.fea3d.assembly3d import (DUNAVANT6_POINTS, DUNAVANT6_WEIGHTS,
                                   assemble_stiffness, body_force_load,
                                   nodal_force_load, pressure_load,
                                   tri6_shape_functions)
from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       NODE_NATURAL_COORDS,
                                       NonPositiveJacobianError,
                                       check_jacobians, elasticity_matrix,
                                       element_stiffness, element_volumes,
                                       shape_functions, von_mises)
from hrma.fea3d.mesh_primitives import (MeshLimitError, MeshPrimitiveError,
                                        structured_box,
                                        structured_cylinder_sector)
from hrma.fea3d.model import (BodyForceLoad, CyclicSymmetry, DisplacementBC,
                              FilmLoad, GapPairs, Group, Material3D, Model3D,
                              Model3DError, ModelInputs, ModelMeta,
                              NodalForceLoad, PressureLoad, Pretension,
                              StaleSignatureError, Step, TemperatureField)
from hrma.fea3d.recovery3d import nodal_spr, recover_stresses
from hrma.fea3d.signature3d import model_mesh_signature
from hrma.fea3d.solve3d import (SolverError, SolverLimitError,
                                UnsupportedFeatureError, solve_static)
from hrma.fea3d.surface import (SurfaceError, boundary_faces, face_normals,
                                face_triangles)
from hrma.mesh._girdi import EmptySetError
from hrma.mesh.topology import TET10_EDGES, TET10_TO_CCX
from tests.bagimlilik_kapisi import kurulu_mu

E_CELIK = 200.0e9
NU_CELIK = 0.30
BUYUK = 10 ** 7          # ölçüm/test için açık tavan (ürün tavanı ayrı bekçide)

#: gmsh kılavuzu "Node ordering", Tetrahedron10 şekli: 4 (0-1), 5 (1-2),
#: 6 (2-0), 7 (3-0), 8 (3-2), 9 (3-1). Ürün tablosundan BAĞIMSIZ literal.
GMSH_TET10_KENARLARI = ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1))
#: CalculiX/Abaqus C3D10 (1 tabanlı): 5 (1-2), 6 (2-3), 7 (3-1), 8 (1-4),
#: 9 (2-4), 10 (3-4) → 0 tabanlı kenar listesi.
CCX_C3D10_KENARLARI = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))


def _malz():
    return Material3D(E=E_CELIK, nu=NU_CELIK, source='test: çelik')


def _kutu_modeli(m, bcs, loads=(), step_loads=(), **kw):
    groups = {k: Group(*v) for k, v in m.groups.items()}
    return Model3D(nodes=m.nodes, elements=m.elems, element_type='tet10',
                   groups=groups, materials={'c': _malz()},
                   sections={'ALL': 'c'}, bcs=bcs, loads=loads,
                   steps=(Step('s', 'static', step_loads, ('displacement',)),),
                   meta=ModelMeta(None, None, None),
                   inputs=ModelInputs(design_cycles=None),
                   mesh_generator=m.generator, mesh_params=m.params, **kw)


def _carpit(m, genlik, tohum):
    """İç köşe düğümlerini tohumlu kaydırır, orta düğümleri yeniden kenar
    ortasına koyar (düz kenarlı, çarpık ağ)."""
    rng = np.random.default_rng(tohum)
    X = m.nodes.copy()
    kose = np.unique(m.elems[:, :4])
    sinir = np.zeros(len(X), bool)
    for ad, (tur, ids) in m.groups.items():
        if tur == 'node':
            sinir[ids] = True
    ic = np.setdiff1d(kose, np.nonzero(sinir)[0])
    X[ic] += genlik * rng.uniform(-1, 1, size=(ic.size, 3))
    for k, (i, j) in enumerate(TET10_EDGES):
        X[m.elems[:, 4 + k]] = 0.5 * (X[m.elems[:, i]] + X[m.elems[:, j]])
    return X


# ---------------------------------------------------------------------------
# Topoloji: kaynak literalleriyle (ürün tablosundan bağımsız)
# ---------------------------------------------------------------------------
class TestDugumSirasi:
    def test_gmsh_sirasi(self):
        assert [frozenset(k) for k in TET10_EDGES] == \
            [frozenset(k) for k in GMSH_TET10_KENARLARI]

    def test_ccx_permutasyonu_9_10_takasi(self):
        hrma = [frozenset(k) for k in TET10_EDGES]
        ccx = [frozenset(k) for k in CCX_C3D10_KENARLARI]
        for c_konum, h_konum in enumerate(TET10_TO_CCX[4:]):
            assert ccx[c_konum] == hrma[h_konum - 4]
        assert TET10_TO_CCX[:8] == tuple(range(8))
        assert TET10_TO_CCX[8:] == (9, 8)

    def test_kutu_aginda_orta_dugumler_kenar_ortasinda(self):
        m = structured_box(1.0, 2.0, 3.0, 2, 2, 2, max_nodes=BUYUK)
        X = m.nodes
        for k, (i, j) in enumerate(GMSH_TET10_KENARLARI):
            orta = 0.5 * (X[m.elems[:, i]] + X[m.elems[:, j]])
            assert np.max(np.abs(X[m.elems[:, 4 + k]] - orta)) < 1e-15

    @pytest.mark.skipif(not kurulu_mu('gmsh'),
                        reason='gmsh kurulu değil — üçüncü yol (gerçek gmsh '
                               'tet10 sırası) koşamaz')
    def test_gercek_gmsh_tet10_sirasi(self):
        """gmsh'in ürettiği tet10'da orta düğüm k, ``TET10_EDGES[k]`` kenarının
        ortasındadır (ayrı süreç: gmsh C++ çekirdeği test sürecini etkilemez)."""
        betik = (
            'import gmsh, json, numpy as np\n'
            'gmsh.initialize(interruptible=False)\n'
            'gmsh.option.setNumber("General.Terminal", 0)\n'
            'gmsh.model.add("t")\n'
            'gmsh.model.occ.addBox(0, 0, 0, 1, 1, 1)\n'
            'gmsh.model.occ.synchronize()\n'
            'gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.5)\n'
            'gmsh.model.mesh.generate(3)\n'
            'gmsh.model.mesh.setOrder(2)\n'
            't, x, _ = gmsh.model.mesh.getNodes()\n'
            'X = {int(a): x[3*i:3*i+3] for i, a in enumerate(t)}\n'
            'ty, _, en = gmsh.model.mesh.getElements(3)\n'
            'assert list(ty) == [11]\n'
            'E = np.array(en[0], dtype=np.int64).reshape(-1, 10)\n'
            'out = [[float(np.max(np.abs(np.array(X[r[4+k]]) - 0.5*(np.array(X[r[i]]) + np.array(X[r[j]])))))'
            ' for k, (i, j) in enumerate(%r)] for r in E]\n'
            'print(json.dumps([len(E), max(max(o) for o in out)]))\n'
            'gmsh.finalize()\n' % (TET10_EDGES,))
        cikti = subprocess.run([sys.executable, '-c', betik],
                               capture_output=True, text=True, timeout=120)
        assert cikti.returncode == 0, cikti.stderr[-2000:]
        import json
        n, hata = json.loads(cikti.stdout.strip().splitlines()[-1])
        assert n > 0 and hata < 1e-12


# ---------------------------------------------------------------------------
# Eleman
# ---------------------------------------------------------------------------
def _monom_integrali(a, b, c):
    """∫_tet ξ^a η^b ζ^c dV = a! b! c! / (a+b+c+3)! (başvuru tet)."""
    return (math.factorial(a) * math.factorial(b) * math.factorial(c)
            / math.factorial(a + b + c + 3))


class TestTet10Eleman:
    def test_kronecker_ve_kismi_birlik(self):
        N, dN = shape_functions(NODE_NATURAL_COORDS)
        assert np.max(np.abs(N - np.eye(10))) < 1e-15
        rng = np.random.default_rng(1)
        p = rng.dirichlet(np.ones(4), size=50)[:, 1:]
        N, dN = shape_functions(p)
        assert np.max(np.abs(N.sum(axis=1) - 1.0)) < 1e-14
        assert np.max(np.abs(dN.sum(axis=1))) < 1e-13

    def test_turev_sonlu_farkla(self):
        p = np.array([0.2, 0.15, 0.3])
        _, dN = shape_functions(p)
        h = 1e-6
        for k in range(3):
            e = np.zeros(3)
            e[k] = h
            fark = (shape_functions(p + e)[0] - shape_functions(p - e)[0]) / (2 * h)
            assert np.max(np.abs(fark[0] - dN[0, :, k])) < 1e-8

    def test_gauss4_derece_2_kesin_derece_3_degil(self):
        x, y, z = GAUSS4_POINTS.T
        for a in range(3):
            for b in range(3 - a):
                for c in range(3 - a - b):
                    q = np.sum(GAUSS4_WEIGHTS * x ** a * y ** b * z ** c)
                    assert q == pytest.approx(_monom_integrali(a, b, c),
                                              abs=1e-15)
        q3 = np.sum(GAUSS4_WEIGHTS * x ** 3)
        assert abs(q3 - _monom_integrali(3, 0, 0)) > 1e-5

    def test_dunavant6_derece_4_kesin(self):
        r, s = DUNAVANT6_POINTS.T
        for a in range(5):
            for b in range(5 - a):
                kesin = (math.factorial(a) * math.factorial(b)
                         / math.factorial(a + b + 2))
                q = np.sum(DUNAVANT6_WEIGHTS * r ** a * s ** b)
                assert q == pytest.approx(kesin, abs=1e-14)
        N, _ = tri6_shape_functions(DUNAVANT6_POINTS)
        assert np.max(np.abs(N.sum(axis=1) - 1.0)) < 1e-14

    def test_D_ozdegerleri(self):
        D = elasticity_matrix(E_CELIK, NU_CELIK)
        assert np.max(np.abs(D - D.T)) == 0.0
        K = E_CELIK / (3 * (1 - 2 * NU_CELIK))
        mu = E_CELIK / (2 * (1 + NU_CELIK))
        ozd = np.sort(np.linalg.eigvalsh(D))
        beklenen = np.sort([3 * K, 2 * mu, 2 * mu, mu, mu, mu])
        assert np.max(np.abs(ozd / beklenen - 1.0)) < 1e-13

    def test_Ke_simetri_ve_alti_rijit_mod(self):
        m = structured_box(0.01, 0.02, 0.015, 1, 1, 1, max_nodes=BUYUK)
        X = _carpit(m, 0.0, 0)[m.elems]
        Ke = element_stiffness(X, elasticity_matrix(E_CELIK, NU_CELIK))
        for k in Ke:
            assert np.max(np.abs(k - k.T)) <= 1e-12 * np.max(np.abs(k))
            ozd = np.sort(np.linalg.eigvalsh(k))
            assert np.all(np.abs(ozd[:6]) < 1e-9 * ozd[-1])
            assert ozd[6] > 1e-6 * ozd[-1]

    def test_hacim_kesin(self):
        m = structured_box(0.3, 0.2, 0.1, 2, 3, 2, max_nodes=BUYUK)
        V = element_volumes(m.nodes[m.elems])
        assert V.sum() == pytest.approx(0.3 * 0.2 * 0.1, rel=1e-13)
        assert np.all(V > 0)

    def test_jakobiyen_bekcisi_ters_eleman(self):
        m = structured_box(1.0, 1.0, 1.0, 1, 1, 1, max_nodes=BUYUK)
        X = m.nodes[m.elems].copy()
        X[2] = X[2][[0, 2, 1, 3, 6, 5, 4, 9, 8, 7]]  # köşe 1↔2 + uyumlu orta
        with pytest.raises(NonPositiveJacobianError) as bilgi:
            check_jacobians(X)
        assert list(bilgi.value.elements) == [2]

    def test_jakobiyen_bekcisi_dejenere_ve_kosede_ters(self):
        m = structured_box(1.0, 1.0, 1.0, 1, 1, 1, max_nodes=BUYUK)
        X = m.nodes[m.elems].copy()
        duz = X[0].copy()
        duz[3] = duz[0] + 0.5 * (duz[1] - duz[0]) + 0.5 * (duz[2] - duz[0])
        for k, (i, j) in enumerate(TET10_EDGES):
            duz[4 + k] = 0.5 * (duz[i] + duz[j])
        with pytest.raises(NonPositiveJacobianError):
            check_jacobians(duz[None])
        # Çeyrek nokta ötesi: kenar 0-1'in orta düğümü köşe 0'a L/5 uzaklıkta
        # (L/4'te det J köşede tam sıfırdır — çeyrek nokta tekilliği). Gauss
        # noktalarında det J > 0 KALIR; bekçi düğüm noktalarına da bakar.
        egri = X[0].copy()
        egri[4] = egri[0] + 0.2 * (egri[1] - egri[0])
        from hrma.fea3d.elements_tet10 import jacobians
        _, dN = shape_functions(GAUSS4_POINTS)
        assert all(jacobians(egri[None], dN[g])[1][0] > 0 for g in range(4))
        with pytest.raises(NonPositiveJacobianError):
            check_jacobians(egri[None])

    def test_von_mises_saf_kayma_ve_tek_eksen(self):
        assert von_mises(np.array([1.0, 0, 0, 0, 0, 0])) == pytest.approx(1.0)
        assert von_mises(np.array([0, 0, 0, 0, 0, 1.0])) == \
            pytest.approx(math.sqrt(3.0))


# ---------------------------------------------------------------------------
# Toplama ve yükler
# ---------------------------------------------------------------------------
class TestToplama:
    def test_blok_boyu_degismezligi_ve_simetri(self):
        m = structured_box(0.1, 0.1, 0.1, 2, 2, 1, max_nodes=BUYUK)
        D = elasticity_matrix(E_CELIK, NU_CELIK)
        K = assemble_stiffness(m.nodes, m.elems, D)
        for chunk in (1, 7):
            K2 = assemble_stiffness(m.nodes, m.elems, D, chunk=chunk)
            assert abs(K - K2).max() <= 1e-12 * abs(K).max()
        assert abs(K - K.T).max() <= 1e-12 * abs(K).max()

    def test_rijit_cisim_cekirdegi(self):
        m = structured_box(0.1, 0.05, 0.08, 2, 1, 2, max_nodes=BUYUK)
        X = _carpit(m, 0.004, 3)
        K = assemble_stiffness(X, m.elems, elasticity_matrix(E_CELIK, NU_CELIK))
        olcek = abs(K).max() * 0.1
        for w in np.eye(3):
            rot = np.cross(w, X).reshape(-1)          # küçük dönme ω × x
            assert np.max(np.abs(K @ rot)) < 1e-9 * olcek
            assert np.max(np.abs(K @ np.tile(w, len(X)))) < 1e-9 * olcek

    def test_duz_yuz_basinci_kapali_bicim(self):
        m = structured_box(0.2, 0.3, 0.1, 1, 1, 1, max_nodes=BUYUK)
        yuz = m.groups['Z1'][1]
        p = 2.5e6
        F = pressure_load(m.nodes, m.elems, yuz, p).reshape(-1, 3)
        assert F[:, 2].sum() == pytest.approx(-p * 0.2 * 0.3, rel=1e-13)
        assert np.max(np.abs(F[:, :2])) < 1e-9 * p * 0.06
        # tek yüz: köşelere 0, orta düğümlere p·A/3
        tek = pressure_load(m.nodes, m.elems, yuz[:1], p).reshape(-1, 3)
        from hrma.fea3d.surface import face_node_ids
        d = face_node_ids(m.elems, yuz[:1])[0]
        A = 0.5 * np.linalg.norm(np.cross(m.nodes[d[1]] - m.nodes[d[0]],
                                          m.nodes[d[2]] - m.nodes[d[0]]))
        assert np.max(np.abs(tek[d[:3], 2])) < 1e-9 * p * A
        assert tek[d[3:], 2] == pytest.approx([-p * A / 3] * 3, rel=1e-12)

    def test_kapali_yuzeyde_net_sifir(self):
        m = structured_box(0.1, 0.2, 0.15, 2, 2, 2, max_nodes=BUYUK)
        X = _carpit(m, 0.01, 5)
        F = pressure_load(X, m.elems, boundary_faces(m.elems), 1e6)
        assert np.max(np.abs(F.reshape(-1, 3).sum(axis=0))) < 1e-6

    def test_ceyrek_silindir_izdusum_alani(self):
        """İç basınçta yüzey kuvveti bileşkesi: F_x = F_y = p · r_i · L
        (çeyrek silindirin x ve y düzlemine izdüşüm alanı, eğri orta
        düğümlerle kesin yüzey)."""
        ri, L, p = 0.05, 0.1, 1e7
        m = structured_cylinder_sector(ri, 0.06, L, 1, 6, 2, max_nodes=BUYUK)
        F = pressure_load(m.nodes, m.elems, m.groups['INNER'][1], p)
        Fs = F.reshape(-1, 3).sum(axis=0)
        # θ ∈ [0, π/2] yayında ∫cos θ = ∫sin θ = 1 → F_x = F_y = p r L;
        # 6 bölümlü ikinci dereceden yay yaklaşımı O(h⁴)
        assert Fs[0] == pytest.approx(p * ri * L, rel=2e-4)
        assert Fs[1] == pytest.approx(p * ri * L, rel=2e-4)
        assert abs(Fs[2]) < 1e-6 * p * ri * L

    def test_govde_kuvveti_toplami(self):
        m = structured_box(0.1, 0.2, 0.3, 2, 1, 2, max_nodes=BUYUK)
        b = np.array([0.0, -9.81 * 7800.0, 1.0])
        F = body_force_load(m.nodes, m.elems, np.arange(len(m.elems)), b)
        assert F.reshape(-1, 3).sum(axis=0) == pytest.approx(
            b * 0.1 * 0.2 * 0.3, rel=1e-12)

    def test_dugum_kuvveti(self):
        F = nodal_force_load(5, np.array([1, 3]), [1.0, 2.0, 3.0])
        assert F.reshape(-1, 3)[[1, 3]].tolist() == [[1, 2, 3]] * 2
        assert F.reshape(-1, 3)[[0, 2, 4]].sum() == 0.0


# ---------------------------------------------------------------------------
# Yama testi + çözücü ikinci yolu
# ---------------------------------------------------------------------------
EPS = np.array([1e-4, -2e-4, 3e-4, 5e-5, -4e-5, 6e-5])   # εxx εyy εzz γxy γxz γyz


def _dogrusal_u(X):
    """u = ε·x (simetrik gerinim; γ = 2ε_ij)."""
    exx, eyy, ezz, gxy, gxz, gyz = EPS
    G = np.array([[exx, gxy / 2, gxz / 2], [gxy / 2, eyy, gyz / 2],
                  [gxz / 2, gyz / 2, ezz]])
    return X @ G.T


class TestYamaTesti:
    """Sabit gerinim: sınır düğümlerine u = ε·x verilir, iç düğümler serbest.
    Doğru çözücü iç düğümleri ve gerilmeyi MAKİNE HASSASİYETİYLE üretir."""

    @pytest.fixture(scope='class')
    def cozum(self):
        m = structured_box(1.0, 1.0, 1.0, 2, 2, 2, max_nodes=BUYUK)
        X = _carpit(m, 0.12, 9)
        sinir = np.unique(np.concatenate(
            [ids for ad, (t, ids) in m.groups.items() if t == 'node']))
        U = _dogrusal_u(X)
        groups = {k: Group(*v) for k, v in m.groups.items()}
        bcs = []
        for n in sinir:
            groups[f'P{n}'] = Group('node', np.array([n]))
            for d in range(3):
                bcs.append(DisplacementBC(f'b{n}_{d}', f'P{n}', (d,),
                                          float(U[n, d])))
        model = Model3D(nodes=X, elements=m.elems, element_type='tet10',
                        groups=groups, materials={'c': _malz()},
                        sections={'ALL': 'c'}, bcs=tuple(bcs),
                        steps=(Step('s', 'static', (), ('displacement',)),),
                        meta=ModelMeta(None, None, None),
                        inputs=ModelInputs(None),
                        mesh_generator='tests.fea3d.yama', mesh_params=None)
        return model, U, solve_static(model, max_dof=BUYUK)

    def test_ic_dugumler_kesin(self, cozum):
        model, U, r = cozum
        assert np.max(np.abs(r.displacement - U)) < 1e-14

    def test_gerilme_sabit_ve_kesin(self, cozum):
        model, U, r = cozum
        anahtar, idx = model.element_materials()
        D = elasticity_matrix(E_CELIK, NU_CELIK)
        beklenen = D @ EPS
        for yol in ('spr', 'average'):
            alan = recover_stresses(model.nodes, model.elements,
                                    r.displacement, D[None], idx, method=yol)
            olcek = np.max(np.abs(beklenen))
            assert np.max(np.abs(alan.gauss - beklenen)) < 1e-9 * olcek
            assert np.max(np.abs(alan.nodal - beklenen)) < 1e-9 * olcek

    def test_tepki_dengesi(self, cozum):
        model, U, r = cozum
        assert np.max(np.abs(r.reaction.sum(axis=0))) < 1e-6


class TestCozucuIkinciYol:
    @pytest.fixture(scope='class')
    def model(self):
        m = structured_box(0.2, 0.05, 0.05, 6, 2, 2, max_nodes=BUYUK)
        return _kutu_modeli(
            m, (DisplacementBC('ank', 'N_X0', (0, 1, 2)),),
            loads=(PressureLoad('uc', 'X1', 5e6),
                   BodyForceLoad('g', 'ALL', [0.0, 0.0, -9.81 * 7800.0])),
            step_loads=('uc', 'g'))

    @pytest.mark.parametrize('yol', ['cg_jacobi', 'gmres_ilu'])
    def test_yinelemeli_yol_superlu_ile_ayni(self, model, yol):
        a = solve_static(model, max_dof=BUYUK)
        b = solve_static(model, method=yol, max_dof=BUYUK)
        olcek = np.max(np.abs(a.displacement))
        assert np.max(np.abs(a.displacement - b.displacement)) < 1e-8 * olcek
        assert b.info['iterations'] > 0
        assert a.info['residual_rel'] < 1e-12

    def test_tepki_uygulanan_yuku_dengeler(self, model):
        r = solve_static(model, max_dof=BUYUK)
        uygulanan = 5e6 * 0.05 * 0.05 * np.array([-1.0, 0, 0]) + \
            np.array([0, 0, -9.81 * 7800.0 * 0.2 * 0.05 * 0.05])
        assert r.reaction.sum(axis=0) == pytest.approx(-uygulanan, rel=1e-9,
                                                       abs=1e-9)


# ---------------------------------------------------------------------------
# Çözücü kapıları
# ---------------------------------------------------------------------------
class TestCozucuKapilari:
    def _m(self):
        return structured_box(0.1, 0.1, 0.1, 1, 1, 1, max_nodes=BUYUK)

    def test_kisitsiz_model_reddedilir(self):
        model = _kutu_modeli(self._m(), (), loads=(PressureLoad('p', 'X1', 1.0),),
                             step_loads=('p',))
        with pytest.raises(SolverError, match='rijit'):
            solve_static(model, max_dof=BUYUK)

    def test_yetersiz_kisit_tekil(self):
        model = _kutu_modeli(self._m(), (DisplacementBC('x', 'N_X0', (0,)),),
                             loads=(PressureLoad('p', 'X1', 1.0),),
                             step_loads=('p',))
        with pytest.raises(SolverError):
            solve_static(model, max_dof=BUYUK)

    def test_celisen_kisit(self):
        m = self._m()
        model = _kutu_modeli(m, (DisplacementBC('a', 'N_X0', (0,), 0.0),
                                 DisplacementBC('b', 'N_Y0', (0,), 1e-3)))
        with pytest.raises(SolverError, match='çelişen'):
            solve_static(model, max_dof=BUYUK)

    def test_dof_tavani(self):
        model = _kutu_modeli(self._m(), (DisplacementBC('a', 'N_X0', (0, 1, 2)),))
        with pytest.raises(SolverLimitError, match='ağ sınırı'):
            solve_static(model, max_dof=model.n_dof - 1)

    def test_urun_tavani_olculmus_ve_kapi_calisir(self):
        """Tavan = bütçeye sığan EN BÜYÜK ÖLÇÜLMÜŞ DOF (uydurma tavan yok)."""
        from hrma.fea3d import solve3d
        butce = solve3d.SOLVER_BUDGET
        for yontem in solve3d.SOLVER_METHODS:
            lim = solve3d.SOLVER_LIMITS[yontem]
            olcum = lim['measurements']
            assert olcum, f'{yontem}: ölçüm yok'
            for o in olcum:
                sigar = (o['n_dof'] is not None and o['cpu_s'] <= butce['cpu_s']
                         and o['peak_rss_mb'] <= butce['peak_rss_mb'])
                assert o['within_budget'] == sigar, o
            sigan = [o['n_dof'] for o in olcum if o['within_budget']]
            assert lim['max_dof'] == (max(sigan) if sigan else 0)
            assert solve3d.SOLVER_MAX_DOF[yontem] == lim['max_dof']
        assert max(solve3d.SOLVER_MAX_DOF.values()) > 0
        with pytest.raises(MeshLimitError):
            structured_box(1, 1, 1, 200, 200, 200)
        m = structured_box(0.1, 0.1, 0.1, 1, 1, 1, max_nodes=BUYUK)
        model = _kutu_modeli(m, (DisplacementBC('a', 'N_X0', (0, 1, 2)),))
        # V308 FEA3D kalem 2: varsayılan artık beyanlı 'auto' boyut kuralı;
        # info['method'] GERÇEKTEN koşan yol, istenen ayrıca yazılır.
        r = solve_static(model)
        assert r.info['method_requested'] == solve3d.DEFAULT_METHOD == 'auto'
        assert r.info['method'] == solve3d.select_method(model.n_dof)[0] \
            == 'superlu'

    def test_desteklenmeyen_ozellikler_isimli_hata(self):
        m = self._m()
        g = {k: Group(*v) for k, v in m.groups.items()}
        temel = dict(nodes=m.nodes, elements=m.elems, element_type='tet10',
                     groups=g, materials={'c': Material3D(
                         E=E_CELIK, nu=NU_CELIK, source='t', alpha=1e-5,
                         conductivity=40.0)},
                     sections={'ALL': 'c'},
                     bcs=(DisplacementBC('a', 'N_X0', (0, 1, 2)),),
                     meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
                     mesh_generator=m.generator, mesh_params=m.params)
        model = Model3D(steps=(Step('t', 'thermal', ('f',), ('temperature',)),),
                        loads=(FilmLoad('f', 'X1', 10.0, 300.0),), **temel)
        with pytest.raises(UnsupportedFeatureError):
            solve_static(model, max_dof=BUYUK)
        model = Model3D(steps=(Step('s', 'static', (), ('displacement',)),),
                        mpcs=(Pretension('on', 'X1', 'force', 1e3),), **temel)
        # V308 FEA3D-F1B2: ön yük destekli; dış yüzdeki kesit adıyla ret
        # (eski beklenti: UnsupportedFeatureError 'MPC').
        from hrma.fea3d.pretension3d import PretensionError
        with pytest.raises(PretensionError, match='dış yüz'):
            solve_static(model, max_dof=BUYUK)


# ---------------------------------------------------------------------------
# Model sözleşmesi
# ---------------------------------------------------------------------------
class TestModelSozlesmesi:
    @pytest.fixture
    def taban(self):
        m = structured_box(0.1, 0.1, 0.1, 1, 1, 1, max_nodes=BUYUK)
        g = {k: Group(*v) for k, v in m.groups.items()}
        return m, dict(nodes=m.nodes, elements=m.elems, element_type='tet10',
                       groups=g, materials={'c': _malz()},
                       sections={'ALL': 'c'},
                       bcs=(DisplacementBC('a', 'N_X0', (0, 1, 2)),),
                       steps=(Step('s', 'static', (), ('displacement',)),),
                       meta=ModelMeta(None, None, None),
                       inputs=ModelInputs(design_cycles=None),
                       mesh_generator=m.generator, mesh_params=m.params)

    def test_gecerli_model_ve_imza(self, taban):
        m, kw = taban
        model = Model3D(**kw)
        beklenen = model_mesh_signature(m.nodes, m.elems, kw['groups'],
                                        generator=m.generator, params=m.params)
        assert model.mesh_signature_computed == beklenen.signature
        assert model.summary()['inputs'] == {'design_cycles': None}
        assert not model.nodes.flags.writeable
        kw['meta'] = ModelMeta('0123456789abcdef', None, None)
        assert Model3D(**kw).mesh_signature_computed != beklenen.signature

    def test_bayat_imza_reddedilir(self, taban):
        m, kw = taban
        dogru = Model3D(**kw).mesh_signature_computed
        kw['meta'] = ModelMeta(None, None, dogru)
        assert Model3D(**kw).meta.mesh_signature == dogru
        X = m.nodes.copy()
        X[0, 0] += 1e-9
        kw['nodes'] = X
        with pytest.raises(StaleSignatureError):
            Model3D(**kw)

    def test_design_cycles_kaynaksiz_varsayilan_yok(self, taban):
        _, kw = taban
        with pytest.raises(TypeError):
            ModelInputs()                       # alan zorunlu
        for kotu in (0, -1, True, 2.5, '10'):
            with pytest.raises(Model3DError):
                ModelInputs(design_cycles=kotu)
        kw['inputs'] = ModelInputs(design_cycles=20000)
        assert Model3D(**kw).inputs.design_cycles == 20000

    def test_kesit_kapsami(self, taban):
        _, kw = taban
        kw['groups'] = dict(kw['groups'], YARIM=Group('element', np.arange(3)))
        kw['sections'] = {'YARIM': 'c'}
        with pytest.raises(Model3DError, match='TAM BİR KEZ'):
            Model3D(**kw)
        kw['sections'] = {'ALL': 'c', 'YARIM': 'c'}
        with pytest.raises(Model3DError, match='çift'):
            Model3D(**kw)

    def test_grup_turu_ve_varligi(self, taban):
        _, kw = taban
        kw['loads'] = (PressureLoad('p', 'N_X1', 1.0),)
        with pytest.raises(Model3DError, match='face'):
            Model3D(**kw)
        kw['loads'] = (PressureLoad('p', 'YOK', 1.0),)
        with pytest.raises(Model3DError, match='tanımlı değil'):
            Model3D(**kw)

    def test_bos_grup_isimli_hata(self, taban):
        _, kw = taban
        kw['groups'] = dict(kw['groups'], BOS=Group('node', np.zeros(0, int)))
        with pytest.raises(EmptySetError):
            Model3D(**kw)

    def test_nan_dugum_ve_tur(self, taban):
        m, kw = taban
        X = m.nodes.copy()
        X[3, 1] = np.nan
        with pytest.raises(ValueError):
            Model3D(**dict(kw, nodes=X))
        with pytest.raises(Model3DError, match='element_type'):
            Model3D(**dict(kw, element_type='hex20'))

    def test_adim_kurallari(self, taban):
        _, kw = taban
        with pytest.raises(Model3DError, match='tanımlı değil'):
            Model3D(**dict(kw, steps=(Step('s', 'static', ('x',),
                                           ('displacement',)),)))
        with pytest.raises(Model3DError, match='conductivity'):
            Model3D(**dict(kw, steps=(Step('t', 'thermal', (),
                                           ('temperature',)),)))
        with pytest.raises(Model3DError, match='termoelastik'):
            Model3D(**dict(kw, steps=(Step('t', 'thermo_static', (),
                                           ('stress',)),)))
        with pytest.raises(Model3DError, match='lock'):
            Model3D(**dict(kw, steps=(Step('s', 'static', (), ('stress',),
                                           pretension_mode='lock'),)))
        with pytest.raises(Model3DError, match='active_gaps'):
            Model3D(**dict(kw, steps=(Step('s', 'static', (), ('stress',),
                                           active_gaps=True),)))
        with pytest.raises(Model3DError, match='outputs'):
            Step('s', 'static', (), ('renk',))

    def test_onyuk_kilit_sirasi_ve_mpc_aralik(self, taban):
        m, kw = taban
        kw['mpcs'] = (Pretension('on', 'X1', 'force', 1e3),)
        kw['steps'] = (Step('s1', 'static', (), ('stress',)),
                       Step('s2', 'static', (), ('stress',),
                            pretension_mode='lock'))
        Model3D(**kw)
        kw['mpcs'] += (CyclicSymmetry('cyc', [[0, 1], [2, 3]], 8,
                                      [0, 0, 0], [0, 0, 1]),)
        Model3D(**kw)
        kw['mpcs'] = (CyclicSymmetry('cyc', [[0, 10 ** 6]], 8, [0, 0, 0],
                                     [0, 0, 1]),)
        kw['steps'] = kw['steps'][:1]
        with pytest.raises(Model3DError, match='aralık dışı'):
            Model3D(**kw)
        with pytest.raises(EmptySetError):
            GapPairs('g', np.zeros((0, 2), int), [0, 0, 1], 0.0)

    def test_ad_tekrari_ve_malzeme(self, taban):
        _, kw = taban
        with pytest.raises(Model3DError, match='tekrar'):
            Model3D(**dict(kw, bcs=(DisplacementBC('a', 'N_X0', (0,)),
                                    DisplacementBC('a', 'N_X1', (0,)))))
        with pytest.raises(Model3DError, match='kaynağı'):
            Material3D(E=1e9, nu=0.3, source='')
        with pytest.raises(Model3DError, match='Poisson'):
            Material3D(E=1e9, nu=0.5, source='x')
        with pytest.raises(Model3DError, match='artan'):
            Material3D(E=1e9, nu=0.3, source='x',
                       yield_strength=((400.0, 1e8), (300.0, 2e8)))
        with pytest.raises(Model3DError):
            TemperatureField([300.0, np.nan], 293.0)


# ---------------------------------------------------------------------------
# Ağ ilkeli, SPR, yüzey, ikililer
# ---------------------------------------------------------------------------
class TestAgIlkeli:
    def test_sayilar_ve_gruplar(self):
        m = structured_cylinder_sector(0.05, 0.06, 0.1, 2, 5, 3,
                                       max_nodes=BUYUK)
        assert m.nodes.shape[0] == 5 * 11 * 7 and m.elems.shape[0] == 180
        r = np.hypot(m.nodes[:, 0], m.nodes[:, 1])
        ids = m.groups['N_INNER'][1]
        assert np.max(np.abs(r[ids] - 0.05)) < 1e-15
        assert np.max(np.abs(r[m.groups['N_OUTER'][1]] - 0.06)) < 1e-15
        assert np.max(np.abs(m.nodes[m.groups['N_SYM_A'][1], 1])) < 1e-15
        assert np.max(np.abs(m.nodes[m.groups['N_SYM_B'][1], 0])) < 1e-15
        yuz = m.groups['INNER'][1]
        assert len(yuz) == 2 * 5 * 3
        check_jacobians(m.nodes[m.elems])

    def test_belirlenimci(self):
        a = structured_cylinder_sector(0.05, 0.06, 0.1, 2, 4, 2, max_nodes=BUYUK)
        b = structured_cylinder_sector(0.05, 0.06, 0.1, 2, 4, 2, max_nodes=BUYUK)
        sa = model_mesh_signature(a.nodes, a.elems, a.groups,
                                  generator=a.generator, params=a.params)
        sb = model_mesh_signature(b.nodes, b.elems, b.groups,
                                  generator=b.generator, params=b.params)
        assert sa == sb

    def test_gecersiz_ve_tavan(self):
        for kw in (dict(r_inner=0.06, r_outer=0.05), dict(r_inner=-1.0),
                   dict(n_r=0), dict(n_theta=2.0), dict(theta_span=7.0),
                   dict(length=float('nan'))):
            arg = dict(r_inner=0.05, r_outer=0.06, length=0.1, n_r=1,
                       n_theta=2, n_z=1, max_nodes=BUYUK)
            arg.update(kw)
            with pytest.raises(MeshPrimitiveError):
                structured_cylinder_sector(**arg)
        with pytest.raises(MeshLimitError):
            structured_cylinder_sector(0.05, 0.06, 0.1, 1, 2, 1, max_nodes=10)


class TestSPR:
    def test_ikinci_derece_alani_kesin_geri_kazanir(self):
        m = structured_box(1.0, 1.0, 1.0, 3, 3, 3, max_nodes=BUYUK)
        X = _carpit(m, 0.1, 13)

        def alan(x):
            a, b, c = x[..., 0], x[..., 1], x[..., 2]
            return np.stack([1 + a, b * b, a * c, 2 - b, c * c + a * b,
                             3 * a * a], axis=-1)
        N, _ = shape_functions(GAUSS4_POINTS)
        xg = np.einsum('ga,eam->egm', N, X[m.elems])
        s_avg = np.zeros((len(X), 6))
        out, meta = nodal_spr(X, m.elems, alan(xg), xg, s_avg)
        assert meta['vertex_fits']['average'] == 0
        assert np.max(np.abs(out - alan(X))) < 1e-10


class TestYuzey:
    def test_kutu_siniri(self):
        m = structured_box(1.0, 2.0, 3.0, 2, 3, 2, max_nodes=BUYUK)
        f = boundary_faces(m.elems)
        assert len(f) == 2 * 2 * (2 * 3 + 3 * 2 + 2 * 2)
        n = face_normals(m.nodes, m.elems, f)
        tri = face_triangles(m.elems, f)
        P = m.nodes[tri]
        A = 0.5 * np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        assert np.max(np.abs(A.sum(axis=0))) < 1e-12
        merkez = np.array([0.5, 1.0, 1.5])
        assert np.all(np.einsum('ij,ij->i', A, P.mean(axis=1) - merkez) > 0)
        assert np.all(np.einsum('ij,ij->i', np.repeat(n, 4, axis=0), A) > 0)

    def test_silindir_ic_yuzu_sinirda(self):
        m = structured_cylinder_sector(0.05, 0.06, 0.1, 1, 4, 2,
                                       max_nodes=BUYUK)
        f = {tuple(x) for x in boundary_faces(m.elems)}
        assert {tuple(x) for x in m.groups['INNER'][1]} <= f

    def test_manifold_olmayan(self):
        e = np.array([[0, 1, 2, 3], [0, 1, 2, 4], [0, 1, 2, 5]])
        with pytest.raises(SurfaceError):
            boundary_faces(e)


class TestIkiliYukleyici:
    def test_gmsh_durumu_kurulumu_soyler_ve_ithal_etmez(self):
        betik = ('import sys, json; from hrma.fea3d import binaries; '
                 'r = binaries.probe_gmsh(); '
                 'print(json.dumps([r["status"], "gmsh" in sys.modules]))')
        cikti = subprocess.run([sys.executable, '-c', betik],
                               capture_output=True, text=True, timeout=60)
        assert cikti.returncode == 0, cikti.stderr
        import json
        import importlib.util
        kurulu = importlib.util.find_spec('gmsh') is not None
        assert json.loads(cikti.stdout) == ['available' if kurulu else 'not_available', False]
        r = binaries.probe_gmsh()
        assert (r['version'] and r['reason'] is None) if kurulu else r['reason']

    def test_gmsh_kitapligi_yuklenmezse_adli_hata(self, tmp_path):
        """Modül var, paylaşılan kitaplık yok: çıplak OSError değil GmshMeshError."""
        (tmp_path / 'gmsh.py').write_text("raise OSError('kitaplık yok')\n")
        betik = ('import sys; sys.path.insert(0, sys.argv[1])\n'
                 'from hrma.fea3d import mesh_gmsh as m\n'
                 'try:\n    m.step_solids("yok.step")\n'
                 'except m.GmshMeshError as e:\n    print("ADLI", e)\n')
        cikti = subprocess.run([sys.executable, '-c', betik, str(tmp_path)],
                               capture_output=True, text=True, timeout=120)
        assert cikti.stdout.startswith('ADLI gmsh kurulu değil ya da'), cikti.stderr[-500:]

    def test_ccx_yok_ya_da_gecersiz_yol_cokmez(self, tmp_path):
        assert binaries.probe_ccx('ccx')['status'] == 'not_available'
        r = binaries.probe_ccx(str(tmp_path / 'yok'))
        assert r['status'] == 'not_available' and 'bulunamadı' in r['reason']
        sahte = tmp_path / 'ccx'
        sahte.write_text('#!/bin/sh\necho "This is Version 9.99"\n')
        sahte.chmod(0o644)
        assert 'çalıştırılabilir' in binaries.probe_ccx(str(sahte))['reason']
        sahte.chmod(0o755)
        r = binaries.probe_ccx(str(sahte))
        assert r['status'] == 'not_available' and r['version'] == '9.99'

    def test_gelistirme_ccx_durumu(self):
        """Dev makinede ccx varsa 2.23 + available; yoksa nedenli
        not_available (her iki dal da iddia eder — atlama yok)."""
        import os
        r = binaries.probe_ccx()
        if os.path.isfile(binaries.CCX_DEV_PATH):
            assert r['status'] == 'available' and r['version'] == '2.23'
        else:
            assert r['status'] == 'not_available' and r['reason']
        assert set(binaries.probe_all()) == {'gmsh', 'ccx'}

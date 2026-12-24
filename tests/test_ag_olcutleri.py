"""K3m-4 ağ kalite ölçütleri — kanıt paketi bekçisi (``hrma/mesh/quality_metrics.py``).

Kanıt paketi (kaynak + boyut + analitik/sembolik çapa + bağımsız ikinci yol
+ ters mutasyon; ayrıntı ``docs/scofield/raw/OH/V31/fea3d/rapor.md`` §2):

1. **Analitik çapalar** — düzgün tet / küp / eşkenar üçgen / kare → ideal
   değer (skew 0, EQ 1, OQ 1); bilinen bozuk elemanlar → kapalı biçim:
   * dik köşe tet (0, e1, e2, e3): R = √3/2, V = 1/6 → skew = 1/2,
     EQ = 72√3·(1/6)/9^{3/2} = 4√3/9, ortogonallik 3/√11 → OQ = min(3/√11, 1/2);
   * Kuhn tet'i (küpün 6'lı bölümü): skew = 1/2, EQ = 6√3/(5√10);
   * kayma açılı paralelyüz (a = e1, b = e1·t + e2, c = e3): skew =
     atan(t)/90°, EQ = 24√3/(12 + 4t²)^{3/2}, OQ = 1/√(1 + t²);
   * dik ikizkenar üçgen: skew = 1 − 4/(3√3); 1×2 dikdörtgen: skew 0,
     EQ = 0,8; düz (sıfır hacimli) / ters eleman: skew 1, EQ 0, OQ 0.
2. **Boyut analizi** — üç ölçüt de boyutsuz: ölçek (1e-3, 1e3), dönme ve
   öteleme altında değişmez (≤ 1e-12); eksen başına esnetme ise değiştirir.
3. **Sembolik çapa** — EQ sabitleri C (ideal eleman = 1) sympy ile türetilir
   ve ANSYS'in yayımladığı 8 haneli sabitlerle karşılaştırılır.
4. **Bağımsız ikinci yol** — bu dosyadaki ``_ikinci_*`` fonksiyonları ürün
   kodunu ithal etmeden, FARKLI formülasyonla hesaplar (çevrel merkez doğrusal
   sistemden; hacim scipy ConvexHull ve 5×5×5 Gauss'tan; açı arccos'tan;
   komşuluk sözlükle döngüyle). Üçüncü yol VTK/Verdict (kuruluysa).
5. **Ters mutasyon** — ``rapor.md`` §6: kaynak koda sırayla uygulanan
   mutasyonlar bu dosyayı kırmızıya çevirir.
"""

import itertools
import math

import numpy as np
import pytest
from scipy.spatial import ConvexHull

from hrma.mesh._girdi import EmptySetError, MeshError, MeshQualityError
from hrma.mesh.quality_metrics import (SKEWNESS_BANDS, UnsupportedMetricError,
                                       element_quality, mesh_quality,
                                       orthogonal_quality, signed_measure,
                                       skewness, skewness_band)
from hrma.mesh.topology import HEX_FACES, TET_FACES
from tests.bagimlilik_kapisi import kurulu_mu

TOL = 1e-12
SQ3 = math.sqrt(3.0)

KUP = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=float)
DIK_TET = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
# düzgün tet (kenar 2√2); sıra pozitif hacimli
DUZGUN_TET = np.array([[1, 1, 1], [-1, 1, -1], [1, -1, -1], [-1, -1, 1]],
                      dtype=float)
KUHN_TET = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [1, 1, 1]], dtype=float)


def _tek(P):
    return np.asarray(P, float), np.arange(len(P))[None, :]


def _kayik_hex(t):
    a = np.array([1.0, 0, 0])
    b = np.array([t, 1.0, 0])
    c = np.array([0, 0, 1.0])
    return np.array([0 * a, a, a + b, b, c, a + c, a + b + c, b + c])


def yapisal_hex(nx, ny, nz, jitter=0.0, tohum=0):
    """Yapısal hex ağı; ``jitter`` > 0 ise iç düğümler tohumlu kaydırılır."""
    rng = np.random.default_rng(tohum)
    g = np.stack(np.meshgrid(np.arange(nx + 1), np.arange(ny + 1),
                             np.arange(nz + 1), indexing='ij'), -1)
    X = g.reshape(-1, 3).astype(float)
    if jitter:
        ic = np.all((g > 0) & (g < np.array([nx, ny, nz])), axis=-1).ravel()
        X[ic] += jitter * rng.uniform(-1, 1, size=(ic.sum(), 3))

    def nid(i, j, k):
        return (i * (ny + 1) + j) * (nz + 1) + k
    E = []
    for i, j, k in itertools.product(range(nx), range(ny), range(nz)):
        E.append([nid(i, j, k), nid(i + 1, j, k), nid(i + 1, j + 1, k),
                  nid(i, j + 1, k), nid(i, j, k + 1), nid(i + 1, j, k + 1),
                  nid(i + 1, j + 1, k + 1), nid(i, j + 1, k + 1)])
    return X, np.array(E)


def kuhn_tet_agi(nx, ny, nz, jitter=0.0, tohum=0):
    """Yapısal hex ağının her hücresi 6 Kuhn tet'ine (pozitif hacimli)."""
    X, H = yapisal_hex(nx, ny, nz, jitter, tohum)
    # yerel hex köşeleri: (i,j,k) ofsetleri -> ccx sırası indeksi
    ofs = {(0, 0, 0): 0, (1, 0, 0): 1, (1, 1, 0): 2, (0, 1, 0): 3,
           (0, 0, 1): 4, (1, 0, 1): 5, (1, 1, 1): 6, (0, 1, 1): 7}
    T = []
    for perm in itertools.permutations(range(3)):
        p = [0, 0, 0]
        yol = [ofs[tuple(p)]]
        for ax in perm:
            p[ax] = 1
            yol.append(ofs[tuple(p)])
        T.append(yol)
    tets = H[:, T].reshape(-1, 4)
    P = X[tets]
    v = np.einsum('ei,ei->e', P[:, 1] - P[:, 0],
                  np.cross(P[:, 2] - P[:, 0], P[:, 3] - P[:, 0]))
    tets[v < 0] = tets[v < 0][:, [0, 2, 1, 3]]
    return X, tets


# ---------------------------------------------------------------------------
# İkinci yol (ürün kodundan bağımsız formülasyonlar)
# ---------------------------------------------------------------------------
def _ikinci_tet_skew(P):
    a, b, c = P[1] - P[0], P[2] - P[0], P[3] - P[0]
    A = 2.0 * np.array([a, b, c])
    rhs = np.array([a @ a, b @ b, c @ c])
    R = np.linalg.norm(np.linalg.solve(A, rhs))
    V = ConvexHull(P).volume
    V_es = 8.0 * SQ3 / 27.0 * R ** 3
    return (V_es - V) / V_es


def _ikinci_tri_skew(P):
    a = np.linalg.norm(P[1] - P[0])
    b = np.linalg.norm(P[2] - P[1])
    c = np.linalg.norm(P[0] - P[2])
    A = 0.5 * abs((P[1] - P[0])[0] * (P[2] - P[0])[1]
                  - (P[1] - P[0])[1] * (P[2] - P[0])[0])
    R = a * b * c / (4.0 * A)
    A_es = 3.0 * SQ3 / 4.0 * R ** 2
    return (A_es - A) / A_es


def _ikinci_esaci(P, yuzler):
    acilar = []
    for y in yuzler:
        n = len(y)
        for k in range(n):
            u = P[y[(k + 1) % n]] - P[y[k]]
            v = P[y[(k - 1) % n]] - P[y[k]]
            kos = u @ v / (np.linalg.norm(u) * np.linalg.norm(v))
            acilar.append(math.degrees(math.acos(max(-1.0, min(1.0, kos)))))
    return max((max(acilar) - 90.0) / 90.0, (90.0 - min(acilar)) / 90.0)


def _ikinci_hex_hacim(P, n=5):
    """Trilinear hex hacmi 5×5×5 Gauss-Legendre ile (bağımsız kuadratür)."""
    xg, wg = np.polynomial.legendre.leggauss(n)
    s = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                  [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], float)
    V = 0.0
    for (x, wx), (y, wy), (z, wz) in itertools.product(
            zip(xg, wg), zip(xg, wg), zip(xg, wg)):
        dN = np.stack([s[:, 0] * (1 + y * s[:, 1]) * (1 + z * s[:, 2]),
                       s[:, 1] * (1 + x * s[:, 0]) * (1 + z * s[:, 2]),
                       s[:, 2] * (1 + x * s[:, 0]) * (1 + y * s[:, 1])], 1) / 8
        V += wx * wy * wz * np.linalg.det(dN.T @ P)
    return V


def _ikinci_eq(P, kenarlar, olcu, boyut):
    """C'yi ideal elemanı SAYISAL ölçerek bulur (sabit ezberlenmez)."""
    L2 = sum(float(np.sum((P[j] - P[i]) ** 2)) for i, j in kenarlar)
    if boyut == 3:
        return olcu / L2 ** 1.5
    return olcu / L2


def _ikinci_oq_tet(X, T):
    """Döngülü, sözlüklü OQ (tet): min(A·f, A·c kosinüsü, 1 − skew)."""
    yuz_sahip = {}
    for e, t in enumerate(T):
        for f, (a, b, c) in enumerate(((0, 1, 2), (0, 1, 3), (0, 2, 3),
                                       (1, 2, 3))):
            yuz_sahip.setdefault(frozenset((t[a], t[b], t[c])), []).append(e)
    merkez = X[T].mean(axis=1)
    out = []
    for e, t in enumerate(T):
        en_kucuk = 1.0
        for karsi in range(4):
            yuz = [t[i] for i in range(4) if i != karsi]
            P = X[yuz]
            n = np.cross(P[1] - P[0], P[2] - P[0])
            if n @ (X[t[karsi]] - P[0]) > 0:        # karşı köşeye bakıyorsa çevir
                n = -n
            f = P.mean(axis=0) - merkez[e]
            en_kucuk = min(en_kucuk, n @ f / (np.linalg.norm(n) * np.linalg.norm(f)))
            for o in yuz_sahip[frozenset(yuz)]:
                if o != e:
                    cv = merkez[o] - merkez[e]
                    en_kucuk = min(en_kucuk, n @ cv / (np.linalg.norm(n)
                                                       * np.linalg.norm(cv)))
        out.append(max(0.0, min(en_kucuk, 1.0 - _ikinci_tet_skew(X[t]))))
    return np.array(out)


# ---------------------------------------------------------------------------
# 1. Analitik çapalar
# ---------------------------------------------------------------------------
class TestIdealElemanlar:
    @pytest.mark.parametrize('P,kind', [(DUZGUN_TET, 'tet4'), (KUP, 'hex8')])
    def test_3b_ideal(self, P, kind):
        X, E = _tek(P)
        assert abs(skewness(X, E, kind)[0]) < TOL
        assert abs(element_quality(X, E, kind)[0] - 1.0) < TOL
        assert abs(orthogonal_quality(X, E, kind)[0] - 1.0) < TOL

    def test_2b_ideal(self):
        X, E = _tek([[0, 0], [1, 0], [0.5, SQ3 / 2]])
        assert abs(skewness(X, E, 'tri3')[0]) < TOL
        assert abs(element_quality(X, E, 'tri3')[0] - 1.0) < TOL
        X, E = _tek([[0, 0], [1, 0], [1, 1], [0, 1]])
        assert abs(skewness(X, E, 'quad4')[0]) < TOL
        assert abs(element_quality(X, E, 'quad4')[0] - 1.0) < TOL

    def test_yapisal_kup_agi_oq_bir(self):
        X, E = yapisal_hex(2, 3, 2)
        oq = orthogonal_quality(X, E, 'hex8')
        assert np.max(np.abs(oq - 1.0)) < TOL


class TestBilinenBozukElemanlar:
    def test_dik_kose_tet(self):
        X, E = _tek(DIK_TET)
        assert skewness(X, E, 'tet4')[0] == pytest.approx(0.5, abs=TOL)
        assert element_quality(X, E, 'tet4')[0] == pytest.approx(
            4.0 * SQ3 / 9.0, abs=TOL)
        q = mesh_quality(X, E, 'tet4')
        assert q['metrics']['orthogonal_quality']['values'][0] == \
            pytest.approx(min(3.0 / math.sqrt(11.0), 0.5), abs=TOL)

    def test_kuhn_tet(self):
        X, E = _tek(KUHN_TET)
        assert skewness(X, E, 'tet4')[0] == pytest.approx(0.5, abs=TOL)
        assert element_quality(X, E, 'tet4')[0] == pytest.approx(
            6.0 * SQ3 / (5.0 * math.sqrt(10.0)), abs=TOL)

    @pytest.mark.parametrize('t', [0.25, 0.5, 1.0, 2.0])
    def test_kayik_paralelyuz(self, t):
        X, E = _tek(_kayik_hex(t))
        assert skewness(X, E, 'hex8')[0] == pytest.approx(
            math.degrees(math.atan(t)) / 90.0, abs=TOL)
        assert element_quality(X, E, 'hex8')[0] == pytest.approx(
            24.0 * SQ3 / (12.0 + 4.0 * t * t) ** 1.5, abs=TOL)
        assert orthogonal_quality(X, E, 'hex8')[0] == pytest.approx(
            1.0 / math.sqrt(1.0 + t * t), abs=TOL)

    def test_2b_bilinen(self):
        X, E = _tek([[0, 0], [1, 0], [0, 1]])
        assert skewness(X, E, 'tri3')[0] == pytest.approx(
            1.0 - 4.0 / (3.0 * SQ3), abs=TOL)
        X, E = _tek([[0, 0], [2, 0], [2, 1], [0, 1]])
        assert abs(skewness(X, E, 'quad4')[0]) < TOL
        assert element_quality(X, E, 'quad4')[0] == pytest.approx(0.8, abs=TOL)

    def test_dortgen_icbukey_kose(self):
        # içbükey (ok ucu) dörtgen: bir iç açı > 180° — işaretli açı görür
        X, E = _tek([[0, 0], [2, 0], [0.5, 0.5], [0, 2]])
        assert signed_measure(X, E, 'quad4')[0] > 0
        assert skewness(X, E, 'quad4')[0] > 0.9

    @pytest.mark.parametrize('kind,P', [
        ('tet4', [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]),
        ('hex8', np.vstack([KUP[:4], KUP[:4]])),
        ('tri3', [[0, 0], [1, 0], [2, 0]])])
    def test_duz_eleman(self, kind, P):
        X, E = _tek(P)
        q = mesh_quality(X, E, kind)
        assert q['n_nonpositive'] == 1
        assert q['metrics']['skewness']['values'][0] == 1.0
        assert q['metrics']['element_quality']['values'][0] == 0.0
        if 'orthogonal_quality' in q['metrics']:
            assert q['metrics']['orthogonal_quality']['values'][0] == 0.0

    def test_ters_tet(self):
        X, E = _tek(DIK_TET[[0, 2, 1, 3]])
        assert signed_measure(X, E, 'tet4')[0] == pytest.approx(-1.0 / 6.0)
        q = mesh_quality(X, E, 'tet4')
        assert q['nonpositive'][0] and q['n_nonpositive'] == 1
        assert q['metrics']['skewness']['values'][0] == 1.0
        assert q['metrics']['element_quality']['values'][0] == 0.0
        assert q['metrics']['orthogonal_quality']['values'][0] == 0.0

    def test_bant_etiketleri(self):
        b = skewness_band([0.0, 0.1, 0.25, 0.5 + 1e-16, 0.6, 0.8, 0.95, 1.0])
        assert list(b) == ['equilateral', 'excellent', 'excellent', 'good',
                           'fair', 'poor', 'bad', 'degenerate']
        assert [e for _, e in SKEWNESS_BANDS] == [
            'excellent', 'good', 'fair', 'poor', 'bad']


# ---------------------------------------------------------------------------
# 2. Boyut analizi
# ---------------------------------------------------------------------------
class TestBoyutAnalizi:
    def _hepsi(self, X, E, kind):
        q = mesh_quality(X, E, kind)
        return np.concatenate([m['values'] for _, m in
                               sorted(q['metrics'].items())])

    @pytest.mark.parametrize('kind', ['tet4', 'hex8'])
    def test_olcek_donme_oteleme(self, kind):
        if kind == 'tet4':
            X, E = kuhn_tet_agi(2, 2, 2, jitter=0.2, tohum=3)
        else:
            X, E = yapisal_hex(2, 2, 2, jitter=0.2, tohum=3)
        taban = self._hepsi(X, E, kind)
        Q, _ = np.linalg.qr(np.random.default_rng(7).normal(size=(3, 3)))
        if np.linalg.det(Q) < 0:
            Q[:, 0] *= -1
        for X2 in (X * 1e-3, X * 1e3, X @ Q.T, X + np.array([5.0, -3.0, 2.0])):
            assert np.max(np.abs(self._hepsi(X2, E, kind) - taban)) < 1e-12

    def test_esnetme_degistirir(self):
        X, E = yapisal_hex(2, 2, 2)
        X2 = X * np.array([3.0, 1.0, 1.0])
        assert abs(element_quality(X2, E, 'hex8')[0]
                   - element_quality(X, E, 'hex8')[0]) > 0.1


# ---------------------------------------------------------------------------
# 3. Sembolik çapa (C sabitleri)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not kurulu_mu('sympy'),
                    reason='sympy kurulu değil — sembolik çapa koşamaz')
class TestSembolikCapa:
    def test_eq_sabitleri_turetimi_ve_ansys_degerleri(self):
        import sympy as sp
        a = sp.symbols('a', positive=True)
        # düzgün tet: V = a³/(6√2), 6 kenar; küp: V = a³, 12 kenar
        C_tet = (6 * a ** 2) ** sp.Rational(3, 2) / (a ** 3 / (6 * sp.sqrt(2)))
        C_hex = (12 * a ** 2) ** sp.Rational(3, 2) / a ** 3
        C_tri = 3 * a ** 2 / (sp.sqrt(3) / 4 * a ** 2)
        C_quad = 4 * a ** 2 / a ** 2
        # a pozitif: sympy kökleri kendiliğinden sadeleştirir; a düşer
        assert C_tet == 72 * sp.sqrt(3) and C_hex == 24 * sp.sqrt(3)
        assert sp.radsimp(C_tri) == 4 * sp.sqrt(3) and C_quad == 4
        from hrma.mesh.quality_metrics import _EQ_SABITI
        # ANSYS'in "Element Quality" tablosundaki 8 haneli sabitler (K11
        # birincil sayfası 23 Eyl'de 404 → ikincil/hatırlanan değer). ÖLÇÜLDÜ:
        # hex/üçgen türetilenle 8 hanede aynı; tet 124,70765802 ile 72√3 =
        # 124,7076581450 arasında 1,0e-9 BAĞIL fark var (ya yayımlanan sabit
        # yuvarlanmış ya da hatırlanan basamak yanlış). Esas TÜRETİLEN değerdir;
        # yayımlanan sabitle uyum 1e-8 bağıl bilgi denetimidir.
        for tur, sembolik, ansys in (('tet4', C_tet, 124.70765802),
                                     ('hex8', C_hex, 41.56921938),
                                     ('tri3', C_tri, 6.92820323),
                                     ('quad4', C_quad, 4.0)):
            assert abs(_EQ_SABITI[tur] - float(sembolik)) < 1e-13
            assert abs(_EQ_SABITI[tur] / ansys - 1.0) < 1e-8

    def test_tet_skew_kapali_bicim_sembolik(self):
        """V/V_eş = 5832 V⁴/(√3|α|³) özdeşliği, dik köşe tet'te tam sayıyla."""
        import sympy as sp
        a, b, c = (sp.Matrix(v) for v in ([1, 0, 0], [0, 1, 0], [0, 0, 1]))
        V = sp.Rational(1, 6) * a.dot(b.cross(c))
        alfa = a.dot(a) * b.cross(c) + b.dot(b) * c.cross(a) + c.dot(c) * a.cross(b)
        R = sp.sqrt(alfa.dot(alfa)) / (12 * V)
        V_es = 8 * sp.sqrt(3) / 27 * R ** 3
        kapali = 5832 * V ** 4 / (sp.sqrt(3) * sp.sqrt(alfa.dot(alfa)) ** 3)
        assert sp.simplify(V / V_es - kapali) == 0
        assert sp.simplify(1 - V / V_es) == sp.Rational(1, 2)


# ---------------------------------------------------------------------------
# 4. Bağımsız ikinci yol
# ---------------------------------------------------------------------------
class TestIkinciYol:
    def test_tet_skew_ve_eq_rastgele(self):
        X, T = kuhn_tet_agi(3, 2, 2, jitter=0.25, tohum=11)
        s = skewness(X, T, 'tet4')
        q = element_quality(X, T, 'tet4')
        kenar = list(itertools.combinations(range(4), 2))
        C = 1.0 / _ikinci_eq(DUZGUN_TET, kenar, ConvexHull(DUZGUN_TET).volume, 3)
        for e in range(len(T)):
            P = X[T[e]]
            assert s[e] == pytest.approx(_ikinci_tet_skew(P), abs=1e-10)
            assert q[e] == pytest.approx(
                C * _ikinci_eq(P, kenar, ConvexHull(P).volume, 3), abs=1e-10)

    def test_hex_hacim_skew_eq_rastgele(self):
        X, H = yapisal_hex(2, 2, 2, jitter=0.2, tohum=5)
        V = signed_measure(X, H, 'hex8')
        s = skewness(X, H, 'hex8')
        q = element_quality(X, H, 'hex8')
        kenar = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7),
                 (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
        C = 1.0 / _ikinci_eq(KUP, kenar, 1.0, 3)
        for e in range(len(H)):
            P = X[H[e]]
            Vi = _ikinci_hex_hacim(P)
            assert V[e] == pytest.approx(Vi, rel=1e-13)
            assert s[e] == pytest.approx(_ikinci_esaci(P, HEX_FACES), abs=1e-10)
            assert q[e] == pytest.approx(C * _ikinci_eq(P, kenar, Vi, 3),
                                         abs=1e-10)

    def test_ucgen_skew_rastgele(self):
        rng = np.random.default_rng(2)
        for _ in range(20):
            P = rng.uniform(-1, 1, size=(3, 2))
            if signed_measure(P, np.array([[0, 1, 2]]), 'tri3')[0] < 0:
                P = P[[0, 2, 1]]
            assert skewness(P, np.array([[0, 1, 2]]), 'tri3')[0] == \
                pytest.approx(_ikinci_tri_skew(P), abs=1e-9)

    def test_tet_oq_dongulu_ikinci_yol(self):
        X, T = kuhn_tet_agi(2, 2, 2, jitter=0.2, tohum=17)
        oq = orthogonal_quality(X, T, 'tet4')
        assert np.max(np.abs(oq - _ikinci_oq_tet(X, T))) < 1e-10

    def test_kuhn_agi_tum_skew_yarim(self):
        X, T = kuhn_tet_agi(2, 2, 2)
        assert np.max(np.abs(skewness(X, T, 'tet4') - 0.5)) < 1e-12


def _vtk():
    """Yalnız gereken VTK modülleri (``import vtk`` hepsini yükler, ~9 s)."""
    import types
    from vtkmodules.vtkCommonCore import vtkIdList, vtkPoints
    from vtkmodules.vtkCommonDataModel import (VTK_HEXAHEDRON, VTK_QUAD,
                                               VTK_TETRA, vtkUnstructuredGrid)
    from vtkmodules.vtkFiltersVerdict import vtkMeshQuality
    return types.SimpleNamespace(
        vtkIdList=vtkIdList, vtkPoints=vtkPoints,
        vtkUnstructuredGrid=vtkUnstructuredGrid, vtkMeshQuality=vtkMeshQuality,
        VTK_HEXAHEDRON=VTK_HEXAHEDRON, VTK_QUAD=VTK_QUAD, VTK_TETRA=VTK_TETRA)


@pytest.mark.skipif(not kurulu_mu('vtkmodules'),
                    reason='vtk (vtkmodules) kurulu değil — Verdict üçüncü yolu koşamaz')
class TestVerdictUcuncuYol:
    """VTK ``vtkMeshQuality`` (Verdict, SAND2007-1751) — bağımsız C++ uygulama."""

    @staticmethod
    def _hucre(vtk, P, tip):
        pts = vtk.vtkPoints()
        # VARSAYILAN float32'dir: ölçüldü, 6e-8 bağıl hacim / 4e-8 skew farkı
        # üretiyordu; double ile fark 3e-16'ya iner.
        pts.SetDataTypeToDouble()
        for x in P:
            pts.InsertNextPoint(*[float(v) for v in x])
        ug = vtk.vtkUnstructuredGrid()
        ug.SetPoints(pts)
        ids = vtk.vtkIdList()
        for i in range(len(P)):
            ids.InsertNextId(i)
        ug.InsertNextCell(tip, ids)
        return ug.GetCell(0)

    def test_tet_esdeger_hacim_ve_hex_esaci(self):
        vtk = _vtk()
        mq = vtk.vtkMeshQuality
        X, T = kuhn_tet_agi(2, 2, 2, jitter=0.25, tohum=23)
        s = skewness(X, T, 'tet4')
        V = signed_measure(X, T, 'tet4')
        for e in range(len(T)):
            h = self._hucre(vtk, X[T[e]], vtk.VTK_TETRA)
            assert s[e] == pytest.approx(mq.TetEquivolumeSkew(h), abs=1e-12)
            assert V[e] == pytest.approx(mq.TetVolume(h), rel=1e-12)
        X, H = yapisal_hex(2, 2, 2, jitter=0.2, tohum=29)
        s = skewness(X, H, 'hex8')
        for e in range(len(H)):
            h = self._hucre(vtk, X[H[e]], vtk.VTK_HEXAHEDRON)
            assert s[e] == pytest.approx(mq.HexEquiangleSkew(h), abs=1e-12)

    def test_dortgen_esaci(self):
        vtk = _vtk()
        mq = vtk.vtkMeshQuality
        rng = np.random.default_rng(31)
        for _ in range(10):
            P = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
            P += 0.2 * rng.uniform(-1, 1, size=(4, 2))
            h = self._hucre(vtk, np.c_[P, np.zeros(4)], vtk.VTK_QUAD)
            assert skewness(P, np.array([[0, 1, 2, 3]]), 'quad4')[0] == \
                pytest.approx(mq.QuadEquiangleSkew(h), abs=1e-12)


# ---------------------------------------------------------------------------
# Topoloji sözleşmesi + girdi kapısı
# ---------------------------------------------------------------------------
class TestTopolojiSozlesmesi:
    def test_tet_yuzleri_ice_bakar(self):
        for (a, b, c), karsi in zip(TET_FACES, (3, 2, 0, 1)):
            n = np.cross(DIK_TET[b] - DIK_TET[a], DIK_TET[c] - DIK_TET[a])
            assert n @ (DIK_TET[karsi] - DIK_TET[a]) > 0
        assert sorted(set().union(*map(set, TET_FACES))) == [0, 1, 2, 3]

    def test_hex_yuzleri_ice_bakar_ve_kapali(self):
        merkez = KUP.mean(axis=0)
        toplam = np.zeros(3)
        for y in HEX_FACES:
            Q = KUP[list(y)]
            A = 0.5 * np.cross(Q[2] - Q[0], Q[3] - Q[1])
            assert A @ (merkez - Q.mean(axis=0)) > 0
            toplam += A
        assert np.max(np.abs(toplam)) < TOL

    def test_tet10_koseleri_kullanilir(self):
        X, T = kuhn_tet_agi(1, 1, 1, jitter=0.0)
        X10 = np.vstack([X, np.zeros((len(T) * 6, 3))])
        T10 = np.hstack([T, len(X) + np.arange(len(T) * 6).reshape(-1, 6)])
        a = mesh_quality(X, T, 'tet4')
        b = mesh_quality(X10, T10, 'tet10')
        assert b['corner_nodes_only'] and not a['corner_nodes_only']
        for ad in a['metrics']:
            assert np.array_equal(a['metrics'][ad]['values'],
                                  b['metrics'][ad]['values'])


class TestGirdiKapisi:
    def test_2b_oq_desteklenmez(self):
        X, E = _tek([[0, 0], [1, 0], [1, 1], [0, 1]])
        with pytest.raises(UnsupportedMetricError):
            orthogonal_quality(X, E, 'quad4')
        q = mesh_quality(X, E, 'quad4')
        assert 'orthogonal_quality' not in q['metrics']
        assert q['unsupported'][0]['metric'] == 'orthogonal_quality'

    def test_manifold_olmayan(self):
        X = np.vstack([DIK_TET, [[0.3, 0.3, -1.0], [0.2, 0.2, -2.0]]])
        T = np.array([[0, 1, 2, 3], [0, 2, 1, 4], [0, 2, 1, 5]])
        with pytest.raises(MeshQualityError, match='manifold'):
            orthogonal_quality(X, T, 'tet4')

    def test_gecersiz_ve_bos(self):
        X, E = _tek(DIK_TET)
        with pytest.raises(MeshQualityError):
            skewness(X[:, :2], E, 'tet4')
        with pytest.raises(MeshQualityError):
            skewness(X, E, 'pyramid5')
        X2 = X.copy()
        X2[1, 0] = np.nan
        with pytest.raises(MeshQualityError, match='NaN'):
            element_quality(X2, E, 'tet4')
        with pytest.raises(EmptySetError):
            element_quality(X, np.zeros((0, 4), int), 'tet4')
        with pytest.raises(MeshQualityError):
            element_quality(X, E.astype(float), 'tet4')
        with pytest.raises(MeshError):
            skewness_band([0.1, np.nan])

    def test_rapor_alanlari(self):
        X, T = kuhn_tet_agi(1, 1, 2, jitter=0.1, tohum=1)
        q = mesh_quality(X, T, 'tet4')
        for ad in ('skewness', 'orthogonal_quality', 'element_quality'):
            m = q['metrics'][ad]
            assert len(m['values']) == len(T)
            st = m['stats']
            assert st['min'] <= st['mean'] <= st['max']
            kotu = st['worst_element']
            assert m['values'][kotu] == st['worst_value']
            assert q['worst_centroid'][ad] == pytest.approx(
                X[T[kotu]].mean(axis=0).tolist())
            assert m['source']
        assert sum(q['skewness_band_counts'].values()) == len(T)

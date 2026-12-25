"""Küçük çok amaçlı eniyileme çekirdeği: NSGA-II ve kısıt onarımı (yalnız numpy).

Karar (22 Ara 2026, 21:25): ``pymoo`` ve ``cma`` pakete girmez. Burada olan:

* :class:`NSGA2` — baskınlık sıralaması, kalabalık mesafesi, kısıt baskınlığı
  ve ikili turnuva: Deb, Pratap, Agarwal, Meyarivan, "A fast and elitist
  multiobjective genetic algorithm: NSGA-II", IEEE Trans. Evol. Comput. 6(2),
  2002, s. 182-197 (kısıtlı baskınlık: VI. bölüm). Sürekli değişkende
  benzetimli ikili çaprazlama (SBX; Deb & Agrawal, Complex Systems 9, 1995)
  ve sınırlı polinom mutasyonu (Deb & Goyal, 1996). Ayrık değişkende tekdüze
  çaprazlama ve rastgele yeniden seçim.
* :class:`Repair` — uygun nokta çıkmamış mimaride ihlali azaltan CMA-ES;
  bağıntılar ve varsayılan katsayılar: N. Hansen, "The CMA Evolution
  Strategy: A Tutorial", arXiv:1604.00772, Tablo 1 ve Şekil 6 (yalnız pozitif
  ağırlıklar).

İkisi de sor/bildir (``ask``/``tell``) biçimindedir: değerlendirme, ilerleme
ve iptal çağıranın elindedir. Rastgelelik yalnız verilen tohumdan gelir; aynı
tohum aynı nokta dizisini verir. Bütün ölçütler küçültülür; ihlal ``g <= 0``
ise nokta uygundur. Sürekli değişkenler birim küptedir.
"""

import math
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np

#: SBX dağılım indeksi, mutasyon dağılım indeksi, çiftin çaprazlanma olasılığı
#: (Deb vd. 2002, V. bölüm: eta_c = eta_m = 20, p_c = 0,9, p_m = 1/n). SBX
#: indeksi 15 alındı (daha geniş arama); kıyas ``nsga2_kiyas.json``.
SBX_ETA = 15.0
MUTATION_ETA = 20.0
CROSSOVER_PROB = 0.9
#: Yinelenen çocuk yerine yenisi en çok bu kadar kez denenir.
_DUPLICATE_RETRIES = 20

Point = Tuple[Tuple[float, ...], Tuple[int, ...]]


def constrained_dominates(fa, ga: float, fb, gb: float) -> bool:
    """a, b'yi kısıtlı baskınlıkla baskılar mı? (Deb vd. 2002, tanım 1)"""
    if ga <= 0.0 < gb:
        return True
    if ga > 0.0:
        return gb > 0.0 and ga < gb
    fa, fb = np.asarray(fa), np.asarray(fb)
    return bool(np.all(fa <= fb) and np.any(fa < fb))


def ranks(F: np.ndarray, G: np.ndarray) -> np.ndarray:
    """Kısıtlı baskınlık sırası (0 = cephe). Uygun olmayanlar uygunların
    ardından, ihlale göre sıralanır."""
    F, G = np.atleast_2d(np.asarray(F, float)), np.asarray(G, float)
    n = len(F)
    le = np.all(F[:, None, :] <= F[None, :, :], axis=2)
    lt = np.any(F[:, None, :] < F[None, :, :], axis=2)
    ok = G <= 0.0
    dom = np.where(ok[:, None] & ok[None, :], le & lt,
                   np.where(ok[:, None] & ~ok[None, :], True,
                            ~ok[:, None] & ~ok[None, :]
                            & (G[:, None] < G[None, :])))
    kalan = np.ones(n, bool)
    sira = np.zeros(n, int)
    k = 0
    while kalan.any():
        cephe = kalan & ~np.any(dom & kalan[:, None], axis=0)
        sira[cephe] = k
        kalan &= ~cephe
        k += 1
    return sira


def crowding(F: np.ndarray) -> np.ndarray:
    """Aynı cephenin kalabalık mesafesi (Deb vd. 2002, III-B)."""
    F = np.atleast_2d(np.asarray(F, float))
    n, m = F.shape
    d = np.zeros(n)
    if n <= 2:
        return np.full(n, np.inf)
    for j in range(m):
        s = np.argsort(F[:, j], kind='stable')
        aralik = F[s[-1], j] - F[s[0], j]
        d[s[0]] = d[s[-1]] = np.inf
        if aralik > 0:
            d[s[1:-1]] += (F[s[2:], j] - F[s[:-2], j]) / aralik
    return d


def _sort_key(F, G):
    """(sıra, kalabalık): turnuva ve hayatta kalma için."""
    r = ranks(F, G)
    d = np.zeros(len(r))
    for k in np.unique(r):
        i = np.flatnonzero(r == k)
        d[i] = crowding(np.asarray(F)[i])
    return r, d


def _sbx(a, b, rng):
    """Sınırlı SBX, [0, 1] aralığında; iki çocuk."""
    c1, c2 = a.copy(), b.copy()
    if rng.random() > CROSSOVER_PROB:
        return c1, c2
    for k in range(len(a)):
        # Sıra sabittir: rastgele sayı tüketimi değere bağlı değildir.
        u0, u, takas = rng.random(3)
        if u0 > 0.5 or abs(a[k] - b[k]) < 1e-14:
            continue
        x1, x2 = min(a[k], b[k]), max(a[k], b[k])

        def cocuk(beta, isaret):
            alfa = 2.0 - beta ** -(SBX_ETA + 1.0)
            bq = ((u * alfa) ** (1.0 / (SBX_ETA + 1.0)) if u <= 1.0 / alfa
                  else (1.0 / (2.0 - u * alfa)) ** (1.0 / (SBX_ETA + 1.0)))
            return 0.5 * ((x1 + x2) + isaret * bq * (x2 - x1))
        y1 = cocuk(1.0 + 2.0 * x1 / (x2 - x1), -1.0)
        y2 = cocuk(1.0 + 2.0 * (1.0 - x2) / (x2 - x1), 1.0)
        y1, y2 = min(max(y1, 0.0), 1.0), min(max(y2, 0.0), 1.0)
        c1[k], c2[k] = (y2, y1) if takas <= 0.5 else (y1, y2)
    return c1, c2


def _mutate(x, n_active, rng):
    """Sınırlı polinom mutasyonu, [0, 1]; olasılık 1/(etkin değişken)."""
    p = 1.0 / max(n_active, 1)
    y = x.copy()
    r = rng.random((len(x), 2))
    us = 1.0 / (MUTATION_ETA + 1.0)
    for k in range(len(x)):
        if r[k, 0] >= p:
            continue
        u = r[k, 1]
        if u < 0.5:
            v = 2 * u + (1 - 2 * u) * (1 - y[k]) ** (MUTATION_ETA + 1)
            d = v ** us - 1.0
        else:
            v = 2 * (1 - u) + 2 * (u - 0.5) * y[k] ** (MUTATION_ETA + 1)
            d = 1.0 - v ** us
        y[k] = min(max(y[k] + d, 0.0), 1.0)
    return y


class NSGA2:
    """Karışık değişkenli NSGA-II (sor/bildir).

    ``n_real``: sürekli gen sayısı; ``categories``: her ayrık değişkenin
    seçenek sayısı. ``active(c)``: ayrık seçime göre KULLANILAN sürekli gen
    sayısı (ötekiler yineleme denetimine ve mutasyon olasılığına girmez).
    """

    def __init__(self, n_real: int, categories: Sequence[int] = (), *,
                 population: int, seed: int,
                 initial: Optional[Sequence[Point]] = None,
                 offspring: Optional[int] = None,
                 active: Optional[Callable[[Tuple[int, ...]], int]] = None):
        self.n_real, self.categories = int(n_real), tuple(categories)
        self.population = max(2, int(population))
        self.offspring = int(offspring or self.population)
        self.active = active or (lambda c: self.n_real)
        self.rng = np.random.default_rng(int(seed))
        self._seen = set()
        self.X = np.empty((0, self.n_real))
        self.K = np.empty((0, len(self.categories)), int)
        self.F: Optional[np.ndarray] = None
        self.G: Optional[np.ndarray] = None
        self._bekleyen: List[Point] = []
        self._ilk = list(initial or [])

    def _anahtar(self, x, c):
        return (tuple(c), tuple(round(float(v), 12)
                                for v in x[:self.active(tuple(c))]))

    def _rastgele(self) -> Point:
        x = self.rng.random(self.n_real)
        c = tuple(int(self.rng.integers(n)) for n in self.categories)
        return tuple(float(v) for v in x), c

    def ask(self) -> List[Point]:
        """Değerlendirilecek yeni noktalar."""
        out: List[Point] = []
        if self.F is None:
            for x, c in self._ilk:
                k = self._anahtar(x, c)
                if k not in self._seen:
                    self._seen.add(k)
                    out.append((tuple(map(float, x)), tuple(map(int, c))))
            while len(out) < self.population and not self._ilk:
                p = self._rastgele()
                if self._anahtar(*p) not in self._seen:
                    self._seen.add(self._anahtar(*p))
                    out.append(p)
        else:
            r, d = _sort_key(self.F, self.G)
            n = len(r)

            havuz: List[int] = []

            def turnuva():
                # Özgün koddaki gibi karıştırılmış sıradan ardışık çiftler:
                # herkes eşit sayıda turnuvaya girer (yanlı sürüklenme az).
                if len(havuz) < 2:
                    havuz[:] = [int(v) for v in self.rng.permutation(n)]
                i, j = havuz.pop(), havuz.pop()
                if r[i] != r[j]:
                    return i if r[i] < r[j] else j
                return i if d[i] >= d[j] else j
            deneme = 0
            while len(out) < self.offspring:
                a, b = turnuva(), turnuva()
                x1, x2 = _sbx(self.X[a], self.X[b], self.rng)
                for x, ana, diger in ((x1, a, b), (x2, b, a)):
                    c = []
                    for q, nk in enumerate(self.categories):
                        u = self.rng.random(3)
                        v = int(self.K[diger if u[0] < 0.5 else ana][q])
                        if u[1] < 1.0 / (len(self.categories)
                                         + self.n_real):
                            v = min(int(u[2] * nk), nk - 1)
                        c.append(v)
                    x = _mutate(x, self.active(tuple(c)), self.rng)
                    k = self._anahtar(x, c)
                    if k in self._seen and deneme < \
                            _DUPLICATE_RETRIES * self.offspring:
                        deneme += 1
                        continue
                    self._seen.add(k)
                    if len(out) < self.offspring:
                        out.append((tuple(float(v) for v in x), tuple(c)))
        self._bekleyen = out
        return list(out)

    def tell(self, F, G) -> None:
        """Son ``ask`` noktalarının ölçütleri; en iyi nüfus kalır."""
        F = np.asarray(F, float).reshape(len(self._bekleyen), -1)
        G = np.asarray(G, float).reshape(len(self._bekleyen))
        n = len(self._bekleyen)
        X = np.array([p[0] for p in self._bekleyen]).reshape(n, self.n_real)
        K = np.array([p[1] for p in self._bekleyen], int).reshape(
            n, len(self.categories))
        if self.F is not None:
            X, K = np.vstack([self.X, X]), np.vstack([self.K, K])
            F, G = np.vstack([self.F, F]), np.concatenate([self.G, G])
        r, d = _sort_key(F, G)
        # Kalabalık mesafesi kesilen cephede BİR kez hesaplanır (2002 biçimi).
        sira = np.lexsort((-d, r))[:self.population]
        self.X, self.K, self.F, self.G = X[sira], K[sira], F[sira], G[sira]
        self._bekleyen = []


class Repair:
    """İhlal azaltan CMA-ES, [0, 1]^n içinde (Hansen, arXiv:1604.00772).

    Sınır dışına düşen örnek sınıra çekilir ve değerlendirilen nokta odur;
    sıralamaya çekilme uzaklığının karesi eklenir (öğreticinin B.5 bölümü).
    """

    def __init__(self, x0, sigma: float, seed: int,
                 popsize: Optional[int] = None):
        n = self.n = len(x0)
        self.m, self.sigma = np.asarray(x0, float).copy(), float(sigma)
        self.lam = int(popsize or 4 + int(3 * math.log(max(n, 1))))
        mu = self.lam // 2
        w = np.log((self.lam + 1) / 2.0) - np.log(np.arange(1, mu + 1))
        self.w = w / w.sum()
        me = self.mueff = 1.0 / float((self.w ** 2).sum())
        self.cs = (me + 2) / (n + me + 5)
        self.ds = 1 + 2 * max(0.0, math.sqrt((me - 1) / (n + 1)) - 1) + self.cs
        self.cc = (4 + me / n) / (n + 4 + 2 * me / n)
        self.c1 = 2.0 / ((n + 1.3) ** 2 + me)
        self.cmu = min(1 - self.c1, 2 * (0.25 + me + 1 / me - 2)
                       / ((n + 2) ** 2 + me))
        self.chi = math.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
        self.C, self.ps, self.pc = np.eye(n), np.zeros(n), np.zeros(n)
        self.t = 0
        self.rng = np.random.default_rng(int(seed))

    def ask(self) -> List[Tuple[float, ...]]:
        w, B = np.linalg.eigh(self.C)
        # Öz vektör işareti kitaplığa göre değişebilir: sabitlenir.
        B = B * np.where(B[np.argmax(np.abs(B), axis=0),
                           np.arange(self.n)] < 0, -1.0, 1.0)
        D = np.sqrt(np.maximum(w, 1e-20))
        self._isqrt = B @ np.diag(1 / D) @ B.T
        z = self.rng.standard_normal((self.lam, self.n))
        self._y = z @ np.diag(D) @ B.T
        ham = self.m + self.sigma * self._y
        self._x = np.clip(ham, 0.0, 1.0)
        self._ceza = ((ham - self._x) ** 2).sum(axis=1)
        return [tuple(float(v) for v in x) for x in self._x]

    def tell(self, violation: Sequence[float]) -> None:
        g = np.asarray(violation, float) + self._ceza
        i = np.argsort(g, kind='stable')[:len(self.w)]
        y = (self._x[i] - self.m) / self.sigma
        yw = self.w @ y
        self.m = np.clip(self.m + self.sigma * yw, 0.0, 1.0)
        self.t += 1
        self.ps = (1 - self.cs) * self.ps + math.sqrt(
            self.cs * (2 - self.cs) * self.mueff) * (self._isqrt @ yw)
        n_ps = float(np.linalg.norm(self.ps))
        hs = float(n_ps / math.sqrt(1 - (1 - self.cs) ** (2 * self.t))
                   < (1.4 + 2 / (self.n + 1)) * self.chi)
        self.pc = (1 - self.cc) * self.pc + hs * math.sqrt(
            self.cc * (2 - self.cc) * self.mueff) * yw
        self.C = ((1 - self.c1 - self.cmu) * self.C
                  + self.c1 * (np.outer(self.pc, self.pc)
                               + (1 - hs) * self.cc * (2 - self.cc) * self.C)
                  + self.cmu * (y.T * self.w) @ y)
        self.sigma *= math.exp(min(1.0, (self.cs / self.ds)
                                   * (n_ps / self.chi - 1)))


def hypervolume_2d(points, reference) -> float:
    """İki ölçütlü hacim göstergesi (küçültme), kesin süpürme."""
    r1, r2 = (float(v) for v in reference)
    p = sorted((float(a), float(b)) for a, b in points
               if a < r1 and b < r2)
    alan, y = 0.0, r2
    for f1, f2 in p:
        if f2 < y:
            alan += (r1 - f1) * (y - f2)
            y = f2
    return alan

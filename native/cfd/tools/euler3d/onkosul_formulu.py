# -*- coding: utf-8 -*-
"""e3_solver.hpp başlığındaki f(A)δ formülünün bağımsız denetimi (yalnız NumPy).

f(λ) = λ için Euler akı jakobiyeni karmaşık adımla, f(λ) = max(λ, 0) için
özayrışımla karşılaştırılır; 200 rastgele durum ve normal, ses hızıyla
ölçeklenmiş değişkenlerde en büyük fark / a yazılır.
"""

import numpy as np

GAMMA = 1.3


def formul(u, n, a, f):
    g1 = GAMMA - 1
    q2, un = 0.5 * u @ u, u @ n
    dp = g1 * np.array([q2, *(-u), 1.0])
    dm = np.array([-un, *n, 0.0])
    c1 = np.array([1.0, *u, a * a / g1 + q2])
    c2 = np.array([0.0, *n, un])
    f1, up, dn = f(un), f(un + a), f(un - a)
    s, t = 0.5 * (up + dn) - f1, 0.5 * (up - dn) / a
    return f1 * np.eye(5) + np.outer(c1, s / a ** 2 * dp + t * dm) + np.outer(c2, t * dp + s * dm)


def aki(U, n):
    v = U[1:4] / U[0]
    p = (GAMMA - 1) * (U[4] - 0.5 * U[0] * np.sum(v * v))
    un = np.sum(v * n)
    return np.array([U[0] * un, *(U[1:4] * un + p * n), (U[4] + p) * un])


def main():
    r = np.random.default_rng(0)
    fark = {'kendisi': 0.0, 'pozitif kısmı': 0.0}
    for _ in range(200):
        rho, p = 10 ** r.uniform(-2, 2), 10 ** r.uniform(3, 7)
        a = np.sqrt(GAMMA * p / rho)
        u = a * r.uniform(-2, 2, 3)
        n = r.normal(size=3)
        n /= np.linalg.norm(n)
        U = np.array([rho, *(rho * u), p / (GAMMA - 1) + 0.5 * rho * u @ u])
        A = np.zeros((5, 5))
        for j in range(5):
            h = 1e-30 * max(abs(U[j]), 1.0)
            V = U.astype(complex)
            V[j] += 1j * h
            A[:, j] = aki(V, n).imag / h
        d = np.diag([1, 1 / a, 1 / a, 1 / a, 1 / a ** 2])
        di = np.linalg.inv(d)
        w, R = np.linalg.eig(d @ A @ di)
        poz = (R @ np.diag(np.maximum(w.real, 0)) @ np.linalg.inv(R)).real
        for ad, bek, f in (('kendisi', d @ A @ di, lambda x: x),
                           ('pozitif kısmı', poz, lambda x: max(x, 0.0))):
            fark[ad] = max(fark[ad], np.abs(d @ formul(u, n, a, f) @ di - bek).max() / a)
    print({k: f'{v:.1e}' for k, v in fark.items()})


if __name__ == '__main__':
    main()

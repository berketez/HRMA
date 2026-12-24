"""Serbest–serbest Timoshenko kirişi: 3B montaj kipinin bağımsız denetimi.

Dönel parçaların kesitleri (``[x, r]`` çokgenleri) eksen boyunca dilimlenir;
her dilimde kütle, dönme ataleti, eğilme ve kayma rijitliği parçaların
toplamıdır (birleşimler kaynamış sayılır, yani 3B hesabın 'bonded' ucu).
Kayma katsayısı Cowper (1966), içi boş dairesel kesit.
"""
import math

import numpy as np


def _kesit(profil, x):
    """Çokgenin ``x`` düzlemindeki ``[r_iç, r_dış]`` aralıkları."""
    r = []
    for (xa, ra), (xb, rb) in zip(profil, profil[1:] + profil[:1]):
        if (xa <= x) != (xb <= x):
            r.append(ra + (rb - ra) * (x - xa) / (xb - xa))
    r.sort()
    return list(zip(r[::2], r[1::2]))


def egilme_kipleri_hz(parcalar, n=400, kip=2):
    """``parcalar``: ``{'profil': [(x_m, r_m)…], 'E', 'rho', 'nu', 'dolu'}``;
    ``dolu``: delikler düşülmüş kütle payı. İlk ``kip`` esnek kipin Hz'i."""
    from scipy.linalg import eigh
    x0 = min(p[0] for q in parcalar for p in q['profil'])
    x1 = max(p[0] for q in parcalar for p in q['profil'])
    dx = (x1 - x0) / n
    N = 2 * (n + 1)
    K, M = np.zeros((N, N)), np.zeros((N, N))
    for e in range(n):
        x = x0 + (e + 0.5) * dx
        m = J = EI = GA = 0.0
        for q in parcalar:
            for a, b in _kesit(q['profil'], x):
                A = math.pi * (b * b - a * a)
                I = math.pi / 4.0 * (b ** 4 - a ** 4)
                o, nu = (a / b) ** 2, q['nu']
                kappa = (6 * (1 + nu) * (1 + o) ** 2
                         / ((7 + 6 * nu) * (1 + o) ** 2 + (20 + 12 * nu) * o))
                m += q['rho'] * A * q['dolu']
                J += q['rho'] * I * q['dolu']
                EI += q['E'] * I
                GA += kappa * q['E'] / (2 * (1 + nu)) * A
        assert m > 0.0, 'montaj %g m kesitinde kopuk' % x
        B = np.array([-1 / dx, -0.5, 1 / dx, -0.5])      # kayma (tek nokta)
        C = np.array([0.0, -1 / dx, 0.0, 1 / dx])        # eğrilik
        k = dx * (GA * np.outer(B, B) + EI * np.outer(C, C))
        c = dx / 6.0 * np.array([[2.0, 1.0], [1.0, 2.0]])
        g = np.zeros((4, 4))
        g[np.ix_([0, 2], [0, 2])] = m * c
        g[np.ix_([1, 3], [1, 3])] = J * c
        s = slice(2 * e, 2 * e + 4)
        K[s, s] += k
        M[s, s] += g
    w2 = eigh(K, M, eigvals_only=True, subset_by_index=[0, kip + 1])
    assert abs(w2[1]) < 1e-3 * w2[2], w2                 # iki rijit gövde kipi
    return [math.sqrt(v) / (2 * math.pi) for v in w2[2:]]

# -*- coding: utf-8 -*-
"""`sst_sikistirilabilirlik.patch` kaynak terimleri ⟷ bağımsız NumPy hesabı (10⁴ rastgele nokta).

    python native/cfd/tools/sst_sinav/yama/kahin_sikisma.py <yamalı yapı>/site

Beklenen, denklemden elle kurulur: E_k = (1−F1)M_t²ρε(−α1 − α2 P̃/ρε + α3), ω'ya −(ω/k)E_k.
Yamalı kaynağın net k ve ω kaynağı, düzeltmesiz kaynağa bu payların eklenmesiyle aynı olmalı.
"""
import sys

import numpy as np

sys.path.insert(0, sys.argv[1])
import hrma_cfd_native as n  # noqa: E402

rng = np.random.default_rng(30)
N = 10000
lg = lambda a, b: 10.0 ** rng.uniform(a, b, N)  # noqa: E731
rho, k, w, mu, S, d = lg(-2, 2), lg(-3, 4), lg(1, 7), lg(-5.5, -4), lg(1, 7), lg(-7, 0)
cross, mt2 = rng.choice([-1, 1], N) * lg(0, 12), lg(-6, 0)
a = (rho, k, w, mu, S, cross, d)
b0, b1, b2 = n.sst.source(*a), n.sst.source(*a, mt2=mt2), n.sst.source(*a, mt2=np.zeros(N))
net = lambda s: (s['production_k'] - s['destruction_k'],  # noqa: E731
                 s['production_w'] - s['destruction_w'] + s['cross_w'])
eps = 0.09 * rho * w * k                                 # ρε
E = (1.0 - b0['f1']) * mt2 * eps * (-1.0 - 0.40 * b0['production_k'] / eps + 0.20)
ol = lambda s: (s['production_k'] + s['destruction_k'],  # noqa: E731
                s['production_w'] + s['destruction_w'] + np.abs(s['cross_w']))
hk = np.abs(net(b1)[0] - (net(b0)[0] + E)) / ol(b1)[0]
hw = np.abs(net(b1)[1] - (net(b0)[1] - w / k * E)) / ol(b1)[1]
print('en büyük bağıl fark  k: %.2e  ω: %.2e' % (hk.max(), hw.max()))
print('mt2 = 0 bit-aynı:', all(np.array_equal(b0[q], b2[q]) for q in b0))
print('E_k payı en çok (ölçeğe göre): %.2f' % (np.abs(E) / ol(b1)[0]).max())
k0 = n.sst.source(*[np.array([x]) for x in (1.0, 0.0, 1e4, 2e-5, 1e5, 0.0, 1.0)], mt2=np.array([0.1]))
print('k = 0 sonlu:', all(np.isfinite(v).all() for v in k0.values()))
sys.exit(0 if max(hk.max(), hw.max()) < 1e-12 else 1)

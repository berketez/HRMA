# hrma/cfd — karışım kesri Z'nin taşınımı (CFD-R1)
"""Yakınsamış oda akışında karışım kesri Z = yakıt akımından gelen kütlenin payı.

    ∇·(ρuZ) = ∇·[(μ/Sc + μ_t/Sc_t)∇Z],   Z = 1 yakıt, Z = 0 oksitleyici.

Z korunan skalerdir: yanma onu değiştirmez. Yerel O/F = (1 − Z)/Z.

AYRIKLAŞTIRMA ayrı yazılmadı: taşınım ve difüzyon işleci, akışı çözen yerel
çekirdeğin kendi türler denklemidir (``ChamberFlow.rate``); kütle akısı ve μ_t
böylece akışla bit bit aynıdır, Z'nin dengesi kütle dengesiyle birlikte kapanır.
İki iz aynı gaz olduğu için işleç Z'de doğrusaldır (sınırlayıcı
dışında): birinci mertebe matris renkli farkla kurulur, doğrudan çözülür; ikinci
mertebe (minmod) kusur düzeltmesiyle ona eklenir.

KAYNAK: korunan skaler ve O/F bağıntısı R. W. Bilger (Combust. Sci. Technol. 13,
1976) ve N. Peters, Turbulent Combustion (2000) — metinleri okunmadı; kütle
dengesinden doğrudan çıkar.
"""

from __future__ import annotations

import numpy as np

from hrma.cfd.chamber_core import Linear


class _ScalarView:
    """``Linear``'a tek değişkenli (Z) kalıntı gösterir: x[..., 0] = Z."""

    def __init__(self, flow, q):
        self.flow, self.q, self.first = flow, q, flow.first

    def rate(self, x, solver=None):
        y = self.q.copy()
        y[..., 4] = x[..., 0] * y[..., 0]
        r = self.flow.rate(y, solver)
        # Akışın hücre başına kalan kütle açığı Z'ye kaynak olmasın: d(ρZ)/dt − Z dρ/dt.
        return r[..., 4:5] - x[..., :1] * r[..., :1]


#: Z'nin ardışık değişimi. minmod iki eğim arasında zıpladığı için ikinci mertebede
#: değişim 5e-7 … 2e-6'da durur (ölçüldü, sıvı oda); denge o düzeyde 1e-7'ye kapanır.
Z_TOL = 1.0e-5
#: Giren ile çıkan Z debisinin farkı / toplam debi (KABUL O5).
Z_BALANCE = 1.0e-6
#: Yineleme sınırı. Hibrit örneğin ince ağı 136 yinelemede kapandı (toplam 1,4 s);
#: eski sınır 120 onu 1,1e-6'da kesiyordu. Daha önce kapanan koşuları etkilemez.
Z_ITERATIONS = 400
#: Kusur düzeltmesi bu yinelemede değişimi hâlâ 100·``Z_TOL``ün üstünde bırakıyorsa
#: ikinci mertebe kalıntının GMRES'ine geçilir. ÖLÇÜLDÜ (25 Ara 2026, %10 filmli
#: sıvı örnek, orta ağ): cidardaki ince film tabakasında kusur düzeltmesi 400
#: yinelemede kapanmadı (değişim 2,3e-3), GMRES 8 adımda 5e-6'ya indi. Daha önce
#: kapanan koşuların yolu değişmez.
Z_STALL = 150


def _krylov_step(view, linear, x, r, volume, second):
    """Kalıntıyı küçülten GMRES adımı δZ (sınırlayıcı kırıksa adım kısalır)."""
    d = linear.solve(view, x, r, second, rtol=0.05, restart=30)
    size = np.abs(r[..., 0] * volume).sum()
    for _ in range(5):
        if np.abs(view.rate(x + d, second)[..., 0] * volume).sum() < size:
            break
        d = 0.5 * d
    return d[..., 0]


def solve_mixture_fraction(flow, tol=Z_TOL, max_iterations=Z_ITERATIONS, second_order=True, inlet_Z=None):
    """Z alanını çözer, ``flow``'a yazar ve ölçülerini döndürür.

    ``converged``: ardışık değişim ≤ tol ve denge ≤ ``Z_BALANCE``. ``balance``: giren ile çıkan Z debisinin
    farkı / toplam debi. ``overshoot``: Z'nin [0, 1] dışına en büyük taşması. ``inlet_Z``:
    aynı akışta başka giriş Z'si (hücre başına); None → bantların kendi akımı.
    """
    flow.use_inlet_Z(flow.Zin if inlet_Z is None else np.asarray(inlet_Z, float))
    g, q = flow.g, flow.pack()
    view, linear = _ScalarView(flow, q), Linear(g.ni, g.nj, [1.0])
    x = (q[..., 4] / q[..., 0])[..., None]
    linear.factor(view, x, np.full((g.ni, g.nj), 1e-12 / flow.heat_scale()))
    change, step, history = np.inf, 0, []
    omega, krylov = 1.0, False
    for step in range(1, max_iterations + 1):
        r = view.rate(x, None if second_order else flow.first)
        if step >= Z_STALL and (krylov or change > 100.0 * tol):
            krylov, omega = True, 1.0
            d = _krylov_step(view, linear, x, r, g.volume, None if second_order else flow.first)
        else:
            d = linear.lu.solve(r[..., 0].ravel() / linear.scale[0]).reshape(g.ni, g.nj)
        change = float(np.abs(d).max())
        history.append(change)
        if not krylov and len(history) > 12 and change > 0.7 * history[-6]:
            omega = max(0.2, 0.7 * omega)       # sınırlayıcı iki dal arasında salınıyorsa sönümle
        x[..., 0] += omega * d
        gap = abs(float((r[..., 0] * g.volume).sum())) / flow.mdot
        if change <= tol and gap <= 0.3 * Z_BALANCE:
            break
    q[..., 4] = x[..., 0] * q[..., 0]
    flow.rate(q, None if second_order else flow.first)
    flow.U, flow.RY = flow.unpack(q)
    balance = flow.balance()['Z']
    flow.rate(q)                                # flow.last: ikinci mertebe akışın çıktısı
    Z = x[..., 0]
    return Z, dict(converged=change <= tol and abs(balance) <= Z_BALANCE, iterations=step, change=change,
                   balance=balance, overshoot=float(max(-Z.min(), Z.max() - 1.0, 0.0)),
                   schmidt_turbulent=flow.schmidt, order=2 if second_order else 1)

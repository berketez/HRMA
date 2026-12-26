# hrma/cfd_shock.py — geri basınçla nozulun içine giren şokun kararlı 2B çözümü
"""Şoklu 2B nozul akışı: seçimi dondurulmuş şemada Newton (kulvar Y6, 25 Ara 2026).

NEDEN AYRI YOL. Geri basınç şoku nozulun içine çekince ``hrma.cfd.steady``in
yürüyüşü yakınsamıyor, bazı girdilerde alan bozuluyordu (ÖLÇÜLDÜ: hibrit örnek,
geri basınç 12 bar: 20 000 yineleme, debi −3,8·10¹² kg/s). İki kök neden var:

* minmod'un seçimi (geri fark, ileri fark, sıfır) ve şok sensörünün çarpanı
  komşu iki durum arasında atlıyor; kalıntı 1e-4 dolayında salınıyor;
* HLLC akısı ağa paralel güçlü şokta kararsızdır (Quirk, Int. J. Numer.
  Methods Fluids 18, 1994; kaynak doğrulanmadı). ÖLÇÜLDÜ (sıvı örnek, Pb/P₀ =
  0,4): HLLC ile alan oturmuyor, şok ıraksak boyun %2-2,5'i kadar öne kayıyor;
  şok çekirdeği yüzlerinde HLL ile (çekirdeğin ``shock_band_flux='hll'``i)
  oturuyor, 1B yerinden farkı %0,1.

ŞEMA, ``euler_core.residual_axisym`` ile aynı ayrıklaştırmadır (sınır yüzleri,
hayalet katmanlar, sensör ve duvar akısı ondan ithal edilir, burada yazılmaz);
farkı şok çekirdeği yüzlerindeki HLL akısıdır. Aynı şemayı C++ çekirdeği de
gerçekler: ``live_residual`` onunla kıyaslanır (tests/test_v310_yg_y6_sok.py).

ÇÖZÜM
1. Başlangıç: 1B dik şoklu akış (``hrma.flow.quasi1d.solve_nozzle``).
2. C++ çekirdek (varsa) zaman benzeri yürüyüşle şoku yerine götürür.
3. Seçim, sensör çarpanı ve HLL yüzleri alandan bir kez alınıp dondurulur; kalan
   denklem türevlenebilirdir, seyrek Jacobian'lı Newton köke iner.
4. Dondurulanlar yeni alandan tazelenir ve 3 yinelenir.

HÜKÜM, CANLI şemanın kalıntısıyladır (dondurma yalnız yoldur): tazelenmiş
seçimle ölçülen kalıntı ``steady.DEFAULT_TOL_RES`` altına inmeden "yakınsadı"
denmez.

MODEL SINIRI. Eğri şokun arkasında durma basıncı kesit boyunca farklıdır;
zayıf akım ıraksak bölümde yavaşlayıp ters dönebilir. Sürtünmesiz denklem kapalı
bir girdabın içini belirlemez (Batchelor, J. Fluid Mech. 1, 1956; kaynak
doğrulanmadı) ve bu alanlar oturmuyor. ÖLÇÜLDÜ (60×12): Pb/P₀ = 0,2 (sıvı) ve
0,6 (hibrit, katı, sıvı) girdilerinde 47-106 hücrede geri akış; geri akışsız beş
girdinin beşi de köke indi. 120×24 ağda geri akış daha erken başlıyor (sıvıda
0,4'te). Geri akış varsa sayı verilmez, nedeni yazılır.
"""

from __future__ import annotations

import math
import time

import numpy as np

from hrma.cfd import euler_core as ec

__all__ = ['FrozenShockScheme', 'OneDimensionalRefused', 'one_dimensional_field', 'shock_in_nozzle',
           'shock_position', 'backflow_cells', 'solve_shocked']

#: Kalıntı bunun üstündeyken seçim her adımda yenilenir, altında donar.
#: BİZİM KARARIMIZ: C++ yürüyüşünün salınım tabanı 1e-4…1e-2 ölçüldü.
FREEZE_BELOW = 1.0e-2
#: Newton'un hedefi; ``steady.DEFAULT_TOL_RES``in (1e-8) yüzde biri.
NEWTON_TOLERANCE = 1.0e-10
#: Dondurulanların en çok kaç kez tazeleneceği (ölçülen: 1-6).
MAX_REFRESHES = 12
#: Bütçe SAYIYLA verilir, saatle değil: aynı girdi yavaş makinede de aynı sonuca
#: varsın. Eksenel hücre başına yürüyüşün kalıntı çağrısı (iki yürüyüşün her
#: biri) ve bütün Newton adımları. ÖLÇÜLDÜ (60×12): oturan girdilerde iki yürüyüş
#: 4 600-7 500 çağrı, Newton 0-18 adım.
MARCH_CALLS_PER_STATION = 80
MAX_NEWTON_STEPS = 40
#: Yalnız kilitlenmeye karşı duvar saati tavanı [s].
TIME_BUDGET_S = 180.0

# Beş hücrelik artı şablon (±2) için renkler: (i + 5j) mod 13, şablonun dokuz
# hücresine dokuz ayrı kalan verir; bir renkte satır başına en çok bir komşu var.
_COLOURS, _COLOUR_STEP = 13, 5
_STENCIL = ((0, 0),) + tuple((a, 0) for a in (-2, -1, 1, 2)) \
    + tuple((0, a) for a in (-2, -1, 1, 2))


def _hll(left, right, g):
    """HLL akısı, yüzey-normal çerçevesi (ρ, u_n, u_t, p); dalga hızları
    Einfeldt/Roe sınırları (Toro, 3. bs., Denk. 10.21 ve 10.52-10.54;
    ``hrma.cfd.riemann.hllc_flux`` ile aynı sınırlar)."""
    def split(w):
        rho, un, ut, p = (w[..., k] for k in range(4))
        e = p / (g - 1.0) + 0.5 * rho * (un * un + ut * ut)
        u = np.stack([rho, rho * un, rho * ut, e], axis=-1)
        f = np.stack([rho * un, rho * un * un + p, rho * un * ut,
                      (e + p) * un], axis=-1)
        return rho, un, ut, np.sqrt(g * p / rho), (e + p) / rho, u, f
    rl, ul, tl, al, hl, cl, fl = split(left)
    rr, ur, tr, ar, hr, cr, fr = split(right)
    ql, qr = np.sqrt(rl), np.sqrt(rr)
    inv = 1.0 / (ql + qr)
    un, ut = (ql * ul + qr * ur) * inv, (ql * tl + qr * tr) * inv
    a = np.sqrt(np.maximum((g - 1.0) * (
        (ql * hl + qr * hr) * inv - 0.5 * (un * un + ut * ut)), 0.0))
    sl = np.minimum(np.minimum(ul - al, un - a), 0.0)[..., None]
    sr = np.maximum(np.maximum(ur + ar, un + a), 0.0)[..., None]
    return (sr * fl - sl * fr + sl * sr * (cr - cl)) / (sr - sl)


def _hll_faces(w_l, w_r, n_hat, area, g):
    nz, nr = n_hat[..., 0], n_hat[..., 1]

    def turn(w):
        return np.stack([w[..., 0], w[..., 1] * nz + w[..., 2] * nr,
                         -w[..., 1] * nr + w[..., 2] * nz, w[..., 3]], -1)
    f = _hll(turn(w_l), turn(w_r), g)
    return np.stack([f[..., 0], f[..., 1] * nz - f[..., 2] * nr,
                     f[..., 1] * nr + f[..., 2] * nz, f[..., 3]],
                    -1) * area[..., None]


class FrozenShockScheme:
    """``residual_axisym``in ayrıklaştırması + şok çekirdeğinde HLL; minmod'un
    seçimi, sensör çarpanı φ ve HLL yüzleri ``freeze`` ile alandan alınır."""

    def __init__(self, grid, *, P0, T0, gamma, R, Pb, boundary_order=2):
        self.grid, self.Pb = grid, float(Pb)
        self.P0, self.T0 = float(P0), float(T0)
        self.gamma, self.R = float(gamma), float(R)
        self.order = int(boundary_order)
        self.geom = ec.precompute_geometry(grid)
        rho0 = self.P0 / (self.R * self.T0)
        a0 = math.sqrt(self.gamma * self.R * self.T0)
        # Ölçek steady.py ile aynı: ρ₀·a₀/L.
        self.scale = rho0 * a0 / float(grid.Z[-1, 0] - grid.Z[0, 0])
        self.volume_sum = float(np.sum(grid.volume))
        self._unit = np.array([rho0, rho0 * a0, rho0 * a0,
                               self.P0 / (self.gamma - 1.0)])
        ni, nj = grid.ni, grid.nj
        i, j = np.meshgrid(np.arange(ni), np.arange(nj), indexing='ij')
        colour = (i + _COLOUR_STEP * j) % _COLOURS
        self._colours = []
        for c in range(_COLOURS):
            mask = colour == c
            rows, cols = [], []
            for a, b in _STENCIL:
                r, q = i[mask] + a, j[mask] + b
                ok = (r >= 0) & (r < ni) & (q >= 0) & (q < nj)
                rows.append((r * nj + q)[ok])
                cols.append((i[mask] * nj + j[mask])[ok])
            self._colours.append((mask, np.concatenate(rows),
                                  np.concatenate(cols)))

    # -- alan ---------------------------------------------------------------
    def primitives(self, U):
        return ec.cons_to_prim_axisym(U, self.gamma)

    def physical(self, U):
        """Sonlu, ρ > 0, p > 0."""
        if not np.all(np.isfinite(U)):
            return False
        w = self.primitives(U)
        return bool(w[..., 0].min() > 0.0 and w[..., 3].min() > 0.0)

    def _ghosts(self, w):
        """``residual_axisym``in hayalet katmanları (aynı işlevlerle)."""
        g = self.geom
        w_in, w_out = ec.boundary_face_states(
            w, self.gamma, self.R, self.P0, self.T0, self.Pb, g['n_out_hat'],
            subsonic_anchor=ec.OUTLET_ANCHOR_EXTRAPOLATE,
            boundary_order=self.order)
        linear = self.order == 2
        g_in = 2.0 * w_in - w[0] if linear else w_in
        g_out = 2.0 * w_out - w[-1] if linear else w_out
        wi = np.concatenate([g_in[None], g_in[None], w, g_out[None],
                             g_out[None]], axis=0)
        n = g['wall_n_hat']
        near = (ec._extrapolate_wall_ghost(w[:, -1], w[:, -2], n,
                                           ec.WALL_BC_SLIP) if linear
                else ec._mirror_wall(w[:, -1], n, ec.WALL_BC_SLIP))
        wj = np.moveaxis(np.concatenate([
            ec._mirror_axis(w[:, 1])[:, None],
            ec._mirror_axis(w[:, 0])[:, None], w, near[:, None],
            ec._mirror_wall(w[:, -2], n, ec.WALL_BC_SLIP)[:, None]],
            axis=1), 1, 0)
        return wi, wj, w_in, w_out

    def freeze(self, U):
        """Seçim, φ ve HLL yüzleri bu alandan."""
        w = self.primitives(U)
        wi, wj, _, _ = self._ghosts(w)

        def pick(x):
            d = x[1:] - x[:-1]
            a, b = d[:-1], d[1:]
            same = a * b > 0.0
            back = np.abs(a) < np.abs(b)
            return (same & back).astype(float), (same & ~back).astype(float)
        self._pick = pick(wi), pick(wj)
        phi = ec.shock_cell_weight(wi[..., 3], wj[..., 3], w[..., 1],
                                   w[..., 2])
        self.phi = np.ones(w.shape[:2]) if phi is None else phi
        core = self.phi <= 0.0
        band_i = np.zeros((w.shape[0] + 1, w.shape[1]), dtype=bool)
        band_i[1:] |= core
        band_i[:-1] |= core
        band_j = np.zeros((w.shape[0], w.shape[1] + 1), dtype=bool)
        band_j[:, 1:] |= core
        band_j[:, :-1] |= core
        band_j[:, -1] = False                    # duvar yüzü analitiktir
        self._band = np.nonzero(band_i), np.nonzero(band_j)
        return self

    # -- kalıntı ------------------------------------------------------------
    def _slopes(self, w, wi, wj):
        def chosen(x, pick):
            d = x[1:] - x[:-1]
            return pick[0] * d[:-1] + pick[1] * d[1:]
        si, sj = chosen(wi, self._pick[0]), chosen(wj, self._pick[1])
        if self.order == 2:
            si[1] = 0.5 * ((wi[2] - wi[1]) + (wi[3] - wi[2]))
            for s, n, own, inner in ((si, w.shape[0], w[-1], w[-2]),
                                     (sj, w.shape[1], w[:, -1], w[:, -2])):
                s[n] = own - inner
                for k in (0, 3):
                    s[n, :, k] = np.maximum(s[n, :, k], -own[:, k])
        si[1:-1] *= self.phi[..., None]
        sj[1:-1] *= self.phi.T[..., None]
        return si, sj

    def residual(self, U):
        """``(dU/dt, sınır akıları)``; akılar kütle ve enerji, giriş ve çıkış."""
        g, geom, grid = self.gamma, self.geom, self.grid
        w = self.primitives(U)
        wi, wj, w_in, w_out = self._ghosts(w)
        si, sj = self._slopes(w, wi, wj)
        l, r = ec._edge_states(wi, si)
        if self.order == 2:
            l[0], r[-1] = w_in, w_out
        fi = ec._directional_flux(l, r, geom['n_hat_i'], geom['area_i'], g)
        at = self._band[0]
        if at[0].size:
            fi[at] = _hll_faces(l[at], r[at], geom['n_hat_i'][at],
                                geom['area_i'][at], g)
        l, r = (np.moveaxis(q, 0, 1) for q in ec._edge_states(wj, sj))
        fj = ec._directional_flux(l, r, geom['n_hat_j'], geom['area_j'], g)
        at = self._band[1]
        if at[0].size:
            fj[at] = _hll_faces(l[at], r[at], geom['n_hat_j'][at],
                                geom['area_j'][at], g)
        wall, n = l[:, -1], geom['wall_n_hat']
        mach_n = (wall[:, 1] * n[:, 0] + wall[:, 2] * n[:, 1]) / np.sqrt(
            g * wall[:, 3] / wall[:, 0])
        push = ec.wall_star_pressure_trrs(wall[:, 3], mach_n, g) \
            * geom['area_j'][:, -1]
        fj[:, -1] = 0.0
        fj[:, -1, 1], fj[:, -1, 2] = push * n[:, 0], push * n[:, 1]
        net = (fi[:-1] - fi[1:]) + (fj[:, :-1] - fj[:, 1:])
        net[..., 2] += w[..., 3] * 2.0 * math.pi * grid.area_planar
        return net / grid.volume[..., None], {
            'mass_flow_in_kg_s': float(fi[0, :, 0].sum()),
            'mass_flow_out_kg_s': float(fi[-1, :, 0].sum()),
            'energy_flux_in_W': float(fi[0, :, 3].sum()),
            'energy_flux_out_W': float(fi[-1, :, 3].sum())}

    def norm(self, rate):
        """Yoğunluk kalıntısının L2 normu; steady.py ile aynı biçim ve ölçek."""
        return float(np.sqrt(np.sum(rate[..., 0] ** 2 * self.grid.volume)
                             / self.volume_sum) / self.scale)

    def live_residual(self, U):
        """Canlı şemanın kalıntısı (seçim ve φ tam bu alandan)."""
        kept = self._pick, self.phi, self._band
        rate = self.freeze(U).residual(U)[0]
        self._pick, self.phi, self._band = kept
        return rate

    def jacobian(self, U, rate):
        """∂(dU/dt)/∂U, renkli ileri farkla (52 kalıntı çağrısı)."""
        from scipy.sparse import csc_matrix
        n = U.shape[0] * U.shape[1]
        base = rate.reshape(n, 4)
        row, col, val = [], [], []
        for mask, rows, cols in self._colours:
            for v in range(4):
                h = 1.0e-7 * self._unit[v]
                moved = U.copy()
                moved[mask, v] += h
                d = (self.residual(moved)[0].reshape(n, 4) - base)[rows] / h
                for q in range(4):
                    row.append(rows * 4 + q)
                    col.append(cols * 4 + v)
                    val.append(d[:, q])
        return csc_matrix((np.concatenate(val), (np.concatenate(row),
                                                 np.concatenate(col))),
                          shape=(4 * n, 4 * n))


# ---------------------------------------------------------------------------
# Başlangıç ve yürüyüş
# ---------------------------------------------------------------------------
def _stations(grid):
    """Kesit konumu ve duvar yarıçapı, düğüm istasyonlarında."""
    return (np.asarray(grid.Z, dtype=float)[:, -1],
            np.asarray(grid.R, dtype=float)[:, -1])


def shock_in_nozzle(grid, *, P0, T0, gamma, R, Pb):
    """1B çözüm (``solve_nozzle``) ve şokun nozul içinde olup olmadığı."""
    from hrma.flow.quasi1d import REGIME_NORMAL_SHOCK, solve_nozzle
    z, r = _stations(grid)
    one = solve_nozzle(z, math.pi * r ** 2, P0, T0, gamma, R, Pb)
    return one, one['regime'] == REGIME_NORMAL_SHOCK


def one_dimensional_field(grid, one, gamma, R):
    """1B profil, kesite düzgün yayılmış; hız duvar eğimini izler."""
    z, r = _stations(grid)
    zc = np.asarray(grid.z_centers, dtype=float)
    mach, p, t = (np.interp(zc, one['x_m'], one[k]) for k in (
        'mach', 'pressure_Pa', 'temperature_K'))
    speed = mach * np.sqrt(gamma * R * t)
    slope = (np.diff(r) / np.diff(z))[:, None] * np.asarray(
        grid.r_centers) / (0.5 * (r[1:] + r[:-1]))[:, None]
    uz = speed / np.sqrt(1.0 + slope ** 2)
    return ec.prim_to_cons_axisym(p / (R * t), uz, uz * slope, p, gamma)


def _march(scheme, U, calls, seconds):
    """C++ çekirdeğin zaman benzeri yürüyüşü (aynı şema); çekirdek yoksa U.

    Dönen: ``(U, kalıntı çağrısı, sağlam mı)``; bozulan alan (basınç oda
    basıncının üstünde) atılır, giren U geri verilir. CFL tavanı 100: şok hücreden hücreye yürürken kalıntı büyür; varsayılan
    ``residual_growth`` = 2 bu adımları geri çeviriyor ve koşu ``cfl_floor``la
    duruyordu (ÖLÇÜLDÜ, 25 Ara 2026, 60×12, hibrit ve sıvı, Pb/P₀ = 0,2-0,6).
    """
    from hrma.cfd_section_mach import native_march
    from hrma.cfd_validity import PRESSURE_RATIO_LIMIT
    options = dict(tol_residual=NEWTON_TOLERANCE, settle_tol=1.0e-7,
                   max_steps=calls, max_residual_calls=calls, cfl_start=1.0,
                   cfl_max=100.0, cfl_floor=1.0e-3, residual_growth=100.0,
                   stall_window=300, stall_ratio=0.999, max_backtracks=8,
                   plateau_min_samples=400, max_escalations=0,
                   startup_max_steps=0)
    s = scheme
    out = native_march(
        s.grid, U, P0=s.P0, T0=s.T0, gamma=s.gamma, R=s.R, Pb=s.Pb,
        boundary_order=s.order, options=options, time_budget_s=seconds)
    if out is None:
        return U, 0, True
    V = np.asarray(out['U'], dtype=float)
    used = int(out['residual_calls'])
    if s.physical(V) and float(np.max(s.primitives(V)[..., 3])) \
            <= PRESSURE_RATIO_LIMIT * s.P0:
        return V, used, True
    return U, used, False


def _newton(scheme, U, deadline, history, cfl=20.0):
    """Sözde zaman adımlı Newton; ``(U, kalıntı, yakınsadı mı)``."""
    from scipy.sparse import diags
    from scipy.sparse.linalg import splu
    rate, aux = scheme.freeze(U).residual(U)
    level = scheme.norm(rate)
    while True:
        if level > FREEZE_BELOW:
            rate, aux = scheme.freeze(U).residual(U)
            level = scheme.norm(rate)
        history.append((level, aux))
        if level < NEWTON_TOLERANCE:
            return U, level, True
        if len(history) >= MAX_NEWTON_STEPS \
                or time.perf_counter() > deadline:
            break
        dt = ec.local_dt_axisym(U, scheme.grid, scheme.gamma, 1.0)
        jac = scheme.jacobian(U, rate)
        accepted = False
        while not accepted and cfl > 0.05:
            lhs = diags(np.repeat(1.0 / (cfl * dt).ravel(), 4)) - jac
            step = splu(lhs.tocsc()).solve(rate.ravel()).reshape(U.shape)
            if np.all(np.isfinite(step)):
                a = min(1.0, 0.3 / max(float(np.max(np.abs(
                    step[..., 0] / U[..., 0]))), 1.0e-30))
                for _ in range(3):
                    if scheme.physical(U + a * step):
                        new, flux = scheme.residual(U + a * step)
                        size = scheme.norm(new)
                        accepted = size < (10.0 if cfl < 100.0 else 2.0) \
                            * level and a > 0.2
                        if accepted:
                            break
                    a *= 0.5
            if not accepted:
                cfl *= 0.3
        if not accepted:
            break
        if a == 1.0:
            cfl = min(1.0e12, cfl * (4.0 if size < 0.5 * level else 1.5))
        U, rate, level, aux = U + a * step, new, size, flux
    return U, level, False


# ---------------------------------------------------------------------------
# Ölçüler
# ---------------------------------------------------------------------------
def backflow_cells(u_z):
    """Eksenel hızı ters dönmüş hücre sayısı."""
    return int(np.sum(np.asarray(u_z, dtype=float) < 0.0))


def shock_position(grid, w, gamma):
    """Kesitin debi ağırlıklı Mach'ının boğazdan sonra 1'in altına indiği z [m];
    şok yoksa ``None``. Birden çoksa sonuncusu (şok, çıkışa en yakın geçiş)."""
    from hrma.cfd_section_mach import section_mach
    mach = section_mach(w[..., 0], w[..., 1], w[..., 2], w[..., 3],
                        grid.face_i, gamma)['mach_mass_weighted']
    z = np.asarray(grid.z_centers, dtype=float).mean(axis=1)
    start = int(np.argmin(_stations(grid)[1])) + 1
    for i in range(grid.ni - 2, start - 1, -1):
        if mach[i] > 1.0 >= mach[i + 1]:
            part = (mach[i] - 1.0) / (mach[i] - mach[i + 1])
            return float(z[i] + part * (z[i + 1] - z[i]))
    return None


# ---------------------------------------------------------------------------
# Çözüm
# ---------------------------------------------------------------------------
def _result(scheme, U, level, history, calls, converged, refreshes, seconds,
            backflow):
    """``solve_steady_axisym`` biçiminde sonuç: alan ve ondan türeyen her şey
    orada kurulur (adımı sıfır olan tek yineleme alanı değiştirmez); hüküm,
    kalıntı ve bütçe bu şemanın kendi ölçümüdür."""
    from hrma.cfd.steady import DEFAULT_TOL_RES, solve_steady_axisym
    s, tiny = scheme, 1.0e-300
    out = solve_steady_axisym(
        s.grid, P0=s.P0, T0=s.T0, gamma=s.gamma, R=s.R, Pb=s.Pb, max_iters=1,
        cfl_start=tiny, cfl_max=tiny, ramp_iters=1, initial_state=U,
        boundary_order=s.order)
    walls_ok = bool(out['wall_star_pressure'].get('kapi'))
    converged = bool(converged and walls_ok)
    aux = s.freeze(U).residual(U)[1]
    m_in, m_out = aux['mass_flow_in_kg_s'], aux['mass_flow_out_kg_s']
    e_in, e_out = aux['energy_flux_in_W'], aux['energy_flux_out_W']
    mass = abs(m_in - m_out) / max(abs(m_in), 1.0e-300)
    energy = abs(e_in - e_out) / max(abs(e_in), 1.0e-300)
    status = ('converged' if converged else 'shock_with_backflow' if backflow
              else 'not_converged')
    residuals = np.array([h[0] for h in history] + [level])
    flows = [[h[1][k] for h in history] + [aux[k]] for k in (
        'mass_flow_in_kg_s', 'mass_flow_out_kg_s')]
    span = [float((max(f[-2:]) - min(f[-2:])) / max(abs(f[-1]), 1.0e-300))
            for f in flows]
    exceeds = not level < DEFAULT_TOL_RES
    out.update(
        converged=converged, convergence_status=status,
        convergence_basis=(
            f'Nozul içi şok (hrma/cfd_shock.py): yürüyüş {calls} kalıntı '
            f'çağrısı, sonra Newton {len(history)} adım, {refreshes} '
            f'tazeleme. '
            f'Canlı şemanın yoğunluk kalıntısı {level:.3e}, hedef '
            f'{DEFAULT_TOL_RES:g} (ölçek ρ0·a0/L). '
            + (f'{backflow} hücrede geri akış var; sürtünmesiz çözüm bu '
               'bölgeyi belirlemez. ' if backflow else '')
            + ('Yakınsadı.' if converged else 'Hüküm yok.')),
        iterations=calls + len(history), runtime_s=seconds,
        residual_history=residuals,
        residual_history_last_is_returned_field=True,
        final_residual_of_returned_field=float(level),
        mass_flow_in_history=np.array(flows[0]),
        mass_flow_out_history=np.array(flows[1]),
        throat_mach_history=np.array([out['throat']['mach_section_avg']]),
        settle_bands={
            'window': 2, 'tol': DEFAULT_TOL_RES, 'mass_flow_in': span[0],
            'mass_flow_out': span[1], 'throat_mach': float('nan'),
            'refresh_phase_locked': out['settle_bands'][
                'refresh_phase_locked'],
            '_basis': 'Son Newton adımındaki bağıl değişim; hüküm canlı '
                      'şemanın kalıntısıyladır.'},
        residual_operator='scheme_live_minmod_hll_shock_band',
        scheme_residual_norm=float(level),
        scheme_residual_exceeds_tol=exceeds,
        scheme_residual_blocks_verdict=exceeds,
        mass_flow_in_kg_s=m_in, mass_flow_out_kg_s=m_out,
        mass_balance_rel=mass, scheme_mass_balance_rel=mass,
        energy_flux_in_W=e_in, energy_flux_out_W=e_out,
        energy_balance_rel=energy, scheme_energy_balance_rel=energy)
    out['slope_state'] = dict(
        out['slope_state'], published_operator=out['residual_operator'],
        walk_operator_is_scheme=True, scheme_residual_norm=float(level),
        scheme_mass_balance_rel=mass, scheme_energy_balance_rel=energy,
        verdict_outside_gate_scope=False, scheme_over_published_ratio=1.0,
        blocks_verdict=exceeds)
    out['time_integrator'] = 'frozen_choice_newton'
    out['time_integrator_basis'] = (
        'Sözde zaman adımlı Newton, renkli farkla kurulan seyrek Jacobian; '
        'başlangıç C++ çekirdeğin yürüyüşü (varsa) ya da 1B dik şok.')
    out['inputs'] = dict(out['inputs'], initial_state='one_dimensional_shock',
                         time_integrator=out['time_integrator'],
                         cfl_start=None, cfl_max=None)
    return out


class OneDimensionalRefused(ValueError):
    """1B hesap bu konturda kurulamadı (ör. iki boğaz): şokun içeride olup
    olmadığı bilinmiyor."""


def solve_shocked(grid, *, P0, T0, gamma, R, Pb,
                  time_budget_s=TIME_BUDGET_S):
    """Geri basıncın şoku nozulun içine çektiği 2B sürtünmesiz akış.

    Dönen: ``solve_steady_axisym`` sonucuyla aynı sözlük + ``internal_shock``;
    1B hesap bu geri basınçta nozul içinde dik şok vermiyorsa ``None``. 1B hesap
    bu konturda kurulamıyorsa ``OneDimensionalRefused`` (nedeniyle): "şok yok"
    ile karışmasın.
    Köke inmeyen koşuda ``converged`` False, neden ``convergence_status``tedir.
    """
    from hrma.cfd.steady import DEFAULT_TOL_RES
    started = time.perf_counter()
    try:
        one, inside = shock_in_nozzle(grid, P0=P0, T0=T0, gamma=gamma, R=R,
                                      Pb=Pb)
    except ValueError as exc:
        raise OneDimensionalRefused(str(exc)) from exc
    if not inside:
        return None
    deadline = started + float(time_budget_s)
    U = one_dimensional_field(grid, one, float(gamma), float(R))
    # Sınır mertebesi 1 önce: 2 ile soğuk başlayan yürüyüş sıvı örnekte başka
    # bir salınıma oturuyordu (ÖLÇÜLDÜ, Pb/P₀ = 0,4).
    calls, sound = 0, True
    for order in (1, 2):
        scheme = FrozenShockScheme(grid, P0=P0, T0=T0, gamma=gamma, R=R,
                                   Pb=Pb, boundary_order=order)
        if sound:
            U, n, sound = _march(
                scheme, U, MARCH_CALLS_PER_STATION * grid.ni,
                deadline - time.perf_counter())
            calls += n
    history, refreshes = [], 0
    level = scheme.norm(scheme.freeze(U).residual(U)[0])
    backflow = backflow_cells(scheme.primitives(U)[..., 1])
    ok = level < DEFAULT_TOL_RES
    # Yürüyüşü bozulan ya da geri akışla oturmayan alanı Newton da oturtmuyor
    # (ÖLÇÜLDÜ); kullanıcı bekletilmez.
    if not ok and sound and not backflow:
        U, _, ok = _newton(scheme, U, deadline, history)
        level = scheme.norm(scheme.live_residual(U))
        while ok and level >= DEFAULT_TOL_RES and refreshes < MAX_REFRESHES:
            refreshes += 1
            U, _, ok = _newton(scheme, U, deadline, history, cfl=1.0e3)
            level = scheme.norm(scheme.live_residual(U))
        ok = ok and level < DEFAULT_TOL_RES
        backflow = backflow_cells(scheme.primitives(U)[..., 1])
    out = _result(scheme, U, level, history, calls, ok and not backflow,
                  refreshes, time.perf_counter() - started, backflow)
    z, r = _stations(grid)
    throat, shock = float(z[int(np.argmin(r))]), one['shock']
    place = shock_position(grid, scheme.primitives(U), scheme.gamma) \
        if out['converged'] else None
    out['internal_shock'] = {
        'z_m': place,
        'z_1d_m': float(shock['x_m']),
        'mach_upstream_1d': float(shock['mach_upstream']),
        'difference_percent_of_divergent_length': (
            None if place is None else 100.0 * (place - shock['x_m'])
            / (float(z[-1]) - throat)),
        'backflow_cells': backflow,
        '_basis': ('z_m: mass-weighted section Mach falls below 1 after the '
                   'throat. z_1d_m: normal shock of the one-dimensional '
                   'solution (hrma.flow.quasi1d.solve_nozzle).'),
    }
    return out

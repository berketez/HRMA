# native/liquid/tools/verification.py — doğrulama koşuları (ölçütler KABUL.md)
"""Her ``case_*`` işlevi bir sözlük döndürür; ölçüt KABUL.md'dedir.

Kullanım: python verification.py <ad> [<ad> ...]   (adsız: hepsi)
"""

from __future__ import annotations

import json
import math
import sys
import time

import numpy as np

import native_path
import tank_geometry as tg

G0 = 9.80665
#: Su/hava, 20 °C (CRC Handbook).
WATER_AIR = {'rho_l': 998.2, 'rho_g': 1.204, 'mu_l': 1.002e-3, 'mu_g': 1.82e-5,
             'sigma': 0.0}
SIGMA_WATER = 0.0728

#: Martin & Moyce 1952, Tablo 1 (n² = 1, a = 2¼ in), ortalama sütunu:
#: cephe konumu Z = z/a, T = n t √(g/a). T, Z = 1,44'te normalleştirilmiştir.
MM_FRONT = ((1.44, 0.80), (1.67, 0.97), (1.89, 1.14), (2.11, 1.29), (2.33, 1.45),
            (2.56, 1.62), (2.78, 1.76), (3.00, 1.93), (3.22, 2.07), (3.44, 2.24),
            (3.67, 2.40), (3.89, 2.54), (4.11, 2.71), (4.33, 2.87), (4.56, 3.04),
            (4.78, 3.21), (4.89, 3.29), (5.00, 3.32), (6.00, 3.90), (7.00, 4.49),
            (8.00, 5.17), (9.00, 5.91), (10.0, 6.70))
#: Tablo 6 (n² = 1, a = 2¼ in), sütun tepesi H = η/a, τ = t √(g/a).
MM_TOP = ((0.89, 0.80), (0.78, 1.29), (0.67, 1.74), (0.56, 2.15), (0.44, 2.57),
          (0.33, 3.08), (0.22, 4.27), (0.11, 6.29))
#: Tablo 5 (dik dairesel silindir, a = 2¼ in; tablo başlığı OCR'de "2 in"),
#: ortalama: n² = 1.
MM_CYL = ((1.44, 0.80), (1.67, 1.01), (1.89, 1.17), (2.11, 1.34), (2.33, 1.53),
          (2.56, 1.70), (2.78, 1.88), (3.00, 2.04), (3.22, 2.23), (3.44, 2.40),
          (3.67, 2.59), (3.89, 2.77), (4.11, 2.97), (4.33, 3.17))

everything = lambda x, y, z: np.ones(np.broadcast(x, y, z).shape, dtype=bool)  # noqa: E731


#: Doymuş N₂O, 20 °C (CoolProp 6.8, Span–Wagner tipi hâl denklemi).
N2O_SAT = {'rho_l': 785.104, 'rho_g': 157.986, 'mu_l': 6.817e-5, 'mu_g': 1.5e-5,
           'sigma': 0.0}


def two_layer_omega(kappa, h_l, h_g, rho_l, rho_g, g=G0):
    """Kapalı tankta iki akışkanlı doğrusal çalkantı (Lamb, Hydrodynamics §231):
    ω² = g κ (ρ_l − ρ_g)/(ρ_l coth κh_l + ρ_g coth κh_g). ρ_g → 0'da tek fazlı
    g κ tanh κh_l."""
    return math.sqrt(g * kappa * (rho_l - rho_g)
                     / (rho_l / math.tanh(kappa * h_l) + rho_g / math.tanh(kappa * h_g)))


def zero_crossing_period(t, x):
    x = x - 0.5 * (x.max() + x.min())
    i = np.where(np.diff(np.sign(x)) != 0)[0]
    tz = t[i] - x[i] * (t[i + 1] - t[i]) / (x[i + 1] - x[i])
    return 2.0 * float(np.mean(np.diff(tz)))


def fitted_frequency(t, x, w0):
    """x ≈ e^{−δt}(a cos ωt + b sin ωt) + c; ω ve δ taramayla (en küçük kare)."""
    best = None
    lo, hi, dlo, dhi = 0.9 * w0, 1.1 * w0, 0.0, 0.05 * w0
    for _ in range(6):
        for w in np.linspace(lo, hi, 21):
            for d in np.linspace(dlo, dhi, 9):
                e = np.exp(-d * t)
                m = np.stack([e * np.cos(w * t), e * np.sin(w * t), np.ones_like(t)], 1)
                q, *_ = np.linalg.lstsq(m, x, rcond=None)
                r = float(((m @ q - x) ** 2).sum())
                if best is None or r < best[0]:
                    best = (r, w, d, math.hypot(q[0], q[1]))
        sw, sd = (hi - lo) / 20, (dhi - dlo) / 8
        lo, hi = best[1] - sw, best[1] + sw
        dlo, dhi = max(0.0, best[2] - sd), best[2] + sd
    return best[1], best[2], best[3]


def bookkeeping(s, h):
    v = h['liquid_volume']
    return {'steps': int(s.steps), 'volume_drift': float(np.abs(v - v[0]).max() / v[0]),
            'clip': float(s.clip_total / v[0]),
            'poisson_iterations_mean': float(h['poisson_iterations'].mean())}


def case_hydrostatic(native, nr=24):
    """K2: kubbeli eksenel tank, düz yüzey."""
    r, length, dome = 0.10605, 0.53025, 0.053025
    ny = int(round(length / (r / nr)))
    grid = tg.build(tg.domed_cylinder(r, length, dome), (r, length, 1.0),
                    (nr, ny, 1), geometry='axisymmetric')
    c0 = grid.fill_level(0.31 * length)
    s = tg.make_solver(native, grid, c0, WATER_AIR, [[0, 0, -G0, 0]],
                       {'dt_max': 2e-3})
    s.advance(1.0)
    h = s.history()
    weight = float(h['mass'][-1]) * G0
    return {'speed_max_over_sqrt_gR': float(h['speed_max'].max() / math.sqrt(G0 * r)),
            'force_over_weight': float(h['force_y'][-1] / -weight),
            'dropped_fraction': grid.dropped, **bookkeeping(s, h)}


def case_laplace(native, n=64):
    """K2b: durağan damla, D/dx = n/2; düzlemsel Δp = σ/R."""
    size, rad = 0.02, 0.005
    grid = tg.build(everything, (size, size, 1.0), (n, n, 1))
    dx = size / n
    q = (np.arange(16) + 0.5) / 16
    x = ((np.arange(n)[:, None] + q) * dx).ravel() - size / 2
    c0 = ((x[None] ** 2 + x[:, None] ** 2) < rad ** 2).reshape(n, 16, n, 16).mean((1, 3))[None]
    fluids = dict(WATER_AIR, sigma=SIGMA_WATER)
    s = tg.make_solver(native, grid, c0, fluids, [[0, 0, 0, 0]], {'dt_max': 1e-3})
    s.advance(0.05)
    c, p = s.c[0], s.p[0]
    dp = float(p[c > 0.999].mean() - p[c < 0.001].mean())
    h = s.history()
    return {'pressure_jump_error': dp / (SIGMA_WATER / rad) - 1.0,
            'capillary_number': float(h['speed_max'][-1] * fluids['mu_l'] / SIGMA_WATER),
            'curvature_fallback': int(s.curvature_fallback), **bookkeeping(s, h)}


def _front(c, dx):
    """Taban satırında sıvının bitişik uzandığı konum."""
    row = c[0, 0]
    i = int(np.argmax(row < 0.5)) if (row < 0.5).any() else len(row)
    if 0 < i < len(row):  # c = 0,5 geçişi, hücre merkezleri arasında
        return (i - 0.5 + (row[i - 1] - 0.5) / max(row[i - 1] - row[i], 1e-12)) * dx
    return i * dx


def case_dam_break(native, per_a=32, axisymmetric=False, length=6.0):
    """K3/K3b: baraj yıkılması, n² = 1, a = 2¼ in."""
    a = 2.25 * 0.0254
    dx = a / per_a
    nx, ny = int(length * per_a), int(1.5 * per_a)
    grid = tg.build(everything, (nx * dx, ny * dx, 1.0), (nx, ny, 1),
                    geometry='axisymmetric' if axisymmetric else 'cartesian')
    c0 = np.zeros((1, ny, nx))
    c0[:, :per_a, :per_a] = 1.0
    s = tg.make_solver(native, grid, c0, WATER_AIR, [[0, 0, -G0, 0]], {'dt_max': 1e-3})
    unit = math.sqrt(a / G0)
    ts, fr, top = [0.0], [1.0], [1.0]
    while ts[-1] < 3.6 and fr[-1] < length - 0.3:
        s.advance((ts[-1] + 0.02) * unit)
        ts.append(ts[-1] + 0.02)
        fr.append(_front(s.c, dx) / a)
        top.append(float(s.c[0, :, 0].sum() * dx / a))
    ts, fr, top = map(np.array, (ts, fr, top))
    table = MM_CYL if axisymmetric else MM_FRONT
    ref = np.interp(1.44, np.maximum.accumulate(fr), ts)
    rows = []
    for z, t_exp in table:
        if z <= 5.0 and z > 1.44 and z < fr.max():
            t_sim = float(np.interp(z, np.maximum.accumulate(fr), ts)) - ref + 0.80
            rows.append((z, t_exp, round(t_sim, 3), t_sim / t_exp - 1.0))
    out = {'front': rows, 'front_mean_abs': float(np.mean([abs(r[3]) for r in rows])),
           'front_max_abs': float(np.max([abs(r[3]) for r in rows])), 'time_z144': float(ref)}
    if not axisymmetric:
        tr = []
        for q, t_exp in MM_TOP:
            if 0.33 <= q <= 0.78 and top.min() < q:
                t_sim = float(np.interp(-q, -np.minimum.accumulate(top), ts))
                tr.append((q, t_exp, round(t_sim, 3), t_sim / t_exp - 1.0))
        out.update(top=tr, top_mean_abs=float(np.mean([abs(r[3]) for r in tr])))
    return {**out, **bookkeeping(s, s.history())}


def case_slosh_rectangle(native, nx=64, height=0.5, amp=0.005, n2o=False):
    """K4: dikdörtgen tank 1. mod; kuram ``two_layer_omega`` (su/havada tek
    fazlı g k tanh kh'dan farkı %0,1). n2o=True: doymuş N₂O çifti (yakınsama)."""
    fluids = N2O_SAT if n2o else WATER_AIR
    length = 1.0
    grid = tg.build(everything, (length, 1.0, 1.0), (nx, nx, 1))
    c0 = grid.fill_surface(lambda x, z: height + amp * np.cos(np.pi * x / length))
    s = tg.make_solver(native, grid, c0, fluids, [[0, 0, -G0, 0]], {'dt_max': 0.005})
    k = math.pi / length
    w = two_layer_omega(k, height, 1.0 - height, fluids['rho_l'], fluids['rho_g'])
    s.advance(6 * 2 * math.pi / w)
    h = s.history()
    wm, damp, _ = fitted_frequency(h['t'], h['cg_x'], w)
    return {'frequency_error': wm / w - 1.0, 'numerical_damping_ratio': damp / w,
            **bookkeeping(s, h)}


def case_slosh_axisymmetric(native, nr=48, amp=0.02):
    """K5: silindir eksenel simetrik mod, ξ = 3,8317 (J₁'in ilk sıfırı)."""
    r, hl = 0.10605, 0.15
    xi = 3.8317059702075125
    grid = tg.build(everything, (r, 0.25, 1.0), (nr, int(round(0.25 * nr / r)), 1),
                    geometry='axisymmetric')

    def j0(v):
        q = (np.arange(200) + 0.5) * math.pi / 200
        return np.cos(np.asarray(v)[..., None] * np.sin(q)).mean(-1)

    c0 = grid.fill_surface(lambda x, z: hl + amp * r * j0(xi * x / r))
    s = tg.make_solver(native, grid, c0, WATER_AIR, [[0, 0, -G0, 0]], {'dt_max': 0.002})
    w = math.sqrt(G0 * xi / r * math.tanh(xi * hl / r))
    n = 60
    probe = []
    for q in range(6 * n):
        s.advance((q + 1) * 2 * math.pi / w / n)
        probe.append(float(s.c[0, :, :3].sum(0).mean() * grid.spacing[1]))
    t = (np.arange(6 * n) + 1) * 2 * math.pi / w / n
    wm, damp, _ = fitted_frequency(t, np.array(probe), w)
    return {'frequency_error': wm / w - 1.0, 'numerical_damping_ratio': damp / w,
            'omega': wm, **bookkeeping(s, s.history())}


def case_slosh_cylinder(native, nr=12, periods=5, amp=0.03, n2o=False):
    """K6: dik silindir yanal mod (3B yarım tank); HRMA modülüyle kıyas testte.

    n2o=True (K6b, sonradan eklendi): doymuş N₂O sıvı/buhar çifti, ölçüt aynı
    (≤ %2), kuram ``two_layer_omega``.
    """
    fluids = N2O_SAT if n2o else WATER_AIR
    r, hl, top = 0.10605, 0.16, 0.24
    dx = r / nr
    grid = _cylinder_grid(r, top, dx)
    xi = 1.8411837813406593
    c0 = grid.fill_surface(lambda x, z: hl + amp * r * _j1((xi / r) * np.hypot(x - r, z))
                           / 0.5818652242815964 * (x - r) / np.maximum(np.hypot(x - r, z), 1e-12))
    s = tg.make_solver(native, grid, c0, fluids, [[0, 0, -G0, 0]], {'dt_max': 0.004})
    single = math.sqrt(G0 * xi / r * math.tanh(xi * hl / r))
    w = two_layer_omega(xi / r, hl, top - hl, fluids['rho_l'], fluids['rho_g'])
    s.advance(periods * 2 * math.pi / w)
    h = s.history()
    wm, damp, _ = fitted_frequency(h['t'], h['cg_x'], w)
    return {'cells_per_radius': nr, 'omega': wm, 'omega_analytic': w,
            'omega_single_phase': single, 'error_vs_single_phase': wm / single - 1.0,
            'frequency_error': wm / w - 1.0, 'numerical_damping_ratio': damp / w,
            'radius': r, 'fill_height': hl, **bookkeeping(s, h)}


def case_baffle(native, nr=16, periods=3, width_ratio=0.1875, depth_ratio=0.25,
                amp=0.10):
    """K11: halka perdeli dik silindir, h/R = 2,25; perdesiz koşunun sayısal
    sönümü çıkarılır. Miles (1958) kıyası tests/liquid_native'dedir."""
    r = 0.10605
    dx = r / nr
    hl, top = 2.25 * r, 3.25 * r
    xi = 1.8411837813406593
    w = two_layer_omega(xi / r, hl, top - hl, WATER_AIR['rho_l'], WATER_AIR['rho_g'])
    out = {}
    for key in ('bare', 'baffled'):
        grid = _cylinder_grid(r, top, dx)
        if key == 'baffled':
            nz, ny, nx = grid.shape
            jb = int(round((hl - depth_ratio * r) / dx))
            x, _, z = grid.centers
            rad = np.hypot(x[None, :] - r, z[:, None])
            ring = np.broadcast_to((rad > (1 - width_ratio) * r)[:, None, :],
                                   (nz, ny + 1, nx)).copy()
            ring[:, np.arange(ny + 1) != jb] = False
            tg.close_faces(grid, 1, ring)
            out['depth_ratio'] = (hl - jb * dx) / r
        c0 = grid.fill_surface(
            lambda x, z: hl + amp * r * _j1((xi / r) * np.hypot(x - r, z)) / 0.5818652242815964
            * (x - r) / np.maximum(np.hypot(x - r, z), 1e-12))
        s = tg.make_solver(native, grid, c0, WATER_AIR, [[0, 0, -G0, 0]], {'dt_max': 0.004})
        s.advance((periods + 0.25) * 2 * math.pi / w)
        h = s.history()
        x = h['cg_x'] - r
        half = math.pi / w
        peaks = [float(np.abs(x[np.abs(h['t'] - q * half) < 0.35 * half]).max())
                 for q in range(2 * periods + 1)]
        out[key + '_damping'] = math.log(peaks[0] / peaks[-1]) / (2 * math.pi * periods)
        out[key + '_drift'] = bookkeeping(s, h)['volume_drift']
    out.update(damping=out['baffled_damping'] - out['bare_damping'], periods=periods,
               width_ratio=width_ratio, amplitude_ratio=amp, fill_ratio=hl / r)
    return out


def case_force(native, nr=12):
    """K12: 3B silindirde yanal kuvvet, basınç integrali ⟷ M g_x − dP/dt."""
    r, hl, top = 0.10605, 0.16, 0.24
    grid = _cylinder_grid(r, top, r / nr)
    t = np.linspace(0, 1.5, 601)
    acc = np.stack([t, 0.5 * np.sin(11.0 * t), np.full_like(t, -G0), 0 * t], 1)
    s = tg.make_solver(native, grid, grid.fill_level(hl), WATER_AIR, acc, {'dt_max': 0.004})
    s.advance(1.5)
    h = s.history()
    f = h['mass'][1:] * h['g_x'][1:] - np.diff(h['momentum_x']) / h['dt'][1:]
    p = h['force_x'][1:]
    return {'rms_difference': float(np.sqrt(np.mean((f - p) ** 2) / np.mean(f ** 2))),
            'peak_pressure_N': float(np.abs(p).max()), 'peak_momentum_N': float(np.abs(f).max()),
            **bookkeeping(s, h)}


def _j1(v):
    q = (np.arange(64) + 0.5) * math.pi / 64
    v = np.asarray(v, dtype=float)
    return np.cos(q - v[..., None] * np.sin(q)).mean(-1)


def _cylinder_grid(r, height, dx, dome=0.0, ns=6):
    """x = 0..2r (eksen x = r), z = 0..r (simetri düzlemi z = 0)."""
    n = int(round(r / dx))
    inside = tg.domed_cylinder(r, height, dome)
    return tg.build(lambda x, y, z: inside(x - r, y, z), (2 * r, height, r),
                    (2 * n, int(round(height / dx)), n), ns=ns)


def duffing_amplitude(omega_ratio, drive, gamma=8.4e-3, eps=-59.2, c1=0.3183):
    """Bäuerlein & Avila 2021 denk. 4.9'un kararlı genliği (alt/plato kolu)."""
    f = c1 * drive * omega_ratio ** 2
    x = np.linspace(1e-6, 0.2, 400001)
    g = x * np.sqrt((omega_ratio ** 2 - 1.0 - 0.75 * eps * x ** 2) ** 2
                    + (2 * gamma * omega_ratio) ** 2) - f
    return float(x[np.argmax(g >= 0.0)])


def case_forced_slosh(native, omega_ratio=1.0, nx=80, t_end=60.0, drive=0.0064):
    """K7: yanal sinüs uyarı, w = 0,5 m, h = 0,4 m (Bäuerlein & Avila 2021)."""
    w, hl, top = 0.5, 0.4, 0.6
    grid = tg.build(everything, (w, top, 1.0), (nx, int(round(top * nx / w)), 1))
    k = math.pi / w
    w1 = math.sqrt(G0 * k * math.tanh(k * hl))
    om = omega_ratio * w1
    t = np.linspace(0.0, t_end, int(t_end * 200) + 1)
    ramp = 1.0  # ani başlangıç; sürekli hâl en küçük kareyle ayrılır
    # Tank yer değiştirmesi x_a cos ωt → tank çerçevesinde ivme +x_a ω² cos ωt.
    acc = np.stack([t, ramp * drive * w * om ** 2 * np.cos(om * t),
                    np.full_like(t, -G0), np.zeros_like(t)], 1)
    s = tg.make_solver(native, grid, grid.fill_level(hl), WATER_AIR, acc, {'dt_max': 0.005})
    s.advance(t_end)
    h = s.history()
    sel = h['t'] > 0.4 * t_end
    tt, x = h['t'][sel], h['cg_x'][sel] / w - 0.5
    m = np.stack([np.cos(om * tt), np.sin(om * tt), np.ones_like(tt)], 1)
    q, *_ = np.linalg.lstsq(m, x, rcond=None)
    amp = math.hypot(q[0], q[1])
    ref = duffing_amplitude(omega_ratio, drive)
    env = [float(np.ptp(x[(tt >= a) & (tt < a + 2 * math.pi / om)]) / 2)
           for a in np.arange(tt[0], tt[-1] - 2 * math.pi / om, 2 * math.pi / om)]
    return {'omega_ratio': omega_ratio, 'amplitude': amp, 'reference': ref,
            'error': amp / ref - 1.0, 'envelope_min': min(env), 'envelope_max': max(env),
            'envelope_mean': float(np.mean(env)), 'envelope_last': env[-1],
            **bookkeeping(s, h)}


def case_torricelli(native, slit_cells=8, ratio=10, h1=1.0, h2=0.4):
    """K8: ince levhada yarık (yarı genişlik b), serbest jet; W/b = ratio.

    Süre: Torricelli + Bernoulli, T = (W/(C_c b)) √(2/g) (√h₁ − √h₂)
    √(1 − (C_c b/W)²). C_c = π/(π+2): Kirchhoff serbest akım çizgisi, sonsuz
    levha (Lamb, Hydrodynamics §75; Milne-Thomson §11.51).
    """
    b = 0.01
    dx = b / slit_cells
    width = ratio * b
    nx = ratio * slit_cells
    below = 4 * slit_cells
    above = int(round((h1 + 0.25) * nx))
    ny = below + above
    grid = tg.build(everything, (width, ny * dx, 1.0), (nx, ny, 1))
    j = np.arange(ny + 1)[None, :, None] == below
    i = np.arange(nx)[None, None, :] >= slit_cells
    tg.close_faces(grid, 1, j & i)
    full = np.ones((1, 1, nx))
    grid.add_opening(1, 0, 'pressure', full, [0.0])
    grid.add_opening(1, 1, 'pressure', full, [0.0])
    yp = below * dx
    # Yüzey başta h₁'in %10 üstünde: jet h₁'e kadar kurulur.
    c0 = grid.fill_level(yp + 1.1 * h1 * width)
    c0[:, :below] = 0.0
    s = tg.make_solver(native, grid, c0, WATER_AIR, [[0, 0, -G0, 0]], {'dt_max': 1e-3})
    ts, hs = [0.0], [1.1 * h1]
    while hs[-1] > 0.98 * h2 and ts[-1] < 5.0:
        s.advance(ts[-1] + 0.005)
        ts.append(ts[-1] + 0.005)
        hs.append(float(s.c[0, below:].sum() / nx * dx / width))
    ts, hs = np.array(ts), np.array(hs)
    t12 = float(np.interp(-h2, -hs, ts) - np.interp(-h1, -hs, ts))
    cc = math.pi / (math.pi + 2.0)
    ref = (ratio / cc) * math.sqrt(2.0 * width / G0) * (math.sqrt(h1) - math.sqrt(h2)) \
        * math.sqrt(1.0 - (cc / ratio) ** 2)
    out = s.openings_out
    h = s.history()
    lost = h['liquid_volume'][0] - h['liquid_volume'][-1]
    return {'time': t12, 'reference': ref, 'error': t12 / ref - 1.0,
            'contraction_implied': cc * ref / t12,
            'mass_balance': float((out[0][0] + out[1][0] - lost) / h['liquid_volume'][0]),
            'steps': int(s.steps), 'clip': float(s.clip_total / h['liquid_volume'][0])}


def case_orifice(native, slit_cells=8, ratio=10, drop=1000.0):
    """K8b (K8 sonucu görüldükten SONRA eklendi): yerçekimsiz, basınçla sürülen
    yarık; Q = C_c b √(2Δp/ρ)/√(1 − (C_c b/W)²), C_c(b/W = 0,1) = 0,612
    (von Mises 1917; b/W → 0'da Kirchhoff π/(π+2) = 0,6110)."""
    b, dx = 0.01, 0.01 / slit_cells
    nx, below, above = ratio * slit_cells, 4 * slit_cells, ratio * slit_cells
    ny = below + above
    grid = tg.build(everything, (ratio * b, ny * dx, 1.0), (nx, ny, 1))
    j = np.arange(ny + 1)[None, :, None] == below
    tg.close_faces(grid, 1, j & (np.arange(nx)[None, None, :] >= slit_cells))
    full = np.ones((1, 1, nx))
    grid.add_opening(1, 0, 'pressure', full, [0.0])
    grid.add_opening(1, 1, 'pressure', full, [drop], c_in=1.0)
    c0 = grid.fill_level(ny * dx)
    c0[:, :below] = 0.0
    s = tg.make_solver(native, grid, c0, WATER_AIR, [[0, 0, 0, 0]], {'dt_max': 1e-3})
    s.advance(0.6)
    q0 = -s.openings_out[1][0]
    s.advance(0.9)
    q = (-s.openings_out[1][0] - q0) / 0.3
    v = math.sqrt(2 * drop / WATER_AIR['rho_l'])
    # Q = C b v / √(1 − (C/ratio)²) → C
    z = q / (b * v)
    cc = z / math.sqrt(1 + (z / ratio) ** 2)
    return {'contraction': cc, 'reference': 0.612, 'error': cc / 0.612 - 1.0,
            'steps': int(s.steps)}


def case_nozzle_drain(native, cells=8, h1=0.10, h2=0.04):
    """K8c (sonradan eklendi): ağzı yuvarlatılmış çıkış borulu eksenel tank,
    boru ucunda p = p_ortam; ayrılma yok, C_d = 1. Süre:
    T = ∫ dh √(1 − (A/A_t)²)/((A/A_t) √(2 g (h + L_b)))."""
    r, rd, lp, rc = 0.05, 0.008, 0.024, 0.016
    dx = rd / cells
    nr, ny = int(round(r / dx)), int(round((lp + h1 * 1.35) / dx))

    def inside(x, y, z):
        throat = rd + rc - np.sqrt(np.clip(rc ** 2 - np.clip(y - (lp - rc), 0, rc) ** 2,
                                           0.0, None))
        return (y > lp) | (x < throat)
    grid = tg.build(inside, (nr * dx, ny * dx, 1.0), (nr, ny, 1), geometry='axisymmetric')
    rr = (np.arange(nr) + 0.5) * dx
    grid.add_opening(1, 0, 'pressure', (rr < rd).astype(float)[None, None], [0.0])
    grid.add_opening(1, 1, 'pressure', np.ones((1, 1, nr)), [0.0])
    s = tg.make_solver(native, grid, grid.fill_level(lp + 1.12 * h1), WATER_AIR,
                       [[0, 0, -G0, 0]], {'dt_max': 1e-3})
    base = int(round(lp / dx))
    ts, hs = [0.0], [1.12 * h1]
    while hs[-1] > 0.98 * h2 and ts[-1] < 5.0:
        s.advance(ts[-1] + 0.005)
        ts.append(ts[-1] + 0.005)
        hs.append(float((s.c[0, base:] * rr).sum() / rr.sum() * dx))
    ts, hs = np.array(ts), np.array(hs)
    t12 = float(np.interp(-h2, -hs, ts) - np.interp(-h1, -hs, ts))
    m = (rd / (nr * dx)) ** 2
    ref = math.sqrt(2 / G0) * (math.sqrt(h1 + lp) - math.sqrt(h2 + lp)) \
        * math.sqrt(1 - m * m) / m
    return {'time': t12, 'reference': ref, 'error': t12 / ref - 1.0, 'steps': int(s.steps)}


def ingestion_run(native, grid, c0, fluids, accel, *, dt_max, t_end, wall_columns,
                  gas_limit=0.01, sample=0.005, floor_row=0):
    """Verilen debili boşalma; gaz emme anına kadar. Dönüş (solver, kayıt)."""
    s = tg.make_solver(native, grid, c0, fluids, accel, {'dt_max': dt_max})
    def dip():  # çıkış çevresindeki en alçak yüzey (halka çöküntü dahil)
        return float(s.c[0, floor_row:].sum(0).min() * grid.spacing[1])
    rec = {'t': [0.0], 'wall_level': [_level(s.c, wall_columns, grid)], 'dip': [dip()]}
    hit = None
    k = 0
    while s.t < t_end * (1 - 1e-12):
        k += 1
        s.advance(min(k * sample, t_end))
        h = s.history()
        rec['t'].append(s.t)
        rec['wall_level'].append(_level(s.c, wall_columns, grid))
        rec['dip'].append(dip())
        rate = h['liquid_out_rate'] + h['gas_out_rate']
        gf = np.where(rate > 0, h['gas_out_rate'] / np.where(rate > 0, rate, 1.0), 0.0)
        bad = np.where(gf > gas_limit)[0]
        if len(bad):
            hit = int(bad[0])
            break
    h = s.history()
    if hit is None:
        rec.update(ingestion_time=None)
    else:
        rec.update(ingestion_time=float(h['t'][hit]),
                   residual_volume=float(h['liquid_volume'][hit]),
                   critical_level=float(np.interp(h['t'][hit], rec['t'], rec['wall_level'])))
    return s, rec


def _level(c, cols, grid):
    """Seçilen sütunlardaki sıvı yüksekliği (sütun toplamı; katı kısım hariç)."""
    f = grid.theta[0][:, cols] > 0
    return float((c[0][:, cols] * f).sum(0).mean() * grid.spacing[1])


#: Girdapsız gaz emme: H_c = K [Q²/(g (1 − ρ_g/ρ_l))]^{1/5}. K TÜRETİLİR: tabanda
#: nokta kuyu v = Q/(2π z²), arayüzde Bernoulli ½ v² = g' (H − z); z⁴ (H − z)'nin
#: en büyüğü z = 4H/5'tedir → K = (5⁵/(4⁴·8π²))^{1/5} = 0,688. Bağıntı ve 0,69:
#: Lubin & Springer, J. Fluid Mech. 29 (1967) 385–390 (deneyle doğrulanmış). Özet
#: okundu, tam metne ulaşılamadı; katsayı yukarıdaki türetimle bağımsız denetlendi.
DIP_COEFFICIENT = (5.0 ** 5 / (4.0 ** 4 * 8.0 * math.pi ** 2)) ** 0.2


def critical_height(flow, reduced_gravity):
    return DIP_COEFFICIENT * (flow * flow / reduced_gravity) ** 0.2


def case_ingestion(native, drain_cells=6, h_over_d=2.0, tank_ratio=10.0, start=3.0,
                   gas_density=None):
    """K9: eksenel simetrik düz tabanlı tank, merkezî boru; girdapsız gaz emme
    (``critical_height``)."""
    d = 0.02
    rd = d / 2
    dx = rd / drain_cells
    fluids = dict(WATER_AIR)
    if gas_density:
        fluids['rho_g'] = gas_density
    red = G0 * (1 - fluids['rho_g'] / fluids['rho_l'])
    q = (h_over_d * d / DIP_COEFFICIENT) ** 2.5 * math.sqrt(red)
    hc = critical_height(q, red)
    nr = int(round(tank_ratio * drain_cells))
    pipe = 3 * drain_cells
    ny = pipe + int(round((start * hc + 1.5 * d) / dx))
    grid = tg.build(lambda x, y, z: (y > pipe * dx) | (x < rd),
                    (nr * dx, ny * dx, 1.0), (nr, ny, 1), geometry='axisymmetric')
    r = (np.arange(nr) + 0.5) * dx
    grid.add_opening(1, 0, 'flow', (r < rd).astype(float)[None, None], [q])
    grid.add_opening(1, 1, 'pressure', np.ones((1, 1, nr)), [0.0])
    c0 = grid.fill_level(pipe * dx + start * hc)
    s, rec = ingestion_run(native, grid, c0, fluids, [[0, 0, -G0, 0]], dt_max=1e-3,
                           t_end=1.2 * math.pi * (nr * dx) ** 2 * start * hc / q,
                           wall_columns=slice(int(0.85 * nr), int(0.95 * nr)),
                           floor_row=pipe)
    crit = rec.get('critical_level')
    # Bilgi (ölçüt değil): kuramın kritik anı yüzey çöküntüsünün 4H/5'e indiği
    # andır; gaz çıkışa sonra ulaşır ve bu arada düzey düşmeye devam eder.
    lev, dip = np.array(rec['wall_level']), np.array(rec['dip'])
    i = int(np.argmax(dip <= 0.8 * lev))
    onset = float(lev[i]) if (dip <= 0.8 * lev).any() else None
    return {'onset_level': onset, 'onset_error': onset / hc - 1.0 if onset else None,
            'flow_m3_s': q, 'froude': q / math.sqrt(red * d ** 5), 'reference': hc,
            'critical_level': crit, 'error': crit / hc - 1.0 if crit else None,
            'ingestion_time': rec['ingestion_time'], 'steps': int(s.steps),
            'residual_volume': rec.get('residual_volume')}


CASES = {k[5:]: v for k, v in list(globals().items()) if k.startswith('case_')}


def main(argv):
    native = native_path.load()
    for item in argv or CASES:
        name, _, args = item.partition(':')
        kw = {k: json.loads(v) for k, v in (a.split('=') for a in args.split(',') if a)}
        t0 = time.time()
        out = CASES[name](native, **kw)
        print(json.dumps({'case': item, **out, 'wall_s': round(time.time() - t0, 1)},
                         ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])

# -*- coding: utf-8 -*-
"""3B serbest jet: dilim ağı, zaman doğru Euler koşusu, eksen ölçüleri, prob.

Ürüne bağlı DEĞİL (bağlama ayrı). Çekirdek: ``hrma_cfd_native.e3.Euler3D``.

İki ağ:

* :func:`jet_sector_mesh` — nozul + dudak + ortamın 2π/N'lik gerçek 3B dilimi
  (eksende uçurtma çekirdek, tekil çizgi yok; dönük periyodik yüzler). Tam
  çevre için ``plume_mesh.plume_mesh`` kullanılır.
* :func:`wedge_mesh` — düzlem (x, r) ağının ±Δθ/2 döndürülmüş iki hücresi
  (simetri yüzleri). Eksenel simetriktir; PROB sınamasında kullanılır, çünkü
  iç sınır (prob gövdesi) kaygan duvar olabilir.

Koşu zaman doğrudur (tek Δt): Euler jetinin karışım tabakası Kelvin–Helmholtz
kararsızdır, yerel Δt ile durağan hâle inmez (PLUM_KABUL §5). Yayımlanan alan
zaman ortalamasıdır ve ortalama penceresi sonuçla birlikte yazılır.

Norum–Seiner (NASA TM-84521) verisinde ``x`` nozul çıkışından PROB UCUNA
uzaklıktır (s. 2); ölçüm deliği uçtan 4,890 mm geridedir (Şekil 2, rapor
s. 193). :func:`port_position` bu kaymayı ekler.
"""

from __future__ import annotations

import math
import time

import numpy as np

from .mesh3d import MeshError, assemble, make_block, rotate_x, validate
from .nozzle_mesh import (GROWTH_AXIAL, GROWTH_TARGET, CORE_FRACTION,
                          _half_cells, _stack, axial_stations, disc_blocks,
                          disc_radii, disc_section, disc_spacing, graded,
                          graded_count, resolve_sizes, sector_wedges,
                          segment_nodes, weld)
from .plume_mesh import FarPlan, outer_radii, relaxed_x

SCHEMA = 'hrma-plume3d/1'
#: Prandtl–Pack: L = (π/j₀₁) D_j √(M_j² − 1); j₀₁ = 2,40483 (J₀'ın ilk kökü).
#: Türetim PLUM_KABUL §3 (K3); Pack 1950'nin metni okunmadı.
PRANDTL_PACK = math.pi / 2.404825557695773
#: NASA TM-84521 Şekil 2 (rapor s. 193), mm ve derece.
PROBE = {'port_mm': 4.890, 'cone1_mm': 1.461, 'cone1_deg': 20.0,
         'cone2_end_mm': 8.019, 'cone2_deg': 2.0, 'diameter_mm': 1.524,
         'mach_valid_low': 1.45}


class PlumeError(ValueError):
    """Girdi ya da koşu reddi; ``code`` makine adı."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


# --- gaz ve boyutsuz büyüklükler ----------------------------------------------

def pressure_ratio(mach, gamma):
    """p0/p, izantropik."""
    return (1.0 + 0.5 * (gamma - 1.0) * mach * mach) ** (gamma / (gamma - 1.0))


def area_over_throat(mach, gamma):
    g = gamma
    return (2.0 / (g + 1.0) * (1.0 + 0.5 * (g - 1.0) * mach * mach)) ** (
        0.5 * (g + 1.0) / (g - 1.0)) / mach


def fully_expanded(npr, mach_exit, gamma):
    """(M_j, D_j/D_e): p_a'ya tam genleşmiş jet."""
    if not npr > 1.0:
        raise PlumeError('bad_pressure_ratio', f'p0/p_a = {npr!r} > 1 olmalı')
    mj = math.sqrt(2.0 / (gamma - 1.0)
                   * (npr ** ((gamma - 1.0) / gamma) - 1.0))
    if mj < 1.0:
        raise PlumeError('subsonic_jet', f'M_j = {mj:.3f} < 1; şok hücresi yok')
    dj = math.sqrt(area_over_throat(mj, gamma)
                   / area_over_throat(max(mach_exit, 1.0), gamma))
    return mj, dj


def port_position(x_tip_over_d, diameter_mm):
    """Prob ucu konumu → ölçüm deliği konumu (x/d)."""
    return np.asarray(x_tip_over_d, float) + PROBE['port_mm'] / diameter_mm


# --- ağ -----------------------------------------------------------------------

def sonic_contour(r_exit, points=181):
    """Çıkışta eğimi sıfır yakınsak nozul: PLUM_KABUL K1/K2'nin 2B konturu.

    Norum–Seiner'in "contoured" yakınsak nozulunun koordinatı raporda yok
    (yalnız çıkışa paralel akış tasarımı, Hopkins–Hill); bu biçim bir seçimdir.
    """
    x = np.linspace(0.0, 1.5 * r_exit, points)
    r = r_exit * (1.0 + 0.25 * (1.0 + np.cos(np.pi * x / x[-1])))
    r[-1] = r_exit
    return np.stack([x, r], axis=1)


def _exit_pipe(r_exit, h, cells=4):
    x = h * np.arange(cells + 1)
    return x, np.full(cells + 1, float(r_exit))


def jet_sector_mesh(contour=None, *, exit_radius=None, sector=6, n_core=12,
                    jet_length=5.0, far_radius=5.0, upstream=1.0,
                    lip_thickness=None, growth=GROWTH_TARGET,
                    growth_axial=GROWTH_AXIAL, core_fraction=CORE_FRACTION,
                    h_jet=None, check=True):
    """Nozul + jet + ortam, 2π/``sector`` periyodik dilim.

    ``contour`` None: paralel ses üstü çıkış (``exit_radius`` yarıçaplı kısa
    boru; giriş yaması ``farfield``, durum :func:`set_conditions` ile verilir).
    ``n_core``: dilimin çevresindeki hücre sayısı (çift). Boylar D_e cinsinden.
    Hücreler enine boyla eş boyutludur: ``h`` = çıkış yarıçapı üzerinde
    (2π/sector)/n_core.
    """
    wedges, angle = sector_wedges(sector)
    if wedges != 1:
        raise PlumeError('bad_sector', f'2π/{sector}: tek uçurtmalı dilim için '
                         'sector ≥ 3 olmalı')
    n = _half_cells(n_core)
    sec = disc_section(n, core_fraction, angle)
    if contour is None:
        if exit_radius is None:
            raise PlumeError('missing_input', 'contour ya da exit_radius gerekli')
        re_ = float(exit_radius)
        h_e = angle * re_ / n_core
        x, rw = _exit_pipe(re_, h_e)
        inlet = ('inlet', 'farfield')
    else:
        contour = np.asarray(contour, float)
        q = n_core * (0.5 * math.pi) / angle        # çeyrekteki eş sayı
        sizes = resolve_sizes(contour, q)
        if int(np.argmin(contour[:, 1])) == len(contour) - 1:
            # Boğaz çıkışta (yakınsak nozul): ıraksak parça yok, eşit aralık.
            span = float(contour[-1, 0] - contour[0, 0])
            x = np.linspace(contour[0, 0], contour[-1, 0],
                            int(math.ceil(span / sizes['h_exit'])) + 1)
            rw = np.interp(x, contour[:, 0], contour[:, 1])
        else:
            x, rw, _ = axial_stations(contour, growth=growth_axial, **sizes)
        re_, h_e = float(rw[-1]), float(x[-1] - x[-2])
        inlet = ('inlet', 'inlet_total')
    de = 2.0 * re_
    d = re_ * float(np.mean(sec['gap']))
    t = d * 2.0 if lip_thickness is None else float(lip_thickness)
    length, far = jet_length * de, far_radius * de
    if not (length > 0 and far > 1.5 * (re_ + t) and upstream > 0):
        raise PlumeError('bad_size', 'jet boyu, uzak sınır ya da yan boy geçersiz')
    cap = max(h_jet or h_e, h_e)
    down = segment_nodes(length, h_e, cap, growth_axial, cap)
    x_e = float(x[-1])
    x_down = x_e + down
    up_cap = 3.0 * cap
    x_up = (x_e - segment_nodes(upstream * de, h_e, up_cap, growth, up_cap))[::-1]
    x_up[-1] = x_e
    xs = np.concatenate([x, x_down[1:]])
    rs = np.concatenate([rw, np.full(len(x_down) - 1, re_)])
    nr, d0 = disc_spacing(sec, rs, None, None, growth)
    radii, _ = disc_radii(sec, rs, d0, nr)
    ie = len(x)
    blocks = disc_blocks('nozzle', x, rw, sec, radii[:ie], wedges=1)
    blocks += disc_blocks('jet', x_down, rs[ie - 1:], sec, radii[ie - 1:],
                          wedges=1)
    plan = FarPlan(x_up, x_down, re_ + t, far, angle * far / n_core)
    ring, n_lip = outer_radii(rs[ie - 1:], np.full(len(x_down), t), far,
                              d0[ie - 1:], None, growth, plan)
    x_ring = relaxed_x(x_down, ring, ring[:, n_lip], far, plan.down)
    r_up = np.broadcast_to(ring[0, n_lip:], (len(x_up), ring.shape[1] - n_lip))
    x_side = relaxed_x(x_up, r_up, r_up[:, 0], far, plan.up)
    b = np.arange(n + 1)
    deg = math.degrees(angle)
    halves = (('a', b, 1.0, 0.0), ('b', b[::-1], -1.0, deg))
    for tail, k, s, ph in halves:
        cos, sin = sec['cos'][k], s * sec['sin'][k]
        for name, xx, rr in (('outer', x_ring, ring), ('side', x_side, r_up)):
            r3 = rr[:, :, None]
            nodes = _stack(xx[:, :, None], r3 * cos, r3 * sin)
            if ph:
                nodes = rotate_x(nodes, ph)
            blocks.append(make_block(f'{name}_{tail}0', np.ascontiguousarray(nodes)))
    weld(blocks)
    tags = {}
    for block in blocks:
        name = block['name']
        kind = name.split('_')[0]
        if kind == 'nozzle':
            tags[(name, 'i-')] = inlet
            if 'core' not in name:
                tags[(name, 'j+')] = ('nozzle_wall', 'slip_wall')
        elif kind == 'jet':
            tags[(name, 'i+')] = ('outlet', 'outlet_pressure')
        elif kind == 'outer':
            tags[(name, 'i-')] = ('lip', 'slip_wall')
            tags[(name, 'i+')] = ('outlet', 'outlet_pressure')
            tags[(name, 'j+')] = ('farfield', 'farfield')
        else:
            tags[(name, 'i-')] = ('upstream', 'farfield')
            tags[(name, 'j-')] = ('outer_wall', 'slip_wall')
            tags[(name, 'j+')] = ('farfield', 'farfield')
    mesh = assemble(blocks, tags, rotation_deg=360.0 / sector, meta={
        'topology': 'kite-OH-sector+lip+ambient', 'sector': int(sector),
        'n_core': int(n_core), 'n_radial': int(nr), 'n_lip': int(n_lip),
        'cells_per_radius': n + int(nr), 'exit_diameter_m': de,
        'x_exit_m': x_e, 'jet_length_m': length, 'far_radius_m': far,
        'lip_thickness_m': float(t),
        'lip_thickness_basis': ('iki duvar hücresi (ağ seçimi)'
                                if lip_thickness is None else 'verildi'),
        'axial_cell_m': float(h_e)})
    if check:
        mesh['meta']['validation'] = validate(mesh)
    return mesh


def wedge_mesh(planes, tags, *, angle_deg=2.0, meta=None):
    """Düzlem ağlardan iki hücrelik eksenel simetrik dilim.

    (Çekirdek yansımalı yüze dik yönde en az iki hücre ister.)

    planes: {ad: (X, R)} — her biri (ni+1, nj+1). ``tags``: ``assemble`` gibi
    {(ad, yüz): (yama adı, tür)}; k yüzleri burada ``symmetry`` olur. r = 0'a
    çöken j− yüzü ``symmetry`` etiketlenmelidir (çekirdeğin koşulu).
    """
    half = math.radians(0.5 * angle_deg)
    c, s = math.cos(half), math.sin(half)
    tags = dict(tags)

    def solid(X, R):
        nodes = np.empty(X.shape + (3, 3))
        for k, (cy, cz) in enumerate(((c, -s), (1.0, 0.0), (c, s))):
            nodes[..., k, 0], nodes[..., k, 1] = X, R * cy
            nodes[..., k, 2] = R * cz
        return nodes

    # Eksene çöken iki yüz hücresi aynı doğrudur; düğümden arayüz arayan
    # `assemble` onları birbirine bağlardı. Bağlantı eksenden kaydırılmış
    # kopyada bulunur, sonra gerçek düğümler konur (topoloji aynı).
    lift = max(float(np.max(R)) for _, R in planes.values())
    blocks = [make_block(n, solid(X, R + lift)) for n, (X, R) in planes.items()]
    for name in planes:
        tags[(name, 'k-')] = tags[(name, 'k+')] = ('meridian', 'symmetry')
    mesh = assemble(blocks, tags, meta=dict(
        meta or {}, topology='wedge', wedge_deg=float(angle_deg)))
    for block, (X, R) in zip(mesh['blocks'], planes.values()):
        block['nodes'] = np.ascontiguousarray(solid(X, R))
    return mesh


def set_conditions(mesh, *, gamma, R, p_ambient, T_ambient, p0=None, T0=None,
                   exit_state=None):
    """Yama parametreleri. ``exit_state``: (M, p, T) — paralel ses üstü giriş."""
    for patch in mesh['patches']:
        kind = patch['kind']
        if patch['name'] == 'inlet':
            if kind == 'inlet_total':
                patch['params'] = {'p0': float(p0), 'T0': float(T0)}
            else:
                m, p, T = exit_state
                if not m > 1.0:
                    raise PlumeError('subsonic_inlet', 'paralel çıkış girişi '
                                     'ses üstü olmalı')
                patch['params'] = {'p': float(p), 'T': float(T), 'u': [
                    float(m * math.sqrt(gamma * R * T)), 0.0, 0.0]}
        elif kind == 'farfield':
            patch['params'] = {'p': float(p_ambient), 'T': float(T_ambient),
                               'u': [0.0, 0.0, 0.0]}
        elif kind == 'outlet_pressure':
            patch['params'] = {'p': float(p_ambient), 'T': float(T_ambient)}
    return mesh


# --- durum ----------------------------------------------------------------------

def conserved(rho, u, v, w, p, gamma):
    return np.ascontiguousarray(np.stack([
        rho, rho * u, rho * v, rho * w,
        p / (gamma - 1.0) + 0.5 * rho * (u * u + v * v + w * w)]))


def primitive(U, gamma):
    """(5, …): ρ, u, v, w, p."""
    q = np.empty_like(U)
    q[0] = U[0]
    q[1:4] = U[1:4] / U[0]
    q[4] = (gamma - 1.0) * (U[4] - 0.5 * U[0] * (q[1:4] ** 2).sum(0))
    return q


def cell_centres(nodes):
    a = nodes
    for ax in range(3):
        lo = [slice(None)] * 4
        hi = [slice(None)] * 4
        lo[ax], hi[ax] = slice(None, -1), slice(1, None)
        a = 0.5 * (a[tuple(lo)] + a[tuple(hi)])
    return a


def initial_state(mesh, *, gamma, R, p_ambient, T_ambient, inside):
    """Dışarıda durgun ortam; nozul bloklarında ``inside(x, r)`` → ρ,u,v_r,p."""
    out = []
    for block in mesh['blocks']:
        c = cell_centres(block['nodes'])
        r = np.hypot(c[..., 1], c[..., 2])
        one = np.ones(r.shape)
        if block['name'].startswith('nozzle'):
            rho, u, vr, p = (np.broadcast_to(q, r.shape)
                             for q in inside(c[..., 0], r))
            rr = np.maximum(r, 1e-30)
            out.append(conserved(rho, u, vr * c[..., 1] / rr,
                                 vr * c[..., 2] / rr, p, gamma))
        else:
            out.append(conserved(p_ambient / (R * T_ambient) * one, 0 * one,
                                 0 * one, 0 * one, p_ambient * one, gamma))
    return out


def march(native, mesh, U, *, gamma, R, t_end, average_from, cfl=0.7,
          sample=10, first_order_steps=200, ramp_steps=400, time_budget_s=0.0,
          progress=None, solver_options=None, on_sample=None):
    """Zaman doğru ilerleme + zaman ağırlıklı ortalama (ilkel değişkenler).

    Süre bütçesi dolarsa ``reason = 'time_budget'`` döner ve ortalama eksik
    işaretlenir; eksik ortalama yayımlanmaz.
    """
    opts = dict(solver_options or {})
    opts.setdefault('limiter', 'minmod')
    first = native.e3.Euler3D(mesh, gamma=gamma, R=R,
                              **{**opts, 'limiter': 'first_order'})
    core = native.e3.Euler3D(mesh, gamma=gamma, R=R, **opts)
    start = time.perf_counter()
    t, steps, weight, told = 0.0, 0, 0.0, start
    mean = [np.zeros_like(u) for u in U]
    halves = [0.0, [np.zeros_like(u) for u in U]]
    mid = 0.5 * (average_from + t_end)
    reason = 't_end'
    while t < t_end * (1.0 - 1e-12):
        s = first if steps < first_order_steps else core
        c = min(cfl, 0.2 + (cfl - 0.2) * steps / max(ramp_steps, 1))
        r = s.advance(U, sample, cfl=c, global_dt=True, t_end=t_end - t)
        U = r['U']
        dt, done = r['time'], r['steps']
        if done == 0 or not dt > 0.0:
            raise PlumeError('stalled', f'adım atılamadı: {r["reason"]}')
        t, steps = t + dt, steps + done
        if t > average_from:
            for m, h, u in zip(mean, halves[1], U):
                q = primitive(u, gamma)
                m += dt * q
                if t > mid:
                    h += dt * q
            weight += dt
            if t > mid:
                halves[0] += dt
        if on_sample is not None:
            on_sample(t, U)
        now = time.perf_counter()
        if progress is not None and now - told > 15.0:
            told = now
            progress(t / t_end, steps, now - start)
        if time_budget_s and now - start > time_budget_s:
            reason = 'time_budget'
            break
    core.residual(U)
    flux = core.patch_fluxes()
    inflow = -sum(v['mass'] for k, v in flux.items() if k.startswith('inlet'))
    return {'U': U, 'reason': reason, 'time_s': t, 'steps': steps,
            'mean': [m / weight for m in mean] if weight else None,
            'second_half_mean': ([m / halves[0] for m in halves[1]]
                                 if halves[0] else None),
            'mean_weight_s': weight, 'runtime_s': time.perf_counter() - start,
            'mass_in_kg_s': inflow, 'patch_flux': flux}


# --- ölçüler --------------------------------------------------------------------

def axis_line(mesh, prims, gamma):
    """Eksene değen hücrelerin satırı: x/D_e (çıkıştan), p, Mach.

    Hücre merkezi eksende değildir (r ≈ hücrenin yarısı); basınç eksende
    ikinci mertebeden düzdür, hata O(h²).
    """
    de, x_e = mesh['meta']['exit_diameter_m'], mesh['meta']['x_exit_m']
    xs, ps, ms = [], [], []
    for block, q in zip(mesh['blocks'], prims):
        name = block['name']
        if name in ('nozzle_core0', 'jet_core0'):
            pick = (slice(None), 0, 0)
        elif name in ('nozzle_core', 'jet_core'):
            n = q.shape[2] // 2
            pick = (slice(None), n, n)
        else:
            continue
        c = cell_centres(block['nodes'])[pick]
        w = q[(slice(None),) + pick]
        xs.append((c[:, 0] - x_e) / de)
        ps.append(w[4])
        ms.append(np.sqrt((w[1:4] ** 2).sum(0) / (gamma * w[4] / w[0])))
    if not xs:
        raise PlumeError('no_axis', 'ağda eksene değen çekirdek blok yok')
    x, p, m = (np.concatenate(a) for a in (xs, ps, ms))
    order = np.argsort(x)
    return x[order], p[order], m[order]


def extrema(x, y, *, prominence, x_min=0.0, x_max=math.inf):
    """(dipler, tepeler): her biri [(x, y), …], parabolik ara değerle.

    ``prominence``: iki komşu uç arasındaki en küçük fark. Daha küçük
    dalgalar uç sayılmaz; kural iki yönde de aynıdır.
    """
    x, y = np.asarray(x, float), np.asarray(y, float)
    out, side = {1: [], -1: []}, 0
    lo = hi = 0

    def refine(k):
        if 0 < k < len(x) - 1:
            a, b, c = np.polyfit(x[k - 1:k + 2] - x[k], y[k - 1:k + 2], 2)
            if a != 0.0:
                d = -b / (2.0 * a)
                if abs(d) <= max(x[k + 1] - x[k], x[k] - x[k - 1]):
                    return float(x[k] + d), float(c + b * d + a * d * d)
        return float(x[k]), float(y[k])

    for k in range(1, len(x)):
        if y[k] > y[hi]:
            hi = k
        if y[k] < y[lo]:
            lo = k
        if side >= 0 and y[hi] - y[k] > prominence:
            if side > 0 or hi > 0:
                out[1].append(refine(hi))
            side, lo = -1, k
        elif side <= 0 and y[k] - y[lo] > prominence:
            if side < 0 or lo > 0:
                out[-1].append(refine(lo))
            side, hi = 1, k
    keep = (lambda rows: [q for q in rows if x_min < q[0] < x_max])
    return keep(out[-1]), keep(out[1])


def mach_disk(x, mach):
    """Eksende ses üstünden M < 1'e ilk iniş (x/D_e) ya da None."""
    above = np.flatnonzero((mach > 1.05) & (x > 0.0))
    if above.size == 0:
        return None
    for k in range(above[0] + 1, len(x)):
        if mach[k - 1] >= 1.0 > mach[k]:
            f = (mach[k - 1] - 1.0) / (mach[k - 1] - mach[k])
            return float(x[k - 1] + f * (x[k] - x[k - 1]))
    return None


def shock_cells(mesh, prims, *, gamma, p_ambient, prominence=0.05):
    """Eksen basıncının dipleri, tepeleri ve hücre boyları (D_e, p_a)."""
    x, p, m = axis_line(mesh, prims, gamma)
    end = mesh['meta']['jet_length_m'] / mesh['meta']['exit_diameter_m'] - 0.4
    dips, peaks = extrema(x, p / p_ambient, prominence=prominence, x_max=end)
    return {'dips': [[round(a, 4), round(b, 4)] for a, b in dips],
            'peaks': [[round(a, 4), round(b, 4)] for a, b in peaks],
            'cells_dip': [round(b[0] - a[0], 4) for a, b in zip(dips, dips[1:])],
            'cells_peak': [round(b[0] - a[0], 4)
                           for a, b in zip(peaks, peaks[1:])],
            'mach_disk': mach_disk(x, m), 'mach_max': round(float(m.max()), 4)}


# --- statik basınç probu ----------------------------------------------------------

def probe_radius(s, probe=PROBE):
    """Prob gövdesinin yarıçapı [m]; ``s`` uçtan aşağı akışa uzaklık [m]."""
    s = np.asarray(s, float)
    l1, l2 = probe['cone1_mm'] * 1e-3, probe['cone2_end_mm'] * 1e-3
    t1 = math.tan(math.radians(probe['cone1_deg']))
    t2 = math.tan(math.radians(probe['cone2_deg']))
    body = l1 * t1 + (np.clip(s, l1, l2) - l1) * t2
    return np.where(s <= 0.0, 0.0, np.where(s < l1, s * t1, body))


def _stations(points, sizes, growth):
    """Verilen noktalardan geçen, boyları ``sizes`` olan istasyonlar."""
    out = [np.array([points[0]])]
    for a, b, h0, h1 in zip(points, points[1:], sizes, sizes[1:]):
        cap = max(h0, h1, (b - a) * (growth - 1.0) * 0.5)
        cap = min(cap, 1.2e-3)
        out.append(a + segment_nodes(b - a, h0, h1, growth, max(cap, h0, h1))[1:])
        out[-1][-1] = b
    return np.concatenate(out)


def probe_mesh(contour, tip_x, *, jet_length=1.6, far_radius=2.0, probe=PROBE,
               h_tip=1.2e-4, h_wall=8.0e-5, h_far=1.0e-3, growth=1.15,
               with_probe=True, upstream=0.5):
    """Yakınsak nozul + jet + eksendeki prob: eksenel simetrik dilim ağı.

    ``tip_x``: prob ucunun çıkıştan uzaklığı [m] (eksi: nozulun içinde).
    Uçtan önce iç sınır eksendir (r = 0, simetri), sonra prob gövdesi (kaygan
    duvar). ``with_probe`` False: AYNI istasyonlar, prob yok (denetim koşusu).
    """
    contour = np.asarray(contour, float)
    x0, x_e = contour[0, 0], contour[-1, 0]
    re_ = float(contour[-1, 1])
    de = 2.0 * re_
    tip = x_e + float(tip_x)
    if not x0 + 2e-3 < tip < x_e + (jet_length - 0.5) * de:
        raise PlumeError('bad_tip', 'prob ucu alanın dışında')
    end = x_e + jet_length * de
    marks = {x0: h_far, x_e: 3.0e-4, tip: h_tip, end: h_far}
    tail = tip + probe['cone2_end_mm'] * 1e-3
    if abs(tail - x_e) > 1e-3:             # çıkış düzlemine çok yakınsa atlanır
        marks[tail] = 2.0 * h_tip
    if abs(tip - x_e) < 2e-4:
        raise PlumeError('bad_tip', 'uç çıkış düzlemine 0,2 mm\'den yakın')
    pts = sorted(marks)
    x = _stations(pts, [marks[p] for p in pts], growth)
    ie, it = (int(np.argmin(np.abs(x - q))) for q in (x_e, tip))
    x[ie], x[it] = x_e, tip
    rb = probe_radius(x - tip, probe) if with_probe else np.zeros_like(x)
    rw = np.where(x < x_e, np.interp(x, contour[:, 0], contour[:, 1]), re_)
    span = rw - rb
    # Tek hücre sayısı bütün istasyonlara yeter: boy açıklıkla ölçeklenir
    # (sabit boyda açıklığı küçük istasyonun dağılımı katlanıyordu).
    h0 = h_wall * span / span.min()
    h1 = 0.8 * h_far * span / re_
    nj = graded_count(span, h0, h1, growth)
    s, _ = graded(nj, span, h0, h1)
    r = rb[:, None] + s
    r[:, 0], r[:, -1] = rb, rw
    X = np.broadcast_to(x[:, None], r.shape)
    planes, tags = {}, {}
    cuts = sorted({0, ie, it, len(x) - 1})
    for a, b in zip(cuts, cuts[1:]):
        name = ('nozzle' if b <= ie else 'jet') + str(a)
        planes[name] = (X[a:b + 1], r[a:b + 1])
        tags[(name, 'j-')] = (('probe', 'slip_wall') if with_probe and a >= it
                              else ('axis', 'symmetry'))
        if b <= ie:
            tags[(name, 'j+')] = ('nozzle_wall', 'slip_wall')
        if a == 0:
            tags[(name, 'i-')] = ('inlet', 'inlet_total')
        if b == len(x) - 1:
            tags[(name, 'i+')] = ('outlet', 'outlet_pressure')
    # Dudak (2 hücre) + uzak alan.
    lip = 8.0e-4
    out = lip + segment_nodes(far_radius * de - re_ - lip, 4e-4, 4e-3, 1.2, 4e-3)
    ro = re_ + np.concatenate([[0.0, 0.5 * lip], out])
    ro[-1] = far_radius * de
    xd = x[ie:]
    planes['outer'] = tuple(np.broadcast_to(q, (len(xd), len(ro)))
                            for q in (xd[:, None], ro[None]))
    xu = x_e - segment_nodes(upstream * de, 3.0e-4, 3e-3, 1.2, 3e-3)[::-1]
    xu[-1] = x_e
    planes['side'] = tuple(np.broadcast_to(q, (len(xu), len(ro) - 2))
                           for q in (xu[:, None], ro[None, 2:]))
    tags.update({('outer', 'i-'): ('lip', 'slip_wall'),
                 ('outer', 'i+'): ('outlet', 'outlet_pressure'),
                 ('outer', 'j+'): ('farfield', 'farfield'),
                 ('side', 'i-'): ('upstream', 'farfield'),
                 ('side', 'j-'): ('outer_wall', 'slip_wall'),
                 ('side', 'j+'): ('farfield', 'farfield')})
    mesh = wedge_mesh(planes, tags, meta={
        'exit_diameter_m': de, 'x_exit_m': float(x_e),
        'jet_length_m': jet_length * de, 'tip_x_m': float(tip_x),
        'with_probe': bool(with_probe), 'cells_plane': int(sum(
            (q[0].shape[0] - 1) * (q[0].shape[1] - 1) for q in planes.values()))})
    return mesh


def inner_line(mesh, prims, gamma):
    """İç sınıra (eksen ya da prob yüzeyi) komşu hücreler: x [m, çıkıştan], p, M."""
    rows = []
    for block, q in zip(mesh['blocks'], prims):
        if block['name'].startswith(('nozzle', 'jet')):
            c = cell_centres(block['nodes'])[:, 0, 0, 0] - mesh['meta']['x_exit_m']
            w = q[:, :, 0, 0]
            rows.append(np.stack([c, w[4], np.sqrt(
                (w[1:4] ** 2).sum(0) * w[0] / (gamma * w[4]))]))
    a = np.concatenate(rows, axis=1)
    return a[:, np.argsort(a[0])]

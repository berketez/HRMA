# -*- coding: utf-8 -*-
"""Nozul + dudak + ortam ağları: tek serbest jet ve N nozullu demet.

Tek jet (18 blok): nozul 5, aynı kesitin aşağı akış uzantısı (jet) 5, dudaktan
uzak sınıra halka 4 (aşağı akış) + 4 (nozul gövdesinin yanı). Aşağı akış
halkası nozulun iç yarıçapında başlar; ``i−`` yüzünün iç kuşağı dudak alnı
(duvar), dışı yan halkaya arayüzdür (kısmi yüz: sözleşmenin ``range``'i).

Demet kesiti (2π/N'lik dilim, nozul dilimin ortasında): nozul dairesinin
çevresinde nozul merkezinden çıkan ışınlarla dört blok (dışa, iki yana, içe),
ortada dilim ışınını ortalayan uçurtma, dışarıda uzak sınıra tek halka. Blok
köşeleri dilim ışını üstünde iki noktadadır: Q1 (dışta, ışınla 44–60°) ve Q3
(içte; iç kenar θ = 0'a dik doğru, bitişik uçurtmalar düzgün N-gen kurar).
Dilimler tam çevreye döndürülür.
"""

from __future__ import annotations

import math

import numpy as np

from .mesh3d import MeshError, assemble, make_block, rotate_x, validate
from .nozzle_mesh import (CORE_FRACTION, GROWTH_AXIAL, GROWTH_TARGET,
                          QUARTER, WALL_NORMAL, _half_cells,
                          _stack, axial_stations, best_count, check_contour,
                          disc_blocks, disc_radii, disc_section, disc_spacing,
                          graded, graded_count, resolve_sizes, segment_nodes,
                          smooth_layers, wall_shift, weld)

WALL_IN = ('nozzle_wall', 'slip_wall')
WALL_OUT = ('outer_wall', 'slip_wall')
LIP = ('lip', 'slip_wall')
INLET = ('inlet', 'inlet_total')
FAR = ('farfield', 'farfield')
UP = ('upstream', 'farfield')
OUT = ('outlet', 'outlet_pressure')
#: Uzak sınırda ışınsal hücre tavanı: far_radius / n_core katı.
FAR_CELL = 1.0


def side_even(x_up, x_down):
    """Yan bölgenin uzak sınırdaki istasyonları: aşağı akışın eşit hücresi.

    Hücre sayısı aynı kaldığı için uzak sınır akış yukarı daha geride başlar;
    giriş yüzeyi (uzak alan) düzlem değildir.
    """
    dx = float(x_down[-1] - x_down[0]) / (len(x_down) - 1)
    return float(x_up[-1]) - dx * np.arange(len(x_up) - 1, -1, -1.0)


def _ring(x, radii, cos, sin):
    """Eksen ve yarıçap dizileri (nx, nr) + açı çizelgesi → düğümler."""
    r = radii[:, :, None]
    return _stack(x[:, :, None], r * cos, r * sin)


def _quarter_trig(sec):
    n = sec['n']
    k = np.arange(-n, n + 1)
    return sec['cos'][np.abs(k)], np.where(k < 0, -1.0, 1.0) * sec['sin'][np.abs(k)]


def _positive(**kw):
    for k, v in kw.items():
        if (isinstance(v, bool) or not isinstance(v, (int, float, np.number))
                or not math.isfinite(v) or v <= 0):
            raise MeshError('bad_size', f'{k} = {v!r}; pozitif sonlu sayı olmalı')


def lip_nodes(t, d, n_lip, growth):
    """Dudak alnının düğümleri 0…t; ``d``: nozul duvarının hücresi.

    İnce dudak (t < 4d) eşit bölünür (oranı d'ye en yakın sayı, en az 2);
    kalın dudak iki kenardan d ile başlar.
    """
    if n_lip is None:
        n_lip = (min((2, 3, 4), key=lambda n: abs(math.log(t / (n * d))))
                 if t < 4.0 * d else
                 best_count(np.array([[t]]), np.array([[d]]), np.array([[d]]),
                            growth))
    n_lip = int(n_lip)
    if t < 4.0 * d or n_lip * d >= t or n_lip < 3:
        return t * np.arange(n_lip + 1) / n_lip
    return smooth_layers(n_lip, t, d, d)[0]


def outer_radii(r_in, thickness, far, d_in, n_lip, growth, h_cap):
    """Dudaktan uzak sınıra yarıçaplar (nx, n+1) ve dudaktaki hücre sayısı.

    Dudak alnı iki kenarında da ``d_in`` (nozul duvarının hücresi) ile başlar,
    dışarıda aynı boydan ``growth`` ile büyür: köşenin iki yanı eşit çözülür.
    """
    t = np.broadcast_to(thickness, r_in.shape)
    r_out = r_in + t
    # d_in ve t çıkış yarıçapıyla birlikte ölçeklenir: tek düzen yeter.
    lip = lip_nodes(float(t[0]), float(d_in[0]), n_lip, growth)
    n_lip = len(lip) - 1
    lip = (t / t[0])[:, None] * lip
    d1 = lip[:, -1] - lip[:, -2]
    span = far - r_out
    end = np.minimum(h_cap, d1 + (growth - 1.0) * span)
    end = np.maximum(end, d1)
    n = graded_count(span, d1, end, growth)
    outer, _ = graded(n, span, d1, end)
    a = r_in[:, None] + lip
    b = r_out[:, None] + outer
    out = np.concatenate([a, b[:, 1:]], axis=1)
    out[:, 0], out[:, n_lip], out[:, -1] = r_in, r_out, far
    return out, int(n_lip)


def relaxed_x(x, r, r_near, far, even=None):
    """Eksen istasyonları uzak sınıra doğru eşit aralığa açılır (nx, nr).

    Çıkıştaki ince eksen hücresi bütün yarıçaplara taşınırsa uzak alanda
    en-boy 2·far/D_e'ye çıkar; uçlar (çıkış düzlemi, alan sonu) sabit kalır.
    """
    if even is None:
        even = np.linspace(x[0], x[-1], len(x))
    w = np.clip((r - r_near[:, None]) / (far - r_near[:, None]), 0.0, 1.0)
    w = w * w * (3.0 - 2.0 * w)
    out = x[:, None] + w * (even - x)[:, None]
    out[0] = x[0] + w[0] * (even[0] - x[0])
    out[-1] = x[-1]
    return out


def _nozzle_part(contour, n_core, growth, growth_axial, first_cell, sizes,
                 core_fraction, wall_normal, wedge=QUARTER):
    contour = check_contour(contour)
    n = _half_cells(n_core)
    sizes = resolve_sizes(contour, n_core, **sizes)
    x, rw, it = axial_stations(contour, growth=growth_axial, **sizes)
    sec = disc_section(n, core_fraction, wedge)
    return contour, x, rw, it, sizes, sec


def _lip_thickness(given, r_exit, first_cell, sec):
    """(kalınlık, dayanak). Verilmezse 0,1·r_e, duvar hücresinin katına
    yuvarlanır: bu bir AĞ seçimidir, imalat kalınlığı değildir."""
    if first_cell is not None:
        _positive(first_cell=first_cell)              # jette istasyon dizisi yok
    if given is not None:
        return given, 'verildi'
    d = (r_exit * float(np.mean(sec['gap'])) if first_cell is None
         else float(first_cell))
    t = 0.1 * r_exit
    if t < 4.0 * d:
        t = d * max(2, round(t / d))
    return t, 'ağ seçimi: ~0,1·r_e, imalat kalınlığı değil'


def _check_outer(contour, r_out, upstream):
    x_e = contour[-1, 0]
    near = contour[contour[:, 0] >= x_e - upstream, 1]
    if x_e - upstream < contour[0, 0]:
        raise MeshError('upstream_too_long',
                        f'yan boy {upstream:g} m, nozul {x_e - contour[0, 0]:g} m')
    if near.max() >= r_out:
        raise MeshError('outer_wall_intersects_contour',
                        f'dış gövde yarıçapı {r_out:g} m, iç kontur '
                        f'{near.max():g} m; yan boyu kısaltın ya da dudağı '
                        'kalınlaştırın')


def plume_mesh(contour, *, n_core=16, first_cell=None, lip_thickness=None,
               n_lip=None, jet_length=10.0, far_radius=6.0, upstream=1.0,
               spread_deg=0.0, growth=GROWTH_TARGET, growth_axial=GROWTH_AXIAL,
               core_fraction=CORE_FRACTION, wall_normal=WALL_NORMAL,
               h_jet=None, h_inlet=None, h_throat=None, h_exit=None,
               h_max=None, check=True, limits=None):
    """Tek nozul + serbest jet, tam çevre.

    jet_length, far_radius, upstream: çıkış çapı D_e cinsinden (far_radius
    eksenden). lip_thickness [m]; None: ağ seçimi
    (~0,1·r_e, ``meta.lip_thickness_basis``). spread_deg: jet ızgarasının
    açılması (kayma tabakasını izlesin diye), 0 düz. h_jet: aşağı akışta en
    büyük eksen hücresi [m]; None: çıkıştaki enine hücre boyunun iki katı.
    """
    contour, x, rw, it, sizes, sec = _nozzle_part(
        contour, n_core, growth, growth_axial, first_cell,
        dict(h_inlet=h_inlet, h_throat=h_throat, h_exit=h_exit, h_max=h_max),
        core_fraction, wall_normal)
    re_ = float(rw[-1])
    de = 2.0 * re_
    t, lip_basis = _lip_thickness(lip_thickness, re_, first_cell, sec)
    _positive(lip_thickness=t, jet_length=jet_length, far_radius=far_radius,
              upstream=upstream, n_lip=2 if n_lip is None else n_lip)
    if not 0.0 <= spread_deg < 20.0:
        raise MeshError('bad_size', f'spread_deg = {spread_deg!r} ∉ [0, 20)')
    _check_outer(contour, re_ + t, upstream * de)
    length, far = jet_length * de, far_radius * de
    slope = math.tan(math.radians(spread_deg))
    if far <= (re_ + t + slope * length) * 1.5:
        raise MeshError('far_radius_too_small',
                        f'{far:g} m; jet sınırının 1,5 katından büyük olmalı')
    # --- eksen istasyonları (jet, çıkışta nozulun son hücresiyle başlar)
    h_e = float(x[-1] - x[-2])
    cap = h_jet or 2.0 * QUARTER * re_ / n_core
    _positive(h_jet=cap)
    down = segment_nodes(length, h_e, max(cap, h_e), growth_axial, max(cap, h_e))
    x_e = float(x[-1])
    x_down = x_e + down
    up_cap = max(cap, h_e)
    up = segment_nodes(upstream * de, h_e, up_cap, growth_axial, up_cap)
    x_up = (x_e - up)[::-1]
    x_up[-1] = x_e
    # --- daire kesit: nozul ve jet TEK dizide (çıkış düzlemi bit-aynı)
    xs = np.concatenate([x, x_down[1:]])
    rs = np.concatenate([rw, re_ + slope * down[1:]])
    fc = None if first_cell is None else np.concatenate(
        [np.broadcast_to(first_cell, rw.shape), first_cell * rs[len(rw):] / re_])
    nr, d0 = disc_spacing(sec, rs, fc, None, growth)
    radii, _ = disc_radii(sec, rs, d0, nr)
    ie = len(x)
    shift = wall_shift(xs, rs, wall_normal, fixed_from=ie - 1)
    shift = None if shift is None else shift[:ie]
    blocks = disc_blocks('nozzle', x, rw, sec, radii[:ie], shift=shift)
    blocks += disc_blocks('jet', x_down, rs[ie - 1:], sec, radii[ie - 1:])
    # --- halkalar
    r_in = rs[ie - 1:]
    ring, n_lip = outer_radii(r_in, t * r_in / re_, far, d0[ie - 1:], n_lip,
                              growth, FAR_CELL * far / n_core)
    cos, sin = _quarter_trig(sec)
    x_ring = relaxed_x(x_down, ring, ring[:, n_lip], far)
    r_up = np.broadcast_to(ring[0, n_lip:], (len(x_up), ring.shape[1] - n_lip))
    x_side = relaxed_x(x_up, r_up, r_up[:, 0], far, side_even(x_up, x_down))
    outer, side = _ring(x_ring, ring, cos, sin), _ring(x_side, r_up, cos, sin)
    for q in range(4):
        blocks.append(make_block(f'outer_o{q}', rotate_x(outer, 90.0 * q)))
        blocks.append(make_block(f'side_o{q}', rotate_x(side, 90.0 * q)))
    tags = {}
    for b in blocks:
        kind, tail = b['name'].split('_')
        if kind == 'nozzle':
            tags[(b['name'], 'i-')] = INLET
            if tail != 'core':
                tags[(b['name'], 'j+')] = WALL_IN
        else:
            if kind != 'side':
                tags[(b['name'], 'i+')] = OUT
        if kind == 'outer':
            tags[(b['name'], 'i-')] = LIP
            tags[(b['name'], 'j+')] = FAR
        if kind == 'side':
            tags[(b['name'], 'i-')] = UP
            tags[(b['name'], 'j-')] = WALL_OUT
            tags[(b['name'], 'j+')] = FAR
    mesh = assemble(blocks, tags, meta=dict(
        sizes, topology='nozzle+lip+ambient', n_core=int(n_core), n_radial=nr,
        n_axial=len(x) - 1, n_jet=len(down) - 1, n_lip=int(n_lip),
        n_outer=ring.shape[1] - 1, exit_diameter_m=de, lip_thickness_m=float(t), lip_thickness_basis=lip_basis,
        jet_length_m=length, far_radius_m=far, x_exit_m=x_e,
        x_throat_m=float(x[it]), r_throat_m=float(rw[it]),
        core_fraction=float(core_fraction), wall_normal=float(wall_normal)))
    return _finish(mesh, check, first_cell, limits)


def _finish(mesh, check, first_cell, limits):
    if check:
        from .quality import gate
        mesh['meta']['validation'] = validate(mesh)
        gate(mesh, clustered=first_cell is not None, limits=limits)
    return mesh


# ------------------------------------------------------------------- demet

#: Q1'de dilim ışını ile nozul ışını arasındaki açının arama aralığı. Küçük
#: açı yan bloğu, büyük açı uzak halkayı sivriltir.
RAY_ANGLES = (math.radians(44.0), math.radians(60.0))


def _coons(ab, dc, ad, bc):
    """Dört kenardan ara değer: ab(u), dc(u), ad(v), bc(v); (nu+1, nv+1, 2)."""
    u = (np.arange(len(ab)) / (len(ab) - 1.0))[:, None, None]
    v = (np.arange(len(ad)) / (len(ad) - 1.0))[None, :, None]
    A, B, C, D = ab[0], ab[-1], dc[-1], dc[0]
    P = ((1 - v) * ab[:, None] + v * dc[:, None] + (1 - u) * ad[None]
         + u * bc[None] - (1 - u) * (1 - v) * A - u * (1 - v) * B
         - (1 - u) * v * D - u * v * C)
    P[:, 0], P[:, -1], P[0], P[-1] = ab, dc, ad, bc
    return P


def _rays(N, r_c, r_o, step, total, k1, n_in):
    """Işın boyları s(|θ|) ve iç uçurtma; kurulamıyorsa None.

    Yan bloklar dilim ışınına, iç blok θ = 0'a dik doğruya (y = r_p) dayanır.
    """
    half = math.pi / N
    tt = math.tan(n_in * step)
    r_p = tt * r_c / (math.tan(half) + tt)
    k3 = total - n_in
    if r_c - r_p <= r_o or k3 - k1 < 2:
        return None
    th = np.arange(total + 1) * step
    s = np.empty(total + 1)
    s[k1:k3 + 1] = r_c * math.sin(half) / np.sin(th[k1:k3 + 1] - half)
    s[k3 + 1:] = (r_c - r_p) / -np.cos(th[k3 + 1:])
    s_q = s[k1]
    s_m = max(r_o + 0.55 * (s_q - r_o), 0.8 * s_q)
    s[:k1] = s_m + (s_q - s_m) * (th[:k1] / th[k1]) ** 2
    if (s <= r_o).any():
        return None
    end = np.stack([r_c + s * np.cos(th), s * np.sin(th)], -1)[k3:]
    end[-1, 1] = 0.0
    bc = end[::-1]                                        # B (θ = 0) → C
    cs, sn = math.cos(2 * half), math.sin(2 * half)
    dc = np.stack([cs * bc[:, 0] + sn * bc[:, 1],
                   sn * bc[:, 0] - cs * bc[:, 1]], -1)    # sonraki dilimin eşi
    f = (np.arange(n_in + 1.0) / n_in)[:, None]
    # Uçurtma: ab, ad düz; bc ve dc iki komşu iç bloğun yarı kenarı.
    kite = _coons(f * bc[0], dc, f * dc[0], bc)
    gap = np.linalg.norm(kite[-1] - kite[-2], axis=-1)    # B → C boyunca
    return s, kite, gap[::-1]                             # k3 → total sırası


def _layers(m, L, d_rim, gap, k1, foot, k3, pick):
    """Halka katmanları (ışın, m+1): ilk hücre d_rim; iç blokta son hücre
    uçurtmanınki, dış blokta serbest; geçiş en dar ışından (``foot``: dilim
    ışınına inen dikme) içe doğrudur, dar aralık ince katmana zorlanmaz."""
    try:
        one, _ = smooth_layers(m, L[pick], d_rim)
        foot = min(foot, k3 - 1)
        w = np.clip((pick - foot) / (k3 - foot), 0.0, 1.0)
        w = w * w * (3.0 - 2.0 * w)
        kite_side = gap[np.clip(pick - k3, 0, len(gap) - 1)]
        last = one[:, -1] - one[:, -2]
        lay, _ = smooth_layers(m, L[pick], d_rim,
                               np.exp((1 - w) * np.log(last)
                                      + w * np.log(kite_side)))
    except MeshError:                         # en kısa ışın için çok katman
        return None
    lay[pick <= k1] = one[pick <= k1]
    return lay


#: İç bloğun son hücresi / uçurtma hücresi adayları (arayüz eşiği 1,5).
END_SHARE = (1.0, 1 / 1.15, 1 / 1.3)


def best_layers(best, counts, L, d_rim, gap, k1, foot, k3, rim, end, along,
                kite):
    """Katman sayısı ve iç son hücre payı araması; ``best``i günceller.

    Puan: ışın boyunca büyüme (eşik 1,2), uçurtma arayüzü (1,5), dış eğri
    boyunca büyüme (``along``) ve blok köşelerinden çıkan iki ışının iki
    yanındaki enine boy oranı (1,5); her biri eşiğine bölünmüş, en büyüğü.
    ``rim``, ``end``: ışınların iki ucu (total+1, 2). Aramada seyrek ışın
    kullanılır; seçilen düzeni çağıran bütün ışınlarda kurar.
    """
    total = len(L) - 1
    edge = np.array([k1 - 1, k1, k1 + 1, k3 - 1, k3, k3 + 1])
    pick = np.unique(np.concatenate([np.arange(0, total + 1, 4), [total], edge]))
    at = np.searchsorted(pick, edge)
    # Uçurtmanın hücre boyu dilim ortasında kırıklıdır (iki uçurtma orada
    # buluşur); hedef sabit ortalama alınır, yoksa iç blokta katman kırılır.
    mean = float(np.exp(np.log(gap).mean()))
    for m in counts:
        for share in END_SHARE:
            goal = np.full(gap.shape, share * mean)
            lay = _layers(m, L, d_rim, goal, k1, foot, k3, pick)
            if lay is None:
                break
            d = np.diff(lay, axis=1)
            q = d[:, 1:] / d[:, :-1]
            f = (lay[at] / L[edge][:, None])[..., None]
            P = rim[edge][:, None] + f * (end - rim)[edge][:, None]
            e = np.linalg.norm(P[[1, 2, 4, 5]] - P[[0, 1, 3, 4]], axis=-1)
            e = e[[0, 2]] / e[[1, 3]]
            grow = (max(q.max(), 1.0 / q.min()) - 1.0) / 0.2
            u = np.maximum(gap / goal, goal / gap).max()
            other = max((u - 1.0) / 0.5, along,
                        (max(e.max(), 1.0 / e.min()) - 1.0) / 0.5)
            if best is None or max(grow, other) < best[0]:
                best = (max(grow, other), k1, k3, m, goal, L, kite)
            if grow <= other:                 # pay küçülünce kazanılacak yok
                break
    return best


def cluster_section(n_nozzle, ring_radius, sec, r_disc, rim, d_rim, far,
                    growth=GROWTH_TARGET, h_cap=math.inf):
    """Demet kesitinin nozul DIŞINDAKİ 2B blokları (dilim çerçevesi).

    ``rim``: daire kenarından (r_disc) başlayan dudak düğümleri, [r_disc, …,
    r_o]; dudak yoksa [r_disc]. ``d_rim``: dışa doğru ilk hücre. Dönen
    {ad: (nj+1, nk+1, 2)}; ``ring_*`` blokları dudağı içerir (j = 0 dairede).

    İç uçurtmanın boyu (``n_in`` hücre) ve halka katman sayısı birlikte aranır:
    puan, üç büyümenin kendi eşiğine (KABUL.md K7b) bölünmüş en büyüğüdür:
    ışın boyunca (1,2), dış eğri boyunca (1,5), iç blok ⟷ uçurtma (1,5).
    """
    N, n = int(n_nozzle), sec['n']
    if N < 3 or N > 8:
        raise MeshError('bad_cluster', f'N = {n_nozzle!r}; 3…8 desteklenir')
    half, r_c = math.pi / N, float(ring_radius)
    r_o = float(rim[-1])
    if r_c * math.sin(half) <= r_o or r_c <= r_o:
        raise MeshError('cluster_nozzles_overlap',
                        f'komşu merkezler {2 * r_c * math.sin(half):g} m,'
                        f' dış çap {2 * r_o:g} m')
    step = 0.25 * math.pi / n                   # daire üstünde açı adımı
    total = 4 * n                               # yarım çevredeki hücre
    foot = int(round((half + 0.5 * math.pi) / step))
    lo1, hi1 = (int(round((half + a) / step)) for a in RAY_ANGLES)
    best = None
    for k1, n_in in ((a, b) for a in range(lo1, hi1 + 1, max(1, n // 8))
                     for b in range(2, min(total - a - 1, n + 2))):
        geo = _rays(N, r_c, r_o, step, total, k1, n_in)
        if geo is None:
            continue
        s, kite, gap = geo
        L = s - r_o
        th = np.arange(total + 1) * step
        c = np.hypot(np.diff(s * np.cos(th)), np.diff(s * np.sin(th)))
        along = float(np.maximum(c[1:] / c[:-1], c[:-1] / c[1:]).max() - 1) / 0.5
        if best is not None and along >= best[0]:
            continue
        k3 = total - n_in
        first = max(3, int(math.ceil(math.log1p(0.3 * float(L.max()) / d_rim)
                                     / math.log(1.3))))
        ray = np.stack([np.cos(th), np.sin(th)], -1)
        best = best_layers(best, range(first, first + 10), L, d_rim, gap, k1,
                           foot, k3, r_o * ray, s[:, None] * ray, along, kite)
    if best is None:
        raise MeshError('cluster_too_coarse',
                        'iç bölge için çevresel hücre yetmiyor; n_core artırın')
    _, k1, k3, m, end_gap, L, kite = best
    lay = _layers(m, L, d_rim, end_gap, k1, foot, k3, np.arange(total + 1))
    if lay is None:
        raise MeshError('cluster_too_coarse', 'halka katmanları kurulamadı')
    k = np.arange(-total, total + 1)
    lay = lay[np.abs(k)]
    r = np.concatenate([np.broadcast_to(np.asarray(rim)[:-1],
                                        (len(k), len(rim) - 1)),
                        r_o + lay], axis=1)              # (açı, yarıçap)
    y = r_c + r * np.cos(k * step)[:, None]
    z = r * np.sin(k * step)[:, None]
    P = np.stack([y, z], -1).transpose(1, 0, 2)          # (j, k, 2)
    c = total
    blocks = {
        'ring_out': P[:, c - k1:c + k1 + 1], 'ring_up': P[:, c + k1:c + k3 + 1],
        'ring_dn': P[:, c - k3:c - k1 + 1],
        'ring_in': np.concatenate([P[:, c + k3:], P[:, 1:c - k3 + 1]], axis=1),
        'kite': kite}
    # --- dış halka: eğri → uzak daire
    a = P[-1, c - k1:c + k1 + 1]
    phi = np.linspace(-half, half, 2 * k1 + 1)
    b = far * np.stack([np.cos(phi), np.sin(phi)], -1)
    span = np.linalg.norm(b - a, axis=1)
    d0 = np.linalg.norm(a - P[-2, c - k1:c + k1 + 1], axis=1)
    end = np.maximum(d0, np.minimum(h_cap, d0 + (growth - 1.0) * span))
    nf = graded_count(span, d0, end, growth)
    f, _ = graded(nf, span, d0, end)
    f = (f / span[:, None]).T[..., None]
    blocks['far'] = a + f * (b - a)
    blocks['far'][-1] = b
    return blocks


def extrude(section, x):
    """2B blok (nj+1, nk+1, 2) × istasyonlar; x (nx,) ya da (nx, nj+1, nk+1)."""
    x = np.asarray(x, float)
    if x.ndim == 1:
        x = x[:, None, None]
    y = np.broadcast_to(section[..., 0], (x.shape[0],) + section.shape[:2])
    z = np.broadcast_to(section[..., 1], y.shape)
    return _stack(np.broadcast_to(x, y.shape), y, z)


def _far_x(section, x, even=None):
    r = np.hypot(section[..., 0], section[..., 1])
    w = np.clip((r - r[0]) / (r[-1] - r[0]), 0.0, 1.0)
    w = w * w * (3.0 - 2.0 * w)
    if even is None:
        even = np.linspace(x[0], x[-1], len(x))
    return x[:, None, None] + w * (even - x)[:, None, None]


def cluster_mesh(contour, n_nozzle, *, spacing=1.5, n_core=24, first_cell=None,
                 lip_thickness=None, n_lip=None, jet_length=8.0,
                 far_radius=None, upstream=1.0, growth=GROWTH_TARGET,
                 growth_axial=GROWTH_AXIAL, core_fraction=CORE_FRACTION,
                 wall_normal=WALL_NORMAL, h_jet=None, h_inlet=None,
                 h_throat=None, h_exit=None, h_max=None, check=True,
                 limits=None):
    """Bir çember üstünde N özdeş nozul + ortam (jet etkileşimi), tam çevre.

    spacing: komşu nozul eksenleri arası / çıkış çapı. far_radius: D_e
    cinsinden, demet ekseninden; None → çember yarıçapı + 5 D_e.
    """
    contour, x, rw, it, sizes, sec = _nozzle_part(
        contour, n_core, growth, growth_axial, first_cell,
        dict(h_inlet=h_inlet, h_throat=h_throat, h_exit=h_exit, h_max=h_max),
        core_fraction, wall_normal)
    if (not isinstance(n_nozzle, (int, np.integer)) or isinstance(n_nozzle, bool)
            or not 3 <= n_nozzle <= 8):
        raise MeshError('bad_cluster', f'N = {n_nozzle!r}; 3…8 desteklenir')
    N = int(n_nozzle)
    re_ = float(rw[-1])
    de = 2.0 * re_
    t, lip_basis = _lip_thickness(lip_thickness, re_, first_cell, sec)
    _positive(lip_thickness=t, jet_length=jet_length, upstream=upstream,
              spacing=spacing, n_lip=2 if n_lip is None else n_lip)
    _check_outer(contour, re_ + t, upstream * de)
    r_c = 0.5 * spacing * de / math.sin(math.pi / N)
    far = r_c + 5.0 * de if far_radius is None else far_radius * de
    _positive(far_radius=far)
    if far < 1.5 * (r_c + re_ + t):
        raise MeshError('far_radius_too_small', f'{far:g} m')
    h_e = float(x[-1] - x[-2])
    cap = h_jet or 2.0 * QUARTER * re_ / n_core
    _positive(h_jet=cap)
    top = max(cap, h_e)
    x_e = float(x[-1])
    x_down = x_e + segment_nodes(jet_length * de, h_e, top, growth_axial, top)
    x_up = (x_e - segment_nodes(upstream * de, h_e, top, growth_axial, top))[::-1]
    x_up[-1] = x_e
    ie = len(x)
    xs = np.concatenate([x, x_down[1:]])
    rs = np.concatenate([rw, np.full(len(x_down) - 1, re_)])
    nr, d0 = disc_spacing(sec, rs, first_cell, None, growth)
    radii, _ = disc_radii(sec, rs, d0, nr)
    shift = wall_shift(xs, rs, wall_normal, fixed_from=ie - 1)
    shift = None if shift is None else shift[:ie]
    d_e = float(d0[-1])
    rim = re_ + lip_nodes(t, d_e, n_lip, growth)
    n_lip, d_lip = len(rim) - 1, float(rim[-1] - rim[-2])
    rim[0] = re_
    section = cluster_section(N, r_c, sec, re_, rim, d_lip, far, growth,
                              FAR_CELL * far / n_core)
    centre = (r_c, 0.0)
    wedge = disc_blocks('nozzle', x, rw, sec, radii[:ie], shift=shift,
                        centre=centre)
    wedge += disc_blocks('jet', x_down, rs[ie - 1:], sec, radii[ie - 1:],
                         centre=centre)
    even_up = side_even(x_up, x_down)
    for name, P in section.items():
        if name == 'far':
            wedge.append(make_block('down_far', extrude(P, _far_x(P, x_down))))
            wedge.append(make_block('side_far',
                                    extrude(P, _far_x(P, x_up, even_up))))
            continue
        wedge.append(make_block(f'down_{name}', extrude(P, x_down)))
        Q = P[n_lip:] if name.startswith('ring') else P
        wedge.append(make_block(f'side_{name}', extrude(Q, x_up)))
    blocks, tags = [], {}
    for m in range(N):
        for b in wedge:
            name = f'{b["name"]}_{m}'
            nodes = b['nodes'] if m == 0 else rotate_x(b['nodes'], 360.0 * m / N)
            blocks.append(make_block(name, nodes))
            kind, tail = b['name'].split('_', 1)
            if kind == 'nozzle':
                tags[(name, 'i-')] = INLET
                if tail != 'core':
                    tags[(name, 'j+')] = WALL_IN
            elif kind == 'side':
                tags[(name, 'i-')] = UP
                if tail.startswith('ring'):
                    tags[(name, 'j-')] = WALL_OUT
            else:
                tags[(name, 'i+')] = OUT
                if tail.startswith('ring'):
                    tags[(name, 'i-')] = LIP
            if tail == 'far':
                tags[(name, 'j+')] = FAR
    moved = weld(blocks)
    mesh = assemble(blocks, tags, meta=dict(
        sizes, topology=f'cluster-{N}', n_nozzle=N, n_core=int(n_core),
        n_radial=nr, n_axial=len(x) - 1, n_jet=len(x_down) - 1,
        n_lip=int(n_lip), exit_diameter_m=de, ring_radius_m=r_c,
        spacing_over_De=float(spacing), lip_thickness_m=float(t), lip_thickness_basis=lip_basis,
        far_radius_m=far, x_exit_m=x_e, x_throat_m=float(x[it]),
        r_throat_m=float(rw[it]), weld_shift_max_m=moved,
        core_fraction=float(core_fraction), wall_normal=float(wall_normal)))
    return _finish(mesh, check, first_cell, dict(CLUSTER_LIMITS, **(limits or {})))


#: Demet ve port ağının kapısı (KABUL.md K7b, K7c).
CLUSTER_LIMITS = {'min_angle_deg': 25.0, 'growth_cross': 1.5}

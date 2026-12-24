# -*- coding: utf-8 -*-
"""Tam çevre nozul ağı: kelebek O-H topolojisi, eksende tekillik yok.

Kesit: ortada bükülmüş kenarlı kare çekirdek (H), çevresinde dört O bloğu.
Tam çevrede 5 blok (çekirdek + 4), periyodik sektörde dilim başına 3 blok
(uçurtma çekirdek + 2). Blok yönleri (i, j, k) = (akış, eksenden duvara, θ);
çekirdekte (x, y, z).

Çekirdek kenarı ``ρ(θ) = ρ_m + (c − ρ_m)(θ/θ_c)²``: komşu dilime dik girer
(θ = 0'da dρ/dθ = 0) ve köşede yarıçapla 60° yapar, yani köşede buluşan üç
blok 360°'yi eşit böler (120°). Koşul ``tan 60° = ρ/(dρ/dθ)`` ayar sayısı
bırakmaz: ``ρ_m/c = 1 − θ_c/(2√3)`` (θ_c: dilim açısının yarısı).

Bir boyutlu aralıklar :func:`graded`: hücre boyu iki uçtan aynı oranla
(``e^g``) büyür, ortada buluşur; uç hücreler istenen boydadır (kapalı biçim),
komşu oranı hiçbir yerde ``e^|g|``'yi geçmez.

Kontur HRMA yanıtındaki ``nozzle_contour.points`` ([x, r] metre) çokgenidir;
2B ağla aynı kural: duvar düğümü çokgenin üstünde, boğaz zorunlu istasyon.
"""

from __future__ import annotations

import math

import numpy as np

from .mesh3d import (MeshError, assemble, bounding_length, make_block,
                     rotate_x, validate)

#: Komşu hücre oranının üst sınırı (KABUL.md K7a) ve varsayılan hedef.
GROWTH_LIMIT = 1.2
GROWTH_TARGET = 1.12
#: Eksen boyunca hedef: duvar eğimi değişirken kenar boyu ayrıca uzar.
GROWTH_AXIAL = 1.08
#: ``smooth_layers`` tepe biçimi: 1'e yakın, uçlarda büyüme en küçük olsun.
CREST = 1.2
#: Duvara dik istasyon yüzeyi payı; 0 düzlem istasyon (2B ağla aynı yüzeyler).
WALL_NORMAL = 0.5
#: Çekirdek köşesinin yarıçapı / duvar yarıçapı (ölçüm: OLCUM.md taraması).
CORE_FRACTION = 0.5
QUARTER = 0.5 * math.pi


# --------------------------------------------------------- bir boyutlu aralık


def _phi(g):
    """g/(e^g − 1); g → 0'da 1."""
    small = np.abs(g) < 1e-8
    safe = np.where(small, 1.0, g)
    return np.where(small, 1.0 - 0.5 * g, safe / np.expm1(safe))


def _count(g, L, d0, d1, cap):
    """Büyüme üssü g için (gerçel) hücre sayısı; tepe [0, L] içinde olmalı."""
    f = _phi(g)
    h0, h1 = d0 * f, d1 * f
    hm = np.minimum(0.5 * (h0 + h1 + g * L), cap)
    flat = L - (2.0 * hm - h0 - h1) / g
    return np.log(hm * hm / (h0 * h1)) / g + np.maximum(flat, 0.0) / hm


def _peak_exponent(L, d0, d1):
    """Tepenin tam uca düştüğü en küçük g (iki uç boyu tek geometrikle bağlı)."""
    return np.log1p(np.abs(d1 - d0) / L)


def graded_count(L, d0, d1, growth=GROWTH_TARGET, cap=np.inf):
    """Oranı ``growth``u aşmadan L'yi dolduran en az hücre sayısı (tam sayı)."""
    L, d0, d1 = (np.asarray(v, dtype=float) for v in (L, d0, d1))
    g = np.maximum(math.log(growth), _peak_exponent(L, d0, d1) * (1 + 1e-12))
    n = _count(np.maximum(g, 1e-9), L, d0, d1, cap)
    return int(max(1, math.ceil(float(np.max(n)) - 1e-9)))


def graded(n, L, d0, d1, cap=np.inf):
    """n hücreli dağılım (…, n+1): 0…L, ilk hücre d0, son hücre d1.

    TEK çizgi içindir (eksen, halka): n iki uç boyunu tek geometrikle bağlayan
    sayıdan büyükse son boy bırakılır, yani n'ye göre dal değiştirir. Çizgi
    demetinde :func:`smooth_layers` kullanılır. Dönen: (düğümler, g); en
    büyük komşu oranı ``e^|g|``.
    """
    L, d0, d1 = np.broadcast_arrays(*(np.asarray(v, dtype=float)
                                      for v in (L, d0, d1)))
    n = int(n)
    if n < 1:
        raise MeshError('bad_cell_count', f'hücre sayısı {n}')
    if not (np.all(np.isfinite(L)) and np.all(L > 0) and np.all(d0 > 0)
            and np.all(d1 > 0)):
        raise MeshError('bad_spacing', 'boy ve uç hücreleri pozitif olmalı')
    g0 = _peak_exponent(L, d0, d1)
    lo = np.maximum(g0 * (1 + 1e-12), 1e-9)
    two = _count(lo, L, d0, d1, cap) >= n
    # Tavanlı (cap) dağılımda sayı g'de tekdüze değil: n'yi sağlayan ilk g aranır.
    hi, found = np.full(L.shape, 8.0), np.zeros(L.shape, bool)
    for trial in np.geomspace(1e-3, 8.0, 64):
        t = np.maximum(trial, lo)
        ok = ~found & (_count(t, L, d0, d1, cap) <= n)
        hi, found = np.where(ok, t, hi), found | ok
    if np.any(two & ~found):
        raise MeshError('bad_spacing', f'{n} hücre {float(L.max()):g} m boya '
                        'yetmiyor (oran e^8\'i aşıyor)')
    a, b = lo.copy(), hi.copy()
    for _ in range(70):
        m = 0.5 * (a + b)
        many = _count(m, L, d0, d1, cap) > n
        a, b = np.where(many, m, a), np.where(many, b, m)
    g = 0.5 * (a + b)
    # Tek yönlü geometrik: d0·(e^{gn} − 1)/(e^g − 1) = L.
    if not np.all(two):
        a, b = np.full(L.shape, -8.0), np.full(L.shape, 8.0)
        for _ in range(80):
            m = 0.5 * (a + b)
            m = np.where(m == 0.0, 1e-300, m)
            big = np.log(d0) + _log_geom(m, n) > np.log(L)
            a, b = np.where(big, a, m), np.where(big, m, b)
        g = np.where(two, g, 0.5 * (a + b))
    xi = np.arange(n + 1.0)
    ge, Le = g[..., None], L[..., None]
    f = _phi(ge)
    h0, h1 = d0[..., None] * f, d1[..., None] * f
    hm = np.minimum(0.5 * (h0 + h1 + ge * Le), cap)
    with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
        x0 = np.log(hm / h0) / ge
        x1 = n - np.log(hm / h1) / ge
        left = h0 * np.expm1(ge * xi) / ge
        right = Le - h1 * np.expm1(ge * (n - xi)) / ge
        mid = (hm - h0) / ge + hm * (xi - x0)
        s = np.where(xi <= x0, left, np.where(xi >= x1, right, mid))
        one = d0[..., None] * _geom(ge, xi)
    s = np.where(two[..., None], s, one)
    s[..., 0], s[..., -1] = 0.0, L
    if not np.all(np.diff(s, axis=-1) > 0.0):
        raise MeshError('bad_spacing', 'dağılım tekdüze artmıyor')
    return s, g


def _log_sum_layers(base, w, L):
    """``Σ exp(base + c·w) = L`` → (düğümler, c).

    ln Σ c'de artan ve dışbükeydir: Newton tek köke iner.
    """
    c, goal = np.zeros(L.shape), np.log(L)
    for _ in range(100):
        e = base + c[..., None] * w
        top = e.max(axis=-1, keepdims=True)
        p = np.exp(e - top)
        tot = p.sum(axis=-1)
        res = np.log(tot) + top[..., 0] - goal
        with np.errstate(over='ignore', divide='ignore'):
            c = c - np.clip(res * tot / (p * w).sum(axis=-1), -20.0, 20.0)
        if np.all(np.abs(res) < 1e-13):
            break
    if not np.all(np.abs(res) < 1e-11):
        raise MeshError('bad_spacing', f'{w.size} katman boya oturmadı')
    s = np.zeros(L.shape + (w.size + 1,))
    np.cumsum(np.exp(base + c[..., None] * w), axis=-1, out=s[..., 1:])
    s[..., -1] = L
    if not np.all(np.diff(s, axis=-1) > 0.0):
        raise MeshError('bad_spacing', 'dağılım tekdüze artmıyor')
    return s, c


def smooth_layers(n, L, d0, d1=None):
    """Çizgi demeti için n hücreli dağılım (…, n+1); uç hücreler tam d0 ve d1.

    ``ln Δ_i = (1 − t) ln d0 + t ln d1 + c·(1 − |2t − 1|^p)``, t = i/(n − 1),
    p = ``CREST`` (1: sabit oranlı çadır, 2: parabol); tek bilinmeyen c
    boydan çıkar (Σ Δ_i = L). ``d1`` None: tek yönlü geometrik
    (``ln Δ_i = ln d0 + g i``). İkisi de girdinin düzgün fonksiyonudur;
    :func:`graded` gibi dal değiştirmez, komşu çizgiler arasında basamak
    (zikzak) oluşmaz. Dönen: (düğümler, g); g komşu oranının en büyük |ln|'i.
    """
    free = d1 is None
    L, d0, d1 = np.broadcast_arrays(*(np.asarray(v, dtype=float)
                                      for v in (L, d0, d0 if free else d1)))
    n = int(n)
    if n < 3:
        raise MeshError('bad_cell_count', f'katman sayısı {n} < 3')
    if not (np.all(np.isfinite(L)) and np.all(L > 0) and np.all(d0 > 0)
            and np.all(d1 > 0)):
        raise MeshError('bad_spacing', 'boy ve uç hücreleri pozitif olmalı')
    if np.any(d0 + (0.0 if free else d1) >= L):
        raise MeshError('bad_spacing', 'uç hücreler boya sığmıyor')
    a, b = np.log(d0)[..., None], np.log(d1)[..., None]
    if free:
        s, c = _log_sum_layers(np.broadcast_to(a, L.shape + (n,)),
                               np.arange(float(n)), L)
        return s, np.abs(c)
    t = np.arange(n) / (n - 1.0)
    w = 1.0 - np.abs(2.0 * t - 1.0) ** CREST
    s, c = _log_sum_layers((1.0 - t) * a + t * b, w, L)
    return s, (np.abs(b - a)[..., 0] / (n - 1.0) + np.abs(c) * (w[1] - w[0]))


def best_count(L, d0, d1, growth=GROWTH_TARGET, limit=GROWTH_LIMIT):
    """Bir çizgi demeti için ortak hücre sayısı.

    Puan o sayıyla en kötü komşu oranıdır (:func:`smooth_layers`); ilk
    ``growth``u sağlayan sayı, yoksa puanı en küçük olan seçilir.
    """
    L, d0, d1 = (np.atleast_2d(v) for v in np.broadcast_arrays(L, d0, d1))
    # Uçları içeren seyrek örnek: puan düzgün değişir, maliyet sınırlı kalır.
    rows = np.unique(np.concatenate([
        np.linspace(0, L.shape[0] - 1, min(48, L.shape[0])).astype(int),
        [int(np.argmin(L.min(1))), int(np.argmax(L.max(1)))]]))
    cols = np.unique(np.linspace(0, L.shape[1] - 1,
                                 min(9, L.shape[1])).astype(int))
    L, d0, d1 = (v[np.ix_(rows, cols)] for v in (L, d0, d1))
    lo = graded_count(L, d0, d1, 1.0 + 0.95 * (limit - 1.0))
    hi = max(lo, 2 * graded_count(L, d0, d1, growth))
    best = (math.inf, max(3, lo))
    for n in range(max(3, lo // 2), hi + 1):
        try:
            _, g = smooth_layers(n, L, d0, d1)
        except MeshError:
            continue
        score = float(np.exp(g.max()))
        if score < best[0] - 1e-12:
            best = (score, n)
        if score <= growth:
            break
    return best[1]


def _geom(g, n):
    """(e^{gn} − 1)/(e^g − 1)."""
    return np.where(np.abs(g) < 1e-12, n, np.expm1(g * n)
                    / np.where(g == 0.0, 1.0, np.expm1(g)))


def _log_geom(g, n):
    with np.errstate(over='ignore'):
        big = g * n > 500.0
        v = np.log(_geom(np.where(big, 1.0, g), 1.0 if n == 0 else n))
        return np.where(big, g * n - np.log(np.expm1(np.maximum(g, 1e-9))), v)


# ------------------------------------------------------------------ kontur


def contour_from_response(response):
    """HRMA motor yanıtından [x, r] (metre) konturu; bulunamazsa adlı ret.

    Ürünün CFD ucuyla aynı yerler: ``nozzle_contour.points`` üst düzeyde ya da
    ``motor`` / ``results`` / ``motor_results`` altında.
    """
    if isinstance(response, dict):
        for box in [response] + [response.get(k) for k in
                                 ('motor', 'results', 'motor_results')]:
            nc = box.get('nozzle_contour') if isinstance(box, dict) else None
            if isinstance(nc, dict) and nc.get('points') is not None:
                return check_contour(nc['points'])
    raise MeshError('missing_contour', 'yanıtta nozzle_contour.points yok')


def check_contour(points):
    try:
        p = np.asarray(points, dtype=float)
    except (TypeError, ValueError) as e:
        raise MeshError('bad_contour', f'sayısal değil: {e}') from e
    if p.ndim != 2 or p.shape[1] != 2 or p.shape[0] < 3:
        raise MeshError('bad_contour', f'[[x, r], …] ≥ 3 nokta; gelen {p.shape}')
    if not np.isfinite(p).all():
        raise MeshError('bad_contour', 'sonlu olmayan nokta')
    if not (np.diff(p[:, 0]) > 0).all():
        raise MeshError('bad_contour', 'x kesin artmıyor')
    if not (p[:, 1] > 0).all():
        raise MeshError('bad_contour', 'yarıçap pozitif değil')
    it = int(np.argmin(p[:, 1]))
    if it in (0, len(p) - 1):
        raise MeshError('contour_without_throat',
                        'en küçük yarıçap uçta; yakınsak-ıraksak değil')
    return p


def segment_nodes(L, d0, d1, growth, cap=np.inf):
    """Bir eksen parçası; uç boylar oranla erişilemiyorsa büyüğü küçültülür."""
    reach = (growth - 1.0) * L
    d0, d1 = min(d0, d1 + reach, L), min(d1, d0 + reach, L)
    cap = max(cap, d0, d1)
    n = graded_count(L, d0, d1, growth, cap)
    s, _ = graded(n, L, d0, d1, cap)
    return s


def size_field_nodes(x0, x1, size, growth, samples=4001):
    """[x0, x1] parçası: hücre boyu ``size(x)``i ve komşu oranı ``growth``u aşmaz.

    ∫dx/h hücre sayısıdır; tam sayıya yukarı yuvarlanır (boylar orantılı
    küçülür) ve eşit aralıkla ters çevrilir.
    """
    xs = np.linspace(x0, x1, samples)
    h = np.array(size(xs), dtype=float)
    if not (np.isfinite(h).all() and (h > 0).all()):
        raise MeshError('bad_spacing', 'boy alanı pozitif olmalı')
    ramp = math.log(growth) * (xs - x0)
    h = np.minimum.accumulate(h - ramp) + ramp           # eğim ≤ +g
    h = (np.minimum.accumulate((h + ramp)[::-1])[::-1]) - ramp   # ≥ −g
    c = np.concatenate([[0.0], np.cumsum(0.5 * np.diff(xs) * (1 / h[1:]
                                                              + 1 / h[:-1]))])
    n = max(1, int(math.ceil(c[-1] - 1e-9)))
    out = np.interp(np.arange(n + 1) * (c[-1] / n), c, xs)
    out[0], out[-1] = x0, x1
    return out


def axial_stations(contour, h_inlet, h_throat, h_exit, h_max,
                   growth=GROWTH_AXIAL):
    """(x, r, boğaz dizini): boğaz ve iki uç zorunlu istasyon."""
    x, r = contour[:, 0], contour[:, 1]
    it = int(np.argmin(r))
    left = segment_nodes(x[it] - x[0], h_throat, h_inlet, growth, h_max)
    right = segment_nodes(x[-1] - x[it], h_throat, h_exit, growth, h_max)
    xs = np.concatenate([(x[it] - left)[:0:-1], [x[it]], (x[it] + right)[1:]])
    xs[0], xs[-1] = x[0], x[-1]
    return xs, np.interp(xs, x, r), len(left) - 1


# ------------------------------------------------------------- enine kesit


def kite_side(theta, half_angle, core_fraction):
    """Çekirdek kenarının birim yarıçapı ρ(θ), 0 ≤ θ ≤ θ_c (bkz. modül başı)."""
    mid = core_fraction * (1.0 - half_angle / (2.0 * math.sqrt(3.0)))
    return mid + (core_fraction - mid) * (theta / half_angle) ** 2


def disc_section(n, core_fraction=CORE_FRACTION, wedge=QUARTER, theta=None):
    """Birim dairenin bir dilimi: uçurtma çekirdek + O bloğunun iç kenarı.

    n: dilimin yarısındaki hücre sayısı. Çekirdek (n+1, n+1, 2): ilk dizin
    θ = 0 kenarı boyunca, ikinci θ = ``wedge`` kenarı boyunca. ``theta``:
    kenar düğümlerinin açıları (0 … wedge/2); None: eşit aralık.
    """
    if not (isinstance(n, (int, np.integer)) and n >= 2):
        raise MeshError('bad_cell_count', f'çekirdek yarı hücre sayısı {n!r} < 2')
    if not 0.2 <= core_fraction <= 0.9:
        raise MeshError('bad_core_fraction', f'{core_fraction!r} ∉ [0,2; 0,9]')
    if not 0.0 < wedge <= 0.75 * math.pi:
        raise MeshError('bad_wedge', f'dilim açısı {wedge!r} rad')
    half, theta_even = 0.5 * wedge, theta is None
    b = np.arange(n + 1)
    if theta is None:
        theta = half * b / n
    else:
        theta = np.array(theta, dtype=float)
        if (theta.shape != (n + 1,) or not (np.diff(theta) > 0).all()
                or theta[0] != 0.0 or abs(theta[-1] - half) > 1e-12):
            raise MeshError('bad_wedge', 'theta 0 … wedge/2 artan olmalı')
    rho = kite_side(theta, half, core_fraction)
    rho[-1] = core_fraction
    cos, sin = np.cos(theta), np.sin(theta)
    if wedge == QUARTER:
        cos[-1] = sin[-1] = math.sqrt(0.5)
    ax, ay = math.cos(wedge), math.sin(wedge)      # θ = wedge kenarı
    if wedge == QUARTER:
        ax, ay = 0.0, 1.0
    side = np.stack([rho * cos, rho * sin], -1)                 # B → C
    # D → C: kenarın açıortaya göre yansıması.
    m = np.array([[ax, ay], [ay, -ax]])
    top = side @ m
    # Kenar düğümleri eşit açılı değilse iç çizgiler onların payıyla karışır:
    # dizinle karışırsa sıkışan açılarda satırlar çarpılır (açı 9–20°'ye indi).
    share = b / n if theta_even else theta / half
    u = share[:, None, None]
    v = share[None, :, None]
    B, C, D = side[0], side[-1], top[0]
    P = ((1 - v) * u * B + v * top[:, None] + (1 - u) * v * D
         + u * side[None, :] - u * (1 - v) * B - (1 - u) * v * D - u * v * C)
    if wedge == QUARTER:
        # Eksenlere göre çift/tek biçim: çizgiler y ve z eksenini dik keser,
        # dört çeyrek birleşince çekirdekte kırık kalmaz (Coons'ta 6° kalır).
        # y(u,v) = u ρ_m + (z_k(u) − u ρ_m)·e(v)/e(1), e = y_k − ρ_m.
        e = (side[:, 0] - rho[0]) / (side[-1, 0] - rho[0])
        f = side[:, 1] - b / n * rho[0]
        P[..., 0] = b[:, None] / n * rho[0] + f[:, None] * e[None]
        P[..., 1] = b[None] / n * rho[0] + f[None] * e[:, None]
    P[-1, :], P[:, -1], P[0, 0] = side, top, 0.0
    if wedge == QUARTER:
        # Tam bakışım: alt üçgen üst üçgenin aynası, köşegen y = z.
        i, k = np.meshgrid(b, b, indexing='ij')
        P = np.where((i >= k)[..., None], P, P.transpose(1, 0, 2)[..., ::-1])
        P[b, b, 1] = P[b, b, 0]
        P[:, 0, 1] = 0.0
        P[0, :, 0] = 0.0
    gap = np.linalg.norm(P[-1] - P[-2], axis=-1)   # O bloğuna komşu hücre boyu
    return {'n': int(n), 'wedge': wedge, 'core': P, 'rho': rho, 'cos': cos,
            'sin': sin, 'gap': gap, 'core_fraction': float(core_fraction)}


def disc_spacing(sec, rw, first_cell, n_radial=None, growth=GROWTH_TARGET,
                 chosen=False):
    """O bloğunun ışınsal hücre sayısı ve duvar hücresi boyları (istasyon).

    ``first_cell`` None: duvar hücresi çekirdek hücresinin ortalama boyu.
    ``chosen``: boy kullanıcının sıkıştırması değil, çağıran modülün seçimidir
    (ince dudak, dar aralık); çekirdek hücresinden küçük olma koşulu aranmaz.
    """
    L = rw[:, None] * (1.0 - sec['rho'])
    core = rw[:, None] * sec['gap']
    if first_cell is None:
        d0 = rw * float(np.mean(sec['gap']))
    else:
        d0 = np.broadcast_to(np.asarray(first_cell, dtype=float), rw.shape)
        if not (np.isfinite(d0).all() and (d0 > 0).all()):
            raise MeshError('bad_first_cell', f'{first_cell!r}')
        if not chosen and (d0 >= rw * sec['gap'].min()).any():
            raise MeshError('bad_first_cell',
                            f'ilk hücre {float(d0.max()):g} m çekirdek '
                            'hücresinden küçük olmalı (sıkıştırma tanımı)')
    if n_radial is None:
        n_radial = best_count(L, d0[:, None], core, growth)
    return int(n_radial), np.array(d0)


def disc_radii(sec, rw, d_wall, n_radial):
    """O bloğu yarıçapları (istasyon, nr+1, n+1): çekirdek kenarı → duvar."""
    inner = rw[:, None] * sec['rho']
    s, g = smooth_layers(n_radial, rw[:, None] - inner, d_wall[:, None],
                         rw[:, None] * sec['gap'])
    r = rw[:, None, None] - s[..., ::-1]
    r[..., 0], r[..., -1] = inner, rw[:, None]
    return np.ascontiguousarray(r.transpose(0, 2, 1)), g


def _bulged_x(x, shift, rw, y, z):
    """Eğri istasyon yüzeyi: x + kayma·(1 − (r/r_w)²); duvarda ve kayma 0'da x."""
    out = np.broadcast_to(x[:, None, None], y.shape).copy()
    if shift is not None and np.any(shift):
        out += shift[:, None, None] * (1.0 - (y * y + z * z)
                                       / (rw * rw)[:, None, None])
    return out


def _stack(x, y, z):
    out = np.empty(y.shape + (3,))
    out[..., 0], out[..., 1], out[..., 2] = x, y, z
    return out


def disc_blocks(name, x, rw, sec, radii, *, shift=None, wedges=None,
                centre=(0.0, 0.0), phase_deg=0.0):
    """Daire kesitli kanalın blokları.

    ``wedges`` None: tam çevre (1 çekirdek + 4 O). Sayı: ``phase_deg``den
    başlayan o kadar dilim, dilim başına 3 blok (periyodik sektör). ``shift``:
    istasyon yüzeylerinin eksendeki kayması [m].
    """
    n = sec['n']
    x, rw = np.asarray(x, float), np.asarray(rw, float)

    def place(y, z, xx, deg=0.0):
        p = _stack(xx, y, z)
        if deg:
            p = rotate_x(p, deg)
        if centre != (0.0, 0.0):
            p[..., 1] += centre[0]
            p[..., 2] += centre[1]
        return np.ascontiguousarray(p)

    def ring(k, sin_sign):
        """k: köşeden köşeye dizin → |θ| çizelgesi; bakışım biti bitine."""
        b = np.abs(k)
        s = np.where(k < 0, -1.0, 1.0)
        y = radii[:, :, b] * sec['cos'][b]
        z = radii[:, :, b] * (s * sec['sin'][b])
        edge = sec['core'][n, b]
        y[:, 0] = rw[:, None] * edge[:, 0]
        z[:, 0] = rw[:, None] * edge[:, 1] * s
        return y, sin_sign * z

    out = []
    if wedges is None:
        if sec['wedge'] != QUARTER:
            raise MeshError('bad_wedge', 'tam çevre 90° dilim ister')
        k = np.arange(-n, n + 1)
        a, b = np.abs(k)[:, None], np.abs(k)[None, :]
        s = np.where(k < 0, -1.0, 1.0)
        cy = sec['core'][a, b, 0] * s[:, None]
        cz = sec['core'][a, b, 1] * s[None, :]
        y, z = rw[:, None, None] * cy, rw[:, None, None] * cz
        out.append(make_block(f'{name}_core',
                              place(y, z, _bulged_x(x, shift, rw, y, z))))
        y, z = ring(k, 1.0)
        xx = _bulged_x(x, shift, rw, y, z)
        for q in range(4):
            out.append(make_block(f'{name}_o{q}', place(y, z, xx, 90.0 * q)))
        return out
    deg = math.degrees(sec['wedge'])
    c = sec['core']
    b = np.arange(n + 1)
    for w in range(int(wedges)):
        ph = phase_deg + w * deg
        y, z = rw[:, None, None] * c[..., 0], rw[:, None, None] * c[..., 1]
        out.append(make_block(f'{name}_core{w}',
                              place(y, z, _bulged_x(x, shift, rw, y, z), ph)))
        y, z = ring(b, 1.0)
        out.append(make_block(f'{name}_a{w}',
                              place(y, z, _bulged_x(x, shift, rw, y, z), ph)))
        y, z = ring(b[::-1], -1.0)
        out.append(make_block(f'{name}_b{w}', place(
            y, z, _bulged_x(x, shift, rw, y, z), ph + deg)))
    return out


def sector_wedges(n_sector):
    """Sektör 2π/N → (dilim sayısı, dilim açısı); dilim 90°'ye en yakın."""
    if (not isinstance(n_sector, (int, np.integer))
            or isinstance(n_sector, bool) or n_sector < 1):
        raise MeshError('bad_sector', f'N = {n_sector!r}; pozitif tam sayı')
    span = 2.0 * math.pi / n_sector
    m = max(1, int(round(span / QUARTER)))
    return m, (QUARTER if n_sector * m == 4 else span / m)


def weld(blocks, tol=None):
    """Tolerans içinde çakışan sınır düğümlerini aynı koordinata oturtur.

    Genel açılı dönmeyle kurulan bloklarda komşu yüzler son bitte ayrılır; bu
    adım iki yandaki yüz vektörünü bit-eşit yapar. Yer değiştirme ≤ tol.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    if tol is None:
        tol = 1e-13 * bounding_length(blocks)
    index, where = [], []
    for ib, b in enumerate(blocks):
        m = np.zeros(b['nodes'].shape[:3], bool)
        for ax in range(3):
            ix = [slice(None)] * 3
            for end in (0, -1):
                ix[ax] = end
                m[tuple(ix)] = True
        flat = np.flatnonzero(m)
        index.append(flat)
        where.append(b['nodes'].reshape(-1, 3)[flat])
    P = np.concatenate(where)
    pairs = cKDTree(P).query_pairs(2.0 * tol, output_type='ndarray')
    moved = 0.0
    if len(pairs):
        g = coo_matrix((np.ones(len(pairs), np.int8), pairs.T),
                       shape=(len(P), len(P)))
        _, lab = connected_components(g, directed=False)
        _, first = np.unique(lab, return_index=True)
        Q = P[first[lab]]
        moved = float(np.abs(Q - P).max())
        k = 0
        for b, flat in zip(blocks, index):
            b['nodes'].reshape(-1, 3)[flat] = Q[k:k + len(flat)]
            k += len(flat)
    return moved


# ------------------------------------------------------------------- nozul


def wall_shift(x, rw, strength, growth=1.0 + 0.6 * (GROWTH_LIMIT - 1),
               fixed_from=None, fixed_to=0):
    """İstasyon yüzeylerinin eksen kayması [m]: duvara dik ızgara çizgisi.

    Duvar eğimi t = dr/dx; ``t·r_w/2`` kayma, ``x + kayma·(1 − (r/r_w)²)``
    yüzeyini hem duvara hem eksene dik yapar (küresel yüzeyin karesel
    karşılığı). Uçlarda sıfırdır (giriş ve çıkış düzlem kalır). Kayma,
    eksendeki hücre boylarının oranı ``growth``u aşmayana kadar yumuşatılır.
    ``fixed_from``: bu istasyondan sonrası düzlem kalır (nozul çıkışı ve jet);
    ``fixed_to``: bu istasyona kadar düzlem (art oda).
    """
    if not 0.0 <= strength <= 1.0:
        raise MeshError('bad_wall_normal', f'{strength!r} ∉ [0, 1]')
    if strength == 0.0 or len(x) < 4:
        return None
    s = strength * 0.5 * np.gradient(rw, x) * rw
    last = len(x) - 1 if fixed_from is None else int(fixed_from)
    first = int(fixed_to)
    s[:first + 1] = 0.0
    s[last:] = 0.0
    dx = np.diff(x)
    base = float(np.maximum(dx[1:] / dx[:-1], dx[:-1] / dx[1:]).max())
    limit = max(growth, base * 1.02)

    def smooth_enough():
        d = dx + np.diff(s)
        return d.min() > 0.0 and max((d[1:] / d[:-1]).max(),
                                     (d[:-1] / d[1:]).max()) <= limit
    for _ in range(20000):
        if smooth_enough():
            return s
        s[first + 1:last] += 0.25 * (s[first + 2:last + 1]
                                     - 2.0 * s[first + 1:last]
                                     + s[first:last - 1])
    # İnce eksen aralığında açık adım istasyon sayısının karesiyle uzar:
    # aynı yayınım denklemi örtük, büyüyen adımla (üç köşegenli) sürdürülür.
    from scipy.linalg import solve_banded
    m = last - first - 1
    for step in np.geomspace(1e3, 1e8, 26):
        band = np.full((3, m), -step)
        band[1] = 1.0 + 2.0 * step
        s[first + 1:last] = solve_banded((1, 1), band, s[first + 1:last])
        if smooth_enough():
            return s
    raise MeshError('wall_normal_failed', 'kayma yumuşatması yakınsamadı')


def resolve_sizes(contour, n_core, h_inlet=None, h_throat=None, h_exit=None,
                  h_max=None):
    """Verilmeyen eksen boyları: o kesitin çeyrek yayı / n_core (eş boyutlu)."""
    r = contour[:, 1]

    def iso(rr):
        return QUARTER * float(rr) / n_core
    sizes = {'h_inlet': h_inlet or iso(r[0]), 'h_throat': h_throat or iso(r.min()),
             'h_exit': h_exit or iso(r[-1])}
    sizes['h_max'] = h_max or max(iso(r.max()), *sizes.values())
    for k, v in sizes.items():
        if not (math.isfinite(v) and v > 0):
            raise MeshError('bad_spacing', f'{k} = {v!r}')
    return sizes


def _half_cells(n_core):
    if (not isinstance(n_core, (int, np.integer)) or isinstance(n_core, bool)
            or n_core < 4 or n_core % 2):
        raise MeshError('bad_cell_count',
                        f'n_core = {n_core!r}; 4 ya da büyük çift sayı')
    return int(n_core) // 2


def _normal_thickness(x, rw, d0, shift):
    """İlk düğümün duvara dik uzaklığı [en küçük, en büyük] (istasyon başına).

    Düğüm (x + kayma·(1 − (1 − d/r_w)²), r_w − d); duvar yerel teğetle doğru.
    """
    t = np.gradient(rw, x)
    dx = 0.0 if shift is None else shift * (1.0 - (1.0 - d0 / rw) ** 2)
    n = (d0 + t * dx) / np.sqrt(1.0 + t * t)
    return [float(n.min()), float(n.max())]


def duct_mesh(x, rw, *, n_core=16, n_radial=None, first_cell=None,
              core_fraction=CORE_FRACTION, growth=GROWTH_TARGET, sector=None,
              shift=None, wall=('wall', 'slip_wall'),
              inlet=('inlet', 'inlet_total'),
              outlet=('outlet', 'outlet_pressure'), name='nozzle', meta=None):
    """Verilen istasyonlarda (x, r_w) daire kesitli kanal ağı (denetlenmemiş)."""
    n = _half_cells(n_core)
    x, rw = np.asarray(x, float), np.asarray(rw, float)
    if (x.ndim != 1 or x.shape != rw.shape or x.size < 2
            or not np.isfinite(x).all() or not np.isfinite(rw).all()
            or not (np.diff(x) > 0).all() or not (rw > 0).all()):
        raise MeshError('bad_stations', 'x kesin artan, r_w pozitif olmalı')
    wedges, angle = (None, QUARTER) if sector is None else sector_wedges(sector)
    sec = disc_section(n, core_fraction, angle)
    nr, d0 = disc_spacing(sec, rw, first_cell, n_radial, growth)
    radii, g = disc_radii(sec, rw, d0, nr)
    blocks = disc_blocks(name, x, rw, sec, radii, shift=shift, wedges=wedges)
    if sector is not None:
        weld(blocks)
    tags = {}
    for b in blocks:
        tags[(b['name'], 'i-')] = inlet
        tags[(b['name'], 'i+')] = outlet
        if '_core' not in b['name']:
            tags[(b['name'], 'j+')] = wall
    m = {'topology': 'butterfly-OH' if sector is None else 'kite-OH-sector',
         'n_core': int(n_core), 'n_radial': nr, 'n_axial': len(x) - 1,
         'core_fraction': float(core_fraction),
         'first_cell_m': [float(d0.min()), float(d0.max())],
         'first_cell_definition': 'yarıçap yönünde; duvara dik kalınlık ayrıca '
                                  'first_cell_normal_m (y⁺ bundan hesaplanır)',
         'first_cell_normal_m': _normal_thickness(x, rw, d0, shift),
         'radial_growth_max': float(np.exp(np.abs(g)).max()),
         'sector': None if sector is None else int(sector)}
    m.update(meta or {})
    # N = 1 "sektör" kapalı çevredir: periyodik yüzü yoktur.
    rot = None if sector in (None, 1) else 360.0 / sector
    return assemble(blocks, tags, rotation_deg=rot, meta=m)


def nozzle_mesh(contour, *, n_core=32, n_radial=None, first_cell=None,
                core_fraction=CORE_FRACTION, growth=GROWTH_TARGET,
                growth_axial=GROWTH_AXIAL, h_inlet=None, h_throat=None, h_exit=None, h_max=None,
                wall_normal=WALL_NORMAL, sector=None, wall=('wall', 'slip_wall'),
                inlet=('inlet', 'inlet_total'),
                outlet=('outlet', 'outlet_pressure'), check=True, limits=None):
    """HRMA konturundan nozul ağı.

    n_core: çeyrek çevredeki (= çekirdek kenarındaki) hücre sayısı, çift.
    first_cell: duvarda ilk hücre boyu [m]; sayı ya da None (eş boyutlu ağ).
    sector: None tam çevre; N ≥ 2 → 2π/N periyodik sektör.
    wall_normal: 0 düzlem istasyon; 1 duvara dik istasyon yüzeyi
        (:func:`wall_shift`; giriş ve çıkış hep düzlem).
    Ağ yakınsama ailesi: n_core × 2, bütün h_* / 2, first_cell / 2 ve iki
    büyümenin KAREKÖKÜ (büyüme sabit kalırsa aile orantılı incelmez).
    check: değişmezler + kalite kapısı (``quality.gate``); ``limits`` eşikleri
        değiştirir (ör. çok ince duvar hücresinde ``aspect_clustered``).
    """
    contour = check_contour(contour)
    _half_cells(n_core)
    sizes = resolve_sizes(contour, n_core, h_inlet, h_throat, h_exit, h_max)
    x, rw, it = axial_stations(contour, growth=growth_axial, **sizes)
    mesh = duct_mesh(x, rw, n_core=n_core, n_radial=n_radial,
                     first_cell=first_cell, core_fraction=core_fraction,
                     growth=growth, sector=sector, wall=wall, inlet=inlet,
                     outlet=outlet, shift=wall_shift(x, rw, wall_normal),
                     meta=dict(sizes, throat_index=it, x_throat_m=float(x[it]),
                               r_throat_m=float(rw[it]),
                               wall_normal=float(wall_normal)))
    if check:
        from .quality import gate
        mesh['meta']['validation'] = validate(mesh)
        gate(mesh, clustered=first_cell is not None, limits=limits)
    return mesh

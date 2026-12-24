# -*- coding: utf-8 -*-
"""Nozul + dudak + ortam ağları: tek serbest jet ve N nozullu demet.

Tek jet (18 blok): nozul 5, aynı kesitin aşağı akış uzantısı (jet) 5, dudaktan
uzak sınıra halka 4 (aşağı akış) + 4 (nozul gövdesinin yanı). Aşağı akış
halkası nozulun iç yarıçapında başlar; ``i−`` yüzünün iç kuşağı dudak alnı
(duvar), dışı yan halkaya arayüzdür (kısmi yüz: sözleşmenin ``range``'i).

Demet kesiti (2π/N'lik dilim, nozul dilimin ortasında): nozul dairesinin
çevresinde nozul merkezinden çıkan ışınlarla dört blok (dışa, iki yana, içe),
ortada dilim ışınını ortalayan uçurtma, büyük boşlukta halka ile uçurtma
arasında ara blok, dışarıda uzak sınıra tek halka. Halkanın ilk hücresi çevre
boyunca değişir (dar aralıkta küçük); ara blok katman sayısını da değiştirir.
Blok köşeleri dilim ışını üstünde iki noktadadır: Q1 (dışta) ve Q3 (içte);
köşede buluşan bloklar açıyı eşit böler. Düzen aranır (:class:`_Clover`), dış
halkanın satırları eliptik yumuşatılır. Dilimler tam çevreye döndürülür ya da
tek dilim periyodik arayüzle kapanır (``periodic``).
"""

from __future__ import annotations

import math

import numpy as np

from .mesh3d import MeshError, assemble, make_block, rotate_x, validate
from .nozzle_mesh import (CORE_FRACTION, GROWTH_AXIAL, GROWTH_TARGET,
                          QUARTER, WALL_NORMAL, _half_cells,
                          _stack, axial_stations, best_count, check_contour,
                          disc_blocks, disc_radii, disc_section, disc_spacing,
                          graded_count, resolve_sizes, segment_nodes,
                          smooth_layers, wall_shift, weld)
from .nozzle_mesh import CREST, GROWTH_LIMIT, _log_sum_layers

WALL_IN = ('nozzle_wall', 'slip_wall')
WALL_OUT = ('outer_wall', 'slip_wall')
LIP = ('lip', 'slip_wall')
INLET = ('inlet', 'inlet_total')
FAR = ('farfield', 'farfield')
UP = ('upstream', 'farfield')
BASE = ('base_plate', 'slip_wall')
OUT = ('outlet', 'outlet_pressure')
#: Demette eksen hücresi / en ince dudak-aralık hücresi (en-boy kapısı 10).
AXIAL_OVER_WALL = 7.0
#: Uzak bölgede en uzun kenar / eksen hücresi hedefi (en-boy kapısı 10; hücre
#: çarpıklığına ve yuvarlamaya %25 pay).
FAR_ASPECT = 7.5
#: Uzak bölgede istenen ışınsal hücre / yarıçap: büyüme yarıçapla eşitlenir
#: (Δr ∝ r, log-kutupsal ağ), sabit oranla artmaz.
FAR_RATE = 0.08
#: Çıkış yüzünün uzak sınıra doğru açılma eğimi, üst sınır (35°).
FLARE_SLOPE = 0.7
#: Eksen istasyonlarının uzak sınıra açılması bu payda düzgün başlar.
FLARE_START = 0.3
#: Demette dış halkanın ışınsal büyüme hedefi (eşik 1,2): hücrelerin ~%40'ı
#: bu halkadadır.
FAR_GROWTH = 1.17
#: Dış halkada bu puanın altı eşit sayılır, katmanı az olan seçilir.
FAR_GOOD = 0.95


class FarPlan:
    """Uzak bölgede üç yöndeki hücre boyunun birlikte büyümesi.

    O-tipi ağda enine hücre yarıçapla büyür; eksen hücresi jetinkine sabit
    kalırsa en-boy da yarıçapla büyür. Eksen hücresi uzak sınırda ``dx``e
    açılır: hücre sayısı sabit olduğundan çıkış ve giriş yüzeyleri uzak sınıra
    doğru yayılır (eğim ≤ FLARE_SLOPE; düzlem değildirler). Bunun yetmediği
    yerde ışınsal hücre küçülür: :meth:`limit`.

    r_near: açılmanın başladığı yarıçap; ``cross``: uzak sınırdaki enine hücre.
    """

    def __init__(self, x_up, x_down, r_near, far, cross):
        n, L = len(x_down) - 1, float(x_down[-1] - x_down[0])
        self.r_near, self.reach = float(r_near), float(far - r_near)
        run = self.reach * (1.0 - 0.5 * FLARE_START)
        lean = math.hypot(1.0, FLARE_SLOPE)
        want = max(cross, FAR_RATE * far * lean) / FAR_ASPECT
        self.dx = max(L / n, min(want, (L + FLARE_SLOPE * run) / n))
        self.extra = n * self.dx - L                  # çıkış yüzünün açılması
        self.lean = math.hypot(1.0, self.extra / run)
        self.dx0 = float(min(np.diff(x_down).min(), np.diff(x_up).min()))
        self.up = float(x_up[-1]) - self.dx * np.arange(len(x_up) - 1, -1, -1.0)
        self.down = float(x_down[0]) + self.dx * np.arange(n + 1.0)

    def limit(self, r):
        """Yarıçap r'de ışınsal hücre tavanı (açılan yüzde kenar uzar)."""
        w = _open_up((r - self.r_near) / self.reach)
        return FAR_ASPECT * ((1.0 - w) * self.dx0 + w * self.dx) / self.lean

    def edges(self, r):
        """Çıkış yüzündeki ışınsal kenar boyları (…, q); r (…, q+1)."""
        w = _open_up((r - self.r_near) / self.reach)
        return np.hypot(np.diff(r, axis=-1), self.extra * np.diff(w, axis=-1))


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


def outer_radii(r_in, thickness, far, d_in, n_lip, growth, plan):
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
    outer = _fan_layers(far - r_out, lip[:, -1] - lip[:, -2], growth,
                        plan.limit, float(r_out[0]))
    a = r_in[:, None] + lip
    b = r_out[:, None] + outer
    out = np.concatenate([a, b[:, 1:]], axis=1)
    out[:, 0], out[:, n_lip], out[:, -1] = r_in, r_out, far
    return out, int(n_lip)


def _open_up(t):
    """0 … 1 geçiş: eğimi sıfırdan başlar, t = FLARE_START'tan sonra sabittir.

    Doğrusal kısımda kayma her ışınsal kenarı aynı oranda uzatır, komşu oranı
    değişmez; S biçimli geçişte (3t² − 2t³) eğim ortada 1,5'e çıkıyordu.
    """
    t, a = np.clip(t, 0.0, 1.0), FLARE_START
    return np.where(t < a, t * t / (2.0 * a), t - 0.5 * a) / (1.0 - 0.5 * a)


def relaxed_x(x, r, r_near, far, even):
    """Eksen istasyonları uzak sınıra doğru ``even``e açılır (nx, nr).

    Çıkış düzlemi (x ile even'in ortak ucu) düzlem kalır; öteki uç açılır.
    """
    w = _open_up((r - r_near[:, None]) / (far - r_near[:, None]))
    return x[:, None] + w * (even - x)[:, None]


def _nozzle_part(contour, n_core, growth, growth_axial, first_cell, sizes,
                 core_fraction, wall_normal, wedge=QUARTER):
    contour = check_contour(contour)
    n = _half_cells(n_core)
    sizes = resolve_sizes(contour, n_core, **sizes)
    x, rw, it = axial_stations(contour, growth=growth_axial, **sizes)
    sec = disc_section(n, core_fraction, wedge)
    return contour, x, rw, it, sizes, sec


def _lip_thickness(given, first_cell):
    """Dudak kalınlığı zorunludur (karar 23 Ara 2026: CAD'deki çıkış et
    kalınlığı); verilmezse ağ kendi kalınlığını uydurmaz, reddeder."""
    if given is None:
        raise MeshError('lip_thickness_required',
                        'lip_thickness [m] verilmeli: CAD\'deki nozul çıkış et '
                        'kalınlığı')
    if first_cell is not None:
        _positive(first_cell=first_cell)              # jette istasyon dizisi yok
    _positive(lip_thickness=given)
    return float(given)


def _wall_cells(first_cell, sec, rs, r_exit, t):
    """Duvar hücresi dizisi (istasyon) ya da None (çekirdek hücresi boyu).

    İnce dudakta (t < 4 hücre) alın eşit bölünür; nozulun duvar hücresi tam
    dudak hücresine iner, yoksa dudak köşesinde boy sıçrar.
    """
    if first_cell is not None:
        return np.full(rs.shape, float(first_cell))
    ratio = t / (float(np.mean(sec['gap'])) * r_exit)
    if ratio >= 4.0:
        return None
    return rs * (t / max(2, math.ceil(ratio - 1e-9)) / r_exit)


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
    eksenden). lip_thickness [m]: ZORUNLU, çıkıştaki et kalınlığı (CAD).
    spread_deg: jet ızgarasının
    açılması (kayma tabakasını izlesin diye), 0 düz. h_jet: aşağı akışta en
    büyük eksen hücresi [m]; None: çıkıştaki enine hücre boyunun iki katı.
    """
    contour, x, rw, it, sizes, sec = _nozzle_part(
        contour, n_core, growth, growth_axial, first_cell,
        dict(h_inlet=h_inlet, h_throat=h_throat, h_exit=h_exit, h_max=h_max),
        core_fraction, wall_normal)
    re_ = float(rw[-1])
    de = 2.0 * re_
    t = _lip_thickness(lip_thickness, first_cell)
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
    fc = _wall_cells(first_cell, sec, rs, re_, t)
    if first_cell is not None:                 # açılan jette hücre de açılır
        fc = first_cell * np.concatenate([np.ones(len(rw)), rs[len(rw):] / re_])
    nr, d0 = disc_spacing(sec, rs, fc, None, growth, first_cell is None)
    radii, _ = disc_radii(sec, rs, d0, nr)
    ie = len(x)
    shift = wall_shift(xs, rs, wall_normal, fixed_from=ie - 1)
    shift = None if shift is None else shift[:ie]
    blocks = disc_blocks('nozzle', x, rw, sec, radii[:ie], shift=shift)
    blocks += disc_blocks('jet', x_down, rs[ie - 1:], sec, radii[ie - 1:])
    # --- halkalar
    r_in = rs[ie - 1:]
    plan = FarPlan(x_up, x_down, re_ + t, far, QUARTER * far / n_core)
    ring, n_lip = outer_radii(r_in, t * r_in / re_, far, d0[ie - 1:], n_lip,
                              growth, plan)
    cos, sin = _quarter_trig(sec)
    x_ring = relaxed_x(x_down, ring, ring[:, n_lip], far, plan.down)
    r_up = np.broadcast_to(ring[0, n_lip:], (len(x_up), ring.shape[1] - n_lip))
    x_side = relaxed_x(x_up, r_up, r_up[:, 0], far, plan.up)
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
        n_outer=ring.shape[1] - 1, exit_diameter_m=de, lip_thickness_m=t,
        jet_length_m=length, far_radius_m=far, x_exit_m=x_e,
        x_throat_m=float(x[it]), r_throat_m=float(rw[it]),
        core_fraction=float(core_fraction), wall_normal=float(wall_normal)))
    return _finish(mesh, check, first_cell,
                   _lip_limits(limits, sec, float(d0[ie - 1]), re_, first_cell))


def _lip_limits(limits, sec, d_exit, r_exit, first_cell):
    """İnce dudakta en-boy eşiği: ağ duvarda dudak yüzünden incelmişse.

    Kullanıcı sıkıştırma istemedi ama dudak (CAD kalınlığı) duvar hücresini
    çekirdek hücresinin 1/k'sına indirdi: ağ duvara k kat sıkıştırılmıştır.
    Eşik 10 yerine 10·k alınır (sıkıştırılmış ağın 1000'ini geçmez), yani
    incelmemiş hali 10'u geçen ağ yine reddedilir.
    """
    k = float(np.mean(sec['gap'])) * r_exit / d_exit
    if first_cell is not None or k <= 1.0:
        return limits
    return dict({'aspect': min(1000.0, 10.0 * k)}, **(limits or {}))


def _finish(mesh, check, first_cell, limits):
    if check:
        from .quality import gate
        mesh['meta']['validation'] = validate(mesh)
        gate(mesh, clustered=first_cell is not None, limits=limits)
    return mesh


# ------------------------------------------------------------------- demet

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


# ------------------------------------------------------------ yonca kesiti
#
# Bir dilimin (2π/N) üst yarısı kurulur, alt yarısı aynadır. Bloklar:
#   halka  : rim (r_o) → E eğrisi, m katman, 0 … π ışınları (nozul merkezinden)
#   dış    : E'nin dış parçası → uzak daire (ya da oda cidarı)
#   ara    : E'nin iç parçası → uçurtma kenarı (N ≥ 4'te; katman sayısı burada
#            değişir, dar ve geniş aralık aynı katmana zorlanmaz)
#   uçurtma: dilim ışınını ortalar
# E, dilim ışınında iki köşe yapar: Q1 (dışta) ve Q3 (içte). Köşelerde ışının
# bir yanında üç blok buluşur; eğrinin eğimi 180°'yi eşit bölecek biçimde
# seçilir (`_bend`), 60° ulaşılabilecek en büyük köşe açısıdır.

#: Köşe bloğu açısının arama aralığı [°] (dilim ışını ile nozul ışını).
CORNER_RANGE = (44.0, 78.0)
#: E eğrisinin üssü (x^p): küçük p yumuşak ama derin, büyük p sığ ama keskin.
BENDS = (2.0, 2.5, 3.0, 4.0, 5.0, 6.0)
#: Uçurtma kenarının dik uzaklığı / iç eğrinin eksene uzaklığı.
KITE_SHARE = (0.35, 0.45, 0.55, 0.65, 0.75)
#: Ara bloksuz düzende uçurtma aralığının çekilmesi ve son halka hücresinin
#: uçurtma hücresine oranı (arayüz eşiği 1,5).
KITE_PULL = (0.0, 0.15, 0.3)
KITE_BOW = (0.0, 5.0, 10.0, 15.0, 20.0)
END_SHARE = tuple((a, b) for b in (0.0, 0.5, 1.0)
                  for a in (1.0, 1 / 1.2, 1 / 1.4))
#: Bu puanın altındaki parça ayrıca iyileştirilmez.
GOOD = 0.85
#: Bu puanın üstünde (kapıya %3 kala) daha çok aday iyileştirilir.
TIGHT = 0.97
#: Uzak dairedeki açılar: 0 eşit aralık, 1 ışınsal (E'nin kutupsal açısı).
FAR_MIX = (0.0, 0.35, 0.7, 1.0)
#: Puanın paydaları: kapının kendi eşikleri (KABUL.md K7b) ve hedef açı.
ANGLE_GOAL, ANGLE_FLOOR = 60.0, 45.0


def _quad_angle(P):
    """2B bloğun en küçük köşe açısı [°]."""
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    e = [b - a, c - b, d - c, a - d]
    n = [np.sqrt((v * v).sum(-1)) for v in e]
    top = max(float((np.abs((e[q - 1] * e[q]).sum(-1))
                     / (n[q - 1] * n[q])).max()) for q in range(4))
    cross = (e[0][..., 0] * e[1][..., 1] - e[0][..., 1] * e[1][..., 0])
    if not (cross > 0).all() and not (cross < 0).all():
        return 0.0
    return math.degrees(math.acos(min(1.0, top)))


def _fan_angle(E, W):
    """E → W ışınlarının iki uçta (E ve W üstünde) en küçük kesişme açısı.

    Ara satırların açısı burada sayılmaz: onu :func:`_smooth_rows` belirler."""
    f = np.array([0.0, 0.03, 1.0])[:, None, None]
    F = E[None] + f * (W - E)[None]
    t, d = np.diff(F, axis=1), W - E
    n = np.sqrt((t * t).sum(-1))
    worst = 0.0
    for e in (d[:-1], d[1:]):
        c = np.abs((t * e[None]).sum(-1)) / (n * np.sqrt((e * e).sum(-1)))
        worst = max(worst, float(c.max()))
    return math.degrees(math.acos(min(1.0, worst)))


def _worst_ratio(a, b):
    r = a / b
    return float(np.maximum(r, 1.0 / r).max())


def _edge(P, axis):
    d = np.diff(P, axis=axis)
    return np.sqrt((d * d).sum(-1))


def _turn(E):
    """Eğrinin düğümlerinde en büyük dönme [rad]."""
    e = np.diff(E, axis=0)
    n = np.sqrt((e * e).sum(-1))
    c = (e[1:] * e[:-1]).sum(-1) / (n[1:] * n[:-1])
    return math.acos(max(-1.0, min(1.0, float(c.min()))))


def _score(angle=ANGLE_GOAL, along=1.0, cross=1.0, turn=0.0):
    """Eşiğine bölünmüş en kötü ölçü: 1 kapının tam üstüdür (dönme: K7f)."""
    return max(turn, (ANGLE_GOAL + 15.0 - angle) / (ANGLE_GOAL + 15.0 - ANGLE_FLOOR),
               (along - 1.0) / 0.2, (cross - 1.0) / 0.5)


def _thin(d, axial):
    """En-boy puanı: en ince katman ile eksen hücresi (kapı 10)."""
    return 0.0 if axial is None else axial / float(d.min()) / 9.5


def _ring_layers(m, L, d_prev):
    """Halka katmanları (ışın, m+1): önceki hücre ``d_prev``ten tek geometrik.

    ``Δ_i = d_prev·e^{g i}``, i = 1…m; g her ışında boydan çıkar. İlk hücre
    böylece çevre boyunca değişir: dar aralıkta küçülür, genişte büyür ve
    rime komşu oran da g'nin kendisidir (en küçük–en büyük çözüm).
    """
    return _log_sum_layers(np.full(L.shape + (m,), math.log(d_prev)),
                           np.arange(1.0, m + 1.0), L)


def _fan_layers(span, d0, growth, limit, r0, rows=None):
    """Dış halkanın katmanları (ışın, q+1): 0 … span, ilk hücre d0.

    Ortalama ışında hücre d0'dan ``growth`` ile büyür, ``limit(r)``i geçmez
    (r = r0 + uzaklık). Işınların d0'ı çevre boyunca 2–3 kat değişir; farkı
    bütün boya yayan dağılımda satırlar ortada birbirine göre kayar ve hücre
    çarpılır (açı 35°'ye iner): fark ilk birkaç katmanda söner.
    """
    L, d = (math.exp(float(np.log(v).mean())) for v in (span, d0))
    cells, at = [d], d
    while at < L and len(cells) < 2000:
        cells.append(min(cells[-1] * growth,
                         max(float(limit(r0 + at)), cells[-1] / growth)))
        at += cells[-1]
    if at - L > 0.5 * cells[-1]:
        cells.pop()
    ref = np.log(cells)
    q = len(ref)
    if q < 4:
        raise MeshError('far_radius_too_small', f'dış halkada {q} katman')
    a = np.log(d0)[:, None] - ref[0]
    i = np.arange(float(q))
    p = max(3.0, float(np.abs(a).max()) / math.log(1.03))
    base = ref + a * np.maximum(0.0, 1.0 - i / min(p, q - 1.0))
    crest = 1.0 - np.abs(2.0 * i / (q - 1.0) - 1.0) ** CREST
    return _log_sum_layers(base, crest, span)[0]


def _smooth_rows(E, W, t, half, sweeps=60, tol=1e-5):
    """Dış halkanın eliptik yumuşatması: satırlar kayar, ışınlar düz kalır.

    Köşede (Q1) E eğrisi dilim ışınıyla sivri uç yapar; katmanlar oradan aynı
    boyla çıkınca uç satır satır taşınır, hücre 35–45°'ye çarpılır. Winslow
    denklemi ``α r_ξξ + γ r_ηη = 0`` (β = 0: dik ağ) yalnız ışın doğrultusunda
    çözülür: düğüm ``E + s·d̂`` üstünde kayar, bilinmeyen s'dir. Uç böylece
    dolar. (İki bileşeni de serbest bırakan biçim denendi: E'nin düğüm aralığı
    doğal dağılımdan ayrı olduğu için açı 18°'ye indi.) Winslow'un makalesi
    okunmadı (KAYNAK DOĞRULANMADI); dayanak ölçümdür, kapı sonucu denetler. η ağırlıkları verilen
    katman boylarını tek boyutta aynen veren ayrık ağırlıklardır. s = 0 ve L
    sabit; iki yan ayna. Picard: metrikler dondurulur, sistem doğrudan çözülür.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import splu
    q, K = t.shape[1] - 1, len(E) - 1
    d = W - E
    L = np.sqrt((d * d).sum(-1))
    d = d / L[:, None]
    dj = np.exp(np.log(np.diff(t, axis=1)).mean(axis=0))
    wa = (2.0 * dj[1:] / (dj[1:] + dj[:-1]))[:, None]
    wb = 2.0 - wa
    cs, sn = math.cos(2 * half), math.sin(2 * half)
    lo, hi = np.diag([1.0, -1.0]), np.array([[cs, sn], [sn, -cs]])
    def pad(v):
        return np.concatenate([v[1:2] @ lo, v, v[-2:-1] @ hi])
    Eg, dg = pad(E), pad(d)
    left, right = (d * dg[:-2]).sum(-1), (d * dg[2:]).sum(-1)
    push = ((Eg[:-2] + Eg[2:] - 2.0 * E) * d).sum(-1)
    s = t.T.copy()                                          # (q+1, K+1)
    ident = np.arange((q - 1) * (K + 1)).reshape(q - 1, K + 1)
    nb_l = np.concatenate([[1], np.arange(K)])
    nb_r = np.concatenate([np.arange(1, K + 1), [K - 1]])
    for _ in range(sweeps):
        X = E + s[..., None] * d
        G = np.concatenate([X[:, 1:2] @ lo, X, X[:, -2:-1] @ hi], axis=1)
        rx = 0.5 * (G[1:-1, 2:] - G[1:-1, :-2])
        re = 0.5 * (s[2:] - s[:-2])
        al, ga = re * re, (rx * rx).sum(-1)
        # Dairesel satırın kendi eğriliği (r_ξξ·d̂ = −γ/r) sayılmaz: yoksa
        # büyüme her satırda Δr/r kadar artar, uzak hücre tavanı aşılır.
        rhs = al * (push + ga / np.sqrt((X[1:-1] ** 2).sum(-1)))
        rhs[-1] += ga[-1] * wb[-1] * L
        val = [ga * wa + ga * wb + 2.0 * al, -(ga * wa)[1:], -(ga * wb)[:-1],
               -al * left, -al * right]
        rows = [ident, ident[1:], ident[:-1], ident, ident]
        cols = [ident, ident[:-1], ident[1:], ident[:, nb_l], ident[:, nb_r]]
        A = coo_matrix((np.concatenate([v.ravel() for v in val]),
                        (np.concatenate([v.ravel() for v in rows]),
                         np.concatenate([v.ravel() for v in cols])))).tocsc()
        new = splu(A).solve(rhs.ravel()).reshape(q - 1, K + 1)
        move = float(np.abs(new - s[1:-1]).max())
        step, old = 1.0, s[1:-1].copy()
        while True:                                  # sıra bozulursa adımı yarıla
            s[1:-1] = old + step * (new - old)
            if (np.diff(s, axis=0) > 0).all():
                break
            step *= 0.5
            if step < 1e-3:
                return None
        if move <= tol * float(L.min()):
            break
    return s.T


def _smooth_fan(E, W, d0, half, growth, limit):
    """Eliptik satırlar, ilk katman d0'a oturtulmuş: (ışın, q+1) ya da None.

    Yumuşatma ilk hücreyi kendisi seçer (sivri uçta büyük, sırtta küçük);
    başlangıç dağılımının ilk hücresi, sonucun ortalaması d0'ınkine eşit olana
    dek ölçeklenir. Işın ışın kalan fark arayüz geçişidir (eşik 1,5).
    """
    span = np.sqrt(((W - E) ** 2).sum(-1))
    scale, out = 1.0, None
    r0 = float(np.hypot(*E.T).mean())
    for _ in range(6):
        t = _fan_layers(span, scale * d0, growth, limit, r0)
        s = _smooth_rows(E, W, t, half)
        if s is None:
            return out
        out = s
        off = float(np.log(s[:, 1] / d0).mean())
        if abs(off) < 0.05:
            break
        scale *= math.exp(-off)
    return out


def _growth_table(q, size=400):
    """ln(boy / önceki hücre) → tek geometriğin üssü g, q katman için."""
    g = np.linspace(-1.2, 1.2, size)
    return np.log(np.exp(np.outer(g, np.arange(1.0, q + 1.0))).sum(1)), g


GROWTH_TABLES = {q: _growth_table(q) for q in range(2, 49)}


def _free_count(span, d0, axial=None):
    """Uç hücresi serbest halkanın katman sayısı: (puan, q).

    En büyük komşu oranı ve (sıkıştırmasız ağda) en ince hücre birlikte
    puanlanır; %2 içinde eşit olanlardan az katmanlısı seçilir."""
    ratio, best = np.log(span / d0), (math.inf, 0)
    for q, (x, y) in GROWTH_TABLES.items():
        g = np.interp(ratio, x, y)
        v = max(_score(along=math.exp(float(np.abs(g).max()))),
                _thin(d0 * np.exp(np.minimum(g, g * q)), axial))
        if v < best[0] - 0.02:
            best = v, q
    return best


def _even_growth(span, d0, axial=None):
    """Uç hücresi serbest katmanlar (ışın başına tek geometrik, d0'dan)."""
    q = _free_count(span, d0, axial)[1]
    return _log_sum_layers(np.log(d0)[:, None] + np.zeros((len(d0), q)),
                           np.arange(1.0, q + 1.0), span)[0]


def _ease(s, d0, passes):
    """Katman boylarının logaritmasını ışın boyunca süzer (¼, ½, ¼).

    Halkanın son hücresi (d0) komşu sayılır; boy, tepe terimiyle korunur."""
    ln = np.log(np.diff(s, axis=1))
    q = ln.shape[1]
    a = np.log(d0)[:, None]
    for _ in range(passes):
        g = np.concatenate([a, ln, ln[:, -1:]], axis=1)
        ln = 0.25 * (g[:, :-2] + g[:, 2:]) + 0.5 * ln
    crest = 1.0 - np.abs(2.0 * np.arange(float(q)) / (q - 1.0) - 1.0) ** CREST
    return _log_sum_layers(ln, crest, s[:, -1])[0]


def _bend(th, s_corner, s_mid, corner, sharp=1.0):
    """E eğrisi ``s_mid + (s_corner − s_mid)·(θ/θ_c)^p``, θ = 0 … θ_c.

    p, köşede ışınla eğri arasındaki açı ``corner`` olacak biçimde seçilir
    (tan = s/s'), [2, 14] ile sınırlı: 2'nin altında θ = 0'da kırık olur,
    14'ün üstünde dönme köşedeki iki üç hücreye yığılır. ``sharp`` < 1:
    yükselmenin kalanı parabolle (x²) bütün yaya dağılır (cidar yakınken).
    """
    p = th[-1] * s_corner / (math.tan(corner) * (s_corner - s_mid))
    p = min(14.0, max(2.0, (p - 2.0 * (1.0 - sharp)) / sharp))
    x = th / th[-1]
    return s_mid + (s_corner - s_mid) * ((1.0 - sharp) * x * x + sharp * x ** p)


def _polar(r_c, s, th):
    return np.stack([r_c + s * np.cos(th), s * np.sin(th)], -1)


def _kite(half, side, pull=0.0):
    """Uçurtma: B → C kenarı ``side`` (n+1, 2), eksenden iki düz kenar.

    ``pull``: düz kenarda aralık ``u + pull·u(1 − u)``; kenara komşu hücre
    (1 − pull) katına iner (halkanın ince son hücresine yaklaşsın)."""
    n = len(side) - 1
    cs, sn = math.cos(2 * half), math.sin(2 * half)
    dc = np.stack([cs * side[:, 0] + sn * side[:, 1],
                   sn * side[:, 0] - cs * side[:, 1]], -1)   # komşunun eşi
    f = np.arange(n + 1.0) / n
    f = (f + pull * f * (1.0 - f))[:, None]
    P = _coons(f * side[0], dc, f * dc[0], side)
    return P, _edge(P[-2:], 0)[0]                      # B → C boyunca ilk hücre


def _first(t):
    return t[0]


def _pattern(f, x, steps, rounds):
    """Örüntü araması: her sayı sırayla ±adım, sonra adımlar yarıya."""
    x, steps, best = list(x), list(steps), f(x)
    for _ in range(rounds):
        for i in range(len(x)):
            for sign in (1.0, -1.0):
                y = list(x)
                y[i] += sign * steps[i]
                v = f(y)
                if v < best:
                    x, best = y, v
                    break
        steps = [0.7 * v for v in steps]
    return x


class _Clover:
    """Yonca kesitinin aranması; ``build`` seçilen düzenin yarım blokları."""

    def __init__(self, N, r_c, r_o, d_prev, n, far, *, d_far=None,
                 growth=GROWTH_TARGET, plan=None, axial=None, smooth=True,
                 open_far=True):
        self.axial, self.open_far = axial, open_far
        self.smooth, self.found = smooth, None
        self.N, self.r_c, self.r_o, self.d = N, r_c, r_o, d_prev
        self.far, self.d_far, self.growth, self.plan = far, d_far, growth, plan
        self.half = math.pi / N
        self.step, self.total = 0.25 * math.pi / n, 4 * n
        self.th = np.arange(self.total + 1) * self.step
        self.foot = min(self.total,
                        int(round((self.half + 0.5 * math.pi) / self.step)))
        self.gap = r_c * math.sin(self.half) - r_o      # komşuya yarı aralık
        self.room = far - r_c - r_o                     # uzak sınıra aralık

    # --- dilim ışını üstündeki parça
    def _line(self, k):
        return self.r_c * math.sin(self.half) / np.sin(self.th[k] - self.half)

    def _corners(self, sign):
        lo, hi = (math.radians(a) for a in CORNER_RANGE)
        b = self.half + (lo if sign > 0 else math.pi - hi)
        e = self.half + (hi if sign > 0 else math.pi - lo)
        a, c = (int(f(v / self.step)) for f, v in ((math.ceil, b), (math.floor, e)))
        return range(max(2, a), min(self.total - 2, c) + 1)

    def _rim_far(self, E, mix):
        phi = np.linspace(0.0, self.half, len(E))
        phi = phi + mix * (np.arctan2(E[:, 1], E[:, 0]) - phi)
        phi[0], phi[-1] = 0.0, self.half
        return self.far * np.stack([np.cos(phi), np.sin(phi)], -1)

    def _outer(self, k1, s_m, corner, sharp, mix):
        """Dış parça adayı: (puan, k1, s dizisi 0…foot, mix,
        (s_m, corner, sharp))."""
        s1 = self._line(k1)
        if (not self.r_o < s_m < min(0.985 * s1, self.r_o + 0.8 * self.room)
                or not 0.6 < corner < 1.5 or not 0.1 <= sharp <= 1.0):
            return None
        s = np.concatenate([_bend(self.th[:k1 + 1], s1, s_m, corner, sharp),
                            self._line(np.arange(k1 + 1, self.foot + 1))])
        E = _polar(self.r_c, s, self.th[:self.foot + 1])
        ring = np.stack([_polar(self.r_c, np.full(len(s), self.r_o),
                                self.th[:len(s)]), E])
        W = self._rim_far(E[:k1 + 1], mix)
        c, w = _edge(E[None], 1)[0], _edge(W[None], 1)[0]
        base = _score(min(_quad_angle(ring[:, :k1 + 1]), _quad_angle(ring[:, k1:]),
                          _fan_angle(E[:k1 + 1], W)),
                      cross=max(_worst_ratio(c[1:], c[:-1]),
                                _worst_ratio(w[1:], w[:-1])),
                      turn=_turn(E[:k1 + 1]) / (3.0 * self.step))
        return base, k1, s, mix, (s_m, corner, sharp)

    def outer(self):
        out = []
        for k1 in self._corners(+1):
            if k1 >= self.foot or np.hypot(*_polar(
                    self.r_c, np.array(self._line(k1)), self.th[k1])
                    ) >= self.far - 0.2 * self.room:
                continue
            corner = 0.5 * (math.pi - (self.th[k1] - self.half))
            goals = {self.r_o + c * self.gap for c in (.4, .6, .8, 1., 1.3, 1.7, 2.2)}
            if not self.open_far:
                goals = {self.r_o + c * self.room for c in (.35, .5, .65)}
            out += [self._outer(k1, s_m, corner, sharp, mix)
                    for s_m in sorted(goals) for mix in FAR_MIX[::1 if self.open_far
                                                                else 2]
                    for sharp in ((1.0,) if self.open_far else (1.0, 0.5))]
        return sorted((c for c in out if c), key=lambda t: t[0])

    def _inner(self, k3, mid, x, y):
        """İç parça adayı: (puan, k3, s dizisi foot…total, kenar, mid, çekme,
        (x, y)). Ara bloksuz (``mid`` yanlış): x bombe [°], y çekme; kenar
        θ = 0'a dik doğru ya da nozula doğru bombeli (Q3'te uçurtma açısı
        büyür, halkanın boyu eşitlenir). Ara bloklu: x iç eğrinin θ = π'deki
        yarıçapı, y uçurtma kenarının payı."""
        s3 = self._line(k3)
        th = math.pi - self.th[k3:]                        # Q3 → θ = π
        if mid:
            if not self.r_o < x < min(0.985 * s3, self.r_c - 0.1 * self.r_o):
                return None
            tail = _bend(th[::-1], s3, x, 0.5 * (self.th[k3] - self.half))[::-1]
        else:
            flat = math.atan2(1.0, math.tan(th[0]))         # ışın ⟷ doğru
            tilt = th[0] / (2.0 * math.tan(flat - math.radians(x)))
            tail = (s3 * math.cos(th[0]) / np.cos(th) if x == 0.0 else
                    s3 * (1.0 - tilt * (1.0 - (th / th[0]) ** 2)))
        s = np.concatenate([self._line(np.arange(self.foot, k3)), tail])
        if (s <= self.r_o * (1 + 1e-9)).any():
            return None
        th = self.th[self.foot:]
        E = _polar(self.r_c, s, th)
        E[-1, 1] = 0.0
        cut, n_in = k3 - self.foot, self.total - k3
        ring = np.stack([_polar(self.r_c, np.full(len(th), self.r_o), th), E])
        blocks = [ring[:, :cut + 1], ring[:, cut:]]
        if mid:
            r_p = y * (self.r_c - x)
            if r_p >= 0.9 * math.cos(self.half) * np.hypot(*E[cut]):
                return None
            side = np.stack([np.full(n_in + 1, r_p), r_p * math.tan(self.half)
                             * np.arange(n_in + 1.0) / n_in], -1)
            blocks.append(np.stack([E[cut:], side[::-1]]))
        else:
            side = E[cut:][::-1]
        pull = 0.0 if mid else y
        kite, gap = _kite(self.half, side, pull)
        blocks.append(kite)
        c, u, e = _edge(E[None], 1)[0], _edge(side[None], 1)[0], _edge(kite, 0)
        cross = max(_worst_ratio(c[1:], c[:-1]), _worst_ratio(u[1:], u[:-1]),
                    _worst_ratio(gap[1:], gap[:-1]))
        base = _score(min(map(_quad_angle, blocks)), cross=cross,
                      along=_worst_ratio(e[1:], e[:-1]),
                      turn=_turn(E[cut:]) / (3.0 * self.step))
        return base, k3, s, side, mid, pull, (x, y)

    def inner(self):
        out, T = [], self.total
        if self.N == 2:                       # dilim ışını 180°'ye kadar gider
            s = self.r_c / -np.cos(self.th[self.foot:])
            return [(0.0, T, s, None, False, 0.0, None)]
        for k3 in self._corners(-1):
            if k3 <= self.foot or T - k3 < 2:
                continue
            out += [self._inner(k3, False, bow, pull) for bow in KITE_BOW
                    for pull in KITE_PULL]
            out += [self._inner(k3, True, self.r_o + c * self.gap, share)
                    for c in (.4, .6, .8, 1., 1.3, 1.7, 2.2) for share in KITE_SHARE]
        return sorted((c for c in out if c), key=lambda t: t[0])

    # --- katmanlar
    def _outer_layers(self, m, s):
        lay, g = _ring_layers(m, s - self.r_o, self.d)
        return lay, float(np.exp(np.abs(g).max()))

    def _inner_layers(self, m, cand, share=(1.0, 0.0), limit=math.inf):
        """Halkanın iç parçası + ara blok; (halka, ara, büyüme, geçiş)."""
        _, k3, s, side, mid, pull, _ = cand
        L = s - self.r_o
        lay, g = _ring_layers(m, L, self.d)
        if float(np.exp(np.abs(g).max())) >= limit:
            return None
        if side is None:
            return lay, None, float(np.exp(np.abs(g).max())), 1.0
        cut = k3 - self.foot
        gap = _kite(self.half, side, pull)[1][::-1]          # Q3 → θ = π sırası
        # Uçurtmanın hücre boyu θ = 0'da kırıklıdır (iki yarı kenar orada
        # birleşir); hedef onun çift (x²) uydurması, yoksa katman kırılır.
        x, ln = np.linspace(1.0, 0.0, len(gap)), np.log(gap)
        rise = float(ln[0] - ln[-1])
        part, lean = share
        goal = part * np.exp(ln[-1] + rise * (
            lean * x * x + 0.5 * (x - lean * x * x).max()))
        cross = _worst_ratio(gap, goal)
        if not mid:
            w = np.clip(np.arange(len(L)) / cut, 0.0, 1.0)
            w = w * w * (3.0 - 2.0 * w)
            last = lay[:, -1] - lay[:, -2]
            end = np.concatenate([np.full(cut, goal[0]), goal])
            # Rimdeki hücre (d) dizinin sıfırıncı üyesidir: ilk halka hücresi
            # sabit değil, boy ile son hücrenin gerektirdiği kadar küçülür.
            u = np.arange(1.0, m + 1.0) / m
            base = ((1.0 - u) * math.log(self.d)
                    + u * ((1 - w) * np.log(last) + w * np.log(end))[:, None])
            lay, _ = _log_sum_layers(base, 1.0 - np.abs(2.0 * u - 1.0) ** CREST, L)
            d = np.diff(lay, axis=1)
            d = np.concatenate([np.full((len(L), 1), self.d), d], axis=1)
            return lay, None, _worst_ratio(d[:, 1:], d[:, :-1]), cross
        E = _polar(self.r_c, s, self.th[self.foot:])[cut:]
        E[-1, 1] = 0.0
        span = np.sqrt(((E - side[::-1]) ** 2).sum(-1))
        d0 = np.diff(lay[cut:], axis=1)[:, -1]
        best = None
        first = graded_count(span, d0, goal, GROWTH_LIMIT)
        for q in range(max(3, first - 2), max(3, first) + 25):
            if (d0 + goal >= span).any():
                break
            t, _ = smooth_layers(q, span, d0, goal)
            d = np.diff(t, axis=1)
            u = _worst_ratio(d[:, 1:], d[:, :-1])
            if best is None or u < best[1]:
                best = (t, u)
            elif u > best[1] + 0.02:
                break
            if u <= FAR_GROWTH:
                break
        if best is None:
            return None
        return lay, best[0], max(float(np.exp(np.abs(g).max())), best[1]), cross

    def _rate_outer(self, m, c):
        if c is None:
            return math.inf
        lay, g = self._outer_layers(m, c[2])
        if not self.open_far and self.d_far is None:
            k = slice(0, c[1] + 1)
            E = _polar(self.r_c, c[2][k], self.th[k])
            span = np.sqrt(((self._rim_far(E, c[3]) - E) ** 2).sum(-1))
            g = max(g, 1.0 + 0.2 * _free_count(
                span, lay[k, -1] - lay[k, -2], self.axial)[0])
        return max(c[0], _score(along=g), _thin(np.diff(lay, axis=1), self.axial))

    def _rate_inner(self, m, c, share, top=math.inf):
        if c is None or c[0] >= top:
            return math.inf
        try:
            q = self._inner_layers(m, c, share, 1.0 + 0.2 * top)
        except MeshError:
            q = None
        return (math.inf if q is None
                else max(c[0], _score(along=q[2], cross=q[3]),
                         _thin(np.diff(q[0], axis=1), self.axial)))

    def search(self, deep=1, near=None):
        """Katman sayısı m ortak; dış ve iç parça ayrı ayrı en iyilenir.

        Önce seyrek tarama, sonra eşiğe yakın kalan parçada sürekli sayıların
        (eğri yarıçapı, köşe açısı, bombe, çekme, pay) örüntü araması.
        ``deep``: iyileştirilen en iyi aday sayısı; ``near``: yalnız bu
        katman sayısının iki yanı."""
        if self.found is None:                 # d'den bağımsız: bir kez
            self.found = self.outer(), self.inner()
        outs, ins = self.found
        if not outs or not ins:
            return None
        best = None
        lo = max(2, int(math.ceil(math.log1p(0.2 * self.gap / self.d) / math.log(1.2))))
        for m in (range(lo, lo + 14) if near is None else
                  range(max(2, near - 1), near + 2)):
            top = math.inf if best is None else best[0]
            a, b = [], []                          # en iyi ``deep`` aday
            for c in outs:
                if c[0] >= min(1.4 * top, a[-1][0] if len(a) == deep else math.inf):
                    break
                a = sorted(a + [(self._rate_outer(m, c), c)], key=_first)[:deep]
            if not a or a[0][0] >= 1.4 * top:
                continue
            for c in ins:
                worst = min(1.4 * top, b[-1][0] if len(b) == deep else math.inf)
                if c[0] >= worst:
                    break
                for share in END_SHARE if c[3] is not None and not c[4] else (
                        (1.0, 0.0),):
                    v = self._rate_inner(m, c, share, worst)
                    if v < worst:
                        b = sorted(b + [(v, c, share)], key=_first)[:deep]
                        worst = min(1.4 * top, b[-1][0] if len(b) == deep
                                    else math.inf)
            if not b:
                continue
            if a[0][0] > GOOD:
                a = [self._refine_outer(m, q, 3 + deep) for q in a]
            if b[0][0] > GOOD and b[0][1][3] is not None:
                b = [self._refine_inner(m, q, 3 + deep) for q in b]
            a, b = min(a, key=_first), min(b, key=_first)
            if max(a[0], b[0]) < top:
                best = (max(a[0], b[0]), m, a[1], b[1], b[2])
        return best

    def _refine_outer(self, m, a, rounds):
        k1, mix = a[1][1], a[1][3]
        x = _pattern(lambda v: self._rate_outer(m, self._outer(k1, *v, mix)),
                     a[1][4], (0.2 * self.gap, 0.08, 0.2), rounds)
        c = self._outer(k1, *x, mix)
        return self._rate_outer(m, c), c

    def _refine_inner(self, m, b, rounds):
        _, c, share = b
        k3, mid = c[1], c[4]
        x = _pattern(lambda v: self._rate_inner(
            m, self._inner(k3, mid, v[0], v[1]), (v[2], v[3])), c[6] + share,
            (0.2 * self.gap if mid else 2.5, 0.05 if mid else 0.07, 0.08, 0.25), rounds)
        c = self._inner(k3, mid, x[0], x[1])
        return self._rate_inner(m, c, (x[2], x[3])), c, (x[2], x[3])

    def build(self, rim, best=None):
        """Seçilen düzenin blokları {ad: (nj+1, nk+1, 2)}, dilim çerçevesi.

        ``rim``: halkaya kendi katmanlarıyla giren iç yarıçaplar [r₀, …, r_o]
        (dudak); dudak yoksa [r_o]."""
        best = best or self.search()
        if best is None:
            raise MeshError('cluster_too_coarse',
                            'dilim kesiti kurulamıyor; n_core artırın')
        self.score, m, (_, k1, s_out, mix, _), pick, share = best
        _, k3, s_in, side, mid, pull, _ = pick
        a = self._outer_layers(m, s_out)[0]
        b, ara, _, _ = self._inner_layers(m, pick, share)
        lay = np.concatenate([a, b[1:]])
        if self.foot == self.total:                      # N = 2
            lay = a
        r = np.concatenate([np.broadcast_to(np.asarray(rim)[:-1],
                                            (len(lay), len(rim) - 1)),
                            self.r_o + lay], axis=1).T    # (yarıçap, ışın)
        P = np.stack([self.r_c + r * np.cos(self.th), r * np.sin(self.th)], -1)
        P[:, 0, 1] = P[:, -1, 1] = 0.0
        flip = np.array([1.0, -1.0])
        whole = np.concatenate([P[:, :0:-1] * flip, P], axis=1)   # −π … π
        c, T = self.total, self.total
        out = {'ring_out': whole[:, c - k1:c + k1 + 1],
               'ring_up': whole[:, c + k1:c + k3 + 1],
               'ring_dn': whole[:, c - k3:c - k1 + 1]}
        if k3 < T:
            out['ring_in'] = np.concatenate([P[:, k3:], P[:, T - 1:k3 - 1:-1] * flip], 1)
            out['kite'] = _kite(self.half, side, pull)[0]
        if mid:
            E, D = P[-1, k3:], side[::-1]
            f = (ara / ara[:, -1:]).T[..., None]
            M = E + f * (D - E)
            M[-1], M[:, -1, 1] = D, 0.0
            out['mid'] = np.concatenate([M, M[:, -2::-1] * flip], 1)
        # --- dış halka: E → uzak daire / cidar
        E, d0 = P[-1, :k1 + 1], a[:k1 + 1, -1] - a[:k1 + 1, -2]
        W = self._rim_far(E, mix)
        span = np.sqrt(((W - E) ** 2).sum(-1))
        limit = self.plan.limit if self.plan else (
            lambda r: np.full(np.shape(r), math.inf))
        if self.open_far:
            t = _fan_layers(span, d0, FAR_GROWTH, limit,
                            float(np.hypot(*E.T).mean()))
        elif self.d_far is not None:           # cidarda sıkıştırma: en kötü ışın
            end = np.full(span.shape, float(self.d_far))
            t = smooth_layers(best_count(span[:, None], d0[:, None], end[:, None],
                                         self.growth), span, d0, end)[0]
        else:                                  # cidar yakın, uç hücre serbest
            t = _even_growth(span, d0, self.axial)
        def place(t):
            F = E + (t / span[:, None]).T[..., None] * (W - E)
            F[-1], F[:, 0, 1] = W, 0.0
            return F
        # Yumuşatma açıyı açar ama kimi ışında büyümeyi artırır: süzme sayısı
        # ve taban büyümesi aynı puanla seçilir; eşitte az katman.
        def rate(t):
            d = np.diff(t, axis=1)
            a = _quad_angle(place(t))
            v = _score(a, _worst_ratio(d[:, 1:], d[:, :-1]),
                       _worst_ratio(d[:, 0], d0))
            if self.plan:                           # en-boy: tavanın payı %25
                r = np.hypot(*E.T)[:, None] + t
                e = self.plan.edges(r)
                v = max(v, 0.8 * float((d / limit(r[:, 1:])).max()),
                        _score(along=_worst_ratio(e[:, 1:], e[:, :-1])))
            return (max(v, FAR_GOOD), t.shape[1]), a
        pick, self.angle_before = rate(t)
        self.angle_after, self.far_score = self.angle_before, pick[0]
        r0 = float(np.hypot(*E.T).mean())
        for part in (1.0, 0.9, 0.8, 0.6, 0.4) if self.open_far else ():
            g = 1.0 + part * (FAR_GROWTH - 1.0)
            plain = _fan_layers(span, d0, g, limit, r0)
            smooth = (_smooth_fan(E, W, d0, self.half, g, limit)
                      if self.smooth else None)
            for u in [plain] + ([] if smooth is None else [
                    _ease(smooth, d0, k) for k in (0, 1, 2, 4, 8, 16, 32)]):
                v, a = rate(u)
                if v < pick and (a >= self.angle_before or pick[0] > 1.0):
                    t, pick, self.angle_after = u, v, a
                    self.far_score = v[0]
        F = place(t)
        out['far'] = np.concatenate([F[:, :0:-1] * flip, F], 1)
        self.k1, self.k3, self.m, self.mid = k1, k3, m, mid
        return out


#: Dudağın dış kenarındaki hücrenin eğimi (kapıya sığmayan dizilimde denenir).
LIP_LEAN = (1.0, 1.1, 1.19, 0.9)


def _lean_rim(rim, lean):
    """Dudak düğümlerini dışa doğru eğer: hücre oranı ``lean`` ile çarpılır."""
    if lean == 1.0 or len(rim) < 3:
        return rim
    d = np.diff(rim) * lean ** np.arange(len(rim) - 1.0)
    out = rim[0] + (rim[-1] - rim[0]) * np.concatenate([[0.0], np.cumsum(d)]) / d.sum()
    out[-1] = rim[-1]
    return out


def cluster_section(n_nozzle, ring_radius, sec, rim, d_rim, far,
                    growth=GROWTH_TARGET, plan=None, d_far=None,
                    axial=None, open_far=True):
    """Demet kesitinin nozul DIŞINDAKİ 2B blokları (dilim çerçevesi).

    ``rim``: daire kenarından başlayan dudak düğümleri, [r_disc, …, r_o];
    dudak yoksa [r_disc]. ``d_rim``: rimin hemen içindeki hücre. ``d_far``:
    dış sınır duvarsa oradaki ilk hücre; ``open_far`` yanlışsa dış sınır yakın
    bir cidardır (hücre orada büyümez, serbest kalır). ``axial``: en büyük eksen hücresi
    (sıkıştırmasız ağda en-boy kapısı için). Dönen {ad: (nj+1, nk+1, 2)} ve arama
    kaydı; ``ring_*`` blokları dudağı içerir (j = 0 dairede).
    """
    N = n_nozzle
    if (not isinstance(N, (int, np.integer)) or isinstance(N, bool)
            or not 2 <= N <= 8):
        raise MeshError('bad_cluster', f'N = {n_nozzle!r}; 2…8 desteklenir')
    half, r_c = math.pi / N, float(ring_radius)
    r_o = float(rim[-1])
    if r_c * math.sin(half) <= r_o or r_c <= r_o:
        raise MeshError('cluster_nozzles_overlap',
                        f'komşu merkezler {2 * r_c * math.sin(half):g} m,'
                        f' dış çap {2 * r_o:g} m')
    clover = _Clover(int(N), r_c, r_o, float(d_rim), sec['n'], float(far),
                     growth=growth, plan=plan, d_far=d_far, axial=axial,
                     open_far=open_far)
    best, nodes = clover.search(), np.asarray(rim, float)
    if best is not None and best[0] > TIGHT:      # kapıya yakın: derin arama
        for lean in LIP_LEAN if len(rim) > 2 else (1.0,):
            trial = _lean_rim(np.asarray(rim, float), lean)
            old, clover.d = clover.d, (clover.d if len(rim) < 2 else
                                       float(trial[-1] - trial[-2]))
            got = clover.search(deep=4, near=best[1])
            if got is not None and got[0] < best[0]:
                best, nodes = got, trial
            else:
                clover.d = old
            if best[0] <= TIGHT:
                break
    blocks = clover.build(nodes, best)
    return blocks, {'section_score': clover.score, 'ring_layers': clover.m,
                    'mid_layers': (blocks['mid'].shape[0] - 1
                                   if clover.mid else 0),
                    'far_angle_before_deg': clover.angle_before,
                    'far_angle_deg': clover.angle_after}


def extrude(section, x):
    """2B blok (nj+1, nk+1, 2) × istasyonlar; x (nx,) ya da (nx, nj+1, nk+1)."""
    x = np.asarray(x, float)
    if x.ndim == 1:
        x = x[:, None, None]
    y = np.broadcast_to(section[..., 0], (x.shape[0],) + section.shape[:2])
    z = np.broadcast_to(section[..., 1], y.shape)
    return _stack(np.broadcast_to(x, y.shape), y, z)


def _far_x(section, x, even):
    r = np.hypot(section[..., 0], section[..., 1])
    w = _open_up((r - r[0]) / (r[-1] - r[0]))
    return x[:, None, None] + w * (even - x)[:, None, None]


def cluster_mesh(contour, n_nozzle, *, spacing=1.5, n_core=24, first_cell=None,
                 lip_thickness=None, n_lip=None, jet_length=8.0,
                 far_radius=None, upstream=1.0, growth=GROWTH_TARGET,
                 growth_axial=GROWTH_AXIAL, core_fraction=CORE_FRACTION,
                 wall_normal=WALL_NORMAL, h_jet=None, h_inlet=None,
                 h_throat=None, h_exit=None, h_max=None, periodic=False,
                 base_plate=False, check=True, limits=None):
    """Bir çember üstünde N = 2…8 özdeş nozul + ortam (jet etkileşimi).

    spacing: komşu nozul eksenleri arası / çıkış çapı. lip_thickness [m]:
    ZORUNLU, çıkıştaki et kalınlığı (CAD). far_radius: D_e cinsinden, demet
    ekseninden; None → çember yarıçapı + 5 D_e.

    periodic: yalnız bir dilim (2π/N) kurulur; yanları ``rotation_deg =
    360/N``li arayüzdür. Dilim düzlem yüzlü bir kama değildir: bir nozulu ve
    onu saran blokları bütün, dilim ışınını ortalayan uçurtmayı bütün tutar
    (2π/N dönmenin temel bölgesi). Hiçbir blok kesilmez, düğümler tam çevrenin
    0. dilimiyle aynıdır. N katlı bakışımı olmayan akış (salınan demet) için
    tam çevre gerekir.

    base_plate: yan bölgenin nozullar arasındaki giriş yüzü (E eğrisinin içi)
    duvar olur (``base_plate`` yaması): nozulların bağlandığı taban levhası,
    çıkış düzleminin ``upstream`` D_e gerisinde. Yoksa o yüz uzak alandır.
    """
    contour, x, rw, it, sizes, sec = _nozzle_part(
        contour, n_core, growth, growth_axial, first_cell,
        dict(h_inlet=h_inlet, h_throat=h_throat, h_exit=h_exit, h_max=h_max),
        core_fraction, wall_normal)
    if (not isinstance(n_nozzle, (int, np.integer)) or isinstance(n_nozzle, bool)
            or not 2 <= n_nozzle <= 8):
        raise MeshError('bad_cluster', f'N = {n_nozzle!r}; 2…8 desteklenir')
    N = int(n_nozzle)
    re_ = float(rw[-1])
    de = 2.0 * re_
    t = _lip_thickness(lip_thickness, first_cell)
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
    if first_cell is None and h_jet is None:   # ince dudak: eksen hücresi de iner
        cap = min(cap, AXIAL_OVER_WALL * min(0.5 * t, 0.5 * (spacing - 1.0) * de - t))
    top = max(cap, h_e)
    x_e = float(x[-1])
    x_down = x_e + segment_nodes(jet_length * de, h_e, top, growth_axial, top)
    x_up = (x_e - segment_nodes(upstream * de, h_e, top, growth_axial, top))[::-1]
    x_up[-1] = x_e
    ie = len(x)
    xs = np.concatenate([x, x_down[1:]])
    rs = np.concatenate([rw, np.full(len(x_down) - 1, re_)])
    nr, d0 = disc_spacing(sec, rs, _wall_cells(first_cell, sec, rs, re_, t),
                          None, growth, first_cell is None)
    radii, _ = disc_radii(sec, rs, d0, nr)
    shift = wall_shift(xs, rs, wall_normal, fixed_from=ie - 1)
    shift = None if shift is None else shift[:ie]
    d_e = float(d0[-1])
    rim = re_ + lip_nodes(t, d_e, n_lip, growth)
    n_lip, d_lip = len(rim) - 1, float(rim[-1] - rim[-2])
    rim[0] = re_
    # Uzak dairede 2N·k₁ hücre vardır; k₁ ≈ 2,1·(n_core/2) (arama aralığı).
    plan = FarPlan(x_up, x_down, r_c + re_ + t, far,
                   math.pi * far / (1.05 * N * n_core))
    section, search = cluster_section(N, r_c, sec, rim, d_lip, far, growth,
                                      plan,
                                      axial=None if first_cell else top)
    centre = (r_c, 0.0)
    wedge = disc_blocks('nozzle', x, rw, sec, radii[:ie], shift=shift,
                        centre=centre)
    wedge += disc_blocks('jet', x_down, rs[ie - 1:], sec, radii[ie - 1:],
                         centre=centre)
    for name, P in section.items():
        if name == 'far':
            wedge.append(make_block('down_far', extrude(P, _far_x(P, x_down, plan.down))))
            wedge.append(make_block('side_far',
                                    extrude(P, _far_x(P, x_up, plan.up))))
            continue
        wedge.append(make_block(f'down_{name}', extrude(P, x_down)))
        Q = P[n_lip:] if name.startswith('ring') else P
        wedge.append(make_block(f'side_{name}', extrude(Q, x_up)))
    blocks, tags = [], {}
    for m in range(1 if periodic else N):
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
                tags[(name, 'i-')] = BASE if base_plate and tail != 'far' else UP
                if tail.startswith('ring'):
                    tags[(name, 'j-')] = WALL_OUT
            else:
                tags[(name, 'i+')] = OUT
                if tail.startswith('ring'):
                    tags[(name, 'i-')] = LIP
            if tail == 'far':
                tags[(name, 'j+')] = FAR
    moved = weld(blocks)
    mesh = assemble(blocks, tags, rotation_deg=360.0 / N if periodic else None,
                    meta=dict(
        sizes, topology=f'cluster-{N}', n_nozzle=N, periodic=bool(periodic),
        sector_deg=360.0 / N if periodic else 360.0, **search, n_core=int(n_core),
        n_radial=nr, n_axial=len(x) - 1, n_jet=len(x_down) - 1,
        n_lip=int(n_lip), exit_diameter_m=de, ring_radius_m=r_c,
        spacing_over_De=float(spacing), lip_thickness_m=t,
        far_radius_m=far, x_exit_m=x_e, x_throat_m=float(x[it]),
        r_throat_m=float(rw[it]), weld_shift_max_m=moved,
        core_fraction=float(core_fraction), wall_normal=float(wall_normal)))
    return _finish(mesh, check, first_cell, dict(
        CLUSTER_LIMITS, **(_lip_limits(limits, sec, d_e, re_, first_cell) or {})))


#: Demet ve port ağının kapısı (KABUL.md K7b, K7c).
CLUSTER_LIMITS = {'min_angle_deg': 25.0, 'growth_cross': 1.5}

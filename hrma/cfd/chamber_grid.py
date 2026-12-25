# hrma/cfd — oda içi akış: enjektör yüzünden boğazın ardına kadar ağ (CFD-R0)
"""Yanma odasının tek bloklu H-ağı ve enjektör yüzündeki halka bantları.

ALAN: enjektör yüzü (z = 0) → silindir ya da hibrit port → daralan kesit → boğaz
→ boğazın biraz ardı (akış orada sesüstüdür, çıkış koşulu odayı etkilemez).

HALKA BANDI: 2B eksenel simetride ``n`` orifisli bir halka, halka yarıçapında
dar bir şerittir. Şerit genişliği orifis çapından küçük olamaz ve ağ bandı tam
hücre kenarlarına oturtur; debi ve alan böylece kesindir. Bandın genişliği komşu
halkaya kalan boşluğun ``BAND_GAP_SHARE`` payıdır (HRMA seçimi, ölçüm değil).

FİLM HALKASI: film soğutmanın kendi delikleri cidar dibindedir
(``injection_system.film_holes``, NASA SP-8124 3.5.3). Komşusu duvardır, bandı bir
delik çapı genişliğindedir ve duvara değer. Öteki halkalar gibi gaz jetidir: sıvı
filmin tutunması, buharlaşması ve cidarı soğutması çözülmez.

GEOMETRİ KAYNAĞI motor yanıtıdır. Halka yarıçapları enjektör plakasının tasarım
modülünden (``part_injector_plate``) okunur; plaka çözülmemişse oda KOŞULMAZ
(``ChamberInputError``), yarıçap uydurulmaz.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from hrma.cfd.grid_axisym import AxisymGrid, build_grid_from_wall, _face_vectors

#: Bandın, en yakın komşu bantla (ya da duvarla) arasındaki boşluktan aldığı pay.
BAND_GAP_SHARE = 0.5
#: Nozulun ıraksak kesitinden ağa alınan parça: alan oranı bu değere kadar.
OUTLET_AREA_RATIO = 1.6
#: Hibritte port ile oda çapı arasındaki basamağın ağdaki eğimi (dz/dr).
STEP_RAMP_SLOPE = 1.0
#: Düzey → hücre boyu çarpanı (küçük = ince).
LEVELS = {'coarse': 1.0, 'medium': 1.0 / 1.5, 'fine': 0.5}


class ChamberInputError(ValueError):
    """Oda akışı için gereken girdi yok ya da tutarsız. ``code`` makine okur."""

    def __init__(self, code, text_tr, text_en):
        super().__init__(text_tr)
        self.code, self.text_tr, self.text_en = code, text_tr, text_en


@dataclass
class Band:
    """Enjektör yüzünde bir halka: debi, eksenel hız, akışkan."""
    stream: str               # 'fuel' | 'oxidizer' | 'film' | 'mixed'
    r_m: float                # halka yarıçapı
    mdot_kg_s: float
    v_axial_m_s: float        # momentum eşdeğeri: orifis hızı × cos(eğim)
    d_orifice_m: float
    n_orifices: int = 0
    r_in_m: float = 0.0       # bandın kenarları (place_bands doldurur)
    r_out_m: float = 0.0
    source: dict = field(default_factory=dict)

    @property
    def area_m2(self):
        return np.pi * (self.r_out_m ** 2 - self.r_in_m ** 2)


def place_bands(bands, radius_m):
    """Bant kenarları: genişlik = maks(orifis çapı, boşluğun payı); çakışma adlı ret."""
    order = sorted(bands, key=lambda b: b.r_m)
    for k, b in enumerate(order):
        if b.stream == 'film':          # duvara değen bant: bir delik çapı
            b.r_in_m, b.r_out_m = radius_m - b.d_orifice_m, radius_m
            if k and b.r_in_m < order[k - 1].r_out_m - 1e-12:
                raise ChamberInputError(
                    'film_ring_overlap', 'film delikleri en dıştaki enjektör halkasının '
                    'üstüne düşüyor; akışın giriş yüzü kurulamıyor',
                    'the film holes fall on the outermost injector ring, so the inlet face '
                    'cannot be built')
            continue
        gaps = [2.0 * (radius_m - b.r_m)]
        if b.r_m > 0.5 * b.d_orifice_m:
            gaps.append(2.0 * b.r_m)
        if k:
            gaps.append(b.r_m - order[k - 1].r_m)
        if k + 1 < len(order):
            gaps.append(order[k + 1].r_m - b.r_m)
        w = max(b.d_orifice_m, BAND_GAP_SHARE * min(gaps))
        b.r_in_m, b.r_out_m = b.r_m - 0.5 * w, b.r_m + 0.5 * w
        if b.r_m <= 0.5 * b.d_orifice_m:
            b.r_in_m, b.r_out_m = 0.0, 0.5 * b.d_orifice_m
        if b.r_in_m < 0.0 or b.r_out_m > radius_m or (
                k and b.r_in_m < order[k - 1].r_out_m - 1e-12):
            raise ChamberInputError(
                # Delikler çevrede şaşırtmalıdır, plakada çakışmaz; yalnız bu
                # hesabın kesintisiz halkaları üst üste düşer.
                'ring_overlap', ('delik halkaları iç içe; bu hesap her halkayı kesintisiz '
                                 'bir bant sayar ve {} mm halkası komşusuyla üst üste düşer. Plakada '
                                 'delik çakışması anlamına gelmez').format(
                                     f'{b.r_m * 1e3:.2f}'.replace('.', ',')),
                f'the hole rings are interleaved; this calculation treats each ring as a '
                f'continuous band, and the {b.r_m * 1e3:.2f} mm ring falls on its neighbour. '
                'It does not mean that holes overlap in the plate')
    return order


def _geometric(length, n, first):
    """``first`` ile başlayıp geometrik değişen, toplamı ``length`` olan n aralık."""
    if n == 1 or abs(first * n / length - 1.0) < 1e-9:
        return np.full(n, length / n)
    lo, hi = (1.0, 20.0) if first * n < length else (0.05, 1.0)
    f = lambda q: first * (n if abs(q - 1) < 1e-12 else (q ** n - 1) / (q - 1)) - length
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
    h = first * lo ** np.arange(n)
    return h * (length / h.sum())


def _count_for(length, first, growth, largest):
    """Büyüyen adımla ``length``'i kaplayan en küçük hücre sayısı."""
    n, x, h = 0, 0.0, first
    while x < length:
        x += h
        h = min(h * growth, largest)
        n += 1
    return max(n, 1)


def radial_edges(radius_m, bands, cell_m, wall_cell_m, band_cells=2, growth=1.35):
    """Bant kenarları düğüm olan radyal hücre kenarları (0 … R)."""
    cuts = [0.0]
    for b in bands:
        for r in (b.r_in_m, b.r_out_m):
            if r - cuts[-1] > 1e-9:
                cuts.append(r)
    edges = [np.array([0.0])]

    def shrinking(a, b):
        """a → b arası, b'ye doğru ``wall_cell_m``e inen kenarlar."""
        n = _count_for(b - a, wall_cell_m, growth, cell_m)
        h = np.minimum(wall_cell_m * growth ** np.arange(n), cell_m)
        return a + np.cumsum((h * ((b - a) / h.sum()))[::-1])

    film_in = next((b.r_in_m for b in bands if b.r_out_m >= radius_m - 1e-9), None)
    for a, b in zip(cuts[:-1], cuts[1:]):
        if film_in is not None and abs(b - film_in) <= 1e-9:
            edges.append(shrinking(a, b))           # film bandının ince hücresine iner
            continue
        inside = any(q.r_in_m - 1e-9 <= a and b <= q.r_out_m + 1e-9 for q in bands)
        n = max(band_cells, int(np.ceil((b - a) / cell_m))) if inside else max(
            1, int(np.ceil((b - a) / cell_m)))
        if b >= radius_m - 1e-9:                    # film bandı: ilk hücre duvarınki kadar
            n = max(n, int(np.ceil((b - a) / wall_cell_m)))
        edges.append(a + (b - a) * np.arange(1, n + 1) / n)
    gap = radius_m - cuts[-1]                       # son bant → duvar: duvara sıkışır
    if gap <= 1e-9:                                 # duvara değen bant (film)
        r = np.concatenate(edges)
        r[-1] = radius_m
        return r
    n = _count_for(gap, wall_cell_m, growth, cell_m)
    h = np.minimum(wall_cell_m * growth ** np.arange(n), cell_m)
    short = h.sum() - gap
    h = h * (gap / h.sum()) if abs(short) > 0 else h
    edges.append(cuts[-1] + np.cumsum(h[::-1]))
    r = np.concatenate(edges)
    r[-1] = radius_m
    return r


def axial_nodes(length_m, focus, h_max, limit=None):
    """Odaklarda ``h0`` ile başlayıp ``slope`` kadar açılan adımlar: ``focus`` = [(z, h0, eğim)].

    ``limit(z)``: yerel üst sınır (eğimli duvarda ince hücre, aşağıda).
    """
    z = np.linspace(0.0, length_m, 4001)
    h = np.full_like(z, h_max)
    for z0, h0, slope in focus:
        h = np.minimum(h, h0 + slope * np.abs(z - z0))
    if limit is not None:
        h = np.minimum(h, limit(z))
    count = np.concatenate([[0.0], np.cumsum(0.5 * (1 / h[1:] + 1 / h[:-1]) * np.diff(z))])
    n = int(np.ceil(count[-1]))
    return np.interp(np.linspace(0.0, count[-1], n + 1), count, z)


def build_grid(z_nodes, r_wall, edges):
    """Radyal dağılımı her istasyonda ``edges``/R oranıyla taşıyan ağ (AxisymGrid)."""
    z = np.asarray(z_nodes, float)
    rw = np.asarray(r_wall, float)
    eta = np.asarray(edges, float) / edges[-1]
    g = build_grid_from_wall(z, rw, len(eta) - 1)   # denetimler ve alan adları oradan
    R = rw[:, None] * eta[None, :]
    R[:, -1] = rw
    Z = np.repeat(z[:, None], len(eta), axis=1)
    return _metrics(Z, R, g)


def _metrics(Z, R, template):
    """grid_axisym ile aynı tam dönel metrikler, verilen köşelerden."""
    a, b, c, d = (Z[:-1, :-1], R[:-1, :-1]), (Z[1:, :-1], R[1:, :-1]), (
        Z[1:, 1:], R[1:, 1:]), (Z[:-1, 1:], R[:-1, 1:])
    planar = mz = mr = 0.0
    for (za, ra), (zb, rb) in ((a, b), (b, c), (c, d), (d, a)):
        k = za * rb - zb * ra
        planar = planar + 0.5 * k
        mz = mz + (za + zb) * k / 6.0
        mr = mr + (ra + rb) * k / 6.0
    fi, fip = _face_vectors(Z[:, :-1], R[:, :-1], Z[:, 1:], R[:, 1:], '+i')
    fj, fjp = _face_vectors(Z[:-1], R[:-1], Z[1:], R[1:], '+j')
    t = template
    return AxisymGrid(
        Z=Z, R=R, area_planar=planar, volume=2 * np.pi * mr, face_i=fi, face_j=fj,
        face_i_planar=fip, face_j_planar=fjp, z_centers=mz / planar, r_centers=mr / planar,
        ni=t.ni, nj=t.nj, radial_distribution='injector_bands',
        radial_stretch=None, _basis='Radyal hücre kenarları enjektör halkalarına oturur; '
        'duvara doğru sıkışır; oran her istasyonda aynıdır.')


# ---------------------------------------------------------------------------
# Motor yanıtından geometri
# ---------------------------------------------------------------------------
def _need(value, name):
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = float('nan')
    if not np.isfinite(v) or v <= 0.0:
        raise ChamberInputError('missing_input', f'motor yanıtında {name} yok ya da geçersiz',
                                f'{name} is missing or invalid in the motor response')
    return v


def nozzle_points(motor):
    """(z, r) nozul iç konturu [m]; ilk nokta oda–nozul birleşimi."""
    p = np.asarray(((motor.get('nozzle_contour') or {}).get('points')) or [], float)
    if p.ndim != 2 or p.shape[0] < 4 or p.shape[1] != 2 or not np.isfinite(p).all():
        raise ChamberInputError('missing_contour', 'motor yanıtında nozul iç konturu yok',
                                'the motor response has no nozzle inner contour')
    return p - [p[0, 0], 0.0]


def cut_after_throat(points, area_ratio=OUTLET_AREA_RATIO):
    """Konturu ıraksakta ``area_ratio``'da keser; boğaz istasyonunu da döndürür."""
    k = int(np.argmin(points[:, 1]))
    r_end = points[k, 1] * np.sqrt(area_ratio)
    if points[-1, 1] < r_end:
        r_end = points[-1, 1]
    z_end = float(np.interp(r_end, points[k:, 1], points[k:, 0]))
    keep = points[points[:, 0] < z_end - 1e-9]
    return np.vstack([keep, [z_end, r_end]]), float(points[k, 0])


@dataclass
class ChamberGeometry:
    """Duvar kırık çizgisi ve bölge sınırları (m, z = 0 enjektör yüzü)."""
    z: np.ndarray
    r: np.ndarray
    face_radius: float
    throat_z: float
    throat_radius: float
    zones: dict
    basis: str

    def wall(self, z):
        return np.interp(z, self.z, self.r)


def liquid_geometry(motor):
    length = _need(motor.get('chamber_length_mm'), 'chamber_length_mm') * 1e-3
    contour, z_t = cut_after_throat(nozzle_points(motor))
    z = np.concatenate([[0.0], length + contour[:, 0]])
    r = np.concatenate([[contour[0, 1]], contour[:, 1]])
    return ChamberGeometry(z, r, float(r[0]), length + z_t, float(contour[:, 1].min()),
                           {'cylinder': [0.0, length], 'convergent': [length, length + z_t]},
                           'chamber_length_mm (silindir) + nozzle_contour.points')


def hybrid_geometry(motor, time_fraction=0.0):
    """Ön oda + port + art oda + nozul. ``time_fraction``: yanma süresinin payı (0 … 1)."""
    if not 0.0 <= time_fraction <= 1.0:
        raise ChamberInputError('bad_time', 'zaman payı 0 ile 1 arasında olmalı',
                                'time_fraction must be between 0 and 1')
    history = motor.get('port_history') or {}
    t, d = (np.asarray(history.get(k) or [], float) for k in ('time', 'port_diameter'))
    if t.size < 2 or t.size != d.size:
        raise ChamberInputError('missing_port_history', 'motor yanıtında port çapı geçmişi yok',
                                'the motor response has no port diameter history')
    port = 0.5 * float(np.interp(time_fraction * t[-1], t, d))
    if int(motor.get('port_count') or 1) != 1 or (
            motor.get('grain_design') or {}).get(
                'grain_type') == 'port_layout':
        raise ChamberInputError('multi_port', 'birden çok portlu tane 2B eksenel simetrik çözülemez',
                                'a multi-port grain cannot be solved in 2D axisymmetric form')
    grain = _need(motor.get('grain_length'), 'grain_length')
    pre = _need(motor.get('pre_chamber_length'), 'pre_chamber_length')
    post = _need(motor.get('post_chamber_length'), 'post_chamber_length')
    contour, z_t = cut_after_throat(nozzle_points(motor))
    case = float(contour[0, 1])
    ramp = STEP_RAMP_SLOPE * max(case - port, 0.0)
    z, r = [0.0, pre - ramp, pre, pre + grain], [case, case, port, port]
    if ramp <= 1e-6:
        z, r = [0.0, pre, pre + grain], [case, case, port]
    z0 = pre + grain
    if ramp > 1e-6:
        z, r = z + [z0 + ramp], r + [case]
    end = z0 + post
    z = np.concatenate([z, end + contour[:, 0]])
    r = np.concatenate([r, contour[:, 1]])
    return ChamberGeometry(
        z, r, case, end + z_t, float(contour[:, 1].min()),
        {'pre_chamber': [0.0, pre], 'grain': [pre, z0], 'post_chamber': [z0, end],
         'convergent': [end, end + z_t]},
        'pre_chamber_length + grain_length + post_chamber_length + nozzle_contour.points; port '
        'yarıçapı port_history; basamaklar eğimli geçişle temsil edilir')


def plate_rings(motor, motor_type):
    """Enjektör plakasının delik halkaları (galeri delikleri hariç), tasarım modülünden."""
    from hrma.analysis.part_injector_plate import size_parts
    parts = (size_parts(motor, motor_type) or {}).get('parts') or []
    holes = ((parts[0].get('geometry') or {}).get('holes') or []) if parts else []
    rings = [h for h in holes if h.get('circuit') in ('oxidizer', 'fuel')]
    if not rings:
        raise ChamberInputError(
            'no_injector_plate', 'enjektör plakasının halkaları hesaplanamadı; akışın giriş yüzü '
            'kurulamıyor',
            'the injector plate rings could not be computed, so the inlet face cannot be built')
    return rings


def _ring_bands(rings, circuit, stream, mdot, velocity):
    own = [h for h in rings if h['circuit'] == circuit]
    total = sum(int(h['n']) for h in own)
    if not own:
        raise ChamberInputError('no_ring', f'plakada {circuit} halkası yok',
                                f'the plate has no {circuit} ring')
    return [Band(stream=stream, r_m=h['ring_r_mm'] * 1e-3, mdot_kg_s=mdot * int(h['n']) / total,
                 v_axial_m_s=velocity * float(np.cos(np.radians(h.get('incline_deg') or 0.0))),
                 d_orifice_m=h['d_mm'] * 1e-3, n_orifices=int(h['n']),
                 source=dict(h.get('ring_source') or {})) for h in own]


def film_band(motor):
    """Film deliklerinin halkası; motorda film yoksa ``None``.

    Debi, delik sayısı ve çapı motorun kendi film deliklerinden gelir (tek oda payı);
    hız deliklerin süreklilik hızıdır: ṁ/(ρ·nπd²/4) = Cd·√(2Δp/ρ), yani ana yakıt
    deliklerininkiyle aynı. Delik çizimi cidar dibindedir: merkez R − d/2.
    """
    system = motor.get('injection_system') or {}
    film = ((motor.get('cooling_system') or {}).get('film_cooling') or {})
    flow = (film.get('film_cooling_flow_kg_s') if isinstance(film, dict) else None) or (
        motor.get('mass_flow_ledger') or {}).get('film_coolant_mass_flow_kg_s')
    holes = system.get('film_holes') or {}
    if not flow and not holes:
        return None
    if holes.get('status') != 'ok':
        raise ChamberInputError(
            'no_film_holes', 'motor sonucunda film soğutma var ama film delikleri '
            'boyutlanmamış; akışın giriş yüzü kurulamıyor',
            'the motor result has film cooling but its film holes are not sized, so the '
            'inlet face cannot be built')
    d = _need(holes.get('diameter_mm'), 'film_holes.diameter_mm') * 1e-3
    velocity = _need((motor.get('injector_design') or {}).get('fuel_injection_velocity_m_s'),
                     'fuel_injection_velocity_m_s')
    return Band(stream='film', r_m=liquid_geometry(motor).face_radius - 0.5 * d,
                mdot_kg_s=_need(holes.get('mass_flow_kg_s'), 'film_holes.mass_flow_kg_s'),
                v_axial_m_s=velocity, d_orifice_m=d, n_orifices=int(holes['count']),
                source=dict(kind='film_holes', basis=str(holes.get('basis') or '')))


def liquid_bands(motor):
    """Yakıt ve oksitleyici halkaları; film varsa duvar dibinde ayrı halka."""
    inj = motor.get('injector_design') or {}
    rings = plate_rings(motor, 'liquid')
    circuit = ((motor.get('injection_system') or {}).get('circuit_request') or {}).get('spec') or {}
    out = _ring_bands(rings, 'oxidizer', 'oxidizer', _need(circuit.get('mdot_ox'), 'mdot_ox'),
                      _need(inj.get('ox_injection_velocity_m_s'), 'ox_injection_velocity_m_s'))
    out += _ring_bands(rings, 'fuel', 'fuel', _need(circuit.get('mdot_fuel'), 'mdot_fuel'),
                       _need(inj.get('fuel_injection_velocity_m_s'), 'fuel_injection_velocity_m_s'))
    film = film_band(motor)
    return out if film is None else out + [film]


def hybrid_bands(motor):
    inj = motor.get('injector_design') or {}
    return _ring_bands(plate_rings(motor, 'hybrid'), 'oxidizer', 'oxidizer',
                       _need(motor.get('mdot_ox'), 'mdot_ox'),
                       _need(inj.get('injection_velocity_m_s'), 'injection_velocity_m_s'))


def grid_for(geometry, bands, level='coarse'):
    """(AxisymGrid, bantlar) — düzeye göre hücre boyları; bantlar hücre kenarına oturur."""
    if level not in LEVELS:
        raise ChamberInputError('bad_level', f'düzey {tuple(LEVELS)} içinden olmalı',
                                f'level must be one of {tuple(LEVELS)}')
    s, R, L = LEVELS[level], geometry.face_radius, float(geometry.z[-1])
    bands = place_bands(bands, R)
    edges = radial_edges(R, bands, cell_m=s * R / 24.0, wall_cell_m=s * R / 400.0,
                         band_cells=max(2, int(round(2 / s))) if s < 0.99 else 2,
                         growth=1.0 + 0.45 * s)
    narrow = min(b.r_out_m - b.r_in_m for b in bands)
    focus = [(0.0, s * max(0.6 * narrow, R / 80.0), 0.12),
             (geometry.throat_z, s * geometry.throat_radius / 7.0, 0.10)]
    for name in ('grain', 'post_chamber'):
        if name in geometry.zones and geometry.wall(geometry.zones['grain'][0]) < 0.98 * R:
            focus.append((geometry.zones[name][0], s * R / 16.0, 0.12))
    # Eğimli duvarda hücrenin ağırlık merkezi eksenel yönde h² r'/(12 r) kayar; bu kayma
    # duvara dik ilk mesafeyi geçince duvar türevi kurulamaz (çekirdek adıyla reddeder).
    y1 = 0.5 * s * R / 400.0
    def limit(z):
        r = geometry.wall(z)
        slope = np.abs(np.gradient(r, z))
        return np.sqrt(3.0 * y1 * (r / R) / np.sqrt(1.0 + slope ** 2) * r / np.maximum(slope, 1e-6))
    z = axial_nodes(L, focus, s * max(L / 70.0, R / 14.0), limit)
    return build_grid(z, geometry.wall(z), edges), bands

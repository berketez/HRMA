# -*- coding: utf-8 -*-
"""Motor nozulunun 3B akış koşusu: ağ → çözüm → 2B kapısı → yayımlanacak alan.

İş ``hrma.utils.job_process`` ile ayrı süreçte koşar::

    ProcessJob('hrma.cfd3d.run3d:run', {'request': gövde, 'field_path': yol}, …)

``request``: ``/api/cfd/nozzle`` gövdesinin alanları (``nozzle_contour``,
``P0_Pa``, ``T0_K``, ``gamma``, ``R_J_per_kgK``, ``Pb_Pa``) + ``level``,
``domain``, ``model``. Girdinin ikinci bir adı ya da varsayılanı yoktur.

Dönen sözlük JSON'dur; düğüm alanları (x, y, z, Mach, p, T) ``field_path``e
ham float32 olarak yazılır. Alan YALNIZ çözüm yakınsadı ve 2B kapısı geçildiyse
yazılır; aksi hâlde ``field`` null, ``field_reason`` nedeni.

Duvar ısı akısı hiçbir kipte yayımlanmaz (karar K15): duvar çözülmüş ağ
(ilk hücre 1 µm, en az 120 eksenel istasyon) bu düzeylerde yoktur.
"""

from __future__ import annotations

import math
import os
import threading
import time

import numpy as np

from hrma.constants import R_UNIVERSAL
from hrma.cfd3d import gate
from hrma.cfd3d import mesh3d as m3
from hrma.cfd3d import nozzle_mesh as nm

SCHEMA = 'hrma-cfd3d-run/1'

#: Düzey = çeyrek çevredeki hücre sayısı (``nozzle_mesh.n_core``). 8 denendi,
#: çözücü yakınsamadı; ağ üretecinin kalite kapısı da ≥ 16 ister
#: (native/cfd/tools/ag3b/OLCUM.md, 22 Ara 2026).
LEVELS = {'coarse': 16, 'medium': 24, 'fine': 32}
DOMAINS = {'full': None, 'sector': 6}
MODELS = ('inviscid', 'viscous')
WALL_KINDS = ('slip_wall', 'noslip_isothermal')

#: Kararlı çözüm eşiği (yoğunluk kalıntısı, kendi ölçeğine göre) ve izlenen
#: debilerin oturma eşiği. ÖLÇÜLDÜ (23 Ara 2026, hibrit örnek, kaba tam çevre):
#: kalıntı 1,7e-5'te debi 1,310809 kg/s, itki 3426,857 N; 7,8e-7'de 1,310809 ve
#: 3426,859. Daha sıkı eşik minmod sınırlayıcının kalıntı tabanına takılıyor
#: ve kapının ölçtüğü yüzde birlik farka etkisi yok.
RESIDUAL_TOLERANCE = 1.0e-5
SETTLE_TOLERANCE = 1.0e-6
#: Alanın kendi korunumu (|giriş − çıkış| / çıkış); aşılırsa "yakınsadı"
#: denmez.
MASS_BALANCE_TOLERANCE = 1.0e-4

#: Kaba düzeye göre eksenel büyüme: ağ ailesi orantılı incelsin
#: (``nozzle_mesh`` belge dizesi: n_core × 2 → büyümenin karekökü).
_GROWTH_BASE_CORE = 16

#: Sürtünmeli koşunun duvar ilk hücresi [m] (düzey başına). Isı akısı için
#: YETERSİZDİR (1 µm gerekir), bu yüzden ısı yayımlanmaz.
VISCOUS_FIRST_CELL_M = {'coarse': 1.0e-5, 'medium': 5.0e-6, 'fine': 2.0e-6}
VISCOUS_ASPECT_LIMIT = 2.0e4         # sektor.py; duvar tabakası ağında olağan
#: İlk basamak native/cfd/tools/ns3d/nozul.py SECENEK['sa'] (ölçülmüş).
VISCOUS_CFL_LADDER = (1.0e5, 1.0e3, 1.0e2)


class RunRefused(ValueError):
    """Girdi ya da ortam nedeniyle koşu yok. ``code`` makine adı; ``values``
    ekran cümlesinin sayıları."""

    def __init__(self, code, message, field=None, values=None):
        super().__init__(message)
        self.code = code
        self.field = field
        self.values = values


def load_native():
    """Denetlenmiş yerel çekirdek (``hrma.cfd_native`` kapısından); yoksa adlı
    ret (program çalışmaya devam eder)."""
    from hrma import cfd_native
    try:
        native = cfd_native.load('cfd')
    except cfd_native.NotAvailable as exc:
        raise RunRefused(
            'native_core_missing',
            'The native 3D solver is not available in this copy of HRMA: '
            f'{exc.reason_en}') from exc
    for name in ('e3', 'ns3', 'solver'):
        if not hasattr(native, name):
            raise RunRefused(
                'native_core_outdated',
                f"The installed native solver has no '{name}' module; it was "
                'built from an older source.')
    return native


def set_threads(native, wanted=None):
    """Yerel çekirdeğin iş parçacığı sayısı; dönen, kullanılan sayıdır.

    Sonuç bu sayıdan bağımsızdır (bit düzeyinde), yalnız süre değişir. Verilmezse
    performans çekirdeklerinin yarısı kullanılır: iş kuyruğunun BLAS sınırı
    (``OMP_NUM_THREADS``) burada geçerli değildir.
    """
    if not hasattr(native, 'set_cfd_threads'):
        return 1                              # çok çekirdekten önceki derleme
    if wanted is None and 'HRMA_CFD_THREADS' in os.environ:
        return native.cfd_threads()           # kullanıcının ortam ayarı
    count = int(wanted or native.default_cfd_threads())
    count = max(1, min(count, native.performance_cores(),
                       native.MAX_CFD_THREADS))
    native.set_cfd_threads(count)
    return count


def _number(request, key, low, high=math.inf, *, required=True):
    raw = request.get(key)
    if raw is None or raw == '':
        if required:
            raise RunRefused('missing_input', f"'{key}' is required.", key)
        return None
    if isinstance(raw, bool):
        raise RunRefused('invalid_input', f"'{key}' must be a number.", key)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise RunRefused('invalid_input', f"'{key}' must be a number.",
                         key) from None
    if not (math.isfinite(value) and low < value < high):
        raise RunRefused('invalid_input',
                         f"'{key}' = {value:g} is outside ({low:g}, {high:g}).",
                         key)
    return value


def _choice(request, key, options, default):
    value = request.get(key, default)
    if value not in options:
        raise RunRefused('invalid_input',
                         f"'{key}' must be one of {list(options)}.", key)
    return value


#: Kontur parçası başına ara nokta (:func:`smooth_contour`).
CONTOUR_SUBDIVISION = 12


def smooth_contour(points):
    """Kontur noktalarından geçen pürüzsüz (C1) eğri, sık örneklenmiş.

    HRMA yakınsak boğaz yayını birkaç kirişle yayımlıyor (hibrit örnekte
    2,44 mm aralık, komşu kirişler arası 6°). Kırık köşede sürtünmesiz duvar
    basıncının yerel tekilliği vardır: ağ inceldikçe büyür, iki çözücü orada
    hiçbir çözünürlükte buluşmaz (ÖLÇÜLDÜ, 23 Ara 2026: hibrit, kaba düzey, 2B
    240 → 480 istasyonda en büyük fark %3,1 → %5,5 · P0). Gerçek duvarda köşe
    yoktur.

    Verilen noktaların HEPSİ eğrinin üstündedir. Düğüm eğimi üç noktanın
    parabolünden gelir (yayda eğrilik sabit kalır); komşu kirişlerin işareti
    değişiyorsa 0'dır ve küçük kirişin 3 katını aşamaz, böylece parça içinde
    yeni uç değer doğmaz: boğazın yeri ve yarıçapı değişmez.
    """
    from scipy.interpolate import CubicHermiteSpline
    p = np.asarray(points, dtype=float)
    h, d = np.diff(p[:, 0]), np.diff(p[:, 1]) / np.diff(p[:, 0])
    m = np.empty(len(p))
    m[0], m[-1] = d[0], d[-1]
    m[1:-1] = (h[:-1] * d[1:] + h[1:] * d[:-1]) / (h[:-1] + h[1:])
    limit = 3.0 * np.minimum(np.abs(d[:-1]), np.abs(d[1:]))
    m[1:-1] = np.where(d[:-1] * d[1:] > 0.0,
                       np.clip(m[1:-1], -limit, limit), 0.0)
    t = np.arange(CONTOUR_SUBDIVISION) / CONTOUR_SUBDIVISION
    x = np.append((p[:-1, :1] + h[:, None] * t).ravel(), p[-1, 0])
    r = CubicHermiteSpline(p[:, 0], p[:, 1], m)(x)
    r[::CONTOUR_SUBDIVISION] = p[:, 1]        # düğümler bit-aynı kalsın
    return np.stack([x, r], axis=1)


def read_request(request):
    """Gövdeyi denetler; dönen sözlük koşunun tek girdisidir."""
    if not isinstance(request, dict):
        raise RunRefused('invalid_input', 'the request body must be an object')
    box = request.get('nozzle_contour')
    points = box.get('points') if isinstance(box, dict) else box
    if points is None:
        raise RunRefused('missing_input',
                         "'nozzle_contour.points' is required.",
                         'nozzle_contour')
    try:
        contour = nm.check_contour(points)
    except m3.MeshError as exc:
        raise RunRefused('invalid_input', str(exc), 'nozzle_contour') from exc
    case = {
        'contour': smooth_contour(contour),
        'gas': {'P0': _number(request, 'P0_Pa', 0.0),
                'T0': _number(request, 'T0_K', 0.0),
                'gamma': _number(request, 'gamma', 1.0, 2.0),
                'R': _number(request, 'R_J_per_kgK', 0.0)},
        'p_back': _number(request, 'Pb_Pa', -1.0e-300, required=False),
        'level': _choice(request, 'level', LEVELS, 'coarse'),
        'domain': _choice(request, 'domain', DOMAINS, 'full'),
        'model': _choice(request, 'model', MODELS, 'inviscid'),
        'wall_temperature': None,
    }
    if case['model'] == 'viscous':
        case['wall_temperature'] = _number(request, 'viscous_T_wall_K', 0.0,
                                           case['gas']['T0'])
        if case['domain'] != 'sector':
            raise RunRefused(
                'invalid_input',
                'The viscous 3D run is offered for the 1/6 sector only: a '
                'full annulus with a resolved wall layer takes far longer.',
                'domain')
    return case


# --- 1B izantropik bağıntılar (yalnız başlangıç alanı ve çıkış basıncı) -------

def area_ratio(mach, gamma):
    """A/A* (Anderson, Modern Compressible Flow, Denk. 5.20; sayfa doğrulanmadı)."""
    k = gamma
    # γ → 1'de M = 50 ucu taşar; sonsuz, ters çevirmede "bu kadar büyük" demektir.
    with np.errstate(over='ignore'):
        return (2.0 / (k + 1.0) * (1.0 + 0.5 * (k - 1.0) * mach ** 2)) ** (
            0.5 * (k + 1.0) / (k - 1.0)) / mach


def isentropic_mach(ratio, gamma, supersonic):
    """A/A* → Mach, tablo ara değeriyle (başlangıç tahmini için yeterli)."""
    low, high = (1.0, 50.0) if supersonic else (1.0e-3, 1.0)
    m = np.geomspace(low, high, 20000)
    a = area_ratio(m, gamma)
    a, m = (a, m) if supersonic else (a[::-1], m[::-1])
    return np.interp(ratio, a, m)


def _station_mach(contour, gamma):
    x, r = contour[:, 0], contour[:, 1]
    i = int(np.argmin(r))
    a = np.maximum((r / r[i]) ** 2, 1.0)
    m = np.where(np.arange(len(x)) < i, isentropic_mach(a, gamma, False),
                 isentropic_mach(a, gamma, True))
    m[i] = 1.0
    return m


def exit_pressure(contour, gas):
    m = _station_mach(contour, gas['gamma'])[-1]
    k = gas['gamma']
    return gas['P0'] / (1.0 + 0.5 * (k - 1.0) * m * m) ** (k / (k - 1.0))


# --- geri basınç ---------------------------------------------------------------

def shock_limit(contour, gas):
    """Şokun nozula girdiği geri basınç [Pa]: çıkış düzlemindeki dik şokun
    arkasındaki basınç, 1B (``hrma.flow.quasi1d.critical_pressures``)."""
    from hrma.flow.quasi1d import critical_pressures
    r = contour[:, 1]
    try:
        return critical_pressures((r[-1] / float(np.min(r))) ** 2, gas['P0'],
                                  gas['gamma'])['shock_at_exit_Pa']
    except ValueError as exc:          # ıraksak bölümü olmayan kontur
        raise RunRefused('invalid_input', 'the contour has no divergent '
                         'section to compare the back pressure with',
                         'nozzle_contour') from exc


def check_back_pressure(p_back, limit):
    """Geri basınç sınırın üstündeyse adlı ret.

    Çözücü ses üstü çıkışta geri basıncı okumaz ve tam genleşmiş alandan
    başlar: sınırın üstünde de geri basınçsız akışı buluyordu (ÖLÇÜLDÜ,
    26 Ara 2026: P₀ 40 bar, geri basınç 20 bar, ε = 8; debi, itki ve yineleme
    sayısı geri basınçsız koşununkiyle aynı, durum "ok"). Gerçekte şok
    nozulun içindedir ve bu akış oluşmaz. 2B uçtaki eşi:
    ``cfd.ambient_not_applied``.
    """
    if p_back is not None and p_back > limit:
        raise RunRefused(
            'back_pressure_shock',
            f'The back pressure {p_back / 1e5:.4g} bar is above '
            f'{limit / 1e5:.4g} bar: a shock moves into the nozzle and the '
            'full flow this 3D run solves does not occur; the 2D nozzle flow '
            'solves that case.', 'Pb_Pa',
            {'back_pressure_bar': p_back / 1e5, 'limit_bar': limit / 1e5})


def back_pressure_record(case, limit, found):
    """Verilen geri basıncın sonuca etkisi: akışa girmez, ayrılma öngörülür mü.

    Ayrılma ölçütü 2B uçla ortaktır (Summerfield, p_duvar < k·P_b; k'nin
    kaynağı ``hrma.flow.separation``). Çözüm dolu akıştır, ayrılmış akış değil.
    """
    if case['p_back'] is None:
        return None
    from hrma.flow.separation import SUMMERFIELD_FACTOR_DEFAULT
    x, p = np.asarray(found['wall_x_m']), np.asarray(found['wall_pressure_pa'])
    c = case['contour']
    low = (p < SUMMERFIELD_FACTOR_DEFAULT * case['p_back']) \
        & (x > c[int(np.argmin(c[:, 1])), 0])
    return {
        'given_pa': case['p_back'], 'shock_limit_pa': limit,
        'applied': False,
        'separation_predicted': bool(np.any(low)),
        'separation_x_m': float(x[int(np.argmax(low))]) if np.any(low)
        else None,
        'separation_criterion': 'summerfield',
        'separation_factor': SUMMERFIELD_FACTOR_DEFAULT,
        'basis': ('The exit is supersonic, so the back pressure does not '
                  'enter the flow inside the nozzle; the thrust is the vacuum '
                  'thrust.'),
    }


def cell_centres(nodes):
    return sum(nodes[a:nodes.shape[0] - 1 + a, b:nodes.shape[1] - 1 + b,
                     c:nodes.shape[2] - 1 + c]
               for a in (0, 1) for b in (0, 1) for c in (0, 1)) / 8.0


def initial_state(mesh, contour, gas, viscous=None):
    """1B izantropik alan; hız duvar eğimine göre ışınsal açılır.

    ``viscous`` verilirse duvara üstel tabaka eklenir (hız 0'a, sıcaklık duvar
    sıcaklığına iner). Yalnız BAŞLANGIÇ alanıdır, sonuç değildir.
    """
    k, R = gas['gamma'], gas['R']
    x, rw = contour[:, 0], contour[:, 1]
    mach = _station_mach(contour, k)
    slope = np.gradient(rw, x)
    out = []
    for block in mesh['blocks']:
        c = cell_centres(block['nodes'])
        r = np.maximum(np.hypot(c[..., 1], c[..., 2]), 1.0e-12)
        wall = np.interp(c[..., 0], x, rw)
        ma = np.interp(c[..., 0], x, mach)
        t = 1.0 + 0.5 * (k - 1.0) * ma ** 2
        p, T = gas['P0'] / t ** (k / (k - 1.0)), gas['T0'] / t
        tan = np.interp(c[..., 0], x, slope) * r / wall
        u = ma * np.sqrt(k * R * T) / np.sqrt(1.0 + tan ** 2)
        if viscous:
            f = 1.0 - np.exp(-np.maximum(wall - r, 0.0)
                             / (10.0 * viscous['first_cell_m']))
            u = u * f
            T = viscous['T_wall'] + (T - viscous['T_wall']) * f
        rho = p / (R * T)
        v, w = u * tan * c[..., 1] / r, u * tan * c[..., 2] / r
        rows = [rho, rho * u, rho * v, rho * w,
                p / (k - 1.0) + 0.5 * rho * (u * u + v * v + w * w)]
        if viscous:
            tr = viscous['transport']
            mu = tr.mu_ref * (T / tr.T_ref) ** tr.viscosity_exponent
            rows.append(viscous['freestream_ratio'] * mu)
        out.append(np.ascontiguousarray(np.stack(rows)))
    return out


def primitives(U, gas):
    """(Mach, p [Pa], T [K]) hücre merkezinde."""
    k = gas['gamma']
    speed2 = (U[1] ** 2 + U[2] ** 2 + U[3] ** 2) / U[0] ** 2
    p = (k - 1.0) * (U[4] - 0.5 * U[0] * speed2)
    T = p / (U[0] * gas['R'])
    return np.sqrt(speed2 / (k * gas['R'] * T)), p, T


# --- ağ -----------------------------------------------------------------------

def build_mesh(case):
    n = LEVELS[case['level']]
    kind, extra = 'slip_wall', {}
    if case['model'] == 'viscous':
        kind = 'noslip_isothermal'
        extra = {'first_cell': VISCOUS_FIRST_CELL_M[case['level']],
                 'limits': {'aspect_clustered': VISCOUS_ASPECT_LIMIT}}
    mesh = nm.nozzle_mesh(
        case['contour'], n_core=n, sector=DOMAINS[case['domain']],
        wall=('wall', kind),
        growth_axial=nm.GROWTH_AXIAL ** (_GROWTH_BASE_CORE / n), **extra)
    gas = case['gas']
    p_out = case['p_back']
    if p_out is None or p_out <= 0.0:
        # Ses üstü çekirdek bu değeri okumaz; ses altı duvar tabakası okur.
        p_out = exit_pressure(case['contour'], gas)
    params = {'inlet_total': {'p0': gas['P0'], 'T0': gas['T0']},
              'outlet_pressure': {'p': float(p_out)}, 'slip_wall': {},
              'noslip_isothermal': {'T_wall': case['wall_temperature']}}
    if case['model'] == 'viscous':
        params['outlet_pressure']['T'] = gas['T0']
    for patch in mesh['patches']:
        patch['params'] = dict(params[patch['kind']])
    return mesh


# --- ölçüler ------------------------------------------------------------------

def _behind_exit_shock(V, faces, gas):
    """Ses üstü çıkış hücrelerinde dik şokun arkasındaki basınç × alan, alan.

    2B uçla aynı ölçü (``cfd_validity.normal_shock_exit_pressure``).
    """
    from hrma.cfd_validity import normal_shock_exit_pressure
    _, p, _ = primitives(V[:, None], gas)
    area = np.linalg.norm(faces, axis=-1)
    normal = np.sum(np.moveaxis(V[1:4] / V[0], 0, -1) * faces, -1) / area
    flat = np.stack([area.ravel(), np.zeros(area.size)], axis=1)
    rows = [np.atleast_2d(q.ravel()) for q in (
        p[0], np.abs(normal), np.zeros_like(normal), V[0])]
    behind = normal_shock_exit_pressure(*rows, flat, gas['gamma'])
    if behind is None:
        return 0.0, 0.0
    fast = (np.abs(normal) ** 2 * V[0] > gas['gamma'] * p[0])
    size = float(np.sum(area[fast]))
    return behind * size, size


def measure(solver, mesh, U, gas, copies):
    """Debi, vakum itkisi, duvar basıncı (çevre ortalaması ve yayılımı).

    ``copies``: dilimi çevreye tamamlayan çarpan. İtki yalnız çıkış
    düzleminde ∫(ρu² + p)dA_x; ortam basıncı çıkarılmamıştır.
    """
    solver.residual(U)
    flux = solver.patch_fluxes()
    out = sum(v['mass'] for q, v in flux.items() if q.startswith('outlet'))
    inn = -sum(v['mass'] for q, v in flux.items() if q.startswith('inlet'))
    thrust, wall, shock, open_area = 0.0, [], 0.0, 0.0
    for q, patch in enumerate(mesh['patches']):
        nodes = mesh['blocks'][patch['block']]['nodes']
        if patch['kind'] == 'outlet_pressure':
            p2, a2 = _behind_exit_shock(U[patch['block']][:, -1],
                                        m3.face_vectors(nodes[-2:])[0][-1], gas)
            shock, open_area = shock + p2, open_area + a2
            if gate.REFERENCE_BOUNDARY_ORDER == 2:      # yüzün kendi momentum akısı
                continue
            V = U[patch['block']][:, -1]
            _, p, _ = primitives(V[:, None], gas)
            S = m3.face_vectors(nodes[-2:])[0][-1]
            u = np.moveaxis(V[1:4] / V[0], 0, -1)
            thrust += float(np.sum(V[1] * np.sum(u * S, -1) + p[0] * S[..., 0]))
        elif patch['kind'] in WALL_KINDS:
            ring = nodes[:, -1]
            centre = 0.25 * (ring[1:, 1:] + ring[1:, :-1] + ring[:-1, 1:]
                             + ring[:-1, :-1])
            cross = np.cross(ring[1:, 1:] - ring[:-1, :-1],
                             ring[:-1, 1:] - ring[1:, :-1])
            wall.append((centre[..., 0], np.asarray(solver.wall_pressure(q)),
                         0.5 * np.linalg.norm(cross, axis=-1), q,
                         ring[..., 0].mean(1)))
    if gate.REFERENCE_BOUNDARY_ORDER == 2:
        thrust = sum(v['momentum'][0] for q, v in flux.items()
                     if q.startswith('outlet'))
    X, P, A = (np.concatenate([w[n] for w in wall], axis=1) for n in range(3))
    area = A.sum(1)
    x = (X * A).sum(1) / area
    p = (P * A).sum(1) / area
    return {'mass_flow_kg_s': float(out * copies),
            'mass_flow_in_kg_s': float(inn * copies),
            'mass_balance_rel': float(inn / out - 1.0),
            'thrust_vacuum_n': float(thrust * copies),
            'shock_limit_pa': shock / open_area if open_area else 0.0,
            'wall_x_m': x, 'wall_pressure_pa': p,
            'wall_pressure_spread_rel': np.ptp(P, axis=1) / p,
            'wall_areas_m2': A,
            'wall_edges_m': np.mean([w[4] for w in wall], axis=0),
            'wall_patches': [w[3] for w in wall]}


def stations(mesh, U, gas):
    """İstasyon başına (i katmanı) alan ağırlıklı Mach, p, T ortalaması."""
    total, weight, x = 0.0, 0.0, 0.0
    for block, u in zip(mesh['blocks'], U):
        S = np.abs(m3.face_vectors(block['nodes'])[0][..., 0])
        a = 0.5 * (S[1:] + S[:-1])
        c = cell_centres(block['nodes'])[..., 0]
        q = np.stack(primitives(u, gas))
        total = total + np.sum(q * a, axis=(2, 3))
        weight = weight + np.sum(a, axis=(1, 2))
        x = x + np.sum(c * a, axis=(1, 2))
    mean = total / weight
    return {'x_m': (x / weight).tolist(), 'mach': mean[0].tolist(),
            'pressure_pa': mean[1].tolist(), 'temperature_k': mean[2].tolist()}


# --- yayımlanacak alan ----------------------------------------------------------

def node_fields(mesh, U, gas, rotation_deg=None):
    """Hücre değerlerini düğüme taşır (komşu hücrelerin eşit ağırlıklı ortalaması).

    Blok arayüzündeki düğüm bütün komşu blokların hücrelerini görür: konumu
    aynı olan düğümler tek düğüm sayılır. ``rotation_deg`` verilirse (dönük
    periyodik dilim) iki periyodik yüzün düğümleri de aynı düğümdür.
    """
    length = m3.bounding_length(mesh['blocks'])
    keys, sums, counts, shapes = [], [], [], []
    for block, u in zip(mesh['blocks'], U):
        X = block['nodes']
        q = np.stack(primitives(u, gas), axis=-1)
        s = np.zeros(X.shape[:3] + (3,))
        n = np.zeros(X.shape[:3])
        for a in (0, 1):
            for b in (0, 1):
                for c in (0, 1):
                    at = (slice(a, X.shape[0] - 1 + a),
                          slice(b, X.shape[1] - 1 + b),
                          slice(c, X.shape[2] - 1 + c))
                    s[at] += q
                    n[at] += 1.0
        P = X.reshape(-1, 3)
        if rotation_deg is not None:
            # Periyodik eşdeğer: açıyı dilim içine katla.
            ang = np.degrees(np.arctan2(P[:, 2], P[:, 1]))
            rad = np.hypot(P[:, 1], P[:, 2])
            fold = np.round(ang / rotation_deg - np.floor(
                ang / rotation_deg + 1.0e-9), 9) % 1.0
            on_axis = rad < 1.0e-9 * length
            fold = np.where(on_axis, 0.0, fold)
            P = np.stack([P[:, 0], rad, fold * length], axis=1)
        keys.append(np.round(P / (1.0e-9 * length)).astype(np.int64))
        sums.append(s.reshape(-1, 3))
        counts.append(n.reshape(-1))
        shapes.append(X.shape[:3])
    key = np.concatenate(keys)
    _, inverse = np.unique(key, axis=0, return_inverse=True)
    inverse = np.asarray(inverse).reshape(-1)
    size = int(inverse.max()) + 1
    n = np.bincount(inverse, np.concatenate(counts), size)
    v = np.concatenate(sums)
    mean = np.stack([np.bincount(inverse, v[:, d], size) / n for d in range(3)],
                    axis=1)[inverse]
    out, at = [], 0
    for shape in shapes:
        m = int(np.prod(shape))
        out.append(mean[at:at + m].reshape(shape + (3,)))
        at += m
    return out


#: Ekrana giden düğüm sayısının üst sınırı. Aşılırsa eksenel istasyonlar
#: seyreltilir (değer değişmez, düğüm atlanır) ve yanıtta yazılır.
MAX_FIELD_NODES = 260_000


def write_field(path, mesh, fields):
    """Düğüm bloklarını ham float32 (küçük uçlu) yazar; başlık yanıttadır.

    Her blok: x, y, z [m], Mach, p [Pa], T [K]; sırası [değişken][i][j][k].
    """
    nodes = sum(int(np.prod(f.shape[:3])) for f in fields)
    stride = max(1, math.ceil(nodes / MAX_FIELD_NODES))
    blocks, offset = [], 0
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    with open(path, 'wb') as handle:
        for block, f in zip(mesh['blocks'], fields):
            ni = f.shape[0]
            keep = np.unique(np.append(np.arange(0, ni, stride), ni - 1))
            f = f[keep]
            data = np.concatenate([np.moveaxis(block['nodes'][keep], -1, 0),
                                   np.moveaxis(f, -1, 0)]).astype('<f4')
            handle.write(data.tobytes())
            blocks.append({'shape': list(f.shape[:3]), 'offset': offset})
            offset += data.size
            low = np.minimum(low, f.min(axis=(0, 1, 2)))
            high = np.maximum(high, f.max(axis=(0, 1, 2)))
    names = ('mach', 'pressure_pa', 'temperature_k')
    return {
        'schema': 'hrma-cfd3d-field/1', 'dtype': 'float32-le',
        'variables': ['x_m', 'y_m', 'z_m', *names], 'blocks': blocks,
        'values': offset, 'axial_stride': stride,
        'wall_blocks': sorted({p['block'] for p in mesh['patches']
                               if p['kind'] in WALL_KINDS}),
        'range': {k: [float(a), float(b)] for k, a, b in zip(names, low, high)},
        'basis': ('Node values are the equal-weight mean of the surrounding '
                  'cell values; colours and the cursor read these.'),
    }


# --- koşu ---------------------------------------------------------------------

def _viscous_solver(native, mesh, case, transport):
    return native.ns3.NavierStokes3D(
        mesh, gamma=case['gas']['gamma'], R=case['gas']['R'], viscous=dict(
            law='power', mu_ref=transport.mu_ref, T_ref=transport.T_ref,
            exponent=transport.viscosity_exponent, prandtl=transport.prandtl,
            prandtl_turbulent=transport.prandtl_turbulent, turbulent=True))


def wall_layer(case):
    """Sürtünmeli koşunun duvar ve taşınım girdisi; sürtünmesizde None."""
    if case['model'] != 'viscous':
        return None
    from hrma.cfd.gas_transport import resolve_gas_transport
    gas = case['gas']
    return {'T_wall': case['wall_temperature'],
            'first_cell_m': VISCOUS_FIRST_CELL_M[case['level']],
            'freestream_ratio': 3.0,                # ν̃/ν 3–5 (NASA TMR, SA)
            'transport': resolve_gas_transport(
                gamma=gas['gamma'], T_ref=gas['T0'],
                molecular_weight=R_UNIVERSAL / gas['R'])}


def solve(native, mesh, case, viscous=None, progress=None, time_budget_s=0.0):
    """3B kararlı çözüm; dönen: (çözücü, rapor)."""
    gas = case['gas']
    options = dict(tol_residual=RESIDUAL_TOLERANCE, settle_tol=SETTLE_TOLERANCE,
                   max_steps=3000, max_residual_calls=100000)
    ladder = gate.CFL_LADDER
    if viscous:
        solver = _viscous_solver(native, mesh, case, viscous['transport'])
        options.update(gmres_max_iterations=40, settle_tol=1.0e-5)
        ladder = VISCOUS_CFL_LADDER
    else:
        solver = native.e3.Euler3D(
            mesh, gamma=gas['gamma'], R=gas['R'],
            boundary_order=gate.REFERENCE_BOUNDARY_ORDER)
    U0 = initial_state(mesh, case['contour'], gas, viscous)

    def attempt(state, chosen):
        return solver.solve_steady(state, options=chosen, progress=progress,
                                   time_budget_s=time_budget_s)
    return solver, gate.climb(attempt, U0, options, ladder)


def friction_refusal(y_plus_max):
    """Cidar tabakası çözüldüyse ``None``; değilse ``{code, y_plus, limit}``.

    Sürtünme ilk hücredeki gradyandır; ilk hücre viskoz alt tabakadan kalınsa
    olduğundan küçük okunur. Sınır 2B uçla ortaktır (``wall_output``).
    """
    from hrma.cfd.wall_output import Y_PLUS_WALL_RESOLVED
    if math.isfinite(y_plus_max) and y_plus_max <= Y_PLUS_WALL_RESOLVED:
        return None
    return {'code': 'wall_not_resolved', 'limit': Y_PLUS_WALL_RESOLVED,
            'y_plus': y_plus_max if math.isfinite(y_plus_max) else None}


def _tick(progress, stage, tolerance):
    """Çözücünün kendi sayacını iş ilerlemesine çevirir. Toplam bilinmez,
    bu yüzden kesir yazılmaz; kalıntı ve hedefi yazılır."""
    if progress is None:
        return None

    def tell(p):
        progress(stage, int(p['evaluations']), None,
                 {'residual': float(p['residual']), 'target': tolerance})
        return True
    return tell


class _Reference:
    """2B kıyas koşusu, kendi iş parçacığında."""

    def __init__(self, native, case, progress):
        self._stop = self._show = False
        self._value = self._error = None
        tell = _tick(progress, 'reference2d',
                     gate.REFERENCE_RESIDUAL_TOLERANCE)

        def tick(p):
            if self._show and tell is not None:
                tell(p)
            return not self._stop

        def work():
            try:
                self._value = gate.reference_2d(
                    native, case['contour'], case['gas'],
                    p_back=case['p_back'], progress=tick)
            except BaseException as exc:      # çağırana result() ile iletilir
                self._error = exc
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True
        self._thread.join()

    def result(self):
        self._show = True
        self._thread.join()
        if self._error is not None:
            raise self._error
        return self._value


def run(request, field_path=None, progress=None, time_budget_s=0.0):
    """Tek koşu. Dönen sözlük JSON'a yazılabilir; ret ``refused`` alanındadır."""
    try:
        return _run(request, field_path, progress, time_budget_s)
    except RunRefused as exc:
        return {'schema': SCHEMA, 'status': 'rejected',
                'refused': {'code': exc.code, 'message': str(exc),
                            'field': exc.field, 'values': exc.values}}


def _run(request, field_path, progress, time_budget_s):
    started = time.perf_counter()
    case = read_request(request)
    if case['p_back'] is not None:
        check_back_pressure(case['p_back'],
                            shock_limit(case['contour'], case['gas']))
    native = load_native()
    threads = set_threads(native, _number(request, 'cfd_threads', 0, 33,
                                          required=False))
    if progress is not None:
        progress('mesh')
    try:
        mesh = build_mesh(case)
    except m3.MeshError as exc:
        raise RunRefused('mesh_refused', str(exc)) from exc
    sector = DOMAINS[case['domain']]
    copies = sector or 1
    t_mesh = time.perf_counter()

    viscous = wall_layer(case)
    # 2B kıyas koşusu 3B ile aynı anda, ikinci iş parçacığında: ikisi de
    # C++'ta koşar ve GIL'i bırakır. Sayacı 3B bitince ekrana çıkar.
    reference = _Reference(native, case, progress)
    try:
        solver, report = solve(native, mesh, case, viscous,
                               _tick(progress, 'solve3d', RESIDUAL_TOLERANCE),
                               time_budget_s)
    except BaseException:
        reference.stop()
        raise
    U = report['U']
    found = measure(solver, mesh, U, case['gas'], copies)
    balanced = abs(found['mass_balance_rel']) <= MASS_BALANCE_TOLERANCE
    converged = bool(report['converged']) and balanced
    t_solve = time.perf_counter()
    if converged:
        # 1B sınır geçildi; kesin sözü çözülen alanın kendi çıkışı söyler.
        try:
            check_back_pressure(case['p_back'], found['shock_limit_pa'])
        except RunRefused:
            reference.stop()
            raise

    result = {
        'schema': SCHEMA,
        'status': 'ok' if converged else 'not_converged',
        'level': case['level'], 'domain': case['domain'],
        'model': case['model'], 'sector': sector,
        'mesh': {'cells': int(m3.cell_count(mesh)),
                 'blocks': len(mesh['blocks']),
                 'axial_cells': int(mesh['blocks'][0]['nodes'].shape[0] - 1),
                 'n_core': LEVELS[case['level']],
                 'x_throat_m': float(mesh['meta']['x_throat_m']),
                 'r_throat_m': float(mesh['meta']['r_throat_m'])},
        'inputs': dict({k + s: v for (k, v), s in zip(
            case['gas'].items(), ('_pa', '_k', '', '_j_kgk'))},
            wall_temperature_k=case['wall_temperature'],
            back_pressure_pa=case['p_back']),
        'back_pressure': back_pressure_record(case, found['shock_limit_pa'],
                                              found),
        'convergence': {
            'converged': converged, 'reason': str(report['reason']),
            'residual': float(report['residual']),
            'residual_target': RESIDUAL_TOLERANCE,
            'evaluations': report['calls_total'],
            'cfl_caps': report['cfl_caps'],
            'mass_balance_rel': found['mass_balance_rel'],
            'mass_balance_target': MASS_BALANCE_TOLERANCE,
            'history': report['history_total']},
        'mass_flow_kg_s': found['mass_flow_kg_s'],
        'thrust_vacuum_n': found['thrust_vacuum_n'],
        'wall': {'x_m': found['wall_x_m'].tolist(),
                 'pressure_pa': found['wall_pressure_pa'].tolist(),
                 'circumferential_spread_rel':
                     found['wall_pressure_spread_rel'].tolist()},
        'stations': stations(mesh, U, case['gas']),
        'heat_flux_w_m2': None,
        'heat_flux_status': 'not_evaluated',
        'heat_flux_basis': (
            'Wall heat flux is not shown: this mesh does not resolve the '
            'thermal layer (it needs a first cell of about 1 um and at least '
            '120 axial stations).'),
        'field': None, 'field_reason': None, 'gate': None,
        'not_modelled': ['chemistry', 'condensed_phase', 'radiation',
                         'external_jet'],
    }
    if case['model'] == 'inviscid':
        result['not_modelled'].insert(0, 'viscosity')
    else:
        shear = np.concatenate([np.asarray(solver.wall(q)['shear'])
                                for q in found['wall_patches']], axis=2)
        area = found['wall_areas_m2']
        y_plus = float(max(np.max(solver.wall(q)['y_plus'])
                           for q in found['wall_patches']))
        result['wall']['y_plus_max'] = y_plus
        # Cidara etkiyen eksenel sürtünme kuvveti; itkiyi bu kadar azaltır.
        # Kapı (gate.judge) momentum dengesini bununla kurar.
        found['friction_axial_n'] = float(
            abs(np.sum(shear[0] * area)) * copies)
        withheld = friction_refusal(y_plus)
        result['friction_withheld'] = withheld
        # Cidar tabakası çözülmediyse sayı ve eğri yayımlanmaz, neden yazar.
        result['friction_axial_n'] = None if withheld \
            else found['friction_axial_n']
        result['wall']['shear_pa'] = None if withheld else (
            np.sum(np.linalg.norm(shear, axis=0) * area, 1)
            / area.sum(1)).tolist()

    if not converged:
        reference.stop()
        result['field_reason'] = 'not_converged'
    else:
        try:
            ref = reference.result()
        except gate.ReferenceNotConverged as exc:
            result['field_reason'] = 'reference_not_converged'
            result['gate'] = {'verdict': 'not_evaluated', 'basis': str(exc)}
        else:
            result['gate'] = gate.judge(
                found, ref, case['gas']['P0'],
                friction_shown=not result.get('friction_withheld'))
            result['reference_2d'] = {
                'grid': ref['grid'], 'model': ref['model'],
                'seconds': ref['seconds'],
                'residual': ref['residual'],
                'wall': {'x_m': ref['wall_x_m'].tolist(),
                         'pressure_pa': ref['wall_pressure_pa'].tolist()}}
            if result['gate']['verdict'] != 'within_band':
                result['field_reason'] = 'outside_band'
            elif field_path:
                if progress is not None:
                    progress('field')
                values = node_fields(mesh, U, case['gas'],
                                     360.0 / sector if sector else None)
                result['field'] = write_field(field_path, mesh, values)
    done = time.perf_counter()
    result['threads'] = threads
    result['timing_s'] = {'mesh': t_mesh - started, 'solve3d': t_solve - t_mesh,
                          'gate_and_field': done - t_solve,
                          'total': done - started}
    result['load_average_1min'] = (os.getloadavg()[0]
                                   if hasattr(os, 'getloadavg') else None)
    return result

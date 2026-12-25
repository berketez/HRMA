# -*- coding: utf-8 -*-
"""Nozul duvar ısı akısı: sürtünmeli, türbülanslı 2B çözüm (yerel çekirdek) + hüküm.

İş ``hrma.utils.job_process`` ile ayrı süreçte koşmak üzere yazıldı::

    ProcessJob('hrma.cfd.wall_heat:run', {'request': gövde}, …)

``request``: ``/api/cfd/nozzle`` gövdesinin alanları (``nozzle_contour``, ``P0_Pa``,
``T0_K``, ``gamma``, ``R_J_per_kgK``) + ``wall_temperature_K``: gazın değdiği yüzeyin
sıcaklığı, tek sayı ya da kontur eksenindeki eğri ``{'z_m': [...], 'T_K': [...]}``.
Girdinin ikinci bir adı ya da varsayılanı yoktur.

Üç ağ art arda çözülür (kaba çözüm inceye taşınır); model SA-neg, duvar sabit
sıcaklıkta ve kaymaz. Hüküm ``wall_heat_gate.verdict``indir: ``withheld`` ise ısı akısı
dizisi yanıta GİRMEZ, yalnız neden yazar. Yanında HRMA'nın Bartz bağıntısı aynı
istasyonlarda, aynı duvar sıcaklığı ve taşınımla verilir.

SÜRTÜNME aynı koşudan gelir: F = ∮ τ_w·ê_z dA, duvar yüzlerinin toplamı. Kendi hükmü
vardır (``wall_heat_gate.friction_verdict``); ısı akısı kapalıyken de verilir. Tutmazsa
kuvvet de τ_w eğrisi de yanıta girmez.

KAPSAM. Isıl olarak mükemmel, bileşimi donmuş gaz; ışınım, film soğutma, pürüzlülük,
is birikintisi ve parçacık yok. Kontur oda sonundan başlar: sınır tabaka orada sıfırdan
doğar, girişten ``INLET_SKIP_THROAT_RADII`` boğaz yarıçapına kadarki istasyonlar okunmaz.
"""

from __future__ import annotations

import math

import numpy as np

from hrma.cfd import wall_heat_gate as gate

SCHEMA = 'hrma-wall-heat/1'

#: Ağ düzeyleri: hedef y⁺ (boğaz, ilk hücre merkezi), ışınsal hücre. Hedef, ilk hücre
#: kalınlığını Bartz'ın sürtünme kestirimiyle seçmek içindir; ölçülen y⁺ hükme girer.
GRIDS = ({'y_plus': 4.0, 'nj': 40}, {'y_plus': 2.0, 'nj': 56},
         {'y_plus': 1.2, 'nj': 72})
#: En büyük eksenel adım = nozul boyu / bu sayı.
AXIAL_CELLS = 90
#: Komşu eksenel hücre oranının üst sınırı.
AXIAL_GROWTH = 1.2
#: Girişten bu kadar boğaz yarıçapı içerideki istasyonlar yayımlanmaz (sınır tabaka
#: girişte sıfır kalınlıkla başlar, q orada ağla büyür). KARARIMIZ, literatür değeri değil.
INLET_SKIP_THROAT_RADII = 0.5

#: Duvar sıcaklığı eğrisi konturun iki ucunda en çok bu kadar (kontur boyunun kesri)
#: eksik kalabilir; o şeritte uç değer kullanılır, daha büyük boşluk ret alır. KARARIMIZ.
WALL_CURVE_END_GAP = 0.05

#: Giriş türbülansı: μ_t/μ (VARSAYIM; motorda ölçülmedi, deney kıyasında da bu değer).
INLET_EDDY_VISCOSITY_RATIO = 10.0
#: Viskoz Δt katsayısı (``steady.DEFAULT_C_VISC`` ile aynı).
C_VISC = 4.0

#: Çözücü, hükmün kalıntı sınırının biraz altında durur. Daha derini istenmez: en ince
#: ağda sınırlayıcının kırıkları kalıntıyı 4e-7 dolayında tutabiliyor (sıvı örnek, ölçüldü).
STOP_RESIDUAL = 0.8 * gate.RESIDUAL_LIMIT
#: Algoritma ayarları (kökü değiştirmez; ölçüm: native/cfd/tools/duvar_isisi).
COUPLED = {'sa_implicit': 'sweep', 'sa_cfl': 1.0e5, 'sa_steps': 10,
           'mean_steps': 3, 'anderson': 12, 'max_cycles': 60, 'tol_sa': STOP_RESIDUAL}
OPTIONS = {'tol_residual': STOP_RESIDUAL, 'settle_tol': 1.0e-6,
           'max_residual_calls': 2000000}
#: AŞAMALAR. Her ağ sırayla üç aşamadan geçer; her aşama öncekinin alanından başlar ve
#: sınırı ÇEVRİM sayısıdır, süre değil: yol makinenin yükünden bağımsızdır. Yakınsayan
#: aşamada durulur.
#: 1) kısa çevrimler (3 Newton adımı): alan yerine oturur, kalıntı 1e-3 dolayına iner.
#: 2) ν̃ dondurulur, akış tek başına sonuna kadar çözülür. NEDEN (ÖLÇÜLDÜ, hibrit örnek,
#:    kaba ağ, 24 Ara 2026): 1. aşama sürdürülünce kalıntı 1e-4'te kalıyor (200+ çevrim);
#:    odadaki M ≈ 0,05 büyük CFL ister ve CFL ancak kalıntı indikçe büyür. ν̃ sabitken
#:    akış aynı alandan 30 adımda 1,4e-3'ten 4e-7'ye indi, CFL 3e3'ten 1e5'e çıktı.
#: 3) derin çevrimler (15 Newton adımı, büyük CFL) + Anderson: ikisi birlikte oturur.
#: 2 ve 3 yinelenir: ince ağda (hibrit örnek, 366×72) derin çevrimler 9e-6'da takıldı,
#:    sınırlayıcının kırığını yine dondurulmuş aşamanın küçükten büyüyen CFL'i geçirir.
#: ν̃ güncellemesini donduran ayar: adım boyu sıfıra yakın (kökü değiştirmez, 3. aşama açar).
FROZEN_TURBULENCE = {'sa_steps': 1, 'sa_cfl': 1.0e-9}
MEAN_ONLY = ({}, dict(FROZEN_TURBULENCE, anderson=0, mean_steps=200, max_cycles=1))
DEEP = ({'cfl_start': 1.0e4, 'startup_max_steps': 0, 'gmres_max_iterations': 60},
        {'anderson_start': 1.0, 'mean_steps': 15, 'max_cycles': 16})
STAGES = (({}, {'anderson_start': 1.0e-3, 'max_cycles': 25}), *(MEAN_ONLY, DEEP) * 4)
#: İnce ağlar kaba çözümden başlar: ilk aşama kısadır.
FINE_STAGES = (({}, {'anderson_start': 1.0e-3, 'max_cycles': 15}), *(MEAN_ONLY, DEEP) * 4)
#: Birinci aşamanın sonunda akış kalıntısı bunun altındaysa kısa çevrimler iniyor demektir:
#: 2 ve 3'e geçmeden aynı yolla sürdürülür (sıvı örnek: üç ağda da böyle oturdu; 2 ve 3 ile
#: en ince ağda 2e-5'te kaldı, ölçüldü). CFL kaldığı yerden alınır.
SMOOTH_RESIDUAL = 3.0e-4
SMOOTH = {'anderson_start': 1.0e-3, 'max_cycles': 60}
#: İlk aşama ıraksarsa (katı örnek: ν̃ sınırsız büyüdü, ölçüldü) baştan, küçük türbülans
#: adımı ve CFL tavanıyla başlanır.
GENTLE_START = (dict(cfl_max=100.0, residual_growth=10.0, cfl_floor=1.0e-4),
                {'sa_cfl': 20.0, 'sa_steps': 5, 'anderson': 0, 'max_cycles': 60})
DIVERGED = ('cfl_floor', 'residual_nonfinite')
#: Ağ başına süre sınırı [s].
TIME_BUDGET_S = 600.0
#: Çözücü sayacının ekrana en sık yazılma aralığı [s].
PROGRESS_INTERVAL_S = 1.0


class WallHeatRefused(ValueError):
    """Girdi ya da ortam nedeniyle koşu başlamadı. ``code`` makine adı."""

    def __init__(self, code, message, field=None):
        super().__init__(message)
        self.code = code
        self.field = field


def _number(request, key, low, high=math.inf):
    raw = request.get(key)
    if raw is None or raw == '':
        raise WallHeatRefused('missing_input', f"'{key}' is required.", key)
    if isinstance(raw, (bool, np.bool_)):
        raise WallHeatRefused('invalid_input', f"'{key}' must be a number.", key)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise WallHeatRefused('invalid_input', f"'{key}' must be a number.",
                              key) from None
    if not (math.isfinite(value) and low < value < high):
        raise WallHeatRefused(
            'invalid_input', f"'{key}' = {value:g} is outside ({low:g}, {high:g}).",
            key)
    return value


def _wall_temperature(raw, contour, T0):
    """``wall_temperature_K`` → (z [m], T [K]) dizileri; tek sayı iki uçlu sabit eğridir."""
    key, z0, z1 = 'wall_temperature_K', float(contour[0, 0]), float(contour[-1, 0])
    if not isinstance(raw, dict):
        value = _number({key: raw}, key, 0.0, T0)
        return np.array([z0, z1]), np.array([value, value])
    try:
        z, T = np.asarray(raw['z_m'], dtype=float), np.asarray(raw['T_K'], dtype=float)
    except (KeyError, TypeError, ValueError):
        z = T = np.empty(0)
    if (z.ndim != 1 or z.shape != T.shape or len(z) < 2 or not np.all(np.isfinite(z))
            or not np.all(np.isfinite(T)) or np.any(np.diff(z) <= 0.0)
            or np.any(T <= 0.0) or np.any(T >= T0)):
        raise WallHeatRefused(
            'invalid_input', f"'{key}' as a curve needs 'z_m' (m, increasing) and 'T_K' of the "
            f'same length, every temperature between 0 and T0 = {T0:g} K.', key)
    gap = WALL_CURVE_END_GAP * (z1 - z0)
    if z[0] > z0 + gap or z[-1] < z1 - gap:
        raise WallHeatRefused(
            'wall_curve_too_short', f"'{key}' covers {z[0]:g} to {z[-1]:g} m; the nozzle runs "
            f'from {z0:g} to {z1:g} m.', key)
    return z, T


def wall_temperature_at(case, z):
    """Verilen z'lerde duvar sıcaklığı [K] (doğrusal; uçlarda uç değer)."""
    return np.interp(z, *case['T_wall'])


def read_request(request):
    """Gövdeyi denetler; dönen sözlük koşunun tek girdisidir (SI)."""
    if not isinstance(request, dict):
        raise WallHeatRefused('invalid_input', 'the request body must be an object')
    box = request.get('nozzle_contour')
    points = box.get('points') if isinstance(box, dict) else box
    if points is None:
        raise WallHeatRefused('missing_input', "'nozzle_contour.points' is required.",
                              'nozzle_contour')
    try:
        contour = np.asarray(points, dtype=float)
    except (TypeError, ValueError):
        contour = np.empty(0)
    if (contour.ndim != 2 or contour.shape[1:] != (2,) or len(contour) < 4
            or not np.all(np.isfinite(contour)) or np.any(np.diff(contour[:, 0]) <= 0.0)
            or np.any(contour[:, 1] <= 0.0)):
        raise WallHeatRefused(
            'invalid_input', "'nozzle_contour' must be at least four finite [z, r] points in "
            'metres with increasing z and positive r.', 'nozzle_contour')
    throat = int(np.argmin(contour[:, 1]))
    if throat in (0, len(contour) - 1):
        raise WallHeatRefused('invalid_input', 'the contour has no throat between its ends.',
                              'nozzle_contour')
    T0 = _number(request, 'T0_K', 0.0)
    return {'contour': contour, 'throat': throat,
            'P0': _number(request, 'P0_Pa', 0.0), 'T0': T0,
            'gamma': _number(request, 'gamma', 1.0, 2.0),
            'R': _number(request, 'R_J_per_kgK', 0.0),
            'T_wall': _wall_temperature(request.get('wall_temperature_K'), contour, T0)}


def characteristic_velocity(gamma, R, T0):
    """İdeal c* [m/s] (Sutton & Biblarz Denk. 3-32; HRMA'nın kendi biçimi)."""
    g = gamma
    return math.sqrt(R * T0 / g) * ((g + 1.0) / 2.0) ** ((g + 1.0) / (2.0 * (g - 1.0)))


def bartz_stations(case, transport, radius, wall_K, c_star):
    """HRMA'nın Bartz bağıntısı, istasyon istasyon: (h_g [W/m²K], q [W/m²]).

    Formül burada YAZILMAZ: ``HeatTransferAnalyzer._bartz_coefficient``. Mach, 1B alan
    bağıntısından (Bartz'ın kendi tanımı); boğaz eğriliği ürünün varsayımı R_c = 1,5 r_t.
    """
    from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer
    from hrma.cfd.steady import mach_from_area_ratio
    analyzer = HeatTransferAnalyzer()
    gas = {'gas_viscosity': transport.mu_ref, 'gas_cp': transport.cp,
           'prandtl': transport.prandtl, 'gamma': case['gamma']}
    r_t = float(case['contour'][case['throat'], 1])
    i_t = int(np.argmin(radius))
    h = np.empty(len(radius))
    q = np.empty(len(radius))
    for i, r in enumerate(radius):
        ratio = max((r / r_t) ** 2, 1.0)
        mach = mach_from_area_ratio(ratio, case['gamma'], supersonic=i > i_t)
        h[i] = analyzer._bartz_coefficient(2.0 * r_t, case['P0'], c_star, gas, case['T0'],
                                           wall_K[i], 0.75, 1.0 / ratio, mach)
        q[i] = h[i] * (analyzer._adiabatic_wall_temperature(case['T0'], gas, mach)
                       - wall_K[i])
    return h, q


def first_cell(case, transport, y_plus):
    """Boğazda istenen y⁺'ı (hücre merkezi) veren ilk hücre KALINLIĞI [m].

    Sürtünme, Bartz'ın h'ından Reynolds–Colburn benzeşimiyle: τ_w = h Pr^(2/3) u_e/c_p.
    Yalnız ağ seçimidir; koşunun ölçülen y⁺'ı ayrıca hükme girer.
    """
    g = case['gamma']
    c_star = characteristic_velocity(g, case['R'], case['T0'])
    r_t = np.array([case['contour'][case['throat'], 1]])
    T_w = float(wall_temperature_at(case, case['contour'][case['throat'], 0]))
    h = bartz_stations(case, transport, r_t, [T_w], c_star)[0][0]
    u_e = math.sqrt(g * case['R'] * case['T0'] * 2.0 / (g + 1.0))
    tau = h * transport.prandtl ** (2.0 / 3.0) * u_e / transport.cp
    p_w = case['P0'] * (2.0 / (g + 1.0)) ** (g / (g - 1.0))
    rho_w = p_w / (case['R'] * T_w)
    return 2.0 * y_plus * float(transport.viscosity(T_w)) / math.sqrt(rho_w * tau)


def build_grid(case, nj, first_cell_m):
    """Eksenel adımı duvar eğriliğine bağlı ağ: |R''| dz²/4 ≤ ilk hücre/2.

    İki komşu hücre merkezinin ortası, yüzün ortasından R'' dz²/4 kadar kaçıktır; bu
    kaçıklık ilk hücreye yaklaşınca çekirdek soğuk duvarda "yüzde T ≤ 0" deyip koşuyu
    reddeder (ölçüldü, A29). Döner: (AxisymGrid, boğaz düğümünün dizini).
    """
    from hrma.cfd.grid_axisym import build_grid_from_wall, wall_radius_at
    c = case['contour']
    x = np.linspace(c[0, 0], c[-1, 0], 20001)
    step = x[1] - x[0]
    try:
        r = wall_radius_at(c[:, 0], c[:, 1], x, 'c2')
    except ValueError as exc:
        raise WallHeatRefused('contour_not_smooth', str(exc), 'nozzle_contour') from exc
    bend = np.abs(np.gradient(np.gradient(r, step), step))
    dz = np.minimum((x[-1] - x[0]) / AXIAL_CELLS,
                    np.sqrt(2.0 * first_cell_m / np.maximum(bend, 1e-9)))
    dz[0] = min(dz[0], max(40.0 * first_cell_m, 5.0e-5))
    limit = (AXIAL_GROWTH - 1.0) * step
    for i in range(1, len(x)):
        dz[i] = min(dz[i], dz[i - 1] + limit)
    for i in range(len(x) - 2, -1, -1):
        dz[i] = min(dz[i], dz[i + 1] + limit)
    count = np.concatenate([[0.0], np.cumsum(0.5 * (1.0 / dz[1:] + 1.0 / dz[:-1]) * step)])
    z_t = c[case['throat'], 0]
    i_t = int(np.argmin(np.abs(x - z_t)))
    n1 = int(math.ceil(count[i_t]))
    n2 = int(math.ceil(count[-1] - count[i_t]))
    z = np.concatenate([np.interp(np.linspace(0.0, count[i_t], n1 + 1), count, x),
                        np.interp(np.linspace(count[i_t], count[-1], n2 + 1), count, x)[1:]])
    z[0], z[n1], z[-1] = c[0, 0], z_t, c[-1, 0]
    wall = wall_radius_at(c[:, 0], c[:, 1], z, 'c2')
    return build_grid_from_wall(z, wall, nj, first_cell_m=first_cell_m,
                                stretch='geometric'), n1


def _wall_faces(grid):
    """Duvar yüzlerinin ortası: (z, r)."""
    return (0.5 * (grid.Z[1:, -1] + grid.Z[:-1, -1]),
            0.5 * (grid.R[1:, -1] + grid.R[:-1, -1]))


def _wall_distance(grid):
    wall = 0.5 * (grid.R[1:, -1] + grid.R[:-1, -1])
    return wall[:, None] - grid.r_centers


def _primitives(U, gamma, R):
    rho = U[..., 0]
    uz, ur = U[..., 1] / rho, U[..., 2] / rho
    p = (gamma - 1.0) * (U[..., 3] - 0.5 * rho * (uz ** 2 + ur ** 2))
    return rho, uz, ur, p, p / (rho * R)


def initial_state(case, grid, first_cell_m):
    """1B izantropik alan + tanh duvar tabakası (yalnız BAŞLANGIÇ tahmini)."""
    from hrma.cfd.steady import _isentropic_initial_state
    g, R = case['gamma'], case['R']
    U = _isentropic_initial_state(grid, case['P0'], case['T0'], g, R)[0]
    _, uz, ur, p, T = _primitives(U, g, R)
    f = np.tanh(_wall_distance(grid) / (40.0 * first_cell_m))
    T_w = wall_temperature_at(case, _wall_faces(grid)[0])[:, None]
    T = T_w + (T - T_w) * f
    rho, uz, ur = p / (R * T), uz * f, ur * f
    return np.ascontiguousarray(np.stack(
        [rho, rho * uz, rho * ur, p / (g - 1.0) + 0.5 * rho * (uz ** 2 + ur ** 2)], -1))


def transfer(coarse, field, grid):
    """Kaba ağdaki alanı ince ağa taşır: sütunda ln(duvar uzaklığı), sonra z doğrusal."""
    zc = coarse.z_centers[:, 0]
    yc = np.log(_wall_distance(coarse))[:, ::-1]
    y, f = np.log(_wall_distance(grid)), field[:, ::-1]
    z = np.clip(grid.z_centers[:, 0], zc[0], zc[-1])
    k = np.clip(np.searchsorted(zc, z, side='right') - 1, 0, len(zc) - 2)
    t = (z - zc[k]) / (zc[k + 1] - zc[k])
    return np.ascontiguousarray([
        (1.0 - w) * np.interp(b, yc[a], f[a]) + w * np.interp(b, yc[a + 1], f[a + 1])
        for a, b, w in zip(k, y, t)])


def _inlet_chi(ratio):
    """μ_t/μ = χ f_v1(χ) = ratio → χ (SA'nın kendi bağıntısı; ikiye bölme)."""
    low, high = 1.0, 1.0e4
    for _ in range(200):
        x = 0.5 * (low + high)
        low, high = (x, high) if x ** 4 / (x ** 3 + 7.1 ** 3) < ratio else (low, x)
    return low


def exit_thrust(case, grid, U):
    """Çıkış düzleminin eksenel (vakum itkisi, yalnız momentum) akısı [N].

    Yüz durumu çözücünün ikinci mertebe sınır dışdeğeridir; ortam basıncı çıkarılmaz.
    """
    from hrma.cfd.euler_core import extrapolate_face_states
    rho, uz, ur, p, _ = _primitives(U[-2:], case['gamma'], case['R'])
    w = np.stack([rho, uz, ur, p], axis=-1)
    rho, uz, ur, p = np.moveaxis(extrapolate_face_states(w[-1], w[-2]), -1, 0)
    S = grid.face_i[-1]
    momentum = float(np.sum(rho * (uz * S[:, 0] + ur * S[:, 1]) * uz))
    return momentum + float(np.sum(p * S[:, 0])), momentum


def friction_force(grid, tau):
    """İtkiyi azaltan sürtünme kuvveti [N]: Σ τ_w·2πr·dz (ayrılmada τ_w negatif girer)."""
    return float(np.sum(tau * 2.0 * math.pi * _wall_faces(grid)[1] * np.diff(grid.Z[:, -1])))


def acceleration_parameter(case, grid, U, transport):
    """K = ν_e/u_e² · du_e/dz; kenar, duvardan 0,1 R_duvar içeride."""
    g, R = case['gamma'], case['R']
    rho, uz, _, _, T = _primitives(U, g, R)
    y = _wall_distance(grid)
    wall = y[:, 0] + grid.r_centers[:, 0]
    edge = lambda q: np.array([np.interp(0.1 * wall[i], y[i, ::-1], q[i, ::-1])  # noqa: E731
                               for i in range(grid.ni)])
    u = edge(uz)
    return transport.viscosity(edge(T)) / edge(rho) / u ** 2 * np.gradient(
        u, grid.z_centers[:, 0])


def _solve_stages(solver, U0, stages, watch, time_budget_s, extra):
    """Aşamalar art arda, her biri öncekinin alanından. Döner: son aşamanın raporu,
    yanında ``cycles_total`` ve ``runtime_total_s``."""
    cycles, spent, start = 0, 0.0, U0
    queue = list(stages)
    while queue:
        options, coupled = queue.pop(0)
        report = solver.solve(U0, options=dict(OPTIONS, **options),
                              coupled=dict(COUPLED, **coupled), progress=watch,
                              progress_interval_s=PROGRESS_INTERVAL_S,
                              time_budget_s=max(time_budget_s - spent, 1.0), **extra)
        cycles += len(report['cycles'])
        spent += float(report['runtime_s'])
        if report['reason'] == 'converged' or spent >= time_budget_s:
            break
        if report['reason'] in DIVERGED and U0 is start and not extra \
                and options is not GENTLE_START[0]:
            queue.insert(0, GENTLE_START)     # yalnız ilk aşamadan sonra, bir kez
            continue
        if U0 is start and report['residual'] <= SMOOTH_RESIDUAL:
            queue.insert(0, ({'cfl_start': max(report['steps'][-1]['cfl'], 1.0),
                              'startup_max_steps': 0}, SMOOTH))
        U0 = np.ascontiguousarray(report['U'])
        extra = {'nu_tilde': np.ascontiguousarray(report['nu_tilde'])}
    report['cycles_total'], report['runtime_total_s'] = cycles, spent
    return report


def solve_level(native, case, transport, mesh, previous=None, time_budget_s=TIME_BUDGET_S,
                watch=None):
    """Bir ağ: çözüm ve duvar dizileri. ``mesh``: (ağ, boğaz düğümü, ilk hücre [m]);
    ``previous``: bir önceki (kaba) düzeyin dönüşü; ``watch``: çözücünün kendi sayacı
    (``{'evaluations', 'residual', …}``) ile çağrılır."""
    grid, n1, d1 = mesh
    extra = {}
    if previous is None:
        U0 = initial_state(case, grid, d1)
    else:
        U0 = np.ascontiguousarray(np.stack(
            [transfer(previous['grid'], previous['U'][..., q], grid) for q in range(4)], -1))
        extra['nu_tilde'] = np.maximum(transfer(previous['grid'], previous['nu_tilde'], grid),
                                       1.0e-14)
    rho_in = float(np.mean(U0[0, :, 0]))
    z, r = _wall_faces(grid)
    T_w = wall_temperature_at(case, z)
    solver = native.solver.AxisymSolver(
        grid, gamma=case['gamma'], R=case['R'], P0=case['P0'], T0=case['T0'],
        boundary_order=gate.BOUNDARY_ORDER, viscous={
            'T_ref': transport.T_ref, 'mu_ref': transport.mu_ref, 'cp': transport.cp,
            'prandtl': transport.prandtl, 'prandtl_turbulent': transport.prandtl_turbulent,
            'viscosity_exponent': transport.viscosity_exponent, 'c_visc': C_VISC,
            'turbulence': gate.TURBULENCE_MODEL, 'wall_thermal': 'isothermal',
            'T_wall': T_w,
            'sa_nu_tilde_inf': _inlet_chi(INLET_EDDY_VISCOSITY_RATIO) * transport.mu_ref / rho_in})
    d = _solve_stages(solver, U0, STAGES if previous is None else FINE_STAGES, watch,
                      time_budget_s, extra)
    dz, dr = np.diff(grid.Z[:, -1]), np.diff(grid.R[:, -1])
    length = np.hypot(dz, dr)
    y1 = _wall_distance(grid)[:, -1] * dz / length
    rho_w = d['wall_pressure_Pa'] / (case['R'] * T_w)
    y_plus = np.sqrt(rho_w * np.abs(d['wall_shear_Pa'])) * y1 / transport.viscosity(T_w)
    r_t = float(case['contour'][case['throat'], 1])
    z_t = float(case['contour'][case['throat'], 0])
    s = (z - z_t) / r_t
    near = np.abs(s) < 1.5
    q = d['wall_heat_flux_W_m2']
    mdot = float(np.sum(d['U'][n1, :, 1] * grid.face_i[n1, :, 0]
                        + d['U'][n1, :, 2] * grid.face_i[n1, :, 1]))
    K = acceleration_parameter(case, grid, d['U'], transport)
    thrust, momentum = exit_thrust(case, grid, d['U'])
    kept = z > z[0] + INLET_SKIP_THROAT_RADII * r_t
    return {
        'grid': grid, 'U': d['U'], 'nu_tilde': d['nu_tilde'], 'z': z, 'r': r, 's': s, 'q': q,
        'tau': d['wall_shear_Pa'], 'y_plus': y_plus,
        'summary': {
            'axial_cells': int(grid.ni), 'radial_cells': int(grid.nj), 'first_cell_m': d1,
            'reason': d['reason'], 'residual': float(d['residual']),
            'turbulence_residual': float(d['sa_residual']),
            'cycles': d['cycles_total'], 'runtime_s': d['runtime_total_s'],
            'y_plus_throat_max': float(np.max(y_plus[near])),
            'peak_heat_flux_W_m2': float(np.max(q[near])),
            'peak_position_throat_radii': float(s[near][int(np.argmax(q[near]))]),
            'mass_flow_kg_s': mdot,
            'reynolds_throat': 4.0 * mdot / (math.pi * 2.0 * r_t * transport.mu_ref),
            'wall_to_total_temperature': float(np.min(T_w)) / case['T0'],
            'wall_to_total_temperature_max': float(np.max(T_w)) / case['T0'],
            'acceleration_max': float(np.max(K[(s > -6.0) & (s < 0.0) & (
                z > z[0] + INLET_SKIP_THROAT_RADII * r_t)])),
            'separated': bool(np.any(d['wall_shear_Pa'][s > 0.0] < 0.0)),
            'friction_force_n': friction_force(grid, d['wall_shear_Pa']),
            'thrust_vacuum_n': thrust, 'momentum_thrust_n': momentum,
            'y_plus_wall_max': float(np.max(y_plus[kept])),
        }}


def load_native():
    """Denetlenmiş yerel çekirdek; yoksa adlı ret."""
    from hrma import cfd_native
    try:
        return cfd_native.load('cfd')
    except cfd_native.NotAvailable as exc:
        raise WallHeatRefused(
            'native_core_missing', 'The native flow solver is not available in this copy of '
            f'HRMA: {exc.reason_en}') from exc


def _reporter(progress, done, total):
    """Çözücünün sayacı → işin ilerleme satırı: biten ağ sayısı, çözülen ağın sırası ve o
    andaki akış kalıntısı. Kesir yalnız biten ağdan; süre kestirimi yok."""
    if progress is None:
        return None
    def watch(state):
        progress('wall_mesh', done, total, {
            'march': done + 1, 'residual': state['residual'], 'target': gate.RESIDUAL_LIMIT})
    watch({'residual': None})
    return watch


def friction_block(levels, previous, keep, planned):
    """Yanıtın ``friction`` bloğu: hüküm, tuttuysa kuvvet, itki payı ve τ_w(z)."""
    from hrma.cfd.wall_output import SUTTON_FRICTION_BAND, SUTTON_FRICTION_BAND_CITATION
    last = levels[-1]
    ruling = gate.friction_verdict(last, levels[-2] if len(levels) > 1 else None,
                                   planned_grids=planned, solved_grids=len(levels),
                                   turbulence_model=gate.TURBULENCE_MODEL,
                                   boundary_order=gate.BOUNDARY_ORDER)
    out = dict(ruling, force_n=None, wall_shear_pa=None, share_of_vacuum_thrust=None,
               share_of_momentum_thrust=None, within_sutton_band=None,
               sutton_band=list(SUTTON_FRICTION_BAND),
               sutton_band_citation=SUTTON_FRICTION_BAND_CITATION,
               estimate_deviation_percent={
                   k: list(v) for k, v in gate.FRICTION_ESTIMATE_DEVIATION_PERCENT.items()},
               basis=('Integral of the wall shear stress of this run over the nozzle wall, '
                      'axial component. Smooth wall, frozen gas, full flow; no film cooling.'))
    if ruling['status'] == 'ok':
        share = last['friction_force_n'] / last['thrust_vacuum_n']
        out.update(force_n=last['friction_force_n'], share_of_vacuum_thrust=share,
                   share_of_momentum_thrust=last['friction_force_n'] / last['momentum_thrust_n'],
                   within_sutton_band=bool(
                       SUTTON_FRICTION_BAND[0] <= share <= SUTTON_FRICTION_BAND[1]),
                   wall_shear_pa=previous['tau'][keep].tolist())
    return out


def run(request, progress=None, native=None, enabled=None, grids=GRIDS):
    """İş girişi: ağ dizisi → hüküm → yayımlanacak diziler. Dönen sözlük JSON'dur."""
    from hrma.cfd.gas_transport import resolve_gas_transport
    from hrma.cfd3d.run3d import set_threads
    from hrma.constants import R_UNIVERSAL
    try:
        case = read_request(request)
        native = native or load_native()
        set_threads(native)     # işin OMP sınırı çekirdeğin değil, BLAS'ındır
    except WallHeatRefused as exc:
        return {'schema': SCHEMA, 'status': 'rejected',
                'refused': {'code': exc.code, 'message': str(exc), 'field': exc.field}}
    transport = resolve_gas_transport(gamma=case['gamma'], T_ref=case['T0'],
                                      molecular_weight=R_UNIVERSAL / case['R'])
    levels, previous = [], None
    try:
        for k, level in enumerate(grids):
            d1 = first_cell(case, transport, level['y_plus'])
            grid, n1 = build_grid(case, level['nj'], d1)
            previous = solve_level(native, case, transport, (grid, n1, d1), previous,
                                   watch=_reporter(progress, k, len(grids)))
            levels.append(previous['summary'])
            if not (levels[-1]['residual'] <= gate.RESIDUAL_LIMIT
                    and levels[-1]['turbulence_residual'] <= gate.RESIDUAL_LIMIT):
                break                       # sonraki ağ yakınsamamış alandan başlamaz
    except WallHeatRefused as exc:
        return {'schema': SCHEMA, 'status': 'rejected',
                'refused': {'code': exc.code, 'message': str(exc), 'field': exc.field}}
    last = levels[-1]
    ruling = gate.verdict(last, levels[-2] if len(levels) > 1 else None,
                          planned_grids=len(grids), solved_grids=len(levels),
                          turbulence_model=gate.TURBULENCE_MODEL,
                          boundary_order=gate.BOUNDARY_ORDER, enabled=enabled)
    r_t = float(case['contour'][case['throat'], 1])
    c_star = case['P0'] * math.pi * r_t ** 2 / last['mass_flow_kg_s']
    T_w = wall_temperature_at(case, previous['z'])
    h_b, q_b = bartz_stations(case, transport, previous['r'], T_w, c_star)
    keep = previous['z'] > previous['z'][0] + INLET_SKIP_THROAT_RADII * r_t
    out = {
        'schema': SCHEMA, 'status': 'ok', 'wall_heat_flux_status': ruling['status'],
        'wall_heat_flux_band_percent': ruling['band_percent'],
        'wall_heat_flux_reasons': ruling['reasons'], 'validity': ruling['validity'],
        'test_deviation_percent': ruling['test_deviation_percent'],
        'bartz_test_deviation_percent': ruling['bartz_test_deviation_percent'],
        'model': gate.TURBULENCE_MODEL, 'wall_temperature_K': T_w[keep].tolist(), 'grids': levels,
        'z_m': previous['z'][keep].tolist(), 'r_m': previous['r'][keep].tolist(),
        'bartz_heat_flux_W_m2': q_b[keep].tolist(), 'bartz_h_g_W_m2K': h_b[keep].tolist(),
        'heat_flux_W_m2': None, 'peak_heat_flux_W_m2': None,
        'friction': friction_block(levels, previous, keep, len(grids)),
    }
    if ruling['status'] != 'withheld':
        out['heat_flux_W_m2'] = previous['q'][keep].tolist()
        out['peak_heat_flux_W_m2'] = last['peak_heat_flux_W_m2']
    hidden = {name for name, shown in (     # sayı hiçbir alandan sızmasın
        ('peak_heat_flux_W_m2', ruling['status'] != 'withheld'),
        ('friction_force_n', out['friction']['status'] == 'ok')) if not shown}
    out['grids'] = [{k: v for k, v in g.items() if k not in hidden} for g in levels]
    return out

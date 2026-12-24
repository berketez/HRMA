# -*- coding: utf-8 -*-
"""Nozul duvar ısı akısı: sürtünmeli, türbülanslı 2B çözüm (yerel çekirdek) + hüküm.

İş ``hrma.utils.job_process`` ile ayrı süreçte koşmak üzere yazıldı::

    ProcessJob('hrma.cfd.wall_heat:run', {'request': gövde}, …)

``request``: ``/api/cfd/nozzle`` gövdesinin alanları (``nozzle_contour``, ``P0_Pa``,
``T0_K``, ``gamma``, ``R_J_per_kgK``) + ``wall_temperature_K``. Girdinin ikinci bir adı
ya da varsayılanı yoktur.

Üç ağ art arda çözülür (kaba çözüm inceye taşınır); model SA-neg, duvar sabit
sıcaklıkta ve kaymaz. Hüküm ``wall_heat_gate.verdict``indir: ``withheld`` ise ısı akısı
dizisi yanıta GİRMEZ, yalnız neden yazar. Yanında HRMA'nın Bartz bağıntısı aynı
istasyonlarda, aynı duvar sıcaklığı ve taşınımla verilir.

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

#: Giriş türbülansı: μ_t/μ (VARSAYIM; motorda ölçülmedi, deney kıyasında da bu değer).
INLET_EDDY_VISCOSITY_RATIO = 10.0
#: Viskoz Δt katsayısı (``steady.DEFAULT_C_VISC`` ile aynı).
C_VISC = 4.0

#: Algoritma ayarları (kökü değiştirmez; ölçüm: native/cfd/tools/duvar_isisi).
COUPLED = {'sa_implicit': 'sweep', 'sa_cfl': 1.0e5, 'sa_steps': 10,
           'mean_steps': 3, 'anderson': 12, 'max_cycles': 5000, 'tol_sa': 1.0e-7}
OPTIONS = {'tol_residual': 1.0e-7, 'settle_tol': 1.0e-7,
           'max_residual_calls': 2000000}
#: Kaba ağda sırayla denenen yollar (yumuşak başlangıç?, hızlandırma ayarı); yakınsayan
#: ilk yol ince ağlarda da kullanılır. ÖLÇÜLDÜ (24 Ara 2026, kaba ağ): deney lülesi ilk
#: yolla 18 s'de indi; hibrit örnek ikinciyle 6e-5'te (akış) kaldı; sıvı örnek yalnız
#: sönümlü yolla indi (70 s'de 2e-4).
ATTEMPTS = ((False, {'anderson_start': 1.0e-3}), (True, {'anderson_start': 0.03}),
            (False, {'anderson_start': 1.0, 'anderson_relax': 0.5}))
#: Yumuşak başlangıç: küçük türbülans adımı ve CFL tavanı. Doğrudan büyük adımla
#: başlayınca katı örnekte ν̃ sınırsız büyüdü (ölçüldü).
STARTUP_COUPLED = {'sa_implicit': 'sweep', 'sa_cfl': 20.0, 'sa_steps': 5,
                   'mean_steps': 3, 'max_cycles': 60, 'tol_sa': 1.0e-8}
STARTUP_OPTIONS = dict(OPTIONS, cfl_max=100.0, residual_growth=10.0, cfl_floor=1.0e-4)
#: Ağ başına süre sınırı [s].
TIME_BUDGET_S = 600.0
#: Kaba ağda deneme başına süre sınırı [s].
ATTEMPT_BUDGET_S = 150.0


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
            'T_wall': _number(request, 'wall_temperature_K', 0.0, T0)}


def characteristic_velocity(gamma, R, T0):
    """İdeal c* [m/s] (Sutton & Biblarz Denk. 3-32; HRMA'nın kendi biçimi)."""
    g = gamma
    return math.sqrt(R * T0 / g) * ((g + 1.0) / 2.0) ** ((g + 1.0) / (2.0 * (g - 1.0)))


def bartz_stations(case, transport, radius, c_star):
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
                                           case['T_wall'], 0.75, 1.0 / ratio, mach)
        q[i] = h[i] * (analyzer._adiabatic_wall_temperature(case['T0'], gas, mach)
                       - case['T_wall'])
    return h, q


def first_cell(case, transport, y_plus):
    """Boğazda istenen y⁺'ı (hücre merkezi) veren ilk hücre KALINLIĞI [m].

    Sürtünme, Bartz'ın h'ından Reynolds–Colburn benzeşimiyle: τ_w = h Pr^(2/3) u_e/c_p.
    Yalnız ağ seçimidir; koşunun ölçülen y⁺'ı ayrıca hükme girer.
    """
    g = case['gamma']
    c_star = characteristic_velocity(g, case['R'], case['T0'])
    r_t = np.array([case['contour'][case['throat'], 1]])
    h = bartz_stations(case, transport, r_t, c_star)[0][0]
    u_e = math.sqrt(g * case['R'] * case['T0'] * 2.0 / (g + 1.0))
    tau = h * transport.prandtl ** (2.0 / 3.0) * u_e / transport.cp
    p_w = case['P0'] * (2.0 / (g + 1.0)) ** (g / (g - 1.0))
    rho_w = p_w / (case['R'] * case['T_wall'])
    return 2.0 * y_plus * float(transport.viscosity(case['T_wall'])) / math.sqrt(rho_w * tau)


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
    T = case['T_wall'] + (T - case['T_wall']) * f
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


def _settled(report):
    return (report['residual'] <= gate.RESIDUAL_LIMIT
            and report['sa_residual'] <= gate.RESIDUAL_LIMIT)


def _first_solution(solver, U0):
    """Kaba ağ: ``ATTEMPTS`` sırayla. Hiçbiri yakınsamazsa kalıntısı en küçük olan döner."""
    best = None
    for startup, path in ATTEMPTS:
        start, extra = U0, {}
        if startup:
            first = solver.solve(U0, options=STARTUP_OPTIONS, coupled=STARTUP_COUPLED,
                                 time_budget_s=0.3 * ATTEMPT_BUDGET_S)
            start = np.ascontiguousarray(first['U'])
            extra = {'nu_tilde': np.ascontiguousarray(first['nu_tilde'])}
        report = solver.solve(start, options=OPTIONS, coupled=dict(COUPLED, **path),
                              time_budget_s=ATTEMPT_BUDGET_S, **extra)
        if _settled(report):
            return report, path
        worst = max(report['residual'], report['sa_residual'])
        if best is None or worst < best[0]:
            best = (worst, report, path)
    return best[1], best[2]


def solve_level(native, case, transport, mesh, previous=None, time_budget_s=TIME_BUDGET_S):
    """Bir ağ: çözüm ve duvar dizileri. ``mesh``: (ağ, boğaz düğümü, ilk hücre [m]);
    ``previous``: bir önceki (kaba) düzeyin dönüşü."""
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
    solver = native.solver.AxisymSolver(
        grid, gamma=case['gamma'], R=case['R'], P0=case['P0'], T0=case['T0'],
        boundary_order=gate.BOUNDARY_ORDER, viscous={
            'T_ref': transport.T_ref, 'mu_ref': transport.mu_ref, 'cp': transport.cp,
            'prandtl': transport.prandtl, 'prandtl_turbulent': transport.prandtl_turbulent,
            'viscosity_exponent': transport.viscosity_exponent, 'c_visc': C_VISC,
            'turbulence': gate.TURBULENCE_MODEL, 'wall_thermal': 'isothermal',
            'T_wall': np.full(grid.ni, case['T_wall']),
            'sa_nu_tilde_inf': _inlet_chi(INLET_EDDY_VISCOSITY_RATIO) * transport.mu_ref / rho_in})
    if previous is None:
        d, path = _first_solution(solver, U0)
    else:
        path = previous['path']
        d = solver.solve(U0, options=OPTIONS, coupled=dict(COUPLED, **path),
                         time_budget_s=time_budget_s, **extra)
    dz, dr = np.diff(grid.Z[:, -1]), np.diff(grid.R[:, -1])
    length = np.hypot(dz, dr)
    y1 = _wall_distance(grid)[:, -1] * dz / length
    rho_w = d['wall_pressure_Pa'] / (case['R'] * case['T_wall'])
    y_plus = np.sqrt(rho_w * np.abs(d['wall_shear_Pa'])) * y1 / float(
        transport.viscosity(case['T_wall']))
    z = 0.5 * (grid.Z[1:, -1] + grid.Z[:-1, -1])
    r = 0.5 * (grid.R[1:, -1] + grid.R[:-1, -1])
    r_t = float(case['contour'][case['throat'], 1])
    z_t = float(case['contour'][case['throat'], 0])
    s = (z - z_t) / r_t
    near = np.abs(s) < 1.5
    q = d['wall_heat_flux_W_m2']
    mdot = float(np.sum(d['U'][n1, :, 1] * grid.face_i[n1, :, 0]
                        + d['U'][n1, :, 2] * grid.face_i[n1, :, 1]))
    K = acceleration_parameter(case, grid, d['U'], transport)
    return {
        'path': path, 'grid': grid, 'U': d['U'], 'nu_tilde': d['nu_tilde'], 'z': z, 'r': r, 's': s, 'q': q,
        'tau': d['wall_shear_Pa'], 'y_plus': y_plus,
        'summary': {
            'axial_cells': int(grid.ni), 'radial_cells': int(grid.nj), 'first_cell_m': d1,
            'reason': d['reason'], 'residual': float(d['residual']),
            'turbulence_residual': float(d['sa_residual']),
            'cycles': len(d['cycles']), 'runtime_s': float(d['runtime_s']),
            'y_plus_throat_max': float(np.max(y_plus[near])),
            'peak_heat_flux_W_m2': float(np.max(q[near])),
            'peak_position_throat_radii': float(s[near][int(np.argmax(q[near]))]),
            'mass_flow_kg_s': mdot,
            'reynolds_throat': 4.0 * mdot / (math.pi * 2.0 * r_t * transport.mu_ref),
            'wall_to_total_temperature': case['T_wall'] / case['T0'],
            'acceleration_max': float(np.max(K[(s > -6.0) & (s < 0.0) & (
                z > z[0] + INLET_SKIP_THROAT_RADII * r_t)])),
            'separated': bool(np.any(d['wall_shear_Pa'][s > 0.0] < 0.0)),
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


def run(request, progress=None, native=None, enabled=None, grids=GRIDS):
    """İş girişi: ağ dizisi → hüküm → yayımlanacak diziler. Dönen sözlük JSON'dur."""
    from hrma.cfd.gas_transport import resolve_gas_transport
    from hrma.constants import R_UNIVERSAL
    try:
        case = read_request(request)
        native = native or load_native()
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
            if progress is not None:        # sayaç: kaçıncı ağ; bilinmeyen: 4 akış + ν̃
                progress('solve_mesh', k + 1, len(grids), {'unknowns': 5 * grid.ni * grid.nj})
            previous = solve_level(native, case, transport, (grid, n1, d1), previous)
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
    h_b, q_b = bartz_stations(case, transport, previous['r'], c_star)
    keep = previous['z'] > previous['z'][0] + INLET_SKIP_THROAT_RADII * r_t
    out = {
        'schema': SCHEMA, 'status': 'ok', 'wall_heat_flux_status': ruling['status'],
        'wall_heat_flux_band_percent': ruling['band_percent'],
        'wall_heat_flux_reasons': ruling['reasons'], 'validity': ruling['validity'],
        'test_deviation_percent': ruling['test_deviation_percent'],
        'model': gate.TURBULENCE_MODEL, 'wall_temperature_K': case['T_wall'], 'grids': levels,
        'z_m': previous['z'][keep].tolist(), 'r_m': previous['r'][keep].tolist(),
        'bartz_heat_flux_W_m2': q_b[keep].tolist(), 'bartz_h_g_W_m2K': h_b[keep].tolist(),
        'heat_flux_W_m2': None, 'peak_heat_flux_W_m2': None,
    }
    if ruling['status'] != 'withheld':
        out['heat_flux_W_m2'] = previous['q'][keep].tolist()
        out['peak_heat_flux_W_m2'] = last['peak_heat_flux_W_m2']
    else:                                   # sayı hiçbir alandan sızmasın
        out['grids'] = [{k: v for k, v in g.items() if k != 'peak_heat_flux_W_m2'}
                        for g in levels]
    return out

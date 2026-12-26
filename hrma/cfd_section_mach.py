# hrma/cfd_section_mach.py — 2B alandan 1B'ye indirgenen büyüklükler ve ağ belirsizliği
"""2B nozul alanını 1B sayılarla kıyaslanabilir hâle getirir (kart SK-4).

ÜÇ İŞ:

1. ``section_mach``: akı ağırlıklı kesit Mach'ı (CMME: kütlesi, eksenel
   momentumu ve enerjisi korunan düzgün akış). Hacim ağırlıklı
   ``section_average.mach``tan kurulan akılar 2B akılarla eşleşmez; 1B ile
   kıyas bu yüzden CMME ile yapılır.
2. ``nozzle_coefficients``: 2B debi katsayısı ve 2B/1B vakum özgül itki oranı.
3. ``resolution_statement``: aynı motorun üç ağlık ailesinde (C++ çekirdek)
   her büyüklüğün ağ yakınsama belirsizliği. GCI TEK YERDEN gelir:
   ``hrma.utils.gci``.

KAYNAKLAR
* CMME: Baurle vd., VULCAN-CFD Version 7.2.0 Theory Manual (NASA, 2022), §7,
  Denk. 78-79; iki kök ve seçimi Ek I. Okuma notu ve elle ölçüm:
  docs/arastirma/2026-10-05/notlar/CFD-2b/vulcan_7_2_teori.md.
* GCI: Celik vd., J. Fluids Eng. 130(7):078001, 2008 (``hrma/utils/gci.py``).
* 1B bağıntılar ``hrma.flow.quasi1d``ten ithal edilir, burada yazılmaz.

MODEL SINIRI. Aile SÜRTÜNMESİZDİR ve nozulu dolu akışla çözer (geri basınç
yok). Belirsizlik yalnız ağ (ayrıklaştırma) payıdır; model, gaz ve geometri
hatasını içermez.
"""

from __future__ import annotations

import functools
import math
import time

import numpy as np

__all__ = ['section_mach', 'nozzle_coefficients', 'family_grid',
           'resolution_statement', 'compare_published', 'converged_start',
           'native_march',
           'FAMILY_GRIDS',
           'STUDY_TIME_BUDGET_S', 'GCI_FS_CONSERVATIVE']

#: Üç ağ, kaba → ince; oran 2 ve iç içe. ÖLÇÜLDÜ (23 Ara 2026, dört motor, 2 iş
#: parçacığı, 1 dakikalık yük 67): aile 1,5-8,5 s. 256×48'e çıkan aile 7-31 s
#: sürüyor ve belirsizliği yarıya indiriyordu; kullanıcı beklediği için küçük
#: aile seçildi.
FAMILY_GRIDS = ((48, 9), (96, 18), (192, 36))
#: Boğaza sıklaştırma, z − z_t = ±L·sinh(s·ξ)/sinh(s). Boğaz yayı düzgün ağda
#: çözülmüyor, boğaz duvar basıncı ıraksıyor (C1 kulvarı, 23 Ara 2026; aynı s).
THROAT_CLUSTERING = 3.0
#: Aile kalıntı hedefi. ÖLÇÜLDÜ: 1e-7 yerine 1e-6 debiyi yedi basamakta aynı
#: bırakıyor (256×48 ⟷ 192×36 farkı 1e-3 mertebesinde).
FAMILY_RESIDUAL_TOLERANCE = 1.0e-6
#: Bütün ailenin duvar saati tavanı [s]; aşılırsa beyan ``not_evaluated``.
STUDY_TIME_BUDGET_S = 20.0
#: Celik'in 1,25'inin yanında yazılan sakıngan çarpan (Roache'un iki ağlık
#: çarpanı). KAYNAK DOĞRULANMADI: Roache 1994 özgün metni açılmadı.
GCI_FS_CONSERVATIVE = 3.0

#: Etiket ZORUNLU: bu sayı toplam belirsizlik diye sunulamaz (karar §28-32 S4).
RESOLUTION_LABEL = 'grid_sensitivity_indicator'
RESOLUTION_LABEL_TEXT = {
    'en': ('Grid sensitivity indicator from three grids of this motor. It '
           'covers the grid only, not the gas model, wall friction or the '
           'geometry, so it is not the total uncertainty.'),
    'tr': ('Bu motorun üç ağından ağ duyarlılığı göstergesi. Yalnız ağı '
           'kapsar; gaz modelini, duvar sürtünmesini ve geometriyi kapsamaz, '
           'yani toplam belirsizlik değildir.'),
}

#: Ailede ölçülen büyüklükler (ad -> birim).
STUDY_QUANTITIES = {
    'mass_flow_kg_s': 'kg/s',
    'thrust_vacuum_n': 'N',
    'discharge_coefficient_2d': '',
    'isp_ratio_2d_to_1d': '',
    'throat_wall_pressure_ratio': 'p/P0',
    'exit_wall_pressure_ratio': 'p/P0',
}


# ---------------------------------------------------------------------------
# 1. Akı ağırlıklı kesit Mach'ı
# ---------------------------------------------------------------------------
#: Sese "çok yakın" bandı |M − 1|. BİZİM KARARIMIZ: donmuş referans alanların
#: boğaz sütununda iki kök 1'den en çok 0,028 uzaktı (5 Ekim 2026 ölçümü); iki
#: katına yuvarlandı.
SONIC_BAND = 0.05


def section_mach(rho, u_z, u_r, p, face_i, gamma):
    """Her sütunun CMME Mach'ı ve iki kökü.

    Args:
        rho, u_z, u_r, p: hücre alanları, (ni, nj), SI.
        face_i: ``AxisymGrid.face_i`` (ni+1, nj, 2), 2π dahil yüzey vektörleri.
            Sütunun kesit alanı iki yüzünün ortalamasıdır.
        gamma: özgül ısı oranı.

    Korunan üç akı (yalnız eksenel momentum): ṁ, X = Σ(ρu_z² + p)A,
    h₀ = Σṁ_j h₀,j / ṁ. Düzgün akış koşulu u'da ikinci derecedendir:
    ``u²(γ+1)/(2γ) − u·X/ṁ + h₀(γ−1)/γ = 0``. Küçük kök ses altı, büyük kök ses
    üstüdür. SEÇİM: sütunun debi ağırlıklı Mach'ı 1'in hangi yanındaysa o kök.
    Sese ``SONIC_BAND`` kadar yakın kesitte iki kök birbirine yaklaşır ve seçim
    güvenilir değildir: ``sonic_ambiguous`` True olur, iki kök de yazılır.
    """
    g = float(gamma)
    rho, uz, ur, p = (np.asarray(a, dtype=float) for a in (rho, u_z, u_r, p))
    f = np.asarray(face_i, dtype=float)
    s = 0.5 * (f[:-1] + f[1:])
    area = s[..., 0].sum(axis=1)
    dm = rho * (uz * s[..., 0] + ur * s[..., 1])
    mdot = dm.sum(axis=1)
    momentum = (dm * uz + p * s[..., 0]).sum(axis=1)
    h0 = (dm * (g / (g - 1.0) * p / rho + 0.5 * (uz * uz + ur * ur))
          ).sum(axis=1) / mdot
    mach_mass = (dm * np.sqrt((uz * uz + ur * ur) * rho / (g * p))
                 ).sum(axis=1) / mdot
    a = (g + 1.0) / (2.0 * g)
    b = momentum / mdot
    c = h0 * (g - 1.0) / g
    disc = b * b - 4.0 * a * c
    # Yuvarlama payı: tam sesli düzgün akışta fark b²'nin son basamağıdır.
    disc = np.where(np.abs(disc) <= 64.0 * np.finfo(float).eps * b * b, 0.0,
                    disc)
    with np.errstate(invalid='ignore'):
        root = np.sqrt(disc)               # disc < 0 → NaN: kök yok

    def mach_of(u):
        pressure = (momentum - mdot * u) / area
        with np.errstate(invalid='ignore', divide='ignore'):
            return u / np.sqrt(g * pressure * u * area / mdot)
    sub, sup = mach_of((b - root) / (2.0 * a)), mach_of((b + root) / (2.0 * a))
    return {
        'mach': np.where(mach_mass >= 1.0, sup, sub),
        'mach_subsonic_root': sub,
        'mach_supersonic_root': sup,
        'mach_mass_weighted': mach_mass,
        'sonic_ambiguous': np.abs(mach_mass - 1.0) < SONIC_BAND,
        'area_m2': area,
        'mass_flow_kg_s': mdot,
    }


# ---------------------------------------------------------------------------
# 2. 2B katsayılar
# ---------------------------------------------------------------------------
def _exit_face(state, face_state):
    """Çıkış yüzü durumu: çekirdeğin kendi ikinci mertebe dışdeğeri ya da hücre."""
    if not face_state:
        return state[-1]
    from hrma.cfd.euler_core import extrapolate_face_states
    return extrapolate_face_states(state[-1].copy(), state[-2])


def nozzle_coefficients(state, face_i_exit, *, P0, T0, gamma, R, throat_radius_m,
                        face_state=True):
    """2B debi, vakum itkisi, debi katsayısı ve 2B/1B özgül itki oranı.

    ``state``: (ni, nj, 4) ilkel değişkenler (ρ, u_z, u_r, p).
    1B karşılık ideal, sürtünmesiz ve eksenel çıkışlıdır: boğulmuş debi
    ``choked_mass_flow``, çıkış Mach'ı alan oranından. Yani oran, bugünkü
    λ'nın (sapma kaybı) 2B ölçümüdür; sürtünme yoktur.
    """
    from hrma.flow.quasi1d import (choked_mass_flow, isentropic_ratios,
                                   mach_from_area_ratio)
    w = _exit_face(np.asarray(state, dtype=float), face_state)
    s = np.asarray(face_i_exit, dtype=float)
    dm = w[:, 0] * (w[:, 1] * s[:, 0] + w[:, 2] * s[:, 1])
    mdot = float(dm.sum())
    thrust = float((dm * w[:, 1] + w[:, 3] * s[:, 0]).sum())
    exit_area = float(s[:, 0].sum())
    throat_area = math.pi * float(throat_radius_m) ** 2
    ideal = float(choked_mass_flow(P0, T0, gamma, R, throat_area))
    mach_e = float(mach_from_area_ratio(exit_area / throat_area, gamma,
                                        supersonic=True))
    t_ratio, p_ratio, _ = isentropic_ratios(mach_e, gamma)      # T/T0, P/P0
    thrust_1d = (ideal * mach_e * math.sqrt(gamma * R * T0 * t_ratio)
                 + P0 * p_ratio * exit_area)
    return {
        'mass_flow_kg_s': mdot,
        'thrust_vacuum_n': thrust,
        'discharge_coefficient_2d': mdot / ideal,
        'isp_ratio_2d_to_1d': (thrust / mdot) / (thrust_1d / ideal),
        'mass_flow_1d_kg_s': ideal,
        'thrust_vacuum_1d_n': thrust_1d,
        'exit_mach_1d': mach_e,
        'area_ratio': exit_area / throat_area,
    }


# ---------------------------------------------------------------------------
# 3. Ağ ailesi ve çözünürlük beyanı
# ---------------------------------------------------------------------------
def family_grid(points, ni, nj, coarsest_ni=FAMILY_GRIDS[0][0]):
    """Ailenin bir ağı: boğaz düğümde, boğaza sık, iç içe.

    Dönen: ``(AxisymGrid, i_boğaz, duvar eğrisi)``. Duvar, kontur noktalarından
    geçen C2 eğridir (kırık çizgide boğaz basıncı ağla oturmaz); gerçek köşesi
    olan konturda kırık çizgi kullanılır ve bu yazılır.
    """
    from hrma.cfd.grid_axisym import build_grid_from_wall, wall_radius_at
    c = np.asarray(points, dtype=float)
    zc, rc = c[:, 0], c[:, 1]
    z0, z1, zt = zc[0], zc[-1], zc[int(np.argmin(rc))]
    if not z0 < zt < z1:
        raise ValueError('the contour has no interior throat')
    if ni % coarsest_ni:
        raise ValueError('grid levels must be nested')
    k = ni // coarsest_ni
    n1 = min(max(int(round(coarsest_ni * (zt - z0) / (z1 - z0))), 2),
             coarsest_ni - 2) * k

    def stretch(n):
        return np.sinh(THROAT_CLUSTERING * np.linspace(0.0, 1.0, n + 1)
                       ) / math.sinh(THROAT_CLUSTERING)
    z = np.concatenate([(zt - (zt - z0) * stretch(n1))[::-1],
                        zt + (z1 - zt) * stretch(ni - n1)[1:]])
    z[0], z[-1] = z0, z1
    try:
        r, curve = wall_radius_at(zc, rc, z, 'c2'), 'c2'
    except ValueError:
        r, curve = np.interp(z, zc, rc), 'polyline'
    return build_grid_from_wall(z, r, nj), n1, curve


def _newton(native, grid, gas, Pb, start, tol, deadline):
    """C++ Newton-Krylov; CFL merdiveni 3B kapısınınkiyle aynı (tek yer)."""
    from hrma.cfd3d.gate import climb
    solver = native.solver.AxisymSolver(grid, Pb=Pb, boundary_order=2, **gas)

    def attempt(state, options):
        left = max(deadline - time.perf_counter(), 1.0e-3)
        return solver.solve(np.ascontiguousarray(state), options=options,
                            time_budget_s=left)
    return climb(attempt, start, dict(tol_residual=tol, settle_tol=tol,
                                      max_steps=2000,
                                      max_residual_calls=100000))


def converged_start(grid, *, P0, T0, gamma, R, Pb=None, tol=1.0e-10,
                    time_budget_s=STUDY_TIME_BUDGET_S):
    """Python çözücüsüne C++ kökünden başlangıç alanı; yoksa ``None``.

    NEDEN: Python yürüyüşü 120×24 ağda dört örnek motorun ikisinde 20 000
    yinelemede 1e-8'e inmiyor (kalıntı düşüyor, bütçe bitiyor); alan bu yüzden
    ``diagnostic_only`` kalıyor. İki çözücü aynı ayrık denklemi çözer, hükmü
    yine Python çözücüsü kendi ölçütleriyle verir. ``solve_steady_axisym(...,
    initial_state=...)``a verilir; ürün ucuna bağlanması ayrı yamadır (yayımlanan
    sayı son basamaklarda değişir).
    """
    from hrma.cfd.steady import _isentropic_initial_state
    from hrma.cfd_native import NotAvailable, load
    gas = dict(P0=P0, T0=T0, gamma=gamma, R=R)
    try:
        r = _newton(load('cfd'), grid, gas, Pb,
                    _isentropic_initial_state(grid, P0, T0, gamma, R,
                                              Pb=Pb)[0],
                    tol, time.perf_counter() + float(time_budget_s))
    except (NotAvailable, RuntimeError, ValueError):
        return None                    # soğuk başlangıç; hüküm yine çözücünün
    return np.asarray(r['U'], dtype=float) if r['converged'] else None


def native_march(grid, U, *, P0, T0, gamma, R, Pb, boundary_order, options,
                 time_budget_s):
    """C++ çekirdeğin şok çekirdeğinde HLL kullanan şemayla yürüyüşü.

    ``hrma/cfd_shock.py`` çağırır. Dönen: çekirdeğin rapor sözlüğü; çekirdek
    yoksa ya da koşu düşerse ``None``.
    """
    from hrma.cfd_native import NotAvailable, load
    try:
        solver = load('cfd').solver.AxisymSolver(
            grid, P0=P0, T0=T0, gamma=gamma, R=R, Pb=Pb,
            boundary_order=boundary_order, shock_band_flux='hll')
        return solver.solve(np.ascontiguousarray(U), options=options,
                            time_budget_s=max(float(time_budget_s), 1.0e-3))
    except (NotAvailable, RuntimeError, ValueError):
        return None


def _level(native, points, gas, ni, nj, start, deadline):
    """Bir seviyenin koşusu ve ölçüleri. ``start`` bir kaba seviyenin alanı."""
    from hrma.cfd.euler_core import cons_to_prim_axisym
    from hrma.cfd.steady import _isentropic_initial_state
    grid, i_t, curve = family_grid(points, ni, nj)
    if start is None:
        start = _isentropic_initial_state(grid, gas['P0'], gas['T0'],
                                          gas['gamma'], gas['R'])[0]
    r = _newton(native, grid, gas, None, start, FAMILY_RESIDUAL_TOLERANCE,
                deadline)
    level = {'ni': ni, 'nj': nj, 'cells': ni * nj,
             'converged': bool(r['converged']), 'reason': str(r['reason']),
             'residual': float(r['residual']),
             'residual_calls': int(r['calls_total'])}
    if not r['converged']:
        return level, None, curve
    U = np.asarray(r['U'], dtype=float)
    w = cons_to_prim_axisym(U, gas['gamma'])
    q = nozzle_coefficients(
        w, grid.face_i[-1], throat_radius_m=float(grid.R[i_t, -1]), **gas)
    wall = np.maximum(1.5 * w[:, -1, 3] - 0.5 * w[:, -2, 3],
                      0.5 * w[:, -1, 3])
    q['throat_wall_pressure_ratio'] = 0.5 * float(
        wall[i_t - 1] + wall[i_t]) / gas['P0']
    q['exit_wall_pressure_ratio'] = float(wall[-1]) / gas['P0']
    level['values'] = {k: q[k] for k in STUDY_QUANTITIES}
    level['reference_1d'] = {k: q[k] for k in (
        'mass_flow_1d_kg_s', 'thrust_vacuum_1d_n', 'exit_mach_1d',
        'area_ratio')}
    return level, U, curve


def _quantity(levels, name):
    """Bir büyüklüğün beyanı; GCI ``hrma.utils.gci.gci``den, kopya yok."""
    from hrma.utils.gci import GCI_FS, gci
    fine = levels[::-1]                                    # ince → kaba
    r = gci([v['cells'] for v in fine], [v['values'][name] for v in fine])
    ok = bool(r['gci_valid'])
    return {
        'unit': STUDY_QUANTITIES[name],
        'value': r['f_ext'] if ok else None,
        'finest_grid_value': r['f'][0],
        'uncertainty_percent': 100.0 * r['GCI_fine21'] if ok else None,
        'uncertainty_percent_fs3': (100.0 * r['GCI_fine21']
                                    * GCI_FS_CONSERVATIVE / GCI_FS
                                    if ok else None),
        'order_observed': r['p'] if ok else None,
        'spread_percent': 100.0 * (max(r['f']) - min(r['f'])) / abs(r['f'][0]),
        'status': 'ok' if ok else 'not_evaluated',
        'classification': r['status'],
    }


def _refused(code, basis, tr, en, **extra):
    return dict({'status': 'not_evaluated', 'reason_code': code,
                 'basis': basis, 'reason': {'tr': tr, 'en': en},
                 'label': RESOLUTION_LABEL,
                 'label_text': dict(RESOLUTION_LABEL_TEXT),
                 'levels': [], 'quantities': {
                     k: {'unit': u, 'value': None, 'uncertainty_percent': None,
                         'order_observed': None, 'status': 'not_evaluated'}
                     for k, u in STUDY_QUANTITIES.items()}}, **extra)


@functools.lru_cache(maxsize=16)
def _study(key, gas_key, budget, build):
    """Belirlenimci hesabın önbelleği (aynı motor ikinci kez beklemesin)."""
    del build                      # yalnız anahtar: çekirdek değişirse yeniden
    from hrma.cfd_native import load
    native = load('cfd')
    points = np.array(key, dtype=float)
    gas = dict(zip(('P0', 'T0', 'gamma', 'R'), gas_key))
    started = time.perf_counter()
    levels, U, curve = [], None, None
    for ni, nj in FAMILY_GRIDS:
        if U is not None:
            U = np.repeat(np.repeat(U, 2, axis=0), 2, axis=1)
        level, U, curve = _level(native, points, gas, ni, nj, U,
                                 started + budget)
        levels.append(level)
        if U is None:
            break
    return levels, curve, time.perf_counter() - started


def resolution_statement(points, *, P0, T0, gamma, R,
                         time_budget_s=STUDY_TIME_BUDGET_S):
    """Bu motorun ağ duyarlılığı beyanı (kart SK-4 kalem 1).

    Hiçbir hâlde istisna yükseltmez: yapılamayan beyan ``not_evaluated`` +
    ``reason_code`` + iki dilde nedendir. Sayı yalnız üç seviye de yakınsadı VE
    dizi tekdüze yakınsaksa yazılır.
    """
    from hrma.cfd_native import NotAvailable, build_info, load
    try:
        load('cfd')
        build = str(sorted(build_info('cfd').items()))
    except NotAvailable as exc:
        return _refused(exc.code, 'the compiled flow core is not available',
                        exc.reason_tr, exc.reason_en)
    try:
        key = tuple(map(tuple, np.asarray(points, dtype=float).tolist()))
        gas_key = tuple(float(v) for v in (P0, T0, gamma, R))
        levels, curve, seconds = _study(key, gas_key, float(time_budget_s),
                                        build)
    except Exception as exc:                     # noqa: BLE001 — neden yazılır
        return _refused('grid_family_failed', f'{type(exc).__name__}: {exc}',
                        'Üç ağlık aile kurulamadı; ağ belirsizliği yazılmadı.',
                        'The three-grid family could not be built; no grid '
                        'uncertainty is given.')
    meta = {'levels': levels, 'wall_curve': curve, 'runtime_s': seconds,
            'solver': 'cpp', 'model': 'inviscid', 'boundary_order': 2,
            'refinement_ratio': 2.0}
    failed = [v for v in levels if not v['converged']]
    if failed or len(levels) < len(FAMILY_GRIDS):
        v = failed[0]
        return _refused(
            'grid_level_not_converged',
            f"{v['ni']}x{v['nj']}: {v['reason']}, residual "
            f"{v['residual']:.1e}",
            f"{v['ni']}×{v['nj']} ağı yakınsamadı ({v['reason']}); ağ "
            'belirsizliği yazılmadı.',
            f"The {v['ni']}×{v['nj']} grid did not converge ({v['reason']}); "
            'no grid uncertainty is given.', **meta)
    quantities = {name: _quantity(levels, name) for name in STUDY_QUANTITIES}
    bad = sorted(k for k, q in quantities.items() if q['status'] != 'ok')
    return dict({
        'status': 'ok',
        'reason_code': None,
        'basis': ('Celik et al. 2008 grid convergence index on three nested '
                  'grids of this contour (hrma.utils.gci); value is the '
                  'Richardson extrapolate.'
                  + (f" No uncertainty for: {', '.join(bad)} (not monotonic)."
                     if bad else '')),
        'label': RESOLUTION_LABEL,
        'label_text': dict(RESOLUTION_LABEL_TEXT),
        'quantities': quantities,
        'reference_1d': levels[-1]['reference_1d'],
    }, **meta)


def compare_published(statement, published):
    """Yanıtın KENDİ ağındaki değerin aile dışdeğerinden farkı.

    Kullanıcının gördüğü alan ailenin ağlarından biri değildir (düzgün
    istasyonlar, kırık çizgi kontur): belirsizliği bu fark söyler.
    ``published``: ad -> değer. Beyanı olmayan büyüklükte fark ``None``.
    """
    out = {}
    for name, value in published.items():
        q = (statement.get('quantities') or {}).get(name) or {}
        ref = q.get('value')
        usable = (isinstance(value, (int, float)) and ref
                  and math.isfinite(value))
        out[name] = {'published_value': value, 'reference_value': ref,
                     'difference_percent': (100.0 * (value / ref - 1.0)
                                            if usable else None)}
    return out

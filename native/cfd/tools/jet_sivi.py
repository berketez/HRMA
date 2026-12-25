# -*- coding: utf-8 -*-
"""HRMA sıvı örneğinin jeti: lüle + dış akış, zaman doğru Euler (C++).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet_sivi.py \
        --altitude-km 0 --cells 24 --out cikti/jet_sivi_0km.json --raw ham.npz

Yöntem, model sınırı ve ölçütler: JET_KABUL.md (koşumdan önce yazıldı).
Çıktı JSON: seyreltilmiş blok ızgaraları, zaman ortalaması (Mach, T, p, u_z,
u_r), en çok 24 anlık kare (Mach, T), künye. Ham alan yalnız --raw ile yazılır.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).resolve().parent)]

import numpy as np  # noqa: E402

import hrma_cfd_native as native  # noqa: E402
import mb_plume_run as pr  # noqa: E402
from hrma import constants as hc  # noqa: E402
from hrma.cfd import euler_core as ec  # noqa: E402
from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka  # noqa: E402

mb = native.multiblock
MAX_FRAMES = 24
MAX_BYTES = 3_000_000
#: İki yanlı (kaba/orta) koşunun ortak geometri seçimleri, D_e cinsinden.
#: Uzak sınır PLUM_KABUL §6 kuralıyla: R ≥ 1,6 λ (λ: Prandtl–Pack hücresi).
FAR_PER_CELL = 1.6
CELLS_IN_JET = 3.2         # jet boyu / λ: ilk üç hücre görünsün
UPSTREAM_DE = 1.0
LIP_CELLS = 2
SLICES = 40                # pencere başına eksen kaydı (yalnız --raw dosyasında)


def area_ratio(m, g):
    return ((2 / (g + 1) * (1 + 0.5 * (g - 1) * m * m))
            ** ((g + 1) / (2 * (g - 1)))) / m


def fully_expanded(k, pa, m_exit):
    """(M_j, D_j/D_e, Prandtl–Pack hücresi / D_e)."""
    g = k['gamma']
    mj = np.sqrt(2 / (g - 1) * ((k['P0'] / pa) ** ((g - 1) / g) - 1))
    dj = np.sqrt(area_ratio(mj, g) / area_ratio(m_exit, g))
    return mj, dj, np.pi / 2.404825557695773 * dj * np.sqrt(mj * mj - 1.0)


def exit_mach(k, eps):
    lo, hi = 1.0 + 1e-9, 20.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if area_ratio(mid, k['gamma']) < eps else (lo, mid)
    return 0.5 * (lo + hi)


def build(altitude_km, cells, band='hllc'):
    """Izgara, ortam, tek blok kararlı lüle alanı ve jet çözücüsü."""
    g0, k = sivi_vaka(4 * cells, cells)
    steady = native.solver.AxisymSolver(g0, **k, boundary_order=1)
    s = steady.solve(np.ascontiguousarray(baslangic(g0, k)),
                     options=dict(tol_residual=1e-10, settle_tol=1e-10,
                                  max_steps=1000))
    if not s['converged']:
        raise SystemExit(f"tek blok lüle yakınsamadı: {s['reason']}")
    pa = hc.isa_pressure_geometric(altitude_km * 1e3)
    ta = hc.isa_temperature_geometric(altitude_km * 1e3)
    r_air = hc.R_STAR_ICAO / hc.M_AIR
    rho_a = pa / (r_air * ta)
    t_model = pa / (rho_a * k['R'])         # yoğunluk gerçek havanın
    re_ = float(g0.R[-1, -1])
    de = 2.0 * re_
    m_e = exit_mach(k, (re_ / float(g0.R[:, -1].min())) ** 2)
    mj, dj, lam = fully_expanded(k, pa, m_e)
    length, far = CELLS_IN_JET * lam * de, FAR_PER_CELL * lam * de
    dz = float(g0.Z[-1, 0] - g0.Z[-2, 0])
    h = re_ / cells
    # Eksenel hücre lülenin son Δz'sinden h'ye büyüyemez (tek oran); jet boyunca
    # ortalama hücre h olacak kadar hücre.
    dom = mb.nozzle_plume(
        np.ascontiguousarray(g0.Z), np.ascontiguousarray(g0.R),
        jet_length=length, far_radius=far, lip_thickness=LIP_CELLS * h,
        nj_lip=LIP_CELLS, upstream_length=UPSTREAM_DE * de,
        ni_jet=int(round(length / h)),
        nj_ambient=pr.count_for(h, far - re_ - LIP_CELLS * h, 1.05),
        ni_upstream=pr.count_for(dz, UPSTREAM_DE * de, 1.15))
    amb = mb.Ambient(pa, t_model, k['R'])
    js = native.solver.JetSolver(dom, gamma=k['gamma'], ambient=amb,
                                 inlet={'R': k['R'], 'P0': k['P0'], 'T0': k['T0']},
                                 shock_band_flux=band)
    U = [np.ascontiguousarray(s['U'])]
    for b in (1, 2):
        one = np.ones((dom.grid(b)['ni'], dom.grid(b)['nj']))
        U.append(np.ascontiguousarray(ec.prim_to_cons_axisym(
            rho_a * one, 0.0 * one, 0.0 * one, pa * one, k['gamma'])))
    js.set_state(U)
    info = dict(P0_Pa=k['P0'], T0_K=k['T0'], gamma=k['gamma'], R_J_kgK=k['R'],
                altitude_km=altitude_km, p_ambient_Pa=pa, T_air_K=ta,
                rho_ambient_kg_m3=rho_a, T_ambient_model_K=t_model,
                D_exit_m=de, exit_mach_1d=m_e,
                exit_pressure_1d_Pa=k['P0'] * (1 + 0.5 * (k['gamma'] - 1) * m_e ** 2)
                ** (-k['gamma'] / (k['gamma'] - 1)),
                fully_expanded_mach=mj, fully_expanded_diameter_over_De=dj,
                prandtl_pack_cell_over_De=lam, jet_length_over_De=length / de,
                far_radius_over_De=far / de, cells_per_exit_radius=cells,
                cells_total=int(sum(u.shape[0] * u.shape[1] for u in U)))
    return k, dom, js, s, info


def primitives(k, w):
    """(ρ, u_z, u_r, p[, Mach, p/ρ]) → Mach, T, p, u_z, u_r.

    Altı alanlı girdi zaman ortalamasıdır: Mach ve T anlık değerlerin
    ortalamasıdır, ortalama ilkellerden türetilmez.
    """
    rho, uz, ur, p = (w[..., q] for q in range(4))
    rt = w[..., 5] if w.shape[-1] == 6 else p / rho
    mach = (w[..., 4] if w.shape[-1] == 6
            else np.hypot(uz, ur) / np.sqrt(k['gamma'] * rt))
    return {'mach': mach, 'T_K': rt / k['R'], 'p_Pa': p, 'u_z': uz, 'u_r': ur}


def axis_line(dom, k, w, de):
    """Eksen (ilk hücre) boyunca z/D_e (çıkıştan), Mach, p."""
    g = dom.grid(1)
    z = (g['z_centers'][:, 0] - g['Z'][0, 0]) / de
    f = primitives(k, w[1][:, 0])
    return z, f['mach'], f['p_Pa']


def cell_marks(z, p, pa):
    """Ortalama eksen basıncının dipleri ve tepeleri (z/D_e, p/p_a).

    Yumuşatma yok. Tepe/dip: komşu uçla farkı kendi düzeyinin %10'undan büyük
    ardışık uçlar (küçük salınım sayılmaz; eşik ölçüm kuralıdır, fizik değil).
    """
    out, hi_i, lo_i, looking = [], 0, 0, None
    for i in range(1, len(p)):
        if p[i] > p[hi_i]:
            hi_i = i
        if p[i] < p[lo_i]:
            lo_i = i
        if looking != 'min' and p[i] < 0.9 * p[hi_i]:
            if looking == 'max':
                out.append(('max', float(z[hi_i]), float(p[hi_i] / pa)))
            looking, lo_i = 'min', i
        elif looking != 'max' and p[i] > 1.1 * p[lo_i]:
            if looking == 'min':
                out.append(('min', float(z[lo_i]), float(p[lo_i] / pa)))
            looking, hi_i = 'max', i
    return out


def first_cell(marks):
    """İlk iki basınç tepesi arası; yoksa ilk iki dip arası (tür adıyla)."""
    for kind in ('max', 'min'):
        z = [m[1] for m in marks if m[0] == kind]
        if len(z) >= 2:
            return {'kind': kind, 'length_over_De': z[1] - z[0]}
    return None


def coarsen(a, f, weight):
    """f×f hücrelik bloklarda ağırlıklı ortalama (artık kenar da bir blok)."""
    ni, nj = a.shape
    ei, ej = np.arange(0, ni, f), np.arange(0, nj, f)
    s = np.add.reduceat(np.add.reduceat(a * weight, ei, 0), ej, 1)
    return s / np.add.reduceat(np.add.reduceat(weight, ei, 0), ej, 1)


def coarse_nodes(n, f):
    return np.append(np.arange(0, n, f), n)


def rounded(a, digits):
    """Anlamlı basamak: düz liste (satır öncelikli)."""
    out = [float(f'{x:.{digits}g}') for x in np.asarray(a, dtype=float).ravel()]
    return [int(x) if x.is_integer() else x for x in out]   # '1490' ⟷ '1490.0'


def output_blocks(dom, k, mean, frames, f_mean, f_frame, r_keep):
    """Blok sözlükleri; ortam bloğu r ≤ r_keep'e kırpılır."""
    out = []
    for b in range(dom.num_blocks):
        g = dom.grid(b)
        nj = g['nj']
        if b == 2:
            nj = int(np.searchsorted(g['R'][0], r_keep))
        vol = g['volume'][:, :nj]
        d = {'name': dom.names[b]}
        for tag, f in (('mean', f_mean), ('frames', f_frame)):
            ii, jj = coarse_nodes(g['ni'], f), coarse_nodes(nj, f)
            q = {'ni': len(ii) - 1, 'nj': len(jj) - 1, 'coarsening': f,
                 'z_nodes_m': rounded(g['Z'][np.ix_(ii, jj)], 5),
                 'r_nodes_m': rounded(g['R'][np.ix_(ii, jj)], 5)}
            if tag == 'mean':
                for name, a in primitives(k, mean[b][:, :nj]).items():
                    q[name] = rounded(coarsen(a, f, vol), 4 if name != 'mach' else 3)
            else:
                for name in ('mach', 'T_K'):
                    q[name] = [rounded(coarsen(primitives(k, w[b][:, :nj])[name],
                                               f, vol), 3) for w in frames]
            d[tag] = q
        out.append(d)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--altitude-km', type=float, required=True)
    ap.add_argument('--cells', type=int, required=True)
    ap.add_argument('--out', type=pathlib.Path, required=True)
    ap.add_argument('--raw', type=pathlib.Path)
    ap.add_argument('--cfl', type=float, default=0.7)
    ap.add_argument('--settle', type=float, default=8.0,
                    help='ortalamadan önceki süre / (jet boyu / u_e)')
    ap.add_argument('--average', type=float, default=16.0,
                    help='ortalama penceresi / (jet boyu / u_e)')
    ap.add_argument('--band', default='hllc', choices=('hllc', 'hll'),
                    help='şok çekirdeği yüzlerinin akısı')
    ap.add_argument('--radius', type=float, default=1.5,
                    help='dosyaya yazılan en büyük r / D_e')
    ap.add_argument('--budget-s', type=float, default=3600.0)
    a = ap.parse_args()
    start = time.perf_counter()
    k, dom, js, steady, info = build(a.altitude_km, a.cells, a.band)
    de, pa = info['D_exit_m'], info['p_ambient_Pa']
    m_e = info['exit_mach_1d']
    t_e = k['T0'] / (1 + 0.5 * (k['gamma'] - 1) * m_e ** 2)
    u_e = m_e * np.sqrt(k['gamma'] * k['R'] * t_e)
    t_flow = info['jet_length_over_De'] * de / u_e
    t0, half = a.settle * t_flow, 0.5 * a.average * t_flow
    common = dict(max_steps=10**9, cfl=a.cfl, cfl_start=0.2, ramp_steps=1000,
                  first_order_steps=400)
    windows, runtime, prev, axis_history = [], 0.0, None, []
    for n in range(3):          # oturma, ortalamanın iki yarısı
        t_begin = js.advance(t_end=0.0, **common)['time']
        for q in range(1, SLICES + 1):       # dilim sonunda eksen satırı saklanır
            left = a.budget_s - (time.perf_counter() - start)
            r = js.advance(t_end=t_begin + (t0 + n * half - t_begin) * q / SLICES,
                           average_from=t0, time_budget_s=max(left, 1.0), **common)
            runtime += r['runtime_s']
            if r['reason'] != 't_end':
                break
            w = [ec.cons_to_prim_axisym(u, k['gamma']) for u in js.state()]
            axis_history.append((r['time'], axis_line(dom, k, w, de)[1]))
        print(f"{a.altitude_km:g} km n={a.cells} pencere {n}: {r['reason']} adım "
              f"{r['total_steps']} t={r['time'] * 1e3:.3f} ms "
              f"{runtime:.0f} s", file=sys.stderr, flush=True)
        if r['reason'] != 't_end':
            raise SystemExit('süre bütçesi bitti: ortalama tamamlanmadı, '
                             'çıktı yazılmadı')
        now = ([m.copy() for m in js.mean_sum()], r['mean_weight'])
        if n > 0:
            w = [(m - (prev[0][b] if n > 1 else 0.0))
                 / (now[1] - (prev[1] if n > 1 else 0.0))
                 for b, m in enumerate(now[0])]
            z, _, p = axis_line(dom, k, w, de)
            windows.append(cell_marks(z, p, pa))
        prev = now
    mean = [m / r['mean_weight'] for m in now[0]]
    frames, times = [], []
    dt_frame = 0.25 * de / u_e
    for q in range(MAX_FRAMES):
        frames.append([ec.cons_to_prim_axisym(u, k['gamma']) for u in js.state()])
        times.append(r['time'])
        if q + 1 < MAX_FRAMES:
            r = js.advance(t_end=times[0] + (q + 1) * dt_frame, **common)
            runtime += r['runtime_s']
    f = js.residual()
    marks = [cell_marks(*[x for i, x in enumerate(axis_line(dom, k, mean, de))
                          if i != 1], pa)]
    # J2: lüle içi ⟷ tek blok kararlı çözüm (son iki kolon hariç).
    A, B = js.state()[0][:-2], steady['U'][:-2]
    j2 = max(float(np.abs(A[..., q] - B[..., q]).max() / np.abs(B[..., q]).max())
             for q in range(4))
    scale = [abs(f['mass_exit']), abs(f['mass_exit']) * u_e,
             abs(f['mass_exit']) * u_e,
             abs(f['mass_exit']) * k['gamma'] / (k['gamma'] - 1) * k['R'] * k['T0']]
    c1, c2 = (first_cell(w) for w in windows)
    checks = {
        'J1_flux_defect_rel': max(d / s for d, s in zip(f['flux_defect'], scale)),
        'J2_nozzle_vs_steady_rel': j2,
        'J3_mass_in_out_rel': abs(f['mass_exit'] / f['mass_in'] - 1.0),
        'J4_first_cell_halves': [c1, c2],
        'first_cell': first_cell(marks[0])}
    z, m_ax, p_ax = axis_line(dom, k, mean, de)
    doc = {
        'schema': 'hrma-jet-1', 'case': 'HRMA sıvı örneği', 'inputs': info,
        'exit_velocity_1d_m_s': u_e,
        'method': {
            'solver': 'hrma_cfd_native.solver.JetSolver (2B eksenel simetrik Euler, '
                      'HLLC + MUSCL-minmod + JST sensörü, SSP-RK2, küresel Δt)',
            'build': native.build_info()['build'], 'cfl': a.cfl,
            'shock_band_flux': a.band,
            'steps': int(r['total_steps']), 'runtime_s': runtime,
            'settle_time_s': t0, 'average_window_s': 2 * half,
            'frame_times_s': times, 'frame_interval_s': dt_frame,
            'coarsening': 'hacim ağırlıklı f×f blok ortalaması',
            'date': datetime.date.today().isoformat()},
        'mean_definition': 'Mach ve T: anlık alanların zaman ortalaması; p, u_z, '
                           'u_r: zaman ortalaması',
        'limitations': [
            'Euler: moleküler/türbülanslı karışım yok; karışım tabakasındaki '
            'girdaplar ağa bağlı Kelvin–Helmholtz yapılarıdır',
            'ard yanma, kimyasal kinetik, ışınım, kurum, yer etkisi yok',
            'tek gaz (γ, R egzozun): ortam yoğunluğu ve basıncı ISA havasınınki, '
            'ortam sıcaklığı bu yüzden gerçek hava sıcaklığı DEĞİL',
            'dudak kalınlığı iki hücre; lüle dış yüzeyi silindir',
            'deniz seviyesinde olası akış ayrılması çözülmez (sınır tabakası yok)',
            'γ = 1,21 için deneysel doğrulama yok (PLUM_KABUL vakaları γ = 1,4)'],
        'checks': checks,
        'axis_mean_pressure_extrema': marks[0],
        'axis_mean': {'z_over_De': rounded(z, 5), 'mach': rounded(m_ax, 4),
                      'p_over_pa': rounded(p_ax / pa, 4)}}
    # Boyut sınırı: önce kareler, sonra ortalama seyreltilir (seçim künyede).
    f_mean, f_frame = 1, 2
    while True:
        doc['blocks'] = output_blocks(dom, k, mean, frames, f_mean, f_frame,
                                      a.radius * de)
        text = json.dumps(doc, ensure_ascii=False, separators=(',', ':'))
        if len(text.encode()) <= MAX_BYTES:
            break
        if f_frame <= 2 * f_mean:
            f_frame += 1
        else:
            f_mean += 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding='utf-8')
    if a.raw:
        np.savez_compressed(a.raw, **{f'm{b}': m for b, m in enumerate(mean)},
                            **{f'f{b}': np.array([w[b] for w in frames],
                                                 dtype=np.float32)
                               for b in range(3)},
                            **{f'Z{b}': dom.grid(b)['Z'] for b in range(3)},
                            **{f'R{b}': dom.grid(b)['R'] for b in range(3)},
                            axis_t=np.array([h[0] for h in axis_history]),
                            axis_mach=np.array([h[1] for h in axis_history]),
                            axis_z=z, pa=pa, de=de, gamma=k['gamma'], Rs=k['R'])
    print(json.dumps({'out': str(a.out), 'bytes': len(text.encode()),
                      'checks': checks, 'marks': marks[0], 'inputs': info,
                      'steps': int(r['total_steps']), 'runtime_s': runtime,
                      'coarsening': [f_mean, f_frame],
                      'load': (os.getloadavg()[0] if hasattr(os, 'getloadavg') else None)}, ensure_ascii=False))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""PLUM_KABUL.md vakaları: üç bloklu ızgara + Python Euler çekirdeği.

Parça parça koşar (durum .npz'de saklanır; tek komut ~1 dk'yı aşmasın):

    PYTHONPATH=<build>/fast/site python native/cfd/tools/mb_plume_run.py \
        K1 --cells 16 --seconds 45 --state /yol/k1.npz

Her çağrı kaldığı yerden sürer ve son satıra JSON özet yazar.

NEDEN ZAMAN ORTALAMASI: Euler jetinin karışım tabakası Kelvin–Helmholtz
kararsızdır; yerel Δt ile koşu DURAĞAN hâle inmedi (ölçüldü, 22 Ara 2026: K3,
8 hücre/yarıçap, 17 400 iterasyonda kütle kalıntısı 0,33 kg/s'de salınıyor,
ikinci hücreden sonra halka girdapları eksene ulaşıyor). Bu yüzden zaman
doğru (tek Δt) ilerletilir ve t* = t·a_a/D_e ≥ --average-from'dan sonra ilkel
değişkenlerin zaman ortalaması alınır; deney verisi de ortalama basınçtır.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).resolve().parent)]

import numpy as np  # noqa: E402

import hrma_cfd_native as native  # noqa: E402
import mb_oracle as mo  # noqa: E402
from hrma.cfd import euler_core as ec  # noqa: E402

mb = native.multiblock
G, R = 1.4, 287.0
PA, TA = 101325.0, 293.0
T0 = 293.0                 # K1/K2: ısıtılmamış hava (N–S s. 2)
DE = 0.04                  # çıkış çapı [m]; sonuçlar D_e ile boyutsuz


def sonic_total_pressure(p_exit):
    return p_exit * (0.5 * (G + 1.0)) ** (G / (G - 1.0))


#: p0: rezervuar basıncı (K1/K2) ya da None; length/far: D_e cinsinden.
CASES = {
    'K1': dict(p0=sonic_total_pressure(10.0 * PA), length=5.0, far=5.0),
    'K2': dict(p0=3.247 * PA, length=6.0, far=5.0),
    'K3': dict(p0=None, length=8.0, far=5.0, mach=2.0, pe=1.1 * PA),
}


def expected_cell_k3():
    """1,306 D_j β_j / D_e (izentropik tam genleşme; PLUM_KABUL §3)."""
    c = CASES['K3']

    def area_ratio(m):
        return ((2 / (G + 1) * (1 + 0.5 * (G - 1) * m * m))
                ** ((G + 1) / (2 * (G - 1)))) / m
    p0 = c['pe'] * (1 + 0.5 * (G - 1) * c['mach'] ** 2) ** (G / (G - 1))
    mj = np.sqrt(2 / (G - 1) * ((p0 / PA) ** ((G - 1) / G) - 1))
    dj = np.sqrt(area_ratio(mj) / area_ratio(c['mach']))
    return np.pi / 2.404825557695773 * dj * np.sqrt(mj * mj - 1.0)


def count_for(first, length, growth):
    """İlk hücre `first`, oran ≤ growth, toplam `length` için en az hücre."""
    return int(np.ceil(np.log1p(length / first * (growth - 1.0))
                       / np.log(growth)))


def build(case, cells):
    """cells: yarıçap başına hücre. Dudak 2 hücre (D_e/cells)."""
    c = CASES[case]
    re_ = 0.5 * DE
    h = re_ / cells
    ni = max(cells * 3 // 2, 8)
    if c['p0'] is None:                      # paralel süpersonik çıkış: düz boru
        ni = 4
        z = np.linspace(0.0, ni * h, ni + 1)
        rw = np.full(ni + 1, re_)
    else:                                    # yakınsak lüle, çıkışta sıfır eğim
        z = np.linspace(0.0, 1.5 * re_, ni + 1)
        rw = re_ * (1.0 + 0.5 * (0.5 + 0.5 * np.cos(np.pi * z / z[-1])))
        rw[-1] = re_
    Z = np.repeat(z[:, None], cells + 1, axis=1)
    Rn = rw[:, None] * np.linspace(0.0, 1.0, cells + 1)
    length = c['length'] * DE
    up = 1.0 * DE
    dom = mb.nozzle_plume(
        Z, Rn, jet_length=length, far_radius=c['far'] * DE,
        lip_thickness=2 * h, nj_lip=2, upstream_length=up,
        ni_jet=int(round(length / (z[-1] - z[-2]))),
        nj_ambient=count_for(h, c['far'] * DE - re_ - 2 * h, 1.05),
        ni_upstream=count_for(z[-1] - z[-2], up, 1.15))
    amb = mb.Ambient(PA, TA, R)
    if c['p0'] is None:
        te = T0 / (1 + 0.5 * (G - 1) * c['mach'] ** 2)
        w_in = np.array([c['pe'] / (R * te), c['mach'] * np.sqrt(G * R * te),
                         0.0, c['pe']])

        def external(_k, w):
            return np.tile(w_in[None, :, None], (2, 1, w[0].shape[1]))
        w0 = w_in
    else:
        external = mo.reservoir_inlet(G, R, c['p0'], T0)
        # Başlangıç: lülede sonik çıkışa yakın, düzgün bir tahmin.
        m = 0.5
        t = T0 / (1 + 0.5 * (G - 1) * m * m)
        p = c['p0'] * (t / T0) ** (G / (G - 1))
        w0 = np.array([p / (R * t), m * np.sqrt(G * R * t), 0.0, p])
    s = mo.MultiBlockEuler(mb, dom, G, amb, external=external)
    U = mo.uniform(dom, G, PA / (R * TA), 0.0, 0.0, PA)
    one = np.ones(U[0].shape[:2])
    U[0] = ec.prim_to_cons_axisym(*(v * one for v in w0), G)
    return s, U


def crossing(x, y, level, start=0):
    """y'nin `level`'in altına ilk inişi (start'tan sonra), doğrusal ara değer."""
    for k in range(max(start, 1), len(x)):
        if y[k - 1] >= level > y[k]:
            return float(x[k - 1] + (y[k - 1] - level) / (y[k - 1] - y[k])
                         * (x[k] - x[k - 1]))
    return None


def minima(x, p, x_max):
    """Eksen basıncının yerel dipleri (parabolik ara değer), derinliği ≥ %3 p_a."""
    out, last_max = [], p[0]
    for k in range(1, len(x) - 1):
        last_max = max(last_max, p[k])
        if x[k] < x_max and p[k] <= p[k - 1] and p[k] < p[k + 1]:
            if last_max - p[k] > 0.03 * PA:
                d1, d2 = p[k] - p[k - 1], p[k + 1] - p[k]
                h = 0.5 * (x[k + 1] - x[k - 1])
                out.append((float(x[k] - 0.5 * h * (d1 + d2) / (d2 - d1)),
                            float(p[k] / PA)))
                last_max = p[k]
    # Aynı çukurun titreşim ikizlerini at: aralarında tepe yoksa derini kalır.
    keep = []
    for m in out:
        if keep:
            i0 = np.searchsorted(x, keep[-1][0])
            i1 = np.searchsorted(x, m[0])
            peak = p[i0:i1 + 1].max() / PA
            if peak - max(m[1], keep[-1][1]) < 0.1:
                if m[1] < keep[-1][1]:
                    keep[-1] = m
                continue
        keep.append(m)
    return keep


def axis_report(case, s, w):
    """Eksen satırından Mach diski, basınç dipleri (w: jet bloğu ilkelleri)."""
    z = (s.grids[1].z_centers[:, 0] - s.grids[1].Z[0, 0]) / DE
    mach = w[:, 0, 1] / np.sqrt(G * w[:, 0, 3] / w[:, 0, 0])
    first_supersonic = int(np.argmax(mach > 1.05))
    dips = minima(z, w[:, 0, 3], CASES[case]['length'] - 0.5)
    return {'x_mach_disk': crossing(z, mach, 1.0, first_supersonic + 1),
            'mach_max': float(mach.max()),
            'dips': [[round(x, 4), round(v, 4)] for x, v in dips],
            'cells': [round(q[0] - p_[0], 4) for p_, q in zip(dips, dips[1:])]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('case', choices=sorted(CASES))
    ap.add_argument('--cells', type=int, default=16)
    ap.add_argument('--seconds', type=float, default=45.0)
    ap.add_argument('--cfl', type=float, default=0.7)
    ap.add_argument('--average-from', type=float, default=40.0)
    ap.add_argument('--until', type=float, default=120.0)
    ap.add_argument('--state', type=pathlib.Path, required=True)
    a = ap.parse_args()
    s, U = build(a.case, a.cells)
    nb = len(U)
    it, t, t_mean = 0, 0.0, 0.0
    mean = [np.zeros_like(u) for u in U]
    if a.state.exists():
        with np.load(a.state) as f:
            if (int(f['cells']) != a.cells or str(f['case']) != a.case
                    or float(f['average_from']) != a.average_from):
                raise SystemExit('durum dosyası başka vaka/ağ/ayara ait')
            U = [f[f'u{b}'] for b in range(nb)]
            mean = [f[f'm{b}'] for b in range(nb)]
            it, t, t_mean = int(f['it']), float(f['t']), float(f['t_mean'])
    unit = DE / np.sqrt(G * R * TA)
    start, it0 = time.perf_counter(), it
    while time.perf_counter() - start < a.seconds and t < a.until:
        # Başlangıç geçicisi: 200 adım birinci mertebe, CFL 0,3 → hedef.
        s.second_order = it >= 200
        cfl = min(a.cfl, 0.3 + (a.cfl - 0.3) * it / 400.0)
        dt = min(float(d.min()) for d in s.local_dt(U, cfl))
        U, _ = s.rk2(U, dt)
        it += 1
        t += dt / unit
        if t >= a.average_from:
            t_mean += dt
            for b in range(nb):
                mean[b] += dt * ec.cons_to_prim_axisym(U[b], G)
        if it % 50 == 0 and not all(np.isfinite(u).all() for u in U):
            raise SystemExit(f'IRAKSADI: iterasyon {it} — durum YAZILMADI')
    wall = time.perf_counter() - start
    _, fluxes = s.residual(U)
    np.savez(a.state, it=it, t=t, t_mean=t_mean, cells=a.cells, case=a.case,
             average_from=a.average_from,
             **{f'u{b}': u for b, u in enumerate(U)},
             **{f'm{b}': m for b, m in enumerate(mean)})
    w = [ec.cons_to_prim_axisym(u, G) for u in U]
    f0 = fluxes[0][0]
    out = {'case': a.case, 'cells': a.cells, 'iteration': it, 't_star': t,
           'averaged_t_star': t_mean / unit,
           'cell_count': sum(u.shape[0] * u.shape[1] for u in U),
           'instant': axis_report(a.case, s, w[1]),
           'mass_in': float(f0[0, :, 0].sum()),
           'mass_exit': float(f0[-1, :, 0].sum()),
           'flux_defect': list(s.flux_defect(fluxes)),
           'p_min_over_pa': float(min(x[..., 3].min() for x in w) / PA),
           'ms_per_iteration': 1e3 * wall / max(it - it0, 1),
           'build': native.build_info()['build'], 'load': (os.getloadavg()[0] if hasattr(os, 'getloadavg') else None)}
    if t_mean > 0.0:
        out['mean'] = axis_report(a.case, s, mean[1] / t_mean)
    if a.case == 'K3':
        out['expected_cell'] = expected_cell_k3()
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()

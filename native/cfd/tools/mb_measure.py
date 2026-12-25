# -*- coding: utf-8 -*-
"""COKBLOK ölçümleri — yalnız ÖLÇER, hüküm vermez (JSON yazar).

    PYTHONPATH=<build>/<yapı>/site python native/cfd/tools/mb_measure.py \
        grid|exchange|ambient

Ölçütler tests/cfd_native/test_mb_*.py'dedir ve analitik çözümden ya da
Python kâhininden gelir; bu dosyadaki hiçbir sayı "beklenen değer" değildir.
Alt süreçte koşar (debug'da ASan + kayan nokta tuzağı pytest'i öldürmesin).
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).resolve().parent)]

import numpy as np  # noqa: E402

import hrma_cfd_native as native  # noqa: E402
import mb_oracle as mo  # noqa: E402
from hrma.cfd import euler_core as ec  # noqa: E402
from hrma.cfd import grid_axisym as ga  # noqa: E402

mb = native.multiblock

FIELDS = ('Z', 'R', 'area_planar', 'volume', 'z_centers', 'r_centers',
          'face_i', 'face_j')

# Soğuk hava ve roket sınıfı gaz: test GİRDİSİ (ölçüt değil).
AIR_G, AIR_R = 1.4, 287.0
PA, TA = 101325.0, 288.15

#: Konik lüle konturu [mm]: 45° yakınsak, 15° ıraksak; boğaz düğümü düzgün
#: istasyona DÜŞMEZ (zorunlu istasyon dalı koşar). Test girdisi.
CONE_MM = [(0.0, 40.0), (13.0, 40.0), (33.0, 20.0),
           (33.0 + 20.0 / np.tan(np.radians(15.0)), 40.0)]


def analytic_nozzle(ni, nj, **kw):
    """tests/cfd/conftest.py'nin kosinüs lülesi (aynı formül, aynı boylar)."""
    lc, ld, rc, rt, re_ = 0.12, 0.18, 0.040, 0.025, 0.040
    z = np.linspace(0.0, lc + ld, ni + 1)
    conv = rt + (rc - rt) * (0.5 + 0.5 * np.cos(
        np.pi * np.clip(z, 0.0, lc) / lc))
    div = rt + (re_ - rt) * (0.5 - 0.5 * np.cos(
        np.pi * np.clip(z - lc, 0.0, ld) / ld))
    return ga.build_grid_from_wall(z, np.where(z < lc, conv, div), nj, **kw)


def rel_diff(a, b):
    a, b = np.asarray(a), np.asarray(b)
    scale = np.maximum(np.abs(a), np.abs(b))
    return float(np.max(np.abs(a - b) / np.where(scale > 0.0, scale, 1.0)))


def compare_grid(py_grid, nat):
    return {f: {'unequal': int(np.sum(getattr(py_grid, f) != nat[f])),
                'rel': rel_diff(getattr(py_grid, f), nat[f])}
            for f in FIELDS}


def reject_code(fn):
    """Adlı reddin kodu; ret yoksa 'RET YOK'."""
    try:
        fn()
    except mb.MultiBlockError as e:
        return str(e).split(']')[0].lstrip('[')
    return 'RET YOK'


# ---------------------------------------------------------------------------
# grid
# ---------------------------------------------------------------------------

LIP = 0.005          # dudak kalınlığı [m]; test girdisi


def lip_cells(grid):
    return int(round(LIP / (grid.R[-1, -1] - grid.R[-1, -2])))


def plume(grid, **kw):
    params = dict(jet_length=1.6, far_radius=0.4, lip_thickness=LIP, ni_jet=320,
                  nj_lip=lip_cells(grid), nj_ambient=48, upstream_length=0.08,
                  ni_upstream=20)
    params.update(kw)
    return mb.nozzle_plume(grid.Z, grid.R, **params)


def coarse_plume():
    """Küçük üç blok (dudak 2 hücre, geri uzantı 8 hücre): hızlı alan testleri."""
    return plume(analytic_nozzle(40, 10), ni_jet=60, nj_ambient=20, nj_lip=2,
                 lip_thickness=0.008, ni_upstream=8, jet_length=0.6,
                 far_radius=0.2)


def measure_grid():
    out = {}
    cases = {
        'cosine_60x12': analytic_nozzle(60, 12),
        'cosine_120x24': analytic_nozzle(120, 24),
        'cone_64x16': ga.build_nozzle_grid(CONE_MM, 64, 16),
        'tanh_120x24': analytic_nozzle(120, 24, first_cell_m=5e-5),
        'geometric_120x24': analytic_nozzle(120, 24, first_cell_m=5e-5,
                                            stretch='geometric'),
        'collar_120x24': analytic_nozzle(120, 24, first_cell_m=5e-5,
                                         wall_collar=ga.WallCollar()),
    }
    out['metrics'] = {k: compare_grid(g, mb.axisym_metrics(g.Z, g.R, 'absolute'))
                      for k, g in cases.items()}
    out['cell_local_vs_absolute'] = {
        k: max(rel_diff(getattr(g, f), v) for f, v in
               mb.axisym_metrics(g.Z, g.R, 'cell_local').items() if f in FIELDS)
        for k, g in cases.items()}

    z = np.linspace(0.0, 300.0, 57)
    r = 30.0 + 8.0 * np.cos(z / 40.0) + 0.02 * z
    contours = {
        'cone': CONE_MM,
        'wavy_57': list(zip(z.tolist(), r.tolist())),
        'step': [(0.0, 40.0), (10.0, 40.0), (10.0, 30.0), (25.0, 20.0),
                 (60.0, 35.0)],
        'monotone': [(0.0, 20.0), (50.0, 30.0)],
    }
    out['nozzle_nodes'] = {}
    for name, c in contours.items():
        for ni, nj in ((7, 3), (64, 16), (161, 24)):
            py = ga.build_nozzle_grid(c, ni, nj)
            zz, rr = mb.nozzle_nodes([p[0] for p in c], [p[1] for p in c], ni, nj)
            out['nozzle_nodes'][f'{name}_{ni}x{nj}'] = {
                'unequal': int(np.sum(py.Z != zz) + np.sum(py.R != rr)),
                'rel': max(rel_diff(py.Z, zz), rel_diff(py.R, rr))}

    # Üç blok: hacim analitiği (silindir / halka), yerleşim, kalite.
    out['plume'] = {}
    for name, g in (('cosine_120x24', cases['cosine_120x24']),
                    ('cone_64x16', cases['cone_64x16'])):
        for lip in (LIP, 0.0):
            d = plume(g, lip_thickness=lip, nj_lip=lip_cells(g) if lip else 0)
            q = d.quality()
            jet, amb = d.grid(1), d.grid(2)
            re_, z_e = g.R[-1, -1], g.Z[-1, 0]
            v_jet = np.pi * (re_ + lip) ** 2 * 1.6
            v_amb = np.pi * (0.4 ** 2 - (re_ + lip) ** 2) * (1.6 + 0.08)
            out['plume'][f'{name}_lip{lip}'] = {
                'quality': q,
                'jet_volume_rel': abs(jet['volume'].sum() / v_jet - 1.0),
                'ambient_volume_rel': abs(amb['volume'].sum() / v_amb - 1.0),
                'exit_column_equal': bool(
                    np.array_equal(jet['R'][0, :g.nj + 1], g.R[-1])
                    and np.array_equal(jet['Z'][0], np.full(
                        jet['Z'].shape[1], z_e))),
                'interface_equal': bool(
                    np.array_equal(jet['Z'][:, -1], amb['Z'][20:, 0])
                    and np.array_equal(jet['R'][:, -1], amb['R'][20:, 0])),
                'jet_end_rel': abs(jet['Z'][-1, 0] / (z_e + 1.6) - 1.0),
                'kinds': sorted({(p['block'], p['side'], p['begin'], p['end'],
                                  p['kind']) for p in d.patches()}),
            }

    # Geometrik dağılım: ilk hücre ve sabit oran (tanımın kendisi).
    out['fractions'] = {}
    for d0, n in ((0.001, 100), (0.01, 100), (0.05, 30), (0.2, 12), (1e-5, 40)):
        x = np.asarray(mb.geometric_fractions(d0, n))
        dx = np.diff(x)
        q = dx[1:] / dx[:-1]
        out['fractions'][f'{d0}_{n}'] = {
            'first_rel': abs(dx[0] / d0 - 1.0),
            'ratio_spread': float(np.max(np.abs(q / q.mean() - 1.0))),
            'end': float(x[-1]), 'monotone': bool(np.all(dx > 0.0))}

    # Adlı retler.
    g = cases['cosine_60x12']
    Z, R = g.Z, g.R

    def bent(di=0.0, dj=0.0, value=None, idx=(10, 5)):
        z2, r2 = Z.copy(), R.copy()
        z2[idx] += di
        r2[idx] += dj
        if value is not None:
            r2[idx] = value
        return z2, r2

    def one(z2, r2, bounds=None, **kw):
        ni, nj = z2.shape[0] - 1, z2.shape[1] - 1
        b = bounds or [(0, 'imin', 0, nj, 'external'),
                       (0, 'imax', 0, nj, 'pressure_outlet'),
                       (0, 'jmin', 0, ni, 'axis'),
                       (0, 'jmax', 0, ni, 'slip_wall')]
        return mb.Domain([('tek', z2, r2)], [], b, **kw)

    wall = [(0, 'jmin', 0, 60, 'axis'), (0, 'jmax', 0, 60, 'slip_wall')]
    half = [('a', Z[:31], R[:31]), ('b', Z[30:], R[30:])]
    half_b = [(0, 'imin', 0, 12, 'external'), (0, 'jmin', 0, 30, 'axis'),
              (0, 'jmax', 0, 30, 'slip_wall'), (1, 'jmin', 0, 30, 'axis'),
              (1, 'jmax', 0, 30, 'slip_wall'),
              (1, 'imax', 0, 12, 'pressure_outlet')]
    shifted = Z[30:].copy()
    shifted[0, 3] = np.nextafter(shifted[0, 3], 1.0)
    skewed = Z + 3.5 * (R - R[:, :1])                  # ~74° yatık i çizgileri
    stretched = np.repeat(np.concatenate(
        [np.linspace(0, 0.1, 31), 0.1 + np.linspace(0, 0.2, 31)[1:]])[:, None],
        13, axis=1)
    lifted = R + 0.001
    out['rejections'] = {
        'folded': reject_code(lambda: one(*bent(di=0.02))),
        'nan': reject_code(lambda: one(*bent(value=np.nan))),
        'negative_radius': reject_code(lambda: one(*bent(value=-1e-3, idx=(10, 0)))),
        'skew': reject_code(lambda: one(skewed, R)),
        'growth': reject_code(lambda: one(stretched, np.repeat(
            np.linspace(0, 0.04, 13)[None], 61, axis=0))),
        'closure': reject_code(lambda: one(Z + 50.0, R, origin='cell_local',
                                           closure_tol=1e-18)),
        'axis_not_zero': reject_code(lambda: one(Z, lifted)),
        'interface_one_ulp': reject_code(lambda: mb.Domain(
            [half[0], ('b', shifted, R[30:])],
            [(0, 'imax', 0, 1, 0, 12)], half_b)),
        'gap': reject_code(lambda: one(Z, R, [
            (0, 'imin', 0, 11, 'external'), (0, 'imax', 0, 12, 'far_field'),
            *wall])),
        'overlap': reject_code(lambda: one(Z, R, [
            (0, 'imin', 0, 12, 'external'), (0, 'imin', 3, 5, 'slip_wall'),
            (0, 'imax', 0, 12, 'far_field'), *wall])),
        'range': reject_code(lambda: one(Z, R, [(0, 'imin', 0, 13, 'external')])),
        'bad_side': reject_code(lambda: mb.Domain(
            half, [(0, 'imin', 0, 1, 0, 12)], half_b)),
        'bad_kind': reject_code(lambda: one(Z, R, [(0, 'imin', 0, 12, 'wal')])),
        'thin_donor': reject_code(lambda: mb.Domain(
            [('a', Z[:2], R[:2]), ('b', Z[1:], R[1:])],
            [(0, 'imax', 0, 1, 0, 12)], [])),
        'plume_lip_mismatch': reject_code(lambda: plume(g, nj_lip=0)),
        'plume_far_inside': reject_code(lambda: plume(g, far_radius=0.03)),
        'plume_growth': reject_code(lambda: plume(g, ni_jet=20)),
        'plume_exit_not_planar': reject_code(lambda: plume(
            SimpleNamespace(Z=bent(di=1e-6, idx=(60, 5))[0], R=R))),
        'type_float32': type_error(lambda: mb.axisym_metrics(
            Z.astype(np.float32), R.astype(np.float32))),
        'type_fortran': type_error(lambda: mb.axisym_metrics(
            np.asfortranarray(Z), np.asfortranarray(R))),
    }
    return out


def type_error(fn):
    try:
        fn()
    except TypeError:
        return 'TypeError'
    return 'RET YOK'


# ---------------------------------------------------------------------------
# exchange
# ---------------------------------------------------------------------------

def slice_blocks(grid, cells):
    return [(name, np.ascontiguousarray(grid.Z[a:b + 1, c:d + 1]),
             np.ascontiguousarray(grid.R[a:b + 1, c:d + 1]))
            for name, (a, b, c, d) in cells.items()]


def split_domains(grid, outer=None):
    """Aynı düğümlerin üç bölünüşü: tek blok, 2×2, T kavşaklı (3 blok).

    outer: (imin, imax, jmax) sınır türleri. Dönüş: {ad: (dom, hücre dilimleri)}.
    """
    ni, nj = grid.ni, grid.nj
    i1, j1 = ni // 3 + 1, nj // 2 - 1
    bi, bo, bw = outer or ('external', 'pressure_outlet', 'slip_wall')
    layouts = {
        'single': ({'a': (0, ni, 0, nj)}, []),
        'quad': ({'a': (0, i1, 0, j1), 'b': (i1, ni, 0, j1),
                  'c': (0, i1, j1, nj), 'd': (i1, ni, j1, nj)},
                 [(0, 'imax', 0, 1, 0, j1), (2, 'imax', 0, 3, 0, nj - j1),
                  (0, 'jmax', 0, 2, 0, i1), (1, 'jmax', 0, 3, 0, ni - i1)]),
        'tee': ({'a': (0, i1, 0, nj), 'b': (i1, ni, 0, j1),
                 'c': (i1, ni, j1, nj)},
                [(0, 'imax', 0, 1, 0, j1), (0, 'imax', j1, 2, 0, nj - j1),
                 (1, 'jmax', 0, 2, 0, ni - i1)]),
    }
    out = {}
    for name, (cells, links) in layouts.items():
        bounds = []
        for k, (a, b, c, d) in enumerate(cells.values()):
            if a == 0:
                bounds.append((k, 'imin', 0, d - c, bi))
            if b == ni:
                bounds.append((k, 'imax', 0, d - c, bo))
            if c == 0:
                bounds.append((k, 'jmin', 0, b - a, 'axis'))
            if d == nj:
                bounds.append((k, 'jmax', 0, b - a, bw))
        dom = mb.Domain(slice_blocks(grid, cells), links, bounds,
                        origin='absolute')
        out[name] = (dom, list(cells.values()))
    return out


def scatter(U, cells):
    return [np.ascontiguousarray(U[a:b, c:d]) for a, b, c, d in cells]


def gather(parts, cells, shape):
    out = np.full(shape, np.nan)
    for x, (a, b, c, d) in zip(parts, cells):
        out[a:b, c:d] = x
    return out


GAS = dict(gamma=1.2, R=350.0, P0=4.0e6, T0=3200.0)


def nozzle_state(grid, kind, seed=20261222):
    """Test girdisi: süpersonik çıkışlı alan + tohumlu bozma; 'shock' ayrıca
    x yönünde 3 kat basınç sıçraması taşır (JST sensörü ateşlesin)."""
    rng = np.random.default_rng(seed)
    g, R = GAS['gamma'], GAS['R']
    shape = (grid.ni, grid.nj)
    x = np.linspace(0.0, 1.0, grid.ni)[:, None]
    p = 3.6e6 * np.exp(-2.5 * x) * np.ones(shape)
    T = 3100.0 * (p / 3.6e6) ** ((g - 1.0) / g)
    uz = 250.0 + 2300.0 * x * np.ones(shape)
    ur = 40.0 * np.sin(6.0 * x) * (grid.r_centers / grid.R.max())
    amp = 1e-3 if kind == 'smooth' else 0.05
    p = p * (1.0 + amp * rng.uniform(-1, 1, shape))
    uz = uz * (1.0 + amp * rng.uniform(-1, 1, shape))
    if kind == 'shock':
        # Sıçrama 'quad'/'tee' i arayüzüne komşu iki hücreye yayılı.
        i1 = grid.ni // 3 + 1
        p[i1:] *= 3.0
        p[i1 - 1] *= 1.7
    return ec.prim_to_cons_axisym(p / (R * T), uz, ur, p, g)


def nozzle_external():
    """Rezervuar girişi: i = 0'a değen bloğun kendi hücrelerinden."""
    def ghost(patch, w):
        h = ec.inlet_state_from_stagnation(w[patch['block']][0], GAS['gamma'],
                                           GAS['R'], GAS['P0'], GAS['T0'])
        return np.stack([h.T, h.T])
    return ghost


def driver(dom, gamma, amb, external=None, **kw):
    s = mo.MultiBlockEuler(mb, dom, gamma, amb, **kw)
    if external is not None:
        s.external = lambda k, w: external(s.patches[k], w)
    return s


def measure_exchange():
    out = {}
    grid = analytic_nozzle(60, 12)
    amb = mb.Ambient(2.0e3, 300.0, GAS['R'])
    saved = ec.OUTLET_PB_CHARACTERISTIC
    ec.OUTLET_PB_CHARACTERISTIC = True        # yerel çıkış karakteristiktir
    try:
        doms = split_domains(grid)
        for kind in ('smooth', 'shock'):
            U = nozzle_state(grid, kind)
            ref, aux = ec.residual_axisym(U, grid, GAS['gamma'], GAS['R'],
                                          GAS['P0'], GAS['T0'], Pb=2.0e3)
            row = {'sensor_cells': aux['shock_sensor_cells']}
            single = None
            for name, (dom, cells) in doms.items():
                s = driver(dom, GAS['gamma'], amb, nozzle_external())
                r, fl = s.residual(scatter(U, cells))
                full = gather(r, cells, U.shape)
                single = full if name == 'single' else single
                fscale = max(np.abs(f[..., 0]).max() for f, _ in fl)
                row[name] = {
                    'unequal_vs_single': int(np.sum(full != single)),
                    'unequal': int(np.sum(full != ref)),
                    'rel': float(np.abs(full - ref).max() / np.abs(ref).max()),
                    'flux_defect': list(s.flux_defect(fl)),
                    'mass_flux_scale': float(fscale)}
            if kind == 'shock':
                # Ters kanıt: sensör çarpanı arayüzde taşınmazsa.
                dom, cells = doms['quad']
                s = driver(dom, GAS['gamma'], amb, nozzle_external(),
                           exchange_sensor=False)
                r, fl = s.residual(scatter(U, cells))
                row['no_sensor_exchange'] = {
                    'unequal': int(np.sum(gather(r, cells, U.shape) != ref)),
                    'flux_defect': list(s.flux_defect(fl))}
            out[kind] = row

        # Zaman ilerletme: 60 SSP-RK2 adımı, tek blok ⟷ bölünmüş.
        U0 = nozzle_state(grid, 'smooth')
        dt = 0.4 * float(ec.local_dt_axisym(U0, grid, GAS['gamma'], 1.0).min())
        final = {}
        for name, (dom, cells) in doms.items():
            s = driver(dom, GAS['gamma'], amb, nozzle_external())
            U = scatter(U0, cells)
            for _ in range(60):
                U, _ = s.rk2(U, dt)
            final[name] = gather(U, cells, U0.shape)
        out['march_60'] = {
            name: {'unequal': int(np.sum(final[name] != final['single'])),
                   'moved': float(np.abs(final[name] - U0).max()
                                  / np.abs(U0).max())}
            for name in ('quad', 'tee')}
    finally:
        ec.OUTLET_PB_CHARACTERISTIC = saved

    # impose_interface_flux: arayüz akısı bozulunca fark ölçülür ve kapanır.
    dom, cells = doms['quad']
    s = driver(dom, GAS['gamma'], amb, nozzle_external())
    _, fl = s.residual(scatter(nozzle_state(grid, 'smooth'), cells))
    fi = [mo.soa(a) for a, _ in fl]
    fj = [mo.soa(c) for _, c in fl]
    fi[1][2, 0, 1] += 7.0
    out['impose'] = {
        'measured': list(dom.interface_flux_defect(fi, fj, impose=True)),
        'after': list(dom.interface_flux_defect(fi, fj))}

    # Serbest akım: eğri lüle düğümleri, bütün dış yüzler uzak alan.
    out['freestream'] = {}
    for mach in (0.0, 0.3, 2.0):
        a = np.sqrt(AIR_G * AIR_R * TA)
        amb = mb.Ambient(PA, TA, AIR_R, coflow=mach * a)
        rho = PA / (AIR_R * TA)
        flux_ref = np.array([rho * max(mach, 1.0) * a,
                             PA + rho * (mach * a) ** 2,
                             PA + rho * (mach * a) ** 2,
                             (AIR_G / (AIR_G - 1.0) * PA
                              + 0.5 * rho * (mach * a) ** 2)
                             * max(mach, 1.0) * a])
        for name, (dom, cells) in split_domains(
                grid, ('far_field', 'far_field', 'far_field')).items():
            s = driver(dom, AIR_G, amb)
            r, fl = s.residual(mo.uniform(dom, AIR_G, rho, mach * a, 0.0, PA))
            worst = 0.0
            for b, x in enumerate(r):
                geo = s.geoms[b]
                area = (geo['area_i'][1:] + geo['area_i'][:-1]
                        + geo['area_j'][:, 1:] + geo['area_j'][:, :-1])
                net = np.abs(x) * s.grids[b].volume[..., None]
                worst = max(worst, float(np.max(
                    net / (area[..., None] * flux_ref))))
            out['freestream'][f'M{mach}_{name}'] = worst

    # Toplam korunum (gerçek plüm yerleşimi): Σ V dU/dt = −Σ sınır akısı.
    dom = coarse_plume()
    s = driver(dom, AIR_G, mb.Ambient(PA, TA, AIR_R))
    s.external = lambda _k, w: np.stack([w[0][0].T, w[0][0].T])
    rng = np.random.default_rng(7)
    U = []
    for x in mo.uniform(dom, AIR_G, 1.2, 60.0, 0.0, PA):
        U.append(x * (1.0 + 0.02 * rng.uniform(-1, 1, x.shape)))
    r, fl = s.residual(U)
    total = sum(float((x[..., 0] * gr.volume).sum()) for x, gr in zip(r, s.grids))
    boundary = 0.0
    scale = 0.0
    for p in s.patches:
        f_i, f_j = fl[p['block']]
        sel = slice(p['begin'], p['end'])
        f = {'imin': -f_i[0, sel, 0], 'imax': f_i[-1, sel, 0],
             'jmin': -f_j[sel, 0, 0], 'jmax': f_j[sel, -1, 0]}[p['side']]
        if p['kind'] != 'interface':
            boundary += float(f.sum())
        scale += float(np.abs(f).sum())
    wall = max(float(np.abs(
        fl[p['block']][0][0, p['begin']:p['end'], 0]
        if p['side'] == 'imin' else
        fl[p['block']][1][p['begin']:p['end'],
                          -1 if p['side'] == 'jmax' else 0, 0]).max())
        for p in s.patches if p['kind'] == 'slip_wall')
    out['conservation'] = {
        'mass_rel': abs(total + boundary) / scale, 'wall_mass_flux': wall,
        'flux_defect': list(s.flux_defect(fl)),
        'wall_patches': sum(p['kind'] == 'slip_wall' for p in s.patches)}
    return out


# ---------------------------------------------------------------------------
# ambient
# ---------------------------------------------------------------------------

def random_states(n, seed, mach_max):
    rng = np.random.default_rng(seed)
    p = PA * 10.0 ** rng.uniform(-0.3, 0.3, n)
    T = TA * 10.0 ** rng.uniform(-0.3, 0.9, n)
    rho = p / (AIR_R * T)
    a = np.sqrt(AIR_G * p / rho)
    m = rng.uniform(0.0, mach_max, n)
    th = rng.uniform(0.0, 2 * np.pi, n)
    ph = rng.uniform(0.0, 2 * np.pi, n)
    w = np.stack([rho, m * a * np.cos(th), m * a * np.sin(th), p])
    return w, np.cos(ph), np.sin(ph)


def tube(ni, nj, length, radius, ends, dom_kw=None):
    z = np.repeat(np.linspace(0.0, length, ni + 1)[:, None], nj + 1, axis=1)
    r = np.repeat(np.linspace(0.0, radius, nj + 1)[None], ni + 1, axis=0)
    imin, imax, jmax = ends
    return mb.Domain([('boru', z, r)], [],
                     [(0, 'imin', 0, nj, imin), (0, 'imax', 0, nj, imax),
                      (0, 'jmin', 0, ni, 'axis'), (0, 'jmax', 0, ni, jmax)],
                     **(dom_kw or {}))


def planar_reflection(ni, amplitude, mode):
    """Sağa giden homentropik BASİT dalga (tam doğrusal olmayan): u = u(p),
    J⁻ sabit. Dalga çıktıktan sonra kalan |p'| / genlik."""
    g = AIR_G
    a0 = np.sqrt(g * AIR_R * TA)
    rho0 = PA / (AIR_R * TA)
    dom = tube(ni, 2, 1.0, 0.05, ('far_field', 'far_field', 'slip_wall'))
    s = driver(dom, g, mb.Ambient(PA, TA, AIR_R, mode=mode), sensor=False)
    x = s.grids[0].z_centers
    p = PA * (1.0 + amplitude * np.exp(-((x - 0.5) / 0.05) ** 2))
    a = a0 * (p / PA) ** ((g - 1.0) / (2.0 * g))
    u = 2.0 / (g - 1.0) * (a - a0)
    U = [ec.prim_to_cons_axisym(rho0 * (p / PA) ** (1.0 / g), u, 0.0 * u, p, g)]
    dt = 0.4 / ni / (a0 + u.max() + (a - a0).max())
    # Dalga tepesi 0,5 yol alıp çıkar; 0,95/a0 anında (yansıma varsa) geri
    # dönen dalga x ≈ 0,55'tedir — henüz sol sınıra ulaşmamıştır.
    for _ in range(int(round(0.95 / a0 / dt))):
        U, _ = s.rk2(U, dt)
    w = ec.cons_to_prim_axisym(U[0], g)
    return float(np.abs(w[..., 3] - PA).max() / (amplitude * PA))


def cylindrical_reflection(nr, radius_over_sigma):
    """Eksende Gauss basınç tümseği, silindirik giden dalga (R = 1 m).

    Kesik alan (uzak alan r = R'de) ile iki kat geniş alan aynı ağ adımıyla
    ilerletilir; geniş alanın sınırından dönen dalga ölçüm süresince R'ye
    ulaşmaz (c t < 2,5 R < 3 R). r ≈ 0,7 R sondasındaki iki basınç tarihçesi
    döner; beklenen yansıma testte doğrusal akustikten (Hankel) hesaplanır.
    Sonda sınırdan uzaktadır: son hücrede dalga geçerken O(h/σ) YEREL kesme
    hatası vardır (hayalet = hücre merkezi durumu) ama içeri yayılmaz.
    """
    g = AIR_G
    a0 = np.sqrt(g * AIR_R * TA)
    rho0 = PA / (AIR_R * TA)
    amp = 1e-4
    sigma = 1.0 / radius_over_sigma
    dt = 0.4 / nr / a0
    steps = int(round(2.5 / a0 / dt))
    probe = int(0.7 * nr)
    history = {}
    for name, fac in (('cut', 1), ('wide', 2)):
        dom = tube(2, nr * fac, 2.0 / nr, float(fac),
                   ('slip_wall', 'slip_wall', 'far_field'))
        s = driver(dom, g, mb.Ambient(PA, TA, AIR_R), sensor=False)
        r = s.grids[0].r_centers
        p = PA * (1.0 + amp * np.exp(-(r / sigma) ** 2))
        U = [ec.prim_to_cons_axisym(rho0 * (p / PA) ** (1.0 / g), 0.0 * p,
                                    0.0 * p, p, g)]
        h = [0.0]
        for _ in range(steps):
            U, _k = s.rk2(U, dt)
            w = ec.cons_to_prim_axisym(U[0][:1, probe:probe + 1], g)
            h.append(float(w[0, 0, 3] / PA - 1.0) / amp)
        history[name] = h
    return {'R': 1.0, 'r_probe': (probe + 0.5) / nr, 'c_dt': a0 * dt,
            'steps': steps, **history}


def measure_ambient():
    out = {}
    g = AIR_G
    k = 2.0 / (g - 1.0)
    amb = mb.Ambient(PA, TA, AIR_R)
    still = mb.Ambient(PA, TA, AIR_R, mode='stagnant')
    a0 = np.sqrt(g * AIR_R * TA)
    rho0 = PA / (AIR_R * TA)
    w_a = np.array(amb.state)

    # Kimlik: iç = ortam (dört yön, eş akışlı ve akışsız).
    nz = np.array([1.0, -1.0, 0.0, 0.6])
    nr = np.array([0.0, 0.0, 1.0, 0.8])
    out['identity'] = {}
    for name, am in (('still_char', amb), ('still_stag', still),
                     ('coflow', mb.Ambient(PA, TA, AIR_R, coflow=0.1 * a0))):
        w = np.repeat(np.array(am.state)[:, None], 4, axis=1)
        for fn in ('far_field_state', 'pressure_outlet_state'):
            b = getattr(mb, fn)(w, am, nz, nr, g)
            scale = np.array([rho0, a0, a0, PA])[:, None]
            out['identity'][f'{name}_{fn}'] = float(
                np.max(np.abs(b - w) / scale))

    # Karakteristik kip: tanım denklemleri (R±, entropi, teğet hız).
    w, nz, nr = random_states(4000, 11, 0.9)
    am = mb.Ambient(PA, TA, AIR_R, coflow=0.15 * a0)
    b = mb.far_field_state(w, am, nz, nr, g)
    wa = np.array(am.state)

    def split(q):
        a = np.sqrt(g * q[3] / q[0])
        return q[1] * nz + q[2] * nr, -q[1] * nr + q[2] * nz, a, q[3] / q[0] ** g
    un_i, ut_i, a_i, s_i = split(w)
    un_a, ut_a, a_a, s_a = split(np.repeat(wa[:, None], w.shape[1], axis=1))
    un_b, ut_b, a_b, s_b = split(b)
    outflow = un_b >= 0.0
    out['characteristic'] = {
        'r_plus': float(np.max(np.abs(un_b + k * a_b - (un_i + k * a_i)) / (k * a_i))),
        'r_minus': float(np.max(np.abs(un_b - k * a_b - (un_a - k * a_a)) / (k * a_a))),
        'entropy': float(np.max(np.abs(s_b / np.where(outflow, s_i, s_a) - 1.0))),
        'tangential': float(np.max(np.abs(ut_b - np.where(outflow, ut_i, ut_a)) / a_a)),
        'outflow_count': int(outflow.sum()), 'inflow_count': int((~outflow).sum())}

    # Homentropik giden basit dalga: b = iç durum (yansımasızlık, cebirsel).
    ratio = np.linspace(0.5, 2.5, 41)
    a = a0 * ratio ** ((g - 1.0) / (2.0 * g))
    u = k * (a - a0)
    nz1, nr1 = np.full(41, 0.6), np.full(41, 0.8)
    w = np.stack([rho0 * ratio ** (1.0 / g), 0.6 * u, 0.8 * u, PA * ratio])
    b = mb.far_field_state(w, amb, nz1, nr1, g)
    out['simple_wave'] = float(np.max(
        np.abs(b - w) / np.array([rho0, a0, a0, PA])[:, None]))

    # Süpersonik dallar: bit-aynı kopya.
    w = np.array([[0.4, 0.4], [900.0, 900.0], [30.0, 30.0], [5e4, 5e4]])
    fast = mb.Ambient(PA, TA, AIR_R, coflow=2.0 * a0)
    out['supersonic'] = {
        'out_equals_interior': bool(np.array_equal(
            mb.far_field_state(w, amb, np.ones(2), np.zeros(2), g), w)),
        'in_equals_ambient': bool(np.array_equal(
            mb.far_field_state(w * [[1], [-0.1], [0], [1]], fast, -np.ones(2),
                               np.zeros(2), g), np.repeat(
                                   np.array(fast.state)[:, None], 2, axis=1)))}

    # Durgun rezervuar kipi ⟷ Python kâhini (n̂ = −z girişi).
    m = np.linspace(0.02, 0.6, 30)
    pi = PA * (1.0 + 0.5 * (g - 1.0) * m ** 2) ** (-g / (g - 1.0)) * 0.97
    ti = TA * (pi / PA) ** ((g - 1.0) / g)
    w = np.stack([pi / (AIR_R * ti), m * np.sqrt(g * AIR_R * ti), 0 * m, pi])
    b = mb.far_field_state(w, still, -np.ones(30), np.zeros(30), g)
    py = ec.inlet_state_from_stagnation(w.T, g, AIR_R, PA, TA).T
    h0 = g / (g - 1.0) * b[3] / b[0] + 0.5 * (b[1] ** 2 + b[2] ** 2)
    out['stagnant'] = {
        'vs_python': float(np.max(np.abs(b - py) / np.array(
            [rho0, a0, a0, PA])[:, None])),
        'total_enthalpy': float(np.max(np.abs(
            h0 / (g / (g - 1.0) * AIR_R * TA) - 1.0))),
        'entropy': float(np.max(np.abs(
            (b[3] / PA) / (b[0] / rho0) ** g - 1.0))),
        'inflow_count': int((b[1] > 0).sum())}
    # Emişte kiplerin farkı: aynı sınır hızı u_n için basınç düşümü.
    bc = mb.far_field_state(w, amb, -np.ones(30), np.zeros(30), g)
    out['entrainment'] = {
        'stagnant_vs_bernoulli': float(np.max(np.abs(
            (b[3] - PA) / (-0.5 * rho0 * b[1] ** 2) - 1.0) / (b[1] / a0) ** 2)),
        'char_vs_acoustic': float(np.max(np.abs(
            (bc[3] - PA) / (-rho0 * a0 * bc[1]) - 1.0) / (bc[1] / a0)))}
    out['stagnant_coflow_code'] = reject_code(
        lambda: mb.Ambient(PA, TA, AIR_R, coflow=5.0, mode='stagnant'))
    out['vacuum_code'] = reject_code(lambda: mb.far_field_state(
        np.array([[1.2], [-4000.0], [0.0], [PA]]), amb, np.ones(1), np.zeros(1), g))
    out['bad_state_code'] = reject_code(lambda: mb.far_field_state(
        np.array([[1.2], [np.nan], [0.0], [PA]]), amb, np.ones(1), np.zeros(1), g))
    out['negative_pressure_code'] = reject_code(lambda: mb.far_field_state(
        np.array([[1.2], [0.0], [0.0], [-1.0]]), amb, np.ones(1), np.zeros(1), g))
    out['bad_gamma_code'] = reject_code(lambda: mb.far_field_state(
        w, amb, -np.ones(30), np.zeros(30), 1.0))

    # Basınç çıkışı ⟷ Python _outlet_state karakteristik dalı (u_n ≥ 0).
    w, nz, nr = random_states(4000, 12, 1.6)
    pos = w[1] * nz + w[2] * nr >= 0.0
    w = np.ascontiguousarray(w[:, pos])
    nz, nr = nz[pos], nr[pos]
    b = mb.pressure_outlet_state(w, amb, nz, nr, g)
    saved = ec.OUTLET_PB_CHARACTERISTIC
    ec.OUTLET_PB_CHARACTERISTIC = True
    try:
        py = ec._outlet_state(w.T, np.stack([nz, nr], axis=-1), g, PA).T
    finally:
        ec.OUTLET_PB_CHARACTERISTIC = saved
    out['outlet_vs_python'] = {
        'unequal': int(np.sum(b != py)),
        'rel': float(np.max(np.abs(b - py) / np.abs(w).max(axis=1)[:, None])),
        'subsonic': int(np.sum(b[3] == PA)), 'count': int(w.shape[1])}
    # Geri akışta (u_n < 0) uzak alan durumu.
    w, nz, nr = random_states(500, 13, 0.7)
    neg = w[1] * nz + w[2] * nr < 0.0
    w = np.ascontiguousarray(w[:, neg])
    out['outlet_backflow_is_far_field'] = bool(np.array_equal(
        mb.pressure_outlet_state(w, amb, nz[neg], nr[neg], g),
        mb.far_field_state(w, amb, nz[neg], nr[neg], g)))

    # Duvar akısı ⟷ Python yıldız basıncı; MIN yüzünün işareti.
    w, nz, nr = random_states(500, 14, 0.8)
    area = np.linspace(0.1, 2.0, 500)
    un = w[1] * nz + w[2] * nr
    ps = ec.wall_star_pressure_trrs(w[3], un / np.sqrt(g * w[3] / w[0]), g)
    f_max = mb.slip_wall_flux(w, nz, nr, area, True, g)
    f_min = mb.slip_wall_flux(w, nz, nr, area, False, g)
    ref = np.stack([0 * ps, ps * nz * area, ps * nr * area, 0 * ps])
    out['wall_flux'] = {
        'rel': float(np.max(np.abs(f_max - ref)) / np.abs(ref).max()),
        'min_is_negative': bool(np.array_equal(f_min, -f_max)),
        'mass_energy_zero': bool(np.all(f_max[[0, 3]] == 0.0))}

    # Ayna hayaletleri ⟷ Python (_mirror_wall, _mirror_axis), eğri duvar.
    grid = analytic_nozzle(24, 6)
    U = nozzle_state(grid, 'smooth')
    wp = ec.cons_to_prim_axisym(U, GAS['gamma'])
    geom = ec.precompute_geometry(grid)
    out['mirror'] = {}
    for kind, bc in (('slip_wall', 'slip'), ('noslip_wall', 'noslip')):
        dom = split_domains(grid, ('external', 'pressure_outlet', kind))['single'][0]
        dom.fill_ghosts([mo.soa(wp)], GAS['gamma'], mb.Ambient(2e3, 300.0, 350.0))
        jm, ax = dom.ghosts(0, 'jmax'), dom.ghosts(0, 'jmin')
        out['mirror'][kind] = int(sum(
            np.sum(jm[q].T != ec._mirror_wall(wp[:, -1 - q], geom['wall_n_hat'], bc))
            + np.sum(ax[q].T != ec._mirror_axis(wp[:, q])) for q in (0, 1)))

    # Dalga geçirgenliği.
    out['planar'] = {
        f'{mode}_A{amp}_n{n}': planar_reflection(n, amp, mode)
        for mode, amp, n in (('characteristic', 1e-3, 100),
                             ('characteristic', 1e-3, 200),
                             ('characteristic', 0.2, 200),
                             ('stagnant', 1e-3, 200))}
    out['cylindrical'] = {f'R/sigma={q}': cylindrical_reflection(240, q)
                          for q in (6, 12)}

    # Durgun ortam, üç blok, dudak + geri uzantı: alan kıpırdamamalı.
    out['quiescent'] = {}
    for mode in ('characteristic', 'stagnant'):
        dom = coarse_plume()
        s = driver(dom, g, mb.Ambient(PA, TA, AIR_R, mode=mode))
        s.external = lambda _k, w: np.stack([w[0][0].T, w[0][0].T])
        U = mo.uniform(dom, g, rho0, 0.0, 0.0, PA)
        for _ in range(100):
            U, _ = s.rk2(U, s.local_dt(U, 0.8))
        w = [ec.cons_to_prim_axisym(x, g) for x in U]
        out['quiescent'][mode] = {
            'pressure': max(float(np.abs(x[..., 3] / PA - 1.0).max()) for x in w),
            'mach': max(float(np.hypot(x[..., 1], x[..., 2]).max()) for x in w) / a0}
    return out


GROUPS = {'grid': measure_grid, 'exchange': measure_exchange,
          'ambient': measure_ambient}

if __name__ == '__main__':
    result = GROUPS[sys.argv[1]]()
    result['build'] = native.build_info()['build']
    result['numba'] = bool(ec._kernels.NUMBA_AVAILABLE)
    result['load'] = os.getloadavg() if hasattr(os, 'getloadavg') else None
    print(json.dumps(result, ensure_ascii=False))

#!/usr/bin/env python3
"""2B akış çözücüsünün kabul ölçümü (kart SK-1): ürün kodunu DEĞİŞTİRMEZ.

    PYTHONPATH=. python3 tools/c1_kabul_olcum.py s1 --cikti DIZIN
    PYTHONPATH=. python3 tools/c1_kabul_olcum.py s3 --cikti DIZIN
    PYTHONPATH=. python3 tools/c1_kabul_olcum.py kd1 --girdi DIZIN --cikti DIZIN

s1   iki şoklu referans vakasında yakınsamayı kesen kapı (Python ve C++)
s3   ayrılma hükmünün eşiklere uzaklığı, ağ ve yineleme duyarlılığı
kd1  12 Ekim koşularının tablosu (girdi kopyalanır, md5'i yazılır)

Bütçe önceden: koşu başına ``RUN_BUDGET_S``. Python yolu iş parçacığı sınırını
ortamdan alır (NUMBA_NUM_THREADS). Ölçülemeyen satır neden ile yazılır.
"""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import sys
import time

import numpy as np

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

RUN_BUDGET_S = 180.0
CASES = ('sok_60x12', 'sok_120x24')
#: Ayrılma taraması: 1B çıkış basıncı / ortam basıncı. Eşik k = 0,40'ın iki
#: yanından seçildi (koşudan önce yazıldı).
PRESSURE_RATIOS = (1.0, 0.6, 0.45, 0.35, 0.25)
SEPARATION_GRIDS = ((60, 12), (120, 24), (240, 48))
RESIDUAL_LEVELS = (1.0e-4, 1.0e-6, 1.0e-8)


def yaz(dizin, ad, veri):
    dizin = pathlib.Path(dizin)
    dizin.mkdir(parents=True, exist_ok=True)
    yol = dizin / ad
    yol.write_text(json.dumps(veri, ensure_ascii=False, indent=1,
                              default=float) + '\n', encoding='utf-8')
    print(f'yazıldı: {yol}', flush=True)


def yuk():
    return [round(v, 1) for v in (os.getloadavg() if hasattr(os, 'getloadavg') else ())]


def blocking_gates(history_ok):
    """Hüküm üçlüsünden tutmayanların adı. ``history_ok``: ad -> True/False/None."""
    return [ad for ad, durum in history_ok.items() if durum is not True]


#: Hükmün oturma bacakları (steady.py ``settle_bands``): giriş ve çıkış debisi,
#: boğaz Mach'ı; üçü de ``settle_tol`` altında olmalı.
SETTLE_LEGS = ('mass_flow_in', 'mass_flow_out', 'throat_mach')


def verdict_gates(residual, tol_res, bands, settle_tol):
    """Hüküm bacakları: ad -> geçti mi. Ölçülmemiş bant geçmiş sayılmaz."""
    gates = {'residual': bool(residual < tol_res)}
    for ad in SETTLE_LEGS:
        v = bands.get(ad)
        gates[ad] = bool(v is not None and np.isfinite(v) and v < settle_tol)
    return gates


def python_verdict(run):
    """Python koşusunun hüküm bacakları ve öz-tutarlılık/dondurma durumu."""
    k, b = run['inputs'], run['settle_bands']
    ham = {ad: b.get(ad) for ad in b if isinstance(b.get(ad), (int, float))}
    tol = k['settle_tol']
    bacak = verdict_gates(run['final_residual_of_returned_field'],
                          k['tol_res'], b, tol)
    return {
        'converged': run['converged'],
        'status': run['convergence_status'],
        'iterations': int(run['iterations']),
        'residual': float(run['final_residual_of_returned_field']),
        'scheme_residual': run['scheme_residual_norm'],
        'tol_res': k['tol_res'], 'settle_tol': tol,
        'settle_bands': ham,
        'gates': bacak, 'blocking': blocking_gates(bacak),
        'limiter_frozen_at': run['limiter_frozen_at_iter'],
        'scheme_blocks_verdict': bool(run['scheme_residual_blocks_verdict']),
        'shock_sensor_cells': int(run['shock_sensor_cells']),
        'mass_flow_kg_s': float(run['mass_flow_out_kg_s']),
        'mass_balance_rel': float(run['mass_balance_rel']),
        'shock_column': shock_column(run['fields']['pressure_Pa']),
        'min_rho': float(np.min(run['fields']['rho_kg_m3'])),
        'min_pressure': float(np.min(run['fields']['pressure_Pa'])),
        'runtime_s': float(run['runtime_s'])}


def shock_column(p):
    """Eksen satırında en büyük basınç sıçramasının sütunu (i → i+1)."""
    p = np.asarray(p, dtype=float)[:, 0]
    return int(np.argmax(np.diff(p)))


def native_solve(grid, gas, Pb, tol, settle, budget, start=None, ladder=None,
                 native=None):
    """C++ Newton–Krylov, sınır mertebesi 2 (Python varsayılanıyla aynı)."""
    from hrma.cfd.steady import _isentropic_initial_state
    from hrma.cfd3d.gate import CFL_LADDER, climb
    if native is None:
        from hrma.cfd_native import load
        native = load('cfd')
    solver = native.solver.AxisymSolver(grid, Pb=Pb, boundary_order=2, **gas)
    if start is None:
        start = _isentropic_initial_state(grid, gas['P0'], gas['T0'],
                                          gas['gamma'], gas['R'], Pb=Pb)[0]
    t0 = time.perf_counter()
    r = climb(lambda u, o: solver.solve(
        np.ascontiguousarray(u), options=o,
        time_budget_s=max(budget - (time.perf_counter() - t0), 1e-3)),
        start, dict(tol_residual=tol, settle_tol=settle, max_steps=4000,
                    max_residual_calls=400000), ladder or CFL_LADDER)
    U = np.asarray(r['U'], dtype=float)
    return U, r, solver.residual(U)[1], time.perf_counter() - t0


def prim(U, gamma):
    from hrma.cfd.euler_core import cons_to_prim_axisym
    return cons_to_prim_axisym(U, gamma)


# ---------------------------------------------------------------------------
def olc_s1(cikti, yalniz=None, urun=False):
    from tests.cfd import conftest as ct
    from hrma.cfd import steady
    sonuc = {'ayar': 'urun' if urun else 'referans', 'butce_s': RUN_BUDGET_S, 'yuk_basta': yuk(), 'vakalar': {}}
    for ad in CASES:
        v = ct.EULER_REFERANS_VAKALARI[ad]
        c = v['cozucu']
        if urun:                 # ürün ucunun ayarı: çözücünün varsayılanları
            c = dict(c, tol_res=steady.DEFAULT_TOL_RES,
                     settle_tol=steady.DEFAULT_SETTLE_TOL,
                     max_iters=steady.DEFAULT_MAX_ITERS)
        grid = ct.lule_gridi(v['ni'], v['nj'])
        gas = {k: c[k] for k in ('P0', 'T0', 'gamma', 'R')}
        satir = {}
        if yalniz in (None, 'cpp'):
            for bant in ('hllc', 'hll'):
                satir[f'cpp_{bant}'] = _cpp_satiri(grid, gas, c, bant)
                print(ad, bant, {k: satir[f'cpp_{bant}'][k] for k in (
                    'reason', 'residual', 'mass_flow_kg_s', 'shock_column',
                    'seconds')}, flush=True)
        if yalniz in (None, 'python'):
            run = steady.solve_steady_axisym(grid, **c)
            satir['python'] = python_verdict(run)
            print(ad, 'python', {k: satir['python'][k] for k in (
                'status', 'iterations', 'residual', 'blocking',
                'mass_flow_kg_s', 'shock_column', 'runtime_s')}, flush=True)
        sonuc['vakalar'][ad] = satir
        sonuc['yuk_sonda'] = yuk()
        yaz(cikti, f"s1{'_urun' if urun else ''}"
            f"{'_' + yalniz if yalniz else ''}.json", sonuc)


def _cpp_satiri(grid, gas, c, bant):
    from hrma.cfd_native import load
    from hrma.cfd.steady import _isentropic_initial_state
    from hrma.cfd3d.gate import CFL_LADDER, climb
    native = load('cfd')
    solver = native.solver.AxisymSolver(grid, Pb=c['Pb'], boundary_order=2,
                                        shock_band_flux=bant, **gas)
    U0 = _isentropic_initial_state(grid, c['P0'], c['T0'], c['gamma'], c['R'],
                                   Pb=c['Pb'])[0]
    t0 = time.perf_counter()
    r = climb(lambda u, o: solver.solve(
        np.ascontiguousarray(u), options=o,
        time_budget_s=max(RUN_BUDGET_S / 2 - (time.perf_counter() - t0), 1e-3)),
        U0, dict(tol_residual=c['tol_res'], settle_tol=c['settle_tol'],
                 max_steps=4000, max_residual_calls=400000), CFL_LADDER)
    U = np.asarray(r['U'], dtype=float)
    m, w = solver.residual(U)[1], prim(U, c['gamma'])
    gecmis = [x[1] for x in r['history_total']]
    return {'converged': bool(r['converged']), 'reason': str(r['reason']),
            'residual': float(r['residual']), 'residual_calls': r['calls_total'],
            'cfl_caps': r['cfl_caps'], 'residual_min': min(gecmis),
            'steps': len(gecmis),
            'mass_flow_kg_s': float(m['mass_flow_out_kg_s']),
            'mass_balance_rel': abs(m['mass_flow_in_kg_s']
                                    - m['mass_flow_out_kg_s'])
            / m['mass_flow_in_kg_s'],
            'shock_column': shock_column(w[..., 3]),
            'min_rho': float(w[..., 0].min()),
            'min_pressure': float(w[..., 3].min()),
            'seconds': time.perf_counter() - t0}


# ---------------------------------------------------------------------------
def as_result(grid, U, gas, converged, reason):
    """C++ alanından ``assess_separation``ın okuduğu sonuç sözlüğü."""
    w = prim(U, gas['gamma'])
    wall = np.maximum(1.5 * w[:, -1, 3] - 0.5 * w[:, -2, 3],
                      0.5 * w[:, -1, 3])
    r_w = 0.5 * (grid.R[:-1, -1] + grid.R[1:, -1])
    i = int(np.argmin(r_w))
    return {'converged': bool(converged), 'convergence_basis': str(reason),
            'wall_pressure_Pa': wall,
            'wall_pressure_z_m': 0.5 * (grid.Z[:-1, -1] + grid.Z[1:, -1]),
            'throat': {'i': i, 'interior': 0 < i < len(r_w) - 1},
            'r_centers_m': grid.r_centers, 'z_centers_m': grid.z_centers,
            'fields': {'pressure_Pa': w[..., 3]},
            'inputs': {'P0_Pa': gas['P0'], 'T0_K': gas['T0'],
                       'gamma': gas['gamma'], 'R_J_kgK': gas['R'],
                       'boundary_order': 2}}


def threshold_distance(margin):
    """Eşiğe uzaklık: min p_w / eşik − 1. Artı: ayrılma yok; eksi: ayrılma."""
    return None if margin is None else float(margin) - 1.0


def separation_rows(result, p_ambient):
    from hrma.cfd.separation import assess_separation
    s = assess_separation(result, p_ambient)
    return {ad: {'separated': c.get('separated'),
                 'distance': threshold_distance(c.get('margin_min')),
                 'z_m': c.get('separation_z_interp_m')
                 or c.get('separation_z_m'),
                 'available': c.get('available', True)}
            for ad, c in s['criteria'].items()}, float(s['divergent_length_m'])


def olc_s3(cikti, sivi_json=None):
    from hrma.cfd.grid_axisym import build_grid_from_wall
    from hrma.flow.quasi1d import isentropic_ratios, mach_from_area_ratio
    from tests.cfd import conftest as ct
    vakalar = {'referans': dict(
        z=np.linspace(0, ct.LULE_L_CONV + ct.LULE_L_DIV, 2001),
        gas=dict(P0=ct.LULE_P0, T0=ct.LULE_T0, gamma=ct.LULE_GAMMA,
                 R=ct.LULE_R))}
    vakalar['referans']['r'] = ct.lule_duvar_yaricapi(vakalar['referans']['z'])
    if sivi_json:
        m = json.loads(pathlib.Path(sivi_json).read_text(encoding='utf-8'))
        p = np.array(m['nozzle_contour']['points'])
        vakalar['sivi'] = dict(z=p[:, 0], r=p[:, 1], gas=dict(
            P0=m['chamber_pressure'] * 1e5, T0=m['chamber_temperature'],
            gamma=m['gamma'], R=8314.462618 / m['molecular_weight']))
    sonuc = {'oranlar': PRESSURE_RATIOS, 'yuk_basta': yuk(), 'vakalar': {}}
    for ad, v in vakalar.items():
        gas = v['gas']
        Me = mach_from_area_ratio((v['r'][-1] / v['r'].min()) ** 2,
                                  gas['gamma'])
        pe = gas['P0'] * isentropic_ratios(Me, gas['gamma'])[1]
        satirlar = []
        for ni, nj in SEPARATION_GRIDS:
            z = np.linspace(v['z'][0], v['z'][-1], ni + 1)
            grid = build_grid_from_wall(z, np.interp(z, v['z'], v['r']), nj)
            U = None
            for tol in RESIDUAL_LEVELS:
                U, r, _, sure = native_solve(grid, gas, None, tol, tol,
                                             RUN_BUDGET_S / 2, start=U)
                res = as_result(grid, U, gas, r['converged'], r['reason'])
                for oran in PRESSURE_RATIOS:
                    kriter, boy = separation_rows(res, pe / oran)
                    satirlar.append({'grid': [ni, nj], 'tol': tol,
                                     'reason': r['reason'],
                                     'residual': float(r['residual']),
                                     'pe_over_pa': oran,
                                     'p_ambient_pa': pe / oran,
                                     'divergent_length_m': boy,
                                     'criteria': kriter})
                print(ad, ni, nj, tol, r['reason'], f"{r['residual']:.1e}",
                      round(sure, 1), 's', flush=True)
        sonuc['vakalar'][ad] = {'pe_1d_pa': pe, 'satirlar': satirlar,
                                'ozet': separation_summary(satirlar)}
        sonuc['yuk_sonda'] = yuk()
        yaz(cikti, 's3.json', sonuc)


def separation_summary(rows):
    """Ölçüt × ortam basıncı: hüküm üç ağda ve üç kalıntıda aynı mı."""
    out = []
    fine, mid = SEPARATION_GRIDS[-1], SEPARATION_GRIDS[-2]
    for oran in sorted({r['pe_over_pa'] for r in rows}, reverse=True):
        grup = [r for r in rows if r['pe_over_pa'] == oran]
        for ad in grup[0]['criteria']:
            c = [r['criteria'][ad] for r in grup]
            if not all(x['available'] for x in c):
                continue
            son = {tuple(r['grid']): r for r in grup
                   if r['tol'] == RESIDUAL_LEVELS[-1]}
            z = [son[g]['criteria'][ad]['z_m'] for g in (mid, fine)]
            boy = son[fine]['divergent_length_m']
            out.append({
                'pe_over_pa': oran, 'criterion': ad,
                'verdicts_equal': len({x['separated'] for x in c}) == 1,
                'separated_finest': son[fine]['criteria'][ad]['separated'],
                'distance_by_grid': [son[g]['criteria'][ad]['distance']
                                     for g in SEPARATION_GRIDS],
                'location_shift_fraction': (
                    None if None in z else abs(z[1] - z[0]) / boy)})
    return out


# ---------------------------------------------------------------------------
def olc_kd1(girdi, cikti):
    kaynak, hedef = pathlib.Path(girdi), pathlib.Path(cikti) / 'kd1_girdi'
    hedef.mkdir(parents=True, exist_ok=True)
    md5, satirlar = [], []
    for f in sorted(kaynak.glob('*.json')):
        shutil.copyfile(f, hedef / f.name)
        md5.append(f'{hashlib.md5(f.read_bytes()).hexdigest()}  {f.name}')
        d = json.loads(f.read_text(encoding='utf-8'))
        s = d['solver']
        satirlar.append({'tag': d['tag'], 'family': d['family'],
                         'epsilon': d['eps'], 'gamma': d['gamma'],
                         'grid': [d['ni'], d['nj']],
                         'integrator': d['integrator'],
                         'no_freeze': d['nofreeze_monkeypatch'],
                         'solver': {k: v for k, v in s.items()
                                    if isinstance(v, (int, float, str, bool))
                                    or v is None},
                         'exit': {k: v for k, v in d['exit'].items()
                                  if isinstance(v, (int, float))}})
    (hedef / 'md5.txt').write_text('\n'.join(md5) + '\n', encoding='utf-8')
    yaz(cikti, 'kd1.json', {'girdi_sayisi': len(satirlar),
                            'satirlar': satirlar})


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('olcum', choices=('s1', 's3', 'kd1'))
    a.add_argument('--cikti', required=True)
    a.add_argument('--girdi')
    a.add_argument('--yalniz', choices=('python', 'cpp'))
    a.add_argument('--urun', action='store_true',
                   help='s1: ürün ucunun ayarıyla (1e-8, 1e-9, 20 000)')
    n = a.parse_args(argv)
    if n.olcum == 's1':
        olc_s1(n.cikti, n.yalniz, n.urun)
    elif n.olcum == 's3':
        olc_s3(n.cikti, n.girdi)
    else:
        olc_kd1(n.girdi, n.cikti)


if __name__ == '__main__':
    main()

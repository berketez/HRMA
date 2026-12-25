# -*- coding: utf-8 -*-
"""Yan yük doğrulama koşusu (Baars 2012 TOP, NPR 25): başlat, sürdür, durdur.

Tek komutluk başlatma: ``native/cfd/tools/jet3b/yan_yuk_kos.sh``. Bu dosya bir
KOŞU sürücüsüdür; kabul hükmü ``olcut_a5.json`` ile ayrıca verilir.

Zaman doğru çekirdek A17 kulvarındadır (``urans3`` + ``hrma/cfd3d/unsteady.py``).
Ağaçta yoksa ``HRMA_URANS_TREE`` onu içeren ağacı gösterir; o da yoksa adlı ret
(açık adım seçilmez: 5 µm duvar hücresinde Δt ~1e-9 s, pencere 1e8 adım ister).

Çıktı dizini: ``ara_kayit/`` (bit-aynı sürdürme), ``sonda_*.npz`` (4 × 8 dinamik,
37 × 2 statik), ``ilerleme.log``, ``koşu.json``. ``DUR`` adlı dosya konursa koşu
ara kayıt yazıp çıkar.
"""

import argparse
import json
import os
import pathlib
import sys
import time

import numpy as np

import vakalar as v
from hrma.cfd3d import cases_sideload as sl

TREE = os.environ.get('HRMA_URANS_TREE')
if TREE:
    import hrma.cfd3d
    hrma.cfd3d.__path__.append(str(pathlib.Path(TREE) / 'hrma' / 'cfd3d'))

pl = v.pl
RT, PA = sl.CASE['throat_radius_m'], sl.ambient_pressure()
EXIT_DONE, EXIT_REFUSED = 0, 3
#: Rampada iç yineleme bir onlukla biter ve kesme hatası ölçütü aranmaz: bu evre
#: istatistiğe girmez, yalnız taşınan alanı ağa oturtur. Asıl koşu çekirdeğin
#: varsayılanıyladır (her denklem ≥ 2 onluk + kesme ölçütü; A17).
RAMP_OPTIONS = {'drop': 0.1, 'truncation_factor': 0.0}
RAMP_STEPS = 15                       # 5 basamak × 3 adım (dt/16 → dt)


def load_core():
    try:
        import hrma_cfd_native as native
        from hrma.cfd3d import unsteady
        native.urans3.Urans3D
    except (ImportError, AttributeError) as e:
        print(f'RET urans3_yok: {e}. A17 kulvarı birleşmemiş; HRMA_URANS_TREE '
              've PYTHONPATH ile onu içeren ağacı verin.', file=sys.stderr)
        raise SystemExit(EXIT_REFUSED)
    return native, unsteady


class Probes:
    """Duvar sondaları: en yakın duvar yüzü (uzaklığı raporlanır)."""

    def __init__(self, mesh, folder):
        self.folder, self.rows, self.times = folder, [], []
        s = sl.stations()
        xyz, tag = [], []
        for kind in ('dynamic', 'static'):
            q = s[kind]
            for x, r in zip(q['x_m'], q['r_m']):
                for t in q['theta_rad']:
                    xyz.append((x, r * np.cos(t), r * np.sin(t)))
                    tag.append((kind, x / RT, t))
        self.tag, self.where, best = tag, [None] * len(xyz), np.full(len(xyz), np.inf)
        xyz = np.array(xyz)
        for q, p in enumerate(mesh['patches']):
            if p['name'] != 'nozzle_wall':
                continue
            n = mesh['blocks'][p['block']]['nodes'][:, -1]
            c = 0.25 * (n[1:, 1:] + n[1:, :-1] + n[:-1, 1:] + n[:-1, :-1])
            (i0, i1), (k0, k1) = p['range']
            c = c[i0:i1, k0:k1]
            d = np.linalg.norm(c[:, :, None] - xyz[None, None], axis=-1)
            for m in range(len(xyz)):
                a = np.unravel_index(int(np.argmin(d[..., m])), d.shape[:2])
                if d[a + (m,)] < best[m]:
                    best[m], self.where[m] = d[a + (m,)], (q,) + a
        self.offset_m = float(best.max())

    def take(self, core):
        cache = {q: core.wall_pressure(q) for q in {w[0] for w in self.where}}
        self.rows.append([cache[q][i, k] for q, i, k in self.where])
        self.times.append(core.time)

    def save(self, step):
        if self.rows:
            np.savez_compressed(self.folder / f'sonda_{step:09d}.npz',
                                time_s=np.array(self.times),
                                p_pa=np.array(self.rows, np.float32),
                                kind=[t[0] for t in self.tag],
                                x_over_rt=[t[1] for t in self.tag],
                                theta_rad=[t[2] for t in self.tag])
            self.rows, self.times = [], []


def separation(mesh, core):
    """Çevre boyunca ayrılma yeri: en küçük, ortalama, en büyük (x/r*)."""
    out = []
    for q, p in enumerate(mesh['patches']):
        if p['name'] == 'nozzle_wall':
            x = pl.cell_centres(mesh['blocks'][p['block']]['nodes'])[:, -1]
            w = np.asarray(core.wall_pressure(q))
            (i0, i1), (k0, k1) = p['range']
            for k in range(k1 - k0):
                s = sl.separation_point(x[i0:i1, k0 + k, 0], w[:, k], PA)
                out.append(np.nan if s is None else s / RT)
    return (float(np.nanmin(out)), float(np.nanmean(out)), float(np.nanmax(out)),
            int(np.isnan(out).sum())) if not np.isnan(out).all() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=pathlib.Path, required=True)
    ap.add_argument('--coarse', type=pathlib.Path, required=True,
                    help='yan_yuk_kaba.py urans çıktısı (.npz)')
    ap.add_argument('--n-theta', type=int, default=48)
    ap.add_argument('--first-cell', type=float, default=5e-6)
    ap.add_argument('--coarse-first-cell', type=float, default=5e-6,
                    help='kaba çözümün duvar hücresi [m]')
    ap.add_argument('--dt', type=float, default=2.5e-6)
    ap.add_argument('--seed', type=float, default=1e-3)
    ap.add_argument('--budget-h', type=float, required=True)
    ap.add_argument('--checkpoint-min', type=float, default=30.0)
    ap.add_argument('--settle-steps', type=int, default=400,
                    help='kayıtsız oturma adımı (gevşek iç ölçüt); rampadan sonra')
    ap.add_argument('--max-steps', type=int, default=0, help='0: plandaki sayı')
    a = ap.parse_args()
    begun = time.monotonic()
    left = lambda: 3600.0 * a.budget_h - (time.monotonic() - begun)
    native, un = load_core()
    a.out.mkdir(parents=True, exist_ok=True)
    log = open(a.out / 'ilerleme.log', 'a', encoding='utf-8')

    def tell(text):
        line = time.strftime('%F %T ') + text
        print(line, flush=True)
        log.write(line + '\n')
        log.flush()

    mesh = sl.full_mesh(a.n_theta, first_cell=a.first_cell)
    core = native.urans3.Urans3D(mesh, gamma=sl.GAMMA, R=sl.R_AIR,
                                 viscous=sl.AIR, **sl.SCHEME)
    plan = sl.run_plan(core.cells, dt_s=a.dt, checkpoint_s=60.0 * a.checkpoint_min)
    total = a.max_steps or plan['steps']
    wall = [q for q, p in enumerate(mesh['patches']) if p['name'] == 'nozzle_wall']
    recorder, probes = un.Recorder(mesh, wall), Probes(mesh, a.out)
    setup = {'case': sl.CASE['name'], 'n_theta': a.n_theta, 'dt_s': a.dt,
             'first_cell_m': a.first_cell, 'seed': a.seed}
    folder = a.out / 'ara_kayit'
    if (folder / 'durum.json').exists():
        un.load_checkpoint(folder, core, mesh, recorder, setup)
        tell(f'SÜRDÜRÜLDÜ t = {core.time * 1e3:.4f} ms, kayıt '
             f'{len(recorder.data["time"])}')
    else:
        coarse = sl.coarse_mesh(first_cell=a.coarse_first_cell, nozzle_only=True)
        with np.load(a.coarse) as z:
            U = [z[f'u{b}'] for b in range(len(coarse['blocks']))]
        U = sl.seed_mode_one(mesh, sl.revolve(coarse, U, mesh), a.seed)
        core.start(U)
        tell(f'BAŞLADI hücre {core.cells}, N_teta {a.n_theta}, sonda en çok '
             f'{probes.offset_m * 1e3:.2f} mm uzakta, plan {total} adım, alt sınır '
             f'{plan["wall_days_serial_lower_bound"]:.1f} gün')
        r = un.ramp(core, mesh, dt_first=a.dt / 16, dt=a.dt, hold=3,
                    options=RAMP_OPTIONS,
                    time_budget_s=max(1.0, left()), cancel=(a.out / 'DUR').exists,
                    progress=lambda _s, k, n, d: tell(
                        f'rampa t = {core.time * 1e6:.2f} µs iç '
                        f'{d["inner_iterations"]}, kalan bütçe {left() / 60:.0f} dk'))
        tell(f'rampa: {r["reason"]}, t = {core.time * 1e6:.2f} µs, '
             f'{r["last_rejection"]}')
        if r['reason'] != 'completed':
            un.save_checkpoint(folder, core, mesh, recorder, setup)
            raise SystemExit(0 if r['reason'] == 'time_budget' else 1)
        un.save_checkpoint(folder, core, mesh, recorder, setup)
    last = [time.monotonic()]
    stop = a.out / 'DUR'

    def settling(_stage, done, chunk, d):
        now = time.monotonic()
        if now - last[0] >= 30.0 or done == chunk:
            last[0] = now
            tell(f'oturma {int(core.state()["steps"])}/{RAMP_STEPS + a.settle_steps} '
                 f't = {core.time * 1e3:.4f} ms iç {d["inner_iterations"]} '
                 f'x_s/r* {separation(mesh, core)}')

    # Oturma: geçiş istatistiğe girmez; iç ölçüt rampadaki gibi gevşektir.
    n = RAMP_STEPS + a.settle_steps - int(core.state()['steps'])
    if n > 0 and not recorder.data['time'] and left() > 1.0:
        r = un.run(core, mesh, dt=a.dt, steps=n, options=RAMP_OPTIONS,
                   checkpoint=folder, checkpoint_every_s=60.0 * a.checkpoint_min,
                   setup=setup, time_budget_s=max(1.0, left()), cancel=stop.exists,
                   progress=settling)
        tell(f'oturma: {r["reason"]}, {r["intervals_done"]} adım, '
             f'{r["seconds"]:.0f} s {r["last_rejection"]}')
        if r['reason'] not in ('completed', 'time_budget', 'cancelled'):
            raise SystemExit(1)

    def progress(_stage, done, chunk, d):
        probes.take(core)
        now = time.monotonic()
        if now - last[0] >= 60.0 or done == chunk:
            last[0] = now
            n = len(recorder.data['time'])
            f = np.hypot(*recorder.map.side_force_from_mode(
                np.asarray(recorder.data['modes'][-1])[None][..., 1]).T)
            rate = d['remaining_s'] / max(chunk - done, 1) if chunk > done else None
            tell(f'adım {n}/{total} t = {core.time * 1e3:.4f} ms iç '
                 f'{d["inner_iterations"]} x_s/r* {separation(mesh, core)} yan kuvvet '
                 f'{float(f[0]):.4g} N' + ('' if rate is None else
                                           f' kalan ~{rate * (total - n) / 3600:.1f} sa'))

    seconds, code = None, 0
    while len(recorder.data['time']) < total and left() > 1.0 and not stop.exists():
        n = total - len(recorder.data['time'])
        chunk = min(n, 2 if seconds is None else
                    max(1, int(60.0 * a.checkpoint_min / seconds)))
        r = un.run(core, mesh, dt=a.dt, steps=chunk, recorder=recorder,
                   checkpoint=folder, checkpoint_every_s=float('inf'), setup=setup,
                   time_budget_s=max(1.0, left()), cancel=stop.exists,
                   progress=progress)
        probes.save(int(core.state()['steps']))
        if r['intervals_done']:
            seconds = r['seconds'] / r['intervals_done']
        if r['reason'] not in ('completed', 'time_budget', 'cancelled'):
            tell(f'DURDU: {r["reason"]} {r["last_rejection"]}')
            code = 1
            break
    done = len(recorder.data['time'])
    summary = recorder.summary(a.dt) if done else None
    v.dump(a.out / 'kosu.json', {
        'schema': 'hrma-sideload-run/1', 'setup': setup, 'plan': plan,
        'steps_done': done, 'steps_planned': total, 'time_s': core.time,
        'seconds_per_step': seconds, 'cells': core.cells,
        'separation_x_over_rt': separation(mesh, core),
        'summary': summary, 'load': (os.getloadavg()[0] if hasattr(os, 'getloadavg') else None),
        'verdict': 'YOK: kabul olcut_a5.json ile ayrıca verilir'})
    tell(f'BİTTİ adım {done}/{total}, adım başına {seconds} s, çıkış {code}')
    raise SystemExit(code if done < total else EXIT_DONE)


if __name__ == '__main__':
    main()

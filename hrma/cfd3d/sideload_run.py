# -*- coding: utf-8 -*-
"""Yan yük doğrulama koşusu (Baars 2012 TOP nozul, NPR 25): tek komut.

    python -m hrma.cfd3d.cases_sideload --out DİZİN --hours 10

Aynı komut yeniden verilirse son ara kayıttan sürer (bit-aynı, iş parçacığı
sayısından bağımsız). Durdurmak: ``DİZİN/DUR`` adlı boş dosya ya da Ctrl-C.
``--status`` koşuya dokunmadan özeti basar.

Evreler: (1) kaba eksenel simetrik çözümden başlangıç alanı + bir kez verilen
m = 1 bozuntusu, (2) Δt rampası, (3) kayıtsız oturma (gevşek iç ölçüt), (4)
kayıtlı koşu (çekirdeğin varsayılan iç ölçütü). Yalnız (4) istatistiğe girer.

Dizin: ``ara_kayit/`` (sürdürme), ``sonda_*.npz`` (deneyin 32 dinamik, 74 statik
basınç yeri), ``ilerleme.log``, ``kosu.json`` (makine okur), ``OZET.md`` (insan
okur). KABUL HÜKMÜ BURADA VERİLMEZ: ``olcut_a5.json`` ile ayrıca verilir; bütün
yan kuvvet sayıları "doğrulanmadı" etiketi taşır. Program ekranında görünmez.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import sys
import time

import numpy as np

from . import cases_sideload as sl
from . import unsteady as un
from .plume3d import cell_centres

SCHEMA = 'hrma-sideload-run/2'
EXIT_DONE, EXIT_FAILED, EXIT_REFUSED, EXIT_BUSY = 0, 1, 3, 4
STOP_NAME, LOCK_NAME, CHECKPOINT = 'DUR', 'kosu.pid', 'ara_kayit'
COARSE_START = sl.DATA / 'kaba_baslangic.npz'
#: Kaba başlangıç çözümünün duvar hücresi [m] (``yan_yuk_kaba.py``).
COARSE_FIRST_CELL_M = 5.0e-6
#: Rampa ve oturmada iç yineleme bir onlukla biter, kesme hatası ölçütü aranmaz:
#: bu evreler istatistiğe girmez, yalnız taşınan alanı ağa oturtur.
LOOSE = {'drop': 0.1, 'truncation_factor': 0.0}
RAMP_LEVELS, RAMP_HOLD = 4, 3                 # Δt/16 → Δt, basamak başına 3 adım
RAMP_STEPS = (RAMP_LEVELS + 1) * RAMP_HOLD
#: Kilit bu süreden uzun yazılmadıysa bayat sayılır [s].
LOCK_STALE_S = 900.0


class RunRefused(RuntimeError):
    def __init__(self, code, message, exit_code=EXIT_REFUSED):
        super().__init__(f'{code}: {message}')
        self.code, self.exit_code = code, exit_code


# --- kilit ve günlük ----------------------------------------------------------

def _alive(pid):
    """Süreç yaşıyor mu; bilinmiyorsa (Windows) ``None``."""
    if os.name != 'posix':
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Lock:
    """Aynı dizinde ikinci koşuyu önler; ``beat`` dosyayı tazeler."""

    def __init__(self, folder):
        self.path = pathlib.Path(folder) / LOCK_NAME

    def __enter__(self):
        for _ in range(2):
            try:
                handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if self._held():
                    raise RunRefused(
                        'already_running', f'{self.path} başka bir koşunun',
                        EXIT_BUSY) from None
                self.path.unlink(missing_ok=True)
                continue
            with os.fdopen(handle, 'w') as f:
                f.write(str(os.getpid()))
            return self
        raise RunRefused('already_running', f'{self.path} alınamadı', EXIT_BUSY)

    def _held(self):
        try:
            pid = int(self.path.read_text() or 0)
            age = time.time() - self.path.stat().st_mtime
        except (OSError, ValueError):
            return False
        alive = _alive(pid) if pid > 0 else False
        return age < LOCK_STALE_S if alive is None else alive

    def beat(self):
        os.utime(self.path)

    def __exit__(self, *_):
        self.path.unlink(missing_ok=True)


def _dump(path, data):
    path = pathlib.Path(path)
    tmp = path.with_name(path.name + '.yazim')
    tmp.write_text(data if isinstance(data, str) else json.dumps(
        data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


# --- sondalar ------------------------------------------------------------------

class Probes:
    """Deneyin basınç yerleri: en yakın duvar yüzü (uzaklığı raporlanır)."""

    def __init__(self, mesh, folder, case=sl.CASE):
        self.folder, self.rows, self.times = pathlib.Path(folder), [], []
        rt, s = case['throat_radius_m'], sl.stations()
        xyz, self.tag = [], []
        for kind in ('dynamic', 'static'):
            for x, r in zip(s[kind]['x_m'], s[kind]['r_m']):
                for t in s[kind]['theta_rad']:
                    xyz.append((x, r * np.cos(t), r * np.sin(t)))
                    self.tag.append((kind, x / rt, t))
        xyz = np.array(xyz)
        best, self.where = np.full(len(xyz), np.inf), [None] * len(xyz)
        for q, p in enumerate(mesh['patches']):
            if p['name'] != 'nozzle_wall':
                continue
            n = mesh['blocks'][p['block']]['nodes'][:, -1]
            c = 0.25 * (n[1:, 1:] + n[1:, :-1] + n[:-1, 1:] + n[:-1, :-1])
            (i0, i1), (k0, k1) = p['range']
            d = np.linalg.norm(c[i0:i1, k0:k1, None] - xyz[None, None], axis=-1)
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
        """Alınmış satırları tek parça dosyaya yazar (atomik)."""
        if not self.rows:
            return
        path = self.folder / f'sonda_{step:09d}.npz'
        tmp = path.with_name(path.name + '.yazim')
        with open(tmp, 'wb') as f:
            np.savez_compressed(
                f, time_s=np.array(self.times), p_pa=np.array(self.rows, np.float32),
                kind=[t[0] for t in self.tag], x_over_rt=[t[1] for t in self.tag],
                theta_rad=[t[2] for t in self.tag])
        os.replace(tmp, path)
        self.rows, self.times = [], []


def separation(mesh, core, case=sl.CASE):
    """Çevre boyunca ayrılma yeri x/r*: (en küçük, ortalama, en büyük, ayrılmayan)."""
    out, rt, pa = [], case['throat_radius_m'], sl.ambient_pressure(case)
    for q, p in enumerate(mesh['patches']):
        if p['name'] != 'nozzle_wall':
            continue
        x = cell_centres(mesh['blocks'][p['block']]['nodes'])[:, -1]
        w = np.asarray(core.wall_pressure(q))
        (i0, i1), (k0, k1) = p['range']
        for k in range(k1 - k0):
            s = sl.separation_point(x[i0:i1, k0 + k, 0], w[:, k], pa)
            out.append(np.nan if s is None else s / rt)
    if not out or np.isnan(out).all():
        return None
    return (float(np.nanmin(out)), float(np.nanmean(out)), float(np.nanmax(out)),
            int(np.isnan(out).sum()))


# --- koşu -----------------------------------------------------------------------

def start_state(mesh, seed, coarse_path=COARSE_START,
                coarse_first_cell=COARSE_FIRST_CELL_M):
    """Kaba eksenel simetrik çözüm tam çevreye taşınır, m = 1 bozuntusu eklenir."""
    path = pathlib.Path(coarse_path)
    if not path.exists():
        raise RunRefused('coarse_start_missing', f'{path} yok')
    coarse = sl.coarse_mesh(first_cell=coarse_first_cell, nozzle_only=True)
    with np.load(path, allow_pickle=False) as z:
        U = [z[f'u{b}'] for b in range(len(coarse['blocks']))]
    return sl.seed_mode_one(mesh, sl.revolve(coarse, U, mesh), seed)


class Run:
    """Bir koşu dizini. ``mesh``, ``core`` ve ``state`` sınamada dışarıdan verilir."""

    def __init__(self, folder, core, mesh, setup, *, hours, checkpoint_s=1800.0,
                 settle_steps=400, max_steps=None, tell=print):
        self.folder, self.core, self.mesh = pathlib.Path(folder), core, mesh
        self.setup, self.settle_steps = dict(setup), int(settle_steps)
        self.begun, self.budget = time.monotonic(), 3600.0 * float(hours)
        self.checkpoint_s = float(checkpoint_s)
        self.plan = sl.run_plan(core.cells, dt_s=setup['dt_s'],
                                checkpoint_s=checkpoint_s)
        self.total = int(max_steps or self.plan['steps'])
        wall = [q for q, p in enumerate(mesh['patches'])
                if p['name'] == 'nozzle_wall']
        self.recorder, self.probes = un.Recorder(mesh, wall), Probes(mesh, folder)
        self.tell, self.lock = tell, None
        self.trace, self.seconds_per_step, self.told = [], {}, 0.0
        self.phase, self.reason = 'start', 'completed'
        self.interrupted = False

    # ............................................................ yardımcılar
    def left(self):
        return self.budget - (time.monotonic() - self.begun)

    def stopped(self):
        return self.interrupted or (self.folder / STOP_NAME).exists()

    def steps(self):
        return int(self.core.state()['steps'])

    def recorded(self):
        return len(self.recorder.data['time'])

    def _call(self, fn, **kw):
        begun, before = time.monotonic(), self.steps()
        r = fn(self.core, self.mesh, setup=self.setup, cancel=self.stopped,
               time_budget_s=max(1.0, self.left()), progress=self._progress, **kw)
        done = self.steps() - before
        if done:
            self.seconds_per_step[self.phase] = (time.monotonic() - begun) / done
        self.reason = r['reason']
        return r

    def _progress(self, _stage, done, chunk, detail):
        if self.phase == 'record':
            self.probes.take(self.core)
        now = time.monotonic()
        if now - self.told < 30.0 and done != chunk:
            return
        self.told = now
        if self.lock is not None:
            self.lock.beat()
        x = separation(self.mesh, self.core)
        row = {'phase': self.phase, 'step': self.steps(),
               'recorded': self.recorded(), 'time_s': self.core.time,
               'separation_x_over_rt': x}
        if self.phase == 'record':
            m = np.asarray(self.recorder.data['modes'][-1])[None][..., 1]
            row['side_force_n'] = float(np.hypot(
                *self.recorder.map.side_force_from_mode(m).T)[0])
        self.trace.append(row)
        self.tell(f"{self.phase} adım {row['step']} kayıt {row['recorded']}/{self.total} "
                  f"t = {self.core.time * 1e3:.4f} ms iç {detail['inner_iterations']} "
                  f'x_s/r* {None if x is None else [round(v, 2) for v in x[:3]]} '
                  f'kalan bütçe {self.left() / 60:.0f} dk')

    def _loop(self, fn, last):
        """``fn``i ara kayıt aralığı boyunda parçalarla ``last`` adıma sürer."""
        while not self.stopped() and self.left() > 1.0:
            todo = last() if callable(last) else last
            if todo <= 0:
                return True
            pace = self.seconds_per_step.get(self.phase)
            chunk = min(todo, 2 if pace is None else
                        max(1, int(self.checkpoint_s / pace)))
            r = fn(chunk)
            self.write()
            if r['reason'] != 'completed':
                if r['reason'] not in ('time_budget', 'cancelled'):
                    self.tell(f"DURDU: {r['reason']} {r['last_rejection']}")
                return False
        self.reason = 'cancelled' if self.stopped() else 'time_budget'
        return False

    # ................................................................ evreler
    def execute(self, state):
        """Koşuyu başlatır ya da sürdürür; dönen: bitti mi."""
        store, dt = self.folder / CHECKPOINT, self.setup['dt_s']
        if (store / 'durum.json').exists():
            un.load_checkpoint(store, self.core, self.mesh, self.recorder, self.setup)
            old = self.folder / 'kosu.json'
            if old.exists():
                self.trace = json.loads(old.read_text(encoding='utf-8')).get('trace', [])
            self.tell(f'SÜRDÜRÜLDÜ adım {self.steps()}, kayıt {self.recorded()}, '
                      f't = {self.core.time * 1e3:.4f} ms')
        else:
            self.core.start(state() if callable(state) else state)
            self.tell(f'BAŞLADI hücre {self.core.cells}, plan {self.total} kayıtlı adım, '
                      f'sonda en çok {self.probes.offset_m * 1e3:.2f} mm uzakta')
        save = lambda: un.save_checkpoint(store, self.core, self.mesh,
                                          self.recorder, self.setup)

        def loose(n):
            # Rampa basamağı adım sayısından bulunur: yarıda kalan rampa da sürer.
            at = self.steps()
            level = max(0, RAMP_LEVELS - at // RAMP_HOLD)
            if level or at < RAMP_STEPS:
                n = min(n, RAMP_HOLD - at % RAMP_HOLD)
            r = self._call(un.run, dt=dt / 2 ** level, steps=n, options=LOOSE,
                           checkpoint=store, checkpoint_every_s=self.checkpoint_s)
            return r

        def tight(n):
            r = self._call(un.run, dt=dt, steps=n, recorder=self.recorder,
                           checkpoint=store, checkpoint_every_s=math.inf)
            self.probes.save(self.steps())
            return r
        ok = True
        if not self.recorded():
            self.phase = 'settle'
            ok = self._loop(loose, lambda: RAMP_STEPS + self.settle_steps - self.steps())
        if ok:
            self.phase = 'record'
            ok = self._loop(tight, lambda: self.total - self.recorded())
        save()
        self.write()
        return ok

    def station_spacing(self):
        x = self.recorder.map.x / sl.CASE['throat_radius_m']
        near = np.diff(x)[(x[1:] > 5.0) & (x[1:] < 8.0)]
        return float(near.max())

    # ................................................................. rapor
    def report(self):
        n = self.recorded()
        pace = self.seconds_per_step.get('record')
        try:
            load = os.getloadavg()[0]
        except (AttributeError, OSError):
            load = None
        return {
            'schema': SCHEMA, 'case': sl.CASE['name'], 'setup': self.setup,
            'cells': self.core.cells, 'plan': self.plan, 'phase': self.phase,
            'reason': self.reason, 'steps': self.steps(), 'steps_recorded': n,
            'steps_planned': self.total, 'time_s': self.core.time,
            'recorded_window_s': n * self.setup['dt_s'],
            'seconds_per_step': self.seconds_per_step,
            'days_to_finish': None if pace is None else
            pace * (self.total - n) / 86400.0,
            'separation_x_over_rt': separation(self.mesh, self.core),
            'separation_measured_x_over_rt': sl.CASE['separation_x_over_rt'],
            'station_spacing_x_over_rt': self.station_spacing(),
            'probe_offset_m': self.probes.offset_m,
            'summary': (self.recorder.summary(self.setup['dt_s']) if n else None),
            'verdict': None,
            'verdict_basis': 'olcut_a5.json ayrıca uygulanır; bu dosya hüküm vermez',
            'load_average_1min': load, 'trace': self.trace[-2000:]}

    def write(self):
        data = self.report()
        _dump(self.folder / 'kosu.json', data)
        _dump(self.folder / 'OZET.md', summary_text(data))


def side_force_text(side, samples):
    """Yan kuvvetin tek satırı; hüküm vermez, yetmeyen kayıtta sayı yok."""
    if not side or side.get('status') == 'not_evaluated':
        return f'değerlendirilmedi: {samples} örnek var, en az 64 gerekir'
    if side.get('mean_n') is None or side.get('rms_n') is None:
        return f"değerlendirilmedi ({side.get('status')})"
    mean, peak = np.ravel(side['mean_n']), side.get('peak_n')
    return (f"ortalama {np.hypot(*mean[:2]) if mean.size > 1 else mean[0]:.3g} N, "
            f"RMS {np.linalg.norm(np.ravel(side['rms_n'])):.3g} N"
            + ('' if peak is None else f', en çok {float(np.max(peak)):.3g} N')
            + '; doğrulanmadı')


def summary_text(d):
    """``kosu.json`` → insan okur özet. Ölçülmeyen her satır "ölçülmedi" yazar."""
    f = lambda v, unit: 'ölçülmedi' if v is None else f'{v:.3g} {unit}'
    x, s = d['separation_x_over_rt'], d['summary'] or {}
    side = s.get('side_force') or {}
    rows = [
        ('Durum', f"{d['phase']} · {d['reason']}"),
        ('Ağ', f"{d['cells']} hücre, çevrede {d['setup'].get('n_theta')}, duvar hücresi "
               f"{d['setup'].get('first_cell_m')} m"),
        ('Adım', f"{d['steps']} ({d['steps_recorded']} kayıtlı / {d['steps_planned']} plan), "
                 f"Δt {d['setup']['dt_s']:g} s"),
        ('Benzetilen süre', f"{d['time_s'] * 1e3:.4f} ms; kayıtlı pencere "
                            f"{d['recorded_window_s'] * 1e3:.4f} ms / plan "
                            f"{d['plan']['window_s'] * 1e3:.0f} ms"),
        ('Adım süresi', f"oturma {f(d['seconds_per_step'].get('settle'), 's')}, "
                        f"kayıt {f(d['seconds_per_step'].get('record'), 's')}"),
        ('Planın kalanı', f(d['days_to_finish'], 'gün (bugünkü hızla)')),
        ('Ayrılma yeri x/r*', 'ayrılma yok' if x is None else
         f'{x[0]:.2f} – {x[2]:.2f}, ortalama {x[1]:.2f}; deney '
         f"{d['separation_measured_x_over_rt']:g} ± "
         f"{sl.CASE['separation_band_x_over_rt']:g}"),
        ('Eksen istasyonu', f"ayrılma bölgesinde {d['station_spacing_x_over_rt']:.2f} r* arayla "
                            '(ayrılma yeri bundan ince okunmaz)'),
        ('Sondaların yeri', f"en çok {d['probe_offset_m'] * 1e3:.2f} mm kayık"),
        ('Yan kuvvet', side_force_text(side, d['steps_recorded'])),
    ]
    return ('# Yan yük doğrulama koşusu\n\nBaars ve ark. 2012, TOP nozul, NPR 25. '
            'Bu özet hüküm vermez; yan kuvvet sayıları doğrulanmamıştır.\n\n'
            '| | |\n|---|---|\n' + ''.join(f'| {a} | {b} |\n' for a, b in rows))


# --- komut satırı -----------------------------------------------------------------

def parser():
    ap = argparse.ArgumentParser(
        prog='python -m hrma.cfd3d.cases_sideload',
        description='Yan yük doğrulama koşusu (Baars 2012 TOP, NPR 25). Aynı komut '
                    'koşuyu sürdürür; durdurmak için çıktı dizinine DUR dosyası koyun.')
    ap.add_argument('--out', type=pathlib.Path, required=True, help='çıktı dizini')
    ap.add_argument('--hours', type=float, help='süre bütçesi [saat]')
    ap.add_argument('--n-theta', type=int, default=24,
                    help='çevredeki hücre (8\'in katı, ≥ 24)')
    ap.add_argument('--first-cell', type=float, default=2.0e-5, help='duvar hücresi [m]')
    ap.add_argument('--axial-cell', type=float, default=0.4,
                    help='ıraksak bölümde en büyük eksen hücresi [r*]; deneyin port '
                         'aralığı 0,45 r*. 0: çevredeki hücreyle eş boy')
    ap.add_argument('--dt', type=float, default=2.5e-6, help='zaman adımı [s]')
    ap.add_argument('--seed', type=float, default=1.0e-3,
                    help='başlangıçtaki m = 1 bozuntusu (bağıl)')
    ap.add_argument('--settle-steps', type=int, default=400,
                    help='kayıtsız oturma adımı')
    ap.add_argument('--max-steps', type=int, default=0, help='kayıtlı adım (0: plan)')
    ap.add_argument('--checkpoint-min', type=float, default=20.0,
                    help='ara kayıt aralığı [dk]')
    ap.add_argument('--threads', type=int, default=0,
                    help='iş parçacığı (0: çekirdeğin varsayılanı); sonucu değiştirmez')
    ap.add_argument('--status', action='store_true', help='yalnız özeti yazdır')
    return ap


def load_core():
    from .run3d import RunRefused as Missing, load_native
    try:
        native = load_native()
    except Missing as exc:
        raise RunRefused(exc.code, str(exc)) from exc
    if not hasattr(native, 'urans3'):
        raise RunRefused('native_core_outdated', "çekirdekte 'urans3' yok")
    return native


def main(argv=None):
    a = parser().parse_args(argv)
    if a.status:
        path = a.out / 'OZET.md'
        print(path.read_text(encoding='utf-8') if path.exists()
              else f'{a.out}: koşu yok')
        return EXIT_DONE if path.exists() else EXIT_REFUSED
    try:
        if not (a.hours and a.hours > 0 and math.isfinite(a.hours)):
            raise RunRefused('bad_hours', '--hours > 0 olmalı')
        native = load_core()
        a.out.mkdir(parents=True, exist_ok=True)
        with Lock(a.out) as lock, open(a.out / 'ilerleme.log', 'a',
                                       encoding='utf-8') as log:
            def tell(text):
                line = time.strftime('%F %T ') + text
                print(line, flush=True)
                log.write(line + '\n')
                log.flush()
            if hasattr(native, 'set_cfd_threads'):
                native.set_cfd_threads(a.threads or native.default_cfd_threads())
                tell(f'iş parçacığı {native.cfd_threads()}')
            mesh = sl.full_mesh(a.n_theta, first_cell=a.first_cell,
                                axial_cell=a.axial_cell or None)
            core = native.urans3.Urans3D(mesh, gamma=sl.GAMMA, R=sl.R_AIR,
                                         viscous=sl.AIR, **sl.SCHEME)
            setup = {'case': sl.CASE['name'], 'n_theta': a.n_theta, 'dt_s': a.dt,
                     'first_cell_m': a.first_cell,
                     'axial_cell_over_rt': a.axial_cell, 'seed': a.seed}
            run = Run(a.out, core, mesh, setup, hours=a.hours,
                      checkpoint_s=60.0 * a.checkpoint_min,
                      settle_steps=a.settle_steps, max_steps=a.max_steps, tell=tell)
            run.lock = lock
            try:
                done = run.execute(lambda: start_state(mesh, a.seed))
            except KeyboardInterrupt:
                # Son tamamlanmış adım çekirdektedir: ara kayıt oradan yazılır.
                run.reason, done = 'cancelled', False
                un.save_checkpoint(a.out / CHECKPOINT, core, mesh, run.recorder, setup)
                run.probes.save(run.steps())
                run.write()
            tell(f'BİTTİ: {run.phase}, {run.reason}, adım {run.steps()}, kayıt '
                 f'{run.recorded()}/{run.total}')
            return EXIT_DONE if done or run.reason in (
                'completed', 'time_budget', 'cancelled') else EXIT_FAILED
    except RunRefused as exc:
        print(f'RET {exc}', file=sys.stderr)
        return exc.exit_code
    except (sl.SideLoadError, un.UnsteadyError, ValueError) as exc:
        print(f'RET {exc}', file=sys.stderr)
        return EXIT_REFUSED

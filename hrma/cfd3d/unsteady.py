# -*- coding: utf-8 -*-
"""Zaman doğru 3B koşunun sürücüsü: başlatma, zamana bağlı sınır, kayıt, ara kayıt,
yeniden başlatma, gerçek ilerleme, iptal ve süre bütçesi.

Çekirdek dışarıdan verilir (``urans3.Urans3D`` nesnesi; ``native/cfd/src/bind_urans3d.cpp``):
bu modül derlenmiş eklentiyi içe aktarmaz.

ZAMAN IZGARASI: kayıtlar eşit aralıklı ``dt``'dedir (spektrum bunu ister). İç
yineleme yakınsamazsa adım kabul edilmez; aynı aralık 2, 4, … alt adımla geçilir ve
ızgaraya dönülür. BDF2 bir adımda en çok 1+√2 kat büyüyebildiğinden alt adımdan
çıkış da 2'şer katla olur. Alt adım sayısı raporlanır, saklanmaz.

ARA KAYIT zaman geçmişinin tamamını (Uⁿ, Uⁿ⁻¹, Uⁿ⁻², son iki Δt) ve kayıtları
taşır; sürdürülen koşu kesintisiz koşuyla BİT-AYNIDIR. Yazım: önce veri dosyaları,
en son ``durum.json`` (yerine koyma atomik); yarıda kesilen yazım eski kaydı bozmaz.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import time

import numpy as np

from .stats import MODES, WallMap, side_force_report, transient_end

__all__ = ['SCHEMA', 'UnsteadyError', 'HarmonicPressure', 'TabulatedPressure', 'Recorder',
           'save_checkpoint', 'load_checkpoint', 'run', 'ramp', 'cost_table']

SCHEMA = 'hrma-urans3d/1'
#: Bir aralığın en çok 2**MAX_SPLIT alt adıma bölünmesi.
MAX_SPLIT = 4


class UnsteadyError(ValueError):
    """Adlı ret: ``code`` makine okur, ileti insan okur."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


# ---------------------------------------------------------- zamana bağlı sınır


def _finite(**values):
    for key, v in values.items():
        if not (isinstance(v, (int, float, np.floating)) and math.isfinite(v)):
            raise UnsteadyError('bad_input', f'{key} = {v!r} sonlu sayı olmalı')


class HarmonicPressure:
    """``p(t) = mean·[1 + amplitude·sin(2π f t + phase)]`` [Pa, –, Hz, rad]."""

    def __init__(self, mean_pa, amplitude, frequency_hz, phase=0.0):
        _finite(mean_pa=mean_pa, amplitude=amplitude, frequency_hz=frequency_hz, phase=phase)
        if mean_pa <= 0 or not 0 <= amplitude < 1 or frequency_hz <= 0:
            raise UnsteadyError('bad_input', 'mean > 0, 0 ≤ amplitude < 1, frequency > 0 olmalı')
        self.mean, self.amplitude = float(mean_pa), float(amplitude)
        self.omega, self.phase = 2.0 * math.pi * frequency_hz, float(phase)

    def __call__(self, t):
        return self.mean * (1.0 + self.amplitude * math.sin(self.omega * t + self.phase))


class TabulatedPressure:
    """Ölçülmüş ya da hesaplanmış p(t) dizisi, doğrusal aradeğer; dışına taşma ret."""

    def __init__(self, time_s, pressure_pa):
        self.t, self.p = np.asarray(time_s, float), np.asarray(pressure_pa, float)
        if (self.t.ndim != 1 or self.t.shape != self.p.shape or len(self.t) < 2
                or not np.isfinite(self.t).all() or not np.isfinite(self.p).all()
                or not (np.diff(self.t) > 0).all() or not (self.p > 0).all()):
            raise UnsteadyError('bad_input', 'zaman kesin artan, basınç pozitif ve sonlu olmalı')

    def __call__(self, t):
        slack = 1e-9 * (self.t[-1] - self.t[0])          # biriken zamanın yuvarlaması
        if not self.t[0] - slack <= t <= self.t[-1] + slack:
            raise UnsteadyError('boundary_out_of_range',
                                f't = {t:g} s çizelgenin [{self.t[0]:g}, {self.t[-1]:g}] dışında')
        return float(np.interp(t, self.t, self.p))


# ---------------------------------------------------------------------- kayıt


class Recorder:
    """Her zaman adımında alınan örnekler (kabul edilen alandan, ekstrapolasyonsuz).

    ``wall``: duvar yamalarının sıraları; verilirse her adımda istasyon başına
    m = 0…4 kipleri ve basınç kuvveti, ayrıca duvar basıncının anlık ortalaması ve
    kare toplamı tutulur (bütün alan saklanmaz). ``wall=None``: yalnız yama toplamları."""

    ARRAYS = ('time', 'mass', 'force', 'inner', 'modes')

    def __init__(self, mesh, wall=None):
        self.names = [p['name'] for p in mesh['patches']]
        self.map = None if wall is None else WallMap(mesh, wall)
        self.data = {k: [] for k in self.ARRAYS}
        self.count = 0
        shape = (0, 0) if self.map is None else self.map.shape
        self.mean, self.square = np.zeros(shape), np.zeros(shape)

    def take(self, core, inner):
        """``inner``: iç yineleme, kalıntı çağrısı, GMRES, en küçük düşüş, saniye, alt adım,
        iç artık / kesme hatası."""
        f = core.patch_fluxes()
        self.data['time'].append(core.time)
        self.data['mass'].append([p['mass'] for p in f])
        self.data['force'].append([p['momentum'] for p in f])
        self.data['inner'].append(inner)
        if self.map is not None:
            p = self.map.gather([core.wall_pressure(q) for q in self.map.patches])
            self.data['modes'].append(self.map.modes(p))
            self.count += 1
            d = p - self.mean                         # Welford: taşma ve sadeleşme yok
            self.mean = self.mean + d / self.count
            self.square = self.square + d * (p - self.mean)

    def reset_statistics(self):
        """Geçiş atıldı: ortalama ve RMS birikimi sıfırlanır (zaman dizileri kalır)."""
        self.count = 0
        self.mean, self.square = np.zeros_like(self.mean), np.zeros_like(self.square)

    def arrays(self, first=0):
        out = {}
        for k, v in self.data.items():
            if k != 'modes' or self.map is not None:
                out[k] = np.asarray(v[first:])
        return out

    def extend(self, arrays):
        for k, v in arrays.items():
            self.data[k].extend(np.asarray(v))

    def summary(self, dt, *, scales=None, start=None, segments=12):
        """Kayıtların özeti; yetmeyen kayıtta büyüklük ``None`` + neden."""
        a = self.arrays()
        out = dict(samples=len(a['time']), patches=self.names)
        if self.map is None or len(a['time']) < 64:
            return dict(out, side_force=dict(status='not_evaluated',
                                             basis='no wall record or fewer than 64 samples'))
        side = self.map.side_force_from_mode(a['modes'][..., 1])
        s = transient_end(np.hypot(*side.T)) if start is None else start
        out['side_force'] = side_force_report(side, dt, scales=scales, start=s,
                                              segments=segments)
        out['wall_pressure'] = dict(
            x_m=self.map.x.tolist(), radius_m=self.map.radius.tolist(),
            mean_pa=self.mean.mean(axis=1).tolist(),
            rms_pa=np.sqrt(np.mean(self.square / max(self.count, 1), axis=1)).tolist(),
            samples=self.count)
        return out


# ------------------------------------------------------------------ ara kayıt


def _mesh_digest(mesh):
    h = hashlib.sha256()
    for b in mesh['blocks']:
        h.update(repr(b['nodes'].shape).encode())
        h.update(memoryview(np.ascontiguousarray(b['nodes'])).cast('B'))
    h.update(json.dumps([[p['name'], p['kind'], p['block'], p['face'], p['range']]
                         for p in mesh['patches']], default=int).encode())
    return h.hexdigest()


def _write(path, arrays):
    tmp = path.with_name(path.name + '.yazim')
    with open(tmp, 'wb') as f:
        np.savez(f, **arrays)
        f.flush()
        os.fsync(f.fileno())
    digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
    os.replace(tmp, path)
    return digest


def save_checkpoint(folder, core, mesh, recorder=None, setup=None):
    """Ara kaydı yazar; kayıtlar parça parça eklenir (önceki parçalara dokunulmaz)."""
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    head = folder / 'durum.json'
    old = json.loads(head.read_text(encoding='utf-8')) if head.exists() else None
    mesh_digest = _mesh_digest(mesh)
    if old is not None and old['mesh_sha256'] != mesh_digest:
        raise UnsteadyError('checkpoint_mismatch', f'{folder} başka bir ağın ara kaydı')
    state = core.state()
    n = int(state['steps'])
    arrays = {f'{k}_{b}': a for k in ('U', 'U_back', 'U_older') if state[k] is not None
              for b, a in enumerate(state[k])}
    name = f'durum_{n:09d}.npz'
    doc = dict(schema=SCHEMA, mesh_sha256=mesh_digest, vars=core.vars, steps=n,
               time=state['time'], dt_back=state['dt_back'], dt_older=state['dt_older'],
               blocks=len(mesh['blocks']), setup=setup, records=old['records'] if old else [],
               statistics=None)
    if recorder is not None:
        done = sum(r['samples'] for r in doc['records'])
        fresh = len(recorder.data['time']) - done
        if fresh < 0:
            raise UnsteadyError('checkpoint_mismatch', 'kayıtta saklanandan az örnek var')
        if fresh > 0:
            part = f'kayit_{len(doc["records"]) + 1:05d}.npz'
            doc['records'] = doc['records'] + [dict(
                file=part, samples=fresh, sha256=_write(folder / part, recorder.arrays(done)))]
        doc['statistics'] = dict(count=recorder.count)
        arrays.update(stat_mean=recorder.mean, stat_square=recorder.square)
    doc['state'] = dict(file=name, sha256=_write(folder / name, arrays))
    tmp = folder / 'durum.json.yazim'
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1, allow_nan=False),
                   encoding='utf-8')
    os.replace(tmp, head)
    if old is not None and old['state']['file'] != name:
        (folder / old['state']['file']).unlink(missing_ok=True)   # yalnız kendi eski alanı
    return head


def load_checkpoint(folder, core, mesh, recorder=None, setup=None):
    """Ara kaydı çekirdeğe (ve kayda) yükler; uymayan her şey adlı ret."""
    folder = pathlib.Path(folder)

    def read(entry):
        raw = (folder / entry['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise UnsteadyError('checkpoint_corrupt', f'{entry["file"]} özeti tutmuyor')
        with np.load(folder / entry['file'], allow_pickle=False) as z:
            return {k: z[k] for k in z.files}
    try:
        doc = json.loads((folder / 'durum.json').read_text(encoding='utf-8'))
        for key, want in (('schema', SCHEMA), ('mesh_sha256', _mesh_digest(mesh)),
                          ('vars', core.vars), ('setup', setup)):
            if doc[key] != want:
                raise UnsteadyError('checkpoint_mismatch', f'{key}: kayıtta {doc[key]!r}, '
                                                           f'koşuda {want!r}')
        z = read(doc['state'])
        records = [read(r) for r in doc['records']]
    except (OSError, KeyError, json.JSONDecodeError) as e:
        raise UnsteadyError('checkpoint_unreadable', f'{folder}: {e}') from e
    field = {k: ([np.ascontiguousarray(z[f'{k}_{b}']) for b in range(doc['blocks'])]
                 if f'{k}_0' in z else None) for k in ('U', 'U_back', 'U_older')}
    core.start(**field, time=doc['time'], steps=doc['steps'], dt_back=doc['dt_back'],
               dt_older=doc['dt_older'])
    if recorder is not None:
        if recorder.data['time'] or doc['statistics'] is None:
            raise UnsteadyError('checkpoint_mismatch', 'kayıt nesnesi boş ve ara kayıtlı olmalı')
        for r in records:
            recorder.extend(r)
        recorder.count = doc['statistics']['count']
        recorder.mean, recorder.square = z['stat_mean'], z['stat_square']
    return doc


# ----------------------------------------------------------------------- koşu


def _splits(dt, last):
    """Aralığın alt adım sayısı (2'nin kuvveti): ilk alt adım son adımın ≤ 2 katı."""
    n = 1
    while last > 0 and dt / n > 2.0 * last * (1 + 1e-12):
        n *= 2
    return n


def _inner_over_truncation(r):
    """İç artık / BDF2 kesme hatası tahmini, en kötü denklem (K2: iç hata < zaman
    hatası); geçmiş yetmiyorsa NaN. Yuvarlama tabanındaki denklem sayılmaz."""
    q = [n / t for i, (n, t) in enumerate(zip(r['norm_final'], r['truncation']))
         if t > 0 and i not in r['exempt']]
    return max(q) if q else math.nan


def run(core, mesh, *, dt, steps, boundary=None, options=None, recorder=None,
        checkpoint=None, checkpoint_every_s=600.0, setup=None, time_budget_s=None,
        cancel=None, progress=None, should_stop=None, poll_interval_s=0.25):
    """``steps`` aralık (her biri ``dt``) ilerletir; ``core.start`` çağrılmış olmalı.

    boundary: {yama sırası: p(t)}; her adımdan önce tⁿ⁺¹ değeri verilir (BDF2 kalıntıyı
        tⁿ⁺¹'de alır). Değer sayı (basınç) ya da ``set_patch`` anahtarlarının sözlüğü.
    progress(stage, done, total, detail): yalnız GERÇEKTEN biten aralıklar sayılır;
        ``detail`` kalan süreyi son aralıkların ölçülen hızından verir.
    cancel(): True dönerse iç yinelemenin ortasında bile durulur; durum son
        tamamlanmış adımdır. ``poll_interval_s``: iç yinelemede yoklama aralığı.
    Dönen: ``status`` (ok | not_converged | rejected), ``reason`` (completed | cancelled |
    time_budget | …), biten aralık, iç yineleme dağılımı ve süreler."""
    _finite(dt=dt)
    if dt <= 0 or steps < 1:
        raise UnsteadyError('bad_input', 'dt > 0 ve steps ≥ 1 olmalı')
    options = dict(options or {})
    begun = time.monotonic()
    saved = begun
    left = lambda: (0.0 if time_budget_s is None
                    else max(1e-9, time_budget_s - (time.monotonic() - begun)))
    alive = (lambda _p: not cancel()) if cancel is not None else None
    reports, split_steps = [], 0
    reason, last_error = 'completed', ''

    def one(h):
        # tⁿ⁺¹ çekirdeğin biriktirdiği zamandan: sürdürülen koşuda son basamağı da aynıdır.
        t_new = core.time + h
        for q, value in (boundary or {}).items():
            v = value(t_new)
            core.set_patch(q, **(v if isinstance(v, dict) else dict(p=v)))
        return core.step(h, options, progress=alive, progress_interval_s=poll_interval_s,
                         time_budget_s=left())

    def interval(last):
        """Bir aralık; başarısızsa daha çok alt adımla baştan: (raporlar, None) ya da
        (None, başarısız rapor)."""
        n = _splits(dt, last)
        limit = n * 2 ** MAX_SPLIT
        while True:
            start = core.state() if n > 1 else None    # yarıda kalırsa başına dönülür
            parts, r = [], None
            for _ in range(n):
                r = one(dt / n)
                if not r['converged']:
                    break
                parts.append(r)
            if len(parts) == n:
                return parts, None
            if parts:
                core.start(**start)
            if r['reason'] in ('cancelled', 'time_budget') or n >= limit:
                return None, r
            n *= 2

    last = core.state()['dt_back']
    for k in range(steps):
        if cancel is not None and cancel():
            reason = 'cancelled'
            break
        parts, failed = interval(last)
        if failed is not None:
            reason, last_error = failed['reason'], failed['last_rejection']
            break
        last = dt / len(parts)
        total = lambda key: sum(r[key] for r in parts)
        reports.append((total('iterations'), total('residual_calls'), total('gmres_iterations'),
                        min(r['drop_min'] for r in parts), total('seconds'), len(parts),
                        max(map(_inner_over_truncation, parts))))
        split_steps += len(parts) > 1
        if recorder is not None:
            recorder.take(core, reports[-1])
        now = time.monotonic()
        if progress is not None:
            recent = reports[-50:]
            progress('urans3d', k + 1, steps, dict(
                time_s=core.time, inner_iterations=reports[-1][0],
                remaining_s=(steps - k - 1) * sum(r[4] for r in recent) / len(recent)))
        if checkpoint is not None and now - saved >= checkpoint_every_s:
            save_checkpoint(checkpoint, core, mesh, recorder, setup)
            saved = now
        if should_stop is not None and should_stop(core):
            reason = 'stop_condition'
            break
    if checkpoint is not None:
        save_checkpoint(checkpoint, core, mesh, recorder, setup)
    done = len(reports)
    a = np.array(reports, float).reshape(done, 7)
    ok = reason in ('completed', 'stop_condition', 'cancelled', 'time_budget')
    inner = None
    if done:
        q = lambda c: [float(v) for v in np.percentile(a[:, c], (0, 50, 90, 100))]
        inner = dict(percentiles=[0, 50, 90, 100], iterations=q(0), residual_calls=q(1),
                     gmres_iterations=q(2), drop_decades_min=float(a[:, 3].min()),
                     mean_residual_calls=float(a[:, 1].mean()), split_intervals=int(split_steps),
                     over_truncation=(None if np.isnan(a[:, 6]).all() else
                                      [float(v) for v in np.nanpercentile(a[:, 6], (50, 90, 100))]))
    return dict(schema=SCHEMA, status='ok' if ok else 'not_converged', reason=reason,
                basis='BDF2 + dual time, all equations', intervals_done=done,
                intervals_requested=int(steps), dt_s=float(dt), time_s=core.time,
                seconds=time.monotonic() - begun, solver_seconds=float(a[:, 4].sum()),
                seconds_per_cell_step=(float(a[:, 4].sum() / done / core.cells)
                                       if done else None),
                inner=inner, last_rejection=last_error, warnings=[])


def ramp(core, mesh, *, dt_first, dt, hold=4, **kw):
    """Soğuk başlangıç: Δt ``dt_first``ten ``dt``'ye 2'şer katla çıkar, her basamakta
    ``hold`` aralık. Kayıt yapılmaz (geçiş istatistiğe girmez). Son ``run`` raporu."""
    _finite(dt_first=dt_first, dt=dt)
    if not 0 < dt_first <= dt or 'recorder' in kw:
        raise UnsteadyError('bad_input', '0 < dt_first ≤ dt olmalı; geçişte kayıt yok')
    n = math.ceil(math.log2(dt / dt_first) - 1e-9)
    for k in range(n, -1, -1):
        out = run(core, mesh, dt=dt / 2 ** k, steps=hold, **kw)
        if out['reason'] != 'completed':
            break
    return out


def cost_table(rows, seconds_per_cell_call):
    """Bütçe: satır başına ``cells``, ``duration_s``, ``dt_s``, ``calls_per_step`` →
    adım sayısı ve gün. Katsayı ÖLÇÜLMÜŞ olmalı; ölçülmemişse satır boş kalır."""
    out = []
    for r in rows:
        steps = math.ceil(r['duration_s'] / r['dt_s'] - 1e-9)
        known = seconds_per_cell_call and r.get('calls_per_step')
        s = (r['cells'] * steps * r['calls_per_step'] * seconds_per_cell_call) if known else None
        out.append(dict(r, steps=steps, seconds=s, days=None if s is None else s / 86400.0))
    return out

"""Isıl ikinci yol: CalculiX ``*HEAT TRANSFER, STEADY STATE`` ve ``*STATIC``
+ ``*TEMPERATURE`` (V35; OLCUT.md §T8–T9, §S7). Ürün yolu DEĞİLDİR.

Isıl girdi burada yazılır (``inp3d`` yalnız ``static`` yazar); ısıl gerilme
girdisi ``inp3d.render_inp`` metnine ``*EXPANSION`` ve sıcaklık kartları
eklenerek kurulur. Kart adları CalculiX 2.23 kılavuzundan (``*FILM``,
``*DFLUX``, ``*CONDUCTIVITY``, ``*EXPANSION, ZERO=``; sayfa doğrulanmadı);
birim ve işaret kıyasla ölçülür (T9: akı ve film ters işaretli olsaydı
sıcaklık düzeyi tutmazdı)."""

from __future__ import annotations

import dataclasses
import os

import numpy as np

from hrma.fea3d.ccx_run import CcxRunError, run_ccx
from hrma.fea3d.inp3d import INP_JOB_RE, InpError, _f, render_inp
from hrma.fea3d.model import (FilmLoad, HeatFluxLoad, Step, TemperatureBC)
from hrma.mesh.topology import TET10_TO_CCX

__all__ = ['render_thermal_inp', 'read_temperatures', 'run_thermal_ccx',
           'render_thermal_stress_inp', 'run_thermal_stress_ccx']


def _yaz(workdir, job, metin):
    if not INP_JOB_RE.match(job):
        raise InpError('iş adı geçersiz')
    with open(os.path.join(os.fspath(workdir), job + '.inp'), 'x',
              encoding='ascii', newline='\n') as f:
        f.write(metin)


def render_thermal_inp(model, step_name=None) -> str:
    """Kararlı ısıl adımın .inp metni (MPC'siz model)."""
    step = model.steps[0] if step_name is None else model.step(step_name)
    if step.kind != 'thermal' or model.mpcs or model.gaps:
        raise InpError('yalnız MPC\'siz ısıl adım')
    s = ['*NODE, NSET=NALL']
    s += [f'{i}, {_f(x)}, {_f(y)}, {_f(z)}'
          for i, (x, y, z) in enumerate(model.nodes, start=1)]
    s.append('*ELEMENT, TYPE=C3D10, ELSET=EALL')
    perm = list(TET10_TO_CCX)
    s += [f'{i}, ' + ', '.join(str(int(n) + 1) for n in row[perm])
          for i, row in enumerate(model.elements, start=1)]
    if len(set(model.sections.values())) != 1:
        raise InpError('tek malzemeli model bekleniyor')
    mat = model.materials[next(iter(model.sections.values()))]
    k = mat.conductivity
    satir = [f'{_f(k)}'] if isinstance(k, float) else \
        [f'{_f(v)}, {_f(t)}' for t, v in k]
    s += ['*MATERIAL, NAME=MAT_1', '*CONDUCTIVITY', *satir,
          '*SOLID SECTION, ELSET=EALL, MATERIAL=MAT_1']
    sic = [b for b in model.bcs if isinstance(b, TemperatureBC)]
    yuk = [model.load(ad) for ad in step.active_loads]
    T0 = np.mean([b.temperature for b in sic] +
                 [y.sink_temperature for y in yuk if isinstance(y, FilmLoad)])
    s += ['*INITIAL CONDITIONS, TYPE=TEMPERATURE', f'NALL, {_f(T0)}',
          '*STEP, INC=100', '*HEAT TRANSFER, STEADY STATE',
          # yakınsama ölçütleri kıyas bandının altında kalsın (varsayılan
          # 0,5e-2 / 1e-2 kıyası %0,1 mertebesinde bırakır)
          '*CONTROLS, PARAMETERS=FIELD', '1e-10, 1e-10, , , 1e-10, 1e-5, '
          '1e-3, 1e-8']
    if sic:
        s.append('*BOUNDARY')
        for b in sic:
            s += [f'{int(n) + 1}, 11, 11, {_f(b.temperature)}'
                  for n in model.groups[b.node_group].ids]
    for y in yuk:
        yuz = model.groups[y.face_group].ids
        if isinstance(y, HeatFluxLoad):
            s.append('*DFLUX')
            s += [f'{e + 1}, S{f + 1}, {_f(y.flux)}' for e, f in yuz]
        else:
            s.append('*FILM')
            s += [f'{e + 1}, F{f + 1}, {_f(y.sink_temperature)}, {_f(y.h)}'
                  for e, f in yuz]
    s += ['*NODE FILE', 'NT', '*NODE PRINT, NSET=NALL', 'NT', '*END STEP']
    return '\n'.join(s) + '\n'


def read_temperatures(yol, n_nodes):
    """``.dat`` "temperatures for set NALL" → (N,) [K]; son blok okunur."""
    T = np.full(n_nodes, np.nan)
    blok = False
    with open(yol, encoding='ascii', errors='strict') as f:
        for s in f:
            if 'temperatures for set' in s:
                blok = True
                T[:] = np.nan
                continue
            a = s.split()
            if blok and len(a) == 2 and a[0].isdigit():
                T[int(a[0]) - 1] = float(a[1])
    if np.isnan(T).any():
        raise CcxRunError('.dat sıcaklıkları eksik')
    return T


def run_thermal_ccx(model, workdir, job, step_name=None):
    _yaz(workdir, job, render_thermal_inp(model, step_name))
    bilgi = run_ccx(workdir, job)
    return read_temperatures(bilgi['dat'], model.n_nodes), bilgi


def render_thermal_stress_inp(model, T, reference) -> str:
    """``thermo_static`` (mekanik yüksüz) modelin ccx metni; T (N,) [K]."""
    mek = dataclasses.replace(
        model, temperature=None,
        steps=(Step('s', 'static', (), ('displacement', 'stress')),),
        bcs=tuple(b for b in model.bcs if not isinstance(b, TemperatureBC)))
    deck = render_inp(mek)
    ters = {v: k for k, v in deck.names['materials'].items()}
    out, satirlar, mat = [], deck.text.splitlines(), None
    i = 0
    while i < len(satirlar):
        s = satirlar[i]
        if s.startswith('*MATERIAL, NAME='):
            mat = model.materials[ters[s.split('=')[1]]]
        if s == '*STEP':
            out += ['*INITIAL CONDITIONS, TYPE=TEMPERATURE',
                    f'NALL, {_f(reference)}']
        out.append(s)
        if s == '*ELASTIC':
            i += 1
            out += [satirlar[i], f'*EXPANSION, ZERO={_f(reference)}',
                    _f(mat.alpha)]
        if s == '*STATIC':
            out.append('*TEMPERATURE')
            out += [f'{n}, {_f(t)}' for n, t in enumerate(T, start=1)]
        i += 1
    return '\n'.join(out) + '\n'


def run_thermal_stress_ccx(model, workdir, job, T, reference):
    """(U (N, 3), S_ip (E, 4, 6), koşu bilgisi)."""
    from hrma.fea3d.ccx_run import read_dat
    _yaz(workdir, job, render_thermal_stress_inp(model, T, reference))
    bilgi = run_ccx(workdir, job)
    U, S = read_dat(bilgi['dat'], model.n_nodes, model.n_elems)
    return U, S, bilgi

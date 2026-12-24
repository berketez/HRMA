# -*- coding: utf-8 -*-
"""3B jet vakaları (olcut_plume3d.json) ve ortak koşu yardımcıları."""

from __future__ import annotations

import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).resolve().parents[1])]

import numpy as np  # noqa: E402

from hrma.cfd3d import plume3d as pl  # noqa: E402

CRITERIA = json.loads((ROOT / 'data/cfd3d_referans/plume/olcut_plume3d.json')
                      .read_text(encoding='utf-8'))
GAMMA, R_AIR, PA, TA = 1.4, 287.0, 101325.0, 293.0   # soğuk hava (mb_plume_run)
DE = 0.04                                            # sonuç D_e ile boyutsuz
UNIT = DE / np.sqrt(GAMMA * R_AIR * TA)              # t* birimi: D_e / a_a
#: Koşu ayarları: jet boyu [D_e], ortalama penceresi [t*].
SETUP = {
    'ns_m10_b100': dict(length=5.0, average=(20.0, 40.0)),
    # Süre için kısaltıldı (koşulardan önce); 2B ve 3B hep aynı pencerede.
    'ns_m15_b134': dict(length=5.0, average=(15.0, 30.0)),
    'ns_m20_b110': dict(length=4.5, average=(15.0, 30.0)),
    # Love'da 8–16 penceresi denendi ve GEÇERSİZ sayıldı: Mach diski daha
    # oturmamıştı (2B, 10 hücre: 4–8 → 3,14; 8–12 → 3,21; 12–16 → 2,36;
    # 20–40 → 3,07 D_e). O koşunun sayıları OLCUM.md'de duruyor.
    'love_m10_p10': dict(length=5.0, average=(20.0, 40.0)),
    'love_m20_p4': dict(length=5.0, average=(20.0, 40.0)),
}
FAR = 5.0
#: Teşhis vakası (ölçüt DIŞI, ölçümden sonra eklendi): ns_m10_b100'ün çıkışında
#: düzgün sonik akış. Norum–Seiner nozulu Hopkins–Hill yöntemiyle sonik yüzey
#: düzgün olsun diye tasarlanmış (TM-84521 s. 3); bizim kısa yakınsak nozulda
#: eksen çıkışta henüz ses altıdır. M = 1,01: giriş ses üstü olmalı.
SONIC_MACH = 1.01
SETUP['ns_m10_b100_duzgun'] = dict(length=5.0, average=(20.0, 40.0))
CRITERIA['vakalar']['ns_m10_b100_duzgun'] = dict(
    CRITERIA['vakalar']['ns_m10_b100'], M_cikis=SONIC_MACH,
    pe_pa=3.247 / pl.pressure_ratio(SONIC_MACH, GAMMA))


def flow(case):
    """(p0 [Pa] | None, T0, çıkış durumu (M, p, T) | None)."""
    c = CRITERIA['vakalar'][case]
    m, pe, T0 = c['M_cikis'], c['pe_pa'] * PA, c.get('T0_K', TA)
    if m == 1.0:
        return pe * pl.pressure_ratio(1.0, GAMMA), T0, None
    return None, T0, (m, pe, T0 / (1.0 + 0.5 * (GAMMA - 1.0) * m * m))


def build(case, n_core, sector=6):
    s = SETUP[case]
    p0, T0, exit_state = flow(case)
    kw = dict(sector=sector, n_core=n_core, jet_length=s['length'],
              far_radius=FAR)
    if exit_state is None:
        mesh = pl.jet_sector_mesh(pl.sonic_contour(0.5 * DE), **kw)
        m = 0.5
        t = T0 / (1.0 + 0.5 * (GAMMA - 1.0) * m * m)
        p = p0 * (t / T0) ** (GAMMA / (GAMMA - 1.0))
        state = (p / (R_AIR * t), m * np.sqrt(GAMMA * R_AIR * t), 0.0, p)
    else:
        mesh = pl.jet_sector_mesh(exit_radius=0.5 * DE, **kw)
        m, p, t = exit_state
        state = (p / (R_AIR * t), m * np.sqrt(GAMMA * R_AIR * t), 0.0, p)
    pl.set_conditions(mesh, gamma=GAMMA, R=R_AIR, p_ambient=PA, T_ambient=TA,
                      p0=p0, T0=T0, exit_state=exit_state)
    U = pl.initial_state(mesh, gamma=GAMMA, R=R_AIR, p_ambient=PA,
                         T_ambient=TA, inside=lambda x, r: state)
    return mesh, U


def dump(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf-8')
    os.replace(tmp, path)

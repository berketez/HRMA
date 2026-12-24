# -*- coding: utf-8 -*-
"""COKBLOK · uçtan uca: üç blokta sonik jetin Mach diski (PLUM_KABUL.md K1).

Lüle içi + jet + ortam birlikte, zaman doğru ilerler (Python HLLC/MUSCL akısı,
yerel ızgara/hayalet/sınır koşulları). Ölçüt koddan değil deneyden gelir:
Love ve ark., NASA TR R-6 (1959), Şekil 8a (s. 82): M_e = 1, p_e/p_a = 10'da
Mach diski çıkıştan 2,9 D_e uzakta (şekil okuması ±0,1); tolerans ±%10
(PLUM_KABUL.md, koşumdan önce kilitli). Kaba ağ: yarıçapta 8 hücre.

Yalnız ref: yerel çekirdek debug'da öteki test_mb_* dosyalarında sınanıyor.
"""

from __future__ import annotations

import json
import subprocess

from tests.cfd_native import (CALISMA_ZAMAN_ASIMI, KOK, METIN, NATIVE,
                              calistir_ortami, derle)

LOVE_X_M = 2.9
TOLERANCE = 0.10


def _run_until(info, state, t_star, chunks=5):
    """Kaldığı yerden süren parçalar: yüklü makinede de t_star'a ulaşsın."""
    for _ in range(chunks):
        r = subprocess.run(
            [info['python'], str(NATIVE / 'tools' / 'mb_plume_run.py'), 'K1',
             '--cells', '8', '--until', str(t_star), '--average-from',
             str(t_star), '--seconds', '60', '--state', str(state)],
            capture_output=True, env=calistir_ortami(info), cwd=str(KOK),
            timeout=CALISMA_ZAMAN_ASIMI, **METIN)
        assert r.returncode == 0, r.stderr[-3000:]
        d = json.loads(r.stdout.strip().splitlines()[-1])
        if d['t_star'] >= t_star:
            return d
    raise AssertionError(f"{chunks} parçada t* = {d['t_star']:.1f} < {t_star}: "
                         'makine çok yavaş, fizik hükmü yok')


def test_mach_diski_love_1959_sekil_8a(tmp_path):
    d = _run_until(derle('ref'), tmp_path / 'k1.npz', 30.0)
    x_m = d['instant']['x_mach_disk']
    assert x_m is not None, d
    assert abs(x_m / LOVE_X_M - 1.0) <= TOLERANCE, x_m
    # Lüle boğulmuş ve oturmuş: giren kütle = çıkış yüzünden geçen kütle.
    assert abs(d['mass_exit'] / d['mass_in'] - 1.0) <= 1e-3, d
    assert d['flux_defect'] == [0.0] * 4
    assert d['p_min_over_pa'] > 0.0

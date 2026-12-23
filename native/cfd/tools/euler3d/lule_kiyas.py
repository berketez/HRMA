# -*- coding: utf-8 -*-
"""HRMA sıvı örneğinin nozulu: 3B Euler çekirdeği ⟷ mevcut 2B çözücü (L1, L2, H1).

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/euler3d/lule_kiyas.py \
        dilim 60 12 6 7.5               (ni, nj, nk, hücre başına derece)
    … lule_kiyas.py oh 60 12 6 [bütçe s] (ni, çekirdek nc, kabuk nr; 4·nc dilim)

Girdi ``sivi_vaka`` (jet_sivi.py'nin lülesiyle aynı kontur ve gaz). 3B çözüm 2B
alanından DEĞİL, 1B izantropik tahminden başlar. Çıktı: tek satır JSON.
Ölçü tanımları: ``tests/cfd_native/test_e3_cozucu.py`` (lule_olculeri, oh_kos).
"""

from __future__ import annotations

import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))

from tests.cfd_native import test_e3_cozucu as t  # noqa: E402

TOL = 1e-8

if __name__ == '__main__':
    tur, sayi = sys.argv[1], [float(q) for q in sys.argv[2:]]
    ag = [int(q) for q in sayi[:3]]
    if tur == 'dilim':
        s = t.dilim_kos(*ag, sayi[3], tol=TOL)[0]
    elif tur == 'oh':
        s = t.oh_kos(*ag, tol=TOL, butce_s=sayi[3] if len(sayi) > 3 else 0.0)
    else:
        raise SystemExit("tür 'dilim' ya da 'oh' olmalı")
    s.update(ag=sys.argv[1:], yuk=(os.getloadavg()[0] if hasattr(os, 'getloadavg') else None))
    print(json.dumps(s, ensure_ascii=False))

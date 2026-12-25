# -*- coding: utf-8 -*-
"""Jetin kendi karışım tabakası: δ_ω(z), M_c (jet.py ve ciz.py'nin tek kaynağı)."""

from __future__ import annotations

import numpy as np


def shear_layer(d, r_min=0.25, r_max=1.5):
    """d: jet.py alanları (m1, m2, Z1, R1, R2, de, gamma). Dönen (n, 4):
    z/D_e, δ_ω/D_e, M_c, tepe eğimin r/D_e'si.

    δ_ω = ΔU/|∂u_z/∂r|_max. Tepe eğim [r_min, r_max]·D_e içinde aranır; U1 onun
    iç yanındaki en büyük, U2 dış yanındaki (r ≤ r_max D_e) en küçük u_z'dir.
    """
    de = float(d['de'])
    mid = lambda n: 0.5 * (n[1:] + n[:-1])  # noqa: E731
    r = np.concatenate([mid(d['R1'][0]), mid(d['R2'][-1])]) / de
    shift = d['m2'].shape[0] - d['m1'].shape[0]
    f = np.concatenate([d['m1'], d['m2'][shift:]], 1)
    keep = r <= r_max
    r, f = r[keep], f[:, keep]
    z = (mid(d['Z1'][:, 0]) - d['Z1'][0, 0]) / de
    uz, a = f[..., 1], np.sqrt(float(d['gamma']) * f[..., 5])
    slope = np.abs(np.diff(uz, axis=1) / np.diff(r)[None, :])
    slope[:, mid(r) < r_min] = 0.0
    out = []
    for i, j in enumerate(slope.argmax(1)):
        q1 = int(uz[i, :j + 1].argmax())
        q2 = j + 1 + int(uz[i, j + 1:].argmin())
        du = uz[i, q1] - uz[i, q2]
        out.append((z[i], du / slope[i, j], du / (a[i, q1] + a[i, q2]), mid(r)[j]))
    return np.array(out)

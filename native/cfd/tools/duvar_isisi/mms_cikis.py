# -*- coding: utf-8 -*-
"""Pb'li üretilmiş çözüm, basıncı akıya doğrudan yazan çıkışla (KABUL.md Ç5; C1'in M3/M4 alanı).

    python native/cfd/tools/duvar_isisi/mms_cikis.py duz_pb genel_pb

Düzenek `dogrulama/mms2b.py`'nindir; yalnız çözücü `outlet_flux='pressure'` ile kurulur.
"""
import functools
import json
import sys

import back as B
import mms2b as Q


def main():
    mod = B.O.native('fast')
    asil = mod.solver.AxisymSolver
    mod.solver.AxisymSolver = functools.partial(asil, outlet_flux='pressure', outlet_ambient_T0=Q.T0)
    out = {}
    for uc in sys.argv[1:] or ['duz_pb', 'genel_pb']:
        s = Q.kos(True, uc, [(12, 6), (24, 12), (48, 24), (96, 48)], mu_ref=1.0, sinir=2)
        out[uc] = dict(mertebe=s['mertebe'], aglar=[dict(ni=a['ni'], nj=a['nj'], hata=a['hata']) for a in s['aglar']])
        Q.goster(s)
        B.yaz('mms_cikis.json', out)
    print(json.dumps({u: o['mertebe'][-1] if isinstance(o['mertebe'], list) else o['mertebe'] for u, o in out.items()},
                     default=float)[:3000])


if __name__ == '__main__':
    main()

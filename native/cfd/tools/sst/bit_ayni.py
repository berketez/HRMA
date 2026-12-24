# -*- coding: utf-8 -*-
"""Euler, laminer ve SA yollarının taban çekirdeğiyle bit-aynılığı (KABUL.md T9).

    python native/cfd/tools/sst/bit_ayni.py <taban site> <yeni site> --out kanit.json

Aynı girdilerle iki yapı ayrı alt süreçte koşar; her çıktı dizisinin baytları
karşılaştırılır. Tek bloklu çözücü (Euler, laminer, SA; iki sınır mertebesi, iki
sınırlayıcı, SA'nın iki şeması, kararlı çözümler) ve çok bloklu jet (Euler,
laminer, SA, SA-comp; hız, durum ve ortalama alanları).
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

KOK = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 4))


def diziler():
    import numpy as np

    import hrma_cfd_native as mod
    sys.path.insert(0, os.path.join(KOK, 'native', 'cfd', 'tools', 'jet_viskoz'))
    from tests.cfd_native.test_ortuk_ortak import baslangic, karisik_durum, sivi_vaka
    from tests.cfd_native.test_surucu_tekblok import _tasinim, _viskoz_ayar
    out = {}

    def ekle(ad, x):
        if isinstance(x, dict):
            for q, v in x.items():
                if q not in ('runtime_s', 'reason', 'converged', 'last_rejection', 'steps', 'cycles'):
                    ekle(f'{ad}.{q}', v)
        elif isinstance(x, (list, tuple)):
            for q, v in enumerate(x):
                ekle(f'{ad}[{q}]', v)
        else:
            out[ad] = hashlib.sha256(np.ascontiguousarray(x, dtype=float).tobytes()).hexdigest()
    S = mod.solver.AxisymSolver
    for ni, nj in ((24, 8), (40, 12)):
        g, k = sivi_vaka(ni, nj)
        tr = _tasinim(k)
        U = np.ascontiguousarray(karisik_durum(g, k))
        for bo in (1, 2):
            for lim in ('minmod', 'mc'):
                ekle(f'euler/{ni}/{bo}/{lim}', S(g, **k, boundary_order=bo, limiter=lim).residual(U))
            ekle(f'laminer/{ni}/{bo}', S(g, **k, boundary_order=bo,
                                         viscous=_viskoz_ayar(tr)).residual(U))
            for sema in ('upwind1', 'muscl2'):
                s = S(g, **k, boundary_order=bo, viscous=_viskoz_ayar(tr, 'sa_neg', sa_scheme=sema))
                nu = np.ascontiguousarray(1e-3 * np.random.default_rng(4).uniform(size=U.shape[:2]))
                ekle(f'sa/{ni}/{bo}/{sema}', s.residual(U, nu))
                ekle(f'sa_kal/{ni}/{bo}/{sema}', s.sa_residual(U, nu))
    g, k = sivi_vaka(30, 8)
    tr = _tasinim(k)
    U0 = np.ascontiguousarray(baslangic(g, k))
    ekle('coz/euler', S(g, **k).solve(U0))
    ekle('coz/laminer', S(g, **k, viscous=_viskoz_ayar(tr)).solve(U0))
    ekle('coz/sa', S(g, **k, viscous=_viskoz_ayar(tr, 'sa_neg')).solve(
        U0, options=dict(max_residual_calls=100000), coupled=dict(sa_cfl=5.0, max_cycles=400)))
    import tabaka as t
    r = np.linspace(0.0, 1.0, 17)
    Z, R = t.pipe_nodes(1.0, 1.0, 10, r)
    dom = t.mb.nozzle_plume(Z, R, jet_length=2.0, far_radius=2.0, lip_thickness=0.0, ni_jet=20,
                            nj_ambient=16)
    rho = t.P / (t.RGAS * t.T)
    d = [np.full((dom.grid(b)['ni'], dom.grid(b)['nj']), 1.0) for b in range(3)]
    amb = t.mb.Ambient(t.P, t.T, t.RGAS, coflow=150.0)
    ic = dict(state=(rho, 500.0, 0.0, 1.2 * t.P))
    baslat = [t.prim_block(dom, b, rho, 500.0 if b < 2 else 150.0, t.P) for b in range(3)]
    j = mod.solver.JetSolver(dom, gamma=t.GAMMA, ambient=amb, inlet=ic, outlet_backflow='far_field')
    j.set_state(baslat)
    ekle('jet/euler', j.advance(t_end=1.0, max_steps=30, cfl=0.6))
    ekle('jet/euler_U', j.state())
    for ad, ek in (('laminer', {}), ('sa', dict(wall_distance=d)),
                   ('sa_comp', dict(wall_distance=d, compressibility_c5=3.5))):
        s = t.vj.ViscousJetSolver(dom, ambient=amb, inlet=ic, transport=t.transport(5e-3), R=t.RGAS,
                                  turbulence='laminar' if ad == 'laminer' else 'sa',
                                  outlet_backflow='far_field', **ek)
        s.set_state(baslat)
        ekle(f'jet/{ad}_hiz', s.viscous_rate())
        ekle(f'jet/{ad}', s.advance(t_end=1.0, max_steps=40, cfl=0.6, average_from=0.0))
        ekle(f'jet/{ad}_U', s.state())
        ekle(f'jet/{ad}_ort', s.mean_sum())
        if ad != 'laminer':
            ekle(f'jet/{ad}_nu', s.nu_tilde())
    return out


def kos(site):
    ortam = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.abspath(site), KOK]))
    s = subprocess.run([sys.executable, os.path.abspath(__file__), '--cocuk'], env=ortam, cwd=KOK,
                       capture_output=True, text=True, timeout=280)
    if s.returncode:
        raise SystemExit(s.stderr[-3000:])
    return json.loads(s.stdout.splitlines()[-1])


def main():
    if '--cocuk' in sys.argv:
        print(json.dumps(diziler()))
        return
    ap = argparse.ArgumentParser()
    ap.add_argument('taban')
    ap.add_argument('yeni')
    ap.add_argument('--out')
    a = ap.parse_args()
    x, y = kos(a.taban), kos(a.yeni)
    fark = sorted(q for q in set(x) | set(y) if x.get(q) != y.get(q))
    doc = dict(dizi=len(x), farkli=len(fark), farkli_adlar=fark, taban=a.taban, yeni=a.yeni)
    print(json.dumps(doc, ensure_ascii=False))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(dict(doc, sha256=y), f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()

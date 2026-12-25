# -*- coding: utf-8 -*-
"""3B ağ üretecinin ölçümleri: kalite, hacim yakınsaması, hız ve bellek.

    python native/cfd/tools/ag3b/olc.py kalite|hacim|hiz [--json cikti.json]

``hiz`` her boyu ayrı süreçte koşar (tepe bellek süreç başınadır).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import resource
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from hrma.cfd3d import mesh3d as m3  # noqa: E402
from hrma.cfd3d import nozzle_mesh as nm  # noqa: E402
from hrma.cfd3d import plume_mesh as pm  # noqa: E402
from hrma.cfd3d import port_mesh as po  # noqa: E402
from hrma.cfd3d import quality as q  # noqa: E402
from tests.cfd3d.ortak import (KONTUR, euler_flux_tensor, freestream,  # noqa: E402
                               polyhedral_volume, revolved_volume)
from tests.cfd3d.test_jet_ve_port_agi import BOY, DAIRE, DUDAK, VAGON  # noqa: E402

#: hız ölçümü: ad → (n_core, eksen hücresi); sıvı nozul, eşit eksen aralığı
HIZ = {'1M': (48, 153), '5M': (80, 318), '10M': (96, 465)}


def vakalar():
    c = KONTUR
    for k in ('hybrid', 'solid', 'liquid'):
        yield f'nozul {k}', lambda k=k: nm.nozzle_mesh(c[k], n_core=24, check=False)
        yield (f'nozul {k} ilk hücre 20 µm',
               lambda k=k: nm.nozzle_mesh(c[k], n_core=24, first_cell=2e-5,
                                          check=False))
    for N in (3, 4, 6):
        yield (f'sektör 2π/{N} liquid',
               lambda N=N: nm.nozzle_mesh(c['liquid'], n_core=24, sector=N,
                                          check=False))
    for k in ('hybrid', 'solid', 'liquid'):
        yield f'tek jet {k}', lambda k=k: pm.plume_mesh(
            c[k], lip_thickness=DUDAK[k], check=False)
    t = dict(lip_thickness=DUDAK['liquid'], check=False)
    for far in (10.0, 20.0):
        yield (f'tek jet, uzak sınır {far:.0f} D_e',
               lambda far=far: pm.plume_mesh(c['liquid'], far_radius=far, **t))
        for N in (3, 5):
            yield (f'demet {N} dilim, uzak {far:.0f} D_e',
                   lambda N=N, far=far: pm.cluster_mesh(
                       c['liquid'], N, far_radius=far, periodic=True, **t))
    for N in (2, 3, 4, 5, 6, 7, 8):
        yield (f'demet {N} dilim', lambda N=N: pm.cluster_mesh(
            c['liquid'], N, periodic=True, **t))
    yield 'demet 5 tam çevre', lambda: pm.cluster_mesh(c['liquid'], 5, **t)
    for N, lip in ((3, 0.0115), (3, 0.006), (3, 0.004), (4, 0.0115), (5, 0.0115),
                   (6, 0.0115)):
        yield (f'demet {N} dilim, 1,3 D_e, dudak {lip * 1e3:g} mm',
               lambda N=N, lip=lip: pm.cluster_mesh(
                   c['liquid'], N, spacing=1.3, periodic=True, check=False,
                   lip_thickness=lip))
    yield ('demet 5 dilim, ilk hücre 20 µm', lambda: pm.cluster_mesh(
        c['liquid'], 5, periodic=True, first_cell=2e-5, jet_length=2.0, **t))
    yield '4 dairesel port', lambda: po.port_mesh(c['hybrid4'], DAIRE, check=False,
                                                  **BOY)
    son = dict(DAIRE, port_radius=0.5 * (DAIRE['port_radius'] + 0.030482955699893605))
    yield ('4 dairesel port, yanma ortası',
           lambda: po.port_mesh(c['hybrid4'], son, check=False, **BOY))
    yield 'vagon tekeri 6', lambda: po.port_mesh(c['hybrid4'], VAGON, n_core=16,
                                                 check=False, **BOY)


def kalite(suzgec=None):
    out = []
    F = euler_flux_tensor(2.0, (1, .35, -.2))
    for ad, f in vakalar():
        if suzgec and suzgec not in ad:
            continue
        M = f()
        v = m3.validate(M)
        rap = q.report(M)
        t = rap['total']
        h = np.array(rap['angle_histogram'], float)
        bant = [100 * float(h[a:b].sum() / h.sum())
                for a, b in ((0, 45), (45, 60), (60, 75), (75, 90))]
        try:
            lim = (None if ad.startswith(('nozul', 'sektör', 'tek jet'))
                   else pm.CLUSTER_LIMITS)
            q.gate(M, clustered='µm' in ad, limits=lim)
            kapi = 'geçti'
        except m3.MeshError as e:
            kapi = e.code
        fs = freestream(M, F)
        r = dict(ad=ad, kapi=kapi, aci_bandi_yuzde=bant, bloklar=v['blocks'], arayuz=v['interfaces'],
                 hucre=v['cells'], fark_L=v['interface_gap_over_L'],
                 kapanis=v['closure_max'], serbest=fs[0],
                 # periyodik yüz yama değildir: sektörde sınır toplamı tanımsız
                 serbest_sinir=None if 'sektör' in ad or 'dilim' in ad
                 else fs[1], **t)
        out.append(r)
        print(f"{ad:36s} {kapi:14s} {v['blocks']:4d} {v['interfaces']:4d} {v['cells']:9d} "
              f"açı {t['min_angle_deg']:5.1f} (%1 {t['angle_p1_deg']:.0f}, orta "
              f"{t['angle_median_deg']:.0f}) en-boy {t['aspect_max']:6.1f} (orta "
              f"{t['aspect_median']:.1f}) dönme {t['turn_cross_deg']:.1f} büyüme i {t['growth_i']:.3f} j "
              f"{t['growth_j']:.3f} k {t['growth_k']:.3f} ara "
              f"{t['growth_interface']:.3f} fark/L {v['interface_gap_over_L']:.1e} "
              f"ΣS {v['closure_max']:.1e} serbest {fs[0]:.1e}/{r['serbest_sinir']}",
              flush=True)
    return out


def hacim():
    out = {}
    for ad in ('silindir', 'koni', 'hybrid', 'solid', 'liquid'):
        err, poly = [], []
        for n in (8, 16, 32, 64):
            if ad in KONTUR:
                c = KONTUR[ad]
                x, r, _ = nm.axial_stations(c, growth=nm.GROWTH_AXIAL ** (8 / n),
                                            **nm.resolve_sizes(c, n))
                exact = revolved_volume(c)
            else:
                x = np.linspace(0, .3, n + 1)
                r = .05 - (0.0 if ad == 'silindir' else .1) * x
                exact = math.pi * .1 * (r[0] ** 2 + r[0] * r[-1] + r[-1] ** 2)
            V = m3.mesh_volume(nm.duct_mesh(x, r, n_core=n))
            err.append(V / exact - 1)
            poly.append(abs(V / polyhedral_volume(x, r, 4 * n) - 1))
        e = np.abs(err)
        out[ad] = dict(hata=err, mertebe=np.log2(e[:-1] / e[1:]).tolist(),
                       cokgen_farki=max(poly))
        print(ad, ['%.3e' % v for v in err], 'mertebe',
              np.round(out[ad]['mertebe'], 3), 'çokgen farkı %.1e' % max(poly))
    return out


def tek_hiz(ad):
    n, ni = HIZ[ad]
    c = KONTUR['liquid']
    h = dict.fromkeys(('h_inlet', 'h_throat', 'h_exit', 'h_max'),
                      float(c[-1, 0] - c[0, 0]) / ni)
    t0 = time.perf_counter()
    M = nm.nozzle_mesh(c, n_core=n, check=False, **h)
    t1 = time.perf_counter()
    r1 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    m3.validate(M)
    t2 = time.perf_counter()
    q.report(M)
    t3 = time.perf_counter()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    unit = 1.0 if sys.platform == 'darwin' else 1024.0     # macOS bayt verir
    print(json.dumps(dict(
        ad=ad, hucre=m3.cell_count(M), uretim_s=t1 - t0, denetim_s=t2 - t1,
        kalite_s=t3 - t2, tepe_uretim_GB=r1 * unit / 1e9,
        tepe_GB=peak * unit / 1e9, yuk=(os.getloadavg()[0] if hasattr(os, 'getloadavg') else None),
        dugum_GB=sum(b['nodes'].nbytes for b in M['blocks']) / 1e9)))


def hiz():
    out = []
    for ad in HIZ:
        s = subprocess.run([sys.executable, __file__, 'tek', '--ad', ad],
                           capture_output=True, text=True, check=True, timeout=300)
        out.append(json.loads(s.stdout.strip().splitlines()[-1]))
        print({k: round(v, 3) if isinstance(v, float) else v
               for k, v in out[-1].items()}, flush=True)
    return out


def tablo(d):
    """kalite/hacim/hiz JSON'larından OLCUM.md tabloları (elle sayı yazılmaz)."""
    def f(v, n=3):
        return f'{v:.{n}f}'.replace('.', ',')

    def e(v):
        return f'{v:.1e}'.replace('.', ',') if v else '0'
    print('| Ağ | Kapı | Blok / arayüz | Hücre | En küçük / en büyük açı [°] | '
          'Açı dağılımı %: <45 · 45–60 · 60–75 · 75–90 | En-boy, en büyük / orta | '
          'Büyüme i · j · k · arayüz | Enine dönme [°] |')
    print('|---|---|---|---|---|---|---|---|---|')
    K = json.loads((d / 'kalite.json').read_text(encoding='utf-8'))
    for r in K:
        kapi = 'geçti' if r['kapi'] == 'geçti' else f"**{r['kapi']}**"
        print(f"| {r['ad']} | {kapi} | {r['bloklar']} / {r['arayuz']} | "
              f"{r['hucre']} | {f(r['min_angle_deg'], 1)} / "
              f"{f(r['max_angle_deg'], 1)} | "
              + ' · '.join(f(b, 1) for b in r['aci_bandi_yuzde'])
              + f" | {f(r['aspect_max'], 2)} / {f(r['aspect_median'], 1)} | "
              + ' · '.join(f(r[k]) for k in ('growth_i', 'growth_j', 'growth_k',
                                             'growth_interface'))
              + f" | {f(r['turn_cross_deg'], 1)} |")
    print()
    print('Bütün satırlarda en büyük: arayüz farkı '
          f"{e(max(r['fark_L'] for r in K))}·L, kapanış "
          f"{e(max(r['kapanis'] for r in K))}·S_ref, serbest akım (M = 2, eğik) "
          f"{e(max(r['serbest'] for r in K))}, sınır akısı toplamı "
          f"{e(max(r['serbest_sinir'] or 0 for r in K))}.")
    print()
    print('| Cisim | Göreli hacim hatası, n_core 8 / 16 / 32 / 64 | Mertebe | '
          'Kapalı biçim (çokgen) farkı |')
    print('|---|---|---|---|')
    for k, r in json.loads((d / 'hacim.json').read_text(encoding='utf-8')).items():
        print(f"| {k} | {' / '.join(e(v) for v in r['hata'])} | "
              f"{' / '.join(f(v, 2) for v in r['mertebe'])} | {e(r['cokgen_farki'])} |")
    print()
    print('| Hücre | Üretim [s] | Denetim [s] | Kalite raporu [s] | Tepe bellek '
          '[GB] | Düğüm dizisi [GB] | Makine yükü |')
    print('|---|---|---|---|---|---|---|')
    for r in json.loads((d / 'hiz.json').read_text(encoding='utf-8')):
        print(f"| {r['hucre']} | {f(r['uretim_s'], 2)} | {f(r['denetim_s'], 2)} | "
              f"{f(r['kalite_s'], 2)} | {f(r['tepe_GB'], 2)} | "
              f"{f(r['dugum_GB'], 2)} | {f(r['yuk'], 0)} |")


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('is_', choices=['kalite', 'hacim', 'hiz', 'tek', 'tablo'])
    a.add_argument('--ad', help='hız vakası ya da kalite vaka süzgeci')
    a.add_argument('--json')
    o = a.parse_args()
    if o.is_ == 'tablo':
        tablo(pathlib.Path(o.json))
    elif o.is_ == 'tek':
        tek_hiz(o.ad)
    else:
        r = (kalite(o.ad) if o.is_ == 'kalite'
             else {'hacim': hacim, 'hiz': hiz}[o.is_]())
        if o.json:
            pathlib.Path(o.json).write_text(json.dumps(r, ensure_ascii=False,
                                                       indent=1), encoding='utf-8')

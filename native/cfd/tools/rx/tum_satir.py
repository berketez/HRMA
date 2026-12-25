"""TUM tek eleman, radyal satır örtük adımla SIFIRDAN: türbülans modeli seçilerek.

Ağ, sınırlar ve ölçüm işlevleri A19'un betiğindendir (``../yanma/tum_tek_eleman.py``);
değişen yalnız ilerletme ve türbülans modelidir. Çıktı adları ``tum_hukum.py``'nin
beklediği biçimdedir; hüküm KİLİTLİ ölçütle (``data/cfd_reaktif/olcut_reaktif.json``) verilir.

    python tum_satir.py ÇIKTI_DİZİNİ [--turb sa|mixing_length] [--ag 72x48] [--pr 0.9] [--sure 100]
"""

import argparse
import json
import pathlib
import sys
import time

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'yanma'))
import tum_tek_eleman as tt  # noqa: E402

DILIM = 40


def main():
    p = argparse.ArgumentParser()
    p.add_argument('cikti')
    p.add_argument('--turb', default='sa', choices=('sa', 'mixing_length'))
    p.add_argument('--ag', default='72x48')
    p.add_argument('--pr', type=float, default=0.9)
    p.add_argument('--sure', type=float, default=100.0)
    p.add_argument('--tol', type=float, default=1e-3, help='yoğunluk kalıntısı: altına inince dur')
    a = p.parse_args()
    dizin = pathlib.Path(a.cikti)
    dizin.mkdir(parents=True, exist_ok=True)
    nz, nr = map(int, a.ag.split('x'))
    ag, c = tt.kur(nz, nr, a.pr, turbulence=a.turb)
    c.set_threads(2)
    U, RY = tt.baslangic(ag, c)
    G = (tt.M_O2 + tt.M_CH4) / (np.pi * tt.YARICAP ** 2) / tt.Z_BOGAZ
    izlem, adim, cfl, t0 = [], 0, 0.01, time.time()
    while True:
        d = c.steady(U, RY, DILIM, implicit='radial_line', adaptive=True, cfl=5.0, cfl_start=cfl, precondition=True,
                     rho_scale=G, energy_scale=G * 1.0e7)
        U, RY, adim, cfl = d['U'], d['rhoY'], adim + d['steps'], d['cfl']
        izlem.append(dict(adim=adim, **tt.olc(ag, d),
                          kalinti=[float(d[k][-1]) for k in ('rho_residual', 'energy_residual', 'species_residual')],
                          sinirlanan=int(d['limited_cells']), en_negatif_Y=float(d['lowest_y'])))
        if d['rho_residual'][-1] < a.tol or time.time() - t0 > a.sure:
            break
    w, s = tt.degerlendir(ag, c, U, RY, d, izlem)
    s.update(nz=nz, nr=nr, Pr_t=a.pr, adim=adim, sure_s=time.time() - t0, izlem=izlem, turbulans=a.turb, ilerletme='radyal satır örtük')
    ad = f'tum_{nz}x{nr}_pr{a.pr:g}'
    ek = {'nu_tilde': d['nu_tilde']} if 'nu_tilde' in d else {}
    np.savez(dizin / f'{ad}.npz', U=U, RY=RY, adim=adim, Z=ag.Z, R=ag.R, zc=ag.zc, rc=ag.rc, mu_t=d['mu_t'], **ek, **w)
    (dizin / f'{ad}.json').write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding='utf-8')
    i = izlem[-1]
    print(a.turb, ad, 'adım', adim, f"{s['sure_s']:.0f} s", [f'{x:.1e}' for x in i['kalinti']],
          {k: round(s[k], 5) for k in ('S1', 'S2', 'S3', 'S5', 'F1', 'F2', 'F3', 'F4', 'q_ort_MW_m2', 'geri_donus_boyu_mm')})


if __name__ == '__main__':
    main()

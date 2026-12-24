"""C1: 1B H₂/O₂ patlama dalgasının hızı ⟷ Cantera'nın Chapman–Jouguet değeri.

Kapalı tüp; sol uçta durgun, yüksek basınçlı (3 p_CJ) yanmış gaz patlamayı başlatır.
İLK KURULUM (sürücü = CJ durumu, p_CJ) dalgayı BAŞLATAMADI: şok tutuşmadan ayrıldı,
hız −%26 (22 Ara ölçümü). CJ durumundaki piston yalnız ~900 K'lik şok kuruyor.
Hız, dalganın yolun son %40'ındaki konum–zaman eğiminden okunur (ön: p = 2 p0).

    python gercek_cj.py [--bicim double_flux|conservative] [--n 1600] [--hucre 8] [--cizim dosya.png]
"""

import argparse
import json
import sys
import time

import numpy as np

import gercek_ortak as go
from tests.cfd_native.test_rx_ortak import KAPALI, tup

MEK = 'h2o2_gri30'
T0, P0 = 300.0, 1.0e5
W_H2, W_O2 = 2.016, 31.998     # g/mol


SURUCU_P, SURUCU_BOY = 3.0, 0.08     # p_sürücü/p_CJ, alanın kesri


def patlama(bicim='double_flux', n=2000, hucre=6.0, yol=0.95, **ek):
    """Döner: dict(D, D_CJ, hata, maliyet…), son ilkeller, ağ."""
    Y0 = go.kutle_kesri(MEK, H2=2 * W_H2, O2=W_O2)
    D, s = go.cj_denge(MEK, T0, P0, Y0)
    boy, T_vn = go.tutusma_boyu(MEK, D, T0, P0, Y0)
    g = go.cantera_gaz(MEK)
    g.TPY = s['T'], SURUCU_P * s['p'], Y0
    g.equilibrate('TP')
    Yb = np.where(g.Y > 1e-12, g.Y, 0.0)
    Yb /= Yb.sum()
    dx = boy / hucre
    ag = tup(n, n * dx)
    L = n * dx
    c = go.cozucu(ag, MEK, flux_form=bicim, **KAPALI, **ek)
    yanik = ag.zc < SURUCU_BOY * L
    U, RY = go.durum(c, ag, np.where(yanik, SURUCU_P * s['p'], P0), np.where(yanik, s['T'], T0),
                     0.0, 0.0, np.where(yanik[..., None], Yb, Y0))
    t, ts, xs = 0.0, [], []
    adim = ic = 0
    basla = time.process_time()
    while True:
        d = c.advance(U, RY, 20, cfl=0.6, global_dt=True)
        U, RY, t = d['U'], d['rhoY'], t + d['time']
        adim += d['steps']
        ic += d['chemistry_steps']
        w = c.primitives(U, RY)
        p = w['p'][:, 0]
        k = np.flatnonzero(p > 2 * P0)[-1]
        ts.append(t)
        xs.append(ag.zc[k, 0] + dx * (p[k] - 2 * P0) / (p[k] - p[k + 1]))
        if xs[-1] > yol * L:
            break
    sure = time.process_time() - basla
    ts, xs = np.array(ts), np.array(xs)
    son = xs > 0.6 * L
    hiz = float(np.polyfit(ts[son], xs[son], 1)[0])
    # Yolun iki yarısı: dalga yerleşti mi?
    a, b = (xs > 0.6 * L) & (xs < 0.775 * L), xs >= 0.775 * L
    yari = [float(np.polyfit(ts[q], xs[q], 1)[0] / D - 1) for q in (a, b)]
    return dict(bicim=bicim, n=n, dx_m=dx, tutusma_boyu_m=boy, T_von_neumann_K=T_vn, D_m_s=hiz,
                D_CJ_m_s=D, hata=hiz / D - 1, hata_yarilar=yari, CJ={k: float(v) for k, v in s.items()},
                p_tepe_Pa=float(p.max()), T_tepe_K=float(w['T'].max()), adim=adim,
                us_hucre_adim=1e6 * sure / adim / n, ic_adim_hucre_adim=ic / adim / n,
                clipped=int(d['clipped_y'])), w, ag


def ciz(w, ag, sonuc, dosya):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    _, adlar = go.mekanizma(MEK)
    x = 1e3 * ag.zc[:, 0]
    fig, eks = plt.subplots(3, 1, figsize=(8, 7), sharex=True, constrained_layout=True)
    eks[0].plot(x, w['p'][:, 0] / 1e5, color='#1f4e79')
    eks[0].axhline(sonuc['CJ']['p'] / 1e5, ls=':', color='0.4')
    eks[0].set_ylabel('p (bar)')
    eks[1].plot(x, w['T'][:, 0], color='#b03a2e')
    eks[1].axhline(sonuc['CJ']['T'], ls=':', color='0.4')
    eks[1].set_ylabel('T (K)')
    for tur, renk in (('H2', '#1f4e79'), ('O2', '#2e8b57'), ('H2O', '#b03a2e'), ('OH', '#c98a00')):
        eks[2].plot(x, w['Y'][:, 0, adlar.index(tur)], label=tur, color=renk)
    eks[2].legend(frameon=False, ncol=4)
    eks[2].set_ylabel('Y')
    eks[2].set_xlabel('x (mm)')
    eks[0].set_title(f"H₂/O₂ patlama dalgası, {sonuc['bicim']}: D = {sonuc['D_m_s']:.0f} m/s, "
                     f"CJ {sonuc['D_CJ_m_s']:.0f} m/s (noktalı: CJ durumu)")
    fig.savefig(dosya, dpi=130)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('--bicim', default='double_flux')
    a.add_argument('--n', type=int, default=2000)
    a.add_argument('--hucre', type=float, default=6.0)
    a.add_argument('--cizim')
    a = a.parse_args()
    s, w, ag = patlama(a.bicim, a.n, a.hucre)
    json.dump(s, sys.stdout, indent=1, ensure_ascii=False)
    print()
    if a.cizim:
        ciz(w, ag, s, a.cizim)

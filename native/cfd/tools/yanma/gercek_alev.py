"""A1: karşı akışlı CH₄/O₂ difüzyon alevi ⟷ Cantera CounterflowDiffusionFlame.

İki düzgün kütle akılı giriş (yakıt z = 0, oksijen z = L), yan yüz sabit basınçlı
açık sınır. Sıkıştırılabilir 2B çözümün eksen çevresi, düşük Mach'ta benzerlik
çözümüdür (u_r = V(z) r; T, Y, u_z yalnız z'ye bağlı): r yönünde birkaç hücre
yeter. Başlangıç Cantera'dan ALINMAZ: karışım kesrinde denge alev levhası.

    python gercek_alev.py ÇIKTI_DİZİNİ [--nz 120] [--sure 280]
"""

import argparse
import json
import pathlib
import time

import numpy as np

import gercek_ortak as go
from tests.cfd_native.test_rx_ortak import eksenel_ag

MEK = 'ch4o2_skeletal17'
P0, T_IN = 1.0e5, 300.0
L = 0.010                     # m, girişler arası
R_YAN, NR = 0.004, 4
U_F, U_O = 12.0, 8.5          # m/s (momentum akıları yakın: ρu² 93 ⟷ 92 Pa)
U_REF = 120.0                 # m/s; AUSM⁺-up kesme hızı (M_co ≈ 0,1)
RELAX = 0.5                   # açık yan sınırda basınç gevşetmesi (yansımayı azaltır)
TURLER = ('H2O', 'CO2', 'CO', 'H2', 'OH', 'CH4', 'O2')


def ag_kur(nz, merkez=0.5, oran=6.0):
    """Alev bölgesinde sıkı ağ: hücre boyu uçta/ortada = oran."""
    s = np.linspace(0, 1, 4001)
    yogun = 1.0 + (oran - 1.0) * np.exp(-((s - merkez) / 0.18) ** 2)
    c = np.concatenate([[0], np.cumsum(0.5 * (yogun[1:] + yogun[:-1]))])
    z = L * np.interp(np.linspace(0, 1, nz + 1), c / c[-1], s)
    return eksenel_ag(z, np.linspace(0, R_YAN, NR + 1))


def akilar():
    g = go.cantera_gaz(MEK)
    Yf, Yo = go.kutle_kesri(MEK, CH4=1.0), go.kutle_kesri(MEK, O2=1.0)
    g.TPY = T_IN, P0, Yf
    rf = g.density
    g.TPY = T_IN, P0, Yo
    return rf * U_F, g.density * U_O, Yf, Yo


def cantera_cozumu(ince=True):
    import cantera as ct
    g = go.cantera_gaz(MEK)
    Gf, Go, Yf, Yo = akilar()
    f = ct.CounterflowDiffusionFlame(g, width=L)
    f.P = P0
    f.fuel_inlet.mdot, f.fuel_inlet.Y, f.fuel_inlet.T = Gf, Yf, T_IN
    f.oxidizer_inlet.mdot, f.oxidizer_inlet.Y, f.oxidizer_inlet.T = Go, Yo, T_IN
    f.transport_model = 'mixture-averaged'
    f.set_refine_criteria(ratio=2.5, slope=0.04, curve=0.06, prune=0.01)
    f.solve(loglevel=0, auto=True)
    return dict(z=f.grid.copy(), T=f.T.copy(), u=f.velocity.copy(), V=f.spread_rate.copy(),
                Y=f.Y.T.copy(), rho=f.density.copy(), isi=f.heat_release_rate.copy())


def baslangic(ag, c):
    """tanh karışım kesri + sabit (h, p) denge; hız: süreklilikten doğrusal."""
    g = go.cantera_gaz(MEK)
    Gf, Go, Yf, Yo = akilar()
    z = ag.zc[:, 0]
    z0 = L * Gf / (Gf + Go)                      # akının sıfır olduğu yer
    Z = 0.5 * (1 - np.tanh((z - z0) / (0.05 * L)))
    g.TPY = T_IN, P0, Yf
    hf = g.enthalpy_mass
    g.TPY = T_IN, P0, Yo
    ho = g.enthalpy_mass
    T, Y, rho = np.zeros_like(z), np.zeros((len(z), c.ns)), np.zeros_like(z)
    for i, zi in enumerate(Z):
        y = zi * Yf + (1 - zi) * Yo
        h = zi * hf + (1 - zi) * ho
        g.TPY = 1500.0, P0, y
        if 0.02 < zi < 0.6:
            g.HP = h, P0
            g.equilibrate('HP')
        else:
            g.HPY = h, P0, y
        T[i], Y[i], rho[i] = g.T, np.clip(g.Y, 0, None), g.density
    G = Gf + (-Go - Gf) * z / L
    uz = G / rho
    V = (Gf + Go) / (2 * L) / rho
    gen = lambda a: np.repeat(a[:, None], ag.nj, axis=1)
    return go.durum(c, ag, P0, gen(T), gen(uz), V[:, None] * ag.rc, np.repeat(Y[:, None, :], ag.nj, axis=1))


def kur(nz, **ek):
    ag = ag_kur(nz)
    Gf, Go, Yf, Yo = akilar()
    n = ag.nj
    ayar = dict(viscous=True, flux_form='ausm_up', limiter='van_albada', shock_sensor=False,
                u_ref=U_REF)
    ayar.update(ek)
    c = go.cozucu(ag, MEK, **ayar,
                  inlet=dict(kind='mass_flux', G=np.full(n, Gf), T=np.full(n, T_IN), Y=np.tile(Yf, (n, 1))),
                  outlet=dict(kind='mass_flux', G=np.full(n, Go), T=np.full(n, T_IN), Y=np.tile(Yo, (n, 1))),
                  wall=dict(kind='open', pb=P0, relax=RELAX))
    return ag, c


def olcek():
    Gf, Go, _, _ = akilar()
    return dict(rho_scale=(Gf + Go) / L, energy_scale=(Gf + Go) / L * 1.0e7)   # ~10 MJ/kg: ısı salımı


def oge_dengesi(d):
    """(giren − çıkan)/giren; öğeler C, H, O, N ve toplam kütle."""
    g = go.cantera_gaz(MEK)
    A = np.array([[g.atomic_weight(e) * g.n_atoms(s, e) / g.molecular_weights[s]
                   for s in range(g.n_species)] for e in range(g.n_elements)])
    net = d['flux_out'] + d['flux_wall'] - d['flux_in']          # alandan dışarı +
    gir = d['flux_in'].copy()
    gir[4:] += np.maximum(-d['flux_out'][4:], 0.0)
    kutle = float(net[0] / (d['flux_in'][0] - d['flux_out'][0]))
    e = A @ net[4:] / np.maximum(A @ gir[4:], 1e-300)
    return kutle, {g.element_name(k): float(e[k]) for k in range(g.n_elements)
                   if (A @ gir[4:])[k] > 0}


def kiyas(ag, w, ct):
    _, adlar = go.mekanizma(MEK)
    z = ag.zc[:, 0]
    s = dict(T_tepe_K=float(w['T'][:, 0].max()), T_tepe_cantera_K=float(ct['T'].max()),
             z_tepe_mm=float(1e3 * z[np.argmax(w['T'][:, 0])]),
             z_tepe_cantera_mm=float(1e3 * ct['z'][np.argmax(ct['T'])]))
    s['T_hata'] = s['T_tepe_K'] / s['T_tepe_cantera_K'] - 1
    i = int(np.argmax(w['T'][:, 0]))
    s['hucre_mm'] = float(1e3 * (ag.Z[i + 1, 0] - ag.Z[i, 0]))
    s['T_profil_L2_K'] = float(np.sqrt(np.mean((w['T'][:, 0] - np.interp(z, ct['z'], ct['T'])) ** 2)))
    s['turler'] = {}
    for t in ('H2O', 'CO2', 'CO', 'H2', 'OH'):
        k = adlar.index(t)
        a, b = float(w['Y'][:, 0, k].max()), float(ct['Y'][:, k].max())
        s['turler'][t] = dict(Y_tepe=a, cantera=b, hata=a / b - 1)
    # Benzerlik denetimi: T'nin r boyunca değişimi.
    s['T_r_degisimi'] = float(np.abs(w['T'][:, :-1] - w['T'][:, :1]).max() / w['T'].max())
    return s


def ciz(ag, w, ct, s, dosya):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    _, adlar = go.mekanizma(MEK)
    z = 1e3 * ag.zc[:, 0]
    fig, (a, b, e) = plt.subplots(3, 1, figsize=(8.5, 9), constrained_layout=True, sharex=True)
    a.plot(1e3 * ct['z'], ct['T'], color='0.35', lw=1.2, label='Cantera 1B')
    a.plot(z, w['T'][:, 0], 'o', ms=3, color='#b03a2e', label='HRMA C++ 2B (eksen hücreleri)')
    a.set_ylabel('T (K)')
    a.legend(frameon=False)
    a.set_title(f"CH₄/O₂ karşı akışlı alev, 1 bar: tepe {s['T_tepe_K']:.0f} K, Cantera {s['T_tepe_cantera_K']:.0f} K")
    renk = dict(CH4='#1f4e79', O2='#2e8b57', H2O='#b03a2e', CO2='#7d3c98', CO='#c98a00', H2='#148f9b', OH='0.2')
    for t in TURLER:
        k = adlar.index(t)
        b.plot(1e3 * ct['z'], ct['Y'][:, k], color=renk[t], lw=1.1)
        b.plot(z, w['Y'][:, 0, k], 'o', ms=2.6, color=renk[t], label=t)
    b.set_yscale('log')
    b.set_ylim(1e-4, 1.3)
    b.set_ylabel('Y (çizgi: Cantera, nokta: HRMA)')
    b.legend(frameon=False, ncol=7, fontsize=8)
    r = 1e3 * ag.R[0]
    im = e.pcolormesh(1e3 * ag.Z, 1e3 * ag.R, w['T'], cmap='inferno')
    e.set_ylabel('r (mm)')
    e.set_xlabel('z (mm): yakıt girişi solda, oksijen sağda')
    e.set_ylim(0, r[-1])
    fig.colorbar(im, ax=e, label='T (K)')
    fig.savefig(dosya, dpi=130)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('cikti')
    p.add_argument('--nz', type=int, default=120)
    p.add_argument('--sure', type=float, default=280.0)
    p.add_argument('--cfl', type=float, default=0.8)
    p.add_argument('--tol', type=float, default=1e-6)
    p.add_argument('--jac', type=int, default=5)
    p.add_argument('--dilim', type=int, default=1000)
    p.add_argument('--onkosul', action='store_true')
    a = p.parse_args()
    dizin = pathlib.Path(a.cikti)
    dizin.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    ct = cantera_cozumu()
    print('cantera', round(time.time() - t0, 1), 's', len(ct['z']), 'nokta, T', ct['T'].max(), flush=True)
    ag, c = kur(a.nz)
    U, RY = baslangic(ag, c)
    adim, t0, cpu = 0, time.time(), time.process_time()
    while True:
        d = c.steady(U, RY, a.dilim, cfl=a.cfl, cfl_start=0.1, ramp_steps=500, step_offset=adim, precondition=a.onkosul, freeze_diffusion=True,
                     jacobian_interval=a.jac, tol=a.tol, **olcek())
        U, RY, adim = d['U'], d['rhoY'], adim + d['steps']
        w = c.primitives(U, RY)
        s = kiyas(ag, w, ct)
        k, o = oge_dengesi(d)
        s.update(nz=a.nz, nr=NR, adim=adim, sure_s=time.time() - t0, yakinsadi=bool(d['converged']),
                 us_hucre_adim=1e6 * (time.process_time() - cpu) / adim / (ag.ni * ag.nj),
                 kalinti=[float(d[q][-1]) for q in ('rho_residual', 'energy_residual', 'species_residual')],
                 kutle_dengesi=k, oge_dengesi=o, sinirlanan=int(d['limited_cells']),
                 sifirlanan=int(d['clipped_y']), en_negatif_Y=float(d['lowest_y']),
                 mach_tepe=float(np.sqrt((w['uz'] ** 2 + w['ur'] ** 2) / (w['gamma'] * w['p'] / w['rho'])).max()))
        print(adim, round(s['sure_s'], 1), [f'{x:.2e}' for x in s['kalinti']], round(s['T_tepe_K'], 1),
              f"{s['T_hata']:+.4f}", f'{k:+.1e}', s['sinirlanan'], s['sifirlanan'], flush=True)
        np.savez(dizin / f'alev_{a.nz}.npz', U=U, RY=RY, adim=adim, Z=ag.Z, R=ag.R, **w)
        (dizin / f'gercek_alev_{a.nz}.json').write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding='utf-8')
        if d['converged'] or s['sure_s'] > a.sure:
            break
    ciz(ag, w, ct, s, dizin / f'gercek_alev_{a.nz}.png')


if __name__ == '__main__':
    main()

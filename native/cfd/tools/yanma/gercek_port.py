"""P1: hibrit portta N₂O/C₂H₄ türbülanslı sınır tabaka alevi, gerçek kimya.

Örnek motor (veri/hybrid.json: HTPB/N₂O, 30 bar, G_ox = 250 kg/m²s, port 79,8 mm,
tane 662,8 mm). Duvardan C₂H₄ üflenir (HTPB'nin başlıca piroliz ürünü; YANMA_KIMYA
raporu: Cai, Thakre, Yang 2008). Üfleme VERİLMEZ, duvar ısı dengesinden bulunur:
        ṁ″(z) h_v = q_w(z)          (ışınım YOK)
h_v = 1,812 MJ/kg, T_s = 935 K: Zilliac & Karabeyoglu 2006, Tablo 3 (HTPB;
hrma/analysis/hybrid_regression_models.py FUEL_SURFACE, dal v31/hibrit-fizik).

Türbülans: karışım uzunluğu (rx_turb.hpp), Pr_t = Sc_t = 0,9; tepkime hızları
ortalama sıcaklıkla (türbülans–kimya etkileşimi modeli yok). Kararlı, ön koşullu.
VARSAYIM: oksitleyici porta 700 K'de, saf ve gaz fazında N₂O olarak, düzgün hızla girer.

    python gercek_port.py ÇIKTI_DİZİNİ [--nz 36] [--nr 44] [--sure 1000] [--laminer]
Ara kayıt npz; aynı dizinde yeniden başlarsa sürdürür.
"""

import argparse
import json
import pathlib
import time

import numpy as np
from scipy.optimize import brentq

import gercek_ortak as go
from tests.cfd_native.test_rx_ortak import eksenel_ag

MEK = 'n2o_c2h4_skeletal21'
P0, G_OX, T_OX = 30.0e5, 250.0, 700.0
YARICAP, BOY = 0.5 * 0.0797964856, 0.66275624585
H_V, T_S, RHO_F = 1.812e6, 935.0, 920.0      # J/kg, K, kg/m³ (HTPB)
A_MOTOR, N_MOTOR = 6.399e-5, 0.554           # örnek motorun yasası, ṙ = a G_ox^n (m/s)
ILK_HUCRE = 8.0e-6
RAMPA = 1500                                 # adım; CFL 0,02 → son değer (0,1'le başlayınca T > 6000 K)


def geometrik(n, L, ilk):
    q = brentq(lambda q: ilk * (q ** n - 1) / (q - 1) - L, 1 + 1e-9, 3.0)
    x = np.concatenate([[0.0], np.cumsum(ilk * q ** np.arange(n))])
    x[-1] = L
    return x


def ag_kur(nz, nr):
    z = geometrik(nz, BOY, 0.35 * BOY / nz)
    r = YARICAP - geometrik(nr, YARICAP, ILK_HUCRE)[::-1]
    r[0] = 0.0
    return eksenel_ag(z, r)


def akislar():
    """Yakıt, oksitleyici: Y, duyulur + oluşum entalpisi, giriş hızı, μ."""
    k, _ = go.mekanizma(MEK)
    Yf, Yo = go.kutle_kesri(MEK, C2H4=1.0), go.kutle_kesri(MEK, N2O=1.0)
    rho = P0 / (k.gas_constant(Yo) * T_OX)
    mu = k.transport(T_OX, P0, Yo)[0]
    return dict(Yf=Yf, Yo=Yo, hf=k.enthalpy(T_S, Yf), ho=k.enthalpy(T_OX, Yo), rho=rho, u=G_OX / rho, mu=mu)


def marxman(z, B, mu):
    """ṁ″ = 0,036 G Re_z^−0,2 B^0,23 (ışınımsız Marxman; SI, G = G_ox).

    Mishra kitabı Denk. 9.15 (docs/arastirma/2026-09-30/kitaplar/mishra_notlar.md)."""
    return 0.036 * G_OX * (G_OX * z / mu) ** -0.2 * B ** 0.23


def denge_tablosu(n=121):
    """Z → (T, Y): h(Z) = Z (h_F(T_s) − h_v) + (1 − Z) h_O, HP dengesi."""
    a = akislar()
    g = go.cantera_gaz(MEK)
    Z = np.linspace(0, 1, n) ** 1.5
    T, Y = np.zeros(n), np.zeros((n, len(a['Yf'])))
    for i, zi in enumerate(Z):
        h = zi * (a['hf'] - H_V) + (1 - zi) * a['ho']
        y = zi * a['Yf'] + (1 - zi) * a['Yo']
        if 0.01 < zi < 0.45:
            g.TPY = 2000.0, P0, y
            g.HP = h, P0
            g.equilibrate('HP')
            T[i], Y[i] = g.T, np.clip(g.Y, 0, None)
        else:
            T[i], Y[i] = np.nan, y
    # Kenarlarda donmuş karışım: T uçlara doğrusal.
    iyi = np.isfinite(T)
    T = np.interp(Z, np.concatenate([[0], Z[iyi], [1]]), np.concatenate([[T_OX], T[iyi], [T_S]]))
    return Z, T, Y


def b_sayisi():
    """B = Δh/h_v: alev (Z_st dengesi, T_f) ile yüzey arasındaki duyulur fark."""
    a = akislar()
    g = go.cantera_gaz(MEK)
    zst = 1.0 / (1.0 + 6 * 44.013 / 28.054)      # C₂H₄ + 6 N₂O → 2 CO₂ + 2 H₂O + 6 N₂
    y = zst * a['Yf'] + (1 - zst) * a['Yo']
    g.TPY = 2000.0, P0, y
    g.HP = zst * a['hf'] + (1 - zst) * a['ho'], P0
    g.equilibrate('HP')
    Tf, hf = g.T, g.enthalpy_mass
    g.TP = T_S, P0
    return (hf - g.enthalpy_mass) / H_V, Tf, zst


def karisim_kesri(Y):
    """Azotsuz Bilger yerine C öğesi: Z = Y_C/Y_C(C₂H₄)."""
    g = go.cantera_gaz(MEK)
    A = np.array([g.atomic_weight('C') * g.n_atoms(s, 'C') / g.molecular_weights[s] for s in range(g.n_species)])
    return (np.asarray(Y) @ A) / (2 * g.atomic_weight('C') / 28.054)


def kur(nz, nr, laminer=False, turb='mixing_length_bl', **ek):
    ag = ag_kur(nz, nr)
    a = akislar()
    z = ag.zc[:, 0]
    B, _, _ = b_sayisi()
    mdot = marxman(np.maximum(z, 0.01), B, a['mu'])
    n = ag.nj
    ayar = dict(viscous=True, flux_form='ausm_up', limiter='van_albada', shock_sensor=False,
                u_ref=a['u'], turbulence='none' if laminer else turb)
    ayar.update(ek)
    c = go.cozucu(ag, MEK, **ayar,
                  inlet=dict(kind='mass_flux', G=np.full(n, G_OX), T=np.full(n, T_OX), Y=np.tile(a['Yo'], (n, 1))),
                  outlet=dict(kind='pressure', pb=P0),
                  wall=dict(kind='noslip', T=np.full(ag.ni, T_S), mdot=mdot, Y=np.tile(a['Yf'], (ag.ni, 1))))
    return ag, c, mdot


def baslangic(ag, c, mdot):
    a = akislar()
    Zt, Tt, Yt = denge_tablosu()
    B, _, _ = b_sayisi()
    zw = B / (1 + B)
    y = YARICAP - ag.rc
    x = np.maximum(ag.zc, 0.01)
    delta = np.minimum(0.37 * x * (G_OX * x / a['mu']) ** -0.2 * 1.5, 0.9 * YARICAP)
    uo = np.clip((y / delta), 1e-4, 1.0) ** (1 / 7)
    Z = zw * (1 - uo)
    T = np.interp(Z, Zt, Tt)
    Y = np.stack([np.interp(Z, Zt, Yt[:, s]) for s in range(c.ns)], axis=-1)
    return go.durum(c, ag, P0, T, a['u'] * uo, 0.0, Y)


def aktar(kayit, ag, c):
    """Başka ağdaki kayıttan (npz) bu ağa ikili doğrusal aktarım: ağ sıralaması."""
    from scipy.interpolate import RegularGridInterpolator
    k = np.load(kayit)
    z0, y0 = k['zc'][:, 0], YARICAP - k['rc'][0, ::-1]
    nokta = np.stack([np.clip(ag.zc, z0[0], z0[-1]), np.clip(YARICAP - ag.rc, y0[0], y0[-1])], axis=-1)
    al = lambda a: RegularGridInterpolator((z0, y0), a[:, ::-1])(nokta)
    U, RY = go.durum(c, ag, al(k['p']), al(k['T']), al(k['uz']), al(k['ur']), al(k['Y']))
    c.set_mu_t(np.ascontiguousarray(al(k['mu_t'])))
    return U, RY, np.interp(ag.zc[:, 0], z0, k['mdot'])


def degerlendir(ag, c, U, RY, d, mdot):
    w = c.primitives(U, RY)
    a = akislar()
    B, Tf, zst = b_sayisi()
    k, adlar = go.mekanizma(MEK)
    z = ag.zc[:, 0]
    wall = d['wall']
    Zc = karisim_kesri(w['Y'])
    Zw = karisim_kesri(wall['Y'])
    st = []
    for zi in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6):
        i = int(np.argmin(np.abs(z - zi)))
        q, tau = float(wall['q_W_m2'][i]), float(wall['tau_Pa'][i])
        ue = float(w['uz'][i].max())
        y = YARICAP - ag.rc[i]
        m = np.flatnonzero((Zc[i, 1:] >= zst) & (Zc[i, :-1] < zst))
        uf = yf = None
        if len(m):
            j = m[-1]
            t = (zst - Zc[i, j]) / (Zc[i, j + 1] - Zc[i, j])
            uf = float((w['uz'][i, j] + t * (w['uz'][i, j + 1] - w['uz'][i, j])) / ue)
            yf = float(y[j] + t * (y[j + 1] - y[j]))
        jT = int(np.argmax(w['T'][i]))
        mx = float(marxman(z[i], B, a['mu']))
        rho_w = float(wall['p_Pa'][i] / (k.gas_constant(np.ascontiguousarray(wall['Y'][i])) * T_S))
        mu_w = k.transport(T_S, P0, np.ascontiguousarray(wall['Y'][i]))[0]
        Bt = float(mdot[i]) * ue / tau
        st.append(dict(z_m=float(z[i]), q_w_MW_m2=q / 1e6, tau_w_Pa=tau, mdot_f_kg_m2_s=float(mdot[i]),
                       rdot_mm_s=1e3 * float(mdot[i]) / RHO_F, rdot_marxman_mm_s=1e3 * mx / RHO_F,
                       oran_marxman=float(mdot[i]) / mx, rdot_motor_mm_s=1e3 * A_MOTOR * G_OX ** N_MOTOR,
                       T_max_K=float(w['T'][i].max()), y_Tmax_mm=1e3 * float(y[jT]), y_alev_mm=None if yf is None else 1e3 * yf,
                       u_alev_orani=uf, u_e_m_s=ue, Z_w=float(Zw[i]), B_tau=Bt, B_kutle=float(Zw[i] / max(1 - Zw[i], 1e-9)),
                       u_alev_marxman=1 - zst * (1 + Bt) / Bt,
                       y_plus_ilk=float(np.sqrt(tau * rho_w) / mu_w * y[-1]) if tau > 0 else None))
    return st, w, dict(B_termokimya=float(B), T_alev_denge_K=float(Tf), Z_st=float(zst), Re_D=G_OX * 2 * YARICAP / a['mu'],
                       u_giris_m_s=a['u'], mach=float((np.abs(w['uz']) / np.sqrt(w['gamma'] * w['p'] / w['rho'])).max()))


def ciz(ag, w, st, ozet, dosya, baslik):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    _, adlar = go.mekanizma(MEK)
    fig, eks = plt.subplots(4, 1, figsize=(10, 11), constrained_layout=True)
    Zm, ym = 1e3 * ag.Z, 1e3 * (YARICAP - ag.R)
    for e, (alan, ad, harita) in zip(eks[:3], ((w['T'], 'T (K)', 'inferno'),
                                               (w['Y'][..., adlar.index('C2H4')], 'Y C₂H₄', 'viridis'),
                                               (w['Y'][..., adlar.index('H2O')], 'Y H₂O', 'cividis'))):
        im = e.pcolormesh(Zm, ym, alan, cmap=harita)
        fig.colorbar(im, ax=e, label=ad)
        e.set_ylim(0, 15)
        e.set_ylabel('duvardan uzaklık (mm)')
    eks[2].set_xlabel('z (mm)')
    eks[0].set_title(baslik)
    z = [s['z_m'] * 1e3 for s in st]
    e = eks[3]
    e.plot(1e3 * ag.zc[:, 0], ozet['rdot_mm_s'], color='#b03a2e', label='CFD (gerçek kimya, karışım uzunluğu)')
    e.plot(z, [s['rdot_marxman_mm_s'] for s in st], 's--', color='#1f4e79', label='Marxman, ışınımsız')
    e.axhline(st[0]['rdot_motor_mm_s'], color='0.4', ls=':', label='örnek motorun yasası (boyca ortalama)')
    e.set_ylim(0, None)
    e.set_xlabel('z (mm)')
    e.set_ylabel('gerileme (mm/s)')
    e.legend(frameon=False)
    fig.savefig(dosya, dpi=130)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('cikti')
    p.add_argument('--nz', type=int, default=36)
    p.add_argument('--nr', type=int, default=44)
    p.add_argument('--sure', type=float, default=1000.0)
    p.add_argument('--cfl', type=float, default=0.8)
    p.add_argument('--dilim', type=int, default=200)
    p.add_argument('--jac', type=int, default=5)
    p.add_argument('--tol', type=float, default=1e-5)
    p.add_argument('--gevsetme', type=float, default=0.3)
    p.add_argument('--pf', type=float, default=0.3, help='U_r alt sınırı / U_giriş')
    p.add_argument('--kaynak', help='başlangıç alanı: başka ağın npz kaydı')
    p.add_argument('--laminer', action='store_true')
    p.add_argument('--turb', default='mixing_length_bl', choices=('mixing_length_bl', 'mixing_length', 'mixing_length_bl_curv'),
                   help="'mixing_length': giriş tam gelişmiş boru türbülansıyla (dış bölge sınırı yok)")
    p.add_argument('--hv', type=float, default=H_V, help='gerileme ısısı, J/kg')
    p.add_argument('--is', type=int, default=2, dest='is_parcacigi', help='iş parçacığı (sonuç bağımsız)')
    p.add_argument('--etiket', default='', help='dosya adına ek')
    a = p.parse_args()
    dizin = pathlib.Path(a.cikti)
    dizin.mkdir(parents=True, exist_ok=True)
    ad = f"gercek_port_{'laminer_' if a.laminer else ''}{a.nz}x{a.nr}{a.etiket}"
    ag, c, mdot = kur(a.nz, a.nr, a.laminer, a.turb)
    c.set_threads(a.is_parcacigi)
    izlem = []
    f = akislar()
    kayit = dizin / f'{ad}.npz'
    adim = 0
    if kayit.exists():
        k = np.load(kayit)
        U, RY, mdot, adim = np.ascontiguousarray(k['U']), np.ascontiguousarray(k['RY']), k['mdot'], int(k['adim'])
        if 'mu_t' in k:
            c.set_mu_t(np.ascontiguousarray(k['mu_t']))
    elif a.kaynak:
        U, RY, mdot = aktar(a.kaynak, ag, c)
        adim = RAMPA
    else:
        U, RY = baslangic(ag, c, mdot)
    t0, cpu, ilk = time.time(), time.process_time(), adim
    while True:
        c.set_blowing(mdot)
        d = c.steady(U, RY, a.dilim, cfl=a.cfl, cfl_start=0.02, ramp_steps=RAMPA, step_offset=adim, precondition=True,
                     jacobian_interval=a.jac if adim > RAMPA else 1, freeze_diffusion=True, precond_factor=a.pf, tol=a.tol, rho_scale=G_OX / BOY, energy_scale=G_OX / BOY * 3.0e6)
        U, RY, adim = d['U'], d['rhoY'], adim + d['steps']
        q = d['wall']['q_W_m2']
        yeni = np.maximum(q, 0.0) / a.hv
        hedef = np.clip(yeni, 0.5 * mdot, 2.0 * mdot)      # güncelleme başına en çok 2 kat
        sapma = float(np.max(np.abs(yeni - mdot)[2:] / np.maximum(mdot[2:], 1e-9)))
        st, w, oz = degerlendir(ag, c, U, RY, d, mdot)
        gir, cik, duv = d['flux_in'], d['flux_out'], d['flux_wall']
        cc = lambda v: float(karisim_kesri(v[4:]))
        oz.update(adim=adim, sure_s=time.time() - t0, us_hucre_adim=1e6 * (time.process_time() - cpu) / (adim - ilk) / (ag.ni * ag.nj),
                  kalinti=[float(d[k][-1]) for k in ('rho_residual', 'energy_residual', 'species_residual')],
                  ufleme_sapmasi=sapma, kutle_dengesi=float((cik[0] + duv[0]) / gir[0] - 1),
                  karbon_dengesi=(cc(cik) + cc(duv)) / abs(cc(duv)), sinirlanan=int(d['limited_cells']),
                  patlayan=int(d['explosive_cells']), en_negatif_Y=float(d['lowest_y']), nz=a.nz, nr=a.nr,
                  P0_Pa=P0, G_ox=G_OX, T_ox_K=T_OX, h_v=a.hv, T_s_K=T_S, laminer=a.laminer, turb=a.turb,
                  z_m=ag.zc[:, 0].tolist(), rdot_mm_s=(1e3 * mdot / RHO_F).tolist(),
                  rdot_ort_mm_s=float(1e3 / RHO_F * np.sum(mdot * np.diff(ag.Z[:, 0])) / BOY), istasyonlar=st)
        izlem.append([adim, oz['rdot_ort_mm_s'], float(1e3 / RHO_F * np.sum(yeni * np.diff(ag.Z[:, 0])) / BOY), oz['kutle_dengesi'], oz['karbon_dengesi'], oz['kalinti'][0]])
        oz.update(izlem=izlem, izlem_sutun=['adim', 'rdot_ort', 'q/h_v_ort', 'kutle', 'karbon', 'rho_kalinti'])
        np.savez(kayit, U=U, RY=RY, adim=adim, Z=ag.Z, R=ag.R, zc=ag.zc, rc=ag.rc, mdot=mdot, mu_t=d['mu_t'], **w)
        (dizin / f'{ad}.json').write_text(json.dumps(oz, indent=1, ensure_ascii=False), encoding='utf-8')
        s = st[2]
        print(adim, round(oz['sure_s']), [f'{x:.1e}' for x in oz['kalinti']], f"ort {izlem[-1][1]:.4f} q/hv {izlem[-1][2]:.4f} sapma {sapma:.2f} Tmax {w['T'].max():.0f} "
              f"r {s['rdot_mm_s']:.3f} / {s['rdot_marxman_mm_s']:.3f} q {s['q_w_MW_m2']:.2f} y+ {s['y_plus_ilk']} "
              f"mdeng {oz['kutle_dengesi']:+.1e} C {oz['karbon_dengesi']:+.1e} sin {oz['sinirlanan']} pat {oz['patlayan']}", flush=True)
        bitti = d['converged'] and sapma < 1e-3
        mdot = mdot + a.gevsetme * (hedef - mdot)
        if bitti or oz['sure_s'] > a.sure:
            break
    ciz(ag, w, st, oz, dizin / f'{ad}.png',
        f"N₂O/C₂H₄ hibrit port, 30 bar, G = 250 kg/m²s, {'laminer' if a.laminer else 'karışım uzunluğu'}")


if __name__ == '__main__':
    main()

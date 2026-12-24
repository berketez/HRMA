"""Uygulama U1: hibrit yakıt portunda sınır tabaka alevi ⟷ Marxman benzerliği.

Oksitleyici, silindirik porta düzgün hızla girer; duvardan yakıt buharı üflenir
(kütle akısı ve bileşim VERİLİR; katı yakıtın ısıl dengesi çözülmez).
Gaz SINAMA gazıdır (sabit cp, tek adım, difüzyon denetimli: Ta = 0); gerçek
yakıt/oksitleyici verisi değildir.

KURULUM, Marxman kuramının varsayımlarını bilerek sağlar: Pr = Sc = 1, eş c_p ve
eş molekül kütlesi, ρμ = sabit (μ ∝ T), dp/dz ≈ 0 (δ ≪ R), hızlı kimya. O zaman
Reynolds benzeşimi KESİNDİR:
    Z = Z_w (1 − u/u_e),  Z_w = B/(1 + B),  B = ṁ″ u_e/τ_w                 (1)
    alev:  u_f/u_e = 1 − Z_st/Z_w                                          (2)
    q_w = (τ_w/u_e) [B (h_üf − H_w) + H_e − H_w]                           (3)
(1)–(3), tür, momentum ve toplam entalpi denklemlerinin eş biçiminden ve duvar
dengelerinden türetildi; Marxman & Gilbert (1963) ve Marxman (1965)
varsayımlarının kendisidir (özgün yayınlar AÇILMADI: kaynak doğrulanmadı).
Engelleme bağıntıları C_f/C_f0 = ln(1+B)/B ve 1,2 B^−0,77 (türbülanslı sınır
tabaka) ile B = ṁ″/(C_f G/2) tanımı Budzinski vd., Combustion and Flame 217
(2020) 248–261, §2'den okundu.
ρμ = sabit laminar sınır tabakada (Howarth–Dorodnitsyn dönüşümü) ayrıca üflemeli
Blasius çözümü vardır: f''' + ½ f f'' = 0, f(0) = f_w,
    τ_w = f''(0) ρ_e u_e² /√Re_x,   ṁ″ = −½ f_w ρ_e u_e/√Re_x.
ṁ″ ∝ x^−½ verilince B boyunca sabittir.

Kullanım (uzun; arka planda koşturun):
    HRMA_EULER_YAPI=fast HRMA_EULER_EKLENTI=<so> python hibrit_port.py <çıktı dizini> alevli|soguk
        [--adim N] [--sure SANİYE] [--nz 48] [--nr 40] [--yaricap 0.03]
Her dilimde ara kayıt (npz) yazar; aynı çıktı dizininde yeniden başlarsa sürdürür.
"""

import argparse
import json
import pathlib
import sys
import time

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))
from tests.cfd_native.test_rx_ortak import T_REF, cozucu, durum, eksenel_ag  # noqa: E402

# --- kurulum (sınama değerleri; tek yer) -----------------------------------
R_GAZ = 277.0          # J/(kg K), W ≈ 30 g/mol
GAMMA = 1.3
CP = GAMMA * R_GAZ / (GAMMA - 1)
S = 3.43               # kg O / kg F (C2H4 + 3 O2 sınıfı kütle oranı)
ISI = 1.2e7            # J/kg F
P0 = 1.0e5
T_E, U_E = 700.0, 120.0
T_W = 800.0
MU_E = 4.0e-5          # Pa s, T_E'de; μ ∝ T
BOY = 0.060
YARICAP = 0.030        # port; --yaricap 0.15 düz levha sınırı (dp/dz → 0)
F_W = -0.65            # üfleme (Blasius değişkeni)
ILK_HUCRE = 4.0e-5
Z_ST = 1 / (1 + S)
RHO_E = P0 / (R_GAZ * T_E)
GAZ = dict(R=[R_GAZ] * 3, cp=[CP] * 3, hf=[0.0, 0.0, -ISI / (1 + S)], mu0=MU_E, T_mu=T_E, n=1.0,
           Pr=1.0, Sc=[1.0] * 3, T_max=2.0e4)
TEPKIME = dict(nu=[-1.0, -S, 1 + S], order=[1, 1, 0], A=3.0e7, Ta=0.0, rtol=1e-3)


def blasius(f_w):
    """f''(0) ve η → f' (f''' + ½ f f'' = 0)."""
    coz = lambda a, **k: solve_ivp(lambda e, y: [y[1], y[2], -0.5 * y[0] * y[2]], (0, 20),
                                   [f_w, 0.0, a], rtol=1e-10, atol=1e-12, **k)
    a = brentq(lambda a: coz(a).y[1, -1] - 1.0, 1e-3, 1.0, xtol=1e-13)
    return a, coz(a, dense_output=True).sol


def ag_kur(nz, nr):
    def geometrik(n, L, ilk):
        q = brentq(lambda q: ilk * (q ** n - 1) / (q - 1) - L, 1 + 1e-9, 2.0)
        x = np.concatenate([[0.0], np.cumsum(ilk * q ** np.arange(n))])
        x[-1] = L
        return x
    z = geometrik(nz, BOY, 3.0e-4)
    r = YARICAP - geometrik(nr, YARICAP, ILK_HUCRE)[::-1]
    r[0] = 0.0
    return eksenel_ag(z, r)


def kur(kip, nz, nr, duzeltme=True):
    ag = ag_kur(nz, nr)
    ni, nj = ag.ni, ag.nj
    duvar = dict(kind='noslip', T=np.full(ni, T_W))
    z = ag.Z[:, 0]
    if kip == 'alevli':
        # ṁ″ = −½ f_w ρu/√Re_x'in hücre ortalaması.
        ort = 2 * (np.sqrt(z[1:]) - np.sqrt(z[:-1])) / np.diff(z)
        duvar['mdot'] = -0.5 * F_W * np.sqrt(RHO_E * U_E * MU_E) * ort
        duvar['Y'] = np.tile([1.0, 0.0, 0.0], (ni, 1))
    c = cozucu(ag, gas=GAZ, reaction=TEPKIME if kip == 'alevli' else None, viscous=True,
               flux_form='conservative', low_mach_fix=duzeltme, wall=duvar,
               inlet=dict(kind='mass_flux', G=np.full(nj, RHO_E * U_E), T=np.full(nj, T_E),
                          Y=np.tile([0.0, 1.0, 0.0], (nj, 1))),
               outlet=dict(kind='characteristic', pb=P0, relax=0.2))
    return ag, c, duvar


def baslangic(ag, c, kip):
    """Benzerlik çözümünden başlangıç (yalnız yakınsamayı hızlandırır)."""
    a, sol = blasius(F_W if kip == 'alevli' else 0.0)
    B = -0.5 * F_W / a if kip == 'alevli' else 0.0
    zw = B / (1 + B)
    u = np.ones((ag.ni, ag.nj))
    Y = np.zeros((ag.ni, ag.nj, 3))
    T = np.full((ag.ni, ag.nj), T_E)
    eta = np.linspace(0, 12, 600)
    fp = sol(eta)[1]
    Zp = zw * (1 - fp)
    Tp, Yp = burke_schumann_sicakligi(Zp, fp, B)
    # y(η) = √(μx/ρu) ∫ (T/T_e) dη  (Howarth–Dorodnitsyn)
    yh = np.concatenate([[0], np.cumsum(0.5 * (Tp[1:] + Tp[:-1]) / T_E * np.diff(eta))])
    for i in range(ag.ni):
        x = ag.zc[i, 0]
        y = (YARICAP - ag.rc[i]) / np.sqrt(MU_E * x / (RHO_E * U_E))
        u[i] = np.interp(y, yh, fp)
        T[i] = np.interp(y, yh, Tp)
        for s in range(3):
            Y[i, :, s] = np.interp(y, yh, Yp[:, s])
    Y /= Y.sum(axis=-1, keepdims=True)
    Y[..., 1] = 1 - Y[..., 0] - Y[..., 2]
    Y = np.clip(Y, 0, None)
    return durum(c, ag, P0, T, U_E * u, 0.0, Y)


def bilesim(Z):
    """Sonsuz hızlı tepkime: Z → [Y_F, Y_O, Y_P]."""
    Z = np.asarray(Z, float)
    yf = np.where(Z > Z_ST, Z - (1 - Z) / S, 0.0)
    yo = np.where(Z > Z_ST, 0.0, 1 - Z - S * Z)
    return np.stack([yf, yo, 1 - yf - yo], axis=-1)


def entalpi(T, Y):
    return np.asarray(Y) @ np.array(GAZ['hf']) + CP * (np.asarray(T) - T_REF)


def burke_schumann_sicakligi(Z, fp, B):
    """H = H_w + (H_e − H_w) f' (Pr = Sc = 1) → T, Y."""
    Y = bilesim(Z)
    Hw = float(entalpi(T_W, bilesim(B / (1 + B)) if B else [0, 1, 0]))
    He = float(entalpi(T_E, [0, 1, 0])) + 0.5 * U_E ** 2
    h = Hw + (He - Hw) * fp - 0.5 * (U_E * fp) ** 2
    return T_REF + (h - Y @ np.array(GAZ['hf'])) / CP, Y


def degerlendir(ag, c, U, RY, d, kip):
    w = c.primitives(U, RY)
    wall = d['wall']
    z = ag.zc[:, 0]
    a0, _ = blasius(0.0)
    a, sol = blasius(F_W if kip == 'alevli' else 0.0)
    satirlar = []
    for zi in (0.015, 0.025, 0.035, 0.045):
        i = int(np.argmin(np.abs(z - zi)))
        # Yerel kenar hızı (tıkanma çekirdeği hızlandırır).
        ue = float(w['uz'][i, YARICAP - ag.rc[i] < 0.012].max())
        rex = RHO_E * ue * z[i] / MU_E
        y = YARICAP - ag.rc[i]
        tau, q = float(wall['tau_Pa'][i]), float(wall['q_W_m2'][i])
        s = dict(z_m=float(z[i]), Re_x=float(rex), u_e=ue, tau_w=tau, q_w=q,
                 tau_blasius=float(a * RHO_E * ue ** 2 / np.sqrt(rex)),
                 dp_dz_Pa_m=float(np.gradient(w['p'][:, 0], z)[i]))
        if kip == 'alevli':
            m = float(-0.5 * F_W * np.sqrt(RHO_E * U_E * MU_E / z[i]))
            B = m * ue / tau
            Y = w['Y'][i]
            Z = (Y[:, 0] - Y[:, 1] / S + 1 / S) / (1 + 1 / S)
            k = np.flatnonzero((Z[1:] >= Z_ST) & (Z[:-1] < Z_ST))[-1]
            t = (Z_ST - Z[k]) / (Z[k + 1] - Z[k])
            uf = w['uz'][i, k] + t * (w['uz'][i, k + 1] - w['uz'][i, k])
            yf = y[k] + t * (y[k + 1] - y[k])
            Zw = B / (1 + B)
            Yw = wall['Y'][i]
            Hw = float(entalpi(T_W, bilesim(Zw)))
            He = float(entalpi(T_E, [0, 1, 0])) + 0.5 * ue ** 2
            q_mx = tau / ue * (B * (float(entalpi(T_W, [1, 0, 0])) - Hw) + He - Hw)
            jT = int(np.argmax(w['T'][i]))
            # Skaler benzerlik (H ve Z aynı denklemi sağlar; dp/dz girmez):
            # B, τ_w yerine duvar bileşiminden: B_m = Z_w/(1 − Z_w).
            Zm = float(Yw[0] + Yw[2] / (1 + S))
            Hwm = float(entalpi(T_W, Yw))
            q_kutle = m * (float(entalpi(T_W, [1, 0, 0])) - Hwm + (He - Hwm) * (1 - Zm) / Zm)
            s.update(mdot=m, B=B, u_flame_ratio=float(uf / ue), y_flame_m=float(yf),
                     u_flame_marxman=1 - Z_ST / Zw, Z_w=float(Yw[0] + Yw[2] / (1 + S)),
                     Z_w_marxman=Zw, q_w_marxman=q_mx, q_over_mdot=q / m,
                     T_max=float(w['T'][i].max()), y_Tmax_m=float(y[jT]),
                     B_blasius=-0.5 * F_W / a, B_kutle=Zm / (1 - Zm), q_w_kutle=q_kutle,
                     cf_ratio=tau / float(a0 * RHO_E * ue ** 2 / np.sqrt(rex)),
                     cf_ratio_blasius=a / a0, cf_ratio_film=float(np.log1p(B) / B),
                     cf_ratio_turbulent=1.2 * B ** -0.77)
        satirlar.append(s)
    return satirlar, w


def main():
    p = argparse.ArgumentParser()
    p.add_argument('cikti')
    p.add_argument('kip', choices=('alevli', 'soguk'))
    p.add_argument('--adim', type=int, default=200000)
    p.add_argument('--sure', type=float, default=600.0)
    p.add_argument('--nz', type=int, default=48)
    p.add_argument('--nr', type=int, default=40)
    p.add_argument('--tol', type=float, default=1e-6)
    p.add_argument('--duzeltmesiz', action='store_true')
    p.add_argument('--yaricap', type=float, default=YARICAP)
    p.add_argument('--isi', type=float, default=ISI)
    p.add_argument('--mu', type=float, default=MU_E, help='T_E sıcaklığında viskozite (Re taraması)')
    p.add_argument('--ilk', type=float, default=ILK_HUCRE, help='duvar komşusu hücre boyu (m)')
    a = p.parse_args()
    globals()['YARICAP'] = a.yaricap
    globals()['ISI'] = a.isi
    globals()['ILK_HUCRE'] = a.ilk
    globals()['MU_E'] = GAZ['mu0'] = a.mu
    GAZ['hf'] = [0.0, 0.0, -a.isi / (1 + S)]
    dizin = pathlib.Path(a.cikti)
    dizin.mkdir(parents=True, exist_ok=True)
    ad = f"{a.kip}_R{1e3 * a.yaricap:.0f}_q{a.isi / 1e6:g}_mu{1e6 * a.mu:g}_{a.nz}x{a.nr}{'_duzeltmesiz' if a.duzeltmesiz else ''}"
    kayit = dizin / f'{ad}.npz'
    ag, c, _ = kur(a.kip, a.nz, a.nr, not a.duzeltmesiz)
    adim = 0
    if kayit.exists():
        k = np.load(kayit)
        U, RY, adim = np.ascontiguousarray(k['U']), np.ascontiguousarray(k['RY']), int(k['adim'])
    else:
        U, RY = baslangic(ag, c, a.kip)
    t0 = time.time()
    while adim < a.adim and time.time() - t0 < a.sure:
        d = c.advance(U, RY, 2000, cfl=0.8, cfl_start=0.1, ramp_steps=2000, step_offset=adim,
                      tol=a.tol, rho_scale=RHO_E * U_E / BOY, energy_scale=RHO_E * U_E * CP * T_E / BOY)
        U, RY, adim = d['U'], d['rhoY'], adim + d['steps']
        satir, w = degerlendir(ag, c, U, RY, d, a.kip)
        np.savez(kayit, U=U, RY=RY, adim=adim, Z=ag.Z, R=ag.R, zc=ag.zc, rc=ag.rc,
                 **{k: v for k, v in w.items()}, tau=d['wall']['tau_Pa'], q=d['wall']['q_W_m2'])
        oge = lambda f: float(f[4] + f[6] / (1 + S))
        gir, cik, duv = d['flux_in'], d['flux_out'], d['flux_wall']
        ozet = dict(kip=a.kip, yaricap_m=a.yaricap, isi_J_kg=a.isi, ilk_hucre_m=a.ilk, mu_Pa_s=a.mu, nz=a.nz, nr=a.nr, adim=adim, sure_s=time.time() - t0,
                    yakinsadi=bool(d['converged']), degisim=[float(d[k][-1]) for k in
                                                             ('rho_change', 'energy_change', 'species_change')],
                    kutle_dengesi=float((cik[0] + duv[0]) / gir[0] - 1),
                    yakit_dengesi=float((oge(cik) + oge(duv)) / (abs(oge(duv)) or 1.0)),
                    enerji_dengesi=float((cik[3] + duv[3] - gir[3]) / (gir[0] * CP * T_E)),
                    istasyonlar=satir)
        (dizin / f'{ad}.json').write_text(json.dumps(ozet, indent=1, ensure_ascii=False), encoding='utf-8')
        s = satir[2]
        print(adim, round(time.time() - t0, 1), ozet['degisim'], round(s['tau_w'], 3), round(s['q_w']),
              {k: round(s[k], 4) for k in ('B', 'u_flame_ratio', 'u_flame_marxman') if k in s}, flush=True)
        if d['converged']:
            break


if __name__ == '__main__':
    main()

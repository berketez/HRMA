"""RX-3b: TUM tek eleman GCH4/GOX kamarası, 2B eksenel simetrik, gerçek kimya.

Vaka ``data/cfd_reaktif/deney/tum_tek_eleman.json``, ölçüt ``data/cfd_reaktif/olcut_reaktif.json``
(koşulardan önce kilitlendi). Kare kesit, alanı eşit daireye çevrilir (R = 12/√π mm; TUM-TD de
böyle yapmıştır, TUM-08 s. 113); çevre 48 mm yerine 42,5 mm olur, bu yüzden toplam ısı değil AKI
kıyaslanır. Boğaz da eşit alanlıdır. VARSAYIM (belgede yok): daralan bölümde yükseklik doğrusal,
genişleyen bölüm 10 mm'de 8 mm yüksekliğe açılır (boğulmuş akışta yukarı akışı etkilemez), nozul
duvarı kamara sonundaki sıcaklıktadır. Enjektör yüzü ve boru ucu kayma/adyabatik (TUM-13 §4.2).

    python tum_tek_eleman.py ÇIKTI_DİZİNİ [--nz 48 --nr 32] [--pr 0.9] [--sure 280] [--kaynak x.npz]
Ara kayıt npz; aynı ad varsa sürdürür.
"""

import argparse
import json
import pathlib
import time

import numpy as np
from scipy.optimize import brentq

import gercek_ortak as go
from tests.cfd_native.test_rx_ortak import Ag

MEK = 'ch4o2_skeletal17'
KOK = pathlib.Path(__file__).resolve().parents[4]
VERI = KOK / 'data' / 'cfd_reaktif'
DENEY = json.loads((VERI / 'deney' / 'tum_tek_eleman.json').read_text(encoding='utf-8'))
OLCUT = json.loads((VERI / 'olcut_reaktif.json').read_text(encoding='utf-8'))
MM = 1e-3
YARICAP = 12 * MM / np.sqrt(np.pi)
R_O2, R_ET, R_CH4 = 2.0 * MM, 2.5 * MM, 3.0 * MM
Z_KAMARA, Z_BOGAZ, Z_SON = 0.290, 0.300, 0.310
U_REF = 250.0                       # m/s; AUSM⁺-up kesme hızı ≈ kamara hızı
DUVAR = {32: (2.0e-6, 1.45), 48: (1.0e-6, 1.32)}     # nr: (ilk hücre m, büyüme)
M_O2, M_CH4 = DENEY['isletim']['gox_kg_s'], DENEY['isletim']['gch4_kg_s']


def geometrik(n, L, ilk):
    if abs(ilk * n / L - 1) < 1e-9:
        return np.linspace(0, L, n + 1)
    q = brentq(lambda q: ilk * (q ** n - 1) / (q - 1) - L, 1 + 1e-9, 5.0)
    x = np.concatenate([[0.0], np.cumsum(ilk * q ** np.arange(n))])
    x[-1] = L
    return x


def duvar_sikismali(n, L, ilk, oran):
    """Duvardan geometrik büyüyen, sonra eşit boylu hücreler (en büyük hücre alev tarafında kalmaz)."""
    def boy(h):
        return np.minimum(ilk * oran ** np.arange(n), h)
    h = brentq(lambda h: boy(h).sum() - L, ilk, L)
    x = np.concatenate([[0.0], np.cumsum(boy(h))])
    x[-1] = L
    return x


def duvar_yaricapi(z):
    h = np.interp(z, [0, Z_KAMARA, Z_BOGAZ, Z_SON], [12.0, 12.0, 4.8, 8.0]) * MM
    return np.sqrt(h * 12 * MM / np.pi)


def ag_kur(nz, nr):
    nn = max(4, nz // 8)                                     # daralan ve genişleyen bölüm, ayrı ayrı
    z = np.concatenate([geometrik(nz - 2 * nn, Z_KAMARA, 0.048 / nz),
                        np.linspace(Z_KAMARA, Z_BOGAZ, nn + 1)[1:], np.linspace(Z_BOGAZ, Z_SON, nn + 1)[1:]])
    n1, n2 = nr * 3 // 16, nr // 12 + (nr % 12 > 0)
    n4 = nr - n1 - 2 * n2
    r = np.concatenate([np.linspace(0, R_O2, n1 + 1), np.linspace(R_O2, R_ET, n2 + 1)[1:], np.linspace(R_ET, R_CH4, n2 + 1)[1:],
                        (YARICAP - duvar_sikismali(n4, YARICAP - R_CH4, *DUVAR.get(nr, (1.0e-6, 1.32)))[::-1])[1:]])
    olcek = duvar_yaricapi(z) / YARICAP
    Z, R = np.repeat(z[:, None], nr + 1, 1), olcek[:, None] * r[None, :]
    fi = np.zeros((nz + 1, nr, 2))
    fi[..., 0] = np.pi * (R[:, 1:] ** 2 - R[:, :-1] ** 2)
    dz, dr, rm = np.diff(Z, axis=0), np.diff(R, axis=0), 0.5 * (R[1:] + R[:-1])
    fj = 2 * np.pi * rm[..., None] * np.stack([-dr, dz], axis=-1)
    alan = 0.5 * dz[:, 0][:, None] * ((R[:-1, 1:] - R[:-1, :-1]) + (R[1:, 1:] - R[1:, :-1]))
    koni = lambda a, b: np.pi / 3 * (a * a + a * b + b * b)  # dönel hacim: iki kesik koninin farkı
    V = dz[:, 0][:, None] * (koni(R[:-1, 1:], R[1:, 1:]) - koni(R[:-1, :-1], R[1:, :-1]))
    return Ag(Z, R, fi, fj, V, alan), r


def giris(r):
    rm = 0.5 * (r[1:] + r[:-1])
    G = np.where(rm < R_O2, M_O2 / (np.pi * R_O2 ** 2), 0.0)
    G = np.where((rm > R_ET) & (rm < R_CH4), M_CH4 / (np.pi * (R_CH4 ** 2 - R_ET ** 2)), G)
    T = np.where(rm < 0.5 * (R_O2 + R_ET), DENEY['isletim']['gox_K'], DENEY['isletim']['gch4_K'])
    Yo, Yf = go.kutle_kesri(MEK, O2=1.0), go.kutle_kesri(MEK, CH4=1.0)
    return dict(kind='mass_flux', G=G, T=T, Y=np.where((rm < 0.5 * (R_O2 + R_ET))[:, None], Yo, Yf))


def duvar_sicakligi(z):
    d = DENEY['duvar_sicakligi']
    return np.interp(z, d['z_yuzden_m'], d['T_K'])


def kur(nz, nr, pr=0.9, **ek):
    ag, r = ag_kur(nz, nr)
    ayar = dict(viscous=True, flux_form='ausm_up', limiter='van_albada', shock_sensor=False, u_ref=U_REF,
                turbulence='mixing_length', Pr_t=pr, Sc_t=pr)
    ayar.update(ek)
    c = go.cozucu(ag, MEK, **ayar, inlet=giris(r), outlet=dict(kind='extrapolate'),
                  wall=dict(kind='noslip', T=duvar_sicakligi(ag.zc[:, 0])))
    return ag, c


def denge(p=18.5e5):
    """Genel O/F'de HP dengesi: T, Y, ρ, a (başlangıç alanı ve kuramsal kıyas)."""
    g = go.cantera_gaz(MEK)
    y, h = 0, 0
    for s, m, T in (('O2', M_O2, DENEY['isletim']['gox_K']), ('CH4', M_CH4, DENEY['isletim']['gch4_K'])):
        ys = go.kutle_kesri(MEK, **{s: 1.0})
        g.TPY = T, p, ys
        y, h = y + m * ys / (M_O2 + M_CH4), h + m * g.enthalpy_mass / (M_O2 + M_CH4)
    g.TPY = 3000.0, p, y
    g.HP = h, p
    g.equilibrate('HP')
    return g.T, np.clip(g.Y, 0, None) / g.Y.sum(), g.density, g.cp / g.cv


def baslangic(ag, c):
    """Kamara genel karışımın yanmış gazıyla dolu; 1B sesüstüne geçen nozul akışı."""
    T0, Y, rho0, k = denge()
    p0 = 18.5e5
    A = np.pi * duvar_yaricapi(ag.zc[:, 0]) ** 2 / (np.pi * duvar_yaricapi(Z_BOGAZ) ** 2)
    f = lambda M, a: (2 / (k + 1) * (1 + (k - 1) / 2 * M * M)) ** ((k + 1) / (2 * (k - 1))) / M - a
    M = np.array([brentq(f, 1e-3, 1.0, args=(max(a, 1 + 1e-9),)) if z < Z_BOGAZ else brentq(f, 1.0, 5.0, args=(max(a, 1 + 1e-9),))
                  for a, z in zip(A, ag.zc[:, 0])])
    s = 1 + (k - 1) / 2 * M * M
    T, p = T0 / s, p0 / s ** (k / (k - 1))
    R = 8314.462618 / go.cantera_gaz(MEK).mean_molecular_weight
    u = M * np.sqrt(k * p0 / rho0 / s)
    y = duvar_yaricapi(ag.zc[:, 0])[:, None] - ag.rc
    prof = np.clip(y / (0.2 * YARICAP), 1e-6, 1.0) ** (1 / 7)
    Tw = duvar_sicakligi(ag.zc[:, 0])[:, None]
    return go.durum(c, ag, np.repeat(p[:, None], ag.nj, 1), Tw + (T[:, None] - Tw) * prof, u[:, None] * prof, 0.0, Y)


def aktar(kayit, ag, c):
    """Başka ağdaki kayıttan: (z, η = r/R_duvar) düzleminde ikili doğrusal."""
    from scipy.interpolate import RegularGridInterpolator
    k = np.load(kayit)
    z0, e0 = k['zc'][:, 0], k['rc'][0] / YARICAP
    e = ag.rc / duvar_yaricapi(ag.zc[:, 0])[:, None]
    nokta = np.stack([np.clip(ag.zc, z0[0], z0[-1]), np.clip(e, e0[0], e0[-1])], axis=-1)
    al = lambda a: RegularGridInterpolator((z0, e0), a)(nokta)
    U, RY = go.durum(c, ag, al(k['p']), al(k['T']), al(k['uz']), al(k['ur']), al(k['Y']))
    c.set_mu_t(np.ascontiguousarray(al(k['mu_t'])))
    return U, RY


def oge_dengesi(d):
    g = go.cantera_gaz(MEK)
    A = np.array([[g.atomic_weight(e) * g.n_atoms(s, e) / g.molecular_weights[s] for s in range(g.n_species)] for e in range(g.n_elements)])
    gir, cik = A @ d['flux_in'][4:], A @ (d['flux_out'] + d['flux_wall'])[4:]
    return {g.element_name(k): float(cik[k] / gir[k] - 1) for k in range(g.n_elements) if gir[k] > 1e-12}


def kamara_ort(z, q):
    """z: boğazdan (m). −0,28 … −0,02 arasında boyca ortalama."""
    x = np.linspace(-0.28, -0.02, 261)
    return float(np.mean(np.interp(x, z, q)))


def olc(ag, d):
    """Koşu içi izleme: kamara ortalama akısı, son sensördeki basınç, dengeler."""
    z = ag.zc[:, 0] - Z_BOGAZ
    return dict(q_ort_MW_m2=kamara_ort(z, d['wall']['q_W_m2']) / 1e6, p_son_bar=float(np.interp(-0.0278, z, d['wall']['p_Pa'])) / 1e5,
                kutle=float((d['flux_out'][0] + d['flux_wall'][0]) / d['flux_in'][0] - 1), oge=max(oge_dengesi(d).values(), key=abs))


def degerlendir(ag, c, U, RY, d, izlem):
    w = c.primitives(U, RY)
    k, _ = go.mekanizma(MEK)
    z = ag.zc[:, 0] - Z_BOGAZ
    q, pw = d['wall']['q_W_m2'] / 1e6, d['wall']['p_Pa'] / 1e5
    kt = DENEY['kor_test']
    zk = np.array(kt['z_bogazdan_m'])
    Q = np.array(list(kt['q_MW_m2'].values()))
    ic = (zk >= -0.28) & (zk <= -0.02)
    qz = np.interp(zk, z, q)
    zarf = (qz >= Q.min(axis=0)) & (qz <= Q.max(axis=0))
    di, db = DENEY['duvar_isi_akisi'], DENEY['duvar_basinci']
    zp, pp = np.array(db['z_bogazdan_m']), np.array(db['p_bar'])
    p_c = np.interp(zp, z, pw)
    tau = np.abs(d['wall']['tau_Pa'])
    yplus = []
    for i in range(ag.ni):
        Yw, Tw, pi = np.ascontiguousarray(w['Y'][i, -1]), float(d['wall']['T_K'][i]), float(d['wall']['p_Pa'][i])
        rho = pi / (k.gas_constant(Yw) * Tw)
        yplus.append(np.sqrt(tau[i] * rho) / k.transport(Tw, pi, Yw)[0] * (duvar_yaricapi(ag.zc[i, 0]) - ag.rc[i, -1]))
    kam = z < -0.012
    son = [s for s in izlem if s['adim'] >= izlem[-1]['adim'] - 0.2 * (izlem[-1]['adim'] - izlem[0]['adim'])]
    deg = lambda a: float((max(s[a] for s in son) - min(s[a] for s in son)) / abs(son[-1][a]))
    ters = np.flatnonzero(w['uz'][:, -3] < 0)
    return w, dict(
        S1=abs(izlem[-1]['kutle']), S2=abs(izlem[-1]['oge']), S3=max(deg('q_ort_MW_m2'), deg('p_son_bar')) if len(son) > 2 else None,
        S5=float(np.median(np.array(yplus)[kam])), F1=float(zarf[ic].mean()),
        F2=kamara_ort(z, q) / kamara_ort(np.array(di['z_bogazdan_m']), np.array(di['q_MW_m2'])), F3=float(p_c[-1]),
        F4=float(np.abs(p_c / p_c[-1] - pp / pp[-1])[1:].max()), q_ort_MW_m2=kamara_ort(z, q), T_en_yuksek_K=float(w['T'].max()),
        geri_donus_boyu_mm=float(1e3 * ag.Z[ters[-1] + 1, 0]) if len(ters) else 0.0,
        z_bogazdan_m=np.round(z, 5).tolist(), q_MW_m2=np.round(q, 4).tolist(), p_bar=np.round(pw, 4).tolist())


def ciz(ag, w, s, dosya, baslik):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    _, adlar = go.mekanizma(MEK)
    fig, eks = plt.subplots(5, 1, figsize=(11, 14), constrained_layout=True)
    Zm, Rm = 1e3 * (ag.Z - Z_BOGAZ), 1e3 * ag.R
    for e, (alan, ad, harita) in zip(eks[:3], ((w['T'], 'T (K)', 'inferno'), (w['Y'][..., adlar.index('O2')], 'Y O₂', 'viridis'),
                                               (w['Y'][..., adlar.index('CH4')], 'Y CH₄', 'cividis'))):
        fig.colorbar(e.pcolormesh(Zm, Rm, alan, cmap=harita), ax=e, label=ad)
        e.set_ylabel('r (mm)')
    eks[0].set_title(baslik)
    kt = DENEY['kor_test']
    for e, alan, deney, y, ad in ((eks[3], 'q_MW_m2', DENEY['duvar_isi_akisi'], 'q_MW_m2', 'duvar ısı akısı (MW/m²)'),
                                  (eks[4], 'p_bar', DENEY['duvar_basinci'], 'p_bar', 'duvar basıncı (bar)')):
        K = np.array(list(kt[alan].values()))
        e.fill_between(1e3 * np.array(kt['z_bogazdan_m']), K.min(axis=0), K.max(axis=0), color='0.85', label='kör test, 8 kod (en küçük – en büyük)')
        e.plot(1e3 * np.array(deney['z_bogazdan_m']), deney[y], 'ks', ms=3.5, label='deney (şekilden okundu)')
        e.plot(1e3 * np.array(s['z_bogazdan_m']), s[y], color='#b03a2e', lw=1.8, label='HRMA 2B')
        e.set_ylabel(ad)
        e.legend(frameon=False, fontsize=9)
    eks[3].set_ylim(0, 14)
    eks[4].set_ylim(14, 20)
    eks[4].set_xlabel('boğazdan uzaklık (mm)')
    fig.savefig(dosya, dpi=120)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('cikti')
    p.add_argument('--nz', type=int, default=48)
    p.add_argument('--nr', type=int, default=32)
    p.add_argument('--pr', type=float, default=0.9)
    p.add_argument('--sure', type=float, default=280.0)
    p.add_argument('--cfl', type=float, default=0.8)
    p.add_argument('--dilim', type=int, default=250)
    p.add_argument('--is', type=int, default=2, dest='is_parcacigi')
    p.add_argument('--kaynak')
    p.add_argument('--onkosulsuz', action='store_true', help='ön koşulsuz: duvar dibi adımı ses hızıyla sınırlı, basınç dalgası sönmüyor')
    p.add_argument('--pf', type=float, default=1.0, help='U_r alt sınırı / U_ref')
    p.add_argument('--rampa', type=int, default=1500)
    p.add_argument('--kapama', type=int, default=0, help='ilk N dilimde alanı giren/çıkan debi oranıyla ölçekle '
                   '(boğulmuş akışta p ∝ debi; T, u, Y değişmez; dengede çarpan 1 olduğundan sabit noktayı değiştirmez)')
    a = p.parse_args()
    dizin = pathlib.Path(a.cikti)
    dizin.mkdir(parents=True, exist_ok=True)
    ad = f'tum_{a.nz}x{a.nr}_pr{a.pr:g}'
    ag, c = kur(a.nz, a.nr, a.pr)
    c.set_threads(a.is_parcacigi)
    kayit, izlem, adim = dizin / f'{ad}.npz', [], 0
    if kayit.exists():
        k = np.load(kayit)
        U, RY, adim = np.ascontiguousarray(k['U']), np.ascontiguousarray(k['RY']), int(k['adim'])
        c.set_mu_t(np.ascontiguousarray(k['mu_t']))
        izlem = json.loads((dizin / f'{ad}.json').read_text())['izlem']
    elif a.kaynak:
        U, RY = aktar(a.kaynak, ag, c)
    else:
        U, RY = baslangic(ag, c)
    G = (M_O2 + M_CH4) / (np.pi * YARICAP ** 2)
    t0, dilim = time.time(), 0
    while True:
        d = c.steady(U, RY, a.dilim, cfl=a.cfl, cfl_start=0.05, ramp_steps=a.rampa, step_offset=adim, jacobian_interval=5,
                     precondition=not a.onkosulsuz, precond_factor=a.pf,
                     freeze_diffusion=True, rho_scale=G / Z_BOGAZ, energy_scale=G / Z_BOGAZ * 1.0e7)
        U, RY, adim, dilim = d['U'], d['rhoY'], adim + d['steps'], dilim + 1
        izlem.append(dict(adim=adim, **olc(ag, d), kalinti=[float(d[k][-1]) for k in ('rho_residual', 'energy_residual', 'species_residual')],
                          sinirlanan=int(d['limited_cells']), en_negatif_Y=float(d['lowest_y'])))
        w, s = degerlendir(ag, c, U, RY, d, izlem)
        s.update(nz=a.nz, nr=a.nr, Pr_t=a.pr, adim=adim, sure_s=time.time() - t0, izlem=izlem)
        np.savez(kayit, U=U, RY=RY, adim=adim, Z=ag.Z, R=ag.R, zc=ag.zc, rc=ag.rc, mu_t=d['mu_t'], **w)
        (dizin / f'{ad}.json').write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding='utf-8')
        i = izlem[-1]
        print(adim, round(s['sure_s']), [f'{x:.1e}' for x in i['kalinti']], f"q {i['q_ort_MW_m2']:.2f} p {i['p_son_bar']:.2f} T {s['T_en_yuksek_K']:.0f} "
              f"küt {i['kutle']:+.1e} öğe {i['oge']:+.1e} S3 {s['S3']} F1 {s['F1']:.2f} F2 {s['F2']:.2f} F4 {s['F4']:.3f} y+ {s['S5']:.2f} sın {i['sinirlanan']}", flush=True)
        if s['sure_s'] > a.sure:
            break
        if dilim <= a.kapama:
            carpan = 1.0 + 0.5 * (1.0 / (1.0 + i['kutle']) - 1.0)
            U, RY = U * carpan, RY * carpan
    ciz(ag, w, s, dizin / f'{ad}.png', f"TUM tek eleman GCH₄/GOX, HRMA 2B {a.nz}×{a.nr}, Pr_t = Sc_t = {a.pr:g}")


if __name__ == '__main__':
    main()

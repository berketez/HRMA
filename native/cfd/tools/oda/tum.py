#!/usr/bin/env python3
"""TUM tek eleman GCH4/GOX kamarası, karışım sınırlı düzeyde (KABUL O12–O14).

Vaka verisi ``data/cfd_reaktif/deney/tum_tek_eleman.json`` (A19 kulvarı sayısallaştırdı;
tepkimeli çözüm ``native/cfd/tools/yanma/tum_tek_eleman.py``). Burada kimya yoktur: ürünün
kendi yolu (ısı bölgesi 6 orifis çapı, SST-2003m, ayrıca çözülen Z). Kare kesit eşit alanlı daireye çevrilir
(aynı kabul), boğaz da öyle; duvar sıcaklığı deneyden; enjektör yüzü ve boru ucu kayma/adyabatik.

    python tum.py ÇIKTI_DİZİNİ [--duzey kaba|orta] [--sure 280] [--sc 0.9]
"""
import argparse
import json
import pathlib
import sys

import numpy as np

KOK = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(KOK))
from hrma.cfd import chamber_core as cc                          # noqa: E402
from hrma.cfd import chamber_grid as cg                          # noqa: E402

D = json.loads((KOK / 'data/cfd_reaktif/deney/tum_tek_eleman.json').read_text(encoding='utf-8'))
MM = 1e-3
YARICAP = 12 * MM / np.sqrt(np.pi)
Z_KAMARA, Z_BOGAZ, Z_SON = 0.290, 0.300, 0.310
R_O2, R_ET, R_CH4 = 2.0 * MM, 2.5 * MM, 3.0 * MM
RU = 8314.462618
P_TAHMIN = 18.5e5                        # Pa; gazın denge durumu ve giriş yoğunluğu için


def duvar(z):
    h = np.interp(z, [0, Z_KAMARA, Z_BOGAZ, Z_SON], [12.0, 12.0, 4.8, 8.0]) * MM
    return np.sqrt(h * 12 * MM / np.pi)


def gaz():
    """Genel O/F'de denge gazı: RocketCEA, gaz CH4 / gaz O2 kartları."""
    from rocketcea.cea_obj import CEA_Obj
    i = D['isletim']
    of = i['gox_kg_s'] / i['gch4_kg_s']
    c = CEA_Obj(oxName='GOX', fuelName='GCH4')
    p = P_TAHMIN / 6894.757293
    W, g = c.get_Chamber_MolWt_gamma(Pc=p, MR=of, eps=2.0)
    T = c.get_Tcomb(Pc=p, MR=of) / 1.8
    from hrma.cfd.gas_transport import resolve_gas_transport
    t = resolve_gas_transport(gamma=g, T_ref=T, molecular_weight=W)
    return cc.ChamberGas(g, RU / W, T, P_TAHMIN, of, t.viscosity(T), t.viscosity_exponent, t.prandtl), c


def kur(duzey='kaba', schmidt=0.9, d1=2.0e-6):
    k, _ = gaz()
    i = D['isletim']
    b = []
    for ad, m, T, W, a, c in (('oxidizer', i['gox_kg_s'], i['gox_K'], 31.998, 0.0, R_O2),
                              ('fuel', i['gch4_kg_s'], i['gch4_K'], 16.043, R_ET, R_CH4)):
        rho = P_TAHMIN * W / (RU * T)
        b.append(cg.Band(ad, 0.5 * (a + c), m, m / (rho * np.pi * (c * c - a * a)), c - a, 1, a, c))
    V_O2 = b[0].v_axial_m_s                       # ısı bölgesi: 6 orifis çapı (üründeki kural)
    s = {'kaba': 1.0, 'orta': 1.0 / 1.5}[duzey]
    r = [np.linspace(0, R_O2, int(round(6 / s)) + 1), np.linspace(R_O2, R_ET, int(round(3 / s)) + 1)[1:],
         np.linspace(R_ET, R_CH4, int(round(3 / s)) + 1)[1:]]
    L = YARICAP - R_CH4
    h, n = s * 0.35 * MM, cg._count_for(L, s * d1, 1 + 0.35 * s, s * 0.35 * MM)
    boy = np.minimum(s * d1 * (1 + 0.35 * s) ** np.arange(n), h)
    r.append(R_CH4 + np.cumsum((boy * L / boy.sum())[::-1]))
    kenar = np.concatenate(r)
    kenar[-1] = YARICAP
    z = cg.axial_nodes(Z_SON, [(0.0, s * 0.6 * MM, 0.10), (Z_BOGAZ, s * 0.8 * MM, 0.10)], s * 7 * MM,
                       lambda x: np.where(x > Z_KAMARA - 2 * MM, s * 0.8 * MM, 1.0))
    g = cg.build_grid(z, duvar(z), kenar)
    zc = g.z_centers[:, -1]
    t = D['duvar_sicakligi']
    akis = cc.ChamberFlow(g, k, b, heat_time=6 * 2 * R_O2 / V_O2, schmidt=schmidt,
                          isothermal_wall=np.interp(zc, t['z_yuzden_m'], t['T_K']))
    return akis


def ort(z, q, a=-0.28, b=-0.02):
    x = np.linspace(a, b, 261)
    return float(np.mean(np.interp(x, z, q)))


def degerlendir(akis):
    from scipy.stats import spearmanr
    g, w, d = akis.g, akis.primitives(), akis.last
    z = g.z_centers[:, -1] - Z_BOGAZ
    q, p = d['wall']['q_W_m2'] / 1e6, d['wall']['p_Pa'] / 1e5
    e, b, kt = D['duvar_isi_akisi'], D['duvar_basinci'], D['kor_test']
    zq, qe = np.array(e['z_bogazdan_m']), np.array(e['q_MW_m2'])
    zp, pe = np.array(b['z_bogazdan_m']), np.array(b['p_bar'])
    ic = (zq > -0.28) & (zq < -0.02)
    ph = np.interp(zp, z, p)
    tau = np.abs(d['wall']['tau_Pa'])
    Tw = d['wall']['T_K']
    rho = d['wall']['p_Pa'] / (akis.gas.R * Tw)
    y1 = 0.5 * (g.R[1:, -1] + g.R[:-1, -1]) - g.r_centers[:, -1]
    yp = np.sqrt(tau * rho) * y1 / akis.gas.viscosity(Tw)
    ters = np.flatnonzero((w['uz'] < 0).any(axis=1) & (g.z_centers[:, 0] < 0.2))
    zk, Q = np.array(kt['z_bogazdan_m']), np.array(list(kt['q_MW_m2'].values()))
    qz = np.interp(zk, z, q)
    m = (zk >= -0.28) & (zk <= -0.02)
    return dict(
        O12=float(np.abs(ph / ph[-1] - pe / pe[-1])[1:].max()), O13=float(ph[-1]),
        O14_oran=ort(z, q) / ort(zq, qe), O14_sira=float(spearmanr(np.interp(zq[ic], z, q), qe[ic]).statistic),
        zarf_payi=float(((qz >= Q.min(axis=0)) & (qz <= Q.max(axis=0)))[m].mean()),
        q_ort_MW_m2=ort(z, q), q_deney_ort_MW_m2=ort(zq, qe), y_arti=float(np.median(yp[z < -0.012])),
        geri_donus_boyu_mm=float(1e3 * g.Z[ters[-1] + 1, 0]) if len(ters) else 0.0,
        kutle=akis.balance()['mass'], Z=akis.balance()['Z'], kalinti=akis.log[-1].get('residual'),
        yakinsadi=akis.converged, adim=akis.steps, ag=[g.ni, g.nj], Pr_t_Sc_t=akis.schmidt,
        z_bogazdan_m=np.round(z, 5).tolist(), q_MW_m2=np.round(q, 4).tolist(), p_bar=np.round(p, 4).tolist())


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cikti')
    ap.add_argument('--duzey', default='kaba')
    ap.add_argument('--sure', type=float, default=280.0)
    ap.add_argument('--sc', type=float, default=0.9)
    a = ap.parse_args()
    k = kur(a.duzey, a.sc)
    print(k.g.ni, k.g.nj, 'T_c', k.gas.T_c, 'Z_t', k.gas.Z_t, 'T_giriş', np.unique(np.round(k.Tin, 1)), flush=True)
    k.start()
    try:
        k.run(seconds=a.sure)
    except FloatingPointError as h:
        print('DURDU:', h)
    for x in k.log[::max(1, len(k.log) // 25)]:
        print({q: (float('%.2e' % v) if isinstance(v, float) else v) for q, v in x.items()})
    s = degerlendir(k)
    print({q: v for q, v in s.items() if not isinstance(v, list) or q == 'ag'})
    dz = pathlib.Path(a.cikti)
    dz.mkdir(parents=True, exist_ok=True)
    ad = f'tum_{a.duzey}_sc{a.sc:g}'
    (dz / f'{ad}.json').write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding='utf-8')
    w = k.primitives()
    np.savez_compressed(dz / f'{ad}.npz', Zg=k.g.Z, Rg=k.g.R, U=k.U, RY=k.RY, k=k.sst.k, w=k.sst.w,
                        Z=k.Z_of(w['Y']), **{q: w[q] for q in ('uz', 'ur', 'p', 'T', 'rho')})

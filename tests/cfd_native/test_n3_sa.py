# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · Spalart–Allmaras: duvar uzaklığı, üretilmiş çözüm, kaynak bekçisi.

ÖLÇÜTLER: ``native/cfd/tools/ns3d/KABUL_NS3D.md`` (koşumdan önce yazıldı).
Model sabitleri bu dosyada BAĞIMSIZ yazılır (Allmaras, Johnson & Spalart,
ICCFD7-1902, 2012, §2.1 ve Denk. 9, 11, 12) — çekirdeğin sabitlerini okumaz.
"""

from __future__ import annotations

import math
import pathlib

import pytest

from tests.cfd_native.test_e3_ortak import YAPILAR, olcum

T1_UZAKLIK = 1e-12
T3_BIRINCI = 0.9
T3_IKINCI = 1.8

KOK = pathlib.Path(__file__).resolve().parents[2]


# --- T1: duvar uzaklığı ⟷ kaba kuvvet -----------------------------------------

def _ucgen_uzakligi(P, U):
    """P (n, 3) noktalarının U (m, 3, 3) üçgenlerine en küçük mesafesi; kaba
    kuvvet, ağırlık (barisentrik) koordinatlarıyla — çekirdekten ayrı formül."""
    import numpy as np
    en = np.full(len(P), np.inf)
    A, B, C = U[:, 0], U[:, 1], U[:, 2]
    e0, e1 = B - A, C - A
    d00, d01, d11 = (np.sum(a * b, -1) for a, b in ((e0, e0), (e0, e1), (e1, e1)))
    det = d00 * d11 - d01 ** 2
    for q, p in enumerate(P):
        v = p - A
        d20, d21 = np.sum(v * e0, -1), np.sum(v * e1, -1)
        b = (d11 * d20 - d01 * d21) / det
        c = (d00 * d21 - d01 * d20) / det
        ic = (b >= 0) & (c >= 0) & (b + c <= 1)
        dik = v - b[:, None] * e0 - c[:, None] * e1
        m = np.where(ic, np.linalg.norm(dik, axis=-1), np.inf)
        for X, Y in ((A, B), (B, C), (C, A)):
            t = np.clip(np.sum((p - X) * (Y - X), -1) / np.sum((Y - X) ** 2, -1), 0, 1)
            m = np.minimum(m, np.linalg.norm(p - X - t[:, None] * (Y - X), axis=-1))
        en[q] = m.min()
    return en


def _duvar_ucgenleri(a):
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    out = []
    for p in a['patches']:
        if not p['kind'].startswith('noslip'):
            continue
        x = a['blocks'][p['block']]['nodes']
        d = o.YUZLER.index(p['face']) // 2
        y = np.take(x, x.shape[d] - 1 if p['face'][1] == '+' else 0, axis=d)
        (u0, u1), (v0, v1) = p['range']
        y = y[u0:u1 + 1, v0:v1 + 1]
        k = [y[:-1, :-1], y[1:, :-1], y[1:, 1:], y[:-1, 1:]]
        orta = sum(k) / 4
        for m in range(4):
            out.append(np.stack([k[m], k[(m + 1) % 4], orta], -2).reshape(-1, 3, 3))
    T = np.concatenate(out)
    for f in a['interfaces']:
        if f.get('rotation_deg', 0.0) != 0.0:
            t = np.radians(f['rotation_deg'])
            Q = np.array([[1, 0, 0], [0, np.cos(t), -np.sin(t)], [0, np.sin(t), np.cos(t)]])
            T = np.concatenate([T, T @ Q.T, T @ Q])
            break
    return T


def olc_uzaklik():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_n3_viskoz import VISK_BUYUK, _duvarli_dilim, cekirdek
    s = {}
    oh = o.lule_oh(12, 4, 3)
    for p in oh['patches']:
        if p['name'] == 'duvar':
            p.update(kind='noslip_adiabatic')
    # Duvarı yalnız iç yüzün ilk k sırasında olan dilim: son k sıralarına en yakın
    # duvar KOMŞU dilimdedir (dönük periyodik kopya aranmazsa burada yakalanır).
    serit = _duvarli_dilim((6, 5, 4), True)
    ic_ = next(p for p in serit['patches'] if p['face'] == 'j-')
    for p in serit['patches']:
        if p['face'] == 'j+':
            p.update(kind='slip_wall', params={})
    ic_['range'] = [[0, 6], [0, 1]]
    serit['patches'].append(o.yama('kaygan', 'slip_wall', 0, (6, 5, 4), 'j-', [[0, 6], [1, 4]]))
    for ad, a in (('oh_lule', oh), ('dilim', _duvarli_dilim((6, 5, 4), True)),
                  ('serit', serit)):
        c = cekirdek(a, dict(VISK_BUYUK, turbulent=True), dict(gamma=1.4, R=287.05))
        T = _duvar_ucgenleri(a)
        hata = 0.0
        for b in range(len(a['blocks'])):
            P = np.moveaxis(c.centres(b), 0, -1).reshape(-1, 3)
            d = c.wall_distance(b).reshape(-1)
            t = _ucgen_uzakligi(P, T)
            hata = max(hata, float(np.max(np.abs(d - t) / t)))
        s[ad] = hata
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_duvar_uzakligi_kaba_kuvvetle(cfg):
    s = olcum(cfg, 'test_n3_sa', 'olc_uzaklik')
    print(f'BİLGİ {s}')
    assert max(s.values()) <= T1_UZAKLIK


# --- T3: SA üretilmiş çözümü ----------------------------------------------------

def _sa_denklemi(x, rho, u, mu, nt, omega):
    """Kararlı SA denkleminin kaynağı (sympy); d = y + 1. S̃'nin iki dalı da
    (Denk. 11, 12) yazılıdır: bu alanda S̄ < −c_v2 Ω olan bölge vardır."""
    import sympy as sp
    Q = sp.Rational
    cb1, sig, cb2, kap = Q('0.1355'), Q(2, 3), Q('0.622'), Q('0.41')
    cw2, cw3, cv1 = Q('0.3'), 2, Q('7.1')
    cw1 = cb1 / kap ** 2 + (1 + cb2) / sig
    d = x[1] + 1
    chi = rho * nt / mu
    fv1 = chi ** 3 / (chi ** 3 + cv1 ** 3)
    fv2 = 1 - chi / (1 + chi * fv1)
    cv2, cv3 = Q('0.7'), Q('0.9')
    Sb = nt * fv2 / (kap * d) ** 2
    S = sp.Piecewise(
        (omega + Sb, Sb >= -cv2 * omega),
        (omega + omega * (cv2 ** 2 * omega + cv3 * Sb) / ((cv3 - 2 * cv2) * omega - Sb), True))
    r = sp.Min(nt / (S * (kap * d) ** 2), 10)
    g = r + cw2 * (r ** 6 - r)
    fw = g * ((1 + cw3 ** 6) / (g ** 6 + cw3 ** 6)) ** Q(1, 6)
    P, D = cb1 * S * nt, cw1 * fw * (nt / d) ** 2
    dn = [sp.diff(nt, q) for q in x]
    gam = mu + rho * nt
    yay = sum(sp.diff(gam * a, q) for a, q in zip(dn, x)) / sig
    tas = sum(sp.diff(rho * v * nt, q) for v, q in zip(u, x))
    cap = sum(sp.diff(rho, q) * a for a, q in zip(dn, x))
    return tas - (rho * (P - D) + yay + cb2 / sig * rho * sum(a * a for a in dn)
                  - gam / rho * cap / sig)


def _uzak_duvarli(a):
    """Ağa kopuk ikinci blok ekler: alt düzlemi y = −1'de geniş kaymaz duvar.
    Birinci bloğun her noktasında duvar uzaklığı tam y + 1'dir."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    xi = o.izgara_dugumleri((2, 2, 2))
    y = np.stack([20 * xi[..., 0] - 10, -1.0 - 0.5 * xi[..., 1], 20 * xi[..., 2] - 10], -1)
    y = np.ascontiguousarray(y[:, ::-1])          # sağ elli: j yukarı
    n = (2, 2, 2)
    a['blocks'].append(dict(name='duvar', nodes=y))
    for yz in o.YUZLER:
        a['patches'].append(o.yama('duvar_' + yz,
                                   'noslip_adiabatic' if yz == 'j+' else 'slip_wall', 1, n, yz))
    return a


def sa_vakasi(sema):
    from tests.cfd_native import test_n3_viskoz as v
    import sympy as sp

    def nt(x):
        return sp.Rational(3, 20) + sp.Rational(1, 25) * sp.sin(
            sp.Rational(7, 5) * x[0] + sp.Rational(6, 5) * x[1] + x[2] - sp.Rational(3, 5))
    vis = dict(v.MU_SUTH, turbulent=True, sa_scheme=sema, ag=_uzak_duvarli)
    c = v.uretilmis(v.MU_SUTH, dict(nt=nt, cv1=sp.Rational('7.1'), denklem=_sa_denklemi))
    return vis, c


def olc_sa_uretilmis(aglar=(6, 12, 24)):
    from tests.cfd_native.test_n3_viskoz import uretilmis_kos
    s = {}
    for sema in ('upwind1', 'muscl2'):
        vis, c = sa_vakasi(sema)
        s[sema] = [uretilmis_kos(m, vis, c, tol=1e-9) for m in aglar]
    return s


def test_sa_uretilmis_cozum():
    from tests.cfd_native.test_n3_viskoz import mertebeler
    s = olcum('ref', 'test_n3_sa', 'olc_sa_uretilmis')
    p = {k: mertebeler(v, 'L2') for k, v in s.items()}
    print(f'BİLGİ mertebe (ρ, u, v, w, p, ν̃) {p}\nBİLGİ {s}')
    assert all(q['neden'] == 'converged' for v in s.values() for q in v)
    assert p['upwind1'][-1][5] >= T3_BIRINCI
    assert p['muscl2'][-1][5] >= T3_IKINCI


# --- yukarı akış: taşınımın yönü ------------------------------------------------

def olc_yukari_akis():
    """Düzgün akımda ν̃ = a + b x²: R(+u) + R(−u) − 2R(0) yalnız taşınımın sayısal
    yayınımıdır; yukarı akışta +2ρubΔx, aşağı akışta tersi. (Üretilmiş çözüm yönü
    görmez: iki yön de birinci mertebedir — ters mutasyon bunu gösterdi.)"""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native import test_n3_viskoz as v
    n = (8, 3, 3)
    xc, _ = v.genis_alan(n, lambda xi: xi)
    a = _uzak_duvarli(o.tek_blok(o.izgara_dugumleri(n), o.hepsi('external')))
    c = v.cekirdek(a, dict(v.MU_SABIT, turbulent=True))
    nt = 0.1 + 0.05 * xc[0] ** 2
    ic = (slice(None),) + (slice(2, -2),) * 3
    R = {}
    for u in (0.3, -0.3, 0.0):
        z = 0.0 * nt
        W = np.stack([z + 1.0, z + u, z, z, z + 1.0])
        v.disari_ver(c, a, W, xc, nt)
        d = np.zeros((6, 2, 2, 2))
        d[0], d[4] = 1.0, 2.5
        U = np.concatenate([o.cons(W[ic], 1.4), nt[None][ic]])
        R[u] = c.viscous_residual([np.ascontiguousarray(U), d])[0][5]
    yay = R[0.3] + R[-0.3] - 2.0 * R[0.0]
    return dict(oran=float(np.min(yay) / (2 * 0.3 * 0.05 / 8)),
                oran_maks=float(np.max(yay) / (2 * 0.3 * 0.05 / 8)))


def test_sa_tasinimi_yukari_akis():
    s = olcum('ref', 'test_n3_sa', 'olc_yukari_akis')
    print(f'BİLGİ {s}')
    assert abs(s['oran'] - 1.0) <= 1e-9 and abs(s['oran_maks'] - 1.0) <= 1e-9


# --- T2: formül kopyası yok -----------------------------------------------------

def test_sa_formulu_2b_basligindan_cagrilir():
    k = (KOK / 'native/cfd/src/e3_sa.hpp').read_text(encoding='utf-8')
    v = (KOK / 'native/cfd/src/e3_viscous.hpp').read_text(encoding='utf-8')
    for ad in ('viscous::sa_source(', 'viscous::sa_diffusion_coefficient(', 'viscous::sa_minmod('):
        assert ad in k, ad
    assert 'viscous::sa_eddy_viscosity(' in v and 'gas.conductivity(' in v
    for sabit in ('0.1355', '0.622', '0.41', '7.1', 'cw1 ='):
        assert sabit not in k and sabit not in v, sabit

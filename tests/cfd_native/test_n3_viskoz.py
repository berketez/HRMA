# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · viskoz pay: gradyan, gerilme, duvar, üretilmiş çözüm, boru.

ÖLÇÜTLER: ``native/cfd/tools/ns3d/KABUL_NS3D.md`` (koşumdan önce yazıldı).
Ölçümler alt süreçte koşar (``olcum``); her işlev bir sözlük döndürür.
Çekirdek: ``native/cfd/src/e3_viscous.hpp``, bağlama ``ns3.NavierStokes3D``.
"""

from __future__ import annotations

import math

import pytest

from tests.cfd_native.test_e3_ortak import YAPILAR, olcum

V1_DOGRUSAL = 1e-12
V2_SERBEST = 1e-13
V3_MERTEBE = 1.9
V4_DONME = 1e-11
V5_BOLME = 1e-11
V6_KORUNUM = 1e-12
P1_MERTEBE = 1.9
P2_BORU = 0.01

#: Boyutsuz sınama gazı: R = 1, γ = 1,4, değişken viskozite (Sutherland biçimi;
#: katsayılar sınama değeridir, bir gazın verisi değil).
GAZ = dict(gamma=1.4, R=1.0)
MU_SUTH = dict(law='sutherland', mu_ref=0.02, T_ref=1.0, S=0.4, prandtl=0.72)
MU_SABIT = dict(law='power', mu_ref=0.02, T_ref=1.0, exponent=0.0, prandtl=0.72)


def cekirdek(a, viskoz, gaz=GAZ, **k):
    import hrma_cfd_native as m
    return m.ns3.NavierStokes3D(a, **gaz, viscous=viskoz, **k)


def genis_alan(n, esleme):
    """İki hayalet katmanlı bükülmüş ağın gerçek ağırlık merkezleri (3, …) ve düğümleri."""
    import numpy as np
    ek = [np.arange(-2, m + 3) / m for m in n]
    x = esleme(np.stack(np.meshgrid(*ek, indexing='ij'), -1))
    return np.moveaxis(agirlik_merkezi(x), -1, 0), x


def agirlik_merkezi(x):
    """Üç doğrusal hücrenin ∫x dV/∫dV'si, 3×3×3 Gauss (çekirdek 2×2×2 kullanır)."""
    import itertools

    import numpy as np
    t = np.array([0.5 - math.sqrt(0.15), 0.5, 0.5 + math.sqrt(0.15)])
    w = np.array([5.0, 8.0, 5.0]) / 18.0
    n = [s - 1 for s in x.shape[:3]]
    kose = {q: x[q[0]:n[0] + q[0], q[1]:n[1] + q[1], q[2]:n[2] + q[2]]
            for q in itertools.product((0, 1), repeat=3)}
    pay, hacim = 0.0, 0.0
    for i, j, k in itertools.product(range(3), repeat=3):
        s = (t[i], t[j], t[k])
        N = {q: np.prod([s[m] if q[m] else 1 - s[m] for m in range(3)]) for q in kose}
        X = sum(N[q] * v for q, v in kose.items())
        e = []
        for d in range(3):
            e.append(sum((1.0 if q[d] else -1.0)
                         * np.prod([(s[m] if q[m] else 1 - s[m]) for m in range(3) if m != d])
                         * v for q, v in kose.items()))
        J = np.sum(e[0] * np.cross(e[1], e[2]), -1) * w[i] * w[j] * w[k]
        pay = pay + J[..., None] * X
        hacim = hacim + J
    return pay / hacim[..., None]


def disari_ver(s, a, W, xc, nt=None, grad=None):
    """'external' yamaların hayaletleri: W (5, …) ve xc (3, …) iki katman geniş;
    ``grad`` (alan, 3, …) da öyle (yalnız 1. katmanı okunur)."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    ic = slice(2, -2)
    for q, p in enumerate(a['patches']):
        if p['kind'] != 'external':
            continue
        d = o.YUZLER.index(p['face']) // 2
        sec = [1, 0] if p['face'][1] == '-' else [-2, -1]

        def al(A):
            return np.ascontiguousarray(
                np.moveaxis(np.moveaxis(A, d + 1, 1)[:, sec][:, :, ic, ic], 1, -1))
        ek = {}
        if nt is not None:
            ek['nu'] = np.ascontiguousarray(np.moveaxis(al(nt[None])[0], -1, 0))
        if grad is not None:
            g = al(grad.reshape((-1,) + grad.shape[2:]))[..., 0]
            ek['gradient'] = np.ascontiguousarray(g.reshape(grad.shape[:2] + g.shape[1:]))
        s.set_external(q, al(W), np.ascontiguousarray(al(xc)[..., 0]), **ek)


def hayalet_gradyani(n, esleme, viskoz, w, turb):
    """Çekirdeğin KENDİ hücre gradyanı, her yanda bir hücre geniş ağda: 1. hayalet
    katman böylece bir arayüz komşusunun gradyanını taşır (iki katman dolgulu)."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    ek = [np.arange(-3, m + 4) / m for m in n]
    x = esleme(np.stack(np.meshgrid(*ek, indexing='ij'), -1))
    xc = np.moveaxis(agirlik_merkezi(x), -1, 0)
    ic = slice(2, -2)
    a = o.tek_blok(np.ascontiguousarray(x[ic, ic, ic]), o.hepsi('external'))
    if turb:
        a = viskoz['ag'](a)
    s = cekirdek(a, {k: v for k, v in viskoz.items() if k != 'ag'}, limiter='none',
                 reference=dict(rho=1.0, a=1.2, length=1.0))
    W = w(xc)
    disari_ver(s, a, W[:5], xc, W[5] if turb else None)
    T = W[:, ic, ic, ic]
    U = [o.cons(T[:5], 1.4)]
    if turb:
        U = [np.ascontiguousarray(np.concatenate([U[0], (T[0] * T[5])[None]]))]
        for b in a['blocks'][1:]:
            z = np.zeros((6,) + o.hucre(b['nodes']))
            z[0], z[4] = 1.0, 2.5
            U.append(z)
    s.viscous_residual(U)
    g = s.cell_fields(0)['gradient']
    return np.pad(g, [(0, 0), (0, 0)] + [(1, 1)] * 3)


# --- V1, V2, V6: doğrusal alan, serbest akım, korunum --------------------------

def olc_temel():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    n = (6, 5, 7)
    xc, _ = genis_alan(n, o.bukum)
    x = o.izgara_dugumleri(n, o.bukum)
    a = o.tek_blok(x, o.hepsi('external'))
    ic = (slice(None),) + (slice(2, -2),) * 3
    G = np.array([[0.3, -0.2, 0.15], [0.1, 0.25, -0.3], [-0.12, 0.2, 0.18]])
    gT = np.array([0.05, -0.04, 0.03])
    u = 0.3 + np.tensordot(G, xc, 1)
    s = cekirdek(a, MU_SABIT)
    rapor = {}

    # Doğrusal hız + sabit T: τ sabit, kuvvet payı 0; enerji ∇·(τ·u) = τ:∇u.
    T = np.full(u.shape[1:], 1.2)
    p = np.ones_like(T)
    W = np.stack([p / T, *u, p])
    disari_ver(s, a, W, xc)
    r = s.viscous_residual([o.cons(W[ic], 1.4)])[0]
    f = s.cell_fields(0)
    rapor['gradyan'] = float(np.max(np.abs(
        f['gradient'][:3] - G[:, :, None, None, None])) / np.max(np.abs(G)))
    mu = MU_SABIT['mu_ref']
    tau = mu * (G + G.T - 2.0 / 3.0 * np.trace(G) * np.eye(3))
    V = s.volume(0)
    S, _ = o.k_yuzler(x)
    alan = sum(np.linalg.norm(np.take(S[d], range(n[d]), d), axis=-1)
               + np.linalg.norm(np.take(S[d], range(1, n[d] + 1), d), axis=-1)
               for d in range(3))
    olcek = np.max(np.abs(tau)) * alan / V
    rapor['kuvvet'] = float(np.max(np.abs(r[1:4]) / olcek))
    rapor['enerji'] = float(np.max(np.abs(r[4] - np.sum(tau * G)) / (olcek * np.max(np.abs(u)))))
    rapor['kutle'] = float(np.max(np.abs(r[0])))

    # Aynı alan paralelyüzlü hücreli, her yönde GERİLMİŞ ağda: yüz değeri de tam
    # (uzaklık ağırlığı), dolayısıyla enerji de tam.
    afin = np.array([[1.0, 0.3, 0.1], [0.2, 0.9, -0.15], [-0.1, 0.25, 1.1]])

    def egik(xi):
        return (xi + 0.3 * xi ** 2) @ afin.T
    xa, _ = genis_alan(n, egik)
    b = o.tek_blok(o.izgara_dugumleri(n, egik), o.hepsi('external'))
    ua = 0.3 + np.tensordot(G, xa, 1)
    Wa = np.stack([p / T, *ua, p])
    sa = cekirdek(b, MU_SABIT)
    disari_ver(sa, b, Wa, xa)
    ra = sa.viscous_residual([o.cons(Wa[ic], 1.4)])[0]
    rapor['enerji_afin'] = float(np.max(np.abs(ra[4] - np.sum(tau * G)))
                                 / (np.max(olcek) * np.max(np.abs(ua))))

    # Doğrusal T, sabit hız: ısı akısı sabit, net 0; gradyan tam.
    T = 1.2 + np.tensordot(gT, xc, 1)
    W = np.stack([p / T, *(0 * u + 0.4), p])
    disari_ver(s, a, W, xc)
    r = s.viscous_residual([o.cons(W[ic], 1.4)])[0]
    f = s.cell_fields(0)
    rapor['gradyan_T'] = float(np.max(np.abs(f['gradient'][3] - gT[:, None, None, None])) / 0.05)
    k = mu * 3.5 / 0.72
    rapor['isi'] = float(np.max(np.abs(r[4]) / (k * 0.05 * alan / V)))

    # Serbest akım (çarpık ağ): bütün viskoz pay sıfır.
    W = np.stack([p, 0 * p + 0.5, 0 * p - 0.3, 0 * p + 0.2, p])
    disari_ver(s, a, W, xc)
    r = s.viscous_residual([o.cons(W[ic], 1.4)])[0]
    rapor['serbest'] = float(np.max(np.abs(r) / (mu * 0.5 * alan ** 2 / V ** 2 / 36)))

    # Duvar türevi: duvara dik, gerilmiş ağda u ve T'nin ikinci derece çokterimlisi;
    # üç noktalı formül orada tamdır. Boru testinde τ_w'yi kuvvet dengesi belirler,
    # formülü görmez (ters mutasyon bunu gösterdi); bu satır doğrudan bakar.
    xi = o.izgara_dugumleri((3, 6, 3))
    d = o.tek_blok(np.ascontiguousarray(np.stack(
        [xi[..., 0], xi[..., 1] + 0.8 * xi[..., 1] ** 2, xi[..., 2]], -1)), {
            'i-': ('farfield', dict(p=1.0, T=1.0, u=0.1)), 'i+': ('outlet_pressure', dict(p=1.0, T=1.0)),
            'j-': ('noslip_isothermal', dict(T_wall=0.9)), 'j+': ('slip_wall', {}),
            'k-': ('symmetry', {}), 'k+': ('symmetry', {})})
    e = cekirdek(d, MU_SABIT)
    y = e.centres(0)[1]
    ux, Ty = 0.3 * y - 0.05 * y ** 2, 0.9 + 0.2 * y - 0.03 * y ** 2
    e.viscous_residual([o.cons(np.stack([1.0 / Ty, ux, 0 * y, 0 * y, 0 * y + 1.0]), 1.4)])
    q = e.wall(2)
    rapor['duvar_turevi'] = float(max(
        np.max(np.abs(q['shear'][0] / (mu * 0.3) - 1.0)),
        np.max(np.abs(q['q'] / (k * 0.2) - 1.0))))   # sıcak gaz: ısı duvara, q > 0

    # Korunum: karışık alan, izotermal ve adyabatik duvarlı kutu.
    y = {'i-': ('inlet_total', dict(p0=3.0e5, T0=650.0)),
         'i+': ('outlet_pressure', dict(p=1.5e5, T=600.0)),
         'j-': ('noslip_isothermal', dict(T_wall=500.0)), 'j+': ('noslip_adiabatic', {}),
         'k-': ('symmetry', {}), 'k+': ('slip_wall', {})}
    b = o.tek_blok(x, y)
    hava = dict(gamma=1.4, R=287.05)
    c = cekirdek(b, dict(law='sutherland', mu_ref=30.0, T_ref=300.0, S=110.0, prandtl=0.72), hava)
    U = o.karisik_alan(b, hava, mach=0.3, atlama=0.1)
    r = c.residual(U)[0][0]
    V = c.volume(0)
    fl = c.patch_fluxes()
    net = np.array([sum(v['mass'] for v in fl.values())]
                   + [sum(v['momentum'][m] for v in fl.values()) for m in range(3)]
                   + [sum(v['energy'] for v in fl.values())])
    top = np.array([sum(abs(v['mass']) for v in fl.values())]
                   + [sum(np.abs(v['momentum']).max() for v in fl.values())] * 3
                   + [sum(abs(v['energy']) for v in fl.values())])
    rapor['korunum'] = float(np.max(np.abs(np.sum(r * V, axis=(1, 2, 3)) + net) / top))
    q = c.wall(2)
    rapor['adyabatik_q'] = float(np.max(np.abs(c.wall(3)['q'])))
    rapor['izotermal_T'] = float(np.max(np.abs(q['T_wall'] - 500.0)))
    return rapor


@pytest.mark.parametrize('cfg', YAPILAR)
def test_dogrusal_alan_serbest_akim_korunum(cfg):
    s = olcum(cfg, 'test_n3_viskoz', 'olc_temel')
    print(f'BİLGİ {s}')
    for ad in ('gradyan', 'gradyan_T', 'kuvvet', 'enerji_afin', 'isi', 'duvar_turevi'):
        assert s[ad] <= V1_DOGRUSAL, ad
    assert s['kutle'] == 0.0 and s['adyabatik_q'] == 0.0 and s['izotermal_T'] == 0.0
    assert s['serbest'] <= V2_SERBEST
    assert s['korunum'] <= V6_KORUNUM


# --- V4, V5: dönme (x çevresinde) ve blok bölme --------------------------------

VISK_BUYUK = dict(law='sutherland', mu_ref=3.0, T_ref=600.0, S=110.0, prandtl=0.72)


def _duvarli_dilim(n, turb):
    """Halka dilimi: iki duvar (izotermal iç, adyabatik dış), dönük periyodik k."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    return o.halka_dilimi(n, uclar={
        'i-': ('inlet_total', dict(p0=3.0e5, T0=650.0)),
        'i+': ('outlet_pressure', dict(p=1.5e5, T=600.0)),
        'j-': ('noslip_isothermal', dict(T_wall=500.0)),
        'j+': ('noslip_adiabatic', {})}, aci=np.pi / 5)


def karisik(a, turb, tohum=3):
    """Karışık alan; türbülanslıda ρν̃ (negatif hücreler dahil) eklenir."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    hava = dict(gamma=1.4, R=287.05)
    U = o.karisik_alan(a, hava, mach=0.3, atlama=0.1, tohum=tohum)
    if not turb:
        return U
    r = np.random.default_rng(7)
    out = []
    for u in U:
        rnt = VISK_BUYUK['mu_ref'] * r.uniform(-0.5, 60.0, u.shape[1:])
        out.append(np.ascontiguousarray(np.concatenate([u, rnt[None]])))
    return out


def _fark(A, B, nv):
    import numpy as np
    e = 0.0
    for q in range(nv):
        pay = max(float(np.max(np.abs(x[q] - y[q]))) for x, y in zip(A, B))
        payda = max(float(np.max(np.abs(y[q]))) for y in B)
        e = max(e, pay / payda if payda > 0.0 else pay)   # viskoz payın kütlesi tam 0
    return e


def _dondur(U, Q):
    """Hız bileşenlerini Q ile döndürür; skalerler (ρν̃ dahil) aynı kalır."""
    import numpy as np
    out = []
    for u in U:
        v = u.copy()
        v[1:4] = np.tensordot(Q, u[1:4], 1)
        out.append(np.ascontiguousarray(v))
    return out


def olc_donme_bolme():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    hava = dict(gamma=1.4, R=287.05)
    s = {}
    for turb in (False, True):
        ad = 'sa' if turb else 'laminer'
        vis = dict(VISK_BUYUK, turbulent=turb, **({'sa_scheme': 'muscl2'} if turb else {}))
        nv = 6 if turb else 5
        a = _duvarli_dilim((8, 6, 5), turb)
        U = karisik(a, turb)
        R = cekirdek(a, vis, hava).viscous_residual(U)
        Rt = cekirdek(a, vis, hava).residual(U)[0]
        t = 1.234
        Q = np.array([[1, 0, 0], [0, np.cos(t), -np.sin(t)], [0, np.sin(t), np.cos(t)]])
        b = dict(a, blocks=[dict(q, nodes=np.ascontiguousarray(q['nodes'] @ Q.T))
                            for q in a['blocks']])
        s[f'donme_{ad}'] = max(
            _fark(cekirdek(b, vis, hava).residual(_dondur(U, Q))[0], _dondur(Rt, Q), nv),
            _fark(cekirdek(b, vis, hava).viscous_residual(_dondur(U, Q))[:1],
                  _dondur(R, Q), nv) if turb else 0.0)
        # Blok bölme: arayüzsüz (periyodiksiz) kutu, ikinci yarının dizinleri dönük.
        x = o.izgara_dugumleri((8, 5, 6), o.bukum)
        y = {'i-': ('inlet_total', dict(p0=3.0e5, T0=650.0)),
             'i+': ('outlet_pressure', dict(p=1.5e5, T=600.0)),
             'j-': ('noslip_isothermal', dict(T_wall=500.0)), 'j+': ('noslip_adiabatic', {}),
             'k-': ('symmetry', {}), 'k+': ('slip_wall', {})}
        c = o.tek_blok(x, y)
        U = karisik(c, turb)
        tam = cekirdek(c, vis, hava).viscous_residual(U)[0]
        tam_e = cekirdek(c, vis, hava).residual(U)[0][0]
        for d_ad, donus in (('duz', None), ('A', o.DONUS_A), ('B', o.DONUS_B)):
            iki = o.ikiye_bol(c, 4, donus)
            B = o.alan_bol(U[0], 4, donus)
            k = cekirdek(iki, vis, hava)
            s[f'bolme_{ad}_{d_ad}'] = _fark(k.viscous_residual(B), o.alan_bol(tam, 4, donus), nv)
            s[f'bolme_tam_{ad}_{d_ad}'] = _fark(k.residual(B)[0], o.alan_bol(tam_e, 4, donus), nv)
    return s


def olc_simetri():
    """Dönel (u_θ = 0) alanda dilimin k yüzleri: simetri ⟷ dönük periyodik. İki
    yol ayrı kod: biri aynalı kapalı ifade, öteki komşu gradyanı. SA dahil."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    hava = dict(gamma=1.4, R=287.05)
    s = {}
    n, aci = (6, 5, 4), np.pi / 5
    a = _duvarli_dilim(n, True)
    b = dict(a, interfaces=[], patches=a['patches'] + [
        o.yama('k0', 'symmetry', 0, n, 'k-'), o.yama('k1', 'symmetry', 0, n, 'k+')])
    r = np.random.default_rng(11)
    w = r.uniform(-1, 1, (5,) + n[:2] + (1,)) + np.zeros((5,) + n)
    t = aci * (np.arange(n[2]) + 0.5) / n[2]
    p, T = 2.0e5 * (1 + 0.05 * w[0]), 600.0 * (1 + 0.1 * w[1])
    ur = 60.0 * w[2]
    W = np.stack([p / (287.05 * T), 150.0 + 60.0 * w[3], ur * np.cos(t), ur * np.sin(t), p])
    U5 = o.cons(W, 1.4)
    for turb in (False, True):
        U = [U5 if not turb else np.ascontiguousarray(np.concatenate(
            [U5, (3.0 * (20.0 + 15.0 * w[4]))[None]]))]
        vis = dict(VISK_BUYUK, turbulent=turb)
        A, B = (cekirdek(q, vis, hava).viscous_residual(U) for q in (a, b))
        s['sa' if turb else 'laminer'] = _fark(B, A, 6 if turb else 5)
    return s


def test_simetri_periyodik_ozdes():
    s = olcum('ref', 'test_n3_viskoz', 'olc_simetri')
    print(f'BİLGİ {s}')
    assert max(s.values()) <= V4_DONME


def test_donme_ve_blok_bolme():
    s = olcum('ref', 'test_n3_viskoz', 'olc_donme_bolme')
    print(f'BİLGİ {s}')
    for ad, v in s.items():
        assert v <= (V4_DONME if ad.startswith('donme') else V5_BOLME), ad


@pytest.mark.xfail(strict=True, reason='V1 enerji payı: bükülmüş yüzde u·τ·S, yüz ağırlık '
                   'merkezi kaymasından ikinci mertebe hata taşır (ölçüldü 4,9e-4)')
def test_v1_enerji_bukulmus_agda():
    assert olcum('ref', 'test_n3_viskoz', 'olc_temel')['enerji'] <= V1_DOGRUSAL


# --- V3: üretilmiş çözüm --------------------------------------------------------

def uretilmis(viskoz, turb=None):
    """(w(x), kaynak(x)[, ν̃(x)]) sympy'den: sıkıştırılabilir Navier–Stokes,
    τ = μ(∇u + ∇uᵀ − ⅔∇·u), μ(T) Sutherland; T = p/(ρR), R = 1. ``turb``: SA
    sabitleri ve duvar uzaklığı ifadesi verilirse tam bağlı SA denklemi eklenir
    (``test_n3_sa.py``)."""
    import numpy as np
    import sympy as sp
    x = sp.symbols('x y z')
    g = sp.Rational(7, 5)

    def alan(taban, genlik, a, faz):
        return taban + genlik * sp.sin(sum(sp.Rational(str(c)) * q for c, q in zip(a, x))
                                       + sp.Rational(str(faz)))
    q5 = sp.Rational(1, 5)
    rho = alan(1, q5, (0.45, 0.40, 0.30), -0.6)
    u = [alan(sp.Rational(1, 2), sp.Rational(1, 5), (1.30, 1.50, 1.35), -0.5),
         alan(sp.Rational(2, 5), -sp.Rational(4, 25), (1.55, 1.30, 1.45), -0.7),
         alan(sp.Rational(3, 10), sp.Rational(9, 50), (1.35, 1.45, 1.60), -0.6)]
    p = alan(1, sp.Rational(3, 20), (0.90, 0.75, 0.80), -0.7)
    T = p / rho
    m0, T0, S = (sp.Rational(str(viskoz[k])) for k in ('mu_ref', 'T_ref', 'S'))
    mu = m0 * (T / T0) ** sp.Rational(3, 2) * (T0 + S) / (T + S)
    cp = g / (g - 1)
    k = cp * mu / sp.Rational(str(viskoz['prandtl']))
    mt = 0
    fn = [rho, *u, p]
    if turb is not None:
        nt = turb['nt'](x)
        chi = rho * nt / mu
        fv1 = chi ** 3 / (chi ** 3 + turb['cv1'] ** 3)
        mt = rho * nt * fv1
        k = k + cp * mt / sp.Rational(9, 10)
        fn.append(nt)
    D = [[sp.diff(u[a], x[b]) for b in range(3)] for a in range(3)]
    div = sum(D[a][a] for a in range(3))
    me = mu + mt
    tau = [[me * (D[a][b] + D[b][a] - (sp.Rational(2, 3) * div if a == b else 0))
            for b in range(3)] for a in range(3)]
    E = p / (g - 1) + rho * sum(q * q for q in u) / 2
    U = [rho] + [rho * q for q in u] + [E]
    F = [[U[m] * u[d] + (p if m == d + 1 else 0) + (p * u[d] if m == 4 else 0)
          - (tau[m - 1][d] if 1 <= m <= 3 else 0)
          - (sum(u[a] * tau[a][d] for a in range(3)) + k * sp.diff(T, x[d]) if m == 4 else 0)
          for m in range(5)] for d in range(3)]
    Q = [sum(sp.diff(F[d][m], x[d]) for d in range(3)) for m in range(5)]
    if turb is not None:
        w = [D[2][1] - D[1][2], D[0][2] - D[2][0], D[1][0] - D[0][1]]
        Q.append(turb['denklem'](x, rho, u, mu, nt, sp.sqrt(sum(q * q for q in w))))
    fw = sp.lambdify(x, fn, 'numpy', cse=True)
    fs = sp.lambdify(x, Q, 'numpy', cse=True)
    return (lambda c: np.stack([np.broadcast_to(v, c[0].shape) for v in fw(*c)]),
            lambda c: np.stack([np.broadcast_to(v, c[0].shape) for v in fs(*c)]))


def uretilmis_kos(m, viskoz, cozum, tol=1e-9):
    """Bükülmüş kutuda m³ hücre; değişken başına L2 ve L∞ ilkel hata."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    w, kaynak = cozum
    turb = bool(viskoz.get('turbulent'))
    n = (m, m, m)
    xc, _ = genis_alan(n, o.bukum)
    x = o.izgara_dugumleri(n, o.bukum)
    a = o.tek_blok(x, o.hepsi('external'))
    if turb:                               # SA duvar ister: uzakta ayrı bir blok
        a = viskoz['ag'](a)
    s = cekirdek(a, {k: v for k, v in viskoz.items() if k != 'ag'}, limiter='none',
                 reference=dict(rho=1.0, a=math.sqrt(1.4), length=1.0))
    W = w(xc)
    ic = (slice(None),) + (slice(2, -2),) * 3
    disari_ver(s, a, W[:5], xc, W[5] if turb else None,
               hayalet_gradyani(n, o.bukum, viskoz, w, turb))
    xi = xc[ic]
    ek = [np.zeros((6,) + o.hucre(b['nodes'])) for b in a['blocks'][1:]]
    s.set_source([np.ascontiguousarray(kaynak(xi))] + ek)
    tam = W[ic]
    U0 = o.cons(tam[:5], 1.4)
    if turb:
        U0 = np.ascontiguousarray(np.concatenate([U0, (tam[0] * tam[5])[None]]))
    durgun = [q.copy() for q in ek]        # uzaktaki duvar bloğu: durgun gaz, ν̃ = 0
    for q in durgun:
        q[0], q[4] = 1.0, 1.0 / 0.4
    v = s.solve_steady([U0] + durgun, options=dict(
        tol_residual=tol, settle_tol=1e-8, max_steps=100, max_residual_calls=6000))
    U = v['U'][0]
    son = o.prim(U[:5], 1.4)
    if turb:
        son = np.concatenate([son, (U[5] / U[0])[None]])
    e = np.abs(son - tam)
    V = s.volume(0)
    V = V / V.sum()
    return dict(neden=v['reason'], cagri=v['residual_calls'], kalinti=v['residual'],
                L2=[float(q) for q in np.sqrt(np.sum(e ** 2 * V, axis=(1, 2, 3)))],
                Linf=[float(q) for q in np.max(e, axis=(1, 2, 3))])


def olc_uretilmis():
    c = uretilmis(MU_SUTH)
    return [uretilmis_kos(m, MU_SUTH, c) for m in (6, 12, 24, 40)]


def mertebeler(s, ad, r=(2.0, 2.0, 40 / 24)):
    return [[math.log(a / b) / math.log(q) for a, b in zip(k[ad], i[ad])]
            for k, i, q in zip(s, s[1:], r)]


def test_uretilmis_cozum_mertebesi_hiz():
    s = olcum('ref', 'test_n3_viskoz', 'olc_uretilmis')
    p = mertebeler(s, 'L2')
    print(f'BİLGİ mertebe L2 {p}\nBİLGİ mertebe L∞ {mertebeler(s, "Linf")}\nBİLGİ {s}')
    assert all(q['neden'] == 'converged' for q in s)
    assert min(p[-1][1:4]) >= V3_MERTEBE


@pytest.mark.xfail(strict=True, reason='V3: ρ ve p mertebesi 1,8 (Re ~ 25, bütün değişkenleri '
                   'dışarıdan verilen sınır); hata alanı düzgün bir basınç kayması')
def test_uretilmis_cozum_mertebesi_yogunluk_basinc():
    p = mertebeler(olcum('ref', 'test_n3_viskoz', 'olc_uretilmis'), 'L2')
    assert min(p[-1][0], p[-1][4]) >= V3_MERTEBE


def olc_kesme():
    """Kesme hatası: kesin alanda kalıntının iç hücrelerdeki L2'si (ek kanıt)."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    w, k = uretilmis(MU_SUTH)
    s = []
    for m in (12, 24, 48):
        n = (m,) * 3
        xc, _ = genis_alan(n, o.bukum)
        a = o.tek_blok(o.izgara_dugumleri(n, o.bukum), o.hepsi('external'))
        e = cekirdek(a, MU_SUTH, limiter='none')
        W = w(xc)
        disari_ver(e, a, W, xc)
        ic = (slice(None),) + (slice(2, -2),) * 3
        e.set_source([np.ascontiguousarray(k(xc[ic]))])
        r = e.residual([o.cons(W[ic], 1.4)])[0][0][ic]
        s.append([float(q) for q in np.sqrt(np.mean(r ** 2, axis=(1, 2, 3)))])
    return s


def test_kesme_hatasi_ikinci_mertebe():
    s = olcum('ref', 'test_n3_viskoz', 'olc_kesme')
    p = [math.log2(a / b) for a, b in zip(s[-2], s[-1])]
    print(f'BİLGİ mertebe {p} {s}')
    assert min(p) >= V3_MERTEBE - 0.1


# --- P1, P2, P3: Hagen–Poiseuille borusu (tam çevre O-H ağı, silindir) ---------

def boru_agi(nc, nr, ni=2, boy=0.5, duvar=None):
    """Birim yarıçaplı düz boru: ``lule_oh`` kesiti, yarıçap 1; x uçları external."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    a = o.lule_oh(ni, nc, nr)
    z, rw = o.sivi_duvar(ni)
    for b in a['blocks']:
        x = b['nodes'].copy()
        x[..., 1:] /= rw.reshape(-1, 1, 1, 1)
        x[..., 0] = np.linspace(0.0, boy, ni + 1).reshape(-1, 1, 1)
        b['nodes'] = np.ascontiguousarray(x)
    for p in a['patches']:
        if p['name'] in ('giris', 'cikis'):
            p.update(kind='external', params={})
        else:
            p.update(kind='noslip_isothermal', params=dict(T_wall=1.0))
    return a


def boru_kos(nc, nr, U_maks=0.2, q3=0.01):
    """Gövde kuvveti f = 4μU/R² ve düzgün ısı kaynağı ile sürülen boru.

    Kesin çözüm: u = U(1−r²), T = 1 + q‴(1−r²)/(4k), p = 1. Taşınımın akış yönü
    türevi sıfırdır; momentum kaynağı 4μU, enerji kaynağı q‴ − ∇·(τ·u) =
    q‴ + 4μU²(1 − 2r²) (τ_rx u = −2μUr·U(1−r²)).
    """
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    mu = MU_SABIT['mu_ref']
    k = 3.5 * mu / MU_SABIT['prandtl']

    def tam(x):
        r2 = x[..., 1] ** 2 + x[..., 2] ** 2
        T = 1.0 + q3 * (1.0 - r2) / (4.0 * k)
        s = 0.0 * r2
        return np.stack([1.0 / T, U_maks * (1.0 - r2), s, s, s + 1.0])
    a = boru_agi(nc, nr)
    s = cekirdek(a, MU_SABIT, limiter='none',
                 reference=dict(rho=1.0, a=math.sqrt(1.4), length=1.0))
    kaynak, tamlar = [], []
    f = 4.0 * mu * U_maks
    for b, blok in enumerate(a['blocks']):
        c = np.moveaxis(s.centres(b), 0, -1)
        r2 = c[..., 1] ** 2 + c[..., 2] ** 2
        z = 0.0 * r2
        # τ_rx u = −2μU r·U(1−r²); (1/r) d(r τ u)/dr = −4μU²(1 − 2r²)
        kaynak.append(np.ascontiguousarray(np.stack(
            [z, z + f, z, z, q3 + 4.0 * mu * U_maks ** 2 * (1.0 - 2.0 * r2)])))
        tamlar.append(tam(c))
    for q, p in enumerate(a['patches']):
        if p['kind'] != 'external':
            continue
        c = np.moveaxis(s.centres(p['block']), 0, -1)
        uc = c[0] if p['face'] == 'i-' else c[-1]
        h = c[1, ..., 0] - c[0, ..., 0]
        w = tam(uc)
        xg = uc.copy()
        xg[..., 0] += h if p['face'] == 'i+' else -h
        s.set_external(q, np.ascontiguousarray(np.stack([w, w], -1)),
                       np.ascontiguousarray(np.moveaxis(xg, -1, 0)))
    s.set_source(kaynak)
    v = s.solve_steady([o.cons(w, 1.4) for w in tamlar],
                       options=dict(tol_residual=1e-9, settle_tol=1e-8, max_steps=100,
                                    max_residual_calls=6000))
    hata, hT, hacim = 0.0, 0.0, 0.0
    Tm = 0.0
    for b, u in enumerate(v['U']):
        W = o.prim(u, 1.4)
        V = s.volume(b)
        hata += float(np.sum((W[1] - tamlar[b][1]) ** 2 * V))
        T, Tt = W[4] / W[0], tamlar[b][4] / tamlar[b][0]
        hT += float(np.sum((T - Tt) ** 2 * V))
        hacim += float(V.sum())
        Tm = max(Tm, float(T.max()))
    tau, isi, n = 0.0, 0.0, 0
    for q, p in enumerate(a['patches']):
        if p['kind'].startswith('noslip'):
            w = s.wall(q)
            tau += float(np.sum(w['shear'][0]))
            isi += float(np.sum(w['q']))
            n += w['q'].size
    return dict(neden=v['reason'], cagri=v['residual_calls'],
                u_L2=math.sqrt(hata / hacim) / U_maks, T_L2=math.sqrt(hT / hacim) * 4 * k / q3,
                tau=tau / n / (2.0 * mu * U_maks) - 1.0, q=isi / n / (q3 / 2.0) - 1.0,
                T_merkez=(Tm - 1.0) / (q3 / (4.0 * k)) - 1.0)


def olc_boru():
    return [boru_kos(4 * m, 4 * m) for m in (1, 2, 4, 8)]


def test_hagen_poiseuille():
    s = olcum('ref', 'test_n3_viskoz', 'olc_boru')
    p = {ad: [math.log2(a[ad] / b[ad]) for a, b in zip(s, s[1:])] for ad in ('u_L2', 'T_L2')}
    print(f'BİLGİ mertebe {p}\nBİLGİ {s}')
    assert all(q['neden'] == 'converged' for q in s)
    assert p['u_L2'][-1] >= P1_MERTEBE and p['T_L2'][-1] >= P1_MERTEBE
    for ad in ('tau', 'q', 'T_merkez'):
        assert abs(s[-1][ad]) <= P2_BORU, ad

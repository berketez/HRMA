# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · akı, yeniden kurma, sınır, arayüz ve kalıntı.

Ölçütler S1–S4, K1, K2, D6: ``native/cfd/tools/euler3d/KABUL_3B.md``.
Kâhin: ``test_e3_ortak.kahin_kalinti`` (bağımsız NumPy).
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_e3_ortak import HAVA, YAPILAR, olcum

S1_SERBEST = 1e-13
S2_DONME = 1e-11
S3_EKSEN = 1e-12
S4_BOLME = 1e-12
K1_KAHIN = 1e-12
K2_INDIRGEME = 1e-14
D6_KORUNUM = 1e-12

GIRIS = ('inlet_total', dict(p0=2.5e5, T0=650.0))
CIKIS = ('outlet_pressure', dict(p=1.5e5, T=300.0))
UZAK = ('farfield', dict(p=1.8e5, T=500.0, u=[100.0, 20.0, -30.0]))
KARMA = {'i-': GIRIS, 'i+': CIKIS, 'j-': ('slip_wall', {}), 'j+': UZAK,
         'k-': ('symmetry', {}), 'k+': ('slip_wall', {})}


def _cekirdek(a, limiter='minmod', band='hllc', **k):
    import hrma_cfd_native as m
    return m.e3.Euler3D(a, **{**HAVA, 'limiter': limiter, 'shock_band_flux': band, **k})


def _karma_ag(n=(5, 4, 6)):
    from tests.cfd_native import test_e3_ortak as o
    return o.tek_blok(o.izgara_dugumleri(n, o.bukum), KARMA)


# --- K1: kâhin ---------------------------------------------------------------

def olc_kahin():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    g = HAVA['gamma'], HAVA['R']
    s = {}

    def ekle(ad, a, lim='minmod', band='hllc', U=None, dis=None, **alan):
        U = o.karisik_alan(a, HAVA, **alan) if U is None else U
        c = _cekirdek(a, lim, band)
        for m, w in (dis or {}).items():
            c.set_external(m, w)
        r, b = c.residual(U)
        s[ad] = dict(fark=o.fark(r, o.kahin_kalinti(a, U, *g, limiter=lim, band=band,
                                                    dis=dis)),
                     dt=o.fark([np.broadcast_to(q, (5,) + q.shape)
                                for q in c.local_dt(U, 0.8)],
                               [np.broadcast_to(q, (5,) + q.shape)
                                for q in o.kahin_dt(a, U, g[0], 0.8)]), **b)
    a = _karma_ag()
    for lim in ('first_order', 'none', 'minmod'):
        for band in ('hllc', 'hll'):
            ekle(f'karma_{lim}_{band}', a, lim, band)
    ekle('supersonik', a, mach=2.5)
    ekle('geri_akis', a, mach=-0.5, tohum=5)
    ekle('emis', o.tek_blok(o.izgara_dugumleri((4, 4, 4), o.bukum),
                            o.hepsi('outlet_pressure', p=2.4e5, T=300.0)),
         mach=0.3, atlama=0.1)
    ekle('uzak', o.tek_blok(o.izgara_dugumleri((4, 4, 4), o.bukum),
                            o.hepsi('farfield', p=1.8e5, T=500.0, u=250.0)), mach=1.1)
    for ad, d in (('A', o.DONUS_A), ('B', o.DONUS_B), ('C', o.DONGU)):
        ekle(f'bolunmus_{ad}', o.ikiye_bol(a, 2, d), band='hll')
    ekle('halka', o.halka_dilimi((5, 4, 4), uclar={'i-': GIRIS, 'i+': CIKIS}), band='hll')
    # Eksende tekil dilim: sıfır alanlı 'symmetry' yüzü (2B'nin eksen aynası).
    ekle('dilim', o.lule_dilimi(6, 4, 3, np.radians(36.0)), band='hll', p0=4e6, T0=3000.0)
    # Kabuk-çekirdek arayüzleri dahil O-H; sınırlar dış akış.
    oh = o.lule_oh(5, 3, 2)
    for p in oh['patches']:
        p.update({'kind': UZAK[0], 'params': UZAK[1]} if p['name'] != 'duvar' else {})
    ekle('oh', oh, band='hll')
    b = o.tek_blok(o.izgara_dugumleri((4, 3, 5), o.bukum), o.hepsi('external'))
    r = np.random.default_rng(4)
    dis = {}
    for m, p in enumerate(b['patches']):
        (i0, i1), (j0, j1) = p['range']
        w = np.array([1.2, 90.0, 40.0, -60.0, 2e5]).reshape(5, 1, 1, 1)
        dis[m] = np.ascontiguousarray(w * (1 + 0.2 * r.uniform(-1, 1, (5, i1 - i0, j1 - j0, 2))))
    ekle('external', b, dis=dis)
    # On adım SSP-RK2 (yerel Δt).
    a = o.ikiye_bol(_karma_ag(), 2, o.DONUS_A)
    U = o.karisik_alan(a, HAVA, atlama=0.15)
    c = _cekirdek(a)
    v = c.advance(U, 10, cfl=0.8)
    s['on_adim'] = dict(fark=o.fark(v['U'], o.kahin_adim(a, U, *g, 0.8, 10)), dt=0.0,
                        neden=v['reason'])
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kahin(cfg):
    s = olcum(cfg, 'test_e3_aki', 'olc_kahin')
    print(f'BİLGİ [{cfg}] ' + ', '.join(f"{k} {v['fark']:.1e}" for k, v in s.items()))
    assert s['karma_minmod_hll']['sensor_cells'] > 0
    assert s['karma_minmod_hll']['hll_faces'] > 0
    assert s['on_adim']['neden'] == 'max_steps'
    for ad, q in s.items():
        assert q['fark'] <= K1_KAHIN and q['dt'] <= K1_KAHIN, (ad, q)


# --- K2: 2B çekirdeğe indirgeme; akı özellikleri -----------------------------

def olc_aki():
    import hrma_cfd_native as m
    import numpy as np

    from hrma.cfd import riemann as r2
    from tests.cfd_native import test_e3_ortak as o
    r = np.random.default_rng(9)
    n = 4000
    g = 1.3

    def durum():
        p = 10 ** r.uniform(3, 7, n)
        rho = 10 ** r.uniform(-2, 2, n)
        a = np.sqrt(g * p / rho)
        return np.stack([rho, *(a * r.uniform(-3, 3, (3, n))), p], -1)
    L, R = durum(), durum()
    # Yakın durumlar da (temas ve zayıf dalga dalları).
    R[::2] = L[::2] * (1 + 0.05 * r.uniform(-1, 1, (n // 2, 5)))
    nn = r.normal(size=(n, 3))
    nn /= np.linalg.norm(nn, axis=-1, keepdims=True)
    f = m.e3.hllc_flux(L, R, nn, g)
    e = m.e3.hll_flux(L, R, nn, g)

    def olcekli(d, w=L, v=R):
        """Bileşen farkı / akının doğal ölçeği (ρ, ρ|u|+…, …)."""
        ak = [np.abs(q[:, 1:4]).sum(-1) + np.sqrt(g * q[:, 4] / q[:, 0]) for q in (w, v)]
        c = np.maximum(*ak)
        rho = np.maximum(w[:, 0], v[:, 0])
        q = np.stack([rho * c, *(3 * [rho * c * c]), rho * c ** 3], -1)
        return float(np.max(np.abs(d) / q))
    s = dict(kahin_hllc=olcekli(f - o.k_aki(L, R, nn, g)),
             kahin_hll=olcekli(e - o.k_aki(L, R, nn, g, True)))
    # Tutarlılık ve karşı yön bakışımı.
    un = np.sum(L[:, 1:4] * nn, -1)
    E = L[:, 4] / (g - 1) + 0.5 * L[:, 0] * np.sum(L[:, 1:4] ** 2, -1)
    tam = np.concatenate([(L[:, 0] * un)[:, None],
                          (L[:, 0] * un)[:, None] * L[:, 1:4] + L[:, 4:] * nn,
                          ((E + L[:, 4]) * un)[:, None]], -1)
    s['tutarli'] = olcekli(m.e3.hllc_flux(L, L, nn, g) - tam, L, L)
    s['bakisim'] = olcekli(m.e3.hllc_flux(R, L, -nn, g) + f)
    # Dönme: F(QL, QR, Qn) = Q F(L, R, n).
    Q, _ = np.linalg.qr(r.normal(size=(3, 3)))

    def don(w):
        return np.ascontiguousarray(np.concatenate(
            [w[:, :1], w[:, 1:4] @ Q.T, w[:, 4:]], -1))
    s['donme'] = olcekli(m.e3.hllc_flux(don(L), don(R), np.ascontiguousarray(nn @ Q.T), g)
                         - don(f))
    # 2B: üçüncü hız 0, normal x-y düzleminde ↔ Python 2B HLLC çekirdeği.
    L2, R2 = L.copy(), R.copy()
    L2[:, 3] = R2[:, 3] = 0.0
    n2 = np.stack([np.cos(un), np.sin(un), 0 * un], -1)

    def iki(w):
        return np.stack([w[:, 0], w[:, 1] * n2[:, 0] + w[:, 2] * n2[:, 1],
                         -w[:, 1] * n2[:, 1] + w[:, 2] * n2[:, 0], w[:, 4]], -1)
    h = np.stack(r2.hllc_flux(*iki(L2).T, *iki(R2).T, g))
    h = h if h.shape[0] == 4 else h.T
    bek = np.stack([h[0], h[1] * n2[:, 0] - h[2] * n2[:, 1],
                    h[1] * n2[:, 1] + h[2] * n2[:, 0], 0 * un, h[3]], -1)
    s['iki_boyut'] = olcekli(m.e3.hllc_flux(L2, R2, n2, g) - bek, L2, R2)
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_aki_ozellikleri_ve_2b_indirgeme(cfg):
    s = olcum(cfg, 'test_e3_aki', 'olc_aki')
    print(f'BİLGİ [{cfg}] {s}')
    assert s['iki_boyut'] <= K2_INDIRGEME
    assert max(s.values()) <= 1e-13


# --- S1: serbest akım; D6: korunum -------------------------------------------

def _serbest_aglar():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    egik = dict(p=1.0e5, T=300.0, u=[180.0, 95.0, -140.0])
    eksenel = dict(p=1.0e5, T=300.0, u=[600.0, 0.0, 0.0])
    x = o.izgara_dugumleri((8, 7, 6), o.bukum)
    r = np.random.default_rng(2)
    x[1:-1, 1:-1, 1:-1] += 0.02 * r.uniform(-1, 1, (7, 6, 5, 3))
    kutu = o.tek_blok(x, o.hepsi('farfield', **egik))
    oh = o.lule_oh(12, 4, 3)
    for p in oh['patches']:
        p.update(kind='farfield', params=egik)
    dilim = o.halka_dilimi((6, 5, 4), uclar={q: ('farfield', eksenel)
                                             for q in ('i-', 'i+', 'j-', 'j+')})
    return {'kutu': (kutu, egik), 'bolunmus': (o.ikiye_bol(kutu, 3, o.DONUS_B), egik),
            'oh': (oh, egik), 'halka': (dilim, eksenel)}


def olc_serbest():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    s = {}
    for ad, (a, q) in _serbest_aglar().items():
        rho = q['p'] / (HAVA['R'] * q['T'])
        w = np.array([rho, *q['u'], q['p']])
        hiz = np.linalg.norm(q['u']) + np.sqrt(HAVA['gamma'] * HAVA['R'] * q['T'])
        olcek = rho * hiz * np.array([1, hiz, hiz, hiz, hiz ** 2])
        U = [o.cons(np.broadcast_to(w.reshape(5, 1, 1, 1), (5,) + o.hucre(b['nodes'])),
                    HAVA['gamma']) for b in a['blocks']]
        for lim in ('minmod', 'none'):
            c = _cekirdek(a, lim)
            r, b = c.residual(U)
            en = 0.0
            for m, x in enumerate(r):
                g = c.metrics(m)
                top = 0.0
                for d, y in enumerate(('face_i', 'face_j', 'face_k')):
                    al = np.linalg.norm(g[y], axis=-1)
                    k = al.shape[d]
                    top = top + np.take(al, range(k - 1), d) + np.take(al, range(1, k), d)
                en = max(en, float(np.max(np.abs(x) * g['volume'] / top
                                          / olcek.reshape(5, 1, 1, 1))))
            s[f'{ad}_{lim}'] = en
    return s


@pytest.mark.parametrize('cfg', ('ref', 'debug', 'fast'))
def test_serbest_akim(cfg):
    s = olcum(cfg, 'test_e3_aki', 'olc_serbest')
    print(f'BİLGİ [{cfg}] {s}')
    assert max(s.values()) <= S1_SERBEST, s


def olc_korunum():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    s = {}
    halka = o.halka_dilimi((6, 5, 4), uclar={'i-': GIRIS, 'i+': CIKIS})
    for ad, a in (('karma', _karma_ag()),
                  ('bolunmus', o.ikiye_bol(_karma_ag(), 2, o.DONGU)), ('halka', halka)):
        U = o.karisik_alan(a, HAVA)
        c = _cekirdek(a, band='hll')
        r, _ = c.residual(U)
        ic = sum(np.sum(x * c.metrics(m)['volume'], axis=(1, 2, 3))
                 for m, x in enumerate(r))
        f = c.patch_fluxes()
        dis = np.array([[q['mass'], *q['momentum'], q['energy']] for q in f.values()])
        # Dönük periyodik yüzde y ve z momentumu yerel olarak korunmaz (yön döner).
        kes = [0, 1, 4] if ad == 'halka' else [0, 1, 2, 3, 4]
        s[ad] = float(np.max((np.abs(ic + dis.sum(0)) / np.abs(dis).sum(0))[kes]))
        s[ad + '_duvar_kutle'] = max(
            abs(q['mass']) + abs(q['energy'])
            for k, q in f.items() if k.startswith(('slip_wall', 'symmetry')))
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_korunum_ve_gecirmez_duvar(cfg):
    s = olcum(cfg, 'test_e3_aki', 'olc_korunum')
    print(f'BİLGİ [{cfg}] {s}')
    for ad, q in s.items():
        assert q == 0.0 if ad.endswith('_duvar_kutle') else q <= D6_KORUNUM, (ad, q)


# --- S2, S3, S4: dönme, eksen değişimi, blok bölme ---------------------------

def olc_donme():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    r = np.random.default_rng(21)
    rastgele, _ = np.linalg.qr(r.normal(size=(3, 3)))
    rastgele *= np.sign(np.linalg.det(rastgele))
    donmeler = {'x_cevresinde': o._don(37.0), 'rastgele': rastgele}
    a = _karma_ag()
    U = o.karisik_alan(a, HAVA)
    s = {}
    for ad, Q in donmeler.items():
        def cevir(u):
            return np.ascontiguousarray(np.concatenate(
                [u[:1], np.einsum('ab,b...->a...', Q, u[1:4]), u[4:]]))
        d = dict(a, blocks=[dict(b, nodes=np.ascontiguousarray(b['nodes'] @ Q.T))
                            for b in a['blocks']],
                 patches=[dict(p, params=dict(p['params'], u=list(Q @ p['params']['u'])))
                          if 'u' in p['params'] else p for p in a['patches']])
        for lim in ('first_order', 'none', 'minmod'):
            asil = [cevir(x) for x in _cekirdek(a, lim, 'hll').residual(U)[0]]
            don = _cekirdek(d, lim, 'hll').residual([cevir(x) for x in U])[0]
            s[f'{ad}_{lim}'] = o.fark(don, asil)
    # S3: blok dizin sırası.
    asil = _cekirdek(a, band='hll').residual(U)[0][0]
    for ad, dn in (('jki', o.DONGU), ('A', o.DONUS_A), ('B', o.DONUS_B)):
        V = np.ascontiguousarray(np.moveaxis(o.dugum_cevir(np.moveaxis(U[0], 0, -1), dn), -1, 0))
        k = _cekirdek(o.dondur_blok(a, 0, dn), band='hll').residual([V])[0][0]
        bek = np.moveaxis(o.dugum_cevir(np.moveaxis(asil, 0, -1), dn), -1, 0)
        s[f'dizin_{ad}'] = o.fark([k], [bek])
    # S4: iki blok.
    for ad, dn in (('duz', None), ('A', o.DONUS_A), ('B', o.DONUS_B), ('jki', o.DONGU)):
        k = _cekirdek(o.ikiye_bol(a, 2, dn), band='hll').residual(o.alan_bol(U[0], 2, dn))[0]
        s[f'bolme_{ad}'] = o.fark(k, o.alan_bol(asil, 2, dn))
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_donme_eksen_ve_blok_bolme(cfg):
    s = olcum(cfg, 'test_e3_aki', 'olc_donme')
    print(f'BİLGİ [{cfg}] {s}')
    for ad in ('x_cevresinde_first_order', 'x_cevresinde_none', 'x_cevresinde_minmod',
               'rastgele_first_order', 'rastgele_none'):
        assert s[ad] <= S2_DONME, ad
    for ad in ('dizin_jki', 'dizin_A', 'dizin_B'):
        assert s[ad] <= S3_EKSEN, ad
    for ad in ('bolme_duz', 'bolme_A', 'bolme_B', 'bolme_jki'):
        assert s[ad] <= S4_BOLME, ad


@pytest.mark.xfail(strict=True, reason='KABUL S2: minmod x eksenine bağlı takımda '
                                       'sınırlar (e3_recon.hpp); x’i başka yöne çeviren '
                                       'dönmede sonuç değişir')
def test_s2_rastgele_donme_minmod():
    s = olcum('ref', 'test_e3_aki', 'olc_donme')
    assert s['rastgele_minmod'] <= S2_DONME

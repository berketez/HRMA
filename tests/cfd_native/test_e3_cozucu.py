# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · sürücüler ve doğrulama: Sod, üretilmiş çözüm, lüle, denetim.

Ölçütler D1–D5, N1, N2, L1, L2: ``native/cfd/tools/euler3d/KABUL_3B.md``.
Lülenin 120 istasyonlu ağları burada koşmaz (dakika sürer); onları
``native/cfd/tools/euler3d/lule_kiyas.py`` ölçer, sonuç ``OLCUM_3B.md``'dedir.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_e3_ortak import HAVA, YAPILAR, hata_adi, olcum

D2_YON = 1e-11
D4_MERTEBE = 1.9
N1_KOK = 1e-10
N1_KAHIN = 1e-9
L1_LULE = 5e-3


def _cekirdek(a, gamma=HAVA['gamma'], R=HAVA['R'], **k):
    import hrma_cfd_native as m
    return m.e3.Euler3D(a, gamma=gamma, R=R, **k)


# --- D1–D3: Sod --------------------------------------------------------------

def _sod(n, Q=None, kayma=0.0, enine=2, genislik=20.0, cfl=1.6):
    """(L1(ρ), ρ (ni, nj, nk), son alan) — tüp ekseni Q x̂; ``kayma``: ağın
    x-düzlemlerini y ve z ile eğer (çözüm x'e bağlı kalır)."""
    import numpy as np

    from tests.cfd import test_sod as sod
    from tests.cfd_native import test_e3_ortak as o
    x = o.izgara_dugumleri((n, enine, enine))
    x[..., 1:] *= genislik
    x[..., 0] += kayma * (x[..., 1] - 0.6 * x[..., 2])
    c = o.merkez(x)[..., 0]
    d = x if Q is None else np.ascontiguousarray(x @ Q.T)
    s = _cekirdek(o.tek_blok(d, o.hepsi('slip_wall')), gamma=sod.GAMMA_SOD, R=1.0)
    sol = c < sod.X_DIAPHRAGM
    sifir = np.zeros(c.shape)
    U = o.cons(np.stack([np.where(sol, sod.RHO_L, sod.RHO_R), sifir, sifir, sifir,
                         np.where(sol, sod.P_L, sod.P_R)]), sod.GAMMA_SOD)
    v = s.advance([U], 40 * n, cfl=cfl, global_dt=True, t_end=sod.T_END)
    assert v['reason'] == 't_end' and v['time'] == sod.T_END, v['reason']
    rho = v['U'][0][0]
    tam = sod._exact_density(c.ravel(), sod.GAMMA_SOD, sod.T_END).reshape(c.shape)
    # Kaymalı ağda uç hücreler tüpün dışına taşar; orada akış durgundur.
    return float(np.mean(np.abs(rho - tam))), rho, v['U'][0], U


def olc_sod():
    import numpy as np

    from tests.cfd import test_sod as sod
    from tests.cfd_native import test_e3_ortak as o
    r = np.random.default_rng(8)
    Q, _ = np.linalg.qr(r.normal(size=(3, 3)))
    Q *= np.sign(np.linalg.det(Q))
    yon = {'x': None, 'y': np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], float),
           'z': np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float), 'egik': Q}
    s, alan = {}, {}
    for ad, q in yon.items():
        s[f'l1_{ad}'], alan[ad], U, U0 = _sod(100, q)
        s[f'korunum_{ad}'] = max(abs(float(U[m].sum() / U0[m].sum()) - 1) for m in (0, 4))
    s['yon_farki'] = max(float(np.max(np.abs(alan[k] - alan['x']))) for k in 'yz')
    s['yon_farki'] = max(s['yon_farki'], float(np.max(np.abs(alan['egik'] - alan['x']))))
    s['l1_400'] = _sod(400)[0]
    # Düzleme eğik ağ: x-yüzlerinin eğimi 0,5 (y) ve −0,3 (z); hücre küp.
    h = 6 / 100
    s['l1_kaymali'] = _sod(100, kayma=0.5, enine=6, genislik=h, cfl=1.2)[0]
    s['sinir_100'], s['mertebe_min'] = sod.L1_LIMIT_100, sod.ORDER_MIN
    s['mertebe'] = float(np.log(s['l1_x'] / s['l1_400']) / np.log(4.0))
    return s


def test_sod_uc_eksen_ve_egik():
    s = olcum('ref', 'test_e3_cozucu', 'olc_sod')
    print(f'BİLGİ {s}')
    for ad in ('x', 'y', 'z', 'egik'):
        assert s[f'l1_{ad}'] < s['sinir_100']
        assert s[f'korunum_{ad}'] < 1e-12
    assert s['mertebe'] > s['mertebe_min']
    assert s['yon_farki'] <= D2_YON
    assert s['l1_kaymali'] <= 1.5 * s['sinir_100']


# --- D4, D5: üretilmiş çözüm -------------------------------------------------

def uretilmis():
    """(ilkel alan w(x), kaynak dU/dt = −∇·F'nin eksisi), sympy'den. Boyutsuz:
    γ = 1,4, R = 1; ses altı (HLLC yıldız dalları etkin), her yönde tekdüze."""
    import numpy as np
    import sympy as sp
    x = sp.symbols('x y z')
    g = sp.Rational(7, 5)

    def alan(taban, genlik, a, faz):
        return taban + genlik * sp.sin(sum(c * q for c, q in zip(a, x)) + faz)
    rho = alan(1, sp.Rational(1, 5), (0.45, 0.40, 0.30), -0.6)
    u = [alan(0.50, 0.10, (0.30, 0.50, 0.35), -0.5),
         alan(0.40, -0.08, (0.55, 0.30, 0.45), -0.7),
         alan(0.30, 0.09, (0.35, 0.45, 0.60), -0.6)]
    p = alan(1, sp.Rational(3, 20), (0.50, 0.35, 0.40), -0.7)
    E = p / (g - 1) + rho * sum(q * q for q in u) / 2
    U = [rho] + [rho * q for q in u] + [E]
    F = [[U[m] * u[d] + (p if m == d + 1 else 0) + (p * u[d] if m == 4 else 0)
          for m in range(5)] for d in range(3)]
    S = [sum(sp.diff(F[d][m], x[d]) for d in range(3)) for m in range(5)]
    fw = sp.lambdify(x, [rho, *u, p], 'numpy')
    fs = sp.lambdify(x, S, 'numpy', cse=True)
    return (lambda c: np.stack(fw(c[..., 0], c[..., 1], c[..., 2])),
            lambda c: np.stack(fs(c[..., 0], c[..., 1], c[..., 2])))


def uretilmis_kos(m, limiter, cozum):
    """Bükülmüş kutuda m³ hücre: (L1, L2, L∞) ilkel hata (değişken ortalaması)."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    w, kaynak = cozum
    ek = [np.arange(-2, m + 3) / m] * 3              # iki hayalet hücre dahil
    genis = o.merkez(o.bukum(np.stack(np.meshgrid(*ek, indexing='ij'), -1)))
    x = o.izgara_dugumleri((m, m, m), o.bukum)
    a = o.tek_blok(x, o.hepsi('external'))
    s = _cekirdek(a, gamma=1.4, R=1.0, limiter=limiter,
                  reference=dict(rho=1.0, a=float(np.sqrt(1.4)), length=1.0))
    W = w(genis)
    ic = slice(2, -2)
    for q, p in enumerate(a['patches']):
        d = o.YUZLER.index(p['face']) // 2
        A = np.moveaxis(W, d + 1, 1)
        A = A[:, [1, 0]] if p['face'][1] == '-' else A[:, [-2, -1]]
        s.set_external(q, np.ascontiguousarray(np.moveaxis(A[:, :, ic, ic], 1, -1)))
    c = o.merkez(x)
    s.set_source([np.ascontiguousarray(kaynak(c))])
    tam = W[:, ic, ic, ic]
    v = s.solve_steady([o.cons(tam, 1.4)], options=dict(
        tol_residual=1e-9, settle_tol=1e-9, max_steps=100, max_residual_calls=4000))
    e = np.abs(o.prim(v['U'][0], 1.4) - tam)
    V = s.metrics(0)['volume']
    ort = V / V.sum()
    return dict(neden=v['reason'], cagri=v['residual_calls'], kalinti=v['residual'],
                L1=float(np.mean(np.sum(e * ort, axis=(1, 2, 3)))),
                L2=float(np.sqrt(np.mean(np.sum(e ** 2 * ort, axis=(1, 2, 3))))),
                Linf=float(np.max(e)))


def olc_uretilmis():
    cozum = uretilmis()
    return {lim: [uretilmis_kos(m, lim, cozum) for m in (6, 12, 24, 48)]
            for lim in ('none', 'minmod')}


def test_uretilmis_cozum_mertebesi():
    import math
    s = olcum('ref', 'test_e3_cozucu', 'olc_uretilmis')
    p = {f'{lim}_{n}': [math.log2(a[n] / b[n]) for a, b in zip(s[lim], s[lim][1:])]
         for lim in s for n in ('L1', 'L2', 'Linf')}
    print(f'BİLGİ mertebe {p}\nBİLGİ hata {s}')
    for n in ('L1', 'L2', 'Linf'):
        assert p[f'none_{n}'][-1] >= D4_MERTEBE, n
    assert p['minmod_L1'][-1] >= D4_MERTEBE


# --- N1, L1: sıvı lüle dilimi ⟷ 2B çözücü ------------------------------------

def lule_2b(ni, nj, tol=1e-10):
    """(ızgara, gaz, U) — mevcut 2B Newton–Krylov çözücüsünün kararlı alanı."""
    import hrma_cfd_native as m
    import numpy as np

    from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka
    g, k = sivi_vaka(ni, nj)
    r = m.solver.AxisymSolver(g, **k, boundary_order=1).solve(
        np.ascontiguousarray(baslangic(g, k)),
        options=dict(tol_residual=tol, settle_tol=tol, max_steps=2000,
                     max_residual_calls=100000))
    assert r['converged'], r['reason']
    return g, k, np.asarray(r['U'])


def cevir(U2, teta):
    """2B alan (ni, nj, 4) → 3B (5, ni, nj, nk), hücre açıları ``teta``."""
    import numpy as np
    r, mz, mr, e = (U2[..., q, None] for q in range(4))
    bir = np.ones_like(teta)
    return np.ascontiguousarray(np.stack(
        [r * bir, mz * bir, mr * np.cos(teta), mr * np.sin(teta), e * bir]))


def lule_olculeri(U2, g, k, c, a, tam):
    """2B ve 3B'nin debi, vakum itkisi, duvar yüzü basıncı (KABUL L1 tanımı).
    ``c`` son kalıntısı çözüm alanında alınmış çekirdek; ``tam``: çevreye
    tamamlama çarpanı. Duvar yüzü basıncı p*: 3B'de çekirdeğin kendi akısından,
    2B'de 2B alanından aynı formülle (2B çözücü yüz basıncını döndürmüyor)."""
    import numpy as np

    from hrma.cfd import euler_core as ec
    from tests.cfd_native import test_e3_ortak as o
    c, U = c
    w = ec.cons_to_prim_axisym(U2, k['gamma'])
    _, aux = ec.residual_axisym(U2, g, k['gamma'], k['R'], k['P0'], k['T0'])
    un = np.sum(w[-1, :, 1:3] * g.face_i[-1], -1)
    F2 = float(np.sum(w[-1, :, 0] * w[-1, :, 1] * un + w[-1, :, 3] * g.face_i[-1, :, 0]))
    # 2B duvar yüzü: aynı p* formülü, 2B'nin minmod'lu kenar durumu.
    e = w[:, -1] + 0.5 * o.k_minmod(w[:, -1] - w[:, -2], _ayna(g, w)[:, 0] - w[:, -1])
    n = g.face_j[:, -1] / np.linalg.norm(g.face_j[:, -1], axis=-1, keepdims=True)
    mn = np.sum(e[:, 1:3] * n, -1) / np.sqrt(k['gamma'] * e[:, 3] / e[:, 0])
    p2 = e[:, 3] * (1 + 0.5 * (k['gamma'] - 1) * mn) ** (2 * k['gamma'] / (k['gamma'] - 1))
    f = c.patch_fluxes()
    F3, p3, alan = 0.0, 0.0, 0.0
    for m, p in enumerate(a['patches']):
        W = o.prim(U[p['block']], k['gamma'])
        g3 = c.metrics(p['block'])
        if p['kind'] == 'outlet_pressure':
            S = g3['face_i'][-1]
            un = np.sum(np.moveaxis(W[1:4, -1], 0, -1) * S, -1)
            F3 += float(np.sum(W[0, -1] * W[1, -1] * un + W[4, -1] * S[..., 0]))
        elif p['kind'] == 'slip_wall':
            A = np.linalg.norm(g3['face_j'][:, -1], axis=-1)
            p3 = p3 + np.sum(c.wall_pressure(m) * A, -1)
            alan = alan + np.sum(A, -1)
    debi = sum(v['mass'] for q, v in f.items() if q.startswith(('outlet', 'cikis')))
    giris = -sum(v['mass'] for q, v in f.items() if q.startswith(('inlet', 'giris')))
    dp = (p3 / alan) / p2 - 1
    return dict(debi_2b=float(aux['mass_flow_out_kg_s']), itki_2b=F2,
                debi=debi * tam / float(aux['mass_flow_out_kg_s']) - 1,
                itki=F3 * tam / F2 - 1, duvar_maks=float(np.max(np.abs(dp))),
                duvar_ort=float(np.mean(np.abs(dp))), giris_cikis=giris / debi - 1)


def _ayna(g, w):
    """2B duvar hayaleti (ilk katman): yalnız normal hız yansır."""
    import numpy as np
    n = g.face_j[:, -1] / np.linalg.norm(g.face_j[:, -1], axis=-1, keepdims=True)
    h = w[:, -1:].copy()
    vn = np.sum(h[:, 0, 1:3] * n, -1)
    h[:, 0, 1:3] -= 2 * vn[:, None] * n
    return h


def dilim_kos(ni, nj, nk, derece, tol=1e-10):
    """Dilimi 1B izantropik başlangıçtan çözer; ölçüleri 2B'ye karşı."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_ortuk_ortak import baslangic
    g, k, U2 = lule_2b(ni, nj)
    aci = np.radians(derece) * nk
    a = o.lule_dilimi(ni, nj, nk, aci)
    c = _cekirdek(a, gamma=k['gamma'], R=k['R'])
    teta = (np.arange(nk) + 0.5) * np.radians(derece)
    v = c.solve_steady([cevir(baslangic(g, k), teta)], options=dict(
        tol_residual=tol, settle_tol=1e-9, max_steps=400, max_residual_calls=20000))
    c.residual(v['U'])
    s = lule_olculeri(U2, g, k, (c, v['U']), a, 2 * np.pi / aci)
    W = o.prim(v['U'][0], k['gamma'])
    s.update(neden=v['reason'], cagri=v['residual_calls'], saniye=v['seconds'],
             kalinti=v['residual'], hucre=ni * nj * nk,
             teta_yayilimi=float(np.max(np.ptp(W[4], axis=-1) / W[4].mean(-1))))
    return s, c, a, k, v


def olc_lule():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    s = {}
    for ni, nj, nk, der in ((30, 6, 3, 15.0), (60, 12, 6, 7.5)):
        s[f'{ni}x{nj}x{nk}'], c, a, k, v = dilim_kos(ni, nj, nk, der)
        if ni == 30:
            # N1: dönen alan kâhinle yeniden ölçülür (aynı norm tanımı).
            r = o.kahin_kalinti(a, v['U'], k['gamma'], k['R'])[0][0]
            V = o.k_hacim(a['blocks'][0]['nodes'])
            q = c.reference
            s['kahin_normu'] = float(np.sqrt(np.sum(r ** 2 * V) / V.sum())
                                     / (q['rho'] * q['a'] / q['length']))
    return s


def test_sivi_lule_dilimi_2b_ile():
    s = olcum('ref', 'test_e3_cozucu', 'olc_lule')
    print(f'BİLGİ {s}')
    kaba, ince = s['30x6x3'], s['60x12x6']
    for q in (kaba, ince):
        assert q['neden'] == 'converged' and q['kalinti'] <= N1_KOK
        assert abs(q['giris_cikis']) <= 1e-8
        assert q['teta_yayilimi'] <= 1e-6
    assert s['kahin_normu'] <= N1_KAHIN
    for ad in ('debi', 'itki', 'duvar_maks'):
        assert abs(ince[ad]) <= L1_LULE, ad
        assert abs(ince[ad]) < abs(kaba[ad]), ad


# --- L2: tam çevre O-H lülesi ------------------------------------------------

def oh_kos(ni, nc, nr, tol=1e-8, butce_s=0.0):
    """Tam çevre O-H lülesi (eksende tekillik yok), 1B izantropik başlangıçtan.
    Karşılık gelen 2B ağ: ni × (nc/2 + nr)."""
    import time

    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_ortuk_ortak import baslangic
    nj = nc // 2 + nr                        # eksenden duvara hücre sayısı
    g, k, U2 = lule_2b(ni, nj)
    a = o.lule_oh(ni, nc, nr)
    t0 = time.perf_counter()
    c = _cekirdek(a, gamma=k['gamma'], R=k['R'])
    kurulum = time.perf_counter() - t0
    ilk = baslangic(g, k)
    _, rw = o.sivi_duvar(ni)
    U = []
    for b in a['blocks']:
        m = o.merkez(b['nodes'])
        r = np.hypot(m[..., 1], m[..., 2])
        eta = r / (0.5 * (rw[1:] + rw[:-1]))[:, None, None]
        j = np.minimum((eta * nj).astype(int), nj - 1)
        q = ilk[np.arange(ni)[:, None, None], j]
        U.append(np.ascontiguousarray(np.stack(
            [q[..., 0], q[..., 1], q[..., 2] * m[..., 1] / r,
             q[..., 2] * m[..., 2] / r, q[..., 3]])))
    islemci = time.process_time()            # makine paylaşımlı: duvar saati şişer
    v = c.solve_steady(U, options=dict(tol_residual=tol, settle_tol=1e-8, max_steps=400,
                                       max_residual_calls=40000), time_budget_s=butce_s)
    islemci = time.process_time() - islemci
    c.residual(v['U'])
    s = lule_olculeri(U2, g, k, (c, v['U']), a, 1.0)
    p = np.concatenate([c.wall_pressure(m) for m, q in enumerate(a['patches'])
                        if q['name'] == 'duvar'], axis=1)
    s.update(neden=v['reason'], cagri=v['residual_calls'], saniye=v['seconds'],
             islemci_saniye=islemci, kalinti_saniye=v['residual_seconds'],
             onkosul_saniye=v['precond_seconds'], kurulum_s=kurulum,
             kalinti=v['residual'], hucre=c.mesh_report()['cells'],
             teta_yayilimi=float(np.max(np.ptp(p, axis=1) / p.mean(1))))
    return s


def olc_oh():
    return {'kaba': oh_kos(30, 6, 3), 'ince': oh_kos(60, 12, 6)}


def test_tam_cevre_oh_lulesi_2b_ile():
    s = olcum('ref', 'test_e3_cozucu', 'olc_oh')
    print(f'BİLGİ {s}')
    for q in s.values():
        assert q['neden'] == 'converged' and abs(q['giris_cikis']) <= 1e-8
    for ad in ('debi', 'itki'):
        assert abs(s['ince'][ad]) <= L1_LULE, ad
    for ad in ('debi', 'itki', 'duvar_maks', 'duvar_ort'):
        assert abs(s['ince'][ad]) < abs(s['kaba'][ad]), ad


@pytest.mark.xfail(strict=True, reason='KABUL L2: O-H ağında duvar basıncının en büyük farkı '
                                       '60×12’de %1,52 (boğazın hemen ardı); 120×24’te %0,73')
def test_l2_duvar_basinci_en_buyuk_fark():
    s = olcum('ref', 'test_e3_cozucu', 'olc_oh')
    assert s['ince']['duvar_maks'] <= L1_LULE


# --- N2: adıyla bitiş --------------------------------------------------------

def olc_denetim():
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka
    g, k = sivi_vaka(20, 5)
    a = o.lule_dilimi(20, 5, 3, np.radians(30.0))
    U = [cevir(baslangic(g, k), (np.arange(3) + 0.5) * np.radians(10.0))]
    kopya = U[0].copy()
    c = _cekirdek(a, gamma=k['gamma'], R=k['R'])

    def fiziksel(v):
        w = o.prim(v['U'][0], k['gamma'])
        return bool(np.all(np.isfinite(w)) and w[0].min() > 0 and w[4].min() > 0)

    s = {}
    sayac = []

    def iptal(p):
        sayac.append(p['evaluations'])
        return len(sayac) < 3
    for ad, v in dict(
            iptal=c.solve_steady(U, progress=iptal, progress_interval_s=0.0),
            sure=c.solve_steady(U, options=dict(tol_residual=1e-15), time_budget_s=1e-3),
            adim=c.solve_steady(U, options=dict(max_steps=2)),
            cagri=c.solve_steady(U, options=dict(max_residual_calls=5)),
            yuru_iptal=c.advance(U, 50, cfl=1.0, progress=lambda p: False,
                                 progress_interval_s=0.0),
            yuru_sure=c.advance(U, 10 ** 7, cfl=1.0, time_budget_s=1e-2),
            supurme=c.solve_steady(U, options=dict(method='sweep', tol_residual=1e-8,
                                                   settle_tol=1e-6, max_steps=2000,
                                                   cfl_max=50.0)),
    ).items():
        s[ad] = dict(neden=v['reason'], fiziksel=fiziksel(v),
                     yakinsadi=v.get('converged'))
    s['iptal_cagri'] = len(sayac)
    s['girdi_degismedi'] = bool(np.array_equal(U[0], kopya))

    def boz(f, **ek):
        V = [U[0].copy()]
        f(V[0])
        return hata_adi(c.residual, V)
    s['hata'] = dict(
        nan=boz(lambda u: u.__setitem__((2, 3, 1, 1), np.nan)),
        yogunluk=boz(lambda u: u.__setitem__((0, 3, 1, 1), -1.0)),
        basinc=boz(lambda u: u.__setitem__((4, 3, 1, 1), 1.0)),
        sekil=hata_adi(c.residual, [U[0][:, :-1].copy()]),
        tur=hata_adi(c.residual, [U[0].astype(np.float32)]),
        blok_sayisi=hata_adi(c.residual, U + U),
        secenek=hata_adi(c.solve_steady, U, options=dict(olmayan=1)),
        t_end=hata_adi(c.advance, U, 1, cfl=1.0, t_end=1.0),
    )
    v = c.solve_steady([np.ascontiguousarray(np.where(
        np.arange(5).reshape(5, 1, 1, 1) == 4, 1.0, U[0]))])
    s['baslangic'] = v['reason']
    # Çıkışta geri akış, ortam sıcaklığı yok → adlı ret; varsa çözülür.
    x = o.izgara_dugumleri((3, 3, 3))
    w = np.broadcast_to(np.array([1.0, -80.0, 0, 0, 1e5]).reshape(5, 1, 1, 1), (5, 3, 3, 3))
    V = [o.cons(w, HAVA['gamma'])]
    for ad, ek in (('emis_T_yok', {}), ('emis_T_var', dict(T=300.0))):
        b = o.tek_blok(x, {**o.hepsi('slip_wall'), 'i+': ('outlet_pressure',
                                                          dict(p=1e5, **ek))})
        s['hata'][ad] = hata_adi(_cekirdek(b).residual, V)
    s['hata']['basvuru_yok'] = hata_adi(
        _cekirdek(o.tek_blok(x, o.hepsi('slip_wall'))).solve_steady, V)
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kosu_adiyla_biter(cfg):
    s = olcum(cfg, 'test_e3_cozucu', 'olc_denetim')
    print(f'BİLGİ [{cfg}] {s}')
    for ad, neden in dict(iptal='cancelled', sure='time_budget', adim='max_steps',
                          cagri='max_residual_calls', yuru_iptal='cancelled',
                          yuru_sure='time_budget', supurme='converged').items():
        assert s[ad]['neden'] == neden, (ad, s[ad])
        assert s[ad]['fiziksel'], ad
        if s[ad]['yakinsadi'] is not None:
            assert s[ad]['yakinsadi'] == (neden == 'converged')
    assert s['girdi_degismedi'] and s['iptal_cagri'] == 3
    assert s['baslangic'] == 'nonphysical_initial_state'
    h = s['hata']
    for ad in ('nan', 'yogunluk', 'basinc', 'emis_T_yok'):
        assert h[ad][0] == 'EulerNonPhysicalStateError', (ad, h[ad])
    assert 'i=3, j=1, k=1' in h['yogunluk'][1]
    for ad in ('sekil', 'blok_sayisi', 'secenek', 't_end', 'basvuru_yok'):
        assert h[ad][0] == 'ValueError', (ad, h[ad])
    assert h['tur'][0] == 'TypeError'
    assert h['emis_T_var'][0] == 'KABUL'

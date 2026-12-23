# -*- coding: utf-8 -*-
"""3.1.0 CFD 3B · zaman doğru sürücü: BDF2 + ikili zaman adımı (``urans3``).

ÖLÇÜTLER Z1–Z8, Z12: ``docs/scofield/raw/OH/V310/cfd3b-zaman/KABUL.md`` (koşumdan
önce yazıldı). Bağımsız kâhin: ``kahin_bdf2.py``. Sürücünün Python yanı
``tests/cfd3d/test_urans3d.py``'dedir.
"""

from __future__ import annotations

import sys

import pytest

from tests.cfd_native.test_e3_ortak import HAVA, YAPILAR, hata_adi, olcum

Z1_KAHIN = 1e-12
Z2_MERTEBE = 1.9
Z3_ONLUK = 2.0
Z4_KORUNUM = 1e-12
Z5_GENLIK = 1e-3
Z8_AKUSTIK = 0.02

#: Yuvarlamaya kadar çözen iç ayar (kâhin, korunum ve mertebe ölçümleri).
SIKI = dict(drop=13.0, roundoff=1e-15, forcing_min=1e-4, max_iterations=15)
SA = dict(mu_ref=1.8e-3, T_ref=300.0, prandtl=0.72, prandtl_turbulent=0.9, law='sutherland',
          S=110.4, turbulent=True)


def surucu(a, gaz=HAVA, **k):
    import hrma_cfd_native as m
    return m.urans3.Urans3D(a, gamma=gaz['gamma'], R=gaz['R'], **k)


def adim(s, dt, secenek=None):
    r = s.step(dt, secenek or {})
    assert r['converged'], (r['reason'], r['last_rejection'], r['history'][-2:])
    return r


def periyodik_dilim(n=(7, 5, 6)):
    """k yönü dönel periyodik halka dilimi; giriş, çıkış ve kaygan duvarlı."""
    from tests.cfd_native import test_e3_ortak as o
    return o.halka_dilimi(n, uclar={'i-': ('inlet_total', dict(p0=3.0e5, T0=650.0)),
                                    'i+': ('outlet_pressure', dict(p=1.5e5, T=600.0))})


# --- Z1: bağımsız kâhin --------------------------------------------------------

ADIMLAR = (1.0, 1.3, 1.3, 0.6, 1.0)  # Δt / Δt₀: BDF1, büyüyen, eşit, küçülen


def olc_kahin():
    from tests.cfd_native import kahin_bdf2 as kb
    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_c3_onarim import _alan
    a = periyodik_dilim()
    U = _alan(a, HAVA)
    s = surucu(a)
    dt0 = 0.5 * min(float(x.min()) for x in s.local_dt(U, 1.0))
    dts = [dt0 * f for f in ADIMLAR]
    iz, _ = kb.ilerlet(lambda V: o.kahin_kalinti(a, V, HAVA['gamma'], HAVA['R']), U, dts)
    s.start(U)
    fark, oynama, mertebe, tau = [], [], [], []
    alan = [U]
    for k, dt in enumerate(dts):
        r = adim(s, dt, SIKI)
        V = s.state()['U']
        alan.append(V)
        fark.append(o.fark(V, iz[k]))
        oynama.append(o.fark(V, U))
        mertebe.append(r['order'])
        if k >= 2:
            tau.append(_tau_farki(a, s, alan[-4:], dts[k - 2:k + 1], r))
    return dict(fark=fark, oynama=oynama, mertebe=mertebe, tau=tau)


def _tau_farki(a, s, alan, dts, r):
    """Raporun kesme hatası normu ⟷ kâhinin katsayısız tanımı (yoğunluk)."""
    import numpy as np

    from tests.cfd_native import kahin_bdf2 as kb
    from tests.cfd_native import test_e3_ortak as o
    t = np.concatenate([[0.0], np.cumsum(dts)])
    V = np.concatenate([o.k_hacim(b['nodes']).ravel() for b in a['blocks']])
    e = kb.kesme_hatasi([np.concatenate([b[0].ravel() for b in u]) for u in alan], t)
    ref = s.reference
    n = np.sqrt(np.sum(e ** 2 * V) / V.sum()) / (ref['rho'] * ref['a'] / ref['length'])
    return float(abs(n / r['truncation'][0] - 1.0))


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
def test_kahin_degisken_adim(cfg):
    s = olcum(cfg, 'test_bdf2', 'olc_kahin')
    print(f'BİLGİ {s}')
    assert max(s['fark']) <= Z1_KAHIN
    assert s['mertebe'] == [1, 2, 2, 2, 2]
    assert min(s['oynama']) > 1e-3          # alan gerçekten ilerliyor
    assert max(s['tau']) < 1e-6             # τ tahmini aynı büyüklük


def duvarli_dilim():
    """SA'lı küçük blok: bir kaymaz duvar, k yönü dönel periyodik."""
    a = periyodik_dilim((6, 6, 4))
    for p in a['patches']:
        if p['face'] == 'j+':
            p.update(kind='noslip_isothermal', params=dict(T_wall=500.0))
    return a


def olc_kahin_sa():
    """Uzamsal kalıntı çekirdekten (ayrı nesne); zaman ilerletmesi NumPy'den."""
    import numpy as np

    import hrma_cfd_native as m
    from tests.cfd_native import kahin_bdf2 as kb
    from tests.cfd_native.test_c3_onarim import _alan
    a = duvarli_dilim()
    U5 = _alan(a, HAVA)
    r = np.random.default_rng(4)
    U = [np.concatenate([u, 4e-3 * (1 + 0.5 * r.uniform(-1, 1, (1,) + u.shape[1:]))])
         for u in U5]
    ns = m.ns3.NavierStokes3D(a, **HAVA, viscous=SA)
    s = surucu(a, viscous=SA)
    dt0 = 0.4 * min(float(x.min()) for x in s.local_dt(U, 1.0))
    dts = [dt0 * f for f in ADIMLAR]
    iz, _ = kb.ilerlet(lambda V: ns.residual(V)[0], U, dts, tol=4e-15)
    s.start(U)
    fark, dusus = [[] for _ in range(6)], []
    for k, dt in enumerate(dts):
        rap = adim(s, dt, SIKI)
        dusus.append(rap['drop_min'])
        for q in range(6):
            fark[q].append(float(np.max(np.abs(s.state()['U'][0][q] - iz[k][0][q]))
                                 / np.max(np.abs(iz[k][0][q]))))
    return dict(fark=[max(f) for f in fark], dusus=dusus,
                sa_oynama=float(np.max(np.abs(iz[-1][0][5] / U[0][5] - 1))))


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
def test_kahin_sa_denklemi(cfg):
    s = olcum(cfg, 'test_bdf2', 'olc_kahin_sa')
    print(f'BİLGİ {s}')
    assert max(s['fark']) <= Z1_KAHIN
    assert s['sa_oynama'] > 1e-2


# --- Z2: izantropik girdap ------------------------------------------------------

#: a∞ = ρ∞ = 1, R_gaz = 1/γ (T∞ = 1). Yarıçap 1; kutunun yarı boyu 9 > 8,8
#: (Spiegel 2015 Denk. 26: sınırda bozuntu 64 bit yuvarlamanın altında).
GIRDAP = dict(gamma=1.4, R=1.0 / 1.4)
YARI_BOY = 9.0


def girdap(X, t, eksen, tasima, beta=0.5, mach=0.5):
    """(ρ, u, v, w, p): düzlemsel izantropik girdap, ``eksen`` boyunca düzgün.

    Spiegel 2015 Denk. 20–23'ün biçimi (σ = 1); sıcaklık bozuntusu dp/dr = ρu_θ²/r'den
    türetildi: δT = −(γ−1)β²/2·exp(−r²). Bütün alan (mach, 0) + eksen boyunca
    ``tasima`` ile kayar; kutu kenarında periyodik görüntü."""
    import numpy as np
    g = GIRDAP['gamma']
    a, b = (eksen + 1) % 3, (eksen + 2) % 3
    x = np.mod(X[..., a] - mach * t + YARI_BOY, 2 * YARI_BOY) - YARI_BOY
    y = X[..., b]
    om = beta * np.exp(-0.5 * (x * x + y * y))
    T = 1.0 - 0.5 * (g - 1.0) * om * om
    rho = T ** (1.0 / (g - 1.0))
    u = [None] * 3
    u[eksen] = np.full(x.shape, float(tasima))
    u[a] = mach - y * om
    u[b] = x * om
    return np.stack([rho, *u, rho * T / g])


def _girdap_agi(n, eksen, tasima):
    """(ağ, hücre merkezleri + iki hayalet katman, kenar yamaları, yerel → küresel dönüş).

    ``tasima`` = 0: kutu, eksen yüzleri simetri düzlemi (düzgün alan tam korunur).
    ``tasima`` ≠ 0: eksen yönü GERÇEKTEN periyodik olmalı, yoksa giren kesin hayalet
    çözümü tazeler. Ağ sözleşmesinde öteleme periyodikliği yok; x çevresinde
    yarıçapı 1e4 olan ince bir halka dilimi kullanılır (eksen = θ, eğrilik ivmesi
    w²/1e4 ≈ 1e-5)."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    h = 2 * YARI_BOY / n
    say = [n, n, n]
    say[eksen] = 2
    def izgara(kaydir, ek):
        eks = [(np.arange(-ek, say[d] + ek + (kaydir == 0)) + kaydir) * h
               - (YARI_BOY if d != eksen else h) for d in range(3)]
        return np.stack(np.meshgrid(*eks, indexing='ij'), -1)
    yer, dugum = izgara(0.5, 2), izgara(0.0, 0)
    if tasima == 0.0:
        tur = {y: ('symmetry' if 'ijk'.index(y[0]) == eksen else 'external', {})
               for y in o.YUZLER}
        return o.tek_blok(dugum, tur), yer, [y for y in o.YUZLER
                                             if 'ijk'.index(y[0]) != eksen], None
    assert eksen == 2
    R0 = 1.0e4
    aci = lambda X: X[..., 2] / R0
    dugum = np.stack([dugum[..., 0], (R0 + dugum[..., 1]) * np.cos(aci(dugum)),
                      (R0 + dugum[..., 1]) * np.sin(aci(dugum))], -1)
    N = (n, n, 2)
    a = o.ag([('dilim', dugum)],
             [dict(a=dict(block=0, face='k-', range=o.yuz_dilimi(N, 'k-')),
                   b=dict(block=0, face='k+', range=o.yuz_dilimi(N, 'k+')),
                   transform=[1, 2, 3], rotation_deg=float(np.degrees(2 * h / R0)))],
             [o.yama(f'e_{y}', 'external', 0, N, y) for y in ('i-', 'i+', 'j-', 'j+')])
    return a, yer, ['i-', 'i+', 'j-', 'j+'], aci


def girdap_kos(n, adim_sayisi, eksen, tasima=0.0, donem=1.0, secenek=None, beta=0.5, **k):
    """Bir ``donem`` taşınan girdap; sınır hayaletleri tⁿ⁺¹'de kesin çözüm."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    a, genis, yuzler, aci = _girdap_agi(n, eksen, tasima)
    k = {**dict(limiter='none', shock_sensor='off'), **k}
    s = surucu(a, GIRDAP, reference=dict(rho=1.0, a=1.0, length=1.0), **k)

    def alan(X, t):
        w = girdap(X, t, eksen, tasima, beta)
        if aci is not None:                       # (r̂, θ̂) → (y, z)
            c, q = np.cos(aci(X)), np.sin(aci(X))
            w[2], w[3] = c * w[2] - q * w[3], q * w[2] + c * w[3]
        return w
    kenar = []
    for y in yuzler:
        d = 'ijk'.index(y[0])
        parca = []
        for q in range(2):
            i = [slice(2, -2)] * 3
            i[d] = 1 - q if y[1] == '-' else genis.shape[d] - 2 + q
            parca.append(genis[tuple(i)])
        yama = next(m for m, p in enumerate(a['patches']) if p['face'] == y)
        kenar.append((yama, np.stack(parca, -2)))
    def sinir(t):
        for yama, X in kenar:
            s.set_external(yama, np.ascontiguousarray(alan(X, t)))
    X = genis[2:-2, 2:-2, 2:-2]
    T = donem * 2 * YARI_BOY / 0.5
    dt = T / adim_sayisi
    sinir(0.0)
    s.start([o.cons(alan(X, 0.0), 1.4)])
    rap = []
    for m in range(adim_sayisi):
        sinir((m + 1) * dt)
        rap.append(adim(s, dt, secenek or dict(drop=7.0, forcing_min=1e-3)))
    W = o.prim(s.state()['U'][0], 1.4)
    return W, alan(X, T), rap


def olc_girdap():
    import numpy as np
    out = {}
    hepsi = {}
    for ad, eksen, tasima in (('x', 0, 0.0), ('y', 1, 0.0), ('z', 2, 0.0),
                              ('z_tasinan', 2, 0.35)):
        U, dusus, yineleme = [], [], []
        for m in GIRDAP_ADIM:
            W, tam, rap = girdap_kos(GIRDAP_N, m, eksen, tasima)
            U.append(W)
            dusus.append(min(r['drop_min'] for r in rap))
            yineleme.append(float(np.mean([r['iterations'] for r in rap])))
        l2 = [float(np.sqrt(np.mean((U[i] - U[i + 1]) ** 2))) for i in range(2)]
        hepsi[ad] = U[-1]
        out[ad] = dict(fark=l2, mertebe=float(np.log2(l2[0] / l2[1])), dusus=min(dusus),
                       yineleme=yineleme,
                       kesin_l2=float(np.sqrt(np.mean((U[-1][0] - tam[0]) ** 2))),
                       bozuntu_l2=float(np.sqrt(np.mean((tam[0] - 1) ** 2))),
                       eksen_boyu=float(np.max(np.ptp(W, axis=1 + eksen))))
    # Eksen adlandırması sonucu değiştirmez: x ve y takımının ρ'su z'ninkiyle aynı.
    r = {k: np.squeeze(v[0].take([0], axis='xyz'.index(k[0]))) for k, v in hepsi.items()}
    out['eksen_farki'] = float(max(np.max(np.abs(r['x'] - r['z'])),
                                   np.max(np.abs(r['y'].T - r['z']))))
    out['galilei'] = float(np.max(np.abs(r['z_tasinan'] - r['z'])))
    return out


GIRDAP_N = 48
GIRDAP_ADIM = (144, 288, 576)


def test_girdap_zaman_mertebesi():
    s = olcum('fast', 'test_bdf2', 'olc_girdap')
    print(f'BİLGİ {s}')
    for ad in ('x', 'y', 'z', 'z_tasinan'):
        assert s[ad]['mertebe'] >= Z2_MERTEBE, ad
        assert s[ad]['dusus'] >= Z3_ONLUK
    assert s['eksen_farki'] < 1e-7           # iç hedef 7 onluk


# --- Z4: korunum -----------------------------------------------------------------

def olc_korunum():
    """Kapalı kutu: kütle ve enerji. Açık dilim: BDF2 bütçesi ⟷ yama akıları."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_c3_onarim import _alan
    out = {}
    kutu = o.tek_blok(o.izgara_dugumleri((8, 5, 6), o.bukum), o.hepsi('slip_wall'))
    acik = periyodik_dilim()
    ref = dict(rho=1.2, a=490.0, length=1.0)
    for ad, a in (('kapali', o.ikiye_bol(kutu, 4, o.DONUS_B)), ('acik', acik)):
        V = [o.k_hacim(b['nodes']) for b in a['blocks']]
        U = _alan(a, HAVA)
        s = surucu(a, reference=ref)
        dt = 2.0 * min(float(x.min()) for x in s.local_dt(U, 1.0))
        s.start(U)
        top = lambda W, q: sum(float(np.sum(w[q] * v)) for w, v in zip(W, V))
        ilk = [top(U, 0), top(U, 4)]
        eski, simdi, dt1 = None, U, None
        kapanma, gevsek = [], None
        for k in range(8):
            h = dt * (1.0 if k % 3 else 1.4)
            r = adim(s, h, SIKI)
            W = s.state()['U']
            if r['order'] == 2:
                q = h / dt1
                d = lambda m: ((1 + 2 * q) / (1 + q) * (top(W, m) - top(simdi, m))
                               - q * q / (1 + q) * (top(simdi, m) - top(eski, m))) / h
            else:
                d = lambda m: (top(W, m) - top(simdi, m)) / h
            f = s.patch_fluxes()
            for m, anahtar in ((0, 'mass'), (4, 'energy')):
                giden = sum(p[anahtar] for p in f)
                kapanma.append(abs(d(m) + giden) * h / abs(top(W, m)))
            eski, simdi, dt1 = simdi, W, h
        out[ad] = dict(butce=max(kapanma),
                       kayma=[abs(top(simdi, m) / i - 1) for m, i in zip((0, 4), ilk)],
                       oynama=o.fark(simdi, U))
        # Üründe kullanılacak iki onlukla kayma (bilgi).
        s.start(U)
        for _ in range(8):
            adim(s, dt)
        out[ad]['kayma_iki_onluk'] = [abs(top(s.state()['U'], m) / i - 1)
                                      for m, i in zip((0, 4), ilk)]
    return out


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
def test_korunum(cfg):
    s = olcum(cfg, 'test_bdf2', 'olc_korunum')
    print(f'BİLGİ {s}')
    assert max(s['kapali']['kayma']) <= Z4_KORUNUM
    for ad in ('kapali', 'acik'):
        assert s[ad]['butce'] <= Z4_KORUNUM
        assert s[ad]['oynama'] > 1e-2


# --- Z3, Z5: iç ölçüt bütün denklemlerde; dondurma -------------------------------

def _entropi_dalgasi(n=64, genlik=0.05, enine=2):
    """x boyunca taşınan yoğunluk dalgası (p, u sabit), k yönünde periyodik değil:
    enine yüzler simetri, uçlar kesin hayalet. Kesin çözüm: ρ(x − ut)."""
    import numpy as np
    x = (np.arange(-2, n + 2) + 0.5) / n
    def alan(x, t):
        w = np.zeros((5,) + x.shape)
        w[0] = 1.0 + genlik * np.sin(2 * np.pi * (x - 0.5 * t))
        w[1] = 0.5
        w[4] = 1.0 / 1.4
        return w
    from tests.cfd_native import test_e3_ortak as o
    d = np.stack(np.meshgrid(np.arange(n + 1) / n, *[np.arange(enine + 1) / n] * 2,
                             indexing='ij'), -1)
    a = o.tek_blok(d, {**o.hepsi('symmetry'), 'i-': ('external', {}), 'i+': ('external', {})})
    return a, x, alan


def olc_dondurma():
    """Dalganın bir dalga boyu taşınması: canlı ⟷ dondurulmuş sınırlayıcı."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    out = {}
    a, x, alan = _entropi_dalgasi()
    n = len(x) - 4
    yay = lambda w: np.ascontiguousarray(np.broadcast_to(w[:, :, None, None], (5, n, 2, 2)))
    for ad, sec in (('canli', {}), ('donmus', dict(freeze_after=0.5))):
        s = surucu(a, GIRDAP, limiter='minmod', reference=dict(rho=1.0, a=1.0, length=1.0))
        def sinir(t):
            for q, i in ((0, [1, 0]), (1, [n + 2, n + 3])):
                w = alan(x[i], t)
                s.set_external(q, np.ascontiguousarray(
                    np.broadcast_to(w[:, None, None, :], (5, 2, 2, 2))))
        sinir(0.0)
        s.start([o.cons(yay(alan(x[2:-2], 0.0)), 1.4)])
        dt, dusus, donma, canli = 2.0 / 128, [], 0, []
        for m in range(128):
            sinir((m + 1) * dt)
            r = adim(s, dt, dict(drop=4.0, forcing_min=1e-3, **sec))
            dusus.append(r['drop_min'])
            donma += r['freezes']
            if m % 16 == 0:                       # kabul edilen alanın CANLI artığı
                h = s.state()
                R = s.residual(h['U'])[0]
                c = (1.5, -0.5) if r['order'] == 2 else (1.0, 0.0)
                t = c[0] * (h['U'][0] - h['U_back'][0])
                if r['order'] == 2:
                    t = t + c[1] * (h['U_back'][0] - h['U_older'][0])
                e = np.sqrt(np.mean((R - t / dt) ** 2, axis=(1, 2, 3)))
                canli.append(float(np.max(e[[0, 1, 4]] / np.maximum(
                    np.array(r['norm_start'])[[0, 1, 4]] / 1.0, 1e-300)
                    * np.array([1.0, 1.0, 1.0]))))
        rho = s.state()['U'][0][0][:, 0, 0]
        faz = np.exp(-2j * np.pi * x[2:-2])
        out[ad] = dict(genlik=float(2 * abs(np.mean((rho - 1) * faz))), dusus=min(dusus),
                       donma=donma, canli_dusus=float(-np.log10(max(canli))))
    out['fark'] = abs(out['donmus']['genlik'] / out['canli']['genlik'] - 1)
    return out


def test_donmus_katsayi_sonum_uretmez():
    s = olcum('fast', 'test_bdf2', 'olc_dondurma')
    print(f'BİLGİ {s}')
    assert s['donmus']['donma'] >= 64        # dondurma adımların yarısından çoğunda çalıştı
    assert s['canli']['donma'] == 0
    assert s['fark'] <= Z5_GENLIK
    assert s['donmus']['canli_dusus'] >= 4.0 - 1e-6 and s['canli']['canli_dusus'] >= 4.0 - 1e-6


# --- Z3 (SA dahil), Z6, Z7: düşüş, yeniden başlatma, kesme ------------------------

def _sa_alani(a, tohum=4):
    import numpy as np

    from tests.cfd_native.test_c3_onarim import _alan
    r = np.random.default_rng(tohum)
    return [np.concatenate([u, 4e-3 * (1 + 0.5 * r.uniform(-1, 1, (1,) + u.shape[1:]))])
            for u in _alan(a, HAVA)]


def olc_yeniden():
    import numpy as np
    out = {}
    esit = lambda A, B: all(np.array_equal(x, y) for x, y in zip(A, B))
    for ad, a, k in (('euler', periyodik_dilim(), {}), ('sa', duvarli_dilim(),
                                                      dict(viscous=SA))):
        from tests.cfd_native.test_c3_onarim import _alan
        U = _sa_alani(a) if k else _alan(a, HAVA)
        s = surucu(a, **k)
        dt = 3.0 * min(float(x.min()) for x in s.local_dt(U, 1.0))
        s.start(U)
        rap = [adim(s, dt) for _ in range(5)]
        kayit = s.state()
        rap += [adim(s, dt * f) for f in (1.0, 1.2, 0.8)]
        son, akis = s.state(), s.patch_fluxes()
        # Yeni nesne, ara kayıttan.
        z = surucu(a, **k)
        z.start(**kayit)
        for f in (1.0, 1.2, 0.8):
            adim(z, dt * f)
        ayni = esit(z.state()['U'], son['U']) and z.time == son['time'] and z.steps == 8
        # Kesme: iç yinelemenin ortasında iptal ve süre bütçesi; sonra sürdür.
        s.start(**kayit)
        n = [0]
        def dur(p):
            n[0] += 1
            return n[0] < 4
        r1 = s.step(dt, progress=dur, progress_interval_s=0.0)
        r2 = s.step(dt, time_budget_s=1e-7)
        ara = s.state()
        for f in (1.0, 1.2, 0.8):
            adim(s, dt * f)
        out[ad] = dict(ayni=ayni, akis=z.patch_fluxes() == akis, iptal=r1['reason'],
                       butce=r2['reason'], cagri=r1['residual_calls'],
                       durum=esit(ara['U'], kayit['U']) and ara['time'] == kayit['time'],
                       surdurme=esit(s.state()['U'], son['U']),
                       dusus=min(r['drop_min'] for r in rap),
                       denklem=min(float(np.min(np.log10(np.array(r['norm_start'])
                                                         / np.array(r['norm_final']))))
                                   for r in rap),
                       muaf=sorted({q for r in rap for q in r['exempt']}))
    return out


@pytest.mark.parametrize('cfg', ('ref', 'fast'))
def test_yeniden_baslatma_ve_kesme(cfg):
    s = olcum(cfg, 'test_bdf2', 'olc_yeniden')
    print(f'BİLGİ {s}')
    for v in s.values():
        assert v['ayni'] and v['akis'] and v['durum'] and v['surdurme']
        assert v['iptal'] == 'cancelled' and v['butce'] == 'time_budget'
        assert v['denklem'] >= Z3_ONLUK and v['muaf'] == []   # SA dahil her denklem


def olc_ic_olcut_sa(nu=1e-6, cfl=40.0, eta=1e-2, genlik=0.3):
    """SA artığı en geç düşen denklem olsun: akışın bozuntusu büyük, ρν̃ çok küçük
    (satır ağırlığı sınıra dayanır, GMRES SA'yı en sona bırakır).

    Ölçüt SA'ya bakmasaydı adım ötekiler düşünce biterdi."""
    import numpy as np
    a = duvarli_dilim()
    from tests.cfd_native import test_e3_ortak as o
    r = np.random.default_rng(9)
    U = []
    for b in a['blocks']:
        n = o.hucre(b['nodes'])
        w = np.zeros((5,) + n)
        w[4] = 1.5e5 * (1 + genlik * r.uniform(-1, 1, n))
        w[0] = w[4] / (HAVA['R'] * 600.0)
        w[1] = 60.0
        U.append(np.concatenate([o.cons(w, HAVA['gamma']),
                                 nu * (1 + 0.9 * r.uniform(-1, 1, (1,) + n))]))
    s = surucu(a, viscous=SA)
    dt = cfl * min(float(x.min()) for x in s.local_dt(U, 1.0))
    s.start(U)
    dusus, once = [], []
    for _ in range(4):
        r = adim(s, dt, dict(forcing_min=eta, forcing_max=eta, predictor=0))
        h = np.log10(np.array(r['norm_start']) / np.array([q[0] for q in r['history']]))
        dusus.append(h[-1].tolist())
        once.append(bool((h[:, :5].min(1) >= 2.0).argmax() < len(h) - 1))
    return dict(dusus=dusus, otekiler_once=once)


def test_ic_olcut_sa_dahil():
    s = olcum('ref', 'test_bdf2', 'olc_ic_olcut_sa')
    print(f'BİLGİ {s}')
    assert min(min(d) for d in s['dusus']) >= Z3_ONLUK
    # Sınamanın gücü: SA son düşen denklemdi (ölçüt ona bakmasa adım erken
    # biterdi). GCC/Linux'ta dört adımda da denklemler aynı yinelemede düşüyor
    # (CI 51343876867); orada bu dosyanın gücü yok, üst satır yine sınanır.
    if sys.platform == 'darwin':
        assert any(s['otekiler_once'])


# --- Z8: karşı basınç salınımı ----------------------------------------------------

def olc_akustik(n=160, adim_sayisi=320):
    """Düzgün akışlı kanalın çıkış basıncı p(t) = p̄(1 + ε sin ωt).

    Doğrusal akustik: dalga a − u ile yukarı gider; ön giriş yüzüne varmadan
    p'(x, t) = εp̄ sin ω(t − (L−x)/(a−u)), öncesinde 0."""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    g, R, mach, p0, eps = 1.4, 1.0 / 1.4, 0.3, 1.0 / 1.4, 1e-4
    T0 = 1 + 0.2 * mach ** 2
    d = np.stack(np.meshgrid(np.arange(n + 1) / n, *[np.arange(3) / n] * 2, indexing='ij'), -1)
    a = o.tek_blok(d, {**o.hepsi('symmetry'),
                       'i-': ('inlet_total', dict(p0=p0 * T0 ** 3.5, T0=T0)),
                       'i+': ('outlet_pressure', dict(p=p0, T=1.0))})
    s = surucu(a, dict(gamma=g, R=R), boundary_order=2, limiter='none', shock_sensor='off')
    w = np.zeros((5, n, 2, 2))
    w[0], w[1], w[4] = 1.0, mach, p0
    s.start([o.cons(w, g)])
    hiz, omega = 1.0 - mach, 2 * np.pi * (1.0 - mach) / 0.4      # dalga boyu 0,4
    son = 0.95 / hiz
    dt = son / adim_sayisi
    cikis = [q for q, p in enumerate(a['patches']) if p['face'] == 'i+'][0]
    for m in range(adim_sayisi):
        s.set_patch(cikis, p=p0 * (1 + eps * np.sin(omega * (m + 1) * dt)))
        adim(s, dt, dict(drop=4.0, forcing_min=1e-3))
    x = (np.arange(n) + 0.5) / n
    p = o.prim(s.state()['U'][0], g)[4][:, 0, 0]
    faz = son - (1 - x) / hiz
    tam = np.where(faz > 0, eps * p0 * np.sin(omega * faz), 0.0)
    e = p - p0 - tam
    return dict(l2=float(np.linalg.norm(e) / np.linalg.norm(tam)),
                genlik=float(np.max(p - p0) / (eps * p0)))


def test_karsi_basinc_salinimi_akustik():
    s = olcum('fast', 'test_bdf2', 'olc_akustik')
    print(f'BİLGİ {s}')
    assert s['l2'] <= Z8_AKUSTIK


# --- adlı ret ---------------------------------------------------------------------

def olc_ret():
    from tests.cfd_native.test_c3_onarim import _alan
    a = periyodik_dilim()
    U = _alan(a, HAVA)
    s = surucu(a)
    out = dict(baslamadan=hata_adi(s.step, 1e-6)[0])
    s.start(U)
    dt = min(float(x.min()) for x in s.local_dt(U, 1.0))
    out['dt_eksi'] = hata_adi(s.step, -dt)[0]
    out['dt_nan'] = hata_adi(s.step, float('nan'))[0]
    out['bilinmeyen'] = hata_adi(s.step, dt, dict(dorp=2.0))[0]
    out['aralik'] = hata_adi(s.step, dt, dict(drop=-1.0))[0]
    adim(s, dt)
    out['oran'] = hata_adi(s.step, 2.5 * dt)[0]
    out['yama'] = hata_adi(lambda: s.set_patch(1, p0=1e5))[0]
    out['yama_eksi'] = hata_adi(lambda: s.set_patch(1, p=-1.0))[0]
    once = s.state()['U'][0].copy()
    r = s.step(dt, dict(max_iterations=1, drop=9.0))
    out['yetmeyen'] = [r['reason'], bool((s.state()['U'][0] == once).all()), s.steps]
    b = [u.copy() for u in U]
    b[0][4] = 0.0
    out['fiziksiz'] = hata_adi(s.start, b)[0]
    out['gecmis'] = hata_adi(lambda: s.start(U, dt_back=1e-6))[0]
    return out


@pytest.mark.parametrize('cfg', YAPILAR)
def test_adli_ret(cfg):
    s = olcum(cfg, 'test_bdf2', 'olc_ret')
    print(f'BİLGİ {s}')
    assert s['yetmeyen'] == ['max_iterations', True, 1]   # kabul edilmedi, durum değişmedi
    for ad in ('dt_eksi', 'dt_nan', 'bilinmeyen', 'aralik', 'oran', 'yama', 'gecmis'):
        assert s[ad] == 'ValueError', (ad, s[ad])
    assert s['baslamadan'] not in ('KABUL',) and s['yama_eksi'] == 'MeshError'
    assert s['fiziksiz'] == 'EulerNonPhysicalStateError'

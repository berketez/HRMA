# -*- coding: utf-8 -*-
"""v3.1 CFD · örtük — satır örtük gevşetme (line_implicit.hpp).

ÖLÇÜTLER (koşumdan önce yazıldı):
  * yerel Δt ⟷ kâhin (``local_dt_axisym`` / ``local_dt_axial``)  : ≤ 1e-14
  * j-yönü blokları ⟷ kâhinin kurduğu bloklar                    : ≤ 1e-13
  * j-yönü ΔU ⟷ ``line_implicit_delta`` (viskozsuz ve viskoz)    : ≤ 1e-12
    BİR BİLEŞENDE TUTMADI, GEREKÇESİ ÖLÇÜLDÜ: bozulmuş alanda Δρ farkı
    4,6e-12…5,8e-12 (öteki üç bileşen ≤ 1e-13). Bloklar 1e-16 düzeyinde aynıdır;
    fark blok içi pivotlamadan gelir. Kısmi pivot birimli girişleri kıyaslar,
    enerji satırı (~1e9) kütle satırının (~1) önüne geçer ve Δρ'da ~3 basamak
    kaybolur. Aynı sistemin KESİN çözümüne (oransal aritmetikle artıklı
    iyileştirme) göre kâhinin kendi hatası da 4,3e-12, C++'ınki 3,0e-12'dir:
    iki yol da aynı sınırdadır. Bu yüzden Δρ için eşik 1e-11 ve ölçü KESİN
    çözümdür; ΔU yalnız sol taraftadır, kökü etkilemez.
  * iki yönlü birinci mertebe J₁·v ⟷ kâhin birinci mertebe
    kalıntısının merkezi farkı: göreli L2 ≤ 0,10 ve ağ inceldikçe AZALIR
    (|Â| Roe, kalıntı HLLC: fark O(yüz sıçraması))
  * iki yönlü gevşetme → aynı sistemin yoğun çözümü: 40 çevrimde ≤ 1e-10,
    tekdüze iniş; tek yönlü (yalnız j) aynı çevrimde daha kötü
  * i-bağlaşımı tek başınayken bir i-süpürmesi TAM çözümdür       : ≤ 1e-12
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import (YAPILAR, aos,
                                               baslangic, goreli, hata_adi,
                                               izgara_args, kahin_kalinti,
                                               karisik_durum, olcum,
                                               sivi_vaka, soa)


def _viskoz(g, k, U, wall_thermal, turbulansli):
    """(kâhin bloklarının girdisi, C++ sözlüğü) — μ(T) kâhinden."""
    import numpy as np

    from hrma.cfd import euler_core as ec
    from hrma.cfd import relax_implicit as ri
    from hrma.cfd.gas_transport import GasTransport
    from hrma.cfd.gradients import precompute_gradient_geometry
    gm, R = k['gamma'], k['R']
    # Test girdisi (ürün iddiası değil): μ büyütülmüştür ki viskoz blok
    # taşınımla aynı mertebede olsun ve bağlaması gerçekten sınansın.
    tr = GasTransport(gamma=gm, T_ref=k['T0'], mu_ref=5.0,
                      cp=gm * R / (gm - 1.0), prandtl=0.8,
                      prandtl_turbulent=0.9, viscosity_exponent=0.7,
                      sources={'mu_ref': 'test'})
    geom = ec.precompute_geometry(g)
    gg = precompute_gradient_geometry(g)
    w = ec.cons_to_prim_axisym(U, gm)
    T = w[..., 3] / (w[..., 0] * R)
    mu_t = (np.random.default_rng(2).uniform(0.0, 20.0, T.shape)
            if turbulansli else None)
    T_w = 900.0 if wall_thermal == 'isothermal' else None
    kahin = ri.viscous_jacobian_blocks(U, g, geom, gg, gm, R, tr,
                                       wall_thermal=wall_thermal, T_wall=T_w,
                                       mu_t=mu_t)
    d = gg['t_j'] * gg['len_j'][..., None]
    nj = geom['n_hat_j'][:, 1:-1]
    b, nw = gg['b_j_hi'], geom['wall_n_hat']
    Tw = np.full(g.ni, T_w) if T_w else T[:, -1]
    sozluk = dict(
        mu=np.ascontiguousarray(tr.viscosity(T)), mu_t=mu_t,
        mu_wall=np.ascontiguousarray(tr.viscosity(Tw)),
        d_j=np.abs(d[..., 0] * nj[..., 0] + d[..., 1] * nj[..., 1]),
        d_wall=np.abs(b[:, 0] * nw[:, 0] + b[:, 1] * nw[:, 1]),
        cp=tr.cp, prandtl=tr.prandtl, prandtl_turbulent=tr.prandtl_turbulent,
        R=R, wall_thermal=wall_thermal)
    return kahin, sozluk


def _kesin(blok, b, tur=4):
    """Kolon sistemlerinin çift duyarlığa yuvarlanmış KESİN çözümü.

    Artık oransal aritmetikle (Fraction) hatasız hesaplanır; dengelenmiş
    LAPACK çözümü yaklaşık ters olarak kullanılır (yinelemeli iyileştirme).
    """
    from fractions import Fraction as F

    import numpy as np
    ni, nj, _ = b.shape
    S = np.tile([1.0, 1e3, 1e3, 1e6], nj)
    x = np.empty_like(b)
    for i in range(ni):
        A = np.zeros((4 * nj, 4 * nj))
        for j in range(nj):
            s = slice(4 * j, 4 * j + 4)
            A[s, s] = blok['di'][i, j]
            if j:
                A[s, 4 * j - 4:4 * j] = blok['lo'][i, j - 1]
            if j < nj - 1:
                A[s, 4 * j + 4:4 * j + 8] = blok['up'][i, j]
        As = A * S[None, :] / S[:, None]
        rhs = b[i].reshape(-1)
        y = np.linalg.solve(As, rhs / S) * S
        for _ in range(tur):
            art = np.array([float(F(rhs[q]) - sum(
                (F(A[q, c]) * F(y[c]) for c in np.nonzero(A[q])[0]), F(0)))
                for q in range(4 * nj)])
            y = y + np.linalg.solve(As, art / S) * S
        x[i] = y.reshape(nj, 4)
    return x


def olc_line_j():
    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd import euler_core as ec
    from hrma.cfd import relax_implicit as ri
    im = mod.implicit
    g, k = sivi_vaka()
    gm = k['gamma']
    geom = ec.precompute_geometry(g)
    f = kahin_kalinti(g, k)
    yakala = {}
    asil = ri.solve_block_tridiag

    def casus(lo, di, up, b):
        yakala.update(lo=lo, di=di, up=up)
        return asil(lo, di, up, b)

    ri.solve_block_tridiag = casus
    sonuc = {'dt': [], 'kiyas': [], 'kesin': []}
    for ad, U in (('izantropik', baslangic(g, k)), ('karisik', karisik_durum(g, k))):
        u = soa(U)
        r = f(u)[0]
        sonuc['dt'].append(goreli(
            im.local_dt(u, *izgara_args(g), gm, 0.7, 'all'),
            ec.local_dt_axisym(U, g, gm, 0.7)))
        sonuc['dt'].append(goreli(
            im.local_dt(u, *izgara_args(g), gm, 25.0, 'axial'),
            ri.local_dt_axial(U, g, gm, 25.0, geom['area_i'])))
        for cfl in (0.5, 25.0, 1.0e4):
            dt = np.ascontiguousarray(
                ri.local_dt_axial(U, g, gm, cfl, geom['area_i']))
            for visk in (None, ('adiabatic', False), ('isothermal', False),
                         ('isothermal', True)):
                kb = kc = None
                if visk:
                    kb, kc = _viskoz(g, k, U, *visk)
                bek = ri.line_implicit_delta(U, aos(r), g, geom, gm, dt,
                                             viscous_blocks=kb)
                dU, D, S, N = im.line_implicit_j(u, r, *izgara_args(g), gm, dt,
                                                 viscous=kc, return_blocks=True)
                blok = max(goreli(D, yakala['di']),
                           goreli(S[:, 1:], yakala['lo']),
                           goreli(N[:, :-1], yakala['up']))
                sonuc['kiyas'].append({
                    'durum': ad, 'cfl': cfl, 'visk': visk, 'blok': blok,
                    'dU': [goreli(dU[q], soa(bek)[q]) for q in range(4)]})
                if visk is None and ad == 'karisik':
                    tam = _kesin(yakala, aos(r) * g.volume[..., None])
                    sonuc['kesin'].append(
                        {'cfl': cfl,
                         'cpp': goreli(dU[0], tam[..., 0]),
                         'kahin': goreli(bek[..., 0], tam[..., 0])})
    ri.solve_block_tridiag = asil

    u = soa(karisik_durum(g, k))
    r = f(u)[0]
    dt = im.local_dt(u, *izgara_args(g), gm, 1.0, 'axial')
    ters = u.copy()
    ters[3, 5, 7] = 0.0
    _, kc = _viskoz(g, k, aos(u), 'adiabatic', False)
    eksik = {a: b for a, b in kc.items() if a != 'mu_wall'}
    sonuc['ret'] = {
        'basinc': hata_adi(im.line_implicit_j, ters, r, *izgara_args(g), gm, dt),
        'dt': hata_adi(im.line_implicit_j, u, r, *izgara_args(g), gm, -dt),
        'bicim': hata_adi(im.line_implicit_j, u, r[:, :-1].copy(),
                          *izgara_args(g), gm, dt),
        'eksik': hata_adi(im.line_implicit_j, u, r, *izgara_args(g), gm, dt,
                          viscous=eksik),
        'duvar_tipi': hata_adi(im.line_implicit_j, u, r, *izgara_args(g), gm,
                               dt, viscous=dict(kc, wall_thermal='ilik')),
    }
    return sonuc


def _yogun(B, vdt):
    """Beş noktalı blok sistemi yoğun matrise açar (hücre öncelikli)."""
    import numpy as np
    ni, nj = vdt.shape
    n = ni * nj
    A = np.zeros((4 * n, 4 * n))
    for i in range(ni):
        for j in range(nj):
            c = i * nj + j
            s = slice(4 * c, 4 * c + 4)
            A[s, s] = B['D'][i, j] + vdt[i, j] * np.eye(4)
            for ad, var, kom in (('S', j > 0, c - 1), ('N', j < nj - 1, c + 1),
                                 ('W', i > 0, c - nj), ('E', i < ni - 1, c + nj)):
                if var:
                    A[s, 4 * kom:4 * kom + 4] = B[ad][i, j]
    return A


def olc_iki_yon():
    import hrma_cfd_native as mod
    import numpy as np
    im = mod.implicit
    sonuc = {'J1': {}}
    # 1. J₁·v ⟷ kâhinin BİRİNCİ mertebe kalıntısının merkezi farkı. v pürüzsüz
    #    rastgele alan; durum yakınsak birinci mertebe çözüme yakın (izantropik).
    for (ni, nj) in ((30, 6), (60, 12), (120, 24)):
        g, k = sivi_vaka(ni, nj)
        U = baslangic(g, k)
        u = soa(U)
        S = np.array([np.max(np.abs(u[0]))] + [np.max(np.abs(u[1]))] * 2
                     + [np.max(np.abs(u[3]))])
        z = np.linspace(0, 1, ni)[:, None]
        y = (np.arange(nj)[None, :] + 0.5) / nj
        v = np.stack([S[q] * u[0] / S[0] * np.cos((q + 1) * np.pi * z + q)
                      * np.cos(np.pi * y) for q in range(4)])
        f1 = kahin_kalinti(g, k, second_order=False)
        h = 1e-6
        fd = -(f1(u + h * v)[0] - f1(u - h * v)[0]) / (2 * h) * g.volume
        B = im.assemble_two_way(u, *izgara_args(g), k['gamma'], k['R'],
                                k['P0'], k['T0'])
        A = _yogun(B, np.zeros((ni, nj))) if ni <= 60 else None
        if A is None:
            # yoğun matris 120×24'te gereksiz büyük: blok çarpımı elle
            va = aos(v)
            Jv = np.einsum('ijab,ijb->ija', B['D'], va)
            Jv[:, 1:] += np.einsum('ijab,ijb->ija', B['S'][:, 1:], va[:, :-1])
            Jv[:, :-1] += np.einsum('ijab,ijb->ija', B['N'][:, :-1], va[:, 1:])
            Jv[1:] += np.einsum('ijab,ijb->ija', B['W'][1:], va[:-1])
            Jv[:-1] += np.einsum('ijab,ijb->ija', B['E'][:-1], va[1:])
        else:
            Jv = (A @ aos(v).reshape(-1)).reshape(ni, nj, 4)
        Jv = soa(Jv)
        sonuc['J1'][f'{ni}x{nj}'] = [
            float(np.linalg.norm(Jv[q] - fd[q]) / np.linalg.norm(fd[q]))
            for q in range(4)]

    # 2. Gevşetme → yoğun çözüm (24×8, CFL 50, bozulmuş durum)
    g, k = sivi_vaka(24, 8)
    u = soa(karisik_durum(g, k))
    B = im.assemble_two_way(u, *izgara_args(g), k['gamma'], k['R'], k['P0'],
                            k['T0'], delta_rel=0.05)
    dt = im.local_dt(u, *izgara_args(g), k['gamma'], 50.0, 'all')
    vdt = np.ascontiguousarray(g.volume / dt)
    A = _yogun(B, vdt)
    r = np.random.default_rng(4)
    olc = np.array([1.0, 1e3, 1e3, 1e7])
    b = r.standard_normal((g.ni, g.nj, 4)) * olc * g.volume[..., None] * 1e3
    tam = np.linalg.solve(A, b.reshape(-1)).reshape(b.shape)
    b = np.ascontiguousarray(b)

    def hata(x):
        return max(goreli(x[..., q], tam[..., q]) for q in range(4))

    cevrim = (1, 2, 4, 8, 16, 40)
    sonuc['iki_yon'] = [hata(im.relax_two_way(B, vdt, b, c)) for c in cevrim]
    sonuc['yalniz_j'] = [hata(im.relax_two_way(B, vdt, b, c, i_lines=False))
                         for c in cevrim]
    # 3. j-bağlaşımı yokken i-satırları tam çözüm: tek çevrim yeter.
    B1 = dict(B, S=np.zeros_like(B['S']), N=np.zeros_like(B['N']))
    x1 = im.relax_two_way(B1, vdt, b, 1)
    t1 = np.linalg.solve(_yogun(B1, vdt), b.reshape(-1)).reshape(b.shape)
    sonuc['i_tam'] = max(goreli(x1[..., q], t1[..., q]) for q in range(4))
    # 4. Doğrusallık (GMRES önkoşulu olabilmesinin şartı)
    c = np.ascontiguousarray(r.standard_normal(b.shape) * olc)
    M = lambda q: im.relax_two_way(B, vdt, q, 2)      # noqa: E731
    sonuc['dogrusal'] = max(goreli((M(2.0 * b - 3.0 * c))[..., q],
                                   (2.0 * M(b) - 3.0 * M(c))[..., q])
                            for q in range(4))
    # 5. V/Δt = 0 ve sıfır blok → tekil, adlı hata
    sifir = {a: np.zeros_like(x) for a, x in B.items()}
    sonuc['tekil'] = hata_adi(im.relax_two_way, sifir, np.zeros_like(vdt), b, 1)
    # 6. Viskoz iki yönlü: d_i verilince i-bağlaşımına da girer
    _, kc = _viskoz(g, k, aos(u), 'adiabatic', False)
    di = np.ascontiguousarray(np.abs(np.diff(g.z_centers, axis=0)))
    say = lambda v: im.assemble_two_way(                # noqa: E731
        u, *izgara_args(g), k['gamma'], k['R'], k['P0'], k['T0'], viscous=v)
    B0, Bj, Bij = say(None), say(kc), say(dict(kc, d_i=di))
    sonuc['visk_i'] = [float(np.max(np.abs(Bj['E'] - B0['E']))),
                       float(np.max(np.abs(Bij['E'] - B0['E'])))]
    # Viskoz akı sabit (u, T) alanında sıfırdır: blokların satır toplamı,
    # tekdüze hız/sıcaklıkta duvar dışındaki hücrelerde ∂/∂U → 0 verir.
    W = np.empty((g.ni, g.nj, 4))
    W[...] = (2.0, 300.0, 0.0, 2.0 * k['R'] * 2000.0)
    from hrma.cfd.euler_core import prim_to_cons_axisym
    u0 = soa(prim_to_cons_axisym(*np.moveaxis(W, -1, 0), k['gamma']))
    kc0 = dict(kc, mu=np.full((g.ni, g.nj), 5.0), mu_wall=np.full(g.ni, 5.0),
               d_i=di)
    fark = [im.assemble_two_way(u0, *izgara_args(g), k['gamma'], k['R'],
                                k['P0'], k['T0'], viscous=v)
            for v in (None, kc0)]
    V = {a: fark[1][a] - fark[0][a] for a in 'DSNWE'}
    top = sum(V[a] for a in 'DSNWE')[:, :-1]
    sonuc['visk_satir'] = float(np.max(np.abs(top) / np.max(
        np.abs(V['D'][:, :-1]), axis=(0, 1))[None, None].clip(1e-300)))
    return sonuc


@pytest.fixture(scope='module', params=YAPILAR)
def line_j(request):
    return olcum(request.param, 'test_ortuk_satir', 'olc_line_j')


@pytest.fixture(scope='module', params=YAPILAR)
def iki(request):
    return olcum(request.param, 'test_ortuk_satir', 'olc_iki_yon')


def test_yerel_zaman_adimi_kahinle(line_j):
    assert max(line_j['dt']) <= 1e-14


def test_j_yonu_bloklari_ve_dU_kahinle(line_j):
    assert len(line_j['kiyas']) == 24
    for s in line_j['kiyas']:
        assert s['blok'] <= 1e-13, s
        assert max(s['dU'][1:]) <= 1e-12, s
        assert s['dU'][0] <= (1e-12 if s['durum'] == 'izantropik' else 1e-11), s


def test_drho_kesin_cozume_kahin_kadar_yakin(line_j):
    """Δρ'daki 1e-12 aşımı C++'a özgü değil: KESİN çözüme iki yol da yakın."""
    assert len(line_j['kesin']) == 3
    for s in line_j['kesin']:
        assert s['cpp'] <= 1e-11, s
        assert s['kahin'] <= 1e-11, s


def test_j_yonu_bozuk_girdi_adiyla(line_j):
    ret = line_j['ret']
    assert all(v[0] == 'ValueError' for v in ret.values()), ret
    assert '(5, 7)' in ret['basinc'][1]          # hangi hücre olduğu yazılı
    assert 'mu_wall' in ret['eksik'][1]


def test_birinci_mertebe_dogrusallastirma(iki):
    """J₁ kâhin kalıntısının türevine yakındır ve ağ inceldikçe yaklaşır."""
    J = iki['J1']
    assert max(J['60x12']) <= 0.10, J
    assert max(J['120x24']) < max(J['60x12']) < max(J['30x6']), J


def test_iki_yonlu_gevsetme_yogun_cozume_iner(iki):
    # Ölçütün (1e-10) altına inince yuvarlama tabanındadır (ölçülen 1,4e-12);
    # tekdüzelik oraya kadar istenir.
    e = iki['iki_yon']
    assert all(b < a or b <= 1e-10 for a, b in zip(e, e[1:])), e
    assert e[-1] <= 1e-10, e


def test_i_satirlari_ise_yarar(iki):
    """Aynı çevrim sayısında iki yön, yalnız j-satırlarından daha yakındır."""
    assert iki['iki_yon'][1] < iki['yalniz_j'][1]
    assert iki['i_tam'] <= 1e-12


def test_gevsetme_dogrusal_islec(iki):
    assert iki['dogrusal'] <= 1e-12


def test_tekil_sistem_adli(iki):
    assert iki['tekil'][0] == 'SingularBlockError'


def test_viskoz_i_baglasimi_istege_bagli(iki):
    j_yalniz, iki_yon = iki['visk_i']
    assert j_yalniz == 0.0 and iki_yon > 0.0
    assert iki['visk_satir'] <= 1e-10

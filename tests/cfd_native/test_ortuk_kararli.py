# -*- coding: utf-8 -*-
"""v3.1 CFD · örtük — kararlı hâl sürücüsü, uçtan uca (krylov.hpp).

Kalıntı Python kâhinidir (``residual_axisym``, canlı minmod + hücre şok
sensörü; pybind geri çağırması); çözülen kök bu yüzden ÜRÜNÜN bugünkü köküdür.

ÖLÇÜTLER (koşumdan önce yazıldı):
  * sıvı lülesi 60×12, derin yakınsamış açık yola (tol 1e-12) göre alan farkı
    ≤ 1e-8 (değişken başına maks|ΔU|/maks|U|), iki yöntemde de
  * ürün toleransında (kalıntı 1e-8, bant 1e-9) kalıntı çağrısı açık yoldan AZ
  * dönen alanın kalıntısı KÂHİNLE yeniden ölçülünce de < 1e-8 ve bildirilen
    sayıyla aynı (≤ 1e-12 göreli); giriş–çıkış debi farkı ≤ 1e-9
  * başarısız koşu adıyla biter; dönen alan her zaman fizikseldir

ŞOKLU LÜLE: kâhinin açık yolu burada eğim dondurma gerektiriyor
(tests/cfd/conftest.py SOK_COZUCU, tol 2e-6). Newton–Krylov canlı minmod
kökünü 1e-8'e indirir; doğruluk kâhin kalıntısıyla ölçülür (kök tanımı).

ÇAĞRI SAYILARI (22 Ara 2026, M4 Max yüklü; bilgi, ölçüt değil): açık 5286,
kâhin satır örtük 4759, iki yönlü satır 160, Newton–Krylov 227.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import (YAPILAR, SIVI_GAZ, alan_farki,
                                               aos, baslangic, hata_adi,
                                               izgara_args, kahin_kalinti,
                                               olcum, sivi_vaka, soa)


def _coz(im, g, k, f=None, U0=None, Pb=None, mon=3, **secenek):
    return im.solve_steady(
        kahin_kalinti(g, k, Pb) if f is None else f,
        soa(baslangic(g, k, Pb)) if U0 is None else U0, *izgara_args(g),
        k['gamma'], k['R'], k['P0'], k['T0'], Pb=Pb,
        length=float(g.Z[-1, 0] - g.Z[0, 0]), num_monitors=mon,
        options=secenek)


def _acik(g, k, **kw):
    """Kâhin açık yol: (SoA alan, iterasyon, kalıntı çağrısı, süre)."""
    from hrma.cfd import steady as st
    from hrma.cfd.euler_core import prim_to_cons_axisym
    say = [0]
    asil = st.residual_axisym

    def sayan(*a, **b):
        say[0] += 1
        return asil(*a, **b)

    st.residual_axisym = sayan
    try:
        r = st.solve_steady_axisym(g, k['P0'], k['T0'], k['gamma'], k['R'],
                                   **dict(dict(boundary_order=1), **kw))
    finally:
        st.residual_axisym = asil
    q = r['fields']
    U = prim_to_cons_axisym(q['rho_kg_m3'], q['u_z_m_s'], q['u_r_m_s'],
                            q['pressure_Pa'], k['gamma'])
    return {'U': soa(U), 'converged': bool(r['converged']),
            'iterasyon': int(r['iterations']), 'cagri': say[0],
            'sure': float(r['runtime_s'])}


def _ozet(im, g, k, s, Pb=None):
    """Dönen alanı KÂHİNLE yeniden ölçer (bildirilen sayıya güvenmez)."""
    import numpy as np
    R, izl = kahin_kalinti(g, k, Pb)(s['U'])
    olcek = (k['P0'] / (k['R'] * k['T0'])
             * np.sqrt(k['gamma'] * k['R'] * k['T0'])
             / float(g.Z[-1, 0] - g.Z[0, 0]))
    nrm = float(np.sqrt(np.sum(R[0] ** 2 * g.volume) / np.sum(g.volume)) / olcek)
    return {'converged': s['converged'], 'neden': s['reason'],
            'cagri': s['residual_calls'], 'adim': len(s['steps']) - 1,
            'kalinti': s['steps'][-1]['residual'], 'kalinti_kahin': nrm,
            'debi_farki': float(abs(izl[0] - izl[1]) / abs(izl[0])),
            'sure_geri_cagirma': s['callback_seconds'],
            'sure_cekirdek': s['kernel_seconds']}


def olc_sivi():
    import hrma_cfd_native as mod
    im = mod.implicit
    g, k = sivi_vaka()
    derin = _acik(g, k, tol_res=1e-12, settle_tol=1e-11)
    urun = _acik(g, k)
    s = {'derin': [derin['converged'], derin['iterasyon']],
         'urun': {a: urun[a] for a in ('converged', 'iterasyon', 'cagri',
                                       'sure')}}
    for ad in ('newton_krylov', 'two_way_line'):
        r = _coz(im, g, k, method=ad)
        o = _ozet(im, g, k, r)
        rd = _coz(im, g, k, method=ad, tol_residual=1e-11, settle_tol=1e-11,
                  max_steps=1000)
        o.update(derin_neden=rd['reason'], derin_cagri=rd['residual_calls'],
                 alan=alan_farki(rd['U'], derin['U']),
                 alan_urun=alan_farki(r['U'], derin['U']))
        s[ad] = o
    return s


def olc_sok():
    import hrma_cfd_native as mod

    from tests.cfd.conftest import (LULE_GAMMA, LULE_P0, LULE_PB_SOK, LULE_R,
                                    LULE_T0, lule_gridi)
    im = mod.implicit
    k = dict(P0=LULE_P0, T0=LULE_T0, gamma=LULE_GAMMA, R=LULE_R)
    g = lule_gridi(60, 12)
    r = _coz(im, g, k, Pb=LULE_PB_SOK)
    o = _ozet(im, g, k, r, Pb=LULE_PB_SOK)
    import numpy as np
    w = aos(r['U'])
    M = (np.hypot(w[..., 1], w[..., 2]) / w[..., 0]
         / np.sqrt(k['gamma'] * (k['gamma'] - 1.0)
                   * (w[..., 3] / w[..., 0]
                      - 0.5 * (w[..., 1] ** 2 + w[..., 2] ** 2)
                      / w[..., 0] ** 2)))
    o['mach'] = [float(M[:, 0].max()), float(M[-1].max())]
    return o


def olc_ret():
    import hrma_cfd_native as mod
    import numpy as np
    im = mod.implicit
    g, k = sivi_vaka(24, 6)
    f = kahin_kalinti(g, k)
    U0 = soa(baslangic(g, k))
    s = {}

    def al(ad, r):
        U = r['U']
        ke = 0.5 * (U[1] ** 2 + U[2] ** 2) / U[0]
        s[ad] = {'neden': r['reason'], 'converged': r['converged'],
                 'adim': len(r['steps']), 'hucre': r['bad_cell'],
                 'fiziksel': bool(np.isfinite(U).all() and (U[0] > 0).all()
                                  and (U[3] > ke).all()),
                 'cagri': r['residual_calls'], 'ret': r['rejected_steps']}
        return r

    kotu = U0.copy()
    kotu[3, 4, 2] = -1.0
    s['kotu_ayni'] = bool(np.array_equal(al('kotu', _coz(im, g, k, f, kotu))['U'],
                                         kotu))
    al('hep_yok', _coz(im, g, k, lambda u: None))
    al('nan', _coz(im, g, k, lambda u: (np.full_like(u, np.nan), np.zeros(3))))
    sayac = [0]

    def sonra_yok(u):
        sayac[0] += 1
        return f(u) if sayac[0] <= 4 else None

    son = al('sonra_yok', _coz(im, g, k, sonra_yok))
    s['sonra_yok_ilerledi'] = not np.array_equal(son['U'], U0)
    al('adim', _coz(im, g, k, f, max_steps=2))
    al('cagri', _coz(im, g, k, f, max_residual_calls=20))
    s['istisna'] = hata_adi(_coz, im, g, k, lambda u: 1 / 0)
    s['bicim'] = hata_adi(_coz, im, g, k, lambda u: (u[:3].copy(), np.zeros(3)))
    s['izleme_eksik'] = hata_adi(_coz, im, g, k,
                                 lambda u: (f(u)[0], np.zeros(2)))
    s['secenek'] = hata_adi(_coz, im, g, k, f, forcing_max=2.0)
    # Geri çağırma dizisi sürücünün iç belleği DEĞİL: bozmak koşuyu etkilemez.
    def bozan(u):
        cikti = f(u)
        u[:] = np.nan
        return cikti
    a, b = _coz(im, g, k, f), _coz(im, g, k, bozan)
    s['bozan_ayni'] = bool(np.array_equal(a['U'], b['U']))
    s['belirlenimci'] = bool(np.array_equal(a['U'], _coz(im, g, k, f)['U']))
    s['yakinsak'] = a['reason']
    return s


def olc_fast():
    """``fast`` yapısı (FMA + vektörleştirme): sahte kayan nokta istisnası yok."""
    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd import euler_core as ec
    from hrma.cfd import relax_implicit as ri

    from tests.cfd_native.test_ortuk_ortak import goreli, karisik_durum
    im = mod.implicit
    g, k = sivi_vaka()
    U = karisik_durum(g, k)
    u, r = soa(U), kahin_kalinti(g, k)(soa(U))[0]
    dt = np.ascontiguousarray(ec.local_dt_axisym(U, g, k['gamma'], 25.0))
    bek = ri.line_implicit_delta(U, aos(r), g, ec.precompute_geometry(g),
                                 k['gamma'], dt)
    dU = im.line_implicit_j(u, r, *izgara_args(g), k['gamma'], dt)
    w = np.ascontiguousarray(ec.cons_to_prim_axisym(U, k['gamma']).reshape(-1, 4))
    n = np.tile([1.0, 0.0], (len(w), 1))
    im.flux_jacobian(w, n, k['gamma'], 'absolute', 0.0)
    a, b = _coz(im, g, k), _coz(im, g, k, method='two_way_line')
    return {'line_j': max(goreli(dU[q], soa(bek)[q]) for q in range(4)),
            'neden': [a['reason'], b['reason']],
            'iki_yontem': alan_farki(a['U'], b['U'])}


@pytest.fixture(scope='module', params=YAPILAR)
def sivi(request):
    return olcum(request.param, 'test_ortuk_kararli', 'olc_sivi')


@pytest.fixture(scope='module', params=YAPILAR)
def ret(request):
    return olcum(request.param, 'test_ortuk_kararli', 'olc_ret')


YONTEMLER = ('newton_krylov', 'two_way_line')


def test_kahin_tabani(sivi):
    """Karşılaştırma tabanı ürün ucunun yayımladığı koşudur (2643 iterasyon)."""
    assert sivi['derin'][0] and sivi['urun']['converged']
    assert sivi['urun']['iterasyon'] == 2643
    assert sivi['urun']['cagri'] == 2 * 2643


@pytest.mark.parametrize('ad', YONTEMLER)
def test_ayni_kararli_cozum(sivi, ad):
    s = sivi[ad]
    assert s['derin_neden'] == 'converged', s
    assert s['alan'] <= 1e-8, s


@pytest.mark.parametrize('ad', YONTEMLER)
def test_daha_az_kalinti_cagrisi(sivi, ad):
    s = sivi[ad]
    assert s['converged'] and s['cagri'] < sivi['urun']['cagri'], s
    print(f"BİLGİ {ad}: {s['cagri']} çağrı (açık {sivi['urun']['cagri']}), "
          f"geri çağırma {s['sure_geri_cagirma']:.3f} s + çekirdek "
          f"{s['sure_cekirdek']:.3f} s (açık {sivi['urun']['sure']:.3f} s)")


@pytest.mark.parametrize('ad', YONTEMLER)
def test_hukum_kahinle_dogrulanir(sivi, ad):
    s = sivi[ad]
    assert s['kalinti_kahin'] < 1e-8, s
    assert s['kalinti'] == pytest.approx(s['kalinti_kahin'], rel=1e-12)
    assert s['debi_farki'] <= 1e-9, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_soklu_lule_canli_minmod_koku(cfg):
    s = olcum(cfg, 'test_ortuk_kararli', 'olc_sok')
    assert s['neden'] == 'converged', s
    assert s['kalinti_kahin'] < 1e-8 and s['debi_farki'] <= 1e-9, s
    # İç normal şok: ıraksakta süpersonik, çıkışta ses altı.
    assert s['mach'][0] > 1.2 and s['mach'][1] < 1.0, s


def test_adli_duruslar(ret):
    b = {'kotu': 'nonphysical_initial_state', 'hep_yok': 'residual_nonfinite',
         'nan': 'residual_nonfinite', 'sonra_yok': 'cfl_floor',
         'adim': 'max_steps', 'cagri': 'max_residual_calls'}
    for ad, neden in b.items():
        assert ret[ad]['neden'] == neden and not ret[ad]['converged'], ad
    assert ret['kotu']['hucre'] == 4 * 6 + 2 and ret['kotu_ayni']
    assert all(ret[ad]['fiziksel'] for ad in b if ad != 'kotu')
    assert ret['sonra_yok']['ret'] > 0 and ret['sonra_yok_ilerledi']
    assert ret['yakinsak'] == 'converged'


def test_geri_cagirma_hatasi_yutulmaz(ret):
    assert ret['istisna'][0] == 'ZeroDivisionError'
    for ad in ('bicim', 'izleme_eksik', 'secenek'):
        assert ret[ad][0] == 'ValueError', (ad, ret[ad])


def test_ic_bellek_korunur_ve_belirlenimci(ret):
    assert ret['bozan_ayni'] and ret['belirlenimci']


def test_fast_yapisi_sahte_istisna_uretmez():
    """fast: aynı kök, aynı satır çözümü (FMA payıyla ≤ 1e-10); istisna yok."""
    s = olcum('fast', 'test_ortuk_kararli', 'olc_fast')
    assert s['line_j'] <= 1e-10, s
    assert s['neden'] == ['converged', 'converged'], s
    assert s['iki_yontem'] <= 1e-7, s     # ürün toleransında durmuş iki koşu


def test_gaz_sabitleri_istekten():
    assert SIVI_GAZ['P0'] == 5.0e6 and 1.0 < SIVI_GAZ['gamma'] < 2.0

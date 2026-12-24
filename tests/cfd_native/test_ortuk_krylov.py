# -*- coding: utf-8 -*-
"""v3.1 CFD · örtük — esnek GMRES (krylov.hpp).

ÖLÇÜTLER (koşumdan önce yazıldı): yoğun LAPACK çözümüne göreli ≤ 1e-10;
bildirilen artık ⟷ gerçek artık farkı ≤ 1e-10; k farklı özdeğerli
köşegenlenebilir matriste en çok k iterasyon (Krylov uzayının tanımı);
tam ters önkoşulla 1 iterasyon.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import (YAPILAR, goreli, hata_adi,
                                               olcum)


def olc_gmres():
    import hrma_cfd_native as mod
    import numpy as np
    gm = mod.implicit.gmres
    r = np.random.default_rng(12)
    n = 60
    A = r.standard_normal((n, n)) + 1.5 * np.sqrt(n) * np.eye(n)
    b = r.standard_normal(n)
    tam = np.linalg.solve(A, b)
    say = [0]

    def mv(v):
        say[0] += 1
        return A @ v

    x, bilgi = gm(mv, b, rtol=1e-13, max_iterations=n)
    s = {'yogun': goreli(x, tam), 'bilgi': bilgi, 'cagri': say[0],
         'gercek_artik': float(np.linalg.norm(b - A @ x) / np.linalg.norm(b))}
    # Erken duruş: bildirilen artık gerçek artıkla aynı olmalı
    x, bilgi = gm(mv, b, rtol=1e-3, max_iterations=n)
    s['erken'] = [bilgi['relative_residual'],
                  float(np.linalg.norm(b - A @ x) / np.linalg.norm(b)),
                  bilgi['status']]
    x, bilgi = gm(mv, b, rtol=1e-30, max_iterations=5)
    s['butce'] = [bilgi['iterations'], bilgi['status']]
    # Sabit olmayan önkoşul değil: tam ters → 1 iterasyon
    T = np.linalg.inv(A)
    x, bilgi = gm(mv, b, precond=lambda v: T @ v, rtol=1e-12)
    s['tam_ters'] = [bilgi['iterations'], goreli(x, tam)]
    # 3 farklı özdeğer (normal olmayan özvektör tabanı) → ≤ 3 iterasyon
    Q = r.standard_normal((n, n)) + 4 * np.sqrt(n) * np.eye(n)
    D = np.diag(np.repeat([1.0, 5.0, -3.0], n // 3))
    K = Q @ D @ np.linalg.inv(Q)
    x, bilgi = gm(lambda v: K @ v, b, rtol=1e-11, max_iterations=30)
    s['uc_ozdeger'] = [bilgi['iterations'], goreli(x, np.linalg.solve(K, b))]
    # Sıfır sağ taraf, durgunluk (A = kaydırma: Krylov uzayı x'i içermez), NaN
    s['sifir'] = [gm(mv, np.zeros(n))[1], float(np.max(np.abs(
        gm(mv, np.zeros(n))[0])))]
    s['durgun'] = gm(lambda v: np.zeros(n), b)[1]
    s['nan'] = gm(lambda v: np.full(n, np.nan), b)[1]['status']
    s['istisna'] = hata_adi(gm, lambda v: 1 / 0, b)
    s['bicim'] = hata_adi(gm, lambda v: v[:-1].copy(), b)
    s['alt_uzay'] = hata_adi(gm, mv, b, max_iterations=0)
    # Geri çağırmadan sonra NumPy'nin kendi NaN'ı süreci öldürmez (tuzak sızmaz)
    with np.errstate(all='ignore'):
        s['numpy_nan'] = bool(np.isnan(np.float64(0.0) / np.float64(0.0)))
    return s


@pytest.fixture(scope='module', params=YAPILAR)
def g(request):
    return olcum(request.param, 'test_ortuk_krylov', 'olc_gmres')


def test_yogun_cozum(g):
    assert g['yogun'] <= 1e-10
    assert g['gercek_artik'] <= 1e-10
    assert g['bilgi']['status'] == 'converged'
    assert g['cagri'] == g['bilgi']['iterations']


def test_bildirilen_artik_gercek(g):
    bildirilen, gercek, durum = g['erken']
    assert durum == 'converged' and bildirilen <= 1e-3
    assert abs(bildirilen - gercek) <= 1e-10


def test_butce_ve_onkosul(g):
    assert g['butce'] == [5, 'max_iterations']
    it, fark = g['tam_ters']
    assert it == 1 and fark <= 1e-10


def test_ozdeger_sayisi_kadar_iterasyon(g):
    it, fark = g['uc_ozdeger']
    assert it <= 3 and fark <= 1e-9


def test_bozuk_durumlar_adli(g):
    bilgi, buyukluk = g['sifir']
    assert bilgi['status'] == 'converged' and bilgi['iterations'] == 0
    assert buyukluk == 0.0
    assert g['durgun']['status'] == 'stagnated'
    assert g['nan'] == 'nonfinite'
    assert g['istisna'][0] == 'ZeroDivisionError'     # geri çağırma hatası yutulmaz
    assert g['bicim'][0] == 'ValueError'
    assert g['alt_uzay'][0] == 'ValueError'
    assert g['numpy_nan']

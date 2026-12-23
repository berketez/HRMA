# -*- coding: utf-8 -*-
"""v3.1 CFD · örtük — blok üç köşegen çözücü (block_tridiag.hpp).

Kâhinler: (1) yoğun matris çözümü (LAPACK, bütün sistem tek matris),
(2) ``hrma.cfd.implicit.solve_block_tridiag``.

ÖLÇÜT (koşumdan önce yazıldı): iyi koşullu (blok köşegen baskın) sistemlerde
göreli fark ≤ 1e-12 (SOZLESME.md kâhin toleransı; 48 blokluk elemede
yuvarlama ~N·m·eps ≈ 4e-14, pay ~25×).
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import (YAPILAR, goreli, hata_adi,
                                               olcum)

ESIK = 1e-12


def _sistem(r, B, N, m, olcekli=False):
    """Blok köşegen baskın rastgele sistem; ``olcekli``: korunum birimleri."""
    import numpy as np
    lo = r.standard_normal((B, N - 1, m, m))
    up = r.standard_normal((B, N - 1, m, m))
    di = r.standard_normal((B, N, m, m)) + 4.0 * m * np.eye(m)
    b = r.standard_normal((B, N, m))
    if olcekli:
        # Satır/sütun ölçekleri ρ, ρu, ρu, ρE büyüklükleri (1, 1e3, 1e3, 1e7):
        # örtük sistemin gerçek birim yayılımı.
        s = np.array([1.0, 1e3, 1e3, 1e7])[:m]
        lo, up, di = (x * s[:, None] / s[None, :] for x in (lo, up, di))
        b = b * s
    return (np.ascontiguousarray(lo), np.ascontiguousarray(di),
            np.ascontiguousarray(up), np.ascontiguousarray(b))


def _yogun_coz(lo, di, up, b):
    import numpy as np
    B, N, m = b.shape
    x = np.empty_like(b)
    for s in range(B):
        A = np.zeros((N * m, N * m))
        for k in range(N):
            A[k * m:(k + 1) * m, k * m:(k + 1) * m] = di[s, k]
            if k:
                A[k * m:(k + 1) * m, (k - 1) * m:k * m] = lo[s, k - 1]
            if k < N - 1:
                A[k * m:(k + 1) * m, (k + 1) * m:(k + 2) * m] = up[s, k]
        x[s] = np.linalg.solve(A, b[s].reshape(-1)).reshape(N, m)
    return x


def olc_blok():
    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd.implicit import solve_block_tridiag as kahin
    im = mod.implicit
    r = np.random.default_rng(31)
    kiyas = []
    for m in (1, 4):
        for N in (1, 2, 7, 48):
            for olcekli in (False, True):
                s = _sistem(r, 5, N, m, olcekli)
                x = im.solve_block_tridiag(*s)
                # Ölçekli sistemin yoğun kâhini DENGELENMİŞ matriste çözülür
                # (S A S⁻¹ → A): dengelenmemiş yoğun matriste LAPACK'ın kendi
                # hatası 4e-12'ye çıkıyordu (ölçüldü, N = 48; blok çözücü ile
                # Python kâhini aynı sistemde 2e-13 uyumlu).
                olc = np.array([1.0, 1e3, 1e3, 1e7])[:m] if olcekli else \
                    np.ones(m)
                D = olc[None, :] / olc[:, None]
                dengeli = _yogun_coz(s[0] * D, s[1] * D, s[2] * D, s[3] / olc)
                kiyas.append({'m': m, 'N': N, 'olcekli': olcekli,
                              'yogun': goreli(x / olc, dengeli),
                              'kahin': goreli(x / olc, kahin(*s) / olc)})

    # Blok içi pivot ZORUNLU: köşegen blokların (0,0) girişi tam sıfır.
    lo, di, up, b = _sistem(r, 1, 6, 4)
    P = np.eye(4)[[1, 0, 3, 2]]
    lo, up = 0.02 * lo, 0.02 * up
    di = np.ascontiguousarray(np.broadcast_to(P, (1, 6, 4, 4)))
    x = im.solve_block_tridiag(lo, di, up, b)
    pivot = goreli(x, _yogun_coz(lo, di, up, b))

    lo, di, up, b = _sistem(r, 3, 6, 4)
    girdi = [q.copy() for q in (lo, di, up, b)]
    im.solve_block_tridiag(lo, di, up, b)
    degismedi = all(np.array_equal(p, q) for p, q in zip(girdi, (lo, di, up, b)))

    # Tam tekil: 2 no'lu satırın k = 3 pivotu sıfırlanır (lo[k-1] = 0 → M = D).
    td, tl = di.copy(), lo.copy()
    tl[2, 2] = 0.0
    td[2, 3, 1] = 2.0 * td[2, 3, 0]
    tekil = hata_adi(im.solve_block_tridiag, tl, td, up, b)
    tekil_taban = issubclass(im.SingularBlockError, ArithmeticError)

    # Yuvarlamada tekil: matematiksel olarak tekil (satır 1 = 3·satır 0), son
    # pivot 0 değil ~eps. LAPACK'ın hükmü de kaydedilir.
    yd = np.array([[0.1, 0.2], [0.3, 0.6]])
    d4 = np.eye(4)
    d4[:2, :2] = yd
    bos = np.zeros((1, 0, 4, 4))
    yakin = hata_adi(im.solve_block_tridiag, bos, d4[None, None], bos,
                     np.array([[[1.0, 1.0, 1.0, 1.0]]]))
    try:
        lapack = float(np.max(np.abs(np.linalg.solve(yd, [1.0, 1.0]))))
    except np.linalg.LinAlgError:
        lapack = None

    nan = di.copy()
    nan[0, 1, 2, 2] = np.nan
    return {
        'kiyas': kiyas, 'pivot': pivot, 'degismedi': degismedi,
        'tekil': tekil, 'tekil_taban': tekil_taban,
        'yakin_tekil': yakin, 'lapack_buyukluk': lapack,
        'nan': hata_adi(im.solve_block_tridiag, lo, nan, up, b),
        'bicim': hata_adi(im.solve_block_tridiag, lo[:, 1:].copy(), di, up, b),
        'blok5': hata_adi(im.solve_block_tridiag, *_sistem(r, 1, 3, 5)),
        'float32': hata_adi(im.solve_block_tridiag, lo, di, up,
                            b.astype(np.float32)),
    }


@pytest.fixture(scope='module', params=YAPILAR)
def olcu(request):
    return olcum(request.param, 'test_ortuk_blok', 'olc_blok')


def test_yogun_matris_ve_kahin(olcu):
    assert len(olcu['kiyas']) == 16
    for k in olcu['kiyas']:
        assert k['yogun'] <= ESIK, k
        assert k['kahin'] <= ESIK, k


def test_blok_ici_kismi_pivot(olcu):
    """(0,0) girişi sıfır olan bloklar pivotsuz LU'da 0'a bölerdi."""
    assert olcu['pivot'] <= ESIK


def test_girdi_degismez(olcu):
    assert olcu['degismedi']


def test_tekillik_adli_hata(olcu):
    ad, ileti = olcu['tekil']
    assert ad == 'SingularBlockError' and olcu['tekil_taban']
    assert 'k=3' in ileti and 'satır 2' in ileti


def test_yuvarlamada_tekil_blok_reddedilir(olcu):
    """[[0,1 0,2],[0,3 0,6]] tekildir; pivot 0 değil yuvarlama artığıdır.

    LAPACK'ın bu blokta sessizce ürettiği büyüklük de ölçülür: ya tekil
    demiştir (None) ya da 1/eps mertebesinde anlamsız bir sayı vermiştir.
    """
    assert olcu['yakin_tekil'][0] == 'SingularBlockError'
    assert olcu['lapack_buyukluk'] is None or olcu['lapack_buyukluk'] > 1e12


def test_bozuk_girdi_adiyla_reddedilir(olcu):
    assert olcu['nan'][0] == 'ValueError' and 'diag' in olcu['nan'][1]
    assert olcu['bicim'][0] == 'ValueError' and 'lower' in olcu['bicim'][1]
    assert olcu['blok5'][0] == 'ValueError'
    assert olcu['float32'][0] == 'TypeError'

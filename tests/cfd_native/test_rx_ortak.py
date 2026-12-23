# tests/cfd_native — YANMALI AKIŞ kulvarı: ortak ızgaralar, sınama gazı, sözleşme
"""C++ çok türlü tepkimeli çözücünün (native/cfd/src/bind_rx.cpp) test altyapısı.

Yükleyici EULER kulvarınınkidir (``test_euler_ortak.cekirdek``): süreç başına
tek yapılandırma, ``HRMA_EULER_YAPI`` ile (varsayılan ``ref``). debug ve fast
koşumu ``test_rx_yanma.py``'nin alt süreç düğümündedir.

Gaz verileri SINAMA içindir; gerçek yakıt/oksitleyici özelliği değildir.
Ölçütler: ``native/cfd/tools/yanma/YANMA_KABUL.md`` (sonuçlardan önce yazıldı).
"""

from __future__ import annotations

import numpy as np
import pytest

from tests.cfd_native.test_euler_ortak import cekirdek

RU = 8.31446261815324          # J/(mol K), CODATA 2018 (kesin)
T_REF = 298.15                 # K, SOZLESME_YANMA.md


class Ag:
    """Metrikleri EulerAxisym/AxisymGrid sözleşmesinde taşıyan ağ."""

    def __init__(self, Z, R, face_i, face_j, volume, area_planar):
        dizi = lambda a: np.ascontiguousarray(a, dtype=float)
        self.Z, self.R = dizi(Z), dizi(R)
        self.face_i, self.face_j = dizi(face_i), dizi(face_j)
        self.volume, self.area_planar = dizi(volume), dizi(area_planar)
        self.ni, self.nj = self.volume.shape
        self.zc = 0.25 * (self.Z[1:, 1:] + self.Z[:-1, 1:] + self.Z[1:, :-1] + self.Z[:-1, :-1])
        self.rc = 0.25 * (self.R[1:, 1:] + self.R[:-1, 1:] + self.R[1:, :-1] + self.R[:-1, :-1])

    @property
    def metrikler(self):
        return (self.face_i, self.face_j, self.volume, self.area_planar, self.Z, self.R)


def duzlemsel_ag(Z, R, kapali_yan=False):
    """Birim derinlikte düzlemsel ağ (area_planar = 0: geometrik kaynak yok).

    ``kapali_yan=True``: yan yüz alanı sıfır (1B tüp).
    """
    Z, R = np.asarray(Z, float), np.asarray(R, float)
    dz, dr = Z[:, 1:] - Z[:, :-1], R[:, 1:] - R[:, :-1]
    face_i = np.stack([dr, -dz], axis=-1)
    dz, dr = Z[1:] - Z[:-1], R[1:] - R[:-1]
    face_j = np.stack([-dr, dz], axis=-1)
    a = (Z[1:, 1:] - Z[:-1, :-1]) * (R[:-1, 1:] - R[1:, :-1])
    b = (Z[:-1, 1:] - Z[1:, :-1]) * (R[1:, 1:] - R[:-1, :-1])
    volume = 0.5 * np.abs(a - b)
    if kapali_yan:
        face_j = np.zeros_like(face_j)
    return Ag(Z, R, face_i, face_j, volume, np.zeros_like(volume))


def tup(n, L=1.0):
    """1B tüp: n×1 hücre, yan yüz alanı sıfır."""
    z = np.linspace(0.0, L, n + 1)
    Z, R = np.meshgrid(z, np.array([0.0, L / n]), indexing='ij')
    return duzlemsel_ag(Z, R, kapali_yan=True)


def eksenel_ag(z, r):
    """Düz silindirik ağ, HRMA'nın kendi ızgara kurucusuyla aynı metrik sözleşmesi."""
    z, r = np.asarray(z, float), np.asarray(r, float)
    Z, R = np.meshgrid(z, r, indexing='ij')
    ni, nj = len(z) - 1, len(r) - 1
    face_i = np.zeros((ni + 1, nj, 2))
    face_i[..., 0] = np.pi * (r[1:] ** 2 - r[:-1] ** 2)
    face_j = np.zeros((ni, nj + 1, 2))
    face_j[..., 1] = 2.0 * np.pi * r[None, :] * np.diff(z)[:, None]
    planar = np.diff(z)[:, None] * np.diff(r)[None, :]
    volume = np.diff(z)[:, None] * np.pi * (r[1:] ** 2 - r[:-1] ** 2)[None, :]
    return Ag(Z, R, face_i, face_j, volume, planar)


def gaz(W, gamma, hf=None, **ek):
    """Molekül kütlesi (g/mol) ve γ'dan sabit cp'li sınama gazı."""
    R = RU / (np.asarray(W, float) * 1e-3)
    gamma = np.asarray(gamma, float)
    d = dict(R=R, cp=gamma * R / (gamma - 1.0),
             hf=np.zeros_like(R) if hf is None else np.asarray(hf, float), T_ref=T_REF)
    d.update(ek)
    return d


def cozucu(ag, **ayar):
    return cekirdek().RxTestSolver(*ag.metrikler, **ayar)


def tam(ag, deger):
    return np.full((ag.ni, ag.nj), float(deger))


def durum(c, ag, p, T, uz, ur, Y):
    """Yayınlanan (skaler ya da dizi) alanlardan (U, rhoY)."""
    a = [np.ascontiguousarray(np.broadcast_to(np.asarray(x, float), (ag.ni, ag.nj)).copy())
         for x in (p, T, uz, ur)]
    y = np.ascontiguousarray(np.broadcast_to(np.asarray(Y, float), (ag.ni, ag.nj, c.ns)).copy())
    return c.state(*a, y)


PERIYODIK = dict(inlet=dict(kind='periodic'), outlet=dict(kind='periodic'))
ACIK = dict(inlet=dict(kind='extrapolate'), outlet=dict(kind='extrapolate'))
KAPALI = dict(inlet=dict(kind='wall'), outlet=dict(kind='wall'))


# ---------------------------------------------------------------------------
# Sözleşme: fail-closed
# ---------------------------------------------------------------------------

IKI = gaz([28.0, 4.0], [1.4, 5.0 / 3.0], hf=[0.0, 1.0e6])


@pytest.fixture()
def vaka():
    ag = tup(16)
    c = cozucu(ag, gas=IKI, **PERIYODIK)
    U, Y = durum(c, ag, 1e5, 300.0, 10.0, 0.0, [0.3, 0.7])
    return c, U, Y


@pytest.mark.parametrize('bozuk', (np.nan, np.inf))
@pytest.mark.parametrize('degisken', (0, 1, 3))
def test_sonlu_olmayan_durum_adli_istisna(vaka, bozuk, degisken):
    c, U, Y = vaka
    V = U.copy()
    V[5, 0, degisken] = bozuk
    hata = cekirdek().RxNonPhysicalStateError
    assert issubclass(hata, FloatingPointError)
    for cagri in (lambda: c.residual(V, Y), lambda: c.advance(V, Y, 1),
                  lambda: c.local_dt(V, Y, 0.4)):
        with pytest.raises(hata, match='i=5, j=0'):
            cagri()


def test_negatif_yogunluk_basinc_ve_kutle_kesri(vaka):
    c, U, Y = vaka
    V = U.copy()
    V[3, 0, 0] = -1.0
    with pytest.raises(cekirdek().RxNonPhysicalStateError):
        c.residual(V, Y)
    V = U.copy()
    V[3, 0, 3] = -1e9                       # T aralık dışı
    with pytest.raises(cekirdek().RxNonPhysicalStateError, match='i=3'):
        c.residual(V, Y)
    Q = Y.copy()
    Q[2, 0, 0] = -1e-6 * U[2, 0, 0]         # yuvarlama düzeyinin üstünde negatif
    with pytest.raises(cekirdek().RxSpeciesError, match='i=2'):
        c.residual(U, Q)


def test_sekil_tur_ve_parametre_reddi(vaka):
    c, U, Y = vaka
    with pytest.raises(ValueError):
        c.residual(U[:-1].copy(), Y)
    with pytest.raises(TypeError):
        c.residual(U.astype(np.float32), Y)
    ag = tup(8)
    for bozuk in (dict(gas=gaz([28.0], [1.4], Pr=0.0), **PERIYODIK),
                  dict(gas=IKI, inlet=dict(kind='periodic'), outlet=dict(kind='wall')),
                  dict(gas=IKI, inlet=dict(kind='yok'), outlet=dict(kind='wall')),
                  dict(gas=IKI, inlet=dict(kind='wall', yazim=1), outlet=dict(kind='wall')),
                  dict(gas=IKI, flux_form='roe', **PERIYODIK),
                  dict(gas=IKI, inlet=dict(kind='wall'), outlet=dict(kind='characteristic', pb=-1.0)),
                  dict(gas=IKI, reaction=dict(nu=[-1.0, 0.9], order=[1, 0], A=1.0, Ta=1.0),
                       **PERIYODIK)):
        with pytest.raises(ValueError):
            cozucu(ag, **bozuk)
    cok = gaz(np.full(65, 28.0), np.full(65, 1.4))
    with pytest.raises(ValueError, match='tür sayısı'):
        cozucu(ag, gas=cok, **PERIYODIK)


def test_girdi_degismez(vaka):
    c, U, Y = vaka
    a, b = U.copy(), Y.copy()
    c.residual(U, Y)
    c.advance(U, Y, 3)
    assert np.array_equal(a, U) and np.array_equal(b, Y)

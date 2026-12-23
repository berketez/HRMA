# -*- coding: utf-8 -*-
"""v3.1 CFD · örtük — 4×4 jakobiyenler (jacobians.hpp).

Kâhinler: kapalı özdeşlikler (birinci derece homojenlik, özdeğerler),
merkezi sonlu fark ve Python kâhinleri (relax_implicit, euler_core).

ÖLÇÜTLER (koşumdan önce yazıldı):
  * Python kâhiniyle aynı formül            : göreli ≤ 1e-13
  * A·U = F·n homojenliği                   : ≤ 1e-13 (tests/cfd ile aynı eşik)
  * özvektörlerden kurulan A ⟷ analitik A   : ≤ 1e-12
  * |A|² = A² ve A⁺ + A⁻ = A·|S|            : ≤ 1e-11 / ≤ 1e-12
  * analitik türev ⟷ merkezi sonlu fark     : ≤ 1e-7 (bağıl adım 1e-5 →
    kesme ~1e-10, yuvarlama eps/h ~ 1e-11; pay sınır fonksiyonlarının
    yüksek üsleri için)
Karşılaştırma korunum birimleri ayıklanarak yapılır: satır r, sütun c girişi
S_c/S_r ile çarpılır (S = ρ, ρa, ρa, ρa²); yoksa enerji satırı ötekileri gizler.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import YAPILAR, SIVI_GAZ, hata_adi, olcum

G = SIVI_GAZ['gamma']


def _durumlar(n=200, tohum=11):
    """Tohumlu primitifler (motor iç akışı aralığı) + rastgele birim normaller."""
    import numpy as np
    r = np.random.default_rng(tohum)
    rho = 10.0 ** r.uniform(-2, 1, n)
    p = 10.0 ** r.uniform(3, 7, n)
    a = np.sqrt(G * p / rho)
    M = r.uniform(0.01, 4.0, n)
    th, ph = r.uniform(0, 2 * np.pi, (2, n))
    w = np.stack([rho, M * a * np.cos(th), M * a * np.sin(th), p], axis=-1)
    return np.ascontiguousarray(w), np.ascontiguousarray(
        np.stack([np.cos(ph), np.sin(ph)], axis=-1))


def _olcek(w):
    """S_c/S_r ağırlığı (n, 4, 4) ve S (n, 4)."""
    import numpy as np
    a = np.sqrt(G * w[:, 3] / w[:, 0])
    S = np.stack([w[:, 0], w[:, 0] * a, w[:, 0] * a, w[:, 0] * a * a], axis=-1)
    return S[:, None, :] / S[:, :, None], S


def _bagil(A, B, w):
    """Ölçeklenmiş blok farkının hücre başına en büyük göreli değeri."""
    import numpy as np
    K, _ = _olcek(w)
    d = np.max(np.abs((A - B) * K), axis=(1, 2))
    return float(np.max(d / np.max(np.abs(B * K), axis=(1, 2))))


def _cons(w):
    from hrma.cfd.euler_core import prim_to_cons_axisym
    return prim_to_cons_axisym(w[:, 0], w[:, 1], w[:, 2], w[:, 3], G)


def _sonlu_fark(f, U, S, h=1e-5):
    """f: (n, 4) → (n, k); merkezi fark, (n, k, 4)."""
    import numpy as np
    kol = []
    for c in range(4):
        d = np.zeros_like(U)
        d[:, c] = h * S[:, c]
        kol.append((f(U + d) - f(U - d)) / (2.0 * d[:, c:c + 1]))
    return np.stack(kol, axis=-1)


def olc_jakobiyen():
    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd import euler_core as ec
    from hrma.cfd import relax_implicit as ri
    im = mod.implicit
    w, n = _durumlar()
    K, S = _olcek(w)
    U = _cons(w)
    A = im.flux_jacobian(w, n, G)
    vn = w[:, 1] * n[:, 0] + w[:, 2] * n[:, 1]
    a = np.sqrt(G * w[:, 3] / w[:, 0])

    def aki(Ux):
        q = ec.cons_to_prim_axisym(Ux, G)
        v = q[:, 1] * n[:, 0] + q[:, 2] * n[:, 1]
        return np.stack([Ux[:, 0] * v, Ux[:, 1] * v + q[:, 3] * n[:, 0],
                         Ux[:, 2] * v + q[:, 3] * n[:, 1],
                         (Ux[:, 3] + q[:, 3]) * v], axis=-1)

    F = aki(U)
    AU = np.einsum('nij,nj->ni', A, U)
    homojen = float(np.max(np.abs(AU - F) / S
                           / np.max(np.abs(F) / S, axis=1, keepdims=True)))
    sonuc = {
        'kahin': _bagil(A, ri.convective_jacobian(w, n, G), w),
        'homojen': homojen,
        'sonlu_fark': _bagil(A, _sonlu_fark(aki, U, S), w),
        'ozvektor': _bagil(im.flux_jacobian(w, n, G, 'characteristic'), A, w),
    }
    M = im.flux_jacobian(w, n, G, 'absolute', 0.0)
    sonuc['mutlak_kare'] = _bagil(M @ M, A @ A, w)
    # |A| özdeğerleri = |λ| (ölçekli blokta; benzerlik dönüşümü)
    oz = np.sort(np.linalg.eigvals(M * K).real, axis=1)
    bek = np.sort(np.abs(np.stack([vn - a, vn, vn, vn + a], axis=-1)), axis=1)
    sonuc['mutlak_ozdeger'] = float(np.max(np.abs(oz - bek)
                                           / (np.abs(vn) + a)[:, None]))

    # Bölme: iki tarafı aynı durumda A⁺ + A⁻ = A|S|; işaretli özdeğerler.
    area = np.abs(np.random.default_rng(3).uniform(1e-4, 1e-2, len(w)))
    for ad in ('spectral', 'characteristic'):
        ap, am = im.flux_split(w, w, n, area, G, ad)
        s = area[:, None, None]
        lam = (np.abs(vn) + a)[:, None]
        sonuc[f'toplam_{ad}'] = _bagil((ap + am) / s, A, w)
        sonuc[f'arti_min_{ad}'] = float(np.min(
            np.linalg.eigvals(ap / s * K).real / lam))
        sonuc[f'eksi_maks_{ad}'] = float(np.max(
            np.linalg.eigvals(am / s * K).real / lam))
    # Spektral bölme farklı iki durumda kâhin formülüyle aynı
    w2 = np.roll(w, 1, axis=0).copy()
    ap, am = im.flux_split(w, w2, n, area, G, 'spectral')
    a2 = np.sqrt(G * w2[:, 3] / w2[:, 0])
    v2 = w2[:, 1] * n[:, 0] + w2[:, 2] * n[:, 1]
    lam = np.maximum(np.abs(vn) + a, np.abs(v2) + a2)[:, None, None]
    s = area[:, None, None]
    sonuc['spektral_kahin'] = max(
        _bagil(ap, 0.5 * (ri.convective_jacobian(w, n, G)
                          + lam * np.eye(4)) * s, w),
        _bagil(am, 0.5 * (ri.convective_jacobian(w2, n, G)
                          - lam * np.eye(4)) * s, w2))
    # Karakteristik bölme süpersonik yüzde tek yanlıdır: aynı iki durumda
    # v_n > a → A⁻ = 0.
    sup = vn > 1.05 * a
    ap, am = im.flux_split(w, w, n, np.ones(len(w)), G, 'characteristic')
    sonuc['supersonik_adet'] = int(sup.sum())
    sonuc['supersonik_eksi'] = float(np.max(np.abs(am * K)[sup])
                                     / np.max(np.abs(A * K)[sup]))
    return sonuc


def olc_sinir():
    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd import euler_core as ec
    im = mod.implicit
    k = SIVI_GAZ
    w, n = _durumlar(120, 5)
    # Duvar: M_n ∈ [−0,8, 0,8] (vakum sınırı −2/(γ−1) ≈ −9,4 uzakta)
    a = np.sqrt(G * w[:, 3] / w[:, 0])
    w[:, 1:3] *= (0.8 * np.random.default_rng(6).uniform(0, 1, len(w))
                  * a / np.hypot(w[:, 1], w[:, 2]))[:, None]
    _, S = _olcek(w)

    def p_yildiz(Ux):
        q = ec.cons_to_prim_axisym(Ux, G)
        an = np.sqrt(G * q[:, 3] / q[:, 0])
        un = q[:, 1] * n[:, 0] + q[:, 2] * n[:, 1]
        return ec.wall_star_pressure_trrs(q[:, 3], un / an, G)[:, None]

    U = _cons(w)
    p, g = im.wall_pressure_jacobian(w, n, G)
    fd = _sonlu_fark(p_yildiz, U, S)[:, 0]
    duvar = float(np.max(np.abs((g - fd) * S) / np.max(np.abs(fd * S), axis=1,
                                                       keepdims=True)))
    p_fark = float(np.max(np.abs(p / p_yildiz(U)[:, 0] - 1.0)))
    vak = np.array([[1.0, -20.0 * np.sqrt(G * 1e5), 0.0, 1e5]])
    p_v, g_v = im.wall_pressure_jacobian(vak, np.array([[1.0, 0.0]]), G)

    # Giriş: iç hücre rezervuara yakın, M ∈ [0,02, 0,6]
    r = np.random.default_rng(8)
    M = r.uniform(0.02, 0.6, 80)
    T = k['T0'] / (1 + 0.5 * (G - 1) * M ** 2) * r.uniform(0.98, 1.02, 80)
    P = k['P0'] * (T / k['T0']) ** (G / (G - 1)) * r.uniform(0.97, 1.0, 80)
    wi = np.stack([P / (k['R'] * T), M * np.sqrt(G * k['R'] * T),
                   r.uniform(-50, 50, 80), P], axis=-1)
    gh, J = im.inlet_ghost_jacobian(wi, G, k['R'], k['P0'], k['T0'])
    kahin = ec.inlet_state_from_stagnation(wi, G, k['R'], k['P0'], k['T0'])
    _, Si = _olcek(wi)
    Ki = Si[:, None, :] / Si[:, :, None]

    def hayalet(Ux):
        q = ec.cons_to_prim_axisym(Ux, G)
        return _cons(ec.inlet_state_from_stagnation(q, G, k['R'], k['P0'],
                                                    k['T0']))

    fdi = _sonlu_fark(hayalet, _cons(wi), Si)
    giris = float(np.max(np.abs((J - fdi) * Ki)) / np.max(np.abs(fdi * Ki)))
    return {
        'duvar_fd': duvar, 'duvar_p': p_fark,
        'vakum': [float(p_v[0]), float(np.max(np.abs(g_v)))],
        'giris_durum': float(np.max(np.abs(gh - kahin)
                                    / np.maximum(np.abs(kahin), 1e-30))),
        'giris_fd': giris,
        'bozuk': [hata_adi(im.flux_jacobian, -w, n, G),
                  hata_adi(im.flux_jacobian, w, n, 1.0),
                  hata_adi(im.flux_split, w, w, n, a, G, 'yok'),
                  hata_adi(im.inlet_ghost_jacobian, wi, G, k['R'], -1.0,
                           k['T0'])],
    }


@pytest.fixture(scope='module', params=YAPILAR)
def jak(request):
    return olcum(request.param, 'test_ortuk_jakobiyen', 'olc_jakobiyen')


@pytest.fixture(scope='module', params=YAPILAR)
def sinir(request):
    return olcum(request.param, 'test_ortuk_jakobiyen', 'olc_sinir')


def test_tasinim_jakobiyeni(jak):
    assert jak['kahin'] <= 1e-13
    assert jak['homojen'] <= 1e-13
    assert jak['sonlu_fark'] <= 1e-7


def test_ozvektor_kurulusu_analitik_jakobiyeni_verir(jak):
    assert jak['ozvektor'] <= 1e-12


def test_mutlak_jakobiyen(jak):
    assert jak['mutlak_kare'] <= 1e-11
    assert jak['mutlak_ozdeger'] <= 1e-7     # çift özdeğer v_n: √eps duyarlığı


@pytest.mark.parametrize('ad', ['spectral', 'characteristic'])
def test_bolme_toplami_ve_isaretleri(jak, ad):
    """A⁺ + A⁻ = A|S|; A⁺ özdeğerleri ≥ 0, A⁻ ≤ 0 (köşegen baskınlığın temeli)."""
    assert jak[f'toplam_{ad}'] <= 1e-12
    assert jak[f'arti_min_{ad}'] >= -1e-7
    assert jak[f'eksi_maks_{ad}'] <= 1e-7


def test_spektral_bolme_kahinle_ayni(jak):
    assert jak['spektral_kahin'] <= 1e-13


def test_karakteristik_bolme_supersonikte_tek_yanli(jak):
    """Süpersonik yüzde bilgi yukarı akıştan gelir: aşağı akış türevi 0."""
    assert jak['supersonik_adet'] >= 20
    assert jak['supersonik_eksi'] <= 1e-12


def test_duvar_ve_giris_dogrusallastirmasi(sinir):
    assert sinir['duvar_p'] <= 1e-13
    assert sinir['duvar_fd'] <= 1e-7
    assert sinir['vakum'] == [0.0, 0.0]
    assert sinir['giris_durum'] <= 1e-13
    assert sinir['giris_fd'] <= 1e-7


def test_bozuk_girdi(sinir):
    assert [h[0] for h in sinir['bozuk']] == ['ValueError'] * 4

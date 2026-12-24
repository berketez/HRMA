# tests/cfd_native — EULER kulvarı: C++ çekirdeği ⟷ Python kâhini (hrma/cfd)
"""Aynı girdide C++ ⟷ Python fark testleri.

ÖLÇÜT (sonuç görülmeden yazıldı; kaynağı native/cfd/SOZLESME.md): ``ref``
yapılandırmasında göreli fark ≤ 1e-12. Göreli farkın ölçeği değişken başına
ALAN ölçeğidir (max |kâhin|): kalıntı büyük akıların farkıdır, tek hücrede
sıfıra yakın olabilir; hücre başına bölmek yuvarlamayı sonsuza büyütürdü.
Yakınsamış alanda kalıntının kendisi yuvarlama düzeyindedir; orada ölçek
akı/hacimdir (``aki_olcegi``).

Girdiler sahte veri değildir: conftest'in analitik lülesinin izantropik
başlangıç alanına tohumlu, hücre başına bağımsız bozulma uygulanır — böylece
minmod'un üç dalı, HLLC'nin dört dalı ve şok sensörü birlikte sınanır
(kapsama testte ölçülür).
"""

from __future__ import annotations

import numpy as np
import pytest

from hrma.cfd import euler_core as ec
from hrma.cfd.grid_axisym import WallCollar, build_grid_from_wall
from hrma.cfd.riemann import hllc_flux
from tests.cfd.conftest import (
    LULE_GAMMA, LULE_L_CONV, LULE_L_DIV, LULE_P0, LULE_PB, LULE_PB_SOK, LULE_R,
    LULE_T0, lule_duvar_yaricapi, lule_gridi,
)
from tests.cfd_native import fiziksel_durum_uret
from tests.cfd_native.test_euler_ortak import (
    LULE_GAZ, cekirdek, euler, kalinti_olcegi, lule_baslangici,
)

#: SOZLESME.md: aynı girdide ref ⟷ kâhin göreli fark üst sınırı.
KAHIN_TOL = 1e-12
#: İlerletme (yüzlerce adım) farkı: yuvarlama birikir. Sınır, adım başına
#: KAHIN_TOL'un adım sayısıyla DOĞRUSAL birikmesidir (kararlı şema büyütmez).
ILERLETME_ADIM = 200
TOHUM = 20261222


def goreli_fark(a, b):
    """max |a − b| / max |b|, son eksen (değişken) başına; en kötüsü."""
    a, b = np.asarray(a), np.asarray(b)
    assert a.shape == b.shape
    eks = tuple(range(b.ndim - 1))
    olcek = np.max(np.abs(b), axis=eks)
    fark = np.max(np.abs(a - b), axis=eks)
    # Kâhinde TAM sıfır olan bileşen C++'ta da tam sıfır olmalı.
    assert np.all(fark[olcek == 0.0] == 0.0)
    return float(np.max(fark[olcek > 0.0] / olcek[olcek > 0.0], initial=0.0))


def bozulmus_durum(grid, Pb, genlik, tohum):
    """İzantropik alan × (1 + genlik·U(−1,1)); hız bileşenlerine radyal ek."""
    U, _ = lule_baslangici(grid, Pb)
    w = ec.cons_to_prim_axisym(U, LULE_GAMMA)
    r = np.random.default_rng(tohum)
    w = w * (1.0 + genlik * r.uniform(-1.0, 1.0, w.shape))
    a = np.sqrt(LULE_GAMMA * w[..., 3] / w[..., 0])
    w[..., 2] += genlik * a * r.uniform(-1.0, 1.0, a.shape)
    return np.ascontiguousarray(ec.prim_to_cons_axisym(
        w[..., 0], w[..., 1], w[..., 2], w[..., 3], LULE_GAMMA))


def _gerdirilmis_yakali():
    """Gerdirilmiş radyal dağılım + duvar-normal yaka: eğik i- ve j-yüzleri."""
    z = np.linspace(0.0, LULE_L_CONV + LULE_L_DIV, 41)
    return build_grid_from_wall(z, lule_duvar_yaricapi(z), 16, first_cell_m=2.0e-4,
                                wall_collar=WallCollar(layers=4, blend_layers=4))


IZGARALAR = {
    '24x6': lambda: lule_gridi(24, 6),
    '60x12': lambda: lule_gridi(60, 12),
    '40x16_yaka': _gerdirilmis_yakali,
    # Şerit boyu 64'ü aşan radyal satır (şerit sınırı da sınansın).
    '12x70': lambda: lule_gridi(12, 70),
}


# ---------------------------------------------------------------------------
# Tekil çekirdekler
# ---------------------------------------------------------------------------

def test_ilkel_korunumlu_donusum():
    m = cekirdek()
    for gamma in (1.1, 1.2, 1.4, 5.0 / 3.0):
        d = fiziksel_durum_uret(2, tohum=TOHUM)
        U = np.ascontiguousarray(ec.prim_to_cons_axisym(d['rho'], d['u'][0], d['u'][1],
                                                        d['p'], gamma))
        W = np.ascontiguousarray(np.stack([d['rho'], d['u'][0], d['u'][1], d['p']], -1))
        assert goreli_fark(m.euler_prim_to_cons(W, gamma), U) <= KAHIN_TOL
        W_k = ec.cons_to_prim_axisym(U, gamma)
        W_c = m.euler_cons_to_prim(U, gamma)
        # Burada HÜCRE başına: çıkarma aynı sırada, yuvarlama aynı olmalı.
        assert np.max(np.abs(W_c - W_k) / np.maximum(np.abs(W_k), 1e-300)) <= KAHIN_TOL


def test_minmod_uc_dal():
    m = cekirdek()
    r = np.random.default_rng(TOHUM)
    a, b = r.normal(size=(2, 2000)) * 10.0 ** r.uniform(-12, 8, (2, 2000))
    a[:4], b[:4] = (0.0, 1.0, -1.0, 2.0), (3.0, 0.0, 0.0, 2.0)
    k = ec.minmod(a, b)
    c = np.array([m.euler_minmod(x, y) for x, y in zip(a, b)])
    assert np.array_equal(c, k)
    assert (k > 0).any() and (k < 0).any() and (k == 0).any()


def _yuz_durumlari(gamma, n=4096):
    """Dört HLLC dalını da dolduran tohumlu yüz çiftleri [ρ, u_n, u_t, p]."""
    r = np.random.default_rng([TOHUM, int(1000 * gamma)])

    def taraf():
        rho = 10.0 ** r.uniform(-1.0, 1.0, n)
        p = 10.0 ** r.uniform(4.0, 7.0, n)
        a = np.sqrt(gamma * p / rho)
        return np.stack([rho, a * r.uniform(-2.5, 2.5, n), a * r.uniform(-1.0, 1.0, n), p], -1)
    sol, sag = taraf(), taraf()
    # Yarısı birbirine yakın çift (gerçek ızgara yüzü: küçük sıçrama).
    y = n // 2
    sag[:y] = sol[:y] * (1.0 + 0.05 * r.uniform(-1.0, 1.0, (y, 4)))
    return np.ascontiguousarray(sol), np.ascontiguousarray(sag)


def hll_bagimsiz(sol, sag, g):
    """HLL akısı ve (S_L, S_R), testin KENDİ yazımı (Harten–Lax–van Leer 1983;
    Toro §10.3 Eş. 10.21; dalga hızları Einfeldt–Roe, Toro §10.5.1)."""
    def taraf(w):
        rho, un, ut, p = np.moveaxis(w, -1, 0)
        E = p / (g - 1.0) + 0.5 * rho * (un ** 2 + ut ** 2)
        U = np.stack([rho, rho * un, rho * ut, E], -1)
        F = np.stack([rho * un, rho * un ** 2 + p, rho * un * ut, (E + p) * un], -1)
        return rho, un, ut, np.sqrt(g * p / rho), (E + p) / rho, U, F
    rl, ul, vl, al, hl, Ul, Fl = taraf(sol)
    rr, ur, vr, ar, hr, Ur, Fr = taraf(sag)
    wl = np.sqrt(rl) / (np.sqrt(rl) + np.sqrt(rr))
    u, v, h = (wl * x + (1.0 - wl) * y for x, y in ((ul, ur), (vl, vr), (hl, hr)))
    a = np.sqrt((g - 1.0) * (h - 0.5 * (u ** 2 + v ** 2)))
    sl, sr = np.minimum(ul - al, u - a), np.maximum(ur + ar, u + a)
    L, R = sl[..., None], sr[..., None]
    orta = (R * Fl - L * Fr + L * R * (Ur - Ul)) / (R - L)
    return np.where(L >= 0.0, Fl, np.where(R <= 0.0, Fr, orta)), sl, sr


@pytest.mark.parametrize('gamma', (1.15, 1.2, 1.4))
def test_hllc_dort_dal(gamma):
    sol, sag = _yuz_durumlari(gamma)
    k = np.stack(hllc_flux(*sol.T, *sag.T, gamma), -1)
    c = cekirdek().euler_hllc_flux(sol, sag, gamma)
    olcek = np.max(np.abs(np.stack([k, c])), axis=0)
    # Yüz başına: ölçek, akının oluştuğu |F_K| + |S_K U_K| büyüklüğüdür.
    _, sl, sr = hll_bagimsiz(sol, sag, gamma)
    hiz = np.maximum(np.abs(sl), np.abs(sr))
    for t in (sol, sag):
        rho, un, ut, p = t.T
        E = p / (gamma - 1.0) + 0.5 * rho * (un ** 2 + ut ** 2)
        olcek = np.maximum(olcek, np.stack(
            [rho * hiz, rho * hiz ** 2 + p, rho * hiz * np.maximum(np.abs(ut), hiz),
             (E + p) * hiz], -1))
    assert np.max(np.abs(c - k) / olcek) <= KAHIN_TOL
    # Kapsama: dört dalın dördü de dolu (S* işareti temas akısından okunur).
    dallar = [np.sum(sl >= 0.0), np.sum((sl < 0.0) & (k[:, 0] > 0.0)),
              np.sum((sr > 0.0) & (sl < 0.0) & (k[:, 0] < 0.0)), np.sum(sr < 0.0)]
    assert min(dallar) >= 50, dallar


@pytest.mark.parametrize('gamma', (1.15, 1.2, 1.4))
def test_hll_bagimsiz_formul(gamma):
    sol, sag = _yuz_durumlari(gamma)
    k, sl, sr = hll_bagimsiz(sol, sag, gamma)
    c = cekirdek().euler_hll_flux(sol, sag, gamma)
    # Bağımsız yazımın işlem sırası FARKLIDIR; ölçek yine akı büyüklüğü.
    hiz = np.maximum(np.abs(sl), np.abs(sr))
    olcek = np.zeros_like(k)
    for t in (sol, sag):
        rho, un, ut, p = t.T
        E = p / (gamma - 1.0) + 0.5 * rho * (un ** 2 + ut ** 2)
        olcek = np.maximum(olcek, np.stack(
            [rho * hiz, rho * hiz ** 2 + p, rho * hiz * np.maximum(np.abs(ut), hiz),
             (E + p) * hiz], -1))
    assert np.max(np.abs(c - k) / olcek) <= KAHIN_TOL
    assert np.sum((sl < 0.0) & (sr > 0.0)) >= 500     # HLL'nin kendi kolu dolu


@pytest.mark.parametrize('aki', ('euler_hllc_flux', 'euler_hll_flux'))
def test_aki_tutarliligi_ve_ayna_simetrisi(aki):
    """F(U, U) = F(U) ve F(Rx) = R F(x) (yansıma): analitik özellikler."""
    f = getattr(cekirdek(), aki)
    g = 1.3
    sol, sag = _yuz_durumlari(g)
    rho, un, ut, p = sol.T
    E = p / (g - 1.0) + 0.5 * rho * (un ** 2 + ut ** 2)
    tam = np.stack([rho * un, rho * un ** 2 + p, rho * un * ut, (E + p) * un], -1)
    a = np.sqrt(g * p / rho)
    olcek = np.stack([rho * a, rho * (np.abs(un) + a) ** 2, rho * (np.abs(un) + a) ** 2,
                      (E + p) * (np.abs(un) + a)], -1)
    assert np.max(np.abs(f(sol, sol, g) - tam) / olcek) <= KAHIN_TOL
    ters = np.array([1.0, -1.0, 1.0, 1.0])
    aynali = f(np.ascontiguousarray(sag * ters), np.ascontiguousarray(sol * ters), g)
    duz = f(sol, sag, g)
    buyuk = np.max(np.abs(duz), axis=0)
    assert np.max(np.abs(aynali * np.array([-1.0, 1.0, -1.0, -1.0]) - duz) / buyuk) <= KAHIN_TOL


def test_giris_hayaleti_ve_bant():
    """Karakteristik giriş; J⁻ bandının iki ucu dahil."""
    m = cekirdek()
    r = np.random.default_rng(TOHUM)
    n = 500
    a0 = np.sqrt(LULE_GAMMA * LULE_R * LULE_T0)
    p = LULE_P0 * r.uniform(0.3, 1.0, n)
    T = LULE_T0 * r.uniform(0.6, 1.0, n)
    # Güçlü geri akış: J⁻ alt uca kırpılır (durgun rezervuar).
    u = a0 * r.uniform(-1.5, 1.2, n)
    w = np.ascontiguousarray(np.stack([p / (LULE_R * T), u, a0 * r.uniform(-.1, .1, n), p], -1))
    k = ec.inlet_state_from_stagnation(w, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0)
    c = m.euler_inlet_state(w, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0)
    a = np.sqrt(LULE_GAMMA * w[:, 3] / w[:, 0])
    jm = u - 2.0 * a / (LULE_GAMMA - 1.0)
    assert np.sum(jm < -2.0 * a0 / (LULE_GAMMA - 1.0)) > 20      # bant etkin
    olcek = np.array([LULE_P0 / (LULE_R * LULE_T0), a0, a0, LULE_P0])
    assert np.max(np.abs(c - k) / olcek) <= KAHIN_TOL
    # Analitik: durma entalpisi ve entropi rezervuarınki.
    h0 = LULE_GAMMA / (LULE_GAMMA - 1.0) * c[:, 3] / c[:, 0] + 0.5 * c[:, 1] ** 2
    h_ref = LULE_GAMMA / (LULE_GAMMA - 1.0) * LULE_R * LULE_T0
    assert np.max(np.abs(h0 / h_ref - 1.0)) <= KAHIN_TOL * 10.0
    # Vakum ucu: kâhin NaN verir, C++ adlı istisna (beyanlı ayrılık).
    hizli = np.array([[1e-6, 30.0 * a0, 0.0, 1e-3]])
    with np.errstate(all='ignore'):
        ref = ec.inlet_state_from_stagnation(hizli, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0)
    if not (np.isfinite(ref).all() and ref[0, 0] > 0.0 and ref[0, 3] > 0.0):
        with pytest.raises(m.EulerNonPhysicalStateError):
            m.euler_inlet_state(hizli, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0)


def test_duvar_yildiz_basinci():
    m = cekirdek()
    g = LULE_GAMMA
    M = np.concatenate([np.linspace(-1.2 * 2.0 / (g - 1.0), 2.0, 400), [0.0]])
    k = ec.wall_star_pressure_trrs(1.0e5, M, g)
    c = np.array([m.euler_wall_star_pressure(1.0e5, x, g) for x in M])
    assert np.max(np.abs(c - k)) / np.max(k) <= KAHIN_TOL
    assert c[0] == 0.0 and c[-1] == 1.0e5     # vakum ötesi 0; durgun duvar p


# ---------------------------------------------------------------------------
# Tam kalıntı ve yerel zaman adımı
# ---------------------------------------------------------------------------

#: (ad, C++ kurucu ayarı, residual_axisym ayarı)
KIPLER = {
    'pb_yok': ({}, {}),
    'pb': ({'Pb': LULE_PB}, {'Pb': LULE_PB}),
    'pb_sok': ({'Pb': LULE_PB_SOK}, {'Pb': LULE_PB_SOK}),
    'birinci_mertebe': ({'Pb': LULE_PB_SOK, 'second_order': False},
                        {'Pb': LULE_PB_SOK, 'second_order': False}),
    'kaymaz': ({'wall_bc': 'noslip'}, {'wall_bc': 'noslip'}),
    'cekirdek_basinci': ({'outlet_subsonic_anchor': 'core_pressure'},
                         {'outlet_subsonic_anchor': 'core_pressure'}),
}
AUX = ('mass_flow_in_kg_s', 'mass_flow_out_kg_s', 'energy_flux_in_W',
       'energy_flux_out_W', 'wall_mass_flux_kg_s')
SAYIM = ('shock_sensor_columns', 'shock_sensor_cells')


def kalinti_kiyasi(grid, U, cpp, py, slopes=None):
    """(en kötü göreli fark, kâhin aux) — kalıntı, bütçe, eğimler, sayımlar."""
    rk, ak, sk = ec.residual_axisym(U, grid, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0,
                                    slopes=slopes, return_slopes=True, **py)
    rc, ac, sc = euler(grid, **LULE_GAZ, **cpp).residual(U, slopes=slopes, return_slopes=True)
    fark = goreli_fark(rc, rk)
    for ad in AUX:
        assert abs(ac[ad] - ak[ad]) <= KAHIN_TOL * max(abs(ak[ad]), 1e-300), ad
    for ad in SAYIM:
        assert ac[ad] == ak[ad], ad
    for c, k in zip(sc, sk):
        assert (c is None) == (k is None)
        if k is not None:
            fark = max(fark, goreli_fark(c, k))
    return fark, ak


@pytest.mark.parametrize('kip', KIPLER)
@pytest.mark.parametrize('izgara', IZGARALAR)
def test_kalinti_kahinle_ayni(izgara, kip):
    grid = IZGARALAR[izgara]()
    cpp, py = KIPLER[kip]
    for t, genlik in enumerate((0.0, 0.02, 0.3)):
        U = bozulmus_durum(grid, py.get('Pb'), genlik, [TOHUM, t])
        fark, aux = kalinti_kiyasi(grid, U, cpp, py)
        assert fark <= KAHIN_TOL, (izgara, kip, genlik, fark)
        if genlik == 0.3 and kip != 'birinci_mertebe':
            assert aux['shock_sensor_cells'] > 0      # sensör dalı sınandı


def test_kalinti_karakteristik_pb_cikisi(monkeypatch):
    """OUTLET_PB_CHARACTERISTIC=True dalı (kâhinde modül anahtarı)."""
    monkeypatch.setattr(ec, 'OUTLET_PB_CHARACTERISTIC', True)
    grid = lule_gridi(24, 6)
    U = bozulmus_durum(grid, LULE_PB_SOK, 0.05, TOHUM)
    fark, _ = kalinti_kiyasi(grid, U, {'Pb': LULE_PB_SOK, 'outlet_pb_characteristic': True},
                             {'Pb': LULE_PB_SOK})
    assert fark <= KAHIN_TOL, fark
    # Anahtar gerçekten farklı bir dal: kapalı hâli farklı sonuç verir.
    r1, _ = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK).residual(U)
    r2, _ = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK, outlet_pb_characteristic=True).residual(U)
    assert not np.allclose(r1[-1], r2[-1], rtol=1e-6)


def test_kalinti_cekirdek_basinci_dali_etkin():
    """Ses-altı duvar tabakalı çıkış: çapa kâhinle aynı ve çapasızdan farklı."""
    grid = lule_gridi(24, 6)
    U, _ = lule_baslangici(grid, None)
    w = ec.cons_to_prim_axisym(U, LULE_GAMMA)
    w[-1, -2:, 1] *= 0.2                       # duvara komşu iki hücre ses-altı
    w[-1, -2:, 3] *= np.array([1.1, 1.3])
    U = np.ascontiguousarray(ec.prim_to_cons_axisym(*np.moveaxis(w, -1, 0), LULE_GAMMA))
    fark, _ = kalinti_kiyasi(grid, U, *KIPLER['cekirdek_basinci'])
    assert fark <= KAHIN_TOL, fark
    r1, _ = euler(grid, **LULE_GAZ).residual(U)
    r2, _ = euler(grid, **LULE_GAZ, outlet_subsonic_anchor='core_pressure').residual(U)
    assert not np.allclose(r1[-1], r2[-1], rtol=1e-6)


def test_kalinti_donmus_egimle():
    """Verilen eğimler kullanılır; sensör yeniden uygulanmaz (kâhinle aynı)."""
    grid = lule_gridi(24, 6)
    U0 = bozulmus_durum(grid, LULE_PB_SOK, 0.02, [TOHUM, 1])
    _, _, egim = ec.residual_axisym(U0, grid, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0,
                                    Pb=LULE_PB_SOK, return_slopes=True)
    U1 = bozulmus_durum(grid, LULE_PB_SOK, 0.02, [TOHUM, 2])
    egim = tuple(np.ascontiguousarray(s) for s in egim)
    fark, aux = kalinti_kiyasi(grid, U1, {'Pb': LULE_PB_SOK}, {'Pb': LULE_PB_SOK}, slopes=egim)
    assert fark <= KAHIN_TOL, fark
    assert aux['shock_sensor_cells'] == 0


@pytest.mark.parametrize('izgara', IZGARALAR)
def test_yerel_zaman_adimi(izgara):
    grid = IZGARALAR[izgara]()
    U = bozulmus_durum(grid, None, 0.2, TOHUM)
    k = ec.local_dt_axisym(U, grid, LULE_GAMMA, 0.7)
    c = euler(grid, **LULE_GAZ).local_dt(U, 0.7)
    assert np.max(np.abs(c / k - 1.0)) <= KAHIN_TOL


def test_ilerletme_kahin_dongusuyle_ayni():
    """advance ⟷ steady.py'nin açık SSP-RK2 döngüsü (Python'da yeniden kurulu:
    aynı rampa, aynı yerel Δt, aynı iki aşama), 200 adım, şoklu vaka."""
    grid = lule_gridi(30, 6)
    ayar = dict(cfl_start=0.5, cfl_max=0.9, ramp_steps=100)
    U0, _ = lule_baslangici(grid, LULE_PB_SOK)
    olcek = kalinti_olcegi(grid, LULE_GAZ)
    V = grid.volume
    U, norm, giren = U0.copy(), [], []
    for it in range(ILERLETME_ADIM):
        cfl = 0.5 + (0.9 - 0.5) * min(1.0, it / 100.0)
        r1, aux = ec.residual_axisym(U, grid, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0,
                                     Pb=LULE_PB_SOK)
        norm.append(np.sqrt(np.sum(r1[..., 0] ** 2 * V) / np.sum(V)) / olcek)
        giren.append(aux['mass_flow_in_kg_s'])
        dt = ec.local_dt_axisym(U, grid, LULE_GAMMA, cfl)[..., None]
        u1 = U + dt * r1
        r2, _ = ec.residual_axisym(u1, grid, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0,
                                   Pb=LULE_PB_SOK)
        U = 0.5 * (U + u1 + dt * r2)
    e = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK)
    s = e.advance(U0, ILERLETME_ADIM, residual_scale=olcek, **ayar)
    sinir = KAHIN_TOL * ILERLETME_ADIM
    assert s['steps'] == ILERLETME_ADIM
    assert goreli_fark(s['U'], U) <= sinir
    assert np.max(np.abs(s['residual_norm'] / np.array(norm) - 1.0)) <= sinir
    assert np.max(np.abs(s['mass_flow_in_kg_s'] / np.array(giren) - 1.0)) <= sinir
    # Dilimlenmiş koşum (step_offset) tek parça koşumla BİT aynı.
    a = e.advance(U0, 70, residual_scale=olcek, **ayar)
    b = e.advance(a['U'], ILERLETME_ADIM - 70, step_offset=70, residual_scale=olcek, **ayar)
    assert np.array_equal(b['U'], s['U'])


# ---------------------------------------------------------------------------
# Şok bandı akısı (C1 seçeneği): kâhin parçalarıyla kurulmuş bağımsız karşılık
# ---------------------------------------------------------------------------

def c1_kalintisi(U, grid, Pb):
    """gelistirme-c1 harmanı: HLLC akısı + çekirdek (φ = 0) yüzlerinde HLL.

    Kâhinin (main) parçalarından kurulur; HLL testin kendi formülüdür
    (hll_bagimsiz). Döner: (kalıntı, HLL yüz sayısı).
    """
    g = LULE_GAMMA
    geom = ec.precompute_geometry(grid)
    w = ec.cons_to_prim_axisym(U, g)
    w_in = ec.inlet_state_from_stagnation(w[0], g, LULE_R, LULE_P0, LULE_T0)
    w_out = ec._outlet_state(w[-1], geom['n_out_hat'], g, Pb)
    wi = np.concatenate([w_in[None]] * 2 + [w] + [w_out[None]] * 2)
    n_w = geom['wall_n_hat']
    wj = np.moveaxis(np.concatenate(
        [ec._mirror_axis(w[:, 1])[:, None], ec._mirror_axis(w[:, 0])[:, None], w,
         ec._mirror_wall(w[:, -1], n_w)[:, None], ec._mirror_wall(w[:, -2], n_w)[:, None]],
        axis=1), 1, 0)
    r, _, (s_i, s_j) = ec.residual_axisym(U, grid, g, LULE_R, LULE_P0, LULE_T0, Pb=Pb,
                                          return_slopes=True)
    phi = ec.shock_cell_weight(wi[..., 3], wj[..., 3], w[..., 1], w[..., 2])
    if phi is None:
        return r, 0
    cek = phi <= 0.0
    ek = np.zeros((1, grid.nj), bool)
    yuz_i = np.concatenate([ek, cek]) | np.concatenate([cek, ek])
    ek = np.zeros((grid.ni, 1), bool)
    yuz_j = np.concatenate([ek, cek], 1) | np.concatenate([cek, ek], 1)
    yuz_j[:, -1] = False                          # duvar akısı analitik

    def fark(sol, sag, n, alan, yuz):
        """(F_HLL − F_HLLC)·S, yalnız çekirdek yüzlerinde."""
        nz, nr = n[..., 0], n[..., 1]

        def dondur(q):
            return np.stack([q[..., 0], q[..., 1] * nz + q[..., 2] * nr,
                             -q[..., 1] * nr + q[..., 2] * nz, q[..., 3]], -1)
        L, R = dondur(sol), dondur(sag)
        d = hll_bagimsiz(L, R, g)[0] - np.stack(
            hllc_flux(*np.moveaxis(L, -1, 0), *np.moveaxis(R, -1, 0), g), -1)
        geri = np.stack([d[..., 0], d[..., 1] * nz - d[..., 2] * nr,
                         d[..., 1] * nr + d[..., 2] * nz, d[..., 3]], -1)
        return np.where(yuz[..., None], geri * alan[..., None], 0.0)

    wl, wr = ec._edge_states(wi, s_i)
    di = fark(wl, wr, geom['n_hat_i'], geom['area_i'], yuz_i)
    wl, wr = (np.moveaxis(q, 0, 1) for q in ec._edge_states(wj, s_j))
    dj = fark(wl, wr, geom['n_hat_j'], geom['area_j'], yuz_j)
    ek = -(di[1:] - di[:-1]) - (dj[:, 1:] - dj[:, :-1])
    return r + ek / grid.volume[..., None], int(yuz_i.sum() + yuz_j.sum())


@pytest.mark.parametrize('izgara', ('24x6', '60x12', '40x16_yaka'))
def test_sok_bandi_akisi_c1_ile_ayni(izgara):
    grid = IZGARALAR[izgara]()
    # Genlik 0,3: üç ızgarada da şok çekirdeği (φ = 0) hücresi oluşur
    # (0,1'de 24×6'da oluşmuyordu; n_yuz > 0 iddiası bunu yakalar).
    U = bozulmus_durum(grid, LULE_PB_SOK, 0.3, TOHUM)
    k, n_yuz = c1_kalintisi(U, grid, LULE_PB_SOK)
    e = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK, shock_band_flux='hll')
    c, aux = e.residual(U)
    assert aux['shock_band_hll_faces'] == n_yuz > 0
    assert goreli_fark(c, k) <= KAHIN_TOL
    kapali, aux0 = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK).residual(U)
    assert aux0['shock_band_hll_faces'] == 0
    assert not np.array_equal(kapali, c)
    # Donmuş eğimde harman AÇIK kalır (C1 sözleşmesi): canlıyla bit-aynı.
    _, _, egim = e.residual(U, return_slopes=True)
    donmus, aux_d = e.residual(U, slopes=egim)
    assert np.array_equal(donmus, c)
    assert aux_d['shock_sensor_cells'] == 0 < aux_d['shock_sensor_cells_live']


def test_sok_bandi_soksuz_akista_dokunmaz():
    """Seçenek açık + şoksuz alan ya da birinci mertebe → bit-özdeş."""
    grid = lule_gridi(60, 12)
    U, _ = lule_baslangici(grid, LULE_PB)
    r0, aux = euler(grid, **LULE_GAZ, Pb=LULE_PB).residual(U)
    r1, _ = euler(grid, **LULE_GAZ, Pb=LULE_PB, shock_band_flux='hll').residual(U)
    assert aux['shock_sensor_cells'] == 0 and np.array_equal(r0, r1)
    U = bozulmus_durum(grid, LULE_PB_SOK, 0.1, TOHUM)
    bir = dict(LULE_GAZ, Pb=LULE_PB_SOK, second_order=False)
    r0, _ = euler(grid, **bir).residual(U)
    r1, _ = euler(grid, **bir, shock_band_flux='hll').residual(U)
    assert np.array_equal(r0, r1)

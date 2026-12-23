# tests/cfd_native — EULER kulvarı: doğrulama merdiveni (analitik ölçütler)
"""C++ Euler çekirdeği analitik çözümlere karşı (kâhin araya girmez).

Uzun koşular debug alt sürecinde SEÇİLMEZ (test_euler_debug.py). Ölçütler
sonuç görülmeden yazıldı. Kaynakları:
  * Sod, izantropik lüle, normal şok, korunum: main'deki tests/cfd
    bekçilerinin eşikleri (oradan İTHAL edilir; kopya sabit yok).
  * Serbest akış korunumu: ayrık özdeşlik (Σ S_z = 0, Σ S_r = 2πA) →
    kalıntı yuvarlama düzeyinde. Sınır SERBEST_TOL: akı ölçeğinin 1e-12'si
    (~4500 ε; bir hücrede ≤ 8 akı terimi + metriklerin kendi yuvarlaması).
"""

from __future__ import annotations

import numpy as np
import pytest

from hrma.cfd import euler_core as ec
from hrma.cfd import steady as st
from hrma.cfd.grid_axisym import AxisymGrid, _face_vectors, build_grid_from_wall
from tests.cfd import test_izantropik_lule as izl
from tests.cfd import test_korunum as kor
from tests.cfd import test_normal_sok as nsok
from tests.cfd import test_sod as sod
from tests.cfd.conftest import (
    LULE_GAMMA, LULE_L_CONV, LULE_P0, LULE_PB, LULE_PB_SOK, LULE_R, LULE_R_THROAT,
    LULE_T0, SOK_COZUCU, lule_duvar_yaricapi, lule_gridi,
)
from tests.cfd_native.test_euler_ortak import (
    LULE_GAZ, euler, kalinti_olcegi, lule_baslangici,
)

SERBEST_TOL = 1e-12


# ---------------------------------------------------------------------------
# 1. Sod şok tüpü (2B çekirdek, sabit kesitli silindir)
# ---------------------------------------------------------------------------

#: Boru yarıçapı: Δr = 5 ≫ Δz, böylece Δt'yi eksenel yüzler belirler.
SOD_YARICAP = 10.0
#: local_dt iki yüzü de toplar: CFL 1,6 ⟷ 1B'deki 0,8 (test_sod.py).
SOD_CFL = 1.6


def sod_kos(n):
    z = np.linspace(sod.X_LEFT, sod.X_RIGHT, n + 1)
    grid = build_grid_from_wall(z, np.full(n + 1, SOD_YARICAP), 2)
    x = grid.z_centers
    sol = x < sod.X_DIAPHRAGM
    U0 = np.ascontiguousarray(ec.prim_to_cons_axisym(
        np.where(sol, sod.RHO_L, sod.RHO_R), np.zeros_like(x), np.zeros_like(x),
        np.where(sol, sod.P_L, sod.P_R), sod.GAMMA_SOD))
    # Rezervuar = durgun sol durum (R = 1 → T0 = p/ρ); çıkış sağ durum.
    e = euler(grid, gamma=sod.GAMMA_SOD, R=1.0, P0=sod.P_L, T0=sod.P_L / sod.RHO_L)
    s = e.advance(U0, 20 * n, cfl_start=SOD_CFL, cfl_max=SOD_CFL, global_dt=True,
                  t_end=sod.T_END)
    assert s['reached_t_end'] and s['time'] == sod.T_END
    return grid, U0, s['U']


def sod_l1(n):
    grid, _, U = sod_kos(n)
    x = grid.z_centers[:, 0]
    ref = sod._exact_density(x, sod.GAMMA_SOD, sod.T_END)
    return [float(np.sum(np.abs(U[:, j, 0] - ref)) / n) for j in range(2)], U


def test_sod_l1_ve_mertebe():
    (h100, _), (h400, U) = sod_l1(100), sod_l1(400)
    print(f'BİLGİ Sod L1(ρ): N=100 {h100}, N=400 {h400}')
    assert max(h100) < sod.L1_LIMIT_100
    mertebe = np.log(max(h100) / max(h400)) / np.log(4.0)
    assert mertebe > sod.ORDER_MIN, mertebe
    # Yıldız bölgesi basıncı analitik p*'a %1 (test_sod.py ölçütü).
    p_star, u_star = sod._solve_star(sod.GAMMA_SOD)
    w = ec.cons_to_prim_axisym(U, sod.GAMMA_SOD)
    x = (np.arange(400) + 0.5) / 400
    temas = sod.X_DIAPHRAGM + u_star * sod.T_END
    pen = (x > temas + 0.05) & (x < temas + 0.12)
    assert abs(np.median(w[pen, 0, 3]) / p_star - 1.0) < 0.01
    # Düzlemsel dalga düzlemsel kalır: radyal hız yalnız yuvarlama.
    a = np.sqrt(sod.GAMMA_SOD * sod.P_L / sod.RHO_L)
    assert np.max(np.abs(w[..., 2])) <= SERBEST_TOL * a * 100


def test_sod_kutle_ve_enerji_korunumu():
    grid, U0, U = sod_kos(100)
    V = grid.volume
    for v in (0, 3):
        once, sonra = np.sum(U0[..., v] * V), np.sum(U[..., v] * V)
        assert abs(sonra / once - 1.0) < 1e-12, (v, sonra / once - 1.0)


# ---------------------------------------------------------------------------
# 2. Serbest akış korunumu
# ---------------------------------------------------------------------------

def aki_olcegi(rho, a, u, p, alan):
    """Bir yüz akısının büyüklüğü (değişken başına)."""
    c = abs(u) + a
    return np.array([rho * c, rho * c * c, rho * c * c, (3.5 * p + rho * u * u) * c]) * alan


def test_durgun_duzgun_gaz_dalgali_duvarda_korunur():
    """p sabit, u = 0: basınç kaynağı ile yüz akıları tam sadeleşir."""
    grid = lule_gridi(60, 12)
    p, T = LULE_P0, LULE_T0
    rho = p / (LULE_R * T)
    a = np.sqrt(LULE_GAMMA * LULE_R * T)
    U = np.ascontiguousarray(ec.prim_to_cons_axisym(
        np.full((60, 12), rho), np.zeros((60, 12)), np.zeros((60, 12)),
        np.full((60, 12), p), LULE_GAMMA))
    r, _ = euler(grid, **LULE_GAZ, Pb=p).residual(U)
    alan = max(np.linalg.norm(grid.face_i, axis=-1).max(),
               np.linalg.norm(grid.face_j, axis=-1).max())
    net = np.max(np.abs(r * grid.volume[..., None]), axis=(0, 1))
    assert np.all(net <= SERBEST_TOL * aki_olcegi(rho, a, 0.0, p, alan)), net


def metrikli_izgara(Z, R):
    """Rastgele düğümlü ızgaranın TAM dönel metrikleri (grid_axisym ile aynı
    formüller: ayakkabı bağı alanı, ∫∫ r dA, 2π·r_orta yüz vektörleri)."""
    k = [(Z[:-1, :-1], R[:-1, :-1]), (Z[1:, :-1], R[1:, :-1]),
         (Z[1:, 1:], R[1:, 1:]), (Z[:-1, 1:], R[:-1, 1:])]
    kenar = [(k[n], k[(n + 1) % 4]) for n in range(4)]
    alan = 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in kenar)
    moment = sum((a[1] + b[1]) * (a[0] * b[1] - b[0] * a[1]) for a, b in kenar) / 6.0
    assert alan.min() > 0.0
    fi, fip = _face_vectors(Z[:, :-1], R[:, :-1], Z[:, 1:], R[:, 1:], '+i')
    fj, fjp = _face_vectors(Z[:-1], R[:-1], Z[1:], R[1:], '+j')
    return AxisymGrid(Z=Z, R=R, area_planar=alan, volume=2.0 * np.pi * moment, face_i=fi,
                      face_j=fj, face_i_planar=fip, face_j_planar=fjp, z_centers=alan * 0.0,
                      r_centers=moment / alan, ni=Z.shape[0] - 1, nj=Z.shape[1] - 1)


@pytest.mark.parametrize('mach', (0.3, 0.9))
def test_duzgun_eksenel_akis_carpik_izgarada_korunur(mach):
    """Sabit yarıçaplı boruda düzgün akış; iç düğümler %25 rastgele kayık.

    Giriş rezervuarı ve Pb akışın kendi durma/statik değerleridir: analitik
    kararlı çözüm düzgün akışın kendisidir."""
    ni, nj = 24, 10
    rng = np.random.default_rng(20261222)
    Z, R = np.meshgrid(np.linspace(0.0, 2.4, ni + 1), np.linspace(0.0, 1.0, nj + 1),
                       indexing='ij')
    Z[1:-1, 1:-1] += 0.25 * 0.1 * rng.uniform(-1, 1, (ni - 1, nj - 1))
    R[1:-1, 1:-1] += 0.25 * 0.1 * rng.uniform(-1, 1, (ni - 1, nj - 1))
    grid = metrikli_izgara(Z, R)
    g, gazR, p, T = 1.3, 320.0, 2.0e6, 1800.0
    rho, a = p / (gazR * T), np.sqrt(g * gazR * T)
    u = mach * a
    kat = 1.0 + 0.5 * (g - 1.0) * mach ** 2
    s = (ni, nj)
    U = np.ascontiguousarray(ec.prim_to_cons_axisym(
        np.full(s, rho), np.full(s, u), np.zeros(s), np.full(s, p), g))
    e = euler(grid, gamma=g, R=gazR, P0=p * kat ** (g / (g - 1.0)), T0=T * kat, Pb=p)
    r, aux = e.residual(U)
    alan = max(np.linalg.norm(grid.face_i, axis=-1).max(),
               np.linalg.norm(grid.face_j, axis=-1).max())
    net = np.max(np.abs(r * grid.volume[..., None]), axis=(0, 1))
    assert np.all(net <= SERBEST_TOL * aki_olcegi(rho, a, u, p, alan)), net
    assert abs(aux['mass_flow_in_kg_s'] / (rho * u * np.pi) - 1.0) < SERBEST_TOL * 10
    # Zaman ilerletmede de kalır.
    son = e.advance(U, 200, cfl_start=0.9, cfl_max=0.9)['U']
    fark = np.max(np.abs(son - U), axis=(0, 1)) / np.array(
        [rho, rho * a, rho * a, p / (g - 1.0)])
    assert fark.max() <= SERBEST_TOL * 100, fark


# ---------------------------------------------------------------------------
# 3-4. Kararlı lüle vakaları: izantropik ve iç normal şok
# ---------------------------------------------------------------------------

def sonuc_sozlugu(grid, U, i_bogaz, e, egim=None):
    """tests/cfd dedektörlerinin beklediği alanlar + korunum bütçesi."""
    z, m, p = st._section_averages(U, grid, LULE_GAMMA)
    _, b = e.residual(U, slopes=egim)
    return {'section_average': {'z_m': z, 'mach': m, 'pressure_Pa': p},
            'throat': {'i': i_bogaz}, **b,
            'mass_balance_rel': abs(b['mass_flow_in_kg_s'] - b['mass_flow_out_kg_s'])
            / abs(b['mass_flow_in_kg_s']),
            'energy_balance_rel': abs(b['energy_flux_in_W'] - b['energy_flux_out_W'])
            / abs(b['energy_flux_in_W'])}


RAMPA = dict(cfl_start=st.DEFAULT_CFL_START, cfl_max=st.DEFAULT_CFL_MAX,
             ramp_steps=st.DEFAULT_RAMP_ITERS)


def izantropik_coz(ni, nj):
    """Canlı minmod platosuna kadar yürü, eğimleri dondur, derin yakınsat.

    Dondurma steady.py'nin beyanlı yöntemidir (minmod salınımı kalıntıyı
    platoda bırakır). Burada an SABİTTİR (4000 adım; steady 120×24'te
    plato penceresiyle seçer): çekirdek sınanıyor, dondurma kuralı değil.
    """
    grid = lule_gridi(ni, nj)
    e = euler(grid, **LULE_GAZ, Pb=LULE_PB)
    olcek = kalinti_olcegi(grid, LULE_GAZ)
    U, i_bogaz = lule_baslangici(grid, LULE_PB)
    s = e.advance(U, 4000, residual_scale=olcek, **RAMPA)
    _, aux, egim = e.residual(s['U'], return_slopes=True)
    assert aux['shock_sensor_cells'] == 0
    s = e.advance(s['U'], 20000, step_offset=4000, residual_scale=olcek, slopes=egim,
                  residual_tol=1e-12, **RAMPA)
    return grid, s, sonuc_sozlugu(grid, s['U'], i_bogaz, e, egim)


@pytest.fixture(scope='module')
def izantropik():
    return izantropik_coz(120, 24)


def test_izantropik_lule_debi_mach_ve_butce(izantropik):
    grid, s, res = izantropik
    print(f"BİLGİ izantropik 120×24: {4000 + s['steps']} adım, kalıntı "
          f"{s['residual_norm'][-1]:.2e}, kütle {res['mass_balance_rel']:.2e}, "
          f"enerji {res['energy_balance_rel']:.2e}")
    assert res['wall_mass_flux_kg_s'] == 0.0
    assert res['mass_balance_rel'] < kor.KUTLE_ARTIK_TOL
    assert res['energy_balance_rel'] < kor.ENERJI_ARTIK_TOL
    # Debi, kesit ortalamalı M(x): main'in kendi bekçileri, aynı eşiklerle.
    izl.test_bogaz_kutle_debisi_analitik((grid, res))
    izl.test_kesit_mach_izantropik((grid, res))


def test_izantropik_toplam_basinc_ve_entalpi(izantropik):
    """Şoksuz adyabatik akış: durma entalpisi her hücrede h0, durma basıncı P0.

    h0 korunumu ayrık şemada da TAMDIR (HLLC toplam entalpiyi kararlı hâlde
    korur; Toro §10 ve kâhinin wall akısı): ölçüt 1e-3. Durma basıncı kaybı
    sayısal yayınımdır; kesit ortalamasında ölçüt %1 (test_izantropik
    MDOT_REL_TOL ile aynı mertebe: debi ∝ p0)."""
    grid, s, _ = izantropik
    g = LULE_GAMMA
    w = ec.cons_to_prim_axisym(s['U'], g)
    h = g / (g - 1.0) * w[..., 3] / w[..., 0] + 0.5 * (w[..., 1] ** 2 + w[..., 2] ** 2)
    h0 = g / (g - 1.0) * LULE_R * LULE_T0
    print(f'BİLGİ h0 sapması maks {np.max(np.abs(h / h0 - 1.0)):.2e}')
    assert np.max(np.abs(h / h0 - 1.0)) < 1e-3
    m2 = (w[..., 1] ** 2 + w[..., 2] ** 2) * w[..., 0] / (g * w[..., 3])
    p0 = w[..., 3] * (1.0 + 0.5 * (g - 1.0) * m2) ** (g / (g - 1.0))
    p0_kesit = np.sum(p0 * grid.volume, 1) / np.sum(grid.volume, 1)
    print(f'BİLGİ p0 kesit sapması maks {np.max(np.abs(p0_kesit / LULE_P0 - 1.0)):.2e}')
    assert np.max(np.abs(p0_kesit / LULE_P0 - 1.0)) < izl.MDOT_REL_TOL


def test_izantropik_debi_cozunurlukle_iyilesir(izantropik):
    """60×12 → 120×24: debi hatası azalır (tests/cfd/test_cozunurluk deseni)."""
    g = LULE_GAMMA
    tam = (LULE_P0 * np.pi * LULE_R_THROAT ** 2 / np.sqrt(LULE_T0) * np.sqrt(g / LULE_R)
           * (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0))))
    kaba = izantropik_coz(60, 12)[2]['mass_flow_out_kg_s']
    ince = izantropik[2]['mass_flow_out_kg_s']
    print(f'BİLGİ debi hatası 60×12 {kaba / tam - 1:.3e}, 120×24 {ince / tam - 1:.3e}')
    assert abs(ince / tam - 1.0) < abs(kaba / tam - 1.0) < izl.MDOT_REL_TOL


@pytest.fixture(scope='module')
def ic_sok():
    grid = lule_gridi(120, 24)
    e = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK)
    U, i_bogaz = lule_baslangici(grid, LULE_PB_SOK)
    # Eğimler CANLI (sensör şok hücrelerinde birinci mertebeye indirir);
    # tol ve bütçe vakanın sözleşmesi: conftest SOK_COZUCU.
    s = e.advance(U, SOK_COZUCU['max_iters'], residual_scale=kalinti_olcegi(grid, LULE_GAZ),
                  residual_tol=SOK_COZUCU['tol_res'], **RAMPA)
    return grid, s, sonuc_sozlugu(grid, s['U'], i_bogaz, e)


def test_normal_sok_konumu_cikis_basinci_ve_butce(ic_sok):
    grid, s, res = ic_sok
    z_s = nsok.sok_konumu_mach(res)
    z_ref = nsok.analitik_sok_konumu(LULE_PB_SOK, LULE_GAMMA)
    print(f"BİLGİ iç şok 120×24: {s['steps']} adım, z_s = {z_s:.5f} m, analitik "
          f"{z_ref:.5f} m, fark {1e3 * abs(z_s - z_ref):.3f} mm; kütle "
          f"{res['mass_balance_rel']:.2e}, enerji {res['energy_balance_rel']:.2e}")
    assert s['residual_below_tol'], s['residual_norm'][-1]
    assert res['shock_sensor_cells'] > 0
    nsok.test_sok_konumu_analitik((grid, res))
    nsok.test_dedektorler_tutarli((grid, res))
    nsok.test_cikis_basinci_pb((grid, res))
    nsok.test_korunum_butcesi_soklu((grid, res))


def test_normal_sok_durma_basinci_orani(ic_sok):
    """Şok ardı durma basıncı, analitik şok konumundaki Rankine–Hugoniot
    kaybına (Anderson Eş. 3.63) karşı. Ölçüt %2: şok konumu ölçütünün
    (1 mm) p02/p01'e yansıması ile izantropik p0 ölçütünün (%1) toplamı."""
    grid, s, res = ic_sok
    g = LULE_GAMMA
    w = ec.cons_to_prim_axisym(s['U'], g)
    m2 = (w[..., 1] ** 2 + w[..., 2] ** 2) * w[..., 0] / (g * w[..., 3])
    p0 = w[..., 3] * (1.0 + 0.5 * (g - 1.0) * m2) ** (g / (g - 1.0))
    z = np.asarray(res['section_average']['z_m'])
    z_ref = nsok.analitik_sok_konumu(LULE_PB_SOK, g)
    ard = z > z_ref + 0.02
    olculen = (np.sum((p0 * grid.volume)[ard]) / np.sum(grid.volume[ard])) / LULE_P0
    alan = (float(lule_duvar_yaricapi(np.array([z_ref]))[0]) / LULE_R_THROAT) ** 2
    m1 = nsok._mach_alandan(alan, g, supersonic=True)
    _, beklenen = nsok._normal_sok(m1, g)
    print(f'BİLGİ p02/p01: ölçülen {olculen:.5f}, analitik {beklenen:.5f} (M1={m1:.3f})')
    assert abs(olculen / beklenen - 1.0) < 0.02
    assert LULE_L_CONV < z_ref

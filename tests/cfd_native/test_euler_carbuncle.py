# tests/cfd_native — EULER kulvarı: şok bandı akısı seçeneği (HLL) ne onarır
"""``shock_band_flux='hll'`` (varsayılan KAPALI) iki ayrı kusura karşı sınanır.

1. ŞOKLU KARARLI HÂL LİMİT DÖNGÜSÜ — C1 kulvarının (gelistirme-c1) ölçülen
   hedefi. Vaka: tests/cfd/test_d37_cfd_c1.py (o dalda) C2 γ = 1,4, 30×6;
   orada harmanla yakınsar, harmansız 9000 iterasyonda yakınsamaz.
2. CARBUNCLE — şok cephesine paralel yüzlerde temas çözen akının enine
   bozulmayı büyütmesi (Quirk, "A contribution to the great Riemann solver
   debate", Int. J. Numer. Methods Fluids 18, 1994 — kaynak doğrulanmadı, bu
   oturumda yayın açılmadı). Vaka: silindirde ızgaraya paralel düzlemsel
   normal şok + yoğunlukta tohumlu gürültü ε = 1e-6.

ÖLÇÜT (sonuç görülmeden yazıldı, DEĞİŞTİRİLMEDİ): doğrusal kararlı şemada
enine hız ε mertebesinde kalır; kararsızlıkta ε'dan bağımsız genliğe büyür.
ENINE_BUYUK = 1e-2·a1 (10⁴·ε) üstü "carbuncle var", ENINE_KUCUK = 1e-4·a1
(10²·ε) altı "yok".

VAKANIN GEÇMİŞİ (saklanmıyor): ilk yazılan vaka laboratuvar çerçevesinde
İLERLEYEN M = 6 şoktu ve HLL bandı ölçütü TUTMADI (0,42·a1). İki ayrı neden
ölçüldü; ikisi de aşağıda strict xfail olarak açık durur:
  (a) Sensör hareketli şokta KÖR: sıkışma işareti akış yönüne göredir
      (dp·u > 0). Durgun gaza ilerleyen şokta basınç akış yönünde DÜŞER →
      düzlemsel şokta bayraklı hücre 0, seçenek hiçbir yüze dokunmaz. Sensör
      şokun durduğu çerçeve (kararlı hâl) içindir; C1/kâhin aynı kuraldır.
      250 hücre yolda maks |u_r|/a1 (hllc / hll): M = 3 4e-3 / 4e-3 (aynı),
      M = 4 5e-1 / 4e-1, M = 6 1,1 / 0,4.
  (b) Şok çerçevesinde M = 6'da HLL de yetmez. NumPy kâhinine bağımsız HLL
      takılıp HER yüzde ve birinci mertebede de aynı büyüme ölçüldü
      (düzlemsel sınırda, R0 = 1000, da): sınır akının kendisindedir, C++
      bağlamasında ya da bandın genişliğinde değil.
Mach taraması (C++, ürün düzeni, t = 100, maks |u_r|/a1, 22 Ara 2026):
  γ = 1,4  M:   1,5    2,0    2,5    3,0    3,5    4,0    4,5    6,0
    hllc      3e-07  9e-02  2e-01  2e-01  3e-01  3e-01  4e-01  5e-01
    hll bandı 1e-07  4e-07  9e-07  6e-06  7e-05  1e-02  1e-01  3e-01
  γ = 1,2'de hll bandı M = 3'e kadar ≤ 2e-05, M = 3,5'te 3e-02.
SONUÇ: seçenek M ≤ 3'te onarır, M ≳ 3,5'te ONARMAZ. Aşağıdaki geçen vakalar
bu yüzden M = 2 ve 3'tür.
"""

from __future__ import annotations

import numpy as np
import pytest

from hrma.cfd import euler_core as ec
from hrma.cfd.grid_axisym import build_grid_from_wall
from tests.cfd.conftest import lule_gridi
from tests.cfd_native.test_euler_dogrulama import RAMPA
from tests.cfd_native.test_euler_ortak import euler, kalinti_olcegi, lule_baslangici

GURULTU = 1e-6
ENINE_BUYUK = 1e-2
ENINE_KUCUK = 1e-4

#: gelistirme-c1 tests/cfd/test_d37_cfd_c1.py: C2_AYAR, C2_30x6_BUTCE.
C2_GAZ = dict(gamma=1.4, R=287.05, P0=4.0e6, T0=1500.0)
C2_PB = 2262654.9536829386
C2_TOL = 2e-6
C2_BUTCE = 9000


def c2_kos(band):
    grid = lule_gridi(30, 6)
    U, _ = lule_baslangici(grid, C2_PB, C2_GAZ)
    e = euler(grid, **C2_GAZ, Pb=C2_PB, shock_band_flux=band)
    return e.advance(U, C2_BUTCE, residual_scale=kalinti_olcegi(grid, C2_GAZ),
                     residual_tol=C2_TOL, **RAMPA)


def test_soklu_limit_dongusu_hll_ile_kalkar_hllc_ile_surer():
    acik, kapali = c2_kos('hll'), c2_kos('hllc')
    son = kapali['residual_norm'][-2000:]
    print(f"BİLGİ C2 30×6: hll {acik['steps']} adımda {acik['residual_norm'][-1]:.2e}; "
          f"hllc {kapali['steps']} adım, son 2000'de min {son.min():.2e} maks {son.max():.2e}")
    assert acik['residual_below_tol']
    assert not kapali['residual_below_tol'] and son.min() > C2_TOL


# ---------------------------------------------------------------------------
# Düzlemsel normal şok, eksenel simetrik silindir
# ---------------------------------------------------------------------------

NJ = 20
I_SABIT = 5          # her dilimde şok önü/ardı tam duruma geri konan giriş kolonları


def rankine_hugoniot(mach, g):
    """Şok önü ρ = 1, a = 1 (p = 1/γ): (ρ2, p2). Toro §3.1; Anderson Böl. 3."""
    rho = (g + 1.0) * mach ** 2 / ((g - 1.0) * mach ** 2 + 2.0)
    p = (1.0 / g) * (1.0 + 2.0 * g / (g + 1.0) * (mach ** 2 - 1.0))
    return rho, p


def boru_kos(sol, sag, band, g, ni, i_sok, t_son, Pb=None):
    """(ρ, u, p) sol|sağ sıçraması; döner (maks |u_r| / a1, son ilkel alan).

    Giriş kolonları her 10 adımda tam sol duruma konur: çekirdeğin giriş
    sınırı ses-altı rezervuardır, burada giriş ses üstüdür.
    """
    grid = build_grid_from_wall(np.arange(ni + 1.0), np.full(ni + 1, float(NJ)), NJ)
    rng = np.random.default_rng(20261222)
    s = (ni, NJ)
    on = np.arange(ni)[:, None] < i_sok
    rho, u, p = (np.where(on, a, b) * np.ones(s) for a, b in zip(sol, sag))
    rho = rho * (1.0 + GURULTU * rng.uniform(-1.0, 1.0, s))
    rho[:I_SABIT] = sol[0]
    U = np.ascontiguousarray(ec.prim_to_cons_axisym(rho, u, np.zeros(s), p, g))
    # Rezervuar: sol durumun durma değerleri (R = 1).
    kat = 1.0 + 0.5 * (g - 1.0) * sol[1] ** 2 * sol[0] / (g * sol[2])
    e = euler(grid, gamma=g, R=1.0, P0=sol[2] * kat ** (g / (g - 1.0)),
              T0=sol[2] / sol[0] * kat, Pb=Pb, shock_band_flux=band)
    sabit = U[:I_SABIT].copy()
    t, enine = 0.0, 0.0
    while t < t_son:
        r = e.advance(U, 10, cfl_start=0.9, cfl_max=0.9, global_dt=True, t_end=t_son - t)
        U, t = r['U'], (t_son if r['reached_t_end'] else t + r['time'])
        U[:I_SABIT] = sabit
        w = ec.cons_to_prim_axisym(U, g)
        enine = max(enine, float(np.max(np.abs(w[..., 2]))))
    return enine, w


def duran_sok(mach, g, band):
    """Şok çerçevesi: gaz sola M ile girer, şok 30. hücrede durur, t = 100/a1."""
    rho2, p2 = rankine_hugoniot(mach, g)
    return boru_kos((1.0, mach, 1.0 / g), (rho2, mach / rho2, p2), band, g, 60, 30, 100.0,
                    Pb=p2)


@pytest.mark.parametrize('mach, g', ((2.0, 1.4), (3.0, 1.4), (2.0, 1.2), (3.0, 1.2)))
def test_carbuncle_hllc_ile_buyur_hll_bandi_ile_bastirilir(mach, g):
    buyuk, _ = duran_sok(mach, g, 'hllc')
    kucuk, w = duran_sok(mach, g, 'hll')
    print(f'BİLGİ M={mach}, γ={g}: maks|u_r|/a1 hllc {buyuk:.2e}, hll bandı {kucuk:.2e}')
    assert buyuk > ENINE_BUYUK
    assert kucuk < ENINE_KUCUK
    # Şok yerinde ve R–H sıçraması tam: şoktan 3 hücre ötede iki yan.
    rho2, p2 = rankine_hugoniot(mach, g)
    assert np.max(np.abs(w[:27, :, 3] * g - 1.0)) < 1e-4
    assert np.max(np.abs(w[34:, :, 3] / p2 - 1.0)) < 1e-4
    assert np.max(np.abs(w[34:, :, 1] / (mach / rho2) - 1.0)) < 1e-4


@pytest.mark.xfail(strict=True, reason='HLL bandı M ≳ 3,5 şokta yetmiyor (dosya başlığı b)')
def test_carbuncle_guclu_sok_M6():
    assert duran_sok(6.0, 1.4, 'hll')[0] < ENINE_KUCUK


@pytest.mark.xfail(strict=True, reason='şok sensörü hareketli şokta kör (dosya başlığı a)')
def test_carbuncle_hareketli_sok_M3():
    """M = 3 (duran şokta onarılan Mach) şok durgun gaza ilerler, 250 hücre."""
    rho2, p2 = rankine_hugoniot(3.0, 1.4)
    u2 = 3.0 * (1.0 - 1.0 / rho2)
    assert boru_kos((rho2, u2, p2), (1.0, 0.0, 1.0 / 1.4), 'hll', 1.4, 400, 60,
                    250.0 / 3.0)[0] < ENINE_KUCUK

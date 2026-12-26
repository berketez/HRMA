# -*- coding: utf-8 -*-
"""SA'nın iki yönlü örtük adımı ve dış çevrimin Anderson hızlandırması.

Ölçütler koşumdan önce yazıldı: native/cfd/tools/duvar_isisi/KABUL.md (S2, S3). Kök, adımdan
bağımsızdır: eski ve yeni yol aynı alana inmek zorundadır.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import (alan_farki, baslangic, goreli, hata_adi, olcum,
                                               sivi_vaka, soa)

YAPILAR = ('ref', 'debug')


def _cozucu(turbulence, ni=30, nj=8, **ek):
    import hrma_cfd_native as mod
    import numpy as np
    from tests.cfd_native.test_surucu_tekblok import _tasinim, _viskoz_ayar
    g, k = sivi_vaka(ni, nj)
    s = mod.solver.AxisymSolver(g, **k, boundary_order=1,
                                viscous=_viskoz_ayar(_tasinim(k), turbulence, **ek))
    return s, np.ascontiguousarray(baslangic(g, k))


def olc_donmus():
    """Donmuş akışta (soğuk duvarlı boru, 1/7 hız profili, y⁺ ~ 1 ağ) iki adımın kalıntı geçmişi.

    Soğuk duvar ∇ρ'yu, ince ağ log bölgesini getirir: eski adımın açık bıraktığı terimler buradadır.
    """
    import hrma_cfd_native as mod
    import numpy as np
    from hrma.cfd.grid_axisym import build_grid_from_wall
    G, R, P, T0, Tw = 1.4, 287.0, 1.0e6, 900.0, 450.0
    ni, nj, a = 20, 32, 0.02
    g = build_grid_from_wall(np.linspace(0.0, 0.3, ni + 1), np.full(ni + 1, a), nj,
                             first_cell_m=4e-6, stretch='geometric')
    f = np.minimum((a - g.r_centers) / (0.4 * a), 1.0) ** (1.0 / 7.0)
    u, T = 150.0 * f, Tw + (T0 - Tw) * f
    rho = P / (R * T)
    U = np.ascontiguousarray(np.stack([rho, rho * u, 0.0 * u, P / (G - 1) + 0.5 * rho * u ** 2], -1))
    s = mod.solver.AxisymSolver(g, gamma=G, R=R, P0=1.02 * P, T0=T0, viscous=dict(
        T_ref=T0, mu_ref=3.9e-5, cp=G * R / (G - 1), prandtl=0.7, prandtl_turbulent=0.9,
        viscosity_exponent=0.67, c_visc=4.0, turbulence='sa_neg', wall_thermal='isothermal',
        T_wall=np.full(ni, Tw), sa_nu_tilde_inf=2e-4))
    nu0 = np.full((ni, nj), 2e-4)
    h1, n1 = s.sa_relax(U, nu0, coupled=dict(sa_steps=400, sa_cfl=1e3))
    h2, n2 = s.sa_relax(U, nu0, coupled=dict(sa_steps=120, sa_cfl=1e5, sa_implicit='sweep'))
    adim = lambda h: next((k for k, x in enumerate(h) if x < 1e-8), None)  # noqa: E731
    return dict(son=[h1[-1], h2[-1]], adim=[adim(h1), adim(h2)], fark=goreli(n2, n1),
                en_kucuk=float(n2.min()), en_buyuk=float(n2.max() / nu0[0, 0]))


@pytest.mark.parametrize('cfg', YAPILAR)
def test_iki_yonlu_adim_ayni_koke_iner(cfg):
    s = olcum(cfg, 'test_g7_duvar_isisi', 'olc_donmus')
    assert max(s['son']) <= 1e-8, s                    # S3: ikisi de aynı denklemi çözüyor
    assert s['fark'] <= 1e-6, s                        # S2
    assert s['adim'][1] * 2 <= s['adim'][0], s         # iki yönlü adım belirgin hızlı
    assert s['en_kucuk'] > 0.0 and s['en_buyuk'] > 5.0, s


def olc_bagli():
    """Bağlı çözüm: Anderson'lı ve Anderson'sız koşu aynı alanda durur (SA ve SST)."""
    out = {}
    sec = dict(options=dict(tol_residual=1e-10, settle_tol=1e-9, max_residual_calls=200000))
    for ad, ek, cev in (('sa_neg', {}, dict(sa_cfl=5.0, max_cycles=600, tol_sa=1e-8)),
                        ('sst', dict(sst_k_inf=50.0, sst_omega_inf=2.0e5),
                         dict(sa_cfl=20.0, max_cycles=600, tol_sa=1e-8))):
        s, U = _cozucu(ad, **ek)
        a = s.solve(U, coupled=cev, **sec)
        yeni = dict(cev, anderson=8)
        if ad == 'sa_neg':
            yeni.update(sa_implicit='sweep', sa_cfl=1e4)
        b = s.solve(U, coupled=yeni, **sec)
        t = 'nu_tilde' if ad == 'sa_neg' else 'k'
        out[ad] = dict(neden=[a['reason'], b['reason']], cevrim=[len(a['cycles']), len(b['cycles'])],
                       U=alan_farki(soa(b['U']), soa(a['U'])), turb=goreli(b[t], a[t]))
    s, U = _cozucu('sa_neg')
    out['hata'] = [hata_adi(s.solve, U, coupled=c)[0] for c in
                   (dict(anderson=-1), dict(anderson=51), dict(anderson_start=0.0), dict(sa_implicit='x'))]
    return out


@pytest.mark.parametrize('cfg', YAPILAR)
def test_anderson_koku_degistirmez(cfg):
    s = olcum(cfg, 'test_g7_duvar_isisi', 'olc_bagli')
    for ad in ('sa_neg', 'sst'):
        d = s[ad]
        assert d['neden'] == ['converged', 'converged'], s
        assert d['U'] <= 1e-6 and d['turb'] <= 1e-6, s
        assert d['cevrim'][1] <= d['cevrim'][0], s
    assert s['hata'] == ['ValueError'] * 4

# -*- coding: utf-8 -*-
"""v3.1 CFD 3B · viskoz sürücü: Blasius, NASA TMR düz levha (SA), adlı retler, debug.

ÖLÇÜTLER: ``native/cfd/tools/ns3d/KABUL_NS3D.md`` (koşumdan önce yazıldı).
Vakalar ``native/cfd/tools/ns3d/duz_levha.py`` ve ``nozul.py``'dedir.
"""

from __future__ import annotations

import importlib.util
import math
import pathlib

import pytest

from tests.cfd_native.test_e3_ortak import YAPILAR, hata_adi, olcum

B1_BLASIUS = 0.03
T4_CF = 0.02
T5_LOG = 0.3
N1_KALINTI = 1e-8

ARAC = pathlib.Path(__file__).resolve().parents[2] / 'native' / 'cfd' / 'tools' / 'ns3d'


def arac(ad):
    spec = importlib.util.spec_from_file_location('ns3d_' + ad, ARAC / f'{ad}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def olc_blasius():
    return arac('duz_levha').blasius(48)


def test_blasius_duz_levha():
    s = olcum('fast', 'test_n3_cozucu', 'olc_blasius')
    print(f'BİLGİ {s}')
    assert s['neden'] == 'converged' and s['kalinti'] <= N1_KALINTI
    assert s['fark_maks'] <= B1_BLASIUS


def olc_tmr():
    m = arac('duz_levha')
    return [m.tmr(n) for n in (48, 96)]


def test_tmr_duz_levha_sa():
    kaba, ince = olcum('fast', 'test_n3_cozucu', 'olc_tmr')
    print(f'BİLGİ {kaba}\nBİLGİ {ince}')
    for q in (kaba, ince):
        assert q['neden'] == 'converged'
        assert max(q['kalinti'], q['kalinti_sa']) <= N1_KALINTI
    assert abs(ince['tmr_oran']) <= T4_CF
    assert abs(ince['tmr_oran']) < abs(kaba['tmr_oran'])
    assert ince['log_sapma_maks'] <= T5_LOG
    assert ince['mu_t_mu'] > 100.0                      # akış gerçekten türbülanslı


# --- D1, D2: 2B viskoz çözücüye iniş ---------------------------------------------

D1_LAMINER, D1_SA, D2_DEBI = 0.02, 0.03, 0.005


def olc_2b_inis():
    """HRMA sıvı lülesi, 5°'lik dilim ⟷ 2B çözücü, aynı (x, r) düğümleri. Viskozite
    100 katına çıkarılır (SINAMA): sınır tabaka bu ağlarda çözülür (y⁺ ≤ ~4) ve kıyas
    duvar türevi formülünü değil akışı ölçer. Gerçek viskozite: ``OLCUM_NS3D.md``."""
    m = arac('nozul')
    s = {}
    for ad, tur, ni, nj, um in (('laminer_60', 'laminer', 60, 24, 100.0),
                                ('laminer_120', 'laminer', 120, 48, 50.0),
                                ('sa_120', 'sa', 120, 48, 50.0)):
        s[ad] = m.kiyas(tur, ni, nj, um, mu_kat=100.0, tol=1e-8)
        s[ad].pop('egri')
    return s


def test_nozul_dilimi_2b_cozucuye_iner():
    s = olcum('fast', 'test_n3_cozucu', 'olc_2b_inis')
    print(f'BİLGİ {s}')
    for q in s.values():
        assert q['iki_boyut']['neden'] == q['uc_boyut']['neden'] == 'converged'
        assert q['uc_boyut']['kalinti'] <= N1_KALINTI
        assert abs(q['debi_fark']) <= D2_DEBI
        assert q['teta_yayilimi'] <= 1e-6
    assert s['laminer_120']['q_fark_maks_ic'] < s['laminer_60']['q_fark_maks_ic']


@pytest.mark.xfail(strict=True, reason='D1 SA: yüz işi düzeltmesinden (V1 enerji) sonra boğaz '
                   'köşesindeki tek istasyonda %3,1 (önce %2,65); ortanca %0,125’ten %0,111’e indi. '
                   '2B çekirdekte bu düzeltme yok: OLCUM_ONARIM.md')
def test_d1_sa_120x48():
    s = olcum('fast', 'test_n3_cozucu', 'olc_2b_inis')
    assert s['sa_120']['q_fark_maks_ic'] <= D1_SA


@pytest.mark.xfail(strict=True, reason='D1 laminer: 120×48\'de boğaz ardındaki tek istasyonda '
                   '%2,6 (60×24\'te %4,6); ince ağ: OLCUM_NS3D.md')
def test_d1_laminer_120x48():
    s = olcum('fast', 'test_n3_cozucu', 'olc_2b_inis')
    assert s['laminer_120']['q_fark_maks_ic'] <= D1_LAMINER


# --- N2, K1: adlı ret ve debug yapı ---------------------------------------------

def _duvarli_lule(ni=12, nc=4, nr=4, tur='noslip_isothermal'):
    """Tam çevre O-H sıvı lülesi (5 blok, 10 arayüz), kaymaz duvarlı."""
    from tests.cfd_native import test_e3_ortak as o
    a = o.lule_oh(ni, nc, nr)
    for p in a['patches']:
        if p['name'] == 'duvar':
            p.update(kind=tur, params=dict(T_wall=2000.0) if tur == 'noslip_isothermal' else {})
        elif p['name'] == 'cikis':
            p['params']['T'] = 1000.0
    return a


#: Sınama viskozitesi: kaba ağda sınır tabakayı çözmek için gerçek değerin ~100 katı.
LULE_VISKOZ = dict(law='power', mu_ref=1.0e-2, T_ref=3328.0, exponent=0.6, prandtl=0.72)


def _lule_alani(a, turb):
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    g = o.SIVI_GAZ
    U = []
    z, rw = o.sivi_duvar(400)
    ab = float(rw.min()) ** 2
    M = np.linspace(0.02, 4.0, 4000)
    k = g['gamma']
    oran = (2 / (k + 1) * (1 + 0.5 * (k - 1) * M ** 2)) ** (0.5 * (k + 1) / (k - 1)) / M
    for b in a['blocks']:
        c = o.merkez(b['nodes'])
        r2 = np.interp(c[..., 0], z, rw) ** 2 / ab
        alt = c[..., 0] < z[int(np.argmin(rw))]
        m = np.where(alt, np.interp(-r2, -oran[M <= 1], M[M <= 1]),
                     np.interp(r2, oran[M >= 1], M[M >= 1]))
        t = 1 + 0.5 * (k - 1) * m ** 2
        T, p = g['T0'] / t, g['P0'] / t ** (k / (k - 1))
        s = 0.0 * T
        W = np.stack([p / (g['R'] * T), m * np.sqrt(k * g['R'] * T), s, s, p])
        u = o.cons(W, k)
        if turb:
            u = np.concatenate([u, (3.0 * LULE_VISKOZ['mu_ref'] * (T / 3328.0) ** 0.6)[None]])
        U.append(np.ascontiguousarray(u))
    return U


def olc_lule_adim():
    """Çok bloklu lülede laminer ve SA: birkaç Newton adımı; debug'da da koşar."""
    import hrma_cfd_native as m
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    s = {}
    for turb in (False, True):
        a = _duvarli_lule()
        c = m.ns3.NavierStokes3D(a, gamma=o.SIVI_GAZ['gamma'], R=o.SIVI_GAZ['R'],
                                 viscous=dict(LULE_VISKOZ, turbulent=turb))
        U = _lule_alani(a, turb)
        once = [u.copy() for u in U]
        v = c.solve_steady(U, options=dict(max_steps=14, tol_residual=1e-12))
        f = c.patch_fluxes()
        s['sa' if turb else 'laminer'] = dict(
            neden=v['reason'], ilk=v['steps'][0][2], son=v['residual'],
            sonlu=bool(all(np.isfinite(u).all() for u in v['U'])),
            girdi_ayni=bool(all(np.array_equal(x, y) for x, y in zip(U, once))),
            q_poz=float(min(c.wall(q)['q'].min() for q, p in enumerate(a['patches'])
                            if p['name'] == 'duvar')),
            enerji_giris=f['giris']['energy'], mu_t=v['mu_t_over_mu_max'])
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_cok_bloklu_lule_adimlari(cfg):
    s = olcum(cfg, 'test_n3_cozucu', 'olc_lule_adim')
    print(f'BİLGİ {s}')
    for ad in ('laminer', 'sa'):
        q = s[ad]
        assert q['sonlu'] and q['girdi_ayni'] and q['son'] < 0.2 * q['ilk'], ad
        assert q['q_poz'] > 0.0, ad                       # soğuk duvar: ısı duvara
    assert s['sa']['mu_t'] > 0.0


def olc_ret():
    import hrma_cfd_native as m
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    N = m.ns3.NavierStokes3D
    gaz = dict(gamma=o.SIVI_GAZ['gamma'], R=o.SIVI_GAZ['R'])
    vis = dict(LULE_VISKOZ)
    a = _duvarli_lule()
    U = _lule_alani(a, False)

    def yamali(**k):
        b = _duvarli_lule()
        for p in b['patches']:
            if p['name'] == 'duvar':
                p.update(**k)
        return b

    def eksik(ad):
        return {k: v for k, v in vis.items() if k != ad}
    c = N(a, **gaz, viscous=vis)
    t = N(a, **gaz, viscous=dict(vis, turbulent=True))
    bozuk = [u.copy() for u in U]
    bozuk[1][4, 2, 1, 1] = -1.0
    nan = [u.copy() for u in _lule_alani(a, True)]
    nan[0][5, 1, 1, 1] = np.nan
    return {
        'T_wall_yok': hata_adi(N, yamali(params={}), **gaz, viscous=vis),
        'T_wall_sifir': hata_adi(N, yamali(params=dict(T_wall=0.0)), **gaz, viscous=vis),
        'T_wall_sekil': hata_adi(N, yamali(params=dict(T_wall=np.ones((2, 2)))), **gaz,
                                 viscous=vis),
        'prandtl': hata_adi(N, a, **gaz, viscous=dict(vis, prandtl=0.0)),
        'prandtl_yok': hata_adi(N, a, **gaz, viscous=eksik('prandtl')),
        'yasa': hata_adi(N, a, **gaz, viscous=dict(vis, law='yok')),
        'sutherland_S': hata_adi(N, a, **gaz, viscous=dict(eksik('exponent'), law='sutherland',
                                                           S=-1.0)),
        'fazla': hata_adi(N, a, **gaz, viscous=dict(vis, yok=1)),
        'sa_oran': hata_adi(N, a, **gaz, viscous=dict(vis, turbulent=True,
                                                      sa_freestream_ratio=9.0)),
        'sa_duvarsiz': hata_adi(N, yamali(kind='slip_wall', params={}), **gaz,
                                viscous=dict(vis, turbulent=True)),
        'sekil': hata_adi(t.residual, U),
        'tur': hata_adi(c.residual, [u.astype(np.float32) for u in U]),
        'basinc': hata_adi(c.residual, bozuk),
        'nan_nu': hata_adi(t.residual, nan),
        'duvar_degil': hata_adi(c.wall, 0),
        'mesafe_laminer': hata_adi(c.wall_distance, 0),
        'gamma': hata_adi(N, a, gamma=1.0, R=gaz['R'], viscous=vis),
    }


@pytest.mark.parametrize('cfg', YAPILAR)
def test_bozuk_girdi_adli_ret(cfg):
    s = olcum(cfg, 'test_n3_cozucu', 'olc_ret')
    print(f'BİLGİ {s}')
    bek = dict.fromkeys(s, 'ValueError')
    bek.update(T_wall_yok='MeshError', T_wall_sifir='MeshError', sa_duvarsiz='MeshError',
               tur='TypeError', basinc='EulerNonPhysicalStateError',
               nan_nu='EulerNonPhysicalStateError')
    for ad, h in s.items():
        assert h[0] == bek[ad], (ad, h)


def test_kosu_adiyla_biter():
    s = olcum('ref', 'test_n3_cozucu', 'olc_kesme')
    print(f'BİLGİ {s}')
    assert s['butce'][0] == 'time_budget' and s['iptal'][0] == 'cancelled'
    assert s['butce'][1] and s['iptal'][1]


def olc_kesme():
    import hrma_cfd_native as m
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    a = _duvarli_lule()
    c = m.ns3.NavierStokes3D(a, gamma=o.SIVI_GAZ['gamma'], R=o.SIVI_GAZ['R'],
                             viscous=dict(LULE_VISKOZ, turbulent=True))
    U = _lule_alani(a, True)
    b = c.solve_steady(U, options=dict(tol_residual=1e-14), time_budget_s=1e-3)
    say = []

    def geri(p):
        say.append(p['residual'])
        return len(say) < 3
    i = c.solve_steady(U, options=dict(tol_residual=1e-14), progress=geri,
                       progress_interval_s=0.0)
    return dict(butce=[b['reason'], bool(all(np.isfinite(u).all() for u in b['U']))],
                iptal=[i['reason'], bool(all(np.isfinite(u).all() for u in i['U']))],
                cagri=len(say), log=math.log10(max(b['residual'], 1e-300)))

# -*- coding: utf-8 -*-
"""V31 VİSKOZ kulvarı — ortak düzenek, ızgaralar, sabit eşitliği ve girdi reddi.

DÜZENEK: eklenti ALT SÜREÇTE yüklenir (debug'da ASan çalışma zamanı ve kayan
nokta tuzağı pytest sürecini öldürmesin). Her test modülünün ``olc_*``
işlevleri tek alt süreçte koşar, her biri bir JSON satırı basar; pytest
düğümleri o sayılara ölçüt uygular. Alt süreç pytest'in kendi yorumlayıcısıdır
(numpy ve hrma ister); eklenti cp312 ABI'sidir, başka sürümde atlanır.

ÖLÇÜTLER koşumdan ÖNCE yazıldı (ara kayıt commit'i). Kâhin toleransı
SOZLESME.md'nin sayısıdır: alanın en büyük değerine göre 1e-12.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import traceback

import pytest

from tests.cfd_native import (CALISMA_ZAMAN_ASIMI, KOK, METIN,
                              calistir_ortami, derle, yerel_atla)

#: Kâhin (Python) ⟷ yerel çekirdek, alanın en büyük mutlak değerine göre.
KAHIN_TOL = 1.0e-12
#: Hızlandırılmış süpürme (SweepControl::accelerated) ⟷ kâhin yolu. İki yol da
#: gradyanı 1e-12 bağıl güncellemede (ya da yuvarlama tabanında) bırakır;
#: kalıntı gradyanın bir türevi daha olduğundan iki mertebe pay verildi.
HIZLI_TOL = 1.0e-10
#: fast yapılandırması (FMA serbest) ⟷ kâhin: SOZLESME.md 1e-12'yi yalnız ref
#: için ister; FMA her çarpım-toplamı bir ulp değiştirebilir ve kalıntı akı
#: farklarının farkıdır. Ölçüt fast ilk kez koşulmadan yazıldı.
FAST_TOL = 1.0e-10
#: Sınanan yapılandırmalar: debug (ASan+UBSan+sınır+tuzak) ve ref.
YAPILAR = ('debug', 'ref')
_IM = '@@VISKOZ@@'
_onbellek = {}


# ---------------------------------------------------------------------------
# Alt süreç düzeneği
# ---------------------------------------------------------------------------

def _json_uygun(x):
    import numpy as np
    if isinstance(x, dict):
        return {str(k): _json_uygun(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_uygun(v) for v in x]
    if isinstance(x, np.ndarray):
        return _json_uygun(x.tolist())
    if isinstance(x, np.generic):
        return x.item()
    return x


def cocuk(modul):
    """Alt süreç gövdesi: modülün bütün ``olc_*`` işlevleri."""
    m = importlib.import_module(modul)
    for ad in sorted(a for a in dir(m) if a.startswith('olc_')):
        try:
            satir = {'ad': ad, 'sonuc': _json_uygun(getattr(m, ad)())}
        except Exception:                                  # rapora taşınır
            satir = {'ad': ad, 'hata': traceback.format_exc()}
        print(_IM + json.dumps(satir), flush=True)


def olcum(cfg, modul, ad):
    """``modul.ad`` ölçümünün sonucu (modül başına tek alt süreç)."""
    anahtar = (cfg, modul)
    if anahtar not in _onbellek:
        bilgi = derle(cfg)
        if sys.version_info[:2] != (3, 12):
            yerel_atla('eklenti cp312; pytest yorumlayıcısı '
                       f'{sys.version_info[0]}.{sys.version_info[1]}')
        ortam = calistir_ortami(bilgi, ek_yol=(KOK,))
        for d in ('OMP', 'VECLIB_MAXIMUM', 'OPENBLAS', 'MKL', 'NUMBA'):
            ortam.setdefault(d + ('_THREADS' if d == 'VECLIB_MAXIMUM'
                                  else '_NUM_THREADS'), '2')
        s = subprocess.run(
            [sys.executable, '-c',
             'from tests.cfd_native.test_viskoz_ortak import cocuk; '
             f'cocuk({modul!r})'],
            capture_output=True, env=ortam, cwd=str(KOK),
            timeout=4 * CALISMA_ZAMAN_ASIMI, **METIN)
        sonuc = {}
        for satir in s.stdout.splitlines():
            if satir.startswith(_IM):
                d = json.loads(satir[len(_IM):])
                sonuc[d['ad']] = d
        _onbellek[anahtar] = (sonuc, s)
    sonuc, s = _onbellek[anahtar]
    assert ad in sonuc, (
        f'{cfg}: {ad} sonuç basmadı; alt süreç çıkış {s.returncode}, '
        f'tamamlananlar {sorted(sonuc)}\n{s.stderr[-3000:]}')
    assert 'hata' not in sonuc[ad], f'{cfg}: {ad}\n{sonuc[ad].get("hata")}'
    return sonuc[ad]['sonuc']


# ---------------------------------------------------------------------------
# Izgaralar ve durumlar (yalnız alt süreçte çağrılır)
# ---------------------------------------------------------------------------

GAMMA = 1.4
RGAZ = 287.0
CP = GAMMA * RGAZ / (GAMMA - 1.0)


def izgaralar():
    """Ad → AxisymGrid. Kontur ailesi: dik, eğik, lüle, gerçek motor, duvara
    kümelenmiş (viskoz) ve duvar-normal yakalı."""
    import numpy as np
    from hrma.cfd.grid_axisym import (WallCollar, build_grid_from_wall,
                                      build_nozzle_grid)
    from hrma.engines.nozzle_design import sample_nozzle_inner_contour
    from tests.cfd.conftest import (LULE_L_CONV, LULE_L_DIV,
                                    lule_duvar_yaricapi)
    z = np.linspace(0.0, 0.05, 13)
    zl = np.linspace(0.0, LULE_L_CONV + LULE_L_DIV, 41)
    nokta, _ = sample_nozzle_inner_contour({})
    return {
        'boru': build_grid_from_wall(z, np.full(13, 0.005), 8),
        'koni': build_grid_from_wall(z, 0.005 * (1.0 + 12.0 * z), 8),
        'lule': build_grid_from_wall(zl, lule_duvar_yaricapi(zl), 12),
        'motor': build_nozzle_grid(nokta, ni=30, nj=40),
        'kumeli': build_grid_from_wall(zl, lule_duvar_yaricapi(zl), 24,
                                       first_cell_m=2.0e-5),
        'yakali': build_grid_from_wall(
            zl, lule_duvar_yaricapi(zl), 24, first_cell_m=2.0e-5,
            wall_collar=WallCollar(layers=6, blend_layers=8)),
    }


def islemci(grid):
    """AxisymGrid → ViscousOperator (dizi dönüşümü yok, alanların kendisi)."""
    import hrma_cfd_native as nat
    return nat.ViscousOperator(
        *(_c(getattr(grid, a)) for a in ('Z', 'R', 'volume', 'area_planar',
                                         'face_i', 'face_j', 'z_centers',
                                         'r_centers')))


def _c(a):
    import numpy as np
    return np.ascontiguousarray(a, dtype=np.float64)


def soa(U):
    """(..., nvar) → (nvar, ...) C-bitişik kopya."""
    import numpy as np
    return np.ascontiguousarray(np.moveaxis(np.asarray(U, dtype=float), -1, 0))


def aos(U):
    import numpy as np
    return np.moveaxis(np.asarray(U), 0, -1)


def tasinim(ussu=0.6, mu_ref=8.0e-5, T_ref=3000.0, prandtl=0.72):
    """(Python GasTransport, yerel GasTransport): aynı sayılar."""
    import hrma_cfd_native as nat
    from hrma.cfd.gas_transport import PRANDTL_TURBULENT, GasTransport
    alan = dict(gamma=GAMMA, T_ref=T_ref, mu_ref=mu_ref, cp=CP,
                prandtl=prandtl, prandtl_turbulent=PRANDTL_TURBULENT,
                viscosity_exponent=ussu)
    return (GasTransport(sources={'viscosity': 'verification_case'}, **alan),
            nat.GasTransport(**alan))


#: puruzsuz_durum'un duvar sıcaklığı [K]; izotermal çağrılar buna yakın T_w verir.
T_DUVAR = 1000.0


def duvar_sicakligi(grid):
    """(ni,) T_w: istasyona göre değişir ama gaz sıcaklığına süreklidir."""
    import numpy as np
    return T_DUVAR * (1.0 + 2.0e-3 * np.linspace(-1.0, 1.0, grid.ni))


def puruzsuz_durum(grid, tohum=0, gurultu=0.01):
    """Sınır tabakalı lüle benzeri durum + tohumlu gürültü, (ni, nj, 4).

    T duvarda T_DUVAR'a sürekli iner. (İlk yazımda gaz duvarda ~1950 K, T_w
    900 K idi: kümelenmiş ızgarada yarım hücrede 1000 K sıçrama yüz
    kurulumunu negatife düşürüyor ve kâhin de NaN döndürüyordu — girdi
    geçersizdi, ölçüt değişmedi.)"""
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    r = np.random.default_rng([20261222, tohum])
    z = (grid.z_centers - grid.Z.min()) / (grid.Z.max() - grid.Z.min())
    rw = 0.5 * (grid.R[:-1, -1] + grid.R[1:, -1])
    eta = np.minimum(grid.r_centers / rw[:, None], 1.0)
    g = lambda: 1.0 + gurultu * r.uniform(-1.0, 1.0, z.shape)
    uz = 400.0 * (1.0 + z) * (1.0 - eta ** 4) * g()
    ur = 60.0 * eta * (1.0 - eta ** 2) * np.cos(3.0 * z) * g()
    T = T_DUVAR + (2000.0 - 900.0 * z) * (1.0 - eta ** 4) * g()
    p = 3.0e6 * np.exp(-2.0 * z) * g()
    return prim_to_cons_axisym(p / (RGAZ * T), uz, ur, p, GAMMA)


def sinir_yuzleri(U):
    """Giriş/çıkış yüzü primitifleri (nj, 4): komşu hücrenin %1 değişmişi."""
    import numpy as np
    from hrma.cfd.euler_core import cons_to_prim_axisym
    w = cons_to_prim_axisym(U, GAMMA)
    carpan = np.array([1.01, 0.99, 1.02, 1.01])
    return w[0] * carpan, w[-1] / carpan


def bagil(a, b):
    """maks|a − b| / maks|b| (b tam sıfırsa mutlak fark)."""
    import numpy as np
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    assert a.shape == b.shape, (a.shape, b.shape)
    assert np.all(np.isfinite(a)) and np.all(np.isfinite(b))
    olcek = float(np.max(np.abs(b)))
    fark = float(np.max(np.abs(a - b)))
    return fark / olcek if olcek > 0.0 else fark


def mertebeler(hata, oran=2.0):
    import math
    return [math.log(a / b, oran) for a, b in zip(hata[:-1], hata[1:])]


# ---------------------------------------------------------------------------
# Ölçümler: sabitler ve girdi reddi
# ---------------------------------------------------------------------------

def olc_sabit_esitligi():
    """Python ile C++ aynı sayıyı taşımalı (CLAUDE.md §11: iki dil, tek değer)."""
    import hrma_cfd_native as nat
    from hrma.cfd import gas_transport, gradients, sa_neg, viscous, viscous_tensor
    from hrma.flow import boundary_layer as bl
    v = nat.viscous_constants()
    s = nat.sa_constants()
    cift = {
        'stokes_bulk': (v['stokes_bulk'], viscous_tensor.STOKES_BULK_COEFF),
        'prandtl_turbulent': (v['prandtl_turbulent'],
                              gas_transport.PRANDTL_TURBULENT),
        'gas_consistency_tol': (v['gas_consistency_tol'],
                                viscous.GAS_CONSISTENCY_TOL),
        'skew_tol': (v['skew_tol'], gradients.DEFAULT_SKEW_TOL),
        'max_skew_sweeps': (v['max_skew_sweeps'], gradients.MAX_SKEW_ITERS),
        'neumann_max_passes': (v['neumann_max_passes'],
                               viscous._NEUMANN_MAX_PASSES),
        'recovery_laminar': (v['recovery_exponent_laminar'],
                             bl.RECOVERY_EXPONENT_LAMINAR),
        'recovery_turbulent': (v['recovery_exponent_turbulent'],
                               bl.RECOVERY_EXPONENT_TURBULENT),
    }
    p = sa_neg.sa_constants()
    for ad in ('c_b1', 'sigma', 'c_b2', 'kappa', 'c_w2', 'c_w3', 'c_v1',
               'c_v2', 'c_v3', 'c_t3', 'c_n1', 'r_lim'):
        cift['sa_' + ad] = (s[ad], p[ad])
    return {'cift': cift, 'c_w1': (s['c_w1'], p['c_w1']),
            'bant': (s['freestream_chi_band'], p['freestream_chi_band'])}


def _tur(f):
    try:
        f()
    except Exception as e:
        return type(e).__name__
    return None


def olc_girdi_reddi():
    """Bozuk girdi adlı istisna verir; sessiz dönüşüm/kırpma yok."""
    import numpy as np
    import hrma_cfd_native as nat
    g = izgaralar()['boru']
    op = islemci(g)
    py_tr, tr = tasinim()
    U = soa(puruzsuz_durum(g))
    Tw = np.full(g.ni, 900.0)
    alan = [_c(getattr(g, a)) for a in ('Z', 'R', 'volume', 'area_planar',
                                        'face_i', 'face_j', 'z_centers',
                                        'r_centers')]

    def izgara(k, yeni):
        d = list(alan)
        d[k] = _c(yeni)
        return lambda: nat.ViscousOperator(*d)

    def kalinti(**kw):
        ek = dict(R=RGAZ, wall_thermal='isothermal', T_wall=Tw)
        ek.update(kw)
        u = ek.pop('U', U)
        t = ek.pop('tr', tr)
        return lambda: op.residual(u, t, **ek)

    nan_phi = np.ones((g.ni, g.nj))
    nan_phi[2, 3] = np.nan
    eksen_disi = g.R + 1.0e-3
    neg_mu = np.full((g.ni, g.nj), 1.0e-5)
    neg_mu[0, 0] = -1.0e-9
    bozuk_giris = np.ones((4, g.nj))
    bozuk_giris[3, 0] = -1.0
    vakalar = {
        'dogru_izgara': izgara(0, g.Z),
        'duzlemsel_yuzey_vektoru': izgara(4, g.face_i_planar),
        'eksene_degmeyen_blok': izgara(1, eksen_disi),
        'negatif_hacim': izgara(2, -g.volume),
        'yanlis_boyut': izgara(3, g.area_planar[:-1]),
        'nan_gradyan_alani': lambda: op.gradient(nan_phi),
        'float32': lambda: op.gradient(np.ones((g.ni, g.nj), np.float32)),
        'fortran_sirasi': lambda: op.gradient(np.asfortranarray(
            np.random.default_rng(1).random((g.ni, g.nj)))),
        'negatif_supurme': lambda: op.gradient(np.ones((g.ni, g.nj)),
                                               skew_iters=-2),
        'dogru_kalinti': kalinti(),
        'U_AoS': kalinti(U=_c(aos(U))),
        'T_wall_yok': kalinti(T_wall=None),
        'adyabatik_T_wall': kalinti(wall_thermal='adiabatic'),
        'bilinmeyen_kip': kalinti(wall_thermal='isotermal'),
        'sifir_T_wall': kalinti(T_wall=np.zeros(g.ni)),
        'negatif_mu_t': kalinti(mu_t=neg_mu),
        'baska_R': kalinti(R=300.0),
        'negatif_basincli_giris': kalinti(inlet_face_primitives=bozuk_giris),
        'gamma_1': lambda: nat.GasTransport(
            gamma=1.0, T_ref=300.0, mu_ref=1e-5, cp=1000.0, prandtl=0.7,
            prandtl_turbulent=0.9, viscosity_exponent=0.6),
    }
    return {ad: _tur(f) for ad, f in vakalar.items()}


def olc_fiziksel_olmayan_durum():
    """ρ ≤ 0, p ≤ 0, NaN → ViscousNonphysicalStateError; sonra sağlam çağrı
    aynı operatörle yine doğru çalışır (yarım kalan ön bellek iz bırakmaz)."""
    import numpy as np
    import hrma_cfd_native as nat
    g = izgaralar()['lule']
    op, sa = islemci(g), None
    sa = nat.SaNegOperator(op)
    _, tr = tasinim()
    saglam = soa(puruzsuz_durum(g))
    Tw = np.full(g.ni, 900.0)
    ek = dict(R=RGAZ, wall_thermal='isothermal', T_wall=Tw)
    once = op.residual(saglam, tr, **ek)[0]
    d = op.wall_distance(_c(g.Z), _c(g.R))
    nt = np.full((g.ni, g.nj), 1.0e-4)
    om = np.full((g.ni, g.nj), 10.0)
    cikti = {}
    for ad, k, deger in (('rho_negatif', 0, -1.0), ('rho_sifir', 0, 0.0),
                         ('p_negatif', 3, -1.0e5), ('nan', 1, np.nan),
                         ('inf', 2, np.inf)):
        U = saglam.copy()
        U[k, 3, 2] = deger
        try:
            op.residual(U, tr, **ek)
            ileti = ''
        except nat.ViscousNonphysicalStateError as e:
            ileti = str(e)
        cikti[ad] = {
            'ileti': ileti,
            'dt': _tur(lambda: op.local_dt_limit(U, tr, R=RGAZ)),
            'sa': _tur(lambda: sa.residual(U, tr, R=RGAZ, nu_tilde=nt,
                                           omega=om, wall_distance=d))}
    sonra = op.residual(saglam, tr, **ek)[0]
    return {'vakalar': cikti, 'iz_yok': bool(np.array_equal(once, sonra)),
            'taban': [c.__name__ for c in
                      nat.ViscousNonphysicalStateError.__mro__]}


# ---------------------------------------------------------------------------
# Düğümler
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('cfg', YAPILAR)
def test_sabitler_python_ile_ayni(cfg):
    s = olcum(cfg, __name__, 'olc_sabit_esitligi')
    farkli = {k: v for k, v in s['cift'].items() if v[0] != v[1]}
    assert not farkli, farkli
    # Türetilmiş sabit: işlem sırası farkı en çok birkaç ulp.
    assert abs(s['c_w1'][0] - s['c_w1'][1]) <= 4e-16 * s['c_w1'][1]
    assert s['bant'][0] == s['bant'][1]


@pytest.mark.parametrize('cfg', YAPILAR + ('fast',))
def test_bozuk_girdi_adiyla_reddedilir(cfg):
    s = olcum(cfg, __name__, 'olc_girdi_reddi')
    assert s.pop('dogru_izgara') is None
    assert s.pop('dogru_kalinti') is None
    for ad in ('float32', 'fortran_sirasi'):
        assert s.pop(ad) == 'TypeError', ad       # sessiz kopya yok
    assert set(s.values()) == {'ValueError'}, s


@pytest.mark.parametrize('cfg', YAPILAR + ('fast',))
def test_fiziksel_olmayan_durum_adli_istisna(cfg):
    s = olcum(cfg, __name__, 'olc_fiziksel_olmayan_durum')
    assert 'ArithmeticError' in s['taban'] and 'ValueError' not in s['taban']
    for ad, v in s['vakalar'].items():
        assert 'i=3, j=2' in v['ileti'], (ad, v)       # yer söylenir
        assert v['dt'] == v['sa'] == 'ViscousNonphysicalStateError', (ad, v)
    assert s['iz_yok']

# -*- coding: utf-8 -*-
"""Çok çekirdek (N-8): sonuç iş parçacığı sayısından bağımsızdır.

ÖLÇÜTLER (docs/scofield/raw/OH/V310/cfd-paralel/KABUL.md; koşmadan önce yazıldı):
  * 1, 2, 4, 8 iş parçacığı ve iki ayrı süreç: bütün alanlar bit-aynı;
  * hata iletisi, eş zamanlı iki çözücü, ``fork`` sonrası çözüm, iptal;
  * paralel döngü yalnız ``par.hpp``'de; ``reduction`` hiç yok.

Her vaka bir sözlük döndürür (ad → dizi ya da sayı). Karşılaştırma özetle
yapılır; tutmayan alanın adı iletide görünür. Eklenti alt süreçte yüklenir
(``test_ortuk_ortak.olcum``): ref ve debug; fast ayrı sınanır.
"""

from __future__ import annotations

import re

import pytest

from tests.cfd_native.test_ortuk_ortak import YAPILAR, hata_adi, olcum

IPLIK = (1, 2, 4, 8)


# --- vakalar --------------------------------------------------------------------

def _lule(ni, nj):
    from hrma.cfd_native import vakalar as v
    g = v._grid_2d(ni, nj)
    return g, v.GAS, v._start_2d(g)


def _alanlar(on_ek, U):
    return {f'{on_ek}[{b}]': u for b, u in enumerate(U)}


def vaka_euler_2b(m, kucuk=False):
    """Kalıntı, Δt ve ilerletme: iç şoklu lüle; iki sınır mertebesi, HLL bandı."""
    g, k, U = _lule(*((96, 24) if kucuk else (240, 48)))
    s = {}
    for ad, ek in (('birinci', dict(shock_band_flux='hll')),
                   ('ikinci', dict(boundary_order=2, limiter='mc'))):
        c = m.EulerAxisym(g.face_i, g.face_j, g.volume, g.area_planar, **k,
                          Pb=0.55 * k['P0'], **ek)
        d = c.advance(U, 12 if kucuk else 40, cfl_start=0.2, cfl_max=0.5, ramp_steps=20)
        s[ad + '.U'] = d['U']
        s[ad + '.norm'] = d['residual_norm']
        r = c.residual(d['U'])
        s[ad + '.kalinti'], s[ad + '.butce'] = r[0], repr(r[1])
        s[ad + '.dt'] = c.local_dt(d['U'], 0.5)
    return s


def vaka_ortuk_2b(m, kucuk=False):
    """Newton–Krylov (Euler ve laminer) ve ayrık SA, SST çevrimi: birkaç adım."""
    from tests.cfd_native.test_surucu_tekblok import _tasinim, _viskoz_ayar
    import numpy as np
    g, k, U = _lule(*((36, 12) if kucuk else (120, 32)))
    tr = _tasinim(k)
    u = float(np.mean(U[0, :, 1] / U[0, :, 0]))
    kin = 1.5 * (0.05 * u) ** 2
    win = float(np.mean(U[0, :, 0])) * kin / (10.0 * tr.mu_ref)
    s = {}
    sst = _viskoz_ayar(tr, 'sst', sst_k_inf=kin, sst_omega_inf=win)
    for ad, v, en, parca in (('euler', None, 30, 1), ('euler_parca8', None, 30, 8),
                             ('laminer', _viskoz_ayar(tr), 12, 8),
                             ('sa', _viskoz_ayar(tr, 'sa_neg'), None, 1), ('sst', sst, None, 1),
                             ('sst_parca8', sst, None, 8)):
        c = m.solver.AxisymSolver(g, **k, viscous=v)
        ek = dict(precond_parts=parca)
        sec = dict(options=dict(ek, max_steps=6 if kucuk else en)) if en else dict(
            options=ek, coupled=dict(max_cycles=1 if kucuk else 3, sa_cfl=5.0))
        d = c.solve(U, **sec)
        s[ad + '.neden'] = f"{d['reason']} {d['residual_calls']} {d['residual']!r}"
        for alan in ('U', 'nu_tilde', 'mu_t', 'k', 'omega', 'wall_shear_Pa', 'wall_heat_flux_W_m2'):
            if d.get(alan) is not None:
                s[f'{ad}.{alan}'] = d[alan]
        s[ad + '.kalinti'] = c.residual(d['U'], **({'nu_tilde': d['nu_tilde']} if ad == 'sa'
                                                   else {}))[0]
    return s


def vaka_cok_blok(m, kucuk=False):
    """Zaman doğru jet (Euler) ve viskoz jet (SA, SST)."""
    from tests.cfd_native.test_jet_viskoz import _boru_alani, _cozucu, _tabaka
    from tests.cfd_native.test_sst_tasinim import _jet
    from tests.cfd_native.test_surucu_cokblok import _araclar
    import numpy as np
    s = {}
    sp, _ = _araclar()
    ayar = dict(t_end=1.0, cfl=0.7, cfl_start=0.3, ramp_steps=400, first_order_steps=5)
    _, js, _ = sp.make_solver('K1', 8 if kucuk else 24)
    r = js.advance(max_steps=10 if kucuk else 25, average_from=0.0, **ayar)
    s.update(_alanlar('euler', js.state()), **_alanlar('ortalama', js.mean_sum()))
    s['euler.zaman'] = repr(r['time'])
    q = js.residual()
    s.update(_alanlar('oran', q['rate']))
    s['aki'] = repr([q['flux_defect'], q['mass_exit']])
    t = _tabaka()
    dom = _boru_alani(t, nj=16 if kucuk else 64, eksen_boyu=2.0)
    for ad in ('sa', 'sst'):
        if ad == 'sa':
            j, rho = _cozucu(t, dom, 150.0, 5e-3, compressibility_c5=3.5)
        else:
            j, rho = _jet(t, dom, 150.0, 5e-3, 5.0, 500.0, k_inlet=50.0)
        U = [t.prim_block(dom, b, rho, 500.0 if b < 2 else 150.0, t.P) for b in range(3)]
        j.set_state(U, nu_tilde=[np.full(x.shape[:2], 2e-2) for x in U]) if ad == 'sa' \
            else j.set_state(U)
        r = j.advance(t_end=1.0, max_steps=10 if kucuk else 25, cfl=0.6)
        s.update(_alanlar(ad, j.state()))
        s[ad + '.zaman'] = repr(r['time'])
        for alan, x in sorted(j.viscous_rate().items()):
            if isinstance(x, (list, tuple)):
                s.update(_alanlar(f'{ad}.{alan}', x))
    return s


def vaka_euler_3b(m, kucuk=False):
    """Dönel dilim ve O-H lüle: kalıntı, Δt, ilerletme, dondurmalı Newton."""
    from hrma.cfd_native import vakalar as v
    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_n3_cozucu import _lule_alani
    import math
    ni, nj, nk = (18, 8, 8) if kucuk else (60, 24, 24)
    aci = math.radians(2.5) * nk
    g = v._grid_2d(ni, nj)
    U = [v._start_3d(g, nk, aci)]
    s = {}
    c = m.e3.Euler3D(v._wedge(ni, nj, nk, aci), gamma=v.GAS['gamma'], R=v.GAS['R'],
                     shock_band_flux='hll')
    d = c.advance(U, 4 if kucuk else 10, cfl=0.4)
    r = c.residual(d['U'])
    s.update(_alanlar('dilim', d['U']), **_alanlar('dilim.kalinti', r[0]),
             **_alanlar('dilim.dt', c.local_dt(d['U'], 0.5)))
    s['dilim.yama'] = repr(c.patch_fluxes())
    d = c.solve_steady(U, options=dict(max_steps=6 if kucuk else 14, tol_residual=1e-12,
                                       freeze_limiter_below=1.0))
    s.update(_alanlar('newton', d['U']))
    s['newton.neden'] = f"{d['reason']} {d['residual_calls']} {d['residual']!r}"
    a = o.lule_oh(*((12, 4, 4) if kucuk else (36, 8, 10)))
    for ad, ek in (('oh', dict(boundary_order=2, limiter='van_albada',
                               shock_sensor='continuous', shock_band_flux='hll')),
                   ('oh_mm', dict(boundary_order=2))):
        c = m.e3.Euler3D(a, gamma=o.SIVI_GAZ['gamma'], R=o.SIVI_GAZ['R'], **ek)
        d = c.solve_steady(_lule_alani(a, False), options=dict(max_steps=5, tol_residual=1e-12))
        s.update(_alanlar(ad, d['U']))
        s.update(_alanlar(ad + '.kalinti', c.residual(d['U'])[0]))
    return s


def vaka_viskoz_3b(m, kucuk=False):
    """O-H lülede laminer ve SA: Newton adımları, duvar akıları."""
    from tests.cfd_native import test_e3_ortak as o
    from tests.cfd_native.test_n3_cozucu import LULE_VISKOZ, _duvarli_lule, _lule_alani
    s = {}
    a = _duvarli_lule(*((12, 4, 4) if kucuk else (30, 8, 12)))
    for ad, turb in (('laminer', False), ('sa', True)):
        c = m.ns3.NavierStokes3D(a, gamma=o.SIVI_GAZ['gamma'], R=o.SIVI_GAZ['R'],
                                 viscous=dict(LULE_VISKOZ, turbulent=turb))
        d = c.solve_steady(_lule_alani(a, turb), options=dict(max_steps=4 if kucuk else 8,
                                                              tol_residual=1e-12))
        s.update(_alanlar(ad, d['U']), **_alanlar(ad + '.kalinti', c.residual(d['U'])[0]))
        s[ad + '.neden'] = f"{d['reason']} {d['residual_calls']} {d['residual']!r}"
        s[ad + '.yama'] = repr(c.patch_fluxes())
        for q, p in enumerate(a['patches']):
            if p['name'] == 'duvar':
                for alan, x in sorted(c.wall(q).items()):
                    s[f'{ad}.duvar{q}.{alan}'] = x
    return s


def vaka_zaman_3b(m, kucuk=False):
    """BDF2 + ikili zaman: Euler ve SA dilimi, üç adım."""
    from tests.cfd_native import test_bdf2 as z
    from tests.cfd_native.test_c3_onarim import _alan
    s = {}
    n = (8, 6, 6) if kucuk else (28, 20, 16)
    for ad in ('euler', 'sa'):
        a = z.periyodik_dilim(n)
        if ad == 'sa':
            for p in a['patches']:
                if p['face'] == 'j+':
                    p.update(kind='noslip_isothermal', params=dict(T_wall=500.0))
        ek = dict(viscous=z.SA) if ad == 'sa' else {}
        c = z.surucu(a, **ek)
        U = z._sa_alani(a) if ek else _alan(a, z.HAVA)
        dt = 2.0 * min(float(x.min()) for x in c.local_dt(U, 1.0))
        c.start(U)
        for f in (1.0, 1.2, 0.8)[:2 if kucuk else 3]:
            c.step(dt * f, {})
        s.update(_alanlar(ad, c.state()['U']))
    return s


def vaka_tepkime(m, kucuk=False):
    """21 tür, 34 tepkime: bölmeli ilerletme ve kararlı (satır/blok) çözücü."""
    from hrma.chemistry import native_mechanism
    from tests.cfd_native import test_rx_ortak as r
    import numpy as np
    kim = m.chem.Chemistry(native_mechanism('n2o_c2h4_skeletal21'))
    adlar = [kim.species_name(q) for q in range(kim.num_species)]
    ni, nj = (16, 6) if kucuk else (48, 16)
    ag = r.eksenel_ag(np.linspace(0.0, 0.04, ni + 1), np.linspace(0.0, 0.01, nj + 1))
    Yf, Yo = np.zeros(len(adlar)), np.zeros(len(adlar))
    Yf[adlar.index('C2H4')] = 1.0
    Yo[adlar.index('N2O')] = 1.0
    x = ag.zc / 0.04
    f = 0.06 * (1.0 + 0.8 * np.sin(2 * np.pi * x) * np.cos(4 * np.pi * ag.rc / 0.01))
    Y = f[..., None] * Yf + (1.0 - f[..., None]) * Yo
    s = {}
    for ad, ek in (('euler', dict(flux_form='conservative')),
                   ('viskoz', dict(flux_form='ausm_up', u_ref=20.0, limiter='van_albada',
                                   viscous=True))):
        c = m.RxSolver(*ag.metrikler, chemistry=kim, **r.PERIYODIK, **ek)
        U, RY = r.durum(c, ag, 1e6, 1500.0 + 300.0 * x, 20.0, 0.0, Y)
        d = c.advance(U, RY, 3 if kucuk else 6, cfl=0.4)
        s[ad + '.U'], s[ad + '.rhoY'] = d['U'], d['rhoY']
        s[ad + '.ic_adim'] = repr(d['chemistry_steps'])
    d = c.steady(U, RY, 3 if kucuk else 6, cfl=0.3, cfl_start=0.02, ramp_steps=100,
                 precondition=False, jacobian_interval=1)
    s['kararli.U'], s['kararli.rhoY'] = d['U'], d['rhoY']
    return s


VAKALAR = dict(euler_2b=vaka_euler_2b, ortuk_2b=vaka_ortuk_2b, cok_blok=vaka_cok_blok,
               euler_3b=vaka_euler_3b, viskoz_3b=vaka_viskoz_3b, zaman_3b=vaka_zaman_3b,
               tepkime=vaka_tepkime)


# --- alt süreçte koşan ölçümler -----------------------------------------------------

def ozet(x):
    import hashlib

    import numpy as np
    if isinstance(x, str):
        return x
    a = np.ascontiguousarray(np.asarray(x))
    return hashlib.sha256(repr((a.shape, a.dtype.str)).encode() + a.tobytes()).hexdigest()


def _iplikler(m):
    return IPLIK if hasattr(m, 'set_cfd_threads') else (None,)


def olc_bit(ad, kucuk):
    """Her iş parçacığı sayısında vakanın özetleri."""
    import hrma_cfd_native as m
    s = {}
    for n in _iplikler(m):
        if n is not None:
            m.set_cfd_threads(n)
        s[str(n)] = {a: ozet(x) for a, x in VAKALAR[ad](m, kucuk).items()}
    return s


def _bit_olcumu(ad):
    def olc():
        import hrma_cfd_native as m
        return olc_bit(ad, m.build_info()['build'] == 'debug')
    return olc


for _ad in VAKALAR:                   # iki ad: ``olcum`` önbelleği ikinci süreci atlamasın
    globals()['olc_bit_' + _ad] = _bit_olcumu(_ad)
    globals()['olc_bit2_' + _ad] = _bit_olcumu(_ad)


def olc_havuz():
    import hrma_cfd_native as m
    import numpy as np
    s = {}
    for n in (1, 2, 3, 8, 32):
        m.set_cfd_threads(n)
        r = m.par_selftest(100003, 64, 50)
        s[str(n)] = [r['each_item_once'], 1 <= r['threads_used'] <= n]
        s[f'hata{n}'] = hata_adi(m.par_selftest_error, 6400, 1234)
    s['aralik'] = [hata_adi(m.set_cfd_threads, 0)[0], hata_adi(m.set_cfd_threads, 33)[0]]
    s['nan'] = ('atlandı (debug tuzağı süreci öldürür; fast en iyi çaba)'
                if m.build_info()['build'] != 'ref' else hata_adi(m.par_selftest_nan, 6400)[0])
    g, k, U = _lule(96, 24)
    c = m.EulerAxisym(g.face_i, g.face_j, g.volume, g.area_planar, **k)
    kotu = np.array(U)
    for i in (90, 41, 17):
        kotu[i, 5, 3] = -1.0
    s['ileti'] = []
    for n in IPLIK:
        m.set_cfd_threads(n)
        s['ileti'].append(hata_adi(c.residual, kotu))
    return s


def olc_es_zamanli():
    """İki Python iş parçacığında iki çözücü; sonra (POSIX) fork edilmiş çocukta."""
    import os
    import threading

    import hrma_cfd_native as m
    g, k, U = _lule(96, 24)

    def coz():
        c = m.EulerAxisym(g.face_i, g.face_j, g.volume, g.area_planar, **k)
        return ozet(c.advance(U, 60, cfl_start=0.2, cfl_max=0.5)['U'])
    m.set_cfd_threads(1)
    seri = coz()
    m.set_cfd_threads(4)
    son = [None] * 4

    def is_(q):
        son[q] = coz()
    t = [threading.Thread(target=is_, args=(q,)) for q in range(4)]
    [x.start() for x in t]
    [x.join() for x in t]
    s = dict(es_zamanli=[x == seri for x in son])
    if hasattr(os, 'fork') and m.build_info()['build'] != 'debug':
        oku, yaz = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.write(yaz, coz().encode())
            os._exit(0)
        os.close(yaz)
        with os.fdopen(oku) as f:
            s['fork'] = f.read() == seri
        os.waitpid(pid, 0)
    return s


def olc_diklik():
    """Kötü koşullu dizgede GMRES'in kendi kalıntı tahmini ⟷ gerçek kalıntı.

    Arnoldi tabanı dikliğini yitirirse Givens tahmini gerçek kalıntıdan kopar.
    """
    import hrma_cfd_native as m
    import numpy as np
    n = 40000
    a = np.logspace(0.0, -6.0, n)
    b = np.random.default_rng(7).normal(size=n) * np.sqrt(a)
    s = {}
    for k in IPLIK:
        m.set_cfd_threads(k)
        x, d = m.implicit.gmres(lambda x: a * x, b, rtol=1e-11, max_iterations=120)
        gercek = float(np.linalg.norm(b - a * x) / np.linalg.norm(b))
        s[str(k)] = [ozet(x), d['relative_residual'], gercek, d['iterations']]
    return s


def olc_parca():
    """Parçalı önkoşul kökü değiştirmez: parça 1 ⟷ 8 (Euler ve SST), sonuna kadar."""
    from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka
    from tests.cfd_native.test_sst_tasinim import _surucu
    import hrma_cfd_native as m
    import numpy as np
    m.set_cfd_threads(4)
    s = {}
    g, k = sivi_vaka(120, 24)
    g2, k2, _, U2, visk = _surucu()
    for ad, c, U, ek in (('euler', m.solver.AxisymSolver(g, **k),
                          np.ascontiguousarray(baslangic(g, k)), {}),
                         ('sst', m.solver.AxisymSolver(g2, **k2, viscous=visk), U2,
                          dict(coupled=dict(sa_cfl=5.0, max_cycles=400)))):
        d = [c.solve(U, options=dict(precond_parts=p, max_residual_calls=100000), **ek)
             for p in (1, 8)]
        a, b = d[0]['U'], d[1]['U']
        s[ad] = dict(neden=[x['reason'] for x in d], cagri=[x['residual_calls'] for x in d],
                     fark=float(max(np.abs(a[..., q] - b[..., q]).max() / np.abs(a[..., q]).max()
                                    for q in range(4))))
    return s


def olc_iptal():
    """İptal isteğinden dönüşe geçen süre ⟷ bir kalıntı süresi (4 iş parçacığı)."""
    import time

    import hrma_cfd_native as m
    from hrma.cfd_native import vakalar as v
    import math
    m.set_cfd_threads(4)
    ni, nj, nk = 60, 24, 24
    aci = math.radians(2.5) * nk
    g = v._grid_2d(ni, nj)
    U = [v._start_3d(g, nk, aci)]
    c = m.e3.Euler3D(v._wedge(ni, nj, nk, aci), gamma=v.GAS['gamma'], R=v.GAS['R'])
    t = time.perf_counter()
    for _ in range(3):
        c.residual(U)
    bir = (time.perf_counter() - t) / 3
    an = [0.0, 0]

    def geri(p):
        an[1] += 1
        if an[1] == 5:
            an[0] = time.perf_counter()
            return False
        return True
    d = c.solve_steady(U, options=dict(max_steps=500), progress=geri, progress_interval_s=0.0)
    return dict(neden=d['reason'], bekleme_s=time.perf_counter() - an[0], kalinti_s=bir)


# --- testler ------------------------------------------------------------------------

@pytest.mark.parametrize('cfg', YAPILAR + ('fast',))
@pytest.mark.parametrize('ad', sorted(VAKALAR))
def test_is_parcacigi_sayisi_sonucu_degistirmez(cfg, ad):
    a = olcum(cfg, 'test_paralel', 'olc_bit_' + ad)
    b = olcum(cfg, 'test_paralel', 'olc_bit2_' + ad) if cfg != 'debug' else a
    assert set(a) == {str(n) for n in IPLIK} and a['1']
    for ad_, s in (('ilk süreç', a), ('ikinci süreç', b)):
        for n in IPLIK:
            fark = [k for k in a['1'] if s[str(n)].get(k) != a['1'][k]]
            assert not fark, f'{ad_}, {n} iş parçacığı: {fark}'


@pytest.mark.parametrize('cfg', YAPILAR)
def test_havuz_sahiplik_ve_hata(cfg):
    s = olcum(cfg, 'test_paralel', 'olc_havuz')
    print(f'BİLGİ {s}')
    for n in (1, 2, 3, 8, 32):
        assert s[str(n)] == [True, True], n
        assert s[f'hata{n}'] == s['hata1'] and 'oge 1234' in s['hata1'][1]
    assert s['aralik'] == ['ValueError', 'ValueError']
    if cfg == 'ref':
        assert s['nan'] == 'FloatingPointError'       # işçinin bayrağı çağırana taşınır
    assert all(x == s['ileti'][0] for x in s['ileti']) and 'i=17' in s['ileti'][0][1]


@pytest.mark.parametrize('cfg', YAPILAR)
def test_es_zamanli_cozuculer_ve_fork(cfg):
    s = olcum(cfg, 'test_paralel', 'olc_es_zamanli')
    assert s['es_zamanli'] == [True] * 4
    assert s.get('fork', True)


def test_iptal_aninda_calisir():
    s = olcum('ref', 'test_paralel', 'olc_iptal')
    print(f'BİLGİ {s}')
    assert s['neden'] == 'cancelled'
    # Kabul P9: en çok iki kalıntı süresi (yüklü makinede pay: +0,25 s).
    assert s['bekleme_s'] <= 2.0 * s['kalinti_s'] + 0.25


def test_krylov_diklik():
    s = olcum('ref', 'test_paralel', 'olc_diklik')
    print(f'BİLGİ {s}')
    assert all(x == s['1'] for x in s.values())
    _, tahmin, gercek, n = s['1']
    assert n > 30 and abs(gercek / tahmin - 1.0) < 1e-3


def test_onkosul_parcasi_koku_degistirmez():
    s = olcum('ref', 'test_paralel', 'olc_parca')
    print(f'BİLGİ {s}')
    for ad, q in s.items():
        assert q['neden'] == ['converged'] * 2 and q['fark'] <= 1e-6, ad
        assert q['cagri'][1] <= 1.5 * q['cagri'][0], ad


def test_paralel_dongu_tek_yerden():
    """``src`` altında iş parçacığı, OpenMP ve ``reduction`` yalnız ``par.hpp``'de."""
    from tests.cfd_native import NATIVE
    yasak = re.compile(r'std::(j?thread|async|execution)\b|#\s*pragma\s+omp|\breduction\s*\(|'
                       r'pthread_create|dispatch_apply')
    bulunan = {}
    for p in sorted((NATIVE / 'src').rglob('*.?pp')):
        satir = [s for s in p.read_text(encoding='utf-8').splitlines()
                 if yasak.search(s.split('//', 1)[0])]
        if satir:
            bulunan[p.name] = satir
    assert set(bulunan) == {'par.hpp'}, bulunan
    assert not any('reduction' in s for s in bulunan['par.hpp'])

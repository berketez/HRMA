# -*- coding: utf-8 -*-
"""v3.1 CFD · SÜRÜCÜ — çok bloklu zaman doğru jet (``solver.JetSolver``).

Kâhin ``native/cfd/tools/mb_oracle.py``: Python Euler çekirdeği + aynı yerel
hayaletler. ÖLÇÜTLER (kod koşmadan önce):
  * şoklu jette kalıntı ⟷ kâhin ≤ 1e-12 (SOZLESME, ref/debug); 40 SSP-RK2 adımı
    sonra alan ≤ 1e-11 (küresel Δt'nin toplam yuvarlaması birikir)
  * arayüz akısı farkı yüz akısının ≤ 1e-13'ü (korunum)
  * lüle bloğunun kalıntısı ⟷ tek blok çözücü ≤ 1e-12 (iki çözücü TEK operatör)
  * sürdürülen koşu kesintisiz koşuyla bit-aynı
  * basınç çıkışında geri akış: hayalet emişi ortamdan alır, hızı hücre hızını
    aşmaz, basıncı [p_i, p_a] dışına çıkmaz; iki dal u_n = 0'da süreklidir;
    sıcak gazın geri döndüğü çıkış yüzünde koşu ıraksamaz
  * PLUM_KABUL K1 (kaba ağ, yarıçapta 8 hücre): Mach diski 2,9 D_e ± %10
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import YAPILAR, hata_adi, olcum

ADIM = 40


def _araclar():
    import sys

    from tests.cfd_native import NATIVE
    sys.path.insert(0, str(NATIVE / 'tools'))
    import surucu_plum_kabul as sp
    return sp, sp.pr


def _fark(A, B):
    import numpy as np
    return max(float(np.max(np.abs(a - b) / np.max(np.abs(b), axis=(0, 1))
                            [None, None, :]))
               for a, b in zip(A, B))


def _kahin_adimlari(s, V, n, birinci):
    for it in range(n):
        s.second_order = it >= birinci
        cfl = min(0.7, 0.3 + 0.4 * it / 400)
        dt = min(float(d.min()) for d in s.local_dt(V, cfl))
        V, _ = s.rk2(V, dt)
    s.second_order = True
    return V


def olc_kahin():
    import numpy as np
    sp, _ = _araclar()
    out = {}
    ayar = dict(t_end=1.0, cfl=0.7, cfl_start=0.3, ramp_steps=400,
                first_order_steps=10)
    for case in ('K1', 'K3'):
        s, js, U = sp.make_solver(case, 8)
        r = js.advance(max_steps=ADIM, **ayar)
        V = _kahin_adimlari(s, [u.copy() for u in U], ADIM, 10)
        X = js.state()
        o = {'adim': r['steps'], 'neden': r['reason'], 'alan': _fark(X, V),
             'ilerledi': _fark(X, U)}
        k, _ = s.residual(X)
        q = js.residual()
        # r-momentumu küçük olabilir: bloğun kendi en büyüğüne göre.
        o['kalinti'] = _fark(q['rate'], k)
        s.second_order = False
        o['kalinti_1'] = _fark(js.residual(second_order=False)['rate'],
                               s.residual(X)[0])
        s.second_order = True
        o['akı'] = max(q['flux_defect']) / abs(q['mass_exit'] * 1e3)
        w = [np.asarray(x) for x in X]
        _, h = s._sensor([sp.ec.cons_to_prim_axisym(x, sp.pr.G) for x in w],
                         _uzat(s, w, sp))
        o['sensor_arayuzde'] = bool(h is not None and any(
            (np.asarray(v) < 1.0).any() for b in h for v in b.values()))
        # Sürdürme: 20 + 20 adım, durum dışarı alınıp yeni nesneye verilir.
        _, a, _ = sp.make_solver(case, 8)
        a.advance(max_steps=ADIM // 2, average_from=0.0, **ayar)
        ra = a.advance(max_steps=0, **ayar)
        _, b, _ = sp.make_solver(case, 8)
        b.set_state(a.state(), time=ra['time'], step=ra['total_steps'],
                    mean_sum=a.mean_sum(), mean_weight=ra['mean_weight'])
        rb = b.advance(max_steps=ADIM // 2, average_from=0.0, **ayar)
        _, c, _ = sp.make_solver(case, 8)
        rc = c.advance(max_steps=ADIM, average_from=0.0, **ayar)
        o['surdurme'] = [
            all(np.array_equal(x, y) for x, y in zip(b.state(), X)),
            all(np.array_equal(x, y) for x, y in zip(b.mean_sum(), c.mean_sum())),
            rb['time'] == rc['time'] == rc['mean_weight']]
        # Ortalama: ilk adımın toplamı Δt·(ρ, u, p, Mach, p/ρ).
        _, e, _ = sp.make_solver(case, 8)
        re = e.advance(max_steps=1, average_from=0.0, **ayar)
        hata = 0.0
        for m, u in zip(e.mean_sum(), e.state()):
            w = sp.ec.cons_to_prim_axisym(u, sp.pr.G)
            rt = w[..., 3] / w[..., 0]
            tam = np.concatenate([w, (np.hypot(w[..., 1], w[..., 2])
                                      / np.sqrt(sp.pr.G * rt))[..., None],
                                  rt[..., None]], axis=-1)
            hata = max(hata, float(np.max(np.abs(m / re['mean_weight'] - tam)
                                          / np.abs(tam).max(axis=(0, 1)).clip(1e-3))))
        o['ortalama'] = hata
        # Bir jet hücresini boz: adlı istisna (blok adı + yer), alan korunur.
        kotu = [x.copy() for x in X]
        kotu[1][3, 2, 3] = -1.0
        b.set_state(kotu)
        o['kotu'] = hata_adi(b.advance, max_steps=1, **ayar)
        o['kotu_ayni'] = all(np.array_equal(x, y)
                             for x, y in zip(b.state(), kotu))
        out[case] = o
    return out


def _uzat(s, U, sp):
    w = [sp.ec.cons_to_prim_axisym(u, sp.pr.G) for u in U]
    s.fill(w)
    return [s._extend(b, x) for b, x in enumerate(w)]


def olc_tek_operator():
    """Lüle bloğunun kalıntısı tek blok çözücününkiyle aynı; HLL bandı; ret."""
    from types import SimpleNamespace

    import hrma_cfd_native as mod
    import numpy as np
    sp, pr = _araclar()
    s, js, _ = sp.make_solver('K1', 8)
    ayar = dict(t_end=1.0, cfl=0.7, cfl_start=0.3, ramp_steps=400,
                first_order_steps=10)
    js.advance(max_steps=200, **ayar)
    X = js.state()
    tek = mod.solver.AxisymSolver(SimpleNamespace(**s.dom.grid(0)), gamma=pr.G,
                                  R=pr.R, P0=pr.CASES['K1']['p0'], T0=pr.T0,
                                  boundary_order=1)
    # Son iki kolon sınır koşulunu (jet ⟷ dışdeğerleme) görür.
    a = js.residual()['rate'][0][:-2]
    b = tek.residual(X[0])[0][:-2]
    out = {'tek': _fark([a], [b])}
    h = mod.solver.JetSolver(s.dom, gamma=pr.G, ambient=s.ambient,
                             inlet=dict(R=pr.R, P0=pr.CASES['K1']['p0'], T0=pr.T0),
                             shock_band_flux='hll', outlet_backflow='far_field')
    h.set_state(X)
    qh, q = h.residual(), js.residual()
    ayri = [int((np.abs(x - y).max(-1) > 0).sum())
            for x, y in zip(qh['rate'], q['rate'])]
    out['hll'] = [sum(ayri), sum(x.shape[0] * x.shape[1] for x in X),
                  max(qh['flux_defect']) / abs(q['mass_exit'] * 1e3)]
    J = mod.solver.JetSolver
    iyi = dict(gamma=pr.G, ambient=s.ambient, inlet=dict(R=pr.R, P0=1e6, T0=300.0))
    bos = J(s.dom, **iyi)
    out['ret'] = {
        'giris': hata_adi(J, s.dom, **dict(iyi, inlet=dict(R=pr.R))),
        'giris_durum': hata_adi(J, s.dom, **dict(iyi, inlet=dict(
            state=(1.0, 1.0, 0.0, -1.0)))),
        'gamma': hata_adi(J, s.dom, **dict(iyi, gamma=1.0)),
        'blok': hata_adi(js.set_state, X[:2]),
        'sekil': hata_adi(js.set_state, [X[0], X[2], X[1]]),
        'geri_akis': hata_adi(J, s.dom, **dict(iyi, outlet_backflow='yok')),
        'es_akis': hata_adi(J, s.dom, **dict(iyi, ambient=mod.multiblock.Ambient(
            pr.PA, pr.TA, pr.R, coflow=10.0))),
        'cfl': hata_adi(js.advance, **dict(ayar, cfl=0.0, max_steps=1)),
        'agirlik': hata_adi(js.set_state, X, mean_weight=1.0)}
    out['bos'] = hata_adi(bos.advance, max_steps=1, **ayar)
    r = js.advance(max_steps=100, progress=lambda d: False,
                   progress_interval_s=0.0, **ayar)
    out['iptal'] = [r['reason'], r['steps']]
    return out


def olc_cikis():
    """Çıkış hayaleti: bağıntının kendisi (iki denklem), sınırları ve sürekliliği."""
    import hrma_cfd_native as mod
    import numpy as np
    g, R, pa, Ta = 1.2134, 399.76, 101325.0, 206.9
    amb = mod.multiblock.Ambient(pa, Ta, R)
    ra, aa = pa / (R * Ta), (g * R * Ta) ** 0.5
    f = mod.solver.outlet_state
    en, emis = {'uyumluluk': 0.0, 'durma': 0.0, 'entropi': 0.0}, 0
    r = np.random.default_rng(11)
    for _ in range(400):
        T, u, q = r.uniform(150, 3000), r.uniform(-300, 60), r.uniform(0.7, 1.1)
        a = r.uniform(0, 2 * np.pi)
        nz, nr = float(np.cos(a)), float(np.sin(a))
        ut = r.uniform(-200, 200)
        rho = q * pa / (R * T)
        z = rho * (g * R * T) ** 0.5
        w = (rho, u * nz - ut * nr, u * nr + ut * nz, q * pa)
        b = f(w, amb, nz, nr, g)
        un = b[1] * nz + b[2] * nr
        if u + (q * pa - pa) / z >= 0.0:
            continue
        emis += 1
        assert -aa * (2 / (g + 1)) ** 0.5 - 1e-9 <= un <= 0.0
        en['uyumluluk'] = max(en['uyumluluk'], abs(b[3] - q * pa - z * (u - un)) / pa)
        en['durma'] = max(en['durma'], abs(
            g / (g - 1) * b[3] / b[0] + 0.5 * un ** 2 - aa ** 2 / (g - 1)) / aa ** 2)
        en['entropi'] = max(en['entropi'], abs(b[3] / b[0] ** g / (pa / ra ** g) - 1))
    sicak = pa / (R * 800.0)
    alt = f((sicak, -1e-9, 0.0, pa), amb, 1.0, 0.0, g)
    ust = f((sicak, 1e-9, 0.0, pa), amb, 1.0, 0.0, g)
    eski = mod.multiblock.pressure_outlet_state(
        np.array([[sicak], [-1.0], [0.0], [pa]]), amb, np.ones(1), np.zeros(1), g)
    return {'en': en, 'emis': emis, 'sicrama_p': abs(alt[3] - ust[3]) / pa,
            'sicrama_u': abs(alt[1] - ust[1]),
            'yeni': list(f((sicak, -1.0, 0.0, pa), amb, 1.0, 0.0, g)),
            'eski_u': float(eski[1, 0]), 'pa': pa,
            'vakum': hata_adi(f, (1.0, 0.0, 0.0, -1.0), amb, 1.0, 0.0, g)}


def olc_k1():
    sp, pr = _araclar()
    s, js, _ = sp.make_solver('K1', 8, backflow='impedance')
    unit = pr.DE / (pr.G * pr.R * pr.TA) ** 0.5
    r = js.advance(t_end=30.0 * unit, max_steps=10**6, cfl=0.7, cfl_start=0.3,
                   ramp_steps=400, first_order_steps=200)
    w = [sp.ec.cons_to_prim_axisym(u, pr.G) for u in js.state()]
    q = js.residual()
    return {'neden': r['reason'], 'x_m': pr.axis_report('K1', s, w[1])['x_mach_disk'],
            'kutle': abs(q['mass_exit'] / q['mass_in'] - 1.0),
            'sure': r['runtime_s'], 'adim': r['steps']}


@pytest.fixture(scope='module', params=YAPILAR)
def kahin(request):
    return olcum(request.param, 'test_surucu_cokblok', 'olc_kahin')


@pytest.mark.parametrize('case', ('K1', 'K3'))
def test_kahin_ile_ayni_kalinti_ve_adimlar(kahin, case):
    s = kahin[case]
    assert s['adim'] == ADIM and s['neden'] == 'max_steps'
    assert s['ilerledi'] > 1e-2, 'alan ilerlemedi; test boş'
    assert s['kalinti'] <= 1e-12 and s['kalinti_1'] <= 1e-12, s
    assert s['alan'] <= 1e-11, s
    assert s['akı'] <= 1e-13, s


def test_sensor_arayuzde_etkin(kahin):
    """Vakanın dişi: φ < 1 en az bir arayüzde (φ değişimi gerçekten sınanıyor)."""
    assert any(kahin[c]['sensor_arayuzde'] for c in ('K1', 'K3')), kahin


@pytest.mark.parametrize('case', ('K1', 'K3'))
def test_surdurme_bit_ayni_ve_bozuk_durum_adli(kahin, case):
    s = kahin[case]
    assert s['surdurme'] == [True, True, True]
    assert s['ortalama'] <= 1e-12, s
    ad, ileti = s['kotu']
    assert ad == 'EulerNonPhysicalStateError' and s['kotu_ayni']
    assert 'jet' in ileti and 'i=3, j=2' in ileti, ileti


@pytest.fixture(scope='module', params=YAPILAR)
def operator(request):
    return olcum(request.param, 'test_surucu_cokblok', 'olc_tek_operator')


def test_lule_blogu_tek_blok_cozucuyle_ayni_operator(operator):
    assert operator['tek'] <= 1e-12, operator


def test_hll_bandi_yalniz_sok_cekirdeginde_ve_korunumlu(operator):
    farkli, toplam, aki = operator['hll']
    assert 0 < farkli < 0.5 * toplam and aki <= 1e-13, operator


def test_fail_closed_ve_iptal(operator):
    for anahtar, (ad, ileti) in operator['ret'].items():
        assert ad in ('ValueError', 'MultiBlockError') and ileti, (anahtar, ad)
    assert operator['bos'][0] == 'RuntimeError', operator['bos']
    assert operator['iptal'] == ['cancelled', 0]


@pytest.mark.parametrize('cfg', YAPILAR)
def test_cikista_geri_akis_entropi_sicramasindan_etkilenmez(cfg):
    s = olcum(cfg, 'test_surucu_cokblok', 'olc_cikis')
    assert s['emis'] > 100 and max(s['en'].values()) <= 1e-10, s
    assert s['sicrama_p'] <= 1e-9 and s['sicrama_u'] <= 1e-6, s
    assert -1.0 <= s['yeni'][1] <= 0.0 and 0.99 <= s['yeni'][3] / s['pa'] <= 1.0, s
    # ambient_bc.hpp onarıldı (22 Ara 2026): aynı girdide eskiden dışa ~1,4 km/s
    # veren ortak işlev artık sürücünün kendi dalıyla aynı sonucu verir.
    assert abs(s['eski_u'] - s['yeni'][1]) <= 1e-9, s
    assert s['vakum'][0] == 'ValueError'


def test_mach_diski_love_1959_cpp_yolu():
    """PLUM_KABUL K1, döngünün tamamı C++'ta (Python kâhin testi: test_mb_plume)."""
    s = olcum('ref', 'test_surucu_cokblok', 'olc_k1')
    assert s['neden'] == 't_end' and s['x_m'] is not None, s
    assert abs(s['x_m'] / 2.9 - 1.0) <= 0.10 and s['kutle'] <= 1e-3, s
    print('BİLGİ K1:', s)

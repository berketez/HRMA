# -*- coding: utf-8 -*-
"""3.1.0 CFD 3B · onarım (C3): düzgün sınırlayıcı, dondurma, sürekli sensör, ikinci
mertebe sınır, viskoz yüz işi, tek ağ okuma başlığı.

ÖLÇÜTLER: ``native/cfd/tools/euler3d/KABUL_ONARIM.md`` (koşumdan önce yazıldı),
sonuçlar ``OLCUM_ONARIM.md``. Vakalar ``tools/euler3d/onarim.py`` ve
``tools/ns3d/onarim_ns.py``'dedir. Bağımsız kâhin: ``test_e3_ortak.py``.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re

import pytest

from tests.cfd_native.test_e3_ortak import YAPILAR, hata_adi, olcum

KOK = pathlib.Path(__file__).resolve().parents[2] / 'native' / 'cfd'
R1_KALINTI = 1e-8
R2B_MERTEBE = 1.9
R4_MERTEBE = 1.9
R5_KALINTI = 1e-8
R5B_KONUM = 0.05
R9_KAHIN = 1e-12
R10_SERBEST, R10_KORUNUM = 1e-13, 1e-12


def arac(yol):
    spec = importlib.util.spec_from_file_location('c3_' + yol.replace('/', '_'),
                                                  KOK / 'tools' / f'{yol}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# --- R6: ağ okuma tek başlıkta --------------------------------------------------

def _tanimlar(ad):
    """Dosyada tanımlanan (gövdesi olan) serbest işlev adları (sınıf üyeleri değil)."""
    s = re.sub(r'//.*', '', (KOK / 'src' / ad).read_text(encoding='utf-8'))
    return set(re.findall(r'^(?=\S)(?:inline |template <[^>]*>\n)?[\w:<>, ]+?[ &*](\w+)\([^;{]*\)'
                          r'(?: noexcept)? \{', s, flags=re.M))


def test_ag_okuma_tek_baslikta():
    ortak = _tanimlar('e3_mesh_io.hpp')
    assert {'mesh_from', 'patch_from', 'range_from', 'checked', 'newton_options',
            'make_control', 'limiter_from'} <= ortak
    for ad in ('bind_euler3d.cpp', 'bind_ns3d.cpp'):
        assert '#include "e3_mesh_io.hpp"' in (KOK / 'src' / ad).read_text(encoding='utf-8')
        assert not (_tanimlar(ad) & ortak), ad
    assert _tanimlar('bind_euler3d.cpp') & _tanimlar('bind_ns3d.cpp') <= {'noslip_rule'}


# --- R9, R10: bağımsız kâhin, serbest akım, korunum, dondurma özdeşliği ----------

SECENEKLER = [
    dict(boundary_order=2),
    dict(boundary_order=2, limiter='none'),
    dict(boundary_order=2, limiter='first_order'),
    dict(limiter='van_albada'),
    dict(limiter='van_albada', limiter_epsilon=50.0, shock_sensor='off', boundary_order=2),
    dict(limiter='van_albada', shock_sensor='continuous'),
    dict(limiter='van_albada', shock_sensor='continuous', shock_band_flux='hll',
         boundary_order=2),
    dict(shock_sensor='continuous', shock_band_flux='hll'),
]


def _kutular():
    from tests.cfd_native import test_e3_ortak as o
    x = o.izgara_dugumleri((8, 5, 6), o.bukum)
    uc = {'i-': ('inlet_total', dict(p0=3.0e5, T0=650.0)),
          'i+': ('outlet_pressure', dict(p=1.5e5, T=600.0))}
    kutu = o.tek_blok(x, {**uc, 'j-': ('slip_wall', {}), 'j+': ('symmetry', {}),
                          'k-': ('slip_wall', {}), 'k+': ('slip_wall', {})})
    # Açık yamalar k yönünde de sınansın: dizinleri döndürülmüş ikinci blok.
    return {'kutu': o.ikiye_bol(kutu, 4, o.DONUS_B), 'halka': o.halka_dilimi((7, 5, 6), uclar=uc),
            'donmus': o.dondur_blok(kutu, 0, o.DONGU)}


def _alan(a, gaz, tohum=5):
    """Çoğu pürüzsüz, bir yanında basınç sıçramalı alan: φ hem 0, hem ara değer, hem 1.
    (``karisik_alan`` sensörü hemen her hücrede kapatır; orada sınırlayıcı hiç
    sınanmazdı: üç sınırlayıcının kalıntısı son basamağına kadar aynı çıkıyordu.)"""
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    r = np.random.default_rng(tohum)
    orta = np.concatenate([o.merkez(b['nodes']).reshape(-1, 3) for b in a['blocks']]).mean(0)
    hepsi = np.concatenate([o.merkez(b['nodes']).reshape(-1, 3) for b in a['blocks']]) - orta
    esik = (np.quantile(hepsi[:, 0] + 0.4 * hepsi[:, 1], 0.85),
            np.quantile(hepsi[:, 2] - 0.3 * hepsi[:, 0], 0.85))
    out = []
    for b in a['blocks']:
        n = o.hucre(b['nodes'])
        c = o.merkez(b['nodes']) - orta
        f = 2.0 * c[..., 0] - 1.5 * c[..., 1] + 1.8 * c[..., 2]
        # İkinci, ılımlı basamak: ν eşiklerin (0,04–0,08) ARASINDA kalsın ki sürekli
        # HLL karışımının ara değerleri de sınansın (ters mutasyonun açtığı boşluk).
        sicrama = (np.where(c[..., 0] + 0.4 * c[..., 1] > esik[0], 0.6, 0.0)
                   + np.where(c[..., 2] - 0.3 * c[..., 0] > esik[1], 0.27, 0.0))
        p = 2.0e5 * (1 + 0.06 * np.sin(f) + sicrama) * (1 + 0.003 * r.uniform(-1, 1, n))
        T = 600.0 * (1 + 0.08 * np.cos(1.3 * f) + 0.01 * r.uniform(-1, 1, n))
        u = 180.0 * np.stack([1 + 0.2 * np.sin(1.7 * f), 0.3 * np.cos(f) - 0.1,
                              0.2 * np.sin(2.1 * f)]) + 6.0 * r.uniform(-1, 1, (3,) + n)
        out.append(o.cons(np.stack([p / (gaz['R'] * T), *u, p]), gaz['gamma']))
    return out


def olc_kahin():
    import hrma_cfd_native as m
    import numpy as np

    from tests.cfd_native import test_e3_ortak as o
    s = dict(kahin={}, korunum=0.0, serbest=0.0, sensor=[], ayrisma=[])
    for ad, a in _kutular().items():
        U = _alan(a, o.HAVA)
        N = sum(u[0].size for u in U)
        r = {k: m.e3.Euler3D(a, **o.HAVA, limiter=k).residual(U)[0]
             for k in ('minmod', 'van_albada', 'none', 'first_order')}
        s['ayrisma'] += [o.fark(r[k], r['minmod']) for k in r if k != 'minmod']
        for ek in SECENEKLER:
            c = m.e3.Euler3D(a, **o.HAVA, **ek)
            r, bilgi = c.residual(U)
            kk = dict(limiter=ek.get('limiter', 'minmod'), band=ek.get('shock_band_flux', 'hllc'),
                      sensor=ek.get('shock_sensor', 'jst'), mertebe=ek.get('boundary_order', 1))
            b = o.kahin_kalinti(a, U, **o.HAVA, eps=ek.get('limiter_epsilon', 1.0), **kk)
            s['kahin'][ad + ' ' + ' '.join(str(v) for v in ek.values())] = o.fark(r, b)
            if ek.get('shock_sensor') != 'off' and ek.get('limiter') != 'first_order':
                s['sensor'].append(bilgi['sensor_cells'] / N)
            fl = c.patch_fluxes().values()
            net = np.array([sum(q['mass'] for q in fl), sum(q['energy'] for q in fl)])
            top = np.array([sum(abs(q['mass']) for q in fl), sum(abs(q['energy']) for q in fl)])
            for b_no, u in enumerate(r):
                V = c.metrics(b_no)['volume']
                net += [np.sum(u[0] * V), np.sum(u[4] * V)]
            s['korunum'] = max(s['korunum'], float(np.max(np.abs(net) / top)))
    # Serbest akım: bükülmüş, iki bloklu, uzak alan yamalı kutu.
    w = np.array([1.2, 150.0, -80.0, 60.0, 1.0e5])
    u = [150.0, -80.0, 60.0]
    T = w[4] / (w[0] * o.HAVA['R'])
    a = o.ikiye_bol(o.tek_blok(o.izgara_dugumleri((8, 5, 6), o.bukum),
                               o.hepsi('farfield', p=w[4], T=T, u=u)), 4, o.DONUS_A)
    U = [o.cons(np.broadcast_to(w.reshape(5, 1, 1, 1), (5,) + o.hucre(b['nodes'])), 1.4)
         for b in a['blocks']]
    ses = float(np.sqrt(1.4 * w[4] / w[0]))
    hiz = float(np.linalg.norm(u)) + ses
    for ek in SECENEKLER:
        c = m.e3.Euler3D(a, **o.HAVA, **ek)
        for b, r in zip(a['blocks'], c.residual(U)[0]):
            S, _ = o.k_yuzler(b['nodes'])
            n = o.hucre(b['nodes'])
            A = sum(np.linalg.norm(np.take(S[d], range(q, n[d] + q), d), axis=-1)
                    for d in range(3) for q in (0, 1))
            V = o.k_hacim(b['nodes'])
            for v, us in enumerate((1, 2, 2, 2, 3)):
                s['serbest'] = max(s['serbest'], float(np.max(
                    np.abs(r[v]) * V / (w[0] * hiz ** us * A))))
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_yeni_secenekler_kahinle_ayni(cfg):
    s = olcum(cfg, 'test_c3_onarim', 'olc_kahin')
    print(f'BİLGİ [{cfg}] {s}')
    for ad, v in s['kahin'].items():
        assert v <= R9_KAHIN, ad
    # Alanın yeterliliği: sensör her ağda çalıştı, en az bir ağda hücrelerin beşte biri
    # pürüzsüz kaldı ve HER ağda sınırlayıcılar birbirinden ayrıştı.
    assert min(s['sensor']) > 0.02 and min(s['sensor']) < 0.8
    assert min(s['ayrisma']) > 1e-3
    assert s['korunum'] <= R10_KORUNUM and s['serbest'] <= R10_SERBEST


# --- R2b: kaygan duvar, kesin çözüm ----------------------------------------------

def olc_girdap():
    m = arac('euler3d/onarim')
    return {f'{lim}_{bo}': [m.girdap(n, limiter=lim, boundary_order=bo) for n in (16, 32, 64)]
            for lim, bo in (('none', 1), ('none', 2), ('van_albada', 2), ('minmod', 2))}


def test_kaygan_duvar_ikinci_mertebe():
    import math
    s = olcum('ref', 'test_c3_onarim', 'olc_girdap')
    p = {k: {ad: math.log2(v[-2][ad] / v[-1][ad]) for ad in ('alan', 'duvar_ic', 'duvar_dis')}
         for k, v in s.items()}
    print(f'BİLGİ mertebe {p}\nBİLGİ {s}')
    assert all(q['neden'] == 'converged' for v in s.values() for q in v)
    for k in ('none_2', 'van_albada_2', 'minmod_2'):
        assert min(p[k].values()) >= R2B_MERTEBE, k
    assert p['none_1']['duvar_ic'] < 1.7                  # eski kapanış birinci mertebe
    assert s['none_2'][-1]['duvar_ic'] < 0.1 * s['none_1'][-1]['duvar_ic']


# --- R4: üretilmiş viskoz çözüm, iyi konmuş sınır --------------------------------

def olc_uretilmis():
    m = arac('ns3d/onarim_ns')
    return [m.uretilmis_iyi_konmus(n) for n in (12, 24)]


def test_uretilmis_cozum_iyi_konmus_sinirda_butun_degiskenler():
    import math
    a, b = olcum('ref', 'test_c3_onarim', 'olc_uretilmis')
    p = [math.log2(x / y) for x, y in zip(a['L2'], b['L2'])]
    print(f'BİLGİ mertebe {p}\nBİLGİ {a}\nBİLGİ {b}')
    assert a['neden'] == b['neden'] == 'converged'
    assert min(p) >= R4_MERTEBE


# --- R1: gerçek viskozite ---------------------------------------------------------

def olc_gercek_viskozite():
    m = arac('ns3d/onarim_ns')
    return dict(
        bes_derece=m.gercek_viskozite(limiter='van_albada', boundary_order=2),
        bir_mikron=m.gercek_viskozite(ni=120, ilk_um=1.0, limiter='van_albada', boundary_order=2),
        bir_derece=m.gercek_viskozite(derece=1.0, limiter='van_albada'))


def test_gercek_viskoziteli_nozul_1e8():
    s = olcum('fast', 'test_c3_onarim', 'olc_gercek_viskozite')
    print(f'BİLGİ {s}')
    for ad, q in s.items():
        assert q['neden'] == 'converged', ad
        assert max(q['kalinti'], q['kalinti_sa']) <= R1_KALINTI, ad


# --- R5: iç şoklu nozul -----------------------------------------------------------

def olc_sok():
    m = arac('euler3d/onarim')
    return dict(p04=m.sok(0.4, **m.SOK_VAN_ALBADA), p02=m.sok(0.2), koni=m.sok_koni())


def test_ic_soklu_nozul_kararli_kok():
    s = olcum('fast', 'test_c3_onarim', 'olc_sok')
    print(f'BİLGİ {s}')
    for ad, q in s.items():
        assert q['neden'] == 'converged' and q['kalinti'] <= R5_KALINTI, ad
    assert abs(s['p04']['fark_L']) <= R5B_KONUM
    assert abs(s['koni']['fark_L']) <= R5B_KONUM


@pytest.mark.xfail(strict=True, reason='R5b, p_çıkış = 0,2 p0: çan nozulda şok 1B konumun ıraksak '
                   'boyunun %11’i kadar önünde; 1B’nin geçerli olduğu yavaş konide ölçüt tutuyor')
def test_r5b_sok_konumu_p02():
    assert abs(olcum('fast', 'test_c3_onarim', 'olc_sok')['p02']['fark_L']) <= R5B_KONUM


# --- dondurma ve adlı retler ------------------------------------------------------

def olc_dondurma():
    m = arac('euler3d/onarim')
    s = {}
    for ad, k in dict(acik=dict(freeze_limiter_below=1e-2), kapali={}).items():
        v = m.lule(limiter='minmod', secenek=dict(tol_residual=1e-9, settle_tol=1e-8, **k))
        s[ad] = dict(neden=v['reason'], kalinti=v['residual'], canli=v['residual_live'],
                     tur=v['limiter_freezes'], debi=v['debi'], yeniden=v['yeniden'])
    v = m.lule(limiter='minmod', secenek=dict(tol_residual=1e-9, settle_tol=1e-8, max_steps=25,
                                              freeze_limiter_below=1e-1))
    s['yarim'] = dict(neden=v['reason'], canli=v['residual_live'], tur=v['limiter_freezes'],
                      son=v['yeniden'])
    return s


def test_dondurma_canli_kalintiyi_raporlar():
    s = olcum('ref', 'test_c3_onarim', 'olc_dondurma')
    print(f'BİLGİ {s}')
    # Dondurma turları bitince koşu canlı denklemle sürer: dönen kök canlı köktür.
    assert s['acik']['neden'] == s['kapali']['neden'] == 'converged'
    assert s['acik']['tur'] >= 1 and s['acik']['yeniden'] < 1e-9
    assert s['kapali']['tur'] == 0 and s['kapali']['canli'] is None
    assert s['acik']['debi'] == pytest.approx(s['kapali']['debi'], rel=1e-8)
    # Yarıda kesilen koşuda da canlı kalıntı döner ve çekirdek çözülmüş kalır.
    assert s['yarim']['neden'] == 'max_steps' and s['yarim']['tur'] >= 1
    assert s['yarim']['canli'] == pytest.approx(s['yarim']['son'], rel=1e-12)


def olc_ret():
    import hrma_cfd_native as m

    from tests.cfd_native import test_e3_ortak as o
    a = _kutular()['kutu']
    U = o.karisik_alan(a, o.HAVA)
    E = m.e3.Euler3D
    c = E(a, **o.HAVA)
    return dict(
        sinirlayici=hata_adi(E, a, **o.HAVA, limiter='yok'),
        sensor=hata_adi(E, a, **o.HAVA, shock_sensor='yok'),
        bant=hata_adi(E, a, **o.HAVA, shock_sensor='off', shock_band_flux='hll'),
        mertebe=hata_adi(E, a, **o.HAVA, boundary_order=3),
        epsilon=hata_adi(E, a, **o.HAVA, limiter_epsilon=0.0),
        dondur=hata_adi(c.solve_steady, U, options=dict(freeze_limiter_below=-1.0)),
        tur=hata_adi(c.solve_steady, U, options=dict(freeze_rounds=0)),
        geri=hata_adi(c.solve_steady, U, options=dict(linear_stall=-0.1)))


@pytest.mark.parametrize('cfg', YAPILAR)
def test_bozuk_secenek_adli_ret(cfg):
    s = olcum(cfg, 'test_c3_onarim', 'olc_ret')
    print(f'BİLGİ {s}')
    for ad, h in s.items():
        assert h[0] == 'ValueError', (ad, h)

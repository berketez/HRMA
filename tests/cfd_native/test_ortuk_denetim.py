# -*- coding: utf-8 -*-
"""v3.1 CFD · örtük — yakınsama denetimi (steady_control.hpp).

Kâhin: ``hrma.cfd.steady`` (``_settle_band``, ``_plateau_verdict``, CFL rampası,
``MIN_SETTLE_WINDOW``). ÖLÇÜT: aynı girdide aynı sayı (bit) ve aynı hüküm.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import YAPILAR, hata_adi, olcum

#: C++ neden kodu ↔ kâhinin Türkçe gerekçesinin ayırt edici parçası.
PLATO_NEDENI = {
    'insufficient_samples': 'örnek yetersiz',
    'window_too_narrow': 'pencere dar',
    'nonfinite_sample': 'sonlu olmayan',
    'nonpositive_residual': 'sıfır/negatif',
    'descending_below_target': 'hedefin altına',
    'still_moving': 'hâlâ oynuyor',
    'plateau': 'göreli yayılımda',
}


def olc_denetim():
    import math

    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd import steady as st
    im = mod.implicit
    r = np.random.default_rng(9)
    esit = lambda a, b: a == b or (math.isnan(a) and math.isnan(b))  # noqa: E731
    bant = []
    for n in (0, 1, 2, 5, 60):
        h = list(9.6 * (1 + 1e-6 * r.standard_normal(n)))
        for p in (0, 1, 2, 3, 5, 59, 60, 61):
            bant.append(esit(im.settle_band(h, p), st._settle_band(h, p)))
    s = {'bant': [len(bant), all(bant)],
         'bant_sifir_ref': math.isnan(im.settle_band([1.0, 0.0], 2)),
         'bant_nan': math.isnan(im.settle_band([1.0, float('nan'), 1.0], 3))}

    vakalar = {
        'az': [(500, 1e-4), (1000, 1e-4)],
        'dar': [(1, 1e-4), (2, 1e-4), (3, 1e-4)],
        'nan': [(500, 1e-4), (1000, float('nan')), (1500, 1e-4)],
        'sifir': [(500, 0.0), (1000, 1e-4), (1500, 1e-4)],
        'inis': [(500, 1e-4), (1000, 1e-6), (1500, 1e-9)],
        'oynak': [(500, 1e-4), (1000, 2e-4), (1500, 1.5e-4)],
        # ölçülen gerçek plato (steady.py DEFAULT_SCHEME_PROBE_EVERY notu)
        'plato': [(5000, 1.2204e-4), (10000, 1.2168e-4), (20000, 1.2206e-4)],
    }
    s['plato'] = {}
    for ad, orn in vakalar.items():
        k = st._plateau_verdict(orn, 1e-8)
        c = im.plateau_verdict([i for i, _ in orn], [v for _, v in orn], 1e-8,
                               0.01, 3, 500)
        s['plato'][ad] = {
            'ayni': bool(k['detected'] == c['detected']),
            'yayilim': (k['relative_spread'] is None
                        or k['relative_spread'] == c['relative_spread']),
            'neden': c['reason'], 'kahin': k['reason']}
    s['rampa'] = all(
        im.cfl_ramp(it, 0.5, 0.9, 400)
        == 0.5 + (0.9 - 0.5) * min(1.0, it / 400.0) for it in range(0, 900, 7))
    s['rampa_ret'] = hata_adi(im.cfl_ramp, 1, 0.5, 0.9, 0)

    H = im.monitor_verdict
    duz = [1.0] * 6
    inen = [10.0 ** -k for k in range(4, 10)]            # son 1e-9 < 1e-8
    kayan = [1.0 + 1e-4 * k for k in range(6)]
    s['hukum'] = {
        'yakinsak': H(inen, [duz, duz]),
        'debi_oturmadi': H(inen, [duz, kayan]),
        'kalinti_buyuk': H([1e-3 / (k + 1) for k in range(6)], [duz]),
        'kisa_pencere': H([1e-9, 1e-9], [[1.0, 1.0]]),
        'izleme_yok': H(inen, []),
        'plato': H([1.0, 1e-4, 1e-4, 1e-4, 1e-4, 1e-4], [duz]),
        'salinim': H([1e-4 * (1 + 0.5 * (k % 2)) for k in range(40)],
                     [[1.0] * 40]),
        'adim': H([1e-2, 1e-3], [[1.0, 1.0]], options=dict(max_steps=1)),
        'cagri': H([1e-2, 1e-3], [[1.0, 1.0]], residual_calls=50,
                   options=dict(max_residual_calls=50)),
    }
    s['ret'] = {ad: hata_adi(H, [1.0], [], options=o) for ad, o in {
        'pencere_1': dict(settle_window=1), 'tol_0': dict(tol_residual=0.0),
        'settle_nan': dict(settle_tol=float('nan')),
        'cfl_ters': dict(cfl_start=10.0, cfl_max=1.0),
        'kesme_1': dict(cfl_cut=1.0), 'yazim_hatasi': dict(cfl_strat=1.0),
        'yontem': dict(method='sihir')}.items()}
    s['kahin_alt_sinir'] = st.MIN_SETTLE_WINDOW
    return s


@pytest.fixture(scope='module', params=YAPILAR)
def d(request):
    return olcum(request.param, 'test_ortuk_denetim', 'olc_denetim')


def test_oturma_bandi_kahinle_bit_ayni(d):
    assert d['bant'] == [40, True]
    assert d['bant_sifir_ref'] and d['bant_nan']
    assert d['kahin_alt_sinir'] == 2       # kMinSettleWindow ile aynı tanım


def test_plato_hukmu_kahinle_ayni(d):
    assert {v['neden'] for v in d['plato'].values()} == set(PLATO_NEDENI)
    for ad, v in d['plato'].items():
        assert v['ayni'] and v['yayilim'], (ad, v)
        assert PLATO_NEDENI[v['neden']] in v['kahin'], (ad, v)


def test_cfl_rampasi(d):
    assert d['rampa'] and d['rampa_ret'][0] == 'ValueError'


def test_hukum_ve_adli_durus(d):
    h = d['hukum']
    assert h['yakinsak'] == h['izleme_yok'] == 'converged'
    # kalıntı indi ama debi kayıyor / kalıntı büyük / pencere dolmadı → sürer
    assert h['debi_oturmadi'] == h['kalinti_buyuk'] == 'running'
    assert h['kisa_pencere'] == 'running'
    assert h['plato'] == 'residual_plateau'
    assert h['salinim'] == 'residual_stalled'
    assert h['adim'] == 'max_steps' and h['cagri'] == 'max_residual_calls'


def test_gecersiz_ayar_reddedilir(d):
    assert all(v[0] == 'ValueError' for v in d['ret'].values()), d['ret']
    assert 'settle_window' in d['ret']['pencere_1'][1]
    assert 'cfl_strat' in d['ret']['yazim_hatasi'][1]

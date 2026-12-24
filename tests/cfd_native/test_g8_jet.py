# -*- coding: utf-8 -*-
"""G8: karışım tabakasının bağımsız denetimi ve Mach 2 nozulun tasarımı.

Ölçütler docs/scofield/raw/OH/V310/son-jet/KABUL_G8.md (M1, M4). 1B benzeşim çözümü
HRMA çekirdeğini kullanmaz; 2B kıyası çekirdek yoksa atlanır.
"""
import importlib.util
import json
import pathlib
import sys

import numpy as np
import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
JET = KOK / 'native/cfd/tools/jet'


def _yukle(ad):
    sys.path.insert(0, str(JET))
    try:
        s = importlib.util.spec_from_file_location(f'g8_{ad}', JET / f'{ad}.py')
        m = importlib.util.module_from_spec(s)
        s.loader.exec_module(m)
        return m
    finally:
        sys.path.remove(str(JET))


@pytest.fixture(scope='module')
def tabaka():
    return _yukle('tabaka_benzesim')


@pytest.fixture(scope='module')
def benzesim(tabaka):
    return {(mc, c5): tabaka.similarity(mc, r, c5, tau=8.0, dtau=4e-3)
            for mc, r, c5 in ((.05, .7, 0.), (1., .4, 0.), (1., .4, 3.5))}


def test_kalinlik_tanimlari_kapali_bicimle(tabaka):
    """v = (1 + tanh η)/2, sabit ρ: δ_ω = 2, δ_b10 = 2·atanh 0,8, δ_θ = 1/2."""
    y = np.linspace(-12., 12., 24001)
    d = tabaka.thicknesses(0.5 * (1 + np.tanh(y)), y, np.ones_like(y))
    assert d['omega'] == pytest.approx(2.0, rel=1e-5)
    assert d['b10'] == pytest.approx(2 * np.arctanh(.8), rel=1e-5)
    assert d['s10'] == pytest.approx(
        np.arctanh(2 * .9 ** .5 - 1) - np.arctanh(2 * .1 ** .5 - 1), rel=1e-5)
    assert d['theta'] == pytest.approx(0.5, rel=1e-5)


def test_benzesim_cozumu_ag_ve_konvektif_mach(tabaka, benzesim):
    """M4 ve ağ: 801 ve 1601 noktada kalınlıklar %1 içinde aynı; M_c tanımı tam."""
    ince = tabaka.similarity(1., .4, 3.5, n=1601, tau=8.0, dtau=4e-3)
    for k in tabaka.NAMES:
        assert benzesim[1., 3.5][k] == pytest.approx(ince[k], rel=.01), k
    assert abs(ince['mc_check']) < 1e-12


def test_duzeltmesiz_sa_sikistirilabilirligi_gormez(benzesim, tabaka):
    """Kök: SA'nın δ_ω büyümesi M_c 0,05 ile 1'de aynı; SA-comp düşüyor ama
    Slessor bağıntısının (0,37) üstünde kalıyor. Eski bandı (≤ 0,35) ikisi de tutmaz."""
    sifir, sa, comp = benzesim[.05, 0.], benzesim[1., 0.], benzesim[1., 3.5]
    assert sa['omega'] == pytest.approx(sifir['omega'], rel=.02)
    phi = comp['omega'] / (.5 * sum(tabaka.C_EXPERIMENT['omega']))
    assert phi > tabaka.slessor(1.0) > .35
    assert comp['omega'] < .62 * sa['omega']
    assert tabaka.slessor(1.0) == pytest.approx((1 + 4 * .4 * 4) ** -.5, rel=1e-12)


@pytest.mark.parametrize('c5', [0., 3.5])
def test_iki_boyutlu_cozucu_bagimsiz_cozumle_ayni(tabaka, benzesim, c5):
    """M1: δ_ω büyümesi ≤ %5."""
    pytest.importorskip('hrma_cfd_native', reason='yerel çekirdek derlenmedi')
    d = tabaka.multiblock(1., .4, c5, 1.6, 2500, windows=((.5, .95),))
    assert d['change'] < 1e-6 and abs(d['mc_check']) < 1e-12
    assert d['windows']['0.5-0.95']['omega'] == pytest.approx(
        benzesim[1., c5]['omega'], rel=.05)


def test_mach2_nozulunun_olculeri_ve_cikisi():
    """Şekil 4'ün üç ölçüsü; tasarım çözümünün çıkışı düzgün (kayıtlı koşu)."""
    n = _yukle('ns_m20_nozul')
    # Kayıtlı koşunun üç parametresi (kanıt: V310/son-jet/kosu/ns_m20.json, "q").
    q = [0.16043, 0.20457, 6.15003]
    assert n.wall(0.0, q) == pytest.approx(.03848 / 2, rel=1e-9)
    assert n.wall(n.XT, q) == pytest.approx(.04989 / 2, rel=1e-9)
    x = np.linspace(0, n.XT, 2001)
    r = n.wall(x, q)
    assert (np.diff(r) > -1e-9).all()
    e = np.gradient(r, x)
    assert abs(e[-1]) < 1e-4 and abs(e[0]) < 1e-2         # çıkışta eksene paralel


def test_mach2_tasarim_kosusu_kayitta_yakinsamis():
    """Yukarıdaki üç parametrenin koşusu (kanıt dosyası; docs'suz ağaçta atlanır)."""
    from tests.support.kanit import kanit_gerekli, kanit_yolu
    kayit = kanit_yolu('docs/scofield/raw/OH/V310/son-jet/kosu/ns_m20.json')
    d = json.loads(kanit_gerekli(kayit).read_text(encoding='utf-8'))
    assert d['converged'] and d['exit_pressure_rms'] < .005
    assert d['q'] == pytest.approx([0.16043, 0.20457, 6.15003], rel=1e-4)

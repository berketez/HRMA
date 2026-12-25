"""Hibrit sonuç ekranının yazıları sayının ne olduğunu söyler (3.1.0, node).

24 Ara 2026 incelemesi: "Gerçekleşen L*" ve "Odanın serbest hacmi" yanma ortası port
çapıyla hesaplanıyor (örnekte 7,15 m ve 5,05 L; ateşleme anında 5,67 m ve 4,01 L) ama
bunu yazmıyordu; imalat tablosunda "H04-flange-weld" kodu görünüyordu; kesilen kuyruğun
N·s cinsinden payı "itkinin" yüzdesi diye çevrilmişti.
"""
import math
import re
from pathlib import Path

import pytest

from hrma.engines.hybrid_rocket_engine import HybridRocketEngine

KOK = Path(__file__).resolve().parents[1]
UI = (KOK / 'hrma/static/ui/i18n/i18n_ui_hibrit.js').read_text(encoding='utf-8')


def _soz(k):
    return re.findall(r"'%s': '([^']+)'" % re.escape(k), UI)


@pytest.fixture(scope='module')
def motor():
    m = HybridRocketEngine(thrust=1000, burn_time=10, of_ratio=6.0, chamber_pressure=20.0)
    return m, m.calculate()


def test_lstar_yanma_ortasi_portla_ve_yazisi_oyle(motor):
    m, y = motor
    pay = lambda d: (math.pi / 4 * d ** 2 * m.L_grain) / (math.pi / 4 * y['throat_diameter'] ** 2)
    orta = pay(0.5 * (m.D_port_initial + m.D_port_final))
    fark = orta - pay(m.D_port_initial)
    # portun payı dışındaki hacim (ön ve arka oda) iki tanımda aynıdır
    oteki = (y['pre_chamber_length'] + y['post_chamber_length']) * y['chamber_diameter'] ** 2 \
        / y['throat_diameter'] ** 2
    assert y['l_star_achieved'] == pytest.approx(orta + oteki, rel=0.02)
    assert fark > 0.05 * y['l_star_achieved']             # önkoşul: iki an ayrışıyor
    for k in ('ui.h.d.lstarGer', 'ui.h.d.serbest'):
        en, tr = _soz(k)
        assert 'mid-burn' in en and 'yanma ortası' in tr


def test_kaynak_dikisleri_adiyla():
    for k in ('dome_flange_weld', 'case_forward_flange_weld', 'case_aft_flange_weld'):
        assert len(_soz('ui.m.' + k)) == 2, k


def test_kesilen_kuyruk_impulsun_payidir():
    s = (KOK / 'hrma/static/js/i18n_charts.js').read_text(encoding='utf-8')
    assert 'bildirilen itkinin' not in s
    assert s.count('bildirilen toplam impulsun %$3 kadarı') == 2

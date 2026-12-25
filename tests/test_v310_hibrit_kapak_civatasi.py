"""3.1.0 (T18): kapağı tutan cıvatalar da kapağın gördüğü besleme basıncını taşır.

Cıvata yükü oda basıncıyla hesaplanıyordu: 30 bar odalı, 103 mm çaplı N2O
motorunda seçilen 8 × M6, 50,5 bar besleme basıncında hedef 2,5 iken 2,21 verir.
"""
import math

import pytest


def _yapi(**ek):
    from hrma.analysis.structural_analysis import StructuralAnalyzer
    return StructuralAnalyzer().analyze_structure(
        dict(chamber_pressure=30.0, chamber_diameter=0.1032,
             chamber_length=0.66, throat_diameter=0.03, **ek),
        design_pressure_factor=1.0, design_safety_factor=2.5)


def test_civata_yuku_besleme_basincindan():
    civata = _yapi(head_pressure_bar=50.5)['fastener_analysis']
    kuvvet_kN = 50.5e5 * math.pi / 4.0 * 0.1032 ** 2 / 1e3
    assert civata['total_force'] == pytest.approx(kuvvet_kN, rel=1e-3)
    assert civata['earned_safety_factor'] >= 2.5


def test_basinc_verilmezse_yuk_oda_basincindan():
    civata = _yapi()['fastener_analysis']
    assert civata['total_force'] == pytest.approx(
        30.0e5 * math.pi / 4.0 * 0.1032 ** 2 / 1e3, rel=1e-3)

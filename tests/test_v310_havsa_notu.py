"""Hibrit enjektör deliği: hesaptaki havşa çizimde ve ekranda söylenir (3.1.0).

24 Ara 2026 incelemesi: debi 3 mm ölçülü boyla (L/D 1,23) hesaplanıyor, plaka 20 mm
çiziliyor; STEP ve teknik resim deliği 20 mm düz geçiriyordu (L/D 8,2). Resimden imal
edilen plaka başka debi verir. Beklenti plakanın kendi kaydından elle kurulur.
"""
import re
from pathlib import Path

import pytest

from hrma.export import drawing_generator as dg

KOK = Path(__file__).resolve().parents[1]
T, L, D, ORAN = 20.0, 3.0, 2.436, 1.5


def _girdi(havsali=True, planda=False):
    delik = {'circuit': 'oxidizer', 'd_mm': D, 'n': 9, 'ring_r_mm': 39.8}
    if planda:
        delik['counterbore'] = {'d_mm': ORAN * D, 'depth_mm': T - L}
    plaka = {'geometry': {'profile_rz_mm': [[0, 0], [T, 0], [T, 51], [0, 51]],
                          'holes': [delik]}}
    desen = {'counterbored': havsali, 'orifice_length_mm': L,
             'counterbore_ratio': ORAN if havsali else None}
    return plaka, {'injector_design': {'plate_structural': {'hole_pattern': desen}}}


def test_not_havsa_capini_derinligini_ve_olculu_boyu_verir():
    satir = ' '.join(dg._havsa_notu(*_girdi()))
    sayilar = [float(v.replace(',', '.')) for v in re.findall(r'\d+(?:[.,]\d+)?', satir)]
    for beklenen in (round(ORAN * D, 2), T - L, L):       # 3,65 · 17 · 3
        assert beklenen in sayilar, satir
    assert 'havşa' in satir and 'Counterbore' in satir and 'STEP' in satir


@pytest.mark.parametrize('girdi', [_girdi(havsali=False), _girdi(planda=True)],
                         ids=['havsasiz', 'planda_cizili'])
def test_havsa_yoksa_ya_da_ciziliyorsa_not_yok(girdi):
    assert dg._havsa_notu(*girdi) == []


def test_enjektor_yapragi_notu_basar():
    k = (KOK / 'hrma/export/drawing_generator.py').read_text(encoding='utf-8')
    y = k[k.index('def _injector_sheet'):k.index('def _pintle_sheet')]
    assert '_havsa_notu(plaka, motor_results)' in y
    e = (KOK / 'hrma/static/ui/js/hibrit/bolumler.js').read_text(encoding='utf-8')
    assert e.count('havsaNotu(b, dl)') == 2               # satır ve açıklama
    s = (KOK / 'hrma/static/ui/i18n/i18n_ui_hibrit.js').read_text(encoding='utf-8')
    assert s.count("'ui.h.b.enjHavsa'") == s.count("'ui.h.d.olculuBoy'") == 2

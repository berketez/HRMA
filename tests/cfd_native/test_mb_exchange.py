# -*- coding: utf-8 -*-
"""COKBLOK · hayalet değişimi: blok sınırı çözümde GÖRÜNMEZ olmalı.

Akı Python çekirdeğinindir (HLLC + MUSCL-minmod + JST sensörü; sürücü
``native/cfd/tools/mb_oracle.py``); yalnız hayaletler ve duvar akısı yerel
modülden gelir. Ölçütler:

* tek blok ⟷ ``residual_axisym``: bağıl ≤ 1e-12 (SÖZLEŞME, ref);
* 2×2 ve T kavşaklı bölünüş ⟷ tek blok: BİT-AYNI. Blok sınırından yansıma bu
  yüzden ölçülecek bir büyüklük değildir: tam sıfırdır (60 SSP-RK2 adımından
  sonra da);
* arayüz akısı iki yandan aynı (fark 0) → korunum teleskopik;
* ters kanıt: şok sensörü çarpanı arayüzde taşınmazsa korunum BOZULUR;
* serbest akım: eğri lüle ağında ≤ 1e-14 (kapanış kapısının sınırı).
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_mb_grid import BUILDS, measure


@pytest.fixture(scope='module', params=BUILDS)
def exchange(request):
    return measure(request.param, 'exchange')


@pytest.mark.parametrize('kind', ('smooth', 'shock'))
def test_tek_blok_python_kalintisiyla_ayni(exchange, kind):
    row = exchange[kind]
    assert row['single']['rel'] <= 1e-12, row['single']
    # Vakanın dişi: şok sensörü yalnız 'shock' alanında ateşler.
    assert (row['sensor_cells'] > 0) is (kind == 'shock'), row['sensor_cells']


@pytest.mark.parametrize('layout', ('quad', 'tee'))
@pytest.mark.parametrize('kind', ('smooth', 'shock'))
def test_bolunmus_izgara_tek_blokla_bit_ayni(exchange, kind, layout):
    d = exchange[kind][layout]
    assert d['unequal_vs_single'] == 0, d
    assert d['flux_defect'] == [0.0] * 4, d


@pytest.mark.parametrize('layout', ('quad', 'tee'))
def test_blok_sinirinda_yansima_yok(exchange, layout):
    d = exchange['march_60'][layout]
    assert d['moved'] > 1e-2, 'alan ilerlemedi; test boş'
    assert d['unequal'] == 0, d


def test_ters_kanit_sensor_carpani_tasinmazsa_korunum_bozulur(exchange):
    d = exchange['shock']['no_sensor_exchange']
    assert d['unequal'] > 0
    assert d['flux_defect'][0] > 1e-3 * exchange['shock']['quad']['mass_flux_scale']


def test_arayuz_akisi_farki_olculur_ve_kapatilir(exchange):
    assert exchange['impose'] == {'measured': [0.0, 0.0, 7.0, 0.0],
                                  'after': [0.0] * 4}


def test_serbest_akim_blok_sinirlarinda_korunur(exchange):
    """Durgun, M 0,3 ve M 2 eksenel düzgün akış; kalıntı / (Σ|S| · akı)."""
    assert len(exchange['freestream']) == 9
    for case, v in exchange['freestream'].items():
        assert v <= 1e-14, (case, v)


def test_plume_yerlesiminde_toplam_kutle_korunumu(exchange):
    """Σ V dρ/dt = −Σ dış sınır kütle akısı; duvarlardan (lüle içi, dudak,
    lüle dışı) kütle TAM sıfır geçer."""
    d = exchange['conservation']
    assert d['wall_patches'] == 3
    assert d['wall_mass_flux'] == 0.0
    assert d['mass_rel'] <= 1e-14, d
    assert d['flux_defect'] == [0.0] * 4

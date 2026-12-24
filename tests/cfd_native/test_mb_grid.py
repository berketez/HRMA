# -*- coding: utf-8 -*-
"""COKBLOK · ızgara: metrikler, lüle + jet + ortam yerleşimi, kalite kapıları.

Ölçüm ``native/cfd/tools/mb_measure.py grid`` alt süreçte yapılır (debug'da
ASan + UBSan + sınır denetimi + kayan nokta tuzağı); ölçütler burada:

* tek blok metrikleri ⟷ ``AxisymGrid``: BİT-AYNI (yalnız + − × ÷ ve aynı işlem
  sırası; ref ve debug'da FMA kapalı);
* lüle düğümleri ⟷ ``build_nozzle_grid``: bağıl ≤ 1e-14 (``np.interp`` başka
  platformda FMA'lı derlenebilir), bu makinede bit-aynı;
* jet ve ortam bloğunun hacmi ⟷ silindir ve halka (analitik);
* kapanış ≤ 1e-14 (kart ölçütü);
* her bozuk girdi KENDİ adlı reddini verir.
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys

import pytest

from tests.cfd_native import (CALISMA_ZAMAN_ASIMI, KOK, METIN, NATIVE,
                              calistir_ortami, derle)

BUILDS = ('debug', 'ref')
_cache = {}


def measure(cfg, group):
    """``mb_measure.py <group>`` çıktısı (yapı + grup başına bir kez)."""
    if (cfg, group) not in _cache:
        info = derle(cfg)
        r = subprocess.run(
            [info['python'], str(NATIVE / 'tools' / 'mb_measure.py'), group],
            capture_output=True, env=calistir_ortami(info), cwd=str(KOK),
            timeout=CALISMA_ZAMAN_ASIMI, **METIN)
        assert r.returncode == 0, (
            f'mb_measure {group} ({cfg}) çıkış {r.returncode}\n'
            + r.stderr[-4000:])
        out = json.loads(r.stdout.strip().splitlines()[-1])
        assert out['build'] == cfg
        _cache[(cfg, group)] = out
    return _cache[(cfg, group)]


@pytest.fixture(scope='module', params=BUILDS)
def grid(request):
    return measure(request.param, 'grid')


def test_tek_blok_metrikleri_python_ile_bit_ayni(grid):
    """Kosinüs/konik lüle, tanh/geometrik gerdirme, duvar-normal yaka."""
    assert len(grid['metrics']) == 6
    for case, fields in grid['metrics'].items():
        assert len(fields) == 8, case
        for name, d in fields.items():
            assert d['unequal'] == 0, (case, name, d)


def test_lule_dugumleri_build_nozzle_grid_ile_ayni(grid):
    """Zorunlu boğaz istasyonu, basamaklı kontur ve tek yönlü kontur dahil."""
    exact = sys.platform == 'darwin' and platform.machine() == 'arm64'
    assert len(grid['nozzle_nodes']) == 12
    for case, d in grid['nozzle_nodes'].items():
        assert d['rel'] <= 1e-14, (case, d)
        if exact:
            assert d['unequal'] == 0, (case, d)


def test_hucre_yerel_koken_ayni_geometri(grid):
    """İki köken kipi tam aritmetikte özdeştir; fark yalnız Python ayakkabı
    bağının yuvarlamasıdır: ≲ ε z r / A. Bu lülelerde en ince hücre 50 µm ×
    2,5 mm, z ≤ 0,3 m, r ≤ 0,04 m → ε z r / A ≈ 2e-11."""
    for case, rel in grid['cell_local_vs_absolute'].items():
        assert rel <= 2.2e-16 * 0.3 * 0.04 / (5e-5 * 2.5e-3) * 4.0, (case, rel)


def test_uc_blok_yerlesimi_ve_analitik_hacim(grid):
    assert len(grid['plume']) == 4
    for case, d in grid['plume'].items():
        assert d['jet_volume_rel'] <= 1e-13, case
        assert d['ambient_volume_rel'] <= 1e-13, case
        assert d['exit_column_equal'] and d['interface_equal'], case
        assert d['jet_end_rel'] == 0.0, case


def test_uc_blok_yama_tablosu(grid):
    """Dudak duvarı jet girişinin üstünde; ortamın altı: dış duvar + arayüz."""
    kinds = {tuple(k) for k in grid['plume']['cosine_120x24_lip0.005']['kinds']}
    assert kinds == {
        (0, 'imin', 0, 24, 'external'), (0, 'imax', 0, 24, 'interface'),
        (0, 'jmin', 0, 120, 'axis'), (0, 'jmax', 0, 120, 'slip_wall'),
        (1, 'imin', 0, 24, 'interface'), (1, 'imin', 24, 27, 'slip_wall'),
        (1, 'imax', 0, 27, 'pressure_outlet'), (1, 'jmin', 0, 320, 'axis'),
        (1, 'jmax', 0, 320, 'interface'), (2, 'imin', 0, 48, 'far_field'),
        (2, 'imax', 0, 48, 'pressure_outlet'), (2, 'jmin', 0, 20, 'slip_wall'),
        (2, 'jmin', 20, 340, 'interface'), (2, 'jmax', 0, 340, 'far_field')}
    # Keskin dudak (kalınlık 0): dudak duvarı yaması yok.
    sharp = grid['plume']['cosine_120x24_lip0.0']['kinds']
    assert not [k for k in sharp if k[:2] == [1, 'imin'] and k[4] == 'slip_wall']


def test_kalite_olcumleri(grid):
    for case, d in grid['plume'].items():
        q = d['quality']
        for block in ('lule', 'jet', 'ortam'):
            b = q[block]
            assert b['min_area'] > 0.0 and b['min_volume'] > 0.0, (case, block)
            assert max(b['max_closure_z'], b['max_closure_r']) <= 1e-14, (
                case, block, b)
        # Dikdörtgen bloklar tam dik; konik lülede yakınsak yarım açı 45°.
        assert q['jet']['max_skew_deg'] <= 1e-6
        assert q['ortam']['max_skew_deg'] <= 1e-6
        # Arayüzde ilk hücreler eşit kurulur: oran 1.
        assert q['interface_growth'] <= 1.0 + 1e-9, case
    cone = grid['plume']['cone_64x16_lip0.005']['quality']['lule']
    assert abs(cone['max_skew_deg'] - 45.0) <= 1e-9


def test_geometrik_dagilim_tanimi(grid):
    for case, d in grid['fractions'].items():
        assert d['first_rel'] <= 1e-12, (case, d)
        assert d['ratio_spread'] <= 1e-10, (case, d)
        assert d['end'] == 1.0 and d['monotone'], case


REJECTIONS = {
    'folded': 'izgara/negatif_alan',
    'nan': 'izgara/sonlu_degil',
    'negative_radius': 'izgara/negatif_yaricap',
    'skew': 'kalite/carpiklik',
    'growth': 'kalite/buyume',
    'closure': 'kalite/kapanis',
    'axis_not_zero': 'topoloji/eksen',
    'interface_one_ulp': 'izgara/arayuz_dugum',
    'gap': 'topoloji/bosluk',
    'overlap': 'topoloji/ortusme',
    'range': 'topoloji/aralik',
    'bad_side': 'topoloji/yon',
    'bad_kind': 'topoloji/tur',
    'thin_donor': 'topoloji/derinlik',
    'plume_lip_mismatch': 'plume/parametre',
    'plume_far_inside': 'plume/parametre',
    'plume_growth': 'kalite/buyume',
    'plume_exit_not_planar': 'plume/cikis_duzlemi',
    'type_float32': 'TypeError',
    'type_fortran': 'TypeError',
}


def test_adli_retler(grid):
    assert grid['rejections'] == REJECTIONS

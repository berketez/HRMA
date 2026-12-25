"""Y5: cidar tabakası çözülmediyse sürtünme, cidar kayma gerilmesi ve ısı akısı
hiçbir yüzeyde sayı ya da eğri değildir; yerinde neden yazar.

Sunucu yanıtı ``tests/test_cfd_endpoint.py::TestCidarCozulmediyseSayiYok``ta.
Burada: 3B kart (sunucu yanıtı ve kapı satırı), eski üç sayfanın akış paneli ve
iki dilin metinleri. K15: cidar ısısı, tabaka çözülse de gösterilmez.
"""
import copy
import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

from hrma import cfd_validity as cv
from hrma.cfd3d import gate, run3d
from tests.test_cfd_panel import (  # noqa: F401  (düzenek: client, motor_hibrit)
    cizim, client, gorunum, govde, kos_panel, motor_hibrit, needs_node)

KOK = Path(__file__).resolve().parents[1]


# --- 3B kart ---------------------------------------------------------------
@pytest.mark.parametrize('y_plus, var', ((0.8, True), (1.0, True), (1.4, False),
                                         (38.7, False), (math.nan, False)))
def test_3b_surtunme_yalniz_cozulmus_cidarda(y_plus, var):
    neden = run3d.friction_refusal(y_plus)
    assert (neden is None) is var
    if not var:
        assert neden['code'] == 'wall_not_resolved' and neden['limit'] == 1.0
        assert neden['y_plus'] == (None if math.isnan(y_plus) else y_plus)


def test_3b_kapi_satirindan_surtunme_geri_cikmaz():
    x = np.linspace(0.0, 1.0, 11)
    p = np.linspace(2.0e6, 1.0e5, 11)
    ref = {'mass_flow_kg_s': 1.0, 'thrust_vacuum_n': 2000.0, 'wall_x_m': x,
           'wall_pressure_pa': p, 'grid': [240, 48]}
    kos = {'mass_flow_kg_s': 1.0, 'thrust_vacuum_n': 1960.0,
           'friction_axial_n': 38.0, 'wall_edges_m': x,
           'wall_pressure_pa': 0.5 * (p[1:] + p[:-1])}
    acik, kapali = (gate.judge(kos, ref, 2e6, friction_shown=v)
                    for v in (True, False))
    assert acik['rows'][1]['value_3d'] == pytest.approx(1998.0)
    r = kapali['rows'][1]
    assert r['name'] == 'thrust_plus_friction'
    assert r['value_3d'] is None and r['value_2d'] is None
    # hüküm ve fark aynı: kapı gevşemedi, yalnız sayı yazılmıyor
    assert kapali['verdict'] == acik['verdict'] == 'within_band'
    assert r['difference'] == acik['rows'][1]['difference']


# --- eski üç sayfanın akış paneli -------------------------------------------
@pytest.fixture(scope='module')
def viskoz(client):  # noqa: F811
    from tests.test_cfd_endpoint import _iki_yuz, viskoz_blok
    return _iki_yuz(client, viskoz_blok(y_plus_target=1.0),
                    govde()['nozzle_contour'])


def _panel(tmp_path, motor, yanit, **kw):
    return kos_panel(tmp_path, motorType='hybrid', results=motor, response=yanit,
                     select=['nozzle_flow', 'cfd'], runs=1, **kw)


@needs_node
def test_panel_cozulmemis_cidarda_neden_yazar(tmp_path, motor_hibrit, viskoz):  # noqa: F811
    out = _panel(tmp_path, motor_hibrit, viskoz[1])
    for onek in ('cfd_qw_', 'cfd_hg_', 'cfd_tau_'):
        assert cizim(out, onek) is None, onek
    html = gorunum(out)
    v = viskoz[1]['cfd']['viscous']
    assert v['wall_withheld']['text']['en'].split('(')[0].strip() in html
    uye = viskoz[1]['cfd']['separation']['criteria']['cfd_tau_w']
    assert uye['available'] is False
    assert uye['not_available_text'] == v['wall_withheld']['text']   # iki dilde
    # Silinen hiçbir sayı (iç hesaptaki değeriyle) ekranda yok
    ic = viskoz[0]['cfd']['viscous']
    assert 'loss fraction' not in html
    assert 'measured from tau_w' not in html and 'q_w reads low' not in html
    assert 'Integrated wall heat' not in html
    assert ic['friction']['friction_source'] not in html


@needs_node
def test_panel_k15_cozulmus_cidarda_da_isi_cizilmez(tmp_path, motor_hibrit,  # noqa: F811
                                                    viskoz):
    """Kalem 2: ``fields.wall_heat_flux`` kullanılamazsa q_w, h_g ve oran yok;
    çözülmüş cidarın sürtünmesi çizilir."""
    y = copy.deepcopy(viskoz[0])
    alan = y['cfd']['result_validity']['fields']
    alan['wall_shear'] = {'verdict': 'usable', 'reasons': [], 'notes': []}
    assert alan['wall_heat_flux']['verdict'] != 'usable'
    out = _panel(tmp_path, motor_hibrit, y)
    assert cizim(out, 'cfd_qw_') is None and cizim(out, 'cfd_hg_') is None
    assert cizim(out, 'cfd_tau_') is not None
    html = gorunum(out)
    assert cv.FIELD_REASONS['cfd.wall_heat_flux_unverified'][1][:60] in html
    assert 'h_g(CFD)/h_g(Bartz)' not in html
    # Hüküm kaydı hiç yoksa da çizilmez (fail-closed).
    del y['cfd']['result_validity']
    out = _panel(tmp_path, motor_hibrit, y)
    assert cizim(out, 'cfd_qw_') is None and cizim(out, 'cfd_hg_') is None


# --- metin -------------------------------------------------------------------
def test_metinler_iki_dilde_ve_eski_metin_yok():
    s = (KOK / 'hrma/static/ui/i18n/i18n_ui_analiz.js').read_text('utf-8')
    for k in ('ui.az.cfd.surSonuc', 'ui.az.cfd.surYok',
              'ui.az.cfd.isiKapali', 'ui.az.a3.yplus', 'ui.az.a3.surtunmeYok',
              'ui.az.a3.surtunmeKiyas'):
        assert len(re.findall(rf'"{re.escape(k)}": "', s)) == 2, k
    assert '"ui.az.cfd.yplus"' not in s
    tr, en = cv.FIELD_REASONS['cfd.wall_not_resolved']
    for m in (tr, en):
        assert '{y_plus}' in m and '{limit}' in m
    assert 'verilmez' in tr and 'not given' in en
    assert json.dumps(tr, ensure_ascii=False)

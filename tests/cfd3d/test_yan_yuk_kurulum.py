# -*- coding: utf-8 -*-
"""Yan yük vakasının kurulumu: kontur, ağ, sondalar, başlangıç alanı, plan."""

import json
import math
import pathlib
import re
import subprocess

import numpy as np
import pytest

from hrma.cfd3d import cases_sideload as sl
from hrma.cfd3d import plume3d as pl
from hrma.cfd3d.mesh3d import cell_count, cell_volumes

ROOT = pathlib.Path(__file__).resolve().parents[2]
LIMITS = json.loads((sl.DATA / 'olcut_kurulum.json').read_text('utf-8'))['olcutler']
RT = sl.CASE['throat_radius_m']


def test_kontur_metindeki_bagimsiz_sayilara_oturur():
    d = sl.read_contour_file()
    lim = LIMITS['S1']['sinir_rt']
    k = d['denetim']
    assert max(abs(x - 18.40) for x in k['cikis_x_bolu_rt']['sekil']) <= lim
    assert max(abs(r - math.sqrt(38.0)) for r in k['cikis_r_bolu_rt']['sekil']) <= lim
    assert np.abs(np.subtract(k['istasyonlar']['sekil'],
                              sl.CASE['kulite_x_over_rt'])).max() <= lim
    assert d['top_uyumu']['artik_en_buyuk_r'] <= 0.02
    assert len(sl.measured_pressure(25)) == sl.CASE['static_ports']


def test_ayrilmamis_portlar_npr_den_bagimsiz():
    """p_w/p0 bütün NPR'lerde aynı olmalı: okumanın iç tutarlılığı."""
    d = sl.read_contour_file()['duvar_basinci_pw_bolu_pa']
    a = np.array([[q[1] / float(k) for q in rows[:7]] for k, rows in d.items()
                  if len(rows) == 37])
    assert len(a) >= 9 and (np.ptp(a, axis=0) / a.mean(0)).max() < 0.006


def test_urun_konturu_purussuz_ve_noktalarla_ayni():
    c, basis = sl.contour()
    d = np.array(sl.read_contour_file()['noktalar_x_r_bolu_rt'])
    r = np.interp(d[:, 0], c[:, 0] / RT, c[:, 1] / RT)
    assert np.abs(r - d[:, 1]).max() <= 0.01
    slope = np.degrees(np.arctan(np.diff(c[:, 1]) / np.diff(c[:, 0])))
    assert np.abs(np.diff(slope)).max() < 4.0            # kırık köşe yok
    assert np.argmin(c[:, 1]) == np.flatnonzero(c[:, 0] == 0.0)[0]
    assert 'varsayım' in basis['converging']['basis']


def test_sondalar():
    s = sl.stations()
    assert len(s['dynamic']['x_m']) == 4 and len(s['dynamic']['theta_rad']) == 8
    assert len(s['static']['x_m']) == 37
    assert np.diff(s['static']['x_m']).mean() / RT == pytest.approx(0.45, abs=0.005)


def test_ayrilma_noktasi_olcumden():
    m = sl.measured_pressure(25)
    pa = sl.ambient_pressure()
    x = sl.separation_point(m[:, 0] * RT, m[:, 1] * pa, pa) / RT
    assert abs(x - LIMITS['S3']['beklenen_x_rt']) <= LIMITS['S3']['sinir_rt']


def test_ayrilmamis_akista_ayrilma_yeri_yok():
    x = np.linspace(0.0, 1.0, 50)
    assert sl.separation_point(x, 1e5 * np.exp(-3 * x), 4e4) is None


def test_kaba_dilim_agi():
    mesh = sl.coarse_mesh(first_cell=5e-5, h_throat=4e-3, h_sep=8e-3, h_exit=2e-2,
                          growth=1.3)
    assert min(cell_volumes(b['nodes']).min() for b in mesh['blocks']) > 0.0
    kinds = {p['name']: p['kind'] for p in mesh['patches']}
    assert kinds['nozzle_wall'] == kinds['lip'] == 'noslip_adiabatic'
    assert kinds['axis'] == 'symmetry'


@pytest.fixture(scope='module')
def coarse_and_full():
    coarse = sl.coarse_mesh(first_cell=2e-5, growth=1.25)
    return coarse, sl.start_field(coarse), sl.full_mesh(24, first_cell=2e-5)


def test_tam_cevreye_tasima_toplamlari(coarse_and_full):
    coarse, U, full = coarse_and_full
    V = sl.revolve(coarse, U, full)
    total = lambda m, W, k: sum(
        float((w[k] * cell_volumes(b['nodes'])).sum())
        for b, w in zip(m['blocks'], W) if b['name'].startswith('nozzle'))
    f = 360.0 / coarse['meta']['wedge_deg']
    for k in (0, 4):
        assert total(full, V, k) == pytest.approx(f * total(coarse, U, k), rel=0.02)
    for w in V:
        q = pl.primitive(w[:5], sl.GAMMA)
        assert q[0].min() > 0 and q[4].min() > 0 and w[5].min() >= 0


def test_tasimada_hiz_yonu_ve_buyuklugu(coarse_and_full):
    """v_r = 1000·r, u = 100 alanı döndürülünce her açıda aynı kalmalı."""
    coarse, _, full = coarse_and_full
    U = []
    for b in coarse['blocks']:
        c = pl.cell_centres(b['nodes'])
        one = np.ones(c.shape[:3])
        w = pl.conserved(one, 100 * one, 1e3 * c[..., 1], 1e3 * c[..., 2], 1e5 * one,
                         sl.GAMMA)
        U.append(np.concatenate([w, 1e-5 * one[None]]))
    for b, w in zip(full['blocks'], sl.revolve(coarse, U, full)):
        if not b['name'].startswith('nozzle'):
            continue
        c = pl.cell_centres(b['nodes'])
        r = np.hypot(c[..., 1], c[..., 2])
        vr = (w[2] * c[..., 1] + w[3] * c[..., 2]) / r
        vt = (w[3] * c[..., 1] - w[2] * c[..., 2]) / r
        assert np.abs(vt).max() < 1e-9
        assert np.abs(vr - 1e3 * r).max() <= 6.0      # aradeğer: kaba hücre ~5 mm
        assert np.abs(w[1] - 100.0).max() < 1e-9


def test_tohum_yalniz_ayrilmis_bolgede_ve_net_kutle_yok(coarse_and_full):
    _, _, full = coarse_and_full
    U = sl.start_field(full)
    V = sl.seed_mode_one(full, U, 1e-3)
    for b, a, c in zip(full['blocks'], U, V):
        d = (c[4] - a[4]) / a[4]
        assert np.array_equal(a[:4], c[:4]) and np.abs(d).max() <= 1.001e-3
        x = pl.cell_centres(b['nodes'])[..., 0]
        assert not d[x < 7.0 * RT].any()
    with pytest.raises(sl.SideLoadError, match='bad_seed'):
        sl.seed_mode_one(full, U, 0.2)


def test_plan_pencereyi_olcutten_kisaltmaz():
    lock = json.loads((ROOT / 'data/cfd3d_referans/a5/olcut_a5.json').read_text('utf-8'))
    text = json.dumps(lock['olcutler']['K4'], ensure_ascii=False)
    periods = 20
    assert re.search(r'\b20\b', text)
    p = sl.run_plan(333600)
    assert p['window_s'] * p['lowest_resolved_hz'] >= periods - 1e-9
    assert p['steps'] * p['dt_s'] >= p['window_s'] + p['transient_s'] - 1e-12


def test_tam_cevre_agi_hucre_sayisi(coarse_and_full):
    full = coarse_and_full[2]
    assert full['meta']['validation']['closure_max'] <= 1e-14
    assert cell_count(full) == 99804          # A17'nin maliyet ağıyla aynı


def test_baslatma_betigi_sozdizimi_ve_ret(tmp_path):
    sh = ROOT / 'native/cfd/tools/jet3b/yan_yuk_kos.sh'
    subprocess.run(['bash', '-n', str(sh)], check=True)
    r = subprocess.run(['bash', str(sh)], capture_output=True, text=True)
    assert r.returncode == 2 and 'yan_yuk_kos.sh' in r.stderr
    text = sh.read_text('utf-8')
    assert 'nice -n 19' in text and 'budget-h' in text


def test_hazir_baslangic_alani_ayrilmis_ve_tasinabilir():
    """Depodaki kaba çözüm: ağla uyumlu, ayrılma deneydeki bandın içinde."""
    coarse = sl.coarse_mesh(nozzle_only=True)
    with np.load(sl.DATA / 'kaba_baslangic.npz') as z:
        U = [z['u0']]
    assert U[0].shape[1:] == tuple(n - 1 for n in coarse['blocks'][0]['nodes'].shape[:3])
    q = pl.primitive(U[0][:5], sl.GAMMA)
    x = pl.cell_centres(coarse['blocks'][0]['nodes'])[:, -1, 0, 0]
    s = sl.separation_point(x, q[4][:, -1, 0], sl.ambient_pressure()) / RT
    assert abs(s - LIMITS['S3']['beklenen_x_rt']) <= LIMITS['S3']['sinir_rt']
    full = sl.full_mesh(24, first_cell=2e-5)
    V = sl.revolve(coarse, U, full)
    assert all(np.isfinite(w).all() and w[0].min() > 0 for w in V)
    # Dışarısı durgun ortamla başlar.
    out = [w for b, w in zip(full['blocks'], V) if b['name'].startswith('side')]
    assert all(not w[1:4].any() for w in out)

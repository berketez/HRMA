# -*- coding: utf-8 -*-
"""Duvar ısı akısının gösterme kuralı (hrma/cfd/wall_heat_gate.py) ve koşu sözleşmesi.

Kuralın sayıları elle yazılmaz: burada deney kıyası dosyalarından
(``native/cfd/tools/duvar_isisi/cikti``) yeniden hesaplanır.
"""

from __future__ import annotations

import json
import math
import pathlib

import numpy as np
import pytest

from hrma.cfd import wall_heat as wh
from hrma.cfd import wall_heat_gate as gate

KOK = pathlib.Path(__file__).resolve().parents[2]
CIKTI = KOK / 'native' / 'cfd' / 'tools' / 'duvar_isisi' / 'cikti'


def _son(ad):
    return json.loads((CIKTI / ad).read_text(encoding='utf-8'))['aglar'][-1]


def _olcu(**ek):
    """Deneyin aralığının ortasında, yakınsak bir koşunun özeti."""
    lo, hi = gate.VALID_REYNOLDS
    a, b = gate.VALID_WALL_TO_TOTAL
    return dict(dict(residual=1e-10, turbulence_residual=1e-9, y_plus_throat_max=1.5,
                     peak_heat_flux_W_m2=1.00e6, reynolds_throat=0.5 * (lo + hi),
                     wall_to_total_temperature=0.5 * (a + b),
                     wall_to_total_temperature_max=0.5 * (a + b),
                     acceleration_max=0.5 * gate.VALID_ACCELERATION_MAX, separated=False), **ek)


def _hukum(son=None, onceki=None, **ek):
    kw = dict(planned_grids=3, solved_grids=3, turbulence_model='sa_neg', boundary_order=2,
              enabled=True)
    kw.update(ek)
    return gate.verdict(son or _olcu(), onceki or _olcu(peak_heat_flux_W_m2=1.02e6), **kw)


# --- kuralın sayıları ölçümden gelir -----------------------------------------

ARALIK = (268, 278, 275)                     # K ve Re_D'si deneyin türbülanslı aralığında


def _fark(test):
    o = _son(f'isi_{test}_sa_neg_twduz.json')
    assert o['yakinsadi'] and o['yplus_bogaz'] <= gate.Y_PLUS_LIMIT and o['tw_duz'] is True
    f = 100.0 * np.array(o['kiyas']['fark'])
    assert len(f) == 21
    return o, f


def test_band_hukmu_onceden_yazilan_kuraldan():
    """KABUL.md Ek 2, sayılar dosyadan: band 268'in en büyük farkı (5'in üst katı); 278 ve 275'te
    tapaların ≥ %90'ı içinde, RMS ≤ %20, |ortalama| ≤ %15. Tutmazsa band YAYIMLANMAZ."""
    band = 5.0 * math.ceil(np.abs(_fark(268)[1]).max() / 5.0 - 1e-9)
    tuttu = all(np.mean(np.abs(f) <= band) >= 0.90 and math.sqrt(np.mean(f ** 2)) <= 20.0
                and abs(f.mean()) <= 15.0 for f in (_fark(t)[1] for t in ARALIK[1:]))
    assert gate.BAND_PERCENT == (band if tuttu else None)


def test_olculen_sapma_araligi_ve_gecerlilik_alani():
    kos = [_fark(t) for t in ARALIK]
    f = np.concatenate([q for _, q in kos])
    lo, hi = gate.TEST_DEVIATION_PERCENT
    assert (lo, hi) == (math.floor(f.min() + 0.5), math.ceil(f.max() - 0.5))
    assert gate.VALID_ACCELERATION_MAX == pytest.approx(kos[0][0]['K_maks'], rel=0.01)
    # Re_D: ṁ hesaptan, μ(T0) deney kıyasının hava taşınımı
    from tests.cfd.test_lule_back import _bmg, back_test_conditions, transport_air
    D = 2.0 * math.sqrt(2.552 / math.pi) * 0.0254
    re = [4.0 * o['debi'] / (math.pi * D * transport_air(back_test_conditions(o['test'])['T0']).mu_ref)
          for o, _ in kos]
    assert gate.VALID_REYNOLDS == (pytest.approx(min(re), rel=0.01), pytest.approx(max(re), rel=0.01))
    J, tw = _bmg(), []
    for t in ARALIK:
        T0 = back_test_conditions(t)['T0'] * 1.8
        tw += [r['T_w_R'] / T0 for r in J['expected_outputs']['heat_transfer_tables_B3'][f'test_{t}']
               if isinstance(r['T_w_R'], (int, float))]
    a, b = gate.VALID_WALL_TO_TOTAL
    assert min(tw) - 0.01 <= a <= min(tw) + 0.01 and max(tw) - 0.01 <= b <= max(tw) + 0.01


def test_olculen_farklar_deney_tablosundan():
    """Kıyas dosyasındaki ölçülen q, veri dosyasındaki Tablo B-3'tür (birim çevrimi dahil)."""
    J = json.loads((KOK / 'data/validation/nozzle_back_massier_gier_1964.json').read_text(
        encoding='utf-8'))
    satir = J['expected_outputs']['heat_transfer_tables_B3']['test_268']
    q = [r['q_w_btu_per_s_in2'] * 1055.05585262 / 6.4516e-4 for r in satir
         if isinstance(r['q_w_btu_per_s_in2'], (int, float))]
    k = _son('isi_268_sa_neg_twduz.json')['kiyas']
    assert k['q_olculen'] == pytest.approx(q, rel=1e-9)
    assert k['fark'] == pytest.approx(np.array(k['q_cfd']) / np.array(q) - 1.0, abs=1e-12)


def test_bartz_farki_ayni_tapalardan():
    """Bartz ⟷ ölçüm aralığı kıyas dosyasından; tapalar 2B kıyasıyla aynı 63 tapadır."""
    s = json.loads((CIKTI / 'bartz_deney.json').read_text(encoding='utf-8'))
    assert [k['test'] for k in s] == list(ARALIK)
    f = np.concatenate([k['fark_bartz'] for k in s])
    assert len(f) == 63 and gate.BARTZ_DEVIATION_PERCENT == (
        math.floor(f.min() + 0.5), math.ceil(f.max() - 0.5))
    for k in s:
        assert k['fark_2b'] == pytest.approx(_fark(k['test'])[1], abs=1e-9)
        assert k['fark_bartz'] == pytest.approx(
            100.0 * (np.array(k['q_bartz']) / np.array(k['q_olculen']) - 1.0), abs=1e-9)


# --- hüküm --------------------------------------------------------------------

def test_varsayilan_kapali():
    assert gate.PUBLISH_WALL_HEAT_FLUX is False
    h = _hukum(enabled=None)
    assert h['status'] == 'withheld' and h['reasons'][0] == 'publication_disabled'


def test_band_yokken_en_iyi_hukum_yon_gostericidir():
    h = _hukum()
    assert h['status'] == 'indicative' and h['reasons'] == ['band_not_established']
    assert h['band_percent'] is None and h['test_deviation_percent'] == list(gate.TEST_DEVIATION_PERCENT)


def test_aralik_icinde_band_ile_sonuc(monkeypatch):
    monkeypatch.setattr(gate, 'BAND_PERCENT', 40.0)
    h = _hukum()
    assert h['status'] == 'result' and h['band_percent'] == gate.BAND_PERCENT
    assert h['reasons'] == [] and all(v['ok'] for v in h['validity'])


@pytest.mark.parametrize('alan, deger, neden', [
    ('residual', 1e-5, 'not_converged'), ('residual', float('nan'), 'not_converged'),
    ('turbulence_residual', 2.0, 'turbulence_not_converged'),
    ('y_plus_throat_max', 2.5, 'wall_not_resolved'), ('y_plus_throat_max', None, 'wall_not_resolved'),
    ('separated', True, 'flow_separated'), ('separated', None, 'flow_separated'),
    ('peak_heat_flux_W_m2', 1.2e6, 'grid_dependent'),
])
def test_sayi_verilmez(alan, deger, neden):
    h = _hukum(_olcu(**{alan: deger}))
    assert h['status'] == 'withheld' and neden in h['reasons'] and h['band_percent'] is None


@pytest.mark.parametrize('ek, neden', [
    (dict(turbulence_model='sst'), 'model_not_validated'), (dict(boundary_order=1), 'model_not_validated'),
    (dict(solved_grids=2), 'grid_sequence_incomplete')])
def test_model_ve_ag_dizisi(ek, neden):
    h = _hukum(**ek)
    assert h['status'] == 'withheld' and neden in h['reasons']


@pytest.mark.parametrize('alan, deger, neden', [
    ('reynolds_throat', 1e5, 'reynolds_outside_test_range'),
    ('wall_to_total_temperature', 0.2, 'wall_temperature_outside_test_range'),
    ('wall_to_total_temperature_max', 0.83, 'wall_hotter_than_test_range'),
    ('wall_to_total_temperature_max', None, 'wall_hotter_than_test_range'),
    ('acceleration_max', 1e-5, 'strong_acceleration')])
def test_aralik_disi_yon_gostericidir(alan, deger, neden):
    h = _hukum(_olcu(**{alan: deger}))
    assert h['status'] == 'indicative' and h['band_percent'] is None
    assert h['reasons'] == [neden, 'band_not_established']


# --- koşu sözleşmesi (yerel çekirdek olmadan) ------------------------------------

def _istek(**ek):
    z = np.linspace(0.0, 0.2, 41)
    r = 0.02 + 0.6 * (z - 0.08) ** 2 / (0.05 + np.abs(z - 0.08))
    return dict(dict(nozzle_contour={'points': np.stack([z, r], 1).tolist()}, P0_Pa=4e6, T0_K=3000.0,
                     gamma=1.2, R_J_per_kgK=350.0, wall_temperature_K=700.0), **ek)


@pytest.mark.parametrize('ek, alan', [
    (dict(P0_Pa=None), 'P0_Pa'), (dict(P0_Pa=True), 'P0_Pa'), (dict(gamma=2.5), 'gamma'),
    (dict(T0_K='x'), 'T0_K'), (dict(wall_temperature_K=3500.0), 'wall_temperature_K'),
    (dict(nozzle_contour=None), 'nozzle_contour'),
    (dict(nozzle_contour=[[0, 1], [1, 1], [0.5, 1], [2, 1]]), 'nozzle_contour'),
    (dict(nozzle_contour=[[0, 1], [1, 2], [2, 3], [3, 4]]), 'nozzle_contour')])
def test_bozuk_istek_adiyla_reddedilir(ek, alan):
    y = wh.run(_istek(**ek), native=object())
    assert y['status'] == 'rejected' and y['refused']['field'] == alan
    assert y['refused']['code'] in ('missing_input', 'invalid_input')


def test_ilk_hucre_ve_ag_egrilige_uyar():
    from hrma.cfd.gas_transport import resolve_gas_transport
    c = wh.read_request(_istek())
    t = resolve_gas_transport(gamma=c['gamma'], T_ref=c['T0'], molecular_weight=8314.462618 / c['R'])
    d4, d2 = wh.first_cell(c, t, 4.0), wh.first_cell(c, t, 2.0)
    assert d4 == pytest.approx(2.0 * d2, rel=1e-12) and 1e-8 < d2 < 1e-4
    g, n1 = wh.build_grid(c, 24, d4)
    dz = np.diff(g.Z[:, -1])
    assert g.R[n1, -1] == g.R[:, -1].min() == c['contour'][c['throat'], 1]
    assert np.max(dz[1:] / dz[:-1]) < 1.35 and np.min(dz[1:] / dz[:-1]) > 0.7
    # yüz kaçıklığı |R''|dz²/4 ≤ ilk hücre (tasarım: yarısı; payı ayrık eğriliğe)
    r2 = np.abs(np.diff(np.diff(g.R[:, -1]) / dz) / (0.5 * (dz[1:] + dz[:-1])))
    assert np.max(r2 * (0.5 * (dz[1:] + dz[:-1])) ** 2 / 4.0) < d4


def test_bartz_yani_urunun_kendi_formulu():
    from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer
    from hrma.cfd.gas_transport import resolve_gas_transport
    c = wh.read_request(_istek())
    t = resolve_gas_transport(gamma=c['gamma'], T_ref=c['T0'], molecular_weight=8314.462618 / c['R'])
    h, q = wh.bartz_stations(c, t, np.array([0.02]), [700.0], 1500.0)
    gas = dict(gas_viscosity=t.mu_ref, gas_cp=t.cp, prandtl=t.prandtl, gamma=c['gamma'])
    a = HeatTransferAnalyzer()
    beklenen = a._bartz_coefficient(0.04, 4e6, 1500.0, gas, 3000.0, 700.0, 0.75, 1.0, 1.0)
    assert h[0] == pytest.approx(beklenen, rel=1e-12)
    assert q[0] == pytest.approx(beklenen * (a._adiabatic_wall_temperature(3000.0, gas, 1.0) - 700.0),
                                 rel=1e-12)


# --- duvar sıcaklığı eğrisi (H10, KABUL_H10 T1–T4) ---------------------------------

def _egri(T, z=(0.0, 0.08, 0.2)):
    return dict(z_m=list(z), T_K=list(T))


def test_duvar_egrisi_istasyonlardan_dogrusal_okunur():
    c = wh.read_request(_istek(wall_temperature_K=_egri((900.0, 1500.0, 600.0), (0.004, 0.08, 0.196))))
    T = wh.wall_temperature_at(c, np.array([0.0, 0.042, 0.08, 0.138, 0.2]))
    assert T == pytest.approx([900.0, 1200.0, 1500.0, 1050.0, 600.0], rel=1e-12)
    tek = wh.read_request(_istek())
    assert wh.wall_temperature_at(tek, np.linspace(0.0, 0.2, 7)) == pytest.approx(700.0, rel=0)


@pytest.mark.parametrize('egri, kod', [
    (_egri((700.0, 700.0)), 'invalid_input'),                          # boy tutmuyor
    (_egri((700.0, 700.0, 700.0), (0.0, 0.1, 0.1)), 'invalid_input'),  # sıra
    (_egri((700.0, float('nan'), 700.0)), 'invalid_input'),
    (_egri((700.0, 3000.0, 700.0)), 'invalid_input'),                  # T_w = T0
    (_egri((700.0, -1.0, 700.0)), 'invalid_input'),
    (dict(T_K=[700.0, 700.0]), 'invalid_input'),
    (_egri((700.0, 700.0, 700.0), (0.02, 0.1, 0.2)), 'wall_curve_too_short'),
    (_egri((700.0, 700.0, 700.0), (0.0, 0.1, 0.15)), 'wall_curve_too_short')])
def test_bozuk_duvar_egrisi_adiyla_reddedilir(egri, kod):
    y = wh.run(_istek(wall_temperature_K=egri), native=object())
    assert y['status'] == 'rejected'
    assert y['refused']['code'] == kod and y['refused']['field'] == 'wall_temperature_K'


def test_bartz_istasyonun_kendi_duvar_sicakligiyla():
    from hrma.cfd.gas_transport import resolve_gas_transport
    c = wh.read_request(_istek())
    t = resolve_gas_transport(gamma=c['gamma'], T_ref=c['T0'], molecular_weight=8314.462618 / c['R'])
    r = np.array([0.03, 0.02, 0.03])
    h, q = wh.bartz_stations(c, t, r, [800.0, 1500.0, 600.0], 1500.0)
    for i, T in enumerate((800.0, 1500.0, 600.0)):
        a, b = wh.bartz_stations(c, t, r, [T] * 3, 1500.0)
        assert (h[i], q[i]) == (a[i], b[i])

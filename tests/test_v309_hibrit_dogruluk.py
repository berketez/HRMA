"""3.0.9 HİBRİT DOĞRULUK — kök neden araştırmasının bekçileri.

Ölçütler kodun bugünkü çıktısından değil; makalede BASILI sayılardan, kapalı
form çözümden ve kaynağın kendi denkleminden alınır
(tools/hibrit_dogruluk/KABUL_OLCUTU.md). Motor koşusu yoktur; hızlıdır.
"""

import json
import math
import pathlib
import sys

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "hibrit_dogruluk"
if not TOOL.is_dir():
    pytest.skip("araştırma aracı bu dağıtımda yok", allow_module_level=True)
sys.path.insert(0, str(TOOL))

import ayristirma as ay  # noqa: E402
import kayit_denetimi as kd  # noqa: E402
import sekiller  # noqa: E402
import yasa_sinavi as ys  # noqa: E402
from kaynaklar import (DORAN_2007_HTPB_N2O, REZAEI_2018_EQ10,  # noqa: E402
                       product_law)

from hrma.validation.experiment_db import load_records  # noqa: E402


@pytest.fixture(scope="module")
def records():
    return {r["test_id"]: r for r in load_records()}


@pytest.fixture(scope="module")
def curves():
    return json.loads((TOOL / "sekil_noktalari.json").read_text(encoding="utf-8"))


# --- K1: katsayının kaynağı ---------------------------------------------------

def test_digitization_reproduces_the_printed_equation(curves):
    """Kâhin: Rezaei Eş. 10 makalede basılı; aynı şekilden okunan eğri ona uyar."""
    pts = curves["fig11"]["curves"]["present_eq10"]
    assert len(pts) > 50
    assert sekiller.max_deviation_pct(pts, REZAEI_2018_EQ10) < 1.0


def test_digitized_cea_curve_matches_printed_value(curves):
    """Kâhin: Tablo 2, test 26 — O/F 3,78 için kuramsal c* 1562 m/s basılı."""
    p = np.asarray(curves["fig13"]["cea_c_star"])
    assert np.interp(3.78, p[:, 0], p[:, 1]) == pytest.approx(1562.0, rel=5e-3)


def test_doran_pair_is_the_curve_drawn_for_doran(curves):
    pts = curves["fig11"]["curves"]["doran2007"]
    assert sekiller.max_deviation_pct(pts, DORAN_2007_HTPB_N2O) < 2.0
    a, n = sekiller.fit_power_law(pts)
    assert a == pytest.approx(0.417, rel=0.01)
    assert n == pytest.approx(0.347, abs=0.005)


def test_old_product_pair_is_not_the_cited_curve(curves):
    """Eski çift (0,132 / 0,555) atıf verdiği eğriden %10'dan çok sapar.

    Sayılar burada açık yazılıdır: ürün düzeltildiğinde de bulgu kayıtlı kalır.
    """
    p = np.asarray(curves["fig11"]["curves"]["doran2007"])
    ratio = 0.132 * p[:, 0] ** 0.555 / p[:, 1]
    assert ratio.max() < 0.70 and ratio.min() < 0.50


def test_second_source_unit_consistency():
    """Hokkaido JPP makalesi Doran HDPE'yi SI akıyla 0,116 / 0,33 diye aktarır;
    arama özetindeki 0,248 / 0,331 (g/cm²·s) aynı sayıdır (10^-n çevrimi)."""
    assert 0.248 * 10 ** -0.331 == pytest.approx(0.116, rel=0.01)
    # Aynı çevrim HTPB satırında: 0,417 -> 0,1876 (Wikipedia tablosu, SI).
    assert DORAN_2007_HTPB_N2O.a_si * 1e3 == pytest.approx(0.1876, rel=1e-3)


# --- K2: bağımsız kampanyalar -------------------------------------------------

def test_doran_pair_on_held_out_campaigns(records):
    pts = [p for p in ys.regression_points("htpb", ("n2o",)) if p["valid"]]
    held = {c: v for c, v in ys.by_campaign(pts, DORAN_2007_HTPB_N2O).items()
            if c != "rezaei2018"}
    assert set(held) == {"carmicino2013", "heydari2017"}
    assert held["carmicino2013"]["n"] == 16
    old = 0.132, 0.555
    for camp, s in held.items():
        assert abs(s["bias_pct"]) <= 20.0
        old_medape = np.median([
            abs(old[0] * p["gox_gpcm2s"] ** old[1] / p["rate_mmps"] - 1) * 100
            for p in pts if p["campaign"] == camp])
        assert s["medape_pct"] <= 0.5 * old_medape


# --- K8 ve motor kâhini ---------------------------------------------------------

def test_closed_form_mean_rate_against_numerical_integration():
    """Kapalı form, bağımsız RK4 ile yerel akı yasasının integraline eşittir."""
    law, mdot, d0, t = product_law("paraffin"), 4.4, 0.1138, 8.45
    exact, d1 = ay.mean_rate_closed_form(mdot, d0, t, law.a_si, law.n)

    def slope(d):
        return 2.0 * law.a_si * (4.0 * mdot / (math.pi * d * d)) ** law.n

    d, h = d0, t / 2000
    for _ in range(2000):
        k1 = slope(d)
        k2 = slope(d + 0.5 * h * k1)
        k3 = slope(d + 0.5 * h * k2)
        k4 = slope(d + h * k3)
        d += h / 6.0 * (k1 + 2 * k2 + 2 * k3 + k4)
    assert d1 == pytest.approx(d, rel=1e-9)
    assert exact == pytest.approx((d - d0) / (2 * t), rel=1e-8)


def test_stored_engine_rates_follow_the_closed_form():
    stored = json.loads((TOOL / "olcum" / "ayristirma.json").read_text("utf-8"))
    flux = stored["flux_definition"]
    assert flux["engine_vs_closed_form_max_rel"] < 5e-3
    assert flux["local_vs_average_diameter_pct"]["max_abs"] < 2.0


# --- Kayıt denetimi -------------------------------------------------------------

def _raw_rezaei(records):
    """Düzeltme ürüne girse de ham (makaledeki) değerlerle çalışır."""
    out = []
    for r in records.values():
        if "rezaei2018" not in r["test_id"]:
            continue
        r = json.loads(json.dumps(r))
        r["geometry"]["throat_diameter_mm"] = 8.9
        out.append(r)
    return out


def test_rezaei_pressure_is_gauge(records):
    """Eş. 4: x = c*·ṁ/At − Pc her testte aynı atmosfer basıncıdır, 0 değil."""
    res = kd.rezaei_resolution(_raw_rezaei(records))
    assert res["n"] >= 30
    assert 0.80 < res["ambient_bar"] < 1.013
    # Pc iki, c* dört basamakla basılı: tek testin yuvarlama payı ~0,02 bar.
    assert res["ambient_sd_bar"] < 0.02
    assert res["tests"]["hyb-rezaei2018-htpb-n2o-t26"]["throat_mm"] == 8.9
    assert res["tests"]["hyb-rezaei2018-htpb-n2o-t65"]["throat_mm"] == 9.0


def test_same_identity_closes_to_zero_for_an_absolute_pressure_source(records):
    """Karşı sınav: Cardillo basıncı mutlak verir; aynı kimlik orada 0'a kapanır."""
    offs = []
    for r in records.values():
        meas = r.get("measured") or {}
        if "cardillo2023" not in r["test_id"] or not meas.get("c_star_mps"):
            continue
        if (r.get("anomaly") or {}).get("flag"):
            continue
        d0 = r["geometry"]["throat_diameter_initial_mm"]
        d1 = meas.get("throat_diameter_final_mm") or d0
        mdot = r["inputs"]["mdot_ox_gps"] / 1e3 * (1 + 1 / meas["of_ratio"])
        area = math.pi / 8 * (d0 ** 2 + d1 ** 2) * 1e-6
        offs.append(meas["c_star_mps"] * mdot / area / 1e5
                    - meas["chamber_pressure_avg_bar"])
    assert len(offs) >= 8
    assert max(abs(v) for v in offs) < 0.15


def test_carmicino_throat_resolves_to_a_nozzle_named_in_the_paper(records):
    n = 0
    for tid, r in records.items():
        if "carmicino2013-htpb-n2ogas-02kn" in tid:
            assert kd.carmicino_throat_mm(r) == pytest.approx(9.6, rel=0.03)
            n += 1
    assert n == 9


def test_port_diameter_identity_recovers_known_ports(records):
    """D_0 = √(4ṁ/πḠ) − r̄·t, başlangıç çapı BİLİNEN kampanyalarda sınanır."""
    import motor_olcumu as mo
    errs = []
    for r in records.values():
        if r["motor_type"] != "hybrid" or (r.get("anomaly") or {}).get("flag"):
            continue
        si = mo._si(r)
        if not all(k in si for k in ("mdot_ox", "burn_time",
                                     "port_diameter_initial")):
            continue
        if not (si.get("gox") or si.get("gox_avg")):
            continue
        if not (si.get("regression_rate") or si.get("regression_rate_avg")):
            continue
        errs.append(kd.initial_port_from_flux(si)
                    / si["port_diameter_initial"] - 1.0)
    assert len(errs) >= 60
    assert abs(np.mean(errs)) < 0.01 and max(map(abs, errs)) < 0.06


# --- Oda basıncı ayrıştırması ----------------------------------------------------

def test_pressure_decomposition_closes():
    stored = json.loads((TOOL / "olcum" / "ayristirma.json").read_text("utf-8"))
    terms = stored["pressure_terms"]
    assert abs(terms["rezaei2018"]["residual_pct"]) < 0.5
    assert abs(terms["carmicino2013"]["residual_pct"]) < 1.5


def test_mean_area_ratio_against_quadrature():
    s = np.linspace(0.0, 1.0, 20001)
    r0, rate, t = 20.0, 0.2, 8.0
    num = np.trapezoid((1 + rate * t * s / r0) ** 2, s) if hasattr(
        np, "trapezoid") else np.trapz((1 + rate * t * s / r0) ** 2, s)
    assert ay.mean_area_ratio(rate, t, 2 * r0) == pytest.approx(num, rel=1e-8)

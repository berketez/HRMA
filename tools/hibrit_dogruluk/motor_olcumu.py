"""Hibrit kayıtları ürünün KENDİ adaptörüyle koşar; adayları tek tek açar.

Ürün koduna dokunmaz: aday ya kaydın kopyasına yazılır (geometri/girdi) ya da
süreç içinde geçici olarak takılır. Koşu parçalıdır (varsayılan 50 s bütçe);
aynı komut yeniden verilince kaldığı kayıttan sürer.

    python tools/hibrit_dogruluk/motor_olcumu.py taban
    python tools/hibrit_dogruluk/motor_olcumu.py --liste
"""

from __future__ import annotations

import contextlib
import copy
import json
import math
import pathlib
import sys
import time
import warnings

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (str(ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import kayit_denetimi as kd  # noqa: E402
from kaynaklar import DORAN_2007_HTPB_N2O  # noqa: E402

OUT_DIR = HERE / "olcum"

#: Karabeyoglu 2003 (AIAA 2003-1162) Ek, Eş. A7 sonrası: lüle C_d = 0,99.
KARABEYOGLU_NOZZLE_CD = 0.99

def _si(record):
    from hrma.validation import record_adapters as ra
    out = {}
    for block in ("inputs", "geometry", "measured"):
        for k, v in ra.convert_block(record.get(block))["si"].items():
            out.setdefault(k, v)
    return out


def throat_diameter_m(record):
    si = _si(record)
    if "throat_diameter" in si:
        return si["throat_diameter"]
    if "throat_diameter_initial" in si:
        return si["throat_diameter_initial"]
    return math.sqrt(4.0 * si["throat_area"] / math.pi)


def mean_throat_area_ratio(record, c_star_model=None):
    """Ölçümden ÇIKARILAN Ā_t/A_t0 (yalnız ayrıştırma terimi, tahmin değil).

    Rezaei Eş. 4: c* = ∫Pc·At dt/(mo+mf)            → Ā_t = c*·ṁ/Pc
    Karabeyoglu Eş. A7: η·c*_th = ∫Pc dt·Cd·Ā_n/m   → Ā_n = η·c*_th·ṁ/(Cd·Pc)
    """
    si = _si(record)
    mdot = si["mdot_ox"] * (1.0 + 1.0 / si["of_ratio"])
    area0 = math.pi / 4.0 * throat_diameter_m(record) ** 2
    pc = si["chamber_pressure"]
    if "c_star" in si:
        return si["c_star"] * mdot / (pc * area0)
    eta = (record.get("measured") or {}).get("c_star_efficiency")
    if eta is None or c_star_model is None:
        return None
    return eta * c_star_model * mdot / (KARABEYOGLU_NOZZLE_CD * pc * area0)


# --- Varyantlar --------------------------------------------------------------

def _resolution():
    from hrma.validation.experiment_db import load_records
    if not hasattr(_resolution, "cache"):
        _resolution.cache = kd.rezaei_resolution(
            [r for r in load_records() if "rezaei2018" in r["test_id"]])
    return _resolution.cache


def _rezaei_only(*fields):
    """Düzeltilmiş Rezaei kaydından yalnız istenen alanları taşıyan işlev."""
    def edit(record):
        if "rezaei2018" not in record["test_id"]:
            return record
        full = kd.corrected_rezaei(record, _resolution())
        for block, key in fields:
            record[block][key] = full[block][key]
        return record
    return edit


_GAUGE = ("measured", "chamber_pressure_bar")
_THROAT = ("geometry", "throat_diameter_mm")
_EXIT = ("geometry", "expansion_ratio")
_AMBIENT = ("inputs", "ambient_pressure_bar")
_CSTAR = ("measured", "c_star_mps")
_ALL_RECORD = (_GAUGE, _THROAT, _EXIT, _AMBIENT, _CSTAR)


def _carmicino(record):
    return kd.runnable_carmicino(record)


def _cardillo(record):
    return kd.runnable_cardillo(record)


@contextlib.contextmanager
def _htpb_doran():
    from hrma.data.propellant_database import HYBRID_REGRESSION_COEFFICIENTS as tab
    old = dict(tab["htpb"])
    tab["htpb"].update(a=DORAN_2007_HTPB_N2O.a_si, n=DORAN_2007_HTPB_N2O.n)
    try:
        yield
    finally:
        tab["htpb"].clear()
        tab["htpb"].update(old)


@contextlib.contextmanager
def _engine_kwargs(**extra):
    """Adaptörün kurduğu motora ek/ezen kurucu argümanı geçirir."""
    import hrma.engines.hybrid_rocket_engine as eng
    original = eng.HybridRocketEngine

    class _Wrapped(original):
        def __init__(self, *a, **kw):
            kw.update(extra)
            super().__init__(*a, **kw)

    eng.HybridRocketEngine = _Wrapped
    try:
        yield
    finally:
        eng.HybridRocketEngine = original


def _product_efficiency():
    """Ürün formunun N2O/HTPB varsayılan η_c*'ı (Heydari + Carmicino ortancası).

    Doğrulama adaptörü η = 1 koşar; bu varyant kullanıcının formdan aldığı
    sonucu ölçer. Sabit Rezaei'den TÜRETİLMEDİĞİ için sınav bağımsızdır.
    """
    from hrma.engines.hybrid_rocket_engine import HYBRID_ETA_C_STAR_MEASURED
    return _engine_kwargs(
        eta_c_star=HYBRID_ETA_C_STAR_MEASURED[("n2o", "htpb")]["eta_c_star"])


@contextlib.contextmanager
def _unit_discharge():
    import hrma.engines.hybrid_rocket_engine as eng
    old = eng.THROAT_DISCHARGE_COEFFICIENT
    eng.THROAT_DISCHARGE_COEFFICIENT = 1.0
    try:
        yield
    finally:
        eng.THROAT_DISCHARGE_COEFFICIENT = old


def _none():
    return contextlib.nullcontext()


@contextlib.contextmanager
def _both(first, second):
    with first, second:
        yield


#: ad -> (kayıt düzenleyici, süreç içi takma, yalnız bu kampanyalar)
VARIANTS = {
    "taban": (None, _none, None),
    "htpb_doran": (None, _htpb_doran, ("rezaei2018", "heydari2017")),
    "eps_rezaei": (_rezaei_only(_EXIT), _none, ("rezaei2018",)),
    "eps_ortam_rezaei": (_rezaei_only(_EXIT, _AMBIENT), _none, ("rezaei2018",)),
    "kayit_rezaei": (_rezaei_only(*_ALL_RECORD), _none, ("rezaei2018",)),
    "toplam_aki": (None, lambda: _engine_kwargs(flux_mode="total"), None),
    "cd_bir": (None, _unit_discharge, None),
    "oneri": (_rezaei_only(*_ALL_RECORD), _htpb_doran, None),
    "urun_verimi": (_rezaei_only(*_ALL_RECORD), _product_efficiency,
                    ("rezaei2018",)),
    # Bağımsız ikinci HTPB/N2O kampanyası: yürütücü bugün koşamıyor (boğaz boş).
    "carmicino_taban": (_carmicino, lambda: _engine_kwargs(oxidizer_phase="gas"),
                        ("carmicino2013-htpb",)),
    "carmicino_oneri": (_carmicino, lambda: _both(_htpb_doran(),
                                                  _engine_kwargs(oxidizer_phase="gas")),
                        ("carmicino2013-htpb",)),
    # Bağımsız parafin/GOX kampanyası: port çapı akı tanımından çıkarılır.
    "cardillo": (_cardillo, _none, ("cardillo2023",)),
}


def scoreable(record):
    """Yürütücünün 'insufficient' demediği hibrit kayıtlar (motor koşmadan)."""
    from hrma.validation import record_adapters as ra
    if record["motor_type"] != "hybrid":
        return False
    if record.get("record_type", "static_fire") not in ra.FULL_RUN_RECORD_TYPES:
        return False
    inp = ra.convert_block(record.get("inputs"))["si"]
    geo = ra.convert_block(record.get("geometry"))["si"]
    meas = ra.convert_block(record.get("measured"))["si"]
    has = lambda k: k in inp or k in meas  # noqa: E731
    return (all(has(k) for k in ("mdot_ox", "burn_time", "of_ratio"))
            and "port_diameter_initial" in geo
            and any(k in geo for k in ("throat_diameter", "throat_diameter_initial",
                                       "throat_area"))
            and (record.get("propellants") or {}).get("hrma_fuel_key") is not None)


def run(variant, budget_s=50.0):
    from hrma.validation import correlation_runner as cr
    from hrma.validation import record_adapters as ra
    from hrma.validation.experiment_db import load_records

    edit, patch, campaigns = VARIANTS[variant]
    OUT_DIR.mkdir(exist_ok=True)
    path = OUT_DIR / f"{variant}.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    todo = []
    for rec in load_records():
        if (rec["motor_type"] != "hybrid" or rec["test_id"] in done
                or (campaigns and not any(c in rec["test_id"] for c in campaigns))):
            continue
        work = copy.deepcopy(rec)
        work = edit(work) if edit else work
        if work is not None and scoreable(work):
            todo.append(work)
    t0 = time.perf_counter()
    with patch(), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for rec in todo:
            if time.perf_counter() - t0 > budget_s:
                break
            res = ra.adapt_record(rec)
            scores = cr._score_adapter_result(
                res, cr._measurement_uncertainty_map(rec))
            done[rec["test_id"]] = {
                "status": res["status"],
                "anomaly": bool((rec.get("anomaly") or {}).get("flag")),
                "in_scope": (rec.get("model_scope") or {}).get("in_scope", True),
                "confidence": rec["source"]["confidence"],
                "converged": (res.get("convergence") or {}).get("converged"),
                "predictions": res["predictions"],
                "scores": {q: s for q, s in scores.items()
                           if s.get("status") == "scored"},
            }
    path.write_text(json.dumps(done, indent=1, sort_keys=True) + "\n",
                    encoding="utf-8")
    left = len(todo) - sum(1 for r in todo if r["test_id"] in done)
    print(f"{variant}: {len(done)} tamam, {left} kaldı, "
          f"{time.perf_counter() - t0:.0f} s")
    return left


def load(variant):
    return json.loads((OUT_DIR / f"{variant}.json").read_text(encoding="utf-8"))


def cell(results, quantity, campaign=None):
    """Ana katman hücresi: anomali ve kapsam dışı hariç, high+medium güven."""
    return {tid: r["scores"][quantity] for tid, r in sorted(results.items())
            if quantity in r["scores"] and not r["anomaly"] and r["in_scope"]
            and r["confidence"] in ("high", "medium")
            and (campaign is None or campaign in tid)}


if __name__ == "__main__":
    if "--liste" in sys.argv:
        print("\n".join(VARIANTS))
    else:
        for name in sys.argv[1:]:
            run(name)

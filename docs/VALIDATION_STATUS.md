# HRMA: Validation Status & Known Limitations

*Last updated: 2026-12-23. This document states what HRMA has been verified
against, where it is reliable, and where it is not. HRMA is a **preliminary-design
and analysis tool**, not a flight-qualification tool.*

**Provenance of the machine-generated block.** The table between the
`AUTO-CORRELATION` markers below was generated on
**<!--s:kor_tarih-->2026-12-25<!--/s-->** by
`python3 -m hrma.validation.status_report` from the experiment database with
content hash `<!--s:kor_ozet-->09be489db572<!--/s-->…`; commit
`<!--s:kor_commit-->5d655a569bddca73647155fa5749645feb04a624<!--/s-->` carries it.
The guard test
`tests/test_faz4_yayin_kapisi.py::test_otomatik_blok_bugunku_kodun_urettigiyle_ayni`
re-runs the correlation and fails if the block is not what the current code
produces. The other counts in this document come from the code as well
(`python3 tools/belge_sayilari.py`); neither is edited by hand.

What changed against the block published with v3.0.7: six more NASA BATES static
firings are in the database (220 → 226 records), and the action time of the BATES
motors is scored (in-sample: its tail parameter comes from the same firings). The
hybrid and liquid rows are unchanged.

## 2026-12-23: HTPB regression-rate pair corrected (3.1.0)

Up to v3.0.7 HRMA under-predicted the regression rate of the published HTPB/N₂O
firings by about half, and this document explained that as a model limit
(radiation and small-motor effects) and as batch scatter. **That diagnosis was
wrong.** The pair in the code, r = 0.132·G^0.555 (mm/s, G in g/cm²·s), was not
the pair of the source it cited (Doran et al., AIAA 2007-5352). Rezaei et al.
(*Scientia Iranica* B 25(1), 2018, Fig. 11) plot that curve; digitizing it gives
0.4165·G^0.3470, and the published secondary value is 0.417·G^0.347. The old pair
lies 32–54 % below the curve. The original paper was not read.

Measured on the firings, without fitting any coefficient to them:

| Data set | n | 0.132·G^0.555: bias / median abs. error | 0.417·G^0.347: bias / median abs. error |
|---|---|---|---|
| 46 pure HTPB/N₂O firings, reported mean flux | 46 | −47.6 % / 49.4 % | +6.4 % / 6.3 % |
| Rezaei 2018, motor level | 18 | −48.7 % / 49.3 % | +1.1 % / 4.7 % |
| Carmicino 2013, motor level, held out of the choice | 16 | −33.7 % / 34.8 % | +6.8 % / 7.8 % |

HRMA 3.1.0 uses the new pair. The pair in this source tree is
r = <!--s:htpb_a-->0.417<!--/s-->·G^<!--s:htpb_n-->0.347<!--/s-->. A project saved
with the old pair keeps it and its old result, and HRMA says so when it computes.

**HTPB with oxygen** uses its own published pair since 3.1.0: r = 0.146·G^0.681,
38–302 kg/m²·s (Zilliac & Karabeyoglu, AIAA 2006-4504, Table 2; Sutton & Biblarz
9th ed., Eq. 16-6). It is a fit to 16 firings with gaseous oxygen in a 2-inch
motor. None of the ten LOX/HTPB records in the database carries both a flux and a
regression rate, so the pair is **not validated** here. At 100 kg/m²·s other
published HTPB/oxygen fits give rates from 47 % lower (an 11-inch motor) to 46 %
higher (three small-motor firings).

The same review found four errors in the Rezaei records: the chamber pressure is
gauge pressure (it was read as absolute), the throat is 9.0 mm in the later tests,
the c\* of test 67 is 1587 m/s, and the nozzle exit diameter given in the paper was
missing. With them corrected, the chamber-pressure bias of that campaign goes from
+3.7 % to −0.4 %.

**What stays open.**

- Single tests still scatter from −16 % to +32 %, and the pair has been tested
  only up to 259 kg/m²·s; `a·G^n` carries no pressure.
- Two published HTPB/N₂O fits (Lohner 2006, Whitmore 2020) lie near half of this
  curve at 100 kg/m²·s. All three campaigns in the database support the new pair;
  the reason for the lower group is not known.
- The chamber-pressure residual is combustion efficiency. It differs by campaign
  and predicting it from the other campaigns misses by −17 % to +21 %.
- The Isp residual of the Rezaei campaign (+5.9 %) has no identified cause.

## 2026-07-18: Correlation-driven physics review (v2.5.0)

The first full correlation run against the 136-record real-experiment database
exposed four defects; all were fixed as **literature-backed constant/physics
corrections** (never by feeding measured values back into the model):

- **critical: 'gox' oxidizer was not handled at all.** The oxidizer dispatch
  in `combustion_analysis` only knew n2o/lox/h2o2/air; gaseous-oxygen records
  ran an **oxygen-free** equilibrium (c\* ≈ 2530 m/s, non-physical). Fixed by
  adding the gox/o2 branch (O₂, ΔHf=0 at 298 K); paraffin/GOX c\* is now
  ~1822 m/s (within ~1 % of CEA). Unknown fuel/oxidizer keys now raise instead
  of silently producing garbage, and the correlation runner captures engine
  warnings per record.
- **major: HTPB heat of formation was wrong** (−125 kJ/mol "estimated"
  ≈ −2.31 MJ/kg vs the CEA R-45 card's +0.05 MJ/kg). This under-predicted T_c
  by ~300 K in the fuel-rich region the experiments actually live in
  (O/F 2.9–4.6), the root cause of the previous −6.2 % hybrid c\* bias.
  Paraffin ΔHf was also moved to the NIST n-dodecane(l) value.
- **major: solid strand burn rates used a generic default a–n for every
  propellant**, and the coefficient's origin is MPa-based while the engine
  evaluates in bar (a one-sided ×2.24 inflation; the old +83.8 % cell).
  Published Nakka KNDX/KNSB piecewise regime fits now live in a central
  `hrma/data/burn_rate_db.py` (explicit units, source, and
  `fit_source_records`) and the strand adapter uses them.
- **minor: regression-rate flux basis.** HRMA's hybrid a–n coefficients are
  G_ox-based literature fits; the validation adapter evaluated them against
  G_total, stacking a (1+1/OF)^n factor. The validation layer now runs
  `flux_mode='ox'` (the design path is unchanged).

**Notes on the table of that date (read before quoting numbers):**

- The **hybrid isp cell got *worse* on paper (+1.8 % → +9.6 %) and this
  is correct**: the old +1.8 % was two errors cancelling (c\* deficit × ideal-CF
  excess). With c\* fixed, the ideal-CF optimism is visible. HRMA predicts
  *theoretical* performance; the residual is consistent with un-modelled nozzle
  losses and delivered efficiency (records carry no nozzle geometry to do
  better without guessing). *(2026-07-27, F022: the matching `thrust` cell was
  removed from the main table rather than reported alongside isp. thrust =
  ṁ\_record · g₀ · Isp\_model, so its error was an algebraic copy of the isp
  error — |isp\_err − thrust\_err| ≤ 0.055 percentage points across the 18
  shared tests — and counting it separately inflated one comparison into two
  apparently independent cells. `test_correlation_guards.py` now fails if the
  cell reappears.)*
- The **solid burn_rate cell (0.5 % medAPE) is in-sample**: the regime
  coefficients are the source author's own least-squares fits of the same 27
  strand points. It validates data entry + the piecewise implementation, not
  independent prediction (mechanically traceable via `fit_source_records`).
- The **hybrid chamber_pressure residual (+16.8 %)** is the theoretical-c\*
  chain: measured η_c\* (0.77–0.90 in the GOX campaign) is deliberately *not*
  fed back (circularity ban). The worst main-layer test is the throttling test
  4Thr-1, run with a steady-state average-ṁ model (tagged `off_nominal`).
- The **hybrid regression_rate cell** hides two populations: Karabeyoglu
  paraffin/GOX (n = 17), which sits on its own published law, and Rezaei HTPB/N₂O
  (n = 18), which was under-predicted by about half. *The explanation given here
  in July 2026 — a model limit at low flux — was withdrawn on 2026-12-23; see the
  section above.*
- One record (`...t4l-12`) was anomaly-flagged after the source PDF was
  re-checked: the paper's own Table 2 port diameter contradicts its own
  G columns and the grain OD (physically impossible chain). The published
  value was kept, the record quarantined; data is never "corrected" by guess.
- Guard tests (`tests/test_correlation_guards.py`) freeze this table's
  baseline per cell (×1.25 degradation gate, absolute ceilings where approved,
  over-improvement warnings against circularity) keyed to the DB content hash.

## 2026-07-16: Leckner gas-emissivity radiation model

The chamber radiative heat-flux term no longer treats the combustion gas as
a black body. The gas emissivity is now computed from the **Leckner (1972)
H₂O/CO₂ total-emissivity correlations** (partial pressures × mean beam
length, with the pressure-overlap correction), so
q_rad = ε_gas·σ·(T_aw⁴ − T_w⁴) uses a physically realistic ε_gas well below
1 instead of the previous black-body assumption.

**Conservatism note: the direction changed.** The old black-body term
systematically *over-predicted* the radiative load (conservative for wall
heating and thermal-protection sizing). The Leckner model is more accurate
but *less* conservative on the radiation component: thermal margins that
previously hid behind the inflated radiation term should be re-checked.
Convective (Bartz) flux, which dominates at the throat, is unchanged, as is
its ±20–30 % band.

## 2026-07-12 independent formula audit

Four independent expert review passes re-derived every physics formula in the
combustion, nozzle, regression, internal-ballistics, heat-transfer, structural,
trajectory, solid, and liquid modules against primary literature (Sutton &
Biblarz 9th ed., NASA RP-1311, Bartz 1957, NASA SP-8007, MMPDS, USSA 1976) with
independent numerical re-implementation. Outcome: **all core formulas confirmed
correct** (c\* to 12 digits, Bartz viscosity constant to 0.01 %, SP-8007
knockdown exact, ISA layers exact). Defects found and **fixed** the same day:

- **critical**: liquid nozzle expansion-ratio solver was inert (a NameError
  swallowed by a bare `except` froze ε at the fsolve seed 20 for every
  altitude); replaced with the closed-form isentropic solution. Delivered Isp
  was unaffected (CEA-anchored); reported geometry/CAD was wrong.
- **major**: solid BATES model reported n segments but burned a monolithic
  grain (chamber pressure climbed 3.4× over rating); burn area now uses the
  same segment count as the reported grain design.
- **major**: solid motor reported three inconsistent expansion ratios
  (hardcoded 8 / computed 5.9 / hardcoded 40); single source now.
- **major**: empirical flame-temperature fallback was mixture-ratio-blind
  (fake Isp peaks in the fuel-rich corner when Cantera equilibrium fails);
  now scales with equivalence ratio derived from the oxygen balance.
- **major**: structural thermal model stacked two contradictory worst cases
  (hot-soak derating + full cold gradient), collapsing every hot motor to
  SF≈0.1; now evaluates the two physically consistent scenarios separately
  and reports the governing one.
- minor: thick-wall von Mises now includes the radial stress term; solid
  temperature coefficients un-dead-coded; liquid peak heat flux reported at
  the throat; trajectory load factor is now the vector |a|; regression
  fixed-point non-convergence warns instead of failing silently.

## New physics layers (2026-07-12)

| Module | Scope | Verification anchors |
|---|---|---|
| `tank_blowdown` | Self-pressurizing N₂O equilibrium two-phase blowdown (CoolProp/Span-Wagner + embedded table) | Psat(293 K)=50.5 bar vs NIST; independent CoolProp U-V flash agrees within 1 K; mass/volume conservation to machine tolerance |
| `transient_ballistics` | Time-resolved Pc(t), F(t); regulated or blowdown feed; SP-8089 ΔP stability guards; real thrust curve exported to OpenRocket `.eng` | t=0 matches design point; quasi-steady identity Pc·Cd·At = ṁ·c\* at every step; blowdown decay physical (tank cools ~19 K/10 s) |
| `six_dof_trajectory` | 6-DOF rigid body: quaternion attitude, Barrowman CN_α/CP, weathercocking, static margin, wind | Barrowman terms match hand calculation to 1e-12; apogee matches independent planar integration within 5 %; weathercocks into wind; drag-free energy conservation |

## Verification vs. Validation (AIAA G-077 / NASA-STD-7009 terminology)

- **Verification** (is the math right?): HRMA's thermochemistry is cross-checked
  against NASA CEA (via RocketCEA) and the gas-dynamics against closed-form
  Sutton & Biblarz relations. This is **code-to-code verification**.
- **Validation** (does it predict reality?): compared against published
  static-fire / flight data where available. This is partial and ongoing.

## What is verified (code-to-code, strong)

| Area | Result |
|---|---|
| Hybrid combustion c\*, Tc, Isp | Measured 2026-10-21 against NASA CEA (RocketCEA, same propellant definitions) at 78 points: N2O/HTPB O/F 1.5–8 at 10/20/40 bar (ε 4 and 15) plus spot points for LOX/HTPB, LOX/paraffin, N2O/paraffin, N2O/PE, N2O/PMMA and H2O2/HTPB. Largest deviation **0.10 %** in Tc and **0.04 %** in c\* and vacuum Isp, including the fuel-rich side where solid carbon C(gr) forms (part of the equilibrium since v3.0.1). Not every supported pair has been swept. Real Cantera equilibrium; a fallback to the empirical envelope (e.g. below O/F ≈ 0.5) is declared in the result. |
| Liquid c\* | Liquid thermochemistry *is* NASA CEA (RocketCEA), so agreement with CEA is by construction, not an independent check; the independent evidence is the published-engine correlation below. |
| Nozzle CF / isentropic flow | Matches Sutton Eq. 3-30 and CEA rocket-mode to ~0.03 %. |
| Solid propellant c\*, Tc | For the APCP sets, KNDX, KNSB, KNSU and black powder the catalogue values are computed with NASA CEA, so agreement with CEA is by construction. PBAN, KNER, catalysed AP and double-base values come from published tables or generic data (source on each record). The independent evidence is the static-firing correlation below. |
| Test suite | <!--s:test_islevi taban=1000-->26,000+<!--/s--> test functions in <!--s:test_dosyasi taban=100-->1,400+<!--/s--> files (pytest; cases multiplied by parameters are not counted). |
| Export round-trips (2026-07-13) | DXF re-read via ezdxf (layers + >30-pt contour), STEP re-imported via build123d (ISO-10303), drawing PDF ≥3 pages, injector STL volume check proves orifices are drilled; fake-STL fallbacks removed (errors now raise). |

## What is validated against real data (partial)

The table below is the evidence: <!--s:dogrulama_kaydi-->226<!--/s--> records from
published firings and engine data, <!--s:kor_skorlu-->102<!--/s--> of them scored.
Three readings of it:

- **Liquid vacuum Isp** (<!--s:kor:liquid/isp_vac/main:n-->14<!--/s--> engines):
  median absolute error <!--s:kor:liquid/isp_vac/main:medape-->0.8<!--/s--> %, given the
  published chamber pressure, mixture ratio and expansion ratio.
- **Solid Isp** (NASA BATES firings, two propellant families):
  <!--s:kor:solid[an_ap_al_htpb]/isp/main:bias-->+5.0<!--/s--> % (n = <!--s:kor:solid[an_ap_al_htpb]/isp/main:n-->4<!--/s-->) and
  <!--s:kor:solid[an_hmx_ap_al_htpb]/isp/main:bias-->+6.6<!--/s--> % (n = <!--s:kor:solid[an_hmx_ap_al_htpb]/isp/main:n-->6<!--/s-->)
  above the measured value.
- **Hybrid regression rate** (n = <!--s:kor:hybrid/regression_rate/main:n-->35<!--/s-->):
  bias <!--s:kor:hybrid/regression_rate/main:bias-->+0.7<!--/s--> %, computed with the
  HTPB pair <!--s:htpb_a-->0.417<!--/s-->·G^<!--s:htpb_n-->0.347<!--/s-->. Half of the
  records (paraffin) are the source data of their own fit.

## Automated correlation snapshot (real-experiment database)

The table below is produced from the git-tracked experiment database
(`hrma/data/validation_records/`) by the automated correlation runner
(`hrma/validation/correlation_runner.py`). Only the block between the
markers is machine-generated; the rest of this document remains hand-written.

<!-- AUTO-CORRELATION:BEGIN -->
*This block is auto-generated from the real-experiment correlation run; do not edit it by hand. Regenerate with `python3 -m hrma.validation.status_report`.*

- Generated: 2026-12-25 (runner v1, adapter v1)
- Experiment DB content hash: `09be489db5722e55b875a557b7754ecc2beb3aa81e9fe9a041a0c7836cda80bb`
- Records: 226 total, adapter ok 108 (with at least one scored quantity: 102), insufficient inputs 111, not supported (v1) 7, runner errors 0
- Signed error convention: (predicted - measured) / measured x 100. Outliers (modified z-score |0.6745*(error - median)/MAD| > 3.5) are flagged, never dropped; records excluded from the headline are aggregated in their own layer and the reason is kept distinct: `anomaly` means the EXPERIMENT is suspect (data quality), `out_of_scope` means HRMA's own declared model does not cover the configuration. An `out_of_scope` row is 'measured and withheld', not 'not measured'. Cells marked 'single observation' report the signed error only (with n=1 the scatter columns would repeat that one number). Dependence column: 'in-sample' entries are scored against the fit's own source data (an implementation check, not an independent validation); 'weak-evidence' entries carry a curator caveat; u_meas is the median reported measurement uncertainty.

| Motor | Quantity | Layer | N | Bias % | Median APE % | RMS % | Worst test | Dependence |
|---|---|---|---|---|---|---|---|---|
| hybrid | c_star | main | 18 | -2.4 | 3.5 | 3.9 | hyb-rezaei2018-htpb-n2o-t67 | u_meas~0.81% (n=18) |
| hybrid | chamber_pressure | main | 35 | +13.6 | 6.5 | 20.3 | hyb-karabeyoglu2003-paraffin-gox-t4thr-1 | u_meas~0.14% (n=18) |
| hybrid | isp | main | 18 | +5.9 | 5.9 | 7.4 | hyb-rezaei2018-htpb-n2o-t69 | u_meas~0.81% (n=18) |
| hybrid | port_diameter_final | main | 18 | +0.2 | 0.8 | 1.4 | hyb-rezaei2018-htpb-n2o-t43 | - |
| hybrid | regression_rate | main | 35 | +0.7 | 4.7 | 5.5 | hyb-karabeyoglu2003-paraffin-gox-t4thr-1 | 17/35 in-sample; u_meas~0.33% (n=18) |
| liquid | isp_sl | main | 4 | +1.8 | 1.6 | 2.1 | liq-rd180-atlas-spec | - |
| liquid | isp_vac | main | 14 | +0.6 | 0.8 | 2.1 | liq-vulcain21-2020-spec | - |
| liquid | thrust_vac | main | 4 | -0.3 | 0.3 | 0.7 | liq-rd0120-energia-spec | 4/4 weak-evidence |
| solid [an_ap_al_htpb] | action_time | main | 4 | -7.0 | 7.4 | 7.3 | sol-nasa1979-bates-e1484 | 4/4 in-sample |
| solid [an_hmx_ap_al_htpb] | action_time | main | 6 | -5.9 | 4.1 | 7.2 | sol-nasa1979-bates-e1490 | 6/6 in-sample |
| solid [sugar] | burn_rate | main | 27 | -0.4 | 0.5 | 2.0 | sol-nakka1999-knsb-p09 | 27/27 in-sample |
| solid [an_ap_al_htpb] | chamber_pressure_avg | main | 4 | +9.0 | 9.9 | 9.5 | sol-nasa1979-bates-e1453 | - |
| solid [an_hmx_ap_al_htpb] | chamber_pressure_avg | main | 6 | +9.5 | 10.3 | 12.5 | sol-nasa1979-bates-e1490 | - |
| solid [an_ap_al_htpb] | chamber_pressure_peak | main | 4 | +5.0 | 7.5 | 8.4 | sol-nasa1979-bates-e1453 | - |
| solid [an_hmx_ap_al_htpb] | chamber_pressure_peak | main | 6 | +6.0 | 6.7 | 10.9 | sol-nasa1979-bates-e1490 | - |
| solid [an_ap_al_htpb] | isp | main | 4 | +5.0 | 4.9 | 5.1 | sol-nasa1979-bates-e1453 | - |
| solid [an_hmx_ap_al_htpb] | isp | main | 6 | +6.6 | 7.3 | 6.9 | sol-nasa1979-bates-e1490 | - |
| solid [an_ap_al_htpb] | thrust_mean | main | 4 | +13.5 | 13.5 | 13.9 | sol-nasa1979-bates-e1484 | - |
| solid [an_hmx_ap_al_htpb] | thrust_mean | main | 6 | +13.8 | 13.7 | 14.9 | sol-nasa1979-bates-e1490 | - |
| solid [an_ap_al_htpb] | web_burn_time | main | 4 | -4.8 | 4.2 | 5.7 | sol-nasa1979-bates-e1484 | - |
| solid [an_hmx_ap_al_htpb] | web_burn_time | main | 6 | -4.2 | 3.6 | 5.0 | sol-nasa1979-bates-e1490 | - |
| solid [sugar] | isp (single observation) | low_confidence | 1 | +11.2 | - | - | sol-nakka2000-kappa-kdx002 | - |
| solid [sugar] | thrust_peak (single observation) | low_confidence | 1 | +4.4 | - | - | sol-nakka2000-kappa-kdx002 | - |
| solid [sugar] | web_burn_time_vs_action_time (single observation) | low_confidence | 1 | -14.1 | - | - | sol-nakka2000-kappa-kdx002 | - |
| hybrid | chamber_pressure | anomaly | 9 | +66.4 | 33.3 | 116.9 | hyb-karabeyoglu2003-paraffin-gox-t4f-2 | - |
| hybrid | regression_rate | anomaly | 9 | -4.9 | 14.7 | 20.1 | hyb-karabeyoglu2003-paraffin-gox-t4l-12 | - |
| hybrid | c_star | out_of_scope | 4 | +18.3 | 18.8 | 19.4 | hyb-heydari2017-htpb-n2o-s4a1-3 | - |
| hybrid | chamber_pressure | out_of_scope | 4 | +28.6 | 29.3 | 29.5 | hyb-heydari2017-htpb-n2o-s4a1-3 | - |
| hybrid | port_diameter_final | out_of_scope | 4 | -1.5 | 1.4 | 2.0 | hyb-heydari2017-htpb-n2o-s4a1-1 | - |
| hybrid | regression_rate | out_of_scope | 4 | -11.1 | 10.9 | 13.5 | hyb-heydari2017-htpb-n2o-s4a1-1 | - |
| hybrid | thrust | out_of_scope | 4 | +32.5 | 32.4 | 32.9 | hyb-heydari2017-htpb-n2o-s4a1-3 | - |
| solid [sugar] | chamber_pressure_avg (single observation) | out_of_scope | 1 | +23.9 | - | - | sol-nakka2000-kappa-ksb001 | - |
| solid [sugar] | isp | out_of_scope | 2 | +20.9 | 20.9 | 21.0 | sol-nakka2000-kappa-ksb001 | - |
| solid [sugar] | thrust_peak | out_of_scope | 2 | -15.3 | 15.3 | 15.4 | sol-nakka2000-kappa-ksb002 | - |
| solid [sugar] | web_burn_time_vs_action_time | out_of_scope | 2 | -20.4 | 20.4 | 20.5 | sol-nakka2000-kappa-ksb001 | - |
- Non-converged runs (flagged, kept): 17 scored quantities from 4 record(s): hyb-karabeyoglu2003-paraffin-gox-t4p-04, hyb-rezaei2018-htpb-n2o-t54, hyb-rezaei2018-htpb-n2o-t68, hyb-rezaei2018-htpb-n2o-t69
<!-- AUTO-CORRELATION:END -->

## New analyses in 3.1.0: evidence and open items

"In the program" means that the running application can reach the calculation; "not
yet" means that the module exists and passes its own tests, but no page or motor
result uses it. Neither word says that the result is validated: that is the next two
columns. The complete list, with the modules that are not connected yet, is in
[`docs/kapsam/ne-yapar.md`](kapsam/ne-yapar.md) (Turkish).

| Analysis | In the program | Compared with | Not met or open |
|---|---|---|---|
| 2D nozzle flow (inviscid, laminar, Spalart–Allmaras) | <!--s:bagli:hrma.cfd.steady-->yes<!--/s--> | Back–Massier–Gier wall pressure, largest difference 6.5 %; discharge coefficient of the 45°–15° nozzle, 0.0035 | Wall heat flux could not be validated and is not published; sonic point of the 45°–15° nozzle at 0.1596 (criterion 0.12–0.15) |
| 3D nozzle flow (full circumference or sector) | <!--s:bagli:hrma.cfd3d.run3d-->yes<!--/s--> | HRMA's own 2D solution: drawn only when mass flow, thrust and wall pressure agree | Wall pressure 1.04–1.09 % from the exact solution (criterion 0.5 %); internal shock 11 % off at pressure ratio 0.2; wall friction not validated |
| 3D stress and natural frequencies of selected parts | <!--s:bagli:hrma.fea3d.solve3d-->yes<!--/s--> | CalculiX on the same mesh, largest frequency difference 6.0e-4; closed-form thermal stress within 0.49 % | NAFEMS LE11 −2.5 % at 88 k degrees of freedom (criterion 2 %); bolt load share of a flange 57 % below the closed form; no vibration test data |
| Firing life of a cooled copper liner | <!--s:bagli:hrma.analysis.liner_life-->yes<!--/s--> | NASA cylinders and chambers in OFHC copper and NARloy-Z: conservative or within a factor of 2 | Over-predicts the life of Zr-Cu by a factor of 5; the lower end of the band carries that factor |
| Full engine CAD assembly | <!--s:bagli:hrma.export.assembly_full-->yes<!--/s--> | Interference check on three sample engines: 0 | Conical nozzle 1.6e-8 from the previous STEP (criterion 1e-9) |
| Reacting flow with detailed chemistry: the port of the hybrid engine and one test chamber, labelled "Preliminary study" | <!--s:bagli:hrma.chemistry.reader-->yes<!--/s--> | Single-element GCH₄/GOX chamber at 20 bar: 9 of 9 criteria locked in advance | Wall heat flux 1.66 times the measured value, pressure 2.9 % low; hybrid port not converged on the fine mesh, nor in 10 minutes for a port far from the sample engine. No regression rate is published from it |
| Dump cooling (dumped share of the fuel is an input) | <!--s:bagli:hrma.analysis.dump_cooling-->yes<!--/s--> | Energy balance 5e-15; closed-form limits for speed of sound and ideal gas | With hydrogen the peak wall temperature rises from 1769 to 2041 K as the share grows from 10 to 15 %, where a fall was expected; no flown engine could be compared |
| Parametric sweep, one or two variables, three engine types | <!--s:bagli:hrma.analysis.parametric_solid-->yes<!--/s--> | Every point is the engine's own calculation, bit-identical; effect of grain temperature on pressure within 0.59 % of the closed form | Points with a warning are not drawn |
| Start-up, shutdown, throttling | <!--s:bagli:hrma.analysis.engine_transient-->yes<!--/s--> | RL10 start with measured feed pressures | Low-frequency stability limit 32–63 % high at three of five test points |
| Design-space search from a mission | <!--s:bagli:hrma.design_space.explorer-->yes<!--/s--> | Every point found was recomputed with the engine itself | The search has not converged: it found 1772 kg where a manual design reached 629 kg |

## Known limitations

1. **No flight qualification.** Combustion instability, ignition transients,
   hard start and the delivered c\* efficiency (η_c\*) can only be determined by
   **static-fire testing**. HRMA narrows the design before the test.
2. **Hybrid regression rate: ±20–30 %** between laboratories and propellant
   batches. A coefficient measured on the user's own fuel replaces the catalogue
   value.
3. **Liquid Isp depends on the geometry that is known.** The correlation above uses
   the published expansion ratio. When it is not given, the program designs its own
   nozzle for the design ambient and the result is an estimate for that nozzle.
4. **Small solid motors are over-predicted.** The one small sugar motor in the
   database is <!--s:kor:solid[sugar]/isp/low_confidence:bias-->+11.2<!--/s--> % high in
   Isp; heat loss and residence time are not modelled. An earlier comparison with
   motors below about 75 mm showed larger gaps; it has not been repeated.
5. **Heat transfer is ±20–30 % (Bartz).** The wall temperature and the burn-through
   margin need thermocouple data from a test.
6. **Structural margins are not conservative for every part.** 3D analysis of the
   sample engines (December 2026) found the plain injector plate on the safe side
   (stress 17–38 % lower), but not the regeneratively cooled copper liner: the closed
   form misses the expansion mismatch between hot liner and cold jacket, and the
   elastic stress is 434 MPa against a yield strength of 248 MPa. The jacket carries
   the pressure alone (safety factor 2.59), so the consequence is the firing life of
   the liner, not an immediate burst. With the pressure check of the liner itself
   calibrated to 3D, the two sample engines give 1.97 and 2.22 against a target of
   2.5; the published closed-form value does not include this correction. At the inlet opening of the oxidiser dome the
   membrane stress is 12–13 % above the closed form. A hydrostatic proof test is
   required before firing any chamber.
7. **Fuel-rich hybrids.** The equilibrium includes solid carbon and agrees with
   NASA CEA; the lower combustion efficiency of real fuel-rich motors is not
   modelled.
8. **Flight.** The 6-DOF aerodynamics are linear, small-angle Barrowman theory
   (about 15°): suitable for stability screening, not for tumbling flight. No
   aeroelasticity and no spin–fin interaction. The planar trajectory is a
   point-mass model.
9. **Hybrid flux basis.** Catalogue coefficients are fitted to the oxidiser flux and
   used with it (`flux_mode='ox'`, the default). Choosing the total-flux mode raises
   the rate by about 10–18 %.
10. **N₂O tank and injector.** The injector is sized with the two-phase Dyer NHNE
    model. The tank model assumes equilibrium and empties all the liquid; a
    non-equilibrium model compared with four published discharges leaves 8–21 % of
    the liquid in the tank when liquid flow ends, which would lower the total impulse
    of the sample motor by 3–13 %. Cold-flow testing is recommended.
11. **Black powder and double-base propellants** have no firing record in the
    database; their results are indicative.

## Reliability envelope

- **Preliminary design and trade studies:** liquid performance and hybrid
  thermochemistry, with the errors in the table above.
- **With calibration to the user's own data:** regression rate, solid burn rate,
  heat load, cooled-wall margin, flight.
- **Required before firing:** hydrostatic proof test and an instrumented static
  fire.

## Codes and data HRMA has been compared with

NASA CEA through RocketCEA (thermochemistry), Cantera (kinetics and transport),
CalculiX (3D finite elements on the same mesh), the NASA turbulence modelling
resource (flat plate), and the published firings and engine data in
`hrma/data/validation_records/`.

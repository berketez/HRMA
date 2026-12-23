# HRMA: Validation Status & Known Limitations

*Last updated: 2026-10-21. This document states honestly what HRMA has been verified
against, where it is reliable, and where it is not. HRMA is a **preliminary-design
and analysis tool**, not a flight-qualification tool.*

**Provenance of the machine-generated block.** The table between the
`AUTO-CORRELATION` markers below was regenerated on **2026-10-21 (UTC)** by
`python3 -m hrma.validation.status_report` — correlation runner **v1**, record
adapter **v1** — from the working tree based on commit **`dcb5a762e`**
(`dcb5a762ecb7ca294a0c7219fe970d9f4e1ae328`, v3.0.1 candidate). The guard test
`tests/test_faz4_yayin_kapisi.py::test_otomatik_blok_bugunku_kodun_urettigiyle_ayni`
re-ran the correlation independently and reproduced the block exactly, so the
numbers are reproducible, not a single draw.

What changed against the previous block (generated 2026-10-07 from the v3.0.0
code): since v3.0.1 the hybrid equilibrium includes solid carbon C(gr) where
the gas is carbon-supersaturated, which brings HRMA within 0.1 % of NASA CEA
on the fuel-rich side. Against the measured firings this raises the hybrid Isp
bias from +5.4 % to +5.9 % and moves the four out-of-scope Heydari 2017
records further away (c\* +12.1 % → +18.3 %); the hybrid c\* bias moves from
−2.4 % to −2.1 %. The equilibrium now matches theory; the remaining gap is the
lower combustion efficiency of real fuel-rich motors, which HRMA does not
model. Before this fix the other v3.0.1 changes had moved the hybrid Isp bias
only from +5.4 % to +5.3 %.

Staleness is checked mechanically: the guard test above re-runs the
correlation and fails if this block is not what today's code produces (an
earlier block once stayed 9 days stale with a row the runner no longer
produced). If that test is red, regenerate — do not hand-edit the table.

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

**Honesty notes on the new table (read before quoting numbers):**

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
- The **hybrid regression_rate cell (−24.9 %, medAPE 36.7 %)** is now honest
  rather than accidentally neutral, and the aggregate hides two very different
  populations. Measured on the 2026-08-02 run, split by source:
  **Karabeyoglu paraffin/GOX, n = 17: bias +0.4 %, medAPE 4.7 %** — sitting on
  its own published law; **Rezaei low-flux HTPB/N₂O, n = 18: bias −48.7 %,
  medAPE 49.3 %** — under-predicted by roughly 2×. The second half is a
  **documented model limit**, not a data error (single published a–n per fuel;
  Doran 2007 validity ≈ 10–30 g/cm²·s; radiation and small-motor effects
  dominate below that). No coefficient was tuned to fix this, which is why the
  aggregate cell reads worse than a tuned model would.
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
| Solid APCP c\* | Within **~1.2 %** of full AP/Al/HTPB CEA composite (two-phase). |
| Sugar propellants (KNSU/sugar) | c\*≈921 m/s, Tc≈1719 K, consistent with NASA CEA + Nakka experimental (corrected 2026-06; previous values were non-physical). |
| Solid delivered Isp (APCP ref.) | 251 s vs 265 s rated literature value (−5.4 %). *Note (2026-07-12): the earlier +2.5 % agreement was an artifact of the monolithic grain model over-pressuring the chamber; the segmented model runs at rated pressure and the delivered value sits inside the 240–270 s literature band.* |
| Test suite | 27,000+ automated tests (pytest; 27,216 collected on 2026-10-21). |
| Export round-trips (2026-07-13) | DXF re-read via ezdxf (layers + >30-pt contour), STEP re-imported via build123d (ISO-10303), drawing PDF ≥3 pages, injector STL volume check proves orifices are drilled; fake-STL fallbacks removed (errors now raise). |

## What is validated against real data (partial)

- **Hybrid regression rate**: compared to Rezaei et al. (HTPB/N2O, *Scientia
  Iranica* 2018): HRMA within **~32 %** of the measured rate. The residual is
  dominated by batch-to-batch scatter of the empirical `a` coefficient
  (HTPB/N2O `a` varies ~2× between studies), not a code error.

## Automated correlation snapshot (real-experiment database)

The table below is produced from the git-tracked experiment database
(`hrma/data/validation_records/`) by the automated correlation runner
(`hrma/validation/correlation_runner.py`). Only the block between the
markers is machine-generated; the rest of this document remains hand-written.

<!-- AUTO-CORRELATION:BEGIN -->
*This block is auto-generated from the real-experiment correlation run; do not edit it by hand. Regenerate with `python3 -m hrma.validation.status_report`.*

- Generated: 2026-12-23 (runner v1, adapter v1)
- Experiment DB content hash: `4172afaf02577726a3fa90db3c59dfcaf095f766488f3f405deb155b8f777f20`
- Records: 226 total, adapter ok 108 (with at least one scored quantity: 102), insufficient inputs 111, not supported (v1) 7, runner errors 0
- Signed error convention: (predicted - measured) / measured x 100. Outliers (modified z-score |0.6745*(error - median)/MAD| > 3.5) are flagged, never dropped; records excluded from the headline are aggregated in their own layer and the reason is kept distinct: `anomaly` means the EXPERIMENT is suspect (data quality), `out_of_scope` means HRMA's own declared model does not cover the configuration. An `out_of_scope` row is 'measured and withheld', not 'not measured'. Cells marked 'single observation' report the signed error only (with n=1 the scatter columns would repeat that one number). Dependence column: 'in-sample' entries are scored against the fit's own source data (an implementation check, not an independent validation); 'weak-evidence' entries carry a curator caveat; u_meas is the median reported measurement uncertainty.

| Motor | Quantity | Layer | N | Bias % | Median APE % | RMS % | Worst test | Dependence |
|---|---|---|---|---|---|---|---|---|
| hybrid | c_star | main | 18 | -2.1 | 3.3 | 3.6 | hyb-rezaei2018-htpb-n2o-t59 | u_meas~0.81% (n=18) |
| hybrid | chamber_pressure | main | 35 | +15.7 | 10.9 | 20.5 | hyb-karabeyoglu2003-paraffin-gox-t4thr-1 | u_meas~0.14% (n=18) |
| hybrid | isp | main | 18 | +5.9 | 5.0 | 7.7 | hyb-rezaei2018-htpb-n2o-t69 | u_meas~0.81% (n=18) |
| hybrid | port_diameter_final | main | 18 | -9.4 | 10.1 | 10.6 | hyb-rezaei2018-htpb-n2o-t65 | - |
| hybrid | regression_rate | main | 35 | -24.9 | 36.7 | 35.4 | hyb-rezaei2018-htpb-n2o-t69 | 17/35 in-sample; u_meas~0.33% (n=18) |
| liquid | isp_sl | main | 4 | +2.0 | 2.0 | 2.2 | liq-rd180-atlas-spec | - |
| liquid | isp_vac | main | 14 | +0.7 | 0.9 | 2.1 | liq-vulcain21-2020-spec | - |
| liquid | thrust_vac | main | 4 | -0.4 | 0.2 | 0.6 | liq-rd0120-energia-spec | 4/4 weak-evidence |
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
| hybrid | port_diameter_final | out_of_scope | 4 | -8.1 | 8.0 | 8.2 | hyb-heydari2017-htpb-n2o-s4a1-1 | - |
| hybrid | thrust | out_of_scope | 4 | +32.6 | 32.5 | 33.0 | hyb-heydari2017-htpb-n2o-s4a1-3 | - |
| solid [sugar] | chamber_pressure_avg (single observation) | out_of_scope | 1 | +23.9 | - | - | sol-nakka2000-kappa-ksb001 | - |
| solid [sugar] | isp | out_of_scope | 2 | +20.9 | 20.9 | 21.0 | sol-nakka2000-kappa-ksb001 | - |
| solid [sugar] | thrust_peak | out_of_scope | 2 | -15.3 | 15.3 | 15.4 | sol-nakka2000-kappa-ksb002 | - |
| solid [sugar] | web_burn_time_vs_action_time | out_of_scope | 2 | -20.4 | 20.4 | 20.5 | sol-nakka2000-kappa-ksb001 | - |
- Non-converged runs (flagged, kept): 2 scored quantities from 1 record(s): hyb-karabeyoglu2003-paraffin-gox-t4p-04
<!-- AUTO-CORRELATION:END -->

## Known limitations (do NOT design beyond these without independent check)

1. **No flight qualification.** Combustion instability, ignition transients,
   hard-start, and true delivered c\* efficiency (η_c\*) can only be determined
   by **physical static-fire testing**. HRMA narrows the design before testing;
   it does not replace the test.
2. **Hybrid regression rate uncertainty: ±20–30 %** (intrinsic to empirical
   power-law correlations and propellant batch variability).
3. **Liquid delivered Isp is idealized.** The liquid table reports CEA
   optimum-expansion Isp; real engines (F-1, Merlin) deliver ~10–18 % lower due
   to finite expansion ratio and nozzle losses. The c\* (thermochemistry) is
   sound; the delivered-Isp figures are optimistic upper bounds.
4. **Small solid motors over-predicted.** For motors below ~75 mm (e.g. Cesaroni
   G-class), delivered Isp can be ~40 % optimistic, because two-phase flow, heat loss,
   and short-L\* scale effects are not modelled (large-motor efficiency assumed).
5. **Heat transfer is ±20–30 % (Bartz).** Gas-side coefficient and wall
   temperature are order-of-magnitude correct and now conservative, but true
   wall temperature / burn-through margin require thermocouple test data.
6. **Structural margins are conservative.** Thermal stress + temperature
   derating + buckling are included; a hydrostatic proof test is still required
   before firing any chamber.
7. **Deep fuel-rich hybrid regime (O/F below normal operation)** is conservative
   (Tc under-predicted) because the gri30 mechanism omits soot/condensed-carbon
   chemistry. This is outside normal operating O/F.
8. **Baseline trajectory is a planar point-mass model.** A separate 6-DOF
   rigid-body layer (2026-07-12) adds Barrowman stability, weathercocking,
   and static-margin assessment, but its aerodynamics are linear small-α
   Barrowman theory (α ≲ 15°): use it for stability screening, not for
   tumbling/large-α flight. No aeroelasticity, spin-fin interaction, or
   turbulence model.
9. **Hybrid regression coefficients are G_ox-fitted but applied to the
   Marxman total-flux closure**, a deliberate and documented choice that raises
   predicted regression ~10–18 % (the model still under-predicts the Rezaei
   HTPB/N₂O measurement by ~32 %, so the direction is corrective). Use
   `flux_mode='ox'` for literal literature comparison; a G_total re-fit is
   future work.
10. **N₂O injector two-phase flow** (updated 2026-07-13). Injector *sizing*
    now uses the two-phase Dyer NHNE model
    (`hrma/engines/injector_design.py`), which corrects the 20–40 %
    over-prediction of the single-phase SPI equation near saturation. The
    transient blowdown *time-march* still drives the orifice with a
    design-point-calibrated SPI coefficient. Cold-flow testing to anchor Cd
    is still recommended. The blowdown tank model itself is a
    thermodynamic-equilibrium model (no wall thermal mass, no vaporization
    lag): pressure decay is slightly conservative.
11. **Black powder / double-base c\* values are not independently anchored**
    (differ ~18–20 % from the single-phase Eq. 3-32 identity of their own
    (Tc, MW, γ) sets; two-phase products partially explain this). APCP and
    sugar sets are anchored; treat BP/DB as indicative only.

## Reliability envelope (honest summary)

- **Trust for preliminary design / trade studies:** grey-fuel hybrid and liquid
  performance (c\*, Tc, ideal Isp) at ±~1.5–5 %.
- **Use with calibration / independent check:** regression rate, heat load,
  structural margin, trajectory.
- **Always required before firing:** independent cross-check (CEA / RPA /
  openMotor), hydrostatic proof test, and instrumented static fire.

## Independent cross-check tools used / recommended

NASA CEA (RocketCEA), openMotor (solid), RPA Lite (liquid), Nakka SRM (sugar),
CPropep / Combustion Toolbox (equilibrium chemistry). HRMA results should be
spot-checked against at least one of these for any serious design.

"""Two-phase (particle-laden) flow Isp-loss estimator for solid rocket motors.

Scope (docs/YOL_HARITASI_2.7_VE_SONRASI.md, F4 foundation): metallized solid
propellants (Al -> Al2O3 in the exhaust) lose delivered specific impulse
because condensed-phase particles lag the gas both in velocity and in
temperature. This module provides an HONEST engineering estimate built
exclusively from published empirical relations, each carried with its source
and validity window. Full multi-phase CFD is NOT modelled here (see
``NOT_MODELLED`` below), and inputs outside the published data windows return
an explicit invalid-range declaration instead of a silently extrapolated
number.

Model structure
---------------
1. Mean particle diameter d43 (mass-averaged). Either supplied by the caller
   or estimated with the industry-standard Hermsen correlation::

       d43 [um] = 3.6304 * Dt[in]^0.2932 * (1 - exp(-0.0008163 * zeta_c * Pc[psia] * tau[ms]))

   Source: Hermsen, R. W., "Aluminum Oxide Particle Size for Solid Rocket
   Motor Performance Prediction", J. Spacecraft and Rockets, Vol. 18, No. 6,
   1981, pp. 483-490; formula, units and worked parameter values reproduced
   in Sambamurthi, J. K., "Plume Particle Collection and Sizing from Static
   Firing of Solid Rocket Motors", AIAA 96-2779 (NASA NTRS 19960016118):
   Dt in INCHES, zeta_c = chamber Al2O3 concentration in g-mol per 100 g of
   products, Pc in PSIA, tau = mean chamber residence time in MILLISECONDS.
   Published anchor reproduced by this implementation: RSRM Dt = 53.86 in,
   zeta_c = 0.262, tau ~ 350 ms (saturated regime) -> d43 = 11.68 um.
   zeta_c is derived here from the condensed mass fraction assuming full
   Al -> Al2O3 conversion (zeta_c = 100*beta/101.96); AIAA 96-2779 quotes the
   slightly smaller chamber-equilibrium value for RSRM (0.262 vs 0.297
   stoichiometric) — in the saturated exponential regime the difference has a
   negligible effect on d43, and this assumption is declared in the output.

2. Lag-loss central estimate (velocity lag + thermal lag combined)::

       loss_pct = 100 * K * beta * g(x),     g(x) = 2x / (1 + x)

   with x = (d43/D43_REF)^2 * (D_THROAT_REF/Dt) a Stokes-number RATIO
   (Stokes velocity relaxation time tau_v = rho_p*d^2/(18*mu) — Stokes drag
   CD = 24/Re, NASA SP-8039 "Solid Rocket Motor Performance Analysis and
   Prediction", 1971, Table I, first row — divided by a nozzle flow time
   proportional to Dt; gas viscosity and sonic speed cancel in the ratio,
   which assumes anchor-like combustion-gas states and is declared
   approximate).

   Published anchors of the linear coefficient K (loss per unit condensed
   mass fraction beta, in the frame "delivered Isp relative to
   equilibrium-two-phase theoretical Isp"):

   * K central = 0.12 — identical to ``TWO_PHASE_LOSS_COEFF`` in
     hrma/engines/solid_rocket_engine.py (single definition point; imported
     lazily when available) which anchors eta_2phase = 1 - K*X_p.
   * K low = 0.106 — AFRPL rule of thumb, "1% of Isp for every 5% mass of
     aluminum added" (quoted in US Patent 8,051,640), converted with the
     Al -> Al2O3 mass ratio 1.8895: 0.2 %/wt%Al / 1.8895 = 0.106 per unit
     beta.
   * K high = 0.20 — steepest family of NASA SP-8039 Figure 8 ("Typical
     effect of condensed metal oxide in exhaust on test motor Isp_d
     efficiency", ref. 27 therein): efficiency drops ~8 points over
     0 -> 40 wt% oxide (figure read, approximate).

   Shape anchors of g(x): loss grows with particle diameter and shrinks with
   motor (throat) size — Sutton & Biblarz, "Rocket Propulsion Elements",
   9th ed., Sec. 3.5 (small particles ride with the gas; particles over
   0.015 mm violate the small-lag regime, Isp deficit can reach 10-20%) and
   NASA SP-8039 Fig. 19 (larger motors show higher vacuum-Isp efficiency).
   D43_REF = 5 um is the limiting mean droplet diameter of the vapor
   condensation/agglomeration models reviewed in NASA SP-8039, p. 23
   (Cheung & Cohen). The g(x) interpolant itself and D_THROAT_REF are
   order-of-magnitude calibration choices: g(1) = 1 reproduces the linear
   anchor law at the reference state and g(inf) = 2 bounds the estimator at
   twice the linear anchor. APPROXIMATE — calibration against static-fire
   data recommended; the reported band carries the K-anchor spread.

   Emergent consistency checks (not fitted, fall out of the model): with the
   Hermsen path, net loss DECREASES with throat diameter
   (loss ~ Dt^-0.41), matching SP-8039 Fig. 19; typical Al-loaded APCP
   (16-18% Al, beta = 0.30-0.34) lands at ~3.8-4.9%, inside the 2-6%
   band spanned by the AFRPL rule (3.2-3.6% at 16-18% Al) and the SP-8039
   Fig. 8 slope family (see tests/test_iki_faz_kayip.py).

3. Effective-property (equilibrium two-phase) correction suggestion —
   Sutton & Biblarz, 9th ed., Sec. 3.5 "Multiphase Flow", Eqs. 3-35..3-39,
   pp. 83-85 (their Refs. 3-13 Williams/Barrere/Huang AGARDograph 116 and
   3-14 Barrere et al., "Rocket Propulsion")::

       cp_mix  = (1-beta)*cp_g + beta*cs          (Eq. 3-35 coefficient)
       R_mix   = (1-beta)*R_g                     (Eq. 3-38)
       k_mix   = ((1-beta)*cp_g + beta*cs)
                 / ((1-beta)*cv_g + beta*cs)      (Eq. 3-39)
       M_eff   = M_g / (1-beta)                   (from R_mix = R_u/M_eff)

   Validity per Sutton: particles small enough to stay in velocity and
   thermal equilibrium with the gas — "less than 0.01 mm" (10 um). For
   d43 > 10 um the correction is NOT evaluated (no silent extrapolation);
   the output says so.

   Default particle specific heat: liquid Al2O3, NIST-JANAF Thermochemical
   Tables (Al2O3 cr,l table): Cp = 192.464 J/(mol K), constant above the
   2327 K melting point -> 1887.6 J/(kg K).

NOT_MODELLED (declared in every result):
    * particle size distribution — a single mass-averaged d43 is used;
    * agglomeration / breakup along the nozzle;
    * nozzle wall impingement of particles;
    * solidification (freezing) lag and latent-heat release of Al2O3.

Output schema of :meth:`TwoPhaseLoss.evaluate`::

    {
        'valid': bool,                    # False -> out-of-range declaration
        'validity': {'violations': [...], 'ranges': {...}},
        'two_phase_loss_pct': float|None, # None when invalid (no silent number)
        'two_phase_loss_band_pct': [lo, hi]|None,
        'loss_mechanism': 'velocity_and_thermal_lag',
        'loss_reference_frame': str,      # what the loss is measured against
        'particle_diameter_um': float|None,
        'particle_diameter_basis': str,   # 'user_input' | 'hermsen_1981' | reason
        'effective_properties': dict|None,# Sutton Eqs. 3-35..3-39 suggestion
        'not_modelled': [ ... ],
        'diagnostics': { ... },
        'model_note': str,
        '_basis': str,
    }
"""

import math
from typing import Dict, List, Optional

from hrma.constants import G_0, R_UNIVERSAL, PSIA_PER_BAR

# ---------------------------------------------------------------------------
# Al2O3 sabitleri — motor tarafındaki AL_TO_AL2O3_MASS_RATIO ile aynı 101.96
# değeri (solid_rocket_engine.py bu molar kütleden 1.8895 oranını türetir;
# bekçi testi iki değerin tutarlılığını kilitler).
# ---------------------------------------------------------------------------
AL2O3_MOLAR_MASS_KG_KMOL = 101.96
#: NIST-JANAF, Al2O3 (cr,l) tablosu: sıvı faz Cp = 192.464 J/(mol K),
#: 2327 K ergime noktası üstünde sabit. Kütlesel: 192.464/0.10196 kg/mol.
AL2O3_LIQUID_CP_J_KG_K = 192.464 / (AL2O3_MOLAR_MASS_KG_KMOL / 1000.0)

# Birim çevrimleri (Hermsen bağıntısı inch/psia/ms ister)
_M_TO_INCH = 1000.0 / 25.4
#: P15B2-10: ondalık kopya değil, merkezden (kesin tanımlardan türetilir).
_BAR_TO_PSIA = PSIA_PER_BAR

# ---------------------------------------------------------------------------
# Geçerlilik pencereleri — her satırın künyesi yanında. Pencere DIŞI girdi
# sessizce ekstrapole EDİLMEZ: sonuç 'geçersiz aralık' beyanıyla döner.
# ---------------------------------------------------------------------------
VALIDITY_RANGES = {
    'condensed_mass_fraction': {
        'range': (0.0, 0.40),
        'source': ("NASA SP-8039 (1971) Fig. 8 data window: 0-40 wt% "
                   "condensed metal oxide in exhaust"),
    },
    'chamber_pressure_bar': {
        'range': (4.83, 137.9),
        'source': ("NASA SP-8039 (1971) Fig. 9 measurement window: "
                   "70-2000 psia chamber pressure"),
    },
    'throat_diameter_m': {
        'range': (0.0254, 1.372),
        'source': ("NASA SP-8039 (1971) Fig. 11 axis (1-100 in, data to "
                   "~60 in) and AIAA 96-2779 RSRM throat 53.86 in"),
    },
    'particle_diameter_um': {
        'range': (0.0, 15.0),
        'source': ("Sutton & Biblarz 9th ed. Sec. 3.5: over 0.015 mm "
                   "(15 um) the small-lag theory does not apply"),
    },
    'residence_time_ms': {
        'range': (2.0, 350.0),
        'source': ("NASA SP-8039 (1971) Fig. 10 data (~2-70 ms) plus "
                   "AIAA 96-2779 quoted values (MNASA ~120 ms, RSRM "
                   "~350 ms)"),
    },
}

#: Her sonuçla birlikte beyan edilen modellenmemiş fizik.
NOT_MODELLED = (
    'particle_size_distribution',   # tek d43 kullanılır, dağılım yok
    'agglomeration_breakup',        # lüle boyunca birleşme/kırılma yok
    'nozzle_wall_impingement',      # tanecik-duvar çarpması yok
    'solidification_lag',           # donma gecikmesi + gizli ısı geri kazanımı yok
)

#: Etkin özellik önerisinin uygulanamazlık gerekçe kodu: gaz çifti yoğuşkan
#: fazı zaten içeren termokimyadan (ÖH KİTAP p1b 3. tur, karar §28-47).
EFFECTIVE_PROPERTIES_DOUBLE_COUNTING = 'condensed_phase_already_in_thermochemistry'


class TwoPhaseLoss:
    """Particle-lag Isp-loss estimator (see module docstring for sources).

    API-independent by design: no engine object is required; the caller
    supplies scalar motor parameters using the solid-motor schema names
    (``condensed_mass_fraction`` as in ``SOLID_CONDENSED_MASS_FRACTION``,
    ``throat_diameter`` in metres, ``chamber_pressure`` in bar). Wiring into
    the solid-motor pipeline is a later wave.
    """

    # Hermsen (1981) bağıntı sabitleri — AIAA 96-2779'daki yeniden basımdan.
    HERMSEN_COEFF = 3.6304
    HERMSEN_DT_EXP = 0.2932
    HERMSEN_EXP_COEFF = 0.0008163

    #: Doğrusal kayıp katsayısı bandı (birim beta başına kayıp kesri):
    #: alt = AFRPL kuralı (0.2 %/wt%Al / 1.8895), üst = SP-8039 Şek. 8'in en
    #: dik ailesi (şekil okuması, yaklaşık).
    K_BAND = (0.106, 0.20)
    #: Merkez katsayı — motor tarafındaki TWO_PHASE_LOSS_COEFF ile aynı
    #: (tembel import; motor modülü yüklenemezse bu yedek kullanılır ve
    #: bekçi testi eşitliği kilitler).
    K_CENTRAL_FALLBACK = 0.12

    #: Boyut çarpanı referansları. D43_REF: NASA SP-8039 s. 23, Cheung &
    #: Cohen sınır damla çapı ~5 um. D_THROAT_REF: mertebe çapası
    #: (yaklaşık, kalibrasyon önerilir).
    D43_REF_UM = 5.0
    D_THROAT_REF_M = 0.10

    #: Sutton Böl. 3.5: denge (etkin özellik) varsayımı "0.01 mm'den küçük"
    #: tanecikler için geçerli.
    EQUILIBRIUM_D43_MAX_UM = 10.0

    def __init__(self):
        self._k_central = None

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def evaluate(self,
                 condensed_mass_fraction: float,
                 throat_diameter: float,
                 chamber_pressure: float,
                 particle_diameter_um: Optional[float] = None,
                 residence_time_ms: Optional[float] = None,
                 gamma_gas: Optional[float] = None,
                 molecular_weight_gas: Optional[float] = None,
                 particle_specific_heat: Optional[float] = None,
                 condensed_phase_in_thermochemistry: bool = False,
                 hold_at_window_edge: bool = False) -> Dict:
        """Estimate the two-phase (particle-lag) Isp loss.

        Parameters
        ----------
        condensed_mass_fraction : float
            beta = condensed-phase (Al2O3 etc.) mass fraction of the
            combustion products, same quantity as the values tabulated in
            ``hrma.engines.solid_rocket_engine.SOLID_CONDENSED_MASS_FRACTION``.
        throat_diameter : float
            Nozzle throat diameter [m] (engine-internal convention).
        chamber_pressure : float
            Chamber pressure [bar] (engine convention).
        particle_diameter_um : float, optional
            Mass-averaged particle diameter d43 [um]. Omitted -> estimated
            with the Hermsen (1981) correlation, which then requires
            ``residence_time_ms``.
        residence_time_ms : float, optional
            Mean chamber residence time [ms] for the Hermsen estimate
            (AIAA 96-2779 anchors: MNASA ~120 ms, RSRM ~350 ms; small
            research motors ~2-70 ms per NASA SP-8039 Fig. 10).
        gamma_gas, molecular_weight_gas : float, optional
            Gas-only specific-heat ratio [-] and molecular weight [kg/kmol].
            Both given -> the Sutton Eqs. 3-35..3-39 effective-property
            correction is evaluated (d43 <= 10 um only).
        particle_specific_heat : float, optional
            Particle specific heat cs [J/(kg K)]. Default: liquid Al2O3,
            NIST-JANAF 192.464 J/(mol K) -> 1887.6 J/(kg K).
        condensed_phase_in_thermochemistry : bool, optional
            True when the caller's gas pair (gamma_gas, molecular_weight_gas)
            comes from a thermochemistry that ALREADY contains the condensed
            phase (e.g. NASA CEA mixture GAMMAs / M(1/n)). The effective-
            property suggestion is then not evaluated (double counting, the
            suggestion's own rule) and is published as not applicable with
            the reason code. Default False keeps every existing call
            bit-identical. Only the effective-property block reads it; the
            loss estimate does not use gamma or MW.
        hold_at_window_edge : bool, optional
            3.1.0. True: an input outside its published window is replaced by
            the NEAREST window edge and the loss is computed there; the
            result keeps ``valid=False`` and the violation list, and names
            every held input in ``held_inputs`` (submitted value, value used,
            window, source). Reason: treating the loss as zero just outside
            the window made Isp jump from 261.0 to 274.5 s between 137.9 and
            138.0 bar on one motor. Default False: no number outside the
            window (unchanged contract).

        Raises
        ------
        ValueError
            For nonsensical inputs (negative sizes/pressures, beta outside
            [0, 1)). Out-of-published-window but physically meaningful
            inputs do NOT raise — they return ``valid=False`` with the
            violation list (no silent extrapolation).
        """
        beta = self._require_finite('condensed_mass_fraction',
                                    condensed_mass_fraction)
        if not 0.0 <= beta < 1.0:
            raise ValueError(
                f"condensed_mass_fraction must be in [0, 1), got {beta}")
        d_t = self._require_finite('throat_diameter', throat_diameter)
        if d_t <= 0:
            raise ValueError(f"throat_diameter must be positive, got {d_t}")
        p_c = self._require_finite('chamber_pressure', chamber_pressure)
        if p_c <= 0:
            raise ValueError(f"chamber_pressure must be positive, got {p_c}")
        if particle_diameter_um is not None and particle_diameter_um <= 0:
            raise ValueError("particle_diameter_um must be positive when given")
        if residence_time_ms is not None and residence_time_ms <= 0:
            raise ValueError("residence_time_ms must be positive when given")

        cs = (particle_specific_heat if particle_specific_heat is not None
              else AL2O3_LIQUID_CP_J_KG_K)
        if cs <= 0:
            raise ValueError("particle_specific_heat must be positive")
        # ÖH KİTAP p1b 3. tur (karar §28-47): etkin özellik kapısının girdisi.
        # Fail-closed: bool değilse (1, 'evet', None, NaN …) karar verilemez.
        if not isinstance(condensed_phase_in_thermochemistry, bool):
            raise ValueError(
                'condensed_phase_in_thermochemistry must be a bool, got '
                f'{type(condensed_phase_in_thermochemistry).__name__}')

        # --- Sıfır tanecik kısa devresi: kayıp TANIM GEREĞİ sıfır --------
        if beta == 0.0:
            return self._zero_particle_result(
                gamma_gas, molecular_weight_gas, cs)

        violations: List[str] = []
        held: List[Dict] = []
        self._check_range('condensed_mass_fraction', beta, violations)
        self._check_range('chamber_pressure_bar', p_c, violations)
        self._check_range('throat_diameter_m', d_t, violations)
        beta_girdi = beta
        if hold_at_window_edge:
            beta = self._hold('condensed_mass_fraction', beta, held)
            p_c = self._hold('chamber_pressure_bar', p_c, held)
            d_t = self._hold('throat_diameter_m', d_t, held)

        # --- Tanecik çapı: girdi ya da Hermsen ---------------------------
        d43_um = None
        if particle_diameter_um is not None:
            d43_um = float(particle_diameter_um)
            d43_basis = 'user_input'
        elif residence_time_ms is not None:
            self._check_range('residence_time_ms', residence_time_ms,
                              violations)
            if hold_at_window_edge:
                residence_time_ms = self._hold('residence_time_ms',
                                               residence_time_ms, held)
            d43_um = self._hermsen_d43_um(beta, d_t, p_c, residence_time_ms)
            d43_basis = (
                "hermsen_1981 (Hermsen, J. Spacecraft & Rockets 18(6), 1981; "
                "as reproduced in AIAA 96-2779; zeta_c from full Al->Al2O3 "
                "conversion, zeta_c = 100*beta/101.96)")
        else:
            d43_basis = (
                "unavailable: supply particle_diameter_um or "
                "residence_time_ms (Hermsen correlation input)")
            violations.append(
                "particle diameter unknown — neither particle_diameter_um "
                "nor residence_time_ms was provided; the Hermsen estimate "
                "needs the mean chamber residence time")

        if d43_um is not None:
            lo, hi = VALIDITY_RANGES['particle_diameter_um']['range']
            if not lo < d43_um <= hi:
                violations.append(
                    f"particle_diameter_um={d43_um:.2f} outside ({lo}, {hi}] "
                    f"— {VALIDITY_RANGES['particle_diameter_um']['source']}")
                if hold_at_window_edge:
                    d43_um = self._hold('particle_diameter_um', d43_um, held)

        # --- Etkin özellik önerisi (kayıptan bağımsız raporlanır) --------
        effective = self._effective_properties(
            beta_girdi, gamma_gas, molecular_weight_gas, cs, d43_um,
            condensed_phase_in_thermochemistry)

        if violations and (d43_um is None or not held):
            return self._invalid_result(violations, d43_um, d43_basis,
                                        effective)

        # --- Kayıp tahmini ----------------------------------------------
        k_central = self._central_loss_coeff()
        stokes_ratio = ((d43_um / self.D43_REF_UM) ** 2
                        * (self.D_THROAT_REF_M / d_t))
        size_factor = 2.0 * stokes_ratio / (1.0 + stokes_ratio)
        loss_pct = 100.0 * k_central * beta * size_factor
        band = [100.0 * self.K_BAND[0] * beta * size_factor,
                100.0 * self.K_BAND[1] * beta * size_factor]

        note = (
            "Velocity+thermal particle-lag loss relative to the "
            "equilibrium-two-phase theoretical Isp: 100*K*beta*g(x) with "
            "the K anchors and the Stokes-ratio size factor g documented in "
            "the module docstring (Sutton 9th ed. Sec. 3.5; NASA SP-8039 "
            "Figs. 8/19, Table I; AFRPL rule via US 8,051,640; Hermsen 1981 "
            "for d43). The size-factor calibration is approximate — "
            "calibration against static-fire data recommended. The band "
            "carries the published K-anchor spread only; d43 scatter is not "
            "folded in."
        )

        if held:
            note += (
                ' HELD AT THE WINDOW EDGE: '
                + '; '.join(f"{h['input']} = {h['submitted']:.4g} evaluated "
                            f"at {h['held_at']:.4g}" for h in held)
                + '. The loss beyond that edge has not been measured in the '
                'cited sources; it is not zero there.')

        return {
            'valid': not violations,
            'validity': {'violations': list(violations),
                         'ranges': self._ranges_summary()},
            **({'held_inputs': held} if held else {}),
            'two_phase_loss_pct': float(loss_pct),
            'two_phase_loss_band_pct': [float(band[0]), float(band[1])],
            'loss_mechanism': 'velocity_and_thermal_lag',
            'loss_reference_frame': (
                'delivered Isp deficit relative to equilibrium-two-phase '
                'theoretical Isp (same frame as the SP-8039 Fig. 8 test '
                'data and the engine-side eta_2phase = 1 - K*X_p)'),
            'particle_diameter_um': float(d43_um),
            'particle_diameter_basis': d43_basis,
            'effective_properties': effective,
            'not_modelled': list(NOT_MODELLED),
            'diagnostics': {
                'k_central': k_central,
                'k_band': list(self.K_BAND),
                'stokes_ratio': float(stokes_ratio),
                'size_factor': float(size_factor),
                'size_factor_reference': {
                    'd43_ref_um': self.D43_REF_UM,
                    'throat_ref_m': self.D_THROAT_REF_M,
                },
            },
            'model_note': note,
            '_basis': (
                "Sutton & Biblarz, Rocket Propulsion Elements, 9th ed., "
                "Sec. 3.5 (Eqs. 3-35..3-39, small/large-particle regime "
                "statements); Hermsen 1981 via AIAA 96-2779; NASA SP-8039 "
                "(1971) Figs. 8-11, 19, Table I; AFRPL rule quoted in "
                "US Patent 8,051,640; NIST-JANAF Al2O3(l) Cp"),
        }

    # ------------------------------------------------------------------ #
    # Hermsen (1981) tanecik çapı
    # ------------------------------------------------------------------ #

    def _hermsen_d43_um(self, beta: float, throat_diameter_m: float,
                        chamber_pressure_bar: float,
                        residence_time_ms: float) -> float:
        """d43 [um] = 3.6304 * Dt[in]^0.2932 * (1 - exp(-0.0008163*zeta*Pc*tau)).

        Units per AIAA 96-2779: Dt inches, Pc psia, tau milliseconds,
        zeta_c g-mol Al2O3 per 100 g products. zeta_c here assumes full
        Al -> Al2O3 conversion: zeta_c = 100*beta / 101.96.
        """
        d_t_in = throat_diameter_m * _M_TO_INCH
        p_c_psia = chamber_pressure_bar * _BAR_TO_PSIA
        zeta_c = 100.0 * beta / AL2O3_MOLAR_MASS_KG_KMOL
        saturation = 1.0 - math.exp(
            -self.HERMSEN_EXP_COEFF * zeta_c * p_c_psia * residence_time_ms)
        return (self.HERMSEN_COEFF * d_t_in ** self.HERMSEN_DT_EXP
                * saturation)

    # ------------------------------------------------------------------ #
    # Sutton Eş. 3-35..3-39 etkin özellik önerisi
    # ------------------------------------------------------------------ #

    def _effective_properties(self, beta: float, gamma_gas: Optional[float],
                              mw_gas: Optional[float], cs: float,
                              d43_um: Optional[float],
                              condensed_phase_in_thermochemistry: bool = False
                              ) -> Optional[Dict]:
        basis = (
            "Sutton & Biblarz, Rocket Propulsion Elements, 9th ed., "
            "Sec. 3.5 'Multiphase Flow', Eqs. 3-35..3-39 (pp. 83-85): "
            "R_mix = (1-beta)*R_g; k_mix = ((1-beta)*cp+beta*cs)/"
            "((1-beta)*cv+beta*cs); M_eff = M_g/(1-beta). Assumes particles "
            "in velocity and thermal equilibrium with the gas (valid below "
            "0.01 mm = 10 um), negligible particle volume, no mass "
            "exchange. cs default: liquid Al2O3, NIST-JANAF 192.464 "
            "J/(mol K) = 1887.6 J/(kg K).")
        if gamma_gas is None or mw_gas is None:
            return {
                'applicable': False,
                'reason': ('gas properties not provided (gamma_gas and '
                           'molecular_weight_gas are both required)'),
                '_basis': basis,
            }
        if not gamma_gas > 1.0:
            raise ValueError(f"gamma_gas must exceed 1, got {gamma_gas}")
        if not mw_gas > 0:
            raise ValueError(f"molecular_weight_gas must be positive, "
                             f"got {mw_gas}")
        # ÖH KİTAP p1b 3. tur (karar §28-47, Ş2-2 (a)): ilişkiler GAZ-YALNIZ
        # bir çift ister; çağıranın çifti yoğuşkan fazı zaten içeren bir
        # termokimyadan geliyorsa (NASA CEA karışım GAMMAs / M(1/n))
        # yoğuşkan ikinci kez katılır — önerinin kendi kuralı "skip if it
        # did (double counting)". Sayı üretilmez, gerekçe adıyla yazılır.
        # (Bayrağın tipi ``evaluate`` girişinde denetlenir.)
        if condensed_phase_in_thermochemistry:
            return {
                'applicable': False,
                'reason_code': EFFECTIVE_PROPERTIES_DOUBLE_COUNTING,
                'reason': (
                    'the supplied gamma/molecular-weight pair comes from a '
                    'thermochemistry that already contains the condensed '
                    'phase (mixture values such as NASA CEA GAMMAs and '
                    'M(1/n)); the mixture relations would add the condensed '
                    'phase a second time (double counting), so they are not '
                    'evaluated'),
                '_basis': basis,
            }
        if d43_um is not None and d43_um > self.EQUILIBRIUM_D43_MAX_UM:
            # Sutton'un denge varsayımı bozulur: değer ÜRETME (sessiz
            # ekstrapolasyon yasağı), nedenini söyle.
            return {
                'applicable': False,
                'reason': (
                    f"d43 = {d43_um:.2f} um exceeds the Sutton Sec. 3.5 "
                    f"equilibrium bound of {self.EQUILIBRIUM_D43_MAX_UM:.0f} "
                    "um ('less than 0.01 mm'); the equal-velocity/"
                    "equal-temperature mixture relations would be an "
                    "extrapolation and are not evaluated"),
                '_basis': basis,
            }

        r_gas = R_UNIVERSAL / mw_gas                       # J/(kg K)
        cp_gas = gamma_gas * r_gas / (gamma_gas - 1.0)     # J/(kg K)
        cv_gas = r_gas / (gamma_gas - 1.0)                 # J/(kg K)
        cp_mix = (1.0 - beta) * cp_gas + beta * cs         # Eş. 3-35
        cv_mix = (1.0 - beta) * cv_gas + beta * cs
        gamma_mix = cp_mix / cv_mix                        # Eş. 3-39
        r_mix = (1.0 - beta) * r_gas                       # Eş. 3-38
        mw_eff = mw_gas / (1.0 - beta)                     # R_u/R_mix

        return {
            'applicable': True,
            'gamma_mixture': float(gamma_mix),
            'effective_molecular_weight': float(mw_eff),   # kg/kmol
            'effective_gas_constant': float(r_mix),        # J/(kg K)
            'mixture_cp': float(cp_mix),                   # J/(kg K)
            'gas_only': {'gamma': float(gamma_gas),
                         'molecular_weight': float(mw_gas)},
            'particle_specific_heat': float(cs),
            'suggestion': (
                'use gamma_mixture / effective_molecular_weight in place of '
                'the gas-only pair in isentropic nozzle relations when the '
                'upstream thermochemistry did NOT already include the '
                'condensed phase; skip if it did (double counting)'),
            '_basis': basis,
        }

    # ------------------------------------------------------------------ #
    # Yardımcılar
    # ------------------------------------------------------------------ #

    def _central_loss_coeff(self) -> float:
        """Motor tarafındaki TWO_PHASE_LOSS_COEFF ile TEK tanım noktası.

        solid_rocket_engine tembel import edilir; yüklenemezse belgelenmiş
        yedek (aynı değer) kullanılır. Bekçi testi eşitliği kilitler.
        """
        if self._k_central is None:
            try:
                from hrma.engines.solid_rocket_engine import (
                    TWO_PHASE_LOSS_COEFF)
                self._k_central = float(TWO_PHASE_LOSS_COEFF)
            except Exception:  # pragma: no cover - motor modülü kurulamazsa
                self._k_central = self.K_CENTRAL_FALLBACK
        return self._k_central

    @staticmethod
    def _require_finite(name: str, value) -> float:
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be a real number, got {value!r}")
        if not math.isfinite(value):
            raise ValueError(f"{name} must be finite, got {value}")
        return value

    @staticmethod
    def _hold(key: str, value: float, held: List[Dict]) -> float:
        """Pencere dışındaki girdiyi en yakın kenara çeker ve KAYDEDER."""
        lo, hi = VALIDITY_RANGES[key]['range']
        tutulan = min(max(value, lo), hi)
        if tutulan != value:
            held.append({'input': key, 'submitted': float(value),
                         'held_at': float(tutulan), 'range': [lo, hi],
                         'source': VALIDITY_RANGES[key]['source']})
        return tutulan

    @staticmethod
    def _check_range(key: str, value: float, violations: List[str]) -> None:
        lo, hi = VALIDITY_RANGES[key]['range']
        if not lo <= value <= hi:
            violations.append(
                f"{key}={value:.4g} outside [{lo}, {hi}] — "
                f"{VALIDITY_RANGES[key]['source']}")

    @staticmethod
    def _ranges_summary() -> Dict:
        return {k: {'range': list(v['range']), 'source': v['source']}
                for k, v in VALIDITY_RANGES.items()}

    def _zero_particle_result(self, gamma_gas, mw_gas, cs) -> Dict:
        effective = self._effective_properties(0.0, gamma_gas, mw_gas, cs,
                                               None)
        return {
            'valid': True,
            'validity': {'violations': [], 'ranges': self._ranges_summary()},
            'two_phase_loss_pct': 0.0,
            'two_phase_loss_band_pct': [0.0, 0.0],
            'loss_mechanism': 'velocity_and_thermal_lag',
            'loss_reference_frame': (
                'no condensed phase: single-phase flow, two-phase loss is '
                'zero by definition'),
            'particle_diameter_um': None,
            'particle_diameter_basis': ('not_applicable: zero condensed '
                                        'mass fraction'),
            'effective_properties': effective,
            'not_modelled': list(NOT_MODELLED),
            'diagnostics': {'k_central': self._central_loss_coeff(),
                            'k_band': list(self.K_BAND),
                            'stokes_ratio': 0.0,
                            'size_factor': 0.0},
            'model_note': ('Zero condensed mass fraction — no particles, no '
                           'velocity/thermal lag, loss identically zero.'),
            '_basis': ('limit case of loss_pct = 100*K*beta*g(x) at '
                       'beta = 0'),
        }

    def _invalid_result(self, violations: List[str], d43_um, d43_basis,
                        effective) -> Dict:
        return {
            'valid': False,
            'validity': {'violations': list(violations),
                         'ranges': self._ranges_summary()},
            # Sessiz ekstrapolasyon yasağı: aralık dışı girdiye SAYI dönmez.
            'two_phase_loss_pct': None,
            'two_phase_loss_band_pct': None,
            'loss_mechanism': 'velocity_and_thermal_lag',
            'loss_reference_frame': 'not_evaluated: out-of-range inputs',
            'particle_diameter_um': (float(d43_um) if d43_um is not None
                                     else None),
            'particle_diameter_basis': d43_basis,
            'effective_properties': effective,
            'not_modelled': list(NOT_MODELLED),
            'diagnostics': {},
            'model_note': (
                'GEÇERSİZ ARALIK: one or more inputs fall outside the '
                'published data windows of the underlying correlations; no '
                'loss number is produced because that would be a silent '
                'extrapolation. See validity.violations.'),
            '_basis': 'validity guard (module docstring, VALIDITY_RANGES)',
        }


# ===========================================================================
# V310 / A11 — YARI TEK BOYUTLU GAZ + DAMLA NOZUL AKIŞI (gecikmeli iki faz)
# ===========================================================================
# Neden: yukarıdaki kestirim (SP-8039 Şekil 8 çapası) yalnız %0-40 oksit ve
# 25,4 mm üstü boğazda sayı üretir. KN-şeker egzozu ~%44 K2CO3 damlası taşır
# ve boğazı küçüktür: orada BAĞINTI değil AKIŞ çözülür. Model:
#   gaz      : ideal, sabit cp; süreklilik + momentum + enerji (1-B)
#   damla    : tek çap, küre; hız ve sıcaklık gecikmesi (iki akışkanlı)
#   sürükleme: Carlson & Hoglund, AIAA J. 2(11), 1964 — NASA SP-8039 Tablo I
#              (ref. 72) ve eş. (59), s. 66: tasarım ölçütünün önerdiği bağıntı
#   ısı geç. : aynı kaynak, NASA SP-8039 Tablo II (ref. 72)
#   viskozite: Bartz 1957 mu = 1,184e-7*M^0,5*T^0,6 Pa.s; Pr = 4g/(9g-5)
# Kayıp = 1 − Isp(gecikmeli)/Isp(gecikmesiz), AYNI nozul (A_t, eps), AYNI
# P_c ve P_a. Gecikmesiz akış: denge karışımının (gamma_mix, R_mix) kapalı
# biçimi (Sutton 9 Eş. 3-35..3-39). Kayıp c* ve C_F paylarına ayrılır.
#
# Çözüm: bağımsız değişken GAZ HIZIDIR. Verilen hız dizisi için gaz ve damla
# yürütülür, kesit süreklilikten ÇIKAR; konumlar gerçek nozul konturundan geri
# okunur ve yinelenir. Boğazdaki eyer noktası (1/(1−M²)) hiç doğmaz.

#: K2CO3(L) özgül ısısı: NASA CEA thermo.inp, "K2CO3(L) Liquid. Gurvich, 1982"
#: Cp/R = 24,71582811 (1173-6000 K sabit), M = 138,2055 g/mol.
K2CO3_MOLAR_MASS_KG_KMOL = 138.2055
K2CO3_LIQUID_CP_J_KG_K = (24.71582811 * R_UNIVERSAL
                          / K2CO3_MOLAR_MASS_KG_KMOL)

#: Damla malzemesi: yoğunluk [kg/m3], özgül ısı [J/(kg K)], molar kütle.
CONDENSED_PHASE_PROPERTIES = {
    'k2co3': {
        'density_kg_m3': 1800.0,
        'density_source': (
            'order-of-magnitude value for the molten salt above its 1174 K '
            'melting point; SOURCE NOT VERIFIED (Janz molten-salt tables not '
            'read). Its effect is small beside the droplet-size band: the '
            'relaxation time scales with density but with diameter squared'),
        'density_verified': False,
        'specific_heat_j_kg_k': K2CO3_LIQUID_CP_J_KG_K,
        'specific_heat_source': (
            'NASA CEA thermo.inp K2CO3(L), Gurvich 1982: Cp/R = 24.7158, '
            'constant above 1173 K'),
        'molar_mass_kg_kmol': K2CO3_MOLAR_MASS_KG_KMOL,
    },
    'al2o3': {
        'density_kg_m3': 2800.0,
        'density_source': (
            'order-of-magnitude value for molten alumina near 2700-3200 K; '
            'SOURCE NOT VERIFIED (primary melt-density data not read)'),
        'density_verified': False,
        'specific_heat_j_kg_k': AL2O3_LIQUID_CP_J_KG_K,
        'specific_heat_source': 'NIST-JANAF Al2O3 (cr,l), liquid',
        'molar_mass_kg_kmol': AL2O3_MOLAR_MASS_KG_KMOL,
    },
}

#: Hermsen çapının K2CO3'e uygulanması VARSAYIMDIR (bağıntı Al2O3 verisidir);
#: ölçülmüş K2CO3 damla çapı kaynağı bulunamadı. Bant: çarpan 0,5 ... 2.
#: Dayanak: NASA SP-8039 Şekil 9 ve 11'de aynı basınç/boğazda ölçülen Al2O3
#: ortalama çapları yaklaşık bu genişlikte saçılır (şekil okuması).
PARTICLE_DIAMETER_BAND_FACTORS = (0.5, 2.0)


class ParticleNozzleError(ValueError):
    """Gaz + damla nozul çözümünün reddedildiği girdi ya da yakınsamama."""


def _conical_contour(throat_radius_m, inlet_area_ratio, exit_area_ratio,
                     upstream_radius_ratio, downstream_radius_ratio,
                     convergent_half_angle_deg, divergent_half_angle_deg,
                     points=400):
    """Konik nozulun (x, r) konturu; x = 0 boğaz. Yaylar + teğet koniler."""
    rt = float(throat_radius_m)
    ru = upstream_radius_ratio * rt
    rd = downstream_radius_ratio * rt
    ac = math.radians(convergent_half_angle_deg)
    ad = math.radians(divergent_half_angle_deg)
    r_in = rt * math.sqrt(inlet_area_ratio)
    r_ex = rt * math.sqrt(exit_area_ratio)
    xs, rs = [], []
    # Yakınsak: yay (boğazdan geriye), sonra koni.
    r_yay = rt + ru * (1.0 - math.cos(ac))
    if r_yay >= r_in:
        th_son = math.acos(max(-1.0, 1.0 - (r_in - rt) / ru))
        koni = 0.0
    else:
        th_son = ac
        koni = (r_in - r_yay) / math.tan(ac)
    for i in range(points):
        if koni <= 0.0:
            break
        s = i / points
        xs.append(-ru * math.sin(th_son) - koni * (1.0 - s))
        rs.append(r_in - (r_in - r_yay) * s)
    for i in range(points):
        th = th_son * (1.0 - i / points)
        xs.append(-ru * math.sin(th))
        rs.append(rt + ru * (1.0 - math.cos(th)))
    xs.append(0.0)
    rs.append(rt)
    # Iraksak: yay, sonra koni.
    r_yay = rt + rd * (1.0 - math.cos(ad))
    if r_yay >= r_ex:
        th_son = math.acos(max(-1.0, 1.0 - (r_ex - rt) / rd))
        koni = 0.0
    else:
        th_son = ad
        koni = (r_ex - r_yay) / math.tan(ad)
    for i in range(1, points + 1):
        th = th_son * i / points
        xs.append(rd * math.sin(th))
        rs.append(rt + rd * (1.0 - math.cos(th)))
    for i in range(1, points + 1):
        if koni <= 0.0:
            break
        s = i / points
        xs.append(rd * math.sin(th_son) + koni * s)
        rs.append(r_yay + (r_ex - r_yay) * s)
    return xs, rs


def _equilibrium_mixture(beta, gamma_gas, r_gas, cs):
    """Denge (gecikmesiz) karışım: (gamma_mix, R_mix, cp_mix)."""
    cp_g = gamma_gas * r_gas / (gamma_gas - 1.0)
    cp_m = (1.0 - beta) * cp_g + beta * cs
    r_m = (1.0 - beta) * r_gas
    return cp_m / (cp_m - r_m), r_m, cp_m


def _isentropic_mach(area_ratio, gamma, supersonic):
    """Alan oranından Mach (ikiye bölme)."""
    def oran(m):
        return (1.0 / m) * ((2.0 / (gamma + 1.0))
                            * (1.0 + 0.5 * (gamma - 1.0) * m * m)
                            ) ** ((gamma + 1.0) / (2.0 * (gamma - 1.0)))
    lo, hi = (1.0, 60.0) if supersonic else (1e-6, 1.0)
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        buyuk = oran(mid) > area_ratio
        if supersonic == buyuk:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def _no_lag_performance(p0, t0, gamma, r, area_ratio, pa):
    """Gecikmesiz karışımın c* [m/s], C_F ve Isp [s] (kapalı biçim)."""
    c_star = math.sqrt(r * t0 / gamma) * (
        (gamma + 1.0) / 2.0) ** ((gamma + 1.0) / (2.0 * (gamma - 1.0)))
    m_e = _isentropic_mach(area_ratio, gamma, True)
    t_e = t0 / (1.0 + 0.5 * (gamma - 1.0) * m_e * m_e)
    p_e = p0 * (t_e / t0) ** (gamma / (gamma - 1.0))
    v_e = m_e * math.sqrt(gamma * r * t_e)
    flux = p0 / c_star                       # toplam debi / A_t
    isp_n_s_kg = v_e + (p_e - pa) * area_ratio / flux
    return {'c_star': c_star, 'cf': isp_n_s_kg / c_star,
            'isp_s': isp_n_s_kg / G_0, 'exit_pressure_pa': p_e,
            'exit_velocity': v_e, 'exit_temperature_k': t_e}


def solve_particle_nozzle(chamber_pressure_pa, chamber_temperature_k,
                          condensed_mass_fraction, particle_diameter_um,
                          throat_diameter_m, expansion_ratio,
                          gamma_gas, molecular_weight_gas,
                          particle_density_kg_m3, particle_specific_heat,
                          ambient_pressure_pa=0.0, inlet_area_ratio=6.0,
                          upstream_radius_ratio=1.5,
                          downstream_radius_ratio=0.4,
                          convergent_half_angle_deg=30.0,
                          divergent_half_angle_deg=15.0,
                          stations=420, max_iterations=40, tolerance=2e-5):
    """Gecikmeli gaz + damla nozul akışı (bkz. yukarıdaki bölüm künyesi).

    Dönüş: ``isp_loss_pct`` (gecikmesiz karışıma göre), ``c_star_loss_pct``,
    ``cf_loss_pct``, çıkış hızı/sıcaklık gecikmeleri, enerji artığı ve
    yineleme sayısı. ``ParticleNozzleError``: fizik dışı girdi ya da
    yakınsamayan çözüm (sayı uydurulmaz).
    """
    adlar = ('chamber_pressure_pa', 'chamber_temperature_k',
             'condensed_mass_fraction', 'particle_diameter_um',
             'throat_diameter_m', 'expansion_ratio', 'gamma_gas',
             'molecular_weight_gas', 'particle_density_kg_m3',
             'particle_specific_heat', 'inlet_area_ratio')
    degerler = (chamber_pressure_pa, chamber_temperature_k,
                condensed_mass_fraction, particle_diameter_um,
                throat_diameter_m, expansion_ratio, gamma_gas,
                molecular_weight_gas, particle_density_kg_m3,
                particle_specific_heat, inlet_area_ratio)
    for ad, v in zip(adlar, degerler):
        if not isinstance(v, (int, float)) or isinstance(v, bool) \
                or not math.isfinite(v) or v <= 0.0:
            raise ParticleNozzleError(f'{ad} must be finite and positive, '
                                      f'got {v!r}')
    beta = float(condensed_mass_fraction)
    if beta >= 1.0 or gamma_gas <= 1.0 or expansion_ratio <= 1.0 \
            or inlet_area_ratio <= 1.0:
        raise ParticleNozzleError(
            'need condensed_mass_fraction < 1, gamma_gas > 1, '
            'expansion_ratio > 1 and inlet_area_ratio > 1')
    p0, t0 = float(chamber_pressure_pa), float(chamber_temperature_k)
    pa = float(ambient_pressure_pa)
    d = float(particle_diameter_um) * 1e-6
    rho_s, cs = float(particle_density_kg_m3), float(particle_specific_heat)
    g = float(gamma_gas)
    r_g = R_UNIVERSAL / float(molecular_weight_gas)
    cp_g = g * r_g / (g - 1.0)
    phi = beta / (1.0 - beta)
    pr = 4.0 * g / (9.0 * g - 5.0)
    mu_k = 1.184e-7 * math.sqrt(float(molecular_weight_gas))
    g_m, r_m, _cp_m = _equilibrium_mixture(beta, g, r_g, cs)
    ref = _no_lag_performance(p0, t0, g_m, r_m, expansion_ratio, pa)

    rt = 0.5 * float(throat_diameter_m)
    xk, rk = _conical_contour(
        rt, inlet_area_ratio, expansion_ratio * 1.35, upstream_radius_ratio,
        downstream_radius_ratio, convergent_half_angle_deg,
        divergent_half_angle_deg)
    i_t = min(range(len(rk)), key=rk.__getitem__)
    alan = [(v / rt) ** 2 for v in rk]
    # Kesit → konum: iki kolda ayrı ayrı doğrusal ara değer.
    ses_alti = list(zip(alan[:i_t + 1], xk[:i_t + 1]))[::-1]
    ses_ustu = list(zip(alan[i_t:], xk[i_t:]))

    def konum(oran, kol):
        lo, hi = 0, len(kol) - 1
        if oran <= kol[0][0]:
            return kol[0][1]
        if oran >= kol[-1][0]:
            a0, x0 = kol[-2]
            a1, x1 = kol[-1]
            if a1 == a0:
                return x1
            return x1 + (oran - a1) * (x1 - x0) / (a1 - a0)
        while hi - lo > 1:
            m = (lo + hi) // 2
            if kol[m][0] <= oran:
                lo = m
            else:
                hi = m
        a0, x0 = kol[lo]
        a1, x1 = kol[hi]
        # sqrt(A − 1) içinde ara değer: boğazda r − rt ~ x^2.
        s0, s1 = math.sqrt(max(a0 - 1.0, 0.0)), math.sqrt(max(a1 - 1.0, 0.0))
        s = math.sqrt(max(oran - 1.0, 0.0))
        return x0 if s1 == s0 else x0 + (s - s0) * (x1 - x0) / (s1 - s0)

    # Hız dizisi: gecikmesiz girişten, çıkışın ötesine (kosinüs değil düzgün).
    m_in = _isentropic_mach(inlet_area_ratio, g_m, False)
    u_in = m_in * math.sqrt(g_m * r_m * t0 / (1 + 0.5 * (g_m - 1) * m_in ** 2))
    h_gaz = math.sqrt(2.0 * cp_g * t0)
    u_ust = min(ref['exit_velocity'] * 1.45, 0.97 * h_gaz)
    n = int(stations)
    u = [u_in + (u_ust - u_in) * i / (n - 1) for i in range(n)]

    # Başlangıç konumu: gecikmesiz karışımın kesiti.
    def kesit_gecikmesiz(v):
        t = t0 - v * v / (2.0 * g_m * r_m / (g_m - 1.0))
        if t <= 0.05 * t0:
            t = 0.05 * t0
        rho = (p0 / (r_m * t0)) * (t / t0) ** (1.0 / (g_m - 1.0))
        return 1.0 / (rho * v)

    a_dizi = [kesit_gecikmesiz(v) for v in u]
    h0 = cp_g * t0 + phi * cs * t0
    exp = math.exp
    sqrt = math.sqrt

    def konumla(a_d):
        """Kesit dizisi → (konumlar, A_min, i_min).

        En küçük kesit, tabanın çevresindeki noktalara (A/A_en küçük < 1,01)
        en küçük kareler parabolüyle bulunur: tek noktanın hatası konuma
        sqrt ile büyüyerek geri beslenirdi. Boğazın hemen çevresinde
        (A/A_min < 1,004) konum iki yandan doğrusal ara değerdir.
        """
        i_m = min(range(1, len(a_d) - 1), key=a_d.__getitem__)
        taban = a_d[i_m]
        i0 = i_m
        while i0 > 0 and a_d[i0 - 1] < 1.01 * taban:
            i0 -= 1
        i1 = i_m
        while i1 < len(a_d) - 1 and a_d[i1 + 1] < 1.01 * taban:
            i1 += 1
        i0, i1 = min(i0, max(i_m - 2, 0)), max(i1, min(i_m + 2, len(a_d) - 1))
        # y = c0 + c1 z + c2 z^2,  z = (i − i_m)
        s0 = s1 = s2 = s3 = s4 = t0_ = t1_ = t2_ = 0.0
        for i in range(i0, i1 + 1):
            z = float(i - i_m)
            y = a_d[i] / taban
            z2 = z * z
            s0 += 1.0
            s1 += z
            s2 += z2
            s3 += z2 * z
            s4 += z2 * z2
            t0_ += y
            t1_ += y * z
            t2_ += y * z2
        det = (s0 * (s2 * s4 - s3 * s3) - s1 * (s1 * s4 - s2 * s3)
               + s2 * (s1 * s3 - s2 * s2))
        c0 = (t0_ * (s2 * s4 - s3 * s3) - s1 * (t1_ * s4 - s3 * t2_)
              + s2 * (t1_ * s3 - s2 * t2_)) / det
        c1 = (s0 * (t1_ * s4 - s3 * t2_) - t0_ * (s1 * s4 - s2 * s3)
              + s2 * (s1 * t2_ - s2 * t1_)) / det
        c2 = (s0 * (s2 * t2_ - s3 * t1_) - s1 * (s1 * t2_ - s2 * t1_)
              + t0_ * (s1 * s3 - s2 * s2)) / det
        z_m = -0.5 * c1 / c2 if c2 > 0.0 else 0.0
        a_m = taban * (c0 + 0.5 * c1 * z_m) if c2 > 0.0 else taban
        yer = i_m + z_m
        x_d = [konum(v / a_m, ses_alti if i < yer else ses_ustu)
               for i, v in enumerate(a_d)]
        j0 = j1 = i_m
        while j0 > 0 and a_d[j0] < 1.004 * a_m:
            j0 -= 1
        while j1 < len(a_d) - 1 and a_d[j1] < 1.004 * a_m:
            j1 += 1
        for i in range(j0 + 1, j1):
            x_d[i] = (x_d[j0] + (x_d[j1] - x_d[j0]) * (i - j0) / (j1 - j0))
        return x_d, a_m, i_m

    x, a_min, i_min = konumla(a_dizi)
    onceki = None
    sonuc = None
    for yineleme in range(1, int(max_iterations) + 1):
        up, tp, t, lnp = u[0], t0, 0.0, 0.0
        t = t0 - (0.5 * u[0] ** 2 * (1.0 + phi)) / (cp_g + phi * cs)
        tp = t
        # giriş basıncı: gecikmesiz karışımın izentropisi
        lnp = math.log(p0) + g_m / (g_m - 1.0) * math.log(t / t0)
        h0 = cp_g * t + 0.5 * u[0] ** 2 + phi * (cs * tp + 0.5 * up ** 2)
        kesit = [r_g * t / (exp(lnp) * u[0])]
        durum = [(u[0], up, t, tp, exp(lnp))]
        for i in range(1, n):
            u0, u1 = u[i - 1], u[i]
            dx = x[i] - x[i - 1]
            if dx < 1e-12:
                dx = 1e-12
            up1, tp1, t1 = up, tp, t
            for _duz in range(3):
                um = 0.5 * (u0 + u1)
                upm = 0.5 * (up + up1)
                tm = 0.5 * (t + t1)
                tpm = 0.5 * (tp + tp1)
                p_m = exp(lnp)
                rho = p_m / (r_g * tm)
                mu = mu_k * tm ** 0.6
                fark = abs(um - upm)
                re = rho * fark * d / mu
                f_d, f_n = 1.0, 2.0
                if re > 1e-9:
                    ma = fark / sqrt(g * r_g * tm)
                    ust = 1.0 + 0.15 * re ** 0.687
                    if ma > 0.05:
                        ust *= 1.0 + exp(-0.427 / ma ** 4.63
                                         - 3.0 / re ** 0.88)
                    kn = ma / re
                    f_d = ust / (1.0 + kn * (3.82 + 1.28
                                             * exp(-1.25 / kn)))
                    nu0 = 2.0 + 0.459 * re ** 0.55 * pr ** 0.33
                    f_n = nu0 / (1.0 + 3.42 * kn / pr * nu0)
                tau_v = rho_s * d * d / (18.0 * mu * f_d)
                tau_t = rho_s * d * d * cs * pr / (6.0 * f_n * mu * cp_g)
                dt = dx / max(upm, 1e-3)
                # Doğrusal değişen gaz hızı/sıcaklığına üstel tam çözüm.
                e_v = exp(-dt / tau_v)
                egim = (u1 - u0) / dt
                up1 = u1 - tau_v * egim + (up - u0 + tau_v * egim) * e_v
                e_t = exp(-dt / tau_t)
                egim_t = (t1 - t) / dt
                tp1 = t1 - tau_t * egim_t + (tp - t + tau_t * egim_t) * e_t
                t1 = (h0 - 0.5 * u1 * u1
                      - phi * (cs * tp1 + 0.5 * up1 * up1)) / cp_g
                if t1 <= 0.0:
                    break
            if t1 <= 0.0:
                break
            # Momentum: dP = −rho_g u (du + phi dup)
            lnp -= (0.5 * (u0 + u1) * ((u1 - u0) + phi * (up1 - up))
                    / (r_g * 0.5 * (t + t1)))
            up, tp, t = up1, tp1, t1
            kesit.append(r_g * t / (exp(lnp) * u1))
            durum.append((u1, up, t, tp, exp(lnp)))
        m = len(kesit)
        if m < n:
            # Gaz bu hızlara çıkamıyor: diziyi ulaşılan hıza kısalt.
            u_ust = u[m - 1] * 0.995
            u = [u_in + (u_ust - u_in) * i / (n - 1) for i in range(n)]
            x, a_min, i_min = konumla([kesit_gecikmesiz(v) for v in u])
            onceki = None
            continue
        x_yeni, a_min, i_min = konumla(kesit)
        x = [0.5 * (a + b) for a, b in zip(x, x_yeni)]
        # Çıkış: A = eps * A_min
        hedef = expansion_ratio * a_min
        k = None
        for i in range(i_min + 1, n):
            if kesit[i] >= hedef:
                k = i
                break
        if k is None:
            u_ust = min(u[-1] * 1.08, 0.985 * h_gaz)
            if u_ust <= u[-1] * 1.0005:
                raise ParticleNozzleError(
                    'the expansion ratio is not reached inside the gas '
                    'velocity range of this chamber state')
            u = [u_in + (u_ust - u_in) * i / (n - 1) for i in range(n)]
            x, a_min, i_min = konumla([kesit_gecikmesiz(v) for v in u])
            onceki = None
            continue
        w = (hedef - kesit[k - 1]) / (kesit[k] - kesit[k - 1])
        ue, upe, te, tpe, pe = (a + w * (b - a) for a, b in
                                zip(durum[k - 1], durum[k]))
        gaz_debi = 1.0 / a_min               # gaz debisi / A_min
        toplam = gaz_debi * (1.0 + phi)
        isp = ((ue + phi * upe) / (1.0 + phi)
               + (pe - pa) * expansion_ratio / toplam)
        c_star = p0 / toplam
        artik = abs(cp_g * te + 0.5 * ue ** 2
                    + phi * (cs * tpe + 0.5 * upe ** 2) - h0) / h0
        sonuc = {'isp': isp, 'c_star': c_star, 'ue': ue, 'upe': upe,
                 'te': te, 'tpe': tpe, 'pe': pe, 'artik': artik}
        if onceki is not None and abs(isp - onceki) <= tolerance * abs(isp):
            break
        onceki = isp
    else:
        raise ParticleNozzleError(
            f'the gas-particle nozzle iteration did not converge in '
            f'{max_iterations} passes')
    isp_s = sonuc['isp'] / G_0
    cf = sonuc['isp'] / sonuc['c_star']
    return {
        'isp_lagged_s': isp_s, 'isp_no_lag_s': ref['isp_s'],
        'isp_loss_pct': 100.0 * (1.0 - isp_s / ref['isp_s']),
        'c_star_lagged_mps': sonuc['c_star'],
        'c_star_no_lag_mps': ref['c_star'],
        'c_star_loss_pct': 100.0 * (1.0 - sonuc['c_star'] / ref['c_star']),
        'cf_loss_pct': 100.0 * (1.0 - cf / ref['cf']),
        'exit_velocity_ratio': sonuc['upe'] / sonuc['ue'],
        'exit_gas_velocity_mps': sonuc['ue'],
        'exit_particle_velocity_mps': sonuc['upe'],
        'exit_gas_temperature_k': sonuc['te'],
        'exit_particle_temperature_k': sonuc['tpe'],
        'exit_pressure_pa': sonuc['pe'],
        'energy_residual': sonuc['artik'],
        'gamma_mixture': g_m, 'iterations': yineleme,
    }


# Modül seviyesinde hazır örnek — repo genelindeki desen (kurulum ucuz,
# motor importu tembel olduğundan yük yok).
two_phase_loss = TwoPhaseLoss()

"""Hibrit yakıt gerileme modelleri — ortak arayüz (bağlantı sözleşmesi v1).

Her model aynı iki çağrıyı taşır::

    model.rate_m_s(G_ox, G_total, x_m, D_h_m, P_pa)   -> float  [m/s]
    model.validity(G_ox, G_total, x_m, D_h_m, P_pa)   -> {'status', 'reason', ...}

``rate_array`` aynı hesabı numpy dizileriyle yapar; port yürüyüşü onu kullanır.
Akılar kg/(m²·s), basınç mutlak Pa'dır.

Modeller
--------
* :class:`PowerLawModel` — ``r = a·G^n``; yayımlanmış deneysel çift.
* :class:`MarxmanModel` — türbülanslı sınır tabaka + üfleme + ışınım bağlaşımı.
  AYAR KATSAYISI YOKTUR: üfleme sayısı B termokimyadan gelir.
* :class:`LiquefyingFuelModel` — eriyen yakıtta damla sürüklenmesi
  (Karabeyoglu, Altman, Cantwell 2002). Sürüklenme katsayısı ``a_ent``
  dışarıdan verilir; kaynaklı bir sayıya ulaşılamadı (bkz. sınıf notu).

Kaynaklar (erişim durumu)
-------------------------
[M65]  Marxman, 10th Symp. (Int.) on Combustion, 1965 ve Marxman, Wooldridge,
       Muzzy 1964. BİRİNCİL OKUNMADI; denklemler [W20]'de tam türetimiyle okundu.
[W20]  AIAA 2020-3758, hibrit gerileme kuramına giriş ("primer"), Eş. 9-20 ve
       23-30. Okundu (yerel PDF ``whitmore_primer.pdf``).
[Z06]  Zilliac & Karabeyoglu, AIAA 2006-4504: Tablo 2 (yasalar ve akı bantları),
       Tablo 3 (gazlaşma ısısı, yüzey sıcaklığı), Eş. 14 öncesi Re_D bandı. Okundu.
[J19]  Jens, Cantwell, Hubbard, J. Propul. Power 2019 (AIAA 2014-3848), Eş. 1-7:
       2002 sürüklenme modelinin denklemleri. Okundu.
[P05]  Karabeyoglu ve ark., US 6 880 326 B2: Tablo (parafin B özellikleri),
       α = 1,5, β = 2,0, C_B1 = 2/(2 + 1,25·B^0,75) (0 < B < 15). Okundu (web).
[K02]  Karabeyoglu, Altman, Cantwell, J. Propul. Power 18(3), 2002, 610-620.
       BİRİNCİL OKUNMADI (ücretli); [J19] ve [P05] üzerinden.
[TNF]  Sandia/TNF çalıştayı ışınım modeli: H2O ve CO2 Planck ortalama soğurma
       katsayıları, 300-2500 K. Okundu (web).
[FC16] Fraters & Cervone, J. Propul. Power 32 (2016): 500-700 kg/(m²·s) pratik
       tavan. HRMA'nın eşiği ``OX_FLUX_FLOODING_WARN_KG_M2S`` tek kaynaktan okunur.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

import numpy as np

from hrma.constants import P_SEA_LEVEL_PA, R_UNIVERSAL, STEFAN_BOLTZMANN
from hrma.data.propellant_database import (HTPB_N2O_SECOND_PUBLISHED_FIT,
                                           HYBRID_FUEL_DENSITY_KG_M3,
                                           HYBRID_REGRESSION_COEFFICIENTS,
                                           hybrid_regression_pair)

STATUS_OK = 'ok'
STATUS_OUT = 'out_of_range'
STATUS_NOT_EVALUATED = 'not_evaluated'

#: g/(cm²·s) -> kg/(m²·s)
GCM2S = 10.0


class RegressionInputError(ValueError):
    """Girdi eksik ya da fizik dışı; sayı üretilmez, yerine varsayılan konmaz."""

    def __init__(self, field_name, value, requirement):
        self.field = field_name
        super().__init__(f'{field_name} must be {requirement}; got {value!r}. '
                         'No regression rate was produced.')


class ModelNotEvaluated(ValueError):
    """Modelin kaynaklı girdisi yok (ör. yakıtın gazlaşma ısısı)."""


def _positive(value, name):
    """Skaler ya da dizi: hepsi sonlu ve > 0, yoksa :class:`RegressionInputError`."""
    try:
        arr = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        raise RegressionInputError(name, value, 'a positive finite number') from None
    if arr.size == 0 or not np.all(np.isfinite(arr)) or np.any(arr <= 0.0):
        raise RegressionInputError(name, value, 'a positive finite number')
    return arr


def high_flux_limit_kg_m2_s() -> float:
    """Yüksek akı uyarı eşiği. Tek kaynak hibrit motor modülüdür (sönme sınırı değil)."""
    from hrma.engines.hybrid_rocket_engine import OX_FLUX_FLOODING_WARN_KG_M2S
    return float(OX_FLUX_FLOODING_WARN_KG_M2S)


# --- Rejim haritası ----------------------------------------------------------
# Sutton & Biblarz 9. baskı Şekil 16-6: düşük akıda ışınım, ortada G^0,8, yüksek
# akıda gaz fazı kinetiği. Şekil NİTELDİR; sayı vermez. Sayılar şuradan gelir:
#: Q_r/Q_c bu oranı aşınca [W20] Eş. 26'nın verdiği artış %35'i geçer ve ısı
#: akısının çoğu ışınımdır; Eş. 26'nın "Q_r/Q_c küçük" varsayımı biter.
RADIATION_DOMINATED_RATIO = 1.0
#: Toplam artış bu payı geçince "ışınım belirgin" denir (rapor ölçüsü, fizik sınırı değil).
RADIATION_SIGNIFICANT_GAIN = 0.10


def radiation_coupling(q_ratio):
    """[W20] Eş. 26: ``exp(-Q_r/Q_c) + Q_r/Q_c`` (ışınım üflemeyi artırır, taşınımı kısar)."""
    q = np.asarray(q_ratio, dtype=float)
    return np.exp(-q) + q


def flux_regime(G_total, q_rad_over_q_conv=None) -> Dict:
    """Akı rejimi: ``radiation`` | ``diffusion`` | ``high_flux``.

    Yüksek akı sınırı bir SÖNME sınırı değildir: üstünde kararsızlık ve verim
    kaybı bildirilmiştir; N2O/PMMA'da 1370 kg/(m²·s)'ye kadar sönme görülmemiştir.
    Kinetik rejimde yayımlanan biçim ``r ∝ P^0,5·G^0,3·x^-0,2``'dir (Muzzy 1972,
    [W20] Eş. 30); katsayısı yayımlanmadığı için hız ÜRETİLMEZ.
    """
    g = float(_positive(G_total, 'G_total'))
    limit = high_flux_limit_kg_m2_s()
    if g > limit:
        return {'regime': 'high_flux', 'limit_kg_m2_s': limit,
                'basis': 'practical ceiling 500-700 kg/(m^2 s), Fraters & Cervone 2016'}
    if q_rad_over_q_conv is not None:
        q = float(q_rad_over_q_conv)
        gain = float(radiation_coupling(q)) - 1.0
        if q > RADIATION_DOMINATED_RATIO:
            return {'regime': 'radiation', 'q_rad_over_q_conv': q, 'rate_gain': gain}
        return {'regime': 'diffusion', 'q_rad_over_q_conv': q, 'rate_gain': gain,
                'radiation_significant': gain > RADIATION_SIGNIFICANT_GAIN}
    return {'regime': 'diffusion', 'q_rad_over_q_conv': None}


# --- Ortak taban -------------------------------------------------------------

class RegressionModel:
    """Sözleşme yüzü. Alt sınıf ``_rate`` ve ``_band_reasons`` yazar."""

    name = 'base'
    source = ''
    #: 'design' tasarım sayısı verebilir; 'diagnostic' yalnız tanı (öngörü sınavı tutmadı).
    role = 'design'
    #: Hız, yukarı akıştaki yakıt üretimine (G_total) bağlı mı?
    depends_on_total_flux = False

    def _rate(self, G_ox, G_total, x_m, D_h_m, P_pa):
        raise NotImplementedError

    def _band_reasons(self, G_ox, G_total, x_m, D_h_m, P_pa) -> list:
        raise NotImplementedError

    def _checked(self, G_ox, G_total, x_m, D_h_m, P_pa):
        return (_positive(G_ox, 'G_ox'), _positive(G_total, 'G_total'),
                _positive(x_m, 'x_m'), _positive(D_h_m, 'D_h_m'),
                _positive(P_pa, 'P_pa'))

    def rate_array(self, G_ox, G_total, x_m, D_h_m, P_pa):
        """Dizi yüzü; her öğe için hız [m/s]."""
        args = np.broadcast_arrays(*self._checked(G_ox, G_total, x_m, D_h_m, P_pa))
        return np.asarray(self._rate(*args), dtype=float)

    def rate_m_s(self, G_ox, G_total, x_m, D_h_m, P_pa) -> float:
        return float(self._rate(*self._checked(G_ox, G_total, x_m, D_h_m, P_pa)))

    def validity(self, G_ox, G_total, x_m, D_h_m, P_pa) -> Dict:
        """Geçerlilik kapısı. ``ok`` değilse ``reason`` doludur."""
        try:
            args = tuple(float(v) for v in
                         self._checked(G_ox, G_total, x_m, D_h_m, P_pa))
        except RegressionInputError as exc:
            return {'status': STATUS_NOT_EVALUATED, 'reason': str(exc),
                    'reasons': ['invalid_input']}
        found = self._band_reasons(*args)
        limit = high_flux_limit_kg_m2_s()
        if args[0] > limit:
            found.append(('high_flux', f'G_ox {args[0]:.0f} > {limit:.0f} kg/(m^2 s): '
                          'instability / finite-rate regime'))
        if not found:
            return {'status': STATUS_OK, 'reason': '', 'reasons': []}
        return {'status': STATUS_OUT, 'reason': '; '.join(t for _, t in found),
                'reasons': [c for c, _ in found]}


# --- 1. Güç yasası -----------------------------------------------------------

@dataclass(frozen=True)
class PowerLawModel(RegressionModel):
    """``r = a·G^n`` (SI). ``flux_basis``: 'ox' (deneysel çiftlerin tabanı) ya da 'total'."""

    a: float
    n: float
    name: str = 'power_law'
    source: str = ''
    flux_basis: str = 'ox'
    flux_band_kg_m2_s: Optional[Tuple[float, float]] = None
    band_basis: str = ''
    #: Bandın okunduğu akı; yerel yasada band hâlâ kaynağın G_ox bandıdır.
    band_flux: str = ''

    def __post_init__(self):
        _positive(self.a, 'a')
        if not (0.0 < float(self.n) <= 1.0):
            raise RegressionInputError('n', self.n, 'in (0, 1]')
        if self.flux_basis not in ('ox', 'total'):
            raise RegressionInputError('flux_basis', self.flux_basis, "'ox' or 'total'")

    @property
    def depends_on_total_flux(self):
        return self.flux_basis == 'total'

    def _rate(self, G_ox, G_total, x_m, D_h_m, P_pa):
        return self.a * (G_ox if self.flux_basis == 'ox' else G_total) ** self.n

    def _band_reasons(self, G_ox, G_total, x_m, D_h_m, P_pa):
        if self.flux_band_kg_m2_s is None:
            return [('no_published_band', 'the source fit publishes no flux band')]
        lo, hi = self.flux_band_kg_m2_s
        g = G_ox if (self.band_flux or self.flux_basis) == 'ox' else G_total
        if lo <= g <= hi:
            return []
        return [('flux_band', f'G {g:.1f} outside {lo:g}-{hi:g} kg/(m^2 s) '
                 f'({self.band_basis})')]


#: HTPB/N2O önerilen çift: Doran ve ark. 2007, r[mm/s] = 0,417·G[g/cm²s]^0,347.
#: 3.1.0'da (karar K1) ürün çifti de budur; ``'proposed'`` anahtarı eski çağrılar içindir.
#: Kanıt ``tools/hibrit_dogruluk/RAPOR.md``.
HTPB_PROPOSED_A = 0.417e-3 * 10.0 ** (-0.347)
HTPB_PROPOSED_N = 0.347
HTPB_PROPOSED_SOURCE = ('Doran et al. 2007 (AIAA 2007-5352) as plotted in Rezaei 2018 '
                        'Fig. 11: 0.417*G^0.347; primary paper not read')

#: Bağımsız HTPB/N2O kayıtlarının akı aralığı (Rezaei, Carmicino, Heydari; 46 nokta).
#: Kaynak fitin kendi bandı DEĞİLDİR; o yayımlanmamıştır.
HTPB_TESTED_BAND = (3.2 * GCM2S, 25.9 * GCM2S)

#: [Z06] Tablo 2 akı bantları [g/(cm²·s)].
_Z06_BANDS = {'paraffin': (1.6, 36.9), 'pe': (7.7, 26.1), 'pmma': (3.3, 26.6)}


def power_law_for_fuel(fuel_key: str, pair: str = 'product',
                       oxidizer: Optional[str] = None) -> PowerLawModel:
    """Yakıtın güç yasası. ``pair``: 'product' (ürün tablosu) | 'proposed' (yalnız HTPB).

    ``oxidizer`` verilirse o ikilinin çifti ve bandı döner (HTPB + oksijen)."""
    if fuel_key not in HYBRID_REGRESSION_COEFFICIENTS:
        raise ModelNotEvaluated(f'no regression pair for fuel {fuel_key!r}')
    if pair == 'proposed':
        if fuel_key != 'htpb':
            raise ModelNotEvaluated(f'no proposed pair for fuel {fuel_key!r}')
        return PowerLawModel(HTPB_PROPOSED_A, HTPB_PROPOSED_N, 'power_law_htpb_proposed',
                             HTPB_PROPOSED_SOURCE, 'ox', HTPB_TESTED_BAND,
                             'flux range of the independent HTPB/N2O records')
    if pair != 'product':
        raise RegressionInputError('pair', pair, "'product' or 'proposed'")
    row = hybrid_regression_pair(fuel_key, oxidizer)
    citation = row['citation'] or 'unvalidated'
    if row['flux_band_kg_m2_s']:
        band, basis = row['flux_band_kg_m2_s'], row['band_basis']
    elif fuel_key == 'htpb':
        band, basis = HTPB_TESTED_BAND, 'flux range of the independent HTPB/N2O records'
    elif fuel_key in _Z06_BANDS:
        band = tuple(GCM2S * v for v in _Z06_BANDS[fuel_key])
        basis = 'Zilliac & Karabeyoglu 2006, Table 2'
    else:
        band, basis = None, ''
    name = f'power_law_{fuel_key}' + ('_oxygen' if row['fit_oxidizer'] else '')
    return PowerLawModel(float(row['a']), float(row['n']), name,
                         citation, 'ox', band, basis)


#: Sınanan akı bandının sahibi yakıtlar: band içindeki ateşlemeler HRMA kayıtlarıdır.
_TESTED_BANDS = {'htpb': (HTPB_TESTED_BAND, 'independent HTPB/N2O firings in the HRMA records '
                          '(Rezaei, Carmicino, Heydari; 46 points)')}


def tested_flux_assessment(fuel_key: str, G_ox_initial: float,
                           G_ox_final: Optional[float] = None,
                           oxidizer: Optional[str] = None) -> Dict:
    """Motorun akı aralığı, gerileme yasasının SINANDIĞI band içinde mi?

    ``status``: ``ok`` (bütünü bandın içinde) | ``extrapolated`` (bir ucu dışında, pratik üst
    sınırın altında) | ``rejected`` (başlangıç akısı üst sınırın üstünde: kinetik rejimin
    yayımlanmış katsayısı yok, hız üretilmez) | ``not_evaluated`` (yakıtın bandı bilinmiyor).
    HTPB'de band dışındaki belirsizlik uydurulmaz; iki kaynaklı ölçü yazılır:
    ``fit_spread_pct`` yayımlanmış iki uyarlamanın o akıdaki farkıdır (eğriler ~520'de
    kesişir, küçük olması doğruluk kanıtı DEĞİLDİR); ``slope_spread_pct`` yasa band ucundan
    öteye ikinci uyarlamanın üssüyle uzasaydı hızın ne kadar değişeceğidir. İkisi de
    N2O içindir; ``oxidizer`` oksijense (HTPB) band o çiftindir ve ikisi boş kalır.
    """
    g0 = float(_positive(G_ox_initial, 'G_ox_initial'))
    g1 = g0 if G_ox_final is None else float(_positive(G_ox_final, 'G_ox_final'))
    limit = high_flux_limit_kg_m2_s()
    out = {'flux_initial_kg_m2_s': g0, 'flux_final_kg_m2_s': g1, 'limit_kg_m2_s': limit,
           'band_kg_m2_s': None, 'band_basis': None, 'fit_spread_pct': None,
           'slope_spread_pct': None, 'warnings': []}
    own = (hybrid_regression_pair(fuel_key, oxidizer)
           if fuel_key in HYBRID_REGRESSION_COEFFICIENTS else None)
    if own and own['flux_band_kg_m2_s']:
        band = own['flux_band_kg_m2_s']
        basis = f"flux range of the published fit ({own['band_basis']})"
    elif fuel_key in _TESTED_BANDS:
        band, basis = _TESTED_BANDS[fuel_key]
    elif fuel_key in _Z06_BANDS:
        band = tuple(GCM2S * v for v in _Z06_BANDS[fuel_key])
        basis = 'flux range of the published fit (Zilliac & Karabeyoglu 2006, Table 2)'
    else:
        band, basis = None, None
    out.update(band_kg_m2_s=band, band_basis=basis)
    if fuel_key == 'htpb' and not own['fit_oxidizer']:
        law, second = power_law_for_fuel('htpb'), HTPB_N2O_SECOND_PUBLISHED_FIT
        out['fit_spread_pct'] = 100.0 * (second['a'] * g0 ** second['n']
                                         / (law.a * g0 ** law.n) - 1.0)
        edge = min(max(g0, band[0]), band[1])
        out['slope_spread_pct'] = 100.0 * ((g0 / edge) ** (second['n'] - law.n) - 1.0)
    params = {'g0': round(g0), 'g1': round(g1), 'limit': round(limit)}
    if g0 > limit:
        return dict(out, status='rejected', reason=(
            'initial oxidizer flux above the practical ceiling; no published coefficient for '
            'the kinetic regime, so no regression rate is produced'), warnings=[{
                'code': 'warn.hybrid.flux_above_ceiling', 'severity': 'critical',
                'params': params, 'fallback':
                'The initial oxidizer flux {g0} kg/(m²·s) is above {limit}. Regression there is '
                'limited by chemistry and no published coefficient exists, so HRMA gives no '
                'regression rate. Use a larger port.'}])
    if band is None:
        return dict(out, status='not_evaluated',
                    reason='no published or tested flux band for this fuel')
    if band[0] <= min(g0, g1) and max(g0, g1) <= band[1]:
        return dict(out, status='ok', reason='')
    params.update(lo=round(band[0]), hi=round(band[1]))
    code, fallback = ('warn.hybrid.flux_outside_tested_band',
                      'The oxidizer flux runs from {g0} to {g1} kg/(m²·s); the regression law '
                      'was tested between {lo} and {hi}. Outside that range it is an '
                      'extrapolation.')
    if out['slope_spread_pct']:
        params['spread'] = round(abs(out['slope_spread_pct']))
        code = 'warn.hybrid.flux_outside_tested_band_htpb'
        fallback += (' With the exponent of the other published HTPB/N₂O fit the initial rate '
                     'would differ by {spread} %.')
    return dict(out, status='extrapolated', reason='outside the tested flux band',
                warnings=[{'code': code, 'severity': 'warning', 'params': params,
                           'fallback': fallback}])


def space_average_factor(n: float, of_ratio: float) -> float:
    """r̄/(a·G_ox^n), yerel yasa ``r = a·G_total^n`` iken (boy üssü m = 0).

    Karabeyoglu, Cantwell & Zilliac, J. Propul. Power 23(4), 2007, Eş. 8-15'in m = 0
    hâli: ``(1−n)/(O/F) / [(1 + 1/(O/F))^(1−n) − 1]``. O/F -> ∞ için 1.
    """
    inv = 1.0 / float(_positive(of_ratio, 'of_ratio'))
    if n == 1.0:
        return inv / math.log1p(inv)
    return (1.0 - n) * inv / math.expm1((1.0 - n) * math.log1p(inv))


def local_law_from_average(law: PowerLawModel, of_reference: float) -> PowerLawModel:
    """Boy-ortalamalı ``G_ox`` yasasını yerel ``G_total`` yasasına çevirir.

    Yayımlanan çiftler uzay ortalamasıdır; olduğu gibi yürütülürse D(x) düz çıkar.
    Yerel yasa, ``of_reference``'ta aynı ortalamayı verir ve eksen boyunca akı artışını
    taşır. Kaynağın O/F'si bilinmiyorsa tasarım O/F'si verilir; başka O/F'de ortalama
    en çok yüzde birkaç kayar. Giriş bölgesi etkisi içermez.
    """
    if law.flux_basis != 'ox':
        raise RegressionInputError('law.flux_basis', law.flux_basis, "'ox'")
    return PowerLawModel(
        law.a / space_average_factor(law.n, of_reference), law.n, law.name + '_local',
        f'{law.source}; localised at O/F {of_reference:g} with Karabeyoglu 2007 (m = 0)',
        'total', law.flux_band_kg_m2_s, law.band_basis, 'ox')


# --- 2. Termokimyadan üfleme sayısı ------------------------------------------

@dataclass(frozen=True)
class FuelSurface:
    """Yakıt yüzeyinin kaynaklı özellikleri."""
    heat_of_gasification_j_kg: float
    surface_temperature_k: float
    source: str


#: [Z06] Tablo 3. ABS, PLA ve metaller için kaynaklı sayı yok -> hesap yapılmaz.
FUEL_SURFACE = {
    'htpb': FuelSurface(1.812e6, 935.0, 'Zilliac & Karabeyoglu 2006, Table 3'),
    'pe': FuelSurface(2.200e6, 840.0, 'Zilliac & Karabeyoglu 2006, Table 3 (HDPE)'),
    'pmma': FuelSurface(0.966e6, 500.0, 'Zilliac & Karabeyoglu 2006, Table 3'),
}

#: [TNF] Planck ortalama soğurma katsayısı [1/(m·atm)], 300-2500 K;
#: a = Σ c_j·(1000/T)^j.
_PLANCK_H2O = (-0.23093, -1.12390, 9.41530, -2.99880, 0.51382, -1.86840e-5)
_PLANCK_CO2 = (18.741, -121.310, 273.500, -194.050, 56.310, -5.8169)
PLANCK_T_MAX_K = 2500.0


def planck_mean_absorption(temperature_k: float, x_h2o: float, x_co2: float) -> float:
    """κ_P [1/(m·atm toplam basınç)]. T > 2500 K'de katsayı 2500 K'de tutulur."""
    u = 1000.0 / min(float(temperature_k), PLANCK_T_MAX_K)
    h2o = sum(c * u ** j for j, c in enumerate(_PLANCK_H2O))
    co2 = sum(c * u ** j for j, c in enumerate(_PLANCK_CO2))
    return x_h2o * h2o + x_co2 * co2


@dataclass(frozen=True)
class FlameState:
    """Alev levhasının ve sınır tabaka gazının durumu (tek B için gereken her şey)."""
    temperature_k: float
    enthalpy_drop_j_kg: float       # alev -> yüzey, toplam entalpi
    viscosity_pa_s: float           # yığın sıcaklığında
    molecular_weight_kg_kmol: float
    x_h2o: float
    x_co2: float
    of_flame: float
    bulk_temperature_k: float
    basis: str = field(default='')


def flame_state(fuel_key: str, oxidizer_key: str, pressure_pa: float,
                surface_temperature_k: float) -> FlameState:
    """Alev levhası: stokiyometrik O/F'de denge ([Z06] s. 11'in seçimi).

    ``Δh`` = denge alev entalpisi − aynı elementlerin yüzey sıcaklığındaki denge
    entalpisi (yeniden birleşme ısısı dahil; Le = 1 Reynolds benzeşimi toplam
    entalpiyle kurulur). Viskozite, ``(T_f + T_s)/2``'de karışım değeridir.
    """
    import cantera as ct
    from hrma.engines.combustion_analysis import CombustionAnalyzer

    p = float(_positive(pressure_pa, 'pressure_pa'))
    solver = CombustionAnalyzer()
    of_st = float(solver._calculate_stoichiometric_of({fuel_key: 100}, oxidizer_key))
    chamber = solver.analyze_combustion({fuel_key: 100}, oxidizer_key, of_st,
                                        p / 1e5)['compositions']['chamber']
    gas = ct.Solution('gri30.yaml')
    x = {k: v['mole_fraction'] for k, v in chamber['species'].items()
         if k in gas.species_names}
    gas.TPX = chamber['temperature'], p, x
    h_flame = gas.enthalpy_mass
    t_flame, mw = gas.T, gas.mean_molecular_weight
    t_bulk = 0.5 * (t_flame + surface_temperature_k)
    gas.TP = t_bulk, p
    mu = gas.viscosity
    gas.TP = surface_temperature_k, p
    gas.equilibrate('TP')
    return FlameState(t_flame, h_flame - gas.enthalpy_mass, mu, mw,
                      x.get('H2O', 0.0), x.get('CO2', 0.0), of_st, t_bulk,
                      'stoichiometric equilibrium flame sheet, Cantera gri30')


def flame_velocity_ratio(of_flame: float, dh_over_hg: float, k_oxe: float = 1.0) -> float:
    """u_e/u_alev, [W20] Eş. 14 (Marxman ve ark. 1964)."""
    return (k_oxe + (of_flame + k_oxe) * dh_over_hg) / (of_flame * dh_over_hg)


def blowing_number(flame: FlameState, heat_of_gasification_j_kg: float) -> float:
    """B = (u_e/u_alev)·Δh/h_g, [W20] Eş. 12."""
    ratio = flame.enthalpy_drop_j_kg / heat_of_gasification_j_kg
    return flame_velocity_ratio(flame.of_flame, ratio) * ratio


# --- 3. Marxman + ışınım -----------------------------------------------------

#: [W20] Eş. 9: C_f0/2 = C_H0 = 0,03·Re_x^-0,2 (düz levha, üflemesiz).
STANTON_COEFFICIENT = 0.03
#: C_f/C_f0'ın iki yazılışı ve bantları. 'curve_fit' = 1,2·B^-0,77 ([W20] Eş. 16,
#: bandı [Z06] s. 10): 0,03·1,2 = 0,036, yani bilinen ``0,036·G·Re_x^-0,2·B^0,23``.
#: 'full' = Marxman 1965'in kapalı biçimi ([W20] Eş. 15); [W20] Şekil 2'de Mickley-
#: Davis ve Tewfick verisiyle 0,1-100'de çizilidir. N2O/HTPB'de B ~3 çıktığı
#: (azot seyreltmesi) ve 'curve_fit' bandının dışında kaldığı için varsayılan 'full'.
MARXMAN_B_BANDS = {'full': (0.1, 100.0), 'curve_fit': (5.0, 100.0)}


def blocking_ratio(b, form='full'):
    """C_H/C_H0: üflemenin ısı akısını kesme oranı."""
    b = np.asarray(b, dtype=float)
    if form == 'curve_fit':
        return 1.2 * b ** -0.77
    return (np.log1p(b) / b) ** 0.8 * (
        (1.0 + 1.3 * b + 4.0 * b ** 2 / 11.0) / ((1.0 + b) * (1.0 + 0.5 * b) ** 2)) ** 0.2


#: Sınır tabaka kökeni. 'flat_plate' = [W20] Eş. 9 (Re_x; varsayılan). 'pipe' = [Z06]
#: Eş. 6 ve 9: ``St_D = 0,021·Pr^-0,6·Re_D^k/(T_s/T_b)^0,29`` (Pr = 1 alınır, bildirinin
#: kendi seçimi), engelleme ``1,2·(β/1,22)^-0,77``'nin boru hâli 1,03·B^-0,77 (s. 10, 5 < B < 100).
PIPE_STANTON_COEFFICIENT = 0.021
PIPE_TEMPERATURE_EXPONENT = 0.29
PIPE_BLOCKING_COEFFICIENT = 1.03
PIPE_REYNOLDS_EXPONENT = -0.2
PIPE_CENTRELINE_FACTOR = 1.22
#: [Z06] Eş. 7: giriş (ayrılma) bölgesi ``1 + C1·Re_D^-0,22·e^(−0,4x/D)``, C1 = 2,0.
#: C1 bildiride YARGIYLA seçilmiştir (şekil verisi 34,6 ister); ölçüm değildir.
ENTRANCE_C1, ENTRANCE_RE_EXPONENT, ENTRANCE_DECAY = 2.0, -0.22, 0.4
#: [Z06] Tablo 3: piroliz etkinleşme enerjisi [J/mol] (Eş. 23 için).
PYROLYSIS_ACTIVATION_J_MOL = {'pmma': 160e3, 'pe': 264e3, 'htpb': 203e3}


def pyrolysis_reynolds_exponent(fuel_key: str) -> float:
    """[Z06] Eş. 23: ``k = −0,005·E_a/(R_u·T_s) − 0,08`` (bildiri "fizik dayanağı zayıf" der)."""
    surface = FUEL_SURFACE[fuel_key]
    return (-0.005 * PYROLYSIS_ACTIVATION_J_MOL[fuel_key]
            / (1e-3 * R_UNIVERSAL * surface.surface_temperature_k) - 0.08)


#: [Z06] s. 7: hibrit portunda beklenen Re_D 1e4-1e6, L/D 5-50.
REYNOLDS_D_MIN = 1.0e4
X_OVER_D_MAX = 50.0
#: Sonsuz silindirde ortalama ışın boyu, Hottel: 0,95·D.
MEAN_BEAM_LENGTH_FACTOR = 0.95


@dataclass(frozen=True)
class MarxmanModel(RegressionModel):
    """Türbülanslı sınır tabaka + üfleme + ışınım.

    ``radiation``: 'none' (yalnız taşınım) ya da 'gas' (H2O + CO2, Planck
    ortalaması; gaz ışınımının ÜST SINIRIDIR, çünkü doymuş bantlarda yayılımı
    fazla verir). İs ışınımı modellenmez: is hacim kesri için kaynaklı kestirim yok.
    """

    flame: FlameState
    fuel_density_kg_m3: float
    heat_of_gasification_j_kg: float
    surface_temperature_k: float
    radiation: str = 'none'
    blocking: str = 'full'
    name: str = 'marxman'
    source: str = 'Marxman 1965 via AIAA 2020-3758 Eq. 9-15, 23-26'
    #: 'flat_plate' (Re_x) | 'pipe' (Re_D, [Z06]). Ayrıştırma içindir; öngörü sınavını geçmedi.
    boundary_layer: str = 'flat_plate'
    entrance_effect: bool = False
    pipe_reynolds_exponent: float = PIPE_REYNOLDS_EXPONENT
    depends_on_total_flux = True
    #: Öngörü sınavı (F3/K5) tutmadı: tasarım sayısı güç yasasından gelir.
    role = 'diagnostic'

    def __post_init__(self):
        if self.radiation not in ('none', 'gas'):
            raise RegressionInputError('radiation', self.radiation, "'none' or 'gas'")
        if self.blocking not in MARXMAN_B_BANDS:
            raise RegressionInputError('blocking', self.blocking, "'full' or 'curve_fit'")
        if self.boundary_layer not in ('flat_plate', 'pipe'):
            raise RegressionInputError('boundary_layer', self.boundary_layer,
                                       "'flat_plate' or 'pipe'")

    @property
    def blowing_number(self) -> float:
        return blowing_number(self.flame, self.heat_of_gasification_j_kg)

    def entrance_factor(self, G_total, x_m, D_h_m):
        """[Z06] Eş. 7; ``entrance_effect`` kapalıysa 1."""
        if not self.entrance_effect:
            return 1.0
        re_d = G_total * D_h_m / self.flame.viscosity_pa_s
        return 1.0 + ENTRANCE_C1 * re_d ** ENTRANCE_RE_EXPONENT * np.exp(
            -ENTRANCE_DECAY * x_m / D_h_m)

    def convective_mass_flux(self, G_total, x_m, D_h_m=None):
        """ρ_f·r, yalnız taşınım [kg/(m²·s)]. ``D_h_m`` yalnız boru kökeni ve giriş
        teriminde gerekir."""
        if D_h_m is None and (self.entrance_effect or self.boundary_layer == 'pipe'):
            raise RegressionInputError('D_h_m', D_h_m, 'given for the pipe / entrance terms')
        b = self.blowing_number
        if self.boundary_layer == 'pipe':
            ratio = self.flame.enthalpy_drop_j_kg / self.heat_of_gasification_j_kg
            # φ_c 1,22 ile tanımlıdır ([Z06] s. 11): Δh/(φ_c·h_g) = B/1,22.
            st = (PIPE_STANTON_COEFFICIENT
                  * (G_total * D_h_m / self.flame.viscosity_pa_s) ** self.pipe_reynolds_exponent
                  / (self.surface_temperature_k / self.flame.bulk_temperature_k)
                  ** PIPE_TEMPERATURE_EXPONENT)
            flux = st * G_total * ratio * PIPE_BLOCKING_COEFFICIENT * (
                b / PIPE_CENTRELINE_FACTOR) ** -0.77
        else:
            re_x = G_total * x_m / self.flame.viscosity_pa_s
            flux = (STANTON_COEFFICIENT * G_total * re_x ** -0.2 * b
                    * blocking_ratio(b, self.blocking))
        if self.entrance_effect:
            flux = flux * self.entrance_factor(G_total, x_m, D_h_m)
        return flux

    def gas_emissivity(self, D_h_m, P_pa):
        kappa = planck_mean_absorption(self.flame.temperature_k, self.flame.x_h2o,
                                       self.flame.x_co2)
        path = MEAN_BEAM_LENGTH_FACTOR * np.asarray(D_h_m, float)
        return 1.0 - np.exp(-kappa * np.asarray(P_pa, float) / P_SEA_LEVEL_PA * path)

    def radiation_ratio(self, G_total, x_m, D_h_m, P_pa):
        """Q_r/Q_c; yüzey siyah kabul edilir (ε_w = 1, yine üst sınır yönünde)."""
        if self.radiation == 'none':
            return np.zeros_like(np.asarray(G_total, float))
        q_rad = STEFAN_BOLTZMANN * self.gas_emissivity(D_h_m, P_pa) * (
            self.flame.temperature_k ** 4 - self.surface_temperature_k ** 4)
        q_conv = (self.convective_mass_flux(G_total, x_m, D_h_m)
                  * self.heat_of_gasification_j_kg)
        return q_rad / q_conv

    def _rate(self, G_ox, G_total, x_m, D_h_m, P_pa):
        q = self.radiation_ratio(G_total, x_m, D_h_m, P_pa)
        return (self.convective_mass_flux(G_total, x_m, D_h_m) * radiation_coupling(q)
                / self.fuel_density_kg_m3)

    def _band_reasons(self, G_ox, G_total, x_m, D_h_m, P_pa):
        out = []
        b = self.blowing_number
        lo, hi = MARXMAN_B_BANDS[self.blocking]
        if not lo <= b <= hi:
            out.append(('blowing_number', f'B {b:.2f} outside {lo:g}-{hi:g}'))
        re_d = G_total * D_h_m / self.flame.viscosity_pa_s
        if re_d < REYNOLDS_D_MIN:
            out.append(('not_turbulent', f'Re_D {re_d:.2e} < 1e4'))
        if x_m / D_h_m > X_OVER_D_MAX:
            out.append(('fully_developed', f'x/D {x_m / D_h_m:.0f} > 50: '
                        'boundary layers have merged'))
        q = float(self.radiation_ratio(G_total, x_m, D_h_m, P_pa))
        if q > RADIATION_DOMINATED_RATIO:
            out.append(('radiation_dominated', f'Q_rad/Q_conv {q:.2f} > 1'))
        return out


def marxman_for_propellants(fuel_key: str, oxidizer_key: str, pressure_pa: float,
                            radiation: str = 'none',
                            blocking: str = 'full') -> MarxmanModel:
    """Kaynaklı yüzey özelliği olan yakıt için model; yoksa :class:`ModelNotEvaluated`."""
    surface = FUEL_SURFACE.get(fuel_key)
    if surface is None:
        raise ModelNotEvaluated(
            f'no sourced heat of gasification / surface temperature for {fuel_key!r}')
    flame = flame_state(fuel_key, oxidizer_key, pressure_pa, surface.surface_temperature_k)
    return MarxmanModel(flame, float(HYBRID_FUEL_DENSITY_KG_M3[fuel_key]),
                        surface.heat_of_gasification_j_kg,
                        surface.surface_temperature_k, radiation, blocking)


# --- 4. Sıvılaşan yakıt ------------------------------------------------------

@dataclass(frozen=True)
class MeltProperties:
    """Eriyen yakıtın ısıl özellikleri ([P05], parafin B, C31H64)."""
    melting_temperature_k: float = 339.6
    vaporization_temperature_k: float = 727.4
    initial_temperature_k: float = 300.0
    heat_of_fusion_j_kg: float = 167.2e3
    heat_of_vaporization_j_kg: float = 163.5e3
    solid_specific_heat_j_kg_k: float = 2.03e3
    liquid_specific_heat_j_kg_k: float = 2.92e3
    source: str = 'US 6880326 B2, property table, paraffin grade B'

    @property
    def total_heat_of_melting(self):
        """h_m: katıyı ısıt + erit."""
        return (self.heat_of_fusion_j_kg + self.solid_specific_heat_j_kg_k
                * (self.melting_temperature_k - self.initial_temperature_k))

    @property
    def liquid_heating(self):
        return self.liquid_specific_heat_j_kg_k * (
            self.vaporization_temperature_k - self.melting_temperature_k)

    @property
    def gasification(self):
        """h_e + L_v: tamamen buharlaşan yakıtın ısı gereksinimi."""
        return self.total_heat_of_melting + self.liquid_heating + self.heat_of_vaporization_j_kg


#: r_ent = a_ent·G^(2α)/r^β, [P05] Eş. 15: α ≈ 1,5, β ≈ 2,0.
ENTRAINMENT_ALPHA = 1.5
ENTRAINMENT_BETA = 2.0
#: [DM19] Di Martino, Carmicino, Mungiguerra & Savino, Aerospace 6(5) 56, 2019, Eş. 32-33
#: ve §5.3 (web sayfası okundu): ``r_s = a_ent·G³/r^1,5``; a_ent kendi P4 parafin/GOX
#: ateşlemelerine göre seçilmiş, ortalama gaz yoğunluğu 1,62 kg/m³. Başka motora
#: ``(ρ_ref/ρ_g)^1,5`` ile taşınır (dinamik basınç G²/2ρ'nun 1,5. kuvveti).
ENTRAINMENT_A_SOURCED = 2.1e-13            # m^8,5·s^0,5/kg³
ENTRAINMENT_BETA_SOURCED = 1.5
ENTRAINMENT_REFERENCE_DENSITY = 1.62       # kg/m³
#: Pürüzlülük düzeltmesi F_r = 1 + 14,1·ρ_g^0,4/(G^0,8·(T_g/T_v)^0,2) ([J19] Eş. 6).
ROUGHNESS_COEFFICIENT = 14.1
#: Basit üfleme düzeltmesi C_H/C_H0 = 2/(2 + 1,25·B^0,75), 0 < B < 15 ([P05]).
LOW_B_BAND = (0.0, 15.0)


def low_blowing_correction(b):
    return 2.0 / (2.0 + 1.25 * np.asarray(b, float) ** 0.75)


@dataclass(frozen=True)
class LiquefyingFuelModel(RegressionModel):
    """Buharlaşma + damla sürüklenmesi, [J19] Eş. 4-7 (kaynağı [K02])::

        r = r_v + r_ent
        r_v + [h_m + C_l·ΔT·(r_v/r)]/(h_e + L_v)·r_ent
            = F_r·C_H0·(C_H/C_H0)(B_g)·G·Δh'/(ρ_f·(h_e + L_v))
        r_ent = a_ent·G^(2α)/r^β

    ``B_g`` yalnız buhar üflemesidir (sürüklenen sıvı ısı akısını kesmez):
    ``B_g = ρ_f·r_v/(G·C_H)``. ``Δh' = (u_e/u_alev)·Δh``. Işınım kapalıdır.

    ``a_ent`` için iki yol: :func:`sourced_entrainment_model` yayımlanmış sayıyı
    ([DM19]) gaz yoğunluğuyla taşır; :func:`entrainment_from_law` bir güç yasasından
    tek noktada türetir (o yasanın kendi kampanyası bağımsız kanıt sayılmaz).
    Hangisi olduğu ``a_ent_basis`` alanında yazılıdır.
    """

    flame: FlameState
    fuel_density_kg_m3: float
    a_ent: float
    melt: MeltProperties = field(default_factory=MeltProperties)
    a_ent_basis: str = 'supplied by caller'
    flux_band_kg_m2_s: Optional[Tuple[float, float]] = None
    beta: float = ENTRAINMENT_BETA
    #: Verilirse a_ent bu gaz yoğunluğunda geçerlidir ve ``(ρ_ref/ρ_g)^α`` ile taşınır.
    reference_density_kg_m3: Optional[float] = None
    #: ρ_g'nin sıcaklığı: 'flame' ya da 'film' (alev ile yüzeyin ortalaması).
    density_temperature: str = 'flame'
    name: str = 'liquefying_entrainment'
    source: str = 'Karabeyoglu, Altman & Cantwell 2002 via Jens et al. 2019 Eq. 1-7'
    depends_on_total_flux = True
    #: Öngörü sınavı (F4/K4) tutmadı: parafinde tasarım sayısı SP-1a güç yasasından gelir.
    role = 'diagnostic'

    def __post_init__(self):
        value = float(self.a_ent)
        if not math.isfinite(value) or value < 0.0:
            raise RegressionInputError('a_ent', self.a_ent, 'a finite number >= 0')
        _positive(self.beta, 'beta')
        if self.density_temperature not in ('flame', 'film'):
            raise RegressionInputError('density_temperature', self.density_temperature,
                                       "'flame' or 'film'")

    def _gas_density(self, P_pa):
        return P_pa * self.flame.molecular_weight_kg_kmol / (
            R_UNIVERSAL * self.flame.bulk_temperature_k)

    def components(self, G_total, x_m, P_pa):
        """(r_v, r_ent, B_g): buharlaşma ve sürüklenme payları [m/s], buhar üfleme sayısı."""
        G, x, P = np.broadcast_arrays(*(np.asarray(v, float) for v in (G_total, x_m, P_pa)))
        melt, rho_f = self.melt, self.fuel_density_kg_m3
        ch0 = STANTON_COEFFICIENT * (G * x / self.flame.viscosity_pa_s) ** -0.2
        rough = 1.0 + ROUGHNESS_COEFFICIENT * self._gas_density(P) ** 0.4 / (
            G ** 0.8 * (self.flame.bulk_temperature_k
                        / melt.vaporization_temperature_k) ** 0.2)
        ratio = self.flame.enthalpy_drop_j_kg / melt.gasification
        dh = self.flame.enthalpy_drop_j_kg * flame_velocity_ratio(self.flame.of_flame, ratio)
        ent = self.a_ent * G ** (2.0 * ENTRAINMENT_ALPHA)
        beta = self.beta
        if self.reference_density_kg_m3 is not None:
            t_gas = (self.flame.temperature_k if self.density_temperature == 'flame'
                     else self.flame.bulk_temperature_k)
            rho_gas = P * self.flame.molecular_weight_kg_kmol / (R_UNIVERSAL * t_gas)
            ent = ent * (self.reference_density_kg_m3 / rho_gas) ** ENTRAINMENT_ALPHA

        def blocked(r_v):
            # B_g·f(B_g) = c = ρ·r_v/(G·C_H0)  ->  B = c·(1 + 0,625·B^0,75). Dışbükey;
            # Newton üst sınırdan (max(2c, (1,25c)^4)) başlayınca tek yönlü yakınsar.
            c = np.maximum(rho_f * r_v / (G * ch0), 1e-14)
            bg = np.maximum(2.0 * c, (1.25 * c) ** 4)
            for _ in range(16):
                bg = bg - (bg - c * (1.0 + 0.625 * bg ** 0.75)) / (
                    1.0 - 0.46875 * c * bg ** -0.25)
            return low_blowing_correction(bg), bg

        def balance(r):
            r_ent = np.minimum(ent / r ** beta, r)
            r_v = r - r_ent
            need = r_v * melt.gasification + r_ent * (
                melt.total_heat_of_melting + melt.liquid_heating * r_v / r)
            f, bg = blocked(r_v)
            return rho_f * need - rough * ch0 * f * G * dh, r_v, r_ent, bg

        # Parantezli Illinois yöntemi: artık r'de monoton artar.
        lo = np.maximum(ent ** (1.0 / (1.0 + beta)), 1e-9)  # r_v = 0
        hi = np.maximum(lo * 2.0, 1e-3)
        f_lo, f_hi = balance(lo)[0], balance(hi)[0]
        for _ in range(60):
            grow = f_hi < 0.0
            if not np.any(grow):
                break
            hi = np.where(grow, 2.0 * hi, hi)
            f_hi = balance(hi)[0]
        side = np.zeros_like(lo)
        for _ in range(80):
            mid = np.where(f_hi - f_lo > 0.0, (lo * f_hi - hi * f_lo)
                           / np.where(f_hi - f_lo > 0.0, f_hi - f_lo, 1.0), 0.5 * (lo + hi))
            f_mid = balance(mid)[0]
            low = f_mid < 0.0
            f_hi = np.where(low & (side < 0), 0.5 * f_hi, f_hi)
            f_lo = np.where(~low & (side > 0), 0.5 * f_lo, f_lo)
            lo, f_lo = np.where(low, mid, lo), np.where(low, f_mid, f_lo)
            hi, f_hi = np.where(low, hi, mid), np.where(low, f_hi, f_mid)
            side = np.where(low, -1.0, 1.0)
            if np.all(np.abs(f_mid) <= 1e-13 * rough * ch0 * G * dh):
                break
        _, r_v, r_ent, bg = balance(mid)
        return r_v, r_ent, bg

    def _rate(self, G_ox, G_total, x_m, D_h_m, P_pa):
        r_v, r_ent, _ = self.components(G_total, x_m, P_pa)
        return r_v + r_ent

    def _band_reasons(self, G_ox, G_total, x_m, D_h_m, P_pa):
        out = []
        _, _, b = self.components(G_total, x_m, P_pa)
        if float(b) >= LOW_B_BAND[1]:
            out.append(('blowing_number', f'B_g {float(b):.1f} >= 15'))
        if G_total * D_h_m / self.flame.viscosity_pa_s < REYNOLDS_D_MIN:
            out.append(('not_turbulent', 'Re_D < 1e4'))
        if x_m / D_h_m > X_OVER_D_MAX:
            out.append(('fully_developed', 'x/D > 50'))
        if self.flux_band_kg_m2_s is None:
            out.append(('no_published_band', 'a_ent carries no flux band'))
        else:
            lo, hi = self.flux_band_kg_m2_s
            if not lo <= G_ox <= hi:
                out.append(('flux_band', f'G_ox {G_ox:.0f} outside {lo:g}-{hi:g}'))
        return out


def sourced_entrainment_model(fuel_density_kg_m3: float, oxidizer_key: str = 'gox',
                              pressure_pa: float = 30e5,
                              melt: MeltProperties = MeltProperties(),
                              flame: Optional[FlameState] = None) -> LiquefyingFuelModel:
    """Parafin için yayımlanmış ``a_ent`` ([DM19]) ve yoğunluk taşımasıyla sürüklenme modeli."""
    flame = flame or flame_state('paraffin', oxidizer_key, pressure_pa,
                                 melt.vaporization_temperature_k)
    return LiquefyingFuelModel(
        flame, fuel_density_kg_m3, ENTRAINMENT_A_SOURCED, melt,
        'Di Martino et al., Aerospace 6(5) 56, 2019: 2.1e-13 m^8.5 s^0.5/kg^3 at '
        '1.62 kg/m^3, scaled with (rho_ref/rho)^1.5', None, ENTRAINMENT_BETA_SOURCED,
        ENTRAINMENT_REFERENCE_DENSITY)


def entrainment_from_law(flame: FlameState, fuel_density_kg_m3: float, law: PowerLawModel,
                         G_ox: float, G_total: float, x_m: float, P_pa: float,
                         melt: MeltProperties = MeltProperties()) -> LiquefyingFuelModel:
    """``a_ent``'i, modelin tek noktada ``law`` hızını vermesi koşulundan çıkarır.

    Tek serbest sayı tek yayımlanmış noktaya bağlanır; eğim, ölçek ve basınç
    etkisi modelin öngörüsü olarak kalır.
    """
    target = law.rate_m_s(G_ox, G_total, x_m, 1.0, P_pa)
    lo, hi = -30.0, 0.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        trial = LiquefyingFuelModel(flame, fuel_density_kg_m3, 10.0 ** mid, melt)
        if trial.rate_m_s(G_ox, G_total, x_m, 1.0, P_pa) < target:
            lo = mid
        else:
            hi = mid
    a_ent = 10.0 ** (0.5 * (lo + hi))
    fitted = LiquefyingFuelModel(flame, fuel_density_kg_m3, a_ent, melt)
    got = fitted.rate_m_s(G_ox, G_total, x_m, 1.0, P_pa)
    if abs(got / target - 1.0) > 1e-6:
        raise ModelNotEvaluated('entrainment coefficient could not reproduce the anchor '
                                f'point: law {target:.4e}, model {got:.4e} m/s')
    return LiquefyingFuelModel(
        flame, fuel_density_kg_m3, a_ent, melt,
        f'anchored to {law.name} at G_ox={G_ox:.1f} kg/(m^2 s), x={x_m:.3f} m; '
        'not an independent constant', law.flux_band_kg_m2_s)

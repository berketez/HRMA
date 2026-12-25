"""Soğutmalı bakır astarın ateşleme ömrü (V310 / A8 ASTAR ÖMRÜ, karar K11).

Soru: sıcak bakır astar her ateşlemede akıyorsa kaç ateşleme dayanır?

YOL
---
1. Kesit: ``hrma.fea3d.cases_liner_life`` (kanalın yarım adımı, zamana bağlı
   ısı iletimi + çevrimli elastoplastik çözüm). Çıktı: oturmuş çevrimin
   eşdeğer birim uzama aralığı Δε_eş, yeri, çevrim başına incelme.
2. Yorulma: alaşımın TEK EKSENLİ düşük çevrimli yorulma deneylerine
   (``hrma/data/liner_fatigue_records.json``) oturtulan
   Δε = A·N^−a  (log–log en küçük kareler, saçılımıyla). Deney aralığının
   dışına uzatma işaretlenir.
3. BANT: (a) akma tablosunun iki ucu, (b) ateşleme rampasının iki ucu,
   (c) deney saçılımı (±2 standart sapma), (d) geçerleme payı: NASA'nın
   ateşlenen silindir ve odalarında ölçüm / hesap oranının en kötü hâli
   (``validation_factors``). (c) ve (d) bağımsızdır, ln N'de karelerinin
   toplamının kökü alınır. Tek sayı yayımlanmaz.

KAYIT YOKSA ÖMÜR YOK: alaşımın yorulma kaydı bulunmuyorsa
``status = 'not_evaluated'`` ve gereken belge yazılır. Yalnız yakın alaşımın
kaydı varsa ``fatigue_status = 'analog_only'`` etiketi taşınır.

HÜKÜM İKİ SATIRDIR: ``pressure_strength`` (basınca dayanım; motor
yanıtından okunur) ve ``cycle_life`` (çevrim ömrü; buradan). Biri ötekinin
yerine geçmez.
"""

from __future__ import annotations

import functools
import json
import math
import os
from dataclasses import replace
from typing import Optional

import numpy as np

__all__ = ['LinerLifeError', 'load_records', 'record_for_material',
           'fatigue_fit', 'life_cycles', 'section_materials', 'mesh_size',
           'validation_factors', 'assess', 'assess_case', 'DEFAULTS']

RECORDS_PATH = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'data', 'liner_fatigue_records.json')

#: Programda karşılığı OLMAYAN çevrim girdileri — varsayım etiketiyle
#: (yanıtta ``assumptions`` olarak yazılır; kullanıcı girerse o kullanılır).
DEFAULTS = {
    'corner_radius_m': 0.25e-3,
    # Rampa bandı: NASA silindirlerinde ölçülen oda basıncı yükselişi
    # 0,05 s (TP-1834); yavaş uç 1 s (ısıl gecikme neredeyse yok).
    'ramp_s': (0.05, 1.0),
    'shutdown_s': 0.1,
    # Soğutucunun yanma bittikten sonra aktığı süre.
    'cooldown_s': 3.0,
    'T_cold_K': 293.15,
}

#: Deney saçılımının tabanı (ln N standart sapması): tek hızda, tek kulvarda
#: altı OFHC deneyinin saçılımı (0,05) gerçek saçılımı göstermez. Taban,
#: hız ve sıcaklık etkisini içeren 21 NARloy-Z deneyinin (CR-134627)
#: saçılımıdır (0,466).
SIGMA_LN_MIN = 0.466


class LinerLifeError(ValueError):
    """Astar ömrü girdisi geçersiz."""


@functools.lru_cache(maxsize=1)
def load_records(path: str = RECORDS_PATH) -> dict:
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    if d.get('schema') != 'hrma-liner-fatigue/1':
        raise LinerLifeError('yorulma kaydı şeması tanınmadı')
    for k, a in d['alloys'].items():
        for r in a['fatigue_rows'] + a['fatigue_rows_other_temperature']:
            if r['source'] not in d['sources'] or not (
                    0 < r['total_strain_range'] < 0.2) or \
                    r['cycles_to_failure'] <= 0:
                raise LinerLifeError(f'{k}: geçersiz yorulma satırı {r}')
    return d


def record_for_material(material_key: Optional[str]):
    """materials_db anahtarı → (kayıt anahtarı, kayıt) ya da (None, None)."""
    for k, a in load_records()['alloys'].items():
        if material_key in a['materials_db_keys'] or material_key == k:
            return k, a
    return None, None


def fatigue_fit(rows) -> dict:
    """ln N = c0 + c1·ln Δε uydurması; ``s`` artık standart sapması (ln N)."""
    x = np.log([r['total_strain_range'] for r in rows])
    y = np.log([r['cycles_to_failure'] for r in rows])
    if len(rows) < 4:
        raise LinerLifeError('uydurma için en az 4 deney satırı gerekir')
    A = np.column_stack([np.ones_like(x), x])
    c, *_ = np.linalg.lstsq(A, y, rcond=None)
    s = float(np.sqrt(np.sum((A @ c - y) ** 2) / (len(rows) - 2)))
    return {'c0': float(c[0]), 'c1': float(c[1]), 'sigma_ln_tests': s,
            'sigma_ln': max(s, SIGMA_LN_MIN),
            'range': [float(np.exp(x.min())), float(np.exp(x.max()))],
            'n_tests': len(rows)}


def life_cycles(fit: dict, strain_range: float, k: float = 0.0) -> float:
    """Δε → N_f; ``k`` standart sapma kaydırması (alt uç için −2)."""
    return math.exp(fit['c0'] + fit['c1'] * math.log(strain_range)
                    + k * fit['sigma_ln'])


# ---------------------------------------------------------------------------
# Kayıt → kesit malzemesi
# ---------------------------------------------------------------------------
def _alasim_tablosu(rec, variant):
    from hrma.fea3d.plasticity3d import ElastoPlasticTable
    p = rec['plastic'][variant]
    eth = rec['thermal_strain']['table']
    t = ElastoPlasticTable(rec['name'], rec['elastic']['E'],
                           rec['elastic']['nu'], eth, p['sigma_y'], p['C'],
                           p['gamma'], (eth[0][0], eth[-1][0]), p['source'])
    return {'table': t, 'k': rec['conductivity']['table'],
            'rho_c': [(a, b * rec['density'])
                      for a, b in rec['specific_heat']['table']]}


def _kabuk_tablosu(key):
    from hrma.fea3d.plasticity3d import ElastoPlasticTable
    a = load_records()['closeouts'].get(key)
    if a is None:
        # Kaydı olmayan dış kabuk: programın kendi malzeme satırı (oda
        # sıcaklığı E, α, k; akma × düşüm eğrisi), pekleşme yok.
        from hrma.data.materials_db import get_material
        m = get_material(key)
        sy = sorted((float(t) + 273.15, float(m['yield_strength']) * float(v))
                    for t, v in m['derating_curve'].items())
        a = {'name': m['name'], 'E': float(m['elastic_modulus']),
             'nu': float(m['poisson_ratio']),
             'alpha': float(m['thermal_expansion']), 'sigma_y': sy, 'C': 0.0,
             'conductivity': [[293.0, float(m['thermal_conductivity'])]],
             'specific_heat': [[293.0, float(m['specific_heat'])]],
             'density': float(m['density']), 'source': f'materials_db:{key}'}
    eth = a.get('thermal_strain') or [[293.15, 0.0],
                                      [1293.15, a['alpha'] * 1000.0]]
    t = ElastoPlasticTable(a['name'], a['E'], a['nu'], eth, a['sigma_y'],
                           a['C'], 0.0, source=a['source'])
    return {'table': t, 'k': a['conductivity'],
            'rho_c': [(x, y * a['density']) for x, y in a['specific_heat']]}


def section_materials(alloy_key: str, closeout_key: str,
                      variant: str = 'low') -> dict:
    """``variant``: ``'low'`` (yumuşak/oturmuş akma) ya da ``'high'``."""
    rec = load_records()['alloys'].get(alloy_key)
    if rec is None:
        raise LinerLifeError(f'alaşım kaydı yok: {alloy_key}')
    if variant not in rec['plastic']:
        raise LinerLifeError("variant 'low' ya da 'high' olmalı")
    return {'LINER': _alasim_tablosu(rec, variant),
            'CLOSEOUT': _kabuk_tablosu(closeout_key)}


# Vaka → bant
# ---------------------------------------------------------------------------
def mesh_size(case) -> tuple:
    """(genel, fileto) ağ boyutu — yakınsama ölçümü: dogrulama.json K7."""
    return (max(min(0.33 * case.t_liner_m, 0.11 * case.w_channel_m), 0.1e-3),
            case.corner_radius_m / 2.5)


def validation_factors(alloy_key: str) -> dict:
    """Ölçülen/hesaplanan ömür oranının uçları (NASA silindir ve odaları).

    Kendi deneyi olan alaşım kendi oranını kullanır; olmayan (CuCrZr)
    dayanımı artırılmış bütün alaşımların EN KÖTÜ oranını alır. ``low`` > 1
    ise (hesap temkinli) alt uç yükseltilmez: 1'de tutulur."""
    v = load_records()['validation']
    f = v['factors'].get(alloy_key) or v['factors']['worst_strengthened']
    return {'low': min(1.0, f['low']), 'high': max(1.0, f['high']),
            'raw': f, 'source': v['source'],
            'own_tests': alloy_key in v['factors']}


def _kos(case, alloy_key, closeout_key, variant, cycle, n_cycles,
         temps=None):
    from hrma.fea3d.cases_liner_life import section_from_case, solve_cycles
    h, hf = mesh_size(case)
    s = section_from_case(case, section_materials(
        alloy_key, closeout_key, variant), h, hf)
    r = solve_cycles(s, cycle, n_cycles, temps=temps)
    z, g = r['summary'], r['summary']['governing']
    return {'_temps': r['temps'], 'yield_variant': variant, 'ramp_s': cycle.ramp_s,
            'strain_range': g['strain_range'], 'location': g['location'],
            'phases': [g['phase_a'], g['phase_b']],
            'corner_strain_range': z['corner']['strain_range'],
            'T_hot_max_K': z['T_hot_max_K'],
            'thinning_per_cycle_m': z['ratchet']['thinning_per_cycle_m'],
            'bulge_per_cycle_m': z['ratchet']['bulge_per_cycle_m'],
            'solver': z['solver']}


def assess_case(case, alloy_key: str, closeout_key: str, ramps_s, burn_s,
                shutdown_s, cooldown_s, T_cold_K, T_coolant_cold_K,
                n_cycles: int = 2, variants=('low', 'high'),
                cycle_overrides: dict = None, runs: list = None) -> dict:
    """Verilen kesit için ömür bandı. Her (akma ucu × rampa ucu) koşulur;
    ``runs`` önceden koşulmuş uçları taşır (yeniden koşulmaz)."""
    from hrma.fea3d.cases_liner_life import FiringCycle
    rec = load_records()['alloys'][alloy_key]
    fit = fatigue_fit(rec['fatigue_rows'])
    kos = list(runs or [])
    var = {(k['yield_variant'], k['ramp_s']) for k in kos}
    # Sıcaklık alanı akma tablosundan bağımsızdır: aynı rampanın iki akma
    # ucu aynı ısıl çözümü paylaşır.
    isi = {k['ramp_s']: k['_temps'] for k in kos if '_temps' in k}
    for v in variants:
        for r in ramps_s:
            if (v, r) in var:
                continue
            k = _kos(case, alloy_key, closeout_key, v, FiringCycle(
                T_cold_K=T_cold_K, ramp_s=r, burn_s=max(burn_s, 3.0 * r),
                shutdown_s=shutdown_s, cooldown_s=cooldown_s,
                T_coolant_cold_K=T_coolant_cold_K, p_coolant_cold_pa=1e5,
                **(cycle_overrides or {})), n_cycles, isi.get(r))
            isi[r] = k['_temps']
            kos.append(k)
    kos = [{a: b for a, b in k.items() if a[0] != '_'} for k in kos]
    for k in kos:
        k['cycles_mean_curve'] = life_cycles(fit, k['strain_range'])
    de = [k['strain_range'] for k in kos]
    gf = validation_factors(alloy_key)
    s2 = 2.0 * fit['sigma_ln']
    alt = life_cycles(fit, max(de)) * math.exp(
        -math.hypot(s2, math.log(gf['low'])))
    ust = life_cycles(fit, min(de)) * math.exp(
        math.hypot(s2, math.log(gf['high'])))
    orta = math.exp(np.mean([math.log(k['cycles_mean_curve']) for k in kos]))
    en = max(kos, key=lambda k: k['strain_range'])
    lo, hi = fit['range']
    uzatma = min(de) < lo * (1 - 1e-9) or max(de) > hi * (1 + 1e-9)
    return {'cycles_low': _yuvarla(alt, math.floor),
            'cycles_high': _yuvarla(ust, math.ceil),
            'cycles_mid': orta, 'strain_range_min': min(de),
            'strain_range_max': max(de), 'location': en['location'],
            'phases': en['phases'], 'T_hot_max_K': en['T_hot_max_K'],
            'corner_strain_range_max': max(k['corner_strain_range']
                                           for k in kos),
            'thinning_per_cycle_um': 1e6 * max(k['thinning_per_cycle_m']
                                               for k in kos),
            'bulge_per_cycle_um': 1e6 * max(k['bulge_per_cycle_m']
                                            for k in kos),
            'fatigue_fit': fit, 'validation': gf,
            'extrapolated_beyond_tests': bool(uzatma), 'runs': kos}


def _yuvarla(x, f):
    """İki anlamlı basamak; alt uç aşağı, üst uç yukarı."""
    b = 10 ** (math.floor(math.log10(x)) - 1)
    return int(f(x / b) * b) if b >= 1 else float(f(x / b) * b)


# ---------------------------------------------------------------------------
# Motor yanıtı → hüküm bloğu
# ---------------------------------------------------------------------------
_YOK = ('warn.liquid.liner_cycle_life_not_evaluated',
        'warn.liquid.liner_cycle_life_below_requirement',
        'warn.liquid.liner_cycle_life_analog_data',
        'warn.liquid.liner_yields_every_firing')


def _bos(neden, status='not_evaluated', **ek):
    return {'status': status, 'basis': neden, 'warnings': [],
            'source': 'hrma.analysis.liner_life', 'cycle_life': {
                'verdict': 'not_evaluated', 'reason': neden,
                'cycles_low': None, 'cycles_high': None}, **ek}


def _istasyonlar(results):
    """Aday kesitler: en sıcak cidar istasyonu + boğaz."""
    from hrma.analysis.regen_cooling import RegenCooling
    mi = results['thermal_protection']['station_march']['march_inputs']
    a = RegenCooling(**mi).solve()
    cs = results['structural_analysis']['chamber_structure']
    lin = next(k for k in cs['wall_layers'] if k['role'] == 'liner')
    x = np.array(a['x_mm'])
    bog = int(np.argmin(np.abs(x - lin['throat_station']['x_mm'])))
    sic = int(np.argmax(a['T_wall_hot_K']))
    return [sic] if sic == bog else [sic, bog], a, float(
        mi['coolant_inlet_temp'])


def assess(results: dict, required_cycles: Optional[int] = None,
           corner_radius_m: float = None, ramp_s=None, shutdown_s=None,
           cooldown_s=None, T_cold_K=None, station: int = None,
           overrides: dict = None, n_cycles: int = 2) -> dict:
    """``/calculate_liquid`` yanıtından astarın iki satırlık hükmü.

    ``required_cycles`` verilirse hüküm verilir (alt uç ≥ istek → ``pass``;
    üst uç < istek → ``fail``; arada → ``uncertain``); verilmezse bant
    ``reported`` olarak yayımlanır, "uygun" yazılmaz. ``ramp_s`` tek sayı
    ya da (hızlı, yavaş) ikilisi. ``overrides``: ``ChannelWallCase``
    alanlarını değiştirir (duyarlılık). Uygulanmayan motor (soğutmasız, tek
    cidar) → ``not_evaluated``."""
    from hrma.fea3d.cases_channel_wall import case_from_engine
    cs = (results.get('structural_analysis') or {}).get(
        'chamber_structure') or {}
    kat = cs.get('wall_layers') or []
    astar = next((k for k in kat if k.get('role') == 'liner'), None)
    kabuk = next((k for k in kat if k.get('role') == 'closeout'), None)
    if astar is None or kabuk is None:
        return _bos('no two-layer regeneratively cooled wall in this engine')
    basinc = {k: astar.get(k) for k in ('verdict', 'safety_factor',
                                        'safety_factor_target', 'stress_MPa')}
    basinc['closeout'] = {k: kabuk.get(k) for k in (
        'verdict', 'safety_factor', 'safety_factor_target')}
    basinc['basis'] = ('strength under steady pressure and through-wall '
                       'temperature gradient only; the liner/closeout '
                       'expansion mismatch is a cyclic (secondary) load and '
                       'is judged by cycle_life')
    if not (results.get('thermal_protection') or {}).get('station_march'):
        return _bos('the response carries no jacket station march to rebuild '
                    'the wall temperatures from (today only the RP-1 march '
                    'is published this way)', pressure_strength=basinc)
    ad, rec = record_for_material(astar.get('material_key'))
    if rec is None:
        return _bos('no low-cycle fatigue record for liner material '
                    f"{astar.get('material_key')!r}; a strain-life test table "
                    'of this alloy is required', pressure_strength=basinc,
                    required_document=f"strain-controlled low-cycle fatigue "
                    f"table (strain range, cycles) for {astar.get('material')}")
    v = dict(DEFAULTS)
    varsayim = []
    for k, x in (('corner_radius_m', corner_radius_m), ('ramp_s', ramp_s),
                 ('shutdown_s', shutdown_s), ('cooldown_s', cooldown_s),
                 ('T_cold_K', T_cold_K)):
        if x is None:
            varsayim.append({'name': k, 'value': v[k], 'source':
                             'assumption (not an engine input today)'})
        else:
            v[k] = x
    rampa = v['ramp_s'] if isinstance(v['ramp_s'], (tuple, list)) \
        else (float(v['ramp_s']),)
    ist, a, Tin = _istasyonlar(results)
    if station is not None:
        ist = [int(station)]
    from hrma.fea3d.cases_liner_life import FiringCycle
    burn = float(results['burn_time'])
    # Önce her aday kesit tek koşu (yumuşak akma, hızlı rampa); en büyük
    # birim uzamayı veren kesitte bant için kalan uçlar koşulur.
    en, tum = None, []
    for i in ist:
        c, _ = case_from_engine(results, v['corner_radius_m'], station=i)
        if overrides:
            c = replace(c, **overrides)
        k = _kos(c, ad, kabuk['material_key'], 'low', FiringCycle(
            T_cold_K=v['T_cold_K'], ramp_s=min(rampa),
            burn_s=max(burn, 3.0 * min(rampa)), shutdown_s=v['shutdown_s'],
            cooldown_s=v['cooldown_s'], T_coolant_cold_K=Tin,
            p_coolant_cold_pa=1e5), n_cycles)
        ek = {'index': i, 'x_mm': float(a['x_mm'][i]),
              'r_mm': float(a['r_mm'][i]),
              'T_wall_hot_program_K': float(a['T_wall_hot_K'][i])}
        tum.append(dict(ek, strain_range=k['strain_range']))
        if en is None or k['strain_range'] > en[1]['strain_range']:
            en = (c, k, ek)
    c, k, ek = en
    en = assess_case(c, ad, kabuk['material_key'], rampa, burn,
                     v['shutdown_s'], v['cooldown_s'], v['T_cold_K'], Tin,
                     n_cycles, runs=[k])
    en['station'] = ek
    alt, ust = en['cycles_low'], en['cycles_high']
    if required_cycles is None:
        hukum = 'reported'
    elif alt >= required_cycles:
        hukum = 'pass'
    elif ust < required_cycles:
        hukum = 'fail'
    else:
        hukum = 'uncertain'
    uy = [{'code': 'warn.liquid.liner_yields_every_firing',
           'severity': 'warning', 'params': {
               'low': alt, 'high': ust,
               'strain_pct': round(100 * en['strain_range_max'], 2)},
           'fallback': 'The liner yields on the first firing; the estimated cycle '
           f'life is {alt}-{ust} firings.'}]
    if rec['fatigue_status'] == 'analog_only':
        uy.append({'code': 'warn.liquid.liner_cycle_life_analog_data',
                   'severity': 'info', 'params': {'alloy': rec['name']},
                   'fallback': 'No fatigue table of this exact alloy was '
                   'available; tests of similar copper alloys were used.'})
    if required_cycles is not None and hukum != 'pass':
        uy.append({'code': 'warn.liquid.liner_cycle_life_below_requirement',
                   'severity': 'critical' if hukum == 'fail' else 'warning',
                   'params': {'required': int(required_cycles), 'low': alt,
                              'high': ust},
                   'fallback': f'Required {required_cycles} firings; '
                   f'estimated band {alt}-{ust}.'})
    return {
        'status': 'ok', 'source': 'hrma.analysis.liner_life',
        'basis': 'elastoplastic channel section (generalised plane strain, '
                 'kinematic hardening) through the firing cycle; strain range '
                 'against uniaxial low-cycle fatigue tests; band = yield '
                 'bounds x ignition-ramp bounds; test scatter (2 sigma) '
                 'and NASA fired-hardware ratio combined in quadrature',
        'warnings': uy, 'pressure_strength': basinc,
        'cycle_life': {
            'verdict': hukum, 'required_cycles': required_cycles,
            'cycles_low': alt, 'cycles_high': ust,
            'strain_range_pct_low': 100 * en['strain_range_min'],
            'strain_range_pct_high': 100 * en['strain_range_max'],
            'location': en['location'], 'station': en['station'],
            'T_hot_max_K': en['T_hot_max_K'],
            'corner_strain_range_pct': 100 * en['corner_strain_range_max'],
            'thinning_per_cycle_um': en['thinning_per_cycle_um'],
            'fatigue_status': rec['fatigue_status'],
            'fatigue_status_note': rec.get('fatigue_status_note'),
            'extrapolated_beyond_tests': en['extrapolated_beyond_tests'],
            'validation': en['validation']},
        'assumptions': varsayim,
        'not_modelled': ['creep and relaxation', 'soot-free first seconds',
                         'wall roughening and blistering', 'axial curvature '
                         'at the throat', 'thermal ageing of the alloy'],
        'detail': {'alloy': ad, 'stations_scanned': tum, 'band': en}}


# ---------------------------------------------------------------------------
# Motor formülüne önerilen iki terim (kapalı form; karar K11 madde 3)
# ---------------------------------------------------------------------------
#: Ayar katsayıları ve hata bandı — 3B taramaya göre (FEA3D-KANIT
#: ``kanal_tarama.json``: uzay motoru 40, sıvı örnek 14 istasyon) ve kesit
#: çözücüsüyle geometri taraması; ölçüm kapali_form.json. ``C_T``: dış kabuk
#: ortalama sıcaklığının kaburga ucuna oranı; ``C_B``: ankastre şerit
#: momentinin gerçek (esnek) mesnette kalan payı.
CLOSED_FORM_C_T = 0.748
CLOSED_FORM_C_B = 0.777
#: Kanal üstündeki kesitin (kaburgasız) çevresel yığılması: basınç zar payı
#: çarpanı.
CLOSED_FORM_C_M = 1.310
#: Kapalı form / 3B oranının ölçülen uçları: 78 kesit (40 + 14 istasyon ve
#: 24 geometri değişikliğinin oturtmada KULLANILMAYAN 58'i dahil).
CLOSED_FORM_ERROR_BAND = {'P': (0.866, 1.207), 'PQ': (0.768, 1.136)}


def closed_form_stress(c, T_hot_K, T_cold_K, thermal=True, C_T=None,
                       C_B=None, C_M=None) -> dict:
    """Astarın elastik zar + eğilme gerilmesi: basınç (P) ve P + ısıl (PQ).

    ``c``: ``ChannelWallCase`` alanlarını taşıyan nesne. Bugünkü formülün
    (ankastre şerit + kalınlık boyunca ısıl) üstüne iki terim:
    (1) ÇEVRESEL ZAR PAYI: kanal ortasından geçen kesitte
        t·σ_θ,astar + t_c·σ_θ,kabuk = p_g·r_g + p_c·h (tam denge), iki halka
        aynı çevresel uzamayı paylaşır;
    (2) GENLEŞME FARKI: aynı uzama koşulu eksende de yazılır (kesit düz
        kalır, net eksenel kuvvet 0; kaburga alanı astar malzemesidir).
    İki bilinmeyen (ε_θ, ε_z), iki denge; iki eksenli Hooke. Kaburga ve
    kabuk sıcaklığı düz kanat bağıntısından (tanh/cosh). Dönüş Pa, K."""
    C_T = CLOSED_FORM_C_T if C_T is None else C_T
    C_B = CLOSED_FORM_C_B if C_B is None else C_B
    C_M = CLOSED_FORM_C_M if C_M is None else C_M
    L, K = c.liner, c.closeout
    t, h, tc, w = (c.t_liner_m, c.h_channel_m, c.t_closeout_m, c.w_channel_m)
    rg, rb, rt, ro = c.radii
    ad = lambda r: 2 * math.pi * r / c.n_channels           # noqa: E731
    wr = ad(rb) - w
    Tc, Tl = c.T_coolant_K, 0.5 * (T_hot_K + T_cold_K)
    k = L.conductivity
    k = k if isinstance(k, float) else float(np.interp(
        T_cold_K, [a for a, _ in k], [b for _, b in k]))
    if thermal:
        mh = h * math.sqrt(2 * c.h_coolant_w_m2k / (k * wr))
        Tr = Tc + (T_cold_K - Tc) * math.tanh(mh) / mh
        Tk = Tc + C_T * (T_cold_K - Tc) / math.cosh(mh)
        al, ar, ac = (L.alpha * (Tl - c.T_ref_K), L.alpha * (Tr - c.T_ref_K),
                      K.alpha * (Tk - c.T_ref_K))
        sw = L.E * L.alpha * (T_hot_K - T_cold_K) / (2 * (1 - L.nu))
    else:
        Tk, al, ar, ac, sw = None, 0.0, 0.0, 0.0, 0.0
    Dl, Dk = L.E / (1 - L.nu**2), K.E / (1 - K.nu**2)
    Al, Ar, Ak = t * ad(rg + t / 2), h * wr, tc * ad(rt + tc / 2)
    # [çevresel; eksenel] denge
    A = np.array([[t * Dl + tc * Dk, t * Dl * L.nu + tc * Dk * K.nu],
                  [Al * Dl * L.nu + Ak * Dk * K.nu,
                   Al * Dl + Ar * L.E + Ak * Dk]])
    dp = c.p_coolant_pa - c.p_gas_pa
    # Sağ taraf: basınç (C_M çarpanlı) ve ısıl; çözüm doğrusal, ayrı toplanır.
    bp = np.array([C_M * (c.p_gas_pa * rg + c.p_coolant_pa * h),
                   c.axial_force_n / c.n_channels])
    bt = np.array([t * Dl * (1 + L.nu) * al + tc * Dk * (1 + K.nu) * ac,
                   Al * Dl * (1 + L.nu) * al + Ar * L.E * ar
                   + Ak * Dk * (1 + K.nu) * ac])
    et, ez = np.linalg.solve(A, bp + bt)
    st = Dl * (et - al + L.nu * (ez - al))
    sz = Dl * (ez - al + L.nu * (et - al))
    orta, kok = (C_B * dp * w**2 / (4 * t**2), C_B * dp * w**2 / (2 * t**2))
    vm = lambda a, b: math.sqrt(a * a + b * b - a * b)      # noqa: E731
    yer = {'mid_gas': vm(st + orta - sw, sz - sw),
           'mid_coolant': vm(st - orta + sw, sz + sw),
           'root_gas': vm(st - kok - sw, sz - sw),
           'root_coolant': vm(st + kok + sw, sz + sw)}
    en = max(yer, key=yer.get)
    return {'equivalent_pa': yer[en], 'location': en,
            'membrane_hoop_pa': st, 'membrane_axial_pa': sz,
            'closeout_mean_K': Tk, 'by_location_pa': yer}

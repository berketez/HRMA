"""Motorun tartmadığı kalemlerin kütlesi: enjektör, şişe, ablatif astar.

Yeni kütle bağıntısı yoktur; her kalem deponun kendi parça ya da
boyutlandırma modülünden gelir ve aday satırında modülü ve dayanağıyla durur:

* **Enjektör plakası:** Roark Tablo 11.2 durum 10b + ASME PG-52 delik verimi.
  Hibritte parça modülünden (``part_injector_plate``; CAD'in çizdiği plaka),
  sıvıda aynı bağıntının kapalı biçiminden (``injector_design.
  size_injector_plate``). Sıvıda parça modülü kullanılmaz: yakıt galerisi
  yerleşimi eleman sayısıyla üstel büyür (60 kN'de 0,9 s, 100 kN'de 25 s'de
  bitmedi). Kapalı biçim galeri katmanını saymaz.
* **Ablatif astar:** ``part_ablative`` (kamara, yakınsak, boğaz, ıraksak
  kesimleri). Kontur çözülmediyse yalnız kamara silindiri, motorun
  yayımladığı kalınlıkla; lüle astarı adıyla "tartılmadı" kalır.
* **Basınçlandırma şişesi ve gazı:** gaz ``pressurant_sizing.
  regulated_pressurant`` (Sutton 9. baskı, bölüm 6); şişe küresel Ti-6Al-4V,
  et kalınlığı AIAA S-080 izin gerilmesiyle ``PressureVesselAnalyzer``
  üzerinden. Motor özüyle basınçlandırma seçtiyse şişe yoktur.

Hesaplanamayan kalem 0 yazılmaz: ``missing`` listesinde nedeniyle durur.
"""

import math
from typing import Any, Dict, List, Tuple

from hrma.constants import P_SEA_LEVEL_PA
from hrma.data.materials_db import get_material

from . import constraints as K

#: Şişe malzemesi ve biçimi: tasarım seçimi (küre, en hafif biçim; titanyum
#: şişe Huzel & Huang 1992 bölüm 5'te yaygın seçenek). Değer malzeme
#: kaydından okunur.
BOTTLE_MATERIAL = 'titanium_6al4v'
#: Motorun basınçlandırma tipi adı → gaz (``pressurant_sizing`` adları).
_STORED_GAS = {'helium': 'helium', 'gaseous_helium': 'helium',
               'gaseous_nitrogen': 'nitrogen', 'nitrogen': 'nitrogen'}
_MM = 1e-3

Items = List[Dict[str, Any]]


def _item(key, mass_kg, basis) -> Dict[str, Any]:
    return {'key': key, 'mass_kg': float(mass_kg), 'basis': basis}


def _miss(key, reason) -> Dict[str, str]:
    return {'key': key, 'reason': str(reason)[:300]}


def _revolved_mass(parts) -> Tuple[float, List[Dict[str, str]]]:
    from hrma.analysis.engine_mass_properties import engine_mass_properties
    r = engine_mass_properties({'parts': parts})
    return K.num(r.get('mass_kg')), (r.get('coverage') or {}).get('excluded')


def injector_plate(motor_class: str, results) -> Tuple[Items, List]:
    from hrma.analysis.part_injector_plate import size_parts
    try:
        r = size_parts(results, motor_class)
        if not r['parts']:
            n = (r['not_modelled'] or [{}])[0]
            return [], [_miss('injector_plate', n.get('reason')
                              or 'the plate module sized no plate')]
        kutle, haric = _revolved_mass(r['parts'])
    except Exception as e:  # parça modülü motorun gövdesini kabul etmedi
        return [], [_miss('injector_plate', f'{type(e).__name__}: {e}')]
    if kutle is None or haric:
        return [], [_miss('injector_plate', haric or 'plate not weighed')]
    p = r['parts'][0]
    return [_item('injector_plate', kutle,
                  f"hrma.analysis.part_injector_plate: "
                  f"{p['dims']['thickness_mm']['value']:g} mm "
                  f"{(p.get('material') or {}).get('key')} plate with its "
                  'drilled pattern; domes and manifolds are not included')], []


def liquid_injector_plate(results) -> Tuple[Items, List]:
    """Sıvı enjektör plakası, kapalı biçim. Yük: durdurma/başlatma anında
    manifold basıncı P_c + ΔP (SP-125 denk. 4-44), kamara boş; ürünün plaka
    denetiminde (``/calculate_liquid``) yöneten durum da budur."""
    from hrma.engines.injector_design import size_injector_plate
    try:
        det = results['injection_system']['injector_design_detail']
        oxc, fc = det['ox_circuit'], det['fuel_circuit']
        n = int(oxc['n_orifices']) + int(fc['n_orifices'])
        d = max(float(oxc['orifice_d_mm']), float(fc['orifice_d_mm'])) * _MM
        q = float(results['chamber_pressure']) + max(
            float(oxc['delta_p_bar']), float(fc['delta_p_bar']))
        cap = float(results['chamber_diameter_mm']) * _MM
        ad = K.get(results, 'structural_analysis', 'end_cap_analysis',
                   'material_key') or results['structural_analysis'][
                       'chamber_structure']['material_key']
        malz = get_material(ad)
        r = size_injector_plate(
            q, cap, malz, material_name=malz.get('name'), n_holes=n,
            hole_diameter_m=d, required_sf=K.get(
                results, 'structural_analysis', 'end_cap_analysis',
                'design_safety_factor_target'))
        t = K.num(r.get('plate_thickness_mm'))
        if t is None:
            return [], [_miss('injector_plate', r.get('reason')
                              or r.get('status'))]
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        return [], [_miss('injector_plate', f'{type(e).__name__}: {e}')]
    hacim = math.pi / 4.0 * (cap ** 2 - n * d ** 2) * t * _MM
    return [_item('injector_plate', float(malz['density']) * hacim,
                  f'hrma.engines.injector_design.size_injector_plate: {t:g} '
                  f'mm {ad} plate over the chamber bore, {n} holes, load '
                  f'{q:.1f} bar; fuel gallery, domes and manifolds are not '
                  'included')], []


def ablative_liner(results) -> Tuple[Items, List]:
    """Astar kesimleri. Çizilebilen her kesim tartılır."""
    from hrma.analysis.part_ablative import size_parts
    from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
    neden = None
    try:
        r = size_parts(results, 'liquid')
        astar = [p for p in r['parts']
                 if str(p.get('name', '')).startswith('ablative_liner')]
        if len(astar) == 4:
            top = 0.0
            from hrma.analysis.engine_mass_properties import \
                revolved_body_properties
            for p in astar:
                rho = ABLATIVE_MATERIALS[p['material']['liner_key']][
                    'density_kg_m3']
                top += revolved_body_properties(
                    [[x * _MM, y * _MM] for x, y in
                     p['geometry']['profile_rz_mm']], float(rho))['mass_kg']
            return [_item('ablative_liner', top,
                          'hrma.analysis.part_ablative: chamber, convergent, '
                          'throat and divergent liner sections, revolved '
                          'volume x density of the selected ablative')], []
        neden = '; '.join(str(n.get('reason')) for n in r['not_modelled']) \
            or f'{len(astar)} of 4 liner sections were sized'
    except Exception as e:
        neden = f'{type(e).__name__}: {e}'
    kamara = K.get(results, 'thermal_protection',
                   'passive_thermal_protection', 'chamber_liner') or {}
    d, boy, t = (K.num(results.get('chamber_diameter_mm')),
                 K.num(results.get('chamber_length_mm')),
                 K.num(kamara.get('thickness')))
    if kamara.get('thickness_status') != 'sized' or None in (d, boy, t):
        return [], [_miss('ablative_liner', neden)]
    r_i = 0.5 * d * _MM
    hacim = math.pi * ((r_i + t * _MM) ** 2 - r_i ** 2) * boy * _MM
    return ([_item('ablative_liner_chamber_only',
                   hacim * float(get_material('ablative')['density']),
                   'chamber cylinder only: published chamber liner thickness '
                   'x density of the material record')],
            [_miss('ablative_liner_nozzle', neden)])


def bottle_shell_kg(volume_m3: float, pressure_pa: float) -> Dict[str, float]:
    """Küresel şişe: t = p·r/(2·σ_izin), kütle kabuk hacminden."""
    from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
    r = (3.0 * volume_m3 / (4.0 * math.pi)) ** (1.0 / 3.0)
    rho = float(get_material(BOTTLE_MATERIAL)['density'])
    a = PressureVesselAnalyzer().analyze(
        meop_bar=pressure_pa / 1e5, inner_diameter_mm=2e3 * r,
        material=BOTTLE_MATERIAL, code_mode='aiaa_s080')
    izin = float(a['allowable_stress_MPa']) * 1e6
    t = pressure_pa * r / (2.0 * izin)
    return {'mass_kg': rho * 4.0 / 3.0 * math.pi * ((r + t) ** 3 - r ** 3),
            'radius_m': r, 'wall_m': t, 'allowable_pa': izin}


#: Kriyojenik iticilerin CoolProp adı; tank sıcaklığı 1 atm doyma sıcaklığı
#: alınır (kaynama noktasında dolum).
_CRYOGEN = {'lox': 'Oxygen', 'methane': 'Methane', 'lh2': 'ParaHydrogen'}


def nitrogen_condenses(propellant: str, tank_pressure_pa: float) -> bool:
    """Azot bu iticinin yüzeyinde yoğuşur (ya da donar) mu?

    Tank basıncı, azotun itici sıcaklığındaki doyma basıncını aşıyorsa gaz
    olarak kalamaz (CoolProp; üçlü nokta 63,15 K). Motor basınç beslemede
    tek gaz (azot) yayımlar; LOX ve LH2 tankında bu gaz olamaz.
    """
    ad = _CRYOGEN.get(str(propellant).lower())
    if ad is None:
        return False
    from CoolProp.CoolProp import PropsSI
    T = PropsSI('T', 'P', P_SEA_LEVEL_PA, 'Q', 0, ad)
    if T <= PropsSI('Ttriple', 'Nitrogen'):
        return True
    return tank_pressure_pa > PropsSI('P', 'T', T, 'Q', 0, 'Nitrogen')


def pressurant(results) -> Tuple[Items, List]:
    from hrma.analysis.pressurant_sizing import (DEFAULT_STORAGE_PRESSURE,
                                                 regulated_pressurant)
    tip = K.get(results, 'feed_system', 'pressurization', 'type')
    if 'autogenous' in str(tip).lower():
        return [], []
    gaz = _STORED_GAS.get(str(tip).lower())
    if gaz is None:
        return [], [_miss('pressurant_bottle', 'the engine publishes no '
                          f'stored pressurant gas (type: {tip})')]
    hacim = kg = 0.0
    ek = ''
    try:
        tanklar = []
        for ad, itici in (('oxidizer_tank', 'oxidizer_type'),
                          ('fuel_tank', 'fuel_type')):
            t = results['propellant_tanks'][ad]
            tanklar.append((
                K.num(t['propellant_data']['volume_required']) * 1e-3,  # L
                K.num(t['structural']['pressure_rating']) * 1e5,        # bar
                results.get(itici)))
        if gaz == 'nitrogen' and any(nitrogen_condenses(i, p)
                                     for _v, p, i in tanklar):
            gaz = 'helium'
            ek = (' (the engine names nitrogen, which would condense on a '
                  'cryogenic propellant at this tank pressure)')
        for v, p, _i in tanklar:
            depo = regulated_pressurant(v, p, gas=gaz)['storage']
            hacim += float(depo['bottle_water_volume_m3'])
            kg += float(depo['stored_mass_kg'])
        kabuk = bottle_shell_kg(hacim, DEFAULT_STORAGE_PRESSURE)
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        return [], [_miss('pressurant_bottle', f'{type(e).__name__}: {e}')]
    return [_item('pressurant_bottle', kabuk['mass_kg'],
                  f'one spherical {BOTTLE_MATERIAL} bottle, {hacim * 1e3:.1f} '
                  f'L at {DEFAULT_STORAGE_PRESSURE / 1e5:.0f} bar, wall '
                  f"{kabuk['wall_m'] * 1e3:.2f} mm (p r / 2 sigma, AIAA S-080 "
                  'allowable of hrma.analysis.pressure_vessel)'),
            _item('pressurant_gas', kg, f'{gaz}{ek}: hrma.analysis.'
                  'pressurant_sizing.regulated_pressurant, both tanks at '
                  'their published pressure')], []


def engine_mass_cross_check(results) -> Dict[str, Any]:
    """Turbopompalı motorun kuru kütlesi, yayımlanmış motorlara uydurulmuş
    bağıntıyla (``engine_mass_model``, karar K13). Kütleye GİRMEZ: aday
    motorun kendi kuru kütlesiyle durur, bu satır onun yanındaki denetimdir.
    62,7 kN altında bağıntı toplam vermez (``not_evaluated``)."""
    from hrma.analysis.engine_mass_model import estimate_from_results
    try:
        r = estimate_from_results(results)
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        r = {'status': 'not_evaluated', 'basis': f'{type(e).__name__}: {e}'}
    return {'status': r.get('status'), 'dry_mass_kg': K.num(
        r.get('dry_mass_kg')), 'low_kg': K.num(r.get('dry_mass_low_kg')),
        'high_kg': K.num(r.get('dry_mass_high_kg')),
        'basis': str(r.get('basis'))[:300],
        'source': 'hrma.analysis.engine_mass_model.estimate_from_results; '
                  'not used in dry_mass_kg or loaded_mass_kg'}


def added_items(motor_class: str, results) -> Tuple[Items, List]:
    """Motorun tartmadığı kalemler → (kalemler, tartılamayanlar)."""
    kalem: Items = []
    eksik: List[Dict[str, str]] = []
    isler = []
    if motor_class == 'hybrid':
        isler.append(injector_plate(motor_class, results))
    if motor_class == 'liquid':
        # Motor plakayı kendisi tarttıysa (kuru kütlede) ikinci kez sayılmaz.
        if K.num(K.get(results, 'component_sizing', 'component_masses',
                       'injector_assembly')) is None:
            isler.append(liquid_injector_plate(results))
        isler.append(pressurant(results))
        if results.get('cooling_type') == 'ablative':
            isler.append(ablative_liner(results))
    for a, b in isler:
        kalem += a
        eksik += b
    return kalem, eksik

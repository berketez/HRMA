"""Motorun tartmadığı kalemlerin kütlesi: enjektör, şişe, ablatif astar.

Yeni kütle bağıntısı yoktur; her kalem deponun kendi parça ya da
boyutlandırma modülünden gelir ve aday satırında modülü ve dayanağıyla durur:

* **Enjektör plakası:** Roark Tablo 11.2 durum 10b + ASME PG-52 delik verimi.
  Parça modülünden (``part_injector_plate``; CAD'in çizdiği plaka, sıvıda
  yakıt galerisi katmanıyla). Parça modülü sıvı motorun desenini kuramazsa
  aynı bağıntının kapalı biçimi kullanılır (``injector_design.
  size_injector_plate``; galeri katmanını saymaz) ve satır bunu söyler.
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


def drawn_hybrid_motor(results) -> Dict[str, Any]:
    """Hibrit adayın çizilen montajı; bir kez kurulur, sonuçta durur.

    ``/calculate`` bloğu yanıta kendisi yazar. Aday uca gitmez: blok aynı yere
    burada konur ki dış çapı uçuş aracıyla aynı yoldan (flanş dahil,
    ``flight_vehicle.drawn_stations``) okunsun.
    """
    from hrma.export.assembly_weights import drawn_motor_mass
    yap = results.get('structural_analysis')
    w = yap.get('weight_analysis') if isinstance(yap, dict) else None
    if not isinstance(w, dict):
        return drawn_motor_mass(results, 'hybrid')
    if not isinstance(w.get('drawn_assembly'), dict):
        w['drawn_assembly'] = drawn_motor_mass(results, 'hybrid')
    return w['drawn_assembly']


def hybrid_drawn_parts(results) -> Tuple[Items, List]:
    """Hibrit adayın çizilen motoru (3.1.0, B29).

    Motorun kendi koşusu (uçsuz) kuru kütleyi kasa, kapak ve çizilen nozuldan
    kestirir; ``/calculate`` ise çizilen bütün parçaları tartar
    (``apply_drawn_assembly_mass``). Aday da aynı montajdan tartılır: plaka
    kendi kaleminde, geri kalan parçaların motorun kestirimine eklediği fark
    ``drawn_motor_parts`` kalemindedir. Toplam, uca giden motorunkine eşittir.
    """
    m = drawn_hybrid_motor(results)
    w = K.get(results, 'structural_analysis', 'weight_analysis') or {}
    kestirim = K.num(w.get('total_weight'))
    if m['status'] != 'drawn' or kestirim is None:
        kalem, eksik = injector_plate('hybrid', results)
        return kalem, eksik + [_miss('drawn_motor_parts', m.get('reason')
                                     or 'the motor publishes no dry mass')]
    # Tank kabuğu ile basınçlandırma şişesi ve gazı motorun parçası değildir;
    # motorun toplamında dururlar (3.1.0, AKD2-B06), farka girmezler.
    for ad in ('oxidizer_tank_weight', 'pressurant_bottle_weight',
               'pressurant_gas_weight'):
        kestirim -= K.num(w.get(ad)) or 0.0
    plaka = m['items_kg']['injector']
    # Çizilemeyen birleşim 0 kg değildir: aday eksik kütleyle sıralanmaz.
    from hrma.engines.hybrid_rocket_engine import _drawn_mass_gaps
    bosluk = [_miss(b['item'], b['reason']) for b in _drawn_mass_gaps(m)]
    return [_item('injector_plate', plaka,
                  'hrma.export.assembly_weights: the drawn injector plate'),
            _item('drawn_motor_parts', m['dry_mass_kg'] - plaka - kestirim,
                  'hrma.export.assembly_weights: every other drawn part of '
                  'the complete motor (flanges, retainer, bolts, nozzle '
                  'housing, liners, igniter) minus what the engine estimate '
                  'already counts')], bosluk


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
        # Nozul konturu ``motor_geometry``den okunur ve uç onu motor
        # koşusundan SONRA ekler. Motor kendi kuru kütlesini tartarken henüz
        # yoktu: yalnız oda astarı (5,01 kg) sayılıyor, nozulunki (4,00 kg)
        # "tartılmadı" kalıyordu (25 kN LOX/RP-1, ölçüldü 24 Ara 2026).
        if not isinstance(results.get('motor_geometry'), dict):
            from hrma.export.motor_geometry import \
                liquid_results_to_motor_geometry
            results = dict(results, motor_geometry=
                           liquid_results_to_motor_geometry(results))
        r = size_parts(results, 'liquid')
        astar = [p for p in r['parts']
                 if str(p.get('name', '')).startswith('ablative_liner')]
        if len(astar) == 4:
            top = 0.0
            from hrma.analysis.engine_mass_properties import \
                revolved_body_properties
            for p in astar:
                # V310/H4: silika-fenolikte tablo yoğunluğu boştur, kaynak
                # malzeme kaydıdır (``part_ablative`` ile aynı kural); boş
                # değer ``float`` hatası verip yalnız oda astarını bırakıyordu
                rho = ABLATIVE_MATERIALS[p['material']['liner_key']][
                    'density_kg_m3'] or get_material(
                        p['material']['key'])['density']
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
    try:
        tanklar = []
        for ad in ('oxidizer_tank', 'fuel_tank'):
            t = results['propellant_tanks'][ad]
            tanklar.append((
                K.num(t['propellant_data']['volume_required']) * 1e-3,  # L
                K.num(t['structural']['pressure_rating']) * 1e5))       # bar
        for v, p in tanklar:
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
            _item('pressurant_gas', kg, f'{gaz}: hrma.analysis.'
                  'pressurant_sizing.regulated_pressurant, both tanks at '
                  'their published pressure')], []


def engine_mass_cross_check(results) -> Dict[str, Any]:
    """Turbopompalı motorun kuru kütlesi ve yanında bağımsız bağıntı.

    62,7 kN üstünde motorun kuru kütlesi kalemlerinin toplamıdır ve 14
    yayımlanmış motorla ayarlanır (``engine_total``, karar B28-3); aday onu
    okur. ``relation``: yayımlanmış motorlara uydurulan hacim debisi
    bağıntısı (``engine_total.relation_check``). Çizilen odayı ve nozulu
    görmediği için kalemlerden bağımsızdır; kütleye girmez. 62,7 kN altında
    bağıntı toplam vermez (``not_evaluated``)."""
    from hrma.analysis.engine_mass_model import estimate_from_results
    t = K.get(results, 'component_sizing', 'engine_total') or {}
    if t.get('method') == 'published_engines':
        b = t.get('relation_check') or {}
        return {'status': 'ok', 'dry_mass_kg': K.num(t.get('mass_kg')),
                'low_kg': K.num(t.get('low_kg')),
                'high_kg': K.num(t.get('high_kg')),
                'relation': {
                    ad: b.get(alan) if ad == 'status' else K.num(b.get(alan))
                    for ad, alan in (('status', 'status'),
                                     ('dry_mass_kg', 'dry_mass_kg'),
                                     ('low_kg', 'dry_mass_low_kg'),
                                     ('high_kg', 'dry_mass_high_kg'))},
                'basis': str(t.get('basis'))[:300],
                'source': 'component_sizing.engine_total; the same number '
                          'as the engine item of dry_mass_kg'}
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
    # Ucun yanıtında çizilen bütün parçalar kuru kütlenin içindedir
    # (``/calculate``: ``apply_injector_to_dry_mass``); ikinci kez sayılmaz.
    if motor_class == 'hybrid' and K.num(K.get(
            results, 'structural_analysis', 'weight_analysis',
            'injector_weight')) is None:
        isler.append(hybrid_drawn_parts(results))
    if motor_class == 'liquid':
        # Motor plakayı kendisi tarttıysa (kuru kütlede) ikinci kez sayılmaz.
        # Yayımlanmış motorlardan gelen toplamda plaka zaten İÇERİDEDİR.
        if K.num(K.get(results, 'component_sizing', 'component_masses',
                       'injector_assembly')) is None and K.get(
                results, 'component_sizing', 'engine_total',
                'method') != 'published_engines':
            plaka = injector_plate(motor_class, results)
            if not plaka[0]:
                neden = plaka[1][0]['reason']
                plaka = liquid_injector_plate(results)
                for q in plaka[0]:
                    q['basis'] = (f"{q['basis']}; the plate module could not "
                                  f'size it: {neden}')[:600]
            isler.append(plaka)
        isler.append(pressurant(results))
        # Astarı motor da tartar (``component_masses.ablative_liner``, kuru
        # kütlenin içinde); burada ikinci kez sayılıyordu.
        if results.get('cooling_type') == 'ablative' and K.num(K.get(
                results, 'component_sizing', 'component_masses',
                'ablative_liner')) is None:
            isler.append(ablative_liner(results))
    for a, b in isler:
        kalem += a
        eksik += b
    return kalem, eksik

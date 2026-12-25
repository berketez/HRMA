"""Kubbe flanşı, itki çerçevesinin yüküyle (gimballi sıvı motor).

3.1.0 (G5, 24 Ara 2026; karar 21:16). Gimballi motorda montaj gövdesinin
(L13) yerini dört ayaklı itki çerçevesi alır; ayak halkası kubbe flanşının
(``L12-dome``) ön yüzüne kaynaklanır. Flanş birleşimi yalnız basınca göre
boyutlanmıştı; burada aynı flanş, cıvata grubu ve kaynak çerçevenin yüküyle
yeniden denetlenir.

Yük. Gimbal pivotundaki yanal kuvvet ``V`` (itkinin yanal bileşeni + eyleyici,
``part_gimbal.design_gimbal`` ``side_load_n``) ek yerine ``M = V · h``
momentini getirir; ``h`` pivotun ek yerine (x = 0) uzaklığıdır. Eksenel itki
``F`` çerçeveden flanşa basar.

Birleşim. Moment, conta çapında eşdeğer basınca çevrilir:
``p_eş = 16 M / (π G³)`` (dış momentin en büyük çizgisel yükünü veren basınç;
boru flanşlarında "equivalent pressure", M. W. Kellogg yöntemi). İtki
birleşimi SIKIŞTIRIR; bu yardım sayılmaz. Halka gerilmesi ve kaynak basınçla
doğrusaldır, cıvata grubu ``part_flange_joint.evaluate_bolts`` ile yeniden
çözülür.

Ayak yükü. Ayak halkasının en büyük çizgisel yükü ``F/(2πr) + M/(πr²)`` flanşı
cıvata dairesine karşı eğer: iki kenarı serbest halka plaka
(``part_retention.annular_plate``). Kubbenin rijitliği ve arkadaki kasa
flanşının dayanması sayılmaz; gerilme birleşimin halka gerilmesine eklenir.
Bu iki varsayım sonucu güvenli tarafta tutar.
"""

import math
import re
from typing import Any, Dict, Optional

__all__ = ['CRITERION_TEXT', 'check_dome_flange', 'SOURCES', 'joint_pressure_for']

FUNCTION = 'hrma.analysis.thrust_frame_flange.check_dome_flange'
SOURCES = {
    'equivalent_pressure': {
        'text': 'the bending moment on a flanged joint is replaced by the '
                'pressure 16 M / (pi G^3) that gives the same largest line '
                'load at the gasket circle',
        'citation': 'M. W. Kellogg Company, Design of Piping Systems '
                    '(equivalent pressure method)',
        'verified': False,
        'note': 'the book was not opened; the formula is derived here: '
                'M/(pi G^2/4) = p G/4'}}

#: Emniyet adı -> (TR, EN) kullanıcı metni.
CRITERION_TEXT = {
    'flange_ring': ('gövde flanşının halka gerilmesi',
                    'ring stress of the case flange'),
    'case_wall_hub_on_limit': ('oda cidarı, flanş dibinde eğilme',
                               'chamber wall bending at the flange'),
    'case_wall_total_on_limit': ('oda cidarı, flanş dibinde toplam gerilme',
                                 'total chamber wall stress at the flange'),
    'mate_flange_ring': ('kubbe flanşının halka gerilmesi',
                         'ring stress of the dome flange'),
    'mate_case_wall_hub_on_limit': ('kubbe cidarı, flanş dibinde eğilme',
                                    'dome wall bending at the flange'),
    'mate_case_wall_total_on_limit': (
        'kubbe cidarı, flanş dibinde toplam gerilme',
        'total dome wall stress at the flange'),
    'weld_throat': ('gövde flanşının kaynağı', 'weld of the case flange'),
    'mate_weld_throat': ('kubbe flanşının kaynağı',
                         'weld of the dome flange'),
    'bolt_proof_at_max_preload': ('cıvata, en yüksek ön yükte',
                                  'bolt proof load at the highest preload'),
    'bolt_separation_at_min_preload': ('ek yerinin açılması',
                                       'joint separation'),
    'bolt_ultimate': ('cıvata kopması', 'bolt fracture'),
    'bolt_washer_bearing_yield': ('pul altında ezilme',
                                  'bearing under the washers')}

#: Basınç arttıkça küçülen yapısal emniyetler ve kendi sınırları (hedef
#: katsayı ya da sınır gerilmesine göre 1).
_ON_LIMIT = '_on_limit'


def equivalent_pressure_mpa(moment_n_mm: float, seal_diameter_mm: float) \
        -> float:
    """``16 M / (π G³)`` [MPa]."""
    return 16.0 * moment_n_mm / (math.pi * seal_diameter_mm ** 3)


def _bolts(joint, parts, load_n):
    """Aynı cıvata grubu, artan ayırıcı yükle."""
    from hrma.analysis import part_flange_joint as pf
    from hrma.data.materials_db import get_material
    n, size, _boy, cls = re.match(
        r'(\d+) x (M\d+) x ([\d.]+) - (\S+)', joint['designation']).groups()
    uyeler = []
    for pid, taraf in (('L12', 'case'), ('L12-dome', 'mate')):
        key = parts[pid]['material']['key']
        uyeler.append((key, float(get_material(key)['yield_strength']) / 1e6,
                       joint['load_spreading_ring_mm'][taraf]))
    return pf.evaluate_bolts(size, cls, int(n), joint['grip_mm'], load_n,
                             uyeler, joint['target_safety_factor'],
                             joint.get('bolt_temperature_k'))


def check_dome_flange(gimbal: Dict[str, Any], plan: Dict[str, Any]) \
        -> Optional[Dict[str, Any]]:
    """Denetim kaydı; gimbal çizilmiyorsa ``None``.

    ``ok``: her emniyet kendi hedefini tutuyor. ``governing``: en düşük
    emniyet/hedef oranı. Emniyetler ``safety_factors``ta, hedefleri
    ``required``dadır."""
    from hrma.analysis import part_retention as pr
    from hrma.data.materials_db import get_material
    if (gimbal or {}).get('status') != 'computed':
        return None
    parts = {p['id']: p for p in plan['parts']}
    joint = ((plan.get('checks') or {}).get('joints') or {}).get('head_end')
    flange = parts.get('L12-dome')
    if joint is None or flange is None:
        return {'ok': None, 'reason': 'the head flange joint is not drawn, so '
                'the thrust frame load cannot be checked on it'}
    F, V = gimbal['inputs']['thrust_n'], gimbal['side_load_n']
    kol = -gimbal['pivot_x_mm']             # ek yeri x = 0
    M = V * kol
    G = joint['seal_diameter_mm']
    # Birleşim çerçeve payıyla boyutlandıysa emniyetleri o basınçtadır.
    p_b = joint['design_pressure_bar'] / 10.0
    p = ((plan['checks'].get('thrust_frame_allowance') or {}).get(
        'base_pressure_bar') or 10.0 * p_b) / 10.0
    p_es = equivalent_pressure_mpa(M, G)
    k = (p + p_es) / p_b
    mat = get_material(flange['material']['key'])
    sy = float(mat['yield_strength']) / 1e6
    nu = float(mat.get('poisson_ratio') or 0.3)
    foot = gimbal['foot_ring']
    r_f = 0.5 * (foot['r_in_mm'] + foot['r_out_mm'])
    r_i = min(r for _x, r in flange['geometry']['profile_rz_mm'])
    t = flange['dims']['thickness_mm']['value']
    toplam = F + 2.0 * M / r_f
    plaka = pr.annular_plate(
        flange['dims']['outer_diameter_mm']['value'] / 2.0, r_i,
        joint['bolt_circle_diameter_mm'] / 2.0, t, nu, line_load_n=toplam,
        load_r=r_f)['stress_max_mpa']
    hedef = joint['target_safety_factor']
    once = joint['structural_safety_factors']
    sf, gerek = {}, {}
    for ad, v in once.items():
        sf[ad] = v / k
        gerek[ad] = 1.0 if ad.endswith(_ON_LIMIT) else hedef
    halka = sy / once['mate_flange_ring'] * k
    sf['mate_flange_ring'] = sy / (halka + plaka)
    civata = _bolts(joint, parts, joint['bolt_load_with_prying_n'] * k)
    for ad, v in (civata['safety_factors'] or {}).items():
        sf['bolt_' + ad] = v
        gerek['bolt_' + ad] = civata['limits'][ad]
    en = min(sf, key=lambda a: sf[a] / gerek[a])
    return {
        'ok': bool(civata['safety_factors']) and all(
            sf[a] >= gerek[a] * (1.0 - 1e-9) for a in sf),
        'part': 'L12-dome', 'function': FUNCTION,
        'thrust_n': F, 'side_load_n': V, 'lever_mm': kol,
        'moment_n_m': M / 1e3, 'seal_diameter_mm': G,
        'design_pressure_bar': p * 10.0,
        'joint_sized_for_bar': p_b * 10.0,
        'equivalent_pressure_bar': p_es * 10.0,
        'foot_radius_mm': r_f, 'foot_line_load_n_mm':
            toplam / (2.0 * math.pi * r_f),
        'foot_bending_mpa': plaka, 'ring_stress_mpa': halka,
        'safety_factors': sf, 'required': gerek,
        'governing': en, 'governing_sf': sf[en], 'governing_required':
            gerek[en],
        'preload_n': civata['preload_n'],
        'tightening_torque_nm': civata.get('tightening_torque_nm'),
        'basis': 'the thrust frame moment is added to the design pressure as '
                 'an equivalent pressure on the seal circle; the thrust '
                 'itself closes the joint and is not credited; the foot ring '
                 'load bends the flange as a free annular plate held at the '
                 'bolt circle, and that stress is added to the ring stress'}


def joint_pressure_for(check):
    """Birleşimin yeniden boyutlanacağı basınç [bar]: tutmayan en kötü
    emniyet, basınçla ters orantılı sayılarak hedefine taşınır."""
    return check['joint_sized_for_bar'] * max(
        check['required'][a] / v for a, v in check['safety_factors'].items())

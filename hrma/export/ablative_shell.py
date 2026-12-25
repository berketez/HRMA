"""Ablatif sıvı motorun metal kabuğu: kütle ve çizim için tek okuma noktası.

V310/T23. Kabuk astarın DIŞINDADIR; iç çapı motorun yayımladığı
``structural_analysis.chamber_structure.shell_bore_diameter_mm``dir. Boyutu
``hrma.analysis.part_ablative.shell_parts`` verir; burada yeni hesap yoktur.

Motorun oda ve nozul kütlesi gaz çapındaki borudan geliyordu: RP-1/LOX 10 kN,
50 bar motorda oda 9,40 kg, çizilen kabuk 15,84 kg (ölçüldü, 24 Ara 2026).
"""
import math
from typing import Any, Dict, Optional

#: Kabuk parçası -> motor kütlesinin kalemi.
SHELL_MASS_ITEMS = {'L05': 'combustion_chamber', 'L10': 'nozzle_assembly'}
LINER_ID = 'L09'
LINER_MASS_ITEM = 'ablative_liner'


def item_of(part_id: str) -> Optional[str]:
    """Parçanın motor kütlesindeki kalemi; kabuk ya da astar değilse None."""
    taban = part_id.split('-')[0]
    return LINER_MASS_ITEM if taban == LINER_ID else SHELL_MASS_ITEMS.get(
        taban)


def shell_sections(plan) -> Optional[Dict[str, Any]]:
    """Plandaki kabuk ve astar kesitleri (teknik çizim ve DXF).

    ``{'shell': {'L05': [[x, r]…], 'L10': …}, 'liner': [[[x, r]…]…],
    'outer_radius_mm', 'bore_mm'}``; ablatif kabuk çizilmediyse ``None``."""
    parca = {p['id']: p['geometry'].get('profile_rz_mm')
             for p in (plan or {}).get('parts') or ()}
    astar = [v for k, v in sorted(parca.items())
             if k.split('-')[0] == LINER_ID and v]
    kabuk = {k: parca[k] for k in SHELL_MASS_ITEMS if parca.get(k)}
    if not astar or len(kabuk) != len(SHELL_MASS_ITEMS):
        return None
    l05 = next(p for p in plan['parts'] if p['id'] == 'L05')
    olcu = l05['dims'].get('bore_diameter_mm') or l05['dims'][
        'inner_diameter_mm']
    return {'shell': kabuk, 'liner': astar, 'bore_mm': olcu['value'],
            'outer_radius_mm': max(r for v in kabuk.values() for _x, r in v)}


def _revolved_kg(profile, density) -> float:
    """Kapalı kesitin dönel kütlesi (Pappus–Guldin) [kg]."""
    top = 0.0
    for (x0, r0), (x1, r1) in zip(profile, list(profile[1:]) + [profile[0]]):
        top += (r0 + r1) * (x0 * r1 - x1 * r0) / 6.0
    return 2.0 * math.pi * abs(top) * 1e-9 * float(density)


def sized_shell_masses(results: Any) -> Optional[Dict[str, float]]:
    """Kabuğun kütlesi [kg], montaj kurulmadan (yakıt geçitleri hariç).

    Motorun kendi kuru kütlesinin ilk hesabı bunu okur; montaj kurulunca
    yerini tartılan parça alır (``assembly_weights.drawn_head_end_mass``).
    Kabuk boyutlanamıyorsa ``None``."""
    from hrma.analysis.part_ablative import size_parts
    from hrma.data.materials_db import get_material
    if not isinstance(results.get('motor_geometry'), dict):
        from hrma.export.motor_geometry import \
            liquid_results_to_motor_geometry
        results = dict(results, motor_geometry=
                       liquid_results_to_motor_geometry(results))
    out = {}
    for p in size_parts(results, 'liquid')['parts']:
        kalem = SHELL_MASS_ITEMS.get(p['id'])
        if kalem:
            out[kalem] = _revolved_kg(p['geometry']['profile_rz_mm'],
                                      get_material(p['material']['key'])[
                                          'density'])
    return out if len(out) == len(SHELL_MASS_ITEMS) else None

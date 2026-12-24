"""Hibrit ve katı nozulunun gövde eti: TEK kaynak çizilen motordur (3.1.0, T27).

Aynı hibritin nozul gövdesi programda beş sayıyla geçiyordu (örnek hibrit):
yanıt 1,16 mm (boğaz kuralı, grafit ekin hemen dışında), tek parça CAD 2,73 mm,
ısıl analiz 2,73 mm, tam motor montajı ve yapısal analiz 7,50 mm. Kütle 7,50
mm'den tartılıyor, emniyet katsayısı 1,16 mm'ye aitti. Ölçüm:
``docs/scofield/raw/OH/V310/bit-nozul-eti/HARITA_ONCE.md``.

* **Gövdenin eti** montajın çizdiği ve tartılan parçanınkidir (H10 / S09,
  ``part_nozzle_housing``).
* **Gereken en az et** gerilme kurallarının o parçanın cebinde istediği ettir;
  gövdenin eti diye yazılmaz. Çizilen et ondan kalın olabilir (ön yüzdeki
  conta oluğu gibi bir yapım şartı yüzünden).
* **Emniyet katsayısı** çizilen etindir: iki gerilme kuralının (boğaz kuralı;
  kalın cidar + eksenel yük) verdiği iki sayının küçüğü.
* **Boğaz eki** ayrı parçadır ve kendi etiyle yazılır.

Burada ölçü ÜRETİLMEZ; sayılar planın kaydından okunur.
"""

import copy
from typing import Any, Dict, Optional

__all__ = ['DRAWN_BASIS', 'drawn_nozzle_body', 'governing_condition',
           'housing_safety_factor', 'is_drawn', 'publish_drawn_body',
           'use_drawn_body']

HOUSING_IDS = {'hybrid': 'H10', 'solid': 'S09'}
INSERT_IDS = {'hybrid': 'H11', 'solid': 'S10'}
#: ``wall_thickness_basis`` ve ``thickness_source`` değeri: et çizilen gövdenin.
DRAWN_BASIS = 'drawn_nozzle_housing'
#: Nozul gövdesi motor sözlüğünde yokken yazılan yapım türü (katı motor).
CONSTRUCTION_DRAWN = 'drawn_housing'
THICKNESS_BASIS = (
    'nozzle housing of the complete motor drawing (the part that is weighed '
    'and exported): the largest of the throat-wall rule at the largest pocket '
    'radius, the thick-wall stress with the axial load, and the front-face '
    'width the smallest face-seal groove needs; rounded up to 0.5 mm. The '
    'metal is nozzle_construction.housing.material_key. '
    'required_thickness_mm is what the two stress rules alone need')
ONE_PIECE_MASS_BASIS = (
    'the one-piece CAD nozzle: the wall of the drawn metal housing along the '
    'gas contour x the housing density; the throat insert, its sleeve and '
    'the liners are separate parts of the complete motor and are not in it')
SEAL_FACE_BASIS = (
    'the front face of the nozzle housing has to hold the smallest face-seal '
    'groove and its two shoulders; that width is larger than the wall the '
    'stress rules need')
SAFETY_BASIS = (
    'the drawn housing wall: the lower of (a) the throat-wall rule t = SCF x '
    'p_design x r x SF / sigma_y at the largest pocket radius and (b) the '
    'thick-wall (Lame) von Mises stress with the axial load at the warm yield '
    'strength')


def _pos(v) -> Optional[float]:
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0.0
    return float(v) if ok and v < float('inf') else None


def housing_safety_factor(check: Dict[str, Any]) -> Optional[float]:
    """Çizilen etin emniyeti [-]: iki gerilme kuralının küçüğü.

    Boğaz kuralında et ile emniyet doğru orantılıdır (t = SCF·p·r·SF/σ), yani
    SF = hedef × çizilen et / kuralın istediği et."""
    hedef, t, kural = (_pos(check.get(k)) for k in (
        'target', 'wall_mm', 'rule_wall_mm'))
    lame = _pos(check.get('safety_factor'))
    aday = [v for v in (lame, hedef * t / kural
                        if hedef and t and kural else None) if v]
    return min(aday) if len(aday) == 2 else None


def governing_condition(check: Dict[str, Any]) -> str:
    """Eti belirleyen: ``'stress'`` ya da ``'seal_face'`` (conta oluğu)."""
    gerilme = max(check['rule_wall_mm'], check['lame_wall_mm'])
    return 'stress' if gerilme >= check['seal_face_wall_mm'] else 'seal_face'


def drawn_nozzle_body(plan: Dict[str, Any], motor_type: str
                      ) -> Optional[Dict[str, Any]]:
    """Montaj planının nozul gövdesi ve boğaz eki; çizilemediyse ``None``."""
    pid = HOUSING_IDS.get(motor_type)
    parca = {p['id']: p for p in plan.get('parts') or ()}
    g, h = parca.get(pid), (plan.get('checks') or {}).get(pid)
    if g is None or not isinstance(h, dict):
        return None
    t, sf = _pos(h.get('wall_mm')), housing_safety_factor(h)
    if t is None or sf is None:
        return None
    ek = next((p for i, p in sorted(parca.items())
               if i.split('-')[0] == INSERT_IDS[motor_type]), None)
    ek_t = _pos((((ek or {}).get('dims') or {}).get('thickness_mm')
                 or {}).get('value'))
    return {
        'part': pid, 'material_key': (g.get('material') or {}).get('key'),
        'thickness_mm': t,
        'required_thickness_mm': max(h['rule_wall_mm'], h['lame_wall_mm']),
        'governing_condition': governing_condition(h),
        'governing_thickness_mm': h['required_wall_mm'],
        'inner_radius_mm': g['dims']['largest_pocket_diameter_mm'][
            'value'] / 2.0,
        'safety_factor': sf, 'safety_factor_target': h['target'],
        'von_mises_MPa': h['von_mises_MPa'],
        'yield_strength_warm_MPa': h['yield_MPa'],
        'design_pressure_bar': h['design_pressure_bar'],
        'thickness_basis': THICKNESS_BASIS, 'safety_factor_basis': SAFETY_BASIS,
        'insert': None if ek_t is None else {
            'part': INSERT_IDS[motor_type], 'thickness_mm': ek_t,
            'material_key': (ek.get('material') or {}).get('key')}}


def publish_drawn_body(results: Dict[str, Any], body: Optional[Dict]) -> bool:
    """Çizilen gövdeyi kendi adıyla yazar:
    ``nozzle_geometry.nozzle_construction.drawn``. Öbür alanlara dokunmaz."""
    if not body:
        return False
    ng = results.get('nozzle_geometry')
    if not isinstance(ng, dict):
        ng = results['nozzle_geometry'] = {}
    yap = ng.get('nozzle_construction')
    ng['nozzle_construction'] = dict(
        yap if isinstance(yap, dict) else {'type': CONSTRUCTION_DRAWN},
        drawn=copy.deepcopy(body))
    return True


def is_drawn(nozzle_geometry: Any) -> Optional[Dict[str, Any]]:
    """Yayımlanan nozul eti çizilen gövdeninkiyse gövde kaydı, değilse
    ``None``."""
    ng = nozzle_geometry if isinstance(nozzle_geometry, dict) else {}
    if ng.get('wall_thickness_basis') != DRAWN_BASIS:
        return None
    return (ng.get('nozzle_construction') or {}).get('drawn')


def use_drawn_body(results: Dict[str, Any], body: Optional[Dict]) -> bool:
    """Yanıtın nozul eti ve emniyeti çizilen gövdenin olur (sayı adımı).
    Yapısal bloğun nozul satırı aynı işlevle (``_analyze_nozzle_structure``)
    çizilen ette ve cepte yeniden koşar."""
    if not publish_drawn_body(results, body):
        return False
    from hrma.data.materials_db import get_material_safe
    ng = results['nozzle_geometry']
    yap = ng['nozzle_construction']
    mal, key = get_material_safe(body['material_key'])
    eski = yap.get('housing') if isinstance(yap.get('housing'), dict) else {}
    yap['housing'] = dict(
        eski, material_key=key, material=mal.get('name', key),
        density_kg_m3=float(mal['density']), thickness_source=DRAWN_BASIS,
        **{k: body[k] for k in (
            'thickness_mm', 'required_thickness_mm', 'inner_radius_mm',
            'governing_condition', 'safety_factor', 'safety_factor_target',
            'safety_factor_basis', 'thickness_basis')})
    if body['insert'] is not None and isinstance(yap.get('insert'), dict):
        yap['insert'] = dict(
            yap['insert'], thickness_mm=body['insert']['thickness_mm'],
            thickness_source=DRAWN_BASIS,
            thickness_basis='radial wall of the throat insert of the complete '
                            'motor drawing at the throat, before the burn; '
                            'erosion_recession_mm is what the burn removes')
    # ``wall_material`` ve ``wall_safety_factor`` kullanıcının seçtiği nozul
    # malzemesi ve hedef katsayıdır; değişmez. Gövdenin malzemesi ve
    # katsayısı ``nozzle_construction.housing``dadır.
    ng.update(wall_thickness=body['thickness_mm'],
              wall_thickness_basis=DRAWN_BASIS,
              wall_sizing_rule=THICKNESS_BASIS)
    if ng.get('estimated_mass') is not None:
        ng['estimated_mass'] = _one_piece_mass_kg(
            results, body['thickness_mm'], float(mal['density']))
        ng['estimated_mass_basis'] = ONE_PIECE_MASS_BASIS
    _structural(results, body, mal, key)
    return True


def _one_piece_mass_kg(results, wall_mm, density):
    """Tek parça CAD katısının kütlesi (çizilen kontur, aynı işlev)."""
    from hrma.analysis.structural_analysis import drawn_nozzle_shell_mass_kg
    from hrma.engines.nozzle_design import sample_nozzle_inner_contour
    return float(drawn_nozzle_shell_mass_kg(
        sample_nozzle_inner_contour(results)[0], wall_mm / 1000.0, density))


def _structural(results, body, mal, key):
    """Hibritin yapısal bloğunda nozul satırı ve ona bağlı hükümler."""
    from hrma.analysis.structural_analysis import (
        StructuralAnalyzer, safety_factor_target_earned)
    yapi = results.get('structural_analysis')
    eski = yapi.get('nozzle_analysis') if isinstance(yapi, dict) else None
    if not isinstance(eski, dict):
        return
    an = StructuralAnalyzer()
    t = body['thickness_mm'] / 1000.0
    yeni = an._analyze_nozzle_structure(
        body['design_pressure_bar'] * 1e5, eski['throat_diameter'] / 1000.0,
        2.0 * results['nozzle_geometry']['nozzle_construction']['housing'][
            'inner_radius_mm'] / 1000.0, mal, eski['nozzle_type'],
        design_safety_factor=body['safety_factor_target'],
        actual_throat_thickness=t, thickness_sized_by_hrma=True,
        shell_inner_radius=body['inner_radius_mm'] / 1000.0,
        minimum_thickness=(t if body['governing_condition'] == 'seal_face'
                           else None))
    # Sütun, yapısal modülün kasa çapındaki kuralıdır; nozula ait değildir.
    yeni['chamber_thickness'] = eski.get('chamber_thickness')
    kural_sf, yeni['safety_factor'] = (yeni['safety_factor'],
                                       body['safety_factor'])
    yeni.update(safety_factor_target_earned(
        body['safety_factor_target'], body['safety_factor'],
        yeni['governing_condition'],
        SEAL_FACE_BASIS if body['governing_condition'] == 'seal_face'
        else None))
    if body['safety_factor'] < kural_sf * (1.0 - 1e-9):
        # Kalın cidar hesabı daha düşük: gerilme ve akma da onundur.
        yeni.update(throat_stress=body['von_mises_MPa'],
                    yield_strength_used_MPa=body['yield_strength_warm_MPa'])
    yeni.update(
        material_key=key, material_name=mal.get('name'),
        material_source=eski.get('material_source'),
        required_throat_thickness=body['required_thickness_mm'],
        throat_thickness_source=(
            'nozzle_geometry.nozzle_construction.housing.thickness_mm (the '
            f"nozzle housing of the complete motor drawing, part "
            f"{body['part']}; the throat insert is not a pressure shell)"))
    yapi['nozzle_analysis'] = yeni
    _refresh_safety(an, yapi, eski, yeni)


def _refresh_safety(an, yapi, eski, yeni):
    """Emniyet özeti: yalnız nozul satırına bağlı alanlar yenilenir.

    Aynı işlev eski ve yeni nozul satırıyla iki kez koşar; iki sonuç arasında
    değişmeyen alan yayımlandığı gibi kalır."""
    ozet, oda = yapi.get('safety_analysis'), yapi.get('chamber_analysis')
    mal = yapi.get('material_properties')
    if not all(isinstance(b, dict) for b in (ozet, oda, mal)):
        return

    def kos(nozul):
        return an._analyze_safety_factors(
            copy.deepcopy(oda), copy.deepcopy(nozul),
            copy.deepcopy(yapi['end_cap_analysis']), mal,
            buckling_analysis=copy.deepcopy(yapi.get('buckling_analysis')),
            wall_temperature_K=ozet.get('derating_wall_temperature_K'),
            peak_wall_temperature_K=ozet.get('peak_wall_temperature_K'),
            peak_wall_temperature_basis=ozet.get(
                'peak_wall_temperature_basis'),
            model_validity={'model_validity_limit_exceeded': ozet.get(
                'model_validity_limit_exceeded')},
            fatigue_analysis=copy.deepcopy(yapi.get('fatigue_analysis')))
    a, b = kos(eski), kos(yeni)
    yapi['safety_analysis'] = dict(
        ozet, **{k: v for k, v in b.items() if a.get(k) != v})

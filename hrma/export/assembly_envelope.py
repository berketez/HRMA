"""Tam montajın uçuşa giden ölçüleri: en geniş çap, kıç ucu, ağırlık merkezi.

3.1.0 (G1). Uçuş aracı motorun dış çapını kasadan ve nozuldan okuyordu;
çizilen flanşlar (örnek hibrit Ø222 mm, kasa Ø114 mm) gövde çapına girmiyordu.
Ağırlık merkezi de hesaplandığı hâlde uçuş motoru kendi boyunun ortasında
sayıyordu. Burada ÖLÇÜ ve YOĞUNLUK YOKTUR: parçalar ``assembly_full``,
hacimler ``assembly_mass``, yarıçaplar ``assembly_model``dendir.

Eksen: ``x`` enjektör yüzünden çıkışa doğru, mm. ``aft_end_mm`` nozulun çıkış
düzlemidir; kıçtan ölçülen istasyon = ``aft_end_mm − x``.
"""

import hashlib
import json
import math
import threading
from collections import OrderedDict
from typing import Any, Dict

__all__ = ['assembly_stations', 'computed_stations']

#: Nozulun gövdesi (kıç ucu onun çıkış düzlemidir).
_NOZZLE_PARTS = {'hybrid': ('H10',), 'solid': ('S09',), 'liquid': ('L07', 'L05')}
#: Aynı motor sonucuyla art arda gelen istekler planı yeniden kurmaz.
_CACHE_SIZE = 8
_cache: 'OrderedDict[str, Dict[str, Any]]' = OrderedDict()
_lock = threading.Lock()

BASIS = (
    'complete motor as drawn (full CAD assembly): envelope_diameter_mm = twice '
    'the largest radius of any drawn part (flanges and manifolds included), '
    'aft_end_mm = nozzle exit plane, center_of_gravity_mm = dry parts, '
    'propellant_cg_mm = propellant grain; x from the injector face to the exit')


def _reach_mm(m) -> float:
    """Parçanın motor ekseninden en uzak noktası [mm]. Yandan giren boruda
    (yakıt girişi) uzak nokta borunun ucundaki çemberdedir: ``√(x² + r²)``,
    x borunun kendi ekseninde; ``r_max`` yalnız x'i söyler."""
    if m.radial is None:
        return float(m.r_max)
    return max(math.hypot(x, r) for x, r in m.radial.local.exterior.coords)


def assembly_stations(models, masses, motor_type: str) -> Dict[str, Any]:
    """Kurulmuş montajdan dört ölçü [mm]. Okunamayan ölçü ``None``."""
    parcalar = [m for m in models.values() if m.cls != 'propellant']
    en_genis = max(parcalar, key=_reach_mm) if parcalar else None
    kic = [models[k].x_range[1] for k in _NOZZLE_PARTS[motor_type]
           if k in models]
    bos, dolu = masses['empty'], masses['loaded']
    itici = dolu['mass_kg'] - bos['mass_kg']
    return {
        'envelope_diameter_mm': (None if en_genis is None
                                 else 2.0 * _reach_mm(en_genis)),
        'envelope_part': None if en_genis is None else en_genis.id,
        'aft_end_mm': float(max(kic)) if kic else None,
        'center_of_gravity_mm': float(bos['cg_mm'][0]),
        'drawn_dry_mass_kg': float(bos['mass_kg']),
        # Dolu − boş farkından; sıvıda itici tanktadır, montajda yoktur.
        'propellant_cg_mm': (
            float((dolu['mass_kg'] * dolu['cg_mm'][0]
                   - bos['mass_kg'] * bos['cg_mm'][0]) / itici)
            if itici > 1e-9 * max(bos['mass_kg'], 1e-9) else None),
        'stations_basis': BASIS}


def computed_stations(motor_data: Any, motor_type: str) -> Dict[str, Any]:
    """Motor sonucundan montajı kurup ölçer; kurulamazsa neden.

    ``status``: ``'computed'`` | ``'not_evaluated'`` (``reason``). Sonuç motor
    verisinin özetiyle saklanır.
    """
    anahtar = motor_type + ':' + hashlib.sha1(json.dumps(
        motor_data, sort_keys=True, default=str).encode('utf-8')).hexdigest()
    with _lock:
        if anahtar in _cache:
            _cache.move_to_end(anahtar)
            return dict(_cache[anahtar])
    from hrma.export.assembly_full import draw_true_curves, size_full_motor
    from hrma.export.assembly_mass import mass_properties
    from hrma.export.assembly_model import build_models
    try:
        # Motoru tartan yolla AYNI kesit (``assembly_weights.
        # drawn_motor_mass``: gerçek yaylar). Kirişli kesit 8e-6 ayrı tartıyor,
        # uçuş "başka motor" deyip flanşlı ölçüyü ve ağırlık merkezini
        # atıyordu (3 kN hibrit adayı 245 yerine 136 mm, ölçüldü).
        plan = draw_true_curves(size_full_motor(motor_data, motor_type))
        modeller = build_models(plan, drop_invalid=True)
        out = dict(assembly_stations(
            modeller, mass_properties(modeller, motor_type, motor_data),
            motor_type), status='computed')
    except (ValueError, KeyError, TypeError, ArithmeticError,
            AttributeError, IndexError, StopIteration) as e:
        out = {'status': 'not_evaluated',
               'reason': f'the complete motor could not be assembled '
                         f'({type(e).__name__}: {str(e)[:200]})'}
    with _lock:
        _cache[anahtar] = dict(out)
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return out

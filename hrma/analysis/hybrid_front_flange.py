"""Hibritte ön flanşın kaynaklanabildiği en ince kasa cidarı (karar, 24 Ara).

Ön flanş kasa borusuna kaynaklanır. Boru inceyse cıvata momentinin boruda
yarattığı yerel eğilme (``part_flange_joint.case_wall_junction_stress``)
sınırı aşar ve hiçbir flanş kalınlığı bunu kapatmaz: ISO cıvatalarının hepsi
elenir, flanş çizilemez. 3.1.0'ın ilk hâlinde kullanıcı o zaman "kuru kütle
eksik" uyarısı görüyordu. Cidarı HRMA seçtiyse cidar burada bulunan en ince
değere çıkar; kullanıcının yazdığı cidara dokunulmaz.

Burada flanş kuralı YOKTUR: her cidar ``part_flange_joint.size_parts`` ile
sınanır, yani montajın çizdiği birleşimin kendisi koşar. Yalnız kasa kaydının
dış yarıçapı değişir; basınç, dayanım, kubbe ve cıvata planı aynıdır.
"""
import copy
import math

#: Aranan cidarın adımı [mm] (HRMA seçimi: tornada tutulan basamak).
WALL_STEP_MM = 0.1
#: HRMA cidarı, gerilme kuralının istediği etin en çok bu katına çıkarır
#: (karar 3, 24 Ara 2026).
WALL_LIMIT_FACTOR = 2.0
#: Tutan bir cidar aranırken denenen katlar (seçili cidara göre; yalnız arama
#: düzeni, sonucu 0,1 mm basamağına ikiye bölme indirir).
SEARCH_FACTORS = (1.25, 1.5, 2.0, 3.0)
CASE, FLANGE = 'H01', 'H01-fwd'


def _joint(plan):
    return ((plan.get('checks') or {}).get('joints') or {}).get(
        'forward_closure') or {}


def _context(plan):
    """Flanş modülünün gördüğü komşular: birleşimin kendi parçaları hariç."""
    kendi = ('H01-', 'H04-flange', 'H12', 'H14')
    return [p for p in plan['parts'] if not p['id'].startswith(kendi)]


def _with_wall(case, wall_mm):
    """Kasa kaydının dış yarıçapı ``iç yarıçap + wall_mm`` olan kopyası."""
    case = copy.deepcopy(case)
    r_in, r_out = case['bbox_mm']['r_mm']
    yeni = r_in + wall_mm
    case['bbox_mm']['r_mm'] = [r_in, yeni]
    case['geometry']['profile_rz_mm'] = [
        [x, yeni if abs(r - r_out) < 1e-6 else r]
        for x, r in case['geometry']['profile_rz_mm']]
    return case


def drawable_at(results, plan, wall_mm):
    """``wall_mm`` cidarlı kasada ön flanş çiziliyor mu?"""
    from hrma.analysis import part_flange_joint
    parcalar = [_with_wall(p, wall_mm) if p['id'] == CASE else p
                for p in _context(plan)]
    r = part_flange_joint.size_parts(results, 'hybrid', {
        'parts': parcalar, 'flange_prying': 'ring_compatibility',
        'checks': {k: v for k, v in plan['checks'].items()
                   if k != 'joints'}})
    return any(p['id'] == FLANGE for p in r['parts'])


def is_drawn(plan):
    """Planda ön flanş var mı?"""
    return any(p['id'] == FLANGE for p in plan['parts'])


def _first_drawable(results, plan, wall_mm):
    """``wall_mm``nin (flanş çizilmiyor) üstünde flanşın çizildiği en ince
    basamak [mm] ya da ``None``: önce kaba adımlarla tutan bir cidar bulunur,
    sonra aralık ``WALL_STEP_MM`` basamağına kadar ikiye bölünür. Dönen
    basamakta flanş çizilir, bir incesinde çizilmez."""
    alt = math.floor(wall_mm / WALL_STEP_MM + 1e-9)
    for kat in SEARCH_FACTORS:
        ust = math.ceil(kat * wall_mm / WALL_STEP_MM - 1e-9)
        if ust <= alt:
            continue
        if not drawable_at(results, plan, ust * WALL_STEP_MM):
            alt = ust
            continue
        while ust - alt > 1:
            orta = (alt + ust) // 2
            if drawable_at(results, plan, orta * WALL_STEP_MM):
                ust = orta
            else:
                alt = orta
        return round(ust * WALL_STEP_MM, 6)
    return None


def thinnest_wall(results, wall_mm, limit_mm):
    """Ön flanşın çizilebildiği en ince cidar.

    ``wall_mm``: bugün seçili cidar; ``limit_mm``: HRMA'nın çıkabileceği üst
    sınır. Dönüş ``None`` (birleşim zaten çiziliyor ya da çizilememesinin
    nedeni cidar değil) ya da ``{'wall_mm', 'needed_wall_mm', 'limit_mm',
    'reason'}``: ``needed_wall_mm`` flanşı tutan en ince cidar (bulunamadıysa
    ``None``), ``wall_mm`` yalnız o cidar sınırı aşmıyorsa dolu.
    """
    from hrma.export.assembly_full import size_full_motor
    plan = size_full_motor(results, 'hybrid')
    birlesim = _joint(plan)
    if is_drawn(plan) or birlesim.get('ok') is not False:
        return None     # çiziliyor ya da taban eksik (cidar değil, girdi yok)
    gerek = _first_drawable(results, plan, wall_mm)
    return {'wall_mm': gerek if gerek is not None
            and gerek <= limit_mm + 1e-9 else None,
            'needed_wall_mm': gerek, 'limit_mm': limit_mm,
            'reason': str(birlesim.get('reason') or '')}

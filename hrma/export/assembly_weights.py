"""Motorun kuru kütlesi: çizilen BÜTÜN parçaların toplamı (hibrit ve katı).

3.1.0 (B29). 3.0.x'te motorun kuru kütlesi kasa borusu, kapak, nozul ve
enjektörden (katıda ayrıca yapısal kütlenin %5'i "ateşleyici ve öbürleri")
kuruluyordu; tam montaj ise flanşları, cıvata, somun ve pulları, nozul
tutucuyu, nozul gövdesi ve astarlarını, ateşleyiciyi de çiziyordu. Örnek
hibrit: hesap 12,69 kg, montaj 61,07 kg. Artık iki sayı aynı yerden gelir:
``assembly_full.size_full_motor`` parçaları, ``assembly_mass.mass_properties``
hacmi ve malzeme yoğunluğu. Burada ÖLÇÜ ve YOĞUNLUK YOKTUR; yalnız hangi
parçanın hangi kaleme girdiği yazılıdır.

Tartılamayan parça (malzemesi seçilmemiş O-ring) ve çizilemeyen parça
kütleye 0 diye girmez: ``not_weighed`` listesinde adı ve nedeniyle durur.
"""

import re
from typing import Any, Dict, List, Optional

__all__ = ['MASS_GROUPS', 'drawn_head_end_mass', 'drawn_motor_mass',
           'part_group']

#: Kütle kalemleri (sıra ekran sırasıdır).
MASS_GROUPS = ('case', 'closure', 'injector', 'nozzle', 'insulation',
               'liner', 'joints', 'igniter', 'other')
#: Parça kimliği → kalem. İlk eşleşen geçer.
_GROUP_PATTERNS = {
    'hybrid': (
        ('joints', r'H01-|H04-|H12|H14'), ('case', r'H01$'),
        ('closure', r'H02|H04$|H05'), ('injector', r'H03'),
        ('nozzle', r'H10|H11|H09c'), ('insulation', r'H09|H08'),
        ('igniter', r'H15')),
    'solid': (
        ('joints', r'S01-|S03|S04|S14'), ('case', r'S01$'),
        ('closure', r'S02'), ('nozzle', r'S09|S10'),
        ('insulation', r'S07|S08'), ('liner', r'S06'),
        ('igniter', r'S12'))}
#: Arka birleşimin tutucusu; çizilemezse flanş ve cıvatalar da çizilmez.
_AFT_RETAINER = {'hybrid': 'H12', 'solid': 'S03'}
#: Kütlesi bilinmeden toplamın "motor" sayılamayacağı kalemler.
_REQUIRED = ('case', 'nozzle')

BASIS = (
    'every drawn part of the complete motor (the full CAD assembly): solid '
    'volume x material density. Flanges, nozzle retainer, bolts, nuts, '
    'washers, weld beads, nozzle housing, liners and igniter are included; '
    'propellant is not. Parts without a chosen material (O-rings) are listed '
    'in not_weighed')


BASIS_WITHOUT_JOINT = (
    'every part of the motor that could be drawn: solid volume x material '
    'density. The aft joint (flange, nozzle retainer, bolts, nuts, washers) '
    'could NOT be drawn and is NOT in this mass, so the dry mass is a LOWER '
    'BOUND; the reason is in joint_missing_reason')


def part_group(part_id: str, motor_type: str) -> str:
    """Parçanın kütle kalemi; tanınmayan parça ``'other'``."""
    for ad, kalip in _GROUP_PATTERNS[motor_type]:
        if re.match(kalip, part_id):
            return ad
    return 'other'


def _aft_gas_radius_mm(plan) -> Optional[float]:
    """Tanenin arkasındaki çizilen yalıtımın iç yarıçapı [mm]; yoksa
    ``None``."""
    p = next((q for q in plan['parts'] if q['id'] == 'S08b'), None)
    prof = ((p or {}).get('geometry') or {}).get('profile_rz_mm')
    if not prof:
        return None
    x0 = min(q[0] for q in prof)
    return float(min(q[1] for q in prof if abs(q[0] - x0) <= 1e-6))


def _forward_closure(plan, kutle) -> Optional[Dict[str, Any]]:
    """Katıda cıvatalı düz kapağın çizilen eti ve emniyeti (cıvata momentiyle
    kalınlaşır); kapak yalnız plandakiyse ``None``."""
    k = next((p for p in plan['parts'] if p['id'] == 'S02'), None)
    b = ((plan.get('checks') or {}).get('joints') or {}).get(
        'forward_closure') or {}
    if k is None or b.get('mate') != 'head':
        return None
    return {'thickness_mm': k['dims']['thickness_mm']['value'],
            'mass_kg': kutle['parts']['S02']['mass_kg'],
            'outer_radius_mm': k['bbox_mm']['r_mm'][1],
            'safety_factor': b['structural_safety_factors'].get(
                'closure_bending'),
            'joint_ok': b.get('ok'), 'designation': b.get('designation')}


#: Sıvıda baş taraf ve birleşimlere GİRMEYEN parçalar: cidar ve nozul kendi
#: kalemindedir (``combustion_chamber``, ``nozzle_assembly``), gimbal ve
#: bağlantı parçası (L13) gimbal kalemindedir.
_LIQUID_SHELL_OR_MOUNT = re.compile(r'L05|L06|L07|L10|L13')

HEAD_END_BASIS = (
    'every drawn part that is neither chamber wall, nozzle nor gimbal: '
    'injector plate, oxidizer dome, fuel ring, coolant manifold, inlets, '
    'flanges, welds, bolts, nuts, washers and igniter port (solid volume x '
    'material density, the same parts the full CAD assembly weighs). O-rings '
    'without a chosen material are not weighed')


def drawn_head_end_mass(motor_data: Any, without_plate: bool = False
                        ) -> Dict[str, Any]:
    """Sıvı motorun çizilen baş tarafı ve birleşimleri [kg] (H3 denetimi).

    ``without_plate``: enjektör plakası kendi kaleminde tartıldıysa (L01)
    burada ikinci kez sayılmaz. Montaj kurulamazsa ``not_evaluated`` + neden;
    kütle yerine sayı konmaz. ``missing``: baş tarafın çizilemeyen ya da
    tartılamayan parçaları (O-ring hariç); doluysa kütle bir alt sınırdır.
    """
    from hrma.export.assembly_full import draw_true_curves, size_full_motor
    from hrma.export.assembly_mass import mass_properties
    from hrma.export.assembly_model import build_models
    try:
        plan = size_full_motor(motor_data, 'liquid')
        modeller = build_models(plan, drop_invalid=True)
        kutle = mass_properties(modeller, 'liquid', motor_data)['parts']
    except (ValueError, KeyError, TypeError, ArithmeticError,
            AttributeError, IndexError, StopIteration) as e:
        return {'status': 'not_evaluated', 'basis': HEAD_END_BASIS,
                'reason': f'the complete motor could not be assembled '
                          f'({type(e).__name__}: {str(e)[:240]})'}
    # Ablatif kabuk ve astar motorun KENDİ kütlesidir (``ablative_shell``):
    # baş tarafa girmez, tartılan sayı motora verilir.
    from hrma.export.ablative_shell import item_of
    motor_parcalari = None
    if any(m.id.startswith('L09') for m in modeller.values()):
        motor_parcalari = [
            {'id': m.id, 'name': m.name, 'item': item_of(m.id),
             'mass_kg': kutle[m.id]['mass_kg']}
            for m in modeller.values() if item_of(m.id) is not None]
    parcalar = [
        {'id': m.id, 'name': m.name, 'mass_kg': kutle[m.id]['mass_kg']}
        for m in modeller.values()
        if m.cls != 'propellant' and not _LIQUID_SHELL_OR_MOUNT.match(m.id)
        and not (without_plate and m.id == 'L01')
        and not m.id.startswith('L09')
        and kutle[m.id]['mass_kg'] is not None]
    if not parcalar:
        return {'status': 'not_evaluated', 'basis': HEAD_END_BASIS,
                'reason': 'no head end part could be drawn'}
    out = {'status': 'drawn', 'basis': HEAD_END_BASIS, 'parts': parcalar,
           'mass_kg': float(sum(p['mass_kg'] for p in parcalar)),
           'missing': _undrawn_head_end(plan, modeller, kutle)}
    if motor_parcalari and all(p['mass_kg'] is not None
                               for p in motor_parcalari):
        out['engine_parts'] = motor_parcalari
    return out


def _undrawn_head_end(plan, modeller, kutle) -> List[Dict[str, Any]]:
    """Baş tarafta kütlesi bilinmeyen parçalar: ``[{'id', 'name', 'reason'}]``.

    Motorda hiç olmayan (``not_applicable``) ve yerini başka parçanın aldığı
    (``superseded``) kayıt eksik değildir. Contanın (L15-1 …) malzemesi
    seçilmez; onun kütlesi önemsizdir ve burada sayılmaz.
    """
    def bas(pid):
        return not (_LIQUID_SHELL_OR_MOUNT.match(pid) or pid.startswith('L09')
                    or re.match(r'L15-\d', pid))
    out = [{'id': n['id'], 'name': n.get('name'), 'reason': n.get('reason')}
           for n in plan.get('not_modelled') or ()
           if n.get('reason_code') not in ('not_applicable', 'superseded')
           and bas(n['id'])]
    out += [{'id': n['id'], 'name': n['id'], 'reason': n['reason']}
            for n in modeller.rejected if bas(n['id'])]
    out += [{'id': m.id, 'name': m.name, 'reason': 'no material density'}
            for m in modeller.values() if m.cls != 'propellant'
            and bas(m.id) and kutle[m.id]['mass_kg'] is None]
    return out


def open_strength(plan) -> List[Dict[str, Any]]:
    """Çizilen motorda kendi dayanım hedefini tutturmayan parçalar.

    Tek tanım: motorun uyarısı, Boğaz bölümü ve imalat maliyeti bunu okur.
    Hüküm parçanın kendi kaydındaki ``safety.ok``tur; boğaz takozunun hükmü
    planın denetimlerindedir (``checks``, halkalı takozda her halka ayrı parça).
    ``[{'part', 'role', 'safety_factor', 'target'}]``.
    """
    from hrma.export.nozzle_body import INSERT_IDS
    out = []
    for p in plan.get('parts') or ():
        g = p.get('safety') or {}
        if g.get('ok') is False:
            out.append({'part': p['id'], 'role': p.get('role'),
                        'safety_factor': g.get('safety_factor'),
                        'target': g.get('target_safety_factor')})
    for kimlik in INSERT_IDS.values():
        h = (plan.get('checks') or {}).get(kimlik) or {}
        if h.get('verdict') == 'FAIL':
            out += [{'part': p['id'], 'role': 'throat_insert',
                     'safety_factor': h.get('safety_factor'),
                     'target': h.get('required_safety_factor')}
                    for p in plan['parts'] if p.get('role') == 'throat_insert']
    return out


def strength_warnings(acik) -> List[Dict[str, Any]]:
    """``open_strength`` kayıtlarının uyarıları: rol başına bir uyarı."""
    out, gorulen = [], set()
    for q in acik or ():
        s, h = q.get('safety_factor'), q.get('target')
        if q['role'] in gorulen or not all(
                isinstance(v, (int, float)) for v in (s, h)):
            continue
        gorulen.add(q['role'])
        out.append({'code': 'warn.motor.drawn_part_strength',
                    'severity': 'warning', 'params': {
                        'part': q['role'], 'safety_factor': round(float(s), 2),
                        'target': round(float(h), 2)}})
    return out


def drawn_motor_mass(motor_data: Any, motor_type: str,
                     injector: Optional[Dict] = None) -> Dict[str, Any]:
    """Çizilen motorun kuru kütlesi [kg], kalem kalem ve parça parça.

    ``status``: ``'drawn'`` | ``'not_evaluated'`` (``reason`` ile; montaj
    kurulamadı ya da kasa/nozul tartılamadı). İtici sayılmaz.
    """
    from hrma.export.assembly_envelope import assembly_stations
    from hrma.export.assembly_full import draw_true_curves, size_full_motor
    from hrma.export.assembly_mass import mass_properties
    from hrma.export.assembly_model import build_models
    from hrma.export.nozzle_body import drawn_nozzle_body
    try:
        # Yaylar CAD'in çizdiği gerçek kenarla tartılır: kirişli kesit boğaz
        # halkasını yay oku kadar (en çok %0,042) hafif gösteriyordu.
        plan = draw_true_curves(size_full_motor(motor_data, motor_type,
                                                injector=injector))
        modeller = build_models(plan, drop_invalid=True)
        kutle = mass_properties(modeller, motor_type, motor_data)
    except (ValueError, KeyError, TypeError, ArithmeticError,
            AttributeError, IndexError, StopIteration) as e:
        return {'status': 'not_evaluated', 'basis': BASIS,
                'reason': f'the complete motor could not be assembled '
                          f'({type(e).__name__}: {str(e)[:240]})'}
    gruplar = dict.fromkeys(MASS_GROUPS, 0.0)
    parcalar, tartilmayan = [], []
    for m in modeller.values():
        if m.cls == 'propellant':
            continue
        k = kutle['parts'][m.id]
        mal = m.record.get('material')
        mal = mal.get('key') if isinstance(mal, dict) else None
        if k['mass_kg'] is None:
            tartilmayan.append({
                'id': m.id, 'name': m.name,
                'reason': 'no material density: ' + str(next(
                    (e['input'] for e in kutle['missing_inputs']
                     if e['part'] == m.id), 'not published'))})
            continue
        grup = part_group(m.id, motor_type)
        gruplar[grup] += k['mass_kg']
        parcalar.append({'id': m.id, 'name': m.name, 'item': grup,
                         'material': mal, 'quantity': m.count,
                         'mass_kg': k['mass_kg']})
    tartilmayan += [
        {'id': n['id'], 'name': n.get('name'), 'reason': n.get('reason')}
        for n in plan.get('not_modelled') or ()
        if n.get('reason_code') not in ('not_applicable', 'superseded')]
    tartilmayan += [{'id': n['id'], 'name': n['id'], 'reason': n['reason']}
                    for n in modeller.rejected]
    eksik = [g for g in _REQUIRED if not gruplar[g] > 0.0]
    if eksik:
        return {'status': 'not_evaluated', 'basis': BASIS,
                'reason': 'not weighed: ' + ', '.join(eksik) + ' ('
                + '; '.join(f"{n['id']}: {n['reason']}"
                            for n in tartilmayan)[:240] + ')'}
    # Birleşimi çizilemeyen motor (ör. nozul çıkışı tutucudan geçmiyor):
    # flanş ve cıvatalar 0 kg değildir, bilinmiyordur; toplam alt sınırdır.
    tutucu = _AFT_RETAINER[motor_type]
    birlesim_yok = None
    if not any(p['id'] == tutucu for p in parcalar):
        birlesim_yok = str(next((n['reason'] for n in tartilmayan
                                 if n['id'] == tutucu), None)
                           or 'the aft joint is not part of the drawn motor')
    # 3.1.0 (H9, T1): uçuşun okuduğu ölçüler (flanşlar dahil en geniş çap, kıç
    # ucu, ağırlık merkezleri) aynı montajdan (tek tanım: ``assembly_stations``):
    # ekrandaki "motor zarfı" uçan aracınkiyle aynı sayıdır, uçuş ve tarama
    # montajı ikinci kez kurmaz.
    olcu = assembly_stations(modeller, kutle, motor_type)
    olcu.pop('stations_basis')
    return {**olcu, 'status': 'drawn',
            'basis': BASIS_WITHOUT_JOINT if birlesim_yok else BASIS,
            'joint_missing_reason': birlesim_yok,
            'dry_mass_kg': float(sum(gruplar.values())),
            'items_kg': {k: float(v) for k, v in gruplar.items()},
            'center_of_gravity_mm': kutle['empty']['cg_mm'][0],
            'forward_closure': _forward_closure(plan, kutle),
            'aft_gas_radius_mm': _aft_gas_radius_mm(plan),
            # T27: nozul gövdesinin eti ve emniyeti (motor kendi yanıtına
            # ``nozzle_geometry.nozzle_construction.drawn`` diye yazar).
            'nozzle_body': drawn_nozzle_body(plan, motor_type),
            'open_strength': open_strength(plan),
            'parts': parcalar, 'not_weighed': tartilmayan}

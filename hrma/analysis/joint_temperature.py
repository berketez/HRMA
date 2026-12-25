"""Sıvı motorda cıvatalı birleşimin metal sıcaklığı: her flanş kendi yerinde.

V310/T3. Tek katmanlı cidarda (film, ışınım, dump, ablatif) flanşın dayanımı
motorun EN SICAK cidar noktasından okunuyordu: film motorunda 3486 K, eğri
sonunda kırpılmış 62 MPa. Ölçüldü (10 kN, 50 bar, CuCrZr): baş taraf ve
birleşimler 94,4 kg, motorun kendisi 19,9 kg.

KURAL (ASME BPVC VIII-1 UG-20(a)): hesap sıcaklığı, parçanın kendi ortalama
metal sıcaklığından küçük olamaz. Flanş halkasının "kalınlığı" eksenel yöndedir:
halka ``[0, t]`` boyunca ortalama, boru geçişi ve kaynak halkanın arkasındaki
(daha sıcak) istasyonda okunur. Madde metnine erişilemedi; kural ikincil
kaynaklardan biliniyor (kaynak doğrulanmadı).

Sıcaklık burada HESAPLANMAZ: sıvı çözücünün istasyon yürüyüşü yayımlar
(``structural_analysis.joint_metal_temperature``). Blok yoksa ya da çözülmediyse
eski dayanım sürer, nedeni birleşimin kaydına yazılır.

Boru geçişi ve kaynak da bu sınıra girer (3.1.0 Y1): halka soğuk kalsa bile
arkasındaki istasyon verinin bittiği sıcaklığı aşıyorsa birleşim nedeniyle
birlikte boyutlandırılmaz. Önce eğrinin son değeri kullanılıyordu.

Güvenli taraf: film veriminin sıcak ucu kullanılır (cidar hükmüyle aynı uç);
halkanın kapakla teması, eksenel iletim ve dış yüzeyden ışınım sayılmaz (üçü de
flanşı soğutur). Dayanım verisinin bittiği sıcaklığın ya da erimenin üstünde
flanş BOYUTLANDIRILMAZ: orada dayanım sayısı yoktur.

Cıvata (3.1.0 Y1): halkanın içinden geçtiği için halkanın ortalama sıcaklığında
sayılır (``bolt_temperature_k``); dayanımı ``bolted_joint`` o sıcaklığa indirir.
"""

import math
from typing import Dict, Optional

#: Çözücünün yayımladığı blok (``liquid_rocket_engine``).
FIELD = 'structural_analysis.joint_metal_temperature'
#: Flanş kalınlığı ⟷ istasyon sıcaklığı turu üst sınırı.
MAX_PASSES = 25
RULE = ('mean metal temperature of the part itself (ASME BPVC VIII-1 '
        'UG-20(a); clause text not verified): the flange ring at the mean '
        'over its own axial length, the tube junction and the weld at the '
        'station behind the ring')


def _block(motor_data) -> Optional[Dict]:
    blok = motor_data
    for ad in FIELD.split('.'):
        blok = blok.get(ad) if isinstance(blok, dict) else None
    return blok if isinstance(blok, dict) else None


def station(motor_data, end: str) -> Optional[Dict]:
    """``end`` (``'fwd'`` | ``'aft'``) birleşiminin sıcaklık kaydı.

    ``None``: bu motorda istasyon kuralı yoktur (rejeneratif, hibrit, katı)."""
    blok = _block(motor_data)
    if blok is None:
        return None
    return blok.get({'fwd': 'head_end', 'aft': 'nozzle_end'}[end])


def closure_temperature_k(motor_data) -> Optional[float]:
    """Enjektör plakasının arkasındaki düz kapağın sıcaklığı [K] | ``None``."""
    k = (_block(motor_data) or {}).get('head_closure') or {}
    t = k.get('temperature_k')
    return float(t) if k.get('status') == 'solved' and t else None


def ring_and_junction_k(kayit: Dict, reach_mm: float):
    """``[0, reach]`` boyunca ortalama ve ``reach``teki sıcaklık [K].

    Profil parça parça doğrusaldır; son istasyonun ötesinde son değer."""
    x = [float(v) for v in kayit['x_mm']]
    t = [float(v) for v in kayit['temperature_k']]
    if len(x) == 1 or reach_mm <= x[0]:
        return t[0], t[0]
    alan, onceki = 0.0, (x[0], t[0])
    son = min(reach_mm, x[-1])
    for xi, ti in zip(x[1:], t[1:]):
        if xi >= son:
            oran = (son - onceki[0]) / (xi - onceki[0])
            ti = onceki[1] + oran * (ti - onceki[1])
            xi = son
        alan += 0.5 * (ti + onceki[1]) * (xi - onceki[0])
        onceki = (xi, ti)
        if xi >= son:
            break
    alan += onceki[1] * (reach_mm - son)
    return alan / (reach_mm - x[0]), onceki[1]


def yield_mpa(props: Dict, temperature_k: float) -> float:
    """O sıcaklıktaki akma [MPa] (deponun tek dayanım eğrisi)."""
    from hrma.analysis.part_manifold import strength
    return strength(props, temperature_k)[0] / 1e6


def beyond_data(props: Dict, temperature_k: float) -> Optional[Dict]:
    """Sıcaklık dayanım verisinin ya da erimenin üstündeyse sınır kaydı."""
    from hrma.data.materials_db import temperature_limits
    egri = props.get('derating_curve') or {}
    veri = max(egri) + 273.15 if egri else None
    erime = temperature_limits(props).get('melting_K')
    if erime is not None and temperature_k >= erime:
        return {'kind': 'melting', 'limit_k': float(erime)}
    if veri is not None and temperature_k > veri:
        return {'kind': 'strength_data_end', 'limit_k': float(veri)}
    return None


def refusal(kayit: Dict, limit: Dict, material: str, t_k: float,
            where: str = 'the metal at this joint') -> str:
    """Boyutlandırılmayan flanşın nedeni (tek cümle)."""
    ne = {'melting': f"{material} melts at {limit['limit_k']:.0f} K",
          'strength_data_end': 'the strength data of '
          f"{material} ends at {limit['limit_k']:.0f} K"}[limit['kind']]
    return (f'{where} is at {t_k:.0f} K and {ne}, so no '
            'flange or bolt is sized (a size here would rest on a strength '
            'the metal does not have). Lower the wall temperature or change '
            'the material. ' + str(kayit.get('source') or ''))


def at_station(basis: Dict, kayit: Optional[Dict], reach_mm: float) -> Dict:
    """Tabanın dayanımı flanşın kendi sıcaklığında (yeni sözlük).

    ``reach_mm``: halkanın kalınlığı + kaynağı. Kayıt yoksa taban AYNEN
    döner. Kayıt çözülmemişse eski dayanım kalır, nedeni yazılır."""
    if kayit is None:
        return basis
    if kayit.get('status') != 'solved':
        return dict(basis, metal_temperature={
            'status': 'not_evaluated', 'reason': kayit.get('reason'),
            'strength_field': basis['fields'].get('case_yield'),
            'yield_mpa': basis['case_yield']})
    halka, gecis = ring_and_junction_k(kayit, reach_mm)
    props, sf = basis['case_props'], basis['sf']
    sy, sy_g = yield_mpa(props, halka), yield_mpa(props, gecis)
    sinir, sinir_g = beyond_data(props, halka), beyond_data(props, gecis)
    yeni = dict(
        basis, case_yield=sy, case_allowable=sy / sf, hub_yield=sy_g,
        fields=dict(basis['fields'], case_yield=FIELD),
        metal_temperature={
            'status': 'beyond_strength_data' if sinir is not None else
            'junction_beyond_strength_data' if sinir_g is not None
            else 'solved',
            'ring_mean_k': halka, 'junction_k': gecis, 'reach_mm': reach_mm,
            'yield_mpa': sy, 'junction_yield_mpa': sy_g, 'rule': RULE,
            'source': kayit.get('source'),
            'junction_beyond_data': sinir_g})
    ad = props.get('name') or (basis['case_material'] or {}).get('key')
    if sinir is not None:
        yeni['not_sized'] = refusal(kayit, sinir, ad, halka)
        yeni['metal_temperature'].update(limit=sinir)
    elif sinir_g is not None:
        # Kaynak ve boru geçişi veri bittikten sonra da eğrinin son değeriyle
        # (CuCrZr'da 62 MPa) hesaplanıyordu; orada dayanım sayısı yoktur.
        yeni['not_sized'] = refusal(
            kayit, sinir_g, ad, gecis, 'the metal at the weld behind this '
            f'flange (the flange itself averages {halka:.0f} K)')
        yeni['metal_temperature'].update(limit=sinir_g)
    else:
        # Cıvata halkanın içindedir; güvenli taraf: halkanın sıcaklığı.
        yeni['bolt_temperature_k'] = halka
    kabuk = basis.get('mate_shell')
    if kabuk is not None and kabuk.get('follows_case'):
        yeni['mate_shell'] = dict(kabuk, **{'yield': sy, 'hub_yield': sy_g})
    return yeni


def design_at_station(basis: Dict, kayit: Optional[Dict], design) -> tuple:
    """``design(taban)`` flanşın kendi sıcaklığında: ``(tasarım, taban)``.

    Kalınlık sıcaklığı, sıcaklık kalınlığı belirler. Uzanım yalnız BÜYÜR
    (film boyunca cidar ısınır), bu yüzden kabul edilen flanş her zaman
    kendinden uzun bir bölümün sıcaklığıyla hesaplanmıştır."""
    if kayit is None or kayit.get('status') != 'solved':
        b = at_station(basis, kayit, 0.0)
        return design(b), b
    uzanim, d, b = 0.0, None, basis
    for _ in range(MAX_PASSES):
        b = at_station(basis, kayit, uzanim)
        if b.get('not_sized'):
            return {'feasible': False, 'reason': b['not_sized'],
                    'tried': [], 'beyond_strength_data': True}, b
        d = design(b)
        if not d['feasible']:
            return d, b
        gerek = d['flange']['thickness_mm'] + d['weld_leg_mm']
        if d['mate'] == 'nozzle_flange':
            gerek = max(gerek, d['other']['thickness_mm']
                        + d['other']['weld_leg_mm'])
        if gerek <= uzanim + 1e-9:
            return d, b
        uzanim = gerek
    return {'feasible': False, 'tried': d['tried'], 'reason':
            'the flange thickness and the metal temperature at its station '
            f'did not settle in {MAX_PASSES} passes'}, b


def closure_yield_mpa(motor_data, props: Dict) -> Optional[float]:
    """Düz kapağın akması [MPa]; sıcaklık yayımlanmıyorsa ``None``."""
    t = closure_temperature_k(motor_data)
    if t is None or not math.isfinite(t):
        return None
    return yield_mpa(props, t)

"""Katı motorun segmanlı arka birleşimi: nozul, tutucu halka ve DIN 472
segmanla kasanın içinden tutulur (3.1.0, G4).

Neden
-----
Cıvatalı arka birleşim küçük motorda motorun en ağır kalemidir (38 mm
sınıfında 5,54 kg'ın 3,79'u): flanş, tutucu plaka ve cıvatalar kasa çapının
DIŞINDADIR. Segmanlı birleşimde her şey kasa uç halkasının içindedir. NASA
SP-8115 (1975) s. 73-74 ve 102-103, SP-8025 (1970) s. 24: segmanlı bağlantı
yaklaşık 10 inç (254 mm) arayüz çapına kadar kullanılır.

Yük yolu
--------
Gaz nozulu arkaya iter: ``F = p (pi/4) d1^2`` (d1: uç halkasının deliği;
yüz contası daha içeride olduğu için güvenli yan). Nozulun dış konisi tutucu
halkaya, halka segmana, segman yuvanın arka yüzüne, yuva dudağı uç halkasına,
uç halkası köşe kaynağıyla kasaya yaslanır.

Ölçütler (hepsi hedef emniyeti, SF, ayrı ayrı sağlar)
-----------------------------------------------------
1. Yuva ezilmesi ve segman: DIN 472 tablosu (``part_retention`` ile aynı).
2. Dudak: kesme ``tau = F/(pi d2 n)`` ve kısa konsol eğilmesi
   ``sigma = 6 F a/(pi d2 n^2)``, ``a = (d2 - d1)/4`` (yük yuva derinliğinin
   ortasında); birlikte von Mises.
3. Yuva arkasındaki et: ``sigma = f/t + 6 f e/t^2`` (ön kapakla aynı).
4. Tutucu halka: kesiti KAMADIR (iç yüzü nozul konisini izler), plaka
   sayılamaz. Burulan halka: ``sigma = M r_c z/I`` (NASA SP-125 Denk.
   9-11 … 9-18'in halka modeli), ``M``: birim çevre momenti, yük kolu nozul
   yatağının alan ağırlıklı yarıçapından d1/2'ye (en büyük kol). Koninin
   dışa itmesi çevresel çekme olarak eklenir; onu tutucu ile çevresindeki uç
   halkası birlikte taşır. Sürtünme sayılmaz.
5. Uç halkası: segman yükü kasa borusunun DIŞINDADIR, halka cıvatalı flanş
   gibi burulur. Çevresel gerilme, omuzdaki plak eğilmesi ve kasa borusuna
   geçen yerel eğilme (``part_flange_joint.case_wall_junction_stress``;
   sınırlar 1,5 S ve 3 S_m) ayrı ayrı sınanır.
6. Tutucunun kesmesi ve uç halkasının kaynağı.

Segmanın kulakları nozulun dış yüzüne değmemelidir: segmanın bulunduğu
yerden çıkışa kadar nozul yarıçapı ``d1/2 - LUG_TO_BEAM b``nin altında kalır.

Kullanıcıya görünen metinler İngilizce'dir.
"""

import math
from typing import Dict, List, Optional, Sequence, Tuple

from hrma.analysis import part_retention as pr
from hrma.data import fastener_tables as ft

__all__ = ['AFT_JOINT_TYPES', 'REPORT_KEY', 'design_retained_nozzle', 'ring_section',
           'choose_aft_joint', 'emit', 'check_block']

#: Kullanıcının seçebileceği arka birleşim tipleri.
AFT_JOINT_TYPES = ('retaining_ring', 'bolted')
#: Çağıranın verdiği boş liste: ``motor_data[REPORT_KEY]``. Boyutlandırma
#: seçimi ve emniyet bloğunu buraya ekler; kütle ve yayın aynı koşudan okur.
REPORT_KEY = '_aft_joint_report'
#: Kulağın radyal boyu / segmanın kiriş genişliği b. DIN 472 (10/2011)
#: tablosunda ``a_max/b`` d1 = 40 … 250 mm satırlarında 1,01 … 1,49'dur
#: (fasten.it "DIN 472" sayfasından okundu, 24 Ara 2026).
LUG_TO_BEAM = 1.5
#: Boyutlandırılan DIN 472 boyu sayısı (nozul çıkışını geçiren en küçükten
#: başlayarak; kütle çapla artar).
RING_SIZES_TRIED = 3
#: Tutucu kalınlığında en hafiften sonra denenen adım (kütle tek tepelidir).
STEPS_PAST_BEST = 12

RULES: Dict[str, Dict] = {
    'AFT_RING_LUG_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_aft_ring.LUG_TO_BEAM',
        'text': ('assumed layout: aft of the retainer the nozzle outer '
                 'surface stays inside half the ring bore minus 1.5 x the '
                 'ring width b, so the ring lugs clear the nozzle (DIN 472 '
                 'table: lug height is at most 1.49 b for 40 to 250 mm '
                 'bores)'),
        'parts': ('S03', 'S04-aft'), 'replaced_by': None},
    'AFT_SHOULDER_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_retention.CLOSURE_SHOULDER_MIN_MM',
        'text': ('assumed layout: the end-ring bore is at least 2 x 1 mm '
                 'larger than the nozzle entry rim, so the retainer also '
                 'stops on the end-ring shoulder; the bore is the next DIN '
                 '472 size that makes the joint light'),
        'parts': ('S01-aft', 'S03'), 'replaced_by': None},
}
SOURCES: Dict[str, Dict] = {
    'method:wedge_ring': {
        'kind': 'solver',
        'text': 'retainer as a twisted ring of its real wedge section: '
                'sigma = M r_c z/I plus the hoop tension from the outward '
                'push of the nozzle cone, shared with the end ring around '
                'it; no friction credit',
        'citation': 'ring model of NASA SP-125 (Huzel & Huang 1967) eq. 9-11 '
                    'to 9-18; ring equilibrium',
        'page': '363-365', 'confidence': 'page_image'},
    'method:groove_lip': {
        'kind': 'solver',
        'text': 'groove lip: shear F/(pi d2 n) and short-cantilever bending '
                '6 F a/(pi d2 n^2), a = (d2 - d1)/4, combined (von Mises)',
        'citation': 'elementary beam and ring equilibrium',
        'page': None, 'confidence': 'elementary'},
}


def ring_section(profile: Sequence[Tuple[float, float]]) -> Dict:
    """Kapalı (x, r) kesitinin alanı, ağırlık merkezi, ``I_xx = ∫(x-x_c)² dA``
    ve en uzak x uzaklığı (dönme eksenel yüzleri çevresel gerer)."""
    a = sx = sr = sxx = 0.0
    pts = list(profile)
    for (x0, r0), (x1, r1) in zip(pts, pts[1:] + pts[:1]):
        c = x0 * r1 - x1 * r0
        a += c / 2.0
        sx += (x0 + x1) * c / 6.0
        sr += (r0 + r1) * c / 6.0
        sxx += (x0 * x0 + x0 * x1 + x1 * x1) * c / 12.0
    if a < 0.0:
        a, sx, sr, sxx = -a, -sx, -sr, -sxx
    xc, rc = sx / a, sr / a
    return {'area': a, 'x_c': xc, 'r_c': rc, 'inertia': sxx - a * xc * xc,
            'z_max': max(abs(x - xc) for x, _r in pts)}


def _retainer(basis: Dict, d1: float, thickness: float) -> Optional[Dict]:
    """Tutucunun profili ve yatağı; nozul geçmiyorsa ``None``."""
    from hrma.analysis.part_flange_joint import (NOZZLE_SEAT_MIN_WIDTH_MM,
                                                 nozzle_seat)
    seat = nozzle_seat(basis['nozzle_chain'], basis['x_aft'], thickness)
    if seat['r_rim'] - seat['r_in'] < NOZZLE_SEAT_MIN_WIDTH_MM:
        return None
    x0 = basis['x_aft']
    ic = [(x - x0, r) for x, r in seat['profile']]
    # Koniye değen boy: profil nozul konturunu izlediği yere kadar.
    temas = max((x for (x, r) in ic if r > seat['r_in'] + 1e-9),
                default=0.0)
    temas = next((x for x, r in ic if x > temas + 1e-12), thickness)
    return dict(seat, inner=ic, contact_length=temas,
                profile_local=ic + [(thickness, d1 / 2.0), (0.0, d1 / 2.0)])


def _retainer_stress(force: float, d1: float, thickness: float, seat: Dict,
                     outer_r: float) -> Dict:
    """Tutucuda çevresel gerilme: burulma + koninin dışa itmesi [MPa]."""
    kesit = ring_section(seat['profile_local'])
    r1 = d1 / 2.0
    # Yük ekseni: yatak basıncı düzgün, izdüşüm alanı A.
    p_yatak = force / seat['projected_area']
    q = p_yatak * seat['contact_length']               # birim çevre, dışa
    r_yatak = 0.5 * (seat['r_rim'] + seat['r_in'])
    alan = kesit['area'] + max(outer_r - r1, 0.0) * thickness
    cekme = q * r_yatak / alan
    moment = force / (2.0 * math.pi * kesit['r_c']) * (r1 - seat['load_r'])
    # Dışa itme ağırlık merkezinin arkasındaysa momenti büyütür.
    kol = seat['contact_length'] / 2.0 - kesit['x_c']
    moment += max(q * kol * r_yatak / kesit['r_c'], 0.0)
    egilme = moment * kesit['r_c'] * kesit['z_max'] / kesit['inertia']
    return {'hoop_mpa': cekme, 'twist_mpa': egilme,
            'total_mpa': cekme + egilme, 'seat_pressure_mpa': p_yatak,
            'outward_n_per_mm': q, 'seat_radius_mm': r_yatak,
            'end_ring_share': 1.0 - kesit['area'] / alan, 'section': kesit}


def _revolved(profile) -> float:
    """Kapalı (x, r) profilinin dönel hacmi [mm³]."""
    k = ring_section(profile)
    return 2.0 * math.pi * k['r_c'] * k['area']


def _end_ring_profile(basis: Dict, d: Dict) -> List[List[float]]:
    """Uç halkasının kapalı profili (x arkaya artar).

    Tam çap yalnız tutucu ile yuvanın olduğu yerdedir; omuzdan öne doğru dış
    yüz 25 derece göbek konisiyle (SP-125 s. 363) kaynak ayağına iner."""
    x0, r_t, r1 = basis['x_aft'], basis['r_tube'], d['ring']['d1'] / 2.0
    toe, dis = r_t + d['weld_leg_mm'], d['end_ring_outer_r_mm']
    egim = (dis - toe) / math.tan(math.radians(pr.HUB_TAPER_DEG))
    x_tip = x0 + d['retainer_thickness_mm'] + d['ring']['s'] + d['lip_mm']
    return [[x0 - egim, r_t], [x0, r_t], [x0, r1], [x_tip, r1],
            [x_tip, dis], [x0, dis], [x0 - egim, toe]]


def _end_ring_stress(basis: Dict, d: Dict) -> Dict:
    """Uç halkası burulan halkadır: segman yükü ``(d1 + d2)/4``te, kaynak
    ``r_tube``de. Çevresel gerilme ve kasa borusuna geçen yerel eğilme
    (cıvatalı flanşla aynı bağıntılar ve sınırlar)."""
    from hrma.analysis.part_flange_joint import (case_wall_junction_stress,
                                                 junction_limits)
    k = ring_section([(x - basis['x_aft'], r)
                      for x, r in _end_ring_profile(basis, d)])
    ring, r_t = d['ring'], basis['r_tube']
    kol = (ring['d1'] + ring['d2']) / 4.0 - r_t
    m_t = d['force_n'] / (2.0 * math.pi * k['r_c']) * kol
    # Koninin dışa itmesi halkanın önünde etkiyorsa momenti büyütür.
    q = d['retainer']['outward_n_per_mm'] * d['retainer']['end_ring_share']
    m_t += max(q * (k['x_c'] - d['seat']['contact_length'] / 2.0)
               * d['retainer']['seat_radius_mm'] / k['r_c'], 0.0)
    props, sy, S = basis['case_props'], basis['case_yield'], \
        basis['case_allowable']
    j = case_wall_junction_stress(
        basis['p_mpa'], r_t - basis['load_wall'], basis['load_wall'],
        float(props['elastic_modulus']) / 1e6,
        float(props.get('poisson_ratio') or 0.3), m_t, k['r_c'],
        k['inertia'])
    hub, toplam = junction_limits(props, sy, S)
    # Omuz plağı: göbek konisinin d1/2'deki eksenel eti kısa konsoldur.
    et = (d['end_ring_outer_r_mm'] - ring['d1'] / 2.0) \
        / math.tan(math.radians(pr.HUB_TAPER_DEG))
    f = d['force_n'] / (math.pi * ring['d1'])
    omuz = math.sqrt((6.0 * f * kol / et ** 2) ** 2 + 3.0 * (f / et) ** 2)
    return {'twist_mpa': m_t * k['r_c'] * k['z_max'] / k['inertia'],
            'total_mpa': m_t * k['r_c'] * k['z_max'] / k['inertia']
            + d['retainer']['hoop_mpa'],
            'web_mpa': omuz, 'web_mm': et, 'junction': j,
            'hub_limit_mpa': hub, 'total_limit_mpa': toplam,
            'section': k, 'moment_n_mm_per_mm': m_t}


def _mass(basis: Dict, d: Dict) -> Dict:
    """Çizilen katıların kütlesi [kg] (``assembly_mass`` ile aynı hacimler)."""
    rho = float(basis['case_props']['density']) * 1e-9
    r = d['ring']
    r1, r2 = r['d1'] / 2.0, r['d2'] / 2.0
    yuva = math.pi * (r2 ** 2 - r1 ** 2) * r['m']
    leg, r_t = d['weld_leg_mm'], basis['r_tube']
    celik = pr._material_data(pr.FASTENER_STEEL['key'])
    out = {
        'end_ring': (_revolved(_end_ring_profile(basis, d)) - yuva) * rho,
        'weld': math.pi * leg ** 2 * (r_t + leg / 3.0) * rho,
        'retainer': _revolved(d['seat']['profile_local']) * rho,
        'retaining_ring': math.pi * (r2 ** 2 - (r2 - r['b']) ** 2) * r['s']
        * float(celik['density']) * 1e-9}
    return dict(out, total=sum(out.values()))


def _size(basis: Dict, ring: Dict, thickness: float) -> Dict:
    """Verilen segman ve tutucu kalınlığında birleşim (saf sayı)."""
    p, sf = basis['p_mpa'], basis['sf']
    sy, S = basis['case_yield'], basis['case_allowable']
    r_tube, d1, d2 = basis['r_tube'], ring['d1'], ring['d2']
    seat = _retainer(basis, d1, thickness)
    if seat is None:
        return {'feasible': False, 'reason_code': 'nozzle_shape',
                'reason': 'the nozzle entry shoulder is too narrow to seat '
                'on the retainer'}
    force = p * math.pi / 4.0 * d1 ** 2
    # Dudak: tablo en küçüğü; kesme + eğilme (von Mises) yetene kadar.
    a = (d2 - d1) / 4.0

    def lip_stress(n):
        tau = force / (math.pi * d2 * n)
        sigma = 6.0 * force * a / (math.pi * d2 * n * n)
        return math.sqrt(sigma * sigma + 3.0 * tau * tau)
    lip = pr.ceil_step(ring['n'])
    while lip_stress(lip) > S and lip < d1:
        lip += pr.THICKNESS_STEP_MM
    weld = pr.ceil_step(max(pr.MIN_FILLET_LEG_MM, pr.fillet_leg_mm(
        force, 2.0 * r_tube, S)))
    dis = pr.ceil_step(max(d2 / 2.0 + pr.THICKNESS_STEP_MM, r_tube + weld))

    def wall_stress(r_o):
        t = r_o - d2 / 2.0
        f = force / (math.pi * (d2 + t))
        return f / t + 6.0 * f * (a + t / 2.0) / t ** 2
    sinir = d1 / 2.0 + pr.SNAP_RING_MAX_DIAMETER_MM / 4.0
    d: Dict = {'ring': ring, 'force_n': force, 'seat': seat, 'lip_mm': lip,
               'retainer_thickness_mm': thickness, 'weld_leg_mm': weld}
    # Dış yarıçap; yuva dibi, çevresel çekme, burulma ve boruya geçen
    # eğilme yetene kadar büyür.
    while True:
        tutucu = _retainer_stress(force, d1, thickness, seat, dis)
        d.update(end_ring_outer_r_mm=dis, retainer=tutucu)
        halka = _end_ring_stress(basis, d)
        if tutucu['twist_mpa'] > S or dis >= sinir:
            break                        # uç halkası burulmayı azaltmaz
        if max(wall_stress(dis), tutucu['total_mpa'], halka['total_mpa'],
               halka['web_mpa']) <= S and \
                halka['junction']['hub_mpa'] <= halka['hub_limit_mpa'] and \
                halka['junction']['total_mpa'] <= halka['total_limit_mpa']:
            break
        dis += pr.THICKNESS_STEP_MM
    kesme = force / (2.0 * math.pi * seat['r_rim'] * thickness)
    j = halka['junction']
    d.update(
        feasible=True, reason=None, wall_mm=dis - d2 / 2.0, end_ring=halka,
        axial_play_mm=ring['m'] - ring['s'],
        overlap_mm=(dis - r_tube - weld)
        / math.tan(math.radians(pr.HUB_TAPER_DEG)),
        safety_factors={
            'groove_bearing': ring['F_N_kN'] * 1e3 * sy
            / ft.DIN472_GROOVE_REFERENCE_YIELD_MPA / force,
            'retaining_ring': ring['F_R_kN'] * 1e3 / force,
            'lip_shear': pr.SHEAR_YIELD_RATIO * sy * math.pi * d2 * lip
            / force,
            'lip_bending_and_shear': sy / lip_stress(lip),
            'wall_behind_groove': sy / wall_stress(dis),
            'retainer_bending': sy / tutucu['total_mpa'],
            'retainer_shear': pr.SHEAR_YIELD_RATIO * sy / kesme,
            'end_ring_twist': sy / halka['total_mpa'],
            'end_ring_shoulder': sy / halka['web_mpa'],
            'case_wall_hub_on_limit': halka['hub_limit_mpa'] / j['hub_mpa'],
            'case_wall_total_on_limit':
                halka['total_limit_mpa'] / j['total_mpa'],
            'weld_throat': pr.weld_capacity_n(weld, 2.0 * r_tube, sy)
            / force})
    zayif = {k: v for k, v in d['safety_factors'].items()
             if v < (1.0 if k.endswith('_on_limit') else sf)
             * (1.0 - 1e-9)}
    if zayif:
        d.update(feasible=False, reason_code='limit_not_met',
                 reason=f'safety factor below the target '
                 f'{sf:g}: ' + ', '.join(
                     f'{k} = {v:.2f}' for k, v in sorted(zayif.items())))
        return d
    return dict(d, mass_kg=_mass(basis, d))


def design_retained_nozzle(basis: Dict) -> Dict:
    """Segmanlı arka birleşim: ölçütleri sağlayan en hafif boy ve kalınlık.

    Döner ``{'feasible', 'reason', 'tried', ...}``; ``feasible`` değilse
    ``reason`` tutmayan ölçütün adıdır.
    """
    out: Dict = {'feasible': False, 'reason': None, 'tried': [],
                 'interface_diameter_limit_mm':
                     pr.SNAP_RING_MAX_DIAMETER_MM}
    zincir = basis.get('nozzle_chain')
    if not zincir:
        return dict(out, reason_code='nozzle_shape',
                    reason='the nozzle outer contour is not placed')
    x0 = basis['x_aft']
    yuz = [(x, r) for x, r in zincir if x >= x0 - 1e-9]
    if not yuz:
        return dict(out, reason_code='nozzle_shape', reason='the nozzle does '
                    'not reach the case aft face')
    r_rim = max(yuz[0][1], basis['r_tube'])
    if any(r > r_rim + 1e-6 for _x, r in yuz):
        return dict(out, reason_code='exit_does_not_pass', reason='the '
                    'nozzle is wider aft of its entry rim than at the rim, '
                    'so a one-piece retainer cannot be fitted over it')
    en_az = 2.0 * (r_rim + pr.CLOSURE_SHOULDER_MIN_MM)
    if en_az > pr.SNAP_RING_MAX_DIAMETER_MM:
        return dict(out, reason_code='interface_too_large',
                    reason='interface diameter above the 10 in (254 mm) '
                    'limit for snap-ring joints (NASA SP-8115 p. 74, SP-8025 '
                    'p. 24)')
    boylar = [ft.DIN472[k] for k in sorted(ft.DIN472)
              if en_az <= k <= pr.SNAP_RING_MAX_DIAMETER_MM]
    if not boylar or boylar[0]['d1'] > 1.25 * en_az:
        return dict(out, reason_code='no_ring_size',
                    reason='no DIN 472 size covers this bore')
    adim, best, son, denenen = pr.THICKNESS_STEP_MM, None, None, 0
    for satir in boylar:
        if denenen >= RING_SIZES_TRIED:
            break
        ring = dict(satir)
        acik = ring['d1'] / 2.0 - LUG_TO_BEAM * ring['b']
        # Nozul yüzünün son kez açıklığın dışına çıktığı yer.
        dis_x = [x for x, r in yuz if r > acik]
        if dis_x and dis_x[-1] >= yuz[-1][0] - 1e-9:
            son = {'reason_code': 'exit_does_not_pass',
                   'reason': f"the nozzle exit (outer radius "
                   f"{yuz[-1][1]:.1f} mm) does not pass the lugs of a "
                   f"{ring['d1']:g} mm retaining ring ({acik:.1f} mm)"}
            out['tried'].append({'d1_mm': ring['d1'],
                                 'rejected': son['reason']})
            continue
        denenen += 1
        t0 = 2.0 * adim
        for (xa, ra), (xb, rb) in zip(yuz, yuz[1:]):
            if ra > acik >= rb:
                t0 = max(t0, xa + (xb - xa) * (ra - acik) / (ra - rb) - x0)
        t, boyda = pr.ceil_step(t0), None
        gecen = 0
        while t <= 3.0 * basis['r_bore']:
            d = _size(basis, ring, t)
            if d['feasible']:
                if boyda is None or d['mass_kg']['total'] < \
                        boyda['mass_kg']['total']:
                    boyda, gecen = d, 0
                else:
                    gecen += 1
                    if gecen >= STEPS_PAST_BEST:
                        break
            else:
                son = d
            t += adim
        if boyda is None:
            out['tried'].append({'d1_mm': ring['d1'], 'rejected':
                                 (son or {}).get('reason')})
            continue
        out['tried'].append({
            'd1_mm': ring['d1'], 'mass_kg': boyda['mass_kg']['total'],
            'retainer_thickness_mm': boyda['retainer_thickness_mm'],
            'outer_diameter_mm': 2.0 * boyda['end_ring_outer_r_mm']})
        if best is None or boyda['mass_kg']['total'] < \
                best['mass_kg']['total']:
            best = boyda
    if best is None:
        return dict(out, reason_code=(son or {}).get('reason_code')
                    or 'limit_not_met', reason=(son or {}).get('reason')
                    or 'no retaining ring satisfies every limit')
    return dict(out, **best)


def requested_type(motor_data, context=None) -> Tuple[Optional[str],
                                                      Optional[str]]:
    """``(istenen tip, tanınmayan değer)``: çağıranın bağlamı, sonra motor
    yanıtı (``structural_analysis.aft_closure_joint.requested_type``)."""
    istek = (context or {}).get('aft_closure_joint')
    if istek is None:
        istek = pr.lookup_raw(
            motor_data,
            'structural_analysis.aft_closure_joint.requested_type')
    if istek in (None, '', 'auto'):
        return None, None
    if istek in AFT_JOINT_TYPES:
        return istek, None
    return None, str(istek)[:40]


def choose_aft_joint(basis: Dict, bolted: Optional[Dict],
                     bolted_mass_kg: Optional[float],
                     want: Optional[str] = None) -> Dict:
    """Arka birleşim: ``want`` yoksa ölçütleri tutan en hafif tip.

    ``bolted``: ``part_flange_joint.design_joint`` sonucu (uygun değilse ya
    da kurulamadıysa ``None``). İstenen tip tutmuyorsa öteki çizilir ama
    ``request_rejected`` nedeni taşır."""
    civata = bool(bolted and bolted.get('feasible'))
    if want == 'bolted' and civata:
        return {'type': 'bolted', 'reason': 'requested by the user',
                'reason_code': 'requested', 'design': None, 'request_rejected': None,
                'bolted_mass_kg': bolted_mass_kg}
    d = design_retained_nozzle(basis)
    ortak = {'design': d, 'bolted_mass_kg': bolted_mass_kg,
             'request_rejected': None}
    if not d['feasible']:
        return dict(ortak, type='bolted', reason=d['reason'],
                    reason_code=d['reason_code'],
                    request_rejected=d['reason']
                    if want == 'retaining_ring' else None)
    kg = d['mass_kg']['total']
    if not civata:
        neden = str((bolted or {}).get('reason')
                    or 'no bolted joint fits this motor')
        return dict(ortak, type='retaining_ring', reason='the bolted joint '
                    'does not fit: ' + neden,
                    reason_code='bolted_does_not_fit',
                    request_rejected=neden if want == 'bolted' else None)
    if want == 'retaining_ring':
        return dict(ortak, type='retaining_ring', reason_code='requested',
                    reason='requested by the user')
    if bolted_mass_kg is not None and kg >= bolted_mass_kg:
        return dict(ortak, type='bolted', reason_code='lighter',
                    reason='lighter than the retaining-ring joint')
    return dict(ortak, type='retaining_ring', reason_code='lighter',
                reason='every limit is met and it is lighter than the '
                'bolted joint')


# ---------------------------------------------------------------------------
# Parça kayıtları
# ---------------------------------------------------------------------------
def emit(led: 'pr.Ledger', basis: Dict, d: Dict) -> None:
    """S01-aft (uç halkası), yuvası, kaynağı; S03 tutucu; S04-aft segman."""
    fn = 'hrma.analysis.part_aft_ring.design_retained_nozzle'
    ring, x0 = d['ring'], basis['x_aft']
    r1, r2, t = ring['d1'] / 2.0, ring['d2'] / 2.0, \
        d['retainer_thickness_mm']
    x_ring = x0 + t                            # segmanın ön yüzü
    x_wall = x_ring + ring['s']                # yuvanın yük taşıyan yüzü
    x_groove = x_wall - ring['m']
    prof = _end_ring_profile(basis, d)
    xs = [q[0] for q in prof]
    led.revolve(
        'S01-aft', 'case_aft_end_ring', '10_case', 'case',
        'pressure_boundary', basis['case_material'], prof,
        {'wall_thickness_mm': led.calc(
            d['wall_mm'], 'ring_wall', fn, 'wall behind the groove from '
            f'axial load {d["force_n"]:.0f} N with eccentric bending, and '
            'the share of the retainer hoop tension'),
         'lip_mm': led.calc(
             d['lip_mm'], 'groove_lip', fn, 'groove lip: larger of the DIN '
             '472 edge margin and the shear plus bending requirement'),
         'bore_diameter_mm': led.standard(ring['d1'], 'DIN472', fn),
         'outer_diameter_mm': led.calc(
             2.0 * d['end_ring_outer_r_mm'], 'ring_wall', fn,
             'groove diameter + 2 x wall'),
         'overlap_mm': led.rule(d['overlap_mm'], 'HUB_TAPER_RULE'),
         'taper_deg': led.rule(pr.HUB_TAPER_DEG, 'HUB_TAPER_RULE')},
        declared=['machined end ring welded over the case tube; it carries '
                  'the retaining-ring groove, the tube itself is not '
                  'grooved',
                  'its shoulder at the tube end face stops the nozzle '
                  'forward; the nozzle face seal closes on it'],
        tags={0: ('MATING_S01',), 1: ('GASKET_SEAT',)},
        extra={'joins': 'S01', 'joint_method': 'fillet_weld',
               'joint': 'aft_closure', 'keep_out_mm': {
                   'x_mm': [min(xs), max(xs)],
                   'r_mm': [basis['r_tube'], d['end_ring_outer_r_mm']]}})
    led._shape(
        'S01-aft-groove', 'case_aft_ring_groove', 'case',
        'pressure_boundary', basis['case_material'],
        {'kind': 'groove', 'parent': 'S01-aft', 'type': 'radial',
         'd_inner_mm': ring['d1'], 'd_outer_mm': ring['d2'],
         'width_mm': ring['m'], 'depth_mm': r2 - r1,
         'x_mm': 0.5 * (x_wall + x_groove), 'edge_tags': []},
        ([x_groove, x_wall], [r1, r2]),
        {'groove_diameter_mm': led.standard(ring['d2'], 'DIN472', fn),
         'groove_width_mm': led.standard(ring['m'], 'DIN472', fn)},
        math.pi * (r2 ** 2 - r1 ** 2) * ring['m'], 'aft_closure',
        ['feature cut from S01-aft; volume_mm3 is the material removed'],
        {'feature_of': 'S01-aft'})
    led.weld_bead('S01-aft-weld', 'case_aft_end_ring_weld',
                  ('S01', 'S01-aft'), basis['case_material'],
                  d['weld_leg_mm'], min(xs), basis['r_tube'], -1, fn,
                  d['force_n'], 'aft_closure')
    seat = d['seat']
    ic = [[x0 + x, r] for x, r in seat['inner']]
    led.revolve(
        'S03', 'aft_closure_nozzle_retainer', '10_case', 'retainer',
        'pressure_boundary', basis['case_material'],
        ic + [[x_ring, r1], [x0, r1]],
        {'thickness_mm': led.calc(
            t, 'wedge_ring', fn,
            f"hoop {d['retainer']['hoop_mpa']:.1f} MPa + twist "
            f"{d['retainer']['twist_mpa']:.1f} MPa; long enough for the "
            'ring lugs to clear the nozzle'),
         'bore_diameter_mm': led.calc(
             2.0 * seat['r_in'], 'wedge_ring', fn,
             'follows the outer contour of the nozzle it holds'),
         'outer_diameter_mm': led.standard(ring['d1'], 'DIN472', fn),
         'lug_clearance_mm': led.rule(LUG_TO_BEAM * ring['b'],
                                      'AFT_RING_LUG_RULE'),
         'shoulder_mm': led.rule(r1 - seat['r_rim'], 'AFT_SHOULDER_RULE')},
        declared=['inner profile follows the nozzle outer contour: the '
                  'nozzle shoulder seats on this cone',
                  'slides into the end ring from the nozzle exit side; '
                  'outer diameter line to line with the end-ring bore'],
        tags={i: ('MATING_S09',) for i in range(len(ic) - 1)},
        extra={'retains': pr.NOZZLE_IDS[led.motor_type],
               'joint': 'aft_closure'})
    led.standard_part(
        'S04-aft', 'aft_retaining_ring', 'DIN 472', 'DIN472',
        f'DIN 472 - {ring["d1"]:g} x {ring["s"]:g}',
        {'inner_diameter_mm': 2.0 * (r2 - ring['b']),
         'outer_diameter_mm': ring['d2'], 'thickness_mm': ring['s']},
        [{'x_mm': x_ring + ring['s'] / 2.0, 'ring_r_mm': 0.0}],
        {'thickness_mm': led.standard(ring['s'], 'DIN472', fn),
         'radial_width_mm': led.standard(ring['b'], 'DIN472', fn),
         'outer_diameter_mm': led.standard(ring['d2'], 'DIN472', fn),
         'inner_diameter_mm': led.standard(2.0 * (r2 - ring['b']), 'DIN472',
                                           fn)},
        'aft_closure',
        declared=['DIN 472 ring drawn seated in its groove as a closed '
                  'concentric ring; the real ring is open with two lugs',
                  'spring steel per DIN 472; the capacity comes from the '
                  'table, the material key only gives density and modulus'],
        material=pr.FASTENER_STEEL)


def check_block(basis: Dict, d: Dict, choice: Dict) -> Dict:
    """``checks.joints['aft_closure']`` (cıvatalı bloğun ortak alanlarıyla)."""
    from hrma.analysis.part_seals import INCH_MM, face_gland
    from hrma.data.seal_tables import ORING_SECTIONS_IN
    ring, x0 = d['ring'], basis['x_aft']
    xs = [q[0] for q in _end_ring_profile(basis, d)]
    sf = d['safety_factors']
    # Nozul, segmanın yuvadaki boşluğu kadar arkaya kayabilir; yüz contası
    # o kadar açılınca da ezilmiş kalmalı (en ince kesit, en az ezilme).
    ezme = min(g['section_in'] * INCH_MM - g['groove_depth_mm'] for g in (
        face_gland(k) for k in ORING_SECTIONS_IN) if g['fill_ok'])
    return {
        'joint': 'aft_closure', 'mate': 'retaining_ring',
        'type': 'retaining_ring', 'reason': choice['reason'],
        'designation': f'DIN 472 - {ring["d1"]:g} x {ring["s"]:g}',
        'design_pressure_bar': basis['p_mpa'] * 10.0,
        'target_safety_factor': basis['sf'],
        'design_factor': basis.get('factor'),
        'separating_force_n': d['force_n'], 'seal_diameter_mm': ring['d1'],
        'structural_safety_factors': dict(sf),
        'governing': min((k for k in sf if not k.endswith('_on_limit')),
                         key=sf.get),
        'minimum_safety_factor': min(
            v for k, v in sf.items() if not k.endswith('_on_limit')),
        'retainer_thickness_mm': d['retainer_thickness_mm'],
        'seat_pressure_mpa': d['retainer']['seat_pressure_mpa'],
        'retainer_hoop_mpa': d['retainer']['hoop_mpa'],
        'retainer_twist_mpa': d['retainer']['twist_mpa'],
        'mass_kg': d['mass_kg']['total'],
        'bolted_alternative_mass_kg': choice.get('bolted_mass_kg'),
        'axial_play_mm': d['axial_play_mm'],
        'face_seal_squeeze_mm': ezme,
        'face_seal_squeeze_after_play_mm': ezme - d['axial_play_mm'],
        'assembly_order': ['nozzle with its face seal', 'retainer',
                           'retaining ring'],
        'occupied_x_mm': [min(xs), max(max(xs), x0)],
        'occupied_r_max_mm': d['end_ring_outer_r_mm'],
        'sizes_tried': d['tried'],
        'not_checked': ['dynamic seating impact at ignition', 'corrosion',
                        'groove stress concentration (static, ductile '
                        'case)', 'friction at the nozzle seat (no credit '
                        'taken)'],
        'ok': bool(all(v >= (1.0 if k.endswith('_on_limit') else basis['sf'])
                       * (1.0 - 1e-9) for k, v in sf.items())
                   and ezme > d['axial_play_mm'])}


def published_block(checks: Dict, requested: Optional[str],
                    not_recognised: Optional[str]) -> Dict:
    """Yanıtın ``structural_analysis.aft_closure_joint`` bloğu.

    ``checks``: ``part_flange_joint``ın ``checks`` sözlüğü (seçim + birleşim
    denetimi). Sayılar çizilen birleşiminkidir."""
    secim = checks.get('aft_closure_joint') or {}
    j = (checks.get('joints') or {}).get('aft_closure') or {}
    sf = {k: v for k, v in dict(
        j.get('bolt_safety_factors') or {},
        **(j.get('structural_safety_factors') or {})).items()
        if v is not None}
    sinir = dict(j.get('bolt_limits') or {})
    hedef = j.get('target_safety_factor')
    # Payı en dar ölçüt: emniyetin kendi sınırına oranı.
    pay = {k: v / (sinir.get(k) or (1.0 if k.endswith('_on_limit')
                                    else hedef)) for k, v in sf.items()
           if hedef}
    dar = min(pay, key=pay.get) if pay else None
    return {
        'status': 'sized' if secim and j.get('ok') else 'not_evaluated',
        'type': secim.get('type'), 'requested_type': requested,
        'request_not_recognised': not_recognised,
        'request_rejected': secim.get('request_rejected'),
        'reason': secim.get('reason') or j.get('reason'),
        'reason_code': secim.get('reason_code'),
        'designation': j.get('designation'),
        'retaining_ring_mass_kg': secim.get('retaining_ring_mass_kg'),
        'bolted_mass_kg': secim.get('bolted_mass_kg'),
        'separating_force_n': j.get('separating_force_n'),
        'design_pressure_bar': j.get('design_pressure_bar'),
        'target_safety_factor': hedef, 'safety_factors': sf,
        'governing': dar, 'governing_safety_factor': sf.get(dar),
        'governing_limit': None if dar is None else sinir.get(dar) or (
            1.0 if dar.endswith('_on_limit') else hedef),
        'retainer_thickness_mm': j.get('retainer_thickness_mm'),
        'axial_play_mm': j.get('axial_play_mm'),
        'outer_diameter_mm': (None if j.get('occupied_r_max_mm') is None
                              else 2.0 * j['occupied_r_max_mm']),
        'assembly_order': j.get('assembly_order'),
        'not_checked': j.get('not_checked')}

"""Ateşleyici gövdesi ve ağzı: S12 (katı), H15 (hibrit), L14 (sıvı).

V308 / PARÇA-KAFA (22 Ara 2026). Tasarım: B1 §3.3. Kanıt:
``docs/scofield/raw/OH/V308/parca-kafa/``.

Piroteknik ateşleyici (S12, H15)
--------------------------------
* **Şarj:** serbest hacim ölçütü (SP-8051 s. 60; ``igniter_sizing.
  pyrotechnic_charge_mass``). Katı çözücü şarjı yayımlıyorsa o okunur; hibritte
  aynı ölçüt aynı şarj kaydıyla burada koşulur.
* **Sepet:** gevşek rastgele dolgu 0,60 (Scott 1960) ile hacim; tasarım basıncı
  250 psi, delik alanı %40 (SP-8051 s. 76); et = delikli cidarda çevresel
  gerilme (üçgen desenin bağ verimiyle).
* **Adaptör:** motor tasarım basıncını taşıyan vidalı tapa, 4130 çeliği
  (SP-8051 s. 38, 74). Diş ve diş boyu hesaptan seçilir. Tapanın sıcaklığı
  çözülmez; dayanım malzemenin izin verilen EN YÜKSEK sıcaklığında alınır.
* Hibritte ateşleyici önce ön yanma odasına YANDAN denenir. Baş flanşı ve
  cıvataları o cidarı örtüyorsa (kubbe flanşlı baş) yer kalmaz; o zaman
  enjektör plakasının EKSENİNE takılır (``plate_axis_igniter``): başı kubbe
  tarafında plakaya oturur (kubbe basıncı onu yerine bastırır), sepet ön yanma
  odasındadır. Ön oda boyu, yani iç balistik değişmez. Kubbe içinden gövde
  GEÇMEZ; N2O'ya değen yüz yalnız tapanın başıdır. Ölçülen yerleşimler
  ``checks.H15_placements``te.

Torç ağzı (L14)
---------------
Ana debinin binde beşi (SP-125 s. 140); ağız, bu debiyi kamara basıncında ses
hızında geçirir ``A = mdot c* / P_c``. Boru eti oksitleyici manifoldunun DIŞ
basıncı ve kendi iç basıncıyla; torç odası aynı itici çiftinin L*'ı ile.
"""

import math

from hrma.analysis.part_manifold import (
    LOAD_CITES, Body, Missing, PartSet,
    chamber_pressure_bar, circuit, design_head, head_material,
    manifold_loads, named_material, opening_ledger, per_body,
    run_part, safety_target,
    standard_series, standard_thickness_mm, strength)
from hrma.constants import PA_PER_PSI

__all__ = ['size_parts', 'torch_port', 'design_pyrotechnic', 'charge']

IGNITER_STEEL = 'steel_4130'
#: SP-8051 s. 76: küçük peletli ateşleyici odası basıncı < 250 psi.
BASKET_PRESSURE_PA = 250.0 * PA_PER_PSI
#: SP-8051 s. 76: havalandırma alanı sepet alanının en az %40'ı.
BASKET_OPEN_FRACTION = 0.40
#: Eş kürelerin gevşek rastgele dolgusu (Scott 1960).
CHARGE_PACKING_FRACTION = 0.60
#: SP-125 s. 140: artırılmış kıvılcım ateşleyicinin debi payı.
TORCH_FLOW_FRACTION = 0.005
#: Tresca/von Mises kesme akması / çekme akması (von Mises: 1/sqrt(3)).
SHEAR_YIELD_RATIO = 1.0 / math.sqrt(3.0)
#: Basit mesnetli dairesel plaka katsayısı 3(3+nu)/8 (nu kayıttan).

# --- Şekil kuralları (``assumed``) ------------------------------------------
BASKET_LENGTH_RATIO = 2.0
HEAD_DIAMETER_RATIO = 1.5
HEAD_HEIGHT_RATIO = 0.4
TORCH_LENGTH_RATIO = 1.5
#: Torç ağzı matkap basamağı [mm].
TORCH_BORE_STEP_MM = 0.5

#: ISO 261, 1,5 mm hatve: anma çapları [mm].
ISO_261_PITCH_MM = 1.5
ISO_261_DIAMETERS_MM = (12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 24.0, 27.0, 30.0,
                        33.0, 36.0, 39.0, 42.0, 45.0, 48.0, 52.0, 56.0, 60.0,
                        64.0)
STANDARD_TABLES = {
    'ISO_261_PITCH_1P5': {
        'text': 'ISO metric thread, pitch 1.5 mm, nominal diameters',
        'citation': 'ISO 261', 'page': None,
        'confidence': 'source_not_verified',
        'values_mm': list(ISO_261_DIAMETERS_MM)}}

_M = 'hrma.analysis.part_igniter.'
ASSUMED_RULES = {
    'IGNITER_BASKET_SHAPE_RULE': {
        'class': 'layout', 'constant': _M + 'BASKET_LENGTH_RATIO',
        'text': 'assumed: igniter basket length = 2 x its inner diameter; '
                'the volume comes from the charge',
        'parts': ('S12', 'H15'), 'replaced_by': None},
    'IGNITER_HEAD_SHAPE_RULE': {
        'class': 'layout',
        'constant': (_M + 'HEAD_DIAMETER_RATIO', _M + 'HEAD_HEIGHT_RATIO'),
        'text': 'assumed: sealing head outside the wall, 1.5 x thread '
                'diameter wide and 0.4 x high; it carries no pressure load',
        'parts': ('S12', 'H15'), 'replaced_by': 'F-CAD-6 (O-ring groove)'},
    'IGNITER_SIDE_MOUNT_RULE': {
        'class': 'layout', 'constant': _M + 'BASKET_LENGTH_RATIO',
        'text': 'assumed: hybrid igniter enters the pre-combustion chamber '
                'from the side, midway between the injector plate and the '
                'grain, so that it does not cross the oxidizer dome',
        'parts': ('H15',), 'replaced_by': None},
    'IGNITER_PLATE_AXIS_RULE': {
        'class': 'layout', 'constant': _M + 'BASKET_LENGTH_RATIO',
        'text': 'assumed: when the head flange leaves no free case wall ahead '
                'of the grain, the hybrid igniter sits on the injector plate '
                'axis, its head on the oxidizer side of the plate',
        'parts': ('H15',), 'replaced_by': None},
    'TORCH_CHAMBER_SHAPE_RULE': {
        'class': 'layout', 'constant': _M + 'TORCH_LENGTH_RATIO',
        'text': 'assumed: torch chamber length = 1.5 x its diameter; the '
                'volume comes from L* x port area',
        'parts': ('L14',), 'replaced_by': None}}

PUBLISHED_CHARGE = 'cad_design.igniter_system.igniter_grain'
ENERGY_INPUTS = ('ignition_window_s', 'propellant_specific_heat_J_kg_K',
                 'propellant_ignition_temperature_K')


# ---------------------------------------------------------------------------
# Şarj
# ---------------------------------------------------------------------------
def charge(body):
    """Şarj kütlesi [g] ve katı hacmi [mm³]: yayımlanan ya da hesap."""
    g, yol = body.block(PUBLISHED_CHARGE)
    poz = body.ma._pozitif
    if g is not None:
        v, m = poz(g.get('charge_volume_cm3')), poz(g.get('mass'))
        if v is not None and m is not None:
            return {'volume_mm3': v * 1e3, 'mass_g': m, 'field': yol,
                    'free_volume_l': poz(g.get('free_volume_l')),
                    'pressure_bar': poz(g.get('ignition_pressure_bar'))}
    from hrma.analysis import igniter_sizing as ign
    from hrma.data.propellants_db import get_propellant
    from hrma.engines.solid_rocket_engine import (
        SOLID_CONDENSED_MASS_FRACTION, SOLID_IGNITER)
    pc, _y = chamber_pressure_bar(body)
    if body.motor_type == 'hybrid':
        alan = ('igniter_sizing.available_inputs.chamber_free_volume_m3',
                'chamber_volume_actual_m3')
        olcek = 1.0
    else:
        alan, olcek = ('grain_design.case_free_volume_l',), 1e-3
    v_s, _y = body.num(*alan)
    if v_s is None:
        raise Missing('the igniter charge needs the free volume of the motor',
                      alan)
    v_s *= olcek
    pay, _y = body.num('igniter_pressure_fraction')
    pay = pay or ign.IGNITION_PRESSURE_FRACTION_DEFAULT
    ad = SOLID_IGNITER['charge_record']
    r = get_propellant(ad)
    m = ign.pyrotechnic_charge_mass(
        ignition_pressure_Pa=pay * pc * 1e5, free_volume_m3=v_s,
        gas_molecular_weight_g_mol=r['molecular_weight'],
        gas_temperature_K=r['flame_temperature'],
        condensed_mass_fraction=SOLID_CONDENSED_MASS_FRACTION[ad])
    return {'volume_mm3': m['charge_mass_kg'] / r['density'] * 1e9,
            'mass_g': m['charge_mass_kg'] * 1e3, 'field': None,
            'free_volume_l': v_s * 1e3, 'pressure_bar': pay * pc}


# ---------------------------------------------------------------------------
# Piroteknik gövde
# ---------------------------------------------------------------------------
def basket_ligament_efficiency():
    """%40 delik alanlı üçgen desende ``(p - d)/p``:
    alan payı ``= pi/(2 sqrt 3) (d/p)²``."""
    return 1.0 - math.sqrt(BASKET_OPEN_FRACTION * 2.0 * math.sqrt(3.0)
                           / math.pi)


def _hot_steel():
    """4130 dayanımı, izin verilen en yüksek sıcaklıkta: ``(akma, T, blok)``."""
    from hrma.data.materials_db import temperature_limits
    kayit, blok = named_material(
        IGNITER_STEEL, 'sp8051_adapter',
        'material recommended by the source; no igniter temperature is '
        'solved, so the strength is taken at the highest temperature this '
        'material allows')
    T = temperature_limits(kayit)['allowable_K']
    return strength(kayit, T)[0], T, blok, kayit


def motor_design_pressure_pa(body):
    """Kapak ve gövdenin boyutlandırıldığı tasarım basıncı (yoksa P_c)."""
    p, yol = body.num('structural_analysis.end_cap_analysis'
                      '.design_pressure_bar',
                      'structural_analysis.design_parameters.design_pressure')
    if p is None:
        p, yol = chamber_pressure_bar(body)
    return p * 1e5, yol


def design_pyrotechnic(body, wall_mm, wall_yield_pa, max_length_mm=None):
    """Sepet + vidalı tapa. ``wall``: tapanın vidalandığı cidar eti.
    ``max_length_mm``: sepetin iç boyu sınırlıysa (önünde tane var) hacim
    çapla tamamlanır."""
    s = charge(body)
    sf, _y = safety_target(body)
    sy, T, malz, kayit = _hot_steel()
    S = sy / sf
    V = s['volume_mm3'] / CHARGE_PACKING_FRACTION
    d_i = (4.0 * V / (math.pi * BASKET_LENGTH_RATIO)) ** (1.0 / 3.0)
    boy = BASKET_LENGTH_RATIO * d_i
    if max_length_mm is not None and boy > max_length_mm > 0.0:
        boy = max_length_mm
        d_i = math.sqrt(4.0 * V / (math.pi * boy))
    eta = basket_ligament_efficiency()
    p_s = BASKET_PRESSURE_PA
    et_ger = p_s * d_i / 2.0 / (S * eta - p_s)
    uc_ger = d_i / 2.0 * math.sqrt(0.75 * p_s / S)
    t = standard_thickness_mm(max(et_ger, uc_ger), floor=False)[0]
    od = d_i + 2.0 * t
    P, _y = motor_design_pressure_pa(body)
    nu = kayit['poisson_ratio']
    for d in ISO_261_DIAMETERS_MM:
        if d - 1.0825 * ISO_261_PITCH_MM >= od:
            break
    else:
        raise Missing(f'the {od:.4g} mm igniter basket is larger than the '
                      'threaded-closure table (M64); a bolted igniter flange '
                      'is needed', ['igniter_flange_bolt_count'],
                      code='input_required')
    F = P * math.pi / 4.0 * (d * 1e-3) ** 2
    d2 = d - 0.6495 * ISO_261_PITCH_MM
    kesme = SHEAR_YIELD_RATIO * min(sy, wall_yield_pa) / sf
    L_e = F / (kesme * 0.5 * math.pi * d2 * 1e-3) * 1e3
    t_tapa = d / 2.0 * math.sqrt(3.0 * (3.0 + nu) / 8.0 * P / S)
    tapa = max(wall_mm, L_e, t_tapa)
    return {'charge': s, 'basket_id_mm': d_i, 'basket_length_mm': boy,
            'basket_wall_mm': t, 'basket_wall_required_mm': et_ger,
            'end_required_mm': uc_ger, 'basket_od_mm': od, 'eta': eta,
            'thread_mm': d, 'engagement_required_mm': L_e,
            'plug_required_mm': t_tapa, 'plug_mm': tapa,
            'wall_mm': wall_mm, 'boss_height_mm': max(0.0, tapa - wall_mm),
            'head_diameter_mm': HEAD_DIAMETER_RATIO * d,
            'head_height_mm': HEAD_HEIGHT_RATIO * d,
            'pressure_Pa': P, 'force_N': F, 'allowable_Pa': S,
            'temperature_K': T, 'material': malz, 'sf_target': sf,
            'thread_sf': sf * tapa / L_e, 'plug_sf': sf * (tapa / t_tapa) ** 2,
            'basket_sf': S * sf * eta * t / (p_s * (d_i / 2.0 + t))}


def pyrotechnic_profile(k):
    """Kapalı profil: ``X = 0`` tapanın iç yüzü, sepet ``+X``."""
    d, H, h = k['thread_mm'] / 2.0, k['plug_mm'], k['head_height_mm']
    ri, ro = k['basket_id_mm'] / 2.0, k['basket_od_mm'] / 2.0
    L, t = k['basket_length_mm'], k['basket_wall_mm']
    p = [(-H - h, 0.0), (-H - h, k['head_diameter_mm'] / 2.0),
         (-H, k['head_diameter_mm'] / 2.0), (-H, d), (0.0, d), (0.0, ro),
         (L + t, ro), (L + t, 0.0), (L, 0.0), (L, ri), (0.0, ri),
         (0.0, 0.0)]
    et = [()] * len(p)
    for i in (4, 5, 6):
        et[i] = ('HOT_GAS',)
    et[2] = ('GASKET_SEAT',)
    return p, et


def _pyro_dims(ps, k):
    s = k['charge']
    dims = {
        'thickness_mm': ps.calc(
            k['plug_mm'], 'design_pyrotechnic', 'sp8051_adapter',
            f"adapter plug at {k['pressure_Pa'] / 1e5:.4g} bar: plate needs "
            f"{k['plug_required_mm']:.4g} mm, thread needs "
            f"{k['engagement_required_mm']:.4g} mm, wall is "
            f"{k['wall_mm']:.4g} mm; the largest governs"),
        'wall_thickness_mm': ps.calc(
            k['basket_wall_mm'], 'design_pyrotechnic', 'sp8051_basket',
            f"perforated basket at 250 psi, ligament efficiency "
            f"{k['eta']:.4g}: needs {k['basket_wall_required_mm']:.4g} mm "
            f"(end cap {k['end_required_mm']:.4g} mm)"),
        'basket_inner_diameter_mm': ps.calc(
            k['basket_id_mm'], 'design_pyrotechnic', 'scott_packing',
            f"{s['mass_g']:.4g} g charge, {s['volume_mm3'] / 1e3:.4g} cm3, at "
            'loose random packing'),
        'basket_length_mm': ps.rule(k['basket_length_mm'],
                                    'IGNITER_BASKET_SHAPE_RULE',
                                    ASSUMED_RULES),
        'thread_diameter_mm': ps.standard(
            k['thread_mm'], 'ISO_261_PITCH_1P5', 'iso261',
            'design_pyrotechnic'),
        'head_diameter_mm': ps.rule(k['head_diameter_mm'],
                                    'IGNITER_HEAD_SHAPE_RULE',
                                    ASSUMED_RULES)}
    return dims


def _pyro_safety(k):
    en = min(k['thread_sf'], k['plug_sf'], k['basket_sf'])
    return {'safety_factor': en, 'target_safety_factor': k['sf_target'],
            'ok': en >= k['sf_target'] * (1 - 1e-9)}


def _pyro_checks(ps, pid, k):
    sf = k['sf_target']
    ps.check(f'{pid}_strength', _pyro_safety(k)['ok'],
             thread_shear_sf=k['thread_sf'],
             plug_plate_sf=k['plug_sf'], basket_hoop_sf=k['basket_sf'],
             target=sf, temperature_K=k['temperature_K'])
    s = k['charge']
    if s['free_volume_l']:
        # Sutton 9. baskı Denk. 15-4: m [g] = 0,12 V^0,7 [in³] (AP/Al motorlar).
        ikinci = 0.12 * (s['free_volume_l'] * 1e6 / 25.4 ** 3) ** 0.7
        ps.check(f'{pid}_charge_second_way', None, charge_g=s['mass_g'],
                 correlation_g=ikinci, ratio=s['mass_g'] / ikinci,
                 basis='Sutton & Biblarz 9th ed. Eq. 15-4 (AP/Al motors, '
                       'other charge materials): order of magnitude only')
    ps.check(f'{pid}_ignition_energy', None, missing_inputs=list(
        ENERGY_INPUTS), reason='the charge meets the free-volume pressure '
        'criterion only; the heating-energy criterion needs these inputs')


PYRO_DECLARED = (
    'perforations (40 % open area) and the initiator bore are not drawn: the '
    'initiator is a purchased part (input: igniter_initiator_thread)',
    'thermal protection of the plug face is not modelled')
PYRO_CITES = ('sp8051_volume', 'sp8051_basket', 'sp8051_adapter',
              'thread_shear')


def solid_igniter(ps):
    """S12: ön kapak merkezine vidalı."""
    b = ps.b
    if 'S02' in b.context:
        x = b.context['S02']['bbox_mm']['x_mm']
        t_k, yuz = x[1] - x[0], x[1]
    else:
        t_k, _y = b.num('structural_analysis.end_cap_analysis'
                        '.flat_head_thickness')
        yuz = 0.0
        if t_k is None:
            raise Missing('the forward closure thickness is needed to seat '
                          'the igniter', ['structural_analysis'
                                          '.end_cap_analysis'
                                          '.flat_head_thickness'])
    k = design_pyrotechnic(b, t_k, _wall_yield(b))
    prof, et = pyrotechnic_profile(k)
    prof = [(x + yuz, r) for x, r in prof]
    D, _k = b.length_mm('chamber_diameter')
    # Ön yalıtım diski (S08a) kapağın iç yüzünü örter: içinden geçen bölümün
    # en büyük çapı kadar deliği olmalı.
    yalitim = b.context.get('S08a')
    gecis = []
    if yalitim is not None:
        a0, a1 = yuz, yuz + (yalitim['dims']['thickness_mm']['value'])
        r_g = max((max(ra, rb) for (xa, ra), (xb, rb) in zip(
            prof, prof[1:] + prof[:1])
            if min(xa, xb) < a1 - 1e-9 and max(xa, xb) > a0 + 1e-9),
            default=0.0)
        if r_g > 0.0:
            gecis = [{'kind': 'axial_bore', 'in_parts': ['S08a'],
                      'd_mm': 2.0 * r_g}]
    ps.part(
        'S12', prof, _pyro_dims(ps, k), k['material'], tags=et,
        cites=PYRO_CITES + ('asme_ug39',),
        safety=_pyro_safety(k),
        interfaces=[{'kind': 'threaded_bore', 'in_parts': ['S02'],
                     'd_mm': k['thread_mm'],
                     'thread': f"M{k['thread_mm']:g}x{ISO_261_PITCH_MM:g}",
                     'boss_height_mm': k['boss_height_mm']}] + gecis,
        declared=PYRO_DECLARED)
    _pyro_checks(ps, 'S12', k)
    port, _y = b.num('grain_design.inner_diameter_mm',
                     'grain_design.port_diameter_initial_mm')
    on = min((p['bbox_mm']['x_mm'][0] for i, p in b.context.items()
              if i.startswith('S05')), default=None)
    uc = max(p[0] for p in prof)
    sigar = (on is not None and uc <= on) or (
        port is not None and k['basket_od_mm'] < port)
    ps.check('S12_fits', sigar if (port or on is not None) else None,
             basket_od_mm=k['basket_od_mm'], tip_x_mm=uc,
             grain_port_mm=port, grain_front_x_mm=on, bore_mm=D)
    ps.check('S12_closure_opening', None, closure='S02',
             opening_mm=k['thread_mm'],
             closure_thickness_with_opening_mm=t_k * math.sqrt(2.0),
             opening_within_half_diameter=(
                 k['thread_mm'] <= D / 2.0 if D else None),
             reason='the flat closure was sized without this opening; UG-39 '
                    'asks for sqrt(2) x its thickness or an equal area')


def _wall_yield(body):
    """Dişi dişin bulunduğu cidarın akması [Pa]."""
    v, _y = body.num('structural_analysis.end_cap_analysis'
                     '.yield_strength_used_MPa')
    if v is not None:
        return v * 1e6
    _a, kayit, _m = head_material(body)
    return strength(kayit, 293.15)[0]


def side_mount(body):
    """H15 yeri: ön yanma odasının ortası; döner yarıçap ve cidar."""
    D, _k = body.length_mm('chamber_diameter')
    pre, _k = body.length_mm('pre_chamber_length')
    cidar, kabul, _t = body.ma._cidar(body.md, None)
    eksik = [a for a, v in (('chamber_diameter', D),
                            ('pre_chamber_length', pre)) if v is None]
    if cidar is None:
        eksik += list(kabul or ())
    if eksik:
        raise Missing('the side-mounted igniter needs the pre-combustion '
                      'chamber and the case wall', eksik)
    if 'H03' in body.context:
        x_p = body.context['H03']['bbox_mm']['x_mm'][1]
    else:
        x_p = body.num('injector_design.plate_thickness_mm')[0] or 0.0
    # Baş flanşı kasanın bu bölümünü örter: göbek flanşın, kaynağının ve
    # cıvata kutusunun arkasında başlar.
    flans = body.context.get('H01-fwd')
    if flans is not None:
        x_p = max(x_p, (flans.get('keep_out_mm')
                        or flans['bbox_mm'])['x_mm'][1])
    return D / 2.0, cidar['value'], x_p, pre


def slanted_mount_margin_mm(R_in, R_out, x_free, x_grain, boss_mm,
                            basket_mm, samples=900):
    """Eğik yan ağzın en iyi açıdaki payı [mm]; < 0: hiçbir açı yetmez.

    Göbek dış yüzde bağlantı elemanlarının arkasında başlar, delik iç yüzde
    tanenin önünde biter. Eksen radyalden ``θ`` yatıksa etin içinde
    ``(R_dış − R_iç) tan θ`` öne kayar, izler ``1/cos θ`` uzar::

        pay(θ) = (R_dış − R_iç) sin θ − (x_serbest − x_tane) cos θ
                 − (göbek + sepet)/2
    """
    en = (-math.inf, 0.0)
    for i in range(samples):
        th = 0.5 * math.pi * i / samples
        v = (R_out - R_in) * math.sin(th) - (x_free - x_grain) * \
            math.cos(th) - 0.5 * (boss_mm + basket_mm)
        if v > en[0]:
            en = (v, math.degrees(th))
    return en


def _placements(b, k, R, t_w, x_p, pre, boss_mm):
    """Denenen yerleşimlerin ölçüleri (karar için; hepsi sayıyla)."""
    serbest = pre - x_p
    ic = R
    yalitim = b.context.get('H09a')
    if yalitim is not None:
        ic = yalitim['bbox_mm']['r_mm'][0]
    egik, aci = slanted_mount_margin_mm(ic, R + t_w, x_p, pre, boss_mm,
                                        k['basket_od_mm'])
    # İnce göbek: tablodaki en küçük diş, çift tarafında bir diş eti.
    d0 = ISO_261_DIAMETERS_MM[0]
    ince = d0 + 2.0 * t_w
    egik0, _a = slanted_mount_margin_mm(ic, R + t_w, x_p, pre, ince, d0)
    boy0 = (k['charge']['volume_mm3'] / CHARGE_PACKING_FRACTION) \
        / (math.pi / 4.0 * (d0 - 2.0 * k['basket_wall_mm']) ** 2)
    return {
        'side_normal': {'fits': boss_mm <= serbest, 'boss_mm': boss_mm,
                        'free_wall_mm': serbest,
                        'pre_chamber_length_needed_mm': x_p + boss_mm},
        'side_slanted': {'fits': egik >= 0.0, 'margin_mm': egik,
                         'best_angle_deg': aci},
        'slender_boss': {'fits': ince <= serbest or (
            egik0 >= 0.0 and boy0 <= 2.0 * ic), 'thread_mm': d0,
            'boss_mm': ince, 'free_wall_mm': serbest,
            'slanted_margin_mm': egik0, 'basket_length_needed_mm': boy0,
            'bore_available_mm': 2.0 * ic}}


def plate_axis_igniter(ps, R, t_w, x_p, pre, yer):
    """H15 enjektör plakasının ekseninde; başı oksitleyici tarafında."""
    b = ps.b
    plaka = b.context.get('H03')
    if plaka is None:
        raise Missing('the injector plate record is needed to seat the '
                      'igniter', ['H03'], code='fit_failed')
    x0, x1 = plaka['bbox_mm']['x_mm']
    t_p = x1 - x0
    tane = b.context.get('H07')
    # Eksende port yoksa (çok portlu tane) sepet tanenin önünde biter.
    port = tane['bbox_mm']['r_mm'][0] if tane is not None and (
        tane['geometry'].get('kind') == 'revolve') else 0.0
    on = tane['bbox_mm']['x_mm'][0] if tane is not None else pre
    k = design_pyrotechnic(b, t_p, _wall_yield(b))
    sinir = None
    if k['basket_od_mm'] / 2.0 >= port and \
            x1 + k['basket_length_mm'] + k['basket_wall_mm'] > on:
        sinir = on - x1 - 2.0 * k['basket_wall_mm']
        k = design_pyrotechnic(b, t_p, _wall_yield(b), sinir)
    d, h = k['thread_mm'], k['head_height_mm']
    uc = x1 + k['basket_length_mm'] + k['basket_wall_mm']
    # Orifis halkaları başın ve sepetin dışında kalmalı.
    ic_orifis = min((q['ring_r_mm'] - q['d_mm'] / 2.0 for q in plaka[
        'geometry'].get('holes') or ()), default=R)
    kubbe = b.context.get('H04')
    giris = b.context.get('H05')
    bosluk = None
    if giris is not None:
        # Baş ile giriş ağzı arasındaki halka kesit, ağzın kesitine oranı.
        r_g = giris['bbox_mm']['r_mm'][0]
        acik = (x0 - h) - giris['bbox_mm']['x_mm'][1]
        bosluk = {'gap_mm': acik, 'area_ratio':
                  2.0 * math.pi * r_g * acik / (math.pi * r_g ** 2)}
    yer['plate_axis'] = {
        'fits': ic_orifis > k['head_diameter_mm'] / 2.0 and (
            bosluk is None or bosluk['area_ratio'] >= 1.0)
        and (uc <= on or port > k['basket_od_mm'] / 2.0),
        'head_radius_mm': k['head_diameter_mm'] / 2.0,
        'innermost_orifice_edge_mm': ic_orifis, 'tip_x_mm': uc,
        'grain_front_x_mm': on, 'grain_port_radius_mm': port,
        'inlet_clearance': bosluk,
        'dome_present': kubbe is not None}
    ps.check('H15_placements', yer['plate_axis']['fits'], chosen=(
        'plate_axis' if yer['plate_axis']['fits'] else None), **yer)
    if not yer['plate_axis']['fits']:
        raise Missing(
            f"the {yer['side_normal']['boss_mm']:.4g} mm igniter boss does "
            f"not fit in the {max(pre - x_p, 0.0):.4g} mm of free "
            'pre-combustion chamber wall and the plate axis is not free '
            f'either; it needs pre_chamber_length >= '
            f"{yer['side_normal']['pre_chamber_length_needed_mm']:.4g} mm",
            ['pre_chamber_length'], code='fit_failed')
    # Yükler: kubbe basıncı başı plakaya bastırır; dişe yalnız ateşleme
    # anındaki TERS basınç (oda dolu, kubbe boş) gelir.
    P_m = manifold_loads(b, 'ox')['steady_Pa']
    ters = (k['charge']['pressure_bar'] or 0.0) * 1e5
    A = math.pi / 4.0 * (d * 1e-3) ** 2
    d2 = d - 0.6495 * ISO_261_PITCH_MM
    S = k['allowable_Pa']
    kesme = SHEAR_YIELD_RATIO * min(S * k['sf_target'], _wall_yield(b)) \
        / k['sf_target']
    L_e = ters * A / (kesme * 0.5 * math.pi * d2 * 1e-3) * 1e3
    t_g = k['plug_required_mm'] * math.sqrt(max(P_m, k['pressure_Pa'])
                                            / k['pressure_Pa'])
    bas = P_m * A / (math.pi * d * 1e-3 * h * 1e-3)
    k.update(plug_mm=t_p, engagement_required_mm=L_e, plug_required_mm=t_g,
             thread_sf=k['sf_target'] * t_p / L_e if L_e > 0.0 else math.inf,
             plug_sf=k['sf_target'] * ((t_p + h) / t_g) ** 2,
             head_shear_sf=SHEAR_YIELD_RATIO * S * k['sf_target'] / bas,
             boss_height_mm=0.0)
    prof, et = pyrotechnic_profile(k)
    prof = [(x + x1, r) for x, r in prof]
    dims = _pyro_dims(ps, k)
    dims['thickness_mm'] = ps.calc(
        t_p, 'plate_axis_igniter', 'sp8051_adapter',
        f'plug through the {t_p:.4g} mm plate; head + plug '
        f'{t_p + h:.4g} mm against {t_g:.4g} mm needed at '
        f'{P_m / 1e5:.4g} bar dome pressure; the thread carries only the '
        f'reverse ignition pressure ({ters / 1e5:.3g} bar, needs '
        f'{L_e:.3g} mm)')
    dims['axial_position_mm'] = ps.rule(x1, 'IGNITER_PLATE_AXIS_RULE',
                                        ASSUMED_RULES)
    ps.part(
        'H15', prof, dims, k['material'], tags=et, cites=PYRO_CITES,
        safety=_pyro_safety(k),
        interfaces=[{'kind': 'threaded_bore', 'in_parts': ['H03'],
                     'd_mm': d, 'thread': f'M{d:g}x{ISO_261_PITCH_MM:g}'}],
        declared=PYRO_DECLARED + (
            'the initiator lead leaves through a sealed feedthrough of the '
            'oxidizer dome, not drawn',
            'the spent steel basket stays in the pre-combustion chamber',
            'the head face is wetted by the oxidizer: heat soak into N2O '
            'after burnout is not modelled'))
    _pyro_checks(ps, 'H15', k)
    # Tapanın aldığı kubbe basıncı plakaya delik kenarından çizgi yük olarak
    # girer. Plaka modülü deliği kendisi açtıysa o hâl çözülmüştür
    # (``annular_plate_coefficient(plug=True)``); açmadıysa sayı yazılmaz.
    g = plaka.get('safety') or {}
    acik = ((plaka.get('dims') or {}).get('centre_opening_mm') or {}).get(
        'value')
    if acik is not None:
        ps.check('H15_plate_opening', bool(g.get('ok')) and acik == d,
                 opening_mm=d, plate_opening_mm=acik, plug_load_N=P_m * A,
                 plate_safety_factor=g.get('safety_factor'),
                 target=g.get('target_safety_factor'))
    else:
        ps.check('H15_plate_opening', None, opening_mm=d,
                 plug_load_N=P_m * A,
                 plate_safety_factor_without_opening=g.get('safety_factor'),
                 target=g.get('target_safety_factor'),
                 reason='the plate was sized without this opening; the plug '
                        'load on the hole edge is not in the plate model')
    ps.check('H15_fits', True, tip_x_mm=uc, grain_front_x_mm=on,
             grain_port_radius_mm=port, length_limited_to_mm=sinir)


def hybrid_igniter(ps):
    """H15: yandan ön yanma odasına (kaynaklı göbek ``H15-boss``); yer yoksa
    plaka ekseninde (``plate_axis_igniter``)."""
    b = ps.b
    R, t_w, x_p, pre = side_mount(b)
    sy_w = _wall_yield(b)
    k = design_pyrotechnic(b, t_w, sy_w)
    d, P = k['thread_mm'], k['pressure_Pa']
    S = sy_w / k['sf_target']
    t_r = P * R / (S - 0.6 * P) if S > 0.6 * P else math.inf
    gobek = None
    for tb in standard_series(1e-6):
        od = d + 2.0 * tb
        if od / 2.0 >= R:
            break
        df = opening_ledger(P, S, d, t_w, t_r, tb)
        if df['ok']:
            gobek = (tb, od, df)
            break
    if gobek is None:
        raise Missing('the igniter opening cannot be reinforced in this case '
                      'wall', ['chamber_diameter',
                               'structural_analysis.chamber_analysis'
                               '.wall_thickness_used_mm'], code='fit_failed')
    tb, od, df = gobek
    x_m = 0.5 * (x_p + pre)
    # Plaka ateşleyici deliğiyle boyutlandıysa (karar, 22 Ara 2026) yandan
    # giriş denenmez: delik plakadadır.
    plaka_deligi = ((b.context.get('H03') or {}).get('dims') or {}).get(
        'centre_opening_mm')
    if plaka_deligi or od > pre - x_p:
        return plate_axis_igniter(ps, R, t_w, x_p, pre, _placements(
            b, k, R, t_w, x_p, pre, od))
    r0 = math.sqrt(R ** 2 - (od / 2.0) ** 2)       # göbek iç yüzü
    # Göbek kasadan kendi eti kadar taşar: köşe kaynağı ve düz oturma yüzü.
    r1 = max(r0 + k['plug_mm'], R + t_w + tb)
    k = design_pyrotechnic(b, r1 - r0, sy_w)
    p, et = pyrotechnic_profile(k)
    prof = [(r0 - x, r) for x, r in reversed(p)]
    # Kenar i: (i, i+1). Ters sırada kenar i -> n - 2 - i.
    n = len(p)
    et = [et[(n - 2 - i) % n] for i in range(n)]
    yer = [{'origin_mm': [x_m, 0.0, 0.0], 'axis': [0.0, 1.0, 0.0]}]
    ps.part(
        'H15', prof, _pyro_dims(ps, k), k['material'], tags=et,
        kind='revolve_placed', placement=yer, cites=PYRO_CITES,
        safety=_pyro_safety(k),
        interfaces=[{'kind': 'threaded_bore', 'in_parts': ['H15-boss'],
                     'd_mm': d,
                     'thread': f'M{d:g}x{ISO_261_PITCH_MM:g}'},
                    {'kind': 'radial_bore', 'in_parts': ['H01', 'H09a'],
                     'd_mm': od, 'x_mm': x_m, 'angle_deg': 0.0}],
        declared=PYRO_DECLARED)
    _a, _r, malz = head_material(b)
    ps.part(
        'H15', [(r0, d / 2.0), (r1, d / 2.0), (r1, od / 2.0),
                (r0, od / 2.0)],
        {'wall_thickness_mm': ps.calc(
            tb, 'hybrid_igniter', 'asme_ug37',
            'boss wall that replaces the area removed from the case'),
         'length_mm': ps.calc(
             r1 - r0, 'hybrid_igniter', 'thread_shear',
             f"thread engagement needs {k['engagement_required_mm']:.4g} mm "
             'and the boss stands proud of the case by its own wall'),
         'axial_position_mm': ps.rule(x_m, 'IGNITER_SIDE_MOUNT_RULE',
                                      ASSUMED_RULES)},
        dict(malz, note='same material as the case it is welded to'),
        suffix='-boss', name='igniter_boss', kind='revolve_placed',
        placement=yer, cites=('asme_ug37',),
        safety={'opening': df, 'ok': df['ok'],
                # Göbek cidarı motor basıncında (dış çapla, temkinli).
                'safety_factor': sy_w * tb / (P * od / 2.0),
                'target_safety_factor': k['sf_target']},
        interfaces=[{'kind': 'full_penetration_weld', 'with': 'H01'}])
    _pyro_checks(ps, 'H15', k)
    uc = r0 - k['basket_length_mm'] - k['basket_wall_mm']
    ps.check('H15_fits', uc > -R and k['basket_od_mm'] < pre - x_p,
             tip_radius_mm=uc, bore_radius_mm=R, free_length_mm=pre - x_p,
             boss_od_mm=od)
    ps.check('H15_opening', df['ok'], case=df)


# ---------------------------------------------------------------------------
# Torç
# ---------------------------------------------------------------------------
IGNITION_FIELDS = ('feed_system.control_system.ignition_system',
                   'feed_system.control_system.propellant_hypergolic')
INJECTOR_TYPE_FIELDS = ('injection_system.injector_design_detail'
                        '.injector_type', 'injector_design.injector_type')


@per_body
def torch_port(body):
    """Torç ağzı ve borusu. Hipergolik çiftte ``not_applicable``."""
    tip, yol = body.text(IGNITION_FIELDS[0])
    var, hip = body.ma._yol(body.md, IGNITION_FIELDS[1])
    if tip == 'hypergolic' or (var and hip is True):
        raise Missing('the propellant pair is hypergolic: no igniter port',
                      IGNITION_FIELDS, code='not_applicable')
    enj, _y = body.text(*INJECTOR_TYPE_FIELDS)
    if enj == 'pintle':
        raise Missing('a pintle occupies the injector axis; the igniter '
                      'port needs an off-axis position',
                      ['igniter_port_radius_mm'], code='input_required')
    pc, _y = chamber_pressure_bar(body)
    cy, _y = body.num('c_star')
    if cy is None:
        raise Missing('the characteristic velocity is needed for the torch '
                      'port', ['c_star'])
    ox, yak = circuit(body, 'ox'), circuit(body, 'fuel')
    m = TORCH_FLOW_FRACTION * (ox['mdot'] + yak['mdot'])
    gerek = math.sqrt(4.0 * m * cy / (pc * 1e5) / math.pi) * 1e3
    bore = math.ceil(gerek / TORCH_BORE_STEP_MM - 1e-9) * TORCH_BORE_STEP_MM
    sf, _y = safety_target(body)
    sy, T, malz, kayit = _hot_steel()
    malz = dict(malz, kunye_id='sp125_asi')
    dis = manifold_loads(body, 'ox')
    P = max(pc * 1e5, dis['steady_Pa'], (dis['ram_Pa'] or 0.0) / sf)
    S = sy / sf
    if S <= P:
        raise Missing('the igniter tube cannot carry the manifold pressure',
                      ['chamber_pressure'], code='fit_failed')
    et_ger = P * bore / 2.0 / (S - P)
    E, nu = kayit['elastic_modulus'], kayit['poisson_ratio']
    for t in standard_series(et_ger):
        cokme = E / (4.0 * (1.0 - nu ** 2)) * (t / (bore / 2.0 + t / 2.0)) \
            ** 3
        if cokme >= sf * P:
            break
    return {'mdot': m, 'bore_mm': bore, 'bore_required_mm': gerek,
            'wall_mm': t, 'wall_required_mm': et_ger,
            'outer_diameter_mm': bore + 2.0 * t, 'collapse_Pa': cokme,
            'pressure_Pa': P, 'allowable_Pa': S, 'sf_target': sf,
            'temperature_K': T, 'material': malz,
            'hoop_sf': sy * t / (P * (bore / 2.0 + t))}


def liquid_igniter(ps):
    """L14: eksende, kubbe ve plakadan geçen torç borusu + torç odası."""
    from hrma.analysis.part_injector_plate import design_plate
    b = ps.b
    k = torch_port(b)
    kub = design_head(b)
    if 'L01' in b.context:
        x_uc = b.context['L01']['bbox_mm']['x_mm'][1]
    else:
        x_uc = design_plate(b)['thickness_mm']
    ri, t = k['bore_mm'] / 2.0, k['wall_mm']
    ro = ri + t
    tepe = -(kub['height_mm'] + kub['thickness_mm'])
    # Torç odası giriş ağızlarının dış ucunun ötesinde durur.
    from hrma.analysis.part_inlets import stub_profile
    from hrma.analysis.part_manifold import dome_height_at
    a = kub['port']
    x_a = -(dome_height_at(max(a['circle_radius_mm'] - a['od_mm'] / 2.0, 0.0),
                           kub['radius_mm'], kub['skirt_mm'])
            + kub['thickness_mm'])
    agiz, _e, _b = stub_profile(x_a, x_a, a['bore_mm'], a['od_mm'],
                                a['design']['line_bore_mm'])
    x_a = min([tepe] + [q[0] for q in agiz])
    ls, _y = b.num('cooling_system.l_star', 'l_star')
    dims = {
        'bore_diameter_mm': ps.calc(
            k['bore_mm'], 'torch_port', 'sp125_asi',
            f"{1e3 * k['mdot']:.4g} g/s (0.5 % of the main flow), sonic at "
            f"chamber pressure: needs {k['bore_required_mm']:.4g} mm"),
        'wall_thickness_mm': ps.calc(
            t, 'torch_port', 'sp125_4_44',
            f"oxidizer manifold pressure {k['pressure_Pa'] / 1e5:.4g} bar "
            f"across the tube: needs {k['wall_required_mm']:.4g} mm, next "
            'standard thickness; elastic collapse checked')}
    beyan = ['the torch injector, spark plug bore and cooling are not '
             'modelled', 'igniter type is a design choice of this '
             'calculation (augmented spark torch); the liquid solver '
             'publishes none']
    oda = None
    if ls is not None:
        V = ls * 1e3 * math.pi / 4.0 * k['bore_mm'] ** 2
        d_o = (4.0 * V / (math.pi * TORCH_LENGTH_RATIO)) ** (1.0 / 3.0)
        S = k['allowable_Pa']
        pc = chamber_pressure_bar(b)[0] * 1e5
        t_o = standard_thickness_mm(pc * d_o / 2.0 / (S - pc),
                                    floor=False)[0]
        t_u = standard_thickness_mm(d_o / 2.0 * math.sqrt(0.75 * pc / S),
                                    floor=False)[0]
        hat = a['circle_radius_mm'] - a['design']['line_bore_mm'] / 2.0 \
            - a['wall_mm']
        bosluk = hat - d_o / 2.0 - t_o
        ps.check('L14_line_clearance', bosluk > 0.0, clearance_mm=bosluk,
                 torch_outer_radius_mm=d_o / 2.0 + t_o)
        if bosluk > 0.0:
            oda = (d_o / 2.0, t_o, t_u, TORCH_LENGTH_RATIO * d_o)
        else:
            beyan.append('the torch chamber does not fit between the feed '
                         'lines, so only the port tube is drawn')
    if oda:
        rc, to, tu, L = oda
        # Uçta tüp ağzı, dışta düz kapak: tek kapalı profil (eksene kapakta
        # değer). Omuz eti = kapak eti.
        x1 = x_a - tu
        x2 = x1 - L
        p = [(x_uc, ri), (x1, ri), (x1, rc), (x2, rc), (x2, 0.0),
             (x2 - tu, 0.0), (x2 - tu, rc + to), (x_a, rc + to), (x_a, ro),
             (x_uc, ro)]
        et = [('HOT_GAS',)] * 4 + [()] * 6
        dims['chamber_diameter_mm'] = ps.rule(
            2.0 * rc, 'TORCH_CHAMBER_SHAPE_RULE', ASSUMED_RULES,
            f"volume = L* {ls:.4g} m x port area")
        dims['chamber_wall_thickness_mm'] = ps.calc(
            to, 'liquid_igniter', 'sp125_asi',
            'hoop at chamber pressure, next standard thickness')
        dims['head_thickness_mm'] = ps.calc(
            tu, 'liquid_igniter', 'roark_plate',
            'clamped flat end at chamber pressure, next standard thickness')
    else:
        x2 = x_a
        p = [(x_uc, ri), (x2, ri), (x2, ro), (x_uc, ro)]
        et = [('HOT_GAS',), (), (), ()]
    dims['length_mm'] = ps.calc(
        x_uc - min(q[0] for q in p), 'liquid_igniter', 'sp125_asi',
        'from the injector hot face through the oxidizer dome')
    ps.part('L14', p, dims, k['material'], tags=et,
            cites=LOAD_CITES[:2] + ('sp8089_body',),
            safety={'safety_factor': k['hoop_sf'],
                    'target_safety_factor': k['sf_target'],
                    'ok': k['hoop_sf'] >= k['sf_target'] * (1 - 1e-9)},
            interfaces=[{'kind': 'axial_bore', 'in_parts': ['L01', 'L02'],
                         'd_mm': k['outer_diameter_mm']},
                        {'kind': 'full_penetration_weld', 'with': 'L02'},
                        {'kind': 'full_penetration_weld', 'with': 'L01'}],
            declared=beyan)
    ps.check('L14_strength', k['hoop_sf'] >= k['sf_target'] * (1 - 1e-9)
             and k['collapse_Pa'] >= k['sf_target'] * k['pressure_Pa'],
             hoop_sf=k['hoop_sf'], target=k['sf_target'],
             collapse_bar=k['collapse_Pa'] / 1e5,
             pressure_bar=k['pressure_Pa'] / 1e5,
             temperature_K=k['temperature_K'])


def size_parts(motor_data, motor_type, context=None):
    """S12, H15 (+ göbek) ya da L14."""
    ps = PartSet(Body(motor_data, motor_type, context),
                 'hrma.analysis.part_igniter')
    pid, kur = {'solid': ('S12', solid_igniter),
                'hybrid': ('H15', hybrid_igniter),
                'liquid': ('L14', liquid_igniter)}[ps.b.motor_type]
    run_part(ps, pid, lambda: kur(ps))
    return ps.result()

# -*- coding: utf-8 -*-
"""V35/TURBO — ``turbine_design``: ortalama hat, kısmi giriş, çok kademe.

Beklentiler NASA SP-125 örnek 6-11 ve SP-8110/SP-8107 tablolarından;
toleranslar ``test_v35_turbo_capalar.KABUL`` (türbin kodundan önce kilitli).
"""

import json
import math

import pytest

from hrma.analysis import turbine_design as td
from hrma.analysis.turbopump_sizing import M_PER_FT, M_PER_IN, size_turbine
from hrma.constants import G_0, LB_KG, PA_PER_PSI
from tests.test_v35_turbo_capalar import (
    AGENA, BTU_LB_J_KG, HP_W, KABUL, RANKINE_K, SP125_6_11A, SP125_6_11B,
    SP8110_MARK15F, TURBIN_DEBI, TURBINLER, f_to_k, gaz)

FT, IN = M_PER_FT, M_PER_IN


# ===========================================================================
# SP-125 örnek 6-11
# ===========================================================================
def _gaz125():
    g = SP125_6_11A['girdi']
    return {'cp_J_kgK': g['cp_btu'] * BTU_LB_J_KG / RANKINE_K,
            'gamma': g['gamma'],
            'R_J_kgK': g['R_ft'] * FT * G_0 / RANKINE_K}


@pytest.fixture(scope='module')
def a611():
    g = SP125_6_11A['girdi']
    dh = g['dH_btu'] * BTU_LB_J_KG
    r = g['reaksiyon'] / 3.0 * dh
    return dh, td.march_rows(
        _gaz125(), total_temperature_K=g['T0_R'] * RANKINE_K,
        total_pressure_Pa=g['p0_psia'] * PA_PER_PSI,
        pitch_speed_m_s=SP125_6_11A['sonuc']['U_fps'] * FT,
        rows=[{'kind': 'nozzle', 'drop_J_kg': dh * (1 - g['reaksiyon']),
               'exit_angle_deg': g['alfa1_deg']},
              {'kind': 'rotor', 'drop_J_kg': r,
               'exit_angle_deg': g['beta2_deg']},
              {'kind': 'stator', 'drop_J_kg': r,
               'exit_angle_deg': g['alfa3_deg']},
              {'kind': 'rotor', 'drop_J_kg': r,
               'exit_angle_deg': g['beta4_deg']}])


def test_sp125_611a_hiz_ucgenleri(a611):
    dh, res = a611
    b, t = SP125_6_11A['sonuc'], KABUL['SP125_hiz_cap_bagil']
    n1, r1, s, r2 = res['stations']
    for deger, ad in ((n1['exit_velocity_m_s'], 'C1_fps'),
                      (r1['inlet_velocity_m_s'], 'V1_fps'),
                      (r1['exit_velocity_m_s'], 'V2_fps'),
                      (r1['absolute_exit_velocity_m_s'], 'C2_fps'),
                      (s['exit_velocity_m_s'], 'C3_fps'),
                      (r2['exit_velocity_m_s'], 'V4_fps'),
                      (r2['absolute_exit_velocity_m_s'], 'C4_fps')):
        assert deger / FT == pytest.approx(b[ad], rel=t), ad
    a = KABUL['SP125_aci_derece']
    assert r1['inlet_angle_deg'] == pytest.approx(b['beta1_deg'], abs=a)
    assert r2['inlet_angle_deg'] == pytest.approx(b['beta3_deg'], abs=a)
    assert n1['static_temperature_K'] / RANKINE_K == pytest.approx(
        b['T1_R'], rel=t)
    assert r2['static_temperature_K'] / RANKINE_K == pytest.approx(
        b['T4_R'], rel=t)
    assert res['work_J_kg'] / dh == pytest.approx(
        b['eta_nb'], abs=KABUL['SP125_verim_mutlak'])


def test_sp125_611a_kitabin_iki_aritmetik_sapmasi(a611):
    """V3 ve p1 kitapta %1,2-1,4 farklı: fark KİTABIN çarpımındadır.

    Kitabın kendi işlenenleriyle yeniden çarpılan değer alınır:
      p1 = 640·(1 − 337,5/(0,653·1860))^(1,124/0,124)  → 33,5 (kitap 33,94;
           ara değer 0,0523 yerine 0,053 yazılmış)
      C2 = 2866·sin25°/sin35°15'                       → 2098 (kitap 2080)
    ve V3 bu C2'den zincirlenir. Tolerans %1'de kalır.
    """
    _, res = a611
    t = KABUL['SP125_hiz_cap_bagil']
    p1 = 640.0 * (1.0 - 337.5 / (0.653 * 1860.0)) ** (1.124 / 0.124)
    assert res['stations'][0]['static_pressure_Pa'] / PA_PER_PSI == \
        pytest.approx(p1, rel=t)
    c2 = 2866.0 * math.sin(math.radians(25)) / math.sin(math.radians(35.25))
    c3 = math.sqrt((0.89 * c2) ** 2 + 64.4 * 778.0 * 0.92 * 7.18)
    v3 = math.hypot(c3 * math.cos(math.radians(35)) - 890.0,
                    c3 * math.sin(math.radians(35)))
    assert res['stations'][3]['inlet_velocity_m_s'] / FT == \
        pytest.approx(v3, rel=t)
    assert p1 == pytest.approx(SP125_6_11A['sonuc']['p1_psia'], rel=0.015)
    assert v3 == pytest.approx(SP125_6_11A['sonuc']['V3_fps'], rel=0.015)


def test_sp125_611a_nozul_bogazi():
    """Kitap 13,22 in² yazar çünkü 2/(γ+1) = 0,9416'yı 0,94'e yuvarlar;
    17,15'inci kuvvette bu %1,5 eder. Kitabın formülü iki değerle de çarpılır.
    """
    g, b = SP125_6_11A['girdi'], SP125_6_11A['sonuc']

    def kitap(oran):
        return g['mdot_lb_s'] / (g['eps_nt'] * g['p0_psia'] * math.sqrt(
            32.2 * g['gamma'] * oran ** 17.15 / (g['R_ft'] * g['T0_R'])))
    assert kitap(0.94) == pytest.approx(b['Ant_in2'], rel=2e-3)
    a = td.nozzle_throat_area_m2(
        _gaz125(), g['mdot_lb_s'] * LB_KG, g['T0_R'] * RANKINE_K,
        g['p0_psia'] * PA_PER_PSI, area_coefficient=g['eps_nt'])
    assert a / IN ** 2 == pytest.approx(kitap(2.0 / 2.124),
                                        rel=KABUL['SP125_hiz_cap_bagil'])


def test_sp125_611a_cap_optimumdan():
    """U = C1·cosα/4 ve D_m = 29,1 in: tasarım yolu kendisi bulur."""
    g, b = SP125_6_11A['girdi'], SP125_6_11A['sonuc']
    d = td.design_turbine(
        gas=_gaz125(), inlet_total_temperature_K=g['T0_R'] * RANKINE_K,
        inlet_total_pressure_Pa=g['p0_psia'] * PA_PER_PSI,
        exit_static_pressure_Pa=g['pe_psia'] * PA_PER_PSI,
        mass_flow_kg_s=g['mdot_lb_s'] * LB_KG, shaft_speed_rpm=g['rpm'],
        architecture='velocity_compounded', nozzle_angle_deg=g['alfa1_deg'],
        reaction_fraction=g['reaksiyon'],
        reaction_split=(1 / 3, 1 / 3, 1 / 3),
        blade_exit_angles_deg={'rotor': g['beta2_deg'],
                               'stator': g['alfa3_deg'],
                               'rotor_2': g['beta4_deg']})
    assert d['pitch_speed_source'] == 'turbine_optimum'
    assert d['mean_diameter_m'] / IN == pytest.approx(
        b['dm_in'], rel=KABUL['SP125_hiz_cap_bagil'])
    # Kitap nozulu kenar tıkanması 57·0,05/(π·29,1·sin23°) = 0,92; burada
    # genel 0,90 → çıkış boyu birikmiş yuvarlama toleransında kalır.
    assert d['nozzle']['height_m'] / IN == pytest.approx(
        b['hne_in'], rel=0.06)
    assert d['admission']['fraction'] == 1.0


def test_sp125_611b_iki_basinc_kademesi():
    g, b = SP125_6_11A['girdi'], SP125_6_11B
    dh = g['dH_btu'] * BTU_LB_J_KG
    satir = [{'kind': 'nozzle', 'exit_angle_deg': g['alfa1_deg']},
             {'kind': 'rotor', 'exit_angle_deg': b['beta2_deg']}] * 2
    res = td.march_rows(
        _gaz125(), total_temperature_K=g['T0_R'] * RANKINE_K,
        total_pressure_Pa=g['p0_psia'] * PA_PER_PSI,
        pitch_speed_m_s=b['sonuc']['U_fps'] * FT, carryover_ratio=b['rc'],
        rows=[dict(r, drop_J_kg=x * dh)
              for r, x in zip(satir, b['dusus'])])
    s, t = b['sonuc'], KABUL['SP125_hiz_cap_bagil']
    n1, r1, n2, _ = res['stations']
    for deger, ad in ((n1['exit_velocity_m_s'], 'C1_fps'),
                      (r1['inlet_velocity_m_s'], 'V1_fps'),
                      (r1['exit_velocity_m_s'], 'V2_fps'),
                      (r1['absolute_exit_velocity_m_s'], 'C2_fps'),
                      (n2['exit_velocity_m_s'], 'C3_fps')):
        assert deger / FT == pytest.approx(s[ad], rel=t), ad
    assert res['work_J_kg'] / dh == pytest.approx(
        s['eta_nb'], abs=KABUL['SP125_verim_mutlak'])


# ===========================================================================
# J-2 yakıt türbini (Mark 15-F) — SP-8110 Tablo VII/VIII
# ===========================================================================
def _mark15f(**kw):
    g = SP8110_MARK15F['girdi']
    r = g['R_ft'] * FT * G_0 / RANKINE_K
    gm = g['gamma']
    return td.design_turbine(
        gas={'cp_J_kgK': gm * r / (gm - 1.0), 'gamma': gm, 'R_J_kgK': r},
        inlet_total_temperature_K=g['T0_R'] * RANKINE_K,
        inlet_total_pressure_Pa=g['p0_psia'] * PA_PER_PSI,
        exit_static_pressure_Pa=g['p_cikis_psia'] * PA_PER_PSI,
        mass_flow_kg_s=g['mdot_lb_s'] * LB_KG, shaft_speed_rpm=g['rpm'],
        architecture='velocity_compounded', pitch_speed_m_s=g['U_fps'] * FT,
        nozzle_angle_deg=g['alfa1_deg'],
        blade_exit_angles_deg={'rotor': g['beta2_deg'],
                               'stator': g['alfa3_deg'],
                               'rotor_2': g['beta4_deg']}, **kw)


def test_mark15f_bogaz_kanat_boylari_ve_verim():
    """Donanım çapası; tamamen KÖR DEĞİL, bağımlı yanları:

    * Kısmi giriş kuralının alt boyu (0,420 in) BU türbinden alındı; model
      nozul boyu 0,420'ye kırpılınca eşitlik totolojidir. Bu yüzden burada
      ε'dan bağımsız tam giriş boyları (ε·h, süreklilikten) kıyaslanır.
    * %10 reaksiyon varsayılanı SP-8110 §3.2.3.1'dendir ama reaksiyonsuz
      koşunun ikinci rotorda kaldığı görüldükten SONRA alındı.
    * Kenar katsayısı 0,90 aynı tablodandır. Kanat açıları donanımındır.
    """
    d, b = _mark15f(), SP8110_MARK15F['sonuc']
    eps = d['admission']['fraction']
    assert d['nozzle']['throat_area_m2'] / IN ** 2 == pytest.approx(
        b['bogaz_in2'], rel=KABUL['T15F_bogaz_bagil'])
    h = [eps * r['height_exit_m'] / IN for r in d['rows']]
    assert h[0] == pytest.approx(
        d['admission']['full_admission_height_m'] / IN, rel=1e-9)
    for deger, ad in zip(h, ('h_nozul_in', 'h_rotor1_in',
                             'h_stator_cikis_in', 'h_rotor2_in')):
        assert deger == pytest.approx(
            b[ad], rel=KABUL['T15F_kanat_boyu_bagil']), ad
    yayim = 100.0 * b['is_btu_lb'] * BTU_LB_J_KG / d['isentropic_work_J_kg']
    assert abs(100.0 * d['efficiency']['diagram'] - yayim) <= \
        KABUL['T15F_diyagram_verimi_puan']
    assert d['power']['available_shaft_power_W'] / HP_W == pytest.approx(
        b['guc_hp'], rel=KABUL['T_guc_bagil'])
    # SP-8110 s. 86: nozul çıkışı 123 psia
    assert d['stations'][0]['static_pressure_Pa'] / PA_PER_PSI == \
        pytest.approx(b['p1_psia'], rel=0.02)


@pytest.mark.xfail(strict=True, reason=(
    'B1 §1.4 T3 "reaksiyon 0" ile ±%20 kilidi TUTMADI: ikinci rotor boyu '
    '1,076 in ⟷ yayım 0,880 (+%22,3). KÖK (C8): varsayım donanıma aykırı; '
    'Tablo VII reaksiyonu %11,6 verir ve onunla −%7,2 '
    '(test_v310_turbo_onarim). Varsayılan %10 (SP-8110 §3.2.3.1).'))
def test_mark15f_sifir_reaksiyonla_ikinci_rotor():
    d = _mark15f(reaction_fraction=0.0)
    assert d['rows'][3]['height_exit_m'] / IN == pytest.approx(
        SP8110_MARK15F['sonuc']['h_rotor2_in'],
        rel=KABUL['T15F_kanat_boyu_bagil'])


# ===========================================================================
# SP-8110 Tablo I / SP-8107 Tablo III
# ===========================================================================
def _tablo(ad, mdot=1.0, t_f=None, p=None, pr=None):
    arch, n, _, rpm, _, gz, u, t0, p0, pr0, _, _ = TURBINLER[ad]
    t0, p0, pr0 = t_f or t0, p or p0, pr or pr0
    return td.design_turbine(
        gas=gaz(gz, t0), inlet_total_temperature_K=f_to_k(t0),
        inlet_total_pressure_Pa=p0 * PA_PER_PSI,
        exit_static_pressure_Pa=p0 / pr0 * PA_PER_PSI, mass_flow_kg_s=mdot,
        shaft_speed_rpm=rpm, architecture=arch, stage_count=n,
        pitch_speed_m_s=u * FT)


def _satirlar(sapan, neden):
    return [pytest.param(a, marks=pytest.mark.xfail(strict=True,
                                                    reason=neden))
            if a in sapan else a for a in sorted(TURBINLER)]


@pytest.mark.parametrize('ad', _satirlar(('mark3_h1',), (
    '±%15 kilidi TUTMADI: Mark 3 U/C0 modelde 0,509, yayım 0,42 (+%21). KÖK '
    '(C8): VERİ. Tablonun kendi U, güç, debi ve verimi C0 = 3582 ft/s verir; '
    '0,42 ise 4343 ft/s ister ve enerji dengesi −%31 kapanmaz '
    '(test_v310_turbo_onarim).')))
def test_tablo_i_hiz_orani(ad):
    assert _tablo(ad)['velocity_ratio_sp8110'] == pytest.approx(
        TURBINLER[ad][10], rel=KABUL['T_hiz_orani_bagil'])


@pytest.mark.parametrize('ad', _satirlar(('mark4_atlas',), (
    '±10 puan kilidi TUTMADI: Mark 4 η modelde %69, yayım %46,3 (+23 puan). '
    'KÖK (C8): yayım kendi içinde tutarlı (enerji dengesi %50,0) ve SP-8107 '
    's. 87 deneyde verimin tasarımın altında çıktığını yazar; küçük türbin '
    'kaybı modelde yok, uç boşluğu (SP-8110 Şekil 29) yalnız ~1 puan.')))
def test_tablo_i_verim(ad):
    """Tam girişli toplam-statik verim, varsayılan katsayılarla."""
    e = _tablo(ad)['efficiency']
    assert abs(100.0 * e['diagram'] * e['machine'] - TURBINLER[ad][11]) <= \
        KABUL['T_verim_puan']


@pytest.mark.parametrize('ad', [
    pytest.param(a, marks=pytest.mark.xfail(strict=True, reason=(
        '±%20 kilidi TUTMADI: J-2 ox türbini gücü ~%29 az. KÖK (C8): VERİ. '
        'Tablonun gücü kendi debi, basınç oranı ve veriminden %28 fazla; '
        'debi 5,0 değil ~6,4 lb/s olmalı (yakıt türbini 7,0, seri bağlı).')))
    if a == 'mark15o_j2' else a for a in sorted(TURBIN_DEBI)])
def test_guc_sp8107(ad):
    m, t_f, p, pr, hp = TURBIN_DEBI[ad]
    d = _tablo(ad, mdot=m * LB_KG, t_f=t_f, p=p, pr=pr)
    assert d['power']['available_shaft_power_W'] / HP_W == pytest.approx(
        hp, rel=KABUL['T_guc_bagil'])


def test_agena_kismi_giris():
    """Tek kısmi girişli uçuş türbini kısmi, F-1 tam girişli çıkar.

    KÖR DEĞİL: kural bu iki türbine bakılarak kuruldu (capalar notu).
    """
    a = AGENA
    d = td.design_turbine(
        gas=gaz('n2o4_a50', a['t_f']),
        inlet_total_temperature_K=f_to_k(a['t_f']),
        inlet_total_pressure_Pa=a['p_psia'] * PA_PER_PSI,
        exit_static_pressure_Pa=a['p_psia'] / a['pr'] * PA_PER_PSI,
        mass_flow_kg_s=a['mdot_lb_s'] * LB_KG, shaft_speed_rpm=a['rpm'],
        architecture='pressure_compounded', pitch_speed_m_s=a['u_fps'] * FT)
    assert d['admission']['type'] == 'partial'
    assert _tablo('mark10_f1', mdot=171.8 * LB_KG)['admission'][
        'type'] == 'full'


# ===========================================================================
# İç tutarlılık
# ===========================================================================
GAZ = {'cp_J_kgK': 3064.9054, 'gamma': 1.2672363, 'molecular_weight':
       12.864094}
#: "Example Liquid LOX-RP1 25kN" çevrim çözümü (türbin mili)
ORNEK = dict(gas=GAZ, inlet_total_temperature_K=900.0,
             inlet_total_pressure_Pa=63.26659755e5,
             exit_static_pressure_Pa=15.81664939e5,
             mass_flow_kg_s=0.20807664516737, required_power_W=94570.0225,
             cycle_efficiency=0.65)
N_OX, N_YAKIT = 14237.508, 83097.489


@pytest.mark.parametrize('arch, n', [('pressure_compounded', 1),
                                     ('pressure_compounded', 2),
                                     ('pressure_compounded', 3),
                                     ('velocity_compounded', 1)])
def test_enerji_basinc_ve_sureklilik(arch, n):
    d = td.design_turbine(architecture=arch, stage_count=n,
                          shaft_speed_rpm=N_YAKIT, **ORNEK)
    cp = GAZ['cp_J_kgK']
    # toplam entalpi: iş = h0_giriş − h0_çıkış
    w = sum(s.get('work_J_kg', 0.0) for s in d['stations'])
    ex = d['exit']
    h0 = cp * ex['static_temperature_K'] + ex['absolute_velocity_m_s'] ** 2 / 2
    assert cp * 900.0 - h0 == pytest.approx(w, rel=1e-12)
    assert ex['static_pressure_Pa'] == pytest.approx(
        ORNEK['exit_static_pressure_Pa'], rel=1e-9)
    # π·D·N/60 = U
    assert math.pi * d['mean_diameter_m'] * N_YAKIT / 60.0 == pytest.approx(
        d['pitch_speed_m_s'], rel=1e-12)
    # ε·h = tam giriş boyu
    a = d['admission']
    assert a['fraction'] * d['nozzle']['height_m'] == pytest.approx(
        a['full_admission_height_m'], rel=1e-12)
    if arch == 'pressure_compounded':
        isler = [s['work_J_kg'] for s in d['stations'] if 'work_J_kg' in s]
        assert max(isler) == pytest.approx(min(isler), rel=1e-9)
    # rotor ve komşu nozul sayıları aralarında asal [SP-125 s. 243]
    z = [r['count'] for r in d['rows']]
    assert all(math.gcd(a, b) == 1 for a, b in zip(z, z[1:]))
    json.dumps(d, allow_nan=False)


def test_optimum_hiz_orani_gercekten_tepe():
    d = td.design_turbine(architecture='pressure_compounded',
                          shaft_speed_rpm=N_YAKIT,
                          pitch_speed_limit_m_s=2000.0, **ORNEK)
    u = d['pitch_speed_m_s']
    c1 = d['stations'][0]['exit_velocity_m_s']
    assert u == pytest.approx(c1 * math.cos(math.radians(20.0)) / 2, rel=1e-9)
    for k in (0.9, 1.1):
        e = td.design_turbine(architecture='pressure_compounded',
                              shaft_speed_rpm=N_YAKIT, pitch_speed_m_s=k * u,
                              pitch_speed_limit_m_s=2000.0, **ORNEK)
        assert e['efficiency']['diagram'] < d['efficiency']['diagram']


def test_size_turbine_ile_ayni_fiskirma_hizi():
    """Mevcut modülle C0 aynı; çap farkı yalnız k_n (C1 ⟷ C0) kadardır."""
    dh = ORNEK['required_power_W'] / ORNEK['mass_flow_kg_s'] / 0.65
    m = size_turbine(shaft_speed_rpm=N_YAKIT, ideal_specific_work_J_kg=dh)
    d = td.design_turbine(architecture='pressure_compounded', stage_count=2,
                          shaft_speed_rpm=N_YAKIT, **ORNEK)
    assert m['stage_count'] == 2
    assert d['spouting_velocity_m_s'] == pytest.approx(
        m['spouting_velocity_m_s'], rel=1e-6)
    assert d['mean_diameter_m'] == pytest.approx(m['mean_diameter_m'],
                                                 rel=0.05)


# ===========================================================================
# Sıvı örneğin bugünkü uyarısı: "tek kademe işi %11,7 eksik"
# ===========================================================================
def test_sivi_ornek_tek_kademe_uyarisi():
    """Uyarının sayısı yeniden türer; anlamı "yapılamaz" DEĞİLDİR.

    Uyarı, tek kademenin U = 500 m/s'de ve U/C0 = 0,45'te alabileceği ideal
    işi (617 kJ/kg) gereken 699 kJ/kg ile kıyaslar. Aynı kademe 500 m/s'de
    U/C0 = 0,42 ile ÇALIŞIR; SP-8110 §3.1.4 tek sıralı aksiyonun en iyi
    aralığını 0,30-0,40 verir ve diyagram verimi optimumun %1 altındadır.
    """
    c0 = td.gas_state(GAZ, 900.0, ORNEK['inlet_total_pressure_Pa'],
                      ORNEK['exit_static_pressure_Pa'])[
                          'spouting_velocity_m_s']
    dh = c0 ** 2 / 2
    assert (500.0 / 0.45) ** 2 / 2 / dh - 1 == pytest.approx(-0.117,
                                                             abs=5e-4)
    bir = td.design_turbine(architecture='pressure_compounded',
                            shaft_speed_rpm=N_YAKIT,
                            pitch_speed_limit_m_s=500.0, **ORNEK)
    opt = td.design_turbine(architecture='pressure_compounded',
                            shaft_speed_rpm=N_YAKIT,
                            pitch_speed_limit_m_s=2000.0, **ORNEK)
    assert bir['pitch_speed_source'] == 'turbine_structural_limit'
    assert (opt['efficiency']['diagram'] - bir['efficiency']['diagram']
            ) < 0.01
    # Asıl kısıt debidir: %12 giriş yayında bile kanat 5 mm'nin altında ve
    # ortalama hat verimi çevrimin 0,65'ine yetmiyor.
    assert bir['admission']['fraction'] == td.ADMISSION_MIN_PUBLISHED
    assert bir['nozzle']['height_m'] < 5e-3
    assert bir['power']['status'] == 'insufficient'


def test_sivi_ornek_mil_secimi():
    """Türbin ox milinde 0,78 mm, yakıt milinde 4,5 mm nozul verir (T2/R0)."""
    ox, ya = (td.compare_architectures(shaft_speed_rpm=n, **ORNEK)
              for n in (N_OX, N_YAKIT))
    assert ox['recommended']['stage_count'] == 1
    h = [c['candidates'][0]['nozzle_height_m'] for c in (ox, ya)]
    assert h[0] < 1e-3 < h[1]
    assert ox['candidates'][0]['mean_diameter_m'] > 0.5
    # kademe eklemek diyagram verimini artırır, güç açığını kapatır
    e = [c['diagram_efficiency'] for c in ya['candidates']
         if c['architecture'] == 'pressure_compounded']
    assert e == sorted(e)


# ===========================================================================
# Kısmi giriş ve eğriler
# ===========================================================================
def test_kismi_giris_carpanlari():
    f = td.partial_admission_factors
    tam = f(1.0, 0.3, 0.004, 0.2, 0.89)
    assert tam['stenning_factor'] == 1.0 and tam['measured_factor'] == 1.0
    # Şekil 20 noktaları: U/C0 0,378, ε 0,12 → 56,4/67,7
    assert f(0.12, 0.378, 0.004, 0.04, 0.89)['measured_factor'] == \
        pytest.approx(56.4 / 67.7, rel=1e-9)
    # Stenning: K = 0,89, p/f = 0,1
    assert f(0.5, 0.3, 0.01, 0.1, 0.89)['stenning_factor'] == pytest.approx(
        (1 + 0.89 * (1 - 0.1 / 3)) / 1.89, rel=1e-12)
    d = [f(e, 0.35, 0.004, 0.1, 0.89)['measured_factor']
         for e in (0.12, 0.31, 0.51, 0.8, 1.0)]
    assert d == sorted(d)
    assert f(0.05, 0.3, 0.004, 0.02, 0.89)['measured_factor_status'] == \
        'held_at_data_edge'


def test_sekil13_egrisi_disinda_deger_yok():
    assert td.efficiency_at_velocity_ratio(0.9, 1)['efficiency'] is None
    e = td.efficiency_at_velocity_ratio(0.43, 1)
    assert e['efficiency'] == pytest.approx(0.80)


@pytest.mark.parametrize('oran, mimari', [
    (0.40, 'pressure_compounded'), (0.25, 'velocity_compounded'),
    (0.12, 'velocity_compounded'), (0.50, 'pressure_compounded')])
def test_kademe_onerisi(oran, mimari):
    assert td.recommend_staging(oran * 1000.0, 1000.0)[
        'architecture'] == mimari


@pytest.mark.parametrize('kw, alan', [
    ({'architecture': 'radial'}, 'architecture'),
    ({'architecture': 'velocity_compounded', 'stage_count': 2},
     'stage_count'),
    ({'stage_count': 4}, 'stage_count'),
    ({'mass_flow_kg_s': 0}, 'mass_flow_kg_s'),
    ({'exit_static_pressure_Pa': 7e6}, 'exit_static_pressure_Pa'),
    ({'nozzle_angle_deg': 60}, 'nozzle_angle_deg'),
    ({'reaction_fraction': 0.4}, 'reaction_fraction'),
    ({'reaction_split': (0, 0.5, 0.5)}, 'reaction_split'),
    ({'blade_exit_angles_deg': {'rotar': 20}}, 'rotar'),
    ({'gas': {'cp_J_kgK': 3000.0, 'gamma': 1.27}}, 'molecular_weight'),
    ({'gas': {'cp_J_kgK': 1000.0, 'gamma': 1.27, 'molecular_weight': 12.9}},
     'inconsistent'),
    ({'gas': None}, 'gas'),
    ({'pitch_speed_m_s': 1500.0}, 'no work'),
])
def test_adli_ret(kw, alan):
    girdi = dict(ORNEK, architecture='pressure_compounded',
                 shaft_speed_rpm=N_YAKIT)
    girdi.update(kw)
    with pytest.raises(ValueError, match=alan):
        td.design_turbine(**girdi)

# -*- coding: utf-8 -*-
"""V35/TURBO — yayımlanmış turbopompa verisi ve KABUL ÖLÇÜTLERİ (kilit).

Bu dosya, ürün kodu YAZILMADAN ÖNCE commit'lendi. İçinde iki şey var:

1. ``KABUL``: kabul ölçütleri. ``B1`` etiketliler
   ``docs/tasarim/kapsam-turbo/B1_tasarim.md`` §3'teki kilitli
   toleranslardır (aynen). ``YENI`` etiketliler bu kulvarda eklendi. Tutmayan
   ölçütün toleransı GEVŞETİLMEZ; sapma ilgili testte adıyla yazılır
   (``xfail(strict=True)`` + ölçülen sayı).
2. Yayımlanmış sayılar. Hepsi taranmış sayfa GÖRÜNTÜSÜNDEN okundu (OCR metni
   değil); sayfa numaraları basılı sayfadır.

DÜRÜSTLÜK NOTU — ölçüt yazılırken elle ön hesabı YAPILMIŞ iki satır var:
J-2 oksitleyici ve J-2 hidrojen indüserlerinin Brumfield optimum akış
katsayısı (0,101 ve 0,074). Bu iki satır ``ON_HESAP_GORULDU`` kümesindedir;
"sonucu görmeden" iddiası onlar için geçerli değildir. SP-8107 eş. (10)'un
yatak çapları da elle denendi; bu yüzden o kıyas ölçüt değil BİLGİ satırıdır.

Veri burada durur, çünkü ``data/validation/`` bu kulvarın dosya listesinde
değil ve ``docs/`` yayın dalına gitmiyor (docs'suz ağaçta atlanan test
yeşil sayılmaz).
"""

import math

import pytest

from hrma.analysis.turbopump_sizing import M_PER_IN, M_PER_FT, specific_speed_us
from hrma.constants import G_0, LB_KG, PA_PER_PSI

HP_W = 550.0 * M_PER_FT * LB_KG * G_0   # 1 hp = 550 ft·lbf/s (tanım)
BTU_LB_J_KG = 2326.0                        # 1 Btu(IT)/lbm = 2326 J/kg (tanım)
RANKINE_K = 5.0 / 9.0


def f_to_k(t_f):
    return (t_f + 459.67) * RANKINE_K


# ===========================================================================
# KABUL ÖLÇÜTLERİ
# ===========================================================================
KABUL = {
    # --- B1 §3 kilitleri (aynen) ------------------------------------------
    'P2_b2_bagil': 0.25,          # B1: RL10A-3-3A b2 (0,23/0,22/0,251 in)
    'P3_z_band': (5, 12),         # B1: çapa yok, yalnız band
    'I1_dt_bagil': 0.20,          # B1: yayımlanmış indüser çapı bulunursa
    'R1_disk_bagil': 1.0e-3,      # B1: kapalı form ⟷ sayısal (ağ yakınsaması)
    'R5_kritik_devir_bagil': 0.35,  # B1: RL10 65 000 / 40 000 rpm (mertebe)
    'GRAFIK_fark': 0.0,           # B1: grafik sayısı = yanıt alanı
    # --- YENİ (bu kulvar; koşumdan önce) ----------------------------------
    # SP-125 örnek hesapları el hesabıdır, ara değerler 3-4 anlamlı haneye
    # yuvarlanmış: hız/çap %1, açı 0,5°, birikmiş yuvarlamalı kanat boyu %3.
    'SP125_hiz_cap_bagil': 0.01,
    'SP125_aci_derece': 0.5,
    'SP125_kanat_boyu_bagil': 0.03,
    'SP125_verim_mutlak': 0.01,
    # φ ∝ D^-3: çapta ±%20 kilidi φ'de çok geniş; ±%25 daha sıkıdır.
    'I1_phi_bagil': 0.25,
    # SP-8110 Tablo I hız oranı iki haneli (0,11 satırında yuvarlama ±%4,5),
    # gaz özelliği Tablo III'ten ara değerle: ±%15.
    'T_hiz_orani_bagil': 0.15,
    # SP-8110 Şekil 14 donanım noktaları Şekil 13 eğrisinin ±10 puanında.
    'T_verim_puan': 10.0,
    # mil gücü: verim (±10 puan / ~60) + debi/gaz verisi yuvarlaması.
    'T_guc_bagil': 0.20,
    # --- KİLİT 2 (türbin kodu yazılmadan önce eklendi) --------------------
    # J-2 yakıt türbini Mark 15-F gaz yolu (SP-8110 Tablo VII/VIII): boğaz
    # alanı tek boyutlu tıkanmış akış + bir katsayıdır → ±%5; kanat boyları
    # dört sıra boyunca birikir → ±%20; diyagram verimi ±10 puan.
    'T15F_bogaz_bagil': 0.05,
    'T15F_kanat_boyu_bagil': 0.20,
    'T15F_diyagram_verimi_puan': 10.0,
    # analitik kimlikler
    'ANALITIK_mil_bagil': 1.0e-3,
    'ANALITIK_volut_bagil': 1.0e-9,
}

ON_HESAP_GORULDU = ('j2_ox', 'j2_lh2_f')

# ===========================================================================
# NASA SP-8109 (1973) Tablo I, s. 26 — çark geometrisi + SP-8107 (1974)
# Tablo II, s. 4 — çalışma noktası (gpm, ft, rpm, %). 'varyant': iki tablonun
# motor adı birebir aynı mı.
# ===========================================================================
POMPALAR = {
    # ad: (N rpm, Q gpm, H ft/kademe, D2 in, b2 in, beta2 deg, z, eta, varyant)
    'f1_ox': (5488, 25200, 3097, 19.5, 2.70, 25.0, 6, 0.746, 'ayni'),
    'f1_rp1': (5488, 15250, 5168, 23.4, 1.70, 25.0, 6, 0.726, 'ayni'),
    'h1_rp1': (6680, 2130, 2719, 14.25, 0.85, 25.0, 10, 0.718, 'ayni'),
    'j2_ox': (8753, 2920, 2185, 10.2, 0.74, 25.0, 6, 0.800, 'ayni'),
    'lr87aj3_ox': (7949, 2600, 1510, 9.87, 0.94, 22.5, 8, None, 'ayni'),
    'lr87aj3_rp1': (8780, 1630, 2881, 10.99, 0.67, 22.5, 8, None, 'ayni'),
    'lr91aj3_ox': (8945, 1100, 1613, 8.33, 0.64, 22.5, 8, None, 'ayni'),
    'lr91aj3_rp1': (25207, 659, 3024, 4.35, 0.40, 22.5, 6, None, 'ayni'),
    # Çark -AJ-5 (Tablo I), çalışma noktası YLR..-AJ-7 (Tablo II): yakın
    # varyant. Kalibrasyona GİRMEZ, bağımsız sınama satırıdır.
    'lr87aj5_ox': (8382, 2700, 1740, 9.42, 1.00, 28.0, 9, 0.680, 'yakin'),
    'lr87aj5_a50': (9209, 2180, 3381, 10.75, 0.74, 35.0, 12, 0.680, 'yakin'),
    'lr91aj5_ox': (8405, 1010, 1713, 8.75, 0.53, 35.0, 12, 0.674, 'yakin'),
    'lr91aj5_a50': (23685, 904, 2981, 4.93, 0.44, 28.0, 8, 0.571, 'yakin'),
}

# RL10A-3-3(A): b2 NASA TM-107318, çalışma noktası PWA FR-1769 Tablo V-I
# (MR 5,0). Kaynak kayıtları data/validation/turbopump_rl10a33*.json — test
# oradan okur, burada tekrar yazılmaz.

# ===========================================================================
# NASA SP-8052 (1971) Tablo I, s. 4 — altı indüser (suda, %10 baş düşüşü)
# ===========================================================================
INDUSERLER = {
    # ad: (phi, psi, beta_uc deg, Ss, nu, kanat, bas tipi)
    'thor_ox': (0.116, 0.075, 14.15, 28500, 0.31, 4, 'low'),
    'j2_ox': (0.109, 0.11, 9.75, 34300, 0.20, 3, 'low'),
    'x8_ox': (0.106, 0.10, 9.8, 31200, 0.23, 3, 'low'),
    'x8_ox_ortulu': (0.05, 0.063, 5.0, 58000, 0.19, 2, 'low'),
    'j2_lh2_e': (0.0942, 0.21, 7.9, 43200, 0.42, 4, 'high'),
    'j2_lh2_f': (0.0735, 0.20, 7.35, 44200, 0.38, 4, 'high'),
}
# SP-8107 s. 52 (metin): J-2 hidrojen indüseri giriş çapı 7,25 → 7,8 in,
# φ 0,095 → 0,073. Debi ve devir SP-8107 Tablo II (8530 gpm, 27 130 rpm).
J2_LH2_INDUSER = {'speed_rpm': 27130.0, 'flow_gpm': 8530.0,
                  'dt_in': 7.8, 'dt_ilk_in': 7.25}

# ===========================================================================
# NASA SP-8110 (1974) Tablo I, s. 10 — türbinler; Tablo III, s. 16 — gaz
# ===========================================================================
TURBINLER = {
    # ad: (mimari, kademe, hp, rpm, D_m in, gaz, U ft/s, T °F, p psia, PR,
    #      U/C0, eta %)
    'mark3_h1': ('pressure_compounded', 2, 4007, 32800, 9.00, 'lox_rp1',
                 1290, 1200, 600, 17.7, 0.42, 62.5),
    'mark4_atlas': ('pressure_compounded', 2, 1680, 38000, 6.00, 'lox_rp1',
                    995, 1075, 760, 25.0, 0.39, 46.3),
    'mark6_e1': ('velocity_compounded', 1, 14860, 8900, 22.06, 'lox_rp1',
                 857, 1400, 650, 25.0, 0.20, 62.0),
    'mark10_f1': ('velocity_compounded', 1, 54359, 5490, 34.90, 'lox_rp1',
                  840, 1550, 929, 16.3, 0.20, 60.5),
    'mark14_h2': ('velocity_compounded', 1, 7650, 14300, 16.07, 'lox_rp1',
                  1000, 1700, 525, 11.5, 0.21, 58.9),
    'mark15o_j2': ('velocity_compounded', 1, 2604, 8650, 15.50, 'lox_lh2',
                   585, 740, 62, 3.16, 0.11, 48.4),
    'mark15f_j2': ('velocity_compounded', 1, 8749, 26052, 12.50, 'lox_lh2',
                   1448, 1200, 620, 6.35, 0.18, 60.1),
    'm1_ox': ('velocity_compounded', 1, 24665, 3530, 33.0, 'lox_lh2',
              508, 763, 194, 1.62, 0.13, 54.0),
    'm1_lh2': ('velocity_compounded', 1, 74138, 12961, 23.18, 'lox_lh2',
               1310, 1000, 904, 3.87, 0.19, 65.0),
}
# Agena LR81-BA-11: TEK kısmi girişli satır. Gazı (IRFNA/UDMH) Tablo III'te
# yok → en yakın yayımlanmış gaz N2O4/50-50 (1700 °F satırı) kullanılır; bu
# bir YAKLAŞIKTIR, yalnız "giriş kesri < 1" nitel hükmü sınanır.
AGENA = {'hp': 365.0, 'rpm': 24800.0, 'dm_in': 7.89, 'u_fps': 855.0,
         't_f': 1400.0, 'p_psia': 475.0, 'pr': 37.7, 'u_c0': 0.18,
         'eta_pct': 41.0, 'mdot_lb_s': 1.58}
# Türbin debileri SP-8107 Tablo III, s. 5 (lbm/s) — mil gücü kıyası için.
TURBIN_DEBI = {'mark10_f1': (171.8, 1450.0, 920.0, 16.4, 52900.0),
               'mark15f_j2': (7.0, 1200.0, 657.0, 7.3, 7977.0),
               'mark15o_j2': (5.0, 760.0, 89.5, 2.5, 2358.0),
               'mark3_h1': (18.0, 1200.0, 622.0, 17.7, 4141.0)}

# J-2 yakıt türbini (Mark 15-F) tasarım sayfaları: NASA SP-8110 Tablo VII
# (s. 86), Tablo VIII (s. 87), Şekil 54 (s. 88). Uzunluk in, hız ft/s.
SP8110_MARK15F = {
    'girdi': {'mdot_lb_s': 6.22, 'rpm': 26100.0, 'T0_R': 1660.0,
              'p0_psia': 580.8, 'p_cikis_psia': 100.18, 'R_ft': 397.0,
              'gamma': 1.370, 'U_fps': 1424.0,
              'alfa1_deg': 13.5, 'beta2_deg': 18.0, 'alfa3_deg': 19.0,
              'beta4_deg': 23.9},
    'sonuc': {'bogaz_in2': 2.348, 'dm_in': 12.5, 'C1_fps': 7075.0,
              'W2_fps': 4570.0, 'C3_fps': 3298.0, 'W4_fps': 2296.0,
              'p1_psia': 123.0,
              'h_nozul_in': 0.420, 'h_rotor1_in': 0.530,
              'h_stator_cikis_in': 0.770, 'h_rotor2_in': 0.880,
              'z': (43, 97, 115, 93),
              # kanat işi 351+207+136+79 Btu/lbm; ilk nozul + sıralar
              'is_btu_lb': 773.0, 'guc_hp': 5900.0},
}
# KISMİ GİRİŞ KURALI KÖR DEĞİL: Agena ve Mark 15-F nozul boyları (0,31 ve
# 0,42 in) kural seçilmeden elle hesaplandı/okundu; "Agena ε < 1, J-2 ve F-1
# ε = 1" bu yüzden kabul ölçütü değil, kuralın kalibrasyon noktasıdır.

GAZLAR = {
    # (T °F, gamma, cp Btu/lbm-R, R ft-lbf/lbm-R)
    'lox_rp1': [(1100, 1.097, 0.635, 44), (1300, 1.115, 0.648, 52),
                (1500, 1.132, 0.656, 59), (1600, 1.140, 0.660, 63),
                (1700, 1.148, 0.662, 67)],
    'lox_lh2': [(1000, 1.374, 1.998, 423), (1200, 1.364, 1.910, 396),
                (1500, 1.348, 1.802, 362), (1700, 1.337, 1.738, 341),
                (1900, 1.326, 1.687, 323)],
    'n2o4_a50': [(1700, 1.248, 0.726, 112), (1750, 1.249, 0.719, 111),
                 (1800, 1.254, 0.708, 111), (1850, 1.260, 0.694, 111)],
}


def gaz(ad, t_f):
    """Tablo III'ten doğrusal ara değer; tablo dışında EN YAKIN uç satır."""
    t = GAZLAR[ad]
    if t_f <= t[0][0]:
        g, cp, r = t[0][1:]
    elif t_f >= t[-1][0]:
        g, cp, r = t[-1][1:]
    else:
        for a, b in zip(t, t[1:]):
            if a[0] <= t_f <= b[0]:
                w = (t_f - a[0]) / (b[0] - a[0])
                g, cp, r = (a[i] + w * (b[i] - a[i]) for i in (1, 2, 3))
                break
    return {'gamma': g, 'cp_J_kgK': cp * BTU_LB_J_KG / RANKINE_K,
            'R_J_kgK': r * M_PER_FT * G_0 / RANKINE_K}


# ===========================================================================
# NASA SP-125 (Huzel & Huang) örnek hesapları — A-1 kademesi
# ===========================================================================
SP125_6_7 = {   # s. 215-219: oksitleyici pompası indüseri + çarkı
    'girdi': {'flow_gpm': 12420.0, 'head_ft': 2930.0, 'speed_rpm': 7000.0,
              'npsh_c_ft': 58.0, 'nss_imp': 11000.0, 'psi': 0.46,
              'psi_ind': 0.06, 'rd': 0.3, 'l_over_dt': 0.4,
              'uc_koni_deg': 7.0, 'gobek_koni_deg': 14.0,
              'theta_0t_deg': 9.0, 'theta_1_deg': 14.5, 'z_ind': 3,
              'kacak_ind': 0.032, 'kacak_cark': 0.035,
              'beta2_deg': 24.0, 'eps1': 0.82, 'eps2': 0.88, 'ev': 0.74,
              'volut_kaybi': 0.19},
    'induser': {'dH_ft': 235.0, 'dt_in': 11.62, 'L_in': 4.65,
                'd0t_in': 12.19, 'd1t_in': 11.05, 'd0h_in': 2.33,
                'd1h_in': 4.65, 'q_gpm': 13040.0, 'cm0_fps': 37.2,
                'cm1_fps': 53.1, 'cu1_fps': 29.2, 'u1_fps': 258.5,
                'phi': 0.0998, 'theta_0h_deg': 39.667,
                'theta_1t_deg': 11.2, 'theta_1h_deg': 25.217,
                'katilik': 2.18, 'kiris_in': 26.57},
    'cark': {'dH_imp_ft': 3252.0, 'q_gpm': 12855.0, 'u2_fps': 453.0,
             'd2_in': 14.8, 'cu2_fps': 248.0, 'cm2_fps': 52.5,
             'alfa2_deg': 11.967, 'beta2_akis_deg': 14.367,
             'b1_in': 3.56, 'b2_in': 1.91, 'phi2': 0.116, 'z': 8},
}
SP125_6_8 = {   # s. 222: çift salyangoz + koni difüzör
    'kv': 0.337, 'c3_fps': 146.0, 'a180_in2': 13.68, 'av_in2': 27.36,
    'rt_in': 7.77, 'b3_in': 3.34, 'd_giris_in': 6.25, 'L_in': 10.0,
    'tam_aci_deg': 10.0, 'd_cikis_in': 8.0}
SP125_6_11A = {  # s. 248-255: tek kademe, iki sıralı hız bileşik türbin
    'girdi': {'cp_btu': 0.653, 'gamma': 1.124, 'R_ft': 53.6,
              'T0_R': 1860.0, 'p0_psia': 640.0, 'pe_psia': 27.0,
              'dH_btu': 359.0, 'mdot_lb_s': 92.0, 'rpm': 7000.0,
              'kn': 0.96, 'kb': 0.89, 'eps_nt': 0.97, 'eps_ne': 0.95,
              'eps_b': 0.95, 'reaksiyon': 0.06, 'alfa1_deg': 25.0,
              'beta2_deg': 25.0, 'alfa3_deg': 35.0, 'beta4_deg': 44.0,
              'kiris_in': 1.4, 'zn': 57, 't_in': 0.05,
              'katilik': (1.82, 1.94, 1.67)},
    'sonuc': {'C1_fps': 3940.0, 'U_fps': 890.0, 'dm_in': 29.1,
              'beta1_deg': 31.883, 'V1_fps': 3156.0, 'V2_fps': 2866.0,
              'C2_fps': 2080.0, 'C3_fps': 1938.0, 'beta3_deg': 57.933,
              'V3_fps': 1312.0, 'V4_fps': 1306.0, 'C4_fps': 908.0,
              'p1_psia': 33.94, 'T1_R': 1385.0, 'T4_R': 1457.0,
              'Ant_in2': 13.22, 'Ane_in2': 53.75, 'hne_in': 1.64,
              'eta_nb': 0.683},
}
SP125_6_11B = {  # s. 255-257: iki kademe, basınç bileşik türbin
    'dusus': (0.50, 0.03, 0.44, 0.03), 'rc': 0.91, 'beta2_deg': 38.0,
    'sonuc': {'C1_fps': 2880.0, 'U_fps': 1308.0, 'V1_fps': 1784.0,
              'beta1_deg': 43.133, 'V2_fps': 1736.0, 'C2_fps': 1070.0,
              'C3_fps': 2880.0, 'dm_in': 42.7, 'eta_nb': 0.78}}

# Bilgi satırı (ölçüt DEĞİL): NASA SP-8048 (1971) Tablo II, s. 6 —
# uçuş turbopompası yatak iç çapları. Tablo motor ADI vermez; eşleme devir +
# soğutucudan ÇIKARIMDIR.
YATAK_CAPLARI_MM = {
    'rl10_yakit': (30000, 'gaz H2', (35, 40)),
    'rl10_ox': (12000, 'gaz H2', (30, 40)),
    'j2_ox': (8800, 'LOX', (60,)),
    'f1': (5500, 'RP-1', (130, 170)),
    'h1': (6800, 'RP-1', (70,)),
}


# ===========================================================================
# Verinin KENDİ iç tutarlılığı (ürün kodu gerekmez)
# ===========================================================================
@pytest.mark.parametrize('ad', sorted(TURBINLER))
def test_tablo_i_cap_devir_hiz_tutarli(ad):
    """U = πDN/60 yayımlanan çevre hızını %2 içinde verir (okuma hatası yok)."""
    _, _, _, rpm, dm, _, u_fps, *_ = TURBINLER[ad]
    u = math.pi * dm / 12.0 * rpm / 60.0
    assert u == pytest.approx(u_fps, rel=0.02)


@pytest.mark.parametrize('ad', sorted(POMPALAR))
def test_pompa_tablosu_bas_katsayisi_fiziksel(ad):
    """D2 (SP-8109) ile N, H (SP-8107) birlikte 0,35-0,75 baş katsayısı verir."""
    n, _, h, d2, *_ = POMPALAR[ad]
    u2 = math.pi * d2 / 12.0 * n / 60.0
    psi = 32.174 * h / u2 ** 2
    assert 0.35 < psi < 0.75, f'{ad}: psi={psi:.3f}'


def test_f1_ozgul_devir_tabloyla_uyumlu():
    """F-1 yakıt: iki SP tablosunun özgül devri aynı mertebede (1200)."""
    n, q, h, *_ = POMPALAR['f1_rp1']
    assert specific_speed_us(n, q, h) == pytest.approx(1200.0, rel=0.10)


def test_birim_cevrimleri():
    assert HP_W == pytest.approx(745.69987, rel=1e-6)
    assert f_to_k(32.0) == pytest.approx(273.15, abs=1e-9)
    assert PA_PER_PSI == pytest.approx(6894.757, rel=1e-6)
    assert M_PER_IN == 0.0254

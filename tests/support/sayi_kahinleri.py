"""3.1.0 sayı adımlarının BAĞIMSIZ hesapları (E8, 23 Ara 2026).

Eski çapası bir SAYI adımıyla oynayan testler beklentisini üründen kopyalamak
yerine buradan kurar. Hiçbir işlev ``hrma`` çözücüsünü çağırmaz; yalnız kapalı
formül, CoolProp hâl denklemi ve kök bulma vardır.
"""
import math

import numpy as np

#: 3.1.0 HTPB/N2O çifti (karar K1, SAYI 1): r [mm/s] = a·G^n, G [g/cm²·s].
HTPB_N2O_CIFTI = (0.417, 0.347)
#: SP-1a parafin (Zilliac & Karabeyoglu, AIAA 2006-4504, Tablo 2).
PARAFIN_CIFTI = (0.488, 0.62)


def eski_htpb_cifti():
    """3.1.0'da katalogdan kalkan 0,132·G^0,555 çifti, açık istek alanı olarak.

    Eski çapanın konusu gerileme yasası DEĞİLSE (ağ yakınsaması, yük modeli,
    zarf kuralı) test, ölçümün alındığı geometriyi bu iki alanla kurar;
    kullanıcının kayıtlı projesi de aynı yoldan geçer.
    """
    from hrma.data.propellant_database import HTPB_RETIRED_REGRESSION_PAIR
    return {'regression_a': HTPB_RETIRED_REGRESSION_PAIR['a'],
            'regression_n': HTPB_RETIRED_REGRESSION_PAIR['n']}


def gerileme_hizi_mm_s(cift, mdot_ox_kg_s, port_capi_m):
    """r = a·G^n; G = ṁ_ox/(π/4·D²), kg/m²·s → g/cm²·s (÷10)."""
    a, n = cift
    g = mdot_ox_kg_s / (math.pi / 4.0 * port_capi_m ** 2)
    return a * (g / 10.0) ** n


def n2o_deligi_akisi(t1_k, p2_bar, *, bogulma=True):
    """Doymuş N2O girişinde Cd'siz kütle akısı [kg/m²·s].

    p1 = p_doyma olduğundan Dyer kappa = 1 ve G = (G_spi + G_hem)/2;
    G_hem = maks_p ρ(p, s1)·√(2(h1 − h(p, s1))). SAYI 6'dan beri SPI payı arka
    basınçta değil boğulma basıncında alınır, SAYI 15'ten beri o basınç sürekli
    tepedir. ``bogulma=False``: 3.0.7 kuralı (SPI payı arka basınçta).
    """
    import CoolProp.CoolProp as CP
    from scipy.optimize import minimize_scalar

    def hal(ad, *g):
        return CP.PropsSI(ad, *g, 'N2O')
    p1, rho, h1, s1 = (hal(ad, 'T', t1_k, 'Q', 0) for ad in 'PDHS')
    p2 = p2_bar * 1e5

    def hem(p):
        return hal('D', 'P', p, 'S', s1) * math.sqrt(
            max(2.0 * (h1 - hal('H', 'P', p, 'S', s1)), 0.0))
    p_t = minimize_scalar(lambda p: -hem(p), bounds=(p2, 0.999 * p1),
                          method='bounded', options={'xatol': 1.0}).x
    assert p_t > p2 * 1.001, 'akış boğulmamış: vaka SAYI 6 kuralını sınamıyor'
    return 0.5 * (math.sqrt(2.0 * rho * (p1 - (p_t if bogulma else p2)))
                  + hem(p_t))


def su_kocu_hatti(*, bulk_pa, rho, cap_m, cidar_m, young_pa, debi_kg_s=None,
                  hiz_m_s=None):
    """(dalga hızı, akış hızı, tam Joukowsky artışı [Pa]) — esnek ince boru."""
    a = math.sqrt(bulk_pa / rho / (1.0 + bulk_pa * cap_m / (young_pa * cidar_m)))
    v = (hiz_m_s if hiz_m_s is not None
         else debi_kg_s / (rho * math.pi / 4.0 * cap_m ** 2))
    return a, v, rho * a * v


def vana_kapanma_tepesi(rho, a, v0, boy, t_kap, dp_hat, dp_vana, dp_arka,
                        p_oda, bolen=200):
    """Vana kesitinde Allievi zinciri + orifis yasası; kaynağın üstündeki en
    büyük basınç [Pa] (E3'ün ``test_sivi_baglama_a2346`` kâhiniyle aynı hesap).

    Dalga: V = V0 − (F + F')/(ρa), p = p_k + F − F' − dp_hat·x²,
    F' = F(t − 2L/a). Vana ve arkası: p = p_oda·x + (dp_vana/τ² + dp_arka)·x²;
    x = V/V0, τ = 1 − t/t_kap (açıklık doğrusal kapanır).
    """
    from scipy.optimize import brentq
    gidis = 2.0 * boy / a
    dt = gidis / bolen
    w = rho * a * v0
    p_k = dp_hat + dp_vana + dp_arka + p_oda
    dalga = [0.0]
    tepe, k = 0.0, 0
    while k * dt < t_kap + 4.0 * gidis:
        k += 1
        eski = dalga[k - bolen] if k >= bolen else 0.0
        x = 0.0
        if k * dt < t_kap:
            tau = 1.0 - k * dt / t_kap
            x = brentq(lambda y: (
                p_k + w * (1.0 - y) - 2.0 * eski - dp_hat * y * y
                - p_oda * y - (dp_vana / tau ** 2 + dp_arka) * y * y),
                0.0, 3.0, xtol=1e-15, rtol=1e-14)
        dalga.append(w * (1.0 - x) - eski)
        tepe = max(tepe, dalga[k] - eski - dp_hat * x * x)
    return tepe


def duzlem_ayrisma_penceresi_bar(hat, debi_kg_s, *, kapanma_azaltmasi=False):
    """Çalışma basıncı düzleminin (mutlak ⟷ gösterge) hükmü çevirdiği aralık.

    Hüküm merdiveninin ilk basamağı p_gösterge + dP ≤ σ_y·t/(1,5·r). Sayı
    gösterge okunursa p, mutlak okunursa p − p_atm'dir; iki okuma ancak
    MAWP − dP < p ≤ MAWP − dP + p_atm aralığında ayrışır (tam bir atmosfer).
    dP vanası tanımsız hatta tam Joukowsky artışıdır (SAYI 5);
    ``kapanma_azaltmasi=True`` 3.0.7'nin Michaud azaltmasını (2L/a ÷ t_kap)
    uygular ve o sürümün penceresini verir.
    """
    from hrma.analysis.water_hammer import FLUID_PROPERTIES
    from hrma.data.materials_db import get_material
    sivi = FLUID_PROPERTIES[hat['fluid']]
    boru = get_material(hat['pipe_material'])
    cap, cidar = hat['line_id_mm'] / 1e3, hat['wall_thickness_mm'] / 1e3
    a, _v, dp = su_kocu_hatti(
        bulk_pa=sivi['bulk_modulus_Pa'], rho=sivi['density_kg_m3'],
        cap_m=cap, cidar_m=cidar, young_pa=boru['elastic_modulus'],
        debi_kg_s=debi_kg_s)
    if kapanma_azaltmasi:
        dp *= (2.0 * hat['line_length_m'] / a
               / (hat['valve_closure_time_ms'] / 1e3))
    mawp = boru['yield_strength'] * cidar / (cap / 2.0) / 1.5
    alt = (mawp - dp) / 1e5
    return alt, alt + 1.01325


def tek_portlu_impuls_orani(port_sayisi, *, cift, g0, of0, sure, mdot_ox,
                            pc_bar, adim=40):
    """Sabit oksitleyici debisinde ∫F dt / (F₀·t_b): port yasası + CEA c*.

    ``r = a·G^n`` kapalı biçimde integrallenir (Sutton & Biblarz 9. baskı
    Böl. 16; D çap, N port sayısı):
        D^(2n+1) = D₀^(2n+1) + (2n+1)·2a·(4·ṁ_ox/(π·N))^n · t
        ṁ_f(t)/ṁ_f(0) = (D/D₀)^(1−2n)
    Tane boyu t = 0 karışımı için kurulur (ṁ_f(0) = ṁ_ox/OF₀); itki
    (ṁ_ox + ṁ_f)·c*(O/F) ile oranlıdır. c*(O/F) RocketCEA'dan (katı karbon
    dahil), toplam Simpson kuralından. n < 0,5 ise yakıt debisi zamanla ARTAR,
    n > 0,5 ise azalır. Dönen: (impuls oranı, ortalama yakıt debisi oranı).
    """
    from rocketcea.cea_obj_w_units import CEA_Obj
    cea = CEA_Obj(oxName='N2O', fuelName='HTPB', pressure_units='bar',
                  cstar_units='m/s')
    a_mm, n = cift
    a_si = a_mm * 1e-3 * 10.0 ** (-n)
    d0 = math.sqrt(4.0 * mdot_ox / g0 / port_sayisi / math.pi)
    us = 2.0 * n + 1.0
    hiz = us * 2.0 * a_si * (4.0 * mdot_ox / (math.pi * port_sayisi)) ** n
    c0 = cea.get_Cstar(Pc=pc_bar, MR=of0)
    toplam = 0.0
    for i in range(adim + 1):
        d = (d0 ** us + hiz * sure * i / adim) ** (1.0 / us)
        of = of0 / (d / d0) ** (1.0 - 2.0 * n)
        itki = ((1.0 + 1.0 / of) / (1.0 + 1.0 / of0)
                * cea.get_Cstar(Pc=pc_bar, MR=of) / c0)
        toplam += itki * (1 if i in (0, adim) else 4 if i % 2 else 2)
    return toplam / (3.0 * adim)


def tapali_plaka_gerilmesi(d_plaka, d_tapa, t, n, d_delik, r_halka, dp_bar,
                           nu=0.28, kenar='serbest'):
    """(sigma [MPa], bağ verimi) — SAYI 2 enjektör plakasının bağımsızı.

    Ortası serbest (Mr = 0) ince plaka; ortadaki tapa kendi basıncını deliğin
    kenarına taşır, yani her r'de kesme Q = q·r/2 (E3'ün ``test_d37_hibrit_f1``
    kâhiniyle aynı hesap). Çevre ``kenar``: 'serbest' dönebilir (Mr(a) = 0;
    3.1.0'dan beri iki motorun plakası), 'ankastre' dönemez (eğim 0). Bağ
    verimi (p − d')/p; p halkada komşu iki deliğin kirişi, d' 1,5 katlık havşa
    çapı. Serbest kenarda verim yalnız delik kuşağında böler (halkadan iki yana
    havşa yarıçapı + yarım adım): dolu metalde delik yoktur. Uzunluk mm.
    """
    a, b = d_plaka / 2.0, d_tapa / 2.0
    dis, sag = (([a / 2.0, 1.0 / a], a ** 3 / 16.0) if kenar == 'ankastre' else
                ([(1 + nu) / 2.0, -(1 - nu) / a ** 2],
                 (3 + nu) * a ** 2 / 16.0))
    c1, c2 = np.linalg.solve(
        [dis, [(1 + nu) / 2.0, -(1 - nu) / b ** 2]],
        [sag, (3 + nu) * b ** 2 / 16.0])
    r = np.linspace(b, a, 4001)
    mr = (1 + nu) * c1 / 2 - (1 - nu) * c2 / r ** 2 - (3 + nu) * r ** 2 / 16
    mt = (1 + nu) * c1 / 2 + (1 - nu) * c2 / r ** 2 - (1 + 3 * nu) * r ** 2 / 16
    m = np.maximum(np.abs(mr), np.abs(mt)) * dp_bar * 0.1
    kiris = 2.0 * r_halka * math.sin(math.pi / n)
    bag = (kiris - 1.5 * d_delik) / kiris
    kusak = 0.75 * d_delik + math.pi * r_halka / n
    if kenar == 'ankastre':
        m = m / bag
    else:
        m = np.where(np.abs(r - r_halka) <= kusak, m / bag, m)
    return float(6.0 * m.max() / t ** 2), float(bag)

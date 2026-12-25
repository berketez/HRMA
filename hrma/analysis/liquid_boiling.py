"""Aşırı soğutulmuş çekirdek kaynaması ve kritik ısı akısı (V32 / SIVI-KANAL).

Soğutma kanalındaki sıvı kritik basıncın ALTINDA ve cidar doyma sıcaklığının
üstündeyse kaynama başlar. Bu modül üç soruyu yanıtlar:

1. Kaynama başlar mı? (``onset_superheat``)
2. Kaynama ısı geçişini ne kadar artırır? (``papell_ratio``)
3. Kritik ısı akısına (yanma/burnout) ne kadar pay var? (``chf_hall_mudawar``)

Kapsam kapısı (fail-closed): 2. ve 3. yalnız SU için doğrulanmış
bağıntılardır. Başka akışkan ya da bant dışı girdi ``None`` + gerekçe döner;
sayı uydurulmaz. RP-1 için kaynama eğrisi YOKTUR: kitap tablosunun dört
noktasıyla (Sutton Tablo 8-5) yalnız ekran (screen) yapılır.

Kaynaklar (açılıp okundu; okuma tarihi 22 Ara 2026):
  * Papell, NASA TN D-1583 (1963), Şek. 6: Nu/Nu_fc = 90 {(q/(λρ_v V))
    [λ/(c_p(T_s-T_b))]^1.20 (ρ_v/ρ_l)^1.08}^0.7; 260 nokta, %92'si ±%12;
    16-2000 psia, q 0,026-56 Btu/in²s, V 1,33-204 ft/s, aşırı soğuma
    60-336 °F. Nu_fc = 0,021 Re^0,8 Pr^0,4, özellikler FİLM sıcaklığında
    (Eş. 4). λ doymada, c_p doyma ile yığın ortasında.
  * Hall & Mudawar, IJHMT 43 (2000) 2605-2640, Tablo 3-4: C = 0,0722,
    -0,312, -0,644, 0,900, 0,724; çıkış koşulu biçimi (Eş. 7) x_o < -0,05
    için ortalama mutlak hata %18,5, giriş koşulu biçimi (Eş. 11) %10,3.
  * Hall & Mudawar, IJHMT 42 (1999) 1429-1456, Tablo 4 (PDF okundu, 23 Ara
    2026): yüksek akılı küçük boru bağıntısı, Eş. 39 (çıkış) ve Eş. 41 (giriş,
    yazarların önerdiği). Sabitler a1 = 0,0332, a3 = 0,0227, b2 = -0,681, b3 =
    0,151, c1 = -0,235. Yazarların hatası: Bölüm I'in 174 noktasında giriş
    %17,5, çıkış %23,8; 1596 noktada %15,1 / %19,1.
  * Aerojet, NASA CR-160874 (1980, NAS 9-15958) s. 37: propan yanma akısı,
    'metana da uygulanabilir'; V·ΔT_aşırı ≈ 3500 ft °F/s'ye kadar veri, ±%25.
  * Davis & Anderson (1966, AIChE J. 12) çekirdek başlangıcı:
    ΔT = sqrt(8 σ q T_s/(k_l ρ_v λ)). KAYNAK DOĞRULANMADI (makale açılmadı).
  * Sutton & Biblarz 9. bs. Tablo 8-5, s. 320 (kerosen q_max, dört nokta).
"""
import math

from hrma.constants import PA_PER_PSI

__all__ = ['kerosene_vapor_pressure', 'papell_boiling_h', 'rp1_deposit_bound',
           'onset_superheat', 'papell_forced_convection_h', 'papell_ratio',
           'papell_wall_temperature', 'chf_hall_mudawar', 'rp1_qmax_screen',
           'saturation_state', 'PSIA', 'FT', 'chf_small_tube',
           'hydrocarbon_burnout']

PSIA = PA_PER_PSI
FT = 0.3048
_BTU_IN2S = 1055.05585262 / 0.0254 ** 2     # W/m²

# Papell bağıntısının veri bandı (TN D-1583 metin s. 6).
PAPELL_P = (16 * PSIA, 2000 * PSIA)
PAPELL_Q = (0.026 * _BTU_IN2S, 56.0 * _BTU_IN2S)
PAPELL_V = (1.33 * FT, 204 * FT)
PAPELL_DTSUB = (60 / 1.8, 336 / 1.8)
PAPELL_SCATTER = 0.12

#: Kaynama başlangıcı rampası [K]: HRMA sayısal ayarı, kaynak değil.
ONSET_RAMP_K = 2.0

# Hall-Mudawar 2000 Tablo 1 (dikey yukarı akış sütunu) — veri tabanının uçları.
HM_C = (0.0722, -0.312, -0.644, 0.900, 0.724)
HM_D = (0.25e-3, 44.7e-3)
HM_G = (300.0, 134000.0)
HM_P = (1e5, 218e5)
HM_X_OUT = (-2.25, -0.05)      # x_o > -0,05 çıkış biçimi için önerilmez
HM_MAE = {'outlet': 0.185, 'inlet': 0.103}
#: Mudawar & Bowers 1999 Tablo 1 (173 nokta, D 0,4-2,54 mm, 9-276 MW/m²)
#: ile BURADA ölçülen ortalama mutlak hata, basınç bandına göre (20 bar altı
#: / üstü). En kötü tek nokta ölçümün 2,5 katını öngördü: pay buna göre.
HM_MAE_SMALL_TUBE = {'outlet': (0.39, 0.17), 'inlet': (0.25, 0.14)}
#: NASA SP-8087 (1972) s. 61: ortalama yanma akısının %80'inin altında çalış.
CHF_DESIGN_FRACTION = 0.8

#: Sutton Tablo 8-5 kerosen: (p [Pa], V [m/s], q_max [W/m²]), T_yığın 297,2 K.
KEROSENE_QMAX = ((0.689e6, 1.0, 2.4e6), (0.689e6, 8.5, 6.4e6),
                 (1.38e6, 1.0, 2.3e6), (1.38e6, 8.5, 6.2e6))


def _cp():
    try:
        from CoolProp.CoolProp import PropsSI
    except Exception as exc:  # pragma: no cover - ortam bağımlı
        raise RuntimeError('CoolProp is required for water properties; no '
                           'constant fallback is used') from exc
    return PropsSI


def saturation_state(p, fluid='Water'):
    """Doyma durumu (CoolProp): T, h_fg, rho_l, rho_v, sigma, k_l, h_l, p_kr."""
    P = _cp()
    pc = P('Pcrit', fluid)
    if not 0 < p < pc:
        return None
    g = lambda ad, q: P(ad, 'P', p, 'Q', q, fluid)
    return {'T': g('T', 0), 'h_fg': g('H', 1) - g('H', 0), 'rho_l': g('D', 0),
            'rho_v': g('D', 1), 'sigma': g('I', 0), 'k_l': g('L', 0),
            'h_l': g('H', 0), 'p_crit': pc}


def onset_superheat(q, sat):
    """Çekirdeklenme başlangıcı için gereken T_w - T_s [K] (Davis-Anderson)."""
    if q <= 0:
        return 0.0
    return math.sqrt(8 * sat['sigma'] * q * sat['T']
                     / (sat['k_l'] * sat['rho_v'] * sat['h_fg']))


def papell_forced_convection_h(T_w, T_b, p, velocity, diameter):
    """TN D-1583 Eş. 4: kaynamasız su, özellikler film sıcaklığında."""
    P = _cp()
    sat = saturation_state(p)
    T_f = 0.5 * (T_w + T_b)
    if sat:                       # sıvı film: doymanın üstüne çıkılmaz
        T_f = min(T_f, sat['T'] - 0.01)
    rho, mu, k, cp = (P(a, 'T', T_f, 'P', p, 'Water') for a in 'DVLC')
    # Kaynak ρV çarpımını debiden (yığın) alır: G = ρ_b V.
    G = P('D', 'T', T_b, 'P', p, 'Water') * velocity
    return 0.021 * (G * diameter / mu) ** 0.8 * (cp * mu / k) ** 0.4 * k / diameter


def papell_ratio(q, T_b, p, velocity):
    """Kaynama artışı Nu/Nu_fc (>= 1) ve bant kapısı → (oran, sorunlar)."""
    sat = saturation_state(p)
    if sat is None:
        return None, ['water pressure is above critical: no boiling']
    dt = sat['T'] - T_b
    if dt <= 0:
        return None, ['bulk water is saturated: subcooled correlation not valid']
    X = _papell_group(q, T_b, p, velocity, sat)
    out = _papell_issues(q, T_b, p, velocity, sat)
    return max(1.0, 90.0 * X ** 0.7), out


def papell_boiling_h(T_w, h_fc, T_b, p, velocity):
    """Kaynamalı su film katsayısı, cidar sıcaklığından AÇIK biçimde.

    Papell: h = h_fc·c·q^0,7 ve q = h (T_w - T_b) → h = (h_fc c)^(1/0,3)
    (T_w - T_b)^(7/3). Yalnız T_w > T_s'de ve h_fc'den büyükse uygulanır.
    ``T_w``, ``h_fc`` dizi olabilir. Döner: (h, bant sorunları).
    """
    import numpy as np
    T_w, h_fc = np.asarray(T_w, float), np.asarray(h_fc, float)
    sat = saturation_state(p)
    if sat is None or T_b >= sat['T'] or not np.any(T_w > sat['T']):
        return h_fc, []
    c = 90.0 * _papell_group(1.0, T_b, p, velocity, sat) ** 0.7
    dT = np.maximum(T_w - T_b, 1e-9)
    hb = (h_fc * c) ** (1 / 0.3) * dT ** (7 / 3)
    # Papell çizgisi doymada h_fc'nin üstünde kalabilir (kaynama cidarı T_s'de
    # tutar). O düşey sıçrama ONSET_RAMP_K genişliğinde rampaya çevrilir.
    w = np.clip((T_w - sat['T']) / ONSET_RAMP_K, 0.0, 1.0)
    h = h_fc + w * np.maximum(hb - h_fc, 0.0)
    q = float(np.max(h * dT))
    return h, _papell_issues(q, T_b, p, velocity, sat)


def _papell_group(q, T_b, p, velocity, sat):
    P = _cp()
    dt = sat['T'] - T_b
    cp = P('C', 'T', 0.5 * (sat['T'] + T_b), 'P', p, 'Water')
    return (q / (sat['h_fg'] * sat['rho_v'] * velocity)
            * (sat['h_fg'] / (cp * dt)) ** 1.20
            * (sat['rho_v'] / sat['rho_l']) ** 1.08)


def _papell_issues(q, T_b, p, velocity, sat):
    return [f'{n} outside the Papell data band' for n, v, b in
            (('pressure', p, PAPELL_P), ('heat flux', q, PAPELL_Q),
             ('velocity', velocity, PAPELL_V),
             ('subcooling', sat['T'] - T_b, PAPELL_DTSUB))
            if not b[0] <= v <= b[1]]


def papell_wall_temperature(q, T_b, p, velocity, diameter, tol=1e-6):
    """Verilen q'da su cidar sıcaklığı: tek fazlı ya da kaynamalı (dik çap)."""
    oran, sorun = papell_ratio(q, T_b, p, velocity)
    sat = saturation_state(p)
    def cozum(kat):
        T = T_b + 20.0
        for _ in range(200):
            h = papell_forced_convection_h(T, T_b, p, velocity, diameter) * kat
            yeni = T_b + q / h
            if abs(yeni - T) < tol:
                return yeni
            T = 0.5 * (T + yeni)
        raise RuntimeError('water wall temperature did not converge')
    tek = cozum(1.0)
    if sat is None or oran is None or tek <= sat['T']:
        return {'T_w': tek, 'regime': 'single_phase', 'ratio': 1.0,
                'issues': []}
    kay = cozum(oran)
    # Kaynama cidarı doymanın altına indiremez: başlangıç aşırı ısınması
    # altındaki çözüm tek fazlı/geçiş bölgesidir.
    alt = sat['T'] + 0.0
    T_w = max(min(tek, kay), min(tek, alt))
    return {'T_w': T_w, 'regime': 'subcooled_boiling' if oran > 1 else 'onset',
            'ratio': oran, 'issues': sorun}


def chf_hall_mudawar(G, D, p, *, h_bulk=None, h_inlet=None, L=None):
    """Suda aşırı soğutulmuş kritik ısı akısı [W/m²] (Hall-Mudawar 2000).

    ``h_bulk`` verilirse YEREL (çıkış) biçimi, ``h_inlet`` ve ``L`` verilirse
    giriş biçimi. Bant dışında ``q_chf`` None'dır ve gerekçe yazılır.
    """
    C1, C2, C3, C4, C5 = HM_C
    sat = saturation_state(p)
    if sat is None:
        return {'q_chf': None, 'status': 'not_applicable',
                'issues': ['pressure is not below the critical pressure of water']}
    We = G * G * D / (sat['rho_l'] * sat['sigma'])
    r = sat['rho_l'] / sat['rho_v']
    sorun = [f'{n} outside the Hall-Mudawar database' for n, v, b in
             (('diameter', D, HM_D), ('mass velocity', G, HM_G),
              ('pressure', p, HM_P)) if not b[0] <= v <= b[1]]
    if h_bulk is not None:
        x = (h_bulk - sat['h_l']) / sat['h_fg']
        Bo = C1 * We ** C2 * r ** C3 * (1 - C4 * r ** C5 * x)
        bicim = 'outlet'
        if not HM_X_OUT[0] <= x <= HM_X_OUT[1]:
            sorun.append('local quality outside -2.25...-0.05')
    elif h_inlet is not None and L:
        x = (h_inlet - sat['h_l']) / sat['h_fg']
        Bo = (C1 * We ** C2 * r ** C3 * (1 - C4 * r ** C5 * x)
              / (1 + 4 * C1 * C4 * We ** C2 * r ** (C3 + C5) * L / D))
        bicim = 'inlet'
    else:
        raise ValueError('give h_bulk, or h_inlet with the heated length L')
    q = Bo * G * sat['h_fg']
    return {'q_chf': None if sorun else q, 'q_chf_unchecked': q,
            'quality': x, 'form': bicim, 'mean_abs_error': HM_MAE[bicim],
            'mean_abs_error_small_tube': HM_MAE_SMALL_TUBE[bicim][
                int(p >= 20e5)],
            'design_limit': None if sorun else CHF_DESIGN_FRACTION * q,
            'status': 'out_of_range' if sorun else 'evaluated', 'issues': sorun}


#: Hall & Mudawar 1999 Tablo 4 (yüksek akı, küçük boru) ve veri tabanının uçları
#: (aynı makale Tablo 1, son satır).
HF_C = (0.0332, -0.235, -0.681, 0.0227, 0.151)       # a1, c1, b2, a3, b3
HF_BAND = {'diameter': (0.25e-3, 15.0e-3), 'mass velocity': (1500., 134e3),
           'pressure': (0.7e5, 196e5), 'heated length ratio': (1.7, 97.0),
           'inlet quality': (-2.47, -0.04), 'outlet quality': (-2.13, 0.0)}
#: Mudawar-Bowers 173 noktasında BURADA ölçülen ort. mutlak hata: (20 bar altı,
#: üstü). Hatanın çoğu 20 bar altından gelir; soğutma kanalı oda basıncının
#: üstünde çalıştığı için üst bandı kullanır.
HF_MAE = {'inlet': (0.22, 0.15), 'outlet': (0.33, 0.18)}
#: Tasarım çarpanı: tek sıra noktalarda (87) yüksek öngörü <= %5 olacak en büyük
#: değer; ayarda görülmeyen çift sıra noktalarda (86) 1 ve 2 nokta aşar. SP-8087'nin
#: 0,8'i bu veride giriş biçimiyle noktaların %15'inde yetersizdir.
HF_DESIGN_FACTOR = {'inlet': 0.68, 'outlet': 0.58}


def chf_small_tube(G, D, p, *, h_bulk=None, h_inlet=None, L=None):
    """Küçük borulu, yüksek akılı SU için kritik ısı akısı (1999 biçimi).

    Eş. 39 (yerel): Bo = a1 We^c1 r^b2 [1 - (a3/a1) r^(b3-b2) x_o].
    Eş. 41 (giriş): enerji dengesiyle aynı bağıntı; L/D açıkça girer. r =
    ρ_l/ρ_v, x doyma özellikleriyle ÇIKIŞ basıncında. ``design_limit``
    ``HF_DESIGN_FACTOR`` ile çarpılmış değerdir. Yalnız su: hidrokarbonda
    ölçülen kerosen sınırının 1,4-2,2 katını verir (GÜVENSİZ).
    """
    a1, c1, b2, a3, b3 = HF_C
    sat = saturation_state(p)
    if sat is None:
        return {'q_chf': None, 'status': 'not_applicable', 'issues': [
            'pressure is not below the critical pressure of water']}
    We = G * G * D / (sat['rho_l'] * sat['sigma'])
    r = sat['rho_l'] / sat['rho_v']
    deger = {'diameter': D, 'mass velocity': G, 'pressure': p}
    if h_bulk is not None:
        bicim, x = 'outlet', (h_bulk - sat['h_l']) / sat['h_fg']
        payda = 1.0
        deger['outlet quality'] = x
    elif h_inlet is not None and L:
        bicim, x = 'inlet', (h_inlet - sat['h_l']) / sat['h_fg']
        payda = 1 + 4 * a3 * We ** c1 * r ** b3 * L / D
        deger.update({'inlet quality': x, 'heated length ratio': L / D})
    else:
        raise ValueError('give h_bulk, or h_inlet with the heated length L')
    q = (a1 * We ** c1 * r ** b2 * (1 - a3 / a1 * r ** (b3 - b2) * x) / payda
         * G * sat['h_fg'])
    sorun = [f'{n} outside the high-CHF database of Hall & Mudawar 1999'
             for n, v in deger.items() if not HF_BAND[n][0] <= v <= HF_BAND[n][1]]
    return {'q_chf': None if sorun else q, 'q_chf_unchecked': q, 'quality': x,
            'form': bicim, 'mean_abs_error': HF_MAE[bicim][int(p >= 20e5)],
            'design_limit': None if sorun else HF_DESIGN_FACTOR[bicim] * q,
            'status': 'out_of_range' if sorun else 'evaluated', 'issues': sorun}


#: CR-160874 s. 37 [ft °F/s → Btu/in²s]: kırılma noktası, iki doğru, veri sınırı.
_ALRC_BREAK, _ALRC_LO, _ALRC_HI = 1000.0, (0.3, 4e-4), (0.58, 1.2e-4)
ALRC_DATA_LIMIT, ALRC_SPREAD = 3500.0, 0.25


def hydrocarbon_burnout(p, T_b, velocity, q=None, fluid='propane'):
    """Hidrokarbon soğutucuda yanma akısının GÜVENLİ TARAF değeri [W/m²].

    φ = 0,3 + 0,0004 X (X <= 1000), 0,58 + 0,00012 X (üstü); X = V ΔT_aşırı.
    Propan verisi; belge metana da uygular. RP-1'e uygulanması HRMA kabulüdür:
    Sutton Tablo 8-5'in dört kerosen noktasında 0,54-0,69 katını verir, yani
    güvenli taraftadır. X > 3500'de veri yok: değer 3500'de DONDURULUR.
    Döner: ``q_max`` bağıntı, ``design_limit`` alt saçılım ucu (-%25).
    """
    ad = {'propane': 'n-Propane', 'methane': 'Methane'}.get(fluid)
    if fluid == 'rp1':
        # ln p - 1/T doğrusunun tersi; Tablo 8-5 bandı dışı reddedilir
        (p1, T1), (p2, T2), (p3, _) = KEROSENE_BOILING
        if not p1 <= p <= p3:
            return {'status': 'not_evaluated', 'q_max': None, 'margin': None,
                    'design_limit': None, 'reason':
                    'pressure outside the kerosene boiling points of Sutton '
                    'Table 8-5 (0.101-1.38 MPa)'}
        B = math.log(p2 / p1) / (1 / T1 - 1 / T2)
        T_s = 1 / (1 / T1 - math.log(p / p1) / B)
    elif ad:
        s = saturation_state(p, ad)
        if s is None:
            return {'status': 'not_applicable', 'q_max': None, 'margin': None,
                    'design_limit': None,
                    'reason': 'pressure is not below critical: no boiling'}
        T_s = s['T']
    else:
        return {'status': 'not_evaluated', 'q_max': None, 'margin': None,
                'design_limit': None,
                'reason': f'no sourced burnout correlation for {fluid}'}
    if T_b >= T_s:
        return {'status': 'not_evaluated', 'q_max': None, 'margin': None,
                'design_limit': None,
                'reason': 'bulk coolant is not subcooled'}
    X = velocity / FT * (T_s - T_b) * 1.8
    x = min(X, ALRC_DATA_LIMIT)
    a, b = _ALRC_LO if x <= _ALRC_BREAK else _ALRC_HI
    qm = (a + b * x) * _BTU_IN2S
    return {'status': ('evaluated' if X <= ALRC_DATA_LIMIT
                       and fluid != 'rp1' else 'lower_bound'),
            'q_max': qm, 'design_limit': (1 - ALRC_SPREAD) * qm,
            'margin': qm / q if q else None, 'T_sat_K': T_s,
            'velocity_subcooling_ftF_s': X, 'data_spread': ALRC_SPREAD,
            'reason': 'Aerojet, NASA CR-160874 (1980) p. 37'
            + ('' if X <= ALRC_DATA_LIMIT else '; held at the 3500 ft F/s '
               'data limit')
            + ('; propane line applied to RP-1 (conservative against Sutton '
               'Table 8-5)' if fluid == 'rp1' else '')}


def rp1_qmax_screen(p, velocity, q):
    """RP-1 kritik ısı akısı EKRANI: Tablo 8-5'in dört noktası arasında
    çift doğrusal; bant dışında sayı üretilmez (dış değerleme yok)."""
    pl, ph, vl, vh = 0.689e6, 1.38e6, 1.0, 8.5
    if not (pl <= p <= ph and vl <= velocity <= vh):
        return {'status': 'not_evaluated', 'q_max': None, 'margin': None,
                'reason': 'outside Sutton Table 8-5 kerosene rows '
                          '(0.689-1.38 MPa, 1-8.5 m/s)'}
    a, b = (p - pl) / (ph - pl), (velocity - vl) / (vh - vl)
    t = {(x, y): z for x, y, z in KEROSENE_QMAX}
    qm = ((1 - a) * ((1 - b) * t[pl, vl] + b * t[pl, vh])
          + a * ((1 - b) * t[ph, vl] + b * t[ph, vh]))
    return {'status': 'screened', 'q_max': qm, 'margin': qm / q if q > 0 else None,
            'design_limit': CHF_DESIGN_FRACTION * qm,
            'reason': 'Sutton & Biblarz 9th ed. Table 8-5 p. 320'}


#: Sutton Tablo 8-5 kerosen kaynama noktaları (p [Pa], T [K]).
KEROSENE_BOILING = ((0.101e6, 490.0), (0.689e6, 603.0), (1.38e6, 651.0))


def kerosene_vapor_pressure(T):
    """Kerosen/RP-1 buhar basıncı [Pa]: ln p = A - B/T, Tablo 8-5'in ilk iki
    noktasından (üçüncü nokta 651 K'de %8 içinde tutar). 490 K altı DIŞA
    UZATMADIR (293 K'de 103 Pa; HRMA enjektör tablosu 200 Pa). Döner: (p, uyarı).
    """
    (p1, T1), (p2, T2), (p3, T3) = KEROSENE_BOILING
    B = math.log(p2 / p1) / (1 / T1 - 1 / T2)
    p = p1 * math.exp(B * (1 / T1 - 1 / T))
    return p, (None if T1 <= T <= T3 else
               'extrapolated outside the 490-651 K boiling points of '
               'Sutton Table 8-5')


#: NASA CR-168277: bakır boruda RP-1 karbon birikimi 200-600 µg/cm²h, cidar
#: 600-800 K, doruk ~700 K (özet, s. 1). Isıl direnç artışı Tablo A-I'den:
#: Run 2 (nikel kaplı, 30 m/s, 1,3 cm) 10,4 dk'da 0,2353 K cm²/W (en büyük);
#: Run 1 (bakır, 58 m/s) 1,13 dk'da 0,0068.
RP1_DEPOSIT_RATE_MAX = 600e-6 * 1e-3 * 1e4 / 3600       # kg/m² s
RP1_DEPOSIT_R_RATE_MAX = 0.2353e-4 / (10.4 * 60)        # (m²K/W)/s


def rp1_deposit_bound(T_wall, q, burn_time):
    """RP-1 koklaşma birikiminin ÜST SINIRI (ölçülen en hızlı artışla).

    Öngörü değildir: hız cidar sıcaklığı, hız ve metale bağlıdır ve belge
    tek bir bağıntı vermez. 800 K üstü ölçülmemiştir → None.
    """
    if T_wall > 800.0:
        return {'status': 'not_evaluated', 'delta_T_K': None, 'reason':
                'wall above the 800 K limit of the NASA CR-168277 tests'}
    if burn_time <= 0:
        raise ValueError('burn time must be positive')
    R = RP1_DEPOSIT_R_RATE_MAX * burn_time
    return {'status': 'upper_bound', 'resistance_m2K_W': R,
            'delta_T_K': q * R, 'mass_kg_m2': RP1_DEPOSIT_RATE_MAX * burn_time,
            'reason': 'fastest thermal-resistance growth measured in NASA '
                      'CR-168277 Table A-I (Run 2)'}

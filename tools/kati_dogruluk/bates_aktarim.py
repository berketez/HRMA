"""NASA-CR-158815 (JPL 79-29): kalan altı BATES koşusunun aktarımı ve çapraz denetimi (A11 kalem 4).

Kaynak metin (yerel, salt okur): ~/HRMA-calisma/2026-11-16/KATI-DOGRULAMA/indirilen/nasa_19790020174/t.txt
Tablo 3-22 (s. 3-61..3-63), 3-50 (s. 3-119..3-120), 3-51 (s. 3-122..3-123), 2-1..2-3, 3-20, 3-49.

Kural (ön kayıt K1): SI ⟷ İngiliz birimi sütunu ≤ %0,5 ve bağımsız kimlik ≤ %0,5. Tutmayan hücre kayda yazılmaz.
Kullanım: python tools/kati_dogruluk/bates_aktarim.py [--yaz]
"""
import json
import math
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
DB = KOK / 'hrma' / 'data' / 'validation_records' / 'solid'
KANIT = KOK / 'docs' / 'scofield' / 'raw' / 'OH' / 'V310' / 'kati-dogruluk'
PSI, LBF, FT, G0, IN = 0.6894757293168, 4.4482216152605, 0.3048, 9.80665, 2.54  # N/cm2/psia, N/lbf, m/ft, m/s2, cm/in

ITICI = {
    'AN-59': dict(aile='an_ap_al_zr_htpb', bilesim='AN 59 / AP 10 / Al 10 / Zr 5 / AD 2 / CU-0202P 2 / HTPB 12 (ağırlıkça %)',
                  rho=1663.0, rho_kaynak='Tablo 3-20 (s. 3-55), parti SB-74', Tf=None, cstar_ftps=None, isp0=None,
                  r1000=None, n=None, hiz_kaynak=None, al2o3=None),
    'ANH-12': dict(aile='an_hmx_ap_al_htpb', bilesim='AN 44 / AP 10 / HMX 15 / Al 15 / AD 2 / CU-0202P 2 / HTPB 12 (ağırlıkça %)',
                   rho=1635.9, rho_kaynak='Tablo 3-49 (s. 3-115), parti SB-92', Tf=2748.0, cstar_ftps=4937.0, isp0=249.9,
                   r1000=0.79, n=0.31, hiz_kaynak='Tablo 2-3 (70-lb BATES, 500 psia)', al2o3=0.283),
    'ANH-33': dict(aile='an_hmx_ap_al_htpb', bilesim='AN 43 / AP 10 / HMX 17 / Al 15 / AD 1 / CU-0202P 2 / HTPB 12 (ağırlıkça %)',
                   rho=1666.3, rho_kaynak='Tablo 3-49 (s. 3-115), parti SB-141', Tf=2765.0, cstar_ftps=4965.0, isp0=251.2,
                   r1000=0.81, n=0.37, hiz_kaynak='Tablo 2-3 (70-lb BATES, 500 psia)', al2o3=0.283),
}
# Her hücre (SI, İngiliz). İngiliz None: metinde okunmuyor.
KOSU = {
    'E-1454': dict(itici='AN-59', tablo='Tablo 3-22, s. 3-61..3-63', tarih='1975-09-18', Dt0=(3.287, 1.294), Dt1=(3.307, 1.302), Wp=(25.61, 56.47),
                   Wph=(25.34, 55.86), web=(3.835, 1.510), tb=7.69, ta=8.24, P0=(465, 675), Pm=(541, 785), P1=(540, 783), Ib=(4031.1, 5846.7),
                   Ia=(4180.6, 6063.4), Po=(524.2, 760.3), r=(0.498, 0.196), Kn0=478, Kno=472.6, cs=(1394.0, 4573.6), ecs=92.8,
                   Fb=(50189, 11283), Fo=(6526, 1467), It=(52044, 11700), isp=(2031.9, 207.2), eisp=85.98, ispv=(2205.5, 224.9), eps=6.96),
    'E-1456': dict(itici='AN-59', tablo='Tablo 3-22, s. 3-61..3-63', tarih='1975-09-26', Dt0=(3.119, 1.228), Dt1=(3.142, 1.237), Wp=(25.61, 56.46),
                   Wph=(25.28, 55.74), web=(3.8298, 1.5078), tb=7.40, ta=7.84, P0=(552, 800), Pm=(620, 899), P1=(614, 890), Ib=(4482.0, 6500.0),
                   Ia=(4600.0, 6671.8), Po=(605.7, 878.5), r=(0.518, 0.204), Kn0=531, Kno=523, cs=(1431.9, 4697.7), ecs=95.27,
                   Fb=(50576, 11370), Fo=(6835, 1536.5), It=(52044, 11770), isp=(2044.7, 208.5), eisp=86.5, ispv=(2201.6, 224.5), eps=6.94),
    'E-1466': dict(itici='ANH-12', tablo='Tablo 3-50, s. 3-119..3-120', tarih='1975-11-14', Dt0=(4.699, 1.850), Dt1=(4.374, 1.722), Wp=(29.81, 65.72),
                   Wph=(29.395, 64.806), web=(None, 1.8207), tb=7.35, ta=7.64, P0=(310, 450), Pm=(386, 560), P1=(376, 545), Ib=(2624.5, 3806.6),
                   Ia=(2677.9, 3884.0), Po=(351.1, 517.9), r=(0.630, 0.248), Kn0=225.3, Kno=241.1, cs=(1450.7, 4759.4), ecs=96.2,
                   Fb=(61936.79, 13923.95), Fo=(8426.75, 1894.41), It=(61980.03, 13933.67), isp=(2079.21, 212.02), eisp=92.49,
                   ispv=(2375.46, 242.23), eps=7.0),
    'E-1467': dict(itici='ANH-12', tablo='Tablo 3-50, s. 3-119..3-120', tarih='1975-11-26', Dt0=(3.764, 1.482), Dt1=(3.571, 1.406), Wp=(29.79, 65.67),
                   Wph=(29.40, 64.82), web=(4.610, 1.815), tb=5.86, ta=6.24, P0=(531, 770), Pm=(731, 1060), P1=(702, 1018), Ib=(4105.6, 5954.7),
                   Ia=(4228.5, 6132.9), Po=(700.6, 1016.2), r=(0.787, 0.310), Kn0=351.1, Kno=368.9, cs=(1498.3, 4915.6), ecs=100.6,
                   Fb=(63493.09, 14273.82), Fo=(10834.97, 2435.8), It=(65597.90, 14747.0), isp=(2202.18, 224.56), eisp=91.6,
                   ispv=(2355.26, 240.17), eps=7.0),
    'E-1489': dict(itici='ANH-33', tablo='Tablo 3-51, s. 3-122..3-123', tarih='1976-06-23', Dt0=(4.572, 1.800), Dt1=(4.531, 1.784), Wp=(30.17, 66.51),
                   Wph=(29.38, 64.77), web=(4.633, 1.824), tb=7.47, ta=7.94, P0=(345, 500), Pm=(362, 525), P1=(324, 470), Ib=(2596.1, 3765.4),
                   Ia=(2655.4, 3851.4), Po=(347, 524), r=(0.620, 0.244), Kn0=233.0, Kno=239.5, cs=(1430.7, 4694.0), ecs=94.5,
                   Fb=(59796.80, 13442.86), Fo=(8007, 1800), It=(60958, 13704), isp=(2020.56, 206.04), eisp=88.7, ispv=(2318.3, 236.4), eps=7.16),
    'E-1490': dict(itici='ANH-33', tablo='Tablo 3-51, s. 3-122..3-123', tarih='1976-06-24', Dt0=(3.5268, 1.3885), Dt1=(3.444, 1.356), Wp=(30.13, 66.43),
                   Wph=(29.33, 64.66), web=(4.643, 1.828), tb=5.70, ta=6.38, P0=(683, 990), Pm=(752, 1090), P1=(649, 942), Ib=(4166.5, 6043.0),
                   Ia=(4280.2, 6208.0), Po=(731, 1060), r=(0.815, 0.321), Kn0=398.9, Kno=407.7, cs=(None, 4442.1), ecs=89.5,
                   Fb=(62583.48, 14069.33), Fo=(10978, 2468), It=(None, 14487), isp=(2138.8, 218.1), eisp=87.2, ispv=(2281.0, 232.6), eps=7.16),
}
CARPAN = dict(Dt0=IN, Dt1=IN, Wp=0.45359237, Wph=0.45359237, web=IN, P0=PSI, Pm=PSI, P1=PSI, Ib=PSI, Ia=PSI, Po=PSI, r=IN,
              cs=FT, Fb=LBF, Fo=LBF, It=LBF, isp=G0, ispv=G0)
TOL = 0.5


def denetle(k):
    """(değerler SI, tutmayanlar, kimlikler). OCR'de SI hücresi okunmuyorsa İngiliz sütunu çevrilir."""
    v, kotu, kim = {}, {}, {}
    for ad, c in CARPAN.items():
        si, ing = k[ad]
        if si is None:
            v[ad] = ing * c
            continue
        v[ad] = si
        # Yuvarlama payı: İngiliz sütunun son basamağının yarısı
        sapma = 100 * (si / (ing * c) - 1)
        if abs(sapma) > TOL:
            kotu[ad] = round(sapma, 2)
    at = math.pi / 4 * ((v['Dt0'] + v['Dt1']) / 2) ** 2
    kim['isp = It/Wp'] = 100 * (v['It'] / v['Wp'] / v['isp'] - 1)
    kim['Po = Ib/tb'] = 100 * (v['Ib'] / k['tb'] / v['Po'] - 1)
    kim['Fo = Fb/tb'] = 100 * (v['Fb'] / k['tb'] / v['Fo'] - 1)
    kim['c* = At_ort*Ia/Wp'] = 100 * (at * v['Ia'] / v['Wp'] / v['cs'] - 1)
    kim['r = web/tb'] = 100 * (v['web'] / k['tb'] / v['r'] - 1)
    kuyruk_p = v['Ia'] / v['Ib'] - 1
    kuyruk_f = v['It'] / v['Fb'] - 1
    return v, kotu, {a: round(b, 2) for a, b in kim.items()}, round(100 * kuyruk_p, 2), round(100 * kuyruk_f, 2)


def geometri(v, k, rho):
    w, at = v['web'] / 100, math.pi / 4 * (v['Dt0'] / 100) ** 2
    ab0, hac = k['Kn0'] * at, v['Wp'] / rho
    c = hac / (math.pi * w)
    f = lambda d: math.pi * d * c / (d + w) + 2 * math.pi * w * (d + w) - ab0
    lo, hi = 0.05, 0.60
    if f(lo) * f(hi) > 0:
        return None
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    d = 0.5 * (lo + hi)
    return d * 1e3, (d + 2 * w) * 1e3, c / (d + w) * 1e3


def gamma_m(it):
    cs = it['cstar_ftps'] * FT
    hedef, pr = it['isp0'] * G0 / cs, 1000 / 14.696
    cf = lambda g: math.sqrt(2 * g * g / (g - 1) * (2 / (g + 1)) ** ((g + 1) / (g - 1)) * (1 - pr ** (-(g - 1) / g)))
    lo, hi = 1.05, 1.35
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if (cf(lo) - hedef) * (cf(mid) - hedef) <= 0:
            hi = mid
        else:
            lo = mid
    g = 0.5 * (lo + hi)
    gam = math.sqrt(g) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))
    return g, 8314.462618 / ((cs * gam) ** 2 / it['Tf']), cs


def kayit(ad, k):
    it = ITICI[k['itici']]
    v, kotu, kim, kp, kf = denetle(k)
    geo = geometri(v, k, it['rho'])
    r = json.loads((DB / 'sol-nasa1979-bates-e1472.json').read_text(encoding='utf-8'))
    s = r['source']
    r['test_id'] = 'sol-nasa1979-bates-' + ad.lower().replace('-', '')
    s['citation'] = s['citation'].split(' — ')[0] + f" — {k['tablo']} (koşu {ad}, {k['tarih']})"
    s['date_checked'] = '2026-12-23'
    p = r['propellants']
    p['propellant'] = f"{k['itici']} — {it['bilesim']}"
    p['propellant_family'], p['propellant_density_kgpm3'], p['density_source'] = it['aile'], it['rho'], it['rho_kaynak']
    if it['Tf'] is None:
        for a in ('burn_rate_ref_cmps', 'burn_rate_ref_pressure_psia', 'burn_rate_exponent', 'burn_rate_source', 'c_star_theoretical_ftps',
                  'c_star_theoretical_mps', 'flame_temperature_k', 'isp_theoretical_1000_to_14p7_s', 'gamma_equivalent',
                  'molecular_weight_equivalent_gpmol', 'thermo_equivalent_note', 'al2o3_exhaust_mass_fraction', 'theoretical_source'):
            p.pop(a, None)
        p['missing_note'] = ('Raporda bu iticinin kuramsal T_f, c*, Isp⁰ ve 1000 psia yanma hızı çapası YOK (Tablo 2-2 ve 2-3 altı adayı '
                             'verir, AN-59 içlerinde değil). Kayıt bu yüzden tam motor koşusuna girmez; ölçümler süre ve verim kıyası içindir.')
    else:
        g, m, cs = gamma_m(it)
        p.update(burn_rate_ref_cmps=it['r1000'], burn_rate_exponent=it['n'], burn_rate_source=it['hiz_kaynak'],
                 c_star_theoretical_ftps=it['cstar_ftps'], c_star_theoretical_mps=round(cs, 3), flame_temperature_k=it['Tf'],
                 isp_theoretical_1000_to_14p7_s=it['isp0'], gamma_equivalent=round(g, 5), molecular_weight_equivalent_gpmol=round(m, 4),
                 al2o3_exhaust_mass_fraction=it['al2o3'])
    q = r['geometry']
    q.update(web_thickness_cm=round(v['web'], 4), core_diameter_mm=round(geo[0], 2), grain_outer_diameter_mm=round(geo[1], 2),
             grain_length_mm=round(geo[2], 2), kn_initial=k['Kn0'], kn_average=k['Kno'], throat_diameter_initial_cm=v['Dt0'],
             throat_diameter_final_cm=v['Dt1'], expansion_ratio=k['eps'])
    r['inputs']['propellant_mass_kg'] = v['Wp']
    olc = {
        'web_burn_time_s': k['tb'], 'action_time_s': k['ta'], 'chamber_pressure_initial_npcm2': v['P0'],
        'chamber_pressure_max_npcm2': v['Pm'], 'chamber_pressure_final_npcm2': v['P1'],
        'chamber_pressure_avg_npcm2': round(v['Ib'] / k['tb'], 1),
        'burn_rate_at_avg_pressure_cmps': v['r'], 'c_star_mps': round(v['cs'], 1), 'eta_c_star': round(k['ecs'] / 100, 4),
        'thrust_avg_n': v['Fo'], 'total_impulse_ns': round(v['It'], 2), 'isp_s': round(v['isp'] / G0, 2),
        'isp_vac_corrected_s': round(v['ispv'] / G0, 2), 'propellant_mass_expended_kg': v['Wph']}
    dusen = []
    if 'It' in kotu or abs(kim['isp = It/Wp']) > TOL:
        olc.pop('total_impulse_ns'); dusen.append('total_impulse_ns')
    if abs(kim['Fo = Fb/tb']) > TOL or 'Fo' in kotu:
        olc.pop('thrust_avg_n'); dusen.append('thrust_avg_n')
    if abs(kim['c* = At_ort*Ia/Wp']) > TOL or 'cs' in kotu or k['ecs'] > 100:
        olc.pop('c_star_mps'); olc.pop('eta_c_star'); dusen.append('c_star_mps + eta_c_star')
    r['measured'] = olc
    r['notes'] = (
        f"V310/A11 kalem 4. NASA raporu, 70-lb BATES. İTİCİ AİLESİ: {it['aile']}; AP/HTPB ana sınıfının doğrulaması SAYILMAZ. "
        f"SÜRE: web (t_b) ve etki (t_a) süresi raporda AYRI. ∫P dt (t_b) {v['Ib']} N·s/cm², (t_a) {v['Ia']} N·s/cm²; ∫F dt (t_b) {v['Fb']} N·s. "
        f"Tablo Isp verimi %{k['eisp']}, c* verimi %{k['ecs']}. ORTALAMA BASINÇ ∫P dt/t_b'den alındı. "
        f"Çapraz denetim (tools/kati_dogruluk/bates_aktarim.py, sınır %0,5): "
        + ('SI ⟷ İngiliz sütunu tutmayan hücreler (sapma %): ' + ', '.join(f'{a} {b}' for a, b in kotu.items()) + '. ' if kotu else 'iki birim sütunu tutarlı. ')
        + (f"Yazılmayan alanlar: {', '.join(dusen)}. " if dusen else '')
        + ("∫F dt kuyruk payı (%0,07) ∫P dt kuyruk payıyla (%2,03) çelişiyor: toplam impuls ve ölçülen Isp düşük kalmış olabilir. " if ad == 'E-1466' else '')
        + ("Web kalınlığının SI hücresi (4,5789 cm) inç sütunuyla (1,8207 inç = 4,6246 cm) ve r·t_b = 4,6305 cm ile %1 çelişiyor: inç değeri kullanıldı. " if ad == 'E-1466' else '')
        + ("Raporda c* verimi '100.6 ?' diye soru işaretiyle basılmış. " if ad == 'E-1467' else '')
        + 'Yüklenen itici kütlesi GİRDİDİR (tane ölçüsü ondan türetildi). '
        + ('' if it['Tf'] is None else 'Yanma hızı çapası ve üssü aynı BATES serisinden (Tablo 2-3): yanma hızı duyarlı tahminler bağımsız DEĞİLDİR.'))
    return r, {'tutmayan_birim': kotu, 'kimlik_sapma_yuzde': kim, 'kuyruk_basinc_payi_yuzde': kp, 'kuyruk_itki_payi_yuzde': kf,
               'yazilmayan': dusen, 'tane_mm': [round(x, 1) for x in geo], 'ta_tb': round(k['ta'] / k['tb'], 4)}


if __name__ == '__main__':
    from hrma.validation.experiment_db import validate_record
    ozet = {}
    for ad, k in KOSU.items():
        r, o = kayit(ad, k)
        hata = validate_record(r)
        o['sema_hatasi'] = hata
        ozet[ad] = o
        print(ad, json.dumps(o, ensure_ascii=False))
        if '--yaz' in sys.argv and not hata:
            (DB / f"{r['test_id']}.json").write_text(json.dumps(r, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if '--yaz' in sys.argv:
        (KANIT / 'bates_aktarim.json').write_text(json.dumps(ozet, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')

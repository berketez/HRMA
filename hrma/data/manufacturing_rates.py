"""Hibrit imalat ve maliyet: fiyat, hız ve stok ölçüsü tabloları — TEK KAYNAK.

ÖH V310 HİBRİT-İMALAT (22 Ara 2026). Bu modül yalnız VERİ taşır; hesap
``hrma.analysis.hybrid_manufacturing`` ve ``hybrid_cost``tadır.

Kurallar
--------
* Her satır: ``value``, ``unit``, ``low``, ``high``, ``source``, ``date``
  (okunduğu gün), ``confidence``. Kaynağın kendi birimi çarpım olarak yazılır
  (``400 * FT * ...``) ki kaynakla göz göze karşılaştırılabilsin.
* Kaynağı bulunamayan satırın değeri ``None``dır: ona bağlı kalem
  ``not_priced`` kalır. Yaklaşık bir sayı YAZILMAZ.
* Katı motorla ortak fiyatlar kopyalanmaz: ``shared`` satırı değeri çağrı
  anında ``SOLID_COST_PARAMS``tan okur.
* ``low``/``high`` kaynakta yoksa güven sınıfından gelir: AACE 18R-97 (2011)
  Tablo 1 sınıf bantları (dış uçlar).
"""

from hrma.constants import LB_KG

IN = 25.4               # mm (tanım)
FT = 304.8              # mm (tanım)
LB = LB_KG              # kg (tanım)

#: AACE International Recommended Practice 18R-97 (29 Kas 2011) Tablo 1,
#: "typical variation in low and high ranges", dış uçlar. Eşleme (kaynağın
#: niteliği -> kestirim sınıfı) bu modülün seçimidir.
CONFIDENCE_BANDS = {
    'high': (-0.20, 0.30),      # Class 3
    'medium': (-0.30, 0.50),    # Class 4
    'low': (-0.50, 1.00),       # Class 5
}
AACE_SOURCE = ('AACE International RP 18R-97 (rev. 29 Nov 2011) Table 1, '
               'Class 3 / 4 / 5 outer accuracy limits')

READ = '2026-12-22'     # bütün satırların okunma günü


def _r(value, unit, confidence, source, low=None, high=None, note=None):
    if value is not None:
        a, u = CONFIDENCE_BANDS[confidence]
        low = value * (1.0 + a) if low is None else low
        high = value * (1.0 + u) if high is None else high
    return {'value': value, 'unit': unit, 'low': low, 'high': high,
            'source': source, 'date': READ, 'confidence': confidence,
            'note': note}


def _shared(path, unit, confidence, low=None, high=None, note=None):
    """Katı motor tablosundan çağrı anında okunan satır. ``low``/``high``
    burada ORANDIR (değere göre), çünkü değerin kendisi burada durmaz."""
    a, u = CONFIDENCE_BANDS[confidence]
    return {'shared': path, 'unit': unit,
            'low_ratio': 1.0 + a if low is None else low,
            'high_ratio': 1.0 + u if high is None else high,
            'source': 'hrma.engines.solid_rocket_engine.SOLID_COST_PARAMS'
                      + ''.join(f"['{p}']" for p in path),
            'date': READ, 'confidence': confidence, 'note': note}


def _missing(unit, note):
    return {'value': None, 'unit': unit, 'low': None, 'high': None,
            'source': 'source not found', 'date': READ, 'confidence': None,
            'note': note}


_PRODEC = ('Marcegaglia "Machining guideline for Prodec 304L/4307 and '
           '316L/4404" (Nov 2024), carbide tooling table; Prodec machines '
           'better than plain 304, so the LOW speed of each range is used')
_MH31 = "Machinery's Handbook 31st ed."
_ZORO = 'zoro.com listing (US retail, undated page)'
_CNCO = ('cnc-optimizations.pages.dev "CNC cost estimation" (2026), fully '
         'loaded US shop rates low / typical / high')

RATES = {
    # --- Ortak birim fiyatlar (katı motorla aynı satır) --------------------
    'steel_usd_per_kg': _shared(('case_materials', 'steel'), 'USD/kg', 'low', high=202.99 / 9.18 / 8.0, note='upper limit from a cut-length 304 bar: 2.75 in x 12 in, 202.99 USD, 9.18 kg = 22.1 USD/kg (zoro.com G107074529)'),
    'aluminum_usd_per_kg': _shared(('case_materials', 'aluminum'), 'USD/kg', 'low'),
    'titanium_usd_per_kg': _shared(('case_materials', 'titanium'), 'USD/kg', 'low'),
    'graphite_usd_per_kg': _shared(('nozzle_usd_per_kg',), 'USD/kg', 'low', note='shared row is a graphite / machined steel average; bulk isomolded block is listed near 4-7 USD/kg and a 3/4 in rod near 300 USD/kg'),
    'labor_usd_per_hour': _shared(('labor_usd_per_hour',), 'USD/h', 'low', note='hand work only; machine hours use the shop rates below, which already include the operator'),
    # --- Malzeme fiyatları -------------------------------------------------
    'phenolic_prepreg_usd_per_kg': _r(30.0 / LB * 336.040 / 56.9, 'USD/kg', 'low', 'NASA-CR-144315 (Chu, Tong, Bedard, 1976): current carbon phenolic prepreg about 30 USD/lb; escalated by CPI-U 56.9 (1976, Minneapolis Fed) -> 336.040 (Nov 2026, BLS)', low=150.0 / LB, high=250.0 / LB, note='band: arocket list post (2021), 150-250 USD/lb for silica, glass and carbon phenolic prepreg in small lots. The shared 25 USD/kg EPDM/phenolic row is NOT used: it is 13-22 times lower than both sources'),
    'filler_308l_usd_per_kg': _r(106.99 / (10 * LB), 'USD/kg', 'medium', _ZORO + ': ER308L TIG rod 3/32 in, 10 lb box, 106.99 USD', low=71.90 / (10 * LB), high=232.99 / (10 * LB)),
    'htpb_usd_per_kg': _r(18.0, 'USD/kg', 'low', 'accio.com "htpb price per kg" marketplace range 6-30 USD/kg (middle used)', low=6.0, high=30.0, note='resin price applied to the whole cured mass; no price was found for the curative'),
    'paraffin_usd_per_kg': _r(116.0 / (52 * LB), 'USD/kg', 'medium', 'candlewic.com 160 melt point wax 5560, 52 lb case, 116 USD (single case)', low=105.0 / (52 * LB)),
    'abs_usd_per_kg': _r(25.85, 'USD/kg', 'medium', _ZORO + ': ABS filament 1.75 mm, 1 kg, 25.85 USD', low=19.35, high=35.10),
    'pla_usd_per_kg': _r(13.98, 'USD/kg', 'medium', 'slickdeals.net / Amazon: PLA filament 1.75 mm, 1 kg, 13.98 USD', low=9.99, high=18.0),
    'pe_usd_per_kg': _r(118.16 / 5.34, 'USD/kg', 'medium', 'curbellplastics.com W02-00701 class HDPE rod 3 in x 4 ft, 118.16 USD, 5.34 kg', high=33.19 / 1.186),
    'pmma_usd_per_kg': _r(108.28 / 1.64, 'USD/kg', 'medium', 'usplastic.com item 43419 cast acrylic rod 3 in, 108.28 USD/ft, 1.64 kg/ft'),
    'bolt_8.8_usd_per_kg': _r(3.15 / 0.2128, 'USD/kg', 'medium', _ZORO + ': M16 x 110 class 8.8 zinc hex cap screw, 3.15 USD each, 0.2128 kg', high=9.00 / 0.2128, note='price per kg carries one size to the neighbouring sizes'),
    'nut_usd_per_kg': _r(5.49 / 25 / 0.0346, 'USD/kg', 'medium', _ZORO + ': M16 class 8 zinc nut, 25 pack 5.49 USD, 0.0346 kg each', low=32.25 / 300 / 0.0346),
    'washer_usd_per_kg': _r(9.25 / 25 / 0.0113, 'USD/kg', 'medium', _ZORO + ': M16 zinc flat washer, 25 pack 9.25 USD, 0.0113 kg each', high=1.39 / 0.0113),
    'fkm_oring_usd_each': _r(1.80, 'USD', 'low', _ZORO + ' G1604224: AS568-159 FKM 75A, 3.59 USD per pack of 2', note='one listed size, applied to all fluorocarbon rings of the motor'),
    # --- Saat ücretleri (operatör dahil) -----------------------------------
    'lathe_usd_per_hour': _r(80.0, 'USD/h', 'medium', _CNCO + ': turning center 60 / 80 / 110', low=60.0, high=110.0, note='cross check: ASU instrument shop 62.17-109.25 USD/h'),
    'mill_usd_per_hour': _r(85.0, 'USD/h', 'medium', _CNCO + ': 3-axis vertical mill 65 / 85 / 125', low=65.0, high=125.0),
    'manual_shop_usd_per_hour': _r(50.0, 'USD/h', 'medium', _CNCO + ': manual mill / lathe 35 / 50 / 75; used for sawing and hand TIG', low=35.0, high=75.0),
    'waterjet_usd_per_hour': _r(100.0, 'USD/h', 'high', 'Clemson University Mechanical Engineering rate sheet FY26/27: WaterJet with a trained operator, 100 USD/h', high=144.0),
    'fdm_usd_per_hour': _r(12.0, 'USD/h', 'medium', 'UC San Diego prototyping lab rates: FDM printing, 12 USD/h external', low=8.0),
    'ndt_usd_per_hour': _r(131.0, 'USD/h', 'medium', 'IBISWorld procurement report "Nondestructive Testing Services" (2026 benchmark)'),
    # --- Talaş kaldırma ----------------------------------------------------
    'rough_304_mm3_per_min': _r(200e3 * 0.25 * 2.0, 'mm3/min', 'medium', _PRODEC + ': medium turning 200 m/min, 0.25 mm/rev, 2 mm depth', low=20e3 * 0.40 * 5.0, high=260e3 * 0.25 * 5.0, note='low: HSS roughing row; high: upper end of the medium row'),
    'finish_304_mm2_per_min': _r(200e3 * 0.10, 'mm2/min', 'medium', _PRODEC + ': finishing feed 0.10 mm/rev', low=50e3 * 0.10, high=280e3 * 0.10),
    'rough_graphite_mm3_per_min': _r(625 * FT * 0.005 * IN * 0.0175 * IN, 'mm3/min', 'medium', _MH31 + ' p. 1478: graphite, carbide 500-750 ft/min, 0.005 in/rev, 0.015-0.020 in depth', low=500 * FT * 0.005 * IN * 0.015 * IN, high=750 * FT * 0.005 * IN * 0.020 * IN),
    'finish_graphite_mm2_per_min': _r(625 * FT * 0.002 * IN, 'mm2/min', 'medium', _MH31 + ' p. 1478: graphite finish feed 0.001-0.003 in/rev', low=500 * FT * 0.001 * IN, high=750 * FT * 0.003 * IN),
    'rough_pe_mm3_per_min': _r(1500 * FT * 0.018 * IN * 0.150 * IN, 'mm3/min', 'low', _MH31 + ' p. 606 Table 12: polyethylene roughing (row alignment read from page text)'),
    'finish_pe_mm2_per_min': _r(1200 * FT * 0.008 * IN, 'mm2/min', 'low', _MH31 + ' p. 606 Table 12: polyethylene finishing'),
    'rough_pmma_mm3_per_min': _r(1000 * FT * 0.012 * IN * 0.150 * IN, 'mm3/min', 'low', _MH31 + ' p. 606 Table 12: acrylic roughing'),
    'finish_pmma_mm2_per_min': _r(700 * FT * 0.005 * IN, 'mm2/min', 'low', _MH31 + ' p. 606 Table 12: acrylic finishing'),
    'rough_phenolic_mm3_per_min': _missing('mm3/min', 'the Norplex-Micarta shop guide (Fab_Guide.pdf) gives a speed (400 sfpm HSS, about twice with carbide) but no feed or depth'),
    'finish_phenolic_mm2_per_min': _missing('mm2/min', 'same gap: no published feed for silica or carbon phenolic'),
    'in_cut_fraction': _r(0.70, '-', 'medium', 'Makino "Vertical Machining Centers" white paper (2021): spindle in cut 70 % of the in-cycle time on average; survey of 100 plants 34 %', low=0.34, high=0.70),
    'setup_h': _r(0.75, 'h', 'low', 'cnc-optimizations.pages.dev worked example: 45 min set-up; second example 30 min', low=0.5),
    'saw_304_mm2_per_min': _r(3.0 * IN ** 2, 'mm2/min', 'low', 'bi-metal band saw chart (Scribd copy, publisher not named): 304, 3-6 in stock, 2-4 sq in/min', low=2.0 * IN ** 2, high=4.0 * IN ** 2),
    'waterjet_speed_factor': _r(1.0, '-', 'low', 'WATERJET_SPEED_MM table (KMT, 90 ksi, 60 hp)', low=20.0 / 90.0, high=1.0, note='low end: KMT slide deck, 40 mm steel at 20 mm/min (0.2 mm orifice)'),
    'drill_speed_factor': _r(1.0, '-', 'medium', 'DRILL_304_MM table (Prodec guideline, HSS-Co)', high=20.0 / 17.0),
    # --- Kaynak ------------------------------------------------------------
    # Kaynak adresi: thefabricator.com/thefabricator/article/arcwelding/
    # enhancing-the-gtaw-process (dizgide yazılmaz: üslup bekçisi).
    'tig_deposit_kg_per_h': _r(1.0 * LB, 'kg/h', 'low', 'FMA trade magazine, "Enhancing the GTAW process": typically less than a pound an hour', high=1.0 * LB, note='the source gives an upper limit, so the band only goes down'),
    'tig_duty_cycle': _r(0.325, '-', 'high', 'TWI Job Knowledge 96 Table 2: TIG 25-40 %', low=0.25, high=0.40),
    'tig_filler_factor': _r(1.1, '-', 'high', 'TWI Job Knowledge 96: filler = weld metal x 1.1 for TIG', low=1.0, high=1.2),
    # --- Muayene, montaj ---------------------------------------------------
    'penetrant_dwell_h': _r((5.0 + 10.0) / 60.0, 'h', 'medium', 'ASME BPVC V Article 6 Table T-672: welds and castings, 5 min penetrant + 10 min developer (minimum)', low=15.0 / 60.0, note='dwell times only: pre-cleaning and reading are not in the hours'),
    'bolt_torque_h_each': _r(12.5 / 20 / 60.0, 'h', 'low', 'LSU capstone poster P-34 (2017): complete tightening sequence 3.5-12.5 min on 12, 16 and 20 bolt flanges', low=3.5 / 12 / 60.0),
    # --- Yakıt -------------------------------------------------------------
    'fdm_flow_mm3_per_s': _r(11.0, 'mm3/s', 'medium', 'Ellis print tuning guide: E3D V6 with 0.4 mm nozzle, 11 mm3/s (ABS)', low=0.9, high=11.0, note='low end: NIST ABS extrusion study, 0.9-10 mm3/s'),
    'paraffin_shrinkage': _r(0.133, '-', 'high', 'AIAA 2020-3736 (MIT): neat paraffin 13.3 +/- 0.22 % volume shrinkage on solidification', low=0.133 - 0.0022, high=0.133 + 0.0022),
    'paraffin_solidification_mm_per_s': _r(0.017, 'mm/s', 'medium', 'AIAA 2020-3736 (MIT): paraffin, 50.8 mm bore, averaged solidification rate'),
    'paraffin_spin_accel_m_s2': _r((600 * 3.141592653589793 / 30) ** 2 * 0.0254, 'm/s2', 'low', 'MIT centrifugal casting study: 600 rpm needed for a smooth paraffin annulus at 2 in outside diameter (2 in used as the radius reference)', note='the acceleration at the wall is carried to the new diameter'),
    # --- Kaynağı bulunamayanlar: kalem not_priced kalır ---------------------
    'cure_equipment_usd_per_hour': _missing('USD/h', 'no published hourly charge for a small oven, autoclave or hydroclave; the dwell is unattended'),
    'tape_wrap_cure_h_per_kg': _missing('h/kg', 'no published man-hours for wrapping, bagging and curing a small phenolic part'),
    'fuel_batch_h': _missing('h', 'no published man-hours for weighing, mixing, de-aerating and casting a small inert fuel batch; the solid motor formula is written in the engine without a source'),
    'fuel_cure_dwell_h': _missing('h', 'NASA SP-8075 says "a few days" for composite binders; the hours come from the binder data sheet'),
    'injector_flow_test_h': _missing('h', 'no published time for deburring the orifices and the water flow test (the test itself: NASA SP-8089)'),
    'n2o_clean_h': _missing('h', 'CGA G-4.1 gives the steps and the residue limit, not the time'),
    'assembly_handling_h': _missing('h', 'Boothroyd-Dewhurst handling times cover hand-size parts only'),
    'proof_test_h': _missing('h', 'no published price or time for a motor assembly; cylinder retest prices do not apply'),
    'inspection_h': _missing('h', 'no published time for dimensional inspection of one-off parts'),
    'cam_programming_h': _missing('h', 'no published programming time'),
    'weld_volume_not_published': _missing('kg', 'the assembly declares this weld but does not publish its size'),
}

#: Talaşlı işlenebilirlik oranı [%], B1112 = 100. Kaldırma hızı 304'ün
#: (45) oranıyla ölçeklenir. Karışık kaynak: düşük güven.
#: engineeringtoolbox d_1450: 304, 316, 4130, 4340, 17-4PH. Alüminyum:
#: B1112 tabanlı Quaker tablosu (6061-T 190, 7075-T 120). Ti-6Al-4V: 20.
MACHINABILITY_PCT = {
    'ss_304': 45.0, 'ss_316': 45.0, 'ss_17_4ph': 48.0, 'steel_4130': 72.0,
    'steel_4340': 57.0, 'aluminum_6061': 190.0, 'al_7075_t6': 120.0,
    'titanium_6al4v': 20.0,
}
MACHINABILITY_REFERENCE = 'ss_304'

#: Kobalt HSS matkap, 304L: (çap mm, kesme hızı m/dk, ilerleme mm/dev).
#: Kaynak: Prodec kılavuzu, hız aralığının alt ucu. Ara çap doğrusal.
DRILL_304_MM = ((1.0, 10.0, 0.05), (3.0, 15.0, 0.10), (5.0, 17.0, 0.12),
                (10.0, 17.0, 0.15), (15.0, 17.0, 0.20), (20.0, 17.0, 0.30),
                (30.0, 17.0, 0.30))

#: Aşındırıcılı su jeti, paslanmaz: (kalınlık mm, hız mm/dk). KMT, 60 hp
#: 90 ksi: 0,5 in 18 in/dk; 1 in 7 in/dk; 2 in 2,5 in/dk. Log-log ara değer.
WATERJET_SPEED_MM = ((0.5 * IN, 18.0 * IN), (1.0 * IN, 7.0 * IN),
                     (2.0 * IN, 2.5 * IN))

# ---------------------------------------------------------------------------
# Stok ölçüleri
# ---------------------------------------------------------------------------
#: Yuvarlak çubuk [mm]. EN 10060 boy dizisi; 100-250 arası 100, 110, 120,
#: 125, 130, 140, 150, 160, 170, 180, 200, 250 voss-edelstahl.com stok
#: listesinde okundu, ötekiler için kaynak doğrulanmadı.
ROUND_BAR_MM = (10, 12, 14, 15, 16, 18, 20, 22, 25, 28, 30, 32, 35, 38, 40,
                42, 45, 48, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105,
                110, 115, 120, 125, 130, 135, 140, 145, 150, 160, 170, 180,
                190, 200, 220, 250)
ROUND_BAR_SOURCE = 'EN 10060 size series; stock partly read at voss-edelstahl.com'

#: Levha kalınlığı [mm]. 3-12 Righton Blackburns, 5-20 Atlas Steels, 6-80
#: Savoy Piping (304L). 20 mm üstündeki ara adımlar: kaynak doğrulanmadı.
PLATE_MM = (3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80)
PLATE_SOURCE = '304L plate stock ranges: Righton Blackburns, Atlas Steels, Savoy'

#: Boru: (NPS, dış çap, et) [mm]. ASME B36.10M/B36.19M ölçüleri,
#: engineeringtoolbox d_42 sayfasından (Sch 40, 80, 160).
PIPE_MM = (
    ('1', 33.401, (3.378, 4.547, 6.35)), ('1-1/4', 42.164, (3.556, 4.851, 6.35)),
    ('1-1/2', 48.26, (3.683, 5.08, 7.137)), ('2', 60.325, (3.912, 5.537, 8.712)),
    ('2-1/2', 73.025, (5.156, 7.01, 9.525)), ('3', 88.9, (5.486, 7.62, 11.1)),
    ('4', 114.3, (6.02, 8.56, 13.487)), ('5', 141.3, (6.553, 9.525, 15.875)),
    ('6', 168.275, (7.112, 10.973, 18.237)), ('8', 219.075, (8.179, 12.7, 23.012)))
PIPE_SCHEDULES = ('Sch 40', 'Sch 80', 'Sch 160')
PIPE_SOURCE = 'ASME B36.10M / B36.19M sizes (engineeringtoolbox.com d_42)'

#: İşlemelik boş çubuk: (dış, iç, temizlenen en büyük dış çap, temizlenen en
#: küçük iç çap) [mm]. Centravis "Hollow Bars" (2018) s. 4-5; iki bağlama
#: biçiminin elverişsiz olanı alınır. Pay tablonun içindedir.
HOLLOW_BAR_MM = (
    (32, 16, 30, 18), (32, 20, 30.1, 21.9), (36, 16, 33.9, 18.1),
    (36, 20, 34, 22), (36, 25, 34.1, 26.9), (40, 20, 37.9, 22.1),
    (40, 25, 38, 27), (40, 28, 38.1, 29.9), (45, 20, 42.8, 22.2),
    (45, 28, 43, 30), (45, 32, 43.1, 33.9), (50, 25, 47.8, 27.2),
    (50, 32, 47.9, 34.1), (50, 36, 48, 38), (56, 28, 53.7, 30.3),
    (56, 30, 53.7, 32.3), (56, 36, 53.9, 38.1), (56, 40, 54, 42),
    (56, 45, 54.1, 46.9), (60, 40, 57.9, 42.1), (60, 45, 58, 47),
    (60, 50, 58.1, 51.9), (63, 32, 60.6, 34.4), (63, 36, 60.7, 38.3),
    (63, 40, 60.8, 42.2), (63, 45, 60.9, 47.1), (63, 50, 61.1, 51.9),
    (65, 54, 63.1, 55.9), (70, 50, 67.9, 52.1), (71, 36, 68.5, 38.5),
    (71, 40, 68.6, 42.4), (71, 45, 68.7, 47.3), (71, 56, 69, 58),
    (71, 60, 69.1, 61.9), (75, 40, 72.5, 42.5), (75, 45, 72.6, 47.4),
    (75, 50, 72.8, 52.2), (75, 56, 72.9, 58.1), (75, 60, 73, 62),
    (80, 40, 77.4, 42.6), (80, 44, 77.5, 46.5), (80, 45, 77.5, 47.5),
    (80, 50, 77.6, 52.4), (80, 56, 77.8, 58.2), (80, 63, 78, 65),
    (85, 45, 82.4, 47.6), (85, 55, 82.6, 57.4), (85, 67, 82.9, 69.1),
    (88, 70, 85.9, 72.1), (90, 50, 87.4, 52.6), (90, 56, 87.5, 58.5),
    (90, 63, 87.7, 65.3), (90, 68, 87.8, 70.2), (90, 71, 87.9, 73.1),
    (90, 75, 88, 77), (95, 50, 92.2, 52.8), (95, 67, 92.7, 69.3),
    (95, 75, 92.9, 77.1), (100, 56, 97.3, 58.7), (100, 63, 97.4, 65.6),
    (100, 71, 97.7, 73.3), (100, 80, 97.9, 82.1), (106, 56, 103.1, 58.9),
    (106, 63, 103.3, 65.7), (106, 71, 103.5, 73.5), (106, 80, 103.7, 82.3),
    (106, 85, 103.9, 87.1), (106, 90, 104, 92), (112, 63, 109.1, 65.9),
    (112, 71, 109.3, 73.7), (112, 80, 109.6, 82.4), (112, 90, 109.8, 92.2),
    (112, 95, 110, 97), (118, 63, 115, 66), (118, 71, 115.2, 73.8),
    (118, 80, 115.4, 82.6), (118, 90, 115.7, 92.3), (118, 95, 115.8, 97.2),
    (125, 71, 122, 74), (125, 80, 122.2, 82.8), (125, 90, 122.5, 92.5),
    (125, 95, 122.6, 97.4), (125, 100, 122.8, 102.2), (132, 71, 128.8, 74.2),
    (132, 80, 129.1, 82.9), (132, 90, 129.3, 92.7), (132, 98, 129.5, 100.5),
    (132, 106, 129.7, 108.3), (140, 80, 136.9, 83.1), (140, 90, 137.1, 92.9),
    (140, 100, 137.4, 102.6), (140, 106, 137.5, 108.5), (140, 112, 137.7, 114.3),
    (150, 80, 146.6, 83.4), (150, 90, 146.9, 93.1), (150, 95, 147, 98),
    (150, 106, 147.3, 108.7), (150, 112, 147.4, 114.6), (150, 118, 147.6, 120.4),
    (150, 125, 147.8, 127.2), (150, 132, 148, 135), (160, 90, 156.6, 93.4),
    (160, 112, 157.2, 114.8), (160, 122, 157.4, 124.6), (160, 132, 157.7, 135.3),
    (170, 100, 166.6, 103.4), (170, 106, 166.8, 109.2), (170, 118, 167.1, 120.9),
    (170, 128, 167.3, 130.7), (170, 130, 167.4, 132.6), (170, 140, 167.7, 143.3),
    (175, 145, 172.7, 148.3), (175, 159, 173, 162), (180, 100, 176.4, 103.6),
    (180, 125, 177, 128), (180, 130, 177.1, 132.9), (180, 140, 177.4, 143.6),
    (180, 150, 177.7, 153.3), (190, 106, 186.3, 109.7), (190, 118, 186.6, 121.4),
    (190, 123, 186.7, 126.3), (190, 132, 186.9, 136.1), (190, 150, 187.4, 153.6),
    (190, 160, 187.7, 163.3), (200, 130, 196.6, 133.4), (200, 140, 196.9, 144.1),
    (200, 150, 197.1, 153.9), (200, 160, 197.4, 163.6), (200, 170, 197.7, 173.3),
    (212, 130, 208.3, 133.7), (212, 150, 208.8, 154.2), (212, 170, 209.3, 173.7),
    (212, 180, 209.6, 183.4), (224, 140, 220.3, 144.7), (224, 180, 221.3, 183.7),
    (236, 150, 232.2, 154.8), (236, 190, 233.2, 193.8), (236, 206, 233.7, 209.3),
    (236, 216, 233.9, 219.1), (236, 220, 234, 223), (240, 220, 237.9, 223.1),
    (240, 224, 238, 227), (250, 200, 247.1, 203.9), (250, 234, 248, 237),
)
HOLLOW_BAR_SOURCE = 'Centravis "Hollow Bars" catalogue (2018), finish-turned size table'

#: Çapta temizleme payı [mm]: Centravis tablosunda anma dış çapı ile en büyük
#: bitmiş çap arasındaki fark (iç çaptan bağlama, 112 x 95 satırı).
CLEANUP_ON_DIAMETER_MM = 2.0
#: Testere/su jeti yüzünde temizleme payı [mm/yüz]: kaynak doğrulanmadı.
CLEANUP_PER_FACE_MM = 2.0
#: Levha kesiminde kenar payı [mm/kenar]: kaynak doğrulanmadı.
PLATE_EDGE_MARGIN_MM = 5.0
#: Dökülen yakıtta uç kesme payı [mm/uç]: kaynak doğrulanmadı.
CAST_TRIM_PER_END_MM = 5.0

#: AS568 iç çapları [inç]: {kesit: (ilk sıra no, (iç çap, ...))}. Simrit
#: AS568 tablosu (allsealsinc.com/simrit-pdfs/AS568.pdf).
AS568_ID_IN = {
    0.070: (4, (
        0.07, 0.101, 0.114, 0.145, 0.176, 0.208, 0.239, 0.301, 0.364, 0.426,
        0.489, 0.551, 0.614, 0.676, 0.739, 0.801, 0.864, 0.926, 0.989,
        1.051, 1.114, 1.176, 1.239, 1.301, 1.364, 1.489, 1.614, 1.739,
        1.864, 1.989, 2.114, 2.239, 2.364, 2.489, 2.614, 2.739, 2.864,
        2.989, 3.239, 3.489, 3.739, 3.989, 4.239, 4.489, 4.739, 4.989,
        5.239)),
    0.103: (102, (
        0.049, 0.081, 0.112, 0.143, 0.174, 0.206, 0.237, 0.299, 0.362,
        0.424, 0.487, 0.549, 0.612, 0.674, 0.737, 0.799, 0.862, 0.924,
        0.987, 1.049, 1.112, 1.174, 1.237, 1.299, 1.362, 1.424, 1.487,
        1.549, 1.612, 1.674, 1.737, 1.799, 1.862, 1.925, 1.987, 2.05, 2.112,
        2.175, 2.237, 2.3, 2.362, 2.425, 2.487, 2.55, 2.612, 2.675, 2.737,
        2.8, 2.862, 2.987, 3.237, 3.487, 3.737, 3.987, 4.237, 4.487, 4.737,
        4.987, 5.237, 5.487, 5.737, 5.987, 6.237, 6.487, 6.737, 6.987,
        7.237, 7.487, 7.737, 7.987, 8.237, 8.487, 8.737, 8.987, 9.237,
        9.487, 9.737)),
    0.139: (201, (
        0.171, 0.234, 0.296, 0.359, 0.421, 0.484, 0.546, 0.609, 0.671,
        0.734, 0.796, 0.859, 0.921, 0.984, 1.046, 1.109, 1.171, 1.234,
        1.296, 1.359, 1.421, 1.484, 1.609, 1.734, 1.859, 1.984, 2.109,
        2.234, 2.359, 2.484, 2.609, 2.734, 2.859, 2.984, 3.109, 3.234,
        3.359, 3.484, 3.609, 3.734, 3.859, 3.984, 4.109, 4.234, 4.359,
        4.484, 4.609, 4.734, 4.859, 4.984, 5.109, 5.234, 5.359, 5.484,
        5.609, 5.734, 5.859, 5.984, 6.234, 6.484, 6.734, 6.984, 7.234,
        7.484, 7.734, 7.984, 8.234, 8.484, 8.734, 8.984, 9.234, 9.484,
        9.734, 9.984, 10.484, 10.984, 11.484, 11.984, 12.984, 13.984,
        14.984, 15.955, 16.955, 17.955)),
    0.210: (309, (
        0.412, 0.475, 0.537, 0.6, 0.662, 0.725, 0.787, 0.85, 0.912, 0.975,
        1.037, 1.1, 1.162, 1.225, 1.287, 1.35, 1.475, 1.6, 1.725, 1.85,
        1.975, 2.1, 2.225, 2.35, 2.475, 2.6, 2.725, 2.85, 2.975, 3.1, 3.225,
        3.35, 3.475, 3.6, 3.725, 3.85, 3.975, 4.1, 4.225, 4.35, 4.475, 4.6,
        4.725, 4.85, 4.975, 5.1, 5.225, 5.35, 5.475, 5.6, 5.725, 5.85,
        5.975, 6.225, 6.475, 6.725, 6.975, 7.225, 7.475, 7.725, 7.975,
        8.225, 8.475, 8.725, 8.975, 9.225, 9.475, 9.725, 9.975, 10.475,
        10.975, 11.475, 11.975, 12.975, 13.975, 14.975, 15.955, 16.955,
        17.955, 18.955, 19.955, 20.955, 21.955, 22.94, 23.94, 24.94,
        25.94)),
    0.275: (425, (
        4.475, 4.6, 4.725, 4.85, 4.975, 5.1, 5.225, 5.35, 5.475, 5.6, 5.725,
        5.85, 5.975, 6.225, 6.475, 6.725, 6.975, 7.225, 7.475, 7.725, 7.975,
        8.475, 8.975, 9.475, 9.975, 10.475, 10.975, 11.475, 11.975, 12.475,
        12.975, 13.475, 13.975, 14.475, 14.975, 15.475, 15.955, 16.455,
        16.955, 17.455, 17.955, 18.455, 18.955, 19.455, 19.955, 20.955,
        21.955, 22.94, 23.94, 24.94, 25.94)),
}
AS568_SOURCE = 'AS568 sizes, Simrit table (allsealsinc.com)'

# ---------------------------------------------------------------------------
# Tolerans, yüzey, muayene, süreç
# ---------------------------------------------------------------------------
#: Genel torna yüzeyi Ra [µm] (Misumi teknik kılavuzu: Ra 3,2 torna/freze).
GENERAL_RA_UM = 3.2
#: Delik boyu / takım çapı sınırları (Sandvik Coromant, içten tornalama):
#: çelik, karbür, sönümlü çelik katere.
BORING_OVERHANG = {'steel': 4.0, 'carbide': 6.0, 'damped': 10.0}
#: Isıl parçalar arasındaki yapıştırma boşluğu [mm] (NASA SP-8115 s. 93:
#: 5-30 mil).
THERMAL_BOND_GAP_MM = (0.005 * IN, 0.030 * IN)
#: Fenolik kürü (NASA SP-8115 s. 59).
PHENOLIC_CURE = {
    'hydroclave': {'pressure_bar': 1000 * 0.0689475729, 'temperature_k': 427.6,
                   'dwell_h': 2.0},
    'autoclave': {'pressure_bar': 250 * 0.0689475729, 'temperature_k': 427.6,
                  'dwell_h': 2.0},
    'source': 'NASA SP-8115 (1975) p. 59: 1000 / 250 psia, 310 F, 2 h; '
              'post-cure 350 F 12 h or 300 F 24 h'}
#: Bağlayıcı kürü (NASA SP-8075: 311-333 K, birkaç gün).
BINDER_CURE = {'temperature_k': (311.0, 333.0), 'duration': 'a few days',
               'source': 'NASA SP-8075 (1971): composite binders 100-140 F '
                         'over a period of a few days'}
#: Oksitleyici temizliği (CGA G-4.1-1985 §11.2.6): 500 mg/m².
OXIDIZER_CLEAN = {'residue_limit_mg_m2': 500.0,
                  'source': 'CGA G-4.1-1985 sec. 11.2: white light, '
                            'ultraviolet and wipe tests; about 500 mg/m2'}
#: Sınama basıncının alt sınırı (NASA SP-8025 s. 83): 1,05 x MEOP.
PROOF_FLOOR_SP8025 = 1.05


def rate(name):
    """``name`` satırının çözülmüş kopyası (``value/low/high`` sayı ya da
    ``None``). Ortak satır her çağrıda katı motor tablosundan okunur."""
    r = dict(RATES[name], name=name)
    path = r.pop('shared', None)
    if path is None:
        return r
    from hrma.engines.solid_rocket_engine import SOLID_COST_PARAMS
    v = SOLID_COST_PARAMS
    for p in path:
        v = v[p]
    lo, hi = r.pop('low_ratio'), r.pop('high_ratio')
    return dict(r, value=float(v), low=float(v) * lo, high=float(v) * hi,
                shared=True)


__all__ = [n for n in list(globals()) if n.isupper()] + ['rate']

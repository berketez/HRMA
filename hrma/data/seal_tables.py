"""Conta (O-ring) ve oluk tabloları — TEK KAYNAK (V308 PARÇA-ISIL; F-CAD-6).

Bu modül yalnız VERİ taşır; seçim ve denetim ``hrma.analysis.part_seals``te.
Sayılar kaynağın kendi birimindedir (inç, psi, °F) ve öyle saklanır: aktarım
hatası kaynakla göz göze karşılaştırılabilsin. mm değerine TEK yerde
(``inch_to_mm``) çevrilir.

KAYNAKLAR (hepsi sayfa GÖRÜNTÜSÜNDEN okundu, 22 Ara 2026; OCR metni bozuk)
-------------------------------------------------------------------------
* NASA SP-125 (Huzel & Huang, 1967) Tablo 9-5, 9-6 (basılı s. 366, 367 / PDF
  375, 376) ve Tablo 7-5 (basılı s. 290 / PDF 299).
* NASA SP-8119 (1976) Tablo V (basılı s. 109 / PDF 119) ve Tablo VI (basılı
  s. 115 / PDF 125).
* Parker O-Ring Handbook 5700, Design Chart 4-1 "Industrial Static Seal
  Glands": üreticinin sayfası, All Seals Inc. sitesindeki yeniden basım
  (allsealsinc.com/pdfs/Static-oring-glands.pdf). Parker'ın kendi sitesi
  otomatik okumaya 403 döndü; baskı yılı sayfada yazmıyor.

AKTARIM BEKÇİSİ
---------------
Üç oluk tablosu da "en az sıkıştırma" sütununu ayrıca basar ve bu sütun öteki
iki sütundan türer: ``d_min − oluk_derinliği_max``. 5 kesit x 3 tablo bu
özdeşliği tutmuyorsa bir hane yanlış aktarılmıştır
(``tests/test_v308_parca_isil_conta.py``).
"""

#: 1 inç [mm] (tanım; ISO 80000-3).
INCH_MM = 25.4


def inch_to_mm(value_in):
    """İnç -> mm (tek çevrim)."""
    return float(value_in) * INCH_MM


def fahrenheit_to_kelvin(value_f):
    """°F -> K (tanım)."""
    return (float(value_f) + 459.67) * 5.0 / 9.0


#: O-ring kesitleri [inç]: anahtar = gerçek kesit çapı. ``tol`` SP-125 Tablo
#: 9-5 / 7-5, SP-8119 Tablo V ve Parker 4-1'de AYNI basılıdır.
ORING_SECTIONS_IN = {
    0.070: {'nominal': '1/16', 'tol': 0.003, 'as568a_series': '004-050'},
    0.103: {'nominal': '3/32', 'tol': 0.003, 'as568a_series': '102-178'},
    0.139: {'nominal': '1/8', 'tol': 0.004, 'as568a_series': '201-284'},
    0.210: {'nominal': '3/16', 'tol': 0.005, 'as568a_series': '309-395'},
    0.275: {'nominal': '1/4', 'tol': 0.006, 'as568a_series': '425-475'},
}

#: Flanş YÜZ oluğu — SP-125 Tablo 9-5 [inç]. ``depth`` = a (± ``depth_tol``),
#: ``width`` = b, ``radius`` = r, ``min_squeeze`` = basılı sütun.
FACE_GLAND_SP125_IN = {
    0.070: {'min_squeeze': 0.017, 'depth': 0.045, 'depth_tol': 0.005,
            'width': 3.0 / 32.0, 'radius': 1.0 / 64.0},
    0.103: {'min_squeeze': 0.020, 'depth': 0.075, 'depth_tol': 0.005,
            'width': 9.0 / 64.0, 'radius': 1.0 / 64.0},
    0.139: {'min_squeeze': 0.025, 'depth': 0.105, 'depth_tol': 0.005,
            'width': 3.0 / 16.0, 'radius': 1.0 / 32.0},
    0.210: {'min_squeeze': 0.030, 'depth': 0.170, 'depth_tol': 0.005,
            'width': 9.0 / 32.0, 'radius': 1.0 / 32.0},
    0.275: {'min_squeeze': 0.039, 'depth': 0.225, 'depth_tol': 0.005,
            'width': 3.0 / 8.0, 'radius': 1.0 / 16.0},
}
#: Yüz oluğunda conta yüzeyi pürüzlülüğü (SP-125 Tablo 9-5, f1 = f2).
FACE_GLAND_FINISH_RMS = 64

#: Radyal (çapsal sıkıştırmalı) STATİK oluk — SP-125 Tablo 7-5 [inç].
#: ``gland`` = C (tolerans +0,000 / −0,005), ``length`` = D,
#: ``clearance_max`` = 2E en büyük çapsal boşluk.
RADIAL_GLAND_SP125_IN = {
    0.070: {'min_squeeze': 0.015, 'gland': 0.052, 'length': 3.0 / 32.0,
            'radius': 1.0 / 64.0, 'clearance_max': 0.005},
    0.103: {'min_squeeze': 0.017, 'gland': 0.083, 'length': 9.0 / 64.0,
            'radius': 1.0 / 64.0, 'clearance_max': 0.005},
    0.139: {'min_squeeze': 0.022, 'gland': 0.113, 'length': 3.0 / 16.0,
            'radius': 1.0 / 32.0, 'clearance_max': 0.006},
    0.210: {'min_squeeze': 0.032, 'gland': 0.173, 'length': 9.0 / 32.0,
            'radius': 3.0 / 64.0, 'clearance_max': 0.007},
    0.275: {'min_squeeze': 0.049, 'gland': 0.220, 'length': 3.0 / 8.0,
            'radius': 1.0 / 16.0, 'clearance_max': 0.008},
}

#: Radyal statik oluk — Parker 5700 Design Chart 4-1 [inç]; her alan
#: (en küçük, en büyük). ``width`` anahtarı = yedek halka sayısı.
RADIAL_GLAND_PARKER_IN = {
    0.070: {'gland': (0.050, 0.052), 'squeeze': (0.015, 0.023),
            'clearance': (0.002, 0.005), 'radius': (0.005, 0.015),
            'width': {0: (0.093, 0.098), 1: (0.138, 0.143),
                      2: (0.205, 0.210)}},
    0.103: {'gland': (0.081, 0.083), 'squeeze': (0.017, 0.025),
            'clearance': (0.002, 0.005), 'radius': (0.005, 0.015),
            'width': {0: (0.140, 0.145), 1: (0.171, 0.176),
                      2: (0.238, 0.243)}},
    0.139: {'gland': (0.111, 0.113), 'squeeze': (0.022, 0.032),
            'clearance': (0.003, 0.006), 'radius': (0.010, 0.025),
            'width': {0: (0.187, 0.192), 1: (0.208, 0.213),
                      2: (0.275, 0.280)}},
    0.210: {'gland': (0.170, 0.173), 'squeeze': (0.032, 0.045),
            'clearance': (0.003, 0.006), 'radius': (0.020, 0.035),
            'width': {0: (0.281, 0.286), 1: (0.311, 0.316),
                      2: (0.410, 0.415)}},
    0.275: {'gland': (0.226, 0.229), 'squeeze': (0.040, 0.055),
            'clearance': (0.004, 0.007), 'radius': (0.020, 0.035),
            'width': {0: (0.375, 0.380), 1: (0.408, 0.413),
                      2: (0.538, 0.543)}},
}

#: Yedek halka varken oluk derinliği bu oranda artırılabilir (Parker 5700,
#: Design Chart 4-1 dipnotu: "gland depth may be increased up to 5%").
#: KAYNAK DOĞRULANMADI: dipnot okunan yeniden basımda yok, arama alıntısından.
#: Bağımsız tutarlılık: bu pay ile derinlik SP-8119'un yedek halkalı bandına
#: beş kesitte de girer.
PARKER_BACKUP_DEPTH_FACTOR = 1.05

#: Statik contada önerilen sıkıştırma bandı [%] — SP-8119 Tablo V;
#: %sıkıştırma = (D − d)/D x 100 (D serbest kesit, d oluk derinliği).
SQUEEZE_BAND_SP8119_PCT = {
    0.070: {'face': (19.0, 32.0), 'radial': (16.5, 26.0),
            'radial_backup': (13.4, 28.0)},
    0.103: {'face': (20.0, 30.0), 'radial': (16.0, 22.5),
            'radial_backup': (9.0, 16.0)},
    0.139: {'face': (20.0, 30.0), 'radial': (16.3, 22.4),
            'radial_backup': (8.5, 15.0)},
    0.210: {'face': (21.0, 30.0), 'radial': (16.0, 21.0),
            'radial_backup': (8.0, 13.5)},
    0.275: {'face': (21.0, 29.0), 'radial': (15.6, 20.0),
            'radial_backup': (10.0, 15.0)},
}
#: Yedek halkasız radyal contanın basınç sınırı [psi] (SP-8119 Tablo V;
#: SP-125 s. 289 da statik contada 1500 psi üstünde yedek halka ister).
RADIAL_NO_BACKUP_MAX_PSI = 1500.0
#: Yedek halkalı radyal contanın DOĞRULANMIŞ basınç sınırı [psi] (SP-8119
#: Tablo V: üstünde doğrulama deneyi gerekir).
RADIAL_BACKUP_VERIFIED_MAX_PSI = 3000.0
#: Radyal olukta yedek halka sayısı: O-ring'in İKİ yanına (SP-8119 s. 50,
#: 107: ters montaj hatasını önlemek için).
BACKUP_RING_COUNT = 2

#: Bileşik sertliği [Shore A] ⟷ akışkan basıncı üst sınırı [psi] (SP-125
#: Tablo 7-5 alt kutusu). Son satırın üst sınırı yoktur.
HARDNESS_BY_PRESSURE_PSI = ((1000.0, 70), (2000.0, 80), (None, 90))

#: Elastomer O-ring'in flanş bağlantısında sıcaklık bandı [°F] ve ulaşılmış
#: basınç [psi] (SP-125 s. 366). SP-8119 s. 49 uzun süreli bandı −80…+450 °F
#: verir; dar olan kullanılır.
ELASTOMER_SERVICE_F = (-60.0, 400.0)
ELASTOMER_FLANGE_MAX_PSI = 3000.0
#: Metal (içi boş paslanmaz) O-ring: sıcaklık [°F] ve basınç [psi] (SP-125
#: s. 366; kriyojenikte Kel-F / Teflon kaplama).
METAL_ORING_SERVICE_F = (-430.0, 2000.0)
METAL_ORING_MAX_PSI = 4000.0

#: Metal O-ring flanş oluğu — SP-125 Tablo 9-6 [inç]. Satır: (anma dış çapı,
#: halka dış çapı, boru çapı, et, D2 en çok, D3, oluk derinliği a).
#: DİKKAT: kaynağın 6 inç satırı halka dış çapını 5,000 basar; aynı satırın
#: D2 = 5,801 ve D3 = 6,005 değerleri 6,000 ister (baskı hatası). Seçim
#: boru çapı ve oluk ölçülerinden yapılır, o hane kullanılmaz.
METAL_ORING_SP125_IN = (
    (1.0, 1.000, 0.061, 0.009, 0.867, 1.005, 0.042),
    (1.5, 1.500, 0.061, 0.009, 1.367, 1.505, 0.042),
    (2.0, 2.000, 0.061, 0.009, 1.867, 2.005, 0.042),
    (2.5, 2.500, 0.061, 0.011, 2.367, 2.505, 0.042),
    (3.0, 3.000, 0.061, 0.011, 2.867, 3.005, 0.042),
    (4.0, 4.000, 0.094, 0.011, 3.801, 4.005, 0.075),
    (5.0, 5.000, 0.094, 0.011, 4.801, 5.005, 0.075),
    (6.0, 5.000, 0.094, 0.011, 5.801, 6.005, 0.075),
    (8.0, 8.000, 0.124, 0.011, 7.741, 8.005, 0.105),
    (10.0, 10.000, 0.124, 0.011, 9.741, 10.005, 0.105),
    (15.0, 15.000, 0.124, 0.011, 14.741, 15.005, 0.105),
    (20.0, 20.000, 0.124, 0.011, 19.741, 20.005, 0.105),
    (30.0, 30.000, 0.124, 0.011, 29.741, 30.005, 0.105),
)
#: Metal O-ring conta yüzeyi pürüzlülüğü (SP-125 Tablo 9-6, f1).
METAL_ORING_FINISH_RMS = 32

#: Akışkan -> önerilen elastomerler (SP-8119 Tablo VI). Boş demet = "do not
#: use elastomer". Tabloda OLMAYAN akışkan için hüküm verilmez.
ELASTOMERS_BY_FLUID = {
    'a50': ('ethylene_propylene', 'butyl'),
    'gh2': ('ethylene_propylene', 'butyl'),
    'lh2': (),
    'mmh': ('butyl',),
    'n2h4': ('ethylene_propylene', 'butyl'),
    'rp1': ('nitrile', 'fluorocarbon', 'neoprene'),
    'udmh': ('ethylene_propylene', 'butyl'),
    'ctf': ('neoprene',),
    'lf2': (),
    'h2o2': ('fluorocarbon', 'chlorosulfonated_polyethylene'),
    'irfna': ('fluorocarbon',),
    'n2o4': ('resin_cured_butyl', 'af_e_124'),
    'go2': ('fluorocarbon',),
    'lox': (),
    'helium': ('ethylene_propylene', 'butyl'),
    'gn2': ('nitrile', 'fluorocarbon'),
    'ln2': (),
}
#: HRMA itici adı -> ``ELASTOMERS_BY_FLUID`` anahtarı.
FLUID_ALIASES = {
    'rp-1': 'rp1', 'kerosene': 'rp1', 'hydrazine': 'n2h4',
    'aerozine50': 'a50', 'aerozine_50': 'a50', 'a-50': 'a50',
    'h2o2_90': 'h2o2', 'h2o2_98': 'h2o2', 'hydrogen_peroxide': 'h2o2',
    'liquid_oxygen': 'lox', 'o2': 'lox', 'gox': 'go2',
    'nto': 'n2o4', 'mon3': 'n2o4', 'mon25': 'n2o4', 'h2': 'lh2',
    'hydrogen': 'lh2', 'liquid_hydrogen': 'lh2', 'fluorine': 'lf2',
}

#: ``STANDARD_TABLES`` satırları: birleştirme kartı bunları
#: ``motor_assembly.STANDARD_TABLES``e AYNEN ekler (alan adları o tablonun:
#: text / citation / page / confidence).
SEAL_STANDARD_TABLES = {
    'SP125_TABLE_9_5': {
        'text': 'elastomer O-ring flange (face) groove: width, bottom radius '
                'and minimum squeeze by cross section',
        'citation': 'NASA SP-125 (Huzel & Huang, 1967) Table 9-5',
        'page': 'p. 366 (PDF p. 375)', 'confidence': 'page_image_read'},
    'SP125_TABLE_9_6': {
        'text': 'metal O-ring flange groove: tube diameter, wall, groove '
                'diameters and depth',
        'citation': 'NASA SP-125 (Huzel & Huang, 1967) Table 9-6',
        'page': 'p. 367 (PDF p. 376)', 'confidence': 'page_image_read'},
    'SP125_TABLE_7_5': {
        'text': 'diametral-squeeze O-ring gland (static column), maximum '
                'diametral clearance and compound hardness by pressure',
        'citation': 'NASA SP-125 (Huzel & Huang, 1967) Table 7-5',
        'page': 'p. 290 (PDF p. 299)', 'confidence': 'page_image_read'},
    'SP8119_TABLE_V': {
        'text': 'recommended squeeze band of static elastomeric O-rings and '
                'pressure limits with and without backup rings',
        'citation': 'NASA SP-8119 (1976) Table V',
        'page': 'p. 109 (PDF p. 119)', 'confidence': 'page_image_read'},
    'SP8119_TABLE_VI': {
        'text': 'elastomers recommended by propellant and service fluid',
        'citation': 'NASA SP-8119 (1976) Table VI',
        'page': 'p. 115 (PDF p. 125)', 'confidence': 'page_image_read'},
    'PARKER_5700_CHART_4_1': {
        'text': 'static O-ring gland depth, diametral clearance and groove '
                'width with 0 / 1 / 2 backup rings',
        'citation': 'Parker O-Ring Handbook 5700, Design Chart 4-1 '
                    '(industrial static seal glands)',
        'page': 'Design Chart 4-1; distributor reprint '
                '(allsealsinc.com), handbook edition not stated',
        'confidence': 'page_image_read_reprint'},
}

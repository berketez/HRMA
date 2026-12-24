"""Korelasyon bekçileri (v2.5.0 G4) — taban-dondurma + kötüleşme kapıları.

Amaç: gerçek-deney korelasyon istatistiği SESSİZCE kötüleşemez (ya da
şüpheli biçimde ani iyileşemez). Taban, 2026-07-18 fizik düzeltmeleri
(gox oksitleyici dalı, HTPB/parafin Hf, merkezi burn_rate_db, adaptör
flux_mode='ox', t4l-12 anomali bayrağı) SONRASI tam koşudan donduruldu.

Bekçi mantığı (ARGE spec 5.2 + Berke onaylı K kararları):
1. DB içerik hash'i dondurulur: hash değiştiyse 'DB mi değişti fizik mi'
   ayrımı yapılamaz — test, tabanın BİLİNÇLİ güncellenmesini ister.
2. Hücre başına kötüleşme kapısı: medAPE ve |bias|, taban x1.25 (+küçük
   tabanlar için mutlak pay) üstüne çıkamaz.
3. Fizik tavanları (mutlak, onaylı): hibrit c* medAPE <= %5, sıvı Isp_vac
   <= %5, katı burn_rate (in-sample) <= %5. Pc / regresyon / Isp hücreleri
   İÇİN MUTLAK TAVAN YOK — bunlar dokümante model-formu sınırlarıdır
   (teorik c* zinciri, tek a-n seti, düşük-akı rejimi; bkz.
   VALIDATION_STATUS.md); yalnız taban-kötüleşme kapısıyla izlenir.
4. Aşırı-iyileşme UYARISI: medAPE tabanın yarısının altına inerse test
   KIRMAZ ama uyarır — ani 'mucize' iyileşme çoğu kez dongusellik
   (ölçümün tahmine sızması) işaretidir; elle incelenmelidir.
5. Kayıt sayıları: hücre n'i tabanın altına düşemez (kayıtlar sessizce
   istatistikten damlayamaz); runner_errors boş kalmalı.

Dürüstlük notları:
- solid burn_rate hücresi IN-SAMPLE'dır (katsayılar aynı veri setinin
  kaynak fitinden; bkz. hrma/data/burn_rate_db.py) — %0.5 medAPE bağımsız
  tahmin becerisi DEĞİLDİR, implementasyon doğrulamasıdır. Bu bilgi artık
  makine-okunur: hücrede n_in_sample alanı (F007, 2026-07-27).
- hibrit isp tabanı (%9.1) önceki sürümdeki %3.0'dan YÜKSEKTİR:
  eski değer, c* eksiği ile CF fazlasının birbirini iptal etmesiydi
  (2026-07-18 incelemesi). Taban dürüst değerden donduruldu.
- F022 (2026-07-27): eski tabandaki ("hybrid", "thrust") hücresi BİLEREK
  KALDIRILDI. thrust = mdot_kayıt*g0*Isp_model olduğundan thrust hatası isp
  hatasının cebirsel kopyasıydı (18 ortak testte |isp_err - thrust_err|
  maks 0.055 yüzde puanı); adaptör artık zincirdeki ilk ölçülen halkayı
  (isp) skorlayıp kalanını derived_bases ile skor dışı bırakıyor. Ayrı bir
  test hücrenin GERİ GELMEMESİNİ garantiler (test_f022_thrust_cell_absent).

Koşu maliyeti: tam korelasyon ~15-20 s (module-scoped fixture, tek koşu).
"""

import warnings

import pytest

from hrma.validation.correlation_runner import run_correlation

# --- Dondurulmuş taban (2026-07-18, adaptör v1 + fizik düzeltmeleri)
# Hash güncellemesi (2026-07-18 akşamı, veri genişletme dalgası): 136 -> 199
# kayıt (63 yeni hibrit: Cardillo 2023, Battista 2019, Scaramuzzino/Carmicino
# 2013, Heydari 2017, HPDP 2003, AMROC DM-01, Sims 1998, Knowles 2004).
# ANA İSTATİSTİK SETİ DEĞİŞMEDİ: yeni kayıtların 59'u insufficient_inputs
# (kaynaklar port/boğaz çapını yayımlamamış veya büyük-ölçek İngiliz-birim
# nokta yolu adaptör v2 işi), 4'ü (Heydari S4A1 swirl serisi) v1 eksenel
# model kapsamı dışı — 2026-09-05'e kadar ANOMALİ bayrağıyla, o tarihten
# sonra kendi `model_scope` bloğuyla (P10B2-06) izlenir. BASELINE değerleri
# her iki düzende de aynı kaldı.
# Hash güncellemesi (2026-07-23, dünya-çapı genişletme): 199 -> 209 kayıt.
# 10 yeni GERÇEK sıvı motor eklendi (kaynaklı, çoğu birincil ajans belgesi):
# LE-9/LE-7A/LE-5B-2/LE-5B-3 (JAXA-MHI), NK-33/RD-180/RD-0120 (Rusya),
# Vinci (ESA/ArianeGroup), RS-68 (ABD), CE-20 (ISRO). Sıvı vakum Isp örneklemi
# n=4 -> n=14'e, 6 ülkeye çıktı — dış denetimin "n çok küçük" eleştirisine
# yanıt. Ana istatistik iyileşti/genişledi, aşağıda BILINÇLI güncellendi.
# Hash güncellemesi (2026-08-18, F3 yayımlanmış-veri korelasyon döngüsü):
# 209 -> 212 kayıt. Nakka Kappa kampanyasından 3 TAM katı static_fire kaydı
# eklendi (KDX-002 / KSB-001 / KSB-002 — geometri + itki-zaman eğrisi +
# kütle + impuls/Isp). Tam-katı motor yolu İLK KEZ koşuyor: KSB-002 ana
# katmanda 5 yeni (solid, X) hücresi n=1 açtı; KDX-002 low-confidence
# katmanında (tane boyu kardeş-test çıkarımı, kayıt extraction_note'unda
# gerekçeli); KSB-001 anomaly bayraklı (tutuşma gecikmesi + basınç hattı
# tıkanması). MEVCUT BASELINE HÜCRELERİ DEĞİŞMEDİ (ölçüldü: solid burn_rate
# n=27, bias -0.42, medAPE 0.51 aynı). Yeni hücrelerin bantları
# tests/test_f3_yayimlanmis_korelasyon.py'de ayrıca kilitlidir.
# Hash güncellemesi (2026-09-05, P10B2-06 — model kapsamı ⟷ veri anomalisi
# ayrımı): kayıt SAYISI ve hiçbir ÖLÇÜLEN SAYI değişmedi (212 kayıt aynı).
# Değişen yalnız dört Heydari S4A1 swirl kaydının SINIFLANDIRMA metadatası:
# gerekçe metni birebir korunarak `anomaly` bloğundan yeni `model_scope`
# bloğuna taşındı (kaydın kendi notu zaten "HRMA v1 EKSENEL hibrit modelinin
# kapsamı dışında" diyordu — yani deneyin değil MODELİN sınırı). ÖLÇÜLDÜ
# (docs/scofield/raw/OH/D23/app-api/a1/{once,sonra}_p10b2_06.json):
# aşağıdaki BASELINE hücrelerinin n / bias / medAPE değerleri BİT AYNI kaldı;
# değişen tek şey dışlamanın GEREKÇESİ ve GÖRÜNÜRLÜĞÜ.
# Hash güncellemesi (2026-11-04, V306/ÖLÇÜT kalem 4 — RL10 kayıt düzeltmesi):
# 212 kayıt aynı; altı ``liq-rl10a33a-*`` kaydında ``geometry`` alanı
# ``throat_diameter_in`` -> ``throat_radius_in`` (nominal-spec'te ayrıca
# ``chamber_diameter_in`` -> ``chamber_radius_in``) adlandırıldı ve künyeye
# erratum yazıldı; SAYILAR (2.47 / 5.13 in) kaynakta basıldığı gibi. Kaynak:
# NASA TM-107318 Ek E Şekil E1 ekseni 'Radius of Chamber/Nozzle Inner Wall';
# Tablo 2.5.1'in 'Diameter' etiketi kaydın kendi F/Pc'siyle C_F,vak = 7,25
# veriyordu (bekçi: tests/test_v306_olcut_rl10_kayit.py). Sıvı adaptörü
# geometride yalnız genişleme oranı ve çevrimi okur. ÖLÇÜLDÜ
# (docs/scofield/raw/OH/V306/olcut/rl10/{once,sonra}_korelasyon.json): db
# hash dışındaki deterministic_view sha256 BİT AYNI (74c76f7b…), yani
# aşağıdaki BASELINE hücreleri ve her kayıt sonucu değişmedi.
# Hash güncellemesi (2026-11-16, V307 KATI-DOĞRULAMA faz 2, ana model kararları
# 2-4): 212 -> 220 kayıt. (a) 6 NASA-CR-158815 (JPL 79-29) 70-lb BATES statik
# ateşlemesi eklendi (AN/AP/Al/HTPB ve HMX'li türevi; kendi itici
# özellikleriyle koşar, tane ölçüsü ve gamma/M 'türetildi' diye işaretli);
# (b) 2 kısmi, KOŞMAYAN tanım/kaynak kaydı (AEDC FW-4S, S-5K); (c) üç Kappa
# kaydında ölçülen süre alanı 'burn_time_s' -> 'action_time_5pct_s' (değer
# aynı; yüzde 5 eşikli etki süresi, HRMA'nın web tükenme süresiyle eş tanımlı
# değil); (d) KSB-001/002'ye model_scope (kapsam ölçütü hata büyüklüğünden
# bağımsız: KNSB motor içi üçgen profil tek üslü yasa kapsamı dışında).
# Katı istatistiği artık itici ailesine göre AYRI hücrelerde. MEVCUT BASELINE
# HÜCRELERİ DEĞİŞMEDİ (ölçüldü: solid [sugar] burn_rate n=27, bias -0.4,
# medAPE 0.5; hibrit ve sıvı satırları VALIDATION_STATUS önce/sonra farkında
# bit aynı). Kanıt: docs/scofield/raw/OH/V307/kati-dogrulama/RAPOR.md (faz 2).
# Hash güncellemesi (2026-11-17, ana model; V307/SIVI-ORTAM §9-6 bulgusu):
# liq-vinci-ariane6-spec genişleme oranı 240 -> 174, çıkış çapı 1,84 -> 1,82 m.
# Kayıt ε 240 (açılır lüle sürümü, Ø ~2,15 m) ile 1,84 m çıkışı birlikte
# taşıyordu; kaydın kendi tanımladığı sabit kompozit uzatma IAC-17-C4.1
# özetinde Ø1820 mm, Σ 174. Kayıt yolunda Vinci Isp_vak sapması +%0,62 ->
# -%0,19. Hücre ölçümü (önce -> sonra, aynı ağaç): liquid isp_vac n 14 -> 14,
# bias +0,747 -> +0,688, medAPE 0,869 -> 0,869; isp_sl ve thrust_vac aynı.
# BASELINE hücreleri DEĞİŞMEDİ (kapı içinde). Kanıt:
# docs/scofield/raw/OH/V307/ana-model/vinci_kayit_duzeltmesi_2026-11-17.md
# Hash güncellemesi (2026-12-23, V310/A11 kalem 4): 220 -> 226 kayıt.
# NASA-CR-158815'in kalan altı 70-lb BATES koşusu (AN-59: E-1454/1456, kuramsal
# T_f/c* raporda yok -> koşmaz; ANH-12: E-1466/1467; ANH-33: E-1489/1490).
# Etki süresi ('action_time') artık eş tanımla skorlanır, 'in_sample' bayraklı
# (kuyruk parametresi aynı koşulardan). Ölçüldü (önce -> sonra): solid
# [an_hmx_ap_al_htpb] isp n 2 -> 6, bias +7,25 -> +6,61, medAPE 7,25; web süresi
# n 6, bias -4,20; solid [sugar] burn_rate n 27, bias -0,42, medAPE 0,51 aynı.
# BASELINE hücreleri DEĞİŞMEDİ. Kanıt: docs/scofield/raw/OH/V310/kati-dogruluk.
# Hash güncellemesi (2026-12-22, HTPB bağlaması, 3.1.0 karar K1): 31 Rezaei
# 2018 kaydı düzeltildi. Kaynak oda basıncını GÖSTERGE bildiriyor (ortam 0,872
# bar, kayda ``chamber_pressure_reference`` yazıldı), test 62 ve sonrasında
# boğaz 9,0 mm, çıkış çapı 22,4 mm (makalede yazılıydı, girilmemişti), test
# 67'nin c*'ı 1487 değil 1587 m/s. HTPB katsayısı da aynı anda düzeldi, bu
# yüzden beş hibrit hücrenin dördü bilinçle SIKILAŞTIRILDI (aşağıda; önceki
# değer yanında). c* hücresi değişmedi: −%2,4, beyanlı kırmızı durur.
# Ölçüm ve gerekçe: tools/hibrit_dogruluk/RAPOR.md §1, §5; aynı özet.
# Birleşik özet (23 Ara 2026, sayı hattı): iki değişiklik birlikte.
EXPECTED_DB_HASH = (
    "09be489db5722e55b875a557b7754ecc2beb3aa81e9fe9a041a0c7836cda80bb")

# (motor, quantity) -> (bias_pct, median_ape_pct, n)
BASELINE = {
    ("hybrid", "c_star"): (0.1, 2.3, 18),
    ("hybrid", "chamber_pressure"): (13.6, 6.5, 35),     # önce 16,8 / 13,8
    ("hybrid", "isp"): (5.9, 5.9, 18),                   # önce 9,6 / 9,1
    ("hybrid", "port_diameter_final"): (0.15, 0.8, 18),  # önce −9,4 / 10,1
    ("hybrid", "regression_rate"): (0.7, 4.7, 35),       # önce −20,2 / 35,1
    # ("hybrid", "thrust") tabanı F022 ile bilinçli kaldırıldı (üstteki not).
    # 2026-07-23 dünya-çapı genişletme: n=4 -> n=14 (6 ülke). medAPE %2.8 ->
    # %1.20, bias +0.93. Örneklem 3.5 kat büyüdü ve hata düştü — taban bilinçli
    # sıkılaştırıldı. isp_sl de artık skorlanıyor (n=4).
    ("liquid", "isp_vac"): (0.93, 1.20, 14),
    ("liquid", "isp_sl"): (2.03, 2.06, 4),
    ("liquid", "thrust_vac"): (-0.39, 0.16, 4),
    ("solid", "burn_rate"): (-0.4, 0.5, 27),
}

# Mutlak fizik tavanları (medAPE %, Berke onaylı hedef hücreler)
PHYSICS_CEILING_MEDAPE = {
    ("hybrid", "c_star"): 5.0,
    ("liquid", "isp_vac"): 5.0,
    ("solid", "burn_rate"): 5.0,  # in-sample; bkz. modül docstring
}

DEGRADE_FACTOR = 1.25   # taban x1.25 kötüleşme kapısı
MEDAPE_ABS_SLACK = 1.0  # küçük tabanlarda mutlak pay (yüzde puanı)
BIAS_ABS_SLACK = 1.5


@pytest.fixture(scope="module")
def corr():
    """Tam korelasyon koşusu (bir kez)."""
    return run_correlation()


@pytest.fixture(scope="module")
def cells(corr):
    return {(c["motor_type"], c["quantity"]): c
            for c in corr["statistics"]["cells"]}


def test_db_hash_frozen(corr):
    """DB değiştiyse taban bilinçli güncellenmeli (kör güncelleme yasak)."""
    assert corr["db_content_hash"] == EXPECTED_DB_HASH, (
        "Deney DB içeriği değişti (hash uyuşmuyor). Bu test KASITLI kırılır: "
        "yeni kayıt/düzeltme sonrası tam koşuyu incele, hücre istatistiklerini "
        "gözden geçir ve BASELINE + EXPECTED_DB_HASH değerlerini bilinçli "
        "olarak güncelle (bkz. docs/GUVEN_SURUMU_PLANI.md bekçi bölümü).")


def test_no_runner_errors(corr):
    assert corr["runner_errors"] == [], (
        f"Korelasyon koşusunda patlayan kayıt(lar) var: {corr['runner_errors']}")


def test_all_baseline_cells_present(cells):
    missing = [k for k in BASELINE if k not in cells]
    assert not missing, (
        f"Taban hücreleri istatistikten kayboldu: {missing} — kayıtlar sessizce "
        f"düşmüş olabilir (adaptör/status değişimini incele).")


# Beyanlı kırmızı hücreler — kapı GEVŞETİLMEDİ (taban, kapı formülü ve kayıtlar
# aynen). kitap p1a B16, karar §28-18 (a): kendinden basınçlı hibritte N₂O
# artık 293,15 K doymuş SIVI giriş entalpisiyle yakılıyor; hibrit c* önyargısı
# −%0,1'den −%2,4'e geçti (|bias| > kapı %1,6), yani teorik denge c*'ı ölçülen
# c*'ın altına düştü (zımni verim > 1). Birincil makale okundu (Rezaei vd.
# 2018, Scientia Iranica B 25(1) 253-265; yerel kopya sha256 4c77678a…):
# §2.2 (s. 255) N₂O hava ile buhar basıncının ~10 bar üstüne basınçlandırılıp
# kavitasyonsuz SIVI olarak besleniyor — B16'nın sıvı giriş varsayımı bu
# kayıtlar için doğru. c* Denk. (4) (s. 256): ∫P_c·A_t dt / (m_o + m_f);
# makale CEA'ya göre %94-98 verim bildiriyor ama CEA girdisini (HTPB bileşimi,
# N₂O entalpi hâli) yazmıyor. Kalan −%2,4, kayıttaki c*'ın sıvı girişli teorik
# üst sınırı aşmasıdır (η > 1); B16'nın hatası değil. ``strict=True``: hücre
# kapıya dönerse XPASS kırmızıya döner ve işaret elle kaldırılır. İzleme
# kalemi KITAP-P1A-REZAEI (sahibi ana model): η > 1'in kaynağı (HTPB
# formülasyonu/entalpisi, A_t ortalama kuralı, ṁ_f ölçümü). Kayıtlar
# DOKUNULMAZ.
BEYANLI_KIRMIZI = {
    ("hybrid", "c_star"): (
        "p1a B16 (karar §28-18): sıvı N₂O giriş entalpisiyle hibrit c* "
        "|bias| %2,4 > kapı %1,6; kapı gevşetilmedi. Rezaei 2018 §2.2 "
        "besleme SIVI (giriş varsayımı doğru); kayıttaki c* sıvı girişli "
        "teorik üst sınırı aşıyor (η > 1). İzleme: KITAP-P1A-REZAEI."),
}


def _hucre_parametresi(key):
    if key in BEYANLI_KIRMIZI:
        return pytest.param(key, marks=pytest.mark.xfail(
            strict=True, raises=AssertionError,
            reason=BEYANLI_KIRMIZI[key]))
    return key


@pytest.mark.parametrize("key", [_hucre_parametresi(k) for k in sorted(BASELINE)],
                         ids=lambda k: f"{k[0]}:{k[1]}")
def test_cell_not_degraded(cells, key):
    """medAPE ve |bias| taban kapısının üstüne çıkamaz; n düşemez."""
    base_bias, base_medape, base_n = BASELINE[key]
    cell = cells[key]

    medape_gate = max(base_medape * DEGRADE_FACTOR,
                      base_medape + MEDAPE_ABS_SLACK)
    bias_gate = max(abs(base_bias) * DEGRADE_FACTOR,
                    abs(base_bias) + BIAS_ABS_SLACK)

    assert cell["median_ape_pct"] <= medape_gate, (
        f"{key}: medAPE {cell['median_ape_pct']:.1f}% > kapı {medape_gate:.1f}% "
        f"(taban {base_medape:.1f}%) — fizik/adaptör regresyonu olabilir.")
    assert abs(cell["bias_pct"]) <= bias_gate, (
        f"{key}: |bias| {abs(cell['bias_pct']):.1f}% > kapı {bias_gate:.1f}% "
        f"(taban {base_bias:+.1f}%).")
    assert cell["n"] >= base_n, (
        f"{key}: n {cell['n']} < taban {base_n} — kayıtlar istatistikten "
        f"sessizce düştü.")

    # Aşırı-iyileşme: kırmaz, uyarır (dongusellik şüphesi elle incelenmeli).
    if base_medape >= 2.0 and cell["median_ape_pct"] < 0.5 * base_medape:
        warnings.warn(
            f"{key}: medAPE {cell['median_ape_pct']:.1f}% tabanın "
            f"({base_medape:.1f}%) yarısının altına indi — iyileşme gerçek mi, "
            f"yoksa ölçüm tahmine mi sızdı (dongusellik)? Elle doğrula.",
            stacklevel=1)


@pytest.mark.parametrize("key", sorted(PHYSICS_CEILING_MEDAPE),
                         ids=lambda k: f"{k[0]}:{k[1]}")
def test_physics_ceiling(cells, key):
    """Onaylı mutlak tavanlar (hedef hücreler)."""
    ceiling = PHYSICS_CEILING_MEDAPE[key]
    got = cells[key]["median_ape_pct"]
    assert got <= ceiling, (
        f"{key}: medAPE {got:.1f}% > onaylı fizik tavanı {ceiling:.1f}%.")


def test_anomaly_records_not_in_cells(corr, cells):
    """Dışlanan kayıt ana istatistiğe sızamaz (karantina bütünlüğü).

    ÇEVRİLDİ (2026-09-05, P10B2-06). Eski sürüm Heydari swirl kaydının
    ANOMALİ bayrağı taşımasını SÖZLEŞME yapıyordu:

        assert "hyb-heydari2017-htpb-n2o-s4a1-1" in anomaly_ids

    Bu iddia kusuru koruyordu. Kaydın kendi notu "HRMA v1 EKSENEL hibrit
    modelinin kapsamı dışında" diyor — yani gerekçe DENEYİN anomalisi değil
    MODELİN sınırı. İkisini aynı bayrakla taşımak, modelin zorlandığı
    vakaları veri kusuru kılığında başlıktan çıkarmaktır (ölçülen etki:
    hybrid c* önyargısı yayımlanan %-0,12 ⟷ kapsam-dışı dâhil %+2,45,
    işaret dönüyor; hybrid/thrust — DB'nin TEK hibrit itki karşılaştırması —
    ana tabloda hiç görünmüyordu).

    Korunan yük iddiası aynen duruyor: hiçbir dışlanan kayıt ana hücreye
    sızamaz. Değişen: swirl kaydı artık KAPSAM katmanında aranıyor, anomali
    katmanında aranmıyor; ayrımın kendisi ayrıca sınanıyor.
    """
    stats = corr["statistics"]
    anomaly_ids = {e["test_id"] for e in stats["anomaly_entries"]}
    scope_ids = {e["test_id"] for e in stats["out_of_scope_entries"]}
    assert "hyb-karabeyoglu2003-paraffin-gox-t4l-12" in anomaly_ids, (
        "t4l-12 anomali bayrağı kayboldu (bildiri-içi tutarsızlık kaydı; "
        "bkz. kayıt anomaly.note).")
    assert "hyb-heydari2017-htpb-n2o-s4a1-1" in scope_ids, (
        "Heydari swirl (S4A1) kaydı model-kapsamı katmanından düştü — swirl "
        "enjeksiyon v1 eksenel model kapsamı dışıdır, ana istatistiğe "
        "giremez (bkz. kayıt model_scope.note).")
    assert "hyb-heydari2017-htpb-n2o-s4a1-1" not in anomaly_ids, (
        "Heydari swirl kaydı yine ANOMALİ sayılıyor: modelin kendi sınırı "
        "deneyin kusuru kılığında yayımlanamaz (P10B2-06).")
    for key, cell in cells.items():
        leaked = (anomaly_ids | scope_ids) & {e["test_id"]
                                              for e in cell["entries"]}
        assert not leaked, f"{key}: dışlanan kayıtlar ana hücreye sızdı: {leaked}"


# --- 2026-07-27 fizik denetimi bekçileri (F006/F007/F022 + F008 eki) ---------

def test_f022_thrust_cell_absent(cells):
    """Hibrit thrust/thrust_mean/total_impulse hücreleri GERİ GELEMEZ (F022).

    thrust = mdot_kayıt * g0 * Isp_model — isp hatasının cebirsel kopyası;
    total_impulse = thrust * (tüketilen burn_time) üçüncü kopya. Tek
    karşılaştırma tabloda 2-3 bağımsız hücre (her biri n=18) gibi görünüyordu
    (Oberkampf & Roy 2010, Böl. 12: bağımlı çıktılar ayrı doğrulama metriği
    sayılmaz). isp hücresi zincirin skorlanan tek halkasıdır.
    """
    for quantity in ("thrust", "thrust_mean", "total_impulse"):
        assert ("hybrid", quantity) not in cells, (
            f"('hybrid', '{quantity}') hücresi yeniden ortaya çıktı — F022 "
            f"cebirsel kopya zinciri (record_adapters._HYBRID_ALGEBRAIC_"
            f"COPY_CHAIN) bozulmuş olabilir.")
    assert ("hybrid", "isp") in cells, (
        "F022 zincirin İLK halkası olan isp hücresini de düşürmüş — yalnız "
        "kopyalar skor dışı kalmalıydı.")


def test_f006_campaign_fields_present(cells):
    """Her hücre kayıt/kampanya ikilisini taşımalı (F006, pseudoreplication).

    Ölçülen gerçek (2026-07-27 tam koşu): hybrid c_star/isp n=18 -> 1 kampanya
    (rezaei2018), hybrid Pc/regresyon n=35 -> 2, solid burn_rate n=27 -> 2;
    yalnız sıvı isp_vac gerçekten bağımsız (n=14 -> 14 ayrı motor).
    """
    for key, cell in cells.items():
        assert "n_campaigns" in cell and cell["n_campaigns"] >= 1, key
        assert cell["n_campaigns"] <= cell["n"], key
    # Kümelenme gerçeği: hibrit c_star tek kampanyadır; n bağımsız örnek
    # sayısı gibi OKUNAMAZ. Kampanya sayısı artarsa (yeni veri) bu sınır
    # bilinçli güncellenir.
    assert cells[("hybrid", "c_star")]["n_campaigns"] < \
        cells[("hybrid", "c_star")]["n"]
    assert cells[("liquid", "isp_vac")]["n_campaigns"] == \
        cells[("liquid", "isp_vac")]["n"], (
        "liquid isp_vac hücresi kampanya-bağımsızlığını kaybetti (aynı "
        "kaynaktan çok kayıt eklendiyse taban bilinçli güncellenmeli).")


def test_f007_in_sample_flags_visible(cells):
    """IN-SAMPLE/ZAYIF-KANIT bayrakları hücre istatistiğinde görünmeli (F007).

    Ölçülen gerçek: solid burn_rate 27/27 in-sample (fit kaynak kayıtları
    burn_rate_db.BURN_RATE_LAWS'ta), hybrid regression_rate 17/35 in-sample
    (parafin a-n katsayıları Karabeyoglu kampanyasından — veri sızıntısı
    hiçbir belgede yazmıyordu), liquid thrust_vac 4/4 weak-evidence
    (tüketilen thrust_sl'den türetilmiş). Bu sayılar SIFIRA düşerse bayrak
    zinciri (adapter quantity_flags -> _aggregate -> _cell) kopmuş demektir.
    """
    sb = cells[("solid", "burn_rate")]
    assert sb["n_in_sample"] == sb["n"], (
        f"solid burn_rate {sb['n_in_sample']}/{sb['n']} in-sample — hücrenin "
        f"TAMAMI fit kaynak verisidir; bayrak kaybı medAPE %0.5'in bağımsız "
        f"tahmin gibi yayılmasına yol açar.")
    rr = cells[("hybrid", "regression_rate")]
    assert rr["n_in_sample"] >= 17, (
        f"hybrid regression_rate in-sample sayısı {rr['n_in_sample']} < 17 — "
        f"Karabeyoglu kampanya tespiti (_HYBRID_FIT_SOURCE_TOKENS) bozulmuş.")
    tv = cells[("liquid", "thrust_vac")]
    assert tv["n_weak_evidence"] == tv["n"], (
        f"liquid thrust_vac {tv['n_weak_evidence']}/{tv['n']} weak-evidence — "
        f"tüketilen thrust_sl'den türetilen skorlar bağımsız kanıt değildir.")


def test_f008_measurement_uncertainty_read(cells):
    """Kayıtların bildirdiği ölçüm belirsizliği istatistiğe taşınmalı (F008 eki).

    2026-07-27 öncesinde koşucu measurement_uncertainty bloğunu HİÇ
    okumuyordu. Ölçülen gerçek: hybrid c_star hücresinin 18 girişinin 18'i
    ±%0.81 (rezaei2018 Tablo 1) bildiriyor; hücre medAPE %2.3 — model hatası
    ölçüm saçılmasının ~3 katı, yani ayrışabilir durumda ve artık rapor bunu
    SÖYLÜYOR. coverage_k mevcut DB'de hep null olduğundan normalize hata
    (E_n) üretilmez — k uydurulmaz.
    """
    cs = cells[("hybrid", "c_star")]
    assert cs["n_with_measurement_u"] >= 18, (
        "hybrid c_star ölçüm-belirsizliği sayacı düştü — "
        "_measurement_uncertainty_map zinciri kopmuş olabilir.")
    assert cs["median_measurement_u_pct"] == pytest.approx(0.81, abs=0.05)
    # Belirsizlik bildirmeyen hücrede alan dürüstçe boş kalır (uydurma yok).
    sb = cells[("solid", "burn_rate")]
    assert sb["n_with_measurement_u"] == 0
    assert sb["median_measurement_u_pct"] is None

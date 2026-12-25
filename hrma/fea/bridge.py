"""
Motor sonucu → FEA köprüsü (D4 — docs/V2.7_ANALIZ_MODULU.md).

Üç motor çözücüsünün (hibrit / sıvı / katı) sonuç sözlüğünden eksenel
simetrik FEA girdilerini çıkarır ve D1 yapısal çözücüsünü
(``structural_axisym.solve_with_refinement``) uçtan uca sürer. Çözücü saf
geometri + malzeme + yük alır (motor sözlüğüne bağımlılık orada YOKTUR);
motor sözlüğünün alan adlarını, birimlerini ve beyan zincirini bilen tek
katman burasıdır.

Alan haritası (KOD OKUNARAK çıkarıldı; commit 67ac180 sonrası motorlar,
2026-08-04 — satır referansları o günkü kaynağa aittir):

  Kontur:
    ``results['nozzle_contour']['points']`` — ``[[z_m, r_m], ...]``, METRE.
    ORİJİN SÖZLEŞMESİ: ilk nokta konverjan girişidir (kamara-lüle
    birleşimi, z = 0, r = kamara yarıçapı) ve z çıkışa doğru artar; üç
    motorda aynı örnekleyiciden gelir
    (``nozzle_design.sample_nozzle_inner_contour``; hibrit
    hybrid_rocket_engine.py ~3087, katı solid_rocket_engine.py ~7669,
    sıvı liquid_rocket_engine.py ~4945; bekçi:
    tests/test_motor_geometri_yayimi.py). Blok/points yoksa kontur
    UYDURULMAZ → NOT_MODELLED redli sonuç.

  Cidar kalınlığı (çözücünün GERÇEKTEN kullandığı değer, mm):
    hibrit : ``structural_analysis.chamber_analysis.wall_thickness_used_mm``
             (StructuralAnalyzer._analyze_chamber_wall'ın değerlendirdiği
             kalınlık; size/verify kipi ``design_mode`` alanında)
    sıvı   : ``structural_analysis.chamber_structure.wall_thickness``
             (_structural_design()['thickness_m'] * 1000; kaynağı
             ``wall_thickness_source`` alanında)
    katı   : ``structural_analysis.case_analysis.wall_thickness_mm``
             (_case_design() cidarı: kullanıcı kalınlığı ya da Barlow)
    Alan yoksa varsayılan kalınlık UYDURULMAZ → red.

  Malzeme:
    ad     : hibrit ``structural_analysis.design_parameters.material``,
             sıvı ``structural_analysis.chamber_structure.material_key``,
             katı ``structural_analysis.case_analysis.case_material``
             (üçü de hrma.data.materials_db anahtarıdır — hibrit
             _resolve_chamber_material, sıvı _material_record, katı
             _case_design ile doğrulanmış).
    E, ν   : materials_db kaydından (``elastic_modulus``,
             ``poisson_ratio``). Motor çözücülerinin hiçbiri E/ν
             KULLANMAZ (ince cidar hoop formülleri gerektirmez); projede
             tek E/ν kaynağı materials_db'dir. Kayıt yoksa (örn. katının
             'composite' ek kaydında E/ν alanı yoktur) → red.
    akma   : motor sonucunun KENDİ yayımladığı değer öncelikli — katıda
             kullanıcı/jenerik taban (250 MPa) DB kaydından (4130: 460
             MPa) FARKLI olabilir; köprünün SF'si motor çözücüsünün
             kullandığı dayanımdan sapmamalıdır. Yayım yoksa DB değeri,
             hangisinin kullanıldığı ``_basis``te beyan edilir.

  İç basınç yükü (OH-DK-04, v3 fea-yuk — 14 Eki 2026):
    ``results['chamber_pressure']`` [bar] → Pa (üç motorda da üst düzey
    alan bar taşır: hibrit self.P_c  # bar, sıvı/katı P_c * 1e5
    dönüşümleriyle doğrulandı). Yük modeli (``_yuk_modeli_kur``):
      * hazne silindiri (kamara uzantısı): P_c — enjektör ucu durgunluk
        basıncı; hazne içi Rayleigh kaybı ihmal (beyanlı);
      * daralan + genişleyen bölüm: 1B izantropik statik basınç
        p = P_c·(1+(γ−1)/2·M²)^(−γ/(γ−1)), M = M(A/A*) — boğazdan önce
        ses-altı, sonra ses-üstü kök; γ ``results['gamma']`` (üç motorda
        üst düzey; ölçüldü: sıvı 1,17007, hibrit 1,15184, katı 1,122);
      * kapalı uç eşdeğer eksenel kuvveti F_uç = P_c·π·r_0² FEA alanının
        z_min uç yüzüne, −z yönünde düzgün çekiş;
      * γ yoksa/geçersizse SABİT P_c geri dönüşü (adıyla, nedeniyle).
    Eski hâl iç yüzeyin HER yerine sabit P_c koyuyor ve kapalı uç kuvvetini
    hiç taşımıyordu; "sabit P_c üst sınırdır, konservatif" iddiası eksenel
    kuvvetin işareti mesnet kipine bağlı olduğu için kanıtlanmış değildi
    (Astra, 7 Eki). Kuvvet dengesi (FEA mesnet tepkisi ⟷ analitik net
    eksenel basınç kuvveti) her koşumda ölçülür ve tutmazsa hüküm geri
    çekilir. Sonuç YALNIZ basınç yüklemesidir: ısıl yük ve sıcaklığa bağlı
    dayanım kapsam dışıdır (künye ``load_model.scope``).

  Kamara silindiri uzantısı:
    Kontur kamara-lüle birleşiminden başlar; kamara gövdesi (silindir)
    motorun kendi uzunluk alanından eklenir:
      hibrit ``results['chamber_length']`` [m]  (self.L, metre;
             chamber_length_mm = self.L * 1000 satırıyla doğrulandı),
      sıvı   ``results['chamber_length']`` [mm] (cooling
             ['chamber_length'] = chamber_length * 1000  # mm),
      katı   üst düzeyde kasa boyu yayımlanmaz → uzantı YAPILMAZ ve bu
             beyan edilir (grain_length grain boyudur, kasa boyu değil).
    Aynı alan adının motorlara göre FARKLI birim taşıması (m / mm) bu
    modülün motor-tipine göre dönüşüm yapmasının nedenidir; tip tespiti
    aşağıdaki yapısal blok imzasından yapılır, tahmin edilmez.

Motor tipi tespiti: sonuç sözlüklerinde ortak bir 'motor_type' alanı
YOKTUR; tespit, üç çözücünün birbiriyle çakışmayan yapısal blok
imzasından yapılır (chamber_analysis / chamber_structure /
case_analysis). İmza yoksa red — "büyük ihtimalle şudur" tahmini yok.

Sahte veri yasağı: eksik girdi UYDURULMAZ; her eksikte sonuç
``status='NOT_MODELLED'`` + ``missing`` listesi + {code, params} uyarı
kaydıyla döner ve İÇİNDE hiçbir gerilme/SF alanı bulunmaz. Modellenmeyen
fizik (termal gerilme, P(x) dağılımı, lüle için ayrı malzeme/kalınlık)
başarılı sonucun ``meta['not_modelled']`` beyanındadır (P(x) artık
modellenir — OH-DK-04; beyanı ``load_model``).

Termal köprü (D2 ``thermal_axisym`` ile eşleşme) BAĞLIDIR:
``run_thermal_from_motor`` mesh'i kurar, sınır koşullarını bağlar ve
geçici ısı iletimi çözücüsünü uçtan uca sürer. Bağlamanın girdi
kaynakları (kod okunarak doğrulandı, 2026-08-05):

  Gaz tarafı Bartz h(z), T_recovery(z):
    Motor SONUÇ SÖZLÜĞÜNDE YOKTUR. Hibrit motor
    ``HeatTransferAnalyzer.analyze_axial_profile``'i içeride çağırır ama
    yalnız BOĞAZ SKALERLERİNİ ``nozzle_material_analysis.throat_thermal``
    içine koyar (hybrid_rocket_engine.py ~1055-1100); sıvı ve katı
    eksenel profili hiç üretmez. Diziyi yayımlayan tek yer
    ``/api/analysis/wall-profile`` ucudur. Bu yüzden profil ÇAĞIRAN
    tarafından ``axial_profile`` argümanıyla verilir (sözleşme:
    ``x_mm``, ``h_g`` [W/m²K], ``T_recovery`` [K]); verilmezse red —
    boğaz skalerinden profil UYDURULMAZ.
    Profilin eksen orijini konturunkiyle AYNI olmalıdır (ikisi de
    ``sample_nozzle_inner_contour`` çıktısıdır); uyuşmazlık
    ``THERMAL_PROFILE_DOMAIN_TOL`` ile denetlenir, başka geometriden
    gelen profil sessizce bu mesh'e taşınmaz.

  Yanma süresi (çözüm penceresi t_end):
    ``results['burn_time']`` [s] — üç motor da üst düzeyde yayımlar
    (hibrit self.t_b; sıvı burn_time + burn_time_source; katı hesaplanan
    süre). Alan yoksa red, süre uydurulmaz.

  Ortam sıcaklığı (başlangıç koşulu) ve dış yüzey koşulu:
    HİÇBİR motor çözücüsü yayımlamaz — çözümün ortam verisidir ve
    ÇAĞIRANDAN alınır. Verilmezse red. Dış yüzey için ortam verisi
    gelmezse yüzey ADYABATİK alınır: bu uydurma bir sayı değil, ısıyı
    dışarı kaçırmayan (tepe cidar sıcaklığı için KONSERVATİF) açık bir
    model seçimidir ve ``meta`` içinde beyan edilir.

  Malzemenin ısıl özellikleri (ρ, c_p, k):
    ``materials_db`` kaydından (heat_transfer_analysis ile aynı kayıt
    ailesi). Kayıtta alan eksikse red.

D2 modülü import korumalıdır: modül yoksa açıklayıcı NOT_AVAILABLE,
modül var ama beklenen API yoksa INPUTS_READY (çıkarılmış girdiler)
döner; UYDURMA termal alan hiçbir koşulda üretilmez.

Kaynaklar
---------
* Sutton & Biblarz, "Rocket Propulsion Elements", 9. baskı, Böl. 3
  (izantropik lüle akışında eksenel basınç dağılımı, Eş. 3-7, 3-14;
  kontrol hacmi momentumu Eş. 2-13 — itki fonksiyonu) ve Böl. 8
  (kamara/cidar yapısal bağlamı).
* Anderson, "Modern Compressible Flow", 3. baskı, Eş. 3.28-3.31, 5.20
  (izantropik oranlar, alan-Mach bağıntısı — ``hrma.flow.quasi1d``).
* Timoshenko & Goodier, "Theory of Elasticity", 3. baskı, Böl. 4 —
  iç basınçlı silindir (D1 çözücüsünün doğrulama tabanı).
* docs/V2.7_ANALIZ_MODULU.md §3, §5 — mesh/yakınsama politikası ve
  "doğrulanmamış FEA yayımlanmaz" şartı.
"""

from __future__ import annotations

import importlib
from typing import Optional

import numpy as np

from hrma.constants import PA_PER_BAR
from hrma.fea.mesh_axisym import (
    DEFAULT_ELEMS_THROUGH_WALL,
    GEOMETRY_THICKNESS_TOL,
    build_wall_mesh,
)
from hrma.fea.structural_axisym import (
    AXIAL_FIX_MODES,
    DEFAULT_MAX_REFINE_ROUNDS,
    DEFAULT_N_AXIAL0,
    DEFAULT_REFINE_TOL,
    InnerPressureLoad,
    Material,
    SAINT_VENANT_KAT,
    kisit_yeri_duyarlilik_esigi,
    solve_pressure,
    solve_with_refinement,
    yakinsama_hedef_alani,
    yakinsama_hedef_buyuklugu,
)
# OH-DK-04: 1B izantropik bağıntılar TEK kaynaktan (alan-Mach tersi ve
# statik/durma oranları; Anderson Eş. 5.20, 3.28-3.31) — burada yeniden
# yazılmaz (parametre/formül tutarlılığı kuralı).
from hrma.flow.quasi1d import (
    isentropic_ratios as _isentropic_ratios,
    mach_from_area_ratio as _mach_from_area_ratio,
)
# Nozul ve dış kabuk eti CAD ile aynı tanımlardan (V310/G6).
from hrma.analysis.closeout_wall import closeout_thickness_mm
from hrma.fea.nozzle_wall import (OFFSET_MODE, GasContourPressure,
                                  axial_pressure_force, drawn_nozzle_wall,
                                  housing_pressure, join_chamber, joint_band)
# P8B2-13: ince-cidar rejim eşiği yapısal katmanın TEK kaynağından gelir;
# burada yeniden yazılmaz (parametre tutarlılığı kuralı).
from hrma.analysis.structural_analysis import (
    THIN_WALL_T_OVER_R_LIMIT as _THIN_WALL_T_OVER_R_LIMIT,
)

# ---------------------------------------------------------------------------
# Durum sözleşmesi — köprünün tüm dönüşleri bu değerlerden birini taşır.
# ---------------------------------------------------------------------------
BRIDGE_STATUS_OK = "ok"
BRIDGE_STATUS_NOT_MODELLED = "NOT_MODELLED"      # girdi eksik → uydurma yok, red
BRIDGE_STATUS_NOT_AVAILABLE = "NOT_AVAILABLE"    # D2 çözücü modülü depoda yok
BRIDGE_STATUS_INPUTS_READY = "INPUTS_READY"      # D2 modülü var ama beklenen
                                          # API'yi taşımıyor: girdiler hazır,
                                          # çözücü çağrılamaz (körlemesine
                                          # çağırıp dönen şeyi "termal sonuç"
                                          # diye yayımlamak yasak)

# V306/DİL-SUNUCU (K2) — köprünün ``meta`` beyan dili TEK yerde. Hüküm
# beyanının geri çekme biçimi ve ``meta.not_modelled`` kalemlerinin önekleri
# ile ``app.py``'nin (fiziksel mesnet kapısı, iki katmanlı termo-elastik yol)
# yerine koyduğu kalemler buradadır; app.py bu adları içe aktarır, metni
# kopyalamaz (app.py dizgileri EN sözleşmesi: tests/test_app_hata_dili.py).
# Metinler bayt bayt eskisiyle aynıdır (yanıt değişmez).
HUKUM_GERI_CEKILDI_ONEKI = "VERDICT WITHHELD"


def hukum_geri_cekme_beyani(gerekceler):
    """``meta.hukum.beyan`` geri çekme biçimi: 'HÜKÜM GERİ ÇEKİLDİ (a, b).'"""
    return HUKUM_GERI_CEKILDI_ONEKI + " (" + ", ".join(gerekceler) + ")."


NOT_MODELLED_TERMAL_GERILME_ONEKI = "thermal stress"
NOT_MODELLED_ISIL_YUK_ONEKI = "thermal load"
NOT_MODELLED_MESNET_ONEKI = "real axial support/flange stiffness"
#: Fiziksel mesnet kapısı (app.py, V306/FEA-SIVI kalem 3) sonrası kalem.
NOT_MODELLED_MESNET_FIZIKSEL = (
    NOT_MODELLED_MESNET_ONEKI + " — the published solution is supported at "
                                "the physical thrust connection of the "
                                "engine type (forward end); the comparison "
                                "with the solution that takes the thrust "
                                "at the other end of the body and with the "
                                "nozzle-exit support is in "
                                "meta.kisit_duyarliligi.kapi; the "
                                "stiffness of the connection itself is not "
                                "modelled")
#: P(x) kalemi: uygulanan gaz yüküne göre iki cümleden biri. İki katmanlı
#: çözümün gaz yükü köprünün kabuk yükünden ayrıdır; app.py kendi yüküne göre
#: seçer (V310/T13: ekran izantropik koşuda "sabit P_c" diyordu).
NOT_MODELLED_PX_IZANTROPIK = (
    "P(x) pressure distribution: 1D isentropic static pressure was applied "
    "(P_c in the chamber cylinder); shocks/flow separation inside the "
    "nozzle, the boundary layer and the Rayleigh loss in the chamber are "
    "NOT MODELLED — record load_model")
NOT_MODELLED_PX_SABIT = (
    "P(x) pressure distribution: the CONSTANT P_c fallback was applied "
    "because γ or the contour is missing/invalid (reason in "
    "load_model.fallback_reason)")
#: İki katmanlı termo-elastik çözüm (app.py, V306/FEA-SIVI kalem 1) kalemi.
NOT_MODELLED_IKI_KATMAN = (
    "bending of the liner between the ribs and the concentration at the "
    "rib root (3D; the engine layer model is SP-125 Eq. 4-27), temperature "
    "dependence of E/ν/α, creep, low-cycle fatigue (a thermal stress above "
    "the elastic range is published, its life is not evaluated)")

ENGINE_LAYOUTS = ("hybrid", "liquid", "solid")

#: ``axial_fix`` rijit-cisim kısıtı yerinin KARŞITI. Kısıt, eksenel simetrik
#: bir basınç probleminde sistemin tekilliğini kaldırmak için ŞARTTIR ama
#: nereye konacağı SERBEST bir modelleme seçimidir ve kısıtlanan uçta yapay
#: bir eksenel/eğilme gerilmesi doğurur. Ölçüldü (P8B2-09): aynı motor, aynı
#: mesh, yalnız kısıt yeri değişik — min emniyet katsayısı sıvıda 1,19378
#: ⟷ 3,40681 (2,854×), hibritte 36,99854 ⟷ 21,30448 (1,737×), katıda
#: 2,26507 ⟷ 1,47817 (1,532×). Sapmanın YÖNÜ motora göre değişiyor, yani
#: "varsayılan konservatiftir" denemez. Köprü bu yüzden ikisini de çözer ve
#: KÖTÜMSER olanı yayımlar; seçim ve iki sayı birlikte beyan edilir.
AXIAL_FIX_KARSITI = {"z_min": "z_max", "z_max": "z_min",
                     "both_ends": "z_min"}

#: V306/KATI-MODEL (M-KATI-10) — katı kasa silindirinin ağdaki boyu, Saint-
#: Venant sönüm boyu d_SV = SAINT_VENANT_KAT·sqrt(R·t) cinsinden: ağa
#: min(L_kasa, KATI_KASA_SILINDIRI_SV_KATI·d_SV) girer. HRMA SEÇİMİ, ölçümle:
#: ince cidarlı silindirde birleşim/uç bozuklukları ~d_SV içinde söner
#: (Timoshenko & Woinowsky-Krieger, Theory of Plates and Shells 2. baskı
#: §15); bandın dışındaki silindir aynı zar (membran) gerilme durumundadır,
#: dolayısıyla hüküm ağdaki silindirden TÜM silindire geçerlidir. Tam boy
#: (L2: 1315 mm ⟷ 192 mm lüle) istasyonları silindire yığıp boğaz
#: çözünürlüğünü düşürüyor, ağ geometri kapısından geçemiyordu (ölçüldü,
#: L2: tam boyda 'geometri_ornekleme_tabani_ihlali' + 'not_converged';
#: 4·d_SV ve 8·d_SV'de min SF 1,2198 ⟷ 1,2205, tepe 1,0863 ⟷ 1,0873 — boy
#: bandın dışında sonucu değiştirmiyor). Kanıt:
#: docs/scofield/raw/OH/V306/kati-model/RAPOR.md.
KATI_KASA_SILINDIRI_SV_KATI = 6.0

# --- OH-D27-06: KANONİK "HÜKÜM KAZANILAN VAKA" KAYDI ---------------------
# Köprünün POZİTİF yakasını sınayan bekçi (``tests/test_z5guard_urun_tur.py``
# ``kopru_hukum_verilen``) DÖRT KEZ elle taşındı: her sıkılaştırmadan sonra
# (P8B1-09 → OH-D15-02 → OH-D24-01 → OH-D25-28) o gün hüküm veren bir motor
# elle aranıp fikstüre yazıldı (5 kN/20 bar → 8 kN/25 bar/eps=8). Taşımanın
# kendisi yanlış değil — ürün sıkılaştıkça pozitif yakanın yer değiştirmesi
# beklenir — ama HER SEFERİNDE ELLE aranması, taşımayı yapan dalganın
# bütçesine bağlı bir kaza hâline getiriyordu ve aranan vaka hiçbir yerde
# KAYIT olarak durmuyordu.
#
# Bu kayıt o boşluğu kapatır: kanonik vaka, ölçülen sonucu, kanıt yolu ve
# vaka BİR GÜN DÜŞERSE taranacak aday ızgarası burada, ürün kodunda, TEK
# KAYNAK olarak durur. Bekçi bu kaydı okur; kanonik vaka hükmü kaybederse
# ızgarayı tarar ve KAZANAN VAKAYI ADIYLA söyleyerek kırmızı verir — sonraki
# dalga elle aramak yerine ölçülmüş bir vakayı kopyalar.
#
# Buradaki sayılar ÜRÜN ÇIKTISI DEĞİLDİR (hiçbir yanıta girmez); ölçümün
# künyesidir. ``olculen`` alanı, kaydı koyan dalganın kendi koşumudur.
HUKUM_KAZANILAN_KANONIK_VAKA = {
    "uc": "/calculate_liquid",
    # V3.0.5 SIVI-CIDAR (kalem 3, Berke 28 Eki): kanonik vaka ÇÖZÜLMÜŞ
    # SICAKLIKLI iki katmanlı rejeneratif gövdeye taşındı. Eski gövde
    # (8 kN / 25 bar / eps 8, Inconel 718 astar varsayılanı) iki katmanlı
    # cidarda hükmü 'iki_katmanli_cidar_tek_govde_modeli' ve
    # 'motor_cidar_hukmu_geri_cekildi' ile kaybediyordu (taban 379e35f23).
    # Dış kabuk FEA'sıyla ızgarada ölçüldü (CuCrZr 1,0 mm astar,
    # docs/scofield/raw/OH/V301/sivi-cidar/olcum/k3_kanonik_izgara.json):
    # 25-35 bar adaylarında astarın çözülen sıcak cidarı 1386-1582 K
    # (CuCrZr erime 1349 K) → motorun kendi hükmü fiziksel olarak geri
    # çekili; 10 kN / 45 bar / eps 8 ve 25 kN / 50 bar / eps 14 hüküm
    # kazanıyor (astar 765,8 K / 652,4 K, 'pass').
    "govde": {"motor_name": "Z5G-HUKUM", "fuel_type": "rp1",
              "oxidizer_type": "lox", "mixture_ratio": 2.3,
              "thrust": 10000, "chamber_pressure": 45,
              "expansion_ratio": 8.0, "burn_time": 10,
              "chamber_material": "cucrzr", "chamber_wall_thickness": 1.0},
    "olculen": {
        "verildi": True,
        "geri_cekme_gerekceleri": [],
        "converged_birincil_kip": True,
        "converged_yayimlanan_kip": True,
        "onay_ardisik_tur_sayaci": 2,
        "onay_ardisik_tur_gerekli": 2,
        "final_rel_change": 0.0017469432538483127,
        "min_safety_factor": 3.9700777954622226,
        "n_axial": 512,
    },
    # Kanonik vaka düşerse taranacak adaylar (ilk aday kanonik vakanın
    # kendisi). V3.0.5 ölçümünde (yukarıdaki kanıt) onun İKİSİ hüküm
    # kazanıyor. Izgara elle uydurulmuş bir "doğru cevap" değil, ARAMA
    # UZAYIDIR: kazananı ölçüm seçer.
    "arama_izgarasi": (
        (10000, 45, 8.0), (25000, 50, 14.0), (8000, 25, 8.0),
        (5000, 20, 6.0), (12000, 30, 8.0), (8000, 20, 6.0),
        (20000, 40, 10.0), (3000, 15, 5.0), (15000, 35, 12.0),
        (6000, 25, 4.0),
    ),
    "kayit_dalgasi": "V3.0.5 · LIQUID-WALL item 3 (two-layer wall FEA)",
    "kanit": ("docs/scofield/raw/OH/V301/sivi-cidar/olcum/"
              "k3_kanonik_izgara.json"),
    "basis": (
        "The verdict gates of the bridge (P17B1-02 convergence, P8B1-09 "
        "published mode, P8B2-09 support-location sensitivity, geometry "
        "sampling floor) are fail-closed: none of them is relaxed. A case "
        "that earns a verdict is therefore a measured fact, NOT A RIGHT, "
        "and it moves as the product gets stricter. This record tells "
        "WHERE that fact was last measured and WHERE to look for it if it "
        "is lost; it is no licence to relax the product until it gives "
        "a verdict."),
}

#: Bartz profilinin eksen orijini/uzunluğu ile konturunki arasında kabul
#: edilen en büyük sapma (kontur boyunun oranı). İkisi de AYNI örnekleyiciden
#: (``sample_nozzle_inner_contour``) geldiği için fark yalnızca istasyon
#: yeniden örneklemesinden doğar ve binde birler mertebesindedir; bundan
#: büyük fark profilin BAŞKA bir geometri için hesaplandığı anlamına gelir
#: (ölçüldü: aynı motorun geometrisi eksik verilerek çağrılan profil 171 mm,
#: konturu 124 mm çıkıyor). Sapma tolerans içindeyse uçlarda sabit
#: ekstrapolasyon (np.interp kırpması) yapılır ve beyan edilir.
THERMAL_PROFILE_DOMAIN_TOL = 0.05

#: P6B2-02 (ÖH D20) — ``axial_profile``ın KENDİ ``_basis`` metni köprünün
#: künye sözlüğünde bu ad altında taşınır. İki katmanın beyanı da ``_basis``
#: adını kullanıyor; aynı sözlükte çarpıştıklarında çağıranınki sessizce
#: eziliyordu ve CFD yolunun "Bartz ile sessizce değiştirme YASAK" cümlesi
#: tüketiciye HİÇ ulaşmıyordu (ölçüm: docs/scofield/raw/OH/D20/fea-cfd/a1/
#: once_p6b2_02.json). Ad TEK yerde tanımlıdır; bekçi bu sabiti ithal eder.
PROFIL_KAYNAK_BEYAN_ANAHTARI = "_profil_kaynak_basis"

#: P6B2-01 ŞARTI (Fable-D18, ÖH D24 / fea-cfd a2) — KÖPRÜNÜN TÜKETTİĞİ
#: ``axial_profile`` ANAHTARLARININ TEK KAYNAĞI.
#:
#: ``extract_thermal_inputs`` bu adları ya SAYI olarak okur ya da HÜKÜM
#: kaynağı olarak yargılar:
#:
#: * ``x_mm`` / ``h_g`` / ``T_recovery`` — sınır koşulunun sayılarıdır.
#: * ``wall_resolution``  — ``resolved is not True`` ise koşu FAIL-CLOSED
#:   reddedilir (aşağıdaki duvar çözünürlüğü kapısı, ÖH D16).
#: * ``resolution_ok``    — ``False`` ise koşu FAIL-CLOSED reddedilir
#:   (P8B2-02). Profili ÜRETEN katmanın kendi olumsuz hükmüdür ve köprü ona
#:   uyar; dolayısıyla alan TÜKETİLİR, "yeniden yayımlanan" bir künye alanı
#:   DEĞİLDİR.
#: * ``gas_properties_basis`` — ÖH D37 A2-1 termal 8. tur (yeniden
#:   denetim-7 Ş2): h(z)'nin γ / MW / c* kökeni. ``extract_thermal_inputs``
#:   bloğu okuyup durumunu girdi künyesine yazar
#:   (``h_profili.gaz_beyani``); ``_olumlu_hukum_kapisi`` aynı okumayla
#:   (``_profil_gaz_beyani``) YARGILAR: ``assumed_fields`` doluysa ya da
#:   blok yoksa / okunamıyorsa olumlu malzeme-sınırı hükmü verilmez.
#:   ÖLÇÜLDÜ (denetim7-termal/probe_B.json ``fea_normal.decl``): liste bu
#:   adı saymadığı için uç yanıtı bloğu "çözücünün OKUMADIĞI"
#:   (``supplied_by_caller``) alanlar arasında basıyordu — P6B2-01'in
#:   düzelttiği beyan yalanının aynı sınıfı.
#:
#: ``y_plus_max`` bu listede DEĞİLDİR ve olmamalıdır: yalnız reddin gerekçe
#: metnine sayı olarak girer, hiçbir dalı çevirmez — "republished" kalır.
#:
#: ÖLÇÜLDÜ (taban ``88a29d3``, ``docs/scofield/raw/OH/D24/fea-cfd/a2/
#: once_a2.json`` → ``P6B2-01``): uç katmanının beyanı ``resolution_ok``u
#: ``supplied_by_caller`` (yani "çözücünün OKUMADIĞI") altında gösteriyordu
#: ve ``_basis`` cümlesi ondan hiç söz etmiyordu — beyan, ürünün yaptığı
#: işi yanlış anlatıyordu. Liste ARTIK TEK YERDE: ``hrma/app.py``
#: ``_FEA_PROFILE_CONSUMED_KEYS`` bu nesnenin ta kendisidir (``is``).
THERMAL_PROFILE_CONSUMED_KEYS = (
    "x_mm", "h_g", "T_recovery", "wall_resolution", "resolution_ok",
    "gas_properties_basis")

#: Aynı listenin kullanıcıya dönük İngilizce gerekçesi. Uç katmanı bunu
#: ``axial_profile_declarations._basis`` cümlesinde basar; cümle de tek
#: yerde yaşar ki liste ile beyan birbirinden ayrı düşmesin.
THERMAL_PROFILE_CONSUMED_BASIS = (
    'the solver reads the boundary-condition arrays x_mm, h_g and '
    'T_recovery, and it also READS AND JUDGES three declarations: '
    'wall_resolution (a profile whose wall_resolution.resolved is not true '
    'is rejected outright, because an unresolved wall under-measures q_w '
    'and therefore h_g in the UNSAFE direction), resolution_ok (a '
    'profile whose own producer declares resolution_ok = False is rejected '
    'outright as well, P8B2-02 fail-closed: no wall-temperature verdict is '
    'published on an h(z) that its producer calls unvalidated) and '
    'gas_properties_basis (the origin of the gamma / MW / c* behind h(z): '
    'when its assumed_fields list is not empty, or when the block is '
    'missing or unreadable, the positive material-limit verdict is '
    'withheld - exceeds_* = null with the reason gas_properties_assumed or '
    'gas_properties_not_declared - while an exceedance is kept). y_plus_max '
    'is NOT consumed: it is only quoted inside the rejection message, so it '
    'stays below as a republished declaration')

#: P8B2-04 — İÇ İSTASYON hizası: profilin h(z) tepesi (boğaz) ile konturun
#: boğazı (en küçük yarıçap) arasında kabul edilen en büyük eksenel sapma
#: (kontur boyunun oranı). Yalnız uç noktalarına bakan
#: ``THERMAL_PROFILE_DOMAIN_TOL`` kapısı bir profilin İÇ istasyonlarının
#: tamamen kaydırılmış olmasını göremiyordu: ölçüldü — uçları AYNEN korunup
#: iç istasyonları t⁴ ile sıkıştırılmış profil kapıdan geçiyor, boğaz
#: istasyonu 66,431 mm'den 8,590 mm'ye (kontur boyunun %46,6'sı) kayıyor ve
#: çözücü 2.454,1 K tepe cidar basıyordu. Ürün akışında bu sapma ölçüldü:
#: hibrit/katı/sıvı üçünde de 0,000 mm — eşik ürünün kendi değerinin çok
#: üstünde, kusurun çok altındadır.
THERMAL_PROFILE_THROAT_TOL = 0.02

#: Çağıranın verdiği h(z) profilinin BOĞAZ değeriyle motorun KENDİ yayımladığı
#: boğaz gaz-tarafı katsayısı arasında kabul edilen en büyük bağıl sapma.
#: Gerekçe (P8B2-01): eski kapı yalnız ``isfinite`` + ``> 0`` denetliyordu;
#: büyüklük mertebesi hiç sınanmıyordu. Ölçüldü — Bartz'ın 1/50'si verilince
#: tepe cidar sıcaklığı 2.587,5 K'den 419,9 K'ye düşüyor ve "cidar eriyor"
#: hükmü sessizce "sorun yok"a dönüyordu (uyarı 1 → 0); 1e-9 çarpanında çözüm
#: ortam sıcaklığını (293,15 K) aynen geri veriyor ve yine status='ok'
#: basıyordu. Tolerans Bartz bağıntısının kendi saçılımından (deneye karşı
#: ±%20-30) alındı: motorun kendi kanalları arasındaki ölçülü ayrışma %6,58
#: (P8B2-10) bu bandın İÇİNDEDİR ve ürün yolunu kapatmaz; 50 kat / 99 kat /
#: 1e9 kat sapmalar bandın DIŞINDADIR ve fail-closed reddedilir.
THERMAL_HG_CROSS_CHECK_TOL = 0.25

#: V301/FİZİK-2 (NK-12): h(z) makullük kapısının ÇALIŞTIRILAMADIĞI hâlin
#: makine kodu — çapanın (motorun boğaz katsayılarının) malzemesi termal
#: ağın malzemesinden farklı. ``makulluk_kapisi.neden`` alanında durur ve
#: olumlu hükmü geri çeken neden kodunun (aşağıda) kaynağıdır.
HG_GATE_NOT_RUN_ANCHOR_MATERIAL = "anchor_material_differs_from_mesh"

#: Motorun boğaz gaz-tarafı ısı taşınım katsayısını [W/m²K] yayımladığı
#: alanlar (ölçüldü, P8B2-10: aynı boğaz için üç ayrı değer duruyor).
MOTOR_THROAT_HG_FIELDS = (
    ("heat_transfer_analysis", "heat_transfer_coefficients", "gas_side"),
    ("thermal_protection", "nozzle_entry_liner", "h_gas_W_m2K"),
)

#: Motorun boğaz ısı AKISINI yayımladığı alanlar ve alanın KENDİ birimini
#: W/m²'ye çeviren çarpan. Birim alan ADINDA yazılıdır ve alanlar arasında
#: DEĞİŞİR: ``throat_heat_flux`` W/m², ``throat_heat_flux_MW_m2`` MW/m².
#: Çarpansız kıyas 4,92e6 gibi anlamsız bir "ayrışma oranı" üretiyordu;
#: ortak birime çevrilince gerçek ayrışma 4,92× çıkıyor (ölçüldü,
#: P8B2-10). Beyan edilen sayı ANLAMLI olmalıdır — "kendi birimlerinde"
#: notu, birimleri karışık bir oranı dürüst yapmaz. Kapıya girmezler.
MOTOR_THROAT_FLUX_FIELDS = (
    (("heat_transfer_analysis", "gas_side_analysis", "throat_heat_flux"),
     1.0),
    (("heat_transfer_analysis", "wall_analysis", "design_heat_flux"), 1.0),
    (("nozzle_material_analysis", "throat_thermal",
      "throat_heat_flux_MW_m2"), 1.0e6),
)

#: V306/HİBRİT-NOZUL (FİZİK-2 DEVİR 1) — motorun LÜLE malzemesiyle kurduğu
#: boğaz gaz-tarafı katsayısının yolları. Hibrit motor bunu lüle eksenel
#: profilinin boğaz istasyonundan, motorun kendi gazıyla yayımlar
#: (``hybrid_rocket_engine._analyze_nozzle_material``): katsayı, malzemesi,
#: Bartz σ'nın referans cidarı (kamara zinciriyle AYNI ad ve birim, K) ve
#: gaz özelliklerinin kökeni. Ağ bu malzemeyle çözülüyorsa h(z) makullük
#: kapısı çapasını buradan alır; yoksa lüle bölgesi kapının dışında kalır
#: (``HG_GATE_NOT_RUN_ANCHOR_MATERIAL``, değişmedi).
MOTOR_NOZZLE_THROAT_HG_ANCHOR = {
    "h_g_W_m2K": ("nozzle_material_analysis", "throat_thermal",
                  "throat_h_g_W_m2K"),
    "material": ("nozzle_material_analysis", "throat_thermal",
                 "h_g_material"),
    "reference_wall_K": ("nozzle_material_analysis", "throat_thermal",
                         "gas_side_reference_wall_temperature"),
    "gas_properties_basis": ("nozzle_material_analysis", "throat_thermal",
                             "gas_properties_basis"),
}


def _nested_get(d, yol):
    """İç içe sözlükten yol boyunca değer; ara düğüm sözlük değilse None."""
    cur = d
    for anahtar in yol:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(anahtar)
    return cur


def _motor_bogaz_adaylari(motor_results: dict) -> dict:
    """Motorun KENDİ yayımladığı boğaz h_g ve ısı akısı değerleri (P8B2-10).

    Köprü termal sınır koşulunu çağıranın verdiği profilden kurar; bu
    fonksiyon aynı boğaz için motor sözlüğünde duran RAKİP değerleri alan
    yoluyla birlikte toplar ki ayrışma beyansız kalmasın ve h(z) kapısı
    (P8B2-01) çapasını motorun kendi fiziğinden alsın.
    """
    def _topla(alanlar):
        bulunan = {}
        for yol in alanlar:
            v = _finite_positive(_nested_get(motor_results, yol))
            if v is not None:
                bulunan[".".join(yol)] = v
        return bulunan

    def _topla_olcekli(alanlar):
        """Alanın kendi birimini ORTAK birime çeviren toplayıcı."""
        ham, ortak = {}, {}
        for yol, olcek in alanlar:
            v = _finite_positive(_nested_get(motor_results, yol))
            if v is None:
                continue
            ad = ".".join(yol)
            ham[ad] = v
            ortak[ad] = v * olcek
        return ham, ortak

    hg = _topla(MOTOR_THROAT_HG_FIELDS)
    akis_ham, akis_wm2 = _topla_olcekli(MOTOR_THROAT_FLUX_FIELDS)

    def _ayrisma(d):
        if len(d) < 2:
            return None
        return max(d.values()) / min(d.values())

    return {
        "h_g_W_m2K": hg,
        "h_g_ayrisma_orani": _ayrisma(hg),
        "isi_akisi": akis_ham,
        "isi_akisi_W_m2": akis_wm2,
        "isi_akisi_ayrisma_orani": _ayrisma(akis_wm2),
        "_basis": (
            "COMPETING values for the same throat in the motor result; the "
            "bridge builds its boundary condition from NONE of them but "
            "from the axial profile supplied by the caller (the motor "
            "result has no h(z)). The ``isi_akisi`` fields are in the unit "
            "they were PUBLISHED in; ``isi_akisi_W_m2`` is the same value "
            "converted to the common unit (W/m²) with the unit written in "
            "the field NAME, and the disagreement ratio is computed from "
            "THAT common unit — a ratio of mixed units is not declared. "
            "The root of this disagreement is in the heat transfer layer "
            "of the motor and is not repaired here; here it is DECLARED "
            "and serves as the anchor of the h(z) gate."),
    }

#: P8B2-12 — kamara silindiri uzantısının makullük eşiği: uzantı / en büyük
#: kontur yarıçapı. Ölçülen sağlıklı ürün değerleri: hibrit 18,51 · sıvı 1,02
#: (katı motor uzantı yayımlamaz). Motor tipi imzası yanlış okunduğunda aynı
#: alan mm yerine m sayılıyor ve oran 1022,97'ye çıkıyor — eşik sağlıklı
#: değerlerin 3 katından yüksek, hatanın 17 katından düşük seçildi.
CHAMBER_EXTENSION_MAX_L_OVER_R = 60.0

#: P8B2-13 — "ince cidar" (membran) öncülünün geçerlilik sınırı, t/r.
#: SAYI BURADA TANIMLANMAZ: yapısal katmanın kendi tek kaynağından
#: (``hrma.analysis.structural_analysis.THIN_WALL_T_OVER_R_LIMIT``, ÖH D15
#: / P5B1-08'de iki çıplak 0,1 birleştirilerek kurulmuştu) alınır ki
#: boyutlandırma, değerlendirme ve FEA köprüsü AYNI rejim eşiğini
#: kullansın (parametre tutarlılığı kuralı).
THIN_WALL_T_OVER_R_LIMIT = _THIN_WALL_T_OVER_R_LIMIT

# --- OH-DK-04 (v3 fea-yuk): YÜK MODELİ ------------------------------------
#: Yük modelinin iç basınç dağılımı adları (makine-okur künye alanı
#: ``load_model.distribution``).
#:
#: * ``isentropic_1d`` — hazne silindirinde P_c (enjektör ucu durgunluk
#:   basıncı; hazne içindeki ısı eklemeli akışın (Rayleigh) basınç kaybı
#:   İHMAL — beyanlı, gerilme için üst yön), daralan ve genişleyen bölümde
#:   1B izantropik statik basınç p(x) = P_c·(1 + (γ−1)/2·M²)^(−γ/(γ−1));
#:   M, A(x)/A*'tan: boğazdan önce ses-altı, sonra ses-üstü kök (Sutton &
#:   Biblarz 9. baskı Eş. 3-14, 3-7; Anderson, Modern Compressible Flow 3.
#:   baskı Eş. 5.20, 3.30).
#: * ``uniform_pc_fallback`` — γ yayımlanmamış/geçersizse ya da kontur
#:   boğaz kuramıyorsa bugünkü sabit P_c (iç yüzeyin HER yerinde); hangi
#:   nedenle düşüldüğü künyede ADIYLA yazılır.
YUK_DAGILIMI_IZANTROPIK = "isentropic_1d"
YUK_DAGILIMI_SABIT_GERI_DONUS = "uniform_pc_fallback"

#: Motorun izantropik genleşme katsayısını yayımladığı alan (üç motorda da
#: üst düzey ``gamma``; ölçüldü 14 Eki 2026, örnek motorlar: sıvı 1,17007
#: (= throat_meridional_check γ'sı), hibrit 1,15184 (hazne γ'sı,
#: combustion_analysis.performance.chamber_gamma), katı 1,122 (``gamma_basis``:
#: itki katsayısı ve genleşme oranı çözümlerinin AYNI değeri)).
YUK_GAMMA_ALANI = "gamma"

#: γ geçerlilik aralığı (fail-closed): 1 < γ ≤ 5/3. Alt sınır izantropik
#: bağıntının tanımı (γ − 1 paydada), üst sınır ideal gazın tek atomlu
#: sınırı (Anderson 3. baskı §1.4; ``analysis/pressurant_sizing.py`` helyum
#: kaydı aynı 5/3). Aralık dışı γ ile p(x) KURULMAZ, sabit P_c'ye dönülür.
YUK_GAMMA_ALT_SINIR = 1.0
YUK_GAMMA_UST_SINIR = 5.0 / 3.0

#: Kuvvet dengesi toleransı — |FEA mesnet eksenel tepkisi + analitik net
#: eksenel basınç kuvveti| / F_uç (F_uç = P_c·π·r_0²). HESAPTAN ÖNCE
#: yazıldı (14 Eki 2026) ve sonra GENİŞLETİLMEDİ. Gerekçe: FEA iç yüzey
#: yükünün eksenel toplamı, basıncın ağ yüzeyi üstündeki sayısal
#: integralidir; analitik taraf aynı büyüklüğün itki fonksiyonuyla kapalı
#: integralidir. Fark yalnız (i) kenar integralinin ayrıklaştırma hatası ve
#: (ii) iç köşe yuvarlatmasının boğazda ağın en dar kesitini A*'ın biraz
#: üstünde, hazne-lüle birleşiminde de birkaç kenarı silindir (P_c) bölgesine
#: bırakmasından gelir. Sabit P_c yolunda iki taraf da TAMDIR (fark makine
#: duyarlığı). Aşılırsa yük modeli çözülen ağı temsil etmiyor demektir ve
#: hüküm ``kuvvet_dengesi_tutmadi`` ile fail-closed geri çekilir.
#: ÖLÇÜLEN DERS (14 Eki, sıvı örnek, kanıt docs/scofield/raw/OH/V3/fea-yuk/):
#: ilk uygulama basıncı kenar UÇLARINDA değerlendirip kenar boyunca
#: doğrusal enterpole ediyordu; ürünün yayımladığı 64 istasyonlu ağda fark
#: 2,43e-3 çıktı (> tolerans; ikinci mertebeden yakınsıyor: 128 → 4,8e-4,
#: 256 → 1,5e-4). Hata yük vektörünün kendisindeydi (tutarlı yük ∫N·p
#: yerine doğrusal enterpolantının integrali); tutarlı yük Gauss
#: integraline (``structural_axisym.KENAR_GAUSS_XI``) taşındı, tolerans
#: DEĞİŞMEDİ. İKİNCİ DERS (aynı gün): boğazı İÇİNDE taşıyan kaba kenarda
#: (hibrit 2 kN/30 bar, ürün ağı 32×8) ses-altı → ses-üstü dal değişimi
#: kenarın ortasına düşünce fark 7,06e-4'e çıkıyordu (tolerans içinde ama
#: payı %30); kenar integrali p'nin düzgün olmadığı z'lerde (hazne→lüle,
#: boğaz) bölünür (``InnerPressureLoad.z_kesimleri``) → 8,1e-6. Kıyasın
#: analitik tarafı ağın İÇ YÜZEYİDİR (``_ag_yuzeyi_analitik_net``); motor
#: konturuna göre fark bilgi olarak yayımlanır (``_kuvvet_dengesi_hukmu``).
KUVVET_DENGESI_TOL = 1.0e-3

# Uyarı kodları — {code, params} sözleşmesi (i18n_common.js kaydı ayrı
# kalemdir; kod üreten tek yer burasıdır).
WARN_INPUTS_MISSING = "warn.fea.bridge_inputs_missing"
WARN_THERMAL_PROFILE_MISSING = "warn.fea.bridge_thermal_profile_missing"
WARN_THERMAL_SOLVER_UNAVAILABLE = "warn.fea.bridge_thermal_solver_unavailable"
#: V306/GÜVERTE-HATA (kalem 6, §5 B-N1): profil ⟷ ağ malzemesi uyuşmazlığı.
WARN_THERMAL_PROFILE_MATERIAL_MISMATCH = (
    "warn.fea.bridge_thermal_profile_material_mismatch")
#: Aynı reddin makine adı (``/api/fea/thermal`` 422 gövdesinin ``error``
#: alanı; uç bu adı köprüden okur, kendi denetimini yazmaz).
BRIDGE_REASON_PROFILE_MATERIAL_MISMATCH = "axial_profile_material_mismatch"
#: CFD akış yanıtının kararı ``diagnostic_only``: duvar profili bu hesaba girmez.
WARN_CFD_DIAGNOSTIC_ONLY = "warn.fea.cfd_diagnostic_only"
WARN_THERMAL_WALL_OVER_ALLOWABLE = "warn.fea.thermal_wall_over_allowable"
WARN_CHAMBER_EXTENSION_IMPLAUSIBLE = "warn.fea.chamber_extension_implausible"
WARN_PLANAR_GRAIN_UNSUPPORTED = "warn.fea.planar_grain_unsupported_type"
WARN_PLANAR_GRAIN_SHAPELY = "warn.fea.planar_grain_shapely_missing"
# P8B2-13 DEVREDİLEN BORÇ — ÖDENDİ (OH-FT-01, ÖH D31 fea-cfd a1).
# Eski hâlde ince cidar öncülü kırıldığında kullanıcıya gidecek UYARI KODU
# açılmamıştı; ölçüm yalnız ``meta.thin_wall`` içinde duruyordu ve devir
# "kod + sözlük kaydı birlikte açılacak sonraki kalem" diye ADSIZ
# bırakıldığı için hiç açılmadı. ÖLÇÜLDÜ (once_fea.json, C bölümü):
# ``git grep thin_wall_violated hrma/`` = 0 satır, köprünün döndürdüğü
# ``warnings`` = None, iki örnek motorda da ``thin_wall_holds = False``
# (hibrit t/r = 1,5880; katı t/r = 0,1819; sınır 0,10). Beyan ÇÖZÜM
# DEĞİLDİR (doktrin 1): öncül kırıldığında kullanıcı bunu GÖRMELİDİR.
# Kod burada üretilir, sözlük kaydı ``hrma/static/js/i18n_common.js``te
# (EN + TR) durur, panel onu kardeş tane dalının TEK çeviricisinden
# geçirir (doktrin 4 — ikinci çevirici yazılmadı).
WARN_THIN_WALL_VIOLATED = "warn.fea.thin_wall_violated"


def thin_wall_report(r_inner_m, thickness_m) -> dict:
    """P8B2-13 — "ince cidar" öncülünün ÖLÇÜLMÜŞ hâli (t/r ve sınır).

    Motorlar TEK bir kamara cidarı kalınlığı yayımlar; köprü o kalınlığı
    konturun TAMAMI boyunca uygular çünkü lüle için ayrı bir kalınlık
    kanalı yoktur (``meta.not_modelled`` bunu zaten sayar ve uydurma bir
    lüle cidarı konmaz — sahte veri yasağı). Bunun ölçülebilir sonucu,
    kamara için makul olan kalınlığın BOĞAZDA yarıçapla kıyaslanabilir
    hâle gelmesidir: ölçüldü (ÖH D22, taban ``b84b10a``, hibrit
    varsayılanı 2 kN/30 bar; kanıt
    ``docs/scofield/raw/OH/D22/fea-cfd/a1/once_mesh.json``) cidar
    19,4788 mm ⟷ boğaz yarıçapı 12,2751 mm, yani **t/r = 1,5869**; katı
    varsayılanında 2,9943 mm ⟷ 16,4624 mm, **t/r = 0,1819**. İkisi de
    ince-cidar sınırının (``THIN_WALL_T_OVER_R_LIMIT``) üstündedir.

    Bu bir ÖLÇÜM kapısıdır, bir düzeltme değil: eksik olan veri (lüle
    cidarı) uydurulamaz, o yüzden fail-closed davranış "sayıyı uydurma,
    öncülün kırıldığını ADIYLA söyle"dir. Köprünün kendi çözümü tam 2B
    eksenel simetrik elastisitedir ve membran varsayımına DAYANMAZ; öncül
    kırıldığında geçersiz olan şey, bu geometrinin GERÇEK motorun lülesini
    temsil ettiği iddiasıdır. Ölçü, sınır ve hüküm bu yüzden yayımlanır ve
    kırıldığında kullanıcıya uyarı gider.

    Dönüş: ``max_t_over_r``, ``limit``, ``thin_wall_holds``,
    ``r_inner_at_max_m``, ``thickness_at_max_m``, ``_basis``.
    """
    r = np.asarray(r_inner_m, dtype=float).ravel()
    t = np.asarray(thickness_m, dtype=float).ravel()
    if r.size == 0:
        raise ValueError(("thin_wall_report: the inner radius array is "
                          "empty."))
    if t.size == 1:
        t = np.full(r.shape, float(t[0]))
    if t.size != r.size:
        raise ValueError(
            "thin_wall_report: the thickness array must have the same size "
            f"as the inner radius array ({t.size} vs {r.size}).")
    gecerli = np.isfinite(r) & (r > 0.0) & np.isfinite(t)
    if not np.any(gecerli):
        raise ValueError(
            "thin_wall_report: no finite positive inner radius — the ratio "
            "cannot be measured and is not published.")
    oran = np.full(r.shape, -np.inf)
    oran[gecerli] = t[gecerli] / r[gecerli]
    i = int(np.argmax(oran))
    maks = float(oran[i])
    return {
        "max_t_over_r": maks,
        "limit": float(THIN_WALL_T_OVER_R_LIMIT),
        "thin_wall_holds": bool(maks <= THIN_WALL_T_OVER_R_LIMIT),
        "r_inner_at_max_m": float(r[i]),
        "thickness_at_max_m": float(t[i]),
        "outer_over_inner_at_max": float(1.0 + maks),
        "_basis": (
            "max(t/r_inner) is measured over the WHOLE contour and "
            "compared with the thin-wall (membrane) regime limit; the "
            "limit is the single source of the structural layer "
            "(hrma.analysis.structural_analysis.THIN_WALL_T_OVER_R_LIMIT). "
            "The ratio peaks at the throat because the motors publish one "
            "CHAMBER wall and the bridge applies it along the nozzle too — "
            "there is no separate thickness channel for the nozzle and "
            "none is assumed (meta.not_modelled). When the premise breaks, "
            "the 2D elasticity solution of the bridge does not become "
            "invalid; what becomes invalid is the claim that this geometry "
            "represents the real nozzle. outer_over_inner_at_max = mesh "
            "outer radius / inner radius (P8B2-13)."),
    }


def _warning(code: str, **params) -> dict:
    """Motor modülleriyle aynı {code, params} uyarı kaydı biçimi."""
    return {"code": code, "params": params}


def _finite_positive(value) -> Optional[float]:
    """Değeri float'a çevirir; sonlu ve > 0 değilse None döner."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(v) or v <= 0.0:
        return None
    return v


def _finite_nonnegative(value) -> Optional[float]:
    """Değeri float'a çevirir; sonlu ve >= 0 değilse None döner.

    Sıfırın meşru olduğu alanlar için (dış yüzey taşınım katsayısı h = 0
    "yalnız ışıma" demektir; yayıcılık ε = 0 "ışıma yok" demektir).
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(v) or v < 0.0:
        return None
    return v


# ---------------------------------------------------------------------------
# Motor tipi tespiti — yapısal blok imzasından (modül docstring'i).
# ---------------------------------------------------------------------------
def detect_engine_layout(motor_results: dict) -> Optional[str]:
    """Sonuç sözlüğünün hangi motor çözücüsünden geldiğini tespit eder.

    Sonuç sözlüklerinde ortak 'motor_type' alanı yoktur; üç çözücünün
    yapısal blokları birbiriyle çakışmayan alan adları taşır:

      hibrit : structural_analysis.chamber_analysis.wall_thickness_used_mm
               (hrma.analysis.structural_analysis.analyze_structure çıktısı)
      sıvı   : structural_analysis.chamber_structure.wall_thickness
               (liquid_rocket_engine._calculate_structural_loads çıktısı)
      katı   : structural_analysis.case_analysis.wall_thickness_mm
               (solid_rocket_engine._calculate_structural_analysis çıktısı)

    Hiçbiri yoksa None — çağıran red üretir, tahmin edilmez.
    """
    if not isinstance(motor_results, dict):
        return None
    sa = motor_results.get("structural_analysis")
    if not isinstance(sa, dict):
        return None
    ca = sa.get("chamber_analysis")
    if isinstance(ca, dict) and "wall_thickness_used_mm" in ca:
        return "hybrid"
    cs = sa.get("chamber_structure")
    if isinstance(cs, dict) and "wall_thickness" in cs:
        return "liquid"
    case = sa.get("case_analysis")
    if isinstance(case, dict) and "wall_thickness_mm" in case:
        return "solid"
    return None


# ---------------------------------------------------------------------------
# Tekil çıkarımlar — her biri (değer, beyan) ya da (None, eksik-açıklaması)
# döner; toplama extract_structural_inputs'ta yapılır.
# ---------------------------------------------------------------------------
def _extract_contour_points(motor_results: dict):
    """``nozzle_contour.points`` → (N, 2) [z_m, r_m] dizisi.

    Dönüş: (points | None, beyan | eksik-metni).
    """
    nc = motor_results.get("nozzle_contour")
    if not isinstance(nc, dict) or not nc.get("points"):
        return None, ("nozzle_contour.points is missing — the motor "
                      "published no contour (when the sampler fails the "
                      "motors leave the block out on purpose; no other "
                      "contour is put in its place)")
    try:
        pts = np.asarray(nc["points"], dtype=float)
    except (TypeError, ValueError):
        return None, ("nozzle_contour.points could not be converted to a "
                      "numeric (N, 2) list")
    if pts.ndim != 2 or pts.shape[1] != 2 or pts.shape[0] < 2:
        return None, ("nozzle_contour.points is not of shape (N, 2) with "
                      "at least 2 points")
    if not np.all(np.isfinite(pts)):
        return None, "nozzle_contour.points contains a non-finite value"
    if np.any(pts[:, 1] <= 0.0):
        return None, ("nozzle_contour.points contains a point with r <= 0 "
                      "— the axisymmetric wall solver does not cover the "
                      "axis")
    beyan = {
        "kaynak": "results['nozzle_contour']['points'] (metre, [z, r])",
        "nokta_sayisi": int(pts.shape[0]),
        "orijin_sozlesmesi": (
            "the first point is the convergent inlet (chamber-nozzle "
            "junction, z=0, r=chamber radius); z grows towards the exit"),
        "motor_beyani": nc.get("_basis"),
    }
    return pts, beyan


def _chamber_length_m(motor_results: dict, layout: str):
    """Kamara gövde (silindir) uzunluğu [m] — motor tipine göre birim.

    Dönüş: (uzunluk_m | None, beyan-metni). Birim haritası modül
    docstring'indedir; None fabrikasyon değil "uzatma yapılmadı" demektir.
    """
    if layout == "hybrid":
        v = _finite_positive(motor_results.get("chamber_length"))
        if v is None:
            return None, ("hybrid results['chamber_length'] is "
                          "missing/invalid — the chamber cylinder was not "
                          "added")
        return v, ("results['chamber_length'] [m] (hybrid self.L; verified "
                   "against the line chamber_length_mm = self.L * 1000)")
    if layout == "liquid":
        v = _finite_positive(motor_results.get("chamber_length"))
        if v is None:
            return None, ("liquid results['chamber_length'] is "
                          "missing/invalid — the chamber cylinder was not "
                          "added")
        return v / 1000.0, ("results['chamber_length'] [mm] / 1000 (liquid "
                            "cooling['chamber_length'] = m * 1000  # mm)")
    return None, ("the solid motor publishes no case length in its "
                  "top-level result (grain_length is the grain length, not "
                  "the case length) — the chamber cylinder was not added, "
                  "the contour starts at the chamber-nozzle junction")


def _extract_wall_thickness_m(motor_results: dict, layout: str):
    """Çözücünün gerçekten kullandığı cidar kalınlığı [m].

    Alan haritası modül docstring'inde; üçü de mm taşır. Dönüş:
    (kalınlık_m | None, beyan | eksik-metni).
    """
    sa = motor_results.get("structural_analysis")
    sa = sa if isinstance(sa, dict) else {}
    if layout == "hybrid":
        blok = sa.get("chamber_analysis") or {}
        t_mm = _finite_positive(blok.get("wall_thickness_used_mm"))
        alan = "structural_analysis.chamber_analysis.wall_thickness_used_mm"
        ek = f"design_mode={blok.get('design_mode')!r}"
    elif layout == "liquid":
        blok = sa.get("chamber_structure") or {}
        t_mm = _finite_positive(blok.get("wall_thickness"))
        alan = "structural_analysis.chamber_structure.wall_thickness"
        ek = f"source={blok.get('wall_thickness_source')!r}"
    elif layout == "solid":
        blok = sa.get("case_analysis") or {}
        t_mm = _finite_positive(blok.get("wall_thickness_mm"))
        alan = "structural_analysis.case_analysis.wall_thickness_mm"
        ek = "source=_case_design (user thickness or Barlow)"
    else:
        return None, ("the motor type could not be detected — the wall "
                      "thickness field is unknown")
    if t_mm is None:
        return None, (f"{alan} is missing/invalid — no default thickness is "
                      "assumed")
    return t_mm / 1000.0, f"{alan} [mm] / 1000; {ek}"


def _extract_material(motor_results: dict, layout: str):
    """Malzeme adı → materials_db E/ν + motorun yayımladığı akma dayanımı.

    Dönüş: (Material | None, beyan | eksik-metni). Akma önceliği motorun
    kendi yayımladığı değerdedir (modül docstring'i: katıda jenerik taban
    DB'den farklı olabilir; köprü SF'si çözücünün dayanımından sapmaz).
    """
    sa = motor_results.get("structural_analysis")
    sa = sa if isinstance(sa, dict) else {}
    yield_pa = None
    yield_kaynak = None
    # ÖH D15 fix-3 (P8B2-11 çelişkisi): "köprü derating içerir mi" sorusunun
    # cevabı MOTOR TİPİNE ve o koşumda motorun ne yayımladığına bağlıdır;
    # metinden çıkarılamaz. Tek makine-okur kaynak burasıdır — üç ayrı
    # cümlenin (kopru_yontemi / karşılaştırma beyanı / not_modelled) hepsi
    # bu bayrağı okur, kendi hikâyesini anlatmaz.
    yield_derate_edildi = False
    if layout == "hybrid":
        key = (sa.get("design_parameters") or {}).get("material")
        alan = "structural_analysis.design_parameters.material"
        mp = sa.get("material_properties") or {}
        yield_pa = _finite_positive(mp.get("yield_strength"))
        yield_kaynak = ("structural_analysis.material_properties.yield_strength "
                        "[Pa] (the materials_db record published by the "
                        "solver, room temperature)")
    elif layout == "liquid":
        cs = sa.get("chamber_structure") or {}
        key = cs.get("material_key")
        alan = "structural_analysis.chamber_structure.material_key"
        # P8B2-05: motor kendi hükmünü CİDAR SICAKLIĞINA DERATE edilmiş
        # akmayla veriyor (yield_strength_at_wall_temp); köprü oda
        # sıcaklığı değerini alınca aynı gerilme alanı için SF'yi
        # ölçülü %11,1 iyimser yayımlıyordu (1,1938 ⟷ 1,0743; dayanımda
        # %14,80). Motorun FİİLEN kullandığı dayanım varsa O kullanılır;
        # iki alandan gevşek olanı seçmek emniyetsiz yöndedir.
        y_wall_mpa = _finite_positive(cs.get("yield_strength_at_wall_temp"))
        y_room_mpa = _finite_positive(cs.get("yield_strength"))
        if y_wall_mpa is not None and (y_room_mpa is None
                                       or y_wall_mpa <= y_room_mpa):
            yield_pa = y_wall_mpa * 1e6
            yield_derate_edildi = True
            yield_kaynak = (
                "structural_analysis.chamber_structure.yield_strength_at_wall_temp "
                "[MPa] * 1e6 — the strength that the motor DERATED to the "
                "wall temperature and used in its own verdict (P8B2-05). "
                "The room-temperature value "
                + (f"{y_room_mpa:g} MPa" if y_room_mpa is not None
                   else "was not published")
                + (" and was not used for the verdict because it is less "
                   "strict."))
        elif y_room_mpa is not None:
            yield_pa = y_room_mpa * 1e6
            yield_kaynak = ("structural_analysis.chamber_structure.yield_strength "
                            "[MPa] * 1e6 (room temperature; for the field "
                            "yield_strength_at_wall_temp, derated to the "
                            "wall temperature, the motor "
                            + ("published no value"
                               if y_wall_mpa is None else
                               f"published {y_wall_mpa:g} MPa, but that value is LESS "
                               "STRICT than the room-temperature one — the "
                               "stricter one was taken") + ")")
        # V301/L-KABUK · L-B DEVİR 3: motor bu cidarın hükmünü GERİ
        # ÇEKTİYSE (erime/derating zarfı üstü sıcaklık) okunan akma geçerli
        # bir tasarım girdisi değildir; köprü sayıyı tanı olarak kullanır ve
        # hükmünü de geri çeker (``_sivi_motor_cidar_kapisi``).
        if yield_kaynak and cs.get("verdict_withheld") is True:
            yield_kaynak += (
                " — WARNING: the motor WITHHELD the structural verdict of "
                "this wall (chamber_structure.verdict_withheld); this "
                "yield strength is not a valid design input and the "
                "verdict of the bridge is withheld too "
                "(motor_cidar_hukmu_geri_cekildi)")
        if yield_kaynak and cs.get("wall_model") == "two_layer_regenerative":
            yield_kaynak += (
                " — two-layer regenerative wall: this block publishes the "
                "material of the OUTER SHELL (the layer that carries the "
                "pressure) and its yield strength at its own temperature; "
                "the liner is read separately at its own temperature "
                "(hukum.motor_cidar_kapisi.katman_akmalari)")
    elif layout == "solid":
        case = sa.get("case_analysis") or {}
        key = case.get("case_material")
        alan = "structural_analysis.case_analysis.case_material"
        y_mpa = _finite_positive(case.get("yield_strength_mpa"))
        if y_mpa is not None:
            yield_pa = y_mpa * 1e6
            yield_kaynak = ("structural_analysis.case_analysis.yield_strength_mpa "
                            "* 1e6 (the strength the solver ACTUALLY used "
                            "— it can be a user input or a generic floor, "
                            "so a difference from the DB record is "
                            "legitimate)")
    else:
        return None, ("the motor type could not be detected — the material "
                      "field is unknown")

    if not key or not isinstance(key, str):
        return None, f"{alan} is missing — no material is assumed"

    try:
        from hrma.data.materials_db import get_material
        rec = get_material(key)
    except (KeyError, ValueError):
        return None, (f"material '{key}' is not in materials_db — FEA cannot "
                      "be built without a source for E/ν (e.g. the "
                      "'composite' extra record of the solid motor carries "
                      "no E/ν); no other elastic constant is put in its "
                      "place")

    E = _finite_positive(rec.get("elastic_modulus"))
    nu = rec.get("poisson_ratio")
    try:
        nu = float(nu)
    except (TypeError, ValueError):
        nu = None
    if E is None or nu is None or not (0.0 < nu < 0.5):
        return None, (f"materials_db['{key}'] has no valid "
                      "elastic_modulus/poisson_ratio")

    if yield_pa is None:
        yield_pa = _finite_positive(rec.get("yield_strength"))
        yield_kaynak = (f"materials_db['{key}'].yield_strength [Pa] (the "
                        "motor result published no yield strength; DB "
                        "room-temperature value)")

    material = Material(E=E, nu=nu, yield_strength=yield_pa, name=key)
    beyan = {
        "ad_alani": alan,
        "ad": key,
        "E_nu_kaynagi": (f"materials_db['{key}'] (elastic_modulus, "
                         "poisson_ratio) — the motor solvers do not use "
                         "E/ν, the only source in the project is the DB"),
        "akma_kaynagi": yield_kaynak,
        # P8B2-11 tek hüküm: aşağıdaki üç cümle bu bayraktan türetilir.
        "akma_derate_edildi": bool(yield_derate_edildi),
        "E_Pa": E,
        "nu": nu,
        "yield_Pa": yield_pa,
    }
    return material, beyan


def _extract_motor_safety_factor(motor_results: dict, layout: str):
    """Motorun KENDİ yayımladığı yapısal emniyet katsayısı + alan adı.

    P8B2-11 (ÖH Z4): köprü aynı ürün yanıtına İKİNCİ bir emniyet katsayısı
    koyuyor ve motorunkiyle çelişkisini hiçbir alanda beyan etmiyordu.
    Ölçüldü (HEAD ``09f3207``, hibrit varsayılan koşumu): motor
    ``chamber_analysis.hoop_safety_factor = 1,7173`` ⟷ köprü
    ``min_safety_factor = 41,9966`` — aynı cidar, aynı basınç, aynı akma
    kaydı. Fark ÇELİŞKİ DEĞİL, MODEL FARKIDIR: motorun sayısı termal hoop
    gerilmesini ve sıcaklığa bağlı dayanım deratingini içerir (bu koşuda
    T_iç = 3283,9 K, retention = 0,15), köprününki lineer elastik iç basınç
    çözümüdür ve ikisini de ``meta.not_modelled`` zaten sayıyor. Beyansız
    yayımlandığında okuyucu hangisinin ne olduğunu bilemez; bu fonksiyon
    kıyasın SAYISINI ve KAYNAK ALANINI üretir.

    Dönüş: ``(sf | None, beyan_sozlugu | None)``.
    """
    sa = motor_results.get("structural_analysis")
    sa = sa if isinstance(sa, dict) else {}
    if layout == "hybrid":
        blok = sa.get("chamber_analysis") or {}
        aday = ("hoop_safety_factor", "von_mises_safety_factor")
        yol = "structural_analysis.chamber_analysis"
    elif layout == "liquid":
        blok = sa.get("chamber_structure") or {}
        aday = ("hoop_safety_factor", "safety_factor")
        yol = "structural_analysis.chamber_structure"
    elif layout == "solid":
        blok = sa.get("case_analysis") or {}
        aday = ("safety_factor",)
        yol = "structural_analysis.case_analysis"
    else:
        return None, None

    for ad in aday:
        sf = _finite_positive(blok.get(ad))
        if sf is None:
            continue
        return sf, {
            "alan": f"{yol}.{ad}",
            "deger": sf,
            "design_mode": blok.get("design_mode"),
            "safety_factor_is_tautological": blok.get(
                "safety_factor_is_tautological"),
            "kunye": blok.get("safety_factor_basis"),
        }
    return None, None


def _extract_pressure(motor_results: dict):
    """İç basınç yükü [Pa] + P(x) beyanı.

    Dönüş: (basınç_Pa | None, beyan | eksik-metni).
    """
    p_bar = _finite_positive(motor_results.get("chamber_pressure"))
    if p_bar is None:
        return None, ("results['chamber_pressure'] is missing/invalid — no "
                      "pressure load is assumed")
    beyan = {
        "kaynak": "results['chamber_pressure'] [bar] * PA_PER_BAR",
        "Pc_bar": p_bar,
        "Pc_Pa": p_bar * PA_PER_BAR,
        # OH-DK-04: dağılım artık yük modelinin künyesindedir
        # (``yuk_modeli`` / uç yanıtında ``load_model``): hazne silindirinde
        # P_c, lülede 1B izantropik p(x) + kapalı uç kuvveti; γ yoksa sabit
        # P_c geri dönüşü, nedeniyle.
        "dagilim": ("see the record of the load model "
                    "(girdiler.yuk_modeli; load_model in the endpoint "
                    "response) — OH-DK-04"),
    }
    return p_bar * PA_PER_BAR, beyan


# ---------------------------------------------------------------------------
# OH-DK-04 (v3 fea-yuk): istasyon bazlı iç basınç + kapalı uç kuvveti
# ---------------------------------------------------------------------------
class _IsentropicWallPressure:
    """İç yüzey noktalarında 1B izantropik statik basınç (çağrılabilir).

    ``structural_axisym.InnerPressureLoad.pressure_fn`` sözleşmesi:
    ``(z, r) -> p`` (aynı biçimli diziler; çözücü kenar Gauss noktalarında
    çağırır).

    * Nokta konverjan girişinin önündeyse (z < z_giris: hazne silindiri
      uzantısı) P_c — enjektör ucu durgunluk basıncı; hazne içi Rayleigh
      kaybı ihmal (beyanlı).
    * Aksi hâlde A/A* = (r/r_t)² (r_t = motor konturunun en dar yarıçapı);
      z ≤ z_t ses-altı, z > z_t ses-üstü kök (``hrma.flow.quasi1d``);
      p = P_c·(p/p0)(M). Ağın iç köşe yuvarlatması boğazda en dar kesiti
      A*'ın hafif üstünde bırakır (ölçüldü, sıvı örnek: A_min/A* = 1,00018);
      A/A* < 1 çıkarsa (sayısal) 1'e kırpılır (M = 1).

    Aynı ağ birden çok kez çözüldüğü için (iki mesnet kipi, sondalar) nokta
    başına sonuç önbelleğe alınır — hesap sınırlı kalır.
    """

    def __init__(self, p_c_pa: float, gamma: float, r_throat_m: float,
                 z_throat_m: float, z_inlet_m: float):
        self.p_c_pa = float(p_c_pa)
        self.gamma = float(gamma)
        self.r_throat_m = float(r_throat_m)
        self.z_throat_m = float(z_throat_m)
        self.z_inlet_m = float(z_inlet_m)
        self._onbellek = {}

    def __call__(self, z, r):
        z = np.asarray(z, dtype=float)
        r = np.asarray(r, dtype=float)
        zd, rd = z.reshape(-1), r.reshape(-1)
        out = np.empty(zd.shape, dtype=float)
        for k in range(zd.size):
            anahtar = (float(zd[k]), float(rd[k]))
            v = self._onbellek.get(anahtar)
            if v is None:
                if anahtar[0] < self.z_inlet_m:
                    v = self.p_c_pa
                else:
                    oran = max((anahtar[1] / self.r_throat_m) ** 2, 1.0)
                    M = _mach_from_area_ratio(
                        oran, self.gamma,
                        supersonic=anahtar[0] > self.z_throat_m)
                    v = self.p_c_pa * _isentropic_ratios(M, self.gamma)[1]
                self._onbellek[anahtar] = v
            out[k] = v
        return out.reshape(z.shape)


def _gecerli_gamma(motor_results: dict):
    """Motorun yayımladığı γ (``YUK_GAMMA_ALANI``) ya da (None, neden)."""
    ham = motor_results.get(YUK_GAMMA_ALANI)
    if ham is None:
        return None, (f"results['{YUK_GAMMA_ALANI}'] was not published")
    if isinstance(ham, bool):
        return None, f"results['{YUK_GAMMA_ALANI}'] is not a number (bool)"
    try:
        g = float(ham)
    except (TypeError, ValueError):
        return None, f"results['{YUK_GAMMA_ALANI}'] could not be converted to a number"
    if not np.isfinite(g):
        return None, f"results['{YUK_GAMMA_ALANI}'] is not finite"
    if not (YUK_GAMMA_ALT_SINIR < g <= YUK_GAMMA_UST_SINIR):
        return None, (f"results['{YUK_GAMMA_ALANI}'] = {g:g} is outside its validity range "
                      f"({YUK_GAMMA_ALT_SINIR:g} < γ ≤ {YUK_GAMMA_UST_SINIR:.6g})")
    return g, None


def _izantropik_itki_fonksiyonu(gamma: float, oran: float, ses_ustu: bool):
    """I/(P_c·A*) = (p/P_c)·(A/A*)·(1 + γM²) — 1B izantropik itki fonksiyonu.

    d(p·A·(1 + γM²)) = p·dA (sürekli, adyabatik, sürtünmesiz akış;
    Sutton & Biblarz 9. baskı Eş. 2-13'ün kontrol hacmi momentumu), yani
    ∫ p dA iki kesit arasında I farkıdır — kenar enterpolasyonuna bağlı
    OLMAYAN kapalı form; kuvvet dengesinin analitik tarafı budur.
    """
    oran = max(float(oran), 1.0)
    M = _mach_from_area_ratio(oran, gamma, supersonic=ses_ustu)
    pr = _isentropic_ratios(M, gamma)[1]
    return pr * oran * (1.0 + gamma * M * M)


def _ablatif_astar_m(motor_results: dict, layout, pts) -> float:
    """Kabuğun gaz konturundan uzaklığı [m]: (kabuk iç çapı − oda çapı)/2.

    Yalnız sıvıda ve motor kabuğun iç çapını oda çapından büyük
    yayımladığında sıfırdan farklıdır (``shell_bore_diameter_mm``)."""
    if layout != "liquid":
        return 0.0
    cs = ((motor_results.get("structural_analysis") or {})
          .get("chamber_structure") or {})
    bore = _finite_positive(cs.get("shell_bore_diameter_mm"))
    if bore is None:
        return 0.0
    fark = bore / 2000.0 - float(np.asarray(pts, dtype=float)[0, 1])
    return float(fark) if fark > 1e-6 else 0.0


def _yuk_modeli_kur(motor_results: dict, contour, nozzle_pts,
                    p_c_pa: float, ext_m, govde: Optional[dict] = None,
                    birlesim: tuple = (), astar_m: float = 0.0) -> tuple:
    """İç basınç yük modeli (``InnerPressureLoad``) + makine-okur künye.

    govde     : ``drawn_nozzle_wall`` kaydı ya da None. Verilirse ağın
        nozulda iç yüzü gaz konturu değil çizilen gövdedir; p(z) gaz
        konturundan, eksenel itiş oturma konisinden (``housing_pressure``).
        Yükü yeniden kurmaya yeten sayılar künyede: ``housing_load``.
    birlesim  : hükme girmeyen birleşim aralığı (``nozzle_wall.joint_band``).
    astar_m   : basıncı taşıyan kabuğun gaz konturundan uzaklığı (sıvıda
        ablatif astar). Sıfır değilse kabuğun iç yüzü ``contour``dur ve
        p(z) aynı istasyonun gaz yarıçapından okunur; astar dayanıma
        sayılmaz, basıncı olduğu gibi aktarır (içi dolu kap: ön uçta da
        kabuğun bütün kesitine).

    contour   : çözücüye giden kontur (varsa kamara uzantısı dâhil), [z, r].
    nozzle_pts: motorun yayımladığı lüle noktaları (z=0 konverjan girişi).

    Kapalı uç kuvveti F_uç = P_c·π·r_0² (r_0 = FEA alanının z_min ucundaki
    iç yarıçap): ön uçtaki kapalı hacmin (hazne/kasa + enjektör/ön kapak)
    düzgün P_c altındaki net eksenel kuvveti — hibrit/sıvıda hazne
    silindirinin enjektör ucu, katıda (uzantı yok) lüle giriş kesitine
    kasa/arka kapaktan aktarılan eşdeğer yük. z_min uç yüzüne −z yönünde
    düzgün çekiş olarak uygulanır.
    """
    pts = np.asarray(nozzle_pts, dtype=float)
    kontur = np.asarray(contour, dtype=float)
    r0 = float(kontur[0, 1])
    F_uc = float(p_c_pa) * np.pi * r0 * r0
    i_t = int(np.argmin(pts[:, 1]))
    r_t = float(pts[i_t, 1])
    z_t = float(pts[i_t, 0])
    z_in = float(pts[0, 0])
    r_in = float(pts[0, 1])
    r_e = float(pts[-1, 1])

    gamma, gamma_nedeni = _gecerli_gamma(motor_results)
    geri_donus_nedeni = None
    if gamma is None:
        geri_donus_nedeni = gamma_nedeni
    elif not (r_t > 0.0 and np.isfinite(r_t)):
        geri_donus_nedeni = ("the throat radius could not be built from the "
                             "contour")

    kapsam = (
        "PRESSURE LOAD ONLY: internal surface pressure + the equivalent "
        "axial force of the closed end. The thermal load (stress from "
        "temperature differences) is OUTSIDE THE SCOPE of this result. "
        "Temperature-dependent strength is out of scope too: the bridge "
        "builds no temperature field, the yield strength is the value "
        "published by the motor (for liquids the value derated to the wall "
        "temperature — girdiler.malzeme.akma_kaynagi) and that "
        "temperature-strength pairing is not verified by this FEA. Ambient "
        "pressure is not modelled (outer surface unloaded, internal "
        "pressure absolute).")
    uc = {
        "force_n": F_uc,
        "r0_m": r0,
        "formula": "F_uc = P_c * pi * r0^2",
        "applied_at": ("the z_min end face of the FEA domain "
                       "(hybrid/liquid: injector end of the chamber "
                       "cylinder; solid: forward end of the case cylinder "
                       "— forward closure; nozzle inlet section if there "
                       "is no motor_geometry), an axial pull in the −z "
                       "direction spread evenly over the section"),
        "support_modes": (
            "in the z_min mode (forward end supported; thrust connection "
            "at the injector end) the force acts on the constrained nodes "
            "and goes DIRECTLY to the support, it does not load the wall; "
            "in the z_max mode (exit end supported) the force travels "
            "along the wall — a closed-end pressure vessel. The bridge "
            "solves both modes and publishes the MORE PESSIMISTIC one "
            "(P8B2-09); the withdrawal kisit_yeri_duyarliligi_yuksek stays "
            "in place."),
    }
    if geri_donus_nedeni is None:
        dagilim = YUK_DAGILIMI_IZANTROPIK
        profil = _IsentropicWallPressure(p_c_pa, gamma, r_t, z_t, z_in)
        # Analitik net eksenel basınç kuvveti (+z çıkışa doğru), itki
        # fonksiyonuyla kapalı form: −F_uç + (I_giriş − I*) − (I_çıkış − I*).
        A_t = np.pi * r_t * r_t
        I_t = _izantropik_itki_fonksiyonu(gamma, 1.0, False)
        I_in = _izantropik_itki_fonksiyonu(gamma, (r_in / r_t) ** 2, False)
        I_e = _izantropik_itki_fonksiyonu(gamma, (r_e / r_t) ** 2, True)
        yakinsak = float(p_c_pa) * A_t * (I_in - I_t)
        iraksak = float(p_c_pa) * A_t * (I_e - I_t)
        p_t_oran = _isentropic_ratios(1.0, gamma)[1]
        p_e_oran = _isentropic_ratios(_mach_from_area_ratio(
            max((r_e / r_t) ** 2, 1.0), gamma, supersonic=True), gamma)[1]
        dagilim_kunye = {
            "gamma": gamma,
            "gamma_field": f"results['{YUK_GAMMA_ALANI}']",
            "throat_radius_m": r_t,
            "throat_z_m": z_t,
            "inlet_z_m": z_in,
            "throat_pressure_ratio": float(p_t_oran),
            "exit_pressure_ratio": float(p_e_oran),
            "chamber_cylinder": (
                "P_c (stagnation pressure at the injector end; the "
                "pressure loss of the heated flow in the chamber "
                "(Rayleigh) is NEGLECTED — the conservative side for "
                "stress)" if ext_m else
                "the chamber cylinder is not in the FEA domain (the "
                "chamber extension was not added)"),
            "nozzle": (
                "1D isentropic static pressure p = "
                "P_c·(1+(γ−1)/2·M²)^(−γ/(γ−1)); M from A(x)/A* = (r/r_t)² "
                "— subsonic root before the throat, supersonic root after "
                "it (hrma.flow.quasi1d). Evaluated at 3 Gauss points on "
                "the inner surface edges of the mesh and distributed as a "
                "consistent nodal load; shocks/separation inside the "
                "nozzle are NOT MODELLED (full supersonic expansion)"),
        }
    else:
        dagilim = YUK_DAGILIMI_SABIT_GERI_DONUS
        profil = None
        A_in = np.pi * r_in * r_in
        A_e = np.pi * r_e * r_e
        A_t = np.pi * r_t * r_t
        yakinsak = float(p_c_pa) * (A_in - A_t)
        iraksak = float(p_c_pa) * (A_e - A_t)
        dagilim_kunye = {
            "gamma": None,
            "gamma_field": f"results['{YUK_GAMMA_ALANI}']",
            "fallback_reason": geri_donus_nedeni,
            "nozzle": (
                "CONSTANT P_c (fallback): P_c everywhere on the inner "
                "surface. In isentropic flow the static pressure falls "
                "monotonically towards the exit (Sutton & Biblarz 9th ed. "
                "Ch. 3); constant P_c is the UPPER BOUND of the internal "
                "pressure, but together with the closed-end force it is "
                "NOT PROVEN that the stress field is conservative "
                "everywhere (the sign of the axial force depends on the "
                "support mode)"),
        }
    if astar_m > 0.0:
        sabit = float(p_c_pa)
        profil = GasContourPressure(
            profil or (lambda z, r: np.full(np.shape(z), sabit)), pts)
        nozul = kontur[kontur[:, 0] >= z_in]
        kes = (z_in, z_t)
        yakinsak = axial_pressure_force(nozul[nozul[:, 0] <= z_t], profil,
                                        kes)
        iraksak = -axial_pressure_force(nozul[nozul[:, 0] >= z_t], profil,
                                        kes)
    net = -F_uc + yakinsak - iraksak
    kunye = {
        "distribution": dagilim,
        "p_c_pa": float(p_c_pa),
        "end_force": uc,
        "analytic_axial": {
            "end_force_n": -F_uc,
            "convergent_n": yakinsak,
            "divergent_n": -iraksak,
            "net_n": net,
            "_basis": (
                "+z points to the exit. net = −F_end + ∫_convergent p dA − "
                "∫_divergent p dA; for the isentropic distribution the "
                "integrals are closed-form differences of the impulse "
                "function I = p·A·(1+γM²) (d(I) = p·dA), for constant P_c "
                "they are P_c·ΔA. The chamber cylinder has no axial "
                "projection. The axial support reaction of the FEA must "
                "equal the NEGATIVE of this net force."),
        },
        "scope": kapsam,
        **dagilim_kunye,
    }
    # p(x)'in düzgün olmadığı z'ler: hazne→lüle geçişi (P_c → izantropik)
    # ve boğaz (ses-altı → ses-üstü dal). Tutarlı yük integrali bu
    # noktalarda kenarı böler.
    kesimler = ((z_in, z_t) if profil is not None else ())
    if astar_m > 0.0:
        kunye["analytic_axial"]["_basis"] += (
            " Here the integrals are taken numerically on the shell, which "
            "stands outside the ablative liner.")
        kunye["housing_load"] = {
            "gas_z_m": pts[:, 0].tolist(), "gas_r_m": pts[:, 1].tolist(),
            "blend_m": 0.0, "seat_end_m": z_in, "seat_factor": 1.0,
            "cuts_m": list(kesimler), "liner_m": float(astar_m),
            "_basis": (
                "the pressure shell stands outside the ablative liner "
                "(chamber_structure.shell_bore_diameter_mm); p(z) is read at "
                "the gas radius of the same station and passes through the "
                "liner unchanged; the liner carries no load")}
    elif govde is not None:
        sabit = float(p_c_pa)
        temel = profil or (lambda z, r: np.full(np.shape(z), sabit))
        gecis = float(govde.get("blend_length_m") or 0.0)
        profil = housing_pressure(temel, pts, govde["contour"], gecis,
                                  yakinsak - iraksak, kesimler)
        kesimler = tuple(sorted({*kesimler, -gecis, 0.0,
                                 profil.seat_end_m}))
        kunye["housing_load"] = {
            "gas_z_m": pts[:, 0].tolist(), "gas_r_m": pts[:, 1].tolist(),
            "blend_m": gecis, "seat_end_m": profil.seat_end_m,
            "seat_factor": profil.seat_factor, "cuts_m": list(kesimler),
            "_basis": (
                "the mesh carries the drawn nozzle housing, not the gas "
                "contour: p(z) is read at the gas radius of the same "
                "station; the inserts seat without friction, so the axial "
                "gas force on them reaches the housing as normal pressure "
                "on the seat cone (0 ... seat_end_m), seat_factor times "
                "p(z), fixed by the axial balance with the gas contour; no "
                "pressure acts on the joint taper (-blend_m ... 0), which "
                "stands for the flange ring")}
    yuk = InnerPressureLoad(p_ref_pa=float(p_c_pa), pressure_fn=profil,
                            end_force_n=F_uc, z_kesimleri=kesimler,
                            kunye=kunye, birlesim_bandi=tuple(birlesim))
    return yuk, kunye


def load_function(kunye: dict):
    """Yayımlanan yük künyesinden iç yüz basıncı ``p(z, r)`` [Pa].

    Çözücünün uyguladığı işlevin aynısı; dışa aktarım (``transfer.sources``)
    ve denge denetimi yükü buradan yeniden kurar."""
    p_c = float(kunye["p_c_pa"])
    if kunye.get("distribution") == YUK_DAGILIMI_IZANTROPIK:
        temel = _IsentropicWallPressure(
            p_c, float(kunye["gamma"]), float(kunye["throat_radius_m"]),
            float(kunye["throat_z_m"]), float(kunye["inlet_z_m"]))
    else:
        def temel(z, r):
            return np.full(np.shape(z), p_c)
    q = kunye.get("housing_load")
    if not q:
        return temel
    return GasContourPressure(
        temel, np.column_stack([q["gas_z_m"], q["gas_r_m"]]), q["blend_m"],
        q["seat_end_m"], q["seat_factor"])


def _ag_yuzeyi_analitik_net(kunye: dict, mesh):
    """Ağın İÇ YÜZEYİ üstünde analitik net eksenel basınç kuvveti [N].

    Çizilen gövde ağında (``housing_load``) kapalı biçim yoktur: aynı yük
    işlevi iç yüz üstünde sayısal toplanır.

    Basınç alanı motor akışınındır (P_c, γ, A*); yüzey FEA'nın kendi iç
    yüzeyidir (yeniden örneklenmiş + köşesi yuvarlatılmış kontur). Her
    bölgede p yalnız A'nın fonksiyonu olduğundan ∫ p dA YOLDAN BAĞIMSIZDIR
    ve uç kesitlerin alanıyla kapalı biçimde alınır:

        silindir (z < z_giris)      : P_c·(A_0 − A_giris)
        yakınsak (z_giris ≤ z ≤ z_t): I_alt(A_giris) − I_alt(A_zt)
        ıraksak  (z > z_t)          : −(I_üst(A_çıkış) − I_üst(A_zt))
        net = −F_uç + toplam                       (+z çıkışa doğru)

    A_giris ve A_zt, iç yüzey çokgeninin z_giris ve z_t'deki yarıçapından
    (doğrusal enterpolasyon). Sabit P_c'de: −F_uç + P_c·(A_0 − A_çıkış).
    """
    grid = np.asarray(mesh.node_index_grid, dtype=int)
    ic = np.asarray(mesh.nodes, dtype=float)[grid[:, 0]]
    z_ic, r_ic = ic[:, 0], ic[:, 1]
    p_c = float(kunye["p_c_pa"])
    F_uc = float(kunye["end_force"]["force_n"])
    A0 = np.pi * r_ic[0] ** 2
    Ae = np.pi * r_ic[-1] ** 2
    if kunye.get("radial_only"):
        # V3.0.5 SIVI-CIDAR: yalnız radyal yükün eksenel bileşkesi sıfır.
        return -F_uc
    if kunye.get("housing_load"):
        # Çizilen gövde: p, iç yüzün alanının fonksiyonu değildir; ∫ p dA
        # sayısal alınır (çözücünün 3 noktalı düğüm yükünden ayrı kural).
        return -F_uc + axial_pressure_force(
            ic, load_function(kunye), kunye["housing_load"]["cuts_m"])
    if kunye.get("distribution") != YUK_DAGILIMI_IZANTROPIK:
        return -F_uc + p_c * (A0 - Ae)
    g = float(kunye["gamma"])
    r_t = float(kunye["throat_radius_m"])
    A_t = np.pi * r_t * r_t
    z_g = float(kunye["inlet_z_m"])
    z_t = float(kunye["throat_z_m"])
    A_g = np.pi * float(np.interp(z_g, z_ic, r_ic)) ** 2
    A_m = np.pi * float(np.interp(z_t, z_ic, r_ic)) ** 2
    silindir = p_c * (A0 - A_g)
    yakinsak = p_c * A_t * (_izantropik_itki_fonksiyonu(g, A_g / A_t, False)
                            - _izantropik_itki_fonksiyonu(g, A_m / A_t, False))
    iraksak = p_c * A_t * (_izantropik_itki_fonksiyonu(g, Ae / A_t, True)
                           - _izantropik_itki_fonksiyonu(g, A_m / A_t, True))
    return -F_uc + silindir + yakinsak - iraksak


def _kuvvet_dengesi_hukmu(kunye: dict, cozucu_meta: dict, mesh=None) -> dict:
    """FEA mesnet tepkisi ⟷ analitik net eksenel kuvvet (OH-DK-04).

    HÜKÜM KIYASI ağın iç yüzeyi üstündeki analitik nettir
    (``_ag_yuzeyi_analitik_net``): yük vektörünün, uç kuvvetinin ve mesnet
    tepkisinin doğruluğunu sınar. Motor konturu üstündeki analitik net
    (``analytic_axial.net_n``) de yayımlanır; ikisinin farkı ağın motor
    geometrisini (özellikle boğazı) ne kadar temsil ettiğidir ve hüküm
    kapısı DEĞİLDİR — o fark ağ yakınsamasının konusudur (ölçüldü: sıvı
    örnek 2 mm cidar, 64 istasyonlu ürün ağında ağın en dar kesiti A*'ın
    %1,32 üstünde; motor konturuna göre fark 1,12e-3, ağ yüzeyine göre
    çok daha küçük — kanıt docs/scofield/raw/OH/V3/fea-yuk/).
    """
    kd = (cozucu_meta or {}).get("kuvvet_dengesi") or {}
    tepki = kd.get("mesnet_eksenel_tepkisi_n")
    net_motor = ((kunye or {}).get("analytic_axial") or {}).get("net_n")
    F_uc = ((kunye or {}).get("end_force") or {}).get("force_n")
    net_ag = None
    ag_hatasi = None
    if mesh is not None and kunye:
        try:
            net_ag = float(_ag_yuzeyi_analitik_net(kunye, mesh))
        except (KeyError, TypeError, ValueError) as exc:
            ag_hatasi = f"{type(exc).__name__}: {exc}"
    # V3.0.5 SIVI-CIDAR: uç kuvveti olmayan (yalnız radyal) yükte ölçek
    # künyenin ``axial_scale_n`` alanıdır; öteki yollar bit-aynı (F_uç).
    if not F_uc and (kunye or {}).get("radial_only"):
        F_uc = (kunye or {}).get("axial_scale_n")
    if tepki is None or net_ag is None or not F_uc:
        return {"measured": False, "holds": None, "tol": KUVVET_DENGESI_TOL,
                "error": ag_hatasi,
                "_basis": "no support reaction or no analytic net force — "
                          "the balance COULD NOT BE MEASURED (fail-closed: "
                          "no verdict is given)"}
    fark = abs(float(tepki) + net_ag) / float(F_uc)
    return {
        "measured": True,
        "fea_support_reaction_n": float(tepki),
        "fea_applied_axial_n": kd.get("uygulanan_eksenel_yuk_n"),
        "fea_pressure_axial_n": kd.get("ic_basinc_eksenel_n"),
        "fea_end_force_axial_n": kd.get("uc_kuvveti_eksenel_n"),
        "support_mode": kd.get("mesnet"),
        "analytic_net_axial_mesh_surface_n": net_ag,
        "analytic_net_axial_motor_contour_n": (
            None if net_motor is None else float(net_motor)),
        "rel_error": float(fark),
        "rel_error_vs_motor_contour": (
            None if net_motor is None
            else float(abs(float(tepki) + float(net_motor)) / float(F_uc))),
        "tol": KUVVET_DENGESI_TOL,
        "holds": bool(fark <= KUVVET_DENGESI_TOL),
        "_basis": (
            "rel_error = |axial support reaction of the FEA + analytic net "
            "axial pressure force (on the inner surface of the mesh, "
            "closed form with the impulse function)| / F_end; the "
            "tolerance was written BEFORE THE CALCULATION "
            "(KUVVET_DENGESI_TOL, reason in bridge.py). If it does not "
            "hold, the load model does not represent the solved mesh and "
            "the verdict is withheld with kuvvet_dengesi_tutmadi. "
            "rel_error_vs_motor_contour is the same comparison on the "
            "motor contour: its difference is the error of the mesh in "
            "representing the motor geometry, it is not a verdict gate "
            "(information)."),
    }


# ---------------------------------------------------------------------------
# Toplayıcı: motor sonucu → yapısal FEA girdi paketi
# ---------------------------------------------------------------------------
def _kati_kasa_ve_lule(motor_results: dict):
    """Katı motorun KASA silindiri + CAD lülesi (V306/KATI-MODEL, M-KATI-10).

    Dönüş: ``(lule_noktalari_m | None, kasa_boyu_m | None, beyan)``.

    ÖLÇÜLDÜ (mühendis turu L2, taban 277e53c10'da yeniden üretildi:
    ``docs/scofield/raw/OH/V306/kati-model/once.json``): Analiz Merkezi
    "Kamara + nozul cidarı" satırının ağı z 0-0,192 m, yani YALNIZ lüleydi;
    1315 mm'lik kasa silindiri ağda yoktu, çünkü katı üst düzey sonuçta kasa
    boyu yayımlamıyor diye uzantı yapılmıyordu. Oysa katı yanıt kasayı
    ``motor_geometry`` sözlüğünde METRE ile yayımlar (STEP/STL'in çizdiği
    geometri: ``chamber_diameter`` = kasa İÇ çapı, ``chamber_length`` = kasa
    iç boyu, ``export.motor_geometry.solid_results_to_motor_geometry``).

    Katının yayımlanan ``nozzle_contour``u yakınsak girişi TANE dış
    yarıçapından başlatır (L2: 49 mm), kasa iç yarıçapı ise 52 mm'dir
    (astar + yalıtım arada); silindir konturun ilk noktasına eklenemez
    (cidar 3 mm'lik basamak yapardı). FEA bu yüzden CAD'in çizdiği lüleyi
    kullanır: AYNI örnekleyici (``sample_nozzle_inner_contour``) AYNI
    ``motor_geometry`` sözlüğüyle, yakınsak giriş kasa iç yarıçapında —
    STEP'teki kasa + lüle zinciri. Ön kapak kapalı uç eşdeğer eksenel
    kuvvetiyle temsil edilir (hibrit/sıvıyla aynı yük modeli); arka kapak
    yakınsak bölümün kendisidir. Alan eksikse uzantı yapılmaz ve neden
    ADIYLA yazılır (uydurma boy yok).
    """
    md = motor_results.get("motor_geometry")
    if not isinstance(md, dict):
        return None, None, ("the solid result has no motor_geometry block "
                            "— the case cylinder was not added")
    L = _finite_positive(md.get("chamber_length"))
    D = _finite_positive(md.get("chamber_diameter"))
    if L is None or D is None:
        return None, None, ("motor_geometry.chamber_length / "
                            "chamber_diameter (case inner length / inner "
                            "diameter, m) is missing — the case cylinder "
                            "was not added")
    try:
        from hrma.engines.nozzle_design import sample_nozzle_inner_contour
        pts_mm, _meta = sample_nozzle_inner_contour(md)
        pts = np.asarray(pts_mm, dtype=float) / 1000.0
    except Exception as hata:  # noqa: BLE001 — künyeye adıyla yazılır
        return None, None, (f"the CAD nozzle could not be sampled ({type(hata).__name__}: "
                            f"{hata}) — the case cylinder was not added")
    if (pts.ndim != 2 or pts.shape[0] < 2 or not np.all(np.isfinite(pts))
            or abs(float(pts[0, 0])) > 1e-12
            or abs(float(pts[0, 1]) - D / 2.0) > 1e-9 * max(D, 1.0)):
        return None, None, ("the convergent inlet of the CAD nozzle is not "
                            "at the case inner radius and z=0 — the case "
                            "cylinder was not added")
    return pts, L, (
        "motor_geometry.chamber_length [m] (case inner length, STEP/STL "
        "case); case inner radius motor_geometry.chamber_diameter/2; the "
        "nozzle is the contour sampled by the CAD "
        "(sample_nozzle_inner_contour(motor_geometry), convergent inlet at "
        "the case inner radius); the forward closure is the equivalent "
        "axial force of the closed end, the aft closure is the convergent "
        "section")



def extract_structural_inputs(motor_results: dict,
                              include_chamber: bool = True) -> dict:
    """Motor sonuç sözlüğünden D1 çözücü girdilerini çıkarır.

    Başarıda ``status='ok'`` + kontur/kalınlık/malzeme/yük + alan-alan
    ``_basis`` zinciri; herhangi bir girdi eksikse ``status='NOT_MODELLED'``
    + TÜM eksiklerin listesi (ilkinde durulmaz — teşhis tam olsun) döner.
    Redli sonuçta hiçbir gerilme/SF alanı bulunmaz (sahte veri yasağı).

    include_chamber: True ise kamara silindiri motorun kendi uzunluk
    alanından konturun önüne eklenir (birim haritası modül docstring'inde);
    alan yoksa uzatma sessizce atlanmaz, beyanla atlanır.
    """
    if not isinstance(motor_results, dict):
        return {
            "status": BRIDGE_STATUS_NOT_MODELLED,
            "engine_layout": None,
            "missing": ["motor_results"],
            "reason": "the motor result is not an object",
            "warning": _warning(WARN_INPUTS_MISSING, missing="motor_results"),
        }

    layout = detect_engine_layout(motor_results)
    missing = []
    notlar = {}

    pts, kontur_beyan = _extract_contour_points(motor_results)
    if pts is None:
        missing.append("nozzle_contour.points")
        notlar["kontur"] = kontur_beyan

    if layout is None:
        missing.append("structural_analysis (motor type signature)")
        notlar["motor_tipi"] = (
            "the structural block signature was not found (no "
            "chamber_analysis / chamber_structure / case_analysis) — the "
            "wall and material fields cannot be resolved and are not "
            "guessed")
        thickness = material = pressure = None
        t_beyan = m_beyan = p_beyan = None
    else:
        thickness, t_beyan = _extract_wall_thickness_m(motor_results, layout)
        if thickness is None:
            missing.append("wall thickness")
            notlar["cidar"] = t_beyan
        material, m_beyan = _extract_material(motor_results, layout)
        if material is None:
            missing.append("material (E, ν, yield strength)")
            notlar["malzeme"] = m_beyan
        pressure, p_beyan = _extract_pressure(motor_results)
        if pressure is None:
            missing.append("chamber_pressure")
            notlar["basinc"] = p_beyan

    if missing:
        return {
            "status": BRIDGE_STATUS_NOT_MODELLED,
            "engine_layout": layout,
            "missing": missing,
            "reason": (("the FEA input could not be extracted from the "
                        "motor result; missing: ")
                       + "; ".join(missing) + ". No other value is put in "
                                              "their place (no-fake-data "
                                              "rule)."),
            "notes": notlar,
            "warning": _warning(WARN_INPUTS_MISSING,
                                missing=", ".join(missing)),
        }

    # Kamara silindiri uzantısı — motorun kendi uzunluk alanından.
    contour = pts
    ext_m = None
    ext_makullik = None
    if include_chamber:
        if layout == "solid":
            # V306/KATI-MODEL (M-KATI-10): kasa silindiri + CAD lülesi.
            _kati_pts, ext_m, ext_beyan = _kati_kasa_ve_lule(motor_results)
        else:
            _kati_pts = None
            ext_m, ext_beyan = _chamber_length_m(motor_results, layout)
        if _kati_pts is not None:
            # Silindirin ağdaki boyu Saint-Venant bandına göre (sabitin
            # gerekçesi KATI_KASA_SILINDIRI_SV_KATI'de); kasanın gerçek boyu
            # künyede ayrıca durur.
            _r_kasa = float(_kati_pts[0, 1])
            _d_sv = float(SAINT_VENANT_KAT) * float(
                np.sqrt(_r_kasa * float(thickness)))
            _kasa_boyu = float(ext_m)
            ext_m = min(_kasa_boyu, KATI_KASA_SILINDIRI_SV_KATI * _d_sv)
            ext_beyan = (ext_beyan + f"; case inner length {_kasa_boyu:.4f} m, cylinder "
                                     f"in the mesh {ext_m:.4f} m = min(L_case, "
                                     f"{KATI_KASA_SILINDIRI_SV_KATI:g}·d_SV), d_SV = {float(SAINT_VENANT_KAT):g}·sqrt(R·t) = "
                                     f"{_d_sv:.4f} m; the cylinder outside the band "
                                     "is in the same membrane stress "
                                     "state, so the verdict holds for the "
                                     "whole case cylinder")
            pts = _kati_pts
            kontur_beyan = dict(kontur_beyan) if isinstance(
                kontur_beyan, dict) else {}
            kontur_beyan.update({
                "kaynak": ("sample_nozzle_inner_contour(results['motor_geometry']) "
                           "— the nozzle drawn by the CAD (metre, [z, r])"),
                "nokta_sayisi": int(pts.shape[0]),
                "katı_notu": (
                    "the nozzle_contour published for the solid motor "
                    "starts its convergent inlet at the grain outer "
                    "radius; the nozzle joined to the case cylinder is the "
                    "CAD contour that starts at the case inner radius "
                    "(same sampler, same record)"),
            })
            contour = pts
        # --- P8B2-12: UZANTI UZUNLUĞUNA MAKULLÜK KAPISI ------------------
        # ``chamber_length`` alan ADI üç motorda AYNI, BİRİMİ farklıdır
        # (hibrit m, sıvı mm) ve birim, yapısal blok İMZASINDAN seçilir.
        # İmza yanlış okunursa 1000× sessizce geçiyordu: ölçüldü — sıvı
        # sonucuna hibrit imzası eklendiğinde 300 mm'lik kamara 300 m
        # olarak mesh'e giriyor (uzantı/yarıçap oranı 1022,97), status
        # 'ok' ve uyarı 0 kalıyordu. Kapı, uzantının kamara yarıçapına
        # oranını denetler; ölçülen sağlıklı ürün değerleri hibrit 18,51 ·
        # sıvı 1,02 (katı uzantı yayımlamaz) — eşik bunların en az 3 katı
        # üstünde, 1000× hatanın 17 kat altındadır.
        if ext_m is not None:
            _r_ref = float(np.max(pts[:, 1]))
            _oran = (ext_m / _r_ref) if _r_ref > 0 else float("inf")
            ext_makullik = {
                "uzanti_m": float(ext_m),
                "referans_yaricap_m": _r_ref,
                "uzunluk_yaricap_orani": float(_oran),
                "esik": CHAMBER_EXTENSION_MAX_L_OVER_R,
                "gecti": bool(_oran <= CHAMBER_EXTENSION_MAX_L_OVER_R),
                "_basis": (
                    "chamber cylinder length / largest contour radius; the "
                    "threshold catches the 1000x unit error that a misread "
                    "motor type signature causes (P8B2-12)"),
            }
            if not ext_makullik["gecti"]:
                return {
                    "status": BRIDGE_STATUS_NOT_MODELLED,
                    "engine_layout": layout,
                    "missing": ["chamber_length (implausible length)"],
                    "reason": (
                        f"The chamber cylinder length is not plausible: {ext_m:.3f} "
                        f"m, {_oran:.1f} times the largest contour radius ({_r_ref:.4f} m); "
                        f"threshold {CHAMBER_EXTENSION_MAX_L_OVER_R:.0f}. This ratio typically comes from a "
                        f"misread motor type signature ({layout} was assumed) "
                        "and the m/mm unit choice that follows from it. No "
                        "FEA is run on an assumed geometry (fail-closed); "
                        "field: results['chamber_length']."),
                    "notes": {"kamara_uzantisi_makullik": ext_makullik},
                    "warning": _warning(
                        WARN_CHAMBER_EXTENSION_IMPLAUSIBLE,
                        ratio=round(float(_oran), 2),
                        limit=CHAMBER_EXTENSION_MAX_L_OVER_R,
                        layout=layout),
                }
        # Orijin sözleşmesi: uzatma yalnız kontur gerçekten z=0'dan
        # başlıyorsa yapılır (sözleşme dışı seri gelirse yanlış konuma
        # silindir eklemek yerine uzatma beyanla atlanır).
        if ext_m is not None and abs(float(pts[0, 0])) < 1e-9:
            contour = np.vstack([[-ext_m, pts[0, 1]], pts])
        elif ext_m is not None:
            ext_beyan += (" — NOT APPLIED: the first point of the contour "
                          "is not z=0, the series is outside the origin "
                          "convention")
            ext_m = None
    else:
        ext_beyan = "include_chamber=False — the chamber cylinder was not requested"

    # --- V310/G6: NOZUL CİDARI CAD PLANINDAN -----------------------------
    # Hazne silindiri motorun cidarını, nozul planın çizdiği nozul gövdesini
    # taşır (``nozzle_wall``). Plan okunamazsa eski tek et sürer ve nedeni
    # kayıttadır. İki katmanlı sıvı cidarında gövde dış kabuktur; eti aşağıda
    # kendi kuralından gelir.
    et_profili = None
    birlesim = ()
    # Ablatif sıvıda basıncı astarın DIŞINDAKİ kabuk taşır; motor da çember
    # gerilmesini o çapla hesaplar (``shell_bore_diameter_mm``).
    astar = _ablatif_astar_m(motor_results, layout, pts)
    if astar > 0.0:
        contour = np.column_stack([contour[:, 0], contour[:, 1] + astar])
    nozul_eti, nozul_neden = drawn_nozzle_wall(motor_results, layout, pts)
    if nozul_eti is not None and nozul_eti["source"] != "two_layer_stack":
        et_profili = nozul_eti["thickness_m"]
        contour = nozul_eti["contour"]
        if astar > 0.0:
            contour = np.column_stack([contour[:, 0], contour[:, 1] + astar])
            nozul_eti["liner_m"] = astar
        if ext_m is not None:
            contour, et_profili, nozul_eti["blend_length_m"] = join_chamber(
                contour, et_profili, float(ext_m), float(thickness),
                r_chamber_m=float(pts[0, 1]) + astar)
            if nozul_eti["part"] is not None:
                birlesim = joint_band(contour, nozul_eti["blend_length_m"],
                                      float(pts[0, 1]), float(thickness),
                                      SAINT_VENANT_KAT)
                nozul_eti["joint_band_m"] = list(birlesim)

    # --- OH-DK-04: İSTASYON BAZLI İÇ BASINÇ + KAPALI UÇ KUVVETİ ----------
    # Yük modeli çözücüye giden konturdan (uzantı dâhil) kurulur; γ yoksa
    # ya da geçersizse sabit P_c geri dönüşü, nedeniyle künyede.
    yuk_modeli, yuk_kunyesi = _yuk_modeli_kur(
        motor_results, contour, pts, pressure, ext_m,
        govde=(nozul_eti if nozul_eti is not None and nozul_eti["part"]
               else None), birlesim=birlesim, astar_m=astar)

    # --- V3.0.5 SIVI-CIDAR (kalem 3): İKİ KATMANLI CİDAR → FEA GÖVDESİ DIŞ
    # KABUK. Kabuk iç konturu, kalınlığı ve soğutucu basıncı motorun katman
    # kaydından; bir alan eksikse yığın modeline DÜŞÜLMEZ, adıyla reddedilir.
    iki_katman = None
    if layout == "liquid":
        _cs = ((motor_results.get("structural_analysis") or {})
               .get("chamber_structure") or {})
        if (isinstance(_cs, dict)
                and _cs.get("wall_model") == SIVI_IKI_KATMAN_MODELI):
            iki_katman, _eksik_kabuk = _iki_katman_kabuk_girdileri(
                motor_results, contour)
            if iki_katman is None:
                return {
                    "status": BRIDGE_STATUS_NOT_MODELLED,
                    "engine_layout": layout,
                    "missing": _eksik_kabuk,
                    "reason": (
                        "the FEA body (outer shell) of the two-layer "
                        "regenerative wall could not be built; missing: "
                        + "; ".join(_eksik_kabuk)),
                    "notes": {"iki_katman": SIVI_KABUK_MODEL_BASIS},
                    "warning": _warning(WARN_INPUTS_MISSING,
                                        missing=", ".join(_eksik_kabuk)),
                }
            contour = iki_katman["contour"]
            thickness = iki_katman["thickness_m"]
            et_profili = iki_katman["thickness_profile_m"]
            pressure = iki_katman["coolant_pressure_pa"]
            yuk_modeli, yuk_kunyesi = _iki_katman_kabuk_yuku(
                pressure, contour, gaz_yuku=yuk_modeli,
                bagli=iki_katman["bagli_kanal_m"],
                oteleme_m=iki_katman["offset_m"])
            # V3.0.5 A1: cidar ve yük künyesi çözücünün KULLANDIĞI girdiyi
            # söyler (eskiden yığın kalınlığı ve chamber_pressure yazıyordu;
            # ölçüldü, örnek sıvı: künye 5,5 mm / 50 bar ⟷ çözücü 2,5 mm /
            # 76,29 bar). Yol ve değer kabuk paketinden (tek kaynak).
            _gy = iki_katman["girdi_yollari"]
            t_beyan = (
                f"{_gy['closeout_thickness_mm']['path']} [mm] / 1000; "
                "source='two-layer regenerative wall: the FEA body is the "
                "closeout, the layer that carries the coolant pressure'")
            p_beyan = {
                "kaynak": (f"results['{_gy['coolant_pressure_bar']['path']}']"
                           " [bar] * PA_PER_BAR"),
                "p_bar": _gy["coolant_pressure_bar"]["value"],
                "p_Pa": iki_katman["coolant_pressure_pa"],
                "dagilim": (p_beyan or {}).get("dagilim"),
            }

    # --- ÖH D37 A2-1 / B2-CP: OKUNAN MOTOR YOLLARI ADIYLA (consumed_paths) ---
    # Çıkarıcıların FİİLEN okuduğu alanlar; uç yanıtına AYNEN yazılır (K3s
    # A7b'nin girdisi). Sayı üretmez, sayıyı değiştirmez — hangi motor
    # alanının hangi çözücü girdisi olduğunu makine-okur söyler.
    _yol_kalinlik = (t_beyan.split(" [mm]")[0] if isinstance(t_beyan, str)
                     and " [mm]" in t_beyan else None)
    consumed_paths = [
        {"path": "nozzle_contour.points", "purpose": "inner contour [z, r]",
         "unit": "m", "consumer": "mesh (build_wall_mesh)"},
        {"path": "structural_analysis", "purpose": "engine layout signature "
         "(chamber_analysis / chamber_structure / case_analysis)",
         "unit": None, "consumer": "detect_engine_layout"},
        {"path": _yol_kalinlik, "purpose": "wall thickness",
         "unit": "mm -> m", "consumer": "mesh (thickness)"},
        {"path": (m_beyan or {}).get("ad_alani") if isinstance(m_beyan, dict)
         else None, "purpose": "material key (materials_db record)",
         "unit": None, "consumer": "material E, nu (+ thermal rho, cp, k)"},
        {"path": ((m_beyan or {}).get("akma_kaynagi") or "").split(" [")[0]
         if isinstance(m_beyan, dict) else None, "purpose": "yield strength",
         "unit": "Pa or MPa*1e6 (declared in akma_kaynagi)",
         "consumer": "safety factor"},
        {"path": "chamber_pressure", "purpose": "internal pressure load "
         "(chamber P_c, isentropic p(x) reference, closed-end force)",
         "unit": "bar -> Pa", "consumer": "structural load model "
         "(OH-DK-04)"},
        {"path": YUK_GAMMA_ALANI, "purpose": "isentropic expansion "
         "coefficient for the nozzle wall pressure p(x)", "unit": "-",
         "consumer": "structural load model (OH-DK-04)",
         "applied": bool(yuk_kunyesi.get("distribution")
                         == YUK_DAGILIMI_IZANTROPIK)},
    ]
    if include_chamber and layout == "solid":
        consumed_paths[0] = {
            "path": "motor_geometry", "purpose": "case inner diameter, "
            "case inner length and the CAD nozzle contour "
            "(sample_nozzle_inner_contour)", "unit": "m",
            "consumer": "mesh (build_wall_mesh): case cylinder + nozzle",
            "applied": bool(ext_m is not None)}
        if ext_m is None:
            consumed_paths.insert(0, {
                "path": "nozzle_contour.points",
                "purpose": "inner contour [z, r]", "unit": "m",
                "consumer": "mesh (build_wall_mesh)"})
    elif include_chamber:
        consumed_paths.append({
            "path": "chamber_length", "purpose": "chamber cylinder extension",
            "unit": "m (hybrid) / mm (liquid)", "consumer": "mesh contour "
            "extension", "applied": bool(ext_m is not None)})
    if iki_katman is not None:
        # V3.0.5 A1: iki katmanda basınç yükü chamber_pressure DEĞİL, kabuk
        # kaydının soğutucu basıncıdır; kabuk iç konturunun öteleme girdileri
        # (astar + kanal derinliği) de okunan yollardır.
        _kc = _kabuk_consumed_paths(iki_katman)
        _degis = {"chamber_pressure": _kc["pressure"],
                  _kc["thickness"]["path"]: _kc["thickness"]}
        consumed_paths = [_degis.get(c.get("path"), c)
                          for c in consumed_paths]
        consumed_paths[1:1] = _kc["offset"]
    consumed_paths = [c for c in consumed_paths if c.get("path")]

    basis = {
        "_source": "hrma.fea.bridge.extract_structural_inputs",
        "_basis": ("field-by-field extraction from the motor result; the "
                   "map and the unit conversions are in the module "
                   "docstring of hrma/fea/bridge.py and were verified by "
                   "reading the code"),
        "motor_tipi": layout,
        "motor_tipi_tespiti": ("from the structural block signature "
                               "(chamber_analysis / chamber_structure / "
                               "case_analysis)"),
        "kontur": kontur_beyan,
        "kamara_uzantisi": {"eklendi": ext_m is not None,
                            "uzunluk_m": ext_m, "beyan": ext_beyan,
                            "makullik": ext_makullik},
        "cidar": t_beyan,
        "nozul_cidari": ({k: v for k, v in nozul_eti.items()
                          if not isinstance(v, np.ndarray)}
                         if nozul_eti is not None else
                         {"unresolved": nozul_neden}),
        "malzeme": m_beyan,
        "yuk": p_beyan,
        "yuk_modeli": yuk_kunyesi,
    }
    if iki_katman is not None:
        basis["iki_katman_kabuk"] = {
            "_basis": SIVI_KABUK_MODEL_BASIS,
            "oteleme_m": iki_katman["offset_m"],
            "kabuk_kalinligi_m": iki_katman["thickness_m"],
            "sogutucu_basinci_pa": iki_katman["coolant_pressure_pa"],
            "katmanlar": iki_katman["katmanlar"],
        }

    return {
        "status": BRIDGE_STATUS_OK,
        "engine_layout": layout,
        "contour": contour,                 # (N[+1], 2) [z_m, r_m]
        "nozzle_points": pts,               # motor noktaları BİREBİR
        "chamber_extension_m": ext_m,
        "thickness_m": thickness,           # hazne (iki katmanda kabuk) eti
        # Kontur noktası başına et; None: her yerde ``thickness_m``. Çizilen
        # nozul cidarı radyal, dış kabuk dik ölçülür (``offset_mode``).
        "thickness_profile_m": et_profili,
        "offset_mode": (OFFSET_MODE if et_profili is not None
                        and iki_katman is None else None),
        "nozzle_wall": nozul_eti,
        "material": material,
        "material_key": material.name,
        "inner_pressure_pa": pressure,      # P_c (referans; skaler)
        # OH-DK-04: çözücüye giden yük — istasyon bazlı p(x) + kapalı uç
        # kuvveti (``structural_axisym.InnerPressureLoad``); künyesi aşağıda.
        "pressure_load": yuk_modeli,
        "pressure_profile": yuk_kunyesi.get("distribution"),
        "load_model": yuk_kunyesi,
        "consumed_paths": consumed_paths,   # B2-CP
        # V3.0.5 SIVI-CIDAR: iki katmanlı cidarda FEA gövdesi dış kabuk
        # (None: tek katman, eski yol bit-aynı).
        "two_layer_closeout": iki_katman,
        "_basis": basis,
    }


def _cozum_eti(inputs: dict):
    """Ağa giden et: kontur noktası başına dizi ya da tek sayı."""
    profil = inputs.get("thickness_profile_m")
    return inputs["thickness_m"] if profil is None else profil


def _hukum_kapsami(mesh, inputs: dict, motor_results: dict) -> dict:
    """FEA alanının motorun HANGİ bölgesini kapsadığı (P8B2-14).

    ÖLÇÜLDÜ (taban 7751531, ``once_a3.json``; katı örnek motor): mesh
    z ∈ [0; 168,558] mm, yani TAM OLARAK lüle konturu; tane boyu 450,3 mm
    ve kasa silindiri alana HİÇ girmiyor — yayımlanan
    ``min_safety_factor`` (1,2691) yalnız lüle cidarının hükmü. Kapsam
    beyanı ``_basis['kamara_uzantisi']`` içinde gömülüydü; hüküm sayısının
    YANINDA değildi, dolayısıyla sayıyı okuyan onu görmüyordu.

    Bu blok hüküm alanlarının yanında yayımlanır ve kapsam DIŞI bırakılan
    bölgeleri ADIYLA sayar. Kapsamı GENİŞLETMEZ (kontur motorun kendi
    yayımladığı geometridir); yalnız hükmün neyi kapsadığını ölçer.
    """
    z = np.asarray(mesh.nodes, dtype=float)[:, 0]
    z_min, z_max = float(z.min()), float(z.max())
    ext_m = inputs.get("chamber_extension_m")
    kapsanmayan = []
    if not ext_m:
        kapsanmayan.append(
            "chamber/case cylinder — the contour starts at the "
            "chamber-nozzle junction, the cylindrical body is NOT in the "
            "FEA domain at all")
    tane_mm = _finite_positive(motor_results.get("grain_length"))
    tane_notu = None
    if tane_mm is not None:
        tane_m = tane_mm / 1000.0 if tane_mm > 1.0 else tane_mm
        tane_notu = {
            "grain_length_m": tane_m,
            "fea_alani_uzunlugu_m": z_max - z_min,
            "beyan": (
                f"grain length {1000.0 * tane_m:.1f} mm, axial length of the FEA domain {1000.0 * (z_max - z_min):.1f} "
                "mm — "
                + ("the grain region is outside the domain" if tane_m > (z_max - z_min)
                   else "the domain contains the grain length")),
        }
    kapsanmayan.append(
        "grain/fuel mechanics — the structural solver solves the WALL; the "
        "grain section is a separate mode (hrma.fea.planar_grain)")
    return {
        "z_araligi_m": [z_min, z_max],
        "eksenel_uzunluk_m": z_max - z_min,
        "kamara_uzantisi_eklendi": bool(ext_m),
        "kamara_uzantisi_m": ext_m,
        "kapsanan": (
            ("case cylinder + nozzle wall — axisymmetric wall built on the "
             "case drawn by the CAD (inner diameter and inner length from "
             "motor_geometry) and the nozzle contour; the forward closure "
             "is the equivalent force of the closed end, the aft closure "
             "is the convergent section" if (ext_m and inputs.get(
                 "engine_layout") == "solid") else
             "nozzle + (if present) chamber extension wall — axisymmetric "
             "wall built on the nozzle_contour published by the motor")),
        "kapsanmayan": kapsanmayan,
        "tane": tane_notu,
        "_basis": (
            "the verdict (min_safety_factor / verdict) comes ONLY from the "
            "wall in this axial range; for the region outside the range NO "
            "safety factor was computed and that absence is NOT a 'safe' "
            "verdict (P8B2-14). The scope field stands NEXT TO the verdict "
            "number so that whoever reads the number sees the scope too."),
    }


#: V301/L-KABUK — sıvı motorun iki katmanlı cidar sözleşmesi
#: (``chamber_structure.wall_model``; köprü motoru import etmez).
SIVI_IKI_KATMAN_MODELI = "two_layer_regenerative"


# --- V3.0.5 SIVI-CIDAR (kalem 3, Berke 28 Eki) — İKİ KATMANLI CİDARIN FEA'sı --
# Eskiden köprü çizilen YIĞINI (astar + kanal + dış kabuk) tek homojen cidar
# olarak, dış kabuğun malzemesiyle ve GAZ basıncıyla ağlıyor, sonra hükmü
# ``iki_katmanli_cidar_tek_govde_modeli`` ile geri çekiyordu (örnek sıvı
# motorun FEA paneli hiç hüküm vermiyordu). Gerçek cidarda soğutucu basıncını
# DIŞ KABUK taşır; astar kanalların arasında kaburgalara oturan bir şerittir.
#
# Model (eksenel simetrik ağda temsil edilebilen kısım ÇÖZÜLÜR, edilemeyen
# kısım kaynağıyla beyan edilir):
#   * Dış kabuk = FEA gövdesi: iç yüzeyi gaz konturunun (astar + kanal
#     derinliği) kadar normal ötelemesi (ağ üreticisinin AYNI öteleme kuralı),
#     kalınlığı motorun kabuk kalınlığı, malzemesi ``closeout_material`` ve
#     akması KENDİ sıcaklığındaki değer (``chamber_structure`` bloğu iki
#     katmanda kabuğun kaydını yayımlar). Yük: ceket soğutucu basıncının üst
#     sınırı iç yüzeyde düzgün, YALNIZ RADYAL izdüşüm; kapalı uç kuvveti YOK
#     (eksenel izdüşüm astar dış yüzündeki ters izdüşümle kaburgalar üstünden
#     dengelenir — ``SIVI_KABUK_MODEL_BASIS``, ``_iki_katman_kabuk_yuku``).
#     [V3.0.5 A1, 28 Eki: bu satır eskiden "+ kapalı uç eşdeğer eksenel
#     kuvveti" diyordu; çözüm a58f5afa9'dan beri uç kuvvetsizdi.] Kabuk
#     adyabatik dış yüzeyle soğutucunun sıcaklığında eş sıcaklıktadır
#     (motorun kabuk modeli) → kabukta sıcaklık farkı gerilmesi yoktur.
#   * Astar FEA ağında YOKTUR: kanal şeridi 3B bir levhadır; eksenel simetrik
#     ağ kanalları çözemez. Astarın hükmü motorun katman modelidir (NASA
#     SP-125 Eş. 4-27 + Eş. 4-31, kendi çözülen sıcaklıklarında) ve köprü onu
#     ``katman_hukumleri``nde yanına koyar.
SIVI_KABUK_YUK_DAGILIMI = "coolant_uniform_closeout"
#: Kabuk iç konturunun ön ağındaki en az istasyon sayısı (HRMA sayısal
#: seçimi: öteleme yalnız geometri örneklemesidir; çözüm ağı inceltme
#: sürücüsünde AYRICA kurulur).
SIVI_KABUK_KONTUR_ISTASYON_MIN = 400
SIVI_KABUK_MODEL_BASIS = (
    "two-layer regenerative wall: the FEA body is the CLOSEOUT, the layer "
    "that carries the jacket coolant pressure. Its inner surface is the gas "
    "contour offset along the wall normal by the liner thickness plus the "
    "channel depth (the offset rule the mesher uses for the drawn stack); "
    "its thickness, material and yield at its own temperature are the "
    "engine's closeout record; it is loaded by the upper bound of the jacket "
    "coolant pressure (wall_layers[1].coolant_pressure_bar, the fuel pump "
    "discharge) on its inner surface, RADIAL component only: the axial "
    "projection of the same pressure on the closeout inner face and on the "
    "liner outer face cancel through the ribs across the thin jacket annulus "
    "(the small end-ring load p*pi*(r_closeout^2 - r_liner^2) of the "
    "manifolds is not modelled). The closeout sits at the coolant "
    "temperature with "
    "an adiabatic outer surface (engine closeout model), so it carries no "
    "through-wall thermal stress. The LINER is not meshed: between the lands "
    "it is a plate strip on the ribs, a 3D feature an axisymmetric mesh "
    "cannot represent (the channels are not resolved), so its verdict is the "
    "engine layer model at its own solved temperatures (NASA SP-125 Eq. 4-27 "
    "bending between lands plus Eq. 4-31 thermal stress), carried beside the "
    "FEA verdict in katman_hukumleri. Not modelled: the liner-closeout "
    "thermal-expansion mismatch through the ribs and the rib stresses.")


#: İki katmanlı kabuk girdilerinin motor yolları (ad, yol, kullanım). Sıra
#: eksik listesinin eski sırasıdır. ``consumed_paths`` kayıtları da buradan
#: kurulur (``_kabuk_consumed_paths``); ikinci liste yazılmaz.
_KABUK_GIRDI_YOLLARI = (
    ("liner_thickness_mm",
     "structural_analysis.chamber_structure.wall_layers[liner].thickness_mm",
     "offset"),
    ("channel_depth_mm",
     "structural_analysis.chamber_structure.channel_depth_mm", "offset"),
    ("closeout_thickness_mm",
     "structural_analysis.chamber_structure.wall_layers[closeout]."
     "thickness_mm", "thickness"),
    ("coolant_pressure_bar",
     "structural_analysis.chamber_structure.wall_layers[closeout]."
     "coolant_pressure_bar", "pressure"),
)


def _kabuk_consumed_paths(iki_katman: dict) -> dict:
    """İki katmanlı yolda çözücüye giden kalınlık, basınç ve öteleme
    girdilerinin ``consumed_paths`` kayıtları (V3.0.5 A1).

    Döner: {"thickness": kayıt, "pressure": kayıt, "offset": [kayıt, ...]}.
    Yol ve değer ``_iki_katman_kabuk_girdileri``nin okuduğu ``girdi_yollari``
    paketinden gelir.
    """
    gy = iki_katman["girdi_yollari"]
    kullanim = {ad: k for ad, _yol, k in _KABUK_GIRDI_YOLLARI}
    kayit = {
        "thickness": {
            "purpose": "wall thickness of the FEA body (closeout of the "
                       "two-layer regenerative wall)",
            "unit": "mm -> m", "consumer": "mesh (thickness)"},
        "pressure": {
            "purpose": "internal pressure load: jacket coolant pressure on "
                       "the closeout inner surface (uniform, radial only)",
            "unit": "bar -> Pa",
            "consumer": "structural load model (V3.0.5 two-layer closeout)"},
        "offset": {
            "purpose": "closeout inner contour = gas contour offset along "
                       "the wall normal by liner thickness + channel depth",
            "unit": "mm -> m",
            "consumer": "mesh contour offset (build_wall_mesh)"},
    }
    out = {"thickness": None, "pressure": None, "offset": []}
    for ad, _yol, _k in _KABUK_GIRDI_YOLLARI:
        rol = kullanim[ad]
        k = dict({"path": gy[ad]["path"]}, **kayit[rol])
        if rol == "offset":
            out["offset"].append(k)
        else:
            out[rol] = k
    return out


def _iki_katman_kabuk_girdileri(motor_results: dict, contour):
    """V3.0.5 SIVI-CIDAR — iki katmanlı cidarda FEA gövdesi = dış kabuk.

    Döner: ``(paket, None)`` ya da ``(None, eksikler)``. ``paket``: kabuk
    iç konturu [z, r] (m), kalınlık (m), soğutucu basıncı (Pa), katman
    özeti ve künye. Eksik alan ADIYLA döner; yığın modeline düşülmez.
    """
    sa = motor_results.get("structural_analysis")
    sa = sa if isinstance(sa, dict) else {}
    cs = sa.get("chamber_structure")
    cs = cs if isinstance(cs, dict) else {}
    katmanlar = cs.get("wall_layers")
    katmanlar = katmanlar if isinstance(katmanlar, list) else []
    astar = next((k for k in katmanlar if isinstance(k, dict)
                  and k.get("role") == "liner"), {})
    kabuk = next((k for k in katmanlar if isinstance(k, dict)
                  and k.get("role") == "closeout"), {})
    t_l = _finite_positive(astar.get("thickness_mm"))
    h = _finite_positive(cs.get("channel_depth_mm"))
    t_co = _finite_positive(kabuk.get("thickness_mm"))
    p_co = _finite_positive(kabuk.get("coolant_pressure_bar"))
    # Okunan dört alanın yolu TEK YERDE: eksik listesi ve uç yanıtının
    # ``consumed_paths`` / ``_basis`` künyesi bu sözlükten kurulur
    # (V3.0.5 A1 — künye çözücünün kullandığı girdiyi söylesin).
    yollar = {ad: yol for ad, yol, _v in _KABUK_GIRDI_YOLLARI}
    degerler = {"liner_thickness_mm": t_l, "channel_depth_mm": h,
                "closeout_thickness_mm": t_co, "coolant_pressure_bar": p_co}
    eksik = [yollar[ad] for ad, _yol, _v in _KABUK_GIRDI_YOLLARI
             if degerler[ad] is None]
    if eksik:
        return None, eksik
    oteleme_m = (t_l + h) / 1000.0
    kontur = np.asarray(contour, dtype=float)
    on_ag = build_wall_mesh(
        kontur, oteleme_m,
        n_axial=int(max(SIVI_KABUK_KONTUR_ISTASYON_MIN,
                        4 * kontur.shape[0])),
        n_radial=1)
    grid = np.asarray(on_ag.node_index_grid, dtype=int)
    kabuk_kontur = np.asarray(on_ag.nodes, dtype=float)[grid[:, -1]]
    r_gaz_mm = np.asarray(on_ag.nodes, dtype=float)[grid[:, 0], 1] * 1000.0
    paket = {
        "contour": kabuk_kontur,
        "thickness_m": t_co / 1000.0,
        # V310/G6: yerel et motorun, CAD'in ve kütlenin okuduğu kuraldan.
        "thickness_profile_m": np.array([
            closeout_thickness_mm(kabuk, r + t_l + h) / 1000.0
            for r in r_gaz_mm]),
        "coolant_pressure_pa": p_co * PA_PER_BAR,
        # SAYI/H1: kaburgalarla bağlı kabukta kanal derinliği [m]; bağsız
        # (ve eski kayıtta) None: bütün soğutucu basıncı kabukta.
        "bagli_kanal_m": (h / 1000.0 if kabuk.get("load_model")
                          == "bonded_lands" else None),
        "offset_m": oteleme_m,
        # Okunan yollar + değerleri (künyenin tek kaynağı).
        "girdi_yollari": {ad: {"path": yollar[ad], "value": degerler[ad]}
                          for ad in yollar},
        "katmanlar": {
            "liner": {k: astar.get(k) for k in (
                "material", "material_key", "thickness_mm",
                "mean_temperature_K", "max_temperature_K", "safety_factor",
                "safety_factor_target", "verdict", "temperature_source")},
            "closeout": {k: kabuk.get(k) for k in (
                "material", "material_key", "thickness_mm",
                "mean_temperature_K", "yield_at_temperature_MPa",
                "safety_factor", "safety_factor_target", "verdict",
                "coolant_pressure_bar")},
        },
        "_basis": SIVI_KABUK_MODEL_BASIS,
    }
    return paket, None


def _iki_katman_kabuk_yuku(p_co_pa: float, kabuk_kontur, gaz_yuku=None,
                          bagli=None, oteleme_m=0.0) -> tuple:
    """Kabuk iç yüzeyinde düzgün soğutucu basıncı, YALNIZ RADYAL; uç kuvveti
    yok (``end_force_n = 0``).

    Künye ``radial_only`` taşır: ``_ag_yuzeyi_analitik_net`` bu kolda
    eksenel bileşkeyi −F_uç = 0 döndürür ve kuvvet dengesi kapısı ölçeği
    ``axial_scale_n`` = p·π·r_0² ile AYNEN koşar (mesnet eksenel tepkisi
    sıfır olmalı). [V3.0.5 A1: eski docstring "+ kapalı uç kuvveti" ve
    "sabit basınç kolu (−F_uç + p·(A_0 − A_çıkış))" diyordu; ikisi de
    çözümle çelişiyordu.]

    SAYI/H1: kabuk kaburgalarla astara bağlıysa (``bagli`` = kanal derinliği)
    iki kat birlikte N = p_gaz·r_gaz + p_soğutucu·h taşır; kabuk motorun
    kuralındaki gibi bu kuvvetin tamamını tek başına taşır. Eşdeğer iç yüzey
    basıncı p = N / r_kabuk, gaz basıncı motorun kendi yük dağılımından.
    """
    kontur = np.asarray(kabuk_kontur, dtype=float)
    basinc_fn = None
    if bagli is not None and gaz_yuku is not None:
        def basinc_fn(z, r):
            r = np.asarray(r, dtype=float)
            r_g = np.maximum(r - oteleme_m, 0.0)
            p_g = (np.full_like(r, float(gaz_yuku.p_ref_pa))
                   if gaz_yuku.pressure_fn is None
                   else np.asarray(gaz_yuku.pressure_fn(z, r_g), dtype=float))
            return (p_g * r_g + p_co_pa * bagli) / r
    r0 = float(kontur[0, 1])
    kunye = {
        "distribution": SIVI_KABUK_YUK_DAGILIMI,
        "p_c_pa": float(p_co_pa),
        "radial_only": True,
        "end_force": {"force_n": 0.0, "r0_m": r0,
                      "formula": "none (radial-only coolant pressure)"},
        # Kuvvet dengesi kapısının ölçeği: uç kuvveti yok, ölçek kabuk
        # iç kesitinin p·π·r0² büyüklüğü (yalnız normalleştirme).
        "axial_scale_n": float(p_co_pa) * np.pi * r0 * r0,
        "analytic_axial": {
            "end_force_n": 0.0,
            "net_n": 0.0,
            "_basis": ("radial load only: the axial resultant is zero by "
                       "definition; the axial support reaction must be zero"),
        },
        "scope": (
            "PRESSURE LOAD ONLY (outer shell): the upper bound of the "
            "jacket coolant pressure (pump discharge) on the inner "
            "surface, RADIAL projection ONLY. The axial projection is "
            "balanced through the ribs by the opposite axial projection of "
            "the same pressure on the outer face of the liner (thin jacket "
            "annulus); the small axial load p·π(r_shell² − r_liner²) of "
            "the annulus end faces is not modelled. The shell is "
            "isothermal at the coolant temperature (the shell model of the "
            "motor) and carries no thermal stress; the yield strength is "
            "the motor value at the shell temperature. The liner is not in "
            "this mesh (its layer verdict comes from the motor)."),
        "_basis": SIVI_KABUK_MODEL_BASIS,
    }
    if basinc_fn is not None:
        kunye["bonded_lands"] = (
            "the lands bond the shell to the liner: the shell carries "
            "N = p_gas*r_gas + p_coolant*channel_depth, applied as the "
            "equivalent pressure N / r_shell on its inner face (the same "
            "load the engine sizes it for, hrma.analysis.closeout_wall)")
    yuk = InnerPressureLoad(p_ref_pa=float(p_co_pa), pressure_fn=basinc_fn,
                            z_kesimleri=(gaz_yuku.z_kesimleri
                                         if basinc_fn is not None else ()),
                            end_force_n=0.0, kunye=kunye,
                            yalniz_radyal=True)
    return yuk, kunye


def _ortak_bolge_sf(mesh, sonuc, akma_pa):
    """İki kısıt kipinin Saint-Venant bantlarının İKİSİNİN de DIŞINDA kalan
    ortak bölgede ASME lineerleştirmeli hüküm katsayısı (V3.0.5 SIVI-CIDAR).

    Yalnız radyal yüklü dış kabukta kullanılır: eksenel bileşke sıfır, zar
    durumu kısıt yerinden bağımsızdır (N_φ = 0); iki kip arasındaki fark
    yalnız kısıtlanan ucun kenar etkisi ve maskenin farklı uçları
    dışlamasıdır. Kısıt seçiminin sayıyı değiştirip değiştirmediği bu yüzden
    iki kipin AYNI bölgesinde ölçülür.
    """
    from hrma.fea.structural_axisym import (
        ASME_MEMBRAN_KATI, saint_venant_hukum_maskesi, scl_lineerlestirme)
    m1, _ = saint_venant_hukum_maskesi(mesh, "z_min")
    m2, _ = saint_venant_hukum_maskesi(mesh, "z_max")
    ortak = np.asarray(m1, dtype=bool) & np.asarray(m2, dtype=bool)
    if not ortak.any() or not akma_pa:
        return None
    _pm, _plpb, beyan = scl_lineerlestirme(mesh, sonuc.stress_nodal, ortak)
    if not beyan.get("gecerli"):
        return None
    payda = max(ASME_MEMBRAN_KATI * beyan["P_m_maks_pa"],
                beyan["P_L_Pb_maks_pa"])
    return float(akma_pa / payda) if payda > 0.0 else None


def _iki_katman_hukumleri(inputs: dict, fea_min_sf, verildi: bool):
    """Katman katman hüküm: astar = motor katman modeli, kabuk = bu FEA.

    Yığının en küçük emniyet katsayısı iki kaynağın küçüğüdür; hangi
    katmanın yönettiği adıyla yazılır. Tek katmanda None.
    """
    ik = inputs.get("two_layer_closeout")
    if not isinstance(ik, dict):
        return None
    lin = (ik.get("katmanlar") or {}).get("liner") or {}
    co = (ik.get("katmanlar") or {}).get("closeout") or {}
    katmanlar = [
        {"role": "liner",
         "source": ("engine layer model: NASA SP-125 Eq. 4-27 bending "
                    "between lands + Eq. 4-31 thermal stress, at the "
                    "liner's own solved temperatures (not meshed: 3D "
                    "channel strip)"),
         "material": lin.get("material"),
         "mean_temperature_K": lin.get("mean_temperature_K"),
         "max_temperature_K": lin.get("max_temperature_K"),
         "safety_factor": lin.get("safety_factor"),
         "safety_factor_target": lin.get("safety_factor_target"),
         "verdict": lin.get("verdict")},
        {"role": "closeout",
         "source": ("this axisymmetric FEA (closeout body, coolant "
                    "pressure, yield at the closeout temperature)"),
         "material": co.get("material"),
         "mean_temperature_K": co.get("mean_temperature_K"),
         "safety_factor": fea_min_sf,
         "fea_verdict_given": bool(verildi),
         "engine_safety_factor": co.get("safety_factor"),
         "engine_verdict": co.get("verdict"),
         "fea_to_engine_ratio": (
             None if (fea_min_sf is None or not co.get("safety_factor"))
             else float(fea_min_sf) / float(co["safety_factor"]))},
    ]
    # Yığının en küçük SF'si yalnız iki katmanın da TASARIM hükmü varken:
    # astar motor hükmü pass/below_target/fail (geri çekilmiş ya da
    # değerlendirilmemiş katmanın SF'si bir tasarım çıktısı değildir), kabuk
    # bu FEA'nın verilen hükmü.
    def _sf(k):
        v = k.get("safety_factor")
        return (v if isinstance(v, (int, float)) and not isinstance(v, bool)
                else None)
    adaylar = []
    if _sf(katmanlar[0]) is not None and katmanlar[0].get("verdict") in (
            "pass", "below_target", "fail"):
        adaylar.append((_sf(katmanlar[0]), "liner"))
    if _sf(katmanlar[1]) is not None and verildi:
        adaylar.append((_sf(katmanlar[1]), "closeout"))
    yon = min(adaylar) if len(adaylar) == 2 else None
    return {
        "layers": katmanlar,
        "stack_min_safety_factor": None if yon is None else yon[0],
        "stack_governing_layer": None if yon is None else yon[1],
        "_basis": SIVI_KABUK_MODEL_BASIS,
    }


def _sivi_motor_cidar_kapisi(motor_results: dict, layout) -> dict:
    """Motorun kendi cidar hükmü ⟷ köprü hükmü (V301/L-KABUK, L-B DEVİR 3).

    İki gerekçe köprü hükmünü geri çeker (sayılar silinmez):

    * ``motor_cidar_hukmu_geri_cekildi`` — motor ``chamber_structure.
      verdict_withheld`` yayımladı (cidar, çözülen sıcaklığında yapı
      modelinin geçerlilik sınırı dışında). ÖLÇÜLDÜ (L-B RAPOR DEVİR 3):
      köprü bu bayrağa bakmadan erime üstü sıcaklıkta okunan akmayla
      hüküm veriyordu (örnek sıvı FEA min SF 2,63 → 1,458).
    * ``iki_katmanli_cidar_tek_govde_modeli`` — iki katmanlı rejeneratif
      cidar: eksenel simetrik ağ çizilen yığını TEK homojen cidar ve gaz
      basıncıyla yükler; gerçek cidar soğutucu basıncını kanallarında
      taşır (dış kabuk çemberi + kaburgalar arası astar). Her katman
      KENDİ sıcaklığında okunur (``katman_akmalari``) ve motorun katman
      hükmü (``chamber_structure.wall_layers``) geçerlidir.
    """
    if layout != "liquid":
        return {"uygulandi": False, "gerekceler": [], "katman_akmalari": None,
                "beyan": None}
    sa = motor_results.get("structural_analysis")
    sa = sa if isinstance(sa, dict) else {}
    cs = sa.get("chamber_structure")
    cs = cs if isinstance(cs, dict) else {}
    gerekceler, beyan = [], []
    gecerlilik_olcumleri = None
    if cs.get("verdict_withheld") is True:
        gerekceler.append("motor_cidar_hukmu_geri_cekildi")
        # V3.0.5 SIVI-CIDAR: hangi katman, hangi sıcaklıkta, hangi sınır —
        # sayılarıyla (motorun geçerlilik ölçümünden; köprü sayı üretmez).
        _olc = cs.get("model_validity_evaluations")
        _olc = _olc if isinstance(_olc, dict) else {}
        gecerlilik_olcumleri = {
            ad: {k: (o or {}).get(k) for k in (
                "wall_temperature_K", "melting_point_K",
                "derating_curve_last_point_K", "at_or_above_melting_point",
                "above_derating_curve_data")}
            for ad, o in _olc.items() if isinstance(o, dict)}
        _sayili = "; ".join(
            f"{ad}: {o.get('wall_temperature_K')} K (melting point "
            f"{o.get('melting_point_K')} K, last strength-derating point "
            f"{o.get('derating_curve_last_point_K')} K)"
            for ad, o in gecerlilik_olcumleri.items()
            if o.get('at_or_above_melting_point')
            or o.get('above_derating_curve_data'))
        beyan.append(
            "the engine withheld its own chamber wall verdict "
            "(chamber_structure.verdict_withheld, reasons "
            + str(cs.get("verdict_withheld_reasons") or []) + "): the wall "
            "is outside the structural model validity limit at its solved "
            "temperature"
            + (f" ({_sayili})" if _sayili else "")
            + ", so the yield strength read there is no valid design input "
            "for this FEA either.")
    katman_akmalari = None
    katmanlar = cs.get("wall_layers")
    if (cs.get("wall_model") == SIVI_IKI_KATMAN_MODELI
            and isinstance(katmanlar, list) and katmanlar):
        # V3.0.5 SIVI-CIDAR (kalem 3): FEA gövdesi artık DIŞ KABUKTUR
        # (``_iki_katman_kabuk_girdileri``); "tek homojen gövde" gerekçesi
        # (iki_katmanli_cidar_tek_govde_modeli) kalktı. Katman akmaları ve
        # astarın motor hükmü bilgi olarak yanında durur.
        katman_akmalari = []
        for kat in katmanlar:
            kat = kat if isinstance(kat, dict) else {}
            katman_akmalari.append({
                "role": kat.get("role"),
                "material": kat.get("material"),
                "temperature_K": kat.get("mean_temperature_K"),
                "yield_at_temperature_MPa":
                    kat.get("yield_at_temperature_MPa"),
                "engine_safety_factor": kat.get("safety_factor"),
                "engine_verdict": kat.get("verdict"),
            })
        beyan.append(SIVI_KABUK_MODEL_BASIS)
    return {"uygulandi": bool(gerekceler), "gerekceler": gerekceler,
            "katman_akmalari": katman_akmalari,
            "gecerlilik_olcumleri": gecerlilik_olcumleri,
            "beyan": " ".join(beyan) or None}


def run_structural_from_motor(motor_results: dict,
                              tol: float = DEFAULT_REFINE_TOL,
                              axial_fix: str = "z_min",
                              n_axial0: int = DEFAULT_N_AXIAL0,
                              n_radial0: int = DEFAULT_ELEMS_THROUGH_WALL,
                              max_rounds: int = DEFAULT_MAX_REFINE_ROUNDS,
                              offset_mode: str = "normal",
                              include_chamber: bool = True) -> dict:
    """Motor sonucundan uçtan uca yapısal FEA koşusu (D1 + yakınsama).

    Girdi çıkarımı ``extract_structural_inputs`` ile yapılır; eksikte o
    fonksiyonun redli sonucu AYNEN döner (çözüm denenmez). Başarıda D1
    ``solve_with_refinement`` sürülür ve paket şunları taşır:

      von Mises alanı (düğüm + Gauss maks), SF alanı (akma yayımlanmışsa;
      yoksa None — sahte SF üretilmez), yer değiştirme, mesh bilgisi,
      yakınsama beyanı (converged/final_rel_change/history + dürüst metin)
      ve girdilerin alan-alan ``_basis`` zinciri.

    Sayısal parametre varsayılanları D1'in merkezî sabitleridir
    (parametre tutarlılığı kuralı — burada sayı tekrarlanmaz).
    """
    inputs = extract_structural_inputs(motor_results,
                                       include_chamber=include_chamber)
    if inputs["status"] != BRIDGE_STATUS_OK:
        return inputs

    # --- OH-D27-05: SÜRÜCÜ YAYIMLANAN KİPİ DE İZLER ----------------------
    # Köprü iki ``axial_fix`` kipinin KÖTÜMSERİNİ yayımlar (P8B2-09), yani
    # yayımlanan kip birincilden BAŞKA olabilir. İnceltme sürücüsü ise
    # yalnız birincil kipi izliyordu: "birincil yakınsadı" diye duruyor,
    # yayımlanan kipin yakınsaması ancak DURDUKTAN SONRA ölçülüyordu ve
    # yakınsamamışsa hüküm fail-closed geri çekiliyordu.
    #
    # ÖLÇÜLDÜ (``docs/scofield/raw/OH/D28/fea-cfd/a1/once_d2705.json``):
    # 1 kN / 10 bar / eps=4 sıvı vakasında birincil kip (z_min) 64x4
    # mesh'te yakınsıyor, yayımlanan kip (z_max) AYNI mesh'te %10,07
    # oynuyor → hüküm kaybediliyordu. Oysa yayımlanan kipin merdiveni
    # monoton ve O(h): %10,07 → %6,11 → %2,14 → %0,60 (na=512, tol %1).
    # Yani hüküm gerçekten kazanılabilirdi; kaybettiren şey fizik değil,
    # sürücünün YANLIŞ SAYIYI izlemesiydi.
    #
    # Karşıt kip inceltmeden ÖNCE belirlenir (``axial_fix``ten deterministik)
    # ve sürücüye ``ek_kip`` olarak verilir: yakınsama ölçütü artık İKİ kipin
    # KONJONKSİYONUDUR. Ölçüt eskisinden SIKI ya da eşittir; fail-closed
    # davranış (aşağıdaki ``yayim_yakinsadi`` kapısı) OLDUĞU GİBİ DURUR ve
    # bağımsız bir ikinci kapı olarak yayımlanan kipi kendi mesh çiftinde
    # yeniden ölçer.
    karsit_kip = AXIAL_FIX_KARSITI.get(axial_fix)
    _surucu_ek_kip = (karsit_kip
                      if (karsit_kip in AXIAL_FIX_MODES
                          and karsit_kip != axial_fix)
                      else None)

    ref = solve_with_refinement(
        inputs["contour"], _cozum_eti(inputs), inputs["material"],
        inner_pressure=inputs["pressure_load"],
        tol=tol, axial_fix=axial_fix,
        n_axial0=n_axial0, n_radial0=n_radial0, max_rounds=max_rounds,
        offset_mode=inputs["offset_mode"] or offset_mode,
        ek_kip=_surucu_ek_kip,
    )
    res = ref.result

    # --- P8B2-09: KISIT YERİ DUYARLILIĞI, KÖTÜMSER SEÇİM -----------------
    # ``axial_fix`` fiziksel bir sınır koşulu değil, rijit-cisim tekilliğini
    # kaldıran SERBEST bir modelleme seçimidir; kısıtlanan uçta yapay
    # gerilme doğurur. Eskiden köprü ``z_min``i sabit varsayılan yapıyor,
    # duyarlılığı beyan etmiyor ve hiçbir uç bu seçimi dışarı açmıyordu —
    # kullanıcı 1,194 görüyordu, aynı geometri ve aynı yükle 3,407 de meşru
    # bir cevaptı. Artık AYNI SON MESH üstünde karşıt kısıt da çözülür ve
    # KÖTÜMSER (min SF'si küçük) olan yayımlanır: alanlar, skaler ve hüküm
    # hep aynı çözümden gelir (P8B1-01'in iç tutarlılığı korunur).
    # OH-D27-05 beyanı: sürücünün hangi ek kipi izlediği (ya da izlemediği)
    # makine-okur alanda durur; "yakınsadı" hükmünün hangi kip(ler)e ait
    # olduğu okuyucudan gizlenmez.
    _ek_kip_turleri = [k for k in ref.history
                       if k.get("ek_kip_rel_change") is not None]
    kisit_duyarliligi = {
        "birincil_kip": axial_fix,
        "birincil_min_safety_factor": res.min_safety_factor,
        "karsit_kip": karsit_kip,
        "_basis": (
            "axial_fix is not a physical support but a free modelling "
            "choice that removes the rigid-body singularity, and it "
            "creates artificial stress at the constrained end (P8B2-09). "
            "The convergence study runs with the primary mode; the "
            "opposite mode is solved once more on the SAME FINAL MESH and "
            "the MORE PESSIMISTIC one is published — the optimistic side "
            "of a modelling choice is not printed as a verdict."),
    }
    kip_kullanilan = axial_fix
    if karsit_kip in AXIAL_FIX_MODES and karsit_kip != axial_fix:
        try:
            res_karsit = solve_pressure(
                ref.mesh, inputs["material"], inputs["pressure_load"],
                axial_fix=karsit_kip)
        except (RuntimeError, ValueError) as exc:
            res_karsit = None
            kisit_duyarliligi["karsit_kosum"] = (
                f"could not be solved ({type(exc).__name__}); the sensitivity COULD NOT BE "
                "MEASURED — the number below is the result of the primary "
                "mode only")
        if res_karsit is not None:
            kisit_duyarliligi["karsit_min_safety_factor"] = \
                res_karsit.min_safety_factor
            a, b = res.min_safety_factor, res_karsit.min_safety_factor
            if a and b:
                kisit_duyarliligi["oran"] = max(a, b) / min(a, b)
            # V3.0.5 SIVI-CIDAR: yalnız radyal yüklü dış kabukta kıyas iki
            # kipin ORTAK hüküm bölgesinde (``_ortak_bolge_sf``); öteki
            # yollar bit-aynı (``oran`` kapısı).
            _yuk = inputs.get("pressure_load")
            if (inputs.get("two_layer_closeout") is not None
                    and getattr(_yuk, "yalniz_radyal", False)):
                _akma = getattr(inputs.get("material"), "yield_strength",
                                None)
                _o1 = _ortak_bolge_sf(ref.mesh, res, _akma)
                _o2 = _ortak_bolge_sf(ref.mesh, res_karsit, _akma)
                kisit_duyarliligi["ortak_bolge"] = {
                    "birincil_min_safety_factor": _o1,
                    "karsit_min_safety_factor": _o2,
                    "oran": (max(_o1, _o2) / min(_o1, _o2)
                             if (_o1 and _o2) else None),
                    "_basis": (
                        "outer shell with radial load only (two-layer "
                        "regenerative wall): the axial resultant is zero, "
                        "the membrane state does not depend on the support "
                        "location (N_phi = 0). The two modes are compared "
                        "in the common region outside the Saint-Venant "
                        "bands of BOTH ends; the gate reads this ratio. "
                        "The published number is still the MORE "
                        "PESSIMISTIC of the two modes (full verdict "
                        "region)."),
                }
            if (b is not None and a is not None and b < a):
                res = res_karsit
                kip_kullanilan = karsit_kip
            kisit_duyarliligi["yayimlanan_kip"] = kip_kullanilan
            kisit_duyarliligi["surucu_ek_kip"] = _surucu_ek_kip
            kisit_duyarliligi["surucu_ek_kip_beyani"] = (
                f"OH-D27-05: the refinement driver followed the mode '{_surucu_ek_kip}' "
                f"ALONGSIDE '{axial_fix}'; the convergence criterion is the "
                "CONJUNCTION of the two modes, so whichever mode is "
                "published has its own mesh convergence. The criterion is "
                "STRICTER than or equal to the old single-mode one."
                if _surucu_ek_kip else
                ("OH-D27-05: no opposite mode is defined; the driver "
                 "followed one mode."))
            kisit_duyarliligi["secim_beyani"] = (
                "the published fields and the verdict come from the result "
                f"solved with the constraint '{kip_kullanilan}' (the MORE PESSIMISTIC of "
                "the two modes). The convergence history was run with the "
                f"mode '{axial_fix}' and the mesh is the same.")
    else:
        kisit_duyarliligi["karsit_kosum"] = (
            "no opposite mode is defined — the sensitivity was not measured")
        kisit_duyarliligi["yayimlanan_kip"] = kip_kullanilan

    # --- P8B2-09: KISIT YERİ DUYARLILIĞI ARTIK BİR KAPIDIR ---------------
    # D19'a kadar bu duyarlılık yalnız ÖLÇÜLÜP beyan ediliyordu: kötümser
    # kip yayımlanıyor, oran meta'ya yazılıyor ve hüküm YİNE DE veriliyordu.
    # Beyan çözüm değildir (Berke doktrini 1): oran büyükse yayımlanan sayı
    # geometrinin değil, KISIT SEÇİMİNİN sonucudur.
    #
    # Eşik uydurulmaz, SAINT_VENANT_KAT'tan TÜRETİLİR
    # (``structural_axisym.kisit_yeri_duyarlilik_esigi``): hüküm alanı
    # Saint-Venant bandının dışındadır ve orada iki kip arasındaki fark en
    # çok iki ucun kenar-etkisi kalıntısı kadar olabilir. Ölçülen fark bu
    # bandı aşıyorsa fark kenar sönümüyle AÇIKLANAMAZ.
    #
    # ÖLÇÜLDÜ (ÖH D26 once_a1.json): hibrit 1,0677× (%6,77 < %8,04 → hüküm
    # DURUR, ürün davranışı değişmez), katı 1,7748× (%77,5 → hüküm geri
    # çekilir). Katıda fark mesh'ten değil: n_radial 4→8'de kip oranı
    # 1,7260 → 1,7265 (hüküm büyüklüğünde bağıl %0,05), yani inceltme
    # farkı KAPATMIYOR — "doğru sınır koşulu kurulup fark kapatılsın"
    # yolu ölçümle elenmiştir, geriye ADLI geri çekilme kalır.
    kisit_duyarliligi_asildi = False
    kisit_duyarliligi_olculemedi = False
    _mat = inputs.get("material")
    _nu = getattr(_mat, "nu", None)
    if karsit_kip in AXIAL_FIX_MODES and karsit_kip != axial_fix:
        if _nu is None:
            kisit_duyarliligi_olculemedi = True
            kisit_duyarliligi["kapi"] = {
                "uygulanir": True, "olculdu": False,
                "beyan": ("the Poisson ratio could not be read — the "
                          "edge-decay threshold could not be derived, the "
                          "sensitivity COULD NOT BE JUDGED")}
        else:
            _esik = kisit_yeri_duyarlilik_esigi(float(_nu))
            _oran = kisit_duyarliligi.get("oran")
            if isinstance(kisit_duyarliligi.get("ortak_bolge"), dict):
                # V3.0.5 SIVI-CIDAR: yalnız radyal kabukta ortak bölge oranı.
                _oran = kisit_duyarliligi["ortak_bolge"].get("oran")
            _fark = None if _oran is None else float(_oran) - 1.0
            if _fark is None:
                kisit_duyarliligi_olculemedi = True
            else:
                kisit_duyarliligi_asildi = bool(_fark > _esik)
            kisit_duyarliligi["kapi"] = {
                "uygulanir": True,
                "olculdu": _fark is not None,
                "bagil_fark": _fark,
                "esik": float(_esik),
                "nu": float(_nu),
                "asildi": (None if _fark is None
                           else bool(_fark > _esik)),
                # OH-FT-08: eşiğin KAT'a bağlı olduğu makine-okur alanda
                # durur — kat'ın tek etki kanalı Saint-Venant MASKESİ
                # sanılmasın (künye: structural_axisym.SAINT_VENANT_KAT).
                "saint_venant_kat": float(SAINT_VENANT_KAT),
                "pay": (None if _fark is None
                        else float(_esik) - float(_fark)),
                "kat_etki_kanallari": (
                    "OH-FT-08: SAINT_VENANT_KAT acts through TWO channels "
                    "in this product — (1) saint_venant_hukum_maskesi sets "
                    "the limit of the verdict domain (d_SV = "
                    "factor·sqrt(R·t)), (2) the threshold of THIS GATE "
                    "depends EXPONENTIALLY on the factor "
                    "(e^(-factor·[3(1-nu²)]^(1/4))). The factor may not be "
                    "moved without evidence: the measured ladder and the "
                    "step at which the verdict flips are in the record of "
                    "structural_axisym.SAINT_VENANT_KAT."),
                "_basis": (
                    "the relative difference between the two axial_fix "
                    "modes in the verdict domain (OUTSIDE the Saint-Venant "
                    "band) can only be as large as the residue of the edge "
                    "effect: threshold = KISIT_DUYARLILIK_KENAR_KATI · "
                    "e^(-SAINT_VENANT_KAT·[3(1-nu²)]^(1/4)) — Timoshenko & "
                    "Woinowsky-Krieger, Theory of Plates and Shells 2nd "
                    "ed. §15; Flügge, Stresses in Shells §5. The threshold "
                    "derives from the SAME SOURCE as SAINT_VENANT_KAT. If "
                    "it is exceeded, the published number is a result of "
                    "the CHOICE OF CONSTRAINT and not of the geometry, and "
                    "the verdict is withheld fail-closed "
                    "(kisit_yeri_duyarliligi_yuksek)."),
            }
    else:
        kisit_duyarliligi["kapi"] = {
            "uygulanir": False,
            "beyan": ("no opposite mode is defined (both_ends): the "
                      "two-mode sensitivity is UNDEFINED in this mode, the "
                      "gate is not applied"),
        }

    # --- P8B1-09: YAYIMLANAN KİP KENDİ YAKINSAMASINI KANITLAMALI ---------
    # P8B2-09 onarımı (a1) iyimser yakanın hüküm olarak basılmasını
    # kaldırdı, ama bir kalıntı bıraktı: inceltme çalışması YALNIZ birincil
    # kiple koşuluyor; karşıt kip kötümser çıkıp yayımlandığında hükmün
    # "converged" alanı BAŞKA bir kipin yakınsama geçmişinden devralınıyordu
    # (ölçüldü, sıvı 25 kN/70 bar: yayımlanan kip z_max, yakınsama geçmişi
    # z_min, hukum.converged = True — yayımlanan kip için mesh yakınsaması
    # hiç ölçülmemişti). Artık yayımlanan kip, inceltme geçmişinin BİR
    # ÖNCEKİ mesh'inde bir kez daha çözülür ve kendi bağıl değişimi
    # ölçülür; tolerans altına inmiyorsa hüküm fail-closed geri çekilir.
    yayim_yakinsadi = True
    if kip_kullanilan != axial_fix:
        onceki = None
        for kayit_h in reversed(ref.history[:-1] if ref.history else []):
            if (kayit_h.get("n_axial") and kayit_h.get("n_radial")):
                onceki = kayit_h
                break
        if onceki is None:
            yayim_yakinsadi = False
            kisit_duyarliligi["yayimlanan_kip_yakinsamasi"] = {
                "olculdu": False,
                "beyan": ("the published mode differs from the primary one "
                          "and the refinement history has no previous mesh "
                          "to compare with — the mesh convergence of this "
                          "mode COULD NOT BE MEASURED")}
        else:
            try:
                kaba_mesh = build_wall_mesh(
                    inputs["contour"], _cozum_eti(inputs),
                    n_axial=int(onceki["n_axial"]),
                    n_radial=int(onceki["n_radial"]),
                    offset_mode=inputs["offset_mode"] or offset_mode)
                res_kaba = solve_pressure(
                    kaba_mesh, inputs["material"],
                    inputs["pressure_load"], axial_fix=kip_kullanilan)
                # OH-D15-02: KAPI, HÜKMÜN KULLANDIĞI BÜYÜKLÜĞÜ ÖLÇER.
                # Kapı eskiden ``max_von_mises_nodal`` (HAM tepe) üzerinden
                # ölçüyordu; hüküm sayısı (``min_safety_factor``) ise
                # OH-D16-01'den beri Saint-Venant bandının DIŞINDAKİ tepeden
                # (``max_von_mises_hukum``) geliyor. İki büyüklük aynı
                # değildir ve fark ÖLÇÜLDÜ (D24, hibrit varsayılanı, kanıt
                # ``docs/scofield/raw/OH/D24/fea-cfd/a1/once_ohd1502.json``
                # → ``kapi_iki_buyukluk``): kaba 16x8 ⟷ ince 32x8 arasında
                # HAM tepe %0,596 değişip kapıdan GEÇİYOR, oysa hükmün
                # taşıdığı süzülmüş tepe %20,41 değişiyor (10,73 → 12,92
                # MPa; kaba mesh'te tepe SV bandının İÇİNDE, ince mesh'te
                # dışında). Yani kapı, yayımlanmayan bir sayının
                # yakınsamasını yayımlanan sayının yakınsaması sayıyordu.
                # ``solve_with_refinement`` hedefi (``_hedef``) zaten
                # süzülmüş büyüklüktür; kapı da o büyüklüğü ölçmeye
                # BAŞLADI — ama ham tepenin yerine DEĞİL, YANINA.
                #
                # FAIL-CLOSED GEREKÇESİ (ölçüldü, iki yön de): süzülmüş
                # büyüklüğe GEÇMEK kapıyı her koşumda sıkılaştırmıyor.
                # ``test_z5guard_urun_tur.py`` ``kopru_saglikli``
                # fikstüründe (hibrit, n_axial0=8/n_radial0=3) ham tepe
                # %8,639 ile kapıdan DÜŞERKEN süzülmüş tepe %0,137 ile
                # geçiyor; yani salt geçiş, D15 fix-3'ün kilitlediği
                # fail-closed davranışı GEVŞETİRDİ. Bu yüzden kapı İKİ
                # büyüklüğün de yakınsamasını ister (mantıksal VE): ürün
                # zaten İKİSİNİ de yayımlıyor — panel "PEAK von MISES"i
                # ham tepeden, "MIN SAFETY FACTOR"ü süzülmüş tepeden
                # basıyor — ve yayımlanan her sayı kendi yakınsamasını
                # kanıtlamak zorundadır. Konjonksiyon her koşumda eski
                # ölçütten SIKI ya da eşittir; hiçbir yeni geçiş yolu
                # açmaz (P8B1-09 kazanımı korunur).
                _olcumler = {}
                _ham_ince = res.max_von_mises_nodal
                _ham_kaba = res_kaba.max_von_mises_nodal
                _olcumler["max_von_mises_nodal"] = (
                    abs(_ham_ince - _ham_kaba) / abs(_ham_kaba)
                    if _ham_kaba else float("inf"))
                # OH-D16-01 ŞARTI (Fable-D19): "hüküm büyüklüğü, yoksa
                # ham tepe" kuralı BURADA TEKRAR YAZILMAZ —
                # ``structural_axisym.yakinsama_hedef_buyuklugu`` TEK
                # KAYNAKTIR ve ``solve_with_refinement._hedef`` de onu
                # kullanır. İki tüketici sessizce ayrışamaz.
                _huk_ince = yakinsama_hedef_buyuklugu(res)
                _huk_kaba = yakinsama_hedef_buyuklugu(res_kaba)
                _hedef_alani = yakinsama_hedef_alani(res)
                if _hedef_alani == "max_von_mises_nodal":
                    # Hüküm büyüklüğü ölçülemedi; tek kaynak ham tepeye
                    # düştü. O sayı zaten ayrı ölçülüyor, ikizlenmesin.
                    _huk_ince = _huk_kaba = None
                if _huk_ince is not None and _huk_kaba is not None:
                    _olcumler["max_von_mises_hukum"] = (
                        abs(_huk_ince - _huk_kaba) / abs(_huk_kaba)
                        if _huk_kaba else float("inf"))
                # --- OH-D24-01: KAPI HÜKÜM BÜYÜKLÜĞÜNÜ ÖLÇER -------------
                # D24'te kapı İKİ yayımlanan büyüklüğün EN KÖTÜSÜNÜ
                # alıyordu (ham tepe VE hüküm tepesi). D25 ölçümü o
                # konjonksiyonun KARŞILANAMAZ olduğunu gösterdi: ham düğüm
                # tepesi (ASME "F") kontur köşelerindeki zayıf tekillik
                # yüzünden h → 0 iken YAKINSAMAZ — katı motorda tekdüze
                # merdivende gözlenen mertebe p ≈ 0,12 ve 16.384 elemanda
                # hâlâ %4,0/tur (kanıt docs/scofield/raw/OH/D25/fea-cfd/
                # a1/teshis_scl.json). Yakınsaması TANIM GEREĞİ imkânsız
                # bir sayıyı kapıya koymak, hükmü ilkesel olarak
                # kazanılamaz kılıyordu (katı ve hibrit motorlarda hüküm
                # HİÇBİR mesh'te verilemiyordu).
                #
                # ASME BPVC VIII-2 Bölüm 5 Tablo 5.6 tepeyi (F) plastik
                # çökme hükmünden zaten DIŞLAR. Hüküm sayısı artık
                # lineerleştirilmiş P_L+P_b'dir ve KAPI O BÜYÜKLÜĞÜ ölçer.
                # Ham tepenin yakınsaması SİLİNMEZ: ölçülmeye devam eder,
                # ``tepe_F_yakinsamasi`` alanında ADIYLA yayımlanır ve
                # yakınsamadığı açıkça söylenir — yalnız HÜKÜM kapısı
                # olmaktan çıkar (yayımlanan tepe sayısı bir hüküm değil,
                # yorulma girdisidir).
                _hukum_olcumu = _olcumler.get("max_von_mises_hukum")
                if _hukum_olcumu is None:
                    # Hüküm büyüklüğü ölçülemedi → fail-closed: ham tepeye
                    # düş (eski, daha sıkı davranış).
                    rel = _olcumler["max_von_mises_nodal"]
                    _kapi_alani = "max_von_mises_nodal"
                else:
                    rel = _hukum_olcumu
                    _kapi_alani = "max_von_mises_hukum"
                # OH-D16-01 ŞARTI (Fable-D20): fail-closed düşüş BEYAN
                # metninde de ADIYLA söylenir — makine-okur ``kapi_alani``
                # alanı tek başına yetmez, okuyucunun gördüğü cümle de
                # hangi büyüklüğün yargılandığını söylemelidir.
                if _kapi_alani == "max_von_mises_hukum":
                    _kapi_notu = (
                        ". GATE IN THIS RUN: max_von_mises_hukum (the ASME "
                        "VIII-2 Annex 5-A linearisation was built).")
                else:
                    _sv_gecerli = ((res.meta or {}).get("saint_venant")
                                   or {}).get("gecerli")
                    _kapi_notu = (
                        ". FAIL-CLOSED IN THIS RUN: the verdict quantity "
                        "(max_von_mises_hukum) COULD NOT BE MEASURED — "
                        f"yakinsama_hedef_alani='{_hedef_alani}', "
                        f"saint_venant.gecerli={_sv_gecerli} — and the gate fell back "
                        "to the OLD, STRICTER criterion, the RAW PEAK "
                        "(max_von_mises_nodal).")
                _dusuren = [ad for ad, d in _olcumler.items() if d >= tol]
                yayim_yakinsadi = bool(rel < tol)
                _tepe_rel = _olcumler["max_von_mises_nodal"]
                kisit_duyarliligi["tepe_F_yakinsamasi"] = {
                    "rel_change": float(_tepe_rel),
                    "tol": float(tol),
                    "yakinsadi": bool(_tepe_rel < tol),
                    "hukum_kapisi_mi": False,
                    "beyan": (
                        "the RAW peak (ASME VIII-2 \"F\" — peak stress) is "
                        "still published but it is NOT THE VERDICT GATE: "
                        "at a geometric discontinuity the peak does not "
                        "converge with mesh refinement (measured order p ≈ "
                        "0.12) and ASME Table 5.6 excludes it from the "
                        "plastic collapse verdict. The peak is an input "
                        "for a fatigue/crack assessment only, and this "
                        "product gives NO fatigue verdict.")}
                kisit_duyarliligi["karsit_kip_rel_change"] = float(rel)
                kisit_duyarliligi["yayimlanan_kip_yakinsamasi"] = {
                    "olculdu": True,
                    "yakinsadi": yayim_yakinsadi,
                    "rel_change": float(rel),
                    "tol": float(tol),
                    "olculen_alanlar": {a: float(d)
                                        for a, d in _olcumler.items()},
                    "kapi_alani": _kapi_alani,
                    "dusuren_alanlar": _dusuren,
                    "kaba_mesh": {"n_axial": int(onceki["n_axial"]),
                                  "n_radial": int(onceki["n_radial"])},
                    # OH-D27-05: inceltme sürücüsü bu kipi İZLEDİ Mİ?
                    "surucu_izledi": _surucu_ek_kip == kip_kullanilan,
                    "surucu_ek_tur": len(_ek_kip_turleri),
                    "surucu_ek_kip_rel_change": (
                        _ek_kip_turleri[-1]["ek_kip_rel_change"]
                        if _ek_kip_turleri else None),
                    "beyan": (
                        "the published mode was solved on the previous "
                        "mesh of the refinement history too; the relative "
                        "change was measured separately for BOTH PUBLISHED "
                        "quantities — the raw peak (PEAK von MISES in the "
                        "panel, ASME \"F\") and the VERDICT quantity (the "
                        "denominator of min_safety_factor = max(P_L+P_b) "
                        "of the ASME VIII-2 Annex 5-A linearisation, "
                        "OH-D24-01). Both measurements stay here and are "
                        "NOT DELETED; but the GATE uses the verdict "
                        "quantity (kapi_alani), because the peak (F) by "
                        "definition does not converge at a geometric "
                        "discontinuity and ASME Table 5.6 excludes it from "
                        "the plastic collapse verdict. The convergence "
                        "state of the peak is published BY NAME in "
                        "tepe_F_yakinsamasi. Convergence is also NOT "
                        "INHERITED from the history of another mode" + _kapi_notu)}
            except (RuntimeError, ValueError) as exc:
                yayim_yakinsadi = False
                kisit_duyarliligi["yayimlanan_kip_yakinsamasi"] = {
                    "olculdu": False,
                    "beyan": ("the coarse-mesh solution of the published "
                              f"mode could not be built ({type(exc).__name__}) — the mesh "
                              "convergence COULD NOT BE MEASURED")}

    # --- P17B1-02 (kritik): YAKINSAMAMIŞ ÇÖZÜM HÜKÜM VEREMEZ -------------
    # Ölçüldü (P17 tur kaydı, /liquid): ``MIN SAFETY FACTOR 0.12`` +
    # ``NOT CONVERGED after 11 rounds (last change 2.05%)`` +
    # ``PEAK von MISES 1778.1 MPa`` yayımlanırken sayfanın özeti sağlıklı
    # motorunkiyle BİREBİR aynı cümleydi. Çözücü yakınsamayı dürüstçe
    # beyan ediyordu (``convergence.beyan``) ama bu beyan bir HÜKÜM alanına
    # bağlı değildi, dolayısıyla tüketiciler onu okumadan SF'yi hükümmüş
    # gibi basabiliyordu. Sayılar SİLİNMEZ (gerçekten çözüldüler); hüküm
    # fail-closed olarak geri çekilir ve gerekçesi makine-okur alanda durur.
    hukum_gerekceleri = []
    if not ref.converged:
        hukum_gerekceleri.append("not_converged")
    if not yayim_yakinsadi:
        # P8B1-09: yayımlanan kip KENDİ mesh yakınsamasını kanıtlayamadı;
        # başka bir kipin yakınsama geçmişi bu kip için hüküm olamaz.
        hukum_gerekceleri.append("yayimlanan_kip_yakinsamadi")
    if res.min_safety_factor is None:
        # Akma yayımlanmadıysa SF alanı zaten None'dır (sahte SF üretilmez).
        hukum_gerekceleri.append("no_yield_strength")
    # OH-D16-01: hüküm sayısı yapay kısıt tekilliğinden ALINMAZ. Saint-Venant
    # bandı gövdeyi yutmuşsa (kısa gövde / kalın cidar) kısıttan bağımsız
    # hüküm alanı kalmamıştır; sayı basılır ama HÜKÜM verilmez (fail-closed).
    _sv = (res.meta or {}).get("saint_venant") or {}
    if _sv and not _sv.get("gecerli", True):
        hukum_gerekceleri.append("saint_venant_hukum_alani_yok")
    # OH-D24-01: hüküm sayısı ASME VIII-2 Ek 5-A lineerleştirmesinden gelir.
    # Lineerleştirme kurulamadıysa sayı fail-closed olarak eski (ham tepe)
    # davranışa düşer; o sayı bir HÜKÜM taşıyamaz çünkü ASME onu plastik
    # çökme hükmünden dışlar ve mesh inceltmesiyle yakınsamaz.
    _scl = (res.meta or {}).get("scl_lineerlestirme") or {}
    if _scl and not _scl.get("gecerli", True):
        hukum_gerekceleri.append("scl_lineerlestirme_gecersiz")
    # P8B2-09: kısıt YERİ hükmü sürüklüyorsa hüküm ADIYLA geri çekilir.
    # Eski davranışta bu durumda ya hiç gerekçe yoktu ya da kök sebebi
    # SÖYLEMEYEN "yayimlanan_kip_yakinsamadi" basılıyordu (katı örnek
    # motorda ölçülen tam olarak buydu).
    if kisit_duyarliligi_asildi:
        hukum_gerekceleri.append("kisit_yeri_duyarliligi_yuksek")
    elif kisit_duyarliligi_olculemedi:
        # Karşıt kip TANIMLI ama çözülemedi/oran okunamadı: duyarlılık
        # bilinmiyor demektir; bilinmeyen bir duyarlılıkla hüküm verilmez.
        hukum_gerekceleri.append("kisit_yeri_duyarliligi_olculemedi")
    # OH-DK-04: KUVVET DENGESİ — yayımlanan çözümün mesnet eksenel tepkisi
    # analitik net eksenel basınç kuvvetinin negatifine (önceden yazılmış
    # tolerans içinde) eşit olmalı. Tutmuyorsa ya da ölçülemiyorsa yük
    # modeli çözülen ağı temsil etmiyor demektir: hüküm fail-closed geri
    # çekilir; sayılar silinmez.
    kuvvet_dengesi = _kuvvet_dengesi_hukmu(inputs.get("load_model"),
                                           res.meta, ref.mesh)
    if kuvvet_dengesi.get("holds") is not True:
        hukum_gerekceleri.append("kuvvet_dengesi_tutmadi")
    yuk_modeli_kunyesi = dict(inputs.get("load_model") or {})
    yuk_modeli_kunyesi["force_balance"] = kuvvet_dengesi
    # P8B1-02: ÜRETİLEN dış zincir, modülün taban garantisini karşılamalı.
    # ``build_wall_mesh`` bunu ölçüp yayımlıyordu (dis_egri_ornek_taban_orani
    # / ornek_taban_kapisi) ama HİÇBİR kapı okumuyordu — meta bir yandan
    # "konkav vadiler taban yarıçaplı yayla köprülenir" diyor, öte yandan
    # ölçülen minimum konkav yarıçapı tabanın 1/34,6'sı yazıyordu.
    #
    # Kapı NEDEN yakınsama ölçütüne değil HÜKME bağlandı: örnek-taban oranı
    # kirişle, yani 1/n_axial ile küçülür — mesh İNCELDİKÇE ihlal BÜYÜR.
    # İnceltmeyle geçilemeyen bir ölçüt inceltme kabul ölçütü olamaz
    # (``solve_with_refinement`` sonsuza dek yakınsamaz ve gerekçe
    # "not_converged" gibi kökü SÖYLEMEYEN bir ada düşerdi). Geometrik
    # geçerlilik ile mesh yakınsaması AYRI iddialardır; burada yargılanan
    # geometrik geçerliliktir.
    #
    # ÖLÇÜLDÜ (once_a1.json, B bölümü): hibrit na = 16…256 turlarında oran
    # 1,3524…0,99848 (kapı GEÇER), na = 512'de 0,9934, na = 1024'te 0,2970
    # (kapı DÜŞER); katı na = 512'de 0,7074, na = 1024'te 0,1466. Ürün
    # akışı hibritte 64, katıda 256 turunda durduğu için bu kapı bugünkü
    # üç örnek motorda hükmü DEĞİŞTİRMEZ; ince mesh isteyen çağrılarda ise
    # sahte bir geometri üstünden hüküm verilmesini engeller.
    _mesh_tb = ((getattr(ref.mesh, "meta", None) or {})
                .get("dis_yuzey_egrilik_tabani") or {})
    _ornek_kapi = _mesh_tb.get("ornek_taban_kapisi")
    if _ornek_kapi is False:
        hukum_gerekceleri.append("geometri_ornekleme_tabani_ihlali")
    # --- P8B1-03 ŞART (Fable TOPLU fea-cfd-01) -------------------------
    # KAPAMA TABANI PAYI artık bir HÜKÜM kapısına bağlıdır.
    #
    # Eski hâl (ÖLÇÜLDÜ, once_fea.json A/B bölümleri, taban 9d70e9ed):
    # ``kapama_taban_sapma_orani`` yalnız ``solve_with_refinement``in
    # BEYAN CÜMLESİNDE geçiyordu ve hiçbir kapı onu okumuyordu
    # (``hukum`` sözlüğünde alanı bile yoktu). Hibrit varsayılanında
    # (2 kN / 30 bar) pay na = 16 / 64 / 256 / 1024 turlarının DÖRDÜNDE de
    # tıpatıp 0,13981 — yani n_axial'dan bağımsız, inceltmeyle küçülmeyen
    # bir taban — ve köprü buna rağmen HÜKÜM VERİYORDU (verildi = True,
    # min SF 35,7206). Katı varsayılanında pay 0,0027 (kapı etkisiz).
    #
    # NEDEN HÜKÜM KAPISI: pay emniyetSİZ yöndedir. Kapama, konkav vadide
    # cidarı İSTENENDEN kalın yapar; kalın cidar gerilmeyi düşürür ve
    # yayımlanan emniyet katsayısını ŞİŞİRİR. Beyan cümlesi bunu
    # söylüyordu ama beyan ÇÖZÜM DEĞİLDİR (doktrin 1) — hükmü taşıyan
    # makine-okur alan etkilenmiyordu.
    #
    # EŞİK TÜRETİMİ (yeni sabit YOK, 0,10 GEVŞETİLMEDİ): eşik, yerleşim
    # payını zaten yargılayan ``GEOMETRY_THICKNESS_TOL`` sabitinin ta
    # kendisidir ve tek kaynaktan (``hrma.fea.mesh_axisym``) gelir.
    # Türetim: iki pay AYNI büyüklüğün (çözülen maks cidar / istenen maks
    # cidar) çarpanlarıdır — özdeşlik tamdır,
    # (1+toplam) = (1+taban)·(1+yerleşim). İnce-cidar (membran) limitinde
    # çevresel gerilme σ_θ = p·r/t (Lamé'nin t/r → 0 limiti; Sutton &
    # Biblarz, *Rocket Propulsion Elements*, 9. baskı, Böl. 8 ince cidar
    # bağıntısı) olduğundan SF = σ_akma/σ_θ ∝ t: τ kadar kalınlaşan cidar
    # SF'yi tam (1+τ) katına çıkarır. Boyut denetimi: τ boyutsuz (m/m),
    # SF boyutsuz, σ = Pa·m/m = Pa. SF şişmesi payın KAYNAĞINI bilmez —
    # taban payı da yerleşim payı da aynı çarpanı üretir. Öyleyse iki paya
    # AYRI (gevşek) bir bar koymak fiziksel olarak gerekçelendirilemez;
    # bar aynıdır. Sembolik doğrulama + ters mutasyon:
    # docs/scofield/raw/OH/D31/fea-cfd/a1/turetim_p8b103.py.
    #
    # Kapı YAKINSAMA ölçütüne DEĞİL hükme bağlandı: taban payı
    # n_axial'dan bağımsızdır (ölçüldü: dört turda da aynı basamaklara
    # kadar), yani inceltmeyle geçilemez; inceltmeyle geçilemeyen bir
    # ölçüt inceltmenin kabul ölçütü olamaz (P8B1-02'nin aynı gerekçesi).
    _kapama_taban = _mesh_tb.get("kapama_taban_sapma_orani")
    try:
        _kapama_taban = (None if _kapama_taban is None
                         else float(_kapama_taban))
    except (TypeError, ValueError):
        _kapama_taban = None
    _kapama_taban_gecti = (None if _kapama_taban is None
                           else bool(_kapama_taban <= GEOMETRY_THICKNESS_TOL))
    if _kapama_taban_gecti is False:
        hukum_gerekceleri.append("kapama_taban_payi_asildi")
    # V301/L-KABUK · L-B DEVİR 3: motorun cidar hükmü geri çekildiyse ya da
    # cidar iki katmanlıysa köprü de hükmü tutar ve nedenini söyler.
    motor_cidar_kapisi = _sivi_motor_cidar_kapisi(
        motor_results, inputs.get("engine_layout"))
    hukum_gerekceleri.extend(motor_cidar_kapisi["gerekceler"])
    kapama_tabani = {
        "kapi": _kapama_taban_gecti,
        "pay": _kapama_taban,
        "esik": float(GEOMETRY_THICKNESS_TOL),
        "sf_sisme_carpani": (None if _kapama_taban is None
                             else float(1.0 + _kapama_taban)),
        "istenen_kalinlik_maks_m": _mesh_tb.get("istenen_kalinlik_maks_m"),
        "kapali_kalinlik_maks_m": _mesh_tb.get("kapali_kalinlik_maks_m"),
        "n_axial": (getattr(ref.mesh, "meta", None) or {}).get("n_axial"),
        "_basis": (
            "P8B1-03: the curvature floor of the outer surface "
            "(morphological closing) leaves the wall THICKER THAN "
            "REQUESTED in a concave valley; margin = max wall of the "
            "closed geometry / max requested wall − 1. The margin does NOT "
            "DEPEND on n_axial (it does not shrink with refinement), so it "
            "is not a convergence criterion — but it is on the UNSAFE "
            "side: in the thin-wall limit σ_θ = p·r/t, hence SF ∝ t, and a "
            "thickening of τ raises the published SF by exactly (1+τ). The "
            "threshold is the SAME single source as the placement margin "
            "(mesh_axisym.GEOMETRY_THICKNESS_TOL): the two margins are "
            "factors of the same quantity ((1+total) = "
            "(1+floor)·(1+placement)) and the SF inflation does not know "
            "where the margin comes from, so no separate bar can be "
            "derived. If the margin exceeds the threshold the verdict is "
            "withheld fail-closed (kapama_taban_payi_asildi); the numbers "
            "are the real output of the solver and are NOT DELETED."),
    }
    geometri_ornekleme_tabani = {
        "kapi": _ornek_kapi,
        "oran": _mesh_tb.get("dis_egri_ornek_taban_orani"),
        "pay": _mesh_tb.get("ornek_taban_pay"),
        "egrilik_tabani_m": _mesh_tb.get("kapali_egri_min_konkav_yaricap_m"),
        "dis_egri_min_konkav_yaricap_m": _mesh_tb.get(
            "dis_egri_min_konkav_yaricap_m"),
        "n_axial": (getattr(ref.mesh, "meta", None) or {}).get("n_axial"),
        "_basis": (
            "P8B1-02: by the rule of the module 'concave valleys are "
            "bridged with an arc of the floor radius'; that rule holds "
            "everywhere on the CLOSED curve, but the outer chain of the mesh "
            "is the sample of that curve AT THE STATIONS, and because the "
            "anchors of the correction runs are uncorrected stations, the "
            "circumradius of the kink left at a run boundary shrinks with "
            "the chord (1/n_axial). Ratio = smallest concave radius of the "
            "produced outer chain / curvature floor; if it does not stay "
            "within the margin, the solved geometry is NOT the geometry "
            "the module declares and the verdict is withheld fail-closed "
            "(geometri_ornekleme_tabani_ihlali). The gate is tied to the "
            "verdict, NOT to the convergence criterion, because geometric "
            "validity is a claim SEPARATE from mesh convergence. After "
            "OH-D28-02 (run closing) and OH-D29-03 (resolution of the "
            "placement curve) were repaired, the ratio no longer COLLAPSES "
            "with refinement — measured: the gate passes over the whole "
            "ladder na = 64…2048 for liquid and hybrid "
            "(docs/scofield/raw/OH/D30/fea-cfd/a1/sonra_d2903.json); the "
            "old sentence 'the violation grows with refinement' was "
            "removed because the MEASUREMENT made it invalid."),
    }
    hukum = {
        "verildi": not hukum_gerekceleri,
        "saint_venant": _sv or None,
        "kisit_yeri_duyarliligi": kisit_duyarliligi.get("kapi"),
        "geometri_ornekleme_tabani": geometri_ornekleme_tabani,
        # P8B1-03 ŞART: kapama tabanı payı artık hükmün MAKİNE-OKUR
        # alanında; beyan cümlesinin yanında kapının kendisi de durur.
        "kapama_tabani": kapama_tabani,
        # V301/L-KABUK: motorun cidar hükmü + iki katmanlı cidar kapısı.
        "motor_cidar_kapisi": motor_cidar_kapisi,
        # V3.0.5 SIVI-CIDAR (kalem 3): iki katmanlı cidarda katman katman
        # hüküm (astar motordan, kabuk bu FEA'dan); tek katmanda None.
        "katman_hukumleri": _iki_katman_hukumleri(
            inputs, res.min_safety_factor, not hukum_gerekceleri),
        "scl_lineerlestirme": _scl or None,
        # OH-DK-04: yük modelinin dengesi hükmün yanında (makine-okur).
        "kuvvet_dengesi": kuvvet_dengesi,
        "yuk_kapsami": yuk_modeli_kunyesi.get("scope"),
        "hukum_gerilme_sinifi": (
            "P_L+P_b (ASME VIII-2 Part 5 / Annex 5-A linearisation)"
            if _scl.get("gecerli") else
            "RAW PEAK (fail-closed fallback; no verdict is given)"),
        "tepe_F_pa": res.max_von_mises_nodal,
        "tepe_emniyet_katsayisi": getattr(
            res, "tepe_emniyet_katsayisi", None),
        "min_safety_factor": res.min_safety_factor,
        "geri_cekme_gerekceleri": hukum_gerekceleri,
        "converged_birincil_kip": bool(ref.converged),
        "converged_yayimlanan_kip": bool(yayim_yakinsadi),
        "converged": bool(ref.converged and yayim_yakinsadi),
        "final_rel_change": ref.final_rel_change,
        "tol": ref.tol,
        "beyan": (
            "Converged solution: mesh refinement stopped below the "
            "tolerance; the safety factor below is the verdict of this "
            "solution."
            if not hukum_gerekceleri else
            HUKUM_GERI_CEKILDI_ONEKI + " (" + ", ".join(hukum_gerekceleri)
            + "). The numbers are the real output of the solver and are "
              "not deleted, but no pass/fail verdict for the design "
              "can be drawn from a solution that has not converged: "
              f"mesh refinement still changes it by {(ref.final_rel_change or 0.0) * 100.0:.2f} % (tolerance {ref.tol * 100.0:.2f} "
              "%). Increase the number of rounds or review the "
              "geometry/mesh."
            if not ref.converged else
            hukum_geri_cekme_beyani(hukum_gerekceleri)),
    }

    # --- P8B2-11: motorun SF'siyle KIYAS, sessiz çelişki değil ------------
    #
    # ÖH D15 fix-3 — CANLI ÇELİŞKİ ONARIMI (tek hüküm). Bu blok üç yerde
    # aynı soruya İKİ ZIT cevap veriyordu: ``kopru_yontemi`` "akma ...
    # cidar sıcaklığına derate edilmiş değer varsa o" derken ``beyan``
    # "motorun katsayısı ... dayanım deratingini içerir, KÖPRÜNÜNKİ
    # İÇERMEZ" diyordu; üçüncü yer (``not_modelled``) ise yönteme
    # katılıyordu. Ölçüldü: cevap MOTOR TİPİNE bağlıdır —
    # ``_extract_material`` yalnız SIVI dalında (P8B2-05)
    # ``yield_strength_at_wall_temp`` alanını kullanır ve derating
    # UYGULANIR; hibrit dalı ``material_properties.yield_strength``i
    # (oda sıcaklığı) okur, katı dalı ise çözücünün fiilen kullandığı
    # dayanımı alır — o iki dalda derating UYGULANMAZ. Yani her iki cümle
    # de bazı koşumlarda doğru, bazılarında yanlıştı ve okuyucu hangisinin
    # geçerli olduğunu ayırt edemiyordu.
    #
    # Ürün artık TEK hüküm verir: üç cümle de ``_extract_material``ın
    # makine-okur ``akma_derate_edildi`` bayrağından türetilir ve BU
    # KOŞUMDA ne olduğunu söyler.
    _malzeme_beyani = (inputs["_basis"].get("malzeme")
                       if isinstance(inputs["_basis"].get("malzeme"), dict)
                       else {})
    _akma_derate_edildi = bool(_malzeme_beyani.get("akma_derate_edildi"))

    motor_sf, motor_sf_beyani = _extract_motor_safety_factor(
        motor_results, inputs["engine_layout"])
    kopru_sf = res.min_safety_factor
    karsilastirma = {
        "kopru_min_safety_factor": kopru_sf,
        "kopru_yontemi": (
            ("axisymmetric linear elastic FEA, internal pressure load; the "
             "yield strength ")
            + ("IN THIS RUN is the value that the motor DERATED to the "
               "wall temperature — strength derating WAS APPLIED (P8B2-05; "
               "source in girdiler.malzeme.akma_kaynagi)."
               if _akma_derate_edildi else
               "IN THIS RUN is the room-temperature value: the motor "
               "published no yield strength derated to the wall "
               "temperature, so strength derating WAS NOT APPLIED (source "
               "in girdiler.malzeme.akma_kaynagi).")
            + " Thermal STRESS (from temperature differences) is NOT "
              "MODELLED in any run (see not_modelled)."),
        "kopru_akma_derate_edildi": _akma_derate_edildi,
        "motor_safety_factor": motor_sf,
        "motor_kaynagi": motor_sf_beyani,
        "oran_kopru_bolu_motor": (kopru_sf / motor_sf
                                  if (kopru_sf and motor_sf) else None),
        "beyan": (
            "The two numbers describe the SAME wall but do NOT answer the "
            "SAME question. The axis of the difference in this run "
            + ("is THERMAL STRESS ONLY: the strength derating is the same "
               "on both sides, because the bridge used the yield strength "
               "that the motor derated to the wall temperature."
               if _akma_derate_edildi else
               "is THERMAL STRESS AND STRENGTH DERATING: the factor of the "
               "motor includes the loss of strength with temperature, "
               "while the bridge solved this run with the room-temperature "
               "yield strength (the motor published no derated value).")
            + " The difference is therefore not an error but a MODEL "
              "DIFFERENCE; the ratio stands here so that it can be read "
              "which published number is which. For an uncooled hot wall "
              "the number of the motor is always lower and IT governs the "
              "design."
            if (kopru_sf and motor_sf) else
            "The motor result published no comparable structural safety "
            "factor; the bridge leaves its own number without a comparison "
            "(no other reference is put in its place)."),
    }

    # --- P8B2-13: "İNCE CİDAR" ÖNCÜLÜ ÖLÇÜLÜR ve BEYAN EDİLİR -------------
    # Motorlar tek bir KAMARA cidarı yayımlar; köprü onu lüle boyunca da
    # uygular (ayrı lüle kalınlığı kanalı yoktur ve uydurulmaz —
    # meta.not_modelled bunu zaten sayar). Ölçülebilir sonucu boğazda
    # t/r'nin membran rejim sınırını aşmasıdır. ÖLÇÜLDÜ (taban b84b10a,
    # ``docs/scofield/raw/OH/D22/fea-cfd/a1/once_mesh.json``): hibrit
    # varsayılanında t = 19,4788 mm ⟷ r_boğaz = 12,2751 mm, t/r = 1,5869
    # ve mesh dış yarıçapı iç yarıçapın 2,587 katı; katı varsayılanında
    # t/r = 0,1819. Eskiden bu oran HİÇBİR yerde ölçülmüyor, sınırı
    # yayımlanmıyor ve kullanıcıya söylenmiyordu.
    try:
        ince_cidar = thin_wall_report(
            np.asarray(inputs["contour"], dtype=float)[:, 1],
            _cozum_eti(inputs))
    except (ValueError, IndexError, TypeError) as _exc:
        ince_cidar = {
            "max_t_over_r": None,
            "limit": float(THIN_WALL_T_OVER_R_LIMIT),
            "thin_wall_holds": None,
            "_basis": (
                "the ratio COULD NOT BE MEASURED (the contour/thickness "
                f"geometry does not suit the comparison: {type(_exc).__name__}); no other "
                "ratio is put in its place (P8B2-13)"),
        }
    # OH-FT-01: öncül kırıldığında UYARI kanalı açılır. Ölçüm zaten
    # ``meta.thin_wall``ta duruyordu ama kullanıcıya hiç çıkmıyordu
    # (ölçüldü: bu fonksiyonun dönüşünde ``warnings`` anahtarı YOKTU).
    # Uydurma yok: oran ÖLÇÜLEMEDİYSE (``thin_wall_holds is None``) uyarı
    # da BASILMAZ — "bilinmiyor" ile "ihlal" aynı şey değildir.
    uyarilar = []
    if ince_cidar.get("thin_wall_holds") is False:
        uyarilar.append(_warning(
            WARN_THIN_WALL_VIOLATED,
            t_over_r=round(float(ince_cidar["max_t_over_r"]), 4),
            limit=float(ince_cidar["limit"]),
            r_inner_mm=(None if ince_cidar.get("r_inner_at_max_m") is None
                        else round(float(ince_cidar["r_inner_at_max_m"])
                                   * 1000.0, 4)),
            thickness_mm=(
                None if ince_cidar.get("thickness_at_max_m") is None
                else round(float(ince_cidar["thickness_at_max_m"])
                           * 1000.0, 4))))
    meta = {
        "_source": "hrma.fea.bridge.run_structural_from_motor",
        "_basis": ("motor result → input extraction ('girdiler' below) → "
                   "hrma.fea.structural_axisym.solve_with_refinement"),
        "girdiler": inputs["_basis"],
        "cozucu": res.meta,
        "yakinsama": ref.meta,
        # P8B2-13: ince cidar öncülünün ölçümü ve sınırı.
        "thin_wall": ince_cidar,
        # Mesh üreticisinin beyanı AYNEN akar (dış yüzey eğrilik tabanı
        # ölçümleri dahil — mesh_axisym meta'sı girdiler/cozucu zincirinin
        # yanında, kaynağı değiştirilmeden taşınır).
        "mesh_beyani": ref.mesh.meta,
        # Hüküm ve kıyas META içinde de durur: ``/api/fea/structural`` ucu
        # yanıtı alan alan kuruyor ve yalnız ``meta``yı olduğu gibi
        # geçiriyor; üst düzey ``verdict`` anahtarını uç katmanı ayrıca
        # yüzeye çıkarmalı (o dosya bu kalemin kapsamında değil).
        "hukum": hukum,
        # OH-DK-04: yük modeli künyesi + kuvvet dengesi.
        "yuk_modeli": yuk_modeli_kunyesi,
        "kisit_duyarliligi": kisit_duyarliligi,
        "motor_sf_karsilastirmasi": karsilastirma,
        "not_modelled": [
            NOT_MODELLED_TERMAL_GERILME_ONEKI
            + " (the stress field caused by temperature differences; "
              "coupling with the D2 thermal bridge is the next item). "
              "STRENGTH DERATING "
            + ("is not missing IN THIS RUN: the yield strength that the "
               "motor derated to the wall temperature was used (P8B2-05, "
               "its source is written in girdiler.malzeme.akma_kaynagi)"
               if _akma_derate_edildi else
               "WAS NOT APPLIED IN THIS RUN: the motor published no yield "
               "strength derated to the wall temperature and the bridge "
               "solved with the room-temperature strength (its source is "
               "written in girdiler.malzeme.akma_kaynagi). For a liquid "
               "engine the motor publishes this field and the bridge uses "
               "it — P8B2-05"),
            (NOT_MODELLED_PX_IZANTROPIK
             if yuk_modeli_kunyesi.get("distribution")
             == YUK_DAGILIMI_IZANTROPIK else NOT_MODELLED_PX_SABIT),
            (NOT_MODELLED_ISIL_YUK_ONEKI
             + " and temperature-dependent strength — the result is a "
               "pressure load ONLY (load_model.scope)"),
            ("ambient pressure (outer surface unloaded; internal pressure "
             "absolute)"),
            *(() if inputs.get("thickness_profile_m") is not None else (
                "separate material/thickness for the nozzle (the motors "
                "publish one chamber wall; the hybrid declares this itself)",
            )),
            "buckling and axial loads other than thrust (D1 linear elastic "
            "model; the equivalent axial force of the closed end and the "
            "axial component of the pressure ARE MODELLED — OH-DK-04)",
            (NOT_MODELLED_MESNET_ONEKI + " — the rigid-body constraint is "
                                         "solved with both end options and "
                                         "the MORE PESSIMISTIC one is "
                                         "published "
                                         "(meta.kisit_duyarliligi), but "
                                         "the real mounting stiffness is "
                                         "not modelled"),
        ],
    }

    return {
        "status": BRIDGE_STATUS_OK,
        "engine_layout": inputs["engine_layout"],
        "inputs": inputs,
        "von_mises_nodal": res.von_mises_nodal,
        "von_mises_gauss_max": res.max_von_mises,
        # P8B1-01: hükmün türetildiği alanın maksimumu ürün yüzünde de
        # durur; skaler ile harita artık AYNI alandan gelir.
        "von_mises_nodal_max": getattr(res, "max_von_mises_nodal", None),
        "safety_factor_nodal": res.safety_factor_nodal,
        "min_safety_factor": res.min_safety_factor,
        # P8B2-14: HÜKMÜN KAPSAMI sayının YANINDA. Alan dışı bölge için
        # hüküm YOKTUR ve yokluk 'güvenli' demek değildir.
        "hukum_kapsami": _hukum_kapsami(ref.mesh, inputs, motor_results),
        # OH-FT-01: {code, params} uyarı kayıtları — motor modülleriyle
        # AYNI biçim; uç katmanı olduğu gibi geçirir, panel kardeş tane
        # dalının tek çeviricisinden basar.
        "warnings": uyarilar,
        # OH-D24-01: hüküm sayısı ASME VIII-2 Ek 5-A lineerleştirmesinden
        # gelir; HAM tepeden türeyen (muhafazakâr ama mesh'e bağlı) sayı
        # SİLİNMEZ, adıyla yanında durur.
        "tepe_emniyet_katsayisi": getattr(res, "tepe_emniyet_katsayisi",
                                          None),
        "scl_lineerlestirme": (res.meta or {}).get("scl_lineerlestirme"),
        "axial_fix_used": kip_kullanilan,
        "axial_fix_sensitivity": kisit_duyarliligi,
        # Sayının YANINDA hükmü: yakınsamamış çözümden hüküm çıkmaz
        # (P17B1-02) ve motorun kendi katsayısıyla kıyası beyanlıdır
        # (P8B2-11). İkisi de ``meta`` içinde de taşınır.
        "verdict": hukum,
        # OH-DK-04: yük modeli künyesi (dağılım, γ alanı, uç kuvveti ve
        # uygulama yeri, kuvvet dengesi, kapsam: yalnız basınç).
        "load_model": yuk_modeli_kunyesi,
        "motor_safety_factor_comparison": karsilastirma,
        "displacement": res.displacement,
        "stress_nodal": res.stress_nodal,
        "mesh": {
            "nodes": ref.mesh.nodes,
            "elems": ref.mesh.elems,
            "n_nodes": ref.mesh.n_nodes,
            "n_elems": ref.mesh.n_elems,
            "n_axial": ref.mesh.n_axial,
            "n_radial": ref.mesh.n_radial,
            "meta": ref.mesh.meta,
        },
        "convergence": {
            "converged": ref.converged,
            "final_rel_change": ref.final_rel_change,
            "tol": ref.tol,
            "history": ref.history,
            "beyan": ref.meta.get("beyan"),
            # İnceltmenin neden durduğu, durduran şey MESH ise burada
            # durur: uç katmanı yakınsama bloğunu olduğu gibi geçirir ve
            # panel beyanı buradan okur (ÖH D15 çapa bulgusu B3).
            "sonda_hatalari": ref.meta.get("sonda_hatalari") or [],
        },
        "result": res,          # StructuralResult — ileri işleme için tam nesne
        "refinement": ref,      # RefinementResult
        # B2-CP: çıkarıcıların okuduğu motor yolları (sayı değişmez).
        "consumed_paths": list(inputs.get("consumed_paths") or []) + [
            c for c in [{
                "path": (karsilastirma or {}).get("alan")
                if isinstance(karsilastirma, dict) else None,
                "purpose": "engine's own safety factor (comparison only)",
                "unit": "-", "consumer": "motor_safety_factor_comparison"}]
            if c["path"]],
        "meta": meta,
    }


# ---------------------------------------------------------------------------
# Termal köprü — D2 (hrma.fea.thermal_axisym) geçici ısı iletimi çözücüsüne
# uçtan uca bağlıdır. Girdi kaynakları ve red kuralları modül docstring'inde.
# ---------------------------------------------------------------------------
def _extract_burn_time_s(motor_results: dict):
    """Yanma süresi [s] — çözüm penceresi (t_end).

    Üç motor da ``results['burn_time']`` alanını üst düzeyde saniye olarak
    yayımlar (hibrit self.t_b; sıvı burn_time + burn_time_source; katı
    hesaplanan süre). Dönüş: (süre_s | None, beyan | eksik-metni).
    """
    v = _finite_positive(motor_results.get("burn_time"))
    if v is None:
        return None, ("results['burn_time'] is missing/invalid — no burn "
                      "time is assumed (it is the window of the transient "
                      "solution)")
    beyan = {
        "kaynak": "results['burn_time'] [s]",
        "t_end_s": v,
        "kaynak_beyani": motor_results.get("burn_time_source"),
        "zaman_penceresi": (
            "t = 0 is ignition, t = burn_time is burnout; the boundary "
            "conditions are CONSTANT in this window (steady-operation "
            "assumption — throttling and the shutdown transient are in the "
            "NOT_MODELLED declaration of the D2 solver)"),
    }
    return v, beyan


#: V301/PANEL (NK-12): motorun yayımladığı LÜLE malzemesinin yolları (öncelik
#: sırasıyla; hibrit motor sözlüğü ve katı sonucu ``nozzle_material_analysis``
#: taşır, katı ayrıca ``nozzle_design.material_key``). Sıvıda lüle
#: rejeneratif kamara cidarının parçasıdır; blok yoksa kamara malzemesi kalır.
NOZZLE_MATERIAL_PATHS = ("nozzle_material_analysis.material",
                         "nozzle_design.material_key")


def _lule_malzemesi(motor_results):
    """(lüle malzemesi anahtarı, yol) ya da ``None`` — uydurma yok."""
    if not isinstance(motor_results, dict):
        return None
    for yol in NOZZLE_MATERIAL_PATHS:
        o = motor_results
        for parca in yol.split("."):
            o = o.get(parca) if isinstance(o, dict) else None
        if isinstance(o, str) and o.strip():
            return o.strip(), yol
    return None


def _extract_thermal_material(material_key: str):
    """materials_db kaydından ρ, c_p, k [SI] — eksikse red.

    Dönüş: (özellik-sözlüğü | None, beyan | eksik-metni).
    """
    from hrma.data.materials_db import get_material
    try:
        rec = get_material(material_key)
    except (KeyError, ValueError):
        return None, (f"material '{material_key}' is not in materials_db — thermal FEA "
                      "cannot be built without a source of thermal "
                      "properties")
    alanlar = {
        "thermal_conductivity_W_mK": _finite_positive(
            rec.get("thermal_conductivity")),
        "specific_heat_J_kgK": _finite_positive(rec.get("specific_heat")),
        "density_kg_m3": _finite_positive(rec.get("density")),
    }
    eksik = [ad for ad, deger in alanlar.items() if deger is None]
    if eksik:
        return None, (f"materials_db['{material_key}'] has no valid "
                      + ", ".join(eksik) + (" — no other thermal property "
                                            "is put in its place"))
    alanlar["kaynak"] = (
        f"materials_db['{material_key}'] (thermal_conductivity, specific_heat, "
        "density) — the same record family as heat_transfer_analysis; the "
        "values are ROOM-TEMPERATURE records and their change with "
        "temperature is not modelled (constant ρ, c_p, k)")
    # --- Malzeme sıcaklık sınırı (P8B2-03 → F-01/M2 TEK EŞİK) -------------
    # Aynı DB kaydı İKİ izin sınırı taşıyabiliyor ve ikisi çelişiyor:
    # steel_4130 1000 ⟷ 811 K (189 K), steel 1073 ⟷ 811 K (262 K),
    # copper 1000 ⟷ 723 K (277 K); stainless_304'te ters yönde
    # (1073 ⟷ 1143 K). Emniyet hükmü SIKI olandan verilir; hangi alanın
    # seçildiği ve atlanan alanın değeri BEYAN EDİLİR. ÖH D37 A2-1 (F-01 +
    # M2): seçim artık ``materials_db.temperature_limits(rec)`` TEK
    # fonksiyonunda yapılır (satır içi min() yeniden yazımı bekçiyle
    # kırmızı); alan adları P8B2-03 sözleşmesiyle korunur, değerler
    # merdivenden okunur (sayı bit-aynı: aynı min kuralı).
    from hrma.data.materials_db import temperature_limits
    _tl = temperature_limits(rec)
    adaylar = dict(_tl["source_fields"]["allowable_candidates_K"])
    secilen_ad = _tl["source_fields"]["allowable_K"]
    alanlar["temperature_limits"] = _tl
    if secilen_ad is not None:
        alanlar["allowable_temperature_K"] = _tl["allowable_K"]
        alanlar["allowable_temperature_alani"] = secilen_ad
        alanlar["allowable_temperature_adaylari_K"] = adaylar
        atlananlar = {a: v for a, v in adaylar.items() if a != secilen_ad}
        alanlar["allowable_temperature_kaynagi"] = (
            f"materials_db['{material_key}'].{secilen_ad} = {adaylar[secilen_ad]:g} K — the STRICTEST of the limit "
            "candidates in the record (a safety verdict is not given from "
            "a loose field, P8B2-03; single threshold function "
            "materials_db.temperature_limits, F-01/M2)"
            + ("; skipped: "
               + ", ".join(f"{a} = {v:g} K" for a, v in
                           sorted(atlananlar.items()))
               if atlananlar else
               "; the record has a single limit field, no conflict"))
    else:
        alanlar["allowable_temperature_K"] = None
        alanlar["allowable_temperature_alani"] = None
        alanlar["allowable_temperature_adaylari_K"] = {}
        alanlar["allowable_temperature_kaynagi"] = (
            f"materials_db['{material_key}'] has NO valid allowable_temperature / "
            "max_service_temp — no limit is assumed, no comparison is made")
    alanlar["service_temperature_K"] = _tl["service_K"]
    alanlar["melting_point_K"] = _tl["melting_K"]
    return alanlar, alanlar["kaynak"]


def extract_thermal_inputs(motor_results: dict,
                           axial_profile: Optional[dict] = None,
                           include_chamber: bool = False) -> dict:
    """Termal FEA girdi çıkarımı — geometri + malzeme + Bartz h(z) + süre.

    Geometri/malzeme yapısal çıkarımdan (``extract_structural_inputs``)
    gelir; üzerine ısıl özellikler, yanma süresi ve ÇAĞIRANIN verdiği
    eksenel gaz-tarafı profili eklenir.

    ``axial_profile`` neden argüman: Bartz h(z) motor SONUÇ SÖZLÜĞÜNDE
    YOKTUR (modül docstring'i, kod okunarak doğrulandı). Diziyi üreten tek
    yer ``HeatTransferAnalyzer.analyze_axial_profile`` / ona bakan
    ``/api/analysis/wall-profile`` ucudur. Sözleşme: ``x_mm`` [mm],
    ``h_g`` [W/m²K], ``T_recovery`` [K]; üçü eş uzunlukta, x kesin artan.

    ``include_chamber`` VARSAYILAN OLARAK KAPALIDIR (yapısal yoldan farklı):
    h(z) profili yalnız lüle konturu boyunca tanımlıdır; kamara silindiri
    eklenirse o bölgede gaz-tarafı katsayısı BİLİNMEZ ve uydurulması
    gerekirdi. Termal alan bu yüzden profilin tanımlı olduğu bölgedir;
    eksik bölge ``meta['not_modelled']`` içinde beyan edilir.
    """
    yapisal = extract_structural_inputs(motor_results,
                                        include_chamber=include_chamber)
    if yapisal["status"] != BRIDGE_STATUS_OK:
        return yapisal

    # V310/G6: ısıl hesap nozulun tek parça çizimini kullanır (tek malzeme,
    # gaz tarafı konturu); yapısal gövdenin konturu burada kullanılmaz.
    nozul = yapisal.get("nozzle_wall")
    if nozul is not None and yapisal.get("two_layer_closeout") is None:
        gaz = np.asarray(yapisal["nozzle_points"], dtype=float)
        t_isil = nozul["thermal_wall_m"]
        et = np.full(len(gaz), t_isil)
        uzanti = yapisal.get("chamber_extension_m")
        if include_chamber and uzanti is not None:
            t_hazne = float(yapisal["thickness_m"])
            gaz, et, _ = join_chamber(gaz, et, float(uzanti), t_hazne)
        else:
            yapisal = dict(yapisal, thickness_m=t_isil)
        yapisal = dict(yapisal, contour=gaz, thickness_profile_m=et,
                       offset_mode=OFFSET_MODE)

    def _red(eksikler, reason, code=WARN_THERMAL_PROFILE_MISSING, **params):
        # DİKKAT: konumsal parametre eskiden ``missing`` adındaydı ve iki
        # çağrı uyarı parametresi olarak da ``missing=`` geçiriyordu
        # (burn_time ve ısıl malzeme dalları). Python bunu "aynı argümana
        # iki değer" sayıp TypeError atıyordu: yanma süresi ya da ısıl
        # malzeme kaydı olmayan motorda köprü dürüst RED yerine ÇÖKÜYORDU
        # — fail-closed yolunun kendisi kapalıydı. Ad çakışması kaldırıldı;
        # ``**params`` yalnız uyarı gövdesine gider.
        return {
            "status": BRIDGE_STATUS_NOT_MODELLED,
            "engine_layout": yapisal["engine_layout"],
            "missing": list(eksikler),
            "reason": reason,
            "warning": _warning(code, **params),
        }

    # --- V301/PANEL (NK-12) · TERMAL ALAN LÜLEDİR, MALZEMESİ LÜLENİN ------
    # ÖLÇÜLDÜ (docs/scofield/raw/OH/V301/panel/fea_malzeme_once.json, örnek
    # hibrit, panelin kendi zinciri): alan yalnız lüle (include_chamber =
    # False: h(z) yalnız lüle konturunda tanımlı) ama cidar KAMARA
    # malzemesiyle (ss_304) çözülüyordu → tepe 3243,6 K, "erime noktası
    # aşılıyor (1673 K)". Motor aynı lüleyi seçilen malzemeyle (grafit, izin
    # 3300 K) değerlendiriyor. Lüle cidarı artık motorun YAYIMLADIĞI lüle
    # malzemesiyle çözülür; kaynağı yazılır. Kamara da isteniyorsa ve iki
    # malzeme farklıysa tek malzemeli ağ iki cidarı anlatamaz: adlı ret
    # (kamara malzemesi lüleye sessizce uygulanmaz).
    # V301/FİZİK-2: çözüm profil denetimlerinden ÖNCE yapılır — iki malzemeli
    # ret profilden bağımsızdır, ağın malzemesini h(z) çapa kapısı da okur.
    malzeme_anahtari = yapisal["material_key"]
    malzeme_kaynagi = "chamber material (structural extraction)"
    lule = _lule_malzemesi(motor_results)
    if lule is not None and lule[0] != malzeme_anahtari:
        if include_chamber:
            return _red(
                ["two-material wall (chamber + nozzle)"],
                f"the chamber '{malzeme_anahtari}' and the nozzle '{lule[0]}' ({lule[1]}) are "
                "different materials; the thermal solver builds a "
                "single-material mesh and the chamber material is not "
                "applied to the nozzle. The nozzle domain (include_chamber "
                "= False) is solved with the nozzle's own material. NO "
                "temperature field was produced.",
                code=WARN_INPUTS_MISSING, missing="two-material mesh")
        malzeme_anahtari = lule[0]
        malzeme_kaynagi = f"nozzle material of the motor ({lule[1]})"

    if not isinstance(axial_profile, dict):
        return _red(
            ["Bartz h(z) profile (axial_profile)"],
            "The motor result does NOT PUBLISH the Bartz h(z) profile — "
            "the hybrid gives only the throat scalar in "
            "nozzle_material_analysis.throat_thermal, solid and liquid "
            "give none. The profile must be computed with "
            "HeatTransferAnalyzer.analyze_axial_profile (or the "
            "/api/analysis/wall-profile endpoint) and passed as "
            "axial_profile; no profile is derived from the throat scalar "
            "(no-fake-data rule).")

    # --- V306/GÜVERTE-HATA (kalem 6, §5 B-N1) · PROFİL ⟷ AĞ MALZEMESİ ----
    # Gaz tarafı h(z) profilin BEYAN ETTİĞİ malzemenin referans soğutulmuş
    # cidar sıcaklığında hesaplanır; ağ başka malzemeyle çözülürse zincirin
    # iki ucu iki ayrı cidarı anlatır (P7B3-30 ölçümü: aynı motorda tepe
    # q 6,122 ⟷ 25,251 MW/m², oran 4,125). Denetim yalnız
    # ``/api/fea/thermal`` ucundaydı ve ÇÖZÜCÜ KOŞTUKTAN SONRA yapılıyordu:
    # köprüyü doğrudan çağıran (ölçüldü: ``run_thermal_from_motor``)
    # uyuşmazlığı reddetmiyor, sıcaklık alanı ve erime hükmü üretiyordu.
    # Kural artık TEK YERDE, çözücüden önce; uç bu reddi okur. Profil
    # malzeme beyan etmiyorsa (``material`` yok) davranış değişmez.
    _profil_malzeme = axial_profile.get("material")
    if (isinstance(_profil_malzeme, str) and _profil_malzeme.strip()
            and _profil_malzeme.strip() != malzeme_anahtari):
        red = _red(
            ["axial_profile.material"],
            f"axial_profile declares the material '{_profil_malzeme.strip()}', while the mesh was "
            f"to be solved with '{malzeme_anahtari}' ({malzeme_kaynagi}): h(z) is computed at the "
            "reference cooled wall temperature of the profile material, so "
            "the two would describe two different walls. NO mesh, "
            "temperature field or melting verdict was produced; no "
            "material was substituted. Recompute the profile with the "
            "material of the mesh.",
            code=WARN_THERMAL_PROFILE_MATERIAL_MISMATCH,
            profile_material=_profil_malzeme.strip(),
            mesh_material=malzeme_anahtari)
        red["reason_code"] = BRIDGE_REASON_PROFILE_MATERIAL_MISMATCH
        red["profile_material"] = _profil_malzeme.strip()
        red["expected_material"] = malzeme_anahtari
        return red

    eksik_alan = [k for k in ("x_mm", "h_g", "T_recovery")
                  if axial_profile.get(k) is None]
    if eksik_alan:
        return _red([f"axial_profile.{k}" for k in eksik_alan],
                    "axial_profile does not follow the "
                    "analyze_axial_profile contract (x_mm, h_g, T_recovery "
                    "are required)")

    # --- ÖH D16 / P6B2-01: DUVAR ÇÖZÜNÜRLÜĞÜ KAPISI ----------------------
    # CFD yolundan gelen profil (``hrma.cfd.wall_output.thermal_axial_profile``)
    # artık h_g'nin GEÇERLİLİK KOŞULUNU kendi ``wall_resolution`` bloğunda
    # taşıyor. Duvar çözünmemişse (y⁺ log katmanında; ÖLÇÜLDÜ: ürünün
    # ulaşabildiği HER viskoz çözünürlükte y⁺_maks = 268,86392 (coarse) /
    # 190,28189 (standard) — /api/cfd/nozzle viskoz izotermal koşumu,
    # kanıt docs/scofield/raw/OH/D18/fea-cfd/a1/olcum_y_plus.json,
    # üreteci .../olcum_p6b2_01.py; ilk ölçüm docs/scofield/raw/P06/
    # H2-hakem.md tablosu) duvar
    # gradyanı ızgarayla sınırlıdır: h_g deponun kendi Bartz zincirinin
    # %1-2'si çıkar ve HATA YÖNÜ EMNİYETSİZDİR — düşük h_g, termal FEA'ya
    # daha soğuk bir cidar çözdürür ve tasarım olduğundan güvenli görünür.
    # Bu yüzden hüküm burada FAIL-CLOSED geri çekilir: sayı KIRPILMAZ,
    # ÖLÇEKLENMEZ, Bartz ile SESSİZCE DEĞİŞTİRİLMEZ; profil reddedilir ve
    # gerekçe ölçülen y⁺ ile birlikte döner.
    #
    # Bloğu OLMAYAN profil (Bartz yolu, ``/api/analysis/wall-profile``) bu
    # kapıdan etkilenmez: orada duvar çözünürlüğü diye bir kavram yoktur
    # (korelasyon duvar ızgarası kullanmaz). ``resolved is None`` (y⁺
    # ölçülemedi) de reddedilir — "ölçülemedi" ile "çözüldü" bir tutulmaz.
    cozunurluk = axial_profile.get("wall_resolution")
    if isinstance(cozunurluk, dict):
        cozuldu = cozunurluk.get("resolved")
        if cozuldu is not True:
            y_max = cozunurluk.get("y_plus_max")
            kenar = cozunurluk.get("y_plus_wall_resolved_edge")
            return _red(
                ["axial_profile.wall_resolution.resolved"],
                "axial_profile comes from a CFD run with an UNRESOLVED "
                f"wall (wall_resolution.resolved={cozuldu!r}, measured max y⁺={y_max!r}, "
                f"wall-resolved edge y⁺≤{kenar!r}). In a solver without a wall "
                "function, when the first cell falls in the log layer q_w "
                "is under-measured and h_g = q_w/(T_aw−T_w) comes out LOW "
                "by an order of magnitude; the error is on the UNSAFE side "
                "(a colder wall is predicted). The boundary condition of "
                "the thermal FEA is not built from this profile: a "
                "wall-resolved run (y⁺ ≤ edge) is needed, or the Bartz "
                "profile (/api/analysis/wall-profile) is used. h_g is not "
                "'corrected' by scaling — no-fake-data rule.",
                wall_resolution=dict(cozunurluk))

    # --- SK-3: CFD KULLANICI KAPISI --------------------------------------
    # CFD'den gelen profil, akış yanıtının verdiği kararla (``hrma.
    # cfd_validity``) kabul edilir: ``diagnostic_only`` alan sonraki hesaba
    # girmez. Bartz profili bu kapının dışındadır.
    from hrma.cfd_validity import wall_profile_refusal
    cfd_red = wall_profile_refusal(axial_profile)
    if cfd_red is not None:
        return _red(["axial_profile.result_validity"], cfd_red["fallback"],
                    code=WARN_CFD_DIAGNOSTIC_ONLY,
                    reason_codes=cfd_red["reason_codes"],
                    reason_text=cfd_red["text"])

    try:
        x_m = np.asarray(axial_profile["x_mm"], dtype=float) / 1000.0
        h_g = np.asarray(axial_profile["h_g"], dtype=float)
        t_rec = np.asarray(axial_profile["T_recovery"], dtype=float)
    except (TypeError, ValueError):
        return _red(["axial_profile arrays"],
                    ("the axial_profile arrays could not be converted to "
                     "numeric arrays"))
    if x_m.ndim != 1 or not (x_m.shape == h_g.shape == t_rec.shape) \
            or x_m.size < 2:
        return _red(["axial_profile arrays"],
                    ("the axial_profile arrays are not 1D with equal length "
                     "(>= 2)"))
    if (not np.all(np.isfinite(x_m)) or not np.all(np.isfinite(h_g))
            or not np.all(np.isfinite(t_rec)) or np.any(h_g <= 0.0)
            or np.any(t_rec <= 0.0)):
        return _red(["axial_profile values"],
                    "axial_profile contains a non-finite / non-positive "
                    "value")
    if not np.all(np.diff(x_m) > 0.0):
        return _red(["axial_profile.x_mm"],
                    "axial_profile.x_mm is not strictly increasing — the "
                    "interpolation of the boundary condition would be "
                    "undefined")

    # --- Eksen uyuşması: profil ile kontur AYNI geometriden mi? ------------
    # İkisi de sample_nozzle_inner_contour çıktısıdır ve orijin sözleşmesi
    # aynıdır (ilk nokta konverjan girişi, z = 0). Uyuşmazlık, profilin
    # BAŞKA bir geometri için hesaplandığını gösterir; o profili bu mesh'e
    # taşımak sahte veri üretmektir.
    z_kontur = np.asarray(yapisal["contour"], dtype=float)[:, 0]
    z0, z1 = float(np.min(z_kontur)), float(np.max(z_kontur))
    L = z1 - z0
    sapma = max(abs(float(x_m[0]) - z0), abs(float(x_m[-1]) - z1))
    if L <= 0.0 or sapma > THERMAL_PROFILE_DOMAIN_TOL * L:
        return _red(
            ["axial_profile axis (does not match the contour)"],
            "the axial_profile axis does not match the contour: profile "
            f"[{x_m[0] * 1000.0:.3f}, {x_m[-1] * 1000.0:.3f}] mm, contour [{z0 * 1000.0:.3f}, {z1 * 1000.0:.3f}] mm, deviation {sapma * 1000.0:.3f} mm > "
            f"tolerance {THERMAL_PROFILE_DOMAIN_TOL * L * 1000.0:.3f} mm ({100.0 * THERMAL_PROFILE_DOMAIN_TOL:g} % of the contour length). The profile "
            "does not appear to have been computed for this geometry; the "
            "h(z) of another geometry is not moved onto this mesh. "
            + ("If include_chamber=True was given, the mesh covers the "
               "chamber cylinder too, but the profile is defined only on "
               "the nozzle contour."
               if include_chamber else ""))

    # --- P8B2-04: İÇ İSTASYON HİZASI (uçlara bakmak yetmiyor) -------------
    # Yukarıdaki kapı YALNIZ iki uç noktasına bakıyordu. Ölçüldü: uçları
    # aynen korunup iç istasyonları t⁴ ile sıkıştırılmış bir profil
    # status='ok' alıyor ve 2.454,1 K tepe cidar basıyordu — profilin h_g
    # tepesi (boğaz) 66,431 mm'den 8,590 mm'ye, yani kontur boyunun
    # %46,6'sı kadar kaymış olmasına rağmen. Kapı artık geometrik NİRENGİ
    # noktasını da denetliyor: profilin gaz-tarafı katsayısı en yüksek
    # olduğu istasyon, konturun boğazına (en küçük yarıçap) düşmelidir.
    #
    # ÖH D15 BİRLEŞME DÜZELTMESİ (fea-viz P8B2-04 ⟷ CFD wall_output köprüsü).
    # ÖLÇÜLDÜ: yukarıdaki nirengi ("h(z) tepesi boğaza düşmeli") ANALİTİK
    # profil için tanım gereği doğrudur — Bartz zarfı h ∝ (r*/r)^1,8 tepesini
    # en küçük yarıçapta yapar (ölçüldü: hibrit motorda argmax(h) = 26 =
    # argmin(r), z = 66,431 mm, tepe ile boğaz istasyonu BİREBİR aynı). Ama
    # CFD ile ÇÖZÜLMÜŞ bir profilde tepe boğazda DEĞİLDİR: sınır tabakası
    # girişte sıfır kalınlıktan başlar, h orada tekilliğe yakın büyür ve
    # boğaza kadar TEKDÜZE azalır. Ölçüldü (tests/cfd/test_wall_output.py
    # viskoz_izo vakası, hrma.cfd.wall_output.thermal_axial_profile):
    #
    #     istasyon              z [mm]      h_g [W/m²K]
    #     giriş (i=0)            2,344         320.560,4
    #     boğaz  (i=25)        119,531          51.845,1
    #     tepe/boğaz oranı                          6,183
    #
    # yani h giriş → boğaz boyunca MONOTON azalıyor ve argmax(h) = 0. Eski
    # kapı bu geçerli profili "iç istasyonları 119,531 mm kaymış" diye
    # REDDEDİYORDU (sapma 119,531 mm > tolerans 6,000 mm) ve CFD → termal FEA
    # ürün yolunu tümden kapatıyordu. Bu, fail-closed bir kapının GEÇERLİ
    # girdiyi reddetmesidir; güvenlik değil, kör noktadır.
    #
    # Kapı GEVŞETİLMEDİ; nirengi noktası DOĞRULANDI. "h tepesi" ancak profil
    # KENDİ boğaz imzasını taşıyorsa (tepe İÇ bir istasyondaysa) bir boğaz
    # iddiasıdır. Tepe uç istasyondaysa profil boğaz imzası YAYIMLAMIYOR
    # demektir; olmayan bir iddia sınanamaz ve uydurulmaz — kapı
    # "çalıştırılamadı" diye BEYAN EDİLİR (kardeş h_g makullük kapısının
    # deseni). Kusur vakası bundan etkilenmez: t⁴ bozması yalnız EKSENİ
    # yeniden eşler, h dizisine dokunmaz, dolayısıyla tepe İÇ istasyonda
    # kalır (ölçüldü: argmax(h) = 26 bozmadan sonra da 26; z 66,431 mm →
    # 10,148 mm) ve kapı onu REDDEDER.
    r_kontur = np.asarray(yapisal["contour"], dtype=float)[:, 1]
    z_bogaz_kontur = float(z_kontur[int(np.argmin(r_kontur))])
    i_tepe = int(np.argmax(h_g))
    bogaz_imzasi_ic = 0 < i_tepe < int(h_g.size) - 1
    if bogaz_imzasi_ic:
        z_bogaz_profil = float(x_m[i_tepe])
        bogaz_sapma = abs(z_bogaz_profil - z_bogaz_kontur)
        bogaz_hizasi = {
            "durum": ("gecti" if bogaz_sapma <= THERMAL_PROFILE_THROAT_TOL * L
                      else "reddedildi"),
            "profil_tepe_z_m": z_bogaz_profil,
            "kontur_bogaz_z_m": z_bogaz_kontur,
            "sapma_m": bogaz_sapma,
            "tolerans_m": THERMAL_PROFILE_THROAT_TOL * L,
        }
        if bogaz_sapma > THERMAL_PROFILE_THROAT_TOL * L:
            return _red(
                ["axial_profile inner stations (throat not aligned)"],
                "the inner stations of axial_profile are not aligned with "
                f"the contour: the h(z) peak of the profile is at z = {z_bogaz_profil * 1000.0:.3f} "
                "mm, the throat of the contour (smallest radius) at z = "
                f"{z_bogaz_kontur * 1000.0:.3f} mm; deviation {bogaz_sapma * 1000.0:.3f} mm > tolerance {THERMAL_PROFILE_THROAT_TOL * L * 1000.0:.3f} mm ({100.0 * THERMAL_PROFILE_THROAT_TOL:g} % of the "
                "contour length). Even if the end points match, a profile "
                "whose inner stations are shifted is not moved onto this "
                "mesh: the boundary condition would sit on the wrong "
                "stations and the wall temperature field would be false.")
    else:
        bogaz_hizasi = {
            "durum": "calistirilamadi",
            "profil_tepe_z_m": float(x_m[i_tepe]),
            "kontur_bogaz_z_m": z_bogaz_kontur,
            "tolerans_m": THERMAL_PROFILE_THROAT_TOL * L,
            "beyan": (
                "the h(z) peak of the profile is at an END station (i = "
                f"{i_tepe} / {int(h_g.size) - 1}); the profile publishes no throat signature of "
                "its own, so the check 'the peak must fall on the throat' "
                "CANNOT BE APPLIED. This is the expected behaviour of "
                "profiles solved with CFD: the boundary layer starts with "
                "zero thickness at the inlet, h is largest there and "
                "decreases towards the throat. The axis match (end points) "
                "and the order of magnitude of h(z) are checked "
                "SEPARATELY; no throat claim is assumed."),
        }

    # --- h(z) MAKULLÜK KAPISI (P8B2-01) -----------------------------------
    # Eski kapı yalnız isfinite + > 0 idi; büyüklük mertebesi HİÇ
    # sınanmıyordu. Ölçüldü: Bartz'ın 1/50'si verilince "cidar eriyor"
    # hükmü sessizce "sorun yok"a dönüyor (2.587,5 K -> 419,9 K, uyarı
    # 1 -> 0) ve 1e-9 çarpanında çözüm ortam sıcaklığını aynen geri
    # verirken hâlâ status='ok' basıyordu. Çapa motorun KENDİ yayımladığı
    # boğaz gaz-tarafı katsayısıdır (rakip değerlerin birlikte beyanı:
    # P8B2-10). Motor hiç h_g yayımlamıyorsa kapı ÇALIŞTIRILAMAZ ve bu da
    # beyan edilir — uydurma çapa konmaz.
    # ÇAPA İSTASYONU (ÖH D15 birleşme düzeltmesi): kapının kendi cümlesi
    # "profilin tepe (BOĞAZ) değeri" diyor ve çapayı motorun BOĞAZ
    # katsayısıyla karşılaştırıyor — yani karşılaştırılan büyüklük boğaz
    # istasyonunun h'sidir. ``np.max(h_g)`` bunu ancak tepe boğazda olan
    # (analitik) profillerde verir. Ölçüldü: iki bekçi fikstüründe de tepe
    # boğaz istasyonundadır (Bartz zarfı argmax = argmin(r); Gauss zarfı
    # tepesi z_boğaz'da) — bu satır o iki yolda BİT-AYNI sonucu üretir.
    # CFD ile çözülmüş profilde ise tepe GİRİŞTEDİR (ölçüldü: 320.560,4 ⟷
    # boğazda 51.845,1 W/m²K, 6,18 kat) ve global maks çapası geçerli bir
    # profili mertebe dışı sayıp reddederdi. Çapa artık geometrik boğaza EN
    # YAKIN profil istasyonundan okunur.
    # --- V301/FİZİK-2 (NK-12) · ÇAPA AĞIN MALZEMESİYLE TUTARLI OLMALI ------
    # Motorun yayımladığı boğaz katsayıları (MOTOR_THROAT_HG_FIELDS) motorun
    # ısı zincirinin malzemesiyle — kamara malzemesi — kurulur: Bartz σ
    # düzeltmesi referans cidar sıcaklığına bağlıdır (Sutton & Biblarz Eş.
    # 8-22; ``gas_side_reference_wall_temperature`` alanı, ss_304'te 1073 K).
    # ÖLÇÜLDÜ (docs/scofield/raw/OH/V301/fizik-2/k1_capa_once.json, panelin
    # gövdesi, motorun gazı): aynı boğazda kamara malzemesiyle profil = çapa
    # (sapma 0), grafitle %19,5-20,5 (yalnız σ farkı); gazı beyan etmeyen
    # gövdede %38 → NOT_MODELLED. Malzemesi farklı iki katsayının farkı
    # profilin bu motordan gelip gelmediğini SÖYLEMEZ; tolerans gevşetilmez,
    # karşılaştırma da yapılmaz: motor ağın (lülenin) malzemesiyle bir boğaz
    # katsayısı yayımlamadığından lüle bölgesi kapıdan ADIYLA dışarıda
    # kalır ve bu beyan edilir. Olumlu malzeme-sınırı hükmü bu nedenle geri
    # çekilir (VERDICT_WITHHELD_HG_ANCHOR_MATERIAL); aşım (True) kalır.
    capa_malzemesi = yapisal["material_key"]
    bogaz_adaylari = _motor_bogaz_adaylari(motor_results)
    i_bogaz_profil = int(np.argmin(np.abs(x_m - z_bogaz_kontur)))
    hg_profil_tepe = float(h_g[i_bogaz_profil])
    hg_capalari = bogaz_adaylari["h_g_W_m2K"]
    # --- V306/HİBRİT-NOZUL (FİZİK-2 DEVİR 1) · LÜLE ÇAPASI -----------------
    # Motor lüle malzemesiyle kurulmuş boğaz katsayısını yayımlıyorsa
    # (``MOTOR_NOZZLE_THROAT_HG_ANCHOR``) ve ağ AYNI malzemeyle çözülüyorsa
    # kapı lüle bölgesinde KOŞAR: aynı tolerans (gevşetilmedi), aynı ret.
    # ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-nozul/olcum/): örnek ve tur
    # L1-L3'te panelin profili ile motorun lüle katsayısı bağıl 0 sapıyor
    # (iki uç aynı gazla, aynı malzemeyle kurulur). Alan yoksa (ör. bu
    # sürümden önce kaydedilmiş sonuç) ya da malzemesi ağınkinden farklıysa
    # aşağıdaki 'calistirilamadi' yolu AYNEN çalışır.
    _lule_capa = _finite_positive(_nested_get(
        motor_results, MOTOR_NOZZLE_THROAT_HG_ANCHOR["h_g_W_m2K"]))
    _lule_capa_malzeme = _nested_get(
        motor_results, MOTOR_NOZZLE_THROAT_HG_ANCHOR["material"])
    if (_lule_capa is not None and malzeme_anahtari != capa_malzemesi
            and isinstance(_lule_capa_malzeme, str)
            and _lule_capa_malzeme == malzeme_anahtari):
        _lule_alan = ".".join(MOTOR_NOZZLE_THROAT_HG_ANCHOR["h_g_W_m2K"])
        _lule_gaz = _nested_get(
            motor_results, MOTOR_NOZZLE_THROAT_HG_ANCHOR["gas_properties_basis"])
        hg_sapma = abs(hg_profil_tepe - _lule_capa) / _lule_capa
        hg_kapi = {
            "durum": ("gecti" if hg_sapma <= THERMAL_HG_CROSS_CHECK_TOL
                      else "reddedildi"),
            "profil_tepe_h_g_W_m2K": hg_profil_tepe,
            "en_yakin_motor_alani": _lule_alan,
            "en_yakin_motor_degeri_W_m2K": _lule_capa,
            "bagil_sapma": hg_sapma,
            "tolerans": THERMAL_HG_CROSS_CHECK_TOL,
            "tum_sapmalar": {_lule_alan: hg_sapma},
            "capa_malzemesi": _lule_capa_malzeme,
            "ag_malzemesi": malzeme_anahtari,
            "capa_referans_cidar_K": _finite_positive(_nested_get(
                motor_results,
                MOTOR_NOZZLE_THROAT_HG_ANCHOR["reference_wall_K"])),
            "capa_gaz_varsayilan_alanlari": (
                list(_lule_gaz.get("assumed_fields") or [])
                if isinstance(_lule_gaz, dict) else None),
            "kamara_capa_alanlari_W_m2K": dict(hg_capalari),
            "beyan": (
                "the anchor is the throat coefficient that the motor built "
                f"with the NOZZLE material ('{_lule_capa_malzeme}') ({_lule_alan}); the mesh is "
                "solved with the same material. Coefficients built with "
                f"the chamber material ('{capa_malzemesi}': "
                + "; ".join(sorted(hg_capalari) or ["none"])
                + ") belong to another wall and do not enter the "
                  "comparison. The tolerance was not relaxed."),
        }
        if hg_sapma > THERMAL_HG_CROSS_CHECK_TOL:
            return _red(
                ["axial_profile.h_g (does not match the nozzle throat "
                 "coefficient of the motor)"],
                "axial_profile.h_g did not pass the plausibility gate: the "
                f"throat value of the profile is {hg_profil_tepe:.4g} W/m²K, the throat "
                "coefficient that the motor published with the nozzle "
                f"material ('{_lule_capa_malzeme}') ({_lule_alan}) is {_lule_capa:.4g} W/m²K — relative deviation "
                f"{100.0 * hg_sapma:.4g} % > tolerance {100.0 * THERMAL_HG_CROSS_CHECK_TOL:g} %. A deviation of this size shows "
                "that the profile does not come from the physics of this "
                "motor; NO melting / limit-exceeded VERDICT can be drawn "
                "from a wall temperature computed with such an h(z). NO "
                "temperature field was produced — no other verdict is "
                "published in its place.")
    elif hg_capalari and malzeme_anahtari != capa_malzemesi:
        hg_kapi = {
            "durum": "calistirilamadi",
            "neden": HG_GATE_NOT_RUN_ANCHOR_MATERIAL,
            "profil_tepe_h_g_W_m2K": hg_profil_tepe,
            "capa_alanlari_W_m2K": dict(hg_capalari),
            "capa_malzemesi": capa_malzemesi,
            "ag_malzemesi": malzeme_anahtari,
            "capa_referans_cidar_K": _finite_positive(_nested_get(
                motor_results, ("heat_transfer_analysis",
                                "heat_transfer_coefficients",
                                "gas_side_reference_wall_temperature"))),
            "tolerans": THERMAL_HG_CROSS_CHECK_TOL,
            "beyan": (
                "the gas-side throat coefficients of the motor ("
                + "; ".join(sorted(hg_capalari))
                + ") were built with the reference wall temperature of the "
                  f"material '{capa_malzemesi}' (chamber); the thermal domain is the "
                  f"nozzle wall and is solved with '{malzeme_anahtari}'. Because the Bartz "
                  "σ correction depends on the wall temperature, the two "
                  "coefficients are not the same quantity and the "
                  "difference between them does not tell whether the "
                  "profile comes from this motor. The motor publishes no "
                  "throat coefficient with the nozzle material: the NOZZLE "
                  "REGION stayed outside this gate and the order of "
                  "magnitude of h(z) WAS NOT CROSS-CHECKED. The tolerance "
                  "was not relaxed; the positive material-limit verdict "
                  "(exceeds_* = false) is withheld, an exceedance is kept."),
        }
    elif hg_capalari:
        # En YAKIN motor kanalına göre sapma: motorun kendi kanalları
        # arasındaki ayrışma (ölçülü %6,58) profili suçlamak için gerekçe
        # değildir; profil kanalların HİÇBİRİNE yakın değilse reddedilir.
        sapmalar = {ad: abs(hg_profil_tepe - v) / v
                    for ad, v in hg_capalari.items()}
        en_yakin = min(sapmalar, key=lambda a: sapmalar[a])
        hg_sapma = sapmalar[en_yakin]
        hg_kapi = {
            "durum": ("gecti" if hg_sapma <= THERMAL_HG_CROSS_CHECK_TOL
                      else "reddedildi"),
            "profil_tepe_h_g_W_m2K": hg_profil_tepe,
            "en_yakin_motor_alani": en_yakin,
            "en_yakin_motor_degeri_W_m2K": hg_capalari[en_yakin],
            "bagil_sapma": hg_sapma,
            "tolerans": THERMAL_HG_CROSS_CHECK_TOL,
            "tum_sapmalar": sapmalar,
        }
        if hg_sapma > THERMAL_HG_CROSS_CHECK_TOL:
            return _red(
                ["axial_profile.h_g (does not match the throat coefficient "
                 "of the motor itself)"],
                "axial_profile.h_g did not pass the plausibility gate: the "
                f"peak (throat) value of the profile is {hg_profil_tepe:.4g} W/m²K, the "
                "nearest throat coefficient published by the motor itself "
                f"({en_yakin}) is {hg_capalari[en_yakin]:.4g} W/m²K — relative deviation {100.0 * hg_sapma:.4g} % > tolerance "
                f"{100.0 * THERMAL_HG_CROSS_CHECK_TOL:g} %. A deviation of this size shows that the profile "
                "does not come from the physics of this motor; NO melting "
                "/ limit-exceeded VERDICT can be drawn from a wall "
                "temperature computed with such an h(z) (measured: with "
                "1/50 of Bartz the peak wall fell from 2587.5 K to 419.9 K "
                "and the verdict 'the wall melts' silently became 'no "
                "problem'). NO temperature field was produced — no other "
                "verdict is published in its place.")
    else:
        hg_kapi = {
            "durum": "calistirilamadi",
            "profil_tepe_h_g_W_m2K": hg_profil_tepe,
            "beyan": (
                "the motor result publishes no gas-side throat coefficient "
                "(fields searched: "
                + "; ".join(".".join(y) for y in MOTOR_THROAT_HG_FIELDS)
                + ") — the order of magnitude of the profile COULD NOT BE "
                  "CROSS-CHECKED. No other anchor is put in its place; the "
                  "temperature field below must be read with this "
                  "declaration."),
            "tolerans": THERMAL_HG_CROSS_CHECK_TOL,
        }

    # --- Profilin KENDİ çekince beyanı (P8B2-02) --------------------------
    # Çözücü profilden yalnız üç diziyi okur; profilin kendi künyesi ve
    # uyarıları köprüde DÜŞÜYORDU. Uç katmanı (app.py, P7B3-29) bunları
    # yeniden yayımlıyor ama YARGILAMIYOR. Köprü artık hem taşır hem
    # yargılar: çözünürlük açıkça YETERSİZ ilan edilmişse doğrulanmamış
    # h(z) ile hüküm üretilmez.
    # ÖH D20 / P6B2-02: künye toplanırken çağıranın KENDİ ``_basis``i
    # köprünün kendi ``_basis``iyle ÇARPIŞIYORDU (aşağıdaki
    # ``dict(profil_kunyesi, _basis=...)`` onu sessizce eziyordu). Ezilen
    # metin CFD yolunun tam da "BARTZ İLE DEĞİŞTİRME YASAĞI ... biri
    # diğerinin yerine sessizce konmaz" beyanıydı (hrma/cfd/wall_output.py
    # thermal_axial_profile), yani tüketiciye ulaşması gereken cümle
    # düşüyordu; ÖLÇÜLDÜ (docs/scofield/raw/OH/D20/fea-cfd/a1/
    # once_p6b2_02.json: 'sessiz' izi 0, profilin kendi _basis'i paketin
    # hiçbir yerinde yok) ve köprünün "OKUMADIĞI her anahtar olduğu gibi
    # buradadır" beyanı bu yüzden YANLIŞTI. Çakışan ad ayrı bir anahtara
    # taşınır: hiçbir anahtar düşmez, iki beyan da ADIYLA durur.
    profil_kunyesi = {(PROFIL_KAYNAK_BEYAN_ANAHTARI if k == "_basis" else k): v
                      for k, v in axial_profile.items()
                      if k not in ("x_mm", "h_g", "T_recovery")
                      and not isinstance(v, (list, tuple))}
    profil_uyarilari = axial_profile.get("warnings")
    if isinstance(profil_uyarilari, dict):
        profil_uyarilari = [profil_uyarilari]
    profil_uyarilari = [w for w in (profil_uyarilari or [])
                        if isinstance(w, dict)]
    # 8. tur (yeniden denetim-7 Ş2): h(z)'nin GAZ künyesi. Blok burada
    # okunur ve durumu girdi künyesine yazılır (``h_profili.gaz_beyani``);
    # hükmü ``_olumlu_hukum_kapisi`` AYNI okuyucuyla verir. Alan bu yüzden
    # THERMAL_PROFILE_CONSUMED_KEYS'tedir (yargılanan beyan).
    gaz_durum, gaz_varsayilan = _profil_gaz_beyani(
        axial_profile.get("gas_properties_basis"))
    if axial_profile.get("resolution_ok") is False:
        return _red(
            ["axial_profile.resolution_ok (the profile declares itself "
             "UNVERIFIED)"],
            "axial_profile.resolution_ok = False: the layer that produced "
            "the profile declares itself that the wall resolution is "
            "INSUFFICIENT"
            + (f" (y_plus_max = {axial_profile.get('y_plus_max')})"
               if axial_profile.get("y_plus_max") is not None else "")
            + ". No wall temperature verdict is published from an "
              "unverified h(z) (P8B2-02); the profile must be corrected or "
              "the resolution_ok field removed. NO temperature field was "
              "produced.")

    # V301/PANEL (NK-12) + V301/FİZİK-2: ağın malzemesi (``malzeme_anahtari``)
    # h(z) makullük kapısından ÖNCE çözüldü (aşağıda değil, kapının hemen
    # üstünde) — kapı çapasının malzemesini ağın malzemesiyle karşılaştırır.
    termal_malzeme, m_beyan = _extract_thermal_material(malzeme_anahtari)
    if termal_malzeme is None:
        return _red(["thermal properties of the material (ρ, c_p, k)"], m_beyan,
                    code=WARN_INPUTS_MISSING,
                    missing="thermal properties of the material")

    t_end, t_beyan = _extract_burn_time_s(motor_results)
    if t_end is None:
        return _red(["burn_time"], t_beyan, code=WARN_INPUTS_MISSING,
                    missing="burn_time")

    kirpma = (float(x_m[0]) > z0 + 1e-12) or (float(x_m[-1]) < z1 - 1e-12)
    basis = dict(yapisal["_basis"])
    basis["_source"] = "hrma.fea.bridge.extract_thermal_inputs"
    basis["h_profili"] = {
        "kaynak": ("the HeatTransferAnalyzer.analyze_axial_profile output "
                   "supplied by the caller (x_mm → m conversion is here); "
                   "the motor result has NO h(z) field"),
        "nokta_sayisi": int(x_m.size),
        "x_araligi_m": [float(x_m[0]), float(x_m[-1])],
        "kontur_araligi_m": [z0, z1],
        "uc_ekstrapolasyon": (
            "the profile does not cover the whole contour; at the "
            "uncovered end h and T_recovery are taken CONSTANT (value of "
            "the nearest station) — np.interp clipping, a declared "
            "approximation within the tolerance"
            if kirpma else
            ("the profile covers the contour from end to end; no "
             "extrapolation was made")),
        "ara_deger": ("linear interpolation at the edge midpoints "
                      "(np.interp); no other model is assumed for h(z) "
                      "between stations"),
        "tepe_h_g_W_m2K": hg_profil_tepe,
        "bogaz_h_g_istasyonu": int(i_bogaz_profil),
        "bogaz_hizasi": bogaz_hizasi,
        "makulluk_kapisi": hg_kapi,
        "motor_bogaz_adaylari": bogaz_adaylari,
        "profil_kunyesi": (
            dict(profil_kunyesi,
                 _basis=("every axial_profile key that the solver did NOT "
                         "READ is here as it came: the declaration of how "
                         "the profile was obtained (source, y+, "
                         "resolution, contour record ...) determines how "
                         "reliable the wall temperatures below are. It is "
                         "not recomputed or changed; only if resolution_ok "
                         "= False is the run REJECTED (P8B2-02). NAME "
                         "CLASH: the profile's OWN '_basis' text has the "
                         "same name as this sentence, so it was moved to "
                         f"the key '{PROFIL_KAYNAK_BEYAN_ANAHTARI}' — it was not dropped (P6B2-02). On "
                         "the CFD path that text carries the declaration "
                         "'silent replacement with Bartz is FORBIDDEN' and "
                         "it is the sentence the consumer must read."))
            if profil_kunyesi else
            # ÖH D28 fix-28b: bu dal EskiDEN düz METİN döndürüyordu, yani
            # "profil_kunyesi" alanı BİRLEŞİK TİPTİ (dict | str). D26
            # fea-cfd a3 (fc55be6a, P8B1-11) alanı okuyan tüketiciyi
            # eklerken dict varsaydı ve künyesiz profil gelen HER koşum
            # AttributeError ile düştü ("'str' object has no attribute
            # 'get'", bridge.py:2484; tests/test_d15_fea_viz_a1.py'de 6
            # kırmızı). Kusur tüketicide değil SÖZLEŞMEDEYDİ: bir alanın
            # tipi, içeriğinin dolu olup olmamasına göre değişemez.
            # Alan artık HER ZAMAN sözlüktür; boş hâlde de beyan aynı
            # yerde ("_basis") durur, yani hiçbir cümle kaybolmaz.
            {"_basis": ("the profile supplied by the caller carries no "
                        "record field other than x_mm/h_g/T_recovery — how "
                        "h(z) was obtained is UNKNOWN (it is not assumed)")}),
        "profil_uyarilari": profil_uyarilari,
        "gaz_beyani": {
            "status": gaz_durum,
            "assumed_fields": [v["field"] for v in gaz_varsayilan],
            "_basis": (
                "the γ / MW / c* origin of the h(z) profile "
                "(axial_profile.gas_properties_basis). If the block is "
                "missing or assumed_fields is not a list of field names, "
                "the gas counts as NOT DECLARED; in that case, and when "
                "assumed_fields is not empty, material_limits gives no "
                "positive verdict (round 8, re-audit 7 S1/S2)."),
        },
    }
    basis["isil_malzeme"] = m_beyan
    basis["isil_malzeme_kaynagi"] = malzeme_kaynagi
    basis["yanma_suresi"] = t_beyan
    basis["kamara_uzantisi_termal"] = (
        "the chamber cylinder was NOT ADDED to the thermal domain — the "
        "gas-side h(z) is defined only along the nozzle contour; no "
        "coefficient is assumed in the cylinder region" if not include_chamber else
        "the chamber cylinder was requested (include_chamber=True) — the "
        "profile must cover that region too")

    out = dict(yapisal)
    out["_basis"] = basis
    # B2-CP: termal çıkarıcının ek okumaları.
    out["consumed_paths"] = list(yapisal.get("consumed_paths") or []) + [
        {"path": "burn_time", "purpose": "transient window t_end",
         "unit": "s", "consumer": "solve_transient_auto(t_end)"},
        {"path": "burn_time_source", "purpose": "burn time provenance "
         "(declaration only)", "unit": None, "consumer": "declaration"},
    ] + [
        {"path": ad, "purpose": "engine's own throat gas-side coefficient "
         "(plausibility gate anchor, not a solver input)", "unit": "W/m2K",
         "consumer": "h(z) plausibility gate"}
        for ad in sorted(hg_capalari)
    ]
    out["h_x_m"] = x_m
    out["h_g_W_m2K"] = h_g
    out["t_recovery_K"] = t_rec
    out["thermal_material"] = termal_malzeme
    # V301/PANEL (NK-12): ağın malzemesi = termal malzeme (lüle alanında
    # lülenin malzemesi); profil ⟷ ağ malzeme kapısı bu anahtarı okur.
    out["material_key"] = malzeme_anahtari
    out["thermal_material_source"] = malzeme_kaynagi
    out["burn_time_s"] = t_end
    out["profile_clamped"] = bool(kirpma)
    return out


#: D2 çözücüsünden köprünün ihtiyaç duyduğu API adları. Modül var ama bu
#: adlar yoksa çözücü ÇAĞRILMAZ (körlemesine çağırıp dönen şeyi "termal
#: sonuç" diye yayımlamak sahte veri yasağını deler).
_THERMAL_SOLVER_API = (
    "solve_transient_auto", "ThermalMaterial", "ConvectionBC", "AmbientBC",
    "AdiabaticBC", "DEFAULT_DT_TOL", "DEFAULT_N_STEPS0",
    "DEFAULT_MAX_DT_HALVINGS",
)

#: ÖH D37 A2-1 denetçi Ş4 — uzamsal hüküm NEDEN KODU, İngilizce sözleşme
#: (``spatial_convergence.reason_code``). Anahtar = çözücünün
#: ``neden_kodu`` (thermal_axisym._uzamsal_yakinsama). Ekran bu kodu
#: EN/TR i18n anahtarına çevirir; Türkçe ``reason`` metnini ve iç kodu
#: ('p_dusuk') BASMAZ. Bilinmeyen kod None'a düşer (panel "neden makine
#: biçiminde beyan edilmedi" der — uydurma yok).
SPATIAL_REASON_CODES = {
    "sinif": "non_monotonic",
    "p_dusuk": "observed_order_below_min",
    "gci_buyuk": "gci_above_tolerance",
    "dejenere": "degenerate_zero_change",
    "az_seviye": "fewer_than_three_levels",
    "refiner_yok": "no_mesh_refiner",
}

#: ÖH D37 A2-1 termal 7. tur — karar §28-24 (Astra şartları §1 c, §2 b):
#: olumlu malzeme-sınırı hükmünü (``exceeds_* = False``) geri çeken
#: nedenlerin makine kodları. Olumsuz hüküm (aşım = True) geri çekilmez:
#: yakınsamamış ya da jenerik gazlı alanda bile aşım emniyetli yönde bir
#: bulgudur ve gizlenmez.
VERDICT_WITHHELD_NUMERICAL = "numerical_convergence_not_achieved"
VERDICT_WITHHELD_GAS = "gas_properties_assumed"
#: 8. tur (yeniden denetim-7 Ş1 — gaz kapısı FAIL-OPEN'dı): profil
#: ``gas_properties_basis`` bloğunu TAŞIMIYORSA (ya da blok okunamıyorsa)
#: h(z)'nin hangi gazla kurulduğu bilinmez. ÖLÇÜLDÜ (denetim7-termal/
#: probe_B.json 'fea_jenerik_beyan_silinmis'): jenerik gazla (γ 1,2 / MW
#: 24 / ideal c*) kurulan profilden yalnız bu blok silinince köprü tepe
#: 807,09 K < izin 811 K için ``exceeds_allowable = false`` ("İZİN SINIRI
#: İÇİNDE") basıyordu; uç belgesi profili {x_mm, h_g, T_recovery} diye
#: tanımladığından belgeye uyan her API çağıranı bu yoldan geçiyordu. Neden
#: ``VERDICT_WITHHELD_GAS``tan AYRI bir kodla yazılır: burada bilinen şey
#: "varsayıldı" değil "beyan edilmedi"dir.
VERDICT_WITHHELD_GAS_UNDECLARED = "gas_properties_not_declared"
#: V301/FİZİK-2 (NK-12): h(z) makullük kapısı lüle bölgesinde ÇALIŞMADI
#: (çapa kamara malzemesiyle kurulu, ağ lüle malzemesiyle çözülüyor;
#: ``HG_GATE_NOT_RUN_ANCHOR_MATERIAL``). Mertebesi denetlenmemiş h(z) ile
#: "izin içinde" denmez; aşım (True) yine gizlenmez.
VERDICT_WITHHELD_HG_ANCHOR_MATERIAL = "hg_cross_check_not_run_anchor_material"

#: Profil gaz künyesinin durumu (``material_limits.gas_properties_status``
#: ve ``h_profili.gaz_beyani.status``) — makine kodları, tek yerde.
GAS_STATUS_ALL_FROM_CALLER = "all_from_caller"
GAS_STATUS_ASSUMED = "assumed"
GAS_STATUS_NOT_DECLARED = "not_declared_by_profile"
#: Blok var ama ``assumed_fields`` bir alan adı LİSTESİ değil: hangi alanın
#: varsayıldığı okunamaz, dolayısıyla beyan yok sayılır (fail-closed). Eski
#: okuma ``assumed_fields`` eksik bloğu "hepsi çağırandan" sayıyordu.
GAS_STATUS_UNREADABLE = "declaration_unreadable"
#: Olumlu hükmü geri çeken (beyan YOK sayılan) durumlar.
GAS_STATUSES_UNDECLARED = (GAS_STATUS_NOT_DECLARED, GAS_STATUS_UNREADABLE)


def _profil_gaz_beyani(gaz) -> tuple:
    """``axial_profile.gas_properties_basis`` bloğunun TEK okuyucusu.

    8. tur (yeniden denetim-7 Ş1/Ş2): girdi çıkarımı
    (``extract_thermal_inputs`` → ``h_profili.gaz_beyani``) ve olumlu hüküm
    kapısı (``_olumlu_hukum_kapisi``) bloğu AYNI kuralla okur; iki okuma
    ayrı düşemez.

    Dönüş ``(durum, varsayilan)``: ``durum`` ``GAS_STATUS_*`` kodlarından
    biri; ``varsayilan`` modül varsayılanına düşen alanların listesi
    (alan adı + bloğun yazdığı değer ve kaynak). Blok yoksa ya da
    ``assumed_fields`` metin listesi değilse ``varsayilan`` boştur ve durum
    beyan YOK sayılır (``GAS_STATUSES_UNDECLARED``).
    """
    if not isinstance(gaz, dict):
        return GAS_STATUS_NOT_DECLARED, []
    alanlar = gaz.get("assumed_fields")
    if (not isinstance(alanlar, list)
            or not all(isinstance(ad, str) for ad in alanlar)):
        return GAS_STATUS_UNREADABLE, []
    varsayilan = []
    for ad in alanlar:
        kayit = gaz.get(ad) if isinstance(gaz.get(ad), dict) else {}
        varsayilan.append({"field": ad, "value": kayit.get("value"),
                           "source": kayit.get("source"),
                           "origin": "axial_profile.gas_properties_basis"})
    return (GAS_STATUS_ASSUMED if varsayilan
            else GAS_STATUS_ALL_FROM_CALLER), varsayilan


def _olumlu_hukum_kapisi(sinir: dict, uzamsal: dict,
                         zaman_adimi: Optional[dict],
                         axial_profile: Optional[dict],
                         hg_kapi: Optional[dict] = None) -> dict:
    """Termal FEA malzeme-sınırı hükmünün OLUMLU yarısının kapısı.

    Karar §28-24 §1 (Astra şartı c): yakınsamamış alan ("sayısal yakınsama
    sağlanmadı" — uzamsal merdiven hükmü ``converged`` değil ya da zaman
    adımı yakınsamadı) gösterilebilir ama OLUMLU güvenlik hükmü üretmez.
    Karar §28-24 §2 (Astra şartı b): h(z) profilinin γ / MW / c*'ı modül
    varsayılanına düştüyse (``axial_profile.gas_properties_basis.
    assumed_fields`` dolu) sonuç jenerik gazla BAŞARI göstermez; varsayılan
    alanlar ``inputs_assumed`` altında ADIYLA yazılır. 8. tur (yeniden
    denetim-7 Ş1): profil bu bloğu hiç TAŞIMIYORSA (ya da okunamıyorsa) da
    olumlu hüküm verilmez (``VERDICT_WITHHELD_GAS_UNDECLARED``) — gazın
    kökeni bilinmeyen h(z) ile "izin içinde" denmez.

    Dönüş ``sinir`` sözlüğüne eklenecek alanlardır; olumlu bayraklar
    (``False``) ``None``a çekilir, ``True`` (aşım) AYNEN kalır.
    """
    nedenler = []
    zaman_yak = (zaman_adimi or {}).get("converged") is True
    uzay_hukum = (uzamsal or {}).get("hukum")
    sayisal = {
        "spatial_verdict": uzay_hukum,
        "time_step_converged": (zaman_adimi or {}).get("converged"),
        "achieved": bool(uzay_hukum == "converged" and zaman_yak),
    }
    if not sayisal["achieved"]:
        nedenler.append(VERDICT_WITHHELD_NUMERICAL)
    gaz_durum, varsayilan = _profil_gaz_beyani(
        axial_profile.get("gas_properties_basis")
        if isinstance(axial_profile, dict) else None)
    if gaz_durum in GAS_STATUSES_UNDECLARED:
        nedenler.append(VERDICT_WITHHELD_GAS_UNDECLARED)
    if varsayilan:
        nedenler.append(VERDICT_WITHHELD_GAS)
    # V301/FİZİK-2 (NK-12): lüle bölgesi h(z) makullük kapısının dışında
    # kaldıysa (çapanın malzemesi ağınkinden farklı) olumlu hüküm verilmez.
    capa_disi = (isinstance(hg_kapi, dict) and hg_kapi.get("neden")
                 == HG_GATE_NOT_RUN_ANCHOR_MATERIAL)
    if capa_disi:
        nedenler.append(VERDICT_WITHHELD_HG_ANCHOR_MATERIAL)
    guncel = {
        "numerical_convergence": sayisal,
        "gas_properties_status": gaz_durum,
        "inputs_assumed": varsayilan,
        "verdict_withheld": bool(nedenler),
        "verdict_withheld_reasons": nedenler,
        "verdict_gate_basis": (
            "a positive material-limit verdict (exceeds_* = false) is "
            "given only when the spatial ladder verdict is 'converged', "
            "the time step converged and the h(z) profile declares its gas "
            "in a gas_properties_basis block that carries the motor's own "
            "gamma / MW / c* (no module default). A profile without that "
            "block (or with an unreadable one) does not say which gas set "
            "h(z), so it gets no positive verdict either. Otherwise the "
            "positive flags are withheld (null) and the reasons are "
            "listed; an exceedance (true) is always kept (OH D37 A2-1, "
            "decision §28-24 §1 c and §2 b; round 8, re-audit 7 S1)."),
    }
    if capa_disi:
        guncel["hg_anchor_material"] = hg_kapi.get("capa_malzemesi")
        guncel["hg_mesh_material"] = hg_kapi.get("ag_malzemesi")
        guncel["hg_cross_check_basis"] = (
            "the h(z) magnitude cross-check (P8B2-01) did not run for the "
            "nozzle wall: the motor's throat gas-side coefficients are built "
            "with the chamber material's reference wall temperature, the "
            "mesh is solved with the nozzle material, and the motor "
            "publishes no throat coefficient for that material (Bartz sigma "
            "depends on wall temperature). The tolerance was not widened; a "
            "positive verdict is withheld, an exceedance is kept "
            "(V301/FIZIK-2, NK-12).")
    if nedenler:
        for bayrak in ("exceeds_allowable", "exceeds_melting"):
            if sinir.get(bayrak) is False:
                guncel[bayrak] = None
    return guncel


#: V306/HİBRİT-SAYI (M-HIBRIT-21) — uzlaştırma bloğunun İSTASYON alanları.
#: ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-sayi/olcum/termal_once.json, tur
#: L2): "denge (t→∞) 3297 K ⟷ geçici tepe 3317 K, fark −20 K" — geçici tepe
#: dengeyi aşıyor gibi okunuyordu. Kök SAYISAL DEĞİL, FİZİKSEL ve İSTASYON
#: farkı: denge zinciri BOĞAZ cidarıdır (z = 52,4 mm, dış yüz doğal taşınım),
#: FEA tepesi iç yüzeyin en sıcak noktasıdır ve konverjan girişte (z = 0,
#: M 0,07) durur; orada gazın geri kazanım sıcaklığı 3316,8 K, boğazdakinden
#: yüksektir (T_aw M → 0'da durma sıcaklığına yaklaşır). Adyabatik dış yüzlü
#: geçici çözüm kendi istasyonunun geri kazanım sıcaklığını AŞMIYOR (3316,6 <
#: 3316,8 K). Blok artık iki sayının hangi istasyona ait olduğunu ve
#: tepenin kendi istasyonundaki üst sınırını yayımlar; panel nedeni yazar.
THERMAL_PATHS_STATION_BASIS = (
    'equilibrium_K is the THROAT wall of the motor equilibrium chain; '
    'fea_peak_K is the hottest inner-surface node of the transient FEA, at '
    'fea_peak_x_mm on the same axis (convergent inlet = 0). With an '
    'adiabatic outer surface the transient wall approaches the local gas '
    'recovery temperature from below, so fea_peak_local_recovery_K bounds '
    'the transient peak at its own station; a transient peak above the '
    'throat equilibrium means the peak sits at a station whose recovery '
    'temperature is higher than at the throat (lower Mach number), not '
    'that the transient overshoots its own equilibrium.')


def _uzlastirma_istasyonlari(inputs: dict, inner_surface: dict) -> dict:
    """Uzlaştırma bloğunun istasyon künyesi (FEA yarısı; tek yer).

    Sayılar köprünün KENDİ girdilerinden: profil ekseni ``h_x_m``, geri
    kazanım sıcaklığı ``t_recovery_K`` (çözücüye giden sınır koşulu), kontur
    (boğaz = en küçük yarıçap) ve yayımlanan iç yüzey tepesi. Tepe profilin
    dışında kalırsa (kamara silindiri dahil ağ) yerel sınır ``None``.
    """
    out = {"equilibrium_station": "throat",
           "equilibrium_station_x_mm": None,
           "fea_peak_x_mm": None,
           "fea_peak_local_recovery_K": None,
           "fea_peak_within_local_recovery": None,
           "station_basis": THERMAL_PATHS_STATION_BASIS}
    try:
        x_m = np.asarray(inputs["h_x_m"], dtype=float)
        t_rec = np.asarray(inputs["t_recovery_K"], dtype=float)
        kontur = np.asarray(inputs["contour"], dtype=float)
        z_tepe = float(inner_surface["peak_z_m"])
        T_tepe = float(inner_surface["peak_T_K"])
    except (KeyError, TypeError, ValueError):
        return out
    out["equilibrium_station_x_mm"] = 1000.0 * float(
        kontur[int(np.argmin(kontur[:, 1])), 0])
    out["fea_peak_x_mm"] = 1000.0 * z_tepe
    if x_m.size >= 2 and float(x_m[0]) <= z_tepe <= float(x_m[-1]):
        yerel = float(np.interp(z_tepe, x_m, t_rec))
        out["fea_peak_local_recovery_K"] = yerel
        out["fea_peak_within_local_recovery"] = bool(T_tepe <= yerel)
    return out


def run_thermal_from_motor(motor_results: dict,
                           axial_profile: Optional[dict] = None,
                           ambient_temperature_K: Optional[float] = None,
                           outer_ambient: Optional[dict] = None,
                           include_chamber: bool = False,
                           n_axial: int = DEFAULT_N_AXIAL0,
                           n_radial: int = DEFAULT_ELEMS_THROUGH_WALL,
                           offset_mode: str = "normal",
                           dt_tol: Optional[float] = None,
                           n_steps0: Optional[int] = None,
                           max_halvings: Optional[int] = None,
                           n_spatial_levels: Optional[int] = None,
                           history_budget_values: Optional[int] = None
                           ) -> dict:
    """Motor sonucundan uçtan uca GEÇİCİ TERMAL FEA koşusu (D2 bağlantısı).

    ÖH D37 A2-1 termal (F-02): çözücü üç seviyeli uzamsal merdiven koşar ve
    ``SPATIAL_PUBLISH_LEVEL`` seviyesinin çözümünü yayımlar; bu fonksiyonun
    döndürdüğü ``mesh``/``T_final_K``/``inner_surface`` YAYIMLANAN
    seviyeye aittir (istenen n_axial×n_radial değil — ``meta.yayimlanan_
    mesh`` ve ``spatial_convergence`` bunu adıyla yazar).
    ``n_spatial_levels`` (≥ 3) ve ``history_budget_values`` çözücüye
    geçirilir; None → çözücü varsayılanları.

    Zincir: girdi çıkarımı (``extract_thermal_inputs``) → mesh
    (``mesh_axisym.build_wall_mesh``) → sınır koşulları → D2
    ``thermal_axisym.solve_transient_auto`` (zaman adımını kendi seçer ve
    beyan eder).

    Sınır koşulları:
      * iç yüzey — ``ConvectionBC``: h(z) ve T_recovery(z) çağıranın verdiği
        Bartz profilinden, kenar orta noktalarında lineer enterpolasyonla.
      * dış yüzey — ``outer_ambient`` verilmemişse ``AdiabaticBC``. Bu bir
        uydurma sayı değil, ısı kaçışını sıfır sayan AÇIK model seçimidir:
        tepe cidar sıcaklığı için üst sınır (konservatif) verir ve beyan
        edilir. ``{'h_W_m2K', 'T_ambient_K', 'emissivity'}`` verilirse
        ``AmbientBC`` (doğal taşınım + lineerleştirilmiş ışıma) kurulur.
      * uç kesitler — adyabatik (D2'nin doğal sınır koşulu).

    ``ambient_temperature_K`` ZORUNLUDUR: başlangıç koşulu tekdüze ortam
    sıcaklığıdır ve bunu HİÇBİR motor çözücüsü yayımlamaz; verilmezse
    NOT_MODELLED döner (varsayılan oda sıcaklığı uydurulmaz).

    Dönüşler:
      * girdi eksik → ``extract_thermal_inputs``in redli sonucu,
      * D2 modülü yok → ``NOT_AVAILABLE`` + açıklayıcı neden,
      * D2 modülü var ama API eksik → ``INPUTS_READY`` (çözücü çağrılmaz),
      * ortam girdisi eksik → ``NOT_MODELLED`` + eksik alan adı,
      * hepsi tamam → ``ok`` + sıcaklık alanı, tepe cidar sıcaklığı geçmişi,
        enerji bütçesi, zaman adımı beyanı ve NOT_MODELLED listesi.

    Hiçbir dalda uydurma sıcaklık/ısı akısı alanı üretilmez.
    """
    inputs = extract_thermal_inputs(motor_results,
                                    axial_profile=axial_profile,
                                    include_chamber=include_chamber)
    if inputs["status"] != BRIDGE_STATUS_OK:
        return inputs

    try:
        ta = importlib.import_module("hrma.fea.thermal_axisym")
    except ImportError as exc:
        return {
            "status": BRIDGE_STATUS_NOT_AVAILABLE,
            "engine_layout": inputs["engine_layout"],
            "reason": (
                "hrma.fea.thermal_axisym could not be imported (the D2 "
                "transient heat conduction solver). The bridge extracted "
                "the inputs but the solver cannot be called. Import error: "
                f"{exc}"),
            "warning": _warning(WARN_THERMAL_SOLVER_UNAVAILABLE),
            "inputs": inputs,
        }

    eksik_api = [ad for ad in _THERMAL_SOLVER_API if not hasattr(ta, ad)]
    if eksik_api:
        return {
            "status": BRIDGE_STATUS_INPUTS_READY,
            "engine_layout": inputs["engine_layout"],
            "reason": (
                "hrma.fea.thermal_axisym exists but the API that the "
                "bridge expects is missing: " + ", ".join(eksik_api) + ". The inputs are ready; the "
                                                   "solver was NOT CALLED — no "
                                                   "call is made without knowing "
                                                   "the API and no fake thermal "
                                                   "field is produced."),
            "missing_api": eksik_api,
            "warning": _warning(WARN_THERMAL_SOLVER_UNAVAILABLE),
            "inputs": inputs,
        }

    # --- Ortam (çözüm) girdileri: motor yayımlamaz, çağıran verir ---------
    T0 = _finite_positive(ambient_temperature_K)
    if T0 is None:
        return {
            "status": BRIDGE_STATUS_NOT_MODELLED,
            "engine_layout": inputs["engine_layout"],
            "missing": ["ambient_temperature_K"],
            "reason": (
                "The initial condition is the uniform AMBIENT TEMPERATURE "
                "and no motor solver publishes this value (code scanned). "
                "The caller must supply ambient_temperature_K [K]; the "
                "solver is not shown as 'working' by assuming a default "
                "room temperature."),
            "warning": _warning(WARN_INPUTS_MISSING,
                                missing="ambient_temperature_K"),
            "inputs": inputs,
        }

    if outer_ambient is None:
        outer_bc = ta.AdiabaticBC()
        dis_beyan = (
            "ADIABATIC — the caller supplied no outer ambient data. No "
            "default convection coefficient/ambient temperature was put "
            "in; heat loss was taken as zero. This is a CONSERVATIVE upper "
            "bound: the real outer surface loses heat, so the peak wall "
            "temperature is lower than in this run. For the real outer "
            "condition supply outer_ambient {'h_W_m2K', 'T_ambient_K', "
            "'emissivity'}.")
    else:
        if not isinstance(outer_ambient, dict):
            outer_ambient = {}
        h_out = _finite_nonnegative(outer_ambient.get("h_W_m2K"))
        T_out = _finite_positive(outer_ambient.get("T_ambient_K"))
        eps = _finite_nonnegative(outer_ambient.get("emissivity", 0.0))
        eksik_dis = []
        if h_out is None:
            eksik_dis.append("outer_ambient.h_W_m2K")
        if T_out is None:
            eksik_dis.append("outer_ambient.T_ambient_K")
        if eps is None or eps > 1.0:
            eksik_dis.append("outer_ambient.emissivity ([0, 1])")
        if eksik_dis:
            return {
                "status": BRIDGE_STATUS_NOT_MODELLED,
                "engine_layout": inputs["engine_layout"],
                "missing": eksik_dis,
                "reason": ("outer_ambient was supplied but its fields are "
                           "not valid; missing/invalid: " + ", ".join(eksik_dis)
                           + (". A missing field is not filled with a "
                              "default.")),
                "warning": _warning(WARN_INPUTS_MISSING,
                                    missing=", ".join(eksik_dis)),
                "inputs": inputs,
            }
        outer_bc = ta.AmbientBC(h=h_out, T_ambient=T_out, emissivity=eps)
        dis_beyan = (
            "outer ambient supplied by the caller: natural convection h = "
            f"{h_out:g} W/(m²K), T_amb = {T_out:g} K, emissivity ε = {eps:g} (radiation is "
            "linearised inside D2, its error is in the D2 meta)")

    # --- Mesh + sınır koşulları + çözüm -----------------------------------
    mesh = build_wall_mesh(inputs["contour"], _cozum_eti(inputs),
                           int(n_axial), int(n_radial),
                           offset_mode=inputs["offset_mode"] or offset_mode)

    tm = inputs["thermal_material"]
    material = ta.ThermalMaterial(
        rho=tm["density_kg_m3"],
        cp=tm["specific_heat_J_kgK"],
        k=tm["thermal_conductivity_W_mK"],
        name=inputs["material_key"],
    )

    x_m = inputs["h_x_m"]
    h_g = inputs["h_g_W_m2K"]
    t_rec = inputs["t_recovery_K"]
    # P8B1-11: h(z)'nin KAYNAĞI çözücüye ADIYLA bildirilir; çözücü bir
    # korelasyon adı varsaymaz. Beyan köprünün kendi künyesinden türetilir
    # (extract_thermal_inputs → _basis['h_profili']['kaynak'] + çağıranın
    # profil künyesi), böylece "Bartz" adı ancak GERÇEKTEN Bartz profili
    # geldiyse görünür.
    _h_kunye = _nested_get(inputs, ("_basis", "h_profili")) or {}
    _profil_kunyesi = _h_kunye.get("profil_kunyesi") or {}
    _h_model = (_profil_kunyesi.get("correlation")
                or _profil_kunyesi.get("model")
                or _profil_kunyesi.get("_source"))
    _h_basis = (
        "h(z) from the axial_profile output of the caller ("
        + str(_h_kunye.get("kaynak", "no source declaration")) + ")"
        + ("; correlation declaration: " + str(_h_model) if _h_model else
           "; the profile record has NO correlation NAME — the solver does "
           "not assume a model name")
        + "; interpolation: " + str(_h_kunye.get("ara_deger", "no declaration"))
    )
    inner_bc = ta.ConvectionBC(
        h=lambda z, _x=x_m, _h=h_g: np.interp(z, _x, _h),
        T_inf=lambda z, _x=x_m, _t=t_rec: np.interp(z, _x, _t),
        h_basis=_h_basis,
    )

    # P8B1-10: mesh'i kuran katman BURASIDIR, o yüzden uzamsal inceltmeyi
    # de burası sağlar. Çözücü konturu bilmez; refiner olmadan uzamsal
    # eksen ölçülemez ve "denetlenmedi" diye beyan edilirdi.
    def _mesh_refiner(na, nr, _k=inputs["contour"], _t=_cozum_eti(inputs),
                      _o=inputs["offset_mode"] or offset_mode):
        return build_wall_mesh(_k, _t, int(na), int(nr), offset_mode=_o)

    res = ta.solve_transient_auto(
        mesh, material,
        t_end=inputs["burn_time_s"],
        inner_bc=inner_bc,
        outer_bc=outer_bc,
        T_initial=T0,
        tol=ta.DEFAULT_DT_TOL if dt_tol is None else float(dt_tol),
        n_steps0=ta.DEFAULT_N_STEPS0 if n_steps0 is None else int(n_steps0),
        max_halvings=(ta.DEFAULT_MAX_DT_HALVINGS if max_halvings is None
                      else int(max_halvings)),
        mesh_refiner=_mesh_refiner,
        spatial_tol=getattr(ta, "DEFAULT_SPATIAL_TOL", 0.01),
        **({"n_spatial_levels": int(n_spatial_levels)}
           if n_spatial_levels is not None else {}),
        **({"history_budget_values": history_budget_values}
           if history_budget_values is not None else {}),
    )
    # F-02: yayımlanan seviye istenen mesh'ten farklı olabilir; bundan
    # sonraki her okuma (iç yüzey, mesh bloğu) YAYIMLANAN mesh'tendir.
    istenen_mesh = mesh
    mesh = getattr(res, "published_mesh", None) or mesh
    uzamsal = res.meta.get("uzamsal_yakinsama") or {}

    # --- İç (gaz tarafı) yüzey özeti — çözücü çıktısından türetilir -------
    ic_dugumler = mesh.inner_nodes
    T_ic = res.T_final[ic_dugumler]
    z_ic = mesh.nodes[ic_dugumler, 0]
    i_ic = int(np.argmax(T_ic))
    inner_surface = {
        "_basis": ("temperature of the inner surface nodes (j = 0) at the "
                   "LAST instant; read from the solver field, no extra "
                   "calculation was made"),
        "node_ids": ic_dugumler,
        "z_m": z_ic,
        "T_final_K": T_ic,
        "peak_T_K": float(T_ic[i_ic]),
        "peak_z_m": float(z_ic[i_ic]),
    }

    # --- Malzeme sıcaklık sınırı: D2 bunu bilerek çağırana bırakır --------
    uyarilar = []
    sinir = {
        "_basis": ("limits read from the materials_db record; the D2 "
                   "solver does not model phase change and EXPLICITLY "
                   "leaves the limit check to the calling layer "
                   "(thermal_axisym meta.not_modelled). The comparison "
                   "uses the peak temperature of the whole field. If the "
                   "record carries more than one limit field the STRICTEST "
                   "is chosen and the skipped ones stand below with their "
                   "name and value (P8B2-03)."),
        "allowable_temperature_K": tm.get("allowable_temperature_K"),
        "allowable_temperature_alani": tm.get("allowable_temperature_alani"),
        "allowable_temperature_adaylari_K": tm.get(
            "allowable_temperature_adaylari_K"),
        "allowable_temperature_kaynagi": tm.get(
            "allowable_temperature_kaynagi"),
        "melting_point_K": tm.get("melting_point_K"),
        "service_temperature_K": tm.get("service_temperature_K"),
        # F-01/M2: hükmün dayandığı merdiven (tek fonksiyon).
        "temperature_limits": tm.get("temperature_limits"),
        "peak_wall_T_K": float(res.peak_wall_T),
        "exceeds_allowable": None,
        "exceeds_melting": None,
    }
    allow = tm.get("allowable_temperature_K")
    melt = tm.get("melting_point_K")
    if allow is not None:
        sinir["exceeds_allowable"] = bool(res.peak_wall_T > allow)
    if melt is not None:
        sinir["exceeds_melting"] = bool(res.peak_wall_T > melt)
    if sinir["exceeds_allowable"] or sinir["exceeds_melting"]:
        uyarilar.append(_warning(
            WARN_THERMAL_WALL_OVER_ALLOWABLE,
            material=inputs["material_key"],
            peak_wall_T_K=round(float(res.peak_wall_T), 1),
            allowable_K=allow,
            melting_K=melt))
    sinir.update(_olumlu_hukum_kapisi(
        sinir, uzamsal, res.meta.get("zaman_adimi"), axial_profile,
        hg_kapi=((inputs.get("_basis") or {}).get("h_profili")
                 or {}).get("makulluk_kapisi")))

    meta = {
        "_source": "hrma.fea.bridge.run_thermal_from_motor",
        "_basis": ("motor result + axial profile and ambient condition "
                   "supplied by the caller → input extraction ('girdiler' "
                   "below) → hrma.fea.mesh_axisym.build_wall_mesh → "
                   "hrma.fea.thermal_axisym.solve_transient_auto"),
        "girdiler": inputs["_basis"],
        "cozucu": res.meta,
        "sinir_kosullari_koprusu": {
            "ic_yuzey": ("ConvectionBC — h(z) and T_recovery(z) from the "
                         "Bartz profile supplied by the caller (linear "
                         "interpolation at the edge midpoint)"),
            "dis_yuzey": dis_beyan,
            "baslangic_kosulu": (f"uniform T = {T0:g} K (ambient temperature "
                                 "supplied by the caller; the motor does "
                                 "not publish it)"),
            "zaman_penceresi": (f"t ∈ [0, {inputs['burn_time_s']:g}] s "
                                "(results['burn_time'])"),
        },
        "mesh_politikasi": {
            # F-02: yayımlanan mesh + istenen mesh + merdiven hükmü. Eski
            # beyan ("MESH yakınsaması otomatik DENETLENMEZ") BAYATTI —
            # çözücü P8B1-10'dan beri tek inceltme ölçüyor, köprü inkâr
            # ediyordu (fizik planı F-02 (a)); artık beyan çözücünün
            # kendi hükmünden türetilir, ikinci kez yazılmaz.
            # Denetçi 3. tur Ş4: bu beyan çözücünün uzamsal beyanını
            # GÖMÜYORDU; panel künyesi aynı paragrafı spatial.declaration
            # satırında ikinci kez basıyordu (ölçüldü sart3/kare). Beyanın
            # TEK yeri artık spatial_convergence.declaration (=
            # meta.cozucu.uzamsal_yakinsama.beyan); burada yalnız hüküm
            # kodu ve o yere gönderme durur (metin yaprağı; sayı değişmez).
            "n_axial": int(mesh.n_axial),
            "n_radial": int(mesh.n_radial),
            "n_elems": int(mesh.n_elems),
            "istenen_mesh": {"n_axial": int(istenen_mesh.n_axial),
                             "n_radial": int(istenen_mesh.n_radial),
                             "n_elems": int(istenen_mesh.n_elems)},
            "yayimlanan_seviye": uzamsal.get("yayimlanan_seviye"),
            "hukum": uzamsal.get("hukum"),
            "beyan": (
                "on the thermal path MESH convergence is MEASURED with a "
                "three-level spatial ladder + Celik 2008 GCI "
                "(thermal_axisym._uzamsal_yakinsama; F-02/OH-DK-08). The "
                f"published field is that of the level {mesh.n_axial}×{mesh.n_radial} (requested "
                f"{istenen_mesh.n_axial}×{istenen_mesh.n_radial}); verdict code: {uzamsal.get('hukum') or 'none'} — "
                + ("the reason, the levels and the remaining error "
                   "estimate are in the spatial declaration of the solver "
                   "(meta.cozucu.uzamsal_yakinsama.beyan = "
                   "spatial_convergence.declaration; one place, not "
                   "repeated here)"
                   if uzamsal.get("beyan") else
                   "the solver published no spatial declaration")),
        },
        "not_modelled": [
            ("thermal stress / structural coupling — this run is a "
             "TEMPERATURE FIELD; stress and strength derating caused by "
             "temperature are not connected to the D1 structural run"),
            ("chamber cylinder — the gas-side h(z) is defined only on the "
             "nozzle contour; the thermal domain is the region where the "
             "profile is defined"
             if not include_chamber else
             ("the chamber cylinder was requested; the profile must cover "
              "that region too")),
            ("change of ρ, c_p, k with temperature — the room-temperature "
             "record of materials_db was taken as constant"),
        ] + ([("mesh (spatial) convergence — ladder verdict: "
               + str(uzamsal.get("hukum")) + " (" + str(uzamsal.get("neden"))
               + ")")]
             if uzamsal.get("hukum") != "converged" else [])
        + list(res.meta.get("not_modelled", [])),
    }

    # --- F-02: uzamsal yakınsama bloğu (İngilizce sözleşme; faz-c/K3b okur) --
    _sev = uzamsal.get("seviyeler") or []
    _gci = uzamsal.get("gci") or {}
    spatial_convergence = {
        "checked": bool(uzamsal.get("denetlendi")),
        "verdict": uzamsal.get("hukum"),
        # ``reason`` çözücünün Türkçe künye metnidir (makine okumaz);
        # ekranlar ``reason_code``u kendi dillerinde kurar (denetçi Ş4).
        "reason": uzamsal.get("neden"),
        "reason_code": SPATIAL_REASON_CODES.get(uzamsal.get("neden_kodu")),
        "converged": uzamsal.get("converged"),
        "qoi": "peak_wall_T_K - ambient_temperature_K (temperature rise)",
        "levels": [{
            "level": sv.get("seviye"), "n_axial": sv.get("n_axial"),
            "n_radial": sv.get("n_radial"), "n_elems": sv.get("n_elems"),
            "n_nodes": sv.get("n_nodes"), "peak_wall_T_K": sv.get("peak_wall_T"),
            "delta_T_peak_K": sv.get("delta_T_peak"), "dU_J": sv.get("dU_J"),
            "published": bool(sv.get("yayimlandi")),
            "residual_error_estimate_K": sv.get("kalan_hata_kestirimi_K"),
            "wall_time_s": sv.get("sure_s"),
        } for sv in _sev],
        "refinement_ratio": 2.0,
        "observed_order_p": uzamsal.get("p"),
        "p_min_asymptotic": uzamsal.get("p_min_asimptotik"),
        "gci_fine_pct": (100.0 * uzamsal["GCI_fine21"]
                         if uzamsal.get("GCI_fine21") is not None else None),
        "gci_tolerance_pct": (100.0 * float(uzamsal["tol"])
                              if uzamsal.get("tol") is not None else None),
        "gci_status": _gci.get("status"),
        # Salınımlı merdiven: yarı genişlik x 1,25 (Stern ve ark. 2001)
        "oscillation_uncertainty_pct": (
            100.0 * uzamsal["salinim_belirsizligi"]
            if uzamsal.get("salinim_belirsizligi") is not None else None),
        "richardson_extrapolated_peak_K": uzamsal.get("peak_wall_T_ext_K"),
        # Denetçi Ş7: dışdeğer ve levels[].residual_error_estimate_K sayıları
        # AYNEN; güvenilirlikleri bayrakla (sayı değişmez).
        "richardson_reliable": uzamsal.get("richardson_guvenilir"),
        "richardson_reliability_basis": (
            "true only when the ladder is monotonic and the observed order "
            "p >= p_min_asymptotic; false means the extrapolation and the "
            "residual error estimates are computed from a pre-asymptotic "
            "ladder and are a direction indicator only, NOT an error bound; "
            "null means no extrapolation exists (non-monotonic ladder or "
            "fewer than three levels)"),
        "secondary_qoi_dU": ({"status": uzamsal["gci_dU"].get("status"),
                              "p": uzamsal["gci_dU"].get("p"),
                              "gci_fine_pct": (
                                  100.0 * uzamsal["gci_dU"]["GCI_fine21"]
                                  if uzamsal["gci_dU"].get("gci_valid")
                                  else None)}
                             if uzamsal.get("gci_dU") else None),
        "published_level": uzamsal.get("yayimlanan_seviye"),
        "publish_policy": uzamsal.get("yayimlanan_seviye_politikasi"),
        "refinement_error": uzamsal.get("inceltme_hatasi"),
        "declaration": uzamsal.get("beyan"),
        "_basis": ("three-level spatial ladder (requested mesh, 2x, 4x; r = "
                   "2) solved on the same time grid; Celik et al. 2008 GCI "
                   "from hrma.utils.gci (signed observed order, Fs = 1.25) on "
                   "the peak wall temperature RISE; verdict rule locked "
                   "before the runs (docs/scofield/raw/OH/A2/termal/a1/"
                   "olcut_kulvar.json K1): converged only if monotonic, "
                   "p >= p_min_asymptotic and GCI_fine <= tolerance. An "
                   "oscillatory ladder (sign change with shrinking "
                   "differences) is converged when 1.25 x half its range is "
                   "within the same tolerance (Stern et al. 2001, J. Fluids "
                   "Eng. 123(4):793-802); it has no order and no GCI. The "
                   "published field is the solution of published_level."),
    }

    # --- F-01: iki termal yol uzlaştırma bloğu (FEA yarısı) ----------------
    from hrma.analysis.heat_transfer_analysis import (
        thermal_paths_reconciliation)
    _eq_yollari = (
        ("heat_transfer_analysis", "wall_analysis", "max_temperature"),
        ("heat_transfer_analysis", "gas_side_analysis",
         "estimated_wall_temperature"),
    )
    _eq_K = None
    _eq_kaynak = None
    for _yol in _eq_yollari:
        _v = _finite_positive(_nested_get(motor_results, _yol))
        if _v is not None:
            _eq_K, _eq_kaynak = _v, ".".join(_yol)
            break
    reconciliation = thermal_paths_reconciliation(
        equilibrium_K=_eq_K, fea_peak_K=float(res.peak_wall_T),
        fea_time_s=float(res.peak_time_s), burn_time_s=inputs["burn_time_s"],
        mat_props=None, fea_status="ok",
        equilibrium_source=(
            f"motor_results.{_eq_kaynak} (equilibrium chain of the motor "
            "run)" if _eq_kaynak else
            "motor_results carries no equilibrium wall temperature ("
            + " / ".join(".".join(y) for y in _eq_yollari) + ")"),
        fea_source=("this run: hrma.fea.bridge.run_thermal_from_motor -> "
                    "solve_transient_auto; peak at "
                    f"t = {float(res.peak_time_s):g} s, published level "
                    f"{mesh.n_axial}x{mesh.n_radial}"))
    reconciliation["threshold_ladder"] = (
        {k: (tm.get("temperature_limits") or {}).get(k)
         for k in ("allowable_K", "service_K", "melting_K")}
        if tm.get("temperature_limits") else None)
    reconciliation.update(_uzlastirma_istasyonlari(inputs, inner_surface))
    if _eq_kaynak:
        out_consumed_eq = [{"path": _eq_kaynak, "purpose": "equilibrium wall "
                            "temperature (reconciliation only)", "unit": "K",
                            "consumer": "thermal_paths_reconciliation"}]
    else:
        out_consumed_eq = []

    return {
        "status": BRIDGE_STATUS_OK,
        "engine_layout": inputs["engine_layout"],
        "inputs": inputs,
        "mesh": {
            "nodes": mesh.nodes,
            "elems": mesh.elems,
            "node_index_grid": mesh.node_index_grid,
            "n_nodes": mesh.n_nodes,
            "n_elems": mesh.n_elems,
            "n_axial": mesh.n_axial,
            "n_radial": mesh.n_radial,
            "meta": mesh.meta,
        },
        "ambient_temperature_K": T0,
        "times_s": res.times,
        "T_final_K": res.T_final,
        "peak_wall_T_history_K": res.peak_wall_T_history,
        "peak_wall_T_K": float(res.peak_wall_T),
        "peak_time_s": float(res.peak_time_s),
        "peak_node": int(res.peak_node),
        "inner_surface": inner_surface,
        "energy": res.energy,
        "time_step": res.meta.get("zaman_adimi"),
        "material_limits": sinir,
        "spatial_convergence": spatial_convergence,      # F-02
        "thermal_paths_reconciliation": reconciliation,  # F-01
        "consumed_paths": (list(inputs.get("consumed_paths") or [])
                           + out_consumed_eq),           # B2-CP
        "warnings": uyarilar,
        "result": res,          # ThermalResult — yayımlanan seviyenin sonucu
        "mesh_object": mesh,    # AxisymMesh — yayımlanan seviye
        "requested_mesh_object": istenen_mesh,
        "meta": meta,
    }


# ===========================================================================
# V2.7 Aşama C — Katı yakıt tanesi kesiti düzlemsel FEA köprüsü
# ---------------------------------------------------------------------------
# Kamara/lüle cidarı eksenel simetriktir ve yukarıdaki yapısal/termal yol onu
# görür; ama tane kesitleri (star/finocyl/slotted) eksenel simetrik DEĞİLDİR
# (docs/mimari/yol-haritasi.md §5). Bu bölüm, kesit geometrisini MOTORUN
# KENDİ fonksiyonlarından alır (geometri yeniden türetilmez — tek kaynak
# solid_rocket_engine port poligon üreticileridir), tane mekaniğini
# SOLID_GRAIN_MECHANICS kaydından okur ve planar_grain çözücüsünü sürer.
# ===========================================================================

#: Düzlemsel tane FEA'sının desteklediği kesitler. wagon_wheel ayrık delikli
#: olduğu için orijine göre yıldız-şekilli DEĞİLDİR (r(θ) tek değerli
#: değil), end_burner'da merkez port yoktur — ikisi de beyanla reddedilir.
PLANAR_GRAIN_SUPPORTED_TYPES = ("bates", "star", "finocyl", "slotted")

#: Bates halkası eksenel simetriktir; dilim genişliği sonuca etki etmez.
#: Yine de dilim çözülür (tam halka gereksiz yere pahalı) ve seçim beyan
#: edilir. 8 = tekillik kapılarından uzak, makul en-boy oranlı dilim.
PLANAR_GRAIN_BATES_SYMMETRY = 8

#: Motor arayüzünün kesit geometrisi alan adları (engine overrides
#: sözlüğünün KENDİ anahtarları — çeviri katmanı yok; birimler arayüzle
#: aynı: sayılar mm, adetler tam sayı, oran birimsiz).
PLANAR_GRAIN_GEOMETRY_KEYS = (
    "star_points", "star_radius",
    "fin_count", "fin_width", "fin_length", "finned_length_fraction",
    "slot_count", "slot_width", "slot_depth",
)


#: NR-16 (V306/TANE): tane ısıl yükünü belirleyen motor girdileri — motor
#: arayüzünün KENDİ override anahtarları (çeviri katmanı yok). Değerleri
#: motorun kendi okuyucusu doğrular (``_grain_support`` /
#: ``_override_val('ambient_temp', ...)``); reddedilen değer sessizce
#: varsayılana düşmez, ``PlanarGrainInputRejected`` ile uca 422 olarak çıkar.
PLANAR_GRAIN_LOAD_KEYS = ("grain_support", "ambient_temp")


class PlanarGrainInputRejected(ValueError):
    """Motorun reddettiği yük girdisi (NR-16) — ``kayitlar`` motorun
    ``rejected_inputs`` biçimindedir; uç bunu /calculate_solid ile aynı
    adlı 422 gövdesine çevirir."""

    def __init__(self, kayitlar):
        self.kayitlar = list(kayitlar)
        alanlar = ", ".join(str(k.get("field")) for k in self.kayitlar)
        super().__init__(f"planar grain load input rejected: {alanlar}")


def _kapasite_hukmu_en(kayit):
    """Çözücünün ``kapasite_hukmu`` kaydı → uç sözleşmesi (İngilizce alan)."""
    if not isinstance(kayit, dict):
        return None
    return {
        "status": ("exceeded" if kayit.get("durum") == "asiliyor"
                   else "undetermined"),
        "load_fraction_at_capability": kayit.get("yuk_orani_kapasitede"),
        "peak_strain_at_capability": kayit.get("kapasitedeki_maks_gerinim"),
        "small_strain_limit": kayit.get("hukum_esigi"),
        "_basis": (
            "the strain margin number is withheld above the small-strain "
            "limit; the verdict is still drawn when the linear solution "
            "reaches the strain capability at a load fraction where the "
            "peak bore strain is within the small-strain limit (strain is "
            "proportional to load in a linear solve)."),
    }


def _planar_grain_reject(grain_type, reason, code, **params):
    """Beyanlı red — uydurma alan içermeyen NOT_MODELLED paketi."""
    return {
        "status": BRIDGE_STATUS_NOT_MODELLED,
        "grain_type": grain_type,
        "missing": [],
        "reason": reason,
        "warning": _warning(code, grain_type=grain_type, **params),
    }


def run_planar_grain_fea(grain_type,
                         propellant_type,
                         outer_diameter_mm,
                         core_diameter_mm,
                         chamber_pressure_bar,
                         grain_length_mm=None,
                         geometry_overrides=None,
                         outer_bc="bonded_rigid",
                         tol=DEFAULT_REFINE_TOL,
                         n_theta0=None,
                         n_radial0=DEFAULT_ELEMS_THROUGH_WALL,
                         max_rounds=DEFAULT_MAX_REFINE_ROUNDS,
                         grain_support=None,
                         ambient_temp=None,
                         case_radial_expansion_mm=None) -> dict:
    """Tane kesiti için uçtan uca 2B düzlemsel FEA koşusu (V2.7 Aşama C).

    ``case_radial_expansion_mm`` (V306/KATI-MODEL, M-KATI-16): kasanın oda
    basıncı altındaki radyal genişlemesi [mm]; verilirse "bonded_rigid" dış
    yüzeye ÖNGÖRÜLEN radyal yer değiştirme olarak uygulanır (motorun
    analitik bloğunun ``case_radial_expansion_mm`` sınır koşuluyla AYNI
    sayı). Verilmezse kasa rijit tutulur ve ``loads`` bunu söyler.

    Zincir: SolidRocketEngine kurulumu (kesit parametre çözümü + kırpma +
    varsayılan beyanı MOTORUN KENDİ koduyla) → port kesiti (motor poligon
    fonksiyonları) → mesh_planar (1/N simetri dilimi) → planar_grain
    (düzlem şekil değiştirme, B-bar) → yakınsama sürücüsü.

    Parametreler
    ------------
    grain_type : 'bates' | 'star' | 'finocyl' | 'slotted' (desteklenen);
        'wagon_wheel' / 'end_burner' beyanla reddedilir; tanınmayan tip
        motorun kendi ValueError'ını üretir.
    propellant_type : SOLID_GRAIN_MECHANICS anahtarı (motorun aile
        devralma/HTPB düşme kuralları AYNEN geçerli ve beyanlıdır).
    outer_diameter_mm / core_diameter_mm : tane dış çapı / port çapı [mm].
    chamber_pressure_bar : port yüzeyine uygulanan oda basıncı [bar].
    grain_length_mm : yalnız beyan içindir — düzlem şekil değiştirme kesiti
        tane boyundan bağımsızdır; verilmezse motor varsayılanı kullanılır
        ve kesit sonucunu ETKİLEMEZ.
    geometry_overrides : arayüz alan adlarıyla kesit parametreleri
        (PLANAR_GRAIN_GEOMETRY_KEYS); aralık dışı değerleri motorun kendisi
        reddedip design_warnings ile beyan eder.
    outer_bc / tol / n_theta0 / n_radial0 / max_rounds : planar_grain
        çözücüsüne aynen geçer (merkezî varsayılanlar; sayı tekrarlanmaz).
    grain_support / ambient_temp : NR-16 — tane yerleşimi
        ('case_bonded' | 'cartridge_loaded') ve depolama/işletme sıcaklığı
        [K]. Motorun kendi girdileridir; ısıl yük
        ``engine._grain_thermal_load()`` ile analitik blokla AYNI kaynaktan
        kurulur. Verilmezse motorun varsayılanı (gövdeye yapıştırılmış,
        SOLID_THERMAL ortam sıcaklığı) kullanılır ve beyan edilir —
        /calculate_solid ile aynı.

    Dönüş: status='ok' paketi (mesh + alanlar + port gerinimi + yakınsama +
    beyan zinciri) ya da beyanlı NOT_MODELLED. Geçersiz sayısal girdi
    (negatif web, port >= dış çap, geçersiz basınç) ValueError fırlatır.
    """
    from hrma.engines.solid_rocket_engine import (
        GRAIN_PORT_SHAPE_UNRESOLVED,
        SHAPELY_AVAILABLE,
        SUPPORTED_GRAIN_TYPES,
        SolidRocketEngine,
    )
    from hrma.fea.planar_grain import (
        DEFAULT_N_THETA0,
        solve_grain_with_refinement,
    )

    grain_type = str(grain_type)
    if grain_type not in SUPPORTED_GRAIN_TYPES:
        raise ValueError(
            f"Unsupported grain type '{grain_type}'. Supported grain "
            f"types: {', '.join(SUPPORTED_GRAIN_TYPES)}.")
    if grain_type not in PLANAR_GRAIN_SUPPORTED_TYPES:
        nedenler = {
            "wagon_wheel": (
                "the wagon_wheel section consists of separate holes; the "
                "port boundary is NOT a single-valued r(θ) about the "
                "origin and the 1/N slice model cannot be built. Planar "
                "grain FEA is not modelled for this section — no other "
                "field is produced in its place."),
            "end_burner": (
                "a motor with an end_burner grain has no central port (end "
                "burning); the annular section model with internal "
                "pressure does not suit this type. Planar grain FEA is not "
                "modelled for this type."),
        }
        return _planar_grain_reject(
            grain_type,
            nedenler.get(grain_type,
                         f"'{grain_type}' is not supported in the planar grain FEA."),
            WARN_PLANAR_GRAIN_UNSUPPORTED)

    d_out = _finite_positive(outer_diameter_mm)
    d_core = _finite_positive(core_diameter_mm)
    p_bar = _finite_positive(chamber_pressure_bar)
    if d_out is None or d_core is None:
        raise ValueError("outer_diameter_mm and core_diameter_mm must be "
                         "finite and strictly positive.")
    if p_bar is None:
        raise ValueError("chamber_pressure_bar must be finite and strictly "
                         "positive.")
    if d_core >= d_out:
        raise ValueError(
            f"The port diameter ({d_core:g} mm) exceeds or equals the grain outer "
            f"diameter ({d_out:g} mm): the web is negative/zero, the geometry is "
            "not physical.")

    if grain_type != "bates" and not SHAPELY_AVAILABLE:
        return _planar_grain_reject(
            grain_type,
            "The ONLY source of the section polygon is the shapely-based "
            "port generators of the motor and shapely is not installed. "
            "The geometry is not derived again (single-source rule); "
            "install shapely or choose bates.",
            WARN_PLANAR_GRAIN_SHAPELY)

    overrides = {k: v for k, v in dict(geometry_overrides or {}).items()
                 if k in PLANAR_GRAIN_GEOMETRY_KEYS and v not in (None, "")}
    # NR-16: yük girdileri motorun kendi override anahtarlarıyla geçer.
    for _k, _v in (("grain_support", grain_support),
                   ("ambient_temp", ambient_temp)):
        if _v is not None and _v != "":
            overrides[_k] = _v
    l_mm = _finite_positive(grain_length_mm)
    ctor = dict(grain_type=grain_type, propellant_type=str(propellant_type),
                chamber_diameter=d_out, core_diameter=d_core,
                chamber_pressure=p_bar, overrides=overrides)
    if l_mm is not None:
        ctor["grain_length"] = l_mm
    engine = SolidRocketEngine(**ctor)

    # --- NR-16: ısıl yük — analitik blokla TEK kaynak ---------------------
    isil = engine._grain_thermal_load()
    _yuk_reddi = [k for k in (getattr(engine, "rejected_inputs", None) or [])
                  if isinstance(k, dict)
                  and k.get("field") in PLANAR_GRAIN_LOAD_KEYS]
    if _yuk_reddi:
        raise PlanarGrainInputRejected(_yuk_reddi)

    # --- Kesit geometrisi: motorun KENDİ fonksiyonlarından ----------------
    r_outer = engine.D_chamber / 2.0
    varsayilanlar, kirpilanlar = [], []
    if grain_type == "bates":
        r_inner = engine.D_core / 2.0
        n_sym = PLANAR_GRAIN_BATES_SYMMETRY
        geom_beyan = {
            "kaynak": "engine.D_core / 2 (circular port; no polygon needed)",
            "kesit": "ring (bates)",
            "simetri_dilimi": (
                f"1/{n_sym} — bates is axisymmetric, the slice width does not "
                "affect the result (PLANAR_GRAIN_BATES_SYMMETRY)"),
        }
    else:
        if grain_type == "star":
            n_sym, depth = engine._star_params()
            poly = engine._star_port_polygon()
            # --- P8B2-06 --------------------------------------------------
            # Eski ölçüt "anahtar ÇAĞIRANIN sözlüğünde var mı" idi, "motor
            # bu değeri KULLANDI mı" değil. Kullanıcı star_radius = 0,5 mm
            # isteyip 15,000 mm alıyor, gerinim payı 34,86 yerine 189,80
            # (5,45× iyimser) basılıyor ve beyan "hiçbir alan varsayılana
            # düşmedi, hiçbir alan kırpılmadı" diyordu. Kardeş dallar
            # (slotted/finocyl) listeleri MOTORDAN alıyor; star dalında
            # motorun böyle bir dönüşü yok, o yüzden gerçek AYNI MOTORDAN
            # ÖLÇÜLÜR: aynı geometri star anahtarları OLMADAN kurulur ve
            # motorun bu geometrideki varsayılanı okunur. Aralık sabitleri
            # KOPYALANMAZ (tek-kaynak kuralı) — karar gözlemle verilir.
            _probe_ctor = dict(ctor)
            _probe_ctor["overrides"] = {
                k: v for k, v in overrides.items()
                if k not in ("star_points", "star_radius")
                and k not in PLANAR_GRAIN_LOAD_KEYS}
            _probe = SolidRocketEngine(**_probe_ctor)
            n_def, depth_def = _probe._star_params()
            istenen_vs_kullanilan = {}

            def _star_hukum(anahtar, istenen, kullanilan, varsayilan,
                            birim, olcek):
                """İstenen ⟷ kullanılan karşılaştırması (motorun gerçeği)."""
                if anahtar not in overrides:
                    varsayilanlar.append(anahtar)
                    return
                try:
                    ist = float(istenen)
                except (TypeError, ValueError):
                    varsayilanlar.append(anahtar)
                    return
                istenen_vs_kullanilan[anahtar] = {
                    "istenen": ist,
                    "kullanilan": kullanilan * olcek,
                    "birim": birim,
                }
                if abs(kullanilan * olcek - ist) <= 1e-9 * max(abs(ist), 1.0):
                    return                      # motor istenen değeri kullandı
                if abs(kullanilan - varsayilan) <= 1e-12 * max(
                        abs(varsayilan), 1.0):
                    # Motor istenen değeri REDDEDİP varsayılanına düştü.
                    varsayilanlar.append(anahtar)
                    istenen_vs_kullanilan[anahtar]["hukum"] = (
                        "out of range — fell back to the motor default")
                else:
                    kirpilanlar.append(anahtar)
                    istenen_vs_kullanilan[anahtar]["hukum"] = (
                        "the motor clipped it at a physical limit")

            _star_hukum("star_points", overrides.get("star_points"),
                        float(n_sym), float(n_def), "point", 1.0)
            _star_hukum("star_radius", overrides.get("star_radius"),
                        depth, depth_def, "mm", 1000.0)
            geom_beyan = {
                "kaynak": ("engine._star_port_polygon() — zigzag star, "
                           "points at θ = 2πk/N (first point θ = 0 is a "
                           "mirror plane)"),
                "kesit": f"star ({n_sym} points, point depth {depth * 1000:.3f} mm — the value "
                         "the motor ACTUALLY used)",
                "simetri_dilimi": f"1/{n_sym} (number of points)",
                "istenen_vs_kullanilan": istenen_vs_kullanilan,
                "beyan_olcutu": (
                    "the varsayilan/kirpilan lists are produced by "
                    "comparing the value the motor USED with the requested "
                    "value (P8B2-06), not by asking whether the key is in "
                    "the record"),
            }
        elif grain_type == "slotted":
            n_sym, width, depth, varsayilanlar, kirpilanlar = \
                engine._slotted_params()
            poly = engine._slotted_port_polygon()
            geom_beyan = {
                "kaynak": ("engine._slotted_port_polygon() — central "
                           "circle ∪ radial slots, slot centres at θ = "
                           "2πk/N (first slot θ = 0 is a mirror plane)"),
                "kesit": (f"slotted ({n_sym} slots, width {width * 1000:.3f} mm, depth {depth * 1000:.3f} mm "
                          "— the values the motor solved)"),
                "simetri_dilimi": f"1/{n_sym} (number of slots)",
            }
        else:  # finocyl
            n_sym, width, depth, frac, varsayilanlar, kirpilanlar = \
                engine._finocyl_params()
            poly = engine._finocyl_port_polygon()
            geom_beyan = {
                "kaynak": ("engine._finocyl_port_polygon() — FINNED "
                           "section (the widest port, the section that "
                           "carries the stress concentration). A finocyl "
                           "has two sections along the axis; the plain "
                           "cylindrical part is a bates ring problem and "
                           "is NOT SOLVED in this run (declaration)."),
                "kesit": (f"finned part of the finocyl ({n_sym} fins, width {width * 1000:.3f} "
                          f"mm, depth {depth * 1000:.3f} mm, finned length fraction {frac:g})"),
                "simetri_dilimi": f"1/{n_sym} (number of fins)",
            }
        from hrma.fea.mesh_planar import port_radius_sampler_from_polygon
        r_inner = port_radius_sampler_from_polygon(
            np.asarray(poly.exterior.coords, dtype=float))

    # --- Tane mekaniği: SOLID_GRAIN_MECHANICS kaydından (motor kuralları) --
    mech = engine._grain_mechanics()
    material = Material(E=float(mech["elastic_modulus_pa"]),
                        nu=float(mech["poisson_ratio"]),
                        yield_strength=None,
                        name=str(propellant_type))
    strain_capability = float(mech["strain_capability"])

    eps_T = float(isil["free_thermal_strain"])
    # V306/KATI-MODEL (M-KATI-16): kasa esnemesi (m). Rijit kasa (0) eski
    # yolla bit-aynı.
    u_kasa_m = (0.0 if case_radial_expansion_mm is None
                else float(case_radial_expansion_mm) / 1000.0)
    if u_kasa_m != 0.0 and outer_bc != "bonded_rigid":
        raise ValueError("case_radial_expansion_mm is given only with the "
                         "'bonded_rigid' outer boundary condition")
    ref = solve_grain_with_refinement(
        r_inner, r_outer, material,
        bore_pressure_pa=p_bar * PA_PER_BAR,
        symmetry_fraction=int(n_sym),
        outer_bc=outer_bc,
        strain_capability=strain_capability,
        tol=tol,
        n_theta0=DEFAULT_N_THETA0 if n_theta0 is None else int(n_theta0),
        n_radial0=int(n_radial0),
        max_rounds=int(max_rounds),
        thermal_strain=eps_T,
        outer_radial_displacement=u_kasa_m,
    )
    res = ref.result

    # --- V306/KATI-KALAN (kalem 3, KATI-TANE DEVİR): OTURMAMIŞ KABUL
    # BÜYÜKLÜĞÜNDEN PAY SAYISI YAYIMLANMAZ ----------------------------------
    # ÖLÇÜLDÜ (kanıt kati-kalan/once.json, taban 78dbb287e; örnek KNDX
    # kartuş Ø75/32, 60 bar): star / finocyl (8 mm) / slotted (8 mm) port
    # gerinimi son inceltmede %35,7 / %27,1 / %24,5 değişiyor
    # (``convergence.acceptance.converged = false``, tolerans %1) ve uç yine
    # de pay SAYISINI yayımlıyordu (1,93 / 0,976 / 1,057; panel sarı, Merkez
    # "NOT EARNED"). Kök fiziksel: motorun port poligonu KESKİN köşelidir,
    # keskin iç köşede doğrusal elastik gerinimin sonlu değeri yoktur (köşe
    # tekilliği); tepe değer her turda büyür, yani son turun sayısı ağın
    # sayısıdır, tanenin değil. Gerçek değer köşe yuvarlatmasına bağlıdır
    # ve HRMA kesiti yuvarlatma taşımaz. Kural: kabul büyüklüğü oturmadıysa
    # pay sayısı null + adlı neden; aynı büyüklükten kurulan kapasite
    # hükmü de "aşılıyor" diyemez (belirlenemedi + aynı neden). Alanlar
    # (gerilme, gerinim haritası, yakınsama geçmişi) çözücünün gerçek
    # çıktısıdır ve SİLİNMEZ. Dairesel port (oturan kabul) BİT-AYNI.
    _kabul = ref.acceptance if isinstance(ref.acceptance, dict) else {}
    pay_geri_cekme = None
    if _kabul.get("converged") is not True:
        _kose = grain_type in GRAIN_PORT_SHAPE_UNRESOLVED
        pay_geri_cekme = {
            "reason_code": ("acceptance_not_converged_sharp_corner" if _kose
                            else "acceptance_not_converged"),
            "acceptance_quantity": _kabul.get("quantity"),
            "acceptance_rel_change": _kabul.get("rel_change"),
            "acceptance_tol": _kabul.get("tol"),
            "_basis": (
                ("the acceptance quantity (peak bore fibre strain, NASA "
                 "SP-8073) does not converge with the mesh: the port polygon "
                 "has sharp inner corners, where the linear-elastic strain "
                 "has no finite value (corner singularity), so the peak "
                 "grows with every refinement; the real value depends on "
                 "the corner fillet, which the HRMA section does not carry. "
                 "No strain margin and no capability verdict is drawn from "
                 "it; the fields and the convergence history are the "
                 "solver's actual output.") if _kose else
                ("the acceptance quantity (peak bore fibre strain, NASA "
                 "SP-8073) did not converge with the mesh within the "
                 "refinement rounds, so the last round's value is a mesh "
                 "value; no strain margin and no capability verdict is "
                 "drawn from it.")),
        }
    pay = None if pay_geri_cekme is not None else res.strain_margin
    kapasite = _kapasite_hukmu_en(res.meta.get("kapasite_hukmu"))
    if pay_geri_cekme is not None and kapasite is not None:
        # Kapasitedeki yük oranı ve gerinim de oturmamış tepe değerden
        # türer (λ_c = kapasite / tepe): sayı olarak yayımlanmaz.
        kapasite = dict(kapasite, status="undetermined",
                        load_fraction_at_capability=None,
                        peak_strain_at_capability=None,
                        withheld_reason_code=pay_geri_cekme["reason_code"])

    # --- NR-16: yük bileşenleri (aynı son ağ, ayrı çözümler) --------------
    # Toplam (yayımlanan kabul büyüklüğü) birleşik yükün çözümüdür. Basınç
    # ve ısıl paylar aynı son ağda AYRI çözülür; lif gerinimi yer
    # değiştirmenin uzunluk ölçüsü olduğundan (ikinci mertebe terim) iki
    # payın toplamı birleşik çözümden ε² mertebesinde ayrılabilir — fark
    # alan olarak yayımlanır, ölçeklenmez. Isıl yük yoksa ek çözüm koşmaz.
    eps_nod = np.asarray(res.bore_strain_nodal, dtype=float)
    i_yon = int(np.argmax(eps_nod))
    if eps_T != 0.0:
        from hrma.fea.planar_grain import solve_plane_strain_section
        _r_p = solve_plane_strain_section(
            ref.mesh, material, p_bar * PA_PER_BAR, outer_bc=outer_bc,
            strain_capability=strain_capability, thermal_strain=0.0,
            outer_radial_displacement=u_kasa_m)
        _r_t = solve_plane_strain_section(
            ref.mesh, material, 0.0, outer_bc=outer_bc,
            strain_capability=strain_capability, thermal_strain=eps_T)
        e_p = np.asarray(_r_p.bore_strain_nodal, dtype=float)
        e_t = np.asarray(_r_t.bore_strain_nodal, dtype=float)
    else:
        e_p = eps_nod
        e_t = np.zeros_like(eps_nod)
    yuk_bilesenleri = {
        "governing_station_index": i_yon,
        "total_at_governing_station": float(eps_nod[i_yon]),
        "pressure_at_governing_station": float(e_p[i_yon]),
        "thermal_at_governing_station": float(e_t[i_yon]),
        "superposition_residual": float(
            eps_nod[i_yon] - e_p[i_yon] - e_t[i_yon]),
        "_basis": (
            "total = combined pressure + thermal solve (the published "
            "acceptance quantity); pressure and thermal parts are separate "
            "solves on the same final mesh at the station of the peak "
            "tensile bore strain. The fibre strain is a length measure of "
            "the displacement, so the parts add up to the total only to "
            "first order; the residual is published, nothing is rescaled."),
    }
    yuk_kumesi = {
        "bore_pressure": True,
        # V306/KATI-MODEL (M-KATI-16): kasa esnemesi verildiyse uygulanır.
        "case_expansion_under_pressure": bool(u_kasa_m != 0.0),
        "case_radial_expansion_mm": (None if case_radial_expansion_mm is None
                                     else float(case_radial_expansion_mm)),
        "cure_cooldown_shrinkage": bool(eps_T != 0.0),
        "section_shape": "resolved by the mesh",
        "grain_support": isil["grain_support"],
        "grain_support_source": isil["grain_support_source"],
        "storage_temperature_k": isil["storage_temperature_k"],
        "cure_temperature_k": isil["cure_temperature_k"],
        "thermal_expansion_1k": isil["thermal_expansion_1k"],
        "delta_t_k": isil["delta_t_k"],
        "free_thermal_strain": eps_T,
        "outer_surface": (
            ("case expanding under pressure (u_r = %.6g mm, the analytic "
             "path's own outer condition)" % (u_kasa_m * 1000.0))
            if (outer_bc == "bonded_rigid" and u_kasa_m != 0.0) else
            "rigid case (u = 0)" if outer_bc == "bonded_rigid"
            else "free (validation mode)"),
        "_basis": isil["basis"],
    }

    basis = {
        "_source": "hrma.fea.bridge.run_planar_grain_fea",
        "_basis": ("the section geometry comes from the motor's OWN port "
                   "functions (single-source rule: the geometry is not "
                   "derived again), the grain mechanics from the "
                   "SOLID_GRAIN_MECHANICS record, the solution from "
                   "hrma.fea.planar_grain (plane strain + B-bar)"),
        "geometri": dict(geom_beyan,
                         outer_diameter_mm=d_out,
                         core_diameter_mm=d_core,
                         varsayilan_kullanilan_alanlar=list(varsayilanlar),
                         kirpilan_alanlar=list(kirpilanlar)),
        "tane_boyu": (
            f"grain_length_mm = {l_mm:g} — declaration only; the plane-strain "
            "section does not depend on the grain length" if l_mm is not None
            else "not supplied — the section solution does not depend on "
                 "the grain length (plane strain), the result is not "
                 "affected"),
        "malzeme": {
            "kaynak": ("SOLID_GRAIN_MECHANICS['" + str(propellant_type)
                       + "'] (engine._grain_mechanics solution — the "
                         "family inheritance/HTPB fallback rules are the "
                         "SAME as those of the motor)"),
            "kayit_kunyesi": mech.get("source"),
            "devralinan": mech.get("inherited_from"),
            "E_Pa": material.E,
            "nu": material.nu,
            "strain_capability": strain_capability,
        },
        "yuk": {
            "kaynak": "chamber_pressure_bar * PA_PER_BAR",
            "Pc_bar": p_bar,
            "Pc_Pa": p_bar * PA_PER_BAR,
            "dagilim": ("CONSTANT Pc on the port surface — pressure "
                        "variation in the section plane is not modelled"),
            # NR-16: ısıl yük analitik blokla AYNI kaynaktan.
            "isil": (f"engine._grain_thermal_load() — grain support {isil['grain_support']} "
                     f"({isil['grain_support_source']}), α·ΔT = {eps_T:.6g} (α {isil['thermal_expansion_1k']:g} 1/K, storage {isil['storage_temperature_k']:g} K, cure "
                     f"{isil['cure_temperature_k']:g} K)"),
        },
        # V306/KATI-KALAN (kalem 4, KATI-TANE DEVİR): eski cümlenin iki
        # yanlışı düzeltildi — "bu kip gövdeyi rijit tutar" M-KATI-16'dan beri
        # yanlıştı (case_radial_expansion_mm verilince dış yüzey gövdenin
        # esnemesiyle çözülür; aşağıda bu koşunun gerçek durumu yazılır),
        # "kesit şeklini nominal Kt ile temsil eder" V306/KATI-TANE'den beri
        # yanlıştı (nominal Kt kalktı; köşeli portta yığılmış gerinim
        # yayımlanmaz). Cümle koşunun kendi yük kümesinden kurulur.
        "analitik_blok_iliskisi": (
            "The grain_structural block of the motor result (thick-walled "
            "cylinder, Timoshenko) and this mode carry the same loads: "
            "port pressure and, for a case-bonded grain, the cure/cooldown "
            "shrinkage restrained by the case (same α, cure and storage "
            "temperature, same support rule). The radial expansion of the "
            "case under pressure: "
            + (("the analytic block includes it; the same expansion was "
                "applied to the outer surface in this run (u_r = %.6g mm)" % (u_kasa_m * 1000.0))
               if (outer_bc == "bonded_rigid" and u_kasa_m != 0.0) else
               ("the analytic block includes it; no expansion was supplied "
                "in this run (no case_radial_expansion_mm), the outer "
                "surface is bonded to a rigid case (u = 0)") if outer_bc == "bonded_rigid" else
               ("this run is in the verification mode, the outer surface "
                "is free; the case is not modelled"))
            + ". The remaining difference is the section shape: the "
              "analytic block solves a circular port in closed form; for a "
              "port with corners (star, finocyl, slotted, wagon wheel) it "
              "does not resolve the corner concentration and publishes no "
              "concentrated strain (it publishes the strain of the "
              "circular port and the largest allowable concentration "
              "factor). This mode solves the section shape with a mesh."),
    }
    if mech.get("inherited_from"):
        basis["malzeme"]["devralma_beyani"] = (
            ("the record does not belong to this propellant itself; it was "
             "inherited from the record '")
            + str(mech["inherited_from"]) + "' (declared rule of the motor)")

    meta = {
        "_source": "hrma.fea.bridge.run_planar_grain_fea",
        "girdiler": basis,
        "cozucu": res.meta,
        "yakinsama": ref.meta,
        "not_modelled": list(res.meta.get("not_modelled", [])),
    }

    # Motorun kendi girdi uyarıları (aralık dışı red, mekanik kayıt düşmesi)
    # AYNEN taşınır — sessiz varsayım yok.
    uyarilar = [w for w in getattr(engine, "design_warnings", [])
                if isinstance(w, dict)]

    return {
        "status": BRIDGE_STATUS_OK,
        "grain_type": grain_type,
        "propellant_type": str(propellant_type),
        "symmetry_fraction": int(n_sym),
        "inputs": basis,
        "loads": yuk_kumesi,
        "von_mises_nodal": res.von_mises_nodal,
        "von_mises_gauss_max": res.max_von_mises,
        "max_principal_nodal": res.max_principal_nodal,
        "displacement": res.displacement,
        "stress_nodal": res.stress_nodal,
        "bore": {
            "node_ids": res.bore_node_ids,
            "strain_nodal": res.bore_strain_nodal,
            "strain_edges": res.bore_strain_edges,
            "max_strain": res.max_bore_strain,
            "strain_capability": strain_capability,
            # V306/KATI-KALAN (kalem 3): kabul oturmadıysa null + neden.
            "strain_margin": pay,
            "strain_margin_withheld": pay_geri_cekme,
            "_basis": res.meta.get("bore_strain_kaynagi"),
            # P8B2-07: küçük gerinim / geometrik lineerlik sınırı ürün
            # yüzeyine taşınır — payın neden geri çekildiği (ya da hangi
            # bantta olduğu) yalnız çözücünün meta'sında kalmaz.
            "kucuk_gerinim_siniri": res.meta.get("kucuk_gerinim_siniri"),
            "kucuk_gerinim_durumu": res.meta.get("kucuk_gerinim_durumu"),
            "strain_margin_geri_cekme": res.meta.get(
                "strain_margin_geri_cekme"),
            "load_components": yuk_bilesenleri,
            # NR-16: pay geri çekildiğinde kapasite hükmü (solver meta).
            # V306/KATI-KALAN (kalem 3): kabul oturmadıysa 'undetermined'.
            "capability_verdict": kapasite,
        },
        "mesh": {
            "nodes": ref.mesh.nodes,
            "elems": ref.mesh.elems,
            "node_index_grid": ref.mesh.node_index_grid,
            "n_nodes": ref.mesh.n_nodes,
            "n_elems": ref.mesh.n_elems,
            "n_theta": ref.mesh.n_theta,
            "n_radial": ref.mesh.n_radial,
            "meta": ref.mesh.meta,
        },
        "convergence": {
            "converged": ref.converged,
            "final_rel_change": ref.final_rel_change,
            "tol": ref.tol,
            "history": ref.history,
            # Kabul ölçütü (port lif gerinimi, SP-8073) hükmü — vM tepe
            # değeri ν=0,4995 yakın-sıkıştırılamazlıkta yavaş yakınsar ve
            # kabul ölçütü DEĞİLDİR; hüküm bu bloktan okunur
            # (planar_grain.GrainRefinementResult.acceptance).
            "acceptance": ref.acceptance,
            "beyan": ref.meta.get("beyan"),
        },
        "warnings": uyarilar,
        "result": res,          # PlanarGrainResult — ileri işleme için
        "refinement": ref,      # GrainRefinementResult
        "meta": meta,
    }

"""6 serbestlik dereceli (6-DOF) rijit gövde uçuş dinamiği.

Mevcut trajectory_analysis (düzlemsel nokta-kütle) korunur; bu modül
BAĞIMSIZ bir 6-DOF katmanı ekler: tutum (quaternion), açısal hız, rüzgâra
tepki (weathercocking) ve statik stabilite. Aerodinamik katsayılar
Barrowman yöntemiyle (Barrowman 1967; OpenRocket teknik dokümantasyonu,
Niskanen 2009) gövde+kanat geometrisinden türetilir.

Durum vektörü (13): [r(3), v(3), q(4), ω(3)]
  r, v : atış-yeri çapalı DÖNEN teğet düzlem çerçevesi. ENTEGRASYON ÇERÇEVESİ
         SAĞ-ELLİ (E,N,U)'dur: x=doğu, y=kuzey, z=yukarı (E×N=U).
         Coriolis ivmesi serbest uçuşta entegre edilir (opsiyonel, coriolis
         bayrağı); merkezkaç WGS84 normal yerçekimine katlanmıştır;
         yalnız taşıma (frame carry-along) hızı kapsam dışıdır.
  q    : gövde→atalet birim quaternion'u (skaler-önce: w,x,y,z)
  ω    : gövde eksenli açısal hız [rad/s]
Kütle ve itki zamana bağlı dış girdi (sabit itki ya da transient eğri).

ÇERÇEVE EL-YÖNÜ (v2.6.2 fizik denetimi, bulgu F167): modül eskiden durumu
(N,E,U) sırasında tutuyordu. O sıralama SOL-ellidir (fiziksel olarak N×E=−U)
oysa ``np.cross`` sağ-elli çapraz çarpım verir. Sonuç: yalnız Coriolis terimi
geçici bir (E,N,U) takasıyla düzeltilmiş, dönme dinamiği (M=r×F, ω×Iω,
quaternion kinematiği) ayna-görüntüsü bir dünyada çözülmüştü. Roll hiç
uyarılmadığı için (p≡0 → ω×Iω≡0) ve pitch/yaw alt-problemi düzlemsel/ayna
simetrik olduğu için sayısal etkisi ölçülemiyordu; ama kanat cant açısı veya
herhangi bir roll tahriki eklendiğinde GERÇEK hataya dönüşecekti. Çözüm
kataloğun önerdiği gibi çerçeveyi baştan (E,N,U) yapmaktır — artık modülün
TAMAMI tek ve sağ-elli bir çerçevede çalışır, ``np.cross`` her yerde geçerli.
Kaynak: vektör analizi — sol-elli ortonormal tabanda (a×b) bileşenleri
= −np.cross(a,b).

ÇIKTI SÖZLEŞMESİ DEĞİŞMEDİ: ``solve()`` sözlüğündeki 'position' / 'velocity'
dizileri hâlâ (N,E,U) satır sırasındadır (satır 0 = kuzey, 1 = doğu, 2 = yukarı)
— çağıran katman (app.py 'north'/'east') aynen çalışır. Değişen tek dış görünen
şey 'quaternion' çıktısının artık gövde→(E,N,U) dönüşümünü temsil etmesidir
(hiçbir çağıran onu tüketmiyor).

Kuvvetler:
  - Yerçekimi: ters-kare g(h), atalet -z
  - İtki: gövde +x ekseni boyunca (jimbal yok)
  - Aero: hava-bağıl hız u = v − w_rüzgâr üzerinden;
      eksenel: -q̄·S·C_A (Mach-bağımlı C_A ≈ C_d eğrisi)
      normal : -q̄·S·C_Nα·α, u'nun enine bileşeni yönünde
    Normal kuvvet CP'de etkir; CP−CG kolu momenti üretir (statik marj
    pozitifse rüzgâra dönme/weathercocking restoratif olur).
  - Sönüm: pitch/yaw için C_mq = −2·C_Nα·((x_cp−x_cg)/d)² (kuyruk hacim
    katkısı baskın). Türetme _derivatives içinde yazılıdır. NOT (v2.6.2):
    burada eskiden "Niskanen §4.2.3" atfı vardı; o bölüm numarası
    doğrulanamadığı için kaldırıldı — formül kendi türetmesiyle verilir.

Sınırlar (dürüst beyan):
  - Dönen teğet düzlem: Coriolis ivmesi (−2·Ω×v) serbest uçuşta entegre
    edilir (coriolis=True, enlem parametreli; ekvator = maksimum Coriolis).
    Dünya dönüşünün TAŞIMA hızı (≈465·cos φ m/s doğuya) fiziğe bağlanmaz —
    kalkışta v=0 kabulü; menzil/iniş noktası için gerekir, apoje/Δv için değil.
  - Jimbal/rüzgâr türbülansı/aeroelastisite yok; roll dinamiği pasif
    (kanat cant açısı modellenmez, küçük roll sönümü uygulanır)
  - Barrowman küçük-α lineer aerodinamiği (α ≲ 10-15°); büyük α'da
    yalnızca eğilim/kararlılık göstergesi olarak yorumlanmalı
"""

from types import SimpleNamespace

import numpy as np
from scipy.integrate import solve_ivp

from hrma.constants import (  # merkezi USSA 1976 tablosu
    G_0, ISA_LAYERS, ISA_TABLE_TOP_M)
# V306/UÇUŞ-FEA (kalem 4): katman SEÇİMİ de tek yerde — constants'ın kendi
# seçicisi (isa_temperature / isa_pressure ve trajectory_analysis._atm_full
# aynı işlevi okur).
from hrma.constants import _isa_layer
# V307/KIRMIZI-C: USSA 1976 geopotansiyel dönüşüm yarıçapı r0 TEK TANIM
# (V307/SIVI-ORTAM); bu modülde ``R_GEOPOTENTIAL`` adıyla okunur.
from hrma.constants import ISA_GEOPOTENTIAL_EARTH_RADIUS_M
# ÖH D17 (P4B3-13 + OH-D16-11): kalkış eşiği ve itki eğrisi sözleşmesi
# kardeş düzlemsel çözücüde TANIMLIDIR ve BURADAN İTHAL EDİLİR — aynı
# soruya iki modülde iki farklı cevap üreten ikinci kopya yazılmaz.
# (Bağımlılık tek yönlüdür: ``trajectory_analysis`` bu modülü ithal etmez.)
from hrma.analysis.trajectory_analysis import (  # noqa: E402
    LIFTOFF_ALTITUDE_EPS_M, normalize_thrust_curve, nozzle_flow_thrust,
    thrust_altitude_compensation_block)

#: Atış rayı boyu VERİLMEDİĞİNDE kullanılan varsayılan [m] — ÖH D21 /
#: OH-D19-24. Sayı v2.6.27'ye kadar İKİ yerde yazılıydı: bu modülün
#: ``__init__`` imzasında (``rail_length=5.0``) ve ``hrma/app.py``in
#: ``/api/six-dof-analysis`` ucunda (``data.get('rail_length', 5.0)``).
#: Uç artık anahtarı yoksa None geçer; varsayılanın TEK tanım yeri burası
#: ve seçim ``rail_length_source`` künyesiyle yayımlanır.
#:
#: NOT (kardeş asimetri, bu dalgada kapatılmadı): düzlemsel çözücü
#: ``trajectory_analysis`` ray boyu verilmediğinde rayı HİÇ MODELLEMİYOR
#: (``rail.modelled=False``, ``rail_length_m=None``), yani aynı üründe
#: aynı eksik girdi iki çözücüde iki ayrı hükme yol açıyor. Bu modülde
#: ray tutum kilidini belirlediği için "modellemeyi kapatmak" dinamiği
#: değiştirir; o adım kendi ölçümüyle ayrı bir kalemdir.
DEFAULT_RAIL_LENGTH_M = 5.0

G0 = G_0              # m/s² — hrma.constants (ÖH P10B3-10, tek kaynak)
R_EARTH = 6_371_000.0  # m
# USSA 1976 geopotansiyel dönüşüm yarıçapı. ORTALAMA Dünya yarıçapı (R_EARTH)
# DEĞİLDİR: standart atmosfer H = h·r0/(r0+h) dönüşümünü r0 = 6 356 766 m
# "etkin yarıçap" ile tanımlar (U.S. Standard Atmosphere 1976, geopotansiyel
# yükseklik tanımı). Kardeş trajectory_analysis._atm_full aynı değeri kullanır
# (self.R_geopotential) — iki modül aynı atmosferi versin diye burada da aynı
# sabit kullanılmalı (F165; sayısal etki 47 km'de ~0.4 m, tutarlılık meselesi).
# Değer artık merkezden (``hrma.constants.ISA_GEOPOTENTIAL_EARTH_RADIUS_M``,
# 6 356 766,0 m — eski yerel literalle bit-aynı); kardeş çözücü de oradan okur.
R_GEOPOTENTIAL = ISA_GEOPOTENTIAL_EARTH_RADIUS_M  # m
# Dünya dönüş açısal hızı (Coriolis ivmesi için). launch_site.py:OMEGA_EARTH
# ile AYNI değer (IERS Konvansiyonları 2010, ω_E = 7.292115e-5 rad/s);
# modüller arası zorunlu bağımlılık yaratmamak için burada yerel tanımlı
# (rule#11 çapraz-referans). Biri değişirse ikisi birlikte güncellenmeli.
OMEGA_EARTH = 7.292115e-5  # rad/s
R_AIR = 287.053        # J/(kg·K)
GAMMA_AIR = 1.4

# CG verilmediğinde kullanılan kaba boy kesirleri (ÖH defter P4B3-07).
# TEK TANIM NOKTASI (kural #11): hem düşülen değer hem de yayımlanan künye
# (``x_cg_source`` / ``x_cg_is_estimate``) buradan okunur; iki yerde ayrı
# yazılırsa künye sayıdan kopar.
CG_ASSUMED_FULL_FRACTION = 0.55
CG_ASSUMED_EMPTY_FRACTION = 0.50

# Entegrasyon (atalet) çerçevesinin eksen etiketleri — bileşen sırası.
# SAĞ-ELLİ: E×N=U, yani np.cross bu çerçevede fiziksel çapraz çarpımla
# ÖZDEŞTİR (F167). Testler bu sabiti okuyup el-yönünü kilitler; sıralamayı
# değiştiren biri testi de kırar.
INERTIAL_AXES = ('east', 'north', 'up')
# Çıktı sözlüğündeki 'position'/'velocity' satır sırası (geriye dönük (N,E,U)).
_OUTPUT_ROW_ORDER = (1, 0, 2)


# ---------------------------------------------------------------------------
# Atmosfer (merkezi ISA_LAYERS tablosundan yoğunluk + ses hızı)
# ---------------------------------------------------------------------------

def _atmosphere_full(h):
    """USSA 1976: (rho [kg/m³], a_ses [m/s], P [Pa], T [K]).

    ``_atmosphere`` bunun (rho, a) ikilisini döndüren ince sarmalıdır; basınç
    itkinin irtifa telafisi için gerekli (F081), aynı fizikten okunur —
    ikinci bir atmosfer uygulaması YOK (rule#11).

    h geometrik irtifa [m] (DENİZ SEVİYESİNDEN; saha rakımı çağıran tarafta
    eklenir).

    ISA_LAYERS kayıt formatı: (h_taban, T_taban, lapse, P_taban) —
    constants.py'deki sırayla birebir (karıştırma NaN üretir!).

    Tablo üstü (>84.852 km geopotansiyel) izotermal uzantıyla ele alınır
    (kardeş trajectory_analysis._atm_full ile TUTARLI). USSA 1976 tablosu
    84.852 km'de biter; 71 km katmanının lapse=-0.002 gradyanını sonsuza
    uzatmak sıcaklığı ~178 km'de negatife çeker → (T/T_base)^(...) kesirli
    üssü karmaşık/NaN üretir. Bu nedenle tablo üstünde T o noktadaki değere
    (~187 K, mezopoz) sabitlenir ve basınç izotermal sönümle azalır.
    """
    h = max(h, 0.0)
    # Geopotansiyel dönüşüm USSA 1976 etkin yarıçapıyla (6 356 766 m) yapılır;
    # ortalama Dünya yarıçapı DEĞİL (F165 düzeltmesi, kardeş modülle tutarlı).
    H = h * R_GEOPOTENTIAL / (R_GEOPOTENTIAL + h)  # geopotansiyel
    # ÖH D20 / altyapi (P10B4-15): yerel 84852.0 literali KALKTI — değer
    # hrma.constants.ISA_TABLE_TOP_M ile BİT-AYNI idi, yani ikinci tanım
    # noktasıydı; merkez değişse bu kopya geride kalırdı.
    H_TABLE_TOP = ISA_TABLE_TOP_M    # m, USSA 1976 üst geopotansiyel sınır

    if H <= H_TABLE_TOP:
        # V306/UÇUŞ-FEA (kalem 4, ÖLÇÜT gözlem 1) — YALNIZ H'NİN KATMANI.
        # Eski döngü H'nin altındaki HER katmanı kendi gradyanıyla H'ye
        # uzatıyordu; son katman üzerine yazdığı için sayı doğruydu, ama
        # H > 44,33 km'de troposfer satırının uzantısı T'yi negatife
        # çekiyor (288,15 − 0,0065·H) ve (T/T_b)^(kesir) NaN üretiyordu:
        # 44 km üstüne çıkan her 6-DOF koşusunda binlerce "invalid value
        # encountered in scalar power" uyarısı (ölçüldü: sivi_L4 11 191,
        # hibrit_L4 6 760, kati_L4 6 257). Bu gürültü gerçek bir NaN
        # uyarısını gömerdi. Artık USSA 1976 katman algoritması: taban
        # satırı H'yi aşmayan SON katman seçilir (constants._isa_layer,
        # merkezî seçici) ve formül yalnız orada değerlendirilir. Her
        # irtifada seçilen katman ve formül eskisinin son yazdığıyla aynı
        # olduğundan sonuç bit-aynıdır (ölçüldü: 15 vaka, 6-DOF yanıtları).
        base, T_base, lapse, P_base = _isa_layer(H)
        if lapse == 0.0:
            T = T_base
            P = P_base * np.exp(-G0 * (H - base) / (R_AIR * T_base))
        else:
            T = T_base + lapse * (H - base)
            P = P_base * (T / T_base) ** (-G0 / (lapse * R_AIR))
    else:
        # Tablo üstü: son katmandan (71 km) 84.852 km'ye inilen sıcaklıkta
        # izotermal uzantı. Katsayılar ISA_LAYERS son katmanından türetilir
        # (magic number yok; _atm_full ile birebir aynı fizik).
        base_top, T_base_top, lapse_top, P_base_top = ISA_LAYERS[-1]
        T_top = T_base_top + lapse_top * (H_TABLE_TOP - base_top)
        P_top = P_base_top * (T_top / T_base_top) ** (-G0 / (lapse_top * R_AIR))
        T = T_top
        P = P_top * np.exp(-G0 * (H - H_TABLE_TOP) / (R_AIR * T_top))

    # Sayısal güvenlik tabanı (kardeş _atm_full ile aynı): T, P pozitif kalsın.
    T = max(float(T), 150.0)
    P = max(float(P), 1e-9)
    rho = P / (R_AIR * T)
    return rho, np.sqrt(GAMMA_AIR * R_AIR * T), P, T


def _atmosphere(h):
    """USSA 1976: (rho [kg/m³], a_ses [m/s]) — geriye dönük ince sarmal."""
    rho, a_snd, _P, _T = _atmosphere_full(h)
    return rho, a_snd


def _pressure_at(h):
    """USSA 1976 ortam basıncı [Pa], geometrik irtifa h [m] (deniz sev.)."""
    return _atmosphere_full(h)[2]


# Mach bandı çarpanları — kardeş trajectory_analysis._drag_coefficient_mach
# ile BİREBİR AYNI değerler (rule#11 tek-kaynak; test_six_dof_trajectory
# içindeki iki-modül karşılaştırma testi bunu kilitler).
_CD_TRANSONIC_PEAK = 1.5      # transonik tepe çarpanı (Hoerner 1965 Böl.16)
_CD_SUPERSONIC_MID = 1.3      # M=1.2 ara değeri
_CD_SUPERSONIC_PLATEAU = 1.05  # yüksek süpersonik plato
_CD_SUPERSONIC_TAU = 2.0      # platoya yaklaşma zaman sabiti [Mach]

# ---------------------------------------------------------------------------
# HÜCUM AÇISININ GEÇERLİ OLDUĞU PENCERE (T34, 2026-08-03)
#
# α yalnız araç aerodinamik otoriteye sahipken (dinamik basınç q = ½ρv²
# anlamlı büyüklükteyken) bir kararlılık göstergesidir. Rayda tutum kilitli,
# apoje civarında v → 0'dır; oradaki açı bir ARTEFAKTTIR, kararsızlık değil.
# 3.1.0 (Z4/K2): pencere RAY ÇIKIŞINDA başlar, saatte (eskiden t > 1 s) değil:
# araç kılavuzdan ayrılınca serbest uçar ve onu yalnız hava tutar (Niskanen,
# OpenRocket tech. doc. 2013 §2.1; yan rüzgârın marjı nasıl erittiği §2.4).
# 0,84 s yanan motorda çıkış açısı 31° iken "en büyük α 0,00°, stable"
# yayımlanıyordu. Hız ve q kesirleri yalnız en büyük q'dan SONRA uygulanır.
# Oradaki yanal yük 10,7 g idi.
# Grafik aynı pencereyi yayımlanan ``alpha_window``dan kurar (min_time_s =
# ray çıkış anı, peak_dynamic_pressure_time_s).
# ---------------------------------------------------------------------------
ALPHA_VALID_SPEED_FRACTION = 0.10  # hız tepe hızın bu kesrinin altındaysa q≈0
# V306/UÇUŞ-2 (M-KATI-25, M-HIBRIT-30) — DİNAMİK BASINÇ KOŞULU.
# Hız kesri q'nun yalnız SABİT YOĞUNLUKTAKİ vekilidir: 85 km'de araç hâlâ
# 1500 m/s ile (tepe hızın %10'undan hızlı) giderken q = ½ρv² ≈ 10 Pa'dır
# ve oradaki α büyümesi (havasız bölgede aerodinamik geri getirme yoktur)
# kararsızlık değildir. Ölçüldü (M-KATI-25): atmosferde α ≤ 0,03°, 85 km
# üstünde 14-41° — "KARARSIZ" hükmü bu bölgeden geliyordu.
# Eşik HRMA SEÇİMİDİR ve yeni bir sayı değildir: hız kesrinin dinamik basınç
# karşılığıdır (aynı yoğunlukta v > 0,10·v_max ⇔ q > 0,10²·q_max), yani
# pencere hız koşulunun niyetini (q ≈ 0 bölgesini dışlamak) yoğunluk
# değişse de korur. Kaynaklı bir literatür eşiği yoktur; seçim yanıtta
# ``alpha_window`` künyesiyle yayımlanır. Panel grafiği aynı pencereyi
# yayımlanan ``dynamic_pressure`` serisinden uygular.
ALPHA_VALID_Q_FRACTION = ALPHA_VALID_SPEED_FRACTION ** 2
# Barrowman küçük-α doğrusal aerodinamiğinin beyanlı sınırı [°] (modül
# docstring'i "α ≲ 10-15°"; sixdof_panel.js ALPHA_LINEAR_LIMIT_DEG ve
# panel metni sixdof.intro aynı sayıyı taşır). Kararlılık hükmü q
# penceresinde bu sınırı aşan α'yı adıyla söyler.
ALPHA_LINEAR_LIMIT_DEG = 15.0


def _drag_coefficient_mach(mach, cd0):
    """Mach-bağımlı eksenel katsayı.

    DÜZELTME (F064, v2.6.2): eski uygulama 4 bantlı kardeş eğri yerine
    M>1.05'te tek üstel sönüm kullanıyordu; docstring "trajectory_analysis
    ile aynı şekil" diyordu ama DEĞİLDİ — aynı araç 2B ve 6-DOF panellerinde
    M=1.20'de %9.25, M=3.0'da −%5.73 farklı sürükleme görüyordu. Bantlar artık
    kardeş modülle birebir aynı: subsonik plato → M=1.05'te 1.5·Cd0 transonik
    tepe → M=1.2'de 1.3·Cd0 → 1.05·Cd0 platosuna üstel iniş.

    Kaynak: eğrinin ŞEKLİ Hoerner, "Fluid-Dynamic Drag" (1965) Böl. 16 ve
    OpenRocket teknik dokümantasyonundaki transonik ~1.5x mertebesiyle
    uyumludur; sayısal bant katsayıları amatör/sounding roket verisine
    dayanan mühendislik uydurmasıdır ve belirli bir yayına izlenebilir DEĞİLDİR
    (uydurma kaynak yazılmadı).
    """
    m = max(float(mach), 0.0)
    if m < 0.8:
        factor = 1.0
    elif m < 1.05:
        frac = (m - 0.8) / (1.05 - 0.8)
        factor = 1.0 + frac * (_CD_TRANSONIC_PEAK - 1.0)
    elif m < 1.2:
        frac = (m - 1.05) / (1.2 - 1.05)
        factor = _CD_TRANSONIC_PEAK + frac * (_CD_SUPERSONIC_MID
                                              - _CD_TRANSONIC_PEAK)
    else:
        factor = _CD_SUPERSONIC_PLATEAU + \
            (_CD_SUPERSONIC_MID - _CD_SUPERSONIC_PLATEAU) * \
            np.exp(-(m - 1.2) / _CD_SUPERSONIC_TAU)
    return cd0 * factor


# Kanat sıkıştırılabilirlik bandı sınırları (transonik harman aralığı).
#
# Sayılar kaynaklıdır: Niskanen 2009/2013, *OpenRocket Technical
# Documentation* referans gerçeklemesi (``FinSetCalc.java``) altsonik
# kanat bağıntısını M = 0,9'a, süpersonik bağıntıyı M = 1,5'ten sonra
# kullanır ve aradaki bandı enterpolasyonla geçer. ÖH D24 / OH-D23-17'den
# ÖNCE bu bant 0,8 – 1,2 idi ve dayanağı yazılı değildi.
_FIN_M_SUB = 0.9   # altında saf altsonik (sıkıştırılabilir) sonlu-açıklık
_FIN_M_SUP = 1.5   # üstünde saf lineerleştirilmiş süpersonik (Ackeret)

# Süpersonik UÇ MACH KONİSİ düzeltmesinin geçerlilik sınırı (ÖH D25 /
# OH-D24-03). Kanadın uç hücum kenarından çıkan Mach çizgisi firar
# kenarına varana dek içeri ``c/β`` kadar girer; bu nüfuz kanadın KÖKÜNE
# (gövde/yansıma düzlemi) ulaşırsa lineer şerit çözümü geçersizdir:
#
#     c/β ≤ s   ⟺   β·AR_f ≥ 1     (AR_f = s²/A_fin = s/c, dikdörtgende)
#
# Sembolik kanıt: docs/scofield/raw/OH/D25/termo-ucus/a1/turetim.py (T1).
# Altında narin-kanat (Jones) sınırı kullanılır — aşağıya bak.
_FIN_TIP_CONE_MIN_BETA_AR = 1.0


def _fin_compressibility_factor(mach, fin_aspect, cos_gamma_c):
    """Kanat normal-kuvvet eğimi için sıkıştırılabilirlik çarpanı k(M).

    ``k(M) = C_Nα,kanat(M) / C_Nα,kanat(0)``. Çarpan SONLU AÇIKLIKLIDIR:
    hem pay hem payda AYNI sonlu-açıklık ailesinden gelir, bu yüzden
    en-boy (aspect ratio) kaybı YALNIZ BİR KEZ sayılır.

    Args:
        mach: Mach sayısı [-] (negatifse 0 kabul edilir)
        fin_aspect: ``AR_f = s²/A_fin`` [-] — Barrowman/Diederich'in kanat
            en-boy ölçüsü (s: açıklık, A_fin: BİR kanadın alanı)
        cos_gamma_c: orta-veter süpürme açısının kosinüsü ``cos Γ_c`` [-]

    Raises:
        ValueError: ``fin_aspect`` ya da ``cos_gamma_c`` pozitif değilse.
            Sessiz yedek YOKTUR: geometri çözülemiyorsa çarpan da
            çözülemez (fail-closed).

    ÖH D24 / OH-D23-17 — ESKİ DALIN KUSURU (ölçüldü, kanıt
    ``docs/scofield/raw/OH/D24/termo-ucus/a1/once.json``):

        eski k_alt(M) = 1/√(1−M²)          (Prandtl-Glauert, 2-B)
        eski k_üst(M) = (4/2π)/√(M²−1)     (Ackeret/ince profil, 2-B)

    Bu iki oran **2-B ince profil** oranlarıdır. Çarpıldıkları Barrowman
    kanat terimi ise eq. (3.40)'ın β = 1 hâlidir ve DÜŞÜK EN-BOY
    düzeltmesini ZATEN içerir. 2-B oranıyla ölçeklemek en-boy kaybını İKİ
    KEZ sayar. Aşağıdaki kapalı biçimlerde ispatlanıyor (sembolik kanıt:
    ``docs/scofield/raw/OH/D24/termo-ucus/a1/turetim.py``):

        lim_{AR_f → ∞} k_üst(M) = (4/2π)/√(M²−1)   (eski ifade)
        lim_{AR_f → ∞} k_alt(M) = 1/√(1−M²)        (eski ifade)

    yani ESKİ İFADELER YENİSİNİN 2-B (sonsuz en-boy) LİMİTİDİR; sonlu
    en-boyda ikisi arasındaki oran ``D₀/AR_f > 1`` kadar açılır. Ölçülen
    (d = 0,15 m, 4 kanat, c_r = 0,30, c_t = 0,15, s = 0,15, süpürme
    0,10 m): M = 2,5'te statik marj **4,41 kalibreden 0,04 kalibreye**
    düşüyordu; M = 2,9'da **−0,69 kalibre** (kararsız). Gerçekte bu araç
    süpersonikte kararlıdır.

    KAYNAK — altsonik (sonlu açıklık, sıkıştırılabilir):
      Niskanen, *OpenRocket Technical Documentation*, eq. (3.40)
      (Barrowman'ın kullandığı Diederich yarı-deneysel yöntemi,
      Diederich 1951, NACA TN 2335):

          (C_Nα)₁ = 2π (s²/A_ref) / (1 + √(1 + (β s²/(A_fin cos Γ_c))²)),
          β = √(1−M²)

      β = 1 konunca bu ifade koddaki Barrowman kanat terimiyle
      ÖZDEŞTİR (``Q = s²/(A_fin cos Γ_c) = 2 l_orta/(c_r+c_t)``), yani
      pay ve payda AYNI bağıntının iki Mach değeridir:

          k_alt(M) = (1 + √(1+Q²)) / (1 + √(1 + β²Q²))

    KAYNAK — süpersonik (lineerleştirilmiş, düz levha):
      Ackeret (1925) lineerleştirilmiş süpersonik teori; Anderson,
      *Fundamentals of Aerodynamics*, lineerleştirilmiş süpersonik akış
      bölümü: düz levhanın NET normal kuvvet eğimi kanat alanı başına
      ``4/β``, β = √(M²−1). Aynı sonuç Barrowman'ın Busemann üçüncü
      mertebe şerit yönteminin lineer teriminden de çıkar: iki yüzeyin
      basınç farkı ``ΔC_p = 2·K₁·α`` ve ``K₁ = 2/β``
      (Niskanen eq. (3.42)) → ``4/β``. Buradan

          k_üst(M) = [A_fin·(4/β)/A_ref] / [(C_Nα)₁(β=1)]
                   = 2·(1 + √(1+Q²)) / (π · AR_f · β)

    DÜRÜSTÇE — bu gerçeklemenin OpenRocket'tan AYRILDIĞI yer: OpenRocket
    kodu (``FinSetCalc.java``) süpersonik dalda TEK yüzeyin basınç
    katsayısını kullanır (``K₁ = 2/β``), yani yukarıdakinin yarısını.
    OpenRocket'ın KENDİ doğrulama bölümü (techdoc §6.4) bunun sonucunu
    şöyle bildirir: *"simulated normal force coefficient derivative is
    notably lower than the experimental values"* ve süpersonikte CP
    kestirimi *"too pessimistic"*. Barrowman'ın kendi tezi ise ~%6
    doğruluk veriyordu. İki yüzeyli (4/β) biçim hem Ackeret'in ders
    kitabı sonucudur hem de altsonik dalla TUTARLIDIR: eq. (3.40)'ın 2-B
    limiti 2π'dir (iki yüzeyli ince profil), dolayısıyla süpersonik
    limitin de iki yüzeyli olması gerekir. Tek yüzeyli seçim k'yı tam
    2 kat küçültür ve iki dalı kıyaslanamaz hâle getirir.

    UÇ MACH KONİSİ KAYBI (ÖH D25 / OH-D24-03 — D24'te YAZILMAMIŞTI):
    yukarıdaki ``4/β`` **iki boyutlu** (sonsuz açıklık) değerdir. Sonlu
    açıklıkta kanadın uç hücum kenarından bir Mach konisi çıkar; bu koninin
    süpürdüğü üçgen içinde yükleme 2-B değerin tam YARISIDIR (Evvard /
    koni akış klasiği; Ackeret teorisinin uç sınır koşulu). Üçgenin alanı
    ``½·c·(c/β)``, kanat alanı ``s·c`` olduğundan kayıp payı

        Δ = ½·(½·c²/β)/(s·c) = c/(4βs) = 1/(4·β·AR_f)

    (sembolik ispat ``docs/scofield/raw/OH/D25/termo-ucus/a1/turetim.py``
    T1; ``AR_f = s²/A_fin`` dikdörtgen kanatta ``s/c``'dir). Böylece

        k_üst(M) = 2·(1 + √(1+Q²))·(1 − 1/(4·β·AR_f)) / (π · AR_f · β),
                   β·AR_f ≥ 1

    Düzeltme 2-B limiti BOZMAZ: ``AR_f → ∞`` iken kayıp payı sıfıra gider
    ve ifade yine ``2/(πβ)`` olur (T3). Çarpan her zaman ``[3/4, 1)``
    aralığındadır (T7): etkinliği en çok %25 azaltır, ASLA artırmaz.

    KAYNAK: lineerleştirilmiş süpersonik kanat teorisinin uç düzeltmesi —
    Busemann/Ackeret şerit yöntemi + uç Mach konisi; Nielsen, *Missile
    Aerodynamics* (1960) ve USAF DATCOM §4.1.3.2'nin dikdörtgen kanat
    bağıntısı ``C_Nα = (4/β)[1 − 1/(2·β·A)]`` ile ÖZDEŞTİR: oradaki ``A``
    iki uçlu tam kanadın en-boyudur; kök yansıma düzlemli kanatta
    ``A = 2·AR_f`` olduğundan ``1/(2βA) = 1/(4β·AR_f)``.

    ÖRTÜŞEN KONİ / NARİN KANAT KOLU (β·AR_f < 1): koni köke ulaşır, şerit
    çözümü ve uç düzeltmesi birlikte geçersizleşir. Bu bölgede narin
    (düşük en-boy) kanat teorisi geçerlidir — R. T. Jones (1946), NACA
    TR-835: ``C_Nα → π·A/2``, **Mach'tan bağımsız**. Kök yansıma düzlemiyle
    ``A = 2·AR_f`` olduğundan kanat alanı başına ``π·AR_f`` çıkar ve
    sıkıştırılamaz Diederich değerine bölününce

        k_narin = (1 + √(1+Q²)) / 2 = D₀/2      (Mach'tan bağımsız)

    (T4). Bu sayı UYDURMA DEĞİL: altsonik Diederich dalının ``M → 1⁻``
    limiti de tam olarak ``D₀/2``'dir (T5), yani narin kol sonik noktaya
    SÜREKLİ bağlanır. D24 hâli bu kolu tanımıyordu ve düşük en-boylu
    kanatlarda ``4/β``'yı sınırsız büyütüyordu: ölçüldü (AR_f = 0,25 aracı,
    ``docs/scofield/raw/OH/D25/termo-ucus/a1/once.json``) M = 1,5'te
    k = 4,63 — kanat etkinliği sıkıştırılamaz değerin 4,6 KATI, fiziksel
    olarak olanaksız. Narin kol bunu 1,015'e oturtur.

    DÜRÜSTÇE — kolların birleşme yerindeki BASAMAK: ``β·AR_f = 1``'de iki
    kol tam ``3/π`` oranındadır, yani k %4,507 aşağı sıçrar (T6). Bu, iki
    bağımsız lineer teorinin ortak geçerlilik sınırındaki bilinen
    uyuşmazlığıdır. İki kol ``β·AR_f = (2+√(4−π))/π ≈ 0,9315``'te tam
    kesişir (T10); eşik oraya ÇEKİLMEDİ — süreklilik uğruna geçerlilik
    sınırını kaydırmak kalibrasyon olurdu. Basamak ilan ediliyor ve
    ``tests/test_d25_termo_ucus_a1.py`` içinde tam ``1 − 3/π`` olarak
    kilitleniyor.

    DÜRÜSTÇE — referans gerçeklemeden AYRILMA: Niskanen §3.2.1 bu terimi
    açıkça atar (*"ignoring a third-order term that corrects for fin-tip
    Mach cone effects"*) ve narin kolu da yoktur. Ayrılma bilinçlidir:
    ihmal, düşük en-boyda yukarıdaki 4,6 katlık olanaksız değeri üretir.

    Transonik bant (``_FIN_M_SUB`` ≤ M ≤ ``_FIN_M_SUP``) her iki lineer
    teorinin de geçersiz olduğu bölgedir; uçlar arasında DOĞRUSAL harman
    uygulanır. Harmanın kendisi mühendislik enterpolasyonudur, belirli
    bir yayına dayanmaz (uydurma kaynak yazılmadı); UÇLARDAKİ değerler
    kaynaklıdır.

    NOT: Burun terimine (C_Nα = 2) uygulanmaz. O değer narin-cisim
    (slender body) teorisinden gelir ve birinci mertebede Mach'tan
    bağımsızdır.
    """
    m = max(float(mach), 0.0)
    ar_f = float(fin_aspect)
    cos_g = float(cos_gamma_c)
    if not (ar_f > 0.0) or not (cos_g > 0.0):
        raise ValueError(
            'kanat sıkıştırılabilirlik çarpanı geometrisiz hesaplanamaz: '
            f'fin_aspect={fin_aspect!r}, cos_gamma_c={cos_gamma_c!r} '
            '(ikisi de > 0 olmalı)')
    q = ar_f / cos_g                     # Q = s²/(A_fin cos Γ_c) [-]
    d0 = 1.0 + np.sqrt(1.0 + q * q)      # sıkıştırılamaz payda (β = 1)

    def _k_sub(mm):
        beta2 = 1.0 - mm * mm            # β² = 1 − M²
        return d0 / (1.0 + np.sqrt(1.0 + beta2 * q * q))

    def _k_sup(mm):
        beta = np.sqrt(mm * mm - 1.0)    # β = √(M²−1)
        beta_ar = beta * ar_f
        if beta_ar < _FIN_TIP_CONE_MIN_BETA_AR:
            # Uç Mach konisi kanadın KÖKÜNE ulaşıyor (c/β > s): lineer
            # şerit çözümü de uç düzeltmesi de geçersiz. Narin kanat
            # (Jones, NACA TR-835) sınırı — Mach'tan BAĞIMSIZ ve altsonik
            # dalın M→1⁻ limitiyle SÜREKLİ (turetim.py T4, T5).
            return 0.5 * d0
        # Uç Mach konisi kaybı: koni üçgeninde yükleme 2-B değerin yarısı
        # → pay 1 − 1/(4·β·AR_f) (turetim.py T1/T2). AR_f → ∞'da 1 olur.
        return 2.0 * d0 * (1.0 - 1.0 / (4.0 * beta_ar)) / (np.pi * ar_f * beta)

    if m <= _FIN_M_SUB:
        return float(_k_sub(m))
    if m >= _FIN_M_SUP:
        return float(_k_sup(m))
    k_sub = _k_sub(_FIN_M_SUB)
    k_sup = _k_sup(_FIN_M_SUP)
    frac = (m - _FIN_M_SUB) / (_FIN_M_SUP - _FIN_M_SUB)
    return float(k_sub + frac * (k_sup - k_sub))


# ---------------------------------------------------------------------------
# V310/UZAY-ONARIM (kalem 5) — MACH 2'NİN ÜSTÜNDE YAYIMLANMIŞ ROKETLERİN DÜŞÜŞÜ
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (docs/scofield/raw/OH/V310/uzay-onarim/surukleme_kiyas.json): plato
# eğrisi Mach 2'deki değerinden Mach 5'e kadar yalnız %11 düşer; aynı aralıkta
# yayımlanmış araçların C_D'si %30–50 düşer. Kaynaklar (22 Ara 2026):
#   * Aerobee 150A taşıyıcı: Pressly ve ark., "Sounding Rockets" Ek A Şek. 1
#     (s. 58), open-aerospace/Aerobee-150 sayısallaştırması;
#   * Apache: Nike-Apache Performance Handbook, NASA GSFC 1966 (NTRS
#     19670015760), "Apache Drag Coefficients, Case 1" (süzülme ve itkili);
#   * V-2: Sutton & Biblarz 9. bs. Şekil 4-4 (alfa = 0, motor kapalı).
# Çizelge: her aracın C_D(M)/C_D(2) oranının araç ortalaması (itkili ve
# süzülme bir araç sayılır; V-2 verisi Mach 5,3'te biter). Mach 6'dan sonra
# son değer tutulur (Apache çizelgesi 7–8'de düzleşir). Mach 2'nin ALTI ve
# Mach 2'deki değer değişmez. Uçlar: Aerobee 0,50 — Apache 0,70 (M = 5);
# yani tek bir araç için belirsizlik ±%17'dir ve kullanıcının C_D0'ıyla
# çarpılır.
# Kaynak durumu (26 Ara 2026): Apache satırları NASA belgesinin metninden,
# Aerobee satırları sayısallaştırmanın CSV'sinden okundu; Pressly'nin kendi
# şekli ile V-2 şekli yeniden okunmadı (kaynak doğrulanmadı).
CD_DECAY_FROM_MACH = 2.0
CD_SUPERSONIC_DECAY = (
    (2.0, 1.000), (2.5, 0.894), (3.0, 0.811), (3.5, 0.744), (4.0, 0.686),
    (4.5, 0.639), (5.0, 0.597), (5.5, 0.551), (6.0, 0.522))
DRAG_CURVE_PLATEAU = 'plateau'
DRAG_CURVE_PUBLISHED = 'published_decay'
DRAG_CURVES = (DRAG_CURVE_PLATEAU, DRAG_CURVE_PUBLISHED)
#: Adı verilmeyen çağrının eğrisi (3.1.0'dan beri yayımlanmış düşüş; ürün
#: sahibinin kararı). Tek gerçek uçuş kıyası bu eğriyi DESTEKLEMEDİ: NASA
#: 14.28 GT'nin (NTRS 19660015111, dönü kamalı kanat) ölçülen tepesine göre
#: +%5,0/+%7,3, plato −%3,3/+%0,5 (iki sönme kütlesi). Plato
#: ``drag_curve='plateau'`` ile istenebilir.
DRAG_CURVE_DEFAULT = DRAG_CURVE_PUBLISHED


def drag_coefficient_mach(mach, cd0, curve=None):
    """Mach'a bağlı eksenel katsayı — çözücünün okuduğu TEK işlev (V310).

    ``curve``: ``DRAG_CURVES``; None → ``DRAG_CURVE_DEFAULT``. ``plateau`` =
    ``_drag_coefficient_mach`` (değişmedi). ``published_decay`` Mach 2'nin
    üstünde ``CD_SUPERSONIC_DECAY`` çizelgesiyle iner; altında iki eğri
    aynıdır.
    """
    curve = DRAG_CURVE_DEFAULT if curve is None else curve
    if curve not in DRAG_CURVES:
        raise ValueError(f'curve {DRAG_CURVES} içinden olmalı ({curve!r})')
    m = max(float(mach), 0.0)
    if curve == DRAG_CURVE_PLATEAU or m <= CD_DECAY_FROM_MACH:
        return _drag_coefficient_mach(mach, cd0)
    return (_drag_coefficient_mach(CD_DECAY_FROM_MACH, cd0)
            * float(np.interp(m, [p[0] for p in CD_SUPERSONIC_DECAY],
                              [p[1] for p in CD_SUPERSONIC_DECAY])))


#: Çizelgedeki araçların ortalamadan en büyük uzaklığı (M = 5: Aerobee 150A
#: 0,50, Apache 0,70, ortalama 0,597): tek bir aracın C_D belirsizliği.
CD_DECAY_SPREAD = 0.17
#: Eğrinin yayımlanmış tepelerle bütün kıyasları (26 Ara 2026; süzülüş,
#: sönme durumundan tepeye). Hepsi yazılır, seçilmez: el kitabı satırları
#: NASA'nın HESABIDIR ve Apache çizelgenin üç aracından biridir (bağımsız
#: değil); tek ölçülen uçuşta eğri tepeyi FAZLA verir. Aralıklar iki sönme
#: kütlesinden. Hata yüzdeleri: (bu eğri, neredeyse sabit katsayı).
_EL_KITABI = 'NASA GSFC X-721-66-569, Drag Case 1'
DRAG_CURVE_COMPARISONS = tuple(
    {'case': v[0], 'kind': v[1], 'source': v[2], 'published_apogee_m': v[3],
     'apogee_error_percent': v[4], 'constant_cd_error_percent': v[5]}
    for v in (
        ('Apache, 80 deg, 60 lb', 'published_calculation', _EL_KITABI,
         199100.5, [-1.4, -1.4], [-6.0, -6.0]),
        ('Apache, 80 deg, 80 lb', 'published_calculation', _EL_KITABI,
         176223.2, [-1.0, -1.0], [-5.1, -5.1]),
        ('Apache, 85 deg, 60 lb', 'published_calculation', _EL_KITABI,
         212267.6, [-1.0, -1.0], [-5.2, -5.2]),
        ('Apache, 85 deg, 80 lb', 'published_calculation', _EL_KITABI,
         187679.4, [-0.7, -0.7], [-4.4, -4.4]),
        ('Nike Apache NASA 14.28 GT', 'measured_flight',
         'NASA GSFC X-721-66-85', 144424.9, [5.0, 7.3], [-3.3, 0.5])))


def supersonic_drag_block(max_mach, curve=None):
    """Mach 2'yi geçen uçuşun sürükleme künyesi (3.1.0, Z4/K7) ya da None.

    İki çözücü de aynı işlevden yayımlar: hangi eğri uçtu, nereden sonra
    geçerli ve tek bir araçta ne kadar sapabilir.
    """
    if max_mach is None or not float(max_mach) > CD_DECAY_FROM_MACH:
        return None
    curve = DRAG_CURVE_DEFAULT if curve is None else curve
    blok = {'curve': curve, 'from_mach': CD_DECAY_FROM_MACH,
            'max_mach': float(max_mach), 'cd_spread_fraction': None}
    if curve == DRAG_CURVE_PUBLISHED:
        blok['cd_spread_fraction'] = CD_DECAY_SPREAD
        blok['basis'] = (
            'above Mach 2 the drag coefficient follows the mean decrease of '
            'three published vehicles: Aerobee 150A (Pressly et al., '
            'Sounding Rockets, App. A Fig. 1, as digitised by '
            'open-aerospace), Apache (NASA GSFC '
            'X-721-66-569, Drag Case 1) and V-2 (Sutton & Biblarz 9th ed., '
            'Fig. 4-4). A single vehicle lies within about 17% of that mean '
            'at Mach 5. Compared with five published apogees: about 1% low '
            'in the four Apache handbook calculations (Apache is one of the '
            'three vehicles), 5 to 7% high in the one measured flight (NASA '
            '14.28 GT). With a nearly constant coefficient the same five are '
            '4 to 6% low, and between 3% low and 1% high.')
        blok['comparisons'] = [dict(k) for k in DRAG_CURVE_COMPARISONS]
    else:
        blok['basis'] = (
            'above Mach 2 the drag coefficient is held almost constant '
            '(plateau curve). Published vehicles fall by 30 to 50% between '
            'Mach 2 and 5, so this run underestimates speed and apogee.')
    return blok


# V310/UZAY-ONARIM (kalem 2) — KANAT BASINÇ MERKEZİ ÇEYREK VETERDE KALIR.
# Doğrusal süpersonik kuram düzgün yüklü kanatta basınç merkezini veter
# ortasına koyar ((βA − 2/3)/(2βA − 1); Niskanen 2013 §3.2.2) ve Mach 5'i geçen
# araçta marjı ~0,2 kalibre büyütürdü. DENENDİ, ÖLÇÜYLE REDDEDİLDİ: Aerobee
# 150A taşıyıcının yayımlanmış basınç merkezine göre (Pressly ve ark. Ek A
# Şek. 3) bugünkü model M 3–5'te −0,06 … +0,01 kalibre, o model +0,33 … +0,40
# kalibre (İYİMSER) sapıyor. Kanıt: docs/scofield/raw/OH/V310/uzay-onarim/
# aerobee_basinc_merkezi.py; bekçi tests/test_v310_uzay_onarim_ucus.py.


# ---------------------------------------------------------------------------
# Barrowman aerodinamiği
# ---------------------------------------------------------------------------

class BarrowmanAero:
    """Gövde+kanat için C_Nα [1/rad] ve CP konumu (burundan) [m].

    Barrowman (1967) lineer teorisi; referans alan gövde kesiti π·d²/4.
    """

    def __init__(self, body_diameter, nose_length, body_length,
                 nose_type='ogive', fin_count=4, fin_root_chord=0.0,
                 fin_tip_chord=0.0, fin_span=0.0, fin_sweep=0.0,
                 fin_position=None):
        """
        Args:
            body_diameter: gövde çapı d [m]
            nose_length: burun uzunluğu [m]
            body_length: TOPLAM araç uzunluğu (burun dahil) [m]
            nose_type: 'ogive' | 'conical' | 'parabolic'
            fin_count: kanat sayısı (3 veya 4)
            fin_root_chord/tip_chord/span: kanat kök/uç veteri, açıklık [m]
            fin_sweep: kök hücum kenarından uç hücum kenarına eksenel
                       kayma m_sweep [m]
            fin_position: kanat kök hücum kenarının burundan mesafesi [m]
                          (None → kuyruğa dayalı: L − c_root)
        """
        self.d = float(body_diameter)
        self.S_ref = np.pi * self.d ** 2 / 4.0
        self.L = float(body_length)

        # --- Burun (Barrowman: tüm burun tipleri için C_Nα = 2/rad) ---
        cn_nose = 2.0
        xcp_factor = {'conical': 2.0 / 3.0, 'ogive': 0.466,
                      'parabolic': 0.5}.get(nose_type, 0.466)
        xcp_nose = xcp_factor * float(nose_length)

        # --- Kanatlar (varsa) ---
        cn_fins, xcp_fins = 0.0, 0.0
        self._fin_aspect = None          # kanat yoksa geometri de YOK
        self._fin_cos_gamma = None
        if fin_count and fin_span > 0 and fin_root_chord > 0:
            n = int(fin_count)
            s = float(fin_span)
            cr, ct = float(fin_root_chord), float(fin_tip_chord)
            m = float(fin_sweep)
            xf = (self.L - cr) if fin_position is None else float(fin_position)
            # Orta-veter hattı uzunluğu l (hücum kenarı süpürmesiyle)
            l_mid = np.sqrt(s ** 2 + (m + (ct - cr) / 2.0) ** 2)
            cn_fins = (4.0 * n * (s / self.d) ** 2) / \
                (1.0 + np.sqrt(1.0 + (2.0 * l_mid / (cr + ct)) ** 2))
            # ÖH D24 / OH-D23-17 — sıkıştırılabilirlik çarpanının GEOMETRİSİ.
            # Yukarıdaki payda, Niskanen eq. (3.40)'ın β = 1 hâlidir; oradaki
            # boyutsuz sayı Q = s²/(A_fin·cos Γ_c)'dir. Koddaki
            # 2·l_orta/(c_r+c_t) ifadesiyle ÖZDEŞTİR (A_fin = s(c_r+c_t)/2,
            # cos Γ_c = s/l_orta konunca; cebirsel kanıt
            # docs/scofield/raw/OH/D24/termo-ucus/a1/turetim.py). Çarpanın
            # sonlu-açıklık olması için bu iki büyüklük SAKLANIR — eskiden
            # çarpan yalnız Mach'ı görüyor ve 2-B oran uyguluyordu.
            a_fin = s * (cr + ct) / 2.0          # BİR kanadın alanı [m²]
            self._fin_aspect = float(s * s / a_fin)      # AR_f = s²/A_fin [-]
            self._fin_cos_gamma = float(s / l_mid)       # cos Γ_c [-]
            # Gövde girişim faktörü
            R_body = self.d / 2.0
            cn_fins *= 1.0 + R_body / (s + R_body)
            # Kanat CP'si (Barrowman standart ifadesi)
            xcp_rel = (m * (cr + 2.0 * ct)) / (3.0 * (cr + ct)) \
                + (1.0 / 6.0) * (cr + ct - cr * ct / (cr + ct))
            xcp_fins = xf + xcp_rel

        self.cn_alpha = cn_nose + cn_fins            # [1/rad], M→0 (Barrowman)
        self.x_cp = (cn_nose * xcp_nose + cn_fins * xcp_fins) / self.cn_alpha
        self.cn_alpha_nose, self.cn_alpha_fins = cn_nose, cn_fins
        self._xcp_nose, self._xcp_fins = xcp_nose, xcp_fins

    def at_mach(self, mach):
        """(C_Nα, x_cp) ikilisini verilen Mach'ta döndürür (F059 düzeltmesi).

        Kanat terimi _fin_compressibility_factor(M) ile ölçeklenir; burun terimi
        (narin-cisim, C_Nα=2) Mach'tan bağımsız kalır. Kanat payı değiştiği için
        ağırlıklı CP de Mach'a bağlıdır: süpersonikte kanat etkinliği düşer →
        CP burna doğru kayar → statik marj AZALIR. Eski kod tüm Mach'larda
        sabit C_Nα kullanıp süpersonik kararlılığı fazla iyimser gösteriyordu.

        ``self.cn_alpha`` / ``self.x_cp`` M→0 (sıkıştırılamaz Barrowman)
        değerleri olarak KALIR — statik marj konvansiyon gereği düşük hızda
        beyan edilir ve raporlanan sayı eskisiyle birebir aynıdır.
        """
        if self.cn_alpha_fins <= 0.0:
            # Kanat yok: düzeltilecek terim de yok. (Burun narin-cisim
            # terimi Mach'tan bağımsızdır.)
            return self.cn_alpha, self.x_cp
        k = _fin_compressibility_factor(mach, self._fin_aspect,
                                        self._fin_cos_gamma)
        cn_fins = self.cn_alpha_fins * k
        cn = self.cn_alpha_nose + cn_fins
        if cn <= 0.0:
            return self.cn_alpha, self.x_cp
        x_cp = (self.cn_alpha_nose * self._xcp_nose
                + cn_fins * self._xcp_fins) / cn
        return cn, x_cp

    def static_margin(self, x_cg, mach=0.0):
        """Statik marj [kalibre]: (x_cp − x_cg)/d. Pozitif → kararlı.

        mach verilirse o Mach'taki sıkıştırılabilirlik düzeltmeli CP kullanılır
        (varsayılan 0 → sıkıştırılamaz Barrowman, eski davranışla birebir).
        """
        if mach:
            _, x_cp = self.at_mach(mach)
        else:
            x_cp = self.x_cp
        return (x_cp - x_cg) / self.d


# ---------------------------------------------------------------------------
# Quaternion yardımcıları (skaler-önce, birim)
# ---------------------------------------------------------------------------

def _quat_to_dcm(q):
    """Gövde→atalet dönüşüm matrisi."""
    w, x, y, z = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])


def _quat_derivative(q, omega_body):
    """q̇ = ½·q⊗[0,ω] — Hamilton çarpımı, vektör kısmı w·ω + v×ω.

    Dikkat: ters sıra (½·ω⊗q) çapraz terimlerin işaretini çevirir ve yalnız
    dönme ekseni fırlatma quaternion'ının ekseniyle paralelken aynı sonucu
    verir; düzlem-dışı rüzgârda yön asimetrisi yaratır (2026-07-13 bulgusu).
    """
    w, x, y, z = q
    p, qy, r = omega_body
    return 0.5 * np.array([
        -x * p - y * qy - z * r,
        w * p + y * r - z * qy,
        w * qy + z * p - x * r,
        w * r + x * qy - y * p,
    ])


def _quat_from_elevation_azimuth(elevation_deg, azimuth_deg):
    """Gövde +x'ini verilen yükseliş/azimut doğrultusuna çeviren quaternion.

    elevation 90° = dik atış. Azimut kuzeyden saat yönünde ölçülür.

    F167: hedef vektör SAĞ-ELLİ entegrasyon çerçevesinde (E,N,U) yazılır —
    doğu = cosθ·sin(az), kuzey = cosθ·cos(az). (Eski (N,E,U) sırasında
    bileşenler yer değiştirmişti; sayısal sonuç aynıydı ama çerçeve sol-elliydi.)
    """
    el = np.radians(elevation_deg)
    az = np.radians(azimuth_deg)
    # Hedef doğrultu (atalet, E,N,U)
    target = np.array([np.cos(el) * np.sin(az),
                       np.cos(el) * np.cos(az),
                       np.sin(el)])
    xb = np.array([1.0, 0.0, 0.0])
    v = np.cross(xb, target)
    c = float(np.dot(xb, target))
    if np.linalg.norm(v) < 1e-12:
        return np.array([1.0, 0, 0, 0]) if c > 0 else np.array([0.0, 0, 1, 0])
    s = np.sqrt((1.0 + c) * 2.0)
    q = np.array([s / 2.0, v[0] / s, v[1] / s, v[2] / s])
    return q / np.linalg.norm(q)


# ---------------------------------------------------------------------------
# Coriolis ivmesi (dönen teğet düzlem)
# ---------------------------------------------------------------------------

def _coriolis_acceleration(v_enu, cos_lat, sin_lat):
    """Coriolis fiktif ivmesi a = −2·Ω × v_rel, (E,N,U) çerçevesinde.

    F167 (v2.6.2 fizik denetimi): entegrasyon çerçevesi artık BAŞTAN sağ-elli
    (E,N,U) olduğu için buradaki eski "geçici (E,N,U)'ya taşı, hesapla, (N,E,U)
    sırasına geri döndür" takası kaldırıldı — çapraz çarpım doğrudan çerçevenin
    kendisinde yapılıyor. Sayısal sonuç birebir aynıdır (takas ortonormal bir
    permütasyondu); kazanç, modülün geri kalanındaki çapraz çarpımların
    (M=r×F, ω×Iω, quaternion kinematiği) artık AYNI el-yönünü paylaşmasıdır.

    Ω yerel bileşenleri enlem φ'de (E,N,U): (0, Ω·cosφ, Ω·sinφ). Ekvatorda
    (φ=0) yatay bileşen maksimum → dik atışta Coriolis en güçlü. v_rel serbest
    uçuşta aracın atalet hızıdır (rüzgâr değil); merkezkaç/taşıma hızı BURADA
    yok (merkezkaç WGS84 yerçekimine katlanmış, taşıma hızı kapsam dışı).

    Args:
        v_enu: hız vektörü (vE, vN, vU) [m/s]
        cos_lat, sin_lat: enlem φ'nin kosinüs/sinüsü (önhesaplı)
    Returns:
        (E,N,U) çerçevesinde Coriolis ivmesi [m/s²]
    """
    omega_enu = OMEGA_EARTH * np.array([0.0, cos_lat, sin_lat])
    return -2.0 * np.cross(omega_enu, np.asarray(v_enu, dtype=float))


def _alpha_deg_series(q, v, wind):
    """Hücum açısı α [°] zaman serisi — vektörleştirilmiş (F163).

    ``_derivatives`` içindeki skaler α tanımının birebir aynısı, N nokta için
    tek seferde: u = v − w_rüzgâr (atalet), u_b = C(q)ᵀ·u (gövde),
    α = atan2(‖(u_b,y, u_b,z)‖, |u_b,x|). |u| ≤ 0.5 m/s'de α = 0 — çözücüdeki
    aerodinamik eşiğin AYNISI (o hızın altında dinamik basınç ihmal edilir).

    Args:
        q: 4×N gövde→atalet quaternion (skaler-önce), normalize edilmemiş olabilir
        v: 3×N atalet hızı [m/s] (entegrasyon çerçevesi)
        wind: (3,) hava-kütlesi hızı [m/s] (entegrasyon çerçevesi)
    """
    q = np.atleast_2d(np.asarray(q, dtype=float))
    v = np.atleast_2d(np.asarray(v, dtype=float))
    nrm = np.linalg.norm(q, axis=0)
    nrm = np.where(nrm > 0.0, nrm, 1.0)
    w, x, y, z = q[0] / nrm, q[1] / nrm, q[2] / nrm, q[3] / nrm
    u = v - np.asarray(wind, dtype=float).reshape(3, 1)
    u0, u1, u2 = u[0], u[1], u[2]
    # C = _quat_to_dcm(q) bileşenleri (gövde→atalet); u_b = Cᵀ·u
    c00 = 1 - 2 * (y * y + z * z)
    c01 = 2 * (x * y - w * z)
    c02 = 2 * (x * z + w * y)
    c10 = 2 * (x * y + w * z)
    c11 = 1 - 2 * (x * x + z * z)
    c12 = 2 * (y * z - w * x)
    c20 = 2 * (x * z - w * y)
    c21 = 2 * (y * z + w * x)
    c22 = 1 - 2 * (x * x + y * y)
    ub0 = c00 * u0 + c10 * u1 + c20 * u2
    ub1 = c01 * u0 + c11 * u1 + c21 * u2
    ub2 = c02 * u0 + c12 * u1 + c22 * u2
    alpha = np.degrees(np.arctan2(np.hypot(ub1, ub2), np.abs(ub0)))
    return np.where(np.linalg.norm(u, axis=0) > 0.5, alpha, 0.0)


# ---------------------------------------------------------------------------
# 6-DOF çözücü
# ---------------------------------------------------------------------------

def _mk_warning(code, severity='warning', **params):
    """Uyarı sözleşmesi: ``{code, params, severity}`` (bkz. safety_analysis)."""
    return {'code': code, 'params': params, 'severity': severity}


#: Kararlılık hükmünün statik marj eşiği [kalibre]: dolu ve boş marj bunun
#: ÜSTÜNDE olmalı (``stable`` / ``stability_verdict_code``). V307/FS-UÇUŞ:
#: Fırlatma Sahası kanat önerisi aynı eşiği okur (tek tanım, kural #11).
#: Kaynak (V307/FS-UÇUŞ-2 A2): Niskanen, OpenRocket tech. doc. 2013 §2.4
#: s.12, "1-2 kalibre" kuralının alt ucu (launch_site_flight künyesi).
#: Yeri bilerek burada: formal/registry.json Lean çapaları (satır 307/479/482)
#: kaymasın diye çapalardan sonra.
STATIC_MARGIN_MIN_CAL = 1.0


def stability_verdict_code(stable, sm_full, sm_empty, max_alpha_deg):
    """``stable`` hükmünün ADLI karşılığı (V306/UÇUŞ-2, tek kural).

    ``stable`` None ise hüküm verilmemiştir ('not_evaluated'); aksi hâlde
    hangi koşulun hükmü belirlediği söylenir: statik marj (dolu ya da boş)
    1 kalibrenin altında/eşit, ya da q penceresindeki α doğrusal model
    sınırını (ALPHA_LINEAR_LIMIT_DEG) aşmış. ``stable`` ile aynı koşullardan
    türetilir; uç hükmü geri çektiğinde (aero bandı, beyanlı geometri) aynı
    işlevle yeniden çağrılır.
    """
    if stable is None:
        return 'not_evaluated'
    if not (sm_full > STATIC_MARGIN_MIN_CAL and sm_empty > STATIC_MARGIN_MIN_CAL):
        return 'static_margin_at_or_below_1_cal'
    if not (max_alpha_deg is not None
            and max_alpha_deg < ALPHA_LINEAR_LIMIT_DEG):
        return 'alpha_above_linear_limit'
    return 'stable'


def rail_exit_sample(t, position, rail_length, t_burn):
    """Ray çıkışı örneği (V307/ONARIM2-UÇUŞ-PANEL, M7-UCUS-10).

    Konum normunun ray boyunu İLK aştığı çözüm örneğinin indeksi; yalnız
    yanma içinde (t < t_burn) — ray fazı itki altındadır (``on_rail``
    koşulu). Tanım ``six_dof_slosh`` çalkantı taramasının "Ray çıkışı" anıyla
    aynıdır (aynı örnek, aynı sayı). Ray yanma içinde aşılmadıysa ``None``.
    """
    if position.size == 0:
        return None
    dist = np.linalg.norm(position, axis=0)
    idx = np.nonzero(dist >= rail_length)[0]
    if idx.size and t[idx[0]] < t_burn:
        return int(idx[0])
    return None


#: Ray çıkışı okumasında çözüm örneği ile ray ucu arasındaki kabul edilen
#: fark [ray boyunun kesri]; aşılırsa iki örnek arasında ara değer alınır.
#: %0,5 mesafe farkı sabit ivmede hızda en çok %0,25'tir (v² ∝ mesafe).
RAIL_EXIT_SAMPLE_TOL = 0.005


def rail_exit_state(t, position, velocity, altitude, quaternion, wind_i,
                    alpha_deg, rail_length, t_burn):
    """Aracın ray ucundan geçtiği andaki okuma (v3.1.0) ya da ``None``.

    ``rail_exit_sample`` rayı aşan İLK çözüm örneğini verir. Rüzgâr 0 iken
    çözücü o bölgede en uzun adımla (0,1 s) ilerler ve örnek ray ucundan
    metrelerce ötede olabilir: 25 kN sıvı örnekte 5 m'lik ray için 6,99 m'deki
    hız (21,7 m/s) "ray çıkış hızı" diye yayımlanıyordu; doğrusu 18,3 m/s.
    Örnek ray ucuna ``RAIL_EXIT_SAMPLE_TOL``dan yakınsa örneğin kendisi
    okunur; değilse rayın iki yanındaki örnekler arasında, yol boyunca sabit
    ivmeyle (v² mesafeyle doğrusal) ray ucuna inilir. Yörünge DEĞİŞMEZ, bu
    yalnız okumadır.

    ``position`` ve ``velocity`` aynı çerçevededir; hücum açısı rayda kilitli
    tutumla (rayda kalan son örnek) ve ray doğrultusundaki hızla hesaplanır,
    bu yüzden ``velocity`` ve ``wind_i`` entegrasyon çerçevesinde verilir.
    """
    i = rail_exit_sample(t, position, rail_length, t_burn)
    if i is None:
        return None
    dist = np.linalg.norm(position, axis=0)
    speed = np.linalg.norm(velocity, axis=0)
    if i == 0 or dist[i] - rail_length <= RAIL_EXIT_SAMPLE_TOL * rail_length:
        return {'time_s': float(t[i]), 'speed_m_s': float(speed[i]),
                'altitude_m': float(altitude[i]),
                'alpha_deg': float(alpha_deg[i]) if alpha_deg.size else None}
    d0, d1, v0, v1 = dist[i - 1], dist[i], speed[i - 1], speed[i]
    f = (rail_length - d0) / (d1 - d0)
    v = float(np.sqrt(v0 ** 2 + f * (v1 ** 2 - v0 ** 2)))
    # sabit ivmede süre = 2·yol / (v_baş + v_son); adımın kendi süresine oranla
    t_exit = float(t[i - 1] + (t[i] - t[i - 1]) * f * (v0 + v1) / (v0 + v))
    v_vec = v * _quat_to_dcm(quaternion[:, i - 1])[:, 0:1]
    alpha = _alpha_deg_series(quaternion[:, i - 1:i], v_vec, wind_i)
    return {'time_s': t_exit, 'speed_m_s': v,
            'altitude_m': float(altitude[i - 1]
                                + f * (altitude[i] - altitude[i - 1])),
            'alpha_deg': float(alpha[0])}


def _require_finite(**values):
    """Sonlu-değer kapısı (Faz 5 / B7) — sonlu değilse ``ValueError``.

    ÖLÇÜLDÜ (HEAD 9d3728e): ``thrust = NaN`` ile kurulan çözücüde
    ``solve(t_max=400)`` 60 saniyede DÖNMEDİ (``timeout`` çıkış kodu 124);
    sağlıklı çağrı 0,09 s sürüyor. Sebep: NaN türevler RK45'in adım kabul
    ölçütünü hiçbir zaman sağlamaz, adım sonsuza kadar küçülür. Tek istek
    bir işçi iş parçacığını süresiz tutar (masaüstü paketinde kilitlenme).

    Eski muhafız (``if not thrust or not burn_time``) bunu yakalamıyordu:
    ``not float('nan')`` Python'da ``False``'tur, yani NaN "verilmiş geçerli
    değer" sayılıyordu. Flask'ın JSON çözümleyicisi de ``NaN``/``Infinity``
    literallerini kabul ediyor, yani girdi uçtan gelebiliyor.
    """
    bad = []
    for name, value in values.items():
        if value is None:
            bad.append(f"{name}=None")
            continue
        try:
            f = float(value)
        except (TypeError, ValueError):
            bad.append(f"{name}={value!r}")
            continue
        if not np.isfinite(f):
            bad.append(f"{name}={f!r}")
    if bad:
        raise ValueError(
            "6-DOF çözücüsü sonlu olmayan girdiyle çağrıldı: " + ", ".join(bad))


# V307/AĞIRLIK-MERKEZİ: ağırlık merkezi kalan itici kütlesine göre tablo
# olarak verildiğinde (``x_cg_table``; kurucu ``flight_vehicle.component_cg``)
# yayımlanan kaynak adı ve tablonun nokta sınırı (kapı; HRMA seçimi). Kesir
# tahmininin sabitleriyle (CG_ASSUMED_*) aynı blokta DEĞİL: o bloğun altındaki
# satırlar Lean bağlarına (formal/registry.json) bağlı, kaydırılmaz.
CG_SOURCE_COMPONENTS = 'components'
CG_TABLE_POINT_LIMIT = 257


def _cg_tablosu(tablo, m_prop, L):
    """``x_cg_table`` kapısı → (kalan itici [kg] artan, x_cg [m]) dizileri.

    Fail-closed: biçim, nokta sayısı, sonluluk, kesin artan kütle ekseni,
    uçların 0 ve ``m_prop``a oturması, ağırlık merkezinin gövde içinde
    (0, L] olması; uymazsa ValueError (dışdeğerleme, kırpma yok).
    """
    if not isinstance(tablo, dict) or set(tablo) - {'inertia_kg_m2'} != {
            'propellant_kg', 'x_cg_m'}:
        raise ValueError("x_cg_table {'propellant_kg': [...], 'x_cg_m': [...]} "
                         "olmalı")
    P = np.asarray(tablo['propellant_kg'], dtype=float)
    X = np.asarray(tablo['x_cg_m'], dtype=float)
    if P.ndim != 1 or P.shape != X.shape or not (
            2 <= P.size <= CG_TABLE_POINT_LIMIT):
        raise ValueError(f"x_cg_table 2..{CG_TABLE_POINT_LIMIT} eşit uzunlukta "
                         "nokta ister")
    if not (np.all(np.isfinite(P)) and np.all(np.isfinite(X))):
        raise ValueError("x_cg_table sonlu olmayan sayı taşıyor")
    if np.any(np.diff(P) <= 0.0) or P[0] != 0.0 or \
            abs(P[-1] - m_prop) > 1e-9 * max(m_prop, 1.0):
        raise ValueError("x_cg_table kütle ekseni 0'dan itici kütlesine kesin "
                         "artan olmalı")
    if np.any(X <= 0.0) or np.any(X > L):
        raise ValueError("x_cg_table ağırlık merkezi gövde içinde (0, L] olmalı")
    return P, X


def _atalet_tablosu(tablo, P):
    """``x_cg_table['inertia_kg_m2']`` (isteğe bağlı) → dizi ya da None."""
    if tablo.get('inertia_kg_m2') is None:
        return None
    I = np.asarray(tablo['inertia_kg_m2'], dtype=float)
    if I.shape != P.shape or not np.all(np.isfinite(I)) or np.any(I <= 0.0):
        raise ValueError("x_cg_table atalet dizisi kütle ekseniyle aynı "
                         "uzunlukta, sonlu ve pozitif olmalı")
    return I


class SixDOFTrajectory:
    def __init__(self, aero, dry_mass, propellant_mass,
                 thrust_curve=None, thrust=None, burn_time=None,
                 x_cg_full=None, x_cg_empty=None,
                 cd0=0.5, wind_speed=0.0, wind_direction_deg=0.0,
                 launch_elevation_deg=90.0, launch_azimuth_deg=0.0,
                 latitude_deg=None, coriolis=True, launch_altitude=0.0,
                 nozzle_exit_area=None, thrust_reference_pressure=None,
                 rail_length=None, roll_damping=0.05, components=None,
                 slosh_tanks=None, x_cg_table=None, drag_curve=None):
        """
        Args:
            aero: BarrowmanAero örneği
            dry_mass / propellant_mass: kg
            thrust_curve: {'time': [...], 'thrust': [...]} (transient çıktısı)
                          ya da None → sabit thrust/burn_time kullanılır
            x_cg_full/empty: dolu/boş CG konumu (burundan) [m];
                             None → 0.55·L / 0.5·L kaba tahmini
            cd0: subsonik eksenel katsayı
            wind_speed: yatay rüzgâr [m/s]; wind_direction_deg RÜZGÂRIN
                        GELDİĞİ yön (meteoroloji konvansiyonu, kuzeyden)
            latitude_deg: atış sahası enlemi [°] — Coriolis ivmesinin gücünü
                          ve yerel yerçekimini belirler. VERİLMEZSE (None)
                          Coriolis KENDİLİĞİNDEN KAPANIR ve uyarı üretilir:
                          eski varsayılan 0.0 idi, yani enlem bilgisi olmayan
                          her kullanıcı sessizce EKVATOR (maksimum yatay
                          Coriolis) alıyordu — 39.9°N sahada sürüklenme %30.5
                          fazla çıkıyordu (F060).
            coriolis: True → serbest uçuşta −2·Ω×v Coriolis ivmesi entegre
                      edilir (enlem verilmişse). False → kapalı
                      (izotropi/karşılaştırma senaryoları ve düz-Dünya geriye
                      dönük davranışı için).
            launch_altitude: fırlatma sahası rakımı (deniz seviyesinden) [m].
                      Atmosfer MUTLAK irtifanın fonksiyonudur (USSA 1976); eski
                      kod her sahayı deniz seviyesinde varsayıyordu ve 1500 m
                      rakımlı sahada apojeyi %7.65 EKSİK tahmin ediyordu (F023).
            nozzle_exit_area: nozul çıkış alanı A_e [m²] — verilirse itki
                      ortam basıncıyla düzeltilir: F(h) = F_ref +
                      (P_ref − P_amb(h))·A_e (Sutton & Biblarz Böl.3).
                      None → eski davranış (irtifadan bağımsız sabit itki).
            thrust_reference_pressure: verilen itki eğrisinin ölçüldüğü ortam
                      basıncı [Pa]; None → saha rakımındaki USSA 1976 basıncı
                      (deniz seviyesi test standı varsayımı yerine sahanın
                      kendi basıncı).
            rail_length: atış rayı boyu [m] — ray üstünde tutum kilitli;
                         None -> VERİLMEDİ, DEFAULT_RAIL_LENGTH_M kullanılır
                         ve ``solve()`` ``rail_length_source='default'`` der
            roll_damping: pasif roll sönüm katsayısı
            components: opsiyonel bileşen listesi
                        [{'mass': kg, 'x': m (burundan), 'propellant': bool}];
                        verilirse pitch/yaw ataleti nokta-kütle toplamı +
                        gövde ince-silindir düzeltmesiyle kurulur (bkz.
                        _inertia). None → tekdüze narin-gövde modeli
                        (geriye dönük birebir aynı sonuç).
            slosh_tanks: V307/K2 — tank çalkantısı bağlama (CALKANTI §B,
                        sözleşme ``six_dof_slosh.SloshBaglama``):
                        [{"tank_id", "x_tank_taban_m", "tablo": SloshTablo,
                          "m_t": {"t": [...], "m": [...]} | None,
                          "zeta_ek": float | None}]. None/[] → çalkantı yok,
                        durum vektörü 13, sonuç bugünkü 6-DOF ile BİT-AYNI.
            drag_curve: ``DRAG_CURVES`` (V310); None → ``DRAG_CURVE_DEFAULT``.
        """
        if drag_curve is not None and drag_curve not in DRAG_CURVES:
            raise ValueError(f'drag_curve {DRAG_CURVES} içinden olmalı '
                             f'({drag_curve!r})')
        self.drag_curve = drag_curve
        # B7 — SONLU-DEĞER KAPISI, çözücüye girmeden önce (fail-closed).
        # Kütle bölen olarak kullanılır (a = F/m), bu yüzden pozitiflik de
        # burada denetlenir; NaN kütle de aynı süresiz kilitlenmeyi yapar.
        _require_finite(dry_mass=dry_mass, propellant_mass=propellant_mass,
                        cd0=cd0, wind_speed=wind_speed,
                        wind_direction_deg=wind_direction_deg,
                        launch_elevation_deg=launch_elevation_deg,
                        launch_azimuth_deg=launch_azimuth_deg,
                        launch_altitude=launch_altitude or 0.0,
                        roll_damping=roll_damping)
        # ÖH D21 / OH-D19-24: ``rail_length=None`` artık "sonlu olmayan
        # girdi" değil "VERİLMEDİ" demektir (``latitude_deg`` ile aynı
        # sözleşme); verildiğinde sonluluk kapısı aynen işler.
        if rail_length is not None:
            _require_finite(rail_length=rail_length)
        if latitude_deg is not None:
            _require_finite(latitude_deg=latitude_deg)
        if nozzle_exit_area is not None:
            _require_finite(nozzle_exit_area=nozzle_exit_area)
        if thrust_reference_pressure is not None:
            _require_finite(thrust_reference_pressure=thrust_reference_pressure)
        if float(dry_mass) + float(propellant_mass) <= 0.0 or float(dry_mass) <= 0.0:
            raise ValueError(
                "6-DOF çözücüsü pozitif kuru kütle ister "
                f"(dry_mass={dry_mass!r}, propellant_mass={propellant_mass!r})")

        self.aero = aero
        self.m_dry = float(dry_mass)
        self.m_prop = float(propellant_mass)

        if thrust_curve is not None:
            # ÖH D17 / OH-D16-11 — TEK KAYNAK. Bu blok B3'te burada yazılmış,
            # D16'da düzlemsel çözücüye ``normalize_thrust_curve`` adıyla
            # taşınmış ama BURADAN çağrılmamıştı: iki kopya kaldı ve
            # ayrıştılar — buradaki kopya artan-olmayan zamanı, negatif itkiyi
            # ve sıfır impulsü KABUL ediyordu (kardeşi reddediyor). Artık tek
            # kural kümesi var. Atılan ``TrajectoryInputError`` bir
            # ``ValueError`` türevidir, yani ``ValueError`` yakalayan eski
            # çağıranların (bu ucun 400 dalı dâhil) davranışı değişmez;
            # yakalamayanlar alan adı taşıyan makine-okur gerekçeyi görür.
            t, F, impulse = normalize_thrust_curve(thrust_curve)
            self._t_thrust, self._F_thrust = t, F
            self.t_burn = float(t[-1])
            self._impulse = impulse
        else:
            # DİKKAT: ``not thrust`` NaN'ı yakalamaz (``not float('nan')`` =
            # False). Sonlu-değer kapısı bu yüzden AYRI çağrılır (B7).
            _require_finite(thrust=thrust, burn_time=burn_time)
            if not thrust or not burn_time:
                raise ValueError("thrust_curve yoksa thrust ve burn_time zorunlu")
            if float(burn_time) <= 0.0:
                raise ValueError(f"burn_time pozitif olmalı (burn_time={burn_time!r})")
            self._t_thrust = np.array([0.0, float(burn_time)])
            self._F_thrust = np.array([float(thrust), float(thrust)])
            self.t_burn = float(burn_time)
            self._impulse = float(thrust) * float(burn_time)

        # C1 (perf): birikimli impuls önhesabı. Eski _mass_at her türev
        # değerlendirmesinde O(N) trapz + 2 dizi allocation yapıyordu; A1'in
        # ~300 noktalık gerçek eğrisiyle bu solve boyunca binlerce kez koşar.
        # cum_impulse[i] = trapz(F[:i+1], t[:i+1]) → _mass_at O(log N) interp'e
        # düşer. ÇIKTI BİT-AYNI: segment alanı np.trapz ile BİREBİR aynı işlem
        # sırasında hesaplanır (d·(y0+y1)/2.0 — 0.5·(y0+y1)·d DEĞİL; ikisi 1 ULP
        # sapabilir). ≤128 nokta için sonuç np.trapz ile tam bit-aynı (numpy
        # np.sum blocksize=128 altında sıralı toplar = np.cumsum). Daha büyük
        # eğride pairwise-vs-sıralı toplamdan ≤3 ULP fark kalır (makine epsilon;
        # rtol=1e-5 çözücüde etkisiz). Bkz. test_six_dof_coriolis bit testi.
        _seg = (np.diff(self._t_thrust)
                * (self._F_thrust[1:] + self._F_thrust[:-1]) / 2.0)
        self._cum_impulse = np.concatenate(([0.0], np.cumsum(_seg)))

        L = aero.L
        # Verilen CG kullanılır (UI bileşen tablosu x_cg_full/x_cg_empty
        # gönderir); yoksa/0 ise kaba L kesri tahminine düşülür — 0 m (burun
        # ucu) fiziksel olarak anlamsız olduğundan eksik girdi sayılır.
        #
        # ÖH defter P4B3-07 — UYDURULAN CG ARTIK BEYAN EDİLİYOR.
        # Kararlılık hükmü (``stable``, ``static_margin_full/empty``)
        # DOĞRUDAN bu sayıdan çıkar; kesir tahmini kullanıldığında tüketici
        # hükmü ölçüm sanıyordu. ÖLÇÜLDÜ (27 Ağu 2026, d=10 cm / L=2 m):
        # CG verilmeyen koşum ile aynı CG açıkça verilen koşum BİREBİR aynı
        # çıktıyı üretiyordu (static_margin_full 5,199; uyarı listesi de
        # aynı) — çıktıda "cg" geçen tek alan yoktu (24 anahtar / 0 eşleşme).
        # Sayı DEĞİŞMEZ (fizik aynı); değişen tek şey KÜNYEDİR: kaynağı
        # (``x_cg_source``), değeri (``x_cg_full/empty``) ve tahmin bayrağı
        # (``x_cg_is_estimate``) ``solve()`` çıktısında yayımlanır.
        #
        # KANAL SEÇİMİ (bilinçli): kardeş desen eksik ENLEM için bir UYARI
        # kodu üretiyor (``warn.sixdof.coriolis_disabled_no_latitude``), ama
        # CG künyesi ALAN kanalından yayımlanıyor. İki sebep: (1) uç
        # (/api/six-dof-analysis) ``warnings``i hiç döndürmüyor, sabit bir
        # ``summary`` anahtar listesi seçiyor — yani uyarı kanalı bugün
        # tüketiciye ULAŞMIYOR; (2) her backend ``warn.*`` kodunun iki dilde
        # sözlük karşılığı olmak ZORUNDA (tests/test_i18n_common.py) ve
        # sözlük dosyası bu onarımın sahası dışında. Uç künyeyi taşımaya
        # başladığında uyarı kodu da eklenebilir (ÖH devir kalemi).
        _cg_full_verildi = bool(x_cg_full)
        _cg_empty_verildi = bool(x_cg_empty)
        self.x_cg_full = (float(x_cg_full) if x_cg_full
                          else CG_ASSUMED_FULL_FRACTION * L)
        self.x_cg_empty = (float(x_cg_empty) if x_cg_empty
                           else CG_ASSUMED_EMPTY_FRACTION * L)
        self.x_cg_source = (
            'supplied' if (_cg_full_verildi and _cg_empty_verildi)
            else 'assumed_length_fraction')
        self.x_cg_is_estimate = (self.x_cg_source != 'supplied')
        # V307/AĞIRLIK-MERKEZİ: bileşenlerden kurulan tablo (kalan itici
        # kütlesi → x_cg). Verilirse dolu/boş uçları tablodan, yanma boyunca
        # ``_cg_at`` tablodan okunur; elle verilen x_cg_full/empty ile
        # birlikte gelemez (kullanıcının değeri öncelikli, uçta seçilir).
        self._cg_tablo = None
        self._atalet_tablo = None
        if x_cg_table is not None:
            if _cg_full_verildi or _cg_empty_verildi:
                raise ValueError("x_cg_table ile x_cg_full/x_cg_empty birlikte "
                                 "verilemez")
            self._cg_tablo = _cg_tablosu(x_cg_table, self.m_prop, L)
            self._atalet_tablo = _atalet_tablosu(x_cg_table,
                                                 self._cg_tablo[0])
            self.x_cg_empty = float(self._cg_tablo[1][0])
            self.x_cg_full = float(self._cg_tablo[1][-1])
            self.x_cg_source = CG_SOURCE_COMPONENTS
            self.x_cg_is_estimate = True
        self.cd0 = float(cd0)
        # Rüzgârın GELDİĞİ yönden esen yatay rüzgâr vektörü (hava hareketi).
        # DİKKAT (F167): ``self.wind`` GERİYE DÖNÜK olarak (N,E,U) sırasındadır —
        # kardeş 2B modelle (trajectory_analysis._wind_vector) karşılaştıran
        # sözleşme testi wind[0]'ı KUZEY bileşeni kabul eder. Entegrasyon ise
        # sağ-elli (E,N,U) çerçevesinde yapıldığı için ``self._wind_i`` kullanılır;
        # ikisi aynı fiziksel vektörün iki bileşen sırasıdır.
        wd = np.radians(wind_direction_deg)
        self.wind = -float(wind_speed) * np.array([np.cos(wd), np.sin(wd), 0.0])
        self._wind_i = self.wind[list(_OUTPUT_ROW_ORDER)]   # (N,E,U) → (E,N,U)
        self.q0 = _quat_from_elevation_azimuth(launch_elevation_deg,
                                               launch_azimuth_deg)
        # ÖH D21 / OH-D19-24 — RAY BOYUNUN KAYNAĞI KÜNYELİ.
        # ``rail_length`` ray üstünde tutumu kilitler (:on_rail) ve
        # dolayısıyla erken uçuşun tamamını etkiler; verilmediğinde
        # kullanılan 5,0 m bir ÖLÇÜ değil depo varsayılanıdır ve
        # ``solve()`` çıktısında ``rail_length_m`` diye HİÇ AYRIM
        # YAPILMADAN yayımlanıyordu (ölçüldü: once.json K4 — üç vakanın
        # üçünde de ``rail_length_source`` yok).
        if rail_length is None:
            self.rail_length = float(DEFAULT_RAIL_LENGTH_M)
            self.rail_length_source = 'default'
        else:
            self.rail_length = float(rail_length)
            self.rail_length_source = 'supplied'
        self.roll_damping = float(roll_damping)

        self.warnings = []

        # --- Fırlatma sahası rakımı (F023) --------------------------------
        # Atmosfer MUTLAK irtifanın fonksiyonudur (USSA 1976 profil tanımı);
        # yer-üstü (AGL) yüksekliğin değil. Durum vektöründeki r[2] sahaya
        # göre ölçülür, atmosfere girerken launch_altitude eklenir.
        self.launch_altitude = float(launch_altitude or 0.0)
        # Sahanın kendi jeosentrik yarıçapı. Serbest-hava (ters kare) düzeltmesi
        # bu yarıçaptan ölçülür, çünkü ``self.g_surface`` ZATEN saha rakımındaki
        # değerdir (launch_site.local_gravity(lat, launch_altitude)); düzeltmeyi
        # deniz seviyesinden başlatmak rakımı İKİ KEZ saymak olurdu.
        self._r_site = R_EARTH + self.launch_altitude

        # Coriolis (dönen teğet düzlem). latitude_deg = atış sahası enlemi.
        # F060: enlem VERİLMEDİYSE Coriolis kapatılır. Eski varsayılan 0.0
        # (ekvator) yatay Coriolis'i MAKSİMUM yapıyordu ve enlem geçmeyen her
        # çağıran sessizce ekvator fiziği alıyordu; "bilinmeyen enlem" için
        # dürüst davranış, uydurma bir enlem seçmek değil, terimi kapatmaktır.
        self.coriolis = bool(coriolis)
        if latitude_deg is None:
            self.latitude_deg = None
            self._cos_lat = 0.0
            self._sin_lat = 0.0
            if self.coriolis:
                self.coriolis = False
                self.warnings.append(_mk_warning(
                    'warn.sixdof.coriolis_disabled_no_latitude', 'info'))
        else:
            self.latitude_deg = float(latitude_deg)
            _phi = np.radians(self.latitude_deg)
            self._cos_lat = float(np.cos(_phi))
            self._sin_lat = float(np.sin(_phi))

        # --- Yerel yerçekimi (F063) ---------------------------------------
        # Modül docstring'i "merkezkaç WGS84 normal yerçekimine katlanmıştır"
        # diyordu ama kod enlemden bağımsız 9.80665 kullanıyordu (beyan edilen
        # ama gerçekleşmeyen fizik). Enlem verilmişse taban g artık WGS84
        # Somigliana/serbest-hava değeridir (launch_site.local_gravity,
        # NIMA TR8350.2 Denk. 4-3). Ekvator/kutup farkı ±%0.27 → apojede aynı
        # mertebede sistematik sapma. Enlem yoksa 9.80665 (≈45° standart).
        if self.latitude_deg is None:
            self.g_surface = G0
        else:
            from hrma.analysis.launch_site import local_gravity
            self.g_surface = float(local_gravity(self.latitude_deg,
                                                 self.launch_altitude))

        # --- İtkinin irtifa telafisi (F081) --------------------------------
        # F(h) = F_ref + (P_ref − P_amb(h))·A_e (Sutton & Biblarz, "Rocket
        # Propulsion Elements" Böl.3: F = ṁ·v_e + (p_e − p_a)·A_e). Eski kod
        # deniz seviyesi itkisini TÜM irtifalarda sabit kullanıyordu → apoje
        # sistematik EKSİK. A_e verilmezse davranış eskisiyle birebir aynıdır
        # (uydurma A_e türetilmez; alan gerçekten bilinmiyorsa terim yok).
        self.nozzle_exit_area = None
        _ae = nozzle_exit_area
        if _ae is not None:
            _ae = float(_ae)
            if np.isfinite(_ae) and _ae > 0.0:
                self.nozzle_exit_area = _ae
        if thrust_reference_pressure is not None:
            self.thrust_reference_pressure = float(thrust_reference_pressure)
        else:
            # Referans yoksa itki eğrisinin SAHADA ölçüldüğü varsayılır.
            self.thrust_reference_pressure = _pressure_at(self.launch_altitude)
        if self.nozzle_exit_area is None:
            self.warnings.append(_mk_warning(
                'warn.sixdof.thrust_not_altitude_compensated', 'info'))
        # 3.1.0 (Z4/K1): lüle yerde ayrılıyorsa (eğri ``nozzle_flow`` taşır)
        # itki motorun kendi akış modelinden; yoksa None ve yol bit aynı.
        self._nozzle_flow = nozzle_flow_thrust(
            thrust_curve, (self._t_thrust, self._F_thrust),
            self.nozzle_exit_area, self.thrust_reference_pressure)

        # Opsiyonel bileşen listesi → pitch/yaw ataleti bileşen toplamından.
        # Geçersiz/negatif kayıtlar sessizce elenir; liste boş kalırsa None
        # (tekdüze model) kullanılır. Yakıt işaretli bileşenlerin kütlesi
        # uçuş sırasında kalan yakıt oranıyla ölçeklenir.
        self.components = None
        if components:
            comps = []
            for c in components:
                try:
                    m_i = float(c.get('mass', 0.0))
                    x_i = float(c.get('x', 0.0))
                except (TypeError, ValueError, AttributeError):
                    continue
                if m_i > 0.0 and np.isfinite(m_i) and np.isfinite(x_i):
                    comps.append((m_i, x_i, bool(c.get('propellant', False))))
            if comps:
                self.components = comps

        # V307/K2 — ÇALKANTI BAĞLAMA (CALKANTI §B). Tank listesi boşsa
        # (katı motor, ya da kullanıcı çalkantıyı kapattı) ``_slosh`` None
        # kalır: durum vektörü 13, ``_derivatives`` ve ``solve`` bugünkü
        # satırları aynen koşar (§C-c bit-aynılık). Doğrulama ve kapılar
        # ``six_dof_slosh.SloshBaglama`` içinde (adlı ret, fail-closed).
        self._slosh = None
        if slosh_tanks:
            from hrma.analysis.six_dof_slosh import SloshBaglama
            self._slosh = SloshBaglama(slosh_tanks, self)

    # ---- zamana bağlı büyüklükler ----

    def _thrust_at(self, t):
        """REFERANS itki (eğrinin ölçüldüğü ortam basıncında) [N].

        Kütle tüketimi bu eğriden okunur: ṁ ortam basıncından bağımsızdır,
        yalnız itki değişir (bkz. _thrust_at_altitude).
        """
        if t >= self.t_burn:
            return 0.0
        return float(np.interp(t, self._t_thrust, self._F_thrust))

    def _thrust_at_altitude(self, t, p_amb):
        """Ortam basıncına göre düzeltilmiş itki [N] (F081).

        F(h) = F_ref + (P_ref − P_amb(h))·A_e — Sutton & Biblarz, "Rocket
        Propulsion Elements" Böl.3. A_e bilinmiyorsa düzeltme uygulanmaz
        (uydurma alan türetilmez); o durumda eski sabit-itki davranışı sürer
        ve kurucu 'warn.sixdof.thrust_not_altitude_compensated' uyarısı verir.
        """
        F_ref = self._thrust_at(t)
        if self.nozzle_exit_area is None or F_ref <= 0.0:
            return F_ref
        if self._nozzle_flow is not None:
            return self._nozzle_flow(t, p_amb)
        return F_ref + (self.thrust_reference_pressure - p_amb) \
            * self.nozzle_exit_area

    def _mdot_at(self, t):
        """Anlık propelan kütle debisi [kg/s] (jet sönümü için, F062).

        Kütle tüketimi itkiyle orantılı modellendiğinden (bkz. _mass_at)
        ṁ(t) = m_prop · F_ref(t) / I_toplam.
        """
        if t >= self.t_burn or self._impulse <= 0.0:
            return 0.0
        return self.m_prop * self._thrust_at(t) / self._impulse

    def _mass_at(self, t):
        """Yakıt, itki eğrisiyle orantılı tüketilir (∝ birikmiş impuls).

        C1: birikmiş impuls _cum_impulse'ten okunur (önhesap), yalnız ti'nin
        düştüğü SON segmentin kısmi yamuk alanı eklenir. Eski uygulamayla
        BİT-AYNI: cum_impulse[k] = trapz(F[:k+1], t[:k+1]) ve kısmi terim
        0.5·(F[k]+F(ti))·(ti−t[k]) — eski np.trapz(F_part, t_part) ifadesinin
        toplam-terimleriyle birebir aynı (aynı segment alanları, aynı sıra).
        """
        if t >= self.t_burn:
            return self.m_dry
        ti = np.clip(t, self._t_thrust[0], self._t_thrust[-1])
        # ti'yi içeren segment [t[k], t[k+1]] (t kesin artan). ti < t_burn
        # burada garanti (t >= t_burn erken döndü) → k ∈ [0, N−2].
        k = int(np.searchsorted(self._t_thrust, ti, side='right')) - 1
        k = min(max(k, 0), self._t_thrust.size - 2)
        F_ti = self._thrust_at(ti)               # = interp(ti); eskiyle aynı
        # np.trapz işlem sırası: d·(y0+y1)/2.0 (bit-aynılık için birebir).
        partial = (ti - self._t_thrust[k]) * (self._F_thrust[k] + F_ti) / 2.0
        impulse_ti = self._cum_impulse[k] + partial
        frac = impulse_ti / max(self._impulse, 1e-9)
        return self.m_dry + self.m_prop * (1.0 - frac)

    def _cg_at(self, t):
        m = self._mass_at(t)
        if self._cg_tablo is not None:
            return float(np.interp(m - self.m_dry, *self._cg_tablo))
        frac = (m - self.m_dry) / max(self.m_prop, 1e-9)
        return self.x_cg_empty + (self.x_cg_full - self.x_cg_empty) * frac

    def _inertia(self, m, x_cg=None):
        """Pitch/yaw (I_t) ve roll (I_x) ataleti.

        components verilmişse: I_t = Σ m_i·(x_i − x_cg)² nokta-kütle toplamı
        + m·(3r²)/12 gövde ince-çubuk (narin silindir) radyal öz-terimi —
        tekdüze modeldeki 3r² terimiyle aynı; ayrıca tüm bileşenler aynı
        konumdaysa bile ataletin sıfıra çökmesini önler. Yakıt işaretli
        bileşenlerin kütlesi kalan yakıt oranıyla ölçeklenir; konumları
        sabittir (tank/port CG'si yaklaşık sabit varsayımı).

        components yoksa tekdüze narin gövde yaklaşımı + PARALEL EKSEN:
        I_t = m(3r²+L²)/12 + m·(x_cg − L/2)², I_x = m·r²/2.

        F162 DÜZELTMESİ: m(3r²+L²)/12 silindirin GEOMETRİK MERKEZİNDEN geçen
        enine ataletidir; oysa Euler denklemleri ve momentler CG etrafında
        yazılıyor (r_cp_b = x_cp − x_cg). Huygens-Steiner (paralel eksen)
        terimi eksikti: varsayılan x_cg = 0.55·L ile I_t %3.0 EKSİK çıkıyordu
        (pitch doğal frekansı %1.5 yüksek). Kaynak: paralel eksen teoremi;
        tekdüze silindir atalet momenti standart tablo.

        A6 (v2.6.26): F162 yalnız DOCSTRING'i güncellemişti; paralel eksen
        terimi components-yok dalına HİÇ girmemişti (``git show ea6582b``
        farkında bu dalın gövdesi değişmiyor). İki dal aynı aracı farklı
        tarif edildiğinde farklı I_t üretiyordu: tekdüze bir çubuğu nokta
        kütlelere bölüp ``components`` olarak versen Σ m_i(x_i − x_cg)²
        = mL²/12 + m(x_cg − L/2)² çıkar, yani components dalı Steiner
        terimini ZATEN içeriyordu. ÖLÇÜM (m = 25 kg, r = 0.05 m, L = 2 m,
        x_cg = 0.55·L): eski 8.348958 kg·m², yeni 8.598958 kg·m² — eski
        değer %2.91 EKSİKTİ (pitch doğal frekansı %1.5 yüksek). Yukarıdaki
        F162 notundaki %3.0 aynı farkın ESKİ değere bölünmüşüdür
        (0.25/8.348958); %2.91 ise doğru değere bölünmüşüdür (0.25/8.598958).

        Sınır (dürüst beyan): bileşenler nokta kütle sayılır; uzun bir
        bileşenin kendi boyuna öz-ataleti (m·l²/12) hesaba katılmaz, bu da
        I_t'yi bir miktar EKSİK tahmin eder. Roll ataleti her iki modelde de
        tekdüze silindir kabulüdür (bileşenlerden etkilenmez).

        İkinci sınır (dürüst beyan): her iki dal da ataleti BEYAN EDİLEN
        x_cg noktası etrafında, kütle modelini burun-referanslı [0, L]
        çerçevesinde alır. Tekdüze bir çubuğun kendi ağırlık merkezi L/2'dir;
        x_cg ≠ L/2 verildiğinde dağılım fiilen tekdüze DEĞİLDİR ve bu sayı
        bir kestirimdir. Motoru kıçta toplu bir araçta gerçek merkezcil
        atalet bu değerden büyük, kütlesi öne doğru düzgün artan bir araçta
        küçük çıkar; sapma mertebesi m·(x_cg − L/2)² kadardır.
        """
        r = self.aero.d / 2.0
        I_x = 0.5 * m * r * r
        if x_cg is None:
            x_cg = self.x_cg_full
        if self._atalet_tablo is not None:
            # 3.1.0 (Z4/K5): atalet ağırlık merkeziyle AYNI kütle
            # yerleşiminden (``flight_vehicle.component_cg``): parçaların
            # yeri ve boyu (Σ m·(s² + l²/12)). Bütün kütleyi gövde boyunca
            # yayan çubuk 1,3–2 kat büyük atalet veriyordu.
            return I_x, m * (3.0 * r * r) / 12.0 + float(np.interp(
                m - self.m_dry, self._cg_tablo[0], self._atalet_tablo))
        if self.components is None:
            # Merkezcil (geometrik merkezden geçen) terim + Huygens-Steiner
            # kaydırması. Euler denklemleri ve aerodinamik moment kolu
            # (r_cp_b = x_cp − x_cg) x_cg etrafında yazıldığı için atalet de
            # aynı nokta etrafında olmalı; components dalıyla bu sayede
            # birebir aynı sözleşmeyi kullanır.
            d_cg = x_cg - 0.5 * self.aero.L
            I_t = m * (3.0 * r * r + self.aero.L ** 2) / 12.0 \
                + m * d_cg * d_cg
            return I_x, I_t
        frac = min(max((m - self.m_dry) / max(self.m_prop, 1e-9), 0.0), 1.0)
        I_t = m * (3.0 * r * r) / 12.0
        for m_i, x_i, is_prop in self.components:
            m_eff = m_i * frac if is_prop else m_i
            I_t += m_eff * (x_i - x_cg) ** 2
        return I_x, I_t

    # ---- dinamik ----

    def _derivatives(self, t, y):
        r = y[0:3]
        v = y[3:6]
        q = y[6:10]
        q = q / np.linalg.norm(q)
        w_b = y[10:13]

        m = self._mass_at(t)
        x_cg = self._cg_at(t)
        I_x, I_t = self._inertia(m, x_cg)
        C_bi = _quat_to_dcm(q)          # gövde→atalet
        x_body_i = C_bi[:, 0]           # gövde ekseninin atalet ifadesi

        # ÖH defter P4B3-01 — ATMOSFER MUTLAK İRTİFANIN FONKSİYONUDUR.
        # ``r[2]`` durum vektöründe SAHAYA GÖRE (AGL) ölçülür; USSA 1976
        # profili ise deniz seviyesinden (MSL) tanımlıdır. Eski kod AGL
        # yüksekliği doğrudan tabloya veriyordu, yani her sahayı deniz
        # seviyesinde varsayıyordu — F023 "düzeltildi" beyanına rağmen.
        # ÖLÇÜLDÜ (27 Ağu 2026, HEAD 9ddbb22): 0 m ⟷ 3000 m fırlatma sahası
        # arasında apoje farkı 0,000e+00 (bit-eş). ``launch_altitude = 0``
        # kolunda davranış BİT-AYNIDIR (0.0 eklemek kayan noktada birim işlem).
        h_agl = max(r[2], 0.0)
        h_msl = self.launch_altitude + h_agl
        rho, a_snd = _atmosphere(h_msl)
        # ÖH defter P4B3-11 — TABAN g ARTIK YEREL g.
        # ``self.g_surface`` (WGS84 Somigliana + serbest hava, :708-713)
        # hesaplanıyor ama dosyanın hiçbir yerinde OKUNMUYORDU; dinamik
        # enlemden bağımsız G0 kullanıyordu. ÖLÇÜLDÜ (Coriolis kapalı):
        # ekvator 9,780325 ⟷ kutup 9,832185 m/s² (%0,530) olmasına rağmen
        # apoje bit-eşti. Ters-kare düzeltmesi sahanın yarıçapından ölçülür
        # (bkz. ``self._r_site``). Enlem verilmemişse g_surface == G0 ve
        # launch_altitude == 0 iken ifade eskisiyle BİT-AYNIDIR.
        g = self.g_surface * (self._r_site / (self._r_site + h_agl)) ** 2

        # --- kuvvetler ---
        F_i = np.array([0.0, 0.0, -m * g])
        # ÖH D15 / P4B3-10 — İRTİFA TELAFİLİ İTKİNİN TELİ ÇEKİLDİ.
        # ``_thrust_at_altitude`` (F081, :807-819) YAZILMIŞ ama dosyanın
        # HİÇBİR YERİNDEN ÇAĞRILMIYORDU; dinamik hep referans itkiyi
        # kullanıyordu. ÖLÇÜLDÜ (31 Ağustos 2026, taban e88d096; örnek araç:
        # kuru 20 kg + 10 kg propelan, 3000 N / 6 s, 88° yükseliş):
        #   nozzle_exit_area = None -> apoje 9417,472838766114 m
        #   nozzle_exit_area = 0,05 -> apoje 9417,472838766114 m (BİT-EŞ),
        #     ama kurucu ``warn.sixdof.thrust_not_altitude_compensated``
        #     uyarısını ARTIK VERMİYORDU: kullanıcı doğru veriyi sağladığı
        #     için dürüstlük beyanı susuyor, telafi ise uygulanmıyordu.
        #     ``_thrust_at_altitude(0, 0)`` = 8066,25 N iken çözücünün fiilen
        #     kullandığı ``_thrust_at(0)`` = 3000,00 N idi. Örnek hibrit
        #     lülesinde (A_e = 41,907 cm²) vakum itkisi 3424,62 N (+%14,2).
        # Bayrağın KENDİSİ yalan söylüyordu (P2 'cidar user_supplied'
        # kaleminin aynısı). Ortam basıncı istasyonun MUTLAK (MSL) irtifasından
        # okunur — ``h_msl`` yukarıda P4B3-01 için zaten çözülmüştür.
        # A_e verilmemişse ``_thrust_at_altitude`` referans itkiyi AYNEN
        # döndürür (:816-817), yani o kolda davranış BİT-AYNIDIR.
        F_i += self._thrust_at_altitude(t, _pressure_at(h_msl)) * x_body_i

        # Hava-bağıl hız (atalet). ``self._wind_i`` KULLANILIR, ``self.wind``
        # DEĞİL: v entegrasyon çerçevesinde (E,N,U), ``self.wind`` ise dış
        # sözleşme gereği (N,E,U) sırasındadır (bkz. __init__ F167 notu).
        # İkisini karıştırmak rüzgârı NE köşegeni etrafında aynalar
        # (azimut θ → 90°−θ): kuzey rüzgârı doğu rüzgârı gibi etki eder.
        u_i = v - self._wind_i
        u_mag = np.linalg.norm(u_i)
        M_b = np.zeros(3)
        if u_mag > 0.5:
            u_b = C_bi.T @ u_i                   # gövde ekseninde
            mach = u_mag / a_snd
            qbar = 0.5 * rho * u_mag ** 2
            S = self.aero.S_ref
            ca = drag_coefficient_mach(mach, self.cd0, self.drag_curve)

            # Eksenel kuvvet (harekete karşı)
            F_ax_b = -qbar * S * ca * np.sign(u_b[0]) * np.array([1.0, 0, 0])

            # ÖH D24 / OH-D23-17 + P4B3-23 (a) — BAĞLANDI (kalıcı).
            #
            # D23'te ``at_mach`` buraya bağlanmış, ÖLÇÜLMÜŞ ve GERİ
            # ALINMIŞTI: bağlandığında standart bir sondaj roketi
            # M ≈ 2,91'de TAKLA atıyordu. Kök sebep kalemin sandığı yerde
            # (ölü kodun çağrılmamasında) değil, ``_fin_compressibility_
            # factor``ün süpersonik dalındaydı: 2-B ince profil oranı
            # k = (4/2π)/√(M²−1), zaten düşük en-boy düzeltmesi taşıyan
            # Barrowman kanat terimiyle çarpılınca en-boy kaybını İKİ KEZ
            # sayıyordu. D24'te çarpan SONLU AÇIKLIKLI biçimiyle
            # değiştirildi (Niskanen eq. (3.40) / Ackeret 4/β; türetim ve
            # kaynaklar o fonksiyonun docstring'inde) ve bağ KALICI oldu.
            #
            # ÖLÇÜLDÜ (aynı araç ve aynı bağ; yalnız çarpan değişiyor —
            # docs/scofield/raw/OH/D24/termo-ucus/a1/ab.json):
            #   ESKİ 2-B çarpanla : end_reason='tumble_detected',
            #                       |ω| = 15,0 rad/s, t = 7,99 s,
            #                       max M = 2,91, apoje YAYIMLANMIYOR
            #   YENİ çarpanla     : end_reason='apogee', apoje yayımlanıyor
            # İkinci araçta (s=0,15 m) M=2,5'te statik marj: ESKİ 0,04
            # kalibre (M=2,9'da −0,69 → kararsız), YENİ 4,21 kalibre
            # (M=2,9'da 3,74) — süpersonikte kararlı, gerçeğe uygun.
            #
            # Artık dinamik, KUVVETİ ve MOMENT KOLUNU o anki Mach'ta
            # çözülmüş (C_Nα, x_cp) çiftinden alır. Künyede yayımlanan
            # ``cn_alpha`` / ``x_cp`` / ``static_margin_*`` M→0 Barrowman
            # değerleri OLARAK KALIR (konvansiyon; ``solve`` docstring'i).
            cn_alpha_m, x_cp_m = self.aero.at_mach(mach)

            # Normal kuvvet: enine akış bileşenine karşı, CP'de
            u_t = np.array([0.0, u_b[1], u_b[2]])
            u_t_mag = np.linalg.norm(u_t)
            F_n_b = np.zeros(3)
            if u_t_mag > 1e-6:
                alpha = np.arctan2(u_t_mag, abs(u_b[0]))
                F_n_mag = qbar * S * cn_alpha_m * alpha
                F_n_b = -F_n_mag * (u_t / u_t_mag)

            F_aero_b = F_ax_b + F_n_b
            F_i += C_bi @ F_aero_b

            # --- momentler (CP−CG kolu; gövde ekseninde) ---
            arm = x_cp_m - x_cg                  # +x burun yönünde ölçülür
            r_cp_b = np.array([-arm, 0.0, 0.0])  # CP, CG'nin arkasında ise −x
            M_b = np.cross(r_cp_b, F_n_b)
            # Pitch/yaw sönümü (F061 düzeltmesi, v2.6.2):
            #   C_mq = −2·C_Nα·(arm/d)²   (kuyruk baskın terim)
            # Türetme: q pitch hızı CP'de Δα = q·l/V indükler → normal kuvvet
            # ΔF_N = q̄·S·C_Nα·(q·l/V), kolu l → M = −q̄·S·C_Nα·l²·q/V.
            # Standart boyutsuzlaştırma M = q̄·S·d·C_mq·(q·d/2V) ile eşitlenince
            #   C_mq·d²/2 = −C_Nα·l²  →  C_mq = −2·C_Nα·(l/d)².
            # Eski kod 2 çarpanını düşürmüştü, yani sönümü TAM YARIYA
            # indiriyordu. ÖLÇÜLDÜ (α=0, q=1 rad/s, V=250 m/s, h=1000 m,
            # standart araç): kod −2.7810 N·m, analitik −5.5621 N·m,
            # oran tam 0.5000. Uçuş zarfındaki etkisi küçüktür (apoje
            # ~%0.03, max α ~%0.3) çünkü α quasi-statik trim'e hakimdir;
            # ama katsayı kesin yanlıştı ve gust/rüzgâr kesmesi
            # senaryolarında salınım sönümü belirleyici olur.
            # Kaynak: standart pitch-damping türevi (Barrowman tabanlı model
            # roket stabilite formülasyonu; Mandell, Caporaso & Bengen,
            # "Topics in Advanced Model Rocketry", sönüm momenti katsayısı).
            # C_Nα burada da Mach'a bağlı olandır (P4B3-23): sönüm katsayısı
            # normal-kuvvet eğiminden TÜRETİLİR, iki yerde iki farklı C_Nα
            # kullanmak aynı akışa iki farklı aerodinamik atfetmek olurdu.
            c_mq = -2.0 * cn_alpha_m * (arm / self.aero.d) ** 2
            d = self.aero.d
            M_b[1] += qbar * S * d * c_mq * (w_b[1] * d / (2.0 * u_mag))
            M_b[2] += qbar * S * d * c_mq * (w_b[2] * d / (2.0 * u_mag))
            M_b[0] += -qbar * S * d * self.roll_damping * \
                (w_b[0] * d / (2.0 * u_mag))

        # --- JET SÖNÜMÜ (ÖH D23 / P4B3-23 (b), F062) ----------------------
        # ``_mdot_at`` D21'de yazıldı ve ÜRÜN YOLUNDA HİÇ ÇAĞRILMADI
        # (ölçüldü, taban ef527ae: çağrı sayısı 0). Yanma boyunca aracın
        # açısal sönümünün bir kısmı aerodinamik DEĞİLDİR: lüleden atılan
        # kütle, CG etrafında dönen araçta enine momentum taşır ve onu
        # gövdeden GÖTÜRÜR.
        #
        # Türetme (birinci mertebe, standart "jet damping" terimi): ω enine
        # açısal hızıyla dönen araçta lüle çıkış istasyonu x_e'deki maddenin
        # CG'ye göre enine hızı v_t = ω·(x_e − x_cg). Bu maddeyi ṁ debisiyle
        # atmak, gövdeden ṁ·v_t·(x_e − x_cg) hızıyla açısal momentum çeker:
        #   M_jet = −ṁ·(x_e − x_cg)²·ω
        # İşaret ω'ya terstir → HER ZAMAN sönümdür ve aerodinamik sönümün
        # aksine dinamik basınca DEĞİL, debiye bağlıdır: yani q̄'nın küçük
        # olduğu ilk saniyelerde ve yüksek irtifada baskın sönüm terimidir.
        # Yanma bitince ṁ = 0 → terim kendiliğinden yok olur.
        #
        # Kaynak: Cornelisse, Schöyer & Wakker, "Rocket Propulsion and
        # Spaceflight Dynamics" (1979), jet damping momenti; aynı birinci
        # mertebe ifade NASA sounding-roket dinamik modellerinde standarttır.
        #
        # x_e = araç TOPLAM boyu (burundan lüle çıkışına). Roll ekseni için
        # karşılığı ṁ·r_e²·ω_x'tir; r_e ≪ (x_e − x_cg) olduğundan (burada
        # r_e bilinmiyor, uydurulmaz) roll terimi YAZILMAZ — eksik olduğu
        # bilinerek bırakılır, sayı icat edilmez.
        mdot = self._mdot_at(t)
        if mdot > 0.0:
            _arm_jet = self.aero.L - x_cg
            _k_jet = mdot * _arm_jet ** 2
            M_b[1] -= _k_jet * w_b[1]
            M_b[2] -= _k_jet * w_b[2]

        # Ray fazı: tutum ve açısal hız kilitli (yalnız eksen boyu ivme)
        dist = np.linalg.norm(r - self._r0)
        on_rail = dist < self.rail_length and t < self.t_burn
        if on_rail:
            # Kuvveti ray doğrultusuna izdüşür
            rail_dir = _quat_to_dcm(self.q0)[:, 0]
            F_i = np.dot(F_i, rail_dir) * rail_dir
            if np.dot(F_i, rail_dir) < 0:        # rampada geri kayma yok
                F_i = np.zeros(3)
            q_dot = np.zeros(4)
            w_dot = np.zeros(3)
            a_i = F_i / m
            # V307/K2: rayda gövde denklemleri DEĞİŞMEZ; çalkantı (B-3) ile
            # ω = ω̇ = 0 ve izdüşürülmüş ivmeyle ilerler (CALKANTI §B.3.5).
            if self._slosh is not None:
                slosh_turev = self._slosh.ray_turevi(t, y, C_bi, a_i, g, x_cg)
        else:
            q_dot = _quat_derivative(q, w_b)
            I = np.array([I_x, I_t, I_t])
            w_dot = (M_b - np.cross(w_b, I * w_b)) / I
            a_i = F_i / m
            # V307/K2: çalkantı düzeltmesi PERTÜRBASYON biçiminde (CALKANTI
            # §B.3.4), Coriolis'ten ÖNCE; m1 = 0'da a_i ve w_dot bit-aynı.
            if self._slosh is not None:
                a_i, w_dot, slosh_turev = self._slosh.serbest_ucus(
                    t, y, C_bi, F_i, M_b, w_b, I, m, g, x_cg, a_i, w_dot)
            # Coriolis fiktif ivmesi F_i/m SONRASI eklenir; YALNIZ serbest
            # uçuşta (rayda kısıt karşılar, v≈0). v_rel = atalet hızı v
            # (rüzgâr değil). Merkezkaç/taşıma hızı eklenmez.
            if self.coriolis:
                a_i = a_i + _coriolis_acceleration(
                    v, self._cos_lat, self._sin_lat)

        if self._slosh is not None:
            return np.concatenate([v, a_i, q_dot, w_dot, slosh_turev])
        return np.concatenate([v, a_i, q_dot, w_dot])

    def solve(self, t_max=400.0, max_step=0.1):
        """Kalkıştan APOJEYE kadar entegre eder.

        6-DOF katmanının amacı stabilite/weathercock/apoje analizidir;
        apoje sonrası balistik takla (kurtarma sistemi modellenmediğinden)
        hem fiziksel olarak anlamsız hem de sayısal olarak katı (yüksek ω →
        adım çökmesi) olduğu için apojede sonlanır. Kararsız araçlarda
        |ω| > 15 rad/s (takla) tespiti de erken sonlandırır — Barrowman
        lineer aerodinamiği o rejimde zaten geçersizdir.
        """
        # Bu KOŞUYA ait uyarılar. ``self.warnings`` (kuruluş uyarıları)
        # BOZULMAZ: solve() birden çok kez çağrılabilir ve aynı uyarının
        # üst üste birikmesi sayım/gösterimi bozar.
        solve_warnings = list(self.warnings)

        self._r0 = np.zeros(3)
        y0 = np.concatenate([
            self._r0, np.zeros(3), self.q0, np.zeros(3)])
        # V307/K2: tank başına çalkantı durumları (η, η̇) YALNIZ bağlıysa
        # eklenir (13 + 4·n_t); başlangıç rampadaki statik denge (§B.3.5).
        if self._slosh is not None:
            _z0, _slosh_bas_beyan = self._slosh.baslangic_durumu(
                _quat_to_dcm(self.q0), self.g_surface)
            y0 = np.concatenate([y0, _z0])

        def hit_ground(t, y):
            return y[2] + 1e-6 if t < 1.0 else y[2]
        hit_ground.terminal = True
        hit_ground.direction = -1

        def apogee_event(t, y):
            # Yanma bitip ray aşıldıktan sonra dikey hız sıfırı keserse dur
            return y[5] if (t > self.t_burn and y[2] > self.rail_length) else 1.0
        apogee_event.terminal = True
        apogee_event.direction = -1

        def tumble_event(t, y):
            return 15.0 - np.linalg.norm(y[10:13])
        tumble_event.terminal = True
        tumble_event.direction = -1

        # V306/UÇUŞ-2 — YANMA SONU BİR ENTEGRASYON KIRILMA NOKTASIDIR.
        # İtki t_burn'de süreksizdir (F → 0). Tek parça RK45 adımı bu anı
        # içine alınca aşamalarının bir kısmı itkili, bir kısmı itkisiz düşer
        # ve adım hata tahmini (RMS normu, 13 durum) süreksizliği yakalamaz.
        # ÖLÇÜLDÜ (kapali_bicim.json K2: vakumda dikey uçuş, 3000 N / 6 s,
        # kuru 20 + itici 10 kg, sürüklemesiz): yanma sonu hızı bağımsız
        # ODE'den 1,1 m/s eksik, apoje −%0,30 (düzlemsel çözücü fazları ayrı
        # entegre ettiği için −4·10⁻⁷). Çözüm: entegrasyon [0, t_burn] ve
        # [t_burn, t_max] diye iki parçada yapılır; ikinci parça ilkinin son
        # durumundan başlar. Denklemler (``_derivatives``), olaylar ve
        # toleranslar DEĞİŞMEDİ; yalnız süreksizlik bir adımın içine düşmez.
        olaylar = [hit_ground, apogee_event, tumble_event]

        def _parca(t0, t1, y_bas):
            return solve_ivp(self._derivatives, (t0, t1), y_bas,
                             method='RK45', max_step=max_step,
                             events=olaylar, dense_output=False,
                             rtol=1e-5, atol=1e-7)

        t_kirilma = float(self.t_burn)
        sol = _parca(0.0, min(t_kirilma, t_max), y0)
        if sol.status == 0 and t_kirilma < t_max:
            # Birinci parça terminal olaysız yanma sonuna ulaştı: süzülme.
            sol2 = _parca(t_kirilma, t_max, sol.y[:, -1])
            sol = SimpleNamespace(
                t=np.concatenate([sol.t, sol2.t[1:]]),
                y=np.concatenate([sol.y, sol2.y[:, 1:]], axis=1),
                t_events=[np.concatenate([a, b]) for a, b in
                          zip(sol.t_events, sol2.t_events)],
                success=bool(sol2.success), status=sol2.status,
                message=sol2.message)
        # B5 — ÇÖZÜCÜ BAŞARISI DENETLENİR (v2.6.26). Eski kod ``sol.success``
        # ve ``sol.message`` alanlarını HİÇ okumuyordu: adım küçültmede
        # tıkanan (``status = −1``) bir entegrasyonda ``sol.y`` yine de
        # kesildiği ana kadarki kısmi yörüngeyi taşıdığı için, çökmenin
        # olduğu yükseklik "apoje", o ana kadarki α ise "kararlılık hükmü"
        # diye yayımlanabiliyordu. Artık türetilmiş büyüklükler yalnız
        # yakınsayan çözümde yayımlanır.
        converged = bool(sol.success)
        solver_message = str(getattr(sol, 'message', '') or '')
        if not converged:
            end_reason = 'solver_failed'
        elif sol.t_events[0].size:
            end_reason = 'ground'
        elif sol.t_events[1].size:
            end_reason = 'apogee'
        elif sol.t_events[2].size:
            end_reason = 'tumble_detected'
        else:
            end_reason = 'time_limit'

        t = sol.t
        # İvme okuması (hrma.ui_ucus.ucus_durumu) kuvvetleri bu örneklerin
        # tam durumundan, ``_derivatives`` ile kurar (3.1.0, Z4/K6).
        self._son_cozum = (sol.t, sol.y)
        # Entegrasyon çerçevesi (E,N,U) — tüm iç hesaplar bu sırada yapılır.
        r = sol.y[0:3]
        v = sol.y[3:6]
        q = sol.y[6:10]
        w = sol.y[10:13]

        # Türetilmiş büyüklükler
        speed = np.linalg.norm(v, axis=0)
        alt = r[2]
        # Çözücü ilk adımda çökerse ``sol.t`` yalnız t0'ı taşıyabilir; en kötü
        # ihtimalle boş dizide argmax ValueError atar. Kısmi seri yine
        # yayımlanır ama türetilmiş skaler HİÇBİRİ (bkz. aşağıdaki
        # ``converged`` bloğu) geçerli sonuç gibi verilmez.
        i_apogee = int(np.argmax(alt)) if alt.size else 0
        mach_hist = []
        q_hist = []
        for k in range(len(t)):
            u_i = v[:, k] - self._wind_i     # ikisi de (E,N,U); bkz. _derivatives
            um = np.linalg.norm(u_i)
            # P4B3-01: Mach da MUTLAK irtifanın ses hızıyla ölçülür —
            # _derivatives ile AYNI atmosfer, aksi hâlde aynı koşuda iki
            # farklı atmosfer olurdu.
            rho_k, a_snd = _atmosphere(self.launch_altitude + max(alt[k], 0.0))
            mach_hist.append(um / a_snd)
            # V306/UÇUŞ-2: dinamik basınç q = ½·ρ·|u|² — _derivatives'in
            # aerodinamik kuvvette kullandığı (qbar) tanımın AYNISI.
            q_hist.append(0.5 * rho_k * um ** 2)
        q_arr = np.array(q_hist)

        sm_full = self.aero.static_margin(self.x_cg_full)
        sm_empty = self.aero.static_margin(self.x_cg_empty)
        # ÖH D23 / P4B3-23 (c) — α SERİSİ ARTIK TEK YERDE TANIMLI.
        # ``_alpha_deg_series`` D21'de (F163) yazıldı ve ürün yolunda HİÇ
        # çağrılmadı (ölçüldü, taban ef527ae: çağrı sayısı 0); yukarıdaki
        # döngü aynı tanımın İKİNCİ, skaler kopyasıydı. İki kopya zamanla
        # ayrışabilir (aynı soruya iki cevap); doktrin-4 gereği tek kaynak
        # bırakıldı. Sayısal sonuç BİT-AYNIDIR: vektörleştirilmiş sürüm
        # aynı quaternion normalizasyonunu, aynı Cᵀ·u dönüşümünü, aynı
        # 0,5 m/s hız eşiğini ve aynı atan2(‖(u_y,u_z)‖, |u_x|) ifadesini
        # kullanır (ölçüm: ``once.json``/``sonra.json`` alpha_deg_ilk5,
        # alpha_deg_son5 alanları).
        alpha_arr = (_alpha_deg_series(q, v, self._wind_i) if t.size
                     else np.array([]))
        # Yanma sonrası apoje öncesi maksimum α — kararlılık göstergesi.
        # α YALNIZ araç aerodinamik otoriteye sahipken (yeterli hız → dinamik
        # basınç q=½ρv²) anlamlıdır. Apoje yakınında hız→0 olunca herhangi bir
        # minik yanal hız bileşeni (Coriolis, rüzgâr, itki hizasızlığı) α'yı
        # ~90°'ye fırlatır ama orada q≈0 → kararlılıkla ilgisiz. Bu yüzden
        # max_alpha yalnız hızın tepe hızın %10'unun üstünde olduğu aralıkta
        # ölçülür. (Coriolis'ten ÖNCE bu latent'ti: tam dikey atışta yanal hız
        # sıfır olduğundan apojede bile α=0 kalıyor, sahte 'kararsız' gizliydi.)
        #
        # T34 (2026-08-03): eşikler modül sabitine taşındı, çünkü arayüz
        # grafiği de AYNI pencereyi uygulamak zorunda (bkz.
        # ALPHA_VALID_SPEED_FRACTION notu).
        _v_floor = (ALPHA_VALID_SPEED_FRACTION * float(speed.max())
                    if speed.size else 0.0)
        # 3.1.0 (Z4/K2): serbest uçuş ray çıkışında başlar (ray yanma içinde
        # aşılmadıysa yanma sonunda; ray kısıtı orada kalkar). O andan en
        # büyük dinamik basınca kadar her örnek hükme girer; hız ve q
        # kesirleri yalnız sonrasını (havasız bölge, apoje) eler.
        _ray = rail_exit_state(t, r, v, alt, q, self._wind_i, alpha_arr,
                               self.rail_length, self.t_burn) or {}
        _t_serbest = float(_ray.get('time_s', self.t_burn))
        _serbest = t >= _t_serbest
        if i_apogee > 0:
            _serbest &= (t < t[i_apogee])
        _t_qmax = (float(t[_serbest][int(np.argmax(q_arr[_serbest]))])
                   if _serbest.any() else _t_serbest)
        _yukselis = _serbest & (t <= _t_qmax)
        burn_mask = _serbest & (speed > _v_floor)
        # V306/UÇUŞ-2 (M-KATI-25 / M-HIBRIT-30): hız koşulunu geçen ama
        # dinamik basıncı q_max'ın ALPHA_VALID_Q_FRACTION'ından küçük olan
        # örnekler (havasız bölge) hükümden AYRILIR; oradaki α bilgi amaçlı
        # ayrı yayımlanır (``max_alpha_low_q_deg``), silinmez.
        _q_floor = (ALPHA_VALID_Q_FRACTION * float(q_arr.max())
                    if q_arr.size else 0.0)
        q_mask = q_arr > _q_floor
        low_q_mask = burn_mask & ~q_mask & ~_yukselis
        burn_mask = (burn_mask & q_mask) | _yukselis
        max_alpha = float(alpha_arr[burn_mask].max()) if burn_mask.any() else None  # M7-UCUS-5: boş pencere = ölçüm yok
        if max_alpha is not None and _ray.get('alpha_deg') is not None:
            max_alpha = max(max_alpha, float(_ray['alpha_deg']))
        max_alpha_low_q = (float(alpha_arr[low_q_mask].max())
                           if low_q_mask.any() else None)

        # --- ÇIKTI ÇERÇEVESİ: (E,N,U) → (N,E,U) ---------------------------
        # Dış sözleşme (modül docstring'i, app.py 'north'/'east' eşlemesi,
        # launch_site.enu_to_geodetic(n, e, u) çağrısı) satır 0 = KUZEY,
        # satır 1 = DOĞU kabul eder. F167 çerçeveyi sağ-elli (E,N,U) yapmış
        # ama bu geri dönüşümü YAZMAMIŞTI: 'position'/'velocity' satırları
        # entegrasyon sırasında (doğu, kuzey, yukarı) olarak dışarı sızıyordu,
        # yani kuzey ve doğu kanalları TAKAS olmuş durumdaydı. Ölçüldü
        # (45°K dik atış, sürtünmesiz): Coriolis'in batı sapması −138.07 m
        # 'north' kanalında raporlanıyordu; 'east' kanalında ise yalnız ikinci
        # mertebe kuzey terimi (+0.40 m) görünüyordu. Rüzgâr girdisindeki
        # ikizi (aşağıdaki _wind_i düzeltmesi) hatayı testlerde maskeliyordu:
        # iki takas birbirini götürüyordu, ama Coriolis doğrudan entegrasyon
        # çerçevesinde eklendiği için maskeleme orada çalışmıyordu.
        _rows = list(_OUTPUT_ROW_ORDER)
        r_out = r[_rows]
        v_out = v[_rows]

        out = {
            'time': t,
            'position': r_out,                # 3×N [m] (x=K, y=D, z=yukarı)
            'velocity': v_out,
            # DİKKAT: 'quaternion' gövde→(E,N,U) (ENTEGRASYON çerçevesi), yani
            # position/velocity'nin (N,E,U) satır sırasıyla AYNI tabanda
            # değildir. Bilinçli: (N,E,U) sol-ellidir, sağ-elli tabandan ona
            # geçiş bir dönme DEĞİL (determinant −1) ve quaternion'la
            # temsil edilemez. Tüketen çağıran yok (yalnız norm testi).
            'quaternion': q,
            'angular_velocity': w,            # gövde ekseni (çerçeveden bağımsız)
            'altitude': alt,
            # ÖH D22 / OH-D18-10 — SERİNİN datumu adıyla. Aşağıdaki
            # ``apogee_datum`` yalnız APOJE sayısını adlandırıyordu; ``alt``
            # dizisinin kendisi adsızdı ve tüketici (küre çizimi) datumu
            # VARSAYMAK zorundaydı. Aynı değer, aynı tek kaynak: ``alt``
            # SAHA ÜSTÜ (AGL) irtifadır (bkz. :973-981 ``h_msl`` türetimi).
            'altitude_datum': 'above_launch_site',
            'speed': speed,
            'mach': np.array(mach_hist),
            'alpha_deg': alpha_arr,
            # V306/UÇUŞ-2: α penceresinin q koşulu bu seriden okunur
            # (panel grafiği de aynı seriden aynı pencereyi uygular).
            'dynamic_pressure': q_arr,
            'apogee': float(alt[i_apogee]) if alt.size else None,
            # ÖH D18 / termo-ucus a1 (P4B3-21) — DATUM ADIYLA. ``alt`` bu
            # çözücüde SAHA ÜSTÜ (AGL) irtifadır; kardeş düzlemsel çözücü
            # ``max_altitude``ı DENİZ SEVİYESİNDEN yayımlıyor. İki sayı aynı
            # başlıkla ("Apoje") gösterildiğinde 1500 m'lik bir sahada
            # 1500 m'lik sahte bir fark doğuyordu. Sayı DEĞİŞMEDİ.
            'apogee_datum': 'above_launch_site',
            'launch_site_elevation_m': float(self.launch_altitude),
            'apogee_msl_m': (float(self.launch_altitude + alt[i_apogee])
                             if alt.size else None),
            'apogee_time': float(t[i_apogee]) if t.size else None,
            'max_speed': float(speed.max()) if speed.size else None,
            'max_mach': float(np.max(mach_hist)) if mach_hist else None,
            'max_alpha_deg': max_alpha,
            # V306/UÇUŞ-2: q penceresinin DIŞINDA kalan (havasız bölge) en
            # büyük α — hükme girmez, bilgi amaçlıdır; örnek yoksa None.
            'max_alpha_low_q_deg': max_alpha_low_q,
            'alpha_window': {
                'min_time_s': _t_serbest,
                'start': ('rail_exit' if _ray else 'burnout_on_rail'),
                'peak_dynamic_pressure_time_s': _t_qmax,
                'speed_fraction': ALPHA_VALID_SPEED_FRACTION,
                'dynamic_pressure_fraction': ALPHA_VALID_Q_FRACTION,
                'dynamic_pressure_floor_pa': _q_floor,
                'linear_limit_deg': ALPHA_LINEAR_LIMIT_DEG,
                'basis': (
                    'max_alpha_deg is measured from the moment the vehicle '
                    'leaves the launch rail (min_time_s; from there only the '
                    'air holds it, Niskanen, OpenRocket technical '
                    'documentation 2013, sec. 2.1) and includes the angle at '
                    'rail exit. After the peak dynamic pressure only samples '
                    'with speed > speed_fraction * v_max and dynamic '
                    'pressure > dynamic_pressure_fraction * q_max count, '
                    'before apogee. '
                    'The dynamic-pressure fraction is an HRMA choice: it is '
                    'the square of the speed fraction (at constant density '
                    'v > 0.10 v_max is q > 0.01 q_max), so the window keeps '
                    'excluding the q ~ 0 region when the air thins out. '
                    'Angles of attack outside that window (max_alpha_low_q_'
                    'deg) carry no aerodynamic stability meaning and are '
                    'reported for information only.'),
            },
            'end_reason': end_reason,
            # Yatay sapmanın normu satır sırasından bağımsızdır (permütasyon
            # ortonormal) ama tutarlılık için çıktı dizisinden okunur.
            'lateral_drift_at_end': (
                float(np.hypot(r_out[0, -1], r_out[1, -1]))
                if r_out.shape[1] else None),
            # Statik marj / C_Nα / CP SAF GEOMETRİDİR: entegrasyondan değil
            # Barrowman kapalı formundan gelir, bu yüzden çözücü çökse bile
            # geçerlidir ve None'a çevrilmez.
            'static_margin_full': float(sm_full),
            'static_margin_empty': float(sm_empty),
            # ÖH P4B3-07 — HÜKMÜN DAYANDIĞI CG, HÜKÜMLE BİRLİKTE YAYIMLANIR.
            # Statik marj gibi bunlar da saf geometridir (entegrasyondan
            # gelmez), bu yüzden çözücü çökse de geçerlidir ve None'a
            # çevrilmez. ``x_cg_source`` iki değer alır: 'supplied' (çağıran
            # verdi) | 'assumed_length_fraction' (0,55·L / 0,50·L kesir
            # tahmini; ``x_cg_is_estimate`` de True olur).
            'x_cg_full': float(self.x_cg_full),
            'x_cg_empty': float(self.x_cg_empty),
            'x_cg_source': self.x_cg_source,
            'x_cg_is_estimate': bool(self.x_cg_is_estimate),
            'stable': (False if not (sm_full > STATIC_MARGIN_MIN_CAL and sm_empty > STATIC_MARGIN_MIN_CAL)
                       else None if max_alpha is None  # M7-UCUS-5: α penceresi boş → hüküm yok
                       else bool(max_alpha < ALPHA_LINEAR_LIMIT_DEG)),
            'cn_alpha': float(self.aero.cn_alpha),
            'x_cp': float(self.aero.x_cp),
            # B5: çözücü hükmü sonucun bir parçasıdır, çağıran okuyabilsin.
            'converged': converged,
            'solver_message': solver_message,
            # ÖH D17 / P4B3-13 — ARAÇ PEDDEN AYRILDI MI?
            # Modülde bu kavram HİÇ yoktu; kardeş düzlemsel çözücü aynı
            # soruyu ``flight_status.lifted_off`` ile yanıtlıyor. Eşik
            # oradan İTHAL EDİLİR (LIFTOFF_ALTITUDE_EPS_M), ikinci sayı
            # tanımlanmaz.
            'lifted_off': bool(alt.size and
                               float(np.max(alt)) > LIFTOFF_ALTITUDE_EPS_M),
            'rail_length_m': float(self.rail_length),
            # ÖH D21 / OH-D19-24: 'supplied' -> çağıran verdi;
            # 'default' -> DEFAULT_RAIL_LENGTH_M kullanıldı (bir ölçü
            # değil, depo varsayılanı).
            'rail_length_source': self.rail_length_source,
            # V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-10): ray çıkış anı, hızı ve o
            # andaki hücum açısı (bağıl rüzgârın gövde eksenine açısı) bu
            # çözümden; ateşlemedeki itki/ağırlık çözücünün kendi işlevinden.
            # Düşük ray çıkış hızında rüzgâr hücum açısını büyütür; "KARARSIZ
            # — hücum açısı" hükmünün nedeni ekranda adıyla okunabilsin.
            'rail_exit_time_s': _ray.get('time_s'),
            'rail_exit_speed_m_s': _ray.get('speed_m_s'),
            'rail_exit_alpha_deg': _ray.get('alpha_deg'),
            'rail_exit_altitude_m': _ray.get('altitude_m'),
            'thrust_to_weight_at_ignition': self._liftoff_thrust_to_weight(),
            # V306/UÇUŞ-2 (M-SIVI-18, M-HIBRIT-34): itkinin irtifa
            # düzeltmesi künyesi kardeş düzlemsel çözücüyle AYNI işlevden.
            'thrust_altitude_compensation': thrust_altitude_compensation_block(
                self.nozzle_exit_area,
                (self.thrust_reference_pressure
                 if self.nozzle_exit_area is not None else None),
                (_pressure_at(self.launch_altitude)
                 if self.nozzle_exit_area is not None else None),
                self._nozzle_flow),
        }
        _sd = supersonic_drag_block(out['max_mach'], self.drag_curve)
        if _sd is not None:
            out['supersonic_drag'] = _sd
            solve_warnings.append(_mk_warning(
                ('warn.sixdof.drag_above_mach2'
                 if _sd['curve'] == DRAG_CURVE_PUBLISHED
                 else 'warn.sixdof.drag_plateau_above_mach2'),
                'info', max_mach=round(_sd['max_mach'], 2),
                spread_percent=round(100.0 * CD_DECAY_SPREAD)))
        if self._nozzle_flow is not None:
            out['nozzle_separation'] = self._nozzle_flow.flight_block(
                t, [_pressure_at(self.launch_altitude + max(float(h), 0.0))
                    for h in alt], alt, self.t_burn)
            if out['nozzle_separation']['separated_at_liftoff']:
                solve_warnings.append(_mk_warning(
                    'warn.sixdof.nozzle_separated_at_launch', 'warning',
                    attached_from_altitude_m=out['nozzle_separation'][
                        'attached_from_altitude_m']))
        if not converged:
            # Entegrasyon çökmüş: apoje, tepe hız/Mach, maksimum α ve
            # kararlılık hükmü YAYIMLANMAZ. Kısmi zaman serileri (çözücünün
            # çöküşe kadar gerçekten ürettiği değerler) korunur ama
            # 'end_reason' = 'solver_failed' ile açıkça damgalıdır; hiçbir
            # yerde uydurma yedek değer konmaz.
            for _key in ('apogee', 'apogee_time', 'max_speed', 'max_mach',
                         'max_alpha_deg', 'stable', 'lateral_drift_at_end'):
                out[_key] = None
        elif end_reason == 'tumble_detected':
            # ÖH D15 / P4B3-02 — TAKLA DA SONUÇ DEĞİLDİR (B6 deliğinin
            # kapatılmamış ikinci ağzı).
            #
            # ``tumble_event`` |omega| eşiğinde entegrasyonu KESER; kesme
            # anındaki irtifa ``apogee`` diye yayımlanıyordu. ÖLÇÜLDÜ
            # (kararsız araç, |w| > 15 rad/s):
            #   apogee = 449,21 m  @ dikey hız +131,59 m/s (HÂLÂ TIRMANIYOR)
            #   apogee = 396,53 m  @ +119,06 m/s
            #   apogee = 105,37 m  @ +105,85 m/s
            #   apogee = 365,14 m  @ +136,93 m/s
            # Dördünde de ``peak_values_are_lower_bounds`` bayrağı YOKTU ve
            # max_speed / max_mach "tepe" diye çıkıyordu. Bu sayıya en çok
            # muhtaç kullanıcı (kararsız tasarım) tam bu dala düşüyor.
            #
            # Zirveye VARILMADIĞI için apoje ve apoje anı yayımlanmaz;
            # ``stable`` de yayımlanmaz (hüküm ``max_alpha < 15°`` içerir ve
            # takla tam o koşulun çöktüğü olaydır — zaten False çıkardı ama
            # ÖLÇÜLMÜŞ bir hüküm değil, kesilmiş bir pencerenin hükmüdür).
            # Tepe hız/Mach kesme anına kadarki GERÇEK ölçümlerdir; üst
            # sınır değil ALT SINIR olarak damgalanır — time_limit dalıyla
            # birebir aynı sözleşme.
            for _key in ('apogee', 'apogee_time', 'stable'):
                out[_key] = None
            out['peak_values_are_lower_bounds'] = True
            # Beyan bir UYARI KODU değil, veri alanı olarak taşınır: yeni
            # bir i18n anahtarı bu kulvarın sahası dışındadır ve çevrilmemiş
            # bir kod ekranda ham anahtar olarak görünürdü.
            out['apogee_withheld_because'] = (
                'TUMBLE: the integration was cut when the body rate exceeded '
                'the tumble threshold, while the vehicle was still climbing '
                '(measured: +105 to +137 m/s vertical speed at the cut). The '
                'altitude at that instant is NOT an apogee, so apogee, time '
                'to apogee and the stability verdict are not reported. Peak '
                'speed, Mach and angle of attack are lower bounds measured '
                'before the cut.')
        elif end_reason == 'time_limit':
            # B6 (Faz 5) — ZAMAN SINIRI SONUÇ DEĞİLDİR.
            #
            # Eski kod alanları YALNIZ ``converged == False`` iken None
            # yapıyordu. Zaman sınırında ``sol.success`` True olduğu için
            # ``apogee = max(alt)`` — yani ENTEGRASYON UFKUNUN sonundaki
            # irtifa — "apoje" diye yayımlanıyordu. ÖLÇÜLDÜ (HEAD 9d3728e):
            #   t_max = 1 s      -> apogee = 46,19 m  @ apogee_time = 1,0 s
            #   thrust = 1e7 N   -> apogee = 787 781 371 m @ 400,0 s
            # İki koşuda da araç HÂLÂ TIRMANIYORDU; verilen sayı bir apoje
            # değil, ufkun kestiği yerdeki irtifadır.
            #
            # Zirveye varılmadığı için apoje ve apoje anı YAYIMLANMAZ.
            # ``stable`` de yayımlanmaz: hüküm ``max_alpha < 15°`` koşulunu
            # içerir ve bu koşul yalnız ufkun İÇİNDE ölçülmüştür — kalan
            # uçuşta aşılıp aşılmadığı bilinmiyor.
            # Tepe hız / Mach / α ufuk içindeki GERÇEK ölçümlerdir ama üst
            # sınır değil ALT SINIRDIR; ayrı bir bayrakla damgalanır.
            for _key in ('apogee', 'apogee_time', 'stable'):
                out[_key] = None
            out['peak_values_are_lower_bounds'] = True
            out['t_max_s'] = float(t_max)
            solve_warnings.append(_mk_warning(
                'warn.sixdof.integration_time_limit', 'error',
                t_max_s=float(t_max)))

        # --- KALKMAYAN ARAÇ SONUÇ DEĞİLDİR (ÖH D17 / P4B3-13) -----------
        # ÖLÇÜLDÜ (once.json K5): T/W = 0,3399 (100 N itki, 30 kg araç) ->
        # ``apogee = 0,0``, ``stable = True``, ``end_reason = 'ground'``,
        # HTTP 200, kalkışa dair tek kelime yok. Araç rampadan HİÇ
        # ayrılmadı; "apoje 0 m" bir uçuş sonucu değil, hiç olmayan bir
        # uçuşun ölçüsüdür ve ``stable`` hükmü (saf geometrik statik marj)
        # o hiç olmayan uçuş hakkında bir iddiaya dönüşüyor.
        #
        # Fail-closed: apoje, apoje anı ve kararlılık hükmü YAYIMLANMAZ.
        # Statik marj / CP / C_Nα SAF GEOMETRİDİR ve kalkıştan bağımsız
        # geçerlidir, bu yüzden korunur (aynı ayrım tumble/time_limit
        # dallarında da yapılıyor). Beyan bir UYARI KODU değil VERİ ALANI
        # olarak taşınır: yeni bir i18n anahtarı bu kulvarın sahası
        # dışındadır (D15 / P4B3-02 ile aynı gerekçe).
        if converged and not out['lifted_off']:
            for _key in ('apogee', 'apogee_time', 'stable'):
                out[_key] = None
            # ÖH D21 / OH-D19-24 — GEREKÇE ARTIK ÖLÇÜLEN T/W'YE BAKIYOR.
            # Eski metin KOŞULSUZ olarak "T/W is {twr} — below 1 the
            # vehicle cannot rise" diyordu. T/W ≥ 1 olduğu hâlde araç
            # kalkış eşiğini geçmeyen her vakada (çok kısa yanma, ağır
            # sürükleme, T/W = 1 tam dengesi) kullanıcıya YANLIŞ bir
            # gerekçe veriliyordu: sayı doğru, cümle yalan. Metnin
            # kendisi ürün yüzüne çıkan bir hükümdür ve yalnız gerçeği
            # söylemek zorundadır.
            _twr = self._liftoff_thrust_to_weight()
            _ortak = (
                'NO LIFTOFF: the vehicle never left the pad (peak altitude '
                'stayed within {eps:g} m of the ground plane). There is '
                'therefore no apogee, no time to apogee and no in-flight '
                'stability verdict to report. The static margin, centre of '
                'pressure and normal-force slope below are pure geometry '
                'and stay valid.').format(eps=LIFTOFF_ALTITUDE_EPS_M)
            if _twr < 1.0:
                _neden = (
                    ' Thrust-to-weight at ignition is {twr:.4g}: below 1 the '
                    'vehicle cannot rise.').format(twr=_twr)
            else:
                _neden = (
                    ' Thrust-to-weight at ignition is {twr:.4g}, i.e. NOT '
                    'below 1, so the thrust level is not the cause. Check '
                    'the burn time, the launch rail length ({rail:g} m) and '
                    'the drag model.').format(
                        twr=_twr, rail=self.rail_length)
            out['apogee_withheld_because'] = _ortak + _neden
            out['thrust_to_weight_at_ignition'] = _twr

        # --- V307/ONARIM-UÇUŞ (M7-UCUS-16) — NEGATİF STATİK MARJ: APOJE YOK ---
        # TEK KURAL: basınç merkezi ağırlık merkezinin ÖNÜNDEYSE (statik marj
        # dolu ya da boş ≤ 0) araç statik olarak kararsızdır; burnu uçuş
        # yolundan döner, entegrasyonun bulduğu tepe bir apoje değildir.
        # Takla eşiği (|ω| > 15 rad/s) bunu her zaman yakalamıyordu. ÖLÇÜLDÜ
        # (mühendis turu 19 Kas, M7-UCUS-5/16): katı, marj −4,00 → takla,
        # "apoje raporlanmadı"; hibrit rijit referans, marj −3,20 / −3,71 →
        # takla eşiği tetiklenmedi, α 89,7°, apoje anında hız 32,9 m/s ve
        # "apoje 514,8 m" yayımlandı. Statik marj ve hüküm (geometri) kalır.
        if (converged and out['lifted_off'] and out['apogee'] is not None
                and not (sm_full > 0.0 and sm_empty > 0.0)):
            for _key in ('apogee', 'apogee_time', 'apogee_msl_m'):
                out[_key] = None
            out['apogee_withheld_because'] = (
                'NEGATIVE STATIC MARGIN: the centre of pressure is ahead of '
                'the centre of gravity (static margin {f:.3g} / {e:.3g} cal, '
                'full / empty), so the vehicle is statically unstable and '
                'turns away from its flight path. The highest point of this '
                'integration is not an apogee and is not reported.').format(
                    f=float(sm_full), e=float(sm_empty))

        # --- V306/UÇUŞ-2 (M-SIVI-25) — UÇUŞUN NASIL BİTTİĞİ HÜKMÜN KENDİSİDİR
        # ÖLÇÜLDÜ (mühendis turu L5, tek F-1): araç 2,27 km'ye çıkıp yanma
        # SÜRERKEN (t = 81,9 s < t_b = 150 s) Mach 1,5'le yere çarptı;
        # ``end_reason = 'ground'`` iken ``stable = True`` yayımlanıyor, panel
        # "KARARLI" diyordu. Uçuş yere çarparak bittiyse kararlılık hükmü
        # kazanılmamıştır. Sayılar SİLİNMEZ (tepe irtifası, hız, α ölçümdür);
        # yayımlanmayan HÜKÜMDÜR, yerine uçuşun bitiş nedeni adıyla gelir.
        # Bu çözücüde 'ground' olayı yalnız apoje olayından ÖNCE tetiklenir
        # (apoje olayı yanma bitince ilk dikey hız sıfırında entegrasyonu
        # keser), yani 'ground' + kalkış = apojeye varmadan yere çarpma.
        _t_end = float(t[-1]) if t.size else None
        if not converged:
            _ucus = 'solver_failed'
        elif not out['lifted_off']:
            _ucus = 'no_liftoff'
        elif end_reason == 'ground':
            _ucus = ('ground_impact_under_power'
                     if (_t_end is not None and _t_end < self.t_burn)
                     else 'ground_impact_before_apogee')
            out['stable'] = None
        elif end_reason == 'tumble_detected':
            _ucus = 'tumble'
        elif end_reason == 'time_limit':
            _ucus = 'time_limit'
        else:
            _ucus = 'apogee'
        out['flight_verdict'] = {
            'flight': _ucus,
            'stability': stability_verdict_code(
                out['stable'], sm_full, sm_empty, max_alpha),
            't_end_s': _t_end,
            'burn_time_s': float(self.t_burn),
            'speed_at_end_m_s': (float(speed[-1]) if speed.size else None),
            'basis': (
                "'flight' names how the integration ended (apogee reached, "
                'no liftoff, ground impact before apogee - under power when '
                'the motor was still burning -, tumble, time limit or solver '
                "failure). 'stability' is given only for a flight that "
                'reached apogee: static margin above 1 calibre full and '
                'empty, and max_alpha_deg (inside alpha_window) below the '
                'linear-aerodynamics limit. A flight that ends in the ground '
                'gets no stability verdict: how the flight ended is the '
                'verdict.'),
        }
        # V307/K2 — çalkantı çıktıları (CALKANTI §B.3.3, §B.5): zaman alanı,
        # dört anda özdeğer/Hurwitz/ζ_min ve tek durumlu hüküm, rijit
        # karşılaştırma. Çalkantı bağlı değilse hiçbir anahtar eklenmez.
        if self._slosh is not None:
            from hrma.analysis import six_dof_slosh as _sds
            out.update(_sds.cozum_ciktilari(self, sol.t, sol.y, out,
                                            t_max, max_step))
            out['slosh_stability']['baslangic_beyan'] = _slosh_bas_beyan
        out['warnings'] = solve_warnings
        return out

    def _liftoff_thrust_to_weight(self) -> float:
        """Ateşleme anındaki T/W — ÖLÇÜLEN itkiden, uydurma yok.

        İtki eğrinin (ya da dikdörtgen profilin) t = 0 değeridir; ağırlık
        dolu kütle × sahadaki yerçekimidir (çözücünün kendi
        ``self.g_surface`` alanı; ikinci bir yerçekimi sabiti yazılmaz).
        """
        f0 = float(self._F_thrust[0]) if self._F_thrust.size else 0.0
        w = (self.m_dry + self.m_prop) * float(self.g_surface)
        return f0 / w if w > 0.0 else float('nan')

"""N₂O kendinden-basınçlı (self-pressurizing) tank blowdown modeli.

Hibrit motorlarda N₂O tankı regülatörsüz çalışır: sıvı çekildikçe tank
basıncı doygunluk basıncını izler, buharlaşma gizli ısısı sıvıyı soğutur ve
basınç yanma boyunca düşer. Bu modül literatürdeki DENGE (equilibrium)
blowdown modelini uygular (Whitmore & Chandler, JPP 27(4) 2011; Fernandez,
MSc 2009): tank içeriği her an tek sıcaklıkta doygun iki-faz kabul edilir.

Durum değişkenleri: (T, m_l, m_v). Her adımda:
  1. Enjektöre giden sıvı kütlesi düşülür (h_l entalpisiyle ayrılır),
  2. Sabit hacim + kalan iç enerji için yeni denge sıcaklığı çözülür:
       V_tank = m_l·v_l(T) + m_v·v_v(T)
       U      = m_l·u_l(T) + m_v·u_v(T)
     (T üzerinde bisection; U(T) sabit m,V'de monoton artan).

Sıvı tükenince faz 'vapor'a geçer ve kalan buhar adyabatik ideal-gaz
genleşmesiyle (γ≈1.27) modellenir — hibrit tasarımında sıvı tükenmesi
fiilen yanma sonudur, buhar fazı yalnızca kuyruk (tail-off) tahminidir.
Bu kuyruk modeline N₂O ÜÇLÜ NOKTASI (182.33 K / 87.84 kPa, NIST WebBook)
tabanı konmuştur: adyabatik bağıntının kendisi doğrudur ama alt sınırsız
uygulandığında modeli üçlü noktanın çok altına, fiziksel olmayan
sıcaklık/basınçlara götürür (bkz. ``N2OTankBlowdown._vapor_step``).

Özellik kaynağı: CoolProp (NIST REFPROP tabanlı) varsa doğrudan; yoksa
CoolProp'tan üretilmiş gömülü doygunluk tablosu (240-309 K) ile doğrusal
interpolasyon. Tablo değerleri Span-Wagner EOS'tan gelir; 293 K'de
Psat = 50.5 bar (literatürle uyumlu).

Bu modülün ``N2OSaturation`` sınıfı aynı zamanda **N₂O yoğunluğunun depo
genelindeki tek doğruluk kaynağıdır** (Z1 zinciri, 2026-08-27): enjektör ve
API yolları ``hrma.data.external_data_fetcher.oxidizer_reference_density``
üzerinden buraya bağlanır. Sabit yoğunluk kullanmak savunulamaz —
293 K'de dρ/dT = −7,65 kg/(m³·K), yani 1 K ≈ %1.

Varsayımlar ve sınırlar:
- Tank duvarı adyabatik (duvar ısıl kütlesi yok) → soğuma hafif fazla,
  basınç düşüşü hafif konservatif tahmin edilir.
- Faz dengesi anlık (denge modeli); gerçek tanklarda buharlaşma gecikmesi
  başlangıçta birkaç bar'lık geçici sapma yaratabilir.
- Tablo bandı 240-309 K; band dışı sorgu kenara KENETLENİR ve ``clamped``
  bayrağıyla raporlanır (F184).
- Kritik noktanın (309.52 K) üstü ve üçlü noktanın (182.33 K) altı
  FAIL-CLOSED'dır: orada doymuş sıvı yoktur, yaklaşık değer üretilmez.
"""

import numpy as np

try:
    from CoolProp.CoolProp import PropsSI
    COOLPROP_AVAILABLE = True
except ImportError:
    COOLPROP_AVAILABLE = False

# N₂O kritik nokta (NIST): modelin üst geçerlilik sınırı olarak kullanılır
N2O_T_CRIT = 309.52   # K

# Buhar (kuyruk) fazı adyabatik üssü — İDEAL GAZ değeri.
#
# ZARF BEYANI (v2.6.2 fizik denetimi, bulgu F187)
# ------------------------------------------------
# 1.27 değeri N₂O'nun İDEAL GAZ gamma'sıdır ve bu haliyle DOĞRUDUR:
# CoolProp 6.8.0 (N₂O: Lemmon & Span 2006 EOS) ile 300 K / 1 bar'da
# cp/cv = 1.2795 ölçüldü. Ancak bu üssün KULLANILDIĞI yer sıvı tükendiği
# andaki DOYGUN BUHAR halidir (tipik olarak ~293 K / ~50 bar) ve orada
# ideal gaz varsayımının kendisi geçersizdir. AYNI KAYNAKLA ÖLÇÜLDÜ:
#   T [K]   gamma_gerçek (doygun buhar)   rho_gerçek / rho_ideal
#   293.15  3.107  (1.279'un 2.43 katı)   158.0 / 91.2 kg/m³  (%-42.3)
#   280.0   2.173                         104.5 / 70.1 kg/m³  (%-32.9)
#   260.0   1.708                          57.6 / 44.6 kg/m³  (%-22.5)
#   240.0   1.522                          30.7 / 26.2 kg/m³  (%-14.7)
# Gerçek gamma'yı (3.107) ideal gaz bağıntısına KOYMUYORUZ: P/P0=(m/m0)^γ
# ve T/T0=(m/m0)^(γ−1) bağıntıları ideal gaz + sabit cp türetimidir; içine
# gerçek-akışkan cp/cv'si sokmak tutarsız bir melez üretir (ve kaynaksız bir
# katsayı uydurmak olur). Bunun yerine sabit ideal-gaz değeri korunur, zarf
# ihlali ``_begin_vapor_phase`` içinde AÇIKÇA raporlanır ve durum sözlüğüne
# ``vapor_ideal_gas`` bayrağı düşülür. Kuyruk fazı hibrit tasarımında yanma
# sonrasıdır; tasarım noktası sonuçlarını etkilemez.
N2O_GAMMA_VAPOR = 1.27

# N₂O üçlü noktası (NIST WebBook; CoolProp 6.8.0 ile teyit edildi:
# Ttriple = 182.33 K, ptriple = 87837 Pa). Buhar (kuyruk) fazının ALT
# fiziksel sınırıdır: bu noktanın altında N₂O katılaşır, sürekli gaz
# genleşmesi bağıntısı anlamını yitirir.
N2O_T_TRIPLE = 182.33      # K
N2O_P_TRIPLE = 87837.0     # Pa

# CoolProp/Span-Wagner'dan üretilmiş doygunluk tablosu (2026-07-12):
# T[K], Psat[Pa], rho_l, rho_v [kg/m³], h_l, h_v, u_l, u_v [J/kg]
_SAT_TABLE = np.array([
    (240.0, 1187771, 1049.7, 30.72, 98561, 398554, 97429, 359885),
    (243.0, 1310850, 1038.3, 33.89, 104249, 399174, 102987, 360496),
    (246.0, 1443032, 1026.7, 37.33, 109995, 399691, 108590, 361037),
    (249.0, 1584711, 1014.9, 41.06, 115802, 400101, 114241, 361503),
    (252.0, 1736292, 1002.8, 45.09, 121676, 400394, 119944, 361889),
    (255.0, 1898181, 990.4, 49.46, 127621, 400562, 125705, 362187),
    (258.0, 2070797, 977.6, 54.20, 133646, 400596, 131527, 362390),
    (261.0, 2254565, 964.6, 59.34, 139755, 400484, 137418, 362489),
    (264.0, 2449922, 951.1, 64.92, 145959, 400215, 143383, 362475),
    (267.0, 2657315, 937.2, 70.98, 152266, 399773, 149431, 362335),
    (270.0, 2877210, 922.8, 77.58, 158688, 399140, 155570, 362055),
    (273.0, 3110088, 907.8, 84.79, 165238, 398297, 161812, 361618),
    (276.0, 3356453, 892.3, 92.69, 171932, 397217, 168170, 361005),
    (279.0, 3616836, 876.0, 101.37, 178791, 395870, 174662, 360191),
    (282.0, 3891804, 859.0, 110.96, 185839, 394217, 181309, 359143),
    (285.0, 4181966, 840.9, 121.62, 193110, 392207, 188137, 357821),
    (288.0, 4487988, 821.7, 133.56, 200647, 389773, 195186, 356171),
    (291.0, 4810614, 801.0, 147.09, 208511, 386823, 202506, 354117),
    (294.0, 5150691, 778.5, 162.63, 216790, 383225, 210174, 351553),
    (297.0, 5509221, 753.4, 180.85, 225621, 378772, 218308, 348310),
    (300.0, 5887437, 724.7, 202.91, 235239, 373120, 227115, 344104),
    (303.0, 6286974, 690.1, 231.06, 246116, 365590, 237005, 338381),
    (306.0, 6710279, 643.6, 271.21, 259488, 354458, 249062, 329716),
    # --- Z1 UZATMASI (2026-08-27, aynı kaynak: CoolProp 6.8.0 / Lemmon &
    # Span 2006). Tablo 306 K'de bitiyordu; 35 °C'lik bir yaz günü tankı
    # 308,15 K demektir ve orada gerçek sıvı yoğunluğu 589,52 kg/m³ iken
    # tablo 643,6'ya KENETLENİYORDU → sessiz +%9,2 hata (kenetleme F184 ile
    # raporlanıyordu, ama sayı yine de aşağı akıyordu). Adım 3 K'den 1 K'ye
    # düşürüldü: kritik noktaya yaklaşırken eğrilik patlıyor (dρ/dT 306 K'de
    # −20,8 kg/(m³·K)), 3 K'lik doğrusal ara değerleme burada yetersiz.
    (307.0, 6857350, 622.4, 290.24, 265136, 349091, 254120, 325465),
    (308.0, 7007848, 594.7, 315.83, 272184, 341856, 260399, 319667),
    (309.0, 7162337, 548.6, 359.50, 283181, 329643, 270124, 309720),
])

_T_MIN, _T_MAX = float(_SAT_TABLE[0, 0]), float(_SAT_TABLE[-1, 0])

# ÖH D22 / P4B4-12 — TABLO BANDI ARTIK KAMUYA AÇIK TEK KAYNAK.
# Tüketiciler (ör. ``hrma.utils.injector_design``) bandı kendi kopyasıyla
# değil buradan okur; ikinci bir sayı yazılmaz (doktrin-4).
SAT_TABLE_T_MIN = _T_MIN
SAT_TABLE_T_MAX = _T_MAX


class N2OSaturation:
    """N₂O doygunluk özellikleri: CoolProp varsa EOS, yoksa gömülü tablo.

    Tablo yolu 240-306 K bandı DIŞINDA sorgulanırsa değer banda kenetlenir.
    Kenetleme artık sessiz değildir (v2.6.2 fizik denetimi, bulgu F184):
    ``clamped`` bayrağı ve ``clamp_t_min/clamp_t_max`` en uç sorgu
    sıcaklıklarını tutar; defter ``clamp_report()`` ile okunur ve
    ``N2OTankBlowdown.simulate()`` çıktısında ``saturation_clamp``
    alanı olarak kullanıcıya taşınır (ÖH D22 / P4B4-12).

    Band DIŞINI doğrudan sorgulayan tüketiciler için kenetleme değil
    ``require_table_band()`` kapısı geçerlidir: kenetlenmiş kenar
    değeri sorulan sıcaklığın değeri değildir ve yayımlanmaz.
    """

    def __init__(self, use_coolprop=True):
        self.use_coolprop = bool(use_coolprop and COOLPROP_AVAILABLE)
        # F184: tablo bandı dışına taşan sorguların defteri
        self.clamped = False
        self.clamped_calls = 0
        self.clamp_t_min = float('inf')
        self.clamp_t_max = float('-inf')

    @staticmethod
    def _check_state(T):
        """Doyma hâlinin FİZİKSEL zarfı — dışında sayı üretilmez (Z1).

        Kritik noktanın (309,52 K) üstünde doymuş sıvı/buhar ayrımı yoktur;
        tablo yolu orada bandın kenarına kenetlenip 309,0 K'nin değerini
        döndürürdü, yani var olmayan bir hâl için "yaklaşık değer" üretirdi.
        Üçlü noktanın (182,33 K) altında da sıvı yoktur (katılaşır).
        Kenetleme bir belirsizlik bildirimidir; YOK olan bir hâli
        yaklaşıklamak değildir — bu yüzden burası fail-closed'dır.
        """
        T = float(T)
        if not np.isfinite(T):
            raise ValueError(
                f'N2O saturation state requires a finite temperature; '
                f'got {T!r}')
        if T >= N2O_T_CRIT:
            raise ValueError(
                f'{T:.2f} K is at or above the N2O critical temperature '
                f'({N2O_T_CRIT:.2f} K, NIST WebBook): there is no saturated '
                'liquid/vapour split above it, so no value is published.')
        if T < N2O_T_TRIPLE:
            raise ValueError(
                f'{T:.2f} K is below the N2O triple point '
                f'({N2O_T_TRIPLE:.2f} K, NIST WebBook): the fluid is solid '
                'there and the saturation curve does not exist.')
        return T

    def clamp_report(self):
        """F184 kenetleme defterinin OKUNABİLİR yüzü (ÖH D22 / P4B4-12).

        ÖLÇÜLDÜ (taban b84b10a, ``once.json`` P4B4-12): ``clamped`` /
        ``clamped_calls`` / ``clamp_t_min`` / ``clamp_t_max`` dörtlüsü
        yazılıyordu ama ``hrma/`` altında OKUYAN TEK BİR SATIR YOKTU —
        sınıf docstring'i "tank bunları okuyup kullanıcıya raporlar"
        diyordu, tank raporlamıyordu. Defter artık tek çağrıyla okunur ve
        ``N2OTankBlowdown.simulate()`` çıktısında yayımlanır.

        DİKKAT: defter NESNE ÖMRÜ boyunca birikir. Modül düzeyi paylaşılan
        bir örnek (ör. ``injector_design._SAT_N2O``) üstünde okunursa
        sayı O ÖRNEĞİN tüm geçmişini kapsar, tek bir isteği değil — bu
        yüzden istek başına hüküm için ``require_table_band`` kullanılır.
        """
        return {
            'clamped': bool(self.clamped),
            'clamped_calls': int(self.clamped_calls),
            'clamp_t_min_K': (None if self.clamp_t_min == float('inf')
                              else float(self.clamp_t_min)),
            'clamp_t_max_K': (None if self.clamp_t_max == float('-inf')
                              else float(self.clamp_t_max)),
            'table_t_min_K': SAT_TABLE_T_MIN,
            'table_t_max_K': SAT_TABLE_T_MAX,
        }

    @staticmethod
    def require_table_band(T):
        """Gömülü tablonun ÇÖZEBİLDİĞİ bandın kapısı — fail-closed.

        ÖH D22 / P4B4-12. ``_interp`` band dışında bandın KENARININ
        değerini döndürür; bu, tankın kendi ``_flag_out_of_band``
        beyanıyla birlikte anlamlıdır (blowdown'da sıcaklık düşer, kenete
        dayanmak beyanla birlikte kabul edilir). Ama band dışını DOĞRUDAN
        sorgulayan bir tüketici için o sayı SORULAN sıcaklığın değeri
        DEĞİLDİR ve kenetlemeyi okuyan kimse yoktu.

        ÖLÇÜLDÜ (taban b84b10a, ``once.json`` P4B4-12): tablo yolunda
        psat(200 K) = psat(230 K) = psat(239 K) = 11,8777 bar (240 K'nin
        değeri) ve ``InjectorDesign(oxidizer_temp=230)``
        ``p_vapor_bar = 11,8777``'yi "N2O saturation curve at 230.00 K"
        künyesiyle yayımlıyordu — 230 K'de gerçek doyma basıncı bu değil.
        Fiziksel zarf (üçlü nokta - kritik nokta) ``_check_state`` ile
        zaten savunuluyor; burada savunulan TABLO zarfıdır.

        Zarf içindeki T'yi float olarak döndürür, dışındakini reddeder.
        """
        T = N2OSaturation._check_state(T)
        if T < SAT_TABLE_T_MIN or T > SAT_TABLE_T_MAX:
            raise ValueError(
                f'{T:.2f} K is outside the embedded N2O saturation table '
                f'band [{SAT_TABLE_T_MIN:.0f}, {SAT_TABLE_T_MAX:.0f}] K '
                f'(CoolProp 6.8.0 / Lemmon & Span 2006). The table can only '
                f'be evaluated by clamping to the band edge there, and the '
                f'edge value is not the saturation state at {T:.2f} K, so no '
                f'number is published for it.')
        return T

    def _interp(self, T, col):
        T_req = self._check_state(T)
        if T_req < _T_MIN or T_req > _T_MAX:
            # F184: banda kenetlenen sorgu artık deftere işleniyor. Kenetlenen
            # anda dönen değer bandın KENARININ değeridir (ör. 240 K'de
            # Psat = 11.88 bar), sorulan sıcaklığın fiziksel değeri değildir.
            self.clamped = True
            self.clamped_calls += 1
            self.clamp_t_min = min(self.clamp_t_min, T_req)
            self.clamp_t_max = max(self.clamp_t_max, T_req)
        T = float(np.clip(T_req, _T_MIN, _T_MAX))
        return float(np.interp(T, _SAT_TABLE[:, 0], _SAT_TABLE[:, col]))

    def _cp(self, T, output, quality):
        # Z1: aynı zarf kapısı CoolProp yolunda da geçerli — iki yol aynı
        # sınırı savunmazsa "CoolProp kuruluysa başka, değilse başka" bir
        # ürün doğar (tam olarak Z1'in kök hastalığı: kanal var, kapı yok).
        return PropsSI(output, 'T', self._check_state(T), 'Q', quality, 'N2O')

    def psat(self, T):
        return self._cp(T, 'P', 0) if self.use_coolprop else self._interp(T, 1)

    def rho_l(self, T):
        return self._cp(T, 'D', 0) if self.use_coolprop else self._interp(T, 2)

    def rho_v(self, T):
        return self._cp(T, 'D', 1) if self.use_coolprop else self._interp(T, 3)

    def h_l(self, T):
        return self._cp(T, 'H', 0) if self.use_coolprop else self._interp(T, 4)

    def h_v(self, T):
        return self._cp(T, 'H', 1) if self.use_coolprop else self._interp(T, 5)

    def u_l(self, T):
        return self._cp(T, 'U', 0) if self.use_coolprop else self._interp(T, 6)

    def u_v(self, T):
        return self._cp(T, 'U', 1) if self.use_coolprop else self._interp(T, 7)


class N2OTankBlowdown:
    """Denge iki-faz N₂O tank blowdown simülatörü.

    Kullanım:
        tank = N2OTankBlowdown.from_oxidizer_mass(m_ox=16.5, T_init=293.15)
        state = tank.step(mdot_out=1.2, dt=0.05)   # her çağrıda ilerler
        # veya: hist = tank.simulate(mdot_out=1.2, duration=10.0, dt=0.05)
    """

    def __init__(self, tank_volume, initial_temperature=293.15,
                 liquid_fill_fraction=..., use_coolprop=True):  # ... -> dosya sonu (KU H-1)
        if not (_T_MIN <= initial_temperature <= _T_MAX):
            raise ValueError(
                f"the tank temperature of {initial_temperature:.1f} K is "
                f"outside the {_T_MIN:.0f}-{_T_MAX:.0f} K range of the N2O "
                f"tank model")
        if not (0.05 <= (liquid_fill_fraction := resolve_liquid_fill_fraction(liquid_fill_fraction)) <= 0.98):  # noqa: E501
            raise ValueError("the liquid fill fraction must be between 0.05 "
                             "and 0.98: a tank filled completely with liquid "
                             "can burst when it warms up")
        self.props = N2OSaturation(use_coolprop=use_coolprop)
        self.V = float(tank_volume)              # m³
        self.T = float(initial_temperature)      # K
        V_l = self.V * liquid_fill_fraction
        V_v = self.V - V_l
        self.m_l = V_l * self.props.rho_l(self.T)   # kg sıvı
        self.m_v = V_v * self.props.rho_v(self.T)   # kg buhar (ullage)
        self.phase = 'two_phase'
        self._history = []
        # Buhar (kuyruk) fazı zarf bayrağı (F077): üçlü nokta tabanına
        # ulaşıldığında False olur ve warnings'e bir kez açıklama eklenir.
        self.vapor_model_valid = True
        # F184: iki-faz çözümü 240-306 K doygunluk bandına kenetlendiğinde
        # True olur; kenetli adımların P/T değerleri bant KENARININ değeridir.
        self.out_of_band = False
        self.band_clamped_steps = 0
        # F187: buhar kuyruğu ideal-gaz bağıntısıyla yürüyor mu (faz 'vapor'
        # olduğu sürece True) — durum sözlüğünde raporlanır.
        self.vapor_ideal_gas = False
        self.warnings = []

    @classmethod
    def from_oxidizer_mass(cls, oxidizer_mass, initial_temperature=293.15,
                           liquid_fill_fraction=..., use_coolprop=True):
        """Gerekli oksitleyici kütlesinden tank hacmini boyutlandırır."""
        props = N2OSaturation(use_coolprop=use_coolprop)
        rho_l = props.rho_l(initial_temperature)
        tank_volume = (oxidizer_mass / rho_l) / resolve_liquid_fill_fraction(liquid_fill_fraction)  # noqa: E501
        tank = cls(tank_volume, initial_temperature,
                   liquid_fill_fraction, use_coolprop)
        # V307/CI-KIRMIZI: tank m_ox'a göre boyutlandı; ateşlemedeki sıvı
        # tanım gereği m_ox'tur (V·f·ρ_l geri dönüşü son basamakta platforma
        # göre kayıyordu: CI 44290629774, 12,502164616605832 ⟷ …834).
        tank.m_l = float(oxidizer_mass)
        return tank

    # ---- iç enerji / hacim tutarlılığı ----

    def _split_masses(self, T, m_total):
        """Verilen T'de sabit hacim kısıtıyla sıvı/buhar ayrışımı.

        V = m_l·v_l + m_v·v_v ve m = m_l + m_v →
        m_l = (V − m·v_v) / (v_l − v_v)
        """
        v_l = 1.0 / self.props.rho_l(T)
        v_v = 1.0 / self.props.rho_v(T)
        m_l = (self.V - m_total * v_v) / (v_l - v_v)
        m_v = m_total - m_l
        return m_l, m_v

    def _internal_energy(self, T, m_total):
        m_l, m_v = self._split_masses(T, m_total)
        return m_l * self.props.u_l(T) + m_v * self.props.u_v(T), m_l, m_v

    @property
    def pressure(self):
        """Anlık tank basıncı [Pa]."""
        if self.phase == 'vapor':
            return self._vapor_pressure
        return self.props.psat(self.T)

    @property
    def liquid_mass(self):
        return max(self.m_l, 0.0)

    @property
    def vapor_mass(self):
        return max(self.m_v, 0.0)

    def step(self, mdot_out, dt):
        """Tankı dt kadar ilerletir; enjektöre mdot_out·dt sıvı verir.

        Dönen sözlük: {'time_step': dt, 'P': Pa, 'T': K, 'm_liquid': kg,
        'm_vapor': kg, 'phase': str, 'mdot_delivered': kg/s}
        Sıvı biterse kalan kütle buhar fazından (azaltılmış debiyle) verilir.
        """
        dm = float(mdot_out) * float(dt)

        if self.phase == 'vapor':
            return self._vapor_step(dm, dt, mdot_out)

        if dm >= self.m_l:
            # Bu adımda sıvı tükeniyor → buhar fazına geçiş
            dm = self.m_l
            delivered = dm / dt if dt > 0 else 0.0
            self._begin_vapor_phase()
            self.m_l = 0.0
            return self._pack_state(dt, delivered)

        # 1) Sıvı çek: kütle ve iç enerji düşer (çıkan akış h_l taşır)
        h_l = self.props.h_l(self.T)
        U_target = (self.m_l * self.props.u_l(self.T)
                    + self.m_v * self.props.u_v(self.T)) - dm * h_l
        m_total = self.m_l + self.m_v - dm

        # 2) Yeni denge sıcaklığı: U(T; m,V) = U_target, T üzerinde bisection.
        #    U(T) sabit (m, V)'de monoton arttığı için kök tekildir.
        T_lo, T_hi = _T_MIN, min(self.T + 2.0, _T_MAX)
        f_lo, _, _ = self._internal_energy(T_lo, m_total)
        f_lo -= U_target
        f_hi, _, _ = self._internal_energy(T_hi, m_total)
        f_hi -= U_target
        if f_lo > 0:
            # Hedef enerji bandın altında (aşırı soğuma) → banda kenetle.
            # F184: kenetleme artık sessiz DEĞİL — bayrak + tek seferlik uyarı.
            self.T = T_lo
            self._flag_out_of_band('below')
        elif f_hi < 0:
            self.T = T_hi
            if T_hi >= _T_MAX - 1e-9:
                # Yalnız bandın ÜST kenarına dayandıysa zarf ihlalidir;
                # T_hi = T+2 K braketine dayanma zarf ihlali değildir
                # (blowdown'da sıcaklık düşer, 2 K'lik braket yeterlidir).
                self._flag_out_of_band('above')
        else:
            for _ in range(60):
                T_mid = 0.5 * (T_lo + T_hi)
                f_mid, _, _ = self._internal_energy(T_mid, m_total)
                f_mid -= U_target
                if abs(f_mid) < 1.0:  # 1 J mutlak tolerans
                    break
                if f_mid > 0:
                    T_hi = T_mid
                else:
                    T_lo = T_mid
            self.T = 0.5 * (T_lo + T_hi)

        _, self.m_l, self.m_v = self._internal_energy(self.T, m_total)
        if self.m_l <= 0.0:
            self._begin_vapor_phase()
            self.m_l = 0.0

        return self._pack_state(dt, mdot_out)

    def _flag_out_of_band(self, side):
        """İki-faz çözümünün 240-306 K bandına kenetlendiğini raporlar.

        DÜZELTME (v2.6.2 fizik denetimi, bulgu F184)
        --------------------------------------------
        Eskiden ``if f_lo > 0: self.T = T_lo`` satırı SESSİZCE çalışıyordu:
        ne uyarı üretiliyor ne de durum sözlüğünde bir bayrak vardı. Kenetlenen
        adımda raporlanan basınç artık fiziksel çözüm değil, bant tabanının
        değeridir (240 K → Psat = 11.878 bar) ve bu değer kullanıcıya P(t)
        eğrisi olarak çizilmektedir. ÖLÇÜLDÜ (bu depoda, tablo yolu):
          * from_oxidizer_mass(16.5 kg, 243 K), ṁ=1.2 kg/s, 20 s →
            iki-faz adımlarının 140'ı bant tabanına kenetlendi ve hepsi
            aynı 11.878 bar'ı bildirdi; ÜRETİLEN UYARI SAYISI: 0.
          * from_oxidizer_mass(3.0 kg, 241 K), ṁ=0.4 kg/s, 12 s → 118 adım.
          * Nominal senaryoda (293.15 K başlangıç) kenetli adım YOK — bulgu
            yalnız düşük başlangıç sıcaklığı senaryolarını etkiler.
        Bandın kaynağı gömülü CoolProp/Span-Wagner doygunluk tablosudur
        (240-306 K); N₂O kritik noktası 309.52 K (NIST WebBook).
        """
        self.band_clamped_steps += 1
        if self.out_of_band:
            return
        self.out_of_band = True
        edge_T = _T_MIN if side == 'below' else _T_MAX
        edge_P = self.props.psat(edge_T)
        self.warnings.append(
            f"MODEL BAND: the two-phase solution hit the "
            f"{_T_MIN:.0f}-{_T_MAX:.0f} K saturation-table band "
            f"({'lower' if side == 'below' else 'upper'} edge, {edge_T:.0f} K "
            f"/ {edge_P / 1e5:.2f} bar) and is CLAMPED there. Temperature and "
            f"pressure reported from this instant on are the band-edge values, "
            f"not a physical solution — the tank state left the validity "
            f"envelope of the embedded N2O saturation data (CoolProp/"
            f"Span-Wagner table; N2O critical point 309.52 K, NIST WebBook).")

    def _begin_vapor_phase(self):
        """Sıvı tükendi: kalan buharı adyabatik ideal-gaz olarak modelle.

        F187: bu geçişte ideal-gaz varsayımının ÖLÇÜLEN geçersizlik boyutu
        kullanıcıya bildirilir (bkz. ``N2O_GAMMA_VAPOR`` sabitinin başındaki
        zarf beyanı). Kuyruk fazı hibrit yanışında yanma sonrasıdır.
        """
        self.phase = 'vapor'
        self._vapor_pressure = self.props.psat(self.T)
        self._vapor_T = self.T
        self._vapor_m0 = max(self.m_v, 1e-9)
        self._vapor_P0 = self._vapor_pressure
        if not self.vapor_ideal_gas:
            self.vapor_ideal_gas = True
            self.warnings.append(
                f"IDEAL-GAS TAIL-OFF: the liquid is exhausted at "
                f"{self.T:.1f} K / {self._vapor_P0 / 1e5:.1f} bar and the "
                f"remaining vapour is expanded with the IDEAL-GAS adiabatic "
                f"relation (gamma = {N2O_GAMMA_VAPOR}, the ideal-gas value of "
                f"N2O: CoolProp 6.8.0 cp/cv at 300 K / 1 bar = 1.279). At the "
                f"SATURATED-VAPOUR state where it is applied the assumption "
                f"does not hold: the real cp/cv at 293 K saturated vapour is "
                f"3.107 (2.4x) and the real vapour density 158.0 kg/m3 versus "
                f"91.2 kg/m3 from p/(RT) (-42%). The tail-off curve is an "
                f"order-of-magnitude estimate only; the liquid-phase results "
                f"up to this instant are unaffected.")

    def _vapor_step(self, dm, dt, mdot_requested):
        """Buhar (kuyruk) fazı: sabit hacimde kütle çekilen adyabatik gaz.

        Sabit V'de P/P0 = (m/m0)^γ, T/T0 = (m/m0)^(γ−1) (adyabatik + ideal
        gaz) yaklaşımı. Bağıntının türetimi doğrudur, ancak ZARFI sınırlıdır.

        ÜÇLÜ NOKTA TABANI (2026-07-25 fizik denetimi, F077)
        ---------------------------------------------------
        Eskiden ``ratio`` yalnız 1e-6 ile taban yapılıyordu ve başka hiçbir
        fiziksel sınır yoktu. Her adımda buharın en fazla %80'i çekildiği için
        oran geometrik olarak küçülüyor ve model N₂O'yu üçlü noktasının
        (182.33 K / 87.84 kPa, NIST WebBook) çok altına götürüyordu. ÖLÇÜLDÜ
        (bu depoda, CoolProp açık):
          * from_oxidizer_mass(16.5 kg, 293.15 K), ṁ=1.2 kg/s, 14 s →
            sıvı ~12.5 s'de bitiyor (doğru), sonra T_son = 166.0 K,
            P_son = 3.01 bar — üçlü noktanın 16 K ALTINDA.
          * T_init = 253 K senaryosunda T_min = 26.2 K, P_min = 3.6e-4 bar;
          * from_oxidizer_mass(2.0 kg), ṁ=1.0 kg/s, 5 s → T_son = 6.6 K.
        Bu değerler fiziksel olarak imkânsızdır ve P(t)/T(t) eğrisi kullanıcıya
        çizilmektedir. Artık T ve P üçlü noktada kenetlenir, ``vapor_model_valid``
        False olur ve bir kez uyarı üretilir. Kütle defteri (m_v) bozulmadan
        korunur; yalnız durum değişkenleri kenetlenir.
        """
        dm = min(dm, 0.8 * self.m_v)  # buharın tamamı tek adımda çekilemez
        self.m_v -= dm
        ratio = max(self.m_v / self._vapor_m0, 1e-6)
        p_ad = self._vapor_P0 * ratio ** N2O_GAMMA_VAPOR
        t_ad = self._vapor_T * ratio ** (N2O_GAMMA_VAPOR - 1.0)

        if t_ad <= N2O_T_TRIPLE or p_ad <= N2O_P_TRIPLE:
            # Üçlü noktanın altı: sürekli gaz genleşmesi geçersiz (katılaşma).
            self._vapor_pressure = min(self._vapor_pressure, N2O_P_TRIPLE)
            self.T = min(self.T, N2O_T_TRIPLE)
            if self.vapor_model_valid:
                self.vapor_model_valid = False
                self.warnings.append(
                    "Vapour tail-off reached the N2O triple point "
                    f"({N2O_T_TRIPLE:.2f} K / {N2O_P_TRIPLE / 1e3:.1f} kPa, "
                    "NIST WebBook): the adiabatic ideal-gas expansion is no "
                    "longer valid below this state (the fluid would freeze). "
                    "Pressure and temperature are clamped at the triple point "
                    "and the tail-off beyond this instant is NOT modelled — "
                    "treat the burn as over.")
        else:
            self._vapor_pressure = p_ad
            self.T = t_ad
        delivered = dm / dt if dt > 0 else 0.0
        return self._pack_state(dt, delivered)

    def _pack_state(self, dt, mdot_delivered):
        state = {
            'time_step': dt,
            'P': self.pressure,
            'T': self.T,
            'm_liquid': self.liquid_mass,
            'm_vapor': self.vapor_mass,
            'phase': self.phase,
            'mdot_delivered': mdot_delivered,
            # F077: buhar kuyruğu üçlü nokta tabanına dayandıysa bu adımın
            # P/T değerleri kenetlenmiştir, fiziksel bir çözüm değildir.
            'vapor_model_valid': bool(self.vapor_model_valid),
        }
        self._history.append(state)
        return state

    def simulate(self, mdot_out, duration, dt=0.05):
        """Sabit debiyle blowdown; zaman serilerini döndürür.

        ÜÇLÜ NOKTA SONRASI SERİ KESİLİR (ÖH D22 / P4B4-13)
        ---------------------------------------------------
        ÖLÇÜLDÜ (taban b84b10a, ``once.json`` P4B4-13;
        ``from_oxidizer_mass(16.5 kg, 293,15 K)``, ṁ=1,2 kg/s, 14 s,
        dt=0,05 s, CoolProp açık): ``pressure`` dizisinin son beş değeri
        [5,9800 | 5,1997 | 0,8784 | 0,8784 | 0,8784] bar idi — kuyruk
        üçlü noktaya (0,8784 bar) çarptığı adımda eğriye TEK ADIMDA
        5,9197 KATLIK süreksiz düşüş giriyor, ardından kenetlenmiş sabit
        değer dizide kalmaya devam ediyordu. ``_vapor_step`` uyarısı
        "the tail-off beyond this instant is NOT modelled — treat the burn
        as over" diyor; buna rağmen modellenmeyen bölge kullanıcıya
        çizilen dizide duruyordu (doktrin-1: kazanılmamış sayı
        yayımlanmaz).

        Yeni davranış: model geçersizleşen ADIM DAHİL yayımlanmaz; seri
        son GEÇERLİ örnekte biter ve kesme adıyla/sayısıyla beyan edilir
        (``truncated``, ``truncated_at_s``, ``samples_modelled``,
        ``samples_requested``, ``truncation_reason``). ``step()`` API'si
        değişmez — artımlı çağıran ``vapor_model_valid`` bayrağını adım
        adım görmeye devam eder.
        """
        n = max(int(round(duration / dt)), 1)
        t, P, T, ml, mv = [], [], [], [], []
        kesildi = False
        kesme_nedeni = None
        for i in range(n):
            gecerliydi = bool(self.vapor_model_valid)
            s = self.step(mdot_out, dt)
            if gecerliydi and not self.vapor_model_valid:
                # Bu adımda üçlü nokta tabanı bağladı: adımın P/T değerleri
                # kenetlenmiş taban değerleridir, fiziksel çözüm değil.
                kesildi = True
                kesme_nedeni = (
                    f'the vapour tail-off reached the N2O triple point '
                    f'({N2O_T_TRIPLE:.2f} K / {N2O_P_TRIPLE / 1e3:.1f} kPa, '
                    f'NIST WebBook) at t = {(i + 1) * dt:.3f} s; the '
                    f'adiabatic ideal-gas expansion is not valid below that '
                    f'state, so no pressure/temperature samples are '
                    f'published from this instant on')
                break
            t.append((i + 1) * dt)
            P.append(s['P'])
            T.append(s['T'])
            ml.append(s['m_liquid'])
            mv.append(s['m_vapor'])
        return {
            'time': np.array(t),
            'pressure': np.array(P),
            'temperature': np.array(T),
            'liquid_mass': np.array(ml),
            'vapor_mass': np.array(mv),
            'phase': self.phase,
            'vapor_model_valid': bool(self.vapor_model_valid),
            'warnings': list(self.warnings),
            # P4B4-13: seri istenen süreden KISA ise nedeni adıyla döner.
            'truncated': bool(kesildi),
            'truncated_at_s': (float(len(t) * dt) if kesildi else None),
            'truncation_reason': kesme_nedeni,
            'samples_modelled': int(len(t)),
            'samples_requested': int(n),
            # P4B4-12: doyma tablosunun kenetleme defteri artık OKUNUYOR ve
            # çağırana taşınıyor (sınıf docstring'inin iddiası karşılandı).
            'saturation_clamp': self.props.clamp_report(),
        }

    def vapor_tail_off_envelope(self, ambient_pressure_pa):
        """Yürünmeyen buhar kuyruğu bu modelin zarfını TERK EDER Mİ?

        NEDEN VAR (ÖH D28 / OH-D27-09)
        ------------------------------
        ``TransientBallistics.solve`` yürüyüşü sıvı tükendiği anda durur
        (``end_event = 'oxidizer_depleted'``), yani buhar kuyruğu HİÇ
        integre edilmez. Sonuç: ``vapor_model_valid`` o yürüyüşte YAPISAL
        OLARAK True'dur — üçlü nokta tabanı (``_vapor_step``) hiç
        yoklanmadığı için asla ateşlenemez. "Hep doğru" bir bayrak, olmayan
        bir kapıyı varmış gibi gösterir.

        Bu metot kapıyı ANALİTİK olarak yoklar ve bunu bir debi/enjektör
        modeline İHTİYAÇ DUYMADAN yapar. ``_vapor_step`` yolu sabit hacimde
        adyabatik ideal gazdır:

            P/P0 = r**g,      T/T0 = r**(g-1),      r = m_v / m_v0

        Durum yalnız KALAN KÜTLE ORANI ``r`` ile parametrelenir; zaman ve
        ṁ yalnız r'ye ne kadar hızlı inildiğini belirler, hangi (P, T)
        ikilisinden geçileceğini DEĞİL. Dolayısıyla "kuyruk üçlü noktayı
        geçer mi" sorusu iki eşik oranının kıyasına indirger:

          * akış, tank basıncı aşağı akış basıncına (en iyi hâlde ortam)
            düştüğünde durur:      r_stop   = (Pa/P0)**(1/g)
          * üçlü nokta sıcaklık ayağından r_T = (T_t/T0)**(1/(g-1)),
            basınç ayağından       r_P = (P_t/P0)**(1/g);
            hangisi ÖNCE gelirse (BÜYÜK r) o belirler:
                                   r_triple = max(r_T, r_P)

        Zarf terk edilir  <=>  r_stop < r_triple.

        BOYUT: r, P/P0, T/T0 ve iki üs (1/g, 1/(g-1)) boyutsuzdur; bağıntının
        iki yanı da salt orandır, birim taşımaz. Basınçlar Pa, sıcaklıklar K
        cinsinden ve KENDİ referanslarına bölünerek girer.

        Kaynak: adyabatik bağıntı ideal gaz + sabit cp türetimidir (Sutton &
        Biblarz, *Rocket Propulsion Elements*, 9. baskı, Böl. 3); N₂O tank
        boşalmasında aynı yaklaşım kuyruk (tail-off) fazı için Zilliac &
        Karabeyoglu, AIAA 2005-3549 ("Modeling of Propellant Tank
        Pressurization") ve Whitmore & Chandler, JPP 26(4) 2010'da
        kullanılır. Üçlü nokta 182,33 K / 87,84 kPa (NIST WebBook, CoolProp
        6.8.0 teyidi; bkz. ``N2O_T_TRIPLE`` / ``N2O_P_TRIPLE``).

        ÖLÇÜLDÜ (``docs/scofield/raw/OH/D28/hibrit/a1/once.json``, K3): altı
        senaryonun ALTISINDA da r_stop < r_triple (nominal 0,0659 < 0,2222),
        yani yürünmeyen kuyruk bu modelin geçerlilik zarfını terk ederdi.
        Yürüyüşün orada durması bu yüzden keyfî bir kesme değil MODEL
        SINIRIDIR — ve söylenmesi gereken şey budur.

        Dönüş: oranları ve ``leaves_envelope`` hükmünü taşıyan sözlük. Sayı
        uydurulmaz: ``ambient_pressure_pa`` yoksa hüküm None kalır.
        """
        g = float(N2O_GAMMA_VAPOR)
        if self.phase == 'vapor':
            T0 = float(self._vapor_T)
            P0 = float(self._vapor_P0)
        else:
            T0 = float(self.T)
            P0 = float(self.props.psat(T0))
        r_T = (N2O_T_TRIPLE / T0) ** (1.0 / (g - 1.0))
        r_P = (N2O_P_TRIPLE / P0) ** (1.0 / g)
        r_triple = max(r_T, r_P)
        if ambient_pressure_pa is None or float(ambient_pressure_pa) < 0.0:
            r_stop = None
            terk = None
        else:
            r_stop = (float(ambient_pressure_pa) / P0) ** (1.0 / g)
            terk = bool(r_stop < r_triple)
        return {
            'onset_temperature_K': T0,
            'onset_pressure_Pa': P0,
            'gamma': g,
            'mass_ratio_at_flow_stop': r_stop,
            'mass_ratio_at_triple_point': float(r_triple),
            'leaves_envelope': terk,
        }


# KU H-1 (K20, 6 Eki 2026) — SIVI DOLULUK KESRİ TEK TANIMI.
# N2OTankBlowdown.__init__ ve from_oxidizer_mass imzalarında çıplak 0.85
# literal'i duruyordu; aynı değerin adlı tek tanımı
# ``hrma.engines.hybrid_rocket_engine.TANK_FILL_FRACTION_DEFAULT``'tur. O modül
# bu modülü (external_data_fetcher ve injector_design üzerinden) modül
# düzeyinde içe aktardığı için burada modül düzeyinde içe aktarma döngü
# olur. Bu yüzden imza varsayılanı Ellipsis (``...``) nöbetçisidir ve ilk
# kullanımda tek tanımdan okunur. Sayı DEĞİŞMEDİ. Açık None eskisi gibi
# reddedilir (nöbetçi None değildir; sessiz varsayılana düşüş yok). Blok
# dosyanın SONUNDADIR: serileştirici adres defteri
# (tests/test_fazb_serilestirici_esligi.py S2, _pack_state satırı) kaymasın.
LIQUID_FILL_FRACTION_DEFAULT_SENTINEL = ...


def resolve_liquid_fill_fraction(value):
    """Nöbetçiyi tek tanımdaki değere çevirir; başka her değeri aynen döndürür."""
    if value is LIQUID_FILL_FRACTION_DEFAULT_SENTINEL:
        from hrma.engines.hybrid_rocket_engine import (
            TANK_FILL_FRACTION_DEFAULT)
        return TANK_FILL_FRACTION_DEFAULT
    return value


# KARAR 22 Ara 2026 (güvenlik): N₂O tankının TAMAMEN SIVIYLA dolduğu sıcaklık.
# Kapalı tankta kütle ve hacim sabittir; ısınan sıvı genleşir, ullage buharı
# yoğuşur. ρ̄ = m/V kritik yoğunluğun üstündeyse öyle bir T vardır ki
# ρ_l(T) = ρ̄: orada buhar kalmaz ve basınç artık doyma eğrisini değil
# sıkıştırılmış sıvıyı izler (sayı hâl denkleminden okunur;
# kritik sıcaklığın üstünde de geçerlidir). Blok dosyanın sonundadır
# (serileştirici adres defteri notu yukarıda).
#: N₂O kritik yoğunluğu [kg/m³]: Lemmon & Span 2006 (CoolProp NitrousOxide).
N2O_RHO_CRIT = 452.011456


def liquid_full_temperature(liquid_fill_fraction, fill_temperature_k,
                            saturation=None):
    """Kapalı tankta buharın kaybolduğu sıcaklık [K]; olmuyorsa None.

    Ortalama yoğunluk kritik yoğunluğun altındaysa ısınma sıvıyı bitirir,
    tank hiçbir zaman tamamen sıvıyla dolmaz (None)."""
    f, T0 = float(liquid_fill_fraction), float(fill_temperature_k)
    if not 0.0 < f <= 1.0:
        raise ValueError('liquid_fill_fraction must be in (0, 1]')
    s = saturation or N2OSaturation()
    rho = f * s.rho_l(T0) + (1.0 - f) * s.rho_v(T0)
    if rho <= N2O_RHO_CRIT:
        return None
    lo, hi = T0, N2O_T_CRIT - 1e-3
    if s.rho_l(hi) >= rho:
        return hi
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if s.rho_l(mid) > rho:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def tank_liquid_full_block(liquid_fill_fraction, fill_temperature_k,
                           max_tank_temperature_k=None, saturation=None):
    """Tam dolma güvenlik bloğu (sözleşme alanları; manşet sayı üretmez)."""
    s = saturation or N2OSaturation()
    f, T0 = float(liquid_fill_fraction), float(fill_temperature_k)
    out = {
        'source': 'hrma/analysis/tank_blowdown.py', 'warnings': [],
        'liquid_fill_fraction': f, 'fill_temperature_k': T0,
        'mean_density_kg_m3': None, 'liquid_full_temperature_k': None,
        'liquid_full_pressure_bar': None,
        'max_tank_temperature_k': None,
        'max_tank_temperature_status': 'not_given',
        'temperature_margin_k': None, 'max_safe_fill_fraction': None,
        'pressure_at_max_temperature_bar': None}
    try:
        T_full = liquid_full_temperature(f, T0, s)
        rl, rv = float(s.rho_l(T0)), float(s.rho_v(T0))
    except ValueError as exc:
        return {**out, 'status': 'rejected', 'basis': str(exc)}
    out.update(
        status='ok', mean_density_kg_m3=f * rl + (1.0 - f) * rv,
        basis=('closed tank, constant mass and volume: the vapour space '
               'disappears at the temperature where the saturated liquid '
               'density equals the mean density (Lemmon & Span 2006 EOS); '
               'the tank wall is taken as rigid'))
    if T_full is not None:
        out['liquid_full_temperature_k'] = float(T_full)
        out['liquid_full_pressure_bar'] = float(s.psat(T_full)) / 1e5
    Tm = max_tank_temperature_k
    if Tm is None:
        if T_full is not None:
            out['warnings'].append({
                'code': 'n2o_tank.liquid_full_unchecked',
                'severity': 'warning',
                'params': {'fill_pct': round(f * 100),
                           'fill_temperature_k': round(T0, 1),
                           'liquid_full_temperature_k': round(
                               float(T_full), 1)},
                'fallback': (
                    f'A tank filled to {f * 100:.0f} % at {T0:.1f} K becomes '
                    f'completely full of liquid at {T_full:.1f} K; above that '
                    'the pressure rises steeply. Enter the highest expected '
                    'tank temperature to check the margin.')})
        return out
    Tm = float(Tm)
    if not np.isfinite(Tm) or Tm < T0:
        return {**out, 'status': 'rejected', 'warnings': [],
                'basis': ('the highest tank temperature must be finite and '
                          'not below the fill temperature')}
    out['max_tank_temperature_k'] = Tm
    out['max_tank_temperature_status'] = 'given'
    if Tm < N2O_T_CRIT:
        out['max_safe_fill_fraction'] = float(
            (float(s.rho_l(Tm)) - rv) / (rl - rv))
    if COOLPROP_AVAILABLE:
        out['pressure_at_max_temperature_bar'] = float(PropsSI(
            'P', 'D', out['mean_density_kg_m3'], 'T', Tm,
            'NitrousOxide')) / 1e5
    if T_full is not None:
        out['temperature_margin_k'] = float(T_full - Tm)
        if Tm >= T_full:
            out['warnings'].append({
                'code': 'n2o_tank.liquid_full', 'severity': 'critical',
                'params': {'liquid_full_temperature_k': round(
                    float(T_full), 1), 'max_tank_temperature_k': round(Tm, 1)},
                'fallback': (
                    f'At {Tm:.1f} K the N2O tank is completely full of '
                    f'liquid (this happens at {T_full:.1f} K). The pressure '
                    'no longer follows the saturation curve and can burst '
                    'the tank. Reduce the fill or keep the tank cooler.')})
    return out

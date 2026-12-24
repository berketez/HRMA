"""ÖH D28 · sivi a1 — OH-D26-09 (kalan yarı) + OH-D27-02 bekçileri.

Kalem
-----
Pompa kartı KADEME SAYISINI hiç yayımlamıyordu ve çarkı TOPLAM yükle tek
kademe çözüyordu. Aynı yanıttaki ``turbopump_sizing`` bloğu ise aynı pompa
için 2/3/4/6 kademe yayımlıyordu: tek pompa, iki blok, iki karar. Bu,
türbin tarafında P3B4-02 / Z5S-PK1'in kapattığı kusurun pompa ikizidir
(``tests/test_sivi_baglama_beyan.py::test_turbin_kademe_sayisi_iki_blokta_ayni``
"Kademe sayısı bir TASARIM KARARIDIR; iki blok iki karar veremez").

ÖLÇÜLDÜ (``docs/scofield/raw/OH/D28/sivi/a1/{once,sonra}.json``; beş motor,
on pompa kartı):

  * kademe alanı yayımlayan kart              0 -> 10
  * radyal bandın ALTINDA olup kademesi
    yayımlanmayan pompa                       5 -> 0
  * iki blok kademe çelişkisi                 4 -> 0
  * iki çap kestiriminin ORANI (kart Euler
    çapı / modül baş-katsayısı çapı) bandı
                       [0,477 - 1,124] -> [1,062 - 1,147]  (yayılım 0,647 -> 0,084)
  * aynı oran x sqrt(n) bandı
                       [1,062 - 1,169] -> [1,062 - 2,809]

İkinci satır kusurun sayısal parmak iziydi: kart ``impeller_diameter_ratio``
alanını "tasarım olgunluğu göstergesi" diye yayımlıyordu, ama oran modelin
değil KADEME SAYISININ ölçüsüydü (1,12/sqrt(n): n=1'de 1,06-1,12; n=2'de
0,810; n=3'te 0,671; n=4'te 0,582; n=6'da 0,477). Onarımdan sonra oran
kademe sayısından bağımsızdır — çünkü iki model artık AYNI çarkı tahmin
ediyor.

Bekçiler SAYI ÇAPASI DEĞİL İLİŞKİ bekçisidir: kart hangi devri/debiyi/yükü
yayımlarsa yayımlasın, kademe kararı o üçlüden ve modülün TEK kuralından
çıkmak zorundadır ve çark o kararın KADEME yükünü kaldırmak zorundadır.
"""
import math

import pytest

pytestmark = pytest.mark.usefixtures()


def _motor(**kw):
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine

    eng = LiquidRocketEngine(**kw)
    return eng.calculate_performance()


@pytest.fixture(scope='module')
def sonuc_25kn():
    """25 kN LOX/RP-1, 150 bar: oksitleyicide iki, yakıtta tek kademe.

    BASINÇ 60 → 150 bar (24 Ara 2026, 7667701b7). Oksitleyici pompası artık
    uçmuş pompaların NPSH'siyle (33 ft) döner; 60 barda iki pompa da tek
    kademeye indi ve bekçiler çok kademeli dalı görmez oldu. Emme özgül devri
    sabitken Ns = Nss·(NPSH/H)^0,75 olduğundan kademe sayısı yalnız basma
    yüksekliğine bağlıdır: n = ⌈(H/NPSH)·(500/Nss)^(4/3)⌉. Nss = 0,9·21 864 US
    ile kademe başına H = 134·NPSH: oksitleyicide 1 347 m LOX (151 bar),
    yakıtta 22 m NPSH ile 2 920 m RP-1 (233 bar). 150 barda oksitleyici
    ikinci kademeye girer, yakıt sınırın altındadır. Oda ablatiftir: ceket
    düşümü yakıt pompasının yüküne eklenmez, vaka soğutma kanalının nasıl
    seçildiğine bağlı kalmaz.
    """
    return _motor(thrust=25000, chamber_pressure=150, mixture_ratio=2.3,
                  fuel_type='rp1', oxidizer_type='lox',
                  cooling_type='ablative')


@pytest.fixture(scope='module')
def besleme_25kn(sonuc_25kn):
    return sonuc_25kn['detailed_feed_system']


#: Emme hattı: LOX için ürünün kendi mertebesinde hız ve sürtünme.
_EMME_HATTI = {'line_velocity_m_s': 5.8, 'line_diameter_mm': 140.0,
               'friction_factor': 0.015}
_G0 = 9.80665


@pytest.fixture(scope='module')
def tavan_pompalari():
    """Tek bir LOX pompası, çıkış basıncı tavanın altında ve üstünde.

    VAKA DEĞİŞTİ (24 Ara 2026, 7667701b7): 500 kN tam akışlı motorun Ns'i 103
    US'di ve kademe tavanını zorluyordu; yeni devirde zorlamıyor (ürün doğru:
    pompa hızlanınca kademe azalır). Tavanın kuralı motordan bağımsızdır,
    bu yüzden pompa kartını kuran işlev doğrudan çağrılır. Eşik elle:
    kademe başına H = NPSH·(Nss/500)^(4/3); NPSH = 11,0 m ve
    Nss = 0,9·21 864 US ile 1 473 m, altı kademe 8 839 m = 993 bar LOX.
    """
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine

    m = LiquidRocketEngine(thrust=10000, chamber_pressure=100,
                           mixture_ratio=2.5, fuel_type='rp1',
                           oxidizer_type='lox', overrides={})
    return {bar: m._design_pump(100.0, 1141.0, bar, 4.27, propellant='lox',
                                line=_EMME_HATTI) for bar in (900.0, 1100.0)}


PUMPALAR = ('oxidizer_pump', 'fuel_pump')


class TestOHD2702KademeKarariYayimlanir:
    """Mutasyon hedefleri: (1) kademe alanları yine yok, (2) karar kuraldan
    kopuk, (3) çark yine TOPLAM yükle çözülüyor."""

    @pytest.mark.parametrize('ad', PUMPALAR)
    def test_kademe_alanlari_YAPISAL_olarak_var(self, besleme_25kn, ad):
        p = besleme_25kn['turbopump_analysis'][ad]
        n = p['stage_count']
        assert isinstance(n, int) and not isinstance(n, bool) and n >= 1, (
            f'{ad}: kademe sayısı yapısal bir alan değil: {n!r}')
        assert isinstance(p['stage_head_m'], float) and p['stage_head_m'] > 0
        assert isinstance(p['specific_speed_per_stage_us'], float)
        assert p['stage_count_status'] in (
            'in_centrifugal_band', 'below_band_at_stage_cap',
            'above_centrifugal_band')
        assert str(p['stage_count_basis']).strip()
        assert str(p['stage_count_status_basis']).strip()

    @pytest.mark.parametrize('ad', PUMPALAR)
    def test_karar_MODULUN_KURALINDAN_turetilir(self, besleme_25kn, ad):
        """Kart ikinci bir kademe kuralı yazmaz; kuralı modülden okur."""
        from hrma.analysis.turbopump_sizing import (
            NS_CENTRIFUGAL_MIN_US, PUMP_STAGES_MAX, pump_stage_count)

        p = besleme_25kn['turbopump_analysis'][ad]
        ns = float(p['specific_speed_us'])
        n = int(p['stage_count'])
        assert n == pump_stage_count(ns), (
            f'{ad}: Ns = {ns:.1f} US için kural {pump_stage_count(ns)} kademe '
            f'diyor, kart {n} yayımlıyor')
        assert n <= PUMP_STAGES_MAX
        # Kademe başına özgül devir kartın KENDİ Ns'inden çıkar.
        assert float(p['specific_speed_per_stage_us']) == pytest.approx(
            ns * n ** 0.75, rel=1e-12)
        # Kademe yükü kartın KENDİ toplam yükünden çıkar.
        assert float(p['stage_head_m']) == pytest.approx(
            float(p['design_head']) / n, rel=1e-12)
        # Sınıf, kademe başına Ns'ten türetilir (sayı çapası değil).
        beklenen = ('below_band_at_stage_cap'
                    if float(p['specific_speed_per_stage_us'])
                    < NS_CENTRIFUGAL_MIN_US else 'in_centrifugal_band')
        if p['stage_count_status'] != 'above_centrifugal_band':
            assert p['stage_count_status'] == beklenen

    @pytest.mark.parametrize('ad', PUMPALAR)
    def test_iki_blok_TEK_karar(self, besleme_25kn, ad):
        """Aynı pompa için boyutlandırma bloğu ve kart aynı sayıyı der."""
        kart = besleme_25kn['turbopump_analysis'][ad]
        blok = besleme_25kn['turbopump_sizing'].get(ad) or {}
        modul = (blok.get('pump') or {}) if blok.get('status') == 'modelled' \
            else {}
        if not modul:
            pytest.skip('turbopump_sizing bu pompayı boyutlandırmadı')
        assert int(kart['stage_count']) == int(modul['stage_count']), (
            f"{ad}: kart {kart['stage_count']} kademe, boyutlandırma "
            f"{modul['stage_count']} kademe — tek pompa, iki karar")

    @pytest.mark.parametrize('ad', PUMPALAR)
    def test_cark_KADEME_yukunu_kaldirir_toplam_yuku_DEGIL(
            self, besleme_25kn, ad):
        """Yayımlanan çark, kartın KENDİ Euler bağıntısında kademe yükünü verir.

        Bu bekçi kusurun tam kalbindedir: çark toplam yükle çözülürse
        yayımlanan uç hızı ``stage_head_m``i DEĞİL ``design_head``i üretir.
        """
        from hrma.engines.liquid_rocket_engine import (
            PUMP_BLADE_COUNT, PUMP_BLADE_EXIT_ANGLE_DEG,
            PUMP_EXIT_WIDTH_RATIO, PUMP_HYDRAULIC_EFFICIENCY)

        p = besleme_25kn['turbopump_analysis'][ad]
        if p.get('impeller_geometry_status') != 'modelled':
            pytest.skip('çark geometrisi bu koşumda yayımlanmıyor')
        g0 = 9.80665
        u2 = float(p['impeller_tip_speed'])
        d2 = float(p['impeller_diameter'])
        q = float(p['volumetric_flow_m3_s'])
        beta2 = math.radians(PUMP_BLADE_EXIT_ANGLE_DEG)
        slip = 1.0 - math.pi * math.sin(beta2) / PUMP_BLADE_COUNT
        a2 = math.pi * d2 ** 2 * PUMP_EXIT_WIDTH_RATIO
        h_kademe = PUMP_HYDRAULIC_EFFICIENCY * (
            slip * u2 ** 2 - u2 * q / (a2 * math.tan(beta2))) / g0
        assert h_kademe == pytest.approx(float(p['stage_head_m']), rel=1e-6), (
            f'{ad}: yayımlanan çark {h_kademe:.2f} m kaldırıyor, kartın '
            f"kademe yükü {p['stage_head_m']:.2f} m — çark kademe kararıyla "
            'çözülmemiş')
        n = int(p['stage_count'])
        if n > 1:
            assert h_kademe != pytest.approx(float(p['design_head']),
                                             rel=1e-3), (
                f'{ad}: {n} kademeli pompada çark hâlâ TOPLAM yükü '
                f"({p['design_head']:.2f} m) tek başına kaldırıyor")

    @pytest.mark.parametrize('ad', PUMPALAR)
    def test_HQ_egrisi_POMPANIN_egrisidir_tek_kademenin_DEGIL(
            self, besleme_25kn, ad):
        """Yayımlanan H-Q eğrisi tasarım debisinde pompanın yükünü vermeli.

        Euler yükü debide DOĞRUSAL olduğu için eğrinin iki ucu onu tam
        belirler; tasarım debisindeki değer ``design_head`` olmak
        zorundadır. Eğri kademe çarpanını kaybederse (tek kademenin
        eğrisi yayımlanırsa) bu değer ``design_head/stage_count``a düşer
        ve kart kendi içinde çelişir.
        """
        p = besleme_25kn['turbopump_analysis'][ad]
        q_list = list(p['flow_range'])
        h_list = list(p['head_curve'])
        assert len(q_list) == len(h_list) >= 2
        q0, q1 = float(q_list[0]), float(q_list[-1])
        h0, h1 = float(h_list[0]), float(h_list[-1])
        mdot = float(p['design_flow_rate'])
        h_tasarim = h0 + (h1 - h0) * (mdot - q0) / (q1 - q0)
        assert h_tasarim == pytest.approx(float(p['design_head']),
                                          rel=1e-5), (
            f'{ad}: H-Q eğrisi tasarım debisinde {h_tasarim:.2f} m veriyor, '
            f"kartın basma yüksekliği {p['design_head']:.2f} m "
            f"({p['stage_count']} kademe) — eğri pompanın değil tek "
            'kademenin eğrisi')

    def test_cap_orani_kademe_sayisindan_BAGIMSIZ(self, besleme_25kn):
        """İki bağımsız çap kestiriminin oranı model farkını ölçmeli, sqrt(n)'i değil.

        ÖLÇÜLDÜ (once.json): 25 kN koşumunda oks (2 kademe) 0,810 ⟷ yakıt
        (1 kademe) 1,062 — %24 ayrık. Onarımdan sonra 1,105 ⟷ 1,062 (%4).
        """
        oranlar = {}
        for ad in PUMPALAR:
            blok = besleme_25kn['turbopump_sizing'].get(ad) or {}
            oran = blok.get('impeller_diameter_ratio')
            n = ((blok.get('pump') or {}).get('stage_count')
                 if blok.get('status') == 'modelled' else None)
            if isinstance(oran, float) and isinstance(n, int):
                oranlar[ad] = (oran, n)
        assert len(oranlar) == 2, f'iki pompa da ölçülemedi: {oranlar}'
        assert len({n for _o, n in oranlar.values()}) == 2, (
            'bu koşum tek ve çok kademeli pompayı bir arada içermiyor; '
            f'bekçi anlamını yitirir: {oranlar}')
        (o1, n1), (o2, n2) = oranlar.values()
        ayrisma = abs(o1 - o2) / max(abs(o1), abs(o2))
        assert ayrisma < 0.15, (
            f'iki çap kestiriminin oranı kademe sayısıyla değişiyor: '
            f'{n1} kademede {o1:.3f}, {n2} kademede {o2:.3f} '
            f'(%{ayrisma * 100:.1f} ayrık). Oran model farkını değil '
            'sqrt(kademe) çarpanını ölçüyor demektir.')


class TestOHD2702KademeTavaniBeyani:
    """Kademe TAVANINDA bile radyal bandın altında kalan tasarım ADIYLA
    'geçerlilik dışı' der; sessizce tek kademe gibi yayımlanmaz."""

    def test_tavanda_bile_bant_alti_kalan_tasarim_adiyla_beyan_edilir(
            self, tavan_pompalari):
        from hrma.analysis.turbopump_sizing import (
            NS_CENTRIFUGAL_MIN_US, PUMP_STAGES_MAX)

        assert (NS_CENTRIFUGAL_MIN_US, PUMP_STAGES_MAX) == (500.0, 6)
        for bar, p in tavan_pompalari.items():
            # Gereken kademe, kartın NPSH'si ve basma yüksekliğinden elle.
            nss = 0.9 * float(p['suction_specific_speed_us'])
            h = (bar - 4.27) * 1e5 / (1141.0 * _G0)
            gereken = math.ceil(h / p['npsh_available']
                                * (500.0 / nss) ** (4.0 / 3.0))
            assert int(p['stage_count']) == min(gereken, 6), (bar, gereken)
            asti = gereken > 6
            assert asti == (bar == 1100.0), (bar, gereken)
            assert (float(p['specific_speed_per_stage_us']) < 500.0) == asti
            assert p['stage_count_status'] == (
                'below_band_at_stage_cap' if asti
                else 'in_centrifugal_band'), (
                f"{bar:g} bar: hüküm {p['stage_count_status']!r}")
            kunye = str(p['stage_count_status_basis'])
            assert ('OUTSIDE its validity' in kunye) == asti, (
                'geçerlilik dışı hükmü künyede söylenmiyor: ' + kunye)

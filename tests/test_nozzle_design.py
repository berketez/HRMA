"""Lüle tasarımı — v2.6.2 fizik denetimi düzeltmelerinin kalıcı testleri.

Kapsanan bulgular (docs/v262_specs/PHYSICS_AUDIT.md):
  F049  `_calculate_nozzle_geometry` — cidar kalınlığı boğaz çapının %10'u
        değil, ince cidarlı basınç kabı bağıntısından (t = SF·p·r/σ) gelmeli;
        yoğunluk 7850 sabiti değil malzeme kaydından okunmalı.
  F050  `_calculate_nozzle_performance` — çıkış statik basıncı bağımsız bir
        girdi değil, ε ve γ'dan izentropik alan-Mach bağıntısıyla türetilmeli.
  F051  `_design_bell_nozzle` — Rao %80 bell açıları (θn, θe) genişleme
        oranının fonksiyonudur; sabit (30°, 8°) yalnız ε ≈ 50-100 için doğru.

Referanslar:
  Sutton & Biblarz, "Rocket Propulsion Elements" 9. baskı
      Eş. 3-7 (izentropik basınç), Eş. 3-14 (alan-Mach), Eş. 3-30 (CF),
      Eş. 3-32 (c*), Eş. 3-34 (diverjans verimi), Fig. 3-14 (Rao %80 bell),
      Böl. 3 ve 20 (aşırı genişleme / akış ayrılması), Böl. 8 (cidar).
  Rao, G.V.R., Jet Propulsion 28(6), 1958.
  Huzel & Huang, NASA SP-125, Böl. 4, Eş. 4-7, Fig. 4-15.
  Summerfield, Foster & Swan, Jet Propulsion 24, 1954 (ayrılma ölçütü).

NOT (test_nozzle_validation.py ile ilişki): o dosyadaki
`test_bell_lambda_range` (λ ≈ 0.9951) ve `test_default_reproduces_legacy_098`
(η ≈ 0.98) iddiaları F051 ÖNCESİ sabit θe = 8° davranışını kodluyordu. ε = 10
için doğru Rao açısı θe ≈ 14°, dolayısıyla λ = 0.9851 ve η = 0.9704'tür.
Aşağıdaki testler yeni (doğru) değerleri sabitler.
"""

import math

import numpy as np
import pytest

from hrma.engines.nozzle_design import NozzleDesigner


PC = 40.0          # bar
GAMMA = 1.2
AT = 0.001         # m²


@pytest.fixture(scope="module")
def designer():
    return NozzleDesigner()


# ---------------------------------------------------------------------------
# F050 — çıkış basıncı geometriden türer
# ---------------------------------------------------------------------------
class TestExitPressureFromGeometry:

    def test_exit_pressure_matches_isentropic_relation(self, designer):
        """p_e, alan-Mach + izentropik basınç bağıntısıyla birebir tutarlı.

        ÖH D15 / P1B4-03 — BEKÇİ ÇEVRİLDİ. Bu test ``eps = 16``te koşuyor ve
        o nokta ZATEN AYRILMA BANDINDADIR (aynı dosyanın
        ``TestFlowSeparation`` sınıfı ve bu sınıfın kendi
        ``test_isp_no_longer_constant_across_expansion_ratio`` docstring'i
        bunu yazılı olarak söylüyor). Eski hâliyle test, ``exit_pressure``ın
        ayrılmış lülede bile GEOMETRİK izentropik değeri taşımasını şart
        koşuyordu — yani alanın kendi beyanıyla ("CF'de fiilen kullanılan
        çıkış statik basıncı") çelişmesini KİLİTLİYORDU. Ölçülen çelişki
        (γ=1,20, R=350, T_c=3400 K, Pc=40 bar, p_a=1,01325 bar): ε=25/60/100'de
        yayımlanan p_e ile CF'nin fiilen kullandığı p_sep arasında 2,66× /
        8,11× / 15,41×. İzentropik bağıntının KENDİSİ doğrudur ve sınanmaya
        devam eder — yalnız artık kendi alanında
        (``exit_pressure_geometric``); ``exit_pressure`` ise CF'nin fiilen
        kullandığı istasyonu taşır.
        """
        eps = 16.0
        res = designer.design_nozzle(AT, eps, PC, 1.01325, 'conical',
                                     gamma=GAMMA)
        p = res['performance']
        M_e = designer.mach_from_area_ratio(eps, GAMMA)
        p_ref = PC / ((1.0 + 0.5 * (GAMMA - 1.0) * M_e ** 2)
                      ** (GAMMA / (GAMMA - 1.0)))
        assert p['exit_pressure_geometric'] == pytest.approx(p_ref, rel=1e-9)
        if p['flow_separated']:
            assert p['exit_pressure'] == pytest.approx(
                p['separation_pressure'], rel=1e-12)
            assert p['exit_pressure_basis'] == 'separation_plane'
        else:
            assert p['exit_pressure'] == pytest.approx(p_ref, rel=1e-9)
            assert p['exit_pressure_basis'] == 'isentropic_area_ratio'

    def test_exit_pressure_is_isentropic_when_attached(self, designer):
        """Ayrılmayan lülede (ε=8, deniz seviyesi) alan eskisiyle bit-aynı."""
        eps = 8.0
        res = designer.design_nozzle(AT, eps, PC, 1.01325, 'conical',
                                     gamma=GAMMA)
        p = res['performance']
        M_e = designer.mach_from_area_ratio(eps, GAMMA)
        p_ref = PC / ((1.0 + 0.5 * (GAMMA - 1.0) * M_e ** 2)
                      ** (GAMMA / (GAMMA - 1.0)))
        assert p['flow_separated'] is False
        assert p['exit_pressure'] == pytest.approx(p_ref, rel=1e-9)
        assert p['exit_pressure_basis'] == 'isentropic_area_ratio'

    def test_isp_no_longer_constant_across_expansion_ratio(self, designer):
        """F050'nin ana belirtisi: ε değişirken Isp SABİT kalıyordu (252.53 s).

        Katalogda ölçülen doğru değerler (γ=1.2, R=350, Tc=3400 K, Pc=40 bar,
        konik, deniz seviyesi): ε=8 -> 250.9 s, ε=16 -> 231.2 s. ε=16 zaten
        ayrılma bandındadır (bkz. TestFlowSeparation); bu yüzden burada
        ayrılma modeli devre dışı bırakılmadan tam-akan CF üzerinden
        karşılaştırma yapılır.
        """
        isps = {}
        for eps in (4.0, 8.0, 16.0, 40.0):
            res = designer.design_nozzle(AT, eps, PC, 1.01325, 'conical',
                                         gamma=GAMMA, R_specific=350.0,
                                         T_chamber=3400.0)
            p = res['performance']
            cf_full = p['thrust_coefficient_full_flowing'] * p['nozzle_efficiency']
            isps[eps] = cf_full * p['characteristic_velocity'] / designer.g0
        assert isps[8.0] == pytest.approx(250.9, abs=1.0)
        assert isps[16.0] == pytest.approx(231.2, abs=1.0)
        # Hepsi birbirinden FARKLI olmalı (eski davranışta hepsi 252.53 idi)
        assert len(set(round(v, 2) for v in isps.values())) == len(isps)

    def test_vacuum_isp_increases_with_expansion_ratio(self, designer):
        """Vakumda (p_a = 0) Isp genişleme oranıyla monoton artmalı."""
        prev = 0.0
        for eps in (4.0, 10.0, 25.0, 60.0, 100.0):
            res = designer.design_nozzle(AT, eps, PC, 1.01325, 'conical',
                                         gamma=GAMMA, R_specific=350.0,
                                         T_chamber=3400.0, ambient_pressure=0.0)
            isp = res['performance']['specific_impulse']
            assert isp > prev, f"eps={eps} Isp artmadı ({isp:.2f} <= {prev:.2f})"
            prev = isp

    def test_caller_exit_pressure_is_back_pressure(self, designer):
        """4. konumsal argüman ortam basıncı gibi davranır (hybrid çağrısı)."""
        res = designer.design_nozzle(AT, 6.0, PC, 1.01325, 'conical',
                                     gamma=GAMMA)
        p = res['performance']
        assert p['ambient_pressure'] == pytest.approx(1.01325)
        assert p['exit_pressure_input'] == pytest.approx(1.01325)
        # Çıkış statik basıncı ε'dan gelir, argümandan DEĞİL
        assert p['exit_pressure'] != pytest.approx(1.01325, rel=1e-3)

    def test_ambient_overrides_positional_exit_pressure(self, designer):
        res = designer.design_nozzle(AT, 10.0, PC, 1.01325, 'conical',
                                     gamma=GAMMA, ambient_pressure=0.0)
        assert res['performance']['ambient_pressure'] == pytest.approx(0.0)


class TestFlowSeparation:
    """Aşırı genişlemede Summerfield ayrılma sınırı (F050 tamamlayıcısı)."""

    def test_no_negative_thrust_when_grossly_overexpanded(self, designer):
        """Eski (sınırsız) ideal formül ε=100'de NEGATİF itki veriyordu."""
        res = designer.design_nozzle(AT, 100.0, PC, 1.01325, 'conical',
                                     gamma=GAMMA, R_specific=350.0,
                                     T_chamber=3400.0)
        p = res['performance']
        assert p['thrust_coefficient_full_flowing'] < 0.0  # sınırsız formül
        assert p['flow_separated'] is True
        assert p['thrust_coefficient_actual'] > 0.0        # fiziksel sonuç
        assert p['specific_impulse'] > 0.0

    def test_separation_criterion_is_summerfield(self, designer):
        res = designer.design_nozzle(AT, 40.0, PC, 1.01325, 'conical',
                                     gamma=GAMMA)
        p = res['performance']
        assert p['separation_pressure'] == pytest.approx(0.4 * 1.01325, rel=1e-9)
        # ÖH D15 / P1B4-03: ayrılma ölçütü GEOMETRİK çıkış basıncına bakar
        # (p_e_geom < 0,4·p_a), yayımlanan ``exit_pressure``a değil — o alan
        # artık ayrılma düzlemini taşıyor ve ölçütle karşılaştırıldığında
        # tanım gereği EŞİT çıkar. Ölçüt burada kendi girdisiyle sınanır.
        assert p['exit_pressure_geometric'] < p['separation_pressure']
        assert p['exit_pressure'] == pytest.approx(p['separation_pressure'],
                                                   rel=1e-12)
        assert p['effective_expansion_ratio'] < p['expansion_ratio']
        assert p['thrust_coefficient_basis'] == 'separated_summerfield'
        assert p['warnings'] and p['warnings'][0]['code'] == 'warn.nozzle.flow_separation'

    def test_adapted_nozzle_is_not_separated(self, designer):
        """p_e = p_a (adapte) durumunda ayrılma olmamalı, uyarı üretilmemeli."""
        eps = 10.0
        p_e = NozzleDesigner.exit_pressure_from_expansion(eps, GAMMA, PC)
        res = designer.design_nozzle(AT, eps, PC, p_e, 'conical', gamma=GAMMA)
        p = res['performance']
        assert p['flow_separated'] is False
        assert p['warnings'] == []
        assert p['thrust_coefficient_basis'] == 'full_flowing'
        # Adapte genleşmede basınç-itki terimi sıfır -> CF = momentum terimi
        assert p['thrust_coefficient_ideal'] == pytest.approx(
            p['thrust_coefficient_momentum'], rel=1e-9)

    def test_separated_cf_beats_unbounded_ideal(self, designer):
        """Ayrılma KAYBI azaltır: sınırlı CF, sınırsız CF'ten büyük olmalı."""
        res = designer.design_nozzle(AT, 40.0, PC, 1.01325, 'conical',
                                     gamma=GAMMA)
        p = res['performance']
        assert p['thrust_coefficient_ideal'] > p['thrust_coefficient_full_flowing']


# ---------------------------------------------------------------------------
# F051 — Rao %80 bell açıları genişleme oranının fonksiyonu
# ---------------------------------------------------------------------------
class TestRaoBellAngles:

    @pytest.mark.parametrize("eps,theta_n,theta_e", [
        (10.0, 23.5, 14.0),
        (25.0, 27.0, 11.0),
        (50.0, 30.0, 9.0),
        (100.0, 32.0, 7.5),
    ])
    def test_table_anchor_points(self, designer, eps, theta_n, theta_e):
        """Çapa noktalarında tablo değerleri birebir dönmeli (Sutton Fig. 3-14)."""
        res = designer.design_nozzle(AT, eps, PC, 1.01325, 'bell', gamma=GAMMA)
        div = res['contour']['divergent']
        assert div['throat_angle'] == pytest.approx(theta_n, abs=1e-9)
        assert div['exit_angle'] == pytest.approx(theta_e, abs=1e-9)

    def test_angles_are_monotonic_in_expansion_ratio(self, designer):
        """θn ε ile ARTAR, θe ε ile AZALIR (Rao grafiğinin temel eğilimi)."""
        prev_n, prev_e = -1.0, 1e9
        for eps in (10.0, 15.0, 25.0, 40.0, 60.0, 100.0):
            div = designer.design_nozzle(AT, eps, PC, 1.01325, 'bell',
                                         gamma=GAMMA)['contour']['divergent']
            assert div['throat_angle'] >= prev_n
            assert div['exit_angle'] <= prev_e
            prev_n, prev_e = div['throat_angle'], div['exit_angle']

    def test_out_of_band_is_reported_not_silent(self, designer):
        """Tablo bandı dışında sessiz ekstrapolasyon YOK; dayanak bildirilir."""
        low = designer.design_nozzle(AT, 4.0, PC, 1.01325, 'bell',
                                     gamma=GAMMA)['contour']['divergent']
        high = designer.design_nozzle(AT, 250.0, PC, 1.01325, 'bell',
                                      gamma=GAMMA)['contour']['divergent']
        mid = designer.design_nozzle(AT, 25.0, PC, 1.01325, 'bell',
                                     gamma=GAMMA)['contour']['divergent']
        assert low['angle_basis'] == 'rao80_clamped_low'
        assert high['angle_basis'] == 'rao80_clamped_high'
        assert mid['angle_basis'] == 'rao80_interpolated'

    def test_divergence_efficiency_follows_exit_angle(self, designer):
        """λ = ½(1 + cos θe); ε=10 -> 0.9851 (eski sabit θe=8° -> 0.9951)."""
        res = designer.design_nozzle(AT, 10.0, PC, 1.01325, 'bell', gamma=GAMMA)
        p = res['performance']
        theta_e = res['contour']['divergent']['exit_angle']
        assert p['divergence_efficiency'] == pytest.approx(
            0.5 * (1.0 + np.cos(np.radians(theta_e))), rel=1e-12)
        assert p['divergence_efficiency'] == pytest.approx(0.9851, abs=1e-4)

    def test_nozzle_efficiency_tracks_expansion_ratio(self, designer):
        """Toplam ayrık-kayıp çarpımı artık ε'ya duyarlı (eski: sabit 0.980)."""
        eta10 = designer.design_nozzle(AT, 10.0, PC, 1.01325, 'bell',
                                       gamma=GAMMA)['performance']['nozzle_efficiency']
        eta100 = designer.design_nozzle(AT, 100.0, PC, 1.01325, 'bell',
                                        gamma=GAMMA)['performance']['nozzle_efficiency']
        assert eta10 == pytest.approx(0.9704, abs=1e-3)
        assert eta100 > eta10

    def test_divergent_length_includes_throat_arc_term(self, designer):
        """Ld = 0.8·[ (re−rt) + R1(sec15°−1) ] / tan15°,  R1 = 1.5·rt."""
        eps = 10.0
        res = designer.design_nozzle(AT, eps, PC, 1.01325, 'bell', gamma=GAMMA)
        rt = res['basic_dimensions']['throat_diameter'] / 2.0     # mm
        re = res['basic_dimensions']['exit_diameter'] / 2.0       # mm
        t15 = np.tan(np.radians(15.0))
        sec15 = 1.0 / np.cos(np.radians(15.0))
        expected = 0.8 * ((re - rt) + 1.5 * rt * (sec15 - 1.0)) / t15
        assert res['contour']['divergent']['length'] == pytest.approx(
            expected, rel=1e-9)
        # Eksik terimli eski formülden UZUN olmalı
        old = 0.8 * (re - rt) / t15
        assert res['contour']['divergent']['length'] > old

    def test_bell_still_beats_conical(self, designer):
        """Fiziksel sıralama korunmalı: bell diverjans kaybı konikten az."""
        bell = designer.design_nozzle(AT, 10.0, PC, 1.01325, 'bell', gamma=GAMMA)
        con = designer.design_nozzle(AT, 10.0, PC, 1.01325, 'conical', gamma=GAMMA)
        assert (bell['performance']['divergence_efficiency'] >
                con['performance']['divergence_efficiency'])


# ---------------------------------------------------------------------------
# F049 — cidar kalınlığı basınçtan, kütle malzemeden
# ---------------------------------------------------------------------------
class TestWallThicknessAndMass:

    def test_thickness_matches_thin_wall_hoop(self, designer):
        """t = SCF·SF·p_d·r_t/σ_akma, p_d = 1,5·Pc (yapısal boğaz kuralı).

        V301 CAD-2 / KABUL K4 (27 Eki): eski beklenti t = SF·Pc·r_t/σ idi
        (1,0·Pc, SCF'siz ince cidar hoop). Yapısal analiz AYNI lüleyi
        tasarım basıncında (1,5·Pc) ve boğaz SCF'siyle değerlendirdiği için
        çizilen et ile SF'nin ait olduğu et ayrışıyor, imalat kapısı örnek
        hibritin bütün dışa aktarımlarını reddediyordu. Kural artık TEK:
        ``structural_analysis.nozzle_throat_wall_sizing`` (ana model onayı).
        """
        from hrma.analysis.structural_analysis import (
            STRUCTURAL_DESIGN_PRESSURE_FACTOR, NOZZLE_THROAT_SCF_OTHER)
        At = 0.05
        res = designer.design_nozzle(At, 25.0, PC, 1.01325, 'bell', gamma=GAMMA)
        g = res['geometry']
        rt = np.sqrt(At / np.pi)                      # m
        expected = (NOZZLE_THROAT_SCF_OTHER * g['wall_safety_factor']
                    * PC * 1e5 * STRUCTURAL_DESIGN_PRESSURE_FACTOR * rt
                    / g['wall_yield_strength']) * 1000.0
        assert g['wall_thickness'] == pytest.approx(expected, rel=1e-9)
        assert g['wall_thickness_basis'] == 'structural_throat_rule'
        assert g['wall_stress_concentration_factor'] == NOZZLE_THROAT_SCF_OTHER
        assert g['wall_design_pressure_bar'] == pytest.approx(
            PC * STRUCTURAL_DESIGN_PRESSURE_FACTOR, rel=1e-12)

    def test_old_ten_percent_rule_is_gone(self, designer):
        """Eski kural: t = maks(3 mm, 0.1·d_t) -> At=0.05 m² için 25.2 mm.

        V301 CAD-2 / K4: et yapısal boğaz kuralından gelir (bell SCF 1,5 x
        tasarım basıncı 1,5·Pc -> eski hoop'un 8,07 mm'sinin 2,25 katı,
        18,16 mm); %10 kuralının 25,2 mm'si DEĞİLDİR.
        """
        res = designer.design_nozzle(0.05, 25.0, PC, 1.01325, 'bell',
                                     gamma=GAMMA)
        g = res['geometry']
        dt_mm = res['basic_dimensions']['throat_diameter']
        assert g['wall_thickness'] != pytest.approx(0.1 * dt_mm, rel=0.05)
        assert g['wall_thickness'] == pytest.approx(8.07 * 2.25, abs=0.12)

    def test_thickness_scales_with_pressure_not_only_size(self, designer):
        """Kalınlık oda basıncıyla DOĞRUSAL büyümeli (eski kural görmüyordu)."""
        low = designer.design_nozzle(0.01, 25.0, 20.0, 1.01325, 'bell',
                                     gamma=GAMMA)['geometry']['wall_thickness']
        high = designer.design_nozzle(0.01, 25.0, 80.0, 1.01325, 'bell',
                                      gamma=GAMMA)['geometry']['wall_thickness']
        assert high == pytest.approx(4.0 * low, rel=1e-9)

    def test_material_density_is_not_hardcoded(self, designer):
        """Yoğunluk artık 7850 sabiti değil, malzeme kaydından okunuyor."""
        steel = designer.design_nozzle(0.01, 25.0, PC, 1.01325, 'bell',
                                       gamma=GAMMA)['geometry']
        graph = designer.design_nozzle(0.01, 25.0, PC, 1.01325, 'bell',
                                       gamma=GAMMA,
                                       wall_material='graphite')['geometry']
        assert steel['wall_material_density'] == pytest.approx(7850.0)
        assert graph['wall_material_density'] == pytest.approx(1800.0)
        assert graph['estimated_mass'] != pytest.approx(steel['estimated_mass'],
                                                        rel=1e-3)

    def test_manufacturing_minimum_applies_to_tiny_motors(self, designer):
        """Çok küçük/alçak basınçlı motorda üretilebilirlik tabanı devreye girer."""
        g = designer.design_nozzle(1e-5, 10.0, 5.0, 1.01325, 'bell',
                                   gamma=GAMMA)['geometry']
        # 3.1.0 (T27): taban hazne cidarınınkidir (2 mm, tek sabit).
        from hrma.engines.hybrid_rocket_engine import (
            WALL_THICKNESS_SIZED_MIN_M)
        assert g['wall_thickness'] == pytest.approx(
            WALL_THICKNESS_SIZED_MIN_M * 1000.0, rel=1e-9)
        assert g['wall_thickness_basis'] == 'manufacturing_minimum'

    def test_mass_covers_both_sections_as_a_full_annulus(self, designer):
        """Kütle, KONVERJAN + DİVERJAN bölümlerin halka hacminden gelmeli.

        v2.6.26 — bu test eskiden `surface_area · t · rho` bekliyordu ve iki
        kusuru birden sözleşmeye çeviriyordu:
          1. `surface_area` YALNIZ diverjan koniyi kapsıyor; konverjan bölüm
             hiç sayılmıyordu.
          2. İnce kabuk yaklaşımı, cidarın iç kontura DIŞARI eklenmesinden
             gelen pi·t^2 terimini atlıyordu (cidar kalınlaştıkça büyür).
        Sonuç: aynı yanıtta bu modül 0,303 kg, çizilen CAD katısı 0,756 kg
        diyordu — tek parçaya 2,5 kat farklı iki kütle.
        """
        res = designer.design_nozzle(0.01, 25.0, PC, 1.01325, 'bell',
                                     gamma=GAMMA)
        g, contour = res['geometry'], res['contour']
        t = g['wall_thickness'] / 1000.0
        rho = g['wall_material_density']
        # Yarıçaplar geometri bloğundan okunur (mm -> m)
        r_throat = g['throat_radius'] / 1000.0
        r_exit = g['exit_radius'] / 1000.0
        conv = contour.get('convergent') or {}
        r_chamber = float(conv.get('chamber_radius', 0.0)) / 1000.0
        L_conv = float(conv.get('length', 0.0)) / 1000.0
        L_div = contour['divergent']['length'] / 1000.0

        def annulus(r0, r1, L):
            r_mid = (r0 + r1) / 2.0
            return math.pi * (2.0 * t * r_mid + t * t) * L

        expected = (annulus(r_chamber, r_throat, L_conv)
                    + annulus(r_throat, r_exit, L_div)) * rho
        assert g['estimated_mass'] == pytest.approx(expected, rel=1e-9)
        # Dayanak çıktıda beyan edilmeli (hangi geometriden geldiği yazılı)
        assert 'estimated_mass_basis' in g

    def test_unknown_material_falls_back_to_default(self, designer):
        g = designer.design_nozzle(0.01, 25.0, PC, 1.01325, 'bell', gamma=GAMMA,
                                   wall_material='unobtainium')['geometry']
        assert g['wall_material'] == 'steel'


# ---------------------------------------------------------------------------
# API korunumu — hybrid/solid/liquid bu anahtarları okuyor
# ---------------------------------------------------------------------------
class TestApiPreservation:

    def test_legacy_positional_call_still_works(self, designer):
        res = designer.design_nozzle(0.001, 10.0, 40.0, 0.5, 'bell')
        assert {'basic_dimensions', 'geometry', 'contour', 'performance',
                'nozzle_type'}.issubset(res.keys())
        assert {'wall_thickness', 'estimated_mass', 'surface_area',
                'volume'}.issubset(res['geometry'].keys())

    def test_new_performance_keys_are_additive(self, designer):
        res = designer.design_nozzle(0.001, 10.0, 40.0, 0.5, 'bell')
        p = res['performance']
        assert {'characteristic_velocity', 'thrust_coefficient_momentum',
                'thrust_coefficient_ideal', 'thrust_coefficient_actual',
                'specific_impulse', 'exit_velocity', 'nozzle_efficiency',
                'pressure_ratio', 'expansion_ratio'}.issubset(p.keys())
        assert {'exit_pressure', 'exit_mach', 'flow_separated',
                'effective_expansion_ratio'}.issubset(p.keys())

    def test_urun_yolu_ayni_mach_cozucusunu_paylasiyor(self, designer):
        """ÖH D21 / B4-15 — ÇEVRİLEN BEKÇİ.

        Eski gövde ``calculate_nozzle_flow_properties``ı çağırıyordu; o
        yöntem ürün yolunda HİÇ çağrılmıyordu (0 çağıran) ve içinde iki
        cebirsel özdeşliği ölçüm gibi yayımlıyordu — bekçi ölü kodu ve
        totolojiyi yerinde tutuyordu. Aynı iddia (tek Mach çözücüsü) artık
        ÜRÜNÜN GERÇEKTEN KOŞTUĞU yolda ölçülür.
        """
        res = designer.design_nozzle(0.001, 10.0, 40.0, 0.5, 'bell', gamma=GAMMA)
        p = res['performance']
        assert p['exit_mach'] > 1.0
        assert p['exit_mach'] == pytest.approx(
            designer.mach_from_area_ratio(10.0, GAMMA), rel=1e-9)
        assert p['exit_pressure'] == pytest.approx(
            NozzleDesigner.exit_pressure_from_expansion(10.0, GAMMA, PC),
            rel=1e-6)

    def test_olu_akis_ozellikleri_yontemi_geri_gelmemis(self, designer):
        """ÖH D21 / B4-15 — kaldırılan ölü yöntem geri konmasın."""
        assert not hasattr(designer, 'calculate_nozzle_flow_properties')


if __name__ == '__main__':
    import sys
    sys.exit(pytest.main([__file__, '-v']))

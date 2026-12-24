"""
Dış yüzey eğrilik tabanı bekçileri (hrma/fea/mesh_axisym.py madde 2b).

Kilitlenen kusur (ÖLÇÜLDÜ, 2026-08-15, sıvı varsayılanı rp1/lox 10 kN,
Pc = 100 bar, t = 2 mm): dış sınır, iç konturun normale dik t ötelenmişi
olarak kurulunca KONKAV vadide dış eğrinin eğrilik yarıçapı Rn − t'ye
düşer; motor konturu bir POLİGON olduğu için tepe köşelerinde bu yarıçap
inceltmeyle SIFIRA gider (ölçüldü: 256 istasyonda 3,5 mm → 1024'te
1,6 mm → 4096'da mesh ters dönüp Jacobian bekçisine takılıyor; tepe von
Mises turda %16-18 büyümeye devam ediyor, 757 MPa'da bile yakınsamamış).
Düzeltme: dış eğriye yarıçapı ``floor = t`` olan yuvarlanan-top kapaması
(morfolojik dilate + erode) + işaretli köşe penceresinde dereceli eksenel
örnekleme. Bu dosya üç şeyi kilitler:

1. Sentetik V-vadi: normal öteleme TEK BAŞINA tabanı ihlal eder (kaba
   örneklemede taban altı yarıçap, incesinde Jacobian ölümü); kapama
   sonrası her konkav segmentte yarıçap ≥ floor·(1−tol), iç yüzey kontur
   poligonunun ÜZERİNDE kalır, kalınlaşma ölçülüp beyan edilir.
2. Tetiklenmeyen geometriler: silindir ve eğik koni (konkav vadi yok)
   kapama AÇIKKEN bile floor=0 ile BİT-ÖZDEŞ mesh üretir — Lamé/VM25
   analitik vakaları bu yüzden değişmez; beyan alanları yine yazılır,
   uygulama bölgesi boştur.
3. Sıvı vakası (RocketCEA'sız, örnekleyiciden deterministik): köprü
   koşusu sınırlı tepe gerilmesiyle biter, taban beyanı köprü meta'sına
   AYNEN akar. Ölçülen kilit değerler (conical örnekleyici varsayılanı,
   r_t = 14,25 mm): Gauss maks vM ≈ 662 MPa, son tur bağıl değişim
   %4,6 (kapamasız aynı vaka: %11,5 ve beyan bölgesi SIFIR — mutasyon
   ayrımı buradan).

Mutasyon sözleşmesi: ``build_wall_mesh`` varsayılanı ``auto`` → ``0.0``
yapılırsa (kapama atlanır) sıvı vakası bekçileri kırmızı verir:
uygulama bölgesi boşalır, taban alanı 0 yazar, kalınlaşma kaybolur ve
son tur bağıl değişim eşiği aşar (ölçüldü: 0,115 > 0,08).
"""

import numpy as np
import pytest

from hrma.fea import bridge
from hrma.fea.mesh_axisym import (
    build_wall_mesh,
    polyline_concave_radii,
)
from tests.fea.tek_et_araci import tek_etli_yol

pytestmark = pytest.mark.filterwarnings('ignore::RuntimeWarning')

# ---------------------------------------------------------------------------
# Sentetik V-vadi: silindir → 0,5 eğimli V (tepe z = 60 mm) → silindir.
# Köşe yarıçapı sıfırdır; t = 4 mm normal öteleme dış eğriyi dejenere eder.
# ---------------------------------------------------------------------------
V_KONTUR = [(0.0, 0.030), (0.040, 0.030), (0.060, 0.020),
            (0.080, 0.030), (0.120, 0.030)]
V_T = 0.004


def _min_konkav_yaricap(mesh):
    """Dış düğüm zincirinin en küçük KONKAV çevrel yarıçapı [m]."""
    R, konkav = polyline_concave_radii(mesh.nodes[mesh.outer_nodes])
    sel = konkav & np.isfinite(R)
    return float(R[sel].min()) if sel.any() else None


# ---------------------------------------------------------------------------
# ÖH D27 a1 YARGISI (OH-D25-28 / OH-D24-01) — bu dosyadaki dört V-vadi
# bekçisi ÇEVRİLDİ. Gerekçe: sınadıkları şey DIŞ YÜZEY ÖTELEME/KAPAMA
# operatörüdür, iç kontur köşe tabanı değil. D27 a1'de
# ``INNER_KINK_VARSAYILAN_TOL_RAD`` ürün varsayılanı olarak açıldı; sentetik
# V vadisinin 53,13°'lik köşesi artık mesh kurulmadan ÖNCE yuvarlanıyor ve
# ötelemenin dejenerasyonu (bekçilerin ölçtüğü kusur) hiç doğmuyor. Bekçiyi
# "geçsin diye" gevşetmek yerine sınadığı operatör YALITILDI:
# ``inner_kink_tol_rad=0.0``. Bu bir tolerans büyütmesi DEĞİLDİR — eşik
# aynı, girdi bekçinin yazıldığı gündeki girdidir.
#
# Tabanın AÇIK olduğu yoldaki karşılıkları (iç yüzeyin yuvarlatılmış eğri
# üzerinde kalması, sapmanın türetilmiş sınırı aşmaması, kapamanın artık
# köprü kurmak zorunda kalmaması) tests/test_d27_fea_cfd_a1.py'de
# ``TestD27IcKoseTabaniVarsayilan`` altında sınanır; kapsam DARALMADI.
# ---------------------------------------------------------------------------


@pytest.fixture(scope='module')
def sivi_motor():
    """Sıvı imzalı sentetik motor sözlüğü — kontur GERÇEK örnekleyiciden.

    RocketCEA gerektirmez: geometri ``sample_nozzle_inner_contour``ın
    kendi deterministik çıktısıdır (aynı örnekleyici üç motorun konturunu
    da üretir), yapısal blok sıvı çözücüsünün alan adlarını taşır. Test
    altyapısı sözlüğüdür; kullanıcıya gösterilen veri değildir.
    """
    from hrma.engines.nozzle_design import sample_nozzle_inner_contour
    pts_mm, _meta = sample_nozzle_inner_contour({
        'chamber_diameter': 0.0825,
        'throat_diameter': 0.0285,
        'exit_diameter': 0.0995,
    })
    return {
        'chamber_pressure': 100.0,                      # bar
        'chamber_length': 150.0,                        # mm (sıvı sözleşmesi)
        'nozzle_contour': {
            'points': [[z / 1000.0, r / 1000.0] for z, r in pts_mm]},
        'structural_analysis': {'chamber_structure': {
            'wall_thickness': 2.0,                      # mm
            'wall_thickness_source': 'test sabiti',
            'material_key': 'inconel_718',
            'yield_strength': 1100.0,                   # MPa
        }},
    }


# ---------------------------------------------------------------------------
# 1) Sentetik V-vadi
# ---------------------------------------------------------------------------
class TestSentetikVVadi:

    def test_ham_oteleme_tabani_ihlal_eder(self):
        """Kapama KAPALIYKEN dış eğri taban altına iner (kusurun kanıtı)."""
        mesh = build_wall_mesh(V_KONTUR, V_T, 32, 4,
                               outer_curvature_floor=0.0,
                               inner_kink_tol_rad=0.0)
        r_min = _min_konkav_yaricap(mesh)
        assert r_min is not None and r_min < V_T, (
            'ham öteleme V-vadide taban altı yarıçap üretmeliydi; '
            f'ölçülen {r_min}')

    def test_ham_oteleme_ince_orneklemede_dejenere(self):
        """İnceltme ham çentiği çözer → elemanlar ters döner (ölçüldü)."""
        with pytest.raises(ValueError, match='inverted|degenerate'):
            build_wall_mesh(V_KONTUR, V_T, 64, 4, outer_curvature_floor=0.0,
                            inner_kink_tol_rad=0.0)

    @pytest.mark.parametrize('n_axial', [32, 64, 128])
    def test_kapali_dis_egri_tabani_saglar(self, n_axial):
        """Kapama sonrası her konkav segment ≥ floor·(1−tol) — ölçülür."""
        mesh = build_wall_mesh(V_KONTUR, V_T, n_axial, 4)
        r_min = _min_konkav_yaricap(mesh)
        assert r_min is not None and r_min >= 0.95 * V_T, (
            f'kapanmış dış eğri tabanın altında: {r_min} < {0.95 * V_T}')
        # Meta ölçümü testin kendi ölçümüyle aynı zincirden gelir.
        tm = mesh.meta['dis_yuzey_egrilik_tabani']
        assert tm['dis_egri_min_konkav_yaricap_m'] == pytest.approx(r_min)

    def test_ic_yuzey_kontur_uzerinde_kalir(self):
        """İç yüzey ASLA değişmez: her iç düğüm kontur poligonu ÜZERİNDE.

        Dereceli örnekleme istasyonları kaydırabilir ama nokta yine
        poligonun üzerindedir (V konturu z'nin tek değerli fonksiyonu —
        z-enterpolasyonuyla birebir karşılaştırılabilir).
        """
        mesh = build_wall_mesh(V_KONTUR, V_T, 64, 4, inner_kink_tol_rad=0.0)
        ic = mesh.nodes[mesh.inner_nodes]
        Vz = [p[0] for p in V_KONTUR]
        Vr = [p[1] for p in V_KONTUR]
        np.testing.assert_allclose(ic[:, 1], np.interp(ic[:, 0], Vz, Vr),
                                   rtol=0.0, atol=1e-12)

    def test_kalinlasma_olculur_ve_beyan_edilir(self):
        mesh = build_wall_mesh(V_KONTUR, V_T, 64, 4, inner_kink_tol_rad=0.0)
        tm = mesh.meta['dis_yuzey_egrilik_tabani']
        assert tm['outer_curvature_floor_m'] == pytest.approx(V_T)
        assert tm['kalinlik_min_m'] == pytest.approx(V_T, rel=1e-6)
        assert tm['kalinlik_maks_m'] > V_T + 1e-5, \
            'V tepesinde top-köprü kalınlaşması ölçülmeliydi'
        # Uygulama bölgesi V tepesini (z = 60 mm) kapsar.
        bolgeler = tm['uygulama_bolgesi_z_m']
        assert bolgeler, 'uygulama bölgesi beyanı boş'
        assert any(a - 0.002 <= 0.060 <= b + 0.002 for a, b in bolgeler)
        # Gerekçe beyanda: iyi-konumluluk + imal edilebilirlik.
        assert 'well-posedness' in tm['_basis']
        assert 'tool' in tm['_basis']


# ---------------------------------------------------------------------------
# 2) Tetiklenmeyen geometriler — analitik vakaların değişmezlik sigortası
# ---------------------------------------------------------------------------
class TestTetiklenmeyenGeometriler:

    def test_silindir_bit_ozdes(self):
        """Konkav vadi yok → kapama AÇIK/KAPALI mesh'ler bit-özdeş.

        Lamé / VM25 analitik doğrulama vakaları düz silindir kullanır; bu
        bekçi o vakaların taban değişikliğinden ETKİLENMEDİĞİNİ kilitler.
        """
        acik = build_wall_mesh([(0.0, 0.05), (0.1, 0.05)], 0.005, 16, 4)
        kapali = build_wall_mesh([(0.0, 0.05), (0.1, 0.05)], 0.005, 16, 4,
                                 outer_curvature_floor=0.0)
        assert np.array_equal(acik.nodes, kapali.nodes)
        tm = acik.meta['dis_yuzey_egrilik_tabani']
        # Tetiklenmese de alanlar YAZILIR; uygulama bölgesi boştur.
        assert tm['outer_curvature_floor_m'] == pytest.approx(0.005)
        assert tm['uygulama_bolgesi_z_m'] == []
        assert tm['duzeltilen_istasyon'] == 0
        assert tm['kalinlik_min_m'] == pytest.approx(0.005)
        assert tm['kalinlik_maks_m'] == pytest.approx(0.005)
        assert tm['dereceli_ornekleme']['aktif'] is False

    def test_egik_koni_bit_ozdes_ve_dik_kalinlik(self):
        """Doğru parçası üzerinde ayrık kapama TAM özdeşliktir (ölçüldü)."""
        acik = build_wall_mesh([(0.0, 0.05), (0.1, 0.03)], 0.004, 8, 4)
        kapali = build_wall_mesh([(0.0, 0.05), (0.1, 0.03)], 0.004, 8, 4,
                                 outer_curvature_floor=0.0)
        assert np.array_equal(acik.nodes, kapali.nodes)
        grid = acik.node_index_grid
        kalinlik = np.hypot(
            *(acik.nodes[grid[:, -1]] - acik.nodes[grid[:, 0]]).T)
        np.testing.assert_allclose(kalinlik, 0.004, rtol=1e-9)

    def test_radyal_kipte_taban_uygulanmaz_ve_beyan_edilir(self):
        """Dikey öteleme dış eğriliği küçültmez — taban kapalı, beyanlı."""
        mesh = build_wall_mesh(V_KONTUR, V_T, 32, 4, offset_mode='radial')
        tm = mesh.meta['dis_yuzey_egrilik_tabani']
        assert tm['outer_curvature_floor_m'] is None
        assert 'radial' in tm['taban_kaynagi']
        assert tm['uygulama_bolgesi_z_m'] == []

    def test_gecersiz_taban_reddedilir(self):
        with pytest.raises(ValueError):
            build_wall_mesh(V_KONTUR, V_T, 16, 4, outer_curvature_floor=-1.0)
        with pytest.raises(ValueError):
            build_wall_mesh(V_KONTUR, V_T, 16, 4,
                            outer_curvature_floor='otomatik')


# ---------------------------------------------------------------------------
# 3) Sıvı vakası — köprü zinciri uçtan uca
# ---------------------------------------------------------------------------
class TestSiviVakasi:

    @pytest.fixture(scope='class')
    def kosu(self, sivi_motor):
        """Dik ötelemeli yol (V310 T6): 3.1.0'da tek parça cidarı CAD radyal
        çizer ve FEA o çizimi izler (``nozzle_wall.OFFSET_MODE``); dik öteleme,
        plan cidarı çizemediğinde ve soğutma ceketinin dış kabuğunda sürer.
        Aşağıdaki çapalar bu yolda ölçülmüştür, yol ürün kodunda durduğu için
        çapalar da durur. Ürün yolu: ``test_urun_yolu_*``."""
        with tek_etli_yol():
            out = bridge.run_structural_from_motor(sivi_motor)
        assert out['status'] == bridge.BRIDGE_STATUS_OK
        return out

    def test_urun_yolu_radyal_cidar_taban_istemez(self, sivi_motor):
        """Çizilen (radyal) cidarda dış eğri iç eğrinin ötelenmişidir: aynı
        z'de r + t. Eğrilik yarıçapı küçülmez, kapama gerekmez ve beyan
        nedeni yazar; tepe gerilme son turda oturmuştur."""
        out = bridge.run_structural_from_motor(sivi_motor)
        assert out['status'] == bridge.BRIDGE_STATUS_OK
        tm = out['mesh']['meta']['dis_yuzey_egrilik_tabani']
        assert tm['outer_curvature_floor_m'] is None
        assert 'radial' in tm['taban_kaynagi']
        # uygulanmayan kapı hükmü düşürmez ve "geçti" de demez
        h = out['meta']['hukum']
        assert (h['geometri_ornekleme_tabani'] or {})['kapi'] is None
        assert not {g for g in h['geri_cekme_gerekceleri']
                    if 'taban' in g or 'ornekleme' in g}
        nozul = out['meta']['girdiler']['nozul_cidari']
        assert 'unresolved' not in nozul
        # bağımsız: köprünün girdileriyle kurulan ağın dış zinciri = iç
        # zincir + radyal et; dış eğri iç eğriden keskin değil
        g = bridge.extract_structural_inputs(sivi_motor)
        ag = build_wall_mesh(g['contour'], bridge._cozum_eti(g), 512, 4,
                             offset_mode=g['offset_mode'])
        ic, dis = ag.nodes[ag.inner_nodes], ag.nodes[ag.outer_nodes]
        np.testing.assert_allclose(dis[:, 0], ic[:, 0], atol=1e-12)
        assert np.ptp(dis[ic[:, 0] > 0.16, 1] - ic[ic[:, 0] > 0.16, 1]) < 1e-9
        assert _min_konkav_yaricap(ag) > 0.002
        assert out['convergence']['final_rel_change'] < 0.02

    def test_tepe_gerilme_sinirli_ve_fiziksel_mertebede(self, kosu):
        """Eski davranış: turda %16-18 büyüyen, mesh ölümüne giden tepe.

        Yeni sözleşme (ÖLÇÜLDÜ): tepe Gauss vM ≈ 662 MPa — boğaz boynunda
        |R1| ≈ 5,4 mm meridyonel eğrilik + eğilme ile t = 2 mm / 100 bar
        için fiziksel mertebe (membran çember bileşeni tek başına ~164
        MPa). NOT: görev metnindeki "< 100 MPa" beklentisi t = 5 mm
        varsayımına aitti (çevre gerilmesi 29 MPa); bu payload t = 2 mm
        yayımlıyor, gerçek değer ölçülüp burada kilitlendi.
        """
        # ÇAPA GÖÇÜ (OH-D24-01, ÖH D25): hüküm büyüklüğü ASME BPVC VIII-2
        # Bölüm 5 / Ek 5-A lineerleştirmesine geçti; inceltme sürücüsü
        # artık o büyüklüğü izliyor ve BAŞKA bir mesh teslim ediyor
        # (512×32 → 1024×8). Ölçülen yeni değerler dondurulmuştur:
        # Gauss vM 616,1 MPa, min SF 1,9342 (hüküm), tepe SF 1,6945.
        # Fiziksel mertebe iddiası değişmedi (membran çember bileşeni
        # ~164 MPa; tepe hâlâ boğaz boynu eğriliği + eğilme mertebesinde).
        # ÇAPA GÖÇÜ 2 (OH-D25-28 / OH-D24-01, ÖH D27 a1): iç kontur köşe
        # tabanı ÜRÜN VARSAYILANI oldu (INNER_KINK_VARSAYILAN_TOL_RAD =
        # INNER_KINK_TOL_RAD). Bu vakada ölçülen göç — kaynak
        # docs/scofield/raw/OH/D27/fea-cfd/a1/sonra_a1.json §G1:
        #     Gauss vM            616,134 → 571,348 MPa
        #     min_safety_factor    1,93424 → 1,90165
        #     tepe_emniyet_kats.   1,69446 → 1,79242
        #     final_rel_change    0,002638 → 0,001369  (İKİYE KATLANARAK
        #                                               İYİLEŞTİ)
        # DÜRÜSTLÜK: göç yönü bu vakada MUHAFAZAKÂR DEĞİL (tepe SF %5,8
        # yükseldi). Kazanç sayının küçülmesi değil, YAKINSAMASIDIR: aynı
        # onarım katı ürün motorunda min SF'yi 1,26914 → 1,23856'ya
        # (muhafazakâr yön) taşır. Karışık yön raporda §3/§5'te adıyla
        # durur, tek yönlü "daha güvenli oldu" iddiası YAPILMAZ.
        #
        # İki çapa artık SAYI DEĞİL ÖZDEŞLİK: yayımlanan emniyet
        # katsayıları ürünün kendi yayımladığı büyüklüklerden birebir
        # türer (tek kaynak sözleşmesi). Elle yazılmış 1,934/1,694
        # sabitleri bu yüzden DÜŞTÜ — yerlerine gelen bağ daha dardır
        # (rel 1e-12), gevşek değil.
        akma = 1100.0e6                       # fikstürün kendi girdisi
        payda = kosu['scl_lineerlestirme']['hukum_paydasi_pa']
        assert kosu['min_safety_factor'] == pytest.approx(akma / payda,
                                                          rel=1e-12)
        assert kosu['tepe_emniyet_katsayisi'] == pytest.approx(
            akma / kosu['von_mises_nodal_max'], rel=1e-12)
        # Tepe SINIRLI: ıraksayan bir tekillik olsaydı ham tepe
        # lineerleştirilmiş hükmün katlarına çıkardı. Bağ ürünün KENDİ
        # büyüklükleriyle kurulur (P_m ≤ Gauss tepesi ≤ 2·(P_L+P_b)).
        P_m = kosu['scl_lineerlestirme']['P_m_maks_pa']
        assert P_m <= kosu['von_mises_gauss_max'] <= 2.0 * payda, (
            'Gauss tepesi membran ile lineerleştirilmiş hükmün iki katı '
            f"arasında değil: {kosu['von_mises_gauss_max']:.4g} "
            f'∉ [{P_m:.4g}, {2.0 * payda:.4g}]')
        # Ölçülen değer yine kilitli (aynı rel=0,05 payı, yeni çapa).
        assert kosu['von_mises_gauss_max'] == pytest.approx(571.35e6,
                                                            rel=0.05)
        # Son tur bağıl değişimi SINIRLI (kapamasız ölçüm: 0,115; ham
        # jilet-çentikte inceltme hiç durmuyordu). Kalan pay çözücü
        # politikasının radyal katlama bileşenidir (raporda ölçülü).
        assert kosu['convergence']['final_rel_change'] < 0.08

    def test_taban_beyani_dolu_ve_koprude_akar(self, kosu):
        """Taban beyanı dolu ve köprüde akıyor.

        ÇEVİRİ (ÖH D15 birleşme düzeltmesi). Bu bekçi tabanı YANLIŞ
        BÜYÜKLÜKTEN okuyordu. ``dis_egri_min_konkav_yaricap_m`` kapanmış
        eğrinin İSTASYONLARDAKİ örneğidir ve çözünürlüğe bağlıdır; ölçüldü
        (sıvı vakası, taban 2 mm, onarım öncesi):

            n_axial   16     32     64    128    256    512   1024
            R [mm]  12,21   9,48   4,67   3,36   2,65   1,28   0,39

        yani sayı tabana YAKINSAMIYOR, sıfıra gidiyordu. Bekçi tabanda
        yeşildi çünkü inceltme o gün n_axial = 256'da duruyordu (2,65 mm);
        fea-viz kulvarı P8B1-01 ile yakınsama hedefini düğüm/SPR alanına
        taşıyınca yön kararları değişti, inceltme n_axial = 512'ye gitti
        ve aynı iddia 1,28 mm ile kırmızıya döndü. Kırmızı gerçek bir
        geometri bozulması DEĞİL, iddianın çözünürlüğe bağlı bir sayıya
        çakılmış olmasıydı.

        İki ürün onarımı yapıldı (``hrma/fea/mesh_axisym.py``):

        1. Taban artık KENDİ kanıtıyla yayımlanıyor:
           ``kapali_egri_min_konkav_yaricap_m`` kapanmış dış eğrinin (H)
           n_axial'dan BAĞIMSIZ yoğun ızgaradaki (42.171 nokta, 16.296
           konkav tepe) en küçük konkav yarıçapıdır. Ölçüldü: tam olarak
           taban, 2,000000 mm — kapama öncesi ham eğride 0,0409 mm ve 13
           tabanaltı köşe vardı. Taban iddiası ARTIK BURADAN okunuyor.
        2. Köşe düzeltme penceresi istasyon aralığıyla değil GEOMETRİK
           ölçekle (taban mertebesi) kuruluyor. Eskiden pencere
           ``min(2·h_loc, 4·taban)`` idi, yani inceltme onu daraltıp
           tabanı fiilen geri alıyordu. Ölçüldü: n_axial = 512'de örnek
           1,279 mm → 2,251 mm.

        İddia GEVŞEMEDİ, ikiye çıktı: hem çözünürlükten bağımsız taban
        kanıtı hem de teslim edilen mesh'in örneği taban üstünde.
        """
        tm = kosu['mesh']['meta']['dis_yuzey_egrilik_tabani']
        assert tm['outer_curvature_floor_m'] == pytest.approx(0.002)
        assert len(tm['uygulama_bolgesi_z_m']) >= 1
        assert tm['kalinlik_maks_m'] > tm['kalinlik_min_m']
        # (1) TABANIN KANITI — n_axial'dan bağımsız, kapanmış eğriden.
        assert tm['kapali_egri_min_konkav_yaricap_m'] >= 0.95 * 0.002, (
            'kapanmış dış eğri tabanın altında konkav köşe taşıyor — '
            'yuvarlanan-top kapaması işlemiyor')
        # (2) TESLİM EDİLEN MESH'İN ÖRNEĞİ: bu ayak ÖH D25'te AYRI bir
        # teste (aşağıda, strict xfail) taşındı çünkü bekçinin kendi
        # uyarısı GERÇEKLEŞTİ ve kusur ÜRÜNDE, TABANDA da var — ölçüldü
        # (taban ağacı, aynı kontur, n_radial=8):
        #     n_axial     128        512        1024
        #     dış zincir  0,0031919  0,0022510  0,0004555   (taban 0,002)
        # Yani köşe düzeltme penceresi çözünürlükle DARALIYOR ve 1024
        # istasyonda dış zincir tabanın altına iniyor. OH-D24-01 onarımı
        # bu kusuru YARATMADI, yalnız GÖRÜNÜR KILDI: lineerleştirilmiş
        # hedef 512×32 yerine 1024×8 mesh teslim ediyor.
        # Köprü meta zinciri: mesh beyanı girdiler/cozucu yanında AYNEN.
        meta = kosu['meta']
        assert meta['mesh_beyani'] is kosu['mesh']['meta']
        assert 'girdiler' in meta and 'cozucu' in meta

    def test_TESLIM_EDILEN_meshin_dis_zinciri_taban_ustunde(self, kosu):
        """D25'te açılan kusur (pencere istasyon sayısıyla daralıyor) kapandı.

        24 Ara 2026'ya kadar bu sınama ``xfail`` idi ama nedeni kusur değil,
        gövdesine karışmış tanımsız bir addı (``meta``). Ad düzelince geçti;
        ölçülen zincir n_axial 128 … 2048 için 3,05 / 2,32 / 2,11 / 2,00 /
        2,00 mm: tabana (2 mm) yakınsıyor, altına kaçmıyor."""
        tm = kosu['mesh']['meta']['dis_yuzey_egrilik_tabani']
        assert tm['dis_egri_min_konkav_yaricap_m'] >= 0.95 * 0.002, (
            'mesh dış zinciri tabanın altına indi — köşe düzeltme '
            'penceresi çözünürlükle daralıyor')

    @pytest.mark.parametrize('n_axial', [512, 1024, 2048])
    def test_dis_zincir_cozunurlukle_tabanin_altina_kacmaz(self, sivi_motor,
                                                           n_axial):
        with tek_etli_yol():
            g = bridge.extract_structural_inputs(sivi_motor)
        ag = build_wall_mesh(g['contour'], bridge._cozum_eti(g), n_axial, 4)
        assert _min_konkav_yaricap(ag) >= 0.95 * 0.002

    def test_dereceli_ornekleme_beyanli(self, kosu):
        tm = kosu['mesh']['meta']['dis_yuzey_egrilik_tabani']
        assert tm['dereceli_ornekleme']['aktif'] is True
        assert tm['kapama_olcumu']['tabanalti_kose_tepesi'] >= 1

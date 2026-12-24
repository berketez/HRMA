"""ÖH V308 PARÇA-MONTAJ — OCC katıları, ortak hacim, kütle kıyası ve STEP.

build123d yoksa atlanır (CI'da ``step-export`` işi). Sentetik kayıtlar
``test_v308_parca_montaj_analitik``ten; ürün verisi değildir.
"""

import copy
import math

import pytest

pytest.importorskip('build123d')

from hrma.export import assembly_mass as mass          # noqa: E402
from hrma.export import assembly_model as am           # noqa: E402
from hrma.export import assembly_solids as solids      # noqa: E402
from hrma.export.motor_assembly import ROLE_COLORS     # noqa: E402
from tests.test_v308_parca_montaj_analitik import (    # noqa: E402
    ORNEK, atesleyicili, civata, delikler, donel, flansli, halka, kayit,
    yerlesik)


def tek(parcalar, pid=None):
    md = am.build_models(parcalar)
    m = md[pid] if pid else next(iter(md.values()))
    return m, solids.build_part_solid(m)


def occ_ozellik(katilar):
    """OCC GProp: hacim, KM, KM'ye göre tensör (birim yoğunluk)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    top = GProp_GProps()
    for k in katilar:
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(k.wrapped, g)
        top.Add(g)
    c = top.CentreOfMass()
    M = top.MatrixOfInertia()
    return top.Mass(), [c.X(), c.Y(), c.Z()], [
        [M.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)]


def kiyasla(m, katilar, v=1e-9, cg=1e-9, i=1e-8):
    top, _n = mass.part_moments(m)
    V, c, I = occ_ozellik(katilar)
    boy = max(m.x_range[1] - m.x_range[0], m.r_max)
    assert top.V == pytest.approx(V, rel=v)
    assert list(top.centroid) == pytest.approx(c, abs=cg * boy)
    T = top.inertia_about(top.centroid)
    olcek = max(abs(I[k][k]) for k in range(3))
    for a in range(3):
        for b in range(3):
            assert T[a][b] == pytest.approx(I[a][b], abs=i * olcek), (a, b)


KANAL = {'kind': 'channel_array', 'base_ref': 'L', 'offset_mm': 1.5,
         'depth_mm': 2.0, 'width_mm': 3.0, 'count': 8, 'phase_deg': 10.0,
         'x_start_mm': 5.0, 'x_end_mm': 95.0}
LULE = [[0, 40], [30, 40], [60, 20], [100, 35], [100, 45], [60, 30],
        [30, 50], [0, 50]]


class TestKatilar:
    @pytest.mark.parametrize('tip', sorted(ORNEK))
    def test_plan_parcalari_kutle_ozellikleri(self, tip):
        md = am.build_models(ORNEK[tip]())
        for m in md.values():
            kiyasla(m, solids.build_part_solid(m))

    @pytest.fixture
    def pahsiz(self, monkeypatch):
        """Kütle anma gövdesinden tartılır; çizilen cıvatanın uç ve baş pahı
        ayrı sınanır (test_v310_cad_ayrinti: pah hacmi bağımsız integralde)."""
        from hrma.export import bolt_chamfers
        monkeypatch.setattr(bolt_chamfers, 'chamfer', lambda std: None)

    def test_flansli_takim_kutle_ozellikleri(self, pahsiz):
        for m in am.build_models(flansli()).values():
            k = solids.build_part_solid(m)
            assert len(k) == m.count
            kiyasla(m, k)

    def test_cok_yonlu_civata_yerlesimi(self, pahsiz):
        p = [civata('B', 'bolts', 0.0, n=3, faz=17.0)]
        p[0]['geometry']['placement'].append(
            {'x_mm': 50.0, 'ring_r_mm': 40.0, 'angle_deg': 33.0,
             'direction': '-x'})
        m, k = tek(p)
        assert len(k) == 4
        kiyasla(m, k)
        # Dördüncü cıvatanın başı x = 50..55,3'te.
        b = k[3].bounding_box()
        assert (b.min.X, b.max.X) == pytest.approx((10.0, 55.3), abs=1e-6)

    def test_torus_ve_kaynak(self):
        m, k = tek([kayit('M', 'manifold', {
            'kind': 'torus_ring', 'R_center_mm': 80.0, 'r_flow_mm': 10.0,
            'wall_mm': 2.0, 'x_mm': 12.0})])
        assert k[0].volume == pytest.approx(
            2 * math.pi ** 2 * 80 * (144 - 100), rel=1e-9)
        kiyasla(m, k)
        p = [kayit('A', 'a', halka(0, 10, 0, 50)),
             kayit('B', 'b', halka(-20, 0, 30, 35)),
             kayit('W', 'weld', {
                 'kind': 'weld_bead', 'between': ['A', 'B'],
                 'type': 'fillet', 'throat_mm': 3.0, 'x_mm': 0.0,
                 'r_mm': 35.0, 'leg_x': -1, 'leg_r': 1})]
        m, k = tek(p, 'W')
        h = 3.0 * math.sqrt(2.0)        # üçgen alanı h²/2, KM r = 35 + h/3
        assert k[0].volume == pytest.approx(
            2 * math.pi * (35.0 + h / 3.0) * h * h / 2.0, rel=1e-9)
        kiyasla(m, k)

    def test_yildiz_kesitli_tane(self):
        yildiz = [[(12.0 if i % 2 else 6.0) * math.cos(math.pi * i / 5),
                   (12.0 if i % 2 else 6.0) * math.sin(math.pi * i / 5)]
                  for i in range(10)]
        dis = [[30 * math.cos(math.pi * i / 90),
                30 * math.sin(math.pi * i / 90)] for i in range(180)]
        m, k = tek([kayit('G', 'grain', {
            'kind': 'extrude_section', 'x0': 10.0, 'x1': 110.0,
            'section_xy_mm': {'outer': dis, 'holes': [yildiz]}},
            rol='propellant', sinif='propellant')])
        # Beş kollu yıldız alanı: 5·R·r·sin(36°).
        A = 180 / 2 * 900 * math.sin(math.pi / 90) - \
            5 * 12 * 6 * math.sin(math.pi / 5)
        assert k[0].volume == pytest.approx(A * 100.0, rel=1e-9)
        kiyasla(m, k)

    def test_oluklar(self):
        """Yüz oluğu 112-121,6 x 2,7; mil oluğu Ø60 -> Ø54,6 x 4,8."""
        m, k = tek([kayit('C', 'cap', halka(-15, 0, 0, 80)),
                    kayit('G', 'groove', {
                        'kind': 'groove', 'parent': 'C', 'type': 'face',
                        'd_inner_mm': 112.0, 'd_outer_mm': 121.6,
                        'depth_mm': 2.7, 'x_mm': 0.0})])
        v = math.pi * (6400 * 15 - (60.8 ** 2 - 56.0 ** 2) * 2.7)
        assert k[0].volume == pytest.approx(v, rel=1e-9)
        kiyasla(m, k)
        m, k = tek([kayit('C', 'cap', halka(0, 20, 0, 30)),
                    kayit('G', 'groove', {
                        'kind': 'groove', 'parent': 'C', 'type': 'radial',
                        'd_outer_mm': 60.0, 'depth_mm': 2.7,
                        'width_mm': 4.8, 'x_mm': 8.0})])
        v = math.pi * (900 * 20 - (900 - 27.3 ** 2) * 4.8)
        assert k[0].volume == pytest.approx(v, rel=1e-9)
        assert m.grooves[0]['opens'] == 1

    def test_egimli_delik_havsa_ve_radyal_port(self):
        m, k = tek([kayit('F', 'plate', halka(0, 12, 0, 60)),
                    delikler('K', 'F', R=30.0, n=6, d=2.5, incline_deg=30.0,
                             x_mm=12.0)])
        # Düzlemden düzleme eğimli silindir: πa²·t / cos 30°.
        v = math.pi * (3600 * 12 - 6 * 1.25 ** 2 * 12
                       / math.cos(math.radians(30)))
        assert k[0].volume == pytest.approx(v, rel=1e-9)
        kiyasla(m, k)
        m, k = tek([kayit('F', 'plate', halka(0, 12, 0, 60)),
                    delikler('K', 'F', R=30.0, n=6, d=3.0, counterbore={
                        'd_mm': 6.0, 'depth_mm': 4.0, 'side': 'aft'})])
        kiyasla(m, k)
        m, k = tek([kayit('T', 'tube', halka(0, 100, 40, 48)),
                    delikler('K', 'T', R=44.0, n=2, d=12.0,
                             incline_deg=90.0, x_mm=50.0, faz=20.0)])
        # Boru etini delen matkap: 2∫√(a²−t²)·(√(48²−t²) − √(40²−t²)) dt.
        # OCC'nin varsayılan hacmi eyer kenarında ~2e-6 sapar (uyarlamalı
        # integral bağıntıyı doğrular); beklenti bağımsız integraldir.
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from scipy.integrate import quad
        biri = quad(lambda t: 2 * math.sqrt(36 - t * t) * (
            math.sqrt(48 ** 2 - t * t) - math.sqrt(40 ** 2 - t * t)),
            -6, 6, epsabs=0, epsrel=1e-12)[0]
        v = math.pi * (48 ** 2 - 40 ** 2) * 100 - 2 * biri
        assert mass.part_moments(m)[0].V == pytest.approx(v, rel=1e-10)
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(k[0].wrapped, g, 1e-9, False, False)
        assert g.Mass() == pytest.approx(v, rel=1e-10)
        kiyasla(m, k, v=5e-6, cg=1e-6, i=1e-5)

    def test_egimli_delik_yonu(self):
        """``incline`` > 0: +X'e giderken eksene yaklaşır. Çıkışta (x = 12)
        halka 30 mm; girişte (x = 0) 30 + 12·tan 30° = 36,93 mm."""
        m, k = tek([kayit('F', 'plate', halka(0, 12, 0, 60)),
                    delikler('K', 'F', R=30.0, n=1, d=2.5, incline_deg=30.0,
                             x_mm=12.0)])
        from build123d import Vector
        gir = 30.0 + 12.0 * math.tan(math.radians(30))
        assert not k[0].is_inside(Vector(0.01, gir, 0))
        assert not k[0].is_inside(Vector(11.99, 30.0, 0))
        assert k[0].is_inside(Vector(0.01, 30.0, 0))

    def test_kanal_hacmi_ve_sicak_cidar(self):
        m, k = tek([kayit('L', 'liner', donel(LULE)),
                    kayit('C', 'channels', dict(KANAL))])
        kiyasla(m, k, v=1e-6, cg=1e-6, i=1e-6)
        bolge = m.channels[0]['region']
        dolu = mass.revolved(m.section).V
        # Kanal bütünüyle etin içinde: alınan hacim n·w·A (yanaklar düzlem).
        assert dolu - k[0].volume == pytest.approx(
            8 * 3.0 * bolge.area, rel=1e-6)
        # Gaz yüzü ⟷ kanal tabanı: en küçük dik mesafe = 1,5 mm ± 1 µm.
        from build123d import Axis, Face, Vector, Wire, revolve
        gaz = [Vector(x, r, 0) for x, r in LULE[:4]]
        gaz = revolve(Face(Wire.make_polygon(
            [Vector(0, 0, 0)] + gaz + [Vector(100, 0, 0)], close=True)),
            axis=Axis.X)
        en = min(t.distance_to(gaz)
                 for t in solids.channel_tools(m.channels[0])[:2])
        assert en == pytest.approx(1.5, abs=1e-3)

    def test_disari_acik_kanal(self):
        """Tavanı dış yüzle çakışan oluk (kapatma kabuğu ayrı parça)."""
        m, k = tek([kayit('L', 'liner', halka(0, 100, 40, 43.5)),
                    kayit('C', 'channels', dict(KANAL))])
        kiyasla(m, k, v=1e-6, cg=1e-6, i=1e-6)

    def test_egri_kenarli_parca(self):
        """Yarım elips yerine çeyrek daire kubbe: r = 54 / 50, V = 2π/3·Δr³."""
        c = math.sqrt(0.5)
        geo = {'kind': 'revolve_curve', 'profile_axes': ['x', 'r'],
               'edge_tags': [[], [], [], []], 'segments': [
                   {'type': 'line', 'points': [[0, 50], [0, 54]]},
                   {'type': 'arc', 'points': [[0, 54], [-54 * c, 54 * c],
                                              [-54, 0]]},
                   {'type': 'line', 'points': [[-54, 0], [-50, 0]]},
                   {'type': 'arc', 'points': [[-50, 0], [-50 * c, 50 * c],
                                              [0, 50]]}]}
        m, k = tek([kayit('D', 'dome', geo)])
        v = 2 * math.pi / 3 * (54 ** 3 - 50 ** 3)
        assert k[0].volume == pytest.approx(v, rel=1e-9)
        assert mass.part_moments(m)[0].V == pytest.approx(v, rel=1e-5)

    @pytest.mark.parametrize('o, e', [
        ([60.0, 0.0, 0.0], [0.0, 1.0, 0.0]),
        ([60.0, 0.0, 0.0], [0.0, -0.6, 0.8]),
        ([0.0, 21.0, -28.0], [1.0, 0.0, 0.0]),
        ([10.0, 21.0, -28.0], [-1.0, 0.0, 0.0])])
    def test_yerlesik_govde(self, o, e):
        """Konik profilli gövde dört yerleşimde: hacim, KM ve tensör."""
        m, k = tek([yerlesik('P', 'port', [
            [40, 5], [60, 5], [90, 8], [90, 12], [60, 9], [40, 9]], o, e)])
        kiyasla(m, k)

    def test_egri_eti_delen_eksenel_delik(self):
        """Kubbeyi eksenden kaçık delen giriş deliği: integral ⟷ OCC."""
        c = math.sqrt(0.5)
        geo = {'kind': 'revolve_curve', 'profile_axes': ['x', 'r'],
               'edge_tags': [[], [], [], []], 'segments': [
                   {'type': 'line', 'points': [[0, 50], [0, 54]]},
                   {'type': 'arc', 'points': [[0, 54], [-54 * c, 54 * c],
                                              [-54, 0]]},
                   {'type': 'line', 'points': [[-54, 0], [-50, 0]]},
                   {'type': 'arc', 'points': [[-50, 0], [-50 * c, 50 * c],
                                              [0, 50]]}],
               'features': [{'op': 'bore', 'd_mm': 16.0,
                             'axis': [1.0, 0.0, 0.0], 'ring_r_mm': 25.0,
                             'angle_deg': 40.0}]}
        m, k = tek([kayit('D', 'dome', geo)])
        kiyasla(m, k, v=2e-5, cg=2e-5, i=5e-5)

    def test_egimli_orifis_havsaya_acilir(self):
        """Arka yüzden 12 mm havşa (1,5·d), kalan 8 mm eğimli orifis."""
        geo = dict(halka(0, 20, 0, 60), holes=[
            {'circuit': 'ox', 'n': 6, 'd_mm': 2.0, 'ring_r_mm': 30.0,
             'incline_deg': 30.0}], features=[
            {'op': 'counterbore', 'd_ratio': 1.5, 'from': 'back_face',
             'depth_mm': 12.0}])
        m, k = tek([kayit('F', 'plate', geo)])
        v = math.pi * (3600 * 20 - 6 * (1.5 ** 2 * 12 + 8 / math.cos(
            math.radians(30))))
        assert k[0].volume == pytest.approx(v, rel=1e-8)
        kiyasla(m, k, v=1e-8, i=1e-7)

    def test_torus_etini_delen_radyal_delik(self):
        """Açık C kesitli manifold halkası: delik eğri dış eti deler,
        alttaki ayaklara dokunmaz. İntegral ⟷ OCC."""
        def yay(r, ters):
            n = [(50 + r * math.cos(math.pi * i / 60),
                  60 + r * math.sin(math.pi * i / 60)) for i in range(61)]
            return n[::-1] if ters else n
        geo = dict(donel(yay(16, False) + yay(14, True)), features=[
            {'op': 'bore', 'axis': 'radial', 'd_mm': 12.0, 'x_mm': 50.0,
             'angle_deg': 30.0}])
        m, k = tek([kayit('R', 'ring', geo)])
        dolu = mass.revolved(m.section).V
        assert dolu - k[0].volume > math.pi * 36 * 2.0   # düz et 2 mm: alt sınır
        kiyasla(m, k, v=1e-6, cg=1e-6, i=1e-5)

    def test_plakaya_kor_radyal_delikler(self):
        """Dolu plakada 24 besleme deliği: dip yarıçapı verilmezse merkezde
        birleşir (adlı işlem reddi); verilince kör delik açılır."""
        def dizi(**ek):
            return [kayit('P', 'plate', halka(0, 25, 0, 60)),
                    kayit('M', 'ring', halka(5, 20, 60, 70), interfaces=[
                        dict({'kind': 'radial_bores', 'in_parts': ['P'],
                              'count': 24, 'd_mm': 5.0, 'x_mm': 12.0},
                             **ek)])]
        md = am.build_models(dizi())
        assert [i['code'] for i in md.issues] == ['bore_depth_missing']
        assert md['P'].holes == []
        m, k = tek(dizi(r_to_mm=45.0), 'P')
        # Kör delik: 2∫√(a²−t²)·(√(60²−t²) − 45) dt.
        from scipy.integrate import quad
        w = quad(lambda t: 2 * math.sqrt(6.25 - t * t) * (
            math.sqrt(3600 - t * t) - 45), -2.5, 2.5, epsabs=0,
            epsrel=1e-12)[0]
        assert mass.part_moments(m)[0].V == pytest.approx(
            math.pi * 3600 * 25 - 24 * w, rel=1e-8)
        # OCC'nin varsayılan integrali burada 3e-5 sapar: uyarlamalı.
        assert solids._adaptive_volume(k[0]) == pytest.approx(
            math.pi * 3600 * 25 - 24 * w, rel=1e-7)

    def test_kesisen_delikler_adiyla_isaretlenir(self):
        """İki delik iç içeyse kapalı hacim iki kez düşer: not düşülür."""
        def n(R):
            return mass.part_moments(am.build_models([
                kayit('F', 'f', halka(0, 12, 0, 60)),
                delikler('K', 'F', R=30.0, n=1, d=9.0),
                kayit('K2', 'k2', {'kind': 'hole_set', 'parent': 'F',
                                   'holes': [{'circuit': 'b', 'count': 1,
                                              'ring_r_mm': R,
                                              'd_mm': 9.0}]})])['F'])[1]
        assert n(38.9) == ['holes_overlap'] and n(39.1) == []

    def test_eksendeki_delik_ve_pencereler(self):
        """Eksen deliği (düz ve eğri kenarlı parça) ve kanal pencereleri."""
        p = [kayit('C', 'cap', halka(-10, 0, 0, 55)),
             kayit('J', 'jacket', halka(20, 80, 43, 46)),
             kayit('I', 'igniter', halka(-30, -20, 0, 5), interfaces=[
                 {'kind': 'threaded_bore', 'in_parts': ['C'], 'd_mm': 18.0},
                 {'kind': 'channel_windows', 'in_parts': ['J'], 'count': 12,
                  'width_mm': 3.0, 'length_mm': 4.0,
                  'x_mm': [30.0, 60.0]}])]
        m, k = tek(p, 'C')
        assert k[0].volume == pytest.approx(
            math.pi * (55 ** 2 - 81) * 10, rel=1e-9)
        m, k = tek(p, 'J')
        assert len(m.channels) == 2
        kiyasla(m, k, v=1e-6, cg=1e-6, i=1e-6)

    def test_plan_disi_kati_adli_ret(self, monkeypatch):
        """Kurucu yanlış katı verirse hacim bekçisi durdurur."""
        eski = solids._base_solid
        monkeypatch.setattr(solids, '_base_solid',
                            lambda m: eski(m).scale(1.001))
        with pytest.raises(am.AssemblyError) as e:
            tek([kayit('T', 'tube', halka(0, 100, 40, 48))])
        assert e.value.code == 'part_volume_mismatch'


class TestCakismaOcc:
    @pytest.mark.parametrize('tip', sorted(ORNEK))
    def test_gercek_duzen(self, tip):
        c = am.build_assembly(ORNEK[tip](), motor_type=tip, use_occ=True)[
            'interference']
        assert c['ok'] and c['method'] == 'occ_common_volume'
        assert all(q['methods_agree'] for q in c['pairs'])

    def test_bindirme_hacmi(self):
        p = [kayit('T', 'tube', halka(0, 100, 50, 55)),
             kayit('C', 'cap', halka(-9, 1, 0, 55))]
        q, = am.build_assembly(p, motor_type='solid', use_occ=True)[
            'interference']['pairs']
        v = math.pi * (55 ** 2 - 50 ** 2)
        assert q['occ']['volume_mm3'] == pytest.approx(v, rel=1e-6)
        assert q['verdict'] == 'interference' and q['methods_agree']

    def test_radyal_govde_iki_yontem_ayni_seyi_soyler(self):
        a = am.build_assembly(atesleyicili(), motor_type='solid',
                              use_occ=True)
        assert a['ok'] and all(q['methods_agree']
                               for q in a['interference']['pairs'])
        p = atesleyicili()
        p[2]['interfaces'] = p[2]['interfaces'][:1]
        c = am.build_assembly(p, motor_type='solid', use_occ=True)[
            'interference']
        for q in c['pairs']:
            assert q['methods_agree'], q
            if q['verdict'] == 'interference':
                assert q['analytic']['volume_mm3'] == pytest.approx(
                    q['occ']['volume_mm3'], rel=1e-3)

    def test_egimli_delikte_civata_iki_yontem_ayrisir(self):
        """Analitik adım eğimli deliği düşmez (temkinli); hüküm OCC'nindir."""
        p = [kayit('F', 'flange', halka(0, 12, 50, 90)),
             delikler('K', 'F', d=20.0, incline_deg=10.0, x_mm=6.0),
             civata('B', 'bolts', -5.0, boy=30.0)]
        p[2]['geometry']['dimensions_mm']['s_mm'] = 8.0
        q, = am.build_assembly(p, motor_type='solid', use_occ=True)[
            'interference']['pairs']
        assert q['analytic']['depth_mm'] > 1.0
        assert q['verdict'] == 'contact' and q['methods_agree'] is False


class TestStep:
    def test_ap242_ad_renk_hacim_agac(self, tmp_path):
        yol = tmp_path / 'm.step'
        a = am.build_assembly(flansli(), motor_type='solid',
                              step_path=str(yol))
        s = a['step']
        assert s['ok'] and s['schema'] == 'AP242'
        assert s['solids_read'] == 35 and s['max_volume_rel_error'] <= 1e-9
        metin = yol.read_text(encoding='latin-1')
        assert 'AP242_MANAGED_MODEL_BASED_3D_ENGINEERING' in \
            metin.split('FILE_SCHEMA', 1)[1].split(';', 1)[0]
        y = solids.read_step_leaves(yol)
        ad = {o['name']: o for o in y}
        assert {'synthetic_bolts_%02d' % i for i in range(1, 9)} <= set(ad)
        assert ad['synthetic_oring']['color'] == ROLE_COLORS['seal']
        assert ad['synthetic_oring']['path'][1:] == ['60_fasteners']
        assert ad['synthetic_oring']['volume_mm3'] == pytest.approx(
            2 * math.pi ** 2 * 58.4 * 1.765 ** 2, rel=1e-9)
        assert not list(tmp_path.glob('.hrma_tmp_*'))

    def test_dogrulama_tutmayan_dosya_ret(self, tmp_path, monkeypatch):
        """Dosyada bir katı eksikse sonuç "yazıldı" denmez."""
        md = am.build_models(flansli())
        k = solids.build_part_solids(md)
        eksik = copy.copy(k)
        eksik['B01'] = k['B01'][:-1]
        eski = solids.build_assembly_compound
        monkeypatch.setattr(solids, 'build_assembly_compound',
                            lambda m, _k, *a: eski(m, eksik, *a))
        with pytest.raises(am.AssemblyError) as e:
            solids.write_assembly_step(md, k, str(tmp_path / 'x.step'),
                                       'solid', '0' * 16)
        assert e.value.code == 'step_verification_failed'


class TestDilimBoolean:
    """Aynı n katlı desendeki iki parça tek dilimde ölçülür (TAM-MOTOR)."""

    def _cift(self, bindirme):
        ic = kayit('L', 'ic_boru', halka(0, 100, 50, 55))
        dis = kayit('D', 'dis_boru', halka(0, 100, 55 - bindirme, 60))
        k1 = kayit('K1', 'kanal_ic', dict(KANAL))
        k2 = kayit('K2', 'kanal_dis', dict(KANAL, base_ref='D'))
        md = am.build_models([ic, dis, k1, k2])
        return md, solids.build_part_solids(md)

    @pytest.mark.parametrize('bindirme', [0.0, 0.25])
    def test_dilim_tam_boolean_ile_ayni(self, bindirme):
        from hrma.export import assembly_interference as ai
        md, k = self._cift(bindirme)
        assert ai.cyclic_order(md['L']) == (8, 10.0)
        tol = am.contact_tolerance_mm()
        V, _d = ai._occ_pair(md['L'], md['D'], k, tol)
        T, _d = ai.occ_common_volume(k['L'], k['D'], tol)
        assert V == pytest.approx(T, rel=1e-6, abs=1e-6)
        if bindirme:
            # Kanal bu bantta yok (55 - 0,25 > 53,5): kapalı formül.
            assert V == pytest.approx(
                math.pi * (55.0 ** 2 - 54.75 ** 2) * 100.0, rel=2e-2)
            assert V > 0.0

    def test_deliksiz_donel_parca_tam_simetrik_delikli_degil(self):
        from hrma.export import assembly_interference as ai
        md = am.build_models(flansli())
        assert any(ai.cyclic_order(m) is None for m in md.values())


class TestTamMotor:
    """Katı ve hibrit örnek motor bütün parçalarıyla: OCC çakışması 0, STEP
    geri okuması tutar. Sıvı aynı yoldan kanıt betiğinde koşar (47 kanallı
    astarın boolean'ları dakikalar sürer)."""

    @pytest.fixture(scope='class')
    def yanitlar(self):
        from tests.test_cad_plan_v2 import _Yanitlar
        return _Yanitlar()

    @pytest.mark.parametrize('tip, eksik', [
        ('solid', set()), ('hybrid', set())])
    def test_occ_cakismasi_sifir(self, yanitlar, tmp_path, tip, eksik):
        from hrma.export.assembly_full import size_full_motor
        y = yanitlar[tip]
        g, inj = (y['motor'], y.get('injector')) if tip == 'hybrid' \
            else (y, None)
        a = am.build_assembly(size_full_motor(g, tip, injector=inj),
                              motor_type=tip, motor_data=g, use_occ=True,
                              step_path=str(tmp_path / 'm.step'))
        assert a['ok'] and a['interference']['interferences'] == 0
        assert a['interference']['method'] == 'occ_common_volume'
        assert all(c['occ']['depth_mm'] <= a['interference']['tolerance_mm']
                   for c in a['interference']['pairs']
                   if c['verdict'] == 'contact')
        assert a['step']['ok'] and a['step']['schema'] == 'AP242'
        assert a['step']['solids_read'] == a['bom']['solid_count']
        # Boyutlanamadığı için çizilmeyen parça olamaz. Bu motorda bulunmayan
        # parça (ör. kaynaklı bombeli kapakta segman) nedeniyle listelenir.
        yok = a['bom']['missing']
        assert {e['id'] for e in yok
                if e['reason_code'] != 'not_applicable'} == eksik
        assert all(e['reason'] for e in yok)

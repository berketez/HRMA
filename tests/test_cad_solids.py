"""ÖH V308 CAD-CV2 — tek katı kurucu ``hrma.export.cad_solids``.

Tasarım: ``docs/tasarim/cad-v2/B1_tasarim.md`` §2.4, §3.8; kart B3 CV-2.
Kanıt: ``docs/scofield/raw/OH/V308/cad-cv2/`` (kabul bantları ölçümden önce,
çift koşu, STEP / FreeCAD okuma, ters mutasyon).

Bekçiler:
  * ``build_solids`` üç motor tipinde plan v2'den katı kurar; düğüm adları ve
    sırası plan ``name``; renk ``ROLE_COLORS``; ``revolve`` hacmi planın
    analitik hacmine ≤ 1e-9 bağıl;
  * düğüm adı ≠ plan adı → ret; parça sayısı ≠ çizilen sayı → ret;
    bilinmeyen ya da henüz kurulmayan tür sessizce geçmez (adlı ret);
  * çift koşu: kamara, tane, plaka (ve ``revolve_curve`` biçimindeki lüle)
    eski ``step_export.generate_step_assembly`` ile hacim / sınır kutusu /
    katı sayısı eşit (bağıl ≤ 1e-9);
  * STEP yazımı: kök adı, düğüm adları, renk; AP214 / AP242 başlığı;
  * modül ithali OCC yüklemez.

Örnek gövdeler FORM yolundan (``test_cad_plan_v2`` deseni), motor başına
yalnız gerekince. Bu dosya docs/ kanıtını OKUMAZ.
"""

import copy
import math
import os
import pathlib
import re
import subprocess
import sys

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Düzenek
# ---------------------------------------------------------------------------
from hrma.export import cad_solids as cs  # noqa: E402  (OCC yüklemez)
from hrma.export.cad_solids import (CadSolidsError,  # noqa: E402
                                    KindNotImplementedError)
from hrma.export import motor_assembly as ma  # noqa: E402
from hrma.export.motor_assembly import ROLE_COLORS, SCHEMA_ID  # noqa: E402

from hrma.constants import MOTOR_TYPES  # noqa: E402

#: Çift koşu ve iç tutarlılık bandı (kanıt ``kabul_bantlari.md``; ürün
#: sabiti ``cad_solids.VOLUME_SELF_CHECK_REL_TOL`` ile aynı sayı).
BANT = cs.VOLUME_SELF_CHECK_REL_TOL


@pytest.fixture
def occ():
    """OCC isteyen testler: build123d yoksa (CI ana işi) atlanır; dosya
    ``step-export`` işinde koşar (RAPOR: iş akışı satırı DEVİR)."""
    pytest.importorskip('build123d')


@pytest.fixture(scope='module')
def yanitlar():
    from tests.test_cad_plan_v2 import _Yanitlar
    return _Yanitlar()


def _govde(yanitlar, m):
    from tests.test_cad_plan_v2 import _govde as govde
    return govde(yanitlar, m)


def _plan(yanitlar, m):
    from hrma.export.motor_assembly import build_plan
    g, inj = _govde(yanitlar, m)
    return build_plan(g, m, injector=inj)


def _halka(ad='smoke_ring', rol='case', profil=None, **ek):
    """Sentetik ``revolve`` parçası: r 10-12 mm, x 0-5 mm halka."""
    geo = {'kind': 'revolve', 'profile_axes': ['x', 'r'],
           'profile_rz_mm': profil or [[0.0, 10.0], [5.0, 10.0], [5.0, 12.0],
                                       [0.0, 12.0]]}
    geo['edge_tags'] = [[] for _ in geo['profile_rz_mm']]
    geo.update(ek)
    return {'id': 'X01', 'name': ad, 'role': rol, 'class': 'structural',
            'drawn': True, 'color': ROLE_COLORS[rol], 'geometry': geo}


def _sentetik_plan(*parcalar, durum='ok'):
    return {'schema': SCHEMA_ID, 'status': durum, 'motor_type': 'solid',
            'plan_signature': '0123456789abcdef',
            'inputs': {'motor_name': None}, 'parts': list(parcalar)}


def _kod(exc_info):
    return exc_info.value.code


# ---------------------------------------------------------------------------
# Kalem 1 — modül sözleşmesi (OCC'siz)
# ---------------------------------------------------------------------------
class TestModul:
    def test_ithal_occ_yuklemez(self):
        """H3-B14 bellek kuralı: ``cad_solids`` ithali OCC/build123d
        yüklemez (alt süreçte, temiz ``sys.modules``)."""
        kod = ('import sys, hrma.export.cad_solids as m; '
               'print(any(k == "OCP" or k.startswith("OCP.") '
               'or k.startswith("build123d") for k in sys.modules))')
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
                   MPLBACKEND='Agg')
        r = subprocess.run([sys.executable, '-c', kod], cwd=str(KOK),
                           env=env, capture_output=True, text=True,
                           timeout=600)
        assert r.returncode == 0, r.stderr[-2000:]
        assert r.stdout.strip().splitlines()[-1] == 'False', r.stdout

    def test_tur_tablosu_b1_turlerinin_hepsi(self):
        assert set(cs.KIND_BUILDERS) == {
            'revolve', 'revolve_curve', 'extrude_section', 'channel_array',
            'hole_set', 'torus_ring', 'groove', 'standard_part',
            'weld_bead'}
        # Kurulan türler = plan şemasının yayımlayabildiği türler.
        assert set(cs.PENDING_KINDS) == \
            set(cs.KIND_BUILDERS) - set(ma.GEOMETRY_KINDS)

    @pytest.mark.parametrize('tur', sorted(cs.PENDING_KINDS))
    def test_kurulmayan_tur_adli_ret(self, tur):
        p = _sentetik_plan(_halka())
        p['parts'][0]['geometry'] = {'kind': tur}
        with pytest.raises(KindNotImplementedError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'geometry_kind_not_implemented'
        assert cs.PENDING_KINDS[tur] in str(e.value)
        assert isinstance(e.value, NotImplementedError)

    @pytest.mark.parametrize('tur', ['foo', None, 7, ''])
    def test_bilinmeyen_tur_sessizce_gecmez(self, tur):
        p = _sentetik_plan(_halka())
        p['parts'][0]['geometry'] = {'kind': tur}
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'geometry_kind_unknown'

    @pytest.mark.parametrize('boz, kod', [
        (lambda p: p.update(schema='hrma.cad_assembly.v1'),
         'plan_schema_invalid'),
        (lambda p: p.update(status='not_drawable'), 'plan_not_drawable'),
        (lambda p: p.update(parts=[]), 'plan_parts_missing'),
        (lambda p: p['parts'][0].update(drawn=False), 'plan_part_not_drawn'),
        (lambda p: p['parts'][0].update(name='Case Tube'),
         'part_name_invalid'),
        (lambda p: p['parts'][0].update(name='../x'), 'part_name_invalid'),
        (lambda p: p['parts'].append(copy.deepcopy(p['parts'][0])),
         'part_name_duplicate'),
    ])
    def test_plan_bicimi_adli_ret(self, boz, kod):
        p = _sentetik_plan(_halka())
        boz(p)
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == kod
        assert '../x' not in str(e.value) and 'Case Tube' not in str(e.value)

    def test_kok_adi_bicimi_ve_suzgeci(self):
        p = _sentetik_plan(_halka())
        assert cs.assembly_root_name(p) == \
            'HRMA_motor_solid [plan 0123456789abcdef]'
        p['inputs']['motor_name'] = 'Atlas 1.2-B'
        assert cs.assembly_root_name(p) == \
            'HRMA_Atlas 1.2-B_solid [plan 0123456789abcdef]'
        for kotu in ('<script>', '../../etc', 'a' * 65, 'ş', '', 42):
            p['inputs']['motor_name'] = kotu
            assert cs.assembly_root_name(p).startswith('HRMA_motor_solid ')
        p['plan_signature'] = 'XYZ'
        with pytest.raises(CadSolidsError) as e:
            cs.assembly_root_name(p)
        assert _kod(e) == 'plan_signature_invalid'
        p['plan_signature'] = '0123456789abcdef'
        p['motor_type'] = 'rocket'
        with pytest.raises(CadSolidsError) as e:
            cs.assembly_root_name(p)
        assert _kod(e) == 'plan_motor_type_unknown'


# ---------------------------------------------------------------------------
# Kalem 1-2 — katı kurucu (sentetik; OCC)
# ---------------------------------------------------------------------------
class TestKurucuSentetik:
    def test_halka_hacmi_ve_dugum(self, occ):
        k = cs.build_solids(_sentetik_plan(_halka()))
        assert list(k) == ['smoke_ring']
        s = k['smoke_ring']
        assert s.label == 'smoke_ring' and s.is_valid
        v = 3.141592653589793 * (12.0 ** 2 - 10.0 ** 2) * 5.0
        assert abs(s.volume - v) <= BANT * v

    def test_rol_rengi_tek_kaynak(self, occ):
        k = cs.build_solids(_sentetik_plan(_halka(rol='propellant')))
        r, g, b = tuple(k['smoke_ring'].color)[:3]
        assert '#%02x%02x%02x' % (round(r * 255), round(g * 255),
                                  round(b * 255)) == ROLE_COLORS['propellant']

    def test_renk_celiskisi_ret(self, occ):
        p = _sentetik_plan(_halka())
        p['parts'][0]['color'] = '#000000'
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'part_color_mismatch'

    def test_features_adli_ret(self, occ):
        p = _sentetik_plan(_halka(features=[{'op': 'chamfer'}]))
        with pytest.raises(KindNotImplementedError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'geometry_features_not_implemented'

    def test_bozuk_profil_ret(self, occ):
        p = _sentetik_plan(_halka(profil=[[0.0, 1.0], [1.0, -1.0],
                                         [1.0, 2.0]]))
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'part_geometry_invalid'

    def test_delik_hacmi_ve_tasan_delik(self, occ):
        delik = {'circuit': 'ox', 'n': 6, 'd_mm': 0.8, 'ring_r_mm': 11.0}
        p = _sentetik_plan(_halka(holes=[delik]))
        k = cs.build_solids(p)['smoke_ring']
        v = 3.141592653589793 * ((144 - 100) * 5.0 - 6 * 0.4 ** 2 * 5.0)
        assert abs(k.volume - v) <= BANT * v
        # Halkadan taşan delik: plan hacmi artık katıyı tarif etmez.
        p['parts'][0]['geometry']['holes'][0]['ring_r_mm'] = 11.8
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'part_volume_mismatch'

    def test_delik_tavani_eski_ureticiyle_ayni(self, occ):
        from hrma.export.cad_visualization import MESH_MAX_INJECTOR_ORIFICES
        delik = {'circuit': 'ox', 'n': MESH_MAX_INJECTOR_ORIFICES + 1,
                 'd_mm': 0.01, 'ring_r_mm': 11.0}
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(_sentetik_plan(_halka(holes=[delik])))
        assert _kod(e) == 'injector_orifices_exceed_cad_limit'

    @pytest.mark.parametrize('delik', [
        {'n': 0, 'd_mm': 1.0, 'ring_r_mm': 1.0},
        {'n': 2.5, 'd_mm': 1.0, 'ring_r_mm': 1.0},
        {'n': True, 'd_mm': 1.0, 'ring_r_mm': 1.0},
        {'n': 2, 'd_mm': float('nan'), 'ring_r_mm': 1.0},
        {'n': 2, 'd_mm': 1.0, 'ring_r_mm': float('inf')},
        {'n': 2, 'd_mm': -1.0, 'ring_r_mm': 1.0},
    ])
    def test_delik_bicimi_ret(self, occ, delik):
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(_sentetik_plan(_halka(holes=[delik])))
        assert _kod(e) == 'part_holes_invalid'

    def test_egri_ekseni_kesemez(self, occ):
        p = _sentetik_plan(_halka())
        p['parts'][0]['geometry'] = {
            'kind': 'revolve_curve', 'profile_axes': ['x', 'r'],
            'segments': [
                # Parabol, sık istasyon: plan çokgeni eğriye kaba hata
                # kapısının (CURVE_VOLUME_GROSS_REL_TOL) içinde yaklaşır.
                {'type': 'bspline_interp',
                 'points': [[0.2 * i, 0.01 + 0.49 * (0.1 * i - 1.0) ** 2]
                            for i in range(21)]},
                {'type': 'line', 'points': [[4.0, 0.5], [4.0, 3.0]]},
                {'type': 'line', 'points': [[4.0, 3.0], [0.0, 3.0]]},
                {'type': 'line', 'points': [[0.0, 3.0], [0.0, 0.5]]}],
            'edge_tags': [[], [], [], []]}
        k = cs.build_solids(p)  # eksene değmeyen eğri geçerli
        assert k['smoke_ring'].is_valid
        # Noktaların hepsi r >= 0 (şema geçer) ama başlangıç teğeti eğriyi
        # eksenin altına indiriyor: yalnız kurucunun eksen denetimi yakalar.
        egri = p['parts'][0]['geometry']['segments'][0]
        egri['points'] = [[0.0, 0.3], [2.0, 1.0], [4.0, 0.5]]
        egri['start_tangent'] = [0.1, -1.0]
        p['parts'][0]['geometry']['segments'][3]['points'][1] = [0.0, 0.3]
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'curve_crosses_axis'
        # Şema düzeyinde r < 0 nokta zaten reddedilir.
        egri.pop('start_tangent')
        egri['points'][1] = [2.0, -0.4]
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'part_geometry_invalid'

    def test_occ_kurulus_hatasi_adli_ret(self, occ):
        """Doğrusal üç noktalı yay OCC'de kurulamaz: ham istisna değil adlı
        ret (fail-closed; uçta 500 olmaz)."""
        p = _sentetik_plan(_halka())
        p['parts'][0]['geometry'] = {
            'kind': 'revolve_curve', 'profile_axes': ['x', 'r'],
            'segments': [
                {'type': 'arc', 'points': [[0.0, 2.0], [2.0, 2.0],
                                           [4.0, 2.0]]},
                {'type': 'line', 'points': [[4.0, 2.0], [4.0, 3.0]]},
                {'type': 'line', 'points': [[4.0, 3.0], [0.0, 3.0]]},
                {'type': 'line', 'points': [[0.0, 3.0], [0.0, 2.0]]}],
            'edge_tags': [[], [], [], []]}
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'part_build_failed'

    def test_teget_vektoru_bicimi(self, occ):
        p = _sentetik_plan(_halka())
        p['parts'][0]['geometry'] = {
            'kind': 'revolve_curve', 'profile_axes': ['x', 'r'],
            'segments': [
                {'type': 'bspline_interp',
                 'points': [[0.0, 2.0], [2.0, 1.5], [4.0, 2.0]],
                 'end_tangent': [0.0, 0.0]},
                {'type': 'line', 'points': [[4.0, 2.0], [4.0, 3.0]]},
                {'type': 'line', 'points': [[4.0, 3.0], [0.0, 3.0]]},
                {'type': 'line', 'points': [[0.0, 3.0], [0.0, 2.0]]}],
            'edge_tags': [[], [], [], []]}
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'part_geometry_invalid'
        assert 'end_tangent' in str(e.value)

    def test_egri_hacmi_plandan_kopuksa_ret(self, occ, monkeypatch):
        """Kaba hata kapısı: eğri katı planın tarif ettiği şekil değilse
        (burada plan çokgeni iki kat) adlı ret (kabul ölçütü 1.3)."""
        nok = [[0.25 * i, 10.0 + 0.1 * math.sin(0.25 * i)] for i in range(21)]
        p = _sentetik_plan(_halka())
        geo = {'kind': 'revolve_curve', 'profile_axes': ['x', 'r'],
               'segments': [
                   {'type': 'bspline_interp', 'points': nok},
                   {'type': 'line', 'points': [nok[-1], [5.0, 12.0]]},
                   {'type': 'line', 'points': [[5.0, 12.0], [0.0, 12.0]]},
                   {'type': 'line', 'points': [[0.0, 12.0], nok[0]]}],
               'edge_tags': [[], [], [], []]}
        geo['profile_rz_mm'] = ma.section_polygon(geo['segments'])[0]
        p['parts'][0]['geometry'] = geo
        assert cs.build_solids(p)['smoke_ring'].is_valid
        monkeypatch.setattr(cs, 'part_volume_mm3',
                            lambda q: 2.0 * ma.part_volume_mm3(q))
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(p)
        assert _kod(e) == 'part_volume_mismatch'

    def test_egik_delik_hacmi_ve_yonu(self, occ):
        """Eğik delik: hacim ``π d²/4 · t / cos θ`` (Cavalieri); arka yüzdeki
        ağız ``t·tan θ`` kadar dışta."""
        t, d, th = 5.0, 0.5, 30.0
        delik = {'circuit': 'fuel', 'n': 3, 'd_mm': d, 'ring_r_mm': 5.0,
                 'phase_deg': 40.0, 'incline_deg': th}
        disk = [[0.0, 0.0], [t, 0.0], [t, 12.0], [0.0, 12.0]]
        k = cs.build_solids(_sentetik_plan(
            _halka(profil=disk, holes=[delik])))['smoke_ring']
        beklenen = math.pi * 144.0 * t - 3 * math.pi * d * d / 4.0 * t \
            / math.cos(math.radians(th))
        assert abs(k.volume - beklenen) <= BANT * beklenen
        arka = [e.bounding_box(optimal=True).center() for e in k.edges()
                if e.length < 3.0]
        arka = [c for c in arka if abs(c.X) < 1e-6]
        r = sorted(math.hypot(c.Y, c.Z) for c in arka)
        assert len(r) == 3
        assert r[0] == pytest.approx(5.0 + t * math.tan(math.radians(th)),
                                     abs=1e-4)
        aci = sorted(math.degrees(math.atan2(c.Z, c.Y)) % 360 for c in arka)
        assert aci == pytest.approx([40.0, 160.0, 280.0], abs=1e-3)


# ---------------------------------------------------------------------------
# Kalem 7 — düğüm bekçileri (ters mutasyon hedefleri)
# ---------------------------------------------------------------------------
class TestDugumBekcisi:
    def test_dugum_adi_plan_adi_degilse_ret(self, occ):
        p = _sentetik_plan(_halka('ring_a'), _halka('ring_b'))
        k = cs.build_solids(p)
        k['ring_a'].label = 'ring_b_x'
        with pytest.raises(CadSolidsError) as e:
            cs._dugum_bekcisi(p['parts'], k)
        assert _kod(e) == 'part_name_mismatch'
        sirasiz = {'ring_b': k['ring_b'], 'ring_a': k['ring_a']}
        k['ring_a'].label = 'ring_a'
        with pytest.raises(CadSolidsError) as e:
            cs._dugum_bekcisi(p['parts'], sirasiz)
        assert _kod(e) == 'part_name_mismatch'

    def test_parca_sayisi_cizilenden_farkliysa_ret(self, occ):
        p = _sentetik_plan(_halka('ring_a'), _halka('ring_b'))
        k = cs.build_solids(p)
        eksik = {'ring_a': k['ring_a']}
        with pytest.raises(CadSolidsError) as e:
            cs._dugum_bekcisi(p['parts'], eksik)
        assert _kod(e) == 'part_count_mismatch'
        from build123d import Compound
        cift = dict(k)
        cift['ring_a'] = Compound(children=[k['ring_a'].moved(
            k['ring_a'].location), k['ring_b'].moved(k['ring_b'].location)])
        cift['ring_a'].label = 'ring_a'
        with pytest.raises(CadSolidsError) as e:
            cs._dugum_bekcisi(p['parts'], cift)
        assert _kod(e) == 'part_count_mismatch'

    def test_kurucu_kati_dondurmezse_ret(self, occ, monkeypatch):
        monkeypatch.setitem(cs.KIND_BUILDERS, 'revolve', lambda part: None)
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(_sentetik_plan(_halka()))
        assert _kod(e) == 'part_not_built'

    def test_kurucu_iki_kati_dondururse_ret(self, occ, monkeypatch):
        asil = cs.KIND_BUILDERS['revolve']

        def _iki(part):
            from build123d import Compound, Pos
            k = asil(part)
            return Compound(children=[k, Pos(100, 0, 0) * k])
        monkeypatch.setitem(cs.KIND_BUILDERS, 'revolve', _iki)
        with pytest.raises(CadSolidsError) as e:
            cs.build_solids(_sentetik_plan(_halka()))
        assert _kod(e) == 'part_count_mismatch'


# ---------------------------------------------------------------------------
# Kalem 1-2 — üç motor tipi, plan v2'den (FORM yolu)
# ---------------------------------------------------------------------------
class TestUcMotor:
    @pytest.mark.parametrize('m', MOTOR_TYPES)
    def test_plan_v2_den_kati(self, occ, yanitlar, m):
        plan = _plan(yanitlar, m)
        k = cs.build_solids(plan)
        assert list(k) == [p['name'] for p in plan['parts']]
        for p in plan['parts']:
            s = k[p['name']]
            assert s.is_valid and s.label == p['name']
            assert len(s.solids()) == 1
            r, g, b = tuple(s.color)[:3]
            assert '#%02x%02x%02x' % (round(r * 255), round(g * 255),
                                      round(b * 255)) == ROLE_COLORS[p['role']]
            # KARAR 1 (a): eğri parçada plan hacmi çokgendir ve öyle beyan
            # edilir; kesin hacim katı kurucunundur.
            # Eğri kesitli olanlar: lüle ve katının bombeli ön kapağı (karar
            # K5: kapak çözücünün seçtiği tiptedir, cıvata sayısı
            # girilmeyen örnekte bombeli).
            egri = p['id'] in ('S09', 'H10', 'L10') or (
                p['id'] == 'S02' and yanitlar['solid'][
                    'structural_analysis']['end_cap_analysis'][
                    'closure_type'] == 'dished')
            assert p['geometry']['kind'] == ('revolve_curve' if egri
                                             else 'revolve')
            assert p['volume_basis'] == ('section_polygon' if egri
                                         else 'exact')
            bant = cs.CURVE_VOLUME_GROSS_REL_TOL if egri else BANT
            assert abs(cs.solid_volume_mm3(s) - p['volume_mm3']) <= \
                bant * p['volume_mm3']
        c = cs.build_compound(plan, k)
        assert c.label == cs.assembly_root_name(plan)
        assert [x.label for x in c.children] == list(k)


# Çift koşu (yeni katılar ⟷ eski STEP çizicisi) burada DEĞİL: 3.1.0'da eski
# çizici kaldırıldı, STEP de bu katılardan yazılıyor (d09f2719e). Kapsamı
# tests/test_cv8_disa_aktarim.py::test_step_katilari_planin_parcalari taşır:
# dosyadan okunan her katının adı ve hacmi planınkiyle aynıdır (üç motor).


# ---------------------------------------------------------------------------
# Kalem 3 — STEP yazımı (AP214 / AP242), XCAF ad + renk
# ---------------------------------------------------------------------------
def _step_oku(yol):
    """OCC XCAF okuyucu: kök adı + (çocuk adı, renk hex, hacim)."""
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Quantity import Quantity_Color
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import (TCollection_AsciiString,
                                 TCollection_ExtendedString)
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool
    from build123d import Compound
    doc = TDocStd_Document(TCollection_ExtendedString('XmlOcaf'))
    uyg = XCAFApp_Application.GetApplication_s()
    uyg.NewDocument(TCollection_ExtendedString('MDTV-XCAF'), doc)
    uyg.InitDocument(doc)
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    r.SetColorMode(True)
    assert r.ReadFile(str(yol)) == IFSelect_ReturnStatus.IFSelect_RetDone
    assert r.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())

    def _ad(lab):
        n = TDataStd_Name()
        if lab.FindAttribute(TDataStd_Name.GetID_s(), n):
            return TCollection_AsciiString(n.Get()).ToCString()
        return None

    ust = TDF_LabelSequence()
    st.GetFreeShapes(ust)
    assert ust.Length() == 1
    kok = ust.Value(1)
    cocuk = TDF_LabelSequence()
    st.GetComponents_s(kok, cocuk, False)
    out = []
    for i in range(1, cocuk.Length() + 1):
        lab = cocuk.Value(i)
        ref = TDF_Label()
        st.GetReferredShape_s(lab, ref)
        renk = Quantity_Color()
        bulundu = any(ct.GetColor_s(x, t, renk) for x in (lab, ref)
                      for t in (XCAFDoc_ColorType.XCAFDoc_ColorGen,
                                XCAFDoc_ColorType.XCAFDoc_ColorSurf))
        # OCC okuyucu dosyadaki sRGB değeri doğrusal uzayda saklar.
        srgb = Quantity_Color.Convert_LinearRGB_To_sRGB_s
        hexr = ('#%02x%02x%02x' % tuple(
            round(srgb(c) * 255) for c in (renk.Red(), renk.Green(),
                                           renk.Blue()))
                ) if bulundu else None
        out.append((_ad(ref) or _ad(lab), hexr,
                    cs.solid_volume_mm3(Compound(st.GetShape_s(ref)))))
    return _ad(kok), out


class TestStep:
    @pytest.mark.parametrize('sema, imza', [
        ('AP214', 'AUTOMOTIVE_DESIGN'),
        ('AP242', 'AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF')])
    def test_ad_renk_hacim_ve_sema(self, occ, yanitlar, tmp_path, sema,
                                   imza):
        from OCP.Interface import Interface_Static
        from OCP.STEPControl import STEPControl_Controller
        STEPControl_Controller.Init_s()  # ayarlar tanımlı olsun
        plan = _plan(yanitlar, 'solid')
        k = cs.build_solids(plan)
        c = cs.build_compound(plan, k)
        onceki = Interface_Static.CVal_s('write.step.schema')
        yol = tmp_path / f'm_{sema}.step'
        cs.write_step(c, str(yol), schema=sema)
        # Süreç geneli OCC ayarı yazımdan sonra eski değerinde.
        assert Interface_Static.CVal_s('write.step.schema') == onceki
        metin = yol.read_text(encoding='latin-1')
        sema_satiri = metin.split('FILE_SCHEMA', 1)[1].split(';', 1)[0]
        assert imza in sema_satiri
        # Dosyanın kendisi rol rengini sRGB kesriyle taşır (okuyucudan
        # bağımsız ikinci yol; FreeCAD bu değeri aynen gösteriyor).
        yazilan = {tuple(round(float(v) * 255) for v in
                         m.group(1).split(','))
                   for m in re.finditer(
                       r"COLOUR_RGB\('',([^)]*)\)", metin)}
        assert yazilan == {
            tuple(int(ROLE_COLORS[p['role']][i:i + 2], 16)
                  for i in (1, 3, 5)) for p in plan['parts']}
        kok, cocuklar = _step_oku(yol)
        assert kok == cs.assembly_root_name(plan)
        assert [a for a, _r, _v in cocuklar] == list(k)
        for (ad, renk, hacim), p in zip(cocuklar, plan['parts']):
            assert renk == ROLE_COLORS[p['role']], (ad, renk)
            v = cs.solid_volume_mm3(k[ad])
            assert abs(hacim - v) <= BANT * v
        assert not list(tmp_path.glob('.hrma_tmp_*'))

    def test_bilinmeyen_sema_ret(self, occ, tmp_path):
        k = cs.build_solids(_sentetik_plan(_halka()))
        c = cs.build_compound(_sentetik_plan(_halka()), k)
        with pytest.raises(CadSolidsError) as e:
            cs.write_step(c, str(tmp_path / 'x.step'), schema='AP203')
        assert _kod(e) == 'step_schema_unknown'
        assert not (tmp_path / 'x.step').exists()

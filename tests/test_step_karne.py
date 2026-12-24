"""STEP karnesi (CK-0): her sezgi bilinen sentetik katıda tam sayar.

Sentetik katılar burada build123d ile kurulur, STEP'e yazılır ve karne onları
dosyadan okur (üçüncü taraf dosyayla aynı yol). Referans dosyası gerekmez.
"""
import importlib.util
import math
import os
import pathlib
import subprocess
import sys

import pytest

pytest.importorskip('OCP')
b3 = pytest.importorskip('build123d')

KOK = pathlib.Path(__file__).resolve().parents[1]
ARAC = pathlib.Path(os.environ.get('STEP_KARNE_ARAC')
                    or KOK / 'tools' / 'step_karne.py')
_spec = importlib.util.spec_from_file_location('step_karne', ARAC)
sk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sk)

SIFIR = ('holes', 'counterbored_holes', 'hole_circles', 'bolt_patterns',
         'chamfers', 'fillets', 'threads', 'grooves', 'seal_grooves',
         'channel_count', 'window_arrays', 'manifold_cavities', 'welds',
         'bolts', 'nuts', 'washers', 'seals', 'faceted_arcs')


def _x(kati):
    """z ekseni boyunca kurulan katıyı motor eksenine (x) çevirir."""
    return b3.Rot(0, 90, 0) * kati


def _oku(tmp_path, sekil, ad='a.step', duvar=False, **k):
    yol = tmp_path / ad
    b3.export_step(sekil, str(yol), **k)
    return sk.analyse_file(str(yol), duvar)


def _halka(ro, ri, h):
    return b3.Cylinder(ro, h) - b3.Cylinder(ri, h)


def _flans(n=12, r_bc=50.0, d=8.0):
    f = _halka(65, 30, 12)
    for i in range(n):
        a = 2 * math.pi * i / n
        f -= b3.Pos(r_bc * math.cos(a), r_bc * math.sin(a), 0) * \
            b3.Cylinder(d / 2, 12)
    return f


# --- yalancı pozitif --------------------------------------------------------
@pytest.mark.parametrize('ad', ['kutu', 'boru'])
def test_plain_solids_have_no_features(tmp_path, ad):
    s = b3.Box(30, 40, 50) if ad == 'kutu' else _halka(20, 15, 60)
    k = _oku(tmp_path, s)
    assert {a: k['inventory'][a] for a in SIFIR} == dict.fromkeys(SIFIR, 0)
    assert not k['validity']['invalid'] and not k['validity']['open']


# --- delik ve cıvata deseni -------------------------------------------------
def test_twelve_hole_flange(tmp_path):
    k = _oku(tmp_path, _x(_flans()))
    assert k['inventory']['holes'] == 12
    (d,) = k['parts'][0]['patterns']
    assert d['n'] == 12 and d['equal'] and d['direction'] == 'axial'
    assert d['circle_d_mm'] == pytest.approx(100.0, abs=1e-3)
    assert d['d_mm'] == pytest.approx(8.0, abs=1e-6)
    assert k['parts'][0]['bores'] == [60.0]


def test_unequal_circle_is_reported_as_unequal(tmp_path):
    f = _halka(65, 30, 12)
    for a in (0, 80, 180, 270):
        f -= b3.Pos(50 * math.cos(math.radians(a)),
                    50 * math.sin(math.radians(a)), 0) * b3.Cylinder(4, 12)
    (d,) = _oku(tmp_path, f)['parts'][0]['patterns']
    assert d['n'] == 4 and not d['equal']


def test_plate_without_axis_and_counterbore(tmp_path):
    p = b3.Box(100, 100, 10)
    for i in range(6):
        a = math.pi * i / 3
        yer = b3.Pos(35 * math.cos(a), 35 * math.sin(a), 0)
        p -= yer * b3.Cylinder(3, 10)
        p -= yer * b3.Pos(0, 0, 3) * b3.Cylinder(5, 4)
    k = _oku(tmp_path, p)
    assert k['inventory']['holes'] == 6
    assert k['inventory']['counterbored_holes'] == 6
    (d,) = k['parts'][0]['patterns']
    assert (d['n'], d['equal']) == (6, True)
    assert d['circle_d_mm'] == pytest.approx(70.0, abs=1e-3)


def test_radial_holes_through_both_walls_count_separately(tmp_path):
    t = _halka(20, 15, 60) - b3.Rot(90, 0, 0) * b3.Cylinder(2, 60)
    k = _oku(tmp_path, t)
    assert k['inventory']['holes'] == 2


# --- pah, yuvarlatma --------------------------------------------------------
def test_chamfer_on_disc_and_on_box(tmp_path):
    d = b3.Cylinder(20, 10)
    d = b3.chamfer(d.edges().filter_by(b3.GeomType.CIRCLE), 1.0)
    k = _oku(tmp_path, d)
    assert k['inventory']['chamfers'] == 2
    assert k['parts'][0]['chamfers'][0]['width_mm'] == pytest.approx(
        math.sqrt(2), abs=1e-3)
    b = b3.Box(40, 30, 20)
    b = b3.chamfer(b.edges().filter_by(b3.Axis.Z), 2.0)
    assert _oku(tmp_path, b)['inventory']['chamfers'] == 4


def test_fillet_on_disc_and_on_box(tmp_path):
    d = b3.Cylinder(20, 10)
    d = b3.fillet(d.edges().filter_by(b3.GeomType.CIRCLE), 1.5)
    k = _oku(tmp_path, d)
    assert k['inventory']['fillets'] == 2
    assert k['parts'][0]['fillets'][0]['r_mm'] == pytest.approx(1.5)
    b = b3.Box(40, 30, 20)
    b = b3.fillet(b.edges().filter_by(b3.Axis.Z), 3.0)
    assert _oku(tmp_path, b)['inventory']['fillets'] == 4


# --- oluk -------------------------------------------------------------------
@pytest.mark.parametrize('yer', ['yuz', 'cevre', 'ic'])
def test_seal_groove(tmp_path, yer):
    f = _halka(40, 20, 12)
    if yer == 'yuz':
        f -= b3.Pos(0, 0, 5) * _halka(32, 28, 2)
        conta = b3.Pos(0, 0, 5.4) * b3.Torus(30, 1.0)
    elif yer == 'cevre':
        f -= _halka(45, 37, 4)
        conta = b3.Torus(38.6, 1.6)
    else:
        f -= b3.Cylinder(23, 4)
        conta = b3.Torus(21.4, 1.6)
    k = _oku(tmp_path, b3.Compound(children=[f, conta]))
    assert k['inventory']['grooves'] == 1
    assert k['inventory']['seal_grooves'] == 1
    assert k['inventory']['seals'] == 1
    (o,) = [o for p in k['parts'] for o in p['grooves']]
    assert o['width_mm'] == pytest.approx(4.0, abs=1e-6)
    assert o['on'] == {'yuz': 'face', 'cevre': 'outside', 'ic': 'bore'}[yer]
    assert o['depth_mm'] == pytest.approx(2.0 if yer == 'yuz' else 3.0,
                                          abs=1e-6)


def test_groove_without_seal_and_with_rounded_floor(tmp_path):
    f = _halka(40, 20, 12) - b3.Pos(0, 0, 5) * _halka(32, 28, 2)
    dip = [e for e in f.edges().filter_by(b3.GeomType.CIRCLE)
           if abs(e.center().Z - 4) < 1e-6]
    k = _oku(tmp_path, b3.fillet(dip, 0.4))
    assert k['inventory']['grooves'] == 1
    assert k['inventory']['seal_grooves'] == 0
    assert k['inventory']['fillets'] == 2
    (o,) = k['parts'][0]['grooves']
    assert o['width_mm'] == pytest.approx(4.0, abs=1e-6)
    assert o['depth_mm'] == pytest.approx(2.0, abs=1e-6)


# --- kanal, manifold --------------------------------------------------------
def _kanalli(n=22):
    h = _halka(30, 24, 80)
    for i in range(n):
        h -= b3.Rot(0, 0, 360 * i / n) * b3.Pos(29, 0, 0) * b3.Box(2.4, 2, 60)
    return h


def test_twenty_two_channels(tmp_path):
    k = _oku(tmp_path, _x(_kanalli()))
    assert k['inventory']['channel_count'] == 22
    q = [c for c in k['parts'][0]['channels'] if c['kind'] == 'channel']
    assert q[0]['width_mm'] == pytest.approx(2.0, abs=0.02)
    assert q[0]['length_mm'] == pytest.approx(60.0, abs=1e-3)
    assert k['inventory']['holes'] == 0


def test_window_array_is_not_a_channel(tmp_path):
    h = _halka(30, 28, 40)
    for i in range(12):
        h -= b3.Rot(0, 0, 30 * i) * b3.Pos(29, 0, 0) * b3.Box(6, 4, 5)
    k = _oku(tmp_path, h)
    assert k['inventory']['channel_count'] == 0
    assert k['inventory']['window_arrays'] >= 1


def test_torus_manifold(tmp_path):
    m = b3.Torus(50, 8) - b3.Torus(50, 6)
    k = _oku(tmp_path, m)
    assert k['inventory']['manifold_cavities'] == 1
    assert k['inventory']['seals'] == 0


def test_nozzle_contour_and_dome_are_not_manifolds(tmp_path):
    ic = b3.Spline((20, 0, 0), (12, 0, 25), (8, 0, 35), (14, 0, 60),
                   (24, 0, 100), tangents=((0, 0, 1), (0.2, 0, 1)))
    dis = b3.Polyline(ic @ 1, (30, 0, 100), (30, 0, 0), ic @ 0)
    k = _oku(tmp_path, b3.revolve(b3.make_face(ic + dis), axis=b3.Axis.Z))
    assert k['inventory']['manifold_cavities'] == 0
    kubbe = b3.Sphere(30) - b3.Sphere(27)
    kubbe &= b3.Pos(0, 0, 30) * b3.Box(80, 80, 60)
    assert _oku(tmp_path, kubbe)['inventory']['manifold_cavities'] == 0


# --- diş, kaynak, standart parça --------------------------------------------
def test_helical_thread_edge(tmp_path):
    yol = b3.Helix(pitch=2, height=12, radius=5)
    dis = b3.sweep(b3.Plane(yol @ 0, z_dir=yol % 0) * b3.Rot(0, 0, 0)
                   * b3.Rectangle(0.6, 0.6), path=yol, is_frenet=True)
    govde = b3.Pos(0, 0, 6) * b3.Cylinder(5.0, 16)
    k = _oku(tmp_path, govde + dis)
    assert k['inventory']['threads'] >= 1
    assert _oku(tmp_path, govde)['inventory']['threads'] == 0


def test_weld_bead_by_shape_and_by_name(tmp_path):
    ucgen = b3.make_face(b3.Polyline((30, 0, 0), (36, 0, 0), (30, 0, 6),
                                     close=True))
    k = _oku(tmp_path, b3.revolve(ucgen, axis=b3.Axis.Z))
    assert k['inventory']['welds'] == 1
    s = b3.Cylinder(5, 5) - b3.Cylinder(2, 5)
    s.label = 'flange_weld_1'
    assert _oku(tmp_path, s)['inventory']['welds'] == 1


def _civata(d=8.0, boy=40.0):
    return b3.extrude(b3.RegularPolygon(d * 0.8125, 6, major_radius=False),
                      5.3) + b3.Pos(0, 0, -boy / 2) * b3.Cylinder(d / 2, boy)


def test_bolt_nut_and_bolted_circle(tmp_path):
    parca = [_flans(n=6, d=8.4)]
    parca[0].label = 'flange'
    for i in range(6):
        a = math.pi * i / 3
        yer = b3.Pos(50 * math.cos(a), 50 * math.sin(a), 6)
        c = yer * _civata()
        c.label = f'bolt_{i + 1}'
        s = yer * b3.Pos(0, 0, -25) * (
            b3.extrude(b3.RegularPolygon(6.5, 6, major_radius=False), 6.8)
            - b3.Cylinder(4, 40))
        s.label = f'nut_{i + 1}'
        parca += [c, s]
    k = _oku(tmp_path, b3.Compound(label='kok', children=parca))
    e = k['inventory']
    assert (e['bolts'], e['nuts'], e['holes']) == (6, 6, 6)
    assert e['bolt_patterns'] == 1
    assert k['tree']['leaves'] == 13 and k['tree']['unnamed'] == 0
    assert k['tree']['families'] == 3


def test_polygon_written_arc_is_called_out(tmp_path):
    def kesit(n):
        return b3.make_face(b3.Polyline(*[
            (30 + 3 * math.cos(2 * math.pi * i / n), 0,
             3 * math.sin(2 * math.pi * i / n)) for i in range(n)],
            close=True))
    k = _oku(tmp_path, b3.revolve(kesit(24), axis=b3.Axis.Z))
    assert k['inventory']['faceted_arcs'] >= 1
    assert k['inventory']['seals'] == 1
    gercek = _oku(tmp_path, b3.Torus(30, 3))
    assert gercek['inventory']['faceted_arcs'] == 0
    assert gercek['inventory']['seals'] == 1


# --- birim, sürüm, ağaç -----------------------------------------------------
def _occ_yaz(sekil, yol, **ayar):
    """OCC yazıcısı: build123d'nin gizlediği birim ve sürüm ayarlarıyla."""
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    w = STEPControl_Writer()
    eski = {k: Interface_Static.CVal_s(k) for k in ayar}
    try:
        for k, v in ayar.items():
            assert Interface_Static.SetCVal_s(k, v)
        w.Model(True)
        w.Transfer(sekil.wrapped, STEPControl_AsIs)
        w.Write(str(yol))
    finally:
        for k, v in eski.items():
            Interface_Static.SetCVal_s(k, v)


def test_units_and_scale_suspect(tmp_path):
    s = _x(_flans())
    V = s.volume
    mm = tmp_path / 'mm.step'
    b3.export_step(s, str(mm))
    m = tmp_path / 'm.step'
    _occ_yaz(s, m, **{'write.step.unit': 'M'})
    a, b = sk.karne(str(mm), walls=False), sk.karne(str(m), walls=False)
    assert a['units']['length'] != b['units']['length']
    assert a['units']['is_mm'] and not b['units']['is_mm']
    for k in (a, b):
        assert k['status'] == 'ok' and k['flags'] == [] or \
            [q['code'] for q in k['flags']] == ['unnamed_parts']
        assert k['volume_mm3'] == pytest.approx(V, rel=1e-6)
    bozuk = tmp_path / 'bozuk.step'
    b3.export_step(s.scale(1e-3), str(bozuk))
    c = sk.karne(str(bozuk), walls=False)
    assert 'scale_suspect' in [q['code'] for q in c['flags']]


@pytest.mark.parametrize('sema,ad', [('AP203', 'AP203'), ('AP214IS', 'AP214'),
                                     ('AP242DIS', 'AP242')])
def test_ap_version(tmp_path, sema, ad):
    yol = tmp_path / 'a.step'
    _occ_yaz(b3.Box(20, 20, 20), yol, **{'write.step.schema': sema})
    assert sk.read_header(str(yol))['ap'] == ad


# --- geçerlilik -------------------------------------------------------------
def test_open_solid_is_reported():
    sk._load_ocp()
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid
    b = BRep_Builder()
    kabuk, kati = TopoDS_Shell(), TopoDS_Solid()
    b.MakeShell(kabuk)
    b.MakeSolid(kati)
    for f in b3.Box(10, 10, 10).faces()[:5]:
        b.Add(kabuk, f.wrapped)
    b.Add(kati, kabuk)
    assert not sk.is_closed(kati)
    assert sk.is_closed(b3.Box(10, 10, 10).solid().wrapped)


# --- imalat ölçüleri --------------------------------------------------------
def test_thinnest_wall_of_tube(tmp_path):
    pytest.importorskip('vtkmodules')
    k = _oku(tmp_path, _halka(12, 10, 50), duvar=True)
    assert k['parts'][0]['thinnest_wall_mm'] == pytest.approx(2.0, abs=0.05)


def test_wall_is_left_blank_with_a_reason_without_vtk(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'vtkmodules.vtkCommonCore', None)
    fb = _oku(tmp_path, _halka(12, 10, 50), duvar=True)['fabrication']
    assert fb['thinnest_walls'] == [] and 'not measured' in fb['wall_note']


def test_smallest_hole_and_plugging_warning(tmp_path):
    k = _oku(tmp_path, b3.Box(20, 20, 5) - b3.Cylinder(0.75, 5))
    fb = k['fabrication']
    assert fb['smallest_holes'][0]['mm'] == pytest.approx(1.5, abs=1e-3)
    assert fb['warnings'] == []
    k = _oku(tmp_path, b3.Box(20, 20, 5) - b3.Cylinder(0.22, 5))
    (u,) = k['fabrication']['warnings']
    assert u['code'] == 'hole_plugging' and 'SP-8089' in u['source']


def test_sharp_internal_corners(tmp_path):
    blok = b3.Box(40, 40, 20)
    cep = b3.Pos(0, 0, 5) * b3.Box(20, 20, 10)
    keskin = _oku(tmp_path, blok - cep)['fabrication']
    assert keskin['sharp_internal_milled'] == 8
    yuv = b3.fillet(cep.edges().filter_by(b3.Axis.Z), 3.0)
    yuvarlak = _oku(tmp_path, blok - yuv)['parts'][0]
    # Dikey köşeler yuvarlatıldı; dip kenarı (4 doğru + 4 yay) keskin kalır.
    assert yuvarlak['sharp_internal'] == {
        'turned': 4, 'milled': 4, 'milled_length_mm': pytest.approx(56.0)}
    assert len(yuvarlak['fillets']) == 4


# --- güvenlik ---------------------------------------------------------------
def test_bad_files_do_not_crash(tmp_path):
    bos = tmp_path / 'bos.step'
    bos.write_bytes(b'')
    metin = tmp_path / 'metin.step'
    metin.write_text('merhaba')
    bozuk = tmp_path / 'bozuk.step'
    bozuk.write_text("ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('AP242'));\n"
                     'ENDSEC;\nDATA;\n#1=CARTESIAN_POINT(((((;\n')
    for f in (bos, metin, bozuk, tmp_path / 'yok.step'):
        k = sk.karne(str(f), timeout_s=60)
        assert k['status'] == 'unreadable' and k['reason']
        assert 'Durum' in sk.to_markdown(k)


def test_size_and_time_caps(tmp_path):
    yol = tmp_path / 'a.step'
    b3.export_step(_kanalli(), str(yol))
    assert sk.karne(str(yol), max_mb=1e-4)['status'] == 'rejected_size'
    k = sk.karne(str(yol), timeout_s=0.05)
    assert k['status'] == 'timed_out'


def test_command_line_writes_both_outputs(tmp_path):
    yol = tmp_path / 'flans.step'
    b3.export_step(_x(_flans()), str(yol))
    p = subprocess.run([sys.executable, str(ARAC), str(yol), '--out',
                        str(tmp_path / 'cikti'), '--no-walls'],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    md = (tmp_path / 'cikti' / 'flans.karne.md').read_text(encoding='utf-8')
    assert '| Delik | 12 |' in md

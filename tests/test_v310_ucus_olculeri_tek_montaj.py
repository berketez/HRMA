"""Uçuşun okuduğu ölçüler, motoru tartan montajdan gelir (T22).

Ölçülen kusur (24 Ara 2026): motor gerçek yaylarla tartılmaya başlayınca
(119f31c2a) uçuşun ölçü işlevi kirişli kesitte kaldı. İki kuru kütle 8e-6
ayrışıyor, ``flight_vehicle.drawn_stations`` "bu başka bir motor" deyip
flanşlı çapı ve çizilen ağırlık merkezini atıyordu: 3 kN'lik hibrit adayı
245 mm yerine 136 mm görünüyordu.

Beklenti bağımsızdır: en geniş parça, planın kendi profillerinden burada
okunur; kütle, tartan işlevin (``drawn_motor_mass``) sayısıdır.
"""
import contextlib
import copy
import io

import pytest

from hrma.analysis import flight_vehicle as fv


@pytest.fixture(scope='module')
def motorlar():
    from hrma.app import app
    c = app.test_client()
    istek = {
        'hybrid': ('/calculate', dict(
            thrust=3000, burn_time=8, chamber_pressure=30, of_ratio=6,
            fuel_type='htpb', oxidizer_type='n2o', safety_factor=2.5,
            chamber_material='steel_304', calculate_trajectory=False,
            include_plots=False)),
        'solid': ('/calculate_solid', None)}
    from tests.support.kabul_sayfa_yukleri import SAYFA_YUKLERI
    out = {}
    for tur, (uc, g) in istek.items():
        with contextlib.redirect_stdout(io.StringIO()):
            r = c.post(uc, json=g or SAYFA_YUKLERI[tur])
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        y = r.get_json()
        out[tur] = y['motor'] if tur == 'hybrid' else y
    return out


def _en_genis_profil_mm(motor, tur):
    """Planın dönel parçalarının (itici hariç) en büyük çapı, elle."""
    from hrma.export.assembly_full import size_full_motor
    r = 0.0
    for p in size_full_motor(motor, tur)['parts']:
        g = p.get('geometry') or {}
        if p.get('drawn') is False or 'propellant' in str(p.get('class')) \
                or 'grain' in str(p.get('name')):
            continue
        for q in g.get('profile_rz_mm') or ():
            r = max(r, float(q[1]))
    return 2.0 * r


def _yayimsiz(motor, tur):
    """Ölçüleri yayımlamayan yanıt: uçuş montajı kendisi kurar (tasarım
    uzayının adayı, yakıt adı sonradan yazılan motor, eski kayıt)."""
    m = copy.deepcopy(motor)
    blok = (m['structural_analysis']['weight_analysis']['drawn_assembly']
            if tur == 'hybrid'
            else m['design_summary']['masses']['inert_breakdown'])
    for k in ('envelope_diameter_mm', 'aft_end_mm', 'propellant_cg_mm'):
        blok.pop(k, None)
    return m


@pytest.mark.parametrize('tur', ['hybrid', 'solid'])
def test_ucus_olculeri_tartilan_motorundur(motorlar, tur):
    from hrma.export.assembly_envelope import computed_stations
    from hrma.export.assembly_weights import drawn_motor_mass
    m = motorlar[tur]
    q, w = computed_stations(m, tur), drawn_motor_mass(m, tur)
    assert q['status'] == 'computed' and w['status'] == 'drawn'
    assert q['drawn_dry_mass_kg'] == pytest.approx(w['dry_mass_kg'], rel=1e-9)
    s = fv.drawn_stations(tur, _yayimsiz(m, tur), compute=True)
    assert s['status'] == 'computed', s.get('reason')
    en = _en_genis_profil_mm(m, tur)
    assert s['envelope_diameter_mm'] == pytest.approx(en, rel=1e-6)


def test_yayimlanmayan_olcu_araci_daraltmaz(motorlar):
    """Aynı motor, ölçüsü yanıtta olsa da olmasa da aynı araçtır."""
    m = motorlar['hybrid']
    a = fv.normalize('hybrid', m, assembly=True)
    b = fv.normalize('hybrid', _yayimsiz(m, 'hybrid'), assembly=True)
    assert b['engine_od_m'] == pytest.approx(a['engine_od_m'], rel=1e-9)
    ca = m['structural_analysis']['chamber_analysis']
    kasa_m = (ca['diameter'] + 2.0 * ca['wall_thickness_used_mm']) / 1e3
    assert b['engine_od_m'] > 1.2 * kasa_m      # flanş zarfın içinde
    ya, yb = (q['airframe_resolved']['mass_layout'] for q in (a, b))
    assert yb['dry_total_kg'] == pytest.approx(ya['dry_total_kg'], rel=1e-9)

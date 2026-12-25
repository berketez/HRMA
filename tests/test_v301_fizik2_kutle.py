"""V301/FİZİK-2 kalem 4 (CAD-2 DEVİR 2) — iki katmanlı cidarda kütle tek kaynak.

ÖLÇÜLEN KUSUR (docs/scofield/raw/OH/V301/fizik-2/k4_kutle_once.json, örnek
sıvı 5fa435893): kütle dökümü kamara 5,776 / lüle 3,542 kg ⟷ CAD 4,817 /
6,380 kg. Bağımsız ölçüm (çizilen iki katmanın kesik koni hacmi × yoğunluk,
yerel kaburga payı) CAD'in sayısını veriyor; motorun sayısı iki kaynaksız
çarpandan (1,20 birleşim payı, 0,60 lüle kalınlık oranı) sapıyordu.
Sonra (k4_kutle_sonra.json): kütle dökümü = Tasarım Özeti = uçuş aracı =
CAD; kaynak CAD'in tek işlevi.
"""
import contextlib
import copy
import io
import json
import math
import pathlib

import pytest

from hrma.export import cad_visualization as CV
from hrma.export.motor_geometry import normalise_export_geometry
from tests.support import kabul

KOK = pathlib.Path(__file__).resolve().parents[1]
H = {'Host': '127.0.0.1:8080'}


def _sessiz(fn, *a, **k):
    t = io.StringIO()
    with contextlib.redirect_stdout(t), contextlib.redirect_stderr(t):
        return fn(*a, **k)


@pytest.fixture(scope='module')
def client():
    from hrma.app import app
    app.config['TESTING'] = True
    with app.test_client() as c:
        yield c


@pytest.fixture(scope='module')
def sivi(client):
    r = _sessiz(client.post, '/calculate_liquid',
                json=kabul.sayfa_yuku('liquid'), headers=H)
    assert r.status_code == 200
    s = r.get_json()
    assert s['structural_analysis']['chamber_structure']['wall_model'] == \
        'two_layer_regenerative'
    return s


@pytest.fixture(scope='module')
def cad(sivi):
    out = _sessiz(CV.MotorCADDesigner().generate_3d_motor_assembly,
                  copy.deepcopy(sivi))
    return out['performance_summary']['mass_breakdown']


def _bagimsiz_lule(sivi):
    """Kâhin: lüle ceketinin dik ofset hacmi × yoğunluk, Pappus-Guldinus.

    SAYI/K13: katmanlar gaz konturuna DİK ölçülür (CAD'in çizdiği kesit);
    parça hacmi 2π·(r + s·cosθ)·Δs·ds, kanallar N·w·h·ds. Köşede ofset
    boyu Δθ·s kadar kısalır (iç bükeyde) ya da uzar: kama terimi. Ürünün
    eğrisi kübik, buradaki çoklu doğrudur: fark %0,5'in içinde."""
    md, _ = normalise_export_geometry(copy.deepcopy(sivi))
    geo = CV.two_layer_wall_cad_geometry(md)
    pts = CV.nozzle_wall_profile(md, unit='mm')['inner']
    t_l, h = geo['liner_mm'], geo['channel_mm']
    m = 0.0
    onceki = 0.0
    # Karar B28-1: HRMA'nın boyutlandırdığı kabuk tek kalınlık değildir; et
    # yarıçapla iner, haznenin dışında 3:1 eğimle tabana kapanır. Kural
    # burada yayımlanan üç sayıdan ELLE kurulur (``closeout_wall`` çağrılmaz).
    kabuk = next(k for k in sivi['structural_analysis']['chamber_structure'][
        'wall_layers'] if k['role'] == 'closeout')
    assert kabuk['thickness_rule'] == 'local_radius'
    t_ref, r_ref = kabuk['thickness_mm'], kabuk['inner_radius_mm']
    taban = kabuk['minimum_thickness_mm']

    def et(r_gaz):
        r = r_gaz + t_l + h
        return (min(t_ref, max(taban, t_ref * r / r_ref)) if r <= r_ref
                else max(min(t_ref, taban), t_ref - (r - r_ref) / 3.0))
    for (z0, r0), (z1, r1) in zip(pts[:-1], pts[1:]):
        dz = z1 - z0
        t_c = et((r0 + r1) / 2.0)
        aci = math.atan2(r1 - r0, dz)
        kose, onceki = aci - onceki, aci
        for a, b, rho, kab in ((0.0, t_l, geo['liner']['density'], False),
                               (t_l, t_l + h, geo['liner']['density'], True),
                               (t_l + h, t_l + h + t_c,
                                geo['closeout']['density'], False)):
            ds = math.hypot(dz, r1 - r0)
            v = (2.0 * math.pi * ((r0 + r1) / 2.0 + (a + b) / 2.0 * dz / ds)
                 * (b - a) * ds) * 1e-9
            kama = kose * (b * b - a * a) / 2.0
            v -= 2.0 * math.pi * (r0 * kama + math.cos(aci) * kose
                                  * (b ** 3 - a ** 3) / 3.0) * 1e-9
            if kab:
                v -= geo['n_channels'] * geo['channel_w_mm'] * (
                    h * ds - kama) * 1e-9
            m += v * rho
    return m


def test_dokum_cad_ile_ayni(sivi, cad):
    cm = sivi['component_sizing']['component_masses']
    assert cm['combustion_chamber'] == pytest.approx(cad['chamber_mass'],
                                                     rel=1e-12)
    assert cm['nozzle_assembly'] == pytest.approx(cad['nozzle_mass'],
                                                  rel=1e-12)
    kayit = sivi['component_sizing']['two_layer_mass_single_source']
    assert kayit['status'] == 'applied'
    assert '_estimate_component_mass' in kayit['source']


def test_lule_kutlesi_hacim_x_yogunluk(sivi):
    cm = sivi['component_sizing']['component_masses']
    assert cm['nozzle_assembly'] == pytest.approx(_bagimsiz_lule(sivi),
                                                  rel=5e-3)


def test_toplam_ozet_uc_ve_ucus_ayni_sayi(client, sivi):
    cm = sivi['component_sizing']['component_masses']
    # V306/SIVI-KÜTLE (M-SIVI-1): kumanda / aviyonik motor kuru kütlesinde
    # DEĞİL (eski sabit 15 kg kaynaksızdı); toplam beş bileşenin toplamıdır.
    assert 'controls_avionics' not in cm
    # V306/SIVI-MODEL kalem 4: boyutlanmamış enjektör plakası tartılmaz
    # (None, ``not_weighed``ta adıyla); toplam tartılan bileşenlerindir.
    parca = sum(cm[k] for k in ('combustion_chamber', 'nozzle_assembly',
                                'injector_assembly', 'turbopump_assembly',
                                'feed_system', 'gimbal_assembly',
                                'head_end_assembly')
                if cm[k] is not None)
    assert cm['total_dry_mass'] == pytest.approx(parca, rel=1e-12)
    assert sivi['design_summary']['masses']['engine_mass_kg'] == \
        cm['total_dry_mass']
    assert sivi['engine_mass_estimate'] == cm['total_dry_mass']
    g0 = 9.80665
    assert sivi['thrust_to_weight'] == pytest.approx(
        sivi['thrust'] / (cm['total_dry_mass'] * g0), rel=1e-9)
    assert sivi['design_summary']['masses']['thrust_to_weight'] == \
        sivi['thrust_to_weight']
    assert 'T/W=%.1f' % sivi['thrust_to_weight'] in \
        sivi['design_summary']['recommendation']
    fv = _sessiz(client.post, '/api/flight-vehicle', json={
        'motor_type': 'liquid', 'source': 'results', 'results': sivi})
    assert fv.status_code == 200, fv.get_data(as_text=True)[:300]
    j = fv.get_json()
    arac = j.get('vehicle') or j
    # V301/T-ÇAPA-D: örnek sıvı (ÖRNEK 5fa435893) artık yanma süresi taşıyor
    # (30 s); süreli sonuç tank kuru yapısını ve yüklenen − nominal (rezerv)
    # itici kütlesini yayımlar ve uçan atıl kütle bunları ekler
    # (flight_vehicle._liquid_inert_mass, P4B3-20; künyede adıyla). Bu
    # bekçinin konusu MOTOR kuru kütlesinin tek kaynak olması: atıl kütle =
    # total_dry_mass + yayımlanan tank yapısı + rezerv, künye motor kuru
    # kütlesini aynı sayıyla adlandırır.
    ss = sivi['propellant_tanks']['system_summary']
    rezerv = max(ss['total_propellant_mass']
                 - ss['total_propellant_mass_nominal'], 0.0)
    assert arac['engine_inert_mass'] == pytest.approx(
        cm['total_dry_mass'] + ss['total_tank_mass'] + rezerv, rel=1e-12)
    assert ('engine dry mass %.3f kg' % cm['total_dry_mass']) in \
        arac['engine_inert_mass_note']


def test_cizilemezse_eski_model_beyanla(sivi, monkeypatch):
    """Çizilen geometri çözülemezse sayı uydurulmaz: eski model + beyan."""
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine

    def _bozuk(_md):
        raise ValueError('test')
    monkeypatch.setattr(CV, 'two_layer_wall_cad_geometry', _bozuk)
    s = copy.deepcopy(sivi)
    onceki = copy.deepcopy(s['component_sizing']['component_masses'])
    s['component_sizing'].pop('two_layer_mass_single_source')
    motor = LiquidRocketEngine.__new__(LiquidRocketEngine)
    motor.F = s['thrust']
    motor._iki_katmanli_kutle_tek_kaynak(s)
    kayit = s['component_sizing']['two_layer_mass_single_source']
    assert kayit['status'] == 'NOT_APPLIED'
    assert 'ValueError' in kayit['reason']
    assert s['component_sizing']['component_masses'] == onceki

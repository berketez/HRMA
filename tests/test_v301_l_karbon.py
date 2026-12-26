"""LOX/RP-1 kurum (karbon) birikimi bekçileri: direnç hiçbir sayıya girmez.

V301/L-KARBON (26 Eki 2026) SP-125 Şekil 4-25 direncini gaz tarafına ekliyordu;
bu dosya da kitabın örnek tasarımının akısını (4,9-7,35 MW/m²) kilitliyordu.
NASA TP-2862'nin KURUMLU cidarda ölçtüğü akı bunun 5-15 katıdır. 3.1.0'da
direnç kalktı (Z1, 26 Ara 2026) ve beklentiler ölçümden kurulur.

(a) Beyan tek işlevden (``carbon_deposit_statement``); ``applied`` hep False;
    itici bağlamı hiçbir sayıyı değiştirmez (bit-aynı).
(b) Marşın boğaz akısı TP-2862 ölçümünün Bartz saçılımı (±%25) içinde:
    tests/test_v310_zorlama_z1.py; burada direncin tavanının ölçümle
    çeliştiği gösterilir.
(c) Bartz denetiminin kilidi: HRMA Bartz'ı SP-125 A-1 köşeli parantezini
    %1,5 içinde yeniden üretir.
(d) Seri devre kurumsuz kapanır.
"""

import contextlib
import io
import json
import pathlib
import warnings

import pytest

KOK = pathlib.Path(__file__).resolve().parent.parent

# Birim dönüşümü (kaynak sayılarının kendisi değil, birim tanımları).
IN = 0.0254
BTU = 1055.05585262
R2K = 5.0 / 9.0
H_US = BTU / (IN ** 2 * R2K)        # 1 Btu/(in² s °F) -> W/(m² K)


def _sessiz(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return fn(*a, **k)


def _rp1(**over):
    """Doğrudan RP-1 marşı (örnek sıvı motor ölçeği, CuCrZr)."""
    from hrma.analysis.regen_cooling import RegenCooling
    kw = dict(chamber_pressure=70e5, chamber_temperature=3500.0, gamma=1.2,
              molecular_weight=22.0, throat_diameter=0.055,
              expansion_ratio=12.0, coolant='rp1', coolant_mdot=2.8,
              coolant_inlet_temp=300.0, coolant_inlet_pressure=80e5,
              n_channels=38, channel_width=3.0e-3, channel_height=2.0e-3,
              wall_thickness=1.0e-3, wall_material='cucrzr', n_stations=40)
    kw.update(over)
    return RegenCooling(**kw)


LOX_RP1_BAGLAMI = {'oxidizer': 'lox', 'fuel': 'rp1', 'mixture_ratio': 2.3}


def _ornek_yuk(**ek):
    alan = json.loads((KOK / 'examples' / 'Example Liquid LOX-RP1 25kN.hrma')
                      .read_text(encoding='utf-8'))['inputs']['fields']
    yuk = dict(alan)
    yuk.update(ek)
    return yuk


# ---------------------------------------------------------------------------
# (a) beyan ve etkisizlik
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('ox,fu,durum', [
    ('lox', 'rp1', 'not_credited'),
    ('LOX', 'RP-1', 'not_credited'),
    ('lox', 'methane', 'not_applicable'),
    ('lox', 'lh2', 'not_applicable'),
    ('n2o4', 'rp1', 'not_applicable'),
    (None, None, 'not_evaluated'),
])
def test_a_beyan(ox, fu, durum):
    from hrma.analysis.regen_cooling import carbon_deposit_statement
    z = carbon_deposit_statement(ox, fu)
    assert z['status'] == durum
    assert z['applied'] is False
    assert z['reason'] and z['basis']
    # Kurumlu akı ya da cidar "tahmin" diye bile yayımlanmaz.
    assert not {'display', 'verdict', 'band'} & set(z)
    assert ('measurement' in z) is (durum == 'not_credited')


def test_a_itici_baglami_hicbir_sayiyi_degistirmez():
    for ek in (dict(), dict(chamber_pressure=30e5),
               dict(chamber_pressure=150e5), dict(expansion_ratio=25.0)):
        a = _rp1(**ek).solve()
        b = _rp1(motor_data={'carbon_deposit_context': LOX_RP1_BAGLAMI},
                 **ek).solve()
        for k in ('T_wall_hot_K', 'T_wall_cold_K', 'T_coolant_K', 'q_MW_m2',
                  'h_gas_W_m2K', 'P_coolant_bar'):
            assert a[k] == b[k], (ek, k)
        assert a['summary']['warnings'] == b['summary']['warnings']
        assert not [w for w in b['summary']['warnings']
                    if 'DEPOSIT:' in w or 'DEPOSIT ESTIMATE' in w]


def test_a_motorda_direnc_izi_kalmadi():
    """Kaldırılan işlev, dizi ve uyarı kodları kaynakta ve sözlüklerde yok."""
    adlar = ('carbon_deposit_resistance', 'T_wall_hot_no_deposit_K',
             'warn.liquid.carbon_deposit_estimate',
             'warn.liquid.deposit_spall_above_melting',
             'warn.liquid.deposit_spall_margin_small',
             'warn.liquid.channel_spalled_wall_short',
             'warn.liquid.spalled_margin_below_gas_uncertainty',
             'spalled_wall_K', 'spalled_above_')
    for uzanti in ('*.py', '*.js', '*.html'):
        for yol in (KOK / 'hrma').rglob(uzanti):
            metin = yol.read_text(encoding='utf-8', errors='replace')
            for ad in adlar:
                assert ad not in metin, (ad, yol.relative_to(KOK))


# ---------------------------------------------------------------------------
# (b) SP-125 direncinin tavanı ölçümle çelişir
# ---------------------------------------------------------------------------
def test_b_sp125_direncinin_tavani_olculenin_altinda():
    """Boğazda R_d = 1125 in²·s·°F/Btu (SP-125 Örnek 4-3) tek başına akıyı
    (T_aw - T_w)/R_d ile sınırlar. TP-2862'nin kurumlu cidarda ölçtüğü en
    küçük akı bile bunun beş katıdır."""
    from hrma.analysis.regen_cooling import CARBON_DEPOSIT_MEASUREMENT as M
    tavan = (3400.0 - 700.0) * 1125.0 ** -1 * H_US / 1e6
    assert tavan == pytest.approx(M['not_used_flux_ceiling_MW_m2'], rel=0.05)
    for n in M['points']:
        assert n['throat_heat_flux_MW_m2'] > 5.0 * tavan, n
    # Raporun kendi cümlesi: 39,6 Btu/in²s (8,87 MPa, O/F 2,55).
    tasinan = [n for n in M['points'] if n['kind'] == 'projected']
    assert len(tasinan) == 1
    assert tasinan[0]['throat_heat_flux_MW_m2'] == pytest.approx(
        39.6 * BTU / IN ** 2 / 1e6, rel=0.015)


# ---------------------------------------------------------------------------
# (c) Bartz denetiminin kilidi
# ---------------------------------------------------------------------------
def test_c_bartz_sp125_a1_koseli_parantezi_yeniden_uretir():
    from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer
    lb = 0.45359237
    hta = HeatTransferAnalyzer.__new__(HeatTransferAnalyzer)
    gaz = {'gas_viscosity': 4.18e-6 * lb / IN,
           'gas_cp': 0.485 * BTU / lb / R2K, 'prandtl': 0.816,
           'gamma': 1.222}
    tc = 6140.0 * R2K
    h = hta._bartz_coefficient(24.9 * IN, 1000.0 * 6894.757293168,
                               5660.0 * 0.3048, gaz, tc, 0.8 * tc,
                               11.71 / 24.9)
    m2 = 1.0 + 0.222 / 2.0
    sigma = 1.0 / ((0.5 * 0.8 * m2 + 0.5) ** 0.68 * m2 ** 0.12)
    # SP-125 Şekil 4-24 okuması sigma = 1,0 (T_wg/T_c 0,8); formül 1,027.
    assert sigma == pytest.approx(1.0, rel=0.03)
    assert (h / sigma) / (0.0027 * H_US) == pytest.approx(1.0, rel=0.015)


# ---------------------------------------------------------------------------
# (d) seri devre
# ---------------------------------------------------------------------------
def test_d_seri_devre_kurumsuz_kapanir():
    r = _rp1(motor_data={'carbon_deposit_context': LOX_RP1_BAGLAMI}).solve()
    for i in range(r['n_stations']):
        q = r['q_MW_m2'][i] * 1e6
        assert r['T_wall_hot_K'][i] == pytest.approx(
            r['T_recovery_K'][i] - q / r['h_gas_W_m2K'][i], rel=1e-9)


def test_d_urun_toplu_zincir_ve_mars_ayni_beyani_tasir():
    from hrma.app import app
    with app.test_client() as c:
        r = _sessiz(c.post, '/calculate_liquid', json=_ornek_yuk(),
                    headers={'Host': '127.0.0.1:8080'})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    y = r.get_json()
    cs, sm = y['cooling_system'], y['thermal_protection']['station_march']
    assert cs['carbon_deposit'] == sm['carbon_deposit']
    assert cs['carbon_deposit']['status'] == 'not_credited'
    assert cs['gas_side_conductance_throat'] == cs['bartz_coefficient']
    assert set(cs['channel_selection']['targets']) >= {
        'hot_wall_K', 'coolant_wall_K', 'liner_safety_factor'}
    assert not [w for w in y['input_warnings'] if 'deposit' in w['code']]

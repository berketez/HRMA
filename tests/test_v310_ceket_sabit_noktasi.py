"""3.1.0 T2 — ceket girişi ⟷ ceket düşümü sabit noktası kapanmadan motor reddedilmez.

Metan 25 kN / 50 bar motorda (film %5) kanal derinliği turdan tura 7,65 ve
10 mm arasında gidip geliyordu: başlangıç derinliğinde (2 mm) marş kritik
basıncın iki yanına düşüyor, boyutlandırma iki ayrı yoldan gidiyor ve ΔP
0,94 ⟷ 0,51 bar atlıyordu. 30 tur sonunda motor 400 ile geri çevriliyordu
(ölçüm: docs/scofield/raw/OH/V310/kirmizi-sivi-arayuz/olcum/metan_iz.txt).

Burada marşın yerine elle çözülebilen bir devre konur; ürünün sabit noktası
gerçektir. ΔP(h) = K/h², v(h) = V/h (dikdörtgen kanalda sürtünme ve hız).
"""
import pytest

from hrma.engines import liquid_rocket_engine as lre

ZINCIR_BAR = 70.88          # P_c + hat + enjektör: 50 + 0,88 + 20
K_BAR_MM2 = 0.94 * 7.65 ** 2    # ölçülen (7,65 mm, 0,94 bar) noktası
V_MM = 35.0 * 7.65              # ölçülen (7,65 mm, 35 m/s) noktası


def _marsla(h_m):
    h = h_m * 1e3
    return {'summary': {'total_pressure_drop_bar': K_BAR_MM2 / h ** 2,
                        'max_coolant_velocity_m_s': V_MM / h}}


def _motor(boyutla):
    m = lre.LiquidRocketEngine.__new__(lre.LiquidRocketEngine)
    m.engine_cycle, m.fuel_type = 'gas_generator', 'methane'
    m._jacket_source_node_user_bar = lambda: (None, None)
    m._fuel_circuit_base_bar = lambda: (ZINCIR_BAR, {})
    m._coolant_velocity_target_ms = lambda: 40.0
    m.sabit_cagri = []

    def boyut(_q, _n, _w, _h):
        h = boyutla(m._sc_inlet_iterate)
        return _marsla(h), h, 'KUNYE'

    def coz(_q, _n, _w, h):
        m.sabit_cagri.append(h)
        return _marsla(h)
    m._size_supercritical_regen, m._solve_supercritical_regen = boyut, coz
    return m


def _kos(m):
    return m._size_supercritical_regen_at_inlet(2.2, 47, 3e-3, 2e-3, 3.8)


def test_derinlik_gidip_gelince_en_sig_uygun_derinlik_tutulur():
    # Giriş 71,6 barın üstündeyken 10 mm, altındayken 7,65 mm: sabit nokta yok.
    m = _motor(lambda p: 10e-3 if p > 71.6 else 7.65e-3)
    mars, h, kunye = _kos(m)
    assert h == 7.65e-3 and set(m.sabit_cagri) == {7.65e-3}
    k = mars['inlet_pressure_fixed_point']
    assert k['converged'] is True and k['held_channel_height_mm'] == \
        pytest.approx(7.65)
    # Elle: P_giriş = zincir + K/h² (h sabitken ΔP girişe bağlı değil).
    assert k['history'][-1]['inlet_bar'] == pytest.approx(
        ZINCIR_BAR + 0.94, rel=1e-6)
    assert mars['summary']['total_pressure_drop_bar'] == pytest.approx(0.94)
    assert kunye.startswith('KUNYE; the sized depth alternated between '
                            '7.65 and 10.00 mm')


def test_kapanan_motorda_ek_yol_hic_kosmaz():
    m = _motor(lambda p: 7.65e-3)
    mars, h, kunye = _kos(m)
    assert (h, kunye, m.sabit_cagri) == (7.65e-3, 'KUNYE', [])
    k = mars['inlet_pressure_fixed_point']
    assert 'held_channel_height_mm' not in k
    assert k['max_iterations'] == lre.JACKET_INLET_FIXED_POINT_MAX_ITER


def test_hedefi_tutan_derinlik_yoksa_yine_adiyla_reddedilir():
    """v = 267,75/h: 5 ve 6 mm'de hız 40 m/s hedefinin üstünde."""
    from hrma.analysis.regen_cooling import CoolantCircuitNotSolved
    m = _motor(lambda p: 6e-3 if p > 72.7 else 5e-3)
    with pytest.raises(CoolantCircuitNotSolved) as ret:
        _kos(m)
    assert ret.value.code == 'jacket_inlet_not_converged'
    assert m.sabit_cagri == []

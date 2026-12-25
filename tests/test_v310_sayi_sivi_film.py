"""V310 / SAYI-SIVI A33 — film varken emniyet hükmü bandın sıcak ucuyla.

Film verimi çözülmez (SP-125 bandı 0,25–0,70). Hüküm 0,25'lik marşın
cidarıyla verilir; 0,5'lik anma değeri yalnız gösterilir (K8 kuralı).
Bağımsız koşu: yayımlanan marş girdileriyle ``RegenCooling`` doğrudan.
"""

import copy

import pytest

from hrma.analysis.regen_cooling import RegenCooling
from tests.test_v310_sayi_sivi_k7 import _yanit


def _sicak_uc(d, verim=0.25):
    mi = copy.deepcopy(d['thermal_protection']['station_march'][
        'march_inputs'])
    mi['motor_data']['film_coolant']['efficiency'] = verim
    return RegenCooling(**mi).solve()


@pytest.fixture(scope='module')
def filmli():
    return _yanit(film_cooling_percent=5)


def test_hukum_sicak_ucun_marsi_gosterilen_nominal(filmli):
    cs, uc = filmli['cooling_system'], _sicak_uc(filmli)
    assert cs['wall_temperature_solved_K'] == pytest.approx(
        uc['summary']['max_wall_hot_K'], abs=0.01)
    assert cs['wall_temperature_solved_cold_K'] == pytest.approx(
        uc['summary']['max_wall_cold_K'], abs=0.01)
    assert cs['wall_temperature_display_K'] == pytest.approx(
        _sicak_uc(filmli, 0.5)['summary']['max_wall_hot_K'], abs=0.01)
    assert cs['wall_temperature_display_K'] < cs['wall_temperature_solved_K']
    assert cs['wall_temperature_display_label'] == 'film_nominal_efficiency'
    assert cs['wall_temperature_verdict_basis'] == 'film_band_hot_end'
    band = filmli['thermal_protection']['station_march']['film_cooling'][
        'peak_hot_wall_band_K']
    assert band[1] == pytest.approx(cs['wall_temperature_solved_K'], abs=0.01)


def test_astar_hukmu_de_sicak_uctan(filmli):
    a = filmli['structural_analysis']['chamber_structure']['wall_layers'][0]
    assert a['max_temperature_K'] == pytest.approx(
        filmli['cooling_system']['wall_temperature_solved_K'], abs=0.01)
    assert 'hot end' in a['temperature_source']


def test_hedef_iki_ucun_arasindaysa_asildi_der():
    # Aynı motor, sıcaklık hedefi verilmemiş hâli.
    cs = _yanit(film_cooling_percent=5,
                coolant_velocity_target=40)['cooling_system']
    hedef = 0.5 * (cs['wall_temperature_display_K']
                   + cs['wall_temperature_solved_K'])
    # SAYI/H1 (4c9f12313): kanal artık cidar sınırına göre seçilir; daha sıkı
    # hedef verilince program kanalı değiştirip hedefi tutturuyor (578 → 561 K)
    # ve hedef iki ucun arasında kalmıyor. Burada sınanan hüküm kuralıdır:
    # kullanıcının hız hedefi kanalı iki koşuda da sabit tutar.
    d = _yanit(film_cooling_percent=5, max_wall_temp=hedef,
               coolant_velocity_target=40)
    y = d['cooling_system']
    assert y['wall_temperature_display_K'] < hedef < y[
        'wall_temperature_solved_K']
    assert y['wall_temperature_solved_K'] == pytest.approx(
        cs['wall_temperature_solved_K'], abs=0.01)
    assert y['wall_temperature_limit_status'] == 'EXCEEDED'
    u = [w for w in d['input_warnings']
         if w['code'] == 'warn.liquid.film_verdict_hot_end']
    assert len(u) == 1 and u[0]['params']['verdict_K'] == pytest.approx(
        y['wall_temperature_solved_K'], abs=0.06)


def test_metan_marsinda_da_yalniz_sicak_uc_asarsa_uyarir():
    """Süperkritik marşın kendi uyarısı anma verimiyledir (sessiz kalmaz)."""
    ek = dict(fuel_type='methane', mixture_ratio=3.2, film_cooling_percent=5)
    cs = _yanit(**ek)['cooling_system']
    a, b = cs['wall_temperature_display_K'], cs['wall_temperature_solved_K']
    assert b > a + 5.0
    d = _yanit(max_wall_temp=0.5 * (a + b), **ek)
    u = [w for w in d['input_warnings']
         if w['code'] == 'warn.liquid.wall_temp_limit_exceeded']
    assert len(u) == 1
    assert u[0]['params']['solved_K'] == pytest.approx(b, abs=0.06)


def test_yalniz_film_ve_dump_ayni_kural():
    d = _yanit(cooling_type='film_cooling', film_cooling_percent=10)
    cs = d['cooling_system']
    bant = cs['film_cooling']['wall_solution']['peak_wall_temperature_band_k']
    assert cs['wall_temperature_solved_K'] == pytest.approx(bant[1], abs=1e-6)
    assert cs['wall_temperature_display_K'] < bant[1]
    d = _yanit(cooling_type='dump_cooling', dump_coolant_percent=30,
               film_cooling_percent=5)
    cs = d['cooling_system']
    assert cs['wall_temperature_display_K'] == pytest.approx(
        cs['dump_cooling']['peak_wall_temperature_k'], abs=0.01)
    assert cs['wall_temperature_solved_K'] > cs[
        'wall_temperature_display_K'] + 10.0


def test_sicak_uc_kapanmazsa_hukum_yok(monkeypatch):
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    monkeypatch.setattr(LiquidRocketEngine, '_film_hot_end_march',
                        lambda self, mi: False if (
                            (mi or {}).get('motor_data') or {}).get(
                                'film_coolant') else None)
    d = _yanit(film_cooling_percent=5)
    cs = d['cooling_system']
    assert cs['wall_temperature_solved_K'] is None
    assert cs['wall_temperature_limit_status'] == 'NOT_EVALUATED'
    assert 'hot end of the film-cooling band' in cs[
        'wall_temperature_not_solved_reason']
    a = d['structural_analysis']['chamber_structure']['wall_layers'][0]
    assert a['verdict'] == 'withheld' and a['safety_factor'] is None


def test_filmsiz_motorda_alanlar_eskisi_gibi():
    cs = _yanit()['cooling_system']
    assert cs['wall_temperature_display_label'] == 'measured_range'
    assert 'wall_temperature_verdict_basis_text' not in cs

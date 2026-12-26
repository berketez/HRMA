"""V310 / UZAY-ONARIM bekçileri — eski kurum çizelgesinin kenarlarında sıçrama yok.

22 Ara 2026 uzay denemesi: LOX/RP-1 motorda genişleme 14,7 → 14,9'da tepe
cidar 668 → 831 K, oda basıncı 42 → 40 bar'da 667 → 1353 K sıçrıyordu
(çizelgenin bittiği yer, fizik değil). O gün gösterilen ve hükme giren cidar
ayrılmıştı. 26 Ara 2026 (Z1): kurum direnci hiçbir sayıya girmez, tek marş ve
tek cidar vardır; sıçrama kökünden kalkar. Kilitlenen davranış: eski beş
kenarın iki yanında akı ve cidar, girdideki farkın verdiğinden çok değişmez.
"""

import pytest

from hrma.analysis import regen_cooling as R

BAGLAM = {'oxidizer': 'lox', 'fuel': 'rp1', 'mixture_ratio': 2.2}


def _mars(baglam=True, mr=2.2, coolant='rp1', **over):
    kw = dict(chamber_pressure=60e5, chamber_temperature=3400.0, gamma=1.2,
              molecular_weight=22.0, throat_diameter=0.055,
              expansion_ratio=12.0, coolant=coolant, coolant_mdot=2.8,
              coolant_inlet_temp=300.0, coolant_inlet_pressure=80e5,
              n_channels=38, channel_width=3.0e-3, channel_height=2.0e-3,
              wall_thickness=1.0e-3, wall_material='cucrzr', n_stations=40)
    kw.update(over)
    if baglam:
        kw['motor_data'] = {
            'carbon_deposit_context': dict(BAGLAM, mixture_ratio=mr)}
    return R.RegenCooling(**kw).solve()


#: (kenarın hemen içi, hemen dışı): genişleme 14,8, oda basıncı 41 ve 138
#: bar, O/F 1,77 ve 3,32 (kaldırılan direncin zarfı).
KENARLAR = [
    (dict(expansion_ratio=14.7), dict(expansion_ratio=14.9)),
    (dict(chamber_pressure=41.1e5), dict(chamber_pressure=40.9e5)),
    (dict(chamber_pressure=137.5e5), dict(chamber_pressure=138.5e5)),
    (dict(mr=1.78), dict(mr=1.76)),
    (dict(mr=3.31), dict(mr=3.33)),
]


@pytest.mark.parametrize('ic,dis', KENARLAR)
def test_kenarda_sicrama_yok(ic, dis):
    a, b = _mars(**ic)['summary'], _mars(**dis)['summary']
    # Bartz: q ~ P_c^0,8; bu adımlarda girdi en çok %0,73 değişir.
    assert b['peak_heat_flux_MW_m2'] == pytest.approx(
        a['peak_heat_flux_MW_m2'], rel=0.01)
    assert b['max_wall_hot_K'] == pytest.approx(a['max_wall_hot_K'], abs=6.0)
    assert b['coolant_exit_temp_K'] == pytest.approx(
        a['coolant_exit_temp_K'], abs=3.0)


def test_basinc_artinca_aki_ve_cidar_artar():
    """Eski model basınç arttıkça cidarı soğutuyordu; fizik tersidir."""
    s = [_mars(chamber_pressure=p * 1e5)['summary']
         for p in (30, 40, 42, 60, 100, 137, 139)]
    for a, b in zip(s, s[1:]):
        assert b['peak_heat_flux_MW_m2'] > a['peak_heat_flux_MW_m2']
        assert b['max_wall_hot_K'] > a['max_wall_hot_K']


def test_tek_cidar_yayimlanir():
    for ek in (dict(), dict(chamber_pressure=30e5), dict(mr=3.5)):
        r = _mars(**ek)
        cd = r['carbon_deposit']
        assert cd['status'] == 'not_credited' and cd['applied'] is False
        assert r['summary']['max_wall_hot_K'] == max(r['T_wall_hot_K'])
        assert not {'display', 'verdict', 'band', 'warnings'} & set(cd)


def test_baglamsiz_ve_baska_itici():
    b = _mars(baglam=False)['carbon_deposit']
    assert b['status'] == 'not_evaluated' and 'measurement' not in b
    m = R.carbon_deposit_statement('lox', 'methane')
    assert m['status'] == 'not_applicable' and 'measurement' not in m

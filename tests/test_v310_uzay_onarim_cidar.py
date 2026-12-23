"""V310 / UZAY-ONARIM bekçileri — kurum tabakası ölçüm aralığının kenarı.

22 Ara 2026 uzay denemesi: LOX/RP-1 motorda genişleme 14,7 → 14,9'da tepe
cidar 668 → 831 K, oda basıncı 42 → 40 bar'da 667 → 1353 K sıçrıyordu
(çizelgenin bittiği yer, fizik değil). Kilitlenen davranış:

(a) GÖSTERİLEN cidar kenarda sürekli ve ölçüm aralığı dışında "tahmin";
(b) HÜKME giren cidar aralığın dışında birikimsiz uçtur, eski sayıdan düşük
    olamaz ve yanıt bunu adıyla yazar;
(c) aralığın içinde ve LOX/RP-1 dışında hiçbir sayı değişmez.
Kanıt: docs/scofield/raw/OH/V310/uzay-onarim/.
"""

import math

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


#: (kenarın hemen içi, hemen dışı, dışarıda kalan büyüklük)
KENARLAR = [
    (dict(expansion_ratio=14.7), dict(expansion_ratio=14.9),
     'expansion_area_ratio'),
    (dict(chamber_pressure=41.1e5), dict(chamber_pressure=40.9e5),
     'chamber_pressure_pa'),
    (dict(chamber_pressure=137.5e5), dict(chamber_pressure=138.5e5),
     'chamber_pressure_pa'),
    (dict(mr=1.78), dict(mr=1.76), 'mixture_ratio'),
    (dict(mr=3.31), dict(mr=3.33), 'mixture_ratio'),
]


@pytest.mark.parametrize('ic,dis,ad', KENARLAR)
def test_a_gosterilen_cidar_kenarda_surekli(ic, dis, ad):
    a, b = _mars(**ic)['carbon_deposit'], _mars(**dis)['carbon_deposit']
    assert a['display']['label'] == R.CARBON_DEPOSIT_LABEL_MEASURED
    assert b['display']['label'] == R.CARBON_DEPOSIT_LABEL_ESTIMATE
    assert b['display']['peak_wall_hot_K'] == pytest.approx(
        a['display']['peak_wall_hot_K'], abs=5.0)
    assert [k['quantity'] for k in b['outside_measured_range']] == [ad]


@pytest.mark.parametrize('ic,dis,ad', KENARLAR)
def test_b_hukum_disarida_birikimsiz_uctan(ic, dis, ad):
    r = _mars(**dis)
    cd = r['carbon_deposit']
    v = cd['verdict']
    # Hükme giren sayı summary'nin (motorun okuduğu) sayısıyla AYNI.
    assert v['peak_wall_hot_K'] == r['summary']['max_wall_hot_K']
    assert v['peak_wall_hot_K'] == max(r['T_wall_hot_K'])
    assert v['basis_code'] in (R.CARBON_DEPOSIT_VERDICT_NO_DEPOSIT,
                               R.CARBON_DEPOSIT_VERDICT_NO_DEPOSIT_BEYOND)
    assert 'WITHOUT any deposit' in v['basis']
    # Tahmin hükmün altındadır ve hükme girmez (yanlış güven yok).
    assert v['peak_wall_hot_K'] > cd['display']['peak_wall_hot_K'] + 50.0
    alt, ust = cd['display']['band_K']
    assert alt == cd['display']['peak_wall_hot_K']
    assert ust >= v['peak_wall_hot_K']
    # İçeride hüküm birikimli cidardandır.
    ic_cd = _mars(**ic)['carbon_deposit']
    assert ic_cd['verdict']['basis_code'] == \
        R.CARBON_DEPOSIT_VERDICT_WITH_DEPOSIT


def test_b_zarf_disinda_hukum_birikimsiz_marsla_bit_ayni():
    """Pc ve O/F dışında hükme giren diziler bağlamsız marşınkiyle aynıdır."""
    for ek in (dict(chamber_pressure=30e5), dict(mr=3.5)):
        a = _mars(**ek)
        b = _mars(baglam=False,
                  **{k: v for k, v in ek.items() if k != 'mr'})
        for k in ('T_wall_hot_K', 'T_wall_cold_K', 'T_coolant_K', 'q_MW_m2'):
            assert a[k] == b[k], (ek, k)


@pytest.mark.parametrize('dis', [k[1] for k in KENARLAR])
def test_b_adli_uyari_iki_sayiyi_da_yazar(dis):
    r = _mars(**dis)
    cd = r['carbon_deposit']
    u = cd['warnings'][0]
    assert u['code'] == R.CARBON_DEPOSIT_ESTIMATE_WARNING_CODE
    assert u['severity'] == 'warning'
    assert u['params']['estimate_K'] == round(
        cd['display']['peak_wall_hot_K'], 1)
    assert u['params']['verdict_K'] == round(
        cd['verdict']['peak_wall_hot_K'], 1)
    assert u['fallback'] in r['summary']['warnings']


def test_b_dokulme_erime_uyarisi_kenarda_kaybolmaz():
    """İçeride 'dökülürse erir' kritik uyarısı varsa hemen dışında da var."""
    ON = 'CRITICAL: where the carbon deposit spalls'
    for ic, dis in ((dict(mr=1.78), dict(mr=1.76)),
                    (dict(chamber_pressure=137.5e5),
                     dict(chamber_pressure=138.5e5))):
        for ek in (ic, dis):
            r = _mars(**ek)
            assert r['carbon_deposit']['spalled_above_melting'] is True
            assert [w for w in r['summary']['warnings']
                    if w.startswith(ON)], ek


def test_b_sekil_disi_istasyon_birikime_mal_edilmez():
    """'with the deposit' cümlesi birikimsiz istasyonun tepesini yazmaz."""
    r = _mars(expansion_ratio=20.0)
    rd = r['carbon_deposit_resistance_m2K_W']
    depozitli = max(t for t, x in zip(r['T_wall_hot_K'], rd) if x > 0.0)
    assert depozitli < max(r['T_wall_hot_K'])
    c = [w for w in r['summary']['warnings']
         if w.startswith('CARBON DEPOSIT: LOX/RP-1')][0]
    assert f'Peak hot wall {depozitli:.0f} K with the deposit' in c


def test_c_aralik_icinde_tek_yeni_sey_iki_blok():
    r = _mars()
    cd = r['carbon_deposit']
    assert cd['status'] == 'applied'
    assert cd['display']['peak_wall_hot_K'] == cd['verdict'][
        'peak_wall_hot_K'] == r['summary']['max_wall_hot_K']
    assert 'outside_measured_range' not in cd and 'warnings' not in cd
    assert not [w for w in r['summary']['warnings'] if 'ESTIMATE' in w]


def test_c_baglamsiz_ve_baska_itici_dokunulmaz():
    b = _mars(baglam=False)['carbon_deposit']
    assert set(b) == {'status', 'applied', 'reason', 'basis'}
    kw = dict(chamber_pressure=60e5, chamber_temperature=3400.0, gamma=1.2,
              molecular_weight=22.0, throat_diameter=0.055,
              expansion_ratio=20.0, coolant='water', coolant_mdot=6.0,
              coolant_inlet_temp=300.0, coolant_inlet_pressure=80e5,
              n_channels=38, channel_width=3.0e-3, channel_height=2.0e-3,
              wall_thickness=1.0e-3, wall_material='cucrzr', n_stations=40)
    m = R.RegenCooling(motor_data={'carbon_deposit_context': {
        'oxidizer': 'lox', 'fuel': 'methane', 'mixture_ratio': 3.2}},
        **kw).solve()['carbon_deposit']
    assert m['status'] == 'not_applicable'
    assert 'display' not in m and 'verdict' not in m


def test_c_direnc_islevi_varsayilani_degismedi():
    assert R.carbon_deposit_resistance(25.0, True) is None
    kenar = R.carbon_deposit_resistance(14.8, True)
    assert R.carbon_deposit_resistance(25.0, True, hold_edge=True) == kenar
    assert kenar / R.CARBON_DEPOSIT_RD_US_TO_SI == pytest.approx(2070.0)
    assert R.carbon_deposit_outside_range(2.2, 60e5, 12.0) == []
    k = R.carbon_deposit_outside_range(2.2, 20.5e5, 29.6)
    assert [x['quantity'] for x in k] == ['chamber_pressure_pa',
                                          'expansion_area_ratio']
    assert k[0]['ratio'] == pytest.approx(0.5)
    assert k[1]['ratio'] == pytest.approx(2.0)


def test_c_karisim_orani_yoksa_tahmin_yok():
    """O/F bilinmiyorsa kenar tanımsızdır: tahmin uydurulmaz."""
    r = R.RegenCooling(
        chamber_pressure=60e5, chamber_temperature=3400.0, gamma=1.2,
        molecular_weight=22.0, throat_diameter=0.055, expansion_ratio=12.0,
        coolant='rp1', coolant_mdot=2.8, coolant_inlet_temp=300.0,
        coolant_inlet_pressure=80e5, n_channels=38, channel_width=3e-3,
        channel_height=2e-3, wall_thickness=1e-3, wall_material='cucrzr',
        n_stations=20, motor_data={'carbon_deposit_context': {
            'oxidizer': 'lox', 'fuel': 'rp1', 'mixture_ratio': None}}).solve()
    cd = r['carbon_deposit']
    assert cd['status'] == 'out_of_envelope'
    assert 'display' not in cd
    assert math.isfinite(r['summary']['max_wall_hot_K'])

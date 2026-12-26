"""3.1.0 zorlama turu, Z3'ün iliştirilen parçaları: uçtan uca denetim.

Üç kalem yalnız uçta görünür: boş bırakılan yoğunluk alanı, taşma akısında
genel durum ve tasarım uzayının tarttığı basınçlandırma şişesi.
"""
import copy

import pytest

from tests.test_v310_sayi_kutle_montaj import _iste

LOX = dict(oxidizer_type='lox', oxidizer_density='', oxidizer_temp=90,
           of_ratio=2.3, oxidizer_viscosity=0.00019,
           tank_pressure_source='user', tank_pressure=50)


@pytest.fixture(scope='module')
def lox():
    return _iste('/calculate', 'hybrid', **LOX)


def test_bos_yogunluk_alani_verilmedi_sayilir(lox):
    # _iste 200 dışını kabul etmez; boş alan "could not convert string" idi.
    assert lox['motor']['total_impulse'] > 0


def test_tasarim_uzayi_basinclandirma_sisesini_bir_kez_tartar(lox):
    from hrma.design_space import candidates as CD
    m = copy.deepcopy(lox['motor'])
    w = m['structural_analysis']['weight_analysis']
    ek = (w['oxidizer_tank_weight'] + w['pressurant_bottle_weight']
          + w['pressurant_gas_weight'])
    toplam = sum(p['mass_kg'] for p in w['drawn_assembly']['parts']) + ek
    # Adayın gördüğü gövde: plaka ve montaj eklenmemiş.
    for ad in ('drawn_assembly', 'mass_source', 'injector_weight',
               'joint_weight', 'insulation_weight', 'igniter_weight',
               'other_weight'):
        w.pop(ad, None)
    w['total_weight'] = 12.0 + ek
    m['design_summary']['key_dimensions']['dry_mass_estimate_kg'] = 12.0 + ek
    aday, _ = CD.metrics_of('hybrid', m)
    assert aday['dry_mass_kg'] == pytest.approx(toplam, rel=1e-9)


def test_tasma_akisinda_genel_durum_kritik():
    y = _iste('/calculate', 'hybrid', mass_flux_chamber=5000)
    kod = {u['code'] for u in y['motor']['design_warnings']}
    assert 'warn.hybrid.oxidizer_flux_flooding' in kod
    d = y['validation'] if 'overall_status' in y.get('validation', {}) else \
        next(v for v in y.values()
             if isinstance(v, dict) and 'overall_status' in v)
    assert d['overall_status']['code'] == 'status.critical'
    assert d['validation_passed'] is False

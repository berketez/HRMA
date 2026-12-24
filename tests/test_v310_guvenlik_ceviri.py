"""Güvenlik yönergelerinin Türkçesi yönü ve hâli ters çevirmez (3.1.0).

24 Ara 2026 incelemesi: PDF'in yangın bölümünde "Evacuate upwind" cümlesi
"Rüzgârın estiği yöne doğru tahliye edin" diye çevrilmişti, yani dumanın gittiği
yöne. Aynı okumada "armed" için "kurulu" yazdığı ve zehirli salım metninin
modelde olmayan bir hava sınıfını andığı görüldü.
"""
import re
from pathlib import Path

import pytest

from hrma.analysis.safety_analysis import SafetyAnalyzer

KOK = Path(__file__).resolve().parents[1]
SATIR = re.compile(r"^\s*'((?:[^'\\]|\\.)+)':\s*'((?:[^'\\]|\\.)+)',?\s*$", re.M)


def _turkce():
    """{İngilizce cümle: Türkçesi}; İngilizce kimlik satırları sayılmaz."""
    js = (KOK / 'hrma/static/js/i18n_charts.js').read_text('utf-8')
    return {e: t for e, t in SATIR.findall(js) if e != t}


@pytest.mark.parametrize('ingilizce, gerekli, yasak', [
    (r'\bupwind\b', 'geldiği yön', 'estiği yön'),
    (r'\bdownwind\b', 'rüzgâr alt', 'geldiği yön'),
    (r'\bsystems armed\b', 'çalışmaya hazır', 'kurulu olduğunu'),
])
def test_yon_ve_hal_tersine_donmez(ingilizce, gerekli, yasak):
    L = {e: t for e, t in _turkce().items() if re.search(ingilizce, e, re.I)}
    assert L, 'cümle sözlükte yok: %s' % ingilizce
    for e, t in L.items():
        k = t.replace('İ', 'i').lower()
        assert gerekli in k and yasak not in k, '%s -> %s' % (e, t)


def test_zehirli_salim_metni_modelde_olmayan_havayi_anmaz():
    s = SafetyAnalyzer()._calculate_toxic_release_scenario('n2o4', 4.0, 'test')
    # karekök ölçekleme: 4 kg -> 2 × katsayı; hava durumu girdisi yok
    assert s['hazard_distance_m'] == 120.0
    assert not re.search(r'stability|neutral|class [A-F]', s['scenario'], re.I)
    assert s['scenario'] in _turkce()


def test_kamu_yolu_mesafesi_standardin_katsayisiyla():
    """DESR 6055.09: yerleşik bina K40, kamu yolu K24 (%60'ı), siperi olmayan
    tesis içi mesafe K18 [ft/lb^(1/3)]; metrik karşılık 0,3048/0,45359^(1/3)."""
    metrik = .3048 / .45359237 ** (1 / 3)
    qd = SafetyAnalyzer()._calculate_qd_requirements(1000.0)   # 1000 kg: çarpan 10
    for yer, k in (('inhabited_building', 40), ('public_traffic_route', 24),
                   ('explosives_facility', 18)):
        assert qd[yer]['distance_m'] == pytest.approx(10 * k * metrik, rel=2e-3), yer
    assert (qd['public_traffic_route']['distance_m']
            == pytest.approx(.6 * qd['inhabited_building']['distance_m']))

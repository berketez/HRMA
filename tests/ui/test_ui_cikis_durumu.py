"""Nozul çıkışı: iki modelin sayısı yan yana ve adıyla (3.1.0, 24 Ara 2026 incelemesi).

Aynı hibrit motorda Nozul akışı 2009 K ve 1,013 bar, Yanma ürünleri 1794 K, CEA
kıyası 0,887 bar yazıyordu; hiçbiri hangi modelin sayısı olduğunu söylemiyordu.
Beklenti yanıttan kurulur: her ekran iki modelin de sayısını taşımalı. Sabit γ
sayısı ayrıca izentropik alan-Mach bağıntısıyla burada yeniden hesaplanır.
"""
import pytest
from scipy.optimize import brentq

from tests.ui.test_ui_ilk_kullanici import HAZIR, ac, hesapla, metin


def _tr(v, d):
    return f'{v:.{d}f}'.replace('.', ',')


def test_uc_ekran_iki_modeli_de_adiyla_yazar(tarayici):
    s = ac(tarayici, '/yeni/hibrit?project=Example%20Hybrid%20N2O-HTPB%203kN')
    hesapla(s)
    y = s.evaluate("""() => { const m = window.currentResults.motor, b = m.nozzle_flow_quasi1d;
        return {g: b.inputs.gamma, p0: b.inputs.P0_Pa, t0: b.inputs.T0_K, eps: m.expansion_ratio,
                p: b.exit.pressure_Pa / 1e5, t: b.exit.temperature_K,
                pd: m.mass_fractions.exit.pressure, td: m.mass_fractions.exit.temperature,
                cea: window.currentResults.cea_comparison.rows
                    .find(r => r.quantity === 'exit_pressure').hrma}; }""")
    g = y['g']
    alan = lambda M: ((2 / (g + 1)) * (1 + (g - 1) / 2 * M * M)) ** ((g + 1) / (2 * (g - 1))) / M
    M = brentq(lambda x: alan(x) - y['eps'], 1.001, 10)
    Tt = 1 + (g - 1) / 2 * M * M
    assert y['t'] == pytest.approx(y['t0'] / Tt, rel=2e-3)
    assert y['p'] == pytest.approx(y['p0'] / 1e5 / Tt ** (g / (g - 1)), rel=2e-3)
    assert y['pd'] == pytest.approx(y['cea'], rel=2e-3)     # iki denge ekranı aynı model
    assert abs(y['td'] - y['t']) > 100                      # önkoşul: modeller ayrışıyor
    s.click('.gor a[href="#sonuc"]')
    s.wait_for_function(HAZIR)
    gama, sabit, denge = _tr(g, 3), _tr(y['p'], 3), _tr(y['pd'], 3)
    for bol, beklenen in (('nozul', (gama, denge, f"{y['td']:.0f} K")),
                          ('urunler', (gama, sabit, f"{y['t']:.0f} K", denge)),
                          ('cea', (gama, sabit))):
        s.click(f'[data-bol="{bol}"]')
        s.wait_for_timeout(200)
        yazi = metin(s, '#gSonuc .sbol')
        for b in beklenen:
            assert b in yazi, (bol, b)
    s.click('.gor a[href="#ates"]')
    s.wait_for_timeout(600)
    assert f'sabit γ = {gama}' in metin(s, '#gAtes .not1')
    assert s.hatalar == []
    s.context.close()

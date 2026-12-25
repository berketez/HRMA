"""3.1.0 T5 — sıvı motorda üç ürün kusurunun bekçisi (24 Ara 2026).

1. Basınç beslemeli metan motorunda HRMA'nın kendi seçtiği soğutma kanalı
   kullanıcının tank basıncını aşıyordu: arama kaba ağda koşuyor, yayımlanan
   marş ince ağda %1-2 fazla düşüm veriyordu. 90 bar tanklı motor "90,23 bar
   girin" diye geri çevriliyordu. Hidrojen aynı yoldan geçer; buradaki
   85 bar'lık vakası eskiden de sığıyordu, bekçi olarak durur.
2. Jet işinin ``duration`` alanına liste ya da nesne yazılınca 500
   (sınaması test_v3_fuzz.py'de).
3. Eski sıvı sayfasının kütle kartı ablatif astarı yazmıyordu: toplamda var,
   satırlarda yok.
"""
import contextlib
import io
import pathlib

import pytest

import hrma.engines.liquid_rocket_engine as LRE
from tests.support import kabul

KOK = pathlib.Path(__file__).resolve().parents[1]
H = {'Host': '127.0.0.1:8080'}


@pytest.mark.parametrize('yakit, of, tank', [
    ('methane', 3.2, 90.0), ('lh2', 6.0, 85.0)])
def test_secilen_kanal_tank_basincina_sigar(yakit, of, tank):
    from hrma.app import app
    govde = dict(kabul.sayfa_yuku('liquid'), engine_cycle='pressure_fed',
                 fuel_type=yakit, mixture_ratio=of, chamber_wall_thickness=1.0,
                 feed_pressure=tank, include_plots=False)
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=govde, headers=H)
    assert r.status_code == 200, r.get_json()['message']
    s = r.get_json()
    c, hat = s['cooling_system'], s['feed_system']['pressure_drops'][
        'fuel_line']
    # Zincir elle: oda + enjektör + hat + ceket, tankın altında.
    ceketsiz = govde['chamber_pressure'] + sum(hat[k] for k in (
        'injector', 'tank_outlet', 'main_valve', 'filters', 'feed_lines'))
    assert ceketsiz + hat['regen_jacket'] <= tank
    assert hat['regen_jacket'] == c['regen_supercritical']['summary'][
        'total_pressure_drop_bar']
    # Pay kullanılıyor: kanal hız hedefli hâline dönmedi, cidar soğudu.
    secim = c['channel_selection']
    assert secim['changed'] and secim['pressure_limited_by_tank']
    assert hat['regen_jacket'] > 0.9 * (tank - ceketsiz)
    assert c['regen_supercritical']['summary']['max_wall_hot_K'] < secim[
        'velocity_channel']['hot_wall_K']


@pytest.mark.parametrize('us', [2.0, 2.6, 3.0])
def test_derinlestirme_payi_tutar_ve_israf_etmez(us):
    """Oyuncak yasa: düşüm = 20 bar·(2,5 mm / h)^us. Pay 19 bar."""
    sayac = []

    def evaluate(w, h, n):
        sayac.append(h)
        return {'dp_bar': 20.0 * (2.5e-3 / h) ** us}

    ch = {'width_m': 2e-3, 'height_m': 2.5e-3, 'n_channels': 71}
    from hrma.analysis.channel_sizing import fit_to_budget

    def f(kanal, olc, pay):
        return fit_to_budget(olc, kanal, pay, LRE.COOLING_CHANNEL_HEIGHT_MAX_M)
    e = f(ch, evaluate, 19.0)
    assert 0.93 * 19.0 < e['dp_bar'] <= 19.0
    assert (e['width_m'], e['n_channels']) == (2e-3, 71)
    assert len(sayac) <= 4
    # Sığan kanala dokunulmaz.
    assert f(ch, evaluate, 20.0)['height_m'] == 2.5e-3
    # Hiçbir derinlik sığmıyorsa kanal önerilmez.
    assert f(ch, lambda w, h, n: {'dp_bar': 50.0}, 1.0) is None


def test_eski_sayfa_toplama_giren_her_kalemi_yazar():
    """Kütle kartındaki satırlar toplamın kalemleridir."""
    html = (KOK / 'hrma/templates/liquid.html').read_text(encoding='utf-8')
    i = html.index("addCard(T('liq.msg.component_masses'")
    kart = html[i:html.index('kumandaSatiri);', i)] + ''.join(
        s for s in html[:i].splitlines()[-90:])       # enjSatiri tanımı
    eksik = [k for k in LRE.DRY_MASS_ITEMS if f'cm.{k}' not in kart]
    assert not eksik, eksik

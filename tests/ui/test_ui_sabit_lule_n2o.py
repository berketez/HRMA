"""Ekran: katıda boğaz/genişleme oranı girdisi, hibritte denge dışı tank
denetimi (3.1.0, E7). Sayılar yanıttan; boş alan isteğe hiç girmez."""
import re
import json
from urllib.parse import quote

import pytest

from tests.ui.test_ui_kati_ekran import (  # noqa: F401
    BITTI, HAM, HAZIR, _ac, _hesapla, _yaz, plan_birimi)

HIBRIT = '/yeni/hibrit?project=' + quote('Example Hybrid N2O-HTPB 3kN')
TASMA = ('() => document.documentElement.scrollWidth'
         ' - document.documentElement.clientWidth')
METIN = {'tr': ('Serbest: boğazdan çözülür',
                'Çıkış basıncı serbest; itki ondan çıkar'),
         'en': ('Free: solved from the throat',
                'Exit pressure is free; thrust follows from it')}


def _satir(s, alan):
    return s.inner_text(f'[data-al={alan}]')


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_bogaz_girilince_basinc_serbest_yazilir_ve_istekte_gitmez(
        tarayici, dil):
    s = _ac(tarayici, dil=dil, hesap=False)
    try:
        istek = []
        s.on('request', lambda r: istek.append(r.post_data_json)
             if r.url.endswith('/calculate_solid') else None)
        s.click('[data-gr=nozul]')
        _hesapla(s)
        assert not {'fixed_throat_diameter_mm',
                    'fixed_expansion_ratio'} & set(istek[0])
        assert istek[0]['chamber_pressure'] == 40
        _yaz(s, 'fixed_throat_diameter_mm', '18')
        _yaz(s, 'fixed_expansion_ratio', '8')
        assert s.is_disabled('#chamber_pressure')
        assert s.input_value('#chamber_pressure') == ''
        assert METIN[dil][0] in _satir(s, 'chamber_pressure')
        assert METIN[dil][1] in _satir(s, 'fixed_expansion_ratio')
        _hesapla(s)
        assert 'chamber_pressure' not in istek[1]
        assert (istek[1]['fixed_throat_diameter_mm'],
                istek[1]['fixed_expansion_ratio']) == (18, 8)
        y = s.evaluate('window.currentResults')
        assert y['throat_diameter'] == pytest.approx(18, rel=1e-9)
        pc = f"{y['chamber_pressure']:.2f}"
        assert (pc.replace('.', ',') if dil == 'tr' else pc) in _satir(
            s, 'chamber_pressure')
        for en in (1440, 1024, 390):
            s.set_viewport_size({'width': en, 'height': 900})
            s.wait_for_timeout(300)
            assert s.evaluate(TASMA) <= 0, (dil, en)
        s.set_viewport_size({'width': 1440, 'height': 900})
        # alan silinince kullanıcının basıncı geri gelir
        _yaz(s, 'fixed_throat_diameter_mm', '')
        assert s.input_value('#chamber_pressure') == '40'
        assert s.is_enabled('#chamber_pressure')
        assert s.hatalar == []
    finally:
        s.close()


def test_geri_al_basinc_kilidini_de_dondurur(tarayici):
    s = _ac(tarayici)
    try:
        s.click('[data-gr=nozul]')
        _yaz(s, 'fixed_throat_diameter_mm', '17')
        assert s.is_disabled('#chamber_pressure')
        s.click('#bayat button')
        s.wait_for_function("!document.querySelector('#bayat .bayatlik')")
        assert s.input_value('#fixed_throat_diameter_mm') == ''
        assert s.input_value('#chamber_pressure') == '40'
        assert s.is_enabled('#chamber_pressure')
        # kilitli hesap: boğaz silinip basınç yazıldıktan sonra geri dönülür
        _yaz(s, 'fixed_throat_diameter_mm', '17')
        _hesapla(s)
        _yaz(s, 'fixed_throat_diameter_mm', '')
        _yaz(s, 'chamber_pressure', '55')
        s.click('#bayat button')
        s.wait_for_function("!document.querySelector('#bayat .bayatlik')")
        assert s.is_disabled('#chamber_pressure')
        assert s.input_value('#fixed_throat_diameter_mm') == '17'
        _yaz(s, 'fixed_throat_diameter_mm', '')
        assert s.input_value('#chamber_pressure') == '40'
    finally:
        s.close()


@pytest.mark.parametrize('dil,parca', [
    # 3.1.0: ret tek cümle; sınır okunur basamakta (yazılan değer kabul edilir)
    ('tr', r'Boğaz çapı \(girdi\) \d+,\d\d ile \d+,\d\d mm arasında olmalı \(girilen 3\)'),
    ('en', r'Throat diameter \(input\) must be between \d+\.\d\d and \d+\.\d\d mm \(you entered 3\)')])
def test_ret_ekranin_dilinde(tarayici, dil, parca):
    s = _ac(tarayici, dil=dil, hesap=False)
    try:
        s.click('[data-gr=nozul]')
        _yaz(s, 'fixed_throat_diameter_mm', '3')
        s.click('#hesapla')
        s.wait_for_selector('#ret:not([hidden])')
        assert re.search(parca, s.inner_text('#ret')), s.inner_text('#ret')
    finally:
        s.close()


def _sayilar(o):
    if isinstance(o, dict):
        for v in o.values():
            yield from _sayilar(v)
    elif isinstance(o, list):
        for v in o:
            yield from _sayilar(v)
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield float(o)


def test_monte_carlo_sabit_bogazla_ayni_motoru_kosar(tarayici):
    s = _ac(tarayici, hesap=False)
    try:
        istek = []
        s.on('request', lambda r: istek.append(r.post_data_json)
             if r.url.endswith('/api/solid-monte-carlo') else None)
        s.click('[data-gr=nozul]')
        _yaz(s, 'fixed_throat_diameter_mm', '18')
        _hesapla(s)
        pc = s.evaluate('window.currentResults.chamber_pressure')
        s.click('.gor a[href="#sonuc"]')
        s.click('[data-bol=mc]')
        s.fill('#mc_n_samples', '30')
        s.click('[data-kos]')
        s.wait_for_selector('.mcg svg', timeout=90000)
        assert istek[0]['chamber_pressure'] == pc
        assert 'fixed_throat_diameter_mm' not in istek[0]
        # genişleme oranını da okur (E7 yaması): istek oranı taşır, nominal
        # motor ekrandaki motordur
        s.click('.gor a[href="#calisma"]')
        _yaz(s, 'fixed_expansion_ratio', '8')
        _hesapla(s)
        s.click('.gor a[href="#sonuc"]')
        s.click('[data-bol=mc]')
        with s.expect_response(lambda r: r.url.endswith(
                '/api/solid-monte-carlo'), timeout=90000) as y:
            s.click('[data-kos]')
        assert len(istek) == 2 and float(
            istek[1]['fixed_expansion_ratio']) == 8.0
        assert y.value.status == 200
        itki = s.evaluate('window.currentResults.average_thrust')
        assert any(abs(v / itki - 1) < 1e-6
                   for v in _sayilar(y.value.json())), itki
    finally:
        s.close()


def test_n2o_denetimi_dugmeyle_kosar_iki_dilde(tarayici):
    b, taban = tarayici
    s = b.new_page(viewport={'width': 1440, 'height': 900})
    hatalar, istek, yanit = [], [], []
    s.on('pageerror', lambda e: hatalar.append(str(e)))
    s.on('request', lambda r: istek.append(r.post_data_json)
         if r.url.endswith('/api/n2o-tank-check') else None)
    s.on('response', lambda r: yanit.append(r)
         if r.url.endswith('/api/n2o-tank-check') else None)
    try:
        s.add_init_script("localStorage.getItem('hrma_lang') ||"
                          " localStorage.setItem('hrma_lang', 'tr')")
        s.goto(taban + HIBRIT)
        s.wait_for_function(HAZIR)
        s.wait_for_load_state('networkidle')
        s.click('#hesapla')
        s.wait_for_function(BITTI, timeout=90000)
        s.click('.gor a[href="#sonuc"]')
        s.click('.kenar [data-bol="bosalma"]')
        # düğmeye basılmadan ne istek var ne sayı
        assert istek == [] and s.locator('.n2tank .bdl').count() == 0
        s.click('#n2_kos')
        s.wait_for_selector('.n2tank .bdl', timeout=90000)
        y = json.loads(yanit[0].text())
        q, t = y['nonequilibrium'], y['timing']
        m = s.inner_text('.n2tank').replace('\u202f', ' ').replace(
            '\xa0', ' ')
        tr = lambda v, d: f'{v:.{d}f}'.replace('.', ',')     # noqa: E731
        assert tr(t['elapsed_s'], 1) + ' s’de çözüldü' in m
        assert tr(q['pressure_dip_bar'], 1) + ' bar' in m
        assert tr(q['liquid_exhausted_s'], 2) + ' s' in m
        for v in (q['total_impulse_min_n_s'], q['total_impulse_n_s'],
                  q['equilibrium_total_impulse_n_s']):
            assert f'{v:,.0f}'.replace(',', ' ') in m
        assert s.locator('.n2tank figure svg').count() == 2
        # bölüm ve dil değişince sonuç kalır, yeni istek gitmez
        s.evaluate("I18N.setLang('en')")
        s.wait_for_timeout(900)
        s.click('.gor a[href="#sonuc"]')
        s.click('.kenar [data-bol="bosalma"]')
        en = s.inner_text('.n2tank')
        assert 'Solved in' in en and 'Total impulse band' in en
        assert len(istek) == 1
        for ham in HAM:
            assert ham not in m and ham not in en, ham
        for w in (1440, 1024, 390):
            s.set_viewport_size({'width': w, 'height': 900})
            s.wait_for_timeout(300)
            assert s.evaluate(TASMA) <= 0, w
        assert hatalar == []
    finally:
        s.close()

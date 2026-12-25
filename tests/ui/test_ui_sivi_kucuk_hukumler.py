"""Sıvı motorda reddin nedeni ve kurulamayan pompa ekranda adıyla yazılır."""
import re

import pytest

from tests.ui.test_ui_sivi_cidar_hukmu import YAZ
from tests.ui.test_ui_sivi_ek import _ac

RP1_GENLESMELI = dict(fuel_type='rp1', oxidizer_type='lox', thrust='20000',
                      chamber_pressure='45', mixture_ratio='2.2',
                      engine_cycle='expander', max_burn_duration='30')


@pytest.mark.parametrize('dil,parca', [
    ('tr', 'RP-1 ile genleşmeli çevrim hesaplanamaz'),
    ('en', 'The expander cycle cannot be calculated with RP-1')])
def test_cevrimin_reddi_ic_anahtar_yazmaz(tarayici, dil, parca):
    s = _ac(tarayici, dil=dil, yol='/yeni/sivi', hesapla=False)
    try:
        for k, v in RP1_GENLESMELI.items():
            s.evaluate(YAZ, [k, v])
        s.click('#hesapla')
        s.wait_for_selector('#ret h2', timeout=120000)
        metin = s.inner_text('#ret')
        assert parca in metin
        assert not re.search(r'warn\.|_unsupported', metin)
        assert s.hatalar == []
    finally:
        s.close()


def _rapor(yakit, oks, *denetim):
    return {'pumps': {'fuel': {'status': yakit}, 'ox': {'status': oks}},
            'checks': [{'id': i, 'met': m} for i, m in denetim]}


@pytest.mark.parametrize('y,ton,parca', [
    (_rapor('not_evaluated', 'ok', ('pump_geometry', None)), 'uyari',
     'yakıt pompası boyutlandırılamadı'),
    (_rapor('ok', 'ok', ('suction', True)), 'bilgi', 'tutmayan denetim yok'),
    (_rapor('ok', 'ok', ('suction', False)), 'uyari', 'bir denetim tutmuyor')])
def test_kurulamayan_pompa_baslikta_yazar(tarayici, y, ton, parca):
    b, taban = tarayici
    s = b.new_page()
    try:
        s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
        s.goto(taban + '/yeni/analiz')
        s.wait_for_function("document.documentElement.dataset.hazir === '1'")
        h = s.evaluate(
            "async y => (await import('/static/ui/js/analiz/turbopompa.js'))"
            ".default.hukum(y)", y)
        assert h['ton'] == ton and parca in h['metin']
    finally:
        s.close()

"""3.1.0 (G1) — araç kütlesi ekranda: gövde ve faydalı yük girilir, toplamı
program kurar; motorundan hafif araç uçmaz ve ekran en az kaç kg gerektiğini
yazar; gövdesiz uçuşun etiketi irtifanın yanındadır.

Hesaplar ve uçuşlar gerçekten çözülür (tests/ui/conftest sunucusu).
"""
import json
from pathlib import Path
from urllib.parse import quote

import pytest

from .test_ui_ucus_ekran import _ac, _bitti
from .test_ui_ucus_govde import ORNEK, SABIR_S

KOK = Path(__file__).resolve().parents[2]
SAYI = """s => { const e = document.getElementById(s);
  return e && e.value !== '' ? parseFloat(e.value) : null; }"""


@pytest.fixture(scope='module')
def kayit():
    return {}


def _dokum(s):
    return s.evaluate("""() => Object.fromEntries([...document
      .querySelectorAll('.uc-kd > div')].map(d => [
        d.querySelector('dt').textContent, d.querySelector('dd').textContent]))""")


def _kg(metin):
    return float(metin.replace(' kg', '').replace('.', '').replace(',', '.'))


@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_ucus_dokumu_toplami_ve_govdesi(tarayici, kayit, tur):
    s = _ac(tarayici, kayit, tur, dil='tr')
    f = json.loads((KOK / 'examples' / (ORNEK[tur] + '.hrma')).read_text(
        encoding='utf-8'))['inputs']['fields']
    d = _dokum(s)
    assert _kg(d['Gövde']) == pytest.approx(f['airframe_mass'], abs=0.005)
    assert _kg(d['Faydalı yük']) == pytest.approx(f['payload_mass'], abs=0.005)
    parca = [_kg(v) for k, v in d.items() if k in (
        'Motor', 'Tanklar', 'Yedek itici', 'Gövde', 'Faydalı yük',
        'Yanmayan itici')]
    # Ekrandaki satırlar iki basamaktır: yuvarlama payı satır başına 0,005.
    pay = 0.005 * (len(parca) + 1)
    assert sum(parca) == pytest.approx(_kg(d['Yanma sonunda']), abs=pay)
    assert _kg(d['Kalkışta']) == pytest.approx(
        _kg(d['Yanma sonunda']) + _kg(d['Yanan itici']), abs=0.02)
    # Uçan gövde ekrandaki toplamdır.
    istek = s.evaluate('() => HRMAUcus.durum().U.tamGovde.dry_mass')
    assert istek == pytest.approx(_kg(d['Yanma sonunda']), abs=0.006)
    assert s.evaluate("() => document.getElementById('sd_dry_m').readOnly")
    assert not s.hatalar
    s.context.close()


def test_ucus_govde_silinince_etiket_motorun_altinda_ret(tarayici, kayit):
    s = _ac(tarayici, kayit, 'hybrid', dil='tr')

    def ucur():
        s.click('[data-is=ucur]')
        s.wait_for_timeout(400)
        _bitti(s)
    s.fill('#uc_govde_m', '')
    s.fill('#sd_payload_m', '')
    s.fill('#sd_payload_x', '')
    ucur()
    y = s.evaluate('() => HRMAUcus.durum().U.hizli.vehicle_mass')
    assert y['status'] == 'engine_only'
    assert 'gövde yok' in s.inner_text('.uc-huk') or \
        'gövde yok' in s.inner_text('.uc-ned')
    # Eski projenin 25 kg'lık toplamı: ekranın kendi alanına yazılır.
    s.evaluate("""() => { const e = document.getElementById('sd_dry_m');
      e.readOnly = false; e.value = '25'; e.dataset.userOverride = 'true';
      e.dispatchEvent(new Event('input', { bubbles: true })); }""")
    ucur()
    metin = s.inner_text('.uc-ned')
    en_az = s.evaluate('''() => { const v = FlightHandoff.vehicleFor(
      window.currentResults); return v.engine_inert_mass
        + (v.flight_thrust.propellant_residual_kg || 0); }''')
    assert ('motor tek başına %.2f kg' % en_az).replace('.', ',') in metin, metin
    assert s.evaluate('() => HRMAUcus.durum().U.tam') is None or \
        s.evaluate('() => HRMAUcus.durum().U.tamNeden')
    s.context.close()


@pytest.mark.parametrize('en', (1440, 1280, 720))
@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_kutle_bolumu_tasmaz_ve_okunur(tarayici, kayit, en, dil):
    s = _ac(tarayici, kayit, 'liquid', w=en, dil=dil)
    k = s.evaluate("""() => { const o = [];
      document.querySelectorAll('.uc-kd dt, .uc-kd dd, .uc-govde label').forEach(e => {
        const r = e.getBoundingClientRect(); if (!r.width) return;
        o.push([e.textContent, parseFloat(getComputedStyle(e).fontSize),
                e.scrollWidth - e.clientWidth, r.right, r.left]); });
      return { o, en: innerWidth, sayfa: document.documentElement.scrollWidth }; }""")
    assert k['o'] and k['sayfa'] <= k['en'], k['sayfa']
    for metin, punto, tasma, sag, sol in k['o']:
        assert punto >= 12 and tasma <= 1 and sol >= 0 and sag <= k['en'], metin
    s.context.close()


def _hibrit(tarayici, dil='tr', w=1440):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': 900})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(f"{taban}/yeni/hibrit?project={quote(ORNEK['hybrid'])}#calisma")
    s.wait_for_function("() => { const e = document.getElementById("
                        "'airframe_mass'); return e && e.value !== ''; }",
                        timeout=SABIR_S * 1000)
    if not s.evaluate('() => !!window.currentResults'):
        s.click('#hesapla')   # proje yüklemek kendi başına hesap yapmaz
    s.wait_for_function('() => window.currentResults && '
                        'window.currentResults.vehicle_mass_budget',
                        timeout=SABIR_S * 1000)
    s.wait_for_timeout(1500)
    return s


def test_hibrit_formu_toplami_kurar(tarayici):
    s = _hibrit(tarayici)
    b = s.evaluate('() => window.currentResults.vehicle_mass_budget')
    assert b['status'] == 'ok' and b['input_mode'] == 'components'
    assert s.evaluate(SAYI, 'final_mass') == pytest.approx(
        b['dry_mass_kg'], abs=6e-4)
    assert s.evaluate("() => document.getElementById('final_mass').readOnly")
    # Gövde değişince toplam hemen değişir (motor yeniden hesaplanmadan).
    s.evaluate("""() => { const e = document.getElementById('airframe_mass');
      e.value = '30'; e.dispatchEvent(new Event('input', { bubbles: true })); }""")
    g = json.loads((KOK / 'examples' / (ORNEK['hybrid'] + '.hrma')).read_text(
        encoding='utf-8'))['inputs']['fields']['airframe_mass']
    assert s.evaluate(SAYI, 'final_mass') == pytest.approx(
        b['dry_mass_kg'] - g + 30, abs=6e-4)
    assert not s.hatalar
    s.context.close()

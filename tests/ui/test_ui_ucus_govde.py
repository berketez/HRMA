"""Uçuş ekranı: iki uçuşun istek gövdesi eski motor sayfasınınkiyle aynı.

Gerçek tarayıcı, üç motor türü. Eski sayfa ve yeni ekran aynı hesap
yanıtıyla açılır, aynı alanlara aynı değerler yazılır, 6-DOF ve yörünge
isteklerinin gövdesi yakalanıp kıyaslanır. Motor hesabı tür başına bir kez
gerçekten koşar; uçuş uçları (``kos`` senaryoları dışında) çözülmez.
"""
import json
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest

SABIR_S = 600
ORK = Path(__file__).resolve().parents[1] / 'fixtures/importers/hrma_basic.ork'
ORNEK = {'hybrid': 'Example Hybrid N2O-HTPB 3kN',
         'solid': 'Example Solid KNDX BATES 75mm',
         'liquid': 'Example Liquid LOX-RP1 25kN'}
HESAP = {'hybrid': '/calculate', 'solid': '/calculate_solid',
         'liquid': '/calculate_liquid'}
HESAPLA = {'hybrid': '() => { calculate(); }',
           'solid': '() => { calculateSolid(); }',
           'liquid': '() => { calculateLiquid(); }'}
ALTI, YOR = '/api/six-dof-analysis', '/api/trajectory-analysis'
YORUNGE = {'hybrid': 'calculateTrajectory()', 'solid': 'computeTrajectory()',
           'liquid': 'computeTrajectory()'}

#: ad -> (motor, {alan: değer}, seçenekler)
SENARYO = {
    'hibrit_varsayilan': ('hybrid', {}, {}),
    'hibrit_govde_yuk_ruzgar': (
        'hybrid', {'sd_dry_m': '30', 'sd_body_d': '0.24', 'sd_payload_m': '2',
                   'sd_payload_x': '0.6', 'sd_wind': '8', 'sd_elev': '86',
                   'sd_rail': '7'}, {}),
    'hibrit_yorunge_parasut': (
        # final_mass 3.1.0'da hesaplanır (motor + gövde + yük), yazılmaz
        'hybrid', {'drag_coefficient': '0.6',
                   'reference_area': '40000', 'launch_angle': '85',
                   'wind_speed': '4', 'wind_direction': '30',
                   'parachute_area': '2.5', 'parachute_cd': '1.5'},
        {'yeniden': True}),
    'hibrit_elle_itki_calkantisiz': (
        'hybrid', {'sd_use_curve': False, 'sd_thrust': '2500', 'sd_burn': '8',
                   'sd_clk_sira': ''}, {}),
    'kati_varsayilan': ('solid', {}, {}),
    'kati_kanat_elle': (
        'solid', {'sd_fin_count': '3', 'sd_fin_root': '0.15',
                  'sd_fin_tip': '0.08', 'sd_fin_span': '0.12',
                  'sd_fin_sweep': '0.05', 'sd_fin_pos': '0.9',
                  'sd_nose_type': 'conical'}, {}),
    'kati_parasut_ruzgar': (
        'solid', {'traj_final_mass': '6', 'traj_initial_mass': '8.4067',
                  'wind_speed': '6', 'parachute_area': '1.2',
                  'parachute_cd': '1.6', 'parachute_deploy_delay': '1'}, {}),
    'kati_bilesen_kipi': ('solid', {}, {'kip': 'component'}),
    'kati_ork_geometrisi': ('solid', {}, {'ork': True, 'kip': 'simple'}),
    # .ork'un bileşen tablosunda bu motorun iticisi yok: iki sayfa da
    # 6-DOF isteğini göndermez
    'kati_ork_bilesenleri': ('solid', {}, {'ork': True, 'yalniz': YOR}),
    'kati_ikinci_kosu': ('solid', {'sd_wind': '3'}, {'kos': True}),
    'sivi_varsayilan': ('liquid', {}, {}),
    'sivi_yakit_onde': (
        'liquid', {'sd_clk_sira': 'yakit,oksitleyici', 'sd_rail': '12',
                   'sd_azimuth': '40'}, {}),
    'sivi_az_itici': (
        'liquid', {'sd_prop_m': '200', 'sd_dry_m': '180', 'sd_cd0': '0.5',
                   'traj_drag_coeff': '0.45', 'traj_ref_area': '0.181'}, {}),
    'sivi_istasyon': (
        'liquid', {'sd_clk_yer': 'istasyon', 'sd_clk_x_oksitleyici': '1.6',
                   'sd_clk_x_yakit': '2.7'}, {}),
}

YAZ = '''d => { for (const [k, v] of Object.entries(d)) {
  const e = document.getElementById(k); if (!e) throw new Error(k);
  if (e.type === "checkbox") e.checked = v; else { e.value = v;
    e.dataset.userOverride = "true"; delete e.dataset.finRule; }
  ["input", "change"].forEach(t =>
    e.dispatchEvent(new Event(t, {bubbles: true}))); } }'''
KIP = '''k => { const r = document.querySelector(
  `input[name=sd_mass_mode][value=${k}]`); r.checked = true;
  r.dispatchEvent(new Event("change", {bubbles: true})); }'''
ARAC = '''() => window.currentResults && window.FlightHandoff
  && FlightHandoff.vehicleFor(window.currentResults)'''


class Yakalayici:
    def __init__(self, kayit):
        self.kayit, self.istek, self.gecir = kayit, [], False

    def __call__(self, rota):
        yol = '/' + rota.request.url.split('/', 3)[3].split('?')[0]
        tur = next((t for t, u in HESAP.items() if u == yol), None)
        if tur:
            if tur not in self.kayit:
                istek = urllib.request.Request(
                    rota.request.url, rota.request.post_data.encode(),
                    {'Content-Type': 'application/json'})
                with urllib.request.urlopen(istek, timeout=SABIR_S) as r:
                    self.kayit[tur] = r.read().decode()
            rota.fulfill(status=200, content_type='application/json',
                         body=self.kayit[tur])
        elif yol in (ALTI, YOR):
            self.istek.append((yol, json.loads(rota.request.post_data)))
            if self.gecir:
                rota.continue_()
            else:
                rota.fulfill(status=503, content_type='application/json',
                             body='{"status":"error","error":"kesildi"}')
        else:
            rota.continue_()


@pytest.fixture(scope='module')
def kayit():
    return {}


def _sayfa(b, y):
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.route('**/*', y)
    return s


def _kur(s, alan, ek):
    if ek.get('ork'):
        with s.expect_response('**/api/import/ork'):
            s.set_input_files('#sd_ork_file', str(ORK))
        s.wait_for_timeout(400)
    if ek.get('kip'):
        s.evaluate(KIP, ek['kip'])
    s.evaluate(YAZ, alan)


def _eski(tarayici, kayit, tur, alan, ek):
    b, taban = tarayici
    y = Yakalayici(kayit)
    s = _sayfa(b, y)
    s.goto(f'{taban}/{tur}?project={quote(ORNEK[tur])}')
    s.wait_for_load_state('networkidle')
    s.evaluate('() => { window.currentResults = null; }')
    s.evaluate(HESAPLA[tur])
    s.wait_for_function(ARAC, timeout=SABIR_S * 1000)
    s.wait_for_timeout(500)

    def ucur():
        y.istek = []
        s.evaluate(f'async () => {{ await {YORUNGE[tur]};'
                   ' await SixDofPanel.run(); }')
        return list(y.istek)
    if ek.get('kos'):
        y.gecir = True
        ucur()
    _kur(s, alan, ek)
    if ek.get('yeniden'):          # eski hibrit sayfa hesabı yeniden ister
        s.evaluate('() => { window._eski = window.currentResults; }')
        s.evaluate(HESAPLA[tur])
        s.wait_for_function('() => window.currentResults !== window._eski && '
                            '(' + ARAC + ')()', timeout=SABIR_S * 1000)
        s.wait_for_timeout(500)
    c = ucur()
    s.context.close()
    return c


def _yeni(tarayici, kayit, tur, alan, ek):
    b, taban = tarayici
    y = Yakalayici(kayit)
    y.gecir = bool(ek.get('kos'))
    s = _sayfa(b, y)
    s.goto(f'{taban}/yeni/ucus?project={quote(ORNEK[tur])}')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)
    assert s.locator('.pr').inner_text() == ORNEK[tur]
    # varsayılan: düzlemsel uçuş ekrandaki aracı uçurur; eski sayfanın
    # ayrı araçlı gövdesi eşlik kapatılınca birebir geri gelir. 6-DOF
    # gövdesi iki hâlde de aynıdır.
    esli = dict(y.istek)[ALTI]
    s.evaluate('() => HRMAUcus.kose.eslik(false)')
    if ek.get('kos'):
        s.evaluate('() => HRMAUcus.kos()')
    _kur(s, alan, ek)
    y.istek = []
    s.evaluate('() => HRMAUcus.kos()')
    ilk = list(y.istek)
    if not alan and not ek:
        assert _fark(esli, dict(ilk)[ALTI]) == []
    assert s.hatalar == []
    s.context.close()
    return ilk


def _fark(a, b, yol=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [f for k in sorted(set(a) | set(b)) for f in (
            _fark(a[k], b[k], f'{yol}.{k}') if k in a and k in b
            else [f'{yol}.{k}: {"eskide" if k in a else "yenide"} var'])]
    if a != b:
        return [f'{yol}: eski {str(a)[:80]} yeni {str(b)[:80]}']
    return []


@pytest.mark.parametrize('ad', list(SENARYO))
def test_govde_eski_sayfayla_ayni(tarayici, kayit, ad):
    tur, alan, ek = SENARYO[ad]
    eski = dict(_eski(tarayici, kayit, tur, alan, ek))
    yeni = dict(_yeni(tarayici, kayit, tur, alan, ek))
    uclar = {ek['yalniz']} if 'yalniz' in ek else {ALTI, YOR}
    assert set(eski) == uclar and set(yeni) == uclar
    for uc in uclar:
        assert len(eski[uc]) > 5
        assert _fark(eski[uc], yeni[uc]) == [], uc
        assert json.dumps(eski[uc]) == json.dumps(yeni[uc]), 'alan sırası'

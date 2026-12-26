"""Uçuş ekranı gerçek tarayıcıda: sayılar, tek zaman, çizim ölçeği, .ork,
çalkantı perdesi, Fırlatma Sahası devri, dil ve yerleşim.

Uçuşlar gerçekten çözülür. 6-DOF yanıtında duruş serisi (``flight_state``)
yoksa ekranın bunu söylediği, varsa doğru kullandığı sınanır.
"""
import inspect
import json
import math
import os
import re
from pathlib import Path
from urllib.parse import quote

import pytest

from .test_ui_ucus_govde import (ALTI, ORK, ORNEK, SABIR_S, YAZ, Yakalayici,
                                 YOR)


class Izleyen(Yakalayici):
    """Uçuş istekleri gerçek uca gider; gövde ve yanıt saklanır."""

    def __init__(self, kayit):
        super().__init__(kayit)
        self.gecir = True


@pytest.fixture(scope='module')
def kayit():
    return {}


def _plan_ucu_bozuk():
    """Taban kusuru: ``/api/ui/cad-plan`` planın olmayan ``unit`` anahtarını
    okuyup 500 veriyor (V310/ekran-ucus yama 02). Yama girince bu istisna
    kendiliğinden kapanır; ekran o arada motorun dış zarfını çizer."""
    from hrma import ui_routes
    return "'unit', 'axis'" in inspect.getsource(ui_routes.api_ui_cad_plan)


def _ac(tarayici, kayit, tur, w=1440, h=900, dil='tr', bekle=True):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    bozuk = _plan_ucu_bozuk()
    s.on('console', lambda m: s.hatalar.append(
        f"{m.text} {m.location.get('url')}") if m.type == 'error' and not (
            bozuk and str(m.location.get('url')).endswith('/api/ui/cad-plan'))
        else None)
    s.y = Izleyen(kayit)
    s.route('**/*', s.y)
    s.goto(f'{taban}/yeni/ucus?project={quote(ORNEK[tur])}')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)
    if bekle:
        _bitti(s)
    return s


def _bitti(s):
    s.wait_for_function(
        '() => { const d = HRMAUcus.durum(); return !d.kosuyor && '
        '(d.U.tamNeden || d.U.tam); }', timeout=SABIR_S * 1000)


@pytest.fixture(scope='module')
def kati(tarayici, kayit):
    s = _ac(tarayici, kayit, 'solid')
    s.evaluate(YAZ, {'parachute_area': '1.0'})
    s.click('[data-is=ucur]')
    _bitti(s)
    yield s
    assert s.hatalar == []
    s.context.close()


@pytest.fixture(scope='module')
def sivi(tarayici, kayit):
    s = _ac(tarayici, kayit, 'liquid')
    yield s
    assert s.hatalar == []
    s.context.close()


def _tr(v, d):
    return f'{v:.{d}f}'.replace('.', ',').replace('-', '−')


def _metin(s, q):
    return re.sub(r'\s+', ' ', s.locator(q).inner_text()).strip()


def _u(s):
    return s.evaluate('() => { const {U} = HRMAUcus.durum(); return {'
                      'tam: U.tam, hizli: U.hizli.trajectory_data}; }')


def test_hukum_basta_ve_sayilar_yanittan(kati):
    u = _u(kati)
    S, r = u['tam']['summary'], u['hizli']['recovery']
    assert S['stable'] is True and r['deployed'] is True
    bas = _metin(kati, '.uc-huk h2')
    assert bas == (f"Kararlı, tepe {_tr(S['apogee'] / 1000, 2)} km, "
                   f"iniş {_tr(r['landing_velocity_m_s'], 1)} m/s")
    son = _metin(kati, '.uc-son')
    for v, d in ((S['max_speed'], 1), (S['max_mach'], 2),
                 (S['static_margin_full'], 2), (S['static_margin_empty'], 2),
                 (S['x_cp'], 3), (r['landing_velocity_m_s'], 1)):
        assert _tr(v, d) in son, (v, son)
    olay = _metin(kati, '.uc-olay')
    for ad, t in (('Rampa çıkışı', S['rail_exit_time_s']),
                  ('Tepe', S['apogee_time']),
                  ('Paraşüt', r['deploy_time_s'])):
        assert f'{ad} {_tr(t, 2)} s' in olay, olay


def test_tek_zaman_butun_gosterimler_ayni_ornek(kati):
    kati.evaluate("HRMAUcus.kapsam('tam')")
    seri = _u(kati)['tam']['series']
    n = len(seri['time'])
    # sunucu serisinde olmayan nicelik ekranda "taşımıyor" der
    durum = _u(kati)['tam'].get('flight_state')
    for oran in (0.02, 0.11, 0.3, 0.62, 0.97):
        hedef = seri['time'][0] + oran * (seri['time'][-1] - seri['time'][0])
        kati.locator('.uc-cub input').evaluate(
            '(e, v) => { e.value = v; e.dispatchEvent(new Event("input")); }',
            hedef)
        i = min(range(n), key=lambda j: abs(seri['time'][j] - hedef))
        assert kati.evaluate('HRMAUcus.zaman().an()') == i
        t = _tr(seri['time'][i], 2) + ' s'
        assert _metin(kati, '.uc-t') == t
        assert _metin(kati, '.uc-anl h2') == 'Şu an, ' + t
        b = lambda k: _metin(kati, f'.uc-gr [data-k={k}] b')    # noqa: E731
        assert b('h') == _tr(seri['altitude'][i] / 1000, 2) + ' km'
        assert b('v') == _tr(seri['speed'][i], 0) + ' m/s'
        assert b('mach') == _tr(seri['mach'][i], 2)
        # her grafiğin imleci o örneğin zamanında
        x = kati.evaluate(
            '() => [...document.querySelectorAll(".uc-gr .graf")].map(g => {'
            'const c = g.querySelector(".imlec circle"); return c &&'
            ' +c.getAttribute("cx"); }).filter(v => v !== null)')
        assert len(x) >= 3 and max(x) - min(x) < 0.11, x
        if durum:
            assert b('marj') == _tr(durum['static_margin_cal'][i], 2) + ' kal'
    if not durum:
        for k in ('a', 'marj'):
            assert 'taşımıyor' in _metin(kati, f'.uc-gr [data-k={k}] .g')


def test_olay_tiklaninca_zaman_oraya_gider_ve_kapsam_degisir(kati):
    kati.evaluate("HRMAUcus.kapsam('tam')")
    kati.click('.uc-olay li:has-text("İniş") button')
    assert kati.evaluate('HRMAUcus.durum().kap') == 'hizli'
    t = _u(kati)['hizli']['trajectory']['time'][-1]
    assert _metin(kati, '.uc-t') == _tr(t, 2) + ' s'
    assert 'duruş yok' in _metin(kati, '.uc-gr [data-k=alfa] .g')
    assert 'Mach yayımlamaz' in _metin(kati, '.uc-gr [data-k=mach] .g')
    kati.evaluate("HRMAUcus.kapsam('tam')")


def test_durus_matrisi_quaternionun_kendisi(kati):
    q = [0.5, -0.1, 0.7, 0.3]
    m = sum(v * v for v in q) ** 0.5
    w, x, y, z = (v / m for v in q)
    e = kati.evaluate("q => import('/static/ui/js/ucus/sahne3b.js')"
                      ".then(m => m.eksenler(q))", [w, x, y, z])
    dcm = [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
           [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
           [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]
    for k in range(3):             # eksenler: gövde x, y, z'nin sütunları
        assert e[k] == pytest.approx([dcm[r][k] for r in range(3)], abs=1e-12)


def test_arac_cizimi_olcekli(kati):
    kati.evaluate("HRMAUcus.gorunum('arac')")
    o = kati.evaluate('''() => {
      const s = document.querySelector(".uc-arac svg"), k = +s.dataset.k,
        x0 = +s.dataset.x0, y0 = +s.dataset.y0, kutu = p => {
          const n = p.getAttribute("d").match(/-?[\\d.]+/g).map(Number),
            x = n.filter((_, i) => i % 2 === 0), y = n.filter((_, i) => i % 2);
          return [(Math.min(...x) - x0) / k, (Math.max(...x) - x0) / k,
                  (y0 - Math.min(...y)) / k]; }, a = i =>
          parseFloat(document.getElementById(i).value);
      return {govde: kutu(s.querySelector("[data-p=govde]")),
        kanat: kutu(s.querySelector("[data-p=kanat]")),
        motor: [...s.querySelectorAll("[data-p=motor]")].map(kutu),
        arac: HRMAUcus.kose.arac(), L: a("sd_body_l"), d: a("sd_body_d"),
        s: a("sd_fin_span"), cr: a("sd_fin_root")}; }''')
    yak = lambda a, b: a == pytest.approx(b, rel=1e-3, abs=1e-4)  # noqa: E731
    assert yak(o['govde'][0], 0) and yak(o['govde'][1], o['L'])
    assert yak(o['govde'][2], o['d'] / 2)
    assert yak(o['kanat'][2], o['d'] / 2 + o['s'])
    assert yak(o['kanat'][1], o['L']) and yak(o['kanat'][0], o['L'] - o['cr'])
    # motor kuyrukta ve gövdenin içinde
    assert yak(max(m[1] for m in o['motor']), o['L'])
    boy = o['L'] - min(m[0] for m in o['motor'])
    assert boy == pytest.approx(o['arac']['engine_length_m'], rel=0.02)
    assert max(m[2] for m in o['motor']) <= o['d'] / 2 * 1.001
    kati.evaluate("HRMAUcus.gorunum('ucus')")


def test_yazilan_yorunge_alani_elle_damgasi_alir(kati):
    kati.evaluate('() => document.querySelector(".gr[data-g=yorunge]>button")'
                  '.click()')
    kati.evaluate('() => HRMAUcus.kose.eslik(false)')
    e = kati.locator('#traj_drag_coeff')
    e.evaluate('e => { e.readOnly = false; }')
    v = e.input_value()
    e.fill('0.6')
    assert e.evaluate('e => e.dataset.userOverride') == 'true'
    e.fill(v)
    kati.evaluate('() => HRMAUcus.kose.eslik(true)')


def test_varsayilan_iki_ucus_ayni_araci_ucurur(kati):
    kati.evaluate(YAZ, {'sd_payload_m': '1', 'sd_payload_x': '0.4',
                        'sd_elev': '87'})
    kati.click('[data-is=ucur]')
    _bitti(kati)
    g, a = dict(kati.y.istek)[YOR], dict(kati.y.istek)[ALTI]
    assert g['final_mass'] == pytest.approx(a['dry_mass'], abs=1e-3)
    assert g['launch_angle'] == a['launch_elevation_deg'] == 87
    u = _u(kati)
    duz = u['hizli']['performance']['trajectory_metrics'][
        'max_altitude_above_launch_site_m']
    assert abs(duz / u['tam']['summary']['apogee'] - 1) < 0.05
    assert 'başka bir aracı' not in _metin(kati, '.uc-ned')
    kati.evaluate(YAZ, {'sd_payload_m': '', 'sd_payload_x': '',
                        'sd_elev': '90'})


def test_duzlemsel_ucusun_araci_ayrisinca_yazilir_ve_eslenir(kati):
    kati.evaluate('() => HRMAUcus.kose.eslik(false)')
    kati.evaluate(YAZ, {'traj_ref_area': '0.02', 'traj_final_mass': '9'})
    f = kati.evaluate('HRMAUcus.kose.duzlemselFark()')
    assert {'alan', 'cd'} <= {q['k'] for q in f}
    assert _metin(kati, '.uc-fark').startswith(
        'Düzlemsel uçuş başka bir aracı uçuruyor')
    kati.click('.uc-esle')
    assert kati.evaluate('HRMAUcus.kose.duzlemselFark()') == []
    kati.click('[data-is=ucur]')
    _bitti(kati)
    g = dict(kati.y.istek)[YOR]
    a = dict(kati.y.istek)[ALTI]
    assert g['final_mass'] == pytest.approx(a['dry_mass'], abs=1e-3)
    assert g['initial_mass'] == pytest.approx(
        a['dry_mass'] + a['propellant_mass'], abs=2e-3)
    assert g['reference_area'] == pytest.approx(
        3.141592653589793 / 4 * a['body_diameter'] ** 2, rel=5e-3)
    assert g['drag_coefficient'] == a['cd0']
    assert 'launch_angle' not in g
    kati.evaluate('() => HRMAUcus.kose.eslik(true)')


def test_girdi_degisince_eski_sayilar_isaretlenir(kati):
    kati.locator('#sd_wind').fill('6')
    assert 'önceki uçuşun' in _metin(kati, '.uc-care')
    assert kati.locator('.uc-huk.bayat').count() == 1
    kati.locator('#sd_wind').fill('5')
    kati.click('[data-is=ucur]')
    _bitti(kati)
    assert kati.locator('.uc-huk.bayat').count() == 0


#: Örnek katı motorun üstüne konan gövde [kg]; araç motorun kendi kütlesinden
#: kurulur (H9: sabit 5 kg, motor çizilen parçalarıyla tartılınca motorun
#: altında kaldı ve uçuş reddedildi).
GOVDE_KG = 2.0


def _kuru(s):
    return round(s.evaluate('HRMAUcus.kose.motorKuru()') + GOVDE_KG, 3)


def test_firlatma_sahasina_ayni_arac_gider(kati):
    kuru = _kuru(kati)
    kati.evaluate(YAZ, {'sd_dry_m': str(kuru), 'sd_cd0': '0.5',
                        'sd_payload_m': '0.6', 'sd_payload_x': '0.4',
                        'sd_fin_span': '0.15', 'sd_fin_root': '0.13'})
    kati.click('[data-is=ucur]')
    _bitti(kati)
    k = kati.evaluate('() => { HRMAUcus.sahaKaydi(); return '
                      'FlightHandoff.readLast(); }')
    v, g = k['vehicle'], k['vehicle']['airframe_resolved']
    assert v['motor_type'] == 'solid'
    assert g['body_length_m'] == kati.evaluate(
        'parseFloat(document.getElementById("sd_body_l").value)')
    assert g['airframe_dry_mass_kg'] == pytest.approx(
        GOVDE_KG, abs=2e-3)
    assert v['airframe']['fin_span'] == 0.15
    assert v['airframe']['fin_root_chord'] == 0.13
    assert k['payload']['payload_mass_kg'] == 0.6
    assert k['payload']['sixdof_setup']['cd0'] == 0.5


def test_kendi_govdesinde_yuk_reddi_care_ile_yazilir(kati):
    kati.evaluate(YAZ, {'sd_body_l': '1.4'})
    with kati.expect_response('**/api/six-dof-analysis') as r:
        kati.click('[data-is=ucur]')
    _bitti(kati)
    assert r.value.json()['error'] == 'payload_needs_component_cg'
    assert _metin(kati, '.uc-huk h2') == \
        '6 serbestlik dereceli uçuş çözülmedi'
    assert 'Bileşen' in _metin(kati, '.uc-care')
    kati.click('.uc-kip [data-kip=component]')
    kati.click('[data-is=ucur]')
    _bitti(kati)
    assert kati.evaluate('HRMAUcus.durum().U.tamNeden') is None
    c = dict(kati.y.istek)[ALTI]['components']
    itici = kati.evaluate('HRMAUcus.kose.arac().propellant_mass')
    assert sum(q['mass'] for q in c) == pytest.approx(
        _kuru(kati) + 0.6 + itici, abs=5e-3)
    # adlı ret bilerek üretildi: tarayıcının 422 kaydı beklenen satırdır
    kati.hatalar = [h for h in kati.hatalar if '422' not in h]


def test_ork_okunan_yaklasik_okunamayan_ayri(tarayici, kayit):
    s = _ac(tarayici, kayit, 'solid')
    with s.expect_response('**/api/import/ork') as r:
        s.set_input_files('#sd_ork_file', str(ORK))
    y = r.value.json()
    s.wait_for_selector('.uc-ork details')
    s.evaluate('() => document.querySelectorAll(".uc-ork details")'
               '.forEach(d => { d.open = true; })')
    k = _metin(s, '.uc-ork')
    okunan = [a for a, v in y['aero'].items() if v is not None]
    li = s.locator('.uc-ork details').first.locator('li')
    assert li.count() == len(okunan) > 5
    assert _tr(y['aero']['body_diameter'], 3) in k
    for grup in ('skipped', 'approximated', 'mapped'):
        for m in y['mapping_report'][grup]:
            assert re.sub(r'\s+', ' ', m).strip() in k, m
    assert s.evaluate('parseFloat(document.getElementById("sd_body_d").value)'
                      ) == y['aero']['body_diameter']
    assert s.hatalar == []
    s.context.close()


def test_ork_kanadi_onceki_kosunun_kuralina_ezilmez(tarayici, kayit):
    s = _ac(tarayici, kayit, 'solid')       # ilk koşu kanadı kuraldan kurdu
    assert s.evaluate('document.getElementById("sd_fin_span").dataset'
                      '.finRule') == 'true'
    with s.expect_response('**/api/import/ork') as r:
        s.set_input_files('#sd_ork_file', str(ORK))
    s.wait_for_selector('.uc-ork details')
    s.click('.uc-kip [data-kip=simple]')
    s.y.istek = []
    s.click('[data-is=ucur]')
    _bitti(s)
    a, g = r.value.json()['aero'], dict(s.y.istek)[ALTI]
    assert g['fin_span'] == a['fin_span'] and 'fin_geometry_rule' not in g
    s.context.close()


def test_ork_roketine_bu_motor_eklenir(tarayici, kayit):
    s = _ac(tarayici, kayit, 'solid')
    with s.expect_response('**/api/import/ork'):
        s.set_input_files('#sd_ork_file', str(ORK))
    s.wait_for_selector('.uc-motorekle')
    s.y.istek = []
    s.click('[data-is=ucur]')
    _bitti(s)
    assert ALTI not in dict(s.y.istek)      # iticisiz tablo uçurulmaz
    assert 'itici' in _metin(s, '.uc-ned')
    s.click('.uc-motorekle')
    s.click('[data-is=ucur]')
    _bitti(s)
    a = s.evaluate('HRMAUcus.kose.arac()')
    c = dict(s.y.istek)[ALTI]['components']
    satir = a['airframe_resolved']['component_rows']
    L = dict(s.y.istek)[ALTI]['body_length']
    for q, r in zip(c[-len(satir):], satir):
        assert q['mass'] == pytest.approx(r['mass_kg'], abs=1e-6)
        assert q['x'] == pytest.approx(L - r['x_from_tail_m'], abs=6e-4)
        assert q['propellant'] == r['propellant']
    assert s.locator('.uc-motorekle').count() == 0
    s.context.close()


@pytest.fixture
def kati_dosyasi(tarayici):
    """Kaydeden test örnek projeyi değiştirir (elle gövde boyunda 6-DOF
    faydalı yükü reddeder); dosya geri konmazsa sonraki testler başka aracı
    açar."""
    yol = Path(os.environ['HRMA_PROJECTS_DIR']) / (ORNEK['solid'] + '.hrma')
    asil = yol.read_bytes()
    yield yol
    yol.write_bytes(asil)


def test_arac_projeye_kaydedilir_ve_geri_gelir(tarayici, kayit, kati_dosyasi):
    s = _ac(tarayici, kayit, 'solid')
    s.evaluate('() => HRMAUcus.kose.eslik(false)')
    s.evaluate(YAZ, {'sd_body_l': '1.3', 'sd_wind': '7',
                     'parachute_area': '0.9', 'traj_drag_coeff': '0.47'})
    s.evaluate('() => document.querySelector("details.menu").open = true')
    with s.expect_response('**/api/projects/save') as r:
        s.click('[data-is=kaydet]')
    assert r.value.ok
    s.reload()
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)
    assert s.evaluate('() => ["sd_body_l", "sd_wind", "parachute_area", '
                      '"traj_drag_coeff"].map(i => document.getElementById(i)'
                      '.value)') == ['1.3', '7', '0.9', '0.47']
    # örnek araç faydalı yük taşıyor; elle yazılan gövde boyunda 6-DOF onu
    # adıyla reddeder (payload_needs_component_cg): 422 beklenen satırdır
    s.hatalar = [h for h in s.hatalar if '422' not in h]
    b = s.evaluate('n => fetch("/api/projects/load/" + encodeURIComponent(n))'
                   '.then(r => r.json())', ORNEK['solid'])['project']
    assert b['inputs']['dynamic']['flight']['sixdof']['fields'][
        'sd_body_l'] == '1.3'
    assert len(b['inputs']['fields']) > 40      # motorun alanları durur
    assert s.hatalar == []
    s.context.close()


def test_dosyadan_gelen_metin_oge_uretmez(tarayici, kayit):
    s = _ac(tarayici, kayit, 'solid')
    kotu = '<img src=x onerror="window.__sizdi=1">'

    def cevap(rota):
        rota.fulfill(status=200, content_type='application/json',
                     body=json.dumps({
                         'status': 'success', 'filename': kotu,
                         'aero': {'body_diameter': 0.1, 'nose_type': kotu},
                         'components': [{'name': kotu, 'mass_kg': 1.0,
                                         'x_m': 0.2, 'estimated': True}],
                         'embedded_motors': [], 'saved_simulations': [],
                         'mapping_report': {'mapped': [kotu],
                                            'approximated': [kotu],
                                            'skipped': [kotu]},
                         'warnings': [kotu]}))
    s.route('**/api/import/ork', cevap)
    s.set_input_files('#sd_ork_file', files=[{
        'name': 'a.ork', 'mimeType': 'application/zip', 'buffer': b'PK'}])
    s.wait_for_selector('.uc-ork details')
    s.wait_for_timeout(300)
    assert s.evaluate('window.__sizdi') is None
    assert s.locator('.uc-ork img, #sd_comp_table img').count() == 0
    assert kotu in s.locator('.uc-ork').evaluate('e => e.textContent')
    s.context.close()


def test_perde_firlatma_sahasinin_istek_alaniyla_yeniden_ucar(sivi):
    ilk = _u(sivi)['tam']
    h = ilk['calkanti']['slosh_stability']
    assert h['genel_hukum'] == 'CALKANTI_KAYNAKLI_KARARSIZLIK'
    assert 'Çalkantı uçuşu kararsız yapıyor' == _metin(sivi, '.uc-huk h2')
    # bağlaşık koşunun geçersiz sayıları basılmaz
    assert _tr(ilk['summary']['max_speed'] or 0, 1) not in \
        _metin(sivi, '.uc-son')
    sivi.y.istek = []
    sivi.click('.uc-perde')
    _bitti(sivi)
    g = dict(sivi.y.istek)[ALTI]['calkanti']['perde_dizileri']
    b = h['bafl_onerisi']
    assert g == {t['tank_id']: {
        'width_ratio': t['oneri']['width_ratio'],
        'halka_yukseklikleri_m': t['oneri']['halka_yukseklikleri_m'],
        'halka_sayisi': t['oneri']['halka_sayisi'],
        'genlik_orani': b['genlik_orani']}
        for t in b['nominal']['tanklar'] if t.get('oneri')}
    son = _u(sivi)['tam']
    # 3.1.0 (Z4/K2): çalkantı kapanır; hüküm ray çıkışındaki hücum açısını da
    # sayar. Örnek 5 m rayla 5 m/s rüzgârda sınırın üstünde çıkar ve ekran
    # nedenini ve çaresini yazar (açı kapalı biçim: atan(rüzgâr / hız)).
    assert son['calkanti']['slosh_stability']['genel_hukum'] == 'KARARLI'
    ray = son['summary']['rail_exit_speed_m_s']
    aci = math.degrees(math.atan(5.0 / ray))
    assert son['summary']['max_alpha_deg'] == pytest.approx(aci, rel=0.01)
    assert son['summary']['stable'] is (aci < 15.0)
    if aci >= 15.0:
        assert f'Hücum açısı {_tr(aci, 1)}°' in _metin(sivi, '.uc-ned')
        assert 'Rayı uzatın' in _metin(sivi, '.uc-care')
    assert 'perde' in _metin(sivi, '.uc-calk')


def test_mach2_ustunde_iki_tepe_ve_kiyaslar(sivi):
    """3.1.0 (Z4/K7): varsayılan eğrinin tepesi, neredeyse sabit katsayının
    tepesi ve yayımlanmış kıyaslar birlikte yazar; ekran tek istek atar."""
    istek = [g for u, g in sivi.y.istek if u == ALTI]
    assert all('drag_curve' not in g for g in istek)
    tepe, mach, sabit = sivi.evaluate(
        '() => { const Y = HRMAUcus.durum().U.tam, S = Y.summary; return '
        '[S.apogee, S.max_mach, Y.supersonic_drag.constant_cd_apogee_m]; }')
    assert mach > 2 and sabit < tepe
    assert f'{_tr(sabit / 1000, 2)} km' in _metin(sivi, '.uc-ned')
    assert f'{_tr(sabit / 1000, 2)} km' in _metin(sivi, '.uc-son')
    assert f'tepe {_tr(tepe / 1000, 2)} km' in _metin(sivi, '.uc-huk h2')
    ned = _metin(sivi, '.uc-ned')
    assert '%5–7 fazla' in ned
    # beş kıyasın tamamı "Dayanak" bölümünde
    day = sivi.evaluate("() => document.querySelector('.uc-uy').textContent")
    assert f'En büyük Mach {_tr(mach, 1)}.' in day and '%17' in day
    assert 'dört hesabında yaklaşık %1 eksik' in day


def test_perde_yetmeyince_care_yine_perde_demez(tarayici, kayit):
    """Hibrit örneğinde perde aralığı kapatmıyor: ekran bunu yazar. Öneri
    halka koymuyorsa perde düğmesi de çıkmaz (söz ile düğme çelişmez)."""
    s = _ac(tarayici, kayit, 'hybrid')
    h = _u(s)['tam']['calkanti']['slosh_stability']
    oneri = any((t.get('oneri') or {}).get('halka_sayisi', 0) > 0 for t in
                ((h.get('bafl_onerisi') or {}).get('nominal') or {}).get(
                    'tanklar') or [])
    assert s.locator('.uc-perde').count() == int(oneri)
    if oneri:
        # çare, önerinin aralığı kapatıp kapatmadığını baştan söyler
        kapatir = s.evaluate('() => HRMAUcus.model.perdeKapatir('
                             'HRMAUcus.durum().U.tam)')
        assert ('perdeleri tanka koyun' if kapatir else 'Perdeler yetmiyor.'
                ) in _metin(s, '.uc-care')
        s.click('.uc-perde')
        _bitti(s)
        h = _u(s)['tam']['calkanti']['slosh_stability']
    assert h['genel_hukum'] == 'CALKANTI_KAYNAKLI_KARARSIZLIK'
    assert _metin(s, '.uc-care').startswith('Perdeler yetmiyor.')
    assert ' 0 halka' not in _metin(s, '.uc-calk')
    assert s.hatalar == []
    s.context.close()


def test_perdeler_sokulunce_istek_eskisine_doner(sivi):
    sivi.y.istek = []
    sivi.click('.uc-perde')
    _bitti(sivi)
    assert 'perde_dizileri' not in dict(sivi.y.istek)[ALTI]['calkanti']


def test_sivida_parasut_bosken_yorunge_govdesi_eskisi(sivi):
    assert not any(k.startswith('parachute') for k in
                   dict(sivi.y.istek)[YOR])
    # alan yazılınca iniş hızı aynı uçtan gelir; silinince gövde eskisidir
    sivi.click('.uc-git')
    assert sivi.evaluate('document.activeElement.id') == 'parachute_area'
    sivi.fill('#parachute_area', '40')
    sivi.click('[data-is=ucur]')
    _bitti(sivi)
    assert dict(sivi.y.istek)[YOR]['parachute_area'] == 40
    r = _u(sivi)['hizli']['recovery']
    assert r['deployed'] is True
    assert _tr(r['landing_velocity_m_s'], 1) + ' m/s' in _metin(
        sivi, '.uc-son')
    sivi.fill('#parachute_area', '')
    sivi.click('[data-is=ucur]')
    _bitti(sivi)
    assert not any(k.startswith('parachute') for k in
                   dict(sivi.y.istek)[YOR])


def test_saha_yuksekligi_iki_ucusun_da_baslangicidir(tarayici, kayit,
                                                     kati_dosyasi):
    """0 m iken gövdeler alansızdır; yükseklik girilince iki uçuş da oradan
    başlar, tepe yerden ve denizden yazılır; sınır dışı değer uçmaz."""
    s = _ac(tarayici, kayit, 'solid')
    assert s.input_value('#uc_saha_m') == '0'
    g = dict(s.y.istek)
    assert 'launch_altitude' not in g[ALTI]
    assert 'trajectory_start_altitude' not in g[YOR]
    assert 'deniz' not in s.inner_text('.uc-huk h2')
    ilk = s.evaluate('HRMAUcus.durum().U.tam.summary.apogee')
    s.fill('#uc_saha_m', '1500')
    s.click('[data-is=ucur]')
    _bitti(s)
    g = dict(s.y.istek)
    assert g[ALTI]['launch_altitude'] == 1500
    assert g[YOR]['trajectory_start_altitude'] == 1500
    o = s.evaluate('HRMAUcus.durum().U.tam.summary')
    assert o['launch_site_elevation_m'] == 1500 and o['apogee'] > ilk
    km = [('%.2f' % (v / 1000)).replace('.', ',')
          for v in (o['apogee'], o['apogee'] + 1500)]
    assert 'tepe yerden %s km, denizden %s km' % tuple(km) \
        in s.inner_text('.uc-huk h2')
    assert 'Tepe, deniz seviyesinden' in s.inner_text('.uc-son')
    s.y.istek = []
    for kotu in ('5001', '-1'):
        s.fill('#uc_saha_m', kotu)
        s.click('[data-is=ucur]')
        s.wait_for_function("document.querySelector('.uc-ned').textContent"
                            ".includes('5000')")
        assert '0 ile 5000 m' in s.inner_text('.uc-ned')
        assert s.y.istek == []
        assert s.evaluate('document.activeElement.id') == 'uc_saha_m'
    s.fill('#uc_saha_m', '800')
    s.evaluate('() => document.querySelector("details.menu").open = true')
    with s.expect_response('**/api/projects/save') as r:
        s.click('[data-is=kaydet]')
    assert r.value.ok
    s.reload()
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)
    assert s.input_value('#uc_saha_m') == '800'
    _bitti(s)
    assert dict(s.y.istek)[ALTI]['launch_altitude'] == 800
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('w', [1440, 1280, 720])
@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_yerlesim_tasma_kucuk_yazi_ham_anahtar_yok(tarayici, kayit, w, dil):
    s = _ac(tarayici, kayit, 'hybrid' if w == 1280 else 'solid', w=w, dil=dil)
    for g in ('ucus', 'arac'):
        s.evaluate('g => HRMAUcus.gorunum(g)', g)
        s.evaluate('() => document.querySelectorAll(".gr>button'
                   '[aria-expanded=false]").forEach(b => b.click())')
        d = s.evaluate('''() => {
          const gor = e => { const r = e.getBoundingClientRect(), c =
              getComputedStyle(e); return r.width > 1 && r.height > 1 &&
              c.visibility !== "hidden" && !e.closest(".gizli,.uc-eski"); },
            k = [], w = document.createTreeWalker(document.getElementById(
              "ekran"), NodeFilter.SHOW_TEXT);
          let n, m = ""; while ((n = w.nextNode())) {
            const e = n.parentElement; if (!n.data.trim() || !gor(e)) continue;
            m += n.data + "\\n";
            if (parseFloat(getComputedStyle(e).fontSize) < 12)
              k.push(n.data.trim()); }
          return {tasma: document.documentElement.scrollWidth - innerWidth,
                  kucuk: k, metin: m}; }''')
        assert d['tasma'] <= 0 and d['kucuk'] == []
        assert not re.search(r'\bui\.|\bsixdof\.|undefined|NaN|\bnull\b',
                             d['metin']), d['metin']
        yabanci = r'\b(Fins|Launch|Speed|Altitude|Landing|Apogee)\b' \
            if dil == 'tr' else r'[çğışÇĞİŞ]|\bve\b'
        govde = d['metin'].replace(ORNEK['solid'], '').replace(
            ORNEK['hybrid'], '')
        assert not re.search(yabanci, govde), re.findall(
            r'.*(?:' + yabanci + ').*', govde)[:5]
    assert s.hatalar == []
    s.context.close()

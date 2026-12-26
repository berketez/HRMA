"""Uçuş ekranının Yörünge görünümü gerçek tarayıcıda (ucus/yorunge.js).

Motor, uçuş ve yörünge gerçekten çözülür; ekrandaki sayı aynı isteğin
yanıtıyla kıyaslanır. Örnek katı motor: hesabı en kısa olan.
"""
import json
import math
import os
import re
from pathlib import Path

import pytest

from .test_ui_ucus_ekran import _ac, _metin, _tr
from .test_ui_ucus_govde import ORNEK, SABIR_S

KOK = Path(__file__).resolve().parents[2]
JS = (KOK / 'hrma/static/ui/js/ucus/yorunge.js').read_text(encoding='utf-8')
SOZLUK = (KOK / 'hrma/static/ui/i18n/i18n_ui_yorunge.js').read_text(encoding='utf-8')
KUTU = '.uc-ek[data-ek=yorunge]'
SEC = '''([s, v]) => { const e = document.querySelector(s); e.value = v;
  e.dispatchEvent(new Event("change", {bubbles: true})); }'''


@pytest.fixture(scope='module')
def kayit():
    return {}


def _bekle(s):
    s.wait_for_function('() => { const d = HRMAYorunge.durum(); '
                        'return !d.kosuyor && (d.y || d.hata); }',
                        timeout=SABIR_S * 1000)
    return s.evaluate('() => { const d = HRMAYorunge.durum(); '
                      'return d.y || d.hata; }')


def _ac_yorunge(tarayici, kayit, **ek):
    s = _ac(tarayici, kayit, 'solid', **ek)
    s.istekler = []
    s.on('request', lambda r: s.istekler.append(json.loads(r.post_data))
         if r.url.endswith('/api/orbit-insertion') else None)
    s.click('.uc-gorn [data-k=yorunge]')
    return s


def _hesapla(s):
    """Düğmeye basar; (istek gövdesi, yanıt)."""
    with s.expect_response('**/api/orbit-insertion', timeout=SABIR_S * 1000) as r:
        s.click('.yo-gir footer .dug')
    return json.loads(r.value.request.post_data), _bekle(s)


@pytest.fixture(scope='module')
def ekran(tarayici, kayit):
    s = _ac_yorunge(tarayici, kayit)
    _bekle(s)
    yield s
    # 422, sınamanın bilerek gönderdiği bozuk girdidir
    assert [h for h in s.hatalar if '422' not in h] == []
    s.context.close()


def _bastan(s, durum='pegasus'):
    s.evaluate("() => HRMAUcus.gorunum('yorunge')")
    for a in ('yapi', 'yuk'):
        s.fill(f'#yo_{a}', '')
    s.evaluate('() => document.activeElement.blur()')
    s.click('.yo-ates [data-k=best]')
    s.evaluate(SEC, ['#yo_durum', durum])


def test_gorunum_acilir_ve_hukum_yanitin_sayisini_yazar(ekran):
    s = ekran
    g, y = s.istekler[0], s.evaluate('() => HRMAYorunge.durum().y')
    # kütleler uçuş formundan, başlangıç yayımlanmış Pegasus XL durumundan
    assert g['stage'] == {'payload_mass_kg': 3, 'structure_mass_kg': 2.3}
    assert g['start'] == {'altitude_m': 736200, 'speed_m_s': 4566,
                          'speed_frame': 'inertial', 'flight_path_angle_deg': 2.2}
    assert g['target'] == {'perigee_km': 741, 'apogee_km': 741}
    assert 'Pegasus User\'s Guide' in _metin(s, '.yo-kay')
    v = y['verdict']
    assert v['code'] == 'suborbital'
    h, d = y['suborbital']['highest_altitude_km'], -v['margin']['delta_v_m_s']
    assert _metin(s, '.yo-huk h2') == (
        f"Yörüngeye girmez: en çok {_tr(h, 0)} km'ye çıkar ve geri düşer, "
        f"eksik hız {_tr(d, 0)} m/s")
    alt = _metin(s, '.yo-ned')
    for k in ('needed_to_target_m_s', 'available_m_s'):
        assert _tr(y['delta_v'][k], 0) + ' m/s' in alt, alt
    assert _metin(s, '.yo-enc dd') == 'Yok'
    # uçuşun kendi formu, hükmü ve sağ sütunu bu görünümde yok
    for q in ('.uc>.sol', '.uc>.sagp', '.uc-huk'):
        assert not s.locator(q).is_visible(), q
    sag = _metin(s, '.yo-sag')
    b, m = y['burnout'], y['mass']
    for t in (_tr(b['time_s'], 1) + ' s', _tr(b['speed_inertial_m_s'], 0) + ' m/s',
              _tr(m['engine_dry_kg'], 2) + ' kg', _tr(m['propellant_kg'], 2) + ' kg',
              'yerin ' + _tr(-y['orbit']['perigee_km'], 0) + ' km altı'):
        assert t in sag, (t, sag)
    assert s.locator('.yo-yok li').count() == len(y['not_modelled'])


def test_cizim_yanitin_yoluyla_ayni_olcekte(ekran):
    s = ekran
    _bastan(s)
    if s.evaluate('() => HRMAYorunge.durum().eski'):
        _hesapla(s)
    y = s.evaluate('() => HRMAYorunge.durum().y')
    for bak in ('yakin', 'tum'):
        s.click(f'.yo-bak [data-k={bak}]')
        c = s.evaluate('''() => { const v = document.querySelector('.yo-sahne svg'),
          n = (e, a) => +e.getAttribute(a);
          return {k: +v.dataset.k, r: +v.dataset.r, yer: [+v.dataset.cx, +v.dataset.cy],
            p: Object.fromEntries([...v.querySelectorAll('circle[data-p]')].map(
              e => [e.dataset.p, [n(e, 'cx'), n(e, 'cy')]]))}; }''')
        x0, y0 = c['yer']
        # yerin çizgisi aynı merkez ve ölçekle: tepesi R·k yukarıda
        ust = s.evaluate('''() => { const e = document.querySelector('.yo-sahne .yer');
          return e.tagName === 'circle' ? e.cy.baseVal.value - e.r.baseVal.value
            : Math.min(...e.getAttribute('d').match(/-?[\\d.]+ -?[\\d.]+/g).map(q => +q.split(' ')[1])); }''')
        assert ust == pytest.approx(y0 - c['r'] * c['k'], abs=.6)

        def irtifa(ad):
            p = next(v for k, v in c['p'].items() if ad in k.split())
            return math.hypot(p[0] - x0, p[1] - y0) / c['k'] - c['r']
        pay = .3 / c['k']                       # koordinatın yazıldığı basamak
        assert irtifa('dusus') == pytest.approx(0, abs=pay + 2)
        assert irtifa('son') == pytest.approx(y['burnout']['altitude_m'] / 1e3, abs=pay + 1)
        assert s.locator('.yo-sahne text[data-et=dusus]').count() == 1
    s.click('.yo-bak [data-k=yakin]')
    # eğride seçilen an çizimde ve öteki eğrilerde aynı örnektir
    g = s.locator('[data-g=irtifa] [data-cz]')
    g.focus()
    g.press('ArrowLeft')
    i = s.evaluate('() => HRMAYorunge.durum().sec')
    q = y['series']
    assert i == len(q['time_s']) - 2
    assert _metin(s, '[data-g=hiz] header b') == _tr(q['speed_inertial_m_s'][i], 0) + ' m/s'
    assert _tr(q['altitude_m'][i] / 1e3, 1) + ' km' in _metin(s, '.yo-oku')


def test_girdi_degisince_istek_degisir_ve_eski_sonuc_soluklasir(ekran):
    s = ekran
    _bastan(s)
    if s.evaluate('() => HRMAYorunge.durum().eski'):
        _hesapla(s)
    s.fill('#yo_v', '7600')
    s.fill('#yo_h', '200')
    s.fill('#yo_aci', '0')
    s.fill('#yo_hp', '183')
    s.fill('#yo_ha', '186')
    s.fill('#yo_yuk', '1.5')
    s.click('.yo-ates [data-k=start]')
    assert s.locator('#yo_durum').input_value() == 'elle'
    assert s.evaluate('() => HRMAYorunge.durum().eski') is True
    assert 'Girdiler değişti' in _metin(s, '.yo-ned')
    assert 'eski' in s.locator('.yo-orta').get_attribute('class')
    g, y = _hesapla(s)
    assert g['start']['altitude_m'] == 200000 and g['start']['speed_m_s'] == 7600
    assert g['start']['flight_path_angle_deg'] == 0
    assert g['ignition'] == {'mode': 'start'}
    assert g['target'] == {'perigee_km': 183, 'apogee_km': 186}
    assert g['stage'] == {'payload_mass_kg': 1.5, 'structure_mass_kg': 2.3}
    # bu başlangıçta örnek katı motor yörüngeye giriyor
    assert y['verdict']['code'] == 'orbit'
    o = y['orbit']
    assert _metin(s, '.yo-huk h2') == (f"Yörüngeye girer: {_tr(o['perigee_km'], 0)} × "
                                       f"{_tr(o['apogee_km'], 0)} km")
    assert y['max_payload']['status'] == 'ok'
    assert _metin(s, '.yo-enc dd').endswith(' kg')
    assert float(_metin(s, '.yo-enc dd')[:-3].replace(',', '.')) == pytest.approx(
        y['max_payload']['kg'], abs=.06)
    # sonucu bağlayan uyarılar hükmün altında
    for w in y['warnings']:
        yer = '.yo-uy' if w['severity'] == 'info' else '.yo-care'
        assert s.locator(f"{yer} [data-kod={w['code']}]").count() == 1, w['code']
    # girdiler geri alınınca sonuç yeniden günceldir
    s.fill('#yo_yuk', '2')
    assert s.evaluate('() => HRMAYorunge.durum().eski') is True
    s.fill('#yo_yuk', '1.5')
    assert s.evaluate('() => HRMAYorunge.durum().eski') is False


def test_ret_okunur_cumle_ve_dil_degisince_girdiler_kalir(ekran):
    s = ekran
    _bastan(s)
    s.fill('#yo_h', '10')
    _g, h = _hesapla(s)
    assert h['kod'] == 422
    assert _metin(s, '.yo-huk h2') == 'Yörünge hesaplanamadı'
    assert _metin(s, '.yo-ned') == 'İrtifa en az 50 km olmalı.'
    assert 'dg' in s.locator('[data-al=h]').get_attribute('class').split()
    s.evaluate("() => I18N.setLang('en')")
    s.wait_for_function("() => document.querySelector('.yo-huk h2').textContent"
                        " === 'The orbit could not be calculated'")
    assert _metin(s, '.yo-ned') == 'Altitude must be at least 50 km.'
    assert s.locator('#yo_h').input_value() == '10'
    s.fill('#yo_h', '736.2')
    s.fill('#yo_yuk', '2.5')
    _g, y = _hesapla(s)
    d = -y['verdict']['margin']['delta_v_m_s']
    assert _metin(s, '.yo-huk h2').endswith(f'short by {d:.0f} m/s')
    s.evaluate("() => I18N.setLang('tr')")
    s.wait_for_function("() => document.querySelector('.yo-huk h2').textContent"
                        ".startsWith('Yörüngeye girmez')")
    assert s.locator('#yo_yuk').input_value() == '2.5'
    assert s.locator('#yo_durum').input_value() == 'elle'
    assert s.evaluate('() => HRMAYorunge.durum().eski') is False
    metin = s.locator(KUTU).inner_text()
    assert 'ui.yor.' not in metin and 'undefined' not in metin


def test_kendi_ucusunun_tepesi(ekran):
    s = ekran
    _bastan(s)
    dugme = s.locator('.yo-kendi')
    assert dugme.is_disabled()
    assert '50 km ve üstünden başlar' in _metin(s, '.yo-kn')
    # uçuş yokken yönlendirme
    s.evaluate('''() => { const U = HRMAUcus.durum().U; window.sakli = U.tam;
      delete U.tam; HRMAUcus.gorunum('yorunge'); }''')
    assert dugme.is_disabled()
    assert 'Önce Uçuş görünümünde aracı uçurun' in _metin(s, '.yo-kn')
    # örnek aracın tepesi alçak: yalnız tepe irtifası yükseltilir, hız ve yön uçuşun
    w = s.evaluate('''() => { const U = HRMAUcus.durum().U, t = window.sakli;
      U.tam = Object.assign({}, t, {summary: Object.assign({}, t.summary,
        {apogee: 90000, apogee_msl_m: 90100})}); HRMAUcus.gorunum('yorunge');
      const M = HRMAUcus.model, q = M.tamSeri(U.tam);
      return q.hiz3[M.enYakin(q.t, t.summary.apogee_time)]; }''')
    dugme.click()
    assert s.locator('#yo_durum').input_value() == 'ucus'
    assert s.locator('#yo_h').input_value() == '90.1'
    # yere göre hız: enlem sorulur, sorulmadan hesap başlamaz
    s.fill('#yo_v', s.locator('#yo_v').input_value())
    s.evaluate(SEC, ['#yo_durum', 'ucus'])
    assert s.locator('.yo-gir footer .dug').is_disabled()
    s.fill('#yo_enlem', '40')
    g, _y = _hesapla(s)
    assert g['start']['speed_frame'] == 'earth_relative'
    assert g['start']['altitude_m'] == 90100 and g['start']['latitude_deg'] == 40
    assert g['start']['speed_m_s'] == pytest.approx(math.hypot(w[0], w[1]), abs=.06)
    assert g['start']['azimuth_deg'] == pytest.approx(
        math.degrees(math.atan2(w[0], w[1])) % 360, abs=.06)
    s.evaluate('() => { HRMAUcus.durum().U.tam = window.sakli; }')


def test_formdaki_kutle_degisince_sonuc_bayat(ekran):
    s = ekran
    _bastan(s)
    if s.evaluate('() => HRMAYorunge.durum().eski || !HRMAYorunge.durum().y'):
        _hesapla(s)
    s.evaluate("() => HRMAUcus.gorunum('ucus')")
    s.fill('#sd_payload_m', '4')
    s.evaluate("() => HRMAUcus.gorunum('yorunge')")
    assert s.locator('#yo_yuk').input_value() == '4'
    assert s.evaluate('() => HRMAYorunge.durum().eski') is True
    # elle yazılan yük formdakini izlemez; tek düğmeyle geri dönülür
    s.fill('#yo_yuk', '6')
    s.click('.yo-form')
    assert s.locator('#yo_yuk').input_value() == '4'
    s.evaluate("() => HRMAUcus.gorunum('ucus')")
    s.fill('#sd_payload_m', '3')
    s.evaluate("() => HRMAUcus.gorunum('yorunge')")
    assert s.evaluate('() => HRMAYorunge.durum().eski') is False


def test_hiz_butcesi_yanitin_paylariyla_orantili(ekran):
    s = ekran
    _bastan(s)
    if s.evaluate('() => HRMAYorunge.durum().eski || !HRMAYorunge.durum().y'):
        _hesapla(s)
    d = s.evaluate('() => HRMAYorunge.durum().y.delta_v')
    c = s.evaluate('''() => Object.fromEntries([...document.querySelectorAll('.yo-cub i')].map(
      e => [e.dataset.pay || e.className, e.getBoundingClientRect().width]))''')
    # iki uzun parça: kazanılan hız ⟷ hedefe eksik kalan (kalan pikseller boşluk ve ince parçalar)
    eksik = d['needed_to_target_m_s'] - d['available_m_s']
    assert c['eks'] / c['gained'] == pytest.approx(eksik / d['gained_m_s'], rel=.03)
    assert _tr(eksik, 0) + ' m/s eksik' in _metin(s, '.yo-dv header p')
    # 120 km üstünde sürükleme hesaba girmez: sıfır değil "hesaplanmadı" yazılır
    assert _metin(s, '.yo-dl [data-pay=drag] dd') == 'hesaplanmadı'


def test_kosan_istek_durdurulur(ekran):
    s = ekran
    _bastan(s)
    s.fill('#yo_yuk', '1.25')
    bekleyen = []
    s.route('**/api/orbit-insertion', lambda r: bekleyen.append(r))
    s.click('.yo-gir footer .dug')
    s.wait_for_function('() => HRMAYorunge.durum().kosuyor')
    dug = s.locator('.yo-gir footer .dug')
    assert re.match(r'Durdur \(\d+ s\)', dug.inner_text())
    dug.click()
    s.wait_for_function('() => !HRMAYorunge.durum().kosuyor')
    assert dug.inner_text() == 'Yörüngeyi hesapla'
    s.unroute('**/api/orbit-insertion')
    _g, y = _hesapla(s)
    assert y['mass']['payload_kg'] == 1.25


def test_projeye_yazilir_ve_geri_gelir(tarayici, kayit):
    s = _ac_yorunge(tarayici, kayit)
    _bekle(s)
    yol = Path(os.environ['HRMA_PROJECTS_DIR']) / (ORNEK['solid'] + '.hrma')
    ilk = yol.read_text(encoding='utf-8')

    def kaydet():
        with s.expect_response(lambda r: '/api/projects' in r.url
                               and r.request.method in ('POST', 'PUT')):
            s.evaluate("() => document.querySelector('[data-is=kaydet]').click()")
        return json.loads(yol.read_text(encoding='utf-8'))['inputs']['dynamic']['flight']
    try:
        # hiçbir girdi değişmediyse kayda alan eklenmez
        assert 'yorunge' not in kaydet()
        s.evaluate(SEC, ['#yo_durum', 's4b'])
        s.fill('#yo_yuk', '1.75')
        s.fill('#yo_ha', '300')
        s.click('.yo-ates [data-k=apogee]')
        assert kaydet()['yorunge'] == {'durum': 's4b', 'yuk': 1.75, 'ha': 300,
                                       'ates': 'apogee'}
        s.context.close()
        s = _ac_yorunge(tarayici, kayit)
        _bekle(s)
        assert s.locator('#yo_durum').input_value() == 's4b'
        assert s.locator('#yo_yuk').input_value() == '1.75'
        assert s.locator('#yo_ha').input_value() == '300'
        assert s.locator('.yo-ates [aria-pressed=true]').get_attribute('data-k') == 'apogee'
        assert s.istekler[0]['target'] == {'perigee_km': 183, 'apogee_km': 300}
        assert s.istekler[0]['ignition'] == {'mode': 'apogee'}
        assert s.hatalar == []
    finally:
        yol.write_text(ilk, encoding='utf-8')
        s.context.close()


@pytest.mark.parametrize('durum', ['girmez', 'girer'])
@pytest.mark.parametrize('w,h', [(1440, 900), (1280, 720), (820, 900)])
def test_yerlesim_tasmaz(ekran, durum, w, h):
    s = ekran
    _bastan(s)
    if durum == 'girer':
        for a, v in (('v', 7600), ('h', 200), ('aci', 0), ('hp', 183), ('ha', 186)):
            s.fill(f'#yo_{a}', str(v))
    if s.evaluate('() => HRMAYorunge.durum().eski'):
        _hesapla(s)
    assert s.evaluate('() => HRMAYorunge.durum().y.verdict.reached_target') is (
        durum == 'girer')
    s.set_viewport_size({'width': w, 'height': h})
    s.wait_for_timeout(300)
    r = s.evaluate('''q => { const k = document.querySelector(q), o = [];
      k.querySelectorAll('*').forEach(e => { if (e.closest('svg') || !e.offsetParent
        || getComputedStyle(e).display === 'inline') return;
        if (e.clientWidth && e.scrollWidth > e.clientWidth + 1)
          o.push([e.className || e.tagName, e.textContent.trim().slice(0, 40)]); });
      const t = [...k.querySelectorAll('.yo-sahne text')].map(e => e.getBoundingClientRect()),
        c = []; t.forEach((a, i) => t.slice(i + 1).forEach(b => { if (a.left < b.right
          && a.right > b.left && a.top < b.bottom - 3 && a.bottom - 3 > b.top) c.push(i); }));
      k.querySelectorAll('.yo-gr figure').forEach(f => { const m = [...f.querySelectorAll(
        'text[text-anchor=end]:not(.ad)')].map(e => e.textContent);
        if (new Set(m).size !== m.length) c.push(f.dataset.g + ' ' + m); });
      return {o, c, sayfa: document.documentElement.scrollWidth - innerWidth}; }''', KUTU)
    s.set_viewport_size({'width': 1440, 'height': 900})
    assert r == {'o': [], 'c': [], 'sayfa': 0}


# --- Tarayıcısız bekçiler -----------------------------------------------------

def _diller():
    en, tr = SOZLUK.split('        tr: {')
    return [dict(re.findall(r'"(ui\.[\w.]+)": "((?:[^"\\]|\\.)*)"', p)) for p in (en, tr)]


def test_sozluk_iki_dilde_tam():
    en, tr = _diller()
    assert set(en) == set(tr) and len(en) > 150
    yer = re.compile(r'\{(\w+)\}')
    assert [k for k in en if set(yer.findall(en[k])) != set(yer.findall(tr[k]))] == []
    eksik = [k for k in re.findall(r"TF?\('(ui\.yor\.[\w.]+)'", JS)
             if not k.endswith('.') and k not in en]
    assert eksik == []


def test_sunucunun_her_kodu_sozlukte():
    import ast
    en, _tr2 = _diller()
    agac = ast.parse((KOK / 'hrma/analysis/orbit_insertion.py').read_text(encoding='utf-8'))
    kod = set()
    for n in ast.walk(agac):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.args \
                and isinstance(n.args[0], ast.Constant):
            kod |= {(n.func.id, n.args[0].value)}
    ret = {k for f, k in kod if f in ('OrbitInputError', '_refuse')} | {'orbit_not_solved'}
    # invalid_input alan alan yazılır; invalid_request ekrandan gelemez (gövde hep nesne)
    assert {k for k in ret - {'invalid_input', 'invalid_request'}
            if f'ui.yor.ret.{k}' not in en} == set()
    cumle = {k for f, k in kod if f == '_say'}
    assert len(cumle) > 15
    assert {k for k in cumle if not any(f'ui.yor.{o}.{k}' in en for o in 'umv')} == set()


def test_en_alcak_baslangic_sunucununkiyle_ayni():
    from hrma.analysis.orbit_insertion import MIN_START_ALTITUDE_M
    assert float(re.search(r'EN_AZ_KM = (\d+)', JS).group(1)) * 1000 == MIN_START_ALTITUDE_M

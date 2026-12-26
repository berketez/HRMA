"""3.1.0 (H9) — yeni hibrit ekranında kullanıcının beyanı projede kalır.

Yazılan plaka kalınlığı ve basınç düşümü kaydedilip açılınca Hesapla gövdesi
kayıttan öncekiyle aynıdır; kökeni kayıtsız (3.1.0 öncesi) dosyada kalınlık
beyansız kalır. Hesap koşmaz: gövde ekranın kendi kurucusundan okunur.
"""
import json
from urllib.parse import quote

BEYAN = ('plate_thickness', 'plate_thickness_source', 'pressure_drop',
         'pressure_drop_source', 'design_config_fields')
YAZ = """(a) => Object.entries(a).forEach(([id, v]) => {
  const e = document.getElementById(id); e.value = v;
  ['input', 'change'].forEach(o => e.dispatchEvent(new Event(o, {bubbles: true}))); })"""


def _ac(tarayici, proje=None):
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    # yalnız form sınanır: çözücü çağrıları kesilir
    s.route('**/calculate', lambda r: r.abort())
    s.goto(taban + '/yeni/hibrit'
           + ('?project=' + quote(proje) if proje else ''))
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=60000)
    s.wait_for_timeout(1500)
    return s


def _govde(s):
    g = s.evaluate('() => JSON.parse(JSON.stringify(getFormData()))')
    return {k: g.get(k) for k in BEYAN}


def _kaydet(s, ad, belge):
    assert s.evaluate("""async ([n, p]) => (await fetch('/api/projects/save', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name: n, payload: p, overwrite: true})})).status""",
                      [ad, dict(belge, name=ad)]) == 200


def test_beyan_kayit_ve_acilistan_sonra_ayni(tarayici):
    s = _ac(tarayici)
    s.evaluate(YAZ, {'plate_thickness': '9', 'pressure_drop_percent': '35'})
    once = _govde(s)
    assert once['plate_thickness_source'] == once['pressure_drop_source'] \
        == 'user'
    # ekranın kendi kayıt yolu: Farklı kaydet penceresi
    with s.expect_response(lambda r: r.url.endswith('/api/projects/save')) as y:
        s.keyboard.press('Escape')
        s.evaluate("() => document.querySelector('[data-is=farkli]').click()")
        s.wait_for_selector('dialog[open] input')
        s.fill('dialog[open] input', 'H9 beyan')
        s.click('dialog[open] .dug.ana')
    belge = json.loads(y.value.request.post_data)['payload']
    k = belge['inputs']['dynamic']['field_sources']
    assert k['plate_thickness'] == k['pressure_drop_percent'] == 'user'
    del belge['inputs']['dynamic']['field_sources']
    _kaydet(s, 'H9 eski', belge)
    assert s.hatalar == []
    s.context.close()
    s = _ac(tarayici, 'H9 beyan')
    assert _govde(s) == once
    s.context.close()
    s = _ac(tarayici, 'H9 eski')
    g = _govde(s)
    assert g['plate_thickness'] == 9 and g['plate_thickness_source'] is None
    assert g['pressure_drop_source'] == 'project_file'
    s.context.close()

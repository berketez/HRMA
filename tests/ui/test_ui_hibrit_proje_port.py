"""V310 T4: port düzenli hibrit projesi kaydet → aç → hesapla (H8'in P4'ü).

Halka, çift D ve yıldız: ekranın kendi kayıt yolu, gerçek ``/calculate``.
Açılan projede bütün form alanları ve Hesapla gövdesi kayıttan öncekiyle
aynıdır; yanıtın bütün sayıları bağıl 1e-12 içinde aynıdır.
"""
from urllib.parse import quote

import pytest

DUZEN = {
    'circular_ring': {'grain_count': '6', 'grain_center_port_ratio': '1'},
    'double_d': {'grain_fillet_radius_mm': '3'},
    'star': {'grain_points': '5', 'grain_valley_ratio': '0.5',
             'grain_fillet_radius_mm': '3'}}
YAZ = """(a) => Object.entries(a).forEach(([id, v]) => {
  const e = document.getElementById(id); e.value = v;
  ['input', 'change'].forEach(o => e.dispatchEvent(new Event(o, {bubbles: true}))); })"""
ALANLAR = """() => Object.fromEntries([...document.querySelectorAll(
  '.sol input[id], .sol select[id], .sol textarea[id]')]
  .map(e => [e.id, e.type === 'checkbox' ? e.checked : e.value]))"""
#: Koşuya özgü alanlar: kimlik ve süre, motorun sayısı değil.
KOSU = ('identity', 'trace_id', 'timestamp', 'solver_wall_time_s', 'validity')


def _ac(tarayici, proje):
    b, taban = tarayici
    s = b.new_context(viewport={'width': 1440, 'height': 900}).new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(f'{taban}/yeni/hibrit?project={quote(proje)}', timeout=120000)
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=120000)
    s.wait_for_load_state('networkidle', timeout=120000)
    s.wait_for_timeout(800)
    return s


def _hesapla(s):
    s.evaluate("location.hash = 'calisma'")
    with s.expect_response('**/calculate', timeout=240000) as y:
        s.click('#hesapla')
    assert y.value.status == 200, y.value.text()[:300]
    return y.value.request.post_data_json, y.value.json()


def _ayni(a, b):
    """Aynı değer: sayıysa sayı olarak ('125.130' ile '125.13' aynıdır)."""
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return a == b


def _sayilar(o, yol=''):
    if isinstance(o, dict):
        for k, v in o.items():
            if k not in KOSU:
                yield from _sayilar(v, f'{yol}.{k}')
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _sayilar(v, f'{yol}[{i}]')
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield yol, o


@pytest.mark.parametrize('sekil', list(DUZEN))
def test_layout_project_opens_with_every_field_and_the_same_numbers(
        tarayici, sekil):
    s = _ac(tarayici, 'Example Hybrid N2O-HTPB 3kN')
    s.evaluate(YAZ, dict(DUZEN[sekil], grain_shape=sekil,
                         residual_web_thickness='2'))
    govde1, yanit1 = _hesapla(s)
    assert govde1['grain_shape'] == sekil
    # Boş ve dolu araç kütlesi motorun kütlesinden türer: hesaptan sonra okunur.
    s.wait_for_function("!document.querySelector('#hesapla').disabled",
                        timeout=120000)
    s.wait_for_timeout(500)
    alan1 = s.evaluate(ALANLAR)
    ad = f'T4 {sekil}'
    with s.expect_response(lambda r: r.url.endswith('/api/projects/save'),
                           timeout=60000) as k:
        s.evaluate("() => document.querySelector('[data-is=farkli]').click()")
        s.wait_for_selector('dialog[open] input')
        s.fill('dialog[open] input', ad)
        s.click('dialog[open] .dug.ana')
    assert k.value.ok
    s.context.close()

    s = _ac(tarayici, ad)
    alan2 = s.evaluate(ALANLAR)
    assert {i: (v, alan2.get(i)) for i, v in alan1.items()
            if not _ayni(v, alan2.get(i)) and i != 'motor_name'} == {}
    govde2, yanit2 = _hesapla(s)
    assert {a: (govde1.get(a), govde2.get(a))
            for a in govde1.keys() | govde2.keys()
            if govde1.get(a) != govde2.get(a)} == {}
    a, b = dict(_sayilar(yanit1)), dict(_sayilar(yanit2))
    assert a.keys() == b.keys()
    assert {y: (a[y], b[y]) for y in a
            if a[y] != pytest.approx(b[y], rel=1e-12, nan_ok=True)} == {}
    assert yanit2['motor']['grain_design']['port_layout']['shape'] == sekil
    assert s.hatalar == []
    s.context.close()

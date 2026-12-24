"""3.1.0 (T18): formda oksitleyici değişince HTPB'nin gerileme çifti de değişir.

Eski ve yeni hibrit sayfası gerçek tarayıcıda sürülür. Sayılar kaynaktan
(Doran: 1,876e-4 / 0,347; Zilliac & Karabeyoglu: 3,043e-5 / 0,681).
"""
import pytest

N2O, OKSIJEN = (1.876e-4, 0.347), (3.043e-5, 0.681)
AC = """() => { document.querySelectorAll('.gr .ic').forEach(e => { e.hidden = false; });
  for (const id of ['regression_a', 'regression_n', 'oxidizer_type'])
    for (let e = document.getElementById(id); e; e = e.parentElement)
      if (getComputedStyle(e).display === 'none')
        e.style.setProperty('display', 'block', 'important'); }"""


@pytest.fixture(params=['/hybrid', '/yeni/hibrit'])
def sayfa(tarayici, request):
    b, taban = tarayici
    s = b.new_page()
    s.goto(taban + request.param)
    if request.param.startswith('/yeni'):
        s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    s.wait_for_load_state('networkidle')
    s.evaluate(AC)
    yield s
    s.close()


def _cift(s):
    return tuple(float(s.input_value('#regression_' + k)) for k in 'an')


def _sec(s, alan, deger):
    s.select_option('#' + alan, deger)
    s.wait_for_load_state('networkidle')
    s.wait_for_timeout(200)


def test_oksitleyici_degisince_cift_de_degisir_ve_geri_doner(sayfa):
    assert _cift(sayfa) == N2O
    _sec(sayfa, 'oxidizer_type', 'lox')
    assert _cift(sayfa) == OKSIJEN
    _sec(sayfa, 'oxidizer_type', 'h2o2')
    assert _cift(sayfa) == N2O
    _sec(sayfa, 'oxidizer_type', 'lox')
    _sec(sayfa, 'fuel_type', 'paraffin')
    assert _cift(sayfa) == (1.17e-4, 0.62)
    _sec(sayfa, 'fuel_type', 'htpb')
    assert _cift(sayfa) == OKSIJEN


@pytest.mark.parametrize('alan, deger', [('regression_a', '0.00005'),
                                         ('regression_n', '0.6')])
def test_elle_yazilan_kutu_korunur(sayfa, alan, deger):
    sayfa.fill('#' + alan, deger)
    once = _cift(sayfa)
    _sec(sayfa, 'oxidizer_type', 'lox')
    assert _cift(sayfa) == once


def test_sicaklik_degisince_cifte_dokunulmaz(sayfa):
    """N2O çiftini bilerek LOX ile kullanan kullanıcının sayısı kalır."""
    _sec(sayfa, 'oxidizer_type', 'lox')
    sayfa.fill('#regression_a', '0.0001876')
    sayfa.fill('#regression_n', '0.347')
    sayfa.evaluate('() => updateOxidizerProperties()')
    sayfa.wait_for_load_state('networkidle')
    assert _cift(sayfa) == N2O

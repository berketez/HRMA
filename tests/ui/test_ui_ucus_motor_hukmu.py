"""Uçuş ekranı motorun kendi dayanım hükmünü söyler.

Örnek katı motorun boğazı 12 mm'ye daraltılınca basınç 150 barı geçer ve
2 mm'lik kasa akar (akmaya karşı emniyet 0,77). Uçuş çözücüsü motoru dayanıyor
sayar; ekran eskiden yalnız uçuşa bakıp yeşil onay veriyordu.
"""
import json
from pathlib import Path
from urllib.parse import quote

import pytest

from .test_ui_ucus_ekran import _bitti
from .test_ui_ucus_govde import HESAP, ORNEK, SABIR_S

KOK = Path(__file__).resolve().parents[2]
GOVDE = json.loads((KOK / 'hrma/olcum/govdeler.json').read_text('utf-8'))
MODUL = '/static/ui/js/ucus/motor_hukum.js'
#: 12 mm boğaz, 2 mm cidar: araç uçar, kasa akar
DAR = dict(fixed_throat_diameter_mm=12.0, chamber_pressure=None,
           case_thickness=2.0)
HAZIR = "document.documentElement.dataset.hazir === '1'"


@pytest.fixture(scope='module')
def sayfa(tarayici):
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.taban, s.hatalar = taban, []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(f'{taban}/yeni/ucus')
    s.wait_for_function(HAZIR, timeout=SABIR_S * 1000)
    yield s
    assert s.hatalar == []
    c.close()


@pytest.fixture(scope='module')
def yanit(sayfa):
    bellek = {}

    def al(tur, **ek):
        k = (tur, json.dumps(ek, sort_keys=True))
        if k not in bellek:
            g = dict(GOVDE[tur], **ek)
            kod, y = sayfa.evaluate("""async ([u, g]) => { const r = await
                fetch(u, { method: 'POST', body: JSON.stringify(g),
                headers: { 'Content-Type': 'application/json' } });
                return [r.status, await r.json()]; }""", [HESAP[tur], g])
            assert kod == 200, y
            bellek[k] = (g, y)
        return bellek[k]
    return al


def _durum(s, tur, govde, sonuc):
    return s.evaluate(
        f"async k => (await import('{MODUL}')).motorDurumu(k)",
        {'tur': tur, 'govde': govde, 'sonuc': sonuc})


@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_ornek_motorlara_yanlis_alarm_yok(sayfa, yanit, tur):
    g, y = yanit(tur)
    d = _durum(sayfa, tur, g, y)
    bas = (y.get('component_sizing') or {}).get('head_end_drawn') or {}
    if bas.get('in_total_dry_mass') is False:     # toplama girmeyen kütle var
        assert d['kod'] == 'eksikKutle' and d['parca'] == ['head_end']
    else:
        assert d is None


def test_katida_akan_ve_hedefi_tutmayan_kasa(sayfa, yanit):
    d = _durum(sayfa, 'solid', *yanit('solid', case_thickness=0.5))
    assert d['kod'] == 'akar' and d['sf'] == pytest.approx(0.735, abs=0.005)
    d = _durum(sayfa, 'solid', *yanit('solid', case_thickness=0.9))
    assert d['kod'] == 'hedef' and d['sf'] == pytest.approx(1.324, abs=0.005)


@pytest.mark.parametrize('tur,yol', [
    ('hybrid', ('motor', 'structural_analysis', 'chamber_analysis')),
    ('liquid', ('structural_analysis', 'chamber_structure'))])
def test_hibrit_ve_sivida_da_ayni_kural(sayfa, yanit, tur, yol):
    """Gerçek yanıtın kendi alanı okunur: katsayı düşürülünce hüküm değişir."""
    g, y = yanit(tur)
    y = json.loads(json.dumps(y))
    blok = y
    for a in yol:
        blok = blok[a]
    ad = ('wall_stack_safety_factor'
          if blok.get('wall_stack_safety_factor') is not None
          else 'hoop_safety_factor')
    assert blok[ad] > 1
    if tur == 'liquid':
        g = dict(g, safety_factor=2.0)
        hedef = 2.0
    else:
        hedef = blok['design_safety_factor_target']
    blok[ad] = 0.8
    assert _durum(sayfa, tur, g, y)['kod'] == 'akar'
    blok[ad] = (1 + hedef) / 2
    assert _durum(sayfa, tur, g, y)['kod'] == 'hedef'
    blok[ad] = hedef
    blok['model_validity_limit_exceeded'] = True
    assert _durum(sayfa, tur, g, y)['kod'] == 'disi'


def _ucusa_koy(s, ad, govde, sonuc):
    """Motor ekranının yaptığı devir: son hesap, kayıtlı projenin adıyla."""
    s.evaluate("""async ([ad, g, y]) => (await import(
        '/static/ui/js/analiz/devir.js')).devret('solid', ad, g, y)""",
               [ad, govde, sonuc])
    s.goto(f'{s.taban}/yeni/ucus?project={quote(ad)}')
    s.wait_for_function(HAZIR, timeout=SABIR_S * 1000)
    _bitti(s)


def test_akan_kasaya_yesil_onay_yok(sayfa, yanit):
    s, ad = sayfa, ORNEK['solid']
    govde, sonuc = yanit('solid', **DAR)
    sf = sonuc['safety_analysis']['pressure_safety']['safety_factor']
    assert sf < 1
    _ucusa_koy(s, ad, govde, sonuc)
    huk = s.locator('.uc-huk')
    assert huk.get_attribute('data-ton') == 'kotu'
    m = huk.inner_text()
    assert 'Motor kendi basıncına dayanmıyor' in m
    assert f'{sf:.2f}'.replace('.', ',') in m and '2,50' in m
    assert not huk.locator('h2').inner_text().startswith('Kararlı')
    # uçuşun kendi sonucu saklanmaz, hangi varsayımla olduğu yazılır
    assert 'motor dayanıyormuş gibi' in m and 'Kararlı' in m


def test_saglam_kasada_ucus_onayi_kalir(sayfa, yanit):
    _ucusa_koy(sayfa, ORNEK['solid'], *yanit('solid'))
    huk = sayfa.locator('.uc-huk')
    assert huk.get_attribute('data-ton') == 'iyi'
    assert huk.locator('h2').inner_text().startswith('Kararlı')


def _kopya(y):
    return json.loads(json.dumps(y))


def _hibrit_ek(y, bosluk):
    m = y['motor']
    m['structural_analysis']['weight_analysis']['mass_gaps'] = [
        {'item': b, 'part': 'H', 'code': 'x', 'reason': 'r'} for b in bosluk]
    m['design_summary']['key_dimensions']['dry_mass_complete'] = False


def test_hibritte_tartilmayan_parca_adiyla_soylenir(sayfa, yanit):
    """Motorun kendi bayrağı (dry_mass_complete, mass_gaps) okunur."""
    g, y = yanit('hybrid')
    kd = y['motor']['design_summary']['key_dimensions']
    assert kd['dry_mass_complete'] is True     # örnek motor tam çiziliyor
    e = _kopya(y)
    _hibrit_ek(e, ['head_joint', 'aft_joint'])
    d = _durum(sayfa, 'hybrid', g, e)
    assert d['kod'] == 'eksikKutle' and d['parca'] == ['head_joint',
                                                       'aft_joint']
    # montaj hiç kurulamadı: parça listesi yok, bayrak yine söyler
    e = _kopya(y)
    _hibrit_ek(e, [])
    assert _durum(sayfa, 'hybrid', g, e)['parca'] == ['other_parts']


def test_katida_ve_sivida_tartilmayan_parca(sayfa, yanit):
    g, y = yanit('solid')
    e = _kopya(y)
    e['warnings'].append({'code': 'warn.motor.joint_not_in_dry_mass'})
    assert _durum(sayfa, 'solid', g, e)['parca'] == ['aft_joint']
    e = _kopya(y)
    e['design_summary']['masses']['inert_breakdown']['source'] = 'estimate'
    assert _durum(sayfa, 'solid', g, e)['parca'] == ['other_parts']
    g, y = yanit('liquid')
    e = _kopya(y)
    c = e['component_sizing']
    c['head_end_drawn'] = {'status': 'not_evaluated', 'reason': 'r',
                           'in_total_dry_mass': False}
    c['not_weighed'] = [{'key': 'turbopump_assembly', 'mass_kg': None},
                        {'key': 'injector_assembly', 'mass_kg': None}]
    d = _durum(sayfa, 'liquid', g, e)
    assert d['kod'] == 'eksikKutle'
    assert d['parca'] == ['head_end', 'turbopump_assembly']
    # toplam yayımlanmış motorlardan geliyorsa plaka zaten içindedir
    c['head_end_drawn'] = None
    c['engine_total'] = {'method': 'published_engines'}
    c['not_weighed'] = c['not_weighed'][1:]
    assert _durum(sayfa, 'liquid', g, e) is None


@pytest.mark.parametrize('dil,ned,care', [
    ('tr', ('kuru kütlesinde olmayan', 'arka birleşim', 'tepe iyimser'),
     'gövde kütlesine ekleyin'),
    ('en', ("Not in the motor's dry mass", 'aft joint', 'optimistic'),
     'airframe mass')])
def test_eksik_kutleyle_ucan_motora_yesil_onay_yok(sayfa, yanit, dil, ned,
                                                   care):
    s = sayfa
    g, y = yanit('solid')
    e = _kopya(y)
    e['warnings'].append({'code': 'warn.motor.joint_not_in_dry_mass'})
    b = s.context.browser.new_context(viewport={'width': 1440, 'height': 900})
    b.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    p = b.new_page()
    p.taban = s.taban
    try:
        p.goto(f'{s.taban}/yeni/ucus')
        p.wait_for_function(HAZIR, timeout=SABIR_S * 1000)
        _ucusa_koy(p, ORNEK['solid'], g, e)
        huk = p.locator('.uc-huk')
        assert huk.get_attribute('data-ton') == 'uyari'
        m = huk.inner_text()
        assert all(q in m for q in ned) and care in m
        assert 'ui.uc.' not in m
        tasma = huk.evaluate('e => e.scrollWidth - e.clientWidth')
        assert tasma <= 1
    finally:
        b.close()


@pytest.mark.parametrize('tam,duz,var', [
    (318.0, 400.0, True),     # 30° atış: düzlemsel %26 yüksek
    (1550.0, 1570.0, False),  # örnek katı, dik atış
    (None, 4030.0, False)])   # tepe yayımlanmadı: kıyas yok
def test_iki_ucusun_tepesi_ayrilinca_nedeni_yazilir(sayfa, tam, duz, var):
    U = {'tam': {'summary': {'apogee': tam}}, 'hizli': {'trajectory_data': {
        'performance': {'trajectory_metrics': {
            'max_altitude_above_launch_site_m': duz}}}}}
    f = sayfa.evaluate("async U => (await import("
                       "'/static/ui/js/ucus/model.js')).tepeFarki(U)", U)
    assert (f is not None) is var
    ekran = (KOK / 'hrma/static/ui/js/ucus/ucus.js').read_text('utf-8')
    assert "TF('ui.uc.tepeFarki'" in ekran
    sozluk = (KOK / 'hrma/static/ui/i18n/i18n_ui_ucus.js').read_text('utf-8')
    assert sozluk.count('"ui.uc.tepeFarki": "') == 2

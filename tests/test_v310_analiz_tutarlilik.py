"""Bekçi: analiz kartı motorun sayısını aynen taşır (V310/T13).

``test_v310_tutarlilik.py`` motorun kendi ekranlarını ve dosyaları kıyaslar.
Burada analiz kartları gerçekten koşar (kaba düzey) ve üç şey denetlenir:
kartın sunucuya gönderdiği gaz durumu motorun yayımladığı durumdur; kartta
motor adıyla yazan her sayı motorun yanıtındaki sayıdır; adlar iki dilde de
bulunur. Liste: ``tools/tutarlilik_kavram.py``. Uzun kartlar (kararlılık, 3B
gerilme, jet, yanma) burada koşmaz; onlar ``tools/tutarlilik_analiz.py`` ile
elle koşulur ve aynı listeyle okunur.
"""
import json
import re

import pytest

from hrma.constants import MOTOR_TYPES
from tests.ui.conftest import tarayici                      # noqa: F401
from tools import tutarlilik_analiz as TA
from tools.tutarlilik_kavram import EK, GAZ, kiyasla

MOTOR = {'hybrid': 'ornek_hib', 'solid': 'ornek_kati', 'liquid': 'ornek_sivi'}
KART = {'hybrid': ('cfd', 'yapisal', 'isil'),
        'solid': ('cfd', 'yapisal', 'isil'),
        'liquid': ('cfd', 'akis3b', 'yapisal', 'turbopompa')}
#: kart başına süre sınırı [s]
SURE = 400
#: En az bu kadar ayrı kavram analiz kartında okunur (OLCUT A7)
EN_AZ = 20


@pytest.fixture(scope='module')
def kartlar(tarayici, tmp_path_factory):                    # noqa: F811
    b, taban = tarayici
    c, kayit = tmp_path_factory.mktemp('analiz'), {}

    def ac(tur, dil='tr', bozma=()):
        istek = []
        return TA.ac(b, taban, MOTOR[tur], dil, c, istek, bozma=bozma) + (istek,)

    def al(tur):
        if tur not in kayit:
            bg, s, istek = ac(tur)
            o = {k: TA.kart_kos(s, k, istek, SURE, tam=True) for k in KART[tur]}
            kayit[tur] = {
                'motor': tur, 'dil': 'tr', 'kart': o, 'hatalar': list(s.hatalar),
                'kayit': [q for k in o.values() for q in k['kayit']],
                'yanit': json.loads((c / (MOTOR[tur] + '_yanit.json')).read_text())}
            bg.close()
        return kayit[tur]
    al.ac = ac
    return al


def _ayri(o):
    return ['%s: motor %.6g, %s: %s = %s' % (
        k['id'], k['beklenen'], s['yer'], s['a'][:50], s['m'][:80])
        for k in kiyasla(o) for s in k['ayrilan']]


def _beklenen(tur):
    """Bu testte koşan kartlarda görünmesi gereken kavramlar."""
    return [k for k in EK[tur] if any(
        re.search(k['yer'], 'analiz/' + a) for a in KART[tur])]


@pytest.mark.parametrize('tur', MOTOR_TYPES)
def test_kartlar_kosar_ve_motorun_sayisini_yazar(kartlar, tur):
    o = kartlar(tur)
    hal = {a: (k['hal'], k['neden']) for a, k in o['kart'].items()}
    assert all(h == 'tamam' for h, _ in hal.values()), hal
    assert not o['hatalar']
    assert not _ayri(o), '\n'.join(_ayri(o))


@pytest.mark.parametrize('tur', MOTOR_TYPES)
def test_listedeki_kavram_kartta_bulunur(kartlar, tur):
    r = {k['id']: k for k in kiyasla(kartlar(tur), EK[tur])}
    bos = {k['id'] for k in _beklenen(tur)
           if k['id'] in r and not r[k['id']]['kayit']}
    assert not bos, bos


def test_analiz_kartlarinda_yirmi_kavram(kartlar):
    ad = {k['id'] for t in MOTOR_TYPES for k in kiyasla(kartlar(t))
          if any(s['yer'].startswith('analiz/') for s in k['kayit'])}
    assert len(ad) >= EN_AZ, sorted(ad)


@pytest.mark.parametrize('tur', MOTOR_TYPES)
def test_akis_istegi_motorun_gazini_tasir(kartlar, tur):
    """Kart, oda gazını motorun yayımladığı durumla başlatır (altı basamak)."""
    o = kartlar(tur)
    g = next(json.loads(g) for u, g in o['kart']['cfd']['istek']
             if u.endswith('/api/analysis-jobs'))['request']
    for alan, deger in GAZ.items():
        assert g[alan] == pytest.approx(deger(o['yanit']), rel=1e-5), alan
    m = o['yanit'].get('motor') or o['yanit']
    assert g['nozzle_contour']['points'] == m['nozzle_contour']['points']


@pytest.mark.parametrize('tur', MOTOR_TYPES)
def test_ingilizce_kart_ayni_sayilar(kartlar, tur):
    """Aynı sonuç İngilizce ekranda: adlar bulunur, sayılar motorunkidir."""
    o = kartlar(tur)
    bg, s, _ = kartlar.ac(tur, 'en')
    en = dict(o, dil='en', kayit=[q for a, k in o['kart'].items()
                                  for q in TA.yerlestir_oku(
                                      s, a, k['y_tam'], len(k['kayit']))])
    bg.close()
    assert not _ayri(en), '\n'.join(_ayri(en))
    var = lambda x: {k['id'] for k in kiyasla(x, EK[tur]) if any(     # noqa: E731
        '+' not in q['yer'] for q in k['kayit'])}
    assert var(en) == var(o)


#: kart -> (motor, JS, eski, yeni): her biri TEK bir kartın motor sayısını bozar
BOZMA = {
    'cfd': ('hybrid', 'analiz/kiyas.js', '{ v: nf(v, v < 10 ? 3 : 2) }',
            '{ v: nf(v * 1.01, v < 10 ? 3 : 2) }'),
    'yapisal': ('solid', 'analiz/yapisal.js',
                "T('ui.az.yap.akma'), v: nf(s.yield_mpa, 0)",
                "T('ui.az.yap.akma'), v: nf(s.yield_mpa * 1.01, 0)"),
    'isil': ('hybrid', 'analiz/cidar.js', '`Ø${nf(ic(n) * 2e3, 2)} mm`',
             '`Ø${nf(ic(n) * 2.02e3, 2)} mm`'),
    # Mach notu iki akış kartının ortak işlevidir: ikisi de ayrılmalıdır
    'cfd,akis3b-mach': ('liquid', 'analiz/kiyas.js', "'ui.az.kiyas.mach', { v: nf(v, 2) }",
                 "'ui.az.kiyas.mach', { v: nf(v * 1.01, 2) }"),
    'isil-motor': ('hybrid', 'analiz/kiyas.js', "'ui.az.kiyas.bogazT', { v: nf(h) }",
                   "'ui.az.kiyas.bogazT', { v: nf(h * 1.01) }"),
    'turbopompa': ('liquid', 'analiz/turbopompa.js',
                   "nf(t.power.required_kw, 1) + ' kW', TF",
                   "nf(t.power.required_kw * 1.01, 1) + ' kW', TF"),
}


@pytest.mark.parametrize('kart', BOZMA)
def test_bozulan_kart_yakalanir(kartlar, kart):
    """Ters bozma: kaynağa dokunmadan bozuk JS verilir, yalnız o kart ayrılır."""
    tur, *degisiklik = BOZMA[kart]
    o = kartlar(tur)
    bg, s, _ = kartlar.ac(tur, bozma=[degisiklik])
    y = dict(o, kayit=[q for a, k in o['kart'].items()
                       for q in TA.yerlestir_oku(
                           s, a, k['y_tam'], len(k['kayit']))])
    bg.close()
    ayri = {s_['yer'] for k in kiyasla(y) for s_ in k['ayrilan']}
    assert ayri == {'analiz/' + a for a in kart.split('-')[0].split(',')}, ayri


def test_isil_kart_ile_motor_ekrani_ayri_hukum_vermez(kartlar):
    """Motorun kararlı cidarı sınırın altında, geçici çözüm üstündeyse kart
    'aşıyor' demez, iki sayıyla 'sınırda' der (6+1 portlu 5 kN hibrit: motor
    3296 K uygun, kart 3312 K aşıyor diyordu; sınır 3300 K)."""
    o = kartlar('hybrid')
    y = json.loads(o['kart']['isil']['y_tam'])
    motor = o['yanit']['motor']['nozzle_material_analysis']['throat_thermal']
    y['fea']['material_limits'].update(
        exceeds_allowable=True, exceeds_melting=False,
        allowable_temperature_K=motor['throat_wall_temperature_K'] + 5)
    bg, s, _ = kartlar.ac('hybrid')
    TA.yerlestir_oku(s, 'isil', json.dumps(y))
    ton, metin = s.evaluate("[document.querySelector('.an-bas i').dataset.ton,"
                            " document.querySelector('.an-bas h2').innerText]")
    bg.close()
    assert ton == 'uyari' and 'sınırda' in metin, metin

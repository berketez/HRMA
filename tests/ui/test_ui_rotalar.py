"""Yeni arayüz (/yeni): rotalar, form şemasının tek kaynağı, sözlük, CAD planı."""
import json
import pathlib
import re
import sys

import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
UI = KOK / 'hrma/static/ui'
LIQUID = (KOK / 'hrma/templates/liquid.html').read_text(encoding='utf-8')
FORM_JS = (UI / 'js/sivi_form.js').read_text(encoding='utf-8')


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def sema(istemci):
    from hrma.ui_routes import sivi_form_semasi
    return sivi_form_semasi(istemci.get('/liquid').get_data(as_text=True))


def test_sayfalar_acilir_ve_eski_sayfalar_durur(istemci):
    for yol in ('/yeni', '/yeni/sivi', '/', '/hybrid', '/solid', '/liquid'):
        assert istemci.get(yol).status_code == 200, yol


def test_sayfanin_istedigi_dosyalar_var_ve_yerel(istemci):
    for yol in ('/yeni', '/yeni/sivi'):
        html = istemci.get(yol).get_data(as_text=True)
        adresler = re.findall(r'(?:src|href)="([^"]+)"', html)
        assert adresler
        for a in adresler:
            assert a.startswith('/static/'), a
            assert istemci.get(a).status_code == 200, a


def test_form_semasi_eski_sayfanin_girdileriyle_ayni(sema):
    """Eski form bölümündeki her input/select şemada, nitelikleri aynen."""
    bolum = LIQUID[:LIQUID.index('<div id="results"')]
    bolum = re.sub(r'<!--.*?-->', '', bolum, flags=re.S)
    beklenen = {}
    for m in re.finditer(r'<(input|select)\b([^>]*)>', bolum):
        n = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(2)))
        if n.get('id') and n.get('type') != 'file' and n['id'] != 'langSelect':
            beklenen[n['id']] = n
    alinan = {a['alan']: a for a in sema['alanlar']}
    assert set(alinan) == set(beklenen)
    for ad, n in beklenen.items():
        for k in ('type', 'min', 'max', 'step', 'value'):
            assert alinan[ad]['nitelik'].get(k) == n.get(k), (ad, k)


def test_her_alanin_ekranda_yeri_var(sema):
    """TASLAK gruplaması eksiksiz; alan iki gruba yazılmamış."""
    blok = FORM_JS[FORM_JS.index('export const TASLAK'):]
    blok = blok[:blok.index('];')]
    # 3.1.0 (G2): çevrime özel iki küme adlı listeyle yayılır (``...ELEKTRIKLI``)
    for ad in re.findall(r'\.\.\.([A-Z_]+)', blok):
        liste = re.search(r'\b%s = \[(.*?)\]' % ad, FORM_JS, re.S)
        blok = blok.replace('...' + ad, liste.group(1))
    adlar = [x for grup in re.findall(r"\['\w+', \[(.*?)\]\]", blok, re.S)
             for x in re.findall(r"'(\w+)'", grup)]
    assert len(adlar) == len(set(adlar))
    # 3.1.0 (E4): eski sayfada alanı olmayan girdiler EK_ALANLAR tablosundadır
    ek = FORM_JS[FORM_JS.index('export const EK_ALANLAR'):]
    ek = ek[:ek.index('\n];')]
    kutu = {m.group(1): dict(re.findall(r"(\w+): '([^']*)'", m.group(2)))
            for m in re.finditer(r"\{ alan: '(\w+)'.*?nitelik: \{(.*?)\}", ek)}
    ek = set(kutu)
    eski = {a['alan']: a['nitelik'] for a in sema['alanlar']}
    assert ek
    # Soğutma kulvarından (H1) beri iki kanal alanı eski sayfada da var: form
    # şemadakini kullanır, iki tanımın sınırları aynı kalmalı
    for ad in ek & set(eski):
        for k in ('type', 'min', 'max', 'step'):
            assert kutu[ad].get(k) == eski[ad].get(k), (ad, k)
    assert set(adlar) == set(eski) | ek


def test_cevrimin_okumadigi_alanlar_eski_sayfayla_ayni():
    def tablo(metin, bas):
        b = metin[metin.index(bas):]
        b = b[:b.index('};')]
        return {k: re.findall(r"'(\w+)'", v)
                for k, v in re.findall(r'(\w+): \[(.*?)\]', b, re.S)}
    eski = tablo(LIQUID, 'const LIQ_CYCLE_UNREAD_FIELDS')
    assert len(eski) == 8      # 3.1.0: electric_pump ve expander_bleed
    assert tablo(FORM_JS, 'const CEVRIM_OKUMAZ') == eski


def _sozluk():
    s = (UI / 'i18n/i18n_ui.js').read_text(encoding='utf-8')
    en, tr = s[s.index('en: {'):s.index('tr: {')], s[s.index('tr: {'):]
    al = lambda b: dict(re.findall(
        r"'(ui\.[\w.]+)': (?:'((?:[^'\\]|\\.)*)'|\"(?:[^\"\\]|\\.)*\")", b))
    return al(en), al(tr)


def test_sozluk_iki_dilde_ayni_anahtarlar():
    en, tr = _sozluk()
    assert len(en) > 200
    assert set(en) == set(tr)


def test_kodda_gecen_anahtarlar_sozlukte():
    en, _ = _sozluk()
    # A28: sıvı sonuç bölümlerinin sözlüğü bileşenin yanındadır (iki dil birden;
    # eşitlik bekçisi tests/ui/test_ui_kayip_kati_sivi.py).
    ek = set(re.findall(r'"(ui\.sb\.[\w.]+)":', (UI / 'js/kati/sivi_sozluk.js')
                        .read_text(encoding='utf-8')))
    assert len(ek) > 20
    for js in (UI / 'js').glob('*.js'):
        for k in re.findall(r"TF?\('(ui\.[\w.]+)'[,)]",
                            js.read_text(encoding='utf-8')):
            # ui.mt.*: i18n_ui_montaj.js; bekçisi test_ui_montaj.py
            assert k in en or k in ek or k.startswith('ui.mt.'), (js.name, k)


def test_turkce_metinde_nozul_terimi():
    tr = (UI / 'i18n/i18n_ui.js').read_text(encoding='utf-8')
    tr = tr[tr.index('tr: {'):]
    assert not re.search(r'l[üu]le', tr, re.I)


def test_cad_plani_bozuk_govdeyi_adiyla_reddeder(istemci):
    r = istemci.post('/api/ui/cad-plan', json=[1])
    assert r.status_code == 400
    r = istemci.post('/api/ui/cad-plan', json={'motor_type': 'liquid'})
    assert r.status_code == 422
    assert r.get_json()['missing_fields'] == ['results']
    r = istemci.post('/api/ui/cad-plan',
                     json={'motor_type': 'warp', 'results': {}})
    assert r.status_code == 422
    assert r.get_json()['error'] == 'cad_plan_rejected'


@pytest.mark.parametrize('tur', ['sivi', 'kati'])
def test_acilistaki_motor_urunun_bugunku_cad_plani(istemci, tur):
    """Kayıtlı açılış motoru, aynı gövdeden bugün üretilenle aynı.

    Hibrit (~25 s) burada koşmaz; ornek_cad_uret.py üçünü birden üretir.
    """
    from tests.ui.ornek_cad_uret import CIKTI, kayit
    kayitli = json.loads(CIKTI.read_text(encoding='utf-8'))[tur]
    bugun = json.loads(json.dumps(kayit(tur, istemci)))
    # Kayıt macOS'ta üretilir. İmza yuvarlanmamış sayıların özetidir: Linux'ta
    # son basamak (CEA'nın tek duyarlıklı çıktısı) onu değiştirir, motoru
    # değiştirmez (aday 17 ve 18, dilim 14). Orada ölçüler kıyaslanır.
    mac = sys.platform == 'darwin'
    if mac:
        assert kayitli['imza'] == bugun['imza']
    _ayni_olculer(kayitli['parcalar'], bugun['parcalar'], tur)
    for k, v in bugun['cikis'].items():
        assert kayitli['cikis'][k] == pytest.approx(
            v, rel=1e-9 if mac else 1e-4), k


def _ayni_olculer(a, b, yer):
    """Aynı yapı, aynı metin; sayılar 0,002 mm ve on binde bir içinde."""
    if isinstance(b, dict):
        assert set(a) == set(b), yer
        for k in b:
            _ayni_olculer(a[k], b[k], f'{yer}.{k}')
    elif isinstance(b, list):
        assert len(a) == len(b), yer
        for i, (x, y) in enumerate(zip(a, b)):
            _ayni_olculer(x, y, f'{yer}[{i}]')
    elif isinstance(b, float) and isinstance(a, (int, float)):
        assert a == pytest.approx(b, rel=1e-4, abs=2e-3), yer
    else:
        assert a == b, yer


def test_cad_plani_yanittan_kurulur_ve_yogunluk_kayittan(istemci):
    from hrma.data.materials_db import get_material_safe
    govde = (pathlib.Path(__file__).parent / 'veri/govde_liquid.json')
    y = istemci.post('/calculate_liquid', data=govde.read_text(),
                     content_type='application/json').get_json()
    p = istemci.post('/api/ui/cad-plan',
                     json={'motor_type': 'liquid', 'results': y}).get_json()
    assert p['status'] == 'ok' and p['not_modelled']
    for q in p['parts']:
        assert q['volume_mm3'] > 0
        k = (q.get('material') or {}).get('key')
        beklenen = get_material_safe(k)[0]['density'] if k else None
        assert q['density_kg_m3'] == beklenen, q['name']


def test_acilis_motorlarinin_uclu_govdesi_eksiksiz():
    """Açılış ve sıvı ekranı motoru bu veriden çizer: nozulsuz kayıt sayfayı
    boş bırakır (23 Ara 2026: üretici ``revolve_curve`` parçayı atlamıştı).

    Ürünün kendi planındaki HER dönel parça kayıtta durmalıdır; süzgeci
    üreticiyle ortak olmayan bir liste olduğu için üreticinin hatasını görür."""
    import json
    from tests.ui.ornek_cad_uret import CIKTI
    gereken = {
        'sivi': {'chamber_liner_wall', 'forward_closure', 'nozzle_housing'},
        'hibrit': {'case_tube', 'forward_closure', 'injector_plate',
                   'fuel_grain', 'nozzle_housing'},
        'kati': {'case_tube', 'forward_closure', 'grain_segment_1_of_3',
                 'nozzle_housing'}}
    veri = json.loads(CIKTI.read_text(encoding='utf-8'))
    for tur, adlar in gereken.items():
        parcalar = {p['name']: p for p in veri[tur]['parcalar']}
        assert adlar <= set(parcalar), (tur, sorted(adlar - set(parcalar)))
        for ad in adlar:
            assert parcalar[ad]['geometry'], (tur, ad)


def test_takma_sirasi_kurulamayan_montaj_3b_ekrani_dusurmez(tarayici):
    """Sunucu takma sırası bulamazsa ``explode`` null gelir (23 Ara: sıvı
    örnek). Tam motor yine gösterilir: parçalar öteleme almadan yerinde durur.
    Eskiden ``explode.offsets`` okuması ekranı "Montaj hizmeti yanıt vermedi"
    notuyla ana parçalara düşürüyordu."""
    b, taban = tarayici
    s = b.new_page()
    s.goto(taban + '/yeni/sivi')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=60000)
    o = s.evaluate("""async () => {
      const { TamMotor } = await import('/static/ui/js/montaj.js');
      const kur = ac => { const u = { ote: [9, 9, 9], yon: [1, 0], goster: false };
        const m = { adimda: false, kayit: { sequence: { explode: ac } },
          parca: [{ uye: [u] }], no: new Map([['P1', { uye: [u] }]]),
          yerlestir() { this.yer = 1; }, sinir() { this.sin = 1; } };
        TamMotor.prototype.patlat.call(m, .5); return [u.ote, u.goster, m.yer, m.sin]; };
      return [kur(null), kur({ offsets: [{ part: 'P1', offset_mm: [10, 0, 0], radial_mm: 4 }] })];
    }""")
    s.close()
    assert o == [[[0, 0, 0], True, 1, 1], [[5, 2, 0], True, 1, 1]]

"""Bekçi: aynı büyüklük her ekranda ve dosyada aynı sayıdır (V310/A36).

Üç örnek motor gerçek uçta bir kez hesaplanır; çalışma alanı, CAD, ateşleme,
sonucun bütün bölümleri, yapısal analiz ve dosyalar (PDF özet, Excel, ``.eng``,
teknik çizim) gerçek tarayıcıda okunur. Çekirdek liste
``tools/tutarlilik/kavram.py``: her kavramın adı görünen her yerde yanıttaki
değeri göstermelidir. Kırmızıysa ya sayı yanlıştır ya da ad eksiktir
("sabit debiyle" / "tank boşalırken" gibi).
"""
import base64
import io
import json
import re
import zipfile

import pytest

from hrma.constants import MOTOR_TYPES
from tests.ui.conftest import tarayici                      # noqa: F401
from tools.tutarlilik.kavram import LISTE
from tools.tutarlilik.kiyas import KASITLI, kiyasla
from tools.tutarlilik.okuma import IMPERYAL, ayni, sayilar

MOTORLAR = MOTOR_TYPES
DOSYALAR = ('pdf:summary', 'excel', 'eng', 'cizim')
#: En az iki yerde okunan ayrı kavram sayısının alt sınırı (OLCUT.md T5)
EN_AZ = 40
#: 3.1.0 bölümlerinin iki yerde okunan kavramları (V310/H4, OLCUT E9)
YENI = {'hybrid': {'govde', 'faydali', 'motor_kutle', 'tank_kabuk',
                   'kuru_tankli', 'kalkis', 'yanma_sonu_kutle'},
        'solid': {'p_tepe', 'kapak_boy', 'kapak_cizilen'},
        'liquid': {'pompa_oks', 'pompa_yak', 'turbin_guc', 'turbin_debi',
                   'uretec_basinc', 'uretec_of', 'tank_basinc'}}


@pytest.fixture(scope='module')
def tarama(tarayici, tmp_path_factory):                     # noqa: F811
    from tools.tutarlilik.tara import tara
    b, taban = tarayici
    kayit = {}

    def al(motor, dil='tr'):
        if (motor, dil) not in kayit:
            onceki = kayit.get((motor, 'tr'))
            kayit[motor, dil] = tara(
                taban, motor, dil, tmp_path_factory.mktemp('dosya'),
                dosyali=dil == 'tr', analizli=dil == 'tr', tarayici=b,
                yanit=json.dumps(onceki['yanit']) if onceki else None,
                analizler=('yapisal',), ucuslu=True, dosya_listesi=DOSYALAR)
        return kayit[motor, dil]
    al.taban, al.b, al.tmp = taban, b, tmp_path_factory
    return al


def _satir(k, s):
    return '%s: beklenen %.6g, %s: %s > %s = %s' % (
        k['id'], k['beklenen'], s['yer'], s['b'][:40], s['a'][:50], s['m'][:60])


@pytest.mark.parametrize('motor', MOTORLAR)
def test_ayni_ad_ayni_sayi(tarama, motor):
    o = tarama(motor)
    assert not o['hatalar']
    assert not [k for k in o['kayit'] if k['y'] == 'hata'], 'dosya üretilemedi'
    ayri = [_satir(k, s) for k in kiyasla(o) for s in k['ayrilan']]
    assert not ayri, '\n'.join(ayri)


@pytest.mark.parametrize('motor', MOTORLAR)
def test_listedeki_her_kavram_ekranda_bulunur(tarama, motor):
    """Ad değişip kavram görünmez olursa bekçi sessizce boşalmasın."""
    r = {k['id']: k for k in kiyasla(tarama(motor))}
    bos = [i for i, k in r.items() if not k['kayit']]
    assert not bos and len(r) >= .95 * len(LISTE[motor]), (bos, set(
        k['id'] for k in LISTE[motor]) - set(r))


def test_cekirdek_liste_en_az_kirk_kavram(tarama):
    iki = {k['id'] for m in MOTORLAR for k in kiyasla(tarama(m))
           if len(k['yerler']) > 1}
    assert len(iki) >= EN_AZ, sorted(iki)


@pytest.mark.parametrize('motor', MOTORLAR)
def test_yeni_bolumler_en_az_iki_yerde_okunur(tarama, motor):
    """Araç kütlesi, port düzeni ve çevrim bölümleri kıyasın içinde kalsın."""
    r = {k['id']: k['yerler'] for k in kiyasla(tarama(motor))}
    assert not {i: r.get(i) for i in YENI[motor] if len(r.get(i) or ()) < 2}


@pytest.mark.parametrize('motor', MOTORLAR)
def test_ayni_buyukluk_ayni_basamak(tarama, motor):
    b = {k['id']: k['basamak'] for k in kiyasla(tarama(motor)) if k['basamak']}
    assert not b, b
    assert all(g for _, g in KASITLI)


@pytest.mark.parametrize('motor', MOTORLAR)
def test_emniyet_hukmu_celismez(tarama, motor):
    """Cidar için bir yerde onay işareti, ötekinde uyarı olmaz (T4)."""
    l = [k for k in tarama(motor)['kayit'] if k['y'] == 'hukum' and re.search(
        'emniyet|cidar', k['a'] + k['b'], re.I) and re.match(
        r'calisma/kunye|sonuc/(genel|cidar|yapi|isil)$|analiz/yapisal', k['yer'])
        and not re.search('kapak|boğaz', k['a'], re.I)]
    onay = [(k['yer'], k['a'][:80]) for k in l if k['m'] == 'tamam']
    uyari = [(k['yer'], k['a'][:80]) for k in l if k['m'] in ('uyari', 'kotu')]
    assert l and not (onay and uyari), (onay, uyari)


def _tek_sayilar(o):
    return [(k['yer'], k['y'], s) for k in o['kayit'] if k['y'] in ('dl', 'alt')
            for s in sayilar(k['m'])]


def test_tr_virgul_en_nokta_ayni_deger(tarama):
    """Aynı yanıt iki dilde: ayırıcı dile göre, değer aynı (T8)."""
    tr, en = tarama('solid'), tarama('solid', 'en')
    a, b = _tek_sayilar(tr), [q for q in _tek_sayilar(en)]
    # EN taraması yalnız motor sayfasını gezer
    a = [q for q in a if not q[0].startswith(('analiz', 'dosya', 'ucus'))]
    assert len(a) > 100
    assert not [q for q in a if '.' in q[2]['ham']], 'TR ekranda nokta'
    assert not [q for q in b if ',' in q[2]['ham']], 'EN ekranda virgül'
    say = lambda l: sorted((y, s['deger'], s['ondalik']) for y, _, s in l)  # noqa: E731
    ta, tb = say(a), say(b)
    assert ta == tb, (set(ta) - set(tb), set(tb) - set(ta))
    assert not [_satir(k, s) for k in kiyasla(en) for s in k['ayrilan']]


def test_ekranda_tek_birim_dizgesi(tarama):
    """Yeni ekranlar yalnız SI/metrik basar; imperyal birim hiç yok (T9).

    Birim değiştirme düğmesi de yoktur; bu yüzden metrik ⟷ imperyal çelişkisi
    doğamaz. Biri eklenirse bu test kırmızı olur ve kıyas imperyali de
    (``okuma.IMPERYAL``) kapsamalıdır.
    """
    d = re.compile(r'\d\s*(%s)(?![\wçğıöşü])' % '|'.join(
        sorted(map(re.escape, IMPERYAL), key=len, reverse=True)))
    var = [(k['yer'], k['m'][:80]) for m in MOTORLAR for k in tarama(m)['kayit']
           if k['y'] in ('dl', 'alt', 'tablo') and d.search(k['m'])]
    assert not var, var


#: yer -> (motor, JS, eski, yeni): her biri TEK bir ekranın sayısını bozar
BOZMA = {
    'sonuc': ('solid', 'kati/sonuc.js', "[T('ui.kt.impuls'), b(m.impuls, 0, 'N·s')]",
              "[T('ui.kt.impuls'), b(m.impuls * 1.01, 0, 'N·s')]"),
    'cad': ('solid', 'cad.js', "['bogazCap', 'Ø' + mm(m.dt)]",
            "['bogazCap', 'Ø' + mm(m.dt * 1.01)]"),
    'dosya': ('solid', 'aktarim/govde.js', 'throat_diameter: sonlu(y.throat_diameter)',
              'throat_diameter: sonlu(y.throat_diameter) * 1.01'),
    # 3.1.0 bölümleri (V310/H4)
    'sonuc/ucus': ('hybrid', 'hibrit/bolumler.js', "nf(q.mass_kg, 2) + ' kg'",
                   "nf(q.mass_kg * 1.01, 2) + ' kg'"),
    'sonuc/regresyon': ('hybrid', 'hibrit/regresyon.js', "n(r[0], 3, 'mm/s')",
                        "n(r[0] * 1.01, 3, 'mm/s')"),
    'sonuc/cevrim': ('liquid', 'kati/sivi_bolumler.js',
                     "[B('oksPompa'), kW(c.pump_power_ox_W)]",
                     "[B('oksPompa'), kW(c.pump_power_ox_W * 1.01)]"),
}


@pytest.mark.parametrize('yer', BOZMA)
def test_bozulan_ekran_yakalanir(tarama, yer):
    """Ters mutasyon: kaynağa dokunmadan tarayıcıya bozuk JS verilir (T6)."""
    from tools.tutarlilik.tara import tara
    motor, *degisiklik = BOZMA[yer]
    o = tarama(motor)
    y = tara(tarama.taban, motor, 'tr', tarama.tmp.mktemp('bozma'),
             dosyali=yer == 'dosya', analizli=False, tarayici=tarama.b,
             yanit=json.dumps(o['yanit']), bozma=[degisiklik],
             dosya_listesi=('pdf:summary',))
    ayri = [_satir(k, s) for k in kiyasla(y) for s in k['ayrilan']]
    assert ayri and all(yer in a for a in ayri), ayri


def test_yuvarlama_siniri():
    a, b, c = (sayilar(m)[0] for m in ('30,0 mm', '29,99 mm', '29,9 mm'))
    assert ayni(a, b) and not ayni(b, dict(c, si=.0298))
    assert sayilar('26\u202f839 N·s')[0]['si'] == 26839
    assert sayilar('3,00 kN')[0]['si'] == pytest.approx(3000)
    assert sayilar('Ø29,99 mm')[0]['ondalik'] == 2      # çap işareti harf sayılmaz
    assert not sayilar('L2 H2O')


@pytest.mark.parametrize('motor,tur,is_', [
    ('hybrid', 'hibrit', 'stl'), ('solid', 'kati', 'step')])
def test_paketin_parcalari_ve_kutlesi_ekrandaki_plan(tarama, tarayici, motor,
                                                     tur, is_):  # noqa: F811
    """İndirilen paketin parça listesi CAD ekranının planıdır: aynı parçalar,
    aynı hacim ve kütle. Katının STEP paketinde astar ile yalıtım yoktu,
    hibritte ekran yakıtın kütlesini yazmıyordu (A36).

    Sıvı burada YOK ve bu bir açıktır: ekran planı zarf ayrıntısında tek parça
    cidar, dosya planı (``build_export_plan``) astar ve ceket çizer
    (TABLO.md 42). Hibritte ayrıntı düzeyi imzaya girdiği için imza ayrıdır."""
    y = tarama(motor)['yanit']
    b, taban = tarayici
    s = b.new_page()
    try:
        s.goto(taban + '/yeni/' + tur)
        s.wait_for_function("document.documentElement.dataset.hazir === '1'")
        plan, paket = s.evaluate("""async ([y, tip, tur, is]) => {
          const g = await import('/static/ui/js/aktarim/govde.js');
          const f = (u, b) => fetch(u, {method: 'POST', body: JSON.stringify(b),
            headers: {'Content-Type': 'application/json'}});
          const p = await (await f('/api/ui/cad-plan',
            {motor_type: tip, results: y.motor || y})).json();
          const i = g.ISTEK[is](tur, y, {}), r = await f(i.uc, i.govde);
          const u = new Uint8Array(await r.arrayBuffer()); let m = '';
          for (let k = 0; k < u.length; k += 32768)
            m += String.fromCharCode(...u.subarray(k, k + 32768));
          return [p, btoa(m)]; }""", [y, motor, tur, is_])
    finally:
        s.close()
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(paket)))
    liste = json.loads(z.read(next(
        n for n in z.namelist() if n.endswith('parts_list.json'))))
    if motor == 'solid':
        assert liste['plan_signature'] == plan['plan_signature']
    assert [r['name'] for r in liste['rows']] == [
        p['name'] for p in plan['parts']]
    assert [r['volume_mm3'] for r in liste['rows']] == pytest.approx(
        [p['volume_mm3'] for p in plan['parts']], rel=1e-3)
    ekran = sum(p['volume_mm3'] * 1e-9 * p['density_kg_m3']
                for p in plan['parts'] if p['volume_mm3'] and p['density_kg_m3'])
    assert ekran == pytest.approx(liste['mass_of_known_parts_kg'], rel=2e-3)

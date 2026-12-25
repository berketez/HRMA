"""Görsel kapı: her kural bozuk örnekte yakalar, sağlam örnekte susar."""
import http.server
import json
import threading
import urllib.request

import pytest

from tools import gorsel_kapi as gk

STIL = ('<!doctype html><html lang="tr" style="color-scheme:light"><style>body{margin:20px;'
        'font:16px/1.5 Helvetica,Arial,sans-serif;background:#fff;color:#111}'
        '.y{position:absolute;white-space:nowrap;margin:0}.k{border:1px solid #333;width:120px}'
        '.kart{background:#eee;width:120px;padding:4px}</style><body>')

#: kural -> (bozuk örnek, yakalanması beklenen seçici parçası, sağlam örnek)
ORNEKLER = {
    'ham_deger': [
        ('<p id="a">Basınç: undefined bar</p>', '#a', '<p>Basınç: 50 bar</p>'),
        ('<p id="a">Kütle NaN kg</p>', '#a', '<p>NaNo kaplama, undefinedX değil</p>'),
        ('<p id="a">Isp: null</p>', '#a', '<p>null hypothesis testi</p>'),
        ('<p id="a">verim (None)</p>', '#a', '<p>None</p>'),
        ('<button id="a" title="[object Object]">Aç</button>', '#a',
         '<button title="Projeyi aç">Aç</button>')],
    'ham_anahtar': [
        ('<p id="a">ui.motorSec</p>', '#a', '<p>rapor.pdf ve hrma.app dosyası</p>'),
        ('<p id="a">Neden: tank_propellant_budget_not_closed</p>', '#a',
         '<p>Dosya: tank_verisi.json, C_F ve T_c</p>'),
        ('<p id="a">{ad} motor</p>', '#a', '<p>{1, 2, 3} kümesi</p>')],
    'dil_karismasi': [
        ('<p id="a">The chamber pressure is above the limit of the wall.</p>', '#a',
         '<p>Oda basıncı cidar sınırının üstünde. LOX/RP-1, Inconel 718, CUDA</p>'),
        ('<p id="a">Release notes</p>', '#a', '<p>Sürüm notları</p>'),
        ('<p id="a">Supplied with the request, not checked by the solver.</p>', '#a',
         '<p>Akı Bartz bağıntısıyla bulunur (Bartz, "A Simple Equation for the Rapid Estimation of '
         'Heat Transfer", Jet Propulsion 27, 1957).</p>')],
    'ortusme': [
        ('<p class="y" id="a" style="left:20px;top:20px">Oda basıncı</p>'
         '<p class="y" id="b" style="left:60px;top:24px">Boğaz çapı</p>', '#a',
         '<p class="y" style="left:20px;top:20px">Oda basıncı</p>'
         '<p class="y" style="left:20px;top:44px">Boğaz çapı</p>'),
        # sıkı satır aralığı: satır kutuları değer, mürekkep değmez
        ('<svg width="300" height="80"><text id="a" x="10" y="30">Sıcak yüz</text>'
         '<text x="40" y="34">668 K</text></svg>', '#a',
         '<h2 style="margin:0;line-height:.95">nozul</h2><h2 style="margin:0;line-height:.95">'
         'acı su</h2>'),
        # döndürülmüş yazılar: eksen kutuları kesişir, yazılar kesişmez
        ('<svg width="300" height="200"><text id="a" transform="translate(40 40) rotate(45)">'
         'Yanma odası</text><text transform="translate(46 40) rotate(45)">Yakınsak bölge</text>'
         '</svg>', '#a',
         '<svg width="300" height="200"><text transform="translate(40 40) rotate(45)">Yanma odası'
         '</text><text transform="translate(80 40) rotate(45)">Yakınsak bölge</text></svg>'),
        # opak pencere altta kalanı örter: örtüşme sayılmaz
        ('<p class="y" id="a" style="left:20px;top:20px">Alttaki uzun yazı</p><div class="y" '
         'style="left:20px;top:20px">Üstteki</div>', '#a',
         '<p class="y" style="left:20px;top:20px">Alttaki uzun yazı</p><div class="y" '
         'style="left:20px;top:16px;background:#fff;padding:6px 80px">Üstteki</div>')],
    'eksen_cakismasi': [
        ('<svg width="300" height="60"><text id="a" x="10" y="30">1000</text>'
         '<text x="30" y="30">2000</text></svg>', '#a',
         '<svg width="300" height="60"><text x="10" y="30">1000</text>'
         '<text x="80" y="30">2000</text></svg>')],
    'kesik': [
        ('<div style="width:90px;overflow:hidden;white-space:nowrap" id="a">Karakteristik uzunluk'
         '</div>', '#a', '<div style="width:90px;overflow:auto;white-space:nowrap">Karakteristik '
         'uzunluk</div>'),
        ('<select id="a" style="width:80px"><option>Inconel 718 levha</select>', '#a',
         '<select style="width:200px"><option>Inconel 718 levha</select>'),
        # serbest metin kutusu kendi içinde kayar, sayı kutusunda basamak kaybolur
        ('<input id="a" type="number" style="width:40px" value="123456.75">', '#a',
         '<input style="width:60px" value="Inconel 718 levha">'),
        ('<div style="height:30px;width:110px;overflow:hidden"><p id="a" style="margin:0">Birinci '
         'satır ikinci satır</p></div>', '#a',
         '<div style="height:60px;width:110px;overflow:hidden"><p style="margin:0">Birinci satır '
         'ikinci satır</p></div>')],
    'kisaltma': [
        ('<div id="a" style="width:90px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis"'
         '>Karakteristik uzunluk</div>', '#a',
         '<div title="Karakteristik uzunluk" style="width:90px;overflow:hidden;white-space:nowrap;'
         'text-overflow:ellipsis">Karakteristik uzunluk</div>')],
    'tasma': [
        ('<div class="k" id="a" style="white-space:nowrap">Karakteristik uzunluk L*</div>', '#a',
         '<div class="k">Karakteristik uzunluk L*</div>'),
        ('<div class="kart" style="height:20px"><p id="a" style="margin:0">Uzun açıklama alt '
         'satıra iner ve taşar</p></div>', '#a',
         '<div class="kart"><p style="margin:0">Uzun açıklama alt satıra iner</p></div>')],
    'yatay_kaydirma': [
        ('<div id="a" style="width:2400px;height:20px;background:#eee">Geniş</div>', '#a',
         '<div style="overflow-x:auto"><div style="width:2400px">Geniş</div></div>')],
    'karsitlik': [
        ('<p id="a" style="color:#999">Soluk yazı</p>', '#a', '<p style="color:#595959">Yazı</p>'),
        # büyük yazıda sınır 3,0
        ('<p id="a" style="color:#aaa;font-size:30px">Büyük</p>', '#a',
         '<p style="color:#8a8a8a;font-size:30px">Büyük</p>'),
        # degrade zemin: ekrandan ölçülür
        ('<div style="background:linear-gradient(#777,#888);padding:9px"><span id="a" '
         'style="color:#999">Degrade üstü</span></div>', '#a',
         '<div style="background:linear-gradient(#000,#222);padding:9px"><span style="color:#fff">'
         'Degrade üstü</span></div>'),
        # kapalı denetim WCAG 1.4.3 dışındadır
        ('<button id="a" style="color:#aaa;background:#fff">Hesapla</button>', '#a',
         '<button disabled style="color:#aaa;background:#fff">Hesapla</button>')],
    'kucuk_yazi': [
        ('<p id="a" style="font-size:11px">Küçük</p>', '#a', '<p style="font-size:12px">Olağan</p>'),
        ('<div style="transform:scale(.6);transform-origin:0 0"><p id="a">Küçültülmüş</p></div>',
         '#a', '<div style="transform:scale(.8);transform-origin:0 0"><p>Küçültülmüş</p></div>'),
        ('<svg width="200" height="60" viewBox="0 0 400 120"><text id="a" x="9" y="40">Eksen</text>'
         '</svg>', '#a', '<svg width="400" height="120" viewBox="0 0 400 120"><text x="9" y="40">'
         'Eksen</text></svg>')],
    'lejant': [
        ('<svg width="300" height="150"><path d="M0 75H300" stroke="#c00" stroke-width="2" '
         'fill="none"/><g class="legend" id="a"><rect class="bg" x="100" y="50" width="90" '
         'height="50" fill="#fff"/></g></svg><p>Grafik</p>', '#a',
         '<svg width="300" height="150"><path d="M0 75H300" stroke="#c00" stroke-width="2" '
         'fill="none"/><g class="legend"><rect class="bg" x="100" y="5" width="90" height="50" '
         'fill="#fff"/></g></svg><p>Grafik</p>')],
    'konsol': [('<script>setTimeout(() => { olmayanIslev(); }, 0)</script><p>Sayfa</p>', None,
                '<script>console.warn("uyarı")</script><p>Sayfa</p>')],
    'http': [('<script>fetch("/olmayan-uc")</script><p>Sayfa</p>', None,
              '<script>fetch("/yeni")</script><p>Sayfa</p>')],
}
CIFTLER = [(k, i) for k, v in ORNEKLER.items() for i in range(len(v))]


@pytest.fixture(scope='module')
def olc(tarayici, tmp_path_factory):
    b, taban = tarayici

    def f(govde, **ek):
        g = gk.Gezgin(b, taban, tmp_path_factory.mktemp('gk'), gunluk=lambda m: None)
        g.t0 = 0
        g.simdi = ('ornek', 'tr/1280/bos/sayfa')
        s = g.sayfa('tr', 1280)
        s.route('**/ornek-sayfa', lambda r: r.fulfill(
            body=STIL + govde, content_type='text/html; charset=utf-8'))
        s.goto(taban + '/ornek-sayfa')
        s.wait_for_load_state('networkidle')
        s.wait_for_timeout(50)
        s.evaluate("window.I18N = {lang: 'tr'}")
        g.olc(s, 'ornek', 'tr', 1280, 'bos', 'sayfa')
        s.close()
        return g
    return f


def test_her_kuralin_ornegi_var():
    assert set(ORNEKLER) == set(gk.KURALLAR)


@pytest.mark.parametrize('kural,i', CIFTLER)
def test_bozukta_yakalar_saglamda_susar(olc, kural, i):
    bozuk, secici, saglam = ORNEKLER[kural][i]
    g = olc(bozuk)
    b = [x for x in g.bulgular if x['kural'] == kural]
    assert b, [(x['kural'], x.get('secici'), x['metin']) for x in g.bulgular]
    if secici:
        assert any(secici in x['secici'] or secici in x.get('ikinci', '') for x in b), b
        assert b[0]['kutu'] and (g.cikti / b[0]['kirpinti']).stat().st_size > 100
    assert [(x['kural'], x['metin'], x['olcum']) for x in olc(saglam).bulgular] == []


#: Gerçek ekranda bir kez yanlış alarm vermiş düzenler: kapı burada susar.
SUSMALI = {
    'kisaltilmis_yazinin_gizli_ucu': '<div style="position:relative;height:30px"><div title="Rejeneratif'
    ' (Yakıtla Soğutma)" class="y" style="width:90px;overflow:hidden;text-overflow:ellipsis">Rejeneratif'
    ' (Yakıtla Soğutma)</div><div class="y" style="left:100px">Kaynak ortak</div></div>',
    'kapali_ayrinti': '<div><details><summary>Kaynak</summary>MMPDS-01 (Fty 345 MPa) alüminyum levha değerleri'
    '</details><p style="margin:0">Astar yoğunluğu</p></div>',
    'kaydirilan_tablo': '<div class="kart"><div style="overflow-x:auto"><p style="white-space:nowrap;margin:0">'
    'Karakteristik uzunluk L*</p></div></div>',
    'alt_simgeli_svg_yazisi': '<svg width="300" height="90"><text x="10" y="30">Ø<tspan dy="4">e</tspan></text>'
    '<text transform="translate(120 20) rotate(40)">L<tspan dy="4">toplam</tspan></text></svg>',
    'karisik_svg_yazisi': '<svg width="300" height="60"><text x="10" y="30">Çıkış <tspan>Ø230,4 mm'
    '</tspan></text></svg>',
    'tek_haneli_kucuk_genislik': '<div style="position:relative;height:30px"><span class="y" style="'
    'left:9px;font-size:12.5px;transform:translateX(-50%)">0</span></div>',
    'kisa_simge': '<p>dP = F_L^2*(p1 - F_F*p_v)</p>',
}


@pytest.mark.parametrize('ad', SUSMALI)
def test_eski_yanlis_alarmlar_susar(olc, ad):
    assert [(b['kural'], b['metin'], b['olcum']) for b in olc(SUSMALI[ad]).bulgular] == []


def test_tuval_yazisi_ortusmesi(olc):
    ciz = ('<canvas id="c" width="300" height="80"></canvas><script>const x=document.'
           'getElementById("c").getContext("2d");x.font="16px Arial";x.fillText("Oda",10,30);'
           'x.fillText("Boğaz",%d,30)</script>')
    assert [b['kural'] for b in olc(ciz % 20).bulgular] == ['ortusme']
    assert olc(ciz % 90).bulgular == []


def test_kipli_pencere_acikken_arkasi_olculmez(olc):
    """Perdenin altındaki kusur sayılmaz, pencerenin kendi kusuru sayılır."""
    arka = '<p>Basınç: undefined bar</p>'
    ac = '<dialog id="d"><p id="p">%s</p></dialog><script>d.showModal()</script>'
    assert [b['kural'] for b in olc(arka).bulgular] == ['ham_deger']
    assert olc(arka + ac % 'Proje aç').bulgular == []
    g = olc(arka + ac % 'Kütle NaN kg')
    assert [(b['kural'], b['metin']) for b in g.bulgular] == [('ham_deger', 'Kütle NaN kg')]


def test_karsitlik_wcag_uclari():
    assert gk.karsitlik((0, 0, 0), (255, 255, 255)) == pytest.approx(21)
    # WCAG'nin bilinen sınır grisi: beyaz üstünde #767676 geçer, #777777 kalır
    assert gk.karsitlik((118,) * 3, (255,) * 3) >= 4.5 > gk.karsitlik((119,) * 3, (255,) * 3)


def test_kume_genislik_ve_dil_tekrarini_birlestirir():
    b = {'kural': 'kucuk_yazi', 'ekran': 'sivi', 'secici': '.a > i:nth-of-type(%d)',
         'metin': 'x', 'kutu': [0, 0, 1, 1], 'olcum': {}}
    k = gk.kumele([dict(b, secici=b['secici'] % i, durum='tr/%d' % i) for i in (1, 2)])
    assert len(k) == 1 and k[0]['durumlar'] == ['tr/1', 'tr/2'] and k[0]['adet'] == 2


def test_cikis_kodu_olculemeyen_durumda_iki_yeni_kusurda_bir():
    r = {'gezilemeyen': [], 'durum_sayisi': 3, 'kusurlar': [{'kimlik': 'a'}]}
    assert gk.cikis_kodu(r) == 1
    assert gk.cikis_kodu(r, {'kusurlar': [{'kimlik': 'a'}]}) == 0
    assert gk.cikis_kodu(dict(r, gezilemeyen=[{}]), {'kusurlar': [{'kimlik': 'a'}]}) == 2
    assert gk.cikis_kodu(dict(r, durum_sayisi=0, kusurlar=[])) == 2


def test_gezilemeyen_ekran_sessiz_kalmaz(tarayici, tmp_path):
    b, taban = tarayici
    g = gk.Gezgin(b, taban + '/olmayan', tmp_path, gunluk=lambda m: None)
    g.tur(['acilis'], ['tr'], (1280,), ('bos',))
    r = gk.rapor_yaz(tmp_path, g, 1, {})
    assert gk.cikis_kodu(r) in (1, 2)
    assert any(x['kural'] == 'http' for x in g.bulgular) or g.gezilemeyen
    assert json.loads((tmp_path / 'rapor.json').read_text())['sema'] == 'hrma-gorsel-kapi/1'


def test_ara_sunucu_gercek_yaniti_saklar_yamayi_verir(tmp_path):
    """Aynı istek bir kez hesaplanır; kod değişince eski yanıt kullanılmaz."""
    sayac = []

    class I(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            n = int(self.headers.get('content-length') or 0)
            sayac.append((self.command, self.path, self.rfile.read(n)))
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"n": %d}' % len(sayac))
        do_POST = do_GET
    s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), I)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    (tmp_path / 'kok/hrma').mkdir(parents=True)
    (tmp_path / 'yama/static').mkdir(parents=True)
    (tmp_path / 'yama/static/a.css').write_text('p{}')

    def oku(o, yol, veri=None):
        with urllib.request.urlopen(o.url + yol, veri, timeout=10) as r:
            return r.read()
    try:
        for kaynak, beklenen in (('x = 1', b'{"n": 1}'), ('x = 2', b'{"n": 2}')):
            (tmp_path / 'kok/hrma/a.py').write_text(kaynak)
            o = gk.Onbellek(tmp_path / 'o', tmp_path / 'kok', 'http://127.0.0.1:%d'
                            % s.server_port, tmp_path / 'yama')
            assert oku(o, '/calculate', b'{}') == oku(o, '/calculate', b'{}') == beklenen
            assert (o.yeni, o.isabet) == (1, 1)
            assert oku(o, '/static/a.css') == b'p{}'
            o.kapat()
        assert [c[:2] for c in sayac] == [('POST', '/calculate')] * 2
    finally:
        s.shutdown()
        s.server_close()


def test_paralel_tur_birlestirir_dusen_sureci_soyler(tmp_path, monkeypatch):
    """Aynı kusur tek küme olur; düşen süreç ölçülmemiş durumdur; sunucu aynı anda iki
    analiz koştuğu için üçüncü analiz ekranı bekletilir."""
    import argparse
    import time
    kilit, acik, encok = threading.Lock(), [], []

    def kos(komut, **_):
        ekran, dil = komut[komut.index('--sayfa') + 1], komut[komut.index('--dil') + 1]
        yer = gk.Path(komut[komut.index('--cikti') + 1])
        with kilit:
            acik.append(ekran)
            encok.append(sum(e.startswith('analiz') for e in acik))
        time.sleep(.2)
        if ekran != 'sivi':
            gk.rapor_birles(yer, [{'kimlik': 'a', 'kural': 'kesik', 'onem': 3, 'ekran': ekran,
                                   'metin': 'x', 'secici': '#a', 'kirpinti': None,
                                   'durumlar': [dil]}],
                            [[ekran, dil]], [], 1, {'kip': 'tam'})
        with kilit:
            acik.remove(ekran)
        return argparse.Namespace(returncode=0 if ekran != 'sivi' else 9)

    monkeypatch.setattr(gk.subprocess, 'run', kos)
    a = argparse.Namespace(onbellek=None, kok=gk.Path(gk.__file__).parents[1], yama_agaci=None,
                           dil=None, kare=False, genislik=None, hal=None)
    r = gk.paralel_tur(a, 'http://127.0.0.1:9', tmp_path / 'c', tmp_path / 'g',
                       ['analiz_kati', 'analiz_sivi', 'analiz_hibrit', 'sivi'], 6, 0)
    assert max(encok) == 2 and len(encok) == 8
    assert r['durum_sayisi'] == 6 and len(r['kusurlar']) == 1
    assert len(r['kusurlar'][0]['durumlar']) == 6
    assert sorted(g['durum'][1] for g in r['gezilemeyen']) == ['en', 'tr']
    assert all('9 ile bitti' in g['neden'] for g in r['gezilemeyen'])
    assert gk.cikis_kodu(r) == 2

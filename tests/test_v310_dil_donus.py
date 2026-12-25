"""Bellekten açılan sayfanın dili ve açılışın yıldızları (3.1.0, node).

Skydive incelemesi, 24 Ara 2026, B-01: Ayarlar'da dil değişip "Önceki ekran" ile
dönülünce sayfa tarayıcının belleğinden (bfcache) eski diliyle geliyordu.
Playwright bu belleği varsayılan olarak kapattığı için tarayıcı testleri hatayı
göremezdi; tarayıcılı ikizi ``tests/ui/test_ui_dil_donus.py`` belleği açar.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='node kurulu değil')

DUZENEK = r"""
const fs = require('fs'), vm = require('vm');
const depo = { hrma_lang: 'en' }, dinle = {};
const w = { localStorage: { getItem: k => (k in depo ? depo[k] : null), setItem: (k, v) => { depo[k] = String(v); } },
            addEventListener: (ad, f) => { (dinle[ad] = dinle[ad] || []).push(f); }, console };
w.window = w; vm.createContext(w);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), w);
const cagri = []; w.I18N.onChange(d => cagri.push(d));
const olay = (ad, e) => (dinle[ad] || []).forEach(f => f(e)), iz = [];
const adim = ad => iz.push([ad, w.I18N.lang, cagri.length]);
adim('baslangic');
depo.hrma_lang = 'tr';                                   // başka sayfa dili değiştirdi
olay('pageshow', { persisted: false }); adim('ilk yukleme');
olay('storage', { key: 'baska_kayit' }); adim('baska kayit');
olay('pageshow', { persisted: true }); adim('bellekten donus');
olay('pageshow', { persisted: true }); adim('ayni dilde donus');
depo.hrma_lang = 'en'; olay('storage', { key: 'hrma_lang' }); adim('baska pencere');
delete depo.hrma_lang; olay('pageshow', { persisted: true }); adim('kayit yok');
console.log(JSON.stringify(iz));
"""


def _node(betik, *arg):
    # Betik stdin'den: Linux'ta tek argüman 128 KiB ile sınırlıdır.
    r = subprocess.run([NODE, '-', *map(str, arg)], input=betik,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_bellekten_donen_sayfa_saklanan_dile_gecer():
    iz = {ad: (dil, n) for ad, dil, n in
          _node(DUZENEK, KOK / 'hrma/static/js/i18n.js')}
    assert iz['baslangic'] == ('en', 0)
    # ilk yüklemede ve ilgisiz kayıtta sayfa boşuna yeniden çizilmez
    assert iz['ilk yukleme'] == ('en', 0)
    assert iz['baska kayit'] == ('en', 0)
    # bellekten dönüşte dil değişir ve sayfanın kendi dil yolu BİR kez koşar
    assert iz['bellekten donus'] == ('tr', 1)
    assert iz['ayni dilde donus'] == ('tr', 1)
    # açık duran ikinci pencere de geçer; kayıt silinmişse dil yerinde kalır
    assert iz['baska pencere'] == ('en', 2)
    assert iz['kayit yok'] == ('en', 2)


def test_acilis_ekrani_dil_kaydini_yuklemeyi_beklemeden_yapar():
    """Kayıt ``await``ten sonraysa yüklenirken ayrılan sayfa dönüşte eski dilde kalır."""
    kur = (KOK / 'hrma/static/ui/js/acilis.js').read_text('utf-8').split(
        'export async function kur', 1)[1]
    assert kur.index('I18N.onChange') < kur.index('await ')


def test_yildizlar_gercek_gokyuzu():
    """Konumlar katalogdan: kuzey yukarıda, doğu solda; parlak yıldız büyük çizilir."""
    betik = ("import(process.argv[2]).then(m => console.log(JSON.stringify("
             "JSON.parse(process.argv[3]).map(y => m.izdusum(y, 1440, 900)))))")
    # J2000 sağ açıklık, dik açıklık [derece], görünür kadir (SIMBAD)
    ad = {'Betelgeuse': (88.793, 7.407, 0.42), 'Rigel': (78.634, -8.202, 0.13),
          'Alnilam': (84.053, -1.202, 1.69), 'Sirius': (101.287, -16.716, -1.46)}
    kaynak = (KOK / 'hrma/static/ui/js/gokyuzu.js').read_text('utf-8')
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        m = Path(d) / 'gokyuzu.mjs'
        m.write_text(kaynak, 'utf-8')
        p = dict(zip(ad, _node(betik, m.as_uri(), json.dumps(list(ad.values())))))
    assert p['Betelgeuse']['y'] < p['Alnilam']['y'] < p['Rigel']['y']
    assert p['Sirius']['x'] < p['Betelgeuse']['x'] < p['Rigel']['x']
    assert p['Sirius']['r'] == max(q['r'] for q in p.values())
    # Betelgeuse ⟷ Rigel açısal uzaklığı 18,6°; ölçek 0,42 × genişlik / radyan
    uzak = ((p['Betelgeuse']['x'] - p['Rigel']['x']) ** 2
            + (p['Betelgeuse']['y'] - p['Rigel']['y']) ** 2) ** .5
    assert uzak / (.42 * 1440) * 57.29578 == pytest.approx(18.6, abs=.4)


def test_kod_sozcugu_sozluge_gore_yazilir():
    """Uyarı parametresinde gelen kod sözcüğü (feed_mode = "blowdown") ekrana
    sözüyle çıkar; sözlükte karşılığı olmayan metin olduğu gibi kalır."""
    betik = r"""
const fs = require('fs'), vm = require('vm'), w = { localStorage: { getItem: () => 'tr',
  setItem() {} }, addEventListener() {}, console };
w.window = w; vm.createContext(w);
for (const d of ['i18n.js', 'i18n_common.js'])
  vm.runInContext(fs.readFileSync(process.argv[2] + '/' + d, 'utf8'), w);
const k = 'warn.hybrid.of_shift_large', y = {};
for (const dil of ['tr', 'en']) { w.I18N.lang = dil;
  y[dil] = ['blowdown', 'regulated', 'başka'].map(m => w.I18N.tf(k, { feed_mode: m })); }
console.log(JSON.stringify(y));
"""
    y = _node(betik, KOK / 'hrma/static/js')
    assert 'kendi basıncıyla boşalan tank' in y['tr'][0]
    assert 'sabit oksitleyici debisi' in y['tr'][1]
    assert not any(m in t for t in y['tr'][:2] for m in ('blowdown', 'regulated'))
    assert 'self-pressurized tank' in y['en'][0] and 'başka' in y['en'][2]

# -*- coding: utf-8 -*-
"""V3.1.0 / ŞEHİR IŞIKLARI (A34, 23 Ara 2026) — gece ışığı verisi, katmanı ve
fırlatma saati bekçileri.

Kod: ``tools/harita_gece_uret.py`` (üretici), ``hrma/static/map/gece/`` (veri),
``launch_site_sky.js`` (GeceIsiklari, BasarimBekcisi, geceYarisi),
``launch_site_globe.js`` (setSkyTime, siteMidnightMs, setCityLights). Ölçütler ve
ekran ölçümleri: ``docs/scofield/raw/OH/V310/sehir-isik/``.

Yakalanan arıza sınıfları: kaydırılmış ya da aynalanmış ışık haritası, karo
kenarında dikiş, gündüz yanan şehir, kanıtsız dosyadan çizim, katman kapalıyken
giden istek, sınırsız büyüyen karo belleği, yalnız yavaş olan makinede haksız
kapanan katman, Güneş ile yıldızların ayrı anlara düşmesi, uçuş isteğine sızan
tarih. Sentetik diziler ve sahte çizici test altyapısıdır.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

KOK = pathlib.Path(__file__).resolve().parents[1]
if str(KOK / 'tools') not in sys.path:
    sys.path.insert(0, str(KOK / 'tools'))

import harita_gece_uret as hgu  # noqa: E402

JS = KOK / 'hrma' / 'static' / 'js'
GECE = KOK / 'hrma' / 'static' / 'map' / 'gece'
HARITA = GECE.parent
SABLON = KOK / 'hrma' / 'templates' / 'launch_site.html'
THREE_JS = KOK / 'hrma' / 'static' / 'vendor' / 'three-0.128.0.min.js'
NODE = shutil.which('node')
node_gerek = pytest.mark.skipif(NODE is None, reason='node bulunamadı')
veri_gerek = pytest.mark.skipif(not (GECE / 'manifest.json').is_file(), reason='seyrek ağaçta gece verisi yok')


@pytest.fixture(scope='module')
def kunye():
    return json.loads((GECE / 'manifest.json').read_text(encoding='utf-8'))


def _coz(yol) -> np.ndarray:
    with Image.open(yol) as im:
        return np.asarray(im.convert('RGB'))[..., 0]


# ---------------------------------------------------------------------------
# 1) Paketteki veri
# ---------------------------------------------------------------------------

@veri_gerek
def test_veri_kunyeyle_ayni_ve_butcede(kunye):
    """Her dosyanın baytı ve özeti künyede; fazladan dosya yok; toplam ≤ 6 MB."""
    diskte = {p.relative_to(GECE).as_posix() for p in GECE.rglob('*') if p.is_file()} - {'manifest.json'}
    assert diskte == set(kunye['files'])
    toplam = (GECE / 'manifest.json').stat().st_size
    for ad, k in kunye['files'].items():
        ham = (GECE / ad).read_bytes()
        assert len(ham) == k['bytes'] and hashlib.sha256(ham).hexdigest() == k['sha256'], ad
        assert len(ham) <= hgu.DOSYA_BUTCE_BAYT, ad
        toplam += len(ham)
    assert toplam <= hgu.BUTCE_BAYT
    assert kunye['provenance']['sha256'] == hgu.KAYNAK_SHA256


@veri_gerek
def test_isik_sehirlerin_ustunde(kunye):
    """Konum: nüfusu 1 milyonu geçen GeoNames şehirlerinin ≥ %95'inde 6 km içinde
    değer ≥ 128; açık deniz ve çöl karanlık. Ayna ya da yarım derece kayma bunu bozar."""
    g = kunye['grid']
    pay, b = g['pad_px'], g['tile_px']
    karolar = {(c, r): _coz(GECE / 'k' / ('%d_%d.webp' % (c, r)))[pay:pay + b, pay:pay + b] for c, r in kunye['tiles']}
    a = np.zeros((g['rows'] * b, g['columns'] * b), np.uint8)
    for (c, r), p in karolar.items():
        a[r * b:(r + 1) * b, c * b:(c + 1) * b] = p
    olcek = a.shape[1] / 360.0

    def cevre(la, lo, km):
        n = int(math.ceil(km / (111.32 / olcek)))
        y, x = int((90 - la) * olcek), int((lo + 180) * olcek)
        return a[max(0, y - n):y + n + 1, max(0, x - n):x + n + 1]

    d = json.loads((HARITA / 'places_detail.json').read_text(encoding='utf-8'))
    alan = d['fields'] if 'fields' in d else None
    satirlar = d['places'] if 'places' in d else d['rows']
    i = {ad: alan.index(ad) for ad in alan} if alan else {}
    nufus, enlem, boylam = (next(i[k] for k in ks if k in i) for ks in
                            (('population', 'pop'), ('lat', 'latitude'), ('lon', 'longitude')))
    buyuk = [s for s in satirlar if s[nufus] >= 1_000_000]
    assert len(buyuk) > 300
    iyi = sum(int(cevre(s[enlem], s[boylam], 6.0).max()) >= 128 for s in buyuk)
    assert iyi / len(buyuk) >= 0.95, '%d / %d' % (iyi, len(buyuk))
    for la, lo in ((43.2, 34.5), (23.0, 12.0), (-45.0, -120.0)):      # Karadeniz, Sahra, Güney Pasifik
        assert cevre(la, lo, 20.0).max() == 0, (la, lo)


@veri_gerek
def test_karo_paylari_komsuyla_ayni(kunye):
    """Karonun komşu payı, komşu karonun kendi pikselidir (yumuşatmada dikiş yok)."""
    g = kunye['grid']
    p, b = g['pad_px'], g['tile_px']
    oku = lambda c, r: _coz(GECE / 'k' / ('%d_%d.webp' % (c, r)))  # noqa: E731
    dogu, bati = oku(7, 1), oku(6, 1)
    assert np.array_equal(bati[:, p + b:], dogu[:, p:2 * p])
    assert np.array_equal(dogu[:, :p], bati[:, b:b + p])
    guney = oku(7, 2)
    assert np.array_equal(dogu[p + b:, :], guney[p:2 * p, :])


# ---------------------------------------------------------------------------
# 2) Üretici
# ---------------------------------------------------------------------------

def _sentetik():
    """360 × 180: 30 piksellik karo; bir karo aydınlık, biri eşikte, kalanı karanlık."""
    a = np.zeros((180, 360), np.uint8)
    a[10:20, 0:4] = 200
    a[10:20, 356:360] = 90
    a[65, 100] = hgu.KARANLIK_ESIK
    return a


def test_uretim_belirlenimci_ve_kayipsiz():
    a = _sentetik()
    bir, iki = hgu.uret(a), hgu.uret(a)
    assert bir == iki
    m = json.loads(bir['manifest.json'])
    assert m['tiles'] == [[0, 0], [11, 0]]                        # eşikteki karo yazılmaz
    assert [3, 2, hgu.KARANLIK_ESIK] in m['skipped_dark_tiles']['tiles']
    p = hgu.PAY
    k = hgu._coz(bir['k/0_0.webp'])
    assert np.array_equal(k[p:-p, p:-p], a[:30, :30])
    assert np.array_equal(k[p:-p, :p], a[:30, -p:])               # 180° boylamında sarar
    assert np.array_equal(k[:p, p:-p], np.repeat(a[:1, :30], p, axis=0))
    assert np.array_equal(hgu._coz(bir['genel.webp']), hgu.genel_doku(a))


def test_genel_doku_yarim_yukari_yuvarlar():
    a = np.array([[1, 0, 0], [0, 0, 0], [0, 0, 3]], np.uint8)      # 4/9 -> 0
    assert hgu.genel_doku(a)[0, 0] == 0
    a[0, 1] = 1                                                    # 5/9 -> 1
    assert hgu.genel_doku(a)[0, 0] == 1


def test_kaynak_kanitsizsa_dosya_yazilmaz(tmp_path):
    sahte = tmp_path / hgu.KAYNAK_ADI
    sahte.write_bytes(b'baska veri')
    hedef = tmp_path / 'cikti'
    assert hgu.main(['--kaynak', str(sahte), '--cikti', str(hedef)]) == 3
    assert hgu.main(['--kaynak', str(tmp_path / 'yok.tif'), '--cikti', str(hedef)]) == 3
    assert not hedef.exists()


def test_butce_asilirsa_uretim_durur(monkeypatch):
    monkeypatch.setattr(hgu, 'BUTCE_BAYT', 100)
    with pytest.raises(hgu.UretimHatasi) as e:
        hgu.uret(_sentetik())
    assert e.value.kod == 2


# ---------------------------------------------------------------------------
# 3) Katman (node)
# ---------------------------------------------------------------------------

HAZIRLIK = r"""
'use strict';
const fs = require('fs'), vm = require('vm'), crypto = require('crypto'), path = require('path');
const [JS, THREE_JS, GECE] = process.argv.slice(2);
const uyari = [];
const ctx = { console: { warn: m => uyari.push(String(m)), error: console.error, log: console.log }, Math, JSON, Promise,
              Map, setTimeout, performance: { now: () => 0 } };
ctx.window = ctx; vm.createContext(ctx);
vm.runInContext(fs.readFileSync(THREE_JS, 'utf8'), ctx);
for (const f of ['sky', 'globe']) vm.runInContext(fs.readFileSync(path.join(JS, 'launch_site_' + f + '.js'), 'utf8'), ctx);
const T = ctx.THREE, G = ctx.LaunchSiteGlobe, S = ctx.LaunchSiteSky, GI = S.GeceIsiklari;
const cizici = (ek, dpr) => ({ capabilities: Object.assign({ isWebGL2: true, maxTextureSize: 16384, getMaxAnisotropy: () => 16 }, ek || {}),
                               getPixelRatio: () => dpr || 1 });
const bekle = async () => { for (let i = 0; i < 60; i++) await new Promise(r => setTimeout(r, 0)); };
function katman(o) {
    o = o || {};
    const istek = [], sahne = new T.Scene(), ag = G.latLonToVec3((o.gunes || [-23.4, -165])[0], (o.gunes || [-23.4, -165])[1], 1);
    const k = new GI(Object.assign({ THREE: T, scene: sahne, latLonToXYZ: G.latLonToXYZ, globeRadius: 100, rEarthM: 6371000,
        gunes: ag, renderer: cizici(o.yetenek, o.dpr), baseUrl: 'gece/',
        digestImpl: b => Promise.resolve(crypto.createHash('sha256').update(Buffer.from(b)).digest('hex')),
        decodeImpl: b => Promise.resolve({ width: 1, height: 1, close() {} }),
        fetchImpl: tam => { const u = tam.slice(5); istek.push(u); const y = path.join(GECE, u); let b = fs.readFileSync(y);
            if (o.boz && u === o.boz) { b = Buffer.from(b); b[b.length - 1] ^= 1; }
            return Promise.resolve({ ok: true, json: () => Promise.resolve(JSON.parse(b.toString('utf8'))),
                arrayBuffer: () => Promise.resolve(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)) }); } }, {}));
    return { k, istek, sahne };
}
function kare(lat, lon, km) {
    const cam = new T.PerspectiveCamera(38, 1440 / 848, 0.01, 100000);
    cam.position.copy(G.latLonToVec3(lat, lon, 100 + km / 63.71)); cam.lookAt(0, 0, 0);
    cam.updateMatrixWorld(); cam.updateProjectionMatrix(); cam.matrixWorldInverse.copy(cam.matrixWorld).invert();
    return { camera: cam, target: new T.Vector3(), camAltitudeM: km * 1000,
             metersPerPixel: 2 * km * 1000 * Math.tan(19 * Math.PI / 180) / 848 };
}
// n kare, 16 ms arayla; her karede bekleyen sözler çözülür.
async function kos(k, f, pay, n, t0) { let t = t0 || 1000; for (let i = 0; i < n; i++) { k.update(f, pay, t); t += 16; if (i % 10 === 0) await bekle(); } return t; }
(async () => { const out = {};
"""
KAPANIS = r"""
out.uyari = uyari; process.stdout.write(JSON.stringify(out)); })().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(2); });
"""


def _kos(tmp_path, govde: str) -> dict:
    js = tmp_path / 'gece.js'
    js.write_text(HAZIRLIK + govde + KAPANIS, encoding='utf-8')
    r = subprocess.run([NODE, str(js), str(JS), str(THREE_JS), str(GECE)], capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout)


@node_gerek
def test_isik_yalniz_gecede(tmp_path):
    """Pay 0°'de ve gündüz 0, −12°'de 1, arada tekdüze; gölgelendirici aynı iki
    sınırı kullanır ve payı olmayan pikseli dokuya bakmadan atar."""
    r = _kos(tmp_path, "out.p = []; for (let y = 90; y >= -90; y -= 0.5) out.p.push([y, S.isikPayi(y)]);")
    p = r['p']
    assert all(v == 0 for y, v in p if y >= 0) and all(v == 1 for y, v in p if y <= -12)
    ara = [v for y, v in p if -12 <= y <= 0]
    assert all(b > a for a, b in zip(ara, ara[1:]))
    kod = (JS / 'launch_site_sky.js').read_text(encoding='utf-8')
    parca = kod[kod.index('var ISIK_PARCA'):kod.index('//: Işık payı')]
    assert 'smoothstep(uAlaca.x, uAlaca.y, -s)' in parca
    assert parca.index('if (pay <= 0.0) discard;') < parca.index('textureGrad(')
    # Satır 0 kuzeydir: doku çevrilmeden yüklenir, dikey eksen gölgelendiricide döner.
    assert 't = uKutu.xy + vec2(vUv.x, 1.0 - vUv.y) * uKutu.zw;' in parca and 't.flipY = false;' in kod
    assert re.search(r'uAlaca: \{ value: new opts\.THREE\.Vector2\(Math\.sin\(rad\(ISIK_BAS_DER\)\), Math\.sin\(rad\(ISIK_TAM_DER\)\)\)', kod)


@node_gerek
@veri_gerek
def test_kanit_ve_yetenek_kapilari(tmp_path):
    """WebGL2 yoksa istek yok; özet tutmazsa ağ kurulmaz; doku sınırı küçükse kapanır."""
    r = _kos(tmp_path, r"""
    const f = kare(42, 15, 18000);
    let a = katman({ yetenek: { isWebGL2: false } }); await kos(a.k, f, 1, 20); out.webgl1 = [a.k.getInfo().durum, a.istek.length, a.k.setAcik(true)];
    a = katman({ yetenek: { maxTextureSize: 4096 } }); await kos(a.k, f, 1, 20); out.kucuk = [a.k.getInfo().durum, a.k.getInfo().neden, a.istek];
    a = katman({ boz: 'genel.webp' }); await kos(a.k, f, 1, 20); out.bozuk = [a.k.getInfo().durum, !!a.k.genel, a.k.getInfo().cizilen, a.k.setAcik(true)];
    a = katman(); await kos(a.k, f, 1, 60); out.iyi = [a.k.getInfo().durum, a.k.getInfo().cizilen, a.k.getInfo().pay, a.istek];
""")
    assert r['webgl1'] == ['desteklenmiyor', 0, False]
    assert r['kucuk'] == ['desteklenmiyor', 'doku-siniri', ['manifest.json']]
    assert r['bozuk'] == ['hata', False, False, False]
    assert r['iyi'] == ['hazir', True, 1, ['manifest.json', 'genel.webp']]     # uzakta karo istenmez
    assert any('sha256 mismatch' in u for u in r['uyari'])


@node_gerek
@veri_gerek
def test_kapali_katman_istek_atmaz_ve_kapanis_yumusak(tmp_path):
    r = _kos(tmp_path, r"""
    const f = kare(42, 15, 5000);
    let a = katman(); a.k.setAcik(false); await kos(a.k, f, 1, 40); out.kapali = [a.istek.length, a.k.getInfo().cizilen];
    a = katman(); await kos(a.k, f, 0, 40); out.gunduz = a.istek.length;                 // gece/gündüz kapalı: pay 0
    a = katman(); let t = await kos(a.k, f, 1, 80); a.k.setAcik(false); const n = a.istek.length;
    const iz = []; for (let i = 0; i < 60; i++) { a.k.update(f, 1, t); t += 16; iz.push(a.k.getInfo().pay); }
    out.sonme = [iz[0], iz[20], iz[59], a.k.getInfo().cizilen, a.istek.length - n];
""")
    assert r['kapali'] == [0, False] and r['gunduz'] == 0
    ilk, orta, son, cizilen, istek = r['sonme']
    assert 1 > ilk > orta > 0 == son and cizilen is False and istek == 0


@node_gerek
@veri_gerek
def test_karolar_gecede_ve_ufkun_onunde(tmp_path):
    """Seçilen karoda gece vardır ve karo ufkun önündedir; sayı ve bellek sınırlı;
    genel dokunun payı ile karonun payı her an toplam 1."""
    r = _kos(tmp_path, r"""
    const a = katman(); let t = await kos(a.k, kare(42, 15, 4000), 1, 120);
    const g = a.k.gorunenKarolar(kare(42, 15, 4000)); out.sayi = g.length;
    const cam = G.latLonToVec3(42, 15, 1), sun = a.k._ortak.uGunes.value, ufuk = Math.acos(6371 / 10371);
    out.uygun = g.every(k => cam.angleTo(k.merkez) <= ufuk + k.aci && sun.angleTo(k.merkez) + k.aci >= Math.PI / 2);
    out.ilk = [g[0].c, g[0].r];
    out.toplam = Object.entries(a.k._karo).every(([i, e]) => !e.mesh || Math.abs(a.k._ag.value[i] - e.mesh.material.uniforms.uPayi.value) < 1e-12);
    out.cizilen = a.k.getInfo().karo.cizilen;
    const gun = katman({ gunes: [42, 15] }); await kos(gun.k, kare(42, 15, 1500), 1, 60); out.gunduzKaro = gun.k.gorunenKarolar(kare(42, 15, 1500)).length;
    let enCok = 0;
    for (let lo = -180; lo < 180; lo += 30) { t = await kos(a.k, kare(35, lo, 3000), 1, 90, t); enCok = Math.max(enCok, Object.keys(a.k._karo).length); }
    out.bellek = enCok; out.cocuk = a.k.grup.children.length;
""")
    assert r['uygun'] and r['toplam'] and r['ilk'] == [6, 1]                 # 0-30° D, 30-60° K
    assert 0 < r['sayi'] <= 24 and r['cizilen'] == r['sayi']
    assert r['gunduzKaro'] == 0
    assert r['bellek'] <= 32 + 24 and r['cocuk'] <= 1 + 32


@node_gerek
@veri_gerek
def test_karo_yerinde_ve_genelle_ayni_koseler(tmp_path):
    """Karonun köşeleri kendi enlem/boylam kutusundadır, doku eşlemesi aynı noktayı
    gösterir ve kenar köşeleri genel ağın köşeleridir (arada boşluk kalmaz)."""
    r = _kos(tmp_path, r"""
    const a = katman(); await kos(a.k, kare(42, 15, 3000), 1, 120);
    const gp = a.k.genel.geometry.attributes.position.array, kume = new Set();
    for (let i = 0; i < gp.length; i += 3) kume.add([gp[i], gp[i + 1], gp[i + 2]].map(v => v.toFixed(3)).join());
    out.sapma = 0; out.kopuk = 0; out.karo = 0;
    for (const [i, e] of Object.entries(a.k._karo)) { if (!e.mesh) continue; out.karo++;
        const c = i % 12, r = Math.floor(i / 12), p = e.mesh.geometry.attributes.position.array, u = e.mesh.geometry.attributes.uv.array;
        for (let j = 0; j < p.length / 3; j++) {
            const v = new T.Vector3(p[3 * j], p[3 * j + 1], p[3 * j + 2]), y = G.vec3ToLatLon(v);
            const la = 90 - 30 * (r + 1 - u[2 * j + 1]), lo = -180 + 30 * (c + u[2 * j]);
            out.sapma = Math.max(out.sapma, Math.abs(y.lat - la), Math.abs(((y.lon - lo + 540) % 360) - 180) * Math.cos(la * Math.PI / 180));
            if (!kume.has([v.x, v.y, v.z].map(q => q.toFixed(3)).join())) out.kopuk++;
        } }
""")
    assert r['karo'] >= 4 and r['sapma'] < 1e-4 and r['kopuk'] == 0


@node_gerek
def test_basarim_bekcisi(tmp_path):
    """Yavaş kart: kapanır ve kapalı kalır. Makine başka işten yavaşsa: denenir,
    geri açılır. Hızlı kart: hiç denenmez. Arka plan sekmesi ölçüm sayılmaz."""
    r = _kos(tmp_path, r"""
    const B = S.BasarimBekcisi, N = S.BEKCI.PENCERE;
    const oyna = (b, ms, n) => { let s; for (let i = 0; i < n; i++) s = b.kare(ms); return [b.evre, s]; };
    let b = new B(); out.hizli = oyna(b, 16, 5 * N);
    b = new B(); out.yavas1 = oyna(b, 50, N); out.yavas2 = oyna(b, 25, N); out.yavas3 = oyna(b, 16, 5 * N);
    b.serbestBirak(); out.elle = oyna(b, 80, 3 * N);
    b = new B(); oyna(b, 50, N); out.suclu_degil = oyna(b, 49, N); out.bir_daha = oyna(b, 60, 3 * N);
    b = new B(); for (let i = 0; i < 20 * N; i++) b.kare(i % 7 === 6 ? 3000 : 50); out.sekme = b.evre;
    b = new B(); let k = 0; while (b.evre !== 'kapali' && k < 200) { b.kare(b.evre === 'izle' ? 500 : 200); k++; } out.cokYavas = [b.evre, k];
""")
    assert r['hizli'] == ['izle', True]
    assert r['yavas1'] == ['dene', False] and r['yavas2'] == ['kapali', False] and r['yavas3'] == ['kapali', False]
    assert r['elle'] == ['serbest', True]
    assert r['suclu_degil'] == ['serbest', True] and r['bir_daha'] == ['serbest', True]
    assert r['sekme'] == 'izle'
    assert r['cokYavas'][0] == 'kapali' and r['cokYavas'][1] <= 28            # saniyede 2 kare: ~8 s'de karar


# ---------------------------------------------------------------------------
# 4) Fırlatma saati
# ---------------------------------------------------------------------------

@node_gerek
def test_secilen_an_gunesi_ve_yildizlari_birlikte_dondurur(tmp_path):
    """Grup dönüşü = −GMST(an); Güneş aynı andan; geçersiz an hiçbir şeyi değiştirmez."""
    kod = (JS / 'launch_site_globe.js').read_text(encoding='utf-8')
    m = re.search(r'this\._gokuYonelt = (function \(\) \{.*?\n        \});', kod, re.S)
    assert m, 'gök yönelimi tek işlevde kurulmuyor'
    r = _kos(tmp_path, r"""
    const yonelt = new Function('gmstDeg', 'deg2rad', 'return ' + %s)(G.gmstDeg, d => d * Math.PI / 180);
    const kure = Object.create(G.prototype);
    Object.assign(kure, { _skyGroup: { rotation: { y: 0 } }, _gokuYonelt: yonelt, _skyEpochMs: Date.UTC(2026, 11, 23, 12), _skyEpochChosen: false });
    kure._gokuYonelt();
    kure._sky = new S({ THREE: T, scene: new T.Scene(), latLonToXYZ: G.latLonToXYZ, globeRadius: 100, rEarthM: 6371000,
                        epochMs: kure._skyEpochMs, gmstDeg: kure._skyGmstDeg });
    const durum = () => ({ an: kure.getSkyInfo().epochMs, secili: kure.getSkyInfo().epochChosen, y: kure._skyGroup.rotation.y, gmst: kure.getSkyInfo().gmstDeg,
        gunes: kure.getSunInfo().altGunes, epoch: kure.getSunInfo().epochMs, vektor: kure._sky.ortu.material.uniforms.uGunes.value.toArray() });
    out.once = durum();
    out.kotu = [NaN, undefined, '2026', Infinity, Date.UTC(1999, 11, 31), Date.UTC(2100, 0, 1)].map(v => kure.setSkyTime(v)); out.kotuSonra = durum();
    const an = Date.UTC(2027, 5, 21, 3, 30); out.oldu = kure.setSkyTime(an); out.sonra = durum(); out.beklenen = { an, gmst: G.gmstDeg(an), gunes: S.altGunesNoktasi(an, G.gmstDeg(an)) };
    out.gy = [-80.6043, 28.97, 179.9, -179.9].map(lo => { const m = kure.siteMidnightMs(lo), g = S.altGunesNoktasi(m, G.gmstDeg(m)); return [m - an, m %% 60000, Math.abs(((g.lon - lo + 720) %% 360) - 180)]; });
    out.gyKotu = [kure.siteMidnightMs(NaN), kure.siteMidnightMs('x')];
    kure.setSkyTime(null); out.simdi = [Math.abs(kure.getSkyInfo().epochMs - Date.now()) < 5000, kure.getSkyInfo().epochChosen];
""" % json.dumps(m.group(1)))
    assert r['kotu'] == [False] * 6 and r['kotuSonra'] == r['once']
    s, b = r['sonra'], r['beklenen']
    assert r['oldu'] is True and s['an'] == s['epoch'] == b['an'] and s['secili'] is True
    assert abs(s['y'] + math.radians(b['gmst'])) <= 1e-9 and s['gmst'] == b['gmst'] and s['gunes'] == b['gunes']
    la, lo = math.radians(s['gunes']['lat']), math.radians(s['gunes']['lon'])
    assert np.allclose(s['vektor'], [math.cos(la) * math.cos(lo), math.sin(la), -math.cos(la) * math.sin(lo)], atol=1e-12)
    for fark, artik, kacik in r['gy']:
        assert abs(fark) <= 12.1 * 3600e3 and artik == 0 and kacik <= 0.13       # yarım dakika = 0,125°
    assert r['gyKotu'] == [None, None] and r['simdi'] == [True, False]


def test_an_kendiliginden_ilerlemez():
    """Animasyon döngüsü ve kare kancası anı değiştirmez; yıldız zamanı hesabı tek yerde."""
    kod = (JS / 'launch_site_globe.js').read_text(encoding='utf-8')
    dongu = kod[kod.index('prototype._animate = function'):kod.index('prototype._resize = function')]
    kare = kod[kod.index('prototype._emitFrame = function'):kod.index('prototype._updateNear = function')]
    for ad in ('setSkyTime', '_gokuYonelt', '_skyEpochMs'):
        assert ad not in dongu and ad not in kare
    assert len(re.findall(r'= gmstDeg\(', kod)) == 1


# ---------------------------------------------------------------------------
# 5) Sayfa, metin, lisans
# ---------------------------------------------------------------------------

def test_kutular_harita_grubunda_ve_ucus_istegine_girmez():
    html = SABLON.read_text(encoding='utf-8')
    grup = html[html.index('id="ls-g-harita"'):html.index('id="ls-ucur-cubuk"')]
    assert re.search(r'<input type="checkbox" id="ls-city-lights" checked>', grup)
    for kimlik in ('ls-sky-when', 'ls-sky-now', 'ls-sky-midnight', 'ls-sky-when-err', 'ls-city-lights-state'):
        assert 'id="%s"' % kimlik in grup, kimlik
    # Saat yalnız kendi bölümünde okunur; uçuş yükünü kuran koda sızmaz.
    betik = html[html.index('function anAlaniniBas()'):html.index("el('ls-sky-midnight').addEventListener")]
    assert html.count("el('ls-sky-when')") == betik.count("el('ls-sky-when')")
    assert 'ucusSonucunuGecersizKil' not in betik


def test_metinler_iki_dilde_ve_sablonla_ayni():
    sozluk = (JS / 'i18n_launch_site.js').read_text(encoding='utf-8')
    html = SABLON.read_text(encoding='utf-8')
    anahtarlar = ['site.cityLightsToggle', 'site.help.cityLights', 'site.cityLightsNote', 'site.cityLightsNoNight',
                  'site.cityLightsUnsupported', 'site.cityLightsError', 'site.cityLightsSlow', 'site.launchTime',
                  'site.help.launchTime', 'site.launchTimeNow', 'site.launchTimeMidnight', 'site.launchTimeInvalid',
                  'site.skyEpochChosen']
    for k in anahtarlar:
        d = re.findall(r"'%s': '((?:[^'\\]|\\.)*)'" % re.escape(k), sozluk)
        assert len(d) == 2 and d[0] != d[1], k
        assert ('data-i18n="%s"' % k in html) or ("'%s'" % k in html), k
    assert 'No city lights are drawn' not in sozluk + html and 'Şehir ışığı çizilmez' not in sozluk


def test_ipucu_balonu_kaydirilan_kutuda_kesilmez():
    """Kaydırılan panelde arka plan bulanıklığı, ekrana göre konumlanan "?"
    balonunu kutuya bağlar ve yarısını keser (ölçüldü: sağ yarı görünmüyordu)."""
    html = SABLON.read_text(encoding='utf-8')
    k = html.rindex('#ls-shell #ls-left, #ls-shell #ls-right, #ls-shell #ls-notes {')
    assert 'backdrop-filter: none' in html[k:html.index('}', k)]
    assert html.rindex('backdrop-filter: blur(18px); color: var(--ay)') < k          # aynı ağırlıkta, sonra gelir


@veri_gerek
def test_kaynak_satiri_ekranda_ve_lisansta(kunye):
    """NASA satırı künyede, notlar kutusunda (TR + EN) ve lisans klasöründe aynı kişileri anar."""
    bildirim = (KOK / 'packaging' / 'licenses' / 'THIRD_PARTY_NOTICES.txt').read_text(encoding='utf-8')
    bolum = bildirim[bildirim.index('== NASA Black Marble 2016'):]
    assert kunye['provenance']['sha256'] in bolum and 'hrma/static/map/gece/' in bolum
    sozluk = (JS / 'i18n_launch_site.js').read_text(encoding='utf-8')
    notlar = re.findall(r"'site\.cityLightsNote': '([^']*)'", sozluk)
    for metin in notlar + [bolum, kunye['provenance']['credit']]:
        for ad in ('NASA Earth Observatory', 'Joshua Stevens', 'Miguel Román', 'Suomi NPP'):
            assert ad in ' '.join(metin.split()), ad
    html = SABLON.read_text(encoding='utf-8')
    assert 'id="ls-city-lights-note" hidden' in html and 'gi.isiklar.cizilen' in html

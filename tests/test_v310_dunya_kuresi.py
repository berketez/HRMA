# -*- coding: utf-8 -*-
"""V3.1.0 / DÜNYA (22 Ara 2026) — Fırlatma Sahası küresinin bekçileri.

Kod: ``launch_site_cities.js`` (şehir işaretleri + yerleşim/yol vektörleri),
``launch_site_sky.js`` (Güneş, gece/gündüz sınırı, atmosfer kenarı),
``launch_site_globe.js`` (uzakta paketli karo, kademeli geçiş, tek düğme),
``launch_site_labels.js`` (şehir işaretine bağlı adlar),
``tools/harita_sehir_uret.py``. Ölçütler ve ekran ölçümleri:
``docs/scofield/raw/OH/V310/dunya/``.

Yakalanan arıza sınıfları: Güneş konumunun kayması (yayımlanmış örnek ve
astropy'ye karşı), üst üste binen şehir işaretleri, kanıtsız ya da sırası bozuk
veriden çizim, uzakta dış karo isteği, tam opak beliren karo, delikli çokgenin
yanlış doldurulması, kaynağı olmayan üretim. Küçük sentetik GeoJSON test
altyapısıdır; kullanıcıya gösterilen veri değildir.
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

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
for _yol in (str(KOK), str(KOK / 'tools')):
    if _yol not in sys.path:
        sys.path.insert(0, _yol)

import build_map_detail_assets as hat  # noqa: E402
import harita_sehir_uret as hsu  # noqa: E402

JS = KOK / 'hrma' / 'static' / 'js'
THREE_JS = KOK / 'hrma' / 'static' / 'vendor' / 'three-0.128.0.min.js'
HARITA = KOK / 'hrma' / 'static' / 'map'
SABLON = KOK / 'hrma' / 'templates' / 'launch_site.html'
I18N = JS / 'i18n_launch_site.js'
NODE = shutil.which('node')
node_gerek = pytest.mark.skipif(NODE is None, reason='node bulunamadı')

HAZIRLIK = r"""
'use strict';
const fs = require('fs'), vm = require('vm'), crypto = require('crypto'), path = require('path');
const JS = process.argv[2], THREE_JS = process.argv[3], HARITA = process.argv[4];
let saat = 0;
const ctx = { console, Math, JSON, Promise, Map, setTimeout, TextDecoder, performance: { now: () => saat },
              fetch: () => Promise.reject(new Error('ağ yok')) };
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(THREE_JS, 'utf8'), ctx);
for (const f of ['vectors', 'labels', 'sky', 'cities', 'globe'])
    vm.runInContext(fs.readFileSync(path.join(JS, 'launch_site_' + f + '.js'), 'utf8'), ctx);
const T = ctx.THREE, G = ctx.LaunchSiteGlobe, S = ctx.LaunchSiteSky, C = ctx.LaunchSiteCities,
      CV = ctx.LaunchSiteCityVectors, L = ctx.LaunchSiteLabels, V = ctx.LaunchSiteVectors;
const MPU = 6371000 / 100;
const ozet = b => Promise.resolve(crypto.createHash('sha256').update(Buffer.from(b)).digest('hex'));
function dosyaGetir(dizin, degistir) {
    return url => {
        const ad = url.split('/').pop(), yol = path.join(dizin, ad);
        if (!fs.existsSync(yol)) return Promise.resolve({ ok: false, status: 404 });
        let b = fs.readFileSync(yol);
        if (degistir) b = degistir(ad, b);
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(b.toString('utf8'))),
            arrayBuffer: () => Promise.resolve(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)) });
    };
}
// Kürenin kare yükü: tepeden (egim=0) ya da eğik bakış; ölçek tek formülle.
function kare(lat, lon, altKm, egimDeg, W, H) {
    W = W || 1440; H = H || 848;
    const cam = new T.PerspectiveCamera(38, W / H, 0.01, 100000);
    const n = G.latLonToVec3(lat, lon, 1), d = 100 + altKm * 1000 / MPU;
    cam.position.copy(n.clone().multiplyScalar(d));
    cam.lookAt(0, 0, 0);
    if (egimDeg) cam.rotateX(egimDeg * Math.PI / 180);
    cam.updateMatrixWorld(); cam.updateProjectionMatrix();
    cam.matrixWorldInverse.copy(cam.matrixWorld).invert();
    const mpp = 2 * (altKm * 1000 / MPU) * Math.tan(19 * Math.PI / 180) / H * MPU;
    return { camera: cam, target: new T.Vector3(), metersPerPixel: mpp, zWeb: Math.log2(G.Z_WEB_Z0_MPP / mpp),
             zMercator: Math.log2(G.Z_WEB_Z0_MPP / mpp), camAltitudeM: altKm * 1000, size: { width: W, height: H },
             globeRadius: 100, globalViewDist: 100 / Math.sin(19 * Math.PI / 180) * 1.25 };
}
function sehirler(ek) {
    return new C(Object.assign({ latLonToXYZ: G.latLonToXYZ, globeRadius: 100, rEarthM: 6371000,
        adKatla: L.adKatla, digestImpl: ozet, textDecoder: TextDecoder, fetchImpl: dosyaGetir(HARITA) }, ek || {}));
}
(async () => {
    const out = {};
"""
KAPANIS = r"""
    process.stdout.write(JSON.stringify(out));
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(2); });
"""


def _kos(tmp_path, govde: str, *ek: str) -> dict:
    js = tmp_path / 'dunya_kuresi.js'
    js.write_text(HAZIRLIK + govde + KAPANIS, encoding='utf-8')
    r = subprocess.run([NODE, str(js), str(JS), str(THREE_JS), str(HARITA), *ek],
                       capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout)


# ===========================================================================
# 1) Güneş konumu
# ===========================================================================

@node_gerek
def test_gunes_konumu_meeus_ornegi(tmp_path):
    """Meeus, Astronomical Algorithms, örnek 25.a: 1992-10-13 00:00 TD için
    görünür α = 198,38083°, δ = -7,78507°. TD - UT o tarihte ~59 s."""
    r = _kos(tmp_path, "out.k = S.gunesKonumu(Date.UTC(1992, 9, 13) - 59000);\n"
                       "out.bozuk = [S.gunesKonumu(NaN), S.gunesKonumu('x'), S.altGunesNoktasi(0, NaN)];\n")
    assert abs(r['k']['raDeg'] - 198.38083) <= 0.02
    assert abs(r['k']['decDeg'] - (-7.78507)) <= 0.02
    assert r['bozuk'] == [None, None, None]


@node_gerek
def test_gunes_konumu_gundonumu_ekinoks(tmp_path):
    """Gündönümünde dik açıklık eğikliğe eşit ve uç değerdedir; ekinoksta 0."""
    r = _kos(tmp_path, r"""
    const d = s => S.gunesKonumu(Date.parse(s)).decDeg;
    out.haz = [d('2026-06-20T08:24Z'), d('2026-06-21T08:24Z'), d('2026-06-22T08:24Z')];
    out.ara = [d('2026-12-20T20:50Z'), d('2026-12-21T20:50Z'), d('2026-12-22T20:50Z')];
    out.eki = [d('2026-03-20T14:46Z'), d('2026-09-23T00:05Z')];
""")
    assert r['haz'][1] > r['haz'][0] and r['haz'][1] > r['haz'][2]
    assert r['ara'][1] < r['ara'][0] and r['ara'][1] < r['ara'][2]
    assert abs(r['haz'][1] - 23.436) <= 0.02 and abs(r['ara'][1] + 23.436) <= 0.02
    assert max(abs(v) for v in r['eki']) <= 0.02


@node_gerek
def test_alt_gunes_noktasi_astropy_ile(tmp_path):
    """Bağımsız kâhin: astropy (ERFA) ile Güneş'in Dünya'ya bağlı çerçevedeki
    enlem/boylamı; 12 an, küre modülünün kendi GMST'siyle."""
    pytest.importorskip('astropy')
    from astropy.coordinates import ITRS, get_sun
    from astropy.time import Time
    from astropy.utils import iers
    iers.conf.auto_download = False
    iers.conf.auto_max_age = None                 # |UT1-UTC| < 0,9 s: boylamda < 0,004°
    iers.conf.iers_degraded_accuracy = 'warn'
    anlar = ['2026-01-07T03:10:00', '2026-02-11T12:00:00', '2026-03-20T14:46:00', '2026-04-15T21:33:00',
             '2026-05-14T06:05:00', '2026-06-21T08:24:00', '2026-07-26T17:47:00', '2026-08-30T23:59:00',
             '2026-09-23T00:05:00', '2026-11-03T12:00:00', '2026-12-21T20:50:00', '2026-12-22T15:36:00']
    r = _kos(tmp_path, "out.n = %s.map(s => { const ms = Date.parse(s + 'Z'); "
                       "return S.altGunesNoktasi(ms, G.gmstDeg(ms)); });\n" % json.dumps(anlar))
    for an, bizim in zip(anlar, r['n']):
        t = Time(an, scale='utc')
        g = get_sun(t).transform_to(ITRS(obstime=t))
        x, y, z = (float(v.value) for v in (g.cartesian.x, g.cartesian.y, g.cartesian.z))
        lat = math.degrees(math.atan2(z, math.hypot(x, y)))
        lon = math.degrees(math.atan2(y, x))
        assert abs(bizim['lat'] - lat) <= 0.02, an
        assert abs((bizim['lon'] - lon + 180) % 360 - 180) <= 0.02, (an, bizim, lon)


@node_gerek
def test_alacakaranlik_siniflari_ve_golge_payi(tmp_path):
    r = _kos(tmp_path, r"""
    out.d = [1, 0, -0.1, -6, -6.1, -12, -12.1, -18, -18.1].map(S.isikDurumu);
    out.p = [30, 0, -6, -12, -18, -60].map(S.golgePayi);
    const g = { lat: 10, lon: 20 };
    out.y = [S.gunesYuksekligi(10, 20, g), S.gunesYuksekligi(-10, -160, g), S.gunesYuksekligi(80, 20, g)];
""")
    assert r['d'] == ['gunduz', 'gunduz', 'sivil', 'sivil', 'denizci', 'denizci', 'astronomik', 'astronomik', 'gece']
    assert r['p'][0] == r['p'][1] == 0 and abs(r['p'][4] - 1) < 1e-12 and r['p'][5] == 1
    assert 0 < r['p'][2] < r['p'][3] < 1
    assert abs(r['y'][0] - 90) < 1e-6 and abs(r['y'][1] + 90) < 1e-6 and abs(r['y'][2] - 20) < 1e-9


def test_gunes_ile_yildizlar_ayni_ana_ait_ve_an_ekranda():
    g = (JS / 'launch_site_globe.js').read_text(encoding='utf-8')
    i = g.index('LaunchSiteGlobe.prototype._buildAtmosphere = function')
    govde = g[i:g.index('\n    };', i)]
    assert 'epochMs: this._skyEpochMs' in govde and 'gmstDeg: this._skyGmstDeg' in govde
    assert 'Date.now' not in (JS / 'launch_site_sky.js').read_text(encoding='utf-8')
    s = SABLON.read_text(encoding='utf-8')
    j = s.index('function gunesSatiri()')
    fn = s[j:s.index('\n    }\n', j)]
    assert 'g.epochMs' in fn and 'toISOString()' in fn and 'Date.now' not in fn
    assert "tf('site.sunTime'" in fn and 'UTC' in fn


# ===========================================================================
# 2) Şehir işaretleri
# ===========================================================================

@node_gerek
def test_en_yakin_buyuk_komsu_kaba_kuvvetle_ayni(tmp_path):
    r = _kos(tmp_path, r"""
    const v = JSON.parse(fs.readFileSync(path.join(HARITA, 'places_detail.json'), 'utf8'));
    const n = 3000, xyz = new Float64Array(3 * n);
    for (let i = 0; i < n; i++) G.latLonToXYZ(v.rows[i][1], v.rows[i][0], 1, xyz, 3 * i);
    const d = C.enYakinBuyuk(xyz, n); let enb = 0;
    for (let i = 0; i < n; i++) {
        let b = C.KOMSU_TAVANI;
        for (let j = 0; j < i; j++) b = Math.min(b, Math.hypot(xyz[3*i]-xyz[3*j], xyz[3*i+1]-xyz[3*j+1], xyz[3*i+2]-xyz[3*j+2]));
        enb = Math.max(enb, Math.abs(b - d[i]));
    }
    out.fark = enb; out.ilk = d[0];
""")
    assert r['fark'] < 1e-7
    assert abs(r['ilk'] - 0.1) < 1e-7       # en büyük şehrin büyük komşusu yok


@node_gerek
def test_isaretler_hicbir_gorunumde_ortusmez_ve_yaklasinca_cogalir(tmp_path):
    """Gerçek GeoNames verisi; tepeden ve eğik bakış, 18.090 km'den 40 km'ye."""
    r = _kos(tmp_path, r"""
    const c = sehirler(); await c.start(); out.durum = c.durum; out.n = c.n; out.g = [];
    for (const [la, lo] of [[41.0138, 28.9497], [28.3922, -80.6077], [5.1597, -52.6503], [30, 78]])
        for (const egim of [0, 12, 30]) {
            const satir = [];
            for (const alt of [18090, 7000, 3000, 1500, 700, 300, 40]) {
                const f = kare(la, lo, alt, alt > 3000 ? 0 : egim); c.update(f);
                const e = c.ekrandakiler(f); let enaz = 1e9;
                for (let i = 0; i < e.length; i++) for (let j = i + 1; j < e.length; j++)
                    enaz = Math.min(enaz, Math.hypot(e[i].x - e[j].x, e[i].y - e[j].y) - e[i].r - e[j].r);
                let kutu = 0;
                for (let i = 0; i < c.n; i++) if (Math.abs(c.lat[i] - la) <= 5 && Math.abs(c.lon[i] - lo) <= 5
                    && c._pay[c.cls[i]] > 0.5 && c.delta[i] * 6371000 / f.metersPerPixel >= c._yari[c.cls[i]] + c._yari[0] + 2) kutu++;
                satir.push([alt, e.length, enaz, kutu]);
            }
            out.g.push(satir);
        }
""")
    assert r['durum'] == 'hazir' and r['n'] > 60000
    for satir in r['g']:
        for alt, say, enaz, _k in satir:
            assert enaz >= 0, (alt, say, enaz)
        kutu = [x[3] for x in satir]
        assert kutu == sorted(kutu), kutu
    ist = r['g'][0]
    assert ist[0][1] >= 40                       # tüm Dünya: şehirler görünüyor
    assert ist[5][3] >= 5 * max(ist[1][3], 1)    # 300 km ⟷ 7000 km


@node_gerek
def test_kanit_tutmazsa_ya_da_sira_bozuksa_isaret_yok(tmp_path):
    r = _kos(tmp_path, r"""
    const boz = sehirler({ fetchImpl: dosyaGetir(HARITA, (ad, b) => { if (ad !== 'places_detail.json') return b;
        const y = Buffer.from(b); y[y.length - 3] ^= 1; return y; }) });
    await boz.start(); out.boz = [boz.durum, boz.hata, boz.n, boz.hazir()];
    const ozetsiz = sehirler({ fetchImpl: dosyaGetir(HARITA, (ad, b) => { if (ad === 'places_detail.json') return b;
        const m = JSON.parse(b.toString('utf8')); delete m.places_detail.sha256; return Buffer.from(JSON.stringify(m)); }) });
    await ozetsiz.start(); out.ozetsiz = [ozetsiz.durum, ozetsiz.hata];
    const s = sehirler(); out.sira = null;
    try { s._kur({ fields: ['lon','lat','name','pop','fcode'], rows: [[0,0,'a',10,'PPL'],[1,1,'b',20,'PPL']] }); }
    catch (e) { out.sira = e.message; }
""")
    assert r['boz'][0] == 'hata' and r['boz'][1] == 'sha256' and r['boz'][2] == 0 and r['boz'][3] is False
    assert r['ozetsiz'] == ['hata', 'sha256_yok']
    assert r['sira'] == 'siralama'


@node_gerek
def test_etiketler_sehir_isaretine_bagli_ve_tum_dunyada_sehir_adi_var(tmp_path):
    """Tüm Dünya'da tavan 40 (karar K-2) korunur, en az 8 şehir adı basılır;
    bir ad, kendisinden büyük şehrin işaretinin üstüne basılmaz; adın altında
    kalan küçük işaretler gizlenir."""
    r = _kos(tmp_path, r"""
    const c = sehirler(); await c.start(); out.g = [];
    const l = new L({ latLonToXYZ: G.latLonToXYZ, fetchImpl: dosyaGetir(HARITA), digestImpl: ozet,
        textDecoder: TextDecoder, getLang: () => 'tr', cities: c, measureText: m => 6.4 * m.length, now: () => saat });
    await l.start(); out.durum = [l.durum, l.hata];
    for (const [la, lo] of [[41.0138, 28.9497], [28.3922, -80.6077], [5.1597, -52.6503]])
        for (const alt of [18090.27, 7000, 1500]) {
            const f = kare(la, lo, alt); c.update(f); l.update(f);
            const p = l.getPlacements(), e = c.ekrandakiler(f, 0.5), giz = new Set(c._gizli || []);
            let ust = 0;
            for (const y of l._yerlesim) for (const s of e) {
                const si = l._sehirDizini(y.k);
                if (s.i !== si && !giz.has(s.i) && s.x + s.r > y.x0 && s.x - s.r < y.x1 && s.y + s.r > y.y0 + 1 && s.y - s.r < y.y1 - 1) ust++;
            }
            out.g.push({ alt, n: p.length, sehir: p.filter(x => x.tur === 'city' || x.tur === 'capital').length, ust,
                         tavan: l.getInfo().tavan });
        }
""")
    assert r['durum'] == ['hazir', None]
    for g in r['g']:
        assert g['ust'] == 0, g
        if g['alt'] > 10000:
            assert g['tavan'] == 40 and g['n'] <= 40 and g['sehir'] >= 8, g


# ===========================================================================
# 3) Uzakta paketli karo ve kademeli geçiş
# ===========================================================================

@node_gerek
def test_uzakta_yalniz_paketli_karo_istenir(tmp_path):
    from hrma.analysis import tile_cache as tc
    durum = {'tile_matrix': tc.matrix_geometry(), 'network_opt_in': {'param': 'net', 'value': '1'},
             'layers': tc.list_layers()}
    (tmp_path / 'durum.json').write_text(json.dumps(durum), encoding='utf-8')
    r = _kos(tmp_path, r"""
    const durum = JSON.parse(fs.readFileSync(process.argv[5], 'utf8'));
    ctx.fetch = () => Promise.resolve({ ok: true, json: () => Promise.resolve(durum) });
    out.g = {};
    for (const alt of [18090, 9000, 7000, 4000, 2000, 1501]) {
        const f = kare(41, 29, alt), istek = [];
        const k = Object.assign(Object.create(G.prototype), { _tiles: new Map(), _tileNextT: 0, _merkezDoku: null,
            camera: f.camera, controls: { target: new T.Vector3() }, container: { clientHeight: 848, clientWidth: 1440 } });
        k._buildTilePatch = function (a, z, x, y) { istek.push([a, z]); this._tiles.set(a + ':' + z + ':' + x + ':' + y, { mesh: {} }); };
        k._disposeTileEntry = () => {};
        saat += 1000; k._updateTilePatch(); await new Promise(r => setTimeout(r, 0));
        saat += 1000; k._tileNextT = 0; k._updateTilePatch();
        out.g[alt] = { n: istek.length, katman: [...new Set(istek.map(x => x[0]))], z: [...new Set(istek.map(x => x[1]))],
                       mpp: k.getScaleInfo().textureMpp };
    }
""", str(tmp_path / 'durum.json'))
    g = r['g']
    assert g['18090']['n'] == 0                              # taban doku ekrandan ince: gerek yok
    for alt in ('7000', '4000', '2000', '1501'):
        assert g[alt]['katman'] == ['bm_local'], (alt, g[alt])
        assert 0 < g[alt]['n'] <= 56, (alt, g[alt])
    assert g['7000']['mpp'] <= 3914 and g['1501']['mpp'] <= 1957


@node_gerek
def test_karo_kademeli_acilir_ve_r7_duzenine_doner(tmp_path):
    r = _kos(tmp_path, r"""
    const k = Object.assign(Object.create(G.prototype), { _gecisler: [] });
    const m = { renderOrder: 95, material: { opacity: 1, transparent: false, stencilWrite: true, polygonOffsetUnits: -1 } };
    const e = { mesh: m }; k._karoGecisBaslat(e, 5); out.a = [];
    out.basta = { ro: m.renderOrder, st: m.material.stencilWrite, tr: m.material.transparent };
    for (let i = 0; i < 30; i++) { k._karoGecisIlerlet(); out.a.push(m.material.opacity); saat += 16; }
    out.sonda = { ro: m.renderOrder, st: m.material.stencilWrite, tr: m.material.transparent,
                  pu: m.material.polygonOffsetUnits, op: m.material.opacity, kalan: k._gecisler.length };
    const p = { mesh: { renderOrder: 1, material: { opacity: 1 } }, paket: true }; k._karoGecisBaslat(p, 9);
    out.paket = p.mesh.material.opacity;
""")
    assert r['a'][0] == 0 and r['a'] == sorted(r['a']) and r['a'][-1] == 1
    assert 0 < r['a'][5] < 1
    assert r['basta'] == {'ro': pytest.approx(-0.895), 'st': False, 'tr': True}     # çizgilerin altında
    assert r['sonda'] == {'ro': 95, 'st': True, 'tr': False, 'pu': -1, 'op': 1, 'kalan': 0}
    assert r['paket'] == 1


def test_tek_dugme_indirme_ve_riza_baslatmaz():
    g = (JS / 'launch_site_globe.js').read_text(encoding='utf-8')
    i = g.index('LaunchSiteGlobe.prototype._detayNotu = function')
    govde = g[i:g.index('\n    };', i)]
    assert govde.count("'site.packCta'") == 1 and 'fetch' not in govde and '/api/' not in govde
    s = SABLON.read_text(encoding='utf-8')
    j = s.index('onDetailRequest: function')
    istek = s[j:s.index('onNetworkSetting: function', j)]
    assert "grupAc('ls-g-harita', true)" in istek and 'liste.open = true' in istek
    assert 'fetch' not in istek and '.click()' not in istek and 'setTileNetwork' not in istek


# ===========================================================================
# 4) Yerleşim alanı ve ana yol dönüştürücüsü + istemci
# ===========================================================================

def _ornek_kaynak(kok: pathlib.Path) -> dict:
    """Küçük sentetik GeoJSON: biri delikli üç çokgen, iki yol, bir feribot."""
    dis = [[28.0, 41.0], [28.0, 41.4], [28.6, 41.4], [28.6, 41.0], [28.0, 41.0]]        # saat yönü
    delik = [[28.2, 41.1], [28.4, 41.1], [28.4, 41.3], [28.2, 41.3], [28.2, 41.1]]      # tersi
    girinti = [[-80.0, 28.0], [-79.0, 28.0], [-79.0, 28.9], [-79.5, 28.2], [-80.0, 28.9], [-80.0, 28.0]]
    ucgen = [[-52.7, 5.0], [-52.5, 5.0], [-52.6, 5.2], [-52.7, 5.0]]
    def oz(g, k, mz, **ek):
        return {'type': 'Feature', 'geometry': {'type': g, 'coordinates': k}, 'properties': dict(min_zoom=mz, **ek)}
    yerlesim = {'type': 'FeatureCollection', 'features': [
        oz('Polygon', [dis, delik], 5.0), oz('MultiPolygon', [[girinti], [ucgen]], 3.6)]}
    yollar = {'type': 'FeatureCollection', 'features': [
        oz('LineString', [[28.0, 41.0], [28.5, 41.2], [29.0, 41.1]], 3.0, type='Major Highway'),
        oz('LineString', [[28.0, 41.0], [28.1, 41.9]], 7.6, type='Road'),
        oz('LineString', [[28.0, 40.0], [29.0, 40.5]], 4.0, type='Ferry Route')]}
    d = kok / hat.NE_ALT_DIZIN
    d.mkdir(parents=True)
    satir = []
    for ad, v in ((hsu.YERLESIM_DOSYASI, yerlesim), (hsu.YOL_DOSYASI, yollar)):
        b = json.dumps(v).encode()
        b += b' ' * max(0, hat.NE_EN_AZ_BAYT - len(b))
        (d / ad).write_bytes(b)
        satir.append('%s  %s/%s' % (hashlib.sha256(b).hexdigest(), hat.NE_ALT_DIZIN, ad))
    (kok / hat.SHA_LISTESI).write_text('\n'.join(satir) + '\n', encoding='utf-8')
    return {'cokgenler': [(dis, [delik]), (girinti, []), (ucgen, [])]}


@node_gerek
def test_donusturucu_sentetik_ornek_ve_istemci_ucgenlemesi(tmp_path):
    geometry = pytest.importorskip('shapely.geometry')
    kaynak, cikti = tmp_path / 'kaynak', tmp_path / 'cikti'
    ornek = _ornek_kaynak(kaynak)
    once = hat.HUCRE_Z
    assert hsu.main(['--kaynak', str(kaynak), '--cikti', str(cikti)]) == 0
    assert hat.HUCRE_Z == once                               # paylaşılan yazıcı kirlenmez
    m = json.loads((cikti / hsu.MANIFEST_ADI).read_text(encoding='utf-8'))
    ikili = (cikti / hsu.IKILI_ADI).read_bytes()
    sv = m['levels']['10m']
    assert m['format'] == 'HMV1' and ikili[:4] == b'HMV1'
    assert sv['sha256'] == hashlib.sha256(ikili).hexdigest() and sv['bytes'] == len(ikili)
    assert sv['layers']['urban_areas']['polygon_count'] == 3 and sv['layers']['urban_areas']['hole_count'] == 1
    assert sv['layers']['roads']['dropped_ferry'] == 1
    assert sv['layers']['roads']['dropped_above_max_min_zoom'] == 1
    r = _kos(tmp_path, r"""
    const D = process.argv[5], m = JSON.parse(fs.readFileSync(path.join(D, 'vectors_city_manifest.json'), 'utf8'));
    const sv = m.levels['10m'], b = fs.readFileSync(path.join(D, sv.file)), buf = b.buffer.slice(b.byteOffset, b.byteOffset + b.length);
    out.dogrula = [V.seviyeMetaDogrula(sv), V.ikiliDogrula(buf, sv)];
    let alan = 0, arka = 0, enUzun = 0;
    for (const c of sv.layers.urban_areas.cells) {
        const u = CV.blokUcgenleri(buf, c, m.coord_scale, m.min_zoom_absent, T), p = u.ucgenler;
        for (let i = 0; i < p.length; i += 6) {
            const a = ((p[i+2]-p[i])*(p[i+5]-p[i+1]) - (p[i+4]-p[i])*(p[i+3]-p[i+1])) / 2;
            if (a < 0) arka++; alan += a;
            enUzun = Math.max(enUzun, Math.hypot(p[i+2]-p[i], p[i+3]-p[i+1]) * 0.75);
        }
    }
    out.alan = alan; out.arka = arka; out.enUzun = enUzun;
    // Uçtan uca: istemci katmanı kurar ve çizer; paketteyse görünür.
    const sahne = new T.Scene(), sec = { THREE: T, scene: sahne, latLonToXYZ: G.latLonToXYZ, globeRadius: 100, rEarthM: 6371000,
        srgb: h => new T.Color(h), digestImpl: ozet };
    async function dene(fetchImpl) {
        const v = new CV(Object.assign({ fetchImpl }, sec)); const f = kare(41.2, 28.3, 300);
        v.update(kare(41.2, 28.3, 18090)); const once = v.durum; v.update(f); await v._soz; const cocuk = sahne.children.length;
        if (v.durum === 'hazir') { v.update(f); v.update(f); }
        const i = v.getInfo(); return { once, durum: i.durum, hata: i.hata, hucre: i.cizilenHucre, kose: i.cizilenKose, cocuk };
    }
    out.yok = await dene(dosyaGetir(HARITA));                 // paketteki dizin: dosya YOK
    out.boz = await dene(dosyaGetir(D, (ad, x) => { if (!ad.endsWith('.bin')) return x; const y = Buffer.from(x); y[40] ^= 1; return y; }));
    out.var = await dene(dosyaGetir(D));
""", str(cikti))
    assert r['dogrula'] == [None, None]
    beklenen = sum(geometry.Polygon(d, h).area for d, h in ornek['cokgenler'])
    assert abs(r['alan'] - beklenen) / beklenen <= 1e-6
    assert r['arka'] == 0 and r['enUzun'] <= 0.36
    assert r['var']['once'] == 'bekliyor'                    # uzakta hiç istenmez
    assert r['var']['durum'] == 'hazir' and r['var']['hucre'] > 0 and r['var']['kose'] > 0
    assert r['boz']['durum'] == 'hata' and r['boz']['hucre'] == 0
    if not (HARITA / hsu.MANIFEST_ADI).exists():
        assert r['yok'] == {'once': 'bekliyor', 'durum': 'yok', 'hata': None, 'hucre': 0, 'kose': 0, 'cocuk': 0}


def test_donusturucu_kaynaksiz_ya_da_kanitsiz_yazmaz(tmp_path, capsys):
    bos, cikti = tmp_path / 'bos', tmp_path / 'cikti'
    bos.mkdir()
    assert hsu.main(['--kaynak', str(bos), '--cikti', str(cikti)]) == 3
    kaynak = tmp_path / 'kaynak'
    _ornek_kaynak(kaynak)
    yol = kaynak / hat.NE_ALT_DIZIN / hsu.YOL_DOSYASI
    yol.write_bytes(yol.read_bytes()[:-1] + b'\n')           # sha256 artık tutmaz
    assert hsu.main(['--kaynak', str(kaynak), '--cikti', str(cikti)]) == 3
    assert not cikti.exists()
    (kaynak / hat.SHA_LISTESI).write_text('', encoding='utf-8')
    assert hsu.main(['--kaynak', str(kaynak), '--deneme']) == 3      # deneme paket dizinine yazamaz
    assert 'kaynak kanıtı' in capsys.readouterr().err


def test_donusturucu_butce_asilirsa_yazmaz(tmp_path, monkeypatch):
    kaynak, cikti = tmp_path / 'kaynak', tmp_path / 'cikti'
    _ornek_kaynak(kaynak)
    monkeypatch.setattr(hsu, 'BOYUT_BUTCESI_BAYT', 64)
    assert hsu.main(['--kaynak', str(kaynak), '--cikti', str(cikti)]) == 2
    assert not cikti.exists()


# ===========================================================================
# 5) Şablon ve sözlük
# ===========================================================================

ESKI_KIMLIKLER = """ls-a-azim ls-a-bodydia ls-a-bodylen ls-a-cd0 ls-a-chutearea ls-a-chutecd ls-a-chutedelay ls-a-drymass
ls-a-elev ls-a-fincount ls-a-finroot ls-a-finspan ls-a-finsweep ls-a-fintip ls-a-payloadm ls-a-payloadx ls-a-winddir
ls-a-windspeed ls-airframe-note ls-alt ls-apogee ls-apply ls-ballistic ls-basenote ls-clear-tiles ls-cur-lat ls-cur-lon
ls-cursor ls-downrange ls-events ls-exagg ls-file ls-file-wrap ls-fin-note ls-fixed-airframe-note ls-fly ls-follow ls-globe
ls-labels ls-lat ls-left ls-live-invalid ls-lon ls-ne-attr ls-notes ls-online ls-pack-attr ls-packs ls-packs-list
ls-packs-usage ls-playpause ls-presets ls-project ls-project-wrap ls-r-elev ls-r-erot ls-r-glocal ls-r-gstd ls-r-press
ls-r-relief ls-r-temp ls-range ls-reset ls-resolve ls-resolve-out ls-right ls-scale-cam ls-scale-len ls-scale-line
ls-scalebar ls-shell ls-sky-attr ls-sky-time ls-skynote ls-slosh-form ls-slosh-out ls-speed ls-stage ls-status ls-texmag
ls-texnote ls-tile-attr ls-tile-netoff ls-tile-network ls-tile-netwarn ls-tile-offline ls-tile-usage ls-time ls-time-help
ls-tlabel ls-topbar ls-trk ls-v-burntime ls-v-inertmass ls-v-propmass ls-v-thrust ls-vecnote ls-vehicle-name
ls-vehicle-note ls-vehicle-source ls-view-globe ls-view-site""".split()


def test_sablon_hicbir_eski_islev_kaybolmadi():
    s = SABLON.read_text(encoding='utf-8')
    for k in ESKI_KIMLIKLER:
        assert len(re.findall(r'id="%s"' % re.escape(k), s)) == 1, k
    # Notlar kutusu açılışta tek satır, gövdesi kapalı ama sayfada.
    assert '<div id="ls-notes" data-acik="0">' in s and '<div id="ls-notes-body" hidden>' in s
    # Uçuşu durduran alan kapalı grupta kalamaz.
    assert "classList.contains('ls-input-invalid')) grupAc(g.id, true)" in s
    i = [s.index('/static/js/launch_site_%s.js' % a) for a in ('vectors', 'labels', 'sky', 'cities', 'globe')]
    assert i == sorted(i)


def test_sozluk_yeni_anahtarlar_iki_dilde_ve_yedek_ayni():
    d = I18N.read_text(encoding='utf-8')
    s = SABLON.read_text(encoding='utf-8') + (JS / 'launch_site_globe.js').read_text(encoding='utf-8')
    blok = [b.split("            '")[1:] for b in d.split('// V3.1.0/DÜNYA:')[1:]]
    assert len(blok) == 2
    en, tr = ({m.group(1): m.group(2) for m in re.finditer(r"'(site\.[\w.]+)': '((?:[^'\\]|\\.)*)'", p.split('\n\n')[0])}
              for p in d.split('// V3.1.0/DÜNYA:')[1:])
    yeni = [k for k in en if d.count("'%s':" % k) == 2 and k in tr]
    for k in ('site.packCta', 'site.sunTime', 'site.sunAtSite', 'site.cityMarksNote', 'site.help.terminator',
              'site.notesButton', 'site.creditShort'):
        assert k in yeni, k
        assert k in s, k
        assert '—' not in en[k] and '—' not in tr[k]
        assert set(re.findall(r'\{(\w+)\}', en[k])) == set(re.findall(r'\{(\w+)\}', tr[k]))
    assert tr['site.packCta'] == 'Ayrıntı için harita paketi'

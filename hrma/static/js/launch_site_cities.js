/* HRMA — Fırlatma sahası küresi: nüfusa göre şehir işaretleri + şehir vektörleri
 * =============================================================================
 * launch_site_cities.js — V3.1.0 / DÜNYA (22 Ara 2026)
 *
 * İKİ KATMAN
 * ----------
 * 1. LaunchSiteCities — ŞEHİR İŞARETLERİ. Paketteki GeoNames dizini
 *    (hrma/static/map/places_detail.json: konum + nüfus, nüfus azalan sıra).
 *    İşaretin büyüklüğü nüfus SINIFIDIR; hangi sınıfın hangi ölçekte çıktığı
 *    SINIFLAR tablosundadır (HRMA'nın gösterim seçimi, fiziksel iddia değil).
 *    ÖRTÜŞMEZLİK KURALI: her şehrin kendisinden büyük EN YAKIN şehre
 *    uzaklığı (δ) yüklemede bir kez hesaplanır. Şehir, δ ekranda
 *    "kendi yarıçapı + en büyük yarıçap + boşluk" kadar açılınca çizilir.
 *    Herhangi iki şehirden küçük olanın δ'sı aralarındaki uzaklığı aşamaz;
 *    dolayısıyla çizilen iki işaret örtüşmez ve yaklaştıkça yenileri açılır.
 *    Kural köşe gölgelendiricisindedir: 70 bin nokta tek çizim çağrısı,
 *    kare başına işlemci işi yok. gorunurluk() aynı kuralın JS eşidir
 *    (etiket modülü ve ölçüm kullanır).
 * 2. LaunchSiteCityVectors — YERLEŞİM ALANI + ANA YOL. Natural Earth
 *    (urban areas, roads); tools/harita_sehir_uret.py'nin ürettiği HMV1
 *    ikilisi. Dosya pakette YOKSA katman hiç kurulmaz, ekranda iz bırakmaz.
 *
 * DÜRÜSTLÜK
 * ---------
 *  - İşaret bir harita simgesidir: şehrin sınırını, ışığını ya da yapısını
 *    göstermez; ışıma yoktur, gece yüzünde "şehir ışığı" gibi davranmaz.
 *    Gerçek şehir ışıkları çizilirken (launch_site_sky.js, A34) gece yüzündeki
 *    işaretler soldurulur: beyaz nokta ışık sanılmaz, ışığı örtmez.
 *  - Kanıt (bayt + sha256) tutmazsa katman 'hata' olur, hiç işaret çizilmez.
 *  - Nüfus sayısı ekrana yazılmaz (kaynak yılı kayıt başına değişir);
 *    gösterge yalnız sınıf sınırlarını söyler.
 *
 * Bağımlılık: THREE (three-0.128.0) kurucuya verilir; vektör katmanı HMV1
 * okuyucusunu launch_site_vectors.js'ten kullanır (ikinci okuyucu yok).
 */
(function (global) {
    'use strict';

    // ---- Nüfus sınıfları (gösterim seçimi) --------------------------------
    // nufus: sınıfın alt sınırı; r: işaret yarıçapı [CSS px]; mpp: sınıfın
    // göründüğü en kaba ekran ölçeği [m/px] (üstünde çizilmez).
    var SINIFLAR = [
        { nufus: 10e6, r: 7.0, mpp: Infinity },
        { nufus: 5e6, r: 5.8, mpp: Infinity },
        { nufus: 1e6, r: 4.6, mpp: 20000 },
        { nufus: 500e3, r: 3.8, mpp: 7000 },
        { nufus: 100e3, r: 3.1, mpp: 3000 },
        { nufus: 50e3, r: 2.6, mpp: 1300 },
        { nufus: 0, r: 2.1, mpp: 600 }
    ];
    var R_ENB = SINIFLAR[0].r;
    var BOSLUK_PX = 2.0;            // iki işaret arasında kalan en az boşluk
    var ACILMA = 1.25;              // eşikten eşik·1,25'e kadar kademeli belirme
    // İşaret ölçeği: uzakta küçük, yakında tam boy (ekran ölçeğine göre).
    var OLCEK_UZAK = 0.72, OLCEK_UZAK_MPP = 14000.0, OLCEK_YAKIN_MPP = 3000.0;
    var UFUK_COS = [0.10, 0.24];    // kürenin kenarında sönme (yüzey normali · bakış)

    // En yakın büyük komşu araması: birim küre kirişi. Bundan uzağı
    // ayırt etmek gerekmez (en kaba görünümde ~14,7 km/px · 16 px = 236 km).
    var KOMSU_TAVANI = 0.10;        // 637 km
    var IZGARA_H = 0.02;            // arama ızgarası adımı (127 km)

    var MANIFEST = 'places_detail_manifest.json';
    var ALANLAR = ['lon', 'lat', 'name', 'pop', 'fcode'];
    var BASKENT_KODU = 'PPLC';      // GeoNames: ülke başkenti
    var ESLESME_DEG = 0.35;         // etiket kaydı ile şehir kaydı en çok bu kadar ayrı (~39 km)
    var DOSYA_ADI_DESENI = /^[a-z0-9_]+\.(bin|json)$/;
    var SHA256_DESENI = /^[0-9a-f]{64}$/;

    function kirp(v, a, b) { return Math.max(a, Math.min(b, v)); }
    function yumusak(a, b, x) { var t = kirp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); }

    //: Nüfus -> sınıf dizini. Nüfusu olmayan kayıt en küçük sınıftadır.
    function sinif(nufus) {
        for (var i = 0; i < SINIFLAR.length; i++) if (nufus >= SINIFLAR[i].nufus) return i;
        return SINIFLAR.length - 1;
    }

    //: İşaret ölçeği (0,72..1) — ekran ölçeğinin logaritmasıyla.
    function isaretOlcegi(mpp) {
        var t = yumusak(Math.log(OLCEK_YAKIN_MPP), Math.log(OLCEK_UZAK_MPP), Math.log(Math.max(mpp, 1e-3)));
        return 1 + (OLCEK_UZAK - 1) * t;
    }

    //: Sınıfın bu ekran ölçeğindeki görünürlüğü (0..1).
    function sinifPayi(s, mpp) {
        var e = SINIFLAR[s].mpp;
        return e === Infinity ? 1 : 1 - yumusak(e, e * ACILMA, mpp);
    }

    //: δ'nın ekranda kapladığı uzunluğun görünürlüğe katkısı (0..1).
    function aralikPayi(deltaPx, yaricapPx, olcek) {
        var g = yaricapPx + R_ENB * olcek + BOSLUK_PX;
        return yumusak(g, g * ACILMA, deltaPx);
    }

    /* En yakın BÜYÜK komşuya kiriş uzaklığı (birim küre). xyz nüfus azalan
       sıradadır; i. kayıt yalnız kendisinden öncekilerle karşılaştırılır.
       KOMSU_TAVANI içinde büyük komşusu olmayan kayıt tavanı alır. */
    function enYakinBuyuk(xyz, n) {
        var G = Math.ceil(2 / IZGARA_H) + 1, halka = Math.ceil(KOMSU_TAVANI / IZGARA_H);
        var bas = new Int32Array(G * G * G).fill(-1), sonra = new Int32Array(n);
        var d = new Float32Array(n);
        function hucre(v) { return kirp(Math.floor((v + 1) / IZGARA_H), 0, G - 1); }
        for (var i = 0; i < n; i++) {
            var x = xyz[3 * i], y = xyz[3 * i + 1], z = xyz[3 * i + 2];
            var a = hucre(x), b = hucre(y), c = hucre(z), en = KOMSU_TAVANI * KOMSU_TAVANI;
            for (var h = 0; h <= halka; h++) {
                // h halkasındaki en yakın nokta en az (h-1)·adım uzaktadır.
                if (h > 1 && (h - 1) * IZGARA_H * (h - 1) * IZGARA_H >= en) break;
                for (var p = a - h; p <= a + h; p++) {
                    if (p < 0 || p >= G) continue;
                    for (var q = b - h; q <= b + h; q++) {
                        if (q < 0 || q >= G) continue;
                        var kenar = (p === a - h || p === a + h || q === b - h || q === b + h);
                        var adim = kenar || h === 0 ? 1 : 2 * h;
                        for (var r = c - h; r <= c + h; r += adim) {
                            if (r < 0 || r >= G) continue;
                            for (var j = bas[(p * G + q) * G + r]; j >= 0; j = sonra[j]) {
                                var dx = xyz[3 * j] - x, dy = xyz[3 * j + 1] - y, dz = xyz[3 * j + 2] - z;
                                var k = dx * dx + dy * dy + dz * dz;
                                if (k < en) en = k;
                            }
                        }
                    }
                }
            }
            d[i] = Math.sqrt(en);
            var kk = (a * G + b) * G + c;
            sonra[i] = bas[kk]; bas[kk] = i;
        }
        return d;
    }

    function hexOzet(buf) {
        var b = new Uint8Array(buf), s = '';
        for (var i = 0; i < b.length; i++) s += (b[i] < 16 ? '0' : '') + b[i].toString(16);
        return s;
    }

    function ozetleyici(opts) {
        if (opts.digestImpl) return opts.digestImpl;
        var c = global.crypto && global.crypto.subtle;
        return (c && c.digest) ? function (buf) { return c.digest('SHA-256', buf).then(hexOzet); } : null;
    }

    function getirici(opts) {
        var f = opts.fetchImpl || (typeof fetch !== 'undefined' ? fetch.bind(global) : null);
        var taban = opts.baseUrl || '/static/map/';
        return function (ad, tur) {
            if (!f) return Promise.reject(new Error('fetch_yok'));
            return f(taban + ad).then(function (r) {
                if (!r || !r.ok) throw new Error('http_' + (r ? r.status : 0));
                return tur === 'json' ? r.json() : r.arrayBuffer();
            });
        };
    }

    var GECE_SOLMA = 0.72;      // ışıklı gecede işaretin yitirdiği saydamsızlık payı (görsel)

    // ---- Gölgelendiriciler (işaretler) ------------------------------------
    var KOSE = [
        'attribute float aDelta; attribute float aSinif; attribute float aBaskent; attribute float aGizli;',
        'uniform float uF; uniform float uDpr; uniform float uOlcek; uniform float uKaldir; uniform float uR;',
        'uniform float uYari[7]; uniform float uPay[7]; uniform vec3 uGunes; uniform float uIsik;',
        'varying float vA; varying float vR; varying float vB;',
        'void main(){',
        '  int s = int(aSinif + 0.5); float r = 2.0; float pay = 0.0;',
        '  for (int i = 0; i < 7; i++) { if (i == s) { r = uYari[i]; pay = uPay[i]; } }',
        '  vec3 n = normalize(position); vec3 p = position * uKaldir;',
        '  vec3 bak = cameraPosition - p; float m = length(bak); float c = dot(n, bak / m);',
        '  vec4 mv = viewMatrix * vec4(p, 1.0);',
        '  float dpx = aDelta * uR * max(c, 0.0) * uF / max(-mv.z, 1e-6);',
        '  float R0 = r + uYari[0] + ' + BOSLUK_PX.toFixed(1) + ';',
        '  vA = pay * smoothstep(R0, R0 * ' + ACILMA.toFixed(2) + ', dpx)',
        '     * smoothstep(' + UFUK_COS[0].toFixed(2) + ', ' + UFUK_COS[1].toFixed(2) + ', c);',
        // Şehir ışığı çizilen gecede işaret geri çekilir: beyaz nokta ışık
        // sanılmasın, şehrin gerçek ışığını örtmesin (adı aynen durur).
        '  vA *= 1.0 - ' + GECE_SOLMA.toFixed(2) + ' * uIsik * smoothstep(0.0, 0.2079, -dot(n, uGunes));',
        '  vR = r * uDpr; vB = aBaskent;',
        '  gl_PointSize = 2.0 * (vR + 1.5 * uDpr);',
        // Yatık bakışta işaretin alt yarısı zemine gömülmesin: kameraya doğru
        // işaret yarıçapının yüzeydeki izdüşümü kadar çekilir (yalnız derinlik).
        '  float cek = min((r + 2.0) * (-mv.z) / uF * sqrt(max(1.0 - c * c, 0.0)) / max(c, 0.15) + 1e-4 * m, 0.5 * m);',
        '  vec4 q = projectionMatrix * viewMatrix * vec4(p + bak / m * cek, 1.0);',
        '  gl_Position = projectionMatrix * mv; gl_Position.z = q.z / q.w * gl_Position.w;',
        '  if (vA < 0.02 || aGizli > 0.5) gl_Position = vec4(2.0, 2.0, 2.0, 1.0); }'].join('\n');
    var PARCA = [
        'uniform float uDpr; varying float vA; varying float vR; varying float vB;',
        'void main(){',
        '  float d = length(gl_PointCoord - 0.5) * 2.0 * (vR + 1.5 * uDpr);',
        '  float dis = 1.0 - smoothstep(vR + 0.4 * uDpr, vR + 1.4 * uDpr, d);',   // koyu kontur
        '  float ic = 1.0 - smoothstep(vR - 0.6 * uDpr, vR + 0.2 * uDpr, d);',
        '  float oyuk = vB * (1.0 - smoothstep(0.42 * vR, 0.42 * vR + uDpr, d));', // başkent: halka
        '  vec3 dolgu = mix(vec3(0.95, 0.965, 0.98), vec3(1.0, 0.82, 0.48), vB);',
        '  vec3 kontur = vec3(0.03, 0.05, 0.08);',
        '  float a = max(dis * 0.85, ic); if (a * vA < 0.01) discard;',
        '  gl_FragColor = vec4(mix(kontur, dolgu, ic * (1.0 - oyuk)), a * vA); }'].join('\n');

    // ===================================================================
    // LaunchSiteCities
    // ===================================================================
    // opts: THREE, scene, latLonToXYZ, globeRadius, rEarthM, adKatla(ad),
    //       baseUrl?, fetchImpl?, digestImpl?, textDecoder?, pixelRatio?
    function LaunchSiteCities(opts) {
        this.opts = opts;
        this.durum = 'bekliyor';     // bekliyor | yukleniyor | hazir | hata
        this.hata = null;
        this.n = 0;
        this.mesh = null;
        this.acik = true;
        this.kunye = null;
        this._mpp = null;
        this._yari = new Float32Array(SINIFLAR.length);
        this._pay = new Float32Array(SINIFLAR.length);
        this._getir = getirici(opts);
        this._digest = ozetleyici(opts);
    }

    LaunchSiteCities.prototype.start = function () {
        var self = this;
        if (this.durum !== 'bekliyor') return this._soz;
        this.durum = 'yukleniyor';
        this._soz = this._getir(MANIFEST, 'json').then(function (m) {
            var meta = m && m.places_detail;
            // İstekten ÖNCE (fail-closed): dosya adı, bayt sayısı ve sha256.
            if (!meta || typeof meta.file !== 'string' || !DOSYA_ADI_DESENI.test(meta.file)) throw new Error('dosya_adi');
            if (!(meta.bytes > 0)) throw new Error('boyut_yok');
            if (typeof meta.sha256 !== 'string' || !SHA256_DESENI.test(meta.sha256)) throw new Error('sha256_yok');
            return self._getir(meta.file, 'bin').then(function (buf) {
                if (buf.byteLength !== meta.bytes) throw new Error('boyut');
                if (!self._digest) throw new Error('ozet_yok');
                return self._digest(buf).then(function (o) {
                    if (o !== meta.sha256) throw new Error('sha256');
                    var TD = self.opts.textDecoder || global.TextDecoder;
                    return JSON.parse(new TD('utf-8').decode(new Uint8Array(buf)));
                });
            });
        }).then(function (veri) {
            if (self._disposed) return;
            self._kur(veri);
            self.durum = 'hazir';
        }).catch(function (e) {
            if (self._disposed) return;
            self.durum = 'hata';
            self.hata = String(e && e.message || e);
        });
        return this._soz;
    };

    LaunchSiteCities.prototype._kur = function (veri) {
        if (!veri || !veri.fields || !veri.rows) throw new Error('bicim');
        var d = {}, i;
        for (i = 0; i < ALANLAR.length; i++) {
            d[ALANLAR[i]] = veri.fields.indexOf(ALANLAR[i]);
            if (d[ALANLAR[i]] < 0) throw new Error('alan_' + ALANLAR[i]);
        }
        var n = veri.rows.length, xyz = new Float64Array(3 * n), cls = new Uint8Array(n);
        var lat = new Float32Array(n), lon = new Float32Array(n), bas = new Uint8Array(n);
        var ad = new Array(n), adDizin = new Map(), onceki = Infinity, katla = this.opts.adKatla;
        for (i = 0; i < n; i++) {
            var r = veri.rows[i], nf = r[d.pop];
            // Örtüşmezlik kuralı nüfus azalan sıraya dayanır: bozuksa kurma.
            if (!(nf <= onceki)) throw new Error('siralama');
            onceki = nf;
            lat[i] = r[d.lat]; lon[i] = r[d.lon]; ad[i] = r[d.name];
            this.opts.latLonToXYZ(r[d.lat], r[d.lon], 1, xyz, 3 * i);
            cls[i] = sinif(nf);
            bas[i] = r[d.fcode] === BASKENT_KODU ? 1 : 0;
            if (katla) {
                var k = katla(r[d.name]), l = adDizin.get(k);
                if (l) l.push(i); else adDizin.set(k, [i]);
            }
        }
        this.n = n; this.xyz = xyz; this.lat = lat; this.lon = lon; this.cls = cls;
        this.baskent = bas; this.ad = ad; this._adDizin = adDizin;
        this.delta = enYakinBuyuk(xyz, n);
        var p = veri.provenance || {};
        this.kunye = { kaynak: p.source || null, atif: p.attribution || null };
        if (this.opts.THREE && this.opts.scene) this._meshKur();
    };

    LaunchSiteCities.prototype._meshKur = function () {
        var T = this.opts.THREE, R = this.opts.globeRadius, n = this.n, i;
        var pos = new Float32Array(3 * n), s = new Float32Array(n), b = new Float32Array(n);
        for (i = 0; i < 3 * n; i++) pos[i] = this.xyz[i] * R;
        for (i = 0; i < n; i++) { s[i] = this.cls[i]; b[i] = this.baskent[i]; }
        var g = new T.BufferGeometry();
        g.setAttribute('position', new T.BufferAttribute(pos, 3));
        g.setAttribute('aDelta', new T.BufferAttribute(this.delta, 1));
        g.setAttribute('aSinif', new T.BufferAttribute(s, 1));
        g.setAttribute('aBaskent', new T.BufferAttribute(b, 1));
        this._aGizli = new T.BufferAttribute(new Float32Array(n), 1);
        if (T.DynamicDrawUsage) this._aGizli.setUsage(T.DynamicDrawUsage);
        g.setAttribute('aGizli', this._aGizli);
        var m = new T.ShaderMaterial({
            uniforms: { uF: { value: 1 }, uDpr: { value: 1 }, uOlcek: { value: 1 }, uKaldir: { value: 1 },
                        uGunes: { value: this._gunes = new T.Vector3() }, uIsik: { value: 0 },
                        uR: { value: R }, uYari: { value: this._yari }, uPay: { value: this._pay } },
            vertexShader: KOSE, fragmentShader: PARCA, transparent: true, depthWrite: false });
        this.mesh = new T.Points(g, m);
        this.mesh.name = 'launch_site_cities';
        this.mesh.frustumCulled = false;
        // Çizgilerden (<= 5) sonra: işaret kıyı ve sınır çizgisinin üstünde.
        this.mesh.renderOrder = 6;
        this.mesh.visible = false;
        this.opts.scene.add(this.mesh);
    };

    // Kare kancası (LaunchSiteGlobe.addFrameListener yükü).
    LaunchSiteCities.prototype.update = function (f) {
        if (this.durum !== 'hazir') return;
        var mpp = f.metersPerPixel, ol = isaretOlcegi(mpp);
        this._mpp = mpp; this._olcek = ol;
        for (var s = 0; s < SINIFLAR.length; s++) {
            this._yari[s] = SINIFLAR[s].r * ol;
            this._pay[s] = sinifPayi(s, mpp);
        }
        this._f = f.size.height / (2 * Math.tan(f.camera.fov * Math.PI / 360));
        if (!this.mesh) return;
        var V = global.LaunchSiteVectors, u = this.mesh.material.uniforms;
        u.uF.value = this._f; u.uOlcek.value = ol;
        u.uDpr.value = this.opts.pixelRatio ? this.opts.pixelRatio() : 1;
        u.uKaldir.value = (V && V.kaldirmaOlcegi) ? V.kaldirmaOlcegi(f.camAltitudeM, this.opts.rEarthM) : 1;
        this.mesh.visible = this.acik;
    };

    //: Gece ışığı bilgisi (küre getSunInfo()): Güneş'in tepede olduğu nokta ve
    //: çizilen şehir ışığının payı (0..1). Işık yoksa işaretler aynen kalır.
    LaunchSiteCities.prototype.setNight = function (g) {
        if (!this.mesh) return;
        var i = g && g.altGunes && g.isiklar, p = i ? i.pay : 0;
        if (p > 0) {
            var y = this.opts.latLonToXYZ(g.altGunes.lat, g.altGunes.lon, 1, this._gy || (this._gy = [0, 0, 0]), 0);
            this._gunes.set(y[0], y[1], y[2]);
        }
        this.mesh.material.uniforms.uIsik.value = p;
    };

    LaunchSiteCities.prototype.setVisible = function (acik) {
        this.acik = acik === true;
        if (this.mesh && !this.acik) this.mesh.visible = false;
        return this.acik;
    };

    LaunchSiteCities.prototype.hazir = function () { return this.durum === 'hazir' && this.acik; };
    LaunchSiteCities.prototype.yaricapPx = function (i) { return this._yari[this.cls[i]]; };

    /* Bir şehrin bu karedeki görünürlüğü (gölgelendiricinin JS eşi):
       {aralik, toplam}. aralik = δ kuralı ve ufuk; toplam = sınıf payı dahil.
       Dönüş nesnesi yeniden kullanılır. */
    LaunchSiteCities.prototype.gorunurluk = function (i, f) {
        var o = this._g || (this._g = { aralik: 0, toplam: 0 });
        var R = this.opts.globeRadius, c = f.camera.position, e = f.camera.matrixWorldInverse.elements;
        var nx = this.xyz[3 * i], ny = this.xyz[3 * i + 1], nz = this.xyz[3 * i + 2];
        var px = nx * R, py = ny * R, pz = nz * R;
        var bx = c.x - px, by = c.y - py, bz = c.z - pz, m = Math.sqrt(bx * bx + by * by + bz * bz);
        var cs = (nx * bx + ny * by + nz * bz) / m;
        var derin = -(e[2] * px + e[6] * py + e[10] * pz + e[14]);
        o.aralik = o.toplam = 0;
        if (!(cs > 0) || !(derin > 0)) return o;
        o.aralik = aralikPayi(this.delta[i] * R * cs * this._f / derin, this._yari[this.cls[i]], this._olcek)
                 * yumusak(UFUK_COS[0], UFUK_COS[1], cs);
        o.toplam = o.aralik * this._pay[this.cls[i]];
        return o;
    };

    /* Etiket kaydını şehirle eşle: aynı ad (katlanmış) ve ESLESME_DEG içinde,
       en kalabalık olan. Bulunamazsa -1 (eşleme uydurulmaz). */
    LaunchSiteCities.prototype.esle = function (adlar, lat, lon) {
        var katla = this.opts.adKatla, en = -1;
        if (!katla || !this._adDizin) return -1;
        for (var a = 0; a < adlar.length; a++) {
            if (!adlar[a]) continue;
            var l = this._adDizin.get(katla(adlar[a]));
            for (var j = 0; l && j < l.length; j++) {
                var i = l[j], dl = Math.abs(((this.lon[i] - lon + 540) % 360) - 180);
                if (Math.abs(this.lat[i] - lat) <= ESLESME_DEG
                        && dl * Math.cos(lat * Math.PI / 180) <= ESLESME_DEG && (en < 0 || i < en)) en = i;
            }
        }
        return en;
    };

    /* Ekrandaki işaretler [{i, ad, x, y, r, a}]: etiket modülü adların
       altına düşen işaretleri buradan bulur; ölçüm ve test de bunu okur.
       Ucuz eleme: nüfus azalan sıra sayesinde görünmeyen sınıfların hepsi
       dizinin sonundadır; kalanlar görüş konisinin gördüğü başlıkla süzülür. */
    LaunchSiteCities.prototype.ekrandakiler = function (f, esik) {
        var out = [], R = this.opts.globeRadius, W = f.size.width, H = f.size.height;
        var P = f.camera.projectionMatrix.elements, V = f.camera.matrixWorldInverse.elements;
        var c = f.camera.position, D = Math.sqrt(c.x * c.x + c.y * c.y + c.z * c.z);
        // Bakış ışınıyla kamera-merkez ekseni arasındaki en büyük açı: eksen
        // sapması + köşegen yarı görüş açısı; ufku aşarsa bütün yüz.
        var yari = Math.atan(Math.hypot(W, H) / 2 / this._f);
        var sapma = Math.acos(kirp((c.x * V[2] + c.y * V[6] + c.z * V[10]) / D, -1, 1));
        var psi = Math.min(yari + sapma, Math.PI / 2), sn = D / R * Math.sin(psi);
        var bas = (sn >= 1) ? Math.acos(R / D) : Math.asin(sn) - psi;
        var cosBas = Math.cos(Math.min(bas + 0.01, Math.PI)), ux = c.x / D, uy = c.y / D, uz = c.z / D;
        for (var i = 0; i < this.n; i++) {
            if (this._pay[this.cls[i]] <= 0) break;          // sınıf payı sıraya göre azalır
            if (this.xyz[3 * i] * ux + this.xyz[3 * i + 1] * uy + this.xyz[3 * i + 2] * uz < cosBas) continue;
            var g = this.gorunurluk(i, f).toplam;
            if (!(g > (esik || 0.02))) continue;
            var x = this.xyz[3 * i] * R, y = this.xyz[3 * i + 1] * R, z = this.xyz[3 * i + 2] * R;
            var vx = V[0] * x + V[4] * y + V[8] * z + V[12], vy = V[1] * x + V[5] * y + V[9] * z + V[13];
            var vz = V[2] * x + V[6] * y + V[10] * z + V[14];
            var sx = (P[0] * vx / -vz + 1) * 0.5 * W, sy = (1 - P[5] * vy / -vz) * 0.5 * H;
            if (sx < 0 || sy < 0 || sx > W || sy > H) continue;
            out.push({ i: i, ad: this.ad[i], x: sx, y: sy, r: this._yari[this.cls[i]], a: g });
        }
        return out;
    };

    /* Adların altında kalan işaretleri gizle (etiket modülü çağırır). `dizi`
       şehir dizinleridir; bir önceki kümenin yerini alır. */
    LaunchSiteCities.prototype.gizle = function (dizi) {
        var e = this._gizli || (this._gizli = []), a = this._aGizli, i, ayni = e.length === dizi.length;
        for (i = 0; ayni && i < e.length; i++) ayni = e[i] === dizi[i];
        if (ayni) return;
        this._gizli = dizi.slice();
        if (!a) return;
        for (i = 0; i < e.length; i++) a.array[e[i]] = 0;
        for (i = 0; i < dizi.length; i++) a.array[dizi[i]] = 1;
        a.needsUpdate = true;
    };

    LaunchSiteCities.prototype.getInfo = function () {
        return { durum: this.durum, hata: this.hata, sehir: this.n, acik: this.acik,
                 mpp: this._mpp, olcek: this._olcek, kunye: this.kunye,
                 siniflar: SINIFLAR.map(function (s, i) {
                     return { nufus: s.nufus, r: s.r, pay: this._pay[i] };
                 }, this) };
    };

    LaunchSiteCities.prototype.dispose = function () {
        this._disposed = true;
        if (!this.mesh) return;
        if (this.mesh.parent) this.mesh.parent.remove(this.mesh);
        this.mesh.geometry.dispose(); this.mesh.material.dispose();
        this.mesh = null;
    };

    // ===================================================================
    // LaunchSiteCityVectors — yerleşim alanı + ana yol (HMV1)
    // ===================================================================
    var SEHIR_MANIFEST = 'vectors_city_manifest.json';
    var SEHIR_BASAMAK = '10m';
    var KATMAN = {
        // Yerleşim: soluk dolgu + ince kenar; yol: ince çizgi. mpp: katmanın
        // göründüğü en kaba ekran ölçeği (gösterim seçimi; uzakta ağ gibi
        // görünüp haritayı örtüyordu). sira: gece örtüsünün (-0,4) ALTINDA,
        // yani gece yüzünde zeminle birlikte kararır; ışık gibi parlamaz.
        // Renkler sRGB hex, srgb() ile lineere çevrilir (P12aB4-20).
        urban_areas: { tur: 'alan', renk: 0xe9dcc8, opaklik: 0.34, kenar: 0.50, sira: -0.43, mpp: 6000.0 },
        roads: { tur: 'cizgi', renk: 0xeee6d8, opaklik: 0.55, sira: -0.41, mpp: 2600.0 }
    };
    var ISTEK_MPP = 6000.0;         // bu ölçekten yakında bir kez istenir
    var UCGEN_KENAR_DEG = 0.25;     // dolgu üçgeni kenarı bu açıdan uzunsa bölünür
    // O kenarın küreden sarkması R(1-cos(0,1443°)) = 20 m; dolgu derinlikte
    // bu payla öne alınır (polygonOffset), geometrik yükseltme yapılmaz.
    var SARKMA_M = 25.0;
    var KURMA_BUTCESI_MS = 5.0;

    //: Halkaların işaretli alanı [derece²]; > 0 = saat yönünün tersi (dış).
    function halkaAlani(p) {
        var a = 0;
        for (var i = 0, j = p.length - 1; i < p.length; j = i++) a += p[j][0] * p[i][1] - p[i][0] * p[j][1];
        return a / 2;
    }

    /* HMV1 bloğundaki halkaları (dış halka saatin tersi, delikleri hemen
       ardından saat yönünde; kapalı: ilk = son köşe) üçgenlere çevirir.
       Dönüş: {ucgenler:[[lon,lat]x3 düz dizi], esikler, kumulatif} — üçgenler
       min_zoom sırasında. Üçgenleyici THREE.ShapeUtils (earcut). */
    function blokUcgenleri(buf, h, olcek, yok, THREE) {
        var nv = h.vertex_count, nl = h.line_count, off = h.offset, i, k;
        var v = new Int32Array(buf, off, 2 * nv), uz = new Uint32Array(buf, off + 8 * nv, nl);
        var mz = new Uint8Array(buf, off + 8 * nv + 4 * nl, nl), s = 0, coklar = [], son = null;
        for (i = 0; i < nl; i++) {
            var p = [], n = uz[i];
            for (k = 0; k + 1 < n; k++) p.push([v[2 * (s + k)] / olcek, v[2 * (s + k) + 1] / olcek]);
            s += n;
            if (p.length < 3) continue;
            if (halkaAlani(p) > 0) { son = { dis: p, delik: [], z: mz[i] === yok ? 0 : mz[i], sira: i }; coklar.push(son); }
            else if (son) son.delik.push(p);       // sahipsiz delik çizilmez
        }
        coklar.sort(function (a, b) { return (a.z - b.z) || (a.sira - b.sira); });
        var out = [], esik = [], kum = [];
        function nokta(q) { return new THREE.Vector2(q[0], q[1]); }
        function ekle(a, b, c, derinlik) {
            var ko = Math.cos((a[1] + b[1] + c[1]) / 3 * Math.PI / 180);
            function u(x, y) { return Math.hypot((x[0] - y[0]) * ko, x[1] - y[1]); }
            if (derinlik < 8 && Math.max(u(a, b), u(b, c), u(c, a)) > UCGEN_KENAR_DEG) {
                var ab = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], bc = [(b[0] + c[0]) / 2, (b[1] + c[1]) / 2],
                    ca = [(c[0] + a[0]) / 2, (c[1] + a[1]) / 2];
                ekle(a, ab, ca, derinlik + 1); ekle(ab, b, bc, derinlik + 1);
                ekle(ca, bc, c, derinlik + 1); ekle(ab, bc, ca, derinlik + 1);
                return;
            }
            // Dış yüz: (doğu, kuzey, yukarı) sağ elli, saat yönünün tersi ön yüzdür.
            if ((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]) < 0) { var t = b; b = c; c = t; }
            out.push(a[0], a[1], b[0], b[1], c[0], c[1]);
        }
        for (i = 0; i < coklar.length; i++) {
            var q = coklar[i], hepsi = q.dis;
            var yuz = THREE.ShapeUtils.triangulateShape(q.dis.map(nokta), q.delik.map(function (x) { return x.map(nokta); }));
            for (k = 0; k < q.delik.length; k++) hepsi = hepsi.concat(q.delik[k]);
            for (k = 0; k < yuz.length; k++) ekle(hepsi[yuz[k][0]], hepsi[yuz[k][1]], hepsi[yuz[k][2]], 0);
            if (i + 1 === coklar.length || coklar[i + 1].z !== q.z) { esik.push(q.z); kum.push(out.length / 2); }
        }
        return { ucgenler: out, esikler: esik, kumulatif: kum };
    }

    // opts: THREE, scene, latLonToXYZ, srgb, globeRadius, rEarthM, baseUrl?, fetchImpl?, digestImpl?
    function LaunchSiteCityVectors(opts) {
        this.opts = opts;
        this.durum = 'bekliyor';     // bekliyor | yukleniyor | hazir | yok | hata
        this.hata = null;
        this.hucreler = [];
        this._getir = getirici(opts);
        this._digest = ozetleyici(opts);
        this._ciz = { hucre: 0, kose: 0 };
        this.kunye = null;
    }

    LaunchSiteCityVectors.prototype._yukle = function () {
        var self = this, V = global.LaunchSiteVectors;
        this.durum = 'yukleniyor';
        this._soz = this._getir(SEHIR_MANIFEST, 'json').then(function (m) {
            var sv = m && m.levels && m.levels[SEHIR_BASAMAK];
            if (!V || !m || m.format !== 'HMV1' || m.byte_order !== 'little' || !(m.coord_scale > 0)
                    || !(m.min_zoom_scale > 0) || !sv) throw new Error('manifest');
            var neden = V.seviyeMetaDogrula(sv);
            if (neden) throw new Error(neden);
            self.manifest = m;
            return self._getir(sv.file, 'bin').then(function (buf) {
                var n2 = V.ikiliDogrula(buf, sv);
                if (n2) throw new Error(n2);
                if (!self._digest) throw new Error('ozet_yok');
                return self._digest(buf).then(function (o) {
                    if (o !== sv.sha256) throw new Error('sha256');
                    if (!self._disposed) self._kur(buf, sv);
                });
            });
        }).catch(function (e) {
            var neden = String(e && e.message || e);
            // Dosya pakette yok (404): beklenen durum, hata değil.
            self.durum = neden === 'http_404' ? 'yok' : 'hata';
            self.hata = self.durum === 'yok' ? null : neden;
        });
        return this._soz;
    };

    LaunchSiteCityVectors.prototype._kur = function (buf, sv) {
        var T = this.opts.THREE, V = global.LaunchSiteVectors;
        this.buf = buf;
        this.kok = new T.Group();
        this.kok.name = 'launch_site_city_vectors';
        this.malzeme = {};
        for (var ad in sv.layers) {
            if (!Object.prototype.hasOwnProperty.call(sv.layers, ad) || !KATMAN[ad]) continue;
            var st = KATMAN[ad], renk = this.opts.srgb(st.renk);
            var cizgi = new T.LineBasicMaterial({ color: renk, transparent: true, depthWrite: false,
                                                  opacity: st.tur === 'alan' ? st.kenar : st.opaklik });
            var alan = st.tur !== 'alan' ? null : new T.MeshBasicMaterial({
                color: renk, transparent: true, depthWrite: false, opacity: st.opaklik,
                polygonOffset: true, polygonOffsetFactor: 0, polygonOffsetUnits: -1 });
            var ml = this.malzeme[ad] = { stil: st, cizgi: cizgi, alan: alan, pay: 0 };
            for (var i = 0; i < sv.layers[ad].cells.length; i++) {
                var c = sv.layers[ad].cells[i];
                this.hucreler.push({ meta: c, kapak: V.hucreKapagi(c.bbox), stil: st, cizgi: cizgi, alan: alan, ml: ml, m: null });
            }
        }
        this.opts.scene.add(this.kok);
        this.kunye = this.manifest.provenance || null;
        this.durum = 'hazir';
    };

    LaunchSiteCityVectors.prototype._hucreKur = function (h) {
        var T = this.opts.THREE, V = global.LaunchSiteVectors, m = this.manifest, R = this.opts.globeRadius, self = this;
        h.m = [];
        function ekle(Tur, konum, mat, esik, kum, sira) {
            var g = new T.BufferGeometry();
            g.setAttribute('position', new T.BufferAttribute(konum, 3));
            g.computeBoundingSphere();
            var o = new Tur(g, mat);
            o.renderOrder = sira; o.visible = false;
            self.kok.add(o);
            h.m.push({ o: o, esik: esik, kum: kum });
        }
        if (h.alan) {
            var u = blokUcgenleri(this.buf, h.meta, m.coord_scale, m.min_zoom_absent, T);
            var p = new Float32Array(u.ucgenler.length / 2 * 3);
            for (var i = 0; i < u.ucgenler.length / 2; i++)
                this.opts.latLonToXYZ(u.ucgenler[2 * i + 1], u.ucgenler[2 * i], R, p, 3 * i);
            ekle(T.Mesh, p, h.alan, u.esikler, u.kumulatif, h.stil.sira);
        }
        var k = V.blokKonumlari(this.buf, h.meta, m.coord_scale, m.min_zoom_absent, this.opts.latLonToXYZ, R);
        ekle(T.LineSegments, k.positions, h.cizgi, k.esikler, k.kumulatif, h.stil.sira + 0.005);
    };

    LaunchSiteCityVectors.prototype.update = function (f) {
        if (this.durum === 'bekliyor' && f.metersPerPixel < ISTEK_MPP) { this._yukle(); return; }
        if (this.durum !== 'hazir' || this._disposed) return;
        var V = global.LaunchSiteVectors, simdi = function () {
            return (global.performance && global.performance.now) ? global.performance.now() : Date.now();
        };
        var ol = V.kaldirmaOlcegi(f.camAltitudeM, this.opts.rEarthM), bitis = simdi() + KURMA_BUTCESI_MS;
        this.kok.scale.setScalar(ol);
        var T = this.opts.THREE;
        this._pr = this._pr || new T.Frustum(); this._pv = this._pv || new T.Matrix4(); this._ks = this._ks || new T.Sphere();
        f.camera.updateMatrixWorld();
        this._pr.setFromProjectionMatrix(this._pv.multiplyMatrices(f.camera.projectionMatrix, f.camera.matrixWorldInverse));
        // Derinlik adımı ~ z² / (near · 2^24); near = 0,3 · mesafe (küre kuralı).
        var uz = Math.max(f.camAltitudeM, 1) / this.opts.rEarthM * this.opts.globeRadius;
        var adimM = uz * uz / (f.camera.near * 16777216) * this.opts.rEarthM / this.opts.globeRadius;
        var birim = -Math.ceil(SARKMA_M / Math.max(adimM, 1e-9));
        var zo = this.manifest.min_zoom_scale, hs = 0, ks = 0, k;
        for (k in this.malzeme) {
            if (!Object.prototype.hasOwnProperty.call(this.malzeme, k)) continue;
            var ml = this.malzeme[k];
            ml.pay = 1 - yumusak(ml.stil.mpp / ACILMA, ml.stil.mpp, f.metersPerPixel);
            ml.cizgi.opacity = ml.pay * (ml.alan ? ml.stil.kenar : ml.stil.opaklik);
            if (ml.alan) { ml.alan.opacity = ml.pay * ml.stil.opaklik; ml.alan.polygonOffsetUnits = birim; }
        }
        for (var i = 0; i < this.hucreler.length; i++) {
            var h = this.hucreler[i], gor = h.ml.pay > 0
                && V.ufuktaGorunur(h.kapak, f.camera.position, this.opts.globeRadius, ol);
            if (gor && h.kapak) {      // kapağı saran küre görüş piramidinde mi
                this._ks.center.set(h.kapak.x, h.kapak.y, h.kapak.z).multiplyScalar(this.opts.globeRadius * ol);
                this._ks.radius = 2 * Math.sin(Math.min(h.kapak.alfa, Math.PI) / 2) * this.opts.globeRadius * ol;
                gor = this._pr.intersectsSphere(this._ks);
            }
            if (gor && !h.m && simdi() < bitis) this._hucreKur(h);
            for (var j = 0; h.m && j < h.m.length; j++) {
                var n = gor ? V.cizimSayisi(h.m[j].esik, h.m[j].kum, f.zWeb, zo) : 0;
                h.m[j].o.geometry.setDrawRange(0, n);
                h.m[j].o.visible = n > 0;
                if (n > 0) { hs++; ks += n; }
            }
        }
        this._ciz.hucre = hs; this._ciz.kose = ks;
    };

    LaunchSiteCityVectors.prototype.getInfo = function () {
        return { durum: this.durum, hata: this.hata, cizilenHucre: this._ciz.hucre, cizilenKose: this._ciz.kose,
                 kunye: this.kunye };
    };

    LaunchSiteCityVectors.prototype.dispose = function () {
        this._disposed = true;
        if (this.kok && this.kok.parent) this.kok.parent.remove(this.kok);
        for (var i = 0; i < this.hucreler.length; i++) {
            var h = this.hucreler[i];
            for (var j = 0; h.m && j < h.m.length; j++) h.m[j].o.geometry.dispose();
            if (h.cizgi) h.cizgi.dispose();
            if (h.alan) h.alan.dispose();
        }
        this.hucreler = []; this.buf = null;
    };

    LaunchSiteCities.SINIFLAR = SINIFLAR;
    LaunchSiteCities.sinif = sinif;
    LaunchSiteCities.sinifPayi = sinifPayi;
    LaunchSiteCities.enYakinBuyuk = enYakinBuyuk;
    LaunchSiteCities.KOMSU_TAVANI = KOMSU_TAVANI;
    LaunchSiteCityVectors.blokUcgenleri = blokUcgenleri;
    LaunchSiteCityVectors.halkaAlani = halkaAlani;
    LaunchSiteCityVectors.MANIFEST = SEHIR_MANIFEST;
    global.LaunchSiteCities = LaunchSiteCities;
    global.LaunchSiteCityVectors = LaunchSiteCityVectors;

})(typeof window !== 'undefined' ? window : this);

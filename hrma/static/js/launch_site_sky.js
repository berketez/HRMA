/* HRMA — Fırlatma sahası küresi: Güneş, gece/gündüz sınırı, atmosfer kenarı
 * =========================================================================
 * launch_site_sky.js — V3.1.0 / DÜNYA (22 Ara 2026)
 *
 * NE YAPAR
 * --------
 * 1. GÜNEŞ KONUMU: UTC'den ekvatoral konum ve Güneş'in tam tepede olduğu
 *    nokta (alt-Güneş noktası). Bağıntı ABD Deniz Gözlemevi'nin (USNO)
 *    "Computing Approximate Solar Coordinates" sayfasıdır
 *    (https://aa.usno.navy.mil/faq/sun_approx, okundu 22 Ara 2026):
 *      D = JD - 2451545,0
 *      g = 357,529 + 0,98560028 D ;  q = 280,459 + 0,98564736 D
 *      L = q + 1,915 sin g + 0,020 sin 2g
 *      e = 23,439 - 0,00000036 D
 *      tan RA = cos e sin L / cos L ;  sin dek = sin e sin L
 *    Beyan edilen doğruluk: 2000 yılının iki yüzyıl çevresinde ~1 yay
 *    dakikası (0,017°).
 * 2. GECE/GÜNDÜZ SINIRI: kürenin üstünde tek saydam örtü. Gölge, Güneş'in
 *    ufka göre yüksekliğine bağlıdır: 0°'de sıfır, astronomik alacakaranlığın
 *    bittiği -18°'de tam (alacakaranlık sınırları 6/12/18°, USNO tanımı,
 *    https://aa.usno.navy.mil/faq/RST_defs). Koyuluk derecesi görseldir.
 * 3. ATMOSFER KENARI: yalnız görsel. Bakış ışınının yüzeye en çok yaklaştığı
 *    yüksekliğe göre üstel sönen ince mavi kenar. Ölçek yüksekliği okunur
 *    olsun diye büyütülmüştür; fiziksel bir atmosfer hesabı DEĞİLDİR.
 *
 * DÜRÜSTLÜK
 * ---------
 *  - Hangi an: küre modülünün gökyüzü anıdır (sayfa açılışı, tarayıcı saati).
 *    Yıldızlar ile Güneş aynı ana aittir; canlı ilerlemez, ekranda yazar.
 *  - Greenwich yıldız zamanı burada YENİDEN hesaplanmaz; küreden gelir
 *    (tek tanım: launch_site_globe.js gmstDeg).
 *  - Gece yüzünde şehir ışığı ÇİZİLMEZ: üründe ölçülmüş gece ışığı verisi yok,
 *    nüfustan ışık türetmek uydurma olurdu.
 *  - Kamera alçalınca (saha ölçeği) gölge çekilir ki harita okunabilsin;
 *    sahadaki Güneş yüksekliği sayı olarak yazılmaya devam eder.
 *
 * Bağımlılık: THREE (three-0.128.0), kurucuya verilir. Yeni kütüphane yok.
 */
(function (global) {
    'use strict';

    // ---- USNO yaklaşık Güneş koordinatları (yukarıdaki künye) -------------
    var JD_UNIX = 2440587.5;        // 1970-01-01 00:00 UTC'nin Jülyen günü
    var JD_J2000 = 2451545.0;       // J2000.0
    var GUN_MS = 86400000.0;
    var USNO = { g0: 357.529, g1: 0.98560028, q0: 280.459, q1: 0.98564736,
                 l1: 1.915, l2: 0.020, e0: 23.439, e1: -0.00000036 };

    // Alacakaranlık sınırları [derece, Güneş merkezinin ufuk altı açısı] (USNO).
    var ALACA = { sivil: 6.0, denizci: 12.0, astronomik: 18.0 };

    // ---- Yalnız görsel sabitler (HRMA seçimi) -----------------------------
    var GECE_KOYULUK = 0.76;        // tam gecede örtünün saydamsızlığı
    var GOLGE_YOK_M = 800e3;        // bu irtifanın altında gölge çizilmez
    var GOLGE_TAM_M = 3000e3;       // bu irtifanın üstünde gölge tam
    var ORTU_ORANI = 1.0002;        // örtü küresi yarıçapı / R (1,27 km yukarıda)
    var ORTU_BOLME = [256, 128];    // kiriş sarkması 7,5e-5 R < ORTU_ORANI - 1
    var PUS_YOK_M = 150e3;          // iç pus bu irtifanın altında kapanır
    var PUS_TAM_M = 900e3;
    var KABUK_ORANI = 1.028;        // atmosfer kabuğu yarıçapı / R
    var KENAR_OLCEK = 0.0048;       // görsel ölçek yüksekliği / R (~30 km; gerçek ~8,5 km)

    function der(r) { return r * 180.0 / Math.PI; }
    function rad(d) { return d * Math.PI / 180.0; }
    function mod360(d) { return ((d % 360.0) + 360.0) % 360.0; }
    function boylamNorm(l) { return mod360(l + 180.0) - 180.0; }
    function kirp(v, a, b) { return Math.max(a, Math.min(b, v)); }
    function yumusak(a, b, x) { var t = kirp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); }

    //: UTC [ms] -> {raDeg, decDeg, boylamDeg (tutulum), egiklikDeg}. Geçersiz
    //: zaman için null (uydurma konum yok).
    function gunesKonumu(ms) {
        if (typeof ms !== 'number' || !isFinite(ms)) return null;
        var D = ms / GUN_MS + JD_UNIX - JD_J2000;
        var g = rad(mod360(USNO.g0 + USNO.g1 * D));
        var q = mod360(USNO.q0 + USNO.q1 * D);
        var L = mod360(q + USNO.l1 * Math.sin(g) + USNO.l2 * Math.sin(2 * g));
        var e = USNO.e0 + USNO.e1 * D;
        var l = rad(L), ee = rad(e);
        return { raDeg: mod360(der(Math.atan2(Math.cos(ee) * Math.sin(l), Math.cos(l)))),
                 decDeg: der(Math.asin(Math.sin(ee) * Math.sin(l))),
                 boylamDeg: L, egiklikDeg: e };
    }

    //: Güneş'in tam tepede olduğu nokta: enlem = dik açıklık, boylam = RA - GMST.
    function altGunesNoktasi(ms, gmstDerece) {
        var k = gunesKonumu(ms);
        if (!k || typeof gmstDerece !== 'number' || !isFinite(gmstDerece)) return null;
        return { lat: k.decDeg, lon: boylamNorm(k.raDeg - gmstDerece) };
    }

    //: Bir noktada Güneş merkezinin geometrik yüksekliği [derece] (kırılma yok).
    function gunesYuksekligi(lat, lon, alt) {
        if (!alt || !isFinite(lat) || !isFinite(lon)) return null;
        var a = rad(lat), b = rad(alt.lat), d = rad(lon - alt.lon);
        return der(Math.asin(kirp(Math.sin(a) * Math.sin(b) + Math.cos(a) * Math.cos(b) * Math.cos(d), -1, 1)));
    }

    //: 'gunduz' | 'sivil' | 'denizci' | 'astronomik' | 'gece' (geometrik 0°).
    function isikDurumu(yukseklik) {
        if (typeof yukseklik !== 'number' || !isFinite(yukseklik)) return null;
        if (yukseklik >= 0) return 'gunduz';
        if (yukseklik >= -ALACA.sivil) return 'sivil';
        if (yukseklik >= -ALACA.denizci) return 'denizci';
        if (yukseklik >= -ALACA.astronomik) return 'astronomik';
        return 'gece';
    }

    //: Gölge payı (0..1) — gölgelendiricideki formülün aynısı; test ve ölçüm.
    function golgePayi(yukseklikDeg) {
        return yumusak(0, Math.sin(rad(ALACA.astronomik)), -Math.sin(rad(yukseklikDeg)));
    }

    // ---- Gölgelendiriciler ------------------------------------------------
    // Renkler doğrudan sRGB (ekran) uzayında yazılır; karışım çerçeve
    // arabelleğinde olduğu için kodlama satırı bilerek yoktur.
    var ORTU_KOSE = [
        'varying vec3 vN; varying vec3 vP;',
        'void main(){ vN = normalize(position); vP = (modelMatrix * vec4(position,1.0)).xyz;',
        '  gl_Position = projectionMatrix * viewMatrix * vec4(vP,1.0); }'].join('\n');
    var ORTU_PARCA = [
        'uniform vec3 uGunes; uniform float uGece; uniform float uSinir; uniform float uPus; uniform float uTerm;',
        'varying vec3 vN; varying vec3 vP;',
        'void main(){',
        '  vec3 n = normalize(vN); float s = dot(n, uGunes);',
        '  float gece = smoothstep(0.0, uSinir, -s) * uGece;',
        // Kenara doğru artan ince pus (yalnız görsel); gece yüzünde söner.
        '  float kenar = 1.0 - max(dot(n, normalize(cameraPosition - vP)), 0.0);',
        '  float gun = mix(1.0, smoothstep(-0.22, 0.12, s), uTerm);',
        '  float pus = pow(kenar, 3.2) * 0.62 * uPus * gun;',
        '  vec3 renk = vec3(0.004, 0.012, 0.035) * gece * (1.0 - pus) + vec3(0.40, 0.66, 1.0) * pus;',
        '  gl_FragColor = vec4(renk, 1.0 - (1.0 - gece) * (1.0 - pus)); }'].join('\n');
    var KABUK_KOSE = [
        'varying vec3 vP;',
        'void main(){ vP = (modelMatrix * vec4(position,1.0)).xyz;',
        '  gl_Position = projectionMatrix * viewMatrix * vec4(vP,1.0); }'].join('\n');
    var KABUK_PARCA = [
        'uniform vec3 uGunes; uniform float uR; uniform float uOlcek; uniform float uUst; uniform float uTerm;',
        'varying vec3 vP;',
        'void main(){',
        '  vec3 d = normalize(vP - cameraPosition);',
        '  float t = max(-dot(cameraPosition, d), 0.0);',      // yüzeye en yakın nokta (önde ise)
        '  vec3 p = cameraPosition + d * t;',
        '  float h = max(length(p) / uR - 1.0, 0.0);',
        '  float ic = exp(-h / uOlcek) * (1.0 - smoothstep(0.55 * uUst, uUst, h));',
        '  float gun = mix(1.0, smoothstep(-0.30, 0.18, dot(normalize(p), uGunes)), uTerm);',
        '  float a = ic * mix(0.05, 0.95, gun);',
        '  vec3 renk = mix(vec3(0.16, 0.38, 0.95), vec3(0.62, 0.84, 1.0), ic * ic);',
        '  gl_FragColor = vec4(renk * a, 0.0); }'].join('\n');

    // V3.1.0/DÜNYA-AKIŞ — YILDIZLARIN GÖRÜNÜRLÜĞÜ [0..1]. Gündüz atmosferin
    // içinden bakınca yıldız görünmez; yandan uçuş görünümünde (kamera
    // ~15 km) gündüz sahada gökyüzü yıldızlıydı. Gündüzlük, ekrandaki
    // gece/gündüz sınırıyla AYNI alacakaranlık tanımından (Güneş -18°..0°);
    // yükseklik geçişi 20 km ile Kármán çizgisi (100 km) arasıdır (görüntü).
    var YILDIZ_YOK_M = 20e3, YILDIZ_TAM_M = 100e3;
    function yildizPayi(camAltM, gunesDeg) {
        if (typeof gunesDeg !== 'number' || !isFinite(gunesDeg)) return 1;   // Güneş bilinmiyor
        return 1 - yumusak(-ALACA.astronomik, 0, gunesDeg) * (1 - yumusak(YILDIZ_YOK_M, YILDIZ_TAM_M, camAltM));
    }

    // ===================================================================
    // LaunchSiteSky
    // ===================================================================
    // opts: THREE, scene, latLonToXYZ(lat, lon, r, out, i), globeRadius,
    //       epochMs, gmstDeg (ikisi de kürenin gökyüzü anı)
    function LaunchSiteSky(opts) {
        this.opts = opts;
        this.epochMs = opts.epochMs;
        this.altGunes = altGunesNoktasi(opts.epochMs, opts.gmstDeg);
        this.sinirAcik = !!this.altGunes;     // konum yoksa sınır çizilmez
        this._gece = 0; this._pus = 0;
        this._kur();
    }

    LaunchSiteSky.prototype._kur = function () {
        var T = this.opts.THREE, R = this.opts.globeRadius;
        var g = this.altGunes ? this.opts.latLonToXYZ(this.altGunes.lat, this.altGunes.lon, 1, [0, 0, 0], 0)
                              : [0, 0, 0];
        var gunes = new T.Vector3(g[0], g[1], g[2]);
        this.ortu = new T.Mesh(
            new T.SphereGeometry(R * ORTU_ORANI, ORTU_BOLME[0], ORTU_BOLME[1]),
            new T.ShaderMaterial({
                uniforms: { uGunes: { value: gunes }, uGece: { value: 0 },
                            uSinir: { value: Math.sin(rad(ALACA.astronomik)) },
                            uPus: { value: 0 }, uTerm: { value: 0 } },
                vertexShader: ORTU_KOSE, fragmentShader: ORTU_PARCA,
                transparent: true, depthWrite: false,
                // Uzak bakışta derinlik adımı ~0,3 km'dir; zemin karosunun kendi
                // yanlılığı (-1 birim) örtüyü tek tük pikselde geçebiliyordu.
                polygonOffset: true, polygonOffsetFactor: 0, polygonOffsetUnits: -6,
                blending: T.CustomBlending, blendEquation: T.AddEquation,
                blendSrc: T.OneFactor, blendDst: T.OneMinusSrcAlphaFactor }));
        // Zemin ve paket bindirmesinden (-0,5) sonra, bütün çizgi, halka ve
        // şehir işaretlerinden (>= 0) önce: harita bilgisi gece de okunur.
        this.ortu.renderOrder = -0.4;
        this.kabuk = new T.Mesh(
            new T.SphereGeometry(R * KABUK_ORANI, 128, 64),
            new T.ShaderMaterial({
                uniforms: { uGunes: { value: gunes }, uR: { value: R },
                            uOlcek: { value: KENAR_OLCEK }, uUst: { value: KABUK_ORANI - 1 },
                            uTerm: { value: 0 } },
                vertexShader: KABUK_KOSE, fragmentShader: KABUK_PARCA,
                transparent: true, depthWrite: false, side: T.BackSide,
                blending: T.CustomBlending, blendEquation: T.AddEquation,
                blendSrc: T.OneFactor, blendDst: T.OneFactor }));
        this.kabuk.renderOrder = -0.45;
        this.opts.scene.add(this.ortu);
        this.opts.scene.add(this.kabuk);
    };

    // Kare kancası (LaunchSiteGlobe.addFrameListener yükü).
    LaunchSiteSky.prototype.update = function (f) {
        var h = f.camAltitudeM, sinir = this.sinirAcik ? 1 : 0;
        this._gece = sinir * GECE_KOYULUK * yumusak(GOLGE_YOK_M, GOLGE_TAM_M, h);
        this._pus = yumusak(PUS_YOK_M, PUS_TAM_M, h);
        var u = this.ortu.material.uniforms;
        u.uGece.value = this._gece; u.uPus.value = this._pus; u.uTerm.value = sinir;
        this.kabuk.material.uniforms.uTerm.value = sinir;
        this.ortu.visible = this._gece > 0 || this._pus > 0;
    };

    //: Gece/gündüz sınırını aç/kapa; gerçekte kalan durumu döndürür.
    LaunchSiteSky.prototype.setTerminator = function (acik) {
        this.sinirAcik = acik === true && !!this.altGunes;
        return this.sinirAcik;
    };

    //: Sahadaki Güneş: {yukseklikDeg, durum} ya da null.
    LaunchSiteSky.prototype.sahadaGunes = function (lat, lon) {
        var y = gunesYuksekligi(lat, lon, this.altGunes);
        return y === null ? null : { yukseklikDeg: y, durum: isikDurumu(y) };
    };

    //: (lat, lon) üstündeki kamera için yıldız payı; sınır kapalıysa 1.
    LaunchSiteSky.prototype.yildizPayi = function (camAltM, lat, lon) {
        return this.sinirAcik ? yildizPayi(camAltM, gunesYuksekligi(lat, lon, this.altGunes)) : 1;
    };

    LaunchSiteSky.prototype.getInfo = function () {
        return { epochMs: this.epochMs, altGunes: this.altGunes, sinirAcik: this.sinirAcik,
                 geceKoyuluk: this._gece, pus: this._pus };
    };

    LaunchSiteSky.prototype.dispose = function () {
        var m = [this.ortu, this.kabuk];
        for (var i = 0; i < m.length; i++) {
            if (!m[i]) continue;
            if (m[i].parent) m[i].parent.remove(m[i]);
            m[i].geometry.dispose(); m[i].material.dispose();
        }
        this.ortu = this.kabuk = null;
    };

    LaunchSiteSky.gunesKonumu = gunesKonumu;
    LaunchSiteSky.altGunesNoktasi = altGunesNoktasi;
    LaunchSiteSky.gunesYuksekligi = gunesYuksekligi;
    LaunchSiteSky.isikDurumu = isikDurumu;
    LaunchSiteSky.golgePayi = golgePayi;
    LaunchSiteSky.yildizPayi = yildizPayi;
    LaunchSiteSky.ALACA = ALACA;
    global.LaunchSiteSky = LaunchSiteSky;

})(typeof window !== 'undefined' ? window : this);

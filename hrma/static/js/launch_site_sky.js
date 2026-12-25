/* HRMA — Fırlatma sahası küresi: Güneş, gece/gündüz sınırı, şehir ışıkları, atmosfer kenarı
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
 * 3. ŞEHİR IŞIKLARI (A34, 23 Ara 2026): NASA Black Marble 2016 gri haritası
 *    (hrma/static/map/gece/, tools/harita_gece_uret.py) gece yüzüne toplamalı
 *    karışımla çizilir. Uzakta tek genel doku, yaklaşınca 30°'lik karolar.
 *    Ayrıntı aşağıda, GeceIsiklari sınıfının başında.
 * 4. ATMOSFER KENARI: yalnız görsel. Bakış ışınının yüzeye en çok yaklaştığı
 *    yüksekliğe göre üstel sönen ince mavi kenar. Ölçek yüksekliği okunur
 *    olsun diye büyütülmüştür; fiziksel bir atmosfer hesabı DEĞİLDİR.
 *
 * DÜRÜSTLÜK
 * ---------
 *  - Hangi an: küre modülünün gökyüzü anıdır (açılışta tarayıcı saati, sonra
 *    kullanıcının seçtiği fırlatma saati). Yıldızlar ile Güneş aynı ana
 *    aittir; canlı ilerlemez, ekranda yazar.
 *  - Greenwich yıldız zamanı burada YENİDEN hesaplanmaz; küreden gelir
 *    (tek tanım: launch_site_globe.js gmstDeg).
 *  - Şehir ışığı yalnız ölçülmüş veriden çizilir (uydu, 2016 bileşimi). Dosya
 *    yoksa ya da özeti tutmazsa ışık YOKTUR; nüfustan ışık türetilmez. Işığın
 *    yeri ve göreli parlaklığı veridir; rengi (sıcak ton) görseldir, kaynak
 *    gridir. Seçilen tarihin değil 2016'nın ışığıdır.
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
    // Şehir ışıkları çizilirken gece daha koyu ve daha alçağa kadar tamdır:
    // ışık ancak karanlık zeminde okunur, yön bulmayı da ışığın kendisi sağlar.
    var GECE_KOYULUK_ISIK = 0.88;
    var GOLGE_TAM_ISIK_M = 1300e3;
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

    //: Boylamda, verilen ana en yakın güneş gece yarısı [ms], tam dakikaya
    //: yuvarlanmış; Güneş'in o an karşı boylamda olduğu an. gmst: ms -> derece.
    function geceYarisi(ms, lonDeg, gmst) {
        if (typeof lonDeg !== 'number' || !isFinite(lonDeg)) return null;
        var an = ms;
        for (var i = 0; i < 3; i++) {
            var a = altGunesNoktasi(an, gmst(an));
            if (!a) return null;
            an += boylamNorm(a.lon - lonDeg - 180.0) / 15.0 * 3600000.0;   // alt nokta saatte 15° batıya gider
        }
        return Math.round(an / 60000.0) * 60000.0;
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
    // GeceIsiklari — NASA Black Marble 2016 şehir ışıkları
    // ===================================================================
    /* GÖRÜNÜM DÜZENİ. İki basamak vardır: genel doku (4500 x 2250, ~8,9 km)
       bütün küreyi kaplar; ekran ondan ince olunca görünen gece karoları
       (30°, 1125 piksel, ~3 km = kaynağın kendisi) istenir. Karo açılırken
       genel dokunun o karodaki payı aynı oranda düşer (uAg), toplam ışık
       sabit kalır. İki ağ aynı köşeleri paylaşır (1,5° bölme; 30° kenarları
       köşe hattında), arada dikiş kalmaz; karo dosyasındaki 8 piksellik komşu
       payı yumuşatmanın kenarda komşuya bakmasını sağlar.
       YUMUŞATMA. Kaynak pikseli ekranda büyüyünce kübik B-eğrisi (4 çift
       doğrusal örnek; kare ve köşe izi bırakmaz), küçülünce GPU mip zinciri.
       SINIR. Işık, gece gölgesiyle birlikte 1300 km'den 800 km'ye sönerek
       kapanır (GOLGE_*): altında harita okunur kalır ve 3 km'lik veri
       olmadığı bir ayrıntıyı taklit edecek kadar büyütülmez.
       TON. Parlak çekirdek beyaza döner, sönük ışık kehribar kalır; çevresine
       aynı verinin mip düzeyinden ~12-18 km'lik yumuşak bir ışıma eklenir
       (uzay fotoğraflarındaki hava saçılmasının görsel karşılığı). Uzaklaşıp
       bir ekran pikseli birkaç şehir pikselini ortalayınca kazanç artar ki
       doku okunur kalsın. Hepsi görseldir, ışıma ölçüsü değildir.
       KANIT. Her dosya künyedeki bayt sayısı ve sha256 ile sınanır; tutmazsa
       o parça çizilmez. WebGL2 yoksa ya da doku sınırı yetmezse katman hiç
       kurulmaz (neden getInfo()'da). */
    var ISIK_BAS_DER = 0.0;         // Güneş bu kadar ufuk altındayken ışık başlar
    var ISIK_TAM_DER = 12.0;        // denizci alacakaranlığın sonunda tam (ALACA.denizci)
    var ISIK_SICAK = [1.00, 0.71, 0.35];   // sönük ışığın tonu (görsel; kaynak gri)
    var ISIK_BEYAZ = [1.00, 0.94, 0.80];   // parlak çekirdeğin tonu (görsel)
    var ISIK_KAZANC = 2.3;          // görsel parlaklık çarpanı (omuz eğrisinden önce)
    var ISIK_US = 1.1;              // görsel ton eğrisi üssü
    var ISIK_HALE = 0.26;           // yumuşak ışımanın payı
    var ISIK_UZAK = [5.0, 16.0, 1.1];   // [km/piksel başlangıç, bitiş, ek kazanç]
    var ISIK_ACILIS_MS = 600;       // katmanın açılma/kapanma süresi
    var GENEL_BOLME = [240, 120];   // 1,5°: kiriş sarkması 1,7e-4 R < ORTU_ORANI - 1
    var KARO_BUYUTME = 1.4;         // genel doku pikseli bu kadar ekran pikselini geçince karo istenir
    var KARO_TAVAN = 24;            // aynı anda istenen/çizilen en çok karo
    var KARO_BELLEK = 32;           // bellekte tutulan en çok karo (tek kanal + mip ~1,7 MB)
    var KARO_GECIS_MS = 320;        // kademeli açılma (uydu karolarıyla aynı süre)
    var KARO_TUR_MS = 200;          // görünen karo listesi bu aralıkla yenilenir
    var KARO_PARALEL = 2;
    var GECE_KOK = '/static/map/gece/';

    var ISIK_KOSE = [
        'varying vec2 vUv; varying vec3 vN; varying vec3 vP;',
        'void main(){ vUv = uv; vN = normalize(position); vP = (modelMatrix * vec4(position,1.0)).xyz;',
        '  gl_Position = projectionMatrix * viewMatrix * vec4(vP,1.0); }'].join('\n');
    var ISIK_PARCA = [
        'uniform sampler2D uDoku; uniform vec2 uBoyut; uniform vec4 uKutu; uniform float uPayi;',
        'uniform vec3 uGunes; uniform vec2 uAlaca; uniform float uPay;',
        'uniform vec3 uSicak; uniform vec3 uBeyaz; uniform vec3 uTon; uniform vec3 uUzak; uniform float uPikselKm;',
        '#ifdef GENEL',
        'uniform float uAg[KARO_SAYISI];',
        '#endif',
        'varying vec2 vUv; varying vec3 vN; varying vec3 vP;',
        // Kübik B-eğrisi, 16 komşunun 4 çift doğrusal örnekle toplanmış hâli.
        'float kubik(vec2 t, int lod){',
        '  vec2 boy = vec2(textureSize(uDoku, lod)); float l = float(lod);',
        '  vec2 q = t * boy - 0.5, i = floor(q), f = q - i, g = 1.0 - f;',
        '  vec2 a = g*g*g/6.0, b = (4.0 - 6.0*f*f + 3.0*f*f*f)/6.0, d = f*f*f/6.0, c = 1.0 - a - b - d;',
        '  vec2 s0 = a + b, s1 = c + d;',
        '  vec2 h0 = (i - 0.5 + b/s0) / boy, h1 = (i + 1.5 + d/s1) / boy;',
        '  return s0.y*(s0.x*textureLod(uDoku, h0, l).r + s1.x*textureLod(uDoku, vec2(h1.x, h0.y), l).r)',
        '       + s1.y*(s0.x*textureLod(uDoku, vec2(h0.x, h1.y), l).r + s1.x*textureLod(uDoku, h1, l).r); }',
        'void main(){',
        '  vec2 t = uKutu.xy + vec2(vUv.x, 1.0 - vUv.y) * uKutu.zw;',
        '  vec2 tx = dFdx(t), ty = dFdy(t), dx = tx * uBoyut, dy = ty * uBoyut;',
        '  float ld = 0.5 * log2(max(max(dot(dx,dx), dot(dy,dy)), 1e-12));',
        '  vec3 n = normalize(vN); float s = dot(n, uGunes);',
        '  float pay = uPay * uPayi * smoothstep(uAlaca.x, uAlaca.y, -s);',
        '#ifdef GENEL',
        '  int k = int(clamp(floor(vUv.x * KARO_X), 0.0, KARO_X - 1.0))',
        '        + int(KARO_X) * int(clamp(floor((1.0 - vUv.y) * KARO_Y), 0.0, KARO_Y - 1.0));',
        '  pay *= 1.0 - uAg[k];',
        '#endif',
        // Gündüz ve payı karoya geçmiş piksel dokuya hiç bakmaz (türev açık verilir).
        '  if (pay <= 0.0) discard;',
        '  float kucuk = smoothstep(-1.0, 0.0, ld), L = 0.0, hale = kubik(t, HALE_LOD);',
        '  if (kucuk > 0.0) L += kucuk * textureGrad(uDoku, t, tx, ty).r;',
        '  if (kucuk < 1.0) L += (1.0 - kucuk) * kubik(t, 0);',
        '  float kazanc = uTon.x * (1.0 + uUzak.z * smoothstep(uUzak.x, uUzak.y, uPikselKm * exp2(ld)));',
        // Kenara doğru uzayan hava yolu ışığı soldurur (yalnız görsel).
        '  float kenar = 1.0 - max(dot(n, normalize(cameraPosition - vP)), 0.0);',
        '  pay *= 1.0 - 0.8 * pow(kenar, 4.0);',
        // Omuz 1 - e^-x parlaklığa uygulanır, tona değil: yoğun bölgede (Nil
        // Deltası) iç doku tek renge doymaz, renk de solmaz.
        '  float v = 1.0 - exp(-kazanc * (pow(L, uTon.y) + hale * uTon.z * (1.0 - L)));',
        '  vec3 renk = mix(uSicak, uBeyaz, smoothstep(0.35, 0.98, L)) * v;',
        '  gl_FragColor = vec4(renk * pay, 0.0); }'].join('\n');

    //: Işık payı (0..1), gölgelendiricideki formülün aynısı; test ve ölçüm.
    function isikPayi(yukseklikDeg) {
        return yumusak(Math.sin(rad(ISIK_BAS_DER)), Math.sin(rad(ISIK_TAM_DER)), -Math.sin(rad(yukseklikDeg)));
    }

    /* BAŞARIM BEKÇİSİ — zayıf ekran kartında katman kendini kapatır. Kare
       aralığının ortancası SINIR_MS'i aşarsa katman kapatılıp aynı uzunlukta
       bir pencere daha ölçülür: kareler gerçekten hızlandıysa kapalı kalır,
       hızlanmadıysa yavaşlığın nedeni bu katman değildir ve geri açılır.
       Pencere 90 karedir; çok yavaş kartta 4 saniye ve en az 8 kare yeter
       (saniyede 2 kare çizen kart da kapanabilsin). 2 saniyeyi aşan aralık
       (arka plan sekmesi, donmuş süreç) ölçüm sayılmaz, pencereyi sıfırlar. */
    var BEKCI = { PENCERE: 90, SURE_MS: 4000, EN_AZ: 8, SINIR_MS: 1000 / 30, KAZANC: 0.85, KOPUK_MS: 2000 };
    function BasarimBekcisi() { this.evre = 'izle'; this._sifirla(); this.once = null; this.sonra = null; }
    BasarimBekcisi.prototype._sifirla = function () { this._d = []; this._top = 0; };
    function ortanca(d) { var a = d.slice().sort(function (x, y) { return x - y; }); return a[a.length >> 1]; }
    //: Bir kare aralığı [ms] -> katman çizilsin mi.
    BasarimBekcisi.prototype.kare = function (ms) {
        if (this.evre === 'kapali') return false;
        if (this.evre === 'serbest') return true;
        if (!(ms > 0) || ms > BEKCI.KOPUK_MS) { this._sifirla(); return this.evre === 'izle'; }
        this._d.push(ms); this._top += ms;
        var n = this._d.length;
        if (n < BEKCI.PENCERE && !(n >= BEKCI.EN_AZ && this._top >= BEKCI.SURE_MS)) return this.evre === 'izle';
        var m = ortanca(this._d); this._sifirla();
        if (this.evre === 'izle') {
            if (m > BEKCI.SINIR_MS) { this.once = m; this.evre = 'dene'; return false; }
            return true;
        }
        this.sonra = m;
        this.evre = (m < BEKCI.KAZANC * this.once) ? 'kapali' : 'serbest';
        return this.evre === 'serbest';
    };
    //: Kullanıcı kutuyu elle açtı: karar onundur, bekçi bir daha kapatmaz.
    BasarimBekcisi.prototype.serbestBirak = function () { this.evre = 'serbest'; this._sifirla(); };

    function sha256Hex(buf) {
        var c = global.crypto;
        if (!c || !c.subtle) return Promise.reject(new Error('no-digest'));
        return c.subtle.digest('SHA-256', buf).then(function (d) {
            return Array.prototype.map.call(new Uint8Array(d), function (b) {
                return ('0' + b.toString(16)).slice(-2);
            }).join('');
        });
    }

    //: Künye biçimi ve ızgarası beklenen gibi mi (değilse hiç çizilmez).
    function kunyeGecerli(m) {
        var g = m && m.grid, o = m && m.overview;
        if (!m || m.format !== 'HGECE1' || !g || !o || !m.files || !Array.isArray(m.tiles)) return false;
        if (!(g.tile_deg > 0) || g.columns * g.tile_deg !== 360 || g.rows * g.tile_deg !== 180) return false;
        if (!(g.tile_px > 0) || !(g.pad_px >= 2) || GENEL_BOLME[0] % g.columns || GENEL_BOLME[1] % g.rows) return false;
        if (!(o.width > 0) || o.height * 2 !== o.width || !m.files[o.file]) return false;
        return m.tiles.every(function (t) {
            return t[0] >= 0 && t[0] < g.columns && t[1] >= 0 && t[1] < g.rows && !!m.files[karoAdi(t[0], t[1])];
        });
    }
    function karoAdi(c, r) { return 'k/' + (c | 0) + '_' + (r | 0) + '.webp'; }

    // opts: THREE, scene, latLonToXYZ, globeRadius, rEarthM, gunes (Vector3,
    //       paylaşılır), renderer; test için baseUrl, fetchImpl, digestImpl, decodeImpl
    function GeceIsiklari(opts) {
        this.opts = opts;
        this.acik = true; this.durum = 'bekliyor'; this.neden = null;
        this.kunye = null; this.bekci = new BasarimBekcisi();
        this._karo = {}; this._kuyruk = []; this._ucan = 0; this._istek = 0;
        this._pay = 0; this.acilis = 0; this._sonTur = -Infinity; this._sonKare = null; this._izin = true;
        this._ortak = {
            uGunes: { value: opts.gunes }, uPay: { value: 0 },
            uAlaca: { value: new opts.THREE.Vector2(Math.sin(rad(ISIK_BAS_DER)), Math.sin(rad(ISIK_TAM_DER))) },
            uSicak: { value: new opts.THREE.Vector3().fromArray(ISIK_SICAK) },
            uBeyaz: { value: new opts.THREE.Vector3().fromArray(ISIK_BEYAZ) },
            uTon: { value: new opts.THREE.Vector3(ISIK_KAZANC, ISIK_US, ISIK_HALE) },
            uUzak: { value: new opts.THREE.Vector3().fromArray(ISIK_UZAK) } };
        this.grup = new opts.THREE.Group(); this.grup.visible = false;
        opts.scene.add(this.grup);
        var y = opts.renderer && opts.renderer.capabilities;
        if (!y || !y.isWebGL2) this._kapat('desteklenmiyor', 'webgl2');
    }

    GeceIsiklari.prototype._kapat = function (durum, neden) {
        this.durum = durum; this.neden = neden; this.grup.visible = false;
    };
    GeceIsiklari.prototype._kok = function () { return this.opts.baseUrl || GECE_KOK; };
    GeceIsiklari.prototype._getir = function (ad) {
        this._istek++;
        var f = this.opts.fetchImpl || function (u) { return global.fetch(u); };
        return f(this._kok() + ad).then(function (r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r;
        });
    };
    // Dosya -> kanıt -> çözülmüş görüntü. Renk dönüşümü ve ön çarpım kapalı:
    // dokuya kaynağın gri değeri olduğu gibi gider.
    GeceIsiklari.prototype._goruntu = function (ad) {
        var self = this, k = this.kunye.files[ad];
        return this._getir(ad).then(function (r) { return r.arrayBuffer(); }).then(function (buf) {
            if (buf.byteLength !== k.bytes) throw new Error('size mismatch: ' + ad);
            return (self.opts.digestImpl || sha256Hex)(buf).then(function (h) {
                if (h !== k.sha256) throw new Error('sha256 mismatch: ' + ad);
                if (self.opts.decodeImpl) return self.opts.decodeImpl(buf);
                return global.createImageBitmap(new global.Blob([buf], { type: 'image/webp' }),
                    { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
            });
        });
    };
    GeceIsiklari.prototype._doku = function (img, sar) {
        var T = this.opts.THREE, t = new T.Texture(img);
        t.format = T.RedFormat; t.type = T.UnsignedByteType;    // R8: piksel başına 1 bayt
        t.flipY = false;                                        // satır 0 = kuzey (uv gölgelendiricide)
        t.wrapS = sar ? T.RepeatWrapping : T.ClampToEdgeWrapping; t.wrapT = T.ClampToEdgeWrapping;
        t.minFilter = T.LinearMipmapLinearFilter; t.magFilter = T.LinearFilter;
        t.generateMipmaps = true;
        t.anisotropy = Math.min(4, this.opts.renderer.capabilities.getMaxAnisotropy());
        t.onUpdate = function () { if (img.close) img.close(); t.onUpdate = null; };
        t.needsUpdate = true;
        return t;
    };
    GeceIsiklari.prototype._malzeme = function (doku, boyut, kutu, tanim, ek) {
        var T = this.opts.THREE, o = this._ortak;
        // Doku pikselinin ekvatordaki boyu [km]: uzaklık kazancı iki basamakta
        // aynı yer ölçeğinden hesaplansın (basamak değişince parlaklık atlamaz).
        var km = 2 * Math.PI * this.opts.rEarthM / 1000 * (tanim.GENEL ? 1 : this.kunye.grid.tile_deg / 360) / (boyut[0] * kutu[2]);
        var u = { uDoku: { value: doku }, uPikselKm: { value: km }, uBoyut: { value: new T.Vector2(boyut[0], boyut[1]) },
                  uKutu: { value: new T.Vector4(kutu[0], kutu[1], kutu[2], kutu[3]) }, uPayi: { value: 1 } };
        Object.keys(o).forEach(function (a) { u[a] = o[a]; });
        Object.keys(ek || {}).forEach(function (a) { u[a] = ek[a]; });
        return new T.ShaderMaterial({ uniforms: u, defines: tanim, vertexShader: ISIK_KOSE, fragmentShader: ISIK_PARCA,
            transparent: true, depthWrite: false,
            polygonOffset: true, polygonOffsetFactor: 0, polygonOffsetUnits: -6,   // örtüyle aynı gerekçe
            blending: T.CustomBlending, blendEquation: T.AddEquation, blendSrc: T.OneFactor, blendDst: T.OneFactor });
    };

    // İlk gereksinimde: künye -> genel doku. Hata katmanı kapatır (sahte ışık yok).
    GeceIsiklari.prototype._basla = function () {
        var self = this;
        this.durum = 'yukleniyor';
        return this._getir('manifest.json').then(function (r) { return r.json(); }).then(function (m) {
            if (!kunyeGecerli(m)) throw new Error('bad manifest');
            if (self.opts.renderer.capabilities.maxTextureSize < Math.max(m.overview.width, m.grid.tile_px + 2 * m.grid.pad_px)) {
                self._kapat('desteklenmiyor', 'doku-siniri');
                return null;
            }
            self.kunye = m;
            return self._goruntu(m.overview.file);
        }).then(function (img) {
            if (!img || self._bitti) return;
            self._genelKur(img);
            self.durum = 'hazir';
        }).catch(function (e) {
            self._kapat('hata', String(e && e.message || e));
            if (global.console) global.console.warn('LaunchSiteSky: night lights unavailable: ' + self.neden);
        });
    };
    GeceIsiklari.prototype._genelKur = function (img) {
        var T = this.opts.THREE, m = this.kunye, g = m.grid, n = g.columns * g.rows;
        this._ag = { value: [] };
        for (var i = 0; i < n; i++) this._ag.value.push(0);
        this.genel = new T.Mesh(
            new T.SphereGeometry(this.opts.globeRadius * ORTU_ORANI, GENEL_BOLME[0], GENEL_BOLME[1]),
            this._malzeme(this._doku(img, true), [m.overview.width, m.overview.height], [0, 0, 1, 1],
                { GENEL: 1, HALE_LOD: 1, KARO_SAYISI: n, KARO_X: g.columns.toFixed(1), KARO_Y: g.rows.toFixed(1) }, { uAg: this._ag }));
        this.genel.renderOrder = -0.39;                        // gölge örtüsünden (-0,4) hemen sonra
        this.grup.add(this.genel);
        // Karo tablosu: merkez yönü, açısal yarıçap (merkez-köşe), sınırlayan küre.
        var self = this;
        this._tablo = m.tiles.map(function (t) {
            var la = 90 - (t[1] + 0.5) * g.tile_deg, lo = -180 + (t[0] + 0.5) * g.tile_deg, h = g.tile_deg / 2;
            var mrk = new T.Vector3().fromArray(self.opts.latLonToXYZ(la, lo, 1, [0, 0, 0], 0));
            var a = 0;
            [la - h, la + h].forEach(function (kl) {
                a = Math.max(a, mrk.angleTo(new T.Vector3().fromArray(self.opts.latLonToXYZ(kl, lo + h, 1, [0, 0, 0], 0))));
            });
            return { c: t[0], r: t[1], k: t[0] + g.columns * t[1], merkez: mrk, aci: a };
        });
    };

    //: Görünen, gecede kalan karolar; ekran merkezine yakından uzağa, en çok KARO_TAVAN.
    GeceIsiklari.prototype.gorunenKarolar = function (f) {
        var T = this.opts.THREE, R = this.opts.globeRadius, kam = f.camera.position, d = kam.length() / R;
        if (!this._tablo || !(d > 1)) return [];
        var ufuk = Math.acos(1 / d), yon = kam.clone().normalize(), gunes = this._ortak.uGunes.value;
        var odak = (f.target && f.target.length() > 0.5 * R) ? f.target.clone().normalize() : yon;
        var kesik = new T.Frustum().setFromProjectionMatrix(
            new T.Matrix4().multiplyMatrices(f.camera.projectionMatrix, f.camera.matrixWorldInverse));
        var kure = new T.Sphere();
        return this._tablo.filter(function (k) {
            if (yon.angleTo(k.merkez) > ufuk + k.aci) return false;                  // ufkun ardında
            if (gunes.angleTo(k.merkez) + k.aci < Math.PI / 2) return false;         // bütünüyle gündüz
            kure.center.copy(k.merkez).multiplyScalar(R); kure.radius = 2 * R * Math.sin(k.aci / 2);
            return kesik.intersectsSphere(kure);
        }).sort(function (a, b) { return odak.angleTo(a.merkez) - odak.angleTo(b.merkez) || a.k - b.k; })
          .slice(0, KARO_TAVAN);
    };

    GeceIsiklari.prototype._karoTuru = function (f, simdi) {
        var self = this, dpr = this.opts.renderer.getPixelRatio();
        var pikselM = 2 * Math.PI * this.opts.rEarthM / this.kunye.overview.width;   // genel doku pikseli, ekvator [m]
        var liste = (pikselM > KARO_BUYUTME * f.metersPerPixel / dpr) ? this.gorunenKarolar(f) : [];
        var istenen = {};
        liste.forEach(function (k) { istenen[k.k] = true; });
        this._kuyruk = liste.filter(function (k) { return !self._karo[k.k]; });   // merkeze yakın önce
        Object.keys(this._karo).forEach(function (k) {
            var e = self._karo[k], v = !!istenen[k];
            if (v) e.son = simdi;
            if (e.istenen !== v) { e.istenen = v; if (e.mesh) e.t0 = simdi - KARO_GECIS_MS * (v ? e.w : 1 - e.w); }
        });
        // Bellek sınırı: görünmeyen en eski karo bırakılır.
        var hazir = Object.keys(this._karo).filter(function (k) { return self._karo[k].mesh && !self._karo[k].istenen && self._karo[k].w === 0; });
        hazir.sort(function (a, b) { return self._karo[a].son - self._karo[b].son; });
        for (var i = 0; Object.keys(this._karo).length > KARO_BELLEK && i < hazir.length; i++) this._karoBirak(hazir[i]);
        this._yukle(simdi);
    };
    GeceIsiklari.prototype._yukle = function (simdi) {
        var self = this;
        while (this._ucan < KARO_PARALEL && this._kuyruk.length) {
            (function (k) {
                var e = self._karo[k.k] = { mesh: null, w: 0, istenen: true, t0: simdi, son: simdi, hata: null };
                self._ucan++;
                self._goruntu(karoAdi(k.c, k.r)).then(function (img) {
                    self._ucan--;
                    if (self._bitti) return;
                    self._karoKur(e, k, img);
                    e.t0 = e.istenen ? null : -Infinity;            // null: geçiş ilk çizildiği karede başlar
                }).catch(function (h) {
                    // Karo gelmedi: genel doku orada kalır, yeniden istenmez.
                    self._ucan--; e.hata = String(h && h.message || h);
                    if (global.console) global.console.warn('LaunchSiteSky: night light tile unavailable: ' + e.hata);
                });
            })(this._kuyruk.shift());
        }
    };
    GeceIsiklari.prototype._karoKur = function (e, k, img) {
        var T = this.opts.THREE, g = this.kunye.grid, a = rad(g.tile_deg), b = g.tile_px + 2 * g.pad_px;
        e.mesh = new T.Mesh(
            new T.SphereGeometry(this.opts.globeRadius * ORTU_ORANI, GENEL_BOLME[0] / g.columns, GENEL_BOLME[1] / g.rows,
                                 k.c * a, a, k.r * a, a),
            this._malzeme(this._doku(img, false), [b, b], [g.pad_px / b, g.pad_px / b, g.tile_px / b, g.tile_px / b], { HALE_LOD: 2 }));
        e.mesh.renderOrder = -0.39; e.mesh.visible = false;
        this.grup.add(e.mesh);
    };
    GeceIsiklari.prototype._karoBirak = function (k) {
        var e = this._karo[k]; delete this._karo[k];
        if (!e || !e.mesh) return;
        this.grup.remove(e.mesh); e.mesh.geometry.dispose();
        e.mesh.material.uniforms.uDoku.value.dispose(); e.mesh.material.dispose();
    };
    GeceIsiklari.prototype._gecis = function (simdi) {
        var self = this;
        Object.keys(this._karo).forEach(function (k) {
            var e = self._karo[k];
            if (!e.mesh) return;
            if (e.t0 === null) e.t0 = simdi;
            var t = kirp((simdi - e.t0) / KARO_GECIS_MS, 0, 1);
            e.w = e.istenen ? t : 1 - t;
            self._ag.value[k] = e.w; e.mesh.material.uniforms.uPayi.value = e.w; e.mesh.visible = e.w > 0;
        });
    };

    //: Kare kancası. pay: gece gölgesinin irtifa payı (0..1); 0 ise iş yapılmaz.
    GeceIsiklari.prototype.update = function (f, pay, simdi) {
        var ara = this._sonKare === null ? 0 : simdi - this._sonKare;
        this._sonKare = simdi;
        if (this.durum === 'bekliyor' && this.acik && pay > 0) this._basla();
        if (this.durum !== 'hazir') { this._pay = this.acilis = 0; this.grup.visible = false; return; }
        if (this.acik && pay > 0) this._izin = this.bekci.kare(ara);
        var ac = this.acik && this._izin;
        this.acilis = kirp(this.acilis + (ac ? 1 : -1) * ara / ISIK_ACILIS_MS, 0, 1);
        this._pay = pay * this.acilis;
        this._ortak.uPay.value = this._pay;
        this.grup.visible = this._pay > 0;
        if (!this.grup.visible) return;
        if (ac && simdi - this._sonTur >= KARO_TUR_MS) { this._sonTur = simdi; this._karoTuru(f, simdi); }
        this._gecis(simdi);
    };

    //: Kullanıcı kutusu. Kendini kapatmış katman elle açılırsa bekçi susar.
    GeceIsiklari.prototype.setAcik = function (acik) {
        this.acik = acik === true && this.durum !== 'desteklenmiyor' && this.durum !== 'hata';
        if (this.acik && this.bekci.evre === 'kapali') { this.bekci.serbestBirak(); this._izin = true; }
        return this.acik;
    };
    GeceIsiklari.prototype.getInfo = function () {
        var self = this, k = Object.keys(this._karo);
        return { durum: this.durum, neden: this.neden, acik: this.acik, pay: this._pay,
                 yavasKapandi: this.bekci.evre === 'kapali', bekci: { evre: this.bekci.evre, once: this.bekci.once, sonra: this.bekci.sonra },
                 cizilen: this.grup.visible, istek: this._istek,
                 karo: { bellekte: k.filter(function (i) { return self._karo[i].mesh; }).length,
                         cizilen: k.filter(function (i) { return self._karo[i].mesh && self._karo[i].w > 0; }).length,
                         bekleyen: this._kuyruk.length + this._ucan,
                         hatali: k.filter(function (i) { return self._karo[i].hata; }).length },
                 kunye: this.kunye ? this.kunye.provenance : null };
    };
    GeceIsiklari.prototype.dispose = function () {
        var self = this;
        this._bitti = true; this._kuyruk = [];
        Object.keys(this._karo).forEach(function (k) { self._karoBirak(k); });
        if (this.genel) {
            this.genel.geometry.dispose(); this.genel.material.uniforms.uDoku.value.dispose(); this.genel.material.dispose();
        }
        if (this.grup.parent) this.grup.parent.remove(this.grup);
    };

    // ===================================================================
    // LaunchSiteSky
    // ===================================================================
    // opts: THREE, scene, latLonToXYZ(lat, lon, r, out, i), globeRadius,
    //       epochMs, gmstDeg (ikisi de kürenin gökyüzü anı); renderer ve
    //       rEarthM (yalnız şehir ışıkları için; renderer yoksa o katman yok)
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
        this._gunes = gunes;               // üç gölgelendiricinin ortak Güneş yönü
        this.isiklar = this.opts.renderer ? new GeceIsiklari({
            THREE: T, scene: this.opts.scene, latLonToXYZ: this.opts.latLonToXYZ, globeRadius: R,
            rEarthM: this.opts.rEarthM, gunes: gunes, renderer: this.opts.renderer }) : null;
    };

    /* Gökyüzü anını değiştirir (kullanıcının seçtiği fırlatma saati). Yıldız
       zamanı küreden gelir; Güneş yönü yerinde güncellenir, üç gölgelendirici
       aynı vektörü okur. Konum hesaplanamazsa HİÇBİR ŞEY değişmez (false). */
    LaunchSiteSky.prototype.setTime = function (epochMs, gmstDerece) {
        var a = altGunesNoktasi(epochMs, gmstDerece);
        if (!a) return false;
        var ilk = !this.altGunes, g = this.opts.latLonToXYZ(a.lat, a.lon, 1, [0, 0, 0], 0);
        this.epochMs = epochMs; this.altGunes = a;
        this._gunes.set(g[0], g[1], g[2]);
        if (ilk) this.sinirAcik = true;
        return true;
    };

    // Kare kancası (LaunchSiteGlobe.addFrameListener yükü).
    LaunchSiteSky.prototype.update = function (f) {
        var h = f.camAltitudeM, sinir = this.sinirAcik ? 1 : 0;
        // Şehir ışıkları açıldıkça gece koyulaşır (GECE_KOYULUK_ISIK açıklaması).
        var a = this.isiklar ? this.isiklar.acilis : 0;
        var irtifaPayi = sinir * yumusak(GOLGE_YOK_M, GOLGE_TAM_M + (GOLGE_TAM_ISIK_M - GOLGE_TAM_M) * a, h);
        this._gece = irtifaPayi * (GECE_KOYULUK + (GECE_KOYULUK_ISIK - GECE_KOYULUK) * a);
        this._pus = yumusak(PUS_YOK_M, PUS_TAM_M, h);
        var u = this.ortu.material.uniforms;
        u.uGece.value = this._gece; u.uPus.value = this._pus; u.uTerm.value = sinir;
        this.kabuk.material.uniforms.uTerm.value = sinir;
        this.ortu.visible = this._gece > 0 || this._pus > 0;
        if (this.isiklar) this.isiklar.update(f, irtifaPayi, global.performance.now());
    };

    //: Şehir ışıklarını aç/kapa; gerçekte kalan durumu döndürür.
    LaunchSiteSky.prototype.setCityLights = function (acik) {
        return this.isiklar ? this.isiklar.setAcik(acik === true) : false;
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
                 geceKoyuluk: this._gece, pus: this._pus,
                 isiklar: this.isiklar ? this.isiklar.getInfo() : null };
    };

    LaunchSiteSky.prototype.dispose = function () {
        var m = [this.ortu, this.kabuk];
        for (var i = 0; i < m.length; i++) {
            if (!m[i]) continue;
            if (m[i].parent) m[i].parent.remove(m[i]);
            m[i].geometry.dispose(); m[i].material.dispose();
        }
        this.ortu = this.kabuk = null;
        if (this.isiklar) { this.isiklar.dispose(); this.isiklar = null; }
    };

    LaunchSiteSky.gunesKonumu = gunesKonumu;
    LaunchSiteSky.altGunesNoktasi = altGunesNoktasi;
    LaunchSiteSky.gunesYuksekligi = gunesYuksekligi;
    LaunchSiteSky.isikDurumu = isikDurumu;
    LaunchSiteSky.golgePayi = golgePayi;
    LaunchSiteSky.yildizPayi = yildizPayi;
    LaunchSiteSky.geceYarisi = geceYarisi;
    LaunchSiteSky.isikPayi = isikPayi;
    LaunchSiteSky.GeceIsiklari = GeceIsiklari;
    LaunchSiteSky.BasarimBekcisi = BasarimBekcisi;
    LaunchSiteSky.BEKCI = BEKCI;
    LaunchSiteSky.ALACA = ALACA;
    global.LaunchSiteSky = LaunchSiteSky;

})(typeof window !== 'undefined' ? window : this);

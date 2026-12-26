/* ====================================================================
   HRMA 6-DOF Flight Dynamics Panel (advanced + solid + liquid — TEK kaynak)
   --------------------------------------------------------------------
   /api/six-dof-analysis'i UI'a bağlar: Barrowman stabilite (CN_α, CP,
   statik marj), weathercock, apoje ve uçuş serileri.

   v2.5.2 eklentileri (OpenRocket benzeri):
     - Mass & Balance bileşen tablosu (Simple / Component modu; Component
       modunda dry/propellant kütleleri ve x_cg_full/x_cg_empty tablodan
       türetilir, localStorage modu hatırlar)
     - Yeni girdi alanları: nose_type, fin_count, fin_position,
       launch_azimuth_deg (backend zaten kabul ediyor)
     - Canlı SVG roket şeması: burun profili (ogive/koni/parabol), gövde,
       kanat trapezi, motor bölgesi, CG-full/CG-empty/CP işaretleri ve
       kalibre cinsinden statik marj bandı. CP istemci tarafında Barrowman
       ile hesaplanır (six_dof_trajectory.py::BarrowmanAero birebir aynası)
       ve Run sonrası backend x_cp ile karşılaştırılır (console.warn).
     - Girdi doğrulama: boş/geçersiz/işaret-dışı alan kırmızı vurgulanır,
       panelde İngilizce hata satırı gösterilir ve Run engellenir.

   Kullanım:
     <script src="/static/js/sixdof_panel.js"></script>
     SixDofPanel.init({
         anchorId: '...',            // panelin ÖNÜNE ekleneceği element (ops.)
         thrustProvider: function () {
             // Sayfaya göre itki kaynağı döndürür:
             //   {thrust_curve: {time:[], thrust:[]}}  → gerçek eğri
             //   {thrust: N, burn_time: s}             → sabit itki
             //   null                                  → panel formundaki değerler
         },
         defaults: { dry_mass: 8, propellant_mass: 4 }   // ops.
     });
   ==================================================================== */

(function () {
    'use strict';

    let cfg = {};
    let lastRender = null;          // dil değişiminde yeniden çizmek için
    // V306/UÇUŞ-2 (BAYAT DEVİR 2, 6-DOF ayağı): ekrandaki sonucun hangi
    // motor koşusuna (window.currentResults nesnesi) ait olduğu. Yeni
    // motor hesabı yeni nesne yaratır; o zaman eski koşu temizlenir.
    let lastRenderSonuc = null;

    // i18n köprüsü — i18n.js yoksa İngilizce yedek metin döner
    function T(key, fallback) {
        return (window.I18N && window.I18N.t) ? window.I18N.t(key, fallback) : fallback;
    }

    /* ÖH D35 / OH-GT-23 (22 Eylül 2026) — GEÇ GELEN SÖZLÜK ROZETİ
       İNGİLİZCE BIRAKIYORDU.

       ÖLÇÜLEN KUSUR: bu panelin bütün metinleri T()/TF() ile yazılıyor ve
       karşılıkları i18n_common.js'te VAR ('sixdof.bandStable' ->
       'KARARLI', 'sixdof.cgEstimated' -> '... Bileşen moduna geçin'). Ama
       i18n_common.js hiçbir motor şablonunda <script> ile yüklenmiyor;
       sayfaya analysis_dock.js ÇALIŞTIRMA ZAMANINDA enjekte ediyor
       (analysis_dock.js:44-46). Panelin ilk çizimi (init -> setMode ->
       updateLive) o sözlükten ÖNCE koşarsa rozet İngilizce fallback ile
       innerHTML'e YAZILIR ve orada donar: I18N.register geç gelen sözlüğü
       I18N.apply() ile ekrana yansıtır, ama apply YALNIZ `data-i18n`
       taşıyan düğümleri tazeler — bu rozet birleşik bir metindir ve öyle
       bir düğümü yoktur. I18N.onChange de yalnız dil DEĞİŞİMİNDE ateşler.
       Sonuç ölçüldü (21 Eylül piksel turu): hibrit sayfada rozet
       'SM 2.10 / 2.77 cal — STABLE (SLIGHTLY OVERSTABLE)', aynı sürümde
       katı sayfada 'SM 5,20 / 6,20 cal — AŞIRI KARARLI'.

       FAIL-CLOSED: sözlük hiç gelmezse geri çağrı HİÇ koşmaz (ekranda
       İngilizce fallback kalır, uydurma bir Türkçe yazılmaz); yoklama
       ~5 saniyede kendini kapatır ve zamanlayıcı bırakmaz. */
    var SOZLUK_TANIK_ANAHTAR = 'sixdof.bandStable';

    function sozlukGelinceCalistir(geriCagri) {
        if (!window.I18N || typeof window.I18N.has !== 'function') return null;
        if (window.I18N.has(SOZLUK_TANIK_ANAHTAR)) return null;   // zaten var
        var deneme = 0;
        var zamanlayici = setInterval(function () {
            if (window.I18N.has(SOZLUK_TANIK_ANAHTAR)) {
                clearInterval(zamanlayici);
                try { geriCagri(); } catch (e) { /* çizim yoksa sessiz */ }
            } else if (++deneme > 100) {              // ~5 sn, sonra bırak
                clearInterval(zamanlayici);
            }
        }, 50);
        return zamanlayici;
    }
    function TF(key, params, fallback) {
        if (window.I18N && window.I18N.tf) return window.I18N.tf(key, params, fallback);
        return String(fallback).replace(/\{(\w+)\}/g, function (whole, name) {
            return (params && name in params) ? String(params[name]) : whole;
        });
    }
    let massMode = 'simple';            // 'simple' | 'component'

    const MODE_KEY = 'hrma.sixdof.massMode';   // localStorage anahtarı

    // v2.5.5 içe aktarma durumu: .eng/.rse itki eğrisi + .ork kayıtları
    let importedMotors = [];            // /api/import/motor-file MOTOR listesi
    let importedIdx = 0;                // seçili motor
    let orkSavedSims = null;            // .ork saved_simulations (Run sonrası kart)
    let orkFileName = null;

    // Tema renkleri (CSS değişkeni + koyu tema yedeği) — badge'lerle aynı set
    const COLORS = {
        red: 'var(--hd-red, #ff5d73)',
        green: 'var(--hd-green, #2dd4a8)',
        yellow: 'var(--hd-amber, #ffbe46)',
        orange: 'var(--hd-orange, #ff8c33)',
        cyan: 'var(--hd-cyan, #00e5ff)',
        blue: 'var(--hd-cyan, #00e5ff)',
        dim: 'var(--hd-ink-dim, #7d97a5)',
    };

    // six_dof_trajectory.py ile paylaşılan sabitler (tek yerde tanım):
    // CG fallback kesirleri SixDOFTrajectory.__init__ (0.55·L / 0.50·L),
    // burun CP faktörleri BarrowmanAero ile birebir aynı olmalı.
    const CG_FULL_FRACTION = 0.55;
    const CG_EMPTY_FRACTION = 0.50;
    const NOSE_XCP_FACTOR = { conical: 2.0 / 3.0, ogive: 0.466, parabolic: 0.5 };
    // T34 (2026-08-03) — HÜCUM AÇISININ GEÇERLİ OLDUĞU PENCERE.
    // six_dof_trajectory.py içindeki ALPHA_VALID_MIN_TIME_S ve
    // ALPHA_VALID_SPEED_FRACTION ile BİREBİR AYNI olmak ZORUNDA: arka uç
    // rozetteki max_alpha'yı bu pencereyle ölçüyor, grafik ise maskesiz ham
    // diziyi çiziyordu. ÖLÇÜLDÜ (varsayılan araç, 90° atış): grafik ekseni
    // 0-90° iken rozet 1,62° diyordu (55 kat). 90° değeri rampada v≈0 iken
    // oluşan bir ARTEFAKTTIR (q≈0, aerodinamik otorite yok), kararsızlık
    // değil. tests/test_faz6_f8_motor.py iki dosyadaki sayıyı karşılaştırır.
    const ALPHA_VALID_MIN_TIME_S = 1.0;
    const ALPHA_VALID_SPEED_FRACTION = 0.10;
    // T48 (2026-08-03) — MODELİN BEYAN EDİLEN GEÇERLİLİK SINIRI.
    // Panel açıklaması (i18n_common.js::sixdof.intro) "Linear small-alpha
    // aerodynamics (alpha < 15 deg)" diyor, ama bu sınır grafikte HİÇBİR YERDE
    // ÇİZİLMİYORDU: kullanıcı α eğrisinin sınırı aşıp aşmadığını gözle
    // okuyamıyordu. Sayı burada TEK yerde durur ve α grafiğine kesikli çizgi
    // olarak basılır. Eksen sınırın altında kalıyorsa çizgi Plotly tarafından
    // kırpılır (görünmez) — yani "her koşuda kırmızı çizgi" gürültüsü olmaz,
    // yalnız gerçekten aşıldığında görünür.
    // tests/test_faz6_panel.py bu sayının sixdof.intro metniyle aynı kaldığını
    // kilitler: sınır değişirse metin de değişmek ZORUNDA.
    const ALPHA_LINEAR_LIMIT_DEG = 15;
    const CP_MATCH_TOL_M = 1e-4;        // istemci↔backend CP tutarlılık eşiği [m]
    const CNA_MATCH_TOL = 1e-3;         // CN_α tutarlılık eşiği [1/rad]
    const MOTOR_ZONE_FRACTION = 0.2;    // şemada vurgulanan arka motor bölgesi

    // [id, label, default, step, rule]
    // rule: 'pos' (> 0 zorunlu), 'nonneg' (>= 0), 'any' (sonlu sayı yeter)
    const FIELDS = [
        { id: 'sd_body_d', help: 'sixdof.help.bodyD', key: 'sixdof.fBodyD', label: 'Body Diameter (m)', def: 0.10, step: 0.005, rule: 'pos' },
        { id: 'sd_body_l', help: 'sixdof.help.bodyL', key: 'sixdof.fBodyL', label: 'Total Length (m)', def: 2.0, step: 0.05, rule: 'pos' },
        { id: 'sd_nose_l', help: 'sixdof.help.noseL', key: 'sixdof.fNoseL', label: 'Nose Length (m)', def: 0.40, step: 0.01, rule: 'pos' },
        { id: 'sd_nose_type', help: 'sixdof.help.noseType', key: 'sixdof.fNoseType', label: 'Nose Type', def: 'ogive', type: 'select',
          options: [['ogive', 'Ogive', 'sixdof.noseOgive'], ['conical', 'Conical', 'sixdof.noseConical'],
                    ['parabolic', 'Parabolic', 'sixdof.noseParabolic']] },
        { id: 'sd_fin_count', help: 'sixdof.help.finCount', key: 'sixdof.fFinCount', label: 'Fin Count', def: '4', type: 'select',
          options: [['3', '3'], ['4', '4']] },
        { id: 'sd_fin_root', help: 'sixdof.help.finRoot', key: 'sixdof.fFinRoot', label: 'Fin Root Chord (m)', def: 0.20, step: 0.005, rule: 'pos' },
        { id: 'sd_fin_tip', help: 'sixdof.help.finTip', key: 'sixdof.fFinTip', label: 'Fin Tip Chord (m)', def: 0.10, step: 0.005, rule: 'nonneg' },
        { id: 'sd_fin_span', help: 'sixdof.help.finSpan', key: 'sixdof.fFinSpan', label: 'Fin Span (m)', def: 0.11, step: 0.005, rule: 'pos' },
        { id: 'sd_fin_sweep', help: 'sixdof.help.finSweep', key: 'sixdof.fFinSweep', label: 'Fin Sweep (m)', def: 0.08, step: 0.005, rule: 'nonneg' },
        { id: 'sd_fin_pos', help: 'sixdof.help.finPos', key: 'sixdof.fFinPos', label: 'Fin Root LE from Nose (m)', def: 1.80, step: 0.01, rule: 'nonneg' },
        { id: 'sd_dry_m', help: 'sixdof.help.dryMass', key: 'sixdof.fDryMass', label: 'Dry Mass (kg)', def: 8.0, step: 0.1, rule: 'pos' },
        { id: 'sd_prop_m', help: 'sixdof.help.propMass', key: 'common.f.propellantMassKg', label: 'Propellant Mass (kg)', def: 4.0, step: 0.1, rule: 'pos' },
        // V307/AĞIRLIK-MERKEZİ-2: faydalı yük (aviyonik + kurtarma + yük) —
        // noktasal kütle + burundan konum; boş = kalem yok (isteğe bağlı).
        { id: 'sd_payload_m', help: 'sixdof.help.payloadMass', key: 'sixdof.fPayloadMass', label: 'Payload Mass (kg)', def: '', step: 0.1, rule: 'nonneg', optional: true },
        { id: 'sd_payload_x', help: 'sixdof.help.payloadStation', key: 'sixdof.fPayloadStation', label: 'Payload Station from Nose (m)', def: '', step: 0.01, rule: 'pos', optional: true },
        { id: 'sd_cd0', help: 'sixdof.help.cd0', key: 'sixdof.fCd0', label: 'Cd₀ (subsonic)', def: 0.45, step: 0.01, rule: 'pos' },
        { id: 'sd_wind', help: 'sixdof.help.wind', key: 'sixdof.fWind', label: 'Wind Speed (m/s)', def: 5.0, step: 0.5, rule: 'nonneg' },
        { id: 'sd_wind_dir', help: 'sixdof.help.windDir', key: 'sixdof.fWindDir', label: 'Wind From (° from N)', def: 0.0, step: 5, rule: 'any' },
        { id: 'sd_elev', help: 'sixdof.help.elev', key: 'sixdof.fElevation', label: 'Launch Elevation (°)', def: 90.0, step: 0.5, rule: 'pos' },
        { id: 'sd_azimuth', help: 'sixdof.help.azimuth', key: 'sixdof.fAzimuth', label: 'Launch Azimuth (° from N)', def: 0.0, step: 5, rule: 'any' },
        { id: 'sd_rail', help: 'sixdof.help.rail', key: 'sixdof.fRail', label: 'Rail Length (m)', def: 5.0, step: 0.5, rule: 'pos' },
        { id: 'sd_thrust', help: 'sixdof.help.thrust', key: 'common.f.thrustN', label: 'Thrust (N)', def: 1200.0, step: 50, rule: 'pos' },
        { id: 'sd_burn', help: 'sixdof.help.burn', key: 'common.f.burnTimeS', label: 'Burn Time (s)', def: 6.0, step: 0.5, rule: 'pos' },
    ];

    // V307/ONARIM2-UÇUŞ-ARAÇ (M7-UCUS-18) — BİLEŞEN TABLOSU MOTORDAN.
    // ÖLÇÜLDÜ (mühendis turu): tablo sabit oyuncak satırlarıyla (0,5/3,0/0,5/
    // 4,0/4,0 kg, İngilizce adlar) doluyordu; koşu 12 kg araçla sıvı motorun
    // 225,825 kg oksitleyici tankını reddediyordu. Satırlar artık motorun
    // kütle yerleşiminden (flight_vehicle.component_table_rows, uçta): motor
    // kalemleri, yanan itici, tankta kalan itici; motorun yayımlamadığı kuru
    // kütle (Kuru Kütle alanı − motorun uçan kuru kütlesi) L/2'de ve faydalı
    // yük kendi konumunda (bileşen ağırlık merkeziyle aynı kural). Motor
    // yerleşimi yoksa tablo boştur (sayı uydurulmaz); satırı siz eklersiniz.
    // Kalem anahtarı (flight_vehicle.mass_layout) → sözlük anahtarı + EN yedek.
    const BILESEN_ADLARI = {
        engine_dry: ['sixdof.comp.engine_dry', 'Engine dry mass'],
        engine_dry_estimate: ['sixdof.comp.engine_dry_estimate', 'Engine dry mass (estimate)'],
        'tank_structure.oxidizer_tank': ['sixdof.comp.tank_structure.oxidizer_tank', 'Oxidizer tank structure'],
        'tank_structure.fuel_tank': ['sixdof.comp.tank_structure.fuel_tank', 'Fuel tank structure'],
        oxidizer_tank: ['sixdof.comp.oxidizer_tank', 'Oxidizer (burned)'],
        fuel_tank: ['sixdof.comp.fuel_tank', 'Fuel (burned)'],
        fuel_grain: ['sixdof.comp.fuel_grain', 'Fuel grain (burned)'],
        propellant_grain: ['sixdof.comp.propellant_grain', 'Propellant grain (burned)'],
        'oxidizer_tank.residual': ['sixdof.comp.oxidizer_tank.residual', 'Oxidizer left in the tank'],
        'fuel_tank.residual': ['sixdof.comp.fuel_tank.residual', 'Fuel left in the tank'],
        'fuel_grain.residual': ['sixdof.comp.fuel_grain.residual', 'Fuel grain left unburned'],
        'propellant_grain.residual': ['sixdof.comp.propellant_grain.residual', 'Propellant grain left unburned'],
    };
    function bilesenAdi(anahtar) {
        const k = BILESEN_ADLARI[anahtar];
        return k ? T(k[0], k[1]) : anahtar;
    }
    function defaultComponents() {
        const arac = yuklenenTankAraci || ((window.FlightHandoff && FlightHandoff.vehicleFor
                && window.currentResults) ? FlightHandoff.vehicleFor(window.currentResults) : null);
        const g = arac && arac.airframe_resolved;
        const satirlar = g && Array.isArray(g.component_rows) ? g.component_rows : null;
        const L = parseFloat(($('sd_body_l') || {}).value);
        if (!satirlar || !satirlar.length || !(isFinite(L) && L > 0)) return [];
        const yuv = function (v) { return Math.round(v * 1000) / 1000; };
        // Kütle 1 mg'a: satır başına en çok 5e-7 kg; iki yanan satırın toplamı
        // motorun yanan iticisinden alan payı (FlightHandoff.MASS_FIELD_TOL_KG)
        // kadar bile sapmaz.
        const yuv6 = function (v) { return Math.round(v * 1e6) / 1e6; };
        const out = satirlar.map(function (r) {
            // Kütle 3 basamağa yuvarlanmaz: yanan satırların toplamı motorun
            // yanan iticisine eşit kalmalı (3 basamaklı satırlar 300,169 kg
            // verip motorun 300,168 kg'ını aşıyordu; ölçüldü, tarayıcı kanıtı).
            return { name: bilesenAdi(String(r.key)), mass: yuv6(Number(r.mass_kg)),
                     x: yuv(L - Number(r.x_from_tail_m)), propellant: r.propellant === true };
        });
        // Motorun yayımlamadığı kuru kütle: basit kipin uca gönderdiği kuru
        // kütle (alan + tankta kalan hibrit iticisi) − motorun uçan kuru kütlesi.
        let kuru = parseFloat(($('sd_dry_m') || {}).value);
        const kalanItici = Number(arac.flight_thrust && arac.flight_thrust.propellant_residual_kg);
        if (isFinite(kuru) && isFinite(kalanItici) && kalanItici > 0) kuru += kalanItici;
        const motorKuru = satirlar.reduce(function (t, r) {
            return t + (r.propellant === true ? 0 : Number(r.mass_kg)); }, 0);
        if (isFinite(kuru) && kuru - motorKuru > 0.0005) {
            out.push({ name: T('sixdof.comp.airframe', 'Airframe (nose, body tube, fins, recovery)'),
                       mass: yuv6(kuru - motorKuru), x: yuv(0.5 * L), propellant: false });
        }
        const ym = parseFloat(($('sd_payload_m') || {}).value);
        const yx = parseFloat(($('sd_payload_x') || {}).value);
        if (isFinite(ym) && ym > 0 && isFinite(yx) && yx > 0) {
            out.push({ name: T('sixdof.comp.payload', 'Payload'), mass: ym, x: yx,
                       propellant: false });
        }
        return out;
    }
    function bilesenTablosuElle() {
        const tbody = $('sd_comp_body');
        return !!(tbody && tbody.dataset.userEdited === 'true');
    }
    // 3.0.6 ve öncesinin sabit varsayılan satırları (kütle, burundan konum,
    // itici): böyle saklanmış tablo kullanıcı verisi değildir (adlar dile
    // göre değiştiği için karşılaştırılmaz).
    function eskiOyuncakSatirlari(satirlar) {
        const eski = [[0.5, 0.2, false], [3, 1.2, false], [0.5, 1.9, false],
                      [4, 1.7, false], [4, 1.55, true]];
        return Array.isArray(satirlar) && satirlar.length === eski.length
            && satirlar.every(function (c, i) {
                return c && Number(c.mass) === eski[i][0] && Number(c.x) === eski[i][1]
                    && !!c.propellant === eski[i][2];
            });
    }
    // Tablo kullanıcı tarafından düzenlenmediyse motordan yeniden tohumlanır.
    function bilesenTablosunuTohumla() {
        const tbody = $('sd_comp_body');
        if (!tbody || tbody.dataset.userEdited === 'true') return;
        tbody.innerHTML = '';
        defaultComponents().forEach(addComponentRow);
    }

    // ------------------------------------------------------------------
    // Küçük yardımcılar
    // ------------------------------------------------------------------

    function $(id) { return document.getElementById(id); }

    function num(id) {
        // Sessiz 0 YOK: geçersiz girdi NaN döner, doğrulama katmanı yakalar.
        const el = $(id);
        return el ? parseFloat(el.value) : NaN;
    }

    // ÖH D37 A1b panel-js · DV36-04 — EKRAN ONDALIĞI TEK KANALDAN.
    // ÖLÇÜLDÜ (docs/scofield/raw/OH/A1b/panel-js/a1/once/olcum.json K5):
    // TR sayfada 6-DOF rozetleri "FIRLATMA RAYI 5.00 m", "max_speed
    // 641.1 m/s", "CNα 7.36 · CP 1.416 m" diye NOKTALI ondalık basıyordu
    // (TR rozet metninde 4 noktalı ondalık; sayfanın geri kalanı virgül).
    // Kök: ekran metni çıplak `.toFixed(` ile kuruluyordu; kanon
    // `I18N.number` (TR virgül, EN nokta) atlanıyordu. Ekrana giden her
    // sayı artık bu yardımcıdan geçer. MAKİNE kanalları BİLEREK dokunulmaz
    // (SVG koordinat öznitelikleri, form `.value` yazımı, geliştirici
    // `console.warn` karşılaştırması) — onlar ekran metni değildir ve
    // virgül orada sözdizimini bozar. i18n.js yoksa nokta (eski davranış).
    function sayiEkran(v, n) {
        return (typeof window !== 'undefined' && window.I18N
                && typeof window.I18N.number === 'function')
            ? window.I18N.number(v, n) : v.toFixed(n);
    }

    function fmt(v, n) { return isFinite(v) ? sayiEkran(v, n) : '--'; }

    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, function (ch) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;',
                     '"': '&quot;', "'": '&#39;' }[ch];
        });
    }

    function markInvalid(el, bad) {
        if (!el) return;
        el.style.borderColor = bad ? COLORS.red : '';
        el.style.boxShadow = bad ? ('0 0 0 1px ' + COLORS.red) : '';
    }

    function badge(text, kind) {
        const colors = { ok: COLORS.green, warn: COLORS.orange,
                         err: COLORS.red, info: COLORS.cyan };
        const c = colors[kind] || colors.info;
        return `<span style="border:1px solid ${c}; color:${c}; border-radius:6px;
                 padding:4px 10px; font-family:var(--hd-mono); font-size:0.75rem;">${text}</span>`;
    }

    // Statik marj renk bandı (NASA amatör roket pratiği; kalibre cinsinden)
    // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-6): iki bant. Marj < 0 KARARSIZ
    // (basınç merkezi ağırlık merkezinin önünde); 0 ≤ marj ≤ eşik SINIRDA.
    // Eşik sunucunun hükmüyle aynı: six_dof_trajectory.STATIC_MARGIN_MIN_CAL
    // (kararlılık hükmü dolu ve boş marjın bunun ÜSTÜNDE olmasını ister).
    // İstemci önizlemesi koşudan önce de çizildiği için değer burada aynalanır;
    // tests/test_v307_onarim2_ucus_panel.py iki değerin eşitliğini kilitler.
    const STATIC_MARGIN_MIN_CAL = 1.0;
    function marjAltBandi(sm) {
        if (sm < 0) {
            return { color: COLORS.red, label: T('sixdof.bandUnstableNeg',
                'Unstable — centre of pressure ahead of the centre of gravity') };
        }
        return { color: COLORS.red, label: TF('sixdof.bandMarginal',
            { lim: fmt(STATIC_MARGIN_MIN_CAL, 0) }, 'Marginal (0 to {lim} calibre)') };
    }
    function marginBand(sm) {
        if (!isFinite(sm)) return { color: COLORS.red, label: T('sixdof.bandUnknown', 'CG/CP unknown') };
        if (sm <= STATIC_MARGIN_MIN_CAL) return marjAltBandi(sm);
        if (sm <= 2.0) return { color: COLORS.green, label: T('sixdof.bandStable', 'Stable') };
        if (sm <= 3.0) {
            return { color: COLORS.yellow,
                     label: T('sixdof.bandSlightlyOver', 'Stable (slightly overstable)') };
        }
        return { color: COLORS.orange, label: T('sixdof.bandOverstable', 'Overstable') };
    }

    // V306/UÇUŞ-2: dolu/boş marj ÇİFTİNİN tek bandı. Kararsızlık en küçük
    // marjdan (≤ 1 kalibre: çözücünün `stable` kuralıyla aynı sınır),
    // aşırı kararlılık en büyük marjdan okunur; 6-DOF hüküm rozeti aynı
    // eşikleri kullanır.
    function marginBandPair(smA, smB) {
        if (!isFinite(smA) || !isFinite(smB)) return marginBand(NaN);
        const alt = Math.min(smA, smB), ust = Math.max(smA, smB);
        if (alt <= STATIC_MARGIN_MIN_CAL) return marjAltBandi(alt);
        return marginBand(ust);
    }

    // ------------------------------------------------------------------
    // İstemci tarafı Barrowman — six_dof_trajectory.py::BarrowmanAero'nun
    // birebir JS aynası (burun CN_α=2 + tip x_cp faktörü; kanat terimi +
    // gövde girişim çarpanı). Backend formülü değişirse Run sonrası CP
    // karşılaştırması console.warn ile tutarsızlığı bildirir.
    // ------------------------------------------------------------------

    function computeBarrowman(g) {
        const d = g.body_d;
        const cnNose = 2.0;
        const f = NOSE_XCP_FACTOR.hasOwnProperty(g.nose_type)
            ? NOSE_XCP_FACTOR[g.nose_type] : NOSE_XCP_FACTOR.ogive;
        const xcpNose = f * g.nose_l;

        let cnFins = 0.0, xcpFins = 0.0;
        if (g.fin_count && g.fin_span > 0 && g.fin_root > 0) {
            const n = g.fin_count, s = g.fin_span;
            const cr = g.fin_root, ct = g.fin_tip, m = g.fin_sweep;
            const xf = (isFinite(g.fin_position) && g.fin_position >= 0)
                ? g.fin_position : (g.body_l - cr);
            const lMid = Math.sqrt(s * s + Math.pow(m + (ct - cr) / 2.0, 2));
            cnFins = (4.0 * n * Math.pow(s / d, 2)) /
                (1.0 + Math.sqrt(1.0 + Math.pow(2.0 * lMid / (cr + ct), 2)));
            const rBody = d / 2.0;
            cnFins *= 1.0 + rBody / (s + rBody);
            const xcpRel = (m * (cr + 2.0 * ct)) / (3.0 * (cr + ct)) +
                (1.0 / 6.0) * (cr + ct - cr * ct / (cr + ct));
            xcpFins = xf + xcpRel;
        }
        const cnAlpha = cnNose + cnFins;
        return { cnAlpha: cnAlpha,
                 xCp: (cnNose * xcpNose + cnFins * xcpFins) / cnAlpha };
    }

    // ------------------------------------------------------------------
    // HTML kurulumları
    // ------------------------------------------------------------------

    // v3.0.1 N-girdi-2 (Berke 26 Eki: "Her bir inputun yanında açıklaması
    // olmalı, istisnasız"). İpucu ortak bileşenden (field_help.js →
    // HRMAHelp); anahtar alan tanımında LİTERAL (`help`). Bileşen yüklü
    // değilse ipucu basılmaz — uydurma metin yok.
    function helpHtml(key) {
        return (key && typeof window !== 'undefined' && window.HRMAHelp
            && typeof window.HRMAHelp.html === 'function')
            ? window.HRMAHelp.html(key, T(key, '')) : '';
    }

    // Bileşen tablosu hücreleri: her satıra "?" basmak tabloyu boğardı;
    // açıklama sütun başlığındaki ipucunda, hücrede ise aynı anahtarın
    // `title`ı (dil değişiminde `data-i18n-title` ile tazelenir).
    function compTitle(key) {
        return ' data-i18n-title="' + key + '" title="' + escapeHtml(T(key, '')) + '"';
    }

    function fieldHtml(f) {
        // Etiket metni iç <span>'da çevrilir: <label data-i18n> dil
        // değişiminde textContent'i yazar ve içindeki ipucunu silerdi.
        // V301/DİL-2: label[for] bağı — alan etiketi kimlikten bulunabilsin
        // (tohum notu ve ret iletisi alanı etiketle anar; erişilebilirlik).
        const lab = '<label for="' + f.id + '"><span' + (f.key ? ' data-i18n="' + f.key + '"' : '') + '>'
            + T(f.key, f.label) + '</span>' + helpHtml(f.help) + '</label>';
        if (f.type === 'select') {
            const opts = f.options.map(function (o) {
                const sel = String(o[0]) === String(f.def) ? ' selected' : '';
                const attr = o[2] ? ' data-i18n="' + o[2] + '"' : '';
                return '<option value="' + o[0] + '"' + sel + attr + '>'
                    + T(o[2], o[1]) + '</option>';
            }).join('');
            return '<div class="form-group">' + lab +
                '<select id="' + f.id + '">' + opts + '</select></div>';
        }
        return '<div class="form-group">' + lab +
            '<input type="number" id="' + f.id + '" value="' + f.def +
            '" step="' + f.step + '"></div>';
    }

    function compRowHtml(c) {
        const cell = 'style="width:100%; box-sizing:border-box;"';
        // estimated:true (.ork geometri+yoğunluk tahmini) satırları görsel
        // işaret taşır ve düzenlenebilir kalır (uydurma-veri-yasağı: tahmin
        // olduğu kullanıcıya açıkça gösterilir)
        const estMark = c.estimated
            ? '<span title="' + escapeHtml(c.note || T('sixdof.orkEstimatedTip',
                    'Estimated from geometry and material density — edit as needed.'))
                + '" style="color:' + COLORS.orange + '; font-family:var(--hd-mono);'
                + ' font-size:0.7rem; margin-left:4px;">'
                + T('sixdof.est', 'est.') + '</span>'
            : '';
        return '<tr' + (c.estimated ? ' data-estimated="1"' : '') + '>' +
            '<td style="padding:2px 4px;' +
                (c.estimated ? ' border-left:2px solid ' + COLORS.orange + ';' : '') +
                '"><input type="text" class="sd-c-name" value="' +
                escapeHtml(c.name) + '" ' + cell + compTitle('sixdof.help.compName') + '>' + estMark + '</td>' +
            '<td style="padding:2px 4px;"><input type="number" class="sd-c-mass" value="' +
                c.mass + '" step="0.1" min="0" ' + cell + compTitle('sixdof.help.compMass') + '></td>' +
            '<td style="padding:2px 4px;"><input type="number" class="sd-c-x" value="' +
                c.x + '" step="0.01" min="0" ' + cell + compTitle('sixdof.help.compX') + '></td>' +
            '<td style="padding:2px 4px; text-align:center;">' +
                '<input type="checkbox" class="sd-c-prop"' +
                (c.propellant ? ' checked' : '') + ' style="width:auto;"' +
                compTitle('sixdof.help.compProp') + '></td>' +
            '<td style="padding:2px 4px; text-align:center;">' +
                '<button type="button" class="btn sd-c-del" ' +
                'style="padding:2px 10px; font-size:0.75rem;" data-i18n="common.remove">'
                + T('common.remove', 'Remove') + '</button></td>' +
            '</tr>';
    }

    function massBalanceHtml() {
        return '' +
        '<div style="margin:14px 0; border:1px solid var(--hd-line, rgba(128,128,128,0.25)); ' +
                'border-radius:8px; padding:12px;">' +
            '<h3 style="margin:0 0 8px 0; font-size:0.95rem;" data-i18n="sixdof.massBalance">'
                + T('sixdof.massBalance', 'Mass & Balance') + '</h3>' +
            '<div style="display:flex; gap:18px; flex-wrap:wrap; margin-bottom:8px; font-size:0.85rem;">' +
                '<label style="display:flex; align-items:center; gap:6px; cursor:pointer;">' +
                    '<input type="radio" name="sd_mass_mode" value="simple" style="width:auto;">' +
                    '<span data-i18n="sixdof.simpleMode">'
                    + T('sixdof.simpleMode', 'Simple mode — enter total masses manually')
                    + '</span>' + helpHtml('sixdof.help.modeSimple') + '</label>' +
                '<label style="display:flex; align-items:center; gap:6px; cursor:pointer;">' +
                    '<input type="radio" name="sd_mass_mode" value="component" style="width:auto;">' +
                    '<span data-i18n="sixdof.componentMode">'
                    + T('sixdof.componentMode',
                        'Component mode — masses and CG derived from the table')
                    + '</span>' + helpHtml('sixdof.help.modeComponent') + '</label>' +
            '</div>' +
            '<div id="sd_comp_wrap" style="display:none;">' +
                '<div style="overflow-x:auto;">' +
                '<table id="sd_comp_table" style="width:100%; border-collapse:collapse; font-size:0.85rem;">' +
                    '<thead><tr>' +
                        '<th style="text-align:left; padding:4px 6px;"><span data-i18n="sixdof.colComponent">'
                            + T('sixdof.colComponent', 'Component') + '</span>'
                            + helpHtml('sixdof.help.compName') + '</th>' +
                        '<th style="text-align:left; padding:4px 6px;"><span data-i18n="sixdof.colMass">'
                            + T('sixdof.colMass', 'Mass (kg)') + '</span>'
                            + helpHtml('sixdof.help.compMass') + '</th>' +
                        '<th style="text-align:left; padding:4px 6px;"><span data-i18n="sixdof.colPosition">'
                            + T('sixdof.colPosition', 'Position from nose tip (m)') + '</span>'
                            + helpHtml('sixdof.help.compX') + '</th>' +
                        '<th style="padding:4px 6px;"><span data-i18n="sixdof.colPropellant">'
                            + T('sixdof.colPropellant', 'Propellant') + '</span>'
                            + helpHtml('sixdof.help.compProp') + '</th>' +
                        '<th style="padding:4px 6px;"></th>' +
                    '</tr></thead>' +
                    '<tbody id="sd_comp_body"></tbody>' +
                '</table></div>' +
                '<div style="margin-top:8px;">' +
                    '<button type="button" class="btn" id="sd_comp_add" ' +
                        'style="padding:4px 12px; font-size:0.8rem;" data-i18n="sixdof.addComponent">'
                        + T('sixdof.addComponent', 'Add Component') + '</button>' +
                '</div>' +
                '<div id="sd_comp_summary" style="font-family:var(--hd-mono); ' +
                    'font-size:0.78rem; color:' + COLORS.dim + '; margin-top:8px;"></div>' +
            '</div>' +
        '</div>';
    }

    // İtki kaynağı seçici + motor dosyası (.eng/.rse) + .ork içe aktarma
    // kutusu (v2.5.5 — backend: /api/import/motor-file, /api/import/ork)
    function importControlsHtml() {
        return `
            <div class="form-group" style="grid-column: 1 / -1;">
                <label><span data-i18n="sixdof.thrustSource">${T('sixdof.thrustSource',
                    'Thrust source')}</span>${helpHtml('sixdof.help.thrustSource')}</label>
                <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
                    <!-- ÖH D37 A1b panel-js · DV36-04: seçici en uzun
                         seçeneğin metni kadar genişler (D36 OH-P-04 ölçümü:
                         TR 378 px metin / 242 px alan, kesikti); dar ekranda
                         kabın içinde kalır (max-width 100%). -->
                    <select id="sd_thrust_src" style="width:auto; max-width:100%; flex:0 1 auto;">
                        <option value="auto" data-i18n="sixdof.srcAuto">${T('sixdof.srcAuto',
                            'Page result / form values (default)')}</option>
                        ${(cfg && cfg.transientProvider) ? `<option value="transient" data-i18n="sixdof.srcTransient">${
                            T('sixdof.srcTransient', 'Time-Resolved panel curve (this calculation)')}</option>` : ''}
                        <option value="imported" data-i18n="sixdof.srcImported">${
                            T('sixdof.srcImported', 'Imported motor file (.eng/.rse)')}</option>
                    </select>
                    <input type="file" id="sd_motor_file" accept=".eng,.rse"
                        style="display:none; font-size:0.78rem; color:${COLORS.dim};">
                    <select id="sd_motor_select" style="display:none; max-width:220px;"
                        data-i18n-title="sixdof.help.motorSelect" title="${escapeHtml(
                        T('sixdof.help.motorSelect', ''))}"></select>
                    <span id="sd_motor_status" style="font-family:var(--hd-mono);
                        font-size:0.72rem; color:${COLORS.dim};"></span>
                </div>
            </div>`;
    }

    function orkBoxHtml() {
        return `
        <div style="margin:14px 0; border:1px solid var(--hd-line, rgba(128,128,128,0.25));
                border-radius:8px; padding:12px;">
            <h3 style="margin:0 0 8px 0; font-size:0.95rem;" data-i18n="sixdof.orkTitle">${
                T('sixdof.orkTitle', 'OpenRocket Import (.ork)')}</h3>
            <div style="font-size:0.78rem; color:${COLORS.dim}; margin-bottom:8px;"
                data-i18n="sixdof.orkIntro">${T('sixdof.orkIntro',
                'Loads the rocket geometry into the aero fields (only values found in '
                + 'the file — missing ones are left untouched) and the component masses '
                + 'into the Mass & Balance table. Estimated rows are marked and editable.')}</div>
            <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
                <input type="file" id="sd_ork_file" accept=".ork,.xml"
                    style="font-size:0.78rem; color:${COLORS.dim};">
                <span id="sd_ork_status" style="font-family:var(--hd-mono);
                    font-size:0.72rem; color:${COLORS.dim};"></span>
            </div>
            <div id="sd_ork_report" style="margin-top:8px;"></div>
        </div>`;
    }

    function panelHtml(hasCurveSource) {
        const curveToggle = hasCurveSource ? `
            <div class="form-group" style="grid-column: 1 / -1;">
                <label style="display:flex; align-items:center; gap:8px; cursor:pointer;">
                    <input type="checkbox" id="sd_use_curve" checked style="width:auto;">
                    <span data-i18n="sixdof.useCurve">${T('sixdof.useCurve',
                        'Use computed thrust curve (transient / motor solution) '
                        + 'instead of constant thrust')}</span>${helpHtml('sixdof.help.useCurve')}
                </label>
            </div>` : '';
        return `
        <div class="panel" id="sixDofPanel" style="width:100%; grid-column: 1 / -1;">
            <h2><span data-i18n="sixdof.title">${T('sixdof.title',
                'Flight Dynamics — 6-DOF Stability')}</span></h2>
            <div class="chart-explanation">
                <strong data-i18n="common.whatThisShows">${T('common.whatThisShows',
                    'What this shows:')}</strong>
                <span data-i18n="sixdof.intro">${T('sixdof.intro',
                    'Rigid-body flight with quaternion attitude, Barrowman-derived '
                    + 'CN_alpha/CP (nose + fins, body interference), launch-rail '
                    + 'constraint and wind-induced weathercocking. The vehicle diagram '
                    + 'below updates live: CG (full/empty), CP and the static margin '
                    + 'react to every input. Linear small-alpha aerodynamics '
                    + '(alpha < 15 deg) — use for stability screening, not tumbling flight.')}</span>
            </div>
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap:10px; margin:12px 0;">
                ${FIELDS.map(fieldHtml).join('')}
                ${curveToggle}
                ${importControlsHtml()}
                <div class="form-group" style="align-self:end;">
                    <button class="btn" type="button" id="sd_run" data-i18n="sixdof.btnRun">${
                        T('sixdof.btnRun', 'Run 6-DOF')}</button>
                </div>
            </div>
            ${orkBoxHtml()}
            ${massBalanceHtml()}
            <div id="sd_calkanti_form"></div>
            <div style="font-family:var(--hd-mono); font-size:0.8rem; color:${COLORS.dim}; margin:4px 0;">
                <span data-i18n="sixdof.layoutNote">${T('sixdof.layoutNote',
                    'Vehicle layout — CG / CP: live client-side Barrowman preview before the run, the solved values of the run after it')}</span>
            </div>
            <div id="sd_seed_note" style="display:none; font-family:var(--hd-mono);
                 font-size:0.72rem; color:${COLORS.dim}; margin:2px 0 8px;"></div>
            <div id="sd_schematic" style="margin:6px 0;"></div>
            <div id="sd_margin" style="margin:6px 0; display:none;"></div>
            <div id="sd_errors" style="display:none; color:${COLORS.red};
                 font-family:var(--hd-mono); font-size:0.8rem; margin:8px 0;"></div>
            <div id="sd_status" style="font-family:var(--hd-mono); color:var(--hd-ink-dim); margin:6px 0;"></div>
            <div id="sd_badges" style="display:flex; flex-wrap:wrap; gap:8px; margin:8px 0;"></div>
            <div id="sd_ork_compare" style="display:none; margin:8px 0;"></div>
            <div id="sd_plot_alt" class="plot-container" style="min-height:400px; display:none;"></div>
            <div id="sd_plot_alpha" class="plot-container" style="min-height:340px; display:none;"></div>
            <div id="sd_calkanti_sonuc"></div>
            <div id="sd_plot_track" class="plot-container" style="min-height:380px; display:none;"></div>
            <div id="sd_plot_traj3d" class="plot-container" style="min-height:460px; display:none;"></div>
        </div>`;
    }

    // ------------------------------------------------------------------
    // Bileşen tablosu (Mass & Balance)
    // ------------------------------------------------------------------

    function addComponentRow(c) {
        const tbody = $('sd_comp_body');
        if (tbody) tbody.insertAdjacentHTML('beforeend', compRowHtml(c));
    }

    function readComponents() {
        const rows = document.querySelectorAll('#sd_comp_body tr');
        const out = [];
        for (let i = 0; i < rows.length; i++) {
            const tr = rows[i];
            const nameEl = tr.querySelector('.sd-c-name');
            const massEl = tr.querySelector('.sd-c-mass');
            const xEl = tr.querySelector('.sd-c-x');
            const propEl = tr.querySelector('.sd-c-prop');
            if (!massEl || !xEl) continue;
            out.push({
                name: nameEl ? nameEl.value.trim() : '',
                mass: parseFloat(massEl.value),
                x: parseFloat(xEl.value),
                propellant: !!(propEl && propEl.checked),
                els: { mass: massEl, x: xEl },
            });
        }
        return out;
    }

    function deriveMassProps(comps) {
        // x_cg_full = Σm·x/Σm (tüm satırlar); x_cg_empty yakıt hariç
        let mAll = 0.0, mxAll = 0.0, mDry = 0.0, mxDry = 0.0, mProp = 0.0;
        comps.forEach(function (c) {
            if (!isFinite(c.mass) || c.mass <= 0 || !isFinite(c.x)) return;
            mAll += c.mass;
            mxAll += c.mass * c.x;
            if (c.propellant) {
                mProp += c.mass;
            } else {
                mDry += c.mass;
                mxDry += c.mass * c.x;
            }
        });
        return {
            dry: mDry, prop: mProp,
            cgFull: mAll > 0 ? mxAll / mAll : NaN,
            cgEmpty: mDry > 0 ? mxDry / mDry : NaN,
        };
    }

    // ------------------------------------------------------------------
    // Doğrulama — sessiz 0 yerine kırmızı vurgu + İngilizce hata satırı
    // ------------------------------------------------------------------

    function checkRule(v, rule) {
        if (!isFinite(v)) return T('sixdof.errNumber', 'must be a valid number');
        if (rule === 'pos' && v <= 0) return T('sixdof.errPositive', 'must be greater than 0');
        if (rule === 'nonneg' && v < 0) return T('sixdof.errNonNegative', 'must be 0 or greater');
        return null;
    }

    function validateAll(requireThrustForm) {
        const errors = [];
        FIELDS.forEach(function (f) {
            const el = $(f.id);
            if (!el || f.type === 'select') return;
            // Component modunda toplamlar tablodan türetilir (readonly)
            if (massMode === 'component' &&
                (f.id === 'sd_dry_m' || f.id === 'sd_prop_m'
                 || f.id === 'sd_payload_m' || f.id === 'sd_payload_x')) {
                markInvalid(el, false);
                return;
            }
            // İtki eğrisi kullanılacaksa formdaki thrust/burn zorunlu değil
            if (!requireThrustForm && (f.id === 'sd_thrust' || f.id === 'sd_burn')) {
                markInvalid(el, false);
                return;
            }
            // V307/UÇUŞ-GÖVDE: türetilmiş gövdede boş kanat alanı
            // geçerlidir — uçuş onu kanat kuralıyla kurar.
            if (typeof kanatKuraliAcik === 'function' && kanatKuraliAcik()
                    && kanatKuraliAlanlari().hasOwnProperty(f.id)
                    && String(el.value).trim() === '') {
                markInvalid(el, false);
                return;
            }
            // V307/AĞIRLIK-MERKEZİ-2: isteğe bağlı alan boşsa geçerli.
            if (f.optional && String(el.value).trim() === '') {
                markInvalid(el, false);
                return;
            }
            const msg = checkRule(parseFloat(el.value), f.rule || 'any');
            markInvalid(el, !!msg);
            if (msg) errors.push(T(f.key, f.label) + ': ' + msg + '.');
        });
        // Faydalı yük: kütle ve konum birlikte (biri tek başına gelemez).
        // V307/ONARIM2-UÇUŞ-ARAÇ (M7-UCUS-7): 0 kg = yük yok; konum istenmez
        // (Fırlatma Sahası ucusReddi ile aynı kural).
        if (massMode !== 'component') {
            const ym = $('sd_payload_m'), yx = $('sd_payload_x');
            if (ym && yx && !faydaliYukSifir(ym)
                    && (String(ym.value).trim() === '') !== (String(yx.value).trim() === '')) {
                markInvalid(String(ym.value).trim() === '' ? ym : yx, true);
                errors.push(T('sixdof.errPayloadPair',
                    'Payload Mass and Payload Station go together: enter both or leave both empty.'));
            }
        }

        // Geometri tutarlılığı (çapraz alan kontrolleri) — bu ihlaller
        // Barrowman CP'sini anlamsız yapar, sessiz geçmemeli.
        const bodyL = parseFloat(($('sd_body_l') || {}).value);
        const noseL = parseFloat(($('sd_nose_l') || {}).value);
        const finPos = parseFloat(($('sd_fin_pos') || {}).value);
        const finRoot = parseFloat(($('sd_fin_root') || {}).value);
        if (isFinite(bodyL) && isFinite(noseL) && noseL >= bodyL) {
            markInvalid($('sd_nose_l'), true);
            errors.push(T('sixdof.errNoseTooLong',
                'Nose Length must be smaller than the total length.'));
        }
        if (isFinite(bodyL) && isFinite(finPos) && isFinite(finRoot) &&
            finPos + finRoot > bodyL + 1e-9) {
            markInvalid($('sd_fin_pos'), true);
            errors.push(T('sixdof.errFinBeyond',
                'Fin Root LE from Nose + Fin Root Chord must not exceed the total length.'));
        }

        if (massMode === 'component') {
            const comps = readComponents();
            if (!comps.length) {
                errors.push(T('sixdof.errNoComponents',
                    'Component table: at least one component row is required.'));
            }
            comps.forEach(function (c, i) {
                const label = T('sixdof.colComponent', 'Component') + ' ' + (i + 1) +
                    (c.name ? ' ("' + c.name + '")' : '');
                const mBad = !isFinite(c.mass) || c.mass <= 0;
                const xOutside = isFinite(bodyL) && isFinite(c.x) && c.x > bodyL + 1e-9;
                const xBad = !isFinite(c.x) || c.x < 0 || xOutside;
                markInvalid(c.els.mass, mBad);
                markInvalid(c.els.x, xBad);
                if (mBad) {
                    errors.push(label + ': ' + T('sixdof.errCompMass',
                        'mass must be a number greater than 0 kg.'));
                }
                if (!isFinite(c.x) || c.x < 0) {
                    errors.push(label + ': ' + T('sixdof.errCompPosition',
                        'position from nose tip must be 0 m or greater.'));
                } else if (xOutside) {
                    errors.push(label + ': ' + TF('sixdof.errCompBeyond', { len: bodyL },
                        'position from nose tip must not exceed the total length ({len} m).'));
                }
            });
            const mp = deriveMassProps(comps);
            if (comps.length && mp.dry <= 0) {
                errors.push(T('sixdof.errDryZero',
                    'Component table: total dry (non-propellant) mass must be greater than 0.'));
            }
            if (comps.length && mp.prop <= 0) {
                errors.push(T('sixdof.errPropZero',
                    'Component table: total propellant mass is 0 — mark at least one row as propellant.'));
            }
        }

        const errDiv = $('sd_errors');
        if (errDiv) {
            errDiv.innerHTML = errors.map(function (e) {
                return '<div>- ' + escapeHtml(e) + '</div>';
            }).join('');
            errDiv.style.display = errors.length ? 'block' : 'none';
        }
        return { ok: errors.length === 0, errors: errors };
    }

    // ------------------------------------------------------------------
    // Canlı şema (SVG yan görünüş) + statik marj bandı
    // ------------------------------------------------------------------

    function readGeometry() {
        return {
            body_d: num('sd_body_d'),
            body_l: num('sd_body_l'),
            nose_l: num('sd_nose_l'),
            nose_type: $('sd_nose_type') ? $('sd_nose_type').value : 'ogive',
            fin_count: $('sd_fin_count') ? parseInt($('sd_fin_count').value, 10) : 4,
            fin_root: num('sd_fin_root'),
            fin_tip: num('sd_fin_tip'),
            fin_span: num('sd_fin_span'),
            fin_sweep: num('sd_fin_sweep'),
            fin_position: num('sd_fin_pos'),
        };
    }

    // V307/ONARIM2-UÇUŞ-ARAÇ (M7-CALK-15): son koşunun yüklenen tanklı aracı
    // (gövde + kütle yerleşimi o tankla türetildi) ya da null.
    let yuklenenTankAraci = null;
    // Çalkantı sekmesinde yüklenen tank geometrisi varsa aracı o tankla
    // sunucudan ister. Dönüş: null (geometri yok / gövde elle yazıldı /
    // türetilmiş gövde yok), {arac, not} ya da {ret: ekran cümlesi}.
    async function yuklenenTankliAraci(sonuc) {
        if (!sonuc || !window.HRMACalkanti || typeof window.HRMACalkanti.sixdofBlok !== 'function'
                || !window.FlightHandoff || !FlightHandoff.vehicleFor) return null;
        const blok = window.HRMACalkanti.sixdofBlok();
        if (!blok || !blok.tank_geometrileri) return null;
        const arac = FlightHandoff.vehicleFor(sonuc);
        if (!tankliGovde(arac)) return null;
        if (['sd_body_d', 'sd_body_l', 'sd_nose_l'].some(alanElleYazildi)) return null;
        let resp = null, data = null;
        try {
            resp = await fetch('/api/flight-vehicle', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ source: 'results', motor_type: blok.motor_type,
                                       motor_name: arac.motor_name || undefined,
                                       results: sonuc, tank_geometrileri: blok.tank_geometrileri }),
            });
            data = await resp.json();
        } catch (e) { data = null; }
        const v = (data && data.vehicle) ? data.vehicle : data;
        if (!resp || !resp.ok || !tankliGovde(v)) {
            const I = window.I18N;
            const m = (data && typeof data.message === 'string' && data.message)
                ? ((I && typeof I.serverText === 'function') ? I.serverText(data.message) : data.message)
                : ((data && typeof data.error === 'string' && data.error.indexOf(' ') > 0
                    && I && typeof I.serverText === 'function') ? I.serverText(data.error) : null);
            return { ret: TF('sixdof.errLoadedTankAirframe',
                { reason: m || T('sixdof.errLoadedTankAirframeUnknown', 'the airframe was not returned') },
                'The airframe could not be derived for the tank geometry loaded on the slosh tab ({reason}). Nothing was flown.') };
        }
        const adlar = Object.keys(blok.tank_geometrileri).map(function (tid) {
            return T('panel.calkanti.tank.' + tid, tid);
        });
        return { arac: v, not: TF('sixdof.seed.bodyLoadedTank', { tanks: adlar.join(', ') },
            'The airframe carries the tank geometry loaded on the slosh tab ({tanks}): its inner diameter and length replace the engine tank; wall and end closures are those the engine publishes.') };
    }
    // V307/AĞIRLIK-MERKEZİ: bu koşuda ağırlık merkezi uçta bileşenlerden mi
    // kurulur? Basit kütle kipi + aracın tank taşıyan türetilmiş gövdesi
    // (gövde alanları elle yazılmamış) + motorun kütle yerleşimi yayımlanmış.
    // Dönüş: yerleşim (uca olduğu gibi gider) ya da null.
    function bilesenYerlesimi() {
        if (massMode === 'component') return null;
        // V307/ONARIM2-UÇUŞ-ARAÇ (M7-CALK-15): bu koşunun gövdesi yüklenen
        // tankla türetildiyse yerleşim de o araçtandır.
        const arac = yuklenenTankAraci || ((window.FlightHandoff && FlightHandoff.vehicleFor)
            ? FlightHandoff.vehicleFor(window.currentResults) : null);
        if (!tankliGovde(arac)) return null;
        if (['sd_body_d', 'sd_body_l', 'sd_nose_l'].some(alanElleYazildi)) return null;
        const y = arac.airframe_resolved.mass_layout;
        return (y && typeof y === 'object') ? y : null;
    }
    // Son koşunun bileşen ağırlık merkezi ve o koşunun kütle/boy girdileri:
    // önizleme ikinci bir hesap yapmaz, girdiler aynıysa koşunun sayısını
    // gösterir; değilse "koşudan sonra" der.
    let sonCgBilesen = null;
    function bilesenCgAnahtari(g) {
        return [num('sd_dry_m'), num('sd_prop_m'), g.body_l, g.nose_l,
                ($('sd_payload_m') || {}).value, ($('sd_payload_x') || {}).value].join('|');
    }
    function currentCg(derived, g) {
        if (massMode === 'component' && derived &&
            isFinite(derived.cgFull) && isFinite(derived.cgEmpty)) {
            return { full: derived.cgFull, empty: derived.cgEmpty, estimated: false };
        }
        if (bilesenYerlesimi()) {
            if (sonCgBilesen && sonCgBilesen.anahtar === bilesenCgAnahtari(g)) {
                return { full: sonCgBilesen.full, empty: sonCgBilesen.empty,
                         estimated: false, components: true };
            }
            return { full: NaN, empty: NaN, estimated: false, components: true,
                     pending: true };
        }
        // Simple mod: backend'in kaba CG tahminini aynala (0.55·L / 0.50·L)
        return { full: CG_FULL_FRACTION * g.body_l,
                 empty: CG_EMPTY_FRACTION * g.body_l, estimated: true };
    }

    function noseTopProfile(type, Ln, R) {
        // Üst profil örnek noktaları [x, y] — y: eksenden yarıçap
        const pts = [];
        const N = 16;
        for (let i = 0; i <= N; i++) {
            const x = Ln * i / N;
            let y;
            if (type === 'conical') {
                y = R * x / Ln;
            } else if (type === 'parabolic') {
                const xi = x / Ln;
                y = R * (2.0 * xi - xi * xi);          // K'=1 tam parabol
            } else {                                   // tangent ogive
                const rho = (R * R + Ln * Ln) / (2.0 * R);
                y = Math.sqrt(Math.max(rho * rho - (Ln - x) * (Ln - x), 0.0)) + R - rho;
            }
            pts.push([x, Math.max(y, 0.0)]);
        }
        return pts;
    }

    // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-3): TEK BÜYÜKLÜK, TEK SAYI. Şema
    // koşudan önce istemci Barrowman önizlemesini ("önizleme" etiketiyle),
    // koşudan sonra — aynı geometri ve kütle girdileri durdukça — 6-DOF
    // koşusunun çözümünü (summary.x_cp, cn_alpha, static_margin_*,
    // x_cg_*) gösterir; rozetteki CP ile şema altındaki CP aynı sayıdır.
    // Girdi değişince anahtar tutmaz, önizlemeye döner.
    let semaSunucu = null;
    function semaAnahtari(g) {
        return JSON.stringify(g) + '|' + bilesenCgAnahtari(g);
    }
    function semaDegerleri(bar, cg, g, srv) {
        const sayiMi = function (v) { return typeof v === 'number' && isFinite(v); };
        const sv = (srv && sayiMi(srv.xCp) && sayiMi(srv.cnAlpha)
                    && sayiMi(srv.smFull) && sayiMi(srv.smEmpty)) ? srv : null;
        if (!sv) {
            return { xCp: bar.xCp, cnAlpha: bar.cnAlpha,
                     smFull: (bar.xCp - cg.full) / g.body_d,
                     smEmpty: (bar.xCp - cg.empty) / g.body_d,
                     cgFull: cg.full, cgEmpty: cg.empty, kosu: false };
        }
        return { xCp: sv.xCp, cnAlpha: sv.cnAlpha, smFull: sv.smFull, smEmpty: sv.smEmpty,
                 cgFull: sayiMi(sv.cgFull) ? sv.cgFull : cg.full,
                 cgEmpty: sayiMi(sv.cgEmpty) ? sv.cgEmpty : cg.empty, kosu: true };
    }

    function drawSchematic(g, cg) {
        const host = $('sd_schematic');
        const band = $('sd_margin');
        if (!host || !band) return;
        const geomOk = isFinite(g.body_d) && g.body_d > 0 &&
            isFinite(g.body_l) && g.body_l > 0 &&
            isFinite(g.nose_l) && g.nose_l > 0 && g.nose_l < g.body_l;
        if (!geomOk) {
            host.innerHTML = '<div style="font-family:var(--hd-mono); font-size:0.8rem; ' +
                'color:' + COLORS.dim + ';">' + T('sixdof.errGeometry',
                'Enter a valid geometry (diameter, total length, nose length) '
                + 'to draw the vehicle.') + '</div>';
            band.innerHTML = '';
            band.style.display = 'none';
            return;
        }

        const bar = computeBarrowman(g);
        const sd = semaDegerleri(bar, cg, g,
            (semaSunucu && semaSunucu.anahtar === semaAnahtari(g)) ? semaSunucu : null);
        if (sd.kosu) {
            cg = Object.assign({}, cg, { full: sd.cgFull, empty: sd.cgEmpty, pending: false });
        }
        const L = g.body_l, R = g.body_d / 2.0;
        const finOk = isFinite(g.fin_span) && g.fin_span > 0 &&
            isFinite(g.fin_root) && g.fin_root > 0 &&
            isFinite(g.fin_tip) && g.fin_tip >= 0;
        const span = finOk ? g.fin_span : 0.0;

        const W = 1000, padX = 42, topPad = 24, labelZone = 26;
        const k = (W - 2 * padX) / L;
        const halfH = Math.max((R + span) * k, 26);
        const cy = topPad + halfH;
        const H = cy + halfH + labelZone;
        const X = function (x) { return padX + x * k; };

        const p = [];
        const bodyStyle = 'fill="currentColor" fill-opacity="0.07" ' +
            'stroke="currentColor" stroke-opacity="0.75" stroke-width="1.5"';

        // Eksen çizgisi
        p.push('<line x1="' + (X(0) - 14) + '" y1="' + cy + '" x2="' + (X(L) + 14) +
            '" y2="' + cy + '" stroke="currentColor" stroke-opacity="0.3" ' +
            'stroke-width="1" stroke-dasharray="6 5"/>');

        // Gövde
        p.push('<rect x="' + X(g.nose_l).toFixed(2) + '" y="' + (cy - R * k).toFixed(2) +
            '" width="' + ((L - g.nose_l) * k).toFixed(2) +
            '" height="' + (2 * R * k).toFixed(2) + '" ' + bodyStyle + '/>');

        // Motor bölgesi vurgusu (arka kısım)
        const xm = L * (1.0 - MOTOR_ZONE_FRACTION);
        p.push('<rect x="' + X(xm).toFixed(2) + '" y="' + (cy - R * k + 1).toFixed(2) +
            '" width="' + ((L - xm) * k).toFixed(2) +
            '" height="' + Math.max(2 * R * k - 2, 2).toFixed(2) +
            '" fill="' + COLORS.orange + '" fill-opacity="0.16"/>');
        // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-15): yazı boyu viewBox biriminde;
        // çizim genişliği/yüksekliği (max-height 260 px) ölçeğinde ekranda
        // ≥ 12 px kalsın diye ölçekten hesaplanır.
        const hostW = host.clientWidth || (host.getBoundingClientRect
            ? host.getBoundingClientRect().width : 0);
        const olcek = hostW > 0 ? Math.min(hostW / W, 260 / H) : 0.5;
        const svgYazi = Math.max(10, 12 / olcek);
        // Yazı gövdenin ALTINDA (eksendeki CG/CP işaretçileri yazının
        // üstüne binmesin; ölçüldü: katı örnekte CP motor bölgesinde).
        p.push('<text x="' + X((xm + L) / 2).toFixed(2) + '" y="' + (cy + R * k + svgYazi * 1.05).toFixed(2) +
            '" text-anchor="middle" font-size="' + svgYazi.toFixed(1) + '" font-family="var(--hd-mono, monospace)" ' +
            'fill="' + COLORS.orange + '" fill-opacity="0.9">MOTOR</text>');

        // Burun (tipe göre profil)
        const prof = noseTopProfile(g.nose_type, g.nose_l, R);
        let dPath = 'M ' + X(0).toFixed(2) + ' ' + cy.toFixed(2);
        for (let i = 1; i < prof.length; i++) {
            dPath += ' L ' + X(prof[i][0]).toFixed(2) + ' ' +
                (cy - prof[i][1] * k).toFixed(2);
        }
        for (let i = prof.length - 1; i >= 1; i--) {
            dPath += ' L ' + X(prof[i][0]).toFixed(2) + ' ' +
                (cy + prof[i][1] * k).toFixed(2);
        }
        dPath += ' Z';
        p.push('<path d="' + dPath + '" ' + bodyStyle + '/>');

        // Kanat trapezleri (üst + alt yan görünüş)
        if (finOk) {
            const xf = (isFinite(g.fin_position) && g.fin_position >= 0)
                ? g.fin_position : (L - g.fin_root);
            const sweep = isFinite(g.fin_sweep) ? g.fin_sweep : 0.0;
            const finStyle = 'fill="currentColor" fill-opacity="0.13" ' +
                'stroke="currentColor" stroke-opacity="0.75" stroke-width="1.5"';
            const finPts = function (sign) {
                const yRoot = cy + sign * R * k;
                const yTip = cy + sign * (R + g.fin_span) * k;
                return [
                    X(xf).toFixed(2) + ',' + yRoot.toFixed(2),
                    X(xf + sweep).toFixed(2) + ',' + yTip.toFixed(2),
                    X(xf + sweep + g.fin_tip).toFixed(2) + ',' + yTip.toFixed(2),
                    X(xf + g.fin_root).toFixed(2) + ',' + yRoot.toFixed(2),
                ].join(' ');
            };
            p.push('<polygon points="' + finPts(-1) + '" ' + finStyle + '/>');
            p.push('<polygon points="' + finPts(1) + '" ' + finStyle + '/>');
        }

        // CG (dolu: dolu daire; boş: içi boş daire) ve CP (elmas)
        if (isFinite(cg.full)) {
            p.push('<circle cx="' + X(cg.full).toFixed(2) + '" cy="' + cy.toFixed(2) +
                '" r="7" fill="' + COLORS.blue + '"/>');
        }
        if (isFinite(cg.empty)) {
            p.push('<circle cx="' + X(cg.empty).toFixed(2) + '" cy="' + cy.toFixed(2) +
                '" r="7" fill="none" stroke="' + COLORS.blue + '" stroke-width="2"/>');
        }
        if (isFinite(sd.xCp)) {
            const cx = X(sd.xCp);
            p.push('<path d="M ' + cx.toFixed(2) + ' ' + (cy - 9).toFixed(2) +
                ' L ' + (cx + 7).toFixed(2) + ' ' + cy.toFixed(2) +
                ' L ' + cx.toFixed(2) + ' ' + (cy + 9).toFixed(2) +
                ' L ' + (cx - 7).toFixed(2) + ' ' + cy.toFixed(2) +
                ' Z" fill="' + COLORS.red + '"/>');
        }

        // Statik marj etiketi (kalibre) — şemanın sol üstünde
        const smFull = sd.smFull;
        const smEmpty = sd.smEmpty;
        // V306/UÇUŞ-2 (M-KATI-25): önizleme bandı hüküm rozetiyle AYNI kural
        // (kararsızlık en küçük marjdan, aşırı kararlılık en büyük marjdan).
        const bd = marginBandPair(smFull, smEmpty);
        // V307/UÇUŞ-GÖVDE: kanat ölçüleri kanat kuralını bekliyorsa (boş)
        // kanatsız gövdenin marjı HÜKÜM gibi basılmaz; kanat uçuşta kurulur.
        const kuralBekliyor = !sd.kosu && typeof kanatKuraliAcik === 'function'
            && kanatKuraliAcik() && !finOk;
        // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-15): marj etiketi SVG'nin içinde
        // viewBox (1000 birim) ölçeğiyle ~6–7 px'e küçülüyordu (1440 px'te
        // ölçüldü); artık şemanın üstünde HTML satırı (0,8 rem ≥ 12 px).
        const smEtiket = (!kuralBekliyor && !cg.pending)
            ? '<div style="font-family:var(--hd-mono); font-size:0.8rem; color:' + bd.color
                + '; margin:0 0 2px 0;">SM ' + fmt(smFull, 2) + ' / ' + fmt(smEmpty, 2)
                + ' cal &mdash; ' + bd.label + '</div>'
            : '';

        host.innerHTML = smEtiket +
            '<svg viewBox="0 0 ' + W + ' ' + H.toFixed(0) + '" width="100%" ' +
            'style="display:block; max-height:260px;" role="img" ' +
            'aria-label="' + T('sixdof.diagramAria',
                'Rocket side view with CG and CP markers') + '">' +
            p.join('') + '</svg>' +
            '<div style="display:flex; flex-wrap:wrap; gap:14px; ' +
                'font-family:var(--hd-mono); font-size:0.75rem; margin-top:4px;">' +
            '<span style="color:' + COLORS.blue + ';">&#9679; '
                + T('sixdof.cgFull', 'CG full') + ' ' +
                (cg.pending ? '—' : fmt(cg.full, 3) + ' m') + (cg.estimated ? ' (' + T('sixdof.est', 'est.') + ')' : '') + '</span>' +
            '<span style="color:' + COLORS.blue + ';">&#9675; '
                + T('sixdof.cgEmpty', 'CG empty') + ' ' +
                (cg.pending ? '—' : fmt(cg.empty, 3) + ' m') + (cg.estimated ? ' (' + T('sixdof.est', 'est.') + ')' : '') + '</span>' +
            '<span style="color:' + COLORS.red + ';">&#9670; CP ' +
                fmt(sd.xCp, 3) + ' m</span>' +
            '<span style="color:' + COLORS.dim + ';">CN&#945; ' +
                fmt(sd.cnAlpha, 2) + ' /rad</span>' +
            '<span style="color:' + COLORS.dim + ';">(' + (sd.kosu
                ? T('sixdof.schemaFromRun', 'values of the 6-DOF run')
                : T('sixdof.schemaPreview', 'preview, client-side Barrowman; the run gives the solved values')) + ')</span>' +
            '</div>';

        band.style.display = 'block';
        if (cg.pending && !kuralBekliyor) {
            band.innerHTML =
                '<span style="border:1px solid ' + COLORS.dim + '; color:' + COLORS.dim +
                '; border-radius:6px; padding:4px 10px; font-family:var(--hd-mono); ' +
                'font-size:0.78rem; display:inline-block;">' +
                escapeHtml(T('sixdof.cgComponentsPending',
                    'Centre of gravity from components (declared placement): the run builds it from the engine mass items and the airframe stack; the static margin is shown after the run.')) +
                '</span>';
            return;
        }
        if (kuralBekliyor) {
            band.innerHTML =
                '<span style="border:1px solid ' + COLORS.dim + '; color:' + COLORS.dim +
                '; border-radius:6px; padding:4px 10px; font-family:var(--hd-mono); ' +
                'font-size:0.78rem; display:inline-block;">' +
                escapeHtml(T('sixdof.seed.finRulePending',
                    'Fin fields are empty: the flight sizes the fins with the fin rule (static margin target). The static margin is shown after the run. Type a fin value to fix it yourself.')) +
                '</span>';
            return;
        }
        band.innerHTML =
            '<span style="border:1px solid ' + bd.color + '; color:' + bd.color +
            '; border-radius:6px; padding:4px 10px; font-family:var(--hd-mono); ' +
            'font-size:0.78rem; display:inline-block;">' +
            TF('sixdof.staticMargin', { full: fmt(smFull, 2), empty: fmt(smEmpty, 2) },
               'Static margin {full} cal (full) / {empty} cal (empty)') + ' — ' + bd.label +
            (cg.estimated
                ? ' | ' + T('sixdof.cgEstimated',
                    'CG estimated (0.55 L / 0.50 L) — switch to Component mode '
                    + 'for a mass-based CG')
                : '') +
            (cg.components
                ? ' | ' + T('sixdof.cgComponents', 'CG from components (declared placement)')
                : '') +
            '</span>';
    }

    function updateLive() {
        let derived = null;
        if (massMode === 'component') {
            const comps = readComponents();
            derived = deriveMassProps(comps);
            const dEl = $('sd_dry_m'), pEl = $('sd_prop_m');
            if (dEl && isFinite(derived.dry)) dEl.value = derived.dry.toFixed(3);
            if (pEl && isFinite(derived.prop)) pEl.value = derived.prop.toFixed(3);
            const sum = $('sd_comp_summary');
            if (sum) {
                sum.textContent = TF('sixdof.derivedSummary',
                    { dry: fmt(derived.dry, 3), prop: fmt(derived.prop, 3),
                      cgFull: fmt(derived.cgFull, 3), cgEmpty: fmt(derived.cgEmpty, 3) },
                    'Derived: dry {dry} kg | propellant {prop} kg | CG full {cgFull} m '
                    + '| CG empty {cgEmpty} m (from nose tip)');
            }
        }
        const useCurveEl = $('sd_use_curve');
        // İçe aktarılmış motor eğrisi seçili ve yüklüyse formdaki
        // thrust/burn alanları zorunlu değildir (eğri dosyadan gelir)
        const srcEl = $('sd_thrust_src');
        const importedReady = !!(srcEl && srcEl.value === 'imported'
            && importedMotors.length);
        const requireThrustForm = !importedReady &&
            !(cfg.thrustProvider && (!useCurveEl || useCurveEl.checked));
        validateAll(requireThrustForm);
        const g = readGeometry();
        drawSchematic(g, currentCg(derived, g));
    }

    // ------------------------------------------------------------------
    // Mod geçişi (Simple / Component) — localStorage ile hatırlanır
    // ------------------------------------------------------------------

    // Bileşen kipi kuru ve itici kütle kutularına kendi toplamını yazar
    // (updateLive). Basit kipe dönünce kutular girişten önceki değerlerini
    // geri alır; yoksa toplam (yük ve kalan itici dahil) kuru kütle sanılıp
    // yük ikinci kez eklenirdi (ölçüldü: örnek hibrit 57,9 -> 64,6 kg).
    // Yeni uçuş ekranı (ucus/kose.js kutleKipi) tabloda yapılan değişikliği
    // de taşımak için dönüşü kendisi yazar: toplamdan yük ve kalan itici
    // düşülür. İkisi birlikte yükü iki kez düşürürdü.
    let basitKipKutulari = null;

    function setMode(mode, persist) {
        const oncekiKip = massMode;
        massMode = mode === 'component' ? 'component' : 'simple';
        if (oncekiKip !== massMode) {
            const kutular = ['sd_dry_m', 'sd_prop_m'].map($).filter(Boolean);
            if (massMode === 'component') {
                basitKipKutulari = kutular.map(function (el) { return [el, el.value]; });
            } else if (basitKipKutulari && !cfg.hostWritesTotals) {
                basitKipKutulari.forEach(function (c) { c[0].value = c[1]; });
                basitKipKutulari = null;
            }
        }
        // M7-UCUS-18: Basit kipten bileşen kipine geçişte tablo motordan
        // (düzenlenmediyse); Kuru Kütle / Faydalı Yük alanları o an Basit
        // kipin değerleridir.
        if (massMode === 'component' && oncekiKip !== 'component') bilesenTablosunuTohumla();
        const wrap = $('sd_comp_wrap');
        if (wrap) wrap.style.display = massMode === 'component' ? 'block' : 'none';
        ['sd_dry_m', 'sd_prop_m', 'sd_payload_m', 'sd_payload_x'].forEach(function (id) {
            const el = $(id);
            if (!el) return;
            el.readOnly = massMode === 'component';
            el.style.opacity = massMode === 'component' ? '0.65' : '';
        });
        const radios = document.querySelectorAll('input[name="sd_mass_mode"]');
        for (let i = 0; i < radios.length; i++) {
            radios[i].checked = radios[i].value === massMode;
        }
        if (persist) {
            try { localStorage.setItem(MODE_KEY, massMode); } catch (e) { /* gizli mod */ }
        }
        updateLive();
        yukKoprusunuGuncelle();
    }

    // V307/FS-YÜK — Fırlatma Sahası oturum aracının faydalı yükü: bu panelin
    // iki alanı (bileşen kipinde kullanılmaz → yok). Köprü (flight_handoff.js)
    // son hesabın kaydına koyar; alan değişince kayıt güncellenir. Sayı
    // olmayan alan null gider (sayfa ikisinin birlikte olmasını denetler).
    // V307/ONARIM-UÇUŞ (M7-FS-14): kayıt aracın 6-DOF Cd₀'ını ve ortamını da
    // taşır (`sixdof_setup`; kayıtlı projede uçtaki
    // flight_vehicle.project_sixdof_setup ile aynı adlar). Yük yoksa da blok
    // gider: yük alanları null kalır (Fırlatma Sahası onları boş bırakır).
    // V307/ONARIM2-UÇUŞ-ARAÇ (M7-UCUS-7): Faydalı Yük Kütlesi alanı 0 mı
    // (0 kg = faydalı yük yok; konum gerekmez, kalem gönderilmez).
    function faydaliYukSifir(el) {
        const h = el ? String(el.value).trim() : '';
        return h !== '' && Number(h) === 0;
    }
    function payloadForFlight() {
        const kurulum = kurulumForFlight();
        const yuksuz = function () {
            return kurulum ? { payload_mass_kg: null, payload_station_m: null,
                               source: 'session', sixdof_setup: kurulum } : null;
        };
        if (massMode === 'component') return yuksuz();
        const ym = $('sd_payload_m'), yx = $('sd_payload_x');
        if (!ym || !yx) return yuksuz();
        const hm = String(ym.value).trim(), hx = String(yx.value).trim();
        if (hm === '' && hx === '') return yuksuz();
        const m = parseFloat(hm), x = parseFloat(hx);
        const out = { payload_mass_kg: (hm !== '' && isFinite(m)) ? m : null,
                      payload_station_m: (hx !== '' && isFinite(x)) ? x : null,
                      source: 'session' };
        if (kurulum) out.sixdof_setup = kurulum;
        return out;
    }
    const KURULUM_ALANLARI = { sd_cd0: 'cd0', sd_wind: 'wind_speed',
        sd_wind_dir: 'wind_direction_deg', sd_elev: 'launch_elevation_deg',
        sd_azimuth: 'launch_azimuth_deg', sd_rail: 'rail_length_m' };
    function kurulumForFlight() {
        const out = { source: 'session' };
        let bulundu = false;
        Object.keys(KURULUM_ALANLARI).forEach(function (id) {
            const e = $(id);
            const ham = e ? String(e.value).trim() : '';
            const v = parseFloat(ham);
            out[KURULUM_ALANLARI[id]] = (ham !== '' && isFinite(v)) ? v : null;
            if (out[KURULUM_ALANLARI[id]] !== null) bulundu = true;
        });
        return bulundu ? out : null;
    }
    function yukKoprusunuGuncelle() {
        try {
            if (window.FlightHandoff && typeof window.FlightHandoff.syncPayload === 'function') {
                window.FlightHandoff.syncPayload();
            }
        } catch (e) { /* köprü yoksa Fırlatma Sahası alanı boş kalır */ }
    }

    // ------------------------------------------------------------------
    // Çalıştırma
    // ------------------------------------------------------------------

    async function run() {
        const status = $('sd_status');
        const badges = $('sd_badges');
        const runBtn = $('sd_run');
        // V306/UÇUŞ-2: koşunun ait olduğu motor hesabı (başlangıç anında).
        const kosuSonucu = window.currentResults || null;

        // İtki kaynağı önceliği: içe aktarılmış motor dosyası (seçiliyse) →
        // sayfa sağlayıcısı (transient/solid eğrisi) → form değerleri
        const srcEl = $('sd_thrust_src');
        const wantImported = !!(srcEl && srcEl.value === 'imported');
        let importedCurve = null;
        if (wantImported) {
            const im = importedMotors[importedIdx] || importedMotors[0];
            if (!im) {
                status.textContent = T('sixdof.noMotorLoaded',
                    'Choose a motor file (.eng/.rse) first.');
                return;
            }
            importedCurve = { time: im.time, thrust: im.thrust };
        }
        const useCurveEl = $('sd_use_curve');
        // V306/UÇUŞ-2 (M-HIBRIT-1/-17) — İTKİ KAYNAĞI AÇIKÇA SEÇİLİR. Eskiden
        // hibrit sağlayıcı Zaman Çözümlü paneli koşulmuşsa (hangi motor için
        // olursa olsun) onun eğrisini ÖNCELİKLE uçuruyordu: aynı girdiyle iki
        // apoje, yeni motorun kütlesiyle eski motorun itkisi. Şimdi varsayılan
        // motorun yayımladığı uçuş itkisidir (flight_vehicle.
        // motor_flight_thrust, araç üzerinden); Zaman Çözümlü eğrisi yalnız
        // 'transient' seçiliyse ve AYNI motor koşusuna aitse uçar.
        const wantTransient = !!(srcEl && srcEl.value === 'transient');
        let ucusAraci = null;
        if (!importedCurve && window.FlightHandoff && FlightHandoff.vehicleReady
                && window.currentResults) {
            try { ucusAraci = await FlightHandoff.vehicleReady(window.currentResults); }
            catch (e) { ucusAraci = null; }
        }
        let provided = null;
        if (wantTransient) {
            try { provided = cfg.transientProvider ? cfg.transientProvider() : null; }
            catch (e) { provided = null; }
            if (!provided) {
                status.textContent = T('sixdof.transientNotForRun',
                    'The Time-Resolved panel has no result for this engine calculation: run it after '
                    + 'the calculation, or choose another thrust source.');
                return;
            }
        } else if (!importedCurve && cfg.thrustProvider
            && (!useCurveEl || useCurveEl.checked)) {
            try { provided = cfg.thrustProvider(); } catch (e) { provided = null; }
        }
        // V306/UÇUŞ-3 — SAYFA MOTORU UÇAMIYORSA KOŞU YOK, NEDENİ YAZILIR.
        // (a) Sayfa sağlayıcısı adlı ret döndürdüyse (sıvıda 6-DOF iticisi
        //     motorun taşıdığından fazla: yanma süresi motorunkini aşardı —
        //     M-SIVI-26, "yanma süresi 1 024 503 s");
        // (b) bu hesabın aracı motor kütlesi yayımlanmadığı için kurulmadıysa
        //     (SIVI-SOĞUTMA devri) sayfa motoru uçurulmaz; eski ya da yedek
        //     bir kütleyle koşu yapılmaz.
        if (provided && provided.reject) {
            status.textContent = String(provided.reject);
            return;
        }
        const sayfaMotoruIstendi = !importedCurve && (wantTransient
            || (cfg.thrustProvider && (!useCurveEl || useCurveEl.checked)));
        const ucusReddi = (sayfaMotoruIstendi && window.FlightHandoff
                && FlightHandoff.vehicleRefusalText)
            ? FlightHandoff.vehicleRefusalText(window.currentResults) : null;
        if (ucusReddi) {
            status.textContent = ucusReddi;
            return;
        }
        const hasCurve = !!(importedCurve || (provided && provided.thrust_curve &&
            provided.thrust_curve.time && provided.thrust_curve.time.length > 3));
        const hasConst = !!(!hasCurve && provided && provided.thrust && provided.burn_time);

        // V301/H-PANEL (NK-14): sayfa hesabı kullanılıyorsa form o motoru
        // GÖSTERİR — itki/süre/itici kütlesi alanları koşunun gerçekten
        // kullandığı sayılarla tohumlanır (eskiden 1200 N / 6 s / 4 kg
        // varsayılanları görünürken 10 s'lik hesaplanan eğri uçuyordu ve
        // itici kütlesi formdaki 4 kg kalıyordu).
        const sayfaMotoru = !!(provided && !importedCurve && (hasCurve || hasConst));
        const sayfaMotoruHesabi = sayfaMotoru;
        if (sayfaMotoru) sayfaMotoruTohumla(provided);
        itkiAlanlariniKilitle(sayfaMotoru);
        kuruKutleKalemi();

        // V307/ONARIM2-UÇUŞ-ARAÇ (M7-CALK-15) — YÜKLENEN TANK GÖVDEYE GİRER.
        // ÖLÇÜLDÜ (mühendis turu): Çalkantı sekmesinde motorunkinden farklı
        // ölçüde yüklenen oksitleyici tankı, gövde motorun tankından
        // türetildiği için (Ø0,480 m) sığmıyor ve 6-DOF'tan düşüyordu. Gövde
        // alanları türetilmiş gövdedense (elle yazılmadıysa) gövde ve kütle
        // yerleşimi yüklenen tankla yeniden türetilir: aynı kural
        // (flight_vehicle.vehicle_with_loaded_tanks), alanlar uçan gövdeyi
        // gösterir. Elle yazılan gövdeye sığmayan yüklenen tankı uç adıyla
        // reddeder.
        const oncekiYukluTank = !!(govdeNotu && govdeNotu.yukluTank);
        yuklenenTankAraci = null;
        if (sayfaMotoru) {
            const yt = await yuklenenTankliAraci(kosuSonucu);
            if (yt && yt.ret) { status.textContent = yt.ret; return; }
            if (yt && yt.arac) {
                yuklenenTankAraci = yt.arac;
                tankliGovdeyiKur(tankliGovde(yt.arac));
                govdeNotu.yukluTank = yt.not;
                govdeNotunuYaz();
            } else if (oncekiYukluTank && window.FlightHandoff && FlightHandoff.vehicleFor) {
                // Yüklenen geometri kaldırıldı: gövde yeniden motorun
                // tankından türer (önceki koşunun gövdesi kalmaz).
                const mg = tankliGovde(FlightHandoff.vehicleFor(kosuSonucu));
                if (mg) tankliGovdeyiKur(mg);
            }
        }

        // M7-UCUS-18: bileşen kipinde tablo boşsa (kip motor hesabından önce
        // seçilmişti) ve elle düzenlenmediyse bu koşunun aracından tohumlanır.
        // Kuru Kütle alanı bu kipte tablonun toplamıdır: gövde satırı yalnız
        // Basit kipten geçişte (setMode) alanın kendi değerinden kurulur.
        if (massMode === 'component' && sayfaMotoru && !readComponents().length) {
            bilesenTablosunuTohumla();
            updateLive();
        }

        // Doğrulama: geçersiz girdiyle Run yok
        const check = validateAll(!hasCurve && !hasConst);
        if (!check.ok) {
            status.textContent = T('sixdof.fixInputs',
                'Error: fix the highlighted inputs before running.');
            return;
        }

        runBtn.disabled = true;
        badges.innerHTML = '';
        status.textContent = T('sixdof.integrating', 'Integrating 6-DOF flight…');

        let g = readGeometry();
        const payload = {
            body_diameter: g.body_d,
            body_length: g.body_l,
            nose_length: g.nose_l,
            nose_type: g.nose_type,
            fin_count: g.fin_count,
            fin_root_chord: g.fin_root,
            fin_tip_chord: g.fin_tip,
            fin_span: g.fin_span,
            fin_sweep: g.fin_sweep,
            fin_position: g.fin_position,
            cd0: num('sd_cd0'),
            wind_speed: num('sd_wind'),
            wind_direction_deg: num('sd_wind_dir'),
            launch_elevation_deg: num('sd_elev'),
            launch_azimuth_deg: num('sd_azimuth'),
            rail_length: num('sd_rail'),
        };

        // V307/UÇUŞ-GÖVDE — KANAT KURALI. Türetilmiş (tank taşıyan) gövdede
        // kullanıcının yazmadığı kanat alanı gönderilmez; uç onu Fırlatma
        // Sahası'yla AYNI kuraldan kurar (planform gövde çapıyla ölçeklenir,
        // açıklık statik marj hedefinden) ve yanıtın fin_geometry bloğunda
        // değeri ve kaynağıyla döndürür. Kuraldan dolan alan (finRule damgası)
        // her koşuda yeniden kurulur: gövde değişince kanat bayat kalmaz.
        if (kanatKuraliAcik()) {
            let kuralAlani = false;
            const kuralAlanlari = kanatKuraliAlanlari();
            Object.keys(kuralAlanlari).forEach(function (id) {
                const el = $(id);
                const kuraldan = !el || String(el.value).trim() === ''
                    || (el.dataset && el.dataset.finRule === 'true'
                        && el.dataset.userOverride !== 'true');
                if (!kuraldan) return;
                delete payload[kuralAlanlari[id]];
                if (id !== 'sd_fin_pos') kuralAlani = true;
            });
            if (kuralAlani) payload.fin_geometry_rule = 'static_margin';
        }

        if (massMode === 'component') {
            // Tablo türetimi: toplamlar + CG'ler mevcut backend anahtarlarıyla
            const comps = readComponents();
            const mp = deriveMassProps(comps);
            payload.dry_mass = mp.dry;
            payload.propellant_mass = mp.prop;
            payload.x_cg_full = mp.cgFull;
            payload.x_cg_empty = mp.cgEmpty;
            // İleriye dönük: bileşen listesi (atalet modeli için; backend
            // şimdilik yoksayabilir — six_dof_trajectory.py destekliyor)
            payload.components = comps
                .filter(function (c) {
                    return isFinite(c.mass) && c.mass > 0 &&
                        isFinite(c.x) && c.x >= 0;
                })
                .map(function (c) {
                    return { mass: c.mass, x: c.x, propellant: c.propellant };
                });
        } else {
            payload.dry_mass = num('sd_dry_m');
            payload.propellant_mass = num('sd_prop_m');
            // V306/UÇUŞ-2 (M-HIBRIT-1 Ek): boşalma eğrisi uçuyorsa tankta
            // kalan itici araçla birlikte uçar — kuru kütleye eklenir (İtici
            // alanı o eğrinin harcadığı kütleyle tohumlanmıştır).
            const kalan = provided && Number(provided.propellant_residual_kg);
            if (sayfaMotoruHesabi && isFinite(kalan) && kalan > 0 && isFinite(payload.dry_mass)) {
                payload.dry_mass = payload.dry_mass + kalan;
            }
            // V307/AĞIRLIK-MERKEZİ: türetilmiş gövdede ağırlık merkezi uçta
            // bileşenlerden kurulur (flight_vehicle.component_cg, TEK tanım);
            // panel yalnız aracın kütle yerleşimini taşır, hesap yapmaz.
            const yerlesim = sayfaMotoruHesabi ? bilesenYerlesimi() : null;
            if (yerlesim) payload.mass_layout = yerlesim;
            // V307/AĞIRLIK-MERKEZİ-2: faydalı yük kuru kütlenin parçasıdır
            // (kuru kütleye eklenir); konumunu uç bileşen ağırlık merkezine
            // koyar. Yerleşim yoksa uç adıyla reddeder (sessizce düşülmez).
            const yukM = $('sd_payload_m'), yukX = $('sd_payload_x');
            // M7-UCUS-7: 0 kg faydalı yük kalemi yoktur (gönderilmez).
            if (yukM && yukX && !faydaliYukSifir(yukM) && String(yukM.value).trim() !== ''
                    && String(yukX.value).trim() !== '') {
                payload.payload_mass = num('sd_payload_m');
                payload.payload_station = num('sd_payload_x');
                payload.dry_mass = payload.dry_mass + payload.payload_mass;
            }
        }

        if (importedCurve) {
            payload.thrust_curve = importedCurve;
        } else if (hasCurve) {
            payload.thrust_curve = provided.thrust_curve;
        } else if (hasConst) {
            payload.thrust = provided.thrust;
            payload.burn_time = provided.burn_time;
        } else {
            payload.thrust = num('sd_thrust');
            payload.burn_time = num('sd_burn');
        }

        // V306/UÇUŞ-2 (M-SIVI-18, M-HIBRIT-34) — İTKİNİN İRTİFA DÜZELTMESİ.
        // Sayfanın motoru uçuyorsa (motorun eğrisi / Zaman Çözümlü) itki
        // F(h) = F_ref + (p_ref − p_a(h))·A_e ile düzeltilir; A_e ve p_ref
        // aynı hesabın aracından (Yörünge paneliyle AYNI kaynak). Motor
        // dosyası ya da elle girilen itkide A_e bilinmez: uç bunu
        // `thrust_altitude_compensation.modelled = false` diye söyler ve
        // rozet ekrana basar.
        const ucusItkisi = ucusAraci && ucusAraci.flight_thrust;
        if (sayfaMotoru && ucusItkisi && Number(ucusItkisi.nozzle_exit_area_m2) > 0) {
            payload.nozzle_exit_area = Number(ucusItkisi.nozzle_exit_area_m2);
            if (Number(ucusItkisi.thrust_reference_pressure_pa) > 0) {
                payload.thrust_reference_pressure = Number(ucusItkisi.thrust_reference_pressure_pa);
            }
            // 3.1.0 (Z4/K1): nozulu yerde ayrılan motorda aracın eğrisi akış
            // verisini taşır; yalnız uçan eğri o eğriyse eklenir (Zaman
            // Çözümlü ya da başka bir eğriye başka motorun akışı konmaz).
            const aracEgrisi = ucusItkisi.thrust_curve || {};
            const ucanEgri = payload.thrust_curve;
            if (aracEgrisi.nozzle_flow && ucanEgri && !ucanEgri.nozzle_flow
                    && Array.isArray(ucanEgri.time)
                    && ucanEgri.time.length === aracEgrisi.time.length
                    && ucanEgri.time[ucanEgri.time.length - 1]
                        === aracEgrisi.time[aracEgrisi.time.length - 1]) {
                payload.thrust_curve = Object.assign({}, ucanEgri,
                    { nozzle_flow: aracEgrisi.nozzle_flow });
            }
        }

        // V301/UÇUŞ NK-47 — GÖVDE ⟷ MOTOR HÜKMÜ TEK YERDE. Sayfanın motoru
        // uçuyorsa motorun dış zarfı (aynı hesabın FlightHandoff aracı:
        // flight_vehicle.normalize'ın engine_od_m / engine_length_m'i)
        // gönderilir; "bu gövde bu motoru taşıyamaz" hükmünü 6-DOF ucu
        // Fırlatma Sahası'yla AYNI işlevle verir. İçe aktarılan motor ya da
        // elle girilen itki kipinde sayfa motoru uçmadığı için zarf gitmez.
        if (sayfaMotoru && window.FlightHandoff && FlightHandoff.vehicleFor) {
            const ucanArac = FlightHandoff.vehicleFor(window.currentResults);
            if (ucanArac) {
                const zarfCap = Number(ucanArac.engine_od_m);
                const zarfBoy = Number(ucanArac.engine_length_m);
                if (ucanArac.engine_od_m != null && isFinite(zarfCap) && zarfCap > 0) {
                    payload.engine_od_m = zarfCap;
                }
                if (ucanArac.engine_length_m != null && isFinite(zarfBoy) && zarfBoy > 0) {
                    payload.engine_length_m = zarfBoy;
                }
                // V306/UÇUŞ NR-12: motor kasası dışındaki itici tank hacmi —
                // "itici gövdeye sığıyor mu" hükmü uçta TEK işlevle verilir.
                const tankHacmi = Number(ucanArac.propellant_volume_m3);
                if (ucanArac.propellant_volume_m3 != null && isFinite(tankHacmi) && tankHacmi > 0) {
                    payload.propellant_volume_m3 = tankHacmi;
                }
            }
        }

        // 3.0.7 (V307/ÇALKANTI-ARAYÜZ, K5 B): sayfanın motoru uçuyor ve tank
        // yeri girildiyse çalkantı bloğu (calkanti_panel.js); yoksa gövde
        // bugünküyle aynı.
        if (sayfaMotoru && window.HRMACalkanti) {
            const calkanti = window.HRMACalkanti.sixdofBlok();
            if (calkanti) payload.calkanti = calkanti;
        }

        try {
            const resp = await fetch('/api/six-dof-analysis', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();
            if (!resp.ok || data.status !== 'success') {
                // NK-47: ucun adlı reddinin CÜMLESİ de basılır (yalnız kod
                // değil); sunucu cümlesi etkin dile serverText ile çevrilir.
                // V306/UÇUŞ-2 (ORTAK dil kuralı): cümle varsa ekranda YALNIZ
                // cümle — ham makine kodu ('airframe_cannot_carry_engine')
                // kullanıcıya basılmaz (ölçüldü 3 Kas, katı sayfası varsayılan
                // gövdesi). Kod API yanıtında kalır.
                const I = window.I18N;
                // V307/ONARIM2-UÇUŞ-ARAÇ (M7-UCUS-18): tank sıvısı araçtan
                // ağır — iç alan yolu yok; tank adı ve virgüllü sayılar.
                const sk = (data && data.error === 'slosh_coupling_rejected'
                        && Array.isArray(data.invalid_fields)) ? data.invalid_fields[0] : null;
                if (sk && sk.reason === 'KUTLE_TUTARSIZ' && typeof sk.tank_kg === 'number'
                        && typeof sk.vehicle_kg === 'number') {
                    throw new Error(TF('sixdof.errSloshTankMass', {
                        tank: T('panel.calkanti.tank.' + sk.tank_id, String(sk.tank_id)),
                        m: sayiEkran(sk.tank_kg, 3), M: sayiEkran(sk.vehicle_kg, 3) },
                        'The liquid in the {tank} ({m} kg) must be lighter than the whole vehicle ({M} kg: dry mass + propellant). In component mode the table must hold every mass of the vehicle, the engine and its propellant included. Nothing was flown.'));
                }
                // V307/ONARIM2-UÇUŞ-ARAÇ (M7-CALK-15): yüklenen tank bu
                // gövdeye sığmıyor — tank adı ve nedeni sözlükten.
                if (data && data.error === 'loaded_tank_does_not_fit_airframe'
                        && Array.isArray(data.invalid_fields) && data.invalid_fields.length) {
                    const SIGMAMA = {
                        TANK_GOVDEDEN_GENIS: T('sixdof.errLoadedTankFit.TANK_GOVDEDEN_GENIS',
                            'its outer diameter (inner diameter + 2 × the wall the engine publishes) is larger than the body diameter'),
                        TANK_BURUN_ICINDE: T('sixdof.errLoadedTankFit.TANK_BURUN_ICINDE',
                            'its top reaches into the nose cone'),
                        TANK_ARAC_DISI: T('sixdof.errLoadedTankFit.TANK_ARAC_DISI',
                            'it lies outside the body length'),
                        TANKLAR_CAKISIYOR: T('sixdof.errLoadedTankFit.TANKLAR_CAKISIYOR',
                            'it overlaps another tank along the vehicle axis') };
                    throw new Error(data.invalid_fields.map(function (f) {
                        return TF('sixdof.errLoadedTankFit', {
                            tank: T('panel.calkanti.tank.' + f.tank_id, String(f.tank_id)),
                            reason: SIGMAMA[f.reason] || String(f.reason) },
                            'The {tank} geometry you loaded on the slosh tab does not fit this airframe: {reason}. Enlarge the airframe you typed or clear its fields (the panel then derives it for the loaded tank). Nothing was flown.');
                    }).join(' '));
                }
                const ileti = (typeof data.message === 'string' && data.message)
                    ? ((I && typeof I.serverText === 'function')
                        ? I.serverText(data.message) : data.message)
                    : (data.error || ((window.HRMAReject && window.HRMAReject.yedek) ? window.HRMAReject.yedek(resp.status) : ('HTTP ' + resp.status)));
                throw new Error(ileti);
            }
            // V306/UÇUŞ-2: motor dosyası kipinde rozet "MOTOR DOSYASI" der.
            let dosyaImpulsu = null;
            if (importedCurve && Array.isArray(importedCurve.time)) {
                dosyaImpulsu = 0;
                for (let i = 1; i < importedCurve.time.length; i++) {
                    dosyaImpulsu += 0.5 * (importedCurve.thrust[i] + importedCurve.thrust[i - 1])
                        * (importedCurve.time[i] - importedCurve.time[i - 1]);
                }
            }
            // V306/UÇUŞ-2: rozetin impulsu UÇAN impulstur — çözücüye giden
            // gövdeden, çözücünün okuduğu kuralla (ucanImpuls).
            const ucan = ucanImpuls(payload);
            lastRenderSonuc = kosuSonucu;
            render(data, !!payload.thrust_curve,
                   sayfaMotoru ? Object.assign({}, provided, ucan)
                       : (importedCurve ? Object.assign({ curve_source: 'imported',
                                                          total_impulse_ns: dosyaImpulsu }, ucan)
                                        : null),
                   payload.dry_mass);
            // V307/AĞIRLIK-MERKEZİ: önizleme şeması bu koşunun bileşen
            // ağırlık merkezini gösterir (girdiler değişene kadar).
            const sbCg = data.stability_basis || {};
            const smCg = data.summary || {};
            sonCgBilesen = (payload.mass_layout && sbCg.x_cg_source === 'components'
                    && Number.isFinite(smCg.x_cg_full) && Number.isFinite(smCg.x_cg_empty))
                ? { full: smCg.x_cg_full, empty: smCg.x_cg_empty,
                    anahtar: bilesenCgAnahtari(readGeometry()) }
                : null;
            updateLive();
            if (window.HRMACalkanti) window.HRMACalkanti.sixdofCiz(data);
            // V307/UÇUŞ-GÖVDE: kanat kuralının kurduğu ölçüler forma yazılır
            // (yanıttan; şema ve statik marj bandı uçan aracı gösterir).
            if (kanatAlanlariniKuraldanYaz(data.fin_geometry)) {
                g = readGeometry();
                // ONARIM2-UÇUŞ-PANEL (M7-UCUS-3): kuralın kanatları forma
                // yazılınca şema anahtarı uçan aracın geometrisine taşınır.
                if (semaSunucu) semaSunucu.anahtar = semaAnahtari(g);
                updateLive();
                // Tutarlılık bekçisi uçan aracın KESİN kanat ölçüleriyle
                // karşılaştırır: form alanı 1 mm'ye yuvarlıdır ve o fark
                // (ölçüldü, örnek hibrit: CP 0,3 mm) "formüller ayrıştı"
                // diye yanlış uyarı veriyordu.
                g = Object.assign({}, g, kanatKesinOlculeri(data.fin_geometry));
            }

            // İstemci Barrowman ↔ backend tutarlılık bekçisi
            const client = computeBarrowman(g);
            const s = data.summary;
            // H1-B10: `s.x_cp` / `s.cn_alpha` çözücü çöktüğünde null gelir
            // (ölçüldü: dry_mass=0 -> summary alanlarının hepsi null).
            // null ile aritmetik 0 gibi davranır, eşik aşılır ve
            // `null.toFixed(4)` TypeError atardı. Karşılaştırma yalnız İKİ
            // taraf da sayıysa yapılır.
            if (isFinite(client.xCp) && Number.isFinite(s.x_cp) &&
                Math.abs(client.xCp - s.x_cp) > CP_MATCH_TOL_M) {
                console.warn('SixDofPanel: client-side Barrowman CP (' +
                    client.xCp.toFixed(4) + ' m) does not match backend x_cp (' +
                    s.x_cp.toFixed(4) + ' m) — formulas out of sync?');
            }
            if (isFinite(client.cnAlpha) && Number.isFinite(s.cn_alpha) &&
                Math.abs(client.cnAlpha - s.cn_alpha) > CNA_MATCH_TOL) {
                console.warn('SixDofPanel: client-side CN_alpha (' +
                    client.cnAlpha.toFixed(3) + ') does not match backend (' +
                    s.cn_alpha.toFixed(3) + ') — formulas out of sync?');
            }
            status.textContent = '';
        } catch (err) {
            status.textContent = TF('common.errorPrefix', { message: err.message },
                                    'Error: {message}');
        } finally {
            runBtn.disabled = false;
        }
    }

    // ------------------------------------------------------------------
    // Motor dosyası (.eng/.rse) itki kaynağı — /api/import/motor-file
    // ------------------------------------------------------------------

    function refreshImportControls() {
        const srcEl = $('sd_thrust_src');
        const fileEl = $('sd_motor_file');
        const selEl = $('sd_motor_select');
        if (!srcEl || !fileEl || !selEl) return;
        const imported = srcEl.value === 'imported';
        fileEl.style.display = imported ? 'inline-block' : 'none';
        selEl.style.display = (imported && importedMotors.length > 1)
            ? 'inline-block' : 'none';
        if (imported && importedMotors.length > 1 && !selEl.options.length) {
            fillMotorSelect();
        }
    }

    function fillMotorSelect() {
        const selEl = $('sd_motor_select');
        if (!selEl) return;
        selEl.innerHTML = importedMotors.map(function (m, i) {
            const name = (m.meta && m.meta.name) || ('#' + i);
            return '<option value="' + i + '"' + (i === importedIdx ? ' selected' : '')
                + '>' + escapeHtml(name) + '</option>';
        }).join('');
    }

    function setMotorStatus(text, colorVar) {
        const el = $('sd_motor_status');
        if (!el) return;
        el.textContent = text || '';
        el.style.color = colorVar || COLORS.dim;
    }

    // meta.prop_mass_kg önerisi: alan SESSİZCE ezilmez — doldurulur, turuncu
    // vurgulanır ve durum satırında açıkça bildirilir (kullanıcı onayına açık)
    function suggestPropMass(motor) {
        const meta = (motor && motor.meta) || {};
        if (typeof meta.prop_mass_kg !== 'number' || !isFinite(meta.prop_mass_kg)
            || meta.prop_mass_kg <= 0) return;
        const el = $('sd_prop_m');
        if (!el || massMode === 'component') return;   // tabloda türetiliyor
        el.value = meta.prop_mass_kg.toFixed(3);
        el.style.borderColor = COLORS.orange;
        el.style.boxShadow = '0 0 0 1px ' + COLORS.orange;
        el.title = TF('sixdof.propMassSuggested', { m: sayiEkran(meta.prop_mass_kg, 3) },
            'Propellant mass filled from the motor file ({m} kg) — please review.');
        setMotorStatus(TF('sixdof.propMassSuggested', { m: sayiEkran(meta.prop_mass_kg, 3) },
            'Propellant mass filled from the motor file ({m} kg) — please review.'),
            COLORS.orange);
        updateLive();
    }

    // İçe aktarılan motor listesini itki kaynağı olarak devreye al
    // (.eng/.rse dosya seçiminden ve .ork gömülü motorundan ortak kullanılır)
    function adoptImportedMotors(motors, sourceName) {
        importedMotors = motors || [];
        importedIdx = 0;
        const srcEl = $('sd_thrust_src');
        if (srcEl) srcEl.value = 'imported';
        fillMotorSelect();
        refreshImportControls();
        const m = importedMotors[0];
        if (m) {
            setMotorStatus(TF('sixdof.usingMotor',
                { name: (m.meta && m.meta.name) || sourceName || '?',
                  n: m.time.length },
                'Using imported motor: {name} ({n} points)'));
            suggestPropMass(m);
        }
        updateLive();
    }

    async function onMotorFileChosen(file) {
        if (!window.HRMAImportUI) return;
        setMotorStatus(T('sixdof.importingMotor', 'Importing motor file…'));
        try {
            // Dosya OKUNMADAN önce boyut tavanı (sunucudan; V3 güvenlik 5. tur)
            window.HRMAImportUI.assertUploadSize('motor_file', file.size);
            const text = await window.HRMAImportUI.readFileAsText(file);
            const data = await window.HRMAImportUI.postMotorFile(text, file.name, null);
            adoptImportedMotors(data.motors || [], file.name);
        } catch (err) {
            console.error('SixDofPanel motor file import failed:', err);
            setMotorStatus(TF('sixdof.motorImportFailed', { message: err.message },
                'Motor file import failed: {message}'), COLORS.red);
            if (window.HRMAImportUI.toast) window.HRMAImportUI.toast(err.message, 'err');
        }
    }

    // ------------------------------------------------------------------
    // OpenRocket .ork içe aktarma — /api/import/ork
    // ------------------------------------------------------------------

    // 6-DOF sözleşme anahtarı -> panel alan id'si (metre; null'lara DOKUNULMAZ)
    const ORK_FIELD_MAP = {
        nose_length: 'sd_nose_l',
        body_diameter: 'sd_body_d',
        body_length: 'sd_body_l',
        fin_root_chord: 'sd_fin_root',
        fin_tip_chord: 'sd_fin_tip',
        fin_span: 'sd_fin_span',
        fin_sweep: 'sd_fin_sweep',
        fin_position: 'sd_fin_pos',
    };

    function setOrkStatus(text, colorVar) {
        const el = $('sd_ork_status');
        if (!el) return;
        el.textContent = text || '';
        el.style.color = colorVar || COLORS.dim;
    }

    function applyOrkAero(aero) {
        let applied = 0;
        const notes = [];
        Object.keys(ORK_FIELD_MAP).forEach(function (key) {
            const v = aero ? aero[key] : null;
            if (typeof v !== 'number' || !isFinite(v)) return;   // null → dokunma
            const el = $(ORK_FIELD_MAP[key]);
            if (!el) return;
            el.value = v;
            // dosyadaki kanat, önceki koşunun kural damgasıyla ezilmesin
            if (el.dataset) delete el.dataset.finRule;
            applied += 1;
        });
        if (aero && typeof aero.nose_type === 'string' && aero.nose_type) {
            const el = $('sd_nose_type');
            if (el && ['ogive', 'conical', 'parabolic'].indexOf(aero.nose_type) !== -1) {
                el.value = aero.nose_type;
                applied += 1;
            }
        }
        if (aero && typeof aero.fin_count === 'number' && isFinite(aero.fin_count)) {
            const el = $('sd_fin_count');
            if (el && ['3', '4'].indexOf(String(aero.fin_count)) !== -1) {
                el.value = String(aero.fin_count);
                applied += 1;
            } else {
                notes.push(TF('sixdof.finCountSkipped', { n: aero.fin_count },
                    'Fin count {n} is not supported by this panel (3 or 4) — '
                    + 'field left unchanged.'));
            }
        }
        return { applied: applied, notes: notes };
    }

    function applyOrkComponents(components) {
        if (!Array.isArray(components) || !components.length) return 0;
        const tbody = $('sd_comp_body');
        if (!tbody) return 0;
        setMode('component', true);
        tbody.innerHTML = '';
        tbody.dataset.userEdited = 'true';   // M7-UCUS-18: .ork tablosu korunur
        components.forEach(function (c) {
            addComponentRow({
                name: c.name || T('sixdof.colComponent', 'Component'),
                mass: (typeof c.mass_kg === 'number' && isFinite(c.mass_kg))
                    ? c.mass_kg : 0,
                x: (typeof c.x_m === 'number' && isFinite(c.x_m)) ? c.x_m : 0,
                propellant: !!c.propellant,
                estimated: !!c.estimated,
                note: c.note,
            });
        });
        updateLive();
        return components.length;
    }

    function orkListHtml(titleText, items) {
        if (!Array.isArray(items) || !items.length) return '';
        return '<div style="margin:4px 0;"><strong style="font-size:0.75rem;">'
            + escapeHtml(titleText) + '</strong><ul style="margin:2px 0 0 18px;'
            + ' font-size:0.72rem; color:' + COLORS.dim + ';">'
            + items.map(function (x) { return '<li>' + escapeHtml(x) + '</li>'; }).join('')
            + '</ul></div>';
    }

    function renderOrkReport(data, aeroResult, nComponents) {
        const box = $('sd_ork_report');
        if (!box) return;
        let html = '';
        // Uyarılar görünür olmalı (sözleşme: estimated/approximated kullanıcıya)
        if (Array.isArray(data.warnings) && data.warnings.length) {
            html += '<div style="border:1px solid ' + COLORS.orange + ';'
                + ' border-radius:8px; padding:8px 12px; margin:6px 0;'
                + ' color:' + COLORS.orange + '; font-size:0.75rem;">'
                + '<strong>' + escapeHtml(T('sixdof.orkWarnings',
                    'OpenRocket import warnings')) + '</strong>'
                + '<ul style="margin:4px 0 0 18px;">'
                + data.warnings.map(function (w) {
                    return '<li>' + escapeHtml(w) + '</li>';
                }).join('') + '</ul></div>';
        }
        (aeroResult.notes || []).forEach(function (n) {
            html += '<div style="font-size:0.72rem; color:' + COLORS.orange + ';">'
                + escapeHtml(n) + '</div>';
        });
        html += '<div style="font-family:var(--hd-mono); font-size:0.72rem;'
            + ' color:' + COLORS.dim + '; margin:4px 0;">'
            + escapeHtml(TF('sixdof.orkApplied', { n: aeroResult.applied },
                'Applied {n} aero field(s) from the .ork file.'))
            + (nComponents
                ? ' ' + escapeHtml(TF('sixdof.componentsLoaded', { n: nComponents },
                    '{n} component(s) loaded into the Mass & Balance table.'))
                : '')
            + '</div>';
        // mapping_report: katlanabilir özet kutusu
        const mr = data.mapping_report || {};
        html += '<details style="margin:6px 0; font-size:0.75rem;">'
            + '<summary style="cursor:pointer; color:' + COLORS.cyan + ';'
            + ' font-family:var(--hd-mono);">'
            + escapeHtml(T('sixdof.mappingReport', 'Mapping report')) + '</summary>'
            + orkListHtml(T('sixdof.mrMapped', 'Mapped'), mr.mapped)
            + orkListHtml(T('sixdof.mrApproximated', 'Approximated'), mr.approximated)
            + orkListHtml(T('sixdof.mrSkipped', 'Skipped'), mr.skipped)
            + '</details>';
        // Gömülü motor: Görev 2 mekanizmasını yeniden kullan
        if (Array.isArray(data.embedded_motors) && data.embedded_motors.length) {
            html += '<button type="button" class="btn" id="sd_ork_use_motor"'
                + ' style="padding:4px 12px; font-size:0.75rem;">'
                + escapeHtml(T('sixdof.useEmbeddedMotor',
                    'Use the motor embedded in the .ork file as thrust source'))
                + '</button>';
        }
        box.innerHTML = html;
        const useBtn = $('sd_ork_use_motor');
        if (useBtn) {
            useBtn.addEventListener('click', function () {
                adoptImportedMotors(data.embedded_motors, orkFileName);
            });
        }
    }

    async function onOrkFileChosen(file) {
        if (!window.HRMAImportUI) return;
        setOrkStatus(T('sixdof.orkImporting', 'Importing .ORK file…'));
        try {
            const data = await window.HRMAImportUI.postOrk(file);
            orkFileName = file.name;
            const aeroResult = applyOrkAero(data.aero || {});
            const nComponents = applyOrkComponents(data.components);
            orkSavedSims = (Array.isArray(data.saved_simulations)
                && data.saved_simulations.length) ? data.saved_simulations : null;
            renderOrkReport(data, aeroResult, nComponents);
            setOrkStatus('');
            const cmp = $('sd_ork_compare');
            if (cmp) { cmp.style.display = 'none'; cmp.innerHTML = ''; }
            updateLive();
        } catch (err) {
            console.error('SixDofPanel .ork import failed:', err);
            setOrkStatus(TF('sixdof.orkImportFailed', { message: err.message },
                'OpenRocket import failed: {message}'), COLORS.red);
            if (window.HRMAImportUI.toast) window.HRMAImportUI.toast(err.message, 'err');
        }
    }

    // Run SONRASI: OpenRocket kayıtlı simülasyonu vs HRMA 6-DOF kartı —
    // yalnız iki tarafta da olan alanlar karşılaştırılır (fark %)
    function renderOrkComparison(summary) {
        const box = $('sd_ork_compare');
        if (!box) return;
        if (!orkSavedSims || !orkSavedSims.length || !summary) {
            box.style.display = 'none';
            box.innerHTML = '';
            return;
        }
        const sim = orkSavedSims[0];
        const rows = [];
        function addRow(labelText, orVal, hrmaVal, digits, unit) {
            if (typeof orVal !== 'number' || !isFinite(orVal)) return;
            if (typeof hrmaVal !== 'number' || !isFinite(hrmaVal)) return;
            const diff = orVal !== 0 ? (hrmaVal - orVal) / Math.abs(orVal) * 100 : NaN;
            rows.push([labelText,
                sayiEkran(orVal, digits) + ' ' + unit,
                sayiEkran(hrmaVal, digits) + ' ' + unit,
                isFinite(diff) ? ((diff >= 0 ? '+' : '') + sayiEkran(diff, 1) + '%') : '--']);
        }
        addRow(T('sixdof.cmpApogee', 'Apogee'), sim.apogee_m, summary.apogee, 0, 'm');
        addRow(T('sixdof.cmpMaxVelocity', 'Max velocity'), sim.max_velocity_ms,
               summary.max_speed, 1, 'm/s');
        addRow(T('sixdof.cmpMaxMach', 'Max Mach'), sim.max_mach, summary.max_mach, 2, '');
        addRow(T('sixdof.cmpTimeToApogee', 'Time to apogee'), sim.time_to_apogee_s,
               summary.apogee_time, 1, 's');
        if (!rows.length) {
            box.style.display = 'none';
            box.innerHTML = '';
            return;
        }
        const td = 'padding:4px 10px; border-bottom:1px solid'
            + ' var(--hd-line, rgba(0,229,255,0.14)); font-size:0.8rem;';
        box.style.display = 'block';
        box.innerHTML =
            '<div style="border:1px solid var(--hd-line-strong, rgba(0,229,255,0.42));'
            + ' border-radius:8px; padding:10px 14px;">'
            + '<div style="font-family:var(--hd-mono); font-size:0.75rem;'
            + ' color:' + COLORS.cyan + '; margin-bottom:4px;">'
            + escapeHtml(T('sixdof.orkCompareTitle',
                'OpenRocket saved simulation vs HRMA 6-DOF'))
            + (sim.name ? ' — ' + escapeHtml(sim.name) : '') + '</div>'
            + '<table style="border-collapse:collapse;">'
            + '<tr>'
            + '<th style="' + td + ' text-align:left;"></th>'
            + '<th style="' + td + ' text-align:left;">OpenRocket</th>'
            + '<th style="' + td + ' text-align:left;">HRMA</th>'
            + '<th style="' + td + ' text-align:left;">'
            + escapeHtml(T('sixdof.cmpDiff', 'Diff')) + '</th></tr>'
            + rows.map(function (r) {
                return '<tr><td style="' + td + '"><strong>' + escapeHtml(r[0])
                    + '</strong></td><td style="' + td + '">' + escapeHtml(r[1])
                    + '</td><td style="' + td + '">' + escapeHtml(r[2])
                    + '</td><td style="' + td + '">' + escapeHtml(r[3]) + '</td></tr>';
            }).join('')
            + '</table>'
            + '<div style="font-size:0.7rem; color:' + COLORS.dim + '; margin-top:4px;">'
            + escapeHtml(T('sixdof.orkCompareNote',
                'Only fields present on both sides are compared. OpenRocket values '
                + 'come from the simulation stored in the .ork file.')) + '</div>'
            + '</div>';
    }

    // ------------------------------------------------------------------
    // HÜCUM AÇISI GRAFİĞİ (T34, 2026-08-03)
    // ------------------------------------------------------------------
    // KUSUR: grafik ham `ser.alpha_deg` dizisini çiziyordu. Rampada (v≈0)
    // gövde ekseni dikey, bağıl rüzgâr neredeyse yatay olduğu için α t≈0'da
    // 90°'ye fırlıyor; Plotly otomatik ölçeği 0-94,7'ye açıyor ve uçuşun
    // GERÇEK bilgisi (α ≈ 1,6°) ezilip düz bir çizgi hâline geliyordu.
    // Yanındaki rozet ise arka ucun maskelenmiş ölçümünü (1,62°) gösteriyor
    // ve grafikle 55 kat çelişiyordu.
    //
    // DÜZELTME: seri, arka ucun kullandığı AYNI pencereyle ikiye ayrılır.
    // Geçerli örneklemler ana eğri olur ve eksen ONA göre ölçeklenir;
    // pencere dışındakiler ATILMAZ — kesikli ikinci eğri olarak kalır ve
    // tepe değerleri açıklamada SAYIYLA yazılır (grafik dışına taştığı da
    // söylenir). Rozetin değeri ayrıca yatay çizgi olarak gösterilir, yani
    // iki gösterge artık aynı sayıyı işaret eder.
    //
    // Saf fonksiyon: Plotly çağrısı yok, testten doğrudan koşturulabilir.
    /* ÖH D27 a4 · P11B5-17 — ROZETTEKİ α_max İLE ÇİZİLEN TEPE AYRIŞIYOR.

       ÖLÇÜLDÜ (a4/once.json, `p11b5_17_rozet_cizim_ayrisma_beyani` = 0):
       önceki dalga rozetin değerini grafiğe kesikli YATAY ÇİZGİ olarak
       koydu, ama iki sayının AYNI OLDUĞUNU hiç doğrulamadı. Onlar aynı
       sayı DEĞİL: rozetin `summary.max_alpha_deg`i arka ucun kendi tam
       hızlı çözüm dizisi üstünde ve KENDİ maskesiyle (v > %10 v_max ∧
       t < t_apogee) ölçülür; panel ise YAYIMLANAN seriyi, üstüne bir de
       `t > ALPHA_VALID_MIN_TIME_S` koşulunu ekleyerek tarar. P11 taraması
       15 gerçekçi konfigürasyonun 6'sında ayrışma buldu (en büyüğü
       %6,56): kesikli çizgi çizilen eğrinin ÜSTÜNDE havada kalıyor ve
       kullanıcı grafikte hiç bulunmayan bir tepeyi okuyor.

       Panel iki sayıdan birini ÖTEKİNE UYDURMAZ (ikisi de doğru, farklı
       şeyleri ölçüyorlar); ayrışmayı SAYIYLA İLAN EDER. Tolerans bir
       mühendislik eşiği değil, kayan nokta gürültü tabanıdır. */
    function _buildAlphaFigure(ser, summary) {
        // ÖH D37 A1b panel-js · DV36-04 — grafik notunun ondalığı ekran
        // kanonundan (`I18N.number`). Yardımcı BİLEREK bu gövdenin İÇİNDE:
        // iki bekçi harness'ı (test_faz6_f8_motor, test_faz6_panel) gövdeyi
        // dosyadan kesip node'da koşturuyor ve modül düzeyindeki
        // fonksiyonları enjekte etmiyor (aşağıdaki `ayrisma` notuyla aynı
        // gerekçe). Node'da `window` yoktur → nokta (eski davranış).
        const notSayi = (v, n) => ((typeof window !== 'undefined'
                && window.I18N && typeof window.I18N.number === 'function')
            ? window.I18N.number(v, n) : v.toFixed(n));
        const t = (ser && ser.time) || [];
        const a = (ser && ser.alpha_deg) || [];
        const v = (ser && ser.speed) || [];
        const fin = (x) => typeof x === 'number' && isFinite(x);

        let vMax = fin(summary && summary.max_speed) ? summary.max_speed : 0;
        if (!(vMax > 0)) {
            for (let i = 0; i < v.length; i++) { if (fin(v[i]) && v[i] > vMax) vMax = v[i]; }
        }
        const vFloor = ALPHA_VALID_SPEED_FRACTION * vMax;
        const tApogee = fin(summary && summary.apogee_time)
            ? summary.apogee_time : Infinity;
        // V306/UÇUŞ-2 (M-KATI-25): arka ucun dinamik basınç koşulu (q >
        // %1 q_max) AYNEN uygulanır — eşik sunucunun yayımladığı
        // `alpha_window.dynamic_pressure_floor_pa`, q serisi
        // `dynamic_pressure_pa`. İkisinden biri yoksa koşul eklenmez
        // (eski yanıt / harness), uydurma eşik yazılmaz.
        const qSer = (ser && Array.isArray(ser.dynamic_pressure_pa))
            ? ser.dynamic_pressure_pa : null;
        const qWin = (summary && summary.alpha_window) || null;
        const qFloor = (qSer && qWin && fin(qWin.dynamic_pressure_floor_pa))
            ? qWin.dynamic_pressure_floor_pa : null;

        // 3.1.0 (Z4/K2): pencere ray çıkışında başlar (yayımlanan
        // `min_time_s`); hız ve q kesirleri yalnız en büyük q'dan sonra eler.
        // Eski yanıtta alanlar yoktur: sabit süreye düşülür.
        const tQ = (qWin && fin(qWin.peak_dynamic_pressure_time_s))
            ? qWin.peak_dynamic_pressure_time_s : null;
        const tBas = (tQ !== null && fin(qWin.min_time_s))
            ? qWin.min_time_s : ALPHA_VALID_MIN_TIME_S;

        const xIn = [], yIn = [], xOut = [], yOut = [];
        let peakIn = null, peakOut = null;
        for (let i = 0; i < t.length; i++) {
            if (!fin(t[i]) || !fin(a[i])) continue;
            const fast = fin(v[i]) ? v[i] > vFloor : false;
            const dense = (qFloor === null) ? true
                : (fin(qSer[i]) ? qSer[i] > qFloor : false);
            const ok = t[i] < tApogee && (tQ === null
                ? t[i] > tBas && fast && dense
                : t[i] >= tBas && (t[i] <= tQ || (fast && dense)));
            if (ok) {
                xIn.push(t[i]); yIn.push(a[i]);
                if (peakIn === null || a[i] > peakIn) peakIn = a[i];
            } else {
                xOut.push(t[i]); yOut.push(a[i]);
                if (peakOut === null || a[i] > peakOut) peakOut = a[i];
            }
        }

        // Eğri adları ve aşağıdaki açıklama BİLEREK dile bağlı değildir
        // (sayı + SI/matematik simgesi): yeni bir sözlük anahtarı eklemek
        // i18n_common.js'i düzenlemeyi gerektirirdi, o dosya bu turda başka
        // bir sahipte. Anlam kaybı yok — pencere koşulu formülle yazılıyor.
        const traces = [];
        if (xIn.length) {
            traces.push({
                x: xIn, y: yIn, mode: 'lines', line: { width: 2 },
                name: 'α [deg] · q > 0',
            });
        }
        if (xOut.length) {
            traces.push({
                x: xOut, y: yOut, mode: 'markers', marker: { size: 4, opacity: 0.5 },
                name: 'α [deg] · q ≈ 0',
            });
        }
        if (!traces.length) {
            // Hiç ölçüm yok: uydurma boş eğri çizilmez.
            traces.push({ x: [], y: [], mode: 'lines', name: 'α [deg]' });
        }

        // Rozetin değeri (arka ucun maskelenmiş max α'sı) grafikte de görünsün
        const badgeMax = fin(summary && summary.max_alpha_deg)
            ? summary.max_alpha_deg : null;

        // Eksen tavanı GEÇERLİ veriye göre: artefakt tavanı belirlemesin.
        let yTop = 0;
        if (peakIn !== null) yTop = peakIn;
        if (badgeMax !== null && badgeMax > yTop) yTop = badgeMax;
        const layout = {
            title: T('sixdof.chartAlpha', 'Angle of Attack (weathercock response)'),
            xaxis: { title: T('common.axis.timeS2', 'Time [s]') },
            yaxis: { title: 'α [deg]', rangemode: 'tozero' },
            height: 340,
            legend: { orientation: 'h', y: 1.12 },
            shapes: [], annotations: [],
        };
        if (yTop > 0) layout.yaxis.range = [0, yTop * 1.3];
        if (badgeMax !== null) {
            layout.shapes.push({
                type: 'line', xref: 'paper', x0: 0, x1: 1,
                yref: 'y', y0: badgeMax, y1: badgeMax,
                // Düz altıgen kod: SVG stroke özniteliği CSS var() çözmez,
                // tema değişkeni verilirse çizgi GÖRÜNMEZ olur.
                line: { width: 1, dash: 'dash', color: '#ffd166' },
            });
        }

        // T48 — küçük-α (lineer Barrowman) geçerlilik sınırı. Rozet
        // çizgisinden SONRA eklenir: shapes[0] rozet değeri olarak kalsın
        // (tests/test_faz6_f8_motor.py::test_t34_badge_and_chart_report_the_
        // same_maximum o konuma bakıyor).
        layout.shapes.push({
            type: 'line', xref: 'paper', x0: 0, x1: 1,
            yref: 'y', y0: ALPHA_LINEAR_LIMIT_DEG, y1: ALPHA_LINEAR_LIMIT_DEG,
            line: { width: 1, dash: 'dot', color: '#ff5d73' },
        });
        // Etiket YALNIZ çizgi eksene giriyorsa basılır; aksi hâlde grafiğin
        // dışında havada duran bir yazı olurdu. Metin bilerek dile bağlı
        // değil (simge + sayı) — bu dosyadaki α notuyla aynı sözleşme.
        const dataTop = Math.max(
            peakIn === null ? -Infinity : peakIn,
            peakOut === null ? -Infinity : peakOut,
            badgeMax === null ? -Infinity : badgeMax);
        const axisTop = layout.yaxis.range ? layout.yaxis.range[1] : dataTop;
        if (isFinite(axisTop) && axisTop >= ALPHA_LINEAR_LIMIT_DEG) {
            layout.annotations.push({
                xref: 'paper', x: 0, xanchor: 'left',
                yref: 'y', y: ALPHA_LINEAR_LIMIT_DEG, yanchor: 'bottom',
                showarrow: false, text: 'α_lin = ' + ALPHA_LINEAR_LIMIT_DEG + '°',
                font: { size: 10, color: '#ff5d73' },
            });
        }

        // Dışlanan örneklemler SAYIYLA anlatılır — kaç tanesi, tepesi kaç
        // derece ve eksenin dışına taşıp taşmadığı.
        let note = null;
        if (xOut.length) {
            const top = layout.yaxis.range ? layout.yaxis.range[1] : null;
            note = 'q > 0: t > ' + (tQ === null ? tBas : notSayi(tBas, 2)) + ' s ∧ v > '
                + Math.round(ALPHA_VALID_SPEED_FRACTION * 100) + '% v_max'
                + ((qFloor === null) ? ''
                   : ' ∧ q > ' + notSayi(qWin.dynamic_pressure_fraction * 100, 0) + '% q_max')
                + ' ∧ t < t_apogee'
                + '  →  ' + xIn.length + '/' + (xIn.length + xOut.length)
                + ', α_max = ' + (peakIn === null ? '--' : notSayi(peakIn, 2)) + '°'
                + '   |   q ≈ 0: ' + xOut.length + '/' + (xIn.length + xOut.length)
                + ', α_max = ' + notSayi(peakOut, 1) + '°';
            layout.annotations.push({
                xref: 'paper', yref: 'paper', x: 0, y: -0.32,
                xanchor: 'left', yanchor: 'top', showarrow: false,
                align: 'left', text: note, font: { size: 10 },
            });
            layout.margin = { b: 96 };
            if (top !== null && peakOut > top) layout.yaxis.range = [0, top];
        }

        // P11B5-17 — rozet çizgisi ile çizilen tepe aynı sayı mı?
        // Ölçüm bilerek BU fonksiyonun içindedir: bekçiler
        // (tests/test_faz6_f8_motor.py, tests/test_faz6_panel.py) gövdeyi
        // dosyadan kesip node'da koşuyor ve modül düzeyindeki FONKSİYONLARI
        // enjekte etmiyor — dışarıdaki bir yardımcıya başvurmak o iki
        // bekçiyi ReferenceError ile kırardı (harness açığı, kusur değil).
        const ayrisma = (function () {
            // Kayan nokta gürültü tabanı (mühendislik eşiği DEĞİL). Tanımı
            // bilerek burada, kesilen gövdenin İÇİNDE: iki bekçi harness'ı
            // gövdeyi dosyadan kesip node'da koşuyor ve biri modül
            // düzeyindeki sabitleri elle sayıyor.
            const ALPHA_BADGE_PLOT_REL_TOL = 1e-9;
            const f2 = (x) => typeof x === 'number' && isFinite(x);
            if (!f2(badgeMax) || !f2(peakIn)) return null;
            const olcek = Math.max(Math.abs(badgeMax), Math.abs(peakIn));
            const rel = olcek > 0 ? Math.abs(badgeMax - peakIn) / olcek : 0;
            return { badgeMax: badgeMax, plottedPeak: peakIn, rel: rel,
                     diverges: rel > ALPHA_BADGE_PLOT_REL_TOL };
        }());
        // V306/DİL-ORTAK (M-SIVI-27): not EKRANDA görünen bir farkı anlatır.
        // ÖLÇÜLDÜ (mühendis turu L5/L1): "10,207° ≠ 10,207° → 0,00 %" — iki
        // sayı gösterilen basamakta aynıyken (fark kayan nokta gürültüsü)
        // geliştirici notu basılıyordu. Ayrışma hükmü (`diverges`) aynı;
        // yalnız gösterilen değerler ayrışıyorsa not basılır, metin
        // kullanıcı dilinde (maske/seri adları yok).
        const _rozetMetni = ayrisma ? notSayi(ayrisma.badgeMax, 3) : null;
        const _tepeMetni = ayrisma ? notSayi(ayrisma.plottedPeak, 3) : null;
        if (ayrisma && ayrisma.diverges && _rozetMetni !== _tepeMetni) {
            const metin = TF('sixdof.alphaBadgePlotDivergence', {
                badge: _rozetMetni,
                peak: _tepeMetni,
                pct: notSayi(ayrisma.rel * 100, 2) },
                'Dashed line α_max = {badge}° (full solver solution) differs from the '
                + 'highest point of the drawn curve, {peak}° (series drawn here), by '
                + '{pct} %: the dashed line is not a point of the drawn curve.');
            note = note ? (note + '\n' + metin) : metin;
            layout.annotations.push({
                xref: 'paper', yref: 'paper', x: 0, y: -0.46,
                xanchor: 'left', yanchor: 'top', showarrow: false,
                align: 'left', text: metin, font: { size: 10, color: '#ffd166' },
            });
            layout.margin = { b: 128 };
        }

        return { traces: traces, layout: layout,
                 excludedCount: xOut.length, includedCount: xIn.length,
                 excludedPeak: peakOut, includedPeak: peakIn, note: note,
                 badgePlotDivergence: ayrisma };
    }

    function drawAlphaPlot(div, ser, summary) {
        const fig = _buildAlphaFigure(ser, summary);
        Plotly.newPlot(div, fig.traces, fig.layout,
                       { responsive: true, displaylogo: false });
        return fig;
    }

    // V301/H-PANEL (NK-14): sayfa hesabının motorunu forma yazar. Yalnız
    // sağlayıcının VERDİĞİ sayılar yazılır (uydurma yok); bileşen kipinde
    // kütleler tablodan türediği için itici kütlesine dokunulmaz.
    // V306/UÇUŞ NK-14 — satır ham alan kimliği ('sd_thrust = …') değil
    // alanın EKRAN ETİKETİYLE yazılır; eğri uçuyorsa bu da söylenir.
    let sayfaMotoruSatiri = null;     // dil değişiminde yeniden basılır
    function sayfaMotoruTohumla(p) {
        const parts = [];
        function etiket(id) {
            for (let i = 0; i < FIELDS.length; i++) {
                if (FIELDS[i].id === id) return T(FIELDS[i].key, FIELDS[i].label);
            }
            return id;
        }
        function yaz(id, v, d) {
            const el = $(id);
            if (!el || typeof v !== 'number' || !isFinite(v) || v <= 0) return;
            el.value = v.toFixed(d);
            parts.push([id, v, d]);
        }
        yaz('sd_thrust', (typeof p.thrust === 'number') ? p.thrust : p.thrust_design, 1);
        yaz('sd_burn', (typeof p.burn_time === 'number') ? p.burn_time : p.burn_time_design, 2);
        if (massMode !== 'component') yaz('sd_prop_m', p.propellant_mass, 3);
        const egri = p.thrust_curve && Array.isArray(p.thrust_curve.time)
            && p.thrust_curve.time.length > 3 ? p.thrust_curve : null;
        const kalanKg = Number(p.propellant_residual_kg);
        sayfaMotoruSatiri = (parts.length || egri) ? { parts: parts, egri: egri,
            kalan: (isFinite(kalanKg) && kalanKg > 0) ? kalanKg : null } : null;
        sayfaMotoruSatiriniYaz();
        function sayfaMotoruSatiriniYaz() { yazSayfaMotoruSatiri(etiket); }
    }
    function yazSayfaMotoruSatiri(etiket) {
        const note = $('sd_seed_note');
        const sat = sayfaMotoruSatiri;
        if (!note || !sat) return;
        const metin = sat.parts.map(function (x) {
            return etiket(x[0]) + ' = ' + sayiEkran(x[1], x[2]);
        });
        if (sat.egri) {
            const t = sat.egri.time;
            metin.unshift(TF('sixdof.seedCurveFlown',
                { n: t.length, t0: sayiEkran(t[0], 2), t1: sayiEkran(t[t.length - 1], 2) },
                'the thrust curve ({n} points, {t0}–{t1} s) is flown; Thrust and Burn Time '
                + 'show the engine values and are not inputs in this mode'));
        }
        if (sat.kalan !== null && sat.kalan !== undefined) {
            // V306/UÇUŞ-2: boşalma eğrisinin tankta bıraktığı itici.
            // V306/UÇUŞ-KÜTLE (kalem 1): kalan yanmayan tane şeridini de taşır
            // (flight_thrust.propellant_residual_kg, her itki kaynağında).
            metin.push(TF('sixdof.seedResidual', { kg: sayiEkran(sat.kalan, 3) },
                '{kg} kg of propellant is not burnt (oxidizer left in the tank, unburnt fuel grain), flies to burnout and is added to the dry mass of the run'));
        }
        const bas = T('sixdof.seedFromCalc', 'From the page calculation');
        notSatirlari.motor = bas + ' → ' + metin.join('  ·  ');
        notuYaz();
    }

    // V306/UÇUŞ-3 (M-SIVI-17, M-HIBRIT-2/-26) — TOHUM NOTU TEK YERDEN KURULUR.
    // Eskiden iki yazıcı aynı kutuya yazıyordu: biri kutunun İLK SATIRINI
    // (o anki dilde, o anki metinle) koruyarak altına kendi satırını ekliyor,
    // öbürü kutuyu baştan yazıyordu. Sonuç (ölçüldü 4 Kas, TR, /hybrid
    // 'Yeni' sonrası): sözlük panelden sonra gelince ilk satır İngilizce
    // kalıyordu ("Trajectory panel → Dry Mass (kg) ← …") ve satır koşu
    // anındaki sayıyı taşıyordu. Şimdi her satırın kendi yuvası var; kutu
    // her seferinde yuvalardan ve şu anki dilde yeniden kurulur — eski
    // satır yeni satırın yanında kalamaz.
    function notuYaz() {
        const note = $('sd_seed_note');
        if (!note) return;
        const satirlar = [notSatirlari.proje, notSatirlari.tohum, notSatirlari.govde,
                          notSatirlari.kanat,
                          notSatirlari.motor, notSatirlari.ret].filter(Boolean);
        note.textContent = satirlar.join('\n');
        note.style.whiteSpace = 'pre-line';
        note.style.display = satirlar.length ? '' : 'none';
    }

    // V306/UÇUŞ NK-14 — FORM, KOŞUNUN KULLANDIĞINI GÖSTERİR. ÖLÇÜLDÜ
    // (V306/ucus/olcum_paneller_*_once.json): hesaptan sonra, 6-DOF
    // koşulmadan form "İtki 1200 / Yanma Süresi 6 / İtici 4" (panel
    // varsayılanları) gösteriyordu; koşu ise sayfadaki motoru uçuruyordu
    // (sıvı 25000 N / 30 s, hibrit 3000 N / 10 s). Tohum yalnız "Çalıştır"
    // anında yapılıyordu. Şimdi her motor hesabında (araç yayımı:
    // hrma:flight-vehicle) form sayfa motoruyla dolar; sayfa motoru uçarken
    // İtki ve Yanma Süresi alanları kilitlidir (koşu onları okumaz) ve
    // satır bunu söyler. İçe aktarılan motor ya da "eğri kullan" kapalıyken
    // alanlar açılır ve koşu onları okur.
    function sayfaMotoruSaglayici() {
        const srcEl = $('sd_thrust_src');
        if (srcEl && srcEl.value === 'imported') return null;
        let p = null;
        if (srcEl && srcEl.value === 'transient') {
            // V306/UÇUŞ-2: Zaman Çözümlü eğrisi yalnız açık seçimle.
            try { p = cfg.transientProvider ? cfg.transientProvider() : null; }
            catch (e) { p = null; }
            return p;
        }
        const useCurveEl = $('sd_use_curve');
        if (!cfg.thrustProvider || (useCurveEl && !useCurveEl.checked)) return null;
        try { p = cfg.thrustProvider(); } catch (e) { p = null; }
        if (!p) return null;
        if (p.reject) return p;       // V306/UÇUŞ-3: adlı ret notta durur
        const egri = !!(p.thrust_curve && p.thrust_curve.time && p.thrust_curve.time.length > 3);
        return (egri || (p.thrust && p.burn_time)) ? p : null;
    }
    function itkiAlanlariniKilitle(kilitli) {
        ['sd_thrust', 'sd_burn'].forEach(function (id) {
            const el = $(id);
            if (!el) return;
            el.readOnly = kilitli;
            el.style.opacity = kilitli ? '0.65' : '';
            el.title = kilitli ? T('sixdof.lockedByPage',
                'Shows the page calculation; the run flies that engine, this field is not an input in this mode.') : '';
        });
    }
    function sayfaMotorunuEsitle() {
        const p = sayfaMotoruSaglayici();
        itkiAlanlariniKilitle(!!(p && !p.reject));
        // V306/UÇUŞ-3: sayfa motoru reddedildiyse (ör. sıvıda 6-DOF iticisi
        // motorun taşıdığından fazla) ret cümlesi notta durur; sağlayıcı
        // yoksa önceki motorun satırı kalkar (eski motorun itki/yanma satırı
        // yenisinin yanında kalmaz).
        notSatirlari.ret = (p && p.reject) ? String(p.reject) : '';
        if (p && !p.reject) {
            sayfaMotoruTohumla(p);
        } else {
            sayfaMotoruSatiri = null;
            notSatirlari.motor = '';
        }
        const ucusReddi = (window.FlightHandoff && FlightHandoff.vehicleRefusalText)
            ? FlightHandoff.vehicleRefusalText(window.currentResults) : null;
        if (ucusReddi) notSatirlari.ret = ucusReddi;
        notuYaz();
        kuruKutleKalemi();
    }
    // V306/UÇUŞ NR-13 — kuru kütlenin altında motorun uçan atıl kütlesi
    // kalemiyle (aynı araçtan; fark varsa "motordan gelmeyen" diye).
    function kuruKutleKalemi() {
        const FH = window.FlightHandoff;
        const el = $('sd_dry_m');
        if (!el || !FH || !FH.renderInertLedger) return;
        const arac = (window.currentResults && FH.vehicleFor)
            ? FH.vehicleFor(window.currentResults) : null;
        FH.renderInertLedger(el, arac);
        // V307/ONARIM-UÇUŞ (M7-UCUS-9, M7-UCUS-2): satır bu panelin TEK
        // tanımıyla yeniden yazılır (ortak satır "gövde, faydalı yük" diyordu,
        // koşu ise Faydalı Yük alanını bu alana bir kez daha ekliyordu).
        const kutu = document.getElementById(el.id + '_kutle_kalemi');
        const tanim = kutu ? kuruKutleTanimi(arac, parseFloat(el.value)) : null;
        if (!tanim) return;
        kutu.textContent = tanim.metin;
        kutu.style.color = tanim.uyari ? 'var(--hd-orange, #ff8c33)'
            : 'var(--hd-ink-dim, #7d97a5)';
    }
    // TEK TANIM (motor sayfası 6-DOF ⟷ Fırlatma Sahası ⟷ Yörünge paneli):
    // bu alan = aracın itici HARİÇ kuru kütlesi, Faydalı Yük alanına girilen
    // kütle HARİÇ (koşu onu ayrıca ekler: payload bloğundaki yük dalı).
    // Fırlatma Sahası'nın "gövde kuru kütlesi" = bu alan − motorun uçan atıl
    // kütlesi; Yörünge panelinin Bitiş Kütlesi = bu alan + faydalı yük (o
    // panelde ayrı yük alanı yoktur). Motordan gelmeyen kütle 0 ise (gövde,
    // burun, kanatçık kütlesiz) bu adıyla söylenir.
    function kuruKutleTanimi(arac, alanKg) {
        const FH = window.FlightHandoff;
        if (!arac || !FH || typeof FH.inertLedgerText !== 'function') return null;
        const motorKg = Number(arac.engine_inert_mass);
        if (!(isFinite(motorKg) && motorKg > 0)) return null;
        let metin = FH.inertLedgerText(arac, NaN);
        if (!metin) return null;
        if (!(isFinite(alanKg) && alanKg > 0)) return { metin: metin, uyari: false };
        const ekle = function (m) { metin += (/\.$/.test(metin) ? ' ' : '. ') + m; };
        const TOL_KG = 0.5e-3;     // flight_handoff.js MASS_FIELD_TOL_KG ile aynı
        const fark = alanKg - motorKg;
        let uyari = false;
        if (fark < -TOL_KG) {
            ekle(TF('flight.inertLedgerBelow',
                { value: sayiEkran(alanKg, 3), diff: sayiEkran(-fark, 3) },
                'This field {value} kg is {diff} kg below the engine flying inert mass: a vehicle cannot weigh less than its engine.'));
            uyari = true;
        } else if (fark <= TOL_KG) {
            ekle(TF('sixdof.dryMassEngineOnly', { value: sayiEkran(alanKg, 3) },
                'This field {value} kg is the engine alone: nose, body tube, fins and recovery system fly with 0 kg in this run. Add their mass here; it moves the centre of gravity and changes the static margin and the fin span the fin rule sizes.'));
            uyari = true;
        } else {
            ekle(TF('sixdof.dryMassLedgerAbove',
                { value: sayiEkran(alanKg, 3), total: sayiEkran(motorKg, 3),
                  diff: sayiEkran(fark, 3) },
                'This field {value} kg = engine {total} kg + {diff} kg not from the engine (airframe, recovery, avionics — your input). The mass in the Payload Mass field is not part of this field: the run adds it separately.'));
        }
        const yukM = $('sd_payload_m'), yukX = $('sd_payload_x');
        const yukKg = yukM ? parseFloat(yukM.value) : NaN;
        // Panel durumu (kütle kipi, sayfa motoru, tohum notu) yalıtılmış
        // düzenekte tanımsız olabilir: okunamazsa döküm yazılmaz.
        let kip = 'simple', motorSatiri = null, tohum = null;
        try { kip = massMode; motorSatiri = sayfaMotoruSatiri; tohum = tohumNotu; } catch (e) { kip = null; }
        if (kip === 'simple' && isFinite(yukKg) && yukKg > 0
                && yukX && String(yukX.value).trim() !== '') {
            const kalan = (motorSatiri && motorSatiri.kalan) || null;
            const toplam = alanKg + yukKg + (kalan || 0);
            ekle(kalan
                ? TF('sixdof.dryMassFlownResidual',
                    { value: sayiEkran(alanKg, 3), p: sayiEkran(yukKg, 3),
                      r: sayiEkran(kalan, 3), sum: sayiEkran(toplam, 3) },
                    'Flown dry mass = this field {value} kg + payload {p} kg + unburnt propellant {r} kg = {sum} kg.')
                : TF('sixdof.dryMassFlown',
                    { value: sayiEkran(alanKg, 3), p: sayiEkran(yukKg, 3),
                      sum: sayiEkran(toplam, 3) },
                    'Flown dry mass = this field {value} kg + payload {p} kg = {sum} kg.'));
            const kuruEl = $('sd_dry_m');
            const tohumlu = !!(tohum && Array.isArray(tohum.satir)
                && tohum.satir.some(function (r) { return r[0] === 'sd_dry_m' && r[3] === null; })
                && kuruEl && kuruEl.dataset && kuruEl.dataset.userOverride !== 'true'
                && kuruEl.dataset.tohumDegeri === String(kuruEl.value));
            // 3.1.0 (G1): tohum faydalı yükü zaten düştüyse (advanced.html
            // trajAraciEsitle) alan yükü içermez; uyarı yalnız içeriyorsa.
            const trajToplam = parseFloat(($('final_mass') || {}).value);
            const yukDusuldu = Math.abs(trajToplam - alanKg - yukKg) <= 0.01;
            if (tohumlu && !yukDusuldu) {
                ekle(T('sixdof.dryMassSeededHasPayload',
                    'This field was filled from the trajectory panel Final Mass, which already contains the payload: with the Payload fields filled the payload is counted twice. Subtract it from this field or empty the Payload fields.'));
                uyari = true;
            }
        }
        return { metin: metin, uyari: uyari };
    }

    // V306/UÇUŞ-2 (BAYAT DEVİR 2, 6-DOF ayağı): önceki motor hesabının
    // koşusu ekrandan kalkar; durum satırı nedenini söyler.
    function eskiKosuyuTemizle() {
        lastRender = null;
        lastRenderSonuc = null;
        semaSunucu = null;   // ONARIM2-UÇUŞ-PANEL (M7-UCUS-3): şema önizlemeye döner
        const badges = $('sd_badges');
        if (badges) badges.innerHTML = '';
        ['sd_plot_alt', 'sd_plot_alpha', 'sd_plot_track'].forEach(function (id) {
            const el = $(id);
            if (!el) return;
            if (window.Plotly && Plotly.purge) { try { Plotly.purge(el); } catch (e) { /* yok */ } }
            el.innerHTML = '';
            el.style.display = 'none';
        });
        const kiyas = $('sd_ork_compare');
        if (kiyas) kiyas.innerHTML = '';
        if (window.HRMACalkanti) window.HRMACalkanti.sixdofTemizle();
        const status = $('sd_status');
        if (status) status.textContent = T('sixdof.staleRun',
            'The engine was recalculated; the previous 6-DOF result belonged to the earlier design and was cleared. Run it again.');
    }

    // V306/UÇUŞ-2: çözücüye giden gövdenin UÇAN impulsu [N·s] ve eğrinin
    // başlangıç anı. Kural çözücüyle aynı (trajectory_analysis.
    // normalize_thrust_curve): eğri t[0] > 0'da başlıyorsa motor t = 0'da
    // F[0] ile yanıyor sayılır (örtük ateşleme), integrale F[0]·t[0] eklenir.
    // Sabit itkide F·t_b. Okunamazsa null (sayı uydurulmaz).
    function ucanImpuls(pl) {
        const c = pl && pl.thrust_curve;
        if (c && Array.isArray(c.time) && Array.isArray(c.thrust)
                && c.time.length >= 2 && c.time.length === c.thrust.length) {
            let imp = 0;
            for (let i = 1; i < c.time.length; i++) {
                imp += 0.5 * (c.thrust[i] + c.thrust[i - 1]) * (c.time[i] - c.time[i - 1]);
            }
            const t0 = Number(c.time[0]);
            if (t0 > 0) imp += Number(c.thrust[0]) * t0;
            return isFinite(imp) ? { ucan_impuls_ns: imp, egri_t0_s: t0 } : {};
        }
        const f = Number(pl && pl.thrust), tb = Number(pl && pl.burn_time);
        return (isFinite(f) && isFinite(tb) && f > 0 && tb > 0)
            ? { ucan_impuls_ns: f * tb, egri_t0_s: null } : {};
    }

    // V306/UÇUŞ-2: bitiş nedeninin ekran adı (grafik başlığı; rozet bloğu
    // aynı tabloyu kendi içinde taşır — node bekçisi bloğu tek başına koşar).
    function bitisEtiketi(kod) {
        const TABLO = {
            ground: ['sixdof.endGround', 'Ground impact'],
            tumble_detected: ['sixdof.endTumble', 'Tumble'],
            time_limit: ['sixdof.endTimeLimit', 'Integration time limit'],
            solver_failed: ['sixdof.endSolverFailed', 'Solver did not converge'],
        };
        const e = TABLO[kod];
        return e ? T(e[0], e[1]) : '—';
    }

    // V307/UÇUŞ-GÖVDE (kalem 6): sınır aşılan bağlaşık koşunun irtifa
    // grafiği başlığı (yanıtın calkanti.yayim kaydından); kayıt yoksa null.
    // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-4 a, M7-UCUS-17): ORTAK istemci
    // kuralı (brif_20kas/ONARIM2_ORTAK.md) — iki neden kodundan biri geldiyse
    // bağlaşık koşu yayımlanmaz; geçerlilik sınırı `t_gecersiz_bas_s`, null
    // ise FAIL-CLOSED (koşunun tamamı geçerlilik dışı). Başlık nedeni adıyla
    // söyler; kayıt yoksa ya da neden yoksa null.
    function bagliGecersizBaslik(data) {
        const y = data && data.calkanti && data.calkanti.yayim;
        if (!y || (y.neden_kodu !== 'BAGLASIK_KOSU_DOGRUSAL_SINIRI_ASTI'
                   && y.neden_kodu !== 'BAGLASIK_KOSU_KARARSIZ_PENCERE')) return null;
        if (!(typeof y.t_gecersiz_bas_s === 'number' && isFinite(y.t_gecersiz_bas_s))) {
            return T('sixdof.chartAltCoupledNoLimit',
                'Altitude & Mach — coupled run outside validity (validity limit not known); the coupled run is not drawn');
        }
        if (y.neden_kodu === 'BAGLASIK_KOSU_KARARSIZ_PENCERE') {
            return TF('sixdof.chartAltCoupledWindow', { t: sayiEkran(y.t_gecersiz_bas_s, 2) },
                'Altitude & Mach — slosh instability window from t = {t} s; the coupled run is drawn only up to that time');
        }
        return TF('sixdof.chartAltCoupledInvalid', { t: sayiEkran(y.t_gecersiz_bas_s, 2) },
            'Altitude & Mach — coupled run not valid after t = {t} s; drawn only up to that time');
    }

    // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-17): "yayımlanmaz" denen bağlaşık
    // koşu grafiklerde geçerlilik sınırından sonra ÇİZİLMEZ (fare okuması da
    // geçersiz bölgeden sayı vermez). Serideki zamana eşit uzunluktaki her
    // dizi t ≤ t_gecersiz_bas_s örneklerine kesilir; sınır bilinmiyorsa seri
    // boştur (FAIL-CLOSED). Neden yoksa seri olduğu gibi döner.
    // Dönüş: { ser, kesildi }.
    function bagliGecerliSeri(ser, data) {
        const y = data && data.calkanti && data.calkanti.yayim;
        if (!ser || !Array.isArray(ser.time) || !y
            || (y.neden_kodu !== 'BAGLASIK_KOSU_DOGRUSAL_SINIRI_ASTI'
                && y.neden_kodu !== 'BAGLASIK_KOSU_KARARSIZ_PENCERE')) {
            return { ser: ser, kesildi: false };
        }
        const tS = (typeof y.t_gecersiz_bas_s === 'number' && isFinite(y.t_gecersiz_bas_s))
            ? y.t_gecersiz_bas_s : null;
        const n = ser.time.length;
        let k = 0;
        if (tS !== null) {
            while (k < n && typeof ser.time[k] === 'number' && ser.time[k] <= tS) k++;
        }
        const kes = {};
        Object.keys(ser).forEach(function (a) {
            kes[a] = (Array.isArray(ser[a]) && ser[a].length === n) ? ser[a].slice(0, k) : ser[a];
        });
        return { ser: kes, kesildi: true };
    }

    function render(data, usedCurve, sayfaMotoru, aracKuru) {
        lastRender = { data: data, usedCurve: usedCurve,
                       sayfaMotoru: sayfaMotoru, aracKuru: aracKuru };
        const s = data.summary;
        const ser = data.series;
        const badges = $('sd_badges');

        // ==============================================================
        // NULL ALAN KAPISI (Faz 5 / H1-B10)
        // --------------------------------------------------------------
        // Uç, ölçemediği büyüklüğü BİLEREK `null` yayımlıyor: çözücü
        // çöktüğünde ve zirveye varılmadan entegrasyon ufkuna dayanıldığında
        // (`end_reason = 'time_limit'`) apoje / apoje anı / kararlılık
        // hükmü null döner.
        // ÖLÇÜLDÜ (2026-08-03, POST /api/six-dof-analysis,
        // {dry_mass:20, propellant_mass:10, thrust:3000, burn_time:5, t_max:1}):
        //   HTTP 200, summary.apogee = null, apogee_time = null, stable = null
        // ESKİ KOD `s.apogee_time.toFixed(1)` çağırıyordu -> TypeError
        // ("Cannot read properties of null (reading 'toFixed')"); paneldeki
        // try/catch bunu yakalayıp durum satırına ham JS mesajını basıyordu.
        // Kullanıcı "entegrasyon zirveye varmadan bitti" yerine ayrıştırıcı
        // gürültüsü görüyordu. Ayrıca `s.stable` null iken `s.stable ? ... : ...`
        // dalı UYDURMA BİR HÜKÜM basıyordu: ölçülmemiş kararlılık "UNSTABLE"
        // diye gösteriliyordu.
        // Kural: sayı yoksa SAYI BASILMAZ; niçin olmadığı yazılır.
        // ==============================================================
        const numOf = (v) => (typeof v === 'number' && Number.isFinite(v)) ? v : null;
        // ÖH D37 A1b panel-js · DV36-04 (denetçi 2. tur, Ş1) — rozet
        // ondalığı ekran kanonundan (`I18N.number`). Yardımcı BİLEREK bu
        // bloğun İÇİNDE: tests/test_faz5_ui.py rozet bloğunu (numOf
        // satırından rozet HTML'inin yazıldığı satıra kadar) dosyadan kesip
        // node'da koşturuyor ve modül düzeyindeki `sayiEkran`ı enjekte etmiyor
        // (`_buildAlphaFigure` içindeki `notSayi` emsali). Modül düzeyindeki
        // `sayiEkran`a bağlanan ilk sürüm o harness'ta ReferenceError verdi
        // (ölçüldü). Node'da `window` yoktur → nokta (eski davranış).
        const rozetSayi = (v, n) => ((typeof window !== 'undefined'
                && window.I18N && typeof window.I18N.number === 'function')
            ? window.I18N.number(v, n) : v.toFixed(n));
        const fx = (v, d) => { const n = numOf(v); return n === null ? null : rozetSayi(n, d); };

        // V306/UÇUŞ-2 (M-SIVI-25, M-KATI-25, M-HIBRIT-30) — TEK HÜKÜM.
        // Uçuş apojeye varmadıysa (kalkış yok, itki altında / apojeden önce
        // yere çarpma, takla) rozet KARARLILIK değil uçuşun nasıl bittiğini
        // söyler. Apojeye varan uçuşta kararlılık hükmü adlı nedeniyle
        // (statik marj ≤ 1 kalibre ya da atmosferdeki α > doğrusal sınır)
        // ve aşırı kararlılık niteleyicisiyle TEK rozettir; marj rozeti
        // yalnız sayıyı taşır (eskiden ayrı bir 'OVER-STABLE' hükmü vardı).
        const fv = (s && s.flight_verdict && typeof s.flight_verdict === 'object')
            ? s.flight_verdict : null;
        const fvT = fx(fv && fv.t_end_s, 1);
        const fvTb = fx(fv && fv.burn_time_s, 1);
        const fvV = fx(fv && fv.speed_at_end_m_s, 0);
        const smUst = (numOf(s.static_margin_full) !== null && numOf(s.static_margin_empty) !== null)
            ? Math.max(s.static_margin_full, s.static_margin_empty) : null;
        // V307/UÇUŞ-GÖVDE (kalem 6): bağlaşık (çalkantılı) koşu doğrusal
        // geçerlilik sınırını aştıysa tüm-uçuş sayıları yanıtta YOKTUR
        // (apoje, hız, Mach, α, sürüklenme, kararlılık); rozet nedenini ve
        // ilk aşım anını yazar. Çalkantısız referans koşu, etiketiyle,
        // çalkantı alt bölümünün uyarısında durur (calkanti_panel.js).
        const yayim = (typeof data !== 'undefined' && data && data.calkanti
                && data.calkanti.yayim && typeof data.calkanti.yayim === 'object')
            ? data.calkanti.yayim : null;
        // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-4 a): ORTAK istemci kuralı — iki
        // neden kodu (sınır aşımı ⟷ kararsızlık penceresi), geçerlilik sınırı
        // `t_gecersiz_bas_s` (null → FAIL-CLOSED: koşunun tamamı dışarıda);
        // rozet nedeni adıyla söyler, yayımlanan uçuş sayıları aşağıda
        // "çalkantısız referans koşu" etiketiyle rijit koşudandır.
        const bagliSinirAsti = !!(yayim
            && yayim.neden_kodu === 'BAGLASIK_KOSU_DOGRUSAL_SINIRI_ASTI');
        const bagliPencere = !!(yayim
            && yayim.neden_kodu === 'BAGLASIK_KOSU_KARARSIZ_PENCERE');
        const bagliGecersiz = bagliSinirAsti || bagliPencere;
        const bagliSinirT = bagliGecersiz ? fx(yayim.t_gecersiz_bas_s, 2) : null;
        let html;
        if (bagliGecersiz && bagliSinirT === null) {
            html = badge(TF('sixdof.coupledWholeInvalid',
                { neden: bagliPencere
                    ? T('sixdof.coupledReasonWindow', 'there is a slosh-induced instability window in the burn')
                    : T('sixdof.coupledReasonLimit', 'the slosh amplitude passed the linear validity limit') },
                'Coupled run outside validity — {neden}, and the time from which the coupled run is invalid is not known, so the whole coupled run is treated as outside validity; its apogee, speed, angle of attack, drift and stability verdict are not reported'),
                'err');
        } else if (bagliPencere) {
            html = badge(TF('sixdof.coupledWindow', { t: bagliSinirT },
                'Slosh-induced instability window in the burn (from t = {t} s) — whether the slosh amplitude passes the linear limit depends on the initial disturbance, so the coupled run after that time is outside validity; apogee, speed, angle of attack, drift and the stability verdict of the coupled run are not reported'),
                'err');
        } else if (bagliSinirAsti) {
            html = badge(TF('sixdof.coupledInvalid',
                { t: bagliSinirT },
                'Coupled model passed the linear validity limit at t = {t} s — the trajectory estimate after that time is invalid; apogee, speed, angle of attack, drift and the stability verdict of the coupled run are not reported'),
                'err');
        } else if (fv && fv.flight === 'no_liftoff') {
            html = badge(TF('sixdof.verdictNoLiftoff',
                { tw: fx(s.thrust_to_weight_at_ignition, 2) || '—' },
                'No liftoff — thrust-to-weight at ignition {tw}: the vehicle does not leave the pad; no apogee and no stability verdict'),
                'err');
        } else if (fv && fv.flight === 'ground_impact_under_power') {
            html = badge(TF('sixdof.verdictGroundUnderPower',
                { t: fvT || '—', tb: fvTb || '—', v: fvV || '—' },
                'Ground impact under power at t = {t} s (burn {tb} s, {v} m/s): the flight failed; no stability verdict'),
                'err');
        } else if (fv && fv.flight === 'ground_impact_before_apogee') {
            html = badge(TF('sixdof.verdictGroundBeforeApogee',
                { t: fvT || '—', v: fvV || '—' },
                'Ground impact before apogee at t = {t} s ({v} m/s): the flight failed; no stability verdict'),
                'err');
        } else if (fv && fv.flight === 'tumble') {
            html = badge(T('sixdof.verdictTumble',
                'Tumble — the body rate passed the tumble threshold while climbing; no apogee and no stability verdict'),
                'err');
        } else if (numOf(s.stable) === null && typeof s.stable !== 'boolean') {
            html = badge(T('sixdof.stabilityNotEvaluated',
                           'Stability not evaluated'), 'warn');
        } else if (s.stable) {
            html = badge(smUst !== null && smUst > 3
                ? T('sixdof.bandStable', 'Stable') + ' — ' + T('sixdof.bandOverstable', 'Overstable')
                : (smUst !== null && smUst > 2
                    ? T('sixdof.bandSlightlyOver', 'Stable (slightly overstable)')
                    : T('sixdof.bandStable', 'Stable')), 'ok');
        } else if (fv && fv.stability === 'alpha_above_linear_limit') {
            const alphaPen = (typeof data !== 'undefined' && data && data.alpha_window)
                ? data.alpha_window : null;
            // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-10): bu hüküm kodu yalnız
            // statik marj eşiğin üstündeyken gelir (stability_verdict_code);
            // neden uçuşun kendisidir — ray çıkış hızı ve oradaki bağıl
            // rüzgâr açısı çözümden adıyla yazılır.
            const rayV = fx(s.rail_exit_speed_m_s, 1);
            const rayA = fx(s.rail_exit_alpha_deg, 1);
            const smF = fx(s.static_margin_full, 2), smE = fx(s.static_margin_empty, 2);
            html = badge(TF('sixdof.verdictAlphaLimit',
                { a: fx(s.max_alpha_deg, 1) || '—',
                  lim: fx(alphaPen && alphaPen.linear_limit_deg, 0) || '—' },
                'Unstable — angle of attack {a} deg in the atmosphere is above the {lim} deg linear-aerodynamics limit')
                + ((smF !== null && smE !== null)
                    ? ' — ' + ((rayV !== null && rayA !== null)
                        ? TF('sixdof.verdictAlphaRailCause',
                            { f: smF, e: smE, v: rayV, ra: rayA, t: fx(s.rail_exit_time_s, 3) },
                            'the static margin is adequate ({f} / {e} cal); the cause is the flight itself: the vehicle leaves the rail at {v} m/s (t = {t} s) and the relative wind there is at {ra} deg to the vehicle axis')
                        : TF('sixdof.verdictAlphaFlightCause', { f: smF, e: smE },
                            'the static margin is adequate ({f} / {e} cal); the cause is the flight itself (wind, rail exit speed)'))
                    : ''),
                'err');
        } else if (fv && fv.stability === 'static_margin_at_or_below_1_cal') {
            html = badge(T('sixdof.verdictMarginLow',
                'Unstable — static margin at or below 1 calibre'), 'err');
        } else {
            html = badge(T('sixdof.unstable', 'Unstable'), 'err');
        }

        const apKm = fx(numOf(s.apogee) === null ? null : s.apogee / 1000, 2);
        const apT = fx(s.apogee_time, 1);
        if (apKm !== null && apT !== null) {
            // ÖH D19 / P4B3-21 — APOJENİN DATUMU EKRANDA.
            // Bu çözücünün apojesi SAHA ÜSTÜdür (AGL), kardeş 2B panelinin
            // apojesi DENİZ SEVİYESİNDENdir. İkisi de "Apogee" başlığıyla
            // gösterilince 1500 m'lik bir sahada 1500 m'lik sahte bir fark
            // doğuyordu. Datum sunucudan gelir (`summary.apogee_datum`);
            // AGL/MSL birim simgeleridir, yeni i18n anahtarı uydurulmaz ve
            // çeviri kulvarının sahasına girilmez.
            const apDatum = (s.apogee_datum === 'above_launch_site') ? ' AGL'
                : (s.apogee_datum === 'mean_sea_level') ? ' MSL' : '';
            // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-14): metre çözünürlüğü aynı
            // rozette (sürüm notundaki apoje ekrandan doğrulanabilsin; katı
            // panelinde çalkantı alt bölümünün metre satırı yok).
            html += badge(TF('sixdof.badgeApogee', { km: apKm, m: fx(s.apogee, 1), t: apT },
                             'Apogee {km} km ({m} m) @ {t} s') + apDatum, 'info');
            const apElev = numOf(s.launch_site_elevation_m);
            const apMsl = numOf(s.apogee_msl_m);
            if (s.apogee_datum === 'above_launch_site'
                && apElev !== null && apElev > 0 && apMsl !== null) {
                // ÖH D25 / P4B3-21 ŞARTI + OH-D24-15 — İKİNCİ APOJE ROZETİ
                // ÇEVİRİ KANALINDAN GEÇER. Kardeş rozet (badgeApogee) zaten
                // TF() ile veriliyordu; bu satır İngilizce sabit dizeydi, yani
                // TR kullanıcıya İngilizce sızıyordu ve i18n süpürme bekçileri
                // deseni göremiyordu. AGL/MSL/ASL birim simgeleridir, metnin
                // içinde kalır; datum SUNUCUDAN gelir (`apogee_datum`).
                html += badge(TF('sixdof.badgeApogeeMsl',
                                 { m: fx(apElev, 0), km: fx(apMsl / 1000, 2) },
                                 'Site {m} m ASL \u2192 apogee {km} km MSL'),
                              'info');
            }
        } else if (s.lifted_off === false) {
            // ÖH D17 / P4B3-13 — KALKMAYAN ARAÇ. V306/UÇUŞ-2 (M-KATI-29 S3):
            // gerekçe artık yukarıdaki hüküm rozetinde, ekranın dilinde
            // (`sixdof.verdictNoLiftoff`, T/W sayısıyla). Sunucunun İngilizce
            // gerekçesi (`apogee_withheld_because`) yalnız hüküm alanı
            // yoksa (eski yanıt) basılır.
            if (!fv) {
                html += badge(String(s.apogee_withheld_because
                                     || 'NO LIFTOFF — the vehicle never left the pad'),
                              'err');
            }
        } else if (!bagliGecersiz && numOf(s.static_margin_full) !== null
                && numOf(s.static_margin_empty) !== null
                && (s.static_margin_full <= 0 || s.static_margin_empty <= 0)) {
            // V307/ONARIM-UÇUŞ (M7-UCUS-5/16): negatif statik marjda apoje
            // TEK kuralla yayımlanmaz (six_dof_trajectory.solve); neden adıyla.
            html += badge(T('sixdof.apogeeNegativeMargin',
                            'Apogee not reported — negative static margin: the centre of pressure is ahead of the centre of gravity, the vehicle turns away from its flight path and the highest point of the run is not an apogee'),
                          'err');
        } else if (!bagliGecersiz) {
            html += badge(T('sixdof.apogeeNotReported',
                            'Apogee not reported — the integration ended before '
                            + 'a peak was found'), 'warn');
        }
        // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-4 a, ORTAK istemci kuralı 3):
        // bağlaşık koşu yayımlanmadıysa yayımlanan uçuş sayısı rijit koşunun
        // apojesidir ve "çalkantısız referans koşu" etiketiyle durur (alan:
        // calkanti.rijit_karsilastirma). Apoje yoksa basılmaz; nedeni
        // çalkantı alt bölümünde.
        const rijit = (bagliGecersiz && typeof data !== 'undefined' && data && data.calkanti
                && data.calkanti.rijit_karsilastirma
                && typeof data.calkanti.rijit_karsilastirma === 'object')
            ? data.calkanti.rijit_karsilastirma : null;
        const rjM = fx(rijit && rijit.apogee, 1);
        const rjT = fx(rijit && rijit.apogee_time, 1);
        if (rjM !== null && rjT !== null) {
            html += badge(TF('sixdof.badgeRigidRefApogee',
                { km: fx(rijit.apogee / 1000, 2), m: rjM, t: rjT,
                  datum: (s.apogee_datum === 'above_launch_site') ? ' AGL'
                      : (s.apogee_datum === 'mean_sea_level') ? ' MSL' : '' },
                'SLOSH-FREE REFERENCE RUN — APOGEE {km} km ({m} m) @ {t} s{datum}; not a performance estimate of the vehicle with slosh, neither a safe flight nor a conservative bound'),
                'warn');
        }

        // ÖH D23 / P4B3-29 — HANGİ RAY BOYUYLA UÇTU?
        // Ray boyu, ray çıkış hızının birinci mertebe girdisidir ve çözücüde
        // ray fazı boyunca tutumu kilitler. Çözücü D21'den beri hangi sayıyı
        // kullandığını (`rail_length_m`) ve o sayının bir ÖLÇÜ mü yoksa depo
        // VARSAYILANI mı olduğunu (`rail_length_source`) yayımlıyor; uç bu
        // dalgada iki alanı da özete taşıdı. Panel artık ikisini de basar:
        // varsayılan kullanıldıysa kullanıcı bunu ekranda görür, sayı
        // sessizce "benim verdiğim" sanılmaz. Sayı UYDURULMAZ — alanlar
        // yoksa hiçbir şey basılmaz.
        const railM = numOf(s.rail_length_m);
        if (railM !== null) {
            const railSrc = s.rail_length_source === 'supplied'
                ? T('sixdof.railSupplied', 'supplied')
                : T('sixdof.railDefault', 'calculation default, not a measurement');
            html += badge(T('sixdof.railLength', 'Launch rail') + ' '
                          + fx(railM, 2) + ' m (' + railSrc + ')',
                          s.rail_length_source === 'supplied' ? 'info' : 'warn');
        }
        // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-10): ray çıkış hızı/anı, o andaki
        // bağıl rüzgâr açısı ve ateşlemedeki itki/ağırlık — çözücünün kendi
        // çözümünden. Bağlaşık koşu yayımlanmadıysa ray çıkışı yalnız
        // geçerlilik sınırından önceyse basılır (sınır yoksa basılmaz).
        const rayT = numOf(s.rail_exit_time_s);
        const rayGecerli = rayT !== null && (!bagliGecersiz
            || (numOf(yayim.t_gecersiz_bas_s) !== null && rayT <= yayim.t_gecersiz_bas_s));
        if (rayGecerli && fx(s.rail_exit_speed_m_s, 1) !== null) {
            html += badge(TF('sixdof.badgeRailExit',
                { v: fx(s.rail_exit_speed_m_s, 1), t: fx(rayT, 3) },
                'Rail exit {v} m/s @ t = {t} s'), 'info');
        }
        if (fx(s.thrust_to_weight_at_ignition, 2) !== null) {
            html += badge(TF('sixdof.badgeThrustWeight',
                { tw: fx(s.thrust_to_weight_at_ignition, 2) },
                'Thrust/weight at ignition {tw}'), 'info');
        }

        // ÖH D15 / P11B5-09 — BÜYÜKLÜK KAPISI YOK.
        // ÖLÇÜLDÜ (once.json, gerçek /api/six-dof-analysis, thrust = 1e9 N,
        // HTTP 200, status='success'):
        //   summary.max_speed = 606.995.967,5 m/s = 2,025 c
        //   summary.max_mach  = 2.214.535,54      -> ekranda NÖTR cyan
        //   summary.apogee    = null              -> "APOGEE NOT REPORTED"
        //   series.altitude son değeri = 2,41e11 m
        // En açık saçmalık (hız) ekranda HİÇ yoktu: `max_speed` yalnız .ork
        // karşılaştırma kartında basılıyor. Işık hızının iki katı bir sonuç
        // "bilgi" rengiyle duruyordu.
        //
        // Kapı: hız fiziksel üst sınırı aşarsa koşum FİZİKSEL DEĞİLDİR —
        // max_speed makine alan adıyla basılır ve hem o rozet hem Mach
        // rozeti `err` olur. Sınırın altında eski nötr davranış korunur
        // (aşırı düzeltme yok); alan yoksa hiçbir şey iddia edilmez.
        // c: CODATA 2018 tanım değeri (SI, tam sayı) — yalnız burada kullanılır.
        const C_LIGHT_M_S = 299792458;
        const maxSpeed = numOf(s.max_speed);
        const nonPhysical = (maxSpeed !== null && maxSpeed >= C_LIGHT_M_S);
        if (maxSpeed !== null) {
            // V306/UÇUŞ (dil): ham alan adı değil, etiket (EN/TR).
            html += badge(TF('sixdof.badgeMaxSpeed', { v: rozetSayi(maxSpeed, 1) },
                             'Max speed {v} m/s')
                + (nonPhysical
                    ? ' = ' + rozetSayi(maxSpeed / C_LIGHT_M_S, 3) + ' c' : ''),
                nonPhysical ? 'err' : 'info');
        }
        const mach = fx(s.max_mach, 2);
        if (mach !== null) {
            html += badge(TF('sixdof.badgeMaxMach', { m: mach }, 'Max Mach {m}'),
                          nonPhysical ? 'err' : 'info');
        }
        const alpha = fx(s.max_alpha_deg, 1);
        if (alpha !== null) {
            // V306/UÇUŞ-2 (M-KATI-25): hükme giren α yalnız q > %1 q_max
            // bölgesindedir; havasız bölgedeki α ayrı ve bilgi amaçlı.
            const alphaDusukQ = fx(s.max_alpha_low_q_deg, 1);
            html += badge(TF('sixdof.badgeMaxAlpha', { a: alpha }, 'Max α {a} deg')
                + ((alphaDusukQ !== null && s.max_alpha_low_q_deg > s.max_alpha_deg)
                    ? ' · ' + TF('sixdof.alphaLowQ', { a: alphaDusukQ },
                        'above the atmosphere (q < 1% q_max): {a} deg, information only')
                    : ''),
                s.max_alpha_deg < 10 ? 'ok' : 'warn');
        }
        // V307/S2-KALINTI (NK3-S-8) — UÇUŞ SONU YATAY UZAKLIK EKRANDA.
        // ÖLÇÜLDÜ (NK3-S L4, 9 Kas): uç ``lateral_drift_at_end = 404,97 m``
        // yayımlıyor ve yer izi grafiği o sürüklenmeyi çiziyordu; panel sayıyı
        // hiç basmıyor, Coriolis notu ise "yanal sapma sıfır olarak
        // raporlanıyor" diyordu. Çözücüde (six_dof_trajectory.solve) bu alan
        // yer izinin son noktasının fırlatma noktasına yatay uzaklığıdır
        // (hypot(kuzey, doğu)); enlem yoksa yalnız Coriolis İVMESİ kapalıdır,
        // sıfır diye yayımlanan bir sapma yoktur. Sayı adıyla ve yer iziyle
        // aynı kaynaktan basılır; alan yoksa rozet yok.
        const yatayUzaklik = fx(s.lateral_drift_at_end, 0);
        if (yatayUzaklik !== null) {
            html += badge(TF('sixdof.badgeHorizDist', { m: yatayUzaklik },
                'Horizontal distance at flight end {m} m (end of the ground track)'), 'info');
        }
        // NASA amatör roket pratiği: hedef 1.5-2 kalibre; >3 aşırı-stabil
        // (rüzgâra dönme + irtifa kaybı) — 2026-07-15 GPT-5.6 çapraz kontrol önerisi
        const smFull = numOf(s.static_margin_full);
        const smEmpty = numOf(s.static_margin_empty);
        if (smFull !== null && smEmpty !== null) {
            const smMin = Math.min(smFull, smEmpty);
            const smMax = Math.max(smFull, smEmpty);
            const smKind = smMin <= 1 ? 'err' : (smMax > 3 ? 'warn' : 'ok');
            // V306/UÇUŞ-2 (M-HIBRIT-30): marj rozeti yalnız SAYIDIR; aşırı
            // kararlılık niteleyicisi hüküm rozetinde (tek hüküm kümesi).
            html += badge(TF('sixdof.badgeMargin',
                             { full: rozetSayi(smFull, 2), empty: rozetSayi(smEmpty, 2) },
                             'Margin {full} / {empty} cal'), smKind);
        }
        // V307/AĞIRLIK-MERKEZİ: ağırlık merkezi bileşenlerden kurulduysa
        // (uç künyesi x_cg_source = components) kaynağı ve sayısı rozette.
        const kunyeCg = (typeof data !== 'undefined' && data && data.stability_basis) || {};
        if (kunyeCg.x_cg_source === 'components'
                && numOf(s.x_cg_full) !== null && numOf(s.x_cg_empty) !== null) {
            // Yerleşim seçimleri adıyla (uç künyesi x_cg_components.basis'in
            // ekran karşılığı) rozetin ipucunda.
            html += '<span title="' + escapeHtml(T('sixdof.cgComponentsBasis',
                'Placement (HRMA choice): engine dry mass at mid engine length; liquid tank structure at mid tank; propellant as a liquid column settled on the aft tank bottom (the same fill model as the slosh model), reserve and residual propellant in their tank; hybrid fuel grain and solid propellant at mid engine; dry mass the engine does not publish spread along the body (centre at L/2). Enter the centre of gravity yourself (Component mode) to override.'))
                + '">' + badge(TF('sixdof.badgeCgComponents',
                             { full: rozetSayi(s.x_cg_full, 3), empty: rozetSayi(s.x_cg_empty, 3) },
                             'CG from components (declared placement) {full} / {empty} m'), 'info') + '</span>';
        }
        const cnAlpha = fx(s.cn_alpha, 2);
        const xCp = fx(s.x_cp, 3);
        if (cnAlpha !== null && xCp !== null) {
            html += badge(`CNα ${cnAlpha} · CP ${xCp} m`, 'info');
        }
        // V306/UÇUŞ NR-12: itici tankları gövdeye sığmıyorsa (uç hükmü,
        // flight_vehicle.airframe_volume_conflicts) açık uyarı rozeti.
        // (Rozet bloğu node bekçilerinde `data` olmadan kesilip koşuyor:
        // erişim typeof ile korunur.)
        ((typeof data !== 'undefined' && data
          && Array.isArray(data.airframe_volume_conflicts))
            ? data.airframe_volume_conflicts : [])
            .forEach(function (c) {
                if (!c || !numOf(c.propellant_volume_m3)) return;
                // V306/UÇUŞ-2 (taban kırmızısı): gövde hacmi yanıtta yoksa
                // sıfır UYDURULMAZ — sayı yerine '—' basılır. (Uç hacmi her
                // çelişkide yayımlar; 0 da meşru bir değerdir: motor + burun
                // gövdeyi doldurmuş.)
                const icHacim = numOf(c.body_volume_available_m3);
                html += badge(TF('sixdof.propellantDoesNotFit', {
                    need: rozetSayi(c.propellant_volume_m3, 3),
                    have: icHacim === null ? '—' : rozetSayi(icHacim, 3) },
                    'Propellant does not fit: tanks {need} m³ > body {have} m³'), 'err');
            });
        // V301/H-PANEL (NK-14): rozet itkinin NEREDEN geldiğini de söyler.
        // V306/UÇUŞ-2 (M-HIBRIT-1): "HESAPLANAN EĞRİ" her durumda aynıydı;
        // artık SEÇİLEN kaynağın adı (motorun regüle / boşalma eğrisi, katı
        // motorun eğrisi, sıvının sabit itkisi, Zaman Çözümlü, motor dosyası,
        // form) ve uçan toplam impuls yazılır.
        const KAYNAK_ETIKETI = {
            motor_regulated: ['sixdof.srcMotorRegulated', 'Engine curve (regulated feed)'],
            motor_blowdown: ['sixdof.srcMotorBlowdown', 'Engine curve (N₂O tank blowdown)'],
            motor_thrust_curve: ['sixdof.srcMotorCurve', 'Engine thrust curve'],
            motor_constant: ['sixdof.srcMotorConstant', 'Engine thrust (constant)'],
            transient: ['sixdof.srcTransientBadge', 'Time-resolved panel curve'],
            imported: ['sixdof.srcImportedBadge', 'Motor file'],
        };
        const kaynakKodu = sayfaMotoru && sayfaMotoru.curve_source;
        const kaynakEt = kaynakKodu && KAYNAK_ETIKETI[kaynakKodu];
        // ∫F dt UÇAN impulstur (çözücüye giden gövdeden). Motorun kendi
        // yayımladığı impuls ondan farklıysa (ölçüldü: hibrit N₂O boşalma
        // serisi t = 0,02-0,07 s'de başlıyor, %0,56) ikisi yan yana ve
        // nedeniyle yazılır (tek büyüklük, tek sayı kuralı).
        const ucanImp = numOf(sayfaMotoru && sayfaMotoru.ucan_impuls_ns);
        const impulsMetni = fx(ucanImp, 0);
        const motorYayin = sayfaMotoru ? numOf(sayfaMotoru.motor_published_impulse_ns) : null;
        const motorImp = (motorYayin !== null) ? motorYayin
            : (sayfaMotoru ? numOf(sayfaMotoru.total_impulse_ns) : null);
        let impulsFarki = '';
        if (ucanImp !== null && motorImp !== null
                && String(kaynakKodu || '').indexOf('motor_') === 0
                && Math.abs(ucanImp - motorImp) > 1e-4 * Math.abs(motorImp)) {
            const t0 = numOf(sayfaMotoru.egri_t0_s);
            impulsFarki = ' · ' + ((t0 !== null && t0 > 0)
                ? TF('sixdof.impulseMotorDiff', { m: rozetSayi(motorImp, 0), t0: rozetSayi(t0, 3) },
                    'the engine publishes {m} N·s: its curve starts at t = {t0} s and the flight holds the first thrust value from ignition (t = 0)')
                : TF('sixdof.impulseMotorPublished', { m: rozetSayi(motorImp, 0) },
                    'the engine publishes {m} N·s'));
        }
        html += badge(T('sixdof.thrustBadge', 'Thrust') + ': '
            + (kaynakEt ? T(kaynakEt[0], kaynakEt[1])
               : (usedCurve ? T('sixdof.computedCurve', 'Computed curve')
                            : T('sixdof.constantThrust', 'Constant')))
            + ((sayfaMotoru && kaynakKodu !== 'imported')
                ? ' — ' + T('sixdof.fromPageCalc', 'Page calculation') : '')
            + (impulsMetni !== null ? ' · ∫F dt = ' + impulsMetni + ' N·s' : '')
            + impulsFarki, 'info');
        // V306/UÇUŞ-2 (M-SIVI-18, M-HIBRIT-34): itkinin irtifa düzeltmesi
        // uygulandı mı — ucun künyesinden; uygulanmadıysa ekranda UYARI.
        const telafi = (typeof data !== 'undefined' && data
                        && data.thrust_altitude_compensation) || null;
        if (telafi && telafi.modelled === true) {
            html += badge(TF('sixdof.altCompOn',
                { ae: fx(telafi.nozzle_exit_area_m2 * 1e4, 2) || '—',
                  p: fx(telafi.reference_pressure_pa, 0) || '—',
                  dv: fx(telafi.vacuum_thrust_increment_n, 1) || '—' },
                'Thrust corrected for altitude: F(h) = F_ref + (p_ref − p_a)·A_e, A_e = {ae} cm², p_ref = {p} Pa, +{dv} N in vacuum'),
                'info');
            if (telafi.site_pressure_above_reference === true) {
                html += badge(T('sixdof.altCompBelowRef',
                    'Launch site pressure is above the pressure the thrust was computed at: the nozzle runs more over-expanded there; if it separates the low-altitude thrust is under-predicted'),
                    'warn');
            }
        } else if (telafi && telafi.modelled === false) {
            html += badge(T('sixdof.altCompOff',
                'Thrust not corrected for altitude: this thrust source has no nozzle exit area, so thrust stays at its reference value and does not rise with altitude'),
                'warn');
        }
        // V301/H-PANEL (NK-14): araç kuru kütlesi motorun kendi kuru
        // kütlesinden küçükse kütle bütçesi fiziksel olarak olanaksızdır.
        if (sayfaMotoru && typeof sayfaMotoru.motor_dry_mass === 'number'
                && typeof aracKuru === 'number' && isFinite(aracKuru)
                && aracKuru < sayfaMotoru.motor_dry_mass) {
            html += badge(TF('sixdof.dryBelowMotor',
                { arac: rozetSayi(aracKuru, 2),
                  motor: rozetSayi(sayfaMotoru.motor_dry_mass, 2) },
                'Impossible mass budget: vehicle dry mass {arac} kg < the motor\'s own dry mass {motor} kg'),
                'err');
        }
        // V306/UÇUŞ-2 (M-SIVI-25): bitiş nedeni ham kod ('GROUND') değil,
        // ekranın dilinde. Yere çarpma / takla / kalkış yok hüküm rozetinde
        // zaten yazıyor; burada yalnız kalanlar.
        const BITIS = {
            ground: ['sixdof.endGround', 'Ground impact'],
            tumble_detected: ['sixdof.endTumble', 'Tumble'],
            time_limit: ['sixdof.endTimeLimit', 'Integration time limit'],
            solver_failed: ['sixdof.endSolverFailed', 'Solver did not converge'],
        };
        if (s.end_reason && s.end_reason !== 'apogee'
                && !(fv && ['no_liftoff', 'ground_impact_under_power',
                            'ground_impact_before_apogee', 'tumble'].indexOf(fv.flight) !== -1)) {
            const bitis = BITIS[s.end_reason];
            html += badge(T('transient.badgeEnd', 'End') + ': '
                + (bitis ? T(bitis[0], bitis[1]) : '—'), 'warn');
        }
        // V306/UÇUŞ-2 (M-HIBRIT-34): ucun uyarıları ekrana iner (eskiden
        // `summary.warnings` hiç basılmıyordu). Metin sözlükten; karşılığı
        // olmayan kod basılmaz (ham anahtar gösterilmez).
        ((s && Array.isArray(s.warnings)) ? s.warnings : []).forEach(function (w) {
            const kod = w && (w.code || w.key);
            // İrtifa düzeltmesi uyarısı yukarıdaki rozette (tek yerde).
            if (!kod || kod === 'warn.sixdof.thrust_not_altitude_compensated') return;
            const metin = TF(kod, (w && w.params) || w || {}, '');
            if (metin) html += badge(metin, w.severity === 'error' ? 'err' : 'warn');
        });
        // V306/UÇUŞ-2 (brif kalem 2): iki panelin apojesi aynı itkiyle bile
        // modelin bilinçli farkı yüzünden ayrışır — ekranda adıyla.
        // Yalnız motorun KENDİ uçuş itkisi uçuyorsa (motor_* kaynakları)
        // "aynı itki" doğrudur; Zaman Çözümlü / motor dosyası / form
        // itkisinde iki apoje kıyaslanamaz ve bu adıyla söylenir.
        html += badge((kaynakKodu && String(kaynakKodu).indexOf('motor_') === 0)
            ? T('sixdof.modelDiffNote',
                'Same thrust as the Trajectory panel. That panel is a planar point-mass model without attitude dynamics; this 6-DOF run adds attitude (the vehicle turns into the wind) and uses this panel\'s own drag coefficient, body diameter, launch angle, rail and wind, so the two apogees differ for these model and input reasons.')
            : T('sixdof.modelDiffOtherSource',
                'This run does not fly the engine\'s own flight thrust (see the thrust source); the Trajectory panel does, so the two apogees are not comparable.'),
            'info');
        badges.innerHTML = html;

        // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-3): şema koşunun çözümüyle yeniden
        // çizilir (CP, CNα, statik marj, CG); girdi değişince önizlemeye döner.
        try {
            const gSema = readGeometry();
            semaSunucu = { anahtar: semaAnahtari(gSema), xCp: numOf(s.x_cp),
                cnAlpha: numOf(s.cn_alpha), smFull: numOf(s.static_margin_full),
                smEmpty: numOf(s.static_margin_empty), cgFull: numOf(s.x_cg_full),
                cgEmpty: numOf(s.x_cg_empty) };
            drawSchematic(gSema, currentCg(null, gSema));
        } catch (e) { semaSunucu = null; }

        // .ork kayıtlı simülasyon karşılaştırma kartı (varsa)
        renderOrkComparison(s);

        // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-17): bağlaşık koşu yayımlanmadıysa
        // grafikler seriyi geçerlilik sınırında keser (sonrası çizilmez, fare
        // okuması geçersiz bölgeden sayı vermez); sınır bilinmiyorsa
        // (FAIL-CLOSED) bağlaşık koşu hiç çizilmez.
        const cizim = bagliGecerliSeri(ser, data);
        const serC = cizim.ser;
        const cizilmez = cizim.kesildi && !(serC.time && serC.time.length > 1);
        const altDiv = $('sd_plot_alt');
        altDiv.style.display = 'block';
        Plotly.newPlot(altDiv, [
            { x: serC.time, y: serC.altitude, name: T('sixdof.sAltitude', 'Altitude [m]'),
              mode: 'lines', line: { width: 3 } },
            { x: serC.time, y: serC.mach, name: 'Mach', mode: 'lines', yaxis: 'y2',
              line: { width: 2, dash: 'dot' } },
        ], {
            // Başlık "launch to apogee" diyor, rozet ise "APOGEE NOT
            // REPORTED" — aynı ekranda iki gösterge çelişiyordu (ölçüldü:
            // apogee=null, end_reason='time_limit'). Apoje yoksa iddia
            // edilmez; başlık mevcut anahtarlardan + ucun kendi end_reason
            // alanından kurulur (yeni çeviri anahtarı açılmadı).
            // V307/UÇUŞ-GÖVDE (kalem 6): bağlaşık koşu doğrusal geçerlilik
            // sınırını aştıysa apoje yayımlanmaz ama integrasyon apojede
            // bitmiş olabilir; başlık "BİTİŞ: —" yerine nedeni yazar
            // (ölçüldü: örnek sıvı, TR 1280).
            title: (numOf(s.apogee) !== null)
                ? T('sixdof.chartAlt', 'Altitude & Mach vs Time (launch to apogee)')
                : (bagliGecersizBaslik(data)
                   || (T('sixdof.sAltitude', 'Altitude [m]') + ' & Mach — '
                       + T('transient.badgeEnd', 'End') + ': '
                       + bitisEtiketi(s.end_reason))),
            xaxis: { title: T('common.axis.timeS2', 'Time [s]') },
            yaxis: { title: T('sixdof.sAltitude', 'Altitude [m]'), rangemode: 'tozero' },
            yaxis2: { title: 'Mach', overlaying: 'y', side: 'right', rangemode: 'tozero' },
            height: 400, legend: { orientation: 'h', y: 1.12 },
        }, { responsive: true, displaylogo: false });

        const alphaDiv = $('sd_plot_alpha');
        const trackDiv = $('sd_plot_track');
        if (cizilmez) {
            [alphaDiv, trackDiv, $('sd_plot_traj3d')].forEach(function (g) {
                if (g) { try { Plotly.purge(g); } catch (e) { /* grafik yok */ } g.style.display = 'none'; }
            });
            return;
        }
        alphaDiv.style.display = 'block';
        // V306/UÇUŞ-2: α penceresinin q eşiği üst seviyedeki künyede.
        drawAlphaPlot(alphaDiv, serC, Object.assign({}, s,
            { alpha_window: data.alpha_window }));

        trackDiv.style.display = 'block';
        Plotly.newPlot(trackDiv, [
            { x: serC.east, y: serC.north, mode: 'lines+markers',
              name: T('sixdof.sGroundTrack', 'Ground track'), marker: { size: 3 } },
            { x: [serC.east[0]], y: [serC.north[0]], mode: 'markers',
              name: T('sixdof.sLaunch', 'Launch'), marker: { size: 12, symbol: 'star' } },
        ], {
            title: T('sixdof.chartTrack',
                'Ground Track (North vs East) — drift into wind = weathercock'),
            xaxis: { title: T('sixdof.axisEast', 'East [m]') },
            yaxis: { title: T('sixdof.axisNorth', 'North [m]'), scaleanchor: 'x', scaleratio: 1 },
            height: 380,
        }, { responsive: true, displaylogo: false });

        // 3B yörünge (v2.5.5): doğu/kuzey/irtifa uzayında uçuş hattı, Mach
        // ile renklendirilir (colorbar); apoje işaretçisi + zemine kesikli
        // izdüşüm izi. Veri /api/six-dof-analysis serisinde zaten var;
        // scatter3d line colorbar'ı plotly.js 1.58.5'te destekli (trace
        // modülü colorbar tanımında {container:'line'} girdisi mevcut).
        // Koyu tema plotly_dark.js sarmalayıcısından otomatik gelir.
        const trajDiv = $('sd_plot_traj3d');
        if (trajDiv && serC.east && serC.north && serC.altitude &&
            serC.altitude.length > 1) {
            trajDiv.style.display = 'block';
            // Apoje: serideki en yüksek irtifa örneği
            let ia = 0;
            for (let i = 1; i < serC.altitude.length; i++) {
                if (serC.altitude[i] > serC.altitude[ia]) ia = i;
            }
            const groundZ = serC.altitude.map(function () { return 0; });
            Plotly.newPlot(trajDiv, [
                {
                    type: 'scatter3d', mode: 'lines',
                    x: serC.east, y: serC.north, z: serC.altitude,
                    name: T('sixdof.sTrajectory', 'Trajectory'),
                    line: {
                        width: 6,
                        color: serC.mach,
                        // Tema paletiyle hizalı sıralı skala (cyan → sarı → kırmızı)
                        colorscale: [[0, '#00e5ff'], [0.5, '#ffd166'], [1, '#ff5d73']],
                        showscale: true,
                        colorbar: { title: 'Mach', thickness: 14, len: 0.55 },
                    },
                },
                {
                    type: 'scatter3d', mode: 'lines',
                    x: serC.east, y: serC.north, z: groundZ,
                    name: T('sixdof.sGroundProj', 'Ground projection'),
                    line: { width: 3, color: 'rgba(136, 153, 170, 0.6)', dash: 'dash' },
                    hoverinfo: 'skip',
                },
                // V307/ONARIM2-UÇUŞ-PANEL (M7-UCUS-17): "Apoje" işaretçisi
                // yalnız yayımlanan apoje varken; kesilen ya da apojesi
                // yayımlanmayan seride en yüksek örnek apoje değildir.
            ].concat((!cizim.kesildi && numOf(s.apogee) !== null) ? [
                {
                    type: 'scatter3d', mode: 'markers+text',
                    x: [serC.east[ia]], y: [serC.north[ia]], z: [serC.altitude[ia]],
                    name: T('sixdof.sApogee', 'Apogee'),
                    marker: { size: 5, symbol: 'diamond', color: '#ffd166' },
                    text: [T('sixdof.sApogee', 'Apogee')],
                    textposition: 'top center',
                    textfont: { size: 11 },
                },
            ] : []), {
                title: T('sixdof.chart3d',
                    '3D Trajectory (East / North / Altitude) — colored by Mach'),
                scene: {
                    xaxis: { title: T('sixdof.axisEast', 'East [m]') },
                    yaxis: { title: T('sixdof.axisNorth', 'North [m]') },
                    zaxis: { title: T('sixdof.sAltitude', 'Altitude [m]') },
                },
                height: 460,
                legend: { orientation: 'h', y: 1.02 },
            }, { responsive: true, displaylogo: false });
        }
    }

    // ------------------------------------------------------------------
    // T12 (2026-08-03) — TEK ARAÇ TANIMI: sayfadan tohumlama
    // ------------------------------------------------------------------
    // KUSUR: bu panel ve sayfanın yörünge paneli aynı roketi tarif etmiyordu.
    // ÖLÇÜLDÜ (advanced.html, 2026-08-03): yörünge paneli #final_mass 25 kg /
    // #reference_area 17671 mm² (Ø150 mm) / #drag_coefficient 0,50 okurken bu
    // panel FIELDS'teki kuru 8,0 kg / Ø0,100 m / Cd₀ 0,45 ile uçuyordu —
    // yani kütlede 3,1 kat, alın kesitinde 2,25 kat fark. Apoje iki panelde
    // iki ayrı sayı veriyordu ve hiçbir yerde bunun iki AYRI araç olduğu
    // yazmıyordu.
    //
    // ÇÖZÜM: sayfa `window.HRMAVehicleSpec.read()` yayımlıyorsa araç alanları
    // BİR KEZ, kurulum anında oradan tohumlanır. Bağ TEK YÖNLÜDÜR (panel geri
    // yazmaz → çevrim yok) ve tohumlama yalnız init'te olduğundan kullanıcının
    // sonradan girdiği hiçbir değer ezilmez. Sayfa böyle bir tanım yayımlamazsa
    // (solid.html / liquid.html) panel eski varsayılanlarıyla çalışır.
    //
    // Not satırı BİLEREK dile bağlı değildir: yalnız alan kimlikleri, sayılar
    // ve SI birimleri içerir — bu dosyadaki α notuyla aynı sözleşme (yeni bir
    // sözlük anahtarı i18n_common.js'i düzenlemeyi gerektirirdi, o dosya bu
    // turda başka bir sahipte).
    function seedFromPageVehicle() {
        const api = window.HRMAVehicleSpec;
        if (!api || typeof api.read !== 'function') return null;
        let spec = null;
        try { spec = api.read(); } catch (e) { spec = null; }
        if (!spec) return null;

        const src = spec.fields || {};
        const parts = [];
        const etk = tohumEtiketi;
        // V301/DİL-2 (kök 7): görünen satır alan ETİKETLERİYLE; makine izi
        // (alan kimlikleri) satırın ipucunda (title).
        const partsEkran = [];
        function put(fieldId, specKey, digits, unit) {
            const value = spec[specKey];
            if (typeof value !== 'number' || !isFinite(value) || value <= 0) return;
            const el = $(fieldId);
            if (!el) return;
            const kaynakMetni = sayiEkran(value, digits) + (unit ? ' ' + unit : '');
            // V306/UÇUŞ-3 (M-HIBRIT-2): bağ CANLIDIR (Yörünge alanı her
            // değiştiğinde ve her motor hesabında yeniden kurulur) ama
            // kullanıcının bu panelde ELLE yazdığı alan ezilmez; not iki
            // değeri de yazar (sessizce ezilmez, sessizce bayat kalmaz).
            if (el.dataset && el.dataset.userOverride === 'true') {
                const simdi = parseFloat(el.value);
                partsEkran.push([fieldId, src[specKey], kaynakMetni,
                    isFinite(simdi) ? sayiEkran(simdi, digits) + (unit ? ' ' + unit : '') : '—']);
                return;
            }
            // V307/UÇUŞ-GÖVDE: motorun tankları varsa gövde çapı türetilmiş
            // gövdeden gelir (tankları taşır); sayfa alanının (Yörünge
            // referans alanı) verdiği çap yazılmaz, not iki sayıyı da söyler.
            // Kullanıcı sayfa alanını elle yazdıysa o değer geçerlidir.
            if (fieldId === 'sd_body_d' && typeof tankliGovdeGecerli === 'function'
                    && tankliGovdeGecerli(src[specKey])) {
                const simdi = parseFloat(el.value);
                partsEkran.push([fieldId, src[specKey], kaynakMetni,
                    isFinite(simdi) ? sayiEkran(simdi, digits) + (unit ? ' ' + unit : '') : '—',
                    'derived']);
                return;
            }
            // Alanın KENDİ çözünürlüğünde yazılır (gövde çapı adımı 0,005 m);
            // yuvarlama farkı alanda 3. haneden sonrasıdır.
            el.value = value.toFixed(digits);
            // V307/ONARIM-UÇUŞ (M7-UCUS-9): tohumlanan değer; alan hâlâ bu
            // değerdeyse kuru kütle satırı kaynağını (Bitiş Kütlesi) bilir.
            if (el.dataset) el.dataset.tohumDegeri = el.value;
            parts.push(fieldId + ' ← #' + (src[specKey] || '?')
                       + ' = ' + kaynakMetni);
            partsEkran.push([fieldId, src[specKey], kaynakMetni, null]);
        }
        // Tohumlanan alanlar YALNIZ GÖVDE tanımıdır: kuru kütle, gövde çapı,
        // Cd₀. İtici kütlesi BİLEREK tohumlanmaz — o, itki/yanma süresiyle
        // birlikte bir BÜTÜNDÜR ve yörünge paneli itkiyi bilmez. ÖLÇÜLDÜ
        // (2026-08-03, /hybrid varsayılanları, sabit itki 1200 N × 6 s):
        //   itici de tohumlanınca  m0 = 50,0 kg, T/W = 2,45,
        //                          ima edilen Isp = 7200/(25·g0) = 29,4 s (saçma)
        //   yalnız kuru tohumlanınca m0 = 29,0 kg, T/W = 4,22, Isp = 183,5 s
        // İkinci hâl motorla tutarlı. İtici kütlesi zaten motor hesabından
        // (thrustProvider) ya da içe aktarılan motor dosyasından gelir.
        put('sd_dry_m', 'dry_mass_kg', 2, 'kg');
        put('sd_body_d', 'body_diameter_m', 3, 'm');
        put('sd_cd0', 'cd0', 2, '');

        const note = $('sd_seed_note');
        if (note) {
            // Hiçbir alan tohumlanamadıysa satır GÖSTERİLMEZ — boş bir
            // "kaynak" iddiası kullanıcıyı yanıltırdı.
            tohumNotu = partsEkran.length ? { kaynak: spec.source, satir: partsEkran } : null;
            if (tohumNotu) tohumNotunuYaz(); else { notSatirlari.tohum = ''; notuYaz(); }
            note.title = parts.length
                ? (String(spec.source || 'page') + ' → ' + parts.join('  ·  ')) : '';
        }
        return parts.length ? spec : null;
    }

    // ------------------------------------------------------------------
    // Kurulum — init imzası SABİT: 3 sayfa (advanced/solid/liquid) aynı
    // seçeneklerle çağırıyor ({anchorId, thrustProvider, defaults})
    // ------------------------------------------------------------------

    // V301/DİL-2 (kök 7 + NK-40): tohum notunun görünen satırı alan
    // ETİKETLERİYLE kurulur ve dil değişiminde yeniden yazılır; makine izi
    // (alan kimlikleri) satırın ipucunda (title) kalır.
    let tohumNotu = null;
    // V306/UÇUŞ-3: notun satır yuvaları (notuYaz bunlardan kurar).
    const notSatirlari = { proje: '', tohum: '', govde: '', kanat: '', motor: '', ret: '' };
    function tohumEtiketi(id) {
        return (typeof HRMAReject !== 'undefined' && HRMAReject
                && typeof HRMAReject.etiket === 'function' && HRMAReject.etiket(id)) || null;
    }
    function tohumNotunuYaz() {
        const note = $('sd_seed_note');
        if (!note || !tohumNotu) return;
        const kaynakAdi = (tohumNotu.kaynak === 'trajectory-panel')
            ? T('sixdof.seed.srcTrajectory', 'Trajectory panel')
            : String(tohumNotu.kaynak || 'page');
        notSatirlari.tohum = kaynakAdi + ' → ' + tohumNotu.satir.map(function (p) {
            const alanAdi = tohumEtiketi(p[0]) || p[0];
            const kaynakAdi2 = tohumEtiketi(p[1]) || ('#' + (p[1] || '?'));
            if (p[4] === 'derived') {
                return TF('sixdof.seed.derivedKept',
                    { field: alanAdi, value: p[3], source: kaynakAdi2, sourceValue: p[2] },
                    '{field} = {value} (the airframe derived to carry the engine and its tanks; {source} gives {sourceValue})');
            }
            if (p[3] !== null && p[3] !== undefined) {
                return TF('sixdof.seed.userKept',
                    { field: alanAdi, value: p[3], source: kaynakAdi2, sourceValue: p[2] },
                    '{field} = {value} (you typed it, it is kept; {source} gives {sourceValue})');
            }
            return alanAdi + ' ← ' + kaynakAdi2 + ' = ' + p[2];
        }).join('  ·  ');
        notuYaz();
    }
    if (typeof window !== 'undefined' && window.I18N && typeof window.I18N.onChange === 'function') {
        window.I18N.onChange(function () { try { tohumNotunuYaz(); } catch (e) { /* panel yok */ } });
        window.I18N.onChange(function () { try { govdeNotunuYaz(); } catch (e) { /* panel yok */ } });
        window.I18N.onChange(function () { try { kanatNotunuYaz(); } catch (e) { /* panel yok */ } });
    }

    // V306/UÇUŞ-KÜTLE (kalem 6) — VARSAYILAN GÖVDE MOTORU TAŞIR. ÖLÇÜLDÜ
    // (9 Kas, katı sayfası varsayılan formu): panel Ø0,100 m gövdeyle
    // açılıyordu, motor zarfı 116,0 mm → 6-DOF ucu adlı ret
    // (airframe_cannot_carry_engine, konsolda 422). Sayfa araç tanımı
    // yayımlamıyorsa (katı, sıvı; hibritte gövde Yörünge panelinden gelir,
    // T12 sözleşmesi) panel gövdesi motor zarfından (aynı hesabın aracı:
    // flight_vehicle.normalize engine_od_m — 6-DOF ucunun "taşıyamaz"
    // hükmünü verdiği AYNI sayı) darsa zarfa YÜKSELTİLİR, alan çözünürlüğüne
    // (1 mm) yukarı yuvarlanır; pay eklenmez (HRMA seçimi). Zarftan genişse
    // dokunulmaz: panelin kanat/boy varsayılanları o gövdeyle birlikte bir
    // bütündür (ölçüldü: sıvı L3'te tank kapsayan 0,304 m gövde aynı
    // kanatlarla kararsız uçtu). Eskiden yalnız sıvı sayfası satır içinde
    // yapıyordu; kural artık tek yerde. Elle yazılan değer ezilmez (dar ise
    // uç adıyla reddeder).
    //
    // V307/UÇUŞ-GÖVDE (17 Kas 2026) — TÜRETİLMİŞ GÖVDE TANKLARI TAŞIR.
    // ÖLÇÜLDÜ (docs/scofield/raw/OH/V307/ucus-govde/ONKAYIT.md): örnek sıvı
    // motorda panel Ø0,242 × 2,0 m gövdeyle uçuyordu (tanklar Ø0,473 m, 0,362
    // m³; uç "itici sığmıyor" diyor, araç KARARSIZ, çalkantı bağlanmıyor);
    // hibritte Yörünge alanından gelen Ø0,150 m gövde N₂O tankından (Ø0,212 m)
    // dardı. Motorun kasası dışında tankı varsa (sıvı, hibrit) panel gövdesi
    // artık aracın TÜRETİLMİŞ gövdesidir (flight_vehicle.derive_airframe —
    // Fırlatma Sahası'nın kullandığı AYNI işlev ve aynı burun): çap, toplam
    // boy ve burun oradan dolar; kullanıcının yazmadığı kanat alanları
    // boşalır ve uçuş onları Fırlatma Sahası'yla aynı kanat kuralından
    // kurar. Yazılan alan ezilmez (dar gövdeyi uç adıyla reddeder). Tanksız
    // araçta (katı) kural yukarıdaki gibidir: gövde bit-aynı.
    let govdeNotu = null;
    let kanatNotu = null;
    // Durum işlev özelliğindedir (kanatKuraliAcik.acik): doğrulama, şema ve
    // istek kurucusu bu işlevi çağırır.
    function kanatKuraliAcik() { return kanatKuraliAcik.acik === true; }
    // Kanat kuralının kurabildiği alanlar: alan kimliği → 6-DOF ucu anahtarı.
    function kanatKuraliAlanlari() {
        return { sd_fin_root: 'fin_root_chord', sd_fin_tip: 'fin_tip_chord',
                 sd_fin_span: 'fin_span', sd_fin_sweep: 'fin_sweep',
                 sd_fin_pos: 'fin_position' };
    }
    function alanElleYazildi(id) {
        const el = $(id);
        return !!(el && el.dataset && el.dataset.userOverride === 'true');
    }
    // Aracın türetilmiş gövdesi ya da null (ölçü eksikse null: sayı
    // uydurulmaz). Ad tarihseldir: V307/AĞIRLIK-MERKEZİ-2 (Berke kararı, 18
    // Kas) — tanksız araç (katı; tank_order boş liste) da Fırlatma Sahası'nın
    // türetilmiş gövdesiyle uçar (aynı derive_airframe, aynı burun, kanat
    // kuralı, bileşen ağırlık merkezi). ÖLÇÜLDÜ (agirlik-merkezi-2/
    // kati_panel.json): panel varsayılanı Ø0,10 × 2,0 m + sabit boy kesri
    // marjı 5,20 kal gösteriyordu; aynı araç bileşenlerle −0,99 kal.
    // Tank listesi yayımlanmamış sıvı/hibritte (tank_order null) gövde boyu
    // da yoktur → null.
    function tankliGovde(arac) {
        const g = arac && arac.airframe_resolved;
        if (!g || g.source !== 'derived' || !Array.isArray(g.tank_order)) return null;
        const d = Number(g.body_diameter_m);
        const arka = Number(g.length_behind_nose_m);
        const burun = Number(g.nose_length_m);
        if (g.body_diameter_m == null || g.length_behind_nose_m == null
                || g.nose_length_m == null || !(isFinite(d) && d > 0)
                || !(isFinite(arka) && arka > 0) || !(isFinite(burun) && burun > 0)) {
            return null;
        }
        return { d: d, burun: burun, boy: burun + arka,
                 burunTipi: (typeof g.nose_type === 'string') ? g.nose_type : null,
                 tanksiz: g.tank_order.length === 0 };
    }
    // Sayfanın araç tanımı (hibrit Yörünge paneli) gövde çapını verse de
    // türetilmiş gövde geçerli mi: bu hesabın aracı tank taşıyorsa ve
    // kullanıcı sayfa alanını (kaynakId) elle yazmadıysa evet.
    function tankliGovdeGecerli(kaynakId) {
        const arac = (window.FlightHandoff && FlightHandoff.vehicleFor)
            ? FlightHandoff.vehicleFor(window.currentResults) : null;
        if (!tankliGovde(arac)) return false;
        return !(typeof kaynakId === 'string' && alanElleYazildi(kaynakId));
    }
    function govdeNotunuYaz() {
        if (!govdeNotu) { notSatirlari.govde = ''; notuYaz(); return; }
        if (govdeNotu.tankli) {
            // V307/ONARIM-UÇUŞ (M7-UCUS-8): not, koşunun GERÇEKTEN kullandığı
            // gövde ölçüsünü söyler. Türetilen değerden farklı olan alan
            // (elle yazılan ya da sonradan değişen) değeriyle "sizin
            // yazdığınız" listesine girer; ÖLÇÜLDÜ (mühendis turu): toplam boy
            // 0,80 m girilince not hâlâ "toplam boy 1,06 m" diyordu.
            const turetilen = { sd_body_d: [govdeNotu.d, 3], sd_body_l: [govdeNotu.boy, 2],
                                sd_nose_l: [govdeNotu.burun, 2] };
            const ids = govdeNotu.kalan.slice();
            Object.keys(turetilen).forEach(function (id) {
                const e = $(id);
                const v = e ? parseFloat(e.value) : NaN;
                const tv = turetilen[id];
                if (isFinite(v) && Math.abs(v - tv[0]) > 0.5 * Math.pow(10, -tv[1])
                        && ids.indexOf(id) === -1) ids.push(id);
            });
            const kalan = ids.map(function (id) {
                const e = $(id);
                const v = e ? parseFloat(e.value) : NaN;
                const ad = tohumEtiketi(id) || id;
                return (isFinite(v) && turetilen[id])
                    ? ad + ' = ' + sayiEkran(v, turetilen[id][1]) : ad;
            });
            notSatirlari.govde = govdeNotu.tanksiz ? (TF('sixdof.seed.bodyCarriesEngine',
                { d: sayiEkran(govdeNotu.d, 3), l: sayiEkran(govdeNotu.boy, 2),
                  nose: sayiEkran(govdeNotu.burun, 2) },
                'Airframe derived from the engine so that it carries the engine (HRMA choice, not a sourced design rule; the same airframe as the Launch Site): outer diameter {d} m = the engine envelope; total length {l} m = nose {nose} m + engine.')
                + (kalan.length ? ' ' + TF('sixdof.seed.bodyKeptTypedEngine',
                    { fields: kalan.join(', ') },
                    'Kept because you typed them: {fields}; a body that cannot carry the engine is refused by name when you run.') : ''))
                : TF('sixdof.seed.bodyCarriesTanks',
                { d: sayiEkran(govdeNotu.d, 3), l: sayiEkran(govdeNotu.boy, 2),
                  nose: sayiEkran(govdeNotu.burun, 2) },
                'Airframe derived from the engine so that it carries the engine and its propellant tanks (HRMA choice, not a sourced design rule; the same airframe as the Launch Site): outer diameter {d} m = the larger of the engine envelope and the widest tank outer diameter (inner diameter + 2 × published wall); total length {l} m = nose {nose} m + tanks stacked ahead of the engine (inner length + end closures) + engine.')
                + (kalan.length ? ' ' + TF('sixdof.seed.bodyKeptTyped',
                    { fields: kalan.join(', ') },
                    'Kept because you typed them: {fields}; if the tanks do not fit, the run names it.') : '')
                + (govdeNotu.yukluTank ? ' ' + govdeNotu.yukluTank : '');
            notuYaz();
            return;
        }
        notSatirlari.govde = TF('sixdof.seed.bodyFromEngine',
            { field: T('sixdof.fBodyD', 'Body Diameter (m)'),
              d: sayiEkran(govdeNotu.d, 3), od: sayiEkran(govdeNotu.od_mm, 1) },
            '{field} ← {d}: the panel body was narrower than the engine envelope {od} mm, so it was raised to the envelope rounded up to 1 mm (HRMA choice, not a design rule)');
        notuYaz();
    }
    // Kanat satırı: sayılar yanıtın fin_geometry bloğundan (kural çalıştıysa).
    function kanatNotunuYaz() {
        if (!kanatNotu) { notSatirlari.kanat = ''; notuYaz(); return; }
        const p = { span: sayiEkran(kanatNotu.span, 3), target: sayiEkran(kanatNotu.hedef, 1),
                    min: sayiEkran(kanatNotu.enDusuk, 2), max: sayiEkran(kanatNotu.aramaSiniri, 0),
                    floor: sayiEkran(kanatNotu.esik, 1) };
        notSatirlari.kanat = kanatNotu.hedefSaglandi
            ? TF('sixdof.seed.finRule', p,
                'Fins from the fin rule (the same rule as the Launch Site): chords and sweep scaled with the body diameter (HRMA choice); span {span} m is the smallest that keeps the lowest static margin over the Mach range of the windless reference flight at {target} calibres or more (lowest {min}); the fins are a design output, so the wind changes only the flight. Type a fin value to fix it yourself.')
            : TF('sixdof.seed.finRuleFloor', p,
                'Fins from the fin rule (the same rule as the Launch Site): chords and sweep scaled with the body diameter (HRMA choice). The {target} calibre target cannot be met within {max} body diameters of span on this body, so span {span} m keeps the lowest static margin over the Mach range of the windless reference flight just above the {floor} calibre limit (lowest {min}); the wind changes only the flight. Type a fin value to fix it yourself.');
        notuYaz();
    }
    // Yanıtın fin_geometry bloğundaki kanat ölçüleri (readGeometry anahtarlarıyla,
    // yuvarlanmamış); kuraldan gelmeyen ya da sayı olmayan alan girmez.
    function kanatKesinOlculeri(blok) {
        const out = {};
        const eslem = { fin_root_chord: 'fin_root', fin_tip_chord: 'fin_tip',
                        fin_span: 'fin_span', fin_sweep: 'fin_sweep' };
        if (!blok || !blok.fields) return out;
        Object.keys(eslem).forEach(function (uc) {
            const k = blok.fields[uc];
            if (k && typeof k.value === 'number' && isFinite(k.value)
                    && typeof k.source === 'string' && k.source.indexOf('rule_') === 0) {
                out[eslem[uc]] = k.value;
            }
        });
        return out;
    }
    // Yanıtın fin_geometry bloğundan kuralla kurulan kanat ölçülerini forma
    // yazar (finRule damgasıyla; bir sonraki koşuda yeniden kurulur). Dönüş:
    // en az bir alan yazıldıysa true. Blok yoksa hiçbir şey yazılmaz.
    function kanatAlanlariniKuraldanYaz(blok) {
        if (!kanatKuraliAcik() || !blok || !blok.fields) return false;
        const alanlar = kanatKuraliAlanlari();
        let yazildi = false;
        let aciklik = null;
        Object.keys(alanlar).forEach(function (id) {
            const k = blok.fields[alanlar[id]];
            const el = $(id);
            if (!el || !k || typeof k.value !== 'number' || !isFinite(k.value)
                    || typeof k.source !== 'string' || k.source.indexOf('rule_') !== 0) return;
            el.value = k.value.toFixed(3);
            el.dataset.finRule = 'true';
            yazildi = true;
            if (id === 'sd_fin_span') aciklik = k.value;
        });
        const olcut = blok.criterion;
        // V307/ONARIM2-UÇUŞ-ARAÇ (M7-UCUS-11): açıklık rüzgârsız referans
        // uçuşun Mach aralığında boyutlanır; nottaki en düşük marj o
        // aralığındır (yoksa yayımlanan uçuşunki).
        const enDusukMarj = (typeof blok.min_margin_over_reference_mach_range_cal === 'number')
            ? blok.min_margin_over_reference_mach_range_cal : blok.min_margin_over_mach_range_cal;
        if (aciklik !== null && olcut && typeof olcut.target_cal === 'number'
                && typeof olcut.threshold_cal === 'number'
                && typeof olcut.search_max_calibers === 'number'
                && typeof enDusukMarj === 'number') {
            kanatNotu = { span: aciklik, hedef: olcut.target_cal, esik: olcut.threshold_cal,
                          aramaSiniri: olcut.search_max_calibers,
                          enDusuk: enDusukMarj,
                          hedefSaglandi: olcut.target_met === true };
        } else {
            kanatNotu = null;
        }
        kanatNotunuYaz();
        return yazildi;
    }
    // Kanat kuralını kapat: kuralın boşalttığı / doldurduğu alanlar panelin
    // kendi sayfa varsayılanına döner (tanksız araç: eski davranış).
    function kanatKuraliniKapat() {
        if (!kanatKuraliAcik()) return;
        kanatKuraliAcik.acik = false;
        const alanlar = kanatKuraliAlanlari();
        FIELDS.forEach(function (f) {
            const el = $(f.id);
            if (!el || !alanlar.hasOwnProperty(f.id) || alanElleYazildi(f.id)) return;
            if (String(el.value).trim() === '' || el.dataset.finRule === 'true') {
                el.value = f.def;
            }
            delete el.dataset.finRule;
        });
        kanatNotu = null;
        kanatNotunuYaz();
    }
    function tankliGovdeyiKur(tg) {
        const kalan = [];
        // Hibrit: kullanıcı Yörünge panelinin referans alanını yazdıysa gövde
        // çapı o alandan gelir (T12 sözleşmesi); yazmadıysa türetilmiş gövde.
        let sayfaCapiElle = false;
        try {
            const sp = window.HRMAVehicleSpec && window.HRMAVehicleSpec.read
                && window.HRMAVehicleSpec.read();
            const kaynakId = sp && sp.fields && sp.fields.body_diameter_m;
            sayfaCapiElle = typeof kaynakId === 'string' && alanElleYazildi(kaynakId);
        } catch (e) { sayfaCapiElle = false; }
        // Form alanına (makine kanalı: input[type=number] noktalı ondalık
        // ister) alanın kendi çözünürlüğünde yazılır.
        const yaz = function (id, deger, basamak, kilit) {
            const el = $(id);
            if (!el) return;
            if (kilit || alanElleYazildi(id)) { kalan.push(id); return; }
            el.value = deger.toFixed(basamak);
        };
        yaz('sd_body_d', tg.d, 3, sayfaCapiElle);
        yaz('sd_body_l', tg.boy, 2, false);
        yaz('sd_nose_l', tg.burun, 2, false);
        const tip = $('sd_nose_type');
        if (tip && tg.burunTipi && !alanElleYazildi('sd_nose_type')
                && Array.prototype.some.call(tip.options, function (o) {
                    return o.value === tg.burunTipi; })) {
            tip.value = tg.burunTipi;
        }
        // Kanat: yazılmamış alanlar boşalır; uçuş kanat kuralından kurar.
        kanatKuraliAcik.acik = true;
        Object.keys(kanatKuraliAlanlari()).forEach(function (id) {
            const el = $(id);
            if (!el || alanElleYazildi(id)) return;
            el.value = '';
            delete el.dataset.finRule;
        });
        kanatNotu = null;
        kanatNotunuYaz();
        govdeNotu = { tankli: true, tanksiz: tg.tanksiz === true, d: tg.d, boy: tg.boy,
                      burun: tg.burun, kalan: kalan };
        govdeNotunuYaz();
    }
    function govdeyiMotordanTohumla(arac) {
        const tg = tankliGovde(arac);
        if (tg) { tankliGovdeyiKur(tg); return; }
        kanatKuraliniKapat();
        if (window.HRMAVehicleSpec && typeof window.HRMAVehicleSpec.read === 'function') {
            govdeNotu = null;
            govdeNotunuYaz();
            return;
        }
        const el = $('sd_body_d');
        if (!el) return;
        const od = (arac && arac.engine_od_m != null) ? Number(arac.engine_od_m) : NaN;
        const simdi = parseFloat(el.value);
        if (!(isFinite(od) && od > 0) || (el.dataset && el.dataset.userOverride === 'true')
                || (isFinite(simdi) && simdi >= od)) {
            govdeNotu = null;
            govdeNotunuYaz();
            return;
        }
        // 1e-9: 0,116·1000 = 116,00000000000001 (kayan nokta) 117 mm'ye çıkmasın.
        const tohum = Math.ceil(od * 1000 - 1e-9) / 1000;
        el.value = tohum.toFixed(3);
        govdeNotu = { d: tohum, od_mm: od * 1000 };
        govdeNotunuYaz();
    }

    // ------------------------------------------------------------------
    // V306/UÇUŞ-3 (M-SIVI-26, M-HIBRIT-35, M-HIBRIT-2) — PROJE DOSYASI
    // 6-DOF ARACINI TAŞIR.
    // ------------------------------------------------------------------
    // ÖLÇÜLDÜ (4 Kas, ekran/tarayici_once_tr.json H): kullanıcının kurduğu
    // araç (kuru kütle 30 kg, gövde Ø0,12 m, ray 8 m, rüzgâr 3 m/s, kanat
    // açıklığı 0,15 m) .hrma'ya HİÇ girmiyordu (alanlar dinamik panel diye
    // kayıttan dışlanıyordu); proje yeniden açılınca 25 kg / Ø0,150 m araç
    // uçuyordu. Şimdi proje şeridi kayıtta bu durumu alır
    // (inputs.dynamic.flight.sixdof) ve açılışta geri kurar. Değerler
    // alanın kendi metniyle (string) saklanır: boş alan boş döner, sayı
    // uydurulmaz. "Elle yazıldı" damgası da saklanır — kullanıcının yazdığı
    // değer bir sonraki motor hesabında motorun tohumuyla ezilmez.
    const PROJE_SEMA_SURUMU = 1;
    let projeNotuDurumu = null;      // null | 'missing' | 'imported_not_saved'
    function projeDurumu() {
        const alanlar = {};
        const elle = [];
        FIELDS.forEach(function (f) {
            const el = $(f.id);
            if (!el) return;
            alanlar[f.id] = String(el.value === undefined || el.value === null ? '' : el.value);
            if (el.dataset && el.dataset.userOverride === 'true') elle.push(f.id);
        });
        const src = $('sd_thrust_src');
        const uc = $('sd_use_curve');
        return {
            format: PROJE_SEMA_SURUMU,
            fields: alanlar,
            user_typed: elle,
            mass_mode: massMode,
            // M7-UCUS-18: yalnız elle düzenlenen tablo saklanır; dokunulmamış
            // tablo açılışta motordan yeniden tohumlanır.
            components: bilesenTablosuElle() ? readComponents().map(function (c) {
                return { name: c.name, mass: isFinite(c.mass) ? c.mass : null,
                         x: isFinite(c.x) ? c.x : null, propellant: !!c.propellant };
            }) : [],
            thrust_source: src ? String(src.value) : null,
            use_curve: uc ? !!uc.checked : null,
        };
    }
    function projeNotunuKur() {
        notSatirlari.proje = (projeNotuDurumu === 'missing')
            ? T('sixdof.projectNoSetup',
                'This project file does not store a 6-DOF vehicle (saved before 3.0.6): the vehicle fields start from the page defaults; propellant mass, dry mass and body diameter are filled from the engine calculation. Enter your vehicle and save the project to keep it.')
            : (projeNotuDurumu === 'imported_not_saved'
                ? T('sixdof.projectImportedNotSaved',
                    'The project was saved with an imported motor file as the thrust source; motor files are not stored in the project, so the thrust source is back to the page result. Choose the file again to fly it.')
                : '');
        notuYaz();
    }
    // Açılan projenin 6-DOF durumu. ``st`` yoksa (eski dosya) panel sayfa
    // varsayılanında kalır ve bunu notta adıyla söyler. Geri kurulan alanlar
    // yapay olayla tazelenir (şema, notlar); damga yalnız dosyadan gelir.
    function projeDurumunuKur(st) {
        lastRender = null;
        lastRenderSonuc = null;
        semaSunucu = null;   // ONARIM2-UÇUŞ-PANEL (M7-UCUS-3): şema önizlemeye döner
        const badges = $('sd_badges');
        if (badges) badges.innerHTML = '';
        const status = $('sd_status');
        if (status) status.textContent = '';
        if (!st || typeof st !== 'object' || !st.fields || typeof st.fields !== 'object') {
            // Kütle kipi de sayfa varsayılanına (Basit) döner: tarayıcının
            // hatırladığı kip önceki projeden kalmış olabilir (bileşen
            // tablosunun kütleleri o projenindir).
            setMode('simple', false);
            projeNotuDurumu = 'missing';
            projeNotunuKur();
            return false;
        }
        projeNotuDurumu = null;
        // M7-UCUS-18: tablo her açılışta sıfırlanır; saklanan satırlar eski
        // sürümün sabit oyuncak satırlarıysa (kullanıcı verisi değil) tablo
        // motordan tohumlanır, değilse kullanıcının tablosu olarak korunur.
        const tbodyK = $('sd_comp_body');
        if (tbodyK) { tbodyK.innerHTML = ''; delete tbodyK.dataset.userEdited; }
        if (Array.isArray(st.components) && st.components.length
                && !eskiOyuncakSatirlari(st.components)) {
            const tbody = $('sd_comp_body');
            if (tbody) {
                tbody.dataset.userEdited = 'true';
                tbody.innerHTML = '';
                st.components.forEach(function (c) {
                    if (!c || typeof c !== 'object') return;
                    addComponentRow({ name: String(c.name || ''),
                                      mass: (typeof c.mass === 'number') ? c.mass : '',
                                      x: (typeof c.x === 'number') ? c.x : '',
                                      propellant: !!c.propellant });
                });
            }
        }
        setMode(st.mass_mode === 'component' ? 'component' : 'simple', false);
        const elle = Array.isArray(st.user_typed) ? st.user_typed : [];
        FIELDS.forEach(function (f) {
            const el = $(f.id);
            if (!el || !Object.prototype.hasOwnProperty.call(st.fields, f.id)) return;
            const v = st.fields[f.id];
            el.value = (v === null || v === undefined) ? '' : String(v);
            try {
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            } catch (e) { /* eski tarayıcı */ }
            if (el.dataset) {
                if (elle.indexOf(f.id) !== -1) el.dataset.userOverride = 'true';
                else delete el.dataset.userOverride;
            }
        });
        const uc = $('sd_use_curve');
        if (uc && typeof st.use_curve === 'boolean') uc.checked = st.use_curve;
        const src = $('sd_thrust_src');
        if (src && typeof st.thrust_source === 'string') {
            if (st.thrust_source === 'imported') {
                projeNotuDurumu = 'imported_not_saved';
            } else if (Array.prototype.some.call(src.options || [], function (o) {
                return o.value === st.thrust_source; })) {
                src.value = st.thrust_source;
            }
        }
        refreshImportControls();
        projeNotunuKur();
        try { seedFromPageVehicle(); } catch (e) { /* araç tanımı yok */ }
        sayfaMotorunuEsitle();
        updateLive();
        return true;
    }

    function init(options) {
        cfg = options || {};
        const anchor = cfg.anchorId ? $(cfg.anchorId) : null;
        const host = document.createElement('div');
        host.innerHTML = panelHtml(!!cfg.thrustProvider);
        const panel = host.firstElementChild;
        if (anchor && anchor.parentNode) {
            anchor.parentNode.insertBefore(panel, anchor);
        } else {
            (document.querySelector('.results-grid')
                || document.querySelector('.container')
                || document.body).appendChild(panel);
        }

        // Sayfa varsayılanları (kütle vb.)
        Object.entries(cfg.defaults || {}).forEach(([k, v]) => {
            const map = { dry_mass: 'sd_dry_m', propellant_mass: 'sd_prop_m',
                          thrust: 'sd_thrust', burn_time: 'sd_burn' };
            const el = map[k] && $(map[k]);
            if (el) el.value = v;
        });

        // T12 — sayfa bir araç tanımı YAYIMLIYORSA panelin araç alanları
        // ondan tohumlanır (cfg.defaults'tan SONRA: sayfanın açık tanımı
        // sayfanın genel varsayılanını geçersiz kılar).
        seedFromPageVehicle();

        // Bileşen tablosu varsayılan satırları
        defaultComponents().forEach(addComponentRow);
        // 3.0.7 (K5 B): çalkantı alt bölümünün tank yeri formu.
        if (window.HRMACalkanti) window.HRMACalkanti.sixdofForm($('sd_calkanti_form'));

        // Canlı güncelleme: tüm form girdileri şema/doğrulamayı tetikler
        FIELDS.forEach(function (f) {
            const el = $(f.id);
            if (!el) return;
            el.addEventListener('input', updateLive);
            el.addEventListener('change', updateLive);
            // V306/UÇUŞ-3: "elle yazıldı" damgası YALNIZ gerçek yazmadır
            // (isTrusted). Proje dosyası bu damgayı saklar ve geri kurar;
            // proje geri yüklemesinin ve tohumlamanın yapay olayı damgalamaz.
            ['input', 'change'].forEach(function (tip) {
                el.addEventListener(tip, function (e) {
                    if (!(e && e.isTrusted && el.dataset)) return;
                    el.dataset.userOverride = 'true';
                    // V307/UÇUŞ-GÖVDE: yazılan kanat alanı artık kuralın
                    // değil kullanıcınındır (koşuya aynen gider).
                    delete el.dataset.finRule;
                    // Tohumlanan alan elle yazıldıysa not o anda tazelenir
                    // (yalnız gerçek yazmada: geri yüklemenin yapay olayı
                    // damga kurulmadan önce alanı tohumla ezmesin).
                    if (f.id === 'sd_dry_m' || f.id === 'sd_body_d' || f.id === 'sd_cd0') {
                        try { seedFromPageVehicle(); } catch (err) { /* araç tanımı yok */ }
                    }
                });
            });
        });
        // V306/UÇUŞ-3 (M-HIBRIT-2): sayfanın araç tanımı (hibrit Yörünge
        // paneli) CANLI bağdır — kaynak alan her değiştiğinde 6-DOF alanı ve
        // not yeniden kurulur (elle yazılan 6-DOF alanı ezilmez).
        const tohumKaynaklari = (function () {
            try {
                const sp = window.HRMAVehicleSpec && window.HRMAVehicleSpec.read();
                const f = (sp && sp.fields) || {};
                return Object.keys(f).map(function (k) { return f[k]; })
                    .filter(function (id) { return typeof id === 'string' && !!$(id); });
            } catch (e) { return []; }
        })();
        if (tohumKaynaklari.length) {
            ['input', 'change'].forEach(function (tip) {
                document.addEventListener(tip, function (e) {
                    const t = e && e.target;
                    if (!t || tohumKaynaklari.indexOf(t.id) === -1) return;
                    try { seedFromPageVehicle(); updateLive(); } catch (err) { /* panel yok */ }
                });
            });
        }
        // V307/FS-YÜK: faydalı yük alanı değişince köprü kaydı güncellenir.
        // V307/ONARIM-UÇUŞ (M7-FS-14): Cd₀ ve ortam alanları da.
        ['sd_payload_m', 'sd_payload_x', 'sd_cd0', 'sd_wind', 'sd_wind_dir',
         'sd_elev', 'sd_azimuth', 'sd_rail'].forEach(function (id) {
            const yukEl = $(id);
            if (!yukEl) return;
            yukEl.addEventListener('input', yukKoprusunuGuncelle);
            yukEl.addEventListener('change', yukKoprusunuGuncelle);
        });
        const useCurveEl = $('sd_use_curve');
        if (useCurveEl) useCurveEl.addEventListener('change', updateLive);

        // İtki kaynağı seçici + motor dosyası + .ork içe aktarma olayları
        const srcEl = $('sd_thrust_src');
        if (srcEl) {
            srcEl.addEventListener('change', function () {
                refreshImportControls();
                updateLive();
            });
        }
        const motorFileEl = $('sd_motor_file');
        if (motorFileEl) {
            motorFileEl.addEventListener('change', function (ev) {
                const file = ev.target.files && ev.target.files[0];
                if (file) onMotorFileChosen(file);
            });
        }
        const motorSelEl = $('sd_motor_select');
        if (motorSelEl) {
            motorSelEl.addEventListener('change', function () {
                importedIdx = parseInt(motorSelEl.value, 10) || 0;
                const m = importedMotors[importedIdx];
                if (m) {
                    setMotorStatus(TF('sixdof.usingMotor',
                        { name: (m.meta && m.meta.name) || '?', n: m.time.length },
                        'Using imported motor: {name} ({n} points)'));
                    suggestPropMass(m);
                }
            });
        }
        const orkFileEl = $('sd_ork_file');
        if (orkFileEl) {
            orkFileEl.addEventListener('change', function (ev) {
                const file = ev.target.files && ev.target.files[0];
                if (file) onOrkFileChosen(file);
            });
        }
        refreshImportControls();

        // Tablo olayları (delegasyon)
        const tbody = $('sd_comp_body');
        if (tbody) {
            // M7-UCUS-18: elle düzenlenen tablo motordan yeniden tohumlanmaz.
            tbody.addEventListener('input', function () { tbody.dataset.userEdited = 'true'; });
            tbody.addEventListener('input', updateLive);
            tbody.addEventListener('change', updateLive);
            tbody.addEventListener('click', function (ev) {
                const btn = ev.target && ev.target.closest
                    ? ev.target.closest('.sd-c-del') : null;
                if (btn) {
                    const tr = btn.closest('tr');
                    if (tr && tr.parentNode) tr.parentNode.removeChild(tr);
                    tbody.dataset.userEdited = 'true';
                    updateLive();
                }
            });
        }
        const addBtn = $('sd_comp_add');
        if (addBtn) {
            addBtn.addEventListener('click', function () {
                const tb = $('sd_comp_body');
                if (tb) tb.dataset.userEdited = 'true';
                addComponentRow({ name: T('sixdof.colComponent', 'Component'),
                                  mass: 1.0, x: 0.0, propellant: false });
                updateLive();
            });
        }

        // Mod radyoları + kayıtlı mod
        const radios = document.querySelectorAll('input[name="sd_mass_mode"]');
        for (let i = 0; i < radios.length; i++) {
            radios[i].addEventListener('change', function (ev) {
                setMode(ev.target.value, true);
            });
        }
        let saved = 'simple';
        try { saved = localStorage.getItem(MODE_KEY) || 'simple'; } catch (e) { /* gizli mod */ }

        $('sd_run').addEventListener('click', run);
        // V306/UÇUŞ NK-14 / NR-13: her motor hesabında (araç yayımı) form
        // sayfa motoruyla dolar; itki kaynağı değişince kilit yenilenir;
        // kuru kütle değişince kalem satırı tazelenir.
        // V306/UÇUŞ-2 (BAYAT DEVİR 2, 6-DOF ayağı): ekrandaki koşu ÖNCEKİ
        // motor hesabına aitse önce temizlenir ve nedeni yazılır (yeni
        // motorun yanında eski motorun apojesi/hükmü kalmaz), sonra form
        // sayfa motoruyla dolar.
        document.addEventListener('hrma:flight-vehicle', function (e) {
            const d = e && e.detail;
            if (d && d.results && d.results === window.currentResults) {
                if (lastRenderSonuc && d.results !== lastRenderSonuc) {
                    try { eskiKosuyuTemizle(); } catch (err) { /* panel yok */ }
                }
                try { sayfaMotorunuEsitle(); updateLive(); } catch (err) { /* panel yok */ }
            }
        });
        ['sd_use_curve', 'sd_thrust_src'].forEach(function (id) {
            const el = $(id);
            if (el) el.addEventListener('change', function () {
                try { sayfaMotorunuEsitle(); } catch (err) { /* panel yok */ }
            });
        });
        // V306/UÇUŞ-3: her motor hesabında araç tanımı yeniden okunur (yörünge alanını
        // hesap tazelediyse not bayat kalmaz). Ret: araç kurulmadıysa önceki
        // koşu temizlenir ve neden yazılır.
        document.addEventListener('hrma:flight-vehicle', function (e) {
            const d = e && e.detail;
            if (!(d && d.results && d.results === window.currentResults)) return;
            // V306/UÇUŞ-KÜTLE (kalem 6): araç tanımı yayımlamayan sayfada gövde
            // çapı motordan (yukarıdaki kural); şema/doğrulama tazelenir.
            // V307/UÇUŞ-GÖVDE: önce gövde (tank taşıyan türetilmiş gövde),
            // sonra sayfa tanımının notu — not alandaki son değeri yazar.
            try { govdeyiMotordanTohumla(d.vehicle); } catch (err) { /* panel yok */ }
            try { seedFromPageVehicle(); updateLive(); } catch (err) { /* panel yok */ }
        });
        document.addEventListener('hrma:flight-vehicle-refused', function (e) {
            const d = e && e.detail;
            if (!(d && d.results && d.results === window.currentResults)) return;
            try {
                if (lastRenderSonuc && d.results !== lastRenderSonuc) eskiKosuyuTemizle();
                sayfaMotorunuEsitle();
                const st = $('sd_status');
                if (st && notSatirlari.ret) st.textContent = notSatirlari.ret;
            } catch (err) { /* panel yok */ }
        });
        const kuruEl = $('sd_dry_m');
        if (kuruEl) kuruEl.addEventListener('input', kuruKutleKalemi);
        // V307/ONARIM-UÇUŞ (M7-UCUS-8): gövde notu formdaki ölçüyle tazelenir.
        ['sd_body_d', 'sd_body_l', 'sd_nose_l'].forEach(function (id) {
            const gEl = $(id);
            if (gEl) gEl.addEventListener('input', function () {
                try { govdeNotunuYaz(); } catch (e) { /* not yok */ }
            });
        });
        // V307/ONARIM-UÇUŞ (M7-UCUS-9): uçan kuru kütle dökümü yük alanlarıyla tazelenir.
        ['sd_payload_m', 'sd_payload_x'].forEach(function (id) {
            const yEl = $(id);
            if (yEl) yEl.addEventListener('input', kuruKutleKalemi);
        });
        setMode(saved, false);      // updateLive'ı da çağırır (ilk şema çizimi)
        if (window.I18N && window.I18N.applyTo) window.I18N.applyTo(panel);
        // Dil değişince: sabit etiketler I18N.apply ile, şema/rozet/grafikler
        // saklanan sonuçla yeniden basılır.
        function tazele() {
            try {
                yazSayfaMotoruSatiri(function (id) {
                    for (let i = 0; i < FIELDS.length; i++) {
                        if (FIELDS[i].id === id) return T(FIELDS[i].key, FIELDS[i].label);
                    }
                    return id;
                });
                kuruKutleKalemi();
                // V306/UÇUŞ-3: notun bütün satırları şu anki dilde yeniden.
                tohumNotunuYaz();
                projeNotunuKur();
            } catch (e) { /* satır yok */ }
            updateLive();
            if (lastRender) {
                try { render(lastRender.data, lastRender.usedCurve,
                             lastRender.sayfaMotoru, lastRender.aracKuru); }
                catch (e) { /* çizim yoksa sessiz */ }
            }
        }
        if (window.I18N && window.I18N.onChange) window.I18N.onChange(tazele);
        // ÖH D35 / OH-GT-23: sözlük panelden SONRA gelirse rozet/şema
        // İngilizce fallback ile donuyordu — geldiği anda yeniden basılır.
        sozlukGelinceCalistir(tazele);
    }

    // `_sozlukGelinceCalistir` bekçi içindir (tests/test_d35_dil_safligi_a1.py):
    // geç gelen sözlük davranışı DOM kurmadan ölçülebilsin diye dışa verilir.
    window.SixDofPanel = { init, run,
                           // V306/UÇUŞ-3: proje şeridinin kayıt/açılış kancaları.
                           projeDurumu: projeDurumu,
                           projeDurumunuKur: projeDurumunuKur,
                           // V307/FS-YÜK: Fırlatma Sahası köprüsünün faydalı yükü.
                           payloadForFlight: payloadForFlight,
                           _sozlukGelinceCalistir: sozlukGelinceCalistir };
})();

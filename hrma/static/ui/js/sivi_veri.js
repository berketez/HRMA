/* /calculate_liquid yanıtı → ekran modeli.
   Yalnız yanıtta (ve CAD planında) olan değer taşınır; yanıtta olmayan alan
   null kalır ve ekrana hiç basılmaz. Türetilen tek şey konumdur: istasyonun
   eksen konumu, bölüm kesri × bölüm boyudur (yanıtın kendi tanımı). */
import { T, TF, SRV, say, nf, uyariTr, malzemeTr } from './cekirdek.js';

const yol = (o, y) => y.split('.').reduce((a, k) => (a && typeof a === 'object' && k in a) ? a[k] : null, o);
const sayi = (o, y) => { const v = yol(o, y); return say(v) ? v : null; };

/* CAD planı v2 nozulu eğri parçalarıyla (revolve_curve) verir; çizim çokgen
   ister. Noktalar planın kendi profile_rz_mm'idir, yeni nokta üretilmez;
   parça başına kenar etiketi çokgenin kenarlarına dağıtılır. */
export function planCokgen(plan) {
  if (!plan || !Array.isArray(plan.parts) || !plan.parts.some(p => p.geometry && p.geometry.kind === 'revolve_curve')) return plan;
  const duz = p => {
    const g = p.geometry; if (!g || g.kind !== 'revolve_curve' || !Array.isArray(g.profile_rz_mm)) return p;
    const s = Array.isArray(g.segments) ? g.segments : [], e = Array.isArray(g.edge_tags) ? g.edge_tags : [], k = s.length && e.length === s.length ? s.flatMap((q, i) => Array(q.points.length - 1).fill(e[i])) : e;
    return Object.assign({}, p, { geometry: Object.assign({}, g, { kind: 'revolve', edge_tags: g.profile_rz_mm.map((_, i) => k[i] || []) }) });
  };
  return Object.assign({}, plan, { parts: plan.parts.map(duz) });
}

/* ---------- Motor modeli: gerçek kontur, mm ---------- */
function kontur(y, plan) {
  const Lc = sayi(y, 'chamber_length_mm'), Dc = sayi(y, 'chamber_diameter_mm'), Dt = sayi(y, 'throat_diameter_mm'), De = sayi(y, 'exit_diameter_mm'), Ly = sayi(y, 'cooling_system.convergent_length'), Li = sayi(y, 'cooling_system.divergent_length'), P = yol(y, 'nozzle_contour.points');
  if ([Lc, Dc, Dt, De].some(v => v == null) || !Array.isArray(P) || P.length < 3) return null;
  const Rc = Dc / 2, p = []; for (let i = 0; i < 10; i++) p.push([Lc * i / 10, Rc]); P.forEach(([z, r]) => p.push([Lc + z * 1000, r * 1000]));
  const L = p[p.length - 1][0], ib = p.reduce((a, q, i) => q[1] < p[a][1] ? i : a, 0), xT = Ly != null ? Lc + Ly : p[ib][0];
  const ad = n => plan && plan.parts.find(q => q.name === n), nz = ad('nozzle_housing'), np = nz && nz.geometry.profile_rz_mm, on = ad('forward_closure'), op = on && on.geometry.profile_rz_mm;
  const r = x => { let i = 1; while (i < p.length - 1 && p[i][0] < x) i++; const a = p[i - 1], b = p[i]; return a[1] + (b[1] - a[1]) * Math.max(0, Math.min(1, (x - a[0]) / ((b[0] - a[0]) || 1))); };
  const M = { Lc, Rc, Rt: Dt / 2, Re: De / 2, Ly: xT - Lc, Li: Li != null ? Li : L - xT, L, xT, p, r, t: np ? np[np.length - 1][1] - np[0][1] : 0, FL: op ? -Math.min(...op.map(q => q[0])) : 0 };
  const ps = yol(y, 'cooling_system.nozzle_station_profile'); M.ist = Array.isArray(ps) ? ps.filter(s => s && say(s.x_fraction_of_section)).map(s => ({ x: s.section === 'convergent' ? Lc + s.x_fraction_of_section * M.Ly : xT + s.x_fraction_of_section * M.Li, M: say(s.mach) ? s.mach : null, T: say(s.static_temperature_K) ? s.static_temperature_K : null, q: say(s.heat_flux_W_m2) ? s.heat_flux_W_m2 / 1000 : null, A: say(s.area_ratio) ? s.area_ratio : null, b: s.section })) : [];
  return M;
}

/* ---------- Kesit renk alanları ---------- */
const renkHex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
export const RAMPA = { sicak: ['#3b1408', '#84300c', '#c9540f', '#f0821f', '#ffbd55', '#fff3d2'], ay: ['#2a2d33', '#50545c', '#7b7f87', '#a8abb0', '#d2d2d0', '#faf6ec'] };
function rampa(ad, t) { const s = RAMPA[ad]; t = Math.max(0, Math.min(1, t)) * (s.length - 1); const i = Math.min(s.length - 2, Math.floor(t)), f = t - i, a = renkHex(s[i]), b = renkHex(s[i + 1]); return [0, 1, 2].map(j => a[j] + (b[j] - a[j]) * f); }
function alanlar(y, M) {
  if (!M || !M.ist.length) return {}; const tepe = sayi(y, 'cooling_system.peak_heat_flux'), o = {
    q: { ad: T('ui.isiAkisi'), tam: T('ui.isiAkisiTam'), birim: 'kW/m²', d: 0, rampa: 'sicak', oda: sayi(y, 'cooling_system.chamber_heat_flux'), odaNot: T('ui.odaTekDeger') },
    T: { ad: T('ui.sicaklik'), tam: T('ui.sicaklikTam'), birim: 'K', d: 0, rampa: 'sicak', oda: sayi(y, 'chamber_temperature'), odaNot: T('ui.odaTekSicaklik') },
    M: { ad: T('ui.mach'), tam: T('ui.machTam'), birim: '', d: 2, rampa: 'ay', oda: null }
  };
  for (const k in o) {
    const A = o[k]; A.n = M.ist.filter(s => s[k] != null).map(s => [s.x, s[k]]); if (A.n.length < 2) { delete o[k]; continue; }
    if (k === 'q' && tepe != null) { A.n.push([M.xT, tepe]); A.n.sort((a, b) => a[0] - b[0]); }
    const v = A.n.map(n => n[1]); A.min = Math.min(...v); A.max = Math.max(...v, A.oda || 0);
    A.deger = x => { if (x < M.Lc) return A.oda; const n = A.n; if (x <= n[0][0]) return n[0][1]; if (x >= n[n.length - 1][0]) return n[n.length - 1][1]; let i = 1; while (n[i][0] < x) i++; return n[i - 1][1] + (n[i][1] - n[i - 1][1]) * (x - n[i - 1][0]) / (n[i][0] - n[i - 1][0]); };
    A.renk = w => w == null ? [46, 48, 53] : rampa(A.rampa, (w - A.min) / ((A.max - A.min) || 1));
  }
  return o;
}
export const rampaCss = A => `linear-gradient(90deg,${RAMPA[A.rampa].join(',')})`;

/* ---------- Taramalar ---------- */
const dizi = v => Array.isArray(v) && v.length > 1 && v.some(say) ? v.map(q => say(q) ? q : null) : null;
/* Film soğutmada tarama blokları (performance_maps) yalnız yanan çekirdek akışın Isp'sidir;
   kart ve irtifa tablosu film debisini de düşer. Aynı pay burada uygulanır: çekirdek/(çekirdek + film),
   film yakıtın sabit payı olduğundan O/F'ye bağlıdır. Film yoksa 1. */
const filmPayi = (y, of) => { const p = ((y.cooling_system || {}).film_cooling || {}).performance || {}, m = (y.feed_system || {}).mass_flow_rates || {}, q = say(m.fuel_film_and_dump) ? m.fuel_film_and_dump / m.fuel_core : p.film_coolant_flow_kg_s / p.core_fuel_flow_kg_s; return say(q) && q > 0 && say(of) ? 1 / (1 + q / (1 + of)) : 1; };
function seriler(y) {
  const pm = y.performance_maps || {}, o = {}, ap = pm.altitude_performance || {}, of = pm.mixture_ratio_optimization || {}, pc = pm.chamber_pressure_optimization || {}, r = (((y.cooling_system || {}).film_cooling || {}).performance || {}).core_mixture_ratio, k = filmPayi(y, r), kat = (v, f) => Array.isArray(v) ? v.map((q, i) => say(q) ? q * f(i) : q) : v;
  { const nokta = new Map(), ekle = (h, F, I) => { if (say(h) && ![...nokta.keys()].some(k => Math.abs(k - h) < 1)) nokta.set(h, [say(F) ? F : null, say(I) ? I : null]); };
    (Array.isArray(y.altitude_performance) ? y.altitude_performance : []).forEach(a => a && ekle(a.altitude, a.thrust, a.specific_impulse)); (Array.isArray(ap.altitude_range) ? ap.altitude_range : []).forEach((h, i) => ekle(h, (ap.thrust_vs_altitude || [])[i], (kat(ap.isp_vs_altitude, () => k) || [])[i]));
    const h = [...nokta.keys()].sort((a, b) => a - b), I = dizi(h.map(k => nokta.get(k)[1])), F = dizi(h.map(k => nokta.get(k)[0] == null ? null : nokta.get(k)[0] / 1000)); o.irtifa = { x: h.map(k => k / 1000), isp: I, itki: F }; }
  /* düşülen debinin adı eksene yazılır */ o.of = { dahil: filmPayi(y, 1) === 1 ? '' : [(((y.cooling_system || {}).film_cooling || {}).performance || {}).film_coolant_flow_kg_s > 0 && 'film', y.cooling_type === 'dump_cooling' && 'dump'].filter(Boolean).join(' + ') || 'film', x: dizi(of.mr_range), isp: dizi(kat(of.isp_vs_mr, i => filmPayi(y, (of.mr_range || [])[i]))), c: dizi(of.cstar_vs_mr) };
  o.pc = { x: dizi(pc.pc_range), isp: dizi(kat(pc.isp_vs_pc, () => k)), dt: dizi(pc.throat_diameter_vs_pc_mm), f: dizi((pc.thrust_vs_pc_fixed_throat || []).map(v => say(v) ? v / 1000 : null)) };
  return o;
}

/* ---------- Uyarılar ----------
   Kaynak adresleri ve ayıklama kuralı eski sayfanın liquidCollectWarnings /
   liquidDeepWarnings işlevleriyle aynıdır; metni aynı çevirici (AnalysisDock.ui.warnText) kurar. */
const DERIN = ['cooling_system.wall_temperature_correlation_band.warnings', 'thermal_protection.station_march.warnings', 'injection_system.injector_design_detail.warnings', 'detailed_feed_system.engine_cycle_solution.warnings', 'detailed_feed_system.valve_feedline.fuel_line.validity', 'detailed_feed_system.valve_feedline.fuel_line.valve.validity', 'detailed_feed_system.valve_feedline.oxidizer_line.validity', 'detailed_feed_system.valve_feedline.oxidizer_line.valve.validity'];
/* uyarının saydığı girdi (electric_motor_power_density) formdaki adıyla yazılır; formda olmayan ad olduğu gibi kalır */
const girdiAdi = t => typeof t !== 'string' ? t : t.replace(/(?<![\w./\\-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/\\(-]|\.\w)/g, k => { const a = ['ui.a.' + k, 'liq.ui.' + k].find(q => window.I18N && window.I18N.has(q)); return a ? T(a) : k; });
/* besleme hattının geçiş rejimi iletisi sunucudan yalnız İngilizce gelir (valve_feedline.py) */
const GECIS = /Reynolds number (\d+) falls in the transitional band \((\d+)-(\d+)\) where[\s\S]*?no silent extrapolation\)\./;
const gecis = t => typeof t !== 'string' ? t : t.replace(GECIS, (_, re, a, b) => TF('ui.sv.gecisRejimi', { re, a, b }));
export const uyariMetni = w => girdiAdi(gecis(uyariCumlesi(w)));
function uyariCumlesi(w0) {
  const w = uyariTr(w0);
  const U = window.AnalysisDock && window.AnalysisDock.ui; if (U && typeof U.warnText === 'function') return U.warnText(w);
  if (w == null) return ''; if (typeof w === 'string') return SRV(w); return w.code ? TF(w.code, w.params || {}, w.fallback || w.code) : SRV(w.message || w.text || JSON.stringify(w));
}
function uyarilar(y) {
  const o = [], v = y.validation || {}, gorulen = new Set(), ek = (l, sinif) => (Array.isArray(l) ? l : []).forEach(w => { const m = uyariMetni(w); if (!m || gorulen.has(m)) return; gorulen.add(m); const c = typeof w === 'string' ? (/^\s*CRITICAL\b/i.test(w) ? 'kritik' : null) : (String(w.severity || '').toLowerCase() === 'critical' ? 'kritik' : w.severity === 'info' ? 'bilgi' : null); o.push({ s: sinif || c || 'uyari', m, kod: (w && w.code) || '' }); });
  ek(v.critical_warnings, 'kritik'); ek(v.regular_warnings); ek(y.warnings);
  const yuk = new Set((yol(y, 'thermal_protection.station_march.promoted_warnings') || []).map(k => k && k.text));
  DERIN.forEach(a => ek((Array.isArray(yol(y, a)) ? yol(y, a) : []).filter(w => w != null && w !== '' && !(typeof w === 'string' && yuk.has(w)) && !(w && typeof w.status === 'string' && ['ok', 'pass', 'valid'].includes(w.status.toLowerCase())))));
  const eng = yol(y, 'openrocket.eng_error'); if (eng && typeof eng === 'object') ek([{ code: 'panelwarn.liquid.eng_not_generated', params: { fields: (Array.isArray(eng.missing_fields) && eng.missing_fields.length) ? eng.missing_fields.map(f => T('ui.engAlan.' + f, f)).join(', ') : String(eng.error || eng.message || 'missing_export_data') } }]);
  ['fuel_line', 'oxidizer_line'].forEach(h => { const l = yol(y, 'detailed_feed_system.valve_feedline.' + h); if (!l) return; const line = h === 'fuel_line' ? T('liq.js.feed_line_fuel', 'Fuel') : T('liq.js.feed_line_oxidizer', 'Oxidizer'), k = l.valve && l.valve.capacity; if (k && k.regime_verified === false) ek([{ code: 'panelwarn.liquid.valve_regime_not_verified', params: { line, cv_required: say(k.cv_required) ? k.cv_required : '?' } }]); const pm = l.pipe_materials; if (pm && 'roughness_provenance' in pm && pm.roughness_provenance === null) ek([{ code: 'panelwarn.liquid.roughness_provenance_undeclared', params: { line } }]); });
  ek(y.input_warnings);
  /* aerospike ve çift çanlı konturun modeli yok: çözücü %80 çanı hesaplar, yanıtta işaretler; ekran bunu yazmıyordu */
  if (yol(y, 'nozzle_angles.nozzle_contour_modelled') === false) o.push({ s: 'uyari', m: TF('ui.sv.konturYok', { ad: T('ui.sv.kontur.' + yol(y, 'nozzle_angles.nozzle_type')) }), kod: 'nozzle_contour_not_modelled' });
  /* Başlık: bilinen kodun kısa adı, yoksa iletinin ilk cümlesi, o da uzunsa sözcük sınırında kesilmiş başı.
     Kısaltılan ya da adlandırılan her uyarının tam metni açılınca okunur. */
  o.forEach(u => { const ad = u.kod && window.I18N.has('ui.w.' + u.kod) ? T('ui.w.' + u.kod) : ''; if (ad) { u.b = ad; u.g = u.m; return; } const k = /^(.{12,110}?[^\s.]{2}\.)\s+(?=[A-ZÇĞİÖŞÜ])/.exec(u.m); if (k) { u.b = k[1]; u.g = u.m.slice(k[0].length); } else if (u.m.length > 120) { u.b = u.m.slice(0, u.m.lastIndexOf(' ', 104)) + '…'; u.g = u.m; } else { u.b = u.m; u.g = ''; } });
  const sira = { kritik: 0, uyari: 1, bilgi: 2 }; /* aynı önemde: motorun kodlu kayıtları, sonra düz metinler */ return o.sort((a, b) => sira[a.s] - sira[b.s] || !!b.kod - !!a.kod);
}

/* ---------- Çıkış durumu (jet) ---------- */
function cikis(y) {
  const s = (Array.isArray(y.altitude_performance) ? y.altitude_performance : [])[0] || {}, c = { me: s.exit_mach_number, pe: s.exit_pressure_bar, ve: s.exit_velocity, gamma: sayi(y, 'combustion_analysis.stability_analysis.acoustic_modes.inputs.gamma'), tc: y.chamber_temperature, te: 0, de: y.exit_diameter_mm, teta: sayi(y, 'nozzle_angles.exit_angle_deg') };
  return ['me', 'pe', 've', 'gamma', 'tc', 'de', 'teta'].every(k => say(c[k])) ? c : null;
}

const uyariBul = (y, l) => (Array.isArray(y.input_warnings) ? y.input_warnings : []).find(w => w && l.includes(w.code));
/* malzeme sınırı alanda yoksa ve aşıldıysa sayı uyarının kendisindedir */
const asilanSinir = y => { const w = uyariBul(y, ['warn.liquid.radiative_wall_above_allowable', 'warn.liquid.solved_wall_above_allowable']); return w && w.params && say(w.params.allowable_K) ? w.params.allowable_K : null; };
/* Cidar sıcaklığının iki sınırı vardır: kullanıcının tasarım hedefi (max_wall_temp → wall_temperature_limit_K)
   ve malzeme kaydının sınırı (station_march.material_allowable_K). Hüküm KÜÇÜK olanla verilir; ikisi adıyla yazılır. */
export function cidarSiniri(y, govde) { const h = sayi(y, 'cooling_system.wall_temperature_limit_K') || (say(govde.max_wall_temp) ? govde.max_wall_temp : null), z = sayi(y, 'thermal_protection.station_march.material_allowable_K') ?? sayi(y, 'cooling_system.regen_supercritical.summary.material_allowable_temp_K') ?? sayi(y, 'cooling_system.wall_temperature_material_allowable_K') ?? asilanSinir(y), l = [h, z].filter(v => v > 0); return { hedefT: h, malzT: z, izinT: l.length ? Math.min(...l) : null }; }

/* Sıcak cidarın üç yayımlanmış soğutucu bağıntısındaki aralığı (motorun wall_temperature_correlation_band
   bloğu): tek satır. Metan ve hidrojende bağıntılar yüzlerce K ayrışır; hüküm hangisiyle verildiyse adı yazılır. */
const BAGINTI = { jackson: 'Jackson', sieder_tate: 'Sieder–Tate', gnielinski: 'Gnielinski' };
export function cidarBandi(y) {
  const b = yol(y, 'cooling_system.wall_temperature_correlation_band'); if (!b || !say(b.low_K) || !say(b.high_K) || !(b.others_solved > 0)) return '';
  const l = (b.correlations || []).filter(k => !k.used_for_verdict && say(k.peak_wall_hot_K)), kim = f => l.filter(f).map(k => BAGINTI[k.correlation] || k.correlation).join(', '), p = { n: b.others_solved + 1, a: nf(b.low_K), b: nf(b.high_K), t: nf(b.used_K), k: BAGINTI[b.used_correlation] || b.used_correlation };
  const ek = b.within_5_percent ? '' : { above_limit_only_in_used: () => T('ui.sn.bantIkisiAltta'), above_limit_in_some: () => TF('ui.sn.bantBiriAltta', { k: kim(k => k.peak_wall_hot_K <= b.limit_K) }), hotter_correlation_above_limit: () => TF('ui.sn.bantUstte', { k: kim(k => k.peak_wall_hot_K > b.limit_K) }) }[b.limit_code];
  return TF(b.used_is_hottest ? 'ui.sn.bantEnSicak' : 'ui.sn.bantKullanilan', p) + (ek ? ' ' + ek() : '');
}

/* Emniyet işareti (karar K11): iki katmanlı cidarda katsayı yalnız basınca dayanımdır; genleşme farkı ve çevrim
   ömrü hesaplanmadıysa hedefi tutmak "uygun" sayılmaz, bilgi işareti ve adı yazılır. */
/* sfEksik: iki katmanlı cidarda motorun katsayısı iki katmanın KÜÇÜĞÜDÜR; biri hesaplanamadıysa motorun katsayısı yoktur.
   N2O4/MMH 5 kN motorda astar çözülemiyor, soğutucu 759 K çıkıyor, ekran kalan dış kabuğun 12,43'ünü yeşil onayla yazıyordu. */
export const cidarEksik = y => { const l = yol(y, 'structural_analysis.chamber_structure.wall_layers'), k = (Array.isArray(l) ? l : []).filter(q => q && !say(q.safety_factor)).map(q => q.role); return !k.length ? null : k.length > 1 ? 'cidar' : k[0] === 'liner' ? 'astar' : 'kabuk'; };
/* cidarSicak: çözülen cidar, malzemenin ya da kullanıcının izin verdiği sıcaklığın üstünde (hüküm çözücünün kendi uyarısıdır).
   Katsayı o sıcaklıktaki akmayla hesaplanır, sürünmeyi ve ömrü bilmez: 1129 K'deki Inconel 718 (sınır 977 K) 30,87 ve yeşil onay alıyordu. */
const SICAK = ['wall_temp_limit_exceeded', 'solved_wall_above_allowable', 'solved_wall_above_melting', 'radiative_wall_above_allowable', 'radiative_wall_above_melting'].map(k => 'warn.liquid.' + k);
export const cidarSicak = y => yol(y, 'cooling_system.wall_temperature_limit_status') === 'EXCEEDED' || !!uyariBul(y, SICAK);
/* cidarVarsayim: çözülen cidar sıcaklığı yok, katsayı formdaki izin verilen sıcaklıkta okundu. Işınımla soğutulan
   25 kN motor yanma süresi boşken 2,81 ve yeşil onay alıyor, 30 s girilince cidar 3087 K çıkıyordu. */
export const cidarVarsayim = y => !!uyariBul(y, ['warn.liquid.wall_temperature_assumed_target', 'warn.liquid.wall_temperature_assumed_default']) || (yol(y, 'structural_analysis.chamber_structure.wall_layers') || []).some(q => q && q.role === 'liner' && say(q.safety_factor) && /^ASSUMPTION/.test(q.temperature_source || ''));
/* sfGecersiz: cidar erime noktasının ya da dayanım verisinin üstünde. Çözücü katsayıyı orada yalnız teşhis diye verir
   (model_validity_limit_exceeded); film soğutmalı 10 kN motor 3222 K cidarla 2,76 ve yeşil onay alıyordu. */
export const sfGecersiz = y => { const c = yol(y, 'structural_analysis.chamber_structure') || {}, g = v => !!v && (v.model_validity_limit_exceeded === true || yol(v, 'model_validity.model_validity_limit_exceeded') === true); return g(c) || (Array.isArray(c.wall_layers) && c.wall_layers.some(g)); };
export const sfHukmu = o => o.sfEksik ? { isaret: 'uyari', ad: 'ui.sv.sfEksik.' + o.sfEksik } : o.sf == null || o.sfHedef == null ? null : o.sfGecersiz ? { isaret: 'uyari', ad: 'ui.sv.sfGecersiz' } : o.sf < o.sfHedef ? { isaret: 'uyari', ad: 'ui.hedef' } : o.cidarSicak ? { isaret: 'uyari', ad: 'ui.sv.cidarSicak' } : o.cidarVarsayim ? { isaret: 'uyari', ad: 'ui.hedefCidarYok' } : o.astarSf != null && o.astarOmurYok ? { isaret: 'bilgi', ad: 'ui.hedefBasinc' } : { isaret: 'tamam', ad: 'ui.hedef' };

export function modelKur(y, govde, plan) {
  /* form, boş bıraktığınız alanda motorun seçimini söyler (sivi_form.js secimMetni) */
  if (y && y.cooling_system) document.dispatchEvent(new CustomEvent('ui:sivi-yaniti', { detail: { y, govde: govde || {} } }));
  plan = planCokgen(plan);
  const M = kontur(y, plan), ss = 'structural_analysis.chamber_structure.', cs = 'cooling_system.', ec = 'structural_analysis.end_cap_analysis.', nd = 'injector_design.';
  const deniz = yol(y, 'design_ambient.is_sea_level') !== false;
  const k = { kanal: sayi(y, cs + 'cooling_channels'), kw: sayi(y, cs + 'channel_width_mm'), kh: sayi(y, cs + 'channel_height_mm'), wall: say(govde.chamber_wall_thickness) ? govde.chamber_wall_thickness : null };
  const kanalli = y.cooling_type === 'regenerative' && yol(y, ss + 'wall_model') === 'two_layer_regenerative' && [k.kanal, k.kw, k.kh, k.wall].every(v => v > 0);
  const o = {
    y, govde, plan, M, deniz, ALAN: alanlar(y, M), SERI: seriler(y), UYAR: uyarilar(y), cikis: cikis(y), kanal: kanalli ? { wall: k.wall, kh: k.kh, kw: k.kw, nk: k.kanal } : null, bekletildi: yol(y, 'cooling_circuit_publication.scope') === 'design' && yol(y, 'cooling_circuit_publication.status') === 'not_solved', bekletme: yol(y, 'cooling_circuit_publication.status') === 'not_solved' ? (yol(y, 'cooling_circuit_publication.withheld_reason_code') === 'jacket_model_limit' ? T('liq.gate.withheld_model_limit', 'Withheld: jacket model limit') : T('liq.gate.withheld_not_evaluated', 'Withheld: jacket solution not evaluated')) : '',
    itki: sayi(y, 'thrust'), itkiV: sayi(y, 'thrust_vacuum'), isp: deniz ? sayi(y, 'isp_sea_level') : sayi(y, 'isp_design_ambient'), ispV: sayi(y, 'isp_vacuum'), cstar: sayi(y, 'c_star'), debi: sayi(y, 'total_mass_flow'), oks: sayi(y, 'oxidizer_flow'), yak: sayi(y, 'fuel_flow'), dt: sayi(y, 'throat_diameter_mm'), de: sayi(y, 'exit_diameter_mm'), dc: sayi(y, 'chamber_diameter_mm'), lc: sayi(y, 'chamber_length_mm'), yanma: sayi(y, 'burn_time'), tw: sayi(y, 'thrust_to_weight'), pc: sayi(y, 'chamber_pressure'), tc: sayi(y, 'chamber_temperature'), of: sayi(y, 'mixture_ratio'), eps: sayi(y, 'expansion_ratio'), cr: sayi(y, 'contraction_ratio'), pe: sayi(y, 'design_ambient.design_point.exit_pressure_bar'),
    /* iki katmanlı cidar: astarın emniyeti yalnız basınç ve cidar içi ısı farkıdır; genleşme farkı ve çevrim ömrü yanıtta "modellenmedi" (3B kıyas: v35/fea3d-kanit, karar K11) */
    cidarVarsayim: cidarVarsayim(y), sfGecersiz: sfGecersiz(y), sfEksik: cidarEksik(y), cidarSicak: cidarSicak(y), ikiKatman: (yol(y, ss + 'wall_layers') || []).length > 0,
    /* soğutulan motorda kanal kesitte çizilmese de (cidar alanı boş) soğutucunun sayıları yazılır */ sogutmali: y.cooling_type === 'regenerative', cidarCozuldu: yol(y, cs + 'wall_temperature_solved_status') !== 'NOT_EVALUATED', cidarT: sayi(y, cs + 'wall_temperature_solved_K'),
    astarSf: ((yol(y, ss + 'wall_layers') || []).find(q => q && q.role === 'liner') || {}).safety_factor ?? null, astarOmurYok: (yol(y, ss + 'wall_layers_not_modelled') || []).some(q => q === 'low_cycle_fatigue' || q === 'liner_closeout_thermal_expansion_mismatch'),
    /* iki katmanda küçük katsayı (K11) ve hangi katmanın olduğu */ sf: cidarEksik(y) ? null : sayi(y, ss + 'wall_stack_safety_factor') ?? sayi(y, ss + 'hoop_safety_factor'), sfKatman: yol(y, ss + 'wall_stack_governing_layer') || null, kabukSf: sayi(y, ss + 'hoop_safety_factor'), ablatif: ((a) => a && a.status === 'modelled' && a.chamber_liner ? a : null)(yol(y, 'thermal_protection.passive_thermal_protection')), sfHedef: say(govde.safety_factor) ? govde.safety_factor : null, cember: sayi(y, ss + 'hoop_stress'), izin: sayi(y, ss + 'allowable_stress'), mlz: malzemeTr(yol(y, ss + 'material')), mlzK: yol(y, ss + 'material_key'), icP: sayi(y, ss + 'internal_pressure'), kabukT: sayi(y, ss + 'model_validity_evaluations.closeout.wall_temperature_K'), sogukT: sayi(y, cs + 'wall_temperature_solved_cold_K'), astarT: sayi(y, ss + 'model_validity_evaluations.liner_hot_wall.wall_temperature_K'), ...cidarSiniri(y, govde),
    /* motor Isp'si türbin debisini de sayıyorsa ana odanın değeri ayrıdır */ anaIspV: yol(y, 'cycle_isp_accounting.applied') === true ? sayi(y, 'mass_flow_ledger.main_chamber_isp_vacuum_s') : null,
    odaQ: sayi(y, cs + 'chamber_heat_flux'), tepeQ: sayi(y, cs + 'peak_heat_flux'), topQ: sayi(y, cs + 'total_heat_load'), tGir: sayi(y, cs + 'coolant_inlet_temperature'), tCik: sayi(y, cs + 'coolant_exit_temperature'), sDebi: sayi(y, cs + 'coolant_flow_rate'), sHiz: sayi(y, cs + 'coolant_velocity'), sDp: sayi(y, cs + 'cooling_pressure_drop'), lstar: sayi(y, cs + 'l_star'), nk: k.kanal, kw: k.kw, kh: k.kh, ly: sayi(y, cs + 'convergent_length'), li: sayi(y, cs + 'divergent_length'),
    kapakMlz: yol(y, ec + 'material'), enjDp: sayi(y, nd + 'injection_pressure_drop_fuel_bar'), cea: Array.isArray(yol(y, 'cea_comparison.rows')) ? y.cea_comparison.rows : [], varsayilan: Array.isArray(y.defaults_applied) ? y.defaults_applied : []
  };
  return o;
}

/* CAD planı + yanıt → 3B motor kaydı (motor.js) */
export function motorKaydi(m) {
  if (!m.plan || !m.cikis || !m.M || !m.plan.parts.some(p => p.name === 'nozzle_housing')) return null; const g = m.M.ist.filter(s => s.T != null).map(s => [s.x, s.T]);
  return { tur: 'sivi', parcalar: m.plan.parts.filter(p => p.geometry && /^revolve/.test(p.geometry.kind)), cikis: m.cikis, gaz: g.length > 1 ? g : null, kanal: m.kanal };
}

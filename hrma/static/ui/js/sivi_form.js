/* Sıvı motor girdi formu.
   Alanın adı, birimi, aralığı, adımı, varsayılanı, seçenekleri ve ipucu
   /liquid sayfasının kendi işaretlemesinden gelir (hrma/ui_routes.py
   sivi_form_semasi). Görünürlük, otomatik dolum ve istek gövdesi kuralları
   liquid.html'deki işlevlerin karşılığıdır; her işlevin başında adı yazar.
   Ayrışmayı tests/ui/test_ui_sivi_govde.py yakalar (iki sayfanın gövdesi bit bit
   karşılaştırılır). Yalnız bu sayfada olan alanlar EK_ALANLAR'dadır; boşken
   gövdeye girmezler, gövde eski sayfanınkiyle aynı kalır. */
import { $, $$, T, TF, nf, nfs, say, esc, IK } from './cekirdek.js';
import { tankKur, tankCiz, tankDegeri } from './sivi_tank.js';

/* Motorun okuduğu, /liquid sayfasında alanı olmayan girdiler. min/max motorun
   sınır tablosudur (liquid_rocket_engine.py); ayrışmayı tests/test_sivi_form_alanlari.py yakalar. */
export const EK_ALANLAR = [
  { alan: 'cooling_channel_width', oge: 'input', nitelik: { type: 'number', min: '0.889', max: '10', step: 'any' }, birim: { metin: 'mm' }, grup: { 'data-cooling-only': 'regenerative' }, etiket: { anahtar: 'ui.a.cooling_channel_width', metin: 'Channel width' }, ipucu: { anahtar: 'ui.ip.cooling_channel_width', metin: '' } },
  { alan: 'coolant_velocity_target', oge: 'input', nitelik: { type: 'number', min: '5', max: '500', step: 'any' }, birim: { metin: 'm/s' }, grup: { 'data-cooling-only': 'regenerative' }, etiket: { anahtar: 'ui.a.coolant_velocity_target', metin: 'Highest coolant velocity' }, ipucu: { anahtar: 'ui.ip.coolant_velocity_target', metin: '' } },
  { alan: 'tank_geometries', oge: 'tank', nitelik: {}, grup: {}, etiket: { anahtar: 'ui.a.tank_geometries', metin: 'Your own tank' }, ipucu: { anahtar: 'ui.ip.tank_geometries', metin: '' } }
];

/* Yalnız adı geçen çevrimin okuduğu alanlar (liquid.html LIQ_CYCLE_ONLY_FIELDS) */
const ELEKTRIKLI = ['electric_motor_efficiency', 'electric_inverter_efficiency', 'electric_motor_power_density', 'electric_inverter_power_density', 'electric_pump_power_density', 'battery_specific_energy', 'battery_specific_power', 'battery_pack_factor', 'battery_segment_count', 'battery_jettison'];
const SIZDIRMALI = ['bleed_turbine_arrangement', 'bleed_coolant_branch', 'bleed_turbine_inlet_temp', 'bleed_turbine_inlet_pressure', 'bleed_turbine_efficiency', 'oxidizer_turbine_expansion_ratio', 'oxidizer_turbine_efficiency', 'oxidizer_pump_discharge_pressure', 'fuel_pump_discharge_pressure'];
const CEVRIM_OZEL = { electric_pump: ELEKTRIKLI, expander_bleed: SIZDIRMALI }, SERI_TURBIN = ['oxidizer_turbine_expansion_ratio', 'oxidizer_turbine_efficiency'], CEVRIM_SECIM = ['battery_jettison', 'bleed_turbine_arrangement', 'bleed_coolant_branch'];
export const TASLAK = [
  ['itici', ['fuel_type', 'oxidizer_type', 'fuel_density', 'oxidizer_density', 'fuel_viscosity', 'oxidizer_viscosity', 'fuel_boiling_point', 'fuel_heat_capacity']],
  ['tasarim', ['thrust', 'chamber_pressure', 'mixture_ratio', 'combustion_efficiency', 'of_min', 'of_max', 'design_ambient_mode', 'design_ambient_altitude_m', 'design_ambient_pressure_bar']],
  ['besleme', ['engine_cycle', 'preburner_type', 'feed_pressure', 'turbopump_efficiency', 'generator_gas_temp', 'turbine_inlet_pressure', 'turbine_expansion_ratio', ...ELEKTRIKLI, ...SIZDIRMALI, 'chamber_count', 'pressurization_type', 'tank_head_type', 'tank_geometries', 'feed_line_material', 'feed_line_wall_thickness', 'feed_line_length_m', 'feed_line_diameter_mm', 'valve_closure_time_ms']],
  ['enjektor', ['injector_type', 'injector_elements', 'injector_pressure_drop', 'discharge_coefficient', 'fuel_injection_velocity', 'oxidizer_injection_velocity', 'fuel_orifice_diameter', 'oxidizer_orifice_diameter', 'pintle_diameter', 'annular_gap', 'pintle_radial_hole_count', 'pintle_radial_hole_diameter', 'skip_distance', 'injector_material']],
  ['oda', ['characteristic_length', 'contraction_ratio', 'chamber_diameter', 'chamber_wall_thickness', 'chamber_material', 'chamber_roughness']],
  ['sogutma', ['cooling_type', 'coolant_flow_percent', 'film_cooling_percent', 'dump_coolant_percent', 'dump_channel_height', 'dump_nozzle_area_ratio', 'coolant_inlet_temp', 'max_wall_temp', 'cooling_channels', 'cooling_channel_width', 'coolant_velocity_target', 'closeout_material', 'closeout_thickness']],
  ['nozul', ['nozzle_expansion_ratio', 'nozzle_type', 'throat_diameter']],
  ['sinir', ['min_throttle', 'max_burn_duration', 'safety_factor', 'engine_life_cycles', 'target_thrust_to_weight', 'closure_bolt_count', 'closure_bolt_size', 'closure_bolt_class']],
  ['baglanti', ['engine_mount', 'gimbal_range', 'gimbal_actuator_arm', 'gimbal_ring_offset', 'gimbal_bolt_circle', 'gimbal_bolt_count', 'gimbal_material', 'thrust_offset_mm', 'slew_acceleration_deg_s2', 'actuator_supply', 'line_load_factor_g']]
];
/* gövdeye girmeyen alanlar (eski sayfada da yalnız /api/gimbal-mount okur) */
const HESAP_DISI = ['engine_mount', 'gimbal_range', 'gimbal_actuator_arm', 'gimbal_ring_offset', 'gimbal_bolt_circle', 'gimbal_bolt_count', 'gimbal_material', 'thrust_offset_mm', 'slew_acceleration_deg_s2', 'actuator_supply', 'line_load_factor_g'];
let SEMA = null; const bilgi = {};
const el = id => document.getElementById(id);
export const alanAdi = id => { const s = document.querySelector(`label[for="${id}"] span`); return s ? s.textContent.trim() : id; };
export const alanBirimi = id => { const i = $(`[data-birim="${id}"]`); return i ? i.textContent : ''; };
const kisaMi = k => window.I18N.has('ui.a.' + k);
const birimMetni = a => window.I18N.has('ui.b.' + a.alan) ? T('ui.b.' + a.alan) : a.birim ? a.birim.metin.replace(/^\(|\)$/g, '') : '';

const ipucu = a => { const ad = T(kisaMi(a.alan) ? 'ui.a.' + a.alan : a.etiket.anahtar, a.etiket.metin), tam = T(a.etiket.anahtar, a.etiket.metin); return [tam !== ad ? tam : '', a.ipucu && T(a.ipucu.anahtar, a.ipucu.metin), HESAP_DISI.includes(a.alan) ? T('ui.gonderilmez') : '', secimMetni(a.alan)].filter(Boolean).join('\n\n'); };
/* Boş alanın karşılığı: motorun son hesapta kendi seçtiği değer, YANITTAN. Hesap
   yokken ya da değeri kullanıcı verdiyse söylenmez. Yanıt sivi_veri.js modelKur'dan gelir. */
let SON = null;
function secimMetni(id) {
  const c = SON && SON.y.cooling_system, g = SON && SON.govde; if (!c) return '';
  if (id === 'cooling_channel_width') return g[id] === undefined && say(c.channel_width_mm) ? TF('ui.secim.kanal', { v: nfs(c.channel_width_mm) }) : '';
  if (id === 'coolant_velocity_target') return say(c.coolant_velocity) && say(c.channel_height_mm) ? TF((c.channel_selection || {}).changed === true ? 'ui.secim.hizCidar' : c.channel_height_auto_sized === true ? 'ui.secim.hizDerin' : 'ui.secim.hizAyni', { v: nf(c.coolant_velocity, 1), h: nf(c.channel_height_mm, 2) }) : '';
  return '';
}
function secimYaz() { EK_ALANLAR.forEach(a => { const e = el(a.alan), l = $(`label[for="${a.alan}"]`); if (!e || a.oge !== 'input') return; const m = secimMetni(a.alan); not(a.alan, m, 'secim'); if (l) l.title = ipucu(a); if (a.alan === 'cooling_channel_width') e.placeholder = m ? nfs(SON.y.cooling_system.channel_width_mm) : ''; }); }
document.addEventListener('ui:sivi-yaniti', e => { SON = e.detail; if (SEMA) secimYaz(); });
/* data-i18n taşıyan metinleri I18N.apply çevirir; ipucu, birim, özet ve notlar burada yenilenir */
export function dilDegisti() { SEMA.alanlar.forEach(a => { const l = $(`label[for="${a.alan}"]`), b = $(`[data-birim="${a.alan}"]`); if (l) l.title = ipucu(a); if (b) b.textContent = birimMetni(a); }); secimYaz(); tankCiz(); ozetYaz(); iticiYukle(); }
function alanKur(a) {
  if (a.oge === 'tank') return tankKur(a);
  const g = document.createElement('div'); g.className = 'al form-group'; g.dataset.al = a.alan; for (const k in a.grup) g.setAttribute(k, a.grup[k]);
  const l = document.createElement('label'); l.htmlFor = a.alan; const s = document.createElement('span'), kisa = kisaMi(a.alan), an = kisa ? 'ui.a.' + a.alan : a.etiket.anahtar; if (an) s.dataset.i18n = an; s.textContent = T(an, a.etiket.metin); l.append(s);
  l.title = ipucu(a);
  const k = document.createElement('span'); k.className = 'k'; const e = document.createElement(a.oge); e.id = a.alan;
  for (const n in a.nitelik) { if (n === 'placeholder') continue; if (n === 'data-i18n-placeholder') { e.title = T(a.nitelik[n], a.nitelik.placeholder); continue; } e.setAttribute(n, a.nitelik[n]); }
  if (a.oge === 'select') { a.secenekler.forEach(o => { const x = document.createElement('option'); x.value = o.value; const m = o.metin || { metin: o.value }; if (m.anahtar) x.dataset.i18n = m.anahtar; x.textContent = m.anahtar ? T(m.anahtar, m.metin) : m.metin; if (o.gizli) x.hidden = true; if (o.selected) { x.defaultSelected = true; x.selected = true; } e.append(x); }); g.classList.add('tam'); }
  else { e.autocomplete = 'off'; const b = birimMetni(a); k.append(e); if (b) { const i = document.createElement('i'); i.dataset.birim = a.alan; i.textContent = b; k.append(i); } }
  if (a.oge === 'select') k.append(e); g.append(l, k); return g;
}
/* sema: {alanlar, kayit}; kap: grupların basılacağı öğe */
export function formKur(kap, sema, acik = 'tasarim') {
  const var_ = new Set(sema.alanlar.map(x => x.alan)); sema = { ...sema, alanlar: [...sema.alanlar, ...EK_ALANLAR.filter(x => !var_.has(x.alan))] }; SEMA = sema; const a = new Map(sema.alanlar.map(x => [x.alan, x])), gorulen = new Set(), gr = TASLAK.map(([k, l]) => [k, l.filter(x => a.has(x))]); gr.forEach(g => g[1].forEach(x => gorulen.add(x))); const kalan = sema.alanlar.map(x => x.alan).filter(x => !gorulen.has(x)); if (kalan.length) gr.push(['diger', kalan]);
  kap.replaceChildren(...gr.map(([k, l]) => { const d = document.createElement('div'); d.className = 'gr'; const b = document.createElement('button'); b.type = 'button'; b.dataset.gr = k; b.setAttribute('aria-expanded', k === acik); b.innerHTML = IK.ac + `<span data-i18n="ui.g.${k}">${esc(T('ui.g.' + k))}</span><em></em>`; const c = document.createElement('div'); c.className = 'ic'; c.hidden = k !== acik; c.append(...l.map(x => alanKur(a.get(x)))); d.append(b, c); return d; }));
  kap.addEventListener('click', e => { const b = e.target.closest('[data-gr]'); if (b) grupAc(b.dataset.gr, b.getAttribute('aria-expanded') !== 'true', kap); });
  hazirDugme(kap); ['engine_cycle', 'cooling_type', 'injector_type', 'design_ambient_mode', 'bleed_turbine_arrangement'].forEach(k => el(k) && el(k).addEventListener('change', gorunurluk)); ['fuel_type', 'oxidizer_type'].forEach(k => el(k).addEventListener('change', iticiYukle));
  document.addEventListener('input', sahipYaz, true); kap.addEventListener('input', ozetYaz); kap.addEventListener('change', ozetYaz); gorunurluk(); ozetYaz(); iticiYukle();
}
export function grupAc(k, ac = true, kap = document) { $$('[data-gr]', kap).forEach(x => { const o = x.dataset.gr === k && ac; x.setAttribute('aria-expanded', o); x.nextElementSibling.hidden = !o; }); }
export function alanaGit(id) { const e = el(id), g = e && e.closest('.gr'); if (!g) return; grupAc($('[data-gr]', g).dataset.gr); e.scrollIntoView({ block: 'center' }); e.focus({ preventScroll: true }); }
const secMetni = id => { const e = el(id); return e && e.selectedOptions[0] ? e.selectedOptions[0].textContent.trim() : ''; }, dg = id => { const e = el(id); return e && e.value.trim() !== '' && isFinite(+e.value) ? +e.value : null; };
/* Sayı kutuda kesilemez: değer + birim dar kutuya sığmıyorsa geniş kutu (13 px mono ≈ 7,9 px/karakter) */
const sigdir = () => $$('.al input[type=number]').forEach(e => { const b = alanBirimi(e.id).length; e.closest('.al').classList.toggle('gen', b > 5 || e.value.length * 7.9 + 17 + (b ? b * 7.3 + 7 : 0) > 96); });
function ozetYaz() {
  /* dar panelde sığmayan seçenek üç noktayla biter, tam adı ipucunda durur */
  $$('.al select').forEach(e => { e.title = e.selectedOptions[0] ? e.selectedOptions[0].textContent.trim() : ''; });
  const v = { itici: `${secMetni('oxidizer_type').split(/[ (]/)[0]}/${secMetni('fuel_type').split(/[ (]/)[0]}`, tasarim: '', besleme: secMetni('engine_cycle'), enjektor: dg('injector_elements') != null && el('injector_type').value !== 'pintle' ? TF('ui.eleman', { n: nf(dg('injector_elements')) }) : secMetni('injector_type'), oda: secMetni('chamber_material').split(' (')[0], sogutma: secMetni('cooling_type'), nozul: dg('nozzle_expansion_ratio') != null ? 'ε ' + nf(dg('nozzle_expansion_ratio'), dg('nozzle_expansion_ratio') % 1 ? 1 : 0) : '', sinir: dg('max_burn_duration') != null ? nf(dg('max_burn_duration'), dg('max_burn_duration') % 1 ? 1 : 0) + ' s' : '', baglanti: secMetni('engine_mount') };
  sigdir();
  $$('[data-gr]').forEach(b => { const e = $('em', b); e.textContent = v[b.dataset.gr] || ''; e.title = e.textContent; });
}

/* ---------- görünürlük (syncLiquidCycleFields, syncCoolingOnlyFields, syncLiquidInjectorFields, syncLiquidDesignAmbientFields) ---------- */
const CEVRIM_OKUMAZ = { pressure_fed: ['turbopump_efficiency', 'generator_gas_temp', 'turbine_inlet_pressure', 'turbine_expansion_ratio'], gas_generator: ['feed_pressure'], staged_combustion: ['feed_pressure'], full_flow_staged: ['feed_pressure'], expander: ['feed_pressure'], tap_off: ['feed_pressure'], electric_pump: ['feed_pressure', 'generator_gas_temp', 'turbine_inlet_pressure', 'turbine_expansion_ratio'], expander_bleed: ['feed_pressure', 'generator_gas_temp', 'turbine_inlet_pressure'] };
const CEVRIM_IZLENEN = ['turbopump_efficiency', 'generator_gas_temp', 'turbine_inlet_pressure', 'turbine_expansion_ratio', 'feed_pressure', ...ELEKTRIKLI, ...SIZDIRMALI];
/* liqCycleUnreadFields */
const cevrimOkumaz = c => [...(CEVRIM_OKUMAZ[c] || []), ...Object.keys(CEVRIM_OZEL).filter(k => k !== c).flatMap(k => CEVRIM_OZEL[k]), ...(c === 'expander_bleed' && (!el('bleed_turbine_arrangement') || el('bleed_turbine_arrangement').value !== 'series') ? SERI_TURBIN : [])];
const enjektorAdi = v => ({ impinging: 'unlike_impinging' })[v] || v;
export function gorunurluk() {
  const goster = (e, a) => { if (e) e.style.display = a ? '' : 'none'; }, cevrim = el('engine_cycle').value, gizli = cevrimOkumaz(cevrim); goster($('[data-hazir-kume]'), cevrim === 'electric_pump'); goster(el('preburner_type_group'), cevrim === 'staged_combustion');
  CEVRIM_IZLENEN.forEach(id => { const g = el(id) && el(id).closest('.form-group'); if (!g) return; const z = gizli.includes(id); goster(g, !z); if (z) g.setAttribute('data-cycle-hidden', cevrim); else g.removeAttribute('data-cycle-hidden'); });
  const so = el('cooling_type').value; $$('.form-group[data-cooling-only]').forEach(g => goster(g, g.getAttribute('data-cooling-only') === so));
  const enj = el('injector_type'), kn = enjektorAdi(enj.value); if (kn !== enj.value) enj.value = kn; $$('[data-liq-inj-show="pintle"]').forEach(g => goster(g, kn === 'pintle')); $$('[data-liq-inj-hide="pintle"]').forEach(g => goster(g, kn !== 'pintle'));
  const or = el('design_ambient_mode').value || 'sea_level'; $$('[data-liq-ambient-show]').forEach(g => goster(g, g.getAttribute('data-liq-ambient-show') === or));
}

/* ---------- istek gövdesi (collectAllParameters + collectClosureAndFeedLineParams) ---------- */
const optSayi = id => { const e = el(id); if (!e) return undefined; const h = String(e.value == null ? '' : e.value).trim(); if (h === '') return undefined; const v = parseFloat(h); return Number.isFinite(v) ? v : undefined; };
const optSec = id => { const v = el(id) ? el(id).value : ''; return v === '' ? undefined : v; };
const PINTLE = ['pintle_diameter', 'annular_gap', 'pintle_radial_hole_count', 'pintle_radial_hole_diameter', 'skip_distance'], PINTLE_DISI = ['injector_elements', 'fuel_orifice_diameter', 'oxidizer_orifice_diameter'];
function ortamYuku() { const k = el('design_ambient_mode').value || 'sea_level', o = {}; if (k === 'sea_level') return o; o.design_ambient_mode = k; const a = { altitude: 'design_ambient_altitude_m', pressure: 'design_ambient_pressure_bar' }[k]; if (a) { const v = optSayi(a); if (v !== undefined) o[a] = v; } return o; }
function enjektorYuku() { const o = {}; (enjektorAdi(el('injector_type').value) === 'pintle' ? PINTLE : PINTLE_DISI).forEach(id => { const v = optSayi(id); if (v !== undefined) o[id] = v; }); return o; }
/* liqCycleExtraPayload: oda sayısı ve seçili çevrimin kendi alanları */
function cevrimYuku() { const c = el('engine_cycle').value, gizli = cevrimOkumaz(c), o = {}, n = optSayi('chamber_count'); if (n !== undefined) o.chamber_count = n; (CEVRIM_OZEL[c] || []).filter(id => !gizli.includes(id)).forEach(id => { const v = CEVRIM_SECIM.includes(id) ? optSec(id) : optSayi(id); if (v !== undefined) o[id] = v; }); return o; }
/* Yayımlanmış veri kümesi düğmesi: değerler sunucunun tek tablosundan (/api/electric-drive-sets) okunur, burada kopyası yoktur */
function hazirDugme(kap) {
  const y = $('[data-al="electric_motor_efficiency"]', kap); if (!y) return;
  const g = document.createElement('div'); g.className = 'al tam hazir'; g.dataset.hazirKume = ''; const b = document.createElement('button'); b.type = 'button'; b.className = 'dug tk-d'; b.id = 'electricDrivePresetBtn'; b.dataset.i18n = 'liq.ui.electric_preset'; b.textContent = T('liq.ui.electric_preset');
  const s = document.createElement('small'); s.setAttribute('role', 'status'); s.dataset.i18n = 'liq.ui.electric_preset_note'; s.textContent = T('liq.ui.electric_preset_note'); g.append(b, s); y.before(g);
  b.addEventListener('click', async () => {
    const yaz = m => { delete s.dataset.i18n; s.textContent = m; }; b.disabled = true;
    try { const r = await fetch('/api/electric-drive-sets'); if (!r.ok) throw new Error('HTTP ' + r.status); const k = (await r.json()).sets.yu_2020; Object.entries(k.fields).forEach(([id, v]) => { const e = el(id); if (!e) return; e.value = String(v); e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }); yaz(TF('liq.msg.electric_preset_done', { source: k.source_short })); document.dispatchEvent(new CustomEvent('ui:form-degisti')); }
    catch (e) { console.error('HRMA ui: electric drive data', e); yaz(T('liq.msg.electric_preset_failed')); }
    b.disabled = false;
  });
}
export function govde() {
  const V = id => el(id).value, N = optSayi;
  const p = {
    fuel_type: V('fuel_type'), oxidizer_type: V('oxidizer_type'), fuel_density: N('fuel_density'), oxidizer_density: N('oxidizer_density'), fuel_boiling_point: N('fuel_boiling_point'), fuel_viscosity: N('fuel_viscosity'), oxidizer_viscosity: N('oxidizer_viscosity'), fuel_heat_capacity: N('fuel_heat_capacity'),
    mixture_ratio: N('mixture_ratio'), of_min: N('of_min'), of_max: N('of_max'), combustion_efficiency: N('combustion_efficiency'),
    engine_cycle: V('engine_cycle'), preburner_type: V('engine_cycle') === 'staged_combustion' ? V('preburner_type') : undefined, ...ortamYuku(), ...cevrimYuku(),
    thrust: N('thrust'), chamber_pressure: N('chamber_pressure'), feed_pressure: N('feed_pressure'), turbopump_efficiency: N('turbopump_efficiency'), generator_gas_temp: N('generator_gas_temp'), turbine_inlet_pressure: N('turbine_inlet_pressure'), turbine_expansion_ratio: N('turbine_expansion_ratio'),
    injector_type: enjektorAdi(V('injector_type')), fuel_injection_velocity: N('fuel_injection_velocity'), oxidizer_injection_velocity: N('oxidizer_injection_velocity'), injector_pressure_drop: N('injector_pressure_drop'), discharge_coefficient: N('discharge_coefficient'), injector_material: V('injector_material') || undefined, ...enjektorYuku(),
    characteristic_length: N('characteristic_length'), contraction_ratio: N('contraction_ratio'), chamber_wall_thickness: N('chamber_wall_thickness'), chamber_material: V('chamber_material'), chamber_roughness: N('chamber_roughness'),
    cooling_type: V('cooling_type'), nozzle_expansion_ratio: N('nozzle_expansion_ratio'), nozzle_type: V('nozzle_type'), throat_diameter: N('throat_diameter'), cooling_channels: N('cooling_channels'), coolant_flow_percent: N('coolant_flow_percent'), film_cooling_percent: N('film_cooling_percent'), coolant_inlet_temp: N('coolant_inlet_temp'), max_wall_temp: N('max_wall_temp'),
    min_throttle: N('min_throttle'), max_burn_duration: N('max_burn_duration'), target_thrust_to_weight: N('target_thrust_to_weight'), safety_factor: N('safety_factor'), engine_life_cycles: N('engine_life_cycles')
  };
  const dc = N('chamber_diameter'); if (dc !== undefined && dc > 0) p.chamber_diameter = dc;
  $$('.form-group[data-cycle-hidden]').forEach(g => { if (g.getAttribute('data-cycle-hidden') !== p.engine_cycle) return; $$('input[id],select[id]', g).forEach(e => { delete p[e.id]; }); });
  const n = parseInt(V('closure_bolt_count'), 10), q = { closure_bolt_count: Number.isFinite(n) && n >= 1 ? n : undefined, feed_line_wall_thickness: N('feed_line_wall_thickness'), valve_closure_time_ms: N('valve_closure_time_ms'), feed_line_length_m: N('feed_line_length_m'), feed_line_diameter_mm: N('feed_line_diameter_mm'), feed_line_material: optSec('feed_line_material'), pressurization_type: optSec('pressurization_type'), tank_head_type: optSec('tank_head_type') };
  if (q.closure_bolt_count !== undefined) { q.closure_bolt_size = V('closure_bolt_size'); q.closure_bolt_class = V('closure_bolt_class'); }
  if (V('cooling_type') === 'dump_cooling') { q.dump_coolant_percent = N('dump_coolant_percent'); q.dump_channel_height = N('dump_channel_height'); q.dump_nozzle_area_ratio = N('dump_nozzle_area_ratio'); }
  if (V('cooling_type') === 'regenerative') { q.closeout_material = optSec('closeout_material'); q.closeout_thickness = N('closeout_thickness'); q.cooling_channel_width = N('cooling_channel_width'); q.coolant_velocity_target = N('coolant_velocity_target'); }
  q.tank_geometries = tankDegeri();
  return Object.assign(p, q);
}

/* ---------- itici özellikleri (loadPropellantProperties ve yardımcıları) ---------- */
const YAKITA_BAGLI = ['fuel_viscosity', 'fuel_boiling_point', 'fuel_heat_capacity'], BAS_YOG = 6, BAS_TASI = 4;
const anlamli = (v, n) => { v = Number(v); return !isFinite(v) || v === 0 ? v : Number(v.toPrecision(n)); };
const otoMu = e => !!e && e.getAttribute('data-hrma-autofill') === '1', otoYaz = (e, a) => a ? e.setAttribute('data-hrma-autofill', '1') : e.removeAttribute('data-hrma-autofill');
const sahip = e => { const v = (e && e.getAttribute('data-hrma-owner')) || '', i = v.indexOf(':'); return i > 0 ? { tur: v.slice(0, i), kim: v.slice(i + 1) } : null; };
const doldur = (id, v) => { const e = el(id); e.value = v; otoYaz(e, true); sigdir(); }, bosalt = id => { const e = el(id); if (otoMu(e)) { e.value = ''; otoYaz(e, false); } };
const yogTablo = (rol, tur) => { const t = ((SEMA.kayit.table_densities || {})[rol] || {})[String(tur || '').toLowerCase()]; return typeof t === 'number' && isFinite(t) ? t : null; };
function sahipYaz(ev) {
  const e = ev.target; if (!e || !e.id || !e.closest('.form-group')) return; if (otoMu(e)) otoYaz(e, false);
  const kim = [...YAKITA_BAGLI, 'fuel_density'].includes(e.id) ? 'fuel_type' : ['oxidizer_density', 'oxidizer_viscosity'].includes(e.id) ? 'oxidizer_type' : null; if (!kim) return;
  if (String(e.value).trim() === '') e.removeAttribute('data-hrma-owner'); else e.setAttribute('data-hrma-owner', (ev.isTrusted ? 'user' : 'restored') + ':' + el(kim).value); if (e.id === 'fuel_density') not('fuel_density', '');
}
/* alanın altındaki açıklama satırı; metin textContent ile */
export function not(id, metin, tur = 'not') { const g = el(id) && el(id).closest('.form-group'); if (!g) return; let n = $(`small[data-${tur}]`, g); if (!metin) { if (n) n.remove(); return; } if (!n) { n = document.createElement('small'); n.setAttribute('data-' + tur, ''); g.append(n); } n.textContent = metin; }
let istekNo = 0;
export const iticiIptal = () => { istekNo++; };
async function iticiYukle() {
  const F = el('fuel_type').value, O = el('oxidizer_type').value, no = ++istekNo, guncel = () => no === istekNo && el('fuel_type').value === F && el('oxidizer_type').value === O, rho = el('fuel_density');
  const elle = () => { const s = sahip(rho); return !!(s && s.tur === 'user' && String(rho.value).trim() !== ''); }, ad = k => { const o = [...el('fuel_type').options].find(x => x.value === k); return o ? o.textContent.trim() : String(k).toUpperCase(); };
  const yogNot = tablo => { const s = sahip(rho); if (!(elle() && s.kim !== F)) return not('fuel_density', ''); let m = TF('liq.msg.fuel_density_other_fuel', { rho: String(rho.value).trim(), prev: ad(s.kim), fuel: ad(F) }); if (typeof tablo === 'number') m += ' ' + TF('liq.msg.fuel_density_table_value', { fuel: ad(F), table: nf(tablo, 1) }); else if (tablo === null) m += ' ' + TF('liq.msg.fuel_density_no_table_value', { fuel: ad(F) }); not('fuel_density', m); };
  /* liqClearStaleFuelFields: başka yakıt seçiliyken yazılmış yakıt değeri silinir */
  const silinen = YAKITA_BAGLI.filter(id => { const e = el(id), s = sahip(e); if (!e || String(e.value).trim() === '' || !s || s.kim === F) return false; e.value = ''; e.removeAttribute('data-hrma-owner'); otoYaz(e, false); return true; }); not('fuel_type', silinen.length ? TF('liq.msg.fuel_fields_cleared', { fields: silinen.map(alanAdi).join(', ') }) : '');
  ['oxidizer_density', 'oxidizer_viscosity'].forEach(id => { const e = el(id); if (otoMu(e) && e.getAttribute('data-hrma-autofill-ox') !== O) { e.value = ''; otoYaz(e, false); } });
  { const s = sahip(rho); if (s && s.kim !== F && !elle()) { rho.value = ''; otoYaz(rho, false); rho.removeAttribute('data-hrma-owner'); } yogNot(undefined); }
  document.dispatchEvent(new CustomEvent('ui:form-degisti'));
  const al = async (tip, isim) => { const r = await fetch('/api/get-propellant-properties', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ propellant_type: tip, propellant_name: isim }) }); if (!guncel()) return null; if (!r.ok) return null; const d = await r.json(); if (!guncel() || d.status !== 'success') return null; const p = d.properties || {}; return { p, cozuldu: !!(p.storage_state && typeof p.density === 'number') }; };
  const korunur = (id, kim, turler) => { const e = el(id), s = sahip(e); return !!e && !otoMu(e) && String(e.value).trim() !== '' && !!s && s.kim === kim && (!turler || turler.includes(s.tur)); };
  const kunye = (rol, tur, coz) => { const t = yogTablo(rol, tur), id = rol === 'fuel' ? 'fuel_density' : 'oxidizer_density', b = T('liq.msg.field_not_state_resolved'); not(id, coz ? '' : b + ' ' + (t != null ? TF('liq.msg.empty_density_uses_table', { rho: nf(t, 1) }) : T('liq.msg.empty_density_no_table')), 'kunye'); not(rol === 'fuel' ? 'fuel_viscosity' : 'oxidizer_viscosity', coz ? '' : b + ' ' + T('liq.msg.empty_viscosity_solver'), 'kunye'); };
  try {
    const y = await al('liquid_fuel', F); if (!guncel()) return;
    if (y) { kunye('fuel', F, y.cozuldu); const yk = elle() || korunur('fuel_density', F, ['user', 'restored']); if (y.cozuldu && y.p.density && !yk) { doldur('fuel_density', anlamli(y.p.density, BAS_YOG)); rho.setAttribute('data-hrma-owner', 'auto:' + F); } else if (!yk) bosalt('fuel_density'); yogNot(y.cozuldu ? y.p.density : null); const vk = korunur('fuel_viscosity', F, ['user', 'restored']); if (y.cozuldu && y.p.viscosity && !vk) doldur('fuel_viscosity', anlamli(y.p.viscosity, BAS_TASI)); else if (!vk) bosalt('fuel_viscosity'); }
    const o = await al('oxidizer', O); if (!guncel()) return;
    if (o) { kunye('oxidizer', O, o.cozuldu); [['oxidizer_density', o.p.density, BAS_YOG], ['oxidizer_viscosity', o.p.viscosity, BAS_TASI]].forEach(([id, v, n]) => { if (korunur(id, O)) return; if (o.cozuldu && v) { doldur(id, anlamli(v, n)); el(id).setAttribute('data-hrma-autofill-ox', O); } else bosalt(id); }); }
  } catch (e) { console.error('HRMA ui: propellant properties', e); }
  document.dispatchEvent(new CustomEvent('ui:form-degisti'));
}

/* ---------- alan kaydı (project_bar.js serializeFields / restoreFields) ---------- */
const OGE = 'input[id],select[id],textarea[id]', KOK = () => $('.sol') || document;
export function alanlariOku() { const o = {}; $$(OGE, KOK()).forEach(e => { if (e.type === 'number') { const h = String(e.value); if (h.trim() === '') o[e.id] = ''; else { const n = parseFloat(h); o[e.id] = isFinite(n) ? n : h; } } else o[e.id] = String(e.value); }); return o; }
export function alanlariYaz(kayit) {
  const yay = e => { e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }, oge = id => { const e = el(id); return e && e.matches(OGE) && KOK().contains(e) ? e : null; }, hedef = v => v == null ? '' : String(v);
  $$('select[id]', KOK()).forEach(e => { if (Object.prototype.hasOwnProperty.call(kayit, e.id)) return; const h = [...e.options].find(o => o.defaultSelected) || e.options[0]; if (!h || e.value === h.value) return; e.value = h.value; yay(e); });
  let ids = Object.keys(kayit); const sec = id => { const e = oge(id); return !!e && e.tagName === 'SELECT'; }; ids = ids.filter(sec).concat(ids.filter(i => !sec(i)));
  ids.forEach(id => { const e = oge(id); if (e) { e.value = hedef(kayit[id]); yay(e); } });
  for (let t = 0; t < 3; t++) { let n = 0; ids.forEach(id => { const e = oge(id); if (e && e.value !== hedef(kayit[id])) { e.value = hedef(kayit[id]); yay(e); n++; } }); if (!n) break; }
  ids.forEach(id => { const e = oge(id); if (e && e.value !== hedef(kayit[id])) e.value = hedef(kayit[id]); }); tankCiz(); ozetYaz();
}
/* Geri al: değer + sahiplik işaretleri birlikte döner; itici yükleme isteği iptal edilir */
const IM = ['data-hrma-owner', 'data-hrma-autofill', 'data-hrma-autofill-ox'];
export const anlik = () => $$(OGE, KOK()).map(e => [e.id, e.value, IM.map(n => e.getAttribute(n))]);
export function anligaDon(a) { iticiIptal(); a.forEach(([id, v, im]) => { const e = el(id); if (!e) return; e.value = v; IM.forEach((n, i) => im[i] == null ? e.removeAttribute(n) : e.setAttribute(n, im[i])); }); gorunurluk(); tankCiz(); ozetYaz(); $$('small[data-not]', KOK()).forEach(n => n.remove()); document.dispatchEvent(new CustomEvent('ui:form-degisti')); }

/* Excel çalışma kitabının sayfaları: üç eski sayfanın tablolarıyla aynı satır,
   aynı sıra, aynı yuvarlama (exportAnalysisExcel, exportSolidExcel,
   exportLiquidExcel). Etiketler eski sayfanın sözlük anahtarlarından gelir
   (solid.msg.*, liq.*); orada karşılığı olmayanlar i18n_common.js'teki xls.*
   anahtarlarıdır. İngilizce ekranda kitap eski sayfanınkiyle aynıdır, Türkçe
   ekranda sayfa adı, etiket ve cümle Türkçedir; sayılar ve sıra değişmez.
   Yanıtta olmayan değer boş hücredir. */
import { T, SRV } from '../cekirdek.js';
import { tasarimOrtami } from './govde.js';

const S = (v, d = 4) => typeof v === 'number' && isFinite(v) ? Number(v.toFixed(d)) : '';
/* t anındaki değer: port gelişiminin zaman ekseninde olmayan seri (oda basıncı itki eğrisinden, O/F
   kayma serisinden) komşu iki örneğin arasında doğrusal okunur; serinin dışındaki an boş kalır */
const anda = (t, x, y) => { if (!Array.isArray(x) || !Array.isArray(y) || x.length !== y.length || typeof t !== 'number') return null; const i = x.findIndex(v => v >= t); if (i < 0) return null; if (x[i] === t || !i) return x[i] === t ? y[i] : null; return y[i - 1] + (y[i] - y[i - 1]) * (t - x[i - 1]) / (x[i] - x[i - 1]); };
const X = (k, e) => T('xls.' + k, e);
/* yanıttaki kod adı (showerhead, bates) ve cümle: sözlükte yoksa olduğu gibi */
const AD = v => typeof v === 'string' && v ? X('val.' + v, SRV(v)) : v || '';
const tablo = (name, rows) => ({ name, headers: [X('col.parameter', 'Parameter'), X('col.value', 'Value')], rows });

/* ---------- hibrit ---------- */
function hibrit(y) {
  const m = y.motor, b = (m.design_summary && m.design_summary.title) || '', H = (k, e) => X('hyb.' + k, e);
  const basarim = [
    [H('motor_name', 'Motor name'), m.motor_name || (b ? b.split(' - ')[0].trim() : '')], [H('thrust', 'Thrust (N)'), S(m.thrust, 1)], [H('burn_time', 'Burn time (s)'), S(m.burn_time, 2)], [H('total_impulse', 'Total impulse (N.s)'), S(m.total_impulse, 1)],
    [H('isp', 'Isp (design point, at design-altitude ambient) (s)'), S(m.isp, 2)], [H('c_star', 'c* (m/s)'), S(m.c_star, 1)], [H('cf', 'Thrust coefficient'), S(m.cf ?? m.thrust_coefficient, 4)],
    [H('chamber_pressure', 'Chamber pressure (bar)'), S(m.chamber_pressure, 2)], [H('of', 'O/F ratio'), S(m.of_ratio, 3)], [H('mdot_ox', 'Oxidizer flow (kg/s)'), S(m.mdot_ox, 4)], [H('mdot_f', 'Fuel flow (kg/s)'), S(m.mdot_f, 4)], [H('mdot_total', 'Total flow (kg/s)'), S(m.mdot_total, 4)]
  ];
  const geometri = [
    [H('throat_diameter', 'Throat diameter (mm)'), S(m.throat_diameter * 1000, 2)], [H('exit_diameter', 'Exit diameter (mm)'), S(m.exit_diameter * 1000, 2)], [H('expansion_ratio', 'Expansion ratio'), S(m.expansion_ratio, 3)],
    [H('chamber_diameter', 'Chamber diameter (mm)'), S(m.chamber_diameter * 1000, 2)], [H('chamber_length', 'Chamber length (mm)'), S(m.chamber_length * 1000, 2)], [H('l_star_requested', 'L* requested (m)'), S(m.l_star || m.L_star, 3)], [H('l_star_achieved', 'L* achieved (m)'), S(m.l_star_achieved, 3)],
    [H('l_star_note', 'L* note'), typeof m.l_star_note === 'string' && m.l_star_note ? SRV(m.l_star_note) : ''], [H('port_initial', 'Initial port diameter (mm)'), S(m.port_diameter_initial * 1000, 2)], [H('port_final', 'Final port diameter (mm)'), S(m.port_diameter_final * 1000, 2)],
    [H('grain_length', 'Grain length (mm)'), S((m.grain_length || m.L_grain) * 1000, 2)], [H('fuel_mass', 'Fuel mass (kg)'), S(m.fuel_mass, 3)], [H('oxidizer_mass', 'Oxidizer mass (kg)'), S(m.oxidizer_mass, 3)], [H('propellant_mass', 'Propellant mass (kg)'), S(m.propellant_mass_total, 3)]
  ];
  const nesne = v => v && typeof v === 'object' ? v : null, ana = nesne(y.injector) || nesne(m.injector), yedek = nesne(y.injector_design) || nesne(m.injector_design), enj = [];
  const dok = (k, onek) => Object.keys(k).forEach(a => { const v = k[a]; if (typeof v === 'number' || typeof v === 'string') enj.push([onek + X('inj.' + a, a.replace(/_/g, ' ')), typeof v === 'number' ? S(v, 4) : AD(v)]); });
  if (ana) { enj.push([H('source_block', '(source block)'), H('source_main', 'motor.injector — the same block the STEP / DXF / technical-drawing chain is built from')]); dok(ana, ''); }
  else if (yedek) { enj.push([H('source_block', '(source block)'), H('source_backup', 'motor.injector is NOT published in this response; the rows below come from motor.injector_design, which is NOT the block the STEP / DXF / drawing chain is built from')]); dok(yedek, 'injector_design.'); }
  const o = [tablo(X('sheet.performance', 'Performance'), basarim), tablo(X('sheet.geometry', 'Geometry'), geometri)]; if (enj.length) o.push(tablo(X('sheet.injector', 'Injector'), enj));
  const p = m.port_history, e = m.thrust_curve || {}, k = m.of_shift_performance || {};
  if (p && p.time && p.time.length) o.push({ name: X('sheet.port_history', 'Port history'), headers: [H('time', 'Time (s)'), H('port_diameter', 'Port diameter (mm)'), H('chamber_pressure', 'Chamber pressure (bar)'), H('of', 'O/F ratio')], rows: p.time.map((t, i) => [S(t, 3), S((p.port_diameter && p.port_diameter[i]) * 1000, 3), S(anda(t, e.time, e.pressure), 3), S(anda(t, k.time, k.of_ratio), 3)]) });
  return o;
}

/* ---------- katı ---------- */
function kati(y) {
  const g = y.grain_design || {}, n = y.nozzle_angles || {}, M = (k, e) => T('solid.msg.' + k, e);
  const basarim = [
    [X('solid.propellant', 'Propellant'), SRV(y.propellant_name || '')], [M('average_thrust_n', 'Average thrust (N)'), S(y.average_thrust, 1)], [M('peak_thrust_n', 'Peak thrust (N)'), S(y.max_thrust, 1)], [M('burn_time_s', 'Burn time (s)'), S(y.burn_time, 3)],
    [M('total_impulse_n_s', 'Total impulse (N.s)'), S(y.total_impulse, 1)], [M('sea_level_isp_s', 'Sea level Isp (s)'), S(y.isp_sea_level, 2)], [M('vacuum_isp_s', 'Vacuum Isp (s)'), S(y.isp_vacuum, 2)], ['c* (m/s)', S(y.c_star, 1)],
    [M('chamber_pressure_bar', 'Chamber pressure (bar)'), S(y.chamber_pressure, 2)], [M('chamber_temperature_k', 'Chamber temperature (K)'), S(y.chamber_temperature, 1)], [M('propellant_mass_kg', 'Propellant mass (kg)'), S(y.propellant_mass, 3)]
  ];
  const geometri = [
    [M('throat_diameter_mm', 'Throat diameter (mm)'), S(y.throat_diameter, 2)], [M('exit_diameter_mm', 'Exit diameter (mm)'), S(y.exit_diameter, 2)], [M('expansion_ratio', 'Expansion ratio'), S(y.expansion_ratio, 3)],
    [M('case_inner_diameter_mm', 'Case inner diameter (mm)'), S(((y.cad_design || {}).case_design || {}).inner_diameter, 1)], [M('nozzle_length_mm', 'Nozzle length (mm)'), S(n.nozzle_length_mm, 1)],
    [M('convergent_half_angle_deg', 'Convergent half angle (deg)'), S(n.convergent_half_angle_deg, 1)], [M('divergent_half_angle_deg', 'Divergent half angle (deg)'), S(n.divergent_half_angle_deg, 1)]
  ];
  /* yanma hızı katsayısı yayımlanmadıysa hücre nedenini söyler */
  const hiz = (k, d) => typeof y[k] === 'number' && isFinite(y[k]) ? Number(y[k].toFixed(d)) : typeof y.burn_rate_basis === 'string' && y.burn_rate_basis ? X('solid.not_published', 'not published - see "Burn rate basis" below') : '', yasa = y.burn_rate_law;
  const tane = [
    [M('grain_type', 'Grain type'), AD(g.grain_type || y.grain_type)], [M('outer_diameter_mm', 'Outer diameter (mm)'), S(g.outer_diameter_mm, 1)], [M('core_diameter_mm', 'Core diameter (mm)'), S(g.inner_diameter_mm, 1)],
    [M('grain_length_mm', 'Grain length (mm)'), S(g.grain_length_mm, 1)], [M('web_thickness_mm', 'Web thickness (mm)'), S(g.web_thickness_mm, 1)], [X('solid.segments', 'Segments'), S(g.number_of_segments, 0)],
    [M('initial_burning_surface_cm2', 'Initial burning surface (cm2)'), S(g.burning_surface_initial_cm2, 1)], [M('final_burning_surface_cm2', 'Final burning surface (cm2)'), S(g.burning_surface_final_cm2, 1)], [M('volumetric_loading', 'Volumetric loading'), S(g.volumetric_loading, 4)],
    [M('burn_rate_coefficient_a_m_s', 'Burn rate coefficient a (m/s/bar^n)'), hiz('burn_rate_coefficient', 7)], [M('burn_rate_exponent_n', 'Burn rate exponent n'), hiz('burn_rate_exponent', 4)],
    [X('solid.burn_rate_basis', 'Burn rate basis'), typeof y.burn_rate_basis === 'string' ? SRV(y.burn_rate_basis) : ''], [X('solid.burn_rate_law', 'Burn rate law'), yasa ? SRV(yasa.name || yasa.key || '') : ''],
    [X('solid.a_entered', 'Burn rate a entered (unused when a law is active)'), S(y.burn_rate_coefficient_input, 7)], [X('solid.n_entered', 'Burn rate n entered (unused when a law is active)'), S(y.burn_rate_exponent_input, 4)]
  ];
  const o = [tablo(X('sheet.performance', 'Performance'), basarim), tablo(X('sheet.geometry', 'Geometry'), geometri), tablo(X('sheet.grain', 'Grain'), tane)], c = y.thrust_curve;
  if (c && c.time && c.time.length) o.push({ name: X('sheet.thrust_curve', 'Thrust curve'), headers: [M('time_s', 'Time (s)'), M('thrust_n', 'Thrust (N)'), M('pressure_bar', 'Pressure (bar)'), M('burn_area_m2', 'Burn area (m2)'), M('mass_flow_kg_s', 'Mass flow (kg/s)')], rows: c.time.map((t, i) => [S(t, 4), S(c.thrust && c.thrust[i], 2), S(c.pressure && c.pressure[i], 3), S(c.burn_area && c.burn_area[i], 6), S(c.mass_flow && c.mass_flow[i], 5)]) });
  return o;
}

/* ---------- sıvı ---------- */
/* soğutma ceketi çözülmediyse yayımlanmayan alanın hücresi nedenini taşır */
const kapi = y => { const c = y.cooling_circuit_publication; return c && c.status === 'not_solved' && c.withheld_reason_code ? c : null; };
const kapiNedeni = c => c.withheld_reason_code === 'jacket_model_limit' ? T('liq.gate.withheld_model_limit', 'Withheld: jacket model limit') : T('liq.gate.withheld_not_evaluated', 'Withheld: jacket solution not evaluated');
export function alanKapisi(y, yol) {
  const c = kapi(y); if (!c) return '';
  if (c.scope === 'design') { const u = y[String(yol).split('.')[0]]; return u === null || u === undefined ? kapiNedeni(c) : ''; }
  return (Array.isArray(c.withheld_fields) ? c.withheld_fields : []).some(f => yol === String(f) || yol.startsWith(f + '.')) ? kapiNedeni(c) : '';
}
const DERIN = ['thermal_protection.station_march.warnings', 'injection_system.injector_design_detail.warnings', 'detailed_feed_system.engine_cycle_solution.warnings', 'detailed_feed_system.valve_feedline.fuel_line.validity', 'detailed_feed_system.valve_feedline.fuel_line.valve.validity', 'detailed_feed_system.valve_feedline.oxidizer_line.validity', 'detailed_feed_system.valve_feedline.oxidizer_line.valve.validity'];
function derinUyarilar(y, sayi) {
  const o = [], gorulen = new Set(), ust = new Set(), sm = (y.thermal_protection || {}).station_march || {};
  (Array.isArray(sm.promoted_warnings) ? sm.promoted_warnings : []).forEach(k => { if (k && typeof k.text === 'string') ust.add(k.text); });
  DERIN.forEach(yol => {
    const l = yol.split('.').reduce((k, a) => k && typeof k === 'object' && a in k ? k[a] : null, y); if (!Array.isArray(l)) return;
    l.forEach(w => {
      if (w === null || w === undefined || w === '' || (typeof w === 'string' && ust.has(w))) return;
      if (typeof w === 'object' && !Array.isArray(w)) { if (typeof w.status === 'string' && ['ok', 'pass', 'valid'].includes(w.status.toLowerCase())) return; const a = JSON.stringify([w.field, w.status, w.message, w.code, w.params]); if (gorulen.has(a)) return; gorulen.add(a); }
      o.push(w);
    });
  });
  const h = y.openrocket && typeof y.openrocket === 'object' ? y.openrocket.eng_error : null;
  if (h && typeof h === 'object') { const a = Array.isArray(h.missing_fields) ? h.missing_fields : []; o.push({ code: 'panelwarn.liquid.eng_not_generated', severity: 'regular', params: { fields: a.length ? a.join(', ') : String(h.error || h.message || 'missing_export_data'), field_keys: a.map(String) } }); }
  const vf = (y.detailed_feed_system && y.detailed_feed_system.valve_feedline) || null;
  if (vf && typeof vf === 'object') ['fuel_line', 'oxidizer_line'].forEach(a => {
    const hat = vf[a]; if (!hat || typeof hat !== 'object') return; const k = hat.valve && hat.valve.capacity, b = hat.pipe_materials;
    if (k && k.regime_verified === false) o.push({ code: 'panelwarn.liquid.valve_regime_not_verified', severity: 'regular', params: { line: a === 'fuel_line' ? T('liq.js.feed_line_fuel', 'Fuel') : T('liq.js.feed_line_oxidizer', 'Oxidizer'), cv_required: typeof k.cv_required === 'number' ? sayi(k.cv_required, 3) : '?' } });
    if (b && typeof b === 'object' && 'roughness_provenance' in b && b.roughness_provenance === null) o.push({ code: 'panelwarn.liquid.roughness_provenance_undeclared', severity: 'regular', params: { line: a } });
  });
  return o;
}
function uyariMetni(w) {
  const D = window.AnalysisDock; if (D && D.ui && D.ui.warnText) return SRV(D.ui.warnText(w));
  if (w === null || w === undefined) return ''; if (typeof w === 'string') return SRV(w);
  return w.code ? window.I18N.tf(w.code, w.params || {}, w.fallback || w.code) : SRV(w.message || w.text || String(w));
}
function uyariSatirlari(y, sayi) {
  const v = y.validation || {}, o = [], KR = T('liq.msg.critical_warning_tag', 'CRITICAL'), UY = T('liq.msg.warning_tag', 'WARNING');
  const ek = (etiket, w) => { const t = uyariMetni(w); if (t) o.push({ etiket: typeof etiket === 'function' ? etiket(w) : etiket, kod: (w && w.code) || '', metin: t }); }, l = (e, d) => (Array.isArray(d) ? d : []).forEach(w => ek(e, w));
  l(KR, v.critical_warnings); l(UY, v.regular_warnings); l(UY, y.warnings);
  derinUyarilar(y, sayi).forEach(w => ek(q => (typeof q === 'string' ? /^\s*CRITICAL\b/i.test(q) : !!(q && typeof q === 'object' && !Array.isArray(q) && String(q.severity || '').toLowerCase() === 'critical')) ? KR : UY, w));
  l(T('liq.msg.input_warning_tag', 'INPUT'), y.input_warnings); return o;
}
function sivi(y) {
  const sayi = (v, d) => window.I18N && window.I18N.number ? window.I18N.number(v, d) : v.toFixed(d), n = (v, d = 3) => S(v, d), /* hücre sayıdır, metin değil: Excel'de toplanır, sıralanır */ kn = (yol, v, d) => alanKapisi(y, yol) || n(v, d);
  const M = (k, e) => T('liq.msg.' + k, e), G = (k, e) => T('liq.gate.' + k, e), tk = (kapi(y) || {}).scope === 'design', tca = y.thrust_chamber_isp || {}, enj = y.injector_design || {}, fs = y.feed_system || {}, db = fs.mass_flow_rates || {}, pd = fs.pressure_drops || {}, sg = y.cooling_system || {}, ort = tasarimOrtami(y);
  const basarim = [
    tk ? [G('target_thrust', 'Target thrust (your input; not a computed engine thrust)') + ' (N)', n((y.target_thrust_input || {}).value_N, 1)] : [M('thrust_n', 'Thrust (N)'), n(y.thrust, 1)],
    [M('vacuum_thrust_n', 'Vacuum thrust (N)'), kn('thrust_vacuum', y.thrust_vacuum, 1)], [M('chamber_pressure_bar', 'Chamber pressure (bar)'), n(y.chamber_pressure, 2)], [M('mixture_ratio_o_f_2', 'Mixture ratio (O/F)'), n(y.mixture_ratio, 3)],
    [M('optimal_mixture_ratio_o_f', 'Optimal mixture ratio (O/F)'), n(y.optimal_mixture_ratio, 3)], [M('sea_level_isp_s', 'Sea-level Isp (s)'), kn('isp_sea_level', y.isp_sea_level, 2)],
    ...(ort ? [[M('design_ambient_pressure_row', 'Design ambient pressure (bar)'), n(ort.pressure_bar, 5)], [M('design_ambient_isp_row', 'Design-ambient Isp (s)'), kn('isp_design_ambient', y.isp_design_ambient, 2)]] : []),
    [M('vacuum_isp_s', 'Vacuum Isp (s)'), kn('isp_vacuum', y.isp_vacuum, 2)], [M('space_optimised_isp_s', 'Comparison space-nozzle Isp, vacuum (s)'), kn('isp_vacuum_optimized', y.isp_vacuum_optimized, 2)],
    ...(tk ? [[G('tca_isp_sl', 'Thrust chamber (TCA) specific impulse, sea level') + ' (s)', n(tca.sea_level_s, 2)], [G('tca_isp_vac', 'Thrust chamber (TCA) specific impulse, vacuum') + ' (s)', n(tca.vacuum_s, 2)], ['', G('tca_isp_def', 'Thrust chamber (TCA) specific impulse = F_TCA / (g0 · ṁ_TCA): main injector, chamber and nozzle only. The gas-generator / turbine branch is outside its scope, so it is not the engine specific impulse.')]] : []),
    [M('characteristic_velocity_c_m_s', 'Characteristic velocity c* (m/s)'), n(y.c_star, 1)], [M('chamber_temperature_k', 'Chamber temperature (K)'), n(y.chamber_temperature, 1)],
    [M('total_mass_flow_kg_s', 'Total mass flow (kg/s)'), kn('total_mass_flow', y.total_mass_flow, 4)], [M('thrust_to_weight_ratio', 'Thrust-to-weight ratio'), kn('thrust_to_weight', y.thrust_to_weight, 2)]
  ];
  const KANAL = M('cooling_channels', 'Cooling channels'), geometri = [
    [M('chamber_diameter_mm', 'Chamber diameter (mm)'), kn('chamber_diameter', y.chamber_diameter, 2)], [M('chamber_length_mm', 'Chamber length (mm)'), kn('chamber_length', y.chamber_length, 2)],
    [M('throat_diameter_mm', 'Throat diameter (mm)'), kn('throat_diameter', y.throat_diameter * 1000, 2)], [M('exit_diameter_mm', 'Exit diameter (mm)'), kn('exit_diameter', y.exit_diameter * 1000, 2)],
    [M('expansion_ratio', 'Expansion ratio'), n(y.expansion_ratio, 3)], [M('vacuum_expansion_ratio_2', 'Comparison space-nozzle expansion ratio'), n(y.expansion_ratio_vacuum, 3)], [T('liq.ui.cooling_type', 'Cooling type'), AD(y.cooling_type)],
    [KANAL, kn('cooling_system', sg.cooling_channels, 0)], [M('nozzle_length_mm', 'Nozzle length (mm)'), kn('cooling_system', sg.nozzle_length, 2)]
  ];
  /* kanal uyarısı, ilgili satırın hemen altına yazılır */
  const uy = uyariSatirlari(y, sayi), kn2 = uy.filter(w => w.kod && (w.kod.includes('cooling_channel') || w.kod.includes('channel_count'))).map(w => [w.etiket, w.metin]);
  if (kn2.length) geometri.splice(geometri.findIndex(r => r[0] === KANAL) + 1, 0, ...kn2);
  const EK = alanKapisi(y, 'injector_design'), enjektor = [
    ...(EK ? [[T('liq.ui.injector_type', 'Injector type'), EK]] : []), [T('liq.ui.injector_type', 'Injector type'), AD(enj.injector_type)], [M('number_of_elements', 'Number of elements'), n(enj.number_of_elements, 0)],
    [M('fuel_orifice_diameter_mm', 'Fuel orifice diameter (mm)'), n(enj.fuel_orifice_diameter_mm, 3)], [M('oxidizer_orifice_diameter_mm', 'Oxidizer orifice diameter (mm)'), n(enj.oxidizer_orifice_diameter_mm, 3)],
    [M('fuel_injection_velocity_m_s', 'Fuel injection velocity (m/s)'), n(enj.fuel_injection_velocity_m_s, 2)], [M('oxidizer_injection_velocity_m_s', 'Oxidizer injection velocity (m/s)'), n(enj.ox_injection_velocity_m_s, 2)],
    [M('fuel_pressure_drop_bar', 'Fuel pressure drop (bar)'), n(enj.injection_pressure_drop_fuel_bar, 2)], [M('oxidizer_pressure_drop_bar', 'Oxidizer pressure drop (bar)'), n(enj.injection_pressure_drop_ox_bar, 2)],
    [M('discharge_coefficient_fuel', 'Discharge coefficient (fuel)'), n(enj.discharge_coefficient_fuel, 3)], [M('discharge_coefficient_oxidizer', 'Discharge coefficient (oxidizer)'), n(enj.discharge_coefficient_ox, 3)], [M('droplet_diameter_micron', 'Droplet diameter (micron)'), n(enj.droplet_diameter_micron, 2)]
  ];
  const PK = 'feed_system.pressure_drops.', hat = (h, yol, ceket) => [
    [M('tank_outlet_drop_bar', 'Tank outlet drop (bar)'), n(h.tank_outlet, 3)], [M('main_valve_drop_bar', 'Main valve drop (bar)'), n(h.main_valve, 3)], [M('filter_drop_bar', 'Filter drop (bar)'), n(h.filters, 3)], [M('feed_line_drop_bar', 'Feed line drop (bar)'), n(h.feed_lines, 3)],
    ...(ceket ? [[M('regen_jacket_drop_bar', 'Regenerative jacket drop (bar)'), kn(yol + '.regen_jacket', h.regen_jacket, 3)]] : []),
    ...(Object.prototype.hasOwnProperty.call(h, 'cycle_pressure_ladder') ? [[T('liq.cyc.pressure_ladder_bar', 'Preburner / turbine pressure ladder (bar)'), kn(yol + '.cycle_pressure_ladder', h.cycle_pressure_ladder, 3)]] : []),
    [M('injector_drop_bar', 'Injector drop (bar)'), n(h.injector, 3)]
  ];
  const BK = alanKapisi(y, 'feed_system'), besleme = BK ? [[M('feed_system_type', 'Feed system type'), BK]] : [
    [M('feed_system_type', 'Feed system type'), AD(fs.type)], [M('oxidizer_mass_flow_kg_s', 'Oxidizer mass flow (kg/s)'), n(db.oxidizer, 4)], [M('fuel_mass_flow_kg_s', 'Fuel mass flow (kg/s)'), n(db.fuel, 4)], [M('total_mass_flow_kg_s', 'Total mass flow (kg/s)'), n(db.total, 4)],
    [M('xlsx_oxidizer_line', 'Oxidizer line'), ''], ...hat(pd.oxidizer_line || {}, PK + 'oxidizer_line', false), [M('total_oxidizer_side_drop_bar', 'Total oxidizer-side drop (bar)'), n(pd.total_ox, 3)],
    [M('xlsx_fuel_line', 'Fuel line'), ''], ...hat(pd.fuel_line || {}, PK + 'fuel_line', y.cooling_type === 'regenerative'), [M('total_fuel_side_drop_bar', 'Total fuel-side drop (bar)'), kn(PK + 'total_fuel', pd.total_fuel, 3)],
    [M('oxidizer_pump_discharge_pressure_bar', 'Oxidizer pump discharge pressure (bar)'), n(pd.pump_discharge_pressure_ox, 2)], [M('fuel_pump_discharge_pressure_bar', 'Fuel pump discharge pressure (bar)'), kn(PK + 'pump_discharge_pressure_fuel', pd.pump_discharge_pressure_fuel, 2)], [M('feed_system_mass_kg', 'Feed system mass (kg)'), kn('feed_system.total_mass', fs.total_mass, 2)]
  ];
  const o = [tablo(X('sheet.performance', 'Performance'), basarim), tablo(X('sheet.geometry', 'Geometry'), geometri), tablo(X('sheet.injector', 'Injector'), enjektor), tablo(X('sheet.feed_system', 'Feed system'), besleme)];
  if (uy.length) o.push({ name: X('sheet.warnings', 'Warnings'), headers: [X('col.severity', 'Severity'), X('col.warning', 'Warning')], rows: uy.map(w => [w.etiket, w.metin]) });
  return o;
}

export const sayfalar = (tur, y) => ({ hibrit, kati, sivi })[tur](y);

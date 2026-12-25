/* Sıvı Sonuç ekranının ek bölümleri: çevrim ve kısma, turbopompa, besleme ve
   tanklar, enjektör, kararlılık, geçici rejim, yapı, kütle, verim, imalat.
   Her bölüm yanıtın bloğuna bağlıdır: blok yoksa bölüm hiç kurulmaz. Yeni
   blokların (bloklar.js) bölümleri, blok yanıta girdiği gün kendiliğinden görünür. */
import { $, T, TF, nf, say, olcu as n } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { Sonuc } from '../sonuc.js';
import { oge, kat, yol, sayi, nesne, baslik, liste, izgara, ayrinti, tablo, altBaslik, not, hukum, cubuklar, grafikKutusu, ikili, okuma, cevrilmis } from './parca.js';
import { kararlilikVar, kararlilikKur } from './kararlilik.js';
import { imalatVar } from './imalat.js';
import * as BL from './bloklar.js';
import { omurKur, omurSonucu, malzemeAdi } from './astar_omru.js';
import { cidarVarsayim, cidarBandi, sfHukmu } from '../sivi_veri.js';

const D = 'detailed_feed_system.', CS = D + 'engine_cycle_solution', TA = D + 'turbopump_analysis', B = v => T('ui.sb.' + v);
const kW = v => say(v) ? nf(v / 1000, 1) + ' kW' : null;
/* tank çözücüsü malzemeyi kayıt adıyla yayımlar (materials_db 'name'); ekranda sözlüğün adı yazılır */
const KAYIT_ADI = { 'Aluminum 2024-T3': 'mat.aluminum2024', 'Aluminum 6061-T6': 'mat.aluminum6061', 'Aluminum 7075-T6': 'mat.aluminum7075', 'Stainless Steel 304': 'mat.stainless304', 'Stainless Steel 316': 'mat.stainless316', 'Titanium Ti-6Al-4V': 'mat.titanium6al4v' }, tabloAdi = v => KAYIT_ADI[v] ? T(KAYIT_ADI[v], v) : v;
const ad = k => { const a = 'ui.sb.to.' + k; return window.I18N.has(a) ? T(a) : String(k).replace(/_/g, ' '); };
const hukumKur = v => { const k = { stable: ['iyi', 'ui.kr.kararli'], unstable: ['kotu', 'ui.kr.kararsiz'], marginal: ['uyari', 'ui.kr.sinirda'] }[v]; return k ? hukum(T(k[1]), k[0]) : null; };
const secili = (id, v) => { const e = document.getElementById(id), o = e && [...e.options].find(x => x.value === v); return o ? o.textContent.trim() : v ? String(v).replace(/_/g, ' ') : ''; };

/* ---------- türbin denetimi ---------- */
/* Çevrim türbinin verimini KABUL eder; o gücü bu millerle verip veremeyeceğini türbin tasarımı söyler (Analizler, Turbopompa ve
   hatlar; aynı uç). Örnek motorda çevrim 95,4 kW ile kapanıyor, türbin tasarımı 79,7 kW veriyordu; Sonuç yalnız yeşil onay yazıyordu. */
const TURBIN = new WeakMap(), turbinVerimi = c => { const l = Array.isArray(c.shafts) ? c.shafts : [], v = l.map(s => s && s.turbine && s.turbine.efficiency).filter(q => q > 0); return v.length ? Math.min(...v) : null; };
const turbinTasarimi = y => { if (!TURBIN.has(y)) TURBIN.set(y, fetch('/api/turbopump-design', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motor_type: 'liquid', motor_data: y, source_identity: y.identity || null, mount: {} }) }).then(r => r.ok ? r.json() : null).then(d => (d && d.turbine && d.turbine.status === 'ok' && d.turbine.power) || null).catch(() => null)); return TURBIN.get(y); };
function turbinYaz(b, y, acik) {
  const p = oge('p', 'tdn', B('turbinBekle')); b.firstChild.append(p);
  turbinTasarimi(y).then(g => {
    if (!b.isConnected) return; const az = g && g.status !== 'sufficient', h = b.querySelector('h2'), i = h.querySelector('.hks');
    p.textContent = !g ? B('turbinBilinmez') : TF(az ? 'ui.sb.turbinAz' : 'ui.sb.turbinYeter', { a: nf(g.available_kw, 1), b: nf(g.required_kw, 1) }); p.dataset.turbin = !g ? 'yok' : az ? 'az' : 'yeter';
    if (!g || acik) return; const y2 = baslik(oge('div'), '', '', az ? 'uyari' : 'iyi').querySelector('.hks'); if (i) i.replaceWith(y2); else h.prepend(y2);
  });
}

/* ---------- çevrim ve kısma ---------- */
function cevrim(kap, y) {
  const c = yol(y, CS) || {}, m = y.throttle_map || {}, tamam = c.converged === true, dep = !(c.turbine_power_total_W > 0), ad = secili('engine_cycle', c.engine_cycle || c.cycle_type), hesap = y.cycle_isp_accounting || {}, ec = c.electric_drive;
  /* denge, türbin veriminin kabulüyle kapanır; türbin tasarımı ayrı uçta denetlenir, sonucu gelene kadar onay işareti yok */
  const zn = c.pressure_chain || {}, acik = zn.status === 'open', turbinli = tamam && !dep, verim = turbinVerimi(c), dMetin = TF(tamam ? 'ui.sb.dengeTamam' : 'ui.sb.dengeYok', { v: n(kat(c.pump_power_total_W, 1e-3), 1, 'kW') || '–' });
  const bk = baslik(kap, ad || B('cevrim'), c.converged == null ? '' : dep && !ec ? B('pompasiz') : [acik ? TF('ui.sb.zincirAcik', { a: nf(zn.turbine_exit_bar, 1), b: nf(zn.injector_inlet_bar, 1) }) : '', dMetin, turbinli && verim ? TF('ui.sb.verimKabul', { v: nf(100 * verim) }) : ''].filter(Boolean).join(' '), c.converged == null ? null : !tamam || acik ? 'kotu' : turbinli ? 'yok' : 'iyi');
  if (turbinli) turbinYaz(bk, y, acik);
  const g = izgara(kap), ag = Array.isArray(c.preburners) ? c.preburners : [];
  /* pompasız çevrimde güç satırı yoktur: iki tane "0,0 kW" hesap sonucu gibi okunuyordu */
  if (!(dep && !ec && !(c.pump_power_total_W > 0))) liste(g, B('guc'), [[B('oksPompa'), kW(c.pump_power_ox_W)], [B('yakPompa'), kW(c.pump_power_fuel_W)], [B('turbin'), c.turbine_power_total_W > 0 ? kW(c.turbine_power_total_W) : null], [B('turbinDebi'), c.turbine_mdot_total_kg_s > 0 ? n(c.turbine_mdot_total_kg_s, 3, 'kg/s') : null]]);
  liste(g, B('basinclar'), [[B('oksCikis'), n(c.pump_discharge_ox_bar, 1, 'bar')], [B('yakCikis'), n(c.pump_discharge_fuel_bar, 1, 'bar')], [B('tank'), n(sayi(y, 'feed_system.tank_pressure_bar'), 2, 'bar')], [B('uretec'), ag.length ? n(ag[0].pressure_bar, 1, 'bar') : null]]);
  liste(g, B('ispPay'), [[B('ispMotorV'), n(c.isp_engine_vac_s == null ? y.isp_vacuum : c.isp_engine_vac_s, 1, 's')], [B('ispMotorD'), n(c.isp_engine_sl_s == null ? y.isp_sea_level : c.isp_engine_sl_s, 1, 's')], [B('ispOdaV'), n(c.isp_main_vac_s, 1, 's')], [B('ispOdaD'), n(c.isp_main_sl_s, 1, 's')], [B('kayip'), n(c.isp_loss_sl_s == null ? c.isp_loss_s : c.isp_loss_sl_s, 1, 's')], [B('egzozIsp'), n(c.secondary_exhaust_isp_vac_s == null ? c.secondary_exhaust_isp_s : c.secondary_exhaust_isp_vac_s, 1, 's')], [say(y.expansion_ratio_vacuum) ? TF('ui.sb.uzayNozul', { e: nf(y.expansion_ratio_vacuum, 0) }) : '', say(y.expansion_ratio_vacuum) ? n(y.isp_vacuum_optimized, 1, 's') : null], [B('hesapFark'), hesap.status === 'reconciled' ? B('esit') : null]]);
  if (ag.length) { altBaslik(kap, B('onYakici')); tablo(kap, ['', B('of'), B('sicaklik'), B('basinc'), B('debi')], ag.map(a => [B('ag.' + a.name) === 'ui.sb.ag.' + a.name ? String(a.name).replace(/_/g, ' ') : B('ag.' + a.name), n(a.of_ratio, 3), n(a.temperature_K), n(a.pressure_bar, 1), n(a.mdot_total_kg_s, 3)])); }
  BL.cevrimEk(kap, c, y);
  const p = Array.isArray(m.points) ? m.points : [];
  if (p.length) {
    altBaslik(kap, B('kisma')); const k = m.ratio_rule || {}, uy = p.filter(a => a.rule_vs_loop === 'disagree').length, ay = p.filter(a => a.flow_separated).length;
    if (uy) not(kap, TF('ui.sb.kismaUyumsuz', { n: uy })); 
    tablo(kap, [B('itkiYuzde'), B('odaBas'), B('ispV'), 'ΔP / Pc', B('oranKurali'), B('cevrimModeli'), B('nozulAkis')], [...p].sort((a, b) => b.throttle_fraction - a.throttle_fraction).map(a => { const r = a.injector_dp_over_pc; return [n(100 * a.throttle_fraction), n(a.chamber_pressure_bar, 1), n(a.isp_vacuum, 1), n(r, 2), !say(r) || !say(k.minimum_dp_over_pc) ? null : r < k.minimum_dp_over_pc ? hukum(B('altinda'), 'kotu') : r < k.recommended_dp_over_pc ? hukum(T('ui.kr.sinirda'), 'uyari') : hukum(B('ustunde'), 'iyi'), hukumKur(a.chug_loop_verdict), a.flow_separated == null ? null : hukum(B(a.flow_separated ? 'ayrik' : 'dolu'), a.flow_separated ? 'uyari' : 'iyi')]; }), { metin: [4, 5, 6] });
    if (say(k.recommended_dp_over_pc)) not(kap, TF('ui.sb.kismaNot', { a: nf(k.recommended_dp_over_pc, 2), b: nf(k.minimum_dp_over_pc, 2) }));
    if (ay) not(kap, TF('ui.sb.ayrikNot', { v: nf(m.separation_threshold_bar, 2) }));
  }
  const o = y.autogenous_pressurization, sf = yol(y, D + 'supply_feasibility'), g2 = izgara(kap);
  liste(g2, B('otojen'), nesne(o) ? [[B('durum'), o.status === 'not_applicable' ? B('otojenYok') : o.status ? String(cevrilmis(o.status) || o.status).replace(/_/g, ' ') : null], [B('gazKutle'), n(sayi(o, 'total_pressurant_mass_kg'), 2, 'kg')]] : []);
  liste(g2, B('fizibilite'), nesne(sf) ? [[B('gerekenY'), n(sf.requirement_fuel_bar, 1, 'bar')], [B('gerekenO'), n(sf.requirement_oxidizer_bar, 1, 'bar')], [B('mevcut'), sf.status === 'not_evaluated' ? B('sinirYok') : n(sf.available_bar, 1, 'bar')], [B('pay'), n(sf.margin_bar, 1, 'bar')]] : []);
  if (Array.isArray(m.assumptions)) ayrinti(kap, B('varsayimlar'), m.assumptions.map(cevrilmis));
}

/* ---------- turbopompa ---------- */
const pompaVar = y => ['oxidizer_pump', 'fuel_pump'].some(k => nesne(yol(y, `${TA}.${k}`)) && say(sayi(y, `${TA}.${k}.rotational_speed`)));
function turbo(kap, y) {
  const a = yol(y, TA) || {}, P = [['oxidizer_pump', 'oksPompa'], ['fuel_pump', 'yakPompa']].filter(([k]) => nesne(a[k])), t = a.turbine || {}, npsh = P.map(([k]) => a[k]).filter(p => say(p.npsh_available) && say(p.npsh_required)), yeter = npsh.length && npsh.every(p => p.npsh_available >= p.npsh_required);
  baslik(kap, npsh.length ? B(yeter ? 'npshTamam' : 'npshYok') : B('turbo'), n(t.power_output, 1, 'kW') ? TF('ui.sb.turboAlt', { v: n(t.power_output, 1, 'kW'), k: secili('engine_cycle', yol(y, CS + '.engine_cycle')) }) : (secili('engine_cycle', yol(y, CS + '.engine_cycle')) || ''), npsh.length ? yeter ? 'iyi' : 'kotu' : null);
  if (t.power_output > 0) turbinYaz(kap.lastChild, y, true);   /* başlığın işareti emme yüksekliğinindir; türbin yalnız satır yazar */
  tablo(kap, ['', ...P.map(p => B(p[1]))], [['mil', 'rotational_speed', 0, 'rpm'], ['gucM', 'design_power', 1, 'kW'], ['basma', 'design_head', 0, 'm'], ['debi1', 'design_flow_rate', 3, 'kg/s'], ['carkCap', 'impeller_diameter', 1, 'mm', 1000], ['uc', 'impeller_tip_speed', 1, 'm/s'], ['kademe', 'stage_count', 0, ''], ['ns', 'specific_speed_per_stage_us', 0, ''], ['npsha', 'npsh_available', 2, 'm'], ['npshr', 'npsh_required', 2, 'm'], ['verim', 'design_efficiency', 0, '%']].map(([ad, k, d, u, c]) => [B(ad) + (u ? ', ' + u : ''), ...P.map(([q]) => n(say(a[q][k]) ? a[q][k] * (c || 1) : null, d))]).filter(r => r.slice(1).some(v => v != null)).concat([[B('induser'), ...P.map(([q]) => a[q].inducer_required == null ? null : B(a[q].inducer_required ? 'gerekli' : 'gerekmez'))]]));
  const g = ikili(kap);
  P.forEach(([k, ad]) => { const p = a[k], X = p.flow_range, H = p.head_curve; if (!Array.isArray(X) || !Array.isArray(H) || X.length < 3) return; const q = grafikKutusu(g, TF('ui.sb.basmaEgrisi', { p: B(ad) })), E = p.efficiency_curve; let en = 0; X.forEach((v, i) => { if (Math.abs(v - p.design_flow_rate) < Math.abs(X[en] - p.design_flow_rate)) en = i; }); grafik(q.gr, { x: X, y: H, xl: B('debiEks'), yl: B('basmaEks'), renk: k === 'fuel_pump' ? '#ffa63d' : '#4fdcf0', h: 240, sec: en, okuEl: q.oku, oku: i => okuma([['', nf(X[i], 2), 'kg/s'], [B('basma'), nf(H[i]), 'm'], [B('verim'), E ? nf(E[i], 0) : null, '%']]) }); });
  const z = izgara(kap), gg = a.gas_generator || {};
  liste(z, B('turbin'), [[B('gucM'), n(t.power_output, 1, 'kW')], [B('kademe'), n(t.stage_count)], [B('girisT'), n(t.inlet_temperature, 0, 'K')], [B('oranB'), n(t.pressure_ratio, 1)], [B('debi1'), n(t.mass_flow_rate, 3, 'kg/s')], [B('verim'), say(t.efficiency) ? n(kat(t.efficiency, 100), 0, '%') : null], [B('ucT'), n(t.blade_tip_speed, 1, 'm/s')], [B('ortCap'), t.mean_diameter_m ? n(kat(t.mean_diameter_m, 1000), 1, 'mm') : t.mean_diameter_status ? B('verilmediKademe') : null]]);
  liste(z, B('uretec'), gg.status === 'modelled' ? [[B('of'), n(gg.mixture_ratio, 3)], [B('sicaklikY'), n(gg.temperature, 0, 'K')], [B('basincY'), n(gg.chamber_pressure, 1, 'bar')], [B('debiPay'), n(gg.flow_fraction, 2, '%')]] : []);
  if (P.length === 2 && say(a.oxidizer_pump.rotational_speed) && say(a.fuel_pump.rotational_speed) && Math.abs(a.oxidizer_pump.rotational_speed - a.fuel_pump.rotational_speed) > 1) not(kap, TF('ui.sb.disli', { v: nf(Math.max(a.fuel_pump.rotational_speed / a.oxidizer_pump.rotational_speed, a.oxidizer_pump.rotational_speed / a.fuel_pump.rotational_speed), 2) }));
  not(kap, B('guvenilirlik')); BL.turboEk(kap, y);
}

/* ---------- besleme ve tanklar ---------- */
const DUSUM = [['tank_outlet', 'd.tank'], ['main_valve', 'd.vana'], ['filters', 'd.filtre'], ['feed_lines', 'd.hat'], ['regen_jacket', 'd.ceket'], ['injector', 'd.enj']];
function besleme(kap, y) {
  const f = y.feed_system || {}, pd = f.pressure_drops || {}, L = [['oxidizer_line', 'oksHat', pd.total_ox, 'oxidizer_main'], ['fuel_line', 'yakHat', pd.total_fuel, 'fuel_main']].filter(a => nesne(pd[a[0]]));
  baslik(kap, L.length ? B('butce') : B('besleme'), L.map(a => say(a[2]) ? `${B(a[1])}: ${nf(a[2], 1)} bar` : '').filter(Boolean).join('; '));
  const enb = Math.max(...L.flatMap(a => DUSUM.map(d => pd[a[0]][d[0]] || 0))), g = ikili(kap);
  L.forEach(([k, ad]) => { const s = oge('section'); s.append(oge('h3', 'pab', B(ad))); g.append(s); cubuklar(s, DUSUM.map(([a, t]) => [B(t), pd[k][a]]), { birim: 'bar', d: 2, enb }); });
  if (L.length) tablo(kap, ['', ...L.map(a => B(a[1]))], [[B('icCap') + ', mm', ...L.map(a => n(pd[a[0]].line_diameter_mm, 1))], [B('kol'), ...L.map(a => n(pd[a[0]].n_parallel_lines))], [B('hiz') + ', m/s', ...L.map(a => n(pd[a[0]].line_velocity_m_s, 2))], [B('surtunme'), ...L.map(a => n(pd[a[0]].friction_factor, 4))], [B('hatBoy') + ', m', ...L.map(a => n(sayi(f, `feed_lines.${a[3]}.length`), 2))], [B('debi1') + ', kg/s', ...L.map(a => n(pd[a[0]].total_mass_flow_kg_s, 3))]].filter(r => r.slice(1).some(v => v != null)));
  const t = y.propellant_tanks || {}, TK = [['oxidizer_tank', 'oksTank'], ['fuel_tank', 'yakTank']].filter(a => nesne(t[a[0]]));
  if (TK.length) {
    altBaslik(kap, B('tanklar')); const v = (a, p) => sayi(t[a[0]], p);
    tablo(kap, ['', ...TK.map(a => B(a[1]))], [['itici', 'propellant_data.mass', 1, 'kg'], ['hacim', 'dimensions.volume', 1, 'L'], ['cap', 'dimensions.diameter', 0, 'mm'], ['boy', 'dimensions.length', 0, 'mm'], ['cidar', 'dimensions.wall_thickness', 2, 'mm'], ['kutleT', 'structural.tank_mass', 1, 'kg'], ['basincS', 'structural.pressure_rating', 2, 'bar'], ['perdeS', 'internal_structures.slosh_baffles.length', 0, ''], ['kanatcik', 'internal_structures.anti_vortex_device.vane_count', 0, ''], ['perdeK', 'internal_structures.mass_breakdown.baffles', 2, 'kg'], ['icKutle', 'internal_structures.mass_breakdown.total_mass', 2, 'kg'], ['vanaCap', 'internal_structures.instrumentation.relief_valve.diameter', 2, 'mm']].map(([ad, p, d, u]) => [B(ad) + (u ? ', ' + u : ''), ...TK.map(a => n(v(a, p), d))]).filter(r => r.slice(1).some(q => q != null)).concat([[B('malzeme'), ...TK.map(a => tabloAdi(yol(t[a[0]], 'structural.material')))]].filter(r => r[1] || r[2])));
    if (TK.some(a => say(v(a, 'internal_structures.slosh_baffles.length')))) not(kap, B('perdeNot'));
  }
  const s = t.system_summary || {}, ns = yol(y, D + 'npsh_tank_sizing') || {}, k = f.control_system || {}, z = izgara(kap);
  liste(z, B('tankSis'), [[B('topItici'), n(s.total_propellant_mass, 1, 'kg')], [B('nomItici'), n(s.total_propellant_mass_nominal, 1, 'kg')], [B('topTank'), n(s.total_tank_mass, 1, 'kg')], [B('topHacim'), n(s.total_volume, 0, 'L')], [B('bosluk'), n(s.ullage_fraction, 1, '%')], [B('payE'), n(s.safety_margin, 0, '%')], [B('yanmaS'), n(s.burn_time, 2, 's')]]);
  liste(z, B('tankBas'), [[B('basincY'), n(f.tank_pressure_bar, 2, 'bar')], [B('belirleyen'), ns.governing_pump ? B(ns.governing_pump === 'fuel_pump' ? 'yakPompa' : 'oksPompa') : null], [B('sp8107'), Array.isArray(ns.sp8107_inlet_pressure_band_bar) ? ns.sp8107_inlet_pressure_band_bar.map(q => nf(q, 2)).join(' – ') + ' bar' : null]]);
  liste(z, B('donanim'), [[B('anaVana'), n(k.main_valves)], [B('kismaVana'), n(k.throttle_valves)], [B('yedekVana'), n(k.backup_valves)], [B('gimbalE'), n(gimbalEkseni(k.gimbal_actuators))], [B('besTurbo'), n(f.total_mass, 1, 'kg')]]);
  BL.beslemeEk(kap, y); not(kap, B('gimbalNot'));
}

/* ---------- enjektör ---------- */
const delikAkis = h => { if (!nesne(h)) return null; const r = h.regime; return r === 'full' ? B('da.full') : r ? hukum(B('da.' + r), 'uyari') : null; };
function enjektor(kap, y) {
  const i = y.injector_design || {}, d = yol(y, 'injection_system.injector_design_detail') || {}, m = d.momentum || {}, a = d.atomization || {}, F = d.fuel_circuit || {}, O = d.ox_circuit || {}, yp = y.injector_plate_structural || {}, tip = secili('injector_type', i.injector_type || y.injector_type);
  const gz = d.fuel_state_at_injector, gazli = gz && say(gz.area_factor_vs_liquid), sigmaz = nesne(d.hole_plan_fit) && d.hole_plan_fit.fits === false;   /* ceketten gaz çıkan yakıt: delikler gaz akısıyla; required_area_factor_min yalnız gaz akısı çözülemediğinde gelir */
  baslik(kap, tip || B('enjektor'), sigmaz ? B('delikSigmaz') : gz && !gazli ? TF('ui.sb.yakitGaz', { t: nf(gz.temperature_K), r: nf(gz.density_kg_m3, 1), s: nf(gz.orifice_design_density_kg_m3, 1), k: nf(gz.required_area_factor_min, 1) }) : m.ok === false && say(m.momentum_ratio) ? TF('ui.sb.momKotu', { v: nf(m.momentum_ratio, 2), h: nf(m.target, 1) }) : m.ok ? TF('ui.sb.momIyi', { v: nf(m.momentum_ratio, 2) }) : '', sigmaz || gz && !gazli || m.ok === false ? 'uyari' : m.ok ? 'iyi' : null);
  if (gazli) not(kap, TF('ui.sb.yakitGazDelik', { t: nf(gz.temperature_K), r: nf(gz.density_kg_m3, 1), k: nf(gz.area_factor_vs_liquid, 1) }));
  const s = (ad, k, d1, b, f = 1) => [B(ad) + (b ? ', ' + b : ''), n(say(O[k]) ? O[k] * f : null, d1), n(say(F[k]) ? F[k] * f : null, d1)];
  tablo(kap, ['', B('oks'), B('yak')], [s('delik', 'n_orifices', 0), s('delikCap', 'orifice_d_mm', 3, 'mm'), s('hiz', 'velocity_m_s', 1, 'm/s'), s('dusumE', 'delta_p_bar', 1, 'bar'), s('dpPc', 'dp_pc_ratio', 2), s('cd', 'cd', 2), [B('delikAkis'), delikAkis(O.hole_state), delikAkis(F.hole_state)], s('alan', 'total_area_mm2', 1, 'mm²'), s('debi1', 'mdot_kg_s', 3, 'kg/s'), [B('damla') + ', µm', n(a.smd_ox_um, 0), n(a.smd_fuel_um, 0)], [B('manifold') + ', mm', n(i.oxidizer_manifold_diameter_mm, 1), n(i.fuel_manifold_diameter_mm, 1)]].filter(r => r[1] != null || r[2] != null));
  const g = izgara(kap), q = y.injector_pattern || {}, is = y.injection_system || {};
  liste(g, B('desen'), [[B('eleman'), n(i.number_of_elements)], [B('delikT'), n(q.n_holes)], [B('carpma'), n(q.impingement_angle_deg, 0, '°')], [B('sprey'), n(i.spray_angle_deg, 0, '°')], [B('bileske'), n(i.spray_resultant_angle_deg, 1, '°')], [B('filmDelik'), nesne(is.film_holes) && say(is.film_holes.count) ? `${nf(is.film_holes.count)} × ${nf(is.film_holes.diameter_mm, 2)} mm` : null], [B('filmAralik'), n(sayi(is, 'film_holes.pitch_mm'), 1, 'mm')], [B('filmDebi'), n(sayi(is, 'film_holes.mass_flow_kg_s'), 3, 'kg/s')]]);
  liste(g, B('karisma'), [[B('yanmaV'), say(i.combustion_efficiency) ? n(kat(i.combustion_efficiency, 100), 1, '%') : null], [B('karBoy'), n(is.mixing_length_mm, 0, 'mm')], [B('kalis'), n(is.mixing_residence_time, 2, 'ms')], [B('momOran'), n(m.momentum_ratio, 2)], [B('rupe'), n(m.rupe_factor, 2)]]);
  liste(g, B('plaka'), [[B('durum'), yp.status === 'not_requested' ? B('plakaYok') : yp.status ? String(cevrilmis(yp.status) || yp.status).replace(/_/g, ' ') : null], [B('kalinlik'), n(sayi(yp, 'thickness_mm'), 2, 'mm')], [B('sf'), n(sayi(yp, 'safety_factor'), 2)]]);
}

/* ---------- yapı ---------- */
/* dış kabuk yarıçapla inceldiğinde tek kalınlık yetmez: STEP ve teknik resim boğazda ince çizer */
export const katmanEti = q => say(q.throat_thickness_mm) && say(q.thickness_mm) && q.thickness_mm - q.throat_thickness_mm > .005 ? TF('ui.sb.etBogaz', { b: nf(q.thickness_mm, 2), a: nf(q.throat_thickness_mm, 2) }) : n(q.thickness_mm, 2);
function yapi(kap, y, m) {
  const c = yol(y, 'structural_analysis.chamber_structure') || {}, dr = yol(y, 'structural_analysis.design_requirements') || {}, e = yol(y, 'structural_analysis.end_cap_analysis') || {}, k = Array.isArray(c.wall_layers) ? c.wall_layers : [], sf = m.sf, hedef = c.safety_factor, hk = sfHukmu(m), ton = !hk ? null : say(sf) && say(hedef) && sf < hedef ? 'kotu' : hk.isaret === 'uyari' ? 'uyari' : hk.isaret === 'bilgi' || c.safety_factor_is_tautological ? 'yok' : 'iyi', omurYok = (c.wall_layers_not_modelled || []).some(q => q === 'low_cycle_fatigue' || q === 'liner_closeout_thermal_expansion_mismatch'), omur = omurSonucu(y);   /* karar K11: yalnız basınca dayanım onay işareti almaz */
  /* katmanlardan biri hesaplanamadıysa başlık onu söyler: kalan katmanın katsayısı motorun katsayısı değildir */
  const varsT = nf(k.length ? (k.find(q => q.role === 'liner') || {}).max_temperature_K : c.wall_temperature);
  if (m.sfEksik) baslik(kap, B('yapiEksik.' + m.sfEksik), [say(m.kabukSf) ? TF('ui.sb.yapiKabuk', { v: nf(m.kabukSf, 2), h: nf(hedef, 2) }) : '', B('yapiEksikAlt')].filter(Boolean).join(' '), 'uyari');
  else baslik(kap, say(sf) ? TF('ui.sb.yapiSf', { v: nf(sf, 2) }) : B('yapi'), [say(hedef) ? TF(cidarVarsayim(y) ? c.wall_temperature_design_target_K == null ? 'ui.sb.yapiHedefTip' : 'ui.sb.yapiHedefYok' : 'ui.sb.yapiHedef', { v: nf(hedef, 2), t: varsT }) : '', m.sfGecersiz ? B('yapiGecersiz') : m.cidarSicak ? B('yapiSicak') : '', omurYok ? omur ? T('ui.om.yapiAlt') : B('omurYok') : ''].filter(Boolean).join(' '), ton);
  if (k.length) tablo(kap, [B('katman'), B('malzeme'), B('kalinlik') + ', mm', B('gerilme') + ', MPa', B('izin') + ', MPa', B('enSicak') + ', K', B('sf')], k.map(q => [B('kt.' + q.role) === 'ui.sb.kt.' + q.role ? String(q.role).replace(/_/g, ' ') : B('kt.' + q.role), malzemeAdi(q.material_key, q.material), katmanEti(q), n(q.stress_MPa, 1), n(q.allowable_MPa, 1), n(q.max_temperature_K, 0), say(q.safety_factor) ? q.safety_factor >= (q.safety_factor_target || 0) && omurYok ? nf(q.safety_factor, 2) : hukum(nf(q.safety_factor, 2), q.safety_factor >= (q.safety_factor_target || 0) ? 'iyi' : 'kotu') : hukum(T('ui.d.hesaplanmadi'), 'uyari')]), { metin: [0, 1] });
  omurKur(kap, y, m, () => { kap.replaceChildren(); yapi(kap, y, m); });
  const g = izgara(kap);
  if (!k.length) liste(g, B('oda'), [[B('malzeme'), malzemeAdi(c.material_key, c.material)], [B('kalinlik'), n(c.wall_thickness, 2, 'mm')], [B('gerilme'), n(c.hoop_stress, 1, 'MPa')], [B('izin'), n(c.allowable_stress, 1, 'MPa')]]);
  liste(g, B('testler'), [[B('mdp'), n(dr.mdp_bar, 1, 'bar')], [B('kabul'), n(dr.proof_pressure, 1, 'bar')], [B('nitelik'), n(dr.qualification_test_pressure, 1, 'bar')], [B('patlama'), n(dr.burst_pressure, 1, 'bar')], [B('isilCevrim'), n(dr.thermal_cycles)]]);
  liste(g, B('kapak'), [[B('kapTip'), e.head_thickness_used_type ? B(e.head_thickness_used_type === 'flat' ? 'duzK' : 'bombeli') : null], [B('kapKal'), n(e.head_thickness_used_mm, 2, 'mm')], [B('duzKal'), n(e.flat_head_thickness, 2, 'mm')], [B('gerilme'), n(e.head_stress, 1, 'MPa')], [B('sf'), n(e.head_safety_factor, 2)], [B('malzeme'), malzemeAdi(e.material_key, e.material)]]);
  liste(g, B('yigin'), [[B('kalinlik'), n(c.wall_stack_thickness_mm, 2, 'mm')], [B('gereken'), n(c.required_wall_thickness, 2, 'mm')], [B('gazCidar'), n(k.length ? k[0].max_temperature_K : c.wall_temperature, 0, 'K')]]);
  if (c.safety_factor_is_tautological || e.safety_factor_is_tautological) not(kap, B('geriOkunan'));
  if (dr.code) not(kap, TF('ui.sb.testNot', { k: 'NASA-STD-5012C' }));
}

/* ---------- kütle ---------- */
/* bağlantı tipi hesaba gitmez (yalnız gimbal ucu okur): eyleyici sayısı formdaki seçimden */
const gimbalEkseni = v => { const e = document.getElementById('engine_mount'), a = { fixed_mount: 0, gimbal_1axis: 1 }[e && e.value]; return a === undefined ? v : a; };
function kutle(kap, y) {
  const c = y.component_sizing || {}, m = c.component_masses || {}, t = yol(y, 'propellant_tanks.system_summary') || {}, z = c.not_weighed || [], KT = [['combustion_chamber', 'm.oda'], ['nozzle_assembly', 'm.nozul'], ['injector_assembly', 'm.enj'], ['head_end_assembly', 'm.basTaraf'], ['turbopump_assembly', 'm.turbo'], ['electric_pump_assembly', 'm.elektrikli'], ['feed_system', 'm.besleme'], ['gimbal_assembly', 'm.gimbal'], ['ablative_liner', 'm.ablatif'], ['ablative_liner_nozzle', 'm.ablatifNozul']], R = c.mass_ranges || {}, S = (R.turbopump_assembly || {}).range_check;
  const aralik = KT.filter(([k]) => R[k] && say(R[k].low_kg) && say(m[k])).map(([k, a]) => [B(a), `${nf(R[k].low_kg, 1)}–${nf(R[k].high_kg, 1)} kg`]);
  baslik(kap, say(m.total_dry_mass) ? TF('ui.sb.kutleBas', { v: nf(m.total_dry_mass, 1) }) : B('kutle'), say(y.thrust_to_weight) ? TF('ui.sb.tw', { v: nf(y.thrust_to_weight, 1) }) : '');
  cubuklar(kap, KT.filter(([k]) => !(k === 'turbopump_assembly' && m[k] === 0)).map(([k, a]) => [B(a), m[k]]), { birim: 'kg', d: 1 });   /* pompasız motorda turbopompa satırı yok */
  const E = c.engine_total || {}, Q = E.range_check || {}, yayim = E.method === 'published_engines';
  if (yayim) not(kap, TF('ui.sb.kutleYayim', { a: nf(E.low_kg, 0), b: nf(E.high_kg, 0), n: Q.count, h: nf(100 * Q.median_abs_error, 0), i: Q.inside, k: nf(m.chamber_and_hardware, 0) }) + (E.drawn_exceeds ? ' ' + B('kutleAgir') : ''));
  else if (say(E.low_kg)) not(kap, TF(E.relation_not_covering ? 'ui.sb.kutleKapsam' : 'ui.sb.kutleTahmin', { a: nf(E.low_kg, 1), b: nf(E.high_kg, 1), m: nf((E.small_engine_exam || {}).predicted_kg, 0) }));
  if (S && !yayim) not(kap, TF('ui.sb.kutleAralik', { l: nf(100 * S.level, 0), n: S.count, i: S.inside }) + (R.turbopump_assembly.extrapolated ? ' ' + B('kutleDis') : ''));
  z.forEach(q => { if (yayim && q.key === 'injector_assembly') return; /* toplamın içinde */ if (q.key === 'turbopump_assembly') { not(kap, B('turboTartilmadi')); return; } if (q.key === 'electric_pump_assembly') { not(kap, B('elekTartilmadi')); return; } const a = KT.find(k => k[0] === q.key); not(kap, TF('ui.sb.tartilmadi', { p: a ? B(a[1]) : String(q.key || '').replace(/_/g, ' ') })); });
  const D = c.head_end_drawn || {}, alt = (c.dry_mass_lower_bound || {}).parts || [];   /* kayıtlı eski yanıtta baş taraf toplamda değildir */
  if (say(D.mass_kg) && D.in_total_dry_mass === false) not(kap, TF('ui.sb.basTaraf', { v: nf(D.mass_kg, 1) }));
  if (say(D.mass_kg) && D.share_in_total > 0 && D.share_in_total < 1) not(kap, TF('ui.sb.basPay', { v: nf(D.mass_kg, 1), p: nf(100 * D.share_in_total, 0) }));
  if (alt.includes('head_end')) not(kap, B('altBas')); else if (alt.includes('head_end_part')) not(kap, B('altParca'));
  const g = izgara(kap); if (aralik.length) liste(g, B('kutleAralikB'), aralik); liste(g, B('tanklar'), [[B('topTank'), n(t.total_tank_mass, 1, 'kg')], [B('topItici'), n(t.total_propellant_mass, 1, 'kg')]]); not(kap, B('aviyonik'));
}

/* ---------- verim ---------- */
const VAD = { eta_c_star: 'v.yanma', combustion: 'v.yanma', lambda: 'v.irak', lambda_divergence: 'v.irak', divergence: 'v.irak', friction: 'v.surt', eta_f: 'v.surt', eta_friction: 'v.surt', kinetic: 'v.kin', eta_kin: 'v.kin', eta_kinetic: 'v.kin', eta_divergence: 'v.irak', eta_combustion: 'v.yanma' };
function verim(kap, y) {
  const e = y.efficiency_breakdown || {}, z = e.applied_delivery_chain || {}, F = Array.isArray(z.factors) ? z.factors : [];
  baslik(kap, say(e.applied_delivery_efficiency_pct) ? TF('ui.sb.verimBas', { v: nf(e.applied_delivery_efficiency_pct, 1) }) : B('verim2'), B('verimAlt'));
  cubuklar(kap, F.map(f => { const v = [f.value_pct, f.efficiency_pct, f.pct].find(say), k = f.key || f.name || f.symbol; return [VAD[k] ? B(VAD[k]) : String(f.label || k || '').replace(/_/g, ' '), v == null && say(f.value) ? f.value * (f.value <= 1.5 ? 100 : 1) : v]; }), { birim: '%', d: 2, taban: 80, enb: 100 });
  not(kap, B('taban80')); const g = izgara(kap), b = e.efficiency_by_mechanism || {};
  liste(g, 'Isp', [[B('teorik'), n(e.theoretical_isp, 1, 's')], [B('teslim'), n(e.actual_isp, 1, 's')], [B('oranT'), n(e.delivered_vs_theoretical_pct, 1, '%')]]);
  liste(g, B('kiyasModel'), [['v.sinir', b.boundary_layer_efficiency], ['v.yanma', b.combustion_efficiency], ['v.irak', b.divergence_efficiency], ['v.isi', b.heat_transfer_efficiency], ['v.kin', b.kinetic_efficiency], ['v.kar', b.mixing_efficiency], ['v.carpim', e.overall_efficiency]].map(([a, v]) => [B(a), n(v, 2, '%')]));
  not(kap, B('kiyasNot'));
  /* nozulun irtifadaki davranışı: eski "İrtifa profili" grafiğinin üç serisi, ayrı eksenlerde */
  const r = (Array.isArray(y.altitude_performance) ? y.altitude_performance : []).filter(q => say(q.altitude)); if (r.length < 2) return; altBaslik(kap, B('nozulIrtifa')); const k = ikili(kap), x = r.map(q => q.altitude / 1000);
  [['thrust_coefficient', 'cf', 3, '#4fdcf0'], ['nozzle_efficiency', 'nozulV', 4, '#5fd6a5'], ['exit_mach_number', 'mach', 3, '#ffa63d']].forEach(([a, t, d, renk]) => { const Y = r.map(q => say(q[a]) ? q[a] : null), v = Y.filter(q => q != null); if (!v.length) return; if (Math.max(...v) - Math.min(...v) < 1e-9 * Math.abs(v[0])) { not(kap, TF('ui.sb.sabitDeger', { a: B(t), v: nf(v[0], d) })); return; } const q = grafikKutusu(k, B(t)); grafik(q.gr, { x, y: Y, xl: B('irtifaEks'), yl: B(t), renk, h: 220, okuEl: q.oku, oku: i => okuma([['', nf(x[i], 1), 'km'], ['', Y[i] == null ? null : nf(Y[i], d)]]) }); });
}

/* ---------- imalat ---------- */
/* çözücünün süreç cümlesi → eski sayfanın çeviri anahtarı (i18n_pages.js); listede olmayan süreç uydurulmaz */
const SUREC = { 'Machined liner, milled coolant channels, brazed closeout': 'chamber_regen', 'Forged and machined shell with film-coolant ring': 'chamber_film', 'Structural case with ablative liner layup': 'chamber_ablative', 'Formed refractory-alloy shell, welded': 'chamber_radiative', 'Forged and machined': 'chamber_default', 'Brazed cooling channels': 'nozzle_regen', 'Machined contour with film-coolant slots': 'nozzle_film', 'Ablative liner in a composite overwrap': 'nozzle_ablative', 'Formed refractory-alloy contour, welded': 'nozzle_radiative', 'Machined contour': 'nozzle_default', 'CNC drilled impinging orifices': 'inj_impinging', 'CNC machined coaxial elements': 'inj_coaxial', 'CNC drilled showerhead orifices': 'inj_showerhead', 'CNC machined pintle assembly': 'inj_pintle', 'CNC machined orifices': 'inj_default' };
function imalat(kap, y) {
  const a = y.manufacturing_analysis || {}, p = a.manufacturing_processes || {}, t = yol(a, 'critical_tolerances.features') || {}, metin = v => typeof v !== 'string' ? null : SUREC[v] ? T('liq.js.mfg_' + SUREC[v], v) : cevrilmis(v) || v;
  baslik(kap, B('b.imalat'), B('imalatAlt')); const g = izgara(kap);
  liste(g, B('surecler'), [['m.oda', p.chamber], ['m.nozul', p.nozzle], ['m.enj', p.injector]].map(([k, v]) => [B(k), metin(v)]));
  liste(g, B('toleranslar'), Object.entries(t).filter(([, v]) => nesne(v) && say(v.nominal_mm)).map(([k, v]) => [ad(k), `${nf(v.nominal_mm, 2)} ± ${nf(v.tolerance_mm, 2)} mm`]));
  not(kap, B('maliyetYok'));
}

/* anahtar, ne zaman görünür, kurucu, menü değeri */
export const BOLUMLER = [
  ['cevrim', y => nesne(yol(y, CS)) || !!(y.throttle_map && y.throttle_map.points), cevrim], ['turbo', y => pompaVar(y) || BL.turboVar(y), turbo], ['besleme', y => nesne(y.feed_system), besleme], ['enjektor', y => nesne(y.injector_design), enjektor],
  ['kararlilik', kararlilikVar, (k, y) => { kararlilikKur(k, y, { yuksek: !!BL.yf(y) }); BL.yuksekFrekans(k, y); }], ['gecici', BL.geciciVar, BL.gecici], ['yapi', y => nesne(yol(y, 'structural_analysis.chamber_structure')), yapi], ['kutle', y => nesne(yol(y, 'component_sizing.component_masses')), kutle],
  ['verim', y => nesne(y.efficiency_breakdown), verim], ['imalat', imalatVar, imalat]
];
export class SiviSonuc extends Sonuc {
  yukle(m) {
    if (this.m === m && this.E.firstChild) return; const eski = this.bol; if (BOLUMLER.some(b => b[0] === eski)) this.bol = 'genel'; super.yukle(m); this.bol = eski; if (!m) return;
    /* sıcak cidarın bağıntı aralığı, Isıl bölümünde cidarı yazan başlığın altında */
    const bant = cidarBandi(m.y), h = $('#b-isil .pbas h2', this.E); if (bant && h) { const k = oge('div'); h.replaceWith(k); k.append(h, oge('p', 'cbant', bant)); }
    const nv = $('.kenar', this.E), p = $('.pano', this.E), son = $('[data-bol=cea]', nv), var_ = BOLUMLER.filter(b => b[1](m.y));
    var_.forEach(([k]) => { const b = oge('button', '', B('b.' + k)), s = oge('section', 'sbol'); b.type = 'button'; b.dataset.bol = k; nv.insertBefore(b, son); s.id = 'b-' + k; s.hidden = true; p.append(s); });
    this.sec(var_.some(b => b[0] === eski) || $('#b-' + eski, this.E) ? eski : 'genel');
  }
  sec(k) { super.sec(k); BOLUMLER.forEach(([b, , kur]) => { const s = $('#b-' + b, this.E); if (!s) return; s.hidden = b !== k; if (b === k && !s.firstChild && this.m) kur(s, this.m.y, this.m); }); }
}

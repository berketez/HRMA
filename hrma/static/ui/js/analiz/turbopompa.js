/* Turbopompa ve besleme hattı (hrma/api_turbopompa.py). Sayılar tam motor
   CAD'inin kurduğu birimin sayılarıdır; kesit o birimin meridyen
   çokgenleridir, ölçekli çizilir. Pompa ve türbin hemen döner; hattın
   gerilmesi ve doğal frekansı dört girdi verilince ayrı süreçte hesaplanır.
   Ön boyutlandırmadır: etiket hiçbir hâlde kalkmaz. */
import { $, $$, T, TF, SRV, nf, say, esc, hap, hapBagla } from '../cekirdek.js';
import { okuma } from './alan.js';
import { malzeme } from './cidar.js';
import { gonder, retMetni } from './kosu.js';
import { bagla, isYurut, kimlik } from './is.js';
import { semaGetir, semaKur, semaAnahtar } from './cevrim_sema.js';
{ const u = new URL('../../css/sivi_cevrim.css', import.meta.url).href; if (!document.querySelector(`link[href="${u}"]`)) { const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = u; document.head.append(l); } }

const UC = '/api/turbopump-design', YON = ['fuel', 'ox'], S = { pompa: 'fuel' };
const YOL_GIRDI = ['gimbal_range', 'gimbal_actuator_arm_mm', 'gimbal_material', 'line_load_factor_g'];
const NS = 'http://www.w3.org/2000/svg';
const yz = (v, d = 0) => TF('ui.az.a3.yuzde', { v: nf(100 * v, d) });
const varsa = (k, y) => window.I18N.has(k) ? T(k) : y;
const yon = s => T('ui.tp.yon.' + s), hatAd = s => T('ui.tp.hat.' + s);
/* uyarı metni: kodu sözlükte; sayılar okunur basamakla */
const uyari = w => TF(w.code, Object.fromEntries(Object.entries(w.params || {}).map(([k, v]) => [k, say(v) ? nf(v, v % 1 ? 1 : 0) : v])), SRV(w.fallback || w.code));
const malz = k => varsa('adv.mat.' + k, malzeme(k));
const girdiAdi = a => varsa('ui.tp.g.' + a, a);

/* ---------- motordan ---------- */
function engel(k) {
  if (k.tur !== 'liquid') return T('ui.tp.yok.' + k.tur);
  const t = (k.sonuc || {}).turbopump_system || {}, d = (k.sonuc || {}).detailed_feed_system || {}, v = typeof t.turbopumps_required === 'boolean' ? t.turbopumps_required : d.turbopump_required;
  return typeof v === 'boolean' ? null : T('ui.tp.ret.cycle_unknown');
}
/* Türbini olmayan motorda pompa ve mil tasarımı kurulmaz; çevrim şeması yine çizilir. */
function tasarimsiz(k) { const s = k.sonuc || {}, t = s.turbopump_system || {}, d = s.detailed_feed_system || {}, v = typeof t.turbopumps_required === 'boolean' ? t.turbopumps_required : d.turbopump_required; return v === false ? 'pressure_fed' : t.engine_cycle === 'electric_pump' ? 'electric_pump' : null; }
/* çevrim şeması: bütün çevrim türlerinde */
function semaBolum(kap, y) {
  const g = y.sema, s = document.createElement('section'); s.className = 'an-g3t an-tp cs'; s.innerHTML = '<h3></h3><p class="an-not"></p><div class="cs-kap"></div>'; $('h3', s).textContent = T('ui.cs.bas'); $('.an-ay', kap.kok).before(s);
  if (!g || g.status !== 'drawn') { $('p', s).textContent = T(g && g.reason === 'cycle_not_converged' ? 'ui.cs.kapanmadi' : 'ui.cs.yok'); return; }
  const n = kap.kok.querySelector('.cs-kap'); $('p', s).textContent = TF('ui.cs.acik', { c: T('ui.cs.c.' + g.cycle_type) }); n.insertAdjacentHTML('afterend', semaAnahtar(g)); kap.birak(semaKur(n, g));
  if (g.cycle_type === 'full_flow_staged_combustion') { const p = document.createElement('p'); p.className = 'an-not'; p.textContent = T('ui.cs.baglanti'); s.append(p); }
}
const ret = (y, kod) => window.I18N.has('ui.tp.ret.' + y.error) ? TF('ui.tp.ret.' + y.error, { alan: (y.fields || []).map(f => girdiAdi(f.replace(/^mount\./, ''))).join(', ') }) : retMetni(y, kod);

/* ---------- hüküm ---------- */
const tutmayan = y => y.checks.filter(c => c.met === false), bilinmeyen = y => y.checks.filter(c => c.met === null), kurulamayan = y => YON.filter(s => y.pumps[s] && y.pumps[s].status !== 'ok');
const SIRA = ['turbine_power', 'critical_speed', 'line_stress', 'disc_yield', 'suction', 'bearing_dn', 'impeller_head', 'blade_thickness'];
const kim = c => !c.side ? '' : c.id === 'line_stress' ? hatAd(c.side) : /^disc_/.test(c.side) ? TF('ui.tp.disk', { n: c.side.slice(5) }) : yon(c.side);
const basamak = c => ({ rpm: 0, 'mm·rpm': 0, kW: 1, mm: 2, m: 1, MPa: 0 })[c.unit] ?? 2;
const birimli = (v, c) => say(v) ? nf(v, basamak(c)) + (c.unit ? ' ' + c.unit : '') : '–';

/* ---------- kesit ---------- */
const DONEN = '#e08a45', DURAN = '#747e88', MIL = '#c9d0d6';
const dolgu = p => p.role === 'shaft' ? MIL : p.rotating ? DONEN : DURAN;
function kesitCiz(kap, p) {
  const K = p.section, el = kap.sahne, s = document.createElementNS(NS, 'svg'); s.setAttribute('role', 'img'); s.setAttribute('aria-label', TF('ui.tp.kesitAd', { ad: yon(p.side) })); s.style.pointerEvents = 'auto'; el.replaceChildren(s);
  const bos = TF('ui.tp.kesitOku', { ad: yon(p.side), b: nf(p.envelope_mm.length), g: nf(p.envelope_mm.width), y: nf(p.envelope_mm.height) });
  const ciz = () => {
    const W = el.clientWidth, H = el.clientHeight; if (!W || !H) return; s.setAttribute('viewBox', `0 0 ${W} ${H}`);
    const [x0, x1] = K.x_mm, R = K.r_max_mm, ust = 40, alt = 40, o = Math.min((W - 24) / (x1 - x0), (H - ust - alt) / (2 * R)), sx = (W - o * (x1 - x0)) / 2, cy = ust + (H - ust - alt) / 2, X = x => sx + (x - x0) * o;
    const yol = (h, y) => 'M' + h.map(q => `${X(q[0]).toFixed(2)} ${(cy + y * q[1] * o).toFixed(2)}`).join('L') + 'Z';
    const parca = [...K.parts].sort((a, b) => (a.rotating - b.rotating) || ((a.role === 'shaft') - (b.role === 'shaft'))).map(q => `<path data-p="${esc(q.id)}" fill="${dolgu(q)}" fill-rule="evenodd" stroke="#0c0e10" stroke-width=".7" d="${[[q.polygons, -1], [q.polygons_lower || q.polygons, 1]].flatMap(([l, y]) => l.flatMap(g => [g.outer, ...g.holes].map(h => yol(h, y)))).join('')}"/>`).join('');
    /* etiketler: istasyonlar CAD yerleşiminin kendisidir; sığmayan yazılmaz */
    const st = K.stations_mm, orta = a => (a[0] + a[1]) / 2, ad = [...st.impeller_eye.map((_, i) => [st.volute_center[i], st.impeller_eye.length > 1 ? TF('ui.tp.e.carkN', { n: i + 1 }) : T('ui.tp.e.cark')]), [orta(st.bearing_1), T('ui.tp.e.yatak')], [orta(st.bearing_2), T('ui.tp.e.yatak')], ...(say(st.turbine_disc_1) ? [[st.turbine_disc_1 + 4, T('ui.tp.e.turbin')]] : [])].sort((a, b) => a[0] - b[0]);
    let son = -1e9; const et = ad.map(([x, m]) => { const w = 7.2 * m.length, c = Math.max(X(x), son + 14 + w / 2, w / 2 + 2); if (c + w / 2 > W) return ''; son = c + w / 2; return `<path d="M${c.toFixed(1)} 20L${X(x).toFixed(1)} 32V${(cy - R * o).toFixed(1)}" fill="none" stroke="#8a939b"/><text x="${c.toFixed(1)}" y="15" text-anchor="middle">${esc(m)}</text>`; }).join('');
    const boy = [5, 10, 20, 50, 100, 200].filter(b => b * o <= W * .3).pop() || 5, ax = sx, ay = H - 12;
    s.innerHTML = `${et}<line x1="${(sx - 8).toFixed(1)}" x2="${(sx + (x1 - x0) * o + 8).toFixed(1)}" y1="${cy}" y2="${cy}" stroke="#8a939b" stroke-dasharray="12 4 2 4"/>${parca}<path d="M${ax} ${ay - 5}v5h${boy * o}v-5" fill="none" stroke="#c3c7cb"/><text x="${ax + boy * o + 8}" y="${ay}">${nf(boy)} mm</text><text x="${W - 4}" y="${ay}" text-anchor="end"><tspan fill="${DONEN}">■</tspan> ${esc(T('ui.tp.donen'))}  <tspan fill="${DURAN}">■</tspan> ${esc(T('ui.tp.duran'))}</text>`;
  };
  const oku = e => { const q = e.target.closest && e.target.closest('path[data-p]'), b = q && K.parts.find(z => z.id === q.dataset.p); $$('path[data-p]', s).forEach(z => z.setAttribute('stroke', z === q ? '#ffffff' : '#0c0e10')); if (b) kap.oku.innerHTML = okuma([[T('ui.tp.rol.' + b.role), malz(b.material)]]); else kap.oku.textContent = bos; };
  s.addEventListener('pointermove', oku); s.addEventListener('pointerleave', () => oku({ target: s })); kap.oku.textContent = bos; ciz(); const ro = new ResizeObserver(ciz); ro.observe(el); kap.birak(() => ro.disconnect());
}

/* ---------- devir çizgisi: kritik devir / çalışma devri ---------- */
function devirCiz(kap, y) {
  const L = YON.map(s => y.pumps[s]).filter(p => p.status === 'ok'); if (!L.length) return; kap.altBaslik(T('ui.tp.kritikBas')); const g = kap.graf(), s = document.createElementNS(NS, 'svg'); s.setAttribute('role', 'img'); s.setAttribute('aria-label', T('ui.tp.kritikBas')); s.style.cssText = 'display:block;width:100%;overflow:visible'; g.style.cssText = 'height:auto;margin-top:10px'; g.replaceChildren(s); const n0 = document.createElement('p'); n0.className = 'an-not'; n0.style.marginTop = '6px'; n0.textContent = T('ui.tp.kritikNot'); g.after(n0);
  const ciz = () => {
    const W = g.clientWidth; if (!W) return; const dar = W < 620, sol = dar ? 0 : 170, bas = dar ? 40 : 22, H = bas + L.length * (dar ? 74 : 58) + 22, enb = Math.max(1.5, ...L.map(p => Math.min(4, p.critical_speed.first_rpm / p.critical_speed.operating_rpm * 1.15))), X = r => sol + (W - sol - 16) * r / enb; s.setAttribute('viewBox', `0 0 ${W} ${H}`); s.style.height = H + 'px';
    const yaz = (x, yy, m, r = '#c3c7cb', a = 'middle', k = 400) => `<text x="${x.toFixed(1)}" y="${yy}" text-anchor="${a}" style="font:${k} 13px var(--metin)" fill="${r}">${esc(m)}</text>`, u = L[0].critical_speed.separation_required, b0 = X(1 / (1 + u)), b1 = X(1 / (1 - u));
    s.innerHTML = `<rect x="${b0.toFixed(1)}" y="${bas - 6}" width="${(b1 - b0).toFixed(1)}" height="${H - bas - 16}" fill="#dfe95f" opacity=".16"/>` + yaz((b0 + b1) / 2, 13, TF('ui.tp.yasakBant', { p: yz(u) }), '#dfe95f') + L.map((p, i) => {
      const c = p.critical_speed, yy = bas + i * (dar ? 74 : 58) + (dar ? 40 : 26), r = [c.first_rpm, c.second_rpm].map(v => v / c.operating_rpm), rk = r[0] < 1 / (1 - u) ? '#dfe95f' : '#ffffff';
      return (dar ? yaz(0, yy - 26, yon(p.side), '#ffffff', 'start', 550) : yaz(0, yy + 4, yon(p.side), '#ffffff', 'start', 550)) + `<line x1="${sol}" x2="${W - 16}" y1="${yy}" y2="${yy}" stroke="#5d666f"/>` + `<circle cx="${X(1).toFixed(1)}" cy="${yy}" r="5" fill="${DONEN}"/>` + yaz(X(1), yy + 19, `${nf(c.operating_rpm)} rpm`, DONEN) + r.map((q, j) => q > enb ? '' : `<path d="M${X(q).toFixed(1)} ${yy - 8}v16" stroke="${rk}" stroke-width="2.5"/>` + yaz(X(q), yy - 12, `${c.bound === 'upper' ? '≤ ' : ''}${nf(j ? c.second_rpm : c.first_rpm)}`, rk)).join('');
    }).join('') + yaz(X(1), H - 4, T('ui.tp.calisma'), DONEN);
  };
  ciz(); const ro = new ResizeObserver(ciz); ro.observe(g); kap.birak(() => ro.disconnect());
}

/* ---------- tablolar ---------- */
function tablo(kap, baslik, ust, satir, not = []) {
  const s = document.createElement('section'); s.className = 'an-g3t an-tp'; s.innerHTML = '<h3></h3><div class="an-tk"><table class="ceat"><thead><tr></tr></thead><tbody></tbody></table></div>'; $('h3', s).textContent = baslik;
  ust.forEach(m => { const h = document.createElement('th'); h.textContent = m; $('thead tr', s).append(h); });
  satir.forEach(r => { const t = document.createElement('tr'), h = Array.isArray(r) ? r : r.h; if (r.k) t.className = r.k; if (r.id) t.dataset.satir = r.id; h.forEach((v, i) => { const d = document.createElement('td'); d.textContent = v == null ? '–' : v; if (r.k && i === h.length - 1) d.className = 'g3-s'; t.append(d); }); $('tbody', s).append(t); });
  not.filter(Boolean).forEach(m => { const p = document.createElement('p'); p.className = 'an-not'; p.textContent = m; s.append(p); }); $('.an-ay', kap.kok).before(s); return s;
}
const iki = (y, f) => YON.map(s => { const p = y.pumps[s]; return p.status === 'ok' ? f(p) : '–'; });
const mm = (v, d = 1) => say(v) ? nf(v, d) + ' mm' : '–', aralik = (l, f) => Array.isArray(l) ? `${f(l[0])} – ${f(l[1])}` : '–';

function denetimTablo(kap, y) {
  const l = y.checks.slice().sort((a, b) => ((a.met !== false) - (b.met !== false)) || ((a.met === null) - (b.met === null)) || (SIRA.indexOf(a.id) - SIRA.indexOf(b.id)));
  tablo(kap, T('ui.tp.t.denetim'), ['denetim', 'parca', 'deger', 'sinir', 'sonuc'].map(k => T('ui.tp.b.' + k)), l.map(c => ({ id: c.id + (c.side ? '-' + c.side : ''), k: c.met === false ? 'g3-warning' : c.met ? 'g3-pass' : 'g3-not_evaluated', h: [T('ui.tp.c.' + c.id), kim(c) || '–', (c.id === 'critical_speed' && y.pumps[c.side].critical_speed.bound === 'upper' ? '≤ ' : '') + birimli(c.value, c), say(c.limit) ? `${T(['bearing_dn', 'line_stress', 'impeller_head'].includes(c.id) ? 'ui.tp.enCok' : 'ui.tp.enAz')} ${birimli(c.limit, c)}` : '–', c.met === false ? varsa(`ui.tp.cn.${c.id}${c.reason_code ? '.' + c.reason_code : ''}`, T('ui.tp.tutmuyor')) : c.met ? T('ui.tp.tutuyor') : varsa('ui.tp.neden.' + c.reason_code, T(c.id === 'pump_geometry' ? 'ui.tp.neden.pump_geometry' : 'ui.tp.neden.not_run'))] })), [T('ui.tp.denetimNot')]);
}
/* uçmuş en küçük çarkın halka boşluğu yalnız uyarıyla gelir: kural onun altına inince */
const enKucukHalka = y => { const w = YON.flatMap(s => y.pumps[s].warnings || []).find(q => q.code === 'warn.turbocad.wear_ring_clearance'); return w ? TF('ui.tp.k.halkaNot', { v: nf(w.params.published_min_um) }) : ''; };
function pompaTablo(kap, y) {
  const a = k => T('ui.tp.k.' + k), R = [
    ['devir', p => nf(p.speeds.engine_rpm) + ' rpm', a('devirNot')], ['devirTasarim', p => nf(p.speeds.design_rpm) + ' rpm', iki(y, p => Math.abs(p.speeds.design_rpm - p.speeds.engine_rpm) < .5 ? 1 : 0).every(v => v === 1 || v === '–') ? a('devirAyni') : a('devirFarkli')], ['devirUcmus', p => say(p.speeds.flight_practice_rpm) ? nf(p.speeds.flight_practice_rpm) + ' rpm' : '–', TF('ui.tp.k.devirUcmusNot', { l: iki(y, p => say(p.speeds.flight_practice_npsh_m) ? nf(p.speeds.flight_practice_npsh_m, 1) + ' m' : '–').join(' / ') })],
    ['kademe', p => nf(p.stage_count), ''], ['cark', p => mm(p.impeller.diameter_mm), a('carkNot')], ['goz', p => mm(p.impeller.eye_diameter_mm), ''], ['cikis', p => mm(p.impeller.exit_width_mm, 2), ''], ['uchiz', p => nf(p.impeller.tip_speed_m_s, 1) + ' m/s', ''],
    ['verim', p => yz(p.efficiency), TF('ui.tp.k.verimNot', { l: iki(y, p => p.efficiency_published.status === 'available' ? `${nf(100 * p.efficiency_published.minimum)}–${nf(100 * p.efficiency_published.maximum)}` : '–').join(' / ') })],
    ['npshVar', p => nf(p.npsh.available_m, 1) + ' m', a('npshVarNot')], ['npshGerek', p => nf(p.npsh.required_m, 1) + ' m', a('npshGerekNot')], ['npshInduser', p => say(p.npsh.inducer_critical_m) ? nf(p.npsh.inducer_critical_m, 1) + ' m' : '–', a('npshInduserNot')],
    ['kanatSay', p => nf(p.impeller.blade_count), ''], ['aciGiris', p => `${nf(p.impeller.angle_inlet_tip_deg, 1)}° / ${nf(p.impeller.angle_inlet_hub_deg, 1)}°`, a('aciGirisNot')], ['aciCikis', p => nf(p.impeller.angle_exit_deg, 1) + '°', ''], ['kanatKal', p => `${nf(p.impeller.thickness_inlet_mm, 2)} / ${nf(p.impeller.thickness_exit_mm, 2)} mm`, TF('ui.tp.k.kanatKalNot', { v: nf((y.pumps.fuel.impeller || y.pumps.ox.impeller || {}).thickness_castable_min_mm, 2) })],
    ['mil', p => `${nf(p.shaft.bearing_diameter_mm, 1)} / ${nf(p.shaft.pump_seat_diameter_mm, 1)} mm`, a('milNot')], ['kritik1', p => (p.critical_speed.bound === 'upper' ? '≤ ' : '') + nf(p.critical_speed.first_rpm) + ' rpm', a('kritik1Not')], ['kritik2', p => (p.critical_speed.bound === 'upper' ? '≤ ' : '') + nf(p.critical_speed.second_rpm) + ' rpm', ''],
    ['yatak', p => `${nf(p.bearing.bore_mm)} × ${nf(p.bearing.outer_diameter_mm)} × ${nf(p.bearing.width_mm)} mm`, a('yatakNot')], ['yatakAra', p => mm(p.shaft.bearing_span_mm, 0), ''], ['kece', p => nf(p.seals.shaft_seal_clearance_um) + ' µm', ''], ['sizinti', p => p.seals.leakage_status === 'ok' ? `${aralik(p.seals.leakage_kg_s, v => nf(v, 2))} kg/s` : '–', a('sizintiNot')], ['sizintiPay', p => p.seals.leakage_status === 'ok' ? yz(p.seals.leakage_fraction[0], 1) + ' – ' + yz(p.seals.leakage_fraction[1], 1) : '–', a('sizintiPayNot')], ['halka', p => nf(p.seals.wear_ring_clearance_um) + ' µm', enKucukHalka(y)],
    ['kutle', p => nf(p.mass.rotating_kg, 2) + ' kg', a('kutleNot')], ...(YON.some(s => y.pumps[s].status === 'ok' && y.pumps[s].mass.drawn.reason_code !== 'not_requested') ? [['kutleBirim', p => p.mass.drawn.status === 'ok' ? nf(p.mass.drawn.total_kg, 2) + ' kg' : T('ui.tp.neden.' + p.mass.drawn.reason_code, p.mass.drawn.reason_code), a('kutleBirimNot')]] : []), ['zarf', p => `${nf(p.envelope_mm.length)} × ${nf(p.envelope_mm.width)} × ${nf(p.envelope_mm.height)} mm`, a('zarfNot')]];
  tablo(kap, T('ui.tp.t.pompa'), [T('ui.tp.b.buyukluk'), yon('fuel'), yon('ox'), T('ui.tp.b.aciklama')], R.map(([k, f, n]) => ({ id: 'p-' + k, h: [a(k), ...iki(y, f), n] })), [say(y.engine_total_mass_kg) ? TF('ui.tp.toplamKutle', { v: nf(y.engine_total_mass_kg, 1) }) : '', ...YON.filter(s => y.pumps[s].status !== 'ok').map(s => TF('ui.tp.pompaYok', { ad: yon(s), neden: SRV(y.pumps[s].basis), alan: y.pumps[s].fields.join(', ') }))]);
}
function turbinTablo(kap, y) {
  const t = y.turbine, a = k => T('ui.tp.n.' + k); if (t.status !== 'ok') { tablo(kap, T('ui.tp.t.turbin'), [T('ui.tp.b.buyukluk'), T('ui.tp.b.deger')], [], [TF('ui.tp.turbinYok', { alan: (t.fields || []).join(', ') || '–' })]); return; }
  const m = t.engine || {}, r = v => say(v) ? v : null, R = [['tip', T('ui.tp.mimari.' + t.architecture, t.architecture), m.arrangement ? varsa('ui.tp.mimari.' + m.arrangement, m.arrangement) : null, a('tipNot')], ['kademe', nf(t.stage_count), r(m.stage_count) && nf(m.stage_count), TF('ui.tp.n.kademeNot', { n: nf(t.rotor_row_count) })], ['devir', nf(t.speeds.design_rpm) + ' rpm', r(t.speeds.engine_rpm) && nf(t.speeds.engine_rpm) + ' rpm', Math.abs(t.speeds.design_rpm - t.speeds.engine_rpm) < .5 ? T('ui.tp.k.devirAyni') : a('devirFarkli')], ['hiz', nf(t.pitch_speed_m_s) + ' m/s', r(m.pitch_speed_m_s) && nf(m.pitch_speed_m_s) + ' m/s', ''], ['cap', mm(t.mean_diameter_mm), r(m.mean_diameter_mm) && mm(m.mean_diameter_mm), say(m.mean_diameter_mm) ? '' : a('capNot')],
    ['guc', nf(t.power.available_kw, 1) + ' kW', nf(t.power.required_kw, 1) + ' kW', TF('ui.tp.n.gucNot', { v: nf(t.power.mass_flow_for_required_kg_s, 3), m: nf(t.mass_flow_kg_s, 3) })], ['verim', yz(t.efficiency), r(m.efficiency) && yz(m.efficiency), a('verimNot')], ['gaz', `${nf(t.inlet_temperature_k)} K, ${nf(t.inlet_pressure_bar, 1)} bar`, a('ayni'), TF('ui.tp.n.gazNot', { v: nf(t.pressure_ratio, 1) })], ['nozul', `${nf(t.nozzle.count)} × ${nf(t.nozzle.throat_diameter_mm, 2)} mm`, null, TF('ui.tp.n.nozulNot', { p: nf(100 * t.admission_fraction) })], ['kanat', t.rows.filter(q => q.kind === 'rotor').map(q => `${nf(q.count)} × ${nf(q.height_mm, 1)} mm`).join(', '), null, a('kanatNot')],
    ...t.discs.map(d => ['disk', nf(d.hoop_max_mpa) + ' MPa', null, TF('ui.tp.n.diskNot', { v: nf(d.yield_speed_ratio, 2), s: nf(d.yield_speed_ratio_min, 2) }), d.row])];
  tablo(kap, T('ui.tp.t.turbin'), ['buyukluk', 'tasarim', 'motor', 'aciklama'].map(k => T('ui.tp.b.' + k)), R.map(([k, v, e, n, q]) => ({ id: 't-' + k + (q || ''), h: [q ? TF('ui.tp.n.disk', { n: q }) : a(k), v, e || '–', n] })), [a('fark')]);
}
function hatTablo(kap, y) {
  const r = y.lines.route, tam = r.status === 'ok', enk = (s, f, c) => { const v = r.runs.filter(q => q.side === s).map(f).filter(say); return v.length ? c(...v) : null; };
  const not = tam ? TF('ui.tp.hatTam', { g: nf(r.load_factor_g, 1), a: nf(r.gimbal_range_deg, 1) }) : r.reason_code === 'input_required' ? TF('ui.tp.hatGirdi', { l: r.fields.map(girdiAdi).join(', ') }) : r.reason_code === 'bellows_angle' ? (say(r.largest_angle_deg) ? TF('ui.tp.hatAci', { a: nf(y.mount.gimbal_range, 1), m: nf(r.largest_angle_deg, 1) }) : T('ui.tp.hatAciYok')) : TF('ui.tp.hatKurulamadi', { neden: SRV(r.basis) });
  tablo(kap, T('ui.tp.t.hat'), ['hat', 'adet', 'cap', 'cidar', 'hiz', 'dusum', 'suzgec', 'cevre', 'yuk', 'izin', 'frekans'].map(k => T('ui.tp.h.' + k)), y.lines.rows.map(q => ({ id: 'h-' + q.side, h: q.status !== 'ok' ? [hatAd(q.side), nf(q.count), mm(q.bore_mm, 0), '–', nf(q.velocity_m_s, 1) + ' m/s', nf(q.drop_bar, 2) + ' bar', nf(q.filter_drop_bar, 2) + ' bar', '–', '–', '–', '–'] : [hatAd(q.side), nf(q.count), mm(q.bore_mm, 0), mm(q.wall_mm, 2), nf(q.velocity_m_s, 1) + ' m/s', nf(q.drop_bar, 2) + ' bar', nf(q.filter_drop_bar, 2) + ' bar', nf(q.hoop_mpa) + ' MPa', tam ? nf(enk(q.side, z => z.sustained_mpa, Math.max)) + ' MPa' : '–', nf(q.allowable_mpa) + ' MPa', tam ? nf(enk(q.side, z => (z.first_modes_hz || [])[0], Math.min)) + ' Hz' : '–'] })), [not, T('ui.tp.hatNot')]);
}

export default {
  id: 'turbopompa', uc: () => UC, uygun: engel, etiket: () => T('ui.tp.etiket'),
  alanlar(k) { const g = k.govde || {}, kol = parseFloat(g.gimbal_actuator_arm), aci = parseFloat(g.gimbal_range); return [{ id: 'gimbal_range', ad: girdiAdi('gimbal_range'), birim: '±°', deger: isFinite(aci) ? String(aci) : '' }, { id: 'gimbal_actuator_arm_mm', ad: girdiAdi('gimbal_actuator_arm_mm'), birim: 'mm', deger: isFinite(kol) ? String(kol * 1000) : '' }, { id: 'gimbal_material', ad: girdiAdi('gimbal_material'), sec: [['', T('ui.tp.secilmedi')], ['inconel_718', 'Inconel 718'], ['steel_4340', T('ui.tp.celik4340')]], deger: '' }, { id: 'line_load_factor_g', ad: girdiAdi('line_load_factor_g'), birim: 'g', deger: '' }, { id: 'tart', ad: T('ui.tp.g.tart'), sec: [['', T('ui.tp.tartma')], ['katidan', T('ui.tp.tart')]], deger: '' }]; },
  govde(k, v) { return { motor_type: k.tur, motor_data: k.sonuc, source_identity: kimlik(k), mount: Object.fromEntries(YOL_GIRDI.filter(a => say(v[a]) || (typeof v[a] === 'string' && v[a])).map(a => [a, v[a]])) }; },
  async kos(k, v, h) {
    h.adim(T('ui.cs.adim')); const sm = await semaGetir(k.sonuc, h.sinyal), sema = sm.ok ? sm.y : null, yok = tasarimsiz(k); if (yok) return { yok, sema, motor: k, source_identity: kimlik(k), pumps: {}, checks: [], turbine: {}, lines: { rows: [], route: {} } };
    const g = this.govde(k, v), tam = YOL_GIRDI.every(a => a in g.mount) || v.tart === 'katidan'; if (v.tart === 'katidan') g.weigh_solids = true; h.adim(T('ui.tp.adim'));
    const r = tam ? await isYurut(UC + '/jobs', JSON.stringify(g), h) : await gonder(UC, g, h.sinyal); if (!r.ok) throw new Error(ret(r.y, r.kod)); return Object.defineProperty(Object.assign(r.y, { motor: k }), 'sema', { value: sema });   /* şema ayrı uçtan: kart yanıtının alanı değildir */
  },
  hukum(y) { if (y.yok) return { ton: 'bilgi', metin: T('ui.cs.hukum') }; const n = tutmayan(y).length, kr = kurulamayan(y); if (kr.length) return { ton: 'uyari', metin: TF('ui.tp.hukumKurulamadi', { ad: T(kr.length > 1 ? 'ui.tp.ikiPompa' : 'ui.tp.birPompa.' + kr[0]), n: nf(n) }) }; return n ? { ton: 'uyari', metin: TF(n === 1 ? 'ui.tp.hukum1' : 'ui.tp.hukum', { n: nf(n) }) } : { ton: 'bilgi', metin: T('ui.tp.hukumTamam') }; },
  alt(y) { if (y.yok) return T('ui.tp.ret.' + y.yok); const l = tutmayan(y).sort((a, b) => SIRA.indexOf(a.id) - SIRA.indexOf(b.id))[0], b = bilinmeyen(y).length, u = y.turbine; return [!l ? '' : l.id === 'turbine_power' ? TF('ui.tp.altTurbin', { a: nf(u.power.required_kw, 1), b: nf(u.power.available_kw, 1) }) : TF('ui.tp.altIlk', { ad: T('ui.tp.c.' + l.id), k: kim(l) }), TF('ui.tp.altBilinmeyen', { n: nf(b) })].filter(Boolean).join(' '); },
  ozet: () => '',
  sayilar(y) {
    const p = y.pumps[S.pompa]; if (!p || p.status !== 'ok') return []; const c = p.critical_speed;
    return [{ ad: T('ui.tp.k.devirTasarim'), v: nf(p.speeds.design_rpm), b: 'rpm', dar: true, alt: TF('ui.tp.kademeAlt', { n: nf(p.stage_count), p: nf(p.power_kw, 1) }) }, { ad: T('ui.tp.k.cark'), v: nf(p.impeller.diameter_mm, 1), b: 'mm', dar: true, alt: TF('ui.tp.verimAlt', { v: nf(100 * p.efficiency) }) }, { ad: T('ui.tp.k.kritik1'), v: (c.bound === 'upper' ? '≤ ' : '') + nf(c.first_rpm), b: 'rpm', dar: true, alt: T(c.bound === 'upper' ? 'ui.tp.disliHaric' : 'ui.tp.v.' + c.verdict) }, { ad: T('ui.tp.k.npshVar'), v: nf(p.npsh.available_m, 1), b: 'm', dar: true, alt: TF('ui.tp.npshAlt', { v: nf(p.npsh.required_m, 1) }) }];
  },
  ciz(kap, y) {
    const e = bagla(y.source_identity, y.motor); if (e) { kap.neden(e); return; }
    if (y.yok) { $('.an-ana', kap.kok).hidden = true; $('.an-ay', kap.kok).hidden = true; semaBolum(kap, y); return; }
    if (y.pumps[S.pompa].status !== 'ok') S.pompa = YON.find(s => y.pumps[s].status === 'ok') || S.pompa; kap.ust.innerHTML = hap(Object.fromEntries(YON.map(s => [s, T('ui.tp.hap.' + s)])), S.pompa, T('ui.tp.pompaSec'));
    const koy = () => { const p = y.pumps[S.pompa]; kap.sayilar(); if (p.status === 'ok') kesitCiz(kap, p); else { kap.sahne.replaceChildren(); kap.oku.textContent = TF('ui.tp.pompaYok', { ad: yon(S.pompa), neden: SRV(p.basis), alan: p.fields.join(', ') }); } }; koy(); hapBagla($('.hap', kap.ust), s => { S.pompa = s; koy(); }); kap.not(T('ui.tp.kesitNot'));
    devirCiz(kap, y); semaBolum(kap, y); denetimTablo(kap, y); pompaTablo(kap, y); turbinTablo(kap, y); hatTablo(kap, y);
  },
  ayrinti(y, ek) {
    if (y.yok) return;
    const P = YON.map(s => y.pumps[s]).filter(p => p.status === 'ok'), r = y.lines.route;
    /* iki pompada aynı malzeme tek satırdır; motorun vermediği "tipik değer" yazar */
    ek.tablo(T('ui.tp.t.malzeme'), ['parca', 'malzeme', 'kaynak'].map(k => T('ui.tp.b.' + k)), [...new Set(P.flatMap(p => p.materials.map(m => m.role)))].flatMap(q => { const m = P.map(p => [p.side, p.materials.find(z => z.role === q)]).filter(z => z[1]), tek = m.every(z => z[1].material === m[0][1].material); return (tek ? m.slice(0, 1) : m).map(([s, z]) => [T('ui.tp.m.' + q) + (tek ? '' : `, ${yon(s)}`), malz(z.material), T(z.origin === 'typical' ? 'ui.tp.tipik' : z.substituted ? 'ui.tp.degisti' : 'ui.tp.motordan')]); }));
    if (r.status === 'ok') { ek.tablo(T('ui.tp.t.kosu'), ['hat', 'bolum', 'boy', 'boru', 'yuk', 'emniyet', 'frekans'].map(k => T('ui.tp.h.' + k)), r.runs.map(q => [`${hatAd(q.side)} ${q.line.split('-')[1]}`, T('ui.tp.bolum.' + q.body), mm(q.length_mm, 0), nf(q.pipe_only_mpa) + ' MPa', say(q.sustained_mpa) ? nf(q.sustained_mpa) + ' MPa' : '–', say(q.safety_factor) ? nf(q.safety_factor, 2) : '–', q.first_modes_hz ? q.first_modes_hz.map(f => nf(f)).join(', ') + ' Hz' : T('ui.tp.halkaFrekans')])); ek.tablo(T('ui.tp.t.butce'), ['hat', 'boy', 'butceBoy', 'dusumCizilen', 'dusum'].map(k => T('ui.tp.h.' + k)), r.budget.map(q => [`${hatAd(q.side)} ${q.line.split('-')[1]}`, mm(q.drawn_length_mm, 0), mm(q.budget_length_mm, 0), nf(q.drawn_drop_bar, 2) + ' bar', nf(q.budget_drop_bar, 2) + ' bar'])); }
    ek.metinler(T('ui.tp.t.uyari'), P.flatMap(p => [...p.warnings.filter(w => w.code !== 'warn.turbocad.bearing_span' || Math.abs(w.params.drawn_mm - w.params.design_mm) > .05).map(w => `${yon(p.side)}: ${uyari(w)}`), ...p.impeller.findings.map(f => `${yon(p.side)}: ${varsa(`ui.tp.f.${f.field}.${f.status}`, SRV(f.message))}`)]).concat((y.turbine.findings || []).map(f => `${T('ui.tp.t.turbin')}: ${varsa(`ui.tp.f.${f.field}.${f.status}`, SRV(f.message))}`)));
    ek.metinler(T('ui.tp.t.modelsiz'), [...P.flatMap(p => p.not_modelled.map(n => `${yon(p.side)}: ${varsa('ui.tp.nm.' + n.id, SRV(n.reason))}`)), ...['akis', 'dinamik', 'eksenel', 'govde'].map(k => T('ui.tp.nm.' + k))]);
    ek.metinler(T('ui.tp.t.kaynak'), ['NASA SP-8107 (1974)', 'NASA SP-8109 (1973)', 'NASA SP-8110 (1974)', 'NASA SP-8052 (1971)', 'NASA SP-8048 (1971)', 'NASA SP-8121 (1978)', 'NASA SP-125 (1967)', 'NASA SP-8123 (1977)', T('ui.tp.kaynakB313'), T('ui.tp.kaynakYatak')]);
  }
};

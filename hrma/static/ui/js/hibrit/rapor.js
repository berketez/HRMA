/* Tasarım raporu, çalışma noktası göstergeleri ve bileşen × analiz tablosu. */
import { $, $$, T, TF, SRV, nf, say, esc } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { esnek, cubuklar, RENK } from './cizimler.js';
import { sayi, secenekAdi } from './veri.js';
import { betikler, oge, tablo, satirlar, dugme, n } from './ek.js';

/* ---------- tasarım raporu: metnini eski sayfanın işlevi yazar (app.js
   displayDesignReport, displayMotorTable); burada satırlar okunup textContent
   ile yeniden dizilir ---------- */
const tipAdi = v => /^(showerhead|pintle|swirl|impingement|coaxial)$/i.test(v) ? secenekAdi('injector_type', v.toLowerCase()) : v;
function eskiRapor(m) {
  const k = oge('div'); k.hidden = true; k.innerHTML = '<div id="designReport"></div><table id="motor_table"><tbody></tbody></table>'; document.body.append(k);
  try { window.displayMotorTable(m.m); window.displayDesignReport(m.m, m.y.injector || { type: '' }); const h = e => e.textContent.replace(/\s+/g, ' ').trim(), tb = $$('#motor_table tbody tr', k).map(r => [...r.cells].map(h)); return { motor: tb.map(([a, v, u]) => [a, u && u !== '-' ? v + ' ' + u : v]), bolum: $$('.report-section', k).map(b => { const s = $$('tbody tr,table tr', b).filter((x, i, l) => l.indexOf(x) === i && x.cells.length > 1).map(r => [...r.cells].map(h)); return { bas: h($('h6', b) || oge('i')), satir: s.map(r => [r[0], tipAdi(r.slice(1).join(' '))]), not: $$('p,.help-text,small.report-note', b).map(h).filter(Boolean) }; }).filter(b => b.satir.length || b.not.length) }; } finally { k.remove(); }
}
export function rapor(kap, m, B) {
  const r = eskiRapor(m), ad = B.motorAdi(), g = oge('div', 'rap'), ds = m.y.design_summary || m.m.design_summary || {}, bol = [{ bas: T('ui.h.rp.motor'), satir: r.motor, not: [] }, ...r.bolum]; B.hukum('bilgi', TF('ui.h.rp.hukum', { ad }), typeof ds.recommendation === 'string' ? SRV(ds.recommendation) : '');
  const metin = () => [ad, ...bol.flatMap(b => ['', b.bas, ...b.satir.map(a => `  ${a[0]}: ${a[1]}`), ...b.not.map(x => '  ' + x)])].join('\n'), a = oge('div', 'eson'), s = oge('span', 'edurum'); s.setAttribute('role', 'status');
  a.append(dugme(T('ui.h.rp.kopyala'), async () => { try { await navigator.clipboard.writeText(metin()); s.textContent = T('ui.h.rp.kopyalandi'); } catch (e) { s.className = 'edurum hata'; s.textContent = String(e.message || e); } }), dugme(T('ui.h.rp.metin'), () => window.triggerBlobDownload(new Blob([metin()], { type: 'text/plain;charset=utf-8' }), `${ad}_design_report.txt`)), s); kap.append(a);
  bol.forEach((b, i) => { const q = oge('section', 'rapb'); if (!i) q.dataset.motorTablosu = ''; q.append(oge('h3', '', b.bas)); if (b.satir.length) q.append(satirlar(b.satir)); b.not.forEach(x => q.append(oge('p', 'acikla', x))); g.append(q); }); kap.append(g);
}

/* ---------- çalışma noktası: tasarım değeri + yanma boyunca aralık ---------- */
const gosterge = (el, o) => esnek(el, 74, w => { const en = Math.max(o.v, ...(o.seri || []).filter(say), ...(o.ref ? [o.ref[0]] : [])) * 1.08, X = v => 2 + v / en * (w - 4), l = (o.seri || []).filter(say), a = Math.min(...l), b = Math.max(...l), y = 26; let s = `<rect x="2" y="${y}" width="${w - 4}" height="10" rx="5" fill="rgba(222,238,244,.1)"/>`; if (l.length) s += `<rect data-aralik x="${X(a).toFixed(1)}" y="${y}" width="${Math.max(2, X(b) - X(a)).toFixed(1)}" height="10" rx="5" fill="${RENK.sicak}" opacity=".5"/>`; if (o.ref) s += `<path d="M${X(o.ref[0]).toFixed(1)} ${y - 6}v22" stroke="${RENK.sinir}" stroke-width="2" stroke-dasharray="4 3"/>`; s += `<circle data-nokta cx="${X(o.v).toFixed(1)}" cy="${y + 5}" r="7" fill="#eef3f5" stroke="#08090b" stroke-width="2"/>`; const t = l.length ? TF('ui.h.cn.aralik', { a: nf(l[0], o.d), b: nf(l[l.length - 1], o.d) }) : T('ui.h.cn.sabit'); return s + `<text class="ad" x="2" y="${y + 32}">${esc(t)}</text>${o.ref ? `<text class="ad" x="${w - 2}" y="${y + 32}" text-anchor="end">${esc(o.ref[1])}</text>` : ''}`; });
const figur = (m, ad, iz) => { try { const p = JSON.parse(m.y.plots[ad]); return p.data.find(t => t.name === iz) || null; } catch (e) { return null; } };
export function calismaNoktasi(kap, m, B) {
  const Z = m.Z || {}, y = m.m, sayisal = k => Array.isArray(Z[k]) ? Z[k] : null, deb = sayisal('ox') && sayisal('fu') ? Z.ox.map((v, i) => say(v) && say(Z.fu[i]) ? v + Z.fu[i] : null) : sayisal('debi'), eiyi = sayi(y, 'optimum_of_ratio'), pt = sayi(y, 'injector_design.feed_pressure_bar');
  const l = [['ui.itki', m.itki, 0, 'N', sayisal('F')], ['ui.odaBasinci', m.pc, 1, 'bar', sayisal('pc'), pt ? [pt, TF('ui.h.cn.besleme', { v: nf(pt, 1) })] : null], ['ui.k.debi', m.debi, 3, 'kg/s', deb], ['ui.h.d.alevT', m.tc, 0, 'K', null], ['ui.karisim', m.of, 2, '', sayisal('of'), eiyi ? [eiyi, TF('ui.h.cn.enIyi', { v: nf(eiyi, 2) })] : null], ['ui.k.isp', m.isp, 1, 's', sayisal('isp')]].filter(a => say(a[1]));
  B.hukum('bilgi', TF('ui.h.cn.hukum', { p: nf(m.pc, 1), f: nf(m.itki / 1000, 2), o: nf(m.of, 2) }), T('ui.h.cn.alt')); const g = oge('div', 'gosk'), cizim = []; kap.append(g);
  l.forEach(([ad, v, d, b, seri, ref]) => { const k = oge('figure', 'gos'), c = oge('figcaption'), q = oge('div'); c.append(oge('span', '', T(ad)), oge('b', '', nf(v, d) + (b ? ' ' + b : ''))); q.dataset.ad = T(ad); k.append(c, q); g.append(k); cizim.push(() => gosterge(q, { v, d, seri, ref })); }); cizim.forEach(f => f()); /* genişlik, ızgara tamamlanınca okunur */
  const q = oge('div', 'coklu'), cb = (ad, l2, birim, d) => { if (l2.length < 2) return; const f = B.sekil(q, T(ad)); cubuklar($('.gr1', f), l2, { birim, d, adGen: 150 }); }; kap.append(q); /* eski panonun çubukları: debi ve basınç */
  cb('ui.h.cn.debiler', [['ui.h.cn.toplam', m.debi, RENK.ay], ['ui.ha.oxidizer_type', m.oks, RENK.soguk], ['ui.ha.fuel_type', m.yak, RENK.sicak]].filter(a => say(a[1])).map(a => [T(a[0]), a[1], a[2]]), 'kg/s', 3); cb('ui.h.cn.basinclar', [['ui.h.d.besleP', pt, RENK.soguk], ['ui.odaBasinci', m.pc, RENK.sicak], ['ui.h.d.enjDp', sayi(y, 'injector_design.injection_pressure_drop_bar'), RENK.ay]].filter(a => say(a[1])).map(a => [T(a[0]), a[1], a[2]]), 'bar', 1);
}
/* Isp ⟷ O/F: yanıtın denge taraması (create_combustion_analysis_plots) */
export const ispOf = m => { const t = figur(m, 'combustion_analysis', 'Isp vs O/F'), b = figur(m, 'combustion_analysis', 'This run (solver)'); return t && Array.isArray(t.x) && t.x.length > 2 && t.y.every(say) ? { x: t.x, y: t.y, bu: b && say(b.x[0]) && say(b.y[0]) ? [b.x[0], b.y[0]] : null } : null; };

/* ---------- bileşen × analiz: matrisin satırları analysis_center.js'in kendi
   tablosundan; hibritte olmayan satır da nedeniyle durur ---------- */
const YER = { 'chamber_nozzle_wall.structural': [['cidar'], '/yeni/analiz#yapisal'], 'chamber_nozzle_wall.thermal': [['isil', 'bogaz'], '/yeni/analiz#isil'], 'nozzle_flow.cfd': [['nozul'], '/yeni/analiz#cfd'], 'feed_structure.module_cards': [['tank', 'civata', 'besleme'], '', 'vessel'], 'chamber_acoustics.acoustic_modes': [['akustik'], ''], 'chamber_acoustics.combustion_stability': [['akustik'], '', 'stability'] };
export async function matris(kap, m, B) {
  await betikler(['/static/js/analysis_center.js']); const A = window.AnalysisCenter, M = A._matrix, C = A._components, acik = M.filter(x => x.motorTypes.includes('hybrid')).length; B.hukum('bilgi', TF('ui.h.mt.hukum', { n: acik, t: M.length }), T('ui.h.mt.alt')); const t = oge('table', 'ceat btab mtr'), b = oge('tbody'), h = oge('thead'), hr = oge('tr'); hr.append(...['bilesen', 'analiz', 'sonuc', 'git'].map(k => oge('th', '', T('ui.h.mt.' + k)))); h.append(hr);
  const bag = (ad, f) => { const x = oge('button', 'bag', ad); x.type = 'button'; x.onclick = f; return x; };
  C.forEach(c => M.filter(x => x.componentId === c.id).forEach(x => { const r = oge('tr'), id = x.componentId + '.' + x.analysisId, y = YER[id], u = x.motorTypes.includes('hybrid'), s = oge('td'), g = oge('td'); r.dataset.satir = id; r.append(oge('td', '', T(c.titleKey, c.title)), oge('td', '', T(x.titleKey, x.title)));
    if (!u || !y) s.textContent = T('ui.h.mt.katida'); else y[0].forEach(k => { const q = B.b.get(k); if (!q) return; const p = oge('p'); p.append(bag(T('ui.hb.' + k), () => B.sec(k)), oge('span', '', ' ' + (q.durum === 'yok' ? T('ui.h.yokKisa') : q.hukum))); p.dataset.durum = q.durum; s.append(p); });
    if (u && y) { if (y[1]) { const a = oge('a', 'bag', T('ui.h.mt.kos')); a.href = y[1]; g.append(a); } if (y[2]) g.append(bag(T('ui.h.mt.elle'), () => { B.guvPanel = y[2]; B.sec('guverte'); })); } r.append(s, g); b.append(r); })); t.append(h, b); const k = oge('div', 'tkay'); k.append(t); kap.append(k);
}
/* irtifa profili kipinin tablosu (motor.altitude_profile_performance) */
export function irtifaProfili(kap, m, B) {
  const p = m.m.altitude_profile_performance, l = Array.isArray(p.rows) ? p.rows : []; if (p.status !== 'computed' || !l.length) { B.hukum('yok', T('ui.h.ip.yok'), T(p.reason === 'design_point_flow_separated' ? 'app.altprof.reasonDesignSeparated' : 'app.altprof.reasonMissing', '')); return; }
  const v = l.filter(r => say(r.thrust_n)); B.hukum(l.some(r => r.flow_separation_predicted) ? 'uyari' : 'tamam', TF('ui.h.ip.hukum', { n: nf(l.length), a: nf(l[0].altitude_m), b: nf(l[l.length - 1].altitude_m) }), l.some(r => r.flow_separation_predicted) ? TF('ui.h.ip.ayrilma', { n: nf(l.filter(r => r.flow_separation_predicted).length) }) : '');
  if (v.length > 1) { const q = oge('div', 'coklu'); kap.append(q); [['thrust_n', 'ui.s.itkiN', '#ffa63d', 0, 'N'], ['isp_s', 'ui.s.isp', '#eef3f5', 1, 's']].forEach(([k, ad, r, d, b]) => { const f = B.sekil(q, ''), x = l.map(a => a.altitude_m / 1000), y = l.map(a => say(a[k]) ? a[k] : null); grafik($('.gr1', f), { x, y, xl: T('ui.s.irtifa'), yl: T(ad), h: 240, renk: r, okuEl: $('.oku', f), oku: i => `${nf(x[i], 1)} <span>km</span>  ${nf(y[i], d)} <span>${b}</span>` }); }); }
  const vk = p.vacuum || {}; kap.append(tablo([T('ui.ha.single_altitude'), T('ui.ha.single_pressure'), T('ui.itki'), 'Isp'], [...l.map(r => [nf(r.altitude_m) + ' m', nf(r.ambient_pressure_bar, 4) + ' bar', r.flow_separation_predicted ? T('ui.h.ip.ayrildi') : n(r.thrust_n, 1, 'N') || '–', n(r.isp_s, 1, 's') || '–']), ...(say(vk.thrust_n) ? [[T('app.altprof.vacuum', 'Vacuum'), nf(0, 4) + ' bar', n(vk.thrust_n, 1, 'N'), n(vk.isp_s, 1, 's') || '–']] : [])], 'dar'));
}

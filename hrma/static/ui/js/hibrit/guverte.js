/* Elle hesaplar: eski Analiz Güvertesi'nin hibritte açık panelleri. Alanlar,
   istek gövdesi ve sonuç çizimi panellerin kendi kayıtlarıdır
   (static/js/analysis_dock.js + panels/*); burada yalnız liste ve biçem var
   (hibrit.css .guv). Belirsizlik ve CFD, Analizler ekranındadır. */
import { $, $$, T } from '../cekirdek.js';
import { betikler, oge } from './ek.js';
const J = '/static/js/', PANEL = ['vessel', 'joint', 'feed', 'protection', 'flow', 'structural', 'thermal', 'safety', 'performance', 'stability', 'comparative', 'validation', 'correlation'];
let depo = null, kuruldu = null, sonY = null;
export const kurulu = () => kuruldu;
async function hazirla() {
  await betikler(['/static/vendor/plotly-1.58.5.min.js', J + 'plotly_dark.js', J + 'fea_panel.js', J + 'field_help.js', J + 'materials_catalog.js', ...PANEL.map(p => `${J}panels/${p}_panel.js`)]); depo = oge('div'); depo.id = 'guvDepo'; depo.hidden = true; const c = oge('div'); c.id = 'guvCapa'; depo.append(c); document.body.append(depo);
  window.AnalysisDock.init({ anchorId: 'guvCapa', motorType: 'hybrid', resultsProvider: () => window.currentResults }); window.AnalysisDock.setLayout('grid'); const dille = () => { window.I18N.apply(depo); $$('#analysisDock select').forEach(e => { if (e.selectedOptions[0]) e.title = e.selectedOptions[0].textContent; }); }; dille(); new MutationObserver(l => { if (l.some(m => m.target.tagName === 'SELECT')) { const k = $('#analysisDock'); window.I18N.apply(k); dille(); } }).observe($('#analysisDock'), { childList: true, subtree: true });   /* sonradan gelen seçici satırları (malzeme) ekranın diline */
}
export async function kur(kap, m, B) {
  B.hukum('bilgi', T('ui.h.gv.bas'), T('ui.h.gv.alt')); const s = oge('p', 'acikla', T('ui.h.gv.yukleniyor')); kap.append(s); try { await (kuruldu = kuruldu || hazirla()); } catch (e) { kuruldu = null; s.textContent = String(e.message || e); return; } s.remove(); if (!kap.isConnected) return;
  const dock = $('#analysisDock'), sira = e => { const i = PANEL.indexOf(e.id.slice(7).replace(/^feed.*/, 'feed')); return i < 0 ? 99 : i; }, sec = $$('[id^=ad_sec_]', dock).sort((a, b) => sira(a) - sira(b)), g = oge('div', 'guv'), l = oge('nav', 'guvl'); l.setAttribute('aria-label', T('ui.h.gv.liste')); if (sonY !== m.y) { sonY = m.y; window.AnalysisDock.refreshSuggestions(); }
  const ad = e => { const k = 'ui.h.gv.p.' + e.id.slice(7); return window.I18N.has(k) ? T(k) : $('h3', e).textContent.trim(); }, goster = id => { B.guvPanel = id; sec.forEach(e => { e.hidden = e.id !== 'ad_sec_' + id; }); $$('button', l).forEach(b => b.toggleAttribute('aria-current', b.dataset.guv === id)); $$('.js-plotly-plot', dock).forEach(p => { if (p.offsetParent && window.Plotly) { try { const r = window.Plotly.Plots.resize(p); if (r && r.catch) r.catch(() => {}); } catch (e) { /* bölme henüz ölçülemiyor */ } } }); };
  sec.forEach(e => { const b = oge('button', '', ad(e)); b.type = 'button'; b.dataset.guv = e.id.slice(7); b.onclick = () => goster(b.dataset.guv); l.append(b); }); g.append(l, dock); kap.append(g); goster(sec.some(e => e.id === 'ad_sec_' + B.guvPanel) ? B.guvPanel : sec[0].id.slice(7)); return () => depo.append(dock);
}
/* hesap yenilenince panel önerileri tazelenir (açık değilse sonraki açılışta) */
export function tazele(y) { if (kuruldu && $('#analysisDock')) { sonY = y; window.AnalysisDock.refreshSuggestions(); } }

/* Yakıt gerilemesi (/api/regression-analysis): eski sayfanın kendi isteği ve
   kendi dışa aktarımı (performRegressionAnalysis, exportRegressionData);
   burada yalnız sonucun yerleşimi var. */
import { $, T, TF, SRV, nf, say } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { kos, sayilar, satirlar, tablo, dugme, oge, n } from './ek.js';
const SON = new WeakMap();
/* eski işlev bitince dışa aktarma düğmelerini açar; yanıt gelirken bölüm
   değiştiyse düğmeler sayfada yoktur ve işlev hataya düşerdi: yerlerine o an
   için görünmeyen düğme konur */
const yedek = () => ['exportRegressionBtn', 'exportRegressionCsvBtn'].forEach(i => { if (document.getElementById(i)) return; const b = oge('button'); b.id = i; b.hidden = true; document.body.append(b); setTimeout(() => b.remove(), 0); });
/* eski işlev sonucu olayla, hatayı ileti olarak verir; ikisi tek söze bağlanır */
const calis = () => new Promise((ok, no) => { const bit = () => { document.removeEventListener('hibrit:gerileme', tamam); document.removeEventListener('hibrit:ileti', ileti, true); }, tamam = e => { bit(); yedek(); ok(e.detail); }, ileti = e => { e.stopImmediatePropagation(); if (e.detail.tur !== 'error') return; bit(); no(new Error(e.detail.metin)); }; document.addEventListener('hibrit:gerileme', tamam); document.addEventListener('hibrit:ileti', ileti, true); window.performRegressionAnalysis(); });
export function kur(kap, m, B) {
  /* bu çözüm daire port yürütür; port düzeni olan motorda çap hidrolik çaptır, sayı yanlış olurdu */
  if (((m.m || {}).grain_design || {}).grain_type === 'port_layout') { B.hukum('yok', T('ui.h.rg.duzen'), T('ui.h.rg.duzenAlt')); return; }
  const a = oge('div', 'eson'), s = oge('span', 'edurum'), d = dugme(T('ui.h.rg.yenile'), () => kosu()), xl = dugme(T('ui.h.ek.excel'), () => { window.regressionResults = SON.get(m.y); window.exportRegressionData('xlsx'); }), cs = dugme(T('ui.h.ek.csv'), () => { window.regressionResults = SON.get(m.y); window.exportRegressionData('csv'); }), c = oge('div', 'esonuc'); s.setAttribute('role', 'status'); xl.id = 'exportRegressionBtn'; cs.id = 'exportRegressionCsvBtn'; xl.disabled = cs.disabled = !SON.has(m.y); a.append(d, xl, cs, s); kap.append(a, c);
  const kosu = () => kos(d, s, async () => { const y = await calis(); if (window.currentResults !== m.y) throw new Error(T('ui.h.ek.motorDegisti')); SON.set(m.y, y); xl.disabled = cs.disabled = false; ciz(c, y, B); });
  if (SON.has(m.y)) ciz(c, SON.get(m.y), B); else { B.hukum('bilgi', T('ui.h.rg.bas'), T('ui.h.rg.alt')); kosu(); }
}
function ciz(c, y, B) {
  const d = y.regression_data || {}, t = d.time || [], r = d.regression_rate || [], p = d.port_diameter || [], g = d.mass_flux || d.G_ox || [], son = r.length - 1, ort = r.length ? r.reduce((a, v) => a + (say(v) ? v : 0), 0) / r.length : null, k = d.parameters || {}; c.replaceChildren();
  B.hukum('bilgi', TF('ui.h.rg.hukum', { a: nf(r[0], 2), s: nf(r[son], 2) }), TF('ui.h.rg.yasa', { a: say(k.a) ? k.a.toExponential(3).replace('.', window.I18N.lang === 'tr' ? ',' : '.') : '–', n: nf(k.n, 3), y: SRV(String(d.fuel_name || d.fuel_type || '–')) }) + ' ' + T('ui.h.rg.sabit'));
  c.append(sayilar([[T('ui.h.rg.ilk'), n(r[0], 3, 'mm/s')], [T('ui.h.rg.son'), n(r[son], 3, 'mm/s')], [T('ui.h.rg.ort'), n(ort, 3, 'mm/s')], [T('ui.h.rg.port'), `${nf(p[0], 1)} → ${nf(p[p.length - 1], 1)} mm`, p[0] > 0 ? TF('ui.h.rg.buyume', { v: nf((p[p.length - 1] - p[0]) / p[0] * 100, 1) }) : '']]));
  const q = oge('div', 'coklu'); c.append(q); [[r, 'ui.h.rg.hizEks', '#ffa63d', 3, 'mm/s'], [p, 'ui.h.portMm', '#d2a05a', 1, 'mm'], ...(g.length === t.length ? [[g, 'ui.h.rg.aki', '#4fdcf0', 0, 'kg/m²s']] : [])].forEach(([v, ad, renk, b, u]) => { const f = B.sekil(q, ''); grafik($('.gr1', f), { x: t, y: v, xl: T('ui.h.sure'), yl: T(ad), h: 220, renk, okuEl: $('.oku', f), oku: i => `${nf(t[i], 2)} <span>s</span>  ${nf(v[i], b)} <span>${u}</span>` }); });
  const bas = [T('ui.h.sure'), T('ui.h.rg.hizEks'), T('ui.h.portMm')]; if (g.length) bas.push(T('ui.h.rg.aki')); const tb = tablo(bas, t.map((v, i) => [nf(v, 2), nf(r[i], 4), nf(p[i], 2), ...(g.length ? [nf(g[i], 1)] : [])]), 'dar'); tb.classList.add('uzunt'); c.append(oge('h3', '', TF('ui.h.rg.tablo', { n: nf(t.length) })), tb);
  const uy = [...(y.warnings || []), ...(d.warnings || [])].map(w => window.HibritKural.metin(w)).filter(Boolean); if (uy.length) c.append(satirlar(uy.map(w => [T('ui.uyari'), w])));
}

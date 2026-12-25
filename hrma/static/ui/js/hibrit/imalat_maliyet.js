/* İmalat ve maliyet: parça parça ham malzeme, işlem, süre ve fiyat
   (hybrid_cost.analyze_hybrid). Kaynağı olmayan süre ve ücret boş gelir;
   kullanıcı kendi atölyesinin değerini yazar, yazmadıkça toplam yazılmaz.
   Değerler atölyenindir, bu tarayıcıda saklanır; projeye yazılmaz. */
import { T, TF, nf, say } from '../cekirdek.js';
import { formSeridi, sayilar, tablo, uyariListesi, dugme, excel, oge } from './ek.js';
import { bagla, not, yetenek } from './tane_is.js';
const SON = new WeakMap(), DEPO = 'hrma_hibrit_oranlar';
const oku = () => { try { const o = JSON.parse(localStorage.getItem(DEPO) || '{}'); return o && typeof o === 'object' ? o : {}; } catch (e) { return {}; } }, yaz = o => { try { localStorage.setItem(DEPO, JSON.stringify(o)); } catch (e) { /* saklanamazsa yalnız bu oturumda durur */ } };
const ORAN = oku(), birim = u => T('ui.h.im.u.' + u.replace(/\//g, '_'), u), ad = k => T('ui.h.im.r.' + k, k.replace(/_/g, ' ')), etiket = r => ad(r.name) + (r.unit === '-' ? '' : `, ${birim(r.unit)}`);
/* parça ya da iş: "motor:proof_test" → iş adı, "tool:port_core_1" → kalıp, "H05" → parça adı */
const kalem = (id, P) => { const [t, k] = id.split(':'); if (k) { const a = 'ui.h.im.i.' + k.replace(/_\d+$/, ''), s = /_(\d+)$/.exec(k); return window.I18N.has(a) ? T(a) + (s ? ' ' + s[1] : '') : k.replace(/_/g, ' '); } const p = P[t], a = p && 'ui.m.' + p.name; return a && window.I18N.has(a) ? T(a) : t; };
const saat = v => say(v) && v > 0 ? nf(v, v < .095 ? 2 : 1) : '–', usd = v => say(v) ? nf(v, 2) : '–';
/* bir satırın bütün sayıları aynı basamakta */
const bas = r => { const v = say(r.low) ? r.low : say(r.table_value) ? r.table_value : r.value; return v < 1 ? 3 : v < 10 ? 2 : v < 1000 ? 1 : 0; };
/* kullanıcının girdiği satır; boş bırakılan silinir (tablo değerine dönülür) */
const deger = e => { const v = e.value.trim(), q = Number(v), k = e.dataset.oran; if (!v) delete ORAN[k]; else if (isFinite(q)) ORAN[k] = q; yaz(ORAN); };

function uyarilar(y, P) {
  const g = new Map(), l = y.manufacturing_analysis.warnings; l.forEach(w => { const k = w.code; if (!g.has(k)) g.set(k, []); g.get(k).push(w.params || {}); });
  return [...g].map(([k, p]) => { const a = 'ui.h.im.w.' + k, q = p[0]; return { metin: TF(window.I18N.has(a) ? a : 'ui.h.im.w.oteki', { p: [...new Set(p.map(v => kalem(v.part || '', P)))].join('; '), a: nf(q.length_to_bore || q.case_tube_kg || q.wall_mm || q.saved_stock_kg || q.safety_factor, 1), b: nf(q.flange_set_kg || Math.max(...p.map(v => v.leg_mm || 0)), 1), s: nf(q.safety_factor, 2), h: nf(q.target, 2), kod: k }) }; });
}
function ciz(c, y, B, m, taslak) {
  c.replaceChildren(); const M = y.manufacturing_analysis, C = y.cost_analysis; if (M.status !== 'ok') { B.hukum('yok', T('ui.h.b.imalatYok'), window.I18N.has('ui.h.ti.ret.' + M.reason_code) ? T('ui.h.ti.ret.' + M.reason_code) : M.basis); return; }
  const P = Object.fromEntries(M.parts.map(p => [p.id, p])), cp = C.cost_per_flight, bd = cp.band_usd, tam = C.complete, eks = C.not_priced.missing_rates, t = M.totals, kalip = C.development_costs_usd.priced_subtotal_usd, ek = taslak({ m: {}, y }), saatT = say(t.hours) ? t.hours : t.priced_hours;
  B.hukum(tam ? 'bilgi' : 'uyari', tam ? TF('ui.h.b.maliyet', { v: nf(cp.recurring_cost_usd, 0) }) : TF('ui.h.b.maliyetAra', { v: nf(cp.priced_subtotal_usd, 0) }), TF(tam ? 'ui.h.im.altTam' : 'ui.h.im.alt', { a: nf(bd.low, 0), b: nf(bd.high, 0), n: nf(eks.length) }));
  const s = sayilar([[T(tam ? 'ui.h.im.n.toplam' : 'ui.h.im.n.ara'), nf(tam ? cp.recurring_cost_usd : cp.priced_subtotal_usd, 0) + ' USD', TF('ui.h.im.n.bant', { a: nf(bd.low, 0), b: nf(bd.high, 0) })], [T(tam ? 'ui.h.im.n.saat' : 'ui.h.im.n.saatAra'), saat(saatT) + ' ' + T('ui.h.saat'), T('ui.h.im.n.saatAlt')], [T('ui.h.im.n.ham'), nf(t.stock_mass_kg, 1) + ' kg', TF('ui.h.im.n.hamAlt', { v: nf(t.part_mass_kg, 1) })], [T('ui.h.im.n.kalip'), nf(kalip, 0) + ' USD', T(C.development_costs_usd.tooling == null ? 'ui.h.im.n.kalipEksik' : 'ui.h.im.n.kalipAlt')]]); s.id = 'imSayi'; c.append(s);
  if (eks.length) { const e = oge('details'), o = oge('summary', 'edurum', TF('ui.h.im.eksikBas', { n: nf(eks.length) })), q = tablo([T('ui.h.im.o.satir'), T('ui.h.im.eksikYer')], eks.map(v => [ad(v.rate), [...new Set(v.items.map(i => kalem(i, P)))].join('; ')]), 'dar'); e.id = 'imEksik'; e.style.minWidth = 0; o.style.cursor = 'pointer'; e.append(o, q); c.append(e); }
  const uy = uyariListesi(uyarilar(y, P)); if (uy) c.append(uy);
  const ps = [...C.parts, ...C.shop_work, ...C.tooling], top = o => { const v = Object.values(o || {}).filter(say); return v.length ? v.reduce((a, b) => a + b, 0) : null; }, saatler = Object.fromEntries([...M.parts, ...M.shop_work, ...M.tooling].map(q => [q.id, q.hours]));
  const mt = tablo([T('ui.h.im.t.kalem'), T('ui.h.saat'), T('ui.h.d.mMalzeme') + ', USD', T('ui.h.d.mImalat') + ', USD', T('ui.h.im.t.top') + ', USD'], ps.map(q => [kalem(q.id, P), saat(saatler[q.id]), q.id.startsWith('motor:') ? '–' : usd(q.material_usd), usd(top(q.work_usd)), say(q.total_usd) ? usd(q.total_usd) : TF('ui.h.im.t.eksik', { n: nf(q.missing_rates.length) })])); mt.id = 'imTablo'; c.append(oge('h3', '', T('ui.h.im.t.bas')), mt);
  if (ek && ek.tablo) c.append(oge('h3', '', T('ui.h.im.t.islem')), tablo(ek.tablo.bas, ek.tablo.sat, ek.tablo.sinif));
  /* bu motorda okunan birim satırlar: kaynaklı değer, bant, kullanıcının değeri */
  const d = oge('details'), o = oge('summary', 'edurum', TF('ui.h.im.o.bas', { n: nf(C.rates.length) })), sat = C.rates.filter(r => r.origin === 'user' ? say(r.table_value) : say(r.value)), ot = tablo([T('ui.h.im.o.satir'), T('ui.h.im.o.siz'), T('ui.h.im.o.kaynakli'), T('ui.h.im.o.bant'), T('ui.h.im.o.kaynak')], sat.map(r => [etiket(r), '', nf(say(r.table_value) ? r.table_value : r.value, bas(r)), say(r.low) ? `${nf(r.low, bas(r))} – ${nf(r.high, bas(r))}` : T('ui.h.im.o.sabit'), /^hrma\./.test(r.table_source || r.source) ? T('ui.h.im.o.ortak') : r.table_source || r.source]), 'ist'); d.id = 'imOran'; d.style.minWidth = 0; o.style.cursor = 'pointer';
  ot.querySelectorAll('tbody tr').forEach((q, i) => { const e = oge('input'); Object.assign(e, { type: 'number', step: 'any', min: 0 }); e.dataset.oran = sat[i].name; e.setAttribute('aria-label', etiket(sat[i])); Object.assign(e.style, { width: '104px', height: '28px', background: 'var(--kart)', border: '1px solid var(--ciz)', borderRadius: '7px', padding: '0 8px', color: 'var(--ay)', font: '500 13px var(--mono)' }); if (say(ORAN[sat[i].name])) e.value = ORAN[sat[i].name]; e.oninput = () => deger(e); q.children[1].append(e); if (!/^hrma\./.test(sat[i].table_source || sat[i].source)) q.children[4].lang = 'en'; Object.assign(q.children[4].style, { minWidth: '240px', overflowWrap: 'anywhere' }); }); d.append(o, ot, not(T('ui.h.im.o.not'))); c.append(d);
  const a = oge('div', 'eson'); a.append(dugme(T('ui.h.ek.excel'), () => excel(`${B.motorAdi()}_imalat_maliyet`, [{ name: 'Cost', headers: ['id', 'part', 'hours', 'material_usd', 'work_usd', 'total_usd', 'missing_rates'], rows: ps.map(q => [q.id, q.name, saatler[q.id], q.material_usd, top(q.work_usd), q.total_usd, q.missing_rates.join(' ')]) }, { name: 'Rates', headers: ['name', 'value', 'unit', 'low', 'high', 'origin', 'source'], rows: C.rates.map(r => [r.name, r.value, r.unit, r.low, r.high, r.origin, r.source]) }]))); c.append(a, not(T('ui.h.im.sinir')));
}

export async function kur(kap, m, B, taslak) {
  const Y = await yetenek(), htpb = String(((m.y.data_sources || {}).fuel || {}).key) === 'htpb', bos = Y.rates.filter(r => r.value == null && (htpb || r.name !== 'fuel_cure_dwell_h'));
  const F = formSeridi(bos.map(r => ({ id: 'im_' + r.name, ad: etiket(r), yer: T('ui.h.ti.sizGirin'), deger: ORAN[r.name] })), T('ui.h.im.kos')), c = oge('div', 'esonuc'); F.g.querySelectorAll('input').forEach(e => { e.dataset.oran = e.id.slice(3); e.min = 0; e.oninput = () => deger(e); }); F.f.prepend(oge('p', 'acikla', T('ui.h.im.form'))); F.f.firstChild.style.margin = '0 0 12px'; kap.append(F.f, c);
  const kul = new Set([...bos.map(r => r.name)]), I = bagla(m, F, 'manufacturing', () => { const y = SON.get(m.y), k = new Set(kul); if (y && y.cost_analysis.rates) y.cost_analysis.rates.forEach(r => k.add(r.name)); return { rates: Object.fromEntries(Object.entries(ORAN).filter(([a]) => k.has(a))) }; }, y => SON.set(m.y, y), y => ciz(c, y, B, m, taslak));
  if (SON.has(m.y)) ciz(c, SON.get(m.y), B, m, taslak); else B.hukum('bilgi', T('ui.h.im.bas'), T('ui.h.im.basAlt')); return I.cik;
}

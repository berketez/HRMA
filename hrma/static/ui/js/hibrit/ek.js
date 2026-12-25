/* Sonuç görünümündeki ek hesapların ortak parçaları: betik yükleme, form
   satırı, gerçek süreli koşu, tablo, dosya indirme. Yanıttan gelen metin
   yalnız textContent ile yazılır. */
import { T, TF, SRV, nf, say, esc, olcu } from '../cekirdek.js';

/* Eski panellerin saf işlevleri (istek gövdesi, etiket, dışa aktarım tablosu)
   kendi betiklerinden kullanılır; betik ancak bölümü açılınca yüklenir. */
const yuklu = new Map();
export const betik = src => { if (!yuklu.has(src)) yuklu.set(src, new Promise((ok, no) => { const s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = () => { yuklu.delete(src); no(new Error(src)); }; document.head.append(s); })); return yuklu.get(src); };
export const betikler = async l => { for (const s of l) await betik(s); };

export const oge = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };
/* alan: { id, ad, birim, ipucu, deger, sec: [[değer, ad]], yer, gizli, onay } */
export function alanKur(a) {
  const l = oge('label', 'ea'), k = oge('span', 'ek'); let e; l.htmlFor = a.id; l.hidden = !!a.gizli; if (a.ipucu) l.title = a.ipucu;
  if (a.sec) { e = oge('select'); a.sec.forEach(([v, t]) => { const o = oge('option', '', t); o.value = v; e.append(o); }); if (a.deger != null) e.value = a.deger; }
  else if (a.onay) { e = oge('input'); e.type = 'checkbox'; e.checked = !!a.deger; l.classList.add('onay'); }
  else { e = oge('input'); e.type = 'number'; e.step = 'any'; e.inputMode = 'decimal'; if (a.yer) e.placeholder = a.yer; if (a.deger != null) e.value = a.deger; }
  e.id = a.id; k.append(e); if (a.birim) k.append(oge('i', '', a.birim)); l.append(oge('span', 'ead', a.ad), k); return l;
}
/* form şeridi: alanlar + tek ana düğme + durum satırı */
export function formSeridi(alanlar, dugmeAdi) { const f = oge('form', 'eform'), g = oge('div', 'eg'), a = oge('div', 'eson'), d = oge('button', 'dug ana', dugmeAdi), s = oge('span', 'edurum'); d.type = 'submit'; s.setAttribute('role', 'status'); g.append(...alanlar.map(alanKur)); a.append(d, s); f.append(g, a); return { f, g, d, s, a }; }
/* koşu: geçen süre ölçülür (uçlar ilerleme yayımlamıyor, yüzde yazılmaz) */
export async function kos(d, s, f) {
  if (d.disabled) return; const t0 = performance.now(), yaz = () => { s.textContent = TF('ui.h.ek.suruyor', { s: nf(Math.floor((performance.now() - t0) / 1000)) }); }; d.disabled = true; s.className = 'edurum'; yaz(); const z = setInterval(yaz, 500);
  try { await f(); s.textContent = ''; } catch (e) { s.className = 'edurum hata'; s.textContent = String(e && e.message || e); } finally { clearInterval(z); d.disabled = false; }
}
export const retMetni = (y, kod) => { const g = Object.assign({}, y); ['message', 'error', 'detail'].forEach(k => { if (typeof g[k] === 'string') g[k] = SRV(g[k]); }); return String(window.HRMAReject && window.HRMAReject.metni ? window.HRMAReject.metni(g, kod) : g.message || g.error || 'HTTP ' + kod); };
export async function gonder(uc, metin) {
  let r; try { r = await fetch(uc, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: metin }); } catch (e) { throw new Error(TF('ui.baglantiYok', { neden: e.message })); }
  let y = null; try { y = await r.json(); } catch (e) { y = null; } if (!r.ok || !y || y.status === 'error') throw new Error(retMetni(y || {}, r.status)); return y;
}
export function tablo(bas, sat, sinif = '') { const t = oge('table', 'ceat btab ' + sinif), h = oge('thead'), b = oge('tbody'), r = oge('tr'); r.append(...bas.map(x => { const c = oge('th', '', x); c.scope = 'col'; return c; })); h.append(r); sat.forEach(l => { const q = oge('tr'); q.append(...l.map(x => oge('td', '', x))); b.append(q); }); t.append(h, b); const k = oge('div', 'tkay'); k.tabIndex = 0; k.append(t); return k; }
export function satirlar(l) { const q = oge('dl', 'bdl'); l.filter(a => a && a[1] != null && a[1] !== '').forEach(([a, v]) => { const k = oge('div'); k.append(oge('dt', '', a), oge('dd', '', v)); q.append(k); }); return q; }
export function sayilar(l) { const q = oge('dl', 'esay'); l.filter(a => a && a[1] != null).forEach(([a, v, alt]) => { const k = oge('div'); k.append(oge('dt', '', a), oge('dd', '', v)); if (alt) k.append(oge('dd', 'alt', alt)); q.append(k); }); return q; }
export function uyariListesi(l) { if (!l.length) return null; const u = oge('ul', 'euy'); l.forEach(x => { const li = oge('li'), t = oge('span', '', x.metin); li.dataset.s = x.s || 'uyari'; li.append(t); u.append(li); }); return u; }
export const dugme = (ad, f) => { const b = oge('button', 'dug', ad); b.type = 'button'; b.onclick = f; return b; };
/* Excel: eski sayfaların ucu; olmazsa aynı tablo CSV olarak iner (sayfanın kendi yedeği) */
export async function excel(ad, sayfalar) {
  const r = await fetch('/api/export-xlsx', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filename: ad + '.xlsx', sheets: sayfalar }) }).catch(() => null);
  if (r && r.ok) { window.triggerBlobDownload(await r.blob(), ad + '.xlsx'); return; } window.downloadTableCsv(ad + '.csv', sayfalar[0].headers, sayfalar[0].rows);
}
export const n = (v, d = 1, b = '') => olcu(v, d, b);   /* yüzde ve derece ortak kuralla */
export { esc, T };

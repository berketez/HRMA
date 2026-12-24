/* Çalkantı kartı: 6-DOF yanıtının çalkanti bloğundan hüküm, aralık ve çare.
   Davranış Fırlatma Sahası'nınkiyle aynıdır (launch_site.html calkantiOzu,
   perdeOneriden): önerilen halka perdeler aynı istek alanıyla
   (calkanti.perde_dizileri) aynı uca gider ve araç yeniden uçar. */
import { $, T, TF, nf, say } from '../cekirdek.js';
const tankAdi = id => T('panel.calkanti.tank.' + id, String(id));
const HK = (t, k) => { const a = ((window.HRMACalkanti || {}).HK || {})[t], b = a && a[k]; return b ? T(b[0], b[1]) : T('panel.calkanti.kodTaninmadi'); };
/* Önerinin istek alanı; öneri yoksa null */
export function perdeOneriden(h) { const b = h && h.bafl_onerisi, o = {}; ((b && b.nominal && Array.isArray(b.nominal.tanklar)) ? b.nominal.tanklar : []).forEach(t => { if (t.oneri) o[t.tank_id] = { width_ratio: t.oneri.width_ratio, halka_yukseklikleri_m: t.oneri.halka_yukseklikleri_m, halka_sayisi: t.oneri.halka_sayisi, genlik_orani: b.genlik_orani }; }); /* öneri hiç halka koymuyorsa düğme çıkmaz: "perdeler yetmiyor" sözüyle çelişirdi */ return Object.values(o).some(t => t.halka_sayisi > 0) ? o : null; }
/* 0,1 s'den kısa boşlukla ardışık pencereler tek aralıktır */
function ozu(h) {
  const l = [], ar = [], tk = []; (Array.isArray(h.pencereler) ? h.pencereler : []).forEach(w => { if (!say(w.t1) || !say(w.t2)) return; const s = ar[ar.length - 1]; if (s && w.t1 - s[1] < .1) s[1] = w.t2; else ar.push([w.t1, w.t2]); if (w.tank_id && !tk.includes(tankAdi(w.tank_id))) tk.push(tankAdi(w.tank_id)); });
  if (ar.length) l.push(TF('site.sloshWindowPlain', { a: ar.map(x => `${nf(x[0], 1)}–${nf(x[1], 1)}`).join('; '), tank: tk.join(', ') || '–' })); const b = h.bafl_onerisi; let c = ((b && b.nominal && b.nominal.tanklar) || []).filter(t => t.oneri && t.oneri.halka_sayisi > 0 && say(t.oneri.width_ratio)).map(t => ({ tank: tankAdi(t.tank_id), k: nf(t.oneri.halka_sayisi), w: nf(100 * t.oneri.width_ratio) })); let a = b && b.pencere_kapaniyor === true ? 'site.sloshCurePlain' : 'site.sloshCurePartial'; if (c.length > 1 && c.every(x => x.k === c[0].k && x.w === c[0].w)) { c = [{ tank: c.map(x => x.tank).join(', '), k: c[0].k, w: c[0].w }]; a += 'All'; } c.forEach(x => l.push(TF(a, x))); return l;
}
const takili = h => { const l = (Array.isArray(h.tanklar) ? h.tanklar : []).filter(t => t.perdeler && say(t.perdeler.halka_sayisi) && say(t.perdeler.width_ratio)).map(t => TF('site.sloshFittedTank', { tank: tankAdi(t.tank_id), k: nf(t.perdeler.halka_sayisi), w: nf(100 * t.perdeler.width_ratio) })); return l.length ? TF('site.sloshFitted', { liste: l.join('; ') }) : null; };
export function calkantiKarti(el, y, { ucur, mesgul }) {
  el.replaceChildren(); const c = y && y.calkanti; if (!c) return; const h = c.slosh_stability || null, k = document.createElement('section'); k.className = 'ceak uc-calk'; const ekle = (m, e = 'p', s = '') => { if (!m) return null; const d = document.createElement(e); if (s) d.className = s; d.textContent = m; k.append(d); return d; }; ekle(T('ui.uc.calk'), 'h2');
  if (!h) { ekle(T('ui.uc.calkYok')); el.append(k); return; } const b = ekle(HK('hukum', h.genel_hukum), 'b'); b.dataset.hukum = h.genel_hukum; ozu(h).forEach(m => ekle(m)); const t = takili(h), o = perdeOneriden(h); ekle(t); if (t || o) { const d = ekle(t ? T('site.sloshUnfit') : T('site.sloshFit'), 'button', 'dug uc-perde'); d.type = 'button'; d.disabled = mesgul; d.onclick = () => ucur(t ? null : o); }
  const n = document.createElement('details'), s = document.createElement('summary'); s.textContent = T('site.sloshDetails'); n.append(s); [HK('gerekce', h.gerekce_kodu), ...(Array.isArray(h.sebep) && h.sebep.length ? [T('panel.calkanti.hk.sebepBaslik') + ' ' + h.sebep.map(q => HK('sebep', q)).join('; ')] : []), T('panel.calkanti.sd.kunye')].forEach(m => { const p = document.createElement('p'); p.textContent = m; n.append(p); }); k.append(n); el.append(k);
}
export { $ };

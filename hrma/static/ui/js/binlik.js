/* Binlik ayırıcıyla yazılmış sayı: "25.000" ya da "25,000".

   Sayı kutusu tek ayırıcıyı ondalık sayar: 250.000 N yazan 250 N'luk motor
   hesaplar. Değer değiştirilmez, çünkü "1.200" gerçekten 1,2 de olabilir;
   kutunun altında sayının nasıl okunduğu ve binliğin nasıl yazılacağı söylenir.
   Yalnız kullanıcının yazdığına bakar; projeden gelen değere dokunmaz.
   proje.js içe aktarır: üç motor ekranında da çalışır. */
import { TF, nfs } from './cekirdek.js';
/* yazılan metin → { okunan, binlik } ya da null: 1–3 basamak, ayırıcı, tam üç basamak; "0.125" binlik olamaz */
export function binlikOku(h) { const e = /^([1-9]\d{0,2})[.,](\d{3})$/.exec(String(h == null ? '' : h).trim()); return e ? { okunan: Number(e[1] + '.' + e[2]), binlik: Number(e[1] + e[2]) } : null; }
function yaz(e) {
  const k = e.closest('.al'); if (!k) return; let n = k.querySelector('small[data-binlik]'); const o = e.validity.badInput ? null : binlikOku(e.value);
  if (!o) { if (n) n.remove(); return; }
  if (!n) { n = document.createElement('small'); n.dataset.binlik = ''; n.setAttribute('role', 'status'); k.append(n); }
  n.textContent = TF('ui.binlik', { v: nfs(o.okunan), b: String(o.binlik) });
}
if (typeof document !== 'undefined') {
  document.addEventListener('input', e => { if (e.isTrusted && e.target instanceof HTMLInputElement && e.target.type === 'number') yaz(e.target); }, true);
  if (window.I18N) window.I18N.onChange(() => document.querySelectorAll('small[data-binlik]').forEach(n => { const e = n.closest('.al').querySelector('input[type=number]'); if (e) yaz(e); }));
}

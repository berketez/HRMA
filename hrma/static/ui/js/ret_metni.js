/* Reddedilen girdi tek cümleyle söylenir: hangi alan, ne yapılacak, ne girilmişti.
   Üç motor formu ortak kullanır. Sınırlar sunucunun yanıtından ya da kutunun
   kendi min / max niteliğindendir; burada yeni sınır yazılmaz. */
import { $$, T, TF, nfs, say } from './cekirdek.js';
/* sunucu cümlesinin başındaki ham ret kodu: "[eksik girdi] …" */
export const kodsuz = m => String(m == null ? '' : m).replace(/^\s*\[[^\]]{1,40}\]\s+/, '');
const birimli = (v, b) => nfs(v) + (b ? ' ' + b : '');
/* sınır okunur basamağa iner; yazılan değer girilirse kabul edilsin diye alt sınır yukarı, üst sınır aşağı yuvarlanır */
const sinir = (v, yon) => { const k = 10 ** (Math.abs(v) >= 100 ? 1 : Math.abs(v) >= 1 ? 2 : 4), q = v * k; return Math.abs(q - Math.round(q)) < 1e-9 * Math.max(1, Math.abs(q)) ? v : (yon > 0 ? Math.ceil(q) : Math.floor(q)) / k; };
/* alan: { ad, birim, bos, bozuk, v, lo, hi } → cümle; sınır söylenemiyorsa '' (çağıran sunucunun cümlesini yazar) */
export function alanCumlesi({ ad, birim = '', bos, bozuk, v, lo, hi }) {
  if (bozuk) return TF('ui.ret.sayi', { ad }); if (bos) return TF('ui.ret.bos', { ad }); const g = say(v) ? TF('ui.ret.girilen', { v: nfs(v) }) : '';
  if (say(lo) && say(hi) && !(v >= lo && v <= hi)) return TF('ui.ret.aralik', { ad, lo: nfs(sinir(lo, 1)), hi: birimli(sinir(hi, -1), birim), g }); if (say(lo) && !say(hi) && !(v >= lo)) return TF('ui.ret.enAz', { ad, lo: birimli(sinir(lo, 1), birim), g }); if (say(hi) && !say(lo) && !(v <= hi)) return TF('ui.ret.enCok', { ad, hi: birimli(sinir(hi, -1), birim), g }); return '';
}
const sayiOku = h => h === '' || h == null ? null : Number(h);
/* kutunun kendisinden: yarım yazılmış sayı ("12e"), boş zorunlu alan, ekrandaki sınırın dışı */
export function kutuCumlesi(e, ad, birim, zorunlu = true) { const v = sayiOku(e.value); return alanCumlesi({ ad, birim, bozuk: !!(e.validity && e.validity.badInput), bos: zorunlu && v == null, v, lo: sayiOku(e.getAttribute('min')), hi: sayiOku(e.getAttribute('max')) }); }
/* Yarım yazılmış sayı kutuda görünür ama değeri boştur: gönderilse varsayılanla hesaplanırdı. Görünen alanlardan sayı olmayanlar */
export const bozukKutular = (kok = '#form') => $$(kok + ' input[type=number]').filter(e => e.validity.badInput && !e.disabled && !e.closest('.al[hidden]'));
/* birden çok alan: tek özet cümlesi, ayrıntı satırlarda */
export const ozetCumlesi = l => l.length === 1 ? l[0] : TF('ui.ret.cok', { n: l.length });

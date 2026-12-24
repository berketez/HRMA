/* Künye şeridi dar pencerede kesilmez: sığmayan ikincil notlar (vakum değeri,
   toplam süre) sırayla kutunun ipucuna taşınır; başlık sayıları hep görünür.
   Hiçbiri yetmezse şerit ikinci satıra geçer. */
const PAY = 1;
export function kunyeSigdir(k) {
  if (!k || k.hidden || !k.clientWidth) return;
  const notlar = [...k.querySelectorAll('dd small')];
  notlar.forEach(n => { n.hidden = false; });
  k.style.flexWrap = '';
  const tasiyor = () => k.scrollWidth > k.clientWidth + PAY;
  notlar.forEach(n => { const kutu = n.closest('div'); if (!tasiyor()) { if (kutu.dataset.notu) { kutu.removeAttribute('title'); delete kutu.dataset.notu; } return; } n.hidden = true; kutu.title = n.textContent; kutu.dataset.notu = '1'; });
  if (tasiyor()) k.style.flexWrap = 'wrap';
}
let izlenen = null, gozcu = null, en = 0; /* en: son yerleştirmenin genişliği */
export function kunyeIzle(k) {
  kunyeSigdir(k); en = k.clientWidth;
  if (izlenen === k || typeof ResizeObserver !== 'function') return;
  if (gozcu) gozcu.disconnect();
  izlenen = k;
  gozcu = new ResizeObserver(() => { if (k.clientWidth === en) return; en = k.clientWidth; kunyeSigdir(k); });
  gozcu.observe(k);
}

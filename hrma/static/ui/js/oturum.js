/* Motor ekranından Analizler'e ya da Uçuş'a gidip dönen kullanıcının motoru.
   Ayrılırken ekranın proje belgesi (kaydet düğmesinin yazdığı belgenin aynısı)
   sekmenin sessionStorage'ına konur; son hesap zaten devir.js kaydındadır.
   Dönüş bağlantısı ?devam=1 taşır. Tarayıcının geri düğmesi ve sayfayı
   yenileme de dönüştür: yenileyince form ve sonuç silinmez. */
import { oku, surum } from './analiz/devir.js';
const ANAHTAR = 'hrma_ui_oturum';
export const donusAdresi = (yol, ad) => yol + '?' + (ad ? 'project=' + encodeURIComponent(ad) + '&' : '') + 'devam=1';
export function sakla(tur, proje, kirli, belge, ek) { try { sessionStorage.setItem(ANAHTAR, JSON.stringify({ tur, proje: proje || '', kirli: !!kirli, belge, ek, surum: surum() })); } catch (e) { console.error('HRMA ui: session', e); } }
const donusMu = () => { if (new URLSearchParams(location.search).has('devam')) return true; const g = performance.getEntriesByType('navigation')[0]; return !!g && (g.type === 'back_forward' || g.type === 'reload'); };
/* → { belge, kirli, proje, son } ya da null; son: aynı motorun son hesabı ({ govde, sonuc }) ya da null */
export async function al(tur, ad) {
  if (!donusMu()) return null; let o; try { o = JSON.parse(sessionStorage.getItem(ANAHTAR)); } catch (e) { o = null; }
  if (!o || o.tur !== tur || o.proje !== (ad || '') || o.surum !== surum() || !o.belge) return null;
  const s = await oku(); await new Promise(b => setTimeout(b, 0)); /* IndexedDB olayının içinden çıkılır: eski formun sekme işlevleri window.event'e bakar */
  return Object.assign(o, { son: s && s.tur === tur && s.ad === o.proje ? s : null });
}
/* Aynı motorun öbür ekranına geçiş: hiçbir şey kaybolmaz, tarayıcı "değişiklikler" diye sormaz */
export function gecisBagla(kok) { let g = false; kok.addEventListener('click', e => { const a = e.target.closest('.gor a[href]'); g = !!a && !e.metaKey && !e.ctrlKey && /^\/yeni\/(analiz|ucus)/.test(a.getAttribute('href')); if (g) setTimeout(() => { g = false; }, 2000); }, true); return () => g; }

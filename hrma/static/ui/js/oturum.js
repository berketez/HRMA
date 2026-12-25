/* Motor ekranından Analizler'e ya da Uçuş'a gidip dönen kullanıcının motoru.
   Ayrılırken ekranın proje belgesi (kaydet düğmesinin yazdığı belgenin aynısı)
   sekmenin sessionStorage'ına konur; son hesap zaten devir.js kaydındadır.
   Dönüş bağlantısı ?devam=1 taşır. Tarayıcının geri düğmesi ve sayfayı
   yenileme de dönüştür: yenileyince form ve sonuç silinmez. */
import { oku, surum } from './analiz/devir.js';
import { T, IK } from './cekirdek.js';
const ANAHTAR = 'hrma_ui_oturum';
export const donusAdresi = (yol, ad) => yol + '?' + (ad ? 'project=' + encodeURIComponent(ad) + '&' : '') + 'devam=1';
export function sakla(tur, proje, kirli, belge, ek) { try { sessionStorage.setItem(ANAHTAR, JSON.stringify({ tur, proje: proje || '', kirli: !!kirli, belge, ek, zaman: Date.now(), surum: surum() })); } catch (e) { console.error('HRMA ui: session', e); } }
const donusMu = () => { if (new URLSearchParams(location.search).has('devam')) return true; const g = performance.getEntriesByType('navigation')[0]; return !!g && (g.type === 'back_forward' || g.type === 'reload'); };
/* → { belge, kirli, proje, son } ya da null; son: aynı motorun son hesabı ({ govde, sonuc }) ya da null */
export async function al(tur, ad) {
  if (!donusMu()) return null; let o; try { o = JSON.parse(sessionStorage.getItem(ANAHTAR)); } catch (e) { o = null; }
  if (!o || o.tur !== tur || o.proje !== (ad || '') || o.surum !== surum() || !o.belge) return null;
  const s = await oku(); await new Promise(b => setTimeout(b, 0)); /* IndexedDB olayının içinden çıkılır: eski formun sekme işlevleri window.event'e bakar */
  return Object.assign(o, { son: s && s.tur === tur && s.ad === o.proje ? s : null });
}
/* Analizler ve Uçuş son hesabın motorunu gösterir. Çalışma alanından ayrılırken
   sonuçlar eski girdiye aitse ek.bayat işaretlidir; o zamandan sonra yeniden
   hesaplanan motorda (kayıt daha yeni) işaret geçersizdir. */
export function eskiMotor(k) { let o; try { o = JSON.parse(sessionStorage.getItem(ANAHTAR)); } catch (e) { o = null; } return !!(k && o && o.ek && o.ek.bayat && o.tur === k.tur && o.proje === (k.ad || '') && o.surum === surum() && !(k.zaman > o.zaman)); }
/* Adreste proje yoksa Analizler ve Uçuş, bu sekmede en son ayrılınan motorun
   ekranıdır. O motor hesaplanmadıysa ya da son hesap başka bir motorunsa başka
   motor AÇILMAZ: ekran bunu söyler ve çalışma alanına döndürür (yazılanlar
   oturumda durur). Bakılan motor: bu iki ekranda projeden açılan motor.
   k: son hesap → null ya da { tur, proje } */
const BAKILAN = 'hrma_ui_bakilan', kayit = a => { try { return JSON.parse(sessionStorage.getItem(a)); } catch (e) { return null; } };
export function bakildi(k) { try { sessionStorage.setItem(BAKILAN, JSON.stringify({ tur: k.tur, ad: k.ad || '', zaman: Date.now() })); } catch (e) { console.error('HRMA ui: session', e); } }
export function hesapsizMotor(k) {
  const o = kayit(ANAHTAR), b = kayit(BAKILAN), ayni = (t, a) => !!k && k.tur === t && (k.ad || '') === a;
  if (!o || o.surum !== surum() || (b && b.zaman > o.zaman && ayni(b.tur, b.ad))) return null;
  return ayni(o.tur, o.proje) && !(o.ek && o.ek.hesapli === false) ? null : { tur: o.tur, proje: o.proje };
}
export function hesapsizYaz(kap, h, yol) {
  const b = document.createElement('h2'), p = document.createElement('p'), a = document.createElement('a'); b.textContent = T('ui.hesapsiz'); p.textContent = T('ui.hesapsizAlt'); a.className = 'dug ana'; a.style.cssText = 'margin-top:16px;text-decoration:none'; a.href = donusAdresi(yol, h.proje) + '#calisma'; a.textContent = T('ui.eskiMotorDon'); kap.replaceChildren(b, p, a);
}
/* iki ekranın ortak şeridi; motor güncelse null */
export function eskiSerit(k, yol) {
  if (!eskiMotor(k)) return null; const d = document.createElement('div'), s = document.createElement('span'), b = document.createElement('b'), a = document.createElement('a'); d.className = 'eskimot'; d.setAttribute('role', 'status'); d.innerHTML = IK.uyari;
  b.textContent = T('ui.bayat'); s.append(b, ' ' + T('ui.eskiMotor')); a.href = donusAdresi(yol, k.ad) + '#calisma'; a.textContent = T('ui.eskiMotorDon'); d.append(s, a); return d;
}
/* Aynı motorun öbür ekranına geçiş: hiçbir şey kaybolmaz, tarayıcı "değişiklikler" diye sormaz */
export function gecisBagla(kok) { let g = false; kok.addEventListener('click', e => { const a = e.target.closest('.gor a[href]'); g = !!a && !e.metaKey && !e.ctrlKey && /^\/yeni\/(analiz|ucus)/.test(a.getAttribute('href')); if (g) setTimeout(() => { g = false; }, 2000); }, true); return () => g; }

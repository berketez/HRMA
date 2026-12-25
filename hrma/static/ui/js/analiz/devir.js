/* Son hesabın ekranlar arası devri. Motor ekranı hesap bitince devret()
   çağırır; analiz ekranı oku() ile aynı kaydı alır. Kayıt IndexedDB'dedir:
   hibrit yanıtı ~3 MB, sessionStorage sınırına yakın.
   Kayıt: { tur, ad, govde, sonuc, zaman, surum } — govde formun o anki istek
   gövdesi, sonuc /calculate* yanıtının kendisi. */
const VT = 'hrma-ui', DEPO = 'devir', ANAHTAR = 'son';
const ac = () => new Promise((ok, no) => { const i = indexedDB.open(VT, 1); i.onupgradeneeded = () => i.result.createObjectStore(DEPO); i.onsuccess = () => ok(i.result); i.onerror = () => no(i.error); });
async function islem(kip, f) {
  const vt = await ac();
  try { return await new Promise((ok, no) => { const t = vt.transaction(DEPO, kip), r = f(t.objectStore(DEPO)); t.oncomplete = () => ok(r && r.result); t.onerror = t.onabort = () => no(t.error); }); } finally { vt.close(); }
}
export const surum = () => document.documentElement.dataset.surum || '';
export const devret = (tur, ad, govde, sonuc) => islem('readwrite', d => d.put({ tur, ad: ad || '', govde, sonuc, zaman: Date.now(), surum: surum() }, ANAHTAR));
/* Devredilen gövde, sonucu üreten istektir. Hesap sürerken değişen girdi o
   istekte yoktur, kayda da girmez. Hesabın forma geri yazdığı çıktı alanları
   (katıda boğaz çapı, kütleler) geri yazılmış değeriyle eklenir: once ve sonra,
   formun geri yazmadan önceki ve sonraki gövdesi. */
export function hesapGovdesi(istek, once, sonra) {
  const sade = v => JSON.parse(JSON.stringify(v || {})), g = sade(istek), a = sade(once), b = sade(sonra);
  new Set([...Object.keys(a), ...Object.keys(b)]).forEach(k => { if (JSON.stringify(a[k]) === JSON.stringify(b[k])) return; if (k in b) g[k] = b[k]; else delete g[k]; });
  return g;
}
/* Başka sürümün kaydı okunmaz: sayılar bu sürümün hesabı olmalı */
export async function oku() { try { const k = await islem('readonly', d => d.get(ANAHTAR)); return k && k.sonuc && k.surum === surum() ? k : null; } catch (e) { return null; } }
/* Tarama noktasının motor ekranına uygulanması: yalnız değişen alanlar. Motor
   ekranı açılınca bir kez okur, forma yazar ve hesaplar; proje dosyası
   kullanıcı kaydetmeden değişmez. */
export const uygulamayaKoy = k => islem('readwrite', d => d.put(Object.assign({ surum: surum() }, k), 'uygula'));
export async function uygulamayiAl(tur, ad) { try { const k = await islem('readonly', d => d.get('uygula')); if (!k || k.tur !== tur || k.ad !== (ad || '') || k.surum !== surum()) return null; await islem('readwrite', d => d.delete('uygula')); return k.degisen; } catch (e) { return null; } }

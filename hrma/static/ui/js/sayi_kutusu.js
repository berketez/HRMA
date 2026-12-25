/* Sayı kutusu: kutudaki sayı ekranın dilinde görünür.

   <input type="number"> içindeki sayıyı tarayıcı KENDİ dilinin ayırıcısıyla
   çizer; sayfanın lang niteliğine bakmaz. İngilizce ekranda "0,091", Türkçe
   ekranda "0.091" görünmesinin nedeni budur. Kutunun türü, değeri ve sınırları
   değişmez (form okuması, doğrulama ve proje kaydı aynı kalır): üstünde
   durulmayan kutunun yazısı gizlenir, aynı değer ekranın diliyle kabın ::before
   kutusunda yazılır. Yazarken tarayıcının kendi kutusu görünür. Tarayıcı girilen
   yazıyı sayı saymıyorsa (badInput) da kendi kutusu görünür. */
/* Rapor ve sözlük modülleri tarayıcı dışında da yüklenir (sınamaların Node betikleri): orada kutu kurulmaz */
const EKRAN = typeof HTMLInputElement !== 'undefined' && typeof document !== 'undefined', P = EKRAN ? HTMLInputElement.prototype : null, D = EKRAN ? Object.getOwnPropertyDescriptor(P, 'value') : null, KAP = 'sayi-k', EV = new WeakMap(), tr = () => EKRAN && (window.I18N && window.I18N.lang) === 'tr';
/* saklanan metin → ekrandaki yazı: basamaklar aynen, yalnız ayırıcı; üslüde boş sıfırlar atılır (6.817000e-5 → 6,817e-5) */
export const sayiYazisi = h => { const s = String(h).replace(/(\.\d*?)0+(?=e)/i, '$1').replace(/\.(?=e)/i, ''); return tr() ? s.replace('.', ',') : s; };
function kur(e) {
  let k = e.parentElement; if (EV.get(e) === k) return; const eski = EV.get(e); if (eski) { eski.classList.remove(KAP); eski.removeAttribute('data-sy'); EV.delete(e); delete e.dataset.sy; }   /* form kurulurken kutu başka kaba taşındı */
  if (k && !k.matches('.sayi-w') && e.closest('#analysisDock,#ls-shell')) { k = document.createElement('span'); k.className = 'sayi-w'; e.before(k); k.append(e); }   /* eski panel ve Fırlatma Sahası kutuyu etiketle aynı kaba koyar: kendi kabı */
  if (!k || k.firstElementChild !== e || !/flex|grid/.test(getComputedStyle(k).display)) return; const c = getComputedStyle(e); if (/right|end|center/.test(c.textAlign)) return;
  EV.set(e, k); e.dataset.sy = ''; k.classList.add(KAP); [['l', c.paddingLeft], ['a', c.fontFamily], ['s', c.fontSize], ['w', c.fontWeight], ['c', c.color]].forEach(([a, v]) => k.style.setProperty('--sy' + a, v));
}
/* Hesabın okumadığı ön değer sayı gibi görünmez: koşul sağlanırken kutuda "otomatik" yazar.
   Yalnız görünüştür; kutunun değeri ve istek gövdesi değişmez. */
const OTO = new Map(); export const otomatikKutu = (id, kosul, yazi) => { OTO.set(id, [kosul, yazi]); const e = document.getElementById(id); if (e) yaz(e); };
function yaz(e) { const k = e.parentElement; if (!k || EV.get(e) !== k) return; const v = D.get.call(e), o = OTO.get(e.id), oto = !!o && v !== '' && !e.validity.badInput && o[0](e, v); k.classList.toggle('sayi-oto', oto); if (v === '' || e.validity.badInput) k.removeAttribute('data-sy'); else { const m = oto ? o[1]() : sayiYazisi(v); if (k.dataset.sy !== m) k.dataset.sy = m; } }
const sayi = e => e instanceof HTMLInputElement && e.type === 'number';
const tara = k => { (sayi(k) ? [k] : k.querySelectorAll ? [...k.querySelectorAll('input[type=number]')] : []).forEach(e => { kur(e); yaz(e); }); };
if (EKRAN) {
/* betikten verilen değer olay doğurmaz: atama da izlenir */
Object.defineProperty(P, 'value', { configurable: true, enumerable: D.enumerable, get: D.get, set(v) { D.set.call(this, v); if (EV.has(this)) yaz(this); } });
['input', 'change', 'focusout'].forEach(o => document.addEventListener(o, e => { if (sayi(e.target)) yaz(e.target); }, true));
new MutationObserver(l => l.forEach(q => q.addedNodes.forEach(tara))).observe(document.body, { childList: true, subtree: true });
tara(document.body); if (window.I18N) window.I18N.onChange(() => tara(document.body));
}

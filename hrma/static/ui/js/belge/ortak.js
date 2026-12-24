/* Belge ekranlarının ortak parçaları: çerçeve (üst çubuk, içindekiler, gövde),
   düğüm ağacından DOM, formül dizgisi, aksansız arama, bulunanı boyama.
   Metin her zaman textContent ile basılır; sunucu HTML dizesi göndermez. */
import { $, $$, T, TF, esc, IK, ustBar, armaCiz } from '../cekirdek.js';

export const E = $('#ekran');
export const oge = (ad, sinif, metin) => { const e = document.createElement(ad); if (sinif) e.className = sinif; if (metin != null) e.textContent = metin; return e; };

/* ---------- üst çubuk ---------- */
/* Belge bağlantıları yeni sayfalara gider. cekirdek.js bunları yeni adresle
   basmaya başlayınca (yama 01) burada yalnız etkin sayfa işaretlenir. */
const YENI = { '/formulas': '/yeni/formuller', hrmaOpenUserGuide: '/yeni/kilavuz', hrmaShowReleaseNotes: '/yeni/surum-notlari', hrmaShowSettings: '/yeni/ayarlar' };
function baglantilar(nav) {
  $$('a,button', nav).forEach(b => {
    const yol = YENI[b.dataset.pencere || b.getAttribute('href')]; let a = b;
    if (yol) { a = oge('a', '', b.textContent); a.href = yol; b.replaceWith(a); }
    if (a.getAttribute('href') === location.pathname) a.setAttribute('aria-current', 'page');
  });
}

/* Geldiği ekrana dönüş. Program penceresinde tarayıcının geri düğmesi yoktur;
   geçmişte belge olmayan en son sayfaya dönülür (sayfa bellekten açılır, girdi
   ve sonuç yerinde kalır). Belge kayıtları kendi imini taşır: sunucunun
   no-referrer ilkesi geçmiş kaydının adresini gizler, imi gizlemez.
   Navigation API yoksa düz "Geri". */
const GEZ = window.navigation && window.navigation.entries ? window.navigation : null;
const imli = k => { const s = k.getState(); return !!(s && s.belge); };
const imle = () => { const k = GEZ.currentEntry; if (k && !imli(k)) GEZ.updateCurrentEntry({ state: { ...(k.getState() || {}), belge: 1 } }); };
if (GEZ) { imle(); GEZ.addEventListener('currententrychange', imle); }
function donus() {
  let ad = T('bl.geri'), git = () => history.back();
  if (GEZ) { const g = GEZ.entries().slice(0, GEZ.currentEntry.index).reverse().find(k => !imli(k)); if (!g) return null; ad = T('bl.don'); git = () => GEZ.traverseTo(g.key); } else if (history.length < 2) return null;
  const b = oge('button', 'bdon'); b.type = 'button'; b.innerHTML = IK.ac; b.append(oge('span', '', ad)); b.setAttribute('aria-label', ad); b.onclick = git; return b;
}

const BUYUTEC = '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.6" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="m10.5 10.5 3.4 3.4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';

/* Çerçeve. { ara: arama kutusu etiketi | null } -> { suz, liste, ana, ara } */
export function cerceve({ ara = null, icindekiler = T('bl.icindekiler') } = {}) {
  E.innerHTML = `<a class="bgec" href="#icerik">${esc(T('bl.icerigeGec'))}</a>${ustBar()}
<aside class="byan"><div class="bust">${ara ? `<div class="bara">${BUYUTEC}<input type="search" id="bara" autocomplete="off" spellcheck="false" placeholder="${esc(ara)}" aria-label="${esc(ara)}" aria-describedby="bdur"><kbd aria-hidden="true">/</kbd></div>` : ''}<div class="bsuz"></div><button class="bacik" aria-expanded="false" aria-controls="bliste">${esc(icindekiler)}</button></div><p id="bdur" class="bdur" role="status"></p><nav id="bliste" class="bliste" aria-label="${esc(icindekiler)}"></nav></aside>
<main class="bana" id="icerik" tabindex="-1"></main>`;
  armaCiz(); baglantilar($('.ust .sag', E)); const don = donus(); if (don) $('.ust .arma', E).after(don);
  const ac = $('.bacik', E), yan = $('.byan', E), kapat = () => { yan.classList.remove('acik'); ac.setAttribute('aria-expanded', 'false'); };
  ac.onclick = () => ac.setAttribute('aria-expanded', String(yan.classList.toggle('acik')));
  $('.bliste', E).addEventListener('click', e => { if (e.target.closest('a')) kapat(); });
  $('.bgec', E).addEventListener('click', e => { e.preventDefault(); $('.bana', E).focus(); });
  return { suz: $('.bsuz', E), liste: $('.bliste', E), ana: $('.bana', E), ara: $('#bara'), durum: m => { $('#bdur').textContent = m || ''; } };
}

/* Klavye: "/" aramaya, Esc aramayı temizler, oklar içindekilerde gezer. Bir kez bağlanır. */
export function klavye() {
  document.addEventListener('keydown', e => {
    const h = e.target, yazi = h.closest && h.closest('input,textarea,select'), a = $('#bara');
    if (e.key === '/' && !yazi && !e.metaKey && !e.ctrlKey && !e.altKey && a) { e.preventDefault(); $('.byan', E).scrollTop = 0; a.focus(); a.select(); return; }
    if (e.key === 'Escape' && h === a && a.value) { e.preventDefault(); a.value = ''; a.dispatchEvent(new Event('input')); return; }
    const yon = { ArrowDown: 1, ArrowUp: -1, Home: -1e9, End: 1e9 }[e.key]; if (!yon || (h === a && Math.abs(yon) > 1)) return;
    const l = $$('.bliste a', E).filter(x => x.offsetParent), i = l.indexOf(h); if (i < 0 && !(h === a && yon === 1)) return;
    e.preventDefault(); const s = i + yon; if (s < 0 && yon === -1 && a) a.focus(); else l[Math.max(0, Math.min(l.length - 1, s))].focus();
  });
}

/* İçindekiler ağacı: [{ kimlik, no, ad, ek, kisim, alt: [...] }] */
export function agac(kap, ogeler) {
  const satir = (o, alt) => { const li = oge('li'), a = oge('a'); a.href = '#' + o.kimlik; a.dataset.kimlik = o.kimlik; if (o.no) a.append(oge('span', 'no', o.no)); a.append(oge('span', 'ad', o.ad)); if (o.ek != null) a.append(oge('em', '', o.ek)); li.append(a); if (!alt && o.alt && o.alt.length) { const u = oge('ul'); o.alt.forEach(x => u.append(satir(x, true))); li.append(u); } return li; };
  const p = []; let u = null, son; ogeler.forEach(o => { if (!u || o.kisim !== son) { if (o.kisim) p.push(oge('h2', '', o.kisim)); u = oge('ul'); p.push(u); son = o.kisim; } u.append(satir(o, false)); }); kap.replaceChildren(...p);
}
export function etkin(kap, ust, alt) {
  $$('a[aria-current]', kap).forEach(a => a.removeAttribute('aria-current')); $$('li.a', kap).forEach(l => l.classList.remove('a')); const bul = k => k && $(`a[data-kimlik="${CSS.escape(k)}"]`, kap), u = bul(ust), a = bul(alt); if (u) u.parentNode.classList.add('a'); const s = a || u; if (!s) return; s.setAttribute('aria-current', 'location');
  const r = s.getBoundingClientRect(), k = kap.getBoundingClientRect(); if (r.top < k.top + 8 || r.bottom > k.bottom - 8) kap.scrollTop += r.top - k.top - k.height / 3;
}

/* ---------- düğüm ağacı -> DOM ---------- */
const ETIKET = new Set('div p h1 h2 h3 h4 h5 ul ol li dl dt dd table caption colgroup col thead tbody tr th td figure figcaption img span b strong i em code sub sup a br'.split(' '));
const TASI = ['data-i18n', 'data-i18n-html', 'data-model-gap'];
export function dugum(a) {
  if (typeof a === 'string') return document.createTextNode(a); const [ad, n] = a;
  if (ad === 'm' || ad === 'M') { const e = oge(ad === 'M' ? 'div' : 'span', 'mat', a[2]); e.dataset.tex = a[2]; return e; }
  if (!ETIKET.has(ad)) throw new Error('unknown node: ' + ad); const e = document.createElement(ad);
  if (n) {
    if (n.id) e.id = n.id; if (n.class) e.className = n.class; if (n.colspan) e.colSpan = n.colspan; if (n.rowspan) e.rowSpan = n.rowspan; if (n.w) e.style.width = n.w + '%'; if (n.no) e.append(oge('span', 'no', n.no)); if (n.alt) e.alt = n.alt; TASI.forEach(k => { if (k in n) e.setAttribute(k, n[k]); });
    if (n.href && /^(#|https:\/\/)/.test(n.href)) { e.href = n.href; if (n.href[0] !== '#') { e.target = '_blank'; e.rel = 'noopener'; } }
    if (n.gorsel) { e.loading = 'lazy'; e.src = '/yeni/kilavuz/gorsel/' + n.gorsel.split('/').map(encodeURIComponent).join('/'); }
  }
  for (const c of a.slice(2)) e.append(dugum(c)); return e;
}
/* data-i18n-html düğümlerini I18N sözlükten yazar; içindeki $..$ formül düğümüne çevrilir */
export function sozlukFormulleri(kap) {
  $$('[data-i18n-html]', kap).forEach(e => { const g = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), l = []; while (g.nextNode()) if (g.currentNode.data.includes('$')) l.push(g.currentNode); l.forEach(n => { const p = n.data.split(/\$([^$]+)\$/); if (p.length < 3) return; const d = document.createDocumentFragment(); p.forEach((x, i) => d.append(i % 2 ? dugum(['m', null, x.trim()]) : x)); n.replaceWith(d); }); });
}
export const duz = a => typeof a === 'string' ? a : a.slice(2).map(duz).join('');

/* ---------- formül dizgisi (MathJax SVG) ---------- */
let sira = Promise.resolve();
const hazirMJ = () => new Promise(ok => { const b = () => window.MathJax && window.MathJax.startup && window.MathJax.startup.promise ? window.MathJax.startup.promise.then(ok) : setTimeout(b, 30); b(); });
export function dizgi(kap) {
  const l = $$('.mat', kap).filter(e => !e.dataset.dizildi); if (!l.length) return sira;
  sira = sira.then(hazirMJ).then(() => { const k = l.filter(e => e.isConnected); k.forEach(e => { e.dataset.dizildi = '1'; e.textContent = e.tagName === 'DIV' ? `\\[${e.dataset.tex}\\]` : `\\(${e.dataset.tex}\\)`; }); return window.MathJax.typesetPromise(k); }).catch(h => console.error('MathJax', h)); return sira;
}

/* ---------- arama ---------- */
/* Aksansız küçük harf; uzunluk korunur, bulunan konum özgün metinde aynıdır. */
const esle = {}; const harf = c => esle[c] || (esle[c] = c === 'ı' || c === 'İ' ? 'i' : c.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')[0] || c);
export const yalin = s => s.replace(/[^\x00-\x7f]/g, harf).toLowerCase();
export const sozcukler = q => yalin(q).split(/\s+/).filter(Boolean);
/* Sözcük BAŞINDA arar ("ısı", "dışı"nın içinde bulunmaz); ek alan sözcük bulunur ("basinc" -> "basıncı"). */
const HARF = /[a-z0-9\u0370-\u03ff]/;
export const yeri = (y, s, i = 0) => { for (i = y.indexOf(s, i); i > 0 && HARF.test(y[i - 1]) && HARF.test(s[0]); i = y.indexOf(s, i + 1)); return i; };
export const uyar = (yalinMetin, soz) => soz.every(s => yeri(yalinMetin, s) >= 0);
/* Bulunan yerin çevresinden bir satır: <b> düğümlü parçalar */
export function alinti(metin, yalinMetin, soz, boy = 110) {
  let k = Math.min(...soz.map(s => yeri(yalinMetin, s)).filter(i => i >= 0));
  /* sözcüklerin yan yana geçtiği ilk yer varsa oradan alıntıla */
  if (soz.length > 1) for (let i = yeri(yalinMetin, soz[0]); i >= 0; i = yeri(yalinMetin, soz[0], i + 1)) if (soz.every(w => { const j = yeri(yalinMetin, w, Math.max(0, i - 24)); return j >= 0 && j < i + 60; })) { k = Math.max(0, Math.min(...soz.map(w => yeri(yalinMetin, w, Math.max(0, i - 24))))); break; }
  if (!isFinite(k)) k = 0; let a = Math.max(0, k - 34); if (a) { const b = metin.indexOf(' ', a); if (b >= 0 && b < k) a = b + 1; } const s = metin.slice(a, a + boy), y = yalinMetin.slice(a, a + boy), p = document.createDocumentFragment(); let i = 0; if (a) p.append('… ');
  while (i < s.length) { let en = -1, bo = 0; soz.forEach(w => { const j = yeri(y, w, i); if (j >= 0 && (en < 0 || j < en)) { en = j; bo = w.length; } }); if (en < 0) { p.append(s.slice(i)); break; } p.append(s.slice(i, en), oge('b', '', s.slice(en, en + bo))); i = en + bo; } if (a + boy < metin.length) p.append(' …'); return p;
}
/* Gövdede bulunanı boyar (CSS Custom Highlight; DOM değişmez). Yoksa boyama olmaz. */
export function boya(kap, soz) {
  if (!window.CSS || !CSS.highlights) return; CSS.highlights.delete('bulunan'); if (!soz.length || !kap) return; const r = [], g = document.createTreeWalker(kap, NodeFilter.SHOW_TEXT); for (let n; (n = g.nextNode());) { if (n.parentElement.closest('.mat')) continue; const y = yalin(n.data); soz.forEach(s => { for (let i = yeri(y, s); i >= 0; i = yeri(y, s, i + s.length)) { const q = new Range(); q.setStart(n, i); q.setEnd(n, i + s.length); r.push(q); } }); } if (r.length) CSS.highlights.set('bulunan', new Highlight(...r));
}
/* Sonuç listesi: [{ kimlik, ad, yer, metin, yalin }] */
export function sonucListesi(kap, kayitlar, soz) {
  const u = oge('ul', 'bson'); kayitlar.forEach(k => { const li = oge('li'), a = oge('a'); a.href = '#' + k.kimlik; a.dataset.kimlik = k.kimlik; a.append(oge('b', '', k.ad)); if (k.yer) a.append(oge('small', '', k.yer)); const p = oge('span'); p.append(alinti(k.metin, k.yalin, soz)); a.append(p); li.append(a); u.append(li); }); kap.replaceChildren(u);
}
/* Bu andan sonra kullanıcı kaydırdı ya da bastı mı? */
export function dokunus() { let v = false; const f = () => { v = true; }; ['wheel', 'pointerdown', 'keydown', 'touchmove'].forEach(o => addEventListener(o, f, { once: true, passive: true, capture: true })); return () => v; }
/* Hedefe gidilince o hedef işaretli kalır (sayfanın sonunda tepeye ulaşamasa da);
   ilk kaydırmada iş konuma göre işaretlemeye döner. */
export function sabitle(ana) { let s = null; return { koy: (ust, alt) => { s = { y: ana.scrollTop, ust, alt }; }, al: () => { if (s && Math.abs(ana.scrollTop - s.y) > 2) s = null; return s; } }; }
export const bekle = ms => new Promise(r => setTimeout(r, ms));
export const gecikmeli = (f, ms = 120) => { let t; return () => { clearTimeout(t); t = setTimeout(f, ms); }; };

/* Gövde başlığı: başlık, alt satır, eylemler */
export function basSatir(baslik, altSatir, eylemler = []) {
  const h = oge('header', 'bbas'), s = oge('div'), b = baslik instanceof Node ? baslik : oge('h1', '', baslik); b.tabIndex = -1; s.append(b); if (altSatir) s.append(altSatir instanceof Node ? altSatir : oge('p', '', altSatir)); h.append(s); if (eylemler.length) { const d = oge('div', 'beyl'); d.append(...eylemler); h.append(d); } return h;
}
export const dugme = (ad, f) => { const b = oge('button', 'dug', ad); b.type = 'button'; b.onclick = f; return b; };
export const yazdir = () => dugme(T('bl.yazdir'), () => window.print());
export { $, $$, T, TF };

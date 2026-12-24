/* Kılavuz (/yeni/kilavuz): PDF'in de derlendiği .tex kaynağından okunan metin.
   Bir seferde bir bölüm gösterilir; arama bütün kılavuzu tarar. */
import { $, $$, T, TF, E, oge, cerceve, klavye, agac, etkin, dugum, duz, dizgi, yalin, sozcukler, uyar, boya, sonucListesi, dokunus, sabitle, bekle, gecikmeli, basSatir, dugme, yazdir } from './ortak.js';

let C, B, KAYIT = [], bolum = null, q = ''; const onbellek = {};
const dil = () => window.I18N.lang === 'tr' ? 'tr' : 'en';
async function oku(d) {
  if (onbellek[d]) return onbellek[d]; const r = await fetch('/yeni/kilavuz/icerik.json?dil=' + d), g = await r.json().catch(() => null); if (!r.ok) { const e = new Error((g && g.message) || 'HTTP ' + r.status); e.yok = r.status === 404; throw e; } return (onbellek[d] = g);
}
const pdf = () => dugme(T('bl.pdfAc'), () => window.hrmaOpenUserGuide());
/* Arama kaydı: alt başlıktan alt başlığa bir parça */
function dizin() {
  KAYIT = []; B.bolumler.forEach(b => { const yer = `${b.no}. ${b.ad}`; let k = { kimlik: b.kimlik, ad: b.ad, yer: b.kisim, metin: '' }; const ekle = () => { if (k.metin.trim() || k.kimlik === b.kimlik) { k.metin = k.metin.replace(/\s+/g, ' ').trim(); k.yalin = yalin(k.ad + ' ' + k.metin); k.govde = yalin(k.metin); KAYIT.push(k); } }; b.govde.forEach(d => { if (d[0] === 'h3') { ekle(); k = { kimlik: d[1].id, ad: duz(d), yer, metin: '' }; } else k.metin += ' ' + parca(d); }); ekle(); });
}
/* tablo hücreleri ve maddeler arasında boşluk kalsın */
const parca = a => typeof a === 'string' ? a : a.slice(2).map(parca).join(/^(tr|li|p|figcaption|caption|dt|dd|td|th)$/.test(a[0]) ? '' : a[0] === 'table' || a[0] === 'tbody' || a[0] === 'thead' || a[0] === 'ul' || a[0] === 'ol' || a[0] === 'dl' ? ' ' : '') + (/^(td|th|li|p|dt|dd|caption)$/.test(a[0]) ? ' ' : '');

function iskelet() { C = cerceve({ ara: T('bl.kilavuzAra') }); SABIT = sabitle(C.ana); C.ara.value = q; C.ara.addEventListener('input', gecikmeli(() => { q = C.ara.value; ara(); })); }
function icindekiler() { agac(C.liste, [{ kimlik: 'kapak', ad: T('bl.kilavuzHakkinda') }, ...B.bolumler.map(b => ({ kimlik: b.kimlik, no: b.no, ad: b.ad, kisim: b.ek ? T('bl.ekler') : b.kisim, alt: b.alt }))]); isaretle(); }
function ara() {
  const soz = sozcukler(q); if (!soz.length) { C.durum(''); icindekiler(); boya(C.ana, []); return; }
  const s = KAYIT.filter(k => uyar(k.yalin, soz)).map(k => ({ ...k, yalin: k.govde, sira: soz.every(w => yalin(k.ad).includes(w)) ? 0 : 1 })).sort((a, b) => a.sira - b.sira); C.durum(s.length ? TF('bl.bolumBulundu', { n: s.length }) : TF('bl.bulunamadi', { q })); sonucListesi(C.liste, s, soz); boya(C.ana, soz); isaretle();
}
/* Adres iki yazımla gelir: numara (#b-9.3) ya da kaynağın kalıcı etiketi
   (#sec:hibrit, #tab:hib-temel); numara sürümden sürüme değişir, etiket değişmez. */
/* kimlikten bölüm: b-9.3, tablo-9.2, sekil-9.1 -> 9; ekler harfli */
const bolumu = k => { const m = /^(?:b|tablo|sekil)-([A-Z]|\d+)(?=[.-]|$)/.exec(k); return m && B.bolumler.find(b => b.no === m[1]); };
function kapak() {
  const g = oge('div', 'bgovde kapak'), ilk = B.kapak.filter(d => d[0] === 'p').map(dugum), kutu = B.kapak.filter(d => d[0] !== 'p').map(dugum), ad = ilk[1] ? $('b', ilk[1]).textContent : T('ui.kilavuz'), s = oge('div', 'kust'); s.append(...ilk); g.append(basSatir('HRMA ' + ad, null, [pdf()]), s, ...kutu);
  let son; B.bolumler.forEach(b => { const k = b.ek ? T('bl.ekler') : b.kisim; if (k !== son) { g.append(oge('h2', 'kkisim', k), oge('ol', 'kliste')); son = k; } const li = oge('li'), a = oge('a'); a.href = '#' + b.kimlik; a.append(oge('span', 'no', b.no), oge('span', '', b.ad)); li.append(a); g.lastChild.append(li); }); return g;
}
function govde(b) {
  const g = oge('div', 'bgovde kgovde'), h = oge('h1'); h.append(oge('span', 'no', b.no), b.ad); h.id = b.kimlik; g.append(basSatir(h, b.ek ? T('bl.ek') : b.kisim, [yazdir(), pdf()])); g.append(...b.govde.map(dugum));
  $$('table', g).forEach(t => { const k = oge('div', 'tkap'); k.tabIndex = 0; k.setAttribute('role', 'group'); const c = $('caption', t); if (c) k.setAttribute('aria-label', c.textContent); else k.setAttribute('aria-label', T('bl.tablo')); if (t.id) { k.id = t.id; t.removeAttribute('id'); } if ($$('col', t).length > 4) t.classList.add('genis'); t.replaceWith(k); k.append(t); });
  $$('figure img', g).forEach(i => { const d = oge('button', 'bgor'); d.type = 'button'; d.setAttribute('aria-label', T('bl.buyut')); i.replaceWith(d); d.append(i); d.onclick = () => buyut(i); });
  const s = B.bolumler.indexOf(b), n = oge('nav', 'bson2'); n.setAttribute('aria-label', T('bl.oncekiSonraki')); [[B.bolumler[s - 1], 'bl.onceki'], [B.bolumler[s + 1], 'bl.sonraki']].forEach(([x, k]) => { if (!x) return n.append(oge('span')); const a = oge('a'); a.href = '#' + x.kimlik; a.append(oge('small', '', T(k)), oge('b', '', `${x.no}. ${x.ad}`)); n.append(a); }); g.append(n); return g;
}
function buyut(i) { const d = oge('dialog', 'bbuyuk'), r = oge('img'), k = dugme(T('bl.kapat'), () => d.close()); r.src = i.src; r.alt = i.alt; d.append(r, k); d.addEventListener('close', () => d.remove()); d.addEventListener('click', e => { if (e.target === d || e.target === r) d.close(); }); document.body.append(d); d.showModal(); }

let altBaslik = [], SABIT;
function isaretle() { if (!bolum) return etkin(C.liste, 'kapak'); const d = SABIT.al(); if (d) return etkin(C.liste, d.ust, d.alt); let s = null; const ust = C.ana.getBoundingClientRect().top + 90; for (const h of altBaslik) { if (h.getBoundingClientRect().top <= ust) s = h.id; else break; } etkin(C.liste, bolum.kimlik, s); }
function git(odak) {
  let k; try { k = decodeURIComponent(location.hash.slice(1)); } catch (e) { k = ''; } if (k === 'icerik') return; k = B.etiketler[k] || k; const b = bolumu(k), yeni = !C.ana.firstChild || b !== bolum || C.ana.firstChild.lang !== B.dil; bolum = b || null;
  if (yeni) { const g = b ? govde(b) : kapak(); g.lang = B.dil; C.ana.replaceChildren(g); C.ana.scrollTop = 0; altBaslik = $$('h3[id]', g); const y = dokunus(); dizgi(g).then(() => bekle(60)).then(() => { if (hedef && g.isConnected && !y()) kaydir(); boya(C.ana, sozcukler(q)); }); boya(C.ana, sozcukler(q)); document.title = `${b ? b.no + '. ' + b.ad : T('ui.kilavuz')} - HRMA`; }
  const hedef = b && k !== b.kimlik && document.getElementById(k), kaydir = () => { hedef.scrollIntoView({ block: 'start' }); if (hedef.matches('h3')) SABIT.koy(b.kimlik, hedef.id); }; if (hedef) kaydir(); else C.ana.scrollTop = 0;
  if (odak) { const h = hedef && hedef.matches('h3,h4,.tkap') ? hedef : $('h1', C.ana); if (!h.hasAttribute('tabindex')) h.tabIndex = -1; h.focus({ preventScroll: true }); } isaretle();
}
/* Metin kaynağı pakette yoksa: neden + PDF; içerik uydurulmaz */
function yok(e) { const g = oge('div', 'bgovde kapak'); g.append(basSatir(T('ui.kilavuz'), null, []), oge('p', 'byok', e.yok ? T('bl.kilavuzYok') : TF('bl.okunamadi', { neden: e.message })), pdf()); C.ana.replaceChildren(g); C.liste.replaceChildren(); C.ara.closest('.bara').hidden = true; }

async function ciz(odak) { iskelet(); bolum = null; try { B = await oku(dil()); } catch (e) { document.title = `${T('ui.kilavuz')} - HRMA`; return yok(e); } dizin(); C.ana.addEventListener('scroll', isaretle, { passive: true }); if (q) ara(); else icindekiler(); git(odak); }
export async function kur() { klavye(); await ciz(false); addEventListener('hashchange', () => { if (B) git(true); }); window.I18N.onChange(() => ciz(false)); }

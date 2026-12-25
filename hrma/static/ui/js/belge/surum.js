/* Sürüm notları (/yeni/surum-notlari): /api/changelog, iki dilde. Not biçimi
   release_notes.js ile aynı dar markdown: "# ", "## ", "- ", **kalın**, *eğik*;
   ek olarak `kod` ve iç içe madde. HTML yorumlanmaz: her parça textContent. */
import { $, $$, T, TF, oge, cerceve, klavye, agac, etkin, yalin, sozcukler, uyar, boya, sonucListesi, sabitle, gecikmeli, basSatir, yazdir } from './ortak.js';

const KURULU = document.documentElement.dataset.surum;
let C, SABIT, V = null, hata = null, etk = null, q = '', KAYIT = [];
const notu = v => { const l = window.I18N.lang; return v['notes_' + l] || v.notes_en || v.notes_tr || v.notes || ''; };
const tarih = v => { if (v.unreleased === true) return T('release.status.unreleased'); if (!v.date) return T('release.status.noDate'); const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(v.date); return m ? new Date(Date.UTC(+m[1], m[2] - 1, +m[3])).toLocaleDateString(window.I18N.lang === 'tr' ? 'tr-TR' : 'en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }) : v.date; };

/* satır içi: kod, kalın, eğik */
const PARCA = /`([^`\n]+)`|\*\*([^*\n]+(?:\*(?!\*)[^*\n]+)*)\*\*|(^|[\s(])\*([^\s*](?:[^*\n]*[^\s*])?)\*(?=[\s).,;:!?]|$)/;
export function satirIci(e, s) { for (let m; (m = PARCA.exec(s));) { e.append(s.slice(0, m.index)); if (m[1] != null) e.append(oge('code', '', m[1])); else if (m[2] != null) e.append(satirIci(oge('b'), m[2])); else e.append(m[3], satirIci(oge('i'), m[4])); s = s.slice(m.index + m[0].length); } e.append(s); return e; }
/* Not gövdesi -> [düğüm]; "## " başlıkları kimlik alır. Yumuşak kırılan satır öncekine eklenir. */
export function notGovdesi(md, surum) {
  const l = []; for (const t of md.split('\n')) { const yeni = !t.trim() || t[0] === '#' || /^\s*- /.test(t), o = l[l.length - 1]; if (!yeni && o && o.trim() && o[0] !== '#') l[l.length - 1] = o.replace(/\s+$/, '') + ' ' + t.trim(); else l.push(t); }
  const d = []; let ul = null, n = 0, bas = null; for (const t of l) {
    const m = /^(\s*)- (.*)$/.exec(t); if (m) { if (!ul) { ul = oge('ul'); d.push(ul); } let k = ul; if (m[1] && ul.lastChild) { k = $('ul', ul.lastChild); if (!k) { k = oge('ul'); ul.lastChild.append(k); } } k.append(satirIci(oge('li'), m[2])); continue; } if (!t.trim()) continue; ul = null;
    if (t.startsWith('## ')) { const h = satirIci(oge('h2'), t.slice(3)); h.id = `${surum}-${++n}`; d.push(h); } else if (t.startsWith('# ')) { if (!bas && !d.length) bas = satirIci(oge('h1'), t.slice(2)); else d.push(satirIci(oge('h2'), t.slice(2))); } else d.push(satirIci(oge('p'), t));
  } return { bas, d };
}
const ozet = () => { KAYIT = []; V.forEach(v => { const { bas, d } = notGovdesi(notu(v), v.version); v.bas = [...d.filter(h => h.id)].map(h => ({ kimlik: h.id, ad: h.textContent })); let k = { kimlik: v.version, ad: 'HRMA ' + v.version, yer: tarih(v), p: bas ? [bas.textContent] : [] }; const ekle = () => { k.metin = k.p.join(' ').replace(/\s+/g, ' ').trim(); if (!k.metin) return; k.govde = yalin(k.metin); k.yalin = yalin(k.ad + ' ' + k.metin); KAYIT.push(k); }; d.forEach(e => { if (e.id) { ekle(); k = { kimlik: e.id, ad: e.textContent, yer: `HRMA ${v.version}, ${tarih(v)}`, p: [] }; } else if (e.tagName === 'UL') $$('li', e).forEach(x => k.p.push(x.firstElementChild && $('ul', x) ? [...x.childNodes].filter(y => y.tagName !== 'UL').map(y => y.textContent).join('') : x.textContent)); else k.p.push(e.textContent); }); ekle(); }); };

function sayfa() { C = cerceve({ ara: T('bl.notlardaAra'), icindekiler: T('bl.surumler') }); SABIT = sabitle(C.ana); C.ara.value = q; C.ara.addEventListener('input', gecikmeli(() => { q = C.ara.value; ara(); })); C.ana.addEventListener('scroll', isaretle, { passive: true }); }
function liste() { agac(C.liste, V.map(v => ({ kimlik: v.version, ad: v.version, ek: v.version === KURULU ? T('bl.kurulu') : tarih(v), alt: v.bas }))); isaretle(); }
function ara() { const soz = sozcukler(q); if (!soz.length) { C.durum(''); liste(); boya(C.ana, []); return; } const s = KAYIT.filter(k => uyar(k.yalin, soz)).map(k => ({ ...k, yalin: k.govde })); C.durum(s.length ? TF('bl.yerdeBulundu', { n: s.length }) : TF('bl.bulunamadi', { q })); sonucListesi(C.liste, s, soz); boya(C.ana, soz); isaretle(); }
function isaretle() { if (!etk) return; const d = SABIT.al(); if (d) return etkin(C.liste, d.ust, d.alt); let s = null; const ust = C.ana.getBoundingClientRect().top + 90; for (const h of $$('h2[id]', C.ana)) { if (h.getBoundingClientRect().top <= ust) s = h.id; else break; } etkin(C.liste, etk.version, s); }
function git(odak) {
  let k; try { k = decodeURIComponent(location.hash.slice(1)); } catch (e) { k = ''; } if (k === 'icerik') return; const v = V.find(x => x.version === k || k.startsWith(x.version + '-')) || V[0]; if (v !== etk || !C.ana.firstChild) { etk = v; const { bas, d } = notGovdesi(notu(v), v.version), g = oge('div', 'bgovde sgovde'); g.append(basSatir(bas || 'HRMA ' + v.version, tarih(v) + (v.version === KURULU ? ' · ' + T('bl.kuruluSurum') : ''), [yazdir()]), ...d); C.ana.replaceChildren(g); boya(C.ana, sozcukler(q)); document.title = `HRMA ${v.version} - ${T('ui.surumNotlari')}`; }
  const h = k !== v.version && document.getElementById(k); if (h) { h.scrollIntoView({ block: 'start' }); SABIT.koy(v.version, h.id); } else C.ana.scrollTop = 0; if (odak) { const b = h || $('h1', C.ana); b.tabIndex = -1; b.focus({ preventScroll: true }); } isaretle();
}
function ciz() {
  sayfa(); document.title = `${T('ui.surumNotlari')} - HRMA`; if (!V || !V.length) { const g = oge('div', 'bgovde'); g.append(basSatir(T('ui.surumNotlari')), oge('p', 'byok', hata ? TF('bl.okunamadi', { neden: hata }) : T('shell.releaseNotes.empty'))); C.ana.replaceChildren(g); return; } etk = null; ozet(); if (q) ara(); else liste(); git(false);
}
export async function kur() {
  klavye(); try { const r = await fetch('/api/changelog'); if (!r.ok) throw new Error('HTTP ' + r.status); V = (await r.json()).versions; } catch (e) { hata = e.message; } ciz(); addEventListener('hashchange', () => { if (V && V.length) git(true); }); window.I18N.onChange(ciz);
}

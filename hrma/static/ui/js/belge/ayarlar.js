/* Ayarlar (/yeni/ayarlar). Hiçbir ayar burada tanımlanmaz: denetimler, metinleri
   ve davranışları settings_panel.js'in kendi penceresinden alınır; pencerenin
   düğümleri bu ekranın gruplarına TAŞINIR (olay bağları yaşar). Pencereye yeni
   bir ayar eklenirse burada da çıkar. Bu dosyanın eklediği: yerleşim ve geri al. */
import { $, $$, T, TF, E, oge, cerceve, klavye, agac, etkin, basSatir, dugme } from './ortak.js';

const PENCERE = 'hrma-settings-modal';
/* Etiketi olmayan satırın sol yazısı (satırdaki düğmenin/seçicinin anahtarına göre) */
const SATIR = { 'lang.en': 'bl.ay.arayuzDili', 'shell.settings.checkNow': 'bl.ay.yeniSurum', 'shell.settings.skipReset': 'bl.ay.atlanan' };
/* Geri alınabilen kayıtlar: ad, değerin okunuşu, geri yazma */
const KAYIT = {
  hrma_lang: { ad: 'bl.ay.arayuzDili', oku: v => T('lang.' + (v || 'en')), yaz: v => window.I18N.setLang(v || 'en') },
  hrma_update_autocheck: { ad: 'shell.settings.autoCheck', oku: v => T(v === 'off' ? 'bl.kapali' : 'bl.acik'), yaz: v => { const k = $('.ay input[type=checkbox]', GRUP.updates); k.checked = v !== 'off'; k.dispatchEvent(new Event('change')); } },
  hrma_update_skip: { ad: 'bl.ay.atlanan', oku: v => v ? 'v' + String(v).replace(/^v/, '') : T('bl.yok'), yaz: () => {} }
};
const al = k => { try { return localStorage.getItem(k); } catch (e) { return null; } }, koy = (k, v) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch (e) { /* depo kapalı */ } };
const durumu = () => Object.fromEntries(Object.keys(KAYIT).map(k => [k, al(k)]));
let C, GRUP = {}, son = durumu(), YIGIN = [], not = null;

/* Pencereyi kurdurup düğümlerini alır: [{ ad, baslik, dugumler }] */
function penceredenAl() {
  window.hrmaShowSettings(); const w = document.getElementById(PENCERE), g = []; w.remove();
  for (const e of [...w.firstElementChild.children]) { if (e.style.textTransform === 'uppercase') g.push({ ad: e.dataset.i18n.replace(/^shell\.(settings\.)?/, '').replace(/\.section$/, ''), baslik: e.dataset.i18n, d: [] }); else if (g.length && e.dataset.i18n !== 'shell.close') g[g.length - 1].d.push(e); }
  if (!g.length) throw new Error('settings panel markup could not be read'); return g;
}
/* Satır içi biçem kalkar (gizlilik kalır); yerine belge.css */
const soy = e => { [e, ...$$('*', e)].forEach(x => { const gizli = x.style.display === 'none', op = x.style.opacity; x.removeAttribute('style'); if (gizli) x.style.display = 'none'; if (op && x.disabled) x.style.opacity = ''; }); return e; };
const metinSatiri = e => e.dataset.i18n && !e.firstElementChild;
function grupKur({ ad, baslik, d }) {
  const s = oge('section', 'ag ag-' + ad); s.id = 'ayar-' + ad; const h = oge('h2', '', T(baslik)); h.dataset.i18n = baslik; h.tabIndex = -1; s.append(h); const kart = oge('div', 'akart'); let satir = null;
  d.map(soy).forEach(e => {
    if (ad === 'bug') { kart.append(e); return; }
    if (satir && (metinSatiri(e) || (!e.firstElementChild && !e.textContent))) { satir.sol.append(e); return; }           // açıklama ya da durum satırı
    const r = oge('div', 'ay'), sol = oge('div', 'aysol'), sag = oge('div', 'aysag'); r.append(sol, sag); r.sol = sol; satir = r; kart.append(r);
    const kutu = $('input[type=checkbox]', e); if (kutu) { const l = $('span[data-i18n]', e); kutu.id = 'ayar-kutu-' + l.dataset.i18n.split('.').pop(); const et = oge('label', 'ayad'); et.htmlFor = kutu.id; et.append(l); kutu.setAttribute('role', 'switch'); sol.append(et); sag.append(kutu); ipucuTasi(e, et); return; }
    const kon = $('select,button', e); if (kon) { const k = kon.tagName === 'SELECT' ? kon.options[0].dataset.i18n : kon.dataset.i18n, l = oge(kon.tagName === 'SELECT' ? 'label' : 'div', 'ayad', SATIR[k] ? T(SATIR[k]) : ''); if (SATIR[k]) l.dataset.i18n = SATIR[k]; if (kon.tagName === 'SELECT') { kon.id = 'ayar-dil-secici'; l.htmlFor = kon.id; } sol.append(l); sag.append(kon); [...e.children].forEach(x => { if (!x.classList.contains('tooltip')) sol.append(x); }); ipucuTasi(e, l); return; }
    const a = $('a', e); if (a) { sag.append(a); sol.append(...e.children); return; } sol.append(e);
  });
  s.append(kart); return s;
}
/* "?" balonu, metni zaten satırın altında yazıyorsa taşınmaz (aynı cümle iki kez olmaz) */
function ipucuTasi(e, hedef) { const t = $('.tooltip', e); if (!t) return; const k = $('.tooltip-text', t).dataset.i18n; if (!/Desc$/.test(k)) hedef.append(t); }

/* ---------- geri al ---------- */
function denetle() { const y = durumu(); for (const k in KAYIT) if (y[k] !== son[k] && KAYIT[k].oku(y[k]) !== KAYIT[k].oku(son[k])) YIGIN.push({ k, eski: son[k], yeni: y[k] }); son = y; goster(); }
function goster() { if (!not) return; const s = YIGIN[YIGIN.length - 1]; $('span', not).textContent = s ? TF('bl.ay.degisti', { ad: T(KAYIT[s.k].ad), eski: KAYIT[s.k].oku(s.eski), yeni: KAYIT[s.k].oku(s.yeni) }) : ''; $('button', not).disabled = !s; }
function geriAl() { const s = YIGIN.pop(); if (!s) return; const { yaz } = KAYIT[s.k]; if (s.k === 'hrma_update_skip') { koy(s.k, s.eski); yenile('updates'); } else { yaz(s.eski); if (s.eski === null) koy(s.k, null); } son = durumu(); goster(); }
/* Bir grubu pencereden yeniden kurar (durum satırları güncel değeri okusun) */
function yenile(ad) { const g = grupKur(penceredenAl().find(x => x.ad === ad)); GRUP[ad].replaceWith(g); GRUP[ad] = g; }

function sayfa() {
  C = cerceve({ icindekiler: T('ui.ayarlar') }); not = oge('div', 'bgeri'); const s = oge('span'); s.setAttribute('role', 'status'); not.append(s, dugme(T('ui.geriAl'), geriAl));
  const g = oge('div', 'bgovde agovde'), h = oge('h1', '', T('ui.ayarlar')); g.append(basSatir(h, T('bl.ay.aninda'), [not]), ...Object.values(GRUP)); C.ana.replaceChildren(g);
  agac(C.liste, Object.entries(GRUP).map(([, x]) => ({ kimlik: x.id, ad: $('h2', x).textContent }))); C.ana.addEventListener('scroll', izle, { passive: true }); document.title = `${T('ui.ayarlar')} - HRMA`; goster(); izle();
}
function izle() { const l = Object.values(GRUP), ust = C.ana.getBoundingClientRect().top + 120; let s = l[0]; l.forEach(x => { if (x.getBoundingClientRect().top <= ust) s = x; }); if (C.ana.scrollTop + C.ana.clientHeight >= C.ana.scrollHeight - 2 && C.ana.scrollTop > 0) { const h = GRUP[location.hash.slice(6)]; s = h || l[l.length - 1]; } etkin(C.liste, s.id); }
function git(odak) { const x = GRUP[location.hash.replace(/^#ayar-/, '')]; if (!x) return; x.scrollIntoView({ block: 'start' }); if (odak) $('h2', x).focus({ preventScroll: true }); izle(); }
export async function kur() {
  penceredenAl().forEach(g => { GRUP[g.ad] = grupKur(g); }); sayfa(); klavye(); git(false); addEventListener('hashchange', () => git(true));
  for (const o of ['click', 'change']) document.addEventListener(o, () => setTimeout(denetle)); window.I18N.onChange(() => { const y = C.ana.scrollTop; sayfa(); window.I18N.applyTo(C.ana); C.ana.scrollTop = y; const d = $('#ayar-dil-secici'); if (d) d.focus({ preventScroll: true }); });
}

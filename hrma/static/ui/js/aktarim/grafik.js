/* Rapora ve grafik PDF'ine giden çizimler.

   1) raporGrafikleri: katı ve sıvının teknik ve tam raporu, eski sayfanın
      ekrana çizdiği Plotly figürlerini taşır. O figürleri kuran kod eski
      sayfanın içindedir; ikinci kopyası yazılmadı. Eski sayfa, yalnız çizim
      betikleriyle, görünmeyen bir çerçevede açılır; hesap isteğinin yerine
      EKRANDAKİ yanıt verilir ve sayfanın kendi exportPDF işlevinin kurduğu
      "charts" dizisi alınır. Çerçeveden dışarı istek gitmez, tarayıcı deposuna
      yazılmaz. Eski sayfa kaldırılacaksa önce figür kodu buraya taşınmalıdır.
   2) sonucGrafikleri: yanıtın kendi figürleri (plots.*), grafik PDF'i için. */
import { T } from '../cekirdek.js';

const SAYFA = { kati: { yol: '/solid', hesap: '/calculate_solid', islev: 'calculateSolid' }, sivi: { yol: '/liquid', hesap: '/calculate_liquid', islev: 'calculateLiquid' } };
const GEREKLI = /\/(i18n[a-z_]*|units_constants|reject_body|analysis_dock|field_help|chart_captions|hud|plotly-[\d.]+\.min|plotly_dark|propellant_catalog|materials_catalog|openrocket_kose)\.js$/;   /* openrocket_kose: sayfanın sağ boşluğunu, dolayısıyla çizim genişliğini belirler */
const SURE = 45000, ADIM = 150, DURGUN = 5;

/* çerçevede ilk koşan betik: ağ, depo ve konsol kapalı */
const BEKCI = `(() => { const O = window.__aktarim = { hesap: null, yanit: null, govde: null }, bekle = () => new Promise(() => {});
  window.fetch = (u, s) => { const y = new URL(String(u && u.url || u), document.baseURI).pathname; if (y === O.hesap) return Promise.resolve(new Response(O.yanit, { status: 200, headers: { 'Content-Type': 'application/json' } })); if (y.startsWith('/api/export-pdf/')) O.govde = s.body; return bekle(); };
  XMLHttpRequest.prototype.send = () => {}; Storage.prototype.setItem = Storage.prototype.removeItem = Storage.prototype.clear = () => {};
  ['log', 'info', 'warn', 'error'].forEach(k => { console[k] = () => {}; }); addEventListener('error', e => e.preventDefault()); addEventListener('unhandledrejection', e => e.preventDefault()); })();`;

export const raporGrafigiGerekli = (tur, rapor) => !!SAYFA[tur] && rapor !== 'summary';

export async function raporGrafikleri(tur, y, isaret) {
  const S = SAYFA[tur], r = await fetch(S.yol, { signal: isaret }); if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + S.yol);
  const d = new DOMParser().parseFromString(await r.text(), 'text/html');
  d.querySelectorAll('script[src]').forEach(e => { if (!GEREKLI.test(new URL(e.getAttribute('src'), location.href).pathname)) e.remove(); });
  const b = d.createElement('script'); b.textContent = BEKCI; d.head.prepend(b);
  const c = document.createElement('iframe'); c.tabIndex = -1; c.setAttribute('aria-hidden', 'true');
  /* pencere boyunda ve ekran dışında: Plotly eksen payını çizim alanının genişliğinden hesaplar */
  c.style.cssText = `position:fixed;left:-20000px;top:0;border:0;visibility:hidden;width:${innerWidth}px;height:${innerHeight}px`;
  const uyu = () => new Promise((t, h) => { const z = setTimeout(t, ADIM); if (isaret) isaret.addEventListener('abort', () => { clearTimeout(z); h(isaret.reason); }, { once: true }); });
  try {
    c.srcdoc = '<!DOCTYPE html>' + d.documentElement.outerHTML; await new Promise(t => { c.addEventListener('load', t, { once: true }); document.body.append(c); });
    const w = c.contentWindow, O = w.__aktarim, son = Date.now() + SURE; O.hesap = S.hesap; O.yanit = JSON.stringify(y);
    if (typeof w[S.islev] !== 'function' || typeof w.exportPDF !== 'function') throw new Error(S.yol + ': ' + S.islev + ' / exportPDF');
    await w[S.islev](); if (!w.currentResults) throw new Error(S.yol + ': ' + S.islev);
    /* sayfa çizimi bitirene kadar: çizilmiş figür sayısı art arda değişmesin */
    for (let n = -1, k = 0; k < DURGUN;) { if (Date.now() > son) throw new Error(T('ui.ak.grafikSure')); await uyu(); const m = [...w.document.querySelectorAll('.js-plotly-plot')].filter(e => e._fullLayout).length; k = m === n && m > 0 ? k + 1 : 0; n = m; }
    w.exportPDF('technical'); if (typeof O.govde !== 'string') throw new Error(S.yol + ': exportPDF');
    return JSON.parse(O.govde).charts;
  } finally { c.remove(); }
}

/* yanıttaki figürler: [anahtar, figür JSON metni]; çözülemeyen figür listeye girmez */
export function sonucGrafikleri(y) {
  return Object.entries((y && y.plots) || {}).filter(([, v]) => { if (typeof v !== 'string' || !v) return false; try { const f = JSON.parse(v); return Array.isArray(f.data) && f.data.length > 0; } catch (e) { return false; } });
}

/* Tek zaman: sürgü, olay işaretleri ve altı grafik aynı örneğe bağlıdır.
   Zaman örnek dizinidir (ara değer üretilmez); gösterilen her sayı yanıtın o
   örneğidir. Oynatma gerçek uçuş süresini tarar, hızı yazılıdır. */
import { $, $$, T, TF, esc, nf, say } from '../cekirdek.js';
import { grafik } from '../grafik.js';
import { enYakin } from './model.js';

/* id, birim, basamak, çarpan */
export const NICELIK = [['h', 'km', 2, 1e-3], ['v', 'm/s', 0, 1], ['mach', '', 2, 1], ['a', 'm/s²', 0, 1], ['alfa', '°', 1, 1], ['marj', 'kal', 2, 1]];
const HIZLAR = [1, 5, 20, 60];
const birim = b => b === 'kal' ? T('ui.uc.kal') : b;
export function zamanKur(kap, onAn) {
  let S = null, i = 0, OL = [], oynar = 0, kat = 1, son = 0, tz = null, YOK = {};
  const oku = (k, j) => { const [, br, d, c] = NICELIK.find(q => q[0] === k), b = birim(br), v = S[k] && S[k][j]; return v == null ? '–' : nf(v * c, d) + (b ? (b === '°' ? '' : ' ') + b : ''); };
  function kabuk() {
    kap.innerHTML = `<div class="uc-zam"><button type="button" class="uc-oyna" aria-pressed="false"></button><button type="button" class="uc-kat"></button><div class="uc-cub"><div class="uc-ol"></div><input type="range" min="0" step="any"><div class="uc-uc"><span></span><span></span></div></div><output class="uc-t"></output></div><div class="uc-gr">${NICELIK.map(([k]) => `<figure data-k="${k}"><header><h3></h3><b></b></header><div class="g"></div></figure>`).join('')}</div>`;
    $('.uc-oyna', kap).onclick = () => oynar ? dur() : oynat(); $('.uc-kat', kap).onclick = () => { kat = HIZLAR[(HIZLAR.indexOf(kat) + 1) % HIZLAR.length]; yazKat(); };
    const r = $('input', kap); r.oninput = () => { dur(); git(enYakin(S.t, +r.value)); }; r.onkeydown = e => { const d = { ArrowRight: 1, ArrowLeft: -1, ArrowUp: 1, ArrowDown: -1 }[e.key]; if (!d) return; e.preventDefault(); dur(); git(Math.max(0, Math.min(S.t.length - 1, i + d))); };
    $('.uc-ol', kap).onclick = e => { const b = e.target.closest('button'); if (b) { dur(); git(enYakin(S.t, +b.dataset.t)); } };
  }
  const yazKat = () => { const b = $('.uc-kat', kap); b.textContent = kat + '×'; b.setAttribute('aria-label', TF('ui.uc.hizKat', { k: kat })); b.title = TF('ui.uc.hizKat', { k: kat }); };
  function yazOyna() { const b = $('.uc-oyna', kap); b.innerHTML = oynar ? '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 3h3v10H4zM9 3h3v10H9z" fill="currentColor"/></svg>' : '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.6v10.8L13 8z" fill="currentColor"/></svg>'; b.setAttribute('aria-pressed', String(!!oynar)); b.setAttribute('aria-label', T(oynar ? 'ui.uc.durdur' : 'ui.uc.oynat')); }
  function adim(z) { if (!oynar) return; const t = tz + (z - son) / 1000 * kat, u = S.t[S.t.length - 1]; son = z; tz = t; if (t >= u) { git(S.t.length - 1); dur(); return; } git(enYakin(S.t, t)); oynar = requestAnimationFrame(adim); }
  function oynat() { if (!S) return; if (i >= S.t.length - 1) git(0); tz = S.t[i]; son = performance.now(); oynar = requestAnimationFrame(adim); yazOyna(); }
  function dur() { if (!oynar) return; cancelAnimationFrame(oynar); oynar = 0; yazOyna(); }
  function git(j, zorla) { if (!S || (j === i && !zorla)) return; i = j; const t = S.t[i], r = $('input', kap); r.value = t; r.setAttribute('aria-valuetext', nf(t, 2) + ' s'); r.style.setProperty('--p', (100 * (t - S.t[0]) / ((S.t[S.t.length - 1] - S.t[0]) || 1)).toFixed(2) + '%'); $('.uc-t', kap).textContent = nf(t, 2) + ' s';
    NICELIK.forEach(([k]) => { const f = $(`[data-k=${k}]`, kap), g = $('.g', f); $('b', f).textContent = S[k] ? oku(k, i) : ''; if (g._izle) g._izle(i); }); onAn(i); }
  function olayYaz() {
    const e = $('.uc-ol', kap), a = S.t[0], u = S.t[S.t.length - 1] - a || 1, W = e.clientWidth || 600; let son1 = -1e9, son2 = -1e9; e.innerHTML = '';
    const birlik = []; OL.filter(o => o.t >= a && o.t <= a + u).forEach(o => { const q = birlik[birlik.length - 1]; if (q && (o.t - q.t) / u < .012) q.ad += ', ' + T('ui.uc.o.' + o.id).toLocaleLowerCase(window.I18N.lang); else birlik.push({ id: o.id, t: o.t, ad: T('ui.uc.o.' + o.id) }); });
    birlik.forEach(o => { const b = document.createElement('button'), p = (o.t - a) / u; b.type = 'button'; b.dataset.t = o.t; b.dataset.o = o.id; b.style.left = (100 * p).toFixed(3) + '%'; const s = document.createElement('span'); s.textContent = o.ad; b.append(s); b.title = `${s.textContent}, ${nf(o.t, 2)} s`; e.append(b); const g = s.offsetWidth, x = p * W, sol = p > .85 ? x - g : p < .08 ? x : x - g / 2; if (p > .85) b.classList.add('sg'); else if (p < .08) b.classList.add('sl'); if (sol > son1 + 10) son1 = sol + g; else if (sol > son2 + 10) { b.classList.add('ust2'); son2 = sol + g; } else b.classList.add('adsiz'); });
  }
  const api = {
    git, dur, an: () => i, seri: () => S,
    koy(seri, ol, yok, an) {
      dur(); S = seri; OL = ol; YOK = yok || {}; if (!kap.firstChild) kabuk(); yazOyna(); yazKat(); const u = S.t[S.t.length - 1], r = $('input', kap); r.min = S.t[0]; r.max = u; r.setAttribute('aria-label', T('ui.uc.zaman')); const uc = $$('.uc-uc span', kap); uc[0].textContent = nf(S.t[0], 0) + ' s'; uc[1].textContent = nf(u, 1) + ' s'; olayYaz(); api.ciz(); i = -1; git(an == null ? 0 : enYakin(S.t, an), true);
    },
    ciz() {
      if (!S) return; NICELIK.forEach(([k, br, , c]) => { const b = birim(br); const f = $(`[data-k=${k}]`, kap), g = $('.g', f), ad = T('ui.uc.n.' + k); $('h3', f).textContent = ad; if (g._ro) g._ro.disconnect(); g.onkeydown = null; if (!S[k]) { g.className = 'g yok'; g.removeAttribute('style'); g.removeAttribute('tabindex'); g._izle = null; g.textContent = YOK[k] || T('ui.uc.nedenYok'); return; }
        g.textContent = ''; const y = S[k].map(v => v == null ? null : v * c), ref = OL.filter(o => ['sonme', 'q', 'tepe'].includes(o.id)).map(o => ({ x: o.t, ad: '' })), dolu = y.some(v => v != null); if (!dolu) { g.className = 'g yok'; g.textContent = T('ui.uc.kesik'); return; }
        grafik(g, { x: S.t, y, xl: '', yl: '', h: 122, pad: { t: 8, r: 10, b: 24, l: 46 }, renk: k === 'marj' || k === 'alfa' ? '#ffa63d' : '#eef3f5', ref, ekY: k === 'marj' ? [1] : k === 'h' || k === 'v' ? [0] : [], xd: [S.t[0], S.t[S.t.length - 1]], onSec: j => { dur(); git(j); } }); g.classList.add('g'); g.setAttribute('aria-label', TF('ui.okTus', { ad: ad + (b ? ` (${b})` : '') })); });
      olayYaz();
    }
  };
  return api;
}
export { esc, say };

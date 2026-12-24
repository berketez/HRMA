/* Çizgi grafiği: veri noktasına yapışan imleç, ok tuşlarıyla gezinme.
   Seride null nokta boşluktur; üstünden çizgi çekilmez. */
import { $, nf, esc, TF, gunesP, yildizP } from './cekirdek.js';
function tikler(a, b, n) { const r = (b - a) / n, p = Math.pow(10, Math.floor(Math.log10(r))), m = r / p, s = (m < 1.5 ? 1 : m < 3 ? 2 : m < 7 ? 5 : 10) * p, o = []; for (let v = Math.ceil(a / s - 1e-9) * s; v <= b + s * 1e-6; v += s) o.push(+v.toFixed(9)); return o; }
const ondalik = t => { const s = t.length > 1 ? Math.abs(t[1] - t[0]) : 1; return s >= 1 ? (s % 1 ? 1 : 0) : Math.min(3, Math.ceil(-Math.log10(s) - 1e-9)); };
export const enb = a => a.indexOf(Math.max(...a.filter(v => v != null)));
export function grafik(el, o) {
  const okuEl = o.okuEl; let sec = o.sec == null ? -1 : o.sec;
  const ciz = () => {
    const W = el.clientWidth, H = o.h || 300; if (!W) return; el.style.height = H + 'px';
    const p = Object.assign({ t: 26, r: 20, b: 46, l: 58 }, o.pad); if (W < 480 && (o.isaret || []).length) p.t += 18;   /* dar çizimde işaretin adı eksen başlığının altında kalır */
    const uzun = o.yl.length * 6.9 > W - p.l ? o.yl.lastIndexOf(' ', Math.floor((W - p.l) / 6.9)) : -1; if (uzun > 0) p.t += 16;   /* sığmayan eksen başlığı iki satır */
    const xd = o.xd || [Math.min(...o.x), Math.max(...o.x)], gy = o.y.filter(v => v != null);
    const a = Math.min(...gy, ...(o.ekY || [])), b = Math.max(...gy, ...(o.ekY || [])), pay = (b - a) * .07 || Math.abs(b) * .01 || 1, yd = [a - pay, b + pay];
    const X = o.xpx || (v => p.l + (v - xd[0]) / ((xd[1] - xd[0]) || 1) * (W - p.l - p.r)), Y = v => H - p.b - (v - yd[0]) / (yd[1] - yd[0]) * (H - p.t - p.b);
    const xt = tikler(xd[0], xd[1], W < 480 ? 4 : 8), yt = tikler(yd[0], yd[1], H < 250 ? 4 : 5), dx = ondalik(xt), dy = ondalik(yt);
    let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(o.yl + ' – ' + o.xl)}">`;
    for (const v of yt) s += `<path d="M${p.l} ${Y(v).toFixed(1)}H${W - p.r}" stroke="rgba(222,238,244,.1)"/><text x="${p.l - 14}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${nf(v, dy)}</text>`;
    for (const v of xt) s += `<path d="M${X(v).toFixed(1)} ${H - p.b}v5" stroke="rgba(222,238,244,.4)"/><text x="${X(v).toFixed(1)}" y="${H - p.b + 19}" text-anchor="middle">${nf(v, dx)}</text>`;
    s += `<path d="M${p.l} ${H - p.b}H${W - p.r}" stroke="rgba(222,238,244,.4)"/><text class="ad" x="${W - p.r}" y="${H - 6}" text-anchor="end">${esc(o.xl)}</text><text class="ad" x="${p.l}" y="13">${esc(uzun > 0 ? o.yl.slice(0, uzun) : o.yl)}</text>` + (uzun > 0 ? `<text class="ad" x="${p.l}" y="29">${esc(o.yl.slice(uzun + 1))}</text>` : '');
    /* izinli bölge(ler): gölge + sınır çizgisi ve nedeni; yatay sınır; ikinci (kesikli) eğri */
    for (const g of o.bolge || []) { const a = X(Math.min(g.a, g.b)), e = X(Math.max(g.a, g.b)), [sa, sb] = g.a <= g.b ? [g.aAd, g.bAd] : [g.bAd, g.aAd]; s += `<rect class="izin" x="${a.toFixed(1)}" y="${p.t}" width="${Math.max(2, e - a).toFixed(1)}" height="${H - p.t - p.b}" fill="rgba(120,205,170,.13)"/>` + (e - a > 120 && o.izinAd ? `<text x="${((a + e) / 2).toFixed(1)}" y="${p.t + 15}" text-anchor="middle">${esc(o.izinAd)}</text>` : ''); [[a, sa, 'end', -8], [e, sb, 'start', 8]].forEach(([x, m, an, dx]) => { if (!m) return; const ic = an === 'start' ? W - p.r - x < 118 : x - p.l < 118; s += `<path d="M${x.toFixed(1)} ${p.t}V${H - p.b}" stroke="#ff9a8f" stroke-width="1.5"/><text class="im" x="${(x + (ic ? -dx : dx)).toFixed(1)}" y="${p.t + 34}" text-anchor="${ic ? (an === 'start' ? 'end' : 'start') : an}">${esc(m)}</text>`; }); }
    for (const q of o.yatay || []) s += `<path d="M${p.l} ${Y(q.y).toFixed(1)}H${W - p.r}" stroke="#ff9a8f" stroke-width="1.5" stroke-dasharray="6 4"/><text class="im" x="${p.l + 8}" y="${(Y(q.y) - 8).toFixed(1)}">${esc(q.ad)}</text>`;
    if (o.cizgi2) { let k = 'M', w = '', u = null; o.x.forEach((v, i) => { const q = o.cizgi2.y[i]; if (q == null) { k = 'M'; return; } w += k + X(v).toFixed(1) + ' ' + Y(q).toFixed(1); k = 'L'; u = u || [X(v), Y(q)]; }); if (u) s += `<path d="${w}" fill="none" stroke="${o.cizgi2.renk}" stroke-width="1.5" stroke-dasharray="6 4"/><text x="${(u[0] + 8).toFixed(1)}" y="${(u[1] - 9).toFixed(1)}">${esc(o.cizgi2.ad)}</text>`; }
    for (const r of o.ref || []) if (r.x >= xd[0] && r.x <= xd[1]) { const sg = X(r.x) > W - p.r - 130; s += `<path d="M${X(r.x).toFixed(1)} ${p.t}V${H - p.b}" stroke="#aeb0b5" stroke-width="1.5" stroke-dasharray="6 4"/><text class="im" x="${(X(r.x) + (sg ? -8 : 8)).toFixed(1)}" y="${H - p.b - 12}" text-anchor="${sg ? 'end' : 'start'}">${esc(r.ad)}</text>`; }
    if (o.duz) s += `<path d="M${X(o.duz.a).toFixed(1)} ${Y(o.duz.y).toFixed(1)}H${X(o.duz.b).toFixed(1)}" stroke="${o.renk}" stroke-width="2" stroke-dasharray="2 5" stroke-linecap="round"/><text class="im" x="${((X(o.duz.a) + X(o.duz.b)) / 2).toFixed(1)}" y="${(Y(o.duz.y) + (Y(o.duz.y) < p.t + 26 ? 21 : -11)).toFixed(1)}" text-anchor="middle">${esc(X(o.duz.b) - X(o.duz.a) < 230 ? o.duz.kisa : o.duz.ad)}</text>`;
    let kalem = 'M', yol = ''; o.x.forEach((v, i) => { if (o.y[i] == null) { kalem = 'M'; return; } yol += kalem + X(v).toFixed(1) + ' ' + Y(o.y[i]).toFixed(1); kalem = 'L'; });
    s += `<path d="${yol}" fill="none" stroke="${o.renk || '#eef3f5'}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    if (o.x.length < 30) s += o.x.map((v, i) => o.y[i] == null ? '' : `<circle cx="${X(v).toFixed(1)}" cy="${Y(o.y[i]).toFixed(1)}" r="2.3" fill="${o.renk || '#eef3f5'}"/>`).join('');
    for (const m of o.isaret || []) { const x = X(m.x), y = Y(m.y), [ax, ay, an] = m.yer || [12, -12, 'start']; s += (m.tip === 'gunes' ? gunesP : yildizP)(+x.toFixed(1), +y.toFixed(1)) + `<text class="im" x="${(x + ax).toFixed(1)}" y="${(y + ay).toFixed(1)}" text-anchor="${an}">${esc(m.ad)}</text>`; }
    s += `<g class="imlec"></g><rect x="${p.l - 6}" y="${p.t}" width="${Math.max(0, W - p.l - p.r + 12)}" height="${Math.max(0, H - p.t - p.b)}" fill="transparent"/></svg>`; el.innerHTML = s;
    const im = $('.imlec', el), svg = el.firstChild;
    const goster = i => { if (i < 0 || o.y[i] == null) { im.innerHTML = ''; return; } im.innerHTML = `<path d="M${X(o.x[i]).toFixed(1)} ${p.t}V${H - p.b}" stroke="rgba(222,238,244,.55)"/><circle cx="${X(o.x[i]).toFixed(1)}" cy="${Y(o.y[i]).toFixed(1)}" r="5" fill="#000" stroke="#eef3f5" stroke-width="2"/>`; };
    el._goster = goster; goster(sec);
    svg.onpointermove = svg.onpointerdown = e => { const r = svg.getBoundingClientRect(), mx = e.clientX - r.left; let b = 0, d = 1e9; o.x.forEach((v, i) => { const q = Math.abs(X(v) - mx); if (q < d && o.y[i] != null) { d = q; b = i; } }); el._sec(b); };
  };
  /* dışarıdan izleme (sürgü): imleç ve okuma, onSec çağrılmadan */
  el._izle = i => { sec = i; el._goster && el._goster(i); if (okuEl && o.oku) okuEl.innerHTML = o.oku(i); };
  el._sec = i => { if (i === sec) return; sec = i; el._goster && el._goster(i); if (okuEl && o.oku) okuEl.innerHTML = o.oku(i); if (o.onSec) o.onSec(i); };
  el.className = 'graf'; el.tabIndex = 0; el.setAttribute('aria-label', TF('ui.okTus', { ad: o.yl }));
  el.onkeydown = e => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!d) return; e.preventDefault(); let i = sec < 0 ? 0 : sec + d; while (i >= 0 && i < o.y.length && o.y[i] == null) i += d; if (i >= 0 && i < o.y.length) el._sec(i); };
  if (okuEl) okuEl.innerHTML = o.oku && sec >= 0 ? o.oku(sec) : '';
  if (el._ro) el._ro.disconnect(); let w0 = 0; el._ro = new ResizeObserver(() => { if (el.clientWidth !== w0) { w0 = el.clientWidth; ciz(); } }); el._ro.observe(el); ciz();
}

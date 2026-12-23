/* Girdaplı ve çarpışan jetli enjektör elemanının çizimi.
   Ölçüler çözücünün yayımladığı eleman geometrisidir (injector bloğu ya da
   /api/injector-design yanıtı), ölçek tektir. Yayımlanmayan ölçü (girdap
   odasının boyu, plaka kalınlığı) kırık çizgiyle bırakılır. */
import { T, nf, say, esc, RAD } from '../cekirdek.js';
import { esnek, RENK } from './cizimler.js';
const f = v => v.toFixed(1), METAL = '#3a3e43', KENAR = '#9aa0a6', SIVI = '#0d5e74', INCE = 'rgba(222,238,244,.55)', EKSEN = 'rgba(222,238,244,.35)';
const etk = (x, y, a, b, an = 'start') => `<text class="im" x="${f(x)}" y="${f(y)}" text-anchor="${an}">${esc(a)}</text>` + (b ? `<text class="ad" x="${f(x)}" y="${f(y + 16)}" text-anchor="${an}">${esc(b)}</text>` : '');
const kirik = (x, y0, y1) => { const a = (y1 - y0) / 6; return `<path d="M${f(x)} ${f(y0)}l5 ${f(a)}l-10 ${f(a)}l10 ${f(a)}l-10 ${f(a)}l10 ${f(a)}l-5 ${f(a)}" fill="none" stroke="${KENAR}" stroke-width="1.4"/>`; };

/* yanıt → çizim ölçüleri; biri eksikse null (çizim yapılmaz) */
export const girdapOlcu = i => i && say(i.swirl_chamber_diameter) && say(i.exit_orifice_diameter) && say(i.film_thickness_mm) && say(i.spray_half_angle_deg) ? { D: i.swirl_chamber_diameter, d: i.exit_orifice_diameter, t: i.film_thickness_mm, a: i.spray_half_angle_deg, n: i.n_slots, w: i.slot_width, h: i.slot_height, X: i.air_core_ratio_X, el: i.n_elements } : null;
export const carpisanOlcu = i => i && say(i.hole_diameter) && say(i.impingement_angle_deg) && say(i.impingement_distance) ? { d: i.hole_diameter, a: i.impingement_angle_deg, L: i.impingement_distance, n: i.n_pairs } : null;

export const girdap = (el, g) => esnek(el, 320, (w, H) => {
  const dar = w < 620, cy = H / 2 + 6, k = Math.min((H - 84) / (g.D * 1.5), (dar ? w * .2 : w * .16) / g.D), R = g.D / 2 * k, r = g.d / 2 * k, t = g.t * k, et = Math.max(7, R * .22), x0 = dar ? 18 : 46, xs = x0 + (dar ? R * 1.1 : R * 1.7), xo = xs + R * .8, xp = xo + r * 1.4, L = Math.min(dar ? w - xp - 20 : w * .24, (H / 2 - 34 - r) / Math.tan(Math.max(8, g.a) * RAD)), dy = L * Math.tan(g.a * RAD);
  let s = ''; for (const y of [-1, 1]) { const Y = v => f(cy + y * v);
    s += `<path d="M${f(x0)} ${Y(R)}H${f(xs)}L${f(xo)} ${Y(r)}H${f(xp)}V${Y(R + et)}H${f(x0)}Z" fill="${METAL}" stroke="${KENAR}" stroke-width="1.2"/>`;
    s += `<path data-film d="M${f(x0)} ${Y(R)}H${f(xs)}L${f(xo)} ${Y(r)}H${f(xp)}V${Y(r - t)}H${f(xo - t * .4)}L${f(xs)} ${Y(Math.max(r - t, R - t * 1.5))}H${f(x0)}Z" fill="${SIVI}"/>`;
    s += `<path data-koni d="M${f(xp)} ${Y(r)}L${f(xp + L)} ${Y(r + dy)}L${f(xp + L)} ${Y(r - t + dy)}L${f(xp)} ${Y(r - t)}Z" fill="${RENK.soguk}" opacity=".62"/>`; }
  s += kirik(x0, cy - R - et, cy + R + et) + `<path d="M${f(x0 - 12)} ${f(cy)}H${f(xp + L + 14)}" stroke="${EKSEN}" stroke-dasharray="12 4 3 4"/>`;
  const ra = Math.min(L * .62, 74), ax = xp + ra * Math.cos(g.a * RAD), ay = cy - r - ra * Math.sin(g.a * RAD); s += `<path d="M${f(xp)} ${f(cy - r)}H${f(xp + ra + 8)}" stroke="${INCE}" stroke-dasharray="3 4"/><path d="M${f(xp + ra)} ${f(cy - r)}A${f(ra)} ${f(ra)} 0 0 0 ${f(ax)} ${f(ay)}" fill="none" stroke="${INCE}"/>` + etk(xp + ra + 12, cy - r - Math.min(ra, dy) * .32, nf(g.a, 0) + '°', dar ? '' : T('ui.h.d.yariAci'));
  s += etk(x0, 22, `Ø${nf(g.D, 2)} mm`, T('ui.h.ec.oda')) + `<path d="M${f(x0 + 16)} 44V${f(cy - R)}" stroke="${INCE}"/>`; s += `<path d="M${f(xp - r * .5)} ${f(cy + r)}V${H - 34}" stroke="${INCE}"/>` + etk(xp - r * .5 + 7, H - 28, `Ø${nf(g.d, 2)} mm`, `${T('ui.h.ec.cikis')}, ${T('ui.h.d.film').toLowerCase()} ${nf(g.t, 2)} mm`);
  if (!dar) { /* uçtan bakış: girdap odası, teğet yarıklar, çıkış deliği, hava çekirdeği */
    const cx = w * .72, q = Math.min((H - 96) / (g.D * 1.9), w * .11 / (g.D / 2)), Q = g.D / 2 * q; if (say(g.n) && say(g.w)) for (let i = 0; i < g.n; i++) { const b = i / g.n * 360, u = g.w * q; s += `<g transform="rotate(${f(b)} ${f(cx)} ${f(cy)})" data-yarik><rect x="${f(cx - Q * .02)}" y="${f(cy - Q)}" width="${f(Q * 1.5)}" height="${f(u)}" fill="${SIVI}" stroke="${KENAR}" stroke-width="1"/><path d="M${f(cx + Q * 1.42)} ${f(cy - Q + u / 2)}h${f(-Q * .34)}m0 0l6 -4m-6 4l6 4" fill="none" stroke="${RENK.soguk}" stroke-width="1.5"/></g>`; }
    s += `<circle cx="${f(cx)}" cy="${f(cy)}" r="${f(Q)}" fill="${SIVI}" stroke="${KENAR}" stroke-width="1.6"/><circle cx="${f(cx)}" cy="${f(cy)}" r="${f(g.d / 2 * q)}" fill="#0a7f9a" stroke="${RENK.soguk}" stroke-width="1.4"/>` + (say(g.X) ? `<circle data-hava cx="${f(cx)}" cy="${f(cy)}" r="${f(g.d / 2 * Math.sqrt(g.X) * q)}" fill="#050607"/>` : '');
    const lx = Math.min(w - 150, cx + Q * 1.62 + 14); s += (say(g.n) && say(g.w) && say(g.h) ? etk(lx, cy - Q * .55, `${nf(g.n)} × ${nf(g.w, 2)} × ${nf(g.h, 2)} mm`, T('ui.h.ec.yarik')) : '') + (say(g.X) ? `<path d="M${f(cx)} ${f(cy)}L${f(lx - 7)} ${f(cy + Q * .5)}" stroke="${INCE}"/>` + etk(lx, cy + Q * .5 + 4, `Ø${nf(g.d * Math.sqrt(g.X), 2)} mm`, T('ui.h.ec.hava')) : ''); }
  return s; });

/* çarpışan çift: L, delik ağzından çarpışma noktasına jet boyunca serbest uzunluk; a, iki jet arasındaki tam açı */
export const carpisan = (el, g) => esnek(el, 320, (w, H) => {
  const y = g.a / 2 * RAD, ax = g.L * Math.cos(y), ay = g.L * Math.sin(y), dar = w < 620, k = Math.min((H - 96) / (2 * ay + g.d * 3), (dar ? w * .42 : w * .3) / (ax * 1.55)), x0 = dar ? 60 : w * .22, cy = H / 2, px = x0 + ax * k, dd = g.d / 2 * k, pl = Math.max(26, g.d * 2 * k), ys = ay * k, ux = Math.cos(y), uy = Math.sin(y), son = Math.min(ax * k * .9, w - px - 16);
  let s = `<path d="M${f(x0 - pl)} ${f(cy - ys - 34)}H${f(x0)}V${f(cy + ys + 34)}H${f(x0 - pl)}" fill="${METAL}"/><path d="M${f(x0)} ${f(cy - ys - 34)}V${f(cy + ys + 34)}" stroke="${KENAR}" stroke-width="1.6"/>` + kirik(x0 - pl, cy - ys - 34, cy + ys + 34); /* yelpaze: çarpışmadan sonra akım; açıklığı hesaplanmadığı için yalnız soluk çizgi */
  for (const i of [-3, -2, -1, 0, 1, 2, 3]) s += `<path d="M${f(px)} ${f(cy)}L${f(px + son)} ${f(cy + i * son * .13)}" stroke="${RENK.soguk}" stroke-width="1.6" opacity=".28" stroke-dasharray="5 6"/>`;
  for (const q of [-1, 1]) { const d = `M${f(x0 - pl)} ${f(cy + q * (ys + pl * Math.tan(y)))}L${f(px)} ${f(cy)}`; s += `<path data-jet d="${d}" stroke="${RENK.soguk}" stroke-width="${f(g.d * k + 2)}"/><path d="${d}" stroke="${SIVI}" stroke-width="${f(g.d * k)}"/>`; }
  s += `<circle cx="${f(px)}" cy="${f(cy)}" r="4.5" fill="#eef3f5"/><path d="M${f(x0 - pl - 10)} ${f(cy)}H${f(px + son)}" stroke="${EKSEN}" stroke-dasharray="12 4 3 4"/>`;
  const ra = ax * k * .5; s += `<path d="M${f(px - ra * ux)} ${f(cy - ra * uy)}A${f(ra)} ${f(ra)} 0 0 0 ${f(px - ra * ux)} ${f(cy + ra * uy)}" fill="none" stroke="${INCE}"/>`; s += etk(px - ra - 9, cy - 5, nf(g.a, 0) + '°', '', 'end');
  const ox = uy * (dd / ux + 16), oy = ux * (dd / ux + 16); s += `<path d="M${f(x0 + ox)} ${f(cy - ys - oy)}L${f(px + ox)} ${f(cy - oy)}M${f(x0 + ox - uy * 5)} ${f(cy - ys - oy + ux * 5)}l${f(uy * 10)} ${f(-ux * 10)}M${f(px + ox - uy * 5)} ${f(cy - oy + ux * 5)}l${f(uy * 10)} ${f(-ux * 10)}" stroke="${INCE}"/>` + etk((x0 + px) / 2 + ox + 12, cy - ys / 2 - oy - 14, nf(g.L, 1) + ' mm', T('ui.h.d.carpUzak'));
  s += `<path d="M${f(x0 - pl * .5)} ${f(cy + ys + pl * .5 * Math.tan(y) + dd + 4)}V${H - 34}" stroke="${INCE}"/>` + etk(x0 - pl * .5 + 8, H - 28, `Ø${nf(g.d, 2)} mm`, say(g.n) ? T('ui.h.ec.cift') + ': ' + nf(g.n) : ''); return s; });

/* Yakıt bloğunun gerçek kesiti (grain_geometry bloğu, hybrid_grain_sizing).
   Portun yanan yüzeyi çekirdeğin (ρ + w) kadar dışa ötelenmişidir
   (hybrid_port_geometry: Port = Core + yuvarlatma). SVG'de çekirdeğin
   2(ρ + w) kalınlıkta yuvarlak birleşimli çizgisi tam bu ötelemedir; ayrı bir
   geometri hesabı yapılmaz. Bütün ölçüler bloğun `dimensions` alanındadır. */
import { $, T, TF, nf, say, esc } from '../cekirdek.js';
import { esnek, RENK } from './cizimler.js';
const f = v => (+v).toFixed(3), P = (r, a) => [r * Math.cos(a), r * Math.sin(a)], yaz = p => `${f(p[0])} ${f(p[1])}`;
const daire = (x, y, r) => ({ nokta: [x, y], ro: r });
/* şekil → [{ port, cekirdek: { d | nokta }, ro, don: [°…] }] ; ölçü eksikse null */
export function cekirdekler(b) {
  const o = b.dimensions || {}, R = b.outer_diameter_mm / 2, var_ = (...k) => k.every(a => say(o[a])), tur = n => Array.from({ length: n }, (_, i) => i / n * 360), merkez = d => d > 0 ? [Object.assign({ port: 'center', don: [0] }, daire(0, 0, d / 2))] : [];
  if (!say(R)) return null;
  if (b.shape === 'single_circular') return var_('port_diameter_mm') ? [Object.assign({ port: 'center', don: [0] }, daire(0, 0, o.port_diameter_mm / 2))] : null;
  if (b.shape === 'circular_ring') return var_('count', 'port_diameter_mm', 'pitch_radius_mm') ? [Object.assign({ port: 'outer', don: tur(o.count) }, daire(o.pitch_radius_mm, 0, o.port_diameter_mm / 2)), ...merkez(o.center_diameter_mm)] : null;
  if (b.shape === 'wagon_wheel') { if (!var_('count', 'outer_radius_mm', 'spoke_thickness_mm', 'hub_radius_mm', 'fillet_radius_mm')) return null;
    const y = Math.PI / o.count, h = o.spoke_thickness_mm / 2 + o.fillet_radius_mm, R1 = o.outer_radius_mm - o.fillet_radius_mm, R2 = o.hub_radius_mm + o.fillet_radius_mm, u = y - Math.asin(h / R1); let d;
    if (o.inner_arc) { const a = y - Math.asin(h / R2); d = `M${yaz(P(R2, -a))}L${yaz(P(R1, -u))}A${f(R1)} ${f(R1)} 0 0 1 ${yaz(P(R1, u))}L${yaz(P(R2, a))}A${f(R2)} ${f(R2)} 0 0 0 ${yaz(P(R2, -a))}Z`; } else d = `M${f(h / Math.sin(y))} 0L${yaz(P(R1, -u))}A${f(R1)} ${f(R1)} 0 0 1 ${yaz(P(R1, u))}Z`;
    return [{ port: 'slice', d, ro: o.fillet_radius_mm, don: tur(o.count) }, ...merkez(o.center_diameter_mm)]; }
  if (b.shape === 'double_d') { if (!var_('outer_radius_mm', 'web_thickness_mm', 'fillet_radius_mm')) return null; const h = o.web_thickness_mm / 2 + o.fillet_radius_mm, R1 = o.outer_radius_mm - o.fillet_radius_mm, a = Math.acos(h / R1); return [{ port: 'd', d: `M${yaz(P(R1, a))}L${yaz(P(R1, -a))}A${f(R1)} ${f(R1)} 0 ${a > Math.PI / 2 ? 1 : 0} 1 ${yaz(P(R1, a))}Z`, ro: o.fillet_radius_mm, don: [0, 180] }]; }
  if (b.shape === 'star') { if (!var_('points', 'tip_radius_mm', 'valley_radius_mm', 'fillet_radius_mm')) return null;
    const n = o.points, y = Math.PI / n, uc = o.tip_radius_mm - o.fillet_radius_mm; /* çekirdek vadisi: öteleme sonrası vadi yarıçapı bloğunki olsun (star() ile aynı denklem) */
    const vadi = r => r + o.fillet_radius_mm / Math.sin(Math.atan2(uc * Math.sin(y), uc * Math.cos(y) - r)); let a = 1e-6, b2 = Math.min(o.valley_radius_mm, uc * Math.cos(y)), rv = o.valley_radius_mm; if (o.fillet_radius_mm > 0) { for (let i = 0; i < 80; i++) { rv = (a + b2) / 2; if (vadi(rv) > o.valley_radius_mm) b2 = rv; else a = rv; } }
    const l = []; for (let k = 0; k < n; k++) l.push(P(uc, 2 * y * k), P(rv, 2 * y * k + y)); return [{ port: 'star', d: 'M' + l.map(yaz).join('L') + 'Z', ro: o.fillet_radius_mm, don: [0] }]; }
  if (b.shape === 'helical') return var_('port_diameter_mm', 'helix_radius_mm', 'pitch_mm', 'starts') ? [{ port: 'helix', helis: { R: o.helix_radius_mm, P: o.pitch_mm }, ro: o.port_diameter_mm / 2, don: tur(o.starts) }] : null;
  return null;
}
/* w: port adına göre yanan web, mm */
export function portSvg(l, w, ozel) {
  return l.map(p => { const r = p.ro + (w[p.port] || 0); let s;
    if (p.nokta) s = `<circle cx="${f(p.nokta[0])}" cy="${f(p.nokta[1])}" r="${f(r)}" ${ozel}/>`;
    else if (p.d) s = `<path d="${p.d}" stroke-width="${f(2 * r)}" stroke-linejoin="round" class="kalin" ${ozel}/>`;
    else { /* helisel boru = küre süpürmesi: eksene dik kesiti, küre kesitlerinin birleşimi */ s = ''; const N = 160, F = r / p.helis.P * 2 * Math.PI; for (let i = 0; i <= N; i++) { const a = -F + 2 * F * i / N, x = p.helis.P * a / (2 * Math.PI), q = Math.sqrt(Math.max(0, r * r - x * x)); s += `<circle cx="${f(p.helis.R * Math.cos(a))}" cy="${f(p.helis.R * Math.sin(a))}" r="${f(q)}" ${ozel}/>`; } }
    return p.don.map(a => `<g transform="rotate(${f(a)})">${s}</g>`).join(''); }).join('');
}
export function taneCiz(kap, b) {
  const l = cekirdekler(b); if (!l) return false; const web = Object.fromEntries((b.ports || []).map(p => [p.name, p.web_mm])), R = b.outer_diameter_mm / 2, g = document.createElement('div'), a = document.createElement('label'); a.className = 'sur tgs'; a.innerHTML = `<div><span></span><b></b></div><input class="kaydir" type="range" min="0" max="100" value="0" id="tgWeb">`; $('span', a).textContent = T('ui.h.tg.yanan'); kap.append(g, a); g.dataset.ad = T('ui.hb.taneGeo');
  const r = $('input', a), H = 440, ciz = w => { const t = r.value / 100, k = Math.min((H - 40) / (2 * R), w * .5 / (2 * R)), dar = w < 640, x = dar ? w / 2 : w * .36, y = H / 2, sim = Object.fromEntries(Object.entries(web).map(([p, v]) => [p, v * t])), X = x + R * k + 34;
    let s = `<defs><clipPath id="tgk"><circle r="${f(R)}"/></clipPath></defs><g transform="translate(${f(x)} ${f(y)}) scale(${f(k)} ${f(-k)})"><circle r="${f(R)}" fill="#a8763b"/><g clip-path="url(#tgk)"><g fill="#6b4a24" stroke="#6b4a24" data-son>${portSvg(l, web, '')}</g><g fill="${RENK.sicak}" stroke="${RENK.sicak}">${t > 0 ? portSvg(l, Object.fromEntries(Object.entries(sim).map(([p, v]) => [p, v + .9 / k])), '') : ''}</g><g fill="#08090b" stroke="#08090b" data-simdi>${portSvg(l, sim, '')}</g></g><circle r="${f(R)}" fill="none" stroke="#c9c8c3" stroke-width="${f(1.4 / k)}"/></g>`;
    if (!dar) { const yz = (i, c, u, v) => `<rect x="${f(X)}" y="${f(76 + i * 56)}" width="14" height="14" rx="3" fill="${c}"/><text class="im" x="${f(X + 24)}" y="${f(88 + i * 56)}">${esc(u)}</text>${v ? `<text class="ad" x="${f(X + 24)}" y="${f(105 + i * 56)}">${esc(v)}</text>` : ''}`; s += `<text class="im" x="${f(X)}" y="40">Ø${nf(R * 2, 1)} mm</text><path d="M${f(x + R * k * .86)} ${f(y - R * k * .51)}L${f(X - 8)} 36" stroke="rgba(222,238,244,.45)"/>` + yz(0, '#08090b', T(t ? 'ui.h.tg.simdi' : 'ui.h.tg.ilk'), l.map(p => `${TF('ui.h.tg.portAd', { n: nf(p.don.length), ad: T('ui.h.tg.p.' + p.port) })}`).join(', ')) + yz(1, '#6b4a24', T('ui.h.tg.yanacak'), (b.ports || []).map(p => `${T('ui.h.tg.p.' + p.name)} ${nf(p.web_mm, 1)} mm`).join(', ')) + yz(2, '#a8763b', T('ui.h.tg.kalan'), say(b.residual_fuel_fraction) ? TF('ui.h.tg.kalanPay', { v: nf(b.residual_fuel_fraction * 100, 1) }) : ''); }
    return s; }, yenile = () => { r.style.setProperty('--o', r.value + '%'); $('b', a).textContent = Object.keys(web).length ? Object.entries(web).map(([, v]) => nf(v * r.value / 100, 1)).filter((v, i, q) => q.indexOf(v) === i).join(' / ') + ' mm' : ''; if (g._ro) g._ro.disconnect(); esnek(g, H, ciz); }; r.oninput = yenile; yenile(); return true;
}

/* ---------- port sınırı çokgen olarak: 3B katı, kesit düzlemi ----------
   Python tarafıyla aynı tanım: port = çekirdek ⊕ (köşe yuvarlaması + yanan
   kalınlık). Çekirdek yay ve doğrudan kurulur, dışa ötelenir, köşede yay
   girer. Halkalar [[y, z], …] mm; w: port adına göre yanan kalınlık, mm. */
const DAIRE_N = 96, YAY = Math.PI / 48;
function otele(parcalar, d) {
  const out = [], n = parcalar.length, yon = (p, son) => p.R ? (son ? p.a + p.s : p.a) + (p.s < 0 ? Math.PI : 0) : Math.atan2(-(p.b[0] - p.a[0]), p.b[1] - p.a[1]), koy = (x, y, t) => out.push([x + d * Math.cos(t), y + d * Math.sin(t)]);
  parcalar.forEach((p, i) => {
    if (p.R) { const N = Math.max(2, Math.ceil(Math.abs(p.s) / YAY)); for (let k = 0; k <= N; k++) { const t = p.a + p.s * k / N; koy(p.R * Math.cos(t), p.R * Math.sin(t), t + (p.s < 0 ? Math.PI : 0)); } } else { const t = yon(p); koy(p.a[0], p.a[1], t); koy(p.b[0], p.b[1], t); }
    const q = parcalar[(i + 1) % n], u = p.R ? [p.R * Math.cos(p.a + p.s), p.R * Math.sin(p.a + p.s)] : p.b, t0 = yon(p, 1); let f = (yon(q) - t0) % (2 * Math.PI); if (f < 0) f += 2 * Math.PI; if (f > 1e-9 && f < Math.PI + 1e-9) { const N = Math.ceil(f / YAY); for (let k = 1; k < N; k++) koy(u[0], u[1], t0 + f * k / N); }
  }); return out;
}
const kutup = (r, t) => [r * Math.cos(t), r * Math.sin(t)], cember = (x, r) => Array.from({ length: DAIRE_N }, (_, i) => { const t = 2 * Math.PI * i / DAIRE_N; return [x + r * Math.cos(t), r * Math.sin(t)]; });
const cevir = (h, n) => Array.from({ length: n }, (_, k) => { const c = Math.cos(2 * Math.PI * k / n), s = Math.sin(2 * Math.PI * k / n); return h.map(([x, y]) => [x * c - y * s, x * s + y * c]); });
function yildiz(o, d) {   /* sivri vadili çekirdek: her yönde çekirdeğe uzaklığı d olan en dış nokta */
  const n = o.points, y = Math.PI / n, uc = o.tip_radius_mm - o.fillet_radius_mm, vadi = v => { const e = [uc * Math.cos(y) - v, uc * Math.sin(y)]; return v + o.fillet_radius_mm / Math.sin(Math.atan2(e[1], e[0])); }; let a = 0, b = o.valley_radius_mm; for (let i = 0; i < 60; i++) { const m = (a + b) / 2; vadi(m) > o.valley_radius_mm ? b = m : a = m; }
  const K = Array.from({ length: 2 * n }, (_, i) => kutup(i % 2 ? a : uc, y * i)), uz = (px, py) => { let e = 1e9; for (let i = 0; i < K.length; i++) { const [ax, ay] = K[i], [bx, by] = K[(i + 1) % K.length], ux = bx - ax, uy = by - ay, t = Math.max(0, Math.min(1, ((px - ax) * ux + (py - ay) * uy) / (ux * ux + uy * uy))); e = Math.min(e, Math.hypot(px - ax - t * ux, py - ay - t * uy)); } return e; }, N = 36 * n;
  return Array.from({ length: N }, (_, i) => { const t = 2 * Math.PI * i / N; let u = o.valley_radius_mm * .5, v = o.tip_radius_mm + d + 1; for (let k = 0; k < 26; k++) { const m = (u + v) / 2; uz(...kutup(m, t)) <= d ? u = m : v = m; } return kutup(u, t); });
}
export function portHalkalari(b, w = {}) {
  const o = (b && b.dimensions) || {}, d = k => w[k] || 0, orta = o.center_diameter_mm > 0 ? [cember(0, o.center_diameter_mm / 2 + d('center'))] : [];
  if (b.shape === 'circular_ring') return [...cevir(cember(o.pitch_radius_mm, o.port_diameter_mm / 2 + d('outer')), o.count), ...orta];
  if (b.shape === 'star') return [yildiz(o, o.fillet_radius_mm + d('star'))];
  const f = o.fillet_radius_mm, R1 = o.outer_radius_mm - f;
  if (b.shape === 'double_d') { const a = Math.acos((o.web_thickness_mm / 2 + f) / R1); return cevir(otele([{ a: kutup(R1, a), b: kutup(R1, -a) }, { R: R1, a: -a, s: 2 * a }], f + d('d')), 2); }
  if (b.shape === 'wagon_wheel') {
    const y = Math.PI / o.count, h = o.spoke_thickness_mm / 2 + f, R2 = o.hub_radius_mm + f, t = y - Math.asin(h / R1), ic = R2 > h && Math.asin(h / R2) < y, g = ic ? y - Math.asin(h / R2) : 0, u = ic ? kutup(R2, -g) : [h / Math.sin(y), 0];
    return [...cevir(otele([{ a: u, b: kutup(R1, -t) }, { R: R1, a: -t, s: 2 * t }, { a: kutup(R1, t), b: [u[0], -u[1]] }, ...(ic ? [{ R: R2, a: g, s: -2 * g }] : [])], f + d('slice')), o.count), ...orta]; }
  return null;
}
/* z = d doğrusunda yakıtın kapladığı y aralıkları (kesit yüzü) */
export function yakitAraliklari(halkalar, R, d = 0) {
  const Y = Math.sqrt(Math.max(0, R * R - d * d)), bos = []; for (const h of halkalar) { const k = []; for (let i = 0, j = h.length - 1; i < h.length; j = i++) { const [ay, az] = h[j], [by, bz] = h[i]; if ((az > d) !== (bz > d)) k.push(ay + (by - ay) * (d - az) / (bz - az)); } k.sort((p, q) => p - q); for (let i = 0; i + 1 < k.length; i += 2) bos.push([k[i], k[i + 1]]); }
  bos.sort((p, q) => p[0] - q[0]); const l = []; let s = -Y; for (const [u, v] of bos) { if (u - s > .02) l.push([s, u]); s = Math.max(s, v); } if (Y - s > .02) l.push([s, Y]); return l;
}
/* yanıtta uygulanmış, kesiti dairesel olmayan düzen (yoksa null) */
export const duzen = m => { const b = m && m.grain_design && m.grain_design.port_layout; return b && b.dimensions ? b : null; };

/* Araç: ölçekli yandan görünüş (SVG) ve gövdenin ortak geometrisi. Ölçüler
   formun ve araç yanıtının metre değerleridir; motor parçaları CAD planının
   döndürme profilleridir (/api/ui/cad-plan). Burun solda, kuyruk sağda. */
import { $, T, TF, esc, nf, say } from '../cekirdek.js';
import * as K from './kose.js';

/* Burun üst profili [x, r]: eski şemanın eğrileri (sixdof_panel.js noseTopProfile) */
export function burun(tip, Ln, R, n = 36) {
  const p = []; for (let i = 0; i <= n; i++) { const u = i / n, x = u * Ln; let r; if (tip === 'conical') r = R * u; else if (tip === 'parabolic') r = R * (2 * u - u * u); else { const ro = (R * R + Ln * Ln) / (2 * R); r = Math.sqrt(Math.max(0, ro * ro - (Ln - x) ** 2)) + R - ro; } p.push([x, Math.max(0, r)]); } return p;
}
/* Formdaki gövde; kural kanadı henüz kurmadıysa kanat null (çizilmez) */
export function olcu() {
  const a = K.alan, d = a('sd_body_d'), L = a('sd_body_l'), Ln = a('sd_nose_l'); if (![d, L, Ln].every(say) || d <= 0 || L <= 0) return null;
  const f = { n: +K.eskiOge('sd_fin_count').value, cr: a('sd_fin_root'), ct: a('sd_fin_tip'), s: a('sd_fin_span'), m: a('sd_fin_sweep'), x: a('sd_fin_pos') }; if (![f.cr, f.ct, f.s, f.m].every(say) || f.s <= 0) return { d, L, Ln, tip: K.eskiOge('sd_nose_type').value, kanat: null }; if (!say(f.x)) f.x = L - f.cr; return { d, L, Ln, tip: K.eskiOge('sd_nose_type').value, kanat: f };
}
/* Tanklar: aracın kütle yerleşimindeki sıvı sütunları (kuyruktan ölçülür) */
export function tanklar(v, L) {
  const m = v && v.airframe_resolved && v.airframe_resolved.mass_layout, l = (m && m.propellant) || [];
  return l.filter(p => p.model === 'liquid_column' && [p.base_from_tail_m, p.inner_length_m, p.inner_diameter_m].every(say)).map(p => { const hac = Math.PI / 4 * p.inner_diameter_m ** 2 * p.inner_length_m, dol = say(p.loaded_kg) && say(p.density_kg_m3) ? p.loaded_kg / (p.density_kg_m3 * hac) : null; return { ad: p.key, x0: L - p.base_from_tail_m - p.inner_length_m, x1: L - p.base_from_tail_m, r: p.inner_diameter_m / 2, dolu: say(dol) ? Math.min(1, dol) : null, yuk: p.loaded_kg }; });
}
/* CAD planının araçtaki yeri: çıkış düzlemi kuyrukta. Plan yoksa motorun
   yayımlanan zarfı (çap × boy) çizilir. */
export function motorParcalari(plan, v, L) {
  const P = plan && plan.parts ? plan.parts.filter(p => p.geometry && p.geometry.profile_rz_mm) : []; if (P.length) { let a = 1e9, b = -1e9; P.forEach(p => p.geometry.profile_rz_mm.forEach(q => { a = Math.min(a, q[0]); b = Math.max(b, q[0]); })); const x0 = L - b / 1000; return { zarf: false, x0: x0 + a / 1000, parca: P.map(p => ({ id: p.part_id || p.id || '', rol: p.role || '', nokta: p.geometry.profile_rz_mm.map(q => [x0 + q[0] / 1000, q[1] / 1000]) })) }; }
  if (v && say(v.engine_od_m) && say(v.engine_length_m)) return { zarf: true, x0: L - v.engine_length_m, parca: [{ id: 'zarf', rol: 'envelope', nokta: [[L - v.engine_length_m, 0], [L - v.engine_length_m, v.engine_od_m / 2], [L, v.engine_od_m / 2], [L, 0]] }] }; return null;
}
const RENK = { propellant: '#b98a4e', grain: '#b98a4e', liner: '#c98a5e', nozzle: '#c3cad1', thermal: '#7a6f62', closure: '#dfe4e8', case: '#b3bcc4', envelope: '#6d757d' };
const renk = r => { const k = Object.keys(RENK).find(q => String(r).toLowerCase().includes(q)); return k ? RENK[k] : '#aab2ba'; };

/* s: { olcu, tanklar, motor, cg: {dolu, bos, an}, cp, yuk: {x, m} } */
export function ciz(el, s) {
  const W = el.clientWidth, H = el.clientHeight, o = s.olcu; if (!W || !H) return; if (!o) { el.innerHTML = `<p class="uc-bos">${esc(T('ui.uc.olcuEksik'))}</p>`; return; }
  const R = o.d / 2, acik = o.kanat ? R + o.kanat.s : R, sol = 34, sag = 74, ust = 84, alt = 86, k = Math.min((W - sol - sag) / o.L, (H - ust - alt) / (2 * acik)), x0 = sol + (W - sol - sag - o.L * k) / 2, y0 = ust + (H - ust - alt) / 2, X = x => x0 + x * k, Y = r => y0 - r * k, f1 = v => v.toFixed(2), P = l => l.map(([x, r]) => f1(X(x)) + ' ' + f1(Y(r))).join('L');
  const g = burun(o.tip, o.Ln, R), govde = [...g, [o.L, R], [o.L, -R], ...g.slice().reverse().map(([x, r]) => [x, -r])], ay = l => `M${P(l)}L${P(l.map(([x, r]) => [x, -r]).reverse())}Z`;
  let v = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(TF('ui.uc.cizimAd', { l: nf(o.L * 1000), d: nf(o.d * 1000) }))}" data-k="${k}" data-x0="${x0}" data-y0="${y0}"><defs><linearGradient id="ucg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#59616a"/><stop offset=".32" stop-color="#8b949d"/><stop offset=".6" stop-color="#474e55"/><stop offset="1" stop-color="#23282d"/></linearGradient><linearGradient id="uct" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#2d3439"/><stop offset=".3" stop-color="#454e55"/><stop offset="1" stop-color="#1b2024"/></linearGradient></defs>`;
  if (o.kanat) { const q = o.kanat, kn = (c, on) => { const l = [[q.x, R], [q.x + q.m, R + q.s], [q.x + q.m + q.ct, R + q.s], [q.x + q.cr, R]].map(([x, r]) => [x, r * c]); return `<path data-p="kanat" d="M${P(l)}Z" fill="${on ? '#6d767f' : '#474e55'}" stroke="#0b0d0f"/>`; }; v += q.n === 3 ? kn(1, 1) + kn(-.5, 0) : kn(1, 1) + kn(-1, 1); }
  v += `<path data-p="govde" d="M${P(govde)}Z" fill="url(#ucg)" fill-opacity=".34" stroke="#aeb6be" stroke-width="1.3" stroke-linejoin="round"/>`;
  (s.tanklar || []).forEach(t => { const a = X(t.x0), b = X(t.x1), r = t.r * k, e = Math.min(r * .5, (b - a) * .25); v += `<rect data-p="tank" data-ad="${esc(t.ad)}" x="${f1(a)}" y="${f1(y0 - r)}" width="${f1(b - a)}" height="${f1(2 * r)}" rx="${f1(e)}" fill="url(#uct)" stroke="#8f98a1"/>`; if (t.dolu != null) { const s0 = b - (b - a) * t.dolu; v += `<rect x="${f1(s0)}" y="${f1(y0 - r + 1.5)}" width="${f1(b - s0 - 1.5)}" height="${f1(2 * r - 3)}" rx="${f1(Math.min(e, (b - s0) / 2))}" fill="${/fuel/.test(t.ad) ? '#b98a4e' : '#5f9fc0'}" fill-opacity=".5"/>`; } });
  if (s.motor) s.motor.parca.forEach(p => { v += `<path data-p="motor" data-id="${esc(p.id)}" d="${s.motor.zarf ? ay(p.nokta) : `M${P(p.nokta)}ZM${P(p.nokta.map(([x, r]) => [x, -r]))}Z`}" fill="${renk(p.rol)}" fill-opacity="${s.motor.zarf ? .35 : .92}" stroke="#0b0d0f" stroke-width=".6"${s.motor.zarf ? ' stroke-dasharray="4 3"' : ''}/>`; });
  v += `<path d="M${f1(X(-.0) - 14)} ${f1(y0)}H${f1(X(o.L) + 14)}" stroke="rgba(222,238,244,.28)" stroke-dasharray="10 4 2 4"/>`;
  /* ölçüler */
  const ol = (a, b, y, m, yan) => { const c = (X(a) + X(b)) / 2, dar = X(b) - X(a) < m.length * 7.4 + 14; return `<path d="M${f1(X(a))} ${y - 5}v10M${f1(X(b))} ${y - 5}v10M${f1(X(a))} ${y}H${f1(X(b))}" stroke="rgba(222,238,244,.42)"/>` + (dar ? yan ? `<text x="${f1(yan > 0 ? X(b) + 9 : X(a) - 9)}" y="${y + 4.5}" text-anchor="${yan > 0 ? 'start' : 'end'}">${esc(m)}</text>` : '' : `<rect x="${f1(c - m.length * 3.7 - 5)}" y="${y - 9}" width="${f1(m.length * 7.4 + 10)}" height="18" fill="#000"/><text x="${f1(c)}" y="${y + 4.5}" text-anchor="middle">${esc(m)}</text>`); }; const ya = Math.min(H - 24, y0 + acik * k + 62);
  v += ol(0, o.L, ya, nf(o.L * 1000) + ' mm') + ol(0, o.Ln, ya - 24, TF('ui.uc.burunOl', { l: nf(o.Ln * 1000) }), 1); if (s.motor) v += ol(s.motor.x0, o.L, X(s.motor.x0) - X(o.Ln) < 210 && X(o.L) - X(s.motor.x0) < 118 ? ya - 48 : ya - 24, TF('ui.uc.motorOl', { l: nf((o.L - s.motor.x0) * 1000) }), -1);
  const xd = X(o.L) + 26; v += `<path d="M${f1(xd - 5)} ${f1(y0 - R * k)}h10M${f1(xd - 5)} ${f1(y0 + R * k)}h10M${f1(xd)} ${f1(y0 - R * k)}V${f1(y0 + R * k)}" stroke="rgba(222,238,244,.42)"/><text x="${f1(xd + 9)}" y="${f1(y0 + 4.5)}">Ø${nf(o.d * 1000)}</text>`;
  /* ağırlık ve basınç merkezi */
  const isa = [], cg = s.cg || {}; if (say(cg.dolu)) isa.push(['cg', cg.dolu, T('ui.uc.cgDolu'), 0]); if (say(cg.bos)) isa.push(['cg', cg.bos, T('ui.uc.cgBos'), 0]); if (say(s.cp)) isa.push(['cp', s.cp, T('ui.uc.cp'), 1]); if (s.yuk) isa.push(['yuk', s.yuk.x, T('ui.uc.yuk'), 1]);
  /* etiketler şeritlere dağılır: üst üste binen yazı yok */
  const yt = y0 - acik * k - 16, serit = []; isa.sort((a, b) => a[1] - b[1]); const yerlesik = isa.map(([t, x, ad]) => { const m = `${ad} ${nf(x, 3)} m`, w = m.length * 7.2 + 10, px = X(x), tx = Math.max(w / 2 + 4, Math.min(W - w / 2 - 4, px)); let n = 0; while (serit[n] !== undefined && serit[n] > tx - w / 2) n++; serit[n] = tx + w / 2; return { t, x, m, w, px, tx, n }; }), tav = Math.max(...yerlesik.map(q => q.n), 0), y1 = Math.max(yt, 16 + tav * 19);
  yerlesik.forEach(({ t, x, m, px, tx, n }) => { const ty = y1 - n * 19, c = t === 'cp' ? '#ffa63d' : t === 'cg' ? '#eef3f5' : '#8fd4a8';
    v += `<path d="M${f1(px)} ${f1(ty + 5)}V${f1(y0)}" stroke="${c}" stroke-opacity=".55"/>` + (t === 'cg' ? `<g data-p="cg" data-x="${x}" transform="translate(${f1(px)} ${f1(y0)})"><circle r="7" fill="#000" stroke="${c}" stroke-width="1.6"/><path d="M0 -7A7 7 0 0 1 7 0H0ZM0 7A7 7 0 0 1 -7 0H0Z" fill="${c}"/></g>` : `<circle data-p="${t}" data-x="${x}" cx="${f1(px)}" cy="${f1(y0)}" r="6" fill="#000" stroke="${c}" stroke-width="2.4"/>`); });
  yerlesik.forEach(({ t, m, tx, w, n }) => { const ty = y1 - n * 19; v += `<rect x="${f1(tx - w / 2)}" y="${f1(ty - 13)}" width="${f1(w)}" height="18" fill="#0d1012"/><text class="b" x="${f1(tx)}" y="${f1(ty)}" text-anchor="middle" style="fill:${t === 'cp' ? '#ffa63d' : t === 'cg' ? '#eef3f5' : '#8fd4a8'}">${esc(m)}</text>`; });
  if (say(cg.an)) v += `<path data-p="cgan" data-x="${cg.an}" d="M${f1(X(cg.an))} ${f1(y0 + 9)}l-5 9h10z" fill="#45e2f5"/>`;
  el.innerHTML = v + '</svg>';
}
export { $ };

/* Çalışma alanının iki kesiti: A–A tane kesiti ve eksenden geçen motor kesiti.
   Tane kesiti yanıtın ölçülerinden (tane.js), motor kesiti CAD planının
   profillerinden çizilir. Yanan kalınlık w(t) yayımlanan seriden gelir;
   gaz rengi yayımlanan yarı-1B nozul akışıdır. */
import { T, TF, nf, esc } from '../cekirdek.js';
import { MLZ, mlzAnahtar } from '../motor.js';
import { barutRengi, sayi } from './veri.js';

const TARAMA = { case: ['tKasa', 6, 45], closure: ['tKapak', 6, -45], nozzle_housing: ['tNozul', 5, 45], thermal: ['tYal', 4, -45] };
const renkCss = a => `rgb(${a.join(',')})`;
const y1 = v => v.toFixed(1);
/* malzeme dolgusu + tarama çizgisi (kesit düzlemi) */
const desen = (id, renk, a, aci) => `<pattern id="${id}" width="${a}" height="${a}" patternUnits="userSpaceOnUse" patternTransform="rotate(${aci})"><rect width="${a}" height="${a}" fill="${renk}"/><path d="M0 0V${a}" stroke="rgba(0,0,0,.42)" stroke-width="1.3"/></pattern>`;
const plParca = q => ({ material: { key: q.mlz } });

/* ---------- eksenel kesit ---------- */
export function eksenelKesit(m, tane, w, { W, H, alan, bitti }) {
  const G = m.G;
  if (!G) return '';
  const ust = 34, alt = 8, S = Math.min((W - 24) / (G.x1 - G.x0), (H - ust - alt) / (2 * G.R)), ox = (W - (G.x1 - G.x0) * S) / 2 - G.x0 * S, cy = ust + (H - ust - alt) / 2, X = x => ox + x * S, dolgu = {}, tanim = [];
  G.parcalar.forEach(q => { const k = mlzAnahtar(plParca(q)), t = TARAMA[q.rol]; if (t && !dolgu[q.ad]) { const id = t[0] + q.ad; dolgu[q.ad] = `url(#${id})`; tanim.push(desen(id, MLZ[k].renk, t[1], t[2])); } });
  tanim.push(`<pattern id="tBarut" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="7" height="7" fill="${G.taneler[0] ? barutRengi(G.taneler[0].mlz) : '#b9a58a'}"/><path d="M0 0V7" stroke="rgba(0,0,0,.2)" stroke-width="1"/></pattern>`);
  let s = '';
  /* gaz yolu: kapaktan çıkışa; renk nozul akış çözümünden (oda = ilk istasyon) */
  const A = m.AKIS[alan], rOda = Math.min(...G.parcalar.filter(q => q.rol === 'case').map(q => q.r0), G.ic[0][1]);
  const ic = [[0, rOda], [G.xg, rOda], ...G.ic], yolu = `M${ic.map(p => `${y1(X(p[0]))} ${y1(cy - p[1] * S)}`).join('L')}L${[...ic].reverse().map(p => `${y1(X(p[0]))} ${y1(cy + p[1] * S)}`).join('L')}Z`;
  if (A && !bitti) {
    const top = G.x1; tanim.push(`<linearGradient id="gGaz" gradientUnits="userSpaceOnUse" x1="${y1(X(0))}" x2="${y1(X(top))}" y1="0" y2="0"><stop offset="0" stop-color="${renkCss(A.renk(A.v[0]))}"/>${A.x.map((x, i) => `<stop offset="${((G.xg + x) / top).toFixed(4)}" stop-color="${renkCss(A.renk(A.v[i]))}"/>`).join('')}</linearGradient>`);
    s += `<path d="${yolu}" fill="url(#gGaz)"/>`;
  } else s += `<path d="${yolu}" fill="#0d0e10"/>`;
  /* katılar */
  G.parcalar.filter(q => q.rol !== 'propellant').forEach(q => { for (const i of [-1, 1]) s += `<path d="M${q.prof.map(p => `${y1(X(p[0]))} ${y1(cy - i * p[1] * S)}`).join('L')}Z" fill="${dolgu[q.ad] || '#777'}" stroke="rgba(0,0,0,.6)" stroke-width=".8"/>`; });
  /* tane: kalan barut (kesit düzleminde) */
  if (tane && tane.k) {
    const uctan = tane.g.grain_type === 'end_burner', ww = w || 0, ar = uctan ? [[-tane.Ro, tane.Ro]] : tane.araliklar(ww, true);
    G.taneler.forEach(q => {
      const a = q.x0 + (tane.on ? ww : 0), b = uctan ? q.x0 + Math.max(0, (q.x1 - q.x0) - ww) : q.x1 - (tane.arka ? ww : 0);
      if (b - a < .05) return;
      ar.forEach(([u, v]) => { s += `<rect x="${y1(X(a))}" y="${y1(cy - v * S)}" width="${y1((b - a) * S)}" height="${y1((v - u) * S)}" fill="url(#tBarut)"/>`; });
      if (w != null && !bitti) { /* yanan yüz çizgisi */
        if (uctan) s += `<path class="cep" d="M${y1(X(b))} ${y1(cy - tane.Ro * S)}V${y1(cy + tane.Ro * S)}"/>`;
        else ar.forEach(([u, v]) => { const y = []; if (v < tane.Ro - .1 || (tane.k.disYanar)) y.push(`M${y1(X(a))} ${y1(cy - v * S)}H${y1(X(b))}`); if (u > -tane.Ro + .1 || (tane.k.disYanar)) y.push(`M${y1(X(a))} ${y1(cy - u * S)}H${y1(X(b))}`); if (tane.on) y.push(`M${y1(X(a))} ${y1(cy - v * S)}V${y1(cy - u * S)}`); if (tane.arka) y.push(`M${y1(X(b))} ${y1(cy - v * S)}V${y1(cy - u * S)}`); s += `<path class="cep" d="${y.join('')}"/>`; });
      }
    });
  }
  /* eksen, A–A işareti, ölçüler */
  s += `<path d="M${y1(X(G.x0) - 8)} ${y1(cy)}H${y1(X(G.x1) + 8)}" class="eks"/>`;
  const orta = G.taneler.length ? G.taneler[Math.floor((G.taneler.length - 1) / 2)] : null;
  if (orta && W >= 420) { const xa = X((orta.x0 + orta.x1) / 2), r = G.R * S + 7; for (const i of [-1, 1]) s += `<path d="M${y1(xa)} ${y1(cy + i * r)}v${i * 6}" class="aa"/>`; s += `<text x="${y1(xa)}" y="${y1(cy - r - 11)}" text-anchor="middle" class="b">A–A</text>`; }
  const olc = (x, r, ad, b, an, dx = 0) => `<path d="M${y1(X(x))} ${y1(cy - r * S - 2)}V${y1(ust - 14)}" class="kilavuz"/><text x="${y1(X(x) + dx)}" y="${ust - 20}" text-anchor="${an}">${esc(ad)} <tspan class="sy">${esc(b)}</tspan></text>`;
  if (W >= 520) {
    /* kısa ıraksakta iki yazı üst üste binmesin: boğaz yazısı sola kayar */
    const kay = Math.min(-5, X(G.x1) - 92 - X(G.xb)); s += olc(G.xb, G.rb, T('ui.p.bogaz'), 'Ø' + nf(m.dt, 2), 'end', kay); s += olc(G.x1, G.re, T('ui.p.cikis'), 'Ø' + nf(m.de, 2), 'end'); const k = G.parcalar.find(q => q.rol === 'case'); if (k) s += `<text x="${y1(X(0))}" y="${ust - 20}">${esc(T('ui.kt.kasa'))} <tspan class="sy">Ø${nf(k.r1 * 2, 1)} × ${nf(G.x1 - G.x0, 0)} mm</tspan></text>`; }
  return `<defs>${tanim.join('')}</defs>${s}`;
}

/* ---------- A–A tane kesiti ---------- */
export const ES_ZAMAN = [0, .2, .4, .6, .8];
export function taneKesiti(m, tane, w, { S0 = 300, bitti, sade, alan } = {}) {
  if (!tane || !tane.k) return '';
  /* port gazı: seçilen alanın oda değeri (tek değer; ışınsal dağılım hesaplanmaz) */
  const A = m.AKIS[alan], gaz = A ? renkCss(A.renk(A.v[0])) : '#26282c';
  const y = m.y, th = 'thermal_analysis.heat_transfer.', ast = sayi(y, th + 'liner_thickness_mm') || 0, yal = sayi(y, th + 'insulation_thickness_mm') || 0, et = sayi(y, 'structural_analysis.case_analysis.wall_thickness_mm') || 0, Ro = tane.Ro, Rd = Ro + ast + yal + et, c = S0 / 2, S = (c - 4) / Rd, r = v => y1(v * S), kasa = MLZ[mlzAnahtar({ material: { key: y.structural_analysis && y.structural_analysis.case_analysis && y.structural_analysis.case_analysis.case_material } })].renk;
  const barut = barutRengi(y.propellant_type), uctan = tane.g.grain_type === 'end_burner', tb = m.E && m.E.tb;
  let s = `<defs>${desen('tkK', kasa, 6, 45)}<clipPath id="tkC"><circle cx="${c}" cy="${c}" r="${r(Ro)}"/></clipPath></defs>`;
  s += `<circle cx="${c}" cy="${c}" r="${r(Rd)}" fill="url(#tkK)" stroke="rgba(0,0,0,.6)"/>`;
  if (yal) s += `<circle cx="${c}" cy="${c}" r="${r(Ro + ast + yal)}" fill="#3c332d"/>`;
  if (ast) s += `<circle cx="${c}" cy="${c}" r="${r(Ro + ast)}" fill="#5b4d43"/>`;
  if (uctan) return s + `<circle cx="${c}" cy="${c}" r="${r(Ro)}" fill="${bitti ? '#0d0e10' : barut}"/>`;
  s += `<circle cx="${c}" cy="${c}" r="${r(Ro)}" fill="${bitti ? '#0d0e10' : barut}"/><g clip-path="url(#tkC)">`;
  const ww = w == null ? 0 : w;
  if (!bitti) {
    if (tane.k.disYanar && ww > 0) s += `<circle cx="${c}" cy="${c}" r="${r(Ro - ww / 2)}" fill="none" stroke="${gaz}" stroke-width="${r(ww)}"/>`;
    s += `<path d="${tane.cephe(ww, S, c, c)}" fill="${w == null ? '#0d0e10' : gaz}" fill-rule="evenodd"/>`;
    /* eş zaman çizgileri: aynı zaman aralığıyla ilerleyen cephe */
    if (w != null && tb && !sade) ES_ZAMAN.slice(1).forEach(f => { const q = tane.wAni(f * tb); if (q > ww + .15) s += `<path d="${tane.cephe(q, S, c, c)}" class="es"/>`; });
    if (w != null) s += `<path d="${tane.cephe(ww, S, c, c)}" class="cep"/>`;
  } else if (!sade) s += ES_ZAMAN.map(f => `<path d="${tane.cephe(tane.wAni(f * tb), S, c, c)}" class="es"/>`).join('');
  return s + `</g>`;
}
/* yayımlanan geometriyle kurulamayan kesitin nedeni */
export const kesitYok = tane => tane && tane.k ? '' : T('ui.kt.kesitYok');
export const cepheYok = tane => tane && tane.k && !tane.w ? T('ui.kt.cepheYok') : '';
export const taneOzeti = m => { const g = m.y.grain_design || {}; return TF('ui.kt.taneOzet', { d: nf(g.outer_diameter_mm, 1), c: nf(g.inner_diameter_mm, 1), l: nf(g.grain_length_mm, g.grain_length_mm % 1 ? 1 : 0) }); };

/* Motor çevriminin şeması (hrma/analysis/cycle_graph.py, uç /api/cycle-graph).
   Buradaki her sayı motor yanıtından kopyadır; hesap yapılmaz, yalnız yerleşim
   kurulur. Akış yukarıdan aşağı iner: solda oksitleyici, sağda yakıt, ortada
   sıcak gaz. Hatlar kutulardan geçmez ve kesişmez; kesişecek tek kol (tam akışlı
   kademeli çevrimin yakıt çapraz kolu) harfli bağlantıyla gösterilir.
   Yerleşimin geometrisini tests/ui/test_ui_cevrim.py sınar. */
import { T, TF, nf, say, esc } from '../cekirdek.js';

const NS = 'http://www.w3.org/2000/svg', PA_BAR = 1e5;
export const RENK = { oxidizer: '#45e2f5', fuel: '#ffb35c', gas: '#ff7f50', electric: '#dfe95f', mixed: '#c3c7cb' };
const S = k => T('ui.cs.' + k);
/* anlamlı üç dört basamak: kutuya sığan, okunan sayı */
const k3 = v => nf(v, Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : Math.abs(v) >= 1 ? 2 : 3);
const deger = q => q && q.status === 'reported' && say(q.value) ? (q.unit === 'Pa' ? q.value / PA_BAR : q.value) : null;

/* ceket yalnız türbinin yakıtıyla soğuyorsa yakıtın kalanı ceketin yanından enjektöre iner */
const kolCeketi = g => g.edges.some(e => e.from === 'feed_line_fuel' && e.to === 'injector') && g.edges.some(e => e.to === 'regen_jacket');
/* ---------- yerleşim: {id: [şerit, satır]}, şerit sayısı ---------- */
export function yerlesim(g) {
  const var_ = new Set(g.nodes.map(n => n.id)), c = g.cycle_type, dort = c === 'full_flow_staged_combustion' || var_.has('battery'), N = dort ? 4 : 3, kol = kolCeketi(g), SAG = N - 1, orta = dort ? 1.5 : 1, P = {}, k = (id, s, r) => { if (var_.has(id)) P[id] = [s, r]; };
  k('tank_oxidizer', 0, 0); k('pump_oxidizer', 0, 1); k('feed_line_oxidizer', 0, 2); k('tank_fuel', SAG, 0); k('pump_fuel', SAG, 1); k('feed_line_fuel', SAG, 2); k('regen_jacket', kol ? 1 : SAG, 3);
  k('battery', 1.5, 0); k('motor_0', 1, 1); k('motor_1', 2, 1);
  let r = kol ? 4 : 3;
  if (c === 'tap_off') { /* türbin gazı odadan alınır: türbin odanın yanındadır */ }
  else if (c === 'full_flow_staged_combustion') { k('preburner_1', 1, 3); k('preburner_0', 2, 3); k('turbine_1', 1, 4); k('turbine_0', 2, 4); r = 5; }
  else ['preburner_0', 'turbine_0', 'turbine_1', 'turbine_exhaust_nozzle'].forEach(id => { if (var_.has(id)) k(id, 1, r++); });
  if (var_.has('regen_jacket') && r < 4) r = 4;
  k('injector', orta, r); k('chamber', orta, r + 1); k('nozzle', SAG, r + 1);
  if (c === 'tap_off') { k('turbine_0', 0, r + 1); k('turbine_exhaust_nozzle', 0, r + 2); }
  const satir = [...new Set(Object.values(P).map(p => p[1]))].sort((a, b) => a - b); Object.values(P).forEach(p => { p[1] = satir.indexOf(p[1]); });
  return { P, N, satir: satir.length };
}

/* ---------- hat yolu: kutu kenarındaki kapıdan kapıya dik parçalar ---------- */
function yol(e, B, g) {
  const a = B[e.from], b = B[e.to], tur = id => g.nodes.find(n => n.id === id).kind, ta = tur(e.from), tb = tur(e.to), sag = b.x > a.x, yan = (q, y, s) => [s ? q.x + q.w / 2 : q.x - q.w / 2, y];
  if (a.x === b.x && b.r === a.r + 1) return [[a.x, a.y + a.h], [b.x, b.y]];
  if (a.r === b.r) { const y = a.y + a.h / 2; return [yan(a, y, sag), yan(b, y, !sag)]; }
  if (tb === 'injector' && (ta === 'feed_line' || ta === 'regen_jacket')) { const y = b.y + b.h / 2; return [[a.x, a.y + a.h], [a.x, y], yan(b, y, !sag)]; }
  /* yan kapıdan çıkıp hedefin üstüne inen kol; uzağa giden üstteki kapıdan çıkar */
  if (tb === 'gas_generator' || tb === 'preburner' || tb === 'regen_jacket') { const uzak = Math.abs(b.x - a.x) > a.w * 1.9, y = a.y + a.h / 2 + (ta === 'feed_line' && B.n === 4 ? (uzak ? -16 : 12) : 0), x = b.x + (sag ? -1 : 1) * b.w / 4; return [yan(a, y, sag), [x, y], [x, b.y]]; }
  if (ta === 'regen_jacket' && tb === 'turbine' && a.x !== b.x) { const x = a.x - a.w / 4, y = b.y + b.h / 2; return [[x, a.y + a.h], [x, y], yan(b, y, true)]; }
  if (ta === 'turbine' && tb === 'turbine_exhaust_nozzle') { const x = a.x - a.w / 2 - 26; return [yan(a, a.y + a.h / 2, false), [x, a.y + a.h / 2], [x, b.y + b.h / 2], yan(b, b.y + b.h / 2, false)]; }
  const y = b.y - B.ara / 2, x = b.x + (a.x < b.x ? -1 : a.x > b.x ? 1 : 0) * b.w / 5; return [[a.x, a.y + a.h], [a.x, y], [x, y], [x, b.y]];
}
const capraz = (e, g) => g.cycle_type === 'full_flow_staged_combustion' && e.from === 'feed_line_fuel' && e.to === 'preburner_1';

const odaSayisi = g => { const c = g.nodes.find(n => n.kind === 'chamber'); return (c && deger(c.quantities.chamber_count)) || 1; };
/* ---------- kutunun üç sayısı ve ek bilgisi ---------- */
function satirlar(n, g) {
  const q = n.quantities, v = k => deger(q[k]), gi = g.edges.filter(e => e.to === n.id), ci = g.edges.filter(e => e.from === n.id), kenar = (l, k) => { for (const e of l) { const d = deger(e.quantities[k]); if (d !== null) return d; } return null; }, topla = l => { const d = l.map(e => deger(e.quantities.mass_flow)); return d.length && d.every(x => x !== null) ? d.reduce((s, x) => s + x, 0) : null; };
  let p = null, t = null, m = null, ek = []; const kW = w => w === null ? null : w >= 1e6 ? k3(w / 1e6) + ' MW' : k3(w / 1e3) + ' kW', aralik = (a, b, u) => a === null ? null : b === null ? `${k3(a)} ${u}` : `${k3(a)} → ${k3(b)} ${u}`;
  switch (n.kind) {
    case 'tank': p = v('pressure'); m = topla(ci); break;
    case 'pump': p = v('discharge_pressure'); m = v('mass_flow'); ek = [kW(v('power'))]; break;
    case 'feed_line': p = kenar(ci, 'pressure'); m = topla(gi); break;
    case 'regen_jacket': p = kenar(ci, 'pressure'); t = aralik(v('inlet_temperature'), v('exit_temperature'), 'K'); m = topla(gi); ek = [v('heat_load') === null ? null : kW(v('heat_load') * 1e3) + (odaSayisi(g) > 1 && g.cycle_type !== 'expander_bleed' ? S('odaBasi') : '')]; break;
    case 'gas_generator': case 'preburner': p = v('pressure'); t = aralik(v('temperature'), null, 'K'); m = v('mass_flow'); ek = [v('mixture_ratio') === null ? null : 'O/F ' + k3(v('mixture_ratio'))]; break;
    case 'turbine': p = aralik(v('inlet_pressure'), v('exit_pressure'), 'bar'); t = aralik(v('inlet_temperature'), v('exit_temperature'), 'K'); m = v('mass_flow'); ek = [kW(v('power'))]; break;
    case 'turbine_exhaust_nozzle': p = kenar(gi, 'pressure'); t = aralik(kenar(gi, 'temperature'), null, 'K'); m = topla(gi); break;
    case 'injector': p = kenar(gi, 'pressure'); m = topla(ci); break;
    case 'chamber': p = v('pressure'); t = aralik(v('temperature'), null, 'K'); m = v('mass_flow'); ek = [v('mixture_ratio') === null ? null : 'O/F ' + k3(v('mixture_ratio'))]; break;
    case 'nozzle': p = kenar(gi, 'pressure'); t = aralik(kenar(gi, 'temperature'), null, 'K'); m = topla(gi); ek = [v('thrust') === null ? null : k3(v('thrust') / 1e3) + ' kN']; break;
    case 'battery': return { satir: [[S('guc'), kW(v('power'))], [S('kutle'), v('mass') === null ? null : k3(v('mass')) + ' kg'], [S('enerji'), v('energy') === null ? null : k3(v('energy') / 3.6e6) + ' kWh']], ek: [] };
    case 'electric_motor': return { satir: [[S('guc'), kW(v('power'))], [S('verim'), v('efficiency') === null ? null : TF('ui.az.a3.yuzde', { v: nf(100 * v('efficiency'), 1) })], [S('evirici'), v('inverter_efficiency') === null ? null : TF('ui.az.a3.yuzde', { v: nf(100 * v('inverter_efficiency'), 1) })]], ek: [] };
  }
  return { satir: [['p', typeof p === 'number' ? k3(p) + ' bar' : p], ['T', t], ['ṁ', m === null ? null : k3(m) + ' kg/s']], ek: ek.filter(Boolean) };
}
const ADSIZ = { pump_oxidizer: 1, pump_fuel: 1, tank_oxidizer: 1, tank_fuel: 1, feed_line_oxidizer: 1, feed_line_fuel: 1 };
function ad(n, g) {
  if (n.kind === 'nozzle' && odaSayisi(g) > 1) return TF('ui.cs.nozullar', { n: nf(odaSayisi(g)) });
  if (n.kind === 'chamber' && odaSayisi(g) > 1) return TF('ui.cs.odalar', { n: nf(deger(n.quantities.chamber_count)) });
  if (n.kind === 'turbine' && g.nodes.filter(x => x.kind === 'turbine').length > 1) { const m = g.shafts.find(s => s.members.includes(n.id)), ox = m && m.members.includes('pump_oxidizer'); return S(ox ? 'turbin_ox' : 'turbin_yak'); }
  if (n.kind === 'preburner' && g.cycle_type === 'full_flow_staged_combustion') return S(n.id === 'preburner_1' ? 'onyakici_ox' : 'onyakici_yak');
  if (n.kind === 'electric_motor') return S(n.side === 'oxidizer' ? 'motor_ox' : 'motor_yak');
  return S(ADSIZ[n.id] ? n.id : n.kind);
}
const akisRengi = (e, g) => { if (e.phase === 'electric') return RENK.electric; if (e.phase === 'gas') return RENK.gas; if (e.phase === 'mixed') return RENK.mixed; const n = g.nodes.find(x => x.id === e.from); return RENK[n && n.side] || RENK.mixed; };

/* ---------- çizim ---------- */
export function semaKur(kap, g) {
  const s = document.createElementNS(NS, 'svg'); s.setAttribute('role', 'img'); s.setAttribute('class', 'cs-svg'); s.setAttribute('aria-label', TF('ui.cs.ad', { c: S('c.' + g.cycle_type) })); kap.replaceChildren(s);
  const Y = yerlesim(g), icerik = new Map(g.nodes.map(n => [n.id, satirlar(n, g)]));
  const ciz = () => {
    const W = Math.max(kap.clientWidth, Y.N === 4 ? 620 : 560); if (!kap.clientWidth) return; const bos = Y.N === 4 ? (W > 900 ? 72 : 24) : 82, w = Math.min(232, (W - 4 - (Y.N - 1) * bos) / Y.N), dar = w < 168, H = dar ? 102 : 86, ara = 40, adim = (W - 4 - w) / (Y.N - 1), B = { ara, n: Y.N };
    Object.entries(Y.P).forEach(([id, [k, r]]) => { B[id] = { x: 2 + w / 2 + k * adim, y: 2 + r * (H + ara), w, h: H, r }; });
    const yuk = 4 + Y.satir * H + (Y.satir - 1) * ara; s.setAttribute('viewBox', `0 0 ${W} ${yuk}`); s.style.width = W + 'px'; s.style.height = yuk + 'px';
    const cikan = id => g.edges.filter(e => e.from === id).length, giren = id => g.edges.filter(e => e.to === id).length;
    const ok = [...new Set(Object.values(RENK))].map((c, i) => `<marker id="cs-ok${i}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0L10 5L0 10z" fill="${c}"/></marker>`).join(''), okNo = c => [...new Set(Object.values(RENK))].indexOf(c);
    const cizgi = g.edges.map(e => {
      const c = akisRengi(e, g), m = deger(e.quantities.mass_flow), gu = e.quantities.power && deger(e.quantities.power), yaz = e.phase === 'electric' ? (gu === null ? '' : k3(gu / 1e3) + ' kW') : (cikan(e.from) > 1 || giren(e.to) > 1) && !(B[e.from].r === B[e.to].r && cikan(e.from) === 1 && bos < 66) ? (m === null ? '' : k3(m) + ' kg/s') : '', im = (x, y) => `<g><circle cx="${x}" cy="${y}" r="10" fill="#0c0e10" stroke="${c}" stroke-width="1.5"/><text x="${x}" y="${y + 4.5}" text-anchor="middle" class="cs-e" fill="${c}">A</text></g>`;
      if (capraz(e, g)) { const a = B[e.from], b = B[e.to], y = a.y + H / 2 + 14, x0 = a.x - w / 2, x1 = b.x + w / 4; return `<g data-kenar="${esc(e.from + '>' + e.to)}" data-baglanti="A"><path d="M${x0} ${y}H${x0 - 14}" stroke="${c}" stroke-width="2" fill="none"/>${im(x0 - 24, y)}<path d="M${x1} ${b.y - 22}V${b.y}" stroke="${c}" stroke-width="2" fill="none" marker-end="url(#cs-ok${okNo(c)})"/>${im(x1, b.y - 32)}</g>`; }
      const p = yol(e, B, g), d = 'M' + p.map(q => q.map(v => v.toFixed(1)).join(' ')).join('L');
      /* yazı en uzun parçanın yanında: yataysa üstünde, dikeyse sağında; dar aralıkta tek çıkışlı kutunun kendi debisi yeter */
      let en = 0, yer = null; for (let i = 1; i < p.length; i++) { const [x0, y0] = p[i - 1], [x1, y1] = p[i], L = Math.abs(x1 - x0) + Math.abs(y1 - y0) + (y0 === y1 ? 0 : 1); if (L > en) { en = L; yer = y0 === y1 ? [(x0 + x1) / 2, L < 66 && p.length === 2 ? B[e.from].y + H + 17 : y0 - 7, 'middle'] : x0 < B[e.to].x - w / 2 && x0 < B[e.from].x - w / 2 ? [x0 - 8, (y0 + y1) / 2 + 4, 'end'] : [x0 + 9, e.to === 'injector' ? Math.min(y0, y1) + 24 : (y0 + y1) / 2 + 4, 'start']; } }
      return `<g data-kenar="${esc(e.from + '>' + e.to)}" data-nokta="${p.map(q => q.map(v => v.toFixed(1)).join(',')).join(' ')}"><path d="${d}" fill="none" stroke="${c}" stroke-width="2"${e.phase === 'electric' ? ' stroke-dasharray="7 5"' : ''} marker-end="url(#cs-ok${okNo(c)})"/>${yaz && yer ? `<text x="${yer[0].toFixed(1)}" y="${yer[1].toFixed(1)}" text-anchor="${yer[2]}" class="cs-e" fill="${c}">${esc(yaz)}</text>` : ''}</g>`;
    }).join('');
    const kutu = g.nodes.map(n => {
      const b = B[n.id], i = icerik.get(n.id), x = b.x - w / 2, mil = g.shafts.findIndex(q => q.members.includes(n.id)), ek = [...i.ek, ...(mil >= 0 && g.shafts.length ? [TF('ui.cs.mil', { n: nf(mil + 1) })] : [])], c = RENK[n.side] || (['turbine', 'preburner', 'gas_generator', 'turbine_exhaust_nozzle'].includes(n.kind) ? RENK.gas : n.kind === 'battery' ? RENK.electric : RENK.mixed);
      return `<g data-dugum="${esc(n.id)}"><rect x="${x.toFixed(1)}" y="${b.y}" width="${w.toFixed(1)}" height="${H}" rx="9" class="cs-k" style="stroke:${c}"/><text x="${(x + 10).toFixed(1)}" y="${b.y + 20}" class="cs-a">${esc(ad(n, g))}</text>` +
        i.satir.map(([a, v], j) => `<text x="${(x + 10).toFixed(1)}" y="${b.y + 39 + j * 17}" class="cs-v"><tspan class="cs-l">${esc(a)}</tspan> ${esc(v == null ? '–' : v)}</text>`).join('') +
        (dar ? (ek.length ? `<text x="${(x + 10).toFixed(1)}" y="${b.y + 39 + 3 * 17}" class="cs-v cs-l">${esc(ek.join(' · '))}</text>` : '') : ek.map((v, j) => `<text x="${(x + w - 10).toFixed(1)}" y="${b.y + 39 + (j + (i.satir[0][1] && String(i.satir[0][1]).includes('→') ? 1 : 0)) * 17}" text-anchor="end" class="cs-v cs-l">${esc(v)}</text>`).join('')) + '</g>';
    }).join('');
    s.innerHTML = `<defs>${ok}</defs>${cizgi}${kutu}`;
  };
  ciz(); const ro = new ResizeObserver(ciz); ro.observe(kap); return () => ro.disconnect();
}
export function semaAnahtar(g) {
  const v = [['oxidizer', g.nodes.some(n => n.side === 'oxidizer')], ['fuel', g.nodes.some(n => n.side === 'fuel')], ['gas', g.edges.some(e => e.phase === 'gas')], ['electric', g.edges.some(e => e.phase === 'electric')]].filter(x => x[1]);
  return '<p class="cs-anahtar">' + v.map(([k]) => `<span><i style="background:${RENK[k]}"></i>${esc(S('r.' + k))}</span>`).join('') + '</p>';
}
export async function semaGetir(motor, sinyal) {
  const r = await fetch('/api/cycle-graph', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ motor_data: motor }), signal: sinyal }), y = await r.json(); return { ok: r.ok, y };
}

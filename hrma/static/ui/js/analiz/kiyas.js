/* Analiz sayısının yanına motorun kendi sayısı: ikisi ayrı koşulun sonucuysa koşul adıyla yazılır.
   Değerler son hesabın yanıtından okunur (window.currentResults); alan yoksa not da yoktur. */
import { TF, nf, say } from '../cekirdek.js';
import { yol } from './kaynak.js';
const motor = () => { const y = window.currentResults || {}; return y.motor || y; };
/* CFD, oda gazını kuramsal sıcaklıkla (kuramsal c*) akıtır; motorun debisi yanma verimini ve boşaltma katsayısını da sayar */
export const debiNotu = () => { const m = motor(), v = [m.mdot_total, yol(m, 'mass_flow_ledger.throat_mass_flow_kg_s')].find(say); return say(v) ? TF('ui.az.kiyas.debi', { v: nf(v, v < 10 ? 3 : 2) }) : ''; };
/* köprü kamara (kasa) cidarını bütün boya uygular; CAD'in çizdiği nozul cidarı ayrıysa söylenir */
export const nozulCidarNotu = t => { const m = motor(), n = [yol(m, 'design_summary.masses.inert_breakdown.nozzle_basis.wall_thickness_mm'), yol(m, 'nozzle_geometry.wall_thickness')].find(say); return say(n) && say(t) && Math.abs(n - t) > .01 ? TF('ui.az.kiyas.cidar', { v: nf(n, 2) }) : ''; };
/* boğaz çapı: motorunki. Analiz ağının en dar kesiti boğaza düğüm koymadığı için biraz geniştir; ayrıysa ayrı satırda yazılır */
const bogazCapi = () => { const m = motor(), k = yol(m, 'motor_geometry.throat_diameter'); return say(m.throat_diameter_mm) ? m.throat_diameter_mm : say(k) ? k * 1e3 : null; };
export const bogazYazi = d => { const t = bogazCapi(); return `Ø${nf(t == null ? d : t, 2)} mm`; };
export const agBogazNotu = d => { const t = bogazCapi(); return t != null && say(d) && Math.abs(d - t) > .01 ? TF('ui.az.kiyas.agda', { v: nf(d, 2) }) : ''; };
export const birlestir = (...l) => l.filter(Boolean).join('; ');

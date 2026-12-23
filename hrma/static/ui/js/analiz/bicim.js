/* Küçük sayı biçimi: 1,2·10⁻⁵ */
import { nf, say } from '../cekirdek.js';
export const ustel = v => !say(v) ? '–' : (([a, b]) => `${nf(+a, 1)}·10${String(+b).replace('-', '⁻').replace(/\d/g, d => '⁰¹²³⁴⁵⁶⁷⁸⁹'[d])}`)(v.toExponential(1).split('e'));

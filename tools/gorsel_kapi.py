#!/usr/bin/env python3
"""Görsel kapı: ekrandaki yazı ve grafik kusurlarını gerçek tarayıcıda ölçer.

Bugüne kadar üst üste binen yazıyı, kesilen etiketi, okunmayan grafiği insan
gözü buluyordu. Bu araç bütün sayfaları TR ve EN, beş genişlikte, boş ve
hesaplanmış hâlde gezer; kusuru sayfa, seçici, kutu ve kırpıntıyla yazar.

    python tools/gorsel_kapi.py --cikti /tmp/gk                 # tam tur
    python tools/gorsel_kapi.py --kisa --cikti /tmp/gk          # CI için kısa kip
    python tools/gorsel_kapi.py --sayfa sivi --dil tr --genislik 1280
    python tools/gorsel_kapi.py --taban rapor_eski.json ...     # yalnız YENİ kusur kırar
    python tools/gorsel_kapi.py --eski --taban eski.json        # eski sayfalar da
    python tools/gorsel_kapi.py --kare --sayfa sivi             # gözle bakmak için kareler

Sunucu kendiliğinden açılır (``--port``, varsayılan 8984), örnek projeler
geçici bir ``HRMA_PROJECTS_DIR`` içine kopyalanır, bitince ikisi de kapanır.
Çıkış kodu: 0 temiz, 1 kusur var, 2 kapı ölçemedi (gezilemeyen durum dahil).

Ölçüm tarayıcının kendi yerleşimidir (``Range.getClientRects``,
``getBBox`` + ``getScreenCTM``, yazı tipi ölçüsü ``measureText``); ekran
görüntüsünden harf tanıma yapılmaz. Karşıtlık WCAG 2.2 SC 1.4.3'tür:
https://www.w3.org/TR/WCAG22/#contrast-minimum, bağıl parlaklık
https://www.w3.org/TR/WCAG22/#dfn-relative-luminance.
"""
from __future__ import annotations

import argparse
import contextlib
import faulthandler
import glob
import hashlib
import html
import http.server
import io
import json
import mimetypes
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

DEPO = Path(__file__).resolve().parents[1]
if str(DEPO) not in sys.path:
    sys.path.insert(0, str(DEPO))

from tools.browser_harness import denetimler as eski_denetimler  # noqa: E402
from tools.browser_harness import esikler as eski_esikler  # noqa: E402

# --- sınırlar (tek yer) ----------------------------------------------------
SINIR = {
    # WCAG 2.2 SC 1.4.3: olağan yazı 4,5; büyük yazı (18 pt = 24 px ya da
    # 14 pt = 18,66 px kalın) 3,0.
    'karsitlik': 4.5, 'karsitlik_buyuk': 3.0,
    'buyuk_px': 24.0, 'buyuk_kalin_px': 18.66, 'kalin_agirlik': 700,
    # Aşağıdakiler HRMA iç ölçütüdür (dış kaynağı yok).
    'kucuk_px': 12.0, 'kucuk_pay_px': 0.05,
    'ortusme_px': 2.0, 'ortusme_oran': 0.08,
    'tasma_px': 2.0,
    'lejant_yol_px': 6.0,
    'gorunur_alfa': 0.1, 'opak_alfa': 0.9,
}
#: İlk ve son genişlikte seçmeli görünümler (grafik seçimi, açılan gruplar) de gezilir.
GENISLIKLER = (1440, 1280, 1920, 720, 400)
YUKSEKLIK = 900
DILLER = ('tr', 'en')
#: Tam turda aynı anda koşan tarayıcı süreci; sunucu ve yanıt önbelleği ortaktır.
ISCI = 4
PORT = 8984
#: Yüklü makinede açılış 90 sn'yi aştı (22 Ara ölçümü).
SUNUCU_S = 300

#: kural -> (önem 3..1, tek satır açıklama)
KURALLAR = {
    'ham_deger': (3, 'ekranda undefined / NaN / null / [object Object]'),
    'ham_anahtar': (3, 'çevrilmemiş sözlük anahtarı ya da alan adı'),
    'konsol': (3, 'konsol hatası ya da yakalanmamış istisna'),
    'http': (3, '400 ve üstü yanıt ya da düşen istek'),
    'ortusme': (3, 'iki ayrı yazı üst üste biniyor'),
    'eksen_cakismasi': (3, 'grafikte eksen yazıları üst üste biniyor'),
    'kesik': (3, 'yazı kabının kenarında kesiliyor'),
    'lejant': (3, 'lejant eğrinin üstünü örtüyor'),
    'dil_karismasi': (2, 'sayfanın dilinde olmayan metin'),
    'tasma': (2, 'yazı çerçevesinin dışına taşıyor'),
    'yatay_kaydirma': (2, 'sayfa yana kayıyor'),
    'karsitlik': (2, 'yazı ile zemin arasındaki karşıtlık yetersiz'),
    'kisaltma': (1, 'üç noktayla kısaltılmış, tam metne ulaşılamıyor'),
    'kucuk_yazi': (1, '12 px altında yazı'),
}

OLCUM_JS = r"""
(S) => {
const out = [], els = [], W = document.documentElement.clientWidth, H = innerHeight;
const cs = new Map(), stil = e => { let c = cs.get(e); if (!c) cs.set(e, c = getComputedStyle(e)); return c; };
const px = v => parseFloat(v) || 0;
const renk = s => { // rgb()/rgba()/color(srgb ...) -> [r,g,b,a]
  if (!s || s === 'none' || s === 'transparent') return [0, 0, 0, 0];
  let m = s.match(/^rgba?\(([^)]+)\)/); if (m) { const p = m[1].split(/[\s,\/]+/).map(parseFloat); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; }
  m = s.match(/^color\(srgb ([^)]+)\)/); if (m) { const p = m[1].split(/[\s\/]+/).map(parseFloat); return [p[0] * 255, p[1] * 255, p[2] * 255, p.length > 3 ? p[3] : 1]; }
  return null; };
const ust = (a, b) => { const k = a[3] + b[3] * (1 - a[3]); if (k <= 0) return [0, 0, 0, 0]; return [0, 1, 2].map(i => (a[i] * a[3] + b[i] * b[3] * (1 - a[3])) / k).concat(k); };
const parl = c => { const f = v => { v /= 255; return v <= .04045 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); }; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
const oran = (a, b) => { const x = parl(a), y = parl(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
const secici = e => { const p = []; let n = e; while (n && n.nodeType === 1 && n !== document.body && p.length < 7) {
    if (n.id && !/\d{4,}/.test(n.id) && document.querySelectorAll('#' + CSS.escape(n.id)).length === 1) { p.unshift('#' + CSS.escape(n.id)); break; }
    let s = n.localName; const k = [...n.classList].filter(c => /^[\w-]+$/.test(c)).slice(0, 2); if (k.length) s += '.' + k.join('.');
    const q = n.parentElement; if (q) { const ks = [...q.children].filter(c => c.localName === n.localName); if (ks.length > 1) s += ':nth-of-type(' + (ks.indexOf(n) + 1) + ')'; }
    p.unshift(s); n = q; } return p.join(' > '); };
const opak = e => { let o = 1; for (let n = e; n && n.nodeType === 1; n = n.parentElement) o *= px(stil(n).opacity); return o; };
const svgIci = e => !!e.ownerSVGElement;
const ctx = document.createElement('canvas').getContext('2d'); const olcu = new Map();
const yaziOlc = (c, t) => { const f = `${c.fontStyle} ${c.fontWeight} ${c.fontSize} ${c.fontFamily}`, k = f + '|' + t; let m = olcu.get(k); if (!m) { ctx.font = f; if ('letterSpacing' in ctx) ctx.letterSpacing = c.letterSpacing === 'normal' ? '0px' : c.letterSpacing; m = ctx.measureText(t); olcu.set(k, m); } return m; };
/* kapsayıcı zinciri: mutlak/sabit öğe, konumlanmamış atanın kırpmasından etkilenmez */
const kaplar = e => { const o = []; let poz = stil(e).position, n = e.parentElement; if (svgIci(e)) poz = 'static';
  while (n && n !== document.documentElement) { const c = stil(n), kb = c.position !== 'static' || c.transform !== 'none' || c.filter !== 'none' || /paint|layout|strict|content/.test(c.contain);
    const sabitKb = c.transform !== 'none' || c.filter !== 'none' || /paint|layout|strict|content/.test(c.contain);
    if (poz === 'static' || poz === 'relative' || poz === 'sticky' || (poz === 'absolute' && kb) || (poz === 'fixed' && sabitKb)) { o.push(n); poz = svgIci(n) ? 'static' : c.position; }
    n = n.parentElement; } return o; };
const kes = (a, b) => ({ x0: Math.max(a.x0, b.x0), y0: Math.max(a.y0, b.y0), x1: Math.min(a.x1, b.x1), y1: Math.min(a.y1, b.y1) });
const kutu = r => ({ x0: r.left, y0: r.top, x1: r.right, y1: r.bottom });
const alan = b => Math.max(0, b.x1 - b.x0) * Math.max(0, b.y1 - b.y0);
const SONSUZ = { x0: -1e9, y0: -1e9, x1: 1e9, y1: 1e9 };
/* sert: kaydırılamayan kırpma; yumusak: kaydırılabilir kabın görünen bölgesi */
const kirpMap = new Map();
const kirp = e => { let v = kirpMap.get(e); if (v) return v; let sert = SONSUZ, yum = SONSUZ, kayar = null, sertEl = null;
  for (const n of [e, ...kaplar(e)]) { if (n === document.body) break; const c = stil(n); let ox = c.overflowX, oy = c.overflowY; if (svgIci(n) || c.display === 'inline' || c.display === 'contents') continue;
    if (ox === 'visible' && oy === 'visible') continue; const r = n.getBoundingClientRect(), ic = { x0: r.left + n.clientLeft, y0: r.top + n.clientTop, x1: r.left + n.clientLeft + n.clientWidth, y1: r.top + n.clientTop + n.clientHeight };
    if (n.localName === 'svg') { ic.x0 = r.left; ic.y0 = r.top; ic.x1 = r.right; ic.y1 = r.bottom; }
    const kay = o => o === 'auto' || o === 'scroll';
    if (!kay(ox) && !kay(oy)) { if (!kayar) { const y = kes(sert, ic); if (alan(y) < alan(sert)) sertEl = n; sert = y; } else yum = kes(yum, ic); }
    else { const bx = { x0: kay(ox) ? -1e9 : ic.x0, x1: kay(ox) ? 1e9 : ic.x1, y0: kay(oy) ? -1e9 : ic.y0, y1: kay(oy) ? 1e9 : ic.y1 }; if (!kayar) sert = kes(sert, bx); if (!kayar) kayar = n; yum = kes(yum, ic); } }
  v = { sert, sertEl, yum, kayar }; kirpMap.set(e, v); return v; };
const dik = b => [[b.x0, b.y0], [b.x1, b.y0], [b.x1, b.y1], [b.x0, b.y1]];
const sar = q => ({ x0: Math.min(...q.map(p => p[0])), y0: Math.min(...q.map(p => p[1])), x1: Math.max(...q.map(p => p[0])), y1: Math.max(...q.map(p => p[1])) });
/* --- metinleri topla --------------------------------------------------- */
const tur = window.__gkTur = (window.__gkTur || 0) + 1, L = []; const gorunurMu = e => e.checkVisibility({ opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true });
/* kapalı <details> içeriği çizilmez ama satır kutusu verir (ilk turda 40+ yanlış örtüşme) */
const kapali = n => { for (let c = n, a = n.parentElement; a; c = a, a = a.parentElement) if (a.localName === 'details' && !a.open && !(c.nodeType === 1 && c === a.querySelector(':scope > summary'))) return true; return false; };
/* açık kipli pencere (dialog) varken arkadaki sayfa etkisizdir ve perdenin altındadır: yalnız pencere ölçülür */
const KOK = document.querySelector('dialog:modal') || document.body, w = document.createTreeWalker(KOK, NodeFilter.SHOW_TEXT);
const ATLA = new Set(['script', 'style', 'noscript', 'template', 'option', 'optgroup', 'textarea', 'title', 'desc', 'mjx-assistive-mml']);
for (let n; n = w.nextNode();) { const t = n.data.replace(/\s+/g, ' ').trim(); if (!t) continue; const e = n.parentElement; if (!e || ATLA.has(e.localName) || e.closest('mjx-container,script,style')) continue;
  if (!gorunurMu(e) || kapali(n)) continue; const c = stil(e), op = opak(e); if (op < S.gorunur_alfa) continue; const r = document.createRange(); r.selectNodeContents(n);
  let satir = [], fs = px(c.fontSize), svg = svgIci(e), tt = c.textTransform === 'uppercase' ? t.toUpperCase() : t; const m = yaziOlc(c, tt), fa = m.fontBoundingBoxAscent, fd = m.fontBoundingBoxDescent;
  const kokY = svg && e.closest('text'); if (svg && !kokY) continue; const M0 = kokY && kokY.getScreenCTM(), donuk = M0 && Math.abs(M0.b) > .001; if (kokY && kokY.childElementCount && donuk && kokY.__gkT === tur) continue; /* dönük çok parçalı yazı: kutusu bir kez, bütünüyle */ if (kokY) kokY.__gkT = tur;
  if (svg && kokY.childElementCount && !donuk) { const M = e.getScreenCTM(), kk = M ? Math.sqrt(Math.abs(M.a * M.d - M.b * M.c)) : 1; satir = [...r.getClientRects()].filter(q => q.width > .5).map(q => { const k = q.height / (fa + fd); return dik({ x0: q.left, x1: q.right, y0: q.top + (fa - m.actualBoundingBoxAscent) * k, y1: q.top + (fa + m.actualBoundingBoxDescent) * k }); }); if (!satir.length) continue; fs *= kk; }
  else if (svg) { let b; try { b = kokY.getBBox(); } catch (x) { continue; } const M = M0; if (!M || !b.width) continue; const k = kokY.childElementCount ? 1 : b.height / (fa + fd) || 1; if (kokY.childElementCount && b.height > 1.6 * (fa + fd)) { fs *= Math.sqrt(Math.abs(M.a * M.d - M.b * M.c)); satir = [[[b.x, b.y], [b.x + b.width, b.y], [b.x + b.width, b.y + b.height], [b.x, b.y + b.height]].map(p => [M.a * p[0] + M.c * p[1] + M.e, M.b * p[0] + M.d * p[1] + M.f])]; L.push({ e, n, t, satir, fs, svg, op, c, tur: 'svg' }); continue; }
    const y0 = b.y + (fa - m.actualBoundingBoxAscent) * k, y1 = b.y + (fa + m.actualBoundingBoxDescent) * k;
    const q = [[b.x, y0], [b.x + b.width, y0], [b.x + b.width, y1], [b.x, y1]].map(p => [M.a * p[0] + M.c * p[1] + M.e, M.b * p[0] + M.d * p[1] + M.f]); fs *= Math.sqrt(Math.abs(M.a * M.d - M.b * M.c)); satir = [q]; }
  else { const rr = [...r.getClientRects()].filter(q => q.width > .5 && q.height > .5); if (!rr.length) continue; let o = 1; for (let a = e; a && a !== document.body; a = a.parentElement) { const z = stil(a).transform; if (z !== 'none') { const mm = z.match(/^matrix(?:3d)?\(([^,]+), ([^,]+)/); if (mm) o *= Math.hypot(+mm[1], +mm[2]); } } fs *= o;
    satir = rr.map(q => { const k = q.height / (fa + fd); if (k > 1.6 || k < .4) return dik(kutu(q)); return dik({ x0: q.left, x1: q.right, y0: q.top + (fa - m.actualBoundingBoxAscent) * k, y1: q.top + (fa + m.actualBoundingBoxDescent) * k }); }); }
  L.push({ e, n, t, satir, fs, svg, op, c, tur: svg ? 'svg' : 'dom' }); }
for (const e of KOK.querySelectorAll('input,select,textarea')) { if (!gorunurMu(e) || kapali(e) || /^(checkbox|radio|range|hidden|file|color|submit|button|image)$/.test(e.type)) continue; const op = opak(e); if (op < S.gorunur_alfa) continue;
  const c = stil(e), r = e.getBoundingClientRect(), ip = !e.value && e.placeholder, t = e.localName === 'select' ? ((e.selectedOptions[0] || {}).text || '').trim() : (e.value || e.placeholder || '').trim(); if (!t || r.width < 2) continue;
  const m = yaziOlc(c, t), sol = r.left + e.clientLeft + px(c.paddingLeft), sag = r.left + e.clientLeft + e.clientWidth - px(c.paddingRight) - (e.localName === 'select' && c.appearance !== 'none' ? 16 : 0) - (e.type === 'number' && c.appearance !== 'textfield' && 0), g = Math.min(m.width, sag - sol), orta = (r.top + r.bottom) / 2, yh = px(c.fontSize) * .37;
  const x0 = /right|end/.test(c.textAlign) ? sag - g : /center/.test(c.textAlign) ? (sol + sag - g) / 2 : sol;
  L.push({ e, n: e, t, satir: e.localName === 'textarea' ? [] : [dik({ x0, x1: x0 + g, y0: orta - yh, y1: orta + yh })], fs: px(c.fontSize), svg: false, op, c, tur: 'girdi', ipucu: !!ip, eksik: e.localName === 'textarea' ? 0 : m.width - (sag - sol) }); }
const kaydet = (kural, o, olcum, ek) => { const b = ek && ek.kutu || sar(o.satir.length ? o.satir.flat() : dik(kutu(o.e.getBoundingClientRect()))); els.push(o.e); out.push({ kural, no: els.length - 1, secici: secici(o.e), metin: o.t.slice(0, 160), kutu: [b.x0, b.y0, b.x1 - b.x0, b.y1 - b.y0].map(v => Math.round(v * 10) / 10), kaydirma: [scrollX, scrollY], olcum: olcum || {}, ...(ek && ek.alan || {}) }); };
/* --- küçük yazı -------------------------------------------------------- */
for (const o of L) { o.k = kirp(o.e); o.b = o.satir.length ? sar(o.satir.flat()) : kutu(o.e.getBoundingClientRect()); o.kesim = alan(kes(o.b, o.k.sert)); o.gizli = o.kesim <= 0; o.sr = o.e.closest && (() => { for (let a = o.e; a && a !== document.body; a = a.parentElement) { const c = stil(a); if (c.position === 'absolute' && (a.offsetWidth <= 1 || a.offsetHeight <= 1 || /rect\(0/.test(c.clip) || /inset\((50|100)%/.test(c.clipPath))) return true; } return false; })(); }
const G = L.filter(o => !o.gizli && !o.sr);
for (const o of G) if (o.fs < S.kucuk_px - S.kucuk_pay_px) kaydet('kucuk_yazi', o, { px: Math.round(o.fs * 100) / 100 });
/* --- kesik, kısaltma, taşma -------------------------------------------- */
const tamMetin = (e, t) => { const s = v => (v || '').replace(/\s+/g, ' ').trim(); for (let a = e, i = 0; a && i < 4; a = a.parentElement, i++) for (const n of ['title', 'aria-label', 'data-tip', 'data-title']) if (s(a.getAttribute(n)).includes(t.slice(0, 200))) return true; return false; };
const cerceve = e => { const c = stil(e), z = renk(c.backgroundColor), k = ['Left', 'Right', 'Top', 'Bottom'].filter(y => px(c['border' + y + 'Width']) > 0 && (renk(c['border' + y + 'Color']) || [0, 0, 0, 0])[3] > .03); return (z && z[3] > .04) || k.length === 4; };
for (const o of G) { if (o.tur === 'girdi') { /* serbest metin kutusu kendi içinde kayar: değeri kesik sayılmaz, ipucu sayılır */ if (o.eksik > S.tasma_px && o.satir.length && (o.ipucu || o.e.localName === 'select' || o.e.type === 'number') && !tamMetin(o.e, o.t)) kaydet('kesik', o, { eksik_px: Math.round(o.eksik), alan: o.ipucu ? 'ipucu' : 'değer' }, { kutu: kutu(o.e.getBoundingClientRect()) }); continue; }
  let uc = null; if (!o.svg) for (let a = o.e, i = 0; a && i < 3; a = a.parentElement, i++) { const c = stil(a); if ((c.textOverflow === 'ellipsis' && c.overflowX !== 'visible' && a.scrollWidth > a.clientWidth + 1) || (c.webkitLineClamp !== 'none' && c.overflowY !== 'visible' && a.scrollHeight > a.clientHeight + 2)) { uc = a; break; } }
  if (uc) { if (!tamMetin(o.e, o.t)) kaydet('kisaltma', o, { gizli_px: Math.round(Math.max(uc.scrollWidth - uc.clientWidth, uc.scrollHeight - uc.clientHeight)) }, { kutu: kutu(uc.getBoundingClientRect()) }); continue; }
  const s = o.k.sert, dx = Math.max(s.x0 - o.b.x0, o.b.x1 - s.x1), dy = Math.max(s.y0 - o.b.y0, o.b.y1 - s.y1);
  if (Math.max(dx, dy) > S.tasma_px) { kaydet('kesik', o, { yatay_px: Math.max(0, Math.round(dx)), dikey_px: Math.max(0, Math.round(dy)), kap: o.k.sertEl ? secici(o.k.sertEl) : '' }, { kutu: kes(o.b, s) }); continue; }
  if (!o.k.kayar && /hidden|clip/.test(getComputedStyle(document.body).overflowX) && o.b.x0 < W && o.b.x1 > W + S.tasma_px) { kaydet('kesik', o, { yatay_px: Math.round(o.b.x1 - W), dikey_px: 0, kap: 'body' }); continue; }
  if (o.svg) continue;
  let kon = false; for (let a = o.e, i = 0; a && a !== document.body && a !== o.k.kayar && i < 7; a = a.parentElement, i++) { const c = stil(a); if (c.display !== 'inline' && c.display !== 'contents' && cerceve(a) && !kon && c.overflowX === 'visible' && a.localName !== 'fieldset') { const r = kutu(a.getBoundingClientRect()), tx = Math.max(r.x0 - o.b.x0, o.b.x1 - r.x1), ty = Math.max(r.y0 - o.b.y0, o.b.y1 - r.y1); if (Math.max(tx, ty) > S.tasma_px) kaydet('tasma', o, { yatay_px: Math.max(0, Math.round(tx)), dikey_px: Math.max(0, Math.round(ty)), cerceve: secici(a) }); break; } if (/absolute|fixed/.test(c.position) || a.localName === 'legend' || c.transform !== 'none') kon = true; } }
const kok = document.scrollingElement; if (kok.scrollWidth > kok.clientWidth + 1 && !/hidden|clip/.test(stil(document.documentElement).overflowX + stil(document.body).overflowX)) { let en = null, x = 0; for (const e of document.body.querySelectorAll('*')) { if (svgIci(e) || !gorunurMu(e)) continue; const r = e.getBoundingClientRect(); if (r.right + scrollX > x && r.width && kirp(e).sert.x1 > W + 1 && kirp(e).yum.x1 > W + 1) { x = r.right + scrollX; en = e; } } en = en || document.body; kaydet('yatay_kaydirma', { e: en, t: (en.innerText || '').trim().slice(0, 80), satir: [] }, { fazla_px: kok.scrollWidth - kok.clientWidth }); }
/* --- örtüşme ------------------------------------------------------------ */
const kesisim = (p, q) => { let o = p; const sg = Math.sign(q.reduce((s, a, i) => { const b = q[(i + 1) % q.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0)) || 1; for (let i = 0; i < q.length && o.length; i++) { const a = q[i], b = q[(i + 1) % q.length], ic = z => sg * ((b[0] - a[0]) * (z[1] - a[1]) - (b[1] - a[1]) * (z[0] - a[0])) >= 0, g = o; o = []; g.forEach((z, j) => { const v = g[(j + g.length - 1) % g.length], iz = ic(z), iv = ic(v); if (iz !== iv) { const dx = z[0] - v[0], dy = z[1] - v[1], d = (b[0] - a[0]) * dy - (b[1] - a[1]) * dx, t = d ? ((b[1] - a[1]) * (v[0] - a[0]) - (b[0] - a[0]) * (v[1] - a[1])) / d : 0; o.push([v[0] + t * dx, v[1] + t * dy]); } if (iz) o.push(z); }); } return o; };
const cAlan = p => Math.abs(p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0)) / 2;
const K = []; for (const o of G) for (let q of o.satir) { let b = sar(q); if (o.k.sert !== SONSUZ) { const s = kes(b, o.k.sert); if (s.x1 <= s.x0 || s.y1 <= s.y0) continue; if (!o.svg) { b = s; q = dik(s); } /* kısaltılmış yazının görünmeyen ucu örtüşmez */ } K.push({ o, q, b }); } K.sort((a, b) => a.b.y0 - b.b.y0);
const cift = new Map(); let ak = [];
for (const k of K) { ak = ak.filter(a => a.b.y1 > k.b.y0 + S.ortusme_px); for (const a of ak) { if (a.o === k.o || a.o.e === k.o.e && a.o.tur !== 'girdi' || a.o.svg && k.o.svg && a.o.e.closest('text') === k.o.e.closest('text')) continue; const i = kes(a.b, k.b); if (i.x1 - i.x0 < S.ortusme_px || i.y1 - i.y0 < S.ortusme_px) continue; if (a.o.t === k.o.t && Math.abs(a.b.x0 - k.b.x0) < 2 && Math.abs(a.b.y0 - k.b.y0) < 2) continue; /* aynı yazının gölge kopyası */
    if (a.o.e.contains(k.o.e) && a.o.tur === 'girdi' || k.o.e.contains(a.o.e) && k.o.tur === 'girdi') continue;
    let v = i; if (a.o.k.kayar !== k.o.k.kayar) { v = kes(kes(i, a.o.k.yum), k.o.k.yum); if (v.x1 - v.x0 < S.ortusme_px || v.y1 - v.y0 < S.ortusme_px) continue; }
    const p = kesisim(a.q, k.q), s = p.length > 2 ? cAlan(p) : 0; if (!s) continue; const pb = sar(p), gen = Math.max(pb.x1 - pb.x0, pb.y1 - pb.y0), kucuk = Math.min(cAlan(a.q), cAlan(k.q)); if (s / gen < S.ortusme_px || s / kucuk < S.ortusme_oran) continue;
    const ad = [a.o, k.o], key = L.indexOf(a.o) + '-' + L.indexOf(k.o), e = cift.get(key); if (!e || e.s < s) cift.set(key, { a: a.o, b: k.o, s, oran: s / kucuk, m: pb }); } ak.push(k); }
const yama = document.createElement('style'); yama.textContent = '*,*::before,*::after{pointer-events:auto!important}'; let sayac = 0; const eskiKaydirma = [];
const opakYuzey = e => { const c = stil(e), o = opak(e); if (svgIci(e)) { if (/^(text|tspan|g|use|image)$/.test(e.localName)) return false; const f = renk(c.fill); return f && f[3] * px(c.fillOpacity) * o > S.opak_alfa; } const z = renk(c.backgroundColor); return (z && z[3] * o > S.opak_alfa) || (/^(canvas|img|video)$/.test(e.localName) && e.localName === 'img' && o > S.opak_alfa); };
const uzerindeOpak = (x, y, A, B) => { const st = document.elementsFromPoint(x, y); if (!st.length) return null; const ia = st.findIndex(e => e === A || A.contains(e) && !e.contains(B)), ib = st.findIndex(e => e === B || B.contains(e) && !e.contains(A)); const alt = B ? Math.max(ia, ib) : ia; if (alt < 0 && !st.some(e => e.contains(A))) return true; const son = alt < 0 || ia < 0 || (B && ib < 0) ? st.findIndex(e => e.contains(A) || (B && e.contains(B))) : alt; const dip = alt < 0 ? A : (B && ib === alt ? B : A); for (let i = 0; i < son; i++) if (!st[i].contains(dip) && opakYuzey(st[i])) return true; return false; };
if (cift.size) document.head.appendChild(yama);
for (const c of cift.values()) { if (++sayac > 400) { out.push({ kural: 'olcum', hata: 'örtüşme adayı 400 sınırını aştı: ' + cift.size }); break; }
  let mx = (c.m.x0 + c.m.x1) / 2, my = (c.m.y0 + c.m.y1) / 2; const gor = (x, y) => x > 0 && y > 0 && x < W && y < H && [c.a, c.b].every(o => x >= o.k.yum.x0 && x <= o.k.yum.x1 && y >= o.k.yum.y0 && y <= o.k.yum.y1); let ortulu = false;
  if (gor(mx, my)) ortulu = uzerindeOpak(mx, my, c.a.e, c.b.e); else { const r0 = c.a.e.getBoundingClientRect(), kay = []; for (let n = c.a.e.parentElement; n; n = n.parentElement) if (n.scrollTop || n.scrollLeft || n.scrollHeight > n.clientHeight) kay.push([n, n.scrollTop, n.scrollLeft]); const sx = scrollX, sy = scrollY; c.a.e.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' }); const r1 = c.a.e.getBoundingClientRect(); ortulu = uzerindeOpak(mx + r1.left - r0.left, my + r1.top - r0.top, c.a.e, c.b.e); for (const [n, t, l] of kay) { n.scrollTop = t; n.scrollLeft = l; } scrollTo({ left: sx, top: sy, behavior: 'instant' }); }
  if (ortulu) continue; const eksen = o => o.svg && (!!o.e.closest('.xtick,.ytick,.xaxislayer-above,.yaxislayer-above,.g-xtitle,.g-ytitle,.tick') || o.e.localName === 'text' && /^[-−–+]?[\d.,]+([eE×][\d^−-]+)?%?$/.test(o.t));
  const tik = eksen(c.a) && eksen(c.b) && c.a.e.ownerSVGElement === c.b.e.ownerSVGElement; kaydet(tik ? 'eksen_cakismasi' : 'ortusme', c.a, { oran: Math.round(c.oran * 100) / 100, alan_px2: Math.round(c.s) }, { kutu: { x0: Math.min(c.a.b.x0, c.b.b.x0), y0: Math.min(c.a.b.y0, c.b.b.y0), x1: Math.max(c.a.b.x1, c.b.b.x1), y1: Math.max(c.a.b.y1, c.b.b.y1) }, alan: { ikinci: secici(c.b.e), ikinci_metin: c.b.t.slice(0, 120) } }); }
/* --- lejant ------------------------------------------------------------- */
const LEJ = [...document.querySelectorAll('g.legend, [class*=legend i], [class*=lejant i]')].filter(e => gorunurMu(e) && opak(e) > S.gorunur_alfa && !e.closest('fieldset') && e.localName !== 'legend' && !e.parentElement.closest('[class*=legend i],[class*=lejant i]'));
for (const l of LEJ) { const zemin = l.querySelector && l.querySelector('rect.bg') || l, r = zemin.getBoundingClientRect(); if (r.width < 4 || r.height < 4) continue; const kap = l.ownerSVGElement || l.parentElement; const koy = kap && kap.closest('.js-plotly-plot') || kap; if (!koy) continue; let uz = 0, kac = 0;
  for (const p of koy.querySelectorAll('path.js-line, .lines path, .bars path, path, polyline')) { if (l.contains(p) || !gorunurMu(p) || p.closest('[class*=legend i],[class*=lejant i],defs,.gridlayer,.zerolinelayer,.xaxislayer-above,.yaxislayer-above,.modebar,.bglayer,button')) continue; const c = stil(p), cz = renk(c.stroke), cu = p.matches('.bars path'); if (!cu && (!cz || cz[3] < .3 || px(c.strokeWidth) < 1)) continue; if (koy.matches && koy.matches('.js-plotly-plot') && !p.closest('.plot,.scatterlayer,.barlayer,.cartesianlayer')) continue; const pr = p.getBoundingClientRect(); if (pr.right < r.left || pr.left > r.right || pr.bottom < r.top || pr.top > r.bottom) continue; let T; try { T = p.getTotalLength(); } catch (x) { continue; } if (!cu && T < 30) continue; const M = p.getScreenCTM(); if (!M) continue; const ol = Math.sqrt(Math.abs(M.a * M.d - M.b * M.c)) || 1, ad = Math.max(2 / ol, T / 3000); let ic = 0; for (let s = 0; s <= T; s += ad) { const z = p.getPointAtLength(s), x = M.a * z.x + M.c * z.y + M.e, y = M.b * z.x + M.d * z.y + M.f; if (x > r.left + 1 && x < r.right - 1 && y > r.top + 1 && y < r.bottom - 1) ic += ad * ol; } if (ic > 0) { uz += ic; kac++; } }
  if (uz >= S.lejant_yol_px) kaydet('lejant', { e: l, t: (l.textContent || '').trim(), satir: [] }, { ortulen_yol_px: Math.round(uz), egri: kac }, { kutu: kutu(r) }); }
/* --- karşıtlık ---------------------------------------------------------- */
if (!yama.isConnected) document.head.appendChild(yama); const piksel = [];
for (const o of G) { if (o.e.closest('[disabled],[aria-disabled=true],[inert]')) continue; const c = o.tur === 'girdi' && o.ipucu ? getComputedStyle(o.e, '::placeholder') : o.c; if (/text/.test(c.webkitBackgroundClip || '')) continue; let y = renk(o.svg ? c.fill : (c.webkitTextFillColor || c.color)); if (!y) continue; y = [y[0], y[1], y[2], y[3] * o.op * (o.svg ? px(c.fillOpacity) : 1) * (o.tur === 'girdi' && o.ipucu ? px(c.opacity || 1) : 1)]; if (y[3] < .05) continue;
  const buyuk = o.fs >= S.buyuk_px || (o.fs >= S.buyuk_kalin_px && +c.fontWeight >= S.kalin_agirlik), esik = buyuk ? S.karsitlik_buyuk : S.karsitlik, b = o.b, mx = (b.x0 + b.x1) / 2, my = (b.y0 + b.y1) / 2; let kat = [], belirsiz = false, bitti = false;
  const hale = o.svg && /^stroke/.test(c.paintOrder) && px(c.strokeWidth) >= 2 ? renk(c.stroke) : null; if (hale && hale[3] >= .7) { kat = [[hale[0], hale[1], hale[2], 1]]; bitti = true; }
  const gorunen = mx > 0 && my > 0 && mx < W && my < H && mx >= o.k.yum.x0 && mx <= o.k.yum.x1 && my >= o.k.yum.y0 && my <= o.k.yum.y1; let zincir = null;
  if (gorunen) { const st = document.elementsFromPoint(mx, my); let i = st.findIndex(e => e === o.e || o.e.contains(e)); if (i < 0) i = st.findIndex(e => e.contains(o.e)); if (i < 0) continue; /* üstünde başka katman var */ zincir = st.slice(i); }
  if (!zincir) { zincir = []; for (let a = o.e; a; a = a.parentElement) zincir.push(a); }
  for (const a of bitti ? [] : zincir) { const z = stil(a); if (svgIci(a)) { if (/^(text|tspan|g|svg|a)$/.test(a.localName)) continue; const f = renk(z.fill); if (!f) { belirsiz = true; break; } const al = f[3] * px(z.fillOpacity) * opak(a); if (al > .02) kat.push([f[0], f[1], f[2], al]); if (al > .98) { bitti = true; break; } continue; }
    if (/^(canvas|img|video|picture)$/.test(a.localName) || (z.backgroundImage !== 'none' && a !== document.body && a !== document.documentElement)) { belirsiz = true; break; } if (z.backgroundImage !== 'none') { belirsiz = true; break; } if (z.backdropFilter && z.backdropFilter !== 'none') belirsiz = true; const f = renk(z.backgroundColor); if (!f) { belirsiz = true; break; } const op = a.contains(o.e) ? 1 : opak(a); if (f[3] * op > 0) kat.push([f[0], f[1], f[2], f[3] * op]); if (f[3] * op > .98) { bitti = true; break; } }
  if (belirsiz && !bitti) { els.push(o.e); piksel.push({ no: els.length - 1, secici: secici(o.e), metin: o.t.slice(0, 160), renk: y, esik, fs: o.fs, gorunen, kutu: [b.x0, b.y0, b.x1 - b.x0, b.y1 - b.y0], kaydirma: [scrollX, scrollY] }); continue; }
  let z = [255, 255, 255, 1]; if (/dark/.test(stil(document.documentElement).colorScheme)) z = [18, 18, 18, 1]; for (const f of kat.reverse()) z = ust(f, z); const son = ust(y, z), k = oran(son, z); if (k < esik) kaydet('karsitlik', o, { oran: Math.round(k * 100) / 100, esik, yazi: son.slice(0, 3).map(Math.round), zemin: z.slice(0, 3).map(Math.round), px: Math.round(o.fs * 10) / 10 }); }
yama.remove();
/* --- metin dökümü (dil, ham değer Python'da) ---------------------------- */
const metinler = G.filter(o => !o.e.closest('code,pre,[data-dil-muaf],[lang]:not(html)')).map(o => { els.push(o.e); return { no: els.length - 1, t: o.t, tur: o.tur, b: [o.b.x0, o.b.y0, o.b.x1 - o.b.x0, o.b.y1 - o.b.y0] }; });
for (const e of document.querySelectorAll('[title],[placeholder],[aria-label]')) { if (!gorunurMu(e) || kapali(e)) continue; for (const a of ['title', 'placeholder', 'aria-label']) { const t = (e.getAttribute(a) || '').replace(/\s+/g, ' ').trim(); if (!t) continue; const r = e.getBoundingClientRect(); els.push(e); metinler.push({ no: els.length - 1, t, tur: a, b: [r.left, r.top, r.width, r.height] }); } }
/* --- 2B tuval yazıları: fillText kancası (varsa) ------------------------- */
for (const [cv, ys] of (window.__gkTuval || new Map())) { if (!cv.isConnected || !gorunurMu(cv)) continue; const r = cv.getBoundingClientRect(), ox = r.width / cv.width, oy = r.height / cv.height; const Y = ys.map(y => ({ e: cv, t: y.t, op: 1, fs: y.fs * oy, satir: [y.q.map(p => [r.left + p[0] * ox, r.top + p[1] * oy])] })); for (let i = 0; i < Y.length; i++) { if (Y[i].fs < S.kucuk_px - S.kucuk_pay_px) kaydet('kucuk_yazi', Y[i], { px: Math.round(Y[i].fs * 100) / 100, tuval: true }); for (let j = 0; j < i; j++) { if (Y[i].t === Y[j].t) continue; const p = kesisim(Y[i].satir[0], Y[j].satir[0]), s = p.length > 2 ? cAlan(p) : 0; if (s && s / Math.min(cAlan(Y[i].satir[0]), cAlan(Y[j].satir[0])) >= S.ortusme_oran) kaydet('ortusme', Y[i], { alan_px2: Math.round(s), tuval: true }, { alan: { ikinci: secici(cv), ikinci_metin: Y[j].t } }); } } }
window.__gkEls = els; window.__gkSecici = secici; window.__gkYer = els.map(e => { const r = e.getBoundingClientRect(); return [r.left, r.top]; });
return { bulgu: out, piksel, metinler, dil: (window.I18N || {}).lang || document.documentElement.lang, yazi: G.length, sayfa: location.pathname + location.hash };
}
"""

#: 2B tuvale basılan yazıları kaydeder; tuval silinince kayıt da silinir.
KANCA_JS = r"""
(() => { const K = window.__gkTuval = new Map(), P = CanvasRenderingContext2D.prototype;
for (const ad of ['fillText', 'strokeText']) { const e = P[ad]; P[ad] = function (t, x, y) { try { const m = this.measureText(t), T = this.getTransform(), a = this.canvas, q = [[x - m.actualBoundingBoxLeft, y - m.actualBoundingBoxAscent], [x + m.actualBoundingBoxRight, y - m.actualBoundingBoxAscent], [x + m.actualBoundingBoxRight, y + m.actualBoundingBoxDescent], [x - m.actualBoundingBoxLeft, y + m.actualBoundingBoxDescent]].map(p => [T.a * p[0] + T.c * p[1] + T.e, T.b * p[0] + T.d * p[1] + T.f]); if (a instanceof HTMLCanvasElement) { if (!K.has(a)) K.set(a, []); const l = K.get(a); if (l.length < 500) l.push({ t: String(t), q, fs: (parseFloat((this.font.match(/([\d.]+)px/) || [])[1]) || 0) * Math.hypot(T.b, T.d) }); } } catch (h) {} return e.apply(this, arguments); }; }
const s = P.clearRect; P.clearRect = function (x, y, w, h) { const c = this.canvas; if (w * h >= .8 * c.width * c.height / (this.getTransform().a * this.getTransform().d || 1)) K.delete(c); return s.apply(this, arguments); }; })();
"""

YAZISIZ_CSS = ('*,*::before,*::after{color:transparent!important;-webkit-text-fill-color:transparent!important;'
               'text-shadow:none!important;transition:none!important;caret-color:transparent!important}'
               'svg text,svg tspan{fill:transparent!important;stroke:transparent!important}'
               '::placeholder{color:transparent!important}')


#: Ölçüm için kaydırılan her şey yerine döner: sonraki durum aynı yerden başlar.
SAKLA_JS = """() => { window.__gkKay = [[...document.querySelectorAll('*')]
  .filter(n => n.scrollHeight > n.clientHeight + 1 || n.scrollWidth > n.clientWidth + 1)
  .map(n => [n, n.scrollTop, n.scrollLeft]), scrollX, scrollY]; }"""
GERI_JS = """() => { if (!window.__gkKay) return; const [k, x, y] = window.__gkKay;
  for (const [n, t, l] of k) { if (n.scrollTop !== t) n.scrollTop = t; if (n.scrollLeft !== l) n.scrollLeft = l; }
  scrollTo({ left: x, top: y, behavior: 'instant' }); window.__gkKay = null; }"""


# --- saf hüküm işlevleri (tarayıcısız sınanır) ------------------------------
def parlaklik(rgb):
    """WCAG 2.2 bağıl parlaklık (sRGB)."""
    k = [c / 255 / 12.92 if c / 255 <= 0.04045
         else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb[:3]]
    return 0.2126 * k[0] + 0.7152 * k[1] + 0.0722 * k[2]


def karsitlik(a, b):
    x, y = parlaklik(a), parlaklik(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


HAM_DEGER = re.compile(r'(?<![\w-])(undefined|NaN|\[object \w+\]|-?Infinity)(?![\w-])')
# İngilizcede "None" olağan bir seçenektir: yalnız atama/ayraç içinde ham sayılır.
HAM_NULL = re.compile(r'(?:^|[:=(,]\s?)(null)$|(?:[:=(,]\s?null|[=(,]\s?None)(?=$|[),;\s])')
YER_TUTUCU = re.compile(r'\{[a-zA-Z_]\w*\}|\$\{')
ALAN_ADI = re.compile(r'(?<![\w./\\-])(?=\w{6})(?=\w*[a-z]{3})(?![a-z]_[a-z]+\b)[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/\\(-]|\.\w)')
#: ``p_v``, ``c_f`` gibi kısa simge alan adı sayılmaz: en az 6 karakter ve
#: üç harflik bir sözcük aranır. Tek harfli simgenin alt simgesi (``t_delay``) de
#: alan adı değildir.
HARF = re.compile(r'[^\W\d_]{2,}')


def ham_bulgulari(t, anahtarlar):
    """Metindeki ham değer/anahtarlar: ``[(kural, parça)]``."""
    o = [('ham_deger', m.group(1)) for m in HAM_DEGER.finditer(t)]
    o += [('ham_deger', m.group(0).strip(' :=(,')) for m in HAM_NULL.finditer(t)]
    o += [('ham_anahtar', s) for s in re.findall(r'[A-Za-z][\w-]*(?:\.[\w-]+)+', t)
          if s in anahtarlar]
    o += [('ham_anahtar', m.group(0)) for m in YER_TUTUCU.finditer(t)]
    o += [('ham_anahtar', m.group(0)) for m in ALAN_ADI.finditer(t)]
    return o


def sozluk_oku(depo=DEPO):
    """i18n dosyalarından ``{'en': {anahtar: metin}, 'tr': {...}}``.

    Dosya kalıbı sabittir (``i18n.js`` başlığındaki sözleşme): ``en: {`` ve
    ``tr: {`` blokları, tek tırnaklı anahtar ve metin.
    """
    s = {'en': {}, 'tr': {}}
    cift = re.compile(r"""['"]([\w.\-]+)['"]\s*:\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""")
    blok = re.compile(r'(?m)^\s*(?:var\s+\w+\s*=\s*)?[\'"]?(en|tr)[\'"]?\s*:\s*\{')
    for y in sorted([*(depo / 'hrma/static/js').glob('i18n*.js'),
                     *(depo / 'hrma/static/ui/i18n').glob('*.js')]):
        m = y.read_text(encoding='utf-8')
        bas = [(b.start(), b.group(1)) for b in blok.finditer(m)]
        for i, (k, dil) in enumerate(bas):
            son = bas[i + 1][0] if i + 1 < len(bas) else len(m)
            for c in cift.finditer(m, k, son):
                d = c.group(2) if c.group(2) is not None else c.group(3)
                s[dil][c.group(1)] = re.sub(r'\\(.)', r'\1', d)
    return s


def dil_dizini(sozluk):
    """Yalnız TEK dilde geçen sözlük metinleri: görünürse dil kesin yanlıştır."""
    d = {}
    for dil, oteki in (('tr', 'en'), ('en', 'tr')):
        bu = {re.sub(r'\s+', ' ', v).strip().casefold() for v in sozluk[dil].values()}
        d[dil] = {}
        for k, v in sozluk[oteki].items():
            n = re.sub(r'\s+', ' ', v).strip()
            if (len(HARF.findall(n)) >= 1 and len(n) >= 5 and n.casefold() not in bu
                    and k in sozluk[dil] and '{' not in n):
                d[dil][n] = k
    return d


KUNYE = re.compile(r'"[^"]{12,}"|“[^”]{12,}”|\((?:[^()]|\([^()]*\))*\b(?:19|20)\d\d\b(?:[^()]|\([^()]*\))*\)'
                   r'|Univ\. of California Publications in Engineering')
#: İngilizce sayfada tırnak içi Türkçe terim anılıyordur (sürüm notlarının terim listesi).
ANILAN = re.compile(r'"[^"\n]{2,}?"|“[^”\n]{2,}?”')


def dil_bulgusu(t, dil, dizin):
    """Metin ``dil`` sayfasına ait değilse kanıtı, aitse ``None``."""
    a = dizin[dil].get(t)
    if a:
        return 'sözlükte öteki dilin metni: ' + a
    # Kaynak künyesi özgün dilinde kalır: tırnaklı başlık ve yıllı ayraç içi.
    t = KUNYE.sub(' ; ', t)
    if dil == 'en':
        t = ANILAN.sub(' ; ', t)
    temiz, _ = eski_denetimler.makine_belirteclerini_ayikla(t)
    if dil == 'tr':
        d = eski_denetimler.ingilizce_diziler(temiz)
        return 'İngilizce dizi: ' + d[0]['dizi'] if d else None
    s = eski_denetimler.turkce_sozcukler(temiz)
    return ('Türkçe sözcük: ' + ', '.join(s[:4])
            if eski_denetimler.turkce_imzasi_var(s) else None)


#: üstüne gelmeden görünmeyen yer: önemi bir basamak düşer
IPUCU = ('title', 'placeholder', 'aria-label')


def kume_anahtari(b):
    """Aynı kusurun genişlik/dil/hâl tekrarlarını tek kümeye indirir."""
    sec = re.sub(r'\d+', '#', re.sub(r':nth-of-type\(\d+\)', '',
                                     b.get('secici') or ''))
    if b['kural'] == 'http':            # hangi döşemenin düştüğü rastlantıdır
        govde = re.sub(r'(/\w+/[\w-]+)/.*', r'\1', b['metin'])
    elif b['kural'] == 'konsol':
        govde = re.sub(r'\d+', '#', b['metin'])
    elif b['kural'] in ('ham_deger', 'ham_anahtar', 'dil_karismasi'):
        # uzun cümle kendi başına kusurdur; kısa etiketler aynı listeyse tektir
        m = re.sub(r'\d+', '#', b['metin'])
        govde = b['olcum']['yer'] + '|' + (m if len(m) > 40 else sec)
    elif b['kural'] in ('ortusme', 'eksen_cakismasi'):
        govde = sec + '|' + re.sub(r':nth-of-type\(\d+\)', '', b.get('ikinci') or '')
    elif b['kural'] == 'karsitlik':
        govde = sec + '|' + str(b['olcum'].get('yazi'))
    else:
        govde = sec
    return b['kural'] + '|' + b['ekran'] + '|' + govde


def kumele(bulgular):
    k = {}
    for b in bulgular:
        a = kume_anahtari(b)
        g = k.setdefault(a, {'kimlik': hashlib.sha1(a.encode()).hexdigest()[:10],
                             'kural': b['kural'], 'onem': KURALLAR[b['kural']][0]
                             - (b['olcum'].get('yer') in IPUCU),
                             'ekran': b['ekran'], 'secici': b.get('secici', ''),
                             'metin': b.get('metin', ''), 'kutu': b.get('kutu'),
                             'kirpinti': None, 'durumlar': [], 'ornekler': [],
                             'adet': 0})
        g['adet'] += 1
        if b['durum'] not in g['durumlar']:
            g['durumlar'].append(b['durum'])
        if len(g['ornekler']) < 6:
            g['ornekler'].append({x: b[x] for x in (
                'durum', 'secici', 'metin', 'kutu', 'olcum', 'ikinci',
                'ikinci_metin', 'kanit') if b.get(x) is not None})
        if b.get('kirpinti') and not g['kirpinti']:
            g.update(kirpinti=b['kirpinti'], kutu=b.get('kutu'),
                     secici=b.get('secici', ''), metin=b.get('metin', ''))
    return sorted(k.values(), key=lambda g: (-g['onem'], list(KURALLAR).index(g['kural']),
                                             -len(g['durumlar']), g['kimlik']))


# --- sunucu ve tarayıcı ----------------------------------------------------
def chrome_yolu():
    """Chrome for Testing (ekran kartlı); yoksa ``None`` = Playwright'ınki."""
    return os.environ.get('HRMA_TEST_CHROME') or next(iter(sorted(glob.glob(str(
        Path.home() / 'Library/Caches/ms-playwright/chromium-*/*/*.app/Contents'
        '/MacOS/Google Chrome for Testing')), reverse=True)), None)


GPU_ARG = ['--headless=new', '--use-angle=metal', '--enable-gpu',
           '--ignore-gpu-blocklist']


def tarayici_ac(pw):
    """Yazılımsal WebGL makineyi kilitler: ekran kartı yoksa 3B kapatılır."""
    yol = chrome_yolu()
    if sys.platform == 'darwin' and yol:
        return pw.chromium.launch(executable_path=yol, headless=False, args=GPU_ARG)
    return pw.chromium.launch(executable_path=yol, args=['--disable-3d-apis'])


class Sunucu:
    """HRMA'yı ``kok`` ağacından, geçici proje diziniyle açar ve kapatır."""

    acik = None

    def __init__(self, kok, port, projeler, gunluk):
        self.kok, self.port, self.projeler = Path(kok), port, projeler
        self.gunluk, self.surec = gunluk, None
        self.url = 'http://127.0.0.1:%d' % port

    def __enter__(self):
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', self.port)) == 0:
                raise RuntimeError('port %d dolu; başka sunucuya bağlanılmaz'
                                   % self.port)
        o = dict(os.environ, HRMA_PORT=str(self.port), BROWSER='echo',
                 HRMA_PROJECTS_DIR=str(self.projeler), PYTHONPATH=str(self.kok))
        for k in ('OMP', 'VECLIB_MAXIMUM', 'OPENBLAS', 'MKL', 'NUMBA'):
            o.setdefault(k + '_NUM_THREADS' if k != 'VECLIB_MAXIMUM'
                         else 'VECLIB_MAXIMUM_THREADS', '2')
        self._f = open(self.gunluk, 'wb')
        self.surec = subprocess.Popen(
            [sys.executable, '-m', 'hrma.run'], cwd=self.kok, env=o,
            stdout=self._f, stderr=subprocess.STDOUT, start_new_session=True)
        Sunucu.acik = self
        son = time.time() + SUNUCU_S
        while time.time() < son:
            if self.surec.poll() is not None:
                raise RuntimeError('sunucu açılamadı, günlük: %s' % self.gunluk)
            try:
                with urllib.request.urlopen(self.url + '/yeni', timeout=3) as r:
                    if r.status == 200:
                        return self
            except OSError:
                time.sleep(0.3)
        self.__exit__()
        raise RuntimeError('sunucu %d sn içinde hazır olmadı' % SUNUCU_S)

    def __exit__(self, *_):
        if self.surec and self.surec.poll() is None:
            os.killpg(self.surec.pid, signal.SIGTERM)
            try:
                self.surec.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.surec.pid, signal.SIGKILL)
                self.surec.wait(10)
        self._f.close()


class Onbellek:
    """Tarayıcı ile HRMA arasında yerel ara sunucu.

    Hesap uçlarında aynı isteğin GERÇEK yanıtını yeniden verir (uydurma yanıt
    yok). Anahtar istek gövdesi + sunucunun Python kaynağının özetidir: kod
    değişince eski yanıt kullanılmaz. Amaç hesabı her dil için yeniden
    koşturmamak. ``yama_agaci`` verilirse oradaki ``static/...`` dosyaları
    sunucununkinin yerine gider. Playwright'ın eşzamanlı ``route`` işleyicisi
    iç içe isteklerde kilitlendiği için kullanılmaz (22 Ara ölçümü).
    """
    ADRES = re.compile(r'^/calculate(_\w+)?$|^/api/(ui/cad-plan|flight-vehicle|'
                       r'six-dof[\w-]*|[\w-]*analysis[\w-]*)$')

    def __init__(self, dizin, kok, hedef, yama_agaci=None):
        self.dizin, self.hedef = Path(dizin), hedef.rstrip('/')
        self.dizin.mkdir(parents=True, exist_ok=True)
        self.yama = Path(yama_agaci) if yama_agaci else None
        h = hashlib.sha1()
        for p in sorted((Path(kok) / 'hrma').rglob('*.py')):
            h.update(p.read_bytes())
        self.kod, self.isabet, self.yeni = h.hexdigest(), 0, 0
        disari = self

        class Isleyici(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *_):
                pass

            def do_GET(self):
                disari.isle(self)
            do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_GET
        # birkaç tarayıcı aynı anda bağlanır: 5'lik bekleme kuyruğu bağlantı düşürdü
        sinif = type('AraSunucu', (http.server.ThreadingHTTPServer,), {'request_queue_size': 256})
        self.sunucu = sinif(('127.0.0.1', 0), Isleyici)
        self.sunucu.daemon_threads = True
        # sayfa kapanırken kopan bağlantı kusur değildir; gerisi yazılır
        asil = self.sunucu.handle_error
        self.sunucu.handle_error = lambda *x: isinstance(
            sys.exc_info()[1], ConnectionError) or asil(*x)
        self.url = 'http://127.0.0.1:%d' % self.sunucu.server_port
        threading.Thread(target=self.sunucu.serve_forever, daemon=True).start()

    def kapat(self):
        self.sunucu.shutdown()
        self.sunucu.server_close()

    def dosya(self, yol, govde):
        h = hashlib.sha1((self.kod + yol + '|').encode() + govde)
        return self.dizin / (h.hexdigest() + '.bin')

    def isle(self, i):
        govde = i.rfile.read(int(i.headers.get('content-length') or 0))
        yol = urlsplit(i.path).path
        y = self.yama / yol.lstrip('/') if self.yama and yol.startswith('/static/') else None
        saklanir = i.command == 'POST' and self.ADRES.match(yol)
        d = self.dosya(yol, govde) if saklanir else None
        if y and y.is_file():
            kod, veri = 200, y.read_bytes()
            bas = {'Content-Type': mimetypes.guess_type(y.name)[0] or 'text/plain'}
        elif d and d.exists():
            self.isabet += 1
            tur, veri = d.read_bytes().split(b'\n', 1)
            kod, bas = 200, {'Content-Type': tur.decode()}
        else:
            istek = urllib.request.Request(
                self.hedef + i.path, govde if i.command in ('POST', 'PUT', 'PATCH')
                else None, {k: v.replace(self.url, self.hedef) for k, v in
                            i.headers.items() if k.lower() not in (
                                'host', 'connection', 'accept-encoding', 'content-length')},
                method=i.command)
            try:
                c = ACICI.open(istek, timeout=240)
            except urllib.error.HTTPError as e:
                c = e
            except OSError as e:
                return i.send_error(502, str(e)[:80])
            with c:
                kod, veri = c.code, c.read()
                bas = {k: v.replace(self.hedef, self.url) for k, v in c.headers.items()
                       if k.lower() not in ('connection', 'transfer-encoding',
                                            'content-length', 'server', 'date')}
            if d and kod == 200:
                self.yeni += 1
                d.write_bytes(bas.get('Content-Type', '').encode() + b'\n' + veri)
        try:
            i.send_response(kod)
            for k, v in bas.items():
                i.send_header(k, v)
            i.send_header('Content-Length', str(len(veri)))
            i.end_headers()
            if i.command != 'HEAD':
                i.wfile.write(veri)
        except OSError:                     # sayfa isteği yarıda bıraktı
            pass


class _Yonlendirme(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):         # 3xx tarayıcıya aynen gider
        return None


ACICI = urllib.request.build_opener(_Yonlendirme)


# --- gezinti ----------------------------------------------------------------
ORNEK = {'hibrit': 'Example Hybrid N2O-HTPB 3kN',
         'kati': 'Example Solid KNDX BATES 75mm',
         'sivi': 'Example Liquid LOX-RP1 25kN'}
UZAY = Path('/Users/apple/HRMA-calisma/2026-12-22/uzay-denemesi/'
            'Uzay denemesi LOX-RP1 20kN.hrma')
UZAY_AD = 'Uzay denemesi LOX-RP1 20kN'
ESKI = {'eski_hibrit': ('/hybrid', 'hibrit', 'calculate()'),
        'eski_kati': ('/solid', 'kati', 'calculateSolid()'),
        'eski_sivi': ('/liquid', 'sivi', 'calculateLiquid()')}
#: Yeni belge ekranları: tek görünümlü sayfalar (kılavuzda bir bölüm de açılır).
BELGE = {'belge_formuller': '/yeni/formuller', 'kilavuz': '/yeni/kilavuz',
         'surum': '/yeni/surum-notlari', 'ayarlar': '/yeni/ayarlar'}
#: Analiz ekranı motor başına ayrı ekrandır: kartların uygunluğu motora bağlıdır.
ANALIZ = {'analiz_' + t: t for t in ORNEK}
#: Örnek motorda birkaç saniyede biten analizler; öbür kartlar koşulmadan ölçülür
#: (uzun koşuların sonuç görünümünü tests/ui içindeki kendi testleri ölçer).
KISA_ANALIZ = ('isil', 'calkanti', 'turbopompa')
#: Açılan paneller ve pencereler: üst çubuğu ortak olan üç motor ekranında.
PENCERE = {'pencere_' + t: t for t in ORNEK}
#: Eski sayfalar masaüstü düzenindedir (dar pencere düzeni yazılmadı): yalnız bu genişlikler.
MASAUSTU = {e: (1440, 1280) for e in ('formuller', 'eski_ana', 'saha', *ESKI)}
EKRANLAR = ('acilis', 'sivi', 'uzay', 'hibrit', 'kati', *PENCERE, *ANALIZ, 'tasarim', 'ucus',
            'saha', *BELGE, 'formuller', 'eski_ana', *ESKI)
BITTI = "window.currentResults && !document.querySelector('#hesapla').disabled"
UCUS_BITTI = ('() => { const d = HRMAUcus.durum(); return !d.kosuyor && '
              '(d.U.tamNeden || d.U.tam); }')
DUR_JS = ("() => new Promise(r => { for (const a of document.getAnimations()) "
          "{ try { if (a.effect.getComputedTiming().endTime < 1e7) a.finish(); } "
          "catch (e) {} } requestAnimationFrame(() => requestAnimationFrame(r)); })")


class Gezgin:
    def __init__(self, tarayici, url, cikti, gunluk=print, kare=False):
        self.b, self.url, self.cikti = tarayici, url, Path(cikti)
        self.log, self.kare, self.ayrintili = gunluk, kare, True
        self.bulgular, self.durumlar, self.gezilemeyen = [], [], []
        self.simdi, self.kumeler, self.piksel_hafiza = None, set(), {}
        (self.cikti / 'kirpinti').mkdir(parents=True, exist_ok=True)
        self.sozluk = sozluk_oku()
        self.anahtarlar = set(self.sozluk['en']) | set(self.sozluk['tr'])
        self.dizin = dil_dizini(self.sozluk)
        # Kullanıcının kendi metni (proje adı, açıklaması) sayfanın dili değildir.
        proje = [json.loads(y.read_text(encoding='utf-8')) for y in
                 [*(DEPO / 'examples').glob('*.hrma'), UZAY] if y.exists()]
        self.ozel = sorted({re.sub(r'\s+', ' ', p.get(k) or '').strip()
                            for p in proje for k in ('name', 'description')}
                           - {''} | {'Türkçe', 'English'}, key=len, reverse=True)

    # -- sayfa
    def sayfa(self, dil, genislik):
        s = self.b.new_page(viewport={'width': genislik, 'height': YUKSEKLIK},
                            locale={'tr': 'tr-TR', 'en': 'en-US'}[dil],
                            reduced_motion='reduce')
        s.add_init_script("try{localStorage.setItem('hrma_lang','%s')}catch(e){}" % dil)
        s.add_init_script(KANCA_JS)
        s.on('pageerror', lambda e: self.olay('konsol', 'istisna: ' + str(e)))
        s.on('console', lambda m: self.konsol(m))
        s.on('response', lambda r: r.status >= 400 and self.olay(
            'http', '%d %s %s' % (r.status, r.request.method, urlsplit(r.url).path)))
        s.on('requestfailed', lambda r: 'ABORTED' not in (r.failure or '')
             and self.olay('http', '%s %s' % (r.failure, r.url[:160])))
        return s

    def konsol(self, m):
        # kaynak yükleme hatası http kuralında zaten yazılır
        if m.type == 'error' and 'Failed to load resource' not in m.text and not any(
                y in m.text.lower() for y in eski_esikler.KONSOL_YOKSAY):
            self.olay('konsol', m.text)

    def olay(self, kural, metin):
        if any(y in metin.lower() for y in eski_esikler.KONSOL_YOKSAY):
            return
        ekran, durum = self.simdi or ('?', '?')
        self.bulgular.append({'kural': kural, 'ekran': ekran, 'durum': durum,
                              'metin': metin[:300], 'kutu': None, 'olcum': {}})

    # -- ölçüm
    def olc(self, s, ekran, dil, genislik, hal, gorunum):
        if ekran == 'uzay':                 # aynı ekranın ikinci projesi
            ekran, hal = 'sivi', 'uzay'
        self.simdi = (ekran, '%s/%d/%s/%s' % (dil, genislik, hal, gorunum))
        s.evaluate(DUR_JS)
        s.wait_for_timeout(120)
        v = s.evaluate(OLCUM_JS, SINIR)
        yeni = [b for b in v['bulgu'] if b['kural'] != 'olcum']
        for b in v['bulgu']:
            if b['kural'] == 'olcum':
                self.gezilemeyen.append({'durum': self.simdi, 'neden': b['hata']})
        if v['dil'] != dil:
            self.gezilemeyen.append({'durum': self.simdi, 'neden':
                                     'sayfa %s dilinde açıldı' % v['dil']})
        if not v['yazi']:
            self.gezilemeyen.append({'durum': self.simdi, 'neden':
                                     'ölçülen yazı yok (boş ekran)'})
        for m in v['metinler']:
            t = m['t']
            for ad in self.ozel if len(t) > 12 else ():
                t = t.replace(ad, ' ')
            k = ham_bulgulari(t, self.anahtarlar)
            d = None if m['tur'] == 'girdi' else dil_bulgusu(t.strip(), dil, self.dizin)
            for kural, kanit in k + ([('dil_karismasi', d)] if d else []):
                yeni.append({'kural': kural, 'no': m['no'], 'metin': m['t'][:160],
                             'kutu': [round(x, 1) for x in m['b']], 'kanit':
                             kanit if kural != 'dil_karismasi' else m['t'][:160],
                             'olcum': {'kanit': kanit, 'yer': m['tur']}})
        nolar = sorted({b['no'] for b in yeni if 'secici' not in b})
        if nolar:
            sec = s.evaluate('n => n.map(i => __gkSecici(__gkEls[i]))', nolar)
            sec = dict(zip(nolar, sec))
            for b in yeni:
                b.setdefault('secici', sec.get(b['no']))
        yeni += self.piksel_karsitlik(s, v['piksel'], ekran, genislik)
        if self.kare:                       # gözle bakmak için durumun kendisi
            ad = re.sub(r'[^\w.-]+', '_', '%s_%s' % (ekran, self.simdi[1]))
            (self.cikti / 'kare').mkdir(exist_ok=True)
            s.screenshot(path=str(self.cikti / 'kare' / (ad + '.png')),
                         full_page=genislik <= 1100)
        for b in yeni:
            b.update(ekran=ekran, durum=self.simdi[1])
            a = kume_anahtari(b)
            if a not in self.kumeler:
                self.kumeler.add(a)
                b['kirpinti'] = self.kirp(s, b, hashlib.sha1(a.encode()).hexdigest()[:10])
            self.bulgular.append(b)
        self.durumlar.append({'ekran': ekran, 'durum': self.simdi[1],
                              'yazi': v['yazi'], 'bulgu': len(yeni),
                              't': round(time.time() - self.t0, 1)})

    def piksel_karsitlik(self, s, liste, ekran, genislik):
        """Zemini resim, degrade ya da tuval olan yazı: zemin ekrandan ölçülür."""
        if not liste:
            return []
        from PIL import Image
        import numpy as np
        o, kalan = [], []
        for p in liste:
            a = (ekran, genislik, re.sub(r':nth-of-type\(\d+\)', '', p['secici']),
                 tuple(round(c, 2) for c in p['renk']))
            if a not in self.piksel_hafiza:
                self.piksel_hafiza[a] = None
                kalan.append((a, p))
        if not kalan:
            return []
        s.evaluate("c => { const y = document.createElement('style'); y.id = "
                   "'__gkY'; y.textContent = c; document.head.appendChild(y); }",
                   YAZISIZ_CSS)
        try:
            s.evaluate(SAKLA_JS)
            for _ in range(8):
                g = s.evaluate(
                    'n => n.map(i => { const e = __gkEls[i]; if (!e.isConnected) '
                    'return null; const r = e.getBoundingClientRect(); return '
                    '[r.left, r.top, r.right, r.bottom, innerWidth, innerHeight]; })',
                    [p['no'] for _, p in kalan])
                im = np.asarray(Image.open(io.BytesIO(s.screenshot())).convert('RGB'))
                sonra = []
                for (a, p), r in zip(kalan, g):
                    if r is None:
                        continue
                    x0, y0, x1, y1 = (int(max(0, v)) for v in r[:4])
                    if y0 >= r[5] - 2 or y1 <= 2 or x0 >= r[4] - 2 or x1 <= 2:
                        sonra.append((a, p))
                        continue
                    if p['gorunen']:
                        k = p['kutu']
                        x0, y0 = int(max(0, k[0])), int(max(0, k[1]))
                        x1, y1 = int(k[0] + k[2]) + 1, int(k[1] + k[3]) + 1
                    z = im[y0:y1, x0:x1].reshape(-1, 3).astype(float)
                    if not len(z):
                        continue
                    alfa = p['renk'][3]
                    ya = np.array(p['renk'][:3])
                    orta = np.median(z, axis=0)
                    kk = karsitlik(ya * alfa + orta * (1 - alfa), orta)
                    if kk < p['esik']:
                        o.append({'kural': 'karsitlik', 'no': p['no'],
                                  'secici': p['secici'], 'metin': p['metin'],
                                  'kutu': [round(v, 1) for v in p['kutu']],
                                  'olcum': {'oran': round(kk, 2), 'esik': p['esik'],
                                            'yazi': [round(c) for c in ya],
                                            'zemin': [int(c) for c in orta],
                                            'yontem': 'ekran pikseli (ortanca)'}})
                kalan = sonra
                if not kalan:
                    break
                s.evaluate("i => __gkEls[i].scrollIntoView({block:'center',"
                           "behavior:'instant'})", kalan[0][1]['no'])
        finally:
            s.evaluate("document.getElementById('__gkY')?.remove()")
            s.evaluate(GERI_JS)
        return o

    def kirp(self, s, b, ad):
        """Kusurun ekran kırpıntısı; kusurlu kutu kırmızı çerçeveyle."""
        from PIL import Image, ImageDraw
        if not b.get('kutu') or b.get('no') is None:
            return None
        try:
            s.evaluate(SAKLA_JS)
            # sayfa ölçümden sonra büyüyebilir (eski hibrit): kutu öğeyle kayar
            d = s.evaluate("""([i, k]) => { const e = __gkEls[i], y = __gkYer[i]; if (!e || !e.isConnected) return [0, 0];
              const kay = () => { const r = e.getBoundingClientRect(); return [r.left - y[0], r.top - y[1]]; };
              const o = kay(), cx = k[0] + o[0] + k[2] / 2, cy = k[1] + o[1] + k[3] / 2, st = document.elementsFromPoint(cx, cy);
              if (cx > 0 && cy > 0 && cx < innerWidth && cy < innerHeight && st.some(q => q === e || q.contains(e) && q !== document.body && q !== document.documentElement)) return o;
              e.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' }); return kay(); }""",
                           [b['no'], b['kutu']])
            k, vw = b['kutu'], s.viewport_size
            x, y = k[0] + d[0], k[1] + d[1]
            x0, y0 = max(0, x - 60), max(0, y - 40)
            x1 = min(vw['width'], max(x + k[2] + 60, x0 + 320))
            y1 = min(vw['height'], max(y + k[3] + 40, y0 + 110))
            if x1 - x0 < 8 or y1 - y0 < 8:
                return None
            im = Image.open(io.BytesIO(s.screenshot(clip={
                'x': x0, 'y': y0, 'width': x1 - x0, 'height': y1 - y0}))).convert('RGB')
            ImageDraw.Draw(im).rectangle(
                [x - x0 - 3, y - y0 - 3, x - x0 + k[2] + 3, y - y0 + k[3] + 3],
                outline=(255, 40, 60), width=2)
            yol = 'kirpinti/%s_%s.png' % (b['kural'], ad)
            im.quantize(128).save(self.cikti / yol, optimize=True)
            return yol
        except Exception as e:                       # kırpıntı hüküm vermez
            b['kirpinti_hatasi'] = str(e)[:160]
            return None
        finally:
            s.evaluate(GERI_JS)

    # -- ekran tarifleri: (durum adı, hazırlık) üretir
    def ac(self, s, yol, yeni=False):
        s.goto(self.url + yol)
        if yeni:
            s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                                timeout=30000)
        try:
            s.wait_for_load_state('networkidle', timeout=15000)
        except Exception:
            pass                       # sürekli yoklayan sayfa: ölçüm yine yapılır
        s.evaluate('document.fonts.ready.then(() => 0)')

    def gorunumler(self, s, dolu, kisa):
        """Yeni ekranın sekmeleri; sonuçta her bölüm ayrı görünümdür."""
        for g in s.evaluate("[...document.querySelectorAll('.gor a[href^="
                            "\"#\"]')].map(a => "
                            "a.getAttribute('href').slice(1))"):
            s.click('.gor a[href="#%s"]' % g)
            s.wait_for_timeout(250)
            bol = s.evaluate("[...document.querySelectorAll('.kenar [data-bol]')]"
                             ".filter(e => e.checkVisibility()).map(e => e.dataset.bol)"
                             ) if g == 'sonuc' and dolu else []
            if not bol:
                yield g
                if self.ayrintili:
                    yield from self.secenekler(s, g, dolu, kisa)
            for b in bol[:3] if kisa else bol:
                s.click('.kenar [data-bol="%s"]' % b)
                s.wait_for_timeout(150)
                yield g + '.' + b

    def secenekler(self, s, g, dolu, kisa):
        """Kapalı duran içerik: girdi grupları, uyarı ayrıntıları, seçmeli
        grafikler ve proje menüsü (kapalıyken ölçülemez)."""
        if g == 'calisma':
            # gruplar birbirini kapatır: hepsi birden doğrudan açılır
            s.evaluate("() => { for (const b of document.querySelectorAll('.gr > button"
                       "[aria-expanded=\"false\"]')) { b.setAttribute('aria-expanded', "
                       "'true'); b.nextElementSibling.hidden = false; } for (const d of document."
                       "querySelectorAll('details:not(.menu)')) d.open = true; }")
            s.wait_for_timeout(150)
            yield g + '.açık'
            s.evaluate("() => { for (const d of document.querySelectorAll('details:not"
                       "(.menu)')) d.open = false; const m = document.querySelector("
                       "'details.menu'); if (m) m.open = true; }")
            yield g + '.menü'
            s.evaluate("() => { const m = document.querySelector('details.menu'); "
                       "if (m) m.open = false; }")
        if not dolu or kisa:
            return
        n = s.evaluate("() => { const l = [...document.querySelectorAll('#ekran .hap button"
                       "[aria-pressed=\"false\"]')].filter(e => e.checkVisibility()); "
                       "return l.map(e => e.textContent.trim()); }")
        for ad in n[:8]:
            if s.evaluate("t => { const b = [...document.querySelectorAll('#ekran .hap button')]"
                          ".find(e => e.checkVisibility() && e.textContent.trim() === t); "
                          "if (b) b.click(); return !!b; }", ad):
                s.wait_for_timeout(150)
                yield g + '.' + ad

    def yeni_ekran(self, s, ekran, dil, hal):
        tur = 'sivi' if ekran == 'uzay' else ekran
        ad = UZAY_AD if ekran == 'uzay' else ORNEK[tur]
        self.ac(s, '/yeni/' + tur + ('?project=' + quote(ad) if hal == 'dolu' else ''),
                True)
        if hal == 'dolu':
            s.click('#hesapla')
            s.wait_for_function(BITTI, timeout=240000)
            s.wait_for_load_state('networkidle')
            s.wait_for_timeout(400)

    def ucus(self, s, hal):
        self.ac(s, '/yeni/ucus' + ('?project=' + quote(ORNEK['kati'])
                                   if hal == 'dolu' else ''), True)
        if hal == 'dolu':
            s.wait_for_function(UCUS_BITTI, timeout=240000)
            s.wait_for_timeout(400)

    def ucus_gorunumleri(self, s, dolu):
        """Uçuş ekranının hâlleri: iki kapsam, araç çizimi, açık gruplar."""
        if not dolu:
            yield 'secim'
            return
        for ad, js in (('tirmanis', "HRMAUcus.kapsam('tam')"),
                       ('inis', "HRMAUcus.kapsam('hizli')"),
                       ('arac', "HRMAUcus.gorunum('arac')")):
            s.evaluate(js)
            s.wait_for_timeout(250)
            yield ad
        s.evaluate("() => { document.querySelectorAll('.gr > button[aria-expanded="
                   "\"false\"]').forEach(b => b.click()); document.querySelectorAll("
                   "'details:not(.menu)').forEach(d => { d.open = true; }); }")
        s.wait_for_timeout(200)
        yield 'açık'
        s.evaluate("() => { document.querySelector('details.menu').open = true; }")
        yield 'menü'

    def analiz(self, s, ekran, hal):
        """Analiz ekranı: motor yüklenir; dolu hâlde kısa analizler koşar."""
        self.ac(s, '/yeni/analiz?project=' + quote(ORNEK[ANALIZ[ekran]]), True)
        s.wait_for_function("document.querySelector('.kenar [data-an]:not([disabled])')",
                            timeout=240000)
        if hal != 'dolu':
            return
        for a in KISA_ANALIZ:
            if s.evaluate("a => { HRMAAnaliz.git(a); const d = HRMAAnaliz.durum(a); "
                          "if (d.hal === 'bos') HRMAAnaliz.kos(a); return d.hal; }", a) == 'yok':
                continue
            s.wait_for_function("a => !['kosuyor', 'sor'].includes(HRMAAnaliz.durum(a).hal)",
                                arg=a, timeout=240000)

    def analiz_gorunumleri(self, s, dolu, kisa):
        """Kart kart: boşken hepsi, doluyken yalnız sonucu olanlar (ayrıntılar açık)."""
        for a in s.evaluate("[...document.querySelectorAll('.kenar [data-an]')]"
                            ".map(e => e.dataset.an)"):
            s.evaluate('a => HRMAAnaliz.git(a)', a)
            s.wait_for_function("a => HRMAAnaliz.durum(a).hal !== 'sor'", arg=a, timeout=120000)
            if dolu != (s.evaluate('a => HRMAAnaliz.durum(a).hal', a) in ('tamam', 'hata')):
                continue
            s.evaluate("() => { for (const d of document.querySelectorAll('.pano details'))"
                       " d.open = true; }")
            s.wait_for_timeout(250 if dolu else 100)
            yield a

    def pencereler(self, s, kisa):
        """Açılan paneller: dışa aktarma, proje pencereleri, yapay zekâ paneli."""
        kapat = ("() => { document.querySelectorAll('dialog[open]').forEach(d => d.close()); "
                 "document.querySelectorAll('details.menu').forEach(d => { d.open = false; }); }")
        s.wait_for_selector('details.akm', state='attached', timeout=30000)
        s.evaluate("() => { document.querySelector('details.akm').open = true; }")
        s.wait_for_timeout(250)
        yield 'aktar'
        s.evaluate(kapat)
        for is_ in ('ac', 'farkli'):
            if not s.evaluate("i => { const b = document.querySelector(`.menu [data-is=\"${i}\"]`);"
                              " if (b) b.click(); return !!b; }", is_):
                raise RuntimeError('proje menüsünde %s yok' % is_)
            s.wait_for_selector('dialog[open]', timeout=30000)
            s.wait_for_timeout(200)
            yield 'proje.' + is_
            s.evaluate(kapat)
        s.wait_for_selector('.aipb', timeout=30000)
        s.click('.aipb')
        s.wait_for_timeout(900)
        yield 'yz'
        s.keyboard.press('Escape')
        s.wait_for_timeout(200)

    def belge(self, s, ekran):
        self.ac(s, BELGE[ekran], True)
        if ekran == 'kilavuz':
            s.wait_for_timeout(500)

    def saha(self, s, hal):
        self.ac(s, '/launch-site')
        s.wait_for_timeout(800)
        if hal != 'dolu':
            return
        s.fill('#ls-lat', '42.03')
        s.fill('#ls-lon', '35.05')
        s.press('#ls-lon', 'Enter')
        s.select_option('#ls-vehicle-source', 'project')
        s.wait_for_function("n => [...document.querySelectorAll('#ls-project option')]"
                            ".some(o => o.value === n)", arg=UZAY_AD, timeout=15000)
        s.select_option('#ls-project', UZAY_AD)
        s.wait_for_function("document.querySelector('#ls-v-thrust').value !== ''",
                            timeout=120000)
        s.evaluate("""D => { for (const [k, v] of Object.entries(D)) { const e = document.getElementById(k); e.value = v; for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, { bubbles: true })); } }""",
                   {'ls-a-drymass': '60', 'ls-a-payloadm': '20', 'ls-a-payloadx': '0.4',
                    'ls-a-elev': '87', 'ls-a-azim': '0', 'ls-a-bodylen': '5.2'})
        with s.expect_response(lambda r: 'six-dof' in r.url, timeout=240000):
            s.click('#ls-fly')
        s.wait_for_timeout(2500)

    def tur(self, ekranlar, diller, genislikler, haller, kisa=False):
        self.t0 = time.time()
        for ekran in ekranlar:
            for i, dil in enumerate(diller):
                genislik = tuple(g for g in genislikler if g in MASAUSTU.get(ekran, genislikler))
                if not genislik:
                    continue
                gen = genislik if not kisa else (genislik[0] if i == 0
                                                    else genislik[-1],)
                for hal in haller:
                    if hal == 'bos' and (ekran == 'uzay' or ekran in PENCERE) or hal == 'dolu' \
                            and ekran in ('acilis', 'formuller', 'eski_ana', 'tasarim', *BELGE):
                        continue
                    if kisa and (hal == 'bos') == (ekran in ORNEK or ekran in PENCERE
                                                   or ekran in ('uzay', 'ucus')):
                        continue
                    self.bir(ekran, dil, hal, gen, kisa)
            self.log('%-12s %4d durum, %5d bulgu, %.0f sn' % (
                ekran, len(self.durumlar), len(self.bulgular), time.time() - self.t0))
            rapor_yaz(self.cikti, self, time.time() - self.t0, {'kip': 'yarım'})

    def bir(self, ekran, dil, hal, genislikler, kisa):
        self.simdi = (ekran, '%s/%d/%s/açılış' % (dil, genislikler[0], hal))
        s = self.sayfa(dil, genislikler[0])
        try:
            if ekran in ORNEK or ekran == 'uzay':
                self.yeni_ekran(s, ekran, dil, hal)
            elif ekran == 'saha':
                self.saha(s, hal)
            elif ekran == 'ucus':
                self.ucus(s, hal)
            elif ekran in PENCERE:
                self.yeni_ekran(s, PENCERE[ekran], dil, 'dolu')
            elif ekran in ANALIZ:
                self.analiz(s, ekran, hal)
            elif ekran in BELGE:
                self.belge(s, ekran)
            elif ekran == 'tasarim':
                self.ac(s, '/yeni/tasarim', True)
            elif ekran in ESKI:
                yol, tur, fn = ESKI[ekran]
                self.ac(s, yol + ('?project=' + quote(ORNEK[tur]) if hal == 'dolu' else ''))
                if hal == 'dolu':
                    s.wait_for_timeout(500)
                    s.evaluate(fn + ';0')
                    s.wait_for_function('window.currentResults', timeout=240000)
                    s.wait_for_load_state('networkidle')
                    s.wait_for_timeout(1000)
            else:
                self.ac(s, {'acilis': '/yeni', 'formuller': '/formulas',
                            'eski_ana': '/'}[ekran])
            for g in genislikler:
                self.ayrintili = g in (genislikler[0], genislikler[-1])
                s.set_viewport_size({'width': g, 'height': YUKSEKLIK})
                s.wait_for_timeout(350)
                if ekran in ORNEK or ekran == 'uzay':
                    for gor in self.gorunumler(s, hal == 'dolu', kisa):
                        self.olc(s, ekran, dil, g, hal, gor)
                elif ekran in ANALIZ or ekran in PENCERE or ekran == 'ucus':
                    for gor in (self.ucus_gorunumleri(s, hal == 'dolu') if ekran == 'ucus' else
                                self.pencereler(s, kisa) if ekran in PENCERE else
                                self.analiz_gorunumleri(s, hal == 'dolu', kisa)):
                        self.olc(s, ekran, dil, g, hal, gor)
                else:
                    self.olc(s, ekran, dil, g, hal, 'sayfa')
                    if ekran in ESKI and hal == 'dolu' and g == genislikler[0] and not kisa:
                        self.eski_sekmeler(s, ekran, dil, g, hal)
        except Exception as e:
            self.gezilemeyen.append({'durum': list(self.simdi), 'neden':
                                     str(e).split('\n')[0][:300]})
            self.log('  GEZİLEMEDİ %s: %s' % (self.simdi, str(e).split('\n')[0][:160]))
        finally:
            s.close()

    def eski_sekmeler(self, s, ekran, dil, g, hal):
        sec = '.tab-button:not(.active), .tab:not(.active)'
        n = s.evaluate("q => { const l = [...document.querySelectorAll(q)].filter(e =>"
                       " e.checkVisibility()); l.forEach((e, i) => e.dataset.gk = i);"
                       " return l.length; }", sec)
        for i in range(n):
            s.evaluate("i => document.querySelector(`[data-gk=\"${i}\"]`).click()", i)
            s.wait_for_timeout(300)
            self.olc(s, ekran, dil, g, hal, 'sekme%d' % (i + 1))


# --- tam tur: birkaç tarayıcı süreci aynı anda ----------------------------------
#: Uzun süren iş önce başlar (22–24 Aralık ölçümlerinin sırası).
UZUNLAR = ('hibrit', 'analiz_sivi', 'analiz_hibrit', 'analiz_kati', 'sivi', 'uzay', 'kati')


def paralel_tur(a, url, cikti, gecici, ekranlar, isci, t0):
    """(ekran, dil) çiftlerini ayrı süreçlerde koşar, raporları birleştirir.

    Bir süreç düşerse o çift ``gezilemeyen`` olur: sessizce atlanmaz.
    """
    on = Onbellek(a.onbellek or gecici / 'yanit', a.kok, url, a.yama_agaci)
    sira = [(e, d) for e in sorted(ekranlar, key=lambda x: UZUNLAR.index(x) if x in UZUNLAR
                                   else len(UZUNLAR)) for d in a.dil or DILLER]
    # aynı motorun iki dili art arda başlar: ikincisi yanıtı önbellekten alır
    kilit, sonuc, acik = threading.Lock(), [], {'analiz': 0}

    def isle():
        while True:
            with kilit:
                if not sira:
                    return
                # Sunucu aynı anda iki analiz koşar, üçüncüsünü geri çevirir.
                i = next((i for i, (e, _) in enumerate(sira) if not e.startswith('analiz')
                          or acik['analiz'] < 2), None)
                if i is not None:
                    ekran, dil = sira.pop(i)
                    analiz = ekran.startswith('analiz')
                    acik['analiz'] += analiz
            if i is None:
                time.sleep(.5)
                continue
            yer = cikti / 'parca' / ('%s_%s' % (ekran, dil))
            komut = [sys.executable, __file__, '--isci-ici', '--isci', '1', '--url', on.url,
                     '--cikti', str(yer), '--sayfa', ekran, '--dil', dil,
                     *(['--kare'] if a.kare else [])]
            for g in a.genislik or ():
                komut += ['--genislik', str(g)]
            for h in a.hal or ():
                komut += ['--hal', h]
            b, r = time.time(), None
            try:
                yer.mkdir(parents=True, exist_ok=True)
                with open(yer / 'gunluk.txt', 'w') as f:
                    kod = subprocess.run(komut, stdout=f, stderr=subprocess.STDOUT).returncode
            except Exception as exc:                 # başlatılamayan süreç turu kilitlemez
                kod = '%s (%s)' % (type(exc).__name__, exc)
            if (yer / 'rapor.json').exists():
                r = json.loads((yer / 'rapor.json').read_text(encoding='utf-8'))
            if r is None or r.get('kip') == 'yarım':
                r = r or {'kusurlar': [], 'durumlar': [], 'gezilemeyen': []}
                r['gezilemeyen'].append({'durum': [ekran, dil], 'neden': 'süreç %s ile '
                                         'bitti, günlük: %s' % (kod, yer / 'gunluk.txt')})
            with kilit:
                acik['analiz'] -= analiz
                sonuc.append((yer.relative_to(cikti), r))
                print('%-16s %s %4d durum, %3d kusur, %3.0f sn (%.0f)' % (
                    ekran, dil, len(r['durumlar']), len(r['kusurlar']), time.time() - b,
                    time.time() - t0), flush=True)
    isciler = [threading.Thread(target=isle) for _ in range(isci)]
    for t in isciler:
        t.start()
    for t in isciler:
        t.join()
    kume = {}
    for yer, r in sonuc:
        for c in r['kusurlar']:
            if c.get('kirpinti'):
                c['kirpinti'] = str(yer / c['kirpinti'])
            if c['kimlik'] in kume:
                kume[c['kimlik']]['durumlar'] += c['durumlar']
            else:
                kume[c['kimlik']] = c
    kume = sorted(kume.values(), key=lambda g: (
        -g['onem'], list(KURALLAR).index(g['kural']), -len(g['durumlar']), g['kimlik']))
    return rapor_birles(cikti, kume, [x for _, r in sonuc for x in r['durumlar']],
                        [x for _, r in sonuc for x in r['gezilemeyen']], time.time() - t0,
                        {'kip': 'tam', 'isci': isci, 'onbellek': {
                            'yeniden_verilen': on.isabet, 'hesaplanan': on.yeni}})


# --- rapor ------------------------------------------------------------------
def rapor_yaz(cikti, g, sure, ek):
    return rapor_birles(cikti, kumele(g.bulgular), g.durumlar, g.gezilemeyen, sure, ek)


def rapor_birles(cikti, kume, durumlar, gezilemeyen, sure, ek):
    r = {'sema': 'hrma-gorsel-kapi/1', 'sinir': SINIR, 'sure_s': round(sure, 1),
         'durum_sayisi': len(durumlar), 'kume_sayisi': len(kume),
         'bulgu_sayisi': sum(len(c['durumlar']) for c in kume), 'gezilemeyen': gezilemeyen,
         'kural_sayilari': {k: sum(c['kural'] == k for c in kume) for k in KURALLAR},
         'ekran_sayilari': {e: sum(c['ekran'] == e for c in kume)
                            for e in sorted({c['ekran'] for c in kume})},
         **ek, 'kusurlar': kume, 'durumlar': durumlar}
    cikti = Path(cikti)
    (cikti / 'rapor.json').write_text(json.dumps(r, ensure_ascii=False, indent=1),
                                      encoding='utf-8')
    (cikti / 'ozet.html').write_text(ozet_html(r), encoding='utf-8')
    return r


def ozet_html(r):
    """Tek sayfalık özet: sayılar, sonra önem sırasıyla kusurlar."""
    e = html.escape
    sat = ''.join('<tr><td>%s<td>%s<td>%d' % (e(k), e(KURALLAR[k][1]), n)
                  for k, n in r['kural_sayilari'].items())
    kus = ''.join(
        '<section><h3>%d. %s, %s</h3><p>%s</p><p><code>%s</code></p><p>%d durumda: %s</p>%s</section>'
        % (i, e(KURALLAR[c['kural']][1]), e(c['ekran']), e(c['metin'][:160]),
           e(c['secici'] or '–'), len(c['durumlar']), e(', '.join(c['durumlar'][:4])),
           '<img loading="lazy" src="%s" alt="">' % e(c['kirpinti']) if c['kirpinti'] else '')
        for i, c in enumerate(r['kusurlar'][:80], 1))
    ge = ''.join('<li>%s: %s' % (e(str(x['durum'])), e(x['neden']))
                 for x in r['gezilemeyen'])
    return ('<!doctype html><html lang="tr"><meta charset="utf-8"><title>Görsel kapı'
            '</title><style>body{font:15px/1.5 system-ui;margin:32px auto;max-width:'
            '980px;padding:0 20px;color:#16191c}td{padding:3px 14px 3px 0;border-top:'
            '1px solid #ddd}section{border-top:1px solid #ccc;margin-top:18px}img{max-'
            'width:100%%;border:1px solid #bbb}code{font-size:13px}</style><h1>Görsel '
            'kapı</h1><p>%d durum gezildi, %d kusur kümesi, %.0f saniye. Gezilemeyen: '
            '%d.</p><ul>%s</ul><table>%s</table><h2>Kusurlar (önem sırasıyla, ilk 80)'
            '</h2>%s</html>') % (r['durum_sayisi'], r['kume_sayisi'], r['sure_s'],
                                 len(r['gezilemeyen']), ge, sat, kus)


def cikis_kodu(r, taban=None):
    """2: ölçülemeyen durum var; 1: (tabana göre yeni) kusur var; 0: temiz."""
    if r['gezilemeyen'] or not r['durum_sayisi']:
        return 2
    eski = {c['kimlik'] for c in (taban or {}).get('kusurlar', [])}
    return int(any(c['kimlik'] not in eski for c in r['kusurlar']))


def _kes(*_):
    """SIGTERM: sunucuyu kapat, hemen çık (tarayıcı sürücü borusuyla kapanır).

    ``sys.exit`` Playwright döngüsünün içinde yutuldu ve süreç bir çekirdeği
    27 dakika boşa döndürdü (22 Ara ölçümü).
    """
    if Sunucu.acik is not None:
        Sunucu.acik.__exit__()
    os._exit(2)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--cikti', default=None, help='rapor dizini')
    p.add_argument('--kisa', action='store_true', help='CI kipi: örnek motorlar, '
                   'TR en geniş + EN en dar, seçili bölümler')
    p.add_argument('--sayfa', action='append', choices=EKRANLAR)
    p.add_argument('--dil', action='append', choices=DILLER)
    p.add_argument('--genislik', action='append', type=int)
    p.add_argument('--hal', action='append', choices=('bos', 'dolu'))
    p.add_argument('--taban', help='önceki rapor.json: yalnız yeni kusur kırar')
    p.add_argument('--port', type=int, default=PORT)
    p.add_argument('--kok', default=str(DEPO), help='sunulacak HRMA ağacı')
    p.add_argument('--yama-agaci', help='içindeki static/... dosyaları sunucununkinin '
                   'yerine verilir (yamayı uygulamadan sınama)')
    p.add_argument('--url', help='açık sunucuya bağlan (proje dizinini çağıran hazırlar; '
                   'sunucu kapatılmaz)')
    p.add_argument('--kare', action='store_true', help='her durumun ekran görüntüsünü de yaz '
                   '(kare/ dizini; gözle bakmak için)')
    p.add_argument('--eski', action='store_true', help='eski sayfaları da gez (/, /hybrid, /solid, '
                   '/liquid). Bilinen kusurları var: --taban ile yalnız yenisi aranır')
    p.add_argument('--isci', type=int, help='aynı anda koşan tarayıcı süreci (varsayılan: '
                   'tam turda %d, süzülmüş ya da kısa turda 1)' % ISCI)
    p.add_argument('--onbellek', help='hesap yanıtlarının saklandığı dizin')
    p.add_argument('--isci-ici', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print('playwright kurulu değil: ölçüm yapılamadı', file=sys.stderr)
        return 2
    signal.signal(signal.SIGTERM, _kes)
    if hasattr(signal, 'SIGUSR1'):          # takılırsa: kill -USR1 <pid> yığını yazar
        faulthandler.register(signal.SIGUSR1)
    t0 = time.time()
    cikti = Path(a.cikti or tempfile.mkdtemp(prefix='gorsel-kapi-'))
    cikti.mkdir(parents=True, exist_ok=True)
    gecici = Path(tempfile.mkdtemp(prefix='gk-', dir=cikti))
    try:
        (gecici / 'projeler').mkdir()
        for y in [*(DEPO / 'examples').glob('*.hrma'), *([UZAY] if UZAY.exists() else [])]:
            shutil.copy(y, gecici / 'projeler' / y.name)
        ekranlar = a.sayfa or [x for x in EKRANLAR if x not in (
            ('uzay',) if a.kisa else ()) and (a.eski or x not in ('eski_ana', *ESKI))]
        haller = a.hal or ('bos', 'dolu')
        sunucu = (contextlib.nullcontext(argparse.Namespace(url=a.url.rstrip('/')))
                  if a.url else Sunucu(a.kok, a.port, gecici / 'projeler',
                                       cikti / 'sunucu.log'))
        isci = a.isci or (1 if a.kisa or a.sayfa else ISCI)
        if isci > 1:
            with sunucu as sn:
                r = paralel_tur(a, sn.url, cikti, gecici, ekranlar, isci, t0)
            return bitir(r, a, cikti)
        with sunucu as sn, sync_playwright() as pw:
            b = tarayici_ac(pw)
            try:
                surum = b.version
                on = argparse.Namespace(url=sn.url, isabet=0, yeni=0) if a.isci_ici else \
                    Onbellek(a.onbellek or gecici / 'yanit', a.kok, sn.url, a.yama_agaci)
                g = Gezgin(b, on.url, cikti, lambda m: print(m, flush=True), a.kare)
                g.tur(ekranlar, a.dil or DILLER, tuple(a.genislik or GENISLIKLER),
                      haller, a.kisa)
            finally:
                b.close()
        # kısa kip uzay projesini hiç gezmez: yokluğu CI'yı düşürmez
        if not a.kisa and not UZAY.exists() and {'uzay', 'saha'} & set(ekranlar):
            g.gezilemeyen.append({'durum': ['uzay', '-'], 'neden':
                                  'proje dosyası yok: %s' % UZAY})
        r = rapor_yaz(cikti, g, time.time() - t0, {
            'kip': 'kısa' if a.kisa else 'tam', 'tarayici': surum,
            'onbellek': {'yeniden_verilen': on.isabet, 'hesaplanan': on.yeni}})
    finally:
        shutil.rmtree(gecici, ignore_errors=True)
    return bitir(r, a, cikti)


def bitir(r, a, cikti):
    taban = json.loads(Path(a.taban).read_text(encoding='utf-8')) if a.taban else None
    kod = cikis_kodu(r, taban)
    print('%d durum, %d kusur kümesi, %.0f sn, gezilemeyen %d -> çıkış %d; %s' % (
        r['durum_sayisi'], r['kume_sayisi'], r['sure_s'], len(r['gezilemeyen']), kod,
        cikti / 'ozet.html'))
    return kod


if __name__ == '__main__':
    sys.exit(main())

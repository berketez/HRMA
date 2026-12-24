"""CalculiX ``.inp`` yazıcı — aynı ``Model3D``'den (V308 FEA3D kalem 5; F1b).

Amaç: HRMA'nın 3B FEA modelini, bağımsız ikinci yol (CalculiX ``ccx``) ile
AYNI ağ, AYNI eleman, AYNI kısıt ve yükle yeniden çözdürmek (karar §27-11:
ccx pakete girmez; yalnız doğrulama ikinci yolu). Çıktı ``*NODE``,
``*ELEMENT, TYPE=C3D10`` (``TET10_TO_CCX`` sırası), malzeme + katı kesit,
``*BOUNDARY``, MPC → ``*EQUATION``, ``*STEP`` / ``*STATIC``, ``*DLOAD …
P{f+1}`` (yüz numarası ccx F1..F4; pozitif basınç yüzeyi içe iter — bizim
``PressureLoad`` ile aynı işaret, V31 rapor §10), ``*CLOAD`` ve çıktı
istekleri (``.frd`` düğüm U/S, ``.dat`` düğüm U + integrasyon noktası S).

GÜVENLİK (fail-closed)
----------------------
* İstemci metni dosyaya HAM GİRMEZ: grup, malzeme, kısıt ve adım adları
  dosyaya yazılmaz. Küme/malzeme adları üretilir (``NS_<k>``, ``ES_<k>``,
  ``MAT_<k>``; beyaz liste ``INP_NAME_RE``); kullanıcı adı → üretilen ad
  eşlemesi yalnız dönüş değerinde (``InpDeck.names``) durur. Başlık
  yorumunda yalnız sabit metin ve doğrulanmış onaltılık ağ imzası var.
* Sayılar yalnız sonlu ``float`` / ``int``'ten ``%.14g`` ile yazılır (alan
  en çok ``INP_FIELD_MAX`` = 20 karakter; bağıl yuvarlama ≤ 5e-15); satır
  başına en çok ``INP_MAX_LINE`` karakter.
* Dosya yolu dışarı kaçamaz: iş adı ``INP_JOB_RE``; hedef dizin var olan
  mutlak dizin; son yol ``realpath`` ile dizinin içinde; var olan dosya ya
  da sembolik bağ ÜZERİNE YAZILMAZ.
* Boyut tavanı ``INP_MAX_BYTES``: kestirim üretimden ÖNCE, gerçek boyut
  yazmadan önce denetlenir.
* Desteklenmeyen özellik (ısıl adım, gövde kuvveti, homojen olmayan
  ayna/çevrimsel MPC, adım başına aralık kapatma) → ``InpError`` (sessiz
  atlama yok).

ÖN YÜK VE ARALIK (V308 FEA3D-F1B2; CalculiX 2.23 kılavuzu,
http://www.dhondt.de/ccx_2.23.pdf, 19 Kas 2026 okundu)
-------------------------------------------------------------------
* Ön yük kesiti ``*PRE-TENSION SECTION`` ile DEĞİL, kılavuzun genel doğrusal
  MPC'siyle (``*EQUATION``, §7.52) yazılır: çözücüyle AYNI artırılmış ağ
  (``pretension3d``: kopya düğümler, A yanı yeniden bağlı) + kesit başına
  hiçbir elemana ait olmayan referans düğüm; düğüm çifti başına u_A,k −
  u_B,k − n_k·u_ref,1 = 0. Gerekçe: §7.107 (s. 578) "yüzey, yüzü yüzeyde
  olmayan elemanların kenar/köşesini içermemeli" der; Kuhn ağında bu
  sağlanamaz (her hücrede 4 tet düzleme yalnız köşe/kenarla değer). Kuvvet
  ``*CLOAD`` ref, 1; kısalma ``*BOUNDARY`` ref, 1, 1, d; kilit ``*BOUNDARY,
  FIXED`` ref, 1, 1 (§7.4 s. 413: FIXED önceki adımın deformasyonunu
  dondurur).
* Aralık çifti → ``GAPUNI`` elemanı (düğüm 1 = i, düğüm 2 = j) + ``*GAP``
  (§7.65 s. 520): d + n·(u2 − u1) ≥ 0, HRMA ile aynı biçim. ccx bunu
  CEZALI yayla benzetir (denk. 249; kapalı çiftte p = K·d − σ∞, açık çiftte
  σ∞ çekme). ``penalty_stiffness`` verilmişse K olarak yazılır; ``None`` ise
  alan boş kalır → ccx varsayılanı (1e12, σ∞ 1e-3). HRMA'nın kesin yolu ile
  ccx arasındaki fark bu yüzden beyanlıdır (``InpDeck.info['gap_sets']``).
* Aralıklı adım ``*STEP, NLGEOM`` ile yazılır. ÖLÇÜLDÜ (19 Kas): NLGEOM'suz
  adımda ccx GAPUNI'yi u = 0'da BİR KEZ doğrusallaştırır, temas yinelemesi
  yapmaz (§6.7.4 s. 218: "doğrusal hesapta denklemler bir kez
  doğrusallaştırılıp çözülür"; §7.125: yineleme NLGEOM'lu adımda). Böylece
  açık başlayan çift hiç kapanmaz, g0 = 0 çifti K/2'lik iki yönlü yay olur
  ve sonuç SESSİZCE yanlış çıkar. NLGEOM ccx çözümüne geometrik doğrusal
  olmama katar; HRMA küçük şekil değiştirmelidir, fark O(ε) beyanlıdır.
* ``*GAP`` satırına yay K (``penalty_stiffness``; yoksa kılavuz varsayılanı
  ``INP_GAP_DEFAULT_STIFFNESS`` AÇIKÇA) ve −∞'daki çekme σ∞ =
  ``INP_GAP_TENSION_INF`` yazılır.
* Aralıklı adımda ccx yakınsama ölçütleri ``INP_FIELD_CONTROLS`` ile
  sıkılaştırılır (§7.24 s. 445; varsayılan Rn 0,005 / Cn 0,01 kıyas bandını
  bozar).
* ``all_steps=True`` bütün adımları sırayla yazar; yükler adım başına
  TOPLAM olduğundan her adımda ``OP=NEW`` ile önceki yükler kaldırılır.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

import numpy as np

from hrma.fea3d.model import (BodyForceLoad, DisplacementBC, Model3D,
                              NodalForceLoad, PressureLoad, Pretension)
from hrma.fea3d.solve3d import SolverError
from hrma.mesh.topology import TET10_TO_CCX

__all__ = ['INP_SCHEMA', 'INP_MAX_BYTES', 'INP_MAX_LINE', 'INP_FIELD_MAX',
           'INP_NUMBER_FORMAT', 'INP_JOB_RE',
           'INP_NAME_RE', 'INP_COEF_DROP', 'INP_FIELD_CONTROLS',
           'INP_GAP_DEFAULT_STIFFNESS', 'INP_GAP_TENSION_INF', 'InpError',
           'InpDeck', 'render_inp', 'write_inp']

INP_SCHEMA = 'hrma.fea3d.inp3d.v1'
#: HRMA seçimi (güvenlik tavanı): yazılacak .inp en çok 64 MiB. V1 kabul ağı
#: (68 145 DOF) ≈ 3 MB ölçüldü (RAPOR); en büyük ölçülmüş çözücü tavanı
#: (110 349 DOF) bunun ~2 katıdır — tavan ~10 kat pay bırakır.
INP_MAX_BYTES = 64 * 1024 * 1024
#: CalculiX girdi satırı en çok 132 karakter okur (ccx 2.23 kılavuzu,
#: "Input deck format"); taşan satır sessizce kesilir → yazmadan ret.
INP_MAX_LINE = 132
#: ccx sayı alanı genişliği: ÖLÇÜLDÜ (19 Kas, ccx 2.23) — 22 karakterlik
#: ``3.0616169978683832E-18`` "*ERROR reading *NODE" verdi. ``%.14g`` en
#: kötü durumda (``-1.2345678901234e-05``) 20 karakterdir; 14 anlamlı
#: basamak bağıl ≤ 5e-15 yuvarlar (kalem 6 bandının tabanı 2e-6'nın çok
#: altında).
INP_FIELD_MAX = 20
INP_NUMBER_FORMAT = '%.14g'
INP_JOB_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,39}$')
INP_NAME_RE = re.compile(r'^(NS|ES|MAT|EG)_[0-9]{1,6}$|^(NALL|EALL)$')
#: Aralıklı (doğrusal olmayan) adımda ccx ``*CONTROLS, PARAMETERS=FIELD``
#: ikinci satırı (kılavuz §7.24 s. 445 alan sırası: Rn, Cn, q0, qu, Rp, ε,
#: Cε, Rl). HRMA seçimi: Rn = Cn = Rp = 1e-9 (varsayılan 0,005 / 0,01 /
#: 0,02 kıyası %0,5 mertebesinde bırakabilir); q0, qu boş (varsayılan); ε,
#: Cε, Rl varsayılan değerleri (1e-5, 1e-3, 1e-8).
INP_FIELD_CONTROLS = (1e-9, 1e-9, None, None, 1e-9, 1e-5, 1e-3, 1e-8)
#: ccx ``*GAP`` yay sabiti varsayılanı [kuvvet/uzunluk] (kılavuz §7.65 s.
#: 520). HRMA kesin yolunda (``penalty_stiffness=None``) ccx'e bu değer
#: AÇIKÇA yazılır (σ∞ alanı ondan sonra geldiği için boş bırakılamaz).
INP_GAP_DEFAULT_STIFFNESS = 1e12
#: ccx ``*GAP`` −∞'daki çekme kuvveti σ∞ [N]. Kılavuz varsayılanı 1e-3
#: "kuvvet birimi"dir (birim sisteminden bağımsız mutlak sayı): SI'da açık
#: çift başına 1 mN çekme demektir ve küçük yüklü kıyası bozar (ölçüldü:
#: (c) 0,5·F_c'de 6,4e-5). HRMA seçimi 1e-9 N: denk. 249'daki geçiş
#: genişliği ε = π·σ∞/K ≈ 3e-21 m, yani pratikte keskin tek yönlü yay.
INP_GAP_TENSION_INF = 1e-9
#: *EQUATION katsayısı: bağımlı terim 1'e ölçeklidir; |a| < 1e-14 olan
#: bağımsız terim yuvarlama artığıdır (dönme matrisinin sıfır girdileri,
#: QR artığı) ve yazılmaz. HRMA seçimi, MPC rank toleransının (1e-10)
#: dört mertebe altında.
INP_COEF_DROP = 1e-14
#: Bir *EQUATION satırına en çok 4 terim (12 giriş) yazılır; kalanı alt
#: satıra devam eder (ccx/Abaqus *EQUATION biçimi).
_TERIM_SATIR = 4
_SAYI_SATIR = 16


class InpError(ValueError):
    """``.inp`` üretilemedi (desteklenmeyen özellik, güvenlik kapısı)."""


@dataclass
class InpDeck:
    """Üretilen metin + kullanıcı adı → dosyadaki ad eşlemesi."""
    text: str
    names: dict = field(default_factory=dict)
    info: dict = field(default_factory=dict)


def _f(x):
    v = float(x)
    if not math.isfinite(v):
        raise InpError('sonlu olmayan sayı .inp\'e yazılamaz')
    m = INP_NUMBER_FORMAT % v
    if len(m) > INP_FIELD_MAX:  # biçim bunu dışlar; savunma
        raise InpError(f'sayı alanı {len(m)} karakter > {INP_FIELD_MAX}')
    return m


def _ad(ad):
    if not INP_NAME_RE.match(ad):  # üretilen ad; savunma
        raise InpError('iç hata: üretilen küme adı beyaz listede değil')
    return ad


def _liste(satirlar, sayilar):
    sayilar = [int(s) for s in sayilar]
    for i in range(0, len(sayilar), _SAYI_SATIR):
        satirlar.append(', '.join(str(s) for s in
                                  sayilar[i:i + _SAYI_SATIR]))


def _kestirim(model):
    # düğüm satırı ≤ ~80, eleman ≤ ~90, yüz yükü ≤ ~40 karakter
    return 80 * model.n_nodes + 90 * model.n_elems + 40 * model.n_elems * 4


def _denetle(model: Model3D, step):
    if step.kind != 'static':
        raise InpError(f'{step.kind!r} adımı .inp yazıcısında yok (static)')
    if model.gaps and not step.active_gaps:
        raise InpError(f'{step.name}: aralık çiftleri bu adımda kapalı — ccx '
                       'GAPUNI elemanı adım başına kapatılamaz; .inp yazılmaz')
    if model.temperature is not None:
        raise InpError('sıcaklık alanı bu yazıcıda yok (F3/F4)')
    for ad in step.active_loads:
        y = model.load(ad)
        if isinstance(y, BodyForceLoad):
            raise InpError('gövde kuvveti ccx kıyasıyla doğrulanmadı; .inp '
                           'yazıcısında yok')
        if not isinstance(y, (PressureLoad, NodalForceLoad)):
            raise InpError(f'{type(y).__name__} .inp yazıcısında yok')


def _onyuk_agi(model, adimlar):
    """Ön yüklü modelde artırılmış ağ (çözücüyle AYNI kurulum) ya da None."""
    if not any(isinstance(m, Pretension) for m in model.mpcs):
        return None
    from hrma.fea3d import pretension3d as pt
    try:
        pm = pt.build_pretension_mesh(model)
        for st in adimlar:
            pt.check_constraints_on_cut(model, pm, st, model.gaps)
    except SolverError as exc:
        raise InpError(str(exc)) from exc
    return pm


def _aralik_kumeleri(model):
    """(g0, n, K) eşsiz üçlüsüne göre GAPUNI kümeleri."""
    kumeler = {}
    for g in model.gaps:
        for k in range(g.pairs.shape[0]):
            anahtar = (float(g.initial_gap[k]),
                       tuple(float(x) for x in g.direction[k]),
                       g.penalty_stiffness)
            kumeler.setdefault(anahtar, []).append(
                (int(g.pairs[k, 0]), int(g.pairs[k, 1])))
    return kumeler


def _adim_yaz(s, model, step, names, ilk, pm, ref, aralikli):
    s.append('*STEP, NLGEOM' if aralikli else '*STEP')
    s.append('*STATIC')
    if aralikli:
        s.append('*CONTROLS, PARAMETERS=FIELD')
        s.append(', '.join('' if v is None else _f(v)
                           for v in INP_FIELD_CONTROLS))
    onyuk_cload, bnd, fixed = [], [], []
    if pm is not None:
        for sec in pm.sections:
            r = ref[sec.s_index]
            if step.pretension_mode == 'lock':
                fixed.append(f'{r}, 1, 1')
            elif sec.kind == 'displacement':
                bnd.append(f'{r}, 1, 1, {_f(sec.value)}')
            else:
                onyuk_cload.append(f'{r}, 1, {_f(sec.value)}')
    if fixed:
        s.append('*BOUNDARY, FIXED')
        s += fixed
    if bnd:
        s.append('*BOUNDARY')
        s += bnd
    dload, cload = [], []
    for ad in step.active_loads:
        y = model.load(ad)
        if isinstance(y, PressureLoad):
            dload.append(('*DLOAD', [f'{int(e) + 1}, P{int(f) + 1}, '
                                     f'{_f(y.pressure)}' for e, f in
                                     model.groups[y.face_group].ids]))
        else:
            ns = names['node_sets'][y.node_group]
            cload.append(('*CLOAD', [f'{ns}, {d + 1}, {_f(y.force[d])}'
                                     for d in range(3) if y.force[d] != 0.0]))
    if ilk:
        # ilk adım: F1b-1 düzeni (yük başına kart, adım sırasıyla) korunur
        for ad in step.active_loads:
            y = model.load(ad)
            kart = dload if isinstance(y, PressureLoad) else cload
            baslik, satirlar = kart.pop(0)
            s.append(baslik)
            s += satirlar
        if onyuk_cload:
            s.append('*CLOAD')
            s += onyuk_cload
    else:
        # sonraki adım: yükler TOPLAM → önceki adımın yükleri OP=NEW ile
        # kaldırılır (kılavuz §7.15 / §7.44), sonra bu adımınkiler yazılır
        s.append('*CLOAD, OP=NEW')
        s += onyuk_cload
        for _, satirlar in cload:
            s += satirlar
        s.append('*DLOAD, OP=NEW')
        for _, satirlar in dload:
            s += satirlar
    s.append('*NODE FILE')
    s.append('U')
    s.append('*EL FILE')
    s.append('S')
    s.append('*NODE PRINT, NSET=NALL')
    s.append('U')
    s.append('*EL PRINT, ELSET=EALL')
    s.append('S')
    s.append('*END STEP')


def render_inp(model: Model3D, step_name=None, all_steps=False) -> InpDeck:
    """``Model3D`` → CalculiX metni (yazmadan). Bkz. modül notu.

    ``all_steps=True``: bütün adımlar sırayla (kilit kipi için gerekli);
    aksi hâlde yalnız ``step_name`` (yoksa ilk) adımı. Kilit kipli adım
    tek başına yazılmaz (önceki adımın deformasyonuna dayanır)."""
    if not isinstance(model, Model3D):
        raise InpError('model bir Model3D olmalı')
    if all_steps:
        adimlar = list(model.steps)
    else:
        adimlar = [model.steps[0] if step_name is None
                   else model.step(step_name)]
        if adimlar[0].pretension_mode == 'lock' and any(
                isinstance(m, Pretension) for m in model.mpcs):
            raise InpError(f'{adimlar[0].name}: kilit kipli adım önceki '
                           'adıma dayanır; all_steps=True ile yazın')
    for st in adimlar:
        _denetle(model, st)
    step = adimlar[0]
    if _kestirim(model) > INP_MAX_BYTES:
        raise InpError(f'.inp kestirimi {_kestirim(model)} bayt > tavan '
                       f'{INP_MAX_BYTES} (ağ sınırı)')
    pm = _onyuk_agi(model, adimlar)
    X = model.nodes if pm is None else pm.nodes
    E = model.elements if pm is None else pm.elements
    names = {'node_sets': {}, 'element_sets': {}, 'materials': {}}
    s = []
    s.append(f'** {INP_SCHEMA} -- HRMA fea3d (hrma.fea3d.inp3d)')
    imza = model.mesh_signature_computed
    if not re.fullmatch(r'[0-9a-f]{16,64}', str(imza)):
        raise InpError('ağ imzası onaltılık değil')
    s.append(f'** mesh_signature {imza}')
    s.append('*NODE, NSET=NALL')
    for i, (x, y, z) in enumerate(X, start=1):
        s.append(f'{i}, {_f(x)}, {_f(y)}, {_f(z)}')
    ref = []
    if pm is not None:
        # referans düğüm: hiçbir elemana ait değil; konumu önemsiz (§7.107)
        for sec in pm.sections:
            ref.append(X.shape[0] + 1 + sec.s_index)
            px, py, pz = sec.point
            s.append(f'{ref[-1]}, {_f(px)}, {_f(py)}, {_f(pz)}')
    s.append('*ELEMENT, TYPE=C3D10, ELSET=EALL')
    perm = list(TET10_TO_CCX)
    for i, row in enumerate(E, start=1):
        s.append(f'{i}, ' + ', '.join(str(int(n) + 1) for n in row[perm]))
    aralik = _aralik_kumeleri(model) if model.gaps else {}
    gap_bilgi = []
    eid = E.shape[0]
    for k, (anahtar, ciftler) in enumerate(sorted(
            aralik.items(), key=lambda t: repr(t[0])), start=1):
        eg = _ad(f'EG_{k}')
        s.append(f'*ELEMENT, TYPE=GAPUNI, ELSET={eg}')
        for i, j in ciftler:
            eid += 1
            s.append(f'{eid}, {i + 1}, {j + 1}')
        gap_bilgi.append((eg, anahtar, len(ciftler)))
    # malzeme + kesit
    for k, (grup, mat) in enumerate(sorted(model.sections.items()), start=1):
        es = _ad(f'ES_{k}')
        names['element_sets'][grup] = es
        s.append(f'*ELSET, ELSET={es}')
        _liste(s, model.groups[grup].ids + 1)
    for k, mat in enumerate(sorted(model.materials), start=1):
        ma = _ad(f'MAT_{k}')
        names['materials'][mat] = ma
        M = model.materials[mat]
        s.append(f'*MATERIAL, NAME={ma}')
        s.append('*ELASTIC')
        s.append(f'{_f(M.E)}, {_f(M.nu)}')
    for grup, mat in sorted(model.sections.items()):
        s.append(f'*SOLID SECTION, ELSET={names["element_sets"][grup]}, '
                 f'MATERIAL={names["materials"][mat]}')
    gap_sets = []
    for eg, (g0, n, K), say in gap_bilgi:
        s.append(f'*GAP, ELSET={eg}')
        Kc = INP_GAP_DEFAULT_STIFFNESS if K is None else K
        s.append(', '.join([_f(g0), _f(n[0]), _f(n[1]), _f(n[2]), '',
                            _f(Kc), _f(INP_GAP_TENSION_INF)]))
        gap_sets.append({'elset': eg, 'n_elements': say, 'clearance': g0,
                         'direction': list(n), 'spring_stiffness': Kc,
                         'spring_stiffness_source': (
                             'penalty_stiffness' if K is not None else
                             'ccx varsayılanı (kılavuz §7.65), açıkça'),
                         'tension_at_minus_inf': INP_GAP_TENSION_INF,
                         'nlgeom': True})
    # düğüm kümeleri (sınır koşulu / düğüm kuvveti)
    gerekli = []
    for b in model.bcs:
        if isinstance(b, DisplacementBC):
            gerekli.append(b.node_group)
    for st in adimlar:
        for ad in st.active_loads:
            y = model.load(ad)
            if isinstance(y, NodalForceLoad):
                gerekli.append(y.node_group)
    for grup in sorted(set(gerekli)):
        ns = _ad(f'NS_{len(names["node_sets"]) + 1}')
        names['node_sets'][grup] = ns
        s.append(f'*NSET, NSET={ns}')
        _liste(s, model.groups[grup].ids + 1)
    # sınır koşulları — sabit DOF kümesi ÇÖZÜCÜYLE AYNI yoldan (çelişen
    # değer adlı hata; ``solve3d._kisitlar``)
    from hrma.fea3d.solve3d import _kisitlar
    try:
        sd, sv = _kisitlar(model, bos_izin=True)
    except SolverError as exc:
        raise InpError(str(exc)) from exc
    bc_satir = []
    for b in model.bcs:
        if not isinstance(b, DisplacementBC):
            continue
        for d in b.dofs:
            bc_satir.append(f'{names["node_sets"][b.node_group]}, {d + 1}, '
                            f'{d + 1}, {_f(b.value)}')
    if bc_satir:
        s.append('*BOUNDARY')
        s += bc_satir
    # MPC → *EQUATION (eleme biçimi: bağımlı terim önce, katsayı 1)
    n_denklem = 0
    n_bos = 0
    from hrma.fea3d.constraints3d import constraint_rows, eliminate
    rows = constraint_rows(model, bos_izin=True) if model.mpcs else None
    if rows is not None and rows.n_rows:
        T, g, bag, _ = eliminate(model.n_dof, sd, sv, rows)
        T = T.tocsr()
        # Her DOF tam olarak bağımsız, sabit ya da slave'dir. Slave kümesi
        # T'nin dolu satırlarından ÇIKARILMAZ: master'sız slave (ör. tek
        # düğümde u_y = 0 ayna kısıtı → u = g, T satırı boş) da kısıtlıdır.
        # (19 Kas ölçümü: o DOF düşünce ccx çözümüne rijit dönme girdi.)
        slave = np.setdiff1d(np.arange(model.n_dof),
                             np.union1d(bag, sd), assume_unique=True)
        if slave.size and np.any(np.abs(g[slave]) > 0.0):
            raise InpError('homojen olmayan MPC (sabit değerli kısıtlı DOF) '
                           '*EQUATION ile yazılmaz (ek düğüm gerekir; bu '
                           'kartta yok)')
        # Bütün katsayıları INP_COEF_DROP altında kalan satır da master'sızdır:
        # cos 90° bir platformda tam 0, ötekinde 6e-17 çıkar; ikincisi tek
        # terimli geçersiz bir *EQUATION yazıyordu (Linux, 23 Ara 2026).
        etkin = np.array([bool(np.any(np.abs(
            T.data[T.indptr[d]:T.indptr[d + 1]]) >= INP_COEF_DROP))
            for d in slave], dtype=bool)
        bos = slave[~etkin]
        n_bos = int(bos.size)
        if bos.size:
            # master'sız slave: u = 0 → *BOUNDARY (ccx: bağımlı DOF başka
            # denklemde ya da SPC'de olamaz; bu DOF hiçbir denklemde yok).
            s.append('*BOUNDARY')
            for d in bos:
                s.append(f'{d // 3 + 1}, {d % 3 + 1}, {d % 3 + 1}, 0')
        dolu = slave[etkin]
        if dolu.size:
            s.append('*EQUATION')
        for d in dolu:
            bas, son = T.indptr[d], T.indptr[d + 1]
            terimler = [(int(d), 1.0)]
            for j, a in zip(T.indices[bas:son], T.data[bas:son]):
                if abs(a) >= INP_COEF_DROP:
                    terimler.append((int(bag[j]), -float(a)))
            s.append(str(len(terimler)))
            girdiler = [f'{k // 3 + 1}, {k % 3 + 1}, {_f(a)}'
                        for k, a in terimler]
            for i in range(0, len(girdiler), _TERIM_SATIR):
                s.append(', '.join(girdiler[i:i + _TERIM_SATIR]))
            n_denklem += 1
    # ön yük bağı: kopya (bağımlı) − asıl − n·ref = 0
    n_bag = 0
    if pm is not None:
        s.append('*EQUATION')
        for sec in pm.sections:
            r = ref[sec.s_index]
            for a, b in zip(sec.copy, sec.cut):
                for k in range(3):
                    girdiler = [f'{int(a) + 1}, {k + 1}, {_f(1.0)}',
                                f'{int(b) + 1}, {k + 1}, {_f(-1.0)}']
                    if abs(sec.normal[k]) >= INP_COEF_DROP:
                        girdiler.append(f'{r}, 1, {_f(-sec.normal[k])}')
                    s.append(str(len(girdiler)))
                    s.append(', '.join(girdiler))
                    n_bag += 1
    for i, st in enumerate(adimlar):
        _adim_yaz(s, model, st, names, i == 0, pm, ref,
                  bool(st.active_gaps and model.gaps))
    uzun = max(len(x) for x in s)
    if uzun > INP_MAX_LINE:
        raise InpError(f'satır {uzun} karakter > {INP_MAX_LINE}')
    metin = '\n'.join(s) + '\n'
    boy = len(metin.encode('ascii'))
    if boy > INP_MAX_BYTES:
        raise InpError(f'.inp {boy} bayt > tavan {INP_MAX_BYTES}')
    info = {'schema': INP_SCHEMA, 'bytes': boy,
            'n_equations': n_denklem, 'n_mpc_zero_dofs': n_bos,
            'mesh_signature': imza, 'step': step.name,
            'steps': [st.name for st in adimlar]}
    if pm is not None:
        info.update({'pretension_method': 'equation_tie_reference_node',
                     'n_tie_equations': n_bag,
                     'reference_nodes': {sec.name: ref[sec.s_index]
                                         for sec in pm.sections},
                     'n_nodes_written': X.shape[0] + len(ref)})
    if gap_sets:
        info['gap_sets'] = gap_sets
        info['n_gap_elements'] = sum(g['n_elements'] for g in gap_sets)
    return InpDeck(text=metin, names=names, info=info)


def write_inp(model: Model3D, directory, job_name, step_name=None,
              all_steps=False) -> InpDeck:
    """``<directory>/<job_name>.inp`` yazar (yol kapıları modül notunda)."""
    if not isinstance(job_name, str) or not INP_JOB_RE.match(job_name):
        raise InpError('iş adı ^[A-Za-z][A-Za-z0-9_]{0,39}$ olmalı')
    if not isinstance(directory, (str, os.PathLike)):
        raise InpError('dizin bir yol olmalı')
    dizin = os.fspath(directory)
    if not os.path.isabs(dizin) or not os.path.isdir(dizin):
        raise InpError('dizin var olan mutlak bir dizin olmalı')
    kok = os.path.realpath(dizin)
    yol = os.path.join(kok, job_name + '.inp')
    if os.path.dirname(os.path.realpath(yol)) != kok:
        raise InpError('hedef yol dizinin dışına çıkıyor')
    if os.path.lexists(yol):
        raise InpError('hedef dosya zaten var; üzerine yazılmaz')
    deck = render_inp(model, step_name, all_steps=all_steps)
    fd = os.open(yol, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                 getattr(os, 'O_NOFOLLOW', 0), 0o644)
    with os.fdopen(fd, 'w', encoding='ascii', newline='\n') as f:
        f.write(deck.text)
    deck.info['path'] = yol
    return deck

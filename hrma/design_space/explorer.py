"""Kaşif: mimari başına arama, uygun adayların Pareto kümesi, karşılaştırma.

Kurallar (giriş planı §6-7):

* "En iyi tasarım" ilanı yoktur. Ağırlık verilmezse sıralama ÜRETİLMEZ.
* Ağırlık verilirse formül, ağırlıklar ve normalleştirme aralıkları yanıtta
  yazılıdır.
* Uygun olmayan aday Pareto'ya ve sıralamaya girmez; nedeni listelenir.
* Bütçe değerlendirme SAYISIYLA tanımlıdır ve tohum sabittir: aynı girdi
  aynı sonucu verir (süre alanları hariç).

İki aşama (karar 22 Ara 2026, 21:25): **geniş tarama** bütün mimarilere küçük
bütçe verir; **derin arama** kullanıcının seçtiği 1-3 mimariyi, istenirse
taramanın noktalarından başlayarak, ayrı ayrı arar. Sonuç "bulunanlar"dır,
"en iyi" değildir.

Arama motoru deponun kendi NSGA-II'sidir (:mod:`hrma.design_space.nsga2`):
mimari ve malzeme ayrık, tasarım değişkenleri birim küpte sürekli. Hibritte arama motorun yürüyüşsüz kipiyle yapılır,
yayımlanan her hibrit aday TAM motorla yeniden boyutlandırılmıştır.
"""

import json
import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import config as C
from . import constraints as K
from .candidates import (NOT_ENUMERATED, Architecture, Evaluator,
                         candidate_id, enumerate_architectures,
                         thermal_starts)
from .nsga2 import NSGA2, Repair, ranks
from .requirements import RequirementRejected, RequirementSet

SCHEMA = 'hrma.design_space/1'

#: Ölçütler: ad → (aday ``metrics`` alanı, yön, birim, tanım).
OBJECTIVES = {
    'loaded_mass': ('loaded_mass_kg', 'min', 'kg',
                    'propulsion system at ignition: dry + loaded propellant'),
    'dry_mass': ('dry_mass_kg', 'min', 'kg', 'propulsion system without '
                 'propellant; items the engine does not weigh are listed per '
                 'candidate in mass_not_included'),
    'isp': ('isp_s', 'max', 's', 'delivered total impulse / (g0 x burned '
            'propellant) at the required ambient pressure'),
    'length': ('length_m', 'min', 'm', 'engine plus propellant tanks stacked '
               'in line (flight_vehicle.derive_airframe)'),
    'outer_diameter': ('outer_diameter_m', 'min', 'm', 'widest of engine and '
                       'propellant tanks'),
    'complexity': ('complexity', 'min', '', 'number of subsystem types, each '
                   'named in the candidate; a count, not a cost or '
                   'reliability score'),
}
DEFAULT_OBJECTIVES = ('loaded_mass', 'isp', 'length', 'complexity')


def dominates(a: Sequence[float], b: Sequence[float]) -> bool:
    """Küçültme yönünde: a, b'yi baskılar mı?"""
    return all(x <= y for x, y in zip(a, b)) and any(
        x < y for x, y in zip(a, b))


def pareto_indices(points: Sequence[Sequence[float]]) -> List[int]:
    """Baskılanmayan noktalar, giriş sırasıyla. Aynı nokta bir kez kalır."""
    out = []
    for i, p in enumerate(points):
        if any(dominates(q, p) for q in points):
            continue
        if any(list(points[j]) == list(p) for j in out):
            continue
        out.append(i)
    return out


# --- Arama çekirdeği (motordan bağımsız; yapay problemle sınanır) -----------

class Cancelled(Exception):
    """Kullanıcı aramayı durdurdu; yarım sonuç yayımlanmaz."""


def search(n_arch: int, n_mat: Sequence[int], n_var: Sequence[int],
           evaluate: Callable[[int, int, Tuple[float, ...]],
                              Tuple[Sequence[float], float]],
           n_obj: int, n_eval: int, seed: int,
           population: int = C.POPULATION, n_repair: int = 0,
           starts: Optional[Sequence[Sequence[Tuple[int, Tuple[float, ...]]]]]
           = None) -> None:
    """``evaluate(mimari, malzeme, u) → (küçültülecek ölçütler, ihlal)``.

    1. Bütçenin ``STRATIFIED_FRACTION`` kadarı mimarilere EŞİT bölünür: önce
       ``starts`` (ısıl kısıttan türetilen ya da taramadan gelen noktalar),
       sonra orta nokta, sonra Sobol dizisi. Dar bir uygun bölgesi olan mimari
       yalnız örnekleme şansıyla elenmesin.
    2. ``n_repair`` > 0 ise onarım: uygun noktası çıkmamış mimariler, ihlali en
       az olandan başlayarak, toplam ihlali CMA-ES ile azaltır ve ilk uygun
       noktada durur. İlk nesilden sonra hâlâ ``REPAIR_GIVE_UP_VIOLATION``
       üstünde kalan mimariye daha fazla harcanmaz.
    3. Kalan bütçeyle NSGA-II; başlangıç nüfusunda uygun noktası olan her
       mimarinin temsilcisi vardır.

    Sonuç döndürmez: çağıran kendi değerlendirmelerini zaten toplar (elenen
    bütün noktalar da rapora girer). İhlal 0 ise nokta uygundur.
    """
    from scipy.stats import qmc

    boyut = max(n_var)
    bellek: Dict[Any, Tuple[List[float], float]] = {}

    def coz(i, m, u):
        anahtar = (i, m, tuple(u))
        if anahtar not in bellek:
            f, ihlal = evaluate(i, m, tuple(u))
            bellek[anahtar] = ([float(v) for v in f], float(ihlal))
        return bellek[anahtar]

    # (1) Isıl başlangıçlar + katmanlı örnekleme.
    adet = max(1, int(C.STRATIFIED_FRACTION * n_eval) // n_arch)
    for i in range(n_arch):
        noktalar = [(m % n_mat[i], tuple(u)) for m, u in
                    (starts[i] if starts else ())][:adet]
        if len(noktalar) < adet:
            noktalar.append((0, (0.5,) * n_var[i]))
        en_az = min(coz(i, m, u)[1] for m, u in noktalar)
        eksik = adet - len(noktalar)
        if eksik > 0 and not (starts and starts[i]
                              and en_az > C.EARLY_DROP_VIOLATION):
            # Aynı tohum: aynı iticili mimariler aynı (Pc, O/F, ε)
            # noktalarını paylaşır, yanma verisi bir kez çözülür; mimariler
            # de aynı noktalarda karşılaştırılmış olur.
            dizi = qmc.Sobol(d=n_var[i], scramble=True, seed=seed)
            kuvvet = max(1, math.ceil(math.log2(eksik)))
            noktalar += [(len(noktalar) + j, tuple(float(x) for x in p))
                         for j, p in enumerate(
                             dizi.random_base2(kuvvet)[:eksik])]
        for m, u in noktalar:
            coz(i, m % n_mat[i], u)

    # (2) Onarım.
    if n_repair > 0:
        en_iyi: Dict[int, Tuple[float, int, Tuple[float, ...]]] = {}
        for (i, m, u), (_f, ihlal) in bellek.items():
            if i not in en_iyi or ihlal < en_iyi[i][0]:
                en_iyi[i] = (ihlal, m, u)
        hedef_n = len(bellek) + int(n_repair)
        n_eval += int(n_repair)
        for i in sorted(en_iyi, key=lambda k: (en_iyi[k][0], k)):
            ihlal, m, u = en_iyi[i]
            if ihlal <= 0.0 or n_var[i] < 2:
                continue
            es = Repair(u, C.REPAIR_SIGMA, int(seed) + 1, C.REPAIR_POPSIZE)
            for _nesil in range(C.REPAIR_MAX_GENERATIONS):
                if len(bellek) + C.REPAIR_POPSIZE > hedef_n:
                    break
                g = [coz(i, m, x)[1] for x in es.ask()]
                es.tell(g)
                ihlal = min(ihlal, min(g))
                if ihlal <= 0.0 or ihlal > C.REPAIR_GIVE_UP_VIOLATION:
                    break

    # (3) NSGA-II. Başlangıç: ihlali az olan, eşitse baskınlık sırası; her
    # mimarinin en iyi noktası öne alınır.
    kalan = n_eval - len(bellek)
    if kalan < 2:
        return
    kayit = list(bellek.items())
    sira_no = ranks([f for _, (f, _g) in kayit], [g for _, (_f, g) in kayit])
    duzen = sorted(range(len(kayit)), key=lambda k: (sira_no[k], k))
    gorulen: Dict[int, int] = {}
    once, sonra = [], []
    for k in duzen:
        i = kayit[k][0][0]
        gorulen[i] = gorulen.get(i, 0) + 1
        uygun = kayit[k][1][1] <= 0.0
        (once if gorulen[i] == 1 and uygun else sonra).append(k)
    bas = [kayit[k][0] for k in (once + sonra)[:max(population, len(once))]]
    cok_malzeme = max(n_mat) > 1
    sec = ([n_arch] if n_arch > 1 else []) + (
        [max(n_mat)] if cok_malzeme else [])

    def ayir(c):
        c = list(c)
        i = c.pop(0) if n_arch > 1 else 0
        return i, (c.pop(0) % n_mat[i] if cok_malzeme else 0)

    ilk = [(tuple(u) + (0.5,) * (boyut - len(u)),
            ((i,) if n_arch > 1 else ()) + ((m,) if cok_malzeme else ()))
           for i, m, u in bas]
    alg = NSGA2(boyut, sec, population=max(len(ilk), 2),
                offspring=population, seed=int(seed), initial=ilk,
                active=lambda c: n_var[ayir(c)[0]])

    def coz_x(x, c):
        i, m = ayir(c)
        return coz(i, m, x[:n_var[i]])

    q = alg.ask()
    v = [coz_x(*p) for p in q]           # bellekte: yeni değerlendirme yok
    alg.tell([a for a, _ in v], [b for _, b in v])
    bos = 0
    while len(bellek) < n_eval and bos < 3:
        once_n = len(bellek)
        q = alg.ask()
        v = []
        for p in q:
            if len(bellek) >= n_eval:
                break
            v.append(coz_x(*p))
        if len(v) < len(q):
            break
        alg.tell([a for a, _ in v], [b for _, b in v])
        bos = bos + 1 if len(bellek) == once_n else 0


# --- Keşif ------------------------------------------------------------------

def _objective_vector(row: Dict[str, Any], objectives) -> Optional[List[float]]:
    m = row.get('metrics') or {}
    out = []
    for ad in objectives:
        alan, yon, _b, _t = OBJECTIVES[ad]
        v = K.num(m.get(alan))
        if v is None:
            return None
        out.append(v if yon == 'min' else -v)
    return out


def _check_objectives(objectives, weights):
    sorun = []
    if not objectives:
        sorun.append({'field': 'objectives', 'reason': 'missing_required'})
    for ad in objectives:
        if ad not in OBJECTIVES:
            sorun.append({'field': 'objectives', 'reason': 'unknown_value',
                          'value': str(ad)[:60],
                          'accepted': list(OBJECTIVES)})
    if weights is not None:
        for ad, w in weights.items():
            if ad not in objectives:
                sorun.append({'field': f'weights.{ad}',
                              'reason': 'not_an_objective'})
            elif K.num(w) is None or float(w) < 0.0:
                sorun.append({'field': f'weights.{ad}',
                              'reason': 'out_of_band', 'band': [0, None]})
        eksik = [ad for ad in objectives if ad not in weights]
        for ad in eksik:
            sorun.append({'field': f'weights.{ad}',
                          'reason': 'missing_required',
                          'message': 'every objective needs an explicit '
                                     'weight (0 switches it off).'})
        if not sorun and sum(float(w) for w in weights.values()) <= 0.0:
            sorun.append({'field': 'weights', 'reason': 'all_zero'})
    if sorun:
        raise RequirementRejected(sorun)


def _check_stage(stage, architectures):
    if stage not in C.STAGES:
        raise RequirementRejected([{
            'field': 'stage', 'reason': 'unknown_value',
            'value': str(stage)[:60], 'accepted': list(C.STAGES)}])
    n = len(set(architectures or ()))
    if stage == 'deep' and not 1 <= n <= C.DEEP_MAX_ARCHITECTURES:
        raise RequirementRejected([{
            'field': 'architectures', 'reason': 'out_of_band', 'value': n,
            'band': [1, C.DEEP_MAX_ARCHITECTURES],
            'message': 'the deep stage searches one to '
                       f'{C.DEEP_MAX_ARCHITECTURES} selected architectures.'}])


def _starts_for(a: Architecture, start_points
                ) -> List[Tuple[int, Tuple[float, ...]]]:
    """Bu mimarinin başlangıçları: önce verilen noktalar, sonra ısıl
    kısıttan türetilenler. Mimariye uymayan nokta adıyla reddedilir."""
    out = []
    for p in start_points or ():
        if p.get('architecture') != a.key:
            continue
        try:
            nokta = a.encode(p['variables'])
        except (KeyError, TypeError, ValueError) as e:
            raise RequirementRejected([{
                'field': 'start_points', 'reason': 'not_a_design_point',
                'value': str(p)[:120], 'message': str(e)[:120]}]) from e
        if nokta not in out:
            out.append(nokta)
    return out + [t for t in thermal_starts(a) if t not in out]


class _ClassRun:
    """Bir motor sınıfının araması: değerlendirilen her nokta saklanır."""

    def __init__(self, ev: Evaluator, archs: List[Architecture],
                 objectives, screening: bool, before=None, after=None):
        self.ev, self.archs = ev, archs
        self.before, self.after = before, after
        self.objectives, self.screening = objectives, screening
        self.rows: Dict[str, Dict[str, Any]] = {}

    def __call__(self, i, m, u):
        a = self.archs[i]
        d = a.decode(u, m)
        kimlik = candidate_id(a, d)
        row = self.rows.get(kimlik)
        if row is None:
            if self.before:
                self.before()
            row = self.ev.evaluate(a, d, screening=self.screening)
            self.rows[kimlik] = row
            if self.after:
                self.after(row)
        f = _objective_vector(row, self.objectives)
        if f is None:
            return ([C.NOT_SCORED_PENALTY] * len(self.objectives),
                    C.NOT_SCORED_PENALTY)
        return f, (0.0 if row['status'] == 'feasible'
                   else max(row['total_violation'], 1e-6))


def _probe(ev: Evaluator, archs: List[Architecture]
           ) -> Tuple[List[Architecture], List[Dict[str, Any]]]:
    """Mimari düzeyinde verisi olmayanı baştan ayırır (tek ucuz koşu).

    Yalnız kapsamı "mimari" olan ``not_evaluated`` kayıtlara bakılır: orada
    tasarım değişkeni ne olursa olsun hüküm yoktur, bütçe harcanmaz.
    """
    kalan, elenen = [], []
    for a in archs:
        neden = ev.architecture_gap(a)
        if neden:
            elenen.append({'architecture': a.key, 'motor_class': a.motor_class,
                           'status': 'not_evaluated', 'reasons': neden})
        else:
            kalan.append(a)
    return kalan, elenen


def _select_finalists(rows, objectives, n, fill=False):
    """Tam motora gidecek adaylar: önce her mimarinin temsilcisi,
    sonra cephe; belirlenimci sıra (ölçüt vektörü, sonra kimlik).

    ``fill``: yer kalırsa ilk ölçütün sırasıyla doldurulur (katı: tam koşu
    ucuzdur, kestirimle cephede olmayan aday gerçek kütleyle girebilir)."""
    uygun = [r for r in rows if r['status'] == 'feasible']
    vek = {r['id']: _objective_vector(r, objectives) for r in uygun}
    uygun = [r for r in uygun if vek[r['id']] is not None]
    uygun.sort(key=lambda r: (vek[r['id']], r['id']))
    secilen: List[Dict[str, Any]] = []

    def ekle(r):
        if r not in secilen and len(secilen) < n:
            secilen.append(r)

    cephe = [uygun[i] for i in pareto_indices([vek[r['id']] for r in uygun])]
    # Her ölçütün uç noktası.
    for k in range(len(objectives)):
        if uygun:
            ekle(min(uygun, key=lambda r: (vek[r['id']][k], r['id'])))
    # Her mimariden bir temsilci (ilk ölçütün en iyisi).
    for ad in sorted({r['architecture'] for r in uygun}):
        ekle(min((r for r in uygun if r['architecture'] == ad),
                 key=lambda r: (vek[r['id']][0], r['id'])))
    for r in cephe:
        ekle(r)
    if fill:
        for r in uygun:
            ekle(r)
    return secilen


def _ranking(rows, objectives, weights):
    """Kullanıcının ağırlıklarıyla sıralama; formülü yanıtta yazılıdır."""
    vek = [_objective_vector(r, objectives) for r in rows]
    alt = [min(v[k] for v in vek) for k in range(len(objectives))]
    ust = [max(v[k] for v in vek) for k in range(len(objectives))]
    top = sum(float(weights[ad]) for ad in objectives)
    sira = []
    for r, v in zip(rows, vek):
        p = sum(float(weights[ad]) / top
                * (0.0 if ust[k] == alt[k] else
                   (v[k] - alt[k]) / (ust[k] - alt[k]))
                for k, ad in enumerate(objectives))
        sira.append({'id': r['id'], 'weighted_distance': p})
    sira.sort(key=lambda s: (s['weighted_distance'], s['id']))
    aralik = {}
    for k, ad in enumerate(objectives):
        ters = -1.0 if OBJECTIVES[ad][1] == 'max' else 1.0
        aralik[ad] = sorted([ters * alt[k], ters * ust[k]])
    return {
        'order': sira, 'weights': {a: float(weights[a]) for a in objectives},
        'normalization_range': aralik,
        'formula': 'weighted_distance = sum_k w_k / sum(w) x |value_k - '
                   'best_k| / (worst_k - best_k), over the Pareto set only; 0 '
                   'means best in every weighted objective. The order follows '
                   'the weights the user entered; it is not a recommendation.'}


def budgets_for(req: RequirementSet, stage: str,
                budget: Optional[Dict[str, Dict[str, int]]] = None
                ) -> Dict[str, Dict[str, int]]:
    """Aşamanın bütçesi; ``budget`` verilen sayıları değiştirir."""
    taban = (C.BUDGETS if req.mission is None else C.BUDGETS_MISSION)[stage]
    butce = {c: dict(taban[c]) for c in C.MOTOR_CLASSES}
    for c, b in (budget or {}).items():
        butce[c].update(b)
    return butce


def _planned(archs: Sequence[Architecture], stage: str, butce) -> int:
    """Planlanan en çok değerlendirme (ilerleme paydası)."""
    top = 0
    for c in {a.motor_class for a in archs}:
        n = 1 if stage == 'wide' else sum(a.motor_class == c for a in archs)
        top += n * sum(butce[c].get(k, 0) for k in ('screen', 'repair',
                                                    'full'))
    return top


def selected_architectures(req: RequirementSet,
                           architectures: Optional[Sequence[str]]
                           ) -> List[Architecture]:
    tum = enumerate_architectures(req)
    if architectures is None:
        return tum
    bilinen = {a.key for a in tum}
    yok = [str(k)[:80] for k in architectures if k not in bilinen]
    if yok:
        raise RequirementRejected([{
            'field': 'architectures', 'reason': 'unknown_value',
            'value': yok, 'accepted': sorted(bilinen)}])
    return [a for a in tum if a.key in set(architectures)]


def explore_class(req: RequirementSet, motor_class: str,
                  archs: List[Architecture], *, objectives, seed: int,
                  stage: str, budget: Dict[str, int], start_points=None,
                  report=None, before=None) -> Dict[str, Any]:
    """Tek motor sınıfının araması (JSON'a yazılabilir parça).

    Sınıf aramaları birbirinden bağımsızdır (ayrı değerlendirici, aynı
    tohum): sırayla ya da ayrı süreçlerde koşmak aynı sonucu verir.
    """
    ts = time.perf_counter()
    c, ev = motor_class, Evaluator(req)
    parca: Dict[str, Any] = {
        'motor_class': c, 'rows': [], 'screened_out': [], 'screening': [],
        'architectures_not_scored': []}
    archs, parca['architectures_not_scored'] = _probe(ev, archs)
    elemeli = budget['full'] > 0
    if c == 'hybrid':
        kalan = []
        for a in archs:
            h = ev.calibrate_hybrid(a)
            if h is None:
                kalan.append(a)
            else:
                parca['architectures_not_scored'].append({
                    'architecture': a.key, 'motor_class': c,
                    'status': 'rejected', 'reasons': [h]})
        archs = kalan
    elif c == 'solid' and elemeli:
        # Kütle ölçeği ilk kurulabilen mimariden; hiçbiri kurulamazsa eleme
        # yalnız motorun kestirimiyle sıralar (son liste yine tartılır).
        for a in archs:
            if ev.calibrate_solid(a) is None:
                break
    # Geniş taramada sınıfın mimarileri birlikte, derin aramada her biri
    # kendi bütçesiyle ayrı aranır.
    gruplar = ([archs] if stage == 'wide' else [[a] for a in archs]
               ) if archs else []
    for grup in gruplar:
        kosu = _ClassRun(ev, grup, objectives, screening=elemeli,
                         before=before, after=report)
        search(len(grup), [len(a.materials) for a in grup],
               [len(a.variables) for a in grup], kosu, len(objectives),
               budget['screen'], seed, n_repair=budget.get('repair', 0),
               starts=[_starts_for(a, start_points) for a in grup])
        rows = list(kosu.rows.values())
        if elemeli:
            harita = {a.key: a for a in grup}
            secilen = _select_finalists(rows, objectives, budget['full'],
                                        fill=c == 'solid')
            parca['screening'].append(
                dict(_screen_summary(rows, len(secilen)),
                     architectures=[a.key for a in grup]))
            parca['screened_out'] += [r for r in rows
                                      if r['status'] != 'feasible']
            rows = []
            for r in secilen:
                if before:
                    before()
                rows.append(ev.evaluate(harita[r['architecture']],
                                        r['variables']))
                if report:
                    report(rows[-1])
        elif c == 'liquid':
            # Sıvıda arama tam motorla koşar ama montajı kurmaz (aday başına
            # 1-3 s); uygun adaylar flanşlı dış çapla yeniden boyutlandırılır,
            # görevde o çapla uçar. Sınırı aşan burada elenir.
            harita = {a.key: a for a in grup}
            for k, r in enumerate(rows):
                if r['status'] == 'feasible':
                    if before:
                        before()
                    rows[k] = ev.evaluate(harita[r['architecture']],
                                          r['variables'], drawn=True)
        parca['rows'] += rows
    parca['engine_runs'] = ev.engine_runs[c]
    parca['screening_runs'] = ev.screen_runs[c]
    parca['seconds'] = time.perf_counter() - ts
    return parca


def explore(req: RequirementSet, *,
            objectives: Sequence[str] = DEFAULT_OBJECTIVES,
            weights: Optional[Dict[str, float]] = None,
            seed: int = C.DEFAULT_SEED,
            stage: str = 'wide',
            budget: Optional[Dict[str, Dict[str, int]]] = None,
            architectures: Optional[Sequence[str]] = None,
            start_points: Optional[Sequence[Dict[str, Any]]] = None,
            progress: Optional[Callable[[Dict[str, Any]], None]] = None,
            cancelled: Optional[Callable[[], bool]] = None
            ) -> Dict[str, Any]:
    """Gereksinim → uygun adaylar, Pareto kümesi, elenenler ve nedenleri.

    ``stage``: ``'wide'`` (geniş tarama, bütün mimariler) ya da ``'deep'``
    (seçilen 1-3 mimari, her biri kendi bütçesiyle ayrı aranır).
    ``architectures``: yalnız bu mimari anahtarları; derin aramada zorunlu.
    ``start_points``: ``{'architecture', 'variables'}`` satırları (taramanın
    adayları); arama oradan başlar, noktalar YENİDEN değerlendirilir.
    ``progress``: gerçek sayaçlarla çağrılır (biten değerlendirme / bütçe).
    ``cancelled``: her değerlendirmeden önce sorulur; doğruysa
    :class:`Cancelled` yükselir, yarım sonuç dönmez.
    """
    objectives = tuple(objectives)
    _check_objectives(objectives, weights)
    _check_stage(stage, architectures)
    butce = budgets_for(req, stage, budget)
    t0 = time.perf_counter()
    tum = selected_architectures(req, architectures)
    toplam = _planned(tum, stage, butce)
    biten = {'n': 0, 'uygun': 0}

    def sor():
        if cancelled is not None and cancelled():
            raise Cancelled()
    parcalar = []
    for c in C.MOTOR_CLASSES:
        archs = [a for a in tum if a.motor_class == c]
        if not archs:
            continue
        sinif = {'n': 0}

        def bildir(satir, _c=c, _s=sinif, _t=_planned(archs, stage, butce)):
            _s['n'] += 1
            biten['n'] += 1
            biten['uygun'] += (satir['status'] == 'feasible'
                               and satir['fidelity'] == 'full_engine')
            if progress:
                progress({'motor_class': _c, 'evaluated': _s['n'],
                          'budget': _t, 'overall_evaluated': biten['n'],
                          'overall_budget': toplam,
                          'found_feasible': biten['uygun']})
        parcalar.append(explore_class(
            req, c, archs, objectives=objectives, seed=seed, stage=stage,
            budget=butce[c], start_points=start_points, report=bildir,
            before=sor))
    return assemble(req, parcalar, objectives=objectives, weights=weights,
                    seed=seed, stage=stage, budgets=butce,
                    wall_s=time.perf_counter() - t0)


def assemble(req: RequirementSet, parcalar: Sequence[Dict[str, Any]], *,
             objectives, weights, seed: int, stage: str, budgets,
             wall_s: float) -> Dict[str, Any]:
    """Sınıf parçaları → yanıt: Pareto, karşılaştırma, elenenler."""
    parcalar = sorted(parcalar, key=lambda p: C.MOTOR_CLASSES.index(
        p['motor_class']))
    adaylar = [r for p in parcalar for r in p['rows']]
    tarama_elenen = [r for p in parcalar for r in p['screened_out']]
    elenen_mimari = [r for p in parcalar
                     for r in p['architectures_not_scored']]
    tarama_ozeti = {p['motor_class']: p['screening'] for p in parcalar
                    if p['screening']}
    butce = budgets
    adaylar.sort(key=lambda r: (r['architecture'], r['id']))
    uygun = [r for r in adaylar if r['status'] == 'feasible'
             and _objective_vector(r, objectives) is not None]
    vek = [_objective_vector(r, objectives) for r in uygun]
    cephe = [uygun[i] for i in pareto_indices(vek)]
    elenen = [{'id': r['id'], 'architecture': r['architecture'],
               'motor_class': r['motor_class'], 'status': r['status'],
               'variables': r['variables'], 'reasons': r['reasons'],
               'stage': r['fidelity']}
              for r in sorted(adaylar + tarama_elenen,
                              key=lambda r: (r['architecture'], r['id'],
                                             r['fidelity']))
              if r['status'] != 'feasible']
    durum = 'ok' if cephe else 'no_feasible_candidate'
    out = {
        'schema': SCHEMA, 'status': durum,
        'basis': 'architectures sized to the same requirement with the HRMA '
                 'engine classes; constraints are the engines own verdicts; '
                 'candidates that satisfy every constraint and are not '
                 'dominated form the Pareto set',
        'warnings': [], 'source': 'hrma.design_space',
        'requirement': req.to_dict(),
        'objectives': [{'name': ad, 'field': OBJECTIVES[ad][0],
                        'direction': OBJECTIVES[ad][1],
                        'unit': OBJECTIVES[ad][2],
                        'definition': OBJECTIVES[ad][3]} for ad in objectives],
        'pareto': cephe,
        'feasible': uygun,
        'comparison': comparison_table(uygun, cephe, objectives),
        'excluded': elenen,
        'excluded_summary': _reason_counts(elenen),
        'architectures_not_scored': elenen_mimari,
        'not_enumerated': [n for n in NOT_ENUMERATED
                           if n['motor_class'] in req.motor_classes],
        'ranking': (None if weights is None or not cephe
                    else _ranking(cephe, objectives, weights)),
        'ranking_status': ('not_requested: no weights were given, so no order '
                           'is produced' if weights is None else
                           'user_weights' if cephe else
                           'not_evaluated: no feasible candidate'),
        'method': {
            'algorithm': 'NSGA-II with mixed variables, thermal start '
                         'points and constraint repair '
                         '(hrma.design_space.nsga2)',
            'stage': stage,
            'result_meaning': 'designs FOUND within this evaluation budget; '
                              'a larger budget can find lighter ones',
            'seed': int(seed), 'budget': {
                c: butce[c] for c in C.MOTOR_CLASSES
                if c in req.motor_classes},
            'engine_runs': {c: next((p['engine_runs'] for p in parcalar if
                                     p['motor_class'] == c), 0)
                            for c in C.MOTOR_CLASSES},
            'screening_runs': {c: next((p['screening_runs'] for p in parcalar
                                        if p['motor_class'] == c), 0)
                               for c in C.MOTOR_CLASSES},
            'screening': tarama_ozeti or None,
            'search_bands': {k: {'band': list(v[:2]), 'basis': v[2]}
                             for k, v in C.SEARCH_BANDS.items()}},
        'timing_s': {**{p['motor_class']: round(p['seconds'], 2)
                        for p in parcalar}, 'total': round(wall_s, 2)},
    }
    if not cephe:
        out['warnings'].append({
            'code': 'warn.design_space.no_feasible_candidate',
            'severity': 'warning', 'params': out['excluded_summary'],
            'fallback': 'No candidate satisfied every constraint. The '
                        'excluded list names the constraint each one '
                        'failed.'})
    return out


def _reason_counts(elenen) -> Dict[str, int]:
    say: Dict[str, int] = {}
    for r in elenen:
        for n in {x.split(':', 1)[0] for x in r['reasons']}:
            say[n] = say.get(n, 0) + 1
    return dict(sorted(say.items(), key=lambda kv: (-kv[1], kv[0])))


def _screen_summary(rows, secilen: int) -> Dict[str, Any]:
    """Arama aşamasının sayımı (sayıları YAYIMLANMAZ, yalnız adetler)."""
    return {'evaluated': len(rows), 'sent_to_full_engine': secilen,
            'feasible': sum(r['status'] == 'feasible' for r in rows),
            'excluded_reasons': _reason_counts(
                [r for r in rows if r['status'] != 'feasible']),
            'note': 'searched with the engine fast mode (solid motors: same '
                    'performance, estimated dry mass); screened numbers are '
                    'not published, only the counts and the reasons'}


def comparison_table(uygun, cephe, objectives) -> List[Dict[str, Any]]:
    """Aynı gereksinim, N mimari: her mimarinin uygun adaylarından her
    ölçütte ulaşılan uç değer ve o uca ulaşan adayın kimliği."""
    cid = {r['id'] for r in cephe}
    out = []
    for ad in sorted({r['architecture'] for r in uygun}):
        grup = [r for r in uygun if r['architecture'] == ad]
        satir = {'architecture': ad, 'motor_class': grup[0]['motor_class'],
                 'feasible_count': len(grup),
                 'pareto_count': sum(r['id'] in cid for r in grup),
                 'extremes': {}}
        for o in objectives:
            alan, yon, birim, _ = OBJECTIVES[o]
            sec = (min if yon == 'min' else max)(
                grup, key=lambda r: (r['metrics'][alan], r['id'])
                if yon == 'min' else (r['metrics'][alan], ))
            satir['extremes'][o] = {'value': sec['metrics'][alan],
                                    'unit': birim, 'id': sec['id']}
        out.append(satir)
    return out


def deterministic_view(result: Dict[str, Any]) -> str:
    """Süre alanları çıkarılmış JSON (iki koşunun aynılığı için)."""
    d = {k: v for k, v in result.items() if k != 'timing_s'}
    return json.dumps(d, sort_keys=True, default=_json)


def _json(o):
    if isinstance(o, (np.floating, np.integer, np.bool_)):
        return o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return str(o)

"""Sonucun geçerlilik durumu: tek sözleşme, tek okuyucu, tek kapı (kart H1-c).

NEDEN. Depoda "bu sonuç kullanılabilir mi" sorusunun cevabı onlarca ayrı
alanda ve sözlükte duruyor (``design_summary.status``,
``solver_diagnostics.convergence_achieved``, ``design_point.status``,
``convergence_status``, ``flight_status.valid``, uyarı kodları ...). Katı
motor "yanma bitti ama bazı adımlar toleransı tutturmadı" durumunu yalnız alt
blokta yazıyor ve HTTP 200 dönüyor; dışa aktarım uçları o alt bloğa bakmıyor,
üstelik sayfalar dışa aktarıma yalnız ``motor_geometry`` bloğunu gönderdiği
için bakamıyor. Tarama tablosu: ``docs/scofield/raw/OH/V310/gecerlilik/``.

DÖRT DURUM (Bağlantı sözleşmesi v1, "Yanıt bloğu ortak alanları"):

===================  ==========================================================
``ok``               yakınsadı: sayısal çözüm tamamlandı, model kapsamı içinde
``not_converged``    yakınsamadı: çözücü toleransı ya da bitiş koşulunu tutmadı
``rejected``         geçerlilik dışı: istek/girdi modelin kapsamı dışında ya da
                     çözüm istenen tasarımın cevabı değil
``not_evaluated``    değerlendirilmedi: hüküm hiç kurulmadı, okunamadı ya da
                     tanınmadı
===================  ==========================================================

ÜÇ İLKE.

1. Tanınmayan değer iyimser okunmaz: ``not_evaluated`` sayılır ve
   ``unrecognised`` listesinde yoluyla yazılır. Kanıtı olmayan sonuç da
   ``not_evaluated``dır; ``ok`` ancak olumlu bir kanıtla kazanılır.
2. Birden çok kanıt varsa EN KÖTÜSÜ geçerlidir. Üretim anında basılan
   ``validity`` damgası gövdedeki ham kanıtı AKLAYAMAZ.
3. Geçerlilik, tasarımın YETERLİ olup olmadığı değildir. Emniyet katsayısı
   1'in altında çıkan bir motorun hesabı geçerlidir; o hükmü imalat emniyet
   kapısı verir (``_reject_manufacturing_safety``). Burada yalnız "sayıya
   güvenilir mi" sorulur.

``success`` bir geçerlilik kanıtı DEĞİLDİR: uçlar bu dizeyi HTTP isteği
yürüdü anlamında yazar (``/api/cfd/nozzle`` yakınsamayan koşuda da
``status: 'success'`` döner).

Modül yalnız standart kitaplığa dayanır; ağır ithalat yapmaz.
"""

VALIDITY_SCHEMA = 'hrma-validity/1'

STATE_OK = 'ok'
STATE_NOT_CONVERGED = 'not_converged'
STATE_REJECTED = 'rejected'
STATE_NOT_EVALUATED = 'not_evaluated'

#: Kötüden iyiye. "Çözüm yok" en özgül hükümdür, kapsam reddinin önüne geçer
#: (``app.py`` /calculate_solid kapı sırasının gerekçesiyle aynı; ÖH D26).
SEVERITY = {
    STATE_OK: 0,
    STATE_NOT_EVALUATED: 1,
    STATE_REJECTED: 2,
    STATE_NOT_CONVERGED: 3,
}
STATES = tuple(SEVERITY)

# ---------------------------------------------------------------------------
# SÖZLÜK — depodaki durum değerlerinin tek duruma indirgenmesi
#
# Kaynak: hrma/ ağacının AST taraması (``docs/.../tara_kod.py``). Anahtarlar
# küçük harfe ve alt çizgiye indirgenir ('NOT ANALYZED' -> 'not_analyzed').
# ---------------------------------------------------------------------------
_WORDS = {
    STATE_OK: (
        'ok pass passed computed calculated optimized modelled modeled solved '
        'converged available analyzed analysed evaluated evaluated_declared '
        'sized resolved attached closed reconciled published tabulated '
        'applied fits within_model_limit within_declared_bound classified '
        'design_point issued flown scored sourced present open_cycle_closed '
        'same_inputs estimated_with_defaults target_not_met '
        'no_scheduling_constraint achievable_by_scheduling zero_by_result '
        'net_pressure_gain subcooled single_phase_consistent '
        'apogee ground landed'),
    STATE_NOT_CONVERGED: (
        'not_converged diverged plateau wall_star_pressure_nonpositive '
        'jacket_inlet_not_converged jacket_cycle_not_converged time_limit '
        'time_budget solver_failed open_cycle_not_closed degenerate'),
    STATE_REJECTED: (
        'rejected error failed out_of_validity out_of_band '
        'out_of_design_band out_of_envelope out_of_published_range '
        'outside_practice_band outside_screening_band model_limit_exceeded '
        'exceeded unvalidated_estimate design_point_not_reached '
        'not_feasible not_physical non_physical_properties '
        'inconsistent_geometry does_not_fit invalid_input validation_error '
        'no_safe_window mach_range_not_covered not_choked no_flow '
        'grain_section_not_drawable manufacturing_safety_gate_closed '
        'unresolved_geometry_units target_flow_not_met cad_failed '
        'visualization_failed stl_empty stl_missing stl_write_failed '
        'parse_failed generators_disagree_on_parts unknown_motor '
        'unknown_unit inputs_changed substituted_input tumble_detected'),
    STATE_NOT_EVALUATED: (
        'not_evaluated not_modelled not_modeled not_computed not_analyzed '
        'not_applicable not_applied not_available not_published not_solved '
        'not_solvable not_evaluable not_sized not_supplied not_supported '
        'not_tabulated not_requested not_run not_flown not_coupled '
        'not_earned not_established not_connected not_fetched not_computable '
        'target_not_resolved unavailable withheld undetermined skipped '
        'insufficient_data insufficient_inputs incomplete_input '
        'incomplete_geometry incomplete_regression_input assumed_not_solved '
        'class_only fallback declared_empty declared_missing no_density '
        'no_samples no_source no_prediction no_published_data '
        'cycle_solution_unavailable cycle_not_solved jacket_not_solved '
        'band_table_unavailable thermal_table_unavailable '
        'key_not_in_band_table key_not_in_thermal_table '
        'rocketcea_not_available renderer_unavailable '
        'no_exportable_artifacts partial inputs_ready no_film_flow queued'),
}
VOCABULARY = {w: state for state, words in _WORDS.items()
              for w in words.split()}

#: Taşıma sözcükleri: isteğin yürüdüğünü söyler, sonuç hakkında kanıt değildir.
TRANSPORT_WORDS = frozenset(('success',))

#: ``ok`` sayılan ama tüketicinin bilmesi gereken durumlar (kapıyı kapatmaz).
CAVEAT_WORDS = {
    'estimated_with_defaults':
        'a critical input was not supplied and was filled with a default',
    'target_not_met':
        'the solution converged but a requested design target was not met',
}

#: Uyarı kodu -> (durum, kapsam). Hibrit ve sıvı motor yakınsamamayı alan
#: olarak değil YALNIZ uyarı kaydıyla bildiriyor. ``core`` kapsamı bütün
#: sonucu bağlar; ``cooling_circuit`` yalnız ceket/çevrim bloğunu (motor o
#: blokları zaten yayımlamıyor), bu yüzden çekinceye iner.
WARNING_CODES = {
    'warn.hybrid.grain_length_not_converged': (STATE_NOT_CONVERGED, 'core'),
    'warn.hybrid.regression_not_converged': (STATE_NOT_CONVERGED, 'core'),
    'warn.hybrid.wall_sizing_not_converged': (STATE_NOT_CONVERGED, 'core'),
    'warn.solid.pressure_solver_not_converged': (STATE_NOT_CONVERGED, 'core'),
    'warn.solid.safety_limit_termination': (STATE_NOT_CONVERGED, 'core'),
    'warn.trajectory.solver_no_event': (STATE_NOT_CONVERGED, 'core'),
    'warn.liquid.jacket_inlet_not_converged':
        (STATE_NOT_CONVERGED, 'cooling_circuit'),
    'warn.liquid.jacket_cycle_not_converged':
        (STATE_NOT_CONVERGED, 'cooling_circuit'),
}
#: Sözlükte olmayan ama adı yakınsamama söyleyen kod sessiz geçmez.
_UNLISTED_CODE_SUFFIX = '_not_converged'

# ---------------------------------------------------------------------------
# OKUYUCU — hangi yol, hangi biçimde okunur
# ---------------------------------------------------------------------------
#: (yol, biçim). Biçimler: ``status`` sözlükten okunur; ``flag`` üç
#: durumludur (True / False / None); ``error`` doluysa ret kanıtıdır.
_MOTOR_FIELDS = (
    (('status',), 'status'),
    (('error',), 'error'),
    (('design_summary', 'status'), 'status'),
    (('design_summary', 'numerical_validity', 'convergence_achieved'), 'flag'),
    (('solver_diagnostics', 'convergence_achieved'), 'flag'),
    (('design_point', 'status'), 'status'),
)
_CFD_FIELDS = (
    (('status',), 'status'),
    (('error',), 'error'),
    (('converged',), 'flag'),
    (('convergence_status',), 'status'),
)
_FEA_FIELDS = (
    (('status',), 'status'),
    (('error',), 'error'),
    (('convergence', 'converged'), 'flag'),
)
_FLIGHT_FIELDS = (
    (('status',), 'status'),
    (('error',), 'error'),
    (('flight_status', 'valid'), 'flag'),
    (('flight_status', 'lifted_off'), 'lift_off'),
)
#: 6-DOF ucu çözücünün ``converged`` alanını yayımlamıyor; bitiş nedeni okunur.
_SIX_DOF_FIELDS = (
    (('status',), 'status'),
    (('error',), 'error'),
    (('converged',), 'flag'),
    (('end_reason',), 'status'),
    (('lifted_off',), 'lift_off'),
)
_BLOCK_FIELDS = (
    (('status',), 'status'),
    (('error',), 'error'),
    (('converged',), 'flag'),
    (('convergence_achieved',), 'flag'),
)

#: Tür -> (sarmalayıcı adları, alanlar, uyarı listeleri okunur mu).
#: Sarmalayıcı: gövde bir kat içeride olabilir (``{'motor': {...}}``).
KINDS = {
    'motor': (('motor',), _MOTOR_FIELDS, True),
    'cfd': (('cfd',), _CFD_FIELDS, False),
    'fea': (('fea',), _FEA_FIELDS, False),
    'flight': (('trajectory', 'trajectory_data'), _FLIGHT_FIELDS, True),
    'six_dof': (('summary',), _SIX_DOF_FIELDS, False),
    'block': ((), _BLOCK_FIELDS, False),
}
#: Damganın arandığı iç bloklar: sayfalar dışa aktarıma yalnız bunları gönderir.
STAMPED_CHILDREN = ('motor', 'motor_geometry')

_MISSING = object()
_MAX_WORD = 80   # sözlük arama anahtarının azami uzunluğu (serbest metin değil)


def normalise_word(value):
    """Durum değerini sözlük anahtarına indirger; dize değilse ``None``."""
    if not isinstance(value, str):
        return None
    word = value.strip()
    if not word or len(word) > _MAX_WORD:
        return None
    return word.lower().replace(' ', '_').replace('-', '_')


def classify_word(value):
    """Durum değeri -> dört durumdan biri; tanınmayan ``not_evaluated``."""
    return VOCABULARY.get(normalise_word(value), STATE_NOT_EVALUATED)


def worst(*states):
    """En kötü durum. Hiç durum yoksa ya da biri tanınmıyorsa iyimser olmaz."""
    if not states:
        return STATE_NOT_EVALUATED
    known = [s if s in SEVERITY else STATE_NOT_EVALUATED for s in states]
    return max(known, key=SEVERITY.__getitem__)


def _dig(node, path):
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return _MISSING
        node = node[key]
    return node


def _shown(value):
    """Kanıt listesine giren değer: kısa ve JSON'a yazılabilir."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value if len(value) <= 200 else value[:197] + '...'
    return type(value).__name__


class _Reading:
    """Bir gövdeden toplanan kanıtlar."""

    def __init__(self):
        self.evidence = []
        self.caveats = []
        self.unrecognised = []

    def add(self, path, value, state, **extra):
        self.evidence.append(dict(path=path, value=_shown(value),
                                  state=state, **extra))

    def status(self, path, value):
        word = normalise_word(value)
        if word in TRANSPORT_WORDS:
            return
        state = VOCABULARY.get(word)
        if state is None:
            self.unrecognised.append({'path': path, 'value': _shown(value)})
            state = STATE_NOT_EVALUATED
        self.add(path, value, state)
        if word in CAVEAT_WORDS and not any(
                c.get('code') == word for c in self.caveats):
            self.caveats.append({'code': word, 'path': path,
                                 'message': CAVEAT_WORDS[word]})

    def flag(self, path, value):
        if value is True or value is False:
            self.add(path, value,
                     STATE_OK if value else STATE_NOT_CONVERGED)
            return
        if value is not None:
            # 'NOT_EVALUATED' gibi bir dize bool() altında True olurdu.
            self.unrecognised.append({'path': path, 'value': _shown(value)})
        self.add(path, value, STATE_NOT_EVALUATED)

    def error(self, path, value):
        if value:
            self.add(path, value, STATE_REJECTED)

    def lift_off(self, path, value):
        # Kalkmayan araç GEÇERLİ bir sonuçtur (itki < ağırlık), uçuş değildir.
        if value is False:
            self.caveats.append({
                'code': 'no_liftoff', 'path': path,
                'message': 'the vehicle never left the pad'})

    def warnings(self, path, records):
        if not isinstance(records, (list, tuple)):
            return
        for i, record in enumerate(records):
            code = record.get('code') if isinstance(record, dict) else record
            if not isinstance(code, str):
                continue
            state, scope = WARNING_CODES.get(code, (None, None))
            if state is None:
                if not code.endswith(_UNLISTED_CODE_SUFFIX):
                    continue
                state, scope = STATE_NOT_CONVERGED, 'core'
            where = f'{path}[{i}].code'
            if scope == 'core':
                self.add(where, code, state, scope=scope)
            else:
                self.caveats.append({
                    'code': code, 'path': where, 'scope': scope,
                    'message': f'the {scope.replace("_", " ")} solution did '
                               'not converge; that block is not published'})


#: Bu blokları taşıyan gövde motor sonucudur; içine iliştirilmiş bir CFD ya
#: da FEA bloğunun kendi yakınsaması motorun hükmünün yerine geçemez.
_MOTOR_MARKS = ('design_summary', 'solver_diagnostics', 'motor',
                'motor_geometry')


def detect_kind(result):
    """Gövdenin türü; ayırt edilemiyorsa ``'motor'`` (en dar okuyucu)."""
    if isinstance(result, dict) and not any(
            isinstance(result.get(k), dict) for k in _MOTOR_MARKS):
        body = result.get('cfd') if isinstance(result.get('cfd'), dict) \
            else result
        if 'convergence_status' in body:
            return 'cfd'
        flown = result.get('trajectory_data')   # /api/trajectory-analysis
        if isinstance((flown if isinstance(flown, dict) else result)
                      .get('flight_status'), dict):
            return 'flight'
        if isinstance(result.get('summary'), dict) \
                and 'end_reason' in result['summary']:
            return 'six_dof'
        if isinstance(result.get('fea'), dict):
            return 'fea'
    return 'motor'


def _stamp_status(node, path, reading):
    stamp = node.get('validity')
    # Yalnız BİZİM damgamız okunur: başka modüllerin serbest metinli
    # ``validity`` alanları var (ör. ayrılma ölçütlerinin geçerlilik notu).
    if not isinstance(stamp, dict) or stamp.get('schema') != VALIDITY_SCHEMA:
        return
    value = stamp.get('status')
    state = value if value in SEVERITY else STATE_NOT_EVALUATED
    if value not in SEVERITY:
        reading.unrecognised.append(
            {'path': path + 'validity.status', 'value': _shown(value)})
    reading.add(path + 'validity.status', value, state, stamp=True)
    for caveat in stamp.get('caveats') or ():
        if isinstance(caveat, dict) and caveat not in reading.caveats:
            reading.caveats.append(caveat)


def assess(result, kind=None):
    """Sonucun geçerlilik kaydı (``validity`` bloğu).

    Dönen sözlük: ``schema``, ``status`` (dört durumdan biri), ``basis``
    (kısa İngilizce gerekçe), ``kind``, ``evidence`` (okunan her alanın yolu,
    değeri ve indiği durum), ``caveats`` (kapıyı kapatmayan çekinceler),
    ``unrecognised`` (sözlükte olmayan değerler), ``recorded`` (gövdede hiç
    geçerlilik kanıtı var mıydı).
    """
    if kind is None:
        kind = detect_kind(result)
    if kind not in KINDS:
        raise ValueError(f'unknown result kind: {kind!r}')
    if not isinstance(result, dict) or not result:
        return _record(STATE_NOT_EVALUATED, kind, _Reading(),
                       'no result body')
    wrappers, fields, reads_warnings = KINDS[kind]
    reading = _Reading()
    nodes = [('', result)] + [
        (f'{name}.', result[name]) for name in wrappers
        if isinstance(result.get(name), dict)]
    seen_warning_lists = []
    for prefix, node in nodes:
        for path, shape in fields:
            value = _dig(node, path)
            if value is not _MISSING:
                getattr(reading, shape)(prefix + '.'.join(path), value)
        if reads_warnings:
            for name in ('design_warnings', 'warnings'):
                records = node.get(name)
                # İki ad çoğu motorda AYNI listenin kopyasıdır; tekrar
                # sayılmaz.
                if records and records not in seen_warning_lists:
                    seen_warning_lists.append(records)
                    reading.warnings(prefix + name, records)
        _stamp_status(node, prefix, reading)
        for name in STAMPED_CHILDREN:
            child = node.get(name)
            if isinstance(child, dict) and (prefix, name) != ('', 'motor'):
                _stamp_status(child, f'{prefix}{name}.', reading)
    if not reading.evidence:
        return _record(STATE_NOT_EVALUATED, kind, reading,
                       'the result carries no validity record')
    states = [e['state'] for e in reading.evidence]
    status = worst(*states)
    decisive = [e for e in reading.evidence if e['state'] == status]
    basis = '; '.join(f"{e['path']} = {e['value']}" for e in decisive[:4])
    return _record(status, kind, reading, basis)


def _record(status, kind, reading, basis):
    return {'schema': VALIDITY_SCHEMA, 'status': status, 'basis': basis, 'kind': kind,
            'recorded': bool(reading.evidence),
            'evidence': reading.evidence, 'caveats': reading.caveats,
            'unrecognised': reading.unrecognised}


def stamp(result, kind=None):
    """``result['validity']`` yazar ve sonucu döndürür (yerinde değiştirir).

    Damga ``motor`` ve ``motor_geometry`` bloklarına da (kısa hâliyle) yazılır:
    katı ve sıvı sayfaları STEP/DXF/PDF uçlarına YALNIZ ``motor_geometry``
    gönderiyor ve ``design_summary``/``solver_diagnostics`` orada yok; damga
    olmazsa kapı o gövdede hiçbir şey okuyamaz.
    """
    record = assess(result, kind)
    if not isinstance(result, dict):
        return result
    short = {k: record[k] for k in ('schema', 'status', 'basis', 'caveats')}
    nodes = [result]
    if isinstance(result.get('motor'), dict):
        nodes.append(result['motor'])
    for node in nodes:
        for name in STAMPED_CHILDREN:
            if isinstance(node.get(name), dict):
                node[name]['validity'] = dict(short)
    result['validity'] = record
    return result


def block_states(result, prefix=''):
    """Gövdedeki her iç bloğun durumu: ``[(yol, değer, durum), ...]``.

    Hüküm kurmaz; rapor ve tanı içindir ("ısıl koruma değerlendirilmedi"
    motorun tamamını geçersiz yapmaz).
    """
    found = []
    stack = [(prefix, result)]
    while stack:
        path, node = stack.pop()
        if isinstance(node, dict):
            value = node.get('status')
            if isinstance(value, str):
                found.append((f'{path}status', value, classify_word(value)))
            for key, child in node.items():
                if isinstance(child, (dict, list)):
                    stack.append((f'{path}{key}.', child))
        elif isinstance(node, list):
            for i, child in enumerate(node):
                if isinstance(child, dict):
                    stack.append((f'{path[:-1]}[{i}].', child))
    return sorted(found)


# ---------------------------------------------------------------------------
# KAPI — hangi tüketici hangi durumda durur
# ---------------------------------------------------------------------------
ALLOW = 'allow'
MARK = 'mark'       # çıktı verilir ama durumu ÜSTÜNDE yazmak zorundadır
BLOCK = 'block'

_MANUFACTURING = {STATE_OK: ALLOW, STATE_NOT_CONVERGED: BLOCK,
                  STATE_REJECTED: BLOCK, STATE_NOT_EVALUATED: BLOCK}
_DOCUMENT = {STATE_OK: ALLOW, STATE_NOT_CONVERGED: BLOCK,
             STATE_REJECTED: BLOCK, STATE_NOT_EVALUATED: MARK}
_DIAGNOSTIC = {STATE_OK: ALLOW, STATE_NOT_CONVERGED: MARK,
               STATE_REJECTED: MARK, STATE_NOT_EVALUATED: MARK}

#: Tüketici -> {durum: eylem}. Grafik yakınsamayan sonucu DAMGALI gösterir:
#: kullanıcı neyin yakınsamadığını ancak orada görür.
CONSUMERS = {
    'step': _MANUFACTURING,
    'dxf': _MANUFACTURING,
    'stl': _MANUFACTURING,
    'drawings_pdf': _MANUFACTURING,
    'cad_package': _MANUFACTURING,
    'eng': _MANUFACTURING,          # OpenRocket / RASP itki eğrisi
    'flight': _MANUFACTURING,
    'sweep': _MANUFACTURING,        # nokta düşer, tarama durmaz (sweep_point)
    'cfd': _MANUFACTURING,
    'fea': _MANUFACTURING,
    'full_motor': _MANUFACTURING,
    'uncertainty': _MANUFACTURING,
    'pdf_report': _DOCUMENT,
    'xlsx': _DOCUMENT,
    'chart': _DIAGNOSTIC,
}

#: Kapalı kapının makine-okur kodu (HTTP 422). ``design_not_converged`` adı
#: H1-c kartından.
REFUSAL_CODES = {
    STATE_NOT_CONVERGED: 'design_not_converged',
    STATE_REJECTED: 'design_out_of_validity',
    STATE_NOT_EVALUATED: 'design_not_evaluated',
}
_REFUSAL_TEXT = {
    STATE_NOT_CONVERGED:
        'the motor solution did not converge, so its numbers are not a '
        'design. Change the input that the warnings name and calculate again',
    STATE_REJECTED:
        'the motor result is outside the validity of the model or does not '
        'answer the request, so its numbers are not a design',
    STATE_NOT_EVALUATED:
        'the validity of the motor result is not known. Calculate the motor '
        'again and export from that result',
}


class Decision:
    """Kapı kararı. ``bool(decision)`` çıktının verilip verilmeyeceğidir."""

    __slots__ = ('consumer', 'action', 'record')

    def __init__(self, consumer, action, record):
        self.consumer = consumer
        self.action = action
        self.record = record

    def __bool__(self):
        return self.action != BLOCK

    @property
    def status(self):
        return self.record['status']

    @property
    def marked(self):
        """Çıktı durumunu üstünde yazmak zorunda mı."""
        return self.action == MARK

    def banner(self):
        """Damgalı çıktının üstüne yazılacak kısa metin; gerekmezse ``None``."""
        if not self.marked:
            return None
        return (f"{self.status.replace('_', ' ').upper()}: "
                f"{self.record['basis']}")

    def refusal(self, product=None):
        """422 gövdesi (tanı alanları içinde); kapı açıksa ``None``."""
        if self:
            return None
        status = self.status
        return {
            'status': 'error',
            'error': REFUSAL_CODES[status],
            'message': f'{product or self.consumer} was not produced: '
                       f'{_REFUSAL_TEXT[status]}.',
            'validity': self.record,
        }


def gate(result, consumer, kind=None, unrecorded=None, also=()):
    """Tüketici bu sonucu kullanabilir mi. Tanınmayan tüketici hatadır.

    ``unrecorded``: gövde HİÇ geçerlilik kaydı taşımıyorsa uygulanacak eylem
    (``'mark'`` ya da ``'block'``); verilmezse ``not_evaluated`` satırı. 3.0.7
    ve öncesinin sayfaları dışa aktarıma damgasız ``motor_geometry``
    gönderiyordu; geçiş kararı burada TEK sözcükle verilir. Kaydı olan ama
    değerlendirilmemiş sonuca uygulanmaz.

    ``also``: aynı istekte gelen öteki gövdeler. Katı ve sıvı sayfaları PDF
    ucuna elle seçilmiş alanları ``motor_data``, çözücü sonucunun tamamını
    ``analysis_results`` olarak yolluyor; geçerlilik kaydı ikincisindedir.
    Kayıt taşıyan gövdelerin EN KÖTÜSÜ geçerlidir.
    """
    if unrecorded not in (None, MARK, BLOCK):
        raise ValueError(f'unknown action for unrecorded results: '
                         f'{unrecorded!r}')
    try:
        policy = CONSUMERS[consumer]
    except KeyError:
        raise ValueError(f'unknown validity consumer: {consumer!r}') from None
    records = [assess(body, kind) for body in (result, *also)]
    record = max([r for r in records if r['recorded']] or records[:1],
                 key=lambda r: SEVERITY[r['status']])
    action = policy[record['status']]
    if unrecorded is not None and not record['recorded']:
        action = unrecorded
    return Decision(consumer, action, record)


def sweep_point(result, value, kind=None):
    """Tarama noktası: kapı kapalıysa değer ``None`` + neden (boşluk)."""
    decision = gate(result, 'sweep', kind)
    return {'value': value if decision else None,
            'status': decision.status,
            'basis': None if decision else decision.record['basis']}

# -*- coding: utf-8 -*-
"""Tasarım uzayı işleri (Flask Blueprint): gereksinimden aday motorlara.

Uçlar:
  GET    /api/tasarim-uzayi/secenekler      → sınıflar, iticiler, bantlar
  POST   /api/tasarim-uzayi                 → 202 {job_id, …}; 422 alan adıyla
  GET    /api/tasarim-uzayi/<id>            → ``jobs.ExplorationJob.snapshot``
  DELETE /api/tasarim-uzayi/<id>            → süreçler öldürülür
  POST   /api/tasarim-uzayi/<id>/motor      → adayın motor ekranı alanları

Hesap ``hrma.design_space.jobs``ta, ayrı süreçlerde. Bu modül iş kaydını tutar
ve adayın motor girdisini (``candidate['request']``) motor formunun alan
adlarına çevirir; hiçbir performans sayısı üretmez.

ADAYIN AÇILMASI. Motor ekranında hesap YENİDEN yapılır ve aynı sayıyı
vermelidir. Bunun için adayın karar vermediği her sayı alanı BOŞ bırakılır:
boş alan istek gövdesine girmez ve motor kendi değerini kullanır, aramada da
öyle hesaplanmıştır. Adayın girdisi formda yoksa aday açılmaz
(``design_input_not_in_form``): eksik girdiyle başka bir motor açılırdı.
"""

import math
import re
import secrets
import threading
import time

from flask import Blueprint, current_app, jsonify, request

from hrma.ui_ucus import ALANLAR as FLIGHT_FIELDS
from hrma.utils.job_process import JobProcessError

api_tasarim = Blueprint('api_tasarim', __name__)

PREFIX = '/api/tasarim-uzayi'
#: Aynı anda tek arama: iki süreci dakikalarca doldurur.
MAX_RUNNING = 1
#: Saklanan biten iş (geniş tarama ve ondan doğan derin aramalar).
MAX_FINISHED = 6
#: İptal isteğinin süreçlerin ölmesini beklediği üst sınır [s].
CANCEL_WAIT_S = 1.5


# ---------------------------------------------------------------------------
# İş kaydı
# ---------------------------------------------------------------------------
class _Entry:
    def __init__(self, job, body):
        self.id = secrets.token_hex(12)
        self.job, self.body = job, body
        self.created = time.monotonic()

    def finished(self):
        return self.job.state != 'running'


_entries = {}
_lock = threading.Lock()


class _Busy(RuntimeError):
    pass


def _start(body):
    from hrma.design_space import jobs
    with _lock:
        done = sorted((e for e in _entries.values() if e.finished()),
                      key=lambda e: e.created)
        for old in done[:max(0, len(done) - MAX_FINISHED)]:
            del _entries[old.id]
        if len(_entries) - sum(e.finished() for e in _entries.values()) \
                >= MAX_RUNNING:
            raise _Busy()
        entry = _Entry(jobs.start(body), body)
        _entries[entry.id] = entry
    return entry


def _find(job_id):
    with _lock:
        return _entries.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_design_space_job',
                    'message': 'Unknown or expired design space job id.',
                    'job_id': str(job_id)[:64]}), 404


def _snapshot(entry):
    return dict(entry.job.snapshot(), status='success', job_id=entry.id,
                stage=entry.body.get('stage') or 'wide',
                requirement=entry.body.get('requirement'))


def _rejected(problems):
    return jsonify({
        'status': 'error', 'error': 'invalid_requirement',
        'message': '; '.join(str(p.get('message') or
                                 f"{p['field']}: {p['reason']}")
                             for p in problems)[:1000],
        'invalid_fields': problems}), 422


# ---------------------------------------------------------------------------
# Aday → motor formu
# ---------------------------------------------------------------------------
#: Motor girdisi → form alanı; yazılmayan ad iki yerde aynıdır.
FIELD_OF = {
    'hybrid': {'atmospheric_pressure': 'single_pressure',
               'initial_gox': 'mass_flux_chamber'},
    # Katı motor kurucusunun ``chamber_diameter``i tanenin DIŞ çapıdır; formda
    # o adla duran alan kasa iç çapıdır (``solid_rocket_engine`` D_chamber).
    'solid': {'chamber_diameter': 'outer_diameter'},
    'liquid': {},
}
#: Forma yazılmayan girdiler. ``eta_c_star``: uç, boş c* verimini AYNI
#: çözümleyiciyle doldurur (``resolve_hybrid_c_star_efficiency``).
RESOLVED_BY_THE_ENDPOINT = {'hybrid': ('eta_c_star',), 'solid': (),
                            'liquid': ()}


def _solid_propellant_name(key):
    """Katı formun itici adı kutusu: seçilen iticinin form kaydındaki adı."""
    from hrma.ui_kati import kati_form_semasi
    records = kati_form_semasi(current_app.view_functions['solid']())[
        'kayit']['barut']['options']
    return next(r['name'] for r in records if r['key'] == key)


def _form_only_values(motor_class, engine_request):
    """Adayın motorun kendi değerinde bıraktığı, formun ise boş kalınca
    başka bir sayı gönderdiği alanlar: motorun değeri adıyla yazılır.

    * ``oxidizer_temp``: sayfa boş kutuda 293 gönderir, motorun varsayılanı
      293,15 K (toplam itkide 16 N·s fark, ölçüldü).
    * Gerileme çifti: dosyada durmazsa proje açılışı eski sürüm uyarısı verir
      ve katalog değişince motor da değişir.
    * Katıda itici adı: kutu yazılmazsa formun ilk iticisinin adı kalır.
    """
    if motor_class == 'solid':
        return {'propellant_name': _solid_propellant_name(
            engine_request['propellant_type'])}
    if motor_class != 'hybrid':
        return {}
    from hrma.data.propellant_database import hybrid_regression_pair
    from hrma.engines.hybrid_rocket_engine import TANK_TEMPERATURE_DEFAULT_K
    pair = hybrid_regression_pair(engine_request['fuel_type'],
                                  engine_request.get('oxidizer_type'))
    return {'oxidizer_temp': TANK_TEMPERATURE_DEFAULT_K,
            'regression_a': pair['a'], 'regression_n': pair['n']}


#: Motora girmeyen sayı alanları: formun kendi değeri kalır. Boş yazılırsa
#: uçuş ekranı "yörünge girdileri boş" deyip hibrit adayı uçurmuyordu.
_KEEP = frozenset(('mc_n_samples', 'launch_altitude') + tuple(
    k for k in FLIGHT_FIELDS['hybrid'] + FLIGHT_FIELDS['solid']
    if k not in ('initial_mass', 'final_mass', 'reference_area')))


class NotOpenable(ValueError):
    """Adayın motor formunda karşılığı olmayan girdileri var."""

    def __init__(self, fields):
        self.fields = list(fields)
        super().__init__(', '.join(self.fields))


def _form_inputs(motor_class):
    """Motor sayfasının formu: ``{alan: 'number' | 'select' | 'checkbox' …}``.

    Alan listesi sayfanın üretilmiş HTML'inden okunur, burada yazılmaz: forma
    alan eklenince aday kendiliğinden açılabilir olur.
    """
    html = current_app.view_functions[motor_class]()
    if motor_class == 'hybrid':
        from hrma.ui_hibrit import form_html
        out = {}
        for tag, attrs in re.findall(r'<(input|select|textarea)\b([^>]*)>',
                                     form_html(html)):
            name = re.search(r'\bid="([^"]+)"', attrs)
            kind = re.search(r'\btype="([^"]+)"', attrs)
            if name:
                out[name.group(1)] = (tag if tag != 'input' else
                                      kind.group(1) if kind else 'text')
        return out
    if motor_class == 'solid':
        from hrma.ui_kati import kati_form_semasi
        fields = kati_form_semasi(html)['alanlar']
    else:
        from hrma.ui_routes import sivi_form_semasi
        fields = sivi_form_semasi(html)['alanlar']
    return {f['alan']: (f['oge'] if f['oge'] != 'input'
                        else f['nitelik'].get('type', 'text'))
            for f in fields}


def form_fields(motor_class, engine_request, form):
    """Adayın motor girdisi → proje dosyasının ``inputs.fields`` sözlüğü.

    ``form``: :func:`_form_inputs`. Formda yeri olmayan girdi varsa
    :class:`NotOpenable`.
    """
    names = FIELD_OF[motor_class]
    values = {names.get(k, k): v for k, v in engine_request.items()
              if k not in RESOLVED_BY_THE_ENDPOINT[motor_class]}
    missing = sorted(k for k in values if k not in form)
    if missing:
        raise NotOpenable(missing)
    fields = {k: '' for k, kind in form.items()
              if kind == 'number' and k not in _KEEP}
    fields.update(_form_only_values(motor_class, engine_request))
    fields.update(values)
    return fields


def mission_vehicle(motor_class, mission, metrics, form=()):
    """Görev kipinde adayın uçtuğu araç, proje dosyasının kendi alanlarıyla.

    Aday görevin gövdesi, yükü, çapı, sürüklemesi ve rampasıyla uçuruldu; proje
    yalnız motoru taşırsa uçuş ekranı "yalnız motor" uçurur ve başka bir tepe
    yazar. Dönüş: ``(form alanları, inputs.dynamic.flight)``; görev yoksa
    ``({}, None)``.

    Gövde motordan ve tanktan genişse çap elle yazılır. O zaman ağırlık merkezi
    motorun kalemlerinden kurulmaz ve 6-DOF ayrı faydalı yük kabul etmez
    (``payload_needs_component_cg``): yük, gövde kütlesine katılır.
    """
    if not mission:
        return {}, None
    motor_d = float(metrics['outer_diameter_m'])
    body = float(mission['body_diameter_m'])
    dry, payload = mission['airframe_dry_mass_kg'], mission['payload_kg']
    sixdof = {'sd_cd0': mission['drag_coefficient'],
              'sd_elev': mission['launch_elevation_deg'],
              'sd_rail': mission['rail_length_m']}
    area = {}
    if body > motor_d:
        sixdof['sd_body_d'] = body
        dry, payload = dry + payload, ''
        a_mm2 = math.pi / 4.0 * body ** 2 * 1e6
        area = {'reference_area': a_mm2}
    sixdof = {k: f'{float(v):.12g}' for k, v in sixdof.items() if v > 0}
    fields = {'airframe_mass': dry, 'payload_mass': payload}
    if motor_class == 'hybrid':
        # Hibrit formu düzlemsel uçuşun koşullarını da taşır.
        fields.update({k: v for k, v in dict(
            area, drag_coefficient=mission['drag_coefficient'],
            launch_angle=mission['launch_elevation_deg'],
            launch_altitude=mission['launch_altitude_m'],
            traj_alt_start=mission['launch_altitude_m']).items()
            if k in form})
    return fields, {
        'format': 1, 'trajectory_user_typed': [],
        # Görevin fırlatma yeri: uçuş ekranının iki uçuşu da oradan başlar.
        'launch_site_altitude_m': mission['launch_altitude_m'],
        'sixdof': {'format': 1, 'fields': sixdof,
                   'user_typed': sorted(sixdof), 'mass_mode': 'simple',
                   'components': []}}


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_tasarim.route(PREFIX + '/secenekler', methods=['GET'])
def options():
    """Formun okuduğu sınıflar, iticiler ve bantlar (tek kaynak: modül)."""
    from hrma.design_space import config as C, requirements as R
    from hrma.design_space.jobs import TIME_LIMIT_S
    from hrma.engines.hybrid_rocket_engine import SAFETY_FACTOR_DEFAULT
    return jsonify({
        'status': 'success',
        # Ekranın açılış değeri: üç motor formuyla aynı. Sunucu eksik alanı
        # yine reddeder; değer formda görünür ve gövdeyle gönderilir.
        'safety_factor_default': SAFETY_FACTOR_DEFAULT,
        'motor_classes': list(C.MOTOR_CLASSES),
        'propellants': {k: v[0] for k, v in R.PROPELLANTS.items()},
        'safety_factor_band': list(R.SAFETY_FACTOR_BAND),
        'ambient_pressure_band_bar': list(C.AMBIENT_PRESSURE_BAND_BAR),
        'combustion_efficiency_band_pct': [50.0, 100.0],
        'mission_bands': {k: list(v) for k, v in R.MISSION_BANDS.items()},
        'deep_max_architectures': C.DEEP_MAX_ARCHITECTURES,
        'time_limit_s': TIME_LIMIT_S, 'max_running': MAX_RUNNING})


@api_tasarim.route(PREFIX, methods=['POST'])
def start_job():
    """Gövde ``jobs.BODY_FIELDS``; hatalı gereksinim süreç açmadan döner."""
    from hrma.design_space.requirements import RequirementRejected
    try:
        entry = _start(request.get_json(silent=True))
    except RequirementRejected as exc:
        return _rejected(exc.problems)
    except _Busy:
        return jsonify({
            'status': 'error', 'error': 'design_space_busy',
            'max_running': MAX_RUNNING,
            'message': ('A design space search is already in progress. Stop '
                        'it or wait for it.')}), 409
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': exc.code,
                        'message': str(exc)}), 500
    return jsonify({'status': 'queued', 'job_id': entry.id,
                    'poll_url': f'{PREFIX}/{entry.id}'}), 202


@api_tasarim.route(PREFIX + '/<job_id>', methods=['GET'])
def job_status(job_id):
    entry = _find(job_id)
    return _unknown(job_id) if entry is None else jsonify(_snapshot(entry))


@api_tasarim.route(PREFIX + '/<job_id>', methods=['DELETE'])
def cancel_job(job_id):
    entry = _find(job_id)
    if entry is None:
        return _unknown(job_id)
    if not entry.job.cancel():
        return jsonify(dict(_snapshot(entry), status='error', result=None,
                            error='design_space_job_finished')), 409
    entry.job.wait(CANCEL_WAIT_S)
    return jsonify(dict(_snapshot(entry), cancel_requested=True))


@api_tasarim.route(PREFIX + '/<job_id>/motor', methods=['POST'])
def candidate_motor(job_id):
    """Gövde ``{'candidate_id'}``: biten işin uygun adayı → form alanları."""
    entry = _find(job_id)
    if entry is None:
        return _unknown(job_id)
    if entry.job.state != 'done':
        return jsonify({'status': 'error', 'error': 'design_space_job_not_done',
                        'message': 'This search has no finished result.'}), 409
    body = request.get_json(silent=True)
    wanted = body.get('candidate_id') if isinstance(body, dict) else None
    row = next((r for r in entry.job.result()['feasible']
                if r['id'] == wanted), None)
    if row is None:
        return jsonify({'status': 'error', 'error': 'unknown_candidate',
                        'field': 'candidate_id',
                        'message': 'No feasible candidate of this search has '
                                   'this id.'}), 404
    form = _form_inputs(row['motor_class'])
    try:
        fields = form_fields(row['motor_class'], row['request'], form)
    except NotOpenable as exc:
        return jsonify({
            'status': 'error', 'error': 'design_input_not_in_form',
            'fields': exc.fields,
            'message': ('The motor page has no field for these design inputs, '
                        'so opening the design there would give a different '
                        'motor: ' + ', '.join(exc.fields))}), 422
    vehicle, flight = mission_vehicle(
        row['motor_class'], entry.job.result()['requirement'].get('mission'),
        row['metrics'], form)
    fields.update(vehicle)
    return jsonify({'status': 'success', 'motor_type': row['motor_class'],
                    'candidate_id': row['id'], 'fields': fields,
                    'flight': flight, 'metrics': row['metrics']})

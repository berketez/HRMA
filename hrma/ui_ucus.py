"""Yeni arayüzün uçuş sayfası (Flask Blueprint).

Rotalar:
  GET /yeni/ucus                    -> uçuş ekranı
  GET /yeni/ucus/kurallar/<tur>.js  -> motor türünün uçuş kuralları

Sayfa hesap yapmaz. Uçuş ``/api/trajectory-analysis`` (düzlemsel, inişe
kadar) ve ``/api/six-dof-analysis`` (tam, tepeye kadar) uçlarından, araç
``/api/flight-vehicle``dan, tasarım dosyası ``/api/import/ork``dan gelir.

TEK KAYNAK — İSTEK GÖVDESİ. İki uçuşun gövdesini eski motor sayfalarının
kendi kuralları kurar, burada ikinci kopyaları yazılmaz:

* 6-DOF: ``static/js/sixdof_panel.js`` olduğu gibi çalışır. Motor türüne bağlı
  iki kural (hangi itki uçar, form nereden dolar) eski sayfanın betiğinden
  ADIYLA çekilir.
* Yörünge: eski sayfanın ``computeTrajectory`` / ``calculateTrajectory``
  işlevi, dolum kurallarıyla birlikte aynen çekilir.
* Yörünge alanlarının adı, varsayılanı, adımı ve etiketi eski sayfanın
  ÜRETİLMİŞ HTML'inden okunur.

Aranan işlev, seçenek ya da alan bulunamazsa ``RuntimeError``: yarım kuralla
uçuş ekranı açılmaz. Gövde eşitliğinin bekçisi
``tests/ui/test_ui_ucus_govde.py``.
"""

import functools
import json
import re
from html.parser import HTMLParser

import numpy as np

from flask import Blueprint, Response, abort, current_app, render_template

from hrma.constants import G_0
from hrma.ui_hibrit import _JS, _jetonlar, betikten_sec

ui_ucus = Blueprint('ui_ucus', __name__)

#: Motor türü -> eski sayfanın görünüm işlevi.
SAYFA = {'hybrid': 'hybrid', 'solid': 'solid', 'liquid': 'liquid'}

#: Yörünge alanları: ekrandaki sıra. Hibrit adları eski hibrit sayfanındır.
ALANLAR = {
    'solid': ('traj_initial_mass', 'traj_final_mass', 'traj_drag_coeff',
              'traj_ref_area', 'traj_burn_time', 'wind_speed',
              'parachute_area', 'parachute_cd', 'parachute_deploy_delay'),
    'liquid': ('traj_initial_mass', 'traj_final_mass', 'traj_drag_coeff',
               'traj_ref_area', 'traj_burn_time'),
    'hybrid': ('initial_mass', 'final_mass', 'drag_coefficient',
               'reference_area', 'launch_angle', 'traj_alt_start',
               'traj_alt_end', 'traj_points', 'wind_speed', 'wind_direction',
               'parachute_area', 'parachute_cd', 'parachute_deploy_delay'),
}
#: Eski sıvı sayfasında paraşüt alanı yok; ekran katı sayfanınkileri alır.
#: Boş kaldıkça istek gövdesine girmezler (``kose.js``).
PARASUT = ('parachute_area', 'parachute_cd', 'parachute_deploy_delay')

#: Girdi öğesinden aynen taşınan nitelikler.
_NITELIKLER = ('type', 'value', 'min', 'max', 'step', 'placeholder',
               'disabled')

#: Eski sayfanın betiğinden çekilen kök işlevler.
_KOKLER = {
    'solid': ('computeTrajectory', 'prefillTrajectoryInputs',
              'prefillSixDofInputs'),
    'liquid': ('computeTrajectory', 'liquidTrajectorySeed', 'liquidSixDofSeed',
               '_liquidSixDofDrive', '_liquidSixDofRetMetni',
               'updateSixDofEngineNote'),
    'hybrid': ('trajKalkisKutlesiniEsitle',),
}

#: Ekranın kendi karşılığını verdiği adlar (form okuma, çizim, bildirim).
_HARIC = ('currentResults', 'collectAllParameters', 'renderRecoverySummary',
          'hrmaFigureLayout', 'HRMA_PLOT_CONFIG', 'liquidPlot', 'getFormData',
          'showLoading', 'showMessage', 'showError', 'showWarning')

_SAR = '''/* Üretilmiş dosya: hrma/ui_ucus.py kurallar(%(tur)s).
   Kaynak: eski motor sayfasının kendi betiği. Ağ ve çizim köprüden geçer. */
(function (K) {
'use strict';
var fetch = K.fetch, Plotly = K.cizimsiz, T = K.T, TF = K.TF;
var collectAllParameters = K.motorFormu, getFormData = K.motorFormu;
var renderRecoverySummary = K.yok, showLoading = K.yok, showMessage = K.yok;
var showError = K.hata, showWarning = K.yok, liquidPlot = K.yok;
var hrmaFigureLayout = function (d) { return d; }, HRMA_PLOT_CONFIG = {};
%(govde)s
K.kural = { tur: %(tur_js)s, alanlar: %(alanlar)s,
  secenek: %(secenek)s,
  %(baglar)s };
})(window.HRMAUcusKose);
'''

#: Köprünün çağırdığı adlar -> kural işlevi.
_BAGLAR = {
    'solid': 'yorunge: computeTrajectory, '
             'doldur: function (y) { prefillTrajectoryInputs(y); '
             'prefillSixDofInputs(y); }, not: null',
    'liquid': 'yorunge: computeTrajectory, '
              'doldur: function (y) { liquidTrajectorySeed(y); }, '
              'not: updateSixDofEngineNote',
    'hybrid': 'yorunge: calculateTrajectory, '
              'doldur: function () { trajKalkisKutlesiniEsitle(); }, '
              'not: null, aracTanimi: aracTanimi',
}


class _AlanOkuyucu(HTMLParser):
    """Kimliği verilen girdilerin nitelikleri, etiketi ve ipucu."""

    def __init__(self, adlar):
        super().__init__(convert_charrefs=True)
        self.adlar, self.bulunan = set(adlar), {}
        self._etiket = self._ipucu = None
        self._hedef = None

    def handle_starttag(self, tag, attrs):
        a = {k: ('' if v is None else v) for k, v in attrs}
        if tag == 'label':
            self._etiket = self._ipucu = None
        elif tag == 'span' and 'data-i18n' in a:
            s = {'anahtar': a['data-i18n'], 'metin': ''}
            if 'tooltip-text' in a.get('class', ''):
                self._ipucu = s
            elif self._etiket is None:
                self._etiket = s
            else:
                return
            self._hedef = s
        elif tag == 'input' and a.get('id') in self.adlar:
            self.bulunan[a['id']] = {
                'alan': a['id'], 'etiket': self._etiket,
                'ipucu': self._ipucu,
                'nitelik': {k: a[k] for k in _NITELIKLER if k in a}}

    def handle_data(self, data):
        if self._hedef is not None:
            self._hedef['metin'] += data

    def handle_endtag(self, tag):
        if tag == 'span':
            self._hedef = None


def yorunge_alanlari(html, tur, adlar=None):
    """Eski sayfanın yörünge alanları, ``ALANLAR`` sırasıyla."""
    adlar = adlar or ALANLAR[tur]
    o = _AlanOkuyucu(adlar)
    o.feed(re.sub(r'<script\b.*?</script>', '', html, flags=re.S))
    o.close()
    eksik = [k for k in adlar
             if k not in o.bulunan or o.bulunan[k]['etiket'] is None]
    if eksik:
        raise RuntimeError('%s page trajectory fields changed: %s'
                           % (tur, ', '.join(eksik)))
    return [o.bulunan[k] for k in adlar]


def _cagri_argumani(betik, imza):
    """``imza(`` çağrısının tek argümanı, metin olarak (parantez sayılır)."""
    bas = betik.find(imza + '(')
    if bas < 0 or betik.find(imza + '(', bas + 1) >= 0:
        raise RuntimeError('engine page script changed: %s' % imza)
    bas += len(imza)
    derin = 0
    for tur, metin, konum in _jetonlar(betik[bas:]):
        if tur != 'nokta':
            continue
        derin += (metin in '([{') - (metin in ')]}')
        if derin == 0:
            return betik[bas + 1:bas + konum]
    raise RuntimeError('engine page script is not closed: %s' % imza)


_TANIM = re.compile(r'^( *)(?:(?:async )?function (\w+) *\(|(?:const|let|var) '
                    r'(\w+)\b)', re.M)


def _girintiden_sec(betik, kokler, haric, disaridan):
    """Kök işlevler ve kullandıkları üst düzey tanımlar, kaynak sırasıyla.

    Katı ve sıvı sayfasının ana betiği 10 000 satırı aşar; bölünmesi
    girintiyle yapılır (üst düzey tanım en sığ girintidedir ve aynı girintide
    kapanır), yalnız alınan parçalar jetonlanır. Dönen metin ``node --check``
    bekçisinden geçer (``tests/ui/test_ui_ucus_rotalar.py``).
    """
    uyan = list(_TANIM.finditer(betik))
    taban = min(len(m.group(1)) for m in uyan if m.group(2))
    tanim = {}
    for m in uyan:
        if len(m.group(1)) != taban:
            continue
        ad, b = m.group(2) or m.group(3), ' ' * taban
        if m.group(2):
            son = re.compile(r'^%s\}' % b, re.M).search(betik, m.end())
        else:
            son = re.compile(r';[ \t]*(?://[^\n]*)?$(?=\n(?:[ \t]*\n)*'
                             r' {0,%d}\S)' % taban, re.M).search(betik, m.end())
        if son is None:
            raise RuntimeError('engine page script is not closed: %s' % ad)
        # aynı ad iki kez tanımlıysa tarayıcı sonuncuyu kullanır
        tanim[ad] = (m.start(), betik[m.start():son.end()])
    eksik = [k for k in kokler if k not in tanim]
    if eksik:
        raise RuntimeError('engine page script changed; not found: '
                           + ', '.join(eksik))
    yigin, alinan = list(kokler) + sorted(disaridan), {}
    while yigin:
        ad = yigin.pop()
        if ad in alinan or ad in haric or ad not in tanim:
            continue
        alinan[ad] = tanim[ad]
        for tur, metin, _ in _jetonlar(tanim[ad][1]):
            if tur == 'ad':
                yigin.append(metin)
            elif tur == 'sablon':
                yigin += re.findall(r'[A-Za-z_$][\w$]*', metin)
    return '\n'.join(k for _, k in sorted(alinan.values()))


def _atama_degeri(betik, imza):
    """``imza = {…}`` atamasının nesnesi, metin olarak."""
    bas = betik.find(imza)
    if bas < 0:
        raise RuntimeError('engine page script changed: %s' % imza)
    bas = betik.index('{', bas)
    derin = 0
    for tur, metin, konum in _jetonlar(betik[bas:]):
        if tur == 'nokta':
            derin += (metin in '([{') - (metin in ')]}')
            if derin == 0:
                return betik[bas:bas + konum + 1]
    raise RuntimeError('engine page script is not closed: %s' % imza)


@functools.lru_cache(maxsize=6)
def _kurallar(tur, html, app_js, kati_html):
    betikler = re.findall(r'<script>(.*?)</script>', html, re.S)
    if not betikler:
        raise RuntimeError('%s page has no inline script' % tur)
    ana = max(betikler, key=len)
    secenek = _cagri_argumani(
        next((b for b in betikler if 'SixDofPanel.init({' in b), ''),
        'SixDofPanel.init')
    disari = {m for t, m, _ in _jetonlar(secenek) if t == 'ad'}
    if tur != 'hybrid':
        parcalar = [_girintiden_sec(ana, _KOKLER[tur], _HARIC, disari)]
    else:
        # Uçuş işlevi app.js'te; araç tanımı (6-DOF tohumu) sayfada
        govde, eksik = betikten_sec(ana, _KOKLER[tur], (), _HARIC, disari)
        app, _ = betikten_sec(app_js, ('calculateTrajectory',), (),
                              _HARIC, eksik)
        tanim = _atama_degeri(
            next(b for b in betikler if 'window.HRMAVehicleSpec =' in b),
            'window.HRMAVehicleSpec =')
        parcalar = [app, govde, 'var aracTanimi = %s;' % tanim]
    return _SAR % {
        'tur': tur, 'tur_js': json.dumps(tur), 'govde': '\n'.join(parcalar),
        'alanlar': json.dumps(
            yorunge_alanlari(html, tur) + (yorunge_alanlari(
                kati_html, 'solid', PARASUT) if kati_html else []),
            ensure_ascii=False),
        'secenek': secenek, 'baglar': _BAGLAR[tur]}


def kurallar(tur, html, kati_html=None):
    """Uçuş ekranının yüklediği kural betiği.

    ``kati_html``: sıvı motorda paraşüt alanlarının alındığı katı sayfa.
    """
    return _kurallar(tur, html, (_JS / 'app.js').read_text(encoding='utf-8'),
                     kati_html)


def ucus_durumu(cozucu, res, idx):
    """6-DOF çözümünün ``series`` ile AYNI örneklerdeki duruş ve yük serisi.

    Çözücünün kendi durumundan okunur, uçuş yeniden çözülmez:

    * ``attitude_quaternion``: ``res['quaternion']`` (gövde → doğu, kuzey,
      yukarı; skaler önce), birim boya getirilmiş.
    * ``static_margin_cal``: (x_cp(M) − x_cg(t)) / d; ağırlık merkezi
      çözücünün ``_cg_at``ı, basınç merkezi ``aero.at_mach``.
    * ``kinematic_acceleration_m_s2``: |dv/dt|, çözücünün kuvvetlerinden
      (``_derivatives``; sayısal türev değil). Sayısal türev itkinin
      kesildiği anı bir örnek yayıyor, en büyük yükü %10'a kadar düşük
      gösteriyordu (3.1.0, Z4/K6). Yanma sonunda itki süreksizdir: iki
      yan ayrı hesaplanır, örnek yükü büyük olan yanı taşır.
    * ``load_factor_g``: |dv/dt − g| / g0, yerçekimi dışındaki kuvvetlerin
      ivmesi (yörünge çözücüsünün ``sensed_acceleration`` tanımı); g,
      çözücünün denkleminde kullandığı yerel değerdir.
    * ``max_load_factor_g``: bütün örneklerden (seyreltilmeden önce) ve
      yanma sonunun iki yanından; anı ``max_load_factor_time_s``.
    """
    t = np.asarray(res['time'], dtype=float)
    q = np.asarray(res['quaternion'], dtype=float)
    # res['velocity'] satırları (kuzey, doğu, yukarı); duruş çerçevesi ENU
    v = np.asarray(res['velocity'], dtype=float)[[1, 0, 2]]
    mach = np.asarray(res['mach'], dtype=float)
    alt = np.asarray(res['altitude'], dtype=float)
    q = q / np.linalg.norm(q, axis=0)
    durum = cozucu._son_cozum[1]
    tb = float(cozucu.t_burn)
    ivme = np.array([
        cozucu._derivatives(
            np.nextafter(tb, 0.0) if t[k] == tb else float(t[k]),
            durum[:, k])[3:6] for k in range(t.size)]).T
    g = cozucu.g_surface * (
        cozucu._r_site / (cozucu._r_site + np.maximum(alt, 0.0))) ** 2
    duyulan = ivme.copy()
    duyulan[2] += g
    yuk = np.linalg.norm(duyulan, axis=0) / G_0
    for k in np.nonzero(t == tb)[0]:         # yanma sonunun itkisiz yanı
        a = cozucu._derivatives(tb, durum[:, k])[3:6]
        n = float(np.linalg.norm(a + np.array([0.0, 0.0, g[k]])) / G_0)
        if n > yuk[k]:
            yuk[k], ivme[:, k] = n, a
    k_n = int(np.argmax(yuk))
    n_max, t_n = float(yuk[k_n]), float(t[k_n])
    xcg = np.array([cozucu._cg_at(float(t[i])) for i in idx])
    xcp = np.array([cozucu.aero.at_mach(float(mach[i]))[1] for i in idx])
    return {
        'frame': 'body x axis (nose) to east, north, up; scalar first',
        'attitude_quaternion': q[:, idx].T.tolist(),
        'velocity_enu_m_s': v[:, idx].T.tolist(),
        'kinematic_acceleration_m_s2':
            np.linalg.norm(ivme, axis=0)[idx].tolist(),
        'load_factor_g': yuk[idx].tolist(),
        'max_load_factor_g': n_max,
        'max_load_factor_time_s': t_n,
        'static_margin_cal': ((xcp - xcg) / cozucu.aero.d).tolist(),
        'x_cg_m': xcg.tolist(),
        'x_cp_m': xcp.tolist(),
        'mass_kg': [cozucu._mass_at(float(t[i])) for i in idx],
        'basis': ('read from the solved 6-DOF state at the samples of '
                  '`series`; acceleration comes from the forces of the '
                  'solver at those states, the load factor excludes gravity; '
                  'max_load_factor_g covers every solver sample and both '
                  'sides of burnout'),
    }


@ui_ucus.route('/yeni/ucus')
def yeni_ucus():
    from hrma import __version__
    return render_template('ui/ucus.html', surum=__version__)


@ui_ucus.route('/yeni/ucus/kurallar/<tur>.js')
def yeni_ucus_kurallari(tur):
    if tur not in SAYFA:
        abort(404)
    html = current_app.view_functions[SAYFA[tur]]()
    kati = current_app.view_functions['solid']() if tur == 'liquid' else None
    return Response(kurallar(tur, html, kati), mimetype='text/javascript')

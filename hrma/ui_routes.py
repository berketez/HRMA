"""Yeni arayüzün sayfa rotaları ve salt-okur uçları (Flask Blueprint).

Rotalar:
  GET  /yeni             -> açılış (motor türü seçimi, son projeler)
  GET  /yeni/sivi        -> sıvı motor çalışma alanı
  POST /api/ui/cad-plan  -> hesap yanıtından CAD parça planı (salt okur)

Eski sayfalar (``/``, ``/hybrid``, ``/solid``, ``/liquid``) değişmez; yeni
sayfalar onların yanında durur.

TEK KAYNAK — FORM ALANLARI. Yeni sıvı formu alan adını, birimi, aralığı,
adımı, varsayılanı, seçenekleri ve çeviri anahtarlarını KENDİSİ yazmaz:
``/liquid`` sayfasının üretilmiş HTML'inden okunur (``sivi_form_semasi``).
Eski sayfada bir aralık değişirse yeni sayfa aynı anda değişir; iki kopya
yoktur. Hangi alanın hangi başlık altında duracağı yalnız görünüş kararıdır
ve istemcidedir (``static/ui/js/sivi_form.js``); istemcide yeri olmayan alan
gizlenmez, "Diğer" başlığına düşer.
"""

import json
from html.parser import HTMLParser

from flask import Blueprint, current_app, jsonify, render_template, request

from hrma.security.json_body import json_object_error

ui_routes = Blueprint('ui_routes', __name__)

#: Hesap gövdesine girmeyen, sonuç bölümündeki grupların başlangıcı. Form
#: bu öğeden önce biter (``liquid.html`` sonuç kabı).
_SONUC_KABI = 'results'

#: Kapanış etiketi olmayan HTML öğeleri (yığın hesabı bunları saymaz).
_BOS_OGELER = frozenset((
    'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
    'meta', 'source', 'track', 'wbr'))

#: Alan grubunun görünürlük kuralları (eski sayfanın kendi nitelikleri).
_GRUP_NITELIKLERI = ('id', 'data-cooling-only', 'data-liq-inj-show',
                     'data-liq-inj-hide', 'data-liq-ambient-show')

#: Girdi öğesinden aynen taşınan nitelikler.
_GIRDI_NITELIKLERI = ('type', 'value', 'min', 'max', 'step', 'placeholder',
                      'data-i18n-placeholder', 'data-prefilled',
                      'autocomplete')


class _FormOkuyucu(HTMLParser):
    """``.form-group`` bloklarını alan kaydına çevirir."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.alanlar = []
        self.kayit = None        # etiketlerin eşlendiği sunucu kaydı
        self.bitti = False
        self._yigin = []         # (etiket, sınıflar)
        self._grup = None        # açık form-group kaydı
        self._grup_derinligi = 0
        self._metin = None       # (hedef sözlük, anahtar, kapanış derinliği)

    def handle_starttag(self, tag, attrs):
        a = {k: ('' if v is None else v) for k, v in attrs}
        siniflar = a.get('class', '').split()
        if a.get('id') == _SONUC_KABI:
            self.bitti = True
        if a.get('id') == 'liquidFormRegistry':
            self.kayit = a.get('data-registry')
        if tag not in _BOS_OGELER:
            self._yigin.append(tag)
        if self.bitti:
            return
        if self._grup is None:
            if tag == 'div' and 'form-group' in siniflar:
                self._grup = {'grup': {k: a[k] for k in _GRUP_NITELIKLERI
                                       if k in a},
                              'etiket': None, 'birim': None, 'ipucu': None}
                self._grup_derinligi = len(self._yigin)
            return
        g = self._grup
        if tag == 'span' and 'label' in self._yigin:
            if 'unit' in siniflar:
                self._metin_ac(g, 'birim', a)
            elif 'tooltip-text' in siniflar:
                self._metin_ac(g, 'ipucu', a)
            elif 'optional-mark' in siniflar:
                g['istege_bagli'] = True
            elif g['etiket'] is None:
                self._metin_ac(g, 'etiket', a)
        elif tag in ('input', 'select') and a.get('id') and 'alan' not in g:
            g['alan'] = a['id']
            g['oge'] = tag
            g['nitelik'] = {k: a[k] for k in _GIRDI_NITELIKLERI if k in a}
            if tag == 'select':
                g['secenekler'] = []
        elif tag == 'option' and 'secenekler' in g:
            s = {'value': a.get('value', ''), 'selected': 'selected' in a,
                 'gizli': 'hidden' in a or 'disabled' in a}
            g['secenekler'].append(s)
            self._metin_ac(s, 'metin', a)

    def _metin_ac(self, hedef, ad, nitelikler):
        hedef[ad] = {'anahtar': nitelikler.get('data-i18n'), 'metin': ''}
        self._metin = (hedef[ad], len(self._yigin))

    def handle_data(self, data):
        if self._metin is not None:
            self._metin[0]['metin'] += data

    def handle_endtag(self, tag):
        if tag in _BOS_OGELER or tag not in self._yigin:
            return
        while self._yigin:
            if self._metin is not None and len(self._yigin) <= self._metin[1]:
                self._metin[0]['metin'] = ' '.join(
                    self._metin[0]['metin'].split())
                self._metin = None
            if self._grup is not None and \
                    len(self._yigin) <= self._grup_derinligi:
                if 'alan' in self._grup:
                    self.alanlar.append(self._grup)
                self._grup = None
            if self._yigin.pop() == tag:
                break


def sivi_form_semasi(html):
    """``/liquid`` HTML'inden form şeması: ``{'alanlar': [...], 'kayit'}``.

    Alan bulunamazsa ``RuntimeError``: eski sayfanın yapısı değişmişse yeni
    sayfa boş form göstermez, kırmızı kalır.
    """
    o = _FormOkuyucu()
    o.feed(html)
    o.close()
    if not o.alanlar or o.kayit is None:
        raise RuntimeError('liquid form markup could not be read: %d fields, '
                           'registry %s' % (len(o.alanlar),
                                            'present' if o.kayit else
                                            'missing'))
    return {'alanlar': o.alanlar, 'kayit': json.loads(o.kayit)}


def _surum():
    from hrma import __version__
    return __version__


@ui_routes.route('/yeni')
def yeni_acilis():
    return render_template('ui/kabuk.html', ekran='acilis', surum=_surum(),
                           form_semasi=None)


@ui_routes.route('/yeni/sivi')
def yeni_sivi():
    html = current_app.view_functions['liquid']()
    return render_template('ui/kabuk.html', ekran='sivi', surum=_surum(),
                           form_semasi=sivi_form_semasi(html))


def _hacim_ve_yogunluk(parca, tur, sonuc):
    """Parçanın hacmi (plan geometrisi), yoğunluğu ve malzeme kaydının adı.

    Yoğunluk ``assembly_mass.part_density``ten gelir: indirilen parça
    listesinin ve README'nin kullandığı işlev. Ayrı tablodan okununca aynı
    motorun kütlesi ekranda ve pakette ayrı çıkıyordu (V310/A36). Yoğunluğu
    bilinmeyen parçada ``None`` kalır; istemci o parçanın kütlesini yazmaz.
    """
    from hrma.data.materials_db import get_material_safe
    from hrma.export.assembly_mass import part_density
    from hrma.export.motor_assembly import part_volume_mm3
    ek = {'volume_mm3': None, 'density_kg_m3': None, 'material_name': None}
    if (parca.get('geometry') or {}).get('profile_rz_mm'):
        ek['volume_mm3'] = part_volume_mm3(parca)
    ek['density_kg_m3'] = part_density(parca, tur, sonuc)[0]
    anahtar = (parca.get('material') or {}).get('key')
    if anahtar:
        try:
            kayit, _ = get_material_safe(anahtar)
        except KeyError:
            return ek
        ek['material_name'] = kayit.get('name')
    return ek


@ui_routes.route('/api/ui/cad-plan', methods=['POST'])
def api_ui_cad_plan():
    """``{'motor_type', 'results'}`` -> ``build_plan`` parça planı.

    ``results`` ``/calculate_*`` yanıtının kendisidir. Uç hesap yapmaz ve
    dosya yazmaz; planın çizemediği parçalar gerekçesiyle ``not_modelled``
    içinde döner.
    """
    from hrma.export.motor_assembly import AssemblyPlanError, build_plan
    govde = request.get_json(silent=True)
    hata = json_object_error(govde)
    if hata is not None:
        return jsonify(hata[0]), hata[1]
    sonuc = govde.get('results')
    if not isinstance(sonuc, dict):
        return jsonify({
            'status': 'error', 'error': 'missing_fields',
            'missing_fields': ['results'],
            'message': ('The CAD plan needs the calculation response object '
                        'in "results". No plan was built.')}), 422
    try:
        plan = build_plan(sonuc, govde.get('motor_type'))
    except AssemblyPlanError as e:
        return jsonify({'status': 'error', 'error': 'cad_plan_rejected',
                        'message': str(e)}), 422
    for parca in plan['parts']:
        parca.update(_hacim_ve_yogunluk(parca, plan['motor_type'],
                                        sonuc.get('motor') or sonuc))
    # CAD v2 planı birimleri sözlük olarak yayımlar ('units'); istemciler uzunluk
    # birimini 'unit' adıyla okur (CAD v2 öncesi sözleşme), ikisi de döner.
    return jsonify(dict({k: plan[k] for k in (
        'schema', 'motor_type', 'units', 'axis', 'status', 'parts',
        'not_modelled', 'plan_signature')}, unit=plan['units']['length']))

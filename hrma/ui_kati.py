"""Yeni arayüzün katı motor sayfası (Flask Blueprint).

Rota:
  GET /yeni/kati  -> katı motor çalışma alanı

Eski ``/solid`` sayfası değişmez. Hesap, katalog, Monte Carlo ve CAD planı
mevcut uçlardan gelir (``/calculate_solid``, ``/api/propellants``,
``/api/materials``, ``/api/burn-rate/resolve``, ``/api/solid-monte-carlo``,
``/api/ui/cad-plan``); burada hesap yapılmaz.

TEK KAYNAK — FORM ALANLARI. Alan adı, birim, aralık, adım, varsayılan,
seçenek, ipucu ve çeviri anahtarı ``/solid`` sayfasının ÜRETİLMİŞ HTML'inden
okunur (``kati_form_semasi``). Eski sayfada bir aralık değişirse yeni sayfa
aynı anda değişir. Alanın hangi başlık altında duracağı görünüş kararıdır ve
istemcidedir (``static/ui/js/kati/form.js``); orada yeri olmayan alan
gizlenmez, "Diğer" başlığına düşer.
"""

import json
from html.parser import HTMLParser

from flask import Blueprint, current_app, render_template

ui_kati = Blueprint('ui_kati', __name__)

#: Form bu öğeden önce biter (``solid.html`` sonuç kabı).
_SONUC_KABI = 'results'

#: Sonuç kabının içinde duran ama kullanıcı girdisi olan alan (Monte Carlo
#: örnek sayısı; bandı ve varsayılanı sunucu yazar).
_SONUCTAKI_ALANLAR = ('mc_n_samples',)

#: Hesaba girmeyen katalog süzgeçleri: yalnız katalog penceresinde kullanılır.
_KATALOG_ALANLARI = ('propellant_family_filter', 'material_catalog_target')

#: Sunucu kayıtlarını taşıyan gizli düğümler -> şemadaki ad.
_KAYITLAR = {'solidPropellantRegistry': 'barut',
             'solidMaterialRegistry': 'malzeme'}

#: Kapanış etiketi olmayan HTML öğeleri.
_BOS_OGELER = frozenset((
    'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
    'meta', 'source', 'track', 'wbr'))

#: Girdi öğesinden aynen taşınan nitelikler.
_NITELIKLER = ('type', 'value', 'min', 'max', 'step', 'placeholder',
               'data-i18n-placeholder', 'readonly', 'checked',
               'autocomplete', 'data-butce-s')


class _FormOkuyucu(HTMLParser):
    """``/solid`` formunu alan kayıtlarına çevirir.

    Alanın kabı ``.form-group`` ya da (inhibitör kutularında) ``label``dır.
    Bir kapta iki denetim olabilir: değer kaynağı seçicisi ve değerin kutusu.
    İkisi ayrı kayıt olur; seçicinin kaydındaki ``es`` kutunun adıdır.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.alanlar = []
        self.kayitlar = {}
        self.sonucta = False
        self._yigin = []         # açık öğeler: (etiket, bölüm kutusu kimliği)
        self._kap = None         # açık alan kabı
        self._kap_derinligi = 0
        self._secici = None      # açık <select> kaydı
        self._metin = None       # (hedef sözlük, kapanış derinliği)

    def handle_starttag(self, tag, attrs):
        a = {k: ('' if v is None else v) for k, v in attrs}
        siniflar = a.get('class', '').split()
        kimlik = a.get('id')
        if kimlik == _SONUC_KABI:
            self.sonucta = True
        if kimlik in _KAYITLAR:
            self.kayitlar[_KAYITLAR[kimlik]] = json.loads(a['data-registry'])
        if tag not in _BOS_OGELER:
            self._yigin.append(
                (tag, kimlik if 'config-section' in siniflar else None))
        if self._kap is None and (
                (tag == 'div' and 'form-group' in siniflar)
                or tag == 'label'):
            self._kap = {'etiket': None, 'birim': None, 'ipucu': None,
                         'denetimler': []}
            self._kap_derinligi = len(self._yigin)
        if tag in ('input', 'select') and kimlik:
            self._denetim(tag, kimlik, a)
        elif tag == 'option' and self._secici is not None:
            s = {'value': a.get('value', ''), 'selected': 'selected' in a}
            self._secici['secenekler'].append(s)
            self._metin_ac(s, 'metin', a)
        elif tag == 'span' and self._kap is not None \
                and any(t == 'label' for t, _ in self._yigin):
            if 'unit' in siniflar:
                self._metin_ac(self._kap, 'birim', a)
            elif 'tooltip-text' in siniflar:
                self._metin_ac(self._kap, 'ipucu', a)
            elif self._kap['etiket'] is None and 'data-i18n' in a:
                self._metin_ac(self._kap, 'etiket', a)

    def _denetim(self, tag, kimlik, a):
        if a.get('type') == 'file' or kimlik == 'langSelect':
            return
        if self.sonucta and kimlik not in _SONUCTAKI_ALANLAR:
            return
        kutu = next((k for _, k in reversed(self._yigin) if k), None)
        d = {'alan': kimlik, 'oge': tag, 'kutu': kutu,
             'nitelik': {k: a[k] for k in _NITELIKLER if k in a}}
        if tag == 'select':
            d['secenekler'] = []
            self._secici = d
        kap = self._kap
        if kap is None:          # katalog süzgeçleri kap dışında durur
            d.update(etiket=None, birim=None, ipucu=None)
        else:
            if kap['denetimler']:
                kap['denetimler'][0]['es'] = kimlik
            kap['denetimler'].append(d)
        self.alanlar.append(d)

    def _metin_ac(self, hedef, ad, nitelikler):
        hedef[ad] = {'anahtar': nitelikler.get('data-i18n'), 'metin': ''}
        self._metin = (hedef[ad], len(self._yigin))

    def handle_data(self, data):
        if self._metin is not None:
            self._metin[0]['metin'] += data

    def handle_endtag(self, tag):
        if tag in _BOS_OGELER or tag not in (t for t, _ in self._yigin):
            return
        while self._yigin:
            if self._metin is not None and len(self._yigin) <= self._metin[1]:
                self._metin[0]['metin'] = ' '.join(
                    self._metin[0]['metin'].split())
                self._metin = None
            if self._kap is not None \
                    and len(self._yigin) <= self._kap_derinligi:
                kap, self._kap = self._kap, None
                for d in kap['denetimler']:
                    for k in ('etiket', 'birim', 'ipucu'):
                        d[k] = kap[k]
            kapanan = self._yigin.pop()[0]
            if kapanan == 'select':
                self._secici = None
            if kapanan == tag:
                break


def kati_form_semasi(html):
    """``/solid`` HTML'inden form şeması.

    Dönüş: ``{'alanlar', 'katalog', 'monte_carlo', 'kayit'}``. ``katalog``
    hesaba girmeyen katalog süzgeçleri, ``monte_carlo`` örnek sayısı alanıdır. Alan ya da sunucu kaydı bulunamazsa
    ``RuntimeError``: eski sayfanın yapısı değişmişse yeni sayfa eksik form
    göstermez.
    """
    o = _FormOkuyucu()
    o.feed(html)
    o.close()
    eksik = [k for k in _KAYITLAR.values() if k not in o.kayitlar]
    adlar = {d['alan'] for d in o.alanlar}
    eksik += [k for k in _KATALOG_ALANLARI + _SONUCTAKI_ALANLAR
              if k not in adlar]
    if not o.alanlar or eksik:
        raise RuntimeError('solid form markup could not be read: %d fields, '
                           'missing: %s' % (len(o.alanlar),
                                            ', '.join(eksik) or 'none'))
    ayri = {d['alan']: d for d in o.alanlar
            if d['alan'] in _KATALOG_ALANLARI + _SONUCTAKI_ALANLAR}
    return {
        'alanlar': [d for d in o.alanlar if d['alan'] not in ayri],
        'katalog': {k: ayri[k] for k in _KATALOG_ALANLARI},
        'monte_carlo': ayri['mc_n_samples'],
        'kayit': o.kayitlar,
    }


@ui_kati.route('/yeni/kati')
def yeni_kati():
    from hrma import __version__
    html = current_app.view_functions['solid']()
    return render_template('ui/kati.html', surum=__version__,
                           form_semasi=kati_form_semasi(html))

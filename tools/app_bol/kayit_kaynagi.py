"""Uç kaydı ve ``hrma.app`` yama köprüsü.

``UcKaydi``
    Uç modülündeki ``app`` adı. ``@app.route(...)`` kuralı toplar; uygulama
    açılırken ``uclari_bagla`` hepsini Flask'a ``app.add_url_rule`` ile
    verir. Flask Blueprint'i DEĞİLDİR: Blueprint uç adına ``<ad>.`` öneki
    ekler, ürün kapıları ise uç ADINA bakar (``_NON_JSON_BODY_ENDPOINTS``,
    ``origin_gate.SIDE_EFFECT_GET_ENDPOINTS``); önek köken kapısını sessizce
    açardı. İstek içindeki ``app.config``, ``app.logger`` gibi erişimler asıl
    uygulamaya gider.

``UygulamaModulu``
    ``hrma.app``'in modül sınıfı. Uç modülleri paylaşılan adları kendi ad
    alanına ithal eder; ``setattr(hrma.app, 'X', ...)`` yalnız ``hrma.app``'i
    değiştirseydi taşınan kod eski nesneyi kullanmaya devam ederdi. Bu sınıf
    atamayı X'i taşıyan bütün uç modüllerine yansıtır.
"""
from __future__ import annotations

import os
import sys
import types

#: Taşınan koddaki ``__file__`` / ``__name__`` hâlâ uygulama dosyasını gösterir.
APP_MODUL_ADI = 'hrma.app'
APP_DOSYASI = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app.py')


class UcKaydi:
    """Bir uç modülünün rota kaydı ve Flask uygulamasına vekili."""

    def __init__(self, ad: str):
        self._ad = ad
        self._bekleyen = []
        self._flask = None

    def route(self, kural, **secenek):
        def dekorator(islev):
            self._bekleyen.append((kural, islev, secenek))
            return islev
        return dekorator

    def kaydet(self, flask_app):
        """Toplanan kuralları ``flask_app.route`` ile aynı biçimde kaydeder."""
        self._flask = flask_app
        for kural, islev, secenek in self._bekleyen:
            secenek = dict(secenek)
            flask_app.add_url_rule(kural, secenek.pop('endpoint', None),
                                   islev, **secenek)

    def __getattr__(self, ad):
        flask_app = self.__dict__.get('_flask')
        if flask_app is None:
            raise AttributeError(
                f'hrma.uclar.{self.__dict__.get("_ad")}: app.{ad} uygulama '
                'kaydedilmeden okundu (önce hrma.app yüklenmeli)')
        return getattr(flask_app, ad)


class UygulamaModulu(types.ModuleType):
    """Özniteliğine yapılan atamayı uç modüllerine yansıtan modül sınıfı."""

    def __setattr__(self, ad, deger):
        super().__setattr__(ad, deger)
        for m in self.__dict__.get('_uc_yerleri', {}).get(ad, ()):
            m.__dict__[ad] = deger

    def __delattr__(self, ad):
        super().__delattr__(ad)
        for m in self.__dict__.get('_uc_yerleri', {}).get(ad, ()):
            m.__dict__.pop(ad, None)


def uclari_bagla(modul_adi, flask_app, moduller):
    """Uç modüllerini Flask'a kaydeder ve yama köprüsünü kurar."""
    for m in moduller:
        kayit = m.__dict__.get('app')
        if isinstance(kayit, UcKaydi):
            kayit.kaydet(flask_app)
    modul = sys.modules.get(modul_adi)
    if modul is not None:
        yerler = {}
        for m in moduller:
            for ad in m.__dict__:
                # 'app' uç modülünde kayıt nesnesidir, ``hrma.app.app`` değil.
                if ad != 'app' and not ad.startswith('__'):
                    yerler.setdefault(ad, []).append(m)
        modul.__dict__['_uc_modulleri'] = tuple(moduller)
        modul.__dict__['_uc_yerleri'] = yerler
        modul.__class__ = UygulamaModulu

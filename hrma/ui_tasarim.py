# -*- coding: utf-8 -*-
"""Yeni arayüzün tasarım uzayı sayfası (Flask Blueprint).

Rota:
  GET /yeni/tasarim  -> gereksinimden aday motorlara (tarama, adaylar, açma)

Sayfa hesap yapmaz: sınıf, itici ve bant listesi
``/api/tasarim-uzayi/secenekler``ten, arama ``/api/tasarim-uzayi`` işinden
gelir (``hrma/api_tasarim.py``). Aday, motorun kendi ekranında proje olarak
açılır; orada yeniden hesaplanır.
"""

from flask import Blueprint, render_template

ui_tasarim = Blueprint('ui_tasarim', __name__)


@ui_tasarim.route('/yeni/tasarim')
def yeni_tasarim():
    from hrma import __version__
    return render_template('ui/tasarim.html', surum=__version__)

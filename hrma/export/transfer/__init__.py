# -*- coding: utf-8 -*-
"""Mühendislik aktarım paketi (V3.5 / AKTARIM kulvarı) — ürüne BAĞLI DEĞİL.

HRMA'nın yayımladığı analiz modelini (ağ, malzeme, yük, sınır koşulu,
sonuç alanı) Abaqus/CalculiX, ANSYS MAPDL, Nastran ve ParaView'in okuduğu
dosyalara yazar. Tasarım: ``docs/tasarim/aktarim-paketi/B1_tasarim.md``.

Katmanlar:
  ``sources``   uç yanıtı → ``AxisymModel`` (yanıtı okuyan tek yer)
  ``model``     çözücüden bağımsız, kendini denetleyen model
  ``abaqus_inp`` ``mapdl_cdb`` ``nastran_bdf`` ``materials`` ``tables`` ``vtu``
                yazıcılar (yalnız modeli görür)
  ``readback``  üretilen dosyayı geri sayan denetçi (yazıcı kodunu kullanmaz)
  ``manifest`` ``readme`` ``package``  manifest, OKU_BENI ve ZIP
"""

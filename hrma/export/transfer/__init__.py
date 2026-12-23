# -*- coding: utf-8 -*-
"""Mühendislik aktarım paketi: Abaqus/CalculiX, ANSYS, Nastran, ParaView.

HRMA'nın yayımladığı analiz modelini (ağ, malzeme, yük, sınır koşulu,
sonuç alanı) Abaqus/CalculiX, ANSYS MAPDL, Nastran ve ParaView'in okuduğu
dosyalara yazar. Uçları ``hrma/api_aktarim.py``dir. Tasarım: ``docs/tasarim/aktarim-paketi/B1_tasarim.md``.

Katmanlar:
  ``sources``   uç yanıtı → ``AxisymModel`` (yanıtı okuyan tek yer)
  ``model``     çözücüden bağımsız, kendini denetleyen model
  ``abaqus_inp`` ``mapdl_cdb`` ``nastran_bdf`` ``materials`` ``tables`` ``vtu``
                yazıcılar (yalnız modeli görür)
  ``readback``  üretilen dosyayı geri sayan denetçi (yazıcı kodunu kullanmaz)
  ``solid_model`` ``solid_deck`` ``solid_package``  bitmiş 3B gerilme işinin
                modeli: yeniden kurma, desteler, pakete yazma
  ``solid_units`` m-N-Pa ya da mm-N-MPa takımı
  ``manifest`` ``readme`` ``package``  manifest, OKU_BENI ve ZIP
"""

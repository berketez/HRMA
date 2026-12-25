# hrma/chemistry — yanma kimyası mekanizma verisi ve okuyucusu.
"""Yanma kimyası verisi (JSON) ve C++ çekirdeğine aktarımı.

* ``data/*.json``: mekanizmalar (öğeler, türler, ısıl ve taşınım verisi,
  tepkimeler; her satırda kaynak anahtarı, dosyada lisans).
* ``reader``: JSON'u doğrular, SI'ye çevirir ve yerel (C++) kimya çekirdeğinin
  ``chem.Chemistry`` kurucusunun beklediği sözlüğü üretir.

Kullanan: yanmalı akış koşusu (uç: ``/api/combustion-jobs``).
Çözücü: ``native/cfd/src/chem_*.hpp``.
"""
from .reader import (MechanismFileError, available_mechanisms, load_mechanism,
                     native_mechanism)

__all__ = ['MechanismFileError', 'available_mechanisms', 'load_mechanism', 'native_mechanism']

"""Tasarım uzayı katmanı: görevden motora (3.1.0 parçası, izole kulvar).

HRMA'nın motor sınıfları tek nokta çözer: kullanıcı motoru tarif eder. Bu
katman ters yönde çalışır: gereksinim kümesi verilir, aynı gereksinimi
karşılayan farklı mimariler gerçek motor sınıflarıyla hesaplanır, kısıtları
motorun KENDİ hükümlerinden okunur ve uygun adayların Pareto kümesi döner.

Yeni fizik modeli yoktur. "En iyi tasarım" ilanı yoktur: ağırlık verilmezse
sıralama üretilmez. Zarf dışı ya da değerlendirilmemiş aday puanlanmaz;
nedeni listelenir.
"""

from .requirements import (Mission, RequirementRejected, RequirementSet,
                           parse_requirements)
from .explorer import explore

__all__ = ['Mission', 'RequirementRejected', 'RequirementSet',
           'parse_requirements', 'explore']

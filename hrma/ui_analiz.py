"""Yeni arayüzün analiz sayfası (Flask Blueprint).

Rota:
  GET /yeni/analiz  -> seçili motorun analizleri (CFD alanı, 2B FEA yapısal ve
                       ısıl, çalkantı, belirsizlik, parametrik tarama)

Sayfa hesap yapmaz. CFD ve FEA eski sayfanın gövdeleriyle, ama arka plan işi
olarak koşar (``hrma/api_akis.py``: aynı uç, aynı yanıt); öbürleri eski
uçlarına gider: ``/api/analysis/wall-profile``,
``/api/slosh-analysis``, ``/api/uncertainty-analysis``,
``/parametric-analysis``.

TEK KAYNAK — İSTEK GÖVDESİ VE SAYI OKUMA. Gövdeler ve görünüm modelleri eski
panellerin saf işlevlerinden gelir (``CfdPanel.spec``, ``FeaPanel``,
``ThermalFeaPanel``, ``HRMACalkanti``, ``UncertaintyPanel``); burada ikinci
kopyaları yazılmaz. Motorun formu ve hesabı kendi ekranınındır
(``static/ui/js/analiz/kaynak.js``).

3B sahne: motorun katıları CAD planındandır. ``POST /api/ui/analiz/motor-plani``
``build_plan`` planını ``static/ui/js/motor.js``in okuduğu biçime çevirir
(:func:`polygon_parts`); hesap yapmaz, dosya yazmaz.
"""

from flask import Blueprint, jsonify, render_template, request

ui_analiz = Blueprint('ui_analiz', __name__)

#: Ekranın döndürerek katı kurabildiği geometri türleri.
_REVOLVED = ('revolve', 'revolve_curve')


def polygon_parts(parts):
    """Dönel parçaları kapalı çokgen profile indirger.

    Plan v2 nozul konturunu eğri parçalarıyla (``revolve_curve``) ve parça
    başına bir kenar etiketiyle verir; çizim çokgenin KENARI başına etiket
    ister. Noktalar planın kendi ``profile_rz_mm``idir, yeni nokta üretilmez.
    """
    out = []
    for part in parts:
        geometry = part.get('geometry') or {}
        profile = geometry.get('profile_rz_mm')
        if geometry.get('kind') not in _REVOLVED or not profile:
            continue
        tags = geometry.get('edge_tags') or []
        segments = geometry.get('segments')
        if segments and len(tags) == len(segments):
            tags = [tag for segment, tag in zip(segments, tags)
                    for _ in range(len(segment['points']) - 1)]
        tags = (list(tags) + [[]] * len(profile))[:len(profile)]
        out.append({
            'id': part.get('id'), 'name': part['name'],
            'role': part.get('role'), 'material': part.get('material'),
            'geometry': {'kind': 'revolve', 'profile_rz_mm': profile,
                         'edge_tags': tags, 'holes': geometry.get('holes')}})
    return out


def _surum():
    from hrma import __version__
    return __version__


@ui_analiz.route('/yeni/analiz')
def yeni_analiz():
    return render_template('ui/analiz.html', surum=_surum())


@ui_analiz.route('/api/ui/analiz/motor-plani', methods=['POST'])
def motor_plani():
    """``{'motor_type', 'results'}`` -> 3B sahnenin parçaları."""
    from hrma.export.motor_assembly import AssemblyPlanError, build_plan
    body = request.get_json(silent=True)
    results = body.get('results') if isinstance(body, dict) else None
    if not isinstance(results, dict):
        return jsonify({'status': 'error', 'error': 'missing_fields',
                        'missing_fields': ['results'],
                        'message': ('The 3D motor needs the calculation '
                                    'response object in "results".')}), 422
    try:
        plan = build_plan(results, body.get('motor_type'))
    except AssemblyPlanError as exc:
        return jsonify({'status': 'error', 'error': 'cad_plan_rejected',
                        'message': str(exc)}), 422
    return jsonify({'schema': plan['schema'], 'status': plan['status'],
                    'motor_type': plan['motor_type'],
                    'parts': polygon_parts(plan['parts']),
                    'not_modelled': plan['not_modelled'],
                    'plan_signature': plan['plan_signature']})

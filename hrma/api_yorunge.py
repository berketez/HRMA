# -*- coding: utf-8 -*-
"""Üst kademe ve yörüngeye giriş ucu (Flask Blueprint): POST /api/orbit-insertion.

İstek ve yanıt alanları ``hrma/analysis/orbit_insertion.py``dadır; burada sayı
üretilmez. Reddedilen istek 422 döner:
``{status:'error', error, message, invalid_fields:[{field, reason, minimum, maximum}]}``.
"""
from flask import Blueprint, current_app, jsonify, request

api_yorunge = Blueprint('api_yorunge', __name__)


def _refusal(code, message, fields=(), **extra):
    return jsonify({'status': 'error', 'error': code, 'message': message,
                    'invalid_fields': list(fields), **extra}), 422


@api_yorunge.route('/api/orbit-insertion', methods=['POST'])
def orbit_insertion():
    from hrma.analysis.orbit_insertion import OrbitInputError, solve
    try:
        return jsonify(solve(request.get_json(silent=True)))
    except OrbitInputError as exc:
        return _refusal(exc.code, exc.message, exc.fields, **exc.extra)
    except Exception:  # noqa: BLE001 — sayı üretilemedi: adıyla reddedilir, iz günlükte
        current_app.logger.exception('orbit-insertion')
        return _refusal('orbit_not_solved',
                        'The orbit calculation did not finish for these inputs.')

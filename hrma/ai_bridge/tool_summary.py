"""Araç sonucundan sohbet satırı özeti ("hibrit motor hesaplandı: Isp …").

Sayı ÜRETMEZ: yalnız HRMA'nın döndürdüğü alanları adıyla taşır. Alan yoksa
özet o alanı içermez.
"""
from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Tuple

from hrma.ai_bridge import limits
from hrma.ai_bridge.textsafe import clean_text
from hrma.constants import MOTOR_TYPES

#: ``design_summary.performance`` alanları (hibrit / katı / sıvı motorlar).
_METRICS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ('isp', 's', ('specific_impulse_s', 'isp_sl_s')),
    ('thrust', 'N', ('thrust_N', 'average_thrust_N', 'thrust_sl_N')),
    ('burn_time', 's', ('burn_time_s',)),
)


def structured_from_text(content: Any) -> Dict[str, Any]:
    """MCP metin bloğundan yapılandırılmış sonuç: "özet satırı\\n{json}"."""
    if isinstance(content, list):
        content = '\n'.join(b.get('text', '') for b in content
                            if isinstance(b, dict) and b.get('type') == 'text'
                            and isinstance(b.get('text'), str))
    if not isinstance(content, str):
        return {}
    start = content.find('\n{')
    body = content if content.startswith('{') else content[start + 1:] if start >= 0 else ''
    try:
        doc = json.loads(body) if body else {}
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def summarize(tool: str, data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    out: Dict[str, Any] = {}
    if data.get('motor_type') in MOTOR_TYPES:
        out['motor_type'] = data['motor_type']
    if tool == 'hrma_calculate_motor':
        summary = data.get('summary')
        design = summary.get('design_summary') if isinstance(summary, dict) else None
        perf = design.get('performance') if isinstance(design, dict) else None
        metrics: List[Dict[str, Any]] = []
        for key, unit, fields in _METRICS:
            for name in fields:
                value = perf.get(name) if isinstance(perf, dict) else None
                if isinstance(value, (int, float)) and not isinstance(value, bool) \
                        and math.isfinite(value):
                    metrics.append({'key': key, 'field': name,
                                    'value': float(value), 'unit': unit})
                    break
        if metrics:
            out['metrics'] = metrics
    if tool == 'hrma_list_projects' and isinstance(data.get('count'), int):
        out['count'] = data['count']
    for name in ('name', 'section', 'relative_to_projects_dir'):
        if isinstance(data.get(name), str):
            out[name] = clean_text(data[name], 200)
    return out


def error_detail(data: Any, fallback: Any = '') -> str:
    if isinstance(data, dict) and isinstance(data.get('message'), str):
        return clean_text(data['message'], limits.MAX_DETAIL_CHARS)
    return clean_text(fallback, limits.MAX_DETAIL_CHARS) if fallback else ''

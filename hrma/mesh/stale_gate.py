"""Bayatlık kapısı: türev hesap hâlâ EKRANDAKİ motorun mu (HTTP 409).

TEK TANIM (kart F5 kalem 1). 3B gerilme, titreşim, ağ ve sonraki 3B uçlar bunu
çağırır; kendi "bayat mı" kuralını yazmaz.

NEDEN. Gerilme hesabı motorun yanıtından kurulur ve dakikalar sürebilir.
Kullanıcı bu sırada girdiyi değiştirirse ya da programı güncellerse eski sonuç
yeni motorun yanında durur. Kapı iki yerde sorulur:

* iş başlarken: gelen motor yanıtı bu programın bugünkü hesabı mı
  (:func:`check_motor`), ekrandaki 3B model aynı CAD planından mı
  (:func:`check_plan`);
* kayıtlı sonuç açılırken: sonuç bu motordan mı türemiş (:func:`check_result`;
  karşılaştırma ``result_identity.check_binding``indir, burada ikinci kopyası
  yoktur).

Boş liste = güncel. Dolu liste :func:`refusal` ile 409 gövdesine çevrilir;
ekran ``error`` ve ``problems[].code`` alanlarını okur, cümleyi kendi dilinde
kurar. ``message`` İngilizcedir (günlük ve API istemcisi için).
"""

from hrma.utils import result_identity

__all__ = ['HTTP_STATUS', 'STALE_CODES', 'check_motor', 'check_plan',
           'check_result', 'refusal']

#: Bütün bayatlık retleri bu kodla döner.
HTTP_STATUS = 409

#: Kapının verebildiği nedenler (ekran sözlüğü bu listeyle denetlenir).
STALE_CODES = (
    'motor_without_identity', 'motor_kind_mismatch', 'stale_model',
    'stale_plan', 'stale_inputs', 'source_kind_mismatch',
    'derived_without_identity', 'derived_without_source')


def _problem(code, message, **values):
    return dict(code=code, message=message, **values)


def check_motor(results, motor_type=None):
    """Motor yanıtı bugünkü programın hesabı mı.

    Yanıtın geçerli kimliği yoksa (3.1.0 öncesi hesap ya da elle değişmiş blok)
    ya da kimlikteki sürüm, model kodu ya da paketler bugünkünden farklıysa
    yanıt bayattır: motor yeniden hesaplanmalıdır."""
    identity = result_identity.identity_of(results)
    if identity is None:
        return [_problem('motor_without_identity',
                         'the motor result has no valid identity block '
                         '(older or altered result): recalculate the motor')]
    problems = []
    if motor_type is not None and identity.get('kind') != motor_type:
        problems.append(_problem(
            'motor_kind_mismatch',
            f"the result is a {identity.get('kind')} motor, the request says "
            f'{motor_type}', expected=motor_type, found=identity.get('kind')))
    model = identity.get('model') or {}
    now = {'app_version': result_identity._app_version(),
           'code': result_identity.code_fingerprint(),
           'packages': result_identity.package_versions(
               tuple(model.get('packages') or ())
               or result_identity.MODEL_PACKAGES)}
    changed = [k for k in now if model.get(k) != now[k]]
    if changed:
        problems.append(_problem(
            'stale_model', 'the motor was calculated with another program '
            'version or model code (' + ', '.join(changed) + '): recalculate '
            'the motor', changed=changed))
    return problems


def check_plan(claimed, current):
    """Ekrandaki CAD planının imzası bugünkü planınki mi (``None``: iddia yok)."""
    if claimed is None or claimed == current:
        return []
    return [_problem('stale_plan', 'the 3D model on screen was drawn from '
                     'another CAD plan: reload the motor',
                     expected=current, found=str(claimed)[:64])]


def check_result(derived, motor):
    """Türev sonuç bu motora mı ait (``result_identity.check_binding``)."""
    return result_identity.check_binding(derived, motor)


def refusal(problems):
    """``(gövde, 409)``; ``problems`` boşsa çağrılmaz."""
    if not problems:
        raise ValueError('refusal() needs at least one problem')
    return {'status': 'error', 'error': 'stale_result',
            'code': problems[0]['code'], 'problems': problems,
            'message': '; '.join(p['message'] for p in problems)}, HTTP_STATUS

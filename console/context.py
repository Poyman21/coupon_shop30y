from console.perms import ROLE_LABELS, can_adjust_targets, role_of


def console_context(request):
    if not hasattr(request, "user") or request.path.startswith(("/admin/", "/static/")):
        return {}
    r = role_of(request.user)
    return {"role": r, "role_label": ROLE_LABELS.get(r, ""), "can_adjust": can_adjust_targets(request.user)}

ROLES_REPORTES = ('Analista Cambiario', 'Administrador')


def puede_ver_reportes(usuario):
    if not usuario.is_authenticated:
        return False
    perfil = getattr(usuario, 'profile', None)
    return (
        usuario.is_superuser
        or getattr(perfil, 'role', None) in ROLES_REPORTES
        or usuario.groups.filter(name__in=ROLES_REPORTES).exists()
    )

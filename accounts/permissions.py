"""Sunucu tarafı rol denetimi için ortak yardımcılar."""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


COORDINATOR = "coordinator"
STUDENT = "student"
CHAIR = "chair"


def role_required(*roles):
    """
    Görünüme yalnızca giriş yapmış ve verilen rollerden birine sahip
    kullanıcıların erişmesini sağlar. Diğerleri 403 "Erişim yok" alır.
    """

    def decorator(view_func):
        @login_required(login_url="/giris/")
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if getattr(request.user, "role", None) not in roles:
                raise PermissionDenied

            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator

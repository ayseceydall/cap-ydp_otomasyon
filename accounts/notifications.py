"""
E-posta bildirimi. EMAIL_HOST ortam değişkeni tanımlıysa gönderilir;
tanımlı değilse sessizce atlanır (uygulama içi okunmamış sayacı her
durumda çalışır). Bildirimde hassas içerik yer almaz, yalnızca sisteme
girilmesi istenir.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail


logger = logging.getLogger(__name__)


def notify(user, subject, body):
    if not getattr(settings, "EMAIL_HOST", "") or not user.email:
        return False

    try:
        send_mail(
            subject=f"[ÇAP/YDP Takip] {subject}",
            message=(
                f"Merhaba {user.get_full_name() or user.username},\n\n"
                f"{body}\n\n"
                "Ayrıntılar için sisteme giriş yapın.\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
        return True
    except Exception:  # Bildirim hatası işlemi durdurmamalı.
        logger.exception("Bildirim e-postası gönderilemedi: user_id=%s", user.pk)
        return False

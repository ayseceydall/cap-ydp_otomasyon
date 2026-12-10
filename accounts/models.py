from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):

    class Role(models.TextChoices):
        COORDINATOR = "coordinator", "Koordinatör"
        STUDENT = "student", "Öğrenci"
        CHAIR = "chair", "Bölüm Başkanı"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.STUDENT,
        verbose_name="Kullanıcı rolü",
    )

    must_change_password = models.BooleanField(
        default=False,
        verbose_name="İlk girişte parola değiştirmeli",
        help_text=(
            "Koordinatörün verdiği geçici parolayla giren kullanıcı, "
            "sistemi kullanmadan önce kendi parolasını belirler."
        ),
    )

    def __str__(self):
        return f"{self.username} - {self.get_role_display()}"


class LoginAttempt(models.Model):
    """
    Giriş denemeleri. Kısa sürede çok sayıda hatalı deneme yapılan
    kullanıcı adı veya IP adresi geçici olarak kilitlenir.
    Parola hiçbir zaman saklanmaz.
    """

    username = models.CharField(
        max_length=150,
        db_index=True,
        verbose_name="Denenen kullanıcı adı",
    )

    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="IP adresi",
    )

    successful = models.BooleanField(
        default=False,
        verbose_name="Başarılı mı?",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
        verbose_name="Deneme zamanı",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Giriş denemesi"
        verbose_name_plural = "Giriş denemeleri"

    def __str__(self):
        result = "başarılı" if self.successful else "hatalı"
        return f"{self.username} - {result} - {self.created_at:%d.%m.%Y %H:%M}"

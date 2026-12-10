from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserCreationForm

from .models import LoginAttempt, User


class CustomUserCreationForm(UserCreationForm):

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "role")


@admin.register(User)
class CustomUserAdmin(BaseUserAdmin):

    add_form = CustomUserCreationForm

    # Mevcut kullanıcıyı düzenlerken gösterilecek alanlar
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Rol Bilgisi", {"fields": ("role",)}),
    )

    # Yeni kullanıcı oluştururken gösterilecek alanlar.
    # usable_password alanını bilerek kullanmıyoruz.
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "username",
                    "email",
                    "role",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "role",
        "is_staff",
        "is_active",
    )

    list_filter = (
        "role",
        "is_staff",
        "is_active",
    )
    # Kullanıcılar silinmez; ayrılan kullanıcı "aktif" işareti
    # kaldırılarak pasifleştirilir.
    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
    list_display = ("username", "ip_address", "successful", "created_at")
    list_filter = ("successful",)
    search_fields = ("username", "ip_address")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# Yönetim panelinde toplu silme işlemi hiçbir modelde sunulmaz.
admin.site.disable_action("delete_selected")
admin.site.site_header = "ÇAP/YDP Takip Sistemi Yönetimi"
admin.site.site_title = "ÇAP/YDP Takip Sistemi"
admin.site.index_title = "Yönetim"

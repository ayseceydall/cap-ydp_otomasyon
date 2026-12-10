from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.urls import reverse
from django.utils.decorators import method_decorator

from auditlog.services import log_action

from .security import client_ip, is_locked_out, record_attempt


User = get_user_model()


class RoleBasedLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        username = request.POST.get("username", "")
        ip_address = client_ip(request)

        if is_locked_out(username, ip_address):
            # Kilitliyken parola hiç denenmez; doğru parola da kabul
            # edilmez. Hesabın var olup olmadığı da açığa çıkmaz.
            form = self.get_form()
            return self.render_to_response(
                self.get_context_data(form=form, locked_out=True)
            )

        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        record_attempt(
            form.get_user().username,
            client_ip(self.request),
            successful=True,
        )
        return super().form_valid(form)

    def form_invalid(self, form):
        record_attempt(
            self.request.POST.get("username", ""),
            client_ip(self.request),
            successful=False,
        )
        return super().form_invalid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["lockout_minutes"] = settings.LOGIN_LOCKOUT_MINUTES
        return context

    def get_success_url(self):
        url = self.get_redirect_url()

        if url:
            return url

        role = self.request.user.role

        if role == User.Role.COORDINATOR:
            return reverse("student_list")

        if role == User.Role.STUDENT:
            return reverse("my_profile")

        if role == User.Role.CHAIR:
            return reverse("chair_dashboard")

        return reverse("login")


def home_url_for(user):
    if user.role == User.Role.COORDINATOR:
        return reverse("student_list")
    if user.role == User.Role.STUDENT:
        return reverse("my_profile")
    if user.role == User.Role.CHAIR:
        return reverse("chair_dashboard")
    return reverse("login")


class TurkishPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Şu anki parolan"
        self.fields["new_password1"].label = "Yeni parola"
        self.fields["new_password2"].label = "Yeni parola (tekrar)"
        self.fields["new_password1"].help_text = (
            "En az 10 karakter olmalı; çok yaygın, yalnızca rakamdan oluşan "
            "veya kullanıcı bilgilerine benzeyen parolalar kabul edilmez."
        )


@method_decorator(login_required, name="dispatch")
class OwnPasswordChangeView(PasswordChangeView):
    template_name = "accounts/password_change.html"
    form_class = TurkishPasswordChangeForm

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.request.user
        if user.must_change_password:
            user.must_change_password = False
            user.save(update_fields=["must_change_password"])
        log_action(
            actor=user,
            action="UPDATE",
            instance=user,
            summary="Kullanıcı parolasını değiştirdi.",
            request=self.request,
        )
        messages.success(self.request, "Parolan değiştirildi.")
        return response

    def get_success_url(self):
        return home_url_for(self.request.user)

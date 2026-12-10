from accounts.permissions import CHAIR, COORDINATOR, STUDENT, role_required
from django.contrib import messages
from django.db.models import Q
import secrets
import string

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from .forms import StudentCreateForm, StudentEditForm
from .models import StudentProfile
from auditlog.services import log_action

@role_required(COORDINATOR)
def student_list(request):

    query = request.GET.get("q", "").strip()

    students = StudentProfile.objects.select_related(
        "user"
    ).all()

    if query:
        students = students.filter(
            Q(student_no__icontains=query)
            | Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__username__icontains=query)
        )

    return render(
        request,
        "students/student_list.html",
        {
            "students": students,
            "query": query,
        },
    )


@role_required(COORDINATOR)
def student_create(request):

    if request.method == "POST":
        form = StudentCreateForm(request.POST)

        if form.is_valid():
            profile = form.save()

            log_action(
    actor=request.user,
    action="CREATE",
    instance=profile,
    summary="Yeni öğrenci kaydı oluşturuldu.",
    new_values={
        "student_no": profile.student_no,
        "program_type": profile.program_type,
        "status": profile.status,
    },
    request=request,
)

            messages.success(
                request,
                f"{profile.student_no} numaralı öğrenci oluşturuldu.",
            )

            return redirect("student_list")

    else:
        form = StudentCreateForm()

    return render(
        request,
        "students/student_form.html",
        {"form": form},
    )


@role_required(STUDENT)
def my_profile(request):

    student = get_object_or_404(
        StudentProfile.objects.select_related("user"),
        user=request.user,
    )

    latest_run = (
        student.rule_check_runs.select_related("rule_version").first()
    )

    return render(
        request,
        "students/my_profile.html",
        {"student": student, "latest_run": latest_run},
    )


@role_required(CHAIR)
def chair_dashboard(request):
    from academics.models import RuleCheckRun
    from auditlog.models import AuditLog

    students = list(
        StudentProfile.objects.select_related("user", "protocol")
    )
    latest_runs = {}

    for run in RuleCheckRun.objects.select_related("rule_version").order_by(
        "student_id", "-created_at", "-pk"
    ):
        latest_runs.setdefault(run.student_id, run)

    for student in students:
        student.latest_run = latest_runs.get(student.pk)

    return render(
        request,
        "students/chair_dashboard.html",
        {
            "students": students,
            "counts": {
                "total": len(students),
                "cap": sum(1 for s in students if s.program_type == "CAP"),
                "ydp": sum(1 for s in students if s.program_type == "YDP"),
                "active": sum(1 for s in students if s.status == "ACTIVE"),
                "warnings": sum(
                    1
                    for s in students
                    if s.latest_run
                    and s.latest_run.overall_level in ("WARNING", "CRITICAL")
                ),
            },
            "recent_logs": AuditLog.objects.select_related("actor")[:8],
        },
    )


@role_required(COORDINATOR)
def coordinator_update_gano(request, pk):
    """
    Eski GANO düzenleme adresi. GANO artık dönem bazlı ve değiştirilemez
    kayıtlarla tutulduğu için yeni forma yönlendirilir.
    """

    get_object_or_404(StudentProfile, pk=pk)
    return redirect("gpa_record_create", pk=pk)



@role_required(COORDINATOR)
def student_edit(request, pk):
    profile = get_object_or_404(
        StudentProfile.objects.select_related("user"), pk=pk
    )
    form = StudentEditForm(request.POST or None, profile=profile)

    if request.method == "POST" and form.is_valid():
        old, new = form.save()
        if new:
            log_action(
                actor=request.user,
                action="UPDATE",
                instance=profile,
                summary=f"{profile.student_no} öğrencisinin bilgileri düzeltildi.",
                old_values={k: str(v) for k, v in old.items()},
                new_values={k: str(v) for k, v in new.items()},
                reason=form.cleaned_data["change_reason"],
                request=request,
            )
            messages.success(request, "Öğrenci bilgileri güncellendi.")
        else:
            messages.info(request, "Değişiklik yapılmadı.")
        return redirect("student_overview", pk=profile.pk)

    return render(
        request,
        "academics/simple_form.html",
        {
            "form": form,
            "title": f"{profile} bilgilerini düzelt",
            "description": (
                "Değişiklikler gerekçesiyle işlem kaydına yazılır; eski "
                "değerler kaybolmaz. Ders, not ve belge kayıtları etkilenmez."
            ),
            "back_url": reverse("student_overview", args=[profile.pk]),
            "submit_label": "Kaydet",
        },
    )


def _temporary_password():
    alphabet = string.ascii_letters + string.digits
    core = "".join(secrets.choice(alphabet) for _ in range(10))
    return f"{core}-{secrets.randbelow(90) + 10}!"


@role_required(COORDINATOR)
@require_POST
def student_password_reset(request, pk):
    """Öğrenci parolasını unuttuğunda koordinatör geçici parola verir.
    Geçici parola yalnızca bir kez gösterilir ve ilk girişte
    değiştirilmesi zorunludur. Parola işlem kaydına yazılmaz."""
    profile = get_object_or_404(
        StudentProfile.objects.select_related("user"), pk=pk
    )
    password = _temporary_password()
    user = profile.user
    user.set_password(password)
    user.must_change_password = True
    user.save(update_fields=["password", "must_change_password"])
    log_action(
        actor=request.user,
        action="UPDATE",
        instance=profile,
        summary=f"{profile.student_no} öğrencisine geçici parola verildi.",
        request=request,
    )
    messages.warning(
        request,
        f"{user.username} için geçici parola: {password} "
        "Bu parola yalnızca şimdi gösterilir; öğrenciye güvenli yoldan ilet. "
        "Öğrenci ilk girişte kendi parolasını belirleyecek.",
    )
    return redirect("student_overview", pk=profile.pk)

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import CHAIR, COORDINATOR, STUDENT, role_required
from auditlog.services import log_action
from documents.models import StudentDocument
from students.models import StudentProfile

from .forms import (
    CourseAttemptCreateForm,
    GpaRecordForm,
    GradeSubmissionForm,
    RuleVersionForm,
)
from .models import (
    AcademicRuleVersion,
    CourseAttempt,
    GpaRecord,
    GradeSubmission,
    RuleCheckRun,
)
from .progress import compute_progress
from .rules import run_check


def get_current_student(request):
    if request.user.role != "student":
        raise PermissionDenied

    return get_object_or_404(
        StudentProfile,
        user=request.user,
    )


@role_required(STUDENT)
def course_attempt_list(request):
    student = get_current_student(request)

    attempts = CourseAttempt.objects.filter(
        student=student
    ).select_related(
        "course",
        "term",
        "passed_term",
    ).order_by("-created_at")

    return render(
        request,
        "academics/course_attempt_list.html",
        {"attempts": attempts},
    )


@role_required(STUDENT)
def course_attempt_create(request):
    student = get_current_student(request)

    if student.status != StudentProfile.Status.ACTIVE:
        messages.error(
            request,
            "Programdaki durumun aktif olmadığı için yeni ders talebi "
            "oluşturamazsın.",
        )
        return redirect("course_attempt_list")

    if request.method == "POST":
        form = CourseAttemptCreateForm(
            request.POST,
            student=student,
        )

        if form.is_valid():
            attempt = form.save(commit=False)

            attempt.student = student
            attempt.created_by = request.user

            # Öğrencinin gönderdiği kayıt henüz onaylı değil.
            attempt.academic_status = (
                CourseAttempt.AcademicStatus.PLANNED
            )
            attempt.approval_status = (
                CourseAttempt.ApprovalStatus.PENDING
            )

            attempt.save()

            log_action(
    actor=request.user,
    action="CREATE",
    instance=attempt,
    summary="Öğrenci ders alma talebi oluşturdu.",
    new_values={
        "course_code": attempt.course.course_code,
        "term": str(attempt.term),
        "approval_status": attempt.approval_status,
    },
    request=request,
)

            messages.success(
                request,
                "Ders kaydın koordinatörün onayına gönderildi.",
            )

            return redirect("course_attempt_list")

    else:
        form = CourseAttemptCreateForm(student=student)

    return render(
        request,
        "academics/course_attempt_form.html",
        {"form": form},
    )

@role_required(COORDINATOR)
def coordinator_course_attempts(request):

    attempts = CourseAttempt.objects.filter(
        approval_status=CourseAttempt.ApprovalStatus.PENDING
    ).select_related(
        "student",
        "student__user",
        "course",
        "term",
    ).order_by("created_at")

    return render(
        request,
        "academics/coordinator_course_attempts.html",
        {"attempts": attempts},
    )



@role_required(COORDINATOR)
@require_POST
def decide_course_attempt(request, pk):

    attempt = get_object_or_404(
        CourseAttempt,
        pk=pk,
    )

    if attempt.approval_status != CourseAttempt.ApprovalStatus.PENDING:
        messages.error(
            request,
            "Bu kayıt daha önce değerlendirilmiş.",
        )
        return redirect("coordinator_course_attempts")

    action = request.POST.get("action")

    if action == "approve":
        attempt.approval_status = (
            CourseAttempt.ApprovalStatus.APPROVED
        )
        attempt.rejection_reason = ""

    elif action == "reject":
        reason = request.POST.get("rejection_reason", "").strip()

        if not reason:
            messages.error(
                request,
                "Reddetmek için bir gerekçe yazmalısın.",
            )
            return redirect("coordinator_course_attempts")

        attempt.approval_status = (
            CourseAttempt.ApprovalStatus.REJECTED
        )
        attempt.rejection_reason = reason

    else:
        messages.error(request, "Geçersiz işlem.")
        return redirect("coordinator_course_attempts")

    attempt.reviewed_by = request.user
    attempt.reviewed_at = timezone.now()
    attempt.save()

    log_action(
        actor=request.user,
        action=(
            "APPROVE"
            if attempt.approval_status
            == CourseAttempt.ApprovalStatus.APPROVED
            else "REJECT"
        ),
        instance=attempt,
        summary=(
            "Ders alma talebi onaylandı."
            if attempt.approval_status
            == CourseAttempt.ApprovalStatus.APPROVED
            else "Ders alma talebi reddedildi."
        ),
        old_values={
            "approval_status": "PENDING",
        },
        new_values={
            "approval_status": attempt.approval_status,
        },
        reason=attempt.rejection_reason,
        request=request,
    )

    messages.success(request, "İşlem başarıyla kaydedildi.")

    return redirect("coordinator_course_attempts")


@role_required(STUDENT)
def grade_submission_list(request):
    student = get_current_student(request)

    submissions = GradeSubmission.objects.filter(
        course_attempt__student=student
    ).select_related(
        "course_attempt__course",
        "course_attempt__term",
    ).order_by("-created_at")

    return render(
        request,
        "academics/grade_submission_list.html",
        {"submissions": submissions},
    )


@role_required(STUDENT)
def grade_submission_create(request):
    student = get_current_student(request)

    eligible_attempts = CourseAttempt.objects.filter(
        student=student,
        approval_status=CourseAttempt.ApprovalStatus.APPROVED,
    ).exclude(
        grade_submissions__approval_status__in=[
            GradeSubmission.ApprovalStatus.PENDING,
            GradeSubmission.ApprovalStatus.APPROVED,
        ]
    ).select_related(
        "course",
        "term",
    ).distinct()

    if request.method == "POST":
        form = GradeSubmissionForm(
            request.POST,
            student=student,
            eligible_attempts=eligible_attempts,
        )

        if form.is_valid():
            attempt = form.cleaned_data["course_attempt"]

            # Öğrencinin ilgili döneme ait ÇAP/YDP
            # transkriptinin mevcut ve erişilebilir
            # bir dosya olması gerekir.
            transcript_documents = StudentDocument.objects.filter(
                student=student,
                document_type=(
                    StudentDocument.DocumentType.CAP_YDP_TRANSCRIPT
                ),
                academic_term=attempt.term,
                status__in=[
                    StudentDocument.Status.PENDING,
                    StudentDocument.Status.APPROVED,
                ],
            )

            transcript_exists = any(
                document.file
                and document.file.storage.exists(document.file.name)
                for document in transcript_documents
            )

            if not transcript_exists:
                form.add_error(
                    "course_attempt",
                    (
                        f"{attempt.term} dönemi için önce "
                        "ÇAP/YDP transkriptini yüklemelisin."
                    ),
                )
            else:
                submission = form.save(commit=False)

                submission.submitted_by = request.user
                submission.approval_status = (
                    GradeSubmission.ApprovalStatus.PENDING
                )

                submission.save()

                log_action(
                    actor=request.user,
                    action="CREATE",
                    instance=submission,
                    summary="Öğrenci dönem sonu notunu bildirdi.",
                    new_values={
                        "course_code": attempt.course.course_code,
                        "term": str(attempt.term),
                        "grade": str(submission.grade),
                        "approval_status": submission.approval_status,
                    },
                    request=request,
                )

                messages.success(
                    request,
                    "Notun koordinatörün onayına gönderildi.",
                )

                return redirect("grade_submission_list")

    else:
        form = GradeSubmissionForm(
            student=student,
            eligible_attempts=eligible_attempts,
        )

    return render(
        request,
        "academics/grade_submission_form.html",
        {
            "form": form,
            "has_eligible_courses": eligible_attempts.exists(),
        },
    )



@role_required(COORDINATOR)
def coordinator_grade_submissions(request):

    submissions = GradeSubmission.objects.filter(
        approval_status=GradeSubmission.ApprovalStatus.PENDING
    ).select_related(
        "course_attempt__student__user",
        "course_attempt__course",
        "course_attempt__term",
        "submitted_by",
    ).order_by("created_at")

    return render(
        request,
        "academics/coordinator_grade_submissions.html",
        {"submissions": submissions},
    )




@role_required(COORDINATOR)
@require_POST
def decide_grade_submission(request, pk):

    action = request.POST.get("action")

    if action not in ("approve", "reject"):
        messages.error(request, "Geçersiz işlem.")
        return redirect("coordinator_grade_submissions")

    reason = request.POST.get("rejection_reason", "").strip()

    if action == "reject" and not reason:
        messages.error(
            request,
            "Notu reddetmek için gerekçe yazmalısın.",
        )
        return redirect("coordinator_grade_submissions")

    result_status = ""

    if action == "approve":
        result_status = request.POST.get(
            "result_status", ""
        ).strip().upper()

        if result_status not in ("PASSED", "FAILED"):
            messages.error(
                request,
                "Notu onaylamadan önce Geçti veya Kaldı seçmelisin.",
            )
            return redirect("coordinator_grade_submissions")

    with transaction.atomic():
        submission = get_object_or_404(
            GradeSubmission.objects.select_for_update(),
            pk=pk,
        )

        if submission.approval_status != (
            GradeSubmission.ApprovalStatus.PENDING
        ):
            messages.error(
                request,
                "Bu not daha önce değerlendirilmiş.",
            )
            return redirect("coordinator_grade_submissions")

        if action == "approve":
            submission.approval_status = (
                GradeSubmission.ApprovalStatus.APPROVED
            )
            submission.rejection_reason = ""
            submission.result_status = result_status

            attempt = submission.course_attempt
            attempt.grade = submission.grade

            if result_status == "PASSED":
                attempt.academic_status = (
                    CourseAttempt.AcademicStatus.PASSED
                )
            else:
                attempt.academic_status = (
                    CourseAttempt.AcademicStatus.FAILED
                )

            attempt.save(
                update_fields=[
                    "grade",
                    "academic_status",
                    "updated_at",
                ]
            )

        else:
            submission.approval_status = (
                GradeSubmission.ApprovalStatus.REJECTED
            )
            submission.rejection_reason = reason

        submission.reviewed_by = request.user
        submission.reviewed_at = timezone.now()
        submission.save()

        log_action(
            actor=request.user,
            action=(
                "APPROVE"
                if action == "approve"
                else "REJECT"
            ),
            instance=submission,
            summary=(
                "Not bildirimi onaylandı."
                if action == "approve"
                else "Not bildirimi reddedildi."
            ),
            old_values={
                "approval_status": "PENDING",
            },
            new_values={
                "approval_status": submission.approval_status,
                "grade": str(submission.grade),
                "result_status": submission.result_status,
            },
            reason=submission.rejection_reason,
            request=request,
        )

    messages.success(
        request,
        "Not değerlendirmesi kaydedildi.",
    )
    return redirect("coordinator_grade_submissions")



@role_required(STUDENT)
def academic_progress(request):
    student = get_current_student(request)

    return render(
        request,
        "academics/academic_progress.html",
        compute_progress(student),
    )


# ---------------------------------------------------------------------------
# Yönerge kural sürümleri ve kural kontrolleri
# ---------------------------------------------------------------------------

@role_required(COORDINATOR, CHAIR)
def rule_version_list(request):
    today = timezone.localdate()
    programs = []

    for value, label in AcademicRuleVersion.ProgramType.choices:
        versions = list(
            AcademicRuleVersion.objects.filter(program_type=value)
            .select_related("created_by")
        )
        current = AcademicRuleVersion.objects.effective_for(value, today)

        programs.append({
            "code": value,
            "label": label,
            "versions": versions,
            "current": current,
        })

    return render(
        request,
        "academics/rule_version_list.html",
        {"programs": programs, "today": today},
    )


@role_required(COORDINATOR, CHAIR)
def rule_version_detail(request, pk):
    version = get_object_or_404(
        AcademicRuleVersion.objects.select_related("created_by"),
        pk=pk,
    )

    return render(
        request,
        "academics/rule_version_detail.html",
        {
            "version": version,
            "check_count": version.check_runs.count(),
        },
    )


@role_required(COORDINATOR)
def rule_version_create(request, program_type):
    if program_type not in AcademicRuleVersion.ProgramType.values:
        raise Http404("Program türü bulunamadı.")

    base_version = AcademicRuleVersion.objects.effective_for(
        program_type,
        timezone.localdate(),
    ) or (
        AcademicRuleVersion.objects.filter(program_type=program_type)
        .order_by("-effective_from", "-created_at")
        .first()
    )

    if request.method == "POST":
        form = RuleVersionForm(
            request.POST,
            program_type=program_type,
            base_version=base_version,
        )

        if form.is_valid():
            version = AcademicRuleVersion(
                program_type=program_type,
                version_code=form.cleaned_data["version_code"],
                title=form.cleaned_data["title"],
                effective_from=form.cleaned_data["effective_from"],
                notes=form.cleaned_data["notes"],
                rules=form.cleaned_data["rules"],
                created_by=request.user,
            )

            try:
                version.full_clean()
            except ValidationError as error:
                for message in error.messages:
                    form.add_error(None, message)
            else:
                version.save()

                old_rules = base_version.rules if base_version else {}
                changed = {
                    key: entry
                    for key, entry in version.rules.items()
                    if old_rules.get(key) != entry
                }

                log_action(
                    actor=request.user,
                    action="CREATE",
                    instance=version,
                    summary=(
                        f"Yeni kural sürümü oluşturuldu: "
                        f"{version.version_code}"
                    ),
                    old_values={
                        "base_version": (
                            base_version.version_code
                            if base_version
                            else None
                        ),
                        **{
                            key: old_rules.get(key)
                            for key in changed
                        },
                    },
                    new_values={
                        "effective_from": (
                            version.effective_from.isoformat()
                        ),
                        **changed,
                    },
                    reason=version.notes,
                    request=request,
                )

                messages.success(
                    request,
                    f"{version.version_code} sürümü kaydedildi. Önceki "
                    "sürümler ve geçmiş kontroller değişmeden korunur.",
                )
                return redirect("rule_version_detail", pk=version.pk)
    else:
        form = RuleVersionForm(
            program_type=program_type,
            base_version=base_version,
        )

    return render(
        request,
        "academics/rule_version_form.html",
        {
            "form": form,
            "program_label": AcademicRuleVersion.ProgramType(
                program_type
            ).label,
            "base_version": base_version,
        },
    )


@role_required(COORDINATOR, CHAIR)
def student_overview(request, pk):
    student = get_object_or_404(
        StudentProfile.objects.select_related("user"),
        pk=pk,
    )

    runs = (
        RuleCheckRun.objects.filter(student=student)
        .select_related("rule_version", "run_by")
    )
    latest_run = runs.first()

    context = {
        "student": student,
        "progress": compute_progress(student),
        "gpa_records": (
            GpaRecord.objects.filter(student=student)
            .select_related("term", "entered_by")
            .order_by("-term__academic_year", "-term__term", "-created_at")
        ),
        "runs": runs[:20],
        "latest_run": latest_run,
        "latest_results": (
            latest_run.results.all() if latest_run else []
        ),
        "current_version": AcademicRuleVersion.objects.effective_for(
            student.program_type,
            timezone.localdate(),
        ),
        "can_edit": request.user.role == COORDINATOR,
        "attempts": (
            CourseAttempt.objects.filter(student=student)
            .select_related("course", "term", "reviewed_by")
            .prefetch_related("grade_submissions")
            .order_by("-term__academic_year", "-term__term", "-created_at")
        ),
        "removed_courses": (
            student.required_courses.filter(status="REMOVED")
            .select_related("course", "removed_by")
            .order_by("-removed_at")
        ),
        "exemptions": student.exemptions.select_related(
            "exemption__exempted_course", "created_by"
        ),
        "decisions": student.decisions.select_related("decided_by"),
        "coordinator_notes": student.coordinator_notes.select_related("created_by"),
        "documents": student.documents.select_related(
            "academic_term", "uploaded_by", "reviewed_by"
        ).order_by("document_type", "-academic_term__academic_year", "-version"),
        "document_requests": student.document_requests.select_related(
            "academic_term", "requested_by"
        ),
    }

    return render(request, "academics/student_overview.html", context)


@role_required(COORDINATOR)
def gpa_record_create(request, pk):
    student = get_object_or_404(StudentProfile, pk=pk)

    if request.method == "POST":
        form = GpaRecordForm(request.POST, student=student)

        if form.is_valid():
            with transaction.atomic():
                record = form.save(commit=False)
                record.student = student
                record.entered_by = request.user
                record.save()

                old_gano = student.gano

                # Öğrenci kartındaki güncel GANO, en yeni döneme ait
                # kayıttan gelir.
                from .rules import term_sort_key

                latest = max(
                    GpaRecord.objects.filter(student=student)
                    .select_related("term"),
                    key=lambda r: (
                        term_sort_key(r.term.academic_year, r.term.term),
                        r.created_at,
                        r.pk,
                    ),
                )
                student.gano = latest.main_gpa
                student.gano_source = latest.source
                student.gano_updated_by = request.user
                student.gano_updated_at = timezone.now()
                student.save(update_fields=[
                    "gano",
                    "gano_source",
                    "gano_updated_by",
                    "gano_updated_at",
                    "updated_at",
                ])

                log_action(
                    actor=request.user,
                    action="CREATE",
                    instance=record,
                    summary=(
                        f"{student.student_no} için {record.term} "
                        "GANO kaydı girildi."
                    ),
                    old_values={
                        "gano": str(old_gano) if old_gano else None,
                    },
                    new_values={
                        "term": str(record.term),
                        "main_gpa": str(record.main_gpa),
                        "program_gpa": (
                            str(record.program_gpa)
                            if record.program_gpa is not None
                            else None
                        ),
                        "source": record.source,
                    },
                    reason=record.correction_reason,
                    request=request,
                )

            messages.success(request, "GANO kaydı eklendi.")
            return redirect("student_overview", pk=student.pk)
    else:
        form = GpaRecordForm(student=student)

    return render(
        request,
        "academics/gpa_record_form.html",
        {"form": form, "student": student},
    )


@role_required(COORDINATOR)
@require_POST
def rule_check_run(request, pk):
    student = get_object_or_404(StudentProfile, pk=pk)
    run = run_check(student, request.user, request=request)

    if run is None:
        messages.error(
            request,
            "Bu program için bugün geçerli bir kural sürümü yok. Önce "
            "Kural ayarları ekranından sürüm oluşturun.",
        )
        return redirect("student_overview", pk=student.pk)

    messages.success(
        request,
        f"Kural kontrolü {run.rule_version.version_code} sürümüyle "
        "yapıldı ve kaydedildi.",
    )
    return redirect("rule_check_detail", pk=run.pk)


@role_required(COORDINATOR, CHAIR, STUDENT)
def rule_check_detail(request, pk):
    run = get_object_or_404(
        RuleCheckRun.objects.select_related(
            "student__user",
            "rule_version",
            "run_by",
        ),
        pk=pk,
    )

    if (
        request.user.role == STUDENT
        and run.student.user_id != request.user.pk
    ):
        raise PermissionDenied

    return render(
        request,
        "academics/rule_check_detail.html",
        {"run": run, "results": run.results.all()},
    )

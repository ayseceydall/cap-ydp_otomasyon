"""
Koordinatör işlemleri. Hiçbir kayıt silinmez: çıkarma, iptal ve düzeltme
işlemleri durum değişikliği veya yeni kayıt olarak yapılır ve gerekçesiyle
işlem kaydına yazılır.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from auditlog.services import log_action

from .models import (
    AcademicTerm,
    CourseAttempt,
    GradeSubmission,
    StudentDecision,
    StudentExemption,
    StudentRequiredCourse,
)


def _current_term():
    return (
        AcademicTerm.objects.filter(is_current=True).first()
        or AcademicTerm.objects.order_by("-academic_year", "-term").first()
    )


@transaction.atomic
def apply_protocol(student, protocol, actor, reason, request=None):
    """Protokoldeki dersleri öğrencinin ders listesine ekler."""
    previous = student.protocol
    student.protocol = protocol
    student.save(update_fields=["protocol", "updated_at"])

    added = 0
    active = StudentRequiredCourse.objects.filter(
        student=student,
        status=StudentRequiredCourse.Status.ACTIVE,
    )

    for item in protocol.items.select_related("course"):
        if item.course_id and active.filter(course=item.course).exists():
            continue
        if not item.course_id and active.filter(protocol_item=item).exists():
            continue

        StudentRequiredCourse.objects.create(
            student=student,
            course=item.course,
            protocol_item=item,
            slot_label=item.slot_label,
            added_by=actor,
            added_reason=f"{protocol.code} protokolü: {reason}",
        )
        added += 1

    log_action(
        actor=actor,
        action="UPDATE",
        instance=student,
        summary=f"{student.student_no} öğrencisine {protocol.code} protokolü uygulandı.",
        old_values={"protocol": previous.code if previous else None},
        new_values={"protocol": protocol.code, "added_courses": added},
        reason=reason,
        request=request,
    )
    return added


@transaction.atomic
def add_required_course(student, course, actor, reason, request=None):
    if StudentRequiredCourse.objects.filter(
        student=student,
        course=course,
        status=StudentRequiredCourse.Status.ACTIVE,
    ).exists():
        raise ValidationError("Bu ders öğrencinin listesinde zaten var.")

    requirement = StudentRequiredCourse.objects.create(
        student=student,
        course=course,
        added_by=actor,
        added_reason=reason,
    )
    log_action(
        actor=actor,
        action="CREATE",
        instance=requirement,
        summary=f"{student.student_no} ders listesine {course.course_code} eklendi.",
        new_values={"course_code": course.course_code, "status": "ACTIVE"},
        reason=reason,
        request=request,
    )
    return requirement


@transaction.atomic
def remove_required_course(requirement, actor, reason, request=None):
    if requirement.status != StudentRequiredCourse.Status.ACTIVE:
        raise ValidationError("Bu ders zaten listeden çıkarılmış.")

    requirement.status = StudentRequiredCourse.Status.REMOVED
    requirement.removed_by = actor
    requirement.removed_at = timezone.now()
    requirement.removed_reason = reason
    requirement.save()

    log_action(
        actor=actor,
        action="CANCEL",
        instance=requirement,
        summary=(
            f"{requirement.student.student_no} ders listesinden "
            f"{requirement.display_name} çıkarıldı."
        ),
        old_values={"status": "ACTIVE"},
        new_values={"status": "REMOVED"},
        reason=reason,
        request=request,
    )


@transaction.atomic
def assign_slot(requirement, course, actor, reason, request=None):
    """Seçmeli yuvaya ders atar. Eski satır kapatılır, yenisi açılır."""
    if requirement.status != StudentRequiredCourse.Status.ACTIVE:
        raise ValidationError("Bu satır artık aktif değil.")

    if not requirement.protocol_item_id or requirement.protocol_item.course_id:
        raise ValidationError("Yalnızca seçmeli yuvalara ders atanabilir.")

    if StudentRequiredCourse.objects.filter(
        student=requirement.student,
        course=course,
        status=StudentRequiredCourse.Status.ACTIVE,
    ).exists():
        raise ValidationError("Bu ders öğrencinin listesinde zaten var.")

    old_course = requirement.course
    requirement.status = StudentRequiredCourse.Status.REMOVED
    requirement.removed_by = actor
    requirement.removed_at = timezone.now()
    requirement.removed_reason = f"Yuvaya ders atandı: {course.course_code}"
    requirement.save()

    new_requirement = StudentRequiredCourse.objects.create(
        student=requirement.student,
        course=course,
        protocol_item=requirement.protocol_item,
        slot_label=requirement.slot_label,
        added_by=actor,
        added_reason=reason,
    )

    log_action(
        actor=actor,
        action="UPDATE",
        instance=new_requirement,
        summary=(
            f"{requirement.student.student_no}: '{requirement.slot_label}' "
            f"yuvasına {course.course_code} atandı."
        ),
        old_values={"course": old_course.course_code if old_course else None},
        new_values={"course": course.course_code},
        reason=reason,
        request=request,
    )
    return new_requirement


@transaction.atomic
def apply_exemption(student, exemption, term, actor, reason, request=None):
    """Protokol dipnotundaki muafiyeti uygular."""
    if student.protocol_id != exemption.protocol_id:
        raise ValidationError("Bu dipnot öğrencinin protokolüne ait değil.")

    used = StudentExemption.objects.filter(student=student)

    if used.filter(exemption=exemption).exists():
        raise ValidationError("Bu dipnot muafiyeti zaten uygulanmış.")

    if exemption.exclusive_group and used.filter(
        exemption__exclusive_group=exemption.exclusive_group
    ).exists():
        other = used.filter(
            exemption__exclusive_group=exemption.exclusive_group
        ).first()
        raise ValidationError(
            f"Dipnot {exemption.footnote_no}, daha önce uygulanan dipnot "
            f"{other.exemption.footnote_no} ile birlikte kullanılamaz."
        )

    course = exemption.exempted_course
    active = StudentRequiredCourse.objects.filter(
        student=student,
        status=StudentRequiredCourse.Status.ACTIVE,
    )

    if not active.filter(course=course).exists():
        # Muaf sayılan ders bir seçmeli derse karşılık geliyorsa, dipnotu
        # taşıyan boş yuvaya yerleştirilir.
        slot = next(
            (
                requirement
                for requirement in active.filter(
                    course__isnull=True,
                    protocol_item__isnull=False,
                ).select_related("protocol_item")
                if exemption.footnote_no
                in requirement.protocol_item.footnote_list
            ),
            None,
        )

        if slot is None:
            raise ValidationError(
                f"{course.course_code} öğrencinin listesinde yok ve dipnot "
                f"{exemption.footnote_no} için boş seçmeli yuva bulunamadı."
            )

        assign_slot(
            slot, course, actor,
            f"Dipnot {exemption.footnote_no} muafiyeti: {reason}", request,
        )

    attempt = CourseAttempt.objects.create(
        student=student,
        course=course,
        term=term,
        passed_term=term,
        academic_status=CourseAttempt.AcademicStatus.EXEMPT,
        approval_status=CourseAttempt.ApprovalStatus.APPROVED,
        is_historical=True,
        created_by=actor,
        reviewed_by=actor,
        reviewed_at=timezone.now(),
    )
    record = StudentExemption.objects.create(
        student=student,
        exemption=exemption,
        course_attempt=attempt,
        reason=reason,
        created_by=actor,
    )
    log_action(
        actor=actor,
        action="APPROVE",
        instance=attempt,
        summary=(
            f"{student.student_no}: dipnot {exemption.footnote_no} ile "
            f"{course.course_code} muaf sayıldı "
            f"({exemption.source_course_code} {exemption.source_course_name})."
        ),
        new_values={"academic_status": "EXEMPT", "term": str(term)},
        reason=reason,
        request=request,
    )
    return record


@transaction.atomic
def create_coordinator_attempt(
    student, course, term, status, grade, actor, reason, request=None
):
    attempt = CourseAttempt.objects.create(
        student=student,
        course=course,
        term=term,
        passed_term=term if status == "PASSED" else None,
        grade=grade,
        academic_status=status,
        approval_status=CourseAttempt.ApprovalStatus.APPROVED,
        is_historical=True,
        created_by=actor,
        reviewed_by=actor,
        reviewed_at=timezone.now(),
    )
    log_action(
        actor=actor,
        action="CREATE",
        instance=attempt,
        summary=f"{student.student_no} için {course.course_code} ders kaydı koordinatörce girildi.",
        new_values={
            "term": str(term),
            "academic_status": status,
            "grade": str(grade) if grade is not None else None,
        },
        reason=reason,
        request=request,
    )
    return attempt


@transaction.atomic
def cancel_attempt(attempt, actor, reason, request=None):
    """Onay bekleyen veya onaylanmış ders kaydını gerekçeyle iptal eder."""
    if attempt.approval_status not in (
        CourseAttempt.ApprovalStatus.PENDING,
        CourseAttempt.ApprovalStatus.APPROVED,
    ):
        raise ValidationError("Bu kayıt iptal edilemez.")

    old_status = attempt.approval_status
    attempt.approval_status = CourseAttempt.ApprovalStatus.CANCELLED
    attempt.cancellation_reason = reason
    attempt.reviewed_by = actor
    attempt.reviewed_at = timezone.now()
    attempt.save()

    # Bu denemeye bağlı geçerli not kayıtları da geçersiz sayılır.
    for submission in attempt.grade_submissions.filter(
        approval_status__in=[
            GradeSubmission.ApprovalStatus.PENDING,
            GradeSubmission.ApprovalStatus.APPROVED,
        ]
    ):
        submission.approval_status = GradeSubmission.ApprovalStatus.CANCELLED
        submission.correction_reason = f"Ders kaydı iptal edildi: {reason}"
        submission.save()

    log_action(
        actor=actor,
        action="CANCEL",
        instance=attempt,
        summary=(
            f"{attempt.student.student_no} - {attempt.course.course_code} "
            f"({attempt.term}) ders kaydı iptal edildi."
        ),
        old_values={"approval_status": old_status},
        new_values={"approval_status": "CANCELLED"},
        reason=reason,
        request=request,
    )


@transaction.atomic
def correct_grade(submission, grade, result_status, actor, reason, request=None):
    """Onaylı notu düzeltir: eski kayıt 'Düzeltildi' olur, yenisi onaylanır."""
    if submission.approval_status != GradeSubmission.ApprovalStatus.APPROVED:
        raise ValidationError("Yalnızca onaylanmış notlar düzeltilebilir.")

    old_grade = submission.grade
    old_result = submission.result_status
    submission.approval_status = GradeSubmission.ApprovalStatus.SUPERSEDED
    submission.correction_reason = reason
    submission.save()

    new_submission = GradeSubmission.objects.create(
        course_attempt=submission.course_attempt,
        grade=grade,
        result_status=result_status,
        approval_status=GradeSubmission.ApprovalStatus.APPROVED,
        submitted_by=actor,
        reviewed_by=actor,
        reviewed_at=timezone.now(),
        corrects=submission,
        correction_reason=reason,
    )

    attempt = submission.course_attempt
    attempt.grade = grade
    attempt.academic_status = (
        CourseAttempt.AcademicStatus.PASSED
        if result_status == "PASSED"
        else CourseAttempt.AcademicStatus.FAILED
    )
    attempt.save(update_fields=["grade", "academic_status", "updated_at"])

    log_action(
        actor=actor,
        action="UPDATE",
        instance=new_submission,
        summary=(
            f"{attempt.student.student_no} - {attempt.course.course_code} "
            "onaylı notu düzeltildi."
        ),
        old_values={"grade": str(old_grade), "result_status": old_result},
        new_values={"grade": str(grade), "result_status": result_status},
        reason=reason,
        request=request,
    )
    return new_submission


@transaction.atomic
def create_decision(student, data, actor, request=None):
    if student.status != "ACTIVE":
        raise ValidationError(
            "Bu öğrenci için daha önce karar verilmiş; öğrenci aktif değil."
        )

    decision_type = data["decision_type"]
    new_status = StudentDecision.STATUS_BY_TYPE[decision_type]
    decision = StudentDecision.objects.create(
        student=student,
        decision_type=decision_type,
        decision_date=data["decision_date"],
        reference=data.get("reference", ""),
        reason=data["reason"],
        check_run=student.rule_check_runs.first(),
        previous_status=student.status,
        new_status=new_status,
        decided_by=actor,
    )

    old_status = student.status
    student.status = new_status
    student.save(update_fields=["status", "updated_at"])

    log_action(
        actor=actor,
        action="UPDATE",
        instance=student,
        summary=(
            f"{student.student_no} için karar: "
            f"{decision.get_decision_type_display()}"
        ),
        old_values={"status": old_status},
        new_values={
            "status": new_status,
            "decision_date": data["decision_date"].isoformat(),
            "reference": data.get("reference", ""),
        },
        reason=data["reason"],
        request=request,
    )
    return decision

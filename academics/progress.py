"""Öğrencinin protokol (zorunlu ders) ilerlemesini hesaplar."""

from .models import CourseAttempt, StudentRequiredCourse


def compute_progress(student):
    required_courses = list(
        StudentRequiredCourse.objects.filter(
            student=student,
            status=StudentRequiredCourse.Status.ACTIVE,
        )
        .select_related("course", "protocol_item")
        .order_by("protocol_item__order", "course__course_code", "pk")
    )

    approved_attempts = list(
        CourseAttempt.objects.filter(
            student=student,
            approval_status=CourseAttempt.ApprovalStatus.APPROVED,
        )
        .exclude(
            academic_status=CourseAttempt.AcademicStatus.REMOVED
        )
        .select_related("course", "term", "passed_term")
        .order_by(
        "term__academic_year",
        "created_at",
        "pk",
        )
    )

    attempts_by_course = {}

    for attempt in approved_attempts:
        attempts_by_course.setdefault(
            attempt.course_id,
            [],
        ).append(attempt)

    progress_rows = []

    for required_course in required_courses:
        course_attempts = (
            attempts_by_course.get(required_course.course_id, [])
            if required_course.course_id
            else []
        )

        completed_attempts = [
            attempt
            for attempt in course_attempts
            if attempt.academic_status in (
                CourseAttempt.AcademicStatus.PASSED,
                CourseAttempt.AcademicStatus.EXEMPT,
            )
        ]

        progress_rows.append({
        "required_course": required_course,
        "attempts": course_attempts,
        "attempt_count": len(course_attempts),
        "latest_attempt": (
                course_attempts[-1]
                if course_attempts
                else None
            ),
        "completed": bool(completed_attempts),
        "completion_attempt": (
                completed_attempts[-1]
                if completed_attempts
                else None
            ),
        })

    total_count = len(progress_rows)

    completed_count = sum(
        1 for row in progress_rows if row["completed"]
    )

    remaining_count = total_count - completed_count

    total_credit = sum(
        (
            row["required_course"].credit
            for row in progress_rows
        ),
        0,
    )

    completed_credit = sum(
        (
            row["required_course"].credit
            for row in progress_rows
            if row["completed"]
        ),
        0,
    )

    total_ects = sum(
        (
            row["required_course"].ects
            for row in progress_rows
        ),
        0,
    )

    completed_ects = sum(
        (
            row["required_course"].ects
            for row in progress_rows
            if row["completed"]
        ),
        0,
    )

    progress_percent = (
        round(completed_count / total_count * 100)
        if total_count
        else 0
    )

    return {
        "progress_rows": progress_rows,
        "total_count": total_count,
        "completed_count": completed_count,
        "remaining_count": remaining_count,
        "total_credit": total_credit,
        "completed_credit": completed_credit,
        "remaining_credit": total_credit - completed_credit,
        "total_ects": total_ects,
        "completed_ects": completed_ects,
        "remaining_ects": total_ects - completed_ects,
        "progress_percent": progress_percent,
    }

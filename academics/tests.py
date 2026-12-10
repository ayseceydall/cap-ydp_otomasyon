import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from students.models import StudentProfile

from .models import (
    AcademicRuleVersion,
    AcademicTerm,
    Course,
    CourseAttempt,
    GpaRecord,
    RuleCheckResult,
    RuleCheckRun,
)
from .rules import evaluate, run_check


User = get_user_model()


def make_user(username, role):
    return User.objects.create_user(
        username=username,
        password="Guclu-Parola-2026!",
        role=role,
    )


class RuleTestMixin:
    """Ortak test verisi: bir ÇAP öğrencisi ve dönemleri."""

    def setUp(self):
        self.coordinator = make_user("koord", "coordinator")
        self.chair = make_user("baskan", "chair")
        self.student_user = make_user("ogr", "student")
        self.other_user = make_user("ogr2", "student")

        self.student = StudentProfile.objects.create(
            user=self.student_user,
            student_no="1001",
            program_type="CAP",
            acceptance_academic_year="2024-2025",
            acceptance_term="FALL",
        )
        StudentProfile.objects.create(
            user=self.other_user,
            student_no="1002",
            program_type="CAP",
            acceptance_academic_year="2024-2025",
            acceptance_term="FALL",
        )

        self.terms = {}
        for year, term, ends in [
            ("2024-2025", "FALL", datetime.date(2025, 1, 31)),
            ("2024-2025", "SPRING", datetime.date(2025, 6, 30)),
            ("2025-2026", "FALL", datetime.date(2026, 1, 31)),
            ("2025-2026", "SPRING", datetime.date(2026, 6, 30)),
        ]:
            self.terms[(year, term)] = AcademicTerm.objects.create(
                academic_year=year,
                term=term,
                ends_on=ends,
            )

        self.course = Course.objects.create(
            course_code="3301454",
            course_name="Veri Tabanı Yönetim Sistemleri",
            ects=5,
        )

        # Göç (migration) ile gelen sürüm: CAP-2026-01
        self.cap_version = AcademicRuleVersion.objects.get(
            version_code="CAP-2026-01"
        )

    def add_gpa(self, key, main_gpa, program_gpa=None, reason=""):
        return GpaRecord.objects.create(
            student=self.student,
            term=self.terms[key],
            main_gpa=Decimal(main_gpa),
            program_gpa=(
                Decimal(program_gpa) if program_gpa is not None else None
            ),
            source="Transkript",
            correction_reason=reason,
            entered_by=self.coordinator,
        )

    def take_course(self, key):
        CourseAttempt.objects.create(
            student=self.student,
            course=self.course,
            term=self.terms[key],
            approval_status="APPROVED",
            academic_status="TAKEN",
        )

    def result(self, items, key):
        return next(item for item in items if item.rule_key == key)


class SeedRuleVersionTests(TestCase):

    def test_seed_versions_are_valid_and_carry_articles(self):
        for code in ("CAP-2026-01", "YDP-2023-01"):
            version = AcademicRuleVersion.objects.get(version_code=code)
            version.full_clean()

            for row in version.rule_rows():
                self.assertTrue(row["value"], row)
                self.assertIn("Md.", row["article"], row)

    def test_rule_version_cannot_be_changed_or_deleted(self):
        version = AcademicRuleVersion.objects.get(version_code="CAP-2026-01")
        version.title = "Değişti"

        with self.assertRaises(ValidationError):
            version.save()

        with self.assertRaises(ValidationError):
            version.delete()

        with self.assertRaises(ValidationError):
            AcademicRuleVersion.objects.all().update(title="x")

    def test_missing_article_is_rejected(self):
        version = AcademicRuleVersion(
            program_type="CAP",
            version_code="CAP-TEST",
            title="Test",
            effective_from=datetime.date(2026, 6, 1),
            rules={"main_gpa_threshold": {"value": "2.72"}},
        )

        with self.assertRaises(ValidationError):
            version.full_clean()


class CapRuleEvaluationTests(RuleTestMixin, TestCase):

    as_of = datetime.date(2026, 7, 15)

    def test_gpa_above_threshold_is_ok(self):
        self.add_gpa(("2025-2026", "SPRING"), "3.10")
        items = evaluate(self.student, self.cap_version, self.as_of)
        self.assertEqual(self.result(items, "main_gpa_threshold").level, "OK")

    def test_first_drop_below_threshold_is_warning(self):
        self.add_gpa(("2025-2026", "FALL"), "3.00")
        self.add_gpa(("2025-2026", "SPRING"), "2.60")
        items = evaluate(self.student, self.cap_version, self.as_of)
        self.assertEqual(
            self.result(items, "main_gpa_threshold").level, "WARNING"
        )

    def test_second_drop_is_critical(self):
        self.add_gpa(("2025-2026", "FALL"), "2.65")
        self.add_gpa(("2025-2026", "SPRING"), "2.70")
        items = evaluate(self.student, self.cap_version, self.as_of)
        self.assertEqual(
            self.result(items, "main_gpa_threshold").level, "CRITICAL"
        )

    def test_drop_below_floor_is_critical(self):
        self.add_gpa(("2025-2026", "SPRING"), "2.40")
        items = evaluate(self.student, self.cap_version, self.as_of)
        self.assertEqual(
            self.result(items, "main_gpa_threshold").level, "CRITICAL"
        )

    def test_correction_record_replaces_old_value_without_deleting(self):
        self.add_gpa(("2025-2026", "SPRING"), "2.40")
        self.add_gpa(
            ("2025-2026", "SPRING"), "3.20", reason="Yanlış girilmişti"
        )
        items = evaluate(self.student, self.cap_version, self.as_of)
        self.assertEqual(self.result(items, "main_gpa_threshold").level, "OK")
        self.assertEqual(GpaRecord.objects.count(), 2)

    def test_two_terms_without_course_is_critical(self):
        self.take_course(("2024-2025", "FALL"))
        self.take_course(("2024-2025", "SPRING"))
        items = evaluate(self.student, self.cap_version, self.as_of)
        self.assertEqual(
            self.result(items, "max_consecutive_terms_without_course").level,
            "CRITICAL",
        )

    def test_one_term_without_course_is_warning(self):
        self.take_course(("2025-2026", "FALL"))
        items = evaluate(self.student, self.cap_version, self.as_of)
        self.assertEqual(
            self.result(items, "max_consecutive_terms_without_course").level,
            "WARNING",
        )


class RuleVersioningTests(RuleTestMixin, TestCase):
    """Yeni kural sürümü geçmiş kontrolleri değiştirmemeli."""

    def test_new_version_does_not_rewrite_past_checks(self):
        self.add_gpa(("2025-2026", "SPRING"), "2.75")

        first = run_check(
            self.student, self.coordinator, as_of=datetime.date(2026, 7, 1)
        )
        self.assertEqual(first.rule_version.version_code, "CAP-2026-01")
        first_result = first.results.get(rule_key="main_gpa_threshold")
        self.assertEqual(first_result.level, "OK")

        rules = dict(self.cap_version.rules)
        rules["main_gpa_threshold"] = {
            "value": "2.80",
            "article": "ÇAP Yönergesi Md. 9(1)(e)",
        }
        AcademicRuleVersion.objects.create(
            program_type="CAP",
            version_code="CAP-2026-02",
            title="Test değişikliği",
            effective_from=datetime.date(2026, 8, 1),
            rules=rules,
        )

        second = run_check(
            self.student, self.coordinator, as_of=datetime.date(2026, 8, 2)
        )
        self.assertEqual(second.rule_version.version_code, "CAP-2026-02")
        self.assertEqual(
            second.results.get(rule_key="main_gpa_threshold").level,
            "WARNING",
        )

        first_result.refresh_from_db()
        self.assertEqual(first_result.level, "OK")
        self.assertIn("2.72", first_result.rule_value)

    def test_check_results_are_immutable(self):
        run = run_check(self.student, self.coordinator)
        result = run.results.first()
        result.level = "OK"

        with self.assertRaises(ValidationError):
            result.save()

        with self.assertRaises(ValidationError):
            RuleCheckResult.objects.all().delete()

        with self.assertRaises(ValidationError):
            RuleCheckRun.objects.all().update(overall_level="OK")


class RuleViewPermissionTests(RuleTestMixin, TestCase):

    def test_coordinator_can_create_new_version_from_screen(self):
        self.client.force_login(self.coordinator)
        url = reverse("rule_version_create", args=["CAP"])
        data = {
            "version_code": "CAP-2026-02",
            "title": "Senato değişikliği",
            "effective_from": "2026-09-01",
            "notes": "Test",
        }
        for row in self.cap_version.rule_rows():
            data[f"value__{row['key']}"] = row["value"]
            data[f"article__{row['key']}"] = row["article"]
        data["value__main_gpa_threshold"] = "2.80"

        response = self.client.post(url, data)

        new = AcademicRuleVersion.objects.get(version_code="CAP-2026-02")
        self.assertRedirects(
            response, reverse("rule_version_detail", args=[new.pk])
        )
        self.assertEqual(new.rules["main_gpa_threshold"]["value"], "2.80")
        self.assertEqual(new.created_by, self.coordinator)

    def test_chair_and_student_cannot_create_versions(self):
        url = reverse("rule_version_create", args=["CAP"])

        for user in (self.chair, self.student_user):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_chair_can_view_but_not_run_checks(self):
        self.client.force_login(self.chair)
        overview = reverse("student_overview", args=[self.student.pk])
        self.assertEqual(self.client.get(overview).status_code, 200)

        run_url = reverse("rule_check_run", args=[self.student.pk])
        self.assertEqual(self.client.post(run_url).status_code, 403)
        self.assertFalse(RuleCheckRun.objects.exists())

    def test_student_sees_only_own_checks(self):
        run = run_check(self.student, self.coordinator)
        url = reverse("rule_check_detail", args=[run.pk])

        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get(url).status_code, 200)

        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_anonymous_is_redirected_to_login(self):
        url = reverse("rule_version_list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/giris/", response["Location"])

    def test_coordinator_runs_check_from_screen(self):
        self.client.force_login(self.coordinator)
        response = self.client.post(
            reverse("rule_check_run", args=[self.student.pk])
        )
        run = RuleCheckRun.objects.get()
        self.assertRedirects(
            response, reverse("rule_check_detail", args=[run.pk])
        )

    def test_gpa_correction_requires_reason(self):
        self.add_gpa(("2025-2026", "SPRING"), "2.40")
        self.client.force_login(self.coordinator)
        url = reverse("gpa_record_create", args=[self.student.pk])
        data = {
            "term": self.terms[("2025-2026", "SPRING")].pk,
            "main_gpa": "3.20",
            "source": "Transkript",
        }

        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(GpaRecord.objects.count(), 1)

        data["correction_reason"] = "Yanlış girilmişti"
        response = self.client.post(url, data)
        self.assertEqual(GpaRecord.objects.count(), 2)
        self.student.refresh_from_db()
        self.assertEqual(self.student.gano, Decimal("3.20"))


# ---------------------------------------------------------------------------
# Protokol, muafiyet, iptal/düzeltme, karar ve CSV aktarımı
# ---------------------------------------------------------------------------

from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile

from auditlog.models import AuditLog

from . import services
from .csv_import import CsvError, import_attempts, import_protocol, import_students
from .models import (
    GradeSubmission,
    Protocol,
    StudentDecision,
    StudentRequiredCourse,
)
from .progress import compute_progress


TESTDATA = Path(__file__).parent / "testdata"


def csv_file(name, content=None):
    data = content.encode("utf-8") if content else (TESTDATA / name).read_bytes()
    return SimpleUploadedFile(name, data, content_type="text/csv")


class ProtocolTests(RuleTestMixin, TestCase):

    def setUp(self):
        super().setUp()
        self.protocol = Protocol.objects.create(
            code="EEM-BM-2026",
            main_department="Elektrik-Elektronik Mühendisliği",
            program_department="Bilgisayar Mühendisliği",
            version_label="04.11.2026",
        )
        import_protocol(
            self.protocol,
            csv_file("protokol_eem_bm_dersler.csv"),
            csv_file("protokol_eem_bm_dipnotlar.csv"),
            self.coordinator,
            None,
        )

    def test_protocol_import_matches_form_totals(self):
        self.assertEqual(self.protocol.items.count(), 28)
        self.assertEqual(self.protocol.total_ects, 135)
        self.assertEqual(
            self.protocol.items.filter(course__isnull=True).count(), 7
        )
        self.assertEqual(self.protocol.exemptions.count(), 11)
        self.assertEqual(
            self.protocol.exemptions.get(footnote_no="1").exclusive_group,
            "1-3",
        )

    def test_apply_protocol_creates_student_list(self):
        services.apply_protocol(
            self.student, self.protocol, self.coordinator, "Kabul"
        )
        progress = compute_progress(self.student)
        self.assertEqual(progress["total_count"], 28)
        self.assertEqual(progress["total_ects"], 135)

    def test_footnote_exemption_and_exclusive_group(self):
        services.apply_protocol(
            self.student, self.protocol, self.coordinator, "Kabul"
        )
        term = self.terms[("2024-2025", "SPRING")]
        fn1 = self.protocol.exemptions.get(footnote_no="1")
        fn3 = self.protocol.exemptions.get(footnote_no="3")

        services.apply_exemption(
            self.student, fn1, term, self.coordinator, "Muafiyet formu"
        )
        progress = compute_progress(self.student)
        self.assertEqual(progress["completed_count"], 1)

        with self.assertRaises(ValidationError):
            services.apply_exemption(
                self.student, fn3, term, self.coordinator, "Muafiyet formu"
            )

    def test_exemption_fills_elective_slot(self):
        services.apply_protocol(
            self.student, self.protocol, self.coordinator, "Kabul"
        )
        term = self.terms[("2024-2025", "SPRING")]
        fn2 = self.protocol.exemptions.get(footnote_no="2")

        services.apply_exemption(
            self.student, fn2, term, self.coordinator, "Muafiyet formu"
        )
        requirement = StudentRequiredCourse.objects.get(
            student=self.student,
            status="ACTIVE",
            course__course_code="3301561",
        )
        self.assertEqual(requirement.slot_label, "5. YARIYIL TEKNİK SEÇMELİ (1)")

    def test_removed_course_is_kept_with_reason(self):
        requirement = services.add_required_course(
            self.student, self.course, self.coordinator, "Protokol dışı ek"
        )
        services.remove_required_course(
            requirement, self.coordinator, "Yanlış eklendi"
        )
        requirement.refresh_from_db()
        self.assertEqual(requirement.status, "REMOVED")
        self.assertEqual(requirement.removed_reason, "Yanlış eklendi")
        self.assertTrue(
            AuditLog.objects.filter(action="CANCEL", reason="Yanlış eklendi").exists()
        )


class CorrectionAndDecisionTests(RuleTestMixin, TestCase):

    def test_cancel_attempt_keeps_record(self):
        attempt = services.create_coordinator_attempt(
            self.student, self.course, self.terms[("2024-2025", "FALL")],
            "PASSED", Decimal("80"), self.coordinator, "Transkript",
        )
        services.cancel_attempt(attempt, self.coordinator, "Yanlış dönem")
        attempt.refresh_from_db()
        self.assertEqual(attempt.approval_status, "CANCELLED")
        self.assertEqual(attempt.cancellation_reason, "Yanlış dönem")

    def test_grade_correction_supersedes_old_grade(self):
        attempt = services.create_coordinator_attempt(
            self.student, self.course, self.terms[("2024-2025", "FALL")],
            "TAKEN", None, self.coordinator, "Kayıt",
        )
        submission = GradeSubmission.objects.create(
            course_attempt=attempt,
            grade=Decimal("45"),
            result_status="FAILED",
            approval_status="APPROVED",
            submitted_by=self.student_user,
        )
        new = services.correct_grade(
            submission, Decimal("65"), "PASSED", self.coordinator,
            "Bütünleme notu sonradan girildi",
        )
        submission.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(submission.approval_status, "SUPERSEDED")
        self.assertEqual(new.corrects, submission)
        self.assertEqual(attempt.academic_status, "PASSED")

    def test_decision_changes_status_and_is_immutable(self):
        decision = services.create_decision(
            self.student,
            {
                "decision_type": "DISMISSAL",
                "decision_date": datetime.date(2026, 7, 1),
                "reference": "2026/45",
                "reason": "Md. 9(1)(e)",
            },
            self.coordinator,
        )
        self.student.refresh_from_db()
        self.assertEqual(self.student.status, "CANCELLED")

        with self.assertRaises(ValidationError):
            decision.delete()

        with self.assertRaises(ValidationError):
            StudentDecision.objects.all().update(reason="x")

        with self.assertRaises(ValidationError):
            services.create_decision(
                self.student,
                {
                    "decision_type": "GRADUATION",
                    "decision_date": datetime.date(2026, 7, 2),
                    "reason": "x",
                },
                self.coordinator,
            )

    def test_inactive_student_cannot_request_course(self):
        self.student.status = "CANCELLED"
        self.student.save()
        self.client.force_login(self.student_user)
        response = self.client.post(
            reverse("course_attempt_create"),
            {"course": self.course.pk, "term": self.terms[("2025-2026", "FALL")].pk},
        )
        self.assertRedirects(response, reverse("course_attempt_list"))
        self.assertFalse(CourseAttempt.objects.filter(student=self.student).exists())


class CsvImportTests(RuleTestMixin, TestCase):

    def test_student_import_creates_accounts(self):
        content = (
            "ogrenci_no;ad;soyad;eposta;kullanici_adi;program;kabul_yili;kabul_donemi\n"
            "2001;Ayşe;Yılmaz;ayse@example.com;ayse;ÇAP;2024-2025;Güz\n"
            "2002;Mehmet;Kaya;mehmet@example.com;mehmet;yandal;2025-2026;bahar\n"
        )
        created = import_students(csv_file("o.csv", content), self.coordinator, None)
        self.assertEqual(len(created), 2)
        profile, password = created[0]
        self.assertTrue(profile.user.check_password(password))
        self.assertEqual(created[1][0].program_type, "YDP")

    def test_invalid_rows_save_nothing(self):
        content = (
            "ogrenci_no;ad;soyad;eposta;kullanici_adi;program;kabul_yili;kabul_donemi\n"
            "2001;Ayşe;Yılmaz;a@example.com;ayse;CAP;2024-2025;GÜZ\n"
            "1001;Tekrar;Numara;b@example.com;yeni;CAP;2024;GÜZ\n"
        )
        with self.assertRaises(CsvError) as ctx:
            import_students(csv_file("o.csv", content), self.coordinator, None)

        self.assertGreaterEqual(len(ctx.exception.errors), 2)
        self.assertFalse(StudentProfile.objects.filter(student_no="2001").exists())

    def test_historical_attempt_import(self):
        content = (
            "ogrenci_no,ders_kodu,akademik_yil,donem,durum,not\n"
            "1001,3301454,2023-2024,GÜZ,GEÇTİ,78\n"
        )
        result = import_attempts(csv_file("d.csv", content), self.coordinator, None)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["created_terms"], ["2023-2024 Güz"])
        attempt = CourseAttempt.objects.get(student=self.student)
        self.assertTrue(attempt.is_historical)
        self.assertEqual(attempt.academic_status, "PASSED")


class CoordinatorNoteAndCourseRequestTests(RuleTestMixin, TestCase):

    def login(self, username):
        self.client.login(username=username, password="Guclu-Parola-2026!")

    def test_coordinator_note_hidden_from_student_and_immutable(self):
        from .models import CoordinatorNote

        self.login("koord")
        response = self.client.post(
            reverse("coordinator_note_add", args=[self.student.pk]),
            {"text": "Gizli koordinatör notu"},
        )
        self.assertEqual(response.status_code, 302)
        note = CoordinatorNote.objects.get()

        with self.assertRaises(ValidationError):
            note.delete()
        with self.assertRaises(ValidationError):
            CoordinatorNote.objects.all().delete()

        # Bölüm başkanı görür ama ekleyemez.
        self.login("baskan")
        page = self.client.get(reverse("student_overview", args=[self.student.pk]))
        self.assertContains(page, "Gizli koordinatör notu")
        self.assertEqual(
            self.client.post(
                reverse("coordinator_note_add", args=[self.student.pk]),
                {"text": "x"},
            ).status_code,
            403,
        )

        # Öğrenci kendi sayfalarında notu görmez.
        self.login("ogr")
        for name in ("my_profile", "academic_progress", "course_attempt_list", "document_list"):
            self.assertNotContains(self.client.get(reverse(name)), "Gizli koordinatör notu")
        self.assertEqual(
            self.client.get(reverse("student_overview", args=[self.student.pk])).status_code,
            403,
        )

    def test_course_request_flow(self):
        from .models import CourseRequest

        self.login("ogr")
        # Katalogda olan ders için talep reddedilir.
        response = self.client.post(reverse("course_request_create"), {
            "course_code": "3301454", "course_name": "x", "credit": 3,
            "ects": 5, "explanation": "deneme",
        })
        self.assertContains(response, "katalogda zaten var")

        self.client.post(reverse("course_request_create"), {
            "course_code": "bm 4001", "course_name": "Yeni Ders", "credit": 3,
            "ects": 5, "explanation": "Bölümde açıldı",
        })
        request_obj = CourseRequest.objects.get()
        self.assertEqual(request_obj.course_code, "BM 4001")
        self.assertEqual(request_obj.status, "PENDING")

        # Öğrenci karar veremez, başka öğrenci talebi göremez.
        self.assertEqual(
            self.client.post(
                reverse("course_request_decide", args=[request_obj.pk]),
                {"action": "approve"},
            ).status_code,
            403,
        )
        self.login("ogr2")
        self.assertNotContains(self.client.get(reverse("course_request_list")), "BM 4001")

        # Gerekçesiz ret kabul edilmez; onay dersi kataloğa ekler.
        self.login("koord")
        self.client.post(
            reverse("course_request_decide", args=[request_obj.pk]),
            {"action": "reject", "reason": ""},
        )
        request_obj.refresh_from_db()
        self.assertEqual(request_obj.status, "PENDING")

        self.client.post(
            reverse("course_request_decide", args=[request_obj.pk]),
            {"action": "approve", "reason": "Uygun"},
        )
        request_obj.refresh_from_db()
        self.assertEqual(request_obj.status, "APPROVED")
        self.assertTrue(Course.objects.filter(course_code="BM 4001").exists())
        with self.assertRaises(ValidationError):
            request_obj.delete()

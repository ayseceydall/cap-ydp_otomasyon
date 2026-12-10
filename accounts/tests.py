"""
Yetki ve güvenlik testleri.

Uygulamadaki her adres; giriş yapmamış kullanıcı, öğrenci, koordinatör
ve bölüm başkanı ile çağrılır. Hiçbir istek sunucu hatası (500)
vermemeli; yetkisiz istekler "Erişim yok" (403) veya giriş sayfasına
yönlendirme (302) almalıdır.
"""

import datetime

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from academics.models import (
    AcademicTerm,
    Course,
    CourseAttempt,
    GradeSubmission,
    StudentRequiredCourse,
)
from documents.models import StudentDocument
from messaging.models import Message
from students.models import StudentProfile


User = get_user_model()
PASSWORD = "Guclu-Parola-2026!"


def iter_named_patterns(resolver=None, prefix=""):
    resolver = resolver or get_resolver()

    for pattern in resolver.url_patterns:
        if isinstance(pattern, URLResolver):
            if pattern.app_name == "admin":
                continue
            yield from iter_named_patterns(
                pattern, prefix + str(pattern.pattern)
            )
        elif isinstance(pattern, URLPattern) and pattern.name:
            yield pattern.name, pattern


class SecurityFixtureMixin:

    def setUp(self):
        self.coordinator = User.objects.create_user(
            "koord", password=PASSWORD, role="coordinator"
        )
        self.chair = User.objects.create_user(
            "baskan", password=PASSWORD, role="chair"
        )
        self.student_user = User.objects.create_user(
            "ogr", password=PASSWORD, role="student"
        )
        self.other_user = User.objects.create_user(
            "ogr2", password=PASSWORD, role="student"
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user,
            student_no="1001",
            program_type="CAP",
            acceptance_academic_year="2025-2026",
            acceptance_term="FALL",
        )
        self.other_student = StudentProfile.objects.create(
            user=self.other_user,
            student_no="1002",
            program_type="YDP",
            acceptance_academic_year="2025-2026",
            acceptance_term="FALL",
        )
        term = AcademicTerm.objects.create(
            academic_year="2025-2026",
            term="FALL",
            ends_on=datetime.date(2026, 1, 31),
        )
        course = Course.objects.create(
            course_code="3301454",
            course_name="Veri Tabanı Yönetim Sistemleri",
            ects=5,
        )
        self.course = course
        self.term = term
        self.requirement = StudentRequiredCourse.objects.create(
            student=self.other_student,
            course=course,
        )
        self.attempt = CourseAttempt.objects.create(
            student=self.other_student,
            course=course,
            term=term,
            approval_status="APPROVED",
        )
        self.submission = GradeSubmission.objects.create(
            course_attempt=self.attempt,
            grade=80,
            submitted_by=self.other_user,
        )
        self.document = StudentDocument.objects.create(
            student=self.other_student,
            document_type="OTHER",
            title="Belge",
            file=SimpleUploadedFile("a.pdf", b"%PDF-1.4 test"),
            uploaded_by=self.other_user,
        )
        self.message = Message.objects.create(
            sender=self.other_user,
            recipient=self.coordinator,
            subject="Konu",
            body="İçerik",
        )

    def url_for(self, name, pattern):
        """Parametreli adresler için başka bir öğrenciye ait kayıt kullanılır."""
        import re

        params = re.findall(r"<(?:\w+:)?(\w+)>", str(pattern.pattern))

        if not params:
            return reverse(name)

        student_views = {
            "coordinator_update_gano", "student_overview", "gpa_record_create",
            "rule_check_run", "apply_protocol", "required_course_add",
            "exemption_apply", "coordinator_attempt_create", "decision_create",
            "protocol_form_print", "required_course_remove", "slot_assign",
        }
        pk_by_name = {
            "course_attempt_decide": self.attempt.pk,
            "attempt_cancel": self.attempt.pk,
            "decide_grade_submission": self.submission.pk,
            "grade_correct": self.submission.pk,
            "document_download": self.document.pk,
            "decide_document": self.document.pk,
            "message_detail": self.message.pk,
            "message_attachment_download": self.message.pk,
            "course_edit": self.course.pk,
            "term_edit": self.term.pk,
        }
        values = {
            "pk": (
                self.other_student.pk
                if name in student_views
                else pk_by_name.get(name, 1)
            ),
            "rid": self.requirement.pk,
            "student_pk": self.other_student.pk,
            "program_type": "CAP",
        }
        return reverse(name, kwargs={p: values[p] for p in params})


@override_settings(
    STORAGES={
        "default": {
            "BACKEND": "django.core.files.storage.InMemoryStorage",
        },
        "staticfiles": {
            "BACKEND": (
                "django.contrib.staticfiles.storage.StaticFilesStorage"
            ),
        },
    }
)
class UrlAccessTests(SecurityFixtureMixin, TestCase):

    def test_no_url_returns_server_error_for_any_role(self):
        users = [
            None,
            self.student_user,
            self.coordinator,
            self.chair,
        ]

        for name, pattern in iter_named_patterns():
            url = self.url_for(name, pattern)

            for user in users:
                self.client.logout()
                if user:
                    self.client.force_login(user)

                for method in ("get", "post"):
                    with self.subTest(
                        url=url,
                        user=getattr(user, "username", "anonim"),
                        method=method,
                    ):
                        response = getattr(self.client, method)(url)
                        self.assertLess(response.status_code, 500)

    def test_anonymous_users_are_sent_to_login(self):
        for name, pattern in iter_named_patterns():
            if name in ("login", "home"):
                continue

            url = self.url_for(name, pattern)
            response = self.client.get(url)

            with self.subTest(url=url):
                self.assertIn(response.status_code, (302, 405))
                if response.status_code == 302:
                    self.assertIn("/giris/", response["Location"])

    def test_student_cannot_reach_other_students_data(self):
        self.client.force_login(self.student_user)

        for name in (
            "document_download",
            "message_detail",
            "message_attachment_download",
        ):
            pattern = dict(iter_named_patterns())[name]
            url = self.url_for(name, pattern)

            with self.subTest(url=url):
                self.assertIn(
                    self.client.get(url).status_code,
                    (403, 404),
                )

    def test_chair_cannot_change_anything(self):
        self.client.force_login(self.chair)
        post_only = [
            "course_attempt_decide",
            "decide_grade_submission",
            "decide_document",
            "rule_check_run",
            "gpa_record_create",
            "student_create",
            "message_compose",
            "rule_version_create",
            "document_upload",
            "course_attempt_create",
            "grade_submission_create",
            "apply_protocol",
            "required_course_add",
            "required_course_remove",
            "exemption_apply",
            "coordinator_attempt_create",
            "decision_create",
            "attempt_cancel",
            "grade_correct",
            "course_create",
            "course_edit",
            "term_create",
            "protocol_create",
            "import_students",
            "import_attempts",
            "document_request_create",
        ]
        patterns = dict(iter_named_patterns())

        for name in post_only:
            url = self.url_for(name, patterns[name])

            with self.subTest(url=url):
                self.assertEqual(self.client.post(url).status_code, 403)

    def test_forbidden_page_is_turkish_and_not_raw(self):
        self.client.force_login(self.student_user)
        response = self.client.get(reverse("student_list"))
        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response, "Erişim yok", status_code=403
        )
        self.assertNotContains(response, "Forbidden", status_code=403)


    def test_not_found_page_is_turkish(self):
        self.client.force_login(self.coordinator)
        response = self.client.get("/olmayan-sayfa/")
        self.assertContains(
            response, "Sayfa bulunamadı", status_code=404
        )

    def test_message_attachment_name_is_not_used_in_storage(self):
        from messaging.models import message_attachment_path

        path = message_attachment_path(None, "ogrenci_1001_transkript.PDF")
        self.assertTrue(path.startswith("message_attachments/"))
        self.assertTrue(path.endswith(".pdf"))
        self.assertNotIn("1001", path)


class LoginSecurityTests(SecurityFixtureMixin, TestCase):

    def test_account_is_locked_after_repeated_failures(self):
        url = reverse("login")

        for _ in range(5):
            self.client.post(
                url, {"username": "ogr", "password": "yanlis-parola"}
            )

        response = self.client.post(
            url, {"username": "ogr", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Çok fazla hatalı giriş")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_successful_login_redirects_by_role(self):
        response = self.client.post(
            reverse("login"),
            {"username": "baskan", "password": PASSWORD},
        )
        self.assertRedirects(response, reverse("chair_dashboard"))

    def test_csrf_is_enforced_on_login(self):
        client = self.client_class(enforce_csrf_checks=True)
        response = client.post(
            reverse("login"),
            {"username": "ogr", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 403)

    def test_weak_and_common_passwords_are_rejected(self):
        from django.contrib.auth.password_validation import (
            validate_password,
        )
        from django.core.exceptions import ValidationError

        for weak in ("12345678", "password123", "ogr", "abcdefgh"):
            with self.subTest(password=weak):
                with self.assertRaises(ValidationError):
                    validate_password(weak, user=self.student_user)


class PasswordAndStudentEditTests(TestCase):

    def setUp(self):
        from students.models import StudentProfile

        self.coordinator = User.objects.create_user(
            username="koord2", password="Guclu-Parola-2026!", role="coordinator"
        )
        self.chair = User.objects.create_user(
            username="baskan2", password="Guclu-Parola-2026!", role="chair"
        )
        student_user = User.objects.create_user(
            username="ogr9", password="Guclu-Parola-2026!", role="student",
            first_name="Ali", last_name="Deneme", email="ali@example.com",
        )
        self.profile = StudentProfile.objects.create(
            user=student_user, student_no="9001", program_type="CAP",
            acceptance_academic_year="2025-2026", acceptance_term="FALL",
        )

    def test_new_student_must_change_temporary_password(self):
        self.client.login(username="koord2", password="Guclu-Parola-2026!")
        self.client.post(reverse("student_create"), {
            "username": "yeni_ogr", "first_name": "Ayşe", "last_name": "Yeni",
            "email": "ayse.yeni@example.com", "student_no": "9100",
            "program_type": "YDP", "acceptance_academic_year": "2026-2027",
            "acceptance_term": "FALL", "temporary_password": "Gecici-Parola-77!",
        })
        new_user = User.objects.get(username="yeni_ogr")
        self.assertTrue(new_user.must_change_password)

        self.client.logout()
        self.client.login(username="yeni_ogr", password="Gecici-Parola-77!")
        response = self.client.get(reverse("my_profile"))
        self.assertRedirects(response, reverse("password_change"))

        # Zayıf parola kabul edilmez.
        self.client.post(reverse("password_change"), {
            "old_password": "Gecici-Parola-77!",
            "new_password1": "12345678901",
            "new_password2": "12345678901",
        })
        new_user.refresh_from_db()
        self.assertTrue(new_user.must_change_password)

        self.client.post(reverse("password_change"), {
            "old_password": "Gecici-Parola-77!",
            "new_password1": "Kendi-Parolam-2026?",
            "new_password2": "Kendi-Parolam-2026?",
        })
        new_user.refresh_from_db()
        self.assertFalse(new_user.must_change_password)
        self.assertEqual(self.client.get(reverse("my_profile")).status_code, 200)

    def test_coordinator_gives_temporary_password(self):
        url = reverse("student_password_reset", args=[self.profile.pk])

        self.client.login(username="baskan2", password="Guclu-Parola-2026!")
        self.assertEqual(self.client.post(url).status_code, 403)

        self.client.login(username="koord2", password="Guclu-Parola-2026!")
        self.client.post(url)
        user = self.profile.user
        user.refresh_from_db()
        self.assertTrue(user.must_change_password)
        self.assertFalse(user.check_password("Guclu-Parola-2026!"))

        from auditlog.models import AuditLog
        entry = AuditLog.objects.filter(summary__contains="geçici parola").get()
        self.assertEqual(entry.new_values, {})

    def test_coordinator_edits_student_with_reason(self):
        url = reverse("student_edit", args=[self.profile.pk])
        data = {
            "first_name": "Ali", "last_name": "Düzeltildi",
            "email": "ali@example.com", "student_no": "9001",
            "program_type": "CAP", "acceptance_academic_year": "2025-2026",
            "acceptance_term": "FALL", "change_reason": "",
        }

        self.client.login(username="baskan2", password="Guclu-Parola-2026!")
        self.assertEqual(self.client.post(url, data).status_code, 403)

        self.client.login(username="koord2", password="Guclu-Parola-2026!")
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)  # gerekçe zorunlu

        data["change_reason"] = "Soyadı yanlış yazılmış"
        self.client.post(url, data)
        self.profile.user.refresh_from_db()
        self.assertEqual(self.profile.user.last_name, "Düzeltildi")

        from auditlog.models import AuditLog
        entry = AuditLog.objects.filter(action="UPDATE").latest("created_at")
        self.assertEqual(entry.old_values, {"last_name": "Deneme"})
        self.assertEqual(entry.new_values, {"last_name": "Düzeltildi"})
        self.assertEqual(entry.reason, "Soyadı yanlış yazılmış")

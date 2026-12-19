from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import AuditLog
from .services import log_action


User = get_user_model()


class AuditLogTests(TestCase):
    def setUp(self):
        self.coordinator = User.objects.create_user(
            username="koord", password="Test-Parola-123!", role="coordinator",
        )
        self.chair = User.objects.create_user(
            username="baskan", password="Test-Parola-123!", role="chair",
        )
        self.student = User.objects.create_user(
            username="ogr", password="Test-Parola-123!", role="student",
        )
        self.entry = log_action(
            actor=self.coordinator,
            action=AuditLog.Action.UPDATE,
            instance=self.student,
            summary="Örnek değişiklik",
            old_values={"academic_status": "FAILED", "term": None},
            new_values={"academic_status": "PASSED", "term": "2025-2026 Güz"},
            reason="Test gerekçesi",
        )

    def test_entries_cannot_be_changed_or_deleted(self):
        self.entry.summary = "değişti"
        with self.assertRaises(ValidationError):
            self.entry.save()
        with self.assertRaises(ValidationError):
            self.entry.delete()
        with self.assertRaises(ValidationError):
            AuditLog.objects.all().delete()
        with self.assertRaises(ValidationError):
            AuditLog.objects.update(summary="x")

    def test_chair_sees_readable_old_and_new_values(self):
        self.client.login(username="baskan", password="Test-Parola-123!")
        response = self.client.get(reverse("audit_log_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Akademik durum")
        self.assertContains(response, "Kaldı")
        self.assertContains(response, "Geçti")
        self.assertContains(response, "Test gerekçesi")
        self.assertNotContains(response, "PASSED")
        self.assertNotContains(response, "None")

    def test_filters_work(self):
        self.client.login(username="koord", password="Test-Parola-123!")
        response = self.client.get(
            reverse("audit_log_list"), {"action": "CHECK"}
        )
        self.assertContains(response, "Bu filtrelere uyan işlem kaydı yok")

    def test_student_cannot_see_audit_log(self):
        self.client.login(username="ogr", password="Test-Parola-123!")
        response = self.client.get(reverse("audit_log_list"))
        self.assertEqual(response.status_code, 403)


class RuleChangeDisplayTests(TestCase):
    def test_rule_version_change_is_shown_with_turkish_labels(self):
        from .views import _changes

        coordinator = User.objects.create_user(
            username="koord2", password="Test-Parola-123!", role="coordinator",
        )
        entry = log_action(
            actor=coordinator,
            action=AuditLog.Action.CREATE,
            instance=coordinator,
            summary="Yeni kural sürümü",
            old_values={
                "base_version": "CAP-2026-01",
                "main_gpa_threshold": {"value": "2.72", "article": "Md. 9(1)(e)"},
            },
            new_values={
                "effective_from": "2026-12-16",
                "main_gpa_threshold": {"value": "3.00", "article": "Md. 9(1)(e)"},
            },
        )
        rows = {row["field"]: row for row in _changes(entry)}

        self.assertEqual(rows["Temel alınan sürüm"]["new"], "CAP-2026-01")
        self.assertFalse(rows["Temel alınan sürüm"]["has_old"])
        threshold = rows["Ana dal GANO alt sınırı"]
        self.assertEqual(threshold["old"], "2.72 (Md. 9(1)(e))")
        self.assertEqual(threshold["new"], "3.00 (Md. 9(1)(e))")

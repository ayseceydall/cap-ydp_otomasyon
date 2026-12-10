import datetime

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from academics.models import AcademicTerm
from students.models import StudentProfile

from .models import DocumentRequest, StudentDocument


User = get_user_model()

VALID_PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer <<>>\n%%EOF\n"
JS_PDF = b"%PDF-1.4\n1 0 obj << /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >> endobj\n%%EOF\n"

MEMORY_STORAGE = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}


@override_settings(STORAGES=MEMORY_STORAGE)
class UploadSecurityTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            "ogr", password="Guclu-Parola-2026!", role="student"
        )
        self.coordinator = User.objects.create_user(
            "koord", password="Guclu-Parola-2026!", role="coordinator"
        )
        self.student = StudentProfile.objects.create(
            user=self.user,
            student_no="1001",
            program_type="CAP",
            acceptance_academic_year="2025-2026",
            acceptance_term="FALL",
        )
        self.term = AcademicTerm.objects.create(
            academic_year="2025-2026",
            term="FALL",
            ends_on=datetime.date(2026, 1, 31),
        )
        self.client.force_login(self.user)

    def upload(self, name, content, document_type="CAP_YDP_TRANSCRIPT"):
        return self.client.post(
            reverse("document_upload"),
            {
                "document_type": document_type,
                "academic_term": self.term.pk,
                "title": "Transkript",
                "file": SimpleUploadedFile(name, content),
            },
        )

    def test_valid_pdf_is_accepted(self):
        response = self.upload("transkript.pdf", VALID_PDF)
        self.assertRedirects(response, reverse("document_list"))
        self.assertEqual(StudentDocument.objects.count(), 1)

    def test_rejected_files(self):
        cases = {
            "javascript.pdf": JS_PDF,
            "sahte.pdf": b"MZ\x90\x00 bu bir exe",
            "betik.png": b"\x89PNG\r\n\x1a\n<script>alert(1)</script>IEND",
            "dosya.exe": b"MZ\x90\x00",
            "buyuk.pdf": VALID_PDF + b"0" * (5 * 1024 * 1024),
        }

        for name, content in cases.items():
            with self.subTest(file=name):
                response = self.upload(name, content)
                self.assertEqual(response.status_code, 200)

        self.assertEqual(StudentDocument.objects.count(), 0)

    def test_new_upload_creates_version_and_fulfils_request(self):
        DocumentRequest.objects.create(
            student=self.student,
            document_type="CAP_YDP_TRANSCRIPT",
            academic_term=self.term,
            note="Güz transkripti",
            requested_by=self.coordinator,
        )
        self.upload("t1.pdf", VALID_PDF)
        self.upload("t2.pdf", VALID_PDF)

        versions = list(
            StudentDocument.objects.order_by("version").values_list(
                "version", flat=True
            )
        )
        self.assertEqual(versions, [1, 2])
        self.assertEqual(
            DocumentRequest.objects.get().status, DocumentRequest.Status.FULFILLED
        )


class CoordinatorUploadTests(TestCase):

    def setUp(self):
        from django.contrib.auth import get_user_model
        from students.models import StudentProfile

        User = get_user_model()
        self.coordinator = User.objects.create_user(
            username="k", password="Guclu-Parola-2026!", role="coordinator"
        )
        self.chair = User.objects.create_user(
            username="b", password="Guclu-Parola-2026!", role="chair"
        )
        student_user = User.objects.create_user(
            username="s", password="Guclu-Parola-2026!", role="student"
        )
        self.student = StudentProfile.objects.create(
            user=student_user, student_no="2001", program_type="YDP",
            acceptance_academic_year="2025-2026", acceptance_term="FALL",
        )

    def test_coordinator_uploads_approved_document_and_versions_are_kept(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.urls import reverse

        from .models import StudentDocument

        url = reverse("coordinator_document_upload", args=[self.student.pk])
        pdf = b"%PDF-1.4\n1 0 obj << >> endobj\n%%EOF\n"

        self.client.login(username="b", password="Guclu-Parola-2026!")
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.login(username="k", password="Guclu-Parola-2026!")
        for i in range(2):
            response = self.client.post(url, {
                "document_type": "OFFICIAL_LETTER",
                "title": f"Yönetim kurulu yazısı {i}",
                "file": SimpleUploadedFile("yazi.pdf", pdf, "application/pdf"),
            })
            self.assertEqual(response.status_code, 302)

        documents = StudentDocument.objects.filter(student=self.student).order_by("version")
        self.assertEqual([d.version for d in documents], [1, 2])
        self.assertTrue(all(d.status == "APPROVED" for d in documents))
        self.assertEqual(documents[1].previous_version, documents[0])

"""
Sunum ve test için sentetik örnek veri oluşturur.

    python manage.py sunum_verisi

Gerçek öğrenci bilgisi içermez. Komut tekrar çalıştırılırsa var olan
kayıtlara dokunmaz. Örnek hesapların parolası SUNUM_PAROLASI ortam
değişkeninden alınır; tanımlı değilse rastgele üretilip ekrana yazılır.
"""

import datetime
import os
import secrets
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from academics import services
from academics.csv_import import import_protocol
from academics.models import (
    AcademicTerm,
    Course,
    GpaRecord,
    Protocol,
)
from academics.rules import run_check
from students.models import StudentProfile


TESTDATA = Path(__file__).resolve().parents[2] / "testdata"


class Command(BaseCommand):
    help = "Sunum için sentetik örnek veri oluşturur."

    def handle(self, *args, **options):
        password = os.environ.get("SUNUM_PAROLASI") or (
            "Sunum-" + secrets.token_urlsafe(8)
        )
        User = get_user_model()
        created_users = []

        def user(username, role, first, last):
            obj, created = User.objects.get_or_create(
                username=username,
                defaults={
                    "role": role,
                    "first_name": first,
                    "last_name": last,
                    "email": f"{username}@example.com",
                },
            )
            if created:
                obj.set_password(password)
                obj.save()
                created_users.append(username)
            return obj

        with transaction.atomic():
            coordinator = user("demo_koordinator", "coordinator", "Deniz", "Koordinatör")
            user("demo_baskan", "chair", "Bora", "Başkan")
            student_cap = user("demo_ogrenci", "student", "Elif", "Örnek")
            student_ydp = user("demo_yandal", "student", "Can", "Örnek")
            student_risk = user("demo_riskli", "student", "Zeynep", "Örnek")

            terms = {}
            for year, term, start, end in [
                ("2024-2025", "FALL", (2024, 9, 23), (2025, 1, 24)),
                ("2024-2025", "SPRING", (2025, 2, 17), (2025, 6, 13)),
                ("2025-2026", "FALL", (2025, 9, 22), (2026, 1, 23)),
                ("2025-2026", "SPRING", (2026, 2, 16), (2026, 6, 12)),
                ("2026-2027", "FALL", (2026, 9, 21), (2027, 1, 22)),
            ]:
                obj, _ = AcademicTerm.objects.get_or_create(
                    academic_year=year,
                    term=term,
                    defaults={
                        "starts_on": datetime.date(*start),
                        "ends_on": datetime.date(*end),
                    },
                )
                terms[(year, term)] = obj

            current = terms[("2026-2027", "FALL")]
            AcademicTerm.objects.exclude(pk=current.pk).update(is_current=False)
            AcademicTerm.objects.filter(pk=current.pk).update(is_current=True)

            protocol, created = Protocol.objects.get_or_create(
                code="EEM-BM-2026",
                defaults={
                    "main_department": "Elektrik-Elektronik Mühendisliği",
                    "program_department": "Bilgisayar Mühendisliği",
                    "version_label": "Teknoloji Fakültesi, 04.11.2026",
                    "created_by": coordinator,
                },
            )
            if created or not protocol.items.exists():
                import_protocol(
                    protocol,
                    SimpleUploadedFile(
                        "d.csv",
                        (TESTDATA / "protokol_eem_bm_dersler.csv").read_bytes(),
                    ),
                    SimpleUploadedFile(
                        "m.csv",
                        (TESTDATA / "protokol_eem_bm_dipnotlar.csv").read_bytes(),
                    ),
                    coordinator,
                    None,
                )

            def profile(user_obj, number, program, year="2024-2025"):
                obj, created = StudentProfile.objects.get_or_create(
                    user=user_obj,
                    defaults={
                        "student_no": number,
                        "program_type": program,
                        "acceptance_academic_year": year,
                        "acceptance_term": "FALL",
                    },
                )
                return obj, created

            cap, cap_new = profile(student_cap, "DEMO0001", "CAP")
            risk, risk_new = profile(student_risk, "DEMO0003", "CAP")
            ydp, ydp_new = profile(student_ydp, "DEMO0002", "YDP")

            for student, is_new in ((cap, cap_new), (risk, risk_new)):
                if is_new:
                    services.apply_protocol(
                        student, protocol, coordinator, "Sunum örnek verisi"
                    )

            courses = {c.course_code: c for c in Course.objects.all()}

            def history(student, rows, gpas):
                for code, key, status, grade in rows:
                    services.create_coordinator_attempt(
                        student, courses[code], terms[key], status,
                        Decimal(grade) if grade else None, coordinator,
                        "Sunum örnek verisi (sentetik transkript)",
                    )
                for key, main, program in gpas:
                    GpaRecord.objects.create(
                        student=student,
                        term=terms[key],
                        main_gpa=Decimal(main),
                        program_gpa=Decimal(program) if program else None,
                        source="Sentetik transkript",
                        entered_by=coordinator,
                    )
                if gpas:
                    student.gano = Decimal(gpas[-1][1])
                    student.gano_source = "Sentetik transkript"
                    student.gano_updated_by = coordinator
                    student.gano_updated_at = timezone.now()
                    student.save(update_fields=[
                        "gano", "gano_source", "gano_updated_by",
                        "gano_updated_at", "updated_at",
                    ])

            if cap_new:
                history(
                    cap,
                    [
                        ("3301156", ("2024-2025", "FALL"), "PASSED", "85"),
                        ("3301351", ("2024-2025", "SPRING"), "FAILED", "42"),
                        ("3301351", ("2025-2026", "FALL"), "PASSED", "71"),
                        ("3301454", ("2025-2026", "SPRING"), "PASSED", "90"),
                    ],
                    [
                        (("2024-2025", "FALL"), "3.10", "3.20"),
                        (("2024-2025", "SPRING"), "3.05", "2.90"),
                        (("2025-2026", "FALL"), "3.00", "3.00"),
                        (("2025-2026", "SPRING"), "2.98", "3.15"),
                    ],
                )
                fn6 = protocol.exemptions.get(footnote_no="6")
                services.apply_exemption(
                    cap, fn6, terms[("2025-2026", "FALL")], coordinator,
                    "Özel şartlı ders muafiyet formu (örnek)",
                )
                run_check(cap, coordinator)

            if risk_new:
                history(
                    risk,
                    [("3301156", ("2024-2025", "FALL"), "PASSED", "70")],
                    [
                        (("2024-2025", "FALL"), "2.80", None),
                        (("2024-2025", "SPRING"), "2.65", None),
                        (("2025-2026", "FALL"), "2.75", None),
                        (("2025-2026", "SPRING"), "2.68", None),
                    ],
                )
                run_check(risk, coordinator)

            if ydp_new:
                for code in ("3301454", "3301455", "3301352", "3301354", "3301553", "3301752"):
                    services.add_required_course(
                        ydp, courses[code], coordinator, "Yan dal ders seçimi (örnek)"
                    )
                history(
                    ydp,
                    [
                        ("3301454", ("2025-2026", "FALL"), "PASSED", "75"),
                        ("3301455", ("2025-2026", "FALL"), "PASSED", "68"),
                    ],
                    [
                        (("2025-2026", "FALL"), "2.95", "1.90"),
                        (("2025-2026", "SPRING"), "2.90", "2.40"),
                    ],
                )
                run_check(ydp, coordinator)

        self.stdout.write(self.style.SUCCESS("Örnek veri hazır."))

        if created_users:
            self.stdout.write(
                "Oluşturulan hesaplar: " + ", ".join(created_users)
            )
            self.stdout.write(f"Bu hesapların parolası: {password}")
        else:
            self.stdout.write("Hesaplar zaten vardı; parolalar değiştirilmedi.")

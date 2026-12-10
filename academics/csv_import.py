"""
CSV ile toplu aktarım. Tüm satırlar önce doğrulanır; tek bir satırda hata
varsa hiçbir kayıt yazılmaz ve hatalar satır numarasıyla gösterilir.
Excel'in Türkçe kaydettiği (noktalı virgüllü, Windows-1254) dosyalar da
okunur.
"""

import csv
import io
import re
import secrets
import string
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction

from auditlog.services import log_action
from students.models import StudentProfile

from .models import (
    AcademicTerm,
    Course,
    CourseAttempt,
    Protocol,
    ProtocolExemption,
    ProtocolItem,
)


MAX_CSV_SIZE = 1024 * 1024  # 1 MB
MAX_ROWS = 2000

TERM_ALIASES = {
    "GUZ": "FALL", "FALL": "FALL",
    "BAHAR": "SPRING", "SPRING": "SPRING",
    "YAZ": "SUMMER", "SUMMER": "SUMMER",
}

STATUS_ALIASES = {
    "GECTI": "PASSED", "PASSED": "PASSED",
    "KALDI": "FAILED", "FAILED": "FAILED",
    "MUAF": "EXEMPT", "EXEMPT": "EXEMPT",
    "ALINDI": "TAKEN", "ALINIYOR": "TAKEN", "TAKEN": "TAKEN",
}

PROGRAM_ALIASES = {
    "CAP": "CAP",
    "YDP": "YDP", "YANDAL": "YDP", "YAN DAL": "YDP",
}


class CsvError(Exception):
    def __init__(self, errors):
        super().__init__("CSV hatalı")
        self.errors = errors


_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜâÂ", "cgiosuCGIOSUaA")


def _upper_tr(value):
    """'Güz', 'GÜZ', 'guz' gibi yazımları aynı ASCII biçime getirir."""
    return str(value or "").strip().translate(_ASCII).upper()


def read_csv(uploaded_file, required_columns):
    if uploaded_file.size > MAX_CSV_SIZE:
        raise CsvError(["Dosya en fazla 1 MB olabilir."])

    raw = uploaded_file.read()

    for encoding in ("utf-8-sig", "cp1254"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise CsvError(["Dosya kodlaması okunamadı. UTF-8 olarak kaydedin."])

    first_line = text.splitlines()[0] if text else ""
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    columns = [c.strip().lower() for c in (reader.fieldnames or [])]
    missing = [c for c in required_columns if c not in columns]

    if missing:
        raise CsvError([f"Eksik sütun(lar): {', '.join(missing)}"])

    rows = []

    for index, row in enumerate(reader, start=2):
        clean = {
            (key or "").strip().lower(): (value or "").strip()
            for key, value in row.items()
        }

        if not any(clean.values()):
            continue

        rows.append((index, clean))

    if len(rows) > MAX_ROWS:
        raise CsvError([f"En fazla {MAX_ROWS} satır aktarılabilir."])

    if not rows:
        raise CsvError(["Dosyada veri satırı yok."])

    return rows


def _decimal(value, field, errors, line):
    try:
        return Decimal(value.replace(",", "."))
    except (InvalidOperation, AttributeError):
        errors.append(f"Satır {line}: '{field}' sayı olmalı ({value}).")
        return None


def _get_or_create_term(year, term_code, actor, request, created_terms):
    term, created = AcademicTerm.objects.get_or_create(
        academic_year=year,
        term=term_code,
    )

    if created:
        created_terms.append(str(term))
        log_action(
            actor=actor,
            action="CREATE",
            instance=term,
            summary=f"CSV aktarımında dönem oluşturuldu: {term}",
            new_values={"academic_year": year, "term": term_code},
            request=request,
        )

    return term


# ---------------------------------------------------------------------------
# Protokol
# ---------------------------------------------------------------------------

def import_protocol(protocol, items_file, exemptions_file, actor, request):
    item_rows = read_csv(
        items_file, ["sira", "ders_kodu", "ders_adi", "akts", "tur"]
    )
    exemption_rows = (
        read_csv(
            exemptions_file,
            ["dipnot", "anadal_ders_kodu", "anadal_ders_adi", "muaf_ders_kodu"],
        )
        if exemptions_file
        else []
    )
    errors = []

    if protocol.items.exists():
        errors.append(
            "Bu protokolün ders listesi zaten var. Değişiklik için yeni "
            "sürüm olarak yeni bir protokol oluşturun."
        )

    parsed_items = []

    for line, row in item_rows:
        kind = _upper_tr(row.get("tur"))
        ects = _decimal(row.get("akts", ""), "akts", errors, line)

        try:
            order = int(row.get("sira", ""))
        except ValueError:
            errors.append(f"Satır {line}: 'sira' tam sayı olmalı.")
            continue

        if kind not in ("ZORUNLU", "SECMELI_YUVA"):
            errors.append(
                f"Satır {line}: 'tur' ZORUNLU veya SECMELI_YUVA olmalı."
            )
            continue

        if kind == "ZORUNLU" and not row.get("ders_kodu"):
            errors.append(f"Satır {line}: zorunlu derste ders kodu gerekli.")
            continue

        parsed_items.append({
            "order": order,
            "code": row.get("ders_kodu", ""),
            "name": row.get("ders_adi", ""),
            "ects": ects,
            "slot": kind != "ZORUNLU",
            "footnotes": row.get("dipnot", ""),
        })

    parsed_exemptions = []

    for line, row in exemption_rows:
        footnote = row.get("dipnot", "")
        restriction = row.get("kisit", "")
        group = ""
        other = re.findall(r"dipnot\s*(\d+)", restriction, re.IGNORECASE)

        if other:
            group = "-".join(sorted({footnote, *other}, key=int))

        if not row.get("muaf_ders_kodu"):
            errors.append(f"Satır {line}: muaf ders kodu gerekli.")
            continue

        parsed_exemptions.append({
            "footnote": footnote,
            "source_code": row.get("anadal_ders_kodu", ""),
            "source_name": row.get("anadal_ders_adi", ""),
            "source_note": row.get("anadal_ders_yeri", ""),
            "target_code": row.get("muaf_ders_kodu", ""),
            "target_name": row.get("muaf_ders_adi", ""),
            "group": group,
        })

    if errors:
        raise CsvError(errors)

    created_courses = []

    def course_for(code, name, ects):
        course = Course.objects.filter(course_code=code).first()

        if course is None:
            course = Course.objects.create(
                course_code=code,
                course_name=name or code,
                ects=ects or 0,
            )
            created_courses.append(code)

        return course

    with transaction.atomic():
        for item in parsed_items:
            ProtocolItem.objects.create(
                protocol=protocol,
                order=item["order"],
                course=(
                    None
                    if item["slot"]
                    else course_for(item["code"], item["name"], item["ects"])
                ),
                slot_label=item["name"] if item["slot"] else "",
                ects=item["ects"],
                footnotes=item["footnotes"],
            )

        for exemption in parsed_exemptions:
            ProtocolExemption.objects.create(
                protocol=protocol,
                footnote_no=exemption["footnote"],
                source_course_code=exemption["source_code"],
                source_course_name=exemption["source_name"],
                source_note=exemption["source_note"],
                exempted_course=course_for(
                    exemption["target_code"],
                    exemption["target_name"],
                    Decimal("4"),
                ),
                exclusive_group=exemption["group"],
            )

        log_action(
            actor=actor,
            action="CREATE",
            instance=protocol,
            summary=f"{protocol.code} protokolüne CSV ile ders listesi aktarıldı.",
            new_values={
                "items": len(parsed_items),
                "exemptions": len(parsed_exemptions),
                "new_courses": created_courses,
            },
            request=request,
        )

    return {
        "items": len(parsed_items),
        "exemptions": len(parsed_exemptions),
        "created_courses": created_courses,
    }


# ---------------------------------------------------------------------------
# Öğrenciler (geriye dönük giriş)
# ---------------------------------------------------------------------------

def _temporary_password():
    alphabet = string.ascii_letters + string.digits
    while True:
        password = (
            "".join(secrets.choice(alphabet) for _ in range(10))
            + secrets.choice("!?*#")
            + secrets.choice(string.digits)
        )
        try:
            validate_password(password)
            return password
        except ValidationError:
            continue


def import_students(uploaded_file, actor, request):
    User = get_user_model()
    rows = read_csv(
        uploaded_file,
        [
            "ogrenci_no", "ad", "soyad", "eposta", "kullanici_adi",
            "program", "kabul_yili", "kabul_donemi",
        ],
    )
    errors = []
    parsed = []
    seen_usernames = set()
    seen_numbers = set()

    for line, row in rows:
        username = row["kullanici_adi"]
        number = row["ogrenci_no"]
        program = PROGRAM_ALIASES.get(_upper_tr(row["program"]))
        term = TERM_ALIASES.get(_upper_tr(row["kabul_donemi"]))
        year = row["kabul_yili"]
        protocol_code = row.get("protokol_kodu", "")
        protocol = None

        if not re.fullmatch(r"\d{4}-\d{4}", year):
            errors.append(f"Satır {line}: kabul_yili 2025-2026 biçiminde olmalı.")
        if program is None:
            errors.append(f"Satır {line}: program CAP veya YDP olmalı.")
        if term is None:
            errors.append(f"Satır {line}: kabul_donemi GÜZ, BAHAR veya YAZ olmalı.")
        if not username or not number:
            errors.append(f"Satır {line}: kullanıcı adı ve öğrenci no gerekli.")
        if (
            username.lower() in seen_usernames
            or User.objects.filter(username__iexact=username).exists()
        ):
            errors.append(f"Satır {line}: '{username}' kullanıcı adı zaten var.")
        if (
            number in seen_numbers
            or StudentProfile.objects.filter(student_no=number).exists()
        ):
            errors.append(f"Satır {line}: {number} numaralı öğrenci zaten var.")
        if protocol_code:
            protocol = Protocol.objects.filter(code=protocol_code).first()
            if protocol is None:
                errors.append(f"Satır {line}: '{protocol_code}' protokolü bulunamadı.")

        seen_usernames.add(username.lower())
        seen_numbers.add(number)
        parsed.append((row, program, term, year, protocol))

    if errors:
        raise CsvError(errors)

    created = []

    with transaction.atomic():
        for row, program, term, year, protocol in parsed:
            password = _temporary_password()
            user = User.objects.create_user(
                username=row["kullanici_adi"],
                password=password,
                first_name=row["ad"],
                last_name=row["soyad"],
                email=row["eposta"],
                role="student",
                must_change_password=True,
            )
            profile = StudentProfile.objects.create(
                user=user,
                student_no=row["ogrenci_no"],
                program_type=program,
                acceptance_academic_year=year,
                acceptance_term=term,
            )

            if protocol:
                from .services import apply_protocol

                apply_protocol(
                    profile, protocol, actor,
                    "CSV ile toplu aktarım", request,
                )

            log_action(
                actor=actor,
                action="CREATE",
                instance=profile,
                summary="Öğrenci CSV ile toplu aktarıldı.",
                new_values={
                    "student_no": profile.student_no,
                    "program_type": program,
                    "acceptance": f"{year} {term}",
                },
                request=request,
            )
            created.append((profile, password))

    return created


# ---------------------------------------------------------------------------
# Geçmiş ders kayıtları
# ---------------------------------------------------------------------------

def import_attempts(uploaded_file, actor, request):
    rows = read_csv(
        uploaded_file,
        ["ogrenci_no", "ders_kodu", "akademik_yil", "donem", "durum"],
    )
    errors = []
    parsed = []

    for line, row in rows:
        student = StudentProfile.objects.filter(
            student_no=row["ogrenci_no"]
        ).first()
        course = Course.objects.filter(course_code=row["ders_kodu"]).first()
        term = TERM_ALIASES.get(_upper_tr(row["donem"]))
        status = STATUS_ALIASES.get(_upper_tr(row["durum"]))
        grade = None

        if student is None:
            errors.append(f"Satır {line}: {row['ogrenci_no']} numaralı öğrenci yok.")
        if course is None:
            errors.append(f"Satır {line}: {row['ders_kodu']} kodlu ders katalogda yok.")
        if term is None:
            errors.append(f"Satır {line}: dönem GÜZ, BAHAR veya YAZ olmalı.")
        if status is None:
            errors.append(f"Satır {line}: durum GEÇTİ, KALDI, MUAF veya ALINDI olmalı.")
        if not re.fullmatch(r"\d{4}-\d{4}", row["akademik_yil"]):
            errors.append(f"Satır {line}: akademik_yil 2025-2026 biçiminde olmalı.")
        if row.get("not"):
            grade = _decimal(row["not"], "not", errors, line)
            if grade is not None and not (0 <= grade <= 100):
                errors.append(f"Satır {line}: not 0-100 arasında olmalı.")

        parsed.append((student, course, row["akademik_yil"], term, status, grade))

    if errors:
        raise CsvError(errors)

    created_terms = []
    count = 0

    with transaction.atomic():
        for student, course, year, term_code, status, grade in parsed:
            term = _get_or_create_term(
                year, term_code, actor, request, created_terms
            )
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
            )
            log_action(
                actor=actor,
                action="CREATE",
                instance=attempt,
                summary="Geçmiş ders kaydı CSV ile aktarıldı.",
                new_values={
                    "student_no": student.student_no,
                    "course_code": course.course_code,
                    "term": str(term),
                    "academic_status": status,
                    "grade": str(grade) if grade is not None else None,
                },
                request=request,
            )
            count += 1

    return {"count": count, "created_terms": created_terms}

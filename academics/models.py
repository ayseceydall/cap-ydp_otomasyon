from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.models import Q

from students.models import StudentProfile


class Course(models.Model):

    course_code = models.CharField(
        max_length=20,
        unique=True,
        verbose_name="Ders kodu",
    )

    course_name = models.CharField(
        max_length=200,
        verbose_name="Ders adı",
    )

    credit = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name="Kredi",
    )

    ects = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name="AKTS",
    )

    description = models.TextField(
        blank=True,
        verbose_name="Açıklama",
    )

    is_active = models.BooleanField(
        default=True,
        verbose_name="Aktif mi?",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Oluşturulma tarihi",
    )

    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Güncellenme tarihi",
    )

    def __str__(self):
        return f"{self.course_code} - {self.course_name}"

    class Meta:
        verbose_name = "Ders"
        verbose_name_plural = "Ders kataloğu"
        ordering = ["course_code"]


class AcademicTerm(models.Model):

    class TermType(models.TextChoices):
        FALL = "FALL", "Güz"
        SPRING = "SPRING", "Bahar"
        SUMMER = "SUMMER", "Yaz"

    academic_year = models.CharField(
        max_length=9,
        validators=[
            RegexValidator(
                regex=r"^\d{4}-\d{4}$",
                message="Akademik yıl 2025-2026 biçiminde olmalıdır.",
            )
        ],
        verbose_name="Akademik yıl",
        help_text="Örnek: 2025-2026",
    )

    term = models.CharField(
        max_length=6,
        choices=TermType.choices,
        verbose_name="Dönem",
    )

    starts_on = models.DateField(
        null=True,
        blank=True,
        verbose_name="Başlangıç tarihi",
    )

    ends_on = models.DateField(
        null=True,
        blank=True,
        verbose_name="Bitiş tarihi",
    )

    is_current = models.BooleanField(
        default=False,
        verbose_name="Aktif dönem mi?",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Oluşturulma tarihi",
    )

    def __str__(self):
        return f"{self.academic_year} {self.get_term_display()}"

    class Meta:
        verbose_name = "Akademik dönem"
        verbose_name_plural = "Akademik dönemler"

        constraints = [
            models.UniqueConstraint(
                fields=["academic_year", "term"],
                name="unique_academic_year_term",
            )
        ]

        ordering = ["-academic_year", "term"]


class StudentRequiredCourse(models.Model):

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Aktif"
        REMOVED = "REMOVED", "Listeden çıkarıldı"

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="required_courses",
        verbose_name="Öğrenci",
    )

    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="student_requirements",
        verbose_name="Ders",
        help_text="Seçmeli yuvalarda ders atanana kadar boş kalır.",
    )

    protocol_item = models.ForeignKey(
        "ProtocolItem",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="student_requirements",
        verbose_name="Protokol satırı",
    )

    slot_label = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Seçmeli yuva adı",
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name="Durum",
    )

    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="course_requirements_added",
        verbose_name="Ekleyen koordinatör",
    )

    added_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Eklenme tarihi",
    )

    added_reason = models.TextField(
        blank=True,
        verbose_name="Eklenme gerekçesi",
    )

    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="course_requirements_removed",
        verbose_name="Çıkaran koordinatör",
    )

    removed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Çıkarılma tarihi",
    )

    removed_reason = models.TextField(
        blank=True,
        verbose_name="Çıkarılma gerekçesi",
    )

    def __str__(self):
        return f"{self.student.student_no} - {self.display_name}"

    @property
    def display_name(self):
        if self.course_id:
            name = f"{self.course.course_code} - {self.course.course_name}"
            if self.slot_label:
                return f"{name} ({self.slot_label})"
            return name
        return self.slot_label or "Tanımsız ders"

    @property
    def ects(self):
        if self.course_id:
            return self.course.ects
        if self.protocol_item_id:
            return self.protocol_item.ects
        return 0

    @property
    def credit(self):
        return self.course.credit if self.course_id else 0

    class Meta:
        verbose_name = "Öğrencinin zorunlu dersi"
        verbose_name_plural = "Öğrenci ders listeleri"
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course"],
                condition=Q(status="ACTIVE"),
                name="unique_active_student_required_course",
            )
        ]


class CourseAttempt(models.Model):

    class AcademicStatus(models.TextChoices):
        PLANNED = "PLANNED", "Planlandı"
        TAKEN = "TAKEN", "Alındı"
        PASSED = "PASSED", "Geçti"
        FAILED = "FAILED", "Kaldı"
        EXEMPT = "EXEMPT", "Muaf"
        REMOVED = "REMOVED", "Çıkarıldı"

    class ApprovalStatus(models.TextChoices):
        PENDING = "PENDING", "Onay bekliyor"
        APPROVED = "APPROVED", "Onaylandı"
        REJECTED = "REJECTED", "Reddedildi"
        CANCELLED = "CANCELLED", "İptal edildi"

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="course_attempts",
        verbose_name="Öğrenci",
    )

    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="attempts",
        verbose_name="Ders",
    )

    term = models.ForeignKey(
        AcademicTerm,
        on_delete=models.PROTECT,
        related_name="course_attempts",
        verbose_name="Planlanan veya alınan dönem",
    )

    passed_term = models.ForeignKey(
        AcademicTerm,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="courses_passed_in_term",
        verbose_name="Geçtiği dönem",
    )

    grade = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Not",
    )

    academic_status = models.CharField(
        max_length=10,
        choices=AcademicStatus.choices,
        default=AcademicStatus.PLANNED,
        verbose_name="Ders durumu",
    )

    approval_status = models.CharField(
        max_length=10,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
        verbose_name="Onay durumu",
    )

    is_historical = models.BooleanField(
        default=False,
        verbose_name="Geçmiş dönem kaydı mı?",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_course_attempts",
        verbose_name="Kaydı oluşturan",
    )

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_course_attempts",
        verbose_name="İnceleyen koordinatör",
    )

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="İnceleme tarihi",
    )

    rejection_reason = models.TextField(
        blank=True,
        verbose_name="Ret gerekçesi",
    )

    cancellation_reason = models.TextField(
        blank=True,
        verbose_name="İptal gerekçesi",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Oluşturulma tarihi",
    )

    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Son güncellenme tarihi",
    )

    def __str__(self):
        return (
            f"{self.student.student_no} - "
            f"{self.course.course_code} - {self.term}"
        )

    class Meta:
        verbose_name = "Ders denemesi"
        verbose_name_plural = "Ders denemeleri"
        ordering = [
            "student__student_no",
            "term__academic_year",
            "course__course_code",
            "created_at",
        ]        


class GradeSubmission(models.Model):

    class ApprovalStatus(models.TextChoices):
        PENDING = "PENDING", "Onay bekliyor"
        APPROVED = "APPROVED", "Onaylandı"
        REJECTED = "REJECTED", "Reddedildi"
        SUPERSEDED = "SUPERSEDED", "Düzeltildi (geçersiz)"
        CANCELLED = "CANCELLED", "İptal edildi"

    class ResultStatus(models.TextChoices):
        PASSED = "PASSED", "Geçti"
        FAILED = "FAILED", "Kaldı"

    course_attempt = models.ForeignKey(
        CourseAttempt,
        on_delete=models.PROTECT,
        related_name="grade_submissions",
        verbose_name="Ders denemesi",
    )

    grade = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        verbose_name="Bildirilen not",
    )

    result_status = models.CharField(
        max_length=6,
        choices=ResultStatus.choices,
        null=True,
        blank=True,
        verbose_name="Koordinatörün belirlediği sonuç",
    )

    approval_status = models.CharField(
        max_length=10,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
        verbose_name="Not onay durumu",
    )

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="grade_submissions_sent",
        verbose_name="Gönderen öğrenci",
    )

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="grade_submissions_reviewed",
        verbose_name="İnceleyen koordinatör",
    )

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="İnceleme tarihi",
    )

    rejection_reason = models.TextField(
        blank=True,
        verbose_name="Ret gerekçesi",
    )

    corrects = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="corrections",
        verbose_name="Düzelttiği not kaydı",
    )

    correction_reason = models.TextField(
        blank=True,
        verbose_name="Düzeltme / iptal gerekçesi",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Gönderim tarihi",
    )

    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Güncellenme tarihi",
    )

    def __str__(self):
        return (
            f"{self.course_attempt.student.student_no} - "
            f"{self.course_attempt.course.course_code} - "
            f"{self.get_approval_status_display()}"
        )

    class Meta:
        verbose_name = "Not gönderimi"
        verbose_name_plural = "Not gönderimleri"
        ordering = ["-created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["course_attempt"],
                condition=models.Q(approval_status="PENDING"),
                name="one_pending_grade_per_attempt",
            ),
            models.UniqueConstraint(
                fields=["course_attempt"],
                condition=models.Q(approval_status="APPROVED"),
                name="one_approved_grade_per_attempt",
            ),
        ]


        
class AcademicRuleVersionQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError(
            "Akademik kural sürümleri değiştirilemez; yeni sürüm oluşturun."
        )

    def delete(self):
        raise ValidationError(
            "Akademik kural sürümleri silinemez."
        )


class AcademicRuleVersionManager(
    models.Manager.from_queryset(AcademicRuleVersionQuerySet)
):
    def effective_for(self, program_type, on_date):
        """Verilen tarihte ilgili program için geçerli kural sürümü."""
        return (
            self.filter(
                program_type=program_type,
                effective_from__lte=on_date,
            )
            .filter(
                Q(effective_to__isnull=True)
                | Q(effective_to__gte=on_date)
            )
            .order_by("-effective_from", "-created_at", "-pk")
            .first()
        )


class AcademicRuleVersion(models.Model):

    class ProgramType(models.TextChoices):
        CAP = "CAP", "Çift Ana Dal (ÇAP)"
        YDP = "YDP", "Yan Dal (YDP)"

    program_type = models.CharField(
        max_length=3,
        choices=ProgramType.choices,
        default=ProgramType.CAP,
        verbose_name="Program türü",
    )

    version_code = models.CharField(
        max_length=50,
        unique=True,
        verbose_name="Sürüm kodu",
        help_text="Örnek: CAP-2026-01",
    )

    title = models.CharField(
        max_length=200,
        verbose_name="Kural sürümünün adı",
    )

    effective_from = models.DateField(
        verbose_name="Geçerlilik başlangıcı",
    )

    effective_to = models.DateField(
        null=True,
        blank=True,
        verbose_name="Geçerlilik bitişi",
        help_text="Belirtilmezse bitiş tarihi henüz tanımlanmamıştır.",
    )

    rules = models.JSONField(
        default=dict,
        verbose_name="Kural değerleri",
        help_text=(
            "Her kural için değer ve dayanak yönerge maddesi: "
            '{"anahtar": {"value": "2.72", "article": "Md. 9(1)(e)"}}'
        ),
    )

    notes = models.TextField(
        blank=True,
        verbose_name="Açıklama ve dayanak",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_academic_rule_versions",
        verbose_name="Oluşturan kullanıcı",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Oluşturulma tarihi",
    )

    objects = AcademicRuleVersionManager()

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        verbose_name = "Akademik kural sürümü"
        verbose_name_plural = "Akademik kural sürümleri"

    def clean(self):
        super().clean()

        if (
            self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValidationError({
                "effective_to": (
                    "Geçerlilik bitişi, başlangıç tarihinden önce olamaz."
                )
            })

        if not isinstance(self.rules, dict):
            raise ValidationError({
                "rules": "Kural değerleri JSON nesnesi olmalıdır."
            })

        from .rules import definitions_for, parse_rule_value

        errors = []

        for definition in definitions_for(self.program_type):
            entry = self.rules.get(definition.key)

            if not isinstance(entry, dict):
                errors.append(f"{definition.label}: değer girilmemiş.")
                continue

            try:
                parse_rule_value(definition, entry.get("value"))
            except ValueError as error:
                errors.append(f"{definition.label}: {error}")

            if not str(entry.get("article", "")).strip():
                errors.append(
                    f"{definition.label}: yönerge maddesi girilmemiş."
                )

        if errors:
            raise ValidationError({"rules": errors})

    def save(self, *args, **kwargs):
        if (
            self.pk is not None
            and type(self).objects.filter(pk=self.pk).exists()
        ):
            raise ValidationError(
                "Mevcut kural sürümü değiştirilemez. Yeni sürüm oluşturun."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Akademik kural sürümleri silinemez."
        )

    def __str__(self):
        return f"{self.version_code} - {self.title}"

    def rule_rows(self):
        """Şablonlarda kullanmak için (tanım, değer, madde) listesi."""
        from .rules import definitions_for

        rows = []

        for definition in definitions_for(self.program_type):
            entry = (self.rules or {}).get(definition.key) or {}
            rows.append({
                "key": definition.key,
                "label": definition.label,
                "value": entry.get("value", ""),
                "article": entry.get("article", ""),
            })

        return rows



class ImmutableModel(models.Model):
    """Oluşturulduktan sonra değiştirilemeyen ve silinemeyen kayıtlar."""

    immutable_message = "Bu kayıt değiştirilemez."

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if (
            self.pk is not None
            and type(self).objects.filter(pk=self.pk).exists()
        ):
            raise ValidationError(self.immutable_message)

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Bu kayıt silinemez.")


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Bu kayıtlar değiştirilemez.")

    def delete(self):
        raise ValidationError("Bu kayıtlar silinemez.")


class GpaRecord(ImmutableModel):
    """
    Öğrencinin dönem sonu GANO bilgileri. Hatalı giriş silinmez; aynı
    dönem için gerekçeli yeni bir kayıt girilir ve en son kayıt geçerli
    sayılır.
    """

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="gpa_records",
        verbose_name="Öğrenci",
    )

    term = models.ForeignKey(
        AcademicTerm,
        on_delete=models.PROTECT,
        related_name="gpa_records",
        verbose_name="Dönem",
    )

    main_gpa = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(4)],
        verbose_name="Ana dal GANO",
    )

    program_gpa = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(4)],
        verbose_name="ÇAP/YDP GANO",
    )

    source = models.CharField(
        max_length=255,
        verbose_name="Kaynak belge",
        help_text="Örn. 2025-2026 Güz resmî transkript.",
    )

    correction_reason = models.TextField(
        blank=True,
        verbose_name="Düzeltme gerekçesi",
    )

    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="entered_gpa_records",
        verbose_name="Giren koordinatör",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Giriş tarihi",
    )

    immutable_message = (
        "GANO kayıtları değiştirilemez; düzeltme için yeni kayıt girin."
    )

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Dönem sonu GANO kaydı"
        verbose_name_plural = "Dönem sonu GANO kayıtları"

    def __str__(self):
        return f"{self.student.student_no} - {self.term} - {self.main_gpa}"


class RuleCheckRun(ImmutableModel):

    class Level(models.TextChoices):
        OK = "OK", "Uygun"
        INFO = "INFO", "Bilgi"
        WARNING = "WARNING", "Uyarı"
        CRITICAL = "CRITICAL", "Kritik"

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="rule_check_runs",
        verbose_name="Öğrenci",
    )

    rule_version = models.ForeignKey(
        AcademicRuleVersion,
        on_delete=models.PROTECT,
        related_name="check_runs",
        verbose_name="Kullanılan kural sürümü",
    )

    as_of = models.DateField(
        verbose_name="Kontrol tarihi",
    )

    overall_level = models.CharField(
        max_length=10,
        choices=Level.choices,
        verbose_name="Genel sonuç",
    )

    run_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="rule_check_runs",
        verbose_name="Kontrolü yapan",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Oluşturulma zamanı",
    )

    immutable_message = "Geçmiş kural kontrolleri değiştirilemez."

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "Kural kontrolü"
        verbose_name_plural = "Kural kontrolleri"

    def __str__(self):
        return (
            f"{self.student.student_no} - "
            f"{self.rule_version.version_code} - {self.as_of}"
        )


class RuleCheckResult(ImmutableModel):
    """Kontrol anındaki kural değeri ile birlikte saklanan sonuç."""

    run = models.ForeignKey(
        RuleCheckRun,
        on_delete=models.PROTECT,
        related_name="results",
        verbose_name="Kontrol",
    )

    rule_key = models.CharField(max_length=60, verbose_name="Kural")
    rule_label = models.CharField(max_length=200, verbose_name="Kural adı")
    article = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Yönerge maddesi",
    )
    rule_value = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Kontrol anındaki kural değeri",
    )
    observed_value = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Öğrencinin durumu",
    )
    level = models.CharField(
        max_length=10,
        choices=RuleCheckRun.Level.choices,
        verbose_name="Sonuç",
    )
    message = models.TextField(verbose_name="Açıklama")

    immutable_message = "Geçmiş kural kontrolleri değiştirilemez."

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["pk"]
        verbose_name = "Kural kontrolü sonucu"
        verbose_name_plural = "Kural kontrolü sonuçları"

    def __str__(self):
        return f"{self.rule_label}: {self.get_level_display()}"



class Protocol(models.Model):
    """
    Ana dal ile ÇAP/YDP programı arasındaki ders protokolü. Protokol
    değiştiğinde yeni sürüm olarak yeni protokol kaydı açılır; eski
    protokole bağlı öğrenciler etkilenmez.
    """

    code = models.CharField(
        max_length=50,
        unique=True,
        verbose_name="Protokol kodu",
        help_text="Örnek: EEM-BM-2026",
    )

    program_type = models.CharField(
        max_length=3,
        choices=AcademicRuleVersion.ProgramType.choices,
        default=AcademicRuleVersion.ProgramType.CAP,
        verbose_name="Program türü",
    )

    main_department = models.CharField(
        max_length=200,
        verbose_name="Ana dal bölümü",
    )

    program_department = models.CharField(
        max_length=200,
        verbose_name="ÇAP/YDP bölümü",
    )

    version_label = models.CharField(
        max_length=100,
        verbose_name="Protokol sürümü / tarihi",
    )

    notes = models.TextField(
        blank=True,
        verbose_name="Açıklama",
    )

    is_active = models.BooleanField(
        default=True,
        verbose_name="Yeni öğrencilere uygulanabilir mi?",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_protocols",
        verbose_name="Oluşturan",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Oluşturulma tarihi",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Ders protokolü"
        verbose_name_plural = "Ders protokolleri"

    def __str__(self):
        return f"{self.code} ({self.version_label})"

    @property
    def total_ects(self):
        return sum(item.ects for item in self.items.all())


class ProtocolItem(models.Model):

    protocol = models.ForeignKey(
        Protocol,
        on_delete=models.PROTECT,
        related_name="items",
        verbose_name="Protokol",
    )

    order = models.PositiveIntegerField(verbose_name="Sıra")

    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="protocol_items",
        verbose_name="Ders",
    )

    slot_label = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Seçmeli yuva adı",
    )

    ects = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        verbose_name="AKTS",
    )

    footnotes = models.CharField(
        max_length=50,
        blank=True,
        verbose_name="Dipnot numaraları",
        help_text="Birden fazlaysa noktalı virgülle: 4;5",
    )

    class Meta:
        ordering = ["protocol", "order"]
        verbose_name = "Protokol satırı"
        verbose_name_plural = "Protokol satırları"

    @property
    def is_elective_slot(self):
        return self.course_id is None

    @property
    def footnote_list(self):
        return [
            part.strip()
            for part in self.footnotes.replace(",", ";").split(";")
            if part.strip()
        ]

    @property
    def display_name(self):
        if self.course_id:
            return f"{self.course.course_code} - {self.course.course_name}"
        return self.slot_label

    def __str__(self):
        return f"{self.protocol.code} #{self.order} {self.display_name}"


class ProtocolExemption(models.Model):
    """Protokol dipnotundaki muafiyet: ana daldaki X dersi, Y dersinin yerine sayılır."""

    protocol = models.ForeignKey(
        Protocol,
        on_delete=models.PROTECT,
        related_name="exemptions",
        verbose_name="Protokol",
    )

    footnote_no = models.CharField(
        max_length=10,
        verbose_name="Dipnot no",
    )

    source_course_code = models.CharField(
        max_length=20,
        verbose_name="Ana daldaki dersin kodu",
    )

    source_course_name = models.CharField(
        max_length=200,
        verbose_name="Ana daldaki dersin adı",
    )

    source_note = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Ana daldaki yeri",
    )

    exempted_course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="protocol_exemptions",
        verbose_name="Muaf sayılan ders",
    )

    exclusive_group = models.CharField(
        max_length=50,
        blank=True,
        verbose_name="Birlikte kullanılamayan grup",
        help_text="Aynı grup adını taşıyan dipnotlardan yalnızca biri kullanılabilir.",
    )

    class Meta:
        ordering = ["protocol", "footnote_no"]
        verbose_name = "Dipnot muafiyeti"
        verbose_name_plural = "Dipnot muafiyetleri"

    def __str__(self):
        return (
            f"Dipnot {self.footnote_no}: {self.source_course_code} → "
            f"{self.exempted_course.course_code}"
        )


class StudentExemption(ImmutableModel):
    """Öğrenciye uygulanan dipnot muafiyeti."""

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="exemptions",
        verbose_name="Öğrenci",
    )

    exemption = models.ForeignKey(
        ProtocolExemption,
        on_delete=models.PROTECT,
        related_name="applications",
        verbose_name="Dipnot",
    )

    course_attempt = models.OneToOneField(
        CourseAttempt,
        on_delete=models.PROTECT,
        related_name="exemption_record",
        verbose_name="Muafiyet kaydı",
    )

    reason = models.TextField(verbose_name="Gerekçe / dayanak")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="Uygulayan",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Uygulanan muafiyet"
        verbose_name_plural = "Uygulanan muafiyetler"


class StudentDecision(ImmutableModel):
    """
    Koordinatörün verdiği karar. Sistem uyarır; karar her zaman
    gerekçesiyle koordinatör tarafından girilir ve değiştirilemez.
    """

    class DecisionType(models.TextChoices):
        GRADUATION = "GRADUATION", "Mezuniyet (çift ana dal diploması)"
        CERTIFICATE = "CERTIFICATE", "Yan dal sertifikası"
        DISMISSAL = "DISMISSAL", "Kayıt silme"
        WITHDRAWAL = "WITHDRAWAL", "Kendi isteğiyle ayrılma"

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="decisions",
        verbose_name="Öğrenci",
    )

    decision_type = models.CharField(
        max_length=20,
        choices=DecisionType.choices,
        verbose_name="Karar türü",
    )

    decision_date = models.DateField(verbose_name="Karar tarihi")

    reference = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Yönetim kurulu karar no",
    )

    reason = models.TextField(verbose_name="Gerekçe")

    check_run = models.ForeignKey(
        RuleCheckRun,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decisions",
        verbose_name="Dayanak kural kontrolü",
    )

    previous_status = models.CharField(
        max_length=25,
        verbose_name="Önceki öğrenci durumu",
    )

    new_status = models.CharField(
        max_length=25,
        verbose_name="Yeni öğrenci durumu",
    )

    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_decisions",
        verbose_name="Kararı giren",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    immutable_message = "Kararlar değiştirilemez."

    objects = ImmutableQuerySet.as_manager()

    STATUS_BY_TYPE = {
        "GRADUATION": "GRADUATED",
        "CERTIFICATE": "CERTIFICATE_COMPLETED",
        "DISMISSAL": "CANCELLED",
        "WITHDRAWAL": "CANCELLED",
    }

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Öğrenci kararı"
        verbose_name_plural = "Öğrenci kararları"

    def __str__(self):
        return f"{self.student.student_no} - {self.get_decision_type_display()}"


class CoordinatorNoteQuerySet(ImmutableQuerySet):
    pass


class CoordinatorNote(ImmutableModel):
    """
    Koordinatörün öğrenci kartına eklediği iç not. Öğrenci bu notları
    görmez; bölüm başkanı izleyebilir. Notlar silinmez ve değiştirilmez,
    düzeltme yeni not eklenerek yapılır.
    """

    immutable_message = "Koordinatör notları değiştirilemez."

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="coordinator_notes",
        verbose_name="Öğrenci",
    )
    text = models.TextField(verbose_name="Not")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="Yazan",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Tarih",
    )

    objects = CoordinatorNoteQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Koordinatör notu"
        verbose_name_plural = "Koordinatör notları"

    def __str__(self):
        return f"{self.student.student_no} - {self.created_at:%d.%m.%Y}"


class CourseRequest(models.Model):
    """Öğrencinin katalogda olmayan bir ders için koordinatöre talebi."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Onay bekliyor"
        APPROVED = "APPROVED", "Kataloğa eklendi"
        REJECTED = "REJECTED", "Reddedildi"

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="course_requests",
        verbose_name="Öğrenci",
    )
    course_code = models.CharField(
        max_length=20,
        validators=[RegexValidator(
            r"^[A-Za-z0-9 .\-]+$",
            "Ders kodu yalnızca harf, rakam, boşluk, nokta ve tire içerebilir.",
        )],
        verbose_name="Ders kodu",
    )
    course_name = models.CharField(max_length=200, verbose_name="Ders adı")
    credit = models.DecimalField(
        max_digits=5, decimal_places=2, default=0,
        validators=[MinValueValidator(0), MaxValueValidator(60)],
        verbose_name="Kredi",
    )
    ects = models.DecimalField(
        max_digits=5, decimal_places=2, default=0,
        validators=[MinValueValidator(0), MaxValueValidator(60)],
        verbose_name="AKTS",
    )
    explanation = models.TextField(
        verbose_name="Açıklama (dersin hangi bölümde verildiği, neden gerektiği)",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="Durum",
    )
    decision_reason = models.TextField(blank=True, verbose_name="Koordinatör açıklaması")
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True, blank=True,
        related_name="+",
        verbose_name="Karar veren",
    )
    decided_at = models.DateTimeField(null=True, blank=True, verbose_name="Karar tarihi")
    created_course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        null=True, blank=True,
        related_name="requests",
        verbose_name="Kataloğa eklenen ders",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Talep tarihi")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Ders kataloğu talebi"
        verbose_name_plural = "Ders kataloğu talepleri"

    def delete(self, *args, **kwargs):
        raise ValidationError("Ders talepleri silinemez.")

    def __str__(self):
        return f"{self.student.student_no} - {self.course_code}"

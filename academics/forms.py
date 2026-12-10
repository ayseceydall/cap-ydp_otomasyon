from django import forms

from .models import (
    AcademicRuleVersion,
    Course,
    AcademicTerm,
    CoordinatorNote,
    CourseRequest,
    GpaRecord,
    CourseAttempt,
    GradeSubmission,
    Protocol,
    ProtocolExemption,
    StudentDecision,
)


class CourseAttemptCreateForm(forms.ModelForm):

    class Meta:
        model = CourseAttempt
        fields = ["course", "term"]
        labels = {
            "course": "Ders",
            "term": "Akademik dönem",
        }

    def __init__(self, *args, student=None, **kwargs):
        self.student = student
        super().__init__(*args, **kwargs)

        self.fields["course"].queryset = Course.objects.filter(
            is_active=True
        ).order_by("course_code")

        self.fields["term"].queryset = AcademicTerm.objects.order_by(
            "-academic_year",
            "term",
        )

    def clean(self):
        cleaned_data = super().clean()

        course = cleaned_data.get("course")
        term = cleaned_data.get("term")

        if self.student and course and term:
            existing = CourseAttempt.objects.filter(
                student=self.student,
                course=course,
                term=term,
            ).exclude(
                approval_status__in=[
                    CourseAttempt.ApprovalStatus.REJECTED,
                    CourseAttempt.ApprovalStatus.CANCELLED,
                ]
            )

            if existing.exists():
                self.add_error(
                    "course",
                    "Bu ders bu dönem için zaten kayıtlı "
                    "veya onay bekliyor.",
                )

        return cleaned_data

class GradeSubmissionForm(forms.ModelForm):

    course_attempt = forms.ModelChoiceField(
        queryset=CourseAttempt.objects.none(),
        label="Ders",
        empty_label="Ders seçiniz",
    )

    grade = forms.DecimalField(
        label="Dönem sonu notu",
        min_value=0,
        max_value=100,
        max_digits=5,
        decimal_places=2,
        help_text="Notu 0 ile 100 arasında giriniz.",
    )

    class Meta:
        model = GradeSubmission
        fields = ["course_attempt", "grade"]

    def __init__(
        self,
        *args,
        student=None,
        eligible_attempts=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)

        if student is not None and eligible_attempts is not None:
            self.fields["course_attempt"].queryset = (
                eligible_attempts.filter(
                    student=student,
                    approval_status=(
                        CourseAttempt.ApprovalStatus.APPROVED
                    ),
                )
            )

class RuleVersionForm(forms.Form):
    """
    Yeni kural sürümü formu. Her kural için değer ve dayanak yönerge
    maddesi istenir. Mevcut sürümler değiştirilmez; her kayıt yeni bir
    sürüm oluşturur.
    """

    version_code = forms.CharField(
        label="Sürüm kodu",
        max_length=50,
        help_text="Örnek: CAP-2026-02",
    )

    title = forms.CharField(
        label="Sürüm adı",
        max_length=200,
    )

    effective_from = forms.DateField(
        label="Geçerlilik başlangıcı",
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    notes = forms.CharField(
        label="Değişiklik gerekçesi ve dayanak",
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Örn. senato kararı tarihi ve sayısı.",
    )

    def __init__(self, *args, program_type, base_version=None, **kwargs):
        super().__init__(*args, **kwargs)

        from .rules import definitions_for

        self.program_type = program_type
        self.definitions = definitions_for(program_type)
        base_rules = (base_version.rules if base_version else {}) or {}

        for definition in self.definitions:
            entry = base_rules.get(definition.key) or {}

            self.fields[f"value__{definition.key}"] = forms.CharField(
                label=definition.label,
                initial=entry.get("value", ""),
                help_text=definition.help_text,
                max_length=20,
            )
            self.fields[f"article__{definition.key}"] = forms.CharField(
                label="Yönerge maddesi",
                initial=entry.get("article", ""),
                max_length=100,
            )

    def rule_field_pairs(self):
        return [
            (
                self[f"value__{definition.key}"],
                self[f"article__{definition.key}"],
            )
            for definition in self.definitions
        ]

    def clean_version_code(self):
        code = self.cleaned_data["version_code"].strip()

        if AcademicRuleVersion.objects.filter(
            version_code__iexact=code
        ).exists():
            raise forms.ValidationError("Bu sürüm kodu zaten kullanılıyor.")

        return code

    def clean(self):
        cleaned = super().clean()

        from .rules import parse_rule_value

        rules = {}

        for definition in self.definitions:
            value_name = f"value__{definition.key}"
            raw = cleaned.get(value_name)

            if raw is None:
                continue

            try:
                value = parse_rule_value(definition, raw)
            except ValueError as error:
                self.add_error(value_name, str(error))
                continue

            rules[definition.key] = {
                "value": str(value),
                "article": cleaned.get(
                    f"article__{definition.key}", ""
                ).strip(),
            }

        cleaned["rules"] = rules
        return cleaned


class GpaRecordForm(forms.ModelForm):

    class Meta:
        model = GpaRecord
        fields = [
            "term",
            "main_gpa",
            "program_gpa",
            "source",
            "correction_reason",
        ]

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        self.student = student
        self.fields["term"].queryset = AcademicTerm.objects.order_by(
            "-academic_year",
            "-term",
        )

    def clean(self):
        cleaned = super().clean()
        term = cleaned.get("term")

        if (
            term
            and GpaRecord.objects.filter(
                student=self.student,
                term=term,
            ).exists()
            and not (cleaned.get("correction_reason") or "").strip()
        ):
            self.add_error(
                "correction_reason",
                "Bu dönem için GANO kaydı zaten var. Düzeltme yapıyorsan "
                "gerekçe yazmalısın; önceki kayıt silinmeden saklanır.",
            )

        return cleaned


# ---------------------------------------------------------------------------
# Koordinatör yönetim formları
# ---------------------------------------------------------------------------

REASON_WIDGET = forms.Textarea(attrs={"rows": 3})


class ReasonForm(forms.Form):
    reason = forms.CharField(
        label="Gerekçe",
        widget=REASON_WIDGET,
        help_text="İşlem kaydına yazılır; bölüm başkanı görebilir.",
    )


class CourseForm(forms.ModelForm):

    change_reason = forms.CharField(
        label="Değişiklik gerekçesi",
        required=False,
        widget=REASON_WIDGET,
    )

    class Meta:
        model = Course
        fields = [
            "course_code",
            "course_name",
            "credit",
            "ects",
            "description",
            "is_active",
        ]
        labels = {"is_active": "Aktif (yeni kayıtlarda seçilebilir)"}

    def clean(self):
        cleaned = super().clean()

        if self.instance.pk and not (
            cleaned.get("change_reason") or ""
        ).strip():
            self.add_error(
                "change_reason",
                "Mevcut bir dersi değiştirirken gerekçe yazmalısın.",
            )

        return cleaned


class AcademicTermForm(forms.ModelForm):

    class Meta:
        model = AcademicTerm
        fields = ["academic_year", "term", "starts_on", "ends_on", "is_current"]
        widgets = {
            "starts_on": forms.DateInput(attrs={"type": "date"}),
            "ends_on": forms.DateInput(attrs={"type": "date"}),
        }


class ProtocolForm(forms.ModelForm):

    class Meta:
        model = Protocol
        fields = [
            "code",
            "program_type",
            "main_department",
            "program_department",
            "version_label",
            "notes",
            "is_active",
        ]


class ProtocolImportForm(forms.Form):
    items_file = forms.FileField(
        label="Ders listesi (CSV)",
        help_text=(
            "Sütunlar: sira, ders_kodu, ders_adi, akts, tur "
            "(ZORUNLU / SECMELI_YUVA), dipnot"
        ),
    )
    exemptions_file = forms.FileField(
        label="Dipnot muafiyetleri (CSV, isteğe bağlı)",
        required=False,
        help_text=(
            "Sütunlar: dipnot, anadal_ders_kodu, anadal_ders_adi, "
            "anadal_ders_yeri, muaf_ders_kodu, muaf_ders_adi, kisit"
        ),
    )


class CsvUploadForm(forms.Form):
    file = forms.FileField(label="CSV dosyası")


class ApplyProtocolForm(forms.Form):
    protocol = forms.ModelChoiceField(
        queryset=Protocol.objects.none(),
        label="Protokol",
    )
    reason = forms.CharField(label="Gerekçe", widget=REASON_WIDGET)

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["protocol"].queryset = Protocol.objects.filter(
            is_active=True,
            program_type=student.program_type,
        )


class RequiredCourseAddForm(forms.Form):
    course = forms.ModelChoiceField(
        queryset=Course.objects.filter(is_active=True),
        label="Eklenecek ders",
    )
    reason = forms.CharField(label="Gerekçe", widget=REASON_WIDGET)


class SlotAssignForm(forms.Form):
    course = forms.ModelChoiceField(
        queryset=Course.objects.filter(is_active=True),
        label="Yuvaya atanacak seçmeli ders",
    )
    reason = forms.CharField(label="Gerekçe", widget=REASON_WIDGET)


class ApplyExemptionForm(forms.Form):
    exemption = forms.ModelChoiceField(
        queryset=ProtocolExemption.objects.none(),
        label="Dipnot muafiyeti",
    )
    term = forms.ModelChoiceField(
        queryset=AcademicTerm.objects.all(),
        label="Ana dalda dersin başarıldığı dönem",
    )
    reason = forms.CharField(
        label="Gerekçe / dayanak",
        widget=REASON_WIDGET,
        help_text="Örn. Özel Şartlı Derslerin Muafiyeti formu, tarih.",
    )

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["exemption"].queryset = (
            ProtocolExemption.objects.filter(protocol=student.protocol)
            .select_related("exempted_course")
            if student.protocol_id
            else ProtocolExemption.objects.none()
        )
        self.fields["exemption"].label_from_instance = lambda e: (
            f"Dipnot {e.footnote_no}: {e.source_course_code} "
            f"{e.source_course_name} → {e.exempted_course}"
        )
        self.fields["term"].queryset = AcademicTerm.objects.order_by(
            "-academic_year", "-term"
        )


class CoordinatorAttemptForm(forms.Form):
    """Geçmişe dönük veya koordinatörün doğrudan girdiği ders kaydı."""

    STATUS_CHOICES = [
        ("PASSED", "Geçti"),
        ("FAILED", "Kaldı"),
        ("TAKEN", "Alındı (devam ediyor)"),
    ]

    course = forms.ModelChoiceField(
        queryset=Course.objects.all(),
        label="Ders",
    )
    term = forms.ModelChoiceField(
        queryset=AcademicTerm.objects.all(),
        label="Dönem",
    )
    academic_status = forms.ChoiceField(
        choices=STATUS_CHOICES,
        label="Durum",
    )
    grade = forms.DecimalField(
        label="Not (100 üzerinden)",
        required=False,
        min_value=0,
        max_value=100,
        decimal_places=2,
    )
    reason = forms.CharField(
        label="Gerekçe / kaynak",
        widget=REASON_WIDGET,
        help_text="Örn. 2024-2025 Güz resmî transkript.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["term"].queryset = AcademicTerm.objects.order_by(
            "-academic_year", "-term"
        )


class GradeCorrectionForm(forms.Form):
    grade = forms.DecimalField(
        label="Doğru not (100 üzerinden)",
        min_value=0,
        max_value=100,
        decimal_places=2,
    )
    result_status = forms.ChoiceField(
        choices=GradeSubmission.ResultStatus.choices,
        label="Sonuç",
    )
    reason = forms.CharField(label="Düzeltme gerekçesi", widget=REASON_WIDGET)


class DecisionForm(forms.Form):
    decision_type = forms.ChoiceField(
        choices=StudentDecision.DecisionType.choices,
        label="Karar türü",
    )
    decision_date = forms.DateField(
        label="Karar tarihi",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    reference = forms.CharField(
        label="Yönetim kurulu karar no",
        required=False,
        max_length=100,
    )
    reason = forms.CharField(label="Gerekçe", widget=REASON_WIDGET)

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        self.student = student

    def clean_decision_type(self):
        value = self.cleaned_data["decision_type"]

        if value == "GRADUATION" and self.student.program_type != "CAP":
            raise forms.ValidationError(
                "Mezuniyet kararı yalnızca çift ana dal öğrencileri içindir."
            )

        if value == "CERTIFICATE" and self.student.program_type != "YDP":
            raise forms.ValidationError(
                "Sertifika kararı yalnızca yan dal öğrencileri içindir."
            )

        return value


class CoordinatorNoteForm(forms.ModelForm):

    class Meta:
        model = CoordinatorNote
        fields = ["text"]
        labels = {"text": "Yeni not (öğrenci görmez)"}
        widgets = {"text": forms.Textarea(attrs={"rows": 3})}

    def clean_text(self):
        text = self.cleaned_data["text"].strip()
        if not text:
            raise forms.ValidationError("Not boş olamaz.")
        return text


class CourseRequestForm(forms.ModelForm):

    class Meta:
        model = CourseRequest
        fields = ["course_code", "course_name", "credit", "ects", "explanation"]
        widgets = {"explanation": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, student=None, **kwargs):
        self.student = student
        super().__init__(*args, **kwargs)

    def clean_course_code(self):
        code = " ".join(self.cleaned_data["course_code"].split()).upper()
        if Course.objects.filter(course_code__iexact=code).exists():
            raise forms.ValidationError(
                "Bu ders katalogda zaten var. Derslerim sayfasından "
                "'Ders kaydı oluştur' ile seçebilirsin."
            )
        if self.student and CourseRequest.objects.filter(
            student=self.student,
            course_code__iexact=code,
            status=CourseRequest.Status.PENDING,
        ).exists():
            raise forms.ValidationError(
                "Bu ders için onay bekleyen bir talebin zaten var."
            )
        return code

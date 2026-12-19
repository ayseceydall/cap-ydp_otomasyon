from datetime import datetime

from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from accounts.permissions import CHAIR, COORDINATOR, role_required

from .models import AuditLog


User = get_user_model()

MODEL_LABELS = {
    "students.StudentProfile": "Öğrenci",
    "academics.CourseAttempt": "Ders kaydı",
    "academics.GradeSubmission": "Not bildirimi",
    "academics.AcademicRuleVersion": "Kural sürümü",
    "academics.GpaRecord": "GANO kaydı",
    "academics.RuleCheckRun": "Kural kontrolü",
    "academics.Course": "Ders kataloğu",
    "academics.AcademicTerm": "Akademik dönem",
    "academics.StudentRequiredCourse": "Öğrenci ders listesi",
    "academics.Protocol": "Protokol",
    "academics.StudentDecision": "Karar",
    "academics.CoordinatorNote": "Koordinatör notu",
    "academics.CourseRequest": "Ders kataloğu talebi",
    "documents.StudentDocument": "Belge",
    "documents.DocumentRequest": "Belge isteği",
    "messaging.Message": "Mesaj",
}


FIELD_LABELS = {
    "academic_status": "Akademik durum",
    "first_name": "Ad",
    "last_name": "Soyad",
    "email": "E-posta",
    "acceptance_academic_year": "Kabul yılı",
    "acceptance_term": "Kabul dönemi",
    "academic_term": "Dönem",
    "academic_year": "Akademik yıl",
    "acceptance": "Kabul",
    "added_courses": "Eklenen ders sayısı",
    "approval_status": "Onay durumu",
    "as_of": "Kontrol tarihi",
    "attachment_name": "Ek dosya",
    "base_version": "Temel alınan sürüm",
    "course": "Ders",
    "course_code": "Ders kodu",
    "decision_date": "Karar tarihi",
    "document_type": "Belge türü",
    "due_date": "Son tarih",
    "effective_from": "Geçerlilik başlangıcı",
    "effective_to": "Geçerlilik bitişi",
    "exemptions": "Muafiyet sayısı",
    "gano": "GANO",
    "grade": "Not",
    "has_attachment": "Ek var mı",
    "items": "Ders satırı sayısı",
    "main_gpa": "Ana dal GANO",
    "new_courses": "Kataloğa yeni eklenen dersler",
    "overall_level": "Genel sonuç",
    "previous_version_id": "Önceki sürüm no",
    "program_gpa": "ÇAP/YDP GANO",
    "program_type": "Program",
    "protocol": "Protokol",
    "recipient": "Alıcı",
    "reference": "Karar sayısı",
    "result_status": "Sonuç",
    "rule_version": "Kural sürümü",
    "source": "Kaynak",
    "status": "Durum",
    "student_no": "Öğrenci no",
    "subject": "Konu",
    "term": "Dönem",
    "title": "Başlık",
    "version": "Sürüm",
    "version_code": "Sürüm kodu",
}

VALUE_LABELS = {
    "ACTIVE": "Aktif",
    "GRADUATED": "Mezun",
    "CERTIFICATE_COMPLETED": "Sertifika aldı",
    "CANCELLED": "İptal edildi",
    "REMOVED": "Listeden çıkarıldı",
    "PLANNED": "Planlandı",
    "TAKEN": "Alındı",
    "PASSED": "Geçti",
    "FAILED": "Kaldı",
    "EXEMPT": "Muaf",
    "PENDING": "Onay bekliyor",
    "APPROVED": "Onaylandı",
    "REJECTED": "Reddedildi",
    "SUPERSEDED": "Düzeltildi (geçersiz)",
    "OPEN": "Bekliyor",
    "FULFILLED": "Yüklendi",
    "OK": "Uygun",
    "INFO": "Bilgi",
    "WARNING": "Uyarı",
    "CRITICAL": "Kritik",
    "CAP": "Çift ana dal (ÇAP)",
    "YDP": "Yan dal (YDP)",
    "FALL": "Güz",
    "SPRING": "Bahar",
    "SUMMER": "Yaz",
    "GRADUATION": "Mezuniyet",
    "CERTIFICATE": "Yan dal sertifikası",
    "DISMISSAL": "Kayıt silme",
    "WITHDRAWAL": "Kendi isteğiyle ayrılma",
}


def _rule_labels():
    """Kural anahtarlarının Türkçe adları (ör. main_gpa_threshold)."""
    from academics.rules import definitions_for

    labels = {}
    for program_type in ("CAP", "YDP"):
        for definition in definitions_for(program_type):
            labels.setdefault(definition.key, definition.label)
    return labels


def _display_value(value):
    """Kayıttaki ham değeri kullanıcıya okunur biçimde gösterir."""
    if value is None or value == "":
        return "-"
    if value is True:
        return "Evet"
    if value is False:
        return "Hayır"
    if isinstance(value, (list, tuple)):
        return ", ".join(_display_value(v) for v in value) or "-"
    if isinstance(value, dict) and "value" in value:
        # Kural sürümü değeri: {"value": ..., "article": ...}
        shown = _display_value(value.get("value"))
        article = value.get("article")
        return f"{shown} ({article})" if article else shown
    if isinstance(value, dict):
        return ", ".join(
            f"{FIELD_LABELS.get(k, k)}: {_display_value(v)}"
            for k, v in value.items()
        ) or "-"
    text = str(value)
    if text in VALUE_LABELS:
        return VALUE_LABELS[text]
    # ISO tarih (YYYY-MM-DD) -> GG.AA.YYYY
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        parsed = _parse_date(text)
        if parsed:
            return parsed.strftime("%d.%m.%Y")
    return text


def _parse_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _changes(entry):
    """Eski ve yeni değerleri alan bazında yan yana getirir."""
    old = entry.old_values or {}
    new = entry.new_values or {}
    rows = []
    rule_labels = _rule_labels()

    for key in list(dict.fromkeys([*old.keys(), *new.keys()])):
        if key == "base_version" and key not in new:
            # Yeni sürümün hangi sürümden türetildiği bir değişiklik
            # değil, bilgi olarak gösterilir.
            rows.append({
                "field": FIELD_LABELS[key],
                "has_old": False,
                "old": "-",
                "new": _display_value(old.get(key)),
            })
            continue
        rows.append({
            "field": FIELD_LABELS.get(
                key, rule_labels.get(key, key.replace("_", " "))
            ),
            "has_old": key in old,
            "old": _display_value(old.get(key)),
            "new": _display_value(new.get(key)) if key in new else "-",
        })

    return rows


@role_required(COORDINATOR, CHAIR)
def audit_log_list(request):
    entries = AuditLog.objects.select_related("actor")

    action = request.GET.get("action", "")
    model = request.GET.get("model", "")
    actor = request.GET.get("actor", "")
    query = request.GET.get("q", "").strip()
    date_from = _parse_date(request.GET.get("from"))
    date_to = _parse_date(request.GET.get("to"))

    if action in AuditLog.Action.values:
        entries = entries.filter(action=action)

    if model in MODEL_LABELS:
        entries = entries.filter(model_label=model)

    if actor.isdigit():
        entries = entries.filter(actor_id=int(actor))

    if query:
        entries = entries.filter(
            Q(summary__icontains=query)
            | Q(reason__icontains=query)
            | Q(object_id=query)
        )

    if date_from:
        entries = entries.filter(created_at__date__gte=date_from)

    if date_to:
        entries = entries.filter(created_at__date__lte=date_to)

    page = Paginator(entries, 30).get_page(request.GET.get("page"))

    for entry in page.object_list:
        entry.model_name = MODEL_LABELS.get(
            entry.model_label, entry.model_label
        )
        entry.changes = _changes(entry)

    filters = request.GET.copy()
    filters.pop("page", None)

    return render(
        request,
        "auditlog/audit_log_list.html",
        {
            "page": page,
            "actions": AuditLog.Action.choices,
            "models": sorted(MODEL_LABELS.items(), key=lambda i: i[1]),
            "actors": User.objects.filter(
                audit_logs__isnull=False
            ).distinct().order_by("username"),
            "selected": {
                "action": action,
                "model": model,
                "actor": actor,
                "q": query,
                "from": request.GET.get("from", ""),
                "to": request.GET.get("to", ""),
            },
            "filter_query": filters.urlencode(),
        },
    )

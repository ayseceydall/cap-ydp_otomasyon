"""Koordinatörün katalog, protokol, öğrenci ders listesi ve karar ekranları."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.permissions import CHAIR, COORDINATOR, STUDENT, role_required
from accounts.notifications import notify
from auditlog.services import log_action
from students.models import StudentProfile

from . import services
from .csv_import import CsvError, import_attempts, import_protocol, import_students
from .forms import (
    AcademicTermForm,
    ApplyExemptionForm,
    ApplyProtocolForm,
    CoordinatorAttemptForm,
    CoordinatorNoteForm,
    CourseForm,
    CourseRequestForm,
    CsvUploadForm,
    DecisionForm,
    GradeCorrectionForm,
    ProtocolForm,
    ProtocolImportForm,
    ReasonForm,
    RequiredCourseAddForm,
    SlotAssignForm,
)
from .models import (
    AcademicTerm,
    CoordinatorNote,
    Course,
    CourseRequest,
    CourseAttempt,
    GradeSubmission,
    Protocol,
    StudentDecision,
    StudentRequiredCourse,
)
from .progress import compute_progress


def _resolve(target):
    if not target:
        return None
    if isinstance(target, tuple):
        return reverse(target[0], args=target[1:])
    if target.startswith("/"):
        return target
    return reverse(target)


def _form_page(request, form, title, description="", back_url=None, submit="Kaydet"):
    back_url = _resolve(back_url)
    return render(
        request,
        "academics/simple_form.html",
        {
            "form": form,
            "title": title,
            "description": description,
            "back_url": back_url,
            "submit_label": submit,
        },
    )


def _serializable(data):
    return {
        key: (str(value) if value is not None else None)
        for key, value in data.items()
    }


# ---------------------------------------------------------------------------
# Ders kataloğu ve dönemler
# ---------------------------------------------------------------------------

@role_required(COORDINATOR, CHAIR)
def course_catalog(request):
    query = request.GET.get("q", "").strip()
    courses = Course.objects.all()

    if query:
        courses = courses.filter(course_code__icontains=query) | courses.filter(
            course_name__icontains=query
        )

    return render(
        request,
        "academics/course_catalog.html",
        {"courses": courses, "query": query},
    )


@role_required(COORDINATOR)
def course_edit(request, pk=None):
    course = get_object_or_404(Course, pk=pk) if pk else None
    old = _serializable(model_to_dict(course)) if course else {}
    form = CourseForm(request.POST or None, instance=course)

    if request.method == "POST" and form.is_valid():
        saved = form.save()
        new = _serializable(model_to_dict(saved))
        changed = {k: v for k, v in new.items() if old.get(k) != v}
        log_action(
            actor=request.user,
            action="UPDATE" if course else "CREATE",
            instance=saved,
            summary=(
                f"Ders kataloğu güncellendi: {saved.course_code}"
                if course
                else f"Kataloğa ders eklendi: {saved.course_code}"
            ),
            old_values={k: old.get(k) for k in changed} if course else {},
            new_values=changed,
            reason=form.cleaned_data.get("change_reason", ""),
            request=request,
        )
        messages.success(request, "Ders kaydedildi.")
        return redirect("course_catalog")

    return _form_page(
        request,
        form,
        f"Dersi düzenle: {course.course_code}" if course else "Kataloğa ders ekle",
        "Dersler silinmez; kullanılmayan dersin 'Aktif' işaretini kaldır.",
        back_url="course_catalog",
    )


@role_required(COORDINATOR, CHAIR)
def term_list(request):
    return render(
        request,
        "academics/term_list.html",
        {"terms": AcademicTerm.objects.order_by("-academic_year", "-term")},
    )


@role_required(COORDINATOR)
def term_edit(request, pk=None):
    term = get_object_or_404(AcademicTerm, pk=pk) if pk else None
    old = _serializable(model_to_dict(term)) if term else {}
    form = AcademicTermForm(request.POST or None, instance=term)

    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            saved = form.save()

            if saved.is_current:
                AcademicTerm.objects.exclude(pk=saved.pk).filter(
                    is_current=True
                ).update(is_current=False)

            new = _serializable(model_to_dict(saved))
            log_action(
                actor=request.user,
                action="UPDATE" if term else "CREATE",
                instance=saved,
                summary=f"Akademik dönem kaydedildi: {saved}",
                old_values=old,
                new_values=new,
                request=request,
            )
        messages.success(request, "Dönem kaydedildi.")
        return redirect("term_list")

    return _form_page(
        request, form,
        f"Dönemi düzenle: {term}" if term else "Yeni akademik dönem",
        "Aktif dönem işaretlenirse diğer dönemlerin işareti kaldırılır.",
        back_url="term_list",
    )


# ---------------------------------------------------------------------------
# Protokoller
# ---------------------------------------------------------------------------

@role_required(COORDINATOR, CHAIR)
def protocol_list(request):
    return render(
        request,
        "academics/protocol_list.html",
        {"protocols": Protocol.objects.prefetch_related("items", "students")},
    )


@role_required(COORDINATOR, CHAIR)
def protocol_detail(request, pk):
    protocol = get_object_or_404(Protocol, pk=pk)
    return render(
        request,
        "academics/protocol_detail.html",
        {
            "protocol": protocol,
            "items": protocol.items.select_related("course"),
            "exemptions": protocol.exemptions.select_related("exempted_course"),
        },
    )


@role_required(COORDINATOR)
def protocol_create(request):
    form = ProtocolForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        protocol = form.save(commit=False)
        protocol.created_by = request.user
        protocol.save()
        log_action(
            actor=request.user,
            action="CREATE",
            instance=protocol,
            summary=f"Protokol oluşturuldu: {protocol.code}",
            new_values=_serializable(model_to_dict(protocol, exclude=["created_by"])),
            request=request,
        )
        messages.success(request, "Protokol oluşturuldu. Şimdi ders listesini aktar.")
        return redirect("protocol_import", pk=protocol.pk)

    return _form_page(
        request, form, "Yeni protokol",
        "Protokol değiştiğinde eskisini düzenlemek yerine yeni sürüm olarak "
        "yeni protokol oluştur; eski protokoldeki öğrenciler etkilenmez.",
        back_url="protocol_list",
    )


@role_required(COORDINATOR)
def protocol_import_view(request, pk):
    protocol = get_object_or_404(Protocol, pk=pk)
    form = ProtocolImportForm(request.POST or None, request.FILES or None)
    errors = []

    if request.method == "POST" and form.is_valid():
        try:
            result = import_protocol(
                protocol,
                form.cleaned_data["items_file"],
                form.cleaned_data.get("exemptions_file"),
                request.user,
                request,
            )
        except CsvError as error:
            errors = error.errors
        else:
            messages.success(
                request,
                f"{result['items']} satır ve {result['exemptions']} dipnot "
                f"aktarıldı. Kataloğa eklenen yeni ders: "
                f"{len(result['created_courses'])}.",
            )
            return redirect("protocol_detail", pk=protocol.pk)

    return render(
        request,
        "academics/csv_import.html",
        {
            "form": form,
            "errors": errors,
            "title": f"{protocol.code} ders listesini aktar",
            "back_url": _resolve("protocol_list"),
            "example": (
                "sira;ders_kodu;ders_adi;akts;tur;dipnot\n"
                "1;3301156;BİLGİSAYAR MÜHENDİSLİĞİNE GİRİŞ;4;ZORUNLU;\n"
                "11;;5. YARIYIL TEKNİK SEÇMELİ (1);4;SECMELI_YUVA;2"
            ),
        },
    )


# ---------------------------------------------------------------------------
# CSV ile toplu aktarım
# ---------------------------------------------------------------------------

@role_required(COORDINATOR)
def import_students_view(request):
    form = CsvUploadForm(request.POST or None, request.FILES or None)
    errors = []
    created = None

    if request.method == "POST" and form.is_valid():
        try:
            created = import_students(form.cleaned_data["file"], request.user, request)
        except CsvError as error:
            errors = error.errors

    return render(
        request,
        "academics/csv_import.html",
        {
            "form": form,
            "errors": errors,
            "created_students": created,
            "title": "Öğrencileri CSV ile aktar",
            "description": (
                "Sisteme daha önce kabul edilmiş öğrencileri toplu eklemek "
                "içindir. Her öğrenci için geçici parola üretilir ve yalnızca "
                "bu ekranda bir kez gösterilir."
            ),
            "back_url": _resolve("student_list"),
            "example": (
                "ogrenci_no;ad;soyad;eposta;kullanici_adi;program;kabul_yili;"
                "kabul_donemi;protokol_kodu\n"
                "223301001;Ayşe;Yılmaz;ayse@ogr.selcuk.edu.tr;ayse.yilmaz;CAP;"
                "2024-2025;GÜZ;EEM-BM-2026"
            ),
        },
    )


@role_required(COORDINATOR)
def import_attempts_view(request):
    form = CsvUploadForm(request.POST or None, request.FILES or None)
    errors = []

    if request.method == "POST" and form.is_valid():
        try:
            result = import_attempts(form.cleaned_data["file"], request.user, request)
        except CsvError as error:
            errors = error.errors
        else:
            messages.success(
                request,
                f"{result['count']} geçmiş ders kaydı aktarıldı."
                + (
                    f" Oluşturulan dönemler: {', '.join(result['created_terms'])}."
                    if result["created_terms"]
                    else ""
                ),
            )
            return redirect("student_list")

    return render(
        request,
        "academics/csv_import.html",
        {
            "form": form,
            "errors": errors,
            "title": "Geçmiş ders kayıtlarını CSV ile aktar",
            "description": (
                "Sisteme sonradan eklenen öğrencilerin önceki dönemlerde "
                "aldığı dersler içindir. Kayıtlar onaylı ve 'geçmiş kayıt' "
                "olarak eklenir."
            ),
            "back_url": _resolve("student_list"),
            "example": (
                "ogrenci_no;ders_kodu;akademik_yil;donem;durum;not\n"
                "223301001;3301454;2024-2025;GÜZ;GEÇTİ;78"
            ),
        },
    )


# ---------------------------------------------------------------------------
# Öğrencinin ders listesi, denemeleri, muafiyetleri
# ---------------------------------------------------------------------------

def _student(pk):
    return get_object_or_404(StudentProfile.objects.select_related("user"), pk=pk)


def _run_service(request, func, *args, success, redirect_to):
    try:
        func(*args)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return None
    messages.success(request, success)
    return redirect(*redirect_to)


@role_required(COORDINATOR)
def apply_protocol_view(request, pk):
    student = _student(pk)
    form = ApplyProtocolForm(request.POST or None, student=student)

    if request.method == "POST" and form.is_valid():
        added = services.apply_protocol(
            student, form.cleaned_data["protocol"], request.user,
            form.cleaned_data["reason"], request,
        )
        messages.success(request, f"Protokol uygulandı, {added} satır eklendi.")
        return redirect("student_overview", pk=student.pk)

    return _form_page(
        request, form, f"{student} için protokol uygula",
        "Protokoldeki zorunlu dersler ve seçmeli yuvalar öğrencinin listesine eklenir.",
        back_url=("student_overview", student.pk),
    )


@role_required(COORDINATOR)
def required_course_add(request, pk):
    student = _student(pk)
    form = RequiredCourseAddForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        response = _run_service(
            request, services.add_required_course,
            student, form.cleaned_data["course"], request.user,
            form.cleaned_data["reason"], request,
            success="Ders listeye eklendi.",
            redirect_to=("student_overview", student.pk),
        )
        if response:
            return response

    return _form_page(
        request, form, f"{student} ders listesine ders ekle",
        back_url=("student_overview", student.pk),
    )


@role_required(COORDINATOR)
def required_course_remove(request, pk, rid):
    student = _student(pk)
    requirement = get_object_or_404(StudentRequiredCourse, pk=rid, student=student)
    form = ReasonForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        response = _run_service(
            request, services.remove_required_course,
            requirement, request.user, form.cleaned_data["reason"], request,
            success="Ders listeden çıkarıldı (kayıt silinmedi).",
            redirect_to=("student_overview", student.pk),
        )
        if response:
            return response

    return _form_page(
        request, form, f"Listeden çıkar: {requirement.display_name}",
        "Satır silinmez; 'listeden çıkarıldı' olarak işaretlenir.",
        back_url=("student_overview", student.pk), submit="Listeden çıkar",
    )


@role_required(COORDINATOR)
def slot_assign(request, pk, rid):
    student = _student(pk)
    requirement = get_object_or_404(StudentRequiredCourse, pk=rid, student=student)
    form = SlotAssignForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        response = _run_service(
            request, services.assign_slot,
            requirement, form.cleaned_data["course"], request.user,
            form.cleaned_data["reason"], request,
            success="Seçmeli yuvaya ders atandı.",
            redirect_to=("student_overview", student.pk),
        )
        if response:
            return response

    return _form_page(
        request, form, f"Yuvaya ders ata: {requirement.slot_label}",
        back_url=("student_overview", student.pk),
    )


@role_required(COORDINATOR)
def exemption_apply(request, pk):
    student = _student(pk)
    form = ApplyExemptionForm(request.POST or None, student=student)

    if request.method == "POST" and form.is_valid():
        response = _run_service(
            request, services.apply_exemption,
            student, form.cleaned_data["exemption"], form.cleaned_data["term"],
            request.user, form.cleaned_data["reason"], request,
            success="Dipnot muafiyeti uygulandı.",
            redirect_to=("student_overview", student.pk),
        )
        if response:
            return response

    return _form_page(
        request, form, f"{student} için dipnot muafiyeti",
        "Birlikte kullanılamayan dipnotlar sistem tarafından engellenir.",
        back_url=("student_overview", student.pk),
    )


@role_required(COORDINATOR)
def coordinator_attempt_create(request, pk):
    student = _student(pk)
    form = CoordinatorAttemptForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        services.create_coordinator_attempt(
            student, data["course"], data["term"], data["academic_status"],
            data.get("grade"), request.user, data["reason"], request,
        )
        messages.success(request, "Ders kaydı eklendi.")
        return redirect("student_overview", pk=student.pk)

    return _form_page(
        request, form, f"{student} için ders kaydı gir",
        "Geçmiş dönemler veya düzeltme için kullanılır. Kayıt onaylı olarak "
        "eklenir ve değiştirilemez; hatalıysa iptal edilip yenisi girilir.",
        back_url=("student_overview", student.pk),
    )


@role_required(COORDINATOR, STUDENT)
def attempt_cancel(request, pk):
    attempt = get_object_or_404(
        CourseAttempt.objects.select_related("student__user", "course", "term"),
        pk=pk,
    )
    is_student = request.user.role == STUDENT

    if is_student and (
        attempt.student.user_id != request.user.pk
        or attempt.approval_status != CourseAttempt.ApprovalStatus.PENDING
    ):
        # Öğrenci yalnızca kendi, henüz onaylanmamış talebini geri çekebilir.
        raise PermissionDenied

    back = ("course_attempt_list",) if is_student else ("student_overview", attempt.student.pk)
    form = ReasonForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        response = _run_service(
            request, services.cancel_attempt,
            attempt, request.user, form.cleaned_data["reason"], request,
            success="Ders kaydı iptal edildi (kayıt silinmedi).",
            redirect_to=back,
        )
        if response:
            return response

    return _form_page(
        request, form,
        f"Ders kaydını iptal et: {attempt.course} ({attempt.term})",
        "Kayıt silinmez; 'İptal edildi' durumuna geçer ve gerekçesiyle saklanır.",
        back_url=back, submit="İptal et",
    )


@role_required(COORDINATOR)
def grade_correct(request, pk):
    submission = get_object_or_404(
        GradeSubmission.objects.select_related(
            "course_attempt__student", "course_attempt__course"
        ),
        pk=pk,
    )
    student = submission.course_attempt.student
    form = GradeCorrectionForm(
        request.POST or None,
        initial={"grade": submission.grade, "result_status": submission.result_status},
    )

    if request.method == "POST" and form.is_valid():
        response = _run_service(
            request, services.correct_grade,
            submission, form.cleaned_data["grade"],
            form.cleaned_data["result_status"], request.user,
            form.cleaned_data["reason"], request,
            success="Not düzeltildi. Eski not 'Düzeltildi' olarak saklandı.",
            redirect_to=("student_overview", student.pk),
        )
        if response:
            return response

    return _form_page(
        request, form,
        f"Onaylı notu düzelt: {submission.course_attempt.course}",
        f"Mevcut not: {submission.grade} ({submission.get_result_status_display()}).",
        back_url=("student_overview", student.pk),
    )


# ---------------------------------------------------------------------------
# Kararlar ve yazdırılabilir formlar
# ---------------------------------------------------------------------------

@role_required(COORDINATOR)
def decision_create(request, pk):
    student = _student(pk)
    form = DecisionForm(
        request.POST or None,
        student=student,
        initial={"decision_date": timezone.localdate()},
    )

    if request.method == "POST" and form.is_valid():
        try:
            decision = services.create_decision(
                student, form.cleaned_data, request.user, request
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Karar kaydedildi.")
            return redirect("decision_print", pk=decision.pk)

    latest_run = student.rule_check_runs.select_related("rule_version").first()
    description = (
        "Sistem yalnızca uyarır; kararı sen verirsin. Karar kaydedildikten "
        "sonra değiştirilemez ve öğrencinin durumu güncellenir."
    )
    if latest_run:
        description += (
            f" Son kural kontrolü: {latest_run.created_at:%d.%m.%Y}, "
            f"{latest_run.rule_version.version_code}, sonuç: "
            f"{latest_run.get_overall_level_display()}."
        )

    return _form_page(
        request, form, f"{student} için karar gir", description,
        back_url=("student_overview", student.pk), submit="Kararı kaydet",
    )


@role_required(COORDINATOR, CHAIR, STUDENT)
def decision_print(request, pk):
    decision = get_object_or_404(
        StudentDecision.objects.select_related(
            "student__user", "decided_by", "check_run__rule_version"
        ),
        pk=pk,
    )

    if request.user.role == STUDENT and decision.student.user_id != request.user.pk:
        raise PermissionDenied

    return render(
        request,
        "academics/print_decision.html",
        {
            "decision": decision,
            "student": decision.student,
            "progress": compute_progress(decision.student),
            "results": (
                decision.check_run.results.all() if decision.check_run else []
            ),
        },
    )


@role_required(COORDINATOR, CHAIR, STUDENT)
def protocol_form_print(request, pk):
    student = _student(pk)

    if request.user.role == STUDENT and student.user_id != request.user.pk:
        raise PermissionDenied

    return render(
        request,
        "academics/print_protocol_form.html",
        {
            "student": student,
            "progress": compute_progress(student),
            "exemptions": student.exemptions.select_related(
                "exemption__exempted_course"
            ),
            "today": timezone.localdate(),
        },
    )


# ---------------------------------------------------------------------------
# Koordinatör notları (öğrenci görmez)
# ---------------------------------------------------------------------------

@role_required(COORDINATOR)
def coordinator_note_add(request, pk):
    student = get_object_or_404(StudentProfile, pk=pk)
    form = CoordinatorNoteForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        note = CoordinatorNote.objects.create(
            student=student,
            text=form.cleaned_data["text"],
            created_by=request.user,
        )
        log_action(
            actor=request.user,
            action="CREATE",
            instance=note,
            summary=f"{student.student_no} kartına koordinatör notu eklendi.",
            request=request,
        )
        messages.success(request, "Not eklendi. Öğrenci bu notu görmez.")
        return redirect(reverse("student_overview", args=[student.pk]) + "#notlar")

    return _form_page(
        request,
        form,
        f"{student} için not ekle",
        "Notlar yalnızca koordinatör ve bölüm başkanı tarafından görülür. "
        "Notlar silinmez; düzeltmek için yeni not ekle.",
        back_url=reverse("student_overview", args=[student.pk]),
        submit="Notu kaydet",
    )


# ---------------------------------------------------------------------------
# Katalogda olmayan ders talepleri
# ---------------------------------------------------------------------------

@role_required(STUDENT)
def course_request_create(request):
    student = get_object_or_404(StudentProfile, user=request.user)
    form = CourseRequestForm(request.POST or None, student=student)

    if request.method == "POST" and form.is_valid():
        course_request = form.save(commit=False)
        course_request.student = student
        course_request.save()
        log_action(
            actor=request.user,
            action="CREATE",
            instance=course_request,
            summary=(
                f"{student.student_no} katalogda olmayan "
                f"{course_request.course_code} dersi için talep gönderdi."
            ),
            new_values={
                "course_code": course_request.course_code,
                "status": course_request.status,
            },
            reason=course_request.explanation,
            request=request,
        )
        messages.success(
            request,
            "Talebin koordinatöre iletildi. Ders kataloğa eklenince "
            "ders kaydında seçebileceksin.",
        )
        return redirect("course_request_list")

    return _form_page(
        request,
        form,
        "Katalogda olmayan ders için talep",
        "Almak istediğin ders katalogda yoksa bilgilerini yaz. Koordinatör "
        "dersi kataloğa eklerse ders kaydında seçebilirsin.",
        back_url="course_request_list",
        submit="Talebi gönder",
    )


@role_required(STUDENT, COORDINATOR, CHAIR)
def course_request_list(request):
    requests_qs = CourseRequest.objects.select_related(
        "student__user", "decided_by", "created_course"
    )
    if request.user.role == STUDENT:
        requests_qs = requests_qs.filter(student__user=request.user)

    return render(
        request,
        "academics/course_request_list.html",
        {
            "course_requests": requests_qs,
            "is_student": request.user.role == STUDENT,
            "can_decide": request.user.role == COORDINATOR,
        },
    )


@role_required(COORDINATOR)
def course_request_decide(request, pk):
    if request.method != "POST":
        return redirect("course_request_list")

    course_request = get_object_or_404(
        CourseRequest.objects.select_related("student__user"), pk=pk
    )
    if course_request.status != CourseRequest.Status.PENDING:
        messages.error(request, "Bu talep daha önce sonuçlandırılmış.")
        return redirect("course_request_list")

    action = request.POST.get("action")
    reason = request.POST.get("reason", "").strip()

    with transaction.atomic():
        if action == "approve":
            course, created = Course.objects.get_or_create(
                course_code=course_request.course_code,
                defaults={
                    "course_name": course_request.course_name,
                    "credit": course_request.credit,
                    "ects": course_request.ects,
                    "description": "Öğrenci talebiyle eklendi.",
                },
            )
            if created:
                log_action(
                    actor=request.user,
                    action="CREATE",
                    instance=course,
                    summary=f"Kataloğa ders eklendi (öğrenci talebi): {course.course_code}",
                    new_values={"course_code": course.course_code},
                    reason=reason,
                    request=request,
                )
            course_request.status = CourseRequest.Status.APPROVED
            course_request.created_course = course
        elif action == "reject":
            if not reason:
                messages.error(request, "Talebi reddetmek için gerekçe yazmalısın.")
                return redirect("course_request_list")
            course_request.status = CourseRequest.Status.REJECTED
        else:
            messages.error(request, "Geçersiz işlem.")
            return redirect("course_request_list")

        course_request.decision_reason = reason
        course_request.decided_by = request.user
        course_request.decided_at = timezone.now()
        course_request.save()
        log_action(
            actor=request.user,
            action="APPROVE" if action == "approve" else "REJECT",
            instance=course_request,
            summary=(
                f"{course_request.student.student_no} öğrencisinin "
                f"{course_request.course_code} ders talebi sonuçlandı."
            ),
            old_values={"status": "PENDING"},
            new_values={"status": course_request.status},
            reason=reason,
            request=request,
        )

    notify(
        course_request.student.user,
        "Ders talebin sonuçlandı",
        f"{course_request.course_code} dersi için talebin: "
        f"{course_request.get_status_display()}.",
    )
    messages.success(request, "Talep sonuçlandırıldı.")
    return redirect("course_request_list")

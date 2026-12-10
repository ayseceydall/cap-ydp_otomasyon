from accounts.permissions import CHAIR, COORDINATOR, STUDENT, role_required
from pathlib import Path

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.db.models import Q
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET

from students.models import StudentProfile
from accounts.notifications import notify

from .forms import DocumentRequestForm, StudentDocumentUploadForm
from .models import DocumentRequest, StudentDocument
from auditlog.services import log_action
from django.utils import timezone
from django.views.decorators.http import require_POST


@role_required(STUDENT, COORDINATOR, CHAIR)
def document_list(request):

    if request.user.role == "student":
        student = get_object_or_404(
            StudentProfile,
            user=request.user,
        )

        documents = StudentDocument.objects.filter(
            student=student
        )

    elif request.user.role in ("coordinator", "chair"):
        documents = StudentDocument.objects.all()

    else:
        raise PermissionDenied

    documents = documents.select_related(
        "student",
        "academic_term",
        "uploaded_by",
        "reviewed_by",
    ).order_by("-created_at")

    open_requests = DocumentRequest.objects.none()
    all_requests = DocumentRequest.objects.none()

    if request.user.role == "student":
        all_requests = DocumentRequest.objects.filter(
            student__user=request.user,
        ).select_related("academic_term", "fulfilled_document")
        open_requests = [
            req for req in all_requests
            if req.status == DocumentRequest.Status.OPEN
            or req.display_status.startswith("Reddedildi")
        ]

    return render(
        request,
        "documents/document_list.html",
        {
            "documents": documents,
            "open_requests": open_requests,
            "all_requests": all_requests,
        },
    )




@role_required(STUDENT)
def document_upload(request):

    student = get_object_or_404(
        StudentProfile,
        user=request.user,
    )

    if request.method == "POST":
        form = StudentDocumentUploadForm(
            request.POST,
            request.FILES,
        )

        if form.is_valid():
            document = form.save(commit=False)

            document.student = student
            document.uploaded_by = request.user
            document.status = StudentDocument.Status.PENDING

            previous_document = (
                StudentDocument.objects.filter(
                    student=student,
                    document_type=document.document_type,
                    academic_term=document.academic_term,
                )
                .order_by("-version", "-created_at")
                .first()
            )

            if previous_document:
                document.previous_version = previous_document
                document.version = previous_document.version + 1
            else:
                document.previous_version = None
                document.version = 1

            document.save()

            fulfilled = DocumentRequest.objects.filter(
                student=student,
                document_type=document.document_type,
            ).filter(
                Q(status=DocumentRequest.Status.OPEN)
                | Q(
                    status=DocumentRequest.Status.FULFILLED,
                    fulfilled_document__status=StudentDocument.Status.REJECTED,
                )
            )

            if document.academic_term_id:
                fulfilled = fulfilled.filter(
                    Q(academic_term=document.academic_term)
                    | Q(academic_term__isnull=True)
                )

            fulfilled.update(
                status=DocumentRequest.Status.FULFILLED,
                fulfilled_document=document,
            )

            log_action(
                actor=request.user,
                action="UPLOAD",
                instance=document,
                summary="Öğrenci belge yükledi.",
                new_values={
                    "document_type": document.document_type,
                    "academic_term": (
                        str(document.academic_term)
                        if document.academic_term
                        else ""
                    ),
                    "version": document.version,
                    "previous_version_id": (
                        previous_document.pk
                        if previous_document
                        else None
                    ),
                    "status": document.status,
                },
                request=request,
            )

            messages.success(
                request,
                (
                    f"Belgen yüklendi. "
                    f"Belge sürümü: {document.version}. "
                    "Koordinatörün incelemesine gönderildi."
                ),
            )

            return redirect("document_list")

    else:
        form = StudentDocumentUploadForm()

    return render(
        request,
        "documents/document_upload.html",
        {"form": form},
    )



@role_required(STUDENT, COORDINATOR, CHAIR)
@require_GET
def document_download(request, pk):

    document = get_object_or_404(
        StudentDocument,
        pk=pk,
    )

    if request.user.role == "student":
        if document.student.user_id != request.user.id:
            raise PermissionDenied

    elif request.user.role not in ("coordinator", "chair"):
        raise PermissionDenied

    if not document.file:
        raise Http404("Belge dosyası bulunamadı.")

    try:
        file_handle = document.file.open("rb")
    except (OSError, ValueError):
        raise Http404("Belge dosyası bulunamadı.")

    filename = Path(document.file.name).name

    return FileResponse(
        file_handle,
        as_attachment=True,
        filename=filename,
    )



@role_required(COORDINATOR)
def coordinator_document_list(request):

    documents = (
        StudentDocument.objects
        .select_related("student", "uploaded_by", "academic_term")
        .filter(status=StudentDocument.Status.PENDING)
        .order_by("created_at")
    )

    return render(
        request,
        "documents/coordinator_document_list.html",
        {"documents": documents},
    )


@role_required(COORDINATOR)
@require_POST
def decide_document(request, pk):

    document = get_object_or_404(
        StudentDocument,
        pk=pk,
    )

    if document.status != StudentDocument.Status.PENDING:
        messages.error(
            request,
            "Bu belge daha önce değerlendirilmiş.",
        )
        return redirect("coordinator_document_list")

    action = request.POST.get("action")
    reason = request.POST.get("rejection_reason", "").strip()

    if action == "approve":
        document.status = StudentDocument.Status.APPROVED
        document.rejection_reason = ""

    elif action == "reject":
        if not reason:
            messages.error(
                request,
                "Belgeyi reddetmek için gerekçe yazmalısın.",
            )
            return redirect("coordinator_document_list")

        document.status = StudentDocument.Status.REJECTED
        document.rejection_reason = reason

    else:
        messages.error(request, "Geçersiz işlem.")
        return redirect("coordinator_document_list")

    document.reviewed_by = request.user
    document.reviewed_at = timezone.now()

    document.save(
        update_fields=[
            "status",
            "rejection_reason",
            "reviewed_by",
            "reviewed_at",
        ]
    )

    log_action(
        actor=request.user,
        action=(
            "APPROVE"
            if action == "approve"
            else "REJECT"
        ),
        instance=document,
        summary=(
            "Belge onaylandı."
            if action == "approve"
            else "Belge reddedildi."
        ),
        old_values={
            "status": "PENDING",
        },
        new_values={
            "status": document.status,
            "document_type": document.document_type,
        },
        reason=document.rejection_reason,
        request=request,
    )

    messages.success(
        request,
        "Belge değerlendirmesi kaydedildi.",
    )

    return redirect("coordinator_document_list")



@role_required(COORDINATOR)
def document_request_create(request, student_pk):
    student = get_object_or_404(
        StudentProfile.objects.select_related("user"),
        pk=student_pk,
    )
    form = DocumentRequestForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        doc_request = form.save(commit=False)
        doc_request.student = student
        doc_request.requested_by = request.user
        doc_request.save()

        log_action(
            actor=request.user,
            action="CREATE",
            instance=doc_request,
            summary=f"{student.student_no} öğrencisinden belge istendi.",
            new_values={
                "document_type": doc_request.document_type,
                "academic_term": (
                    str(doc_request.academic_term)
                    if doc_request.academic_term
                    else None
                ),
                "due_date": (
                    doc_request.due_date.isoformat()
                    if doc_request.due_date
                    else None
                ),
            },
            reason=doc_request.note,
            request=request,
        )
        notify(
            student.user,
            "Yeni belge isteği",
            f"Koordinatör sizden '{doc_request.get_document_type_display()}' "
            "belgesini yüklemenizi istedi.",
        )
        messages.success(request, "Belge isteği öğrenciye iletildi.")
        return redirect("student_overview", pk=student.pk)

    return render(
        request,
        "academics/simple_form.html",
        {
            "form": form,
            "title": f"{student} öğrencisinden belge iste",
            "description": (
                "Öğrenci isteği Belgelerim sayfasında görür. İstenen türde "
                "belge yüklediğinde istek otomatik olarak kapanır."
            ),
            "back_url": reverse("student_overview", args=[student.pk]),
            "submit_label": "İsteği gönder",
        },
    )


@role_required(COORDINATOR)
def coordinator_document_upload(request, student_pk):
    """Koordinatör öğrenci kartına her türlü belgeyi yükleyebilir
    (ör. yönetim kurulu yazısı). Koordinatörün yüklediği belge onaylı
    olarak kaydedilir; aynı tür ve dönemdeki eski sürüm arşivde kalır."""
    student = get_object_or_404(
        StudentProfile.objects.select_related("user"),
        pk=student_pk,
    )
    form = StudentDocumentUploadForm(
        request.POST or None,
        request.FILES or None,
    )

    if request.method == "POST" and form.is_valid():
        document = form.save(commit=False)
        document.student = student
        document.uploaded_by = request.user
        document.status = StudentDocument.Status.APPROVED
        document.reviewed_by = request.user
        document.reviewed_at = timezone.now()

        previous_document = (
            StudentDocument.objects.filter(
                student=student,
                document_type=document.document_type,
                academic_term=document.academic_term,
            )
            .order_by("-version", "-created_at")
            .first()
        )
        document.previous_version = previous_document
        document.version = previous_document.version + 1 if previous_document else 1
        document.save()

        log_action(
            actor=request.user,
            action="UPLOAD",
            instance=document,
            summary=f"Koordinatör {student.student_no} kartına belge yükledi.",
            new_values={
                "document_type": document.document_type,
                "academic_term": (
                    str(document.academic_term) if document.academic_term else None
                ),
                "version": document.version,
                "status": document.status,
            },
            request=request,
        )
        messages.success(request, "Belge öğrencinin arşivine eklendi.")
        return redirect(
            reverse("student_overview", args=[student.pk]) + "#arsiv"
        )

    return render(
        request,
        "academics/simple_form.html",
        {
            "form": form,
            "title": f"{student} kartına belge yükle",
            "description": (
                "Yönetim kurulu yazısı gibi resmî belgeleri öğrencinin "
                "arşivine ekleyebilirsin. Yüklediğin belge onaylı sayılır. "
                "Aynı türde ve dönemde eski bir belge varsa silinmez, "
                "önceki sürüm olarak arşivde kalır. PDF, PNG veya JPG; en fazla 5 MB."
            ),
            "back_url": reverse("student_overview", args=[student.pk]),
            "submit_label": "Yükle",
            "multipart": True,
        },
    )

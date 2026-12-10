from django.db.models import Q

from .models import Message


def unread_message_count(request):
    """Menüdeki okunmamış mesaj, bekleyen belge isteği ve ders talebi sayaçları."""
    context = {
        "unread_message_count": 0,
        "open_document_request_count": 0,
        "pending_course_request_count": 0,
    }

    if not request.user.is_authenticated:
        return context

    role = getattr(request.user, "role", None)

    if role != "chair":
        context["unread_message_count"] = Message.objects.filter(
            recipient=request.user,
            read_at__isnull=True,
        ).count()

    if role == "student":
        from documents.models import DocumentRequest

        context["open_document_request_count"] = DocumentRequest.objects.filter(
            student__user=request.user,
        ).filter(
            Q(status=DocumentRequest.Status.OPEN)
            | Q(
                status=DocumentRequest.Status.FULFILLED,
                fulfilled_document__status="REJECTED",
            )
        ).count()

    if role == "coordinator":
        from academics.models import CourseRequest

        context["pending_course_request_count"] = CourseRequest.objects.filter(
            status=CourseRequest.Status.PENDING,
        ).count()

    return context

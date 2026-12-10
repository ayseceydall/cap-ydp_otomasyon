from django.urls import path

from . import manage_views as m
from . import views


urlpatterns = [
    path(
        "derslerim/",
        views.course_attempt_list,
        name="course_attempt_list",
    ),
    path(
        "derslerim/yeni/",
        views.course_attempt_create,
        name="course_attempt_create",
    ),


    path(
    "koordinator/onaylar/",
    views.coordinator_course_attempts,
    name="coordinator_course_attempts",
),
path(
    "koordinator/onaylar/<int:pk>/",
    views.decide_course_attempt,
    name="course_attempt_decide",
),

path(
    "notlarim/",
    views.grade_submission_list,
    name="grade_submission_list",
),
path(
    "notlarim/yeni/",
    views.grade_submission_create,
    name="grade_submission_create",
),


path(
    "koordinator/not-onaylari/",
    views.coordinator_grade_submissions,
    name="coordinator_grade_submissions",
),
path(
    "koordinator/not-onaylari/<int:pk>/",
    views.decide_grade_submission,
    name="decide_grade_submission",
),


path(
    "ilerlemem/",
    views.academic_progress,
    name="academic_progress",
),

    path(
        "kurallar/",
        views.rule_version_list,
        name="rule_version_list",
    ),
    path(
        "kurallar/<int:pk>/",
        views.rule_version_detail,
        name="rule_version_detail",
    ),
    path(
        "kurallar/yeni/<str:program_type>/",
        views.rule_version_create,
        name="rule_version_create",
    ),
    path(
        "ogrenci/<int:pk>/",
        views.student_overview,
        name="student_overview",
    ),
    path(
        "ogrenci/<int:pk>/gano/",
        views.gpa_record_create,
        name="gpa_record_create",
    ),
    path(
        "ogrenci/<int:pk>/kural-kontrolu/",
        views.rule_check_run,
        name="rule_check_run",
    ),
    path(
        "kontrol/<int:pk>/",
        views.rule_check_detail,
        name="rule_check_detail",
    ),
    # Katalog ve dönemler
    path("katalog/", m.course_catalog, name="course_catalog"),
    path("ders-talepleri/", m.course_request_list, name="course_request_list"),
    path("ders-talepleri/yeni/", m.course_request_create, name="course_request_create"),
    path("ders-talepleri/<int:pk>/karar/", m.course_request_decide, name="course_request_decide"),
    path("ogrenci/<int:pk>/not-ekle/", m.coordinator_note_add, name="coordinator_note_add"),
    path("katalog/yeni/", m.course_edit, name="course_create"),
    path("katalog/<int:pk>/duzenle/", m.course_edit, name="course_edit"),
    path("donemler/", m.term_list, name="term_list"),
    path("donemler/yeni/", m.term_edit, name="term_create"),
    path("donemler/<int:pk>/duzenle/", m.term_edit, name="term_edit"),
    # Protokoller
    path("protokoller/", m.protocol_list, name="protocol_list"),
    path("protokoller/yeni/", m.protocol_create, name="protocol_create"),
    path("protokoller/<int:pk>/", m.protocol_detail, name="protocol_detail"),
    path(
        "protokoller/<int:pk>/ice-aktar/",
        m.protocol_import_view,
        name="protocol_import",
    ),
    # Toplu aktarım
    path(
        "ice-aktar/ogrenciler/",
        m.import_students_view,
        name="import_students",
    ),
    path(
        "ice-aktar/ders-gecmisi/",
        m.import_attempts_view,
        name="import_attempts",
    ),
    # Öğrencinin ders listesi ve kayıtları
    path(
        "ogrenci/<int:pk>/protokol-uygula/",
        m.apply_protocol_view,
        name="apply_protocol",
    ),
    path(
        "ogrenci/<int:pk>/ders-ekle/",
        m.required_course_add,
        name="required_course_add",
    ),
    path(
        "ogrenci/<int:pk>/liste/<int:rid>/cikar/",
        m.required_course_remove,
        name="required_course_remove",
    ),
    path(
        "ogrenci/<int:pk>/liste/<int:rid>/yuva/",
        m.slot_assign,
        name="slot_assign",
    ),
    path(
        "ogrenci/<int:pk>/muafiyet/",
        m.exemption_apply,
        name="exemption_apply",
    ),
    path(
        "ogrenci/<int:pk>/ders-kaydi/",
        m.coordinator_attempt_create,
        name="coordinator_attempt_create",
    ),
    path(
        "ogrenci/<int:pk>/karar/",
        m.decision_create,
        name="decision_create",
    ),
    path(
        "ogrenci/<int:pk>/protokol-formu/",
        m.protocol_form_print,
        name="protocol_form_print",
    ),
    path("deneme/<int:pk>/iptal/", m.attempt_cancel, name="attempt_cancel"),
    path("not/<int:pk>/duzelt/", m.grade_correct, name="grade_correct"),
    path("karar/<int:pk>/", m.decision_print, name="decision_print"),
]

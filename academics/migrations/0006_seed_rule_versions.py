"""
Yönergelerden alınan ilk kural sürümleri.

Değerler kodda sabit değildir; bu kayıtlar yalnızca başlangıç verisidir.
Koordinatör "Kural ayarları" ekranından yeni sürüm oluşturarak değerleri
günceller. Mevcut kayıtlar değiştirilmez.
"""

import datetime

from django.db import migrations


CAP_ARTICLE = "ÇAP Yönergesi"
YDP_ARTICLE = "Yan Dal Yönergesi"

SEED_VERSIONS = [
    {
        "version_code": "CAP-2026-01",
        "program_type": "CAP",
        "title": "Selçuk Üniversitesi Çift Ana Dal Yönergesi",
        "effective_from": datetime.date(2026, 5, 20),
        "notes": (
            "Senato kararı 20/5/2026, 2026-20 (evrak 02.06.2026-"
            "E.1264957). Md. 9(1)(e)'deki '2.50'nin altına düşebilir' "
            "ifadesi '2.50'ye kadar düşebilir' olarak yorumlanmıştır; "
            "yorum öğretim üyesine bildirilmiştir."
        ),
        "rules": {
            "main_gpa_threshold": {
                "value": "2.72",
                "article": f"{CAP_ARTICLE} Md. 9(1)(e)",
            },
            "main_gpa_one_time_floor": {
                "value": "2.50",
                "article": f"{CAP_ARTICLE} Md. 9(1)(e)",
            },
            "max_main_gpa_drops": {
                "value": "1",
                "article": f"{CAP_ARTICLE} Md. 9(1)(e)",
            },
            "max_consecutive_terms_without_course": {
                "value": "2",
                "article": f"{CAP_ARTICLE} Md. 9(1)(d)",
            },
            "max_duration_years": {
                "value": "7",
                "article": (
                    f"{CAP_ARTICLE} Md. 8(1)(d); 2547 s. Kanun Md. 44(c)"
                ),
            },
            "min_main_gpa_for_diploma": {
                "value": "2.72",
                "article": f"{CAP_ARTICLE} Md. 8(1)(c)",
            },
        },
    },
    {
        "version_code": "YDP-2023-01",
        "program_type": "YDP",
        "title": "Selçuk Üniversitesi Yan Dal Yönergesi",
        "effective_from": datetime.date(2023, 10, 26),
        "notes": "Senato kararı 26/10/2023, 2023-131.",
        "rules": {
            "min_main_gpa_to_stay": {
                "value": "2.30",
                "article": f"{YDP_ARTICLE} Md. 7(5)",
            },
            "min_program_gpa": {
                "value": "2.00",
                "article": f"{YDP_ARTICLE} Md. 7(6)",
            },
            "max_terms_below_program_gpa": {
                "value": "2",
                "article": f"{YDP_ARTICLE} Md. 7(6)",
            },
            "max_consecutive_terms_without_course": {
                "value": "2",
                "article": f"{YDP_ARTICLE} Md. 7(4)",
            },
            "min_ects": {
                "value": "30",
                "article": f"{YDP_ARTICLE} Md. 5(1)(g)",
            },
            "min_course_count": {
                "value": "6",
                "article": f"{YDP_ARTICLE} Md. 5(1)(g)",
            },
            "min_program_gpa_for_certificate": {
                "value": "2.00",
                "article": f"{YDP_ARTICLE} Md. 7(8)",
            },
        },
    },
]


def seed(apps, schema_editor):
    AcademicRuleVersion = apps.get_model(
        "academics", "AcademicRuleVersion"
    )

    for data in SEED_VERSIONS:
        if AcademicRuleVersion.objects.filter(
            version_code=data["version_code"]
        ).exists():
            continue

        AcademicRuleVersion.objects.create(**data)


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0005_academicruleversion_program_type_and_more"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]

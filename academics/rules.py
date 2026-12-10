"""
Yönerge kurallarının tanımları ve kural kontrolü motoru.

Burada yalnızca kuralların *ne olduğu* (anahtar, açıklama, değer türü)
tanımlanır. Sayısal değerler koda yazılmaz; koordinatörün oluşturduğu
AcademicRuleVersion kayıtlarından okunur. Her kontrol, kullandığı kural
sürümüyle birlikte saklanır; yeni bir sürüm eski kontrolleri değiştirmez.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone


PROGRAM_CAP = "CAP"
PROGRAM_YDP = "YDP"


@dataclass(frozen=True)
class RuleDefinition:
    key: str
    label: str
    kind: str  # "decimal" veya "int"
    help_text: str = ""


RULE_DEFINITIONS = {
    PROGRAM_CAP: (
        RuleDefinition(
            "main_gpa_threshold",
            "Ana dal GANO alt sınırı",
            "decimal",
            "Yarıyıl sonunda ana dal GANO'su bu değerin altına düşerse "
            "uyarı üretilir.",
        ),
        RuleDefinition(
            "main_gpa_one_time_floor",
            "Bir defaya mahsus inilebilecek en düşük ana dal GANO",
            "decimal",
        ),
        RuleDefinition(
            "max_main_gpa_drops",
            "Alt sınırın altına izin verilen düşme sayısı",
            "int",
        ),
        RuleDefinition(
            "max_consecutive_terms_without_course",
            "Üst üste ders alınmayan en fazla dönem sayısı",
            "int",
            "Bu sayıya ulaşılırsa kayıt silme uyarısı üretilir.",
        ),
        RuleDefinition(
            "max_duration_years",
            "Azami öğrenim süresi (yıl)",
            "int",
        ),
        RuleDefinition(
            "min_main_gpa_for_diploma",
            "Çift ana dal diploması için ana dal mezuniyet GANO'su",
            "decimal",
        ),
    ),
    PROGRAM_YDP: (
        RuleDefinition(
            "min_main_gpa_to_stay",
            "Ana dal GANO alt sınırı",
            "decimal",
            "Yarıyıl sonunda bu değerin altına düşülürse kayıt silme "
            "uyarısı üretilir.",
        ),
        RuleDefinition(
            "min_program_gpa",
            "Yan dal GANO alt sınırı",
            "decimal",
        ),
        RuleDefinition(
            "max_terms_below_program_gpa",
            "Yan dal GANO'sunun üst üste alt sınırın altında kalabileceği "
            "dönem sayısı sınırı",
            "int",
        ),
        RuleDefinition(
            "max_consecutive_terms_without_course",
            "Üst üste ders alınmayan en fazla dönem sayısı",
            "int",
        ),
        RuleDefinition(
            "min_ects",
            "Sertifika için en az AKTS",
            "int",
        ),
        RuleDefinition(
            "min_course_count",
            "Sertifika için en az ders sayısı",
            "int",
        ),
        RuleDefinition(
            "min_program_gpa_for_certificate",
            "Sertifika için en düşük yan dal GANO'su",
            "decimal",
        ),
    ),
}


def definitions_for(program_type):
    return RULE_DEFINITIONS.get(program_type, ())


def parse_rule_value(definition, raw):
    """Kural değerini doğru türe çevirir; geçersizse ValueError verir."""
    text = str(raw).strip().replace(",", ".")

    if definition.kind == "int":
        try:
            value = int(text)
        except ValueError as error:
            raise ValueError("Tam sayı olmalıdır.") from error

        if value < 0:
            raise ValueError("Negatif olamaz.")

        return value

    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise ValueError("Sayı olmalıdır (ör. 2.72).") from error

    if value < 0 or value > 4:
        raise ValueError("0.00 ile 4.00 arasında olmalıdır.")

    return value.quantize(Decimal("0.01"))


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------

TERM_ORDER = {"FALL": 0, "SPRING": 1, "SUMMER": 2}


def term_sort_key(academic_year, term):
    start_year = int(str(academic_year).split("-")[0])
    return (start_year, TERM_ORDER.get(term, 0))


def academic_start_year(on_date):
    """Bir tarihin içinde bulunduğu akademik yılın başlangıç yılı."""
    return on_date.year if on_date.month >= 9 else on_date.year - 1


@dataclass
class CheckItem:
    rule_key: str
    rule_label: str
    article: str
    rule_value: str
    observed_value: str
    level: str
    message: str


def _rule(rules, program_type, key):
    """(tanım, değer, madde) döndürür; kural yoksa None."""
    definition = next(
        (d for d in definitions_for(program_type) if d.key == key),
        None,
    )
    entry = rules.get(key)

    if definition is None or not isinstance(entry, dict):
        return None

    try:
        value = parse_rule_value(definition, entry.get("value"))
    except ValueError:
        return None

    return definition, value, str(entry.get("article", "")).strip()


def _missing(program_type, key):
    definition = next(
        d for d in definitions_for(program_type) if d.key == key
    )
    return CheckItem(
        rule_key=key,
        rule_label=definition.label,
        article="",
        rule_value="",
        observed_value="",
        level="INFO",
        message=(
            "Bu kural, kullanılan kural sürümünde tanımlı değil; "
            "kontrol yapılmadı."
        ),
    )


def _fmt(value):
    if value is None:
        return "-"
    return str(value)


def _num(value):
    """AKTS gibi değerleri gereksiz ondalık olmadan yazar (9.00 -> 9)."""
    if value is None:
        return "-"
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    if number == number.to_integral_value():
        return str(int(number))
    return format(number.normalize(), "f").replace(".", ",")


# ---------------------------------------------------------------------------
# Kontrol adımları
# ---------------------------------------------------------------------------

def _gpa_records(student):
    from .models import GpaRecord

    records = list(
        GpaRecord.objects.filter(student=student).select_related("term")
    )

    # Aynı dönem için birden fazla kayıt varsa en son girilen geçerlidir
    # (düzeltme kaydı). Eski kayıtlar silinmez, yalnızca hesaba katılmaz.
    latest_by_term = {}

    for record in sorted(records, key=lambda r: (r.created_at, r.pk)):
        latest_by_term[record.term_id] = record

    return sorted(
        latest_by_term.values(),
        key=lambda r: term_sort_key(r.term.academic_year, r.term.term),
    )


def _consecutive_terms_without_course(student, as_of):
    from .models import AcademicTerm, CourseAttempt

    acceptance_key = term_sort_key(
        student.acceptance_academic_year,
        student.acceptance_term,
    )

    current = AcademicTerm.objects.filter(is_current=True).first()
    current_key = (
        term_sort_key(current.academic_year, current.term)
        if current
        else None
    )

    completed_terms = []

    for term in AcademicTerm.objects.exclude(term="SUMMER"):
        key = term_sort_key(term.academic_year, term.term)

        if key < acceptance_key:
            continue

        is_completed = (
            (term.ends_on is not None and term.ends_on < as_of)
            or (current_key is not None and key < current_key)
        )

        if is_completed:
            completed_terms.append((key, term))

    completed_terms.sort(key=lambda item: item[0])

    taken_term_ids = set(
        CourseAttempt.objects.filter(student=student)
        .exclude(
            approval_status__in=["REJECTED", "CANCELLED"],
        )
        .exclude(academic_status="REMOVED")
        .values_list("term_id", flat=True)
    )

    streak = 0

    for _key, term in reversed(completed_terms):
        if term.pk in taken_term_ids:
            break
        streak += 1

    return streak, len(completed_terms)


def _check_terms_without_course(student, rules, program_type, as_of):
    key = "max_consecutive_terms_without_course"
    rule = _rule(rules, program_type, key)

    if rule is None:
        return _missing(program_type, key)

    definition, limit, article = rule
    streak, completed_count = _consecutive_terms_without_course(
        student, as_of
    )

    if completed_count == 0:
        level = "INFO"
        message = "Tamamlanmış dönem kaydı olmadığı için kontrol edilemedi."
    elif streak >= limit:
        level = "CRITICAL"
        message = (
            f"Son {streak} dönemdir ders kaydı yok. Kayıt silme koşulu "
            "oluşmuş olabilir; mazeret/dondurma durumunu koordinatör "
            "değerlendirmelidir."
        )
    elif streak > 0 and streak == limit - 1:
        level = "WARNING"
        message = (
            f"Son {streak} dönemdir ders kaydı yok. Bir dönem daha ders "
            "alınmazsa kayıt silme koşulu oluşur."
        )
    else:
        level = "OK"
        message = "Ders alma sürekliliği uygun."

    return CheckItem(
        key, definition.label, article, _fmt(limit),
        f"{streak} dönem", level, message,
    )


def _check_duration(student, rules, program_type, as_of):
    key = "max_duration_years"
    rule = _rule(rules, program_type, key)

    if rule is None:
        return _missing(program_type, key)

    definition, years, article = rule
    start_year = int(student.acceptance_academic_year.split("-")[0])
    used_years = academic_start_year(as_of) - start_year + 1
    remaining = years - used_years

    if remaining < 0:
        level = "CRITICAL"
        message = "Azami öğrenim süresi aşılmış görünüyor."
    elif remaining == 0:
        level = "WARNING"
        message = "Azami öğrenim süresinin son yılı."
    else:
        level = "OK"
        message = f"Azami süre dolmasına {remaining} akademik yıl var."

    return CheckItem(
        key, definition.label, article, f"{years} yıl",
        f"{used_years}. yıl", level, message,
    )


def _check_cap_main_gpa(student, rules, gpa_records):
    threshold_rule = _rule(rules, PROGRAM_CAP, "main_gpa_threshold")
    floor_rule = _rule(rules, PROGRAM_CAP, "main_gpa_one_time_floor")
    drops_rule = _rule(rules, PROGRAM_CAP, "max_main_gpa_drops")

    if not (threshold_rule and floor_rule and drops_rule):
        return [_missing(PROGRAM_CAP, "main_gpa_threshold")]

    _, threshold, threshold_article = threshold_rule
    _, floor, _ = floor_rule
    _, max_drops, _ = drops_rule

    label = "Ana dal GANO şartı"
    rule_text = (
        f"{threshold} (bir defaya mahsus {floor} değerine kadar, "
        f"en fazla {max_drops} kez)"
    )

    if not gpa_records:
        return [CheckItem(
            "main_gpa_threshold", label, threshold_article, rule_text,
            "-", "INFO", "Dönem sonu GANO kaydı girilmemiş.",
        )]

    latest = gpa_records[-1]
    drops = [r for r in gpa_records if r.main_gpa < threshold]
    below_floor = [r for r in gpa_records if r.main_gpa < floor]
    observed = f"{latest.main_gpa} ({latest.term})"

    if below_floor:
        level = "CRITICAL"
        message = (
            f"{below_floor[0].term} döneminde ana dal GANO'su "
            f"{below_floor[0].main_gpa} ile {floor} sınırının altına "
            "düşmüş. Kayıt silme koşulu oluşmuş olabilir."
        )
    elif len(drops) > max_drops:
        level = "CRITICAL"
        terms = ", ".join(str(r.term) for r in drops)
        message = (
            f"Ana dal GANO'su {len(drops)} kez {threshold} altına düşmüş "
            f"({terms}). Kayıt silme koşulu oluşmuş olabilir."
        )
    elif drops and latest.main_gpa < threshold:
        level = "WARNING"
        message = (
            f"Ana dal GANO'su {threshold} altında. Bir defalık hak "
            "kullanılıyor; bir sonraki düşüşte kayıt silinir."
        )
    elif drops:
        level = "INFO"
        message = (
            f"Bir defalık düşme hakkı {drops[0].term} döneminde "
            "kullanılmış. Güncel GANO uygun."
        )
    else:
        level = "OK"
        message = "Ana dal GANO'su uygun."

    return [CheckItem(
        "main_gpa_threshold", label, threshold_article, rule_text,
        observed, level, message,
    )]


def _check_cap_diploma(student, rules, gpa_records, progress):
    key = "min_main_gpa_for_diploma"
    rule = _rule(rules, PROGRAM_CAP, key)

    if rule is None:
        return _missing(PROGRAM_CAP, key)

    definition, min_gpa, article = rule
    latest_gpa = gpa_records[-1].main_gpa if gpa_records else None
    remaining = progress["remaining_count"]

    if progress["total_count"] == 0:
        level = "INFO"
        message = "Öğrencinin protokol ders listesi tanımlanmamış."
    elif remaining > 0:
        level = "OK"
        message = (
            f"Protokolde {remaining} ders ve "
            f"{_num(progress['remaining_ects'])} AKTS kaldı."
        )
    elif latest_gpa is None or latest_gpa < min_gpa:
        level = "WARNING"
        message = (
            "Protokol dersleri tamamlanmış, ancak ana dal GANO'su "
            f"diploma için gereken {min_gpa} değerini karşılamıyor."
        )
    else:
        level = "INFO"
        message = (
            "Protokol dersleri tamamlanmış ve GANO şartı sağlanıyor. "
            "Ana daldan mezuniyet sonrası mezuniyet kararını koordinatör "
            "verir."
        )

    return CheckItem(
        key, definition.label, article, _fmt(min_gpa),
        _fmt(latest_gpa), level, message,
    )


def _check_ydp_main_gpa(student, rules, gpa_records):
    key = "min_main_gpa_to_stay"
    rule = _rule(rules, PROGRAM_YDP, key)

    if rule is None:
        return _missing(PROGRAM_YDP, key)

    definition, min_gpa, article = rule

    if not gpa_records:
        return CheckItem(
            key, definition.label, article, _fmt(min_gpa), "-",
            "INFO", "Dönem sonu GANO kaydı girilmemiş.",
        )

    latest = gpa_records[-1]

    if latest.main_gpa < min_gpa:
        level = "CRITICAL"
        message = (
            f"{latest.term} sonunda ana dal GANO'su {min_gpa} altına "
            "düşmüş. Kayıt silme koşulu oluşmuş olabilir."
        )
    else:
        level = "OK"
        message = "Ana dal GANO'su uygun."

    return CheckItem(
        key, definition.label, article, _fmt(min_gpa),
        f"{latest.main_gpa} ({latest.term})", level, message,
    )


def _check_ydp_program_gpa(student, rules, gpa_records):
    key = "min_program_gpa"
    rule = _rule(rules, PROGRAM_YDP, key)
    limit_rule = _rule(rules, PROGRAM_YDP, "max_terms_below_program_gpa")

    if rule is None or limit_rule is None:
        return _missing(PROGRAM_YDP, key)

    definition, min_gpa, article = rule
    _, limit, _ = limit_rule

    records = [r for r in gpa_records if r.program_gpa is not None]

    if not records:
        return CheckItem(
            key, definition.label, article, _fmt(min_gpa), "-",
            "INFO", "Yan dal GANO kaydı girilmemiş.",
        )

    streak = 0

    for record in reversed(records):
        if record.program_gpa >= min_gpa:
            break
        streak += 1

    latest = records[-1]

    if streak >= limit:
        level = "CRITICAL"
        message = (
            f"Yan dal GANO'su üst üste {streak} dönem {min_gpa} altında. "
            "Kayıt silme koşulu oluşmuş olabilir."
        )
    elif streak > 0:
        level = "WARNING"
        message = (
            f"Yan dal GANO'su {min_gpa} altında. Bir dönem daha altında "
            "kalırsa kayıt silinir."
        )
    else:
        level = "OK"
        message = "Yan dal GANO'su uygun."

    return CheckItem(
        key, definition.label, article,
        f"{min_gpa} (üst üste {limit} dönem)",
        f"{latest.program_gpa} ({latest.term})", level, message,
    )


def _check_ydp_certificate(student, rules, gpa_records, progress):
    ects_rule = _rule(rules, PROGRAM_YDP, "min_ects")
    count_rule = _rule(rules, PROGRAM_YDP, "min_course_count")
    gpa_rule = _rule(rules, PROGRAM_YDP, "min_program_gpa_for_certificate")

    if not (ects_rule and count_rule and gpa_rule):
        return _missing(PROGRAM_YDP, "min_ects")

    _, min_ects, article = ects_rule
    _, min_count, _ = count_rule
    _, min_gpa, _ = gpa_rule

    completed_ects = progress["completed_ects"]
    completed_count = progress["completed_count"]
    program_gpas = [
        r.program_gpa for r in gpa_records if r.program_gpa is not None
    ]
    latest_gpa = program_gpas[-1] if program_gpas else None

    observed = (
        f"{_num(completed_ects)} AKTS, {completed_count} ders, "
        f"GANO {_fmt(latest_gpa)}"
    )
    rule_text = f"{_num(min_ects)} AKTS, {min_count} ders, GANO {min_gpa}"

    courses_ok = (
        completed_ects >= min_ects
        and completed_count >= min_count
    )

    if courses_ok and latest_gpa is not None and latest_gpa >= min_gpa:
        level = "INFO"
        message = (
            "Sertifika koşulları sağlanıyor görünüyor. Ana daldan "
            "mezuniyet sonrası sertifika kararını koordinatör verir."
        )
    elif courses_ok:
        level = "WARNING"
        message = (
            "Ders ve AKTS şartı tamam, ancak yan dal GANO'su sertifika "
            "için yetersiz veya girilmemiş."
        )
    else:
        level = "OK"
        message = (
            f"Sertifika için {_num(max(min_ects - completed_ects, 0))} AKTS ve "
            f"{max(min_count - completed_count, 0)} ders daha gerekiyor."
        )

    return CheckItem(
        "min_ects", "Yan dal sertifikası şartları", article,
        rule_text, observed, level, message,
    )


def _check_transcripts(student, program_type, as_of):
    """
    Ders alınan ve bitmiş her dönem için ÇAP/YDP transkripti yüklenmiş
    olmalıdır. Sayısal bir kural olmadığı için sürümden bağımsızdır.
    """
    from documents.models import StudentDocument

    from .models import CourseAttempt

    article = (
        "ÇAP Yönergesi Md. 7(1)"
        if program_type == PROGRAM_CAP
        else "Yan Dal Yönergesi Md. 6(1)"
    )
    terms = {
        attempt.term
        for attempt in CourseAttempt.objects.filter(
            student=student,
            approval_status="APPROVED",
            is_historical=False,
        ).select_related("term")
        if attempt.term.ends_on and attempt.term.ends_on < as_of
    }
    uploaded = set(
        StudentDocument.objects.filter(
            student=student,
            document_type="CAP_YDP_TRANSCRIPT",
            status__in=["PENDING", "APPROVED"],
        ).values_list("academic_term_id", flat=True)
    )
    missing = sorted(
        (term for term in terms if term.pk not in uploaded),
        key=lambda t: term_sort_key(t.academic_year, t.term),
    )

    if not terms:
        level, message = "OK", "Transkript gerektiren tamamlanmış dönem yok."
    elif missing:
        level = "WARNING"
        message = (
            "Şu dönemlerin transkripti yüklenmemiş: "
            + ", ".join(str(term) for term in missing)
            + ". Öğrenciden belge isteyebilirsin."
        )
    else:
        level, message = "OK", "Tüm dönem sonu transkriptleri yüklenmiş."

    return CheckItem(
        "term_transcripts", "Dönem sonu transkripti", article,
        "Her dönem zorunlu",
        f"{len(terms) - len(missing)} / {len(terms)} dönem",
        level, message,
    )


def evaluate(student, rule_version, as_of=None):
    """Öğrenciyi verilen kural sürümüne göre değerlendirir (kaydetmez)."""
    from .progress import compute_progress

    as_of = as_of or timezone.localdate()
    rules = rule_version.rules or {}
    program_type = rule_version.program_type
    gpa_records = _gpa_records(student)
    progress = compute_progress(student)

    if program_type == PROGRAM_CAP:
        items = _check_cap_main_gpa(student, rules, gpa_records)
        items.append(
            _check_terms_without_course(student, rules, program_type, as_of)
        )
        items.append(_check_duration(student, rules, program_type, as_of))
        items.append(
            _check_cap_diploma(student, rules, gpa_records, progress)
        )
        items.append(_check_transcripts(student, program_type, as_of))
    else:
        items = [
            _check_ydp_main_gpa(student, rules, gpa_records),
            _check_ydp_program_gpa(student, rules, gpa_records),
            _check_terms_without_course(
                student, rules, program_type, as_of
            ),
            _check_ydp_certificate(student, rules, gpa_records, progress),
            _check_transcripts(student, program_type, as_of),
        ]

    return items


LEVEL_RANK = {"OK": 0, "INFO": 1, "WARNING": 2, "CRITICAL": 3}


def run_check(student, actor, as_of=None, request=None):
    """
    Geçerli kural sürümüyle kontrol yapar ve sonucu değiştirilemez
    biçimde kaydeder. Uygun kural sürümü yoksa None döner.
    """
    from auditlog.services import log_action

    from .models import AcademicRuleVersion, RuleCheckResult, RuleCheckRun

    as_of = as_of or timezone.localdate()
    version = AcademicRuleVersion.objects.effective_for(
        student.program_type, as_of
    )

    if version is None:
        return None

    items = evaluate(student, version, as_of)
    worst = max(
        (item.level for item in items),
        key=lambda level: LEVEL_RANK[level],
        default="OK",
    )

    with transaction.atomic():
        run = RuleCheckRun.objects.create(
            student=student,
            rule_version=version,
            as_of=as_of,
            run_by=actor,
            overall_level=worst,
        )

        RuleCheckResult.objects.bulk_create([
            RuleCheckResult(
                run=run,
                rule_key=item.rule_key,
                rule_label=item.rule_label,
                article=item.article,
                rule_value=item.rule_value,
                observed_value=item.observed_value,
                level=item.level,
                message=item.message,
            )
            for item in items
        ])

        log_action(
            actor=actor,
            action="CHECK",
            instance=run,
            summary=(
                f"{student.student_no} için kural kontrolü yapıldı "
                f"({version.version_code})."
            ),
            new_values={
                "rule_version": version.version_code,
                "overall_level": worst,
                "as_of": as_of.isoformat(),
            },
            request=request,
        )

    if worst in ("WARNING", "CRITICAL"):
        # Uyarı karar değildir; öğrenci ve koordinatör bilgilendirilir.
        from accounts.notifications import notify

        label = dict(RuleCheckRun.Level.choices)[worst]
        notify(
            student.user,
            f"Akademik durum uyarısı ({label})",
            "Yönerge kurallarına göre yapılan kontrolde durumunuzla ilgili "
            "bir uyarı var. Panelinizdeki 'Kural kontrolü' bölümüne bakınız. "
            "Uyarı bir karar değildir; gerekirse koordinatör sizinle iletişime geçer.",
        )

    return run

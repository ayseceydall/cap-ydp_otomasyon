"""
Yüklenen dosyalar için ortak denetim: boyut, uzantı, dosya imzası ve
zararlı içerik taraması. Belge ve mesaj eki formları bunu kullanır.
"""

from pathlib import Path

from django import forms


MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB

ALLOWED_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}

# PDF içinde otomatik çalışan veya gömülü içerik taşıyan yapılar
PDF_DANGEROUS_MARKERS = (
    b"/JavaScript",
    b"/JS",
    b"/Launch",
    b"/EmbeddedFile",
    b"/RichMedia",
    b"/XFA",
    b"/SubmitForm",
)

# Görsel veya PDF gibi görünen ama içinde betik barındıran dosyalar
SCRIPT_MARKERS = (
    b"<script",
    b"<?php",
    b"<%@",
    b"<html",
)


def validate_upload(uploaded_file):
    """Geçersiz dosyada forms.ValidationError verir."""

    if uploaded_file.size > MAX_FILE_SIZE:
        raise forms.ValidationError("Dosya boyutu en fazla 5 MB olabilir.")

    name = uploaded_file.name or ""

    if ":" in name or "\x00" in name or "/" in name or "\\" in name:
        raise forms.ValidationError("Dosya adı geçersiz karakter içeriyor.")

    extension = Path(name).suffix.lower()

    if extension not in ALLOWED_SIGNATURES:
        raise forms.ValidationError(
            "Yalnızca PDF, PNG, JPG ve JPEG dosyaları kabul edilir."
        )

    uploaded_file.seek(0)
    content = uploaded_file.read()
    uploaded_file.seek(0)

    if not any(
        content.startswith(signature)
        for signature in ALLOWED_SIGNATURES[extension]
    ):
        raise forms.ValidationError(
            "Dosyanın içeriği uzantısıyla eşleşmiyor."
        )

    lowered = content.lower()

    if any(marker in lowered for marker in SCRIPT_MARKERS):
        raise forms.ValidationError(
            "Dosya güvenlik denetiminden geçemedi (betik içeriği bulundu)."
        )

    if extension == ".pdf":
        if any(marker in content for marker in PDF_DANGEROUS_MARKERS):
            raise forms.ValidationError(
                "PDF dosyası otomatik çalışan veya gömülü içerik "
                "barındırdığı için kabul edilmedi. Belgeyi yeniden "
                "'PDF olarak yazdır' ile kaydedip yükleyebilirsin."
            )

        if b"%%EOF" not in content[-2048:]:
            raise forms.ValidationError("PDF dosyası bozuk veya eksik.")

    elif extension == ".png" and b"IEND" not in content[-64:]:
        raise forms.ValidationError("Görsel dosyası bozuk veya eksik.")

    elif extension in (".jpg", ".jpeg") and b"\xff\xd9" not in content[-64:]:
        raise forms.ValidationError("Görsel dosyası bozuk veya eksik.")

    return uploaded_file

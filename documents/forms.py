from django import forms

from academics.models import AcademicTerm
from .models import DocumentRequest, StudentDocument
from .validators import validate_upload



class StudentDocumentUploadForm(forms.ModelForm):

    class Meta:
        model = StudentDocument
        fields = [
            "document_type",
            "academic_term",
            "title",
            "file",
        ]

        labels = {
            "document_type": "Belge türü",
            "academic_term": "Akademik dönem",
            "title": "Belge başlığı",
            "file": "Dosya seç",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["academic_term"].queryset = (
            AcademicTerm.objects.order_by(
                "-academic_year",
                "term",
            )
        )

    def clean_file(self):
        return validate_upload(self.cleaned_data["file"])


class DocumentRequestForm(forms.ModelForm):

    class Meta:
        model = DocumentRequest
        fields = ["document_type", "academic_term", "note", "due_date"]
        widgets = {
            "note": forms.Textarea(attrs={"rows": 3}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["academic_term"].queryset = AcademicTerm.objects.order_by(
            "-academic_year", "-term"
        )

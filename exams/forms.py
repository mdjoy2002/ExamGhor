from django import forms

from .models import Exam, ExamCodeRequest, SupportQuestion


class ExamCodeRequestForm(forms.ModelForm):
    class Meta:
        model = ExamCodeRequest
        fields = ("exam", "student_name", "student_email", "student_id")
        widgets = {
            "exam": forms.Select(attrs={"class": "field"}),
            "student_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "student_email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "student_id": forms.TextInput(attrs={"autocomplete": "off"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["exam"].queryset = Exam.objects.filter(published=True)
        self.fields["exam"].empty_label = "পরীক্ষা বেছে নিন"
        self.fields["student_id"].required = False


class SupportQuestionForm(forms.ModelForm):
    class Meta:
        model = SupportQuestion
        fields = ("student_name", "student_email", "question")
        labels = {
            "student_name": "আপনার নাম",
            "student_email": "ইমেইল",
            "question": "আপনার প্রশ্ন",
        }
        widgets = {
            "student_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "student_email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "question": forms.Textarea(attrs={"rows": 5, "maxlength": 3000}),
        }

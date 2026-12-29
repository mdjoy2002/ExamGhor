import logging

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.urls import reverse
from django.templatetags.static import static
from django.utils import timezone
from urllib.parse import urlencode

from .emailing import send_branded_email
from .models import (
    Chapter,
    ClassSection,
    Exam,
    ExamCodeRequest,
    QuestionImage,
    Subject,
    SupportQuestion,
    Submission,
    VisitorVisit,
)

logger = logging.getLogger(__name__)


class SubjectAdminForm(forms.ModelForm):
    apply_to_all_classes = forms.BooleanField(
        required=False,
        label="সব শ্রেণিতে বিষয়টি যোগ করুন",
        help_text="চেক করলে নির্বাচিত শ্রেণিসহ সব শ্রেণিতে এই বিষয় যোগ হবে। আগে থেকে থাকা বিষয় duplicate হবে না।",
    )
    additional_classes = forms.ModelMultipleChoiceField(
        queryset=ClassSection.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="আরও শ্রেণিতে একই বিষয় যোগ করুন",
        help_text="এখানে বাছাই করা শ্রেণিগুলোতেও বিষয়টি যোগ হবে।",
    )

    class Meta:
        model = Subject
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["additional_classes"].queryset = ClassSection.objects.all()


class ChapterAdminForm(forms.ModelForm):
    apply_to_all_matching_classes = forms.BooleanField(
        required=False,
        label="সব শ্রেণির একই বিষয়ের অধীনে যোগ করুন",
        help_text="যে শ্রেণিগুলোতে একই নামের বিষয় আছে, সেগুলোতে chapter যোগ হবে। আগে থেকে থাকা chapter duplicate হবে না।",
    )

    class Meta:
        model = Chapter
        fields = "__all__"


@admin.register(ClassSection)
class ClassSectionAdmin(admin.ModelAdmin):
    list_display = ("name", "position")
    search_fields = ("name",)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    form = SubjectAdminForm
    list_display = ("name", "class_section", "position")
    list_filter = ("class_section",)
    search_fields = ("name",)

    def get_fields(self, request, obj=None):
        fields = list(super().get_fields(request, obj))
        if obj is not None:
            fields.remove("apply_to_all_classes")
            fields.remove("additional_classes")
        return fields

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change:
            return

        if form.cleaned_data.get("apply_to_all_classes"):
            class_ids = set(ClassSection.objects.values_list("pk", flat=True))
        else:
            class_ids = set(
                form.cleaned_data["additional_classes"].values_list("pk", flat=True)
            )
            class_ids.add(obj.class_section_id)
        class_ids.discard(obj.class_section_id)

        class_sections = ClassSection.objects.filter(pk__in=class_ids)
        existing_class_ids = set(
            Subject.objects.filter(
                name=obj.name,
                class_section__in=class_sections,
            ).values_list("class_section_id", flat=True)
        )
        Subject.objects.bulk_create(
            [
                Subject(
                    class_section=class_section,
                    name=obj.name,
                    position=obj.position,
                )
                for class_section in class_sections
                if class_section.pk not in existing_class_ids
            ],
            ignore_conflicts=True,
        )


@admin.register(Chapter)
class ChapterAdmin(admin.ModelAdmin):
    form = ChapterAdminForm
    list_display = ("name", "subject", "position")
    list_filter = ("subject__class_section", "subject")
    search_fields = ("name", "subject__name")

    def get_fields(self, request, obj=None):
        fields = list(super().get_fields(request, obj))
        if obj is not None:
            fields.remove("apply_to_all_matching_classes")
        return fields

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change or not form.cleaned_data.get("apply_to_all_matching_classes"):
            return

        matching_subjects = list(
            Subject.objects.filter(name=obj.subject.name).exclude(pk=obj.subject_id)
        )
        existing_subject_ids = set(
            Chapter.objects.filter(
                subject__in=matching_subjects,
                name=obj.name,
            ).values_list("subject_id", flat=True)
        )
        Chapter.objects.bulk_create(
            [
                Chapter(
                    subject=subject,
                    name=obj.name,
                    position=obj.position,
                )
                for subject in matching_subjects
                if subject.pk not in existing_subject_ids
            ],
            ignore_conflicts=True,
        )


@admin.register(VisitorVisit)
class VisitorVisitAdmin(admin.ModelAdmin):
    list_display = ("ip_address", "visited_on", "first_seen", "last_seen")
    list_filter = ("visited_on",)
    search_fields = ("ip_address",)
    date_hierarchy = "visited_on"
    ordering = ("-last_seen",)
    list_display_links = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class QuestionImageInline(admin.TabularInline):
    model = QuestionImage
    extra = 1
    fields = ("question_number", "image")


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "class_section", "subject_section", "chapter", "duration", "question_count", "published", "created_at")
    list_filter = ("published", "class_section", "subject_section", "chapter", "created_at")
    search_fields = ("code", "title", "institution", "subject", "chapter__name")
    actions = ("publish_exams", "unpublish_exams")
    inlines = (QuestionImageInline,)
    fieldsets = (
        ("প্রথমিক তথ্য", {
            "fields": (
                ("code", "published"),
                ("title", "duration"),
            )
        }),
        ("শ্রেণি, বিষয় ও চ্যাপ্টার", {
            "fields": (
                ("class_section", "subject_section"),
            ("chapter", "mixed_chapters"),
            )
        }),
        ("Exam প্রস্তুতির ধরন", {
        "fields": (
            ("exam_mode", "randomize_questions"),
            "question_limit",
        )
        }),
        ("Exam Header", {
            "fields": (
                ("institution", "class_name"),
                ("subject", "full_marks"),
                ("exam_date", "instruction"),
            )
        }),
        ("PDF Layout", {
            "fields": (
                ("pdf_columns", "pdf_font_size"),
                "pdf_header_first_page_only",
                "pdf_footer_text",
                ("pdf_watermark_enabled", "pdf_watermark_text"),
                ("pdf_option_layout", "pdf_compact_layout"),
            ),
        }),
        ("MCQ প্রশ্ন", {
            "fields": ("questions_text", "answer_text"),
        }),
    )

    @admin.display(description="প্রশ্ন সংখ্যা")
    def question_count(self, obj):
        return len(obj.get_questions())

    @admin.action(description="নির্বাচিত পরীক্ষা publish করুন")
    def publish_exams(self, request, queryset):
        queryset.update(published=True)

    @admin.action(description="নির্বাচিত পরীক্ষা unpublish করুন")
    def unpublish_exams(self, request, queryset):
        queryset.update(published=False)


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("student_name", "student_id", "exam", "score", "total", "submitted_at")
    list_filter = ("exam", "submitted_at")
    search_fields = ("student_name", "student_id", "exam__code")
    readonly_fields = ("exam", "student_name", "student_id", "answers", "score", "total", "submitted_at", "history_code")


@admin.register(ExamCodeRequest)
class ExamCodeRequestAdmin(admin.ModelAdmin):
    list_display = (
        "student_name",
        "student_email",
        "student_id",
        "exam",
        "status",
        "created_at",
        "sent_at",
    )
    list_filter = ("status", "exam", "created_at")
    search_fields = ("student_name", "student_email", "student_id", "exam__title", "exam__code")
    readonly_fields = (
        "exam",
        "student_name",
        "student_email",
        "student_id",
        "status",
        "created_at",
        "sent_at",
    )
    fieldsets = (
        (None, {
            "fields": readonly_fields,
            "description": "পরীক্ষার code ইমেইলে পাঠাতে Save করুন।",
        }),
    )
    actions = ("send_exam_codes",)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        result = self._send_exam_code(request, obj)
        if result == "sent":
            self.message_user(
                request,
                "পরীক্ষার code ইমেইলে পাঠানো হয়েছে।",
                level=messages.SUCCESS,
            )
        elif result == "console":
            self.message_user(
                request,
                "Console email চালু আছে—বাস্তব ইমেইল পাঠাতে SMTP email configuration দিন।",
                level=messages.ERROR,
            )
        elif result == "failed":
            self.message_user(
                request,
                "ইমেইল পাঠানো যায়নি; অনুরোধটি অপেক্ষমাণ আছে। Email configuration/log পরীক্ষা করুন।",
                level=messages.ERROR,
            )
        elif result == "unpublished":
            self.message_user(
                request,
                "পরীক্ষাটি publish করা নেই; code পাঠানো হয়নি।",
                level=messages.WARNING,
            )
        elif result == "skipped":
            self.message_user(
                request,
                "এই অনুরোধে code আগেই পাঠানো হয়েছে; আবার পাঠানো হয়নি।",
                level=messages.INFO,
            )

    def _send_exam_code(self, request, code_request):
        if code_request.status != "pending":
            return "skipped"
        if not code_request.exam.published:
            return "unpublished"
        if settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend":
            return "console"

        join_url = request.build_absolute_uri(
            f"{reverse('join')}?{urlencode({'code': code_request.exam.code})}"
        )
        try:
            subject = f"{code_request.exam.title} — পরীক্ষার code"
            text_body = (
                f"প্রিয় {code_request.student_name},\n\n"
                f"আপনার অনুরোধ করা পরীক্ষার code:\n"
                f"{code_request.exam.code}\n\n"
                f"পরীক্ষা: {code_request.exam.title}\n"
                f"পরীক্ষায় যোগ দিন: {join_url}\n\n"
                "পরীক্ষার code অন্য কারও সঙ্গে শেয়ার করবেন না।"
            )
            sent_count = send_branded_email(
                subject,
                text_body,
                "emails/exam_code.html",
                {
                    "heading": "আপনার Exam Code তৈরি",
                    "intro": "অনুরোধ অনুমোদিত হয়েছে। নিচের code দিয়ে পরীক্ষায় যোগ দিন।",
                    "preheader": f"{code_request.exam.title} পরীক্ষার code: {code_request.exam.code}",
                    "name": code_request.student_name,
                    "code": code_request.exam.code,
                    "exam_title": code_request.exam.title,
                    "join_url": join_url,
                    "owl_url": request.build_absolute_uri(static("owl.gif")),
                },
                [code_request.student_email],
            )
        except Exception:
            logger.exception(
                "Could not send exam code request %s to %s",
                code_request.pk,
                code_request.student_email,
            )
            return "failed"

        if sent_count != 1:
            logger.error("Exam code email was not sent for request %s", code_request.pk)
            return "failed"

        code_request.status = "sent"
        code_request.sent_at = timezone.now()
        code_request.save(update_fields=("status", "sent_at"))
        return "sent"

    @admin.action(description="নির্বাচিত অনুরোধে পরীক্ষার code পাঠিয়ে অনুমোদন করুন")
    def send_exam_codes(self, request, queryset):
        if settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend":
            self.message_user(
                request,
                "Console email চালু আছে—বাস্তব ইমেইল পাঠাতে SMTP email configuration দিন।",
                level=messages.ERROR,
            )
            return

        sent = 0
        skipped = 0
        failed = 0
        for code_request in queryset.select_related("exam"):
            result = self._send_exam_code(request, code_request)
            if result in ("skipped", "unpublished"):
                skipped += 1
            elif result == "failed":
                failed += 1
            elif result == "sent":
                sent += 1

        if sent:
            self.message_user(
                request,
                f"{sent}টি অনুরোধে পরীক্ষার code ইমেইলে পাঠানো হয়েছে।",
                level=messages.SUCCESS,
            )
        if skipped:
            self.message_user(
                request,
                f"{skipped}টি অনুরোধ বাদ গেছে—অনুরোধটি আগে পাঠানো হয়েছে অথবা পরীক্ষা unpublish করা।",
                level=messages.WARNING,
            )
        if failed:
            self.message_user(
                request,
                f"{failed}টি ইমেইল পাঠানো যায়নি; অনুরোধগুলো অপেক্ষমাণ আছে। Email configuration/log পরীক্ষা করুন।",
                level=messages.ERROR,
            )


@admin.register(SupportQuestion)
class SupportQuestionAdmin(admin.ModelAdmin):
    list_display = (
        "student_name",
        "student_email",
        "status",
        "created_at",
        "replied_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("student_name", "student_email", "question")
    readonly_fields = (
        "student_name",
        "student_email",
        "question",
        "status",
        "created_at",
        "replied_at",
    )
    fieldsets = (
        ("শিক্ষার্থীর প্রশ্ন", {
            "fields": ("student_name", "student_email", "question", "status", "created_at"),
        }),
        ("Admin-এর উত্তর", {
            "fields": ("reply", "replied_at"),
            "description": "উত্তর লিখে Save করলে ইমেইল পাঠানো হবে। ব্যর্থ হলে প্রশ্নটি অপেক্ষমাণ থাকবে।",
        }),
    )
    actions = ("send_replies",)

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = list(self.readonly_fields)
        if obj and obj.status == "replied":
            readonly_fields.append("reply")
        return readonly_fields

    def has_add_permission(self, request):
        return False

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        result = self._send_reply(request, obj)
        if result == "sent":
            self.message_user(
                request,
                "উত্তরের ইমেইল পাঠানো হয়েছে।",
                level=messages.SUCCESS,
            )
        elif result == "console":
            self.message_user(
                request,
                "Console email চালু আছে—বাস্তব ইমেইল পাঠাতে SMTP email configuration দিন।",
                level=messages.ERROR,
            )
        elif result == "missing_reply":
            self.message_user(
                request,
                "উত্তর ফাঁকা; ইমেইল পাঠানো হয়নি।",
                level=messages.WARNING,
            )
        elif result == "failed":
            self.message_user(
                request,
                "ইমেইল পাঠানো যায়নি; উত্তরটি সংরক্ষিত এবং প্রশ্নটি অপেক্ষমাণ আছে। Server log পরীক্ষা করুন।",
                level=messages.ERROR,
            )
        elif result.startswith("failed:"):
            error_type = result.partition(":")[2]
            self.message_user(
                request,
                f"ইমেইল পাঠানো যায়নি ({error_type}); উত্তরটি সংরক্ষিত এবং প্রশ্নটি অপেক্ষমাণ আছে।",
                level=messages.ERROR,
            )
        elif result == "skipped":
            self.message_user(
                request,
                "এই প্রশ্নের উত্তর আগেই পাঠানো হয়েছে; আবার পাঠানো হয়নি।",
                level=messages.INFO,
            )

    def _send_reply(self, request, question):
        if question.status != "pending":
            return "skipped"
        if not question.reply.strip():
            return "missing_reply"
        if settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend":
            return "console"

        try:
            subject = "Exam Ghor — আপনার প্রশ্নের উত্তর"
            text_body = (
                f"প্রিয় {question.student_name},\n\n"
                "আপনার পাঠানো প্রশ্নের উত্তর:\n\n"
                f"{question.reply.strip()}\n\n"
                "Exam Ghor"
            )
            sent_count = send_branded_email(
                subject,
                text_body,
                "emails/faq_reply.html",
                {
                    "heading": "আপনার প্রশ্নের উত্তর এসেছে",
                    "intro": "Exam Ghor Admin আপনার পাঠানো প্রশ্নের উত্তর দিয়েছেন।",
                    "preheader": f"আপনার প্রশ্নের উত্তর: {question.reply.strip()[:100]}",
                    "name": question.student_name,
                    "question": question.question,
                    "reply": question.reply.strip(),
                    "guide_url": request.build_absolute_uri(
                        f"{reverse('guide')}?tab=faq"
                    ),
                    "owl_url": request.build_absolute_uri(static("owl.gif")),
                },
                [question.student_email],
            )
        except Exception as error:
            logger.exception("Could not send FAQ reply for question %s", question.pk)
            smtp_code = getattr(error, "smtp_code", None)
            if smtp_code is None:
                recipient_errors = getattr(error, "recipients", {})
                if isinstance(recipient_errors, dict):
                    smtp_code = next(
                        (
                            response[0]
                            for response in recipient_errors.values()
                            if isinstance(response, tuple) and response
                        ),
                        None,
                    )
            error_type = type(error).__name__
            if smtp_code is not None:
                error_type = f"{error_type}, SMTP {smtp_code}"
            return f"failed:{error_type}"

        if sent_count != 1:
            logger.error("FAQ reply email was not sent for question %s", question.pk)
            return "failed:no message accepted"

        question.status = "replied"
        question.replied_at = timezone.now()
        question.save(update_fields=("status", "replied_at"))
        return "sent"

    @admin.action(description="নির্বাচিত প্রশ্নের উত্তর ইমেইলে পাঠিয়ে সম্পন্ন করুন")
    def send_replies(self, request, queryset):
        if settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend":
            self.message_user(
                request,
                "Console email চালু আছে—বাস্তব ইমেইল পাঠাতে SMTP email configuration দিন।",
                level=messages.ERROR,
            )
            return

        sent = 0
        skipped = 0
        missing_reply = 0
        failed = 0
        failure_detail = ""
        for question in queryset:
            result = self._send_reply(request, question)
            if result == "skipped":
                skipped += 1
            elif result == "missing_reply":
                missing_reply += 1
            elif result == "failed" or result.startswith("failed:"):
                failed += 1
                if result.startswith("failed:") and not failure_detail:
                    failure_detail = result.partition(":")[2]
            elif result == "sent":
                sent += 1

        if sent:
            self.message_user(
                request,
                f"{sent}টি উত্তরের ইমেইল পাঠানো হয়েছে।",
                level=messages.SUCCESS,
            )
        if skipped:
            self.message_user(
                request,
                f"{skipped}টি প্রশ্ন আগে উত্তর দেওয়া হয়েছে; সেগুলো বাদ গেছে।",
                level=messages.WARNING,
            )
        if missing_reply:
            self.message_user(
                request,
                f"{missing_reply}টি প্রশ্নে উত্তর লেখা হয়নি; আগে উত্তর লিখে Save করুন।",
                level=messages.WARNING,
            )
        if failed:
            self.message_user(
                request,
                f"{failed}টি উত্তর ইমেইলে পাঠানো যায়নি; প্রশ্নগুলো অপেক্ষমাণ আছে।"
                + (f" Error: {failure_detail}." if failure_detail else ""),
                level=messages.ERROR,
            )

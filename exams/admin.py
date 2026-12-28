from django.contrib import admin

from .models import Chapter, ClassSection, Exam, QuestionImage, Subject, Submission


@admin.register(ClassSection)
class ClassSectionAdmin(admin.ModelAdmin):
    list_display = ("name", "position")
    search_fields = ("name",)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "class_section", "position")
    list_filter = ("class_section",)
    search_fields = ("name",)


@admin.register(Chapter)
class ChapterAdmin(admin.ModelAdmin):
    list_display = ("name", "subject", "position")
    list_filter = ("subject__class_section", "subject")
    search_fields = ("name", "subject__name")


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

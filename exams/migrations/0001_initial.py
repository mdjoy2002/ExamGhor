# Generated for the MCQ exam application
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Exam",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=12, unique=True, verbose_name="Exam Code")),
                ("title", models.CharField(max_length=200, verbose_name="পরীক্ষার নাম")),
                ("institution", models.CharField(blank=True, max_length=200, verbose_name="প্রতিষ্ঠানের নাম")),
                ("class_name", models.CharField(blank=True, max_length=100, verbose_name="শ্রেণি")),
                ("subject", models.CharField(blank=True, max_length=100, verbose_name="বিষয়")),
                ("duration", models.PositiveIntegerField(default=30, verbose_name="সময় (মিনিট)")),
                ("full_marks", models.CharField(blank=True, max_length=50, verbose_name="পূর্ণমান")),
                ("exam_date", models.CharField(blank=True, max_length=100, verbose_name="তারিখ")),
                ("instruction", models.CharField(blank=True, max_length=300, verbose_name="প্রশ্নের নির্দেশনা")),
                ("questions_text", models.TextField(help_text="১. প্রশ্ন\nক. প্রথম অপশন\nখ. দ্বিতীয় অপশন\nগ. তৃতীয় অপশন\nঘ. চতুর্থ অপশন", verbose_name="প্রশ্ন")),
                ("answer_text", models.TextField(help_text="১-ঘ, ২-গ, ৩-ক অথবা ঘ গ ক খ", verbose_name="উত্তরমালা")),
                ("published", models.BooleanField(default=True, verbose_name="Publish")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False, verbose_name="তৈরির সময়")),
            ],
            options={
                "verbose_name": "পরীক্ষা",
                "verbose_name_plural": "পরীক্ষাসমূহ",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="Submission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("student_name", models.CharField(max_length=150, verbose_name="নাম")),
                ("student_id", models.CharField(max_length=100, verbose_name="রোল/ID")),
                ("answers", models.JSONField(default=dict)),
                ("score", models.PositiveIntegerField(default=0)),
                ("total", models.PositiveIntegerField(default=0)),
                ("submitted_at", models.DateTimeField(default=django.utils.timezone.now, verbose_name="জমার সময়")),
                ("exam", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="submissions", to="exams.exam")),
            ],
            options={
                "verbose_name": "উত্তর জমা",
                "verbose_name_plural": "উত্তরগুলো",
                "ordering": ["-submitted_at"],
            },
        ),
    ]

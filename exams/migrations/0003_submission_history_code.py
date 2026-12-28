import secrets

from django.db import migrations, models


def populate_history_codes(apps, schema_editor):
    Submission = apps.get_model("exams", "Submission")
    for submission in Submission.objects.filter(history_code__isnull=True).iterator():
        code = secrets.token_hex(5).upper()
        while Submission.objects.filter(history_code=code).exists():
            code = secrets.token_hex(5).upper()
        submission.history_code = code
        submission.save(update_fields=["history_code"])


class Migration(migrations.Migration):
    dependencies = [
        ("exams", "0002_questionimage"),
    ]

    operations = [
        migrations.AddField(
            model_name="submission",
            name="history_code",
            field=models.CharField(
                editable=False,
                max_length=16,
                null=True,
                unique=True,
                verbose_name="History Code",
            ),
        ),
        migrations.RunPython(populate_history_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="submission",
            name="history_code",
            field=models.CharField(
                editable=False,
                max_length=16,
                unique=True,
                verbose_name="History Code",
            ),
        ),
    ]

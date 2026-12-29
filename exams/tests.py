from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.test import override_settings
from django.template.loader import render_to_string
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from playwright.sync_api import Error as PlaywrightError

from .context_processors import visitor_stats
from .models import (
    Chapter,
    ClassSection,
    Exam,
    ExamCodeRequest,
    QuestionImage,
    Subject,
    SupportQuestion,
    parse_questions,
    Submission,
    VisitorVisit,
)


class QuestionParserTests(SimpleTestCase):
    def test_options_on_one_line_are_split(self):
        source = "১. রাজধানী কোনটি?\nক. ঢাকা   খ. চট্টগ্রাম গ. রাজশাহী ঘ. খুলনা"
        questions = parse_questions(source, "১-ক")
        self.assertEqual(len(questions), 1)
        self.assertEqual([option["letter"] for option in questions[0]["options"]], ["ক", "খ", "গ", "ঘ"])

    def test_seventy_six_numbered_questions_are_all_parsed(self):
        source = "\n".join(
            f"{index}. প্রশ্ন {index}\n"
            f"ক. একটি\nখ. দুই\nগ. তিন\nঘ. চার"
            for index in range(1, 77)
        )
        answer_key = "\n".join(f"{index}-ক" for index in range(1, 77))
        questions = parse_questions(source, answer_key)
        self.assertEqual(len(questions), 76)

    def test_stimulus_is_attached_to_first_question_in_range(self):
        source = (
            "নিচের উদ্দীপকটি পড়ে 6 ও 7 নং প্রশ্নের উত্তর দাও:\n"
            "আলিয়া একটি কম্পিউটারে কাজ করে।\n"
            "৬. প্রথম প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার\n"
            "৭. দ্বিতীয় প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার"
        )
        questions = parse_questions(source, "৬-ক\n৭-খ")
        self.assertEqual(len(questions), 2)
        self.assertIsNotNone(questions[0]["stimulus"])
        self.assertIsNone(questions[1]["stimulus"])
        self.assertIn("আলিয়া", " ".join(questions[0]["stimulus"]["body"]))

    def test_image_marker_is_detected_from_question_text(self):
        source = "৫. [ছবি ৫] নিচের চিত্র দেখুন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার"
        questions = parse_questions(source, "৫-ক")
        self.assertEqual(questions[0]["image_marker"], 5)
        self.assertNotIn("ছবি", questions[0]["text"])

    def test_real_bangla_stimulus_before_questions_6_and_7_is_detected(self):
        source = (
            "নিচের উদ্দীপকটি পড় এবং ৬ ও ৭ নং প্রশ্নের উত্তর দাও:\n\n"
            "আলিয়া মাদরাসার একটি কম্পিউটারের কাজের গতি অনেক কমে যায় এবং "
            "ফোল্ডারে বিদ্যমান ফাইলগুলোর নাম পরিবর্তন হয়ে যায়। অন্যদিকে "
            "অধ্যক্ষ মহোদয়ের কম্পিউটারের মনিটরে কিছুই দেখা যাচ্ছে না "
            "অথচ সিস্টেম সঠিকভাবে চলছে।\n\n"
            "৬. অধ্যক্ষ মহোদয়ের কম্পিউটারে উক্ত সমস্যাটির জন্য সাধারণত কোনটি দায়ী?\n"
            "ক. মাদারবোর্ড\nখ. এন্টিভাইরাস\nগ. উইন্ডোজ\nঘ. র‍্যাম\n"
            "৭. দ্বিতীয় প্রশ্ন?\n"
            "ক. এক\nখ. দুই\nগ. তিন\nঘ. চার"
        )
        questions = parse_questions(source, "৬-গ\n৭-ক")
        self.assertEqual(len(questions), 2)
        self.assertIsNotNone(questions[0]["stimulus"])
        self.assertIn("ফোল্ডারে", " ".join(questions[0]["stimulus"]["body"]))
        self.assertIsNone(questions[1]["stimulus"])

    def test_roman_numbered_statements_are_separated_into_lines(self):
        source = (
            "৭. সমস্যার সমাধানে করণীয় হলো- i. প্রথম কাজ ii. দ্বিতীয় কাজ "
            "iii. তৃতীয় কাজ নিচের কোনটি সঠিক?\n"
            "ক. প্রথম বিকল্প\nখ. দ্বিতীয় বিকল্প\nগ. তৃতীয় বিকল্প\nঘ. চতুর্থ বিকল্প"
        )
        questions = parse_questions(source, "৭-ক")
        self.assertEqual(len(questions), 1)
        self.assertIn("-\ni. প্রথম কাজ\nii. দ্বিতীয় কাজ\niii. তৃতীয় কাজ", questions[0]["text"])


class SubjectAdminTests(TestCase):
    def setUp(self):
        admin_user = get_user_model().objects.create_superuser(
            username="subjectadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

    def test_subject_add_can_create_the_same_subject_for_every_class(self):
        classes = [
            ClassSection.objects.create(name="ষষ্ঠ শ্রেণি"),
            ClassSection.objects.create(name="সপ্তম শ্রেণি"),
            ClassSection.objects.create(name="অষ্টম শ্রেণি"),
        ]
        Subject.objects.create(class_section=classes[1], name="বিজ্ঞান")

        add_page = self.client.get(reverse("admin:exams_subject_add"))
        self.assertContains(add_page, 'name="apply_to_all_classes"')

        response = self.client.post(
            reverse("admin:exams_subject_add"),
            {
                "class_section": classes[0].pk,
                "name": "বিজ্ঞান",
                "position": 3,
                "apply_to_all_classes": "on",
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Subject.objects.filter(name="বিজ্ঞান").count(),
            len(classes),
        )
        for class_section in classes:
            self.assertTrue(
                Subject.objects.filter(
                    class_section=class_section,
                    name="বিজ্ঞান",
                ).exists()
            )

    def test_subject_add_without_apply_option_only_creates_selected_class_subject(self):
        selected_class = ClassSection.objects.create(name="ষষ্ঠ শ্রেণি")
        ClassSection.objects.create(name="সপ্তম শ্রেণি")

        response = self.client.post(
            reverse("admin:exams_subject_add"),
            {
                "class_section": selected_class.pk,
                "name": "গণিত",
                "position": 0,
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Subject.objects.filter(name="গণিত").count(), 1)
        self.assertEqual(
            Subject.objects.get(name="গণিত").class_section,
            selected_class,
        )
        change_page = self.client.get(
            reverse(
                "admin:exams_subject_change",
                args=[Subject.objects.get(name="গণিত").pk],
            )
        )
        self.assertNotContains(change_page, 'name="apply_to_all_classes"')
        self.assertNotContains(change_page, 'name="additional_classes"')

    def test_subject_add_can_apply_to_selected_additional_classes(self):
        classes = [
            ClassSection.objects.create(name="ষষ্ঠ শ্রেণি"),
            ClassSection.objects.create(name="সপ্তম শ্রেণি"),
            ClassSection.objects.create(name="অষ্টম শ্রেণি"),
            ClassSection.objects.create(name="নবম শ্রেণি"),
        ]
        Subject.objects.create(class_section=classes[2], name="বিজ্ঞান")

        add_page = self.client.get(reverse("admin:exams_subject_add"))
        self.assertContains(add_page, 'name="additional_classes"')
        self.assertContains(add_page, "নবম শ্রেণি")

        response = self.client.post(
            reverse("admin:exams_subject_add"),
            {
                "class_section": classes[0].pk,
                "name": "বিজ্ঞান",
                "position": 0,
                "additional_classes": [classes[1].pk, classes[2].pk],
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Subject.objects.filter(name="বিজ্ঞান").count(), 3)
        self.assertFalse(
            Subject.objects.filter(
                class_section=classes[3],
                name="বিজ্ঞান",
            ).exists()
        )


class ChapterAdminTests(TestCase):
    def setUp(self):
        admin_user = get_user_model().objects.create_superuser(
            username="chapteradmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

    def test_chapter_add_can_apply_to_matching_subjects_in_all_classes(self):
        classes = [
            ClassSection.objects.create(name="ষষ্ঠ শ্রেণি"),
            ClassSection.objects.create(name="সপ্তম শ্রেণি"),
            ClassSection.objects.create(name="অষ্টম শ্রেণি"),
        ]
        subjects = [
            Subject.objects.create(class_section=class_section, name="গণিত")
            for class_section in classes
        ]
        other_subject = Subject.objects.create(
            class_section=classes[2],
            name="বিজ্ঞান",
        )
        Chapter.objects.create(subject=subjects[1], name="ভগ্নাংশ")

        add_page = self.client.get(reverse("admin:exams_chapter_add"))
        self.assertContains(add_page, 'name="apply_to_all_matching_classes"')

        response = self.client.post(
            reverse("admin:exams_chapter_add"),
            {
                "subject": subjects[0].pk,
                "name": "ভগ্নাংশ",
                "position": 2,
                "apply_to_all_matching_classes": "on",
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Chapter.objects.filter(name="ভগ্নাংশ").count(), 3)
        self.assertFalse(
            Chapter.objects.filter(subject=other_subject, name="ভগ্নাংশ").exists()
        )

    def test_chapter_add_without_apply_option_only_creates_selected_subject_chapter(self):
        class_section = ClassSection.objects.create(name="ষষ্ঠ শ্রেণি")
        subject = Subject.objects.create(class_section=class_section, name="গণিত")
        another_class = ClassSection.objects.create(name="সপ্তম শ্রেণি")
        another_subject = Subject.objects.create(
            class_section=another_class,
            name="গণিত",
        )

        response = self.client.post(
            reverse("admin:exams_chapter_add"),
            {
                "subject": subject.pk,
                "name": "ভগ্নাংশ",
                "position": 0,
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(Chapter.objects.filter(subject=subject, name="ভগ্নাংশ").exists())
        self.assertFalse(
            Chapter.objects.filter(subject=another_subject, name="ভগ্নাংশ").exists()
        )
        chapter = Chapter.objects.get(subject=subject, name="ভগ্নাংশ")
        change_page = self.client.get(
            reverse("admin:exams_chapter_change", args=[chapter.pk])
        )
        self.assertNotContains(change_page, 'name="apply_to_all_matching_classes"')


class VisitorAnalyticsTests(TestCase):
    def test_public_page_tracks_unique_ip_and_ignores_admin_requests(self):
        visitor_ip = "203.0.113.12"

        response = self.client.get("/", REMOTE_ADDR=visitor_ip)
        self.assertContains(response, "Users Today")
        self.assertEqual(
            VisitorVisit.objects.filter(ip_address=visitor_ip).count(),
            1,
        )

        response = self.client.get("/guide/", REMOTE_ADDR=visitor_ip)
        self.assertContains(response, "Users Today</span><strong>1</strong>")
        self.client.get("/admin/login/", REMOTE_ADDR=visitor_ip)
        self.assertEqual(
            VisitorVisit.objects.filter(ip_address=visitor_ip).count(),
            1,
        )

    def test_stats_count_unique_ips_for_each_period_and_online_window(self):
        today = timezone.localdate()
        now = timezone.now()
        yesterday = today - timedelta(days=1)
        VisitorVisit.objects.create(
            ip_address="203.0.113.21",
            visited_on=today,
            last_seen=now,
        )
        VisitorVisit.objects.create(
            ip_address="203.0.113.22",
            visited_on=today,
            last_seen=now,
        )
        VisitorVisit.objects.create(
            ip_address="203.0.113.21",
            visited_on=yesterday,
            last_seen=now - timedelta(minutes=10),
        )
        VisitorVisit.objects.create(
            ip_address="203.0.113.23",
            visited_on=today - timedelta(days=365),
            last_seen=now - timedelta(days=365),
        )

        stats = visitor_stats(RequestFactory().get("/"))["visitor_stats"]

        self.assertEqual(stats["today"], 2)
        self.assertEqual(stats["yesterday"], 1)
        self.assertEqual(stats["month"], 2)
        self.assertEqual(stats["year"], 2)
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["online"], 2)

    @override_settings(VISITOR_TRUST_X_FORWARDED_FOR=True)
    def test_trusted_proxy_header_provides_the_client_ip(self):
        forwarded_ip = "203.0.113.31"
        self.client.get(
            "/",
            REMOTE_ADDR="10.0.0.2",
            HTTP_X_FORWARDED_FOR=f"{forwarded_ip}, 10.0.0.2",
        )

        self.assertTrue(
            VisitorVisit.objects.filter(ip_address=forwarded_ip).exists()
        )
        self.assertFalse(VisitorVisit.objects.filter(ip_address="10.0.0.2").exists())

    def test_staff_can_view_ip_logs_but_cannot_change_them(self):
        visitor = VisitorVisit.objects.create(ip_address="203.0.113.41")
        admin_user = get_user_model().objects.create_superuser(
            username="visitoradmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:exams_visitorvisit_changelist"))

        self.assertContains(response, visitor.ip_address)
        change_response = self.client.post(
            reverse("admin:exams_visitorvisit_change", args=[visitor.pk])
        )
        self.assertEqual(change_response.status_code, 403)


class ResultReviewTests(TestCase):
    def test_footer_has_clickable_social_links_and_keeps_developer_credit(self):
        response = self.client.get("/")
        self.assertContains(response, 'href="https://www.facebook.com/mdimtiaz.joy.50"')
        self.assertContains(response, 'href="https://wa.me/8801736712955"')
        self.assertContains(response, "Website design &amp; developed by:")
        self.assertContains(response, "Md. Imtiaz Sarder")

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Exam Ghor <noreply@example.com>",
    )
    def test_submit_sends_result_and_history_code_email(self):
        exam = Exam.objects.create(
            code="MAIL01",
            title="ইমেইল ফলাফল",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.post(
            "/submit/",
            {
                "name": "শিক্ষার্থী",
                "student_email": "student@example.com",
                "question_0": "ক",
            },
        )

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@example.com"])
        self.assertIn("প্রাপ্ত নম্বর: 1/1", mail.outbox[0].body)
        self.assertNotIn("রোল/ID:", mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].alternatives[0][1], "text/html")
        self.assertIn('src="cid:exam-ghor-owl"', mail.outbox[0].alternatives[0][0])
        self.assertNotIn("রোল/ID:", mail.outbox[0].alternatives[0][0])
        email_parts = mail.outbox[0].message().walk()
        self.assertTrue(
            any(
                part.get_content_type() == "image/gif"
                and part.get("Content-ID") == "<exam-ghor-owl>"
                for part in email_parts
            )
        )
        self.assertIn("History Code", mail.outbox[0].alternatives[0][0])
        submission = Submission.objects.get(exam=exam)
        self.assertIn(submission.history_code, mail.outbox[0].body)
        self.assertContains(response, "ফলাফল ও History Code পাঠানো হয়েছে")
        self.assertContains(response, f'/history/?code={submission.history_code}')

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Exam Ghor <noreply@example.com>",
    )
    def test_result_email_has_branded_html_and_plain_text_versions(self):
        exam = Exam.objects.create(
            code="HTML01",
            title="HTML ইমেইল",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        self.client.post(
            "/submit/",
            {
                "name": "শিক্ষার্থী",
                "student_id": "101",
                "student_email": "student@example.com",
                "question_0": "ক",
            },
        )

        email = mail.outbox[0]
        self.assertIn("প্রাপ্ত নম্বর: 1/1", email.body)
        self.assertEqual(email.alternatives[0][1], "text/html")
        self.assertIn("email-shell", email.alternatives[0][0])
        self.assertIn("আপনার প্রাপ্ত নম্বর", email.alternatives[0][0])

    def test_exam_page_requires_name_and_marks_roll_and_email_optional(self):
        exam = Exam.objects.create(
            code="EMAIL01",
            title="Email Field",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.get("/exam/")
        html = response.content.decode()

        self.assertContains(response, 'name="student_email"')
        self.assertRegex(html, r'<input[^>]*name="name"[^>]*required')
        self.assertNotRegex(html, r'<input[^>]*name="student_id"[^>]*required')
        self.assertNotRegex(html, r'<input[^>]*name="student_email"[^>]*required')
        self.assertContains(response, "ইমেইল দিলে ফলাফল ও History Code পাঠানো হবে।")

    def test_submit_requires_name(self):
        exam = Exam.objects.create(
            code="NAME01",
            title="Name Required",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.post(
            "/submit/",
            {"name": "   ", "question_0": "ক"},
        )

        self.assertContains(response, "তোমার পুরো নাম লিখুন।")
        self.assertEqual(Submission.objects.filter(exam=exam).count(), 0)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_submit_accepts_missing_optional_roll_and_email(self):
        exam = Exam.objects.create(
            code="OPTION1",
            title="ঐচ্ছিক তথ্য",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.post(
            "/submit/",
            {"name": "শিক্ষার্থী", "question_0": "ক"},
        )

        submission = Submission.objects.get(exam=exam)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, submission.history_code)
        self.assertContains(
            response,
            f'href="/submission/{submission.id}/pdf/?code={submission.history_code}"',
        )
        self.assertContains(
            response,
            f'href="/submission/{submission.id}/pdf/?code={submission.history_code}&amp;preview=1"',
        )
        self.assertNotContains(response, "ইমেইল পাঠানো যায়নি")
        self.assertEqual(submission.student_id, "")
        self.assertEqual(submission.student_email, "")
        self.assertEqual(mail.outbox, [])

    def test_submit_rejects_invalid_optional_email_when_provided(self):
        exam = Exam.objects.create(
            code="BADMAIL1",
            title="Invalid email",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.post(
            "/submit/",
            {
                "name": "শিক্ষার্থী",
                "student_email": "not-an-email",
                "question_0": "ক",
            },
        )

        self.assertContains(response, "সঠিক ইমেইল ঠিকানা লিখুন।")
        self.assertEqual(Submission.objects.filter(exam=exam).count(), 0)

    def test_exam_page_timer_uses_admin_duration(self):
        exam = Exam.objects.create(
            code="TIMER01",
            title="Timer Test",
            duration=7,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.get("/exam/")
        self.assertContains(response, 'data-minutes="7"')
        self.assertContains(response, ">7:00</div>")

    def test_student_pages_use_shared_layout_and_hide_current_navigation_link(self):
        home_response = self.client.get("/")
        self.assertContains(home_response, "/static/kalpurush.ttf")
        self.assertContains(home_response, "site-footer")
        self.assertNotContains(home_response, '<a href="/">হোম</a>', html=False)

        history_response = self.client.get("/history/")
        self.assertNotContains(
            history_response,
            '<a href="/history/">পরীক্ষার ইতিহাস</a>',
            html=False,
        )

    def test_pdf_template_uses_exam_layout_settings_and_bengali_word_boundaries(self):
        exam = Exam.objects.create(
            code="PDFCFG1",
            title="PDF Layout Settings",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            pdf_columns="2",
            pdf_header_first_page_only=True,
            pdf_watermark_enabled=False,
        )
        submission = Submission.objects.create(
            exam=exam,
            student_name="ছাত্র",
            student_id="55",
            answers={"0": "ক"},
            score=1,
            total=1,
        )
        html = render_to_string("submission_pdf.html", {
            "submission": submission,
            "exam": exam,
            "review": submission.get_review(),
            "font_url": "file:///fonts/kalpurush.ttf",
        })
        self.assertIn("column-count: 2", html)
        self.assertIn("column-fill: auto", html)
        self.assertIn("word-break: keep-all", html)
        self.assertIn("white-space: pre-line", html)
        self.assertIn("display: none", html)
        self.assertIn("@page :first { margin-top: 8mm; }", html)
        self.assertNotIn(".exam-header { position: fixed", html)

    def test_pdf_template_applies_option_grid_and_compact_layout(self):
        exam = Exam.objects.create(
            code="PDFGRID1",
            title="PDF Grid Layout",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            pdf_option_layout="grid",
            pdf_compact_layout=True,
        )
        submission = Submission.objects.create(
            exam=exam,
            student_name="ছাত্র",
            student_id="55",
            answers={"0": "ক"},
            score=1,
            total=1,
        )
        html = render_to_string("submission_pdf.html", {
            "submission": submission,
            "exam": exam,
            "review": submission.get_review(),
            "font_url": "file:///fonts/kalpurush.ttf",
        })
        self.assertIn("grid-template-columns: 1fr 1fr", html)
        self.assertIn("break-inside: auto; page-break-inside: auto", html)

    def test_mixed_exam_combines_selected_chapters_and_limit(self):
        class_section = ClassSection.objects.create(name="ষষ্ঠ শ্রেণি")
        subject = Subject.objects.create(class_section=class_section, name="আইসিটি")
        chapter_one = Chapter.objects.create(subject=subject, name="অধ্যায় ১")
        chapter_two = Chapter.objects.create(subject=subject, name="অধ্যায় ২")
        Exam.objects.create(
            code="CHP100",
            title="অধ্যায় ১ পরীক্ষা",
            chapter=chapter_one,
            exam_mode="chapter",
            duration=10,
            questions_text="১. প্রশ্ন ১?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        Exam.objects.create(
            code="CHP200",
            title="অধ্যায় ২ পরীক্ষা",
            chapter=chapter_two,
            exam_mode="chapter",
            duration=10,
            questions_text="১. প্রশ্ন ২?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        mixed = Exam.objects.create(
            code="MIX001",
            title="মিশ্র পরীক্ষা",
            exam_mode="mixed",
            randomize_questions=True,
            question_limit=1,
            duration=10,
            questions_text="",
            answer_text="",
            published=True,
        )
        mixed.mixed_chapters.set([chapter_one, chapter_two])
        questions = mixed.get_questions()
        self.assertEqual(len(questions), 1)

    def test_home_groups_exam_by_chapter(self):
        class_section = ClassSection.objects.create(name="দশম শ্রেণি")
        subject = Subject.objects.create(class_section=class_section, name="গণিত")
        chapter = Chapter.objects.create(subject=subject, name="বীজগণিত")
        Exam.objects.create(
            code="CHP001",
            title="বীজগণিত পরীক্ষা",
            class_section=class_section,
            subject_section=subject,
            chapter=chapter,
            duration=20,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        response = self.client.get("/")
        self.assertContains(response, "দশম শ্রেণি")
        self.assertContains(response, "গণিত")
        self.assertContains(response, "বীজগণিত")
        self.assertNotContains(response, "Code: CHP001")

    def test_submission_generates_history_code_and_history_page_finds_it(self):
        exam = Exam.objects.create(
            code="HIST01",
            title="ইতিহাস পরীক্ষা",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        submission = Submission.objects.create(
            exam=exam,
            student_name="ছাত্র",
            answers={"0": "খ"},
            score=0,
            total=1,
        )
        self.assertTrue(submission.history_code)
        response = self.client.get("/history/", {"code": submission.history_code})
        self.assertContains(response, "ইতিহাস পরীক্ষা")
        self.assertNotContains(response, "রোল/ID")
        self.assertContains(response, "উত্তর বিস্তারিত দেখুন")
        self.assertContains(response, "আপনার উত্তর")
        self.assertContains(response, "সঠিক উত্তর")
        self.assertContains(response, "ভুল")
        self.assertContains(response, "খ. দুই")

    def test_submission_pdf_downloads(self):
        exam = Exam.objects.create(
            code="PDF001",
            title="PDF পরীক্ষা",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        submission = Submission.objects.create(
            exam=exam,
            student_name="শিক্ষার্থী Joy",
            student_id="55",
            answers={"0": "ক"},
            score=1,
            total=1,
        )
        response = self.client.get(
            f"/submission/{submission.id}/pdf/",
            {"code": submission.history_code},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(
            response["Content-Disposition"],
            "attachment; filename*=utf-8''%E0%A6%B6%E0%A6%BF%E0%A6%95%E0%A7%8D%E0%A6%B7%E0%A6%BE%E0%A6%B0%E0%A7%8D%E0%A6%A5%E0%A7%80-Joy-Exam-Ghor.pdf",
        )
        self.assertIn(b"%PDF", response.content[:8])

    def test_submission_pdf_embeds_uploaded_question_image(self):
        exam = Exam.objects.create(
            code="PDFIMG1",
            title="PDF image",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        submission = Submission.objects.create(
            exam=exam,
            student_name="ছাত্র",
            student_id="55",
            answers={"0": "ক"},
            score=1,
            total=1,
        )
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), color="red").save(image_buffer, format="PNG")

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                QuestionImage.objects.create(
                    exam=exam,
                    question_number=1,
                    image=SimpleUploadedFile(
                        "question.png",
                        image_buffer.getvalue(),
                        content_type="image/png",
                    ),
                )
                with patch(
                    "exams.views.sync_playwright",
                    side_effect=PlaywrightError("browser executable unavailable"),
                ):
                    response = self.client.get(
                        f"/submission/{submission.id}/pdf/",
                        {"code": submission.history_code},
                    )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn(b"%PDF", response.content[:8])
        self.assertIn(b"/Subtype /Image", response.content)

    def test_pdf_template_includes_owl_and_brand_with_configured_watermark(self):
        exam = Exam.objects.create(
            code="MARK01",
            title="Watermark Test",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        submission = Submission.objects.create(
            exam=exam,
            student_name="ছাত্র",
            student_id="55",
            answers={"0": "ক"},
            score=1,
            total=1,
        )

        html = render_to_string(
            "submission_pdf.html",
            {
                "exam": exam,
                "submission": submission,
                "review": [],
                "font_url": "file:///font.ttf",
            },
        )

        self.assertIn('class="watermark-owl"', html)
        self.assertIn(exam.pdf_watermark_text, html)
        self.assertIn('class="watermark-brand">Exam Ghor</span>', html)

    def test_submission_pdf_preview_opens_inline(self):
        exam = Exam.objects.create(
            code="VIEW01",
            title="PDF Preview",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        submission = Submission.objects.create(
            exam=exam,
            student_name="ছাত্র",
            student_id="55",
            answers={"0": "ক"},
            score=1,
            total=1,
        )
        response = self.client.get(
            f"/submission/{submission.id}/pdf/",
            {"code": submission.history_code, "preview": "1"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Disposition"].startswith("inline;"))
    def test_home_groups_published_exam_by_class_and_subject(self):
        Exam.objects.create(
            code="CLASS61",
            title="তথ্য ও যোগাযোগ প্রযুক্তি",
            class_name="ষষ্ঠ শ্রেণি",
            subject="আইসিটি",
            duration=30,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        response = self.client.get("/")
        self.assertContains(response, "ষষ্ঠ শ্রেণি")
        self.assertContains(response, "আইসিটি")
        self.assertContains(response, "তথ্য ও যোগাযোগ প্রযুক্তি")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_result_shows_selected_and_correct_answers(self):
        exam = Exam.objects.create(
            code="RESULT1",
            title="ফলাফল পরীক্ষা",
            duration=10,
            questions_text="১. ঢাকা বাংলাদেশের কি?\nক. রাজধানী\nখ. বন্দর\nগ. গ্রাম\nঘ. পাহাড়",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.post(
            "/submit/",
            {
                "name": "শিক্ষার্থী",
                "student_id": "101",
                "student_email": "student@example.com",
                "question_0": "খ",
            },
        )

        self.assertContains(response, "পরীক্ষার ফলাফল")
        self.assertContains(response, "History Code")
        self.assertContains(response, "ভুল")
        self.assertContains(response, "রাজধানী")
        self.assertContains(response, "খ. বন্দর")
        self.assertContains(response, "ক. রাজধানী")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_submit_shows_result_and_history_code_when_email_fails(self):
        exam = Exam.objects.create(
            code="MAILFAIL",
            title="ইমেইল ব্যর্থতা",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        with self.assertLogs("exams.views", level="ERROR"):
            with patch("exams.views.send_branded_email", side_effect=OSError("SMTP unavailable")):
                response = self.client.post(
                    "/submit/",
                    {
                        "name": "শিক্ষার্থী",
                        "student_id": "101",
                        "student_email": "student@example.com",
                        "question_0": "ক",
                    },
                )

        submission = Submission.objects.get(exam=exam)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "পরীক্ষার ফলাফল")
        self.assertContains(response, "ইমেইল পাঠানো যায়নি")
        self.assertContains(response, submission.history_code)


class ExamCodeRequestTests(TestCase):
    def create_exam(self, **kwargs):
        defaults = {
            "code": "ACCESS1",
            "title": "অনুরোধের পরীক্ষা",
            "duration": 10,
            "questions_text": "১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            "answer_text": "১-ক",
            "published": True,
        }
        defaults.update(kwargs)
        return Exam.objects.create(**defaults)

    def test_request_page_lists_published_exams_and_prefills_selected_exam(self):
        published = self.create_exam()
        self.create_exam(code="HIDDEN1", title="অপ্রকাশিত", published=False)

        response = self.client.get("/request-code/", {"exam": published.pk})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "অনুরোধের পরীক্ষা")
        self.assertNotContains(response, "অপ্রকাশিত")
        self.assertContains(response, f'<option value="{published.pk}" selected')

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_code_request_is_saved_pending_without_sending_email(self):
        exam = self.create_exam()

        response = self.client.post(
            "/request-code/",
            {
                "exam": exam.pk,
                "student_name": "শিক্ষার্থী",
                "student_email": "student@example.com",
                "student_id": "101",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "অনুরোধটি জমা হয়েছে")
        self.assertEqual(ExamCodeRequest.objects.count(), 1)
        code_request = ExamCodeRequest.objects.get()
        self.assertEqual(code_request.status, "pending")
        self.assertEqual(code_request.exam, exam)
        self.assertEqual(mail.outbox, [])

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_saving_code_request_in_admin_sends_code_email(self):
        exam = self.create_exam()
        code_request = ExamCodeRequest.objects.create(
            exam=exam,
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
            student_id="101",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="codeadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            reverse("admin:exams_examcoderequest_change", args=[code_request.pk]),
            {"_save": "Save"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "পরীক্ষার code ইমেইলে পাঠানো হয়েছে।")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@example.com"])
        self.assertIn(exam.code, mail.outbox[0].body)
        code_request.refresh_from_db()
        self.assertEqual(code_request.status, "sent")
        self.assertIsNotNone(code_request.sent_at)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Exam Ghor <noreply@example.com>",
    )
    def test_admin_approval_emails_requested_exam_code_and_marks_request_sent(self):
        exam = self.create_exam()
        code_request = ExamCodeRequest.objects.create(
            exam=exam,
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
            student_id="101",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="codeadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            "/admin/exams/examcoderequest/",
            {
                "action": "send_exam_codes",
                "_selected_action": [str(code_request.pk)],
                "index": "0",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@example.com"])
        self.assertIn(exam.code, mail.outbox[0].body)
        self.assertIn("পরীক্ষায় যোগ দিন", mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].alternatives[0][1], "text/html")
        self.assertIn(exam.code, mail.outbox[0].alternatives[0][0])
        self.assertIn('src="cid:exam-ghor-owl"', mail.outbox[0].alternatives[0][0])
        code_request.refresh_from_db()
        self.assertEqual(code_request.status, "sent")
        self.assertIsNotNone(code_request.sent_at)

        self.client.post(
            "/admin/exams/examcoderequest/",
            {
                "action": "send_exam_codes",
                "_selected_action": [str(code_request.pk)],
                "index": "0",
            },
        )
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_failed_email_keeps_request_pending(self):
        exam = self.create_exam()
        code_request = ExamCodeRequest.objects.create(
            exam=exam,
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="codeadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        with self.assertLogs("exams.admin", level="ERROR"):
            with patch("exams.admin.send_branded_email", side_effect=OSError("SMTP unavailable")):
                response = self.client.post(
                    "/admin/exams/examcoderequest/",
                    {
                        "action": "send_exam_codes",
                        "_selected_action": [str(code_request.pk)],
                        "index": "0",
                    },
                    follow=True,
                )

        self.assertEqual(response.status_code, 200)
        code_request.refresh_from_db()
        self.assertEqual(code_request.status, "pending")
        self.assertIsNone(code_request.sent_at)


class GuidePageTests(TestCase):
    def test_header_and_guide_page_explain_code_request_and_show_contact_links(self):
        home_response = self.client.get("/")
        self.assertContains(home_response, 'href="/guide/">ব্যবহারবিধি')
        self.assertContains(home_response, 'href="/guide/?tab=faq">প্রশ্ন করুন')

        response = self.client.get("/guide/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Exam Ghor ব্যবহারবিধি")
        self.assertContains(response, "পরীক্ষার code চাই")
        self.assertContains(response, "History Code")
        self.assertContains(response, "Md. Imtiaz Sarder")
        self.assertContains(response, "01736712955")
        self.assertContains(response, 'href="tel:+8801736712955"')
        self.assertContains(response, "https://wa.me/8801736712955")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_user_question_is_saved_pending_without_sending_email(self):
        response = self.client.post(
            "/guide/?tab=faq",
            {
                "student_name": "শিক্ষার্থী",
                "student_email": "student@example.com",
                "question": "পরীক্ষার সময় কতক্ষণ?",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "প্রশ্নটি জমা হয়েছে")
        self.assertEqual(response.context["active_tab"], "faq")
        question = SupportQuestion.objects.get()
        self.assertEqual(question.question, "পরীক্ষার সময় কতক্ষণ?")
        self.assertEqual(question.status, "pending")
        self.assertEqual(mail.outbox, [])

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Exam Ghor <noreply@example.com>",
    )
    def test_admin_saving_faq_reply_emails_answer_and_marks_question_replied(self):
        question = SupportQuestion.objects.create(
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
            question="পরীক্ষার সময় কতক্ষণ?",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="faqsaveadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)
        reply = "পরীক্ষার নির্ধারিত সময় পরীক্ষা পাতায় দেখানো হবে।"

        response = self.client.post(
            reverse("admin:exams_supportquestion_change", args=[question.pk]),
            {"reply": reply, "_save": "Save"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "উত্তরের ইমেইল পাঠানো হয়েছে।")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@example.com"])
        self.assertIn(reply, mail.outbox[0].body)
        self.assertIn('src="cid:exam-ghor-owl"', mail.outbox[0].alternatives[0][0])
        question.refresh_from_db()
        self.assertEqual(question.reply, reply)
        self.assertEqual(question.status, "replied")
        self.assertIsNotNone(question.replied_at)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_failed_faq_reply_on_save_keeps_question_pending(self):
        question = SupportQuestion.objects.create(
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
            question="পরীক্ষার সময় কতক্ষণ?",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="faqsaveadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)
        reply = "পরীক্ষার নির্ধারিত সময় পরীক্ষা পাতায় দেখানো হবে।"

        with self.assertLogs("exams.admin", level="ERROR"):
            with patch("exams.admin.send_branded_email", side_effect=OSError("SMTP unavailable")):
                response = self.client.post(
                    reverse("admin:exams_supportquestion_change", args=[question.pk]),
                    {"reply": reply, "_save": "Save"},
                    follow=True,
                )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ইমেইল পাঠানো যায়নি")
        self.assertContains(response, "OSError")
        question.refresh_from_db()
        self.assertEqual(question.reply, reply)
        self.assertEqual(question.status, "pending")
        self.assertIsNone(question.replied_at)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Exam Ghor <noreply@example.com>",
    )
    def test_admin_reply_action_emails_answer_and_marks_question_replied(self):
        question = SupportQuestion.objects.create(
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
            question="পরীক্ষার সময় কতক্ষণ?",
            reply="পরীক্ষার নির্ধারিত সময় পরীক্ষা পাতায় দেখানো হবে।",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="faqadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            "/admin/exams/supportquestion/",
            {
                "action": "send_replies",
                "_selected_action": [str(question.pk)],
                "index": "0",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@example.com"])
        self.assertIn(question.reply, mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].alternatives[0][1], "text/html")
        self.assertIn(question.reply, mail.outbox[0].alternatives[0][0])
        self.assertIn('src="cid:exam-ghor-owl"', mail.outbox[0].alternatives[0][0])
        question.refresh_from_db()
        self.assertEqual(question.status, "replied")
        self.assertIsNotNone(question.replied_at)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_admin_cannot_send_reply_without_saving_reply_text(self):
        question = SupportQuestion.objects.create(
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
            question="পরীক্ষার সময় কতক্ষণ?",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="faqadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            "/admin/exams/supportquestion/",
            {
                "action": "send_replies",
                "_selected_action": [str(question.pk)],
                "index": "0",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mail.outbox, [])
        question.refresh_from_db()
        self.assertEqual(question.status, "pending")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_failed_admin_reply_email_keeps_question_pending(self):
        question = SupportQuestion.objects.create(
            student_name="শিক্ষার্থী",
            student_email="student@example.com",
            question="পরীক্ষার সময় কতক্ষণ?",
            reply="পরীক্ষার নির্ধারিত সময় পরীক্ষা পাতায় দেখানো হবে।",
        )
        admin_user = get_user_model().objects.create_superuser(
            username="faqadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        with self.assertLogs("exams.admin", level="ERROR"):
            with patch("exams.admin.send_branded_email", side_effect=OSError("SMTP unavailable")):
                response = self.client.post(
                    "/admin/exams/supportquestion/",
                    {
                        "action": "send_replies",
                        "_selected_action": [str(question.pk)],
                        "index": "0",
                    },
                    follow=True,
                )

        self.assertEqual(response.status_code, 200)
        question.refresh_from_db()
        self.assertEqual(question.status, "pending")
        self.assertIsNone(question.replied_at)

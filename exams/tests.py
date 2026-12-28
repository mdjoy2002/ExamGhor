from django.test import SimpleTestCase, TestCase
from django.test import override_settings
from django.template.loader import render_to_string
from django.core import mail

from .models import Chapter, ClassSection, Exam, Subject, parse_questions, Submission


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
                "student_id": "101",
                "student_email": "student@example.com",
                "question_0": "ক",
            },
        )

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@example.com"])
        self.assertIn("প্রাপ্ত নম্বর: 1/1", mail.outbox[0].body)
        submission = Submission.objects.get(exam=exam)
        self.assertIn(submission.history_code, mail.outbox[0].body)
        self.assertContains(response, "ফলাফল ও History Code পাঠানো হয়েছে")

    def test_exam_page_has_optional_student_email_field(self):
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

        self.assertContains(response, 'name="student_email"')
        self.assertContains(response, "ইমেইল")
        self.assertContains(response, "ফলাফল ও History Code ইমেইলে পেতে চাইলে দিন।")

    def test_exam_page_marks_name_and_student_id_required(self):
        exam = Exam.objects.create(
            code="REQ001",
            title="Mandatory Identity",
            duration=10,
            questions_text="১. প্রশ্ন?\nক. এক\nখ. দুই\nগ. তিন\nঘ. চার",
            answer_text="১-ক",
            published=True,
        )
        session = self.client.session
        session["student_exam_id"] = exam.id
        session.save()

        response = self.client.get("/exam/")

        self.assertContains(response, 'name="name"')
        self.assertContains(response, 'name="student_id"')
        self.assertContains(response, 'required aria-required="true"')

    def test_submit_requires_student_id(self):
        exam = Exam.objects.create(
            code="ROLL01",
            title="রোল প্রয়োজন পরীক্ষা",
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
            {"name": "শিক্ষার্থী", "student_id": "   ", "question_0": "ক"},
        )

        self.assertContains(response, "রোল / ID অবশ্যই দিতে হবে।")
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
            student_id="55",
            answers={"0": "খ"},
            score=0,
            total=1,
        )
        self.assertTrue(submission.history_code)
        response = self.client.get("/history/", {"code": submission.history_code})
        self.assertContains(response, "ইতিহাস পরীক্ষা")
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
            student_name="ছাত্র",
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
        self.assertIn(b"%PDF", response.content[:8])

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
            {"name": "শিক্ষার্থী", "student_id": "101", "question_0": "খ"},
        )

        self.assertContains(response, "ভুল")
        self.assertContains(response, "রাজধানী")
        self.assertContains(response, "খ. বন্দর")
        self.assertContains(response, "ক. রাজধানী")

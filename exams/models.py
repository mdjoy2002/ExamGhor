import re
import secrets
import random

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


def bn_to_int(value):
    translated = str(value).translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))
    try:
        return int(translated)
    except ValueError:
        return None


def parse_answer_key(text):
    answers = {}
    matches = re.finditer(r"([০-৯0-9]+)\s*[.\-–—:=)]*\s*([কখগঘ])", text)
    found = False
    for match in matches:
        number = bn_to_int(match.group(1))
        if number:
            answers[number - 1] = match.group(2)
            found = True
    if found:
        return answers
    return {index: letter for index, letter in enumerate(re.findall(r"[কখগঘ]", text))}


def parse_questions(text, answer_text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    questions = []
    current = None
    pending_stimulus = None

    for line in lines:
        question_match = re.match(r"^([০-৯0-9]+)\s*[.।]\s*(.*)$", line)
        if question_match:
            if current:
                questions.append(current)
            question_number = bn_to_int(question_match.group(1))
            stimulus = None
            if pending_stimulus:
                start = pending_stimulus["start"]
                end = pending_stimulus["end"]
                if start <= question_number <= end:
                    if question_number == start:
                        stimulus = {
                            "head": pending_stimulus["head"],
                            "body": pending_stimulus["body"],
                        }
                elif question_number > end:
                    pending_stimulus = None
            current = {
                "number": question_number,
                "text": question_match.group(2).strip(),
                "options": [],
                "stimulus": stimulus,
            }
            continue

        option_segments = re.split(r"(?=\s*[কখগঘ]\s*[.।])", line)
        parsed_option = False
        for segment in option_segments:
            option_match = re.match(r"^([কখগঘ])\s*[.।]\s*(.*)$", segment.strip())
            if option_match and current:
                text_value = re.sub(r"\s+", " ", option_match.group(2)).strip()
                current["options"].append({
                    "letter": option_match.group(1),
                    "text": text_value,
                })
                parsed_option = True

        if parsed_option:
            continue

        if "উদ্দীপক" in line:
            if current:
                questions.append(current)
                current = None
            numbers = [number for number in (
                bn_to_int(value) for value in re.findall(r"[০-৯0-9]+", line)
            ) if number]
            if numbers:
                pending_stimulus = {
                    "head": line,
                    "body": [],
                    "start": min(numbers),
                    "end": max(numbers),
                }
            continue

        if pending_stimulus and not current:
            pending_stimulus["body"].append(line)
            continue

        if current and not current["options"]:
            current["text"] += " " + line

    if current:
        questions.append(current)

    answer_map = parse_answer_key(answer_text)
    cleaned = []
    for index, question in enumerate(questions):
        if len(question["options"]) == 4:
            text = question["text"]
            text = re.sub(
                r"\s+(?=\(?\s*(?:viii|vii|vi|v|iv|ix|x|iii|ii|i)\s*[.)])",
                "\n",
                text,
                flags=re.IGNORECASE,
            )
            marker_match = re.search(
                r"(?:\[(?:ছবি|চিত্র)?\s*[:=\-]?\s*([০-৯0-9]+)\])|"
                r"(?:(?:ছবি|চিত্র)\s*(?:নং|নম্বর)?\s*[:=\-]?\s*([০-৯0-9]+))",
                text,
            )
            marker_number = None
            if marker_match:
                marker_number = bn_to_int(marker_match.group(1) or marker_match.group(2))
                text = re.sub(
                    r"(?:\[(?:ছবি|চিত্র)?\s*[:=\-]?\s*[০-৯0-9]+\])|"
                    r"(?:ছবি|চিত্র\s*(?:নং|নম্বর)?\s*[:=\-]?\s*[০-৯0-9]+)",
                    "",
                    text,
                ).strip()
            cleaned.append({
                "number": question["number"],
                "text": text,
                "options": question["options"],
                "answer": answer_map.get(index),
                "image_marker": marker_number,
                "stimulus": question.get("stimulus"),
            })
    return cleaned


class ClassSection(models.Model):
    name = models.CharField("শ্রেণি", max_length=100, unique=True)
    position = models.PositiveIntegerField("ক্রম", default=0)

    class Meta:
        ordering = ["position", "name"]
        verbose_name = "শ্রেণি"
        verbose_name_plural = "শ্রেণিসমূহ"

    def __str__(self):
        return self.name


class VisitorVisit(models.Model):
    ip_address = models.GenericIPAddressField("IP address")
    visited_on = models.DateField("তারিখ", default=timezone.localdate)
    first_seen = models.DateTimeField("প্রথম দেখা", auto_now_add=True)
    last_seen = models.DateTimeField("সর্বশেষ দেখা", default=timezone.now)

    class Meta:
        ordering = ["-last_seen"]
        constraints = [
            models.UniqueConstraint(
                fields=("ip_address", "visited_on"),
                name="unique_visitor_ip_per_day",
            ),
        ]
        indexes = [
            models.Index(fields=("visited_on",), name="visitor_date_idx"),
            models.Index(fields=("last_seen",), name="visitor_last_seen_idx"),
        ]
        verbose_name = "দর্শনার্থীর IP লগ"
        verbose_name_plural = "দর্শনার্থীদের IP লগ"

    def __str__(self):
        return f"{self.ip_address} ({self.visited_on})"


class Subject(models.Model):
    class_section = models.ForeignKey(
        ClassSection,
        on_delete=models.CASCADE,
        related_name="subjects",
        verbose_name="শ্রেণি",
    )
    name = models.CharField("বিষয়", max_length=100)
    position = models.PositiveIntegerField("ক্রম", default=0)

    class Meta:
        ordering = ["position", "name"]
        unique_together = ("class_section", "name")
        verbose_name = "বিষয়"
        verbose_name_plural = "বিষয়সমূহ"

    def __str__(self):
        return f"{self.class_section.name} - {self.name}"


class Chapter(models.Model):
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="chapters",
        verbose_name="বিষয়",
    )
    name = models.CharField("চ্যাপ্টার", max_length=200)
    position = models.PositiveIntegerField("ক্রম", default=0)

    class Meta:
        ordering = ["position", "name"]
        unique_together = ("subject", "name")
        verbose_name = "চ্যাপ্টার"
        verbose_name_plural = "চ্যাপ্টারসমূহ"

    def __str__(self):
        return f"{self.subject.name} - {self.name}"


class Exam(models.Model):
    EXAM_MODE_CHOICES = (
        ("manual", "ম্যানুয়াল — নিজের প্রশ্ন লিখে পরীক্ষা"),
        ("chapter", "চ্যাপ্টারভিত্তিক"),
        ("mixed", "মিশ্র — একাধিক অধ্যায়ের পরীক্ষামালা"),
    )
    code = models.CharField("Exam Code", max_length=12, unique=True)
    title = models.CharField("পরীক্ষার নাম", max_length=200)
    institution = models.CharField("প্রতিষ্ঠানের নাম", max_length=200, blank=True)
    class_name = models.CharField("শ্রেণি", max_length=100, blank=True)
    subject = models.CharField("বিষয়", max_length=100, blank=True)
    class_section = models.ForeignKey(
        "ClassSection", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="exams", verbose_name="শ্রেণি"
    )
    subject_section = models.ForeignKey(
        "Subject", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="exams", verbose_name="বিষয়"
    )
    chapter = models.ForeignKey(
        "Chapter", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="exams", verbose_name="চ্যাপ্টার"
    )
    mixed_chapters = models.ManyToManyField(
        "Chapter", blank=True, related_name="mixed_exams",
        verbose_name="মিশ্র পরীক্ষার অধ্যায়সমূহ",
        help_text="একাধিক অধ্যায় বেছে নিলে সেগুলোর প্রশ্ন মিলিয়ে মিশ্র পরীক্ষা তৈরি হবে",
    )
    exam_mode = models.CharField(
        "পরীক্ষার ধরন", max_length=10, choices=EXAM_MODE_CHOICES,
        default="manual",
        help_text="ম্যানুয়াল: নিজে প্রশ্ন লিখুন। চ্যাপ্টারভিত্তিক: একটি অধ্যায়ের পরীক্ষা। মিশ্র: বেছে নেওয়া একাধিক অধ্যায়ের প্রশ্ন একসাথে।",
    )
    randomize_questions = models.BooleanField(
        "প্রশ্ন এলোমেলো করুন",
        default=False,
        help_text="চেক করলে প্রতিবার প্রশ্নের ক্রম এলোমেলো হবে।",
    )
    question_limit = models.PositiveIntegerField(
        "সর্বোচ্চ প্রশ্ন সংখ্যা", default=0,
        help_text="০ রাখলে উপলব্ধ সব প্রশ্ন থাকবে",
    )
    PDF_COLUMN_CHOICES = (
        ("2", "২ Column"),
        ("3", "৩ Column"),
    )
    pdf_columns = models.CharField(
        "PDF Column", max_length=1, choices=PDF_COLUMN_CHOICES, default="3"
    )
    pdf_font_size = models.PositiveIntegerField(
        "PDF প্রশ্নের Font Size", default=9, help_text="৮ থেকে ১২ এর মধ্যে দিন"
    )
    pdf_footer_text = models.CharField(
        "PDF Footer", max_length=200,
        default="Compiled by: Md. Imtiaz Sarder (01736712955)",
    )
    pdf_header_first_page_only = models.BooleanField(
        "Header শুধু প্রথম পেইজে", default=True
    )
    pdf_watermark_enabled = models.BooleanField("PDF Watermark দেখান", default=True)
    pdf_watermark_text = models.CharField(
        "PDF Watermark", max_length=200,
        default="Compiled by: Md. Imtiaz Sarder (01736712955)",
    )
    PDF_OPTION_LAYOUT_CHOICES = (
        ("vertical", "উপরে-নিচে"),
        ("grid", "পাশাপাশি ২×২"),
    )
    pdf_option_layout = models.CharField(
        "PDF Option Layout",
        max_length=8,
        choices=PDF_OPTION_LAYOUT_CHOICES,
        default="vertical",
    )
    pdf_compact_layout = models.BooleanField(
        "PDF-এ ফাঁকা জায়গা কমান",
        default=False,
        help_text="চালু করলে পেইজের ফাঁকা জায়গা কমাতে প্রশ্ন কলাম/পেইজে ভাঙতে পারে।",
    )
    duration = models.PositiveIntegerField(
        "সময় (মিনিট)",
        default=30,
        help_text="শিক্ষার্থী 'পরীক্ষা শুরু করুন' চাপলে countdown শুরু হবে। ০ দিলে timer বন্ধ থাকবে।",
    )
    full_marks = models.CharField("পূর্ণমান", max_length=50, blank=True)
    exam_date = models.CharField("তারিখ", max_length=100, blank=True)
    instruction = models.CharField("প্রশ্নের নির্দেশনা", max_length=300, blank=True)
    questions_text = models.TextField(
        "প্রশ্ন",
        help_text="১. প্রশ্ন\nক. প্রথম অপশন\nখ. দ্বিতীয় অপশন\nগ. তৃতীয় অপশন\nঘ. চতুর্থ অপশন",
    )
    answer_text = models.TextField(
        "উত্তরমালা",
        help_text="১-ঘ, ২-গ, ৩-ক অথবা ঘ গ ক খ",
    )
    published = models.BooleanField("Publish", default=True)
    created_at = models.DateTimeField("তৈরির সময়", default=timezone.now, editable=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "পরীক্ষা"
        verbose_name_plural = "পরীক্ষাসমূহ"

    def clean(self):
        super().clean()
        self.code = self.code.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{4,12}", self.code):
            raise ValidationError({"code": "Code অবশ্যই ৪-১২ অক্ষরের ইংরেজি অক্ষর/সংখ্যা হতে হবে।"})
        if not 8 <= self.pdf_font_size <= 12:
            raise ValidationError({"pdf_font_size": "PDF font size ৮ থেকে ১২ এর মধ্যে হতে হবে।"})

        if self.exam_mode == "mixed":
            return
        elif self.exam_mode == "manual" or self.exam_mode == "chapter":
            questions = parse_questions(self.questions_text, self.answer_text)
        else:
            questions = parse_questions(self.questions_text, self.answer_text)
        if not questions:
            raise ValidationError({"questions_text": "সঠিক ফরম্যাটে কমপক্ষে একটি প্রশ্ন দিন।"})
        if any(question["answer"] not in {"ক", "খ", "গ", "ঘ"} for question in questions):
            raise ValidationError({"answer_text": "প্রতিটি প্রশ্নের জন্য ক/খ/গ/ঘ উত্তর দিন।"})

    def _build_mixed_questions(self):
        combined = []
        own_questions = parse_questions(self.questions_text, self.answer_text)
        combined.extend(own_questions)
        chapter_ids = list(self.mixed_chapters.values_list("id", flat=True)) if self.pk else []
        if chapter_ids:
            source_exams = Exam.objects.filter(
                chapter_id__in=chapter_ids,
            ).exclude(pk=self.pk)
        else:
            source_exams = Exam.objects.none()
        for source in source_exams:
            combined.extend(parse_questions(source.questions_text, source.answer_text))

        if self.randomize_questions:
            random.shuffle(combined)
        if self.question_limit:
            if len(combined) > self.question_limit:
                combined = combined[:self.question_limit]
        return combined

    def get_questions(self):
        if self.exam_mode == "mixed":
            questions = self._build_mixed_questions()
        else:
            questions = parse_questions(self.questions_text, self.answer_text)
            if self.randomize_questions:
                random.shuffle(questions)
            if self.question_limit and len(questions) > self.question_limit:
                questions = questions[:self.question_limit]
        return questions

    def __str__(self):
        return f"{self.title} ({self.code})"


class QuestionImage(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="images")
    question_number = models.PositiveIntegerField("চিত্রের প্রশ্ন নম্বর")
    image = models.FileField("চিত্র", upload_to="question-images/")

    class Meta:
        ordering = ["question_number"]
        verbose_name = "প্রশ্নের চিত্র"
        verbose_name_plural = "প্রশ্নের চিত্রসমূহ"
        constraints = [
            models.UniqueConstraint(
                fields=["exam", "question_number"],
                name="unique_exam_question_image",
            )
        ]

    def __str__(self):
        return f"{self.exam.code} - প্রশ্ন {self.question_number}"


class Submission(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="submissions")
    student_name = models.CharField("নাম", max_length=150)
    student_id = models.CharField("রোল/ID", max_length=100, blank=True)
    student_email = models.EmailField("ইমেইল", max_length=254, blank=True)
    answers = models.JSONField(default=dict)
    score = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    submitted_at = models.DateTimeField("জমার সময়", default=timezone.now)
    history_code = models.CharField("History Code", max_length=16, unique=True, editable=False)

    class Meta:
        ordering = ["-submitted_at"]
        verbose_name = "উত্তর জমা"
        verbose_name_plural = "উত্তরগুলো"

    def __str__(self):
        return f"{self.student_name} - {self.exam.code}"

    def save(self, *args, **kwargs):
        if not self.history_code:
            self.history_code = secrets.token_hex(5).upper()
        super().save(*args, **kwargs)

    def get_review(self):
        questions = attach_question_images_for_submission(self.exam, self.exam.get_questions())
        review = []
        for index, question in enumerate(questions):
            selected = self.answers.get(str(index))
            correct = question["answer"]
            selected_text = "উত্তর দেননি"
            correct_text = "উত্তরমালা নেই"
            for option in question["options"]:
                if option["letter"] == selected:
                    selected_text = option["text"]
                if option["letter"] == correct:
                    correct_text = option["text"]
            review.append({
                "number": index + 1,
                "text": question["text"],
                "stimulus": question.get("stimulus"),
                "image_url": question.get("image_url"),
                "image_file": question.get("image_file"),
                "options": question["options"],
                "selected_letter": selected,
                "selected_text": selected_text,
                "correct_letter": correct,
                "correct_text": correct_text,
                "is_correct": selected == correct,
            })
        return review


class ExamCodeRequest(models.Model):
    STATUS_CHOICES = (
        ("pending", "অপেক্ষমাণ"),
        ("sent", "কোড পাঠানো হয়েছে"),
    )

    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="code_requests",
        verbose_name="পরীক্ষা",
    )
    student_name = models.CharField("নাম", max_length=150)
    student_email = models.EmailField("ইমেইল", max_length=254)
    student_id = models.CharField("রোল/ID", max_length=100, blank=True)
    status = models.CharField(
        "অবস্থা", max_length=10, choices=STATUS_CHOICES, default="pending"
    )
    created_at = models.DateTimeField("অনুরোধের সময়", default=timezone.now, editable=False)
    sent_at = models.DateTimeField("কোড পাঠানোর সময়", null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Exam Code অনুরোধ"
        verbose_name_plural = "Exam Code অনুরোধসমূহ"

    def __str__(self):
        return f"{self.student_name} - {self.exam.title}"


class SupportQuestion(models.Model):
    STATUS_CHOICES = (
        ("pending", "উত্তর অপেক্ষমাণ"),
        ("replied", "উত্তর পাঠানো হয়েছে"),
    )

    student_name = models.CharField("নাম", max_length=150)
    student_email = models.EmailField("ইমেইল", max_length=254)
    question = models.TextField("প্রশ্ন", max_length=3000)
    reply = models.TextField(
        "উত্তর",
        blank=True,
        help_text="উত্তর লিখে Save করুন। তারপর তালিকা থেকে উত্তর পাঠানোর action চালান।",
    )
    status = models.CharField(
        "অবস্থা", max_length=10, choices=STATUS_CHOICES, default="pending"
    )
    created_at = models.DateTimeField("প্রশ্নের সময়", default=timezone.now, editable=False)
    replied_at = models.DateTimeField("উত্তর পাঠানোর সময়", null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "FAQ প্রশ্ন"
        verbose_name_plural = "FAQ প্রশ্নসমূহ"

    def __str__(self):
        return f"{self.student_name} - {self.student_email}"


def attach_question_images_for_submission(exam, questions):
    images = {
        item.question_number: item.image
        for item in exam.images.all()
        if item.image
    }
    for question in questions:
        image_number = question.get("image_marker") or question["number"]
        image_file = images.get(image_number)
        question["image_url"] = image_file.url if image_file else None
        question["image_file"] = image_file
    return questions

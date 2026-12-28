from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from django.template.loader import render_to_string
from django.core.mail import send_mail
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
import logging
import shutil
import subprocess
import tempfile
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

from .models import Exam, Submission

logger = logging.getLogger(__name__)


def attach_question_images(exam, questions):
    images = {
        item.question_number: item.image.url
        for item in exam.images.all()
        if item.image
    }
    for question in questions:
        image_number = question.get("image_marker") or question["number"]
        question["image_url"] = images.get(image_number)
    return questions


def home(request):
    published = Exam.objects.filter(published=True)
    classes = {}
    for exam in published:
        class_name = exam.class_section.name if exam.class_section else (exam.class_name.strip() or "সাধারণ")
        subject = exam.subject_section.name if exam.subject_section else (exam.subject.strip() or "সাধারণ বিষয়")
        if exam.exam_mode == "mixed":
            chapter = "মিশ্র পরীক্ষা"
        elif exam.exam_mode == "chapter" and exam.chapter:
            chapter = exam.chapter.name
        else:
            chapter = exam.chapter.name if exam.chapter else "ম্যানুয়াল পরীক্ষা"
        classes.setdefault(class_name, {})
        classes[class_name].setdefault(subject, {})
        classes[class_name][subject].setdefault(chapter, [])
        classes[class_name][subject][chapter].append(exam)

    class_list = [
        {
            "name": class_name,
            "subjects": [
                {
                    "name": subject,
                    "chapters": [
                        {"name": chapter, "exams": chapter_exams}
                        for chapter, chapter_exams in chapters.items()
                    ],
                }
                for subject, chapters in subjects.items()
            ],
        }
        for class_name, subjects in sorted(classes.items())
    ]
    return render(request, "home.html", {
        "class_list": class_list,
        "exam_count": published.count(),
    })


def join_exam(request):
    error = None
    code = request.GET.get("code", "").strip().upper()
    if code:
        exam = Exam.objects.filter(code=code, published=True).first()
        if exam:
            request.session["student_exam_id"] = exam.id
            return redirect("take_exam")
        error = "এই code-এর কোনো প্রকাশিত পরীক্ষা পাওয়া যায়নি।"
    if request.method == "POST":
        code = request.POST.get("code", "").strip().upper()
        exam = Exam.objects.filter(code=code, published=True).first()
        if exam:
            request.session["student_exam_id"] = exam.id
            return redirect("take_exam")
        error = "এই code-এর কোনো প্রকাশিত পরীক্ষা পাওয়া যায়নি।"
    return render(request, "join.html", {"error": error})


def take_exam(request):
    exam_id = request.session.get("student_exam_id")
    if not exam_id:
        return redirect("join")
    exam = get_object_or_404(Exam, id=exam_id, published=True)
    questions = attach_question_images(exam, exam.get_questions())
    return render(request, "exam.html", {
        "exam": exam,
        "questions": questions,
    })


def submit_exam(request):
    if request.method != "POST":
        return redirect("join")

    exam_id = request.session.get("student_exam_id")
    if not exam_id:
        return redirect("join")

    exam = get_object_or_404(Exam, id=exam_id, published=True)
    name = request.POST.get("name", "").strip()
    student_id = request.POST.get("student_id", "").strip()
    student_email = request.POST.get("student_email", "").strip()
    questions = attach_question_images(exam, exam.get_questions())

    if not name and not student_id:
        return render(request, "exam.html", {
            "exam": exam,
            "questions": questions,
            "error": "নাম এবং রোল/ID লিখুন।",
        })
    if not name:
        return render(request, "exam.html", {
            "exam": exam,
            "questions": questions,
            "error": "তোমার পুরো নাম লিখুন।",
        })
    if not student_id:
        return render(request, "exam.html", {
            "exam": exam,
            "questions": questions,
            "error": "রোল / ID অবশ্যই দিতে হবে।",
        })
    if student_email:
        try:
            validate_email(student_email)
        except ValidationError:
            return render(request, "exam.html", {
                "exam": exam,
                "questions": questions,
                "error": "সঠিক ইমেইল ঠিকানা লিখুন।",
            })

    answers = {}
    score = 0
    review = []
    for index, question in enumerate(questions):
        answer = request.POST.get(f"question_{index}")
        answers[str(index)] = answer
        is_correct = answer == question["answer"]
        if is_correct:
            score += 1

        selected_text = "উত্তর দেননি"
        correct_text = "উত্তরমালা নেই"
        for option in question["options"]:
            if option["letter"] == answer:
                selected_text = option["text"]
            if option["letter"] == question["answer"]:
                correct_text = option["text"]

        review.append({
            "number": index + 1,
            "text": question["text"],
            "stimulus": question.get("stimulus"),
            "image_url": question.get("image_url"),
            "options": question["options"],
            "selected_letter": answer,
            "selected_text": selected_text,
            "correct_letter": question["answer"],
            "correct_text": correct_text,
            "is_correct": is_correct,
        })

    submission = Submission.objects.create(
        exam=exam,
        student_name=name,
        student_id=student_id,
        student_email=student_email,
        answers=answers,
        score=score,
        total=len(questions),
    )
    email_status = None
    if student_email:
        result_url = request.build_absolute_uri(
            f"/submission/{submission.id}/pdf/?code={submission.history_code}"
        )
        try:
            sent_count = send_mail(
                subject=f"{exam.title} — পরীক্ষার ফলাফল",
                message=(
                    f"নাম: {name}\n"
                    f"রোল/ID: {student_id}\n"
                    f"পরীক্ষা: {exam.title}\n"
                    f"প্রাপ্ত নম্বর: {score}/{len(questions)}\n"
                    f"History Code: {submission.history_code}\n"
                    f"ফলাফল PDF: {result_url}\n"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[student_email],
                fail_silently=False,
            )
            email_status = "sent" if sent_count else "failed"
        except Exception:
            email_status = "failed"
            logger.exception("Could not send exam result email to %s", student_email)
    request.session.pop("student_exam_id", None)
    return render(request, "result.html", {
        "title": exam.title,
        "name": name,
        "score": score,
        "total": len(questions),
        "review": review,
        "history_code": submission.history_code,
        "submission_id": submission.id,
        "email_status": email_status,
        "student_email": student_email,
    })


def history(request):
    code = request.GET.get("code", "").strip().upper()
    submissions = []
    error = None
    if code:
        submissions = Submission.objects.filter(history_code=code).select_related("exam").order_by("-submitted_at")
        if not submissions:
            error = "এই History Code দিয়ে কোনো পরীক্ষা পাওয়া যায়নি।"
        submissions = [
            {"submission": submission, "review": submission.get_review()}
            for submission in submissions
        ]
    return render(request, "history.html", {
        "code": code,
        "submissions": submissions,
        "error": error,
    })


def submission_pdf(request, submission_id):
    submission = get_object_or_404(Submission, id=submission_id)
    requested_code = request.GET.get("code", "").strip().upper()
    if not request.user.is_authenticated and requested_code != submission.history_code:
        return HttpResponse("Invalid history code", status=403)

    response = HttpResponse(content_type="application/pdf")
    preview = request.GET.get("preview") == "1"
    disposition = "inline" if preview else "attachment"
    response["Content-Disposition"] = (
        f'{disposition}; filename="exam-{submission.history_code}.pdf"'
    )
    font_path = (settings.BASE_DIR / "fonts" / "kalpurush.ttf").resolve()
    if not font_path.exists():
        return HttpResponse("Bangla font is missing", status=500)
    review = submission.get_review()
    for item in review:
        if item.get("image_url"):
            item["image_url"] = request.build_absolute_uri(item["image_url"])

    html = render_to_string("submission_pdf.html", {
        "submission": submission,
        "exam": submission.exam,
        "review": review,
        "font_url": font_path.resolve().as_uri(),
    })

    with tempfile.TemporaryDirectory(prefix="exam-pdf-") as temp_dir:
        html_path = os.path.join(temp_dir, "exam.html")
        pdf_path = os.path.join(temp_dir, "exam.pdf")
        with open(html_path, "w", encoding="utf-8") as html_file:
            html_file.write(html)

        candidates = [
            shutil.which("msedge"),
            shutil.which("msedge.exe"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
        edge = next((path for path in candidates if path and os.path.exists(path)), None)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=edge,
                args=["--no-sandbox", "--disable-gpu"],
            )
            page = browser.new_page(viewport={"width": 794, "height": 1123})
            page.goto(Path(html_path).as_uri(), wait_until="networkidle", timeout=60000)
            page.emulate_media(media="print")
            page.pdf(
                path=pdf_path,
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
                display_header_footer=False,
                margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            )
            browser.close()

        with open(pdf_path, "rb") as pdf_file:
            response.write(pdf_file.read())
    return response

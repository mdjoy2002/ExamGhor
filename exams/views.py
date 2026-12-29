import base64
import mimetypes
from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from django.template.loader import render_to_string

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.templatetags.static import static
from django.urls import reverse
from django.utils.http import content_disposition_header
import logging
import shutil
import subprocess
import tempfile
import os
import unicodedata
from pathlib import Path
from playwright.sync_api import Error as PlaywrightError, sync_playwright
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BalancedColumns,
    Image as ReportLabImage,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from xml.sax.saxutils import escape

from .forms import ExamCodeRequestForm, SupportQuestionForm
from .emailing import send_branded_email
from .models import Exam, Submission

logger = logging.getLogger(__name__)


def _pdf_image_data_uri(image_file):
    content_type = mimetypes.guess_type(image_file.name)[0]
    if not content_type or not content_type.startswith("image/"):
        raise ValueError(f"Unsupported question image type: {image_file.name}")

    with image_file.open("rb") as source:
        image_data = base64.b64encode(source.read()).decode("ascii")
    return f"data:{content_type};base64,{image_data}"


def _pdf_student_filename(name):
    safe_characters = []
    for character in name.strip():
        if character.isspace():
            if safe_characters and safe_characters[-1] != "-":
                safe_characters.append("-")
            continue
        if unicodedata.category(character)[0] in {"L", "M", "N"} or character in "-_":
            safe_characters.append(character)
    return "".join(safe_characters).strip("-_") or "student"


def _reportlab_submission_pdf(submission, review, font_path):
    font_name = "ExamGhorKalpurush"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
    pdfmetrics.registerFontFamily(
        font_name,
        normal=font_name,
        bold=font_name,
        italic=font_name,
        boldItalic=font_name,
    )

    def safe_text(value):
        return escape("" if value is None else str(value)).replace("\n", "<br/>")

    exam = submission.exam
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=22 * mm,
        bottomMargin=18 * mm,
        title=exam.title,
        author="Exam Ghor",
    )
    brand_style = ParagraphStyle(
        "ExamGhorBrand",
        fontName=font_name,
        fontSize=15,
        leading=19,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1f2a6b"),
        spaceAfter=2 * mm,
        shaping=True,
    )
    title_style = ParagraphStyle(
        "ExamGhorTitle",
        fontName=font_name,
        fontSize=12,
        leading=16,
        alignment=TA_CENTER,
        spaceAfter=2 * mm,
        shaping=True,
    )
    body_style = ParagraphStyle(
        "ExamGhorBody",
        fontName=font_name,
        fontSize=9,
        leading=13,
        spaceAfter=1 * mm,
        shaping=True,
    )
    question_style = ParagraphStyle(
        "ExamGhorQuestion",
        parent=body_style,
        fontSize=10,
        leading=14,
        textColor=colors.HexColor("#1f2a6b"),
        spaceBefore=2 * mm,
    )
    option_style = ParagraphStyle(
        "ExamGhorOption",
        parent=body_style,
        leftIndent=3 * mm,
    )
    answer_style = ParagraphStyle(
        "ExamGhorAnswer",
        parent=body_style,
        textColor=colors.HexColor("#176b49"),
        spaceBefore=1 * mm,
        spaceAfter=2 * mm,
    )
    footer_style = ParagraphStyle(
        "ExamGhorFooter",
        parent=body_style,
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#666666"),
        spaceAfter=0,
    )
    watermark_style = ParagraphStyle(
        "ExamGhorWatermark",
        parent=brand_style,
        fontSize=30,
        leading=36,
        textColor=colors.HexColor("#e6e8f0"),
        spaceAfter=0,
    )

    def draw_page(page_canvas, doc):
        page_canvas.saveState()
        if exam.pdf_watermark_enabled:
            page_canvas.saveState()
            page_canvas.translate(A4[0] / 2, A4[1] / 2)
            page_canvas.rotate(35)
            watermark = Paragraph(safe_text(exam.pdf_watermark_text), watermark_style)
            watermark_width, _ = watermark.wrap(A4[0] * 0.9, A4[1] * 0.2)
            watermark.drawOn(page_canvas, -watermark_width / 2, 0)
            page_canvas.restoreState()
        footer = Paragraph(
            safe_text(f"{exam.pdf_footer_text} | History Code: {submission.history_code}"),
            footer_style,
        )
        footer.wrap(doc.width - 15 * mm, 10 * mm)
        footer.drawOn(page_canvas, doc.leftMargin, 7 * mm)
        page_canvas.setFillColor(colors.HexColor("#666666"))
        page_canvas.setFont(font_name, 8)
        page_canvas.drawRightString(A4[0] - doc.rightMargin, 9 * mm, f"Page {doc.page}")
        page_canvas.restoreState()

    story = [
        Paragraph("Exam Ghor", brand_style),
        Paragraph(safe_text(exam.title), title_style),
    ]
    metadata = []
    if exam.institution:
        metadata.append(safe_text(exam.institution))
    if exam.class_section:
        metadata.append(f"শ্রেণি: {safe_text(exam.class_section.name)}")
    elif exam.class_name:
        metadata.append(f"শ্রেণি: {safe_text(exam.class_name)}")
    if exam.subject_section:
        metadata.append(f"বিষয়: {safe_text(exam.subject_section.name)}")
    elif exam.subject:
        metadata.append(f"বিষয়: {safe_text(exam.subject)}")
    metadata.extend([f"সময়: {safe_text(exam.duration)} মিনিট"])
    if exam.full_marks:
        metadata.append(f"পূর্ণমান: {safe_text(exam.full_marks)}")
    if exam.exam_date:
        metadata.append(f"তারিখ: {safe_text(exam.exam_date)}")
    if metadata:
        story.append(Paragraph(" | ".join(metadata), body_style))
    if exam.instruction:
        story.append(Paragraph(f"<b>{safe_text(exam.instruction)}</b>", body_style))

    student_rows = [
        [Paragraph("<b>নাম:</b>", body_style), Paragraph(safe_text(submission.student_name), body_style)],
        [Paragraph("<b>স্কোর:</b>", body_style), Paragraph(
            f"{safe_text(submission.score)}/{safe_text(submission.total)}", body_style
        )],
    ]
    if submission.student_id:
        student_rows.insert(
            1,
            [Paragraph("<b>রোল/ID:</b>", body_style), Paragraph(safe_text(submission.student_id), body_style)],
        )
    student_table = Table(student_rows, colWidths=[30 * mm, document.width - 30 * mm])
    student_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f2")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#c8d3cc")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.extend([Spacer(1, 2 * mm), student_table, Spacer(1, 4 * mm)])

    question_flowables = []
    for item in review:
        question_flowables.append(Paragraph(
            f"<b>{safe_text(item['number'])}. {safe_text(item['text'])}</b>",
            question_style,
        ))
        stimulus = item.get("stimulus")
        if stimulus:
            stimulus_text = safe_text(stimulus.get("head", ""))
            stimulus_lines = stimulus.get("body", [])
            if stimulus_lines:
                stimulus_text += "<br/>" + "<br/>".join(safe_text(line) for line in stimulus_lines)
            question_flowables.append(Paragraph(stimulus_text, body_style))

        image_file = item.get("image_file")
        if image_file:
            with image_file.open("rb") as source:
                image = ReportLabImage(
                    BytesIO(source.read()),
                    width=document.width,
                    height=38 * mm,
                    kind="bound",
                )
            image.hAlign = "CENTER"
            question_flowables.append(image)

        option_paragraphs = [
            Paragraph(f"{safe_text(option['letter'])}. {safe_text(option['text'])}", option_style)
            for option in item.get("options", [])
        ]
        if exam.pdf_option_layout == "grid":
            option_rows = []
            for index in range(0, len(option_paragraphs), 2):
                row = option_paragraphs[index:index + 2]
                if len(row) == 1:
                    row.append("")
                option_rows.append(row)
            if option_rows:
                question_flowables.append(
                    Table(option_rows, colWidths=[document.width / 2] * 2)
                )
        else:
            question_flowables.extend(option_paragraphs)

        correct_answer = f"{item.get('correct_letter')}. {item.get('correct_text')}"
        selected_letter = item.get("selected_letter")
        selected_answer = (
            f"{selected_letter}. {item.get('selected_text')}"
            if selected_letter else "উত্তর দেননি"
        )
        question_flowables.append(Paragraph(
            f"<b>সঠিক উত্তর:</b> {safe_text(correct_answer)} &nbsp; "
            f"<b>আপনার উত্তর:</b> {safe_text(selected_answer)}",
            answer_style,
        ))

    if question_flowables:
        story.append(BalancedColumns(
            question_flowables,
            nCols=int(exam.pdf_columns),
            innerPadding=12,
            vLinesStrokeColor=colors.HexColor("#bbbbbb"),
            vLinesStrokeWidth=0.35,
        ))

    document.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    return output.getvalue()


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


def guide(request):
    form = SupportQuestionForm(
        request.POST if request.method == "POST" else None,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(
            request,
            "আপনার প্রশ্নটি জমা হয়েছে। Admin উত্তর দিলে এই ইমেইলে জানানো হবে।",
        )
        return redirect(f"{reverse('guide')}?tab=faq")

    active_tab = "faq" if request.GET.get("tab") == "faq" or request.method == "POST" else "code"
    return render(request, "guide.html", {
        "question_form": form,
        "active_tab": active_tab,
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


def request_exam_code(request):
    initial = {}
    exam_id = request.GET.get("exam")
    if exam_id:
        initial["exam"] = Exam.objects.filter(pk=exam_id, published=True).first()

    form = ExamCodeRequestForm(
        request.POST if request.method == "POST" else None,
        initial=initial,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(
            request,
            "আপনার অনুরোধটি জমা হয়েছে। Admin অনুমোদন করলে নির্বাচিত পরীক্ষার code ইমেইলে পাঠানো হবে।",
        )
        return redirect("request_code")

    return render(request, "request_code.html", {"form": form})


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

    if not name:
        return render(request, "exam.html", {
            "exam": exam,
            "questions": questions,
            "error": "তোমার পুরো নাম লিখুন।",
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
        email_lines = [f"নাম: {name}"]
        if student_id:
            email_lines.append(f"রোল/ID: {student_id}")
        email_lines.extend([
            f"পরীক্ষা: {exam.title}",
            f"প্রাপ্ত নম্বর: {score}/{len(questions)}",
            f"History Code: {submission.history_code}",
            f"ফলাফল PDF: {result_url}",
        ])
        try:
            sent_count = send_branded_email(
                f"{exam.title} — পরীক্ষার ফলাফল",
                "\n".join(email_lines),
                "emails/exam_result.html",
                {
                    "heading": "পরীক্ষার ফলাফল তৈরি",
                    "intro": f"{exam.title} পরীক্ষাটি সম্পন্ন করার জন্য ধন্যবাদ।",
                    "preheader": f"{exam.title} পরীক্ষায় আপনার ফলাফল {score}/{len(questions)}",
                    "name": name,
                    "student_id": student_id,
                    "exam_title": exam.title,
                    "score": score,
                    "total": len(questions),
                    "history_code": submission.history_code,
                    "result_url": result_url,
                    "owl_url": request.build_absolute_uri(static("owl.gif")),
                },
                [student_email],
            )
            email_status = "sent" if sent_count else "failed"
        except Exception:
            email_status = "failed"
            logger.exception("Could not send exam result email for submission %s", submission.pk)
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
    student_name = _pdf_student_filename(submission.student_name)
    response["Content-Disposition"] = content_disposition_header(
        as_attachment=not preview,
        filename=f"{student_name}-Exam-Ghor.pdf",
    )
    font_path = (settings.BASE_DIR / "fonts" / "kalpurush.ttf").resolve()
    if not font_path.exists():
        return HttpResponse("Bangla font is missing", status=500)
    review = submission.get_review()
    for item in review:
        image_file = item.get("image_file")
        if image_file:
            item["image_url"] = _pdf_image_data_uri(image_file)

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

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    executable_path=edge,
                    args=["--no-sandbox", "--disable-gpu"],
                )
                try:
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
                finally:
                    browser.close()
        except PlaywrightError as error:
            logger.warning(
                "Playwright could not render submission %s; using ReportLab fallback: %s",
                submission.pk,
                error,
            )
            response.write(_reportlab_submission_pdf(submission, review, font_path))
        else:
            with open(pdf_path, "rb") as pdf_file:
                response.write(pdf_file.read())
    return response

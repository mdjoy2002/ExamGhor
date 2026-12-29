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
try:
    from playwright.sync_api import Error as PlaywrightError, sync_playwright
except ImportError:
    PlaywrightError = Exception
    sync_playwright = None

try:
    from weasyprint import HTML as WeasyHTML
except Exception:
    WeasyHTML = None

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BalancedColumns,
    Image as ReportLabImage,
    KeepTogether,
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


def _draw_pdf_owl(page_canvas, x, y, size):
    scale = size / 200

    def point(svg_x, svg_y):
        return x + svg_x * scale, y + (190 - svg_y) * scale

    def ellipse(center_x, center_y, radius_x, radius_y, color):
        page_canvas.setFillColor(colors.HexColor(color))
        page_canvas.ellipse(
            x + (center_x - radius_x) * scale,
            y + (190 - center_y - radius_y) * scale,
            x + (center_x + radius_x) * scale,
            y + (190 - center_y + radius_y) * scale,
            stroke=0,
            fill=1,
        )

    def triangle(points, color):
        path = page_canvas.beginPath()
        path.moveTo(*point(*points[0]))
        for svg_x, svg_y in points[1:]:
            path.lineTo(*point(svg_x, svg_y))
        path.close()
        page_canvas.setFillColor(colors.HexColor(color))
        page_canvas.drawPath(path, stroke=0, fill=1)

    triangle([(50, 55), (45, 15), (85, 40)], "#ff8a3d")
    triangle([(150, 55), (155, 15), (115, 40)], "#ff8a3d")
    ellipse(100, 108, 68, 76, "#ff8a3d")
    ellipse(100, 140, 40, 36, "#fff0c9")
    ellipse(76, 88, 25, 25, "#ffffff")
    ellipse(124, 88, 25, 25, "#ffffff")
    ellipse(78, 90, 11, 11, "#1f2a6b")
    ellipse(122, 90, 11, 11, "#1f2a6b")
    triangle([(90, 108), (110, 108), (100, 124)], "#ffbe0b")
    ellipse(42, 128, 22, 40, "#e56a22")
    ellipse(158, 128, 22, 40, "#e56a22")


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
        topMargin=8 * mm if exam.pdf_header_first_page_only else 44 * mm,
        bottomMargin=14 * mm,
        title=exam.title,
        author="Exam Ghor",
    )
    institution_style = ParagraphStyle(
        "ExamGhorInstitution",
        fontName=font_name,
        fontSize=11,
        leading=14,
        alignment=TA_CENTER,
        spaceAfter=0,
        shaping=True,
    )
    title_style = ParagraphStyle(
        "ExamGhorTitle",
        fontName=font_name,
        fontSize=13,
        leading=16,
        alignment=TA_CENTER,
        spaceAfter=0,
        shaping=True,
    )
    body_style = ParagraphStyle(
        "ExamGhorBody",
        fontName=font_name,
        fontSize=exam.pdf_font_size,
        leading=exam.pdf_font_size * 1.3,
        spaceAfter=1 * mm,
        shaping=True,
    )
    metadata_style = ParagraphStyle(
        "ExamGhorMetadata",
        parent=body_style,
        fontSize=8,
        leading=10,
        alignment=TA_CENTER,
    )
    student_style = ParagraphStyle(
        "ExamGhorStudent",
        parent=body_style,
        fontSize=8,
        leading=10,
        spaceAfter=0,
    )
    student_center_style = ParagraphStyle(
        "ExamGhorStudentCenter",
        parent=student_style,
        alignment=TA_CENTER,
    )
    student_right_style = ParagraphStyle(
        "ExamGhorStudentRight",
        parent=student_style,
        alignment=TA_RIGHT,
    )
    question_style = ParagraphStyle(
        "ExamGhorQuestion",
        parent=body_style,
        textColor=colors.HexColor("#1f2a6b"),
        spaceBefore=0,
        spaceAfter=1 * mm,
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
    stimulus_style = ParagraphStyle(
        "ExamGhorStimulus",
        parent=body_style,
        fontSize=8,
        leading=10,
        spaceAfter=0,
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
        parent=body_style,
        fontSize=13,
        leading=16,
        textColor=colors.HexColor("#37416e"),
        spaceAfter=0,
    )

    header_rows = []
    if exam.institution:
        header_rows.append([
            Paragraph(f"<b>{safe_text(exam.institution)}</b>", institution_style)
        ])
    header_rows.append([
        Paragraph(f"<b>{safe_text(exam.title)}</b>", title_style)
    ])
    metadata = []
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
    header_rows.append([Paragraph(" | ".join(metadata), metadata_style)])
    if exam.instruction:
        header_rows.append([
            Paragraph(f"<b>{safe_text(exam.instruction)}</b>", metadata_style)
        ])

    header_content_width = document.width - 8 * mm
    student_cells = [
        Paragraph(f"নাম: {safe_text(submission.student_name)}", student_style),
        Paragraph(
            f"রোল/ID: {safe_text(submission.student_id)}" if submission.student_id else "",
            student_center_style,
        ),
        Paragraph(
            f"স্কোর: {safe_text(submission.score)}/{safe_text(submission.total)}",
            student_right_style,
        ),
    ]
    student_table = Table(
        [student_cells],
        colWidths=[header_content_width / 3] * 3,
    )
    student_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    header_rows.append([student_table])
    header_table = Table(header_rows, colWidths=[document.width])
    header_table.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#222222")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 1 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1 * mm),
    ]))

    def draw_page(page_canvas, doc):
        page_canvas.saveState()
        if exam.pdf_watermark_enabled:
            page_canvas.saveState()
            page_canvas.translate(A4[0] / 2, A4[1] * 0.55)
            page_canvas.rotate(30)
            page_canvas.setFillAlpha(0.16)
            owl_size = 22 * mm
            watermark = Paragraph(
                f"{safe_text(exam.pdf_watermark_text)} &nbsp; | &nbsp; <b>Exam Ghor</b>",
                watermark_style,
            )
            watermark_width, watermark_height = watermark.wrap(A4[0] * 0.84, 25 * mm)
            watermark_left = -(owl_size + 4 * mm + watermark_width) / 2
            _draw_pdf_owl(page_canvas, watermark_left, -owl_size / 2, owl_size)
            watermark.drawOn(
                page_canvas,
                watermark_left + owl_size + 4 * mm,
                -watermark_height / 2,
            )
            page_canvas.restoreState()
        if not exam.pdf_header_first_page_only:
            _, header_height = header_table.wrap(doc.width, doc.topMargin - 8 * mm)
            header_table.drawOn(
                page_canvas,
                doc.leftMargin,
                A4[1] - 8 * mm - header_height,
            )
        footer = Paragraph(safe_text(exam.pdf_footer_text), footer_style)
        footer.wrap(doc.width - 15 * mm, 10 * mm)
        footer.drawOn(page_canvas, doc.leftMargin, 7 * mm)
        page_canvas.setFillColor(colors.HexColor("#666666"))
        page_canvas.setFont(font_name, 8)
        page_canvas.drawRightString(A4[0] - doc.rightMargin, 9 * mm, f"Page {doc.page}")
        page_canvas.restoreState()

    story = (
        [header_table, Spacer(1, 2 * mm)]
        if exam.pdf_header_first_page_only else []
    )

    n_columns = int(exam.pdf_columns)
    column_gap = 4 * mm
    column_width = (
        document.width - column_gap * (n_columns - 1) - 12
    ) / n_columns
    question_flowables = []
    for item in review:
        question_parts = [Paragraph(
            f"<b>{safe_text(item['number'])}. {safe_text(item['text'])}</b>",
            question_style,
        )]
        stimulus = item.get("stimulus")
        if stimulus:
            stimulus_text = safe_text(stimulus.get("head", ""))
            stimulus_lines = stimulus.get("body", [])
            if stimulus_lines:
                stimulus_text += "<br/>" + "<br/>".join(safe_text(line) for line in stimulus_lines)
            stimulus_table = Table(
                [[Paragraph(stimulus_text, stimulus_style)]],
                colWidths=[column_width],
            )
            stimulus_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f2")),
                ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#176b49")),
                ("LEFTPADDING", (0, 0), (-1, -1), 1.5 * mm),
                ("RIGHTPADDING", (0, 0), (-1, -1), 1.5 * mm),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5 * mm),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5 * mm),
            ]))
            question_parts.append(stimulus_table)

        image_file = item.get("image_file")
        if image_file:
            with image_file.open("rb") as source:
                image = ReportLabImage(
                    BytesIO(source.read()),
                    width=column_width,
                    height=38 * mm,
                    kind="bound",
                )
            image.hAlign = "CENTER"
            question_parts.append(image)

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
                question_parts.append(
                    Table(option_rows, colWidths=[column_width / 2] * 2)
                )
        else:
            question_parts.extend(option_paragraphs)

        correct_answer = f"{item.get('correct_letter')}. {item.get('correct_text')}"
        question_parts.append(Paragraph(
            f"<b>সঠিক উত্তর:</b> {safe_text(correct_answer)}",
            answer_style,
        ))
        if exam.pdf_compact_layout:
            question_flowables.extend(question_parts)
        else:
            question_flowables.append(KeepTogether(question_parts))

    if question_flowables:
        story.append(BalancedColumns(
            question_flowables,
            nCols=n_columns,
            innerPadding=column_gap,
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
            error = "এই History Code দিয়ে কোনো পরীক্ষা পাওয়া যায়নি।"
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

    # 1) Local PC / Edge / Playwright (same-to-same Chromium PDF)
    if sync_playwright is not None:
        try:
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

                with open(pdf_path, "rb") as pdf_file:
                    response.write(pdf_file.read())
            return response
        except Exception as error:
            logger.warning(
                "Playwright could not render submission %s; trying WeasyPrint: %s",
                submission.pk,
                error,
            )

    # 2) PythonAnywhere fallback: WeasyPrint (proper Bangla shaping + CSS)
    if WeasyHTML is not None:
        try:
            pdf_bytes = WeasyHTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()
            response.write(pdf_bytes)
            return response
        except Exception as error:
            logger.warning(
                "WeasyPrint could not render submission %s; falling back to browser print: %s",
                submission.pk,
                error,
            )

    # 3) Final fallback: exact HTML page with print/Save-as-PDF bar (never breaks Bangla)
    print_toolbar = """
    <style>
      @media print { .exam-print-toolbar { display: none !important; } }
      .exam-print-toolbar {
        position: sticky; top: 0; z-index: 9999;
        background: #111827; color: #fff; padding: 10px 16px;
        display: flex; justify-content: space-between; align-items: center;
        font-family: sans-serif;
      }
      .exam-print-toolbar button {
        background: #16a34a; color: #fff; border: 0; border-radius: 6px;
        padding: 8px 16px; font-weight: 600; cursor: pointer;
      }
    </style>
    <div class="exam-print-toolbar">
      <span>প্রিন্ট ডায়ালগ থেকে "Save as PDF" সিলেক্ট করে ডাউনলোড করুন</span>
      <button type="button" onclick="window.print()">Download / Print PDF</button>
    </div>
    """
    if "</body>" in html:
        html = html.replace("</body>", f"{print_toolbar}</body>", 1)
    else:
        html = print_toolbar + html

    return HttpResponse(html, content_type="text/html; charset=utf-8")
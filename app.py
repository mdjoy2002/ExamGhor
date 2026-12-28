import json
import re
import secrets
import sqlite3
from pathlib import Path

from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "exam.db"

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            title TEXT NOT NULL,
            duration INTEGER NOT NULL,
            questions TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER NOT NULL,
            student_name TEXT NOT NULL,
            student_id TEXT NOT NULL,
            answers TEXT NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            submitted_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(exam_id) REFERENCES exams(id)
        );
        """
    )
    db.close()


init_db()


def bn_to_int(value):
    digits = str(value).translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))
    try:
        return int(digits)
    except ValueError:
        return None


def parse_answer_key(text):
    answers = {}
    for match in re.finditer(r"([০-৯0-9]+)\s*[.\-–—:=)]*\s*([কখগঘ])", text):
        number = bn_to_int(match.group(1))
        if number:
            answers[number - 1] = match.group(2)
    if answers:
        return answers

    letters = re.findall(r"[কখগঘ]", text)
    return {index: letter for index, letter in enumerate(letters)}


def parse_questions(text, answer_text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    questions = []
    current = None

    for line in lines:
        question_match = re.match(r"^([০-৯0-9]+)\s*[.।]\s*(.*)$", line)
        if question_match:
            if current:
                questions.append(current)
            current = {"text": question_match.group(2).strip(), "options": []}
            continue

        option_match = re.match(r"^([কখগঘ])\s*[.।]\s*(.*)$", line)
        if option_match and current:
            current["options"].append(
                {"letter": option_match.group(1), "text": option_match.group(2).strip()}
            )
            continue

        if current and not current["options"]:
            current["text"] += " " + line

    if current:
        questions.append(current)

    answer_map = parse_answer_key(answer_text)
    cleaned = []
    for index, question in enumerate(questions):
        if len(question["options"]) == 4:
            cleaned.append(
                {
                    "text": question["text"],
                    "options": question["options"],
                    "answer": answer_map.get(index),
                }
            )
    return cleaned


@app.route("/")
def home():
    db = get_db()
    exams = db.execute(
        "SELECT id, code, title, duration, created_at FROM exams ORDER BY id DESC"
    ).fetchall()
    return render_template("home.html", exams=exams)


@app.route("/maker")
def maker():
    return app.send_static_file("mcq.html")


@app.route("/create", methods=["GET", "POST"])
def create():
    error = None
    created_code = None
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        duration = request.form.get("duration", "").strip()
        code = request.form.get("code", "").strip().upper()
        source = request.form.get("questions", "").strip()
        answer_key = request.form.get("answer_key", "").strip()

        if not title or not duration or not code or not source or not answer_key:
            error = "সব তথ্য পূরণ করুন।"
        elif not re.fullmatch(r"[A-Z0-9]{4,12}", code):
            error = "Exam code অবশ্যই ৪-১২ অক্ষরের ইংরেজি অক্ষর বা সংখ্যা হতে হবে।"
        else:
            try:
                duration_minutes = int(duration)
            except ValueError:
                duration_minutes = 0
            questions = parse_questions(source, answer_key)

            if duration_minutes < 1:
                error = "সময় কমপক্ষে ১ মিনিট দিন।"
            elif len(questions) < 1:
                error = "সঠিক ফরম্যাটে কমপক্ষে একটি চার-অপশনযুক্ত প্রশ্ন দিন।"
            elif any(question["answer"] not in {"ক", "খ", "গ", "ঘ"} for question in questions):
                error = "প্রতিটি প্রশ্নের জন্য উত্তরমালা দিন (ক/খ/গ/ঘ)।"
            else:
                db = get_db()
                try:
                    db.execute(
                        "INSERT INTO exams (code, title, duration, questions) VALUES (?, ?, ?, ?)",
                        (code, title, duration_minutes, json.dumps(questions, ensure_ascii=False)),
                    )
                    db.commit()
                    created_code = code
                except sqlite3.IntegrityError:
                    error = "এই Exam code আগে ব্যবহার হয়েছে। অন্য একটি code দিন।"

    return render_template("create.html", error=error, created_code=created_code)


@app.route("/join", methods=["GET", "POST"])
def join():
    error = None
    if request.method == "POST":
        code = request.form.get("code", "").strip().upper()
        db = get_db()
        exam = db.execute("SELECT * FROM exams WHERE code = ?", (code,)).fetchone()
        if exam:
            session["student_exam_id"] = exam["id"]
            return redirect(url_for("exam"))
        error = "এই code-এর কোনো পরীক্ষা পাওয়া যায়নি।"
    return render_template("join.html", error=error)


@app.route("/exam")
def exam():
    exam_id = session.get("student_exam_id")
    if not exam_id:
        return redirect(url_for("join"))
    db = get_db()
    exam_row = db.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
    if not exam_row:
        session.pop("student_exam_id", None)
        return redirect(url_for("join"))

    questions = json.loads(exam_row["questions"])
    return render_template("exam.html", exam=exam_row, questions=questions)


@app.route("/submit", methods=["POST"])
def submit():
    exam_id = session.get("student_exam_id")
    if not exam_id:
        return redirect(url_for("join"))

    db = get_db()
    exam_row = db.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
    if not exam_row:
        return redirect(url_for("join"))

    name = request.form.get("name", "").strip()
    student_id = request.form.get("student_id", "").strip()
    if not name or not student_id:
        return render_template("exam.html", exam=exam_row, questions=json.loads(exam_row["questions"]),
                               error="নাম এবং রোল/ID লিখুন।")

    questions = json.loads(exam_row["questions"])
    answers = {}
    score = 0
    for index, question in enumerate(questions):
        answer = request.form.get(f"question_{index}")
        answers[str(index)] = answer
        if answer == question["answer"]:
            score += 1

    db.execute(
        "INSERT INTO results (exam_id, student_name, student_id, answers, score, total) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (exam_id, name, student_id, json.dumps(answers, ensure_ascii=False), score, len(questions)),
    )
    db.commit()
    session.pop("student_exam_id", None)

    return render_template(
        "result.html",
        title=exam_row["title"],
        name=name,
        score=score,
        total=len(questions),
    )


@app.route("/results")
def results():
    db = get_db()
    rows = db.execute(
        """
        SELECT r.student_name, r.student_id, r.score, r.total, r.submitted_at,
               e.title, e.code
        FROM results r
        JOIN exams e ON e.id = r.exam_id
        ORDER BY r.submitted_at DESC
        """
    ).fetchall()
    return render_template("results.html", rows=rows)


@app.route("/api/exams")
def api_exams():
    db = get_db()
    rows = db.execute("SELECT code, title, duration FROM exams").fetchall()
    return jsonify([dict(row) for row in rows])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)

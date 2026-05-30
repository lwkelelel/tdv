from flask import Flask, render_template, request, redirect, url_for, session, flash, g, send_from_directory
import sqlite3
from pathlib import Path
from functools import wraps
from datetime import datetime
from werkzeug.utils import secure_filename
import uuid

app = Flask(__name__)
app.secret_key = "the-deadline-vault-secret-key"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
DB_PATH = DATA_DIR / "portal.db"

ALLOWED_EXTENSIONS = {"pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "txt", "png", "jpg", "jpeg", "zip", "rar"}


def ensure_dirs():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def get_db():
    if "db" not in g:
        ensure_dirs()
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_one(sql, params=()):
    return get_db().execute(sql, params).fetchone()


def query_all(sql, params=()):
    return get_db().execute(sql, params).fetchall()


def execute(sql, params=()):
    db = get_db()
    cur = db.execute(sql, params)
    db.commit()
    return cur


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_column(table_name, column_name, definition):
    columns = [row["name"] for row in query_all(f"PRAGMA table_info({table_name})")]
    if column_name not in columns:
        execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def save_uploaded_file(file_storage):
    if not file_storage or not file_storage.filename:
        return None, None, None
    original_name = file_storage.filename
    if not allowed_file(original_name):
        return "Недопустимый формат файла.", None, None
    ext = original_name.rsplit(".", 1)[1].lower()
    stored_name = f"{uuid.uuid4().hex}.{ext}"
    file_storage.save(UPLOAD_DIR / stored_name)
    return None, original_name, stored_name


def remove_uploaded_file(stored_filename):
    if stored_filename:
        path = UPLOAD_DIR / stored_filename
        if path.exists():
            path.unlink()


def init_db():
    db = get_db()
    db.executescript("""
                     CREATE TABLE IF NOT EXISTS users
                     (
                         id
                         INTEGER
                         PRIMARY
                         KEY
                         AUTOINCREMENT,
                         full_name
                         TEXT
                         NOT
                         NULL,
                         email
                         TEXT
                         NOT
                         NULL
                         UNIQUE,
                         role
                         TEXT
                         NOT
                         NULL
                         CHECK (
                         role
                         IN
                     (
                         'student',
                         'teacher',
                         'moderator',
                         'admin'
                     )),
                         student_group TEXT DEFAULT '',
                         course TEXT DEFAULT '',
                         password TEXT NOT NULL,
                         created_at TEXT NOT NULL
                         );

                     CREATE TABLE IF NOT EXISTS materials
                     (
                         id
                         INTEGER
                         PRIMARY
                         KEY
                         AUTOINCREMENT,
                         title
                         TEXT
                         NOT
                         NULL,
                         type
                         TEXT
                         NOT
                         NULL,
                         description
                         TEXT
                         NOT
                         NULL,
                         content
                         TEXT
                         NOT
                         NULL,
                         author_id
                         INTEGER
                         NOT
                         NULL,
                         target_group
                         TEXT
                         DEFAULT
                         '',
                         status
                         TEXT
                         NOT
                         NULL
                         CHECK (
                         status
                         IN
                     (
                         'pending',
                         'approved',
                         'rejected'
                     )) DEFAULT 'pending',
                         moderator_comment TEXT DEFAULT '',
                         created_at TEXT NOT NULL,
                         updated_at TEXT NOT NULL,
                         FOREIGN KEY
                     (
                         author_id
                     ) REFERENCES users
                     (
                         id
                     ) ON DELETE CASCADE
                         );

                     CREATE TABLE IF NOT EXISTS favorites
                     (
                         id
                         INTEGER
                         PRIMARY
                         KEY
                         AUTOINCREMENT,
                         user_id
                         INTEGER
                         NOT
                         NULL,
                         material_id
                         INTEGER
                         NOT
                         NULL,
                         UNIQUE
                     (
                         user_id,
                         material_id
                     ),
                         FOREIGN KEY
                     (
                         user_id
                     ) REFERENCES users
                     (
                         id
                     ) ON DELETE CASCADE,
                         FOREIGN KEY
                     (
                         material_id
                     ) REFERENCES materials
                     (
                         id
                     )
                       ON DELETE CASCADE
                         );

                     /* ТАБЛИЦА СИСТЕМЫ УПРАВЛЕНИЯ ВЕРСИЯМИ ПО ТРЕБОВАНИЯМ ИЗ ФАЙЛА КУРСОВОГО */
                     CREATE TABLE IF NOT EXISTS material_versions
                     (
                         id
                         INTEGER
                         PRIMARY
                         KEY
                         AUTOINCREMENT,
                         material_id
                         INTEGER
                         NOT
                         NULL,
                         title
                         TEXT
                         NOT
                         NULL,
                         description
                         TEXT
                         NOT
                         NULL,
                         content
                         TEXT
                         NOT
                         NULL,
                         type
                         TEXT
                         NOT
                         NULL,
                         target_group
                         TEXT
                         DEFAULT
                         '',
                         faculty
                         TEXT
                         DEFAULT
                         '',
                         discipline
                         TEXT
                         DEFAULT
                         '',
                         topic
                         TEXT
                         DEFAULT
                         '',
                         original_filename
                         TEXT
                         DEFAULT
                         '',
                         stored_filename
                         TEXT
                         DEFAULT
                         '',
                         created_at
                         TEXT
                         NOT
                         NULL,
                         FOREIGN
                         KEY
                     (
                         material_id
                     ) REFERENCES materials
                     (
                         id
                     ) ON DELETE CASCADE
                         );
                     """)
    db.commit()
    ensure_column('users', 'teacher_department', "TEXT DEFAULT ''")
    ensure_column('users', 'teacher_subject', "TEXT DEFAULT ''")
    ensure_column('users', 'teacher_position', "TEXT DEFAULT ''")
    ensure_column('materials', 'original_filename', "TEXT DEFAULT ''")
    ensure_column('materials', 'stored_filename', "TEXT DEFAULT ''")

    # Новые иерархические поля по требованиям к структуре каталогов вуза
    ensure_column('materials', 'faculty', "TEXT DEFAULT ''")
    ensure_column('materials', 'discipline', "TEXT DEFAULT ''")
    ensure_column('materials', 'topic', "TEXT DEFAULT ''")
    seed_demo()


def seed_demo():
    db = get_db()
    if db.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"] == 0:
        now = now_str()
        demo_users = [
            ("Администратор системы", "admin@vault.ru", "admin", "", "", "admin123", now, "", "", ""),
            ("Модератор контента", "moderator@vault.ru", "moderator", "", "", "moderator123", now, "", "", ""),
            ("Иванова Анна Сергеевна", "teacher@vault.ru", "teacher", "", "", "teacher123", now, "Кафедра ИТ",
             "Python и базы данных", "Старший преподаватель"),
            ("Ахметова Милана Фиделевна", "student@vault.ru", "student", "ИВТ-ПО-202Б", "2", "student123", now, "", "",
             ""),
        ]
        db.executemany("""
                       INSERT INTO users (full_name, email, role, student_group, course, password, created_at,
                                          teacher_department, teacher_subject, teacher_position)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       """, demo_users)
        db.commit()

    if db.execute("SELECT COUNT(*) AS cnt FROM materials").fetchone()["cnt"] == 0:
        teacher = db.execute("SELECT id FROM users WHERE role='teacher' LIMIT 1").fetchone()
        student = db.execute("SELECT id FROM users WHERE role='student' LIMIT 1").fetchone()
        if teacher and student:
            now = now_str()
            demo_materials = [
                ("Дедлайны по проектной деятельности", "Методичка", "Памятка по срокам и структуре отчётов.",
                 "В этом разделе собраны правила сдачи, чек-лист перед отправкой и критерии проверки.", teacher["id"],
                 "ИВТ-ПО-202Б", "approved", "", now, now, "", "", "ИИМР", "Проектная деятельность",
                 "Управление дедлайнами"),
                ("Практическое задание по Python", "Практика", "Задание для самостоятельной работы.",
                 "Подготовьте структуру проекта, реализуйте формы и проверьте валидацию.", teacher["id"], "ИВТ-ПО-202Б",
                 "pending", "", now, now, "", "", "ИИМР", "Программирование на Python", "Flask основы"),
                ("Конспект студента по SQL", "Лекции", "Личный конспект по JOIN и GROUP BY.",
                 "Здесь можно приложить свой конспект или файл для проверки преподавателем и модератором.",
                 student["id"], "ИВТ-ПО-202Б", "pending", "", now, now, "", "", "ИИМР", "Базы данных",
                 "Язык запросов SQL")
            ]
            db.executemany("""
                           INSERT INTO materials
                           (title, type, description, content, author_id, target_group, status, moderator_comment,
                            created_at, updated_at, original_filename, stored_filename, faculty, discipline, topic)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                           """, demo_materials)
            db.commit()


def row_to_user_dict(row):
    if row is None:
        return None
    data = dict(row)
    data["group"] = data.get("student_group", "")
    return data


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    row = query_one("""
                    SELECT id,
                           full_name,
                           email,
                           role,
                           student_group,
                           course,
                           password,
                           created_at,
                           teacher_department,
                           teacher_subject,
                           teacher_position
                    FROM users
                    WHERE id = ?
                    """, (user_id,))
    return row_to_user_dict(row)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not get_current_user():
            flash("Сначала войдите в систему.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not user:
                flash("Сначала войдите в систему.", "error")
                return redirect(url_for("login"))
            if user["role"] not in roles:
                flash("Недостаточно прав для доступа к разделу.", "error")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)

        return wrapped

    return decorator


def favorite_ids(user_id):
    rows = query_all("SELECT material_id FROM favorites WHERE user_id = ?", (user_id,))
    return {row["material_id"] for row in rows}


def can_access_material(user, material):
    if not user or not material:
        return False
    if user["role"] in ("admin", "moderator"):
        return True
    if user["role"] == "teacher":
        return material["author_id"] == user["id"] or material["status"] == "approved"
    if user["role"] == "student":
        return material["author_id"] == user["id"] or material["status"] == "approved"
    return False


@app.before_request
def setup():
    init_db()


@app.context_processor
def inject_globals():
    return {"current_user": get_current_user(), "project_name": "The Deadline Vault"}


@app.route("/")
def home():
    if get_current_user():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register")
def register_choice():
    if get_current_user():
        return redirect(url_for("dashboard"))
    return render_template("register_choice.html")


def validate_common_registration(full_name, email, password, confirm_password, agree):
    errors = {}
    if not full_name:
        errors["full_name"] = "Введите ФИО."
    if not email:
        errors["email"] = "Введите email."
    elif "@" not in email or "." not in email.split("@")[-1]:
        errors["email"] = "Введите корректный email."
    if not password:
        errors["password"] = "Введите пароль."
    elif len(password) < 6:
        errors["password"] = "Пароль должен содержать минимум 6 символов."
    if not confirm_password:
        errors["confirm_password"] = "Подтвердите пароль."
    elif password != confirm_password:
        errors["confirm_password"] = "Пароли не совпадают."
    if not agree:
        errors["agree"] = "Подтвердите согласие на обработку данных."
    if not errors and query_one("SELECT id FROM users WHERE email = ?", (email,)):
        errors["email"] = "Пользователь с таким email уже существует."
    return errors


@app.route("/register/student", methods=["GET", "POST"])
def register_student():
    errors = {}
    form = {"full_name": "", "email": "", "group": "", "course": ""}
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        student_group = request.form.get("group", "").strip()
        course = request.form.get("course", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        agree = request.form.get("agree")
        form = {"full_name": full_name, "email": email, "group": student_group, "course": course}
        errors = validate_common_registration(full_name, email, password, confirm_password, agree)
        if not student_group:
            errors["group"] = "Введите группу."
        if not course:
            errors["course"] = "Выберите курс."
        if not errors:
            execute("""
                    INSERT INTO users (full_name, email, role, student_group, course, password, created_at,
                                       teacher_department, teacher_subject, teacher_position)
                    VALUES (?, ?, 'student', ?, ?, ?, ?, '', '', '')
                    """, (full_name, email, student_group, course, password, now_str()))
            flash("Регистрация студента прошла успешно. Теперь войдите в систему.", "success")
            return redirect(url_for("login"))
    return render_template("register_student.html", form=form, errors=errors)


@app.route("/register/teacher", methods=["GET", "POST"])
def register_teacher():
    errors = {}
    form = {"full_name": "", "email": "", "teacher_department": "", "teacher_subject": "", "teacher_position": ""}
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        teacher_department = request.form.get("teacher_department", "").strip()
        teacher_subject = request.form.get("teacher_subject", "").strip()
        teacher_position = request.form.get("teacher_position", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        agree = request.form.get("agree")
        form = {"full_name": full_name, "email": email, "teacher_department": teacher_department,
                "teacher_subject": teacher_subject, "teacher_position": teacher_position}
        errors = validate_common_registration(full_name, email, password, confirm_password, agree)
        if not teacher_department:
            errors["teacher_department"] = "Укажите кафедру или подразделение."
        if not teacher_subject:
            errors["teacher_subject"] = "Укажите дисциплину или направление."
        if not teacher_position:
            errors["teacher_position"] = "Укажите должность."
        if not errors:
            execute("""
                    INSERT INTO users (full_name, email, role, student_group, course, password, created_at,
                                       teacher_department, teacher_subject, teacher_position)
                    VALUES (?, ?, 'teacher', '', '', ?, ?, ?, ?, ?)
                    """, (full_name, email, password, now_str(), teacher_department, teacher_subject, teacher_position))
            flash("Регистрация преподавателя прошла успешно. Теперь войдите в систему.", "success")
            return redirect(url_for("login"))
    return render_template("register_teacher.html", form=form, errors=errors)


@app.route("/login", methods=["GET", "POST"])
def login():
    errors = {}
    form = {"email": ""}
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        form["email"] = email
        if not email:
            errors["email"] = "Введите email."
        if not password:
            errors["password"] = "Введите пароль."
        if not errors:
            user = query_one("""
                             SELECT id,
                                    full_name,
                                    email,
                                    role,
                                    student_group,
                                    course,
                                    password,
                                    created_at,
                                    teacher_department,
                                    teacher_subject,
                                    teacher_position
                             FROM users
                             WHERE email = ?
                               AND password = ?
                             """, (email, password))
            if user is None:
                errors["general"] = "Неверный email или пароль."
            else:
                session["user_id"] = user["id"]
                flash("Вы успешно вошли в систему.", "success")
                return redirect(url_for("dashboard"))
    return render_template("login.html", form=form, errors=errors)


@app.route("/logout")
def logout():
    session.clear()
    flash("Вы вышли из системы.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    user = get_current_user()
    if user["role"] == "student":
        return redirect(url_for("student_dashboard"))
    if user["role"] == "teacher":
        return redirect(url_for("teacher_dashboard"))
    if user["role"] == "moderator":
        return redirect(url_for("moderator_dashboard"))
    return redirect(url_for("admin_dashboard"))


@app.route("/student")
@roles_required("student")
def student_dashboard():
    user = get_current_user()
    query = request.args.get("q", "").strip().lower()
    material_type = request.args.get("type", "").strip().lower()
    faculty_filter = request.args.get("faculty", "").strip().lower()
    discipline_filter = request.args.get("discipline", "").strip().lower()
    topic_filter = request.args.get("topic", "").strip().lower()
    only_favorites = request.args.get("favorites", "").strip()

    rows = query_all("""
                     SELECT m.*, u.full_name AS author_name
                     FROM materials m
                              JOIN users u ON u.id = m.author_id
                     WHERE m.status = 'approved'
                        OR m.author_id = ?
                     ORDER BY CASE WHEN m.author_id = ? THEN 0 ELSE 1 END, m.updated_at DESC
                     """, (user["id"], user["id"]))
    materials = [dict(row) for row in rows]

    if query:
        materials = [m for m in materials if
                     query in m["title"].lower() or query in m["description"].lower() or query in m[
                         "content"].lower() or query in m["author_name"].lower()]
    if material_type:
        materials = [m for m in materials if m["type"].lower() == material_type]
    if faculty_filter:
        materials = [m for m in materials if faculty_filter in m["faculty"].lower()]
    if discipline_filter:
        materials = [m for m in materials if discipline_filter in m["discipline"].lower()]
    if topic_filter:
        materials = [m for m in materials if topic_filter in m["topic"].lower()]

    favs = favorite_ids(user["id"])
    if only_favorites == "1":
        materials = [m for m in materials if m["id"] in favs]
    return render_template("student.html", user=user, materials=materials, favorites=favs, selected_type=material_type,
                           only_favorites=only_favorites)


@app.route("/teacher")
@roles_required("teacher")
def teacher_dashboard():
    user = get_current_user()
    rows = query_all("""
                     SELECT m.*,
                            CASE
                                WHEN m.status = 'approved' THEN 'Одобрено'
                                WHEN m.status = 'pending' THEN 'На модерации'
                                ELSE 'Отклонено' END AS status_label
                     FROM materials m
                     WHERE m.author_id = ?
                     ORDER BY m.updated_at DESC
                     """, (user["id"],))
    materials = [dict(row) for row in rows]
    stats = {
        "all": len(materials),
        "approved": sum(1 for m in materials if m["status"] == "approved"),
        "pending": sum(1 for m in materials if m["status"] == "pending"),
        "rejected": sum(1 for m in materials if m["status"] == "rejected"),
    }
    return render_template("teacher.html", user=user, materials=materials, stats=stats)


def validate_material_form(form, uploaded_file=None, require_content=False):
    errors = {}
    title = form.get("title", "").strip()
    material_type = form.get("type", "").strip()
    description = form.get("description", "").strip()
    content = form.get("content", "").strip()
    target_group = form.get("target_group", "").strip()
    faculty = form.get("faculty", "").strip()
    discipline = form.get("discipline", "").strip()
    topic = form.get("topic", "").strip()

    if not title:
        errors["title"] = "Введите название."
    if not material_type:
        errors["type"] = "Выберите тип."
    if not description:
        errors["description"] = "Введите краткое описание."
    if require_content and not content and (not uploaded_file or not uploaded_file.filename):
        errors["content"] = "Добавьте текстовое содержимое или файл."
    if not target_group:
        errors["target_group"] = "Введите целевую группу."
    if not faculty:
        errors["faculty"] = "Укажите факультет / институт."
    if not discipline:
        errors["discipline"] = "Укажите учебную дисциплину."
    if not topic:
        errors["topic"] = "Укажите тему занятия."
    if uploaded_file and uploaded_file.filename and not allowed_file(uploaded_file.filename):
        errors["file"] = "Недопустимый формат файла."
    return errors


def material_form_data(req_form):
    return {
        "title": req_form.get("title", "").strip(),
        "type": req_form.get("type", "").strip(),
        "description": req_form.get("description", "").strip(),
        "content": req_form.get("content", "").strip(),
        "target_group": req_form.get("target_group", "").strip(),
        "faculty": req_form.get("faculty", "").strip(),
        "discipline": req_form.get("discipline", "").strip(),
        "topic": req_form.get("topic", "").strip(),
    }


@app.route("/materials/create", methods=["GET", "POST"])
@roles_required("teacher", "student")
def create_material():
    user = get_current_user()
    errors = {}
    form = {"title": "", "type": "", "description": "", "content": "", "target_group": "", "faculty": "",
            "discipline": "", "topic": ""}
    if request.method == "POST":
        form = material_form_data(request.form)
        uploaded_file = request.files.get("attachment")
        errors = validate_material_form(request.form, uploaded_file=uploaded_file, require_content=True)
        original_name = stored_name = ""
        if not errors and uploaded_file and uploaded_file.filename:
            err, original_name, stored_name = save_uploaded_file(uploaded_file)
            if err:
                errors["file"] = err
        if not errors:
            now = now_str()
            execute("""
                    INSERT INTO materials (title, type, description, content, author_id, target_group, faculty,
                                           discipline, topic, status, moderator_comment, created_at, updated_at,
                                           original_filename, stored_filename)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, ?, ?, ?)
                    """, (form["title"], form["type"], form["description"], form["content"], user["id"],
                          form["target_group"], form["faculty"], form["discipline"], form["topic"], now, now,
                          original_name or "", stored_name or ""))
            flash("Материал успешно отправлен на модерацию.", "success")
            if user["role"] == "teacher":
                return redirect(url_for("teacher_dashboard"))
            return redirect(url_for("student_dashboard"))
    return render_template("material_form.html", form=form, errors=errors, mode="create", editor_role=user["role"])


@app.route("/materials/<int:material_id>/edit", methods=["GET", "POST"])
@roles_required("teacher", "student")
def edit_material(material_id):
    user = get_current_user()
    row = query_one("SELECT * FROM materials WHERE id = ? AND author_id = ?", (material_id, user["id"]))
    if not row:
        flash("Материал не найден.", "error")
        return redirect(url_for("dashboard"))
    form = {"title": row["title"], "type": row["type"], "description": row["description"], "content": row["content"],
            "target_group": row["target_group"], "faculty": row["faculty"], "discipline": row["discipline"],
            "topic": row["topic"]}
    errors = {}
    if request.method == "POST":
        form = material_form_data(request.form)
        uploaded_file = request.files.get("attachment")
        errors = validate_material_form(request.form, uploaded_file=uploaded_file, require_content=False)
        original_name = row["original_filename"]
        stored_name = row["stored_filename"]
        if not errors and uploaded_file and uploaded_file.filename:
            err, original_name, new_stored_name = save_uploaded_file(uploaded_file)
            if err:
                errors["file"] = err
            else:
                stored_name = new_stored_name
        if not errors:
            # АРХИВИРОВАНИЕ СТАРОЙ ВЕРСИИ В ИСТОРИЮ ИЗМЕНЕНИЙ ПЕРЕД ОБНОВЛЕНИЕМ
            execute("""
                    INSERT INTO material_versions (material_id, title, description, content, type, target_group,
                                                   faculty, discipline, topic, original_filename, stored_filename,
                                                   created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (row["id"], row["title"], row["description"], row["content"], row["type"], row["target_group"],
                          row["faculty"], row["discipline"], row["topic"], row["original_filename"],
                          row["stored_filename"], now_str()))

            execute("""
                    UPDATE materials
                    SET title=?,
                        type=?,
                        description=?,
                        content=?,
                        target_group=?,
                        faculty=?,
                        discipline=?,
                        topic=?,
                        status='pending',
                        moderator_comment='',
                        updated_at=?,
                        original_filename=?,
                        stored_filename=?
                    WHERE id = ?
                      AND author_id = ?
                    """, (form["title"], form["type"], form["description"], form["content"], form["target_group"],
                          form["faculty"], form["discipline"], form["topic"], now_str(), original_name or "",
                          stored_name or "", material_id, user["id"]))
            flash("Материал обновлён и повторно отправлен на модерацию. Создана архивная копия предыдущей версии.",
                  "success")
            if user["role"] == "teacher":
                return redirect(url_for("teacher_dashboard"))
            return redirect(url_for("student_dashboard"))
    return render_template("material_form.html", form=form, errors=errors, mode="edit", editor_role=user["role"],
                           material=row)


@app.route("/materials/<int:material_id>/delete", methods=["POST"])
@roles_required("teacher", "student")
def delete_material(material_id):
    user = get_current_user()
    material = query_one("SELECT stored_filename FROM materials WHERE id = ? AND author_id = ?",
                         (material_id, user["id"]))
    if material:
        remove_uploaded_file(material["stored_filename"])
        execute("DELETE FROM materials WHERE id = ? AND author_id = ?", (material_id, user["id"]))
        flash("Материал удалён.", "success")
    else:
        flash("Материал не найден.", "error")
    return redirect(url_for("dashboard"))


@app.route("/moderator")
@roles_required("moderator")
def moderator_dashboard():
    status_filter = request.args.get("status", "").strip()
    sql = "SELECT m.*, u.full_name AS author_name FROM materials m JOIN users u ON u.id = m.author_id"
    params = []
    if status_filter in ("pending", "approved", "rejected"):
        sql += " WHERE m.status = ?"
        params.append(status_filter)
    sql += " ORDER BY CASE m.status WHEN 'pending' THEN 0 WHEN 'rejected' THEN 1 ELSE 2 END, m.updated_at DESC"
    materials = [dict(r) for r in query_all(sql, tuple(params))]
    return render_template("moderator.html", materials=materials, status_filter=status_filter)


@app.route("/moderator/materials/<int:material_id>/edit", methods=["GET", "POST"])
@roles_required("moderator")
def moderator_edit_material(material_id):
    row = query_one("SELECT * FROM materials WHERE id = ?", (material_id,))
    if not row:
        flash("Материал не найден.", "error")
        return redirect(url_for("moderator_dashboard"))
    form = {"title": row["title"], "type": row["type"], "description": row["description"], "content": row["content"],
            "target_group": row["target_group"], "faculty": row["faculty"], "discipline": row["discipline"],
            "topic": row["topic"]}
    errors = {}
    if request.method == "POST":
        form = material_form_data(request.form)
        uploaded_file = request.files.get("attachment")
        errors = validate_material_form(request.form, uploaded_file=uploaded_file, require_content=False)
        original_name = row["original_filename"]
        stored_name = row["stored_filename"]
        if not errors and uploaded_file and uploaded_file.filename:
            err, original_name, new_stored_name = save_uploaded_file(uploaded_file)
            if err:
                errors["file"] = err
            else:
                stored_name = new_stored_name
        if not errors:
            # АРХИВИРОВАНИЕ ВЕРСИИ ПЕРЕД ПРАВКОЙ МОДЕРАТОРА
            execute("""
                    INSERT INTO material_versions (material_id, title, description, content, type, target_group,
                                                   faculty, discipline, topic, original_filename, stored_filename,
                                                   created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (row["id"], row["title"], row["description"], row["content"], row["type"], row["target_group"],
                          row["faculty"], row["discipline"], row["topic"], row["original_filename"],
                          row["stored_filename"], now_str()))

            execute("""
                    UPDATE materials
                    SET title=?,
                        type=?,
                        description=?,
                        content=?,
                        target_group=?,
                        faculty=?,
                        discipline=?,
                        topic=?,
                        updated_at=?,
                        original_filename=?,
                        stored_filename=?
                    WHERE id = ?
                    """, (form["title"], form["type"], form["description"], form["content"], form["target_group"],
                          form["faculty"], form["discipline"], form["topic"], now_str(), original_name or "",
                          stored_name or "", material_id))
            flash("Материал обновлён модератором. Архивный снимок сохранен.", "success")
            return redirect(url_for("moderator_dashboard"))
    return render_template("material_form.html", form=form, errors=errors, mode="moderator_edit",
                           editor_role="moderator", material=row)


@app.route("/materials/<int:material_id>/review", methods=["POST"])
@roles_required("moderator")
def review_material(material_id):
    action = request.form.get("action", "").strip()
    comment = request.form.get("comment", "").strip()
    if action not in ("approve", "reject"):
        flash("Некорректное действие.", "error")
        return redirect(url_for("moderator_dashboard"))
    status = "approved" if action == "approve" else "rejected"
    execute("UPDATE materials SET status = ?, moderator_comment = ?, updated_at = ? WHERE id = ?",
            (status, comment, now_str(), material_id))
    flash("Статус материала обновлён.", "success")
    return redirect(url_for("moderator_dashboard"))


@app.route("/admin")
@roles_required("admin")
def admin_dashboard():
    stats = {
        "users": query_one("SELECT COUNT(*) AS c FROM users")["c"],
        "students": query_one("SELECT COUNT(*) AS c FROM users WHERE role='student'")["c"],
        "teachers": query_one("SELECT COUNT(*) AS c FROM users WHERE role='teacher'")["c"],
        "moderators": query_one("SELECT COUNT(*) AS c FROM users WHERE role='moderator'")["c"],
        "materials": query_one("SELECT COUNT(*) AS c FROM materials")["c"],
        "pending": query_one("SELECT COUNT(*) AS c FROM materials WHERE status='pending'")["c"],
    }
    users = [dict(r) for r in query_all("SELECT * FROM users ORDER BY created_at DESC")]
    return render_template("admin.html", stats=stats, users=users)


@app.route("/admin/users/<int:user_id>/role", methods=["POST"])
@roles_required("admin")
def change_role(user_id):
    role = request.form.get("role", "").strip()
    if role not in ("student", "teacher", "moderator", "admin"):
        flash("Недопустимая роль.", "error")
        return redirect(url_for("admin_dashboard"))
    current = get_current_user()
    if current["id"] == user_id:
        flash("Нельзя изменить роль текущего администратора через эту форму.", "error")
        return redirect(url_for("admin_dashboard"))
    execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
    flash("Роль пользователя обновлена.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = get_current_user()
    errors = {}
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        student_group = request.form.get("group", "").strip()
        course = request.form.get("course", "").strip()
        teacher_department = request.form.get("teacher_department", "").strip()
        teacher_subject = request.form.get("teacher_subject", "").strip()
        teacher_position = request.form.get("teacher_position", "").strip()
        if not full_name:
            errors["full_name"] = "Введите ФИО."
        if user["role"] == "student":
            if not student_group:
                errors["group"] = "Введите группу."
            if not course:
                errors["course"] = "Выберите курс."
        elif user["role"] == "teacher":
            if not teacher_department:
                errors["teacher_department"] = "Укажите кафедру или подразделение."
            if not teacher_subject:
                errors["teacher_subject"] = "Укажите дисциплину или направление."
            if not teacher_position:
                errors["teacher_position"] = "Укажите должность."
        if not errors:
            if user["role"] == "student":
                execute("UPDATE users SET full_name = ?, student_group = ?, course = ? WHERE id = ?",
                        (full_name, student_group, course, user["id"]))
            elif user["role"] == "teacher":
                execute(
                    "UPDATE users SET full_name = ?, teacher_department = ?, teacher_subject = ?, teacher_position = ? WHERE id = ?",
                    (full_name, teacher_department, teacher_subject, teacher_position, user["id"]))
            else:
                execute("UPDATE users SET full_name = ? WHERE id = ?", (full_name, user["id"]))
            flash("Профиль обновлён.", "success")
            return redirect(url_for("profile"))
    return render_template("profile.html", user=user, errors=errors)


@app.route("/change-password", methods=["POST"])
@login_required
def change_password():
    user = get_current_user()
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_new_password", "")
    if current_password != user["password"]:
        flash("Текущий пароль введён неверно.", "error")
        return redirect(url_for("profile"))
    if len(new_password) < 6:
        flash("Новый пароль должен содержать минимум 6 символов.", "error")
        return redirect(url_for("profile"))
    if new_password != confirm_password:
        flash("Новые пароли не совпадают.", "error")
        return redirect(url_for("profile"))
    execute("UPDATE users SET password = ? WHERE id = ?", (new_password, user["id"]))
    flash("Пароль успешно изменён.", "success")
    return redirect(url_for("profile"))


@app.route("/materials/<int:material_id>")
@login_required
def material_detail(material_id):
    user = get_current_user()
    row = query_one("""
                    SELECT m.*, u.full_name AS author_name
                    FROM materials m
                             JOIN users u ON u.id = m.author_id
                    WHERE m.id = ?
                    """, (material_id,))
    if not row:
        flash("Материал не найден.", "error")
        return redirect(url_for("dashboard"))
    material = dict(row)
    if not can_access_material(user, material):
        flash("Этот материал пока недоступен.", "error")
        return redirect(url_for("dashboard"))
    versions = query_all("SELECT * FROM material_versions WHERE material_id = ? ORDER BY id DESC", (material_id,))
    return render_template("material_detail.html", material=material, versions=versions, user=user)


@app.route("/materials/<int:material_id>/rollback/<int:version_id>", methods=["POST"])
@login_required
def rollback_version(material_id, version_id):
    user = get_current_user()
    material = query_one("SELECT * FROM materials WHERE id = ?", (material_id,))
    if not material:
        flash("Материал не найден.", "error")
        return redirect(url_for("dashboard"))

    # Верификация прав на откат (только автор или администрация)
    if user["role"] not in ("admin", "moderator") and material["author_id"] != user["id"]:
        flash("Недостаточно прав для отката версии.", "error")
        return redirect(url_for("material_detail", material_id=material_id))

    version = query_one("SELECT * FROM material_versions WHERE id = ? AND material_id = ?", (version_id, material_id))
    if not version:
        flash("Выбранная историческая версия не найдена.", "error")
        return redirect(url_for("material_detail", material_id=material_id))

    # Архивация текущей версии перед выполнением отката, чтобы не потерять текущее состояние
    execute("""
            INSERT INTO material_versions (material_id, title, description, content, type, target_group, faculty,
                                           discipline, topic, original_filename, stored_filename, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (material["id"], material["title"], material["description"], material["content"], material["type"],
                  material["target_group"], material["faculty"], material["discipline"], material["topic"],
                  material["original_filename"], material["stored_filename"], now_str()))

    # Выполнение отката к выбранной версии
    execute("""
            UPDATE materials
            SET title=?,
                description=?,
                content=?,
                type=?,
                target_group=?,
                faculty=?,
                discipline=?,
                topic=?,
                original_filename=?,
                stored_filename=?,
                updated_at=?,
                status='pending',
                moderator_comment=''
            WHERE id = ?
            """,
            (version["title"], version["description"], version["content"], version["type"], version["target_group"],
             version["faculty"], version["discipline"], version["topic"], version["original_filename"],
             version["stored_filename"], now_str(), material_id))

    flash("Документ успешно откачен к выбранной исторической версии и отправлен на модерацию!", "success")
    return redirect(url_for("material_detail", material_id=material_id))


@app.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    user = get_current_user()
    material = query_one("SELECT * FROM materials WHERE stored_filename = ?", (filename,))
    if not material or not can_access_material(user, material):
        flash("Файл недоступен.", "error")
        return redirect(url_for("dashboard"))
    return send_from_directory(UPLOAD_DIR, filename, as_attachment=True,
                               download_name=material["original_filename"] or filename)


@app.route("/favorites/<int:material_id>/toggle", methods=["POST"])
@roles_required("student")
def toggle_favorite(material_id):
    user = get_current_user()
    material = query_one("SELECT id, status FROM materials WHERE id = ?", (material_id,))
    if not material or material["status"] != "approved":
        flash("Материал недоступен для избранного.", "error")
        return redirect(request.referrer or url_for("student_dashboard"))
    existing = query_one("SELECT id FROM favorites WHERE user_id = ? AND material_id = ?", (user["id"], material_id))
    if existing:
        execute("DELETE FROM favorites WHERE user_id = ? AND material_id = ?", (user["id"], material_id))
    else:
        execute("INSERT INTO favorites (user_id, material_id) VALUES (?, ?)", (user["id"], material_id))
    return redirect(request.referrer or url_for("student_dashboard"))


if __name__ == "__main__":
    app.run()
import logging
import os
from pathlib import Path

from flask import Flask, jsonify, request

from sqlalchemy.exc import IntegrityError

from auth import auth_bp, bcrypt
from models import Comment, Project, Task, db

app = Flask(__name__)
app.json.ensure_ascii = False
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
    "TASKFLOW_DATABASE_URI", "sqlite:///taskflow.db"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db.init_app(app)
bcrypt.init_app(app)
app.register_blueprint(auth_bp)

log_path = Path(os.getenv("TASKFLOW_LOG_PATH", str(Path(__file__).resolve().parents[1] / "app.log")))
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler()],
)
app.logger.info("TaskFlow started")


def init_database():
    with app.app_context():
        db.create_all()
        script = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        connection = db.engine.raw_connection()
        try:
            connection.executescript(script)
            connection.commit()
        finally:
            connection.close()


def task_to_dict(task):
    return {
        "id": task.id,
        "title": task.title,
        "status": task.status,
        "project_id": task.project_id,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
    }


init_database()


@app.get("/tasks")
def get_tasks():
    # Lab 09: validate task data locally and return tasks as JSON.
    tasks = Task.query.order_by(Task.id).all()
    return jsonify([task_to_dict(task) for task in tasks])


ALLOWED_STATUSES = {"open", "in_progress", "done"}


def error(message, status):
    return jsonify({"error": message}), status


def valid_project_id(value):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value > 0
        and db.session.get(Project, value) is not None
    )


@app.get("/tasks/<int:task_id>")
def get_task(task_id):
    task = db.session.get(Task, task_id)
    if task is None:
        return error("task not found", 404)
    return jsonify(task_to_dict(task))


@app.post("/tasks")
def create_task():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error("JSON object is required", 400)
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        return error("title is required", 400)
    title = title.strip()
    if len(title) > 200:
        return error("title must contain at most 200 characters", 400)
    status = data.get("status", "open")
    if not isinstance(status, str) or status not in ALLOWED_STATUSES:
        return error("invalid status", 400)
    project_id = data.get("project_id")
    if not valid_project_id(project_id):
        return error("project not found", 400)

    task = Task(title=title, status=status, project_id=project_id)
    db.session.add(task)
    db.session.commit()
    return jsonify(task_to_dict(task)), 201


@app.put("/tasks/<int:task_id>")
def update_task(task_id):
    task = db.session.get(Task, task_id)
    if task is None:
        return error("task not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return error("JSON object is required", 400)

    title = data.get("title", task.title)
    if not isinstance(title, str) or not title.strip():
        return error("title must not be empty", 400)
    title = title.strip()
    if len(title) > 200:
        return error("title must contain at most 200 characters", 400)
    status = data.get("status", task.status)
    if not isinstance(status, str) or status not in ALLOWED_STATUSES:
        return error("invalid status", 400)
    project_id = data.get("project_id", task.project_id)
    if not valid_project_id(project_id):
        return error("project not found", 400)

    task.title = title
    task.status = status
    task.project_id = project_id
    db.session.commit()
    return jsonify(task_to_dict(task))


@app.delete("/tasks/<int:task_id>")
def delete_task(task_id):
    task = db.session.get(Task, task_id)
    if task is None:
        return error("task not found", 404)
    db.session.delete(task)
    db.session.commit()
    return "", 204


@app.post("/projects")
def create_project():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error("JSON object is required", 400)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        return error("name must contain 1 to 120 characters", 400)
    project = Project(name=name.strip())
    db.session.add(project)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error("project name already exists", 409)
    return jsonify({"id": project.id, "name": project.name}), 201


@app.get("/projects/<int:project_id>/tasks")
def project_tasks(project_id):
    project = db.session.get(Project, project_id)
    if project is None:
        return error("project not found", 404)
    return jsonify([task_to_dict(task) for task in project.tasks])


@app.post("/tasks/<int:task_id>/comments")
def add_comment(task_id):
    task = db.session.get(Task, task_id)
    if task is None:
        return error("task not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error("JSON object is required", 400)
    text = data.get("text")
    if not isinstance(text, str) or not text.strip() or len(text.strip()) > 300:
        return error("text must contain 1 to 300 characters", 400)
    comment = Comment(text=text.strip(), task_id=task_id)
    db.session.add(comment)
    db.session.commit()
    return jsonify({"id": comment.id, "text": comment.text}), 201


@app.get("/tasks/<int:task_id>/comments")
def get_comments(task_id):
    task = db.session.get(Task, task_id)
    if task is None:
        return error("task not found", 404)
    return jsonify([{"id": comment.id, "text": comment.text} for comment in task.comments])


@app.errorhandler(404)
def not_found(_error):
    return jsonify({"error": "not found"}), 404


@app.errorhandler(500)
def server_error(_error):
    db.session.rollback()
    app.logger.exception("Unhandled server error")
    return jsonify({"error": "internal server error"}), 500


if __name__ == "__main__":
    app.run(debug=os.getenv("TASKFLOW_DEBUG", "0") == "1")

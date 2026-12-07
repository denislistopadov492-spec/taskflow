"""Проверки учебного API. Работают в отдельной временной SQLite-базе."""

import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path

TEST_DIRECTORY = tempfile.TemporaryDirectory(prefix="taskflow-tests-")
TEST_PATH = Path(TEST_DIRECTORY.name)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
os.environ["TASKFLOW_DATABASE_URI"] = "sqlite:///" + (TEST_PATH / "test.db").as_posix()
os.environ["TASKFLOW_LOG_PATH"] = str(TEST_PATH / "app.log")
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

import app as app_module  # noqa: E402
from auth import bcrypt  # noqa: E402
from models import Comment, Project, Task, User, db  # noqa: E402
from sqlalchemy import text  # noqa: E402

app = app_module.app
app.config.update(TESTING=True, PROPAGATE_EXCEPTIONS=False)


def fail_for_test():
    raise RuntimeError("Intentional failure inside isolated test")


# Только у тестового экземпляра; в backend/app.py такого маршрута нет.
app.add_url_rule("/__test_error", view_func=fail_for_test)


class TaskFlowSmokeTests(unittest.TestCase):
    def setUp(self):
        self.context = app.app_context()
        self.context.push()
        db.session.remove()
        db.drop_all()
        app_module.init_database()
        project = Project(name="Тестовый проект")
        db.session.add(project)
        db.session.commit()
        self.project_id = project.id
        self.client = app.test_client()

    def tearDown(self):
        db.session.remove()
        self.context.pop()

    def create_task(self, title="Проверить программу"):
        response = self.client.post("/tasks", json={"title": title, "project_id": self.project_id})
        self.assertEqual(response.status_code, 201)
        return response.get_json()["id"]

    def test_crud_task(self):
        task_id = self.create_task()
        response = self.client.get(f"/tasks/{task_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "open")
        self.assertEqual(len(self.client.get("/tasks").get_json()), 1)
        response = self.client.put(f"/tasks/{task_id}", json={"status": "done"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "done")
        response = self.client.delete(f"/tasks/{task_id}")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.data, b"")
        self.assertEqual(self.client.get(f"/tasks/{task_id}").status_code, 404)

    def test_task_validation_and_atomic_update(self):
        for body in ([], {}, {"title": 123}, {"title": " ", "project_id": self.project_id},
                     {"title": "A", "project_id": True}, {"title": "A", "project_id": 999999},
                     {"title": "A", "project_id": self.project_id, "status": []}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/tasks", json=body).status_code, 400)
        task_id = self.create_task("До ошибки")
        response = self.client.put(f"/tasks/{task_id}", json={"title": "После ошибки", "status": "wrong"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(f"/tasks/{task_id}").get_json()["title"], "До ошибки")

    def test_projects_and_comments(self):
        response = self.client.post("/projects", json={"name": "Второй проект"})
        self.assertEqual(response.status_code, 201)
        other_id = response.get_json()["id"]
        self.assertEqual(self.client.get(f"/projects/{other_id}/tasks").get_json(), [])
        self.assertEqual(self.client.post("/projects", json={"name": "Второй проект"}).status_code, 409)
        task_id = self.create_task()
        response = self.client.post(f"/tasks/{task_id}/comments", json={"text": "Готово"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.get(f"/tasks/{task_id}/comments").get_json()[0]["text"], "Готово")
        self.assertEqual(self.client.post(f"/tasks/{task_id}/comments", json={}).status_code, 400)
        self.assertEqual(self.client.get("/tasks/999999/comments").status_code, 404)
        self.assertEqual(self.client.get("/projects/999999/tasks").status_code, 404)

    def test_comment_cascade(self):
        task_id = self.create_task()
        self.client.post(f"/tasks/{task_id}/comments", json={"text": "Удалится с задачей"})
        self.assertEqual(Comment.query.count(), 1)
        self.assertEqual(self.client.delete(f"/tasks/{task_id}").status_code, 204)
        self.assertEqual(Comment.query.count(), 0)

    def test_updated_at_trigger(self):
        task_id = self.create_task()
        db.session.execute(text("UPDATE tasks SET updated_at = '2000-01-01 00:00:00' WHERE id = :id"),
                           {"id": task_id})
        db.session.commit()
        db.session.expire_all()
        self.assertEqual(db.session.get(Task, task_id).updated_at.year, 2000)
        response = self.client.put(f"/tasks/{task_id}", json={"title": "Изменено"})
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.get_json()["updated_at"], "2000-01-01T00:00:00")

    def test_register_login_and_hash(self):
        data = {"username": "student", "email": "student@example.test", "password": "learn-123"}
        response = self.client.post("/auth/register", json=data)
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", response.get_json())
        self.assertNotIn("password_hash", response.get_json())
        user = User.query.one()
        self.assertNotEqual(user.password_hash, data["password"])
        self.assertTrue(bcrypt.check_password_hash(user.password_hash, data["password"]))
        self.assertEqual(self.client.post("/auth/register", json=data).status_code, 409)
        self.assertEqual(self.client.post("/auth/register", json={**data, "email": "second@example.test"})
                         .status_code, 409)
        self.assertEqual(self.client.post("/auth/login", json=data).status_code, 200)
        wrong_password = self.client.post("/auth/login", json={**data, "password": "incorrect"})
        wrong_email = self.client.post("/auth/login", json={**data, "email": "unknown@example.test"})
        self.assertEqual(wrong_password.status_code, 401)
        self.assertEqual(wrong_email.status_code, 401)
        self.assertEqual(wrong_password.get_json(), wrong_email.get_json())

    def test_auth_validation(self):
        for password in ("short", "яяя", "x" * 73, "я" * 37, 123, None):
            with self.subTest(password_type=type(password).__name__):
                data = {"username": "student", "email": "student@example.test", "password": password}
                self.assertEqual(self.client.post("/auth/register", json=data).status_code, 400)
        self.assertEqual(self.client.post("/auth/register", json=[]).status_code, 400)
        self.assertEqual(self.client.post("/auth/login", json=[]).status_code, 400)
        self.assertEqual(self.client.post("/auth/login", json={"email": 123, "password": "learn-123"})
                         .status_code, 400)

    def test_json_404_and_500(self):
        response = self.client.get("/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json(), {"error": "not found"})
        response = self.client.get("/__test_error")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.get_json(), {"error": "internal server error"})
        self.assertNotIn("Intentional", response.get_data(as_text=True))


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
        for logger in (app.logger, logging.getLogger()):
            for handler in list(logger.handlers):
                if isinstance(handler, logging.FileHandler) and str(TEST_PATH) in handler.baseFilename:
                    logger.removeHandler(handler)
                    handler.close()
        TEST_DIRECTORY.cleanup()

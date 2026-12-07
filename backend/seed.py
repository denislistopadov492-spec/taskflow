from app import app
from models import Project, Task, db

with app.app_context():
    if Task.query.count() == 0:
        projects = []
        for name in ("Учебный проект", "Личные задачи"):
            project = Project.query.filter_by(name=name).first()
            if project is None:
                project = Project(name=name)
                db.session.add(project)
            projects.append(project)
        db.session.flush()
        study, personal = projects
        db.session.add_all([
            Task(title="Создать базу данных", status="done", project_id=study.id),
            Task(title="Добавить модели", status="in_progress", project_id=study.id),
            Task(title="Проверить GET /tasks", status="open", project_id=study.id),
            Task(title="Подготовить отчёт", status="open", project_id=personal.id),
            Task(title="Ответить на вопросы", status="open", project_id=personal.id),
        ])
        db.session.commit()
        print("Создано 5 задач")
    else:
        print("Seed пропущен: задачи уже существуют")

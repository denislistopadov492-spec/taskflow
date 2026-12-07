"""Учебная регистрация и проверка пароля. Сессии и роли не используются."""

from flask import Blueprint, jsonify, request
from flask_bcrypt import Bcrypt
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from models import User, db

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")
bcrypt = Bcrypt()


@auth_bp.post("/register")
def register():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object is required"}), 400

    username = data.get("username")
    email = data.get("email")
    password = data.get("password")
    if not all(isinstance(value, str) for value in (username, email, password)):
        return jsonify({"error": "username, email and password must be strings"}), 400

    username = username.strip()
    email = email.strip().lower()
    password_bytes = len(password.encode("utf-8"))
    if not username or len(username) > 80 or not email or len(email) > 120 or "@" not in email:
        return jsonify({"error": "invalid registration data"}), 400
    if len(password) < 6 or password_bytes > 72:
        return jsonify({"error": "password must contain at least 6 characters and at most 72 UTF-8 bytes"}), 400

    exists = User.query.filter(or_(User.username == username, User.email == email)).first()
    if exists is not None:
        return jsonify({"error": "username or email already exists"}), 409

    user = User(
        username=username,
        email=email,
        password_hash=bcrypt.generate_password_hash(password).decode("utf-8"),
    )
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "username or email already exists"}), 409
    return jsonify({"id": user.id, "username": user.username}), 201


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON object is required"}), 400

    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({"error": "email and password must be strings"}), 400
    password_bytes = len(password.encode("utf-8"))
    if len(password) < 6 or password_bytes > 72:
        return jsonify({"error": "invalid credentials"}), 401

    user = User.query.filter_by(email=email.strip().lower()).first()
    if user is None or not bcrypt.check_password_hash(user.password_hash, password):
        return jsonify({"error": "invalid credentials"}), 401
    return jsonify({"message": "login successful", "user_id": user.id})

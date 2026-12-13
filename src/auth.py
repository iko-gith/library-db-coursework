import bcrypt
from sqlalchemy.orm import Session
from src.models import Base, AppUser
from sqlalchemy import Column, Integer, String, ForeignKey
from typing import Optional

def hash_password(plain_password: str) -> str:
    """Хэширование пароля"""
    salt   = bcrypt.gensalt()
    hashed = bcrypt.hashpw(plain_password.encode('utf-8'), salt)
    return hashed.decode('utf-8')


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Проверка соответствия пароля"""
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def authenticate_user(session: Session, username: str, plain_password: str) -> Optional[AppUser]:
    """Аутентификация пользователя с проверкой активности учётной записи"""
    user = session.query(AppUser).filter(AppUser.username == username).first()
    if not user or not user.is_active:
        return None
    if not verify_password(plain_password, user.password_hash):
        return None
    return user


def check_permission(user_role: str, required_roles: list) -> bool:
    """Проверка прав доступа"""
    return user_role in required_roles

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Keyword

DEFAULT_KEYWORDS = [
    "AI",
    "Agentic",
    "Agent",
    "Machine learning",
    "Deep Learning",
    "object detection",
]


def seed_default_keywords(db: Session) -> int:
    added = 0
    for word in DEFAULT_KEYWORDS:
        exists = db.query(Keyword).filter(Keyword.word == word).first()
        if not exists:
            db.add(Keyword(word=word, active=True))
            added += 1
    if added:
        db.commit()
    return added


def get_active_keywords(db: Session) -> list[Keyword]:
    return db.query(Keyword).filter(Keyword.active.is_(True)).order_by(Keyword.word).all()

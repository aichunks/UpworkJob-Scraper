from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Keyword
from app.schemas import KeywordCreate, KeywordResponse
from app.services.keywords import seed_default_keywords

router = APIRouter(prefix="/api/keywords", tags=["keywords"])


@router.get("", response_model=list[KeywordResponse])
def list_keywords(db: Session = Depends(get_db)):
    return db.query(Keyword).order_by(Keyword.word).all()


@router.post("", response_model=KeywordResponse, status_code=201)
def add_keyword(payload: KeywordCreate, db: Session = Depends(get_db)):
    word = payload.word.strip()
    if not word:
        raise HTTPException(status_code=400, detail="Keyword cannot be empty")

    existing = db.query(Keyword).filter(Keyword.word == word).first()
    if existing:
        if not existing.active:
            existing.active = True
            db.commit()
            db.refresh(existing)
            return existing
        raise HTTPException(status_code=409, detail="Keyword already exists")

    keyword = Keyword(word=word, active=True)
    db.add(keyword)
    db.commit()
    db.refresh(keyword)
    return keyword


@router.delete("/{keyword_id}")
def delete_keyword(keyword_id: int, db: Session = Depends(get_db)):
    keyword = db.query(Keyword).filter(Keyword.id == keyword_id).first()
    if not keyword:
        raise HTTPException(status_code=404, detail="Keyword not found")
    keyword.active = False
    db.commit()
    return {"message": "Keyword deactivated", "id": keyword_id}


@router.post("/seed")
def seed_keywords(db: Session = Depends(get_db)):
    added = seed_default_keywords(db)
    return {"message": f"Seeded {added} default keywords", "added": added}

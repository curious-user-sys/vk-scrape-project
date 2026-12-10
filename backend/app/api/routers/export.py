from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.vk import Comment, Post, Source, UserFollower
from app.services import jsonl_exporter

router = APIRouter(prefix="/export", tags=["export"])


@router.get("/stats")
def get_export_stats(source_id: int | None = Query(default=None), db: Session = Depends(get_db)):
    comm_q = db.query(func.count(Source.id)).filter(Source.source_type != "user")
    user_q = db.query(func.count(Source.id)).filter(Source.source_type == "user")
    post_q = db.query(func.count(Post.id))
    comment_q = db.query(func.count(Comment.id))
    follower_q = db.query(func.count(UserFollower.id))
    if source_id is not None:
        comm_q = comm_q.filter(Source.id == source_id)
        user_q = user_q.filter(Source.id == source_id)
        post_q = post_q.filter(Post.source_id == source_id)
        comment_q = comment_q.join(Post, Comment.post_id == Post.id).filter(Post.source_id == source_id)
        follower_q = follower_q.filter(UserFollower.source_id == source_id)
    return {
        "communities": int(comm_q.scalar() or 0),
        "users": int(user_q.scalar() or 0),
        "posts": int(post_q.scalar() or 0),
        "comments": int(comment_q.scalar() or 0),
        "followers": int(follower_q.scalar() or 0),
    }


@router.post("/jsonl")
def export_db_to_jsonl(
    export_dir: str = Query(..., min_length=1),
    source_type: str | None = Query(default=None, pattern="^(community|user)$"),
    source_ids: list[int] | None = Query(default=None),
    collections: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return jsonl_exporter.export_all_db_to_jsonl(
        db, export_dir=export_dir, source_type=source_type,
        source_ids=source_ids, collections=collections,
    )


@router.get("/progress")
def get_export_progress():
    return jsonl_exporter.get_export_progress()


@router.post("/cancel")
def cancel_export():
    jsonl_exporter.request_cancel_export()
    return {"cancelled": True, "message": "Dışa aktarım durdurma sinyali gönderildi."}

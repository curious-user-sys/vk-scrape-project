from datetime import datetime, timedelta, timezone

from app.db.session import SessionLocal
from app.models.vk import Comment, Post, ScrapeRun, Source, UserFollower


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_or_create_source(
    db,
    *,
    vk_owner_id: int,
    input_ref: str,
    screen_name: str | None,
    title: str,
    url: str,
    source_type: str = "community",
    is_closed: bool = False,
    profile_data: dict | None = None,
) -> Source:
    source = db.query(Source).filter(Source.vk_owner_id == vk_owner_id).first()
    if source:
        return source

    source = Source(
        vk_owner_id=vk_owner_id,
        input_ref=input_ref,
        screen_name=screen_name,
        title=title,
        url=url,
        source_type=source_type,
        is_closed=is_closed,
        profile_data=profile_data,
        is_active=True,
    )
    db.add(source)
    db.flush()
    return source


def get_or_create_post(
    db,
    *,
    source_id: int,
    vk_post_id: int,
    url: str,
    text: str,
    published_at: datetime,
    likes_count: int = 0,
    comments_count: int = 0,
    reposts_count: int = 0,
    views_count: int | None = None,
    attachments: list | None = None,
) -> Post:
    post = (
        db.query(Post)
        .filter(Post.source_id == source_id, Post.vk_post_id == vk_post_id)
        .first()
    )
    if post:
        return post

    now = utcnow()
    post = Post(
        source_id=source_id,
        vk_post_id=vk_post_id,
        url=url,
        text=text,
        published_at=published_at,
        likes_count=likes_count,
        comments_count=comments_count,
        reposts_count=reposts_count,
        views_count=views_count,
        attachments=attachments,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(post)
    db.flush()
    return post


def get_or_create_comment(
    db,
    *,
    post_id: int,
    vk_comment_id: int,
    from_id: int,
    author_name: str,
    text: str,
    published_at: datetime,
    likes_count: int = 0,
    parent_vk_comment_id: int | None = None,
    thread_count: int = 0,
) -> Comment:
    comment = (
        db.query(Comment)
        .filter(Comment.post_id == post_id, Comment.vk_comment_id == vk_comment_id)
        .first()
    )
    if comment:
        return comment

    now = utcnow()
    comment = Comment(
        post_id=post_id,
        vk_comment_id=vk_comment_id,
        parent_vk_comment_id=parent_vk_comment_id,
        from_id=from_id,
        author_name=author_name,
        text=text,
        published_at=published_at,
        likes_count=likes_count,
        thread_count=thread_count,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(comment)
    db.flush()
    return comment


def get_or_create_follower(
    db,
    *,
    source_id: int,
    vk_user_id: int,
    full_name: str,
    screen_name: str | None,
    profile_url: str,
) -> UserFollower:
    follower = (
        db.query(UserFollower)
        .filter(UserFollower.source_id == source_id, UserFollower.vk_user_id == vk_user_id)
        .first()
    )
    if follower:
        return follower

    now = utcnow()
    follower = UserFollower(
        source_id=source_id,
        vk_user_id=vk_user_id,
        full_name=full_name,
        screen_name=screen_name,
        photo_url=None,
        profile_url=profile_url,
        is_following=True,
        first_seen_at=now,
        last_seen_at=now,
        unfollowed_at=None,
    )
    db.add(follower)
    db.flush()
    return follower


def run_seed() -> None:
    now = utcnow()
    with SessionLocal() as db:
        community = get_or_create_source(
            db,
            vk_owner_id=-990001,
            input_ref="https://vk.com/sample_dev_club",
            screen_name="sample_dev_club",
            title="Örnek Geliştirici Topluluğu",
            url="https://vk.com/sample_dev_club",
            source_type="community",
            is_closed=False,
            profile_data={"members_count": 1240, "seed": True},
        )

        user_source = get_or_create_source(
            db,
            vk_owner_id=990002,
            input_ref="id990002",
            screen_name="seed_author",
            title="Örnek Kullanıcı Profili",
            url="https://vk.com/id990002",
            source_type="user",
            is_closed=False,
            profile_data={"seed": True},
        )

        # Sayfalamayı test etmek için 15 örnek gönderi (sayfa başına 10'da 2 sayfa çıkar)
        for i in range(1, 16):
            post = get_or_create_post(
                db,
                source_id=community.id,
                vk_post_id=1000 + i,
                url=f"https://vk.com/wall-990001_{1000 + i}",
                text=f"Örnek gönderi #{i} - sunucu taraflı sayfalama ve arama testi.",
                published_at=now - timedelta(hours=i),
                likes_count=i * 3,
                comments_count=2 if i == 1 else 0,
                reposts_count=i % 4,
                views_count=100 + i * 25,
                attachments=[],
            )

            if i == 1:
                parent_c = get_or_create_comment(
                    db,
                    post_id=post.id,
                    vk_comment_id=5001,
                    from_id=10001,
                    author_name="Ali Yılmaz",
                    text="İlk gönderideki ana örnek yorum.",
                    published_at=now - timedelta(minutes=40),
                    likes_count=4,
                    thread_count=1,
                )
                get_or_create_comment(
                    db,
                    post_id=post.id,
                    vk_comment_id=5002,
                    from_id=10002,
                    author_name="Ayşe Kaya",
                    text="Bu da alt yanıt (thread) örneği.",
                    published_at=now - timedelta(minutes=25),
                    likes_count=2,
                    parent_vk_comment_id=parent_c.vk_comment_id,
                    thread_count=0,
                )

        get_or_create_follower(
            db,
            source_id=user_source.id,
            vk_user_id=20001,
            full_name="Mehmet Demir",
            screen_name="mehmet_d",
            profile_url="https://vk.com/id20001",
        )

        existing_run = (
            db.query(ScrapeRun)
            .filter(ScrapeRun.error_summary == "seed_sample_run")
            .first()
        )
        if not existing_run:
            db.add(
                ScrapeRun(
                    started_at=now - timedelta(hours=2),
                    finished_at=now - timedelta(hours=1, minutes=58),
                    status="completed",
                    added_count=15,
                    updated_count=0,
                    error_summary="seed_sample_run",
                )
            )

        db.commit()
    print("Seed işlemi tamamlandı.")


if __name__ == "__main__":
    run_seed()
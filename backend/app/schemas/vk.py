# app/schemas/vk.py
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from typing import Any, Literal

SourceType = Literal["community", "user"]
SyncStatus = Literal["pending", "processing", "ready", "failed"]

class SourceCreate(BaseModel):
    input_ref: str = Field(..., min_length=1, max_length=255, examples=["https://vk.ru/gazeta"])
    source_type: SourceType  = "community"
    export_dir: str | None = None

class SourceUpdate(BaseModel):
    is_active: bool

class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_type: str
    input_ref: str
    vk_owner_id: int
    screen_name: str | None
    title: str
    url: str
    is_active: bool
    is_closed: bool
    sync_status: str = "ready"
    sync_error: str | None = None
    profile_data: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime

class SourceQueuedOut(BaseModel):
    source: SourceOut
    task_id: str | None = None
    status: SyncStatus = "pending"


class SourceStreamEvent(BaseModel):
    stage: Literal["queued", "card", "profile", "extras", "followers", "complete", "error"]
    data: SourceOut | dict[str, Any] | None = None
    status_code: int | None = None
    detail: str | None = None

class ScrapeTriggerRequest(BaseModel):
    limit: int | None = Field(default=None, ge=1, le=1000)
    source_type: Literal["community", "user"] | None = None
    start_date: str | None = None
    start_time: str | None = None
    end_date: str | None = None
    end_time: str | None = None
    export_dir: str | None = None

class ScrapeRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    added_count: int
    updated_count: int
    error_summary: str | None


class OverviewOut(BaseModel):
    source_type: str
    total_sources: int
    active_sources: int
    total_posts: int
    is_running: bool
    last_run: ScrapeRunOut | None
    task_info: str
    stop_requested: bool
    task_id: str | None

class PostListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int
    source_title: str
    vk_post_id: int
    url: str
    text_preview: str | None
    published_at: datetime
    likes_count: int
    comments_count: int
    reposts_count: int
    views_count: int | None


class PostDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int
    source_title: str
    source_url: str
    vk_post_id: int
    url: str
    text: str | None
    published_at: datetime
    likes_count: int
    comments_count: int
    reposts_count: int
    views_count: int | None
    attachments: list[dict[str, Any]] | None
    first_seen_at: datetime
    last_seen_at: datetime


class PaginatedPostsOut(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[PostListItem]


class CommentItemOut(BaseModel):
    vk_comment_id: int
    parent_vk_comment_id: int | None = None
    reply_to_vk_comment_id: int | None = None
    from_id: int | None = None
    author_name: str | None = None
    text: str | None = None
    published_at: datetime
    likes_count: int = 0
    attachments: list[dict[str, Any]] | None = None
    thread_count: int = 0
    replies: list["CommentItemOut"] = []


CommentItemOut.model_rebuild()


class PaginatedCommentsOut(BaseModel):
    post_id: int
    total_count: int
    page: int
    page_size: int
    has_more: bool
    added_count: int
    updated_count: int
    items: list[CommentItemOut]


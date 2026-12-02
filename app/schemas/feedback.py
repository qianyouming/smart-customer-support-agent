"""回答反馈相关的数据契约。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class FeedbackRequest(BaseModel):
    """提交或更新一条回答反馈。"""

    assistant_message_id: int = Field(..., gt=0)
    rating: Literal["helpful", "unhelpful"]
    reason: str = Field(default="", max_length=500)


class FeedbackResponse(BaseModel):
    """持久化后的反馈记录。"""

    id: int
    assistant_message_id: int
    session_id: str
    rating: Literal["helpful", "unhelpful"]
    reason: str
    created_at: datetime
    updated_at: datetime


class FeedbackStats(BaseModel):
    """全量回答反馈统计。"""

    total: int
    helpful: int
    unhelpful: int
    satisfaction_rate: float
    sessions_with_feedback: int
    assistant_answers: int
    feedback_coverage: float
    handoff_count: int
    retrieval_requests: int
    citation_hits: int
    citation_hit_rate: float

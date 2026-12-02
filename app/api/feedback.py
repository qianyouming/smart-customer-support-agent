"""回答反馈 API。"""

from fastapi import APIRouter, HTTPException

from app.db.crud import get_feedback_stats, upsert_answer_feedback
from app.schemas.feedback import FeedbackRequest, FeedbackResponse, FeedbackStats

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackResponse)
def submit_feedback(req: FeedbackRequest) -> FeedbackResponse:
    """提交“有用/无用”反馈；同一回答再次提交时更新原记录。"""
    feedback = upsert_answer_feedback(
        assistant_message_id=req.assistant_message_id,
        rating=req.rating,
        reason=req.reason,
    )
    if feedback is None:
        raise HTTPException(status_code=404, detail="Assistant message not found.")
    return FeedbackResponse(**feedback)


@router.get("/stats", response_model=FeedbackStats)
def feedback_stats() -> FeedbackStats:
    """返回满意率、有用数、无用数和反馈总量。"""
    return FeedbackStats(**get_feedback_stats())

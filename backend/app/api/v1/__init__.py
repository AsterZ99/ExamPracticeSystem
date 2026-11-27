from fastapi import APIRouter

from app.api.v1 import users, questions, exams, wrongs, rankings, banks, about, analysis, attempts, supplements, notifications, feedback, practice_sessions, source_documents, mcp_tokens, ai_review, admin_database

router = APIRouter(prefix="/api/v1")
router.include_router(users.router)
router.include_router(questions.router)
router.include_router(exams.router)
router.include_router(wrongs.router)
router.include_router(rankings.router)
router.include_router(banks.router)
router.include_router(about.router)
router.include_router(analysis.router)
router.include_router(attempts.router)
router.include_router(supplements.router)
router.include_router(notifications.router)
router.include_router(feedback.router)
router.include_router(practice_sessions.router)
router.include_router(source_documents.router)
router.include_router(mcp_tokens.router)
router.include_router(ai_review.router)
router.include_router(admin_database.router)

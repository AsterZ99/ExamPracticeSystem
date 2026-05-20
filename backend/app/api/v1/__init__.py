from fastapi import APIRouter

from app.api.v1 import users, questions, exams, wrongs, rankings

router = APIRouter(prefix="/api/v1")
router.include_router(users.router)
router.include_router(questions.router)
router.include_router(exams.router)
router.include_router(wrongs.router)
router.include_router(rankings.router)

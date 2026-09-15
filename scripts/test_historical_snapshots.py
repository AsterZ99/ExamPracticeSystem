"""Regression test: learning history survives user/bank/question/exam deletion."""

from __future__ import annotations

import json
import os
import time
import urllib.request
from urllib.error import HTTPError


BASE = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000/api/v1").rstrip("/")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")


def api(method: str, path: str, body=None, token: str | None = None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise AssertionError(f"{method} {path}: HTTP {exc.code} {detail}") from exc


suffix = str(int(time.time()))
admin = api("POST", "/users/login", {"username": "admin", "password": ADMIN_PASSWORD})["access_token"]
username = f"history_regression_{suffix}"
password = "HistoryRegression-2026!"
user = api("POST", "/users/register", {"username": username, "password": password})
user_token = api("POST", "/users/login", {"username": username, "password": password})["access_token"]
bank = api("POST", "/banks", {"name": f"History Bank {suffix}"}, admin)
question = api(
    "POST",
    "/questions",
    {
        "type": "single",
        "content": f"历史快照测试题 {suffix}",
        "options": ["A", "B", "C", "D"],
        "answer": "A",
        "bank_id": bank["id"],
    },
    admin,
)
api(
    "POST",
    "/analysis/record-practice-attempt",
    {"bank_id": bank["id"], "event_id": f"history-{suffix}", "answers": [{"question_id": question["id"], "user_answer": "A"}]},
    user_token,
)
exam = api(
    "POST",
    "/exams",
    {
        "name": f"History Exam {suffix}",
        "duration_minutes": 30,
        "sections": [{"question_type": "single", "question_count": 1, "score_per_question": 100}],
        "visibility": "shared",
        "bank_id": bank["id"],
    },
    admin,
)
session = api("POST", f"/exams/{exam['id']}/start", token=user_token)
attempt = api(
    "POST",
    f"/exams/{exam['id']}/submit",
    {"answers": {str(question["id"]): "A"}, "question_ids": [question["id"]], "session_id": session["session_id"], "expected_revision": session.get("revision", 0)},
    user_token,
)
assert attempt["score"] == 100 and attempt["details"][0]["score"] == 100

attempt_id = attempt["attempt_id"]
api("DELETE", f"/exams/{exam['id']}", token=admin)

# Deleting the live exam must detach the attempt without removing the user's
# personal statistics.  This is checked before deleting any other entity.
dashboard_after_exam_delete = api("GET", f"/users/{user['id']}/dashboard", token=admin)
assert dashboard_after_exam_delete["global"]["total_attempts"] >= 1
assert dashboard_after_exam_delete["global"]["total_score"] >= 100
bank_stats = next(item for item in dashboard_after_exam_delete["banks"] if item["bank_id"] == bank["id"])
assert bank_stats["total_attempts"] >= 1 and bank_stats["total_score"] >= 100
analysis_after_exam_delete = api("GET", f"/analysis/dashboard?bank_id={bank['id']}", token=admin)
assert analysis_after_exam_delete["exam_attempts"] >= 1

api("DELETE", f"/questions/{question['id']}", token=admin)
api("DELETE", f"/banks/{bank['id']}", token=admin)
api("DELETE", f"/users/{user['id']}", token=admin)

detail = api("GET", f"/attempts/{attempt_id}", token=admin)
assert detail["exam_name"] == exam["name"]
assert detail["details"][0]["content"] == question["content"]
assert detail["score"] == 100 and detail["total"] == 100

question_stats = api("GET", f"/analysis/questions?bank_id={bank['id']}&min_attempts=1", token=admin)
assert any(row["question_id"] == question["id"] for row in question_stats)
dashboard = api("GET", f"/analysis/dashboard?bank_id={bank['id']}", token=admin)
assert dashboard["total_questions_attempted"] >= 1
personal = api("GET", f"/users/{user['id']}/dashboard", token=admin)
assert personal["practice_questions"] >= 1 and personal["global"]["total_attempts"] >= 1
# Scope the assertion to the test bank.  The global endpoint intentionally
# returns only the top ten users, and repeated smoke runs can push this
# short-lived regression user out of that window without losing its history.
ranking = api("GET", f"/pk/rankings?type=avg_score&bank_id={bank['id']}", token=admin)
assert any(row["username"] == username for row in ranking)
practice_ranking = api("GET", f"/pk/rankings?type=attempts&bank_id={bank['id']}", token=admin)
assert any(row["username"] == username and row["value"] >= 1 for row in practice_ranking)

print("Historical snapshot regression passed.")

"""Verify that attempts retain question explanation/content snapshots."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


BASE = os.environ.get("API_BASE_URL", "http://localhost:8000/api/v1")


def api(method: str, path: str, data=None, token: str | None = None):
    url = BASE + path
    body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        print(f"FAIL {method} {path}: {exc.code} {exc.read().decode()}", file=sys.stderr)
        raise


def main() -> None:
    print("=== Admin Login ===")
    admin_password = os.environ.get("ADMIN_PASSWORD")
    if not admin_password:
        raise SystemExit("请通过 ADMIN_PASSWORD 提供管理员初始密码")
    login = api("POST", "/users/login", {"username": "admin", "password": admin_password})
    token = login["access_token"]

    bank = api("POST", "/banks", {"name": "Snapshot Test Bank"}, token=token)
    if not bank:
        bank = api("GET", "/banks", token=token)[0]

    question = api(
        "POST",
        "/questions",
        {
            "type": "single",
            "content": "1+1=?",
            "options": ["0", "1", "2", "3"],
            "answer": "2",
            "explanation": "1+1 等于 2，这是基础算术。",
            "tags": ["snapshot-test"],
            "bank_id": bank["id"],
        },
        token=token,
    )

    exam = api(
        "POST",
        "/exams",
        {
            "name": "Snapshot Test Exam",
            "duration_minutes": 30,
            "sections": [{"question_type": "single", "question_count": 1, "score_per_question": 100}],
            "visibility": "private",
            "bank_id": bank["id"],
        },
        token=token,
    )
    session = api("POST", f"/exams/{exam['id']}/start", token=token)
    result = api(
        "POST",
        f"/exams/{exam['id']}/submit",
        {
            "answers": {str(question["id"]): "2"},
            "question_ids": [question["id"]],
            "session_id": session["session_id"],
            "expected_revision": session.get("revision", 0),
        },
        token=token,
    )
    detail = api("GET", f"/attempts/{result['attempt_id']}", token=token)
    assert detail["details"][0]["explanation"] == "1+1 等于 2，这是基础算术。"

    api(
        "PUT",
        f"/questions/{question['id']}",
        {
            "type": "single",
            "content": "1+1=?（已修改）",
            "options": ["0", "1", "2", "3"],
            "answer": "3",
            "explanation": "修改后的解析不应影响历史记录。",
            "tags": ["snapshot-test"],
            "bank_id": bank["id"],
        },
        token=token,
    )
    historical_detail = api("GET", f"/attempts/{result['attempt_id']}", token=token)
    assert historical_detail["details"][0]["content"] == "1+1=?"
    assert historical_detail["details"][0]["correct_answer"] == "2"
    assert historical_detail["details"][0]["explanation"] == "1+1 等于 2，这是基础算术。"
    print(f"snapshot explanation preserved for attempt {result['attempt_id']}")
    print("=== ALL PASSED ===")


if __name__ == "__main__":
    main()

"""Exercise the knowledge-supplement submission and approval flow."""

from __future__ import annotations

import json
import os
import time
import urllib.request
from urllib.error import HTTPError


BASE = os.environ.get("API_BASE_URL", "http://localhost:8000/api/v1")


def api(method: str, path: str, data=None, token: str | None = None):
    body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def main() -> None:
    suffix = str(int(time.time()))
    admin_password = os.environ.get("ADMIN_PASSWORD")
    admin_token = os.environ.get("ADMIN_TOKEN")
    if admin_token:
        token = admin_token
    else:
        if not admin_password:
            raise SystemExit("请通过 ADMIN_PASSWORD 或 ADMIN_TOKEN 提供管理员凭据")
        login = api("POST", "/users/login", {"username": "admin", "password": admin_password})
        token = login["access_token"]

    user_password = "SupplementUser-2026!"
    username = f"supplement_user_{suffix}"
    api("POST", "/users/register", {"username": username, "password": user_password})
    user_login = api("POST", "/users/login", {"username": username, "password": user_password})
    user_token = user_login["access_token"]
    bank = api("POST", "/banks", {"name": f"Supplement Test Bank {suffix}"}, token)
    question = api(
        "POST",
        "/questions",
        {
            "type": "single",
            "content": f"Supplement test question {suffix}",
            "options": ["0", "1", "2", "3"],
            "answer": "2",
            "explanation": "原始解析",
            "tags": ["supplement-test"],
            "bank_id": bank["id"],
        },
        token,
    )
    exam = api(
        "POST",
        "/exams",
        {
            "name": f"Supplement Test Exam {suffix}",
            "duration_minutes": 30,
            "sections": [{"question_type": "single", "question_count": 1, "score_per_question": 100}],
            "visibility": "private",
            "bank_id": bank["id"],
        },
        token,
    )
    session = api("POST", f"/exams/{exam['id']}/start", token=token)
    api(
        "POST",
        f"/exams/{exam['id']}/submit",
        {
            "answers": {str(question["id"]): "2"},
            "question_ids": [question["id"]],
            "session_id": session["session_id"],
            "expected_revision": session.get("revision", 0),
        },
        token,
    )

    supplement = api(
        "POST",
        f"/questions/{question['id']}/supplements",
        {"content": "补充说明：1+1 是基础加法。"},
        user_token,
    )
    assert supplement["status"] == "pending"
    admin_feed = api("GET", "/notifications/feed", token=token)
    assert any(item["type"] == "supplement_submitted" for item in admin_feed["items"])
    pending_count = api("GET", "/admin/supplements/pending-count", token=token)
    assert pending_count["count"] >= 1
    mine = api("GET", f"/questions/{question['id']}/my-supplement", token=user_token)
    assert mine["content"] == supplement["content"]

    rejected = api(
        "PATCH",
        f"/supplements/{supplement['id']}",
        {"status": "rejected", "review_comment": "请补充资料来源。"},
        token,
    )
    assert rejected["status"] == "rejected"
    mine = api("GET", f"/questions/{question['id']}/my-supplement", token=user_token)
    assert mine["review_comment"] == "请补充资料来源。"
    user_feed = api("GET", "/notifications/feed", token=user_token)
    assert any(item["type"] == "supplement_reviewed" and "驳回" in item["content"] for item in user_feed["items"])

    api(
        "POST",
        f"/questions/{question['id']}/supplements",
        {"content": "补充说明：1+1 是基础加法，资料来源为基础数学教材。"},
        user_token,
    )
    edited_content = "管理员修订后的补充说明。"
    reviewed = api(
        "PATCH",
        f"/supplements/{supplement['id']}",
        {"status": "approved", "content": edited_content},
        token,
    )
    assert reviewed["content"] == edited_content
    try:
        api("PATCH", f"/supplements/{supplement['id']}", {"status": "approved"}, token)
    except HTTPError as exc:
        assert exc.code == 409
    else:
        raise AssertionError("a reviewed supplement must not be reviewable again")
    updated_question = api("GET", f"/questions/{question['id']}", token=token)
    assert updated_question["explanation"] == edited_content
    approved = api("GET", "/admin/supplements?status=approved", token=token)
    assert any(item["id"] == supplement["id"] for item in approved)

    announcement = api(
        "POST",
        "/admin/announcements",
        {"title": f"Supplement announcement {suffix}", "content": "系统公告测试", "level": "info"},
        token,
    )
    user_feed = api("GET", "/notifications/feed", token=user_token)
    announcement_item = next(item for item in user_feed["items"] if item["id"] == announcement["id"] and item["kind"] == "announcement")
    assert announcement_item["read"] is False
    api("POST", f"/announcements/{announcement['id']}/read", token=user_token)
    user_feed = api("GET", "/notifications/feed", token=user_token)
    announcement_item = next(item for item in user_feed["items"] if item["id"] == announcement["id"] and item["kind"] == "announcement")
    assert announcement_item["read"] is True

    announcement_2 = api(
        "POST",
        "/admin/announcements",
        {"title": f"Supplement announcement 2 {suffix}", "content": "全部已读测试", "level": "warning"},
        token,
    )
    api("POST", "/notifications/read-all", token=user_token)
    user_feed = api("GET", "/notifications/feed", token=user_token)
    announcement_item_2 = next(item for item in user_feed["items"] if item["id"] == announcement_2["id"] and item["kind"] == "announcement")
    assert announcement_item_2["read"] is True
    print("Knowledge supplement checks passed.")


if __name__ == "__main__":
    main()

"""Test the knowledge supplement submission and approval flow."""

import json
import os
import time
import urllib.request


BASE = os.environ.get("API_BASE_URL", "http://localhost:8000/api/v1")


def api(method, path, data=None, token=None):
    body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


suffix = str(int(time.time()))
admin_password = os.environ.get("ADMIN_PASSWORD")
if not admin_password:
    raise SystemExit("请通过 ADMIN_PASSWORD 提供管理员初始密码")
login = api("POST", "/users/login", {"username": "admin", "password": admin_password})
token = login["access_token"]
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
    },
    token,
)

supplement = api(
    "POST",
    f"/questions/{question['id']}/supplements",
    {"content": "补充说明：1+1 是基础加法。"},
    token,
)
assert supplement["status"] == "pending"
mine = api("GET", f"/questions/{question['id']}/my-supplement", token=token)
assert mine["content"] == supplement["content"]
edited_content = "管理员修订后的补充说明。"
reviewed = api("PATCH", f"/supplements/{supplement['id']}", {"status": "approved", "content": edited_content}, token)
assert reviewed["content"] == edited_content
updated_question = api("GET", f"/questions/{question['id']}", token=token)
assert updated_question["explanation"] == edited_content
approved = api("GET", "/admin/supplements?status=approved", token=token)
assert any(item["id"] == supplement["id"] for item in approved)
print("Knowledge supplement checks passed.")

"""Backend API smoke test for a running Exam Practice System instance.

Usage:
    python scripts/smoke-api.py
    python scripts/smoke-api.py --base-url http://127.0.0.1:8000/api/v1

The script intentionally uses only the Python standard library so it can run
in offline deployment environments after Python is available.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


@dataclass
class ApiResponse:
    status: int
    data: Any
    headers: dict[str, str]


class SmokeFailure(RuntimeError):
    pass


class ApiClient:
    def __init__(self, base_url: str, token: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def with_token(self, token: str) -> "ApiClient":
        return ApiClient(self.base_url, token)

    def request(
        self,
        method: str,
        path: str,
        body: Any | None = None,
        query: dict[str, Any] | None = None,
        expected: int | tuple[int, ...] = (200,),
    ) -> ApiResponse:
        expected_statuses = (expected,) if isinstance(expected, int) else expected
        url = f"{self.base_url}{path}"
        if query:
            clean_query = {key: value for key, value in query.items() if value is not None}
            url = f"{url}?{urlencode(clean_query)}"

        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        request = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=10) as response:
                status = response.status
                raw = response.read().decode("utf-8")
                response_headers = dict(response.headers.items())
        except HTTPError as exc:
            status = exc.code
            raw = exc.read().decode("utf-8")
            response_headers = dict(exc.headers.items())
        except URLError as exc:
            raise SmokeFailure(f"Cannot reach API at {url}: {exc}") from exc

        content_type = next(
            (value for key, value in response_headers.items() if key.lower() == "content-type"),
            "",
        ).lower()
        parsed = json.loads(raw) if raw and "json" in content_type else raw or None
        if status not in expected_statuses:
            raise SmokeFailure(f"{method} {path} expected {expected_statuses}, got {status}: {parsed}")
        return ApiResponse(status=status, data=parsed, headers=response_headers)


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def create_user(admin: ApiClient, username: str, password: str, role: str = "user") -> dict[str, Any]:
    response = admin.request(
        "POST",
        "/users/create",
        {"username": username, "password": password, "role": role},
        expected=(201, 409),
    )
    if response.status == 409:
        login = admin.request("POST", "/users/login", {"username": username, "password": password})
        return {"id": login.data["user_id"], "username": username, "role": login.data["role"]}
    return response.data


def main() -> int:
    parser = argparse.ArgumentParser(description="Run backend API smoke tests.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--admin-username", default="admin")
    parser.add_argument("--admin-password", default="admin123")
    args = parser.parse_args()

    suffix = str(int(time.time()))
    plain = ApiClient(args.base_url)

    print(f"Smoke target: {args.base_url}")
    plain.request("GET", "/questions", expected=403)

    admin_login = plain.request(
        "POST",
        "/users/login",
        {"username": args.admin_username, "password": args.admin_password},
    ).data
    admin = plain.with_token(admin_login["access_token"])
    admin.request("GET", "/users/me")

    user_password = "smoke123"
    user_a = create_user(admin, f"smoke_user_a_{suffix}", user_password)
    user_b = create_user(admin, f"smoke_user_b_{suffix}", user_password)

    user_a_login = plain.request(
        "POST",
        "/users/login",
        {"username": user_a["username"], "password": user_password},
    ).data
    user = plain.with_token(user_a_login["access_token"])

    user.request("POST", "/banks", {"name": "forbidden"}, expected=403)
    user.request("GET", f"/users/{user_b['id']}/dashboard", expected=403)

    bank = admin.request(
        "POST",
        "/banks",
        {"name": f"Smoke Bank {suffix}", "description": "Created by smoke-api.py"},
        expected=201,
    ).data

    single = admin.request(
        "POST",
        "/questions",
        {
            "type": "single",
            "content": f"Smoke single {suffix}",
            "options": ["A", "B", "C"],
            "answer": "A",
            "score": 1,
            "tags": ["smoke"],
            "difficulty": 1,
            "bank_id": bank["id"],
        },
        expected=201,
    ).data
    multiple = admin.request(
        "POST",
        "/questions",
        {
            "type": "multiple",
            "content": f"Smoke multiple {suffix}",
            "options": ["A", "B", "C"],
            "answer": json.dumps(["A", "C"]),
            "score": 1,
            "tags": ["smoke"],
            "difficulty": 1,
            "bank_id": bank["id"],
        },
        expected=201,
    ).data

    listed = user.request("GET", "/questions", query={"bank_id": bank["id"], "limit": 1}).data
    expect(len(listed) == 1, "Authenticated question list should return data")

    exam = admin.request(
        "POST",
        "/exams",
        {
            "name": f"Smoke Exam {suffix}",
            "duration_minutes": 30,
            "visibility": "official",
            "bank_id": bank["id"],
            "sections": [
                {"question_type": "single", "question_count": 1, "score_per_question": 50},
                {"question_type": "multiple", "question_count": 1, "score_per_question": 50},
            ],
        },
        expected=201,
    ).data

    admin.request(
        "POST",
        "/exams",
        {
            "name": f"Smoke Duplicate Sections {suffix}",
            "duration_minutes": 30,
            "visibility": "private",
            "bank_id": bank["id"],
            "sections": [
                {"question_type": "single", "question_count": 1, "score_per_question": 50},
                {"question_type": "single", "question_count": 1, "score_per_question": 50},
            ],
        },
        expected=400,
    )

    questions = user.request("GET", f"/exams/{exam['id']}/questions").data
    question_ids = {question["id"] for question in questions}
    expect(question_ids == {single["id"], multiple["id"]}, "Exam should draw the created smoke questions")

    result = user.request(
        "POST",
        f"/exams/{exam['id']}/submit",
        {
            "question_ids": [single["id"], multiple["id"]],
            "answers": {
                str(single["id"]): "B",
                str(multiple["id"]): ["C", "A"],
            },
        },
    ).data
    expect(result["score"] == 50, f"Expected score 50, got {result['score']}")
    expect(result["total"] == 100, f"Expected total 100, got {result['total']}")
    details = {detail["question_id"]: detail for detail in result["details"]}
    expect(details[single["id"]]["correct"] is False, "Wrong single answer should be marked incorrect")
    expect(details[multiple["id"]]["correct"] is True, "Reversed multiple answer should be marked correct")

    for _ in range(2):
        user.request(
            "POST",
            f"/exams/{exam['id']}/submit",
            {
                "question_ids": [single["id"], multiple["id"]],
                "answers": {
                    str(single["id"]): "B",
                    str(multiple["id"]): ["A", "C"],
                },
            },
        )

    attempt_detail = user.request("GET", f"/attempts/{result['attempt_id']}").data
    detail_by_question = {detail["question_id"]: detail for detail in attempt_detail["details"]}
    expect(detail_by_question[multiple["id"]]["correct"] is True, "Attempt detail should preserve multiple answer type")
    expect(detail_by_question[multiple["id"]]["user_answer"] == "C, A", "Attempt detail should format multiple answer for display")

    export = admin.request("GET", f"/exams/{exam['id']}/export").data
    expect("正确率" in export and "50.0%" in export, "CSV export should calculate multiple-answer accuracy")

    generated_bank = admin.request(
        "POST",
        "/analysis/generate-bank",
        query={"source_bank_id": bank["id"], "threshold": 0.4, "max_questions": 10},
        expected=201,
    ).data
    generated_questions = admin.request(
        "GET",
        "/questions",
        query={"bank_id": generated_bank["id"], "limit": 10},
    ).data
    expect(len(generated_questions) == 1, "Generated mistake bank should contain selected questions")
    expect(generated_questions[0]["content"] == single["content"], "Generated bank should copy source question content")
    expect(single["id"] in generated_bank["source_config"]["question_ids"], "Generated bank should retain source question IDs")

    other_bank = admin.request(
        "POST",
        "/banks",
        {"name": f"Smoke Other Bank {suffix}", "description": "Used for analysis filter check"},
        expected=201,
    ).data
    other_question = admin.request(
        "POST",
        "/questions",
        {
            "type": "single",
            "content": f"Smoke other question {suffix}",
            "options": ["A", "B"],
            "answer": "A",
            "score": 1,
            "tags": ["smoke"],
            "bank_id": other_bank["id"],
        },
        expected=201,
    ).data
    user_b_client = plain.with_token(
        plain.request(
            "POST",
            "/users/login",
            {"username": user_b["username"], "password": user_password},
        ).data["access_token"]
    )
    user_b_client.request(
        "POST",
        "/analysis/record-practice-attempt",
        {
            "bank_id": other_bank["id"],
            "answers": [{"question_id": other_question["id"], "user_answer": "A", "correct": True}],
        },
        expected=204,
    )
    filtered_dashboard = user.request("GET", "/analysis/dashboard", query={"bank_id": bank["id"]}).data
    expect(filtered_dashboard["total_users_active"] == 1, "Analysis bank filter should ignore practice users from other banks")

    wrongs = user.request("GET", f"/users/{user_a['id']}/wrongs").data
    expect(any(question["id"] == single["id"] for question in wrongs), "Wrong single question should enter wrongs")

    exam_rankings = user.request("GET", f"/exams/{exam['id']}/rankings").data
    expect(any(row["user_id"] == user_a["id"] for row in exam_rankings), "Exam rankings should include submitter")
    global_rankings = user.request("GET", "/pk/rankings").data
    expect(any(row["username"] == user_a["username"] for row in global_rankings), "Global rankings should include submitter")

    print("Smoke API checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SmokeFailure as exc:
        print(f"Smoke API checks failed: {exc}", file=sys.stderr)
        raise SystemExit(1)

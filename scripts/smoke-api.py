"""Backend API smoke test for a running Exam Practice System instance.

Usage:
    python scripts/smoke-api.py
    python scripts/smoke-api.py --base-url http://127.0.0.1:8000/api/v1

The script intentionally uses only the Python standard library so it can run
in offline deployment environments after Python is available.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
import sys
import time
import uuid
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

    def upload(
        self,
        path: str,
        filename: str,
        content: bytes,
        fields: dict[str, Any] | None = None,
        expected: int | tuple[int, ...] = (200,),
    ) -> ApiResponse:
        expected_statuses = (expected,) if isinstance(expected, int) else expected
        boundary = f"----smoke-{uuid.uuid4().hex}"
        body = bytearray()
        for key, value in (fields or {}).items():
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode())
            body.extend(str(value).encode())
            body.extend(b"\r\n")
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode())
        body.extend(b"Content-Type: application/octet-stream\r\n\r\n")
        body.extend(content)
        body.extend(f"\r\n--{boundary}--\r\n".encode())

        url = f"{self.base_url}{path}"
        headers = {
            "Accept": "application/json",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = Request(
            url,
            data=bytes(body),
            headers=headers,
            method="POST",
        )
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

        parsed = json.loads(raw) if raw else None
        if status not in expected_statuses:
            raise SmokeFailure(f"POST {path} expected {expected_statuses}, got {status}: {parsed}")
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
    parser.add_argument("--admin-password", default=os.environ.get("ADMIN_PASSWORD"))
    args = parser.parse_args()
    if not args.admin_password:
        parser.error("请通过 --admin-password 或 ADMIN_PASSWORD 提供管理员初始密码")

    suffix = str(int(time.time()))
    plain = ApiClient(args.base_url)

    print(f"Smoke target: {args.base_url}")
    plain.request("GET", "/questions", expected=401)

    admin_login = plain.request(
        "POST",
        "/users/login",
        {"username": args.admin_username, "password": args.admin_password},
    ).data
    expect(bool(admin_login.get("refresh_token")), "Login should return a refresh token")
    plain.request(
        "POST",
        "/users/refresh",
        {"refresh_token": admin_login["access_token"]},
        expected=401,
    )
    refreshed_login = plain.request(
        "POST", "/users/refresh", {"refresh_token": admin_login["refresh_token"]}
    ).data
    expect(bool(refreshed_login.get("access_token")), "Refresh endpoint should return a new access token")
    admin = plain.with_token(refreshed_login["access_token"])
    admin_me = admin.request("GET", "/users/me").data
    expect("+08:00" in admin_me["create_time"], "API timestamps should use Beijing time")
    if admin_me["must_change_password"]:
        changed = admin.request(
            "PUT",
            "/users/me/password",
            {"old_password": args.admin_password, "new_password": args.admin_password},
        ).data
        expect(bool(changed.get("access_token")), "Forced password change should return a fresh access token")
        admin = plain.with_token(changed["access_token"])
    health = admin.request("GET", "/about/health").data
    expect(health["status"] in ("healthy", "degraded"), "Admin health endpoint should return a status")
    clock = health.get("clock") or {}
    expect(clock.get("timezone") == "Asia/Shanghai", "Health clock should declare Beijing timezone")
    try:
        clock_now = datetime.fromisoformat(str(clock["now"]))
        clock_utc = datetime.fromisoformat(str(clock["utc_now"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise SmokeFailure("Health clock should expose parseable aware timestamps") from exc
    expect(clock_now.utcoffset() is not None and clock_utc.utcoffset() is not None, "Health clock timestamps must be timezone-aware")
    expect(clock_now.utcoffset().total_seconds() == 8 * 3600, "Health clock should use +08:00")
    expect(abs(clock_now.timestamp() - clock_utc.timestamp()) < 0.001, "Health clock pair must describe one instant")
    expect(health.get("database", {}).get("timezone") == "Asia/Shanghai", "PostgreSQL session timezone should be Beijing")
    log_feed = admin.request("GET", "/about/health/logs", query={"limit": 100}).data
    expect(log_feed["limit"] == 100 and len(log_feed["items"]) <= 100, "Admin log feed should enforce the requested limit")
    log_export = admin.request("GET", "/about/health/logs/export", query={"limit": 100})
    disposition = next((value for key, value in log_export.headers.items() if key.lower() == "content-disposition"), "")
    expect("attachment" in disposition, "Admin log export should be downloadable")

    user_password = "smoke123"
    user_a = create_user(admin, f"smoke_user_a_{suffix}", user_password)
    user_b = create_user(admin, f"smoke_user_b_{suffix}", user_password)

    user_a_login = plain.request(
        "POST",
        "/users/login",
        {"username": user_a["username"], "password": user_password},
    ).data
    user = plain.with_token(user_a_login["access_token"])
    user_b_login = plain.request(
        "POST",
        "/users/login",
        {"username": user_b["username"], "password": user_password},
    ).data
    user_b_client = plain.with_token(user_b_login["access_token"])
    user_b_client.request("GET", "/about/health/logs", expected=403)

    reset_request = plain.request(
        "POST", "/users/forgot-password", {"username": user_a["username"]}
    ).data
    admin.request(
        "POST", "/users/forgot-password", {"username": user_a["username"]}, expected=409
    )
    reset_notifications = admin.request("GET", "/notifications").data
    expect(
        any(
            item["type"] == "password_reset_requested"
            and item["related_id"] == reset_request["request_id"]
            for item in reset_notifications
        ),
        "Password reset request should notify administrators",
    )
    admin.request(
        "PUT",
        f"/users/admin/password-reset-requests/{reset_request['request_id']}",
        {"username": user_b["username"], "password": "reset123"},
    )
    reset_login = plain.request(
        "POST", "/users/login", {"username": user_a["username"], "password": "reset123"}
    ).data
    reset_user = plain.with_token(reset_login["access_token"])
    expect(reset_login["must_change_password"] is True, "Admin password reset must require a password change")
    forced_gate = reset_user.request("GET", "/questions", expected=403).data
    expect(
        isinstance(forced_gate.get("detail"), dict)
        and forced_gate["detail"].get("code") == "PASSWORD_CHANGE_REQUIRED",
        "Forced password users must be blocked with a stable error code",
    )
    stale_reset_user = reset_user
    changed_reset = reset_user.request("PUT", "/users/me/password", {"old_password": "reset123", "new_password": "reset456"})
    expect(bool(changed_reset.data.get("access_token")), "Password change should return a fresh access token")
    reset_user = plain.with_token(changed_reset.data["access_token"])
    stale_reset_user.request("GET", "/users/me", expected=401)
    stale_user = user
    user = reset_user
    expect(reset_user.request("GET", "/users/me").data["must_change_password"] is False, "Changing password must clear the first-login flag")
    admin.request(
        "PUT",
        f"/users/admin/password-reset-requests/{reset_request['request_id']}",
        {"password": "reset456"},
        expected=409,
    )

    # The password reset above revoked user_a's original access token.
    stale_user.request("POST", "/banks", {"name": "forbidden"}, expected=401)
    user_b_client.request("POST", "/banks", {"name": "forbidden"}, expected=403)
    user_b_client.request("GET", f"/users/{user_a['id']}/dashboard", expected=403)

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
            "explanation": "Smoke explanation",
            "tags": ["smoke"],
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
            "tags": ["smoke"],
            "bank_id": bank["id"],
        },
        expected=201,
    ).data

    listed = user.request("GET", "/questions", query={"bank_id": bank["id"], "limit": 1}).data
    expect(len(listed) == 1, "Authenticated question list should return data")
    tagged = user.request("GET", "/questions", query={"tag": "smoke", "bank_id": bank["id"]}).data
    expect(len(tagged) >= 2, "JSON tag filter should match exact array elements")

    import_bank = admin.request(
        "POST", "/banks", {"name": f"Smoke Import Bank {suffix}"}, expected=201
    ).data
    preview_rows = [
        f'single,Preview question {suffix}-{i},"[""A"",""B""]",A,preview'
        for i in range(6)
    ]
    preview = admin.upload(
        "/questions/import/preview",
        "preview.csv",
        ("type,content,options,answer,tags\n" + "\n".join(preview_rows) + "\n").encode(),
    ).data
    expect(preview["total"] == 6, f"CSV preview should count all rows, got {preview['total']}")
    imported = admin.upload(
        "/questions/import",
        "import.csv",
        b'type,content,options,answer,tags\nsingle,Imported smoke question,"[""A"",""B""]",A,import\n',
        fields={"bank_id": import_bank["id"], "exam_name": f"Imported Smoke Exam {suffix}"},
        expected=201,
    ).data
    duplicate_preview = admin.upload(
        "/questions/import/preview",
        "duplicate-options.csv",
        b'type,content,options,answer\nmultiple,Duplicate options,"[""A"",""A""]","[""A""]"\n',
        fields={"column_mapping": "{}"},
    ).data
    duplicate_validation = duplicate_preview.get("validation", {})
    expect(
        duplicate_validation.get("error_count") == 1
        and "选择题选项不能重复" in duplicate_validation["errors"]["1"][0],
        "Import preview should reject duplicate options",
    )
    duplicate_import = admin.upload(
        "/questions/import",
        "duplicate-options.csv",
        b'type,content,options,answer\nmultiple,Duplicate options,"[""A"",""A""]","[""A""]"\n',
        fields={"bank_id": import_bank["id"]},
        expected=201,
    ).data
    expect(
        duplicate_import["imported"] == 0 and len(duplicate_import["skipped"]) == 1,
        "Formal import should skip duplicate-option rows",
    )
    invalid_answer_csv = b'type,content,options,answer\nsingle,Invalid answer,"[""A"",""B""]",C\n'
    invalid_answer_preview = admin.upload(
        "/questions/import/preview",
        "invalid-answer.csv",
        invalid_answer_csv,
        fields={"column_mapping": "{}"},
    ).data
    invalid_validation = invalid_answer_preview.get("validation", {})
    expect(
        invalid_validation.get("error_count") == 1
        and "options" in invalid_validation["errors"]["1"][0],
        "Import preview should reject answers outside options",
    )
    invalid_answer_import = admin.upload(
        "/questions/import",
        "invalid-answer.csv",
        invalid_answer_csv,
        fields={"bank_id": import_bank["id"]},
        expected=201,
    ).data
    expect(
        invalid_answer_import["imported"] == 0 and len(invalid_answer_import["skipped"]) == 1,
        "Formal import should skip answers outside options",
    )
    fill = admin.request(
        "POST",
        "/questions",
        {
            "type": "fill",
            "content": f"Smoke fill {suffix}",
            "answer": "len",
            "tags": ["smoke"],
            "bank_id": bank["id"],
        },
        expected=201,
    ).data

    score_exam = admin.request(
        "POST",
        "/exams",
        {
            "name": f"Smoke Fill Score Exam {suffix}",
            "duration_minutes": 30,
            "visibility": "official",
            "bank_id": bank["id"],
            "sections": [
                {"question_type": "fill", "question_count": 1, "score_per_question": 3},
                {"question_type": "single", "question_count": 1, "score_per_question": 97},
            ],
        },
        expected=201,
    ).data
    score_session = user.request("POST", f"/exams/{score_exam['id']}/start", expected=201).data
    fill_item = next(question for question in score_session["questions"] if question["type"] == "fill")
    expect(fill_item["score"] == 3, "Fill question should display the exam section score")
    score_answers = {
        str(question["id"]): ("len" if question["type"] == "fill" else "A")
        for question in score_session["questions"]
    }
    score_result = user.request(
        "POST",
        f"/exams/{score_exam['id']}/submit",
        {
            "question_ids": [question["id"] for question in score_session["questions"]],
            "session_id": score_session["session_id"],
            "answers": score_answers,
            "expected_revision": score_session.get("revision", 0),
        },
    ).data
    score_details = {detail["question_id"]: detail for detail in score_result["details"]}
    expect(score_result["total"] == 100 and score_details[fill_item["id"]]["max_score"] == 3,
           "Fill question scoring should use the exam section score")

    auto_preview = admin.request(
        "POST",
        "/exams/compose-preview",
        {
            "bank_id": bank["id"],
            "sections": [
                {"question_type": "single", "score_per_question": 50},
                {"question_type": "multiple", "score_per_question": 50},
            ],
        },
        expected=200,
    ).data
    expect(
        auto_preview["subtotal_score"] == 100
        and auto_preview["total_questions"] == 2
        and auto_preview["candidate_count"] == 1
        and auto_preview["randomized"] is False
        and auto_preview["composition_token"],
        "Automatic composition preview should return a signed deterministic result",
    )
    tampered_preview = admin.request(
        "POST",
        "/exams",
        {
            "name": f"Smoke Tampered Preview {suffix}",
            "bank_id": bank["id"],
            "auto_compose": True,
            "sections": [
                {"question_type": "single", "score_per_question": 50},
                {"question_type": "multiple", "score_per_question": 50},
            ],
            "composition_token": auto_preview["composition_token"] + "tampered",
        },
        expected=400,
    ).data
    expect(
        isinstance(tampered_preview.get("detail"), dict)
        and tampered_preview["detail"].get("code") == "PREVIEW_INVALID",
        "Tampered composition preview token should be rejected",
    )
    auto_exam = admin.request(
        "POST",
        "/exams",
        {
            "name": f"Smoke Auto Compose Exam {suffix}",
            "duration_minutes": 30,
            "visibility": "official",
            "bank_id": bank["id"],
            "auto_compose": True,
            "sections": [
                {"question_type": "single", "score_per_question": 50},
                {"question_type": "multiple", "score_per_question": 50},
            ],
            "composition_token": auto_preview["composition_token"],
        },
        expected=201,
    ).data
    auto_sections = {section["question_type"]: section for section in auto_exam["sections"]}
    expect(
        auto_exam["auto_compose"] is True
        and auto_sections["single"]["question_count"] == 1
        and auto_sections["multiple"]["question_count"] == 1
        and sum(section["question_count"] * section["score_per_question"] for section in auto_exam["sections"]) == 100,
        "Automatic composition should calculate and persist counts for a 100-point paper",
    )
    auto_session = user.request("POST", f"/exams/{auto_exam['id']}/start", expected=201).data
    expect(
        len(auto_session["questions"]) == 2
        and sum(question["score"] for question in auto_session["questions"]) == 100,
        "Automatic composition session should contain the calculated question count and total score",
    )
    user.request(
        "POST",
        f"/exams/{auto_exam['id']}/submit",
        {
            "question_ids": [question["id"] for question in auto_session["questions"]],
            "session_id": auto_session["session_id"],
            "answers": {},
            "expected_revision": auto_session.get("revision", 0),
        },
    )
    auto_invalid = admin.request(
        "POST",
        "/exams",
        {
            "name": f"Smoke Invalid Auto Compose {suffix}",
            "bank_id": bank["id"],
            "auto_compose": True,
            "sections": [{"question_type": "fill", "score_per_question": 3}],
        },
        expected=400,
    ).data
    expect("100" in str(auto_invalid["detail"]), "Automatic composition should reject scores that cannot total 100")
    all_banks = admin.request("GET", "/banks").data
    expect(
        all_banks and all("sort_order" in item and "is_default" in item for item in all_banks),
        "Bank list should expose administrator-defined order and default flag",
    )
    bank_order = [item["id"] for item in reversed(all_banks)]
    settings = admin.request(
        "PUT",
        "/banks/settings",
        {"bank_order": bank_order, "default_bank_id": bank["id"]},
    ).data
    expect(
        [item["id"] for item in settings] == bank_order
        and sum(1 for item in settings if item["is_default"]) == 1
        and next(item for item in settings if item["is_default"])["id"] == bank["id"],
        "Bank settings should persist order and exactly one default bank",
    )
    expect(
        [item["id"] for item in admin.request("GET", "/banks").data] == bank_order,
        "Bank GET should return administrator-defined order",
    )
    user.request(
        "PUT",
        "/banks/settings",
        {"bank_order": bank_order, "default_bank_id": bank["id"]},
        expected=403,
    )
    temporary_bank = admin.request(
        "POST",
        "/banks",
        {"name": f"Temporary Default Bank {suffix}"},
        expected=201,
    ).data
    order_with_temporary = [item["id"] for item in admin.request("GET", "/banks").data]
    admin.request(
        "PUT",
        "/banks/settings",
        {"bank_order": order_with_temporary, "default_bank_id": temporary_bank["id"]},
    )
    admin.request("DELETE", f"/banks/{temporary_bank['id']}", expected=204)
    after_default_delete = admin.request("GET", "/banks").data
    expect(
        sum(1 for item in after_default_delete if item["is_default"]) == 1
        and next(item for item in after_default_delete if item["is_default"])["id"] == after_default_delete[0]["id"],
        "Deleting the default bank should promote the first remaining bank",
    )
    expect(imported["imported"] == 1 and imported["exam_id"], "Import should return the auto-created exam ID")
    imported_exam = admin.request("GET", f"/exams/{imported['exam_id']}").data
    expect(imported_exam["bank_id"] == import_bank["id"], "Imported exam should retain the selected bank")
    imported_question = admin.request("GET", "/questions", query={"bank_id": import_bank["id"], "search": "Imported smoke"}).data
    expect("score" not in imported_question[0], "Question API must not expose an intrinsic score")
    imported_session = user.request("POST", f"/exams/{imported['exam_id']}/start", expected=201).data
    expect(imported_session["questions"][0]["score"] == 1, "Legacy fixed exams should use exam-owned score configuration")
    admin.upload("/questions/import/preview", "unsupported.xls", b"not-an-xls", expected=400)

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

    legacy_questions = user.request("GET", f"/exams/{exam['id']}/questions").data
    expect(legacy_questions, "Legacy exam question endpoint should return questions")
    expect(all(question["answer"] == "" for question in legacy_questions), "Legacy exam endpoint must not expose answer keys")
    expect(all(question["explanation"] is None for question in legacy_questions), "Legacy exam endpoint must not expose explanations")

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

    session = user.request("POST", f"/exams/{exam['id']}/start", expected=201).data
    expect(session["exam_id"] == exam["id"], "Exam session should identify its exam")
    expect(session["expires_at"] > session["started_at"], "Exam session should have a future expiry")
    questions = session["questions"]
    expect(all(question["answer"] == "" for question in questions), "Exam start must not expose answer keys")
    expect(all(question["explanation"] is None for question in questions), "Exam start must not expose explanations")
    question_ids = {question["id"] for question in questions}
    expect(question_ids == {single["id"], multiple["id"]}, "Exam should draw the created smoke questions")
    session_scores = {question["id"]: question["score"] for question in questions}
    expect(
        session_scores[single["id"]] == 50 and session_scores[multiple["id"]] == 50,
        "Exam question score should use section score_per_question, not question-bank score",
    )

    creator_exam = user.request(
        "POST",
        "/exams",
        {
            "name": f"Smoke Creator Editable Exam {suffix}",
            "visibility": "private",
            "bank_id": bank["id"],
            "sections": [
                {"question_type": "single", "question_count": 1, "score_per_question": 50},
                {"question_type": "multiple", "question_count": 1, "score_per_question": 50},
            ],
        },
        expected=201,
    ).data
    creator_updated = user.request(
        "PUT",
        f"/exams/{creator_exam['id']}",
        {
            "sections": [
                {"question_type": "single", "question_count": 1, "score_per_question": 25},
                {"question_type": "multiple", "question_count": 1, "score_per_question": 75},
            ],
        },
    ).data
    expect(
        sum(section["question_count"] * section["score_per_question"] for section in creator_updated["sections"]) == 100
        and next(section for section in creator_updated["sections"] if section["question_type"] == "multiple")["score_per_question"] == 75,
        "Exam creator should be able to update a complete composition configuration",
    )
    user_b_client.request(
        "PUT",
        f"/exams/{creator_exam['id']}",
        {"sections": [{"question_type": "single", "question_count": 1, "score_per_question": 100}]},
        expected=403,
    )
    admin_updated = admin.request(
        "PUT",
        f"/exams/{exam['id']}",
        {
            "sections": [
                {"question_type": "single", "question_count": 1, "score_per_question": 40},
                {"question_type": "multiple", "question_count": 1, "score_per_question": 60},
            ],
            "shuffle_options": True,
        },
    ).data
    expect(
        sum(section["question_count"] * section["score_per_question"] for section in admin_updated["sections"]) == 100
        and admin_updated["shuffle_options"] is True,
        "Administrator should be able to update another user's composition configuration",
    )
    updated_session = user.request("POST", f"/exams/{exam['id']}/start", expected=201).data
    updated_scores = {question["id"]: question["score"] for question in updated_session["questions"]}
    expect(
        updated_session.get("reused") is True
        and updated_session["session_id"] == session["session_id"]
        and sorted(updated_scores.values()) == [50, 50],
        "An active exam start should reuse its immutable session snapshot",
    )
    expect(isinstance(updated_session.get("revision"), int), "Exam session should expose a draft revision")
    draft = user.request(
        "PUT",
        f"/exams/{exam['id']}/sessions/{session['session_id']}/draft",
        {
            "answers": {str(single["id"]): "A"},
            "marked_question_ids": [multiple["id"]],
            "expected_revision": updated_session.get("revision", 0),
        },
    ).data
    expect(
        draft["draft_answers"][str(single["id"])] == "A"
        and draft["marked_question_ids"] == [multiple["id"]],
        "Exam draft should persist answers and marked questions",
    )
    expect(draft.get("revision") == updated_session.get("revision", 0) + 1, "Exam draft revision should advance")

    missing_revision = user.request(
        "PUT",
        f"/exams/{exam['id']}/sessions/{session['session_id']}/draft",
        {"answers": {str(single["id"]): "A"}, "marked_question_ids": [multiple["id"]]},
        expected=422,
    )
    expect(missing_revision.status == 422, "Draft writes must include expected_revision")

    missing_submit_revision = user.request(
        "POST",
        f"/exams/{exam['id']}/submit",
        {
            "question_ids": [single["id"], multiple["id"]],
            "session_id": session["session_id"],
            "answers": {str(single["id"]): "A"},
        },
        expected=422,
    )
    unchanged_session = user.request("POST", f"/exams/{exam['id']}/start", expected=201).data
    expect(
        missing_submit_revision.status == 422
        and unchanged_session["status"] == "active"
        and unchanged_session.get("revision") == draft["revision"]
        and user.request("GET", f"/exams/{exam['id']}/results").data == [],
        "Submit without expected_revision must be rejected without writes",
    )

    stale_draft = user.request(
        "PUT",
        f"/exams/{exam['id']}/sessions/{session['session_id']}/draft",
        {
            "answers": {str(single["id"]): "B"},
            "marked_question_ids": [],
            "expected_revision": updated_session.get("revision", 0),
        },
        expected=409,
    )
    expect(
        stale_draft.data.get("detail", {}).get("code") == "DRAFT_CONFLICT"
        and stale_draft.data["detail"]["context"]["server_revision"] == draft["revision"],
        "Stale exam draft should return a structured conflict",
    )
    stale_submit = user.request(
        "POST",
        f"/exams/{exam['id']}/submit",
        {
            "question_ids": [single["id"], multiple["id"]],
            "session_id": session["session_id"],
            "answers": {str(single["id"]): "B", str(multiple["id"]): ["A", "C"]},
            "expected_revision": updated_session.get("revision", 0),
        },
        expected=409,
    )
    expect(stale_submit.data.get("detail", {}).get("code") == "DRAFT_CONFLICT", "Stale submit should not overwrite a newer draft")
    latest_session = user.request("POST", f"/exams/{exam['id']}/start", expected=201).data
    expect(
        latest_session["draft_answers"].get(str(single["id"])) == "A"
        and latest_session["marked_question_ids"] == [multiple["id"]],
        "Stale draft must not overwrite the latest server state",
    )

    admin.request(
        "PUT",
        f"/questions/{single['id']}",
        {
            "type": "single",
            "content": single["content"],
            "options": single["options"],
            "answer": "B",
            "tags": single["tags"],
            "bank_id": bank["id"],
        },
        expected=200,
    )

    result = user.request(
        "POST",
        f"/exams/{exam['id']}/submit",
        {
            "question_ids": [single["id"], multiple["id"]],
            "session_id": session["session_id"],
            "answers": {
                str(single["id"]): "B",
                str(multiple["id"]): ["C", "A"],
            },
            "expected_revision": draft["revision"],
        },
    ).data
    expect(result["score"] == 50, f"Expected score 50, got {result['score']}")
    expect(result["total"] == 100, f"Expected total 100, got {result['total']}")
    details = {detail["question_id"]: detail for detail in result["details"]}
    expect(details[single["id"]]["correct"] is False, "Wrong single answer should be marked incorrect")
    expect(details[single["id"]]["correct_answer"] == "A", "Submission should use the session answer snapshot")
    expect(details[single["id"]]["explanation"] is not None, "Submission should return the session explanation snapshot")
    expect(details[multiple["id"]]["correct"] is True, "Reversed multiple answer should be marked correct")

    repeated_result = user.request(
        "POST",
        f"/exams/{exam['id']}/submit",
        {
            "question_ids": [single["id"], multiple["id"]],
            "session_id": session["session_id"],
            "answers": {str(single["id"]): "B", str(multiple["id"]): ["A", "C"]},
            "expected_revision": draft["revision"],
        },
    ).data
    expect(repeated_result["attempt_id"] == result["attempt_id"], "Repeated submit should return the existing attempt")

    # A manual submit racing the expiry worker must still produce one
    # Attempt and one Wrong update. The session row lock and unique
    # session_id index provide the server-side idempotency boundary.
    concurrent_session = user.request("POST", f"/exams/{exam['id']}/start", expected=201).data
    concurrent_payload = {
        "question_ids": [question["id"] for question in concurrent_session["questions"]],
        "session_id": concurrent_session["session_id"],
        "answers": {str(single["id"]): "C", str(multiple["id"]): ["A", "C"]},
        "expected_revision": concurrent_session.get("revision", 0),
    }
    before_wrong = {
        item["id"]: item["wrong_count"]
        for item in user.request("GET", f"/users/{user_a['id']}/wrongs").data
        if item["id"] == single["id"]
    }.get(single["id"], 0)
    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = [
            executor.submit(
                user.request,
                "POST",
                f"/exams/{exam['id']}/submit",
                concurrent_payload,
            )
            for _ in range(20)
        ]
        concurrent_results = [future.result().data for future in futures]
    concurrent_attempt_ids = {item["attempt_id"] for item in concurrent_results}
    expect(len(concurrent_attempt_ids) == 1, "Concurrent submits should return one Attempt")
    after_wrong = {
        item["id"]: item["wrong_count"]
        for item in user.request("GET", f"/users/{user_a['id']}/wrongs").data
        if item["id"] == single["id"]
    }.get(single["id"], 0)
    expect(after_wrong == before_wrong + 1, "Concurrent submits should update Wrong exactly once")

    for _ in range(2):
        repeat_session = user.request("POST", f"/exams/{exam['id']}/start", expected=201).data
        user.request(
            "POST",
            f"/exams/{exam['id']}/submit",
            {
                "question_ids": [single["id"], multiple["id"]],
                "session_id": repeat_session["session_id"],
                "answers": {
                    str(single["id"]): "C",
                    str(multiple["id"]): ["A", "C"],
                },
                "expected_revision": repeat_session.get("revision", 0),
            },
        )

    attempt_detail = user.request("GET", f"/attempts/{result['attempt_id']}").data
    detail_by_question = {detail["question_id"]: detail for detail in attempt_detail["details"]}
    expect(detail_by_question[multiple["id"]]["correct"] is True, "Attempt detail should preserve multiple answer type")
    expect(detail_by_question[multiple["id"]]["user_answer"] == "C, A", "Attempt detail should format multiple answer for display")

    admin.request(
        "PUT",
        f"/questions/{single['id']}",
        {
            "type": "single",
            "content": single["content"],
            "options": single["options"],
            "answer": "A",
            "tags": single["tags"],
            "bank_id": bank["id"],
        },
        expected=200,
    )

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
            "tags": ["smoke"],
            "bank_id": other_bank["id"],
        },
        expected=201,
    ).data
    comma_question = admin.request(
        "POST",
        "/questions",
        {
            "type": "multiple",
            "content": f"Smoke comma multiple {suffix}",
            "options": ["甲,乙", "丙，丁", "戊"],
            "answer": json.dumps(["甲,乙", "丙，丁"], ensure_ascii=False),
            "tags": ["smoke"],
            "bank_id": other_bank["id"],
        },
        expected=201,
    ).data
    streak_question = admin.request(
        "POST",
        "/questions",
        {
            "type": "single",
            "content": f"Smoke streak question {suffix}",
            "options": ["A", "B"],
            "answer": "A",
            "tags": ["smoke"],
            "bank_id": other_bank["id"],
        },
        expected=201,
    ).data
    comma_event_id = f"smoke-comma-practice-{suffix}"
    user.request(
        "POST",
        "/analysis/record-practice-attempt",
        {
            "bank_id": other_bank["id"],
            "event_id": comma_event_id,
            # Deliberately send the wrong client verdict; the server must
            # recalculate the array answer against the question snapshot.
            "answers": [{
                "question_id": comma_question["id"],
                "user_answer": ["丙，丁", "甲,乙"],
                "correct": False,
            }],
        },
        expected=204,
    )
    comma_stats = user.request(
        "GET", "/analysis/questions", query={"bank_id": other_bank["id"], "min_attempts": 1}
    ).data
    comma_stat = next(item for item in comma_stats if item["question_id"] == comma_question["id"])
    expect(
        comma_stat["correct_count"] == 1 and comma_stat["total_attempts"] == 1,
        "Structured multiple answers with commas should be graded correctly",
    )
    # Verify the ordinary-practice path advances and then resets the Wrong
    # streak, not only the dedicated wrong-retry endpoint.
    user.request(
        "POST",
        "/analysis/record-practice-attempt",
        {"bank_id": other_bank["id"], "event_id": f"streak-wrong-{suffix}", "answers": [{"question_id": streak_question["id"], "user_answer": "B"}]},
        expected=204,
    )
    for index in range(3):
        user.request(
            "POST",
            "/analysis/record-practice-attempt",
            {"bank_id": other_bank["id"], "event_id": f"streak-correct-{suffix}-{index}", "answers": [{"question_id": streak_question["id"], "user_answer": "A"}]},
            expected=204,
        )
    streak_wrongs = user.request("GET", f"/users/{user_a['id']}/wrongs").data
    streak_item = next(item for item in streak_wrongs if item["id"] == streak_question["id"])
    expect(streak_item["streak"] == 3 and streak_item["mastered"] is True, "Practice correct answers should master a wrong question after three attempts")
    user.request(
        "POST",
        "/analysis/record-practice-attempt",
        {"bank_id": other_bank["id"], "event_id": f"streak-reset-{suffix}", "answers": [{"question_id": streak_question["id"], "user_answer": "B"}]},
        expected=204,
    )
    reset_wrongs = user.request("GET", f"/users/{user_a['id']}/wrongs").data
    reset_item = next(item for item in reset_wrongs if item["id"] == streak_question["id"])
    expect(reset_item["streak"] == 0 and reset_item["mastered"] is False, "A later practice error should reset the mastered streak")
    practice_event_id = f"smoke-practice-{suffix}"
    practice_payload = {
        "bank_id": other_bank["id"],
        "event_id": practice_event_id,
        "answers": [{"question_id": other_question["id"], "user_answer": "A", "correct": False}],
    }
    user_b_client.request(
        "POST",
        "/analysis/record-practice-attempt",
        practice_payload,
        expected=204,
    )
    user_b_client.request(
        "POST",
        "/analysis/record-practice-attempt",
        practice_payload,
        expected=204,
    )
    practice_analysis = user.request(
        "GET", "/analysis/questions", query={"bank_id": other_bank["id"], "min_attempts": 1}
    ).data
    other_stats = next(item for item in practice_analysis if item["question_id"] == other_question["id"])
    expect(other_stats["correct_count"] == 1, "Practice analysis must recalculate client-provided correctness")
    expect(other_stats["total_attempts"] == 1, "Repeated practice event must be idempotent")
    user_b_client.request(
        "POST",
        "/analysis/record-practice-mistakes",
        [{"question_id": other_question["id"], "user_answer": "A"}],
        expected=400,
    )
    filtered_dashboard = user.request("GET", "/analysis/dashboard", query={"bank_id": bank["id"]}).data
    expect(filtered_dashboard["total_users_active"] == 1, "Analysis bank filter should ignore practice users from other banks")

    # OPT-09: session creation must return only stable metadata, while pages
    # carry question content on demand and practice answers are server-graded.
    paged_session = user.request(
        "POST",
        "/practice-sessions",
        {
            "mode": "practice",
            "bank_id": other_bank["id"],
            "types": ["single", "multiple"],
            "order": "random",
            "limit": 2,
            "shuffle_options": True,
        },
        expected=201,
    ).data
    expect("content" not in paged_session and len(paged_session["question_ids"]) <= 2, "Practice session create must not include question bodies")
    session_id = paged_session["practice_session_id"]
    session_again = user.request("GET", f"/practice-sessions/{session_id}").data
    expect(session_again["question_ids"] == paged_session["question_ids"], "Practice session order must remain stable after refresh")
    page = user.request("GET", f"/practice-sessions/{session_id}/items", query={"offset": 0, "limit": 2}).data
    expect(page["items"] and page["items"][0]["answer"] is None, "Unanswered practice pages must hide correct answers")
    session_question = page["items"][0]
    graded = user.request(
        "POST",
        f"/practice-sessions/{session_id}/answers",
        {"question_id": session_question["id"], "user_answer": "A"},
    ).data
    expect(isinstance(graded["correct"], bool) and graded["answer"], "Practice session answer must be server graded and reveal the answer")
    page_after_answer = user.request("GET", f"/practice-sessions/{session_id}/items", query={"offset": 0, "limit": 1}).data
    expect(page_after_answer["items"][0]["answer"] == graded["answer"], "Answered practice page must restore the revealed answer")
    browse_session = user.request(
        "POST",
        "/practice-sessions",
        {"mode": "browse", "bank_id": other_bank["id"], "types": ["single"], "limit": 1},
        expected=201,
    ).data
    browse_page = user.request("GET", f"/practice-sessions/{browse_session['practice_session_id']}/items", query={"offset": 0, "limit": 1}).data
    expect(browse_page["items"][0]["answer"] is not None, "Browse session pages may reveal answers immediately")
    user.request("DELETE", f"/practice-sessions/{session_id}", expected=204)
    user.request("DELETE", f"/practice-sessions/{browse_session['practice_session_id']}", expected=204)

    wrongs = user.request("GET", f"/users/{user_a['id']}/wrongs").data
    expect(any(question["id"] == single["id"] for question in wrongs), "Wrong single question should enter wrongs")
    single_wrong = next(question for question in wrongs if question["id"] == single["id"])
    expect(single_wrong["wrong_count"] == before_wrong + 3, "Repeated wrong answers should increment wrong_count")

    exam_rankings = user.request("GET", f"/exams/{exam['id']}/rankings").data
    expect(any(row["user_id"] == user_a["id"] for row in exam_rankings), "Exam rankings should include submitter")
    global_rankings = user.request("GET", "/pk/rankings").data
    expect(isinstance(global_rankings, list), "Global rankings should return a list")
    expect(
        all({"rank", "username", "value"}.issubset(row) for row in global_rankings),
        "Global rankings should return ranked rows",
    )
    ranking_summary = user.request("GET", "/pk/rankings/summary").data
    expect(
        all(key in ranking_summary for key in ("total_score", "avg_score", "accuracy", "attempts", "supplements", "activity")),
        "Ranking summary should return every ranking card in one response",
    )
    scoped_rankings = user.request(
        "GET", "/pk/rankings", query={"bank_id": bank["id"]}
    ).data
    expect(
        any(row["username"] == user_a["username"] for row in scoped_rankings),
        "Bank-scoped global rankings should include submitter",
    )

    feedback = user.request(
        "POST",
        "/feedback",
        {
            "type": "bug",
            "title": f"Smoke feedback {suffix}",
            "description": "交卷后应保留答题状态。",
            "actual_behavior": "测试反馈墙",
            "expected_behavior": "所有用户可查看并留言",
            "steps_to_reproduce": "打开反馈墙并提交",
            "severity": "medium",
        },
        expected=201,
    ).data
    public_feedback = user_b_client.request("GET", "/feedback").data
    expect(any(item["id"] == feedback["id"] for item in public_feedback), "Feedback should be visible to every user")
    user_b_client.request("GET", f"/feedback/{feedback['id']}")
    comment = user_b_client.request(
        "POST",
        f"/feedback/{feedback['id']}/comments",
        {"content": "我也遇到过这个问题。"},
        expected=201,
    ).data
    expect(comment["username"] == user_b["username"], "Feedback comment should retain the commenter identity")
    admin.request(
        "PATCH",
        f"/feedback/{feedback['id']}",
        {"status": "in_progress", "admin_reply": "已记录，正在排查。"},
    )
    updated_feedback = user.request("GET", f"/feedback/{feedback['id']}").data
    expect(updated_feedback["status"] == "in_progress", "Admin should update feedback status")
    expect(any(item["content"] == "已记录，正在排查。" for item in updated_feedback["comments"]), "Admin reply should become a public comment")
    user_notifications = user.request("GET", "/notifications").data
    expect(any(item["type"] == "feedback_updated" and item["related_id"] == feedback["id"] for item in user_notifications), "Feedback updates should notify the submitter")

    admin.request("DELETE", f"/banks/{bank['id']}", expected=409)

    deleted_user = create_user(admin, f"smoke_deleted_{suffix}", "smoke123")
    deleted_user_client = plain.with_token(
        plain.request(
            "POST",
            "/users/login",
            {"username": deleted_user["username"], "password": "smoke123"},
        ).data["access_token"]
    )
    admin.request("DELETE", f"/users/{deleted_user['id']}", expected=204)
    deleted_user_client.request("GET", "/users/me", expected=401)

    print("Smoke API checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SmokeFailure as exc:
        print(f"Smoke API checks failed: {exc}", file=sys.stderr)
        raise SystemExit(1)

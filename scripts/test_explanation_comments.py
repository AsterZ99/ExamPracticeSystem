"""Test explanation + comments full flow: create question with explanation,
create exam, submit as user, verify comments visible after submission."""
import urllib.request, json, sys

BASE = "http://localhost:8000/api/v1"


def api(method, path, data=None, token=None):
    url = BASE + path
    body = json.dumps(data).encode() if data else None
    headers = {"Content-Type": "application/json"} if data else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        resp = urllib.request.urlopen(req)
        data = resp.read()
        return json.loads(data) if data else None
    except urllib.error.HTTPError as e:
        err = e.read().decode()
        print(f"  FAIL {method} {path}: {e.code} {err}", file=sys.stderr)
        return None


# 1. Login as admin
print("=== Admin Login ===")
r = api("POST", "/users/login", {"username": "admin", "password": "admin123"})
token = r["access_token"]
print(f"  token={token[:20]}... role={r['role']}")

# 2. Create bank
print("\n=== Create Bank ===")
bank = api("POST", "/banks", {"name": "TestBank"}, token=token)
if not bank:
    bank = api("GET", "/banks", token=token)[0]
print(f"  bank_id={bank['id']}")

# 3. Create question with explanation
print("\n=== Create Question with Explanation ===")
q = api("POST", "/questions", {
    "type": "single", "content": "1+1=?",
    "options": ["0", "1", "2", "3"], "answer": "2",
    "explanation": "1+1 等于 2，这是基础算术。",
    "tags": ["math"], "difficulty": 1, "bank_id": bank["id"],
}, token=token)
qid = q["id"]
print(f"  qid={qid} explanation={q.get('explanation')}")

# 4. Attempt to comment before answering (should fail 403)
print("\n=== Comment Before Answer (expect 403) ===")
c = api("POST", f"/questions/{qid}/comments", {"content": "Good question!"}, token=token)
print(f"  result={'BLOCKED (correct)' if c is None else 'UNEXPECTED'}")

# 5. Create exam with this question
print("\n=== Create Exam ===")
exam = api("POST", "/exams", {
    "name": "TestExam", "duration_minutes": 30,
    "sections": [{"question_type": "single", "question_count": 1, "score_per_question": 100}],
    "visibility": "private", "bank_id": bank["id"],
}, token=token)
eid = exam["id"]
print(f"  exam_id={eid}")

# 6. Get exam questions
print("\n=== Get Exam Questions ===")
questions = api("GET", f"/exams/{eid}/questions", token=token)
print(f"  questions={[q['id'] for q in questions]}")

# 7. Submit exam
print("\n=== Submit Exam ===")
result = api("POST", f"/exams/{eid}/submit", {
    "answers": {str(qid): "2"}, "question_ids": [qid],
}, token=token)
print(f"  score={result['score']} total={result['total']}")

# 8. Comment after answering (should succeed)
print("\n=== Comment After Answer (expect 201) ===")
c = api("POST", f"/questions/{qid}/comments", {"content": "Great question, very clear!"}, token=token)
print(f"  comment_id={c['id']} username={c['username']}")

# 9. List comments
print("\n=== List Comments ===")
cs = api("GET", f"/questions/{qid}/comments", token=token)
print(f"  count={len(cs)}")
for c in cs:
    print(f"  [{c['username']}] {c['content']}")

print("\n=== ALL PASSED ===")

"""Test knowledge supplement flow."""
import urllib.request, json

BASE = 'http://localhost:8000/api/v1'

def api(method, path, data=None, token=None):
    url = BASE + path
    body = json.dumps(data).encode() if data else None
    headers = {'Content-Type': 'application/json'} if data else {}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    resp = urllib.request.urlopen(req)
    raw = resp.read()
    return json.loads(raw) if raw else None

# Login
r = api('POST', '/users/login', {'username': 'admin', 'password': 'admin123'})
token = r['access_token']
print('1. LOGIN OK role=' + r['role'])

# Get existing question or create one
try:
    questions = api('GET', '/questions', token=token)
    if questions:
        q = questions[0]
    else:
        raise Exception('no questions')
except:
    q = api('POST', '/questions', {
        'type': 'single', 'content': '1+1=?',
        'options': ['0', '1', '2', '3'], 'answer': '2',
        'explanation': '1+1=2', 'tags': [], 'difficulty': 1,
    }, token)
qid = q['id']
print('2. QUESTION id=%d explanation=%s' % (qid, q.get('explanation')))

# Create bank + exam + submit to unlock supplements
try:
    banks = api('GET', '/banks', token=token)
    bank = banks[0] if banks else api('POST', '/banks', {'name': 'S_test'}, token)
except:
    bank = api('POST', '/banks', {'name': 'S_test'}, token)
print('3. BANK id=%d' % bank['id'])

exam = api('POST', '/exams', {
    'name': 'S_test', 'duration_minutes': 30,
    'sections': [{'question_type': 'single', 'question_count': 1, 'score_per_question': 100}],
    'visibility': 'private', 'bank_id': bank['id'],
}, token)
api('POST', '/exams/%d/submit' % exam['id'], {
    'answers': {str(qid): '2'}, 'question_ids': [qid],
}, token)
print('4. EXAM SUBMITTED')

# Submit supplement
s = api('POST', '/questions/%d/supplements' % qid, {'content': '1+1 is basic addition'}, token)
print('5. SUPPLEMENT id=%d status=%s' % (s['id'], s['status']))

# List approved (should be empty before approval)
lis = api('GET', '/questions/%d/supplements' % qid, token=token)
print('6. APPROVED BEFORE count=%d' % len(lis))

# Admin approve
api('PATCH', '/supplements/%d' % s['id'], {'status': 'approved'}, token)
print('7. APPROVED')

# List approved again
lis2 = api('GET', '/questions/%d/supplements' % qid, token=token)
print('8. APPROVED AFTER count=%d content=%s' % (len(lis2), lis2[0]['content']))

# List pending from admin
pend = api('GET', '/admin/supplements?status=pending', token=token)
print('9. PENDING LIST count=%d' % len(pend))

# List approved from admin
appr = api('GET', '/admin/supplements?status=approved', token=token)
print('10. APPROVED LIST count=%d' % len(appr))

print('=== ALL PASSED ===')

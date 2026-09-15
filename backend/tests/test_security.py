import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.security import (  # noqa: E402
    create_token,
    decode_token_payload,
    get_authenticated_user,
    require_password_ready,
)


class _Query:
    def __init__(self, user):
        self.user = user

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self.user


class _Db:
    def __init__(self, user):
        self.user = user

    def query(self, *_args, **_kwargs):
        return _Query(self.user)


class SecurityContractTests(unittest.TestCase):
    def test_tokens_include_issued_at_and_version(self) -> None:
        token = create_token(7, token_version=3)
        payload = decode_token_payload(token)
        self.assertEqual(payload["sub"], "7")
        self.assertEqual(payload["type"], "access")
        self.assertIsInstance(payload["iat"], int)
        self.assertEqual(payload["ver"], 3)

    def test_legacy_token_without_version_is_rejected(self) -> None:
        import jwt
        from app.core.config import settings

        legacy = jwt.encode(
            {"sub": "7", "type": "access", "iat": 1, "exp": 4102444800},
            settings.SECRET_KEY,
            algorithm=settings.ALGORITHM,
        )
        with self.assertRaises(HTTPException) as caught:
            decode_token_payload(legacy)
        self.assertEqual(caught.exception.status_code, 401)

    def test_expired_token_is_rejected(self) -> None:
        import jwt
        from app.core.config import settings

        expired = jwt.encode(
            {"sub": "7", "type": "access", "iat": 1, "exp": 1, "ver": 0},
            settings.SECRET_KEY,
            algorithm=settings.ALGORITHM,
        )
        with self.assertRaises(HTTPException) as caught:
            decode_token_payload(expired)
        self.assertEqual(caught.exception.status_code, 401)

    def test_stale_version_and_deleted_user_are_rejected(self) -> None:
        token = create_token(7, token_version=1)
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        with self.assertRaises(HTTPException) as stale:
            get_authenticated_user(credentials, _Db(SimpleNamespace(id=7, token_version=2)))
        self.assertEqual(stale.exception.status_code, 401)
        with self.assertRaises(HTTPException) as deleted:
            get_authenticated_user(credentials, _Db(None))
        self.assertEqual(deleted.exception.status_code, 401)

    def test_password_ready_dependency_returns_stable_error_code(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            require_password_ready(SimpleNamespace(must_change_password=True))
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(caught.exception.detail["code"], "PASSWORD_CHANGE_REQUIRED")


if __name__ == "__main__":
    unittest.main()

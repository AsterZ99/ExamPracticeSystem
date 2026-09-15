"""Guards for the explicit advisory-lock namespaces (AC-REV4-20).

Two independent protections are asserted here:

1. every namespace is a positive, distinct ``int4`` that is never zero, so a
   bare key can not collide with it by accident;
2. no application module outside ``services/postgres_locks.py`` may name a
   ``pg_advisory*`` function, and the one call site there must use the
   two-integer form.  A future edit that reintroduces the bare
   ``pg_advisory_xact_lock(:user_id)`` shape fails this test instead of
   silently sharing a key space with every other integer lock in the database.
"""

from __future__ import annotations

from pathlib import Path
import re
import unittest

from app.services.postgres_locks import (
    ADVISORY_LOCK_NAMESPACES,
    PRACTICE_SESSION_LOCK_NAMESPACE,
    _namespace,
)


APP_ROOT = Path(__file__).parents[1] / "app"
LOCK_MODULE = Path("services") / "postgres_locks.py"
ADVISORY_CALL = re.compile(r"pg_advisory[a-z_]*\s*\(")


def _application_sources() -> list[Path]:
    return sorted(path for path in APP_ROOT.rglob("*.py") if "__pycache__" not in path.parts)


class AdvisoryLockNamespaceTests(unittest.TestCase):
    def test_registered_namespaces_are_positive_distinct_int4(self) -> None:
        self.assertIn("practice_session", ADVISORY_LOCK_NAMESPACES)
        self.assertEqual(ADVISORY_LOCK_NAMESPACES["practice_session"], PRACTICE_SESSION_LOCK_NAMESPACE)
        values = list(ADVISORY_LOCK_NAMESPACES.values())
        self.assertEqual(len(values), len(set(values)), "namespaces must be distinct")
        for name, value in ADVISORY_LOCK_NAMESPACES.items():
            with self.subTest(namespace=name):
                self.assertIsInstance(value, int)
                self.assertGreater(value, 0)
                self.assertLessEqual(value, 2_147_483_647)
                # The token packer clears the sign bit, so a zero result would
                # mean a token of "\x00\x00\x00\x00" slipped through.
                self.assertNotEqual(value, 0)

    def test_namespace_token_packing_is_stable(self) -> None:
        self.assertEqual(_namespace("PRCS"), PRACTICE_SESSION_LOCK_NAMESPACE)
        self.assertEqual(_namespace("PRCS"), 0x5052_4353)
        self.assertNotEqual(_namespace("PRCS"), _namespace("PRCT"))
        with self.assertRaises(ValueError):
            _namespace("PRC")
        with self.assertRaises(ValueError):
            _namespace("PRCSS")

    def test_only_the_lock_module_names_an_advisory_function(self) -> None:
        offenders: list[str] = []
        for path in _application_sources():
            relative = path.relative_to(APP_ROOT)
            hits = ADVISORY_CALL.findall(path.read_text(encoding="utf-8"))
            if not hits:
                continue
            if relative == LOCK_MODULE:
                continue
            offenders.append(f"{relative.as_posix()}: {len(hits)} advisory-lock reference(s)")
        self.assertEqual(
            offenders,
            [],
            "advisory locks must be acquired through services/postgres_locks.py: " + "; ".join(offenders),
        )

    def test_lock_module_always_uses_the_two_integer_form(self) -> None:
        source = (APP_ROOT / LOCK_MODULE).read_text(encoding="utf-8")
        calls = ADVISORY_CALL.findall(source)
        self.assertEqual(len(calls), 1, "the lock module must expose exactly one advisory call")
        self.assertIn(
            "SELECT pg_advisory_xact_lock(:namespace, :key)",
            source,
            "the single call site must pass (namespace, key)",
        )


if __name__ == "__main__":
    unittest.main()

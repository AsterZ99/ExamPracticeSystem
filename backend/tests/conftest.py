"""Repository-wide test defaults.

The application settings object validates ``ADMIN_PASSWORD`` at import time.
Most legacy test modules used to set that value in their own module scope,
which made a single-file ``pytest`` invocation depend on collection order.
Keep the default in pytest configuration so every test module can be run in
isolation while still allowing CI or an operator to provide an explicit
password through the environment.
"""

from __future__ import annotations

import os


os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

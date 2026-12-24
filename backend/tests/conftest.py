"""Settings are read once at import, so the test environment is set here,
before any application module loads."""

import os
import tempfile

_db_dir = tempfile.mkdtemp(prefix="btc-signal-tests-")

os.environ.update(
    APP_ENV="test",
    DATABASE_URL=f"sqlite+aiosqlite:///{_db_dir}/test.db",
    AUTH_ENABLED="true",
    OWNER_USERNAME="boss",
    OWNER_PASSWORD="owner-test-password",
    ADMIN_API_KEY="test-admin-key-0123456789-0123456789",
    CORS_ORIGINS="https://app.example",
    RAILWAY_PROJECT_ID="",
)

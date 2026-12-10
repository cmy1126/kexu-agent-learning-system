"""Start the hosted service after reserving its first administrator account."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app import main
from app.database import session, users


def prepare_database() -> None:
    main.init_auth_db()
    with session() as db:
        if db.execute(select(users.c.id).limit(1)).first():
            # Restarts must preserve existing accounts and password changes.
            return
        username = os.environ.get("KEXU_BOOTSTRAP_ADMIN_USERNAME", "admin").strip()
        email = os.environ.get("KEXU_BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("KEXU_BOOTSTRAP_ADMIN_PASSWORD", "")
        if not 2 <= len(username) <= 30:
            raise RuntimeError("KEXU_BOOTSTRAP_ADMIN_USERNAME must be 2-30 characters")
        if not 5 <= len(email) <= 120 or "@" not in email:
            raise RuntimeError("Set KEXU_BOOTSTRAP_ADMIN_EMAIL before first deployment")
        if not 12 <= len(password) <= 128:
            raise RuntimeError("Set KEXU_BOOTSTRAP_ADMIN_PASSWORD to 12-128 characters")
        password_hash, password_salt = main.hash_password(password)
        result = db.execute(users.insert().values(
            username=username, email=email, display_name=username, role="admin",
            password_hash=password_hash, password_salt=password_salt, created_at=main.now(),
        ))
        main.seed_user_course(db, int(result.inserted_primary_key[0]))
        db.commit()


if __name__ == "__main__":
    if not (ROOT / "dist" / "index.html").is_file():
        raise RuntimeError("Frontend build missing: run npm ci and npm run build first")
    prepare_database()
    import uvicorn

    uvicorn.run(main.app, host="0.0.0.0", port=int(os.getenv("PORT", "10000")),
                workers=1, log_level="info")

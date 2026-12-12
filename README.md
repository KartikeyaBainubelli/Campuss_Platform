# Campus Academic Platform

A role-based academic system (Admin / Faculty / Student) built with FastAPI, SQLAlchemy and PostgreSQL.

**Features:** JWT auth with role-based access, courses and seat-limited enrollment, attendance, marks,
automatic SGPA, per-course analytics (JOIN + GROUP BY), audit log of grade changes, pytest suite, Docker, CI.

## Run locally (SQLite, no setup)
    pip install -r requirements.txt
    uvicorn app.main:app --reload
Open http://localhost:8000 (UI) or http://localhost:8000/docs (API docs).
First admin: `admin@campus.local` / `admin123` (override with ADMIN_EMAIL, ADMIN_PASSWORD, SECRET_KEY).

## Run with PostgreSQL
    docker compose up --build

## Tests
    pytest -q

## Grading rule
Total = internal (30) + midterm (20) + final (50). Grade points: 90+ = 10, 80+ = 9, 70+ = 8, 60+ = 7, 50+ = 6, 40+ = 5, else 0.
SGPA = sum(credits x grade point) / sum(credits), over courses that have marks.

## Design notes (be ready to explain these)
- Roles are enforced by a `roles(...)` dependency; faculty can only touch their own courses.
- Enrollment locks the course row (`SELECT ... FOR UPDATE`) so the last seat cannot be double-booked on Postgres.
- Unique constraints on (student, course) and (enrollment, day) stop duplicates at the database level.
- Passwords use salted PBKDF2; every marks change writes an audit row.

## Next steps
Alembic migrations, Redis caching for analytics, background PDF report cards, at-risk student predictor (scikit-learn), React frontend.

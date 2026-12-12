import os
from contextlib import asynccontextmanager
from pathlib import Path

import jwt
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from . import models as m
from . import schemas as s
from .database import Base, SessionLocal, engine, get_db
from .grading import grade_point, sgpa
from .security import create_token, decode_token, hash_password, verify_password


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # use Alembic migrations in production
    with SessionLocal() as db:
        if not db.scalar(select(m.User).where(m.User.role == "admin")):
            db.add(m.User(
                email=os.getenv("ADMIN_EMAIL", "admin@campus.local"), name="Admin",
                password_hash=hash_password(os.getenv("ADMIN_PASSWORD", "admin123")), role="admin"))
            db.commit()
    yield


app = FastAPI(title="Campus Academic Platform", lifespan=lifespan)
oauth2 = OAuth2PasswordBearer(tokenUrl="auth/login")


# ---------- auth & RBAC ----------
def current_user(token: str = Depends(oauth2), db: Session = Depends(get_db)) -> m.User:
    try:
        uid = int(decode_token(token)["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Invalid or expired token")
    user = db.get(m.User, uid)
    if not user:
        raise HTTPException(401, "Invalid or expired token")
    return user


def roles(*allowed: str):
    def dep(user: m.User = Depends(current_user)) -> m.User:
        if user.role not in allowed:
            raise HTTPException(403, "You do not have permission for this action")
        return user
    return dep


def owned_course(db: Session, course_id: int, user: m.User) -> m.Course:
    course = db.get(m.Course, course_id)
    if not course:
        raise HTTPException(404, "Course not found")
    if user.role == "faculty" and course.faculty_id != user.id:
        raise HTTPException(403, "This is not your course")
    return course


def get_enrollment(db: Session, course_id: int, student_id: int) -> m.Enrollment:
    e = db.scalar(select(m.Enrollment).where(
        m.Enrollment.course_id == course_id, m.Enrollment.student_id == student_id))
    if not e:
        raise HTTPException(404, "Student is not enrolled in this course")
    return e


@app.post("/auth/register", response_model=s.UserOut, status_code=201)
def register(body: s.RegisterIn, db: Session = Depends(get_db)):
    if db.scalar(select(m.User).where(m.User.email == body.email.lower())):
        raise HTTPException(409, "Email already registered")
    user = m.User(email=body.email.lower(), name=body.name,
                  password_hash=hash_password(body.password), role="student")
    db.add(user); db.commit(); db.refresh(user)
    return user


@app.post("/auth/login")
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.scalar(select(m.User).where(m.User.email == form.username.lower()))
    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    return {"access_token": create_token(user.id, user.role), "token_type": "bearer"}


@app.get("/me", response_model=s.UserOut)
def me(user: m.User = Depends(current_user)):
    return user


@app.post("/admin/users", response_model=s.UserOut, status_code=201)
def create_user(body: s.AdminUserIn, admin=Depends(roles("admin")), db: Session = Depends(get_db)):
    if db.scalar(select(m.User).where(m.User.email == body.email.lower())):
        raise HTTPException(409, "Email already registered")
    user = m.User(email=body.email.lower(), name=body.name,
                  password_hash=hash_password(body.password), role=body.role)
    db.add(user); db.commit(); db.refresh(user)
    return user


# ---------- courses & enrollment ----------
@app.post("/courses", status_code=201)
def create_course(body: s.CourseIn, admin=Depends(roles("admin")), db: Session = Depends(get_db)):
    if db.scalar(select(m.Course).where(m.Course.code == body.code)):
        raise HTTPException(409, "Course code already exists")
    if body.faculty_id:
        f = db.get(m.User, body.faculty_id)
        if not f or f.role != "faculty":
            raise HTTPException(400, "faculty_id must belong to a faculty user")
    course = m.Course(**body.model_dump())
    db.add(course); db.commit(); db.refresh(course)
    return {"id": course.id, "code": course.code}


@app.get("/courses")
def list_courses(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                 user=Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(m.Course, func.count(m.Enrollment.id))
        .outerjoin(m.Enrollment, m.Enrollment.course_id == m.Course.id)
        .group_by(m.Course.id).order_by(m.Course.code).offset(skip).limit(limit)).all()
    return [{"id": c.id, "code": c.code, "title": c.title, "credits": c.credits,
             "capacity": c.capacity, "faculty_id": c.faculty_id, "enrolled": n} for c, n in rows]


@app.post("/courses/{course_id}/enroll", status_code=201)
def enroll(course_id: int, user=Depends(roles("student")), db: Session = Depends(get_db)):
    # Row lock on Postgres so two students cannot take the last seat at once.
    course = db.scalar(select(m.Course).where(m.Course.id == course_id).with_for_update())
    if not course:
        raise HTTPException(404, "Course not found")
    if db.scalar(select(m.Enrollment).where(
            m.Enrollment.course_id == course_id, m.Enrollment.student_id == user.id)):
        raise HTTPException(409, "Already enrolled")
    taken = db.scalar(select(func.count()).select_from(m.Enrollment)
                      .where(m.Enrollment.course_id == course_id))
    if taken >= course.capacity:
        raise HTTPException(409, "Course is full")
    db.add(m.Enrollment(student_id=user.id, course_id=course_id))
    db.commit()
    return {"detail": "Enrolled"}


# ---------- faculty: students, attendance, marks ----------
@app.get("/courses/{course_id}/students")
def course_students(course_id: int, user=Depends(roles("faculty", "admin")),
                    db: Session = Depends(get_db)):
    owned_course(db, course_id, user)
    rows = db.execute(
        select(m.User, m.Mark).join(m.Enrollment, m.Enrollment.student_id == m.User.id)
        .outerjoin(m.Mark, m.Mark.enrollment_id == m.Enrollment.id)
        .where(m.Enrollment.course_id == course_id).order_by(m.User.name)).all()
    return [{"student_id": u.id, "name": u.name, "internal": mk.internal if mk else None,
             "midterm": mk.midterm if mk else None, "final": mk.final if mk else None}
            for u, mk in rows]


@app.post("/courses/{course_id}/attendance")
def mark_attendance(course_id: int, body: s.AttendanceIn, user=Depends(roles("faculty", "admin")),
                    db: Session = Depends(get_db)):
    owned_course(db, course_id, user)
    for rec in body.records:
        e = get_enrollment(db, course_id, rec.student_id)
        row = db.scalar(select(m.Attendance).where(
            m.Attendance.enrollment_id == e.id, m.Attendance.day == body.day))
        if row:
            row.present = rec.present
        else:
            db.add(m.Attendance(enrollment_id=e.id, day=body.day, present=rec.present))
    db.commit()
    return {"detail": f"Saved {len(body.records)} records for {body.day}"}


@app.put("/courses/{course_id}/marks/{student_id}")
def set_marks(course_id: int, student_id: int, body: s.MarksIn,
              user=Depends(roles("faculty", "admin")), db: Session = Depends(get_db)):
    owned_course(db, course_id, user)
    e = get_enrollment(db, course_id, student_id)
    mk = db.scalar(select(m.Mark).where(m.Mark.enrollment_id == e.id))
    if mk:
        mk.internal, mk.midterm, mk.final = body.internal, body.midterm, body.final
    else:
        db.add(m.Mark(enrollment_id=e.id, **body.model_dump()))
    db.add(m.AuditLog(actor_id=user.id, action="marks.set",
                      detail=f"course={course_id} student={student_id} {body.model_dump()}"))
    db.commit()
    total = body.internal + body.midterm + body.final
    return {"total": total, "grade_point": grade_point(total)}


# ---------- student transcript ----------
@app.get("/me/transcript")
def transcript(user=Depends(roles("student")), db: Session = Depends(get_db)):
    rows = db.execute(
        select(m.Enrollment.id, m.Course.code, m.Course.title, m.Course.credits, m.Mark)
        .join(m.Course, m.Course.id == m.Enrollment.course_id)
        .outerjoin(m.Mark, m.Mark.enrollment_id == m.Enrollment.id)
        .where(m.Enrollment.student_id == user.id).order_by(m.Course.code)).all()
    att = {eid: (n, p) for eid, n, p in db.execute(
        select(m.Attendance.enrollment_id, func.count(),
               func.sum(case((m.Attendance.present, 1), else_=0)))
        .join(m.Enrollment, m.Enrollment.id == m.Attendance.enrollment_id)
        .where(m.Enrollment.student_id == user.id).group_by(m.Attendance.enrollment_id))}
    courses, graded = [], []
    for eid, code, title, credits, mk in rows:
        n, p = att.get(eid, (0, 0))
        total = (mk.internal + mk.midterm + mk.final) if mk else None
        if total is not None:
            graded.append((credits, total))
        courses.append({"code": code, "title": title, "credits": credits,
                        "attendance_pct": round(100 * p / n, 1) if n else None,
                        "total": total, "grade_point": grade_point(total) if mk else None})
    return {"sgpa": sgpa(graded), "courses": courses}


# ---------- admin analytics & audit ----------
@app.get("/analytics/courses")
def course_analytics(admin=Depends(roles("admin")), db: Session = Depends(get_db)):
    rows = db.execute(
        select(m.Course.code, m.Course.title, func.count(m.Enrollment.id),
               func.avg(m.Mark.internal + m.Mark.midterm + m.Mark.final))
        .outerjoin(m.Enrollment, m.Enrollment.course_id == m.Course.id)
        .outerjoin(m.Mark, m.Mark.enrollment_id == m.Enrollment.id)
        .group_by(m.Course.id).order_by(m.Course.code)).all()
    return [{"code": c, "title": t, "enrolled": n, "avg_total": round(a, 1) if a is not None else None}
            for c, t, n, a in rows]


@app.get("/audit")
def audit(limit: int = Query(50, ge=1, le=200), admin=Depends(roles("admin")),
          db: Session = Depends(get_db)):
    rows = db.scalars(select(m.AuditLog).order_by(m.AuditLog.id.desc()).limit(limit)).all()
    return [{"actor_id": r.actor_id, "action": r.action, "detail": r.detail, "at": r.at} for r in rows]


FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND.exists():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")

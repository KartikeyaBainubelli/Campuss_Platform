import os
os.environ["DATABASE_URL"] = "sqlite://"  # in-memory DB for tests

import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.grading import grade_point, sgpa
from app.main import app


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:
        yield c


def login(c, email, pw):
    r = c.post("/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def setup(c, capacity=1):
    admin = login(c, "admin@campus.local", "admin123")
    f = c.post("/admin/users", headers=admin, json={
        "email": "f@x.com", "name": "Prof", "password": "secret1", "role": "faculty"}).json()
    c.post("/auth/register", json={"email": "s@x.com", "name": "Stu", "password": "secret1"})
    course = c.post("/courses", headers=admin, json={
        "code": "CSE101", "title": "DSA", "credits": 4, "capacity": capacity, "faculty_id": f["id"]}).json()
    return admin, login(c, "f@x.com", "secret1"), login(c, "s@x.com", "secret1"), course


def test_grading_logic():
    assert grade_point(95) == 10 and grade_point(80) == 9 and grade_point(39) == 0
    assert sgpa([(4, 80), (2, 60)]) == round((4 * 9 + 2 * 7) / 6, 2)
    assert sgpa([]) == 0.0


def test_auth_and_rbac(client):
    assert client.get("/me").status_code == 401
    _, _, student, _ = setup(client)
    r = client.post("/courses", headers=student, json={
        "code": "X1", "title": "T", "credits": 3, "capacity": 5})
    assert r.status_code == 403
    assert client.post("/auth/login", data={"username": "s@x.com", "password": "bad"}).status_code == 401


def test_capacity_and_duplicate_enrollment(client):
    _, _, student, course = setup(client, capacity=1)
    assert client.post(f"/courses/{course['id']}/enroll", headers=student).status_code == 201
    assert client.post(f"/courses/{course['id']}/enroll", headers=student).status_code == 409
    client.post("/auth/register", json={"email": "t@x.com", "name": "Two", "password": "secret1"})
    other = login(client, "t@x.com", "secret1")
    r = client.post(f"/courses/{course['id']}/enroll", headers=other)
    assert r.status_code == 409 and "full" in r.json()["detail"]


def test_marks_attendance_transcript_and_audit(client):
    admin, faculty, student, course = setup(client)
    cid = course["id"]
    sid = client.get("/me", headers=student).json()["id"]
    client.post(f"/courses/{cid}/enroll", headers=student)
    r = client.put(f"/courses/{cid}/marks/{sid}", headers=faculty,
                   json={"internal": 25, "midterm": 15, "final": 40})
    assert r.json() == {"total": 80, "grade_point": 9}
    for day, present in (("2026-01-05", True), ("2026-01-06", False)):
        client.post(f"/courses/{cid}/attendance", headers=faculty,
                    json={"day": day, "records": [{"student_id": sid, "present": present}]})
    t = client.get("/me/transcript", headers=student).json()
    assert t["sgpa"] == 9.0 and t["courses"][0]["attendance_pct"] == 50.0
    assert client.get("/audit", headers=admin).json()[0]["action"] == "marks.set"
    assert client.get("/analytics/courses", headers=admin).json()[0]["avg_total"] == 80.0


def test_faculty_cannot_touch_other_course(client):
    admin, _, _, course = setup(client)
    client.post("/admin/users", headers=admin, json={
        "email": "g@x.com", "name": "Other", "password": "secret1", "role": "faculty"})
    other = login(client, "g@x.com", "secret1")
    assert client.get(f"/courses/{course['id']}/students", headers=other).status_code == 403

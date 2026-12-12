from datetime import date
from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=6)


class AdminUserIn(RegisterIn):
    role: str = Field(pattern="^(admin|faculty|student)$")


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: str
    model_config = {"from_attributes": True}


class CourseIn(BaseModel):
    code: str = Field(min_length=2, max_length=20)
    title: str = Field(min_length=1, max_length=150)
    credits: int = Field(ge=1, le=10)
    capacity: int = Field(ge=1)
    faculty_id: int | None = None


class AttendanceRec(BaseModel):
    student_id: int
    present: bool


class AttendanceIn(BaseModel):
    day: date
    records: list[AttendanceRec]


class MarksIn(BaseModel):
    internal: float = Field(ge=0, le=30)
    midterm: float = Field(ge=0, le=20)
    final: float = Field(ge=0, le=50)

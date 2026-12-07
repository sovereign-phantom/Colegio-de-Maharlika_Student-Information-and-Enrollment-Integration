"""
Student Service (port 8001)  -  Group 1, SIA1 Final Project
Owns all student data. It is the SOURCE OF TRUTH for student status (TR-5).
Endpoints: FR-1 POST /students, FR-2 GET /students/{id}, FR-3 PUT /students/{id}
Data is fictional. It lives in memory and resets when the service restarts.

Run:  python -m uvicorn main:app --port 8001
"""
import json
import os
import re
import secrets
import threading
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

# ---------------------------------------------------------------- settings
API_KEY = os.getenv("STUDENT_API_KEY", "clerk-key-2026")   # fictional key
SEED_FILE = Path(__file__).parent / "students.json"

# ---------------------------------------------------------------- data store
students: dict[str, dict] = {}          # the "database": student_id -> record
lock = threading.Lock()                 # one request changes data at a time

def load_seed() -> None:
    with open(SEED_FILE, encoding="utf-8") as f:
        for record in json.load(f):
            students[record["student_id"]] = record

load_seed()

def next_student_id() -> str:
    """Build [YEAR]-[RUNNING NUMBER]. The service assigns it, never the client."""
    year = str(datetime.now().year)
    numbers = [int(sid.split("-")[1]) for sid in students if sid.startswith(year + "-")]
    return f"{year}-{(max(numbers) + 1 if numbers else 1):04d}"

# ---------------------------------------------------------------- validation models (TR-3)
CourseCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,4}[0-9]{3}$")]   # IT101, MATH101
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Program = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
StudentType = Literal["newcomer", "transferee", "returning"]
Status = Literal["admitted", "active", "dropped"]

class StudentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")      # the client cannot send student_id or status
    name: Name
    program: Program
    student_type: StudentType
    completed: list[CourseCode] = Field(default_factory=list)   # completed OR credited subjects

    @model_validator(mode="after")
    def check_type_rules(self):
        if self.student_type == "transferee" and not self.completed:
            raise ValueError("a transferee must list at least one credited subject")
        if self.student_type == "newcomer" and self.completed:
            raise ValueError("a newcomer has no academic history")
        return self

class StudentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[Name] = None
    program: Optional[Program] = None
    status: Optional[Status] = None
    completed: Optional[list[CourseCode]] = None

    @model_validator(mode="after")
    def need_one_field(self):
        if not self.model_dump(exclude_none=True):
            raise ValueError("send at least one field to update")
        return self

# ---------------------------------------------------------------- API key (TR-8)
def require_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    if x_api_key is None or not secrets.compare_digest(x_api_key, API_KEY):
        raise HTTPException(status_code=401, detail="missing or wrong API key")

# ---------------------------------------------------------------- app and error handlers
app = FastAPI(title="Student Service", version="1.0")

@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    """FastAPI returns 422 by default. Our design uses 400 for bad input."""
    details = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"), "problem": e["msg"]}
               for e in exc.errors()]
    return JSONResponse(status_code=400, content={"error": "invalid input", "details": jsonable_encoder(details)})

@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """Every error has the same JSON shape: {"error": "..."}."""
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

# ---------------------------------------------------------------- endpoints
@app.post("/students", status_code=201, dependencies=[Depends(require_api_key)])      # FR-1
def register_student(body: StudentCreate):
    with lock:
        for s in students.values():
            if s["name"].casefold() == body.name.casefold() and s["program"].casefold() == body.program.casefold():
                raise HTTPException(status_code=409, detail=f"duplicate: {s['student_id']} already has this name and program")
        record = {
            "student_id": next_student_id(),
            "name": body.name,
            "program": body.program,
            "student_type": body.student_type,
            "status": "admitted",                 # the clerk activates the profile with PUT (FR-3)
            "completed": body.completed,
        }
        students[record["student_id"]] = record
    return record

@app.get("/students/{student_id}")                                                      # FR-2
def get_student(student_id: str):
    record = students.get(student_id)
    if record is None:
        raise HTTPException(status_code=404, detail="student not found")
    return record

@app.put("/students/{student_id}", dependencies=[Depends(require_api_key)])             # FR-3
def update_student(student_id: str, body: StudentUpdate):
    with lock:
        record = students.get(student_id)
        if record is None:
            raise HTTPException(status_code=404, detail="student not found")
        record.update(body.model_dump(exclude_none=True))
    return record

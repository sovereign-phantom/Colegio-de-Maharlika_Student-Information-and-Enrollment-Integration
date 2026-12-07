"""
Enrollment Service (port 8003)  -  Group 1, SIA1 Final Project
The ORCHESTRATOR. It owns enrollment records only. For every enrollment it ASKS the
Student Service and the Course Service (synchronous HTTP calls) and never keeps a copy
of their data (TR-5). After a successful save it puts a message on an in-memory queue.
A consumer thread "sends" the message by printing it to the log (simulated, TR-7).
Endpoints: FR-5 POST /enrollments, FR-6 GET /students/{id}/enrollments, FR-7 DELETE /enrollments/{id}
Data is fictional. It lives in memory and resets when the service restarts.

Run:  python -m uvicorn main:app --port 8003
"""
import os
import queue
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from starlette.exceptions import HTTPException as StarletteHTTPException

# ---------------------------------------------------------------- settings
STUDENT_URL = os.getenv("STUDENT_URL", "http://127.0.0.1:8001")
COURSE_URL = os.getenv("COURSE_URL", "http://127.0.0.1:8002")
ELIGIBLE_STATUSES = ("admitted", "active")

# ---------------------------------------------------------------- data store (enrollments ONLY)
enrollments: dict[str, dict] = {}       # enrollment_id -> record
lock = threading.Lock()
counter = 0

def next_enrollment_id() -> str:
    global counter
    counter += 1
    return f"ENR-{counter:04d}"

# ---------------------------------------------------------------- simulated message queue (TR-7)
message_queue: "queue.Queue[dict]" = queue.Queue()

def consumer_loop() -> None:
    """Runs in its own thread. Takes messages off the queue and 'sends' them (prints)."""
    while True:
        msg = message_queue.get()
        print(f"[CONSUMER] received {msg['event']} message {msg}", flush=True)
        print(f"[NOTIFY]   SMS to student {msg['student_id']}: you are enrolled in "
              f"{msg['course']} (enrollment {msg['enrollment_id']})", flush=True)
        message_queue.task_done()

def publish(msg: dict) -> None:
    """Called AFTER the 201 response has gone out, so the notification never blocks the client."""
    print(f"[QUEUE]    enqueued {msg}", flush=True)
    message_queue.put(msg)

@asynccontextmanager
async def lifespan(app: FastAPI):
    threading.Thread(target=consumer_loop, daemon=True).start()
    yield

# ---------------------------------------------------------------- calls to the other services (synchronous)
http = httpx.Client(timeout=httpx.Timeout(3.0, connect=1.0))

class ServiceUnavailable(Exception):
    def __init__(self, service: str, saved_nothing: bool):
        self.service = service
        self.saved_nothing = saved_nothing

def ask(service: str, base_url: str, path: str, saved_nothing: bool = True):
    """GET a resource from another service. Returns the JSON, or None for 404.
    Any connection problem, timeout or unexpected reply means the service is unavailable (TR-9)."""
    url = f"{base_url}{path}"
    try:
        reply = http.get(url)
    except httpx.RequestError:
        print(f"[CALL]     GET {url} -> NO ANSWER", flush=True)
        raise ServiceUnavailable(service, saved_nothing)
    print(f"[CALL]     GET {url} -> {reply.status_code}", flush=True)
    if reply.status_code == 200:
        return reply.json()
    if reply.status_code == 404:
        return None
    raise ServiceUnavailable(service, saved_nothing)

# ---------------------------------------------------------------- validation model (TR-3)
StudentId = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{4}$")]        # 2026-0001
CourseCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,4}[0-9]{3}$")]      # IT101

class EnrollmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: StudentId
    course_code: CourseCode

# ---------------------------------------------------------------- app and error handlers
app = FastAPI(title="Enrollment Service", version="1.0", lifespan=lifespan)

@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    details = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"), "problem": e["msg"]}
               for e in exc.errors()]
    return JSONResponse(status_code=400, content={"error": "invalid input", "details": jsonable_encoder(details)})

@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

@app.exception_handler(ServiceUnavailable)
async def service_down(request: Request, exc: ServiceUnavailable):
    text = f"{exc.service} Service unavailable."
    if exc.saved_nothing:
        text += " Nothing was saved."
    return JSONResponse(status_code=503, content={"error": text})

# ---------------------------------------------------------------- endpoints
@app.post("/enrollments", status_code=201)                                              # FR-5
def create_enrollment(body: EnrollmentCreate, background: BackgroundTasks):
    # Step 1 and 2: ask the other services (outside the lock, because these calls are slow)
    student = ask("Student", STUDENT_URL, f"/students/{body.student_id}")
    if student is None:
        raise HTTPException(404, "student not found")
    course = ask("Course", COURSE_URL, f"/courses/{body.course_code}")
    if course is None:
        raise HTTPException(404, "subject not found")

    # Step 3: eligibility (the Student Service is the source of truth for status, TR-5)
    if student["status"] not in ELIGIBLE_STATUSES:
        raise HTTPException(422, f"student not eligible: status is '{student['status']}'")

    # Steps 4 to 6 and the save happen together, so two requests cannot take the last slot
    with lock:
        taken = [e for e in enrollments.values() if e["course_code"] == body.course_code]
        if any(e["student_id"] == body.student_id for e in taken):
            raise HTTPException(409, "duplicate: student is already enrolled in this subject")
        prerequisite = course["prerequisite"]
        if prerequisite is not None and prerequisite not in student["completed"]:
            raise HTTPException(422, f"prerequisite not met: {prerequisite} is not completed or credited")
        if len(taken) >= course["capacity"]:
            raise HTTPException(409, f"subject full: capacity {course['capacity']} reached")
        record = {
            "enrollment_id": next_enrollment_id(),
            "student_id": body.student_id,
            "course_code": body.course_code,
            "enrolled_at": datetime.now().isoformat(timespec="seconds"),
        }
        enrollments[record["enrollment_id"]] = record

    background.add_task(publish, {"event": "enrollment_created", "student_id": record["student_id"],
                                  "course": record["course_code"], "enrollment_id": record["enrollment_id"]})
    return record

@app.get("/students/{student_id}/enrollments")                                          # FR-6
def list_enrollments(student_id: str):
    if ask("Student", STUDENT_URL, f"/students/{student_id}", saved_nothing=False) is None:
        raise HTTPException(404, "student not found")
    mine = [e for e in enrollments.values() if e["student_id"] == student_id]
    details: dict[str, dict] = {}
    for e in mine:                                       # one call per distinct subject
        code = e["course_code"]
        if code not in details:
            course = ask("Course", COURSE_URL, f"/courses/{code}", saved_nothing=False)
            if course is None:
                raise HTTPException(404, f"subject {code} not found")
            details[code] = course
    return {"student_id": student_id,
            "enrollments": [{**e, "course": details[e["course_code"]]} for e in mine]}

@app.delete("/enrollments/{enrollment_id}")                                             # FR-7
def drop_enrollment(enrollment_id: str):
    with lock:
        record = enrollments.pop(enrollment_id, None)
    if record is None:
        raise HTTPException(404, "enrollment not found")
    return {"message": "enrollment dropped, slot released", "enrollment": record}

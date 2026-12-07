"""
Course Service (port 8002)  -  Group 1, SIA1 Final Project
Owns all subject data. The data is PRELOADED and READ-ONLY.
It stores a fixed capacity. It does NOT count enrollments: the Enrollment Service
computes open slots as capacity minus its own count of enrollments.
Endpoint: FR-4 GET /courses/{code}
Data is fictional.

Run:  python -m uvicorn main:app --port 8002
"""
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

# ---------------------------------------------------------------- data store
SEED_FILE = Path(__file__).parent / "courses.json"
courses: dict[str, dict] = {}            # code -> course record

def load_seed() -> None:
    with open(SEED_FILE, encoding="utf-8") as f:
        for record in json.load(f):
            courses[record["code"]] = record

load_seed()

# ---------------------------------------------------------------- app and error handler
app = FastAPI(title="Course Service", version="1.0")

@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """Every error has the same JSON shape: {"error": "..."}."""
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

# ---------------------------------------------------------------- endpoint
@app.get("/courses/{code}")                                                             # FR-4
def get_course(code: str):
    record = courses.get(code)
    if record is None:
        raise HTTPException(status_code=404, detail="course not found")
    return record

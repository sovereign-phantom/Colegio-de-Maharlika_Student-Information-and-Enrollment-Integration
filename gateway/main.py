"""
API Gateway (port 8000)  -  Group 1, SIA1 Final Project
The ONE entry point (TR-6). Clients call http://localhost:8000 and never need to know
which service holds a resource. The gateway only ROUTES: it has no business rules and no data.
It forwards the method, the path, the query, the body and two headers (Content-Type, X-API-Key),
then returns the service reply unchanged (status code and JSON body).

Run:  python -m uvicorn main:app --port 8000
"""
import os
import re

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

# ---------------------------------------------------------------- settings
STUDENT_URL = os.getenv("STUDENT_URL", "http://127.0.0.1:8001")
COURSE_URL = os.getenv("COURSE_URL", "http://127.0.0.1:8002")
ENROLLMENT_URL = os.getenv("ENROLLMENT_URL", "http://127.0.0.1:8003")

# ---------------------------------------------------------------- routing table
# ORDER MATTERS: the first matching rule wins. The enrollment list path
# (/students/{id}/enrollments) must come BEFORE the general /students rule.
ROUTES = [
    (re.compile(r"^students/[^/]+/enrollments$"), "Enrollment", ENROLLMENT_URL),
    (re.compile(r"^students(/[^/]+)?$"),          "Student",    STUDENT_URL),
    (re.compile(r"^courses/[^/]+$"),              "Course",     COURSE_URL),
    (re.compile(r"^enrollments(/[^/]+)?$"),       "Enrollment", ENROLLMENT_URL),
]
FORWARDED_HEADERS = ("content-type", "x-api-key")      # nothing else passes through

client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=1.0))
app = FastAPI(title="API Gateway", version="1.0")

def find_route(path: str):
    for pattern, name, base_url in ROUTES:
        if pattern.match(path):
            return name, base_url
    return None

@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def route(path: str, request: Request):
    target = find_route(path)
    if target is None:
        print(f"[ROUTE]    {request.method} /{path} -> NO ROUTE (404)", flush=True)
        return JSONResponse(status_code=404, content={"error": "route not found"})
    name, base_url = target

    url = f"{base_url}/{path}"
    headers = {h: v for h, v in request.headers.items() if h in FORWARDED_HEADERS}
    body = await request.body()                       # raw bytes: the service validates, not the gateway
    try:
        reply = await client.request(request.method, url, params=request.query_params, content=body, headers=headers)
    except httpx.RequestError:
        print(f"[ROUTE]    {request.method} /{path} -> {name} Service NO ANSWER (503)", flush=True)
        return JSONResponse(status_code=503, content={"error": f"{name} Service unavailable"})

    print(f"[ROUTE]    {request.method} /{path} -> {name} Service ({url}) -> {reply.status_code}", flush=True)
    return Response(content=reply.content, status_code=reply.status_code,
                    media_type=reply.headers.get("content-type", "application/json"))

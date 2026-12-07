import httpx, subprocess, time
E = "http://127.0.0.1:8003"; S = "http://127.0.0.1:8001"
K = {"X-API-Key": "clerk-key-2026"}
res = []
def chk(label, r, exp):
    ok = r.status_code == exp; res.append(ok)
    print(("PASS" if ok else "FAIL"), f"{label}: expected {exp}, got {r.status_code} {r.text[:150]}")
def enr(label, sid, code, exp):
    r = httpx.post(f"{E}/enrollments", json={"student_id": sid, "course_code": code}, timeout=10); chk(label, r, exp); return r
maria, carla, dan, ana, ben = "2026-0001", "2026-0002", "2026-0003", "2025-0012", "2024-0007"
r1 = enr("T1 Maria IT101", maria, "IT101", 201)
enr("T2 Maria IT102 prereq not met", maria, "IT102", 422)
enr("T3 Carla IT102 (credited IT101)", carla, "IT102", 201)
enr("T4 Dan dropped", dan, "IT101", 422)
enr("T5a Ana takes last GE101 slot", ana, "GE101", 201)
enr("T5b Ben GE101 full", ben, "GE101", 409)
enr("T6 Maria IT101 duplicate", maria, "IT101", 409)
enr("404 unknown student", "2099-0001", "IT101", 404)
enr("404 unknown course", maria, "ZZ999", 404)
chk("400 missing field", httpx.post(f"{E}/enrollments", json={"student_id": maria}), 400)
chk("400 malformed id", httpx.post(f"{E}/enrollments", json={"student_id": "abc", "course_code": "IT101"}), 400)
chk("400 extra field", httpx.post(f"{E}/enrollments", json={"student_id": maria, "course_code": "IT101", "x": 1}), 400)
r = httpx.get(f"{E}/students/{maria}/enrollments"); chk("FR-6 Maria list", r, 200); print("    ", r.text[:300])
chk("FR-6 empty list (Dan has none)", httpx.get(f"{E}/students/{dan}/enrollments"), 200)
chk("FR-6 unknown student", httpx.get(f"{E}/students/2099-0001/enrollments"), 404)
ana_id = httpx.get(f"{E}/students/{ana}/enrollments").json()["enrollments"][0]["enrollment_id"]
chk("FR-7 Ana drops GE101", httpx.delete(f"{E}/enrollments/{ana_id}"), 200)
enr("Slot released: Ben now gets GE101", ben, "GE101", 201)
chk("FR-7 unknown enrollment", httpx.delete(f"{E}/enrollments/ENR-9999"), 404)
httpx.put(f"{S}/students/{carla}", headers=K, json={"status": "dropped"})
enr("TR-5 Carla now dropped, rejected", carla, "MATH101", 422)

# TR-9: stop the Course Service, then try to enroll
import os, signal
os.kill(int(open("/tmp/cs.pid").read()), signal.SIGTERM); time.sleep(1.5)
enr("T10 Course Service stopped", maria, "MATH101", 503)
chk("FR-6 with Course Service stopped", httpx.get(f"{E}/students/{maria}/enrollments"), 503)
r = httpx.get(f"{E}/students/{ben}/enrollments")

print("passed", sum(res), "of", len(res))

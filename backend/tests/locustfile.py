"""50 并发车间终端与齐套重算压测脚本（Locust）。

运行方式：
  pip install locust
  locust -f backend/tests/locustfile.py --host=http://127.0.0.1:8000 -u 50 -r 10
"""
from __future__ import annotations

from locust import HttpUser, between, task


class ShopfloorAndPlannerUser(HttpUser):
    wait_time = between(0.5, 2.0)
    token: str = ""

    def on_start(self):
        r = self.client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        if r.status_code == 200:
            self.token = r.json()["token"]

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(5)
    def scan_work_order(self):
        self.client.get("/api/work-orders?status=PLANNED,STARTED&size=5", headers=self.headers)

    @task(3)
    def kitting_overview(self):
        self.client.get("/api/kitting/overview", headers=self.headers)

    @task(2)
    def aps_gantt_and_analytics(self):
        self.client.get("/api/platform/aps-gantt", headers=self.headers)
        self.client.get("/api/platform/analytics", headers=self.headers)

    @task(1)
    def trigger_recalc(self):
        self.client.post("/api/kitting/recalc", headers=self.headers)

import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 5,
  duration: "1m",
  thresholds: {
    http_req_duration: ["p(95)<800"],
    http_req_failed: ["rate<0.02"],
  },
};

const baseUrl = __ENV.BASE_URL || "http://localhost:8000";
const token = __ENV.API_TOKEN || "";
const orgId = __ENV.ORG_ID || "";

export default function () {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (orgId) headers["X-Organization-Id"] = orgId;

  const res = http.get(`${baseUrl}/api/v1/connectors`, { headers });

  check(res, {
    "status is 200": (r) => r.status === 200,
  });

  sleep(1);
}

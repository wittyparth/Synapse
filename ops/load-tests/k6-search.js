import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 10,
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
  const payload = JSON.stringify({
    query: "What decisions were made about authentication?",
  });

  const headers = {
    "Content-Type": "application/json",
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (orgId) headers["X-Organization-Id"] = orgId;

  const res = http.post(`${baseUrl}/api/v1/search/ask`, payload, { headers });

  check(res, {
    "status is 200": (r) => r.status === 200,
  });

  sleep(1);
}

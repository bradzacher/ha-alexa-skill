"""Minimal HTTPS:443 shim for Alexa account linking -> HA /auth/token on :15638.
Exposed via a Lambda Function URL (auth NONE). Forwards ONLY POST /auth/token. Logs no bodies/tokens.
Deliberately sends no X-Forwarded-For (HA returns 400 for untrusted proxies)."""
import base64, os, urllib3

upstream = os.environ.get("UPSTREAM")
if not upstream:
    raise ValueError("UPSTREAM environment variable must be set")
UPSTREAM = upstream.rstrip("/")
http = urllib3.PoolManager(cert_reqs="CERT_REQUIRED", timeout=urllib3.Timeout(connect=2.0, read=4.0), retries=False)

def lambda_handler(event, context):
    rc = event.get("requestContext", {}).get("http", {})
    if rc.get("method") != "POST" or event.get("rawPath") != "/auth/token":
        return {"statusCode": 404, "body": "Not Found"}
    body = event.get("body") or ""
    body = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode()
    h = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    fwd = {"Content-Type": h.get("content-type", "application/x-www-form-urlencoded")}
    if "authorization" in h:  # only if Amazon ever uses HTTP Basic; HA expects body creds
        fwd["Authorization"] = h["authorization"]
    try:
        r = http.request("POST", UPSTREAM + "/auth/token", body=body, headers=fwd)
    except Exception as e:
        print("upstream error:", type(e).__name__)
        return {"statusCode": 502, "body": '{"error":"temporarily_unavailable"}', "headers": {"Content-Type": "application/json"}}
    print("upstream status:", r.status)
    return {"statusCode": r.status, "body": r.data.decode("utf-8", "replace"),
            "headers": {"Content-Type": r.headers.get("Content-Type", "application/json"), "Cache-Control": "no-store"}}

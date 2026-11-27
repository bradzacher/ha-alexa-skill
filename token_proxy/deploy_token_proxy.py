"""Deploy ha-alexa-token-proxy (us-west-2) with a public Function URL.

Reuses the basic-logging role created by lambda/deploy_lambda.py.
Needs iam/grokbot_token_proxy_policy.json on the deploying principal.

Usage:
  AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... UPSTREAM=https://homeassistant.example.com \
    python3 token_proxy/deploy_token_proxy.py

UPSTREAM is the Home Assistant base URL that serves /auth/token (no trailing slash).
"""
import boto3, io, zipfile, os, json

FN = "ha-alexa-token-proxy"
ROLE = "ha-alexa-smart-home-lambda-role"
HERE = os.path.dirname(os.path.abspath(__file__)) or "."

upstream = os.environ.get("UPSTREAM")
if not upstream:
    raise SystemExit("Set UPSTREAM to the Home Assistant URL, e.g. https://homeassistant.example.com")

iam = boto3.client("iam")
lam = boto3.client("lambda", region_name="us-west-2")
role = iam.get_role(RoleName=ROLE)["Role"]["Arn"]

buf = io.BytesIO()
z = zipfile.ZipFile(buf, "w")
z.write(os.path.join(HERE, "lambda_function.py"), "lambda_function.py")
z.close()
try:
    lam.create_function(
        FunctionName=FN,
        Runtime="python3.13",
        Architectures=["arm64"],
        Role=role,
        Handler="lambda_function.lambda_handler",
        Code={"ZipFile": buf.getvalue()},
        Timeout=6,
        MemorySize=128,
        Environment={"Variables": {"UPSTREAM": upstream}},
    )
except lam.exceptions.ResourceConflictException:
    lam.update_function_code(FunctionName=FN, ZipFile=buf.getvalue())
lam.get_waiter("function_active_v2").wait(FunctionName=FN)
try:
    url = lam.create_function_url_config(FunctionName=FN, AuthType="NONE")["FunctionUrl"]
except lam.exceptions.ResourceConflictException:
    url = lam.get_function_url_config(FunctionName=FN)["FunctionUrl"]
for sid, kw in [
    ("public-url", {"Action": "lambda:InvokeFunctionUrl", "FunctionUrlAuthType": "NONE"}),
    ("public-url-invoke", {"Action": "lambda:InvokeFunction", "InvokedViaFunctionUrl": True}),
]:
    try:
        lam.add_permission(FunctionName=FN, StatementId=sid, Principal="*", **kw)
    except lam.exceptions.ResourceConflictException:
        pass
    except TypeError:
        print("boto3 too old for", sid, "- add via console if URL returns 403")
print("Token URI:", url.rstrip("/") + "/auth/token")

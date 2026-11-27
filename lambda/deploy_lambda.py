"""Deploy ha-alexa-smart-home Lambda (us-west-2) + basic-logging role, then reachability test.

Needs iam/grokbot_alexa_lambda_policy.json on the deploying principal.

Usage:
  AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... BASE_URL=https://homeassistant.example.com \
    python3 lambda/deploy_lambda.py [SKILL_ID]

BASE_URL is the Home Assistant base URL (no trailing slash). The Lambda does
not get a long-lived token from this script; set LONG_LIVED_ACCESS_TOKEN on
the function later if you are not passing a token in the Alexa request.
NOT_VERIFY_SSL is left unset so TLS verification stays on.
"""
import boto3, json, io, zipfile, time, sys, os

REGION = "us-west-2"
FN = "ha-alexa-smart-home"
ROLE = "ha-alexa-smart-home-lambda-role"
HERE = os.path.dirname(os.path.abspath(__file__))

base_url = os.environ.get("BASE_URL")
if not base_url:
    raise SystemExit("Set BASE_URL to the Home Assistant URL, e.g. https://homeassistant.example.com")

iam = boto3.client("iam")
lam = boto3.client("lambda", region_name=REGION)
trust = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": {"Service": "lambda.amazonaws.com"},
            "Action": "sts:AssumeRole",
        }
    ],
}
try:
    role_arn = iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
    time.sleep(10)
except iam.exceptions.EntityAlreadyExistsException:
    role_arn = iam.get_role(RoleName=ROLE)["Role"]["Arn"]
iam.attach_role_policy(
    RoleName=ROLE,
    PolicyArn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole",
)
buf = io.BytesIO()
z = zipfile.ZipFile(buf, "w")
z.write(os.path.join(HERE, "lambda_function.py"), "lambda_function.py")
z.close()
env = {"Variables": {"BASE_URL": base_url}}
try:
    arn = lam.create_function(
        FunctionName=FN,
        Runtime="python3.13",
        Architectures=["arm64"],
        Role=role_arn,
        Handler="lambda_function.lambda_handler",
        Code={"ZipFile": buf.getvalue()},
        Timeout=15,
        Environment=env,
    )["FunctionArn"]
except lam.exceptions.ResourceConflictException:
    # Update code only. Do not pass Environment/MemorySize/Timeout here —
    # those would reset live settings (e.g. memory) on every deploy.
    arn = lam.get_function(FunctionName=FN)["Configuration"]["FunctionArn"]
    lam.update_function_code(FunctionName=FN, ZipFile=buf.getvalue())
print("ARN", arn)
if len(sys.argv) > 1:
    lam.add_permission(
        FunctionName=FN,
        StatementId="alexa-smart-home",
        Action="lambda:InvokeFunction",
        Principal="alexa-connectedhome.amazon.com",
        EventSourceToken=sys.argv[1],
    )
    print("Alexa Smart Home trigger added for", sys.argv[1])
def _wait_until_ready() -> None:
    # grokbot cannot call GetFunctionConfiguration, which the boto waiters use.
    # Poll GetFunction instead.
    deadline = time.time() + 120
    while time.time() < deadline:
        cfg = lam.get_function(FunctionName=FN)["Configuration"]
        state = cfg.get("State")
        status = cfg.get("LastUpdateStatus")
        if state == "Active" and status in ("Successful", None):
            return
        if status == "Failed" or state == "Failed":
            raise SystemExit(
                f"Function not ready: State={state} LastUpdateStatus={status} "
                f"{cfg.get('LastUpdateStatusReason', '')}"
            )
        time.sleep(2)
    raise SystemExit("Timed out waiting for function to become Active")

# Reachability: Discovery with a dummy token -> HA should answer 401 -> INVALID_AUTHORIZATION_CREDENTIAL
_wait_until_ready()
ev = {
    "directive": {
        "header": {
            "namespace": "Alexa.Discovery",
            "name": "Discover",
            "payloadVersion": "3",
            "messageId": "t",
        },
        "payload": {"scope": {"type": "BearerToken", "token": "dummy-not-a-real-token"}},
    }
}
r = lam.invoke(FunctionName=FN, Payload=json.dumps(ev).encode())
print("invoke:", r["Payload"].read().decode()[:300])

# Home Assistant Alexa Smart Home skill

AWS Lambda pieces for a custom Alexa Smart Home skill that talks to Home Assistant.

The skill Lambda is a derivative of [jasonacox/ha-alexa-smart-home](https://github.com/jasonacox/ha-alexa-smart-home) / work by Jason Hu and Matthew Hilton, and is licensed under Apache License 2.0 (see `LICENSE` and the copyright header in `lambda/lambda_function.py`).

## Layout

- `lambda/lambda_function.py` — Alexa Smart Home skill. Forwards directives to Home Assistant's `/api/alexa/smart_home` endpoint. Also handles a cheap warmup event (`{"warmup": true}`), which does an unauthenticated GET of `/manifest.json` (expects 200) so it does not trip Home Assistant's invalid-auth log. No HA token is used for warmup.
- `lambda/deploy_lambda.py` — creates or updates the `ha-alexa-smart-home` function (python3.13, arm64, us-west-2) and its basic-logging IAM role, optionally adds the Alexa trigger, then runs a dummy Discovery invoke.
- `token_proxy/lambda_function.py` — small HTTPS shim for Alexa account linking. Exposes a Lambda Function URL and forwards only `POST /auth/token` to Home Assistant. Logs no bodies or tokens, and does not send `X-Forwarded-For` (HA returns 400 for untrusted proxies). Used because HA's token endpoint is not on :443.
- `token_proxy/deploy_token_proxy.py` — creates or updates `ha-alexa-token-proxy` with a public Function URL, reusing the skill Lambda's role.
- `iam/` — IAM policies for the deploying principal. Replace `<ACCOUNT_ID>` with your AWS account ID before attaching them.
- `docs/ha/alexa_voice_locks.yaml` — Home Assistant template lock wrappers so Alexa can use a voice PIN on the garage door and slider gate covers.
- `docs/ha/configuration-alexa.yaml` — example `alexa:` block (entity filter and Amazon events endpoint). Put `alexa_client_id` and `alexa_client_secret` in `secrets.yaml`.

## Environment variables

Skill Lambda (`ha-alexa-smart-home`):

- `BASE_URL` (required) — Home Assistant base URL, no trailing slash.
- `LONG_LIVED_ACCESS_TOKEN` — used only if the Alexa request does not already include a token.
- `DEBUG` — if set, log at DEBUG.
- `NOT_VERIFY_SSL` — if set, disable TLS verification. Leave unset in production.

Token proxy (`ha-alexa-token-proxy`):

- `UPSTREAM` (required) — Home Assistant base URL that serves `/auth/token`, no trailing slash.

## Deploy

1. Substitute `<ACCOUNT_ID>` in the files under `iam/` and attach those policies to the principal you will deploy with.
2. Deploy the skill:

   ```bash
   AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... \
     BASE_URL=https://homeassistant.example.com \
     python3 lambda/deploy_lambda.py [ALEXA_SKILL_ID]
   ```

3. Set `LONG_LIVED_ACCESS_TOKEN` on the function in the AWS console if you are not passing a user token through Alexa account linking.
4. Deploy the token proxy:

   ```bash
   AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... \
     UPSTREAM=https://homeassistant.example.com \
     python3 token_proxy/deploy_token_proxy.py
   ```

   The script prints the Token URI to paste into the Alexa skill's account-linking settings.

Do not commit AWS keys, account IDs, HA tokens, or your Home Assistant URL.

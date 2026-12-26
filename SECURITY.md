# Security Policy

ClientFlow is a portfolio project built to commercial standards. Do not submit real credentials, customer data, private lead/contact records or production payloads to this public repository.

## Reporting

For a vulnerability in a deployed or private environment, contact the project owner through a private channel. Do not publish exploit details or secrets in a public issue.

## Secret handling

- Never commit `.env`, tokens, API keys, passwords, private keys or signing secrets.
- Use fake placeholders only in `.env.example`.
- Bearer webhook tokens must be one-way hashed.
- HMAC signing keys must be encrypted at rest for verifier-only use.
- Do not log secrets or full sensitive payloads.

## Data

Use synthetic fixtures only in public tests and demos. Do not upload customer personal data or production database exports.

## Current status

No production deployment or live provider integration is enabled in this repository; real staging deployment and outbound remain blocked on external inputs (CF-104 / OD-03).

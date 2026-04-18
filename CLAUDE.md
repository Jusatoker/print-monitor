# CLAUDE.md — Engineering Rules (Company-Grade)

> **Read this file in full before writing or modifying any code in this repo.**
> These rules are binding. If you believe a rule should be broken for a specific case, STOP and ask the user for an explicit override using the syntax at the bottom of this file.
>
> **Note for this repo:** rules are written with a Node/TypeScript stack in mind. For this Python repo, read "Express" as "your web framework (Flask/FastAPI)," and "Zod" as "pydantic." The non-negotiables in §0 are stack-agnostic.

---

## 0. Non-negotiables

1. **Every HTTP route is authenticated by default.** Public routes explicitly whitelisted in code with a comment.
2. **Every input route validates server-side.** Client checks don't count.
3. **Secrets never live in source.** Env vars only; `.env` gitignored.
4. **Payment, billing, secrets, and admin routes get an extra role check on top of auth.**
5. **Error paths implemented, not TODO'd.**
6. **No commits to `main` directly.** Feature branches + PRs.
7. **If uncertain about security, stop and ask.**

---

## 1. Project shape

- Frontend: no giant single-file HTML with inline scripts. Component-based.
- Backend: thin routes → services → db. Default stack: Node + Express + TS + Zod + Prisma + Postgres. (For Python: FastAPI/Flask + pydantic + SQLAlchemy.)
- Root README, `.env.example`, and `.gitignore` required.

---

## 2. Auth & authz

- Every route private until proven public. Apply auth middleware globally; mark public routes explicitly.
- Admin routes get extra role check.
- User-owned data — ownership check in the service.
- Stripe: signatures verified, keys env-only, admin role for config.
- JWTs short-expiry, secret in env, no sensitive data in payload.
- Passwords: bcrypt (cost ≥ 12) or argon2id. Min length 12. Never logged or emailed.

---

## 3. Input validation

- Every input route has a schema.
- Strings min/max; numbers bounded; IDs format-checked; enums fixed; money in cents.
- Never return raw user objects — explicit field selection.

---

## 4. Error handling & unhappy paths

- 401/403/400/404/409/5xx all handled. Central error handler. No stack traces leaked in prod.
- Before declaring done: try to break it (empty body, extra fields, wrong types, no auth, wrong owner, DB down, burst load).

---

## 5. Documentation

- Root README: what, stack, quick start, env vars, scripts, architecture, testing, deployment.
- Inline: doc comments on services and non-obvious schemas. No commented-out code.

---

## 6. Typed languages

- TypeScript or Python type hints from day one. Strict mode / mypy strict. No untyped escape hatches without a comment.

---

## 7. Testing

- Each new feature ships with at least one test. Integration tests for routes (one per failure mode), unit tests for non-trivial logic, E2E for critical flows. CI runs tests on every PR.

---

## 8. Git workflow

- No direct commits to `main`. Feature branches + PRs. See `GIT_WORKFLOW.md`.

---

## 9. Secrets & env

- `.env.example` committed and complete. `.env` gitignored. Validate env at boot. Production secrets in a manager. Rotate anything that may have leaked.

---

## 10. Logging

- Structured logger. Request id on every line. Never log credentials or PII.

---

## 11. Dependencies

- Maintained, widely used, no high CVEs. Pin versions. Audit before every release.

---

## 12. AI-assisted coding (rules for Claude)

1. Don't claim done until unhappy paths are walked.
2. Don't add a route without schema + auth in same change.
3. Don't edit auth/config/payment files without re-reading this file.
4. No commits to `main`.
5. Read existing code before inventing patterns.
6. Surface risk explicitly, not as a footnote.
7. Prefer small PRs (split if >5 files / >300 lines).

---

## 13. Override syntax

To skip a rule: restate the risk, ask for explicit confirmation, leave a `RULE-OVERRIDE` comment with date and follow-up, add a `TODO.md` entry. Overrides are never silent.

---

## 14. When in doubt

Secrets/money/PII → assume worse, ask first. Feature feels wrong → re-walk §4.3.

End of rules.

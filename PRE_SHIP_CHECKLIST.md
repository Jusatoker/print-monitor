# Pre-ship checklist

> Before saying "done." Any unchecked box = not shipped.

## Auth & authz
- [ ] Every route has auth (or `# PUBLIC:` comment).
- [ ] Admin routes have extra role check.
- [ ] User-owned data routes check ownership in service.
- [ ] No secrets in responses, logs, or client bundles.
- [ ] Payment: signatures verified; keys env-only.

## Input validation
- [ ] Every route has schema for body / query / params.
- [ ] Strings min/max; numbers bounded; IDs format-checked.
- [ ] Enums fixed sets.
- [ ] Money in integer cents.
- [ ] Invalid → 400 structured error.

## Unhappy paths
- [ ] Empty body → 400.
- [ ] Extra fields → handled.
- [ ] Wrong types → 400.
- [ ] No token → 401.
- [ ] Wrong owner → 403.
- [ ] Missing resource → 404.
- [ ] Duplicate → 409.
- [ ] DB down → clean 5xx.

## Output
- [ ] No private fields leaked.
- [ ] No stack traces in prod.

## Types
- [ ] No untyped escape hatches without a comment.
- [ ] External input types from schemas.
- [ ] Type checker passes.

## Tests
- [ ] Integration test: happy + auth fail + validation fail.
- [ ] Suite passes.

## Docs
- [ ] New env vars in `.env.example`.
- [ ] New scripts in README.
- [ ] New concepts documented.

## Git & review
- [ ] On feature branch.
- [ ] Small commits, imperative messages.
- [ ] PR description: what/why/how-to-test/follow-ups.
- [ ] Re-read my own diff.

## Secrets & config
- [ ] No `.env` committed.
- [ ] No hard-coded credentials.
- [ ] App boots with only `.env.example` vars.

## Observability
- [ ] Request id + user id on every log line.
- [ ] No stray prints/console.log.
- [ ] No PII/secrets in logs.

## Final gut check
- [ ] On-call can debug at 3am from logs?
- [ ] Attacker can't reach restricted data?
- [ ] Comfortable with another feedback review?

All three yes → ships.

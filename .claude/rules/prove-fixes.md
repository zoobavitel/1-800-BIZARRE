# Prove every fix

A fix is done only when there is evidence the user can rerun. "Should work" and "this fixes it"
are not evidence. This applies to fixes Claude proposes and to fixes the user proposes:
never approve a fix by reasoning alone.

## The proof ladder

1. **Reproduce first (red).** Before changing code, write a test that fails on the current code
   for the reported reason: Django `TestCase` in `backend/src/characters/tests/`, Jest in
   `frontend/src/**/*.test.*`, or Playwright for UI flows. Show the failing output. If a test is
   truly impossible, write exact manual repro steps and show the failing observation.
2. **Fix (green).** Rerun the same test. It passes. Show the output.
3. **Revert check.** Undo only the fix (`git stash push -- <fix files>`), rerun the test, and see
   it fail again. Then `git stash pop`. This proves the test guards the bug.
4. **No regressions.** Run what the change touches:
   - Backend: `cd backend/src && ../../.venv/bin/python manage.py test characters`
   - Models changed: `../../.venv/bin/python manage.py makemigrations --check --dry-run`
   - Frontend: `npm run test:unit:frontend` and `npm run build`
5. **Real path.** Repeat the original repro steps in the running app (`npm run dev`) or with
   Playwright, and confirm the symptom is gone.
6. **CI green** on the PR. CI runs the backend on Postgres; SQLite passing locally is not enough
   for locking or transaction behaviour.
7. **After deploy.** Check the original symptom on production and the logs (`journalctl`).

## Reporting

- Put a **Proof** section in the PR: each step's command and result, pass or fail.
- Say plainly which steps were not done and why. Never mark a step done without its output.
- Give the user the exact commands so they can rerun steps 1–4 themselves.

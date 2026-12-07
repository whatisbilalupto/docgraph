# DocGraph Agent Rules

- Before saying Done, run pytest + vitest + playwright. E2E must use real backend + real browser, NO mocks for critical flows.
- Keep `dashboard/src/pages/` `.jsx`-only (no `.ts`/`.tsx` page components).
- Never commit directly to `main` for unverified work; verify all CI jobs (`backend`, `frontend-unit`, `e2e`) are green on GitHub Actions.
- Preserve existing safety gates (`approval=true` required for mutations, path traversal guards blocked with HTTP 400).

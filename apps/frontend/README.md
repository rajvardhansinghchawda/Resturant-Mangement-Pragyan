# Restaurant OS frontend

Next.js 16 (App Router, strict TypeScript, Tailwind 4). See the [root README](../../README.md) for how to run the stack.

```sh
pnpm install
pnpm lint && pnpm typecheck && pnpm test
pnpm gen:api     # regenerate lib/api/schema.d.ts from ../backend/openapi.yaml
pnpm build
```

- All API calls go through [lib/api/client.ts](lib/api/client.ts) (CSRF, idempotency keys, safe retries, error normalisation).
- Money: [lib/money.ts](lib/money.ts) works in integer paise with `BigInt`. Never use JS numbers for money.
- Design tokens: [app/globals.css](app/globals.css) (`@theme`), from PRD §5.5.
- Next.js 16 has breaking changes from older versions; read `node_modules/next/dist/docs/` before using an unfamiliar API (see [AGENTS.md](AGENTS.md)).

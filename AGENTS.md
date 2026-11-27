# Marketian

Every site of marketian.net on one Hostinger VPS, all in Docker behind one Caddy proxy:
`proxy/`, `infra/` (shared PostgreSQL), `sites/<name>/`, `scripts/`.

- **Start here:** [STATUS.md](STATUS.md) (where we left off, what is live, what needs the owner),
  then `Project Planning/02-status.md` (full status, change log) and `03-decisions.md`.
- **Never** commit a `.env`, copy the SSH private key, run `scripts/first-deploy.sh` on the server
  or start the proxy there with `CADDYFILE=` set. Deploy to the live server only when the owner says so.
- **Databases:** own PostgreSQL server only for the portfolio, WA and SMS; every other product gets
  its own database on the shared server (`scripts/create-db.sh <name>`).
- **Sign-in:** one Marketian account (accounts.marketian.net, OpenID Connect) for everything, admin
  pages included (`ADMIN_EMAILS`). WA also keeps its username/password sign-in.
- **Not live yet:** `sites/tracking` and `sites/sms` are only in `docker-compose.local.yml`.
  Everything on a PC: `scripts/local-up.sh` (README, "Run everything on your computer").
- **After any work:** run the site's tests, update STATUS.md and the change log in 02-status, commit
  to `main` and push.

## Project skills

How-to guides for the common jobs. Claude Code loads them by itself; in Codex, read the file before
doing that job.

| Job | Read |
|---|---|
| Add a product or site | `.claude/skills/marketian-new-product/SKILL.md` |
| Sign-in, accounts, `register_product`, admin pages | `.claude/skills/marketian-signin/SKILL.md` |
| Models, migrations, databases, backups | `.claude/skills/marketian-database/SKILL.md` |
| Deploy or roll back on the VPS | `.claude/skills/marketian-deploy/SKILL.md` |
| Marketian SMS: porting Laravel endpoints to Django | `.claude/skills/marketian-sms-port/SKILL.md` |
| Security review of a change or site | `.claude/skills/marketian-security-review/SKILL.md` |
| Docs and commit messages | `.claude/skills/marketian-docs-and-commits/SKILL.md` |

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- When graphify-out/graph.json exists, run `graphify query "<question>"` before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Read raw files only for lines the graph or an earlier read already located. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. When the answer is under a Markdown heading, `graphify section "<heading>"` prints that section's text, so the .md need not be opened. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.

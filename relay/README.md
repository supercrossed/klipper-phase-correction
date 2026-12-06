# Report relay

The web panel's *Past tests* → **Report** builds one ZIP in the browser: the
picked test reports (paths, URLs and IP addresses removed), optionally the
plugin's state, the profile and the measurement settings, and a comment. The
user sees every file and its content first. **Save ZIP** keeps it on the
device; **Send** (only when the panel has a relay address) uploads it here,
to a [Cloudflare Worker](worker.js) on the free plan, with no account needed
on the user's side.

## What happens to a report

| | Only the developer | Public on GitHub |
|---|---|---|
| Stored | Workers KV, deleted after 90 days | the same until published; published reports stay until deleted |
| Issue | in the private repository (`PRIVATE_REPO`), label `private` | in the private repository, label `wants-public` |
| Published | never | when the developer adds the label `publish`: an issue in `PUBLIC_REPO` with the tests, the comment and a download link, **without the contact** |
| Download | signed link in the private issue only | the same; after publishing, the public link |
| Delete | the panel that sent it (it keeps the report code and a delete token in the browser): removes the ZIP and closes the issue(s) | the same, also the public issue |

The relay keeps no IP addresses (the rate limiter uses the address and does not
store it), sets no cookies and has no other data than the ZIP and the form
fields (destination, kind, printer, title, what the panel found on the
printer, tests summary, comment, contact). It accepts only the
panel's format: an uncompressed ZIP of at most 20 MB and 64 files with plain
names and a `manifest.json`. A small proof of work (a second or two in the
browser) replaces a CAPTCHA, so the panel loads no third-party script; there
is a rate limit per client and a daily limit for the whole service.

User text goes into code blocks in the issues (no markdown, links or
@mentions). Treat every received ZIP as untrusted: open the JSON files with
a text editor or the panel, never run anything from a report.

## Setup (once)

1. A free Cloudflare account. On the computer with this repository:
   `cd relay && npx wrangler login`.
2. Storage: `npx wrangler kv namespace create REPORTS`, put the printed `id`
   into `wrangler.toml`.
3. A **private** GitHub repository for the reports (`PRIVATE_REPO` in
   `wrangler.toml`) with the labels `private`, `wants-public` and `publish`.
4. A fine-grained GitHub token (Settings → Developer settings → Fine-grained
   tokens): repository access only to the private and the public repository,
   permission *Issues: Read and write*. Then the secrets:

   ```sh
   npx wrangler secret put GITHUB_TOKEN      # the token
   openssl rand -hex 32 | npx wrangler secret put HMAC_SECRET
   openssl rand -hex 32 | tee /dev/stderr | npx wrangler secret put ADMIN_TOKEN
   ```

5. `npx wrangler deploy` prints the address
   (`https://pc-reports.<account>.workers.dev`).
6. In the private repository: copy [publish.yml](publish.yml) to
   `.github/workflows/`, add the variable `RELAY_URL` (the address) and the
   secret `RELAY_ADMIN_TOKEN` (the `ADMIN_TOKEN`).
7. Set `REPORT_API` in `web/index.html` to `<address>/v1` (the project's
   relay: `https://pc-reports.phasecorrection.workers.dev/v1`). Empty, the
   panel only saves the ZIP.

The token expires after at most a year: create a new one and repeat
`npx wrangler secret put GITHUB_TOKEN`.

## API

| | |
|---|---|
| `GET /v1/challenge` | `{challenge, bits}` for the proof of work |
| `POST /v1/report` | form: `challenge`, `nonce`, `meta` (JSON: `dest` `private`/`public`, `kind` `result`/`problem`/`question`, `printer`, `title`, `detected`, `plugin`, `summary` [lines], `comment`, `contact`), `bundle` (the ZIP) → `{code, delete_token, dest}` |
| `POST /v1/report/<code>/delete` | JSON `{token}` |
| `GET /v1/file/<code>?k=<signature>` | the ZIP (no signature needed once published) |
| `POST /v1/publish/<code>` | `Authorization: Bearer <ADMIN_TOKEN>`; only for `dest: public` |

Test: `node relay/test_worker.mjs` (the panel's own ZIP writer, an in-memory
KV and a fake GitHub API).

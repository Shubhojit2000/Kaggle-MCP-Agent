# Authentication — what works and what doesn't in v0.1

This document records the auth options tested for the **Kaggle-MCP-Agent**,
why we ended up where we did, and the bug found in the community
`kaggle-mcp-server`.

## TL;DR

| Method | Works? | Where the credential lives | Notes |
|---|---|---|---|
| **Local stdio `kaggle-mcp-server.exe` + `KGAT` token** | ✅ **Yes** | `KAGGLE_API_TOKEN` env var / `.env` | The path this repo uses. No OAuth dance, works on Windows/macOS/Linux. |
| Remote `https://www.kaggle.com/mcp` + `KGAT` token (Python client) | ❌ No | `.env` | `initialize` + `tools/list` succeed; **every `tools/call` returns `isError: true`**. The token authenticates the transport but not tool execution. |
| OpenCode-hosted OAuth 2.0 (`opencode mcp auth kaggle`) | ❌ No | `~/.local/share/opencode/mcp-auth.json` | The OAuth dynamic-client-registration flow did not complete on our test setup (`mcp-auth.json` stayed `{}`, browser never opened). Some tools worked intermittently, others returned "Unauthenticated". |

---

## The local stdio path (what works)

The community `kaggle-mcp-server` package (`pip install --user
kaggle-mcp-server`) is a FastMCP-based server that, when invoked as a process,
speaks JSON-RPC 2.0 over stdin/stdout. It internally calls `kagglesdk`, which
talks to Kaggle's **private** REST API using a static `KGAT_...` token. Because
the token is used against the private API (not the public MCP endpoint), tool
execution is authorised — no OAuth needed.

### Setup

```bash
pip install --user kaggle-mcp-server kagglesdk "mcp==1.29.0"
```

Set `KAGGLE_API_TOKEN` in `.env`. The path to the `kaggle-mcp-server` binary is
auto-resolved by `local_mcp._resolve_exe()`:

1. `KAGGLE_MCP_SERVER_EXE` env var (explicit full path)
2. `kaggle-mcp-server` on `PATH`
3. Common per-user install locations:
   - Windows: `%APPDATA%\Python\Python312\Scripts\kaggle-mcp-server.exe`
   - POSIX: `~/.local/bin/kaggle-mcp-server`

### Verified flow

`kernel_pull` + `kaggle_mcp_agent.push.save_notebook_version` (the
`kagglesdk`-direct helper) on `shubhojitnaskar/mcpnotebook`:

1. `kernel_pull("shubhojitnaskar", "mcpnotebook")` returned v1 (one code cell
   with `HF_TOKEN = "hf_..."`).
2. The `.ipynb` was edited: `print(1)` appended to cell 0; new cell 1 with
   `print(2)` inserted.
3. `save_notebook_version(slug="shubhojitnaskar/mcpnotebook", ...)` returned
   `{"versionNumber": 2, "kernelId": 127378269}` — a clean v2 update.
4. `kernel_session_status` → `COMPLETE`.

---

## Why the remote endpoint with a static token fails

`https://www.kaggle.com/mcp` is the documented public MCP endpoint. With a
static `KGAT_...` bearer token:

- `initialize` succeeds (server responds with `protocolVersion`, `capabilities`,
  `serverInfo`).
- `tools/list` succeeds — returns the full catalogue (40+ tools).
- `tools/call` **always returns `isError: true`** with the generic message
  `"An error occurred invoking '<tool>'."` — even for tools that should work
  without any logged-in user context (`search_competitions`, `get_user_profile`).

This proves the `KGAT_...` token authenticates the transport handshake but
does NOT authorise tool execution on the public endpoint. Per Kaggle's docs,
**tool execution on the public remote MCP endpoint requires OAuth 2.0**.

---

## Why OpenCode OAuth didn't work on our setup

With `opencode.json` configured for the remote `https://www.kaggle.com/mcp`
endpoint and `oauth: {}` so OpenCode runs RFC 7591 Dynamic Client Registration:

- `opencode mcp auth kaggle` was supposed to open a browser for the OAuth flow.
  In our setup the browser never opened and
  `~/.local/share/opencode/mcp-auth.json` stayed `{}` (empty JSON).
- After restarting OpenCode, `mcp.kaggle` showed a mix of states:
  `get_user_profile` worked intermittently, while `kernel_pull` and
  `search_competitions` returned "Unauthenticated".

We did not isolate the root cause; the local stdio path removed the
dependency on OAuth for v0.1, so the OAuth path was parked. If you need the
remote MCP endpoint and have OAuth working, please file an issue describing
your setup — we'd welcome a doc update.

---

## The `kernel_push` slug bug

The community `kaggle-mcp-server`'s `kernel_push` tool
(`kernels.py:90-117` in version 0.2.0) builds an `ApiSaveKernelRequest` and
sets `new_title`, `text`, `language`, `kernel_type`, `is_private` — but never
sets `slug`. As a result, every push is treated by Kaggle's `SaveKernel` as
creating a NEW notebook. If a notebook with the same title already exists in
your account, the response is:

```
409 Client Error: Conflict for url: https://api.kaggle.com/v1/kernels.KernelsApiService/SaveKernel
```

### Workaround (`kaggle_mcp_agent.push.save_notebook_version`)

Call `kagglesdk`'s `KernelsApiClient.save_kernel` directly and set
`req.slug = "{owner}/{kernel-slug}"`:

```python
from kaggle_mcp_agent.push import save_notebook_version

result = save_notebook_version(
    slug="owner/mynotebook",
    title="Mynotebook",
    text=ipynb_json,
    language="python",
    kernel_type="notebook",
    is_private=True,
)
# {"versionNumber": 2, "kernelId": 127378269, ...}
```

With `slug` set, Kaggle creates a new **version** of the existing notebook
(v1 → v2 → ...) instead of trying to create a new one with a duplicate title.

### Long-term fix

Patch `kaggle_mcp_server/kernels.py`'s `kernel_push` to accept and forward a
`slug` argument so the MCP tool itself can update an existing notebook.
Until then, this repo uses the `kagglesdk`-direct workaround.

---

## Token security

- Generate tokens at `https://www.kaggle.com/settings` → API → **Generate New
  Token**. They begin with `KGAT`.
- **Never commit your token.** `.env`, `*.token`, and `opencode.json` are
  gitignored in this repo; only `.env.example` and
  `examples/opencode.example.json` (with placeholders) are committed.
- If you leak a token (paste in chat, push to a public repo), **regenerate**
  at the settings page and update `KAGGLE_API_TOKEN` in `.env`. Treating any
  Kaggle token like a password is safer — it carries your account's
  permissions (read private notebooks, push new versions, submit to
  competitions, etc.).

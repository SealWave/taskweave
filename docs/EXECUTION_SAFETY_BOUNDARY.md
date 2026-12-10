# Next implementation boundary: permissioned execution

The YouTube demo is a persisted simulation. `POST /api/automations/{id}/execute`, direct bot runs, and legacy bot approval/dry-run remain disabled. A plan may contain AI-generated Python and AI-declared `required_capabilities`; neither the script nor its declaration is trusted.

## What was verified

- Packaged Electron was exercised on the KDE Wayland desktop, not only under Xvfb. The pipeline, plan, simulation events, and saved history rendered in the app window after restart.
- Blocking the SSE event URL produced a distinct disconnected-view message. The saved run remained available for replay; closing or losing the view did not cancel or erase it.
- `bwrap --unshare-all` works on this host as a feasibility check. That alone is **not** a safe bot runtime: granting the sandbox direct Wayland/X11, browser-profile, home-directory, or network access would defeat the intended capability boundary.

## Trust boundary and recommended sequence

1. Define a versioned manifest for each action: exact capability, target app/domain/file scope, input/output types, timeout, approval class, provenance, and a deny-by-default parser. The new `permission_review` endpoint only displays *claimed* metadata and always returns `execution_enabled: false`.
2. Introduce a broker that accepts typed actions from a worker and enforces scopes against an independently stored grant. Never treat model output or bot `script_content` as a grant.
3. Run untrusted code in an OS-isolated worker with no direct network, desktop socket, secrets, browser profile, or writable host mounts. Use narrow IPC to the broker; enforce wall time, CPU/memory/process limits, cancellation, and revocation. Validate the sandbox on each supported platform, not just this Linux host.
4. Persist explicit approvals for consequential effects such as posting, purchases, messages, account changes, or deletions. Bind approval to workflow version, exact action and scope, expiry, and approver; audit grants, denials, calls, cancellation, and outcomes.
5. Add independent postcondition verification and bounded recovery before enabling a live mode. The executing bot's success return is insufficient evidence.

## Release gate for live execution

Keep all live routes at 403 until tests show that a hostile script cannot read home/secrets, reach the network or desktop without a broker grant, escape app/domain/file scope, outlive cancellation, evade time/resource limits, or act without required approval. A real action also needs a verifier that can report failure independently. The existing Python runner no longer executes generated scripts in the API process.

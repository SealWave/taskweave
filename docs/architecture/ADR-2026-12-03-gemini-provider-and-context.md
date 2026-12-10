# ADR: Gemini provider, credentials, and context budget

**Status:** Accepted for implementation  
**Date:** 2026-12-03

## Requirements

- Make Gemini selectable for default planning, capture processing, and AI generation.
- Let task agents select a Gemini model profile, so the choice survives across runs.
- Keep the API key out of source, renderer persistence, SQLite, and ordinary JSON settings.
- Use only Gemini models currently documented with a free tier and retrieve each
  model's input limit from Google's model metadata API.
- Use the model's real context limit for BaseAgent budgeting; do not silently truncate input.
- Keep LM Studio as the default local option and preserve existing local-model behavior.

## Architecture

```mermaid
flowchart LR
  UI[Settings / Agent Builder] -->|key once via trusted IPC| Electron[Electron main process]
  Electron -->|OS-encrypted credential file| Vault[OS secure storage]
  Electron -->|authority-protected update| Backend[FastAPI provider layer]
  Vault -->|decrypt on app start| Backend
  Backend -->|Bearer auth, fixed Google endpoint| Gemini[Gemini OpenAI-compatible API]
  Backend -->|x-goog-api-key, model metadata only| Models[Gemini model metadata API]
  Backend --> Budget[BaseAgent context budget]
  Profile[Agent model profile] --> Budget
  Budget --> Backend
```

## Decisions

1. **Use the official OpenAI-compatible Gemini chat endpoint.** The project already routes
   generation, tools, streaming, and JSON responses through the OpenAI Python client. Gemini's
   official compatibility endpoint supports chat completions, streaming, function calls, and
   structured output, so this avoids a second agent runtime while reusing existing validated
   parsers.
2. **Use the native Gemini models endpoint for inventory and token limits.** The compatibility
   model list does not expose the provider's input token limit consistently. PCOS calls the
   fixed Google metadata endpoint from FastAPI, passes the API key in `x-goog-api-key`, and only
   publishes an allowlisted free-tier model ID, input limit, and output limit to the UI. Metadata
   availability does not prove that an individual Google Cloud project is on the free billing
   tier.
3. **Restrict Gemini model IDs to models documented with free Standard-tier usage.** The current
   allowlist includes `gemini-3.5-flash-lite`, `gemini-3.8-flash`, and `gemini-3.1-flash-lite`.
   Gemini 3.5 Flash-Lite is the default because Google describes it as cost-efficient and
   optimized for agentic tasks. Read each input limit from Google's model metadata API instead of
   assuming a fixed limit. This does not guarantee zero charges if the user's
   project has paid billing enabled. Paid-only grounding, caching, batch, flex, and priority
   features are not enabled by this integration. Project billing status remains controlled by
   Google.
4. **Store credentials through Electron `safeStorage`.** On Linux, saving is rejected when
   Electron reports the `basic_text` backend; an available KWallet/Secret Service is required.
   Windows and macOS use Electron's OS-backed secure storage. The decrypted key exists only in
   Electron/backend process memory and is never sent back to the renderer.
5. **Bind runtime credentials through Electron authority.** A narrow internal FastAPI route
   accepts only the Gemini credential from trusted Electron IPC. This supports immediate use
   without storing the key in the project database or plaintext provider config.
6. **Read context limits from model metadata and apply them to agent calls.** Gemini profile
   creation captures the API-reported input limit; BaseAgent loads it automatically from the
   selected profile. The default-provider path also persists the active model's reported limit.
   Existing context-budget behavior rejects prompts that exceed the budget instead of dropping
   content without notice.

## Alternatives considered

- **Gemini native SDK for every AI call:** better access to provider-specific features, but it
  would require a second implementation of cancellation, tool-call loops, structured responses,
  and instrumentation. Not needed for the selected supported feature set.
- **Store the key in `lm_config.json` or the frontend:** simpler setup, but leaves a reusable
  secret in plaintext and conflicts with the project's trusted desktop boundary.
- **Always shorten prompts to fit LM Studio:** keeps local hardware compatibility but throws
  away task context. The user requested more context, so model selection plus measured context
  limits is the adopted approach.
- **Expose every model returned by Google:** risks selecting models without the required free
  tier or agent features. PCOS uses a small, documented free-tier allowlist instead.

## Failure behavior

- Missing/invalid credentials prevent Gemini selection and report a safe, non-secret error.
- Missing API-reported input limits do not get replaced with an assumed large context value.
- Unknown or non-allowlisted Gemini model IDs are rejected by both profile validation and the
  active-provider configuration route.
- If secure storage is unavailable, Settings explains that the OS keyring must be started; it
  does not fall back to plaintext persistence.

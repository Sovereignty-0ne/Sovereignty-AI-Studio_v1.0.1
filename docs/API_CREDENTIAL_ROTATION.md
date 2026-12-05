# Provider API credential rotation

## Provider set

The current provider-lane example names OpenAI, Anthropic, xAI, GitHub Copilot, and DuckAI. This procedure covers the external API credentials for OpenAI, Anthropic, and xAI first. The example registry keeps lanes disabled until their credential references and owner policy are configured.

## Rotation sequence

1. Create a replacement key in the provider's official console. Keep the old key active.
2. Put the replacement into the device's Keychain-backed credential store. Never place key material in Git, issue comments, SCAR payloads, screenshots, or chat transcripts.
3. Perform a real authenticated, least-privilege provider request using the replacement key. Format checks alone are not proof of validity.
4. Call `TokenManager.rotate(provider, new_key, verifier)`. The verifier must return the boolean `True` only after a successful provider authentication check.
5. Confirm the service has reloaded the replacement, the intended provider route succeeds, and metadata-only evidence records the provider, key identifier/fingerprint, time, consumer, and result. Never record the key itself.
6. Inventory all consumers and update them before revoking the old key.
7. Revoke the old key at the provider only after all consumers pass the replacement-key health check. Confirm the old key is rejected.

## Current implementation contract

- `TokenManager.rotate` verifies before replacement.
- A failed provider verification leaves the active credential unchanged.
- Persistence uses authenticated encryption and atomic file replacement.
- Missing encryption keys, malformed ciphertext, symlinks, and permissive file modes produce explicit errors rather than an empty credential store.
- Provider status and logs contain metadata only.
- The encrypted local file store is a compatibility path, not hardware-backed storage. The iOS application must use its Keychain-backed credential references for device persistence.

## Console entry points

- OpenAI: https://platform.openai.com/api-keys
- Anthropic: https://console.anthropic.com/settings/keys
- xAI: https://console.x.ai/

## Evidence states

Use `NOT_STARTED`, `KEY_CREATED`, `STAGED`, `PROVIDER_VERIFIED`, `CONSUMERS_UPDATED`, `OLD_KEY_REVOKED`, and `COMPLETE`. Mark `COMPLETE` only after the replacement is verified across every inventoried consumer and the old key is confirmed revoked.

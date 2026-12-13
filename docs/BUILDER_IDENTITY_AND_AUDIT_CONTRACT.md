# Builder Identity, Authorization, Memory and Evidence Contract

**Status:** Integration contract — implementation is partial; production identity binding is NOT CONFIGURED.
**Owner authority:** Human owner, established through the resource-owning identity provider.
**Control plane:** GateOne authorization + Genesis task provenance + DevAssist420 coordination.
**Evidence:** SCAR; evidence records decisions and outcomes but never grants authority.

## 1. Two authorization planes — never conflate them

### 1.1 Resource-owner identity and authorization

GitHub, an identity provider, a local operating system, and a deployment platform each own their own access-control decisions. Their authenticated account, organization membership, repository roles, OAuth grants, SSH keys, and credentials determine which resources that principal may access.

The platform MUST obtain resource-scoped authorization from the system that owns the resource. A GitHub username, organization name, repository URL, chat history, user profile, or self-asserted Superadmin / Developer label is not proof of access.

A connector session is evidence that a connector has made particular tools available to this ChatGPT session. It is not proof that the model inherited the user's complete account identity, administrator role, phone filesystem, shell, or every repository permission.

### 1.2 AI-session authorization

The AI runtime receives only the tools, data, and capabilities explicitly bound to its current authenticated session. The runtime MUST NOT infer authority from:
- a display name or spoken name;
- role text supplied by a client;
- prior conversation or memory;
- a provider's model identity;
- a successful signature that is not bound to the intended principal, task, audience, and scope.

A successful identity proof establishes who. A separate authorization decision establishes what that principal may do. Provenance establishes what happened. These are three distinct records and trust boundaries.

## 2. Builder identity control plane

~~~text
Human Owner
    |
    v
Builder Identity Registry
    |
    +--> Cryptographic identity proof
    |
    +--> Resource-owner authorization adapters
    |       +--> GitHub
    |       +--> Local OS / Files
    |       +--> AI Providers
    |       +--> Deployment target
    |
    v
GateOne: capability authorization
    |
    v
Genesis: immutable task intent + provenance
    |
    v
DevAssist420SGHv119: coordination, not authority
    |
    v
Bounded execution adapters
    |
    v
Heavy Judge / independent release verification
    |
    v
SCAR: durable append-only evidence
    |
    v
Owner-visible receipt, result, or recoverable failure
~~~

Every adapter MUST return a typed result that distinguishes ALLOW, ALLOW_WITH_APPROVAL, REQUIRE_CONFIRMATION, DENY, UNAVAILABLE, and ERROR. An unavailable identity provider or resource API is not an implicit allow and must not be misreported as an identity mismatch.

## 3. Capability envelope

Every machine action is bound to an immutable, signed task envelope containing at least:
- task_id and canonical task digest;
- authenticated principal and principal type;
- resource provider and canonical resource identifier;
- audience and adapter identity;
- exact capability scopes;
- requested operation and purpose;
- policy ID/version/hash and epoch;
- issuance and expiry timestamps;
- approval ID and approving owner where required;
- nonce/replay identifier;
- branch and file scope for repository writes.

The adapter MUST validate the signature, issuer, audience, expiry, nonce, resource, operation, scope, policy epoch, and approval binding before execution. It MUST re-check the resource owner's permissions at the resource boundary. No model, coordinator, provider, Judge, or SCAR record may authorize itself.

## 4. Explicit owner approval and builder operations

The following operations require an explicit, recorded owner decision unless a narrowly scoped standing lease already authorizes the exact operation:
- repository create, write, push, merge, delete, branch protection changes;
- deployment, release, production configuration or secret changes;
- local filesystem writes, shell execution, credential access;
- external provider invocation carrying private context;
- publication or sharing of private memories or documents;
- key creation, rotation, export, or revocation.

A lease MUST bind principal, resource, operation, scope, purpose, expiry, revocation state, and policy version. Broad roles such as Superadmin are not a substitute for operation-level capabilities. A spoken command can express intent, but cannot itself satisfy authentication or owner approval.

## 5. Voice and credential handling

Voice is an accessibility and command-input surface, not an identity provider.
- Never ask users to speak passwords, recovery codes, API keys, bearer tokens, or private keys.
- Never grant a role because a user says “login as Developer” or “I am Superadmin”.
- The voice agent may open or describe the protected sign-in surface.
- The configured OIDC/identity provider performs authentication and MFA.
- The resulting verified principal is bound server-side to the session; client-supplied identity fields are ignored.
- Voice commands that request privileged actions produce a confirmation step showing the exact resource, action, scope, and consequence.

The active Node bridge and the AI gateway now both verify the same HMAC-signed owner-session proof and exact capability claims. The gateway also exposes explicit platform connect, disconnect, and send routes, each with a separate capability; configured external platforms remain idle at startup. Agent implementations are instantiated inside the gateway process. This is session authorization, not proof that a user owns a GitHub account; GitHub still evaluates repository permissions at its own boundary. A production session issuer that binds Keycloak/OIDC authentication and GateOne approval into these proofs is NOT CONFIGURED yet, so production owner sessions cannot be issued end-to-end by this repository. The bridge no longer treats random bearer tokens as MFA or stores arbitrary client-supplied Keycloak session payloads.

## 6. Three isolated memory and evidence domains

| Domain | Purpose | Default access | Sharing |
|---|---|---|---|
| Owner-private vault | Personal diary, memories, files, project context, Knowledge Seal | Owner only | Explicit owner release only |
| Living Room | Deliberately shared family/team content | Named principals with scoped grants | Explicit, revocable sharing |
| Machine / SCAR | Append-only operational evidence, policy decisions, provenance | Evidence readers with audit.read | Export only through explicit authorization |

The Knowledge Seal always returns to the owner-private vault. It is never automatically copied into the Living Room. SCAR stores metadata, decision provenance, hashes, and references; it MUST NOT store private payloads, credentials, access tokens, API keys, cryptographic secrets, or raw prompts unless a separate explicit evidence policy authorizes a narrowly defined redacted excerpt.

Every denial, quarantine, provider failure, policy failure, lease expiry, recovery, and incident produces an owner-visible, recoverable result. A failure to persist evidence is itself a visible failure; it MUST NOT be converted into success or silently discarded.

## 7. Audit record and integrity contract

Each audit event has a controlled event code and human-readable label, plus:
- event ID and sequence;
- UTC timestamp and clock source;
- actor/principal reference and session reference;
- action, resource reference, purpose and policy version;
- decision/result and stable reason code;
- previous-record hash and current-record hash;
- signer/key reference when a segment is signed;
- recovery/incident reference when applicable.

Hash chaining detects edits, deletion, insertion, and reordering within the retained chain. It does not by itself prove who created the records, prevent truncation of the entire file, or protect against a compromised device owner/root process. Stronger assurance requires signed checkpoints/segments, protected key custody, external or independently controlled checkpoint anchoring, and verifier tooling. Secure Enclave signing is platform- and key-type-dependent; do not claim it is available for arbitrary algorithms.

The active Docker entry point, node-bridge/server.js, now routes owner-session decisions, network decisions, and alert broadcasts through the existing SCAR logger. The legacy server_9899.js path was also switched from a truncated unchained digest to the same logger, but it is not the Docker Compose entry point. The logger uses full SHA-256 record hashes and fsyncs each append. This is a single-process append contract; multi-process writers require a transactional ledger service or OS-level interprocess lock before production.

## 8. Deployment and runtime configuration rules

- Never commit .env files or real API keys. .env.example contains names and non-secret examples only.
- Use Docker Compose service DNS names for container-to-container traffic; localhost inside a container refers to that container, not a sibling service.
- Use Compose mapping syntax consistently; do not mix list-form KEY=value with YAML mapping entries.
- Do not enable unrestricted shell execution through a generic environment flag. Shell access requires an authenticated principal, an explicit allowlisted command capability, bounded arguments/time/output, and a SCAR receipt before execution.
- Bind administrative endpoints to a protected interface and require authenticated authorization. Loopback binding alone is not authentication.
- TLS/WSS, origin validation, authentication, authorization, rate limiting, and audit are separate controls; none substitutes for another.
- Voice, metrics, health, and dashboard routes must not leak credentials, prompts, private memories, or audit content.

## 9. User-owned digital memory and legacy policy

Personal memories, journals, conversations, stories, media metadata, and generated summaries are user-controlled assets. Retention, deletion, export, family access, and public release are owner decisions. Private-by-default is mandatory. A public release is treated as publicly accessible and potentially copyable after publication. Legacy transfer is governed by the owner's explicit instructions and applicable law.

Git branches can represent workflow or visibility projections, but branch names are not access controls. Enforce privacy through encryption, object-level authorization, key custody, and export policy. Git hosting is an optional provider, not the owner of the archive.

## 10. Current implementation evidence and gates

| Area | Current state |
|---|---|
| Voice password prompt removed | Code changed; CI verification pending |\n| Voice input | Structured text commands only; microphone capture / speech-to-text NOT_IMPLEMENTED |\n| Voice output | pyttsx3 TTS dependency and eSpeak engine added; gateway image build PASS |\n| Gateway startup | Automatic example provider prompt and demo wizard removed |
| Spoken username/role login | No longer grants or claims authentication; code changed |
| Bridge audit chain | Connected to existing SCAR logger; CI verification pending |
| Docker bridge HTTP routes | PASS — Node 24 tests cover missing proof, invalid signature, missing capability, route scope, sanitized alerts and durable hash-chain receipts |\n| Docker bridge session issuer | NOT CONFIGURED; verifier exists, but no production issuer bound to GateOne / OIDC yet |\n| Gateway authorization | PASS — Python CI tests re-verify owner ID, proof signature, expiry and route capability |\n| Platform lifecycle | Explicit platform.connect / platform.disconnect / platform.send routes; no auto-connect at startup |\n| Agent containers | Dummy one-shot agent containers removed; active agents run in gateway process |\n| Legacy bridge shell/OAuth/file transfer | Unused shell execution, client-token exchange, unguarded file transfer and Plaid proxy code removed |\n| Docker bridge WebSocket alerts | PASS — signed alerts.read handshake; alerts.broadcast capability separately required |\n| Docker build wiring | PASS — Compose contract validation and active gateway / bridge image builds completed in GitHub Actions |\n| Direct subprocess execution | Disabled until task-bound GateOne/DevAssist execution adapter exists |
| MFA | Disabled until a real identity-provider challenge adapter exists |
| Keycloak session persistence | Disabled in the bridge until a verified session adapter exists |
| Legacy bridge memory partitioning | Owner-private / Living Room keys are identity-scoped; in-memory storage remains non-durable and the legacy bridge is not the Compose entry point |
| Builder identity registry | Existing identity core is a building block; end-to-end OIDC/GitHub/resource authorization binding remains incomplete |
| Secure Enclave signing | NOT_RUN / platform-specific validation required |
| Production deployment | NOT AUTHORIZED / NOT RUN |

No row marked changed is a claim of passing tests or production readiness. Release requires CI evidence, live adapter verification, negative authorization tests, persistence/recovery tests, independent review, and explicit owner approval.

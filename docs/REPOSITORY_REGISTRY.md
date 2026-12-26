# Repository Registry and Operational Dashboard

## What this adds

- A source-stamped repository inventory from the connected GitHub listings for the AppelJr account and Sovereignty-0ne organization.
- Current-owner classification based only on the returned GitHub owner login.
- A repository registry schema and a read-only local dashboard at `/repository-registry.html`.
- A loopback dashboard endpoint at `/registry/api/catalog`; the endpoint serves the captured catalog and does not invoke repository code.
- Search and filters for ownership/category, capability declarations, integration state, and same-name repository candidates.
- A security regression test for the registry endpoint and its static-asset boundary.

## Evidence boundaries

The captured listing returned 70 AppelJr-account repositories and 54 Sovereignty-0ne organization repositories at capture time. The catalog is a snapshot, not a live GitHub query. The connected GitHub tool is not exposed to the dashboard process; remote refresh is therefore `NOT_CONNECTED`, not simulated.

The listing response did not provide fork/parent/source metadata, license data, dependencies, or local checkout state. These fields remain `UNKNOWN`, `NOT_INSPECTED`, `NOT_MAPPED`, or `NOT_OBSERVED`. Current owner scope is not proof of original authorship or non-fork status. A repository name collision across owners is shown as a candidate relationship only, never asserted as a fork.

Existing role and description declarations are reused from `integration/repository-registry.json`. Entries without a matching declaration remain `UNCLASSIFIED`; the dashboard does not infer capabilities from repository names.

## Runtime and security

The page is plain HTML/CSS/JavaScript; no React or new package dependency is introduced. It renders untrusted repository strings using DOM node creation and `textContent`, not HTML string interpolation or `innerHTML`. The page has a restrictive Content Security Policy and loads one same-origin external script. The backing catalog is not directly served as a static file; it is exposed through a fixed read-only route with `Cache-Control: no-store`.

The dashboard is a derived projection. It cannot authorize integration, execute code, clone repositories, alter branches, or grant capabilities. The server remains loopback-bound under the existing dashboard host policy.

## Verification status

The PR adds a Node test for the registry API and static exposure boundary. Test execution must be reported separately from source review; this branch has not been device-tested and does not establish a live GitHub refresh or local checkout scan.

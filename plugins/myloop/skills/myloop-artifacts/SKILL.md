---
name: myloop-artifacts
description: Create, validate, digest, seal, and reference immutable MyLoop artifacts and structured RunOutcome envelopes. Use for any MyLoop role that exchanges official workflow data.
---

# MyLoop artifacts

1. Use the schema and exact artifact type named by the Context Envelope.
2. Keep metadata separate from content. Use `content_digest` consistently.
3. Validate before sealing with `myloop artifact validate`.
4. Seal with `myloop artifact seal`; never overwrite a different value at the
   same artifact ID and version.
5. Reference exact target digests in reports, assignments, manifests, findings,
   and gates.
6. Store approval and GateEvaluation as new artifacts rather than mutating the
   target.
7. Return `run_status`, target digest, output artifact IDs, blocking reason,
   denied capability, and recommendation in every RunOutcome.

Never store or forward private chain-of-thought, whole transcripts, scratchpads,
credentials, or unredacted private test seeds as shared artifacts.

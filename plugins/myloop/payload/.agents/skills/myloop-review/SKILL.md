---
name: myloop-review
description: Independently review a frozen MyLoop DesignArtifact against frozen ReviewCriteria and emit evidence-based findings without prescribing implementation. Use only for an isolated Reviewer Run.
---

# MyLoop review

Read only the staged TaskBaseline, exact DesignArtifact digest,
ReviewCriteria, policy, and fixed references in the Context Envelope.

1. Cover every mandatory criterion and record its ID.
2. For each finding, include authority refs, exact target digest and locations,
   evidence, demonstrated violation, impact, outcome-only correction condition,
   scope delta, severity, confidence, and blocking recommendation.
3. Convert observations without frozen authority to exploratory or optional
   findings. Convert new behavior proposals to a ChangeRequest.
4. Return ReviewReport and structured RunOutcome, then seal the report.

Do not read peer data, Designer transcript, product code write paths, or future
role information. Do not create requirements, patches, library choices, code
snippets, or preferred replacement designs. Recommendation is not a Gate.

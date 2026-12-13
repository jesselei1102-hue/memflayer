---
id: skill-single-model-parameters
status: proposed
source_runs:
  - run-1
  - run-2
memory_ids:
  - mem-001
---

# Single-model parameters audit

1. Extract the parameter values the profile needs from the current model.
2. Judge each observed value against that check's threshold.
3. Deliver YAML with observed, threshold, and evidence_chunks.

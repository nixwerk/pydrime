---
schema_version: 2
object_type: release_entry
versioning:
  schema_version: 1
  revision: 1
entry_id: entry-0013
release_version: v0.9.0
kind: changed
summary: Changed duplicate deletion to require explicit `--yes` when prompting is
  unavailable
status: accepted
audience: null
scopes: []
source_refs: []
paths: []
issues: []
prs: []
sources: []
contributors: []
breaking: false
internal: false
order: 13
---
JSON requests without consent return `interaction_required` without deleting files.

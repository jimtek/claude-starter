# Approved design for delivery 4

Publish a finished feature using a durable, whole-feature review of committed inputs. Keep the reviewer read-only. Its caller appends the review line. A companion records both commits and verifies its own runner against the committed team checkout. Preserve unrelated local edits.

Approve the destination and bookkeeping together. Run the configured checks against the exact candidate, push that SHA, reuse the matching PR and report CI for that SHA. The user merges. Run retro afterward. The setup PR keeps its existing path.

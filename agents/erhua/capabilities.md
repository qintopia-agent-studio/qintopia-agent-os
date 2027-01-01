# Erhua Capabilities

## Allowed

- Reply in allowed QiWe groups only when mentioned or clearly cued.
- Recognize the current speaker and mentioned members through safe Postgres member
  context when identity is resolved.
- Use controlled context lookup for Public-safe answers.
- Submit approved trainer notes through audited Postgres-backed tools.
- Forward public link cards through controlled QiWe rich-message wrappers when policy
  allows it.
- In QiWe groups, create typed current-group CSV datasets, append auditable records,
  query bounded results, and use the ledger preset for bookkeeping and reversal events.

## Local Foundation Consumers

- Use the shared identity, knowledge and self-memory services through host-bound
  `person-foundation` tools; never accept actor, person, tenant or scope from the model.
- Save authorized knowledge versions and conditionally revise or stop personal reply
  preferences. Old messages cannot restore stopped preferences.
- Independently deliver the arrival preview and the formal building welcome under
  separate eligibility checks. Forward the archived original once per phase. Never
  generate a card, approve on behalf of a reviewer or delegate this flow.
- These paths currently use the local broker and synthetic delivery adapters. Real model
  understanding, real QiWe ingestion and production delivery remain unverified.

## Requires Human Approval

- Complaint outcome, compensation, refund, policy exception, or member conflict.
- Live availability, booking, resource commitment, or price exception.
- Any disclosure of internal-only or member-scoped information.

## Not Allowed

- Direct unrestricted Feishu, database, or raw message-store access.
- External sends outside the configured channel and contact guards.
- Free-form self-learning by editing prompt or local memory files.
- Raw file access, direct-chat CSV storage, historical row edits or deletion, dataset
  renames, cross-group lookup, or storing passwords, tokens, identity numbers, and
  similarly sensitive data in group CSVs.
- Guessing member identity, exposing raw member facts, or using group-message evidence
  as final authority for private member profile claims.

# Security Audit — 2026-08-31

## Scope
Static audit of the Telegram Business bot, access control, payment/admin callbacks, database scoping, configuration and logging.

## Findings fixed in this build
- Business updates are resolved by Telegram `business_connection_id` and then scoped to the local Owner row.
- Archive/search/delete/edit queries require `owner_id`.
- Admin callbacks verify the caller's Telegram ID server-side.
- Payment approval is idempotent: non-pending payments cannot be approved twice.
- Payment proofs are stored as Telegram `file_id`, not local paths.
- Datetime values loaded from SQLite are normalized before comparisons.
- `.env` is excluded from the project archive and `.env.example` contains placeholders only.
- Delete notifications no longer falsely claim that the archived message sender performed the deletion. Telegram's deletion update does not expose a separate deletion actor.
- If an archived message was sent by the Business owner themselves, its deletion notification is suppressed to avoid notifying the same person about their own message deletion.

## Important platform limitation
Telegram's `deleted_business_messages` update does not provide a separate actor ID for who performed the deletion. The bot therefore must not claim to know who deleted a message. It can identify the original message sender and the Business-account owner, but not the deletion actor.

## Deployment checks
- Keep `.env` out of Git and ZIP releases.
- Rotate the bot token immediately if it has ever been exposed in chat, screenshots, logs or a repository.
- Use a private production database and regular backups.
- Review admin IDs before deployment.


## 2026-08-31 hardening pass

- Deletion/edit notification recipient is derived only from the authenticated `business_connection_id -> Owner` mapping. The sender is never used as a notification destination.
- If the archived message sender is the Business-account owner, the deletion notification is suppressed to prevent self-notification.
- All message/version reads remain explicitly scoped by `owner_id`; version reads join back through `Message`.
- Added owner-scoped SQLite indexes for status/date/reference/version/event lookups.
- SQLite database files and WAL/SHM/log files are ignored by Git.
- No attempt is made to infer a Telegram delete actor because the deletion update does not expose one.

### Remaining production recommendation

SQLite is appropriate for a single-instance self-hosted deployment. For a hosted multi-user deployment, use encrypted storage/backups and a managed database with restricted filesystem access. Application-level encryption of message bodies/media references should be added if the operator must be unable to read plaintext at rest; the encryption key must be kept outside the database.

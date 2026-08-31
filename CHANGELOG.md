# Changelog

## 2026-08-31

### Fixed
- Prevented self-notifications when the archived message was sent by the Business owner.
- Changed deletion notification wording to avoid falsely attributing the deletion to the original sender.
- Normalized SQLite datetimes in admin active-access filtering.
- Removed the duplicate legacy `ADMIN_TELEGRAM_ID` example setting.
- Updated stale media extractor tests to match the current `(type, note, file_id)` contract.
- Added a production security audit document.

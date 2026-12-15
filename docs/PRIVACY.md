# Local data inventory and retention (V1.1)

This is a single-instance local application. The following controls are application-level retention and deletion, not forensic erasure, a compliance certification or a production privacy audit. External model providers may retain submitted prompts or evidence according to their own policies.

| Store | Default capture | Retention / deletion |
|---|---|---|
| Adaptive events (`wiki_data/knowledge.sqlite3`) | Numeric and allowlisted strategy trace, no original query | New telemetry managed for 30 days; pruned at API startup and on telemetry writes. Existing rows are not silently removed. Explicit offline purge for old rows. |
| Conversation sessions/messages (`conversations.sqlite3`) | Original questions, answers, source and trace data when a session is used | User deletes their own session through the existing API/UI. Administrator can purge sessions by last activity. No automatic deletion of user content. |
| Feedback, feedback reviews, curated knowledge (`wiki_data/knowledge.sqlite3`) | User-submitted feedback and review history. Automatic raw gap feedback is disabled by default. | Explicit administrator purge by last update; selected feedback and its reviews and curated records are deleted together. This can remove approved knowledge from retrieval; review dry-run counts first. |
| Evaluation datasets (`wiki_data/knowledge.sqlite3`) | Questions and labels explicitly saved by users | Explicit offline purge by creation date. |
| Audit logs (`auth.sqlite3`) | Account/operation identifiers and detail fields, not request body | Explicit offline purge by creation date. Preserve records needed for investigation before removal. Authentication users, grants, tokens and login throttling records are not included in purge. |
| Terminal background tasks (`tasks.sqlite3`) | Payload, result and errors can include user content | Explicit offline purge by completion date. Running and queued jobs excluded. Deletion also removes their idempotency history. |
| Temporary attachments (`chat_tmp/ukp-chat-*`) | Uploaded content while parsing | TemporaryDirectory cleanup; explicit offline purge for crash leftovers in this data directory only. Old OS-wide temporary folders cannot be safely attributed to a specific installation. |
| Backups (`backups/`) | Copies of original data, including historical data | Inventory counts backup directories only. Manage and remove backups separately after verifying retention requirements; an online/offline purge does not change backup archives. |

Configuration (process environment):

- `UKP_RETRIEVAL_LOG_RAW_QUERY=false` (default). Set `true` only if operators explicitly accept raw query recording.
- `UKP_RETRIEVAL_LOG_RETENTION_DAYS=30` (1–3650). Applies only to telemetry created by the new code. Pre-upgrade entries must be reviewed and purged explicitly.
- `UKP_AUTO_GAP_FEEDBACK=false` (default). Set `true` to restore automatic storage of no-evidence questions as feedback.

No idle background timer is started for pruning telemetry: cleanup occurs at startup and on a new telemetry write. For installations with long idle periods, schedule an offline purge during a maintenance window if a strict retention deadline is required. Other data categories intentionally have no automatic expiry in this version.

## Administrator procedure

Stop all UKP services and other data writers. Set `UKP_DATA_DIR` to the intended data directory if it differs from the repository directory. Do not run this command against an unreviewed data directory. Every invocation verifies an enabled local administrator's password; it never accepts the password as a command-line parameter.

```powershell
python scripts/privacy_admin.py inventory --username admin
python scripts/privacy_admin.py purge --scope adaptive-events --older-than-days 30 --dry-run
python scripts/privacy_admin.py purge --scope adaptive-events --older-than-days 30 --confirm
```

Use `--all` instead of `--older-than-days` only when all records in the selected category should be deleted. Without `--confirm` the purge is a preview. Inspect the data directory, scope and counts before executing. Each database purge is a single transaction; filesystem cleanup is per-directory and can be retried. Repeat operations are safe for already-removed records. The existing maintenance gate and default-port checks are safeguards, not a substitute for actually stopping all other writers (including custom-port instances and direct scripts).

SQLite secure-delete is enabled for explicit database purge, but WALs, disk snapshots, remote model providers and old backups may retain copies. The utility does not promise physical sanitization. No migration automatically deletes pre-existing records. Keep the backup directory separate, and follow the offline backup instructions if preserving an authorized recovery copy.

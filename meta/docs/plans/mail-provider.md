# Mail provider: Runbox vs Infomaniak kSuite

Status: **not started 2026-12-05**. The trial hasn't begun. Everything under Infomaniak is from their docs or a remote probe, not from using it.

## Why

- **Filters.** Runbox filters can only be edited in its web Manager. Filters as code is the main reason to look elsewhere. The repo's Mail filters TODO is blocked on this decision.
- **File storage for backups.** Runbox Files couldn't take the `mailtool backup` snapshots (see Crypto and file access). Solved separately: they now go to Cloudflare R2, so this no longer depends on the provider decision.
- **TLS hygiene.** Runbox has some legacy TLS, at its worst on FTP.

Runbox works fine for what's in use today: IMAP via mbsync, SMTP via aerc, and CalDAV/CardDAV.

## Current setup (Runbox)

- Two Runbox accounts, each synced by mbsync to `~/Mail/<account>` and read by aerc from the Maildir.
- `~/.config/isyncrc` and `~/.config/aerc/accounts.conf` are written by hand and unmanaged, because they contain the IMAP usernames. Passwords live in the Secret Service (`service=aerc account=<account>`).
- Calendars and contacts: CalDAV/CardDAV at `dav.runbox.com`. With 2FA on, every non-web service needs an app password.
- `mailtool` works on the Maildir, so it doesn't depend on the provider. Its DMARC timer files ingested reports to Trash, which leaves the sqlite DB as their only copy once Trash is emptied.

## Comparison

| | Runbox | Infomaniak kSuite |
|---|---|---|
| Jurisdiction | Norway | Switzerland |
| IMAP / SMTP | `mail.runbox.com` 993 / 465 / 587 | `mail.infomaniak.com` 993 / 465 |
| TLS on mail | TLS 1.2 only (no 1.3); ECDHE + AES-GCM | TLS 1.3 and 1.2 (ECDHE) |
| Filters | Web Manager only. No ManageSieve, no API | Sieve: the web app's advanced mode takes a script and can import `.sieve` files. No ManageSieve on `mail.infomaniak.com:4190`. API: to verify |
| Calendar / contacts | CalDAV / CardDAV at `dav.runbox.com` | Has calendar and contacts; DAV endpoints to verify |
| File storage | Runbox Files over FTPS only; no WebDAV | kDrive: native rclone backend (`kdrive`, rclone ≥ 1.76; v1.76.0 installed), or WebDAV (not on kSuite Free or Standard) |
| Price | (fill in current plan) | Seen 2026-12-05, verify: kSuite Pro Standard CHF 7.33/user/month (3.67 the first year), Enterprise CHF 13.83. A mail-only Mail Service at CHF 2.29/address/month, but possibly with a 5-address minimum |

## Crypto and file access

TLS probes from this machine on 2026-12-05, with `openssl s_client` (OpenSSL 4.1):

| Endpoint | TLS 1.3 | TLS 1.2 |
|---|---|---|
| `mail.runbox.com:993` (IMAPS) | refused | ECDHE-RSA-AES128-GCM-SHA256 |
| `mail.runbox.com:465` (SMTPS) | refused | ECDHE-RSA-AES256-GCM-SHA384 |
| `mail.runbox.com:587` (STARTTLS) | n/a | ECDHE-RSA-AES256-GCM-SHA384 |
| `dav.runbox.com:443` | refused | ECDHE-RSA-AES128-GCM-SHA256 |
| `ftp.runbox.com:21` (explicit FTPS) | refused | **no ECDHE.** Only plain RSA key exchange (AES-GCM), or DHE with a group OpenSSL rejects as `dh key too small` |
| `mail.infomaniak.com:993` / `:465` | TLS_AES_256_GCM_SHA384 | ECDHE-RSA-AES256-GCM-SHA384 |
| `connect.kdrive.infomaniak.com:443` | TLS_AES_128_GCM_SHA256 | ECDHE-RSA-AES128-GCM-SHA256 |
| `api.infomaniak.com:443` | TLS_AES_256_GCM_SHA384 | ECDHE-RSA-AES128-GCM-SHA256 |

Runbox's mail and DAV are dated (no TLS 1.3) but sound: ECDHE, AES-GCM, and the certificate verifies. Runbox FTP is the real problem:

- **rclone can't connect.** Go's TLS has no DHE, and Go 1.27 removed `GODEBUG=tlsrsakex=1`, the last switch for plain RSA key exchange. rclone 1.76 fails with `tls: handshake failure`, and setting the old GODEBUG makes it abort at startup.
- **OpenSSL clients can.** curl and lftp connect if forced to `AES256-GCM-SHA384`. That's RSA key exchange without forward secrecy: if Runbox's private key ever leaks, recorded sessions, including the login, can be decrypted. Runbox Files authenticates with the main account credential (or an app password), so that's what would be exposed.
- **No WebDAV.** A Runbox staff member said on their forum that Files is FTPS-only and that WebDAV isn't planned, and the DAVx⁵ compatibility page agrees. `dav.runbox.com` serves only calendars and contacts; files uploaded there don't show up in Files.

That ruled out Runbox Files for `mailtool backup`. The backups went to Cloudflare R2 instead (free tier, modern TLS, rclone's S3 backend), which works whichever mail provider wins. kDrive would also work with the installed rclone (native backend).

## Trial checklist

Do it on a spare domain or alias, not the main domain's MX.

- [ ] **Filters as code:** can the Sieve script be edited and round-tripped from here (API, export/import), or only through the web app? Check whether the admin API covers mail filters; the credentials plan assumes an Infomaniak API token for this.
- [ ] **mbsync and aerc:** sync a test account. Check folder names (Trash/Sent/Junk mapping for `mailtool`'s `SKIP_FOLDERS`), UIDVALIDITY stability, and IDLE.
- [ ] **App passwords:** per-service or global with 2FA; scope for IMAP vs kDrive.
- [ ] **Custom domain:** SPF include and DKIM selectors, and DMARC alignment in `mailtool dmarc report` after a week of trial mail.
- [ ] **CalDAV / CardDAV:** endpoints and whether DAVx⁵ and the desktop clients work.
- [ ] **kDrive:** which plan includes it (and WebDAV, if rclone's native backend isn't enough); `rclone sync` a `mailtool backup` directory to it.
- [ ] **Price:** for two mailboxes on the plan that has Sieve and kDrive.

## If migrating

- **DMARC:** add Infomaniak to SPF and publish its DKIM keys before the MX cutover. Hold the `p=quarantine` change (TODO, DMARC policy) until reports show Infomaniak aligned.
- **History:** copy it IMAP to IMAP (or let mbsync push the existing Maildir to the new server), then cut over MX.
- **Config:** update `isyncrc` and `accounts.conf` by hand, or do it as part of templating them (TODO, Mail credentials).
- **Filters:** export the Runbox filters and rewrite them as Sieve. Drop the imapfilter / `mailtool filter` options.

## Sources

- Runbox Files help (FTPS settings): https://help.runbox.com/files/
- Runbox staff on WebDAV for Files: https://community.runbox.com/t/webdav-sync-failed-with-joplin/1219
- DAVx⁵ on Runbox: https://davx5.com/tested-with/runbox
- Runbox CalDAV: https://help.runbox.com/using-a-calendar-client-with-caldav/
- Infomaniak mail characteristics: https://www.infomaniak.com/en/ksuite/service-mail/characteristics
- Infomaniak suites: https://www.infomaniak.com/en/support/faq/2497/understanding-the-different-infomaniak-suites-ksuite-my-ksuite
- kDrive over WebDAV on Linux: https://www.infomaniak.com/en/support/faq/2894/sync-kdrive-via-webdav-on-linux
- rclone kDrive backend: https://rclone.org/kdrive/
- Cloudflare R2 pricing: https://developers.cloudflare.com/r2/pricing
- Go 1.27 GODEBUG removals: https://go.dev/doc/godebug#go-127

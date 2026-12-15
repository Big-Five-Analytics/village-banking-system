# VillageCycle backend

Django + Django REST Framework backend for VillageCycle, the savings-group platform described in the
VillageCycle SRS and System Design Document (SDD). This release covers the SDD phases up to and including
the end-of-cycle share-out, plus group chat and notifications. VillageCycle **records** money that moves outside the platform (mobile money,
bank, cash). It never holds or moves funds.

## Run it

Requires Python 3.12+.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
$env:VC_DEBUG = "true"
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py runserver
```

- Health check: `GET http://127.0.0.1:8000/health/`
- API root: `http://127.0.0.1:8000/api/v1/`
- With `VC_DEBUG=true`, SMS codes are written to the console log instead of being sent.
- `runserver` runs on Daphne (ASGI), so WebSockets work in development too.

For sample data in development: `python manage.py seed_demo` (refuses to run unless `VC_DEBUG=true`).

Run the tests:

```powershell
.venv\Scripts\python -m pytest
```

### Configuration

Everything is set through `VC_*` environment variables (see `config/settings.py`).

| Variable | Default | Purpose |
|---|---|---|
| `VC_DEBUG` | `false` | Development mode. Never set it in production. |
| `VC_SECRET_KEY` | required in production | Django secret key |
| `VC_DATABASE_URL` | `sqlite:///db.sqlite3` | e.g. `postgres://user:pass@host:5432/villagecycle` (PostgreSQL in production) |
| `VC_ALLOWED_HOSTS`, `VC_CSRF_TRUSTED_ORIGINS` | localhost | Comma-separated |
| `VC_SMS_BACKEND` | `console` | `console` or `memory` (tests). A real SMS gateway adapter is still to be written. |
| `VC_REQUIRE_VERIFIED_PHONE` | `true` | Groups can be created or joined only with a verified phone |
| `VC_PRIVATE_MEDIA_ROOT` | `private_media/` | Payment evidence. Never served publicly. |
| `VC_BEHIND_TLS_PROXY` | `false` | Trust `X-Forwarded-Proto` from the load balancer |
| `VC_HSTS_SECONDS`, `VC_SSL_REDIRECT` | 30 days / on (production) | HTTPS enforcement |
| `VC_REDIS_URL` | unset | e.g. `redis://localhost:6379/0`. Required in production once more than one server process runs, so live events reach every socket. Unset means an in-memory layer (single process only). |

## Layout

A modular monolith (SDD 4.1). Each app owns its models and services. Views stay thin, and all business rules
are in `services.py`.

| App | Responsibility |
|---|---|
| `common` | UUID base models, append-only records, money arithmetic, error contract, request IDs, idempotency keys |
| `audit` | Append-only audit log, written in the same transaction as the change it records |
| `accounts` | Phone-number accounts, SMS one-time codes, password reset, "log out everywhere" |
| `compliance` | Versioned Terms and Privacy Notice, acceptance records, and the gate that blocks API use until the current versions are accepted |
| `groups` | Groups, roles and permissions, invitation codes, membership requests |
| `cycles` | Versioned group rules, savings cycles and periods, declarations, contribution obligations |
| `ledger` | Double-entry journal, chart of accounts, trial balance, expenses |
| `payments` | Payment submission with evidence, verification and allocation, rejection, reversal |
| `loans` | Lending capacity, applications and approvals, disbursement, interest, repayment |
| `shareouts` | Share-out calculation, committee approval, payouts, cycle completion |
| `chat` | One private conversation per group, announcements, reporting and moderation |
| `notifications` | In-app notifications from committed events, optional SMS, preferences, scheduled reminders |

## API overview (`/api/v1/`)

Errors always have the same shape:
`{"error": {"code", "message", "request_id", "details"}}`.
Amounts are always strings (`"2150.00"`). Financial writes accept an `Idempotency-Key` header: a retried
request returns the original response instead of creating a second record. Authentication uses an HttpOnly
session cookie plus CSRF. A browser client calls `GET auth/csrf/` first and sends `X-CSRFToken` on writes.

| Area | Endpoints |
|---|---|
| Auth | `auth/csrf/`, `auth/register/`, `auth/login/`, `auth/logout/`, `auth/logout-everywhere/`, `auth/phone/send-code/`, `auth/phone/verify/`, `auth/password-reset/request/`, `auth/password-reset/confirm/`, `users/me/` |
| Legal | `legal/current/`, `legal/accept/` |
| Groups | `groups/`, `groups/{g}/`, `…/members/`, `…/members/{m}/roles/[{role}/]`, `…/members/{m}/remove/`, `…/leave/` |
| Joining | `groups/{g}/invitations/`, `…/invitations/{i}/revoke/`, `invitations/validate/`, `groups/{g}/membership-requests/[submit/ \| {r}/approve/ \| {r}/reject/]`, `membership-requests/mine/`, `membership-requests/{r}/withdraw/` |
| Rules | `groups/{g}/rules/`, `…/rules/defaults/`, `…/rules/{v}/`, `…/rules/{v}/publish/` |
| Cycles | `groups/{g}/cycles/`, `…/cycles/{c}/`, `…/accept-rules/`, `…/activate/`, `…/start-closing/`, `…/complete/`, `…/obligations/`, `…/my-summary/`, `…/periods/{p}/declaration/`, `…/periods/{p}/declarations/`, `…/periods/{p}/close/` |
| Payments | `groups/{g}/cycles/{c}/payments/`, `groups/{g}/payments/{id}/verify/ \| reject/ \| reverse/ \| evidence/` |
| Loans | `…/cycles/{c}/lending-capacity/`, `…/cycles/{c}/loan-applications/`, `…/cycles/{c}/loans/`, `groups/{g}/loan-applications/{a}/approve/ \| reject/ \| withdraw/`, `groups/{g}/loans/{l}/[disburse/ \| cancel/]` |
| Share-out | `…/cycles/{c}/shareout/`, `…/cycles/{c}/shareout/prepare/`, `groups/{g}/shareouts/{b}/approve/`, `groups/{g}/shareout-statements/{s}/payout/ \| confirm/` |
| Ledger | `groups/{g}/ledger/trial-balance/`, `…/ledger/journal/`, `…/cycles/{c}/expenses/`, `groups/{g}/audit/` |
| Chat | `groups/{g}/chat/messages/` (`?before=` / `?after=` / `?limit=`), `…/chat/announcements/`, `…/chat/read/`, `…/chat/messages/{m}/report/ \| hide/ \| restore/`, `…/chat/reports/`, `…/chat/reports/{r}/dismiss/` |
| Notifications | `notifications/` (`?unread=true`, `?group=`), `notifications/unread-count/`, `notifications/read/`, `notifications/preferences/` |

A group id in a URL is only a selector. Every group endpoint looks up the caller's own active membership,
and if there is none it answers 404, so other groups cannot be probed.

## Chat and notifications

**WebSockets** (same session cookie; the browser's `Origin` must be an allowed host):

| Socket | Client sends | Server sends |
|---|---|---|
| `/ws/groups/{g}/chat/` | `message.send`, `announcement.send` (`content`, `client_id`, `reply_to`), `read` (`message_id`), `ping` | `ready`, `message.created`, `message.hidden`, `message.restored`, `message.ack`, `error`, `access.revoked` |
| `/ws/notifications/` | `ping` | `unread_count`, `notification` |

Close codes: `4401` not signed in (or sessions revoked), `4403` not an active member of the group.

- **Access follows membership.** It is checked on connect and again on every message. Removing a member closes their open chat sockets at once. "Log out everywhere" and password reset close every socket the user has open.
- **No lost or doubled messages.** Messages are stored first and broadcast only after the transaction commits. A `client_id` makes a resend return the original message. A client that reconnects fetches `messages/?after=<last id seen>`. The REST endpoints also serve as the fallback when sockets are blocked.
- **Moderation.** Any member can report a message. Administrators, chairpersons and secretaries can hide or restore it, with a required reason that is kept in a moderation record and the audit log. Other members see a placeholder; moderators still see the original.
- **Notifications** are created in the same transaction as the event they describe (payment submitted or decided, loan decisions and payouts, interest charged, membership requests, share-out ready, approved and paid, announcements, reports). Pushing them live and sending SMS happen after commit, and a failed SMS is recorded without undoing anything.
- **Chat notifications never contain message text.** Unread chat is collapsed into one notification per group ("3 new messages in …").
- **Preferences.** Money, loan, membership and share-out notices are mandatory in the app; members can only add SMS for them. Chat notices can be turned off, and chat and moderation notices are never sent by SMS.
- **Reminders.** Run `python manage.py send_reminders` once a day (cron or a scheduled task). It sends contribution due-soon (3 days ahead) and overdue reminders, declaration-deadline reminders and loan-due reminders. Each is sent once per stage, so running it twice is harmless.

## How the money works

**Ledger.** Every money event posts one balanced journal entry. Posted entries are never edited or
deleted. Corrections are reversing entries, and the original stays visible. Balances such as a member's
savings, outstanding loan principal and recorded cash are always computed from journal lines. They are
never stored as editable totals.

| Code | Account | | Code | Account |
|---|---|---|---|---|
| 1000 | Cash and mobile money (recorded) | | 2100 | Share-out payable |
| 1100 | Loans to members | | 3000 | Group surplus |
| 1200 | Interest receivable | | 4000 | Interest income |
| 2000 | Member savings | | 5000 | Group expenses |

**Payments.** A member submits a payment with its provider reference and optional evidence (JPEG, PNG or
PDF, at most 5 MB, checked by content). It counts only once a treasurer verifies it. The treasurer splits
it into savings, loan principal and loan interest, and the parts must add up exactly to the payment.
Nobody can verify their own payment. A provider reference that is already live is refused as a duplicate.

**Lending capacity**, rechecked under a lock on the cycle at approval and again at payout:

```
ceiling   = verified savings × ceiling %
exposure  = (outstanding principal if relending is on, else principal paid out this cycle)
            + approved-but-unpaid loans [+ pending applications, if the group reserves for them]
cash room = recorded cash − protected reserve − approved-but-unpaid [− pending]
available = max(0, min(ceiling − exposure, cash room))
```

**Interest** is assessed when the treasurer closes a period. Each active loan is charged once per period,
from the period it was paid out in until its term ends. Flat interest uses the original principal;
reducing-balance interest uses the principal still owed.

**Share-out.**
1. Gross = savings + share of surplus, where surplus = interest income − expenses, split by savings if the
   group distributes interest.
2. Net payable = gross − interest still owed − principal still owed.
3. Any debt left over is carried forward, never written off.
4. The treasurer prepares the share-out, and a committee approves it (2 approvals by default). The person who
   prepared it cannot approve it.
5. If the ledger changed after preparation, approval is refused and the share-out must be recalculated.
6. Payouts are recorded, then confirmed by the member.

## Decisions taken where the specification is open

These are group rule settings, so each group (or the pilot) can change them without code changes. The
defaults are:

| SRS open decision | Default here |
|---|---|
| OD-01 savings policy | `variable` (`fixed` and `minimum` are available) |
| OD-03 lending ceiling | 100% of verified savings, no protected reserve |
| OD-04 relending repaid principal | off |
| OD-05 pending applications reserve capacity | off |
| OD-06 interest method | flat, 10% per period |
| OD-07 interest distribution | distributed by savings (`retain` available) |
| OD-09 offset debt at share-out | principal and interest both offset |
| OD-13/14 approvals | 1 for loans, 2 for share-out. Approvers are never the borrower or preparer. |

**Deviations from the SDD, deliberately:**
- Approved-but-unpaid loans are subtracted from cash as well as from the ceiling, because cash promised to
  one borrower cannot be lent to another.
- At share-out, interest owed is offset before principal (the usual repayment order). This changes only
  which residual is left when debt exceeds the share.
- Rotating (merry-go-round) cycles are rejected with `MODEL_NOT_SUPPORTED` until they are designed.

## Not built yet

- **Chat extras (SRS P1):** reactions, read receipts per message, search and attachments.
- **The assistant (chatbot):** planned SDD phases.
- **Subscriptions and plan entitlements:** basic vs paid.
- **Platform administration:** staff roles, MFA, support tickets, privileged access logging.
- **Web app screens for the rest of the API:** savings declarations, expenses, payment reversal, the
  ledger, the audit log and role assignment (`frontend/README.md` lists what the web app has).
- **A real SMS gateway adapter.**
- **Late-payment penalties** (OD-08) and **fees**.
- **Member exit during a cycle** (OD-12). Members with open loans cannot leave or be removed yet.
- **Carry-over between cycles:** carried-forward debt and retained surplus are not yet posted into the next cycle.

## Before real members use it

- The seeded Terms and Privacy Notice are **placeholders**. Publish versions reviewed by a Zambian legal
  adviser, then register as a data controller under the Data Protection Act 2021 (s.19) and set up the
  breach-notification procedure (s.49).
- The chart of accounts should be confirmed by an accountant (OD-22).
- Run the tests against PostgreSQL, not only SQLite, before release. Row locks (`select_for_update`) take
  effect only on PostgreSQL.

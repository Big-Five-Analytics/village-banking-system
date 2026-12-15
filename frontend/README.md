# VillageCycle web app

React + TypeScript progressive web app (PWA) for VillageCycle, built with Vite. It talks to the Django
backend in `../backend` and can be installed on a phone's home screen.

## Run it

Start the backend first (see `../backend/README.md`), on `http://127.0.0.1:8000`. Then:

```powershell
npm install
npm run dev
```

Open http://localhost:5173. In development, Vite forwards `/api` and `/ws` to the backend, so the browser
sees one site and the session cookie, CSRF token and WebSocket origin check all work as they will in
production. Set `VC_BACKEND_URL` to point at a backend somewhere else.

To try it with sample data, run `python manage.py seed_demo` in the backend (development only). It creates
the group "Tiyende Pamodzi" with four members: phones 0970000001 (Alice, administrator), 0970000002 (Bob,
treasurer), 0970000003 (Carol, member) and 0970000004 (Dan, chairperson). The shared demo password is
`DEMO_PASSWORD` in `backend/apps/groups/management/commands/seed_demo.py`.

| Command | What it does |
|---|---|
| `npm run dev` | Development server with hot reload |
| `npm test` | Unit tests (Vitest) |
| `npm run lint` | Lint (oxlint) |
| `npm run build` | Type-check and build to `dist/`, including the service worker |

## Screens

| Screen | |
|---|---|
| Sign in, create account, reset password | Accepting the Terms and Privacy Notice is part of sign-up. Updated documents must be accepted before the app can be used. |
| Verify phone | 6-digit SMS code; needed before creating or joining a group |
| My groups | Groups, roles, and the status of requests to join |
| Join with a code | Shows the group's rules in plain language before asking to join |
| Group home | Verified savings, loans owed, payments awaiting the treasurer, what is due. Joining the current cycle by accepting its rules. |
| Pay | Record a mobile money, bank or cash payment with an optional receipt; list of my payments and their status |
| Chat | Live group chat, announcements for the committee, reporting, and hide/restore for moderators |
| Members | Member list; invitation codes and approving requests for officers |
| Declare savings | Before each period's deadline: what I will save, borrow and repay. Sets what is owed when the group lets members choose their amount; can be changed until the deadline if the group allows. A prompt on the home page shows while one is due. |
| My loans | How much the group can lend, asking for a loan, withdrawing a request, loans and what is still owed |
| Share-out | A member's own statement (savings, share of earnings, loan deductions) and confirming the payout arrived |
| Manage (committee only) | Hub of the tasks each role may do, with counts of what is waiting |
| Check payments | Treasurer's queue: open the receipt, split the payment between savings periods, loan interest and loan repayment (suggested, must add up exactly), verify, or reject with a reason |
| Declarations (committee) | Each period's declarations with totals, who changed theirs, and who has not declared |
| Loans (committee) | Lending capacity and how it is worked out; approve (any amount) or decline requests; record payouts; cancel |
| Rules, cycle and periods | Edit and publish rule versions; create and start a cycle; close periods one by one, which charges interest; start closing the cycle |
| Share-out (committee) | Prepare or recalculate; approvals from other officers; every member's breakdown; record payouts; complete the cycle |
| Notifications | Live bell with unread count; list; mark as read |
| Settings | Light, dark or match the phone; in-app and SMS notification choices; sign out, sign out on every device |

## How it is built

- `src/api/client.ts`: every request. Sends the CSRF token on writes, turns the backend's error format into
  `ApiError` (with per-field messages), and sends an `Idempotency-Key` on payments so a retried tap cannot
  record the same money twice.
- `src/lib/money.ts`: amounts stay exact strings from the API to the screen. Where the app must add them
  (splitting a payment), it works in whole ngwee, never floating-point numbers.
- The committee's screens appear only for roles whose permissions allow them. That is a convenience: the
  backend checks every action itself.
- `src/lib/socket.ts`: WebSockets that reconnect with backoff after a dropped mobile connection, and
  stop when the server ends access (4401 signed out, 4403 no longer a member).
- Chat shows a message straight away and confirms it when the server stores it. Each message carries a
  per-device id, so a resend never duplicates it. After a reconnect the app fetches only what it missed. If
  WebSockets are blocked, sending falls back to ordinary requests.
- Data is fetched and cached with TanStack Query. When any request finds the session ended or new terms to
  accept, the app returns to sign-in or the terms page. Signing in or out clears the previous person's
  cached data.
- Light and dark themes come from one set of colour variables in `src/index.css`; dark only swaps their
  values. The choice is kept on the device (`src/lib/theme.ts`) and applied in `index.html` before the
  first paint, so a dark screen never flashes white.
- The service worker caches only the app shell. Balances, payments and chat always come from the server.

## Not built yet

- Reversing a verified payment, group expenses, the ledger, and the audit log. The backend supports these.
- Member roles: assigning treasurer, chairperson and the other roles from the app.
- Offline queueing of payments recorded without a connection.
- Translations (Bemba, Nyanja, Tonga, Lozi).
- Proper PNG app icons for older Android versions (an SVG icon is used now).

# SignCraft implementation plan

## Database
The nine specified tables, plus four the behaviour needs: `proof_audit_events` (immutable approvals),
`whatsapp_messages` (inbox and webhook dedupe), `notifications` (hot leads, revisions),
`background_tasks` (delayed review requests, with retries).

## API (`/api`)
| Area | Routes |
|---|---|
| auth | signup, login, logout, me |
| jobs | list, create, smart-paste, update, move, payments, artwork upload, invoice |
| bulk | parse-data, merge, vectorize |
| public proof | view, page image, approve, request changes |
| quotes | calculate, create, PDF, convert |
| rate card, customers/ledger, settings, billing, inbox | CRUD and reports |
| webhooks | WhatsApp (GET/POST), Razorpay tenant, Razorpay platform |
| sandbox | simulate WhatsApp message, pay a link, run due tasks (development only) |

## Workers
One polling thread claims due tasks with `FOR UPDATE SKIP LOCKED`; failures retry with backoff.

## Engines
Pricing; template merge (HarfBuzz shaping to outlines, auto-fit, layers, nesting); vectorizer; proofs; PDFs.

## Frontend
Six workspace views, login/signup, public proof page.

## Tests
Isolation, pricing, 25-name merge, approval audit, balance, webhooks; then a browser walkthrough.

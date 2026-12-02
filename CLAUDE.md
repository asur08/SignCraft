# MASTER SYSTEM & EXECUTION PROMPT FOR SIGNCRAFT 
## 1. ROLE, OBJECTIVE & ENGINEERING OPERATING PROTOCOL
You are a Staff Full-Stack Architect & Autonomous Engineering Agent. Your objective is to architect, build, test, and browser-verify a **multi-tenant B2B SaaS platform** designed specifically for Indian print, signage, trophy, UV-printing, and laser-cutting studios—starting with **Maria Creative Signs (MCS Kochi)** as Tenant #1, and built cleanly from Day 1 so additional paying print agencies can be onboarded seamlessly.

### Mandatory Antigravity Execution Rules (Do Not Skip):
1. **Plan Before Coding:** Before creating source files, initialize `AGENTS.md` at the repository root encoding our stack rules, multi-tenant isolation laws, and test verification commands. Output a complete **Implementation Plan Artifact** and **Task List Artifact** covering database schema, API routes, frontend views, background workers, and browser tests. Wait for approval if in review mode, then execute phase by phase.
2. **Multi-Tenant Isolation by Design:** Every single database table (except global system config) MUST include `tenant_id` (UUID, indexed, foreign-keyed to `tenants.id`). Never hardcode "MCS Kochi" into business logic—all branding, GSTIN, address, UPI ID, rate cards, and WhatsApp credentials must be dynamically loaded per tenant.
3. **Verification Loops:** Write pytest unit/integration tests for the backend pricing math, SVG/PDF bulk merge engine, and webhook handlers. After building the UI, use the **Antigravity Browser Agent** to start both servers, log in as the seeded MCS Kochi tenant, test creating an inquiry/quote, run a bulk template merge, approve a client proof link, move a job across the Kanban board, and verify the balance-due lock and UPI payment trigger.

---

## 2. TECH STACK & ARCHITECTURE
- **Backend:** Python 3.11+, Flask (Modular Blueprints), SQLAlchemy ORM, Alembic migrations, Celery/RQ or lightweight background thread worker for PDF/SVG rendering and WhatsApp dispatch.
- **Database & Storage:** PostgreSQL (Supabase-compatible schema) + S3-compatible object storage (with local `./storage/` fallback for dev) for client artwork, master templates, proof images, and print-ready PDFs.
- **Document & Vector Engine:** `PyMuPDF` (`fitz`), `svgwrite` / `lxml`, `CairoSVG` / `WeasyPrint`, `pandas` / `openpyxl` (for Excel/CSV parsing), and `Pillow` (for watermarked proof rendering).
- **Frontend:** React 18+ (Vite), TypeScript, Tailwind CSS, Lucide Icons, `@dnd-kit` (for smooth Kanban drag-and-drop), responsive desktop + mobile counter UI.
- **Integrations (Abstracted via Service Adapters with Mock Sandbox Mode for Local Dev):**
  - **Meta WhatsApp Cloud API** (Official Graph API v21+ for inbound webhooks, interactive buttons, template messages, and media attachments).
  - **Razorpay API** (Payment Links & UPI QR generation + webhook verification for advances and final balances; plus SaaS subscription billing for tenants).

---

## 3. CORE PRODUCT MODULES & DETAILED SPECIFICATIONS

Build the application around three tightly integrated operational modules that form a single end-to-end pipeline from WhatsApp inquiry to shop-floor delivery:

### MODULE A: AI WhatsApp Sales Receptionist & Instant Rate-Card Quoting Engine
**Goal:** Eliminate lost leads when shop staff are busy running machines by auto-qualifying inquiries, calculating accurate Indian print/signage math, and generating branded PDF estimates.

1. **Configurable Tenant Rate-Card Matrix (`rate_card_items`):**
   - Support 4 distinct pricing calculation modes used in Indian print/signage shops:
     - **Area-Based (`per_sqft`):** Width × Height (supporting conversions from `inches`, `feet`, `cm`, `mm` into `sq.ft.`), minimum chargeable sq.ft. rule (e.g., min 10 sq.ft.), material grade multiplier (e.g., Normal Flex ₹12/sqft, Star Flex ₹22/sqft, Backlit Flex ₹35/sqft, Vinyl + Sunboard ₹65/sqft), plus optional finishing add-ons (`eyelets`, `wooden_frame`, `lamination`, `pasting`).
     - **Slab / Tiered Unit (`tiered_unit`):** Used for trophies, mementos, mugs, and badges (e.g., `1–10 pcs: ₹350/pc`, `11–50 pcs: ₹290/pc`, `51+ pcs: ₹240/pc`) with size variants (`6-inch`, `8-inch`, `10-inch`).
     - **Sheet / Laser-Time (`sheet_laser`):** Acrylic/MDF thickness (`3mm`, `5mm`, `8mm`) + estimated laser cutting/engraving minutes.
     - **Fixed / Custom (`custom_quote`):** Complex items (e.g., 3D LED ACP Signboards requiring site measurement) that bypass instant pricing and trigger a `"Hot Custom Lead — Site Visit Required"` alert.
   - Automatic **GST Calculation** (`0%`, `5%`, `12%`, `18%` configurable per item) + optional design/setup fee.

2. **Conversational WhatsApp Intake State Machine (`whatsapp_sessions`):**
   - Webhook endpoint `POST /api/webhooks/whatsapp/<tenant_slug>` handling Meta verification (`GET`) and incoming messages (`POST`).
   - Support **English, Malayalam, and Manglish** natural inputs (via configurable LLM adapter using OpenAI/Gemini/OpenRouter API, with deterministic fallback menu).
   - **Intake Flow:**
     1. Greet customer with tenant's business name and quick category options (`1. Flex & Signage`, `2. Trophies & Mementos`, `3. UV Gifts & Printing`, `4. Laser Cutting / Custom`).
     2. Collect missing parameters sequentially (Dimensions/Size, Material/Indoor-Outdoor, Quantity, Delivery Deadline).
     3. Compute instant ballpark quote from the tenant's Rate Card, generate a clean **Branded Estimate PDF**, and send it back on WhatsApp alongside two interactive reply buttons: **`Confirm Order & Pay Advance`** or **`Talk to Designer`**.
     4. If customer clicks **Confirm Order**, generate a Razorpay 50% Advance Payment Link (or display tenant UPI QR) and automatically convert the session into a **Job Card** in Module C.

---

### MODULE B: Pre-Press Automation, Bulk Variable-Data Engine & 1-Click Proof Approval
**Goal:** Replace hours of manual CorelDRAW copy-pasting and eliminate costly spelling/reprint disputes.

1. **Browser-Based Bulk Personalization & Laser-Nesting Engine:**
   - **Inputs:**
     - One **Master Template** uploaded as an `.svg` or `.pdf` containing bracketed variable tags: `{{name}}`, `{{rank}}`, `{{category}}`, `{{date}}`, `{{serial}}`, `{{custom_1}}`, `{{custom_2}}`.
     - One **Data Source**: Upload `.xlsx` / `.csv` OR paste raw multi-line text directly from WhatsApp (with an AI parser that structures messy pasted lists into clean columns automatically).
   - **Automated Pre-Press Processing:**
     - **Smart Auto-Fit Typography:** Measure rendered text bounding box width against the placeholder container width; if a long name overflows, dynamically scale down font size (down to a configurable minimum pt) or wrap cleanly so text never bleeds over trophy borders.
     - **Font Outlining / Curve Conversion:** Convert all text nodes into vector paths/outlines (via font path extraction / Ghostscript / Inkscape CLI wrapper if available, or embedded subsetting) so CorelDRAW opens the exported file with zero missing-font errors.
     - **Laser Cut vs. Engrave Layer Separation:** Preserve or assign strict vector stroke standards (e.g., Pure RGB Red `#FF0000` at `0.001mm` hairline for laser cut lines; Pure Black `#000000` fill for engraving).
     - **Sheet Step-and-Repeat Nesting (Optional Toggle):** For small items (keychains, lapel pins, nameplates), pack individual pieces onto a user-defined laser bed/sheet size (e.g., `600mm × 400mm` or `24in × 16in`) with configurable `2mm` spacing gap to minimize acrylic/wood wastage.
   - **Outputs:**
     - Downloadable **CorelDRAW-Ready Multi-Page PDF** and **Layered SVG** (plus individual named files zipped if requested).
     - Auto-generated **Watermarked Client Proof Sheet** (grid thumbnail sheet + individual pages stamped diagonally with `PROOF - FOR APPROVAL ONLY - [TENANT NAME]`).

2. **Blurry Logo Cleanup & Vectorizer Utility:**
   - Upload low-res client JPEG/PNG logos → run contrast enhancement, background removal, thresholding, and bitmap-to-vector tracing (`potrace` / OpenCV contour vectorization) → output clean black-and-white `.svg` and `.pdf` ready for engraving/vinyl cutting.

3. **Zero-Dispute 1-Click Client Proof Approval Portal (`/proof/<secure_token>`):**
   - Public, mobile-first, no-login page sent to the client via WhatsApp.
   - Displays job details, high-res watermarked artwork preview (zoomable, multi-page carousel for bulk trophy lists), and a mandatory checklist acknowledgment: *"I have verified all spellings, dates, dimensions, and layout details."*
   - Two clear actions:
     - **`✅ APPROVE FOR PRINT / CUT`**: Records immutable audit log (`client_ip`, `user_agent`, `timestamp`, `artwork_version_hash`), locks artwork version, sends confirmation receipt on WhatsApp, and automatically moves the Job Card on the shop floor to **`Approved — Ready for Machine`**.
     - **`✏️ REQUEST CHANGES`**: Opens structured revision note box + optional voice/image attachment, increments `version_number` (`v1 -> v2`), notifies designer, and prevents machine execution until resolved.

---

### MODULE C: Zero-Friction Job-Card Kanban & Automated Balance Collector
**Goal:** Replace scattered diaries and uncollected balances with a single visual shop-floor board and automated UPI payment triggers.

1. **3 Ways to Create a Job Card in Under 15 Seconds:**
   - **Auto-Converted from WhatsApp Quote (Module A).**
   - **Quick Counter Form:** Minimalist modal (`Customer Name`, `WhatsApp Number`, `Category`, `Specs/Notes`, `Delivery Date/Time`, `Total Amount`, `Advance Paid`, `Payment Mode: UPI/Cash/Card`).
   - **AI Smart-Paste / Voice-to-Job-Card:** Staff pastes a forwarded WhatsApp message or types/dictates a single line (e.g., *"Rotary Club Cochin, 25 wooden mementos 8 inch, total 8500, advance 3000 gpay, delivery Saturday 4pm"*) → AI extracts all fields and pre-fills the Job Card.

2. **Shop-Floor Kanban Board (5 Fixed Stages + Urgent SLA Indicators):**
   - Columns:
     1. `New / Matter Pending`
     2. `Designing`
     3. `Proof Sent (Awaiting Client)`
     4. `Approved — On Machine` *(sub-tags: `Laser`, `UV Print`, `Flex/Eco`, `Framing`)*
     5. `Ready for Pickup` *(plus `Delivered` archive)*
   - Visual badges on every card:
     - **Deadline Countdown:** Red pulsing badge if due within 4 hours or overdue.
     - **Approval Lock:** Shows `⏳ Proof Pending` (amber), `✅ Approved v1` (green), or `🔄 Revision Requested` (red).
     - **Financial Guardrail:** Bright red **`BALANCE DUE: ₹X,XXX`** badge if `total_amount > amount_paid`, or green **`PAID IN FULL`** badge.

3. **Automated "Ready for Pickup" & Balance Collection Trigger:**
   - When an operator drags a card to **`Ready for Pickup`**:
     - System checks `balance_due = total_amount - amount_paid`.
     - Automatically dispatches a WhatsApp notification to the customer with pickup location (Google Maps pin from tenant profile), shop hours, and—if `balance_due > 0`—a direct **Razorpay UPI Payment Link / Dynamic UPI QR** for the exact remaining balance.
     - **Delivery Gate Warning:** If counter staff click `Mark as Delivered` while `balance_due > 0`, show an explicit confirmation warning requiring them to record the final payment mode (`UPI / Cash / Credit Account`) first.
     - **1-Click GST Estimate / Invoice PDF & Auto Review Request:** Once delivered & paid, generates a clean GST invoice/receipt PDF and triggers a delayed (2-hour) WhatsApp thank-you message containing the tenant's **Google Business Review Link**.

---

## 4. COMPLETE DATABASE SCHEMA (POSTGRESQL)

Implement clean SQLAlchemy models with `created_at`, `updated_at`, and `tenant_id` isolation:

1. `tenants`: `id`, `name`, `slug`, `tagline`, `owner_name`, `phone`, `email`, `address`, `google_maps_url`, `google_review_url`, `gstin`, `upi_id`, `logo_url`, `primary_color`, `whatsapp_phone_number_id`, `whatsapp_access_token_encrypted`, `razorpay_key_id`, `razorpay_key_secret_encrypted`, `subscription_plan` (`trial`, `starter`, `pro`), `subscription_status`, `is_active`.
2. `users`: `id`, `tenant_id`, `name`, `email`, `password_hash`, `role` (`owner`, `designer`, `counter_staff`, `machine_operator`).
3. `rate_card_items`: `id`, `tenant_id`, `category` (`flex_signage`, `trophies_mementos`, `uv_gifts`, `laser_cutting`, `print_stationery`), `name`, `pricing_type` (`per_sqft`, `tiered_unit`, `sheet_laser`, `custom_quote`), `base_rate`, `min_chargeable_units`, `tier_json` (JSONB for quantity slabs), `addons_json` (JSONB), `gst_percent`, `is_active`.
4. `customers`: `id`, `tenant_id`, `name`, `company_name`, `phone_whatsapp` (indexed, E.164 format), `email`, `gstin`, `total_orders`, `total_spend`.
5. `quotes`: `id`, `tenant_id`, `quote_number` (`QT-1001`), `customer_id`, `line_items_json`, `subtotal`, `gst_amount`, `total_amount`, `pdf_url`, `status` (`draft`, `sent`, `converted`, `expired`), `source` (`whatsapp_bot`, `counter`).
6. `jobs`: `id`, `tenant_id`, `job_number` (`JOB-1001`), `customer_id`, `quote_id` (nullable), `title`, `category`, `machine_tag`, `specifications_text`, `quantity`, `status` (`new`, `designing`, `proof_sent`, `approved_production`, `ready_pickup`, `delivered`, `cancelled`), `due_at`, `total_amount`, `amount_paid`, `balance_due`, `payment_status` (`unpaid`, `partial`, `paid`), `assigned_to_user_id`.
7. `artwork_versions`: `id`, `tenant_id`, `job_id`, `version_number`, `source_file_url`, `proof_watermarked_url`, `print_ready_pdf_url`, `print_ready_svg_url`, `is_bulk_merge`, `bulk_row_count`, `approval_token` (unique URL-safe token), `approval_status` (`pending`, `approved`, `changes_requested`), `approved_at`, `approved_ip`, `approved_user_agent`, `client_feedback`.
8. `payments`: `id`, `tenant_id`, `job_id`, `amount`, `payment_type` (`advance`, `balance`, `full`), `payment_mode` (`upi_link`, `upi_qr`, `cash`, `bank_transfer`), `razorpay_payment_link_id`, `razorpay_payment_id`, `status` (`pending`, `captured`), `paid_at`.
9. `whatsapp_sessions`: `id`, `tenant_id`, `customer_phone`, `current_state`, `collected_data_json`, `last_message_at`.

---

## 5. SEED DATA FOR IMMEDIATE DEMO & PILOT (TENANT #1)
Create an idempotent seed script `python -m app.seed` that populates:
- **Tenant #1:** `Maria Creative Signs (MCS Kochi)` (`slug: mcs-kochi`), located at `Providence Road, Providence Junction, Kacheripady, Kochi, Kerala 682018`, along with realistic Kerala signage & trophy rate-card items (Star Flex, Normal Flex, Vinyl + 3mm Sunboard, 8-inch Acrylic Star Trophy, Wooden Memento Plaque, UV Printed Ceramic Mug), 6 sample jobs across all 5 Kanban stages (including one bulk trophy order with 15 sample Malayalam/English names and one job with an unpaid balance), and a demo login (`owner@mcskochi.in` / `Demo@1234`).
- **Tenant #2 (Blank Sandbox):** `Kochi Print Hub` to verify strict multi-tenant data isolation in automated tests.

---

## 6. UI/UX DESIGN DIRECTION
- **Aesthetic:** Crisp, high-contrast industrial-modern SaaS UI built for rapid scanning at a busy shop counter (inspired by Linear + Stripe). Clean light-mode workspace with slate borders, clear color-coded status pills, large touch/click targets, and zero clutter.
- **Navigation Sidebar:**
  1. `Shop Floor Board` (Default Kanban view + quick filters by Machine Tag, Due Today, Unpaid Balance)
  2. `Bulk Print & Vector Tools` (Standalone workspace to upload master SVG/PDF + Excel/WhatsApp name list, toggle sheet nesting, vectorize blurry logos, and download CorelDRAW-ready files)
  3. `Quotes & WhatsApp Inbox` (Live view of WhatsApp AI conversations + Quick Sq.Ft./Unit Quote Calculator)
  4. `Rate Card & Add-ons` (Owner table to edit per-sq.ft. and slab rates anytime)
  5. `Customers & Ledger` (Outstanding balances report + GST invoice downloads)
  6. `Agency Settings` (Branding, WhatsApp API keys, Razorpay keys, Google Review URL)

---

## 7. STEP-BY-STEP EXECUTION & VERIFICATION CHECKLIST
Execute in this exact order:
1. **Scaffold & Rules:** Create `AGENTS.md`, project directory structure (`/backend`, `/frontend`, `/storage`, `/tests`), `.env.example`, and `docker-compose.yml`.
2. **Database & Seed:** Implement SQLAlchemy models, migrations, and `seed.py` with MCS Kochi + multi-tenant isolation checks.
3. **Core Engines & APIs:** Build Rate-Card Calculator, Bulk SVG/PDF Merge + Auto-Fit + Sheet-Nesting Engine, Blurry Logo Vectorizer, 1-Click Proof Approval endpoints, Job Kanban APIs, and WhatsApp/Razorpay webhook endpoints (with full sandbox simulation buttons in the UI so every webhook can be tested locally without live keys).
4. **Frontend Build:** Build all 6 dashboard views + the public mobile `/proof/:token` client approval page.
5. **Automated Test Suite (`pytest`):** Verify multi-tenant isolation, sq.ft. & tiered slab math, bulk PDF generation with 25 names, proof approval audit logging, and balance-due calculation.
6. **Browser Agent End-to-End Walkthrough:** Start backend and frontend dev servers, open the app in the managed browser, log in as MCS Kochi, simulate an incoming WhatsApp flex quote, run a bulk trophy nameplate merge, open the public `/proof/:token` URL and click **Approve for Print**, drag the job to **Ready for Pickup**, verify the balance-due alert and UPI link generation, and produce a final **Walkthrough Artifact** with screenshots.
Use necessary skills for creating the most efficient, best possible work and use ponytail for minimizing token usage.

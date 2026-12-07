# **PRD — Multi-Tenant Restaurant Management SaaS**

Nov 17, 2026 · @Pragyan

## **1\. Document control**

This PRD is the single source of truth for building a multi-tenant Restaurant Management SaaS for Indian restaurants, with Desi Rasoi (Vijaynagar, Jabalpur) as the first seed tenant. An engineering team, or an AI coding assistant, should be able to build the product from this document alone.

| Field | Value |
| :---- | :---- |
| Product (working name) | Restaurant OS — multi-tenant restaurant management SaaS |
| Document type | Product Requirements Document (functional \+ technical) |
| Version | 1.0 (initial) |
| Status | Draft for review |
| Inputs | Master Build Prompt; Desi Rasoi demo (restaurant\_demo.html, README\_Desi\_Rasoi\_Demo.txt) |
| Seed tenant | Desi Rasoi, Vijaynagar, Jabalpur |
| Market | India (Tier-2 and Tier-3 cities first) |
| Defaults | Currency INR (₹), timezone Asia/Kolkata |

### **1.1 How to read this PRD**

* Sections 2–5 explain why the product exists, who it serves and what is in scope.  
* Sections 6–9 define the platform: architecture, tenancy, identity and the Superadmin.  
* Sections 10–13 define every restaurant module and its business rules.  
* Sections 14–16 define the data model, API and background jobs.  
* Sections 17–21 cover frontend, advanced features, security, testing and infrastructure.  
* Sections 22–23 give the delivery roadmap, risks and open questions.

### **1.2 Requirement language**

* **MUST** — mandatory; the release is blocked without it.  
* **SHOULD** — expected unless a documented reason exists (record it as an ADR).  
* **MAY** — optional or later phase.  
* Requirement IDs use the pattern \<MODULE\>-\<NN\> (for example POS-07, INV-12, SEC-04) so tickets, tests and commits can reference them.

### **1.3 Non-negotiable principles**

1. Tenant isolation failures are release blockers.  
2. Every business rule and permission is enforced on the backend; hiding a UI control is never authorization.  
3. Money uses Decimal end-to-end; no floats anywhere in monetary paths.  
4. No statutory tax, GST or accounting assumption is hard-coded; all of it is tenant configuration.  
5. No AI output changes stock, purchases, prices or menus without human approval.  
6. Never claim a test passed, a capacity figure or compliance without evidence.  
7. Desi Rasoi is data, not code: nothing restaurant-specific is hard-coded in the platform.

## **2\. Executive summary, vision and goals**

We are building one secure, multi-tenant web platform that runs billing, orders, kitchen, inventory, purchases, customers, staff and reports for many independent restaurants at once, each in its own isolated PostgreSQL schema. It replaces notebooks and spreadsheets for owners in Tier-2 and Tier-3 Indian cities, with an interface usable by staff who have limited technical experience.

### **2.1 Product vision**

A unified operating system for restaurant businesses: every order placed at the counter flows to the kitchen screen, deducts stock through recipes, lands in reports and gives the owner one live view of the business.

### **2.2 Problem statement**

* Billing, kitchen tickets, stock and expenses live in separate notebooks, spreadsheets or disconnected tools.  
* Owners cannot see daily sales, low stock or wastage without manual counting.  
* Manual stock tracking causes stock-outs, over-purchasing and unexplained wastage.  
* Existing tools often gate core features behind expensive tiers or need dedicated hardware.  
* Chains with several outlets have no consolidated, permission-controlled view.

### **2.3 Goals**

| ID | Goal | Measured by |
| :---- | :---- | :---- |
| G1 | Replace manual notebooks and spreadsheets | % of a tenant's daily orders billed through the POS |
| G2 | Automate billing, ordering and stock management | Orders auto-routed to KOT; stock auto-deducted via recipes |
| G3 | Connect POS, kitchen, inventory, purchases, CRM, staff and reporting | All modules share one tenant data model |
| G4 | Give owners a centralized dashboard | Dashboard KPIs computed from actual tenant data |
| G5 | Reduce operational errors and inventory wastage | Wastage records, variance reports, expiry alerts in use |
| G6 | Support many businesses and many outlets | Tenants and outlets provisioned without code changes |
| G7 | Core modules for every subscribed tenant | No core module disabled by plan tier |

### **2.4 Non-goals (initial release)**

* Hardware: thermal printer drivers, hardware SDKs, cash drawers or printer protocols.  
* Online payment gateway processing (payment methods are recorded, not processed).  
* Zomato and Swiggy integrations.  
* Google Ads or any paid advertising management.  
* Live WhatsApp messaging (architecture only until explicitly approved).  
* Payroll and statutory HR compliance.  
* Statutory/audited accounting; the product is not a Tally replacement or a GST filing tool.

### **2.5 Success metrics**

Targets are set only after a baseline from pilot tenants; no number is promised before measurement.

* **Adoption:** active tenants, active outlets, daily active staff users, % of orders billed in-system.  
* **Operations:** median order-to-ready time from KOT timestamps; voids and refunds per 100 orders.  
* **Inventory:** stock variance (system vs physical count); wastage value as % of purchases; stock-out events.  
* **Reliability:** API availability, p95 API latency, failed Celery jobs, successful restore drills.  
* **Business:** MRR and churn from actual subscription records.  
* **Security:** zero cross-tenant access incidents; 100% of isolation tests passing on every release.

### **2.6 Competitive positioning rule**

The product MUST NOT claim superiority over any established competitor without measurable evidence.

## **3\. Target market and personas**

The first customers are independent restaurants, cafes, quick-service restaurants (QSRs), cloud kitchens and small chains in Tier-2 and Tier-3 Indian cities, where staff are often first-time software users and devices are mostly low-to-mid-range Android phones, tablets and shared desktops.

### **3.1 Customer segments**

| Segment | Typical profile | Key needs |
| :---- | :---- | :---- |
| Independent restaurant | 1 outlet, 10–25 staff, dine-in \+ takeaway | Fast POS, KOT, daily sales, low-stock alerts |
| Cafe | 1–2 outlets, small menu, high beverage share | Quick billing, modifiers, simple inventory |
| QSR | High order volume, counter service | Speed, takeaway flow, order queue |
| Cloud kitchen | No tables, multiple brands possible | Order queue, recipes, stock and wastage |
| Restaurant chain | Several outlets under one business | Outlet-level access, consolidated reports, stock transfer |

### **3.2 Personas and roles**

| Persona / role | Main jobs in the product | Device |
| :---- | :---- | :---- |
| Platform Superadmin (SaaS operator) | Provision tenants, manage subscriptions, announcements, rollout flags, health | Desktop |
| Restaurant Owner | Dashboard, reports, settings, staff, approvals, exports | Phone \+ desktop |
| Restaurant Admin | Configuration: menu, taxes, outlets, users | Desktop |
| Manager | Run service, approve discounts/voids, shifts, stock checks | Tablet \+ desktop |
| Cashier | Create orders, bill, record payments, reprint invoices | Desktop / tablet at counter |
| Kitchen Staff / Chef | Read KOT screen, move tickets Preparing → Ready | Wall tablet / screen |
| Inventory Manager | Ingredients, suppliers, POs, goods receipt, wastage, counts | Desktop \+ phone |
| Waiter / Service Staff | Take table orders, add items, mark served | Phone |
| Customer (end diner) | View the QR digital menu; no login in MVP | Own phone |

### **3.3 UX implications**

* Large tap targets and few steps for POS and KOT; usable with one hand on a phone.  
* Plain-language labels; English first, with UI copy structured for Hindi translation (i18n keys, no hard-coded strings).  
* Works on modest hardware and patchy 4G: small bundles, paginated data, clear loading and retry states.  
* Indian number formatting (₹1,23,456.00) and DD MMM YYYY dates in Asia/Kolkata by default.

## **4\. Scope**

The MVP is a browser-based platform covering tenancy, identity, the nine demo screens rebuilt on real data, a transactional POS with on-screen KOT, a proper stock ledger, CRM, staff/shifts, expenses and reports; advanced AI features come only after the core is stable.

### **4.1 In scope — MVP (Milestones 0–6)**

* Multi-tenant platform: schema-per-tenant via django-tenants, subdomain per tenant, Superadmin portal.  
* Authentication, password reset, tenant membership, roles, outlet-level and object-level permissions, audit logs.  
* Restaurant setup: profile, outlets, tables, taxes, invoice settings.  
* Menu: categories, items, variants, modifiers, outlet availability, images, recipe mapping, QR digital menu.  
* POS and billing: cart, dine-in/takeaway, tables, modifiers, permissioned discounts, configurable taxes, invoices, payment records, voids, refunds, idempotency, concurrency-safe numbering.  
* Orders and kitchen: central queue, lifecycle state machine, digital KOT screen, prep timestamps.  
* Inventory and purchases: ingredients, UoM and conversions, stock ledger, lots and expiry, suppliers, POs, goods receipt, vendor invoices, wastage, transfers, valuation, recipe consumption.  
* CRM: customers, history, spend, visits, feedback, segments, consent.  
* Staff and shifts: profiles, roles, outlet permissions, schedules, shift records.  
* Finance: expense categories, expenses, collections, refunds, food cost where data is valid.  
* Reports: sales, product, category, order type, discounts/refunds, inventory, purchases, wastage, customers, expenses; CSV/XLSX/PDF; heavy reports via Celery.

### **4.2 In scope — later phases (Milestone 7\)**

* AI invoice scanner (OCR) with human verification.  
* AI menu digitization with review before publishing.  
* Voice-assisted billing (Hindi, English; Hinglish evaluated) with confirmation.  
* Smart wastage and expiry insights (advisory only).  
* CA-ready Excel export (configurable; validated with an accounting professional).  
* WhatsApp CRM via the official WhatsApp Business Platform or an approved provider, only after explicit approval.

### **4.3 Explicitly out of scope**

| Item | Treatment |
| :---- | :---- |
| Thermal/receipt printers, cash drawers, hardware SDKs | Not built. Invoices and KOTs are on-screen; browser print/PDF of an invoice is allowed |
| Online payment gateway | Not built. Cash, UPI, card, etc. are recorded as payment methods with optional reference numbers |
| Zomato / Swiggy | Not built. "Delivery" exists only as a manually entered order type |
| Google Ads / paid ads | Not built |
| WhatsApp messaging | Integration architecture only; disabled until approved and configured; must not block MVP |
| Payroll, statutory HR, leave | Not built |
| GST return filing, Tally replacement | Not claimed; exports are configurable aids only |

### **4.4 Dependencies and constraints**

* Wildcard DNS (\*.yourdomain.com) and a wildcard TLS certificate are required for tenant subdomains.  
* S3-compatible private object storage is required for uploads and exports.  
* Tax configuration MUST be reviewed against each restaurant's actual GST registration before go-live.  
* The mandatory stack (Section 6\) MUST NOT change without a documented compatibility or architectural reason.

## **5\. Existing Desi Rasoi demo: analysis and conversion rules**

The demo (restaurant\_demo.html, about 40 KB, single file, vanilla HTML/CSS/JS) is the visual reference only: it has nine screens with hard-coded sample data held in browser memory, no backend, login, database, tenant isolation, tax logic or integrations, and it resets on reload.

### **5.1 Layout and navigation**

* Two-column app shell: 248 px dark-green sidebar \+ main area with a sticky 76 px top bar (breadcrumb "Workspace / \<page\>", date chip, greeting, avatar initials).  
* Sidebar brand block: square mark with initial "D", restaurant name, "Vijaynagar · Jabalpur" subtitle; a footer card tagged "Interactive demo".  
* Navigation groups: **Workspace** (Overview, Orders with a count badge, POS & Billing, Inventory, Menu Management), **Relationships** (Customers, Staff & Shifts), **Insights** (Reports & Analytics, Settings).  
* Responsive: at ≤ 1050 px the sidebar narrows to 210 px and stat grids go 2-up; at ≤ 760 px the sidebar becomes an off-canvas drawer opened by a hamburger, grids stack to one column and the POS cart becomes static.  
* A toast confirms each action (bottom-right, about 2.3 s).

### **5.2 Screen inventory**

| \# | Screen | What the demo shows | Demo interaction | Production replacement |
| :---- | :---- | :---- | :---- | :---- |
| 1 | Overview | 4 stat cards (today's revenue ₹25,480, orders 128, AOV ₹199, low stock 4); 7-day revenue bar chart this vs previous week; top-selling items; recent orders table; inventory alerts | "Create new order" jumps to POS | Dashboard API with aggregated actual data, labelled actual/calculated/estimated |
| 2 | Orders | Order queue table (ID, customer, type, items, amount, status, time, action); status filter \+ search | Preparing → Ready → Completed buttons | Paginated order API, full state machine, role-checked transitions |
| 3 | POS & Billing | Menu grid with search and category chips; cart with qty ±, clear; subtotal; "Tax / charges: Configure as applicable"; "Estimated total" | Adds a demo order to the queue | Transactional order \+ invoice \+ payments with tax engine and idempotency |
| 4 | Inventory | KPIs (tracked ingredients, need reorder, sample stock value); ledger table with stock bar, reorder level, unit cost, status badge | Stock in \+1 / −1, search; "Create purchase order" toast | Real stock ledger with movements, lots, POs, receipts, wastage |
| 5 | Menu Management | Catalogue table: item, category, price, availability toggle, channel visibility | Toggle availability; search | Menu CRUD, variants, modifiers, outlet availability, images, recipes, QR menu |
| 6 | Customers | KPIs (1,284 profiles, 38% repeat, 46 feedback); directory with masked phones, visits, spend, last visit, segment | Search; "View profile" toast | CRM with history, spend, segments, consent |
| 7 | Staff & Shifts | KPIs (14 active, 9 on duty, 3 open tasks); evening roster with role, shift, attendance, access profile | None | Staff profiles, memberships, roles, shifts |
| 8 | Reports & Analytics | Net sales ₹6.82L, food cost 31.4%, cancellation 2.1%, repeat 38%; 12-month trend (FY 2026–27); sales by order type 62/24/14; owner's daily summary | "Export report" toast | Report APIs \+ async CSV/XLSX/PDF exports |
| 9 | Settings | Restaurant profile (business, outlet, location, hours 11 AM–11 PM, INR, Asia/Kolkata); go-live checklist | None | Tenant settings: profile, outlets, tax, invoice, roles, notifications, integrations |

### **5.3 Sample data in the demo (seed tenant reference only)**

* **Menu (9 items):** Paneer Butter Masala ₹280 (Main Course), Butter Naan ₹45 (Breads), Veg Biryani ₹220 (Main Course), Paneer Tikka ₹260 (Starters), Masala Dosa ₹150 (South Indian), Cold Coffee ₹120 (Beverages), Gulab Jamun ₹90 (Desserts), Fresh Lime Soda ₹80 (Beverages), Hara Bhara Kebab ₹190 (Starters).  
* **Categories:** Starters, Main Course, Breads, Beverages, Desserts, South Indian.  
* **Ingredients (8):** Paneer, Tomato, Fresh Cream, Butter, Basmati Rice, Cooking Oil, All-purpose Flour, Capsicum — each with category, qty, unit (kg/L), minimum level and unit cost.  
* **Order IDs:** \#TP-1044 to \#TP-1048; types Dine-in · Txx, Takeaway, Delivery.  
* **Customers (5)** with segments Regular, New, VIP; **staff (5)** with roles Floor manager, Cashier, Head chef, Service staff.  
* All of this MUST move into a seed command for the Desi Rasoi tenant; none of it may appear in platform code.

### **5.4 Demo logic to correct in production**

| Demo behaviour | Problem | Production rule |
| :---- | :---- | :---- |
| Status "Critical" if qty ≤ 50% of minimum, "Low" if ≤ minimum | Hard-coded thresholds | Reorder level per ingredient per outlet; critical threshold configurable |
| Stock value \= qty × a single unit cost | No valuation method | Valuation from stock lots (weighted average in MVP, see Section 13\) |
| Stock in/out by ±1 directly on quantity | No ledger, no reason, no audit | Every change is a StockMovement with type, reason, user, reference |
| Order statuses Preparing/Ready/Completed only | Incomplete lifecycle | Full Draft → Placed → Accepted → Preparing → Ready → Served → Closed \+ Cancelled/Voided |
| Order ID \= 1049 \+ count | Not concurrency-safe | DB-sequenced order numbers per outlet; invoice numbers per series and financial year |
| Tax line not calculated | Missing | Configurable tax engine (CGST/SGST/IGST, inclusive/exclusive, rounding) |
| Profit-like metrics (food cost 31.4%) | Illustrative | Food cost only from valid purchase \+ recipe data, clearly labelled |
| Masked phone numbers in the UI | Display-only masking | Role-based masking \+ server-side field permissions |

### **5.5 Design tokens to carry into the Next.js design system**

| Token | Value | Use |
| :---- | :---- | :---- |
| ink | \#172b2b | Primary text |
| muted | \#718181 | Secondary text |
| line | \#e5ece8 | Borders, dividers |
| paper | \#f5f7f4 | App background |
| green | \#155e4b | Primary buttons, active filters |
| green2 | \#1f8066 | Accent, positive trend, chart series |
| mint | \#e8f4ee | Light button, ready status background |
| lime | \#d8efb4 | Active nav item, brand mark |
| sidebar | \#123d32 | Sidebar background |
| orange / orange-bg | \#df8a35 / \#fff3e4 | Low stock, preparing status |
| red / red-bg | \#c84d46 / \#fff0ee | Critical stock, errors |
| blue | \#4e7fa7 | New status |
| radius | 16 px cards, 10 px buttons, 9 px inputs | Shape |
| shadow | 0 8px 28px rgba(25,55,43,.06) | Cards |
| font | Inter, system UI fallback; base 14 px | Typography |

The restaurant name, brand initial, subtitle and accent colour MUST come from tenant settings (RestaurantProfile), not constants. The "Interactive demo" tag and sample-data footers MUST NOT appear in production.

## **6\. Technology stack and system architecture**

The platform is a Next.js frontend and a Django/DRF API behind one HTTPS reverse proxy; Django resolves the tenant from the validated original hostname, PostgreSQL is the source of truth, Redis is disposable, and Celery runs heavy or scheduled work.

![system architecture · 7 components][image1]

system architecture · 7 components

The browser calls /api/\* on its own tenant subdomain, so cookies stay same-origin and the proxy forwards the original Host for django-tenants to resolve.

### **6.1 Mandatory stack**

| Layer | Technology | Notes |
| :---- | :---- | :---- |
| Backend language/framework | Python, Django, Django REST Framework | Versioned REST APIs under /api/v1/ |
| Multi-tenancy | django-tenants | Schema-per-tenant; TenantMainMiddleware, TenantSyncRouter, migrate\_schemas |
| Database | PostgreSQL | Django ORM \+ migrations; constraints and transactions enforce invariants |
| API docs | OpenAPI (drf-spectacular recommended) | Generated schema \+ Swagger/Redoc at /api/v1/docs/ (staff-only in production) |
| Frontend | Next.js App Router, TypeScript strict, Tailwind CSS | Reusable components; centralized typed API client |
| Cache / broker | Redis | Cache, DRF throttling, Celery broker, optional result backend, short locks |
| Background jobs | Celery \+ Celery Beat | Separate queues; tenant-aware tasks |
| Storage | S3-compatible private object storage (e.g. MinIO locally) | Private buckets, pre-signed expiring URLs |
| Runtime | Docker, Docker Compose | Local and single-host deployment baseline |
| Edge | HTTPS reverse proxy / ingress (e.g. Caddy, Nginx or Traefik) | Wildcard TLS, host validation, /api routing |
| Observability | Structured JSON logging, error reporting (e.g. Sentry), metrics/monitoring | Request ID \+ tenant schema in every log line |

Versions: pin to the latest mutually compatible stable releases at build time, verified against official docs (django-tenants supported Django versions, Next.js 16 Proxy vs Middleware convention, Celery/Redis client versions). Record the chosen versions in an ADR. The stack MUST NOT change without a documented compatibility or architectural reason.

### **6.2 Hostname and request routing**

| Host | Serves | Tenant resolution |
| :---- | :---- | :---- |
| admin.yourdomain.com | Superadmin portal (Next.js) \+ /api/v1/superadmin/\* | Public schema; requires is\_platform\_superadmin |
| \<slug\>.yourdomain.com (e.g. desirasoi) | Tenant app \+ /api/v1/\* | Domain table → tenant schema |
| \<slug\>.yourdomain.com/menu/\<outlet\> | Public QR digital menu | Tenant schema; read-only public endpoints |
| yourdomain.com / www | Marketing / sign-in redirect | Public schema |
| Unknown host | 404 (never fall back to another tenant) | Rejected |

Routing rules:

1. The proxy terminates TLS for \*.yourdomain.com and accepts only hosts matching the configured pattern.  
2. /api/\* goes to Django; all other paths go to Next.js.  
3. The proxy forwards the original Host; Django trusts X-Forwarded-Host only from the proxy (USE\_X\_FORWARDED\_HOST with restricted trusted proxies) and validates against ALLOWED\_HOSTS (.yourdomain.com).  
4. TenantMainMiddleware maps the hostname to a Domain row and sets the PostgreSQL search path. A tenant ID from the frontend is never used for authorization.  
5. Next.js Proxy (Next.js 16\) or Middleware (earlier) reads the subdomain only to choose layouts (tenant vs superadmin vs public menu). It is not an authorization layer.  
6. Server-side Next.js fetches to Django MUST forward the original Host header (or call the public /api URL) so the backend resolves the same tenant.

### **6.3 Backend layering**

* **Models** — data \+ DB constraints only.  
* **Serializers** — input validation and output shape.  
* **Services** (services.py per app) — all multi-step business operations inside transaction.atomic() (place order, settle invoice, receive goods, void, refund, post stock movement).  
* **Selectors** — read/query functions with select\_related/prefetch\_related and aggregation.  
* **Permissions** — DRF permission classes for role, outlet and object checks.  
* **Views** — thin; call services/selectors; never contain business rules.  
* **Tasks** — Celery tasks that set tenant context then call services.

## **7\. Multi-tenancy architecture**

Each restaurant business is one tenant with its own PostgreSQL schema created by django-tenants; SaaS-level records live in the public schema, and a tenant can own many outlets inside its schema.

### **7.1 django-tenants configuration (supported settings only)**

* SHARED\_APPS — apps whose tables live in public.  
* TENANT\_APPS — apps whose tables are created in every tenant schema.  
* INSTALLED\_APPS \= SHARED\_APPS \+ \[a for a in TENANT\_APPS if a not in SHARED\_APPS\].  
* TENANT\_MODEL \= "tenancy.Client", TENANT\_DOMAIN\_MODEL \= "tenancy.Domain".  
* DATABASES\["default"\]\["ENGINE"\] \= "django\_tenants.postgresql\_backend".  
* DATABASE\_ROUTERS \= ("django\_tenants.routers.TenantSyncRouter",).  
* django\_tenants.middleware.main.TenantMainMiddleware first in MIDDLEWARE.  
* PUBLIC\_SCHEMA\_URLCONF for public/superadmin routes; ROOT\_URLCONF for tenant routes.  
* Migrations run only with migrate\_schemas (\--shared for public, then tenants).  
* SHARED\_MODELS / TENANT\_MODELS settings MUST NOT be invented; they do not exist.

### **7.2 App placement**

| App | Schema | Contents |
| :---- | :---- | :---- |
| django.contrib.contenttypes, auth, sessions, admin, messages | Shared **and** tenant (both lists) | Kept at the same level so auth/session tables resolve consistently |
| apps.shared.tenancy | Shared | Client (TenantMixin), Domain (DomainMixin), ProvisioningEvent |
| apps.shared.identity | Shared | Global User, TenantMembership, password reset, login audit |
| apps.shared.subscriptions | Shared | SubscriptionPlan, Subscription |
| apps.shared.platform\_admin | Shared | PlatformAnnouncement, FeatureRolloutFlag, maintenance flags |
| apps.shared.platform\_audit | Shared | SaaSAuditEvent |
| apps.tenant.restaurant | Tenant | RestaurantProfile, TaxConfiguration, invoice settings |
| apps.tenant.outlets | Tenant | Outlet, RestaurantTable, outlet access |
| apps.tenant.menu | Tenant | Categories, items, variants, modifiers, outlet availability |
| apps.tenant.orders | Tenant | Order, OrderItem, OrderStatusEvent |
| apps.tenant.kitchen | Tenant | KitchenTicket |
| apps.tenant.billing | Tenant | Invoice, Payment, PaymentAllocation, Refund, numbering series |
| apps.tenant.inventory | Tenant | Ingredient, UnitOfMeasure, Recipe, StockLot, StockMovement, WastageRecord |
| apps.tenant.suppliers | Tenant | Supplier, PurchaseOrder, GoodsReceipt, VendorInvoice |
| apps.tenant.customers | Tenant | Customer, CustomerConsent, Feedback |
| apps.tenant.staff | Tenant | StaffProfile, Shift |
| apps.tenant.expenses | Tenant | ExpenseCategory, Expense |
| apps.tenant.reports | Tenant | ReportExportJob |
| apps.tenant.documents | Tenant | UploadedDocument, OCRExtraction |
| apps.tenant.integrations | Tenant | Integration configs, WhatsApp later |
| apps.tenant.audit | Tenant | TenantAuditEvent |

Apps are created incrementally per milestone, not all empty on day one.

### **7.3 Global user and membership design (ADR-003)**

Decision: **one global User table in public**, plus TenantMembership(user, tenant, role, status) in public. Tenant schemas reference users only by user\_id (integer/UUID value), never by a cross-schema foreign key. A tenant-side StaffProfile.user\_id is validated against an active membership at write time.

* Why: one person (e.g. an owner of two businesses, or a manager moving between tenants) logs in once; superadmin can see all memberships; no duplicate credentials per schema.  
* Security implications: (1) authenticating is not authorization — every tenant request MUST verify an active membership for request.tenant; (2) a session/token is bound to the tenant it was issued for (Section 8); (3) user lookups from tenant code go through an identity service, never raw cross-schema joins; (4) deactivating a membership revokes that tenant's access immediately.  
* Because auth/sessions are in both lists, tenant schemas also get these tables; the project sets AUTH\_USER\_MODEL \= "identity.User" (shared) and uses the session store in public (or Redis-backed sessions) so session resolution is consistent. This choice MUST be validated by tests in Milestone 2\.

### **7.4 Tenant lifecycle**

| State | Meaning | Access |
| :---- | :---- | :---- |
| PENDING | Record created, schema not yet ready | None |
| PROVISIONING | Schema creation \+ migrations \+ seed running | None |
| ACTIVE | Normal operation | Full |
| SUSPENDED | Suspended by superadmin (e.g. non-payment, abuse) | Login blocked; data retained; read-only export MAY be allowed to Owner |
| CANCELLED | Subscription ended | Login blocked; retention timer starts |
| PENDING\_DELETION / DELETED | Retention expired and deletion approved | Schema dropped after backup; audit retained |

### **7.5 Provisioning flow**

1. Superadmin submits business name, slug, owner email, plan, primary outlet details.  
2. Validate slug (lowercase a-z0-9-, 3–30 chars, not reserved: admin, www, api, app, static, mail).  
3. Create Client (status PROVISIONING) and Domain (\<slug\>.yourdomain.com, is\_primary=True) in one transaction; write ProvisioningEvent.  
4. Enqueue a provisioning Celery task on commit: create schema, run tenant migrations, seed defaults (UoMs, roles, tax templates, invoice series, default outlet).  
5. Create or link the owner User and an OWNER TenantMembership; send a set-password email.  
6. Mark ACTIVE; record success/failure in ProvisioningEvent. Failures are retryable and idempotent.  
7. A seed\_desi\_rasoi management command provisions the demo tenant with the Section 5.3 data.

### **7.6 Isolation rules**

* A tenant MUST never read or write another tenant's operational records.  
* Tenant identity comes only from the resolved hostname (requests) or a validated tenant reference (tasks).  
* Object IDs in URLs are looked up inside the current schema only, so guessed IDs from another tenant return 404\.  
* Cache keys, storage paths, task payloads and logs always include the tenant schema.  
* Raw SQL MUST NOT set or change search\_path outside django-tenants utilities (schema\_context, tenant\_context).

## **8\. Identity, authentication and RBAC**

Users sign in with server-side, HttpOnly session cookies scoped to the tenant subdomain, and every API call is checked on the backend for an active tenant membership, a role permission, outlet access and object ownership.

### **8.1 Authentication requirements**

| ID | Requirement |
| :---- | :---- |
| AUTH-01 | Login with email (or phone, later) \+ password on the tenant subdomain; Superadmin logs in on admin. only |
| AUTH-02 | Passwords hashed with Django's default (Argon2 preferred); Django password validators enabled (min length 10\) |
| AUTH-03 | Password reset by single-use, time-limited (30 min) token emailed to the user; reset invalidates all sessions |
| AUTH-04 | Login fails if the user has no ACTIVE membership for the resolved tenant, or the tenant is not ACTIVE |
| AUTH-05 | Sessions are stored server-side; cookie is HttpOnly, Secure, SameSite=Lax, host-only (no parent-domain cookie), so a session from tenant A is never sent to tenant B |
| AUTH-06 | Session records the tenant schema at login; a request whose session tenant ≠ resolved tenant is rejected (401) |
| AUTH-07 | CSRF: Django CSRF middleware on all unsafe methods; Next.js reads the csrftoken cookie and sends X-CSRFToken; CSRF\_TRUSTED\_ORIGINS \= https\://\*.yourdomain.com |
| AUTH-08 | Revocation: logout deletes the session; deactivating a membership or user, changing role or resetting a password deletes that user's sessions for that tenant |
| AUTH-09 | Login rate limit per IP and per account (e.g. 5 failures / 15 min then delay), lockout notices in audit log |
| AUTH-10 | Idle timeout (configurable, default 12 h for POS devices) and absolute timeout (default 7 days) |
| AUTH-11 | Optional TOTP 2FA for Owner, Admin and Superadmin (SHOULD for Superadmin before production) |
| AUTH-12 | Every login, logout, failed login, reset and permission change is audited |

Token-based auth (for a future mobile app or integrations) MAY be added later via short-lived access tokens \+ rotating refresh tokens bound to tenant; documented as ADR before use.

### **8.2 Roles**

| Role code | Name | Scope |
| :---- | :---- | :---- |
| PLATFORM\_SUPERADMIN | Platform Superadmin | Public schema only; never a tenant role; cannot read tenant operational data by default (break-glass access is logged and time-boxed) |
| OWNER | Restaurant Owner | All outlets; all modules; billing/subscription view; cannot be removed by Admin |
| ADMIN | Restaurant Admin | All outlets; configuration and users; no ownership transfer |
| MANAGER | Manager | Assigned outlets; operations, approvals, shifts, reports |
| CASHIER | Cashier | Assigned outlets; POS, invoices, payments |
| KITCHEN | Kitchen Staff / Chef | Assigned outlets; KOT screen and status changes |
| INVENTORY | Inventory Manager | Assigned outlets; ingredients, purchases, stock, wastage |
| WAITER | Waiter / Service Staff | Assigned outlets; table orders, mark served |

Roles map to named permissions (e.g. orders.void, billing.discount.apply, inventory.adjust) stored as data, so a later release MAY allow custom roles without code changes.

### **8.3 Permission matrix (default)**

Legend: **F** full · **C** create/operate · **R** read · **A** approve · **—** none. Non-owner roles are limited to their assigned outlets.

| Capability | Owner | Admin | Manager | Cashier | Kitchen | Inventory | Waiter |
| :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| Dashboard | F | F | R (outlet) | — | — | R (stock widgets) | — |
| Create order / add items | F | F | C | C | — | — | C |
| Change kitchen status | F | F | C | — | C | — | R |
| Mark served | F | F | C | C | — | — | C |
| Apply discount ≤ limit | F | F | C | C (≤ cashier limit) | — | — | — |
| Discount above limit | F | F | A | — | — | — | — |
| Settle invoice / record payment | F | F | C | C | — | — | — |
| Void / cancel after KOT | F | F | A | request | — | — | request |
| Refund | F | F | A | — | — | — | — |
| Menu edit / price change | F | F | R | R | R | R | R |
| Item availability toggle | F | F | C | — | C | — | — |
| Ingredients, recipes | F | F | R | — | R | F | — |
| Purchase orders, goods receipt | F | F | A | — | — | C | — |
| Stock adjustment / wastage | F | F | A | — | C (wastage) | C | — |
| Customers (masked phone) | F | F | R | C (create/lookup) | — | — | C (lookup) |
| Customer full phone / export | F | F | — | — | — | — | — |
| Staff, shifts | F | F | C (outlet) | R (own) | R (own) | R (own) | R (own) |
| Expenses | F | F | C | — | — | C (purchase-related) | — |
| Reports and exports | F | F | R (outlet) | R (own shift) | — | R (inventory) | — |
| Settings: tax, invoice, outlets | F | F | — | — | — | — | — |
| Users and roles | F | F (not Owner) | — | — | — | — | — |
| Audit log | F | R | R (outlet) | — | — | — | — |
| Subscription and plan view | F | R | — | — | — | — | — |

### **8.4 Enforcement layers**

1. **Tenant** — TenantMainMiddleware sets schema; IsTenantMember permission verifies an active membership for request.tenant.  
2. **Role** — HasPermission("\<code\>") per view action.  
3. **Outlet** — every outlet-scoped query is filtered by outlet\_\_in=user.allowed\_outlets; writes validate outlet\_id against allowed outlets.  
4. **Object** — get\_object() checks the object's outlet and, where relevant, ownership (e.g. a cashier may reprint only invoices from their outlet).  
5. **Field** — serializers drop or mask sensitive fields (customer phone, cost price) by permission.  
6. **Approvals** — actions requiring approval (high discount, void after KOT, refund, stock adjustment above threshold) need an approver with the permission, either logged in or entering a manager PIN; both identities are audited.

The frontend hides controls the user lacks, but tests MUST prove the API rejects them (403) regardless.

### **8.5 Audit logs**

* TenantAuditEvent (tenant schema): actor user\_id, role, outlet, action code, object type/id, before/after diff (sensitive fields redacted), IP, user agent, request ID, timestamp. Append-only; no update/delete API.  
* SaaSAuditEvent (public): superadmin actions, provisioning, suspensions, plan changes, break-glass access.  
* Must-audit actions: login events, role/permission changes, price changes, discounts, voids, refunds, stock adjustments, wastage, PO approval, settings and tax changes, exports and downloads.

## **9\. Public schema and Superadmin portal**

The Superadmin portal at admin.yourdomain.com manages tenants, domains, subscriptions, announcements, rollout flags and platform health from the public schema, and never gates core restaurant modules by plan.

### **9.1 Public schema responsibilities**

* Tenant registry (Client) and domain registry (Domain).  
* Global users and tenant memberships (Section 7.3).  
* Subscription plans and subscription records.  
* Tenant provisioning status and history (ProvisioningEvent).  
* Platform announcements.  
* Global feature rollout and maintenance flags.  
* SaaS audit events.

### **9.2 Superadmin capabilities**

| ID | Capability | Details |
| :---- | :---- | :---- |
| SA-01 | Tenant list | Paginated, searchable by name/slug/city/status/plan; columns: name, slug, primary domain, status, plan, outlets count, created, last activity |
| SA-02 | Tenant detail | Profile, domains, owner, memberships, subscription history, provisioning events, audit trail |
| SA-03 | Provision tenant | Flow in Section 7.5; shows live provisioning status |
| SA-04 | Activate / suspend / reactivate / cancel | Reason required; audited; suspended tenants see a clear notice page |
| SA-05 | Domains | Add custom/alias domain, set primary, verify; reserved slugs blocked |
| SA-06 | Subscriptions | Assign plan, billing cycle, start/end, status (TRIAL, ACTIVE, PAST\_DUE, CANCELLED, EXPIRED), notes; payment recorded manually (no gateway) |
| SA-07 | Metrics | Active tenant count, tenants by status, MRR computed from ACTIVE subscription records (monthly-normalised price), trial conversions, churn — only from actual records |
| SA-08 | Announcements | Create, schedule, target (all / specific tenants / plan), severity, expiry; shown as a banner in tenant apps |
| SA-09 | Rollout flags | Global on/off, percentage, or tenant allow-list for new features (e.g. OCR, voice); used for gradual rollout, never to disable core modules by plan |
| SA-10 | Maintenance mode | Global or per-tenant read-only/maintenance flag with message |
| SA-11 | Health | Status of DB, Redis, storage, Celery queues (depth, failed tasks, worker heartbeats), recent errors, last backup time and result |
| SA-12 | Superadmin users | Separate superadmin accounts with 2FA; all actions in SaaSAuditEvent |
| SA-13 | Break-glass support access | Time-boxed (e.g. 60 min), reason required, owner notified, all actions audited; off by default |

### **9.3 Subscription plan rules**

* A plan defines price, billing period, limits that reflect real cost (e.g. number of outlets, storage GB, OCR pages per month) and support level.  
* Core modules (POS, orders, KOT, menu, inventory, purchases, CRM, staff, expenses, reports) MUST be available on every plan.  
* Usage limits are soft-enforced with clear warnings first; they never block an in-progress bill.  
* MRR \= sum over active subscriptions of (plan price ÷ months in billing period), excluding trials and cancelled records, in INR as Decimal.

## **10\. Functional requirements — core modules**

Ten core modules (A–J) make up the restaurant app; each requirement below is backend-enforced, outlet-scoped where relevant, and has acceptance criteria that become automated tests.

### **A. Owner dashboard**

| ID | Requirement |
| :---- | :---- |
| DASH-01 | KPI cards: gross sales, net sales, total orders (by status), average order value (net sales ÷ settled invoices), low-stock count — for a selected date (default today, Asia/Kolkata) and outlet (or all permitted outlets) |
| DASH-02 | Comparison vs same weekday last week and vs previous period, shown as ↑/↓ % |
| DASH-03 | Sales trend chart: 7 days / 30 days / custom; this period vs previous period |
| DASH-04 | Top-selling items by quantity and by net sales |
| DASH-05 | Payment summary by method (cash, UPI, card, other) and outstanding balances |
| DASH-06 | Order status summary (open, preparing, ready, served, closed, cancelled, voided) |
| DASH-07 | Low-stock and near-expiry alerts linking to Inventory |
| DASH-08 | Recent activity feed (latest orders, voids, refunds, receipts) from audit/events, paginated |
| DASH-09 | Every number carries a label: **Actual** (recorded transactions), **Calculated** (derived from actuals), **Estimated** (projection) or **Allocated** (cost split). Profit is never shown from revenue alone |
| DASH-10 | All aggregates computed with DB aggregation (Sum, Count, TruncDate), cached per tenant+outlet+range for ≤ 60 s and invalidated on invoice settle/void/refund |

Acceptance: dashboard totals equal the sum of the underlying invoices for the same filters in tests; a Manager sees only assigned outlets.

### **B. POS and billing**

| ID | Requirement |
| :---- | :---- |
| POS-01 | Menu grid with search (name, short code) and category filter chips; unavailable items hidden or disabled per outlet |
| POS-02 | Order types: Dine-in (requires table), Takeaway, Delivery (manual entry; no aggregator integration) |
| POS-03 | Table picker showing table status (free, occupied, bill printed/requested); one open order per table by default, merge/transfer table later |
| POS-04 | Cart: add item, choose variant, choose modifiers (min/max rules per group), quantity ±, line note (special instructions), remove line |
| POS-05 | Optional customer attach (search by phone or name, quick-create) |
| POS-06 | Discounts: line or order level, percentage or flat; reason required; limits per role; above-limit needs approval (Section 8.4) |
| POS-07 | Taxes computed by the tax engine (Section 12\) from item tax category and tenant configuration; no hard-coded GST rate |
| POS-08 | Service charge MAY be configured as optional, shown separately, removable at customer request (configurable) |
| POS-09 | "Send to kitchen" places the order and creates KOT(s); later additions create additional KOTs |
| POS-10 | "Generate bill" creates an invoice snapshot (prices, taxes, discounts frozen); further item changes require void/re-bill rules |
| POS-11 | Record one or more payments per invoice: method (Cash, UPI, Card, Other/configurable), amount, reference no., cash tendered and change |
| POS-12 | Invoice status: DRAFT → ISSUED → PARTIALLY\_PAID → PAID; VOIDED; refunds via credit notes |
| POS-13 | Invoice view printable via browser (A4/80 mm CSS), shareable PDF; no printer drivers |
| POS-14 | Invoice history: paginated, filter by date, outlet, status, payment method, cashier, customer; search by invoice no. |
| POS-15 | Every create/settle request carries an Idempotency-Key; replays return the original result (Section 15.4) |
| POS-16 | Invoice numbers are gap-controlled and concurrency-safe (Section 12.4) |
| POS-17 | All money fields are DecimalField(max\_digits=12, decimal\_places=2); quantities DecimalField(12, 3\) |
| POS-18 | Hold/park an order and resume later; open orders visible to other cashiers in the same outlet |

Acceptance: two concurrent settles of the same invoice produce exactly one payment set; 50 parallel invoice creations produce 50 unique, sequential numbers; totals match the tax engine test vectors.

### **C. Orders and kitchen (digital KOT)**

| ID | Requirement |
| :---- | :---- |
| ORD-01 | Central order queue per outlet, paginated, filter by status/type/table/date, search by order no./customer |
| ORD-02 | Lifecycle and transitions exactly as Section 11; invalid transitions return 409 |
| ORD-03 | Each transition writes an OrderStatusEvent (from, to, actor, reason, timestamp) |
| ORD-04 | KOT screen per outlet (optionally per kitchen station, e.g. Tandoor, Chinese, Beverages) showing tickets as cards: order no., table/type, items with modifiers and notes, elapsed time, colour by age |
| ORD-05 | Kitchen moves tickets New → Preparing → Ready; Ready notifies service (on-screen badge \+ optional sound) |
| ORD-06 | Timestamps: placed\_at, accepted\_at, preparing\_at, ready\_at, served\_at, closed\_at for prep-time analytics |
| ORD-07 | Kitchen history view with filters, paginated |
| ORD-08 | Near-real-time updates via short polling (every 5–10 s) in MVP; SSE/WebSocket MAY replace it later (ADR) |
| ORD-09 | Item-level cancel after KOT generates a cancel KOT and needs reason (+ approval per role) |

### **D. Menu management**

| ID | Requirement |
| :---- | :---- |
| MENU-01 | Categories with sort order, active flag |
| MENU-02 | Items: name, short code, description, category, base price, food type (veg / non-veg / egg), tax category, HSN/SAC code (optional), image, active flag, sort order |
| MENU-03 | Variants (e.g. Half/Full, Regular/Large) each with own price |
| MENU-04 | Modifier groups (e.g. Spice level, Add-ons) with min/max selections, options with price deltas; attachable to many items |
| MENU-05 | Outlet-specific availability and optional outlet price override |
| MENU-06 | Quick availability toggle ("86" an item) for Manager/Kitchen; reflected in POS and QR menu immediately |
| MENU-07 | Recipe mapping per item/variant (Section 13\) |
| MENU-08 | Images uploaded to private storage with validation (Section 19); served via signed or public CDN path for the QR menu only |
| MENU-09 | QR digital menu: public, read-only, per outlet URL /\<slug\>/menu/\<outlet-code\>; shows available items, prices (tax-inclusive/exclusive label), veg marks; downloadable QR PNG/PDF from Settings |
| MENU-10 | Price changes are audited and never alter issued invoices |
| MENU-11 | Bulk import/export via CSV with validation report |

### **E. Inventory and purchases**

Full rules are in Section 13\. Requirements:

| ID | Requirement |
| :---- | :---- |
| INV-01 | Ingredients with category, base UoM, purchase UoM \+ conversion, reorder level per outlet, critical level, shelf-life days, track-expiry flag |
| INV-02 | Units of measure and conversions (kg↔g, L↔ml, pack↔pieces, custom per ingredient) |
| INV-03 | Opening stock entry per outlet (creates OPENING movements and lots) |
| INV-04 | Stock in, stock out, adjustment (with reason), transfer between outlets (send \+ receive) |
| INV-05 | Suppliers with GSTIN (optional), contact, payment terms, ingredients supplied |
| INV-06 | Purchase orders: draft → approved → partially received → received / cancelled |
| INV-07 | Goods receipt against PO (or direct), capturing quantity, rate, tax, batch, expiry |
| INV-08 | Vendor invoice records linked to receipts; payment status for supplier dues |
| INV-09 | Stock lots with expiry; FEFO consumption for expiry-tracked items |
| INV-10 | Wastage records with reason (expired, spoiled, preparation error, returned, other) |
| INV-11 | Low-stock and near-expiry alerts (dashboard \+ daily digest) |
| INV-12 | Stock valuation report (weighted average cost in MVP) |
| INV-13 | Recipe-based automatic consumption on order (Section 13.4) and reversal on cancel/void |
| INV-14 | Physical stock count sheets producing adjustment movements with variance report |
| INV-15 | All stock-changing operations use atomic transactions and row locks (select\_for\_update) on the stock balance |

### **F. CRM**

| ID | Requirement |
| :---- | :---- |
| CRM-01 | Customer profile: name, phone (E.164, unique per tenant), email, birthday/anniversary (optional), notes, tags |
| CRM-02 | Order history, visit count, total and average spend, first/last visit — computed from invoices |
| CRM-03 | Feedback records (rating 1–5, comment, source, linked order) |
| CRM-04 | Segments: rule-based (e.g. New \= 1 visit, Regular \= 2–9, VIP \= ≥ 10 visits or spend threshold; Lapsed \= no visit in N days) — thresholds configurable |
| CRM-05 | Consent per channel (SMS, WhatsApp, email) and purpose (transactional, promotional) with source, timestamp, actor; opt-out recorded, never deleted |
| CRM-06 | Phone masked for roles without customers.view\_contact |
| CRM-07 | Data subject requests: export and delete/anonymise a customer (invoices keep anonymised reference) |
| CRM-08 | Basic CRM works without WhatsApp |

### **G. Staff and shifts**

| ID | Requirement |
| :---- | :---- |
| STF-01 | Staff profile (tenant schema) linked to global user via user\_id: display name, phone, role, outlets, employee code, active flag |
| STF-02 | Invite staff by email/phone → membership created on acceptance |
| STF-03 | Role assignment and outlet permissions (Owner/Admin only) |
| STF-04 | Shift templates (e.g. Lunch 11:00–16:00, Evening 16:00–23:00) and weekly roster per outlet |
| STF-05 | Shift records: clock-in/out, status (present, late, on break, absent), notes |
| STF-06 | Cashier shift close (cash drawer summary by method, expected vs counted cash, variance) — recorded, no hardware |
| STF-07 | No payroll, leave or statutory HR in MVP |

### **H. Finance and expenses**

| ID | Requirement |
| :---- | :---- |
| FIN-01 | Expense categories (Rent, Utilities, Salaries-recorded, Gas, Maintenance, Marketing, Misc.) configurable |
| FIN-02 | Daily expenses: date, outlet, category, amount, payment method, paid to, attachment, notes |
| FIN-03 | Collections summary: by method, by cashier, by outlet, by day |
| FIN-04 | Refund summary and credit notes |
| FIN-05 | Food cost % \= cost of recipe consumption ÷ net food sales, only when recipe coverage and purchase costs exist; otherwise show "insufficient data" with coverage % |
| FIN-06 | Any operating profit view is labelled "operating estimate — not audited/statutory" and lists missing cost categories |

### **I. Reports and analytics**

| ID | Report | Filters |
| :---- | :---- | :---- |
| RPT-01 | Daily sales | Date, outlet |
| RPT-02 | Weekly / monthly sales | Period, outlet |
| RPT-03 | Custom date range sales | From/to, outlet, order type |
| RPT-04 | Product-wise sales | Range, outlet, category |
| RPT-05 | Category-wise sales | Range, outlet |
| RPT-06 | Order-type analysis (dine-in/takeaway/delivery) | Range, outlet |
| RPT-07 | Discounts and refunds | Range, outlet, user |
| RPT-08 | Inventory (stock on hand, valuation, movements) | As-of date, outlet, category |
| RPT-09 | Purchases | Range, supplier, outlet |
| RPT-10 | Wastage | Range, reason, outlet |
| RPT-11 | Customers (new vs repeat, top customers, segments) | Range |
| RPT-12 | Expense summary | Range, category, outlet |
| RPT-13 | Tax summary (CGST/SGST/IGST by rate) | Range, outlet |
| RPT-14 | Payment/collection summary | Range, method |

Rules: on-screen reports are paginated and aggregated in the DB; exports to CSV, XLSX and PDF; any export over a configurable size (default 5,000 rows or \> 31 days) runs asynchronously through Celery (Section 16).

### **J. Settings**

| ID | Area | Contents |
| :---- | :---- | :---- |
| SET-01 | Restaurant profile | Legal name, brand name, logo, brand colour, contact, FSSAI no. (optional), GSTIN, registered address, state code |
| SET-02 | Outlets | Name, code, address, state, GSTIN (if different), opening hours, timezone (default Asia/Kolkata), currency INR |
| SET-03 | Tables | Areas/sections, table codes, seats, QR per table (optional) |
| SET-04 | Tax configuration | Tax categories, rates, components, inclusive/exclusive, place-of-supply defaults, effective dates |
| SET-05 | Invoice settings | Series prefix per outlet, financial-year reset, footer text, rounding rule, show/hide service charge |
| SET-06 | Staff permissions | Roles, discount limits, approval thresholds |
| SET-07 | Notifications | Low stock, daily summary, report ready — in-app and email |
| SET-08 | Integrations | WhatsApp provider placeholder (disabled), API keys stored encrypted, webhook secrets |
| SET-09 | Go-live checklist | Menu, tax, invoice series, staff roles, backup confirmation (replaces demo's checklist with real status) |

## **11\. Order lifecycle and KOT rules**

An order moves Draft → Placed → Accepted → Preparing → Ready → Served → Closed; it may be Cancelled only before cooking starts and Voided after that only with an approver, and every move is validated in a service and written as an OrderStatusEvent.

![order lifecycle · 7 main states, 2 exits][image2]

order lifecycle · 7 main states, 2 exits

Takeaway and Delivery orders skip Served (Ready → Closed on handover and payment). Closed means the invoice is fully paid.

### **11.1 Transition table**

| From | To | Who | Side effects |
| :---- | :---- | :---- | :---- |
| Draft | Placed | Cashier, Waiter, Manager | Order number assigned; KOT created; stock consumption posted (configurable: at Placed or at Ready) |
| Draft | Cancelled | Creator, Manager | No stock or KOT effect |
| Placed | Accepted | Kitchen, Manager | accepted\_at |
| Placed / Accepted | Cancelled | Manager (Cashier with reason if within N minutes, configurable) | Cancel KOT; reverse consumption movements |
| Accepted | Preparing | Kitchen | preparing\_at |
| Preparing | Ready | Kitchen | ready\_at; notify service |
| Ready | Served | Waiter, Cashier, Manager | served\_at (dine-in) |
| Served / Ready | Closed | System on full payment | Invoice PAID; table freed |
| Preparing / Ready / Served | Voided | Manager approval required | Reason \+ approver; consumption treated as wastage or reversed per reason (food made vs not made); invoice voided or credit note issued |
| Closed | — | — | Terminal. Corrections only via refund/credit note |

Any other transition returns HTTP 409 invalid\_transition and changes nothing.

### **11.2 KOT rules**

* One KitchenTicket per send-to-kitchen action per station; lines reference OrderItems.  
* Adding items to a placed order creates a new KOT (sequence 2, 3…), never edits a sent one.  
* Item cancel after KOT creates a cancel KOT shown distinctly to the kitchen.  
* KOT shows order no., KOT no., table/type, waiter, items, variants, modifiers, special instructions, time placed and elapsed.  
* Ageing colours by configurable thresholds (default: green \< 10 min, amber 10–20 min, red \> 20 min).  
* Order-level status is derived from its tickets: all tickets Ready → order Ready.

### **11.3 Concurrency**

Transitions lock the order row (select\_for\_update) and check the expected current state; two staff pressing "Ready" at once results in one transition and one 409\.

## **12\. Billing, tax, invoicing and payments (India)**

All tax behaviour is tenant configuration evaluated by one tax engine using Decimal; the platform ships editable templates, not statutory assumptions, and each restaurant's setup MUST be reviewed against its actual GST registration before go-live.

### **12.1 Tax configuration model**

* TaxConfiguration (per tenant, optionally per outlet): registration type (e.g. regular, composition, unregistered — as labels the tenant selects), GSTIN, state code, prices-include-tax flag, effective from/to.  
* TaxCategory (e.g. "Restaurant service", "Packaged goods", "Exempt"): assigned to each menu item.  
* TaxRate per category with components: CGST %, SGST %, IGST %, cess % (all configurable, effective-dated).  
* Place of supply: intra-state → CGST \+ SGST; inter-state → IGST. Default for dine-in/takeaway \= outlet state; overridable per invoice only with permission.  
* No rate is hard-coded. Seed data MAY include clearly labelled "template — verify with your accountant" presets.  
* Composition or unregistered tenants: invoice shows no tax collected, with the configured legend text.

### **12.2 Calculation order (per invoice)**

1. Line gross \= unit price (variant \+ modifiers) × quantity.  
2. Line discounts, then order-level discount allocated pro-rata to lines (allocation rounding remainder goes to the largest line).  
3. Taxable value per line \= discounted line amount (if prices exclude tax) or discounted amount ÷ (1 \+ total rate) (if prices include tax).  
4. Tax per component per line \= taxable value × rate, rounded half-up to 2 decimals per line per component.  
5. Service charge (if enabled) computed on configured base and taxed per its own tax category.  
6. Invoice total \= Σ taxable \+ Σ tax \+ service charge.  
7. Round-off to nearest ₹1 (or configured: none, 0.50, 1.00) using half-up; the difference is stored in round\_off and shown on the invoice.

All arithmetic uses Python Decimal with ROUND\_HALF\_UP; DB columns are numeric(12,2). A tax test-vector suite (inclusive/exclusive, intra/inter-state, discounts, round-off) MUST pass.

### **12.3 Gross/net definitions**

| Term | Definition |
| :---- | :---- |
| Gross sales | Σ line gross before discounts, excluding tax |
| Discounts | Σ line \+ allocated order discounts |
| Net sales | Gross sales − discounts (taxable value), excluding tax and service charge |
| Tax collected | Σ tax components |
| Invoice total | Net sales \+ tax \+ service charge ± round-off |
| Collections | Σ payments received (by method) |
| Refunds | Σ credit notes / refunds issued |
| Outstanding | Invoice total − collections \+ refunds paid out, per invoice |

Reports MUST state which definition each figure uses.

### **12.4 Invoice numbering**

* Series per outlet (e.g. DRV/2026-27/000123), configurable prefix, financial year April–March, reset each FY.  
* Implemented with a InvoiceSeries(outlet, fy, prefix, next\_number) row locked via select\_for\_update inside the settle transaction (not a Python counter, not MAX()+1).  
* Numbers are assigned only when an invoice is issued; drafts have no number, so voided drafts leave no gaps. Issued invoices are never deleted; voids keep their number with VOIDED status.  
* Unique constraint on (series, fy, number).  
* Credit notes use their own series (e.g. DRV-CN/2026-27/000007).  
* Order numbers (KOT/order display) are a separate daily or running sequence per outlet, also DB-locked.

### **12.5 Payments**

* Payment: invoice, method (configurable list; defaults Cash, UPI, Card, Other), amount, reference (UPI txn ID / card last 4 / note), received\_by, received\_at, status.  
* Split payments supported; overpayment only for cash with change recorded.  
* PaymentAllocation links a payment to one or more invoices (supports settling multiple invoices or advance payments later).  
* No gateway: methods are recorded, never processed. UPI QR display MAY show a static tenant UPI ID QR configured in Settings.

### **12.6 Voids and refunds**

* Void: only for invoices with no settled payments, or with all payments reversed same day; reason \+ approver; reverses stock per Section 13\.  
* Refund: creates a CreditNote (full or partial, by line or amount) with tax reversal mirroring the original invoice; payout method recorded; approval required.  
* Refunds never edit the original invoice.

### **12.7 Idempotency**

Clients send Idempotency-Key (UUID) on order place, invoice issue, payment record, void and refund. The server stores (key, user, endpoint, request hash, response) for 24 h; a replay with the same hash returns the stored response, a different hash returns 422\.

## **13\. Inventory ledger, recipes and purchases**

Stock is an append-only ledger of StockMovement rows per outlet, ingredient and lot; the on-hand balance is a locked, derived StockBalance row updated in the same transaction, never a quantity typed into a field.

### **13.1 Units of measure**

* UnitOfMeasure: code, name, dimension (mass, volume, count), factor to base (g, ml, piece).  
* Each ingredient has a base unit; all ledger quantities are stored in base units as Decimal(14,3).  
* IngredientUnitConversion for ingredient-specific units (e.g. 1 crate tomato \= 20 kg; 1 tray egg \= 30 pcs).  
* Conversions across dimensions are rejected unless an ingredient-specific conversion exists.

### **13.2 Movement types**

| Type | Sign | Source document | Approval |
| :---- | :---- | :---- | :---- |
| OPENING | \+ | Opening stock entry | Admin/Inventory |
| PURCHASE\_RECEIPT | \+ | Goods receipt line | Inventory (PO approved by Manager) |
| TRANSFER\_OUT / TRANSFER\_IN | − / \+ | Stock transfer (send/receive) | Inventory at both outlets |
| SALE\_CONSUMPTION | − | Order item via recipe | Automatic |
| CONSUMPTION\_REVERSAL | \+ | Cancel/void when food not prepared | Automatic |
| WASTAGE | − | Wastage record | Inventory/Kitchen; Manager above threshold |
| ADJUSTMENT\_IN / ADJUSTMENT\_OUT | \+ / − | Stock count or manual adjustment (reason required) | Manager above threshold |
| RETURN\_TO\_SUPPLIER | − | Supplier return | Manager |

Each movement stores: outlet, ingredient, lot (nullable), quantity (base unit), unit cost, value, movement type, reference type \+ id, reason, actor, timestamp. Movements are immutable; corrections are new reversing movements.

### **13.3 Transactions and locking**

* Every posting runs in transaction.atomic(), locks the StockBalance(outlet, ingredient) row (and lot row if any) with select\_for\_update, in a consistent order (ingredient id ascending) to avoid deadlocks.  
* Negative stock: configurable per tenant — BLOCK (reject sale/wastage) or ALLOW\_WITH\_ALERT (default for sales so service is never blocked; raises a negative-stock alert).  
* A DB check constraint prevents negative lot quantities.  
* Concurrency test: 100 parallel consumptions of the same ingredient produce the exact expected balance.

### **13.4 Recipes and consumption**

* Recipe per menu item (and optionally per variant), with yield; RecipeIngredient lines: ingredient, quantity, unit, wastage % allowance.  
* Modifiers MAY have their own recipe lines (e.g. extra cheese).  
* Consumption trigger is configurable per tenant: at order Placed (default) or at Ready.  
* Consumption picks lots FEFO (first expiry, first out) for expiry-tracked ingredients, otherwise FIFO.  
* Cancel before preparation → CONSUMPTION\_REVERSAL. Void after preparation → user chooses "food made" (convert to WASTAGE with reason) or "not made" (reversal).  
* Items without a recipe are allowed but flagged; recipe coverage % is shown on food-cost reports.

### **13.5 Lots and expiry**

* StockLot: outlet, ingredient, batch no., received date, expiry date, quantity received, quantity remaining, unit cost, source receipt line.  
* Near-expiry alert window per ingredient (default 2 days); expired lots flagged and suggested for wastage (never auto-wasted).

### **13.6 Purchasing flow**

1. Inventory Manager creates a PurchaseOrder (supplier, outlet, lines: ingredient, qty, purchase unit, expected rate, tax).  
2. Manager/Owner approves (above configured value).  
3. GoodsReceipt records actual qty, rate, batch, expiry per line; partial receipts allowed; posting creates lots \+ PURCHASE\_RECEIPT movements atomically.  
4. VendorInvoice captures supplier invoice no., date, taxable value, taxes, total, attachment; matched to receipts (2-way: PO vs receipt; 3-way with invoice where present). Mismatches are shown, not auto-fixed.  
5. Supplier payments recorded against vendor invoices (status unpaid/partial/paid).

### **13.7 Valuation**

* MVP method: moving weighted average cost per outlet \+ ingredient, updated on each receipt.  
* Consumption and wastage are valued at the current weighted average (lot cost MAY be used later; ADR).  
* Stock value \= Σ balance × weighted average cost, as of a date, computed from the ledger.  
* Reports label valuation as "Calculated (weighted average)".

### **13.8 Reorder**

* Reorder level and critical level per outlet \+ ingredient (replaces the demo's hard-coded 50% rule).  
* Low-stock list and a suggested PO draft (quantity to reorder \= reorder level × configurable multiplier − on hand); suggestions only.

## **14\. Data model and data dictionary**

The model has 10 public-schema entities and about 40 tenant-schema entities; there are no cross-schema foreign keys, money is numeric(12,2), quantities are numeric(14,3), and constraints enforce invariants wherever the database can.

### **14.1 Conventions**

* Primary keys: BigAutoField internally \+ public\_id UUID (unique, indexed) exposed in APIs and URLs.  
* Every tenant table has created\_at, updated\_at (timestamptz, stored UTC, displayed Asia/Kolkata), created\_by\_id (user id value, not FK).  
* Soft delete (is\_active / archived\_at) for master data (items, ingredients, suppliers, customers); transactional records are never deleted.  
* on\_delete=PROTECT for references from transactions to master data; CASCADE only for owned child lines (e.g. OrderItem → Order while in Draft).  
* Enumerations as TextChoices; status columns indexed.  
* Outlet-scoped tables carry outlet\_id and a composite index (outlet\_id, created\_at) or (outlet\_id, status).

### **14.2 Public schema**

| Entity | Key fields | Constraints / indexes |
| :---- | :---- | :---- |
| Client (tenant, TenantMixin) | schema\_name, name, slug, status, owner\_user\_id, city, state, created\_on, auto\_create\_schema | unique slug, unique schema\_name; index status |
| Domain (DomainMixin) | domain, tenant FK, is\_primary, verified\_at | unique domain; one primary per tenant (partial unique) |
| User | public\_id, email, phone, full\_name, password, is\_active, is\_platform\_superadmin, last\_login, mfa\_enabled | unique lower(email); unique phone (nullable) |
| TenantMembership | user FK, tenant FK, role, status (invited/active/suspended/removed), outlet\_ids (JSON) or MembershipOutlet child, invited\_by, joined\_at | unique (user, tenant); index (tenant, status) |
| SubscriptionPlan | code, name, price (Decimal), billing\_period\_months, limits (JSON), is\_active | unique code |
| Subscription | tenant FK, plan FK, status, start\_date, end\_date, trial\_end, price\_override, notes | index (tenant, status); at most one ACTIVE per tenant (partial unique) |
| ProvisioningEvent | tenant FK, step, status, message, task\_id, created\_at | index (tenant, created\_at) |
| PlatformAnnouncement | title, body, severity, audience (all/tenants/plans), starts\_at, ends\_at | index starts\_at |
| FeatureRolloutFlag | key, enabled, percentage, tenant\_allowlist, description | unique key |
| SaaSAuditEvent | actor\_user\_id, action, target\_type, target\_id, tenant\_id, data (JSON), ip, created\_at | append-only; index (tenant\_id, created\_at) |

### **14.3 Tenant schema — setup and menu**

| Entity | Key fields | Constraints / indexes |
| :---- | :---- | :---- |
| RestaurantProfile (singleton) | legal\_name, brand\_name, logo, brand\_color, gstin, address, state\_code, fssai\_no, currency (INR), timezone | single row enforced |
| Outlet | code, name, address, state\_code, gstin, phone, opening\_hours (JSON), timezone, is\_active | unique code |
| RestaurantTable | outlet FK, area, code, seats, status, qr\_token | unique (outlet, code) |
| TaxConfiguration / TaxCategory / TaxRate | see Section 12.1; rate components, effective\_from/to | no overlapping effective ranges per category |
| InvoiceSeries | outlet FK, kind (invoice/credit\_note), fy, prefix, next\_number | unique (outlet, kind, fy) |
| MenuCategory | name, sort\_order, is\_active | unique name |
| MenuItem | category FK, name, short\_code, description, food\_type, base\_price, tax\_category FK, hsn\_sac, image\_doc FK, is\_active, sort\_order | unique short\_code; index (category, is\_active) |
| MenuItemVariant | item FK, name, price, is\_default | unique (item, name) |
| ModifierGroup / ModifierOption | name, min\_select, max\_select / group FK, name, price\_delta | check min ≤ max |
| MenuItemModifierGroup | item FK, group FK, sort\_order | unique (item, group) |
| OutletMenuItem | outlet FK, item FK, is\_available, price\_override | unique (outlet, item) |

### **14.4 Tenant schema — orders, kitchen, billing**

| Entity | Key fields | Constraints / indexes |
| :---- | :---- | :---- |
| Order | outlet FK, order\_no, order\_type, table FK, customer FK, status, waiter\_user\_id, placed\_at … closed\_at, notes, idempotency\_key | unique (outlet, order\_no, business\_date); index (outlet, status), (outlet, placed\_at) |
| OrderItem | order FK, menu\_item FK, variant FK, name\_snapshot, unit\_price, quantity, modifiers\_snapshot (JSON), line\_discount, notes, status (active/cancelled), kot FK | check quantity \> 0 |
| OrderStatusEvent | order FK, from\_status, to\_status, actor\_user\_id, approver\_user\_id, reason, created\_at | index (order, created\_at) |
| KitchenTicket | order FK, outlet FK, station, kot\_no, kind (new/cancel), status, created\_at, ready\_at | unique (order, kot\_no); index (outlet, status, created\_at) |
| Invoice | outlet FK, order FK, series FK, fy, number, invoice\_no (display), status, customer snapshot, gross, discount, taxable, cgst, sgst, igst, cess, service\_charge, round\_off, total, amount\_paid, place\_of\_supply, issued\_at, voided\_at, void\_reason | unique (series, fy, number); check total \= taxable \+ taxes \+ service\_charge \+ round\_off |
| InvoiceLine | invoice FK, order\_item FK, description, hsn\_sac, qty, unit\_price, discount, taxable, tax components, total | — |
| Payment | outlet FK, method, amount, reference, received\_by\_user\_id, received\_at, status, idempotency\_key | check amount \> 0; index (outlet, received\_at, method) |
| PaymentAllocation | payment FK, invoice FK, amount | Σ allocations ≤ payment.amount (service-enforced \+ test) |
| CreditNote / CreditNoteLine | invoice FK, series, number, reason, amounts, approver\_user\_id, refund\_method | unique (series, fy, number) |
| IdempotencyRecord | key, user\_id, endpoint, request\_hash, response\_status, response\_body, expires\_at | unique (key, user\_id, endpoint) |

### **14.5 Tenant schema — inventory and purchasing**

| Entity | Key fields | Constraints / indexes |
| :---- | :---- | :---- |
| UnitOfMeasure | code, name, dimension, factor\_to\_base | unique code |
| Ingredient | name, category, base\_uom FK, purchase\_uom FK, track\_expiry, shelf\_life\_days, is\_active | unique name |
| IngredientUnitConversion | ingredient FK, uom FK, factor | unique (ingredient, uom) |
| OutletIngredientSetting | outlet FK, ingredient FK, reorder\_level, critical\_level, par\_level | unique (outlet, ingredient) |
| StockBalance | outlet FK, ingredient FK, quantity, avg\_cost, updated\_at | unique (outlet, ingredient) |
| StockLot | outlet FK, ingredient FK, batch\_no, received\_on, expiry\_date, qty\_received, qty\_remaining, unit\_cost, receipt\_line FK | check qty\_remaining ≥ 0; index (outlet, ingredient, expiry\_date) |
| StockMovement | outlet FK, ingredient FK, lot FK, movement\_type, quantity, unit\_cost, value, reference\_type, reference\_id, reason, actor\_user\_id, created\_at | append-only; index (outlet, ingredient, created\_at), (reference\_type, reference\_id) |
| Recipe / RecipeIngredient | menu\_item FK, variant FK, yield\_qty / recipe FK, ingredient FK, quantity, uom FK, wastage\_pct | unique (menu\_item, variant) |
| WastageRecord | outlet FK, ingredient FK, lot FK, quantity, reason, notes, recorded\_by, approved\_by | — |
| StockTransfer / StockTransferLine | from\_outlet, to\_outlet, status (draft/sent/received/cancelled) / ingredient, qty\_sent, qty\_received | check from ≠ to |
| StockCount / StockCountLine | outlet, status, counted\_at / ingredient, system\_qty, counted\_qty, variance | — |
| Supplier | name, gstin, contact\_name, phone, email, address, payment\_terms\_days, is\_active | unique name |
| PurchaseOrder / PurchaseOrderLine | supplier FK, outlet FK, po\_no, status, expected\_date, approved\_by / ingredient, qty, uom, rate, tax\_rate | unique po\_no |
| GoodsReceipt / GoodsReceiptLine | po FK (nullable), supplier, outlet, received\_at / ingredient, qty, uom, rate, batch\_no, expiry\_date | — |
| VendorInvoice / VendorInvoiceLine | supplier FK, invoice\_no, invoice\_date, taxable, taxes, total, payment\_status, document FK, ocr\_extraction FK | unique (supplier, invoice\_no) |
| SupplierPayment | vendor\_invoice FK, amount, method, paid\_at | — |

### **14.6 Tenant schema — CRM, staff, finance, reports, documents, audit**

| Entity | Key fields | Constraints / indexes |
| :---- | :---- | :---- |
| Customer | name, phone\_e164, email, birthday, anniversary, tags, notes, first\_visit\_at, last\_visit\_at, visit\_count, total\_spend (cached, recomputable) | unique phone\_e164 (nullable) |
| CustomerConsent | customer FK, channel, purpose, status (granted/withdrawn), source, captured\_by, captured\_at | index (customer, channel, purpose) |
| Feedback | customer FK, order FK, rating, comment, source | check 1 ≤ rating ≤ 5 |
| StaffProfile | user\_id (global), display\_name, employee\_code, phone, outlets (M2M), is\_active | unique user\_id; unique employee\_code |
| ShiftTemplate / Shift / ShiftRecord | outlet, name, start, end / staff, date, template / clock\_in, clock\_out, status | — |
| CashierSession | outlet, user\_id, opened\_at, closed\_at, opening\_cash, expected\_by\_method (JSON), counted\_cash, variance | — |
| ExpenseCategory / Expense | name / outlet, category, date, amount, method, paid\_to, document FK, notes | index (outlet, date) |
| ReportExportJob | report\_type, params (JSON), format, status (QUEUED/RUNNING/COMPLETED/FAILED/EXPIRED), requested\_by, storage\_key, row\_count, error, started\_at, finished\_at, expires\_at | index (requested\_by, created\_at) |
| UploadedDocument | kind, storage\_key, original\_name, content\_type, size\_bytes, sha256, uploaded\_by, scan\_status | unique storage\_key |
| OCRExtraction | document FK, status, engine, raw\_text, fields (JSON), lines (JSON), confidence, reviewed\_by, reviewed\_at, applied\_at | — |
| TenantAuditEvent | actor\_user\_id, role, outlet\_id, action, object\_type, object\_id, changes (JSON), ip, user\_agent, request\_id, created\_at | append-only; index (created\_at), (object\_type, object\_id) |
| IntegrationConfig | provider, is\_enabled, settings (encrypted JSON), webhook\_secret (encrypted) | unique provider |

### **14.7 Key relationships (ERD summary)**

* Client 1–N Domain; Client 1–N Subscription; User N–N Client via TenantMembership (all public).  
* Outlet 1–N Table, Order, Invoice, StockBalance, StockLot, StockMovement, Expense, KitchenTicket.  
* MenuCategory 1–N MenuItem 1–N Variant; MenuItem N–N ModifierGroup; MenuItem 1–1 Recipe 1–N RecipeIngredient N–1 Ingredient.  
* Order 1–N OrderItem; Order 1–N KitchenTicket; Order 1–N OrderStatusEvent; Order 1–1 Invoice (one active invoice; split bills later).  
* Invoice 1–N InvoiceLine; Invoice N–N Payment via PaymentAllocation; Invoice 1–N CreditNote.  
* Supplier 1–N PurchaseOrder 1–N GoodsReceipt 1–N StockLot; VendorInvoice N–N GoodsReceipt.  
* Customer 1–N Order, Feedback, CustomerConsent.  
* UploadedDocument 1–N OCRExtraction; ReportExportJob → storage object key.

A rendered ERD (docs/DATABASE\_ERD.md, Mermaid erDiagram) MUST be produced in Milestone 0 and kept in sync with migrations.

## **15\. REST API contract (/api/v1/)**

All endpoints are versioned under /api/v1/, resolved to a tenant by hostname, documented in OpenAPI, paginated on every list, and return one consistent error shape; complex operations are explicit action endpoints backed by service functions.

### **15.1 Endpoint groups**

| Group | Base path | Main endpoints (methods) |
| :---- | :---- | :---- |
| Health | /api/v1/health/ | GET live, GET ready (DB, Redis, storage) — no auth, no tenant data |
| Auth | /api/v1/auth/ | GET csrf, POST login, POST logout, GET me, POST password/reset, POST password/reset/confirm, POST password/change |
| Tenant context | /api/v1/tenant/ | GET context (profile, branding, outlets user may access, permissions, feature flags, announcements) |
| Outlets | /api/v1/outlets/ | CRUD; /{id}/tables/ CRUD |
| Dashboard | /api/v1/dashboard/ | GET summary, GET sales-trend, GET top-items, GET payments, GET alerts, GET activity |
| Menu | /api/v1/menu/ | categories/, items/, items/{id}/variants/, modifier-groups/, items/{id}/availability (PATCH), import (POST CSV) |
| Public menu | /api/v1/public/menu/{outlet\_code}/ | GET — no auth, read-only, cached, rate-limited |
| Orders / POS | /api/v1/orders/ | GET list, POST (draft), GET/PATCH {id}, POST {id}/items/, POST {id}/place, POST {id}/transition, POST {id}/cancel, POST {id}/void |
| Kitchen | /api/v1/kitchen/ | GET tickets?outlet\&status\&station, POST tickets/{id}/status, GET history |
| Billing | /api/v1/invoices/ | POST (issue from order), GET list, GET {id}, GET {id}/pdf, POST {id}/payments, POST {id}/void, POST {id}/credit-notes |
| Payments | /api/v1/payments/ | GET list (filters), GET {id} |
| Inventory | /api/v1/inventory/ | ingredients/, uoms/, balances/, movements/ (GET), adjustments/, transfers/, wastage/, counts/, lots/, recipes/, alerts/ |
| Suppliers / purchases | /api/v1/purchasing/ | suppliers/, purchase-orders/ (+ approve, cancel), goods-receipts/ (+ post), vendor-invoices/, supplier-payments/ |
| Customers | /api/v1/customers/ | CRUD, {id}/orders/, {id}/consents/, {id}/feedback/, segments/, {id}/export, {id}/anonymise |
| Staff | /api/v1/staff/ | members/, invitations/, shift-templates/, shifts/, shift-records/, cashier-sessions/ |
| Expenses | /api/v1/expenses/ | categories/, expenses/ |
| Reports | /api/v1/reports/ | GET {report\_key} (paginated, on-screen), POST exports/ (create job), GET exports/{id}, GET exports/{id}/download (returns short-lived signed URL) |
| Documents | /api/v1/documents/ | POST uploads/ (validated), GET {id}, POST {id}/ocr, GET ocr/{id}, POST ocr/{id}/approve |
| Settings | /api/v1/settings/ | profile, tax/, invoice-series/, roles/, notifications, integrations/ |
| Audit | /api/v1/audit/events/ | GET (cursor-paginated, filters) |
| Superadmin | /api/v1/superadmin/ (admin host only) | tenants/ (+ provision, suspend, activate), domains/, plans/, subscriptions/, metrics/, announcements/, flags/, health/, audit/ |

### **15.2 Conventions**

* JSON, snake\_case; IDs are public\_id UUIDs; money as decimal strings ("280.00"), never floats; timestamps ISO 8601 with offset.  
* Filters via query params (?outlet=\&status=\&date\_from=\&date\_to=\&search=\&ordering=); django-filter.  
* Outlet scoping: if the user has one outlet it is implied; otherwise outlet is required for outlet-scoped writes and validated.  
* State changes use action endpoints (/place, /transition, /void) rather than raw PATCH of status.  
* ETag/If-Match or version field on master data edits to prevent lost updates (SHOULD).

### **15.3 Pagination (mandatory)**

| List | Paginator | Default / max page size |
| :---- | :---- | :---- |
| Orders, invoices, payments, customers, ingredients, purchases, staff, expenses, menu items | PageNumberPagination | 25 / 100 |
| Stock movements, audit events, kitchen history, activity feed | CursorPagination on (created\_at, id) | 50 / 200 |
| Superadmin tenants | PageNumberPagination | 25 / 100 |

page\_size above max is clamped to max. No list endpoint returns an unbounded result. Tests MUST prove ?page\_size=100000 returns at most the max and that no list view lacks a paginator (a test iterates over all registered list routes).

### **15.4 Idempotency**

Header Idempotency-Key: \<uuid\> is required on orders/{id}/place, invoices POST, invoices/{id}/payments, void, credit-notes, goods-receipts/{id}/post, exports/. Behaviour per Section 12.7. Missing key → 400 on these endpoints.

### **15.5 Error format**

{  
  "error": {  
    "code": "invalid\_transition",  
    "message": "Order cannot move from CLOSED to PREPARING.",  
    "details": {"field\_errors": {}},  
    "request\_id": "01J..."  
  }  
}

| HTTP | Codes (examples) |
| :---- | :---- |
| 400 | validation\_error, idempotency\_key\_required |
| 401 | not\_authenticated, session\_tenant\_mismatch |
| 403 | permission\_denied, outlet\_forbidden, approval\_required |
| 404 | not\_found (also for other tenants' IDs — never 403, to avoid confirming existence) |
| 409 | invalid\_transition, concurrent\_update, insufficient\_stock |
| 422 | idempotency\_key\_reused |
| 423 | tenant\_suspended, maintenance\_mode |
| 429 | throttled (with Retry-After) |

### **15.6 Throttling**

DRF throttles backed by Redis cache, keys include tenant schema: anonymous (public menu, login) per IP; authenticated per user; stricter scopes for login, password\_reset, exports, uploads, ocr. Proxy-level rate limits add a coarse outer layer.

### **15.7 OpenAPI**

drf-spectacular generates /api/v1/schema/; Swagger/Redoc UI enabled in development and restricted to staff in production. The frontend's TypeScript types are generated from this schema (openapi-typescript) in CI so client and server cannot drift. docs/API\_CONTRACT.md summarises groups and conventions.

## **16\. Background processing: Redis and Celery**

Redis is a disposable helper (broker, cache, throttles, short locks) and PostgreSQL stays the source of truth; every tenant task receives a validated tenant schema, sets its own schema context, and is enqueued only after the database transaction commits.

### **16.1 Redis responsibilities**

| Use | Key pattern | TTL / notes |
| :---- | :---- | :---- |
| Celery broker | (Celery-managed) | Separate Redis DB index from cache |
| Result backend (optional) | (Celery-managed) | Results expire in 24 h; job state lives in Postgres (ReportExportJob, OCRExtraction) |
| Cache | t:\<schema\>:\<area\>:\<hash\> | Dashboard ≤ 60 s; tenant context ≤ 5 min; public menu ≤ 5 min; invalidated on writes |
| DRF throttling | throttle:\<scope\>:\<schema\>:\<ident\> | Per scope |
| Short locks | lock:\<schema\>:\<resource\> | Seconds; only for de-duplicating scheduled jobs, never for money/stock correctness (DB locks do that) |
| Sessions (if Redis-backed) | session:\<key\> | Matches session timeout; otherwise DB sessions |

Loss of Redis MUST NOT lose business data; on Redis restart, caches rebuild and queued tasks are re-derivable from DB job rows (a sweeper re-enqueues QUEUED jobs older than N minutes).

### **16.2 Queues and tasks**

| Queue | Tasks | Concurrency guidance |
| :---- | :---- | :---- |
| ocr | Invoice OCR, menu digitization | Low (CPU/IO heavy); time limit 5 min |
| reports | Report generation, XLSX/CSV/PDF exports, CA export | Low–medium; time limit 15 min |
| notifications | Emails (password reset, invites, report ready), later WhatsApp | Medium; rate-limited |
| maintenance | Provisioning, expiry/low-stock digests, idempotency cleanup, export expiry, retention jobs | Low |
| default | Small misc. tasks | Medium |

Celery Beat schedules (Asia/Kolkata): daily low-stock \+ near-expiry digest per tenant (e.g. 09:00), end-of-day owner summary (e.g. 23:30, configurable), hourly expired-export cleanup, daily idempotency-record purge, nightly wastage/expiry analysis (Milestone 7). Beat iterates active tenants and enqueues one task per tenant.

### **16.3 Tenant-aware task contract**

@shared\_task(bind=True, queue="reports", autoretry\_for=(TransientError,),  
             retry\_backoff=True, retry\_backoff\_max=600, max\_retries=5, acks\_late=True)  
def generate\_export(self, schema\_name: str, job\_id: str):  
    tenant \= Client.objects.get(schema\_name=schema\_name, status="ACTIVE")  \# validate  
    with tenant\_context(tenant):  
        job \= ReportExportJob.objects.select\_for\_update(skip\_locked=True)...  
        \# idempotent: return if job already COMPLETED  
        ...  
    \# connection/search\_path reset on exit

* Payload carries only schema\_name \+ record IDs, never tenant data or user-supplied tenant IDs from the browser; the API derives schema\_name from request.tenant.  
* Workers MUST NOT assume request middleware context; each task opens tenant\_context and resets to public on exit (also in task\_postrun/failure handlers).  
* Idempotency: tasks check job status before work and write results atomically.  
* Bounded retries with exponential backoff; permanent failures mark the job FAILED with an error code.  
* Enqueue with transaction.on\_commit(lambda: task.delay(...)) so workers never see uncommitted rows.  
* Task IDs and status persisted in DB rows for user-visible tracking.  
* A test proves a task given tenant A's schema cannot read tenant B's job ID (returns not found).

### **16.4 CA / report export workflow**

1. User requests a report export (type, filters, format).  
2. API validates permission, outlet scope and tenant.  
3. Create ReportExportJob with status QUEUED (and idempotency key).  
4. Enqueue the Celery task on transaction commit.  
5. Worker validates the tenant and sets schema context.  
6. Fetch authorised data in bounded batches (e.g. iterator(chunk\_size=2000), keyset pagination).  
7. Generate XLSX (openpyxl write-only mode), CSV or PDF.  
8. Upload to private object storage at tenants/\<schema\>/exports/\<job\_public\_id\>/\<file\>.  
9. Mark job COMPLETED (row count, size, checksum) or FAILED (error); notify the user in-app/email.  
10. Download endpoint re-checks permission and tenant, then returns a pre-signed URL valid for ≤ 5 minutes; the file itself expires (e.g. 7 days) and is deleted by the cleanup task.

### **16.5 Monitoring**

* Queue depth, task latency, failure rate and worker heartbeats exposed to the Superadmin health page (e.g. via Flower in internal network only, or Celery events → metrics).  
* Worker concurrency limits and prefetch\_multiplier=1 for long tasks; per-queue worker processes in Compose.

## **17\. Frontend architecture and UX**

The frontend is a Next.js App Router app in strict TypeScript and Tailwind that rebuilds the Desi Rasoi demo as reusable, tenant-branded components, talks to Django only through one typed API client, and treats subdomain routing as presentation, never security.

### **17.1 Route map**

| Host | Route | Screen | Roles |
| :---- | :---- | :---- | :---- |
| tenant | /login, /forgot-password, /reset-password/\[token\] | Auth | Public |
| tenant | / → /overview | Owner dashboard | Owner, Admin, Manager |
| tenant | /orders, /orders/\[id\] | Order queue \+ detail | Cashier, Waiter, Manager+ |
| tenant | /pos | POS & billing | Cashier, Waiter, Manager+ |
| tenant | /kitchen | Full-screen KOT board | Kitchen, Manager+ |
| tenant | /invoices, /invoices/\[id\] | Invoice history \+ printable view | Cashier, Manager+ |
| tenant | /inventory/\* (stock, movements, wastage, counts, transfers, recipes) | Inventory | Inventory, Manager+ |
| tenant | /purchasing/\* (suppliers, POs, receipts, vendor invoices) | Purchases | Inventory, Manager+ |
| tenant | /menu/\* (items, categories, modifiers, availability, QR) | Menu management | Admin+, Manager (availability) |
| tenant | /customers, /customers/\[id\] | CRM | Cashier (lookup), Manager+ |
| tenant | /staff/\* (members, roster, shifts) | Staff & shifts | Manager+ |
| tenant | /expenses | Expenses | Manager+, Inventory |
| tenant | /reports/\*, /reports/exports | Reports & exports | per Section 8.3 |
| tenant | /settings/\* | Settings | Owner, Admin |
| tenant | /menu-public/\[outlet\] (served at /menu/\<outlet\> via rewrite) | Public QR menu | Public |
| admin | /tenants, /tenants/\[id\], /subscriptions, /announcements, /flags, /health, /audit | Superadmin | Platform Superadmin |

Proxy/Middleware: parse host → admin \| tenant slug \| apex; rewrite to (superadmin), (tenant) or (marketing) route groups; redirect unauthenticated users to /login for UX only. The API still enforces everything.

### **17.2 Project structure**

* app/ — route groups (tenant), (superadmin), (public); layouts, loading.tsx, error.tsx, not-found.tsx per segment.  
* components/ui/ — design-system primitives: Button, Input, Select, Card, StatCard, Badge/StatusPill, Table (server-paginated), Tabs, Dialog, Drawer, Toast, EmptyState, Skeleton, Toggle, Pagination, DateRangePicker, MoneyText.  
* components/layout/ — AppShell, Sidebar (grouped nav: Workspace / Relationships / Insights), Topbar (breadcrumb, outlet switcher, date, user menu), MobileNav drawer.  
* features/\<module\>/ — screens, hooks and module components (pos, orders, kitchen, inventory, menu, customers, staff, reports, settings, superadmin).  
* lib/api/ — centralized client: base fetch wrapper (credentials include, CSRF header, Idempotency-Key helper, error normalisation to the Section 15.5 shape, 401 → login redirect), generated OpenAPI types, per-module services.  
* lib/format/ — INR (Intl.NumberFormat('en-IN', {style:'currency', currency:'INR'})) and Asia/Kolkata date helpers; money arithmetic on the client is display-only (server totals are authoritative).  
* hooks/ — data fetching with TanStack Query (cache, retries, polling for KOT/orders), permission hook useCan('orders.void').  
* types/ — generated API types \+ UI types.

### **17.3 Design system**

* Tailwind theme tokens from Section 5.5 (ink, muted, line, paper, green, green2, mint, lime, sidebar, orange, red, blue; radii 16/10/9; card shadow; Inter).  
* Tenant branding: name, logo/initial, accent colour from /tenant/context, applied as CSS variables; contrast checked (fallback to default green if accent fails 4.5:1).  
* Status colours: New \= blue, Preparing \= orange, Ready \= green, Completed/Closed \= grey, Cancelled/Voided \= red; never colour alone — always text label.  
* Remove demo-only elements ("Interactive demo" tag, sample-data footers); keep the helpful explanatory footers as real help text where accurate.

### **17.4 Screen requirements (beyond the demo)**

* **POS:** keyboard shortcuts on desktop (search focus, qty, send to kitchen); large touch targets on tablet; persistent cart per order on server (no data lost on refresh); offline is not supported in MVP — show a clear "connection lost, not saved" banner and retry with the same idempotency key.  
* **Kitchen board:** full-screen, auto-refresh, large type, ageing colours, one-tap status change, sound toggle.  
* **Tables:** server-side pagination, sort and filters; never load whole tables; URL reflects filters.  
* **Forms:** labelled inputs, inline validation from API field errors, disabled submit while pending, confirmation dialogs for destructive or financial actions.  
* **States:** every data view has loading skeleton, empty state with next action, error state with retry and request ID.  
* **Responsive:** breakpoints mirroring the demo (≤ 1050 px, ≤ 760 px); sidebar becomes a drawer on mobile.  
* **Accessibility:** WCAG 2.1 AA target — semantic landmarks, focus visible, keyboard navigable, ARIA for dialogs/toasts, 4.5:1 text contrast, prefers-reduced-motion respected.  
* **i18n:** all strings through a message catalogue (English MVP, Hindi next).  
* **Performance:** route-level code splitting; images optimised; target LCP \< 2.5 s on a mid-range Android over 4G for the dashboard (to be measured, not assumed).

### **17.5 Security in the frontend**

* No secrets in frontend code or NEXT\_PUBLIC\_\* variables beyond public URLs.  
* Session cookie is HttpOnly; JS never reads auth tokens.  
* Render user content as text (no dangerouslySetInnerHTML); strict Content Security Policy from the proxy.  
* Feature visibility from /tenant/context permissions is cosmetic; every action still handles 403\.

## **18\. Advanced differentiating features (Milestone 7\)**

These six features start only after the core transactional modules are stable, sit behind rollout flags, and never change stock, purchases, prices or the published menu without explicit human approval.

### **18.1 AI invoice scanner**

| ID | Requirement |
| :---- | :---- |
| OCR-01 | Upload vendor invoice photo (JPEG/PNG/HEIC) or PDF (≤ 10 MB, ≤ 10 pages) via validated upload |
| OCR-02 | Celery ocr queue extracts: supplier, invoice number, invoice date, item descriptions, quantities, units, rates, tax values (CGST/SGST/IGST), total |
| OCR-03 | Each field and line carries a confidence score (0–1) |
| OCR-04 | Match supplier by GSTIN/name; match lines to ingredients by alias table \+ fuzzy match, with match confidence |
| OCR-05 | Review screen: image beside editable extracted fields; low-confidence values highlighted; arithmetic checks (qty × rate, Σ lines vs total) |
| OCR-06 | Nothing posts until a user with purchasing.receive approves; approval creates a draft VendorInvoice/GoodsReceipt that then follows the normal posting flow |
| OCR-07 | Fields below a configurable threshold (default 0.85) cannot be auto-accepted; must be confirmed individually |
| OCR-08 | Learned aliases ("Amul Paneer 1kg" → Paneer) saved per tenant on approval |
| OCR-09 | Engine is pluggable (e.g. Tesseract/open-source baseline vs a cloud document AI); choice made by measured accuracy on a sample set of real Indian vendor invoices, recorded in an ADR; tenant data never used to train third-party models without consent |

### **18.2 AI menu digitization**

* Upload a paper menu image; extract categories, item names, prices (and variants like Half/Full where present).  
* Output is a draft import shown in a review grid; user edits, de-duplicates against existing items, assigns tax categories, then approves.  
* Only approved rows are created; nothing is published to POS/QR menu until approval.

### **18.3 Voice-assisted billing**

* Push-to-talk on POS; staff say e.g. "2 Paneer Tikka on Table 4".  
* Speech-to-text (browser Web Speech API where available or a server STT provider) in Hindi and English; Hinglish (code-mixed) capability to be evaluated on a recorded test set before claims are made.  
* Parser maps text → candidate items (fuzzy match against menu names \+ tenant aliases), quantities (digits and Hindi number words), table, order type, modifiers.  
* Shows a parsed preview with confidence; staff confirm or edit before items enter the cart; it never places an order by itself.  
* Audio is not stored by default; if stored for quality, only with tenant opt-in and retention limits.

### **18.4 Smart wastage and expiry insights**

* Nightly analysis of lots near expiry, slow-moving ingredients and items (sales velocity vs stock), and wastage trends.  
* Suggestions: use-first lists for the kitchen, slow-moving items, possible combo/discount ideas.  
* All suggestions advisory, labelled "Suggestion" with the data behind them; never auto-change prices, menus or stock.

### **18.5 CA-ready Excel export**

* Generated asynchronously via the Section 16.4 workflow.  
* Configurable sheets: Sales register, Purchase register, Tax summary (by rate and component), Item and HSN summary (where HSN/SAC maintained), Payment summary, Refund and credit note records, Expenses.  
* Column sets and order configurable per tenant; totals row and a cover sheet with filters, generated time and disclaimer.  
* MUST be validated with a practising accountant on sample exports before marketing it; the product MUST NOT claim automatic GST compliance or Tally replacement.

### **18.6 WhatsApp CRM (later phase, approval required)**

* Official WhatsApp Business Platform (Cloud API) or an approved BSP, configured per tenant in IntegrationConfig; disabled by default.  
* Use cases: digital receipts, feedback requests, approved templates, customer coupons, order/delivery status.  
* Consent: promotional messages only to customers with granted WhatsApp promotional consent; transactional messages per policy; opt-out keywords honoured immediately and recorded.  
* Webhooks: verify signature (X-Hub-Signature-256) and tenant routing; reject unsigned/invalid; idempotent processing.  
* Outbound via notifications queue with per-tenant rate limits; MessageDeliveryLog (template, recipient hash, status, provider ID, timestamps, errors).  
* Basic CRM MUST work without it; it MUST NOT block the MVP.

## **19\. Security, privacy, reliability and performance**

Security is designed in layers — HTTPS edge, trusted-host tenant resolution, membership and RBAC checks, private storage with expiring links, audit logs and tested backups — and no capacity or uptime figure is claimed without a benchmark.

### **19.1 Security requirements**

| ID | Requirement |
| :---- | :---- |
| SEC-01 | HTTPS everywhere; HSTS; HTTP → HTTPS redirect; TLS 1.2+ |
| SEC-02 | ALLOWED\_HOSTS restricted to configured domains; SECURE\_PROXY\_SSL\_HEADER and forwarded-host trust only from the proxy network |
| SEC-03 | SESSION\_COOKIE\_SECURE, CSRF\_COOKIE\_SECURE, HttpOnly session, host-only cookies, SameSite=Lax |
| SEC-04 | CORS: same-origin by default (API on the same host); no wildcard origins with credentials |
| SEC-05 | Backend tenant authorization on every request (membership \+ tenant status) |
| SEC-06 | Outlet-level and object-level permission checks (Section 8.4) |
| SEC-07 | File uploads: allow-list of MIME types verified by content sniffing (not extension), size limits, image re-encoding/stripping EXIF, PDF page limits, random storage keys, optional antivirus scan (ClamAV) before processing |
| SEC-08 | Private buckets only; access through pre-signed URLs ≤ 5 min, generated after a permission check; keys prefixed by tenant schema; a URL for tenant A's object is never generated in tenant B's context |
| SEC-09 | Secrets via environment/secret manager; .env never committed; .env.example documents variables; integration credentials encrypted at rest (field-level encryption key outside DB) |
| SEC-10 | Rate limits at proxy and DRF (Section 15.6) |
| SEC-11 | Audit logs for sensitive actions (Section 8.5), append-only |
| SEC-12 | Security headers: CSP, X-Content-Type-Options, Referrer-Policy, frame-ancestors none (except QR menu if embedded) |
| SEC-13 | Dependency and container scanning in CI (pip-audit, npm audit, image scan); Django check \--deploy passes |
| SEC-14 | Superadmin: 2FA, separate host, no tenant data by default, break-glass audited |
| SEC-15 | Logs exclude passwords, tokens, full phone numbers and payment references (masked) |
| SEC-16 | Admin (/django-admin/) restricted to platform staff and internal network or disabled in production |

### **19.2 Privacy and data lifecycle**

* Personal data collected: staff names/contacts, customer name/phone/email, feedback. Collect only what service needs.  
* Consent records for marketing channels (Section 10.F); opt-out honoured within one business day at most, immediately for WhatsApp.  
* Customer export and deletion/anonymisation workflows (CRM-07).  
* Retention (configurable defaults, to be confirmed legally): transactional and invoice data retained for the statutory period the tenant's accountant specifies; uploads used for OCR retained 90 days after approval unless attached to a vendor invoice; exports expire after 7 days; audit logs retained ≥ 1 year.  
* Tenant offboarding: owner can request a full data export; after cancellation and the retention window, the schema is backed up, then dropped, with a SaaSAuditEvent.  
* Align with India's Digital Personal Data Protection Act, 2023 obligations (notice, consent, purpose limitation, grievance contact) — to be reviewed with legal counsel before launch.

### **19.3 Reliability and operations**

| Area | Requirement |
| :---- | :---- |
| Backups | Automated daily full PostgreSQL backup (pg\_dump/basebackup) \+ WAL archiving for point-in-time recovery; encrypted; off-host copy; object storage versioning/replication |
| Restore | Documented procedure; restore drill at least monthly to a staging host, including single-tenant schema restore; results recorded in BUILD\_STATUS |
| Targets | Initial targets RPO ≤ 15 min, RTO ≤ 4 h — to be validated by drills before being promised |
| Health checks | /api/v1/health/live and /ready; Compose/ingress health checks for every service |
| Monitoring | Error reporting (Sentry or equivalent) with tenant tag; metrics for API latency, error rate, DB connections, queue depth; uptime check per public host |
| Logging | Structured JSON: timestamp, level, request\_id, tenant schema, user id, path, status, latency |
| Migrations | Backward-compatible migrations; migrate\_schemas run as a release step with progress per tenant; failed tenant migration halts rollout and alerts |
| Deploys | Zero-downtime target via rolling restart; maintenance flag for risky migrations |

### **19.4 Performance and scalability**

* Index common tenant-local filters (Section 14); verify with EXPLAIN on large seeded data.  
* Avoid N+1 queries: select\_related/prefetch\_related; tests assert query counts on key list endpoints (django\_assert\_max\_num\_queries).  
* DB aggregation for dashboards and reports; no Python-side summing of large querysets.  
* Pagination on every list; no unbounded responses.  
* Cache only safe tenant-scoped data with tenant-prefixed keys and invalidation.  
* Heavy jobs on Celery with worker concurrency limits and queue monitoring.  
* Transactions and row locks for billing and inventory; short transactions.  
* Connection pooling (PgBouncer in transaction mode is compatible with django-tenants only if search\_path is set per transaction — validate in an ADR before adopting).  
* Schema-per-tenant has practical limits on the number of schemas per database (migration time, catalog size); measure migration time per 100 tenants and plan sharding across databases if needed.  
* Load tests (k6 or Locust) on representative scenarios (POS checkout, KOT polling, dashboard) before any capacity claim; record results in docs.  
* Initial SLO candidates (to be measured): p95 API \< 300 ms for POS writes, \< 500 ms for list reads at the pilot scale.

## **20\. Testing strategy**

Nine tenant-isolation tests are release blockers; alongside them, backend, frontend and operations suites run in CI on every change, and no result is reported as passed unless it was actually run.

### **20.1 Tenant isolation — release blockers**

Each test creates tenants A and B with data, then attacks from A's context.

| \# | Test | Expected |
| :---- | :---- | :---- |
| ISO-1 | A's user requests B's order by B's public\_id on A's host | 404 |
| ISO-2 | A's user lists/fetches B's customers | 404 / not in list |
| ISO-3 | A's user reads/adjusts B's inventory (ingredient, movement, lot) | 404; B's balance unchanged |
| ISO-4 | A's user fetches B's report export and uploaded document (by ID and by signed URL) | 404 / URL invalid |
| ISO-5 | A's session cookie sent to B's host; user without membership logs into B; guessed UUIDs | 401/403/404; no data |
| ISO-6 | Normal restaurant user (any role) calls /api/v1/superadmin/\* on any host | 403/404 |
| ISO-7 | Celery task given A's schema and B's job ID; task context leak after an exception | Not found; next task starts in public |
| ISO-8 | Manager assigned to outlet 1 reads/writes outlet 2 orders, stock, reports | 403 / filtered out |
| ISO-9 | Download link generated for A replayed against B's host or after expiry | Rejected |

### **20.2 Backend tests (pytest \+ pytest-django, django-tenants TenantTestCase/fixtures)**

* Model and service tests (order transitions, invoice calculation, stock posting).  
* API and serializer tests (validation, error shape, permissions per role from the Section 8.3 matrix — table-driven).  
* Authentication: login, logout, reset, session tenant binding, revocation.  
* Pagination: every list route has a paginator; max page size enforced.  
* Inventory concurrency: parallel consumption and receipts (threads/processes against real PostgreSQL).  
* Invoice numbering: parallel issue → unique, sequential, FY reset.  
* Idempotency: replay returns same response; reused key with different body → 422\.  
* Tax engine: test vectors (inclusive/exclusive, CGST+SGST vs IGST, discounts, round-off).  
* Celery tasks with tenant context (eager mode \+ one real-worker integration test).  
* File upload validation and download authorization.  
* Tenant provisioning (schema created, migrated, seeded, idempotent retry).  
* Query-count assertions on key endpoints.  
* Coverage target: ≥ 85% on services and permissions modules (measured, not claimed).

### **20.3 Frontend tests**

* tsc \--noEmit (strict) and ESLint with zero errors.  
* Component tests (Vitest/Jest \+ Testing Library) for UI primitives, cart logic display, status pills, forms.  
* API client tests: error normalisation, CSRF and idempotency headers, 401 handling.  
* Loading, empty and error state tests for list screens.  
* End-to-end (Playwright) against Docker Compose with two seeded tenants: login, POS order → KOT → ready → bill → payment, order cancel/void, inventory receipt and wastage, report export download, cross-tenant URL attempt.  
* Accessibility checks (axe) on key screens.

### **20.4 Operations tests**

* docker compose up from clean checkout; all health checks green.  
* migrate\_schemas \--shared then tenant migrations on a DB with several tenants.  
* Backup and restore drill (full and single-tenant) with verification queries.  
* Load and performance tests with documented scenarios and results.

### **20.5 CI pipeline**

Lint → type check → unit tests → API tests (with Postgres \+ Redis services) → isolation suite → build images → e2e on Compose → security scans. Any ISO failure fails the pipeline.

## **21\. Infrastructure, repository and operations**

The product lives in one monorepo with a Django backend, a Next.js frontend, infra and docs; Docker Compose runs the whole stack locally and is the baseline for a single-host production deployment behind an HTTPS proxy with wildcard TLS.

### **21.1 Monorepo structure**

restaurant-saas/  
  apps/  
    backend/  
      config/                 \# settings (base, dev, prod, test), urls\_public.py, urls\_tenant.py, celery.py, asgi/wsgi  
      apps/shared/  
        tenancy/  identity/  subscriptions/  platform\_admin/  platform\_audit/  
      apps/tenant/  
        restaurant/ outlets/ menu/ orders/ kitchen/ billing/ inventory/ suppliers/  
        customers/ staff/ expenses/ reports/ documents/ integrations/ audit/  
      common/                 \# money, tax engine, pagination, errors, permissions, idempotency, storage, logging  
      tests/                  \# isolation/, api/, services/, tasks/, concurrency/  
      requirements/           \# base.txt, dev.txt, prod.txt (pinned)  
      manage.py  
      Dockerfile  
    frontend/  
      app/ components/ features/ lib/ hooks/ types/ public/  
      Dockerfile  
  infra/  
    docker/                   \# entrypoints, healthchecks  
    proxy/                    \# Caddy/Nginx config: wildcard TLS, /api routing, headers, rate limits  
    deployment/               \# prod compose overrides, backup scripts, runbooks  
  docs/  
    PRODUCT\_REQUIREMENTS.md  ARCHITECTURE.md  TENANCY\_AND\_SECURITY.md  
    DATABASE\_ERD.md  API\_CONTRACT.md  BUILD\_STATUS.md  ADR/  
  scripts/                    \# dev bootstrap, seed, backup/restore, load tests  
  .env.example  
  docker-compose.yml  
  README.md  
Apps are added per milestone; empty placeholder apps are not created up front.

### **21.2 Docker Compose services**

| Service | Image / build | Purpose | Health check |
| :---- | :---- | :---- | :---- |
| proxy | Caddy or Nginx | TLS (local: mkcert or \*.localhost), routes /api → backend, rest → frontend | HTTP 200 on /healthz |
| backend | apps/backend (gunicorn/uvicorn) | Django API | /api/v1/health/ready |
| frontend | apps/frontend (Next.js standalone) | UI | / 200 |
| db | postgres (pinned major) | Database | pg\_isready |
| redis | redis (pinned) | Broker/cache | redis-cli ping |
| worker-default, worker-reports, worker-ocr, worker-notifications | backend image | Celery workers per queue | celery inspect ping |
| beat | backend image | Celery Beat | process alive |
| minio (dev) | MinIO | S3-compatible private storage | /minio/health/live |
| mailpit (dev) | Mailpit | Capture emails | UI up |

Local tenant hosts: desirasoi.localhost, restaurant2.localhost, admin.localhost (browsers resolve \*.localhost to 127.0.0.1); production uses \*.yourdomain.com.

### **21.3 Environment variables (.env.example)**

| Variable | Example / note |
| :---- | :---- |
| DJANGO\_SECRET\_KEY | secret, never committed |
| DJANGO\_SETTINGS\_MODULE | config.settings.dev |
| DJANGO\_ALLOWED\_HOSTS | .localhost,.yourdomain.com |
| BASE\_DOMAIN | localhost / yourdomain.com |
| ADMIN\_SUBDOMAIN | admin |
| DATABASE\_URL | postgres://app:\*\*\*@db:5432/restaurant |
| REDIS\_URL / CELERY\_BROKER\_URL / CACHE\_URL | separate DB indexes |
| S3\_ENDPOINT\_URL, S3\_BUCKET, S3\_ACCESS\_KEY, S3\_SECRET\_KEY, S3\_REGION | private bucket |
| SIGNED\_URL\_TTL\_SECONDS | 300 |
| EMAIL\_HOST, EMAIL\_PORT, DEFAULT\_FROM\_EMAIL | Mailpit in dev |
| SENTRY\_DSN | optional |
| FIELD\_ENCRYPTION\_KEY | for integration secrets |
| CSRF\_TRUSTED\_ORIGINS | https\://\*.yourdomain.com |
| NEXT\_PUBLIC\_BASE\_DOMAIN | public value only |
| TIME\_ZONE | Asia/Kolkata |

### **21.4 Key commands**

* docker compose up \-d \--build — start everything.  
* docker compose exec backend python manage.py migrate\_schemas \--shared — public schema.  
* docker compose exec backend python manage.py migrate\_schemas — all tenant schemas.  
* docker compose exec backend python manage.py create\_public\_tenant — public tenant \+ admin/apex domains (custom command).  
* docker compose exec backend python manage.py seed\_desi\_rasoi — demo tenant.  
* docker compose exec backend python manage.py create\_superadmin — platform superadmin.  
* docker compose exec backend pytest / docker compose exec frontend npm run typecheck && npm run lint && npm test.  
* scripts/backup.sh / scripts/restore.sh \<file\> \[--schema \<name\>\].

### **21.5 Production deployment baseline**

* Wildcard DNS \*.yourdomain.com → ingress; wildcard certificate via ACME DNS-01.  
* Managed PostgreSQL (or self-hosted with replication), managed Redis, S3-compatible object storage with private buckets.  
* Separate worker hosts/containers per queue as load grows; Beat as a single instance.  
* Centralized logs, error tracking, uptime monitoring, alerting on failed backups, queue backlog and error spikes.  
* Runbooks in infra/deployment/: deploy, rollback, restore, rotate secrets, suspend tenant, incident response.

### **21.6 Documentation to maintain**

PRODUCT\_REQUIREMENTS.md (this PRD), ARCHITECTURE.md (diagram \+ components), TENANCY\_AND\_SECURITY.md (Sections 7, 8, 19), DATABASE\_ERD.md, API\_CONTRACT.md, ADR/NNN-\*.md (one per decision: stack versions, identity model, session strategy, valuation method, OCR engine, realtime transport, pooling), and BUILD\_STATUS.md (milestone status, commands run, test results with dates, known limitations, next task).

## **22\. Implementation roadmap**

Delivery runs in nine sequential milestones, 0 to 8; each one ends at an acceptance gate that must pass, with real test results recorded in docs/BUILD\_STATUS.md, before the next starts. AI features and UI polish wait until the multi-tenant foundation is correct.

| \# | Milestone | Deliverables | Acceptance gate |
| :---- | :---- | :---- | :---- |
| 0 | Architecture and repository inspection | Confirm accessible files; full demo \+ README inspection; screen and limitation inventory (Section 5); public/tenant app placement; hostname/API routing decision; auth \+ membership ADR; ERD draft; architecture diagram; ADRs; BUILD\_STATUS.md | Docs reviewed and approved; open questions logged |
| 1 | Runnable foundation | Django \+ DRF \+ django-tenants \+ PostgreSQL; Next.js (strict TS, Tailwind); Redis; Celery \+ Beat; MinIO; proxy; Docker Compose; .env.example; health endpoints; CI skeleton | docker compose up from clean checkout; all health checks pass; lint/type/test commands run and reported |
| 2 | Tenant foundation | Client/Domain; provisioning (command \+ Superadmin API); subdomain resolution; global users, memberships, roles; login/logout/reset; session tenant binding; Superadmin basics; audit; ISO tests 1, 5, 6 | Two tenants operate with no cross-tenant access; isolation tests pass |
| 3 | Restaurant setup | Profile, outlets, tables, tax config, invoice series, menu categories/items/variants/modifiers, outlet availability, images, QR menu; Desi Rasoi seed; app shell \+ Settings \+ Menu screens | Seeded Desi Rasoi browsable on its subdomain; QR menu public and read-only; permission tests pass |
| 4 | POS and orders | Order service \+ state machine, KOT board, invoice issue with tax engine, concurrency-safe numbering, payments, voids, credit notes, idempotency; POS, Orders, Kitchen, Invoices screens | Numbering, idempotency, transition and tax-vector tests pass; e2e order → KOT → bill → pay passes |
| 5 | Inventory and purchases | UoM, ingredients, stock ledger, lots/expiry, recipes \+ consumption \+ reversal, suppliers, POs, goods receipt, vendor invoices, wastage, transfers, counts, valuation, alerts; Inventory/Purchasing screens | Concurrency tests pass; stock reconciles to ledger; ISO-3 and ISO-8 pass |
| 6 | Customers, staff, reporting | CRM \+ consent, staff/shifts/cashier sessions, expenses, real dashboard, reports, Celery exports (CSV/XLSX/PDF), signed downloads | Dashboard \= underlying invoices; export workflow end to end; ISO-4, ISO-7, ISO-9 pass |
| 7 | Advanced features | OCR invoice scanner, menu digitization, voice-assisted order entry, wastage/expiry insights, CA Excel export; WhatsApp only after written approval | Human-approval gates proven by tests; accuracy measured on sample sets; accountant review of CA export |
| 8 | Production hardening | Security review, check \--deploy, dependency scans, load tests, DNS/TLS, monitoring/alerts, backups \+ restore drill, runbooks | All ISO, transactional, backup and recovery tests pass; only then may the platform be called production-ready |

### **22.1 First action checklist (Milestones 0–1)**

1. Confirm which project and demo files are accessible.  
2. Inspect the complete Desi Rasoi HTML and README.  
3. Document existing screens and prototype limitations.  
4. Propose exact public/tenant app placement.  
5. Decide and document tenant hostname/API routing.  
6. Decide and document authentication and tenant membership architecture.  
7. Create the initial project structure.  
8. Create docs/BUILD\_STATUS.md.  
9. Implement the runnable Django, DRF, django-tenants, PostgreSQL, Next.js, Redis, Celery and Docker foundation.  
10. Run available commands and tests.  
11. Report exact files created and actual test outcomes.

### **22.2 Working rules for the build team / AI assistant**

Inspect before modifying; keep changes incremental; preserve existing work; check official docs and current package compatibility; record decisions as ADRs; maintain BUILD\_STATUS.md; run tests, migrations, lint and type checks; fix errors rather than hiding them; never fabricate results; keep secrets out of source control; enforce business rules on the backend; never bypass tenant isolation; paginate large lists; use transactions for critical operations; move heavy processing to Celery; require human approval for consequential AI changes; document local and deployment commands; report completed work, test results, limitations and the next task at the end of each session.

## **23\. Risks, assumptions, open questions and glossary**

The biggest risks are cross-tenant leakage, wrong tax configuration and staff adoption; each has a mitigation below, and the open questions must be answered before the milestone named beside them.

### **23.1 Risks**

| Risk | Impact | Mitigation |
| :---- | :---- | :---- |
| Cross-tenant data leak (session, cache, task, storage) | Critical | Host-only cookies, session tenant binding, tenant-prefixed keys, ISO suite as release blocker |
| Incorrect GST/tax setup by tenant | High (legal/financial) | Templates labelled "verify", accountant review, effective-dated config, tax summary report |
| Low staff adoption (complex UI) | High | Demo-faithful UI, few steps, large targets, Hindi-ready copy, onboarding checklist |
| Unreliable internet at outlets | Medium–High | Small payloads, idempotent retries, clear unsaved-state banners; offline POS evaluated later (ADR) |
| Inventory inaccuracy (missing recipes, untracked wastage) | Medium | Recipe coverage %, stock counts with variance, wastage workflow |
| Schema count growth slows migrations | Medium | Measure per-100-tenant migration time; plan multi-DB sharding |
| OCR/voice accuracy on Indian invoices and Hinglish | Medium | Measured sample sets, confidence thresholds, mandatory human approval |
| Redis outage | Medium | Redis disposable; jobs persisted in DB; sweeper re-enqueues |
| Backup never tested | Critical | Monthly restore drills recorded |

### **23.2 Assumptions**

* One currency (INR) and timezone default Asia/Kolkata per tenant; outlets may override timezone but India-only at launch.  
* Each tenant is one legal business; multiple GSTINs are handled at outlet level.  
* Internet connectivity is available at outlets during service (no offline mode in MVP).  
* Email is available for password reset and invites; SMS/WhatsApp OTP is later.  
* The demo's numbers are illustrative and are not product targets.

### **23.3 Open questions**

| Question | Needed by |
| :---- | :---- |
| Final product name and production domain (replacing yourdomain.com) | Milestone 1 |
| Desi Rasoi's registered legal name, GSTIN, registration type, outlet address and invoice prefix | Milestone 3 |
| Stock consumption trigger default: at Placed or at Ready? | Milestone 5 |
| Negative stock policy default per tenant: block or allow with alert? | Milestone 5 |
| Service charge: offered at all, and default on or off? | Milestone 4 |
| Subscription plans, prices and real-cost limits (outlets, storage, OCR pages) | Milestone 2 |
| Hosting provider and region (data residency in India preferred?) | Milestone 8 |
| OCR and speech provider shortlist and budget | Milestone 7 |
| Retention periods confirmed by legal/accountant | Milestone 8 |
| WhatsApp BSP choice and approval to activate | After Milestone 7 approval |

### **23.4 Glossary**

| Term | Meaning |
| :---- | :---- |
| Tenant | One restaurant business with its own PostgreSQL schema and subdomain |
| Outlet | A physical location or kitchen belonging to a tenant |
| Public schema | Shared PostgreSQL schema holding SaaS-level data |
| KOT | Kitchen Order Ticket, shown on screen in this product |
| FEFO / FIFO | First expiry, first out / first in, first out |
| AOV | Average order value \= net sales ÷ number of settled invoices |
| CGST / SGST / IGST | Central / State / Integrated GST components |
| GSTIN | GST identification number |
| HSN / SAC | Harmonised System / Services Accounting codes for goods/services |
| FY | Indian financial year, 1 April to 31 March |
| MRR | Monthly recurring revenue from active subscription records |
| ADR | Architecture Decision Record |
| RPO / RTO | Recovery point / recovery time objectives |
| Idempotency key | Client-generated unique key making a write safe to retry |
| Break-glass | Time-boxed, audited emergency access by platform staff |

[image1]: <data:image/png;base64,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>

[image2]: <data:image/png;base64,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>
# **Competitor Analysis — Restaurant OS**

Dec 7, 2026 · 

## **Summary**

Petpooja is the product to beat: it dominates small restaurants in India, with 1,50,000+ businesses and ₹76 crore revenue in FY24. Our ground research confirms most small restaurants already use it.

* **Petpooja wins on** Zomato/Swiggy integration, offline billing, printer support, 24/7 support in 18+ languages, and word of mouth.  
* **Petpooja is weak on** inventory (its most common complaint), slowness and sync glitches during peak hours, unclear add-on pricing, no free trial, and no open API.  
* **Our PRD's strongest area (inventory ledger) matches Petpooja's weakest area.** That is our clearest opening.  
* **Our PRD leaves out three must-haves** that every competitor has: Zomato/Swiggy integration, offline billing and thermal printer support. Without them, small restaurants are unlikely to switch.  
* **AI is not a differentiator on its own.** Petpooja already ships AI invoice scanning, AI upselling, a voice-ordering kiosk and AI operations agents.

## **Market overview**

Six products cover most of the Indian restaurant software market, from cheap single-outlet tools to enterprise chain platforms.

| Product | Owner / HQ | Main focus | Best for | Scale | Price signal |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Petpooja | Prayosha Food Services, Ahmedabad | All-in-one POS \+ ecosystem | Small and mid restaurants, heavy Zomato/Swiggy users | 1,50,000+ businesses (India, UAE, South Africa) | Base ₹10,000–12,000 \+ GST; higher plans ₹20,000–30,000 |
| Restroworks (formerly POSist) | Restroworks | Enterprise cloud POS | Large chains, fine dining | About 20,000 restaurants, 50+ countries | On request; reported ₹15,000–50,000/month |
| Rista | DotPe, Gurugram | POS \+ QR ordering \+ payments | Big brands, multi-store, franchises | McDonald's, Haldiram's, Subway, PVR among clients | On request |
| Gofrugal | GOFRUGAL Technologies | Retail \+ restaurant ERP | Retail stores with food modules | 60+ countries | Reported from ₹10,000/month |
| LimeTray | LimeTray | Online ordering \+ marketing | Delivery-heavy restaurants | Not published | From about \$35/month |
| DineOpen | DineOpen | Low-cost AI-first POS | Small restaurants, cafes, cloud kitchens | Not published | ₹899/month, free trial |

Prices are rough. Most vendors do not publish pricing, so figures come from review sites and competitor blogs.

## **Feature comparison**

Our PRD matches competitors on core operations but lacks aggregator integration, offline billing and printer support, which all major players offer.

| Feature | Petpooja | Restroworks | Rista | Gofrugal | Our PRD (MVP) |
| :---- | :---- | :---- | :---- | :---- | :---- |
| POS billing \+ GST | Yes | Yes | Yes | Yes | Yes |
| KOT / kitchen display | Yes (paid plan) | Yes | Yes | Yes | Yes, included |
| Captain / waiter app | Yes (paid plan) | Yes | Yes | Yes | Yes, phone-friendly web |
| Inventory \+ recipes | Yes, weakest area per reviews | Yes | Yes | Yes | Yes, full ledger, lots, expiry, FEFO |
| Purchases / suppliers | Yes | Yes | Yes | Yes | Yes |
| CRM | Yes (marketing plan) | Yes | Yes | Yes | Yes |
| Loyalty program | Yes (add-on) | Yes | Yes | Yes | No |
| Multi-outlet | Yes | Yes | Yes, plus franchise royalties | Yes | Yes |
| Zomato / Swiggy integration | Yes | Yes | Yes | Yes | No (non-goal) |
| Offline billing | Yes, up to 5 days | Yes | Yes | Yes | No (non-goal) |
| Thermal printer support | Yes (Epson, TVS, Bixolon) | Yes | Yes | Yes | No, browser print only |
| Tally integration | Yes | Yes | Not confirmed | Yes | No, CA Excel export later |
| WhatsApp bills / marketing | Yes (credits) | Yes | Yes | Not confirmed | Later phase |
| QR menu / scan and order | Yes (add-on) | Yes | Yes | No | QR menu only |
| AI features | Invoice OCR, upselling, voice kiosk, AI agents | No | No | No | Planned for Milestone 7 |
| Open API | Not visible per reviews | Yes | Yes | Not confirmed | Possible (internal REST API with OpenAPI) |
| Public pricing \+ free trial | No | No | No | Trial yes | Planned |

## **Petpooja deep dive**

Petpooja is a 14-year-old, well-funded company that sells a full ecosystem, not just a POS. Its low entry price pulls owners in, and paid plans and add-ons carry most of the useful features.

### **Company**

| Item | Detail |
| :---- | :---- |
| Founded | 2011, Ahmedabad |
| Legal name | Prayosha Food Services Pvt Ltd |
| Founders | Parthiv Patel, Apurv Patel |
| Customers | 1,50,000+ businesses across India, UAE, South Africa |
| Revenue | ₹76 crore in FY24 (Apr 2023–Mar 2024), up 43% |
| Latest funding | ₹137 crore Series C, Sept 2025, led by Dharana Capital |
| Valuation | About ₹910 crore (USD 103 million) |
| Use of funds | Product expansion, AI-driven automation, stronger support |

### **Product ecosystem**

| Product | What it does |
| :---- | :---- |
| Petpooja POSS | Main restaurant POS: billing, KOT, inventory, reports |
| Petpooja Purchase / Invoice | Scans printed, handwritten and multi-page supplier invoices with OCR; extracts vendor, items, HSN, GST; syncs to Tally and POSS |
| Attendo (formerly Petpooja Payroll) | Attendance, payroll and leave tracking |
| Petpooja Tasks | Assign, track and verify daily tasks with 150+ templates |
| Petpooja Pay | Brings payments from different channels into one place |
| Munshi | AI accounting agent inside TallyPrime |

### **POS versions**

The POS ships in four types; the type decides hardware, features and where data lives.

| Type | Runs on | Best for | Offline |
| :---- | :---- | :---- | :---- |
| Lite | Any Android phone | Single takeaway counter, juice bar, kiosk | No; also no tables or inventory |
| Android POS | Android device 7"+ or all-in-one terminal | Small cafes without a PC | Up to 5 days |
| Electron | Windows / Mac desktop | Regular restaurants | Up to 5 days |
| Local | Owner's own server (Windows 11+) | Owners who want data on-site | Yes |

Offline mode keeps billing and KOTs running and keeps the same GST invoice series. Online orders and card machine payments wait for the connection, then everything syncs automatically.

### **Core features**

* Cloud and multi-terminal billing, unlimited terminals and user rights  
* Inventory, recipes and a central kitchen module  
* 80–100+ reports: day-end sales, hourly trends, inventory use, staff activity  
* Built-in CRM  
* Menu: categories, variants, add-ons, combos, separate dine-in and takeaway menus, menu timings, location pricing  
* Hardware: thermal printers (Epson, TVS, Bixolon), KDS screens, barcode scanners, weighing scales, UPI terminals; KOTs routed per kitchen station

### **Paid add-ons**

Captain ordering app, kitchen display system, scan and order, self-service kiosk, wireless calling device, loyalty program, customer feedback, SMS service, restaurant website, token management, order reconciliation, analytics and insights.

### **Pricing**

Petpooja does not publish prices; its pricing page says to contact sales. Review sites report:

| Plan | Price (+18% GST) | Adds |
| :---- | :---- | :---- |
| Base / Core | ₹10,000–12,000, appears to be yearly per outlet | Billing, inventory, menu, 90+ reports, unlimited terminals, aggregator integrations |
| Operations | ₹20,000 or ₹30,000 | Captain app, KDS, Zomato/Swiggy reconciliation, token management, Tally integration |
| Marketing | Separate | CRM, loyalty, WhatsApp credits |

Other costs: no free trial (demo first), hardware bought separately, limited e-invoice and WhatsApp credits, and one or two installation visits per year on top plans.

### **Support**

Support is Petpooja's most praised strength: 24/7 phone and chat, free in-person training, 18+ Indian languages, and assigned teams for chains. Its published escalation matrix promises a reply to new email tickets within 4 business hours. Some reviews still complain of poor after-sales service.

### **AI**

Petpooja is investing heavily in AI. It already offers AI invoice scanning, AI upselling in the captain app, a voice-ordering kiosk, an Operations Manager AI agent and the Munshi Tally agent. A Marketing Manager AI agent that suggests and runs campaigns is being launched.

### **Why small restaurants choose it**

1. Zomato and Swiggy orders on one screen  
2. Support in local languages, with in-person training  
3. Offline billing on patchy internet  
4. Works with printers and hardware owners already have  
5. Word of mouth from other owners  
6. Brand trust after 14 years

### **Weaknesses**

| Weakness | Evidence from reviews |
| :---- | :---- |
| Inventory is weak | Top complaint on G2 (14 cons); users ask to "strengthen inventory support" |
| Slow performance, sync glitches | 14 G2 cons on slowness; delays with online orders and reports at peak hours |
| Confusing in places | Adding variations described as confusing |
| Unclear, add-on-heavy pricing | No public prices, no free trial, core features split across plans |
| Closed system | Reviewer saw no open APIs and limited integrations |
| Weak accounting integration | Users want smoother links to accounting systems |
| Online menu glitches | Item on/off and add-ons for online orders sometimes fail |

## **Other competitors**

None of these dominate small restaurants the way Petpooja does, but each one shows a different way to win.

| Product | Who it targets | Standout features | Weak spots | What we can learn |
| :---- | :---- | :---- | :---- | :---- |
| Restroworks (formerly POSist) | Mid-size and enterprise chains, \~20k restaurants in 50+ countries | KDS, CRM, loyalty, multi-brand, call center, offline | Complex, weeks of setup, no free trial, priced for chains | Chains pay for depth; small owners won't wait weeks to go live |
| Rista (by DotPe) | Chains and big brands (McDonald's, Haldiram's, Subway, PVR) | WhatsApp bills, multi-brand invoices, credit and partial payments, franchise royalty tracking, offline | Built for large operators | WhatsApp bills and credit (khata) are things Indian owners actually want |
| Gofrugal | Retail plus restaurant businesses, 40+ verticals | Full ERP, GSTR reports, budgets, ONDC, myPulse owner app | Heavy, paid modules and paid training | A mobile owner app for daily numbers is valued |
| LimeTray | Brands that want their own online ordering | Online ordering site, delivery tracking, marketing (Discovery / Operations / Engagement) | Less focus on in-store POS | Direct ordering helps owners avoid aggregator commission |
| DineOpen | Price-sensitive small restaurants | ₹899/month with free trial, AI voice ordering, KDS, captain app, khata, multi-tier pricing | Swiggy/Zomato orders entered manually; young brand | Transparent monthly pricing and a free trial are a real hook |
| UrbanPiper | Restaurants already using a POS | Aggregator integration layer: Zomato, Swiggy and others into one system | Not a POS, no captain app | We could plug into it instead of building Zomato/Swiggy links ourselves |

## **Gaps and opportunities**

### **Where we can't beat Petpooja head-on**

* **Feature count.** 14 years of features and add-ons; we can't match the list in year one.  
* **Support network.** 24/7 support in 18+ languages with in-person training needs a big team.  
* **Zomato/Swiggy.** It is a must-have for most owners, and Petpooja already does it well.  
* **Offline and hardware.** Up to 5 days offline billing and support for common printers and devices.

### **Where we can win**

| Opportunity | Why it works | How our PRD supports it |
| :---- | :---- | :---- |
| Inventory done right | Petpooja's top complaint on G2 | Stock ledger, recipes and auto-deduction are core to our design |
| Transparent, all-inclusive pricing with a free trial | Owners dislike hidden add-ons and demo-only sales | One simple monthly price; captain app and KDS included, not extras |
| Simpler, Hindi-first UI | Petpooja is described as confusing in places | New Next.js UI built for small owners from day one |
| Fast and reliable at peak hours | Slowness and sync glitches are a common complaint | Modern stack, Redis and Celery, idempotent order APIs |
| Open API | Petpooja is seen as a closed system | DRF REST API with OpenAPI can be opened to partners later |
| Niche focus | Petpooja serves everyone from kiosks to chains | Start with small Tier-2 and Tier-3 restaurants and dhabas |

### **What is not a differentiator**

AI on its own. Petpooja already has AI invoice scanning, AI upselling, voice ordering and AI agents, and just raised money to do more. AI should support our features, not be the reason to switch.

## **Recommended PRD changes and next steps**

### **Move from non-goals to required before launch**

1. **Zomato/Swiggy integration.** Owners won't switch without it. Fastest route: integrate through UrbanPiper or a similar layer instead of building direct links.  
2. **Thermal printer support.** At minimum, browser printing of bills and KOTs in 58mm/80mm formats; later, a small local print agent for station-wise KOT routing.  
3. **Offline billing.** Even basic offline billing (local queue, sync later, same invoice series) removes a major reason to say no.

### **Change the positioning**

* Drop the AI invoice scanner as a headline differentiator; Petpooja already has it.  
* Lead with **inventory that works** and **clear, all-inclusive pricing with a free trial**.  
* Add WhatsApp bills and simple credit (khata) tracking to the backlog; competitors show owners want them.

### **Next steps**

| Step | Why |
| :---- | :---- |
| Book a Petpooja demo | See the real UI, get an actual price quote, note pain points first-hand |
| Talk to 10–15 local restaurant owners | Confirm the inventory and pricing pain points from reviews |
| Decide pricing | Set a simple monthly price below Petpooja's effective yearly cost with add-ons |
| Update the PRD milestones | Add aggregator, printing and offline work to the plan before launch |

## **Sources and caveats**

### **Caveats**

* Most vendors, including Petpooja, don't publish prices. Prices here come from third-party review and listing sites and may be out of date or differ by city and deal.  
* DineOpen blog posts comparing itself with Petpooja are competitor marketing; treat their claims with caution.  
* Review counts (G2, Capterra) are small samples and lean toward people with strong opinions.  
* Revenue and funding figures come from news reports, not audited filings.

### **Sources**

* Petpooja official site: pricing, offline POS, support and escalation matrix pages ([petpooja.com](https://www.petpooja.com))  
* Petpooja blog: POS types, offline mode, hardware guides ([blog.petpooja.com](https://blog.petpooja.com))  
* User reviews: [G2](https://www.g2.com), [Capterra](https://www.capterra.com), [Software Advice](https://www.softwareadvice.com), [GetApp](https://www.getapp.com), [Trustpilot](https://www.trustpilot.com)  
* Pricing write-ups: echai.ventures, productgrowth.in, [Techjockey](https://www.techjockey.com)  
* Funding and revenue: Entrepreneur India, [YourStory](https://yourstory.com), [Inc42](https://inc42.com), Restaurant India, [Entrackr](https://entrackr.com)  
* AI announcements: BW Retail World, Outlook India  
* Competitors: [restroworks.com](https://www.restroworks.com), Capterra India (Rista by DotPe), [gofrugal.com](https://www.gofrugal.com), [limetray.com](https://www.limetray.com), [dineopen.com](https://www.dineopen.com), [urbanpiper.com](https://www.urbanpiper.com)
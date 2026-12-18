# ScholarAlert — Official Scholarship Source Investigation (Phase 1)

This document records verified facts regarding official scholarship portals and programmatic data access as investigated for ScholarAlert. No undocumented API endpoints or simulated live integrations are claimed.

## Summary Matrix

| Source | Official URL | Public Discovery API | RSS Feed | Compliance / Restrictions | Approved Retrieval Strategy |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **National Scholarship Portal (NSP)** | `https://scholarships.gov.in/` | No public discovery API. Existing NSP 2.0 API specifications are restricted B2B/government-department endpoints for beneficiary-data sync and verification via authorized gateways (e.g., NIC / MeitY / API Setu). | None published | Copyright policy restricts partial/full reproduction without permission; automated harvesting of protected/login/OTR/CAPTCHA endpoints is strictly prohibited. | Method 4 (Admin-assisted PDF/link import with explicit verification) + Method 2 (`robots.txt`-checked public announcement monitoring, linking back to NSP without reproducing full copyrighted text). |
| **Telangana ePASS** | `https://telanganaepass.cgg.gov.in/` (`tgepass.cgg.gov.in`) | No public developer API. | None published | Public announcements appear dynamically on homepage/scheme sections (Post-Matric, Pre-Matric, Overseas Vidya Nidhi). | Method 4 (Admin-assisted import of official circulars/PDFs) + Method 2 (`robots.txt`-checked lightweight public announcement hash monitor). |
| **Open Government Data India (`data.gov.in`)** | `https://api.data.gov.in/resource/{resource_id}` | Yes — official REST API under NDSAP requiring a free server-side API key (`api-key`) and specific dataset `resource_id`. | N/A | API key must remain strictly server-side; dataset freshness depends on ministry uploads (often statistical/historical rather than live application windows). | Method 1 (`DataGovInAPIAdapter`) for authorized open datasets using `DATA_GOV_IN_API_KEY`. |
| **myScheme** | `https://www.myscheme.gov.in/` | No self-service open API. | None published | Citizen-facing aggregator redirecting to official ministry portals such as NSP. | Do not scrape; track official primary sources (NSP, AICTE, UGC, State portals). |
| **AICTE / UGC Circulars** | `https://www.aicte-india.org/bulletins/annoucement`, `https://www.ugc.gov.in/notices` | No public API. | None published | Public PDF circulars and guidelines. | Method 3 (`PDFAnnouncementAdapter`) + Method 4 (Admin verification queue). |
| **RSS / Atom Feeds & Test Fixtures** | Configurable partner feed URLs or local isolated test source | Optional | Yes | Used for authorized feeds and clearly marked end-to-end automated testing. | Method 3 (`RSSAdapter`) & `TestFixtureAdapter` (`verification_status = TEST_FIXTURE`). |

## Provenance Labeling Policy

Every record in the `scholarships` table must carry both:
- `retrieval_method`: `OFFICIAL_API`, `PERMITTED_WEB_MONITOR`, `RSS_FEED`, `PDF_ANNOUNCEMENT`, `MANUAL_IMPORT`, or `TEST_FIXTURE`
- `verification_status`: `LIVE_OFFICIAL`, `VERIFIED_IMPORT`, `PENDING_REVIEW`, `TEST_FIXTURE`, or `REJECTED`

Manual imports and test fixtures are **never** labeled as `LIVE_OFFICIAL`.

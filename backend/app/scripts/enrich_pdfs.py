"""
CLI helper for enriching PENDING_REVIEW scholarships from their linked official
guideline and FAQ PDFs, and inspecting legacy generic portal navigation rows.

Usage inside Docker:
    docker compose exec backend python -m app.scripts.enrich_pdfs
    docker compose exec backend python -m app.scripts.enrich_pdfs --limit 50 --force
    docker compose exec backend python -m app.scripts.enrich_pdfs --cleanup-stale-nav
    docker compose exec backend python -m app.scripts.enrich_pdfs --cleanup-stale-nav --apply-cleanup
"""
import argparse
import logging

from app.adapters.nsp import _is_generic_nsp_title
from app.adapters.telangana_epass import _is_generic_epass_title
from app.core.logging import setup_logging
from app.db.models import Scholarship
from app.db.session import SessionLocal
from app.services.pdf_enrichment import enrich_pending_scholarships

logger = logging.getLogger("scholaralert.enrich_pdfs")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Enrich PENDING_REVIEW scholarships from linked official guideline/FAQ PDFs."
    )
    parser.add_argument("--limit", type=int, default=50, help="Maximum number of scholarships to process.")
    parser.add_argument("--force", action="store_true", help="Re-fetch PDFs even if already enriched.")
    parser.add_argument(
        "--cleanup-stale-nav",
        action="store_true",
        help="List legacy generic portal navigation rows (dry-run unless --apply-cleanup is passed).",
    )
    parser.add_argument(
        "--apply-cleanup",
        action="store_true",
        help="Mark detected legacy generic navigation rows as REJECTED and inactive.",
    )
    args = parser.parse_args()

    setup_logging(False)
    db = SessionLocal()
    try:
        if args.cleanup_stale_nav:
            rows = db.query(Scholarship).filter(Scholarship.is_active.is_(True)).all()
            flagged = []
            for sch in rows:
                adapter = sch.source.adapter_type if sch.source else ""
                if (adapter == "nsp" and _is_generic_nsp_title(sch.scholarship_name)) or (
                    adapter == "telangana_epass" and _is_generic_epass_title(sch.scholarship_name)
                ):
                    flagged.append(sch)
                    if args.apply_cleanup:
                        sch.verification_status = "REJECTED"
                        sch.is_active = False
            if args.apply_cleanup and flagged:
                db.commit()
            mode = "REJECTED" if args.apply_cleanup else "DRY-RUN"
            logger.info("Stale generic nav check (%s): %d row(s) flagged.", mode, len(flagged))
            for sch in flagged:
                print(f"  - [{sch.source.adapter_type if sch.source else '?'}] {sch.scholarship_name} ({sch.source_identifier})")
            return

        summary = enrich_pending_scholarships(
            db,
            limit=max(1, args.limit),
            only_unenriched=not args.force,
            force=args.force,
        )
        print(
            f"\nPDF Enrichment Summary: processed={summary['processed']}, "
            f"enriched={summary['enriched']}, failed={summary['failed']}"
        )
        for r in summary["results"]:
            fields = ", ".join(r.get("fields_populated") or []) or "none"
            print(
                f"  [{r['status']}] ({r.get('confidence', 'NONE')}) "
                f"{r['scholarship_name']} | populated: {fields}"
            )
            if r["status"] == "FETCH_FAILED":
                for s in r.get("sources") or []:
                    if s.get("error"):
                        print(f"      error: {s['url']} -> {s['error']}")
        print("\nNOTE: All enriched records remain PENDING_REVIEW until verified by an administrator.")
    finally:
        db.close()


if __name__ == "__main__":
    main()

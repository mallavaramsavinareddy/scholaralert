from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from app.services.change_detector import compute_content_hash


@dataclass
class AdapterFetchResult:
    ok: bool
    raw_items: list[Any] = field(default_factory=list)
    robots_txt_status: Optional[str] = None
    status: str = "SUCCESS"  # SUCCESS | PARTIAL | FAILED | BLOCKED_ROBOTS | SKIPPED
    error: Optional[str] = None


class ScholarshipSource(ABC):
    """Common modular adapter interface for all ScholarAlert scholarship sources."""

    retrieval_method: str = "MANUAL_IMPORT"
    default_verification_status: str = "PENDING_REVIEW"

    def __init__(self, source_name: str, official_url: str, config: Optional[dict[str, Any]] = None):
        self.source_name = source_name
        self.official_url = official_url
        self.config = config or {}

    @abstractmethod
    def fetch_scholarships(self) -> AdapterFetchResult:
        """Retrieve raw items from the authorized source."""

    @abstractmethod
    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        """Extract raw field dictionaries from retrieved payloads."""

    @abstractmethod
    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Map extracted items to the canonical ScholarAlert schema. Keep unknown values None."""

    def validate_data(self, normalized: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep only items with required identifiers, title, and official URL."""
        valid: list[dict[str, Any]] = []
        for item in normalized:
            if (
                item.get("source_identifier")
                and item.get("scholarship_name")
                and item.get("official_source_url")
            ):
                item.setdefault("retrieval_method", self.retrieval_method)
                item.setdefault("verification_status", self.default_verification_status)
                item["content_hash"] = compute_content_hash(item)
                valid.append(item)
        return valid

    def detect_changes(self, existing_hash: Optional[str], incoming_item: dict[str, Any]) -> bool:
        """Return True if incoming content hash differs from existing hash."""
        return existing_hash != compute_content_hash(incoming_item)

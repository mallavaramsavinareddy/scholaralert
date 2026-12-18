from app.adapters.base import ScholarshipSource
from app.adapters.datagovin import DataGovInAPIAdapter
from app.adapters.nsp import NSPAdapter
from app.adapters.pdf_manual_test import ManualImportAdapter, PDFAnnouncementAdapter, TestFixtureAdapter
from app.adapters.rss import RSSAdapter
from app.adapters.telangana_epass import TelanganaEPASSAdapter
from app.db.models import ScholarshipSource as SourceModel

ADAPTER_MAP: dict[str, type[ScholarshipSource]] = {
    "nsp": NSPAdapter,
    "telangana_epass": TelanganaEPASSAdapter,
    "datagovin": DataGovInAPIAdapter,
    "rss": RSSAdapter,
    "pdf": PDFAnnouncementAdapter,
    "manual": ManualImportAdapter,
    "test_fixture": TestFixtureAdapter,
}


def get_adapter_for_source(source: SourceModel) -> ScholarshipSource:
    cls = ADAPTER_MAP.get(source.adapter_type, ManualImportAdapter)
    return cls(
        source_name=source.name,
        official_url=source.official_url,
        config=source.config_json or {},
    )

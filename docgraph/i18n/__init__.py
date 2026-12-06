"""DocGraph V2 translation and localization impact tracking package."""

from docgraph.i18n.models import (
    TranslationImpactItem,
    TranslationImpactReport,
    TranslationStatus,
    TranslationUnit,
)
from docgraph.i18n.tracking import (
    compute_changed_element_ids,
    export_xliff_list,
    get_translation_impact,
    get_translation_status,
    parse_xliff_directory,
    parse_xliff_file,
    record_translation_impact,
    render_translation_report,
    sync_xliff_translations,
)

__all__ = [
    "TranslationImpactItem",
    "TranslationImpactReport",
    "TranslationStatus",
    "TranslationUnit",
    "compute_changed_element_ids",
    "export_xliff_list",
    "get_translation_impact",
    "get_translation_status",
    "parse_xliff_directory",
    "parse_xliff_file",
    "record_translation_impact",
    "render_translation_report",
    "sync_xliff_translations",
]

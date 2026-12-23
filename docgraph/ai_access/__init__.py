"""DocGraph AI Access package: llms.txt, readiness scoring, OpenAPI importer, and playground."""

from docgraph.ai_access.llms_txt import generate_llms_full_txt, generate_llms_txt
from docgraph.ai_access.openapi_importer import (
    generate_docs_from_openapi,
    get_openapi_spec,
    list_openapi_specs,
    parse_openapi_spec,
    save_openapi_spec,
)
from docgraph.ai_access.playground import SSRFBlockedError, execute_playground_request
from docgraph.ai_access.readiness import compute_agent_readiness, get_latest_readiness

__all__ = [
    "SSRFBlockedError",
    "compute_agent_readiness",
    "execute_playground_request",
    "generate_docs_from_openapi",
    "generate_llms_full_txt",
    "generate_llms_txt",
    "get_latest_readiness",
    "get_openapi_spec",
    "list_openapi_specs",
    "parse_openapi_spec",
    "save_openapi_spec",
]

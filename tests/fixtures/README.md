# DocGraph Phase 0 Test Fixtures

Minimal NimbusX DITA XML fixtures for parser, graph, validation, and duplicate-detection tests.

## Inventory

### Primary Valid DITA Topics (5)
- `topic_install_v2.dita` (`NimbusX`, `2.0`, `administrator`, `deprecated`) — contains 1 valid `<xref>` to `topic_quickstart.dita`
- `topic_install_v3.dita` (`NimbusX`, `3.0`, `administrator`, `published`) — contains 1 valid `<xref>` to `topic_troubleshoot.dita`
- `topic_quickstart.dita` (`NimbusX`, `3.0`, `developer`, `published`) — contains 1 valid `<xref>` to `topic_install_v3.dita`
- `topic_troubleshoot.dita` (`NimbusX`, `3.0`, `support`, `review`) — contains 1 shared `<note conref="topic_shared.dita#topic_shared/shared_warning"/>` and 1 broken `<xref>` to `nonexistent_recovery.dita`
- `topic_shared.dita` (`NimbusX`, `3.0`, `all`, `published`) — defines `<note id="shared_warning">`

### DITA Maps (2)
- `map_v2.ditamap` — references `topic_install_v2.dita`, `topic_quickstart.dita`, `topic_shared.dita`
- `map_v3.ditamap` — defines 1 `<keydef keys="product-name">` (`NimbusX`) and references `topic_install_v3.dita`, `topic_quickstart.dita`, `topic_troubleshoot.dita`, `topic_shared.dita`

### Edge-Case Topics (2)
- `topic_duplicate.dita` — near-duplicate of `topic_quickstart.dita` for duplicate detection tests
- `invalid_xml.dita` — malformed XML (unclosed `<p>` tag) for error-handling tests

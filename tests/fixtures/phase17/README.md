# DocGraph Phase 17 Test Fixtures

Minimal valid DITA repository and sample GitHub / GitLab webhook payloads for testing the Phase 17 Webhook PR Bot.

## DITA Corpus (`repo/`)
- `map_v2.ditamap` — NimbusX 2.0 active map referencing `topic_legacy.dita`, `topic_install.dita`, `topic_shared.dita`
- `map_v3.ditamap` — NimbusX 3.0 active map defining key `product-name` and referencing `topic_install.dita`, `topic_quickstart.dita`, `topic_troubleshoot.dita`, `topic_shared.dita`, `topic_legacy.dita`
- `topic_install.dita` — active topic with `<xref>` to `topic_quickstart.dita` and `topic_legacy.dita`
- `topic_quickstart.dita` — active topic with `<conref>` to `topic_shared.dita#topic_shared/shared_warning` and `<xref>` to `topic_install.dita`
- `topic_troubleshoot.dita` — review topic with `<conref>` to `topic_shared.dita#topic_shared/shared_warning` and `<xref>` to `topic_quickstart.dita`
- `topic_shared.dita` — shared topic defining `<note id="shared_warning">`
- `topic_legacy.dita` — deprecated topic (`status="deprecated"`) referenced in active maps

## Webhook Payloads (`webhooks/`)
- `github_pr_opened.json` — GitHub `pull_request` (`action: opened`)
- `github_pr_synchronize.json` — GitHub `pull_request` (`action: synchronize`)
- `github_comment_approve.json` — GitHub `issue_comment` (`/docgraph approve`)
- `github_comment_reject.json` — GitHub `issue_comment` (`/docgraph reject topic_troubleshoot.dita`)
- `gitlab_mr_open.json` — GitLab `Merge Request Hook` (`action: open`)
- `gitlab_note_approve.json` — GitLab `Note Hook` (`/docgraph approve`)
- `gitlab_note_reject.json` — GitLab `Note Hook` (`/docgraph reject topic_troubleshoot.dita`)

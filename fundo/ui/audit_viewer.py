"""Teacher-only direct JSONL archive browser. Never modifies an archive."""

import json

import panel as pn

from fundo.services.audit import AuditError, MAX_VIEW_RECORDS
from fundo.services.auth import AuthenticationError


def build_audit_viewer(store, authorize):
    select_file = pn.widgets.Select(name="Archive file", options=[], sizing_mode="stretch_width")
    limit = pn.widgets.IntInput(name="Latest valid records", value=200, start=1, end=MAX_VIEW_RECORDS, width=175)
    refresh = pn.widgets.Button(name="Refresh archive", button_type="primary", width=140)
    notice = pn.pane.Markdown("", sizing_mode="stretch_width")
    raw = pn.widgets.TextAreaInput(name="Read-only JSON Lines", value="", disabled=True,
                                   height=390, sizing_mode="stretch_width")
    updating = False

    def allowed():
        try:
            authorize()
            return True
        except AuthenticationError:
            raw.value = ""
            notice.object = "**Admin access ended.** Sign in again."
            select_file.disabled = limit.disabled = refresh.disabled = True
            return False

    def examine(*_):
        if updating or not allowed():
            return
        raw.value = ""
        if not select_file.value:
            notice.object = "No archive selected. JSONL files will appear after recorded actions."
            return
        try:
            result = store.read_archive(select_file.value, limit=limit.value)
        except (AuditError, OSError, ValueError):
            notice.object = "**Archive could not be read.** Check the configured folder and file."
            return
        raw.value = "\n".join(json.dumps(record, ensure_ascii=True, separators=(",", ":"))
                              for record in result.records)
        notice.object = (f"Showing {len(result.records)} of {result.valid_count} valid records."
                         + (f" **{result.invalid_count} malformed or oversized lines skipped.**"
                            if result.invalid_count else ""))

    def reload(*_):
        nonlocal updating
        if not allowed():
            return
        raw.value = ""
        try:
            files = list(store.list_archives())
        except (AuditError, OSError, ValueError):
            notice.object = "**Archive folder unavailable.** Check the configured folder."
            return
        previous = select_file.value
        updating = True
        try:
            select_file.options = files
            select_file.value = previous if previous in files else (files[0] if files else None)
        finally:
            updating = False
        examine()

    select_file.param.watch(examine, "value")
    limit.param.watch(examine, "value")
    refresh.on_click(reload)
    panel = pn.Column(
        pn.pane.Markdown("## Audit archive"),
        pn.pane.Markdown("Read-only view of JSON Lines files. Select an archive to inspect its latest records."),
        select_file, pn.Row(limit, refresh), notice, raw, sizing_mode="stretch_width",
    )
    reload()
    return panel

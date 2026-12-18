"""Generic catalog UI; subject and type selectors come from the frozen registry."""
from io import BytesIO

import panel as pn

from fundo.core.contracts import Audience, ChallengeMetadata, ContractError
from fundo.services.auth import AuthenticationError
from fundo.services.challenge_catalog import QUANTITIES


class CatalogPanel:
    def __init__(self, service, cid):
        self.service, self.cid = service, cid
        self.busy = False
        self.banks, self.versions, self.items = {}, {}, {}
        self.import_preview = None
        self.notice = pn.pane.Str("", sizing_mode="stretch_width")
        self.bank = pn.widgets.Select(name="Challenge bank", options={}, sizing_mode="stretch_width")
        self.version = pn.widgets.Select(name="Version", options={}, sizing_mode="stretch_width")
        self.refresh_button = self.button("Refresh catalog", self.refresh)
        self.name = pn.widgets.TextInput(name="New bank name", sizing_mode="stretch_width")
        self.create = self.button("Create bank", self.create_bank, "primary")
        self.archive = self.button("Archive bank", lambda: self.archive_bank(True), "danger")
        self.restore = self.button("Restore bank", lambda: self.archive_bank(False), "success")
        self.clone = self.button("Create draft from selected version", self.clone_version)
        self.publish = self.button("Publish and activate", self.publish_version, "success")
        self.activate = self.button("Activate version", lambda: self.activate_version(True), "success")
        self.deactivate = self.button("Deactivate version", lambda: self.activate_version(False), "danger")
        self.confirm = pn.widgets.Checkbox(name="Confirm archive / publish / deactivate")
        self.details = pn.pane.Str("")
        life = pn.Column(
            pn.Row(self.name, self.create), self.details,
            pn.Row(self.archive, self.restore), self.clone,
            pn.Row(self.publish, self.activate, self.deactivate), self.confirm, sizing_mode="stretch_width")
        self.item = pn.widgets.Select(name="Challenge", options={}, sizing_mode="stretch_width")
        catalog = service.registry.catalog()
        self.subjects = {s.key: s for s in catalog["subjects"]}
        self.types = {f"{d.ref.key}@{d.ref.version}": d for d in catalog["types"]}
        self.subject = pn.widgets.Select(name="Subject", options={s.label: s.key for s in self.subjects.values()})
        self.kind = pn.widgets.Select(name="Challenge type", options={})
        self.title = pn.widgets.TextInput(name="Title", sizing_mode="stretch_width")
        self.tags = pn.widgets.TextInput(name="Tags (comma separated)", sizing_mode="stretch_width")
        self.timer = pn.widgets.IntInput(name="Timer seconds (0 = default)", start=0, end=86400, value=0, width=200)
        self.rewards = {key: pn.widgets.IntInput(name=label, start=0, end=1_000_000, value=0, width=115)
                        for key, label in zip(QUANTITIES, ("SB (FC)", "XB (FC)", "PP", "FP"))}
        self.editor_slot = pn.Column(sizing_mode="stretch_width")
        self.save = self.button("Save draft challenge", self.save_item, "primary")
        self.delete = self.button("Delete draft challenge", self.delete_item, "danger")
        self.delete_confirm = pn.widgets.Checkbox(name="Confirm deletion of selected draft challenge")
        editor = pn.Column(pn.Row(self.subject, self.kind, self.item),
                           pn.Row(self.title, self.tags), pn.Row(self.timer, *self.rewards.values()),
                           self.editor_slot, pn.Row(self.save, self.delete, self.delete_confirm), sizing_mode="stretch_width")
        self.preview_item = pn.widgets.Select(name="Challenge to preview", options={}, sizing_mode="stretch_width")
        self.audience = pn.widgets.Select(name="Preview audience", options={"Teacher": Audience.ADMIN.value,
                                         "Live display": Audience.LIVE.value, "Student": Audience.STUDENT.value})
        self.preview_slot = pn.Column(sizing_mode="stretch_width")
        self.preview_button = self.button("Show preview", self.show_preview, "primary")
        preview = pn.Column(pn.Row(self.preview_item, self.audience, self.preview_button), self.preview_slot, sizing_mode="stretch_width")
        self.upload = pn.widgets.FileInput(name="Bank JSON package", accept=".json")
        self.import_name = pn.widgets.TextInput(name="Destination bank name", sizing_mode="stretch_width")
        self.import_details = pn.pane.Str("")
        self.import_confirm = pn.widgets.Checkbox(name="Confirm import as a new draft bank")
        self.import_button = self.button("Import draft bank", self.commit_import, "primary")
        self.inspect_button = self.button("Preview import", self.inspect_import)
        self.download = pn.widgets.FileDownload(name="Download selected bank version (JSON)", filename="fundo-bank.json",
                                               callback=self.export_package, button_type="primary")
        packages = pn.Column(self.download, self.upload, self.inspect_button, self.import_details,
                             self.import_name, self.import_confirm, self.import_button, sizing_mode="stretch_width")
        self.view = pn.Column(pn.Row(self.bank, self.version, self.refresh_button), self.notice,
                              pn.Tabs(("Banks & versions", life), ("Draft editor", editor), ("Preview", preview),
                                      ("Import / export", packages), sizing_mode="stretch_width"),
                              sizing_mode="stretch_width")
        self.bank.param.watch(lambda e: self.changed(self.select_bank), "value")
        self.version.param.watch(lambda e: self.changed(self.select_version), "value")
        self.item.param.watch(lambda e: self.changed(self.load_editor), "value")
        self.subject.param.watch(lambda e: self.changed(self.change_subject), "value")
        self.kind.param.watch(lambda e: self.changed(self.change_kind), "value")
        self.preview_item.param.watch(lambda e: self.preview_slot.clear(), "value")
        self.audience.param.watch(lambda e: self.preview_slot.clear(), "value")
        self.upload.param.watch(lambda e: self.invalidate_import(), "value")
        self.invalidate_import()
        self.refresh()

    def button(self, label, action, color="default"):
        widget = pn.widgets.Button(name=label, button_type=color)
        widget.on_click(lambda e: self.run(action))
        return widget

    def run(self, action):
        try:
            action()
        except (ContractError, AuthenticationError, ValueError) as exc:
            self.notice.object = str(exc)

    def changed(self, action):
        if not self.busy:
            self.run(action)

    @staticmethod
    def options(widget, values, preferred=None):
        widget.options = values
        choices = list(values.values())
        widget.value = preferred if preferred in choices else (choices[0] if choices else None)

    def refresh(self, bank_id=None, version_id=None, item_id=None):
        banks, versions = self.service.snapshot(self.cid)
        self.banks = {b.id: b for b in banks}
        self.versions = {v.id: v for v in versions}
        self.busy = True
        try:
            self.options(self.bank, {b.name + (" (archived)" if b.archived else ""): b.id for b in banks},
                         bank_id or self.bank.value)
            self.select_bank(version_id, item_id)
        finally:
            self.busy = False
        self.notice.object = "Catalog refreshed."

    def select_bank(self, preferred=None, item_id=None):
        prior = self.busy
        self.busy = True
        try:
            values = {f"v{v.number} · {v.state}" + (" · active" if v.active else ""): v.id
                      for v in reversed(tuple(self.versions.values())) if v.bank_id == self.bank.value}
            self.options(self.version, values, preferred or self.version.value)
            self.select_version(item_id)
        finally:
            self.busy = prior

    def select_version(self, item_id=None):
        prior = self.busy
        self.busy = True
        try:
            bank, version = self.banks.get(self.bank.value), self.versions.get(self.version.value)
            records = self.service.items(self.cid, version.id) if version else ()
            self.items = {i.id: i for i in records}
            self.details.object = (f"{bank.name} · v{version.number} · {version.state} · {len(records)} challenge(s)"
                                   if bank and version else "Create or select a bank.")
            writable = bool(bank and not bank.archived and version and version.state == "DRAFT")
            self.archive.disabled = not bank or bank.archived
            self.restore.disabled = not bank or not bank.archived
            self.clone.disabled = not bank or bank.archived or not version or version.state != "PUBLISHED" or any(
                v.bank_id == bank.id and v.state == "DRAFT" for v in self.versions.values())
            self.publish.disabled = not writable or not records
            self.activate.disabled = not bank or bank.archived or not version or version.state != "PUBLISHED" or version.active
            self.deactivate.disabled = not bank or bank.archived or not version or not version.active
            choices = {f"{i.position}. {i.metadata.title} ({i.metadata.qualified_key})": i.id for i in records}
            self.options(self.item, ({"New challenge": ""} if writable else {}) | choices, item_id)
            self.options(self.preview_item, choices)
            self.preview_button.disabled = not records
            self.download.disabled = not records
            self.preview_slot.clear()
            self.confirm.value = False
            self.load_editor()
        finally:
            self.busy = prior

    def subject_types(self, preferred=None):
        subject = self.subjects.get(self.subject.value)
        opts = {self.types[f"{ref.key}@{ref.version}"].label: f"{ref.key}@{ref.version}"
                for ref in subject.types} if subject else {}
        self.options(self.kind, opts, preferred)

    def load_editor(self):
        prior = self.busy
        self.busy = True
        try:
            version, bank = self.versions.get(self.version.value), self.banks.get(self.bank.value)
            self.editor_slot.clear()
            self.editor = None
            record = self.items.get(self.item.value)
            writable = bool(version and bank and not bank.archived and version.state == "DRAFT")
            self.save.disabled = not writable
            self.delete.disabled = not writable or not record
            self.delete_confirm.value = False
            self.delete_confirm.disabled = not writable or not record
            for widget in [self.subject, self.kind, self.title, self.tags, self.timer, *self.rewards.values()]:
                widget.disabled = not writable
            if not writable:
                self.editor_slot.append(pn.pane.Str("Published / archived content is read-only. Use Preview to inspect it."))
                return
            if record:
                meta = record.metadata
                self.subject.value = meta.subject
                self.subject_types(f"{meta.type_ref.key}@{meta.type_ref.version}")
                self.title.value, self.tags.value = meta.title, ", ".join(meta.tags)
                self.timer.value = meta.timer_seconds or 0
                for key, widget in self.rewards.items():
                    widget.value = getattr(meta, key)
                module = self.service.registry.challenge(meta.subject, meta.type_ref)
                _, projection = self.service.preview(self.cid, version.id, record.id, Audience.PLANNING)
            else:
                self.subject_types("prompt@1")
                self.title.value = self.tags.value = ""
                self.timer.value = 0
                for widget in self.rewards.values():
                    widget.value = 0
                module = self.service.registry.challenge(self.subject.value, self.types[self.kind.value].ref)
                projection = {"type": module.descriptor.ref.key}
            self.editor = module.views.editor(projection)
            self.editor_slot.append(self.editor.view)
        finally:
            self.busy = prior

    def change_subject(self):
        self.busy = True
        try:
            self.subject_types(self.kind.value)
            self.change_kind()
        finally:
            self.busy = False

    def change_kind(self):
        if not self.kind.value or self.editor is None:
            return
        ref = self.types[self.kind.value].ref
        payload, uploads = self.editor.values()
        payload["type"] = ref.key
        module = self.service.registry.challenge(self.subject.value, ref)
        self.editor = module.views.editor(payload)
        self.editor_slot.objects = [self.editor.view]
        if uploads:
            self.notice.object = "Type changed. Re-select unsaved image uploads before saving."

    def selected(self):
        bank, version = self.banks.get(self.bank.value), self.versions.get(self.version.value)
        if not bank or not version:
            raise ContractError("Select a bank and version.")
        return bank, version

    def require_confirmation(self):
        if not self.confirm.value:
            raise ContractError("Check the confirmation box in Banks & versions first.")

    def create_bank(self):
        bank, version = self.service.create_bank(self.cid, self.name.value)
        self.name.value = ""
        self.refresh(bank.id, version.id)
        self.notice.object = "Bank and draft created."

    def archive_bank(self, archived):
        bank, version = self.selected()
        if archived:
            self.require_confirmation()
        self.service.set_archived(self.cid, bank, archived)
        self.refresh(bank.id, version.id)

    def clone_version(self):
        bank, version = self.selected()
        draft = self.service.create_draft(self.cid, bank, version.id)
        self.refresh(bank.id, draft.id)

    def publish_version(self):
        self.require_confirmation()
        bank, version = self.selected()
        self.service.publish(self.cid, version, bank)
        self.refresh(bank.id, version.id)
        self.notice.object = "Published and activated. Content is now read-only."

    def activate_version(self, active):
        if not active:
            self.require_confirmation()
        bank, version = self.selected()
        self.service.set_active(self.cid, version, bank, active)
        self.refresh(bank.id, version.id)

    def save_item(self):
        bank, version = self.selected()
        if self.editor is None:
            raise ContractError("Select an editable draft.")
        metadata = ChallengeMetadata(self.subject.value, self.types[self.kind.value].ref,
                                      self.title.value.strip(), tuple(t.strip() for t in self.tags.value.split(",") if t.strip()),
                                      self.timer.value or None, **{key: widget.value for key, widget in self.rewards.items()})
        payload, uploads = self.editor.values()
        item = self.service.save_item(self.cid, version, metadata, payload, uploads, self.item.value or None)
        self.refresh(bank.id, version.id, item.id)
        self.notice.object = "Draft challenge saved."

    def delete_item(self):
        if not self.delete_confirm.value:
            raise ContractError("Confirm deletion of this draft challenge first.")
        bank, version = self.selected()
        self.service.delete_item(self.cid, version, self.item.value)
        self.refresh(bank.id, version.id)

    def show_preview(self):
        _, version = self.selected()
        metadata, projection = self.service.preview(self.cid, version.id, self.preview_item.value, Audience(self.audience.value))
        module = self.service.registry.challenge(metadata.subject, metadata.type_ref)
        self.preview_slot.objects = [pn.pane.Str(metadata.title), module.views.renderer(projection)]

    def invalidate_import(self):
        self.import_preview = None
        self.import_confirm.value = False
        self.import_details.object = ""
        self.import_button.disabled = True

    def inspect_import(self):
        self.invalidate_import()
        self.import_preview = self.service.preview_import(self.cid, self.upload.value)
        self.import_name.value = self.import_preview.name
        titles = self.import_preview.titles
        self.import_details.object = f"{len(titles)} challenge(s): " + "; ".join(titles[:10]) + (" …" if len(titles) > 10 else "")
        self.import_button.disabled = False

    def commit_import(self):
        bank, version = self.service.commit_import(self.cid, self.import_preview, self.import_name.value, self.import_confirm.value)
        self.invalidate_import()
        self.refresh(bank.id, version.id)
        self.notice.object = "Imported as a new draft; not published."

    def export_package(self):
        _, version = self.selected()
        return BytesIO(self.service.export_package(self.cid, version.id))


def build_challenge_catalog(service, cid):
    return CatalogPanel(service, cid).view

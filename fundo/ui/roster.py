"""Teacher-only roster management views using the shared ORM service."""
import panel as pn

from fundo.services.auth import AuthenticationError
from fundo.services.roster_import import parse_roster


def _button(name, color="primary"):
    return pn.widgets.Button(name=name, button_type=color, width=150)


def _text(name, **kwargs):
    return pn.widgets.TextInput(name=name, sizing_mode="stretch_width", **kwargs)


def _select(name):
    return pn.widgets.Select(name=name, options={}, sizing_mode="stretch_width")


def _set_options(widget, records, label):
    previous = widget.value
    records = list(records)
    labels = [label(r) for r in records]
    # Use an ID only to disambiguate duplicate display labels.
    options = {(f"{name} [{r.id}]" if labels.count(name) > 1 else name): r.id
               for r, name in zip(records, labels)}
    widget.options = options
    widget.value = previous if previous in options.values() else next(iter(options.values()), None)


def _class_label(r):
    return f"{r.name} · {r.period or 'No period'}" + (" (archived)" if r.archived else "")


def _student_label(r):
    status = " (merged)" if r.merged_into_id else " (archived)" if r.archived else ""
    return r.display_name + (f" · {r.external_id}" if r.external_id else "") + status


def _readout(name, height=220):
    return pn.widgets.TextAreaInput(name=name, disabled=True, height=height, sizing_mode="stretch_width")


class RosterPanel:
    def __init__(self, service, connection_id):
        self.service, self.cid = service, connection_id
        self.snap = None
        self.classes, self.students, self.enrollments = {}, {}, {}
        self.message = pn.pane.Str("", sizing_mode="stretch_width")
        self.refresh_button = _button("Refresh roster", "default")
        self.refresh_button.on_click(lambda _: self.run(self.refresh))
        self._updating = False
        self.import_preview = self.merge_preview = None
        views = [("Classrooms", self.classrooms_view()), ("Students", self.students_view()),
                 ("Enrollment", self.enrollment_view()), ("Bulk import", self.import_view()),
                 ("Merge students", self.merge_view())]
        self.tabs = pn.Tabs(*views, dynamic=True, sizing_mode="stretch_width")
        self.view = pn.Column(pn.Row(pn.pane.Markdown("## Roster management"), self.refresh_button),
                              self.message, self.tabs, sizing_mode="stretch_width")
        self.run(self.refresh)

    def run(self, action):
        try:
            self.message.object = ""
            action()
        except AuthenticationError:
            self.message.object = "Admin access ended. Sign in again."
            self.view.objects = [self.message]
        except (ValueError, OSError) as exc:
            self.message.object = str(exc)

    def bind(self, button, action):
        button.on_click(lambda _: self.run(action))
        return button

    def refresh(self):
        self.snap = self.service.snapshot(self.cid)
        self.classes = {r.id: r for r in self.snap.classrooms}
        self.students = {r.id: r for r in self.snap.students}
        self.enrollments = {(r.classroom_id, r.student_id): r for r in self.snap.enrollments}
        self._updating = True
        try:
            self.update_class_options()
            self.update_student_options()
            active_classes = [r for r in self.snap.classrooms if not r.archived]
            active_students = [r for r in self.snap.students if not r.archived]
            for widget in (self.en_class, self.import_class):
                _set_options(widget, active_classes, _class_label)
            _set_options(self.en_student, active_students, _student_label)
            _set_options(self.merge_source, [r for r in self.snap.students if not r.merged_into_id], _student_label)
            _set_options(self.merge_target, active_students, _student_label)
        finally:
            self._updating = False
        self.load_class()
        self.load_student()
        self.load_enrollment()
        self.invalidate_import()
        self.invalidate_merge()

    def success(self, message):
        self.refresh()
        self.message.object = message

    # Classroom directory
    def classrooms_view(self):
        self.class_choice = _select("Classroom")
        self.class_show_archived = pn.widgets.Checkbox(name="Show archived classrooms", value=False)
        self.class_name = _text("Classroom name")
        self.class_period = _text("Period")
        self.new_class_name = _text("New classroom name")
        self.new_class_period = _text("Period")
        self.class_confirm = pn.widgets.Checkbox(name="Confirm archive / restore")
        self.class_choice.param.watch(lambda _: self.load_class(), "value")
        self.class_show_archived.param.watch(lambda _: self.run(self.update_class_options), "value")
        self.class_save = self.bind(_button("Save changes"), self.save_class)
        self.class_archive = self.bind(_button("Archive classroom", "danger"), lambda: self.archive_class(True))
        self.class_restore = self.bind(_button("Restore classroom", "success"), lambda: self.archive_class(False))
        create = self.bind(_button("Create classroom"), self.create_class)
        return pn.Row(
            pn.Column(pn.pane.Markdown("### Create classroom"), self.new_class_name, self.new_class_period, create,
                      sizing_mode="stretch_width"),
            pn.Column(pn.pane.Markdown("### Manage classrooms"), self.class_show_archived, self.class_choice,
                      self.class_name, self.class_period, self.class_confirm,
                      pn.Row(self.class_save, self.class_archive, self.class_restore), sizing_mode="stretch_width"),
            sizing_mode="stretch_width")

    def update_class_options(self):
        if self.snap is not None:
            _set_options(self.class_choice, [r for r in self.snap.classrooms
                         if self.class_show_archived.value or not r.archived], _class_label)
            self.load_class()

    def load_class(self):
        r = self.classes.get(self.class_choice.value)
        self.class_name.value, self.class_period.value = (r.name, r.period) if r else ("", "")
        self.class_confirm.value = False
        self.class_save.disabled = r is None or r.archived
        self.class_archive.visible = r is None or not r.archived
        self.class_archive.disabled = r is None or r.archived
        self.class_restore.visible = bool(r and r.archived)
        self.class_restore.disabled = not bool(r and r.archived)

    def create_class(self):
        result = self.service.create_classroom(self.cid, self.new_class_name.value, self.new_class_period.value)
        self.new_class_name.value = self.new_class_period.value = ""
        self.success("Classroom created.")
        self.class_choice.value = result.id

    def save_class(self):
        r = self.classes.get(self.class_choice.value)
        if r is None:
            raise ValueError("Select a classroom.")
        self.service.edit_classroom(self.cid, r, self.class_name.value, self.class_period.value)
        self.success("Classroom saved.")

    def archive_class(self, archived):
        r = self.classes.get(self.class_choice.value)
        if not r or not self.class_confirm.value:
            raise ValueError("Select a classroom and confirm archive / restore.")
        if r.archived == archived:
            raise ValueError("Classroom already has the requested archive status.")
        self.service.set_classroom_archived(self.cid, r, archived)
        self.success("Classroom archive status updated.")

    # Student directory
    def students_view(self):
        self.student_search = _text("Search name or external ID")
        self.student_show_archived = pn.widgets.Checkbox(name="Show archived / merged students")
        self.student_choice = _select("Student")
        self.student_fields = {key: _text(label) for key, label in (
            ("display_name", "Display name"), ("first_name", "First name (optional)"),
            ("last_name", "Last name (optional)"), ("external_id", "External ID (optional)"))}
        self.new_student_fields = {key: _text(widget.name) for key, widget in self.student_fields.items()}
        self.student_confirm = pn.widgets.Checkbox(name="Confirm archive / restore")
        self.student_details = pn.pane.Str("")
        self.student_save = self.bind(_button("Save changes"), self.save_student)
        self.student_archive = self.bind(_button("Archive student", "danger"), lambda: self.archive_student(True))
        self.student_restore = self.bind(_button("Restore student", "success"), lambda: self.archive_student(False))
        self.student_choice.param.watch(lambda _: self.load_student(), "value")
        for widget in (self.student_search, self.student_show_archived):
            widget.param.watch(lambda _: self.run(self.update_student_options), "value")
        return pn.Row(
            pn.Column(pn.pane.Markdown("### Create student"), *self.new_student_fields.values(),
                      self.bind(_button("Create student"), self.create_student), sizing_mode="stretch_width"),
            pn.Column(pn.pane.Markdown("### Manage students"), self.student_search, self.student_show_archived,
                      self.student_choice, *self.student_fields.values(), self.student_details, self.student_confirm,
                      pn.Row(self.student_save, self.student_archive, self.student_restore), sizing_mode="stretch_width"),
            sizing_mode="stretch_width")

    def update_student_options(self):
        if self.snap is not None:
            q = self.student_search.value.strip().casefold()
            records = [r for r in self.snap.students if (self.student_show_archived.value or not r.archived)
                       and any(q in (v or "").casefold() for v in (r.display_name, r.first_name, r.last_name, r.external_id))]
            _set_options(self.student_choice, records, _student_label)
            self.load_student()

    def load_student(self):
        r = self.students.get(self.student_choice.value)
        for key, widget in self.student_fields.items():
            widget.value = (getattr(r, key) or "") if r else ""
        self.student_confirm.value = False
        self.student_save.disabled = r is None or r.archived
        self.student_archive.visible = r is None or not r.archived
        self.student_archive.disabled = r is None or r.archived
        self.student_restore.visible = bool(r and r.archived and not r.merged_into_id)
        self.student_restore.disabled = not self.student_restore.visible
        target = self.students.get(r.merged_into_id) if r and r.merged_into_id else None
        self.student_details.object = (f"Merged into: {target.display_name if target else r.merged_into_id}"
                                       if r and r.merged_into_id else "")

    def create_student(self):
        result = self.service.create_student(self.cid, **{k: w.value for k, w in self.new_student_fields.items()})
        for w in self.new_student_fields.values():
            w.value = ""
        self.student_search.value = ""
        self.success("Student created.")
        self.student_choice.value = result.id

    def save_student(self):
        r = self.students.get(self.student_choice.value)
        if r is None:
            raise ValueError("Select a student.")
        self.service.edit_student(self.cid, r, **{k: w.value for k, w in self.student_fields.items()})
        self.success("Student saved.")

    def archive_student(self, archived):
        r = self.students.get(self.student_choice.value)
        if not r or not self.student_confirm.value:
            raise ValueError("Select a student and confirm archive / restore.")
        if r.archived == archived or r.merged_into_id:
            raise ValueError("Student already has the requested status or is merged.")
        self.service.set_student_archived(self.cid, r, archived)
        self.success("Student archive status updated. Restore does not reactivate enrollment.")

    # Enrollment
    def enrollment_view(self):
        self.en_class, self.en_student = _select("Classroom"), _select("Student")
        self.en_list = _readout("Roster (including inactive)", 260)
        self.en_status = pn.pane.Str("")
        self.en_active = self.bind(_button("Enroll / reactivate"), lambda: self.change_enrollment(True))
        self.en_inactive = self.bind(_button("Deactivate", "danger"), lambda: self.change_enrollment(False))
        self.en_confirm = pn.widgets.Checkbox(name="Confirm deactivation")
        for widget in (self.en_class, self.en_student):
            widget.param.watch(lambda _: self.load_enrollment(), "value")
        return pn.Row(pn.Column(self.en_class, self.en_list, sizing_mode="stretch_width"),
                      pn.Column(self.en_student, self.en_status, self.en_active, self.en_confirm, self.en_inactive,
                                sizing_mode="stretch_width"), sizing_mode="stretch_width")

    def load_enrollment(self):
        c, s = self.en_class.value, self.en_student.value
        e = self.enrollments.get((c, s))
        lines = sorted((f"{self.students[row.student_id].display_name} — {'Active' if row.active else 'Inactive'}"
                        for row in self.enrollments.values() if row.classroom_id == c), key=str.casefold)
        self.en_list.value = "\n".join(lines)
        self.en_status.object = "Active" if e and e.active else "Inactive" if e else "Not enrolled"
        self.en_active.disabled = not c or not s or bool(e and e.active)
        self.en_inactive.disabled = not c or not s or not bool(e and e.active)
        self.en_confirm.value = False

    def change_enrollment(self, active):
        c, s = self.en_class.value, self.en_student.value
        if not c or not s or (not active and not self.en_confirm.value):
            raise ValueError("Select classroom and student; confirm deactivation.")
        self.service.set_enrollment(self.cid, c, s, active, self.enrollments.get((c, s)))
        self.success("Enrollment updated.")

    # Import
    def import_view(self):
        self.import_class = _select("Target classroom")
        self.upload = pn.widgets.FileInput(name="CSV or XLSX roster", accept=".csv,.xlsx")
        self.import_text = _readout("Import preview")
        self.import_confirm = pn.widgets.Checkbox(name="Confirm all previewed changes")
        self.import_confirm.param.watch(lambda _: self.update_import_button(), "value")
        self.import_commit = self.bind(_button("Commit import"), self.commit_import)
        self.import_commit.disabled = True
        self.import_class.param.watch(lambda _: self.invalidate_import(), "value")
        self.upload.param.watch(lambda _: self.invalidate_import(), ["value", "filename"])
        return pn.Column(self.import_class, pn.pane.Markdown("CSV or XLSX (Roster sheet). Columns: display_name, external_id, first_name, last_name. Only display_name is required."),
                         self.upload, self.bind(_button("Preview import"), self.preview_import_file), self.import_text,
                         pn.Row(self.import_confirm, self.import_commit), sizing_mode="stretch_width")

    def invalidate_import(self):
        self.import_preview = None
        self.import_text.value = ""
        self.import_confirm.value = False
        self.update_import_button()

    def update_import_button(self):
        self.import_commit.disabled = not (self.import_preview and self.import_preview.can_commit and self.import_confirm.value)

    def preview_import_file(self):
        self.invalidate_import()
        if not self.upload.value or not self.import_class.value:
            raise ValueError("Choose a classroom and a roster file.")
        rows = parse_roster(self.upload.value, filename=self.upload.filename)
        self.import_preview = self.service.preview_import(self.cid, self.import_class.value, rows)
        self.import_text.value = "\n".join(
            f"Row {r.row.row_number}: {r.row.display_name} — {r.action}" +
            (f" | {r.warning}" if r.warning else "") + (f" | {r.error}" if r.error else "")
            for r in self.import_preview.rows)
        self.update_import_button()

    def commit_import(self):
        counts = self.service.commit_import(self.cid, self.import_preview, confirmed=self.import_confirm.value)
        self.success("Import completed: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))

    # Identity merge
    def merge_view(self):
        self.merge_source, self.merge_target = _select("Archive duplicate"), _select("Retain student")
        self.merge_text = _readout("Merge preview")
        self.merge_confirm = pn.widgets.Checkbox(name="Confirm irreversible identity consolidation")
        self.merge_commit = self.bind(_button("Merge students", "danger"), self.commit_merge)
        self.merge_commit.disabled = True
        self.merge_confirm.param.watch(lambda _: self.update_merge_button(), "value")
        for widget in (self.merge_source, self.merge_target):
            widget.param.watch(lambda _: self.invalidate_merge(), "value")
        return pn.Column(pn.Row(self.merge_source, self.merge_target), self.bind(_button("Preview merge"), self.preview_merge_students),
                         self.merge_text, pn.Row(self.merge_confirm, self.merge_commit), sizing_mode="stretch_width")

    def invalidate_merge(self):
        self.merge_preview = None
        self.merge_text.value = ""
        self.merge_confirm.value = False
        self.update_merge_button()

    def update_merge_button(self):
        self.merge_commit.disabled = not (self.merge_preview and self.merge_confirm.value)

    def preview_merge_students(self):
        self.invalidate_merge()
        if not self.merge_source.value or not self.merge_target.value:
            raise ValueError("Select two students.")
        p = self.service.preview_merge(self.cid, self.merge_source.value, self.merge_target.value)
        self.merge_preview = p
        labels = {c.id: _class_label(c) for c in p.classrooms}
        self.merge_text.value = "\n".join(
            [f"Archive: {_student_label(p.source)}", f"Retain: {_student_label(p.target)}",
             "Historical identities remain. Source enrollments become inactive; active membership consolidates into retained student."]
            + [f"{labels[e.classroom_id]}: source {'active' if e.active else 'inactive'}" for e in p.source_enrollments])
        self.update_merge_button()

    def commit_merge(self):
        self.service.commit_merge(self.cid, self.merge_preview, confirmed=self.merge_confirm.value)
        self.success("Students merged. Source identity retained in history.")


def build_roster_panel(service, connection_id):
    return RosterPanel(service, connection_id).view

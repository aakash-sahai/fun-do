"""Generic read-only module metadata; adding extensions does not change navigation."""
import panel as pn


def build_module_catalog(registry):
    catalog = registry.catalog()
    lines = [
        f"Activities: {len(catalog['activities'])}",
        *(f"  {item.label} ({item.ref.key} {item.ref.version})" for item in catalog["activities"]),
        f"Subjects: {len(catalog['subjects'])}",
        *(f"  {item.label} ({item.key})" for item in catalog["subjects"]),
        f"Challenge types: {len(catalog['types'])}",
        *(f"  {item.label} ({item.ref.key} {item.ref.version})" for item in catalog["types"]),
    ]
    return pn.Column(pn.pane.Markdown("**Registered modules**"),
                     pn.pane.Str("\n".join(lines)), sizing_mode="stretch_width")

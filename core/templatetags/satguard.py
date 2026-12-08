from django import template

register = template.Library()

LEVEL_CLASS = {
    "NORMAL": "ok", "STANDBY": "standby", "WARNING": "warn",
    "CRITICAL_WARNING": "crit-warn", "CRITICAL": "crit", "OFFLINE": "off",
}
LEVEL_LABEL = {
    "NORMAL": "Nominal", "STANDBY": "Standby", "WARNING": "Warning",
    "CRITICAL_WARNING": "Critical warning", "CRITICAL": "Critical", "OFFLINE": "Offline",
}
SEVERITY_CLASS = {"CRITICAL": "crit", "WARNING": "warn", "INFO": "info"}


@register.filter
def level_class(level):
    return LEVEL_CLASS.get(level, "off")


@register.filter
def level_label(level):
    return LEVEL_LABEL.get(level, level)


@register.filter
def severity_class(sev):
    return SEVERITY_CLASS.get(sev, "info")


@register.filter
def get_item(d, key):
    try:
        return d.get(key)
    except AttributeError:
        return None


@register.filter
def bs(field):
    """Render a Django form field with Bootstrap 5 classes (no extra dependency)."""
    from django import forms

    w = field.field.widget
    if isinstance(w, forms.CheckboxInput):
        cls = "form-check-input"
    elif isinstance(w, (forms.Select, forms.SelectMultiple)):
        cls = "form-select"
    else:
        cls = "form-control"
    existing = w.attrs.get("class", "")
    extra = " is-invalid" if field.errors else ""
    return field.as_widget(attrs={"class": f"{existing} {cls}{extra}".strip()})


@register.filter
def lvl(level):
    """Status level -> CSS class (lvl-ok, lvl-warn, ...)."""
    return "lvl-" + LEVEL_CLASS.get(level, "off")

import re


def normalize_phone(raw):
    """Любой формат узбекского номера → '+998XXXXXXXXX'; иначе None."""
    d = re.sub(r"\D", "", str(raw or ""))
    if len(d) == 9:
        d = "998" + d
    return "+" + d if len(d) == 12 and d.startswith("998") else None

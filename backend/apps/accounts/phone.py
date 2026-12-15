import re

_ZM_LOCAL = re.compile(r"^0(\d{9})$")
_ZM_INTL = re.compile(r"^(?:\+|00)?260(\d{9})$")
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def normalize_phone(raw: str) -> str | None:
    """Return the number in E.164 form, or None if it isn't a valid mobile number.

    Zambian local formats (097…, 26097…) are expanded to +260…; other countries must be given in
    +<country code> form, so the core logic does not assume Zambia only (SRS 2.4).
    """
    digits = re.sub(r"[\s\-().]", "", raw or "")
    match = _ZM_LOCAL.match(digits) or _ZM_INTL.match(digits)
    if match:
        national = match.group(1)
        return "+260" + national if national[0] in "79" else None
    return digits if _E164.match(digits) else None

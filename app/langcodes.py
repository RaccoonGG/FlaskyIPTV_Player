"""Source-language codes reported by translation providers (GUI-free, no imports).

The app uses ``"?"`` (``core.TRANSLATION_FAILED_LANG``) to mean "no translation could be obtained". A provider that
*did* translate but could not tell the source language (slang, names, one-word lines: ``judo``, ``kka``, ``hh``)
may answer ``"?"``, ``"unknown"``, ``"xx"``... If that reached the engine unchanged, a successful translation was
treated as a failure and drawn on the overlay with the "(not translated)" tag whatever the overlay switches say.
Every provider answer therefore passes through :func:`normalize_source_language`.
"""

UNKNOWN_LANGUAGE = "und"
_UNKNOWN = frozenset({"", "?", "??", "???", "unknown", "unk", "none", "null", "nil", "n/a", "na", "undefined",
                      "undetermined", "unidentified", "not detected", "xx", "zxx", "mul", "mis"})


def normalize_source_language(value, empty: str = UNKNOWN_LANGUAGE) -> str:
    """Lower-case code of what a provider reported; anything meaning "not known" becomes ``"und"``.

    ``empty`` is returned for a missing/blank value (the AI parsers pass ``"auto"``, as before). Never raises and
    never returns ``"?"``.
    """
    if not isinstance(value, str) or not value.strip():
        return empty
    code = value.strip().lower()
    return UNKNOWN_LANGUAGE if code in _UNKNOWN else code

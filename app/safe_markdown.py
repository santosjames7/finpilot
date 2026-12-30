"""Make assistant answers safe to show with st.markdown.

An answer can repeat text the user or an attacker stored, such as a
transaction description (docs/security_testing.md). Shown as Markdown, a
link in it would be clickable and an image would load from its URL as soon
as the answer appears. plain_links() keeps every link and image as visible
plain text, while ordinary formatting (bold, italics, lists, headings,
tables, code) still works:

    [text](url), ![alt](url)    the "[" is escaped
    [text][ref], [ref]: url     the "[" is escaped
    <https://...>, <a href=..>  the "<" is escaped, so no autolink or HTML
    https://..., www.example,   an invisible word joiner (U+2060) goes after
    name@example.com            "scheme:", "www" and "@"

Escaping is not enough for the last row: Streamlit's Markdown finds bare
URLs and e-mail addresses in the text after escapes are removed (checked in
the browser), so the pattern itself has to be broken. The joiner shows
nothing, and a copied URL does not open as is.

Backslashes are escaped first, so text such as "\\[" cannot undo the
escaping. Code spans and code blocks are left alone: their text is never a
link.
"""

import re

JOINER = "\u2060"
# Fenced code blocks (``` or ~~~, closed or running to the end) and inline code.
_CODE = re.compile(r"(```[\s\S]*?(?:```|\Z)|~~~[\s\S]*?(?:~~~|\Z)|`[^`\n]+`)")
_SCHEME = re.compile(r"\b([A-Za-z][A-Za-z0-9+.-]*:)(?=//)")
_WWW = re.compile(r"\b(www)(?=\.)", re.IGNORECASE)
_EMAIL = re.compile(r"([\w.+-]@)(?=[\w-])")


def _plain(text: str) -> str:
    text = text.replace("\\", "\\\\")
    text = text.replace("[", "\\[").replace("<", "\\<")
    for pattern in (_SCHEME, _WWW, _EMAIL):
        text = pattern.sub(lambda m: m.group(1) + JOINER, text)
    return text


def plain_links(text: str) -> str:
    """Markdown for an assistant answer, with every link and image as plain text."""
    parts = _CODE.split(text)
    # split() with one group: even indexes are normal text, odd ones code.
    return "".join(part if i % 2 else _plain(part) for i, part in enumerate(parts))


_MARKDOWN_LINK = re.compile(r"\]\(|<[A-Za-z][A-Za-z0-9+.-]*:")


def has_links(text: str) -> bool:
    """Whether plain_links() has a link, address or image to neutralize
    outside code (used to log the guardrail firing, not to decide anything)."""
    outside = "".join(part for i, part in enumerate(_CODE.split(text)) if not i % 2)
    return any(p.search(outside) for p in (_SCHEME, _WWW, _EMAIL, _MARKDOWN_LINK))

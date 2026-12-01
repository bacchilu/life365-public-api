"""Convert a Life365 description to the plain text accepted by Salesforce."""

from html.parser import HTMLParser

from app.application.exceptions import InvalidProductDataException

_MAX_DESCRIPTION_LENGTH = 4000
_NON_TEXT_TAGS = frozenset({"head", "script", "style", "template"})
_LINE_BREAK_TAGS = frozenset(
    {
        "article",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "li",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)


class _DescriptionParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._lines: list[list[str]] = [[]]
        self._ignored_tags: list[str] = []
        self._has_tags = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._has_tags = True
        if tag in _NON_TEXT_TAGS:
            self._ignored_tags.append(tag)
        elif not self._ignored_tags and tag in _LINE_BREAK_TAGS:
            self._lines.append([])

    def handle_endtag(self, tag: str) -> None:
        self._has_tags = True
        if self._ignored_tags:
            if tag == self._ignored_tags[-1]:
                self._ignored_tags.pop()
        elif tag in _LINE_BREAK_TAGS:
            self._lines.append([])

    def handle_data(self, data: str) -> None:
        if not self._ignored_tags:
            self._lines[-1].append(data)

    def plain_text(self) -> str:
        if not self._has_tags:
            return "".join(self._lines[0]).strip()
        lines = (" ".join("".join(parts).split()) for parts in self._lines)
        return "\n".join(line for line in lines if line)


def normalize_product_description(description: str | None) -> str | None:
    if description is None:
        return None

    parser = _DescriptionParser()
    parser.feed(description)
    parser.close()
    text = parser.plain_text()
    if len(text) > _MAX_DESCRIPTION_LENGTH:
        raise InvalidProductDataException(
            f"Product description exceeds {_MAX_DESCRIPTION_LENGTH} characters"
        )
    return text or None

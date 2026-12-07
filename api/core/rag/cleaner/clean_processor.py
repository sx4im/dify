import re
from typing import Any

# CJK / full-width punctuation that can end a sentence in CJK prose. A URL
# glued to such prose (no separating space) must not swallow the prose.
_URL_TAIL_PUNCT_PATTERN = re.compile(r"[\u3000-\u303f\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff65]")
# Characters that can appear in a URL authority (RFC 3986 authority set plus
# Unicode letters so IDN hosts still match as one authority).
_AUTHORITY_CHARS_PATTERN = re.compile(r"^[\w\-.:@~%\[\]!$&'()*+,;=]+")


def _remove_url_match(match: re.Match[str]) -> str:
    """Return the trailing part of a matched URL that is prose, not URL.

    Precondition: ``match`` is a ``https?://\\S+`` match, so it starts with a
    scheme and contains no whitespace.
    Postcondition: the return value is the part of the match after the URL's
    structural end ("" when the whole match is a URL). Concatenating the
    removed URL prefix with the return value reproduces the original match,
    so no input text is ever lost.
    Invariant: a host never contains CJK/full-width punctuation, and CJK
    punctuation inside the query/fragment of a URL stays part of the URL,
    while CJK punctuation in the path ends the URL at that point.
    """
    url = match.group(0)
    _, _, tail = url.partition("://")
    cut = len(tail)
    for sep in ("/", "?", "#"):
        index = tail.find(sep)
        if index != -1:
            cut = min(cut, index)
    authority, rest = tail[:cut], tail[cut:]
    authority_match = _AUTHORITY_CHARS_PATTERN.match(authority)
    if authority_match is None:
        return url
    if authority_match.end() < len(authority):
        # Prose glued to the host (e.g. "https://dify.ai，欢迎访问。").
        return authority[authority_match.end() :] + rest
    # The path portion ends at the first "?" or "#"; CJK punctuation inside
    # the query/fragment is part of the URL, but in the path it ends it.
    path_end = len(rest)
    for sep in ("?", "#"):
        index = rest.find(sep)
        if index != -1:
            path_end = min(path_end, index)
    path, suffix = rest[:path_end], rest[path_end:]
    punct_match = _URL_TAIL_PUNCT_PATTERN.search(path)
    if punct_match is not None:
        return path[punct_match.start() :] + suffix
    return ""


class CleanProcessor:
    @classmethod
    def clean(cls, text: str, process_rule: dict[str, Any] | None) -> str:
        # default clean
        # remove invalid symbol
        text = re.sub(r"<\|", "<", text)
        text = re.sub(r"\|>", ">", text)
        text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", text)
        # Unicode  U+FFFE
        text = re.sub("\ufffe", "", text)

        rules = process_rule["rules"] if process_rule else {}
        if "pre_processing_rules" in rules:
            pre_processing_rules = rules["pre_processing_rules"]
            for pre_processing_rule in pre_processing_rules:
                if pre_processing_rule["id"] == "remove_extra_spaces" and pre_processing_rule["enabled"] is True:
                    # Remove extra spaces
                    pattern = r"\n{3,}"
                    text = re.sub(pattern, "\n\n", text)
                    pattern = r"[\t\f\r\x20\u00a0\u1680\u180e\u2000-\u200a\u202f\u205f\u3000]{2,}"
                    text = re.sub(pattern, " ", text)
                elif pre_processing_rule["id"] == "remove_urls_emails" and pre_processing_rule["enabled"] is True:
                    # Remove URL but keep Markdown image URLs and link URLs
                    # Replace the ENTIRE markdown link/image with a single placeholder to protect
                    # the link text (which might also be a URL) from being removed
                    markdown_link_pattern = r"\[([^\]]*)\]\((https?://[^)]+)\)"
                    markdown_image_pattern = r"!\[.*?\]\((https?://[^)]+)\)"
                    placeholders: list[tuple[str, str, str]] = []  # (type, text, url)

                    def replace_markdown_with_placeholder(match, placeholders=placeholders):
                        link_type = "link"
                        link_text = match.group(1)
                        url = match.group(2)
                        placeholder = f"__MARKDOWN_PLACEHOLDER_{len(placeholders)}__"
                        placeholders.append((link_type, link_text, url))
                        return placeholder

                    def replace_image_with_placeholder(match, placeholders=placeholders):
                        link_type = "image"
                        url = match.group(1)
                        placeholder = f"__MARKDOWN_PLACEHOLDER_{len(placeholders)}__"
                        placeholders.append((link_type, "image", url))
                        return placeholder

                    # Protect markdown links first
                    text = re.sub(markdown_link_pattern, replace_markdown_with_placeholder, text)
                    # Then protect markdown images
                    text = re.sub(markdown_image_pattern, replace_image_with_placeholder, text)

                    # Remove email (after protection so Markdown link/image URLs are left intact)
                    pattern = r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)"
                    text = re.sub(pattern, "", text)

                    # Now remove all remaining URLs, keeping CJK prose glued
                    # to a URL (issue #47925) instead of swallowing it.
                    url_pattern = r"https?://\S+"
                    text = re.sub(url_pattern, _remove_url_match, text)

                    # Restore the Markdown links and images
                    for i, (link_type, text_or_alt, url) in enumerate(placeholders):
                        placeholder = f"__MARKDOWN_PLACEHOLDER_{i}__"
                        if link_type == "link":
                            text = text.replace(placeholder, f"[{text_or_alt}]({url})")
                        else:  # image
                            text = text.replace(placeholder, f"![{text_or_alt}]({url})")
        return text

    def filter_string(self, text):
        return text

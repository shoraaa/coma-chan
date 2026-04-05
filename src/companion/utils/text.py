def truncate_middle(text: str, max_chars: int) -> str:
    """
    Truncates a string in the middle if it exceeds max_chars.
    """
    if max_chars <= 0 or len(text) <= max_chars:
        return text

    marker = "\n\n[... CONTEXT TRUNCATED IN THE MIDDLE ...]\n\n"
    if max_chars <= len(marker) + 2:
        return text[:max_chars]

    remaining = max_chars - len(marker)
    head_chars = remaining // 2
    tail_chars = remaining - head_chars
    return f"{text[:head_chars]}{marker}{text[-tail_chars:]}"

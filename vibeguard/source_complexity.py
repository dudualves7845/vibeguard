"""Conservative source-level complexity metrics for non-Python parsers."""

import re
from typing import List, Optional

from .models import SymbolInfo
from .parser_utils import extract_balanced_group, mask_noncode


def _block_body_after_signature(masked: str, name_end: int, language: str) -> Optional[str]:
    open_paren = masked.find("(", name_end)
    if open_paren < 0:
        return None
    parameters = extract_balanced_group(masked, open_paren)
    close_paren = open_paren + len(parameters) + 1
    body_start = masked.find("{", close_paren + 1)
    if body_start < 0:
        return None

    if language in ("javascript", "typescript"):
        return_annotation = masked.find(":", close_paren + 1, body_start)
        if return_annotation >= 0:
            type_end = masked.find("}", body_start)
            if type_end >= 0:
                body_start = masked.find("{", type_end + 1)
                if body_start < 0:
                    return None

    if language == "go" and re.search(r"\bstruct\b", masked[close_paren + 1:body_start]):
        type_end = masked.find("}", body_start)
        if type_end >= 0:
            body_start = masked.find("{", type_end + 1)
            if body_start < 0:
                return None

    body = extract_balanced_group(masked, body_start, "{", "}")
    if body or masked[body_start + 1:body_start + 2] == "}":
        return body
    return None


def _arrow_body(masked: str, name_end: int) -> Optional[str]:
    first_arrow = masked.find("=>", name_end)
    if first_arrow < 0:
        return None
    open_paren = masked.find("(", name_end)
    if open_paren < 0 or first_arrow < open_paren:
        candidates = [first_arrow]
    else:
        parameters = extract_balanced_group(masked, open_paren)
        close_paren = open_paren + len(parameters) + 1
        candidates = [match.start() for match in re.finditer(r"=>", masked[close_paren + 1:])]
        candidates = [close_paren + 1 + position for position in candidates]

    arrow = None
    for index, candidate in enumerate(candidates):
        next_arrow = candidates[index + 1] if index + 1 < len(candidates) else len(masked)
        if "=" not in masked[candidate + 2:next_arrow]:
            arrow = candidate
            break
    if arrow is None:
        return None

    body_start = masked.find("{", arrow + 2)
    if body_start >= 0:
        body = extract_balanced_group(masked, body_start, "{", "}")
        if body or masked[body_start + 1:body_start + 2] == "}":
            return body
    body_end = masked.find(";", arrow + 2)
    if body_end < 0:
        body_end = masked.find("\n", arrow + 2)
    if body_end < 0:
        body_end = len(masked)
    return masked[arrow + 2:body_end]


def _body_for_symbol(masked: str, line_starts: List[int], symbol: SymbolInfo, language: str) -> Optional[str]:
    if not line_starts or symbol.line_number < 1 or symbol.line_number > len(line_starts):
        return None
    line_start = line_starts[symbol.line_number - 1]
    simple_name = symbol.name.rsplit(".", 1)[-1]
    pattern = re.compile(r"(?<![A-Za-z0-9_$])" + re.escape(simple_name) + r"(?![A-Za-z0-9_$])")
    name_match = pattern.search(masked[line_start:])
    if not name_match:
        return None
    name_end = line_start + name_match.end()
    if language in ("javascript", "typescript"):
        prefix = masked[line_start:line_start + name_match.start()]
        if "function" not in prefix:
            arrow_body = _arrow_body(masked, name_end)
            if arrow_body is not None:
                return arrow_body
    return _block_body_after_signature(masked, name_end, language)


def _calculate_source_complexity(body: str, language: str) -> int:
    code = mask_noncode(body, language)
    complexity = 1
    complexity += len(re.findall(r"\b(?:if|for|while|catch)\b", code))
    complexity += len(re.findall(r"\bcase\b", code))
    complexity += len(re.findall(r"&&|\|\|", code))
    if language == "rust":
        complexity += len(re.findall(r"=>", code))
    elif language in ("javascript", "typescript", "java"):
        complexity += len(re.findall(r"(?<![?.])\?(?![?.])", code))
    return complexity


def apply_source_complexity(content: str, language: str, symbols: List[SymbolInfo]) -> None:
    """Set conservative cyclomatic complexity on non-Python functions and methods."""
    if language not in ("javascript", "typescript", "go", "rust", "java"):
        return
    masked = mask_noncode(content, language)
    line_starts = [0]
    line_starts.extend(index + 1 for index, char in enumerate(masked) if char == "\n")
    for symbol in symbols:
        if symbol.kind not in ("function", "method"):
            continue
        body = _body_for_symbol(masked, line_starts, symbol, language)
        if body is not None:
            symbol.complexity = _calculate_source_complexity(body, language)

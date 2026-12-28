"""Bounded tools that operate only on arguments and the current chat's text."""

import re
from decimal import Decimal, DecimalException, localcontext
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic_ai import FunctionToolset, ModelRetry, RunContext, ToolReturn

from .claims import contradiction, owner_conflict, task_conflict
from .web_tools import prepare_web_lookup


_TOKEN = re.compile(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+|\S")


def calculate(expression: Annotated[str, Field(min_length=1, max_length=160)]) -> str:
    """Calculate decimal arithmetic with +, -, *, /, parentheses and postfix %. For 15% of 80 use 80*15%."""
    # A tiny grammar with no names, function calls, exponents or code execution.
    # Even the deepest valid nested expression is bounded by the input length.
    if not 1 <= len(expression) <= 160:
        raise ModelRetry("Use a shorter arithmetic expression.")
    tokens = iter(_TOKEN.findall(expression.translate(str.maketrans("×÷−", "*/-"))))
    token = next(tokens, "")

    def consume() -> str:
        nonlocal token
        current, token = token, next(tokens, "")
        return current

    def factor() -> Decimal:
        sign = consume() if token in ("+", "-") else "+"
        if token == "(":
            consume()
            value = addition()
            if consume() != ")":
                raise ValueError
        elif token and token[0] in "0123456789." and len(token) <= 32:
            value = Decimal(consume())
        else:
            raise ValueError
        if token == "%":
            consume()
            value /= 100
        return -value if sign == "-" else value

    def product() -> Decimal:
        value = factor()
        while token in ("*", "/"):
            op = consume()
            operand = factor()
            value = value * operand if op == "*" else value / operand
        return value

    def addition() -> Decimal:
        value = product()
        while token in ("+", "-"):
            op = consume()
            operand = product()
            value = value + operand if op == "+" else value - operand
        return value

    try:
        with localcontext(prec=34, Emax=180, Emin=-180):
            number = addition()
            if token:
                raise ValueError
            return format(number.normalize(), "f")
    except (DecimalException, ValueError):
        raise ModelRetry("Check the arithmetic. Use ordinary decimal numbers and avoid division by zero.") from None


def attachment_stats(ctx: RunContext[str]) -> dict[str, int]:
    """Count words, characters and nonempty lines in the most recent attachment. Words are split on whitespace."""
    text = ctx.deps
    return {
        "words": len(text.split()),
        "characters_including_spaces": len(text),
        "nonempty_lines": sum(bool(line.strip()) for line in text.splitlines()),
    }


def search_attachment(
    ctx: RunContext[str],
    phrase: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)],
) -> dict:
    """Find a literal word or phrase in the latest attachment, ignoring case. Return count and up to four excerpts."""
    text = ctx.deps
    excerpts = []
    count = 0
    for match in re.finditer(re.escape(phrase), text, flags=re.IGNORECASE):
        count += 1
        if count <= 4:
            excerpts.append(text[max(0, match.start() - 90):match.end() + 90])
    return {"matches": count, "excerpts": excerpts}


def prepare_image(
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)],
) -> ToolReturn:
    """Propose one detailed visual prompt for a requested image. The user must review and start rendering separately."""
    return ToolReturn(
        return_value="The prompt is ready for review. No image was rendered. Direct the user to Review image prompt.",
        metadata=prompt,
    )


PRIVATE_TOOLS = FunctionToolset(tools=[calculate], max_retries=1)
CHAT_TOOLS = FunctionToolset(tools=[calculate, prepare_image, prepare_web_lookup], max_retries=1)
FILE_TOOLS = FunctionToolset(tools=[attachment_stats, search_attachment], max_retries=1)
PROGRESS = {
    "prepare_web_lookup": {"label": "Drafting a web request", "detail": "No data sent online"},
    "search_web": {"label": "Searching the web", "detail": "Mwmbl search snippets"},
    "read_web_page": {"label": "Reading a web page", "detail": "Public HTTPS text only"},
    "calculate": {"label": "Calculating", "detail": "Local decimal arithmetic"},
    "attachment_stats": {"label": "Counting words and characters", "detail": "Most recent attachment"},
    "search_attachment": {"label": "Searching the attachment", "detail": "Literal, case-insensitive search"},
    "prepare_image": {"label": "Preparing an image prompt", "detail": "Waiting for your review before rendering"},
}


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    task: str = Field(min_length=1, max_length=320)
    owner: str | None = Field(default=None, max_length=120)
    due: str | None = Field(default=None, max_length=120)
    source: str | None = Field(default=None, max_length=600, description="Exact short quotation from the notes")

    def checked(self, notes: list[str]) -> dict:
        # Never pass off generated text as a quotation or invent a name/deadline.
        quote = self.source or None
        if quote and not any(quote in text and not contradiction(quote, text) for text in notes):
            quote = None

        def supported(value: str | None) -> str | None:
            if value and quote and re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", quote, re.I):
                return value
            return None

        # The source line is safer than an invented verb, e.g. “approve” for “draft”.
        task = self.task
        if quote and task_conflict(task, quote):
            task = quote if len(quote) <= 320 else "Review the original commitment"
        owner = supported(self.owner)
        if owner and quote and owner_conflict(owner, quote):
            owner = None
        return {"task": task, "owner": owner, "due": supported(self.due), "source": quote}


class ActionList(BaseModel):
    """Return one item per concrete task, or an empty list if there are none."""

    model_config = ConfigDict(extra="forbid")
    actions: list[Action] = Field(max_length=20)

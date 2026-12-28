"""Recognize narrow, self-contained office requests that need no text generation."""
import re
from decimal import Decimal

from pydantic_ai import ModelRetry

from .office import calculate

_EXPRESSION = re.compile(
    r"(?:(?:please )?(?:use (?:the )?calculator to (?:find|calculate)|calculate|what is|what's|evaluate) )?"
    r"([0-9.() ×÷−*/+%-]+(?: of [0-9.() ×÷−*/+%-]+)?)[.?!]?", re.I)
_MONEY = r"(?:[0-9]{1,3}(?:,[0-9]{3}){1,4}|[0-9]{1,12})(?:\.[0-9]{1,2})?"
_PURCHASE = re.compile(
    rf"(?:we|i) (?:ordered|bought|purchased) ([0-9]{{1,8}}) [\w-]+ (?:at|for) ([$£€])({_MONEY}) each\. "
    rf"(?:(?:our|my|the) )?budget (?:was|is) \2({_MONEY})\. (?:use the calculator\. )?"
    r"(?:(?:in one sentence, )?(?:give|show|calculate) the total and (?:say )?how far (?:over or under|under or over) "
    r"budget (?:we are|i am)|are we (?:over or under|under or over) budget)[.?]?", re.I)


def direct_answer(text: str, file: str | None) -> tuple[str, str] | None:
    text = " ".join(text.split())
    if file:
        if re.fullmatch(r"(?:how many words (?:are )?in|count (?:the )?words in) (?:the|this|my) "
                        r"(?:attached )?(?:attachment|document|file)[.?!]?", text, re.I):
            return "attachment_stats", f"{len(file.split()):,} words (split on whitespace)."
        return None
    if len(text) > 400:
        return None
    if order := _PURCHASE.fullmatch(text):
        count, unit, price, budget = order.groups()
        total = Decimal(calculate(count + "*" + price.replace(",", "")))
        delta = total - Decimal(budget.replace(",", ""))
        difference = (f"{unit}{abs(delta):,.2f} {'over' if delta > 0 else 'under'} budget"
                      if delta else "exactly on budget")
        return "calculate", f"The total is {unit}{total:,.2f}, {difference}."
    if m := _EXPRESSION.fullmatch(text):
        expr = re.sub(r"% of ", "% * ", m[1].rstrip("."), flags=re.I)
        if re.search(r"\d\s*[-+×÷−*/%]", expr) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expr):
            try:
                return "calculate", f"{m[1].rstrip('.')} = {calculate(expr)}"
            except ModelRetry:
                pass
    return None

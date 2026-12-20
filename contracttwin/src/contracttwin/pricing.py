"""Read unit prices stated in a contract line.

The reading is narrow on purpose. A dollar figure becomes a unit price only when
the words around it say it is a price ("unit price", "price of", "priced at",
"Unit Price means") or tie it to a unit ("per unit", "each", "per Product").
Caps, fees, NRE, damages, exposures, deposits, and other amounts are left alone.
The currency is the one written in the text. A bare number is never a price.
A product or SKU is recorded only when the text names one. Price tables are not
read; a line that looks like one is reported instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from contracttwin.textutil import trailing_number_words

# A currency written in the text, then the amount. "US$" before "$" so it is not split.
MONEY_RE = re.compile(
    r"(?P<cur>\bUSD|\bUS\$|\$)\s?(?P<amount>\d{1,3}(?:,\d{3})+(?:\.\d{1,4})?|\d+(?:\.\d{1,4})?)(?![\d,.]*\d)"
)
_PRICE_WORDS = re.compile(r"\b(?:unit\s+price|price|priced\s+at|pricing)\b", re.IGNORECASE)
_PER_UNIT = re.compile(
    r"^\s*(?:\)\s*)?(?:"
    r"per\s+(?:unit|piece|part|item|assembly|board|Product)\b"
    r"|each\b(?!\s+(?:month|year|quarter|week|day|order|invoice|calendar|party|time|shipment|period|anniversary))"
    r"|/\s*(?:unit|ea|each|pc|piece)\b"
    r")",
    re.IGNORECASE,
)
# An amount next to these words is not a unit price, even on a line about pricing.
_NOT_A_PRICE = re.compile(
    r"\b(?:cap|capped|liabilit\w*|exceed\w*|up\s+to|not\s+to\s+exceed|at\s+least|minimum|maximum|limit\w*"
    r"|fee|fees|NRE|non[-\s]recurring|tooling|setup|set-up|engineering\s+charge|damages|penalt\w*|exposure"
    r"|deposit|credit|rebate|refund|interest|late|total|aggregate|value|budget|insurance|indemn\w*)\b",
    re.IGNORECASE,
)
_HISTORICAL_BEFORE = re.compile(
    r"\b(?:formerly|previously|was|were|no\s+longer|prior|superseded|replaced|old)\b[^.;]{0,30}$",
    re.IGNORECASE,
)
_HISTORICAL_AFTER = re.compile(r"^[^.;]{0,24}\b(?:no\s+longer|formerly|previously|superseded)\b", re.IGNORECASE)
# A named product or SKU. The name must contain a digit so "Products" is not a SKU.
_SKU_TOKEN = r"(?P<sku>(?=[A-Za-z0-9\-_.]*\d)[A-Za-z0-9][A-Za-z0-9\-_]*(?:\.[A-Za-z0-9\-_]+)*)"
_SKU_RE = re.compile(
    r"\b(?:[Pp]roduct|SKU|[Pp]art\s+[Nn]umber|P/N|[Aa]ssembly|[Ii]tem)\s+(?:No\.\s+)?" + _SKU_TOKEN,
)
_ALL_PRODUCTS = re.compile(r"\b(?:[Ee]ach|[Ee]very|[Aa]ny|[Aa]ll|[Tt]he)\s+Products?\b")
_SPELLED = re.compile(
    r"(?P<dollars>[A-Za-z][A-Za-z \-]{0,60}?)\s+dollars?"
    r"(?:\s+and\s+(?P<cents>[A-Za-z][A-Za-z \-]{0,40}?)\s+cents?)?\s*\(\s*$",
    re.IGNORECASE,
)
_TIERED = re.compile(
    r"\b(?:tier\w*|volume|quantit\w*|break)\b|\b\d[\d,]*\s*(?:-|to|through)\s*\d[\d,]*\s+(?:units|pieces|pcs)\b|\b\d[\d,]*\+",
    re.IGNORECASE,
)
_TABLE_LINE = re.compile(r"\||\t|\S\s{3,}\S")


@dataclass
class PriceReading:
    start: int
    end: int
    amount: str
    currency: str
    written_currency: str
    per_unit: bool
    sku: str | None
    scope: str
    statement: str


def looks_like_price_table(line: str) -> bool:
    """A row of a price list: a currency amount set out in columns."""

    return bool(MONEY_RE.search(line)) and bool(_TABLE_LINE.search(line.strip()))


def read_prices(line: str, warnings: list[str], section: str) -> list[PriceReading]:
    if looks_like_price_table(line):
        return []
    found: list[PriceReading] = []
    previous_end = 0
    matches = list(MONEY_RE.finditer(line))
    candidates: list[tuple[re.Match[str], bool]] = []
    for match in matches:
        before = line[max(0, match.start() - 60) : match.start()]
        after = line[match.end() : match.end() + 40]
        # The clause the amount sits in: from the last sentence break before it.
        clause_start = max(line.rfind(". ", 0, match.start()), line.rfind("; ", 0, match.start()))
        clause_before = line[clause_start + 1 if clause_start >= 0 else 0 : match.start()]
        near_before = clause_before[-90:]
        per_unit = bool(_PER_UNIT.search(after))
        priced = bool(_PRICE_WORDS.search(near_before))
        if not (priced or per_unit):
            continue
        if _NOT_A_PRICE.search(near_before[-40:]) or _NOT_A_PRICE.search(after[:25]):
            continue
        if _HISTORICAL_BEFORE.search(before):
            continue
        later = _HISTORICAL_AFTER.search(after)
        # "USD 5.00, formerly USD 6.00": the word describes the next amount, not this one.
        if later and not MONEY_RE.search(after[: later.end() + 12]):
            continue
        candidates.append((match, per_unit))
    if len(candidates) > 1 and _TIERED.search(line):
        warnings.append(
            f"Section {section} states more than one price on a line that reads like volume or tiered pricing. "
            "Tiered prices are not read yet, so no unit price was taken from that line."
        )
        return []
    for match, per_unit in candidates:
        amount = match.group("amount").replace(",", "")
        written = match.group("cur")
        spelled = _SPELLED.search(line[: match.start()])
        if spelled is not None and line[match.end() :].lstrip().startswith(")"):
            if not _spelled_agrees(spelled, amount):
                warnings.append(
                    f"Section {section} writes a price in words that does not match the digits in parentheses, "
                    "so that price was not used."
                )
                previous_end = match.end()
                continue
        currency = "USD" if written in {"USD", "US$"} else "$"
        segment = line[previous_end : match.start()]
        sku_match = None
        for sku_match in _SKU_RE.finditer(segment):
            pass
        if sku_match is None:
            # "... $1.0125 per unit for Product NW-300." The name follows in the same clause.
            tail = re.split(r"[.;](?:\s|$)", line[match.end() :], maxsplit=1)[0]
            following = MONEY_RE.search(tail)
            tail = tail[: following.start()] if following else tail
            sku_match = _SKU_RE.search(tail)
        sku = sku_match.group("sku").rstrip(".") if sku_match else None
        scope = "named" if sku else ("all_products" if _ALL_PRODUCTS.search(line) else "unspecified")
        shown = f"{currency} {amount}" if currency == "USD" else f"${amount}"
        if sku:
            statement = (
                f"The unit price for product {sku} is {shown} per unit."
                if per_unit
                else f"The text states a price of {shown} for product {sku}."
            )
        elif scope == "all_products":
            statement = (
                f"The unit price stated for the Products is {shown} per unit. The text does not name a product."
                if per_unit
                else f"The text states a price of {shown} for the Products. The text does not name a product."
            )
        else:
            statement = (
                f"The text states a unit price of {shown} per unit. The text does not name a product."
                if per_unit
                else f"The text states a price of {shown}. The text does not name a product."
            )
        found.append(
            PriceReading(
                start=match.start(),
                end=match.end(),
                amount=amount,
                currency=currency,
                written_currency=written,
                per_unit=per_unit,
                sku=sku,
                scope=scope,
                statement=statement,
            )
        )
        previous_end = match.end()
    return found


def _spelled_agrees(spelled: re.Match[str], amount: str) -> bool:
    whole, _, fraction = amount.partition(".")
    dollars = trailing_number_words(spelled.group("dollars"))
    if dollars is not None and dollars != int(whole):
        return False
    cents_words = spelled.group("cents")
    if cents_words is not None:
        cents = trailing_number_words(cents_words)
        stated = int((fraction + "00")[:2]) if fraction else 0
        if cents is not None and cents != stated:
            return False
    elif fraction and int(fraction) != 0 and dollars is not None:
        # "ten dollars ($10.50)" leaves the cents unstated in words.
        return False
    return True

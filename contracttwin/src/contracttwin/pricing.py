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

from contracttwin.segment import match_heading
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
# Both the named-product and the general reader emit a scalar, with no place
# to retain a condition. Check for price qualifications before filtering money
# candidates. A single rate can have a threshold too.
_AMOUNT = re.compile(MONEY_RE.pattern, re.IGNORECASE)
_COUNT = (
    r"\d[\d,]*(?:\s*(?:[-–—]|to|through)\s*\d[\d,]*)?(?:\s*\+)?\s*"
    r"(?:units?|pieces?|pcs?|ea|boards?|assemblies|products?|parts?|items?)\b"
)
_VOLUME = (
    r"(?:(?:order|annual|monthly|quarterly|purchase|production)\s+){0,2}"
    r"(?:volumes?|quantit(?:y|ies)|qty|order\s+sizes?)\b"
)
_INDEPENDENT = re.compile(
    rf"\b(?:regardless\s+of|irrespective\s+of|independent\s+of|without\s+regard\s+to)\s+{_VOLUME}"
    rf"(?:,\s*including\s+(?:orders?\s+of\s+)?{_COUNT})?"
    rf"|\b(?:regardless|irrespective)\s+of\s+whether\s+\w+\s+(?:purchases?|orders?|buys?)\s+{_COUNT}"
    rf"|\b(?:for|at|across)\s+(?:all|any|every)\s+{_VOLUME}",
    re.IGNORECASE,
)
_QUALIFIER = re.compile(
    rf"\b(?:tiers?|tiered|MOQ|price\s+breaks?|minimum\s+orders?|{_VOLUME}|{_COUNT})\b"
    r"|\b\d[\d,]*\s*\+|[<>≤≥]=?\s*\d"
    r"|\b(?:orders?|purchases?|releases?)\s+(?:of|exceeding|over|above|below|under|between|at\s+least)\s+\d"
    r"|\b(?:if|when|unless|provided|assuming|subject\s+to|contingent|condition(?:al|ed)?|upon|once"
    r"|valid\s+(?:from|through|to|for)|on\s+(?:receipt|acceptance|delivery|execution|signature)"
    r"|only\s+(?:for|when|on|with)|effective|starting|beginning|until|as\s+of|before|after"
    r"|approval|approved|consent|notice|(?:on|from)\s+(?:\d+|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?"
    r"|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?))\b",
    re.IGNORECASE,
)
_PRICE_LINK = re.compile(
    r"\b(?:prices?|priced|pricing|rates?|eligible|applies|applicable)\b"
    r"|^\s*(?:provided|if|(?:(?:this|it)\s+(?:is\s+)?)?subject\s+to|effective|for\s+orders?"
    r"|MOQ|minimum\s+orders?|only\s+(?:after|for|when|on|with))\b",
    re.IGNORECASE,
)
_GROUP_PRICE = re.compile(
    r"\b(?:(?P<forward>(?:following|below)\s+(?:unit\s+)?(?:prices|rates)|(?:prices|rates)\s+below)"
    r"|(?P<backward>(?:above|preceding|foregoing)\s+(?:unit\s+)?(?:prices|rates)|(?:prices|rates)\s+above)"
    r"|(?P<shared>both|these|all)\s+(?:unit\s+)?(?:prices|rates))\b",
    re.IGNORECASE,
)
_FORWARD_PREFIX = re.compile(r"^\s*(?:for\s+orders?|if|provided|subject\s+to|effective)\b", re.I)
_OTHER_RATE_SUBJECT = re.compile(
    r"\b(?:interest|late[- ](?:fees?|charges?|payment)|overdue (?:payments?|invoices?)"
    r"|(?:exchange|tax|defect|failure|reject|rejection|scrap|yield) rates?)\b", re.I,
)
_DIRECT_PRICE_REFERENCE = re.compile(
    r"\b(?:prices?|pricing|priced|(?:unit|product|quoted|stated|this|that|such|the|these|those) rates?)\b"
    r"|^\s*(?:rates?|(?:this|it) applies|only|subject to|if|provided|effective|eligible|applies|for orders?|MOQ|minimum orders?)\b", re.I,
)
_CHANGE_RULE = re.compile(
    r"^\s*(?:(?:any|all|a|the|each)\s+)?(?:future\s+|subsequent\s+)?"
    r"(?:(?:unit\s+)?(?:price|rate)\s+(?:adjustments?|changes?|increases?|revisions?)"
    r"|(?:adjustments?|changes?|increases?|revisions?)\s+(?:to|in)\s+(?:(?:the|these)\s+)?(?:unit\s+)?(?:prices?|rates?)"
    r"|(?:unit\s+)?(?:prices?|rates?)\s+(?:may|can|shall|will)\s+(?:only\s+)?be\s+(?:adjusted|changed|increased|revised))\b",
    re.I,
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


def _amount_per_unit(text: str) -> bool:
    return any(_PER_UNIT.search(text[m.end() : m.end() + 40]) for m in _AMOUNT.finditer(text))


def _conditional(context: str, *, group_only: bool = False) -> bool:
    # Work on a copy. Never normalize the citation or break a decimal or
    # abbreviated unit at its period. Keep separate forecast and payment
    # obligations from imposing a condition on an unrelated price.
    context = re.sub(r"\b(pcs?|ea|qty|No)\.(?=\s)", r"\1", context, flags=re.IGNORECASE)
    boundaries = r"[.!?](?:\s+|$)|;|\band\s+(?=\w+\s+(?:shall|must|will)\b)"
    for phrase in re.split(boundaries, context, flags=re.IGNORECASE):
        phrase = re.split(r",\s*(?:formerly|previously)\s+(?=USD|US\$|\$)", phrase, maxsplit=1, flags=re.IGNORECASE)[0]
        if group_only and not _GROUP_PRICE.search(phrase):
            continue
        # "Rate" or "applies" in an independent payment or quality rule
        # is not a link to the price. A direct reference still qualifies it.
        if (
            _OTHER_RATE_SUBJECT.search(phrase)
            and not _DIRECT_PRICE_REFERENCE.search(phrase)
            and not _amount_per_unit(phrase)
            and not _GROUP_PRICE.search(phrase)
        ):
            continue
        # A separate process for changing a rate does not qualify the rate
        # already stated. Keep checking any phrase with a price of its own
        # or a second condition that refers back to the current price.
        change = _CHANGE_RULE.match(phrase)
        if change and not _AMOUNT.search(phrase) and not _PRICE_LINK.search(phrase, change.end()):
            continue
        if re.match(r"\s*(?:the\s+)?(?:former|previous|superseded)\s+(?:volume\s+)?(?:price|rate)\b", phrase, re.IGNORECASE):
            continue
        if not (_PRICE_LINK.search(phrase) or _amount_per_unit(phrase)):
            continue
        if _QUALIFIER.search(_INDEPENDENT.sub("", _AMOUNT.sub("AMOUNT", phrase))):
            return True
    return False


def conditional_price_lines(text: str, warnings: list[str], section: str) -> set[int]:
    """Include wrapped qualifiers on either side, bounded by the section and neighboring prices."""

    lines = text.split("\n")
    # In "1.1 Product NW-300" the final 1 belongs to the locator. Reuse
    # the parsed heading, but retain bare counts such as "1000 units:".
    heading = match_heading(lines[0])
    if heading and heading["num"] == section and (
        "." in heading["num"] or heading.string.startswith(section + ".")
        or re.match(r"unit\s+prices?\b", heading["title"], re.I)
    ):
        lines[0] = heading["title"]
    indexes = [
        i for i, line in enumerate(lines)
        if _AMOUNT.search(line) and (_PRICE_WORDS.search(line) or _amount_per_unit(line))
    ]
    withheld: set[int] = set()
    # A restriction can wrap over several lines. Stop at a new price
    # or a sentence boundary so we never import a separate obligation.
    price_rows = set(indexes)
    start = 0
    for i, line in enumerate(lines):
        if i in price_rows:
            start = i
        elif i + 1 < len(lines) and i + 1 not in price_rows and not line.rstrip().endswith((".", "?", "!", ";")):
            continue
        first, start = start, i + 1
        line = " ".join(lines[first:i + 1])
        group = _GROUP_PRICE.search(line)
        if (
            not group and first > 0 and first not in price_rows and i + 1 in price_rows
            and lines[first - 1].rstrip().endswith((".", "?", "!", ";"))
            and line.rstrip().endswith((",", ":")) and _FORWARD_PREFIX.match(line)
            and _conditional(line)
        ):
            # A new introductory phrase after a completed price belongs
            # to the next rate only. Leave the cited text unchanged.
            withheld.add(i + 1)
        elif not group or not _conditional(line, group_only=True):
            continue
        elif group["forward"]:
            withheld.update(index for index in indexes if index >= i)
        elif group["backward"]:
            withheld.update(index for index in indexes if index <= i)
        elif group["shared"].lower() == "both":
            above = [index for index in indexes if index <= i]
            withheld.update(above[-2:] if len(above) >= 2 else indexes[:2])
        else:
            withheld.update(indexes)
        # Keep the qualifier out of a neighboring independent price's context.
        lines[first:i + 1] = ["."] * (i + 1 - first)
    for pos, index in enumerate(indexes):
        if index in withheld:
            continue
        start = indexes[pos - 1] + 1 if pos else 0
        stop = indexes[pos + 1] if pos + 1 < len(indexes) else len(lines)
        # A completed qualification of the preceding price is not a prefix
        # to this one. Still keep wrapped "For orders of ...," prefixes.
        if pos:
            for i in range(index - 1, start - 1, -1):
                if lines[i].rstrip().endswith("."):
                    start = i + 1
                    break
        if _conditional(" ".join(lines[start:stop])):
            withheld.add(index)
    if withheld:
        message = (
            f"Section {section} contains conditional or tiered pricing. Review the cited clause before "
            "applying the affected rate. No unconditional unit price was taken from that language."
        )
        if message not in warnings:
            warnings.append(message)
    return withheld


def read_prices(line: str, warnings: list[str], section: str) -> list[PriceReading]:
    if looks_like_price_table(line) or conditional_price_lines(line, warnings, section):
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

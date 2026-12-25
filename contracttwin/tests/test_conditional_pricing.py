"""A cited conditional rate must not be published as a flat operative price."""

import pytest

from contracttwin.pipeline import AnalysisRequest, analyze
from contracttwin.pricing import read_prices

NAMED = "The unit price for product NW-100 is USD 3.25 per unit"
GENERAL = "The Products are priced at USD 3.25 each"


def _read(text, amendments=None):
    return analyze(AnalysisRequest("Synthetic", "1. Pricing\n\n1.1 Unit Prices. " + text, amendments or []))


def _rates(out):
    return [f for f in out.facts if "unit_price" in f.attributes]


@pytest.mark.parametrize("locator", ["1.1", "1.1.", "12.3.4", "3."])
@pytest.mark.parametrize("label", ["Product", "Part Number", "Item"])
def test_numbered_price_is_not_a_quantity_threshold(locator, label):
    clause = f"{locator} {label} NW-300 is priced at USD 5.00 per unit."
    result = analyze(AnalysisRequest("Synthetic", "1. Pricing\n\n" + clause, []))
    (rate,) = _rates(result)
    assert rate.attributes["unit_price"] == "5.00" and rate.attributes["sku"] == "NW-300"
    assert rate.operative and rate.citations[0].quote == clause
    assert not any("conditional" in warning for warning in result.warnings)


@pytest.mark.parametrize("prefix", ["1.1 1000 units:", "1000 units:", "1.1 For orders over 1000 parts,"])
def test_genuine_quantity_prefix_remains_held(prefix):
    clause = f"{prefix} Product NW-300 is priced at USD 5.00 per unit."
    result = analyze(AnalysisRequest("Synthetic", "1. Pricing\n\n" + clause, []))
    assert not _rates(result)
    assert any("conditional" in warning for warning in result.warnings)


@pytest.mark.parametrize("price", [NAMED, GENERAL])
@pytest.mark.parametrize(
    "template",
    [
        "{} for orders of 1,000+ units.",
        "{} only for orders exceeding 1,000.",
        "For orders of 1–999 boards, {}.",
        "For orders of 1,000 pcs. or more,\n{}.",
        "{} subject to a minimum order of 500 assemblies.",
        "{} regardless of monthly volume, provided annual purchases exceed 10,000 units.",
        "{}.\nThis price applies only for orders of 1,000+ units.",
        "{} only after Customer approves the change in writing.",
        "{}. This rate requires thirty (30) days of prior notice.",
        "{} effective January 1, 2028.",
        "{} valid from Jan 1, 2030.",
        "{} on receipt of order.",
        "{} on condition that Buyer orders at least 1,000.",
        "{}.\n[footnote 1] This price is subject to written approval.",
        "{} for 1–999 units and USD 2.50 each for 1,000+ units.",
    ],
)
def test_withhold_condition_and_preserve_source(price, template):
    text = template.format(price)
    result = _read(text)
    assert not _rates(result)
    assert len([w for w in result.warnings if "Section 1.1 contains conditional" in w]) == 1
    clause = next(c for c in result.clause_register if c.section == "1.1")
    assert clause.citation.quote == "1.1 Unit Prices. " + text
    assert not result.rejected


@pytest.mark.parametrize(
    "suffix",
    [
        " regardless of order volume.",
        " for all quantities.",
        ". Customer shall provide a volume forecast.",
        "; Customer shall notify Manufacturer if volumes change.",
        ". The former volume price applied to orders above 1,000 units.",
    ],
)
def test_unrelated_conditions_do_not_remove_current_price(suffix):
    result = _read(NAMED + suffix)
    (rate,) = _rates(result)
    assert rate.attributes == {"sku": "NW-100", "unit_price": "3.25", "currency": "USD", "per_unit": True}
    assert rate.citations[0].quote == "1.1 Unit Prices. " + NAMED + suffix


@pytest.mark.parametrize("rule", [
    "Future price adjustments require thirty (30) days of prior written notice.",
    "Any change to the unit price requires thirty (30) days of prior notice.",
    "The unit price may be increased only after thirty (30) days of written notice.",
])
@pytest.mark.parametrize("separator", [" ", "\n"])
def test_current_price_and_separate_future_change_rule_survive(rule, separator):
    rate_text = "1.1 Product NW-300 is priced at USD 5.00 per unit."
    clause = rate_text + separator + rule
    result = analyze(AnalysisRequest("Synthetic", "1. Pricing\n\n" + clause, []))
    (rate,) = _rates(result)
    assert rate.operative and rate.attributes["unit_price"] == "5.00"
    assert rate.citations[0].quote == clause.splitlines()[0]
    assert any(f.operative and f.attributes.get("notice_days") == 30 and rule in f.citations[0].quote for f in result.facts)
    assert not any("conditional" in warning for warning in result.warnings)


def test_change_rule_does_not_clear_an_actual_condition_on_the_current_price():
    change = "Future price adjustments require thirty (30) days of prior written notice."
    for condition in ("This price requires written approval.", "This rate applies only for orders of 1,000 units."):
        assert not _rates(_read(NAMED + ". " + change + " " + condition))


@pytest.mark.parametrize("other_rule", [
    "Late-payment interest accrues at a rate of 1% after thirty (30) days.",
    "Interest accrues after thirty (30) days at the applicable rate.",
    "Late fees are applicable after thirty (30) days.",
    "The exchange rate is fixed upon receipt of each order.",
    "An annual defect rate review applies after the first year.",
])
def test_independent_rate_obligations_do_not_qualify_the_unit_price(other_rule):
    first = "1.1 The unit price for product NW-300 is USD 5.00 per unit."
    result = analyze(AnalysisRequest("Synthetic", "1. Pricing\n\n" + first + "\n" + other_rule, []))
    (rate,) = _rates(result)
    assert rate.operative and rate.attributes["unit_price"] == "5.00"
    assert rate.citations[0].quote == first
    assert not any("conditional" in warning for warning in result.warnings)


@pytest.mark.parametrize("condition", [
    "This unit price applies only after interest is paid.",
    "This rate requires approval of the exchange rate.",
    "The rate applies only if there are no late fees.",
    "This price is conditional upon a defect rate below 1%.",
    "Applies only after payment of late fees.",
    "If Customer pays interest in full.",
])
def test_nonprice_rate_can_still_be_a_condition_on_the_stated_price(condition):
    assert not _rates(_read(NAMED + ".\n" + condition))


def test_linked_condition_keeps_independent_price_and_other_terms():
    second = "Product X-2 is priced at USD 4.50 per unit."
    result = _read(
        NAMED
        + ".\nThis price applies only to orders above 2,000 units.\n"
        + second
        + "\nCustomer shall pay each undisputed invoice within thirty (30) days after the invoice date."
    )
    (rate,) = _rates(result)
    assert rate.attributes["unit_price"] == "4.50"
    assert rate.citations[0].quote == second
    assert any(f.attributes.get("net_days") == 30 for f in result.facts)


@pytest.mark.parametrize("prefix", [
    "For orders of 1,000 units or more,",
    "For orders of 1,000\nunits or more,",
    "Subject to written approval by Buyer,",
    "If Customer purchases 1,000 units,",
])
def test_forward_prefix_only_qualifies_next_price(prefix):
    first = "Product NW-300 is priced at USD 5.00 per unit."
    second = "Product NW-200 is priced at USD 4.00 per unit."
    result = _read(f"{first}\n{prefix}\n{second}")
    (rate,) = _rates(result)
    assert rate.operative and rate.attributes["unit_price"] == "5.00"
    assert rate.attributes["sku"] == "NW-300"
    assert rate.citations[0].quote == "1.1 Unit Prices. " + first
    assert any("Section 1.1 contains conditional" in w for w in result.warnings)
    assert "No operative pricing term was found." not in result.warnings


def test_forward_prefix_does_not_erase_a_completed_condition_on_prior_price():
    result = _read(
        NAMED + ".\nThis price requires approval.\nFor orders of 1,000 units or more,\n"
        "Product NW-200 is priced at USD 4.00 per unit."
    )
    assert not _rates(result)


def test_conditional_amendment_does_not_revive_old_rate():
    replacement = "1.1 Prices. " + GENERAL + " for orders of 5,000+ units."
    amendment = (
        'AMENDMENT\n\nThis Amendment is entered into as of March 1, 2025 (the "Amendment Effective Date").\n\n'
        "A. Section 1.1 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
        + replacement
    )
    result = _read(NAMED.replace("3.25", "4.00") + ".", [("Replacement", amendment, None)])
    (rate,) = _rates(result)
    assert not rate.operative and rate.attributes["unit_price"] == "4.00"
    current = next(c for c in result.clause_register if c.operative and c.section == "1.1")
    assert current.citation.quote == replacement
    assert current.citation.document_id == "doc-amendment-1"


def test_single_candidate_direct_reader_holds_rate():
    warnings = []
    assert read_prices(GENERAL + " for orders >= 1000 units.", warnings, "2.1") == []
    assert len(warnings) == 1 and "Section 2.1" in warnings[0]


@pytest.mark.parametrize("price", [NAMED, GENERAL])
@pytest.mark.parametrize("restriction", [
    "MOQ: 1,000 units.",
    "Minimum order quantity: 1,000 units.",
    "Only for orders of at least 1,000 units.",
    "This is subject to a minimum order of 1,000 units.",
])
def test_standalone_qualification_holds_the_price(price, restriction):
    result = _read(price + ".\n" + restriction)
    assert not _rates(result)
    assert any("Section 1.1 contains conditional" in warning for warning in result.warnings)


@pytest.mark.parametrize("text", [
    "Prices below apply only for orders over 1,000 units:\n{}",
    "Subject to written approval by Buyer, the following prices apply:\n{}",
    "Prices below apply only\nfor orders over 1,000 units:\n{}",
    "{}\nBoth prices apply only for purchases of 1,000 units or more.",
    "{}\nBoth prices apply only\nfor orders of 1,000+ units.",
    "{}\nThese prices require\nprior written approval.",
    "{}\nThese prices are subject to customer approval.",
])
def test_shared_restriction_holds_both_prices_in_the_section(text):
    prices = NAMED + ".\nProduct NW-200 is priced at USD 4.00 per unit."
    independent = "Product NW-300 is priced at USD 5.00 per unit."
    result = _read(text.format(prices) + "\n\n1.2 Prices. " + independent)
    assert [(f.section, f.attributes["unit_price"]) for f in _rates(result)] == [("1.2", "5.00")]
    assert len([w for w in result.warnings if "Section 1.1 contains conditional" in w]) == 1


@pytest.mark.parametrize("template", [
    "{free}\nPrices below apply only for orders over 1,000 units:\n{pair}",
    "{pair}\nBoth prices require approval.\n{free}",
    "{pair}\nThe above rates require approval.\n{free}",
])
def test_shared_restriction_keeps_independent_price_in_same_section(template):
    pair = NAMED + ".\nProduct NW-200 is priced at USD 4.00 per unit."
    free = "Product NW-300 is priced at USD 5.00 per unit."
    result = _read(template.format(pair=pair, free=free))
    (rate,) = _rates(result)
    assert rate.attributes["unit_price"] == "5.00"

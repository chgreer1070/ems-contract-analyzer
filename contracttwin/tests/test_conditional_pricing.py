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

"""Unit prices in the phrasings EMS agreements use, and the dollar figures that are not prices."""

from __future__ import annotations

from contracttwin.pipeline import AnalysisRequest, analyze


def _read(line: str):
    text = f"1. Pricing\n\n1.1 Prices. {line}\n"
    return analyze(AnalysisRequest(base_name="Prices", base_text=text, amendments=[]))


def _prices(result):
    return [fact for fact in result.facts if "unit_price" in fact.attributes]


def _one_price(line: str):
    result = _read(line)
    prices = _prices(result)
    assert len(prices) == 1, (line, [fact.statement for fact in prices])
    price = prices[0]
    assert price.domain == "pricing"
    assert price.kind == "fact"
    assert price.operative is True
    assert price.citations[0].quote == f"1.1 Prices. {line}"
    return price


def test_the_original_sentence_reads_exactly_as_before() -> None:
    price = _one_price("The unit price for product NW-100 is USD 12.40 per unit.")
    assert price.attributes == {"sku": "NW-100", "unit_price": "12.40", "currency": "USD", "per_unit": True}
    assert price.statement == "The unit price for product NW-100 is USD 12.40 per unit."


def test_unit_price_for_each_product_shall_be() -> None:
    price = _one_price("The Unit Price for each Product shall be USD 10.50.")
    assert price.attributes["unit_price"] == "10.50"
    assert price.attributes["currency"] == "USD"
    assert price.attributes["price_scope"] == "all_products"
    assert "sku" not in price.attributes
    assert "does not name a product" in price.statement


def test_price_of_dollars_per_unit_for_a_named_assembly() -> None:
    price = _one_price("Customer shall buy assembly PCBA-200 at a price of $3.25 per unit.")
    assert price.attributes["sku"] == "PCBA-200"
    assert price.attributes["unit_price"] == "3.25"
    assert price.attributes["per_unit"] is True
    # A bare "$" is kept as written. It is not assumed to be US dollars.
    assert price.attributes["currency"] == "$"
    assert price.attributes["currency_as_written"] == "$"
    assert price.statement == "The unit price for product PCBA-200 is $3.25 per unit."


def test_us_dollar_each_for_the_products() -> None:
    price = _one_price("Customer shall pay US$4.25 each for the Products.")
    assert price.attributes["unit_price"] == "4.25"
    assert price.attributes["currency"] == "USD"
    assert price.attributes["currency_as_written"] == "US$"
    assert price.attributes["per_unit"] is True
    assert price.attributes["price_scope"] == "all_products"


def test_unit_price_means_with_the_product_named_after_the_amount() -> None:
    price = _one_price('"Unit Price" means $1.0125 per unit for Product NW-300.')
    assert price.attributes["sku"] == "NW-300"
    assert price.attributes["unit_price"] == "1.0125"


def test_priced_at_with_a_thousands_separator() -> None:
    price = _one_price("The Products are priced at USD 2,450.00 each.")
    assert price.attributes["unit_price"] == "2450.00"
    assert price.attributes["per_unit"] is True


def test_spelled_out_amount_that_agrees_with_the_digits() -> None:
    price = _one_price("The Unit Price for product NW-400 is ten dollars and fifty cents ($10.50) per unit.")
    assert price.attributes["sku"] == "NW-400"
    assert price.attributes["unit_price"] == "10.50"


def test_spelled_out_amount_that_disagrees_is_refused() -> None:
    result = _read("The Unit Price for product NW-401 is ten dollars and fifty cents ($10.75) per unit.")
    assert _prices(result) == []
    assert any("does not match the digits in parentheses" in warning for warning in result.warnings)


def test_two_named_products_on_one_line() -> None:
    result = _read("Product NW-600 is priced at USD 1.10 per unit and Product NW-700 is priced at USD 2.20 per unit.")
    by_sku = {fact.attributes["sku"]: fact.attributes["unit_price"] for fact in _prices(result)}
    assert by_sku == {"NW-600": "1.10", "NW-700": "2.20"}


def test_a_price_with_no_unit_basis_is_not_called_per_unit() -> None:
    price = _one_price("The unit price for NW-800 lots is USD 40.00 per thousand.")
    assert price.attributes["per_unit"] is False
    assert "per unit" not in price.statement


def test_dollar_figures_that_are_not_unit_prices_are_refused() -> None:
    for line in (
        "The aggregate liability of Manufacturer shall not exceed USD 250000.00.",
        "Customer shall pay a one-time NRE fee of $15,000.00 for tooling.",
        "Customer shall pay a late fee of $50 per invoice.",
        "Manufacturer shall pay liquidated damages of $100.00 per unit delivered late.",
        "The price adjustment cap is USD 5000.00.",
        "Customer shall pay an Excess and Obsolete exposure of USD 10000.00 for the named program.",
        "Customer shall reimburse expenses up to $500 each month.",
        "Customer shall pay a deposit of US$2,000.00 with each order.",
        "The Unit Price shall not exceed USD 9.00.",
    ):
        assert _prices(_read(line)) == [], line


def test_a_bare_number_is_not_a_price() -> None:
    assert _prices(_read("The price is 12.40 per unit.")) == []


def test_former_prices_are_not_read_but_the_current_one_is() -> None:
    price = _one_price("The unit price is USD 5.00, formerly USD 6.00 per unit.")
    assert price.attributes["unit_price"] == "5.00"
    assert _prices(_read("The unit price for NW-500 was previously USD 7.00 and is no longer in effect.")) == []


def test_tiered_prices_are_warned_and_not_read() -> None:
    result = _read("Pricing for orders of 1-999 units is USD 1.00 each and 1,000+ units is USD 0.90 each.")
    assert _prices(result) == []
    assert any("tiered pricing" in warning for warning in result.warnings)


def test_a_price_table_row_is_warned_and_not_read() -> None:
    text = "1. Pricing\n\n1.1 Price List.\nNW-100 | USD 12.40 | per unit\nNW-200 | USD 13.10 | per unit\n"
    result = analyze(AnalysisRequest(base_name="Table", base_text=text, amendments=[]))
    assert _prices(result) == []
    tables = [warning for warning in result.warnings if "looks like a price table" in warning]
    assert tables == [
        "Section 1.1 looks like a price table. Prices in tables are not read yet, so no unit price was taken from it."
    ]


def test_a_replaced_price_is_kept_but_not_operative() -> None:
    base = "1. Pricing\n\n1.1 Prices. The Unit Price for each Product shall be USD 10.50.\n"
    amendment = (
        'AMENDMENT\n\nThis Amendment is entered into as of March 1, 2025 (the "Amendment Effective Date").\n\n'
        "A. Section 1.1 of the Agreement is deleted and replaced in its entirety with the following:\n\n"
        "1.1 Prices. The Unit Price for each Product shall be USD 9.75.\n"
    )
    result = analyze(AnalysisRequest(base_name="Base", base_text=base, amendments=[("Amendment 1", amendment, None)]))
    prices = {(fact.attributes["unit_price"], fact.operative) for fact in _prices(result)}
    assert prices == {("10.50", False), ("9.75", True)}
    current = next(fact for fact in _prices(result) if fact.operative)
    assert current.citations[0].document_id == "doc-amendment-1"

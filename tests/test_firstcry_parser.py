"""Unit tests for FirstCry API and DOM parsing helpers."""

import json

from app.scrapers.firstcry import (
    parse_firstcry_api_payload,
    parse_firstcry_api_product,
    parse_firstcry_dom_items,
)


def test_parse_firstcry_api_payload_handles_in_and_out_of_stock() -> None:
    inner = {
        "Products": [
            {
                "PInfId": 24473509,
                "PId": 24473509,
                "BNm": "Hot Wheels",
                "PNm": "Hot Wheels Party Wagon Die-Cast Toy Car - Yellow",
                "MRP": 179,
                "discprice": 165,
                "Disc": 8,
                "CrntStock": 4,
                "ofrTp": "",
            },
            {
                "PInfId": 25045671,
                "PId": 25045671,
                "BNm": "Hot Wheels",
                "PNm": "Hot Wheels '94 Audi Avant Rs2 Die Cast Car- Yellow",
                "MRP": 179,
                "discprice": 179,
                "Disc": 0,
                "CrntStock": 0,
                "ofrTp": "",
            },
        ]
    }
    products = parse_firstcry_api_payload({"ProductResponse": json.dumps(inner)})
    assert len(products) == 2

    p1, p2 = products
    assert p1.product_id == "24473509"
    assert p1.price == 165.0
    assert p1.in_stock is True
    assert p1.url.startswith("https://www.firstcry.com/hot-wheels/")
    assert p1.image_url == "https://cdn.fcglcdn.com/brainbees/images/products/219x265/24473509a.webp"

    assert p2.product_id == "25045671"
    assert p2.price == 179.0
    assert p2.in_stock is False


def test_parse_firstcry_api_product_skips_incomplete_records() -> None:
    assert parse_firstcry_api_product({"PInfId": "", "PNm": "Missing ID"}) is None
    assert parse_firstcry_api_product({"PInfId": 123, "PNm": ""}) is None


def test_parse_firstcry_api_product_slugifies_hash_and_parens() -> None:
    prod = parse_firstcry_api_product(
        {
            "PInfId": 24476435,
            "PId": 24476435,
            "BNm": "Hot Wheels",
            "PNm": "Hot Wheels Circle Tracker die-cast toy car #237/250 - LIght Blue",
            "MRP": 179,
            "discprice": 164.68,
            "Disc": 8,
            "CrntStock": 5,
        }
    )
    assert prod is not None
    assert "#" not in prod.url
    assert prod.url == (
        "https://www.firstcry.com/hot-wheels/"
        "hot-wheels-circle-tracker-die-cast-toy-car-237-250-light-blue/"
        "24476435/product-detail"
    )


def test_parse_firstcry_dom_items_normalizes_urls_and_prices() -> None:
    cards = [
        {
            "pid": "",
            "name": "Hot Wheels Ferrari Diecast Toy Cars Pack of 5",
            "href": "//www.firstcry.com/hot-wheels/ferrari/23033009/product-detail",
            "sale_price": "809.1",
            "mrp": "899",
            "image_src": "//cdn.fcglcdn.com/brainbees/images/products/219x265/23033009a.webp",
            "in_stock": True,
        }
    ]
    items = parse_firstcry_dom_items(cards)
    assert len(items) == 1
    assert items[0].product_id == "23033009"
    assert items[0].price == 809.1
    assert items[0].url == "https://www.firstcry.com/hot-wheels/ferrari/23033009/product-detail"
    assert items[0].image_url == "https://cdn.fcglcdn.com/brainbees/images/products/219x265/23033009a.webp"

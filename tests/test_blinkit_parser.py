"""Unit tests for Blinkit v1/layout/search JSON parsing."""

from app.scrapers.blinkit import parse_blinkit_search_payload, parse_blinkit_snippet


def test_parse_blinkit_search_payload_handles_top_level_and_nested_snippets() -> None:
    payload = {
        "response": {
            "snippets": [
                {
                    "widget_type": "product_card_snippet_type_2",
                    "data": {
                        "product_id": "717708",
                        "brand_name": {"text": "Hot Wheels"},
                        "display_name": {"text": "Polestar Die Cast Car"},
                        "normal_price": {"text": "₹179"},
                        "inventory": 5,
                        "is_sold_out": False,
                        "media_container": {
                            "items": [{"image": {"url": "https://cdn.grofers.com/polestar.png"}}]
                        },
                    },
                },
                {
                    "data": {
                        "identity": {"id": "1413912"},
                        "name": {"text": "Hot Wheels Tooned Purple Passion Die Cast Car"},
                        "normal_price": {"text": "₹179"},
                        "inventory": 0,
                        "is_sold_out": True,
                        "image": {"url": "https://cdn.grofers.com/purple.png"},
                    }
                },
                {
                    "data": {
                        "identity": {"id": "recent_searches_pill_container"},
                        "items": [
                            {
                                "data": {
                                    "product_id": "999111",
                                    "display_name": {"text": "Hot Wheels Porsche 911 GT3 Car"},
                                    "normal_price": {"text": "₹549"},
                                    "inventory": 2,
                                    "is_sold_out": False,
                                }
                            }
                        ],
                    }
                },
            ]
        }
    }

    products = parse_blinkit_search_payload(payload)
    assert len(products) == 3

    p1, p2, p3 = products
    assert p1.site == "blinkit"
    assert p1.product_id == "717708"
    assert p1.name == "Hot Wheels Polestar Die Cast Car"
    assert p1.price == 179.0
    assert p1.in_stock is True
    assert p1.image_url == "https://cdn.grofers.com/polestar.png"
    assert p1.url == "https://blinkit.com/prn/hot-wheels-polestar-die-cast-car/prid/717708"

    assert p2.product_id == "1413912"
    assert p2.in_stock is False

    assert p3.product_id == "999111"
    assert p3.price == 549.0
    assert p3.in_stock is True


def test_parse_blinkit_skips_non_product_snippets() -> None:
    assert parse_blinkit_snippet({"data": {"identity": {"id": "banner_1"}}}) is None

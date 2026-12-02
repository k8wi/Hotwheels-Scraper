"""Unit tests for BigBasket API payload parsing."""

from app.scrapers.bigbasket import parse_bigbasket_api_payload, parse_bigbasket_api_product


def test_parse_bigbasket_api_payload_handles_stock_and_brand_prefix() -> None:
    payload = {
        "tabs": [
            {
                "product_info": {
                    "products": [
                        {
                            "id": "40312345",
                            "desc": "Die-Cast Toy Car Assorted 1:64",
                            "brand": {"name": "Hot Wheels"},
                            "absolute_url": "/pd/40312345/hot-wheels-die-cast-toy-car/",
                            "pricing": {
                                "discount": {
                                    "mrp": "179.00",
                                    "prim_price": {"sp": "169.00"},
                                }
                            },
                            "availability": {"avail_status": "001"},
                            "images": [{"s": "https://www.bbassets.com/img_s.jpg", "m": "https://www.bbassets.com/img_m.jpg"}],
                        },
                        {
                            "id": "40399999",
                            "desc": "Hot Wheels 5-Pack Gift Set",
                            "brand": {"name": "Hot Wheels"},
                            "absolute_url": "/pd/40399999/hot-wheels-5-pack/",
                            "pricing": {"discount": {"mrp": "899.00", "prim_price": {"sp": "899.00"}}},
                            "availability": {"avail_status": "003"},
                            "images": [],
                        },
                    ]
                }
            }
        ]
    }
    products = parse_bigbasket_api_payload(payload)
    assert len(products) == 2

    p1, p2 = products
    assert p1.site == "bigbasket"
    assert p1.product_id == "40312345"
    assert p1.name == "Hot Wheels Die-Cast Toy Car Assorted 1:64"
    assert p1.price == 169.0
    assert p1.in_stock is True
    assert p1.url == "https://www.bigbasket.com/pd/40312345/hot-wheels-die-cast-toy-car/"
    assert p1.image_url == "https://www.bbassets.com/img_m.jpg"

    assert p2.name == "Hot Wheels 5-Pack Gift Set"
    assert p2.price == 899.0
    assert p2.in_stock is False
    assert p2.image_url is None


def test_parse_bigbasket_skips_incomplete() -> None:
    assert parse_bigbasket_api_product({"desc": "No ID", "absolute_url": "/no-id"}) is None

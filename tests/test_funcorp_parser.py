"""Unit tests for FunCorp Shopify JSON parsing."""

from app.scrapers.funcorp import parse_funcorp_collection_products, parse_funcorp_suggest_products


def test_parse_funcorp_collection_products() -> None:
    items = [
        {
            "id": 9835402756396,
            "title": "Hot Wheels Nissan Skyline GT-R Die-Cast Car",
            "handle": "hot-wheels-nissan-skyline",
            "variants": [
                {"id": 1, "price": "549.00", "available": False},
                {"id": 2, "price": "499.00", "available": True},
            ],
            "images": [{"src": "https://cdn.shopify.com/skyline.webp"}],
        },
        {
            "id": 9835402756397,
            "title": "Hot Wheels Porsche 911 GT3 Car",
            "handle": "hot-wheels-porsche-911",
            "variants": [{"id": 3, "price": "179.00", "available": False}],
            "images": [],
        },
    ]
    products = parse_funcorp_collection_products(items)
    assert len(products) == 2

    p1, p2 = products
    assert p1.site == "funcorp"
    assert p1.price == 499.0
    assert p1.in_stock is True
    assert p1.url == "https://www.funcorp.in/products/hot-wheels-nissan-skyline"
    assert p1.image_url == "https://cdn.shopify.com/skyline.webp"

    assert p2.price == 179.0
    assert p2.in_stock is False
    assert p2.image_url is None


def test_parse_funcorp_suggest_products() -> None:
    items = [
        {
            "id": 111,
            "title": "Hot Wheels Neon Speeders Car",
            "url": "/products/hw-neon?variant=1",
            "price": "299.00",
            "available": True,
            "image": "https://cdn.shopify.com/neon.webp",
        }
    ]
    products = parse_funcorp_suggest_products(items)
    assert len(products) == 1
    assert products[0].url == "https://www.funcorp.in/products/hw-neon"
    assert products[0].in_stock is True

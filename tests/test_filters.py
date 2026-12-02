"""Unit tests for car-only Hot Wheels product filtering."""

from app.filters import is_hot_wheels_car


def test_keeps_hot_wheels_cars_and_multipacks() -> None:
    assert is_hot_wheels_car("Hot Wheels Die-Cast Toy Car Assorted")
    assert is_hot_wheels_car("Hot Wheels 5-Pack Gift Pack Toy Cars")
    assert is_hot_wheels_car("Hot Wheels Premium Car Culture Nissan Skyline GT-R")
    assert is_hot_wheels_car("Hot Wheels Monster Trucks 1:64 Scale")
    assert is_hot_wheels_car("Hot Wheels Fast & Furious Vehicle")
    assert is_hot_wheels_car("Hot Wheels Circle Tracker die-cast toy car #237/250 - LIght Blue")


def test_excludes_non_car_merchandise_and_tracks() -> None:
    assert not is_hot_wheels_car("Hot Wheels Kids School Backpack Blue")
    assert not is_hot_wheels_car("Hot Wheels Stainless Steel Water Bottle 500ml")
    assert not is_hot_wheels_car("Hot Wheels Cotton T-Shirt Red")
    assert not is_hot_wheels_car("Hot Wheels Track Builder Stunt Box Play Set")
    assert not is_hot_wheels_car("Hot Wheels Color Shifters Track and 1 Car - Multicolour")
    assert not is_hot_wheels_car("Hot Wheels Die Cast Free Wheel Bike - Red")
    assert not is_hot_wheels_car("Hot Wheels Pencil Pouch Stationery Set")
    assert not is_hot_wheels_car("Majorette Die Cast Racing Car")

from copy import deepcopy

import pytest

from shopee_mcp.listings import build, validate


def gtin(number):
    body = f"{number:012d}"
    total = sum(int(digit) * (3 if i % 2 == 0 else 1)
                for i, digit in enumerate(reversed(body)))
    return body + str((-total) % 10)


@pytest.fixture
def row():
    colors = ["Branca", "Preta"]
    sizes = ["4", "6", "8", "10", "12", "14", "16"]
    return {
        "product_id": "estampa-001", "title": "Camiseta infantil",
        "description": "Camiseta de algodão", "category_id": "categoria-a-confirmar",
        "attributes": {"material": "100% algodão"},
        "images": ["capa.jpg", "medidas.jpg"],
        "package": {"weight_kg": 0.2, "length_cm": 25, "width_cm": 20, "height_cm": 3},
        "colors": [{"name": color, "image": f"{color}.jpg"} for color in colors],
        "sizes": sizes,
        "variants": [
            {"sku": f"CAM-{color}-{size}", "color": color, "size": size,
             "gtin": gtin(i * len(sizes) + j + 1), "price": 49.9, "stock": 10}
            for i, color in enumerate(colors) for j, size in enumerate(sizes)
        ],
    }


def test_complete_grid_preserves_product_data(row):
    original = deepcopy(row)
    result = build([row])
    assert result["ok"] and result["product_count"] == 1 and result["variant_count"] == 14
    assert result["ready_for_upload"] is False
    draft = result["listings"][0]
    assert draft["variants"][0]["tier_index"] == [0, 0]
    assert draft["variants"][-1]["tier_index"] == [1, 6]
    assert [v["gtin"] for v in draft["variants"]] == [v["gtin"] for v in row["variants"]]
    assert draft["variation_levels"][0]["options"] == row["colors"]
    assert row == original


@pytest.mark.parametrize("change", [
    lambda r: r["variants"].pop(),
    lambda r: r["variants"].append(deepcopy(r["variants"][0])),
    lambda r: r["variants"][0].update(color="Azul"),
    lambda r: r["colors"].append({"name": "branca", "image": "outra.jpg"}),
    lambda r: r["colors"][0].update(image=""),
    lambda r: r["variants"][0].update(gtin=12345678),
    lambda r: r["variants"][0].update(gtin="0000000000018"),
    lambda r: r["variants"][0].update(stock=-1),
    lambda r: r["variants"][0].update(stock=True),
    lambda r: r["variants"][0].update(price=float("nan")),
    lambda r: r["variants"][0].update(price=0),
    lambda r: r["package"].update(weight_kg=0),
    lambda r: r.pop("package"),
    lambda r: r.update(access_token="private-secret"),
])
def test_invalid_rows_never_build_partial_listings(row, change):
    change(row)
    result = build([row])
    assert result["ok"] is False and result["errors"]
    assert "listings" not in result
    assert "private-secret" not in str(result)


@pytest.mark.parametrize("identifier", ["product_id", "sku", "gtin"])
def test_batch_duplicates(row, identifier):
    other = deepcopy(row)
    other["product_id"] = "estampa-002"
    for i, variant in enumerate(other["variants"]):
        variant.update(sku=f"OTHER-{i}", gtin=gtin(i + 100))
    if identifier == "product_id":
        other[identifier] = row[identifier].upper()
    else:
        other["variants"][0][identifier] = row["variants"][0][identifier]
    assert not validate([row, other])["ok"]


def test_equivalent_gtin_formats_are_duplicates(row):
    row["variants"][1]["gtin"] = "0" + row["variants"][0]["gtin"]
    assert not validate([row])["ok"]


def test_invalid_batch_and_error_location(row):
    assert not validate([])["ok"]
    row["variants"][0]["stock"] = -1
    result = validate([row])
    assert result["errors"][0]["row"] == 1
    assert result["errors"][0]["column"] == "variants.0.stock"


def test_calls_do_not_share_state(row):
    assert build([row]) == build([row])
    assert not build([])["ok"]
    assert validate([row])["ok"]

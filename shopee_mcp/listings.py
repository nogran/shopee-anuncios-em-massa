"""Local draft contract, not an Open Platform payload or official XLSX layout."""
from itertools import product
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Package(Model):
    weight_kg: Positive
    length_cm: Positive
    width_cm: Positive
    height_cm: Positive


class Color(Model):
    name: Text
    image: Text


class Variant(Model):
    sku: Text
    color: Text
    size: Text
    gtin: str
    price: Positive
    stock: Annotated[int, Field(ge=0)]

    @field_validator("gtin")
    @classmethod
    def valid_gtin(cls, value: str) -> str:
        # Retain the original string, including leading zeroes.
        if len(value) not in (8, 12, 13, 14) or not value.isascii() or not value.isdigit():
            raise ValueError("GTIN must be a string of 8, 12, 13 or 14 ASCII digits")
        total = sum(int(digit) * (3 if i % 2 == 0 else 1)
                    for i, digit in enumerate(reversed(value[:-1])))
        if (10 - total % 10) % 10 != int(value[-1]):
            raise ValueError("GTIN check digit is invalid")
        return value


def identity(value: str) -> str:
    return value.casefold()


class Listing(Model):
    product_id: Text
    title: Text
    description: Text
    category_id: Text
    attributes: dict[str, Text]
    images: Annotated[list[Text], Field(min_length=1)]
    package: Package
    colors: Annotated[list[Color], Field(min_length=1)]
    sizes: Annotated[list[Text], Field(min_length=1)]
    variants: Annotated[list[Variant], Field(min_length=1)]

    @model_validator(mode="after")
    def complete_grid(self):
        colors = [identity(color.name) for color in self.colors]
        sizes = [identity(size) for size in self.sizes]
        if len(set(colors)) != len(colors) or len(set(sizes)) != len(sizes):
            raise ValueError("Color and size options must be unique (case insensitive)")
        expected = set(product(colors, sizes))
        actual = [(identity(v.color), identity(v.size)) for v in self.variants]
        if len(set(actual)) != len(actual):
            raise ValueError("Duplicate color/size combination")
        if set(actual) != expected:
            raise ValueError("Variants must cover exactly the declared Color x Size grid")
        return self


class Batch(Model):
    rows: Annotated[list[Listing], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_identifiers(self):
        for label, values in (
            ("product_id", [identity(row.product_id) for row in self.rows]),
            ("sku", [identity(v.sku) for row in self.rows for v in row.variants]),
            ("gtin", [v.gtin.zfill(14) for row in self.rows for v in row.variants]),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"Duplicate {label} in batch")
        return self


def parse_rows(rows: list[Any]) -> tuple[Batch | None, list[dict]]:
    try:
        return Batch.model_validate({"rows": rows}), []
    except ValidationError as exc:
        # Do not include input values: they may contain private data or credentials.
        errors = []
        for error in exc.errors(include_input=False, include_url=False):
            location = error["loc"]
            index = location[1] if len(location) > 1 and isinstance(location[1], int) else None
            errors.append({
                "row": index + 1 if index is not None else None,
                "column": ".".join(map(str, location[2:])) or None,
                "message": error["msg"],
            })
        return None, errors


def validate(rows: list[Any]) -> dict:
    _, errors = parse_rows(rows)
    return {"ok": not errors, "errors": errors}


def build(rows: list[Any]) -> dict:
    batch, errors = parse_rows(rows)
    if batch is None:
        return {"ok": False, "errors": errors}
    listings = []
    for listing in batch.rows:
        draft = listing.model_dump(exclude={"colors", "sizes", "variants"})
        colors = {identity(color.name): i for i, color in enumerate(listing.colors)}
        sizes = {identity(size): i for i, size in enumerate(listing.sizes)}
        draft["variation_levels"] = [
            {"name": "Cor", "options": [color.model_dump() for color in listing.colors]},
            {"name": "Tamanho", "options": [{"name": size} for size in listing.sizes]},
        ]
        draft["variants"] = [
            {**variant.model_dump(exclude={"color", "size"}),
             "tier_index": [colors[identity(variant.color)], sizes[identity(variant.size)]]}
            for variant in listing.variants
        ]
        listings.append(draft)
    return {
        "ok": True, "errors": [], "marketplace": "shopee", "schema_version": "draft-v1",
        "mode": "preview", "ready_for_upload": False,
        "limitations": [
            "Draft-only mode does not validate against the basic XLSX template or category requirements.",
            "Duplicates checked within this batch only; existing shop listings were not queried.",
            "Image references were preserved, not read, uploaded or audited.",
        ],
        "product_count": len(listings),
        "variant_count": sum(len(row.variants) for row in batch.rows),
        "listings": listings,
    }

"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from tmall import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # One product, complete: title, price, pictures, description images, category path,
    # latest review, review tags, saves and its shop's scores (a Pandora Moments silver bracelet)
    save("products_details.json", run(schemas.ProductSchema, api.product_details, product='TEJSc0dYRTl0cm5MQk9PRUpVZTF1Zz09'))

    # What Tmall's search box suggests for a few typed letters
    save("products_suggestions.json", run(schemas.SuggestionsSchema, api.products_suggestions, query='nike'))

    # 20 products for a keyword with price, promotion, shop rating and saves, plus brand facets
    save("products_search.json", run(schemas.ProductSearchSchema, api.products_search, query='necklace'))

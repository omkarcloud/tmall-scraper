"""Marshmallow request schemas for every /tmall/* route.

ONE param per input, a bare id OR a link of the site in the same param:

    shop       a shop's slug (`xiaomi`, the name its own host starts with),
               its numeric shop id (`104736810`) OR any link of the shop
               (xiaomi.tmall.com, swanson.tmall.hk, shop104736810.taobao.com)
    product    the product id of the visitor site (the `id` of a
               /tmall/shops/products row, a 32-character token) OR that
               row's link. Tmall's own product page is open only to a
               signed-in visitor, so a numeric id is refused here with the
               way to get the token.
    products   (/tmall/products/stats) numeric product ids OR
               detail.tmall.com links, comma separated
"""
from marshmallow import ValidationError, missing, pre_load

from schema_fields import BaseSchema as _SharedBaseSchema
from schema_fields import ChoiceField, CommaListField, QueryField, RefField
from tmall import refs


class BaseSchema(_SharedBaseSchema):
    """The base of every /tmall/* schema."""

    @pre_load
    def empty_is_absent(self, data, **kwargs):
        """An optional param sent empty (`sort=`: a form or an automation
        that sends every field) is the absent param, so it takes its default.
        A required param sent empty is still refused."""
        required = {field.data_key or name for name, field in self.fields.items() if field.required}
        return {key: value for key, value in data.items()
                if key in required or not (isinstance(value, str) and not value.strip())}


class ShopRefField(RefField):
    resolver = staticmethod(refs.resolve_shop)


class ProductRefField(RefField):
    resolver = staticmethod(refs.resolve_product)


class ItemsField(CommaListField):
    """'1058782258265, https://detail.tmall.com/item.htm?id=1081525478551'
    -> ['1058782258265', '1081525478551'] (deduped, in the order given)."""

    def __init__(self, **kwargs):
        # required: the shared field's own default (None) must not be set beside it
        kwargs.update(required=True, load_default=missing)
        super().__init__(upper=False, max_items=refs.MAX_STATS_PRODUCTS, **kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        items = super()._deserialize(value, attr, data, **kwargs)
        if not items:
            raise ValidationError("Must not be empty.")
        try:
            return list(dict.fromkeys(refs.resolve_item(item) for item in items))
        except ValueError as e:
            raise ValidationError(str(e))


_SHOP_HELP = ("a shop's slug (xiaomi, from xiaomi.tmall.com), its numeric shop id (104736810) "
              "or a link of the shop (tmall.com, tmall.hk)")


class ShopSchema(BaseSchema):
    shop = ShopRefField(metadata={"description": _SHOP_HELP})


_SORT_HELP = "default, sales, newest, credit, price_asc or price_desc"


class ShopProductsSchema(BaseSchema):
    shop = ShopRefField(metadata={"description": _SHOP_HELP})
    sort = ChoiceField(list(refs.SHOP_SORTS), load_default="default", metadata={
        "description": _SORT_HELP})


class ProductSearchSchema(BaseSchema):
    query = QueryField(max_length=100, metadata={"description": "product keywords, e.g. 手机壳 or iphone"})
    sort = ChoiceField(list(refs.SEARCH_SORTS), load_default="default", metadata={
        "description": _SORT_HELP})


class ProductSchema(BaseSchema):
    product = ProductRefField(metadata={
        "description": "the `id` of a product from /tmall/shops/products (a 32-character token), "
                       "or that product's `link`"})


class ProductStatsSchema(BaseSchema):
    products = ItemsField(metadata={
        "description": f"1 to {refs.MAX_STATS_PRODUCTS} numeric product ids (1058782258265, the `item_id` of a "
                       "/tmall/shops/products row) or detail.tmall.com product links, comma separated"})


class SuggestionsSchema(BaseSchema):
    query = QueryField(max_length=100, metadata={"description": "the text typed so far, e.g. 手机 or nike"})

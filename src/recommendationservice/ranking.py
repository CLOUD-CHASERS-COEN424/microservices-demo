"""Rule-based cross-sells used by both RecommendationService entry points."""

COMPLEMENTS = {
    "66VCHSJNUP": ("OLJCESPC7Z",),             # Tank Top → Sunglasses
    "KITCH001": ("6E92ZMYYFZ", "KITCH002"),    # Coffee Dripper → Mug, Bean Canister
    "0PUK6V6EV0": ("HOME00001",),             # Candle Holder → Soy Candle
    "2ZYFJ3GM2N": ("HAIR0001", "HAIR0003"),   # Hairdryer → Hairbrush, Heat Protectant
    "L9ECAV7KIM": ("BELT00001",),             # Loafers → Leather Belt
}


def rank_products(categories_by_id, cart_ids, limit=5):
    """Return distinct out-of-cart SKUs ranked by complement votes, category votes, then ID."""
    cart = set(cart_ids).intersection(categories_by_id)
    cart_categories = [set(categories_by_id[sku]) for sku in cart]
    complement_votes = {}
    for sku in cart:
        for complement in COMPLEMENTS.get(sku, ()):
            complement_votes[complement] = complement_votes.get(complement, 0) + 1

    def sort_key(sku):
        categories = categories_by_id[sku]
        shared = sum(not group.isdisjoint(categories) for group in cart_categories)
        return (-complement_votes.get(sku, 0), -shared, sku)

    eligible = categories_by_id.keys() - cart
    return sorted(eligible, key=sort_key)[:limit]

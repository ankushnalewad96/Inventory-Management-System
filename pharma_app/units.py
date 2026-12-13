"""
Unit conversion: buy in one unit, stock and sell in another.

    Product.unit              base unit (stocked and sold in it), e.g. "pc"
    Product.purchase_unit     optional bigger unit it is bought in, e.g. "Box"
    Product.conversion_factor base units in one purchase unit, e.g. 100

Only active for shops with features.unit_conversion. When the feature is
off, every quantity is in the base unit (factor 1).
"""

from decimal import Decimal, InvalidOperation

from .quantities import QUANTITY_PLACES, QUANTITY_STEP, QuantityError
from django.utils.translation import gettext

ONE = Decimal("1")


def conversion_factor_for(product, unit, features):
    """
    Base units in one `unit` of `product` for a purchase line.

    Returns the product's factor when the line is entered in the
    product's purchase unit and the shop uses unit conversion;
    otherwise 1 (the line is in base units).
    """

    if (
        features.unit_conversion
        and product.has_purchase_unit
        and unit is not None
        and unit.id == product.purchase_unit_id
    ):
        return product.conversion_factor

    return ONE


def to_base_quantity(quantity, factor, label, *, allow_fraction):
    """
    quantity x factor in base units, with at most 3 decimals and, for
    shops without loose quantities, a whole number.
    """

    base = Decimal(quantity) * Decimal(factor)

    if base.normalize().as_tuple().exponent < -QUANTITY_PLACES:
        raise QuantityError((gettext('%(label)s gives more than %(QUANTITY_PLACES)s decimal places in base units.') % {'label': label, 'QUANTITY_PLACES': QUANTITY_PLACES}))

    if not allow_fraction and base != base.to_integral_value():
        raise QuantityError((gettext('%(label)s must come to a whole number of base units for this shop.') % {'label': label}))

    return base.quantize(QUANTITY_STEP)


def clean_purchase_unit(base_unit_id, purchase_unit_id, factor_value, features, units):
    """
    Validate a product's purchase unit + conversion factor from a form.

    `units` is the Unit queryset/model used to look the unit up.
    Returns (purchase_unit or None, factor). With the feature off, or no
    purchase unit chosen, the product has no purchase unit (factor 1).
    Raises QuantityError with a user-friendly message.
    """

    purchase_unit_id = (str(purchase_unit_id or "")).strip()

    if not features.unit_conversion or not purchase_unit_id:
        return None, ONE

    if not purchase_unit_id.isdigit():
        raise QuantityError(gettext('Please select a valid purchase unit.'))

    purchase_unit = units.filter(pk=purchase_unit_id).first()

    if purchase_unit is None:
        raise QuantityError(gettext('Please select a valid purchase unit.'))

    if str(purchase_unit.id) == str(base_unit_id):
        raise QuantityError(gettext('Purchase unit must be different from the selling unit.'))

    text = (str(factor_value or "")).strip()

    try:
        factor = Decimal(text)
    except (InvalidOperation, ValueError):
        raise QuantityError(gettext('Enter how many selling units are in one purchase unit.'))

    if not factor.is_finite() or factor <= ONE:
        raise QuantityError(gettext('Conversion must be more than 1 (e.g. 1 Box = 100 pc).'))

    if factor.normalize().as_tuple().exponent < -QUANTITY_PLACES:
        raise QuantityError((gettext('Conversion can have at most %(QUANTITY_PLACES)s decimal places.') % {'QUANTITY_PLACES': QUANTITY_PLACES}))

    if not features.decimal_quantity and factor != factor.to_integral_value():
        raise QuantityError(gettext('Conversion must be a whole number for this shop.'))

    return purchase_unit, factor.quantize(QUANTITY_STEP)


# ---------------------------------------------------------------------------
# Unit names typed by shops (units are one list shared by all shops)
# ---------------------------------------------------------------------------

# Words that mean the same unit: a shop typing "pcs" or "nos" gets the existing
# piece unit instead of a near-copy.
UNIT_SYNONYMS = [
    {"pc", "pcs", "piece", "pieces", "nos", "no", "number", "numbers", "unit", "units"},
    {"strip", "strips", "stp", "st"},
    {"box", "boxes", "bx"},
    {"bottle", "bottles", "btl", "bt"},
    {"pack", "packs", "packet", "packets", "pkt", "pk"},
    {"jar", "jars", "jr"},
    {"tube", "tubes", "tb"},
    {"kg", "kgs", "kilo", "kilogram", "kilograms"},
    {"g", "gm", "gms", "gram", "grams"},
    {"l", "ltr", "litre", "litres", "liter", "liters"},
    {"ml", "millilitre", "milliliter"},
    {"dozen", "dz", "dzn"},
    {"pair", "pairs"},
    {"set", "sets"},
    {"roll", "rolls"},
    {"m", "mtr", "metre", "meter", "metres", "meters"},
    {"carton", "cartons", "ctn"},
    {"bag", "bags"},
    {"can", "cans"},
    {"sachet", "sachets"},
    {"vial", "vials"},
    {"ampoule", "ampoules", "amp"},
]


def _unit_key(text):
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def unit_name_problem(text):
    """Why a typed unit name can't be used, or None. A unit is a word: Pcs, Box, Kg."""

    text = str(text or "").strip()
    if not text:
        return gettext('Unit name is required.')
    if not any(ch.isalpha() for ch in text):
        return gettext('A unit must be a word like Pcs, Box, Strip or Kg, not a number.')
    if len(text) > 20:
        return gettext('Unit name is too long (20 characters at most).')
    return None


def find_or_make_unit(text, units):
    """
    The existing unit for a typed name (same name, short name or a word that
    means the same: "pcs" = "Nos"), else a new one. `units` is the Unit model's
    manager. Returns (unit, created).
    """

    text = " ".join(str(text).split())
    key = _unit_key(text)
    same = next((group for group in UNIT_SYNONYMS if key in group), {key})
    for unit in units.all():
        if _unit_key(unit.short_name) in same or _unit_key(unit.name) in same:
            return unit, False
    return units.create(name=text[:50], short_name=text[:10]), True


def looks_wrong(unit):
    """A unit whose names have no letter ("20", "1"): typed by mistake."""

    return not any(ch.isalpha() for ch in f"{unit.name}{unit.short_name}")


def unit_links(unit_model):
    """(model, field name) for every table that points at a unit (products, bills...)."""

    links = []
    for field in unit_model._meta.get_fields(include_hidden=True):
        if field.auto_created and not field.concrete and (field.one_to_many or field.one_to_one):
            links.append((field.related_model, field.field.name))
    return links


def unit_usage(unit):
    """How many records (products, bill lines...) use this unit."""

    return sum(model._base_manager.filter(**{name: unit}).count() for model, name in unit_links(type(unit)))


def merge_units(sources, target):
    """
    Move everything that uses the `sources` units to `target`, then delete the
    sources. Used to clean up units typed by mistake ("20" -> "Pcs").
    Returns the number of records moved.
    """

    from django.db import transaction

    sources = [u for u in sources if u.pk != target.pk]
    moved = 0
    with transaction.atomic():
        for model, name in unit_links(type(target)):
            moved += model._base_manager.filter(**{f"{name}__in": sources}).update(**{name: target})
        for unit in sources:
            unit.delete()
    return moved

"""Merge private legacy seed into gaps only. No database access or tariff literals."""
from copy import deepcopy
from catalog import PAGE_SIZES, normalize_catalog
from production_costs import COST_KEY
from pricing import PRICING_KEY


def fill_gaps(existing, fallback):
    """Never replace 0, False, an existing list, or configured value."""
    if existing is None:
        return deepcopy(fallback)
    if isinstance(existing, dict) and isinstance(fallback, dict):
        result = deepcopy(existing)
        for key, value in fallback.items():
            result[key] = fill_gaps(result.get(key), value)
        return result
    return deepcopy(existing)


def merge_seed(existing, seed):
    if not isinstance(seed, dict) or not isinstance(seed.get(COST_KEY), dict) or not isinstance(seed.get(PRICING_KEY), dict):
        raise ValueError('File migrasi tidak valid.')
    # Only policy/config keys are accepted; no credentials or unrelated fields.
    allowed = {k: seed[k] for k in (COST_KEY, PRICING_KEY, 'simplex', 'hardcover', 'dp') if k in seed}
    base = deepcopy(existing)
    old_costs = base.get(COST_KEY) or {}
    # Preserve old B5 legacy override in both families unless separately set.
    rates = old_costs.get('rates') or {}
    if 'B5' in rates:
        for family in ('B5 ISO', 'B5 JIS'):
            rates[family] = fill_gaps(rates.get(family), rates['B5'])
    if old_costs:
        old_costs['rates'] = rates
        base[COST_KEY] = old_costs
    merged = fill_gaps(base, allowed)
    # When a v2 catalog already exists, merge missing paper rates from the private seed;
    # do not reactivate any previously disabled entry, or copy a legacy finishing bundle into detail rates.
    current_catalog = old_costs.get('catalog')
    if current_catalog is not None:
        defaults = normalize_catalog(allowed[COST_KEY])
        for name, item in defaults['papers'].items():
            if name in current_catalog.get('papers', {}):
                merged[COST_KEY]['catalog']['papers'][name] = fill_gaps(current_catalog['papers'][name], item)
    return merged

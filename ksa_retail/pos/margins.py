"""Minimum selling rate: valuation rate plus a margin.

Margin: from the item's Brand, "Minimum Margin" read per its "Minimum Margin Type": an
amount per stock unit, or a percentage of the valuation rate (none set: the valuation rate
itself is the minimum). Valuation rate (per stock UOM): the
item's Bin in the selling warehouse, else its stock-weighted valuation across warehouses,
else its last purchase rate. An item with no valuation yet has no minimum.

The check uses each line's net rate, after the transaction discount and before VAT, so a
discount cannot take a line below the minimum either. Users with the role set in KSA POS
Settings ("Role Allowed to Sell Below Minimum Rate") are not stopped.
"""

import frappe
from frappe import _
from frappe.utils import flt

MONEY_EPSILON = 0.005


def valuation_rates(item_codes, warehouse: str | None) -> dict[str, float]:
	codes = sorted(set(item_codes or []))
	if not codes:
		return {}
	rates: dict[str, float] = {}
	if warehouse:
		for code, rate in frappe.db.sql(
			"""select item_code, valuation_rate from `tabBin`
			where warehouse = %s and item_code in %s and valuation_rate > 0""",
			(warehouse, tuple(codes)),
		):
			rates[code] = flt(rate)
	missing = [c for c in codes if c not in rates]
	if missing:
		for code, rate in frappe.db.sql(
			"""select item_code, sum(stock_value) / sum(actual_qty) from `tabBin`
			where item_code in %s and actual_qty > 0 and stock_value > 0
			group by item_code""",
			(tuple(missing),),
		):
			if flt(rate) > 0:
				rates[code] = flt(rate)
	missing = [c for c in codes if c not in rates]
	if missing:
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", missing]},
			fields=["name", "last_purchase_rate", "valuation_rate"],
		):
			rate = flt(row.last_purchase_rate) or flt(row.valuation_rate)
			if rate > 0:
				rates[row.name] = rate
	return rates


def item_margins(item_codes) -> dict[str, tuple[str, float]]:
	"""{item_code: (margin type "Amount" | "Percentage", value)} from each item's Brand
	(one query)."""
	codes = sorted(set(item_codes or []))
	brand_meta = frappe.get_meta("Brand")
	if not codes or not brand_meta.has_field("ksa_min_margin"):
		return dict.fromkeys(codes, ("Amount", 0.0))
	type_col = "brand.ksa_min_margin_type" if brand_meta.has_field("ksa_min_margin_type") else "'Amount'"
	rows = frappe.db.sql(
		f"""select item.name, {type_col}, brand.ksa_min_margin
		from `tabItem` item left join `tabBrand` brand on brand.name = item.brand
		where item.name in %s""",
		(tuple(codes),),
	)
	margins = {code: (margin_type or "Amount", flt(value)) for code, margin_type, value in rows}
	return {code: margins.get(code, ("Amount", 0.0)) for code in codes}


def minimum_rates(item_codes, warehouse: str | None) -> dict[str, dict]:
	"""{item_code: {valuation_rate, margin (amount), margin_type, margin_value, min_rate}} per
	stock UOM; min_rate 0 = no minimum."""
	valuations = valuation_rates(item_codes, warehouse)
	margins = item_margins(item_codes)
	result = {}
	for code in set(item_codes or []):
		valuation = valuations.get(code, 0.0)
		margin_type, value = margins.get(code, ("Amount", 0.0))
		margin = valuation * value / 100 if margin_type == "Percentage" else value
		result[code] = {
			"valuation_rate": valuation,
			"margin": flt(margin, 2),
			"margin_type": margin_type,
			"margin_value": value,
			"min_rate": flt(valuation + margin, 2) if valuation > 0 else 0.0,
		}
	return result


def line_minimums(order) -> list[float]:
	"""Minimum rate per order line, in the line's UOM (0 = none)."""
	by_warehouse: dict = {}
	for row in order.items:
		by_warehouse.setdefault(row.warehouse or order.get("set_warehouse"), set()).add(row.item_code)
	minimums = {wh: minimum_rates(codes, wh) for wh, codes in by_warehouse.items()}
	return [
		flt(
			minimums[row.warehouse or order.get("set_warehouse")][row.item_code]["min_rate"]
			* flt(row.conversion_factor or 1),
			2,
		)
		for row in order.items
	]


def can_sell_below_minimum() -> bool:
	from ksa_retail.pos import settings

	role = settings.get().below_minimum_role
	return bool(role) and role in frappe.get_roles()


def validate_order(order) -> None:
	"""Stops the order when any line's net rate is below its minimum."""
	if can_sell_below_minimum():
		return
	problems = []
	for row, minimum in zip(order.items, line_minimums(order), strict=True):
		net_rate = flt(row.net_rate) or flt(row.rate)
		if minimum > 0 and net_rate < minimum - MONEY_EPSILON:
			problems.append(
				_("{0}: rate {1} is below the minimum {2}").format(
					row.item_code,
					frappe.format(net_rate, "Currency"),
					frappe.format(minimum, "Currency"),
				)
			)
	if problems:
		frappe.throw(
			"<br>".join(problems),
			title=_("Rate Below Minimum Margin"),
		)

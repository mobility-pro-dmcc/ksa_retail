import frappe

from ksa_retail.pos import catalog, dimensions, inputs, pricing
from ksa_retail.pos.permissions import pos_endpoint


@frappe.whitelist()
@pos_endpoint
def search_items(
	query: str = "", brand: str | None = None, start: int = 0, page_length: int = 24, in_stock: int = 0
):
	return catalog.search_items(query, brand, start, page_length, in_stock)


@frappe.whitelist()
@pos_endpoint
def get_dimension_values(fieldname: str):
	return dimensions.allowed_values(fieldname)


@frappe.whitelist()
@pos_endpoint
def search_suppliers(query: str = ""):
	return catalog.search_suppliers(query)


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def quote_sale(customer: str | None = None, lines=None, discount=None):
	"""Totals of the cart as ERPNext will calculate them (nothing is saved)."""
	return pricing.quote(
		customer,
		inputs.sale_lines(lines, dimensions.source_fields()),
		inputs.discount(discount),
	)


@frappe.whitelist()
@pos_endpoint
def purchase_rates(item_codes=None, supplier: str | None = None):
	"""Suggested purchase rates (stock UOM) for "Order from supplier" lines."""
	from ksa_retail.purchasing import default_purchase_rates

	codes = inputs.parse_json(item_codes, expected=list, default=[])
	if len(codes) > inputs.MAX_LINES:
		frappe.throw(frappe._("Too many items."))
	supplier = inputs.text(supplier, "Supplier")
	if supplier:
		frappe.has_permission("Supplier", "read", doc=supplier, throw=True)
	return default_purchase_rates([str(c) for c in codes], supplier)


@frappe.whitelist()
@pos_endpoint
def get_item_form():
	from ksa_retail.pos import items

	return items.item_form()


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def create_item(values):
	from ksa_retail.pos import items

	return items.create_item(inputs.parse_json(values, expected=dict, default={}))


@frappe.whitelist()
@pos_endpoint
def get_supplier_form():
	from ksa_retail.pos import suppliers

	return suppliers.registration_form()


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def register_supplier(values):
	from ksa_retail.pos import suppliers

	return suppliers.register(inputs.parse_json(values, expected=dict, default={}))


@frappe.whitelist()
@pos_endpoint
def get_brand_form():
	from ksa_retail.pos import items

	return items.brand_form()


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def create_brand(values):
	from ksa_retail.pos import items

	return items.create_brand(inputs.parse_json(values, expected=dict, default={}))

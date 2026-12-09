"""Quotations in the POS, for a Lead or a Customer.

A quotation is priced exactly like a sale (price list, rates typed by the cashier, the
transaction discount, VAT, the minimum rate) and takes no payment. While open (until
ordered, lost or past Valid Till) it holds its quantities like a Sales Order, so it can
only quote what is available. It is submitted when saved, valid for VALID_DAYS by default.

"Make Sales Order" uses ERPNext's own mapping (the quotation becomes Ordered). A lead's
quotation needs the lead's customer first: the POS registers it from the lead (Customer
"From Lead"), and ERPNext then uses that customer for the order.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate, nowdate

from ksa_retail.pos import dimensions, margins, pricing, stock
from ksa_retail.pos.context import get_context, require_warehouse
from ksa_retail.pos.inputs import Discount, SaleLine

VALID_DAYS = 15
PARTY_TYPES = ("Customer", "Lead")
CLOSED_STATUSES = ("Ordered", "Lost", "Cancelled", "Expired")
PAGE_SIZE = 20
PREVIEW_ITEMS = 3


# --------------------------------------------------------------------------- create
def build_quotation(
	party_type: str, party: str, lines: list[SaleLine], discount: Discount | None, valid_till=None
):
	if party_type not in PARTY_TYPES:
		frappe.throw(_("Invalid request data."))
	if not party or not frappe.db.exists(party_type, party):
		frappe.throw(_("Select a customer or a lead first."))
	frappe.has_permission(party_type, "read", doc=party, throw=True)
	if not lines:
		frappe.throw(_("Add items to the quotation."))
	context = get_context()
	warehouse = require_warehouse()
	today = getdate()
	valid_till = getdate(valid_till) if valid_till else getdate(add_days(today, VALID_DAYS))
	if valid_till < today:
		frappe.throw(_("Valid Till cannot be before today."))

	quotation = frappe.new_doc("Quotation")
	quotation.update(
		{
			"quotation_to": party_type,
			"party_name": party,
			"company": context.company,
			"transaction_date": nowdate(),
			"valid_till": valid_till,
			"order_type": "Sales",
			"selling_price_list": context.price_list,
		}
	)
	if context.tax_template:
		quotation.taxes_and_charges = context.tax_template
	for line in lines:
		row = quotation.append("items", {"item_code": line.item_code, "qty": line.qty, "warehouse": warehouse})
		for dimension in dimensions.order_line_dimensions():
			if line.dims.get(dimension.source) and row.meta.has_field(dimension.source):
				row.set(dimension.source, line.dims[dimension.source])
		pricing._require_dimensions(row, line)

	quotation.run_method("set_missing_values")
	pricing._apply_rate_overrides(quotation, lines)
	if not quotation.get("taxes") and hasattr(quotation, "set_taxes"):
		quotation.set_taxes()
	pricing._apply_discount(quotation, discount)
	quotation.calculate_taxes_and_totals()
	return quotation


def create(party_type: str, party: str, lines: list[SaleLine], discount: Discount | None, valid_till=None) -> dict:
	from ksa_retail.pos import settings

	settings.require_quotations()
	frappe.has_permission("Quotation", "submit", throw=True)
	quotation = build_quotation(party_type, party, lines, discount, valid_till)
	# an open quotation holds its stock (see stock.get_stock): never more than is available
	stock.validate_order_availability(quotation, require_warehouse())
	margins.validate_order(quotation)
	quotation.insert()
	quotation.submit()
	return detail(quotation.name)


# --------------------------------------------------------------------------- read
def cards(party_type: str, party: str, start: int = 0, page_length: int = PAGE_SIZE) -> list[dict]:
	if party_type not in PARTY_TYPES or not party:
		return []
	rows = frappe.get_list(
		"Quotation",
		filters={"quotation_to": party_type, "party_name": party, "docstatus": ["<", 2]},
		fields=["name", "transaction_date", "valid_till", "status", "grand_total", "rounded_total", "docstatus"],
		order_by="transaction_date desc, creation desc",
		start=cint(start),
		limit_page_length=min(cint(page_length) or PAGE_SIZE, 100),
	)
	if not rows:
		return []
	items: dict[str, list] = {}
	for item in frappe.get_all(
		"Quotation Item",
		filters={"parent": ["in", [r.name for r in rows]]},
		fields=["parent", "item_code", "item_name", "qty"],
		order_by="idx asc",
	):
		items.setdefault(item.parent, []).append(item)
	return [
		{
			"name": r.name,
			"date": r.transaction_date,
			"valid_till": r.valid_till,
			"status": _status(r),
			"total": flt(r.rounded_total) or flt(r.grand_total),
			"item_count": len(items.get(r.name, [])),
			"items": [
				{"item_code": i.item_code, "item_name": i.item_name, "qty": flt(i.qty)}
				for i in items.get(r.name, [])[:PREVIEW_ITEMS]
			],
		}
		for r in rows
	]


def detail(name: str) -> dict:
	quotation = frappe.get_doc("Quotation", name)
	quotation.check_permission("read")
	dims = dimensions.order_line_dimensions()
	status = _status(quotation)
	customer = (
		quotation.party_name
		if quotation.quotation_to == "Customer"
		else frappe.db.get_value("Customer", {"lead_name": quotation.party_name}, "name")
	)
	sales_orders = sorted(
		set(
			frappe.get_all(
				"Sales Order Item",
				filters={"prevdoc_docname": name, "docstatus": 1},
				pluck="parent",
			)
		)
	)
	return {
		"name": quotation.name,
		"party_type": quotation.quotation_to,
		"party": quotation.party_name,
		"party_name": quotation.customer_name or quotation.party_name,
		"customer": customer,
		"date": quotation.transaction_date,
		"valid_till": quotation.valid_till,
		"status": status,
		"docstatus": quotation.docstatus,
		"lines": [
			{
				"item_code": row.item_code,
				"item_name": row.item_name,
				"qty": flt(row.qty),
				"rate": flt(row.rate),
				"amount": flt(row.amount),
				"dims": {d.source: row.get(d.source) for d in dims},
			}
			for row in quotation.items
		],
		"totals": pricing.totals(quotation),
		"total": flt(quotation.get("rounded_total")) or flt(quotation.grand_total),
		"sales_orders": sales_orders,
		"can_order": quotation.docstatus == 1 and status not in CLOSED_STATUSES,
		"can_lose": quotation.docstatus == 1 and status not in CLOSED_STATUSES and not sales_orders,
	}


def _status(quotation) -> str:
	status = cstr(quotation.get("status"))
	if status not in CLOSED_STATUSES and quotation.get("valid_till") and getdate(quotation.valid_till) < getdate():
		return "Expired"
	return status


# --------------------------------------------------------------------------- lost
def lost_reasons() -> list[str]:
	"""The Quotation Lost Reasons to choose from."""
	return frappe.get_list("Quotation Lost Reason", pluck="name", order_by="name asc", limit_page_length=500)


def mark_lost(name: str, reason: str | None = None) -> dict:
	"""Lost, with a reason from the Quotation Lost Reason list; a new reason is added to it."""
	quotation = frappe.get_doc("Quotation", name)
	quotation.check_permission("write")
	if quotation.docstatus != 1:
		frappe.throw(_("Only a submitted quotation can be marked lost."))
	reason = cstr(reason).strip()
	if not reason:
		frappe.throw(_("Choose a reason or enter a new one."), title=_("Missing Value"))
	if not frappe.db.exists("Quotation Lost Reason", reason):
		frappe.has_permission("Quotation Lost Reason", "create", throw=True)
		frappe.get_doc({"doctype": "Quotation Lost Reason", "order_lost_reason": reason}).insert()
	quotation.declare_enquiry_lost([{"lost_reason": reason}], [], reason)
	return detail(name)


# --------------------------------------------------------------------------- to Sales Order
def sales_order_from(quotation_name: str):
	"""The Sales Order ERPNext makes from the quotation (unsaved), for the POS warehouse."""
	from erpnext.selling.doctype.quotation.quotation import make_sales_order

	quotation = frappe.get_doc("Quotation", quotation_name)
	quotation.check_permission("read")
	info = detail(quotation_name)
	if not info["can_order"]:
		frappe.throw(_("Quotation {0} is {1}.").format(quotation_name, _(info["status"])))
	if not info["customer"]:
		frappe.throw(
			_("Register lead {0} as a customer first.").format(quotation.party_name), title=_("Customer Needed")
		)
	warehouse = require_warehouse()
	order = make_sales_order(quotation_name)
	order.delivery_date = nowdate()
	order.set_warehouse = warehouse
	for row in order.items:
		row.warehouse = warehouse
		row.delivery_date = nowdate()
		for dimension in dimensions.order_line_dimensions():
			if dimension.required and not row.get(dimension.source):
				frappe.throw(
					_("Select {0} for {1}.").format(_(dimension.label), row.item_code), title=_("Missing Value")
				)
	order.calculate_taxes_and_totals()  # the quoted rates and discount stay as they are
	return order

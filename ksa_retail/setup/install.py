"""Schema setup for the KSA Retail POS.

Applied by the patch `ksa_retail.patches.v1_0.add_pos_custom_fields`, on
fresh install (patches are skipped there) and whenever an Inventory Dimension
is saved. Idempotent.

1. Inventory Dimensions (e.g. "Production Year") are only added by ERPNext to
   stock transactions. The POS records the chosen dimension value on the
   Sales Order line so it flows to the Delivery Note / Sales Invoice through
   the standard mappers (same fieldname => copied by get_mapped_doc).
2. A hidden `ksa_pos_ref` field on Sales Order and Payment Entry stores the
   client transaction id, used to block duplicate submissions.
3. `ksa_min_margin_type` / `ksa_min_margin` on Brand: the minimum margin over valuation
   rate the POS allows when selling an item of that brand (an amount or a percentage).
4. `ksa_supplier` on Sales Order Item and `ksa_sales_order` on Purchase Invoice and
   Purchase Receipt: order lines bought from a supplier and the documents buying them.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def after_install(*args, **kwargs):
	setup_custom_fields()

	from ksa_retail.setup.server_scripts import install as install_batch_server_scripts

	install_batch_server_scripts()


def on_inventory_dimension_update(doc=None, method=None):
	setup_custom_fields()


def setup_custom_fields():
	if "erpnext" not in frappe.get_installed_apps():
		return

	fields = {
		"Sales Order": [_pos_ref_field("customer")],
		"Payment Entry": [_pos_ref_field("party")],
		**MARGIN_FIELDS,
	}
	for doctype, extra in SUPPLIER_PURCHASE_FIELDS.items():
		fields.setdefault(doctype, []).extend(extra)

	so_item_fields = []
	for dim in get_inventory_dimensions():
		if frappe.get_meta("Sales Order Item").has_field(dim.source_fieldname):
			continue
		so_item_fields.append(
			{
				"fieldname": dim.source_fieldname,
				"label": dim.dimension_name,
				"fieldtype": "Link",
				"options": dim.reference_document,
				"insert_after": "warehouse",
				"in_list_view": 0,
				"allow_on_submit": 0,
				"search_index": 1,
				"module": "Ksa Retail",
			}
		)
	if so_item_fields:
		fields["Sales Order Item"] = so_item_fields

	create_custom_fields(fields, ignore_validate=True, update=True)


# Minimum selling rate = valuation rate + the Brand's margin (an amount per stock unit).
MARGIN_FIELDS = {
	"Brand": [
		{
			"fieldname": "ksa_min_margin_type",
			"label": "Minimum Margin Type",
			"fieldtype": "Select",
			"options": "Amount\nPercentage",
			"default": "Amount",
			"insert_after": "custom_origin",
			"allow_in_quick_entry": 1,
			"description": "KSA Retail POS: Amount = a fixed amount over the valuation rate; "
			"Percentage = a percentage of the valuation rate.",
			"module": "Ksa Retail",
		},
		{
			"fieldname": "ksa_min_margin",
			"label": "Minimum Margin",
			"fieldtype": "Float",
			"insert_after": "ksa_min_margin_type",
			"allow_in_quick_entry": 1,
			"non_negative": 1,
			"description": "KSA Retail POS: an item of this brand cannot be sold below its valuation "
			"rate plus this margin: an amount per stock unit, or a percentage of the valuation rate "
			"(Minimum Margin Type).",
			"module": "Ksa Retail",
		},
	],
}
# replaced by the Brand margin (amount instead of percent)
OBSOLETE_FIELDS = ("Item-ksa_min_margin_percent", "Selling Settings-ksa_min_margin_percent")


# "Order from supplier" in the POS: the order line is bought with a Purchase Invoice
# (Update Stock on) into our warehouse, then delivered like any other line.
SUPPLIER_PURCHASE_FIELDS = {
	"Sales Order Item": [
		{
			"fieldname": "ksa_supplier",
			"label": "Purchased from Supplier",
			"fieldtype": "Link",
			"options": "Supplier",
			"insert_after": "warehouse",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"module": "Ksa Retail",
		}
	],
	"Purchase Invoice": [
		{
			"fieldname": "ksa_sales_order",
			"label": "For Sales Order",
			"fieldtype": "Link",
			"options": "Sales Order",
			"insert_after": "supplier",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"search_index": 1,
			"module": "Ksa Retail",
		}
	],
	"Purchase Receipt": [
		{
			"fieldname": "ksa_sales_order",
			"label": "For Sales Order",
			"fieldtype": "Link",
			"options": "Sales Order",
			"insert_after": "supplier",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"search_index": 1,
			"module": "Ksa Retail",
		}
	],
}


def _pos_ref_field(insert_after):
	return {
		"fieldname": "ksa_pos_ref",
		"label": "POS Transaction Ref",
		"fieldtype": "Data",
		"insert_after": insert_after,
		"hidden": 1,
		"read_only": 1,
		"no_copy": 1,
		"print_hide": 1,
		"report_hide": 1,
		"search_index": 1,
		"module": "Ksa Retail",
	}


def get_inventory_dimensions():
	"""Inventory Dimensions that apply to Delivery Notes (selling stock out)."""
	if not frappe.db.exists("DocType", "Inventory Dimension"):
		return []

	meta = frappe.get_meta("Inventory Dimension")
	fields = ["name", "dimension_name", "reference_document", "source_fieldname", "target_fieldname"]
	for optional in ("apply_to_all_doctypes", "document_type", "disabled", "reqd"):
		if meta.has_field(optional):
			fields.append(optional)

	dims = []
	for d in frappe.get_all("Inventory Dimension", fields=fields, order_by="creation asc"):
		if d.get("disabled"):
			continue
		if not (d.get("apply_to_all_doctypes") or d.get("document_type") == "Delivery Note"):
			continue
		if not d.source_fieldname or not d.target_fieldname:
			continue
		dims.append(d)
	return dims

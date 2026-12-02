"""Suppliers in the POS: registering one while ordering from a supplier.

The form is ERPNext's Supplier quick entry (the same contact-and-address quick entry as
Customers): the Supplier's mandatory / quick-entry fields, then primary contact and address.
"""

import frappe

from ksa_retail.pos.customers import input_fieldnames, insert_quick_entry, quick_entry_form


def registration_form() -> list[dict]:
	frappe.has_permission("Supplier", "create", throw=True)
	return quick_entry_form(
		"Supplier", {"supplier_group": frappe.db.get_single_value("Buying Settings", "supplier_group")}
	)


def register(values: dict) -> dict:
	doc = insert_quick_entry("Supplier", values, input_fieldnames(registration_form()))
	return {"name": doc.name, "supplier_name": doc.supplier_name}

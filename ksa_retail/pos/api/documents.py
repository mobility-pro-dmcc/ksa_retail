import frappe

from ksa_retail.pos import document_search, zatca
from ksa_retail.pos.permissions import pos_endpoint


@frappe.whitelist()
@pos_endpoint
def search_documents(query: str = ""):
	"""Sales Orders, Sales Invoices, Delivery Notes and Quotations by number (start or end)."""
	return document_search.search(query)


@frappe.whitelist()
@pos_endpoint
def zatca_statuses(invoices=None):
	"""ZATCA acceptance of Sales Invoices, so the POS prints them only once accepted."""
	return zatca.statuses(frappe.parse_json(invoices) if isinstance(invoices, str) else invoices)

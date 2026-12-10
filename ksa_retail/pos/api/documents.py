import frappe

from ksa_retail.pos import document_search
from ksa_retail.pos.permissions import pos_endpoint


@frappe.whitelist()
@pos_endpoint
def search_documents(query: str = ""):
	"""Sales Orders, Sales Invoices, Delivery Notes and Quotations by number (start or end)."""
	return document_search.search(query)

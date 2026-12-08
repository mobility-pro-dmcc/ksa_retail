import frappe

from ksa_retail.pos import leads
from ksa_retail.pos.inputs import parse_json
from ksa_retail.pos.permissions import pos_endpoint


@frappe.whitelist()
@pos_endpoint
def search_leads(query: str = "", limit: int = 20):
	return leads.search(query, limit)


@frappe.whitelist()
@pos_endpoint
def get_lead(lead: str):
	return leads.summary(lead)


@frappe.whitelist()
@pos_endpoint
def get_lead_form():
	return leads.registration_form()


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def register_lead(values):
	return leads.register(parse_json(values, expected=dict, default={}))


@frappe.whitelist()
@pos_endpoint
def customer_values(lead: str):
	"""Values the customer form starts with when this lead becomes a customer."""
	return leads.customer_values(lead)

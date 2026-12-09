"""Quotations. Write actions run once per `client_ref` (see ksa_retail.pos.idempotency)."""

import frappe
from frappe.utils import cint

from ksa_retail.pos import dimensions, inputs, quotations, transactions
from ksa_retail.pos.idempotency import run_once
from ksa_retail.pos.permissions import pos_endpoint


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def create_quotation(client_ref: str, party_type: str, party: str, lines, discount=None, valid_till=None):
	ref = inputs.client_ref(client_ref)
	sale_lines = inputs.sale_lines(lines, dimensions.source_fields())
	return run_once(
		ref,
		lambda: quotations.create(
			inputs.text(party_type, "Party Type", required=True),
			inputs.text(party, "Party", required=True),
			sale_lines,
			inputs.discount(discount),
			inputs.text(valid_till, "Valid Till"),
		),
	)


@frappe.whitelist()
@pos_endpoint
def list_quotations(party_type: str, party: str, start: int = 0, page_length: int = 20):
	return quotations.cards(party_type, party, cint(start), cint(page_length))


@frappe.whitelist()
@pos_endpoint
def get_quotation(quotation: str):
	return quotations.detail(quotation)


@frappe.whitelist()
@pos_endpoint
def lost_reasons():
	return quotations.lost_reasons()


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def mark_lost(client_ref: str, quotation: str, reason: str | None = None):
	ref = inputs.client_ref(client_ref)
	return run_once(ref, lambda: quotations.mark_lost(quotation, inputs.text(reason, "Reason", max_length=500)))


@frappe.whitelist(methods=["POST"])
@pos_endpoint
def make_sales_order(client_ref: str, quotation: str, payments=None, customer=None):
	"""Sales Order from the quotation (same result as a new sale). `customer`: for a lead's
	quotation, the new customer's form values; created together with the order (one
	transaction: an error saves neither)."""
	ref = inputs.client_ref(client_ref)
	new_customer = inputs.parse_json(customer, expected=dict, default=None)
	return run_once(
		ref,
		lambda: transactions.order_from_quotation(quotation, inputs.payment_lines(payments), ref, new_customer),
	)

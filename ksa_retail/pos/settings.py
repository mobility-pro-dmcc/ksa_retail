"""KSA POS Settings (a Single DocType): how the POS works on this site.

* order_flow: Manual (deliver and invoice are separate steps) or Automatic (the main
  button creates the Sales Order, delivers and invoices it, with the payment if entered);
* enable_quotations: quotations and leads in the POS;
* clear_customer_after_invoice: a new sale with no customer once an invoice is created;
* download_invoice_pdf: the PDF of each invoice the POS creates is downloaded;
* below_minimum_role: users with this role may sell below the minimum rate (pos/margins.py).
"""

import frappe
from frappe.utils import cint

CACHE_KEY = "ksa_pos_settings"
DEFAULTS = {
	"order_flow": "Manual",
	"enable_quotations": 1,
	"clear_customer_after_invoice": 0,
	"download_invoice_pdf": 0,
	"below_minimum_role": "",
}


def get() -> frappe._dict:
	cached = frappe.cache.get_value(CACHE_KEY)
	if cached is not None:
		return frappe._dict(cached)
	values = dict(DEFAULTS)
	if frappe.db.exists("DocType", "KSA POS Settings"):
		stored = dict(
			frappe.db.sql(
				"""select field, value from `tabSingles` where doctype = 'KSA POS Settings'
				and field in ('order_flow', 'enable_quotations', 'clear_customer_after_invoice',
					'download_invoice_pdf', 'below_minimum_role')"""
			)
		)
		values.update({k: v for k, v in stored.items() if v not in (None, "")})
	result = {
		"automatic": values["order_flow"] == "Automatic",
		"quotations": bool(cint(values["enable_quotations"])),
		"clear_customer_after_invoice": bool(cint(values["clear_customer_after_invoice"])),
		"download_invoice_pdf": bool(cint(values["download_invoice_pdf"])),
		"below_minimum_role": values["below_minimum_role"] or None,
	}
	frappe.cache.set_value(CACHE_KEY, result)
	return frappe._dict(result)


def require_quotations() -> None:
	if not get().quotations:
		frappe.throw(frappe._("Quotations are turned off in KSA POS Settings."))

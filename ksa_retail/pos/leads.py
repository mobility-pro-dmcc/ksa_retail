"""Leads in the POS: search, summary, a short registration form, and the values that start
the customer form when a lead's quotation becomes a Sales Order."""

import frappe
from frappe import _
from frappe.utils import cint, cstr

from ksa_retail.pos.customers import form_field

SEARCH_LIMIT = 20
MAX_SEARCH_LIMIT = 50
FORM_FIELDS = ("first_name", "last_name", "company_name", "mobile_no", "email_id", "territory", "source")
SUMMARY_FIELDS = ["name", "lead_name", "company_name", "mobile_no", "email_id", "territory", "status"]


def search(query: str = "", limit: int = SEARCH_LIMIT) -> list[dict]:
	"""By name, company, mobile, email and the Lead DocType's configured search fields."""
	meta = frappe.get_meta("Lead")
	query = cstr(query).strip()
	or_filters = None
	if query:
		fields = {"name", "lead_name", "company_name", "mobile_no", "email_id"}
		fields |= {f.strip() for f in cstr(meta.search_fields).split(",") if f.strip()}
		or_filters = [
			[f, "like", f"%{query.replace(' ', '') if f == 'mobile_no' else query}%"]
			for f in sorted(fields)
			if f == "name" or meta.has_field(f)
		]
	return frappe.get_list(
		"Lead",
		fields=SUMMARY_FIELDS,
		filters={"status": ["!=", "Do Not Contact"]},
		or_filters=or_filters,
		order_by="modified desc",
		limit_page_length=min(cint(limit) or SEARCH_LIMIT, MAX_SEARCH_LIMIT),
	)


def summary(lead: str) -> dict:
	if not frappe.db.exists("Lead", lead):
		frappe.throw(_("Lead {0} not found.").format(lead), frappe.DoesNotExistError)
	frappe.has_permission("Lead", "read", doc=lead, throw=True)
	row = frappe.db.get_value("Lead", lead, SUMMARY_FIELDS, as_dict=True)
	# the customer this lead became (ERPNext links it with Customer "From Lead")
	row.customer = frappe.db.get_value("Customer", {"lead_name": lead}, "name")
	return row


def registration_form() -> list[dict]:
	frappe.has_permission("Lead", "create", throw=True)
	meta = frappe.get_meta("Lead")
	defaults = {"territory": frappe.db.get_single_value("Selling Settings", "territory")}
	fields = []
	for fieldname in FORM_FIELDS:
		df = meta.get_field(fieldname)
		if df:
			field = form_field(df, defaults)
			if fieldname == "mobile_no":
				field["reqd"] = 1  # a lead the shop can call back
			fields.append(field)
	return fields


def register(values: dict) -> dict:
	frappe.has_permission("Lead", "create", throw=True)
	allowed = {f["fieldname"] for f in registration_form()}
	clean = {k: cstr(v).strip() for k, v in (values or {}).items() if k in allowed and cstr(v).strip()}
	if not (clean.get("first_name") or clean.get("company_name")):
		frappe.throw(_("Enter the person's name or the company name."), title=_("Missing Value"))
	if not clean.get("mobile_no"):
		frappe.throw(_("Enter the mobile number."), title=_("Missing Value"))
	clean["mobile_no"] = clean["mobile_no"].replace(" ", "")
	lead = frappe.get_doc({"doctype": "Lead", **clean})
	lead.insert()
	return summary(lead.name)


def customer_values(lead: str) -> dict:
	"""What the lead already tells about the customer it becomes (the customer form starts
	with these; the rest, e.g. payment terms or the national address, is completed there)."""
	row = frappe.db.get_value(
		"Lead",
		lead,
		["lead_name", "company_name", "first_name", "last_name", "mobile_no", "email_id", "territory"],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("Lead {0} not found.").format(lead), frappe.DoesNotExistError)
	values = {
		"customer_name": row.company_name or row.lead_name,
		"customer_type": "Company" if row.company_name else "Individual",
		"mobile_no": row.mobile_no,
		"email_id": row.email_id,
		"first_name": row.first_name if row.company_name else None,
		"last_name": row.last_name if row.company_name else None,
	}
	if row.territory and not frappe.get_cached_value("Territory", row.territory, "is_group"):
		values["territory"] = row.territory
	return {k: v for k, v in values.items() if v}

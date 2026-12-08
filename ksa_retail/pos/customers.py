"""Customers in the POS: search, account summary, registration."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from ksa_retail import zatca_address
from ksa_retail.zatca_address import COMPANY_ONLY, INDIVIDUAL_ONLY, NOT_INDIVIDUAL
from ksa_retail.pos.context import get_context

SEARCH_LIMIT = 20
MAX_SEARCH_LIMIT = 50
LINK_CHOICES_LIMIT = 300
LAYOUT_TYPES = {"Section Break", "Column Break"}
SKIPPED_FORM_FIELD_TYPES = {
	"Tab Break", "Table", "Table MultiSelect", "HTML", "Button", "Image", "Attach", "Attach Image",
	"Fold", "Heading", "Signature", "Geolocation", "Text Editor", "Code", "HTML Editor",
	"Markdown Editor", "JSON", "Read Only",
}  # fmt: skip
# ERPNext's Customer quick entry (contact_address_quick_entry.js) adds these after the
# Customer's own fields; on insert, Customer creates the primary contact and address from them.
QUICK_ENTRY_EXTRAS = [
	{"fieldtype": "Section Break", "label": "Primary Contact Details"},
	{"fieldname": "first_name", "label": "First Name", "fieldtype": "Data", "depends_on": COMPANY_ONLY},
	{"fieldname": "last_name", "label": "Last Name", "fieldtype": "Data", "depends_on": COMPANY_ONLY},
	{"fieldtype": "Column Break"},
	{"fieldname": "email_id", "label": "Email Id", "fieldtype": "Data", "options": "Email"},
	{"fieldname": "mobile_no", "label": "Mobile Number", "fieldtype": "Data", "options": "Phone"},
	# the ZATCA Phase 2 national address (ksa_retail.zatca_address builds the address lines)
	# an individual: one address line (its city is the territory)
	{"fieldtype": "Section Break", "label": "Primary Address Details"},
	{"fieldname": "address_line1", "label": "Address", "fieldtype": "Data",
	 "depends_on": INDIVIDUAL_ONLY, "mandatory_depends_on": INDIVIDUAL_ONLY},
	{"fieldname": "custom_street", "label": "Street", "fieldtype": "Data",
	 "depends_on": NOT_INDIVIDUAL, "mandatory_depends_on": COMPANY_ONLY},
	{"fieldname": "custom_building_number", "label": "Building Number", "fieldtype": "Data",
	 "depends_on": NOT_INDIVIDUAL, "mandatory_depends_on": COMPANY_ONLY},
	{"fieldname": "custom_additional_number", "label": "Additional Number", "fieldtype": "Data",
	 "depends_on": NOT_INDIVIDUAL},
	{"fieldname": "custom_area", "label": "Area/District", "fieldtype": "Data",
	 "depends_on": NOT_INDIVIDUAL, "mandatory_depends_on": COMPANY_ONLY},
	{"fieldtype": "Column Break"},
	{"fieldname": "city", "label": "City", "fieldtype": "Data",
	 "depends_on": NOT_INDIVIDUAL, "mandatory_depends_on": COMPANY_ONLY},
	{"fieldname": "pincode", "label": "Postal Code", "fieldtype": "Data",
	 "depends_on": NOT_INDIVIDUAL, "mandatory_depends_on": COMPANY_ONLY},
	{"fieldname": "country", "label": "Country", "fieldtype": "Link", "options": "Country",
	 "depends_on": NOT_INDIVIDUAL},
]  # fmt: skip


def search(query: str = "", limit: int = SEARCH_LIMIT) -> list[dict]:
	"""By name / code / mobile plus the Customer DocType's configured search fields."""
	meta = frappe.get_meta("Customer")
	query = cstr(query).strip()
	or_filters = None
	if query:
		fields = {"name", "customer_name", "mobile_no"}
		fields |= {f.strip() for f in cstr(meta.search_fields).split(",") if f.strip()}
		or_filters = [
			[f, "like", f"%{query.replace(' ', '') if f == 'mobile_no' else query}%"]
			for f in sorted(fields)
			if f == "name" or meta.has_field(f)
		]
	return frappe.get_list(
		"Customer",
		fields=["name", "customer_name", "mobile_no", "territory", "customer_group", "image"],
		filters={"disabled": 0},
		or_filters=or_filters,
		order_by="modified desc",
		limit_page_length=min(cint(limit) or SEARCH_LIMIT, MAX_SEARCH_LIMIT),
	)


def summary(customer: str) -> dict:
	"""Card data: contact, address presence and the customer's money position."""
	if not frappe.db.exists("Customer", customer):
		frappe.throw(_("Customer {0} not found.").format(customer), frappe.DoesNotExistError)
	frappe.has_permission("Customer", "read", doc=customer, throw=True)
	company = get_context().company
	row = frappe.db.get_value(
		"Customer",
		customer,
		[
			"name",
			"customer_name",
			"mobile_no",
			"territory",
			"customer_group",
			"image",
			"customer_primary_address",
		],
		as_dict=True,
	)

	from erpnext.accounts.utils import get_balance_on

	open_invoices, credit_notes = frappe.db.sql(
		"""select
			sum(case when outstanding_amount > 0 then outstanding_amount else 0 end),
			sum(case when outstanding_amount < 0 then -outstanding_amount else 0 end)
		from `tabSales Invoice` where docstatus = 1 and customer = %s and company = %s""",
		(customer, company),
	)[0]
	unallocated = frappe.db.sql(
		"""select sum(unallocated_amount) from `tabPayment Entry`
		where docstatus = 1 and party_type = 'Customer' and party = %s
			and company = %s and payment_type = 'Receive'""",
		(customer, company),
	)[0][0]
	has_address = bool(row.customer_primary_address) or bool(
		frappe.db.exists(
			"Dynamic Link", {"link_doctype": "Customer", "link_name": customer, "parenttype": "Address"}
		)
	)
	advance = flt(unallocated) + flt(credit_notes)
	return {
		"name": row.name,
		"customer_name": row.customer_name,
		"mobile_no": row.mobile_no,
		"territory": row.territory,
		"customer_group": row.customer_group,
		"image": row.image,
		"has_address": has_address,
		"balance": flt(get_balance_on(party_type="Customer", party=customer, company=company)),
		"open_invoices": flt(open_invoices),
		# money the customer can still use: free payments + credit notes not refunded / applied
		"advance": advance,
		# payment terms due on the invoice date: a new order must be paid in full
		"cash_only": is_cash_customer(customer, company),
		# credit left for a new order once open invoices are settled from it
		"usable_credit": max(0.0, advance - flt(open_invoices)),
	}


def is_cash_customer(customer: str, company: str | None = None) -> bool:
	"""True when every term of the customer's Payment Terms Template (customer, then
	customer group, then company, as ERPNext picks it) is due on the invoice date."""
	from erpnext.accounts.party import get_payment_terms_template

	template = get_payment_terms_template(customer, "Customer", company or get_context().company)
	if not template:
		return False
	terms = frappe.get_all(
		"Payment Terms Template Detail",
		filters={"parent": template, "parenttype": "Payment Terms Template"},
		fields=["due_date_based_on", "credit_days", "credit_months"],
	)
	return bool(terms) and all(
		t.due_date_based_on == "Day(s) after invoice date" and not cint(t.credit_days) and not cint(t.credit_months)
		for t in terms
	)


def require_full_payment(customer: str, order, paid_now: float) -> None:
	"""A cash customer's new order must be covered by this payment plus their free credit."""
	if not is_cash_customer(customer, order.company):
		return
	total = flt(order.get("rounded_total")) or flt(order.grand_total)
	covered = flt(paid_now) + summary(customer)["usable_credit"]
	if covered + 0.005 < total:
		frappe.throw(
			_(
				"{0} pays on the invoice date (0 credit days), so the whole order must be paid now. "
				"Order total {1}, covered {2}, still needed {3}."
			).format(
				frappe.bold(order.customer_name or customer),
				frappe.format(total, "Currency"),
				frappe.format(covered, "Currency"),
				frappe.format(total - covered, "Currency"),
			),
			title=_("Full Payment Required"),
		)


def registration_form() -> list[dict]:
	"""The fields of ERPNext's Customer quick entry (see quick_entry_form)."""
	frappe.has_permission("Customer", "create", throw=True)
	selling = frappe.get_cached_doc("Selling Settings")
	return quick_entry_form(
		"Customer",
		{"customer_group": selling.get("customer_group"), "territory": selling.get("territory")},
	)


def quick_entry_form(doctype: str, defaults: dict) -> list[dict]:
	"""ERPNext's contact-and-address quick entry (Customer, Supplier), in its order: the
	DocType's fields that are mandatory or marked Allow in Quick Entry (with their section /
	column breaks), then the primary contact and address sections. Breaks come back as
	layout entries."""
	meta = frappe.get_meta(doctype)
	defaults = {"country": frappe.db.get_single_value("System Settings", "country"), **defaults}
	own = [
		df
		for df in meta.fields
		if (df.reqd or df.allow_in_quick_entry)
		and not df.read_only
		and not df.get("is_virtual")
		and not df.hidden
		and df.fieldtype not in SKIPPED_FORM_FIELD_TYPES
	]
	present = {df.fieldname for df in own}
	extras = [
		frappe._dict(f) for f in QUICK_ENTRY_EXTRAS if not f.get("fieldname") or f["fieldname"] not in present
	]
	return [form_field(df, defaults) for df in [*own, *extras]]


def form_fieldnames() -> set[str]:
	return input_fieldnames(registration_form())


def input_fieldnames(form: list[dict]) -> set[str]:
	return {f["fieldname"] for f in form if f["fieldtype"] not in LAYOUT_TYPES}


def register(values: dict) -> dict:
	"""`lead_name` (optional): the lead this customer comes from (Customer "From Lead";
	ERPNext marks the lead Converted and uses this customer for the lead's quotations)."""
	allowed = form_fieldnames()
	lead = cstr((values or {}).get("lead_name")).strip()
	if lead:
		if not frappe.db.exists("Lead", lead):
			frappe.throw(_("Lead {0} not found.").format(lead), frappe.DoesNotExistError)
		existing = frappe.db.get_value("Customer", {"lead_name": lead}, "name")
		if existing:
			frappe.throw(_("Lead {0} is already customer {1}.").format(lead, existing))
		allowed = allowed | {"lead_name"}
	doc = insert_quick_entry("Customer", values, allowed)
	return summary(doc.name)


def insert_quick_entry(doctype: str, values: dict, allowed: set[str]):
	"""Inserts the document from the quick-entry values; ERPNext creates the primary contact
	and address from the contact / address fields."""
	clean = {k: (cstr(v).strip() if isinstance(v, str) else v) for k, v in (values or {}).items()}
	clean = {k: v for k, v in clean.items() if k in allowed and v not in (None, "")}
	if clean.get("mobile_no"):
		clean["mobile_no"] = cstr(clean["mobile_no"]).replace(" ", "")
	zatca_address.require_address(doctype, clean)
	zatca_address.validate_formats(clean)
	city_from_territory = clean.get("territory") and not frappe.get_cached_value(
		"Territory", clean["territory"], "is_group"
	)
	if (clean.get("address_line1") or zatca_address.has_parts(clean)) and not (
		clean.get("city") or city_from_territory
	):
		frappe.throw(_("City is required when an address is entered."))
	doc = frappe.get_doc({"doctype": doctype, **clean})
	doc.insert()
	return doc


def form_field(df, defaults: dict, choices_limit: int = LINK_CHOICES_LIMIT) -> dict:
	label = df.label or ""
	field = {
		"fieldname": df.fieldname or "",
		"fieldtype": df.fieldtype,
		"label": {"en": label, "ar": _(label, lang="ar") if label else ""},
		"reqd": cint(df.reqd),
		"options": df.options,
		"default": defaults.get(df.fieldname) or df.default,
		"depends_on": df.depends_on or None,
		"mandatory_depends_on": df.get("mandatory_depends_on") or None,
	}
	if df.fieldtype in LAYOUT_TYPES:
		return field
	if df.fieldtype in ("Select", "Autocomplete"):
		field["choices"] = [o for o in cstr(df.options).split("\n") if o]
	elif df.fieldtype == "Link" and df.options:
		link_meta = frappe.get_meta(df.options)
		filters = {"is_group": 0} if link_meta.has_field("is_group") else {}
		if link_meta.has_field("disabled"):
			filters["disabled"] = 0
		field["choices"] = frappe.get_list(
			df.options,
			filters=filters,
			pluck="name",
			limit_page_length=choices_limit,
			order_by="name asc",
		)
	return field

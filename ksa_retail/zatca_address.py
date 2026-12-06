"""ZATCA Phase 2 buyer address: building number, street, district (area), additional
number, city, postal code, country.

* Address: the standard address lines are built from the parts (as on the other company
  sites): line 1 "<building number> <street>", line 2 "<district> - الرقم الإضافي: <n>";
  Saudi formats are checked (building / additional number 4 digits, postal code 5).
* Customer / Supplier quick entry (Desk and POS): the parts entered with the new party are
  put on the primary address ERPNext creates for it (ERPNext itself only carries the
  standard address fields).

Standard (B2B) tax invoices need the buyer's street, building number, district, city and
postal code: required in the quick entries for customers of type Company. An individual
customer gives a single address line instead (simplified invoices need no buyer address);
its city is taken from the customer's territory.
"""

import re

import frappe
from frappe import _
from frappe.utils import cstr

SAUDI_ARABIA = "Saudi Arabia"
PARTS = ("custom_building_number", "custom_street", "custom_area", "custom_additional_number")
COMPANY_ONLY = "eval:doc.customer_type=='Company'"
INDIVIDUAL_ONLY = "eval:doc.customer_type=='Individual'"
NOT_INDIVIDUAL = "eval:doc.customer_type!='Individual'"
# required for a company customer: street, building number, district, city, postal code
REQUIRED_FOR_COMPANY = ("custom_street", "custom_building_number", "custom_area", "city", "pincode")
FORMATS = {
	"custom_building_number": (r"^\d{4}$", "Building Number must be 4 digits."),
	"custom_additional_number": (r"^\d{4}$", "Additional Number must be 4 digits."),
	"pincode": (r"^\d{5}$", "Postal Code must be 5 digits."),
}


def has_parts(values) -> bool:
	return any(cstr(values.get(f)).strip() for f in PARTS)


def address_lines(values) -> tuple[str, str]:
	get = lambda f: cstr(values.get(f)).strip()  # noqa: E731
	line1 = " ".join(p for p in (get("custom_building_number"), get("custom_street")) if p)
	area, additional = get("custom_area"), get("custom_additional_number")
	line2 = " - ".join(
		p for p in (area, f"الرقم الإضافي: {additional}" if additional else "") if p
	)
	return line1, line2


def validate_formats(values) -> None:
	"""Saudi formats, for a structured (ZATCA) address in Saudi Arabia."""
	if cstr(values.get("country") or SAUDI_ARABIA) != SAUDI_ARABIA or not has_parts(values):
		return
	for fieldname, (pattern, message) in FORMATS.items():
		value = cstr(values.get(fieldname)).strip()
		if value and not re.match(pattern, value):
			frappe.throw(_(message), title=_("Invalid Address"))


def require_address(doctype: str, values: dict) -> None:
	"""Quick entry of a customer: a company gives the national address parts a standard tax
	invoice needs; an individual an address line (or those parts)."""
	if doctype != "Customer":
		return
	if values.get("customer_type") == "Individual":
		if not cstr(values.get("address_line1")).strip() and not has_parts(values):
			frappe.throw(_("Enter the customer's address."), title=_("Missing Value"))
		return
	if values.get("customer_type") != "Company":
		return
	meta = frappe.get_meta("Address")
	missing = [
		_(meta.get_label(f)) for f in REQUIRED_FOR_COMPANY if not cstr(values.get(f)).strip()
	]
	if missing:
		frappe.throw(
			_("A company customer needs its national address for tax invoices: {0}").format(", ".join(missing)),
			title=_("Missing Value"),
		)


# --------------------------------------------------------------------------- doc events
def address_before_validate(doc, method=None):
	if not has_parts(doc):
		return
	validate_formats(doc)
	line1, line2 = address_lines(doc)
	if line1:
		doc.address_line1 = line1
	if line2:
		doc.address_line2 = line2


def party_validate(doc, method=None):
	"""New Customer / Supplier with an address from the quick entry: fill what ERPNext needs
	to create the primary address (address line, city, country)."""
	if not doc.is_new() or not (has_parts(doc) or cstr(doc.get("address_line1")).strip()):
		return
	if not doc.get("country"):
		doc.country = frappe.db.get_single_value("System Settings", "country") or SAUDI_ARABIA
	if not cstr(doc.get("city")).strip() and doc.get("territory"):
		# an individual's single address line: the city is its territory (Riyadh, Jeddah...)
		if not frappe.get_cached_value("Territory", doc.territory, "is_group"):
			doc.city = doc.territory
	if not has_parts(doc):
		return
	validate_formats(doc)
	line1, line2 = address_lines(doc)
	doc.address_line1 = line1 or doc.get("address_line1")
	doc.address_line2 = line2 or doc.get("address_line2")


def party_on_update(doc, method=None):
	"""Puts the parts on the primary address ERPNext just created for the new party."""
	if not doc.flags.is_new_doc or not has_parts(doc):
		return
	field = "customer_primary_address" if doc.doctype == "Customer" else "supplier_primary_address"
	address_name = doc.get(field) or frappe.db.get_value(
		"Dynamic Link",
		{"link_doctype": doc.doctype, "link_name": doc.name, "parenttype": "Address"},
		"parent",
	)
	if not address_name:
		return
	address = frappe.get_doc("Address", address_name)
	address.update({f: doc.get(f) for f in PARTS if cstr(doc.get(f)).strip()})
	address.save()

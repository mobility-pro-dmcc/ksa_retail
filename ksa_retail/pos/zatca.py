"""ZATCA invoice PDFs from the ksa_compliance app, when it is installed.

ksa_compliance keeps, per invoice, a "Sales Invoice Additional Fields" record (the latest
one is_latest); its download_zatca_pdf method returns the invoice PDF with the ZATCA QR
code. The POS prints a Sales Invoice through it when such a record exists, otherwise with
the normal print view.
"""

import frappe

ADDITIONAL_FIELDS = "Sales Invoice Additional Fields"
PDF_METHOD = (
	"ksa_compliance.ksa_compliance.doctype.sales_invoice_additional_fields."
	"sales_invoice_additional_fields.download_zatca_pdf"
)


def available() -> bool:
	return "ksa_compliance" in frappe.get_installed_apps() and bool(
		frappe.db.exists("DocType", ADDITIONAL_FIELDS)
	)


def pdf_method() -> str | None:
	return PDF_METHOD if available() else None


def additional_fields(invoice_names, invoice_doctype: str = "Sales Invoice") -> dict[str, str]:
	"""{invoice: its latest Sales Invoice Additional Fields} (one query)."""
	names = [n for n in invoice_names or [] if n]
	if not names or not available():
		return {}
	result: dict[str, str] = {}
	for row in frappe.get_all(
		ADDITIONAL_FIELDS,
		filters={
			"sales_invoice": ["in", names],
			"invoice_doctype": invoice_doctype,
			"is_latest": 1,
			"docstatus": ["<", 2],
		},
		fields=["name", "sales_invoice"],
		order_by="creation desc",
	):
		result.setdefault(row.sales_invoice, row.name)
	return result


# ksa_compliance's integration_status values (Sales Invoice Additional Fields)
ACCEPTED = {"Accepted", "Accepted with warnings", "Clearance switched off"}
REJECTED = {"Rejected"}
MAX_STATUS_INVOICES = 20


def statuses(invoice_names) -> dict[str, dict]:
	"""{invoice: {"state": accepted | rejected | pending | none, "status", "zatca_id"}}.

	none: ksa_compliance is not installed, nothing to wait for. pending: no record yet (it
	is made on submit, possibly in the background) or not answered yet (e.g. Ready For Batch)."""
	names = [n for n in dict.fromkeys(invoice_names or []) if n][:MAX_STATUS_INVOICES]
	for name in names:
		frappe.has_permission("Sales Invoice", "read", doc=name, throw=True)
	if not available():
		return {name: {"state": "none", "status": None, "zatca_id": None} for name in names}
	has_status = frappe.get_meta(ADDITIONAL_FIELDS).has_field("integration_status")
	result = {name: {"state": "pending", "status": None, "zatca_id": None} for name in names}
	if not names:
		return result
	seen = set()
	for row in frappe.get_all(
		ADDITIONAL_FIELDS,
		filters={
			"sales_invoice": ["in", names],
			"invoice_doctype": "Sales Invoice",
			"is_latest": 1,
			"docstatus": ["<", 2],
		},
		fields=["name", "sales_invoice", *(["integration_status"] if has_status else [])],
		order_by="creation desc",
	):
		if row.sales_invoice in seen:
			continue
		seen.add(row.sales_invoice)
		status = row.get("integration_status") if has_status else None
		if not has_status:
			state = "accepted"  # an older ksa_compliance: the record existing is all we can know
		elif status in ACCEPTED:
			state = "accepted"
		elif status in REJECTED:
			state = "rejected"
		else:
			state = "pending"
		result[row.sales_invoice] = {"state": state, "status": status, "zatca_id": row.name}
	return result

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

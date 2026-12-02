"""Sales and payments for a period (default: today), on screen and as an Excel file.

* Sales Orders: what was sold (orders are the POS sale).
* Sales Invoices and credit notes: what was invoiced, before / after VAT.
* Payments: money received from and refunded to customers, per Mode of Payment.

Everything is read with `frappe.get_list`, so the user's permissions (company, customer,
own documents...) apply exactly as in ERPNext's lists and reports.
"""

from io import BytesIO

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from ksa_retail.pos.context import get_context

MAX_RANGE_DAYS = 366
MAX_ROWS = 5000


def daily_summary(from_date=None, to_date=None, mine=0) -> dict:
	start, end = _period(from_date, to_date)
	company = get_context().company
	owner = {"owner": frappe.session.user} if cint(mine) else {}

	orders = _rows(
		"Sales Order",
		{"company": company, "docstatus": 1, "transaction_date": ["between", [start, end]], **owner},
		["name", "transaction_date as date", "customer", "customer_name", "net_total", "grand_total", "status"],
		"transaction_date asc, creation asc",
	)
	invoices = _rows(
		"Sales Invoice",
		{"company": company, "docstatus": 1, "posting_date": ["between", [start, end]], **owner},
		[
			"name",
			"posting_date as date",
			"customer",
			"customer_name",
			"is_return",
			"net_total",
			"total_taxes_and_charges as taxes",
			"grand_total",
			"outstanding_amount",
		],
		"posting_date asc, creation asc",
	)
	payments = _rows(
		"Payment Entry",
		{
			"company": company,
			"docstatus": 1,
			"party_type": "Customer",
			"payment_type": ["in", ["Receive", "Pay"]],
			"posting_date": ["between", [start, end]],
			**owner,
		},
		["name", "posting_date as date", "party as customer", "party_name as customer_name", "payment_type", "mode_of_payment", "paid_amount", "reference_no"],
		"posting_date asc, creation asc",
	)
	for row in payments:
		# money in is positive, refunds to customers negative
		row["amount"] = flt(row.pop("paid_amount")) * (1 if row["payment_type"] == "Receive" else -1)

	sales = [r for r in invoices if not cint(r["is_return"])]
	returns = [r for r in invoices if cint(r["is_return"])]
	by_mode: dict[str, dict] = {}
	for row in payments:
		mode = by_mode.setdefault(
			row["mode_of_payment"] or _("Not set"), {"mode_of_payment": row["mode_of_payment"] or _("Not set"), "received": 0.0, "refunded": 0.0}
		)
		if row["amount"] >= 0:
			mode["received"] += row["amount"]
		else:
			mode["refunded"] += -row["amount"]
	for mode in by_mode.values():
		mode["net"] = mode["received"] - mode["refunded"]

	return {
		"from_date": str(start),
		"to_date": str(end),
		"company": company,
		"currency": get_context().currency,
		"orders": {"count": len(orders), "net_total": _sum(orders, "net_total"), "grand_total": _sum(orders, "grand_total")},
		"invoices": {
			"count": len(sales),
			"net_total": _sum(sales, "net_total"),
			"taxes": _sum(sales, "taxes"),
			"grand_total": _sum(sales, "grand_total"),
			"outstanding": _sum(sales, "outstanding_amount"),
		},
		"returns": {
			"count": len(returns),
			"net_total": _sum(returns, "net_total"),
			"taxes": _sum(returns, "taxes"),
			"grand_total": _sum(returns, "grand_total"),
		},
		"net_sales": _sum(invoices, "grand_total"),
		"payments": {
			"received": sum(m["received"] for m in by_mode.values()),
			"refunded": sum(m["refunded"] for m in by_mode.values()),
			"net": sum(m["net"] for m in by_mode.values()),
			"by_mode": sorted(by_mode.values(), key=lambda m: -m["net"]),
		},
		"rows": {"orders": orders, "invoices": invoices, "payments": payments},
		"truncated": any(len(r) >= MAX_ROWS for r in (orders, invoices, payments)),
	}


def export_xlsx(from_date=None, to_date=None, mine=0) -> None:
	"""Sends the same report as an .xlsx download (Summary + one sheet per list)."""
	from openpyxl import Workbook
	from openpyxl.styles import Font

	data = daily_summary(from_date, to_date, mine)
	rtl = (frappe.local.lang or "").startswith("ar")
	book = Workbook()
	bold = Font(bold=True)

	summary = book.active
	summary.title = _("Summary")[:31]
	lines = [
		[_("Sales and Payments"), f"{data['from_date']} → {data['to_date']}"],
		[_("Company"), data["company"]],
		[],
		[_("Sales Orders"), data["orders"]["count"], _("Total"), data["orders"]["grand_total"]],
		[_("Sales Invoices"), data["invoices"]["count"], _("Net Total"), data["invoices"]["net_total"]],
		["", "", _("VAT"), data["invoices"]["taxes"]],
		["", "", _("Grand Total"), data["invoices"]["grand_total"]],
		["", "", _("Outstanding"), data["invoices"]["outstanding"]],
		[_("Returns"), data["returns"]["count"], _("Grand Total"), data["returns"]["grand_total"]],
		[_("Net Sales"), "", "", data["net_sales"]],
		[],
		[_("Mode of Payment"), _("Received"), _("Refunded"), _("Net")],
		*[[m["mode_of_payment"], m["received"], m["refunded"], m["net"]] for m in data["payments"]["by_mode"]],
		[_("Total"), data["payments"]["received"], data["payments"]["refunded"], data["payments"]["net"]],
	]
	for line in lines:
		summary.append(line)
	for cell in (summary["A1"], summary["A12"], summary["B12"], summary["C12"], summary["D12"]):
		cell.font = bold

	_sheet(
		book,
		_("Sales Orders"),
		[("name", _("Sales Order")), ("date", _("Date")), ("customer", _("Customer")), ("customer_name", _("Customer Name")),
		 ("net_total", _("Net Total")), ("grand_total", _("Grand Total")), ("status", _("Status"))],
		data["rows"]["orders"],
		bold,
	)  # fmt: skip
	_sheet(
		book,
		_("Sales Invoices"),
		[("name", _("Sales Invoice")), ("date", _("Date")), ("customer", _("Customer")), ("customer_name", _("Customer Name")),
		 ("is_return", _("Return")), ("net_total", _("Net Total")), ("taxes", _("VAT")), ("grand_total", _("Grand Total")),
		 ("outstanding_amount", _("Outstanding"))],
		data["rows"]["invoices"],
		bold,
	)  # fmt: skip
	_sheet(
		book,
		_("Payments"),
		[("name", _("Payment Entry")), ("date", _("Date")), ("customer", _("Customer")), ("customer_name", _("Customer Name")),
		 ("payment_type", _("Type")), ("mode_of_payment", _("Mode of Payment")), ("amount", _("Amount")),
		 ("reference_no", _("Reference No"))],
		data["rows"]["payments"],
		bold,
	)  # fmt: skip
	for sheet in book.worksheets:
		sheet.sheet_view.rightToLeft = rtl
		for column in sheet.columns:
			width = max(len(str(c.value or "")) for c in column)
			sheet.column_dimensions[column[0].column_letter].width = min(max(width + 2, 10), 45)

	out = BytesIO()
	book.save(out)
	frappe.response["type"] = "binary"
	frappe.response["filename"] = f"sales-payments-{data['from_date']}-{data['to_date']}.xlsx"
	frappe.response["filecontent"] = out.getvalue()


def _sheet(book, title, columns, rows, bold) -> None:
	sheet = book.create_sheet(title[:31])
	sheet.append([label for _key, label in columns])
	for cell in sheet[1]:
		cell.font = bold
	for row in rows:
		sheet.append([_cell(row.get(key)) for key, _label in columns])


def _cell(value):
	if hasattr(value, "isoformat"):
		return str(value)
	return value


def _period(from_date, to_date):
	today = getdate()
	start = getdate(from_date) if from_date else today
	end = getdate(to_date) if to_date else start
	if start > end:
		frappe.throw(_("From Date must be on or before To Date."))
	if (end - start).days > MAX_RANGE_DAYS:
		frappe.throw(_("Choose a period of at most {0} days.").format(MAX_RANGE_DAYS))
	return start, end


def _rows(doctype, filters, fields, order_by) -> list[dict]:
	if not frappe.has_permission(doctype, "read"):
		return []
	rows = frappe.get_list(doctype, filters=filters, fields=fields, order_by=order_by, limit_page_length=MAX_ROWS)
	return [dict(r) for r in rows]


def _sum(rows, key) -> float:
	return flt(sum(flt(r.get(key)) for r in rows), 2)

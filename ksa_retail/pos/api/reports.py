import frappe

from ksa_retail.pos import reports
from ksa_retail.pos.permissions import pos_endpoint


@frappe.whitelist()
@pos_endpoint
def sales_and_payments(from_date=None, to_date=None, mine=0):
	"""Totals of sales and payments for the period (default: today)."""
	return reports.daily_summary(from_date, to_date, mine)


@frappe.whitelist(methods=["GET"])
@pos_endpoint
def export_sales_and_payments(from_date=None, to_date=None, mine=0):
	"""The same report as an Excel download."""
	reports.export_xlsx(from_date, to_date, mine)

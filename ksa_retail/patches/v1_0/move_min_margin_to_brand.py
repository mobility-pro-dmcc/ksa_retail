"""The minimum selling margin becomes an amount on the Brand (was a percent on Item and
Selling Settings)."""

import frappe

from ksa_retail.setup.install import OBSOLETE_FIELDS, setup_custom_fields


def execute():
	for name in OBSOLETE_FIELDS:
		if frappe.db.exists("Custom Field", name):
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
	setup_custom_fields()

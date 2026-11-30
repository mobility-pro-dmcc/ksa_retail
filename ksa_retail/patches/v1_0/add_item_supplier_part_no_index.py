"""Index for translating a supplier's item codes (Supplier Part No) into our Items."""

import frappe


def execute():
	frappe.db.add_index("Item Supplier", ["supplier", "supplier_part_no"], "supplier_part_no_index")

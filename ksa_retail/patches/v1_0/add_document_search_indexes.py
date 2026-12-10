"""Index behind the POS document search (ksa_retail.pos.document_search): finding a Sales
Order / Sales Invoice / Delivery Note / Quotation by the END of its number ("00192"),
fast with millions of documents.

`ksa_name_reversed` is a VIRTUAL generated column (the number reversed): adding it does not
rebuild the table; its index lets "ends with" become an indexed "starts with". Frappe never
writes it (it is not a DocType field). Safe to run again.
"""

import frappe

DOCTYPES = ("Sales Order", "Sales Invoice", "Delivery Note", "Quotation")


def execute():
	for doctype in DOCTYPES:
		table = f"tab{doctype}"
		if not frappe.db.has_column(doctype, "ksa_name_reversed"):
			frappe.db.sql_ddl(
				f"alter table `{table}` add column `ksa_name_reversed` varchar(140) as (reverse(`name`)) virtual"
			)
		if not frappe.db.sql(
			"""select 1 from information_schema.statistics
			where table_schema = database() and table_name = %s and index_name = 'ksa_search_name_reversed'""",
			table,
		):
			frappe.db.sql_ddl(f"alter table `{table}` add index `ksa_search_name_reversed` (`ksa_name_reversed`)")
		frappe.cache.delete_value(f"ksa_pos_search_index:{doctype}:ksa_search_name_reversed")
	frappe.clear_cache()  # table column lists include the new column

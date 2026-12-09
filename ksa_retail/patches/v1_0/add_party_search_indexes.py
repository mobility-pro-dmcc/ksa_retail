"""Indexes behind the POS customer / lead search (ksa_retail.pos.party_search), so it stays
fast with millions of records:

* mobile_no: an index (numbers starting with the digits typed);
* ksa_mobile_reversed: a generated column holding the mobile digits reversed, indexed
  (numbers ending with the digits typed). The database keeps it in step on every write;
  Frappe never writes it (it is not a DocType field);
* names: a FULLTEXT index (any word of the name starting with the text typed);
* Lead company_name: an index (companies starting with the text).

Safe to run again: each change is skipped when it exists.
"""

import frappe

TABLES = {
	"Customer": {"names": ["customer_name"], "indexes": ["mobile_no"]},
	"Lead": {"names": ["lead_name", "company_name"], "indexes": ["mobile_no", "company_name"]},
}


def execute():
	for doctype, config in TABLES.items():
		table = f"tab{doctype}"
		for column in config["indexes"]:
			frappe.db.add_index(doctype, [column], f"ksa_search_{column}")
		if not frappe.db.has_column(doctype, "ksa_mobile_reversed"):
			frappe.db.sql_ddl(
				f"""alter table `{table}` add column `ksa_mobile_reversed` varchar(140)
				as (reverse(regexp_replace(ifnull(`mobile_no`, ''), '[^0-9]', ''))) persistent"""
			)
		if not _has_index(table, "ksa_search_mobile_reversed"):
			frappe.db.sql_ddl(f"alter table `{table}` add index `ksa_search_mobile_reversed` (`ksa_mobile_reversed`)")
		if not _has_index(table, "ksa_search_names"):
			columns = ", ".join(f"`{c}`" for c in config["names"])
			frappe.db.sql_ddl(f"alter table `{table}` add fulltext index `ksa_search_names` ({columns})")
		for index_name in ("ksa_search_names", "ksa_search_mobile_reversed"):
			frappe.cache.delete_value(f"ksa_pos_search_index:{doctype}:{index_name}")
	frappe.clear_cache()  # table column lists include the new column


def _has_index(table: str, name: str) -> bool:
	return bool(
		frappe.db.sql(
			"""select 1 from information_schema.statistics
			where table_schema = database() and table_name = %s and index_name = %s limit 1""",
			(table, name),
		)
	)

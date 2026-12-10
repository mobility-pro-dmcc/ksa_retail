"""Finding a Sales Order, Sales Invoice, Delivery Note or Quotation by its number, fast with
millions of documents.

Indexed lookups only, per document type: the number starting with the text (primary key)
or ending with it (the reversed-number index, patches/v1_0/add_document_search_indexes),
e.g. "00192", "2026-00192" or "sinv-00192" (letters narrow it to that document type).
The final rows are read with frappe.get_list, so the user's permissions apply. Each hit
says what to open in the POS: the customer or lead, and the order or quotation.
"""

import re

import frappe
from frappe.utils import cint, cstr

from ksa_retail.pos import settings

MIN_CHARS = 3
PER_DOCTYPE = 10
LIMIT = 20
REVERSED = "ksa_name_reversed"
DOCTYPES = {
	"Sales Order": {"date": "transaction_date", "party": "customer", "party_name": "customer_name"},
	"Sales Invoice": {"date": "posting_date", "party": "customer", "party_name": "customer_name"},
	"Delivery Note": {"date": "posting_date", "party": "customer", "party_name": "customer_name"},
	"Quotation": {"date": "transaction_date", "party": "party_name", "party_name": "customer_name"},
}
# letters typed with the number narrow the search ("sinv-00192", "so 43", "عرض 12")
HINTS = {
	"Sales Invoice": ("sinv", "inv", "si", "فاتورة", "فاتوره"),
	"Sales Order": ("so", "ord", "order", "sal", "أمر", "امر"),
	"Delivery Note": ("dn", "del", "delivery", "mat", "تسليم"),
	"Quotation": ("qtn", "qt", "quo", "quotation", "عرض"),
}


def search(query: str) -> list[dict]:
	query = cstr(query).strip()
	if len(query) < MIN_CHARS:
		return []
	doctypes = _doctypes_for(query)
	# the end of the number: the query without leading letters ("sinv-00192" -> "00192")
	tail = re.sub(r"^[^\d]+", "", query)

	hits = []
	for doctype in doctypes:
		table = f"`tab{doctype}`"
		names: list[str] = []
		names += frappe.db.sql_list(
			f"select name from {table} where docstatus = 1 and name like %s limit {PER_DOCTYPE}",
			(_like_prefix(query),),
		)
		if len(tail) >= MIN_CHARS and _has_reversed_index(doctype):
			names += frappe.db.sql_list(
				f"select name from {table} where docstatus = 1 and `{REVERSED}` like %s limit {PER_DOCTYPE}",
				(_like_prefix(tail[::-1]),),
			)
		names = list(dict.fromkeys(names))
		if names:
			hits += _rows(doctype, names)

	exact = query.lower()
	hits.sort(key=lambda h: (h["name"].lower() != exact, -_ordinal(h["date"])))
	return hits[:LIMIT]


def _doctypes_for(query: str) -> list[str]:
	allowed = [d for d in DOCTYPES if d != "Quotation" or settings.get().quotations]
	allowed = [d for d in allowed if frappe.has_permission(d, "read")]
	letters = re.sub(r"[\d\s\-_/]+", " ", query.lower()).split()
	hinted = [d for d in allowed if any(word in HINTS[d] for word in letters)]
	return hinted or allowed


def _rows(doctype: str, names: list[str]) -> list[dict]:
	config = DOCTYPES[doctype]
	fields = ["name", f"{config['date']} as date", f"{config['party']} as party", f"{config['party_name']} as party_name"]
	if doctype == "Quotation":
		fields += ["quotation_to as party_type", "status"]
	else:
		fields += ["status"]
	if doctype in ("Sales Invoice", "Delivery Note"):
		fields += ["is_return"]
	if doctype == "Sales Invoice":
		fields += ["return_against"]
	rows = frappe.get_list(doctype, filters={"name": ["in", names]}, fields=fields, limit_page_length=len(names))
	orders = _orders_of(doctype, rows)
	hits = []
	for row in rows:
		hits.append(
			{
				"doctype": doctype,
				"name": row.name,
				"date": str(row.date or ""),
				"status": row.get("status"),
				"is_return": cint(row.get("is_return")),
				"party_type": row.get("party_type") or "Customer",
				"party": row.party,
				"party_name": row.party_name or row.party,
				"sales_order": row.name if doctype == "Sales Order" else orders.get(row.name),
				"quotation": row.name if doctype == "Quotation" else None,
			}
		)
	return hits


def _orders_of(doctype: str, rows) -> dict[str, str]:
	"""The Sales Order each invoice / delivery note belongs to (a return: its original's)."""
	if doctype not in ("Sales Invoice", "Delivery Note") or not rows:
		return {}
	field = "sales_order" if doctype == "Sales Invoice" else "against_sales_order"
	lookup = {row.name: row.get("return_against") or row.name for row in rows}
	if doctype == "Delivery Note":
		lookup = {row.name: row.name for row in rows}
	found = dict(
		frappe.db.sql(
			f"""select parent, max(`{field}`) from `tab{doctype} Item`
			where parent in %s and ifnull(`{field}`, '') != '' group by parent""",
			(tuple(set(lookup.values())),),
		)
	)
	return {name: found.get(source) for name, source in lookup.items() if found.get(source)}


def _ordinal(date: str) -> int:
	return int(re.sub(r"\D", "", date)[:8] or 0)


def _like_prefix(text: str) -> str:
	return re.sub(r"([\\%_])", r"\\\1", text) + "%"


def _has_reversed_index(doctype: str) -> bool:
	key = f"ksa_pos_search_index:{doctype}:ksa_search_name_reversed"
	cached = frappe.cache.get_value(key)
	if cached is None:
		cached = cint(
			frappe.db.sql(
				"""select count(*) from information_schema.statistics
				where table_schema = database() and table_name = %s and index_name = 'ksa_search_name_reversed'""",
				(f"tab{doctype}",),
			)[0][0]
		)
		frappe.cache.set_value(key, cached, expires_in_sec=3600)
	return bool(cached)

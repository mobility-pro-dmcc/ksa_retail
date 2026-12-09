"""Fast customer / lead search that stays fast with millions of records.

Every lookup uses an index (no "contains" scans):

* the code (name): exact, then starting with the text;
* names: starting with the text, then any word starting with it (FULLTEXT index);
* mobile: starting with the digits, or ending with them (an indexed generated column holds
  the reversed digits, see patches/v1_0/add_party_search_indexes.py);
* optional extra fields (e.g. email): starting with the text.

Each lookup is small (LIMIT), the names are merged in that order, and the final list is
read with frappe.get_list, so the user's permissions apply as everywhere else. Searching
starts at MIN_CHARS characters; no text = the most recently changed records.
"""

import re

import frappe
from frappe.utils import cint, cstr

MIN_CHARS = 3
MOBILE_REVERSED = "ksa_mobile_reversed"
FULLTEXT_SPECIAL = re.compile(r'[+\-<>()~*"@]')

CONFIG = {
	"Customer": {
		"names": ("customer_name",),
		"prefix": (),
		"base": "`disabled` = 0",
	},
	"Lead": {
		"names": ("lead_name", "company_name"),
		"prefix": ("email_id",),
		"base": "`status` != 'Do Not Contact'",
	},
}


def search(doctype: str, query: str, fields: list[str], limit: int) -> list[dict]:
	config = CONFIG[doctype]
	query = cstr(query).strip()
	if not query:
		return frappe.get_list(
			doctype,
			fields=fields,
			filters=_base_filters(doctype),
			order_by="modified desc",
			limit_page_length=limit,
		)
	if len(query) < MIN_CHARS:
		return []

	names: list[str] = []

	def add(found):
		for name in found:
			if name not in names:
				names.append(name)

	table = f"`tab{doctype}`"
	where = config["base"]
	starts = _like_prefix(query)

	add(frappe.db.sql_list(f"select name from {table} where {where} and name = %s", (query,)))
	add(_run(f"select name from {table} where {where} and name like %s limit {limit}", starts))
	for field in config["names"]:
		add(_run(f"select name from {table} where {where} and `{field}` like %s limit {limit}", starts))

	digits = mobile_digits(query)
	if len(digits) >= MIN_CHARS and _mostly_digits(query):
		variants = {digits} | ({"0" + digits} if digits.startswith("5") else set())
		for variant in variants:
			add(_run(f"select name from {table} where {where} and mobile_no like %s limit {limit}", _like_prefix(variant)))
		if _has_index(doctype, "ksa_search_mobile_reversed"):
			add(
				_run(
					f"select name from {table} where {where} and `{MOBILE_REVERSED}` like %s limit {limit}",
					_like_prefix(digits[::-1]),
				)
			)

	words = [w for w in FULLTEXT_SPECIAL.sub(" ", query).split() if len(w) >= MIN_CHARS]
	if words and _has_index(doctype, "ksa_search_names"):
		columns = ", ".join(f"`{f}`" for f in config["names"])
		against = " ".join(f"+{w}*" for w in words)
		add(
			_run(
				f"select name from {table} where {where} and match({columns}) against (%s in boolean mode) limit {limit}",
				against,
			)
		)

	for field in config["prefix"]:
		add(_run(f"select name from {table} where {where} and `{field}` like %s limit {limit}", starts))

	if not names:
		return []
	names = names[: limit * 3]
	rows = frappe.get_list(
		doctype,
		fields=fields,
		filters={**_base_filters(doctype), "name": ["in", names]},
		limit_page_length=len(names),
	)
	order = {name: index for index, name in enumerate(names)}
	return sorted(rows, key=lambda row: order.get(row["name"], len(order)))[:limit]


def mobile_digits(text: str) -> str:
	"""Digits of a phone number as stored locally: +966 / 966 / 00966 become a leading 0."""
	digits = re.sub(r"\D", "", cstr(text))
	for country in ("00966", "966"):
		if digits.startswith(country) and len(digits) > len(country) + 6:
			return "0" + digits[len(country) :]
	return digits


def _mostly_digits(text: str) -> bool:
	return bool(re.fullmatch(r"[\d\s+()-]+", text))


def _like_prefix(text: str) -> str:
	return re.sub(r"([\\%_])", r"\\\1", text) + "%"


def _run(sql: str, value) -> list[str]:
	return frappe.db.sql_list(sql, (value,))


def _base_filters(doctype: str) -> dict:
	return {"disabled": 0} if doctype == "Customer" else {"status": ["!=", "Do Not Contact"]}


def _has_index(doctype: str, index_name: str) -> bool:
	"""Whether the search index exists (patches/v1_0/add_party_search_indexes), cached."""
	key = f"ksa_pos_search_index:{doctype}:{index_name}"
	cached = frappe.cache.get_value(key)
	if cached is None:
		cached = cint(
			frappe.db.sql(
				"""select count(*) from information_schema.statistics
				where table_schema = database() and table_name = %s and index_name = %s""",
				(f"tab{doctype}", index_name),
			)[0][0]
		)
		frappe.cache.set_value(key, cached, expires_in_sec=3600)
	return bool(cached)

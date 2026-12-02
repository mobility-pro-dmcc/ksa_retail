"""Batch Server Scripts (copied from ksa_customizations), applied on install.

The scripts set each row's Batch from its Production Year, creating the Batch
when needed. They need a `production_year` field on Batch, Item Price and
Quotation Item; those custom fields are installed first from data/custom_fields.json.

Data files:
    data/custom_fields.json   production_year on Batch, Item Price, Quotation Item
    data/server_scripts.json  the 10 "Batch" Server Scripts

Records are matched by name: missing ones are created, existing ones updated.
To apply on a site where ksa_retail is already installed:

    bench --site <site> execute ksa_retail.setup.server_scripts.install
"""

import json
import os

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
META_KEYS = {"doctype", "name", "owner", "creation", "modified", "modified_by", "idx", "docstatus"}
REQUIRED_DOCTYPE = "Production Year"


def install():
	if not frappe.db.exists("DocType", REQUIRED_DOCTYPE):
		print(
			f"KSA Retail: DocType '{REQUIRED_DOCTYPE}' not found, "
			"skipped the Batch Server Scripts and their custom fields."
		)
		return

	install_custom_fields()
	applied, skipped, failed = install_server_scripts()
	frappe.db.commit()

	print(f"KSA Retail: Batch Server Scripts: {applied} applied, {len(skipped)} skipped, {len(failed)} failed")
	for line in skipped:
		print(f"    skipped: {line}")
	for line in failed:
		print(f"    FAILED:  {line}")


def load(filename):
	with open(os.path.join(DATA_DIR, filename), encoding="utf-8") as f:
		return json.load(f)


def install_custom_fields():
	fields = {}
	for row in load("custom_fields.json"):
		fields.setdefault(row["dt"], []).append({k: v for k, v in row.items() if k not in META_KEYS})
	create_custom_fields(fields, update=True)


def install_server_scripts():
	applied, skipped, failed = 0, [], []
	for row in load("server_scripts.json"):
		target = row.get("reference_doctype")
		if target and not frappe.db.exists("DocType", target):
			skipped.append(f"{row['name']} (DocType {target} not found)")
			continue
		try:
			values = {k: v for k, v in row.items() if k not in META_KEYS}
			if frappe.db.exists("Server Script", row["name"]):
				doc = frappe.get_doc("Server Script", row["name"])
				doc.update(values)
				doc.save(ignore_permissions=True)
			else:
				doc = frappe.get_doc({**values, "doctype": "Server Script"})
				doc.insert(ignore_permissions=True, set_name=row["name"])
			applied += 1
		except Exception as e:
			frappe.db.rollback()
			failed.append(f"{row['name']}: {e}")
			frappe.log_error(title=f"KSA Retail install: Server Script {row['name']}")
		else:
			frappe.db.commit()
	return applied, skipped, failed

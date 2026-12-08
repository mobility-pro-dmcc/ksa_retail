# Quotation Item: inventory dimension values (Production Year) chosen on a POS quotation,
# carried to the Sales Order made from it. Same format as "Export Customizations to App" (20261208_144157).
# Applies customizations of Quotation Item from customizations/updates/quotation_item_20261208_144157

import json
import os

import frappe
from frappe.modules.utils import sync_customizations_for_doctype


def execute():
	folder = frappe.get_app_path("ksa_retail", "customizations", "updates", "quotation_item_20261208_144157")

	for fname in sorted(os.listdir(folder)):
		if not fname.endswith(".json"):
			continue
		with open(os.path.join(folder, fname)) as f:
			data = json.load(f)
		sync_customizations_for_doctype(data, folder, fname)

	frappe.clear_cache()

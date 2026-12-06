# Address: ZATCA Phase 2 buyer address parts (building number, street, district, additional
# number), in the same format as "Export Customizations to App" (20261206_084724).
# Applies customizations of Address from customizations/updates/address_20261206_084724

import json
import os

import frappe
from frappe.modules.utils import sync_customizations_for_doctype


def execute():
	folder = frappe.get_app_path("ksa_retail", "customizations", "updates", "address_20261206_084724")

	for fname in sorted(os.listdir(folder)):
		if not fname.endswith(".json"):
			continue
		with open(os.path.join(folder, fname)) as f:
			data = json.load(f)
		sync_customizations_for_doctype(data, folder, fname)

	frappe.clear_cache()

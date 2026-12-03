# Brand: ksa_min_margin (KSA Retail POS minimum margin over valuation rate), in the same
# format as "Export Customizations to App" (20261202_151604).
# Applies customizations of Brand from customizations/updates/brand_20261202_151604

import json
import os

import frappe
from frappe.modules.utils import sync_customizations_for_doctype


def execute():
	folder = frappe.get_app_path("ksa_retail", "customizations", "updates", "brand_20261202_151604")

	for fname in sorted(os.listdir(folder)):
		if not fname.endswith(".json"):
			continue
		with open(os.path.join(folder, fname)) as f:
			data = json.load(f)
		sync_customizations_for_doctype(data, folder, fname)

	frappe.clear_cache()

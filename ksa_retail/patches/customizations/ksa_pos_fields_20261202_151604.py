# KSA Retail POS fields, in the same format as "Export Customizations to App" (20261202_151604).
# Applies customizations from customizations/updates/ksa_pos_fields_20261202_151604:
#   Sales Order / Payment Entry: ksa_pos_ref (duplicate-submission guard)
#   Sales Order Item: production_year (inventory dimension), ksa_supplier (bought from supplier)
#   Purchase Invoice / Purchase Receipt: ksa_sales_order (documents buying an order's lines)
#   Brand: ksa_min_margin (minimum margin over valuation rate)

import json
import os

import frappe
from frappe.modules.utils import sync_customizations_for_doctype


def execute():
	folder = frappe.get_app_path("ksa_retail", "customizations", "updates", "ksa_pos_fields_20261202_151604")

	for fname in sorted(os.listdir(folder)):
		if not fname.endswith(".json"):
			continue
		with open(os.path.join(folder, fname)) as f:
			data = json.load(f)
		sync_customizations_for_doctype(data, folder, fname)

	frappe.clear_cache()

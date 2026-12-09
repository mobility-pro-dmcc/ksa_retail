# Copyright (c) 2026, MobilityPro and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class KSAPOSSettings(Document):
	def on_update(self):
		frappe.cache.delete_value("ksa_pos_settings")

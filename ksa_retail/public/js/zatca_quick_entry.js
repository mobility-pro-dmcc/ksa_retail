// Customer / Supplier quick entry (Desk): the ZATCA Phase 2 national address parts in place
// of the free address lines. The server (ksa_retail.zatca_address) builds the address lines
// and puts the parts on the primary address it creates.
frappe.provide("frappe.ui.form");

(function () {
	const Form = frappe.ui.form.ContactAddressQuickEntryForm;
	if (!Form || Form.prototype.__ksa_zatca_address) return;
	const original = Form.prototype.get_variant_fields;
	const company = "eval:doc.customer_type=='Company'";

	const individual = "eval:doc.customer_type=='Individual'";
	const notIndividual = "eval:doc.customer_type!='Individual'";

	Form.prototype.get_variant_fields = function () {
		const fields = original.call(this);
		const at = fields.findIndex((f) => f.fieldname === "address_line1");
		if (at < 0) return fields;
		const parts = [
			// an individual: one address line (its city is the territory)
			{ label: __("Address"), fieldname: "address_line1", fieldtype: "Data", depends_on: individual, mandatory_depends_on: individual },
			{ label: __("Street"), fieldname: "custom_street", fieldtype: "Data", depends_on: notIndividual, mandatory_depends_on: company },
			{ label: __("Building Number"), fieldname: "custom_building_number", fieldtype: "Data", depends_on: notIndividual, mandatory_depends_on: company },
			{ label: __("Additional Number"), fieldname: "custom_additional_number", fieldtype: "Data", depends_on: notIndividual },
			{ label: __("Area/District"), fieldname: "custom_area", fieldtype: "Data", depends_on: notIndividual, mandatory_depends_on: company },
		];
		const result = fields.filter((f) => f.fieldname !== "address_line1" && f.fieldname !== "address_line2");
		result.splice(at, 0, ...parts);
		for (const field of result) {
			if (["city", "pincode", "state", "country"].includes(field.fieldname)) field.depends_on = notIndividual;
			if (field.fieldname === "city" || field.fieldname === "pincode") field.mandatory_depends_on = company;
			if (field.fieldname === "pincode") field.label = __("Postal Code");
		}
		return result;
	};
	Form.prototype.__ksa_zatca_address = true;
})();

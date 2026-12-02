frappe.ui.form.on('Item', {
	brand(frm) { set_item_name(frm); },
	custom_tire_size(frm) { set_item_name(frm); },
	tire_size(frm) { set_item_name(frm); },
	ply_rating(frm) { set_item_name(frm); },
	tire_pattern(frm) { set_item_name(frm); }
});

function set_item_name(frm) {
	const { brand, ply_rating, tire_pattern } = frm.doc;
	const tire_size = frm.doc.custom_tire_size || frm.doc.tire_size;

	if (!brand) return;

	frappe.db.get_value('Brand', brand, 'custom_abbreviation').then(r => {
		const abbr = (r.message && r.message.custom_abbreviation) || brand;
		const parts = [
			[abbr, tire_size].filter(Boolean).join(' '),
			ply_rating,
			tire_pattern
		].filter(Boolean);

		frm.set_value('item_name', parts.join(' | '));
	});
}
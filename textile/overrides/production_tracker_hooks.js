erpnext.item_tracker.add_filters("Production Tracker", ["Print Order", "Pretreatment Order"].map((doctype) => ({
	fieldname: frappe.scrub(doctype),
	label: doctype,
	fieldtype: "Link",
	options: doctype,
	get_query: function() {
		return {
			filters: {
				"company": frappe.query_report.get_filter_value("company"),
				"docstatus": 1,
			},
		};
	},
})));

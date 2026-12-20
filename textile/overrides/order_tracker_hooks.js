let order_filters = ["Print Order", "Pretreatment Order"].map((doctype) => ({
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
}));

for (let report of ["Sales Tracker", "Production Tracker"]) {
	erpnext.order_tracker.add_filters(report, order_filters);
}

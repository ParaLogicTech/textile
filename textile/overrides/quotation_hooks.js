frappe.provide("textile");

frappe.ui.form.on("Quotation", {
	refresh: function(frm) {
		textile.add_check_rate_buttons(frm);
	},
});

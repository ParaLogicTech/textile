frappe.provide("textile");

textile.TextileOrder = class TextileOrder extends erpnext.stock.StockController {
	setup() {
		this.setup_queries();
	}

	refresh() {
		erpnext.toggle_naming_series();
		erpnext.hide_company();
	}

	setup_queries() {
		this.frm.set_query("customer", erpnext.queries.customer);

		for (let warehouse_field of ["fabric_warehouse", "source_warehouse", "wip_warehouse", "fg_warehouse"]) {
			this.frm.set_query(warehouse_field, () => {
				return erpnext.queries.warehouse(this.frm.doc);
			});
		}

		this.frm.set_query("cost_center", () => {
			return {
				filters: {
					"company": this.frm.doc.company,
					"is_group": 0,
				},
			};
		});
	}

	get_is_internal_customer() {
		if (!this.frm.doc.customer || !this.frm.doc.company) {
			return this.frm.set_value("is_internal_customer", 0);
		} else {
			return frappe.call({
				method: "erpnext.selling.doctype.customer.customer.is_internal_company_customer",
				args: {
					customer: this.frm.doc.customer,
					company: this.frm.doc.company,
				},
				callback: (r) => {
					return this.frm.set_value("is_internal_customer", r.message);
				},
			});
		}
	}

	get_fabric_stock_qty(prefix) {
		let fabric_field = cstr(prefix) + "fabric_item";
		let qty_field = cstr(prefix) + "fabric_stock_qty";
		let available_field = cstr(prefix) + "fabric_available_qty";
		let fabric_item = this.frm.doc[fabric_field];

		if (fabric_item && this.frm.doc.fabric_warehouse) {
			return this.frm.call({
				method: "erpnext.stock.get_item_details.get_bin_details_for_form",
				args: {
					item_code: fabric_item,
					warehouse: this.frm.doc.fabric_warehouse,
					doctype: this.frm.doctype,
					customer: this.frm.doc.customer,
				},
				callback: (r) => {
					if (r.message) {
						this.frm.set_value({
							[qty_field]: flt(r.message.actual_qty),
							[available_field]: flt(r.message.available_qty),
						});
					}
				},
			});
		} else {
			this.frm.set_value({
				[qty_field]: 0,
				[available_field]: 0,
			});
		}
	}

	set_items_delivery_date() {
		for (let d of this.frm.doc.items || []) {
			d.delivery_date = this.frm.doc.delivery_date;
			refresh_field("delivery_date", d.name, "items");
		}
	}

	setup_reassign_customer_button() {
		let doc = this.frm.doc;
		if (doc.docstatus != 1 || doc.status == "Closed" || flt(doc.per_delivered)) {
			return;
		}
		if (!doc.__onload?.can_reassign_customer || !frappe.model.can_write(doc.doctype)) {
			return;
		}

		this.frm.add_custom_button(__("Reassign") + " " + __("Customer"), () => {
			this.reassign_customer();
		}, __("Reassign"));
	}

	add_tracker_buttons(filter_fieldname) {
		for (let report of ["Sales Tracker", "Production Tracker"]) {
			if (!erpnext.utils.has_report_permission(report)) {
				continue;
			}

			this.frm.add_custom_button(__(report), () => {
				frappe.route_options = {
					company: this.frm.doc.company,
					from_date: "",
					to_date: "",
					[filter_fieldname]: this.frm.doc.name,
					stage: "",
				};
				frappe.set_route("query-report", report);
			}, __("View"));
		}
	}

	add_production_register_button(report_name, filter_fieldname) {
		if (!erpnext.utils.has_report_permission(report_name)) {
			return;
		}

		this.frm.add_custom_button(__(report_name), () => {
			frappe.route_options = {
				company: this.frm.doc.company,
				from_date: "",
				to_date: "",
				[filter_fieldname]: this.frm.doc.name,
			};
			frappe.set_route("query-report", report_name);
		}, __("View"));
	}

	reassign_customer() {
		this.frm.check_if_unsaved();

		let dialog = new frappe.ui.Dialog({
			title: __("Reassign Customer"),
			no_submit_on_enter: true,
			fields: [
				{
					fieldtype: "Link",
					label: __("New Customer"),
					fieldname: "customer",
					reqd: 1,
					options: "Customer",
					onchange: () => {
						let customer = dialog.get_value("customer");
						if (customer) {
							frappe.db.get_value("Customer", customer, "customer_name", (r) => {
								if (r) {
									dialog.set_value("customer_name", r.customer_name);
								}
							});
						} else {
							dialog.set_value("customer_name", null);
						}
					},
				},
				{
					fieldtype: "Data",
					label: __("Customer Name"),
					fieldname: "customer_name",
					read_only: 1,
				},
			],
		});

		dialog.set_primary_action(__("Reassign"), () => {
			let values = dialog.get_values();
			return frappe.call({
				method: "textile.controllers.textile_order.reassign_customer",
				args: {
					doctype: this.frm.doc.doctype,
					name: this.frm.doc.name,
					customer: values.customer,
				},
				callback: (r) => {
					if (!r.exc) {
						dialog.hide();
						this.frm.reload_doc();
					}
				},
			});
		});

		dialog.show();
	}
};

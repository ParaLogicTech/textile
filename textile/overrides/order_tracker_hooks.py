from erpnext.stock.report.order_tracker import get_dimension_fields

OPEN_WORK_ORDER = "wo.docstatus = 1 and wo.status in ('Not Started', 'In Process', 'To Pack')"


def update_production_tracker_stages(stages):
	order = next(stage for stage in stages if stage["key"] == "order")
	order["sources"] += [
		{
			"doctype": "Print Order",
			"item_doctype": "Print Order Item",
			"fields": {
				"date": "p.transaction_date",
				"qty": "i.stock_print_length",
				# Before its design's item is made: the fabric it prints on, by the design's name
				"item_code": "ifnull(i.item_code, p.fabric_item)",
				"item_name": "ifnull(i.item_name, i.design_name)",
				"warehouse": "p.fg_warehouse",
				"company": "p.company",
				"uom": "i.stock_uom",
				"stock_uom": "i.stock_uom",
				"conversion_factor": "1",
				"alt_uom": "im.alt_uom",
				"alt_uom_size": "im.alt_uom_size",
				"schedule_date": "p.delivery_date",
				"customer": "p.customer",
				"customer_name": "p.customer_name",
				"sales_order": """(select so.parent
					from `tabSales Order Item` so
					where so.print_order_item = i.name and so.docstatus = 1
					limit 1)""",
				**get_dimension_fields("Print Order", "Print Order Item"),
				"stopped": "p.status = 'Closed'",
				"status": "p.status",
			},
			"pending_conditions": [f"""(p.status not in ('Closed', 'Completed') and i.work_order_qty < i.stock_print_length
				or exists(select wo.name from `tabWork Order` wo where wo.print_order_item = i.name and {OPEN_WORK_ORDER}))"""],
			"document_filter": "print_order",
			"work_order_field": "print_order_item",
		},
		{
			"doctype": "Pretreatment Order",
			"item_doctype": None,
			"fields": {
				"date": "p.transaction_date",
				"qty": "p.stock_qty",
				"item_code": "p.ready_fabric_item",
				"item_name": "p.ready_fabric_item_name",
				"warehouse": "p.fg_warehouse",
				"company": "p.company",
				"uom": "p.stock_uom",
				"stock_uom": "p.stock_uom",
				"conversion_factor": "1",
				"alt_uom": "im.alt_uom",
				"alt_uom_size": "im.alt_uom_size",
				"schedule_date": "p.delivery_date",
				"customer": "p.customer",
				"customer_name": "p.customer_name",
				"sales_order": """(select so.parent
					from `tabSales Order Item` so
					where so.pretreatment_order = p.name and so.docstatus = 1
					limit 1)""",
				**get_dimension_fields("Pretreatment Order", None),
				"stopped": "p.status = 'Closed'",
				"status": "p.status",
			},
			"pending_conditions": [f"""(p.status not in ('Closed', 'Completed') and p.work_order_qty < p.stock_qty
				or exists(select wo.name from `tabWork Order` wo where wo.pretreatment_order = p.name and {OPEN_WORK_ORDER}))"""],
			"document_filter": "pretreatment_order",
			"work_order_field": "pretreatment_order",
		},
	]

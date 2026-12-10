def get_warehouse_maps(env, company):
    warehouses = env["stock.warehouse"].sudo().search(
        [("company_id", "=", company.id), ("active", "=", True)],
        order="sequence, id",
    )
    fp_to_wh = {}
    main_wh = False
    for wh in warehouses:
        fp = getattr(wh, "department_fiscal_position_id", False)
        if fp:
            fp_to_wh[fp.id] = wh
        elif not main_wh:
            main_wh = wh
    if not main_wh and warehouses:
        main_wh = warehouses[0]

    dept_to_wh = {}
    if "sa.department" in env:
        depts = env["sa.department"].sudo().search([("company_id", "=", company.id)])
        for d in depts:
            if getattr(d, "warehouse_id", False):
                dept_to_wh[d.id] = d.warehouse_id
    return fp_to_wh, dept_to_wh, main_wh


def resolve_move_warehouse(move, fp_to_wh, dept_to_wh, main_wh):
    if move.fiscal_position_id and move.fiscal_position_id.id in fp_to_wh:
        wh = fp_to_wh[move.fiscal_position_id.id]
        return wh, move.fiscal_position_id.name

    so_whs = move.invoice_line_ids.mapped("sale_line_ids.order_id.warehouse_id")
    if so_whs:
        wh = so_whs[0]
        return wh, wh.name

    po_whs = move.line_ids.mapped("purchase_line_id.order_id.picking_type_id.warehouse_id")
    if po_whs:
        wh = po_whs[0]
        return wh, wh.name

    dept = getattr(move.invoice_user_id, "sa_department_id", False)
    if dept and dept.id in dept_to_wh:
        wh = dept_to_wh[dept.id]
        return wh, dept.name

    if main_wh:
        return main_wh, main_wh.name
    return False, (move.fiscal_position_id.name or "Main Warehouse")

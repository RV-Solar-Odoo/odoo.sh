def migrate(cr, version):
    """Companies that existed before the late fee got an empty percent (Odoo only applies a
    field default to new records). Set them to 1.5 (SPEC decision 79)."""
    cr.execute("""
        UPDATE res_company
           SET int_late_fee_percent = 1.5
         WHERE int_late_fee_percent IS NULL OR int_late_fee_percent = 0
    """)

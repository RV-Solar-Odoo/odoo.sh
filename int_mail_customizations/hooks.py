def post_init_hook(env):
    env["res.users"]._int_mail_assign_default_recipient()

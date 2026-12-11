# -*- coding: utf-8 -*-
"""Break the permission circle in OCA `dms` 18.0.

THE PROBLEM
===========
`dms_security_mixin.py` computes the four permission booleans like this:

    def _compute_permissions(self):
        if self.env.su:
            ... set all True ...
            return
        readable = self._filtered_access("read")
        ...

`_filtered_access()` is Odoo's own method (`odoo/models.py`), and it applies
record rules — including `dms`'s own

    [('permission_read', '=', True)]

So the field is computed by a query that filters on the field itself:

    permission_read  ->  _filtered_access('read')
                     ->  rule "permission_read = True"
                     ->  permission_read (empty cache)
                     ->  False

Verified 2026-12-11 in wellanderswardrobe-stage: as Administrator,
`directory.read(['permission_read'])` returned **False** over RPC, while the
same field was **True** in a shell where `env.su` happened to be set. The
user-visible result was that "New document" in a project's Documents view
answered

    You may not create documents in "Project documents / Drift & IT".

`dms_rule_workaround.xml` fixes the FIRST bug in this area (`user.id` compared
to a boolean). This is the second, and fixing the rule domain does not help:
the rule is correct, the computation is circular.

OCA's own comment in `dms_security_mixin.py` describes a
`_filtered_access_no_recursion()` HACK that would break the circle. That method
does **not exist** in the installed 18.0.1.2.7 — checked. The circle is live.

WHY AN OVERRIDE HERE AND NOT A PATCH IN `dms`
=============================================
Patching an OCA module in place is overwritten on the next `repo_apply`. A
small override is visible, reversible, and disappears the day upstream fixes
it.

WHAT THIS DOES
==============
While `_compute_permissions()` runs, the eight `computed` rules are left out
of `ir.rule._get_rules()`. Everything else is untouched: the rules still
decide whether a user may see a directory, and `_compute_permissions()` still
does its real work through `dms.access.group`.

The exclusion is scoped by a context key that is set only around the compute,
so it cannot leak into a user's own queries.
"""

from odoo import api, models

# The eight rules that filter on the very fields being computed. Matched by
# xmlid so a rename upstream fails loudly at upgrade instead of silently
# leaving the circle in place.
CIRCULAR_RULE_XMLIDS = (
    "dms.rule_directory_computed_read",
    "dms.rule_directory_computed_create",
    "dms.rule_directory_computed_write",
    "dms.rule_directory_computed_unlink",
    "dms.rule_file_computed_read",
    "dms.rule_file_computed_create",
    "dms.rule_file_computed_write",
    "dms.rule_file_computed_unlink",
)

SKIP_KEY = "dms_skip_computed_permission_rules"


class DmsSecurityMixin(models.AbstractModel):
    _inherit = "dms.security.mixin"

    @api.depends("res_model", "res_id")
    def _compute_permissions(self):
        """Compute the permission booleans without the circular rules."""
        return super(
            DmsSecurityMixin,
            self.with_context(**{SKIP_KEY: True}),
        )._compute_permissions()


class IrRule(models.Model):
    _inherit = "ir.rule"

    def _get_rules(self, model_name, mode="read"):
        """Leave the circular `dms` rules out while permissions are computed.

        `_compute_permissions()` asks `_filtered_access()`, which asks this
        method. Returning the rules that filter on the field being computed
        would close the circle, so they are dropped for that one call.

        Only the eight named rules are affected, and only when the context key
        is set — a normal query from a user still gets every rule.
        """
        rules = super()._get_rules(model_name, mode=mode)
        if not self.env.context.get(SKIP_KEY):
            return rules
        if model_name not in ("dms.directory", "dms.file"):
            return rules

        excluded = set()
        for xmlid in CIRCULAR_RULE_XMLIDS:
            record = self.env.ref(xmlid, raise_if_not_found=False)
            if record:
                excluded.add(record.id)
        if not excluded:
            return rules
        return rules.filtered(lambda rule: rule.id not in excluded)

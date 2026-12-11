# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
#
# One import per line, on purpose. `ruff --fix` collapses these into a single
# parenthesised import, and when a new module is added the collapsed block is
# edited in place and the new line is silently dropped. That happened twice
# while this module was written. The noqa keeps ruff off them.

from . import controllers  # noqa: F401
from . import models  # noqa: F401

# The hook must be a NAME in this package's namespace, not a module: Odoo
# does getattr(py_module, "post_init_hook"). `from . import hooks` imports
# the module and leaves the function invisible — which is exactly the
# AttributeError this line fixes.
from .hooks import post_init_hook  # noqa: F401

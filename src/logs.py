# ##### BEGIN GPL LICENSE BLOCK #####
#
#   This program is free software: you can redistribute it and/or modify
#   it under the terms of the GNU General Public License as published by
#   the Free Software Foundation, either version 3 of the License, or
#   (at your option) any later version.
#
#   This program is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#   GNU General Public License for more details.
#
#   You should have received a copy of the GNU General Public License
#   along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# ##### END GPL LICENSE BLOCK #####

"""Trace level logging and helpers shared by the add-on modules.

Python ships DEBUG as the lowest standard level. The replication path benefits
from a level below it: per-tick details are only interesting while hunting a
sync bug and would drown a normal debug log. ``REALTIME_COOP_LOG_LEVEL=TRACE``
turns them on; ``TRACE`` is intentionally not exposed in the preferences, so a
user cannot leave a session running with per-tick logging by accident.
"""

import logging
import os
import time

TRACE = 5
logging.addLevelName(TRACE, "TRACE")


def trace(message, *args, **kwargs):
    """Log at TRACE, below DEBUG."""
    logging.log(TRACE, message, *args, **kwargs)


def trace_enabled():
    return logging.getLogger().isEnabledFor(TRACE)


def level_from_environment(default=logging.INFO):
    """Resolve the root log level from REALTIME_COOP_LOG_LEVEL."""
    name = os.environ.get("REALTIME_COOP_LOG_LEVEL", "").strip().upper()
    if not name:
        return default
    if name == "TRACE":
        return TRACE
    return getattr(logging, name, default)


class Timer(object):
    """Wall clock helper for the per-tick timing traces."""

    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.elapsed_ms = (time.perf_counter() - self.start) * 1000.0
        return False

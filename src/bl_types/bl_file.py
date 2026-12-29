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
#
#   MODIFIED BY Realtime Coop Creation (fork of multi_user), 2026-12-29.
#   See NOTICE for the change list.



import logging
import sys
from pathlib import Path, WindowsPath, PosixPath

import bpy
from replication.protocol import ReplicatedDatablock

from .. import utils
from ..utils import get_preferences


def file_basename(filepath):
    """Basename of a file path, tolerating the //relative prefix.

    ``Path("//a.png").name`` is empty on Windows because "//" parses as a UNC
    root, so the prefix has to be stripped before taking the name.
    """
    return Path(str(filepath).replace("\\", "/").lstrip("/")).name


def get_filepath(filename):
    """
    Construct the local filepath
    """
    return str(Path(
        utils.get_preferences().cache_directory,
        filename
    ))


def ensure_cache_parent(path):
    """Create the cache directory that will receive a transferred file.

    Peers write every file into their own cache. The folder may not exist yet
    (fresh cache, or a nested name), and open(path, "wb") would otherwise fail
    with FileNotFoundError, which the caller swallows as a mere warning.
    """
    parent = Path(path).parent
    if not parent.exists():
        logging.info(f"Creating cache directory {parent}")
        parent.mkdir(parents=True, exist_ok=True)
    return parent


def ensure_unpacked(datablock):
    if datablock.packed_file:
        logging.info(f"Unpacking {datablock.name}")

        filename = file_basename(bpy.path.abspath(datablock.filepath))
        datablock.filepath = get_filepath(filename)

        datablock.unpack(method="WRITE_ORIGINAL")


class BlFile(ReplicatedDatablock):
    bl_id = 'file'
    bl_name = "file"
    bl_class = Path
    bl_check_common = False
    bl_icon = 'FILE'
    bl_reload_parent = True

    @staticmethod
    def construct(data: dict) -> object:
        return Path(get_filepath(data['name']))

    @staticmethod
    def resolve(data: dict) -> object:
        return Path(get_filepath(data['name']))

    @staticmethod
    def dump(datablock: object) -> dict:
        """
        Read the file and return a dict as:
        {
            name : filename
            extension :
            file: file content
        }
        """
        logging.info("Extracting file metadata")

        data = {
            'name': datablock.name,
        }

        try:
            size = datablock.stat().st_size
        except OSError as e:
            logging.warning(f"{datablock} is missing, skipping transfer ({e})")
            return data

        logging.info(f"Reading {datablock.name} content: {size} bytes")

        try:
            file = open(datablock, "rb")
            data['file'] = file.read()
            file.close()
        except OSError as e:
            logging.warning(f"{datablock} doesn't exist, skipping ({e})")

        return data

    @staticmethod
    def load(data: dict, datablock: object):
        """
        Writing the file
        """

        if 'file' not in data:
            logging.warning(f"{datablock} has no payload, skipping")
            return

        try:
            ensure_cache_parent(datablock)
            file = open(datablock, "wb")
            file.write(data['file'])

            if get_preferences().clear_memory_filecache:
                del data["file"]
        except IOError as e:
            logging.warning(f"{datablock} could not be written, skipping ({e})")
        else:
            file.close()

    @staticmethod
    def resolve_deps(datablock: object) -> list[object]:
        return []

    @staticmethod
    def needs_update(datablock: object, data: dict) -> bool:
        if get_preferences().clear_memory_filecache:
            return False
        else:
            if not datablock:
                return None

            if not data:
                return True

            try:
                memory_size = sys.getsizeof(data['file'])-33
                disk_size = datablock.stat().st_size
            except OSError:
                # The file disappeared; keep the node around and let dump()
                # decide whether there is anything to send.
                return True

            if memory_size != disk_size:
                return True
            else:
                return False


_type = [WindowsPath, PosixPath]
_class = BlFile

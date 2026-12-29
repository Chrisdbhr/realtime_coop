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


from pathlib import Path

import logging

import bpy

from replication.protocol import ReplicatedDatablock
from .dump_anything import Dumper, Loader
from .bl_file import get_filepath
from .bl_datablock import resolve_datablock_from_uuid


def image_basename(filepath):
    """Basename of a Blender image path, tolerating the //relative prefix.

    ``Path("//a.png").name`` is empty on Windows because "//" parses as a UNC
    root, so the prefix has to be stripped before taking the name.
    """
    return Path(str(filepath).replace("\\", "/").lstrip("/")).name


def normalize_image_filename(filename):
    """Reduce whatever path shape a peer sent to a plain file name.

    Peers may send an absolute path from their own machine, a //relative path,
    or just a bare name. Only the basename is portable across computers, so
    everything else is dropped before it becomes a local cache path.
    """
    return image_basename(filename) or str(filename)


def resolve_image_filepath(filename):
    """Return a usable absolute path for an image.

    Priority:
      1. the local cache file, when the peer already received it;
      2. a path that exists next to the current .blend (relative //... paths);
      3. the cache path anyway, so a later transfer can fill it in.

    The cache is the shared location every peer writes to, so a relative
    filepath that only resolves on the host machine must not win over it.
    """
    # Peers on other machines may send absolute paths from their own disk or a
    # //relative path; only the file name travels meaningfully.
    name = normalize_image_filename(filename)
    on_disk = Path(filename) if Path(str(filename)).is_absolute() else None

    cached = Path(get_filepath(name))
    if cached.exists():
        return str(cached)

    # A genuine absolute path from this machine, or a name sitting next to the
    # .blend currently open (the authoring peer).
    if on_disk and on_disk.exists():
        return str(on_disk)

    sibling = Path(bpy.path.abspath(f"//{name}"))
    if sibling.exists():
        return str(sibling)

    # Not found anywhere yet: point at the cache so resolve_deps can fetch it.
    return str(cached)


format_to_ext = {
    'BMP': 'bmp',
    'IRIS': 'sgi',
    'PNG': 'png',
    'JPEG': 'jpg',
    'JPEG2000': 'jp2',
    'TARGA': 'tga',
    'TARGA_RAW': 'tga',
    'CINEON': 'cin',
    'DPX': 'dpx',
    'OPEN_EXR_MULTILAYER': 'exr',
    'OPEN_EXR': 'exr',
    'HDR': 'hdr',
    'TIFF': 'tiff',
    'AVI_JPEG': 'avi',
    'AVI_RAW': 'avi',
    'FFMPEG': 'mpeg',
}


def repair_image_paths():
    """Point images with a dead path at a file that exists next to the blend.

    Files authored on another machine often carry an absolute path into a cache
    that no longer exists. Before that turns into a missing texture (and a
    missing dependency during session sync), look for the same basename next to
    the current .blend and in the local cache.
    """
    repaired = []
    for image in bpy.data.images:
        if image.packed_file or image.source == 'GENERATED' or not image.filepath:
            continue

        current = Path(bpy.path.abspath(image.filepath))
        if current.exists():
            continue

        name = image_basename(image.filepath)
        if not name:
            continue

        sibling = Path(bpy.path.abspath(f"//{name}"))
        cached = Path(get_filepath(name))

        if sibling.exists():
            image.filepath = f"//{name}"
        elif cached.exists():
            image.filepath = str(cached)
        else:
            # Keep it relative to the blend so a later transfer or a manual
            # relink has the best chance of finding it.
            image.filepath = f"//{name}"
            logging.warning(
                f"Image {image.name}: {name} not found next to the blend or "
                f"in the cache")
            continue

        repaired.append((image.name, str(image.filepath)))

    if repaired:
        logging.info(f"Repaired {len(repaired)} image path(s): {repaired}")
    return repaired


class BlImage(ReplicatedDatablock):
    bl_id = "images"
    bl_class = bpy.types.Image
    bl_check_common = False
    bl_icon = 'IMAGE_DATA'
    bl_reload_parent = False

    @staticmethod
    def construct(data: dict) -> object:
        return bpy.data.images.new(
            name=data['name'],
            width=data['size'][0],
            height=data['size'][1]
        )

    @staticmethod
    def load(data: dict, datablock: object):
        loader = Loader()
        loader.load(datablock, data)

        # datablock.name = data.get('name')
        datablock.source = 'FILE'
        datablock.filepath_raw = resolve_image_filepath(data['filename'])
        color_space_name = data.get("colorspace")

        if color_space_name:
            datablock.colorspace_settings.name = color_space_name

    @staticmethod
    def dump(datablock: object) -> dict:
        filename = image_basename(datablock.filepath)

        data = {
            "filename": filename
        }

        dumper = Dumper()
        dumper.depth = 2
        dumper.include_filter = [
            "name",
            # 'source',
            'size',
            'alpha_mode']
        data.update(dumper.dump(datablock))
        data['colorspace'] = datablock.colorspace_settings.name

        return data

    @staticmethod
    def resolve(data: dict) -> object:
        uuid = data.get('uuid')
        return resolve_datablock_from_uuid(uuid, bpy.data.images)

    @staticmethod
    def resolve_deps(datablock: object) -> list[object]:
        deps = []

        if datablock.packed_file:
            filename = image_basename(bpy.path.abspath(datablock.filepath))
            datablock.filepath_raw = resolve_image_filepath(filename)
            datablock.save()
            # An image can't be unpacked to the modified path
            # TODO: make a bug report
            datablock.unpack(method="REMOVE")

        elif datablock.source == "GENERATED":
            filename = f"{datablock.name}.png"
            datablock.filepath = resolve_image_filepath(filename)
            datablock.save()

        # A relative filepath (//w-desert_sand.png) resolves next to whatever
        # .blend is open, which is wrong on every peer that did not author it.
        # Redirect to the cache whenever the current path is unusable.
        if datablock.filepath and not Path(
                bpy.path.abspath(datablock.filepath)).exists():
            # Path("//x.png").name is "" on Windows: "//" parses as a UNC root,
            # so the basename must be stripped by hand.
            basename = image_basename(datablock.filepath)
            if basename:
                fallback = resolve_image_filepath(basename)
                if fallback:
                    datablock.filepath_raw = fallback

        if datablock.filepath:
            filepath = Path(bpy.path.abspath(datablock.filepath))
            if filepath.exists():
                deps.append(filepath)
            else:
                # An image whose source vanished (old cache path, moved file)
                # still replicates its metadata, but there is no byte payload
                # to send. Adding the Path anyway made BlFile.dump raise
                # FileNotFoundError inside the session listen timer, which
                # aborted the host sync.
                logging.warning(
                    f"Image {datablock.name}: file not found "
                    f"({datablock.filepath}), skipping file transfer")

        return deps

    @staticmethod
    def needs_update(datablock: object, data:dict)-> bool:
        if datablock.is_dirty:
            datablock.save()

        # This used to return True unconditionally, which made every depsgraph
        # update re-commit and re-push every image in the file. Compare the
        # (cheap) translation instead; the node data carries an extra uuid key.
        current = BlImage.dump(datablock)
        return any(data.get(key) != value for key, value in current.items())


_type = bpy.types.Image
_class = BlImage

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

import logging

import bpy
from bpy.app.handlers import persistent
from replication import porcelain
from replication.constants import (COMMITED, RP_COMMON, STATE_ACTIVE,
                                   STATE_SYNCING, UP)
from replication.exception import ContextError, NonAuthorizedOperationError
from replication.interface import session

from . import shared_data, utils
from .logs import TRACE, trace

def sanitize_deps_graph(remove_nodes: bool = False):
    """ Cleanup the replication graph
    """
    if session and session.state == STATE_ACTIVE:
        start = utils.current_milli_time()
        rm_cpt = 0
        for node in list(session.repository.graph.values()):
            try:
                instance = session.repository.rdp.resolve(node.data)
            except Exception as e:
                logging.debug(f"Sanitize: could not resolve {node.uuid}: {e}")
                instance = None
            node.instance = instance
            if node.state == UP and not instance:
                if remove_nodes:
                    try:
                        porcelain.rm(session.repository,
                                     node.uuid,
                                     remove_dependencies=False)
                        logging.info(f"Removing {node.uuid}")
                        rm_cpt += 1
                    except NonAuthorizedOperationError:
                        continue
                    except Exception as e:
                        logging.debug(f"Sanitize: could not remove {node.uuid}: {e}")
                        continue
        logging.info(f"Sanitize took { utils.current_milli_time()-start} ms, removed {rm_cpt} nodes")


def auto_cleanup_annotations(reason):
    """Run the annotation cleanup when the preference allows it.

    Called after a file loads and before a session starts. It is deliberately
    conservative (empty and unbound, or exact duplicate content) and never
    raises: a cleanup failure must not prevent a file from opening or a
    session from starting.
    """
    if not hasattr(bpy.types, 'Annotation'):
        return None

    prefs = utils.get_preferences()
    if not prefs or not getattr(prefs, 'auto_cleanup_annotations', True):
        return None
    if session and session.state in [STATE_ACTIVE, STATE_SYNCING]:
        logging.debug("Auto cleanup skipped: a session is active")
        return None

    from .bl_types.bl_annotation import cleanup_annotations, log_cleanup

    try:
        stats = cleanup_annotations()
        log_cleanup(stats, reason)
        return stats
    except Exception:
        logging.exception(f"Auto cleanup failed ({reason})")
        return None


def repair_external_assets(reason):
    """Rebind image paths that no longer exist without raising."""
    try:
        from .bl_types.bl_image import repair_image_paths
        repair_image_paths()
    except Exception:
        logging.exception(f"Image path repair failed ({reason})")


@persistent
def load_post_handler(dummy):
    """Schedule the annotation cleanup after the file has finished loading.

    Mutating datablocks from load_post itself is fragile; a one-shot timer runs
    once Blender is idle again.
    """
    if session and session.state in [STATE_ACTIVE, STATE_SYNCING]:
        return
    if not hasattr(bpy.types, 'Annotation'):
        return
    if not bpy.app.timers.is_registered(_deferred_annotation_cleanup):
        bpy.app.timers.register(
            _deferred_annotation_cleanup, first_interval=0.5, persistent=True)


def _deferred_annotation_cleanup():
    repair_external_assets("file load")
    auto_cleanup_annotations("file load")
    return None



def update_external_dependencies():
    """Force external dependencies(files such as images) evaluation 
    """
    external_types = ['WindowsPath', 'PosixPath', 'Image']
    nodes_ids = [
        n.uuid for n in session.repository.graph.values()
        if n.data and n.data.get('type_id') in external_types
    ]
    for node_id in nodes_ids:
        node = session.repository.graph.get(node_id)
        if node and node.owner in [session.repository.username, RP_COMMON]:
            porcelain.commit(session.repository, node_id)
            # push() is a no-op unless the commit produced a new version;
            # checking the state here keeps an unchanged image from walking its
            # dependency tree on every depsgraph tick.
            if node.state == COMMITED:
                porcelain.push(session.repository, 'origin', node_id)


@persistent
def on_scene_update(scene):
    """Forward blender depsgraph update to replication
    """
    if session and session.state == STATE_ACTIVE:
        blender_depsgraph = bpy.context.view_layer.depsgraph
        dependency_updates = [u for u in blender_depsgraph.updates]
        incoming_updates = shared_data.session.applied_updates

        distant_update = [getattr(u.id, 'uuid', None) for u in dependency_updates if getattr(u.id, 'uuid', None) in incoming_updates]
        if distant_update:
            for u in distant_update:
                shared_data.session.applied_updates.remove(u)
            logging.debug(f"Ignoring distant update of {dependency_updates[0].id.name}")
            return

        # NOTE: maybe we don't need to check each update but only the first
        for update in reversed(dependency_updates):
            update_uuid = getattr(update.id.original, 'uuid', None)
            if update_uuid:
                node = session.repository.graph.get(update_uuid)
                check_common = session.repository.rdp.get_implementation(update.id).bl_check_common

                if node and (node.owner in (session.repository.username, RP_COMMON)
                             or check_common):
                    logging.debug(f"Evaluate {update.id.name}")
                    if logging.getLogger().isEnabledFor(TRACE):
                        trace(f"depsgraph {type(update.id).__name__} "
                              f"{update.id.name} uuid={update_uuid[:8]} "
                              f"owner={node.owner} state={node.state}")
                    if node.state == UP:
                        try:
                            porcelain.commit(session.repository, node.uuid)
                            porcelain.push(session.repository,
                                           'origin', node.uuid)
                        except ReferenceError:
                            logging.debug(f"Reference error {node.uuid}")
                        except ContextError as e:
                            logging.debug(e)
                        except Exception as e:
                            logging.error(e)
                else:
                    continue
            elif isinstance(update.id, bpy.types.Scene):
                scene = bpy.data.scenes.get(update.id.name)
                scn_uuid = porcelain.add(session.repository, scene)
                porcelain.commit(session.repository, scn_uuid)
                porcelain.push(session.repository, 'origin', scn_uuid)

        # Purging "orphan" nodes on every scene/collection update used to run
        # here. A collection's dependency list is momentarily incomplete while
        # objects are being linked, so the purge removed live nodes (including
        # stand-alone annotations, which have no dependencies at all), and the
        # datablock was registered again under a fresh uuid on the next edit.
        # That is what produced duplicate objects and vanishing annotations in
        # the long-session stress test. Orphans are still cleaned by
        # sanitize_deps_graph on undo/redo; a live session no longer does it.

        update_external_dependencies()


@persistent
def resolve_deps_graph(dummy):
    """Resolve deps graph

    Temporary solution to resolve each node pointers after a Undo.
    A future solution should be to avoid storing dataclock reference...

    """
    if session and session.state == STATE_ACTIVE:
        sanitize_deps_graph(remove_nodes=True)


@persistent
def load_pre_handler(dummy):
    if session and session.state in [STATE_ACTIVE, STATE_SYNCING]:
        bpy.ops.wm.session_quit()


@persistent
def update_client_frame(scene):
    if session and session.state == STATE_ACTIVE:
        porcelain.update_user_metadata(session.repository, {
            'frame_current': scene.frame_current
        })


def register():
    bpy.app.handlers.undo_post.append(resolve_deps_graph)
    bpy.app.handlers.redo_post.append(resolve_deps_graph)

    bpy.app.handlers.load_pre.append(load_pre_handler)
    bpy.app.handlers.load_post.append(load_post_handler)
    bpy.app.handlers.frame_change_pre.append(update_client_frame)


def unregister():
    bpy.app.handlers.undo_post.remove(resolve_deps_graph)
    bpy.app.handlers.redo_post.remove(resolve_deps_graph)

    bpy.app.handlers.load_pre.remove(load_pre_handler)
    bpy.app.handlers.load_post.remove(load_post_handler)
    bpy.app.handlers.frame_change_pre.remove(update_client_frame)

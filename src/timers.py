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
import time
import traceback
import bpy
from replication.constants import (FETCHED, RP_COMMON, STATE_ACTIVE,
                                   STATE_LOBBY)
from replication.exception import NonAuthorizedOperationError
from replication.interface import session
from replication import porcelain

from . import utils
from .logs import TRACE, trace
from .presence import (UserFrustumWidget, UserNameWidget, UserModeWidget, UserSelectionWidget,
                       generate_user_camera, get_view_matrix, refresh_3d_view,
                       refresh_sidebar_view, presence_viewer)

from . import shared_data


# Registered timers
timers_registry = dict()


def is_annotating(context: bpy.types.Context):
    """ Check if the annotate mode is enabled

        Returns False instead of raising when no 3D view exists (background
        runs, non-3D editors), because callers use it as a plain predicate.
    """
    try:
        active_tool = context.workspace.tools.from_space_view3d_mode('OBJECT', create=False)
    except (RuntimeError, AttributeError):
        return False
    return bool(active_tool and active_tool.idname == 'builtin.annotate')


class Timer(object):
    """Timer binder interface for blender

    Run a bpy.app.Timer in the background looping at the given rate
    """

    def __init__(self, timeout=10, id=None):
        self._timeout = timeout
        self._errors = 0
        self.is_running = False
        self.id = id if id else self.__class__.__name__

    def register(self):
        """Register the timer into the blender timer system
        """

        if not self.is_running:
            timers_registry[self.id] = self
            bpy.app.timers.register(self.main)
            self.is_running = True
            logging.debug(f"Register {self.__class__.__name__}")
        else:
            logging.debug(
                f"Timer {self.__class__.__name__} already registered")

    def main(self):
        try:
            self.execute()
        except Exception as e:
            self._errors += 1
            logging.exception(
                f"Timer {self.id} failed "
                f"({self._errors}/{self.max_consecutive_errors}): {e}")
            if self._errors >= self.max_consecutive_errors:
                self.unregister()
                if session:
                    session.disconnect(
                        reason=f"Error during timer {self.id} execution")
            elif self.is_running:
                return self._timeout
        else:
            self._errors = 0
            if self.is_running:
                return self._timeout

    def execute(self):
        """Main timer loop
        """
        raise NotImplementedError

    def unregister(self):
        """Unnegister the timer of the blender timer system
        """
        if bpy.app.timers.is_registered(self.main):
            logging.info(f"Unregistering {self.id}")
            bpy.app.timers.unregister(self.main)

        timers_registry.pop(self.id, None)
        self.is_running = False


class SessionBackupTimer(Timer):
    def __init__(self, timeout=10, filepath=None):
        self._filepath = filepath
        super().__init__(timeout)

    def execute(self):
        session.repository.dumps(self._filepath)


class SessionListenTimer(Timer):
    def execute(self):
        session.listen()


class ApplyTimer(Timer):
    def __init__(self, timeout=10):
        # uuids whose traceback was already dumped, so a stuck node does not
        # flood the log once per tick
        self._reported = set()
        super().__init__(timeout)
        self.id = self.__class__.__name__

    def execute(self):
        if session and session.state == STATE_ACTIVE:
            for node in session.repository.graph.keys():
                node_ref = session.repository.graph.get(node)

                if node_ref.state == FETCHED:
                    try:
                        shared_data.session.applied_updates.append(node)
                        porcelain.apply(session.repository, node)
                    except Exception:
                        uuid = node_ref.uuid
                        if uuid in self._reported:
                            logging.debug(f"Fail to apply {uuid} (already reported)")
                        else:
                            self._reported.add(uuid)
                            node_data = getattr(node_ref, 'data', {}) or {}
                            logging.error(
                                f"Fail to apply {uuid} "
                                f"type={node_data.get('type_id', '?')} "
                                f"name={node_data.get('name', '?')}\n"
                                f"{traceback.format_exc()}"
                            )
                    else:
                        impl = session.repository.rdp.get_implementation(node_ref.instance)
                        if impl.bl_reload_parent:
                            for parent in session.repository.graph.get_parents(node):
                                logging.debug("Refresh parent {node}")
                                porcelain.apply(
                                    session.repository,
                                    parent.uuid,
                                    force=True
                                )
                        if hasattr(impl, 'bl_reload_child') and impl.bl_reload_child:
                            for dep in node_ref.dependencies:
                                porcelain.apply(session.repository,
                                                dep,
                                                force=True)


class AnnotationUpdates(Timer):
    """Replicate viewport annotations, pushing once the stroke is finished.

    Blender 5.0 removed Scene.grease_pencil: annotations are now stand-alone
    datablocks in bpy.data.annotations with no scene back-reference, so they
    are found by scanning that collection instead of following a scene pointer.

    Committing on every tick would flood the wire (a single stroke can carry
    hundreds of points), so a commit only happens once the structure stopped
    changing for a full tick, which is when the user lifted the pen.
    """

    def __init__(self, timeout=0.4):
        self._signatures = {}
        self._committed = {}
        self._stroke_keys = {}
        self._blocked = set()
        self._settings = utils.get_preferences()

        super().__init__(timeout)

    def _annotation_signature(self, datablock):
        # Imported lazily: bl_types pulls this module in for is_annotating().
        from .bl_types.bl_annotation import annotation_signature
        return annotation_signature(datablock)

    def _ensure_node(self, datablock):
        """Make sure the annotation is tracked, returning its node uuid."""
        from .bl_types.bl_annotation import ensure_annotation_node

        try:
            node = ensure_annotation_node(session.repository, datablock)
        except Exception as e:
            logging.warning(f"Could not track annotation {datablock.name}: {e}")
            return None

        return node.uuid if node else None

    def _keep_own_layer_active(self, datablock):
        """Put the user's own layer back in charge of new strokes."""
        if not getattr(self._settings, 'own_annotation_layer', True):
            return
        username = self._settings.username
        if not username:
            return
        from .bl_types.bl_annotation import annotation_scenes, ensure_own_layer
        # Only the annotations the viewport can draw on: giving an unused
        # datablock a layer per peer would just replicate empty layers.
        if not annotation_scenes(datablock):
            return
        try:
            ensure_own_layer(datablock, username)
        except Exception as e:
            logging.warning(
                f"Could not select the annotation layer of {username} on "
                f"{datablock.name}: {e}")

    def prune(self):
        """Drop cached state for annotations that no longer exist."""
        from .bl_types.bl_annotation import (annotation_uuid,
                                             forget_remote_snapshot)

        alive = set()
        names = set()
        repository = session.repository if session else None
        for datablock in bpy.data.annotations:
            names.add(datablock.name)
            uuid = getattr(datablock, 'uuid', None)
            if uuid:
                alive.add(uuid)
            alive.add(annotation_uuid(datablock.name))
            if repository is not None:
                node = repository.get_node_by_datablock(datablock)
                if node is not None:
                    alive.add(node.uuid)

        for cache in (self._signatures, self._committed, self._stroke_keys):
            for key in list(cache):
                if key not in alive:
                    del cache[key]

        # The "strokes the other peer had" snapshot dies with its annotation.
        from .bl_types import bl_annotation
        for name in list(bl_annotation._remote_stroke_keys):
            if name not in names:
                forget_remote_snapshot(name)
        return len(alive)

    def execute(self):
        if not (session and session.state == STATE_ACTIVE):
            return

        if not hasattr(bpy.types, 'Annotation'):
            return

        from .bl_types.bl_annotation import (
            add_tombstones, annotation_point_count, annotation_stroke_count,
            annotation_stroke_keys, annotation_uuid)

        alive = set()

        for datablock in bpy.data.annotations:
            self._keep_own_layer_active(datablock)

            uuid = self._ensure_node(datablock)
            if not uuid:
                continue
            alive.add(uuid)

            node = session.repository.graph.get(uuid)
            if node is None:
                continue

            # Strokes missing since the previous tick were erased locally.
            # Recorded right away, not at commit time: a commit from another
            # peer can arrive while the signature is still settling, and it
            # would merge the erased stroke straight back before it was ever
            # known to be deleted.
            current_keys = annotation_stroke_keys(datablock)
            previous_keys = self._stroke_keys.get(uuid)
            if previous_keys is not None:
                add_tombstones(datablock.name, previous_keys - current_keys)
            self._stroke_keys[uuid] = current_keys

            signature = self._annotation_signature(datablock)
            previous = self._signatures.get(uuid)
            self._signatures[uuid] = signature
            if logging.getLogger().isEnabledFor(TRACE):
                trace(f"tick {datablock.name} uuid={uuid[:8]} "
                      f"owner={node.owner} sig={signature[:8]} "
                      f"prev={str(previous)[:8]} "
                      f"committed={str(self._committed.get(uuid))[:8]}")

            # Still drawing: the content moved since the last tick.
            if previous != signature:
                if logging.getLogger().isEnabledFor(TRACE):
                    trace(f"annotation {datablock.name} changed "
                          f"{str(previous)[:8]} -> {signature[:8]}")
                continue

            if self._committed.get(uuid) == signature:
                continue

            # Rights are only taken while there is something to send, so the
            # other peer can draw on the same annotation between strokes.
            if node.owner == RP_COMMON:
                try:
                    porcelain.lock(
                        session.repository,
                        [uuid],
                        ignore_warnings=True,
                        affect_dependencies=False
                    )
                except NonAuthorizedOperationError as e:
                    logging.debug(f"Annotation locked elsewhere: {e}")
                    continue

            if node.owner != self._settings.username:
                if node.owner not in (None, RP_COMMON) and uuid not in self._blocked:
                    logging.debug(
                        f"Annotation {datablock.name} is owned by {node.owner}; "
                        f"local changes wait for the lock")
                    self._blocked.add(uuid)
                continue
            self._blocked.discard(uuid)

            # The tombstones were recorded above; the dump carries them, so the
            # peer applies the deletion even for a stroke it drew itself.
            started = time.perf_counter()
            try:
                porcelain.commit(session.repository, uuid)
                porcelain.push(session.repository, 'origin', uuid)
            except Exception as e:
                logging.warning(
                    f"Could not push annotation {datablock.name}: {e}")
                continue

            self._committed[uuid] = signature
            elapsed = (time.perf_counter() - started) * 1000.0
            logging.debug(
                f"Pushed annotation {datablock.name} "
                f"strokes={annotation_stroke_count(datablock)} "
                f"points={annotation_point_count(datablock)} "
                f"in {elapsed:.1f}ms")

            porcelain.unlock(
                session.repository,
                [uuid],
                ignore_warnings=True,
                affect_dependencies=False
            )

        # An annotation deleted locally must not keep a cache entry forever.
        for cache in (self._signatures, self._committed, self._stroke_keys):
            for key in list(cache):
                if key not in alive:
                    del cache[key]


class DynamicRightSelectTimer(Timer):
    def __init__(self, timeout=.1):
        super().__init__(timeout)
        self._last_selection = set()
        self._user = None

    def execute(self):
        settings = utils.get_preferences()

        if session and session.state == STATE_ACTIVE:
            # Find user
            if self._user is None:
                self._user = session.online_users.get(settings.username)

            if self._user:
                view_layer = bpy.context.view_layer
                if view_layer is None:
                    return
                current_selection = set(utils.get_selected_objects(
                    bpy.context.scene,
                    view_layer
                ))
                if current_selection != self._last_selection:
                    to_lock = list(current_selection.difference(self._last_selection))
                    to_release = list(self._last_selection.difference(current_selection))
                    instances_to_lock = list()

                    for node_id in list(to_lock):
                        node = session.repository.graph.get(node_id)
                        if node and hasattr(node,'data'):
                            instance_mode = node.data.get('instance_type')
                            if instance_mode and instance_mode == 'COLLECTION':
                                to_lock.remove(node_id)
                                instances_to_lock.append(node_id)
                    if instances_to_lock:
                        try:
                            porcelain.lock(
                                session.repository,
                                instances_to_lock,
                                ignore_warnings=True,
                                affect_dependencies=False,
                            )
                        except NonAuthorizedOperationError as e:
                            logging.warning(e)

                    if to_release:
                        try:
                            porcelain.unlock(
                                session.repository,
                                to_release,
                                ignore_warnings=True,
                                affect_dependencies=True,
                            )
                        except NonAuthorizedOperationError as e:
                            logging.warning(e)
                    if to_lock:
                        try:
                            porcelain.lock(
                                session.repository,
                                to_lock,
                                ignore_warnings=True,
                                affect_dependencies=True,
                            )
                        except NonAuthorizedOperationError as e:
                            logging.warning(e)

                    self._last_selection = current_selection

                    user_metadata = {
                        # The presence widgets index this list, and a set does
                        # not survive the metadata round trip.
                        'selected_objects': list(current_selection)
                    }

                    porcelain.update_user_metadata(session.repository, user_metadata)
                    logging.debug("Update selection")

                    # Fix deselection until right managment refactoring (with Roles concepts)
                    if len(current_selection) == 0:
                        owned_keys = [
                            k
                            for k, v in session.repository.graph.items()
                            if v.owner == settings.username
                        ]
                        if owned_keys:
                            try:
                                porcelain.unlock(
                                    session.repository,
                                    owned_keys,
                                    ignore_warnings=True,
                                    affect_dependencies=True,
                                )
                            except NonAuthorizedOperationError as e:
                                logging.warning(e)

            # Objects selectability
            for obj in bpy.data.objects:
                object_uuid = getattr(obj, 'uuid', None)
                if object_uuid:
                    is_selectable = not session.repository.is_node_readonly(object_uuid)
                    if obj.hide_select != is_selectable:
                        obj.hide_select = is_selectable
                        shared_data.session.applied_updates.append(object_uuid)


class ClientUpdate(Timer):
    def __init__(self, timeout=.1):
        super().__init__(timeout)
        self.handle_quit = False
        self.users_metadata = {}

    def execute(self):
        settings = utils.get_preferences()

        if session and presence_viewer:
            if session.state in [STATE_ACTIVE, STATE_LOBBY]:
                local_user = session.online_users.get(
                    settings.username)

                if not local_user:
                    return
                else:
                    for username, user_data in session.online_users.items():
                        if username != settings.username:
                            cached_user_data = self.users_metadata.get(
                                username)
                            new_user_data = session.online_users[username]['metadata']

                            if cached_user_data is None:
                                self.users_metadata[username] = user_data['metadata']
                            elif 'view_matrix' in cached_user_data and 'view_matrix' in new_user_data and cached_user_data['view_matrix'] != new_user_data['view_matrix']:
                                refresh_3d_view()
                                self.users_metadata[username] = user_data['metadata']
                                break
                            else:
                                self.users_metadata[username] = user_data['metadata']

                local_user_metadata = local_user.get('metadata')
                scene_current = bpy.context.scene.name
                local_user = session.online_users.get(settings.username)
                current_view_corners = generate_user_camera()

                # Drop cached metadata of users that left; a long session would
                # otherwise keep every peer that ever joined.
                for username in list(self.users_metadata):
                    if username not in session.online_users:
                        del self.users_metadata[username]

                # Init client metadata
                if not local_user_metadata or 'color' not in local_user_metadata.keys():
                    metadata = {
                        'view_corners': get_view_matrix(),
                        'view_matrix': get_view_matrix(),
                        'color': (settings.client_color.r,
                                  settings.client_color.g,
                                  settings.client_color.b,
                                  1),
                        'frame_current': bpy.context.scene.frame_current,
                        'scene_current': scene_current,
                        'mode_current': bpy.context.mode
                    }
                    porcelain.update_user_metadata(session.repository, metadata)

                # Update client representation
                # Update client current scene
                elif scene_current != local_user_metadata.get('scene_current'):
                    local_user_metadata['scene_current'] = scene_current
                    porcelain.update_user_metadata(session.repository, local_user_metadata)
                elif 'view_corners' in local_user_metadata and current_view_corners != local_user_metadata['view_corners']:
                    local_user_metadata['view_corners'] = current_view_corners
                    local_user_metadata['view_matrix'] = get_view_matrix(
                    )
                    porcelain.update_user_metadata(session.repository, local_user_metadata)
                elif bpy.context.mode != local_user_metadata.get('mode_current'):
                    local_user_metadata['mode_current'] = bpy.context.mode
                    porcelain.update_user_metadata(session.repository, local_user_metadata)


class SessionStatusUpdate(Timer):
    def __init__(self, timeout=1):
        super().__init__(timeout)

    def execute(self):
        refresh_sidebar_view()


class SessionUserSync(Timer):
    def __init__(self, timeout=1):
        super().__init__(timeout)
        self.settings = utils.get_preferences()
        self._known_users = None
        self._refresh_until = 0.0
        self._last_refresh = 0.0

    def _push_annotations_to_new_peer(self, new_users):
        """Send the current annotation content as a full node, not a delta.

        The server keeps the initial snapshot forever and only broadcasts later
        commits. A peer that joins (or rejoins) therefore starts from the notes
        as they were when the session was hosted, and the extras created in the
        meantime arrive only if they were first pushed as full nodes. Forcing a
        full push when someone new appears brings annotations up to date and
        refreshes the server copy for the next rejoin.
        """
        runtime = getattr(bpy.context.window_manager, "session", None)
        if runtime is None or not getattr(runtime, "is_host", False):
            return

        from .bl_types.bl_annotation import ensure_annotation_node

        def stroke_count_layers(layers):
            return sum(len(frame.get('strokes', []))
                       for layer in layers for frame in layer.get('frames', []))

        for annotation in bpy.data.annotations:
            try:
                node = ensure_annotation_node(session.repository, annotation)
                porcelain.commit(session.repository, node.uuid)
                local_strokes = sum(
                    len(frame.strokes)
                    for layer in annotation.layers for frame in layer.frames)
                node_strokes = stroke_count_layers(
                    (node.data or {}).get('layers', []))
                logging.info(
                    f"Pushing full annotation {annotation.name} "
                    f"local={local_strokes} node={node_strokes} "
                    f"instance={'same' if node.instance is annotation else 'other'} "
                    f"state={node.state}")
                porcelain.push(session.repository, 'origin', node.uuid, force=True)
                logging.info(
                    f"Pushed full annotation {annotation.name} for new peer(s) "
                    f"{sorted(new_users)}")
            except Exception as e:
                logging.warning(
                    f"Could not push annotation {annotation.name} to new peer: {e}")

    def execute(self):
        if session and presence_viewer:
            # sync online users
            session_users = session.online_users
            ui_users = bpy.context.window_manager.online_users

            current_users = set(session_users.keys())
            self._known_users = self._known_users or set(current_users)
            new_users = current_users - self._known_users - {self.settings.username}
            if new_users:
                self._refresh_until = time.time() + 30.0
                self._last_refresh = 0.0
            now = time.time()
            if now < self._refresh_until and now - self._last_refresh >= 5.0:
                self._push_annotations_to_new_peer(new_users or {"refresh"})
                self._last_refresh = now
            self._known_users = current_users

            for index, user in enumerate(ui_users):
                if user.username not in session_users.keys() and \
                        user.username != self.settings.username:
                    presence_viewer.remove_widget(f"{user.username}_cam")
                    presence_viewer.remove_widget(f"{user.username}_select")
                    presence_viewer.remove_widget(f"{user.username}_name")
                    presence_viewer.remove_widget(f"{user.username}_mode")
                    ui_users.remove(index)
                    break

            for user in session_users:
                if user not in ui_users:
                    new_key = ui_users.add()
                    new_key.name = user
                    new_key.username = user
                    if user != self.settings.username:
                        presence_viewer.add_widget(
                            f"{user}_cam", UserFrustumWidget(user))
                        presence_viewer.add_widget(
                            f"{user}_select", UserSelectionWidget(user))
                        presence_viewer.add_widget(
                            f"{user}_name", UserNameWidget(user))
                        presence_viewer.add_widget(
                            f"{user}_mode", UserModeWidget(user))


class SessionMaintenanceTimer(Timer):
    """Periodic housekeeping and health trace for long sessions.

    Two things grow without bound in a session that runs for hours: the
    per-annotation caches and the set of nodes waiting to be applied. The
    caches are pruned here, and a node that stays FETCHED for too long is
    reported instead of being silently stuck.
    """

    def __init__(self, timeout=30):
        super().__init__(timeout)
        self._pending_since = {}
        self._last_report = 0.0
        self._last_prune = 0.0

    def execute(self):
        if not (session and session.state == STATE_ACTIVE):
            return

        now = time.time()
        repo = session.repository

        if now - self._last_prune >= 30:
            self._last_prune = now
            annotation_timer = timers_registry.get('AnnotationUpdates')
            if annotation_timer and hasattr(annotation_timer, 'prune'):
                annotation_timer.prune()

        fetched = set()
        states = {}
        for node in repo.graph.values():
            states[node.state] = states.get(node.state, 0) + 1
            if node.state == FETCHED:
                fetched.add(node.uuid)
                self._pending_since.setdefault(node.uuid, now)

        for node_id in list(self._pending_since):
            if node_id not in fetched:
                del self._pending_since[node_id]

        stalled = [
            node_id for node_id, since in self._pending_since.items()
            if now - since > 30
        ]
        if stalled:
            logging.warning(
                f"Session health: {len(stalled)} node(s) stuck in FETCHED for "
                f"more than 30s: {[u[:8] for u in stalled[:8]]}")

        if now - self._last_report >= 55:
            self._last_report = now
            logging.debug(
                f"Session health: nodes={len(repo.graph.store)} "
                f"states={states} annotations={len(bpy.data.annotations)} "
                f"pending={len(fetched)} "
                f"applied={len(shared_data.session.applied_updates)} "
                f"timers={sorted(timers_registry)}")

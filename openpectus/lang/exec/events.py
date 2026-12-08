""" Event subsystem that defines life-time events during method execution. """
# pyright: reportImportCycles=false
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import logging
import sys
from typing import Iterable, Literal
import time



logger = logging.getLogger(__name__)


class RunStateChange(StrEnum):
    PAUSE = "Pause"
    UNPAUSE = "Unpause"


ScopeType = Literal["Program", "Watch", "Alarm", "Block"]


class EventListener:
    """ Defines the listener interface and base class for engine life-time events. """
    def __init__(self) -> None:
        super(EventListener, self).__init__()

        self.run_id: str | None = None

    def __str__(self) -> str:
        return f'{self.__class__.__name__}(run_id="{self.run_id}")'

    def on_engine_configured(self):
        """ Invoked once on engine startup, after configuration and after
        the connection to hardware has been established. """

    def _on_before_start(self, run_id: str):
        """ Is run by emitter to avoid having all subclasses call super().on_start(). """
        # An alternative approach would be to force subclasses to call super().on_start() using a meta class.
        # This is not supported by pyright though, so it would be a custom check at runtime, e.g.
        # https://stackoverflow.com/questions/67661091/how-can-i-make-it-a-requirement-to-call-super-from-within-an-abstract-method-o
        # or
        # https://stackoverflow.com/questions/66581157/how-to-enforce-mandatory-parent-method-call-when-calling-child-method
        self.run_id = run_id

    def on_start(self, run_id: str):
        """ Is invoked by the Start command when method is started. """
        pass

    def on_crash_resume(self, run_id: str):
        """ Is invoked when a method is resumed after a crash. """
        pass

    def on_block_start(self, block_info: BlockInfo):
        """ Invoked just after a new block is started, before on_tick,
            in the same engine tick.
        """
        pass

    def on_block_end(self, block_info: BlockInfo, new_block_info: BlockInfo | None):
        """ Invoked just after a block is completed, before on_tick, in the same engine tick. If the new block
        is the root/program scope, the name is the empty string. """
        pass

    def on_scope_start(self, scope_info: ScopeInfo):
        """ Invoked when a new scope (Program, Watch, Alarm or Block) starts """
        pass

    def on_scope_activate(self, scope_info: ScopeInfo):
        """ Invoked when a started scope (Program, Watch, Alarm or Block) is activated """
        pass

    def on_scope_end(self, scope_info: ScopeInfo):
        """ Invoked when a started scope (Program, Watch, Alarm or Block) ends """
        pass

    def on_notify_command(self, argument: str):
        """ Invoked when a Notify command is started """
        pass

    def on_tick(self, tick_time: float, increment_time: float):
        """ Is invoked on each tick.

        Intended for NA (calculated/derived) tags to calculate the
        value for the tick and apply it to the value property. """
        pass

    def on_runstate_change(self, state_change: RunStateChange):
        """ Is invoked when run state changes, eg. on Pause or Unpause """
        pass

    def on_method_end(self):
        """ Is invoked when interpretation of the last method line is complete. Note: This does
        not necessarily mean that interpretation ends:
        - Any alarms still have their condition evaluated and may execute
        - The method may be modified by the user and the new lines will start executing
        """
        pass

    def on_stop(self):
        """ Is invoked by the Stop command when method is stopped. """
        self.run_id = None

    def on_engine_shutdown(self):
        """ Invoked once when engine shuts down"""
        self.run_id = None

    def on_method_error(self, exception: Exception):
        """ Invoked by engine when an error state is encountered which is severe enough to cause pause """
        pass

    def on_method_edited(self, live_edit: bool):
        """ Invoked by engine when the method has been edited """
        pass

    def on_connection_status_change(self, status: Literal["Disconnected", "Connected"]):
        """ Invoked by system tag Connection Status on value change """
        pass


class PerformanceTimer(EventListener):
    """ Monitors execution time of event handlers and warns if they're slow. """

    def __init__(self, listener: EventListener):
        from openpectus.lang.exec.tags import Tag  # Avoid circular import by importing here.
        self._t0: float = 0.0
        self._warned = False
        self._listener = listener
        self._is_tag = isinstance(listener, Tag)
        self._event_name: str = ""

    def __enter__(self):
        # hack to get name of the calling method which is the event handler
        frame = sys._getframe().f_back
        if frame is not None:
            self._event_name = frame.f_code.co_name
        else:
            self._event_name = "(unknown)"
        self._t0 = time.perf_counter()

    def __exit__(self, exc_type, exc_value, traceback):
        t1 = time.perf_counter()
        dt = t1 - self._t0
        if self._is_tag and not self._warned and dt > 0.01:
            logger.warning(f"{self._listener} event handler '{self._event_name}' " +
                           f"is slow. Execution time: {dt:0.1f} s. This warning is only issued once.")
            self._warned = True
        self._event_name = ""

    def on_engine_configured(self):
        with self:
            self._listener.on_engine_configured()

    def _on_before_start(self, run_id: str):
        self.run_id = run_id
        with self:
            self._listener._on_before_start(run_id)

    def on_start(self, run_id: str):
        with self:
            self._listener.on_start(run_id)

    def on_crash_resume(self, run_id: str):
        with self:
            self._listener.on_crash_resume(run_id)

    def on_block_start(self, block_info: BlockInfo):
        with self:
            self._listener.on_block_start(block_info)

    def on_block_end(self, block_info: BlockInfo, new_block_info: BlockInfo | None):
        with self:
            self._listener.on_block_end(block_info, new_block_info)

    def on_scope_start(self, scope_info: ScopeInfo):
        with self:
            self._listener.on_scope_start(scope_info)

    def on_scope_activate(self, scope_info: ScopeInfo):
        with self:
            self._listener.on_scope_activate(scope_info)

    def on_scope_end(self, scope_info: ScopeInfo):
        with self:
            self._listener.on_scope_end(scope_info)

    def on_notify_command(self, argument: str):
        with self:
            self._listener.on_notify_command(argument)

    def on_tick(self, tick_time: float, increment_time: float):
        with self:
            self._listener.on_tick(tick_time, increment_time)

    def on_runstate_change(self, state_change: RunStateChange):
        with self:
            self._listener.on_runstate_change(state_change)

    def on_method_end(self):
        with self:
            self._listener.on_method_end()

    def on_stop(self):
        with self:
            self._listener.on_stop()
        self.run_id = None

    def on_engine_shutdown(self):
        with self:
            self._listener.on_engine_shutdown()
        self.run_id = None

    def on_method_error(self, exception: Exception):
        with self:
            self._listener.on_method_error(exception)

    def on_connection_status_change(self, status: Literal["Disconnected", "Connected"]):
        with self:
            self._listener.on_connection_status_change(status)

    def on_method_edited(self, live_edit):
        with self:
            self._listener.on_method_edited(live_edit)

    def __str__(self) -> str:
        return f"PerformanceTimer(listener: {self._listener}, warned: {self._warned}, is_tag: {self._is_tag}"


class EventEmitter:
    """ Emitter of EventListener events.

    Enables emitting execution events to a collection of listeners.
    """
    def __init__(self, listeners: Iterable[EventListener]) -> None:
        self._use_perf_timers = True
        self._listeners: list[EventListener] = []
        for listener in listeners:
            self.add_listener(listener)

    def __str__(self) -> str:
        listeners = [str(listener) for listener in self._listeners]
        return f'{self.__class__.__name__}(_listeners={listeners})'

    def add_listener(self, listener: EventListener):
        if self._use_perf_timers:
            self._listeners.append(PerformanceTimer(listener))
        else:
            self._listeners.append(listener)

    def remove_listener(self, listener: EventListener):
        to_remove: EventListener | None = None
        for _l in self._listeners:
            if isinstance(_l, PerformanceTimer):
                if _l._listener is listener:
                    to_remove = _l
            else:
                if _l is listener:
                    to_remove = _l
        if to_remove is not None:
            self._listeners.remove(to_remove)

    def emit_on_engine_configured(self):
        for listener in self._listeners:
            try:
                listener.on_engine_configured()
            except Exception:
                logger.error(f"on_engine_configured failed for listener '{listener}'", exc_info=True)

    def emit_on_start(self, run_id: str):
        for listener in self._listeners:
            try:
                listener._on_before_start(run_id)
            except Exception:
                logger.error(f"on_before_start failed for listener '{listener}'", exc_info=True)
        for listener in self._listeners:
            try:
                listener.on_start(run_id)
            except Exception:
                logger.error(f"on_engine_start failed for listener '{listener}'", exc_info=True)

    def emit_on_crash_resume(self, run_id: str):
        logger.debug("emit_on_crash_resume")
        for listener in self._listeners:
            try:
                listener._on_before_start(run_id)
            except Exception:
                logger.error(f"on_before_start failed for listener '{listener}'", exc_info=True)
        for listener in self._listeners:
            try:
                listener.on_crash_resume(run_id)
            except Exception:
                logger.error(f"on_crash_resume failed for listener '{listener}'", exc_info=True)

    def emit_on_tick(self, tick_time: float, increment_time: float):
        for listener in self._listeners:
            try:
                listener.on_tick(tick_time, increment_time)
            except Exception:
                logger.error(f"on_tick failed for listener '{listener}'", exc_info=True)

    def emit_on_block_start(self, block_name: str, tick: int):
        for listener in self._listeners:
            try:
                listener.on_block_start(BlockInfo(block_name, tick))
            except Exception:
                logger.error(f"on_block_start failed for listener '{listener}'", exc_info=True)

    def emit_on_block_end(self, block_name: str, new_block_name: str, tick: int):
        for listener in self._listeners:
            try:
                listener.on_block_end(BlockInfo(block_name, tick), BlockInfo(new_block_name, tick))
            except Exception:
                logger.error(f"on_block_end failed for listener '{listener}'", exc_info=True)

    def emit_on_scope_start(self, node_id: str, scope_type: ScopeType, argument: str):
        for listener in self._listeners:
            try:
                listener.on_scope_start(ScopeInfo(node_id, argument, scope_type))
            except Exception:
                logger.error(f"on_scope_start failed for listener '{listener}'", exc_info=True)

    def emit_on_scope_activate(self, node_id: str, scope_type: ScopeType, argument: str):
        for listener in self._listeners:
            try:
                listener.on_scope_activate(ScopeInfo(node_id, argument, scope_type))
            except Exception:
                logger.error(f"on_scope_activate failed for listener '{listener}'", exc_info=True)

    def emit_on_scope_end(self, node_id: str, scope_type: ScopeType, argument: str):
        for listener in self._listeners:
            try:
                listener.on_scope_end(ScopeInfo(node_id, argument, scope_type))
            except Exception:
                logger.error(f"on_scope_end failed for listener '{listener}'", exc_info=True)

    def emit_on_notify_command(self, argument: str):
        for listener in self._listeners:
            try:
                listener.on_notify_command(argument)
            except Exception:
                logger.error(f"on_notify failed for listener '{listener}'", exc_info=True)

    def emit_on_runstate_change(self, state_change: RunStateChange):
        for listener in self._listeners:
            try:
                listener.on_runstate_change(state_change)
            except Exception:
                logger.error(f"on_runstate_change failed for listener '{listener}'", exc_info=True)

    def emit_on_method_end(self):
        for listener in self._listeners:
            try:
                listener.on_method_end()
            except Exception:
                logger.error(f"on_method_end failed for listener '{listener}'", exc_info=True)

    def emit_on_stop(self):
        for listener in self._listeners:
            try:
                listener.on_stop()
            except Exception:
                logger.error(f"on_stop failed for listener '{listener}'", exc_info=True)

    def emit_on_engine_shutdown(self):
        for listener in self._listeners:
            try:
                listener.on_engine_shutdown()
            except Exception:
                logger.error(f"on_engine_shutdown failed for listener '{listener}'", exc_info=True)

    def emit_on_method_error(self, exception: Exception):
        for listener in self._listeners:
            try:
                listener.on_method_error(exception)
            except Exception:
                logger.error(f"on_method_error failed for listener '{listener}'", exc_info=True)

    def emit_on_connection_status_change(self, status: Literal["Disconnected", "Connected"]):
        for listener in self._listeners:
            try:
                listener.on_connection_status_change(status)
            except Exception:
                logger.error(f"on_connection_status_change failed for listener '{listener}'", exc_info=True)

    def emit_on_method_edited(self, live_edit: bool):
        for listener in self._listeners:
            try:
                listener.on_method_edited(live_edit)
            except Exception:
                logger.error(f"on_method_edited failed for listener '{listener}'", exc_info=True)

@dataclass(frozen=True)
class BlockInfo:
    name: str
    tick: int

    @property
    def key(self) -> str :
        """ Gets the block name as a unique name across a single excution. """
        return self.name + "_" + str(self.tick)

@dataclass(frozen=True)
class ScopeInfo:
    node_id: str
    argument: str
    scope_type: ScopeType

    @property
    def key(self) -> str:
        return self.node_id + "|" + self.scope_type


class ScopeCollection:
    """ Collection of ScopeInfo scopes. Manages the peculiarity that scopes may mutate slightly but still be 'identical'.

    The argument of a scope may change as the result of a method live-edit. An example is the correction of a mistyped unit
    in a Watch condition. When corrected, the Watch scope must remain the same for scope events to function properly.
    """
    def __init__(self):
        self._scopes: dict[str, ScopeInfo] = {}

    def __contains__(self, scope: ScopeInfo) -> bool:
        return scope.key in self._scopes.keys()

    def __len__(self):
        return len(self._scopes)

    @property
    def latest_node_id(self) -> str | None:
        if len(self._scopes) == 0:
            return None
        else:
            last_key = list(self._scopes.keys())[-1]
            return self._scopes[last_key].node_id

    def append(self, scope: ScopeInfo):
        existing = self._scopes.get(scope.key)
        if existing is not None:
            if existing == scope:
                raise ValueError(f"Identical scope already exists: {scope}")
            else:
                raise ValueError(f"Matching scope already exists: {scope}. {existing.argument=}, {scope.argument=}")
        else:
            self._scopes[scope.key] = scope
            self._latest_key = scope.key

    def remove(self, scope: ScopeInfo):
        if scope in self:
            del self._scopes[scope.key]
        else:
            raise ValueError(f"Scope {scope} was not found and could not be removed")

    def clear(self):
        self._scopes.clear()

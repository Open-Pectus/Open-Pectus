import datetime
import logging
import os
import socket
import time
from datetime import UTC
from logging.handlers import QueueHandler
from queue import Empty, SimpleQueue
import decimal

import openpectus.protocol.engine_messages as EM
import openpectus.protocol.models as Mdl
from openpectus.engine.archiver import ArchiverTag, logger as archiver_logger
from openpectus.engine.engine import Engine
from openpectus.engine.engine import frontend_logger as engine_logger
from openpectus.engine.internal_commands_impl import logger as internal_cmds_logger
from openpectus.lang.exec.runlog import RunLogItem
from openpectus.lang.exec.tags import SystemTagName, TagValue
from openpectus.lang.exec.uod import logger as uod_logger
from openpectus import __version__

logger = logging.getLogger(__name__)

frontend_logging_queue: SimpleQueue[logging.LogRecord] = SimpleQueue()
frontend_logging_handler = QueueHandler(frontend_logging_queue)
frontend_logging_handler.setLevel(logging.WARN)

# add frontend error logging for selected loggers (this gives import cycle warning - could we reverse this instead?)
uod_logger.addHandler(frontend_logging_handler)
engine_logger.addHandler(frontend_logging_handler)
archiver_logger.addHandler(frontend_logging_handler)
internal_cmds_logger.addHandler(frontend_logging_handler)


def to_model_tag(tag: TagValue) -> Mdl.TagValue:
    if tag.tick_time == 0.0:
        logger.warning(f"Tick time was 0 for tag {tag.name}")
        tag.tick_time = time.time()
    tag_value = tag.value
    if isinstance(tag_value, decimal.Decimal):
        tag_value = float(tag_value)
    return Mdl.TagValue(
        name=tag.name,
        tick_time=tag.tick_time,
        value=tag_value,
        value_formatted=tag.value_formatted,
        value_unit=tag.unit,
        direction=tag.direction,
        simulated=tag.simulated
    )


class EngineMessageBuilder():
    """ Collects data from engine and constructs engine messages """

    def __init__(self, engine: Engine, secret: str, ignore_version_error: bool) -> None:
        self.engine = engine
        self.secret = secret
        self.ignore_version_error = ignore_version_error
        self.version_override: str | None = None

    def __str__(self) -> str:
        return f'{self.__class__.__name__}(engine={self.engine})'

    def create_register_engine_msg(
            self,
            uod_name: str,
            uod_author_name: str,
            uod_author_email: str,
            uod_filename: str,
            location: str,
            reconnected: bool,
            run_id: str | None
            ) -> EM.RegisterEngineMsg:

        version = self.version_override or __version__

        return EM.RegisterEngineMsg(
            uod_name=uod_name,  # set automatically from context
            uod_author_name=uod_author_name,
            uod_author_email=uod_author_email,
            uod_filename=uod_filename,
            location=location,
            secret=self.secret,
            engine_version=version,
            computer_name=socket.gethostname(),
            ignore_version_error=self.ignore_version_error,
            reconnected=reconnected,
            run_id=run_id
        )

    def create_uod_info(self) -> EM.UodInfoMsg:

        uod_definition = self.engine.uod.create_lsp_definition()
        uod_definition.system_commands = self.engine.get_command_definitions()

        return EM.UodInfoMsg(
            readings=[reading.as_reading_info() for reading in self.engine.uod.readings],
            commands=[command.as_command_info() for command in self.engine.uod.command_descriptions.values()],
            uod_definition=uod_definition,
            plot_configuration=self.engine.uod.plot_configuration,
            hardware_str=str(self.engine.uod.hwl),
            required_roles=self.engine.uod.required_roles,
            data_log_interval_seconds=self.engine.uod.data_log_interval_seconds)

    def collect_tag_updates(self, snapshot=False) -> list[Mdl.TagValue]:
        if snapshot:
            self.engine.notify_all_tags()
        tags: dict[str, Mdl.TagValue] = {}  # using dict to de-duplicate
        try:
            while True:
                tag_org = self.engine.tag_updates.get_nowait()
                tag = tag_org.as_readonly()
                tags[tag.name] = to_model_tag(tag)
                self.engine.tag_updates.task_done()
        except Empty:
            pass
        return [tag for tag in tags.values()]

    def create_tag_updates_snapshot_msg(self, run_id: str | None) -> EM.TagsUpdatedMsg:
        tags = self.collect_tag_updates(snapshot=True)
        return EM.TagsUpdatedMsg(tags=tags, run_id=run_id)

    def create_tag_updates_msg(self, run_id: str | None) -> EM.TagsUpdatedMsg | None:
        tags = self.collect_tag_updates()
        # print("tags with updates", str([t.name for t in tags]))
        if len(tags) > 0:
            return EM.TagsUpdatedMsg(tags=tags, run_id=run_id)

    def create_run_started_msg(self, run_id: str, tick_time: float) -> EM.RunStartedMsg:
        return EM.RunStartedMsg(run_id=run_id, started_tick=tick_time)

    def create_run_stopped_msg(self, run_id: str) -> EM.RunStoppedMsg:
        runlog_msg = self.create_runlog_msg(run_id)
        state = self.engine.method_manager.get_method_state()
        archive = None
        archive_filename = None
        if self.engine._system_tags.has(SystemTagName.ARCHIVER):  # archiver is enabled
            archiver = self.engine._system_tags.get(SystemTagName.ARCHIVER)
            if isinstance(archiver, ArchiverTag) and archiver.last_run_file_path is not None:  # archiver has a data file
                archive = archiver.read_last_run_archive(run_id)
                archive_filename = os.path.basename(archiver.last_run_file_path)
        return EM.RunStoppedMsg(run_id=run_id, runlog=runlog_msg.runlog, method_state=state, archive=archive,
                                archive_filename=archive_filename)

    def create_runlog_msg(self, run_id: str) -> EM.RunLogMsg:
        tag_names: list[str] = []
        for reading in self.engine.uod.readings:
            tag_names.append(reading.tag_name)

        def filter_value(tag_value: TagValue) -> bool:
            return tag_value.name in tag_names

        def to_line(item: RunLogItem) -> Mdl.RunLogLine:
            msg = Mdl.RunLogLine(
                id=item.id,
                command_name=item.name,
                start=item.start,
                end=item.end,
                progress=item.progress,
                start_values=[to_model_tag(t) for t in filter(filter_value, item.start_values)],
                end_values=[to_model_tag(t) for t in filter(filter_value, item.end_values)],
                forcible=item.forcible,
                cancellable=item.cancellable,
                forced=item.forced,
                cancelled=item.cancelled,
                failed=item.failed
            )
            return msg

        runlog = self.engine.tracking.get_runlog()
        return EM.RunLogMsg(
            id=runlog.id,
            run_id=run_id,
            runlog=Mdl.RunLog(lines=list(map(to_line, runlog.items)))
        )
    
    def create_queued_runlog_msg(self) -> EM.QueuedRunLogMsg | None:
        try:
            queued = self.engine.tracking.get_queued_runlog()
        except Exception:
            logger.error("Failed to build queued runlog", exc_info=True)
            return None
        if not queued.items:
            return None

        def to_line(item: RunLogItem) -> Mdl.RunLogLine:
            return Mdl.RunLogLine(
                id="QueuedCommand",
                command_name=item.name,
                start=0,
                end=None,
                progress=None,
                start_values=[],
                end_values=[],
            )

        return EM.QueuedRunLogMsg(runlog=Mdl.RunLog(lines=list(map(to_line, queued.items))))

    def create_error_log_msg(self) -> EM.ErrorLogMsg | None:
        log: Mdl.ErrorLog = Mdl.ErrorLog(entries=[])
        while not frontend_logging_queue.empty():
            log_entry = frontend_logging_queue.get_nowait()
            log.entries.append(Mdl.ErrorLogEntry(
                message=log_entry.getMessage(),
                created_time=log_entry.created,
                severity=log_entry.levelno))
        if len(log.entries) != 0:
            return EM.ErrorLogMsg(log=log)

    def create_control_state_msg(self) -> EM.ControlStateMsg:
        return EM.ControlStateMsg(control_state=Mdl.ControlState(
            is_running=self.engine._runstate_started,
            is_holding=self.engine._runstate_holding,
            is_paused=self.engine._runstate_paused
        ))

    def create_method_state_msg(self) -> EM.MethodStateMsg:
        state = self.engine.method_manager.get_method_state()
        return EM.MethodStateMsg(method_state=state)

    def create_method_msg(self) -> EM.MethodMsg:
        return EM.MethodMsg(method=Mdl.Method.from_parser_method(self.engine._method_manager._method))

    # Web Push Notification messages
    def create_wpn_run_stopped_msg(self) -> EM.WebPushNotificationMsg:
        started_datetime = datetime.datetime.fromtimestamp(self.engine._runstate_started_time)

        started_time_str = started_datetime.strftime("%H:%M")
        if datetime.datetime.now(UTC).day != started_datetime.day:
            started_time_str = started_datetime.strftime("%Y-%m-%d %H:%M")

        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body=f"Run which started {started_time_str} has stopped.",
            ),
            topic=EM.NotificationTopic.RUN_STOP,
        )

    def create_wpn_run_started_msg(self) -> EM.WebPushNotificationMsg:
        started_datetime = datetime.datetime.fromtimestamp(self.engine._runstate_started_time)
        started_time_str = started_datetime.strftime("%H:%M")

        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body=f"Run started {started_time_str}.",
            ),
            topic=EM.NotificationTopic.RUN_START,
        )

    def create_wpn_run_paused_msg(self) -> EM.WebPushNotificationMsg:
        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body="Run has been paused.",
            ),
            topic=EM.NotificationTopic.RUN_PAUSE,
        )

    def create_wpn_block_started_msg(self, block_name: str) -> EM.WebPushNotificationMsg:
        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body=f'Block "{block_name}" is now running.',
            ),
            topic=EM.NotificationTopic.BLOCK_START,
        )

    def create_wpn_notify_command_msg(self, text: str) -> EM.WebPushNotificationMsg:
        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body=text,
            ),
            topic=EM.NotificationTopic.NOTIFICATION_CMD,
        )

    def create_wpn_watch_activated_msg(self, watch_argument: str) -> EM.WebPushNotificationMsg:
        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body=f"Watch condition triggered: {watch_argument}",
            ),
            topic=EM.NotificationTopic.WATCH_TRIGGERED,
        )

    def create_wpn_method_error_msg(self) -> EM.WebPushNotificationMsg:
        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body="Error in method. Run paused.",
            ),
            topic=EM.NotificationTopic.METHOD_ERROR,
        )

    def create_wpn_network_error_msg(self) -> EM.WebPushNotificationMsg:
        return EM.WebPushNotificationMsg(
            notification=EM.WebPushNotification(
                title=self.engine.uod.instrument,
                body="Connection between Open Pectus and equipment has been lost.",
            ),
            topic=EM.NotificationTopic.NETWORK_ERRORS,
        )

import asyncio
import copy
import logging
import time
from datetime import datetime, timezone, UTC
from urllib.parse import quote

import openpectus.aggregator.models as Mdl
import openpectus.protocol.aggregator_messages as AM
import openpectus.protocol.engine_messages as EM
import openpectus.protocol.messages as M
from openpectus.aggregator.data import database
from openpectus.aggregator.data.repository import (
    RecentRunRepository,
    PlotLogRepository,
    RecentEngineRepository,
    WebPushRepository,
    PersistedMethodRepository,
)
from openpectus.aggregator.exceptions import AggregatorCallerException, AggregatorInternalException, AggregatorInvalidRegistrationStateException
from openpectus.aggregator.frontend_publisher import FrontendPublisher, PubSubTopic
from openpectus.aggregator.models import Contributor, EngineData, NotificationScope, RunData
from openpectus.aggregator.webpush_publisher import WebPushPublisher, WebPushNotification, NotificationTopic
from openpectus.protocol.aggregator_dispatcher import AggregatorDispatcher
from openpectus.protocol.models import SystemTagName, MethodStatusEnum
from webpush import WebPushSubscription

logger = logging.getLogger(__name__)

EngineDataMap = dict[str, EngineData]


class FromEngine:
    def __init__(self, engine_data_map: EngineDataMap, publisher: FrontendPublisher, webpush_publisher: WebPushPublisher):
        self._engine_data_map = engine_data_map
        self.publisher = publisher
        self.webpush_publisher = webpush_publisher

    def __str__(self) -> str:
        return f'{self.__class__.__name__}(engine_data_map={self._engine_data_map}, publisher={self.publisher})'

    def register_engine_data(self, engine_data: EngineData, engine_reconnected: bool, engine_run_id: str | None):
        engine_id = engine_data.engine_id
        logger.debug(f"Data for engine {engine_id} registered")
        self._engine_data_map[engine_id] = engine_data

        with database.create_scope():
            repo_recent_engine = RecentEngineRepository(database.scoped_session())
            recent_engine = repo_recent_engine.get_recent_engine_by_engine_id(engine_id)
            if recent_engine is None:
                logger.info("No recent engine data found")
            else:
                logger.info(f"Recent engine data found: {recent_engine}")
            recent_run = None
            if engine_run_id is not None:
                repo_recent_run = RecentRunRepository(database.scoped_session())
                recent_run = repo_recent_run.get_by_run_id(engine_run_id)

            if engine_reconnected:  # engine has been running the whole time so it has correct and up-to-date data
                logger.info(f"Engine {engine_id} has reconnected with run {engine_run_id}")
                logger.info(f"Recent engine available: {recent_engine is not None}")
                logger.info(f"Recent run available: {recent_run is not None}")
                if engine_run_id is None:  # Engine has no run
                    # aggregator should reset
                    if engine_data.has_run():
                        # TODO possibly save aborted run
                        logger.info(f"Reconnected engine has no run, clear aggregator run data for run {engine_data.run_data.run_id}")
                        engine_data.reset_run()
                    # recent_engine is irrelevant
                else:  # Engine has active run
                    if not engine_data.has_run():  # aggregator was restarted since last connection (or some data error)
                        run_started = datetime.now(UTC)
                        if recent_engine is None:
                            logger.warning("Rebuilding missing run_data, no recent_engine available")
                        elif recent_engine.run_id != engine_run_id:
                            logger.warning(f"Rebuilding missing run_data, recent_engine available but with different run {recent_engine.run_id}")
                        else:
                            logger.info("Rebuilding missing run data from recent engine")
                            if recent_engine.run_started is not None:
                                run_started = recent_engine.run_started
                        engine_data.run_data = RunData.empty(engine_run_id, run_started)
                    elif engine_data.run_data.run_id != engine_run_id:
                        # TODO possibly save aborted run
                        logger.warning("Replacing obsolete run_data")
                        engine_data.reset_run()
                        engine_data.run_data = RunData.empty(engine_run_id, datetime.now(UTC))
                    if recent_engine is not None and recent_engine.run_id == engine_run_id:
                        engine_data.contributors = set(recent_engine.contributors)
            else:  # engine has just started
                if engine_run_id is not None:
                    engine_data.reset_run()
                    raise AggregatorInvalidRegistrationStateException(
                        f"Engine is not reconnected but has active run {engine_run_id}. This is not supported")
                else:
                    if engine_data.has_run():
                        logger.info(f"Connected engine has no run, clearing aggregator run data for run {engine_data.run_data.run_id}")
                        engine_data.reset_run()

        asyncio.create_task(self.publisher.publish_control_state_changed(engine_data.engine_id))

    def engine_connected(self, engine_id: str):
        logger.debug("engine_connected")

    def engine_disconnected(self, engine_id: str):
        logger.debug("engine_disconnected")
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is not None:
            with database.create_scope():
                repo = RecentEngineRepository(database.scoped_session())
                repo.store_recent_engine(engine_data)
            logger.info("Recent engine saved")
            if engine_data.has_run():
                self.publish_engine_disconnected_notification(engine_id)
            del self._engine_data_map[engine_id]
            asyncio.create_task(self.publisher.publish_process_units_changed())
        else:
            logger.warning("No data to save for engine " + engine_id)

    def run_started(self, msg: EM.RunStartedMsg):
        engine_id = msg.engine_id
        engine_data = self._engine_data_map.get(engine_id)
        with database.create_scope():
            if engine_data is None:
                logger.error("No engine data available on run_started for engine " + engine_id)
                return
            engine_data.queued_runlog = Mdl.RunLog.empty()
            if not engine_data.has_run():
                engine_data.reset_run()
                engine_data.run_data = Mdl.RunData.empty(
                    run_id=msg.run_id,
                    run_started=datetime.fromtimestamp(msg.started_tick, timezone.utc)
                )
            elif engine_data.run_data.run_id == msg.run_id:
                # be idempotent and just accept this duplicate message
                logger.warning("Event run_started occurred with same id as the current run. Ignoring")
            else:
                _run_id = engine_data.run_data.run_id
                logger.error(f"Current run_id {_run_id} does not match RunStartedMsg run_id {msg.run_id}")
                recent_run_repo = RecentRunRepository(database.scoped_session())
                try:
                    recent_run_repo.store_recent_run(engine_data)
                    logger.info(f"Stopping existing run and store it as recent run {_run_id}")
                    engine_data.reset_run()
                    engine_data.run_data = Mdl.RunData.empty(
                        run_id=msg.run_id,
                        run_started=datetime.fromtimestamp(msg.started_tick, timezone.utc)
                    )
                except Exception:
                    logger.error(f"Failed to persist recent run {_run_id}", exc_info=True)

            plot_log_repo = PlotLogRepository(database.scoped_session())
            plot_log_repo.create_plot_log(engine_data, msg.run_id)

        asyncio.create_task(self.publisher.publish_control_state_changed(engine_id))
        logger.info(f"Run {msg.run_id} started")

    def run_stopped(self, msg: EM.RunStoppedMsg):
        engine_id = msg.engine_id
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.error("No engine data available on run_stopped for engine " + engine_id)
            return
        if not engine_data.has_run():
            logger.warning("No engine run_data available on run_stopped for engine " + engine_id)
            return

        with database.create_scope():
            recent_run_repo = RecentRunRepository(database.scoped_session())
            _run_id = engine_data.run_data.run_id
            if _run_id != msg.run_id:
                logger.error(
                    "Run_id mismatch in run_stopped. " +
                    f"engine {engine_id}, run_data run_id: {engine_data.run_data.run_id}, message run_id: {msg.run_id}")
                logger.warning(f"Saving existing run {_run_id}. No data is available for the other run")
                try:
                    recent_run_repo.store_recent_run(engine_data, archive=msg.archive, archive_filename=msg.archive_filename)
                    logger.info(f"Stored recent run {_run_id=}")
                except Exception:
                    logger.error(f"Failed to persist recent run {_run_id=}")
                engine_data.reset_run()
            else:
                engine_data.run_data.runlog = msg.runlog
                engine_data.method_state = msg.method_state
                try:
                    recent_run_repo.store_recent_run(engine_data, archive=msg.archive, archive_filename=msg.archive_filename)
                    logger.info(f"Stored recent run {_run_id=}")
                except Exception:
                    logger.error(f"Failed to persist recent run {_run_id=}")

        # clear current run_data
        engine_data.reset_run()
        asyncio.create_task(self.publisher.publish_control_state_changed(engine_id))
        asyncio.create_task(self.publisher.publish_method_state_changed(engine_id))
        asyncio.create_task(self.publisher.publish_run_log_changed(engine_id))
        logger.info(f"Run {msg.run_id} stopped")

    def uod_info_changed(
            self,
            engine_id: str,
            readings: list[Mdl.ReadingInfo],
            commands: list[Mdl.CommandInfo],
            uod_definition: Mdl.UodDefinition,
            plot_configuration: Mdl.PlotConfiguration,
            hardware_str: str,
            required_roles: set[str],
            data_log_interval_seconds: float):
        try:
            self._engine_data_map[engine_id].readings = readings
            self._engine_data_map[engine_id].commands = commands
            self._engine_data_map[engine_id].uod_definition = uod_definition
            self._engine_data_map[engine_id].plot_configuration = plot_configuration
            self._engine_data_map[engine_id].hardware_str = hardware_str
            self._engine_data_map[engine_id].required_roles = required_roles
            self._engine_data_map[engine_id].data_log_interval_seconds = data_log_interval_seconds
            asyncio.create_task(self.publisher.publish_process_units_changed())
        except KeyError:
            logger.error(f'No engine registered under id {engine_id} when trying to set uod info.')

    def tag_values_changed(self, engine_id: str, changed_tag_values: list[Mdl.TagValue], msg_run_id: str | None):
        with database.create_scope():
            plot_log_repo = PlotLogRepository(database.scoped_session())

            engine_data = self._engine_data_map.get(engine_id)
            if engine_data is None:
                logger.error(f'No engine registered under id {engine_id} when trying to upsert tag values.')
                return
            run_id = engine_data.run_data.run_id if engine_data.has_run() else None
            if run_id is None and msg_run_id is not None:
                logger.error("Skipping tag update message because it belongs to run " +
                             f"'{msg_run_id}' but there is no active run")
                return
            elif run_id is not None and msg_run_id is None:
                logger.error("Skipping tag update message because it belongs to run " +
                             f"'{msg_run_id}' but the current run is '{run_id}'")
                return

            for changed_tag_value in changed_tag_values:
                if changed_tag_value.name == SystemTagName.METHOD_STATUS.value and engine_data.has_run():
                    if changed_tag_value.value == MethodStatusEnum.ERROR:
                        engine_data.run_data.interrupted_by_error = True
                    else:
                        engine_data.run_data.interrupted_by_error = False

                # The Mark tag is used to "set a mark" in a plot to note that something happened
                # at that time. The value is set by the "Mark" command and is automatically reset
                # after it has been archived on the engine. We should only save the non-reset value.
                if changed_tag_value.name == SystemTagName.MARK and changed_tag_value.value == "":
                    continue

                was_inserted = engine_data.tags_info.upsert(changed_tag_value)

                if changed_tag_value.name in [
                    SystemTagName.METHOD_STATUS.value,
                    SystemTagName.SYSTEM_STATE.value,
                    SystemTagName.RUN_ID.value,
                ]:
                    asyncio.create_task(self.publisher.publish_process_units_changed())

                # if a tag doesn't appear with value until after start and run_id, we need to store the info here
                if was_inserted and engine_data.has_run() and engine_data.run_data.run_id == msg_run_id:
                    plot_log_repo.store_new_tag_info(engine_data.engine_id, engine_data.run_data.run_id, changed_tag_value)

            self._persist_tag_values(engine_data, plot_log_repo)

    def _persist_tag_values(self, engine_data: EngineData, plot_log_repo: PlotLogRepository):
        if not engine_data.has_run():
            return
        assert engine_data.run_data is not None  # would be nice to have this given by the has_run() result

        latest_persisted_tick_time = engine_data.run_data.latest_persisted_tick_time
        tag_values = engine_data.tags_info.map.values()
        latest_tag_tick_time = max([tag.tick_time for tag in tag_values]) if len(tag_values) > 0 else 0
        time_threshold_exceeded = latest_persisted_tick_time is None \
                                  or latest_tag_tick_time - latest_persisted_tick_time > engine_data.data_log_interval_seconds

        if engine_data.run_data.run_id is not None and time_threshold_exceeded:
            tag_values_to_persist = [tag_value.model_copy() for tag_value in engine_data.tags_info.map.values()
                                     if latest_persisted_tick_time is None
                                     or tag_value.tick_time > latest_persisted_tick_time]
            """
            We manipulate the tick_time of the tagValues we persist. But it's not changing it to something that didn't
            exist in the engine, because we change the tick_time to a tick_time that comes from an actual later reading
            where those tagValues we manipulate was read and simply had not changed value since the value we have been
            reported.
            It's difficult to explain, but after this manipulation, the tagValues will still match an actual tagValue
            read in the engine, just not one reported.
            We do this because it solves a lot of issues when we later try to match values based on the tick_time.
            """
            highest_tick_time_to_persist = max([tag_Value.tick_time for tag_Value in tag_values_to_persist])
            for tag_value_to_persist in tag_values_to_persist:
                tag_value_to_persist.tick_time = highest_tick_time_to_persist

            # Note: to store tag values, the run_id is needed
            plot_log_repo.store_tag_values(engine_data.engine_id, engine_data.run_data.run_id, tag_values_to_persist)
            engine_data.run_data.latest_persisted_tick_time = highest_tick_time_to_persist
            engine_data.run_data.latest_tag_time = highest_tick_time_to_persist

    def runlog_changed(self, engine_id: str, run_id: str, runlog: Mdl.RunLog):
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.error(f'No engine registered under id {engine_id} when trying to set run log.')
            return
        if not engine_data.has_run():
            logger.error(f"No run_data available for engine {engine_id}, can't set runlog")
            return
        if engine_data.run_data.run_id is None or engine_data.run_data.run_id != run_id:
            logger.error(
                "Run_id mismatch in runlog_changed. " +
                f"engine {engine_id}, run_data run_id: {engine_data.run_data.run_id}, message run_id: {run_id}")
            return

        if engine_data.run_data.runlog != runlog:
            engine_data.run_data.runlog = runlog
            asyncio.create_task(self.publisher.publish_run_log_changed(engine_id))

    def queued_runlog_changed(self, engine_id: str, runlog: Mdl.RunLog):
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.error(f'No engine registered under id {engine_id} for queued runlog update.')
            return
        if engine_data.has_run():
            return
        if engine_data.queued_runlog != runlog:
            engine_data.queued_runlog = runlog
            asyncio.create_task(self.publisher.publish_run_log_changed(engine_id))

    def control_state_changed(self, engine_id: str, control_state: Mdl.ControlState):
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.error(f'No engine registered under id {engine_id} when trying to set control state.')
            return
        if engine_data.control_state != control_state:
            engine_data.control_state = control_state
            asyncio.create_task(self.publisher.publish_control_state_changed(engine_id))

    def method_state_changed(self, engine_id: str, method_state: Mdl.MethodState):
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.error(f'No engine registered under id {engine_id} when trying to set method state.')
            return
        if engine_data.method_state != method_state:
            engine_data.method_state = method_state
            asyncio.create_task(self.publisher.publish_method_state_changed(engine_id))

    def error_log_changed(self, engine_id: str, error_log: Mdl.ErrorLog):
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.error(f'No engine registered under id {engine_id} when trying to set error log.')
            return
        engine_data.error_log.aggregate_with(error_log)
        asyncio.create_task(self.publisher.publish_error_log_changed(engine_id))

    def publish_engine_disconnected_notification(self, engine_id: str):
        asyncio.create_task(self.webpush_publisher.publish_message(
            notification=WebPushNotification(
                title=self._engine_data_map[engine_id].uod_name,
                body="Connection between aggregator and engine has been lost.",
                timestamp=int(time.time() * 1000),
                data=Mdl.WebPushData(
                    process_unit_id=engine_id
                ),
                actions=list([
                    Mdl.WebPushAction(
                        action="navigate",
                        title="Go to process unit"
                    )
                ]),
            ),
            topic=NotificationTopic.NETWORK_ERRORS,
            process_unit=self._engine_data_map[engine_id],
        ))


class FromFrontend:
    def __init__(self, engine_data_map: EngineDataMap, dispatcher: AggregatorDispatcher, publisher: FrontendPublisher,
                 webpush_publisher: WebPushPublisher):
        self._engine_data_map = engine_data_map
        self.dispatcher = dispatcher
        self.publisher = publisher
        self.webpush_publisher = webpush_publisher
        self.dead_man_switch_user_ids: dict[str, str] = dict()
        self.publisher.register_on_disconnect(self.on_ws_disconnect)
        self.publisher.pubsub_endpoint.methods.event_notifier.register_subscribe_event(self.user_subscribed_pubsub)  # type: ignore

    def __str__(self) -> str:
        return f'{self.__class__.__name__}(engine_data_map={self._engine_data_map}, dispatcher={self.dispatcher})'

    async def save_method(self, engine_id: str, method: Mdl.Method, user: Contributor) -> int:
        existing_version = self._engine_data_map[engine_id].method.version
        version_to_overwrite = method.version
        logger.debug(f"Save method version: {method.version}")
        if existing_version != version_to_overwrite:
            raise AggregatorCallerException(f"Method version mismatch: trying to overwrite version {version_to_overwrite}" +
                                            f"when existing version is {existing_version}")
        # Take shallow copy and increment version
        new_method = copy.copy(method)
        new_method.version += 1

        try:
            response = await self.dispatcher.rpc_call(engine_id, message=AM.MethodMsg(method=new_method))
            if isinstance(response, M.ErrorMessage):
                logger.error(f"Failed to set method. Engine response: {response.message}")
                if response.caller_error:
                    raise AggregatorCallerException(response.message)
                else:
                    raise AggregatorInternalException(response.message)
        except Exception as e:
            logger.error("Failed to set method", exc_info=True)
            raise e

        # update local method state
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is not None:
            engine_data.method = new_method
            if user not in engine_data.contributors:
                self.publish_new_contributor_notification(engine_id, user)
            engine_data.contributors.add(user)
            asyncio.create_task(self.publisher.publish_method_changed(engine_id))

            # store persisted method
            with database.create_scope():
                persisted_method_repo = PersistedMethodRepository(database.scoped_session())
                persisted_method_model = Mdl.PersistedMethod(
                    id=0,
                    tags=new_method.tags,
                    save_timestamp=datetime.now(UTC),
                    method_content="\n".join([x.content for x in new_method.lines]),
                    process_unit_name=engine_data.name,
                    required_roles=engine_data.required_roles
                )
                persisted_method_repo.store_persisted_method(persisted_method_model)

        return new_method.version

    async def request_cancel(self, engine_id, line_id: str, user: Contributor) -> bool:
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.warning(f"Cannot request cancel, engine {engine_id} not found")
            return False
        try:
            response = await self.dispatcher.rpc_call(engine_id, message=AM.CancelMsg(exec_id=line_id))
            if isinstance(response, M.ErrorMessage):
                logger.error(f"Cancel request failed. Engine response: {response.message}")
                return False
        except Exception:
            logger.error("Cancel request failed with exception", exc_info=True)
            return False
        if user not in engine_data.contributors:
            self.publish_new_contributor_notification(engine_id, user)
        engine_data.contributors.add(user)
        return True

    async def request_force(self, engine_id, line_id: str, user: Contributor) -> bool:
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.warning(f"Cannot request force, engine {engine_id} not found")
            return False
        try:
            response = await self.dispatcher.rpc_call(engine_id, message=AM.ForceMsg(exec_id=line_id))
            if isinstance(response, M.ErrorMessage):
                logger.error(f"Force request failed. Engine response: {response.message}")
                return False
        except Exception:
            logger.error("Force request failed with exception", exc_info=True)
            return False
        if user not in engine_data.contributors:
            self.publish_new_contributor_notification(engine_id, user)
        engine_data.contributors.add(user)
        return True

    async def user_subscribed_pubsub(self, subscriber_id: str, topics: list[str]):
        dead_man_switch_user_ids = (topic.split("/")[1] for topic in topics if topic.startswith(PubSubTopic.DEAD_MAN_SWITCH))
        for user_id in dead_man_switch_user_ids:
            self.dead_man_switch_user_ids[subscriber_id] = user_id

    async def on_ws_disconnect(self, subscriber_id: str):
        user_id = self.dead_man_switch_user_ids[subscriber_id]
        other_dead_man_switches = [other_user_id for other_user_id in self.dead_man_switch_user_ids.values() if other_user_id == user_id]
        user_has_other_dead_man_switch = len(other_dead_man_switches) > 1
        if (user_has_other_dead_man_switch):
            return
        for engine_data in self._engine_data_map.values():
            popped_user_id = engine_data.active_users.pop(user_id, None)
            if (popped_user_id is not None):
                asyncio.create_task(self.publisher.publish_active_users_changed(engine_data.engine_id))

    async def register_active_user(self, engine_id: str, user_id: str, user_name: str):
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.warning(f"Cannot register active user, engine {engine_id} not found")
            return False
        engine_data.active_users[user_id] = (Mdl.ActiveUser(
            id=user_id,
            name=user_name,
        ))
        asyncio.create_task(self.publisher.publish_active_users_changed(engine_id))
        return True

    async def unregister_active_user(self, engine_id: str, user_id: str):
        engine_data = self._engine_data_map.get(engine_id)
        if engine_data is None:
            logger.warning(f"Cannot unregister active user, engine {engine_id} not found")
            return False
        if engine_data.active_users.pop(user_id, None) is None:
            logger.warning(f"Couldn't unregister active user, user with id {user_id} was not found")
            return False
        asyncio.create_task(self.publisher.publish_active_users_changed(engine_id))
        return True

    def webpush_user_subscribed(self, subscription: WebPushSubscription, user_id: str | None) -> bool:
        with database.create_scope():
            webpush_repo = WebPushRepository(database.scoped_session())
            webpush_repo.store_subscription(subscription, str(user_id))
        return True

    def webpush_notification_preferences_requested(self, user_id: str | None, user_roles: set[str]) -> Mdl.WebPushNotificationPreferences:
        user_id_as_string = str(user_id)  # without auth all users share the same notification preferences under user_id "None"
        with database.create_scope():
            webpush_repo = WebPushRepository(database.scoped_session())
            preferences = webpush_repo.get_notification_preferences_for_user(user_id_as_string)
            if (preferences is None):
                # create a default set of notifications preferences
                preferences = Mdl.WebPushNotificationPreferences(
                    user_id=user_id_as_string,
                    user_roles=user_roles,
                    scope=NotificationScope.PROCESS_UNITS_WITH_RUNS_IVE_CONTRIBUTED_TO,
                    topics=set(),
                    process_units=set())
                webpush_repo.store_notifications_preferences(preferences)
            else:
                preferences = Mdl.WebPushNotificationPreferences.model_validate(preferences)
            return preferences

    def webpush_notification_preferences_posted(self, preferences: Mdl.WebPushNotificationPreferences):
        with database.create_scope():
            webpush_repo = WebPushRepository(database.scoped_session())
            webpush_repo.store_notifications_preferences(preferences)

    async def add_contributor(self, unit_id: str, user_id: str | None, user_name: str):
        contributor = Mdl.Contributor(id=user_id, name=user_name)
        contributors = self._engine_data_map[unit_id].contributors
        if contributor not in contributors:
            self.publish_new_contributor_notification(unit_id, contributor)
            contributors.add(contributor)

    async def excute_command(self, unit_id: str, user_id: str | None, user_name: str, msg: AM.InjectCodeMsg):
        logger.info(f"Sending msg '{str(msg)}' of type {type(msg)} to engine '{unit_id}'")
        response = await self.dispatcher.rpc_call(unit_id, msg)
        if isinstance(response, AM.ErrorMessage):
            raise Exception(f"RPC call returned error message: {response.message}")
        await self.add_contributor(unit_id, user_id, user_name)

    async def excute_control_button_command(self, unit_id: str, user_id: str | None, user_name: str, msg: AM.ExecuteControlCommandMsg):
        logger.info(f"Sending msg '{str(msg)}' of type {type(msg)} to engine '{unit_id}'")
        response = await self.dispatcher.rpc_call(unit_id, msg)
        if isinstance(response, AM.ErrorMessage):
            if response.caller_error:
                raise ValueError(f"RPC call returned error message: {response.message}")
            else:
                raise Exception(f"RPC call returned error message: {response.message}")
        await self.add_contributor(unit_id, user_id, user_name)

    def publish_notification_test(self, user_id: None | str):
        asyncio.create_task(self.webpush_publisher.publish_test_message(str(user_id)))

    def publish_new_contributor_notification(self, engine_id: str, contributor: Contributor):
        if contributor.id is None:
            return
        if not self._engine_data_map[engine_id].has_run():
            return
        asyncio.create_task(self.webpush_publisher.publish_message(
            notification=WebPushNotification(
                title=self._engine_data_map[engine_id].uod_name,
                body=f"{contributor.name} contributed to the current run.",
                data=Mdl.WebPushData(
                    process_unit_id=engine_id,
                    contributor_id=contributor.id,
                ),
                actions=list([
                    Mdl.WebPushAction(
                        action="navigate",
                        title="Go to process unit"
                    )
                ]),
            ),
            topic=NotificationTopic.NEW_CONTRIBUTOR,
            process_unit=self._engine_data_map[engine_id],
        ))


class Aggregator:
    def __init__(self, dispatcher: AggregatorDispatcher, publisher: FrontendPublisher, webpush_publisher: WebPushPublisher,
                 secret: str = "") -> None:
        self._engine_data_map: EngineDataMap = {}
        """ all client data except channels, indexed by engine_id """
        self.dispatcher = dispatcher
        self.from_frontend = FromFrontend(self._engine_data_map, dispatcher, publisher, webpush_publisher)
        self.from_engine = FromEngine(self._engine_data_map, publisher, webpush_publisher)
        self.secret = secret
        self.webpush_publisher = webpush_publisher

    def __str__(self) -> str:
        return (f'{self.__class__.__name__}(dispatcher={self.dispatcher}, ' +
                f'from_frontend={self.from_frontend}, from_engine={self.from_engine})')

    def shutdown(self):
        logger.info("Shutting down aggregator.")
        with database.create_scope():
            repo = RecentEngineRepository(database.scoped_session())
            logger.info(f"Saving {len(self._engine_data_map)} recent engines")
            for engine_data in self._engine_data_map.values():
                repo.store_recent_engine(engine_data)
                logger.info(f"Saved recent engine '{engine_data.engine_id}'")

    def create_engine_id(self, register_engine_msg: EM.RegisterEngineMsg):
        """ Defines the generation of the engine_id that is uniquely assigned to each engine.

        TODO: Considerations:
            - engine name should be machine name
            - uod hash should probably be included

        Implications of the registration process
        - historical data; we should not corrupt historical data by accidentially reusing engine_id
        - number of cards shown; we should not show many irrelevant cards in frontend of superseeded engine_ids
        """
        return quote(register_engine_msg.computer_name + "_" + register_engine_msg.uod_name, "")

    def get_registered_engine_data(self, engine_id: str):
        return self._engine_data_map.get(engine_id)

    def get_all_registered_engine_data(self) -> list[EngineData]:
        return list(self._engine_data_map.values())

    def has_registered_engine_id(self, engine_id: str) -> bool:
        return engine_id in self._engine_data_map.keys()

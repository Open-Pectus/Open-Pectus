import logging
from datetime import UTC, datetime, timedelta
from socket import gethostname
from typing import Iterable, Sequence

import openpectus.aggregator.models as agg_mdl
import webpush
from openpectus import __version__
from openpectus.aggregator.data.models import (
    PersistedMethod,
    RecentEngine,
    ProcessValueType,
    RecentRunErrorLog, RecentRunMethodAndState, PersistedMethodState, RecentRun, PlotLogEntryValue,
    RecentRunPlotConfiguration, RecentRunRunLog,
    get_ProcessValueType_from_value,
    PlotLog, PlotLogEntry,
    WebPushSubscription, WebPushNotificationPreferences
)
from openpectus.protocol.models import SystemTagName
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import flag_modified

logger = logging.getLogger(__name__)


class RepositoryBase():
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session


class PlotLogRepository(RepositoryBase):
    def create_plot_log(self, engine_data: agg_mdl.EngineData, run_id: str):
        plot_log = PlotLog()
        plot_log.engine_id = engine_data.engine_id
        plot_log.run_id = run_id

        def map_reading(tag_name: str):
            entry = PlotLogEntry()
            entry.plot_log = plot_log
            entry.value_type = ProcessValueType.NONE
            entry.name = tag_name
            return entry

        # Make set of tags to store
        tags_to_store: set[str] = set()
        tags_to_store.update([reading.tag_name for reading in engine_data.readings])
        tags_to_store.update([color_region.process_value_name for color_region in engine_data.plot_configuration.color_regions])
        tags_to_store.update([process_value_name_to_annotate for process_value_name_to_annotate in
                              engine_data.plot_configuration.process_value_names_to_annotate])
        for sub_plot in engine_data.plot_configuration.sub_plots:
            for axis in sub_plot.axes:
                for process_value_name in axis.process_value_names:
                    tags_to_store.add(process_value_name)
        entries = map(map_reading, tags_to_store)

        self.db_session.add(plot_log)
        self.db_session.add_all(entries)
        self.db_session.commit()

        # store info from existing tags
        for tag in engine_data.tags_info.map.values():
            self.store_new_tag_info(engine_data.engine_id, run_id, tag)

    def store_new_tag_info(self, engine_id: str, run_id: str, tag: agg_mdl.TagValue):
        existing_plot_log_entry = self.get_plot_log_entry(engine_id, run_id, tag)
        if existing_plot_log_entry is None:
            logger.debug(f'tag {tag.name} was not found in readings')
            return
        existing_plot_log_entry.value_unit = tag.value_unit
        existing_plot_log_entry.value_type = get_ProcessValueType_from_value(tag.value)
        self.db_session.add(existing_plot_log_entry)
        self.db_session.commit()

    def get_plot_log(self, run_id: str) -> PlotLog | None:
        return self.db_session.scalar(
            select(PlotLog)
            .join(PlotLog.entries)
            .join(PlotLogEntry.values)
            .where(PlotLog.run_id == run_id)
            .options(selectinload(PlotLog.entries).subqueryload(PlotLogEntry.values))
        )

    def get_plot_log_entry(self, engine_id: str, run_id: str, tag: agg_mdl.TagValue) -> PlotLogEntry | None:
        return self.db_session.scalar(
            select(PlotLogEntry)
            .join(PlotLog)
            .where(PlotLog.engine_id == engine_id)
            .where(PlotLogEntry.name == tag.name)
            .where(PlotLog.run_id == run_id)
        )

    def get_plot_log_entries(self, engine_id: str, run_id: str) -> Iterable[PlotLogEntry]:
        return self.db_session.scalars(
            select(PlotLogEntry)
            .join(PlotLog)
            .where(PlotLog.engine_id == engine_id)
            .where(PlotLog.run_id == run_id)
        ).all()

    def store_tag_values(self, engine_id: str, run_id: str, tags: list[agg_mdl.TagValue]):
        plot_log_entries = self.get_plot_log_entries(engine_id, run_id)

        def map_tag_to_entry_value(tag: agg_mdl.TagValue):
            plot_log_entry = next((entry for entry in plot_log_entries if entry.name == tag.name), None)
            if plot_log_entry is None:
                return None
            return PlotLogEntryValue(
                plot_log_entry_id=plot_log_entry.id,
                tick_time=tag.tick_time,
                value_str=tag.value if isinstance(tag.value, str) else None,
                value_float=tag.value if isinstance(tag.value, float) else None,
                value_int=tag.value if isinstance(tag.value, int) else None,
            )

        db_models = (entry_value for entry_value in map(map_tag_to_entry_value, tags) if entry_value is not None)
        self.db_session.add_all(db_models)
        self.db_session.commit()


class RecentRunRepository(RepositoryBase):
    def store_recent_run(self, engine_data: agg_mdl.EngineData, archive: str | None = None, archive_filename: str | None = None):
        """ Store a recent run. Requires that engine_data contain run_data. """
        if not engine_data.has_run():
            raise ValueError('missing run_data when trying to store recent run')
        assert engine_data.has_run(), "Run data must be set when saving recent run"
        run_id = engine_data.run_data.run_id
        recent_run = RecentRun()
        recent_run.engine_id = engine_data.engine_id
        recent_run.run_id = run_id
        recent_run.engine_computer_name = engine_data.computer_name
        recent_run.engine_version = engine_data.engine_version
        recent_run.engine_hardware_str = engine_data.hardware_str
        recent_run.aggregator_version = __version__
        recent_run.aggregator_computer_name = gethostname()
        recent_run.uod_name = engine_data.uod_name
        recent_run.uod_author_name = engine_data.uod_author_name
        recent_run.uod_author_email = engine_data.uod_author_email
        recent_run.uod_filename = engine_data.uod_filename
        recent_run.started_date = engine_data.run_data.run_started
        recent_run.completed_date = datetime.now(UTC)
        current_contributors = set(recent_run.contributors or [])
        for user_name in engine_data.contributors:  # append contributers from this 'session'
            current_contributors.add(user_name)
        recent_run.contributors = list(current_contributors)  # must assign new instance in json field
        recent_run.required_roles = list(engine_data.required_roles)
        recent_run.archive = archive
        recent_run.archive_filename = archive_filename
        recent_run.method_tags = engine_data.method.tags

        method_and_state = RecentRunMethodAndState()
        method_and_state.run_id = run_id
        method_and_state.method = engine_data.method
        method_and_state.state = PersistedMethodState.from_model(
            engine_data.method_state)  # Defaults locked_line_ids and content_locked_line_ids to empty lists. This is okay since recent runs are read-only.

        plot_configuration = RecentRunPlotConfiguration()
        plot_configuration.run_id = run_id
        plot_configuration.plot_configuration = engine_data.plot_configuration

        run_log = RecentRunRunLog()
        run_log.run_id = run_id
        run_log.run_log = engine_data.run_data.runlog

        error_log = RecentRunErrorLog()
        error_log.run_id = run_id
        error_log.error_log = engine_data.error_log

        self.db_session.add(recent_run)
        self.db_session.add(method_and_state)
        self.db_session.add(plot_configuration)
        self.db_session.add(run_log)
        self.db_session.add(error_log)
        self.db_session.commit()

    def get_by_run_id(self, run_id: str) -> RecentRun | None:
        return self.db_session.scalar(select(RecentRun).where(RecentRun.run_id == run_id))

    def get_by_engine_id(self, engine_id: str) -> Iterable[RecentRun]:
        return self.db_session.scalars(
            select(RecentRun)
            .where(RecentRun.engine_id == engine_id)
        ).all()

    def get_all(self, limit: int | None = None) -> Iterable[RecentRun]:
        return self.db_session.scalars(select(RecentRun).order_by(RecentRun.completed_date.desc()).limit(limit)).all()

    def get_method_and_state_by_run_id(self, run_id: str) -> RecentRunMethodAndState | None:
        return self.db_session.scalar(select(RecentRunMethodAndState).where(RecentRunMethodAndState.run_id == run_id))

    def get_plot_configuration_by_run_id(self, run_id: str):
        return self.db_session.scalar(
            select(RecentRunPlotConfiguration.plot_configuration).where(RecentRunPlotConfiguration.run_id == run_id)
        )

    def get_run_log_by_run_id(self, run_id: str):
        return self.db_session.scalar(select(RecentRunRunLog.run_log).where(RecentRunRunLog.run_id == run_id))

    def get_error_log_by_run_id(self, run_id: str):
        return self.db_session.scalar(select(RecentRunErrorLog.error_log).where(RecentRunErrorLog.run_id == run_id))

    def update_tags(self, run_id: str, method_tags: str) -> bool:
        recent_run = self.get_by_run_id(run_id)
        method_and_state = self.get_method_and_state_by_run_id(run_id)
        if recent_run == None or method_and_state == None:
            return False

        recent_run.method_tags = method_tags
        method_and_state.method.tags = method_tags
        flag_modified(method_and_state, "method")  # see https://gist.github.com/imankulov/4051b7805ad737ace7d8de3d3f934d6b
        self.db_session.commit()
        return True


class RecentEngineRepository(RepositoryBase):
    def get_recent_engines(self) -> Sequence[RecentEngine]:
        last_month = datetime.now(UTC) - timedelta(days=30)
        return self.db_session.scalars(
            select(RecentEngine)
            .where(RecentEngine.last_update > last_month)
        ).all()

    def get_recent_engine_by_engine_id(self, engine_id: str) -> RecentEngine | None:
        return self.db_session.scalar(select(RecentEngine).where(RecentEngine.engine_id == engine_id))

    def store_recent_engine(self, engine_data: agg_mdl.EngineData):
        if engine_data.engine_id == "":
            raise ValueError("Missing/empty engine_id when trying to store recent_engine")
        existing = self.get_recent_engine_by_engine_id(engine_data.engine_id)
        if existing is None:
            recent_engine = RecentEngine()
        else:
            recent_engine = existing
        recent_engine.engine_id = engine_data.engine_id
        if engine_data.has_run():
            assert engine_data.run_data is not None
            recent_engine.run_id = engine_data.run_data.run_id
            recent_engine.run_started = engine_data.run_data.run_started
            contributors = set(recent_engine.contributors or [])  # Even though default=[] it is actually None
            for c in engine_data.contributors:
                contributors.add(c)
            recent_engine.contributors = list(contributors)
        else:
            recent_engine.run_id = None
            recent_engine.run_started = None
        recent_engine.run_stopped = None
        recent_engine.name = f"{engine_data.computer_name} ({engine_data.uod_name})"
        recent_engine.location = engine_data.location
        recent_engine.last_update = datetime.now(UTC)
        recent_engine.required_roles = list(engine_data.required_roles)
        system_tag = engine_data.tags_info.get(SystemTagName.SYSTEM_STATE)
        recent_engine.system_state = str(system_tag.value) if system_tag is not None else ""
        if system_tag is None:
            logger.warning("The SYSTEM_STATE tag value was not available when saving recent_engine")
        self.db_session.add(recent_engine)
        self.db_session.commit()


class WebPushRepository(RepositoryBase):
    def get_notification_preferences_for_user(self, user_id: str) -> WebPushNotificationPreferences | None:
        return self.db_session.scalar(select(WebPushNotificationPreferences).where(WebPushNotificationPreferences.user_id == user_id))

    def get_subscriptions(self, user_ids: list[str]):
        return self.db_session.scalars(select(WebPushSubscription).where(WebPushSubscription.user_id.in_(user_ids))).all()

    def get_subscriptions_for_user(self, user_id: str):
        return self.db_session.scalars(select(WebPushSubscription).where(WebPushSubscription.user_id == user_id)).all()

    def get_notification_preferences_for_topic(self, topic: agg_mdl.NotificationTopic):
        return self.db_session.scalars(
            select(WebPushNotificationPreferences).where(WebPushNotificationPreferences.topics.contains(topic))).all()

    def store_notifications_preferences(self, agg_notification_preferences: agg_mdl.WebPushNotificationPreferences):
        existing = self.get_notification_preferences_for_user(agg_notification_preferences.user_id)
        if existing is None:
            model = WebPushNotificationPreferences(user_id=agg_notification_preferences.user_id)
        else:
            model = existing
        model.user_roles = list(agg_notification_preferences.user_roles)
        model.scope = agg_notification_preferences.scope
        model.topics = list(agg_notification_preferences.topics)
        model.process_units = list(agg_notification_preferences.process_units)
        self.db_session.add(model)
        self.db_session.commit()

    def store_subscription(self, agg_subscription: webpush.WebPushSubscription, user_id: str):
        subscription = WebPushSubscription()
        subscription.user_id = user_id
        subscription.endpoint = str(agg_subscription.endpoint)
        subscription.auth = agg_subscription.keys.auth
        subscription.p256dh = agg_subscription.keys.p256dh
        self.db_session.add(subscription)
        self.db_session.commit()

    def delete_subscription(self, subscription: WebPushSubscription):
        self.db_session.delete(subscription)
        self.db_session.commit()


class PersistedMethodRepository(RepositoryBase):
    def store_persisted_method(self, persisted_method: agg_mdl.PersistedMethod):
        data_model = PersistedMethod().from_model(persisted_method)
        self.db_session.add(data_model)
        self.db_session.commit()

    def get_persisted_methods_list(self) -> Sequence[PersistedMethod]:
        return self.db_session.scalars(select(PersistedMethod)).all()

    def delete_persisted_method(self, id: int):
        to_delete = self.db_session.scalar(select(PersistedMethod).where(PersistedMethod.id == id))
        self.db_session.delete(to_delete)
        self.db_session.commit()

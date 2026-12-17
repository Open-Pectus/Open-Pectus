from __future__ import annotations

from datetime import datetime, UTC
from enum import StrEnum, auto
from typing import Dict, Any, final, override

import openpectus.aggregator.models as agg_mdl
from openpectus.aggregator.models import (
    Contributor,
    Method,
    MethodState,
    PlotConfiguration,
    RunLog,
    AggregatedErrorLog,
    NotificationTopic,
    NotificationScope,
)
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import JSON, ForeignKey, MetaData, DateTime, Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, attribute_keyed_dict
from sqlalchemy.sql.type_api import TypeEngine, TypeDecorator


# Adapted from: https://gist.github.com/pdmtt/a6dc62f051c5597a8cdeeb8271c1e079?permalink_comment_id=5926672#gistcomment-5926672
@final
class PydanticJSON(TypeDecorator[BaseModel]):
    """JSON column type that encodes/decodes the value using Pydantic TypeAdapter

    SAVING:
    - Uses SQLAlchemy JSON type under the hood.
    - Acceps any type supported by Pydantic's TypeAdapter and converts it to a dict on save.
    - SQLAlchemy engine JSON-encodes the dict to a string.
    RETRIEVING:
    - Pulls the string from the database.
    - SQLAlchemy engine JSON-decodes the string to a dict.
    - Validates the dict using the Type Adapter.
    """
    impl = JSON
    cache_ok = False

    def __init__(self, pydantic_type: type) -> None:
        super().__init__()
        self.type_adapter = TypeAdapter(pydantic_type)

    @override
    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[JSON]:
        return dialect.type_descriptor(JSON())

    @override
    def process_bind_param(self, value: BaseModel | None, dialect: Dialect) -> dict[str, Any] | None:
        if value is None:
            return None
        return self.type_adapter.dump_python(value, mode="json")

    @override
    def process_result_value(self, value: dict[str, Any] | None, dialect: Dialect) -> BaseModel | None:
        return self.type_adapter.validate_python(value)


# class IdLessDBModel(DeclarativeBase):
#     metadata = MetaData(naming_convention={
#         "ix": "ix_%(column_0_label)s",
#         "uq": "uq_%(table_name)s_%(column_0_name)s",
#         "ck": "ck_%(table_name)s_`%(constraint_name)s`",
#         "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
#         "pk": "pk_%(table_name)s"
#     })


# Adapted from https://docs.sqlalchemy.org/en/20/core/custom_types.html#store-timezone-aware-timestamps-as-timezone-naive-utc
class TZDateTime(TypeDecorator[datetime]):  # [datetime] is only to appease pyright
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            if not value.tzinfo or value.tzinfo.utcoffset(value) is None:
                raise TypeError("tzinfo is required")
            value = value.astimezone(UTC).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            value = value.replace(tzinfo=UTC)
        return value


class DBModel(DeclarativeBase):
    """ Base model for data entity classes. """
    id: Mapped[int] = mapped_column(primary_key=True)
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_`%(constraint_name)s`",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s"
    })

    def __str__(self) -> str:
        properties = [f'{k}={getattr(self, k)}' for k in self.__annotations__.keys()]
        return f'{self.__class__.__name__}({", ".join(properties)})'


class RecentEngine(DBModel):
    __tablename__ = "RecentEngines"

    engine_id: Mapped[str] = mapped_column(unique=True)
    run_id: Mapped[str | None] = mapped_column()
    run_started: Mapped[datetime | None] = mapped_column(TZDateTime)
    run_stopped: Mapped[datetime | None] = mapped_column(TZDateTime)
    name: Mapped[str] = mapped_column()
    system_state: Mapped[str] = mapped_column()
    location: Mapped[str] = mapped_column()
    last_update: Mapped[datetime] = mapped_column(TZDateTime)
    contributors: Mapped[list[Contributor]] = mapped_column(PydanticJSON(list[Contributor]), default=[])
    required_roles: Mapped[list[str]] = mapped_column(type_=JSON, default=[])


class RecentRun(DBModel):
    """ Represents a historical run of a process unit. """
    __tablename__ = "RecentRuns"
    engine_id: Mapped[str] = mapped_column()
    run_id: Mapped[str] = mapped_column()
    engine_computer_name: Mapped[str] = mapped_column()
    engine_version: Mapped[str] = mapped_column()
    engine_hardware_str: Mapped[str] = mapped_column()
    aggregator_computer_name: Mapped[str] = mapped_column()
    aggregator_version: Mapped[str] = mapped_column()
    uod_name: Mapped[str] = mapped_column()
    uod_filename: Mapped[str] = mapped_column()
    uod_author_name: Mapped[str] = mapped_column()
    uod_author_email: Mapped[str] = mapped_column()
    started_date: Mapped[datetime] = mapped_column(TZDateTime)
    completed_date: Mapped[datetime] = mapped_column(TZDateTime)
    contributors: Mapped[list[Contributor]] = mapped_column(PydanticJSON(list[Contributor]), default=[])
    required_roles: Mapped[list[str]] = mapped_column(type_=JSON, default=[])
    plot_log: Mapped[PlotLog] = relationship(back_populates="recent_run", cascade="all, delete-orphan")
    plot_configuration: Mapped[RecentRunPlotConfiguration] = relationship(back_populates="recent_run", cascade="all, delete-orphan")
    error_log: Mapped[RecentRunErrorLog] = relationship(back_populates="recent_run", cascade="all, delete-orphan")
    run_log: Mapped[RecentRunRunLog] = relationship(back_populates="recent_run", cascade="all, delete-orphan")
    method_and_state: Mapped[RecentRunMethodAndState] = relationship(back_populates="recent_run", cascade="all, delete-orphan")
    archive: Mapped[str | None] = mapped_column()
    archive_filename: Mapped[str | None] = mapped_column()
    method_tags: Mapped[str] = mapped_column()


class PersistedMethodState(BaseModel):
    """ Method state as stored in the database. Line locks are computed by the engine at runtime and not persisted.
        Importantly locking logic doesn't need to be persisted since when the aggregator shows a recent run, then the whole editor is read-only
       """
    started_line_ids: list[str]
    executed_line_ids: list[str]
    injected_line_ids: list[str]
    failed_line_ids: list[str]

    @staticmethod
    def from_model(method_state: MethodState) -> PersistedMethodState:
        return PersistedMethodState(
            started_line_ids=list(method_state.started_line_ids),
            executed_line_ids=list(method_state.executed_line_ids),
            injected_line_ids=list(method_state.injected_line_ids),
            failed_line_ids=list(method_state.failed_line_ids),
        )

    def to_model(self) -> MethodState:
        return MethodState(
            started_line_ids=list(self.started_line_ids),
            executed_line_ids=list(self.executed_line_ids),
            injected_line_ids=list(self.injected_line_ids),
            failed_line_ids=list(self.failed_line_ids),
            content_locked_line_ids=[],
            locked_line_ids=[],
        )


class RecentRunMethodAndState(DBModel):
    __tablename__ = "RecentRunMethodAndStates"
    run_id: Mapped[str] = mapped_column(ForeignKey("RecentRuns.run_id"))
    method: Mapped[Method] = mapped_column(PydanticJSON(Method))
    state: Mapped[PersistedMethodState] = mapped_column(PydanticJSON(PersistedMethodState))
    recent_run: Mapped[RecentRun] = relationship(back_populates="method_and_state")


class RecentRunRunLog(DBModel):
    __tablename__ = "RecentRunRunLogs"
    run_id: Mapped[str] = mapped_column(ForeignKey("RecentRuns.run_id"))
    run_log: Mapped[RunLog] = mapped_column(PydanticJSON(RunLog))
    recent_run: Mapped[RecentRun] = relationship(back_populates="run_log")


class RecentRunErrorLog(DBModel):
    __tablename__ = "RecentRunErrorLogs"
    run_id: Mapped[str] = mapped_column(ForeignKey("RecentRuns.run_id"))
    error_log: Mapped[AggregatedErrorLog] = mapped_column(PydanticJSON(AggregatedErrorLog))
    recent_run: Mapped[RecentRun] = relationship(back_populates="error_log")


class RecentRunPlotConfiguration(DBModel):
    __tablename__ = "RecentRunPlotConfigurations"
    run_id: Mapped[str] = mapped_column(ForeignKey("RecentRuns.run_id"))
    plot_configuration: Mapped[PlotConfiguration] = mapped_column(PydanticJSON(PlotConfiguration))
    recent_run: Mapped[RecentRun] = relationship(back_populates="plot_configuration")


class PlotLogEntryValue(DBModel):
    __tablename__ = "PlotLogEntryValues"
    plot_log_entry_id: Mapped[int] = mapped_column(ForeignKey('PlotLogEntries.id'))
    tick_time: Mapped[float] = mapped_column()
    value_str: Mapped[str | None] = mapped_column()
    value_float: Mapped[float | None] = mapped_column()
    value_int: Mapped[int | None] = mapped_column()

    @property
    def value(self):
        if self.value_int is not None:
            return self.value_int
        if self.value_float is not None:
            return self.value_float
        if self.value_str is not None:
            return self.value_str


ProcessValueValueType = str | float | int | None


class ProcessValueType(StrEnum):
    STRING = auto()
    FLOAT = auto()
    INT = auto()
    CHOICE = auto()
    NONE = auto()


def get_ProcessValueType_from_value(value: ProcessValueValueType) -> ProcessValueType:
    if value is None:
        return ProcessValueType.NONE
    if isinstance(value, str):
        return ProcessValueType.STRING
    elif isinstance(value, int):
        return ProcessValueType.INT
    elif isinstance(value, float):
        return ProcessValueType.FLOAT
    else:
        raise ValueError("Invalid value type: " + type(value).__name__)


class PlotLogEntry(DBModel):
    __tablename__ = "PlotLogEntries"
    name: Mapped[str] = mapped_column()
    values: Mapped[list[PlotLogEntryValue]] = relationship(cascade="all, delete-orphan")
    value_unit: Mapped[str | None] = mapped_column()
    value_type: Mapped[ProcessValueType] = mapped_column()
    plot_log_id: Mapped[int] = mapped_column(ForeignKey('PlotLogs.id'))
    plot_log: Mapped[PlotLog] = relationship()


class PlotLog(DBModel):
    __tablename__ = "PlotLogs"
    engine_id: Mapped[str] = mapped_column()
    run_id: Mapped[str] = mapped_column(ForeignKey("RecentRuns.run_id"))
    entries: Mapped[Dict[str, PlotLogEntry]] = relationship(
        collection_class=attribute_keyed_dict("name"),
        back_populates='plot_log',
        cascade="all, delete-orphan"
    )
    recent_run: Mapped[RecentRun] = relationship(back_populates="plot_log")


# class User(IdLessDBModel):
#     __tablename__ = "Users"
#     id: Mapped[str] = mapped_column(primary_key=True) # uuid from AD or generated if no auth
#     webpush_notification_preferences: Mapped[WebPushNotificationPreferences] = relationship(cascade="all, delete-orphan")
#     webpush_subscriptions: Mapped[list[WebPushSubscription]] = relationship(cascade="all, delete-orphan")

class WebPushNotificationPreferences(DBModel):
    __tablename__ = "WebPushNotificationPreferences"
    user_id: Mapped[str] = mapped_column(unique=True)  # when no auth all users share web push notification preferences with user_id "None"
    user_roles: Mapped[list[str]] = mapped_column(type_=JSON,
                                                  default=[])  # User roles. Update it when change is detected in openpectus.aggregator.routes.auth
    scope: Mapped[NotificationScope] = mapped_column()
    topics: Mapped[list[NotificationTopic]] = mapped_column(type_=JSON, default=[])
    process_units: Mapped[list[str]] = mapped_column(type_=JSON, default=[])
    webpush_subscriptions: Mapped[list[WebPushSubscription]] = relationship(back_populates="webpush_notification_preferences",
                                                                            cascade="all, delete-orphan")


class WebPushSubscription(DBModel):
    __tablename__ = "WebPushSubscriptions"
    user_id: Mapped[str] = mapped_column(ForeignKey('WebPushNotificationPreferences.user_id'))  # when no auth user_id is "None"
    endpoint: Mapped[str] = mapped_column()
    auth: Mapped[str] = mapped_column()
    p256dh: Mapped[str] = mapped_column()
    webpush_notification_preferences: Mapped[WebPushNotificationPreferences] = relationship(back_populates="webpush_subscriptions")


class PersistedMethod(DBModel):
    __tablename__ = "PersistedMethods"
    tags: Mapped[str] = mapped_column()
    save_timestamp: Mapped[datetime] = mapped_column(TZDateTime)
    method_content: Mapped[str] = mapped_column()
    process_unit_name: Mapped[str] = mapped_column()
    required_roles: Mapped[set[str]] = mapped_column(type_=JSON, default=[])

    @staticmethod
    def from_model(persisted_method: agg_mdl.PersistedMethod) -> PersistedMethod:
        return PersistedMethod(
            tags=persisted_method.tags,
            save_timestamp=persisted_method.save_timestamp,
            method_content=persisted_method.method_content,
            process_unit_name=persisted_method.process_unit_name,
            required_roles=persisted_method.required_roles,
        )

    def to_model(self) -> agg_mdl.PersistedMethod:
        return agg_mdl.PersistedMethod(
            id=self.id,
            tags=self.tags,
            save_timestamp=self.save_timestamp,
            method_content=self.method_content,
            process_unit_name=self.process_unit_name,
            required_roles=self.required_roles,
        )

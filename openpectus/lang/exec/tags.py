from __future__ import annotations

from dataclasses import asdict, dataclass, field
import time
from enum import StrEnum, auto
from typing import Any, Callable, Iterable, Literal, Set
import decimal

from mashumaro import pass_through
from mashumaro.mixins.json import DataClassJSONMixin

from openpectus.lang.exec.elementstate import ElementKey, ElementState, HasElementState
from openpectus.lang.exec.events import EventListener
from openpectus.lang.exec.units import convert_value_to_unit, is_supported_unit


# Represents tag API towards interpreter

class SystemTagName(StrEnum):
    BASE = "Base"
    RUN_COUNTER = "Run Counter"
    BLOCK = "Block"
    BLOCK_TIME = "Block Time"
    SCOPE_TIME = "Scope Time"
    PROCESS_TIME = "Process Time"
    RUN_TIME = "Run Time"
    CLOCK = "Clock"
    SYSTEM_STATE = "System State"
    METHOD_STATUS = "Method Status"
    CONNECTION_STATUS = "Connection Status"
    RUN_ID = "Run Id"
    BATCH_NAME = "Batch Name"
    MARK = "Mark"
    ARCHIVER = "Archive filename"

    # these tags are only present if defined in uod.
    BLOCK_VOLUME = "Block Volume"
    ACCUMULATED_VOLUME = "Accumulated Volume"
    BLOCK_CV = "Block CV"
    ACCUMULATED_CV = "Accumulated CV"

    @staticmethod
    def has_value(value: str):
        """ Determine if enum has this string value defined. Case sensitive. """
        return value in SystemTagName.__members__.values()


TagValueType = decimal.Decimal | int | float | str | None
""" Represents the types of tag values """

TagFormatFunction = Callable[[Any], str]
""" Represents a function that is used to format tag values for display """


def format_time_as_clock(value: float) -> str:
    import datetime
    date = datetime.datetime.fromtimestamp(value, datetime.UTC)
    tm = date.time()
    return f"{tm.hour:02}:{tm.minute:02}:{tm.second:02}"

def difference_abs_close(a: float | decimal.Decimal, b: float | decimal.Decimal, magnitude: int) -> bool:
    if (isinstance(a, float) and isinstance(b, float)) or (isinstance(a, decimal.Decimal) and isinstance(b, decimal.Decimal)):
        diff = abs(a-b)  # pyright: ignore[reportOperatorIssue]
        return diff <= 10 ** -magnitude
    else:
        return False

def difference_rel_close(a: float | decimal.Decimal, b: float | decimal.Decimal, percentage: float) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        diff = abs(a-b)
        scale = max(abs(a), abs(b))
        return diff <= (percentage / 100) * scale
    elif isinstance(a, decimal.Decimal) and isinstance(b, decimal.Decimal):
        diff = abs(a-b)
        scale = max(abs(a), abs(b))
        return diff <= (decimal.Decimal(percentage) / 100) * scale
    else:
        return False
class ChangeListener:
    """ Collects named changes. Used by engine to track tag changes """

    def __init__(self) -> None:
        self._changes: Set[str] = set()

    def __str__(self) -> str:
        return f'{self.__class__.__name__}(_changes="{self._changes}")'

    def notify_change(self, elm: str):
        self._changes.add(elm)

    def clear_changes(self):
        self._changes.clear()

    @property
    def changes(self) -> list[str]:
        return list(self._changes)


class ChangeSubject:
    """ Inherit to support change notification. Used by engine to track tag changes. """

    def __init__(self) -> None:
        super(ChangeSubject, self).__init__()

        self._listeners: list[ChangeListener] = []

    def __str__(self) -> str:
        listeners = [str(listener) for listener in self._listeners]
        return f'{self.__class__.__name__}(_listeners="{listeners}")'

    def add_listener(self, listener: ChangeListener):
        self._listeners.append(listener)

    def notify_listeners(self, elm: str):
        for listener in self._listeners:
            listener.notify_change(elm)

    def clear_listeners(self):
        # for listener in self._listeners:
        #     listener.clear_changes()
        self._listeners.clear()


# seems only relevant in hw interface
class TagDirection(StrEnum):
    """ Specifies whether a tag is read from or written to hardware and whether is can be changed in UI.

    Direction of the tag is in relation to the physical IO. Sensors are regarded as inputs and
    actuators as outputs. Derived values are regarded as NA.
    """
    Input = auto()
    """ Tag is read from hardware, e.g. a sensor """
    Output = auto()
    """ Tag is written to hardware, e.g. an actuator """
    NA = auto()
    """ Tag is calculated/derived and neither read from or written to hw. """
    Unspecified = auto()


class Unset:
    """ Used to specify that a value has not been set.

    Used for nullable values to distinguish between being set to None and not being set.
    """
    pass

    def __str__(self) -> str:
        return f'{self.__class__.__name__}()'


class Tag(ChangeSubject, EventListener, HasElementState):
    """ Base class for tags. Most tags do not need their own class but can just use this class.

    Supports change tracking which is used by engine to detect changes between reads of hardware values.

    Supports lifetime notification events that are automatically invoked by the engine.

    Supports masking the actual value with a simulated value.

    Supports loading and saving state to support live-edit and crash recovery.

    Note: We don't use 'cooperative multiple inheritance', because it gets too complex to do it correctly in
    derived classes (see https://stackoverflow.com/a/50465583). Instead, Tag and its base classes handle the
    particulars, leaving it simple custom tags that devire from Tag.

    See a full example for a custom Tag class in the HasElementState doc-string.
    """

    def __init__(
            self,
            name: str,
            tick_time: float | None = None,
            value: TagValueType = None,
            unit: str | None = None,
            direction: TagDirection = TagDirection.NA,
            format_fn: TagFormatFunction | None = None,
    ) -> None:
        super(Tag, self).__init__()

        assert name is not None
        assert name != ""
        assert isinstance(name, str)  # this includes StrEnum which is useful

        if unit is not None:
            if not isinstance(unit, str):
                raise ValueError("unit must be None or a string")
            elif not is_supported_unit(unit):
                raise ValueError(f"Invalid unit '{unit}'")

        self.name: str = name
        self.tick_time = tick_time or time.time()
        self.value: TagValueType = value  # Do we need default also? sometimes it is used as safe but are the other uses?
        self.unit: str | None = unit
        self.choices: list[str] | None = None
        self.direction: TagDirection = direction
        self.format_fn = format_fn
        self.simulated_value: TagValueType = None
        self.simulated: bool = False

    def __str__(self) -> str:
        if self.simulated:
            return f'{self.__class__.__name__}(name="{self.name}", value="{self.value}")'
        else:
            return (f'{self.__class__.__name__}(name="{self.name}", value="{self.value}", ' +
                    f'simulated_value="{self.simulated_value}")')

    def as_readonly(self) -> TagValue:
        """ Convert the value to a readonly and immutable TagValue instance """
        value_formatted = None if self.format_fn is None else self.format_fn(self.get_value())
        value = self.simulated_value if self.simulated else self.value
        return TagValue(self.name, self.tick_time, value, value_formatted, self.unit, self.direction, self.simulated)

    def set_value(self, val: TagValueType, tick_time: float) -> None:
        if val != self.value:
            self.value = val
            self.tick_time = tick_time
            self.notify_listeners(self.name)

    def set_value_and_unit(self, val: TagValueType, unit: str, tick_time: float) -> None:
        """ Set a new value by converting the provided value and unit into the the unit of the tag. """
        if not isinstance(val, (int, float, decimal.Decimal)):
            raise ValueError(f"Cannot set unit for a non-numeric value {val} of type {type(val).__name__}")
        if self.unit is None:
            raise ValueError("Cannot change unit on a tag with no unit")
        val = convert_value_to_unit(val, unit, self.unit)
        self.set_value(val, tick_time)

    def simulate_value_and_unit(self, val: TagValueType, unit: str, tick_time: float) -> None:
        """ Set a simulated value by converting the provided value and unit into the the unit of the tag. """
        self.simulated = True
        if not isinstance(val, (int, float, decimal.Decimal)):
            raise ValueError(f"Cannot set unit for a non-numeric value {val} of type {type(val).__name__}")
        if self.unit is None:
            raise ValueError("Cannot change unit on a tag with no unit")
        val = convert_value_to_unit(val, unit, self.unit)
        if val != self.simulated_value:
            self.simulated_value = val
            self.tick_time = tick_time
            self.notify_listeners(self.name)

    def simulate_value(self, val: TagValueType, tick_time: float):
        self.simulated = True
        if val != self.simulated_value:
            self.simulated_value = val
            self.tick_time = tick_time
            self.notify_listeners(self.name)

    def stop_simulation(self):
        self.simulated = False
        self.simulated_value = None
        if self.value != self.simulated_value:
            self.notify_listeners(self.name)

    def get_value(self):
        return self.simulated_value if self.simulated else self.value

    def as_number(self) -> int | float:
        value = self.simulated_value if self.simulated else self.value
        if not isinstance(value, (int, float)):
            raise ValueError(
                f"Value is not numerical: '{value}' has type '{type(value).__name__}' tag: '{self.name}'")
        return value

    def as_float(self) -> float:
        value = self.simulated_value if self.simulated else self.value
        if not isinstance(value, (float,)):
            raise ValueError(
                f"Value is not a float: '{value}' has type '{type(value).__name__}' tag: '{self.name}'")
        return value

    def archive(self) -> str | None:
        """ The value to write to archive or None to skip that tag from archival """
        value = self.simulated_value if self.simulated else self.value
        if value is None:
            return ""
        elif isinstance(value, float):
            return f"{self.as_float():0.5f}"
        else:
            return str(value)

    def on_stop(self):
        if self.simulated:
            self.stop_simulation()
        return super().on_stop()

    def with_builder(self, builder):
        builder.with_tag(self)
        return self

    @property
    def element_key(self) -> ElementKey:
        return ElementKey(namespace="tags", element_id=self.name)

    def apply_state(self, state: ElementState):
        # consider whether any general Tag state should be used
        pass

    def extract_state(self) -> ElementState:
        state = self.element_key.create_element_state()
        # consider whether any general Tag state should be used
        return state


class TagCollection(ChangeSubject, ChangeListener, Iterable[Tag]):
    """ Represents a  name/tag dictionary. """

    def __init__(self, tags: Iterable[Tag] | None = None) -> None:
        super().__init__()
        self.tags: dict[str, Tag] = {}
        if tags is not None:
            for tag in tags:
                self.add(tag, exist_ok=False)

    def __str__(self) -> str:
        values = [str(value) for value in self.tags.values()]
        return f'{self.__class__.__name__}(tags={values})'

    def as_readonly(self) -> TagValueCollection:
        return TagValueCollection.create([t.as_readonly() for t in self.tags.values()])

    # propagate tag changes to collection changes
    def notify_change(self, elm: str):
        self.notify_listeners(elm)

    @property
    def names(self) -> list[str]:
        """ Return the tag names """
        return list(self.tags.keys())

    def __iter__(self):
        yield from self.tags.values()

    def __getitem__(self, tag_name: str) -> Tag:
        return self.tags[tag_name]

    def __len__(self) -> int:
        return len(self.tags)

    def get(self, tag_name: str) -> Tag:
        if tag_name is None or tag_name.strip() == '':
            raise ValueError("tag_name is None or empty")
        if tag_name not in self.tags.keys():
            raise ValueError(f"Tag name {tag_name} not found")
        return self[tag_name]

    def add(self, tag: Tag, exist_ok: bool = True):
        """ Add tag to collection. If tag name already exists and exist_ok is False, a ValueError is raised. """
        if tag is None:
            raise ValueError("tag is None")
        if tag.name is None or tag.name.strip() == '':
            raise ValueError("tag name is None or empty")
        if tag.name in self.tags.keys() and not exist_ok:
            raise ValueError(f"A tag named {tag.name} already exists")

        self.tags[str(tag.name)] = tag
        tag.add_listener(self)

    def with_tag(self, tag: Tag):
        self.add(tag)
        return self

    def has(self, tag_name: str) -> bool:
        if tag_name is None or tag_name.strip() == '':
            raise ValueError("tag_name is None or empty")
        return tag_name in self.tags.keys()

    def get_value_or_default(self, tag_name) -> TagValueType:
        if not self.has(tag_name):
            return None
        return self.tags[tag_name].get_value()

    def merge_with(self, other: TagCollection) -> TagCollection:
        """ Returns a new TagCollection with the combined tags of both collections.

        Tag instances are kept so tag values are shared between the three collections.

        In case of duplicate tag names, tags from other collection are used.
        """
        tags = TagCollection()
        for tag in self.tags.values():
            tags.add(tag)
        for tag in other.tags.values():
            tags.add(tag)
        return tags


@dataclass
class TagValue(DataClassJSONMixin):
    """ Read-only and immutable representation of a tag value. """

    name: str
    tick_time: float = 0.0
    value: TagValueType = field(
        default=None,
        metadata={
            "serialize": pass_through,
            "deserialize": pass_through,
        }
    )
    value_formatted: str | None = None
    unit: str | None = None
    direction: TagDirection = TagDirection.Unspecified
    simulated: bool | None = None

    @classmethod
    def __pre_deserialize__(cls, data: dict[str, Any]) -> dict[str, Any]:
        if "d" not in data:
            raise ValueError("Cannot deserialize without a discriminator")
        discriminator = data["d"]
        if discriminator == "NoneType":
            pass
        elif discriminator == "str":
            pass
        elif discriminator == "int":
            pass
        elif discriminator == "float":
            pass
        elif discriminator == "Decimal":
            data["value"] = decimal.Decimal(data["value"])
        else:
            raise ValueError(f"Unknown TagValue discriminator value: '{data["value"]}'")
        return data

    @classmethod
    def __post_deserialize__(cls, obj: TagValue) -> TagValue:
        #obj.value = max(0, min(100, obj.value))
        return obj

    def __pre_serialize__(self) -> TagValue:
        return self

    def __post_serialize__(self, data: dict[str, Any]) -> dict[str, Any]:
        discriminator = str(type(self.value).__name__)
        if discriminator == "SystemStateEnum":
            discriminator = "str"
        data["d"] = discriminator
        if discriminator == "Decimal":
            data["value"] = str(data["value"])
        return data

    def __str__(self) -> str:
        return f'{self.__class__.__name__}(name="{self.name}", value="{self.value}", value_type="{type(self.value).__name__}")'

    def clone(self) -> TagValue:
        return TagValue(
            name=self.name, tick_time=self.tick_time, value=self.value, value_formatted=self.value_formatted,
            unit=self.unit, direction=self.direction, simulated=self.simulated)

    def __eq__(self, value: object) -> bool:
        if not isinstance(value, TagValue):
            return False
        if value is self:
            return True
        if self.name != value.name or self.tick_time != value.tick_time or self.unit != value.unit \
                or self.direction != value.direction or self.simulated != value.simulated:
            return False

        # check whether the only difference is a rounding error
        if self.value is None or isinstance(self.value, (int, str)):
            return self.value == value.value  # no rounding error possible for None, int and str
        if value.value is None or isinstance(value.value, (int, str)):
            return False  # same for value

        # value is identical except for numerical difference in a float or Decimal
        # if the relative difference is less than 1ppm we consider the values equal
        if difference_rel_close(self.value, value.value, 0.0001):
            return True
        return False

@dataclass
class TagValueCollection(Iterable[TagValue]):
    """ Represents a read-only and immutable dictionary of tag values. """

    _tag_values: dict[str, TagValue] = field(default_factory=dict)

    @staticmethod
    def empty() -> TagValueCollection:
        return TagValueCollection()

    @staticmethod
    def create(values: Iterable[TagValue]) -> TagValueCollection:
        coll = TagValueCollection()
        for v in values:
            coll._add(v)
        return coll

    def __str__(self) -> str:
        values = [str(value) for value in self._tag_values.values()]
        return f'{self.__class__.__name__}(_tag_values={values})'

    @property
    def names(self) -> list[str]:
        """ Return the tag names """
        return list(self._tag_values.keys())

    def get(self, tag_name: str) -> TagValue:
        if tag_name is None or tag_name.strip() == '':
            raise ValueError("tag_name is None or empty")
        if tag_name not in self._tag_values.keys():
            raise ValueError(f"Tag name {tag_name} not found")
        return self[tag_name]

    def has(self, tag_name: str) -> bool:
        if tag_name is None or tag_name.strip() == '':
            raise ValueError("tag_name is None or empty")
        return tag_name in self._tag_values.keys()

    def _add(self, tag_value: TagValue):
        self._tag_values[tag_value.name] = tag_value

    def __iter__(self):
        yield from self._tag_values.values()

    def __getitem__(self, tag_name: str) -> TagValue:
        return self._tag_values[tag_name]

    def __len__(self) -> int:
        return len(self._tag_values)

    # TODO remove - seems unused
    def to_list(self) -> list[TagValue]:
        return [v for v in self._tag_values.values()]

    def clone(self) -> TagValueCollection:
        return TagValueCollection.create([v.clone() for v in self])


def create_system_tags() -> "TagCollection":
    return TagCollection([
        Tag(SystemTagName.BASE, value="min"),  # note special value "min" and no unit
        Tag(SystemTagName.RUN_COUNTER, value=0),
        Tag(SystemTagName.BLOCK, value=None),
        Tag(SystemTagName.PROCESS_TIME, value=0.0, unit="s", format_fn=format_time_as_clock),
        Tag(SystemTagName.RUN_TIME, value=0.0, unit="s", format_fn=format_time_as_clock),
        Tag(SystemTagName.CLOCK, value=0.0, unit="s", format_fn=format_time_as_clock),
        Tag(SystemTagName.SYSTEM_STATE, value="Stopped"),
        Tag(SystemTagName.METHOD_STATUS, value="OK"),
        Tag(SystemTagName.CONNECTION_STATUS, value="Disconnected"),
        Tag(SystemTagName.RUN_ID, value=None),
    ])

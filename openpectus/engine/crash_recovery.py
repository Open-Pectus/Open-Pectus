from __future__ import annotations
import copy
from dataclasses import (
    asdict, dataclass, field, fields, is_dataclass,
    _FIELDS,  # pyright: ignore[reportAttributeAccessIssue]
    _ATOMIC_TYPES,  # pyright: ignore[reportAttributeAccessIssue]
    _is_dataclass_instance  # pyright: ignore[reportAttributeAccessIssue]
)
from datetime import datetime
import json
import logging
from pathlib import Path
from typing import Any, Protocol, TypedDict, get_args, get_origin, get_type_hints
from types import UnionType

import cutie
from mashumaro.mixins.json import DataClassJSONMixin

from openpectus.lang.exec.events import EventEmitter, EventListener
from openpectus.lang.exec.interpreter_models import InterpreterState
from openpectus.lang.exec.runlog import RuntimeInfo
from openpectus.lang.model.ast import NullNode


logger = logging.getLogger(__name__)

CRASH_FILE_EXT = ".crash"
dc_types: dict[str, Any] | None = None


def get_crash_file_path(run_id: str, dir_path: Path) -> Path:
    filename = run_id + CRASH_FILE_EXT
    return dir_path / filename

def get_generic_type_args(type_exp: str) -> list[str]:  # noqa: C901
    if type_exp is None:
        raise TypeError("type_exp must not be None")
    if type_exp.strip() == "":
        raise ValueError("type_exp must be a non-empty value")
    if type_exp.strip() != type_exp:
        raise ValueError("type_exp must be stripped of whitespace")
    if not ("[" in type_exp and "]" in type_exp):
        return []

    if type_exp.startswith("list"):
        if not type_exp.startswith("list["):
            raise ValueError(f"Invalid generic list type expression: {type_exp}")
        if not type_exp.endswith("]"):
            raise ValueError(f"Invalid generic list type expression: {type_exp}")
        start, end = type_exp.index("[") + 1 , len(type_exp) - 1
        if end < start + 1:
            raise ValueError(f"Invalid generic list type expression: {type_exp}")
        inner_type_exp = type_exp[start: end].strip()
        if inner_type_exp == "":
            raise ValueError(f"Invalid generic list type expression: {type_exp}")
        return [inner_type_exp]

    if type_exp.startswith("dict"):
        if not type_exp.endswith("]"):
            raise ValueError(f"Invalid generic dict type expression: {type_exp}")
        start, end = type_exp.index("[") + 1 , len(type_exp) - 1
        inner_type_exp = type_exp[start: end]
        inner_type_exp = inner_type_exp.strip()
        if not inner_type_exp.startswith("str"):
            raise ValueError(f"Invalid generic dict type expression: {type_exp}. Key type must be 'str'")
        if len(inner_type_exp) < 5:
            raise ValueError(f"Invalid generic dict type expression: {type_exp}. Values type missing")
        try:
            comma_inx = inner_type_exp.index(",", 3)
        except ValueError:
            raise ValueError(f"Invalid generic dict type expression: {type_exp}. Values type missing")

        if comma_inx + 1 >= len(inner_type_exp):
            raise ValueError(f"Invalid generic dict type expression: {type_exp}. Values type missing")
        values_type = inner_type_exp[comma_inx + 1:]
        if values_type.strip() == "":
            raise ValueError(f"Invalid generic dict type expression: {type_exp}. Values type missing")

        return ["str", values_type.strip()]

    return []




@dataclass
class CrashInfo(DataClassJSONMixin):
    """ Represents the information collected in case of an Engine crash. It is persisted as a _crash file_. """
    # for presentation while choosing recovery file
    uod_name: str
    started_iso: str
    crashed_iso: str
    error_message: str | None

    # for engine
    uod_filename: str
    tick_number: int
    run_id: str

    # for interpreter
    interpreter_state: InterpreterState
    runtime_info: RuntimeInfo

    def compare_to(self, other: CrashInfo) -> bool:
        def compare(a, b) -> bool:
            if a == b:
                return True
            if _is_dataclass_instance(a) :
                if asdict(a) == asdict(b):
                    return True
            return False

        def compare_dataclass_shallow(a, b):
            if not _is_dataclass_instance(a):
                logger.error(f"a is not a dataclass but {type(a)}")
                raise ValueError(f"a must be a dataclass, not {type(a)}")
            if not _is_dataclass_instance(b):
                logger.error(f"b is not a dataclass but {type(b)}")
                raise ValueError(f"a must be a dataclass, not {type(b)}")
            if not a.__class__  == b.__class__:
                logger.error(f"a and b have different classes?!? {a.__class__} vs {b.__class__}")
                raise ValueError(f"a and b have different classes?!? {a.__class__} vs {b.__class__}")

            _fields = fields(a)
            for f in _fields:
                f_val_a = getattr(a, f.name)
                f_val_b = getattr(b, f.name)
                if not compare(f_val_a, f_val_b):
                    logger.info(f"field {f.name} differs:\n\t{f_val_a}\n\t{f_val_b}")

        if compare(self, other):
            return True
        logger.info("CrashInfo objects are not equal")
        if not compare(self.interpreter_state, other.interpreter_state):
            logger.info("interpreter_state differs")
            compare_dataclass_shallow(self.interpreter_state, other.interpreter_state)

        if not compare(self.runtime_info, other.runtime_info):
            logger.info("runtime_info differs")
            for r1, r2 in zip(self.runtime_info.records, other.runtime_info.records):
                compare_dataclass_shallow(r1, r2)
                if not compare(r1, r2):
                    logger.info(f"Records differ:\n\t{r1}\n\t{r2}")

            if not compare(self.runtime_info._null_node_map, other.runtime_info._null_node_map):
                logger.info("_null_node_map differs")
                for k, v in self.runtime_info._null_node_map.items():
                    if k not in other.runtime_info._null_node_map:
                        logger.info(f"Key {k} missing")
                    elif not compare(v, other.runtime_info._null_node_map[k]):
                        logger.info(f"Value for key {k} differs,\n\t{v}\nvs\n\t{other.runtime_info._null_node_map[k]}")

            if not compare(self.runtime_info._instance_record_map, other.runtime_info._instance_record_map):
                logger.info("_instance_record_map differs")
            if not compare(self.runtime_info._node_record_map, other.runtime_info._node_record_map):
                logger.info("_node_record_map differs")
            if not compare(self.runtime_info._injected_node_map, other.runtime_info._injected_node_map):
                logger.info("_injected_node_map differs")

        compare_dataclass_shallow(self, other)
        return False

    @property
    def text_line(self) -> str:
        """ Returns the text to show in the cli menu when selecting a crash file """
        # line break would look nice but that breaks cutie.select()
        # it may be possible by splitting up lines into a primary line followed by "detail" lines that are treated as captions
        return f"Name: {self.uod_name} | Started: {self.started_iso} | Crashed: {self.crashed_iso} | Error: {self.error_message}"

    def get_filepath(self, dir_path: Path) -> Path:
        return get_crash_file_path(self.run_id, dir_path)

    def save_old(self, dir_path: Path):
        file_path = self.get_filepath(dir_path)
        with file_path.open("wt") as file:
            dct = CrashInfo._serialize(self)
            json.dump(dct, file, indent=4)
            logger.info(f"Crash file saved to path '{file_path!s}'")

    @staticmethod
    def _serialize(obj: Any) -> dict[str, Any]:  # noqa C901        
        dict_factory = dict

        def _asdict_inner_skip(obj):
            return _asdict_inner(obj, skip_to_crash_json=True)

        def _asdict_inner(obj, skip_to_crash_json=False):
            # modified dataclasses._asdict_inner to allow serialization override via a to_json(self) -> dict[str, Any] method on dataclasses
            obj_type = type(obj)
            if obj_type in _ATOMIC_TYPES:
                return obj
            elif not skip_to_crash_json and hasattr(obj_type, "to_crash_json"):
                # classes can define
                #     def to_crash_json(self, serialize_fn) -> dict[str, Any]:
                #         ...
                # to customize/preprocess serialization
                return obj.to_crash_json(_asdict_inner_skip)
            elif hasattr(obj_type, _FIELDS):
                # dataclass instance: fast path for the common case
                if dict_factory is dict:
                    return {
                        f.name: _asdict_inner(getattr(obj, f.name))
                        for f in fields(obj)
                    }
                else:
                    return dict_factory([
                        (f.name, _asdict_inner(getattr(obj, f.name)))
                        for f in fields(obj)
                    ])
            # handle the builtin types first for speed; subclasses handled below
            elif obj_type is list:
                return [_asdict_inner(v) for v in obj]
            elif obj_type is dict:
                return {
                    _asdict_inner(k): _asdict_inner(v)
                    for k, v in obj.items()
                }
            elif obj_type is tuple:
                return tuple([_asdict_inner(v) for v in obj])
            elif issubclass(obj_type, dict):
                if hasattr(obj_type, 'default_factory'):
                    # obj is a defaultdict, which has a different constructor from
                    # dict as it requires the default_factory as its first arg.
                    result = obj_type(obj.default_factory)
                    for k, v in obj.items():
                        result[_asdict_inner(k)] = _asdict_inner(v)
                    return result
                return obj_type((_asdict_inner(k),
                                _asdict_inner(v))
                                for k, v in obj.items())
            elif issubclass(obj_type, list):
                # Assume we can create an object of this type by passing in a
                # generator
                return obj_type(_asdict_inner(v) for v in obj)
            else:
                return copy.deepcopy(obj)

        return _asdict_inner(obj)  # pyright: ignore[reportReturnType]

    @staticmethod
    def _get_contained_dataclass_types() -> dict[str, Any]:  # noqa: C901
        type_map: dict[str, Any] = {}

        def add_nested_types(cls):
            type_hints: dict[str, Any] = {}
            origin_type: Any = None

            try:
                type_hints = get_type_hints(cls)
            except TypeError:
                # types like list[T], dict[K, V], and Str | None are not supported by get_type_hints() 
                # but can be handled using origin type (list in this case)
                origin_type = get_origin(cls)

            if is_dataclass(cls):
                cls_name = cls.__qualname__
                if cls_name not in type_map:
                    type_map[cls_name] = cls

                for f in fields(cls):
                    if isinstance(f.type, str):
                        type_hint = type_hints.get(f.name)
                        if type_hint is not None:
                            add_nested_types(type_hint)
                    else:
                        logger.warning(f"Field {f.name} has non-string type: {f.type} in class {cls}")

            else:
                if origin_type in [list, dict, UnionType]:  # handle property of type list[SomeDataclass]
                    type_args = get_args(cls)
                    for type_arg in type_args:
                        if is_dataclass(type_arg):
                            add_nested_types(type_arg)

        add_nested_types(CrashInfo)
        return type_map

    @staticmethod
    def _deserialize(field_type: Any, val: Any) -> Any:
        global dc_types
        if dc_types is None:
            dc_types = CrashInfo._get_contained_dataclass_types()

        def _deserialize_inner(field_type: str, val: Any) -> Any:
            assert dc_types is not None
            if field_type is None:
                raise TypeError("field_type must be not-None")
            elif field_type == "None":
                return None
            if val is None:
                return None
            if not isinstance(field_type, str):
                raise NotImplementedError
                logger.warning(f"field type has non-string type: {type(field_type)} for value: {val}")

            if field_type in dc_types:
                dc = dc_types[field_type]
                assert is_dataclass(dc)
                assert isinstance(val, dict)
                typed_dict: dict[str, Any] = {}
                for f in fields(dc):
                    if hasattr(val, "to_json"):
                        typed_dict[f.name] = CrashInfo._deserialize(f.type, val[f.name])
                    else:
                        typed_dict[f.name] = CrashInfo._deserialize(f.type, val[f.name])
                return dc(**typed_dict)  # type: ignore
            if field_type == "list":
                raise NotImplementedError

            if field_type.startswith("list"):
                type_args = get_generic_type_args(field_type)
                assert len(type_args) == 1
                assert isinstance(val, list)
                return [CrashInfo._deserialize(type_args[0], elm) for elm in val]

            if field_type.startswith("dict"):
                type_args = get_generic_type_args(field_type)
                assert len(type_args) == 2
                assert type_args[0] == "str"
                assert isinstance(val, dict)
                return {k: CrashInfo._deserialize(type_args[1], v) for k, v in val.items()}

            # if field_type == 'list[ParserMethodLine]':
            #     assert isinstance(val, list)
            #     typed_vals = []
            #     for list_val in val:
            #         typed_vals.append(CrashInfo._deserialize("ParserMethodLine", list_val))
            #     return typed_vals

            # TODO handle other lists and dict
            
            if isinstance(val, dict) and "_type" in val and val["_type"] == "NullNode":
                return NullNode.from_crash_json(val)
            return val

        return _deserialize_inner(field_type, val)

    @staticmethod
    def load_old(file_path: Path) -> CrashInfo:
        with file_path.open() as file:
            raw_dict: dict[str, Any] = json.load(file)
            return CrashInfo._deserialize(CrashInfo.__qualname__, raw_dict)

    @staticmethod
    def load(file_path: Path) -> CrashInfo:
        with file_path.open() as file:
            raw_dict: dict[str, Any] = json.load(file)
            crash_info = CrashInfo.from_dict(raw_dict)
            return crash_info

    def save(self, dir_path: Path):
        file_path = self.get_filepath(dir_path)
        with file_path.open("wt") as file:
            raw_dict = self.to_dict()
            json.dump(raw_dict, file, indent=4)
            logger.info(f"Crash file saved to path '{file_path!s}'")

class CrashEngine(Protocol):
    """ Defines the needed Engine functionality for crash recovery. """
    def collect_crash_info(self, exception: Exception) -> CrashInfo | None:
        ...

    # @property
    # def tick_number(self) -> int:
    #     ...

    def get_run_id(self) -> str | None:
        ...


class CrashRecovery(EventListener):
    """ Manages `Crash Recovery` for the Open Pectus Engine. This means writing engine state to the file system if the engine shuts down
    unexpectedly during a Run and allowing to continue the Run at a later time.

    Note: `Crash Recovery` is about the Open Pectus Engine and handling unexpected errors and shutdown of the engine. It is
    not to be confusesd with `Error Recovery` which deals with network failures and recovery of Engine-to-Aggregator connections. """
    def __init__(self, crash_recovery_arg: str | None) -> None:
        self.enabled = False
        self.crash_dir_path: Path | None = None
        self.selected_crash_file: CrashInfo | None = None
        self._init_from_arg(crash_recovery_arg)
        self._resumed_run_id: str | None = None
        self._emitter: EventEmitter | None = None

    def _init_from_arg(self, crash_recovery_arg: str | None):
        if crash_recovery_arg is None or crash_recovery_arg.strip() == "":
            logger.info("Crash recovery is disabled")
        else:
            path = Path(crash_recovery_arg)
            if path.exists():
                if not path.is_dir():
                    raise FileExistsError(f"The crash recovery path '{self.crash_dir_path}' must be a directory, not a file.")
                self.enabled = True
                self.crash_dir_path = Path(crash_recovery_arg)
                logger.info(f"Crash recovery enabled using path '{self.crash_dir_path}'")
            else:
                raise FileNotFoundError(
                    f"Crash recovery cannot be enabled using the directory path '{crash_recovery_arg}'. The directory does not exist.")

    def handle_crash(self, engine: CrashEngine | None, exception: Exception):
        """ Write crash recovery file for the given Engine crash (unhandled exception) """
        if not self.enabled:
            logger.info("Crash recovery is disabled, no crash file will be created")
            return

        assert self.crash_dir_path is not None

        if engine is None:
            logger.warning("Engine is None, can't create crash file")
            return
        run_id = engine.get_run_id()
        if run_id is None:
            logger.info("No active run, skip saving crash file")
            return

        crash_file = engine.collect_crash_info(exception)
        if crash_file is not None:
            try:
                crash_file.save(self.crash_dir_path)
                logger.info("Crash file saved")
            except Exception:
                logger.exception("Crash file save failed with exception")
        else:
            logger.warning("Crash file could not be created")

    def has_crash_files(self) -> bool:
        if not self.enabled:
            return False
        return any(self._list_crash_file_paths())

    def get_recovery_file_from_path(self, crash_recovery_file_arg: str) -> CrashInfo | None:
        file_path = Path(crash_recovery_file_arg)
        if not file_path.exists():
            logger.error(f"Crash file not found: {file_path!s}")
            return None
        try:
            crash_file = CrashInfo.load(file_path)
            return crash_file
        except json.JSONDecodeError:
            logger.exception(f"Failed to decode CrashInfo from path: {file_path!s}")
            return None
        except Exception:
            logger.exception(f"Failed to load CrashInfo from path: {file_path!s}")
            return None

    def show_and_await_selection(self) -> bool:
        """ Show UI to select crash recovery options and waits until user has either made valid recovery selections (returns True)
        or cancelled recovery (returns False).

        Any selections made are stored internally and used by create_crash_recovery_engine()"""

        recovery_files = self.list_recovery_files()
        limit = 2
        total = len(recovery_files)
        if total > limit:
            recovery_files.sort(key=lambda cf: cf.started_iso, reverse=True)  # sort by started, newest first
            recovery_files = recovery_files[0: limit]
            logger.warning(f"The are too many recovery files to display ({total}). Only the {limit} most recent files are shown.")
            logger.warning(f"Consider deleting old files from the {self.crash_dir_path} directory.")
        file_lines = [f.text_line for f in recovery_files]

        print()
        print("A failed Open Pectus Engine run has been detected. Please choose whether to resume or start normally.")
        #print("One or more crash files from Open Pectus Engine detected. Please choose whether to resume or start normally.")
        print()
        # Note: question text + yes/no text must fit on a line, otherwise the display gets weird and unreadable
        try:
            answer = cutie.prompt_yes_or_no(
                question="Resume a failed run?",
                yes_text="Yes, let me select a recovery file",
                no_text="No, start Engine normally",
                default_is_yes=True
            )
            if answer is None or not answer:
                print("Recovery aborted")
                return False
        except KeyboardInterrupt as ki:
            logger.warning(f"KeyboardInterrupt: {ki}")

        print("Please select a crash file to start Open Pectus Engine in recovery mode.")
        print()

        ui_lines = [
            "------------------- Crash files -------------------",
            *file_lines,
            "---------------------------------------------------",
            "Skip recovery and start Engine normally",
            "---------------------------------------------------",
        ]
        len_captions = len(file_lines)
        inx_option_start = 1
        inx_option_end = inx_option_start + len_captions - 1
        inx_selected_default = inx_option_start
        inx_cancel = len(ui_lines) - 2

        captions = [0, inx_cancel-1, inx_cancel+1]
        selected_index = cutie.select(ui_lines, caption_indices=captions, selected_index=inx_selected_default)
        line = ui_lines[selected_index]
        if selected_index in range(inx_option_start, inx_option_end + 1):
            logger.debug(f"Recovery option: {line} with index {selected_index} was selected")
            self.selected_crash_file = recovery_files[selected_index - inx_option_start]
            return True
        elif selected_index == inx_cancel:
            logger.debug("Cancel selected")
        else:
            logger.error(f"Error: unexpected input, {line=}, {selected_index=}")
        return False

    def _list_crash_file_paths(self) -> list[Path]:
        if self.enabled:
            assert self.crash_dir_path is not None and self.crash_dir_path.exists() and self.crash_dir_path.is_dir()
            file_paths = self.crash_dir_path.glob(f"*{CRASH_FILE_EXT}")
            return list(file_paths)
        return []

    def list_recovery_files(self) -> list[CrashInfo]:
        """ Returns the crash recovery files from the crash directory """
        result: list[CrashInfo] = []
        if self.enabled:
            file_paths = self._list_crash_file_paths()
            for file_path in file_paths:
                try:
                    crash_file = CrashInfo.load(file_path)
                    result.append(crash_file)
                except Exception:
                    logger.exception(f"Failed to load crash file from path '{file_path}'")
        return result

    def archive_crash_file(self, run_id: str):
        assert self.crash_dir_path is not None
        file = next((f for f in self.list_recovery_files() if f.run_id == run_id), None)
        if file is None:
            logger.warning(f"Could not archive crash file for run {run_id}. File not found")
        else:
            path = file.get_filepath(self.crash_dir_path)
            archive_path = path.with_suffix(path.suffix + ".archive")
            path.rename(archive_path)
            logger.info(f"Archived crash file to {archive_path}")

    def register_for_completed_run(self, run_id: str, emitter: EventEmitter):
        # hold on to emitter to unregister after receovery run completes
        self._resumed_run_id = run_id
        self._emitter = emitter
        emitter.add_listener(self)

    def on_stop(self):
        logger.info(f"Crash recovery run '{self._resumed_run_id}' completed. Archiving crash file")
        if self._resumed_run_id != self.run_id:
            logger.warning(f"Did not expect {self._resumed_run_id=} to differ from {self.run_id=}")
        if self._resumed_run_id is None:
            logger.error(f"Expected {self._resumed_run_id} to not be None. Archiving not possible")
        else:
            self.archive_crash_file(self._resumed_run_id)
        if self._emitter is None:
            logger.error("Expected _emitter to be not None to able to unregister")
        else:
            self._emitter.remove_listener(self)


def main_test():

    class TestCrashRecovery(CrashRecovery):
        def __init__(self) -> None:
            super().__init__(crash_recovery_arg="")
            self.enabled = True

        def _init_from_arg(self, crash_recovery_arg: str | None):
            self.enabled = True

        def create_test_file(self, uod_name: str, crashed: datetime, started: datetime, error_message: str) -> CrashInfo:
            return CrashInfo(
                uod_name=uod_name,
                crashed_iso=crashed.isoformat(),
                started_iso=started.isoformat(),
                error_message=error_message,
                uod_filename="openpectus/engine/configuration/demo_uod.py",
                tick_number=1,
                run_id="run1",
                interpreter_state=None  # type: ignore
            )

        def list_recovery_files(self) -> list[CrashInfo]:
            test_files = [
                # add files in no particular order, like glob() might return file system files
                self.create_test_file("Uod4v0.1", datetime(2025, 1, 1, 12, 21), datetime(2025, 1, 1, 12, 22), "Some old error"),
                self.create_test_file("Uod1", datetime(2026, 6, 23, 12, 21), datetime(2026, 6, 23, 12, 22), "Invalid tag: Foo1"),
                self.create_test_file("Uod2", datetime(2026, 5, 27, 8, 12), datetime(2026, 5, 28, 9, 41),
                                      "Some long exception message, Invalid something"),
                self.create_test_file("Uod1", datetime(2026, 5, 23, 11, 11), datetime(2026, 5, 23, 11, 12), "Invalid tag: Foo2"),
            ]
            return test_files

    instance = TestCrashRecovery()
    result = instance.show_and_await_selection()
    logger.info(f"Selection result was: {result}")


if __name__ == "__main__":
    # test the Cli UI by just running
    #   python openpectus\engine\crash_recovery.py
    logging.basicConfig(level=logging.DEBUG)
    logger.setLevel(logging.DEBUG)
    main_test()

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
from typing import Any, Protocol

import cutie
from mashumaro.mixins.json import DataClassJSONMixin

from openpectus.lang.exec.events import EventEmitter, EventListener
from openpectus.lang.exec.interpreter_models import InterpreterState
from openpectus.lang.exec.runlog import RuntimeInfo


logger = logging.getLogger(__name__)

CRASH_FILE_EXT = ".crash"
dc_types: dict[str, Any] | None = None


def get_crash_file_path(run_id: str, dir_path: Path) -> Path:
    filename = run_id + CRASH_FILE_EXT
    return dir_path / filename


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

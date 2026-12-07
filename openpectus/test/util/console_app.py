
from io import BufferedWriter
from logging import Logger
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any
import uuid


_logger = logging.getLogger(__name__)


def make_temp_filename(prefix: str = "", suffix: str = ""):
    """ Make a unique filename in the temp directory. Does not create the file and does not delete it afterwards. """
    return os.path.join(tempfile.gettempdir(), prefix + str(uuid.uuid1()) + suffix)


class ConsoleAppRunner():
    def __init__(self, program: str, args: list[str], name: str | None = None, logger: Logger | None = None) -> None:
        self._program = program
        self._name = name or program
        self._args = args
        #self._final_output: str | None = None
        self._logfile_name = make_temp_filename(suffix=".log")
        self._logfile: BufferedWriter | None = None
        self._process: subprocess.Popen[Any] | None = None
        self._lines: list[str] = []
        self._has_context: bool = False
        self._last_clear_size: int = 0

        self.logger = logger if logger is not None else _logger
        self.logger.debug(f"Console runner '{self._name}' is using temp file '{self._logfile_name}'")

    def __enter__(self):
        if self._has_context:
            raise TypeError("Cannot initialize context more than once")
        self._has_context = True
        return self

    def start(self):
        """ Start the console app process """
        if not self._has_context:
            raise TypeError("Must initialize context (using the with statement) before starting the runner")

        for _ in range(5):
            try:
                self._logfile = open(self._logfile_name, "bw")
                break
            except PermissionError:
                self.logger.warning(f"{self._name}: PermissionError")
                time.sleep(0.1)
        if self._logfile is None:
            raise IOError(f"{self._name}: Failed to open temp log file: {self._logfile_name}")
        popen_args = [self._program] + self._args
        try:
            self._process = subprocess.Popen(
                args=popen_args,
                stdout=self._logfile,
                stderr=subprocess.STDOUT,
                encoding="utf-8")
        except Exception:
            self.logger.exception(f"{self._name}: subprocess.Popen failed to start the process. Popen args:\n{'\n  '.join(popen_args)}")
            raise

    def clear_output(self):
        """ Clear current output. Also applies to output read by `assertHasOutput`"""
        self._last_clear_size = len(self.output)

    def _read_output(self) -> str:
        last_error = None
        for _ in range(5):
            try:
                with open(self._logfile_name, "r") as reader:
                    return reader.read()
            except FileNotFoundError as ex:
                last_error = ex
                raise
            except PermissionError as ex:
                # This error occours when reading is performed while the file is being flushed to disk.
                # Just try again later.
                last_error = ex
                time.sleep(0.1)
        raise Exception(f"{self._name}: Unable to read {self._logfile_name}.: Exception: {str(last_error)}")

    @property
    def output(self) -> str:
        """ Get stdout of started or completed process"""
        # if self._final_output is not None:
        #     return self._final_output[self._last_clear_size]

        output = self._read_output()
        return output[self._last_clear_size:]

    def __exit__(self, exc_type, exc_val, exc_tb):
        if not self._has_context:
            self.logger.warning(f"{self._name}: in exit: No context initialized")

        if self._process is None:
            self.logger.warning(f"{self._name}: Expected self._process to be not None")
        else:
            self.logger.debug(f"{self._name}: Killing process")
            if sys.platform.lower() == "linux":
                # It's possible to send CTRL-C on linux
                self._process.send_signal(signal.SIGINT)
                self._process.wait()
            else:
                # Kill is the only option for Windows
                self._process.kill()
                self._process.wait()

        if self._logfile is not None:
            if not self._logfile.closed:
                try:
                    self._logfile.close()
                except Exception:
                    self.logger.exception(f"{self._name}: Failed to close log file: {self._logfile}")

        if os.path.exists(self._logfile_name):
            with open(self._logfile_name, "r") as f:
                self.final_output = f.read()

            if os.path.exists(self._logfile_name):
                time.sleep(0.1)
                os.unlink(self._logfile_name)


    # def assertHasOneOfInOutput(self, runner: ConsoleAppRunner, expected_texts: list[str], timeout_secs: int = 5, always_log_output: bool = False):
    #     def log_output(output: str):
    #         logger.info(f"\n``` --- Console output ({runner._program})' ---\n{output}\n``` --- End console output ({runner._program}) ---\n")
    #         # logger.info(f"Output for runner '{runner._program}' is:\n``` --- Console output ---\n{output}\n``` --- End console output ---\n")

    #     end = time.time() + timeout_secs
    #     while time.time() < end:
    #         for expected_text in expected_texts:
    #             output = runner.output
    #             if expected_text in output:
    #                 if always_log_output:
    #                     log_output(output)
    #                 return True
    #         time.sleep(0.5)


    def log_output(self, output: str | None = None, indentation=4):
        """ Log process output"""
        if output is None:
            output = self.output
        if indentation > 0:
            indent = " " * indentation
            output_lines = output.splitlines()
            output_lines = [indent + line for line in output_lines]
            output = "\n".join(output_lines)

        self.logger.info(f"\n``` --- Console output ({self._name})' ---\n{output}\n``` --- End console output ({self._name}) ---\n")

    def assertHasOutput(self, expected_text: str, timeout_secs: int = 5, always_log_output: bool = False):
        """ Assert that output contains the expected text. Waits and keeps polling process output for
        `timeout_secs` if the text is not found right away. Raises `AssertionError` if text is not found
        before timeout.

        Output is logged if text is not found. Specify `always_log_output = True` to log output
        even if text is found.
        """

        output = self.output
        if expected_text in output:
            if always_log_output:
                self.log_output(output)
            return
        end_time = time.time() + timeout_secs
        while time.time() < end_time:
            output = self.output
            if expected_text in output:
                if always_log_output:
                    self.log_output(output)
                return
            time.sleep(0.5)

        self.log_output(output)
        raise AssertionError(f"Expected text '{expected_text}' was not found in console runner ({self._name}) output")


def create_engine_arguments(
        aggregator_port: int,
        uod_path: str,
        crash_recovery_dir: str = "",
        crash_recovery_file: str = ""
) -> list[str]:
    """ Create arguments list for Engine console app runner

    Parameters:
        aggregator_port (int, required):
            The port aggregator runs on
        uod_path (str, required)
            Path to uod file
        crash_recovery_dir (str, optional)
            Path to use for crash recovery. Specify the empty string to disable crash recovery (default).
            This can be beneficial during tests because if crash files exist, the engine starts up with
            interactive questions about starting in crash recovery mode)
        crash_recovery_file (str, optional)
            If specified, skips the crash recovery menu and starts crash recovery from the specified crash file
    """
    return [
        "--aggregator_port", str(aggregator_port),
        "--uod", uod_path,
        "--crash_recovery", crash_recovery_dir,
        "--crash_recovery_file", crash_recovery_file,
    ]

def create_engine_runner(
        aggregator_port: int,
        uod_path: str,
        crash_recovery_dir: str = "",
        crash_recovery_file: str = "",
        logger: logging.Logger | None = None
        ) -> ConsoleAppRunner:
    """ Create Engine console app runner

    Parameters:
        aggregator_port (int, required):
            The port aggregator runs on
        uod_path (str, required)
            Path to uod file
        crash_recovery_dir (str, optional, default: "")
            Path to use for crash recovery. Specify the empty string to disable crash recovery (default).
            This is what we want during tests because if crash files exist, the engine starts up with
            interactive questions about starting in crash recovery mode) The exception is if actually
            testing crash recovery.
        crash_recovery_file (str, optional)
            If specified, skips the crash recovery menu and starts crash recovery from the specified crash file
        logger to use for ConsoleAppRunner debugging
    """

    args = create_engine_arguments(
            aggregator_port,
            uod_path,
            crash_recovery_dir,
            crash_recovery_file=crash_recovery_file)

    #return ConsoleAppRunner(program="pectus-engine", args=args, logger=logger)
    # workaround for pectus-engine.exe being blocked by windows protection - revert to the above when blocking is fixed
    return ConsoleAppRunner(program="python", args=["openpectus/engine/main.py"] + args, name="Pectus Engine", logger=logger)

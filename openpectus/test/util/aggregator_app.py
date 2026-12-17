from collections.abc import Sequence
import logging
import os
import httpx
import urllib.parse

from pydantic import TypeAdapter

import openpectus.aggregator.routers.dto as RouterDto

from openpectus.protocol.models import SystemTagName
from openpectus.test.util.console_app import ConsoleAppRunner, make_temp_filename

def format_runlog(runlog: RouterDto.RunLog) -> str:
    def format_line(line: RouterDto.RunLogLine) -> str:
        return f"{line.command.command or line.command}"

    formatted_lines = [format_line(line) for line in runlog.lines]
    return f"\nRunlog ({len(runlog.lines)} lines):\n - {'\n - '.join(formatted_lines)}\n"

def format_process_values(process_values: list[RouterDto.ProcessValue]) -> str:
    return f"\nProcess values ({len(process_values)} items):\n {'\n  '.join([str(p) for p in process_values])}\n"


class AggregatorConsoleApp(ConsoleAppRunner):
    def __init__(self, port: int, database: str | None = ":tmp:", logger: logging.Logger | None = None) -> None:
        args = [
            "--port", str(port),
            "--enable_test_channel", "1"
        ]

        self._temp_database_filename: str | None = None
        if database == ":tmp:":
            # create a unique temp file name. does not create the file, alembic has to do this for new files
            self._temp_database_filename = make_temp_filename(prefix="openpectus_integration_test-", suffix=".sqlite3")
            database = self._temp_database_filename

        if database is not None:
            args.append("-db")
            args.append(database)

        #super().__init__(program="pectus-aggregator", args=args, logger=logger)
        # workaround for pectus-aggregator.exe being blocked by windows protection - revert to the above when blocking is fixed
        super().__init__(program="python", args=["openpectus/aggregator/main.py"] + args, name="Pectus Aggregator", logger=logger)

        self.base_url = f"http://127.0.0.1:{port}"

    def __exit__(self, exc_type, exc_val, exc_tb):
        super().__exit__(exc_type, exc_val, exc_tb)
        if self._temp_database_filename is not None and os.path.exists(self._temp_database_filename):
            self.logger.debug(f"Deleting temp database file {self._temp_database_filename}")
            os.unlink(self._temp_database_filename)

    def get_process_units(self) -> list[RouterDto.ProcessUnit]:
        process_list_adapter = TypeAdapter(list[RouterDto.ProcessUnit])
        response = httpx.get(f"{self.base_url}/api/process_units")
        return process_list_adapter.validate_json(response.text)

    def get_process_values(self, unit_id: str, include_non_uod_tags=True) -> list[RouterDto.ProcessValue]:
        process_values_adapter = TypeAdapter(list[RouterDto.ProcessValue])
        if include_non_uod_tags:  # include tags not defined in uod - e.g. RUN_ID
            response = httpx.get(f"{self.base_url}/api/process_unit/{unit_id}/all_process_values")
        else:
            response = httpx.get(f"{self.base_url}/api/process_unit/{unit_id}/process_values")
        if response.status_code == 404:
            raise ValueError(f"Call to aggregator `get_process_values` failed with status code 404 (process unit '{unit_id}' probably not connected)")
        return process_values_adapter.validate_json(response.text)

    def get_run_id(self, unit_id: str, fail_if_not_available=False) -> str | None:
        try:
            process_values = self.get_process_values(unit_id, include_non_uod_tags=True)
        except ValueError:
            if fail_if_not_available:
                raise
            return None
        pv_run_id = next((p for p in process_values if p.name == SystemTagName.RUN_ID), None)
        if pv_run_id is None or pv_run_id.value is None:
            return None
        return str(pv_run_id.value)

    def get_run_id_or_fail(self, unit_id: str) -> str:
        process_values = self.get_process_values(unit_id, include_non_uod_tags=True)
        pv_run_id = next((p for p in process_values if p.name == SystemTagName.RUN_ID), None)
        if pv_run_id is None:
            raise ValueError(f"Process value '{SystemTagName.RUN_ID}' is not available in engine")
        if pv_run_id.value is None:
            raise ValueError(f"Process value '{SystemTagName.RUN_ID}' has no current value")
        return str(pv_run_id.value)

    def execute_control_button_command(self, command_name: str, unit_id: str):
        command = RouterDto.ExecutableCommand(
            command=command_name,
            source=RouterDto.CommandSource.UNIT_BUTTON
        )
        url = f"{self.base_url}/api/process_unit/{urllib.parse.quote(unit_id)}/execute_control_button_command"
        response = httpx.post(url, json=command.model_dump(), timeout=5)
        if response.status_code == 404:
            raise ValueError(f"Call to aggregator `execute_control_button_command` failed with status code 404 (process unit '{unit_id}' probably not connected)")

    def execute_other_command(self, command_name: str, unit_id: str):
        command = RouterDto.ExecutableCommand(
            command=command_name,
            source=RouterDto.CommandSource.MANUALLY_ENTERED
        )
        url = f"{self.base_url}/api/process_unit/{urllib.parse.quote(unit_id)}/execute_command"
        response = httpx.post(url, json=command.model_dump(), timeout=5)
        if response.status_code == 404:
            raise ValueError(f"Call to aggregator `execute_other_command` failed with status code 404 (process unit '{unit_id}' probably not connected)")

    def set_method(self, method: str | RouterDto.Method, unit_id: str):
        if isinstance(method, str):
            method = RouterDto.Method.from_pcode(method)
        url = f"{self.base_url}/api/process_unit/{urllib.parse.quote(unit_id)}/method"
        response = httpx.post(url, json=method.model_dump(), timeout=5)
        if response.status_code == 404:
            raise ValueError(f"Call to aggregator `set_method` failed with status code 404 (process unit '{unit_id}' probably not connected)")

    def get_method(self, unit_id: str) -> RouterDto.Method:
        url = f"{self.base_url}/api/process_unit/{urllib.parse.quote(unit_id)}/method"
        response = httpx.get(url, timeout=5)
        if response.status_code == 404:
            raise ValueError(f"Call to aggregator `get_method` failed with status code 404 (process unit '{unit_id}' probably not connected)")
        return RouterDto.Method.model_validate(response.json())

    def get_runlog(self, unit_id: str) -> RouterDto.RunLog:
        url = f"{self.base_url}/api/process_unit/{urllib.parse.quote(unit_id)}/run_log"
        response = httpx.get(url, timeout=5)
        if response.status_code == 404:
            raise ValueError(f"Call to aggregator `get_runlog` failed with status code 404 (process unit '{unit_id}' probably not connected)")
        return RouterDto.RunLog.model_validate(response.json())

    def get_plot_log(self, unit_id: str):
        url = f"{self.base_url}/api/process_unit/{urllib.parse.quote(unit_id)}/plot_log"
        response = httpx.get(url, timeout=5)
        if response.status_code == 404:
            raise ValueError(f"Call to aggregator `get_plot_log` failed with status code 404 (process unit '{unit_id}' probably not connected)")
        return RouterDto.PlotLog.model_validate(response.json())


def tick_times_from_plotlog(plot_log: RouterDto.PlotLog) -> set[float]:
    tick_times = set()
    for entry in plot_log.entries.values():
        for value in entry.values:
            tick_times.add(value.tick_time)
    return tick_times


def create_aggregator_runner(port: int, database: str | None = ":tmp:") -> AggregatorConsoleApp:
    """ Create Aggregator console app runner

    Parameters:
        port (int, required)
            The port aggregator should listen to
        database (str | None, optional, default: ":tmp:")
            ":tmp:" runner creates a temporary database file and deletes it when done
            None: aggregator uses the default database file path
            Any other value: Use the provided value as database file path
    """
    return AggregatorConsoleApp(port=port, database=database)

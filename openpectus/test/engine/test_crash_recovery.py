from dataclasses import asdict, fields
import decimal
import json
import logging
from pathlib import Path
import time
from typing import Any
import unittest
from dataclasses import _is_dataclass_instance # pyright: ignore[reportAttributeAccessIssue]

from openpectus.aggregator.routers.dto import ProcessUnitState, ProcessUnitStateEnum
from openpectus.engine.crash_recovery import CrashInfo, CrashRecovery, get_crash_file_path, get_generic_type_args

from openpectus.engine.engine_message_builder import EngineMessageBuilder
from openpectus.lang.exec.interpreter_models import InterpreterState, InterruptState
from openpectus.lang.exec.runlog import RuntimeInfo, RuntimeRecord, RuntimeRecordState, RuntimeRecordStateEnum
from openpectus.lang.exec.tags import SystemTagName, TagValue, TagValueCollection
from openpectus.lang.model.ast import NodeState, NullNode
from openpectus.lang.model.parser import ParserMethod, ParserMethodLine
from openpectus.test.engine.utility_methods import (
    EngineTestRunner,
    InstructionName,
    configure_test_logger,
    set_engine_debug_logging, set_interpreter_debug_logging,
    logger
)
import openpectus.protocol.models as Mdl
from openpectus.engine.configuration import demo_uod

from openpectus.test.util import create_aggregator_runner
from openpectus.test.util import create_engine_runner
from openpectus.test.util.aggregator_app import format_process_values, format_runlog


configure_test_logger()
set_engine_debug_logging()
set_interpreter_debug_logging()
logging.getLogger("openpectus.lang.exec.events").setLevel(logging.DEBUG)

logging.getLogger("httpcore").setLevel(logging.WARNING)

test_crash_dir = Path(__file__).parent / "crash_dir"

def uod_factory(_: str = ""):
    uod = demo_uod.create()
    uod.hwl.connect()
    return uod

def delete_crash_files():
    try:
        if test_crash_dir.exists():
            files = test_crash_dir.glob("*.*")
            for file in files:
                file.unlink()
    except Exception:
        logger.exception(f"Error deleting files from the test crash dir: {test_crash_dir}")
        raise

def create() -> CrashRecovery:
    crash_recovery = CrashRecovery(str(test_crash_dir))
    return crash_recovery

def create_crash_info(method: str | Mdl.Method, crash_instruction: InstructionName, crash_instruction_argument: str | None = None) -> CrashInfo:
    """ Create an engine, run the method until the given instruction, then crash it and return the resulting crash file """
    runner = EngineTestRunner(uod_factory, method)
    with runner.run() as instance:
        instance.start_run()
        instance.run_until_instruction(instruction_name=crash_instruction, arguments=crash_instruction_argument)
        crash_info = instance.engine.collect_crash_info(NotImplementedError())
        assert crash_info is not None
        logger.info(f"Crashed (deliberately by test) at tick: {crash_info.tick_number}, main path: {crash_info.interpreter_state.main_path}")
    assert crash_info is not None
    return crash_info


# Note: These tests are affected by the runner's _initial_increment.
class TestCrashRecovery(unittest.TestCase):

    def setUp(self) -> None:
        delete_crash_files()
        if not test_crash_dir.exists():
            test_crash_dir.mkdir()
        return super().setUp()

    def test_can_create_CrashFile(self):
        code = """
Mark: A
Wait: 1s
Mark: B
"""
        crash_info = create_crash_info(code, crash_instruction="Mark", crash_instruction_argument="A")        
        crash_info.save(test_crash_dir)
        saved_path = crash_info.get_filepath(test_crash_dir)
        assert saved_path.exists()

    def test_can_create_CrashFile_w_command(self):
        code = """
Mark: A
Wait: 1s
Mark: B
"""
        crash_info = create_crash_info(code, crash_instruction="Wait", crash_instruction_argument="1s")
        crash_info.save(test_crash_dir)
        saved_path = crash_info.get_filepath(test_crash_dir)
        assert saved_path.exists()

    def test_value_equality_InterpreterState(self):
        # test value equality for InterpreterState and all its nested types
        def assert_equal(a, b, sub_test_name: str | None = None):
            if sub_test_name is None:
                sub_test_name = type(a).__name__
            with self.subTest(sub_test_name):
                self.assertEqual(a, b)

        intst1 = InterruptState("87", "some path")
        intst2 = InterruptState("87", "some path")
        assert_equal(intst1, intst2)

        meth_line1 = ParserMethodLine("1", "Stop")
        meth_line2 = ParserMethodLine("1", "Stop")
        assert_equal(meth_line1, meth_line2)

        meth1 = ParserMethod(1, lines=[meth_line1])
        meth2 = ParserMethod(1, lines=[meth_line2])
        assert_equal(meth1, meth2)

        ns1 = NodeState(id="a", class_name="NullNode", name="foo", started=True, completed=True, cancelled=False, failed=False, forced=False)
        ns2 = NodeState(id="a", class_name="NullNode", name="foo", started=True, completed=True, cancelled=False, failed=False, forced=False)
        assert_equal(ns1, ns2, "NodeState")

        ts1: dict[str, NodeState] = {"na": ns1}
        ts2: dict[str, NodeState] = {"na": ns2}
        assert_equal(ts1, ts2, "dict[str, NodeState]")

        is1 = InterpreterState("iso", meth1, ts1, "main_path", [intst1], ["M1"])
        is2 = InterpreterState("iso", meth1, ts1, "main_path", [intst1], ["M1"])
        assert_equal(is1, is2)

    def test_value_equality_RuntimeInfo(self):
        # test value equality for RuntimeInfo and all its nested types
        #   - InterpreterState and all its nested types

        def assert_equal(a, b):
            with self.subTest(f"{type(a).__name__}"):
                self.assertEqual(a, b)

        nn1 = NullNode("87", "my command")
        nn2 = NullNode("87", "my command")
        assert_equal(nn1, nn2)

        tv1 = TagValue("t1", value=87)
        tv2 = TagValue("t1", value=87)
        assert_equal(tv1, tv2)

        #TODO: Need a discriminator to serialize this properly and maintain TagValueType. Numbers are being changed to strings it seems
        tv3 = TagValue(name="Process Time", value=0.20056120000081137)
        tv4 = TagValue(name="Process Time", value=0.2005612000008113737781201280)
        assert_equal(tv3, tv4)

        tvc1 = TagValueCollection.create([tv1])
        tvc2 = TagValueCollection.create([tv2])
        assert_equal(tvc1, tvc2)

        # RuntimeInfo, RuntimeRecord, RuntimeRecordState
        rr1 = RuntimeRecord("1", "foo", "Info", start_values=tvc1, end_values=tvc2)
        rr2 = RuntimeRecord("1", "foo", "Info", start_values=tvc2, end_values=tvc1)
        assert_equal(rr1, rr2)

        rti1 = RuntimeInfo()
        rti1._add_record(rr1)
        rti2 = RuntimeInfo()
        rti2._add_record(rr2)
        assert_equal(rti1, rti2)

        rrs1 = RuntimeRecordState(
            instance_id="87",
            state_name=RuntimeRecordStateEnum.Created,
            state_time=47.42,
            state_tick=75,
            values=tvc1
        )
        rrs2 = RuntimeRecordState(
            instance_id="87",
            state_name=RuntimeRecordStateEnum.Created,
            state_time=47.42,
            state_tick=75,
            values=tvc2
        )
        assert_equal(rrs1, rrs2)

    def test_deserialization(self):

        def test_roundtrip(tv: TagValue):
            with self.subTest(tv.name):
                payload = tv.to_json()
                decoded = TagValue.from_json(payload)
                self.assertEqual(tv, decoded)

        tv_int = TagValue("tv_int", value=5)
        payload = tv_int.to_json()
        self.assertEqual(
            payload,
            '{"name": "tv_int", "tick_time": 0.0, "value": 5, "value_formatted": null, "unit": null, "direction": "unspecified", "simulated": null, "d": "int"}')
        test_roundtrip(tv_int)

        tv_float = TagValue("tv_float", value=9.87)
        payload = tv_float.to_json()
        self.assertEqual(
            payload,
            '{"name": "tv_float", "tick_time": 0.0, "value": 9.87, "value_formatted": null, "unit": null, "direction": "unspecified", "simulated": null, "d": "float"}')
        test_roundtrip(tv_float)

        decimal_val = decimal.Decimal("9.87")
        logger.error(str(decimal_val))
        tv_decimal = TagValue("tv_decimal", value=decimal_val)
        payload = tv_decimal.to_json()
        self.assertEqual(
            payload,
            '{"name": "tv_decimal", "tick_time": 0.0, "value": "9.87", "value_formatted": null, "unit": null, "direction": "unspecified", "simulated": null, "d": "Decimal"}')
        test_roundtrip(tv_decimal)

    def test_crash_file_serialization_supports_round_trip(self):
        code = """
Mark: A
Wait: 1s
Mark: B
        """
        crash_info = create_crash_info(code, crash_instruction="Mark", crash_instruction_argument="A")
        # make sure we're serializing a NullNode
        crash_info.runtime_info._null_node_map["87"] = NullNode("87", "my command")
        
        crash_info.save(test_crash_dir)
        saved_path = crash_info.get_filepath(test_crash_dir)
        assert saved_path.exists()

        saved_crash_info = CrashInfo.load(saved_path)

        if False:
            saved_crash_info.run_id = crash_info.run_id + "_loaded"  # rename to save with another file name
            saved_crash_info.save(test_crash_dir)
            saved_crash_info.run_id = crash_info.run_id  # revert id change to comparison does not fail because of it

        if not crash_info.compare_to(saved_crash_info):
            # logger.info("TestFloat tag values")
            # for r in crash_info.runtime_info.records:
            #     if r.start_values is not None:
            #         for t in r.start_values:
            #             if t.name == "TestFloat":
            #                 logger.info(f"\t{t}")

            # for r in saved_crash_info.runtime_info.records:
            #     if r.start_values is not None:
            #         for t in r.start_values:
            #             if t.name == "TestFloat":
            #                 logger.info(f"\t{t}")
                        
            raise AssertionError("CrashInfo objects not equal")
            
            # saved_crash_info.run_id += "_reserialized"
            # with open(test_crash_dir / "a.json", "w") as f:
            #     json.dump(dct_crash_info, f)
            # with open(test_crash_dir / "b.json", "w") as f:
            #     json.dump(dct_saved_crash_info, f)
            # saved_crash_info.save(test_crash_dir)
            # saved_path_2 = saved_crash_info.get_filepath(test_crash_dir)
            # raise AssertionError(f"CrashInfo files not equal, original {saved_path} vs {saved_path_2}.\nDiff with 'code --diff f1 f2'")

    def test_can_list_files(self):
        delete_crash_files()
        self.test_can_create_CrashFile()
        crash_recovery = create()
        files = crash_recovery.list_recovery_files()
        self.assertEqual(len(files), 1)

    @unittest.skip("TODO")
    def test_crash_file_includes_element_state(self):
        raise NotImplementedError

    def test_can_resume_from_crash_file(self):
        delete_crash_files()
        self.test_can_create_CrashFile()
        crash_recovery = create()
        files = crash_recovery.list_recovery_files()
        self.assertEqual(len(files), 1)

        ci = files[0]

        logger.info("Starting test runner")

        uod = uod_factory(ci.uod_filename)  # this is a little funky - but uod is specified in the crash info
        # so the construction of it will look a bit off
        runner = EngineTestRunner.from_crash(uod, ci)
        with runner.run() as instance:
            instance.start_run()
            instance.run_until_event("method_end")

            # verify that runlog can be constructed from updated runtime_info
            _ = instance.engine.tracking.get_runlog()

            # verify that runlog message can be constructed from updated runtime_info
            mb = EngineMessageBuilder(instance.engine, "", False)
            mb.create_runlog_msg("foobar")

    @unittest.skip(reason="one off test")
    def test_archive_crash_file(self):
        delete_crash_files()
        self.test_can_create_CrashFile()
        crash_recovery = create()
        files = crash_recovery.list_recovery_files()
        self.assertEqual(len(files), 1)

        crash_recovery.archive_crash_file(files[0].run_id)
        files = crash_recovery.list_recovery_files()
        self.assertEqual(len(files), 0)


    # Manual tests - No, integration tests
    # - with recent_engine (engine was connected and terminated before test run)
    # - with reconnected engine (?)
    # - without recent_engine (empty database)
    # - start normally with aggregator having run_id in recent run?
    #   - this happens because aggregator just thinks it is a regular disconnect until it is told otherwise    
    # - resume with a normal run in between?
    # - resume a second time?
    #   - this should not be allowed if the run was completed
    #     - engine should delete or archive the crash file if a resumed run is completed. this would avoid this happening
    #     - aggregator should not accept it - but how would we do that?
    #       - since we've removed the cause, we can just log an error - DO THAT

    # ok, so with _resume_from_crash_post_run the run is resumed
    # - but method is not showing in client
    #   - is that a general issue - aggregator assumin an empty method of a connecting engine?
    #     - added method_msg in addition to uod_info at _on_connection_established
    #       - does this work?
    #           editor: yes, looks right
    #           recent_runs: should only create one recent run, does it?
    #           aggregator: gets a few extra messages but is ok
    #           
    #       - does is break anything? ...

        # we need to figure out whether to protocol can support it or we need a new protocol method that engine can use to
        # notify that a run has been resumed

# Issues:
# [x] Aggregator should accept an engine resuming form crash
# [x] Fix general bug. Aggregator assumes a connecting engine has empty method. Make engine send method_msg on connect
# [x] (fixed) CrashEngine command is rerun after resume - so it causes another crash
# [x] Figure out program flow for resume - there is some bad coupling going on in main/crash_recovery
#     - also includes whether to include EventEmitter.add_listener_for() and its SingleEventListener+RegistrationHandle stuff
#       - is it any better than CrashRecovery being an EventHandler
#         - is there a way to unregister in this case?
#         - and to detect the case "on_stopped_after_resume" - yeah, should be straightforward
# [x] Runlog must be saved in crash file and reloaded (...)
#     - [x] make RuntimeInfo tree serializable
#       - [x] handle command in RuntimeRecordState
#                possibly move the command object to RuntimeInfo._commands where they can be managed before serialization (to_crash...) and after deserialization (from_crash...)
# [ ] Deserialize test
# [ ] Include engine version number and uod hash in CrashFile
# [x] Archive crash file on completed run
# [x] Change TagValue, TagValueCollection, RuntimeRecord, RuntimeRecordState to dataclass
# [ ] Remove temporary event debug warnings

# Next time
# [ ] Fix TagValue deserialization, is inconsistent across types, chooses Decimal, causes changes to be detected which confuses tests (and dev)
# [ ] Getting lots of client errors:
#     run-log-additional-v…ues.component.ts:17 NG0956: The configured tracking expression (track by identity) caused re-creation of the entire collection of size 14. This is an expensive operation requiring destruction and subsequent creation of DOM nodes, directives, components etc. Please review the "track expression" and make sure that it uniquely identifies items in a collection. Find more at https://v21.angular.dev/errors/NG0956
#     Is this caused by the change to dataclasses?
# [ ] Element state must be saved in crash file and reloaded (...)
# [ ] Method + Runlog are not saved in recent_run ?
# [ ] Time set correctly? And tick ... Process Time, 
# [ ] Always save crash info when method is running - and delete on stop, similarly to archive on crash resume complete
# [ ] Fix Aggregator wrongly selecting run from recent_engine when a running engine is closed and restarted
#       https://github.com/Open-Pectus/Open-Pectus/issues/893
#       Make sure it doesn't break the reconnect case (network link is broken and restored while engine has a started run)
#       To integration test this case - there is not test handle for terminating the engine (without causing a crash) but
#       we might be able to just kill the engine process
#       How does this relate to restarting aggregator while engine has a started run. This should work the same as reconnect
#       - but does it
#       The existing test of this is openpectus\test\protocol\test_aggregator_engine.py
#       - but this doesn't test reconnect
#       - But maybe openpectus\test\integration\test_startup_connection.py does
#           - (if that is the same case as aggregator restarting - which is not clear currently
#          - see notes at bottom of test_startup_connection.py
#       - Also openpectus\test\integration\test_aggregator_restart.py tests exactly this but is not enabled on windows
#           - some of the tests run fine locally though

# Questions:
# activate safe mode? after crash? when resume is initially paused?

# Known issues
# - Running commands are not recovered (commands that are running when a crash occurs are stopped and not resumed by crash recovery)
#   - We probably want to have commands restarted with their exported (element) state
# - Injected commands are not recovered.
#   - Eg. an injected macro cannot run in crash recover run
# - Method + Runlog are not saved in recent_run ...


class TestCrashRecoveryIntegration(unittest.TestCase):
    def test_crash_resume(self):
        delete_crash_files()
        port = 8730
        with create_aggregator_runner(port=port) as aggregator:
            aggregator.start()
            run_id: str | None = None
            crash_recovery_file: str | None = None

            # start engine and start a method that crashes it
            with create_engine_runner(aggregator_port=port, uod_path=demo_uod.__file__, crash_recovery_dir=str(test_crash_dir)) as engine:
                engine.start()

                time.sleep(3)
                logger.info("1a. Aggregator started")
                engine.log_output()
                aggregator.assertHasOutput("Engine connected")
                logger.info("1b. Engine connected")

                units = aggregator.get_process_units()
                assert len(units) == 1
                unit = units[0]

                # logger.info("\nOutputs before sending command\n")
                # aggregator.log_output()
                # engine.log_output()

                if "does not match RunStartedMsg run_id" in aggregator.output:
                    logger.error("Aggregator/engine run_id mismatch just after connection - possible recent run issue")
                if "Skipping tag update message because it belongs to run" in aggregator.output:
                    logger.error("Aggregator skipped tag updates just after connection - possible recent run issue")

                method = """
Mark: A
Wait: 3s
CrashEngine
Mark: B
Wait: 2s
Mark: C
"""
                logger.info(f"2. Sending method and 'Start' to unit {unit.id}")
                aggregator.set_method(method, unit.id)
                aggregator.execute_control_button_command("Start", unit.id)

                # grab run_id before crash
                time.sleep(2)

                logger.info("3a. Outputs 2s after method start\n")
                aggregator.log_output()
                engine.log_output()

                logger.info("3b.Runlog 2s after method start\n")
                runlog = aggregator.get_runlog(unit.id)
                logger.info(format_runlog(runlog))

                # process_values = aggregator.get_process_values(unit.id)
                # logger.debug(format_process_values(process_values))
                run_id = aggregator.get_run_id_or_fail(unit.id)

                logger.info(f"4. Got run_id {run_id} of the running method")

                # get crash file for that run_id for use later
                crash_recovery_file = str(get_crash_file_path(run_id, test_crash_dir))

                time.sleep(2)

                # engine should now have crashed
                engine.assertHasOutput("CrashError detected")
                engine.assertHasOutput("Engine stopped")
                logger.info("5. Engine crashed")

                aggregator.assertHasOutput(f"Engine '{unit.id}' disconnected", 10)
                logger.info("6. Engine disconnected")

                units = aggregator.get_process_units()
                assert len(units) == 1
                crashed_unit = units[0]
                logger.debug(f"Crashed engine has process unit state: {crashed_unit.state}")
                # self.assertIn(units[0].state.state, [ProcessUnitStateEnum.ERROR, ProcessUnitStateEnum.NOT_ONLINE])
                self.assertEqual(crashed_unit.state.state, ProcessUnitStateEnum.NOT_ONLINE)

            logger.info("7. Starting new engine to resume")

            aggregator.clear_output()

            # create new engine process to resume form crash
            with create_engine_runner(
                    aggregator_port=port,
                    uod_path=demo_uod.__file__,
                    crash_recovery_dir=str(test_crash_dir),
                    crash_recovery_file=crash_recovery_file) as engine:
                engine.start()

                engine.assertHasOutput(f"Engine is resuming run {run_id}")
                logger.info("8. Engine has resumed the run")

                time.sleep(2)

                logger.info("9a Outputs after resume start\n")
                aggregator.log_output()
                engine.log_output()

                logger.info("9b Runlog after resume start\n")
                runlog = aggregator.get_runlog(unit.id)
                logger.info(format_runlog(runlog))

                # TODO implement
                assert len(runlog.lines) != 0, "Runlog was empty after resume start"

                aggregator.execute_control_button_command("Unpause", unit.id)
                logger.info("10 Sent Unpause command")

                time.sleep(5)
                logger.debug("11 Should have completed the resumed run by now\n")
                engine.log_output()

                logger.info("12a Runlog 5s after unpausing resumed run\n")
                runlog = aggregator.get_runlog(unit.id)
                logger.info(format_runlog(runlog))

                logger.info("12b Process values 5s after unpausing resumed run\n")
                process_values = aggregator.get_process_values(unit.id)
                logger.debug(format_process_values(process_values))

                last_line = runlog.lines[-1]
                assert last_line.command.command == "Mark: C"
                assert last_line.end is not None
                assert not last_line.failed

                aggregator.execute_control_button_command("Stop", unit.id)
                logger.info("13 Sent Stop command")

                #engine.assertHasOutput("Engine stopped")
                #logger.info("14 Method was stopped")
                time.sleep(1)
                logger.info("15 ")
                aggregator.log_output()
                engine.log_output()

                # assert crash file archived
                crash_recovery = create()
                assert len(crash_recovery.list_recovery_files()) == 0, "Crash file for stopped run should have been archived"

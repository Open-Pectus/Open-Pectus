import logging
import os
import time
import unittest

from openpectus.aggregator.routers.dto import ProcessUnitState, ProcessUnitStateEnum
from openpectus.engine.configuration import demo_uod
from openpectus.test.util import create_aggregator_runner, create_engine_runner
from openpectus.test.util.console_app import make_temp_filename


logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)


class TestStartupConnection(unittest.TestCase):

    def test_engine_can_connect_to_running_aggregator(self):
        port = 8727
        with create_aggregator_runner(port=port) as aggregator, \
             create_engine_runner(aggregator_port=port, uod_path=demo_uod.__file__) as engine:

            aggregator.start()
            time.sleep(2)

            aggregator.assertHasOutput("Starting Open Pectus Aggregator", 5, True)
            if "Exception in ASGI application" in aggregator.output:
                logger.error("Error in aggregator web app")

            logger.info("Aggregator started")

            engine.start()
            engine.assertHasOutput("Registering for engine id", 10, True)

            logger.info("Engine started")

            time.sleep(2)
            if "Exception in ASGI application" in aggregator.output:
                logger.error("Error in aggregator web app")
            aggregator.assertHasOutput("Starting Open Pectus Aggregator", 5, True)

            aggregator.assertHasOutput("Engine connected", 10, True)
            engine.assertHasOutput("Starting engine on first steady-state", 10)


    def test_engine_can_connect_to_aggregator_started_after_engine(self):
        port = 8728
        aggregator = create_aggregator_runner(port=port)
        engine = create_engine_runner(aggregator_port=port, uod_path=demo_uod.__file__)
        with aggregator, engine:

            engine.start()
            engine.assertHasOutput("Registering for engine id")

            aggregator.start()
            aggregator.assertHasOutput("Starting Open Pectus Aggregator")
            aggregator.assertHasOutput("Engine connected", timeout_secs=10)

            engine.assertHasOutput("Changing state: CatchingUp -> Reconnected")
            engine.assertHasOutput("Starting engine on first steady-state")

            pus = aggregator.get_process_units()
            self.assertEqual(1, len(pus))


    def test_aggregator_does_not_maintain_active_run_from_terminated_and_restarted_engine(self):
        port = 8729
        aggregator = create_aggregator_runner(port=port)
        engine = create_engine_runner(aggregator_port=port, uod_path=demo_uod.__file__)
        with aggregator:
            with engine:
                aggregator.start()
                aggregator.assertHasOutput("Starting Open Pectus Aggregator")

                engine.start()
                engine.assertHasOutput("Registering for engine id")

                aggregator.assertHasOutput("Engine connected", timeout_secs=15)

                units = aggregator.get_process_units()
                self.assertEqual(1, len(units))
                unit_id = units[0].id

                # set method and start run
                method = """
Mark: A
Wait: 10s
Mark: B
Wait: 10s
Mark: C
Wait: 10s
"""
                aggregator.set_method(method, unit_id)
                aggregator.execute_control_button_command("Start", unit_id)

                engine.assertHasOutput("Mark A running")
                run_id = aggregator.get_run_id_or_fail(unit_id)
                unit = aggregator.get_process_units()[0]
                self.assertEqual(unit.state.state, ProcessUnitStateEnum.IN_PROGRESS)

                aggregator.assertHasOutput(f"Run {run_id} started")

            # engine is now stopped
            aggregator.assertHasOutput("Recent engine saved")
            logger.debug("Clearing aggregator output")
            aggregator.clear_output()

            # create new engine and start it
            engine = create_engine_runner(aggregator_port=port, uod_path=demo_uod.__file__)
            with engine:
                engine.start()
                aggregator.assertHasOutput("Engine connected", timeout_secs=10)
                time.sleep(3)
                aggregator.log_output()

                units = aggregator.get_process_units()
                self.assertEqual(1, len(units))
                unit = units[0]
                assert unit_id == unit.id

                # verify aggregator sees no active run
                aggregator.log_output()
                self.assertNotEqual(
                    unit.state.state,
                    ProcessUnitStateEnum.IN_PROGRESS,
                    "Aggregator should not consider a teminated and restarted engine as having a current run")

                # verify engine has no active run - it should only get that in case of crash recovery
                run_id = aggregator.get_run_id(unit_id, fail_if_not_available=True)
                self.assertIsNone(run_id)


    def test_aggregator_accepts_active_run_when_disconnected_engine_returns(self):
        port = 8730

        # need to skip auto-deleting temp database because we need two aggregator instances using same database
        temp_database_filename = make_temp_filename(prefix="openpectus_integration_test-", suffix=".sqlite3")

        aggregator = create_aggregator_runner(port=port, database=temp_database_filename)
        engine = create_engine_runner(aggregator_port=port, uod_path=demo_uod.__file__)
        with engine:
            with aggregator:
                aggregator.start()
                aggregator.assertHasOutput("Starting Open Pectus Aggregator")

                engine.start()
                engine.assertHasOutput("Registering for engine id", timeout_secs=10)
                aggregator.assertHasOutput("Engine connected", timeout_secs=10)

                units = aggregator.get_process_units()
                self.assertEqual(1, len(units))
                unit = units[0]
                unit_id = unit.id

                #aggregator.log_output()
                self.assertEqual(unit.state.state, ProcessUnitStateEnum.READY, "Expected state ready")
                logger.debug("1. Engine is connected and ready")

                # set method and start run
                method = """
Mark: A
Wait: 10s
Mark: B
Wait: 10s
Mark: C
Wait: 10s
"""
                aggregator.set_method(method, unit_id)
                time.sleep(1)
                aggregator.execute_control_button_command("Start", unit_id)
                time.sleep(1)

                engine.assertHasOutput("Mark A running")                

                run_id = aggregator.get_run_id_or_fail(unit_id)
                unit = aggregator.get_process_units()[0]
                self.assertEqual(unit.state.state, ProcessUnitStateEnum.IN_PROGRESS)
            
                aggregator.assertHasOutput(f"Run {run_id} started")
                logger.debug(f"2. Run {run_id} was started and verified running")

            # aggregator is now stopped
            aggregator.log_output()

            # create new aggregator and start it
            aggregator = create_aggregator_runner(port=port, database=temp_database_filename)
            with aggregator:
                aggregator.start()

                time.sleep(5)
                logger.debug("3. Aggregator restarted")

                aggregator.assertHasOutput("Engine connected", timeout_secs=15)
                engine.assertHasOutput("Changing state: CatchingUp -> Reconnected", timeout_secs=15)
                aggregator.assertHasOutput(f"Engine {unit_id} has reconnected with run {run_id}", timeout_secs=15)

                logger.debug("4. Engine reconnected with run")

                time.sleep(5)  # give engine time to send tag_values - needed for process unit state to update
                engine.log_output()

                units = aggregator.get_process_units()
                self.assertEqual(1, len(units))
                unit = units[0]
                assert unit_id == unit.id

                logger.debug(f"5. Unit state is now: {unit.state.state}")

                # verify aggregator still sees the active run
                aggregator.log_output()
                self.assertEqual(
                    unit.state.state,
                    ProcessUnitStateEnum.IN_PROGRESS,
                    "Aggregator should maintain active run for a disconnected-then-reconnected engine")

                # and its id
                restarted_run_id = aggregator.get_run_id_or_fail(unit_id)
                assert restarted_run_id is not None, "Aggregator should reestablish active run after restart"
                assert run_id == restarted_run_id, "Aggregator should have same active run after restart"

            if os.path.exists(temp_database_filename):
                os.unlink(temp_database_filename)

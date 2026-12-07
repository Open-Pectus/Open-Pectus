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
            engine.assertHasOutput("Registering for engine id", 5, True)

            logger.info("Engine started")

            time.sleep(2)
            if "Exception in ASGI application" in aggregator.output:
                logger.error("Error in aggregator web app")
            aggregator.assertHasOutput("Starting Open Pectus Aggregator", 5, True)

            aggregator.assertHasOutput("Engine connected", 3, True)
            engine.assertHasOutput("Starting engine on first steady-state", 3)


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

    @unittest.skip(reason="TODO")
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

                units = aggregator.get_process_units()
                self.assertEqual(1, len(units))
                assert unit_id == units[0].id

                # engine has no active run - it should only get that in case of crash recovery
                run_id = aggregator.get_run_id(unit_id, fail_if_not_available=True)
                assert run_id is None

                # verify aggregator sees no active run
                aggregator.log_output()
                self.assertNotEqual(
                    unit.state.state,
                    ProcessUnitStateEnum.IN_PROGRESS,
                    "Aggregator should not consider a teminated and restarted engine as having a current run")


    # Hmm aggregator does not save recent run when it is terminated
    #   this breaks the test!!!!!!
    #   it fails to detect the engine's active run because it has no recent_run to get it from
    #   this differs from a disconnected network link because in that case aggregator will still
    #   have its engine data
    #   we'll need to be able to make aggregator save a recent run before shutting it down to test
    #   reconnect
    @unittest.skip(reason="TODO")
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
                engine.assertHasOutput("Registering for engine id")

                aggregator.assertHasOutput("Engine connected", timeout_secs=10)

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
                #time.sleep(1)
                aggregator.execute_control_button_command("Start", unit_id)
                time.sleep(1)

                engine.assertHasOutput("Mark A running")
                run_id = aggregator.get_run_id_or_fail(unit_id)
                unit = aggregator.get_process_units()[0]
                self.assertEqual(unit.state.state, ProcessUnitStateEnum.IN_PROGRESS)

                aggregator.assertHasOutput(f"Run {run_id} started")

            # aggregator is now stopped

            # create new aggregator and start it
            aggregator = create_aggregator_runner(port=port, database=temp_database_filename)
            with aggregator:
                aggregator.start()

                time.sleep(10)
                logger.debug("Aggregator started again and engine should have reconnected")
                engine.log_output()
                aggregator.log_output()
                return
                
                aggregator.assertHasOutput("Engine connected", timeout_secs=10)

                units = aggregator.get_process_units()
                self.assertEqual(1, len(units))
                assert unit_id == units[0].id

                # verify aggregator sees no active run
                aggregator.log_output()
                self.assertNotEqual(
                    unit.state.state,
                    ProcessUnitStateEnum.IN_PROGRESS,
                    "Aggregator should not consider a teminated and restarted engine as having a current run")

            if os.path.exists(temp_database_filename):
                os.unlink(temp_database_filename)

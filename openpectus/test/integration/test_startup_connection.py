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

            time.sleep(2)
            self.assertHasOutput(aggregator, "Engine connected")
            self.assertHasOutput(engine, "Changing state: CatchingUp -> Reconnected")
            self.assertHasOutput(engine, "Starting engine on first steady-state")

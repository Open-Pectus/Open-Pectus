import asyncio
import logging
from argparse import ArgumentParser, BooleanOptionalAction
import importlib.util
from logging.handlers import RotatingFileHandler
from pathlib import Path
#import signal
from typing import Literal
from itertools import chain
import sys
import os

import multiprocess

from openpectus import log_setup_colorlog, sentry, __version__, build_number
#from openpectus.engine.crash_recovery import CrashInfo, CrashRecovery
from openpectus.engine.engine import Engine
from openpectus.engine.engine_message_handlers import EngineMessageHandlers
from openpectus.engine.engine_message_builder import EngineMessageBuilder
from openpectus.engine.hardware import NullHardware
from openpectus.engine.hardware_recovery import ErrorRecoveryConfig, ErrorRecoveryDecorator
#from openpectus.lang.exec.errors import CrashError
from openpectus.lang.exec.tags import SystemTagName, create_system_tags
from openpectus.lang.exec.uod import UnitOperationDefinitionBase
from openpectus.protocol.engine_dispatcher import EngineDispatcher
from openpectus.engine.engine_runner import EngineRunner

from openpectus.test.engine.utility_methods import EngineTestRunner


log_setup_colorlog()

StateKind = Literal["Started", "Connected", "Disconnected", "Reconnecting", "Reconnected"]

# Sphinx fails auto generating docs because __file__ is not defined
# when it runs the code.
if locals().get("__file__", None):
    file_log_path = Path(__file__).parent.resolve() / 'openpectus-engine.log'
    file_handler = RotatingFileHandler(file_log_path, maxBytes=2*1024*1024, backupCount=5)
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s]: %(message)s', datefmt='%Y-%m-%d %H:%M:%S'))
    logging.root.addHandler(file_handler)

logger = logging.getLogger("openpectus.engine.engine")
logger.setLevel(logging.INFO)

logging.getLogger("openpectus.lang.exec.pinterpreter").setLevel(logging.INFO)
logging.getLogger("openpectus.protocol.engine_dispatcher").setLevel(logging.INFO)
logging.getLogger("openpectus.engine.engine_runner").setLevel(logging.INFO)
logging.getLogger("openpectus.engine.internal_commands_impl").setLevel(logging.INFO)
logging.getLogger("openpectus.lang.exec.events").setLevel(logging.DEBUG)
logging.getLogger("asyncua.client").setLevel(logging.WARNING)


default_host = "127.0.0.1"
default_port = "9800"
default_port_secure = "443"
default_uod = "openpectus/engine/configuration/demo_uod.py"
default_crash_recovery_dir = "openpectus/engine/data/crash_recovery"


def get_arg_parser():
    parser = ArgumentParser("Start Pectus Engine")
    parser.add_argument("-ahn", "--aggregator_hostname", required=False, default=default_host,
                        help="Aggregator websocket host name. Default is 127.0.0.1")
    parser.add_argument("-ap", "--aggregator_port", required=False, default=None,
                        help=f"Aggregator websocket port number. Default is {default_port} or {default_port_secure} " +
                        "if using --secure")
    parser.add_argument("-s", "--secure", action=BooleanOptionalAction,
                        help="Access aggregator using https/wss rather than http/ws")
    parser.add_argument("-uod", "--uod", required=False, default=default_uod,
                        help="Filename of the UOD")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-validate", "--validate", action=BooleanOptionalAction,
                       help="Run Uod validation and exit. Cannot be used with -rd")
    group.add_argument("-rd", "--show_register_details", action=BooleanOptionalAction,
                       help="Show register details for UOD authoring and exit. Cannot be used with -validate")
    parser.add_argument("-sev", "--sentry_event_level", required=False,
                        default=sentry.EVENT_LEVEL_DEFAULT, choices=sentry.EVENT_LEVEL_NAMES,
                        help=f"Minimum log level to send as sentry events. Default is '{sentry.EVENT_LEVEL_DEFAULT}'")
    parser.add_argument("-secret", "--secret", required=False, default="",
                        help="Secret used to get access to aggregator")
    parser.add_argument("-ignore", "--ignore_version_error", required=False, default=False,
                        help="If True, informs aggregator to ignore any protocol version conflicts and allow connection")
    # parser.add_argument("-cr", "--crash_recovery", required=False, default=default_crash_recovery_dir,
    #                     help="Enable crash recovery. This path will be checked for crash recovery files on startup and the user will have the " +
    #                     " option to start in crash recovery mode. Specify an empty string to disable crash recovery." +
    #                     f"By default, crash recovery is enabled, with the path '{default_crash_recovery_dir}'")
    # parser.add_argument("-cr_file", "--crash_recovery_file", required=False, default="",
    #                     help="Skips the crash recovery menu and immediately select and recover from the given " +
    #                     "crash file path. Requires that crash recovery is enabled.")

    return parser


engine: Engine | None = None
runner: EngineRunner | None = None
#crash_recovery: CrashRecovery | None = None

def run_validations(uod: UnitOperationDefinitionBase) -> bool:
    try:
        logger.info("Verifying hardware configuration and connection")
        uod.validate_configuration()
        uod.hwl.validate_offline()
        uod.hwl.connect()
        uod.hwl.validate_online()
        logger.info("Hardware validation successful")

        logger.info("Building uod commands")
        uod.build_commands()
        return True
    except Exception:
        logger.error("An hardware related error occurred. Engine cannot start.")
        return False


async def main_async(args, loop: asyncio.AbstractEventLoop):
    global engine, runner, crash_recovery
    uod: UnitOperationDefinitionBase | None = None
    # crash_info: CrashInfo | None = None

    # crash_recovery = CrashRecovery(args.crash_recovery)
    # if crash_recovery.enabled:
    #     # enable Ctrl-Break to work as Ctrl-C but also cause crash file creation - this feature is Windows only
    #     if hasattr(signal, 'SIGBREAK'):
    #         def crash_on_break(sig, frame):
    #             # raise Exception which will be caught as unhandled exception in main async loop and trigger crash file creation
    #             raise Exception("SIGBREAK (Ctrl+Break usually)")
    #         signal.signal(signal.SIGBREAK, crash_on_break)  # type: ignore

    #     # if crash_recovery_file is given, load info from that file
    #     if args.crash_recovery_file:
    #         if os.path.exists(args.crash_recovery_file):
    #             crash_info = crash_recovery.get_recovery_file_from_path(args.crash_recovery_file)
    #         else:
    #             raise FileNotFoundError("The specified crash recovery file '{args.crash_recovery_file}' was not found")
    #         if crash_info is None:
    #             raise ValueError(f"Invalid crash recovery file specified: {args.crash_recovery_file}")
    #     # if crash files exist, offer user a menu to select from and load info from selected file
    #     elif crash_recovery.has_crash_files():
    #         if crash_recovery.show_and_await_selection():
    #             crash_info = crash_recovery.selected_crash_file

    #     # resume from crash_info instance
    #     if crash_info is not None:
    #         uod = create_uod(uod_filepath=crash_info.uod_filename)
    #         engine = Engine(uod, enable_archiver=True)
    #         engine.resume_from_crash(crash_info)
    #         crash_recovery.register_for_completed_run(crash_info.run_id, engine.emitter)

    if engine is None:
        if uod is None:
            try:
                uod = create_uod(uod_filepath=args.uod)
            except Exception as ex:
                logger.error(f"Failed to create uod: {ex}. Apply -v flag to validate UOD with more verbose error descriptions.")
                return

        engine = Engine(uod, enable_archiver=True)

    assert uod is not None
    assert engine is not None

    # if --aggregator_port is specified, use it, else select a default port based on --secure
    if args.aggregator_port is not None:
        port = args.aggregator_port
    else:
        port = default_port_secure if args.secure else default_port

    message_builder = EngineMessageBuilder(engine, args.secret, args.ignore_version_error)
    dispatcher = EngineDispatcher(message_builder, f"{args.aggregator_hostname}:{port}", args.secure, uod.options)

    if len(uod.required_roles) > 0 and not dispatcher.is_aggregator_authentication_enabled():
        logger.warning(f'"with_required_roles" specified in file "{uod.filename}" but aggregator does ' +
                       'not support authentication. Engine will not be visible in the frontend.')

    if not run_validations(uod):
        sys.exit(1)

    sentry.set_engine_uod(uod)

    # wrap hwl with error recovery decorator
    connection_status_tag = engine._system_tags[SystemTagName.CONNECTION_STATUS]
    uod.hwl = ErrorRecoveryDecorator(uod.hwl, ErrorRecoveryConfig(), connection_status_tag)

    # create runner that orchestrates the error recovery mechanism
    runner = EngineRunner(dispatcher, message_builder, engine.emitter, loop)
    _ = EngineMessageHandlers(engine, dispatcher)
    

    # TODO Possibly check dispatcher.check_aggregator_alive() and exit early


    async def on_steady_state():
        logger.info("Starting engine on first steady-state")
        assert engine is not None, "Engine was unexpectedly None on first stady_state"
        engine.run()

    runner.first_steady_state_callback = on_steady_state
    await runner.run()



async def close_async():
    logger.debug("Stopping engine components")
    if engine is not None:
        engine.stop()
    if runner is not None:
        await runner.shutdown()
    logger.debug("Engine components stopped. Exiting")


def create_uod(uod_filepath: str) -> UnitOperationDefinitionBase:
    if uod_filepath is None or uod_filepath == "" or not isinstance(uod_filepath, str):
        raise ValueError("Uod is not specified")

    try:
        spec = importlib.util.spec_from_file_location('uod', uod_filepath)
        assert spec is not None
        uod_module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(uod_module)
        logger.info(f"Imported uod from path '{uod_module.__file__}'")
    except Exception as ex:
        raise Exception(f"Failed to import uod module from path {uod_filepath}") from ex

    try:
        uod = uod_module.create()
        logger.info(f"Created uod: {uod}")
        return uod
    except Exception as ex:
        raise Exception("Failed to create uod instance") from ex


def validate_and_exit(uod_name: str):
    logger.info("Engine started in validation mode")

    try:
        uod = create_uod(uod_name)
        logger.info(f"Uod '{uod_name}' created successfully")
    except Exception:
        logger.error(f"Validation failed. Failed to create uod '{uod_name}'", exc_info=True)
        sys.exit(1)

    uod.system_tags = create_system_tags()

    logger.info("Validating uod configuration")
    uod.validate_configuration()

    try:
        logger.info("Running offline hardware validation")
        uod.hwl.validate_offline()
        logger.info("Offline validation successful")
    except Exception:
        logger.error("Offline validation failed", exc_info=True)
        sys.exit(1)

    run_example_commands(uod, uod_name)

    logger.info("Running online hardware validation")
    try:
        logger.info("Connecting to hardware")
        uod.hwl.connect()
        logger.info("Hardware connected")
    except Exception:
        logger.info("Hardware connection failed", exc_info=True)
        sys.exit(1)

    try:
        uod.hwl.validate_online()
        logger.info("Online validation successful")
    except Exception:
        logger.error("Online validation failed", exc_info=True)

    logger.info("Validation complete. Exiting.")
    sys.exit(0)


def run_example_commands(uod: UnitOperationDefinitionBase, uod_filepath: str):
    logger.info("Validating UOD command examples")

    def run_example_with_description(description: str, example: str, uod_filepath: str) -> list[str]:
        failed_cmds: list[str] = []
        try:
            def factory() -> UnitOperationDefinitionBase:
                uod = create_uod(uod_filepath)
                uod.system_tags = create_system_tags()
                uod.validate_configuration()
                uod.build_commands()
                uod.hwl = NullHardware()
                return uod

            runner = EngineTestRunner(uod_argument=factory(), method=example)
            with runner.run() as instance:
                instance.start()
                # wait up to 1 minute, that ought to be enought for everybody
                instance.run_until_event("method_end", max_ticks=10*60)
                logger.debug(instance.get_runtime_table())
                logger.debug(f"{description} executed successfully")
        except Exception as ex:
            logger.error(f"{description} '{example}' failed: {str(ex)}")
            failed_cmds.append(example)
        return failed_cmds

    logger.info("Executing example commands")
    with multiprocess.Pool() as pool:  # type: ignore
        failed_cmds: list[str] = list(
          chain.from_iterable(
            pool.map(
                lambda t: run_example_with_description(t[0], t[1], uod_filepath),
                uod.generate_pcode_examples()
            )
          )
        )

    if len(failed_cmds) > 0:
        logger.error(f"Example commands failed: {','.join(failed_cmds)}")
    else:
        logger.info("All example commands executed succesfully")

def show_register_details_and_exit(uod_name: str):
    logger.info("Engine started in register details mode")

    try:
        uod = create_uod(uod_name)
        logger.info(f"Uod '{uod_name}' created successfully")
    except Exception:
        logger.error(f"Validation failed. Failed to create uod '{uod_name}'", exc_info=True)
        sys.exit(1)

    uod.system_tags = create_system_tags()

    try:
        logger.info("Connecting to hardware")
        uod.hwl.connect()
        logger.info("Hardware connected")
    except Exception:
        logger.info("Hardware connection failed", exc_info=True)
        sys.exit(1)

    try:
        uod.hwl.show_online_register_details()
    except Exception:
        logger.error("Error showing register details")
        sys.exit(1)

    sys.exit(0)


def main():
    print(f"OpenPectus Engine v. {__version__}, build: {build_number}")
    args = get_arg_parser().parse_args()
    # resolve relative default paths to absolute paths
    if args.uod == default_uod:
        args.uod = os.path.join(os.path.dirname(__file__), "configuration/demo_uod.py")
    # if args.crash_recovery == default_crash_recovery_dir:
    #     args.crash_recovery = os.path.join(os.path.dirname(__file__), "data/crash_recovery")
    #     if not os.path.exists(args.crash_recovery):
    #         os.mkdir(args.crash_recovery)
    sentry.init_engine(args.sentry_event_level)
    if args.validate:
        validate_and_exit(args.uod)
    elif args.show_register_details:
        show_register_details_and_exit(args.uod)

    logger.info("Engine starting")

    # Handling KeyboardInterrupt seems to fix the halt that sometimes otherwise occurs. But we still get the error:
    # "sys:1: RuntimeWarning: coroutine 'EngineDispatcher.disconnect_async' was never awaited"
    # https://stackoverflow.com/questions/54525836/where-do-i-catch-the-keyboardinterrupt-exception-in-this-async-setup#54528397
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(main_async(args, loop))
        logger.info("Main loop completed")
    except KeyboardInterrupt:
        logger.info("User requested engine to stop")
        loop.run_until_complete(close_async())
    except Exception as ex:
        logger.error("Unhandled exception in main. Stopping.")
        # assert crash_recovery is not None
        # crash_recovery.handle_crash(engine, ex)

        loop.run_until_complete(close_async())
        logger.info("Application logic completed")
#        if not isinstance(ex, CrashError):
        logger.exception("Unhandled exception:")

    logger.info("Engine stopped")


if __name__ == "__main__":
    main()

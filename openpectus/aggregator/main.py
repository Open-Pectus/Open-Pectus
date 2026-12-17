import asyncio
import logging
import os
from argparse import ArgumentParser

from alembic import command
from alembic.config import Config
from openpectus import log_setup_colorlog
from openpectus.aggregator.aggregator_server import AggregatorServer
from openpectus import sentry, __version__, build_number
from openpectus.test.util.console_test_channel import TestCommandListener


def setup_logging() -> logging.Logger:
    log_setup_colorlog(root_loglevel=logging.INFO)
    logger = logging.getLogger("openpectus.aggregator.aggregator")
    logger.setLevel(logging.INFO)
    logging.getLogger("openpectus.aggregator.aggregator_message_handlers").setLevel(logging.INFO)
    logging.getLogger("openpectus.protocol.aggregator_dispatcher").setLevel(logging.INFO)
    logging.getLogger("openpectus.aggregator.routers.webpush").setLevel(logging.DEBUG)
    logging.getLogger("pylsp_jsonrpc.endpoint").setLevel(logging.ERROR)  # Noisy library not contributing useful information
    return logger


def get_arg_parser():
    parser = ArgumentParser("Start Aggregator server")
    parser.add_argument("-host", "--host", required=False, default=AggregatorServer.default_host,
                        help=f"Host address to bind frontend and WebSocket to. Default: {AggregatorServer.default_host}")
    parser.add_argument("-p", "--port", required=False, type=int, default=AggregatorServer.default_port,
                        help=f"Host port to bind frontend and WebSocket to. Default: {AggregatorServer.default_port}")
    parser.add_argument("-fdd", "--frontend_dist_dir", required=False, default=AggregatorServer.default_frontend_dist_dir,
                        help=f"Frontend distribution directory. Default: {AggregatorServer.default_frontend_dist_dir}")
    parser.add_argument("-sev", "--sentry_event_level", required=False,
                        default=sentry.EVENT_LEVEL_DEFAULT, choices=sentry.EVENT_LEVEL_NAMES,
                        help=f"Minimum log level to send as sentry events. Default: '{sentry.EVENT_LEVEL_DEFAULT}'")
    parser.add_argument("-db", "--database", required=False, default=AggregatorServer.default_db_path,
                        help=f"Path to Sqlite3 database. Default: ./{AggregatorServer.default_db_filename}")
    parser.add_argument("-secret", "--secret", required=False, default=AggregatorServer.default_secret,
                        help="Engines must know this secret to connect to the aggregator")
    parser.add_argument("-wpk", "--webpush_keys_path", required=False, default=AggregatorServer.default_webpush_keys_path,
                        help="Path to directory where VAPID key files for Webpush should be stored. " +
                             f"Default: {AggregatorServer.default_webpush_keys_path}")
    parser.add_argument("-enable_test_channel", "--enable_test_channel", required=False, default=False, type=bool,
                        help="Should only be set in integration tests")
    return parser


async def main_async():
    logger = setup_logging()

    args = get_arg_parser().parse_args()
    title = "Open Pectus Aggregator"
    logger.info(f"Starting {title} v. {__version__}, build: {build_number}")
    logger.info(f"Serving frontend at http://{args.host}:{args.port}")
    if os.getenv("SENTRY_DSN"):
        logger.info(f"Sentry is active with DSN={os.getenv('SENTRY_DSN')}")
    else:
        logger.info("Sentry is not active.")
    if os.getenv("ENABLE_AZURE_AUTHENTICATION", default="").lower() == "true":
        logger.info("Authentication is active.")
    else:
        logger.info("Authentication is not active.")
    sentry.init_aggregator(args.sentry_event_level)
    alembic_ini_file_path = os.path.join(os.path.dirname(__file__), "alembic.ini")
    alembic_config = Config(alembic_ini_file_path)

    if args.database == ":memory:":
        # this will require session sharing between alembic and the orm - should be possible but will take some work
        raise NotImplementedError("Using in-memory database is not currently supported")
    elif not os.path.exists(args.database):
        logger.info(f"The specified database file: '{args.database}' does not exist. A new database will be created")
    else:
        logger.info(f"Using existing database file  '{args.database}'")

    alembic_config.set_main_option("sqlalchemy.url", f"sqlite:///{args.database}")
    command.upgrade(alembic_config, "head")
    logger.info("Database migration complete")

    server = AggregatorServer(title, args.host, args.port, args.frontend_dist_dir, args.database, args.secret, args.webpush_keys_path)

    if args.enable_test_channel:
        _ = TestCommandListener({
            "foo": lambda: logger.warning("test command foo"),
            "stop": server.signal_stop
        })

    try:
        server.start()
        while True:
            await asyncio.sleep(0.1)
    except asyncio.CancelledError:
        pass
    except KeyboardInterrupt:
        logger.info("User requested aggregator to stop")
    except Exception:
        logger.exception("Unhandled exception in main. Stopping.")
    finally:
        await server.stop()

    logger.info("Aggregator stopped")
    await asyncio.sleep(1)




def main():
    asyncio.run(main_async())


if __name__ == "__main__":
    main()

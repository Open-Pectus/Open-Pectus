import asyncio
import contextlib
import logging
import os

import uvicorn
from fastapi import FastAPI, APIRouter, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from openpectus import __version__
from openpectus.aggregator.aggregator_message_handlers import AggregatorMessageHandlers
from openpectus.aggregator.data import database
from openpectus.aggregator.deps import _create_aggregator
from openpectus.aggregator.exceptions import AggregatorCallerException, AggregatorInternalException
from openpectus.aggregator.frontend_publisher import FrontendPublisher
from openpectus.aggregator.routers import process_unit, recent_runs, auth, version, lsp, webpush, persisted_method
from openpectus.aggregator.routers.auth import UserRolesDependency
from openpectus.aggregator.spa import SinglePageApplication
from openpectus.aggregator.webpush_publisher import WebPushPublisher
from openpectus.protocol.aggregator_dispatcher import AggregatorDispatcher
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_500_INTERNAL_SERVER_ERROR


logger = logging.getLogger(__name__)


class AggregatorServer:
    default_title = "Open Pectus Aggregator"
    default_frontend_dist_dir = os.path.join(os.path.dirname(__file__), "frontend-dist")
    default_host = "127.0.0.1"
    default_port = 9800
    default_db_filename = "open_pectus_aggregator.sqlite3"
    default_db_path = os.path.join(os.getcwd(), default_db_filename)
    default_secret = ""
    default_webpush_keys_path = os.path.join(os.path.dirname(__file__), "webpush_keys")

    def __init__(self, title: str = default_title, host: str = default_host, port: int = default_port,
                 frontend_dist_dir: str = default_frontend_dist_dir,
                 db_path: str = default_db_path,
                 secret: str = default_secret,
                 webpush_keys_path: str = default_webpush_keys_path,
                 shutdown_cb=None):
        self.title = title
        self.host = host
        self.port = port
        self.frontend_dist_dir = frontend_dist_dir
        self.db_path = db_path
        if not os.path.exists(frontend_dist_dir):
            raise FileNotFoundError(f"{frontend_dist_dir} not found.")
        self.dispatcher = AggregatorDispatcher()
        self.publisher = FrontendPublisher()
        self.webpush_publisher = WebPushPublisher(webpush_keys_path)
        self.aggregator = _create_aggregator(self.dispatcher, self.publisher, self.webpush_publisher, secret)
        _ = AggregatorMessageHandlers(self.aggregator)
        self.shutdown_callback = shutdown_cb
        self.setup_fastapi([self.dispatcher.router, self.publisher.router, version.router])
        self.init_db()

    def __str__(self) -> str:
        return (f'{self.__class__.__name__}(host="{self.host}", port={self.port}, ' +
                f'frontend_dist_dir="{self.frontend_dist_dir}", db_path="{self.db_path}")')

    def setup_fastapi(self, additional_routers: list[APIRouter] = []):
        api_prefix = "/api"

        def custom_generate_unique_id(route: APIRoute):
            return f"{route.name}"

        self.fastapi = FastAPI(title=self.title,
                               version=__version__,
                               contact=dict(name="Open Pectus",
                                            url="https://github.com/Open-Pectus/Open-Pectus"),
                               generate_unique_id_function=custom_generate_unique_id,
                               lifespan=self.lifespan)
        self.fastapi.include_router(process_unit.router, prefix=api_prefix, dependencies=[UserRolesDependency])
        self.fastapi.include_router(recent_runs.router, prefix=api_prefix, dependencies=[UserRolesDependency])
        self.fastapi.include_router(persisted_method.router, prefix=api_prefix, dependencies=[UserRolesDependency])
        self.fastapi.include_router(lsp.router, prefix=api_prefix)
        self.fastapi.include_router(auth.router, prefix="/auth")
        self.fastapi.include_router(webpush.router, prefix=api_prefix)
        for route in additional_routers:
            self.fastapi.include_router(route)
        self.fastapi.mount("/", SinglePageApplication(directory=self.frontend_dist_dir))

        @self.fastapi.exception_handler(AggregatorCallerException)
        async def caller_exception_handler(_: Request, exc: AggregatorCallerException):
            return JSONResponse(
                status_code=HTTP_400_BAD_REQUEST,
                content={"message": exc.message},
            )

        @self.fastapi.exception_handler(AggregatorInternalException)
        async def internal_exception_handler(_: Request, exc: AggregatorInternalException):
            return JSONResponse(
                status_code=HTTP_500_INTERNAL_SERVER_ERROR,
                content={"message": exc.message},
            )

    def init_db(self):
        database.configure_db(f"sqlite:///{self.db_path}")
        self.fastapi.add_middleware(database.DBSessionMiddleware)

    def start(self) -> None:
        """ Start Uvicorn server. Call and await stop() to stop the server gracefully ."""
        config = uvicorn.Config(self.fastapi, host=self.host, port=self.port, log_level=logging.WARNING)
        self.server = uvicorn.Server(config)
        self.server_task = asyncio.create_task(self.server.serve())

    def signal_stop(self):
        logger.info("Server stop signaled")
        if not self.server:
            logger.error("Cannot signal stop, server not initialized")
            return
        # set flag for uvicorn server to start graceful shutdown
        self.server.should_exit = True


    async def stop(self):
        logger.info("Server stop initiated")

        if not self.server:
            logger.error("Cannot stop, server not initialized")
            return

        # set flag for uvicorn server to start graceful shutdown
        self.server.should_exit = True

        # wait for graceful shutdown to complete
        await self.server_task

        logger.info("Server stop completed")

    @contextlib.asynccontextmanager
    async def lifespan(self, app):
        yield
        self.aggregator.shutdown()
        await self.dispatcher.shutdown()
        if self.shutdown_callback is not None:
            self.shutdown_callback()
        logger.info("Server lifespan complete")

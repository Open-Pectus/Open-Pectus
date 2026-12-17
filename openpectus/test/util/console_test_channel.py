

import logging
import threading
from typing import Callable


logger = logging.getLogger(__name__)


CommandAction = Callable[[], None]

class TestCommandListener:
    """ Test tool for console app that listens for commands on stdin """
    def __init__(self, actions: dict[str, CommandAction] | None = None) -> None:
        self.command: str | None = None
        self.actions: dict[str, CommandAction] = actions or {}
        # self.stdin_queue = queue.Queue()
        self.running = True
        self.thread: threading.Thread | None = None
        self.thread = threading.Thread(target=self.listen_stdin, name="CommandActionListener", daemon=True)
        self.thread.start()

    def add_action(self, name: str, action: CommandAction):
        if name in self.actions:
            raise ValueError(f"command name '{name}' is already registered")
        self.actions[name] = action

    def listen_stdin(self):
        while self.running:
            try:
                line = input()
            except EOFError:
                # self.stdin_queue.put(None)  # Signal end of input
                self.running = False
                return
            # self.stdin_queue.put(line)
            self.run(line)  # will run in backround thread, seems to be alright

    def run(self, cmd: str):
        if cmd in self.actions:
            logger.warning(f"Running incoming test command: '{cmd}'")
            try:
                self.actions[cmd]()
            except Exception:
                logger.exception(f"Exception running test command '{cmd}'")
        else:
            logger.warning(f"Unknown test command: '{cmd}'")

    # def run_active_action(self):
    #     if not self.running:
    #         return
    #     try:
    #         cmd = self.stdin_queue.get_nowait()
    #     except queue.Empty:
    #         return
    #     self.run(cmd)

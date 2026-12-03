from __future__ import annotations
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime

import difflib
import logging
from typing import Any

from mashumaro import field_options
from mashumaro.types import SerializationStrategy

from openpectus.lang.exec.visitor import NodeGenerator
import openpectus.lang.model.ast as p
from openpectus.lang.model.parser import ParserMethod

logger = logging.getLogger(__name__)




@dataclass
class SePath:
    """ Represents a structural execution path, a representation of the active
    instruction during interpretation, of either the main visitor or that of an
    interrupt visitor.

    The prefixed number is the line_id/node_id. Empty for root. The name is the
    instruction name.

    The extra 'child.N' is used when traversing child nodes. Other extras are used
    in specific Node types, e.g. 'invocation.N' for macro and alarm invocations.

    #### Examples:
    Path in main visitor
    - root > root.child.0 > 01.Mark
    - root > root.child.0 > 01.Block > 01.Block.child.1 > 03.End block
    - root > root.child.1 > 05.Call macro > 01.Macro.invocation.0 > 01.Macro.child.0 -> 03.Mark

    Path in interrupt visitor
    - 02.Alarm.interrupt > 02.Alarm > 02.Alarm.invocation.0
    """

    @dataclass
    class Item:
        node_id: str
        node_key: str
        extra: str = ""

        @staticmethod
        def from_node(node: p.Node, extra: str = "") -> SePath.Item:
            return SePath.Item(node_id=node.id, node_key=node.key, extra=extra)

        @property
        def key(self):
            if self.node_id == "root" and self.extra == "":
                return "root"
            s = self.node_key
            if self.extra != "":
                s += "." + self.extra
            return s

        def __str__(self):
            return self.key

        def clone(self) -> SePath.Item:
            return SePath.Item(node_id=self.node_id, node_key=self.node_key, extra=self.extra)

    def __init__(self):
        self._items: list[SePath.Item] = []

    def push(self, node: p.Node, extra: str = ""):
        item = SePath.Item.from_node(node, extra)
        # if any(self._items) and extra != "":
        #     last = self.peek()
        #     if node.id != last.node_id:
        #         raise ValueError(f"Cannot push item '{item.key}' onto path '{self.path}'")
        self._items.append(item)
        logger.debug("Sep: " + self.path)

    def pop(self) -> SePath.Item:
        if not any(self._items):
            logger.error("SePath pop() stack underrun")
        item = self._items.pop()
        #logger.debug("Sep - popped " + item.key + " | remaining path: " + self.path)
        if self.path == "":
            logger.error("SePath post-pop() stack underrun")
        return item

    def peek(self) -> SePath.Item:
        if not any(self._items):
            raise ValueError("SePath peek() stack underrun")
        return self._items[-1]

    def is_empty(self) -> bool:
        return not any(self._items)

    @property
    def path(self) -> str:
        """ Returns the canonical string representation of the path. """
        elms = [r.key for r in self._items]
        return " > ".join(elms)
    
    def node_ids(self) -> list[str]:
        """ Items ordered from outer to inner; duplicates removed keeping first occurrence."""
        result: list[str] = []
        for item in self._items:
            if item.node_id not in result:
                result.append(item.node_id)
        return result


    def __eq__(self, value):
        if value is None:
            return False
        if isinstance(value, SePath):
            return self.path == value.path
        if isinstance(value, str):
            return self.path == value
        return False

    def has_node_id(self, node_id: str) -> bool:
        """ Determines whether node_id is (anywhere) in the path. """
        for item in self._items:
            if item.node_id == node_id:
                return True
        return False

    def has_node_key(self, node_key: str, raise_on_id_only_match=True) -> bool:
        """ Determines whether node_key is (anywhere) in the path. By default, a partial match on node id only
        raises a ValueError. """
        if "." not in node_key:
            raise ValueError(f"{node_key} is not a valid node key. Node keys have the form '<node_id>.<node_name>'")
        node_id = node_key.split(".")[0]
        node_name = node_key[len(node_id) + 1:]
        for item in self._items:
            if item.node_id == node_id:
                if item.node_key != node_name:
                    logger.warning(
                        f"SePath.has_node_key() found a node_id match for key '{node_key}' " +
                        f"but the name '{node_name}' does not match the item name '{item.node_key}'")
                    if raise_on_id_only_match:
                        raise ValueError(
                            f"SePath.has_node_key() found a node_id match for key '{node_key}' " +
                            f"but the name '{node_name}' does not match the item name '{item.node_key}'")
                else:
                    return True
        return False

    def ends_with_node_id(self, node_id: str) -> bool:
        if len(self._items) > 2:
            return self._items[-1].node_id == node_id
        return False

    def matches(self, path: str) -> bool:
        return path == self.path

    def __str__(self):
        return self.path

    def __repr__(self):
        return self.path

    def clone(self) -> SePath:
        instance = SePath()
        instance._items = [item.clone() for item in self._items]
        return instance


class Interrupt:
    def __init__(self, node: p.NodeWithChildren, actions: NodeGenerator):
        self.node = node
        self.actions = actions
        self.sep = SePath()
        self.sep.push(node, "interrupt")

    def __str__(self):
        return f"Interrupt(node={self.node})"


@dataclass
class InterruptState:
    node_id: str
    path: str

class NodeStateStrategy(SerializationStrategy):
    def serialize(self, value: p.NodeState) -> dict[str, Any]:
        return {k: v for k, v in value.items()}

    def deserialize(self, value: dict[str, Any]) -> p.NodeState:
        return value  # type: ignore - NodeState is a TypedDict which is just a dict at runtime

@dataclass
class InterpreterState:
    export_date_iso: str
    method: ParserMethod  # Method in opruntime - not sure whether to use ParserMethod or Method
    tree_state: dict[str, p.NodeState] = field(
        metadata=field_options(serialization_strategy=NodeStateStrategy()))  # required for mashumaro to understand NodeState/TypedDict
    main_path: str
    interrupt_states: list[InterruptState]
    macros_registered: list[str]

    @staticmethod
    def compare(a: InterpreterState, b: InterpreterState, include_export_date=False) -> list[str]:
        """ Compare states a and b and return differences as string list. Result is empty if the states are identical.
        Otherwise unified diffs are returned. """
        result_lines: list[str] = []
        if include_export_date:
            result_lines.extend(
                difflib.unified_diff(
                    a=a.export_date_iso,
                    b=b.export_date_iso,
                    n=0
                ))

        result_lines.extend(ParserMethod.compare(a.method, b.method))
        a_lines = _serialize(a.tree_state).splitlines()
        b_lines = _serialize(b.tree_state).splitlines()
        result_lines.extend(difflib.unified_diff(a=a_lines, b=b_lines, n=8, lineterm=""))
        return list(result_lines)

    @staticmethod
    def write_htmldiff(a: InterpreterState, b: InterpreterState, test_id: str, out_filepath: str):
        a_lines = _serialize(a.tree_state).splitlines()
        b_lines = _serialize(b.tree_state).splitlines()
        differ = difflib.HtmlDiff()
        html = differ.make_file(
            fromlines=a_lines,
            tolines=b_lines,
            fromdesc="test_id: " + test_id + " @ ",
            todesc="time: " + datetime.now().isoformat(timespec="seconds"),
            context=False)
        with open(out_filepath, 'w') as f:
            f.write(html)


def _serialize(obj) -> str:
    """ Serialize data for debugging """
    import json
    from collections import abc

    def serialize_dict_values(obj):
        if isinstance(obj, abc.ValuesView):
            return list(obj)
        elif isinstance(obj, datetime):
            return obj.isoformat()
        elif is_dataclass(obj):
            return asdict(obj)   # type: ignore
        raise TypeError("Type %s is not serializable" % type(obj))

    return json.dumps(obj, default=serialize_dict_values, indent=4)

from __future__ import annotations
from logging import Logger
from typing import Any, Callable, Self, Sequence, Type, TypeVar, TypedDict


class Position:
    def __init__(self, line: int, character: int):
        self.line: int = line
        """ Line number, zero based """
        self.character: int = character
        """ Character number on line, zero-based. Corresponds to the indentation of the line """

    @staticmethod
    def empty() -> Position:
        return Position(line=-1, character=-1)

    def __eq__(self, value):
        if value is None or not isinstance(value, Position):
            return False
        return self.line == value.line and self.character == value.character

    def __lt__(self, other):
        if isinstance(other, Range):
            other = other.start
        if isinstance(other, Position):
            return self.line < other.line or (self.line == other.line and self.character < other.character)
        else:
            raise TypeError(f"'<' not supported between instances of '{self.__class__.__name__}'" +
                            " and '{other.__class__.__name__}'")

    def __gt__(self, other):
        if isinstance(other, Range):
            other = other.end
        if isinstance(other, Position):
            return self.line > other.line or (self.line == other.line and self.character > other.character)
        else:
            raise TypeError(f"'>' not supported between instances of '{self.__class__.__name__}'" +
                            " and '{other.__class__.__name__}'")

    def with_character(self, character: int) -> Position:
        return Position(line=self.line, character=character)

    def __str__(self):
        return f"Position(line: {self.line}, char: {self.character})"

    def __hash__(self) -> int:
        return hash(tuple(value for value in self.__dict__.values()))


class Range:
    def __init__(self, start: Position, end: Position):
        self.start = start
        self.end = end

    def is_empty(self) -> bool:
        return self == Range.empty()

    def with_end(self, position: Position) -> Range:
        return Range(
            start=self.start,
            end=position)

    @staticmethod
    def empty() -> Range:
        return Range(start=Position.empty(), end=Position.empty())

    def __str__(self):
        return f"{self.start} - {self.end}"

    def __contains__(self, index: Position):
        """ Check if position or character index is within range"""
        assert isinstance(index, Position)
        return (
            # Position and range are all on one line
            (self.start.line == self.end.line == index.line and (self.start.character <= index.character <= self.end.character)) or
            # Position is on start line
            (self.start.line == index.line and index.line < self.end.line and (self.start.character <= index.character)) or
            # Position is between start or end line
            (self.start.line < index.line < self.end.line) or
            # Position is on end line
            (self.end.line == index.line and index.line > self.start.line and (index.character <= self.end.character))
        )

    def __eq__(self, other) -> bool:
        if not isinstance(other, Range):
            return False
        return self.start == other.start and self.end == other.end

    def __hash__(self) -> int:
        return hash(tuple(value for value in self.__dict__.values()))


class NodeIdGenerator:
    def create_id(self, node: Node) -> str:
        ...


# Impl note: using TypedDict because it is trivially json serializable
class NodeState(TypedDict):
    id: str
    class_name: str
    name: str
    started: bool
    completed: bool
    failed: bool
    cancelled: bool
    forced: bool


TNode = TypeVar("TNode", bound="Node")


class SupportCancelForce:
    """ Defines data for cancel and force operations that control interpretation behavior. """
    def __init__(self):
        self._cancellable: bool = False
        self._cancelled: bool = False
        self._forcible: bool = True
        self._forced: bool = False

    @property
    def cancellable(self) -> bool:
        """ Whether the node is cancellable in its current state. Virtual property. """
        return self._cancellable and not self._cancelled and not self._forced

    @property
    def cancelled(self) -> bool:
        """ Whether the node has been cancelled. Virtual property. """
        return self._cancelled

    def cancel(self) -> bool:
        """ Cancel the instruction. Returns a bool indication whether Cancel was valid at the time """
        if self.cancellable:
            self._cancelled = True
            return True
        return False

    @property
    def forcible(self) -> bool:
        """ Whether the node is forcible in its current state. Virtual property. """
        return self._forcible and not self._forced and not self._cancelled

    @property
    def forced(self) -> bool:
        """ Whether the node has been forced. Virtual property. """
        return self._forced

    def force(self):
        """ Force the instruction. Returns a bool indication whether Force was valid at the time """
        if self.forcible:
            self._forced = True
            return True
        return False


class Node(SupportCancelForce):
    instruction_names: list[str] = []
    """ Specifies which node the parser should instantiate for a given instruction name(s) """

    def __init__(self, position: Position = Position.empty(), id=""):
        super().__init__()

        self.parent: NodeWithChildren | None = None
        self.id: str = id
        self.position: Position = position
        self.instruction_part: str = ""
        self.instruction_range: Range = Range.empty()
        self.stripped_instruction_range: Range = Range.empty()
        self.threshold_part: str = ""
        self.arguments_part: str = ""
        self.arguments: str = ""
        self.arguments_range: Range = Range.empty()
        self.stripped_arguments_range: Range = Range.empty()
        self.comment_part: str = ""
        self.has_comment: bool = False
        self.has_argument: bool = False

        self.threshold: float | None = None
        self.awaiting_threshold: bool = False
        self.indent_error: bool = False

        self.errors: list[Error] = []

        # interpretation state
        self.started: bool = False
        self.completed: bool = False
        self.failed: bool = False
        self._empty_node_class_names = [BlankNode.__name__, CommentNode.__name__]

    @property
    def name(self) -> str:
        """ Get node name. Parser guarantees it to not be None and be stripped. May be the empty string"""
        # parser guards against None
        assert self.arguments is not None
        return self.arguments

    @property
    def instruction_name(self) -> str:
        return self.instruction_part.strip()

    @property
    def key(self) -> str:
        return f"{self.id}.{self.instruction_name}"

    @property
    def key_path(self) -> str:
        """ Key path for node. Looks similar to SePath and sometimes is the same.

        But key_path consists only of the node keys from root to the node in the ast whereas
        SePath includes invocation information such as interrupts and macro invocations. In particular,
        a node has one static key_path (when not considering live-editing or the method). But the node
        may occur in multiple SePaths if invoked multiple times.
        """
        keys = [p.key for p in self.parents]
        keys.reverse()
        keys.append(self.key)
        return " > ".join(keys)

    @property
    def runlog_name(self) -> str | None:
        """ The name to display in the runlog. Includes argument, if any, but no threshold or comment"""
        args = ": " + self.arguments if len(self.arguments) > 0 else ""
        return self.instruction_name + args

    def has_children(self) -> bool:
        return False

    def get_child_by_id(self, id: str, include_self=False) -> Node | None:
        if include_self and self.id == id:
            return self
        if self.has_children():
            assert isinstance(self, NodeWithChildren)
            for child in self.children:
                if child.id == id:
                    return child
                match = child.get_child_by_id(id)
                if match is not None:
                    return match

    def can_load_state(self, state: NodeState) -> bool:
        """ Determine whether state is valid for this kind of node """
        if state["class_name"] in self._empty_node_class_names:
            return True
        return state["class_name"] == self.__class__.__name__

    def apply_state(self, state: NodeState):
        if not self.can_load_state(state):
            raise ValueError(f"Cannot load state from {state['class_name']} into {self.__class__}")
        self.started = state["started"]
        self.completed = state["completed"]
        # do not import 'failed' - it should have the oportunity to run again and not fail
        self._cancelled = state["cancelled"]
        self._forced = state["forced"]

    def extract_state(self) -> NodeState:
        return NodeState(
            id=self.id,
            class_name=self.__class__.__name__,
            name=self.name,
            started=self.started,
            completed=self.completed,
            failed=self.failed,
            cancelled=self.cancelled,
            forced=self.forced,
        )

    def get_child_by_instruction(self, instruction_name: str, arguments: str | None = None) -> Node | None:
        """ Find node by instruction name and optionally arguments. """

        def get_by_instruction(node: Node, instruction_name: str, arguments: str | None = None) -> Node | None:
            if isinstance(node, NodeWithChildren):
                for child in node.children:
                    if child.instruction_name == instruction_name\
                            and arguments is None or child.arguments == arguments:
                        return child
                    match = get_by_instruction(child, instruction_name, arguments)
                    if match:
                        return match

        return get_by_instruction(self, instruction_name, arguments)

    def get_child_by_condition(self, predicate: Callable[[Node], bool], include_self=True) -> Node | None:
        """ Return the first child node that matches the condition """
        if include_self and predicate(self):
            return self
        if isinstance(self, NodeWithChildren):
            for child in self.children:
                # Note: we must use include_self=True here regardless of its value above
                result = child.get_child_by_condition(predicate, include_self=True)
                if result is not None:
                    return result
        return None

    def with_id(self, gen: NodeIdGenerator) -> Self:
        self.id = gen.create_id(self)
        return self

    def parse_create_completed(self):
        """ Override to be notified when parsing is complete. Allows performing additional initialization after parsing is complete. """
        pass

    def has_error(self) -> bool:
        return self.indent_error or len(self.errors) > 0

    def append_error(self, error: Error):
        self.errors.append(error)

    def __str__(self):
        return f"{self.__class__.__name__}(instruction_name='{self.instruction_name}', " + \
            f"arguments={self.arguments}, key='{self.key}')"

    def __repr__(self):
        return self.__str__()

    def as_tree(self) -> str:
        indent_spaces = "".join(" " for _ in range(self.position.character))
        args = "" if self.arguments_part == "" else ": " + self.arguments_part
        return f"{indent_spaces}{self.instruction_part}{args} | id={self.id}"

    @property
    def class_name(self) -> str:
        return self.__class__.__name__

    @classmethod
    def is_class_of(cls, node: Node | None = None) -> bool:
        return node.__class__ == cls

    @classmethod
    def is_class_of_name(cls, node_class_name: str) -> bool:
        return node_class_name == cls.__name__

    @property
    def parents(self) -> list[NodeWithChildren]:  # TODO rename to ancesters
        node = self
        parents: list[NodeWithChildren] = []
        while node.parent is not None:
            parents.append(node.parent)
            node = node.parent
        return parents

    @property
    def root(self) -> ProgramNode:
        if isinstance(self, ProgramNode):
            return self
        root = self.parents[-1]
        assert isinstance(root, ProgramNode)
        return root


    def reset_runtime_state(self, recursive: bool):
        self._forced = False
        self._cancelled = False

        self.started = False
        self.completed = False


    def matches_source(self, other: Node, logger: Logger) -> bool:  # noqa: C901
        """ Returns True if the two nodes correspond to the same pcode source lines, else False.

        Some white space and comments are not considered changes
        """
        logger.debug(f"Comparing nodes {self} and {other}")

        def is_significant_node(node: Node) -> bool:
            if isinstance(node, WhitespaceNode):
                return False
            return True

        def matches(node: Node, other: Node, logger: Logger) -> bool:
            if node.__class__ != other.__class__:
                logger.debug(f"Nodes differ by class on line {node.position.line}. " +
                             f"'{node.__class__}' differs from '{other.__class__}'")
                return False
            if node.name != other.name:
                # Note: This may never happen because if their names differ, they would not be chosen for comparison.
                logger.debug(f"Nodes differ by name on line {node.position.line}")
                return False
            if node.arguments != other.arguments:
                logger.debug(f"Nodes differ by argument, {node.arguments} differs from {other.arguments} " +
                             f"on line {node.position.line}")
                return False
            if node.threshold != other.threshold:
                logger.debug(f"Nodes differ by threshold, {node.threshold} differs from {other.threshold} " +
                             f"on line {node.position.line}")
                return False
            if node.position.character != other.position.character:
                logger.debug(f"Nodes differ by indentation, {node.position.character} differs from {other.position.character} " +
                             f"on line {node.position.line}")
            if isinstance(node, NodeWithChildren):
                assert isinstance(other, NodeWithChildren)  # node and other have the same class
                node_significant_child_count = len([n for n in node.children if is_significant_node(n)])
                other_significant_child_count = len([n for n in other.children if is_significant_node(n)])
                if node_significant_child_count != other_significant_child_count:
                    logger.debug(f"Nodes differ by number of significant child nodes following line {node.position.line}")
                    return False
                match_index = -1
                for child in node.children:
                    if not is_significant_node(child):
                        continue
                    for index, other_child in enumerate(other.children):
                        if index <= match_index:
                            continue
                        if not is_significant_node(other_child):
                            continue
                        match_index = index
                        result = matches(child, other_child, logger)
                        if not result:
                            return False
                        break
            return True
        return matches(self, other, logger)

class NodeWithChildren(Node):
    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self._children: list[Node] = []
        self.interrupt_registered: bool = False
        """ Whether an interrupt was registered to execute the node.

        During live-edit and cold state merge, it has the slightly different meaning
        that the interrupt must be registered during merge.
        """
        self.children_complete: bool = False
        """ Specifies that execution of child nodes should stop or is completed. """
        self.child_index: int = 0
        """ The index of the running child. Incremented to n+1 when child node with index n is completed """
        self._last_non_ws_line: int = 0
        """ Populated by WhitespaceAnalyzer """

    @property
    def children(self) -> Sequence[Node]:
        return self._children

    def append_child(self, child: Node):
        child.parent = self
        self._children.append(child)

    def has_children(self):
        return len(self._children) > 0

    def get_child_nodes(self, recursive: bool = False, exclude_blocks: bool = False) -> list[Node]:
        children: list[Node] = []
        for child in self._children:
            children.append(child)
            if recursive and isinstance(child, NodeWithChildren) and not (exclude_blocks and isinstance(child, BlockNode)):
                children.extend(child.get_child_nodes(recursive))
        return children

    # backport for python 3.11
    def get_first_child(self, node_type: Type[TNode]) -> TNode | None:
        #    def get_first_child[T: Node](self, node_type: Type[T]) -> T | None:
        """ Return the first child node of the specified type, recursively, depth first"""
        for child in self._children:
            if isinstance(child, node_type):
                return child
            if isinstance(child, NodeWithChildren):
                match = child.get_first_child(node_type)
                if match:
                    return match
        return None

    def get_first_child_or_fail(self, node_type: Type[TNode]) -> TNode:
        value = self.get_first_child(node_type)
        if value is None:
            raise ValueError(f"No node of type {node_type} was found")
        return value

    # def __str__(self):
    #     args = "" if self.arguments_part == "" else ": " + self.arguments_part
    #     children = [c.name_part for c in self.children]
    #     return f"{self.name_part}{args} | children: {", ".join(children)} "

    def as_tree(self) -> str:
        """ Return the node and its subtree as a string mimicing the source pcode """
        indent_spaces = "".join(" " for _ in range(self.position.character))
        args = "" if self.arguments_part == "" else ": " + self.arguments_part
        return f"{indent_spaces}{self.instruction_part}{args}\n" + \
            "\n".join(child.as_tree() for child in self.children)

    def extract_state(self) -> NodeState:
        state = super().extract_state()
        state["interrupt_registered"] = self.interrupt_registered  # type: ignore
        state["children_complete"] = self.children_complete  # type: ignore
        state["child_index"] = self.child_index  # type: ignore
        return state

    def apply_state(self, state):
        self.interrupt_registered = bool(state["interrupt_registered"])  # type: ignore
        self.children_complete = bool(state["children_complete"])  # type: ignore
        self.child_index = int(state["child_index"])  # type: ignore
        super().apply_state(state)

    def reset_runtime_state(self, recursive):
        super().reset_runtime_state(recursive)
        self.interrupt_registered = False
        self.children_complete = False
        self.child_index = 0
        if recursive:
            for child in self.children:
                child.reset_runtime_state(recursive)
    
    def get_all_nodes(self) -> list[Node]:
        """ Return all nodes, depth first, as a flat list"""
        def add_child_nodes(node, nodes: list[Node]):
            nodes.append(node)
            if isinstance(node, NodeWithChildren):
                for child in node.children:
                    add_child_nodes(child, nodes)
        nodes = []
        add_child_nodes(self, nodes)
        return nodes
    
    def get_locked_blocks(self) -> list[BlockNode]:
        """ Return the locked blocks, ordered from inner to outer so the first block is currently active. """
        blocks = [n for n in self.get_all_nodes() if isinstance(n, BlockNode) and n.lock_acquired]
        if len(blocks) > 1:
            # When sorted by key_path, the order should be outer to inner, then reversed so innermost block is the first
            blocks.sort(key=lambda node: node.key_path, reverse=True)            
            if __debug__:
                # Lets verify that
                # - all blocks are contained in a single branch
                # - each block is an ancestor of the previous one, so last is innermost
                first_block = blocks[0]
                first_block_ancestors = first_block.parents
                for i in range(0, len(blocks)):
                    if i > 0:
                        assert blocks[i] in first_block_ancestors
                        assert blocks[i].key_path in blocks[i-1].key_path

        return blocks

class ProgramNode(NodeWithChildren):
    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.version: int = 0
        """ The program version. Starts as 0 and increments every time an edit is performed while running. """

        self.macros: dict[str, MacroNode] = dict()
        """ Registered macros """

        self.start_emitted = False
        self.end_emitted = False

    @property
    def key(self) -> str:
        """ Overridden, key of ProgramNode is just 'root' rather than the verbose 'root.ProgramNode'"""
        return "root"

    def get_instructions(self, include_blanks: bool = False) -> list[Node]:
        """ Return list of all program instructions, recursively, depth first. """
        children: list[Node] = self.get_child_nodes(recursive=True)
        if not include_blanks:
            return [n for n in children if not isinstance(n, BlankNode)]
        return children

    def extract_tree_state(self) -> dict[str, NodeState]:
        """ Return map of all nodes' state keyed by their node id.

        This includes non-started nodes that should not be imported.
        apply_tree_state() handles the filtering on import. """
        result: dict[str, NodeState] = {}

        def extract_child_state(node: Node, result: dict[str, NodeState]):
            result[node.id] = node.extract_state()

            if isinstance(node, NodeWithChildren):
                for child in node.children:
                    extract_child_state(child, result)

        extract_child_state(self, result)
        return result

    def apply_tree_state(self, state: dict[str, NodeState]):
        def apply_child_state(node: Node):
            try:
                node_state = state.get(node.id, None)
                if node_state is not None:
                    node.apply_state(node_state)
            except KeyError as ke:
                raise ValueError(f"Failed to apply state {state} to node {node}. Error: {str(ke)}")
            if isinstance(node, NodeWithChildren):
                for child in node.children:
                    apply_child_state(child)
        apply_child_state(self)

    def reset_runtime_state(self, recursive):
        self.macros.clear()
        super().reset_runtime_state(recursive)

    def extract_state(self) -> NodeState:
        state = super().extract_state()
        state["version"] = self.version  # type: ignore
        state["start_emitted"] = self.start_emitted  # type: ignore
        state["end_emitted"] = self.end_emitted  # type: ignore
        return state

    def apply_state(self, state: NodeState):
        # Note: self.version is not applied from state, as this should change exactly when a new version is set        
        self.start_emitted = bool(state["start_emitted"])  # type: ignore
        self.end_emitted = bool(state["end_emitted"])  # type: ignore
        return super().apply_state(state)

    def __str__(self):
        return f"{self.__class__.__name__}(instruction_name='{self.instruction_name}', version={self.version}, " + \
            f"id='{self.id}')"


class MarkNode(Node):
    instruction_names = ["Mark"]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self._forcible = False


class BlockNode(NodeWithChildren):
    instruction_names = ["Block"]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.block_ended: bool = False
        """ Signal from End block/End blocks that the block should end """
        self.lock_acquired = False

    def reset_runtime_state(self, recursive):
        self.block_ended = False
        self.lock_acquired = False
        super().reset_runtime_state(recursive)

    def extract_state(self) -> NodeState:
        state = super().extract_state()
        state["block_ended"] = self.block_ended  # type: ignore
        state["lock_acquired"] = self.lock_acquired  # type: ignore
        return state

    def apply_state(self, state: NodeState):
        self.block_ended = bool(state["block_ended"])  # type: ignore
        self.lock_acquired = bool(state["lock_acquired"])  # type: ignore
        return super().apply_state(state)


class EndBlockNode(Node):
    instruction_names = ["End block"]


class EndBlocksNode(Node):
    instruction_names = ["End blocks"]


class BatchNode(Node):
    instruction_names = ["Batch"]


class NodeWithTagOperatorValue(Node):
    operators: list[str]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.tag_operator_value_part: str
        self.tag_operator_value: TagOperatorValue | None


class NodeWithCondition(NodeWithChildren, NodeWithTagOperatorValue):
    operators = ["<=", ">=", "==", "!=", "<", ">", "="]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.awaiting_condition = False
        self.activated: bool = False
        """ Node condition was evaluated true"""

        self.start_emitted = False
        self.end_emitted = False

    def apply_state(self, state: NodeState):
        super().apply_state(state)
        self.awaiting_condition = bool(state["awaiting_condition"])  # type: ignore
        self.activated = bool(state["activated"])  # type: ignore
        self.start_emitted = bool(state["start_emitted"])  # type: ignore
        self.end_emitted = bool(state["end_emitted"])  # type: ignore

    def extract_state(self) -> NodeState:
        state = super().extract_state()
        state["awaiting_condition"] = self.awaiting_condition  # type: ignore
        state["activated"] = self.activated  # type: ignore
        state["start_emitted"] = self.start_emitted  # type: ignore
        state["end_emitted"] = self.end_emitted  # type: ignore
        return state

    def reset_runtime_state(self, recursive):
        self.awaiting_condition = False
        self.activated = False
        self.start_emitted = False
        self.end_emitted = False
        # this is incorrect but i think a test depends on it. should find it and fix it correctly
        #self.tag_operator_value = None
        super().reset_runtime_state(recursive)

    @property
    def cancellable(self) -> bool:
        return not self.cancelled and not self.forced and not self.activated

    @property
    def forcible(self) -> bool:
        return not self.cancelled and not self.forced and not self.activated


class NodeWithAssignment(NodeWithTagOperatorValue):
    operators = ["="]


class WatchNode(NodeWithCondition):
    instruction_names = ["Watch"]


class AlarmNode(NodeWithCondition):
    instruction_names = ["Alarm"]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.run_count: int = 0
        """ The number of times the alarm has completed """

    def extract_state(self):
        state = super().extract_state()
        state["run_count"] = self.run_count  # type: ignore
        return state

    def apply_state(self, state):
        self.run_count = int(state["run_count"])  # type: ignore
        super().apply_state(state)


class TagOperatorValue:
    """ Represents a runtime condition """
    def __init__(self):
        self.error = True
        self.lhs = ""
        self.op = ""
        self.rhs = ""
        self.range: Range = Range.empty()
        self.stripped_range: Range = Range.empty()

        self.tag_name: str | None = None
        self.tag_value: str | None = None
        self.tag_unit: str | None = None
        self.tag_value_numeric: int | float | None = None

        self.lhs_range = Range.empty()
        self.stripped_lhs_range = Range.empty()
        self.op_range = Range.empty()
        self.rhs_range = Range.empty()
        self.stripped_rhs_range = Range.empty()
        self.tag_unit_range = Range.empty()


    def __str__(self):
        return f'{self.__class__.__name__}(lhs="{self.lhs}", op="{self.op}", rhs="{self.rhs}")'


class WhitespaceNode(Node):
    """ Represents a node that counts as whitespace in regards to
    interpretation, e.g. blank lines and comment lines.

    Populated by WhitespaceAnalyzer
    """
    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.has_only_trailing_whitespace: bool = False
        """ Specifies that only whitespace instructions follow this whitespace instruction in
        the current scope as well as outer scopes. """


class CommentNode(WhitespaceNode):
    """ Represents a line with only a comment. """
    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.has_comment = True
        self.line: str = ""

    def with_line(self, line: str):
        self.line = line
        return self

    @property
    def instruction_name(self):
        return "Comment"

class InjectedNode(NodeWithChildren):
    pass


class MacroNode(NodeWithChildren):
    instruction_names = ["Macro"]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self._cancellable = False
        self._forcible = False
        self.is_registered: bool = False
        """ Whether the macro has been registered. Lifetime is version. """

        self.run_started_count: int = 0
        """ The number of times the macro has started. Life time is the whole run """
        self.run_completed_count: int = 0
        """ The number of times the macro has completed. Life time is the whole run """

    @property
    def macro_name(self) -> str:
        """ Returns the name of the macro """
        return self.arguments

    def extract_state(self):
        state = super().extract_state()
        state["is_registered"] = self.is_registered  # type: ignore
        state["run_started_count"] = self.run_started_count  # type: ignore
        state["run_completed_count"] = self.run_completed_count  # type: ignore
        return state

    def apply_state(self, state):
        self.is_registered = bool(state["is_registered"])
        self.run_started_count = int(state["run_started_count"])
        self.run_completed_count = int(state["run_completed_count"])
        super().apply_state(state)

    def prepare_for_call(self):
        """ Clears state left over by any previous calls of the macro so it can be called again """
        self.children_complete = False
        self.child_index = 0
        self.completed = False
        for macro_child in self.children:
            macro_child.reset_runtime_state(recursive=True)

    def reset_runtime_state(self, recursive: bool):
        # Deliberately skipping is_registered
        # Deliberately skipping run_started_count
        # Deliberately skipping run_completed_count
        return super().reset_runtime_state(recursive)

    def macro_calling_macro(self, macros: dict[str, MacroNode], name: str | None = None) -> list[str]:
        """ Recurse through macro to produce a path of calls it makes to other macros.

        This is used to identify if a macro will at some point call itself. """

        # Note: This should be done once during analysis and the result be exposed
        # and cached on MacroNode/CallMacroNode, possibly as lists of incoming and
        # outgoing calls, which could even make this method reduntant
        # In that case remember injected nodes - should probably rerun analysis on
        # injection because that may change macro definitions

        name = name if name is not None else self.name
        assert self.children is not None
        for child in self.children:
            if isinstance(child, CallMacroNode):
                if child.name == name:
                    return [child.name]
                elif child.name in macros.keys():
                    return [child.name] + macros[child.name].macro_calling_macro(macros, name)
        return []


class CallMacroNode(Node):
    instruction_names = ["Call macro"]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self._cancellable = False
        self._forcible = False

    @property
    def macro_name(self) -> str:
        """ Name of the macro to call """
        return self.arguments


class NotifyNode(Node):
    instruction_names = ["Notify"]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self._cancellable = False
        self._forcible = False


class CommandBaseNode(Node):
    pass


class InterpreterCommandNode(CommandBaseNode):
    """ Represents commands that are directly executable by the interpreter. """
    instruction_names = ["Base", "Increment run counter", "Run counter", "Wait"]

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.wait_start_time: float | None = None

    def extract_state(self):
        state = super().extract_state()
        state["wait_start_time"] = self.wait_start_time  # type: ignore
        return state

    def apply_state(self, state):
        self.wait_start_time = state["wait_start_time"]  # type: ignore
        super().apply_state(state)

    def reset_runtime_state(self, recursive):
        self.wait_start_time = None
        super().reset_runtime_state(recursive)


class EngineCommandNode(CommandBaseNode):
    """ Represents internal engine commands that have a command class subclassing InternalEngineCommand. """
    instruction_names = ["Stop", "Pause", "Unpause", "Hold", "Unhold", "Restart",
                         "Info", "Warning", "Error"]

    def parse_create_completed(self):
        if self.instruction_name in ['Pause', 'Hold']:
            self._cancellable = self.has_argument
            self._forcible = False
        return super().parse_create_completed()


class SimulateNode(NodeWithAssignment):
    instruction_names = ["Simulate"]


class SimulateOffNode(Node):
    instruction_names = ["Simulate off"]


class UodCommandNode(CommandBaseNode):
    """ Represents a uod command, a subclass of UodCommand. """
    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self._cancellable = True


class Comment:
    def __init__(self, comment: str, position: Position):
        self.comment = comment
        self.position = position


class Error:
    def __init__(self, message: str | None = None) -> None:
        self.message: str | None = message


class BlankNode(WhitespaceNode):
    """ Represents a line that contains only whitespace. """
    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)

    @property
    def instruction_name(self) -> str:
        return "Blank"

class ErrorInstructionNode(Node):
    """ Represents non-parsable instruction line. """

    def __init__(self, position=Position.empty(), id=""):
        super().__init__(position, id)
        self.line: str = ""

    def with_line(self, line: str):
        self.line = line
        return self
    
    @property
    def key(self):
        return "Error"


class NullNode(Node):
    """ Marker type for temporary nodes, notably for Start which is executed before tracking is initialized. """
    def __init__(self, id: str, command_name: str):
        self._command_name = command_name
        self.arguments = command_name  # make runlog aware of name
        super().__init__(Position.empty(), id)

    @property
    def command_name(self) -> str:
        """ Name of the original command """
        return self._command_name

    @property
    def runlog_name(self) -> str | None:
        return "NullNode"

    def __str__(self):
        return f"{self.__class__.__name__}(command_name='{self.command_name}', " + \
            f"arguments={self.arguments}, id='{self.id}')"

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "command_name": self.command_name}

    def to_crash_json(self, serialize_fn) -> dict[str, Any]:
        return {"id": self.id, "command_name": self.command_name, "_type": "NullNode"}

    def __eq__(self, value: object) -> bool:
        if not isinstance(value, NullNode):
            return False
        return self.__dict__ == self.__dict__

    @staticmethod
    def from_crash_json(json_val: dict[str, Any]) -> NullNode:
        return NullNode(id=json_val["id"], command_name=json_val["command_name"])

    @staticmethod
    def from_node(node: Node) -> NullNode:
        return NullNode(node.id, node.instruction_name)

"""Small in-memory portal for runner gate and persistence unit tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Node:
    value: str = ""
    text: str = ""
    tag: str = "INPUT"
    visible: bool = True
    disabled: bool = False
    readonly: bool = False
    checked: bool = False
    children: list[Node] = field(default_factory=list)
    action: Callable[[], None] | None = None
    events: list[str] = field(default_factory=list)


class Locator:
    def __init__(self, page, nodes):
        self.page = page
        self.nodes = nodes

    @property
    def first(self):
        return self.nth(0)

    def nth(self, index):
        return Locator(self.page, self.nodes[index:index + 1])

    def count(self):
        return len(self.nodes)

    def all(self):
        return [Locator(self.page, [node]) for node in self.nodes]

    def locator(self, selector):
        if selector == 'input':
            return Locator(self.page, [child for node in self.nodes for child in node.children if child.tag == 'INPUT'])
        return self.page.locator(selector)

    def is_disabled(self):
        return self.nodes[0].disabled

    def is_enabled(self):
        return not self.is_disabled()

    def is_visible(self):
        return self.nodes[0].visible

    def input_value(self):
        return self.nodes[0].value

    def inner_text(self):
        return self.nodes[0].text

    def get_attribute(self, name):
        return '' if name == 'readonly' and self.nodes[0].readonly else None

    def fill(self, value, **kwargs):
        self.nodes[0].value = value
        self.nodes[0].events.append('input')

    def evaluate(self, script, value=None):
        node = self.nodes[0]
        if 'other.contains' in script:
            return node is value or node in value.children or value in node.children
        if 'tagName ===' in script and 'setter' not in script:
            return node.tag == ('SELECT' if 'SELECT' in script else 'INPUT')
        if 'removeAttribute' in script:
            node.readonly = False
        elif 'setter' in script:
            node.value = value
            node.events.extend(['input', 'change', 'blur'])

    def element_handle(self):
        return self.nodes[0]

    def dispatch_event(self, name):
        self.nodes[0].events.append(name)

    def press(self, key):
        self.nodes[0].events.append(key)

    def press_sequentially(self, value):
        if not self.nodes[0].readonly:
            self.nodes[0].value = value

    def blur(self):
        self.dispatch_event('blur')

    def check(self):
        self.nodes[0].checked = True

    def uncheck(self):
        self.nodes[0].checked = False

    def set_input_files(self, value):
        self.nodes[0].value = value
        self.click()

    def select_option(self, **kwargs):
        self.nodes[0].value = kwargs.get('label', kwargs.get('value'))

    def click(self):
        self.page.clicks.append(self.nodes[0])
        if self.nodes[0].action:
            self.nodes[0].action()

    def wait_for(self, **kwargs):
        if not self.nodes or not self.nodes[0].visible:
            from playwright.sync_api import TimeoutError
            raise TimeoutError('Control absent')


class Page:
    def __init__(self, nodes=None):
        self.nodes = nodes or {}
        self.url = ''
        self.clicks = []
        self.navigations = []
        self.saved = {}
        self.evaluated_schema = None

    def locator(self, selector):
        nodes = self.nodes.get(selector, [])
        return Locator(self, nodes if isinstance(nodes, list) else [nodes])

    def goto(self, url, **kwargs):
        self.url = url
        self.navigations.append(url)

    def reload(self, **kwargs):
        for selector, value in self.saved.items():
            self.nodes[selector].value = value

    def save(self):
        self.saved = {key: node.value for key, node in self.nodes.items() if isinstance(node, Node)}

    def screenshot(self, **kwargs):
        pass

    def wait_for_timeout(self, milliseconds):
        pass

    def wait_for_load_state(self, state):
        assert state == 'domcontentloaded'

    def evaluate(self, script):
        if 'crypto.subtle.digest' in script:
            return [(key, node.value, node.checked) for key, node in self.nodes.items() if isinstance(node, Node)]
        if self.evaluated_schema is not None:
            return self.evaluated_schema
        return {'fields': [{'tag': node.tag.lower(), 'candidate_selector': key}
                           for key, node in self.nodes.items() if isinstance(node, Node)
                           and node.visible and node.tag in {'INPUT', 'SELECT', 'TEXTAREA'}]}

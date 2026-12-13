"""Execute scaffold rendering and compile browser scripts without a browser process."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from cv_attest.inspection.dom import DOM_SCRIPT
from cv_attest.runner.review import REVIEW_SCRIPT
from cv_attest.runner.widgets import NATIVE_SETTER
from cv_attest.scaffold import DASHBOARD_TEMPLATE


@pytest.mark.skipif(shutil.which('node') is None, reason='JavaScript checks require Node.js')
def test_browser_script_syntax_and_dashboard_xss_escaping():
    fixture_scripts = []
    for path in Path(__file__).parent.glob('test_*.py'):
        for statement in ast.parse(path.read_text(encoding='utf-8')).body:
            if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str):
                fixture_scripts.extend(re.findall(r'<script>(.*?)</script>', statement.value.value, re.S))
    payload = '<img src="x" onerror="globalThis.injected=true">&"\''
    data = {
        'preferences': {'target_graduation_cohort': 2028}, 'application_count': 0,
        'dataset': {'checked_on': '2026-12-07', 'opportunities': [
            {'company': payload, 'title': payload, 'cities': [payload], 'fit': payload},
        ]},
        'sources': {'sources': [{'company': payload, 'coverage': payload, 'notes': payload}]},
    }
    script = """
        const vm = require('node:vm');
        const assert = require('node:assert/strict');
        const input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
        for (const script of input.functions) new vm.Script('(' + script + ')');
        for (const script of input.scripts) new vm.Script(script);
        const elements = {'project-data': {textContent: JSON.stringify(input.data)}, meta: {}, opps: {}, sources: {}};
        vm.runInNewContext(input.dashboard, {document: {getElementById: id => elements[id]}});
        for (const name of ['opps', 'sources']) {
            assert(elements[name].innerHTML.includes('&lt;img'));
            assert(elements[name].innerHTML.includes('&amp;'));
            assert(elements[name].innerHTML.includes('&quot;'));
            assert(elements[name].innerHTML.includes('&#39;'));
            assert(!elements[name].innerHTML.includes('<img'));
            assert(!elements[name].innerHTML.includes('<script'));
        }
    """
    subprocess.run(['node', '-e', script], check=True, text=True, input=json.dumps({
        'functions': [DOM_SCRIPT, NATIVE_SETTER, REVIEW_SCRIPT], 'scripts': fixture_scripts, 'data': data,
        'dashboard': re.findall(r'<script>(.*?)</script>', DASHBOARD_TEMPLATE, re.S)[0],
    }))

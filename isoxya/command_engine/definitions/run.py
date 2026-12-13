# -*- coding: utf-8 -*-
"""The ``run`` commands of the palette.

A run command does not change the project.  It asks the run bar to execute an
action, a block, or the open document through the current browser.
"""

COMMANDS = [
    {'id': 'run/action',
     'name': 'Run an action or block',
     'syntax': 'run\\action\\<action or block id>',
     'summary': 'Run a saved action or block, including its If/Else or '
                'Try/Catch chain, without changing the project.',
     'params': {'kind': 'action_ref',
                'check': 'run.action',
                'steps': [{'key': 'action',
                           'label': 'Action or block id',
                           'required': True,
                           'source': 'action_ref'}]}},
    {'id': 'run/document',
     'name': 'Run the open document',
     'syntax': 'run\\document',
     'summary': 'Run the open project or subflow from the top.',
     'params': {'kind': 'run',
                'check': 'run.document',
                'steps': []}},
    {'id': 'run/stop',
     'name': 'Stop the run',
     'syntax': 'run\\stop',
     'summary': 'Stop the current run without changing the project.',
     'params': {'kind': 'run',
                'check': 'run.stop',
                'steps': []}},
]

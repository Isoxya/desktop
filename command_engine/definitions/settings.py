# -*- coding: utf-8 -*-
"""The ``settings`` commands of the palette."""

COMMANDS = [{'id': 'settings/set',
  'name': 'Change project settings',
  'syntax': 'settings\\set\\<setting>=<value>',
  'summary': 'Set the project name, lock, browser, profile, verbose logging or default '
             'selector.',
  'params': {'kind': 'project_settings',
             'check': 'settings.set',
             'steps': [{'key': 'values',
                        'label': 'Project setting',
                        'dynamic': True,
                        'at_least': 1,
                        'source': 'project_setting'}]}}]

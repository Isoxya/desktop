# -*- coding: utf-8 -*-
"""Provider, model and attachment settings shared by the AI actions."""

from isoxya.actions.constants import (
    ai_provider_labels, ai_provider_options,
)
from isoxya.actions.spec import Param, ParamType


def ai_settings_params(files_help_tail="Leave empty for no attachments."):
    """The three settings that override AI Settings for one action call."""
    return [
        Param("provider", "Provider", ParamType.SELECT,
              options=ai_provider_options, options_from="ai.providers",
              option_labels=ai_provider_labels,
              required=False,
              help="Provider used for this call, overriding AI Settings. "
                   "Leave empty to use the provider in AI Settings; the "
                   "options come from the installed provider manifests "
                   "(local and hosted providers, plus user-added OpenAI- "
                   "or Anthropic-compatible services).",
              section="AI", empty_label="Use AI Settings"),
        Param("model", "Model", ParamType.SELECT,
              options_from="ai.models", required=False,
              placeholder="Leave empty to use AI Settings",
              help="Model name for the selected provider, overriding AI "
                   "Settings. Leave empty to use the model in AI "
                   "Settings; if both are empty, the action fails. The "
                   "list comes from the provider, but a model name can be "
                   "entered directly.",
              section="AI", empty_label="Use AI Settings"),
        Param("files", "Attachments", ParamType.FILE_LIST,
              required=False, default=[], section="Attachments",
              help="Variable names, without @, whose values are "
                   "attachment paths, folders, or literal text. Images "
                   "are sent as images to vision-capable models, text "
                   "files and folders are appended to the prompt, and "
                   "other values are attached as literal text. "
                   + files_help_tail),
    ]

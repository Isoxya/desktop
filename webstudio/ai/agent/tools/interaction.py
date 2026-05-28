# -*- coding: utf-8 -*-
"""The conversational tool that asks the user to choose."""

from webstudio.ai.agent.tools.common import ToolError

_AI_QUESTION_MAX = 2000
_AI_CHOICE_MAX = 200
_AI_CHOICES_MAX = 8

def _prepare_ask_user(arguments):
    """Validate a question that the agent wants the user to answer."""
    raw_question = arguments.get("question")
    if not isinstance(raw_question, str) or not raw_question.strip():
        raise ToolError("The question is required.")
    question = raw_question.strip()
    if len(question) > _AI_QUESTION_MAX:
        raise ToolError(
            f"The question is longer than {_AI_QUESTION_MAX} characters. "
            "Ask a shorter, focused question.")

    raw_choices = arguments.get("choices")
    choices = []
    if raw_choices is not None:
        if not isinstance(raw_choices, list):
            raise ToolError("choices must be an array of strings.")
        for index, item in enumerate(raw_choices):
            if item is None or isinstance(item, (dict, list)):
                raise ToolError(f"choices[{index}] must be a single string.")
            choice = str(item).strip()
            if not choice:
                raise ToolError(f"choices[{index}] is empty.")
            if len(choice) > _AI_CHOICE_MAX:
                raise ToolError(
                    f"choices[{index}] is longer than {_AI_CHOICE_MAX} "
                    "characters. Use a shorter choice.")
            if choice not in choices:
                choices.append(choice)
    if len(choices) > _AI_CHOICES_MAX:
        raise ToolError(
            f"Offer at most {_AI_CHOICES_MAX} choices, or omit choices "
            "and let the user type an answer.")

    return {
        "tool": "ask_user",
        "kind": "question",
        "summary": question,
        "arguments": arguments,
    }
